#!/usr/bin/env python3
"""host_card_request_test.py — F21: a screen request recorded under a question card does not fire
after the card hands the glass back.

Bronze (integration-7, cross-check 3, console-05 13:22:13-14): an OLDER APP card over the clock
timed out and the log read

    menu: confirm ask over — the glass goes back where it stood
    input: screen -> clock
    input: screen -> menu

and Settings stayed on the glass. The router's poll returns early while a card's gate holds
the knob, so a screen request made in the meantime (input_router_request: here the OTA staged
during the ask, whose orb_theme_upload_unpark re-requests the screen it parked from — the menu
the card is drawn on) waits in s_requested; on the poll the card ends, its gate puts the old
entry back (input_router_menu_exit) and returns false, and the same poll then applied the
leftover request.

This lifts the REAL stretch of poll_timer_cb from the share gate through the requested-screen
switch, and the s_requested / s_card_held statics and input_router_request, out of
main/input/input_router.c (dying by name if they move), and drives it with scripted gates:

  1 no-card              a request with no card up is applied on the next poll
  2 card-then-timeout    a card up, a request (the menu) made under it, the card ends and its
                         exit restores the clock: the glass ends on the CLOCK (the F21 failure)
  3 request-after-card   a request made after the card ended is applied as ever
  4 pair-and-reset       the same for the pairing card's and the reset card's gates
  5 share-keeps-its-own  a request under the USB share window still lands when it closes
  6 moved-card           and the same for wm-3 §3.1's moved card, the third menu gate

--mutations plants: no-drop (the pre-fix poll) — it must turn case 2 and 4 red.

Run:  python3 tools/host_card_request_test.py [--root DIR] [--mutations]
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def lift(text, pattern, where):
    m = re.search(pattern, text)
    if not m:
        sys.exit("could not lift %r from %s — did the code move? (a pre-F21 tree has no "
                 "s_card_held: that is the finding)" % (pattern[:60], where))
    return m.group(0)


HAR_PRE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define CONFIG_ORB_DEBUG_HTTP 0
#define ESP_LOGI(t, ...) do { printf("I %s: ", t); printf(__VA_ARGS__); printf("\n"); } while (0)
static const char *TAG = "input";
typedef struct orb_app { const char *slug; bool installed; } orb_app_t;
static const orb_app_t CLOCK = { "clock", true }, MENU = { "menu", true }, WEATHER = { "weather", true };
static const orb_app_t *s_current = &CLOCK;
static int g_confirm, g_pair, g_reset, g_moved, g_share;   /* which gate holds the glass */
static const orb_app_t *g_exit_to;                 /* what a card's exit puts back */
static int g_switches;
static void set_screen(const orb_app_t *a, bool anim) { (void)anim; s_current = a; g_switches++;
    printf("I input: screen -> %s\n", a->slug); }
/* a gate that held last poll and not this one exits the card, as menu_view's gates do */
static int g_held_last;
static bool card_gate(int *flag)
{
    if (*flag) { g_held_last = 1; return true; }
    return false;
}
static void maybe_exit(void)
{
    if (g_held_last && !g_confirm && !g_pair && !g_reset && !g_moved) {
        g_held_last = 0;
        if (g_exit_to) set_screen(g_exit_to, true);   /* input_router_menu_exit */
    }
}
static bool orb_app_share_gate(bool p) { (void)p; return g_share != 0; }
static bool orb_app_confirm_gate(int32_t d, bool p, bool l) { (void)d; (void)p; (void)l;
    maybe_exit(); return card_gate(&g_confirm); }
static bool menu_view_pair_gate(int32_t d, bool p, bool l) { (void)d; (void)p; (void)l;
    return card_gate(&g_pair); }
static bool menu_view_reset_gate(int32_t d, bool p, bool l) { (void)d; (void)p; (void)l;
    return card_gate(&g_reset); }
/* wm-3 §3.1: the moved card's gate is the third menu gate the poll asks, so the stretch lifted
 * above names it and this harness has to answer it. It is a card like the other two for F21's
 * sake — it takes the glass, and its exit is input_router_menu_exit — and case 6 below drives
 * it the way cases 2 and 4 drive the others. */
static bool menu_view_moved_gate(int32_t d, bool p, bool l) { (void)d; (void)p; (void)l;
    return card_gate(&g_moved); }
static bool orb_strip_active(void) { return false; }
static void orb_strip_abort(void) { }
static bool theme_strip_active(void) { return false; }
static void theme_strip_abort(void) { }
static void orb_carousel_cancel(void) { }
static void disarm_all(void) { }
static void orb_fx_service(void) { }
/* The laptop line's §68 idle-app switch-back sits right after the card gates and F21's drop
 * (the integration-9 merge): lifted with them, never up in these cases (no idle app here). */
static const orb_app_t *s_idle_from;
static bool s_idle_up, s_idle_switching;
static uint32_t s_idle_moves;
static uint32_t idle_dim_moves(void) { return 0; }
static void idle_dim_watch_motion(bool on) { (void)on; }
static void idle_dim_activity(const char *why) { (void)why; }
static bool input_router_show(const orb_app_t *a) { set_screen(a, true); return true; }
"""

HAR_MID = r"""
static void poll(void)
{
    const int32_t phys_delta = 0;
    const bool phys_pressed = false, phys_lpress = false, pressed = false, lpress = false;
    const int32_t delta = 0, push = 0;
    const bool push_end = false;
"""

HAR_POST = r"""
}
static int fails;
static void expect(const char *name, const orb_app_t *want)
{
    const bool ok = s_current == want;
    printf("%s %s (on %s, want %s)\n", ok ? "PASS" : "FAIL", name, s_current->slug, want->slug);
    if (!ok) fails++;
}
static void card_round(int *gate, const char *name)
{
    char n[96];
    s_current = &CLOCK; g_exit_to = &CLOCK;
    *gate = 1; set_screen(&MENU, true);        /* the card goes up on the menu's screen */
    poll(); poll();
    input_router_request(&MENU);               /* the OTA's unpark, under the card */
    poll();
    *gate = 0;                                 /* the card times out */
    poll(); poll();
    snprintf(n, sizeof n, "%s: the glass ends where the card found it", name);
    expect(n, &CLOCK);
}
int main(void)
{
    input_router_request(&WEATHER); poll();
    expect("case1 no-card request applied", &WEATHER);
    card_round(&g_confirm, "case2 confirm card");
    input_router_request(&WEATHER); poll();
    expect("case3 a request after the card is applied", &WEATHER);
    card_round(&g_pair, "case4 pairing card");
    card_round(&g_reset, "case4 reset card");
    card_round(&g_moved, "case6 moved card");
    s_current = &CLOCK; g_share = 1; poll();
    input_router_request(&WEATHER); poll(); poll();
    g_share = 0; poll();
    expect("case5 the share window keeps its request", &WEATHER);
    return fails ? 1 : 0;
}
"""


def build_and_run(src_c, work):
    # BF7/BF8 (v1.9.1): the watched switch's statics follow s_card_held when the tree has them
    statics = lift(src_c, r"static volatile const orb_app_t \*s_requested;\n"
                          r"static bool s_card_held;[^\n]*(?:\n/\* BF7/BF8: the one switch[\s\S]*?\n\}\n)?", "input_router.c")
    req = lift(src_c, r"void input_router_request\(const orb_app_t \*app\)\n\{[\s\S]*?\n\}",
               "input_router.c")
    body = lift(src_c, r"    if \(orb_app_share_gate\(pressed \|\| lpress\)\) return;[\s\S]*?"
                       r"return;\s+/\* this poll is spent on the switch \*/\n    \}", "input_router.c")
    src = HAR_PRE + ('#include "orb_studio_core.h"\n' if "ORB_STUDIO_ROUTE" in statics else "") + \
        statics + "\n" + req + "\n" + HAR_MID + body + HAR_POST
    c = os.path.join(work, "card_request.c")
    exe = os.path.join(work, "card_request")
    open(c, "w", encoding="utf-8").write(src)
    r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-Wno-unused-variable",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        "-I", os.path.join(HERE, "..", "main", "net"),
                        "-o", exe, c], capture_output=True, text=True)
    if r.returncode:
        return 1, "build failed:\n" + r.stderr[-3000:]
    r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


def run_text(src_c):
    with tempfile.TemporaryDirectory() as work:
        return build_and_run(src_c, work)


MUTANTS = [("no-drop", "            s_requested = NULL;\n        }\n    }",
            "            (void)0;\n        }\n    }")]


def main():
    root = os.path.normpath(os.path.join(HERE, ".."))
    args = sys.argv[1:]
    if "--root" in args:
        root = args[args.index("--root") + 1]
    src_c = open(os.path.join(root, "main/input/input_router.c"), encoding="utf-8").read()
    rc, out = run_text(src_c)
    if "--mutations" in args:
        if rc:
            print(out, end="")
            sys.exit("the unmutated tree is red; mutations mean nothing until it passes")
        bad = 0
        for name, old, new in MUTANTS:
            if src_c.count(old) != 1:
                print("MUT-FAIL stale anchor: %s" % name)
                bad += 1
                continue
            mrc, mout = run_text(src_c.replace(old, new))
            red = [ln for ln in mout.splitlines() if ln.startswith(("FAIL", "build failed"))]
            print("%s %s :: %s" % ("MUT-CAUGHT" if mrc else "MUT-ESCAPED", name, "; ".join(red)))
            bad += 0 if mrc else 1
        print("mutations: %d planted, %d escaped or stale" % (len(MUTANTS), bad))
        return 1 if bad else 0
    print(out, end="")
    print("host_card_request_test: %s" % ("PASS" if rc == 0 else "FAIL"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
