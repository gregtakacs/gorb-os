#!/usr/bin/env python3
"""v1.9.8 (owner, 2026-11-28): an orb with nothing to show says what it is waiting for.

    python3 tools/host_empty_orb_test.py

After a wipe or a fresh setup an orb with no apps landed on the shell's bare SETTINGS title and
did nothing. main/app/orb_empty_core.c decides what the landing says instead; it is built here
with the system compiler and driven through every state:

  none      an orb with an app says nothing (the plain SETTINGS landing, as before)
  install   not linked: "Install an app with Orb Manager, the SD card, or link me at <site>/setup"
            (the site from the build's link origin, scheme stripped; without one, no link line)
  waiting   linked, nothing yet: asking Orb Studio, or joining Wi-Fi first
  arriving  linked, the seed's or an update's step: "n of m"; a delivery's pill words
  slow      linked, nothing for ORB_EMPTY_SLOW_S (two minutes): the reason the session or the
            seed gave, else "Orb Studio hasn't answered yet, trying again"; never nothing
  words     ASCII, no em dash, titles fit the landing's face (32 bytes), every body fits
  wired     the shell's landing asks the core when unarmed and on the menu screen, a push still
            opens Settings, the set-up screen says "Connect me to Wi-Fi" under its hotspot code,
            and the build compiles the core
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "main", "app")
NET = os.path.join(ROOT, "main", "net")

DRIVER = r"""
#include <stdio.h>
#include <string.h>
#include "orb_empty_core.h"
static void say(const char *name, orb_empty_in_t in)
{
    char t[40], b[160];
    const int st = (int)orb_empty_say(&in, t, sizeof t, b, sizeof b);
    printf("%s|%d|%s|%s\n", name, st, t, b);
}
int main(void)
{
    char site[64];
    orb_empty_in_t z;
    memset(&z, 0, sizeof z);
    orb_empty_in_t in = z; in.has_apps = true; in.linked = true; in.wifi_up = true;
    say("apps", in);
    in = z; in.site = "theorb.studio"; say("install", in);
    in = z; in.site = ""; say("install-nosite", in);
    in = z; in.linked = true; in.wifi_up = true; in.waited_s = 5; say("asking", in);
    in = z; in.linked = true; in.wifi_up = false; in.waited_s = 5; say("nowifi", in);
    in = z; in.linked = true; in.wifi_up = true; in.step_x = 1; in.step_n = 2; in.waited_s = 500;
    say("step", in);
    in = z; in.linked = true; in.wifi_up = true; in.receiving = "receiving 1/3 43%"; say("recv", in);
    in = z; in.linked = true; in.wifi_up = true; in.waited_s = 119; say("before-slow", in);
    in = z; in.linked = true; in.wifi_up = true; in.waited_s = 120; say("slow", in);
    in = z; in.linked = true; in.wifi_up = true; in.waited_s = 300; in.trouble = "not enough room on the card";
    say("trouble", in);
    in = z; in.linked = true; in.wifi_up = false; in.waited_s = 300; say("slow-nowifi", in);
    {
        char t[8], b[12];
        in = z; in.site = "theorb.studio";
        orb_empty_say(&in, t, sizeof t, b, sizeof b);
        printf("cut|%d|%d\n", (int)strlen(t), (int)strlen(b));
        printf("null|%d\n", (int)orb_empty_say(NULL, t, sizeof t, b, sizeof b));
    }
    orb_empty_site_of("https://theorb.studio", site, sizeof site); printf("site|%s\n", site);
    orb_empty_site_of("https://test.theorb.studio:8443/x?y", site, sizeof site); printf("site|%s\n", site);
    orb_empty_site_of("theorb.studio", site, sizeof site); printf("site|%s\n", site);
    orb_empty_site_of(NULL, site, sizeof site); printf("site|%s\n", site);
    return 0;
}
"""


def main():
    fails, n = [], [0]

    def check(ok, why):
        n[0] += 1
        if not ok:
            fails.append(why)
            print("FAIL  " + why)

    words_h = open(os.path.join(NET, "orb_claim_words.h"), encoding="utf-8").read()
    w = dict(re.findall(r'#define (ORB_EMPTY_W_\w+)\s+"([^"]*)"', words_h))
    check(len(w) >= 14, "the empty orb's words are not in orb_claim_words.h: %r" % sorted(w))
    for k, v in w.items():
        check(all(32 <= ord(c) < 127 for c in v), "%s is not ASCII: %r" % (k, v))
        check("—" not in v and " - " not in v, "%s carries a dash where a sentence should: %r" % (k, v))
    for k in ("ORB_EMPTY_W_GETTING_TITLE", "ORB_EMPTY_W_NOTHING_TITLE"):
        check(len(w.get(k, "x" * 99)) <= 32, "%s does not fit the landing's title" % k)
    check(w.get("ORB_EMPTY_W_INSTALL") == "Install an app with Orb Manager, the SD card, or link me at %s/setup",
          "the not-linked card is not the owner's sentence: %r" % w.get("ORB_EMPTY_W_INSTALL"))
    check(w.get("ORB_EMPTY_W_SLOW") == "Orb Studio hasn't answered yet, trying again.",
          "the slow wait is not the owner's sentence: %r" % w.get("ORB_EMPTY_W_SLOW"))
    check(w.get("ORB_EMPTY_W_SETUP") == "Connect me to Wi-Fi", "the set-up screen's line: %r" % w.get("ORB_EMPTY_W_SETUP"))

    cc = next((c for c in ("cc", "gcc", "clang") if shutil.which(c)), None)
    if cc is None:
        print("SKIP  no C compiler: the empty orb's core went unbuilt")
    else:
        with tempfile.TemporaryDirectory() as td:
            drv, exe = os.path.join(td, "d.c"), os.path.join(td, "d")
            open(drv, "w").write(DRIVER)
            p = subprocess.run([cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", APP, "-I", NET, "-o", exe, drv,
                                os.path.join(APP, "orb_empty_core.c")], capture_output=True, text=True)
            check(p.returncode == 0, "orb_empty_core.c does not build: " + p.stderr[:400])
            out = subprocess.run([exe], capture_output=True, text=True).stdout.splitlines() if p.returncode == 0 else []
            got = {}
            sites = []
            for line in out:
                f = line.split("|")
                if f[0] == "site":
                    sites.append(f[1])
                else:
                    got[f[0]] = f[1:]
            NONE, ARRIVING, WAITING, SLOW, INSTALL = "0", "1", "2", "3", "4"
            if got:
                check(got["apps"] == [NONE, "", ""], "an orb with an app said something: %r" % got["apps"])
                check(got["install"] == [INSTALL, "Nothing to show yet",
                                         "Install an app with Orb Manager, the SD card, or link me at theorb.studio/setup"],
                      "not linked: %r" % got["install"])
                check(got["install-nosite"] == [INSTALL, "Nothing to show yet", w["ORB_EMPTY_W_INSTALL_NOSITE"]],
                      "not linked, no site in the build: %r" % got["install-nosite"])
                check(got["asking"] == [WAITING, "Getting your designs", "Asking Orb Studio for your designs."],
                      "linked, waiting: %r" % got["asking"])
                check(got["nowifi"] == [WAITING, "Getting your designs", w["ORB_EMPTY_W_NO_WIFI"]],
                      "linked, no Wi-Fi yet: %r" % got["nowifi"])
                check(got["step"] == [ARRIVING, "Getting your designs", "Arriving from Orb Studio: 1 of 2"],
                      "the seed's step, even past the slow mark: %r" % got["step"])
                check(got["recv"] == [ARRIVING, "Getting your designs", "Arriving from Orb Studio: receiving 1/3 43%"],
                      "a delivery's pill words: %r" % got["recv"])
                check(got["before-slow"][0] == WAITING and got["slow"][0] == SLOW,
                      "the slow mark is not at 120 s: %r %r" % (got["before-slow"], got["slow"]))
                check(got["slow"][2] == "Orb Studio hasn't answered yet, trying again.", "slow: %r" % got["slow"])
                check(got["trouble"] == [SLOW, "Getting your designs", "Orb Studio: not enough room on the card. Trying again."],
                      "slow with a reason: %r" % got["trouble"])
                check(got["slow-nowifi"][0] == SLOW and got["slow-nowifi"][2] == w["ORB_EMPTY_W_NO_WIFI"],
                      "slow without Wi-Fi: %r" % got["slow-nowifi"])
                check(all(len(v[2]) < 120 for v in got.values() if len(v) > 2), "a body does not fit the landing")
                check(got.get("cut") == ["7", "11"], "small buffers are not cut and terminated: %r" % got.get("cut"))
                check(got.get("null") == [NONE], "a NULL input is not NONE")
                check(sites == ["theorb.studio", "test.theorb.studio:8443", "theorb.studio", ""],
                      "the origin's host: %r" % sites)

    menu = open(os.path.join(ROOT, "main", "menu", "menu_view.c"), encoding="utf-8").read()
    land = menu[menu.index("    if (!s_armed) {\n        /* Rows are already blank"):]
    land = land[:land.index("    } else {\n        char head[64];")]
    check("empty_refresh()" in land and "s_empty_title[0]" in land and "ORB_EMPTY_W_HINT" in land,
          "the unarmed landing does not say the empty orb's words")
    check('empty ? s_empty_title : "SETTINGS"' in land and '"push to open"' in land,
          "an orb with apps lost its SETTINGS landing")
    tick = menu[menu.index("void menu_view_empty_tick(void)"):]
    tick = tick[:tick.index("\n}\n")]
    check("orb_empty_say(&in" in menu and "lv_screen_active() != s_scr" in tick and "empty_refresh()" in tick,
          "the landing does not follow the empty state while it is on the glass")
    oa = open(os.path.join(APP, "orb_app.c"), encoding="utf-8").read()
    check(re.search(r"menu_view_service\(\);\s*menu_view_empty_tick\(\);", oa) is not None,
          "nothing calls the empty landing's tick")
    check(re.search(r"static bool empty_has_apps\(void\)\s*\{[^}]*ORB_APP_KIND_SHELL", menu) is not None,
          "the empty test is not 'no app but the shell'")
    setup = open(os.path.join(ROOT, "main", "setup", "setup_view.c"), encoding="utf-8").read()
    check("lv_label_set_text(s_hint, ORB_EMPTY_W_SETUP);" in setup, "the set-up screen does not say Connect me to Wi-Fi")
    cm = open(os.path.join(ROOT, "main", "CMakeLists.txt"), encoding="utf-8").read()
    check('"app/orb_empty_core.c"' in cm, "the build leaves orb_empty_core.c out")
    studio_h = open(os.path.join(NET, "orb_studio.h"), encoding="utf-8").read()
    studio = open(os.path.join(NET, "orb_studio.c"), encoding="utf-8").read()
    check("void orb_studio_trouble(char *out, unsigned outsz);" in studio_h and
          studio.count("void orb_studio_trouble(char *out, unsigned outsz)") == 2,
          "orb_studio_trouble is not declared and defined in both builds (network and none)")
    if fails:
        print("FAIL %d/%d empty-orb checks" % (len(fails), n[0]))
        return 1
    print("ok %d/%d empty-orb checks" % (n[0], n[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
