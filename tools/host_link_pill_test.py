#!/usr/bin/env python3
"""host_link_pill_test.py — the studio-open sentence on the link badge's note card (v192 §7, ruling 6,
as v1.9.5 rebuilt it after bench v1.9.3 A3/A4/A5).

When a Studio Mode window opens the note card says "Studio Mode is on for 15 minutes; send a
design now" for the note family's 8 s and then comes down; the window itself is marked by the
STUDIO pill. BF37 had the sentence stand on the card for the whole window: on the bench it never
cleared and came back after every other note ran out. A second open of the same window says
nothing; a close takes the sentence down early but never another note; a relink's handover says
it once more for the new window. The card's rows are kept out of the compositor while it
stands, with the strip it rises out of only while it rises: v1.9.3 kept that strip out for the
card's whole life, a patch under the card where the second hand was never drawn (A5).

The note path is lifted VERBATIM from main/app/orb_link_badge.c — its statics, orb_link_badge_note,
the two studio calls, note_rise, the box and the tick — between fakes for the mux, the clock, LVGL
and the keepout table, and main() walks the matrix. The lints pin the two hook sites in
main/net/orb_studio.c and that the sentence is still step 5's entry in main/net/words.en.json.
tools/host_note_glass_test.py drives the same path over a composited glass, pixel for pixel.

Run:  python3 tools/host_link_pill_test.py              (rc 0 = pass)
      python3 tools/host_link_pill_test.py --mutations  (proves the checks bite)
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BADGE = os.path.join(ROOT, "main", "app", "orb_link_badge.c")
STUDIO = os.path.join(ROOT, "main", "net", "orb_studio.c")
WORDS = os.path.join(ROOT, "main", "net", "words.en.json")
PILL_KEY = "orb.link.studio-on-15"
PILL_TEXT = "Studio Mode is on for 15 minutes; send a design now"

LIFT_FROM = "static lv_obj_t *s_note;"
LIFT_TO = "#define HELD_AFTER_US"


def lifted(mut=None):
    """The note card's whole path, verbatim: statics, the asks, the rise, the tick."""
    src = open(BADGE, encoding="utf-8").read()
    a, b = src.index(LIFT_FROM), src.index(LIFT_TO)
    body = src[a:b]
    for pair in (mut or []):
        if pair[0] not in body:
            raise SystemExit("mutation %r does not apply -- rewrite the bench" % pair[0][:60])
        body = body.replace(pair[0], pair[1], 1)
    # The card's own numbers, read from the file rather than restated: NOTE_RISE is what the
    # keepout adds below the card and what the rise starts from.
    nums = "".join(re.findall(r"^#define NOTE_\w+\b.*\n", src, re.M))
    cap = re.search(r"#define ORB_LINK_NOTE_MAX\s+(\d+)", open(
        os.path.join(ROOT, "main", "app", "orb_link_badge.h"), encoding="utf-8").read())
    if not nums or cap is None:
        raise SystemExit("the card's numbers are not where this bench reads them")
    hdr = open(os.path.join(ROOT, "main", "app", "orb_link_badge.h"), encoding="utf-8").read()
    st = re.search(r"#define ORB_LINK_STUDIO_MS\s+(\d+)", hdr)
    if st is None:
        raise SystemExit("ORB_LINK_STUDIO_MS is not where this bench reads it")
    return nums, ("#define ORB_LINK_NOTE_MAX %s\n#define ORB_LINK_STUDIO_MS %s\n"
                  % (cap.group(1), st.group(1))), body

HARNESS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* ---- the four edges the note path touches, as fakes ------------------------------
 * The mux, the clock, LVGL and the keepout table: each one records what it was asked
 * to do, so the matrix below reads the card's behaviour out of the calls the way the
 * device shows it. A fake that quietly dropped an ask would make a stuck pill look
 * honest, so each of them complains if the path reaches for the wrong object. */
typedef int portMUX_TYPE;
typedef struct { int x1, y1, x2, y2; } lv_area_t;
typedef struct { int not_a_real_lv_obj; } lv_obj_t;
typedef struct { void *var; int32_t a, b; uint32_t dur; void (*cb)(void *, int32_t); } lv_anim_t;
#define portMUX_INITIALIZER_UNLOCKED 0
static int g_crit;
#define portENTER_CRITICAL(m) do { (void)(m); g_crit++; } while (0)
#define portEXIT_CRITICAL(m)  do { (void)(m); g_crit--; } while (0)

static int64_t g_now;                       /* esp_timer_get_time, scriptable */
static int64_t esp_timer_get_time(void) { return g_now; }

static lv_obj_t s_card_obj, s_label_obj;    /* the card and its one label */
static char g_text[512];                    /* what the label last read   */
static int g_paints, g_hides, g_shows;
static bool g_hidden = true;
static void lv_label_set_text(lv_obj_t *o, const char *t)
{
    if (o != &s_label_obj) printf("FAIL  a label that is not the card's was painted\n");
    snprintf(g_text, sizeof g_text, "%s", t); g_paints++;
}
static void lv_obj_set_hidden(lv_obj_t *o, bool h)
{
    if (o != &s_card_obj) printf("FAIL  an object that is not the card was shown or hidden\n");
    if (h) g_hides++; else g_shows++;
    g_hidden = h;
}
static void lv_obj_update_layout(lv_obj_t *o) { (void)o; }
static void lv_obj_get_coords(lv_obj_t *o, lv_area_t *a)
{ (void)o; a->x1 = 92; a->y1 = 340; a->x2 = 372; a->y2 = 372; }

static int g_anims;
static int32_t g_rise_from = -1, g_rise_to = -1; static uint32_t g_rise_dur;
static void lv_anim_init(lv_anim_t *a) { memset(a, 0, sizeof *a); }
static void lv_anim_set_var(lv_anim_t *a, void *v) { a->var = v; }
static void lv_anim_set_values(lv_anim_t *a, int32_t f, int32_t t) { a->a = f; a->b = t; }
static void lv_anim_set_duration(lv_anim_t *a, uint32_t d) { a->dur = d; }
static void lv_anim_set_exec_cb(lv_anim_t *a, void (*cb)(void *, int32_t)) { a->cb = cb; }
static void lv_anim_start(const lv_anim_t *a)
{ g_anims++; g_rise_from = a->a; g_rise_to = a->b; g_rise_dur = a->dur; }
static int32_t s_translated;
static void lv_obj_set_style_translate_y(lv_obj_t *o, int32_t v, int part)
{ (void)o; (void)part; s_translated = v; }

#define GFX_KO_NOTE 4
static int g_ko_set, g_ko_clear;
static int32_t g_ko[4];
static bool g_ko_up;
static void gfx_keepout_set(int slot, int32_t x0, int32_t y0, int32_t x1, int32_t y1)
{
    g_ko_set++; g_ko_up = true;
    if (slot == GFX_KO_NOTE) { g_ko[0] = x0; g_ko[1] = y0; g_ko[2] = x1; g_ko[3] = y1; }
}
static void gfx_keepout_clear(int slot) { if (slot == GFX_KO_NOTE) { g_ko_clear++; g_ko_up = false; } }

NUMS
CAP
CARD
/* ---- the matrix ------------------------------------------------------------------
 * tick() is the badge timer's half of the path; RESET() clears the recording, not the
 * card's state — the states come after one another the way the session's do, and a
 * matrix that rebuilt the world between rows would miss exactly the handovers BF37 is
 * about. PILL is the sentence orb_studio.c says; the lint below pins it to the file. */
static void tick(void) { note_tick(); }
static int fails;
#define CK(c, l) do { if (c) printf("ok    %s\n", l); else { printf("FAIL  %s\n", l); fails++; } } while (0)
#define RESET() do { g_text[0] = '\0'; g_paints = g_hides = g_shows = 0; g_anims = 0; \
                     g_ko_set = g_ko_clear = 0; g_ko_up = false; g_hidden = true; } while (0)
#define PILL "Studio Mode is on for 15 minutes; send a design now"

int main(void)
{
    s_note = &s_card_obj; s_note_text = &s_label_obj;
    const int64_t MS = 1000;

    /* ---- idle: nothing stands, and nothing says anything should ---- */
    RESET(); tick(); tick();
    CK(g_paints == 0 && g_hidden && !g_ko_up, "idle: nothing paints and the card stays down");
    orb_link_badge_studio_close(); tick();
    CK(g_paints == 0 && g_hides == 0 && g_ko_clear == 0,
       "a close with no window open moves nothing at all");
    orb_link_badge_studio_open(""); orb_link_badge_studio_open(NULL); tick();
    CK(g_paints == 0, "no sentence, no card: an empty ask is refused at the door");

    /* ---- open: the sentence goes up, rises once, and its box is the card's ---- */
    RESET(); const int64_t t0 = g_now;
    orb_link_badge_studio_open(PILL); tick();
    CK(g_paints == 1 && !strcmp(g_text, PILL) && !g_hidden,
       "the window opens: the card goes up wearing the sentence verbatim");
    CK(g_anims == 1 && g_rise_from == NOTE_RISE && g_rise_to == 0 && g_rise_dur == NOTE_RISE_MS,
       "and it rises the note path's own rise, once");
    CK(g_ko_set == 1 && g_ko_up && g_ko[1] == 340 && g_ko[3] == 372 + NOTE_RISE,
       "while it rises its rows are kept out, with the strip it rises out of");
    g_now = t0 + NOTE_RISE_MS * MS; tick();
    CK(g_ko_up && g_ko[0] == 92 && g_ko[1] == 340 && g_ko[2] == 372 && g_ko[3] == 372 && g_ko_clear >= 1,
       "A5 risen: the box shrinks to the card itself and the strip is re-marked for the dial");
    CK(g_paints == 1 && g_anims == 1, "the shrink repaints nothing on the card");

    /* ---- A3: it clears on its own time, the window still open ---- */
    orb_link_badge_studio_open(PILL); g_now = t0 + 4000 * MS; tick();
    CK(g_paints == 1 && g_anims == 1, "a second open of the same window moves nothing (the second press)");
    g_now = t0 + ORB_LINK_STUDIO_MS * MS - 1; tick();
    CK(!g_hidden && !strcmp(g_text, PILL), "one us short of its time and the sentence still stands");
    g_now = t0 + ORB_LINK_STUDIO_MS * MS; tick();
    CK(g_hidden && !g_ko_up && g_hides == 1, "A3 its time up: the card comes down, its keepout with it");
    g_now += 60LL * 1000 * MS; tick(); tick();
    CK(g_hidden && g_paints == 1 && g_shows == 1,
       "A3 and it stays down for the rest of the window: nothing stands beside the STUDIO pill");

    /* ---- A4: a note over the sentence, and nothing comes back after it ---- */
    orb_link_badge_studio_close(); tick();
    RESET(); orb_link_badge_studio_open(PILL); tick();
    g_now += 1000 * MS; orb_link_badge_note("Arriving seamaster", 3000); tick();
    CK(g_paints == 2 && !strcmp(g_text, "Arriving seamaster") && !g_hidden && g_anims == 2,
       "an arriving note takes the card from the sentence");
    CK(g_ko_clear >= 1 && g_ko_up, "and the old card's box is re-marked before the new one is kept out");
    g_now += 3000 * MS; tick();
    CK(g_hidden && g_paints == 2 && g_hides == 1,
       "A4 the arriving note's time up: the card goes down, the sentence does not come back");
    g_now += 60LL * 1000 * MS; tick();
    CK(g_hidden && g_paints == 2, "A4 still down a minute later");

    /* ---- the close: the sentence comes down early, another note never ---- */
    orb_link_badge_studio_close(); tick();
    RESET(); orb_link_badge_studio_open(PILL); tick();
    g_now += 1000 * MS; orb_link_badge_studio_close(); tick();
    CK(g_hidden && g_hides == 1 && !g_ko_up, "the window ends with its sentence up: down at once");
    RESET(); orb_link_badge_studio_open(PILL); tick();
    orb_link_badge_note("receiving 1/3", 4000); tick();
    const int64_t tn = g_now;
    orb_link_badge_studio_close(); tick();
    CK(!g_hidden && !strcmp(g_text, "receiving 1/3") && g_hides == 0,
       "a close never hides a note it does not own");
    g_now = tn + 4000 * MS; tick();
    CK(g_hidden && g_hides == 1, "and that note goes down on its own clock");

    /* ---- the handover and the races ---- */
    RESET(); orb_link_badge_studio_open(PILL); tick();
    orb_link_badge_studio_close(); tick();
    orb_link_badge_studio_open(PILL); tick();
    CK(g_paints == 2 && g_shows == 2 && !strcmp(g_text, PILL) && g_hides == 1,
       "a relink that closes and re-opens says the sentence once more, for the new window");
    orb_link_badge_studio_close(); tick();
    RESET(); orb_link_badge_studio_open(PILL); orb_link_badge_studio_close(); tick();
    CK(g_paints == 0 && g_hidden, "a close that outruns the first tick leaves nothing painted out of politeness");
    RESET(); orb_link_badge_studio_open(PILL); orb_link_badge_studio_close(); orb_link_badge_studio_open(PILL); tick();
    CK(g_paints == 1 && !g_hidden && g_hides == 0, "open, close, open before the tick: one sentence up");
    tick();
    CK(!g_hidden && g_hides == 0, "and no drop is left over to meet it later");
    orb_link_badge_studio_close(); tick();
    RESET(); orb_link_badge_studio_open(PILL); tick();
    orb_link_badge_studio_close(); orb_link_badge_studio_open(PILL); tick();
    CK(!g_hidden && g_hides == 0 && g_paints == 1 && g_anims == 1,
       "a re-open racing its close over the card up keeps it up, with no re-rise");
    orb_link_badge_studio_close(); tick();

    /* ---- the link path's own note, then the session's open: one card, one rise ---- */
    RESET(); const int64_t tl = g_now;
    orb_link_badge_note(PILL, 8000); tick();
    g_now += 2000 * MS; orb_link_badge_studio_open(PILL); tick();
    CK(g_paints == 1 && g_anims == 1 && !g_hidden, "the same words asked again while up: no second rise");
    g_now = tl + 8000 * MS; tick();
    CK(!g_hidden, "the later of the two times holds the card");
    g_now = tl + 10000 * MS; tick();
    CK(g_hidden && g_hides == 1, "and it goes down at that later time");
    orb_link_badge_studio_close(); tick();
    RESET(); orb_link_badge_note(PILL, 8000); tick(); orb_link_badge_studio_open(PILL); tick();
    orb_link_badge_studio_close(); tick();
    CK(g_hidden && g_hides == 1, "the window's close takes down the sentence it re-asked");

    /* ---- a timed note with no window ---- */
    RESET(); orb_link_badge_note("design v2 landed", 1000); tick();
    CK(g_paints == 1 && !strcmp(g_text, "design v2 landed") && !g_hidden, "a note with no window paints");
    g_now += 1000 * MS; tick();
    CK(g_hides == 1 && g_ko_clear >= 1 && g_paints == 1 && !g_ko_up, "and hides on its own clock");

    /* ---- the refusals ---- */
    RESET(); orb_link_badge_note("late", 0); orb_link_badge_note("", 1000); orb_link_badge_note(NULL, 1000); tick();
    CK(g_paints == 0, "orb_link_badge_note refuses ms = 0 and an empty or missing text");
    char big[512]; memset(big, 'x', sizeof big - 1); big[sizeof big - 1] = '\0';
    orb_link_badge_studio_open(big); tick();
    CK(g_paints == 1 && (int)strlen(g_text) == ORB_LINK_NOTE_MAX, "an oversize sentence is cut to the card's cap, not spilled");
    orb_link_badge_studio_close(); tick();
    orb_link_badge_note(big, 1000); tick();
    CK(g_paints == 2 && (int)strlen(g_text) == ORB_LINK_NOTE_MAX, "an oversize note likewise");
    CK(g_crit == 0, "every ask left the mux the way it entered");
    return fails ? 1 : 0;
}
"""
def build(mut=None):
    """Compile the lifted path beside the harness; its path, or None with the error printed."""
    nums, cap, body = lifted(mut)
    src = HARNESS.replace("NUMS", nums).replace("CAP", cap).replace("CARD", body)
    d = tempfile.mkdtemp(prefix="pill_")
    c, exe = os.path.join(d, "p.c"), os.path.join(d, "p")
    open(c, "w").write(src)
    r = subprocess.run(["gcc", "-std=c11", "-Wall", "-Werror", "-Wno-unused-function",
                        "-o", exe, c], capture_output=True, text=True)
    if r.returncode:
        print("COMPILE FAILED:\n" + r.stderr)
        return None
    return exe


def run_matrix(exe):
    r = subprocess.run([exe], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    return r.returncode == 0


def code_only(src):
    """Comments out: a lint that reads a comment reads prose, not code."""
    return re.sub(r"//[^\n]*", "", re.sub(r"/\*[\s\S]*?\*/", "", src))


def fn_body(src, name):
    """One function's braces, from its definition — the shape the studio lints use."""
    m = re.search(r"(?:static\s+)?(?:void|bool|int)\s+%s\s*\([^;{]*\)\s*\{" % re.escape(name), src)
    if not m:
        return ""
    i, depth = m.end() - 1, 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if not depth:
                return src[i:j + 1]
    return ""


def lints():
    """What the compiled matrix cannot see: where the two calls stand, and the word they say."""
    out = []
    raw = open(STUDIO, encoding="utf-8").read()
    studio = code_only(raw)
    out.append(("every session open says it through orb_link_badge_studio_open, once",
                studio.count("orb_link_badge_studio_open(") == 1
                and "orb_link_badge_studio_open(ORB_STUDIO_LINK_NOTE);" in studio))
    out.append(("the open hook stands inside the answer that opened the window, not on the ask",
                "orb_link_badge_studio_open" in fn_body(studio, "session_open")
                and "orb_link_badge_studio_open" not in fn_body(studio, "orb_studio_start")))
    out.append(("every way the session ends says it through orb_link_badge_studio_close, once",
                studio.count("orb_link_badge_studio_close();") == 1
                and "orb_link_badge_studio_close();" in fn_body(studio, "session_close")))
    out.append(("the pill's sentence is the macro step 5 wrote, still its own bytes",
                re.search(r'#define ORB_STUDIO_LINK_NOTE "%s"' % re.escape(PILL_TEXT), raw) is not None))
    words = json.loads(open(WORDS, encoding="utf-8").read())
    out.append(("and that macro is still the words file's %s: reused, not reworded" % PILL_KEY,
                words.get(PILL_KEY, {}).get("text") == PILL_TEXT))
    # The matrix must be driving that same sentence, or the verbatim checks above are prose.
    out.append(("the matrix's own PILL literal is the words file's sentence",
                re.search(r'#define PILL "%s"' % re.escape(PILL_TEXT), open(
                    os.path.abspath(__file__), encoding="utf-8").read()) is not None))
    badge = code_only(open(BADGE, encoding="utf-8").read())
    nt = fn_body(badge, "note_tick")
    out.append(("the pill rides the note card, never the badge's own count pill",
                "lv_label_set_text(s_note_text" in nt
                and "lv_label_set_text(s_text" not in nt
                and badge.count("lv_label_set_text(s_note_text") == 2))   # the paint and the init
    out.append(("the studio ask is a timed note of ORB_LINK_STUDIO_MS, and a note door still refuses ms = 0",
                "s_note_ms = ORB_LINK_STUDIO_MS;" in fn_body(badge, "orb_link_badge_studio_open")
                and re.search(r"void orb_link_badge_note\(const char \*text, uint32_t ms\)\n"
                              r"\{\n\s*if \(!text \|\| !text\[0\] \|\| !ms\) return;", badge) is not None))
    out.append(("ORB_LINK_STUDIO_MS is the note family's 8 s",
                re.search(r"#define ORB_LINK_STUDIO_MS 8000\b", open(
                    os.path.join(ROOT, "main", "app", "orb_link_badge.h"), encoding="utf-8").read()) is not None))
    out.append(("a same-window re-open moves nothing: one window, one sentence",
                "if (strcmp(s_studio_want, text) != 0) {" in fn_body(badge, "orb_link_badge_studio_open")))
    return out


MUTATIONS = [
    ("the sentence never clears on its own time (A3)",
     [("        if (s_note_until && now >= s_note_until) {", "        if (0) {")]),
    ("the strip the card rose out of is never given back (A5)",
     [("        if (s_rise_until && now >= s_rise_until) {", "        if (0) {")]),
    ("a close hides whatever card is up, note or sentence",
     [("        if (s_note_studio) hide = true;", "        hide = true;")]),
    ("a studio ask a close withdrew is painted anyway",
     [("        fresh = !studio || s_studio_want[0];", "        fresh = true;")]),
    ("an open over the open window re-asks it",
     [("    if (strcmp(s_studio_want, text) != 0) {", "    if (1) {")]),
    ("an empty sentence is painted anyway",
     [("    if (!text || !text[0]) return;", "")]),
    ("the studio ask gets no clock of its own",
     [("        s_note_ms = ORB_LINK_STUDIO_MS;", "        s_note_ms = 0;")]),
    ("the same words asked again re-rise the card",
     [("    if (s_note_until && !strcmp(text, s_note_up)) {", "    if (0) {")]),
    ("a new card is kept out without re-marking the old card's box",
     [("    gfx_keepout_clear(GFX_KO_NOTE);                 /* a card of other words may be shorter */\n", "")]),
    # studio_open's own `s_note_drop = false;` is not listed: the tick's fresh path already wins
    # over a drop that raced the re-open, so the line is a fence, not a decision the matrix can see.
]


def main():
    if "--mutations" in sys.argv:
        if not run_matrix(build()):
            print("FAIL  the unmutated matrix does not pass")
            sys.exit(1)
        caught = 0
        for name, mut in MUTATIONS:
            exe = build(mut)
            ok = (exe is None) or not run_matrix(exe)
            print(("ok    mutation caught: %s" if ok else "FAIL  mutation survived: %s") % name)
            caught += ok
        print("%d/%d mutations caught" % (caught, len(MUTATIONS)))
        sys.exit(0 if caught == len(MUTATIONS) else 1)
    exe = build()
    if exe is None:
        sys.exit(1)
    ok = run_matrix(exe)
    fails = 0
    for name, good in lints():
        print(("ok    lint: %s" if good else "FAIL  lint: %s") % name)
        fails += not good
    if not ok:
        fails += 1
    print("FAILED" if fails else "all host checks pass")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
