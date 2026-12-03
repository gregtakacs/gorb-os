#!/usr/bin/env python3
"""host_confirm_test.py — the knob confirm ask, compiled on host gcc, plus the
K1-2 structure lints (docs/specs/k1-2-ota.md, acceptance criterion 1).

main/app/orb_confirm_core.c is the whole decision the OTA handler hands the
owner: idle -> pending(deadline) -> answered(yes|no) | timed out -> idle. The
glass it paints on cannot exist in a sandbox, but the machine is pure C with
the clock always passed in, so it is compiled VERBATIM here beside a harness
that drives every edge: the ask, both answers, the deadline at its exact
boundary, the answer that arrives after the deadline (ignored, the card was
already gone), the second caller turned away busy, the abandoned ask that must
not lock the door for the rest of the boot, and the trip back to idle that lets
the next upload ask at all. Copy fidelity and the malformed-ask refusals (too
long, empty, non-printable) run through the same grammar.

The lints then pin what a host build cannot see: h_ota_body's ladder (version
before esp_ota_begin, signature after esp_ota_end and before the boot commit,
the erase on the refusal path), the router's physical latch before the injection
fold and the gate fed only latched names, the card's page slot, the four
sdkconfig lines, and the sources' registration. Mutants (--mutations) prove the
state-machine checks bite.

Run:  python3 tools/host_confirm_test.py              (rc 0 = pass)
      python3 tools/host_confirm_test.py --mutations  (also prove the checks bite)
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "main", "app")
CORE = os.path.join(APP, "orb_confirm_core.c")
HDR = os.path.join(APP, "orb_confirm.h")

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_confirm.h"

static orb_confirm_core_t s;

/* One argv token per op (title/body are | separated, so spaces survive):
 *   I                                 init
 *   A now tmo title|body              ask    -> ASK r state left
 *   P now                             reap   -> POLL state left
 *   L now                             raw    -> LEFT n
 *   Y now / N now                     answer -> ANS state
 *   C                                 consume-> CONS was state
 *   T                                 copy   -> TEXT <title> | <body>
 *   K                                 keep   -> KEEP keep     (F5: mark the ask a keep ask)
 *   O                                 off    -> OFF stay off  (F5: the card's exit)
 */
int main(int argc, char **argv)
{
    for (int i = 1; i < argc; i++) {
        const char *o = argv[i];
        long long a = 0, tmo = 0;
        char t[64], bd[256];
        t[0] = bd[0] = '\0';
        if (strcmp(o, "I") == 0) { orb_confirm_core_init(&s); printf("INIT state %d\n", s.state); }
        else if (strncmp(o, "A ", 2) == 0) {
            const int n = sscanf(o, "A %lld %lld %63[^|]|%255[^\n]", &a, &tmo, t, bd);
            const int r = n >= 4 ? orb_confirm_core_ask(&s, t, bd, a, tmo)
                                 : n == 3 ? orb_confirm_core_ask(&s, t, "", a, tmo)
                                          : -2;
            printf("ASK r %d state %d left %lld\n", r, s.state,
                   (long long)orb_confirm_core_left_us(&s, a));
        } else if (sscanf(o, "P %lld", &a) == 1) {
            const int st = orb_confirm_core_poll(&s, a);
            printf("POLL state %d left %lld\n", st, (long long)orb_confirm_core_left_us(&s, a));
        } else if (sscanf(o, "L %lld", &a) == 1) {
            printf("LEFT %lld\n", (long long)orb_confirm_core_left_us(&s, a));
        } else if (sscanf(o, "Y %lld", &a) == 1 || sscanf(o, "N %lld", &a) == 1) {
            orb_confirm_core_answer(&s, o[0] == 'Y', a);
            printf("ANS state %d\n", s.state);
        } else if (strcmp(o, "C") == 0) {
            const int was = orb_confirm_core_consume(&s);
            printf("CONS was %d state %d\n", was, s.state);
        } else if (strcmp(o, "T") == 0) {
            printf("TEXT %s | %s\n", s.title, s.body);
        } else if (strcmp(o, "K") == 0) {
            orb_confirm_core_keep(&s);
            printf("KEEP %d\n", (int)s.keep);
        } else if (strcmp(o, "O") == 0) {
            const bool stay = orb_confirm_core_card_off(&s);
            printf("OFF %d %d\n", (int)stay, (int)s.off);
        }
    }
    return 0;
}
"""

MUTATIONS = [
    # the deadline boundary: at exactly deadline the ask has run out
    ("if (s->state == ORB_CONFIRM_CORE_PENDING && now_us >= s->deadline_us)",
     "if (s->state == ORB_CONFIRM_CORE_PENDING && now_us > s->deadline_us)"),
    # an answer with nothing pending is a no-op, not an invented answer
    ("    if (s->state != ORB_CONFIRM_CORE_PENDING) return;   /* nothing pending: no-op */",
     "    if (0) return;   /* nothing pending: no-op */"),
    # a live pending ask is the busy answer; without the check the second
    # caller overwrites the first one's words
    ("    if (s->state == ORB_CONFIRM_CORE_PENDING) return -1;",
     "    if (0) return -1;"),
    # consuming an ended state must return the machine to idle
    ("        s->state = ORB_CONFIRM_CORE_IDLE;",
     "        s->state = s->state;"),
    # title cap is 15 chars INCLUSIVE: off-by-one lets a 16-char title through
    ("        if (n >= cap) return false;",
     "        if (n > cap) return false;"),
    # the patience figure never goes negative for a raw reader
    ("    return left > 0 ? left : 0;",
     "    return left;"),
    # an abandoned (ended, unread) ask is swept by the NEXT ask, not held:
    # the mutant turns the sweep branch into a permanent busy refusal
    ("    if (s->state != ORB_CONFIRM_CORE_IDLE) {",
     "    if (s->state != ORB_CONFIRM_CORE_IDLE) { return -1;"),
    # F5: a no to a keep ask must hand the glass back, not keep it
    ("    s->kept = yes && s->keep;", "    s->kept = s->keep;"),
    # F5: the keep is spent by the exit, never inherited by the next ask's exit
    ("    s->kept = false;\n    s->off = true;", "    s->off = true;"),
]


def build(src, hdr, d):
    open(os.path.join(d, "orb_confirm_core.c"), "w").write(src)
    open(os.path.join(d, "orb_confirm.h"), "w").write(hdr)
    open(os.path.join(d, "h.c"), "w").write(HARNESS)
    exe = os.path.join(d, "h")
    r = subprocess.run(["gcc", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror",
                        "-I", d, "-o", exe,
                        os.path.join(d, "orb_confirm_core.c"), os.path.join(d, "h.c")],
                       capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("compile failed:\n" + r.stderr)
    return exe


def run(exe, *ops):
    args = []
    for a in ops:
        args.append(str(a))
    return [ln.split(" ") for ln in subprocess.run(
        [exe] + args, capture_output=True, text=True).stdout.splitlines()]


def checks(exe, quiet=False):
    fails = 0

    def ck(c, what):
        nonlocal fails
        if not quiet:
            print(("ok    " if c else "FAIL  ") + what)
        fails += not c

    def lines(*ops):
        return run(exe, *ops)

    # cold machine: idle, and a raw read of patience says 0
    ls = lines("I", "L 100")
    ck(ls[0] == ["INIT", "state", "0"], "init leaves the machine idle")
    ck(ls[1] == ["LEFT", "0"], "no ask pending means no patience to count")

    # an ask arms the card: pending, with the full timeout left
    ls = lines("I", "A 0 60000000 OLDER FIRMWARE|Install firmware 9 over 10?")
    ck(ls[1] == ["ASK", "r", "0", "state", "1", "left", "60000000"],
       "ask from idle is accepted and arms the deadline: %s" % (ls[1],))

    # the words are COPIED, exactly as asked (the card must show these)
    ck(lines("I", "A 0 1000 SAME RELEASE|a b c", "T")[2] == ["TEXT", "SAME", "RELEASE", "|", "a", "b", "c"],
       "title and body are copied verbatim, spaces included")

    # a second ask while one is pending is refused busy, and cannot rewrite it
    ls = lines("I", "A 0 100000 FIRST|one", "A 10 100000 SECOND|two", "T")
    ck(ls[2][2] == "-1" and ls[2][4] == "1", "the second caller gets busy at once, the ask stays up")
    ck(" ".join(ls[3]) == "TEXT FIRST | one",
       "the busy refusal left the first ask's words alone")

    # press: answered yes, and only the asker's consume returns to idle
    ls = lines("I", "A 0 1000 T|b", "Y 500", "P 500", "C", "P 500")
    ck(ls[2] == ["ANS", "state", "2"], "a press answers yes (state 2)")
    ck(ls[4] == ["CONS", "was", "2", "state", "0"], "consume hands back YES and returns to idle")
    ck(ls[5][2] == "0", "the machine is idle for the next ask")

    # turn: answered no
    ls = lines("I", "A 0 1000 T|b", "N 500", "C")
    ck(ls[2] == ["ANS", "state", "3"], "a turn or hold answers no (state 3)")
    ck(ls[3] == ["CONS", "was", "3", "state", "0"], "consume hands back NO")

    # the deadline, at its exact boundary and one microsecond before
    ls = lines("I", "A 0 1000 T|b", "P 999", "P 1000", "C", "P 1000")
    ck(ls[2] == ["POLL", "state", "1", "left", "1"], "one microsecond early the ask is still pending")
    ck(ls[3][2] == "4", "at exactly the deadline the ask has timed out")
    ck(ls[4] == ["CONS", "was", "4", "state", "0"], "the asker reads back TIMEOUT")
    ck(ls[5][2] == "0", "and the machine is idle again")

    # an answer after the deadline is a hand on a card already gone: ignored
    ls = lines("I", "A 0 1000 T|b", "N 1001", "P 1001", "C")
    ck(ls[2] == ["ANS", "state", "4"], "the late no does not rewrite TIMEOUT into NO")
    ck(ls[4] == ["CONS", "was", "4", "state", "0"], "the asker still gets TIMEOUT")

    # patience counts down and never runs negative for a raw reader
    ls = lines("I", "A 0 100000 T|b", "L 40000", "L 200000")
    ck(ls[2] == ["LEFT", "60000"], "left ticks down with the passed clock")
    ck(ls[3] == ["LEFT", "0"], "a raw read of an expired ask floors at 0, never negative")

    # an answer with nothing pending is a no-op (a stray card press)
    ls = lines("I", "N 5", "Y 6")
    ck(ls[1] == ["ANS", "state", "0"] and ls[2] == ["ANS", "state", "0"],
       "answers with no ask pending change nothing")

    # an abandoned ask (dead asker) must not lock the door forever
    ls = lines("I", "A 0 1000 T|b", "P 2000", "A 3000 1000 NEWER|t", "P 3000")
    ck(ls[3][2] == "0" and ls[4][2] == "1",
       "an ended-but-unread ask is swept by the next ask, which arms normally")

    # malformed asks are refused and change nothing
    t16 = "0123456789abcdef"
    b161 = "x" * 161
    for ops, what in (
        (("I", "A 0 1000 " + t16 + "|b", "P 0"), "a title over 15 chars"),
        (("I", "A 0 1000 T|" + b161, "P 0"), "a body over 160 chars"),
        (("I", "A 0 1000 |b", "P 0"), "an empty title"),
        (("I", "A 0 1000 T\tx|b", "P 0"), "a non-printable tab in the title"),
    ):
        ls = lines(*ops)
        ck(ls[1][2] == "-2" and ls[2][2] == "0",
           "%s refused up front, state never left idle (r %s)" % (what, ls[1][2]))

    # F5 (v1.9.16c bench): the glass after a yes. A keep ask answered yes tells the card's
    # exit to stay on home, whether the exit runs before or after the asker's consume; a no,
    # a timeout and a plain ask hand the glass back; the keep is spent by its one exit.
    ls = lines("I", "A 0 1000 OLDER|b", "K", "Y 500", "O", "O")
    ck(ls[2] == ["KEEP", "1"] and ls[4] == ["OFF", "1", "1"],
       "F5: a yes to a keep ask keeps the glass on home at the card's exit")
    ck(ls[5] == ["OFF", "0", "1"], "F5: the keep is spent by the one exit it was for")
    ls = lines("I", "A 0 1000 OLDER|b", "K", "Y 500", "C", "O")
    ck(ls[4][2] == "2" and ls[5] == ["OFF", "1", "1"],
       "F5: the asker's consume first, the exit after: the glass still stays home")
    ls = lines("I", "A 0 1000 OLDER|b", "K", "N 500", "O")
    ck(ls[4] == ["OFF", "0", "1"], "F5: a no to a keep ask hands the glass back")
    ls = lines("I", "A 0 1000 OLDER|b", "K", "P 2000", "O")
    ck(ls[4] == ["OFF", "0", "1"], "F5: a timed-out keep ask hands the glass back")
    ls = lines("I", "A 0 1000 OLDER|b", "Y 500", "O")
    ck(ls[3] == ["OFF", "0", "1"], "F5: a yes to a plain ask hands the glass back as ever")
    ls = lines("I", "A 0 1000 OLDER|b", "K", "Y 500", "C", "A 600 1000 NEXT|b", "Y 700", "O")
    ck(ls[7] == ["OFF", "0", "1"], "F5: a later plain ask never inherits an earlier keep")
    ls = lines("I", "K", "A 0 1000 T|b", "Y 1", "O")
    ck(ls[1] == ["KEEP", "0"] and ls[4] == ["OFF", "0", "1"],
       "F5: keep with nothing pending marks nothing")
    return fails


# ---- structure lints: the order a host build cannot see --------------------------

def read(path):
    return open(path, encoding="utf-8").read()

def lint_net(bad):
    # OM-F2: the ladder h_ota_body carried moved into the stager verbatim; the
    # lint follows it. The order is the contract, not the file: the same seven
    # orders, the same six needles, the same erase-before-403 rule.
    src = read(os.path.join(ROOT, "main", "net", "orb_ota_stage.c"))
    lo = src.find("static void ota_stage_gate(")
    if lo < 0:
        bad.append("stage: could not locate ota_stage_gate()'s body")
        return
    body = src[lo:]

    def order(a, b, why):
        ia, ib = body.find(a), body.find(b)
        if ia < 0 or ib < 0 or ia > ib:
            bad.append("net order: %r must precede %r — %s" % (a, b, why))

    order("orb_sig_fw_version(ota_mem_read", "esp_ota_begin(s->target",
          "the version comes off the buffered first chunk BEFORE any erase")
    order("orb_version_order(running_v", "esp_ota_begin(s->target",
          "the one version order decides BEFORE any erase")
    # F5: the OTA asks with keep (a yes leaves the glass on home) and parks after that card
    order("orb_confirm_ask_keep(", "s->parked = orb_theme_upload_park_after_card(",
          "the knob answer arrives BEFORE the glass is parked")
    order("e = esp_ota_end(s->h)", "orb_sig_fw_check(",
          "the signature is checked over the fully staged slot")
    order("orb_sig_fw_check(", "e = esp_ota_set_boot_partition(s->target)",
          "nothing becomes bootable before a trusted key has signed it")
    order("esp_partition_erase_range(", "e = esp_ota_set_boot_partition(s->target)",
          "the refusal path erases the staged slot's first sector before any commit line")
    # the erase that answers the VERDICT: search from the check, not from the
    # gate's top — OM-F2 adds earlier SITE erases that answer a failed
    # validation or a damaged offer, and those are the stager's own contract.
    ic = body.find("orb_sig_fw_check(")
    if ic < 0 or body.find("esp_partition_erase_range(", ic) < 0:
        bad.append("net order: the erase answers the verdict, not an earlier failure")
    for needle, why in (
        ("\"403 Forbidden\"", "a signature refusal answers 403"),
        ("not_an_image", "a first chunk with no descriptor answers 400 not_an_image"),
        ("same_version", "the identical stamp answers 409 same_version"),
        ("downgrade_not_confirmed", "a refused or unanswered ask answers 409 downgrade_not_confirmed"),
        ("confirm_busy", "a second concurrent ask answers 409 confirm_busy"),
        ("orb_sigstore_downlog(\"firmware\"", "an allowed downgrade is logged before it proceeds"),
    ):
        if needle not in body:
            bad.append("net: %r missing — %s" % (needle, why))
    # the erase belongs to the refusal branch: between the check and its 403.
    if body.find("esp_partition_erase_range(", body.find("orb_sig_fw_check(")) > body.find("403 Forbidden"):
        bad.append("net: the erase must sit on the refusal path, before the 403 is sent")
    # OM-F2: the caller must stay a caller — no confirm, no ladder of its own.
    net = read(os.path.join(ROOT, "main", "net", "orb_net.c"))
    nlo = net.find("static esp_err_t h_ota_body(")
    nhi = net.find("static esp_err_t h_ota(")
    if nlo < 0 or nhi < 0 or nhi <= nlo:
        bad.append("net: could not locate h_ota_body()'s body")
        return
    nbody = net[nlo:nhi]
    for needle, why in (
        ("orb_confirm_ask(", "the caller never asks the knob itself — F-D2.2"),
        ("orb_sig_fw_check(", "the caller never checks a signature itself"),
        ("esp_ota_begin(", "the caller never opens the slot itself"),
        ("esp_ota_set_boot_partition(", "the caller never commits a slot itself"),
    ):
        if needle in nbody:
            bad.append("net: %r in h_ota_body — %s" % (needle, why))
    for needle in ("orb_ota_stage_begin(", "orb_ota_stage_feed(",
                   "orb_ota_stage_finish(", "orb_ota_stage_abort("):
        if needle not in nbody:
            bad.append("net: h_ota_body must drive the stager through %s" % needle)


def lint_router(bad):
    src = read(os.path.join(ROOT, "main", "input", "input_router.c"))
    # The integration with K2b took K2's names for the shared latch (phys_pressed,
    # phys_lpress): one latch the three cards' gates all read.
    latch = src.find("const int32_t phys_delta   = delta;")
    fold = src.find("const int32_t inj = s_inj_delta;")
    if latch < 0 or fold < 0:
        bad.append("router: the physical latch or the injection fold vanished")
        return
    if latch > fold:
        bad.append("router: phys_delta/phys_pressed/phys_lpress must be latched BEFORE "
                   "the injection fold, or an injected event can answer the card")
    for name in ("const bool    phys_pressed = pressed;", "const bool    phys_lpress  = lpress;"):
        i = src.find(name)
        if i < 0 or i > fold:
            bad.append("router: %r missing before the fold" % name)
    # F21: the gate's poll also marks the card as holding the glass (s_card_held) before it returns
    gate = re.search(r"if \(orb_app_confirm_gate\(phys_delta, phys_pressed, phys_lpress\)\) "
                     r"(?:return;|\{ s_card_held = true; return; \})", src)
    share = src.find("orb_app_share_gate(")
    if not gate:
        bad.append("router: the gate call fed by the three latched names is missing")
    elif share < 0 or gate.start() < share:
        bad.append("router: the confirm gate must come AFTER the share gate")


def lint_menu(bad):
    src = read(os.path.join(ROOT, "main", "menu", "menu_view.c"))
    if not re.search(r"PG_CONFIRM,\s*(?:/\*.*?\*/\s*)?PG_N", src, re.S):
        bad.append("menu: PG_CONFIRM must be appended just before PG_N")
    if "bool menu_view_confirm_gate(int32_t delta, bool press, bool lpress)" not in src:
        bad.append("menu: menu_view_confirm_gate() must be defined")
    for needle in ("orb_confirm_pending(&t, &b, &left)", "orb_confirm_answer(true)",
                   "orb_confirm_answer(false)", "P(PG_CONFIRM)", "repaint();"):
        if needle not in src:
            bad.append("menu: %r missing — the card must read the ask, hold its slot "
                       "while pending, answer it on press/turn/hold, and repaint on "
                       "the edge" % needle)
    # The card is a forced overlay, not a destination: s_pages is the owner's
    # navigable inventory, pinned at twelve rows by the shipped menu suite. The
    # card's slot is zero-filled and the dispatcher reads it as it reads LANDING's.
    if re.search(r"\[PG_CONFIRM\]\s*=", src):
        bad.append("menu: the card must NOT be an s_pages row — the table is the "
                   "owner-navigable inventory and the menu suite pins its rows")
    if "orb_app_install_confirm_gate(menu_view_confirm_gate)" not in src:
        bad.append("menu: menu_view_init must install the card's gate with "
                   "orb_app_install_confirm_gate(menu_view_confirm_gate)")
    hdr = read(os.path.join(ROOT, "main", "menu", "menu_view.h"))
    if "menu_view_confirm_gate" not in hdr:
        bad.append("menu.h: menu_view_confirm_gate must be declared")
    app = read(os.path.join(ROOT, "main", "app", "orb_app.c"))
    if "s_confirm_gate ? s_confirm_gate(delta, press, lpress)" not in app:
        bad.append("orb_app: the confirm gate must answer through the registered "
                   "pointer, not a named view (C6)")
    if re.search(r"menu_view_confirm_gate", app):
        bad.append("orb_app: the registry must not name the menu's gate — it links "
                   "through orb_app_install_confirm_gate only")
    if "void orb_app_install_confirm_gate(bool (*gate)(int32_t, bool, bool))" not in app:
        bad.append("orb_app: orb_app_install_confirm_gate must be defined")


def lint_rest(bad):
    hdr = read(HDR)
    if "#define ORB_CONFIRM_WAIT_MS 60000" not in hdr:
        bad.append("orb_confirm.h: ORB_CONFIRM_WAIT_MS must be 60000")
    for tok in ("ORB_CONFIRM_YES = 1", "ORB_CONFIRM_NO", "ORB_CONFIRM_TIMEOUT", "ORB_CONFIRM_BUSY",
                "ORB_CONFIRM_BAD"):
        if tok not in hdr:
            bad.append("orb_confirm.h: %r missing from the answer enum" % tok)
    sdk = read(os.path.join(ROOT, "sdkconfig.defaults"))
    for line in ("CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT=y",
                 "CONFIG_SECURE_SIGNED_APPS_RSA_SCHEME=y",
                 "# CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT is not set",
                 "# CONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES is not set"):
        if line not in sdk:
            bad.append("sdkconfig.defaults: %r missing" % line)
    cm = read(os.path.join(ROOT, "main", "CMakeLists.txt"))
    for s in ("app/orb_confirm_core.c", "app/orb_confirm.c", "sign/orb_sigstore.c"):
        if '"%s"' % s not in cm:
            bad.append("CMakeLists: %r not registered" % s)
    st = read(os.path.join(ROOT, "main", "sign", "orb_sigstore.c"))
    for s in ('#define SIG_NVS_PARTITION "storage"', '#define SIG_NVS_NAMESPACE "orb.sig"',
              '"downlog"', "DL_VERSION   1"):
        if s not in st:
            bad.append("orb_sigstore.c: %r missing — the blob layout is the contract" % s)
    mn = read(os.path.join(ROOT, "main", "main.c"))
    if mn.count("orb_sigstore_print_downlog()") != 1:
        bad.append("main.c: the downgrade log prints exactly once at boot")


def lint_confirm(bad, glue=None, hdr=None):
    """ki-1: the guard wiring in orb_confirm.c — the order the mutex rules live in,
    which no host build of the pure core can see."""
    if glue is None:
        glue = read(os.path.join(ROOT, "main", "app", "orb_confirm.c"))
    if hdr is None:
        hdr = read(HDR)
    for decl in ("void orb_confirm_install_guard(bool (*enter)(void), void (*leave)(void));",
                 "bool orb_confirm_busy(void);"):
        if decl not in hdr:
            bad.append("orb_confirm.h: %r missing — the guard is the ki-1 contract" % decl)

    # v1.9.9 bench B2: a 16-character title was refused as malformed and the glue answered
    # ORB_CONFIRM_NO, which the studio stores as the owner's decline. The only NO the glue may
    # return is the core's own answer (the knob), in the closing switch.
    if (glue.count("return ORB_CONFIRM_NO;") != 1 or
            "case ORB_CONFIRM_CORE_NO:  return ORB_CONFIRM_NO;" not in glue or
            glue.count("return ORB_CONFIRM_BAD;") != 1):
        bad.append("confirm: a malformed ask must answer ORB_CONFIRM_BAD; NO is the knob's alone")

    # BF §16: the ask and the notice share one body, ask_card; every rule below is its.
    # F5: and the keep ask (the OTA's) is the same ask_card with keep set.
    if (re.search(r"orb_confirm_t orb_confirm_ask\(const char \*title, const char \*body, uint32_t timeout_ms\)\n\{\s*"
                  r"return ask_card\(title, body, timeout_ms, false, false, NULL\);\s*\}", glue) is None or
            re.search(r"orb_confirm_t orb_confirm_notice\(const char \*title, const char \*body, uint32_t timeout_ms\)\n\{\s*"
                      r"return ask_card\(title, body, timeout_ms, true, false, NULL\);\s*\}", glue) is None or
            re.search(r"if \(took\) \*took = false;\s*return ask_card\(title, body, timeout_ms, false, true, took\);",
                      glue) is None):
        bad.append("confirm: orb_confirm_ask and orb_confirm_notice must both be ask_card, nothing else")
    j = glue.find("static orb_confirm_t ask_card(const char *title, const char *body, uint32_t timeout_ms, bool notice,\n"
                  "                              bool keep, bool *took)\n{")
    if j < 0:
        bad.append("confirm: orb_confirm_ask vanished")
        return
    ask = glue[j:glue.index("\n}", j)]
    loop = ask.find("for (;;)")
    e = ask.find("s_guard_enter()")
    m = ask.find("pthread_mutex_lock(&s_mux)")
    held = ask.find("if (held)")
    busy = ask.find("return ORB_CONFIRM_BUSY;", held if held >= 0 else 0)
    core = ask.find("orb_confirm_core_ask(")
    if not (0 <= e < m):
        bad.append("confirm: the ask must call the enter hook BEFORE it takes s_mux "
                   "(the one lock order is s_auth_mu, then the confirm lock)")
    if not (0 <= held < busy < core):
        bad.append("confirm: an enter verdict of true must return ORB_CONFIRM_BUSY before "
                   "the core is touched")
    if loop < 0:
        bad.append("confirm: the ask's wait loop vanished")
    if ask.count("s_guard_leave();") != 4:
        bad.append("confirm: the leave hook must run exactly once on every path that called "
                   "enter (found %d)" % ask.count("s_guard_leave();"))
    last_leave = ask.rfind("s_guard_leave();")
    if not (0 <= last_leave < loop):
        bad.append("confirm: the ask must give the guard's lock back BEFORE the wait loop")

    i = glue.find("bool orb_confirm_busy(void)")
    if i < 0:
        bad.append("confirm: orb_confirm_busy vanished")
    else:
        body = glue[i:glue.index("\n}", i)]
        for want in ("s_asker != NULL",
                     "orb_confirm_core_poll(&s_core, now_us()) == ORB_CONFIRM_CORE_PENDING"):
            if want not in body:
                bad.append("confirm: orb_confirm_busy does not ask %r" % want)
        if not (0 <= body.find("pthread_mutex_lock(&s_mux);") < body.find("s_asker != NULL")
                < body.find("pthread_mutex_unlock(&s_mux)")):
            bad.append("confirm: orb_confirm_busy reads s_asker outside s_mux")

    # F14: the install door's probe answers the ask's own BUSY verdicts without arming —
    # the other cards on their lock first, then the in-flight ask, then the lock back.
    if "bool orb_confirm_would_busy(void);" not in hdr:
        bad.append("orb_confirm.h: orb_confirm_would_busy missing — the F14 probe")
    i = glue.find("bool orb_confirm_would_busy(void)")
    if i < 0:
        bad.append("confirm: orb_confirm_would_busy vanished")
    else:
        body = glue[i:glue.index("\n}", i)]
        ui = body.find("strcmp(me, ORB_CONFIRM_UI_TASK) == 0) return true;")
        e = body.find("s_guard_enter()")
        b = body.find("held || orb_confirm_busy()")
        lv = body.find("s_guard_leave();")
        if not (0 <= ui < e < b < lv):
            bad.append("confirm: orb_confirm_would_busy must refuse the LVGL task, ask the other "
                       "cards, then the in-flight ask, then give the guard's lock back")
        if body.count("s_guard_leave();") != 1 or "orb_confirm_core_ask(" in body \
                or "s_asker =" in body:
            bad.append("confirm: orb_confirm_would_busy must leave the guard once and arm nothing")


# ki-1: each lint above has its mutant, applied to the real orb_confirm.c text and
# re-linted. The core's mutants are the table above; these bite the glue.
GLUE_MUTATIONS = [
    ("the ask never asks the other cards", "s_guard_enter ? s_guard_enter() : false",
     "false                                /* mutate: the guard is never consulted */"),
    ("an ask arms under a pairing card", "if (held) {", "if (0) {   /* mutate */"),
    ("the malformed-ask path keeps the guard's lock",
     "        s_guard_leave();\n        return ORB_CONFIRM_BAD;", "        return ORB_CONFIRM_BAD;"),
    ("a malformed ask reads as the owner's no (v1.9.9 bench B2)",
     "        s_guard_leave();\n        return ORB_CONFIRM_BAD;", "        s_guard_leave();\n        return ORB_CONFIRM_NO;"),
    ("the ask holds s_auth_mu through the knob wait",
     "    s_guard_leave();                            /* never hold s_auth_mu through the wait */\n",
     ""),
    ("orb_confirm_busy reads the asker outside the lock",
     "bool orb_confirm_busy(void)\n{\n    pthread_mutex_lock(&s_mux);",
     "bool orb_confirm_busy(void)\n{\n    const bool early = s_asker != NULL;\n"
     "    pthread_mutex_lock(&s_mux);\n    (void)early;"),
    ("the F14 probe never asks the other cards", "const bool busy = held || orb_confirm_busy();",
     "const bool busy = orb_confirm_busy(); (void)held;"),
    ("the F14 probe keeps the guard's lock",
     "    const bool busy = held || orb_confirm_busy();\n    s_guard_leave();",
     "    const bool busy = held || orb_confirm_busy();"),
]


def run_glue_mutations():
    """Weaken one line of the guard wiring; the lint above must notice."""
    src = read(os.path.join(ROOT, "main", "app", "orb_confirm.c"))
    hdr = read(HDR)
    fails = 0
    for what, old, new in GLUE_MUTATIONS:
        if src.count(old) != 1:
            print("FAIL  glue mutant anchor stale (%d): %r" % (src.count(old), old[:60]))
            fails += 1
            continue
        bad = []
        lint_confirm(bad, glue=src.replace(old, new, 1), hdr=hdr)
        if not bad:
            print("FAIL  glue mutant survives: %s" % what)
            fails += 1
        else:
            print("ok    glue mutant bites: %s" % what)
    return fails


def lint_all():
    bad = []
    lint_net(bad)
    lint_router(bad)
    lint_menu(bad)
    lint_rest(bad)
    lint_confirm(bad)
    return bad


def run_mutations(exe_src):
    """Each mutation must turn at least one check red — or the check is theatre."""
    fails = 0
    for old, new in MUTATIONS:
        if old not in exe_src:
            print("FAIL  mutation source line vanished: %r" % old[:60])
            fails += 1
            continue
        mutated = exe_src.replace(old, new, 1)
        with tempfile.TemporaryDirectory() as d:
            try:
                exe = build(mutated, read(HDR), d)
            except SystemExit:
                print("FAIL  mutant does not compile: %r" % old[:60])
                fails += 1
                continue
            if checks(exe, quiet=True) == 0:
                print("FAIL  mutant survives: %r" % old[:60])
                fails += 1
            else:
                print("ok    mutant bites: %s" % old[:55])
    return fails


# ---- Layout E: the 413 an image too large for the spare slot hears ------------------

TOO_LARGE_MAIN = r"""
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
int main(int argc, char **argv)
{
    (void)argc;
    char m[OTA_TOO_LARGE_BYTES];
    ota_too_large_body(m, sizeof m, (uint32_t)strtoul(argv[1], 0, 0), (uint32_t)strtoul(argv[2], 0, 0));
    fputs(m, stdout);
    return 0;
}
"""


def too_large_checks():
    """docs/specs/layout-e-design.md §4b: compile ota_too_large_body() out of the
    stager (OM-F2: it moved there with the ladder) on its own and read what a
    Layout D orb (2.75 MB slot) and a Layout E one (3.5 MB) answer."""
    import json
    src = read(os.path.join(ROOT, "main", "net", "orb_ota_stage.c"))
    fails = 0

    def ck(cond, what):
        nonlocal fails
        print(("ok    " if cond else "FAIL  ") + what)
        fails += 0 if cond else 1

    d_ = re.search(r"#define OTA_TOO_LARGE_BYTES \d+\n", src)
    lo = src.find("static void ota_too_large_body(")
    hi = src.find("\n}\n", lo)
    if not d_ or lo < 0 or hi < 0:
        ck(False, "too large: could not locate ota_too_large_body() and its buffer size")
        return fails
    unit = "#include <stdio.h>\n#include <stdint.h>\n" + d_.group(0) + src[lo:hi + 3] + TOO_LARGE_MAIN
    with tempfile.TemporaryDirectory() as d:
        c, exe = os.path.join(d, "t.c"), os.path.join(d, "t")
        open(c, "w").write(unit)
        r = subprocess.run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wformat-truncation=2",
                            "-o", exe, c], capture_output=True, text=True)
        if r.returncode:
            ck(False, "too large: ota_too_large_body() does not compile alone:\n" + r.stderr)
            return fails
        for size, mx, layout in ((0x2D0000, 0x2C0000, "D, an image 64 KB past its slot"), (0xFFFFFFFF, 0x380000, "E, the widest numbers")):
            out = subprocess.run([exe, str(size), str(mx)], capture_output=True, text=True).stdout
            try:
                j = json.loads(out)
            except ValueError:
                ck(False, "too large (%s): the body is not JSON: %r" % (layout, out))
                continue
            ck(j.get("error") == "too large" and j.get("max") == mx,
               "too large (%s): error and max, as every firmware since v1.2 answers" % layout)
            ck(j.get("size") == size and ("%u bytes" % size) in j.get("detail", "")
               and ("holds %u" % mx) in j.get("detail", ""),
               "too large (%s): the image's size and the slot's, in the sentence" % layout)
            ck("USB cable" in j.get("detail", "") and "stay" in j.get("detail", ""),
               "too large (%s): the sentence sends the owner to the cable, and says what stays" % layout)
    ia, ib, ic = (src.find("ota_too_large_body(m"), src.find("s_ota_busy = true"),
                  src.find("esp_ota_begin(s->target"))
    ck(0 <= ia < ib < ic, "too large: refused before the door is taken and before any erase")
    return fails


def main():
    src = read(CORE)
    fails = 0
    bad = lint_all()
    if bad:
        fails += len(bad)
        for b in bad:
            print("FAIL  lint: " + b)
    else:
        print("ok    lints: h_ota_body order (version-before-erase, signature-before-commit, "
              "erase-on-refusal), router latch-before-fold and gate-after-share, "
              "PG_CONFIRM placement, ask contract, sdkconfig, CMake, sigstore layout, one boot print, "
              "ki-1 guard order (enter before s_mux, busy on held, leave before the wait)")
    with tempfile.TemporaryDirectory() as d:
        exe = build(src, read(HDR), d)
        fails += checks(exe)
    fails += too_large_checks()
    if "--mutations" in sys.argv:
        fails += run_mutations(src)
        fails += run_glue_mutations()
    print("\nhost_confirm_test: %d failed" % fails)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
