#!/usr/bin/env python3
"""host_flights_text_test.py — BF18 §18: the words flights prints, and the glass they have to fit.

Flights reads a location and flies a scope from one; it cannot write a location, and the line it
printed when there was no centre to ask around was a sentence with a verb in it (`set home in the
hub (Orb tab)`) that was also longer than the round glass at that height, so it lost both ends.
§18 says the fact and the pointer, on two lines, the second where the chord is wide enough for it.
Two things about that row were never checked, and this suite checks them:

  - the width of the copy against the chord of the glass where the row stands. The shelf's footer
    label box is 240 px of rectangle across the bottom of a 466 px circle: the glass there is 170
    px, so a re-bake to a bigger box - the first guess - could not have helped. That budget is
    pinned here rather than re-derived every time someone reads the bake table.
  - that the copy points at the place a home is made without ordering anyone to make one.

The advance tables, the chord, the row's budget and the cut lift verbatim out of
apps/flights/main.c and compile beside a harness; the tables are then held to the shipped faces in
the LVGL the firmware builds against, and the geometry constants to the boxes
apps/flights/art/bake_theme.py bakes. What a host build cannot see - which arm of the footer's
ladder says it, on which face the second line is built, what the app prints in its log - is pinned
by lints over main.c. --mutations proves the checks bite.

Run:  python3 tools/host_flights_text_test.py              (rc 0 = pass)
      python3 tools/host_flights_text_test.py --mutations  (also prove the checks bite)
"""
import glob
import math
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "apps", "flights")
MAIN_C = os.path.join(APP, "main.c")
BAKE_PY = os.path.join(APP, "art", "bake_theme.py")
VERSION = os.path.join(APP, "version.txt")
SPEC = os.path.join(ROOT, "docs", "specs", "bf-v191-bench-fixes-firmware.md")
CC = os.environ.get("CC", "cc")

# The line §18 took out, in the finding's own words: the anchor that says the finding was real (it
# is wider than the row) and that the notice which replaced it is not.
OLD_LINE = "set home in the hub (Orb tab)"

RAN = [0]
FAILS = []


def ck(cond, name, detail=""):
    RAN[0] += 1
    if not cond:
        FAILS.append(name)
        print("  FAIL  %s%s" % (name, ("  [" + detail + "]") if detail else ""))


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def lift(src, pattern, origin):
    """The one place `pattern` matches `src`, or the suite stops: a helper that is no longer in the
    app is not the helper under test."""
    m = re.search(pattern, src)
    if not m:
        raise SystemExit("host_flights_text_test: %s does not hold %s" % (origin, pattern[:70]))
    return m.group(0)


def lvgl_font_srcs():
    """The montserrat faces of the LVGL the firmware builds against, if this machine has it: the
    Component Manager's cache, wherever HOME points."""
    out = []
    for pat in ("*/.cache/Espressif/ComponentManager/*/lvgl__lvgl*/src/font/lv_font_montserrat_14.c",
                ".cache/Espressif/ComponentManager/*/lvgl__lvgl*/src/font/lv_font_montserrat_14.c"):
        for root in {os.environ.get("HOME", ""), "/root", "/home"} - {""}:
            out += glob.glob(os.path.join(root, pat))
    return out


def shipped_adv(path):
    """{byte: advance in sixteenths of a px} over a shipped face's printable ASCII run: its first
    cmap is contiguous from 0x20, so glyph_id_start + (c - 32) is the glyph."""
    src = read(path)
    dsc = re.search(r"static const lv_font_fmt_txt_glyph_dsc_t glyph_dsc\[\] = \{(.*?)\n\};",
                    src, re.S).group(1)
    adv = [int(x) for x in re.findall(r"\.adv_w = (\d+)", dsc)]
    cm = re.search(r"\.range_start = 32, \.range_length = (\d+), \.glyph_id_start = (\d+),", src)
    if not cm:
        raise SystemExit("host_flights_text_test: %s has no ASCII cmap" % path)
    n, start = int(cm.group(1)), int(cm.group(2))
    return {32 + i: adv[start + i] for i in range(n)}


# The lifts beside the few declarations they need: the label slots, the budget codes, math.h for
# the chord, and nothing else - every helper under test is pure.
HARNESS = r"""
#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#define M_PI 3.14159265358979323846
enum { LAB_HEAD, LAB_FOOT, LAB_CARD, LAB_RNG, LAB_N };
#define OLD_LINE  "set home in the hub (Orb tab)"
/*<<<COPY>>>*/
/*<<<WIDTH>>>*/
/* A case fitted against a row rather than a number says which: the codes a case names. */
#define B_UNSET   (-1)
#define B_FOOT_T  (-2)
#define B_FOOT_W  (-3)
#define B_HEAD_T  (-4)
#define B_HEAD_W  (-5)
static int budget_of(int code)
{
    switch (code) {
    case B_UNSET:  return ft_chord(FT_INK_UNSET);
    case B_FOOT_T: return ft_row_w(LAB_FOOT, true);
    case B_FOOT_W: return ft_row_w(LAB_FOOT, false);
    case B_HEAD_T: return ft_row_w(LAB_HEAD, true);
    case B_HEAD_W: return ft_row_w(LAB_HEAD, false);
    default:       return code;
    }
}
typedef struct { const char *name; int px; int budget; const char *in; } fit_case_t;
static const fit_case_t FIT[] = { /*<<<CASES>>>*/ };
int main(void)
{
    char o[160];
    printf("COPY1 %s\nCOPY2 %s\n", LAB_UNSET_1, LAB_UNSET_2);
    printf("ROWW %d %d %d %d %d\n", ft_chord(FT_INK_UNSET), ft_row_w(LAB_FOOT, true),
           ft_row_w(LAB_FOOT, false), ft_row_w(LAB_HEAD, true), ft_row_w(LAB_HEAD, false));
    printf("INK %d %d %d %d %d\n", FT_INK_UNSET, FT_INK_FOOT_T, FT_INK_FOOT_W,
           FT_INK_HEAD_T, FT_INK_HEAD_W);
    printf("OLDW %d\n", ft_w(FT_ADV_14, OLD_LINE, strlen(OLD_LINE)));
    for (unsigned i = 0; i < sizeof FIT / sizeof FIT[0]; i++) {
        const fit_case_t *c = &FIT[i];
        const unsigned char *tab = c->px == 18 ? FT_ADV_18 : FT_ADV_14;
        const int max = budget_of(c->budget), whole = (int)strlen(c->in);
        ft_fit(tab, o, sizeof o, c->in, max);
        const int len = (int)strlen(o);
        const bool ell = len >= 3 && !strcmp(o + len - 3, FT_DOT);
        const int kept = len - (ell ? (int)(sizeof FT_DOT - 1) : 0);
        /* What one more byte of the name would have cost the row, the ellipsis with it: the cut
         * is the longest one that fits, so this is over the row whenever the row was full. */
        const int next = kept < whole
                       ? ft_w(tab, c->in, kept + 1) + (ell ? (int)(sizeof FT_DOT - 1) * ft_adv(tab, '.') : 0)
                       : ft_w(tab, c->in, whole);
        printf("FIT %s %d %d %d %d %d\nOUT %s %s\n", c->name, max, ft_w(tab, c->in, whole),
               ft_w(tab, o, strlen(o)), kept, next, c->name, o);
    }
    return 0;
}
"""

# name, face px, the budget (a row's, or a number of px), the string the app would print
CASES = [
    ("notice_1",    14, "B_FOOT_T", "No home set"),
    ("notice_1_w",  14, "B_FOOT_W", "No home set"),
    ("notice_2",    14, "B_UNSET",  "Orb Manager > Location"),
    ("old_home",    14, "B_FOOT_T", OLD_LINE),
    ("old_home_w",  14, "B_FOOT_W", OLD_LINE),
    ("place_spec",  18, "B_HEAD_T", "Kitchen table"),
    ("place_long",  18, "B_HEAD_T", "Burlington International Airport, Gate 14"),
    ("place_foot",  14, "B_FOOT_T", "Kitchen table"),
    ("place_wide",  18, "B_HEAD_T", "W" * 44),
    ("place_20",    14, 20,         "Kitchen table"),
    ("place_tiny",  14, 7,          "Kitchen table"),
    ("place_empty", 14, "B_FOOT_T", ""),
    ("feed",        14, "B_FOOT_T", "feed refused, resting"),
    ("feed_down",   14, "B_FOOT_T", "feed down 12 min"),
    ("shown",       14, "B_FOOT_T", "12 aircraft, 9 shown"),
    ("live_src",    14, "B_FOOT_T", "live  adsb.fi"),
    ("place_utf8",  18, "B_HEAD_T", "S\xC3\xA3o Paulo \xC2\xB0"),
    ("place_arrow", 18, "B_HEAD_T", "EFB \xEF\x81\xB7 2400"),
    ("head_count",  18, "B_HEAD_T", "25 aircraft"),
    ("head_shown",  18, "B_HEAD_T", "12 aircraft, 9 shown"),
    ("head_of",     18, "B_HEAD_T", "7 of 163"),
    ("head_range",  18, "B_HEAD_T", "Local  112 km"),
    ("head_place",  18, "B_HEAD_T", "Kitchen table"),
    ("foot_age",    14, "B_FOOT_T", "234 s ago"),
    ("foot_live2",  14, "B_FOOT_T", "live  adsb.lol"),
]


def cases_c():
    return "".join('{ "%s", %d, %s, "%s" },\n' % (n, px, b, s) for n, px, b, s in CASES)


def build_c(copy, width, cases):
    """The lifts, the case table and the harness in one unit, as the app's flags would build it."""
    body = (HARNESS.replace("/*<<<COPY>>>*/", copy)
            .replace("/*<<<WIDTH>>>*/", width).replace("/*<<<CASES>>>*/", cases))
    tmp = tempfile.mkdtemp(prefix="flightstext")
    c, exe = os.path.join(tmp, "t.c"), os.path.join(tmp, "t")
    with open(c, "w", encoding="utf-8") as f:
        f.write(body)
    r = subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror", c, "-o", exe, "-lm"],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit("host_flights_text_test: the lifts do not build\n" + r.stderr)
    g = subprocess.run([exe], capture_output=True, text=True, errors="surrogateescape")
    if g.returncode:
        sys.exit("host_flights_text_test: the harness died")
    return g.stdout


def run(copy, width, mutant=None):
    """The harness's lines: the COPY/ROWW/INK/OLDW scalars and the fits by case name. A mutant is
    one string of the lifts for another."""
    if mutant:
        anchor, repl = mutant[1], mutant[2]
        if anchor in copy:
            copy = copy.replace(anchor, repl, 1)
        elif anchor in width:
            width = width.replace(anchor, repl, 1)
        else:
            raise SystemExit("host_flights_text_test: no lift holds `%s`" % anchor[:40])
    out = build_c(copy, width, cases_c())
    scalars, fits = {}, {}
    for ln in out.splitlines():
        p = ln.split(" ", 1)[0]
        if p == "FIT":
            f = ln.split()
            fits[f[1]] = dict(max=int(f[2]), raw=int(f[3]), w=int(f[4]),
                              kept=int(f[5]), next=int(f[6]))
        elif p == "OUT":
            fits[ln.split(" ", 2)[1]]["o"] = ln.split(" ", 2)[2]
        else:
            scalars[p] = ln.split(" ", 1)[1] if " " in ln else ""
    return scalars, fits


# ---- the mutants ---------------------------------------------------------------------
# Each is one way §18 could be quietly undone, and each must cost a check.
MUTANTS = [
    ("the second line stands on the footer's row", "FT_INK_UNSET   421", "FT_INK_UNSET   452"),
    ("the notice tells the owner to set one", "LAB_UNSET_1  \"No home set\"",
     "LAB_UNSET_1  \"set home in the hub (Orb tab)\""),
    ("the pointer says the app can make a home", "LAB_UNSET_2  \"Orb Manager > Location\"",
     "LAB_UNSET_2  \"Add a home, then come back\""),
    ("a long line is printed whole and clipped", "const int len = (int)strlen(s);", "const int len = 0;"),
    ("the cut line loses its ellipsis", "#define FT_DOT         \"...\"", "#define FT_DOT         \"\""),
    ("the ellipsis's own width is not counted", "(sizeof FT_DOT - 1) * ft_adv(tab, '.')",
     "0 * ft_adv(tab, '.')"),
    ("a themed row's face is assumed the system's", "        w = w * 4 / 5;", "        w = w + 60;"),
    ("the cut keeps the whole row's width as its own", "#define FT_EDGE      6", "#define FT_EDGE      0"),
    ("the footer's pad is not held off", "#define FT_INK_FOOT_T  450", "#define FT_INK_FOOT_T  452"),
]


def checks(copy, width, scalars, fits, main_c):
    """Every acceptance row §18 has, as far as a host can reach it."""
    copy1, copy2 = scalars["COPY1"], scalars["COPY2"]
    unset_w, foot_t, foot_w, head_t, head_w = [int(x) for x in scalars["ROWW"].split()]
    ink_unset, ink_foot_t, ink_foot_w, ink_head_t, _ = [int(x) for x in scalars["INK"].split()]

    def chord(y):
        return 2 * math.sqrt(233.0 * 233.0 - (y - 233.0) ** 2) - 12   # §18: 12 px of margin

    # ---- the budgets: the glass, not the row's box, decides a line near the bottom
    ck(abs(unset_w - chord(ink_unset)) < 1,
       "the notice's row is the chord where it stands, less the edge")
    ck(abs(foot_t - min(chord(ink_foot_t), 236) * 4 // 5) < 2,
       "a themed footer is the chord or the 240 px box, whichever is smaller, less a fifth",
       "%d of %.0f" % (foot_t, min(chord(ink_foot_t), 236) * 0.8))
    ck(abs(head_t - min(chord(ink_head_t), 236) * 4 // 5) < 2, "and the same for a themed header")
    ck(foot_t < 236, "the footer's budget is the glass, not the box it is baked in",
       "%d of 236" % foot_t)
    ck(ink_unset < ink_foot_w, "the second row stands above the footer's, where the glass is wider")
    ck(foot_t < head_t and foot_w < head_w, "the lower a row stands, the less of it the glass shows")

    # ---- A18.1: both lines whole, inside the glass
    ck(fits["notice_1"]["w"] <= foot_t and fits["notice_1_w"]["w"] <= foot_w,
       "the first line fits the footer on either face", "%d in %d" % (fits["notice_1"]["w"], foot_t))
    ck(fits["notice_2"]["w"] <= unset_w, "the pointer line fits the row above the footer",
       "%d in %d" % (fits["notice_2"]["w"], unset_w))
    ck(fits["notice_1"]["kept"] == len(copy1) and fits["notice_2"]["kept"] == len(copy2),
       "neither line is cut: the copy was written to the row it stands on")
    ck(fits["old_home"]["raw"] > foot_t and fits["old_home_w"]["raw"] > foot_w,
       "the line §18 took out was wider than either footer, which is the finding",
       "%d in %d" % (fits["old_home"]["raw"], foot_t))
    spec = read(SPEC)
    ck(OLD_LINE in spec and "re-bake" in spec, "the finding and its first guess are written down")

    # ---- A18.3: the notice points without ordering
    for which, s in (("first", copy1), ("second", copy2)):
        ck(re.match(r"^(set|add|create|pick|choose|press|open|go |make) ", s.lower()) is None,
           "the %s line does not tell anyone to do anything" % which, s)
        ck(0 < len(s) <= 22, "the %s line is a line, not a sentence" % which, "%d" % len(s))
    ck("Orb Manager" in copy2 and "Location" in copy2,
       "the second line names the hub's own app and the step that has the field", copy2)
    ck(copy1 == "No home set" and copy2 == "Orb Manager > Location",
       "the two lines are the ones §18 asks for", "%r / %r" % (copy1, copy2))

    # ---- A18.2: a name too long for its row is cut to it, and says it was cut
    srcs = dict((c[0], c[3]) for c in CASES)

    def octets(x):
        return x.encode("utf-8", "surrogateescape")

    def bare(o):
        return o[:-3] if o.endswith("...") else o

    for name in [c[0] for c in CASES if c[0].startswith(("place", "head_", "foot_", "feed",
                                                        "shown", "live", "notice"))]:
        f, src = fits[name], srcs[name]
        ck(f["w"] <= f["max"], "%s: the line is inside the row it is printed on" % name,
           "%d in %d" % (f["w"], f["max"]))
        ck(octets(src).startswith(octets(bare(f["o"]))),
           "%s: a cut line is its start, never its middle" % name, f["o"])
        ck(f["kept"] == len(octets(src)) or f["next"] > f["max"],
           "%s: and the cut is as long as the row allows" % name, f["o"])
        ck(not f["o"].endswith("...") or f["kept"] < len(octets(src)),
           "%s: it wears the ellipsis only when it is not the whole line" % name, f["o"])
    for name in ("notice_1", "notice_1_w", "notice_2", "head_count", "head_of", "head_range",
                 "head_place", "foot_age", "foot_live2", "place_spec", "place_foot"):
        ck(fits[name]["kept"] == len(octets(srcs[name])),
           "%s: `%s` shows whole, as the bench sees it today" % (name, srcs[name]),
           fits[name]["o"])
    for name in ("feed", "feed_down", "shown"):
        ck(fits[name]["kept"] < len(octets(srcs[name])),
           "%s: `%s` is over the themed chord, so §18 cuts it rather than clip both ends"
           % (name, srcs[name]), fits[name]["o"])
    ck(fits["shown"]["o"].startswith("12 aircraft"),
       "and a cut line keeps the part an owner reads first", fits["shown"]["o"])
    ck(fits["place_long"]["o"].endswith("..."),
       "a 41 byte place name cannot fit a header: it is cut, and says so", fits["place_long"]["o"])
    ck(fits["feed"]["kept"] < len(octets(srcs["feed"])),
       "the footer's longest rung is over the themed chord, so §18 cuts it rather than clip it",
       fits["feed"]["o"])
    ck(fits["place_20"]["o"] == "Ki",
       "a row too narrow for the dots keeps letters and tells no lie about cutting",
       fits["place_20"]["o"])
    ck(fits["place_tiny"]["o"] == "", "in 7 px it keeps nothing: a bare letter is not a place")
    ck(fits["place_empty"]["o"] == "", "an empty line stays empty")

    # ---- the tables are the shipped faces, not a guess at them
    faces = lvgl_font_srcs()
    if faces:
        for px in (14, 18):
            face = shipped_adv(os.path.join(os.path.dirname(faces[0]),
                                            "lv_font_montserrat_%d.c" % px))
            table = [int(x) for x in re.search(r"FT_ADV_%d\[FT_BYTES\] = \{([\s\S]*?)\};" % px,
                                               width).group(1).split(",") if x.strip()]
            ship = [(face[c] + 15) // 16 for c in range(32, 127)]
            ck(table == ship, "FT_ADV_%d is the shipped face's advance, byte by byte" % px,
               " ".join("%d!=%d" % (a, b) for a, b in zip(table, ship) if a != b)[:120])
    else:
        print("  note   the LVGL faces are not on this machine: the two tables ride only on the"
              " widths measured through them")

    # ---- the geometry constants are the shelf's own boxes, read off the baker
    bake = read(BAKE_PY)
    box = dict((int(m.group(1)), tuple(int(x) for x in m.group(3).split(",")))
               for m in re.finditer(r'dict\(slot=(\d+), name="(\w+)", box=\((\d+, \d+, \d+, \d+)\)', bake))
    pad = dict((int(m.group(1)), int(m.group(2)))
               for m in re.finditer(r'dict\(slot=(\d+), name="\w+", box=\([^)]*\), pad=(\d+)', bake))
    for name, slot in (("header", 20), ("footer", 21)):
        ink = ink_head_t if slot == 20 else ink_foot_t
        x, y, w, h = box[slot]
        ck(ink == y + h - pad[slot] and w - 2 * pad[slot] == 236,
           "the %s's ink stops where its box and its pad stop, and its box is 236 px wide" % name,
           "%d %d" % (ink, w))
    charset = "".join(chr(b) for b in range(0x20, 0x7F)) + "\u2191\u2193\u2192\u2190\u00b0"
    ck(all(ch in charset for ch in copy1 + copy2),
       "both lines are bytes a baked theme's fonts carry, so neither draws a box")
    ck(box[20][2] - pad[20] * 2 == box[21][2] - pad[21] * 2 == 236,
       "both rows' boxes are 236 px of usable width, which is the other limit a line has")
    ck("if (w > FT_BOX_W) w = FT_BOX_W;" in width and "#define FT_BOX_W       (240 - 2 * 2)" in width,
       "and a themed line is held to its own box as well as to the glass")

    # ---- and what a host build cannot see
    foot = lift(main_c, r"const int64_t age = F\.pub_ms[\s\S]*?set_hidden\(s_unset[^;]*;", MAIN_C)
    ck("LAB_UNSET_1" in foot and "LAB_UNSET_2" not in foot,
       "the footer's homeless arm is the notice's first line, and not its second")
    ck("0xFFB23C" in foot and "ORB_TONE_WARNING" in foot,
       "and it keeps the warning tone it had, so it is still the line that needs an answer")
    for arm in ("feed refused, resting", "waiting for the feed", "live  %s", "%u s ago",
                "feed down %u min"):
        ck(arm in foot, "the ladder's other arms say what they said: `%s`" % arm)
    init = lift(main_c, r'ORB_EXPORT\("orb_init"\) int32_t orb_init\(void\)[\s\S]*?\n\}', MAIN_C)
    widgets = re.search(r"if \(!s_labels\) \{([\s\S]*?)\n    \}", init)
    ck(widgets is not None and "s_unset" not in widgets.group(1),
       "the second row is built on every face: a theme writes four lines and this is the fifth")
    ck("s_unset = text(" in init, "it is built once, as a widget of the app's own")
    ck("0xFFB23C" in init, "in the warning colour, like the line it answers")
    ck("orb_ui_text(s_unset, unset_line)" in init,
       "its copy is fitted once, where it is built, not every second")
    ck("set_hidden(s_unset, s_set.home_ok || s_sel[0]" in foot,
       "the painter shows it with no home and hides it when a card is open over the row")
    ck('"no home"' in init and "no place set" not in init,
       "the log at its start says no home, not that a place cannot be set")
    ck(read(VERSION).strip() > "v1.9.0", "the app's bytes moved, so its version moved too",
       read(VERSION).strip())


def main():
    mutations = "--mutations" in sys.argv[1:]
    main_c = read(MAIN_C)
    copy = lift(main_c, r"#define LAB_UNSET_1[^\n]*\n#define LAB_UNSET_2[^\n]*", MAIN_C)
    width = lift(main_c, r"#define FT_FIRST[\s\S]*?static void ft_fit\([\s\S]*?\n\}", MAIN_C)
    first = run(copy, width)
    checks(copy, width, first[0], first[1], main_c)
    print("host_flights_text_test: %d checks %s"
          % (RAN[0], "pass" if not FAILS else ", %d of them FAIL" % len(FAILS)))
    if FAILS or not mutations:
        return 1 if FAILS else 0
    died = 0
    for m in MUTANTS:
        before = len(FAILS)
        try:
            s, f = run(copy, width, m)
            checks(copy, width, s, f, main_c)
        except SystemExit:
            FAILS.append("build")
        killed = len(FAILS) > before
        del FAILS[:before]
        died += killed
        print("  %-46s %s" % (m[0], "killed" if killed else "SURVIVED"))
    print("host_flights_text_test: %d of %d mutants killed" % (died, len(MUTANTS)))
    return 0 if died == len(MUTANTS) else 1


if __name__ == "__main__":
    sys.exit(main())
