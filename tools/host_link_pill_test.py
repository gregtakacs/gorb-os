#!/usr/bin/env python3
"""host_link_pill_test.py — the studio-open pill on the link badge (v192 §7, ruling 6).

BF37: while a Studio Mode window stands, the link badge's note card wears the session's
sentence — a green studio-open pill, standing until the window ends rather than counting
down. It is the note path orb_link_badge.c already owns (the design Q's pick): a timed note
that arrives mid-session takes the card transiently and the pill comes back when the note's
own clock runs out; a close while a timed note holds the card drops the pill when the note is
done, never the note early; a relink's handover that closes and re-opens asks the same pill
back up rather than stacking a second one.

The note path is lifted VERBATIM from main/app/orb_link_badge.c — its statics, orb_link_badge_note,
the two studio calls, note_rise and note_tick — between fakes for the mux, the clock, LVGL and the
keepout table, and main() walks the matrix: idle, open, idle-out, relink-reopen, a note over a pill,
a close over a note, a close that races its own open, and the refusals. The lints pin the two hook
sites in main/net/orb_studio.c and that the pill's word is still step 5's entry in
main/net/words.en.json — reused, never reworded.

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
    return nums, "#define ORB_LINK_NOTE_MAX %s\n" % cap.group(1), body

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

    /* ---- idle: no pill stands, and nothing says one should ---- */
    RESET(); tick(); tick();
    CK(g_paints == 0 && g_hidden && !g_ko_up, "idle: nothing paints and the card stays down");
    orb_link_badge_studio_close(); tick();
    CK(g_paints == 0 && g_hides == 0 && g_ko_clear == 0,
       "a close with no pill standing moves nothing at all");
    orb_link_badge_studio_open(""); orb_link_badge_studio_open(NULL); tick();
    CK(g_paints == 0, "no sentence, no pill: an empty ask is refused at the door");

    /* ---- open: one pill, standing, kept out, risen once ---- */
    RESET(); orb_link_badge_studio_open(PILL); tick();
    CK(g_paints == 1 && !strcmp(g_text, PILL) && !g_hidden,
       "the session opens: the card goes up wearing the sentence verbatim");
    CK(g_anims == 1 && g_rise_from == NOTE_RISE && g_rise_to == 0 && g_rise_dur == 250,
       "and it rises the note path's own rise, once");
    CK(g_ko_set == 1 && g_ko_up && g_ko[1] == 338 && g_ko[3] == 372 + NOTE_RISE,
       "the card keeps its rows out, with the rise above it");
    tick(); tick();
    CK(g_paints == 1 && g_anims == 1,
       "the pill stands without a clock: later ticks repaint nothing");

    /* ---- a timed note over the pill: transient, then the pill is back ---- */
    orb_link_badge_note("weather v1.9.1 available", 8000); tick();
    CK(g_paints == 2 && !strcmp(g_text, "weather v1.9.1 available"),
       "a delivery note takes the card transiently, pill and all");
    g_now += 8000LL * 1000 - 1; tick();
    CK(g_paints == 2 && !strcmp(g_text, "weather v1.9.1 available"),
       "one ms short of its own time and the note still holds the card");
    g_now += 1; tick();
    CK(g_paints == 3 && !strcmp(g_text, PILL) && !g_hidden && g_ko_up,
       "its time up with the session still open: the pill takes the card back");
    CK(g_anims == 3, "the re-raise rises as an ask, not as a flicker in place");
    tick();
    CK(g_paints == 3, "and it stands again from there, still with no clock of its own");

    /* ---- idle-out: the pill comes down and stays down ---- */
    orb_link_badge_studio_close(); tick();
    CK(g_hides == 1 && g_hidden && g_ko_clear == 1 && g_paints == 3,
       "the session ends: the pill goes down, its keepout with it, nothing repaints");
    tick(); tick();
    CK(g_paints == 3 && g_hides == 1, "down means down: a closed session never raises it again");

    /* A second ask for the sentence that already stands — the same window answered twice — is
     * nothing at all: the pill up is the pill that stays, with no re-animation beside it. */
    orb_link_badge_studio_open(PILL); tick();
    const int p0 = g_paints, a0 = g_anims, h0 = g_hides;
    orb_link_badge_studio_open(PILL); orb_link_badge_studio_open(PILL); tick(); tick();
    CK(g_paints == p0 && g_anims == a0 && g_hides == h0 && !g_hidden,
       "the same words asked again move nothing: one session, one pill");

    /* ---- relink's handover: the same pill, once, on a fresh session ---- */
    orb_link_badge_studio_close(); tick();          /* the floor: a window that has ended */
    RESET(); orb_link_badge_studio_open(PILL); tick();
    orb_link_badge_studio_close(); tick();
    orb_link_badge_studio_open(PILL); tick();
    CK(g_paints == 2 && g_shows == 2 && !strcmp(g_text, PILL),
       "a relink that re-opens asks the same pill back up: two shows, never a stack");
    CK(g_hides == 1 && g_ko_clear == 1, "and the handover's own close is what put it down first");
    orb_link_badge_studio_close(); tick();          /* whatever the block above left is down */
    RESET(); orb_link_badge_studio_open(PILL); tick();
    orb_link_badge_studio_close(); orb_link_badge_studio_open(PILL); tick();
    CK(g_hides == 0 && !g_hidden && !strcmp(g_text, PILL),
       "a re-open that races its close before the tick answers never lets the card down: one pill,"
       " no gap");
    tick(); tick();
    CK(g_hides == 0 && !g_hidden && g_paints == 2,
       "and the tick after it finds the same pill: a drop that raced the re-open stays answered");
    /* The same race at the card's first ask, where the card has not come up yet: an unanswered
     * drop may not be left standing to hide the next thing the card is asked to wear. */
    orb_link_badge_studio_close(); tick();
    RESET(); orb_link_badge_studio_open(PILL); orb_link_badge_studio_close();
    orb_link_badge_studio_open(PILL); tick();
    CK(g_paints == 1 && g_hides == 0 && !g_hidden,
       "a close and a re-open before the first tick leave the pill up, not a drop to meet later");
    orb_link_badge_note("receiving 2/3", 4000); tick();
    g_now += 4000LL * 1000; tick(); tick();
    CK(g_paints == 3 && !strcmp(g_text, PILL) && !g_hidden && g_hides == 0,
       "that note's own clock ends with the pill back on the card and nothing stale behind it");
    orb_link_badge_studio_close(); tick();
    RESET(); orb_link_badge_studio_open(PILL); orb_link_badge_studio_close(); tick();
    CK(g_paints == 0 && g_hidden,
       "and a close that outruns the first tick leaves no pill painted out of politeness");

    /* ---- a close while a timed note holds the card ---- */
    RESET(); orb_link_badge_studio_open(PILL); tick();
    orb_link_badge_note("receiving 1/3", 4000); tick();
    orb_link_badge_studio_close(); tick();
    CK(g_paints == 2 && !strcmp(g_text, "receiving 1/3") && !g_hidden && g_hides == 0,
       "a close never hides a note it does not own, though it is the pill it drops");
    g_now += 4000LL * 1000; tick();
    CK(g_paints == 2 && g_hides == 1 && g_hidden,
       "and when that note's own time is up the card goes down for good: the session is closed");
    g_now += 60LL * 1000000; tick();
    CK(g_paints == 2 && g_hides == 1, "no pill waits behind it");

    /* ---- a timed note with no session: the path BF37 did not touch ---- */
    RESET(); orb_link_badge_note("design v2 landed", 1000); tick();
    CK(g_paints == 1 && !strcmp(g_text, "design v2 landed") && !g_hidden,
       "a note with no session paints as it did before the pill");
    g_now += 1000LL * 1000; tick();
    CK(g_hides == 1 && g_ko_clear == 1 && g_paints == 1,
       "and it hides on its own clock with no pill to bring back");

    /* ---- the refusals ---- */
    RESET(); orb_link_badge_note("late", 0); tick();
    CK(g_paints == 0, "orb_link_badge_note still refuses ms = 0: that ask is the pill's door only");
    char big[512]; memset(big, 'x', sizeof big - 1); big[sizeof big - 1] = '\0';
    orb_link_badge_studio_open(big); tick();
    CK(g_paints == 1 && (int)strlen(g_text) == ORB_LINK_NOTE_MAX,
       "an oversize sentence is cut to the card's cap, not spilled");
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
    out.append(("a pill's ask carries ms = 0, which orb_link_badge_note itself refuses",
                "s_note_ms = 0;" in fn_body(badge, "orb_link_badge_studio_open")
                and re.search(r"void orb_link_badge_note\(const char \*text, uint32_t ms\)\n"
                              r"\{\n\s*if \(!text \|\| !text\[0\] \|\| !ms\) return;", badge) is not None))
    out.append(("a same-word re-open moves nothing: one session, one pill",
                "if (strcmp(s_studio_want, text) != 0) {" in fn_body(badge, "orb_link_badge_studio_open")))
    return out


MUTATIONS = [
    ("the pill never comes back when a note's time is up",
     [("        if (s_studio_want[0]) {", "        if (0) {")]),
    ("a close hides whatever card is up, note or pill",
     [("        if (s_note_sticky) { s_note_sticky = false; hide = true; }", "        hide = true;")]),
    ("a pill's ask is refused as though it were a note with no time",
     [("        fresh = (ms != 0 || s_studio_want[0]);", "        fresh = (ms != 0);")]),
    ("a re-open stops answering a close that raced it",
     [("        s_note_drop = false;                      /* a re-open answers a close that raced it */",
       "")]),
    ("an open over the pill already up re-asks it",
     [("    if (strcmp(s_studio_want, text) != 0) {", "    if (1) {")]),
    ("an empty sentence is painted anyway",
     [("    if (!text || !text[0]) return;", "")]),
    # orb_link_badge_studio_close's own `if (s_studio_want[0])` guard is not listed: with the
    # tick's drop branch acting on s_note_sticky, a close that asked for a drop with no pill
    # standing does the same thing either way. It is a fence, not a decision, and a mutation
    # list may not claim one it cannot observe.
    ("the pill gets the timed note's clock and idle out",
     [("    s_note_sticky = (ms == 0);", "    s_note_sticky = false;")]),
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
