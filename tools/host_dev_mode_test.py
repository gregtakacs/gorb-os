#!/usr/bin/env python3
"""
host_dev_mode_test.py - K1.4 (developer mode on the orb) lint suite, in the style of
tools/host_app_seal_test.py's `lint_repo`.

This is the contract gate that `tools/host_menu_test.py`'s lifted-UI compile CANNOT
enforce: the lifted page is compiled against stubs, so in that harness
`orb_sigstore_set_devmode()` is a no-op and every knob press is reported as a real
one. A commit could therefore drop the dev-mode write, arm the confirmation row on an
INJECTED press, or let the DEV badge appear on a non-boot transition - and still pass
every UI test. These checks pin the behaviour the screen test cannot see:

  lint_devmode_toggle_api            the sigstore owns the flag: one setter, the ns it
                                     opens, the key it writes, and one user-facing caller
  lint_menu_row_page_and_badge       DEVELOPER is a top row after APPS, PG_DEV is a wired
                                     page, and the badge is boot-gated on the flag with
                                     its keep-out box claimed
  lint_arm_confirm_need_real_press   both halves of the confirmation require
                                     input_router_press_physical(), and a turn, a
                                     navigation or a long press disarms
  lint_restart_and_failed_write      the restart goes through orb_jobs_reboot_soon and
                                     the row only flips on an accepted write
  lint_status_dev_mode               /api/v1/status carries the boolean `dev_mode` in
                                     both frames, the frame-size comment is TRUE (the
                                     figures are recomputed here from h_status()'s own
                                     format strings, lifted from orb_net.c), and the
                                     hub's status double mirrors both frames' key sets
                                     exactly, as the hub's contract test demands
  lint_router_press_physical         the accessor reports the encoder's own press, set
                                     before the injection fold and cleared at both ends
                                     of a poll
  lint_repo                          the flag's namespace and partition are the ones the
                                     factory-reset path erases, and no LAN/serial path
                                     toggles it
  lint_facts_against_build           cross-check against the IDF build dir when one exists

That last check is what keeps the h_status comment honest without a bench: the comment
states two byte counts and a reject bound, and this file recomputes all three from the
shipped format strings themselves, so a frame that grows past its stated figure goes red
in review instead of on the network. Nothing is copied into a harness, because a copy is
exactly the thing that drifts. tests/fixtures is outside this step's scope, which is why
the measurement lives here rather than in a fixture.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

# The repo root, so this suite works from anywhere (make, CI).
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The menu source, in full: the arm/confirm gate lives in the page's action hook.
MENU = open(os.path.join(ROOT, "main", "menu", "menu_view.c")).read()

# The lifted window: THE SAME boundary regex host_menu_test.py uses (it is what that
# harness compiles, so it is what a page-lint may read). Keep in lockstep with the
# `static const menu_row_t s_top[]` lift in that file.
MENU_WIN = re.search(
    r"static const menu_row_t s_top\[\][\s\S]*?static const char \*hint_about\(void\)[^\n]*\n",
    MENU)
assert MENU_WIN, ("host_dev_mode_test: the region from `s_top[]` to `hint_about()` is gone "
                  "from main/menu/menu_view.c")
MENU_WINDOW = MENU_WIN.group(0)

SIGSTORE = open(os.path.join(ROOT, "main", "sign", "orb_sigstore.c")).read()
SIG_HDR = open(os.path.join(ROOT, "main", "sign", "orb_sigstore.h")).read()
ROUTER = open(os.path.join(ROOT, "main", "input", "input_router.c")).read()
ROUTER_H = open(os.path.join(ROOT, "main", "input", "input_router.h")).read()
NET = open(os.path.join(ROOT, "main", "net", "orb_net.c")).read()

# The hub's status double. It is in this step's scope because h_status is: the hub's
# own contract test (tools/orb-manager/device_contract_test.go) fails when the firmware
# formats a key the fake omits, so a new /api/v1/status field costs a key here too.
ORBFAKE = os.path.join(ROOT, "tools", "orb-manager", "internal", "orbfake", "device.go")
BADGE = open(os.path.join(ROOT, "main", "app", "orb_dev_badge.c")).read()
MAIN_C = open(os.path.join(ROOT, "main", "main.c")).read()
JOBS = open(os.path.join(ROOT, "main", "app", "orb_jobs.c")).read()
GFX_H = open(os.path.join(ROOT, "main", "gfx", "orb_gfx.h")).read()
SDKCONFIG = open(os.path.join(ROOT, "sdkconfig.defaults")).read()

# The poll timer's body, lifted the same way host_menu_test lifts functions: the press
# latch lives there and nowhere else.
POLL_FN = re.search(r"static void poll_timer_cb\(.*?\n\}\n", ROUTER, re.S).group(0)


def check(cond, msg):
    if cond:
        print(f"  ok   {msg}")
        return 1
    print(f"  FAIL {msg}")
    return 0


def run_all(checks):
    passed = ran = 0
    for fn in checks.values():
        ran += 1
        passed += 1 if fn() else 0
    print(f"{passed}/{ran} dev-mode lint checks passed")
    return 0 if passed == ran else 1


def fn_body(src, signature):
    """The full definition of `signature`, whether it opens its brace on the signature
    line (menu_view.c's style) or on its own line (the sigstore's)."""
    m = re.search(re.escape(signature) + r"[\s\S]{0,3}?\{[\s\S]*?\n\}\n", src)
    return m.group(0) if m else ""


def c_files(rel="main"):
    """Every .c under `rel`, as (repo-relative path, source)."""
    out = []
    for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, rel)):
        dirnames[:] = [d for d in dirnames if d != "include"]
        for f in sorted(filenames):
            if f.endswith(".c"):
                p = os.path.join(dirpath, f)
                out.append((os.path.relpath(p, ROOT), open(p, errors="replace").read()))
    return out


# ---------------------------------------------------------------------------
# lint_devmode_toggle_api
#
# The flag is the verifier's own NVS record, so only the sigstore may touch it: the
# row writes through `orb_sigstore_set_devmode()`, which opens the same `orb.sig`
# handle on `storage` every other key pays for. The menu, the badge and the net stack
# must not reach past the API, and the getter must not grow a cache - the DEVELOPER
# row and h_status both read the flag live, and a cached copy would let the row's
# label and the hub's answer disagree.
# ---------------------------------------------------------------------------

SETTER = "esp_err_t orb_sigstore_set_devmode(bool on)"

def lint_devmode_toggle_api():
    n = t = 0
    body = fn_body(SIGSTORE, SETTER)
    t += 1; n += check(bool(body),
                       "orb_sigstore.c defines `esp_err_t orb_sigstore_set_devmode(bool on)`")
    if not body:
        return False
    t += 1; n += check(re.search(r"nvs_open_sig\(\s*&\s*\w+\s*,\s*true\s*\)", body),
                       "the setter opens the sig store read-write through nvs_open_sig(.., true)")
    t += 1; n += check(re.search(r"nvs_set_u8\(\s*\w+\s*,\s*SIG_KEY_DEVMODE\s*,\s*\(uint8_t\)\s*\(\s*on\s*\?\s*1\s*:\s*0\s*\)\s*\)", body),
                       "the setter stores the u8 under SIG_KEY_DEVMODE (`devmode`)")
    t += 1; n += check(re.search(r"if\s*\(\s*e\s*==\s*ESP_OK\s*\)\s*\{[\s\S]{0,140}?nvs_commit", body),
                       "the setter commits only an accepted write")
    t += 1; n += check(re.search(r"nvs_close\(\s*\w+\s*\)", body) and
                       re.search(r"return\s+e\s*;", body),
                       "the setter closes its handle and reports the store's own answer")
    t += 1; n += check(re.search(r'ESP_LOGW\([^,]+,\s*"developer mode %s \(knob\)"', body),
                       "the setter logs the change at WARN with the spec's words "
                       "(`developer mode on|off (knob)`)")
    t += 1; n += check(re.search(r"if\s*\(\s*!nvs_open_sig[\s\S]{0,80}?return\s+ESP_ERR_NOT_FOUND", body),
                       "a sig store that will not open is refused (ESP_ERR_NOT_FOUND), not "
                       "half-written - the row has words for exactly this answer")
    t += 1; n += check("g_ctx" not in body and "s_devmode" not in body,
                       "the setter caches nothing: the flag the verifier reads stays the "
                       "NVS record, so the row and the hub cannot disagree mid-run")

    get_body = fn_body(SIGSTORE, "bool orb_sigstore_devmode(void)")
    t += 1; n += check(bool(get_body) and
                       re.search(r"nvs_open_from_partition\(\s*SIG_NVS_PARTITION,\s*SIG_NVS_NAMESPACE,\s*\n?\s*NVS_READONLY", get_body) and
                       re.search(r"nvs_get_u8\(\s*\w+\s*,\s*SIG_KEY_DEVMODE\s*,", get_body),
                       "orb_sigstore_devmode() opens the pinned namespace read-only and re-reads "
                       "SIG_KEY_DEVMODE on every call (a missing key is off, never stale)")

    t += 1; n += check(re.search(r"\besp_err_t\s+orb_sigstore_set_devmode\s*\(\s*bool\s+\w*\s*\)\s*;", SIG_HDR),
                       "orb_sigstore.h declares the setter (it is public API)")
    t += 1; n += check(re.search(r"The Settings > DEVELOPER row is the only caller", SIG_HDR),
                       "orb_sigstore.h states the one caller in the comment a user reads first")

    callers = sorted(p for p, src in c_files()
                     if re.search(r"\borb_sigstore_set_devmode\s*\(", src))
    t += 1; n += check(set(callers) <= {"main/sign/orb_sigstore.c", "main/menu/menu_view.c"},
                       "only the sigstore's definition and the DEVELOPER row name the setter: "
                       f"{callers}")
    toggle = re.search(r"orb_sigstore_set_devmode\(\s*![\w.]+\s*\)", MENU)
    t += 1; n += check(bool(toggle) and "s_dev_on_at_arm" in toggle.group(0),
                       "the menu toggles the flag (setter called with `!s_dev_on_at_arm`: "
                       "off->on and on->off through one path, the flag as the arm found it)")
    for name, src in (("orb_dev_badge.c", BADGE), ("orb_net.c", NET), ("main.c", MAIN_C)):
        t += 1; n += check(not re.search(r"orb_sigstore_set_devmode\s*\(", src),
                           f"{name} never writes the flag (no LAN, serial or boot path toggles it)")
    t += 1; n += check(not re.search(r"\bnvs_open\w*\s*\(", MENU_WINDOW),
                       "the lifted menu window reaches for no NVS handle (the sigstore owns the flag)")
    t += 1; n += check(not re.search(r"\bnvs_open\w*\s*\(", BADGE),
                       "the badge opens no NVS handle of its own - it reads the flag through the API")
    return n == t


# ---------------------------------------------------------------------------
# lint_menu_row_page_and_badge
#
# The row, the page wiring, and the badge's construction rules. The badge's whole
# security meaning is that it mirrors what the verifier enforced AT BOOT: it must be
# created exactly when `orb_sigstore_devmode()` is set there, live on the top layer so
# nothing covers it, and claim its box in the keep-out registry so no other widget is
# allowed to obscure it.
# ---------------------------------------------------------------------------

def lint_menu_row_page_and_badge():
    n = t = 0

    # DEVELOPER is a physical row on the top page, directly after APPS.
    top_rows = re.search(r"s_top\[\] = \{(.*?)\};", MENU, re.S).group(1)
    labels = re.findall(r'\{\s*"([A-Z ]+)",\s*(PG_\w+),\s*NULL\s*\}', top_rows)
    t += 1; n += check(("DEVELOPER", "PG_DEV") in labels,
                       f"the top page has the row {{ \"DEVELOPER\", PG_DEV, NULL }}: {labels}")
    app_i = next((i for i, (_, pg) in enumerate(labels) if pg == "PG_APPS"), -1)
    dev_i = next((i for i, (_, pg) in enumerate(labels) if pg == "PG_DEV"), -1)
    t += 1; n += check(dev_i == app_i + 1,
                       "DEVELOPER sits directly after APPS (the spec fixes its place, and "
                       "every back_cur into the run above keeps its number)")

    # And a wired page: two rows, a title, a hint, an action - in the lifted window,
    # so host_menu_test's harness compiles and walks exactly this code.
    t += 1; n += check("PG_DEV" in MENU, "PG_DEV exists in the page enum")
    for fn in ("rows_dev", "label_dev", "title_dev", "hint_dev", "act_dev"):
        t += 1; n += check(re.search(r"\b" + fn + r"\b", MENU_WINDOW),
                           f"{fn}() sits inside the lifted window (the UI harness runs it)")
    t += 1; n += check(re.search(r"static int rows_dev\(void\)\s*\{\s*return 2\s*;?\s*\}", MENU_WINDOW),
                       "rows_dev() is exactly two rows: the mode row and back")
    t += 1; n += check('"developer mode:  %s"' in MENU_WINDOW,
                       "the mode row renders the `developer mode:  ` label")
    t += 1; n += check('"<- back"' in MENU_WINDOW, "the page ends with the `<- back` row")
    t += 1; n += check(re.search(r'static const char \*title_dev\(void\)\s*\{\s*return "DEVELOPER";', MENU_WINDOW),
                       "title_dev() is the DEVELOPER title")
    t += 1; n += check(re.search(r'static const char \*hint_dev\(void\)\s*\{\s*return "rotate: choose   push: change";', MENU_WINDOW),
                       "hint_dev() is `rotate: choose   push: change`")
    t += 1; n += check(re.search(r'\*sel_hi\s*=\s*on;', MENU_WINDOW) and
                       re.search(r'\*sel_hi\s*=\s*!s_dev_restarting\s*&&\s*!s_dev_err;', MENU_WINDOW),
                       "the at-rest row highlights the switch's own word when the mode is on, "
                       "and a transient prompt never claims the highlight")
    table = re.search(r"\[PG_DEV\]\s*=\s*\{([\s\S]*?)\},\n", MENU)
    t += 1; n += check(bool(table), "PG_DEV has a page-table entry")
    if table:
        for fn in ("rows_dev", "label_dev", "title_dev", "hint_dev", "act_dev"):
            t += 1; n += check(fn in table.group(1), f"the PG_DEV table entry wires {fn}()")
        t += 1; n += check(".back_to = PG_TOP" in table.group(1) and ".back_cur = 5" in table.group(1),
                           "back from DEVELOPER lands on the top page's DEVELOPER row (5, under K2's PAIRED)")
    t += 1; n += check(re.search(r"\(1u << PG_DEV\)", MENU) is None,
                       "PG_DEV is not pos-restorable: the arm it would restore into belongs "
                       "to a boot, not to a session (and the flag only changes across one)")
    return n == t
# ---------------------------------------------------------------------------
# lint_badge_widget
#
# The badge alone: what it is built from, where it is parented, and the fact that
# only a boot with the flag set ever creates it. Split out from the page lint because
# its checks are about the glass, not the menu.
# ---------------------------------------------------------------------------

BADGE_INIT = "esp_err_t orb_dev_badge_init(void)"


def lint_badge_widget():
    n = t = 0
    body = fn_body(BADGE, BADGE_INIT)
    t += 1; n += check(bool(body), "orb_dev_badge_init() exists with a lintable body")
    if not body:
        return False
    t += 1; n += check(re.search(r"if\s*\(\s*!orb_sigstore_devmode\(\)\s*\)\s*return\s+ESP_ERR_NOT_FOUND;", body),
                       "the badge returns at once unless orb_sigstore_devmode() is set at boot "
                       "(never shown on a non-boot transition - a mid-run toggle restarts)")
    t += 1; n += check(re.search(r"lv_layer_top\s*\(\s*\)", body),
                       "the badge is parented to lv_layer_top()")
    t += 1; n += check(re.search(r"lv_obj_set_clickable\(\s*\w+\s*,\s*false\s*\)", body),
                       "the badge is created non-clickable (it swallows no touches)")
    t += 1; n += check(re.search(r"lv_obj_set_floating\(\s*\w+\s*,\s*true\s*\)", body),
                       "the badge floats (the top-layer scroll containers cannot scroll it away)")
    t += 1; n += check(not re.search(r"\blv_obj_(add|remove)_flag\s*\(", body),
                       "the badge spells its flags with the per-flag setters: this lvgl "
                       "deprecates lv_obj_add_flag/lv_obj_remove_flag, and the K1 build gate "
                       "fails on a new warning in a new file")
    t += 1; n += check(re.search(r"gfx_keepout_set\(\s*GFX_KO_DEV\s*,", body),
                       "the badge claims its box through gfx_keepout_set(GFX_KO_DEV, ...) - "
                       "no other widget may be placed over it")
    t += 1; n += check(re.search(r"lv_label_set_text\(\s*\w+\s*,\s*\"DEV\"\s*\)", body),
                       "the badge is literally `DEV`")
    t += 1; n += check(re.search(r"lv_obj_set_style_text_color\(\s*\w+\s*,\s*lv_color_white\(\)\s*,\s*0\s*\)", body),
                       "the badge glyph is white")
    t += 1; n += check(re.search(r"lv_obj_set_style_bg_color\(\s*\w+\s*,\s*lv_color_make\(\s*0xC6\s*,\s*0x28\s*,\s*0x28\s*\)\s*,\s*0\s*\)", body),
                       "the badge background is the fixed warning red 0xC62828 (spelled as the "
                       "three bytes this lvgl's lv_color_make takes)")
    m = re.search(r"&lv_font_montserrat_(\d+)", body)
    t += 1; n += check(bool(m), "the badge sets a font explicitly (an inherited montserrat "
                                "is compiled out and would render nothing)")
    if m:
        t += 1; n += check(f"CONFIG_LV_FONT_MONTSERRAT_{m.group(1)}=y" in SDKCONFIG,
                           f"the face it sets (montserrat_{m.group(1)}) is one this firmware "
                           "actually builds - sdkconfig.defaults ships 14, 18, 28 and 48 and "
                           "the spec's 20 is not among them (DEVIATION, documented at the top "
                           "of main/app/orb_dev_badge.c)")
    t += 1; n += check(re.search(r"lv_obj_align\(\s*\w+\s*,\s*LV_ALIGN_TOP_MID\s*,\s*0\s*,\s*DEV_TOP\s*\)", body)
                       and re.search(r"#define\s+DEV_TOP\s+24\b", BADGE),
                       "the badge is centred on the top edge, 24 px down (the spec's placement)")
    t += 1; n += check("gfx_keepout_hide" not in body,
                       "nothing in the badge's own file hides it (the badge never comes down "
                       "while the mode is on: init() is its only creator)")

    # Created once, from main.c at boot, after the carousel like every other top-layer widget.
    t += 1; n += check("orb_dev_badge_init" in MAIN_C,
                       "main.c creates the badge (a flag set at boot gets its badge at boot)")
    t += 1; n += check(MAIN_C.find("orb_dev_badge_init") > MAIN_C.find("orb_carousel_init"),
                       "main.c creates the badge after orb_carousel_init()")
    t += 1; n += check(re.search(r"if\s*\(\s*orb_sigstore_devmode\(\)\s*\)\s*\n\s*\(void\)orb_dev_badge_init\(\);", MAIN_C),
                       "main.c creates it behind an orb_sigstore_devmode() boot gate and ignores "
                       "the answer (a dial that cannot paint a badge must still boot)")

    # The keep-out kind exists, and sits before GFX_KO_N: after the count it would be
    # unallocated, and inserted earlier it renumbers ids the host harnesses pin.
    kinds = re.findall(r"GFX_KO_(\w+)", re.search(r"enum \{ GFX_KO_[^}]*\};", GFX_H).group(0))
    # O3 appended LINK (Studio Mode's mark) after DEV, so DEV keeps its id, 2, ahead of the count.
    t += 1; n += check("DEV" in kinds and kinds[:3] == ["CHIP", "CREDIT", "DEV"] and
                       kinds.index("DEV") < kinds.index("N") and kinds[-1] == "N",
                       f"GFX_KO_DEV is a gfx_keepout_kind_t placed before GFX_KO_N: {kinds}")

    # Built, and reachable only through the paths the spec allows.
    cmakelists = open(os.path.join(ROOT, "main", "CMakeLists.txt")).read()
    t += 1; n += check("app/orb_dev_badge.c" in cmakelists,
                       "main/CMakeLists.txt adds app/orb_dev_badge.c to the component sources")
    return n == t
# ---------------------------------------------------------------------------
# lint_arm_confirm_need_real_press
#
# Spec: two PHYSICAL presses of the encoder switch on the row. The latch
# `input_router_press_physical()` is the only thing that tells a knob from an
# `orb.inject` frame - and host_menu_test's stub answers whatever a check asks for, so
# only this lint can see whether the shipped code consults it, and on BOTH halves of
# the interaction. An arm that accepts injection is the bug this whole file exists for.
# ---------------------------------------------------------------------------

ACT_DEV = "static void act_dev(int row)"


def lint_arm_confirm_need_real_press():
    n = t = 0
    act = fn_body(MENU, ACT_DEV)
    t += 1; n += check(bool(act), "act_dev(int row) exists - the page's one action hook")
    if not act:
        return False

    # ONE gate at the top of the hook covers both halves: the arm and the commit both
    # sit below it, so no ordering of the two presses can reach the write un-physics'd.
    gate = re.search(r"if\s*\(\s*!input_router_press_physical\(\)\s*\)\s*\{([\s\S]*?)\n    \}\n", act)
    t += 1; n += check(bool(gate),
                       "the hook requires input_router_press_physical() (an orb.inject or "
                       "h_screen press never starts nor completes a developer-mode confirmation)")
    if not gate:
        return False
    t += 1; n += check("dev_disarm();" in gate.group(1),
                       "an injected press DISARMS rather than leaving a pending arm standing")
    after = act[gate.end():]
    t += 1; n += check("orb_sigstore_set_devmode" in after,
                       "the setter call sits below the physical-press gate (both halves of the "
                       "two-press rule are gated by it, not just the first)")
    t += 1; n += check(re.search(r"orb_jobs_reboot_soon\(\s*\"developer mode\"\s*\)", after),
                       "the restart goes through orb_jobs_reboot_soon(\"developer mode\")")

    # The arm is a state machine with exactly the two states the spec describes: it
    # fires only from rest, and the first press is the ASK, never the write.
    t += 1; n += check(re.search(r"if\s*\(\s*s_dev_arm\s*!=\s*0\s*\)\s*\{", after) and
                       re.search(r"s_dev_arm\s*=\s*0;", after),
                       "the arm fires only from the unarmed row (no double-arm state machine)")
    t += 1; n += check(re.search(r"s_dev_on_at_arm\s*=\s*orb_sigstore_devmode\(\);", after),
                       "the first press records the flag as it stands, so the ask and the "
                       "toggle cannot be split by a change made elsewhere")
    t += 1; n += check("s_dev_err = false;" in after and "s_dev_restarting = false;" in after,
                       "arming clears the last answer, so a fresh ask is never painted over the "
                       "previous confirm's words")
    t += 1; n += check(act.index("orb_sigstore_set_devmode") < act.index("orb_jobs_reboot_soon"),
                       "the restart is queued only after the write, never before it")

    # Every way of leaving the row kills the pending arm. The shipped shell cancels all
    # its arms in one place (unarm_arms), which the cursor path, the page's enter hook
    # and the hold all call; the developer arm hangs off that one function, and go_to
    # disarms directly because navigation does not run the cursor path.
    unarm = fn_body(MENU, "static void unarm_arms(void)")
    t += 1; n += check("dev_disarm();" in unarm,
                       "unarm_arms() disarms developer mode - so a detent, an entry into APPS "
                       "and the hold all cancel the pending confirmation")
    t += 1; n += check(unarm.count("dev_disarm();") == 1,
                       "and exactly one place in it does so (the disarm is not scattered)")
    t += 1; n += check("dev_disarm();" in fn_body(MENU, "static void go_to(int to, int cur)"),
                       "go_to() disarms (navigating away from DEVELOPER cancels the pending "
                       "confirmation even where the cursor path does not run)")
    disarm_body = fn_body(MENU, "static void dev_disarm(void)")
    t += 1; n += check(bool(disarm_body) and MENU.count("dev_disarm();") >= 3,
                       f"dev_disarm() is the one named cancellation, called from "
                       f"{MENU.count('dev_disarm();')} places (the arms are not cleared by hand)")
    t += 1; n += check(re.search(r"static void dev_disarm\(void\)\n\{\n\s*s_dev_arm\s*=\s*-1;", MENU),
                       "dev_disarm() returns the state to rest (-1), the at-rest value")
    long_fn = fn_body(MENU, "bool menu_view_opt_long(void)")
    t += 1; n += check("unarm_arms();" in long_fn[long_fn.find("input_router_menu_exit") - 400:]
                       if "input_router_menu_exit" in long_fn else False,
                       "the hold's own leaving runs unarm_arms() before it exits, so a long "
                       "press disarms the developer row too")
    return n == t
# ---------------------------------------------------------------------------
# lint_restart_and_failed_write
#
# The row flips to `restarting...` ONLY when the NVS write was accepted. A refused or
# failed write must leave the flag, the row text and the restart exactly as they were:
# the failure text is `could not save; nothing changed`, and it is a render of a state
# (`s_dev_err`), not an accident of the previous frame.
# ---------------------------------------------------------------------------

def lint_restart_and_failed_write():
    n = t = 0
    act = fn_body(MENU, ACT_DEV)
    t += 1; n += check(bool(act), "act_dev(int row) exists")
    if not act:
        return False
    fail = re.search(r"if\s*\(\s*e\s*!=\s*ESP_OK\s*\)\s*\{([\s\S]*?)\n    \}\n", act)
    t += 1; n += check(bool(fail), "the confirm branch tests the setter's own return")
    if fail:
        t += 1; n += check("s_dev_err = true;" in fail.group(1),
                           "the failure branch sets s_dev_err (the state the error text renders from)")
        t += 1; n += check("return;" in fail.group(1),
                           "the failure branch returns before any flip or restart (nothing changed)")
        t += 1; n += check("orb_jobs_reboot_soon" not in fail.group(1),
                           "a refused write queues no restart")
        tail = act[act.index(fail.group(0)) + len(fail.group(0)):]
        t += 1; n += check(re.search(r"s_dev_restarting\s*=\s*true;", tail) and
                           re.search(r"orb_jobs_reboot_soon\(\s*\"developer mode\"\s*\)", tail),
                           "the accepted-write branch alone flips the row to `restarting...` "
                           "and queues the restart")
    t += 1; n += check(re.search(r"\"restarting\.\.\.\"", MENU_WINDOW),
                       "`restarting...` renders in the lifted window, not just the mutation harness")
    t += 1; n += check('"could not save; nothing changed"' in MENU_WINDOW,
                       "a failed write renders `could not save; nothing changed`")
    t += 1; n += check("s_dev_arm = -1;" in act[:act.index("if (e != ESP_OK")],
                       "the ask is spent on both answers: a refusal is a moment, not a state "
                       "the row stays armed in")

    # The restart is the sanctioned one-minute job, run off the UI task; the menu task
    # never calls esp_restart() itself (the paint would never reach the glass).
    t += 1; n += check(re.search(r"esp_err_t orb_jobs_reboot_soon\(const char \*why\)", JOBS),
                       "orb_jobs.c owns orb_jobs_reboot_soon(const char *why)")
    t += 1; n += check(re.search(r"esp_restart\s*\(\s*\)", JOBS),
                       "and it is there that esp_restart() runs - off the menu task, after "
                       "the repaint lands")
    t += 1; n += check("esp_restart" not in MENU,
                       "menu_view.c never calls esp_restart() directly (a restart from the "
                       "UI task loses the frame that tells the owner what happened)")
    return n == t
# ---------------------------------------------------------------------------
# lint_status_dev_mode
#
# Spec: `dev_mode` in GET /api/v1/status, and the frame-size comment above the buffer
# kept TRUE rather than restated. h_status() builds each frame with one snprintf and a
# run of adjacent literals, so the honest way to re-measure a frame after a field joins
# it is to read that snprintf's own format string: this lint lifts the literal run out
# of orb_net.c (comments and #if lines stripped, because the rationale sits between the
# literals), replaces every conversion with the widest value that field can hold, and
# compares the result with the figures the comment states. Nothing is restated, so
# nothing can drift - and an unknown conversion fails the run rather than measuring as
# zero. tests/fixtures is outside this step's scope, which is why the measurement lives
# here rather than in a fixture.
# ---------------------------------------------------------------------------

SPEC_RE = re.compile(r"%[-+ #0-9.]*?(?:hh|h|ll|l|z|j)?([diuxXfFeEcpso])")
STR_RE = re.compile(r'"((?:\\.|[^"\\])*)"')

# The widest value a status conversion can carry. Integers at their type's decimal
# maximum: the widest the shipped field can render, not the commonest. Strings at the
# longest the frame can hold - 40 B is the zone table's longest name (fw is esp_app_desc's
# 32 + NUL, name is NET_NAME_MAX, the longest wifi_reason_name is 18) - and the two
# spliced blobs carry their own buffers' sizes instead. A conversion type missing from
# this table fails the run: under-measuring a frame is how the comment ends up a lie.
WIDTH = {"d": 11, "i": 11, "u": 10, "x": 8, "ld": 11, "lu": 10, "lld": 20, "llu": 20,
         "zu": 10, "zd": 11, "s": 40, "c": 1, "p": 18}

# The full frame's two spliced blobs, in the order they sit at its end: the panic record
# (PANIC_JSON_BYTES - 1) and the app ledger (APPS_JSON_BYTES - 1). Neither has a key of
# its own to attribute a width to, so they are named positionally.
# The integration-9 merge adds the laptop line's photo object between them (a 384 B buffer,
# its own "photo" key and object; 383 B at most).
# SV 2a (services-design §5.3) adds the wake channel's object after "pace" (a 448 B buffer, its
# own "wake" key, object and comma; 447 B at most).
BLOBS = [("panic_json", 319), ("photo_json", 383), ("wake_json", 447), ("apps_json", 2047)]

# Where each frame's format string starts, as the line that opens its snprintf.
STATUS_ANCHORS = {"plain": "const int sn = snprintf(json, sizeof(json),",
                  "full": "const int n = snprintf(json, sizeof(json),"}


def shipped_without_comments(src):
    """orb_net.c with block comments and preprocessor lines gone. h_status() interleaves
    its rationale between the literals of the frame it is building, and that prose holds
    quote characters; the #if around the usb object is the other thing between literals.
    Keeping every branch is deliberate: a frame's worst case includes the branch a
    given build does not compile."""
    out = re.sub(r"/\*[\s\S]*?\*/", "", src)
    return "\n".join(l for l in out.splitlines() if not l.lstrip().startswith("#"))


NET_CLEAN = shipped_without_comments(NET)


def status_format(frame):
    """The format string of h_status()'s `frame` snprintf, folded the way the compiler
    folds adjacent literals; -> (text, chunk count)."""
    at = NET_CLEAN.find(STATUS_ANCHORS[frame])
    if at < 0:
        return "", 0
    i = NET_CLEAN.find('"', at + len(STATUS_ANCHORS[frame]))
    parts = []
    for m in STR_RE.finditer(NET_CLEAN, i):
        if NET_CLEAN[i:m.start()].strip():
            break
        parts.append(m.group(1))
        i = m.end()
    return "".join(parts), len(parts)


def status_worst_case(frame):
    """(worst-case bytes, conversion count, literal bytes) for one frame; None if the
    format string did not lift or holds a conversion this rule cannot size."""
    fmt, _ = status_format(frame)
    if not fmt:
        return None
    specs = list(SPEC_RE.finditer(fmt))
    widths = []
    for m in specs:
        w = WIDTH.get(m.group(0)[1:])
        if w is None:
            return None
        widths.append((m.group(0), w))
    literal = len(fmt) - sum(len(m.group(0)) for m in specs)
    total = literal + sum(w for _, w in widths)
    if frame == "full":
        strings = [k for k, (spec, _) in enumerate(widths) if spec == "%s"]
        if len(strings) < len(BLOBS):
            return None
        for (_, size), k in zip(BLOBS, strings[-len(BLOBS):]):
            total += size - WIDTH["s"]
    return total, len(specs), literal


def lint_status_dev_mode():
    n = t = 0
    body = fn_body(NET, "static esp_err_t h_status(httpd_req_t *req)")
    t += 1; n += check(bool(body), "h_status() found in orb_net.c")
    if not body:
        return False

    # Both frames carry the key, and both spell its value the same JSON-boolean way.
    t += 1; n += check(body.count("dev_mode") >= 2,
                       "both frames carry `dev_mode` (%d sites: the plain frame and the `full` "
                       "blob, and the hub reads the plain one)" % body.count("dev_mode"))
    t += 1; n += check(len(re.findall(r'orb_sigstore_devmode\(\)\s*\?\s*"true"\s*:\s*"false"', body)) >= 2,
                       'both frames build it as orb_sigstore_devmode() ? "true" : "false": a JSON '
                       "boolean read live from the store, never a string, a number or a cache")
    t += 1; n += check(re.search(r'\\"dev_mode\\":%s\}"', body) is not None,
                       "the plain frame ends with dev_mode - it is in the frame the hub parses, "
                       "and no field after it can make the prefix parser work harder")
    t += 1; n += check(re.search(r"EXT_RAM_BSS_ATTR static char json\[7168\]", body) is not None and
                       re.search(r"\(size_t\)sn >= sizeof\(json\)", body) is not None,
                       "the buffer and the reject bound the comment names are the shipped ones "
                       "(7168 B in PSRAM, rejected at sizeof(json))")

    # The frames lift out of the source at all: the pin every figure below is measured from.
    for frame in ("plain", "full"):
        fmt, chunks = status_format(frame)
        t += 1; n += check(bool(fmt) and chunks >= 2,
                           "the %s frame's format string lifts out of orb_net.c as %d adjacent "
                           "literals (%d B of it)" % (frame, chunks, len(fmt)))

    m = re.search(r"Plain (\d{3,4}) B, full (\d{3,4}) B, against the[\s\S]{0,30}?(\d{3,4}) B this buffer rejects at",
                  NET)
    t += 1; n += check(bool(m), "the frame-size comment states both frames' worst case and the "
                                "reject bound, in the form this lint recomputes")
    for frame in ("plain", "full"):
        got = status_worst_case(frame)
        t += 1; n += check(got is not None,
                           "the %s frame measured: every conversion in it has a documented width"
                           % frame)
        if m and got:
            t += 1; n += check(int(m.group(1 if frame == "plain" else 2)) == got[0],
                               "the comment's %s figure (%s B) is what the shipped format string "
                               "measures (%d B over %d conversions)"
                               % (frame, m.group(1 if frame == "plain" else 2), got[0], got[1]))
    if m and all(status_worst_case(f) for f in ("plain", "full")):
        t += 1; n += check(int(m.group(3)) == 7168
                           and status_worst_case("plain")[0] < 7168
                           and status_worst_case("full")[0] < 7168,
                           "both worst cases fit the bound the comment names (7168 B), so no field "
                           "this frame can carry truncates the body")

    # The hub's status double mirrors both frames. The hub's own contract test
    # (device_contract_test.go's TestSlimStatusCarriesWhatTheHubReads) demands the
    # fake's slim key set EQUAL h_status's slim key set, in both directions — a key
    # the double drops decodes to the same silent zero as a device honestly reporting
    # one. This lint re-runs that pairing in Python, over the shipped text of both
    # files, so the contract the new field creates is pinned on a host with no Go
    # toolchain too, and so a drift fails here in the same commit that causes it.
    i = body.find("if (!full) {")
    j = body.find("if (sn < 0", i)
    fw_keys = set(re.findall(r'\\"([a-z_0-9]+)\\":', body[i:j])) if 0 <= i < j else set()
    t += 1; n += check(len(fw_keys) >= 15,
                       "h_status's slim frame reads as %d keys to this lint (the hub's test "
                       "parses the same span, so a frame reshaped out of recognition is caught "
                       "here too)" % len(fw_keys))
    fake = open(ORBFAKE).read()
    at = fake.find('r.URL.Query().Get("full") != "1"')
    MARK = 'writeJSON(w, 200, `{"state"'
    s1 = fake.find(MARK, at) if at >= 0 else -1
    s2 = fake.find(MARK, s1 + 10) if s1 >= 0 else -1
    t += 1; n += check(0 <= at < s1 < s2,
                       "the hub double's two status frames lift out of device.go (the slim write "
                       "and the `full` one), so the key sets below are real spans")
    fake_keys = set(re.findall(r'"([a-z_0-9]+)"\s*:', fake[s1:s2])) if s1 < s2 else set()
    t += 1; n += check(fw_keys == fake_keys,
                       "the fake's slim status carries exactly h_status's slim keys (missing %s, "
                       "invented %s) — the pairing the hub's contract test asserts"
                       % (sorted(fw_keys - fake_keys) or "none", sorted(fake_keys - fw_keys) or "none"))
    t += 1; n += check("dev_mode" in fw_keys and "dev_mode" in fake_keys,
                       'dev_mode is in BOTH sides of that pairing: the firmware formats it and '
                       'the double answers it (`"dev_mode":false`, an orb never put into the mode)')
    t += 1; n += check(fake.count('"dev_mode":false') == 2,
                       "and the double says it in both of its frames (slim and `full`), as the "
                       "firmware does (found %d)" % fake.count('"dev_mode":false'))
    return n == t

# ---------------------------------------------------------------------------
# lint_router_press_physical
#
# The accessor is only worth its name if it reports the RAW knob signal of the dispatch
# about to happen: set before the injection fold can colour it, cleared at the top of
# every poll so it cannot stay hot across events, and cleared again once the dispatch
# is over so a later handler reading it sees false rather than the last press.
# ---------------------------------------------------------------------------

def lint_router_press_physical():
    n = t = 0
    t += 1; n += check(re.search(r"bool input_router_press_physical\(void\)\n\{\n    return s_poll_phys;\n\}", ROUTER),
                       "input_router.c defines the accessor as the poll latch, nothing more")
    t += 1; n += check(re.search(r"\bbool input_router_press_physical\(void\);", ROUTER_H),
                       "input_router.h declares it (the menu's confirmation gate can call it)")
    t += 1; n += check(re.search(r"static bool\s+s_poll_phys;", ROUTER),
                       "the latch is one static bool, cleared rather than counted")

    set_pos = POLL_FN.find("s_poll_phys = phys_pressed")
    latch_pos = POLL_FN.find("const bool    phys_pressed = pressed;")
    fold_pos = POLL_FN.find("if (s_inj_press) { s_inj_press = false; pressed = true; }")
    t += 1; n += check(-1 not in (set_pos, latch_pos, fold_pos) and latch_pos < set_pos < fold_pos,
                       "the latch is taken from the encoder's own value BEFORE the injection fold "
                       "(an orb.inject or h_screen press cannot make it report a physical press)")
    t += 1; n += check(0 <= POLL_FN.find("s_poll_phys = false") < set_pos,
                       "the latch is cleared at the top of every poll (it cannot stay hot from a "
                       "press two events ago)")
    disp = POLL_FN.find("orb_app_input(delta, pressed);")
    t += 1; n += check(-1 not in (disp, set_pos) and disp < POLL_FN.find("s_poll_phys = false", disp),
                       "and cleared again after the dispatch, so one press is exactly one dispatch")
    t += 1; n += check("s_poll_phys" not in MENU,
                       "the menu reads the accessor rather than reaching for the latch itself")
    return n == t
# ---------------------------------------------------------------------------
# lint_repo (repo-wide, mirrors host_app_seal_test.lint_repo)
#
# These checks go stale on purpose: they exist so nobody moves the developer-mode flag
# to a namespace the factory-reset path does not erase, and so no LAN, serial or app
# path grows a toggle outside the knob's own row.
# ---------------------------------------------------------------------------

def lint_repo():
    n = t = 0
    body_dev = fn_body(NET, "static esp_err_t h_status(httpd_req_t *req)")
    # The flag lives in the namespace net_factory_reset() erases, on the partition the
    # sigstore opens; the same `orb.sig` / `storage` pair app-seal pins.
    t += 1; n += check(re.search(r'#define\s+SIG_NVS_NAMESPACE\s+"orb\.sig"', SIGSTORE),
                       "the sigstore namespace is still orb.sig (main/sign/orb_sigstore.c)")
    t += 1; n += check(re.search(r'#define\s+SIG_NVS_PARTITION\s+"storage"', SIGSTORE),
                       "the sigstore partition is still storage (main/sign/orb_sigstore.c)")
    t += 1; n += check(re.search(r'#define\s+SIG_KEY_DEVMODE\s+"devmode"', SIGSTORE),
                       "the developer-mode key is still `devmode` in that namespace")
    reset = fn_body(NET, "static esp_err_t net_factory_reset(void)")
    t += 1; n += check(bool(reset) and
                       re.search(r"nvs_flash_erase_partition\(\s*NET_NVS_PARTITION\s*\)", reset),
                       "net_factory_reset() erases the whole storage partition's namespaces "
                       "(main/net/orb_net.c) - orb.sig with them, so a reset clears developer mode")
    t += 1; n += check(re.search(r'#define\s+NET_NVS_PARTITION\s+"storage"', NET),
                       "and the partition it erases is the one the flag lives on (storage)")

    # No toggle path outside the knob's confirmation, anywhere in the firmware.
    offenders = []
    for p, src in c_files():
        if p == "main/menu/menu_view.c":
            continue
        for ln, line in enumerate(src.splitlines(), 1):
            if line.lstrip().startswith("*") or SETTER in line or \
                    re.search(r"\besp_err_t\s+orb_sigstore_set_devmode\s*\(\s*bool[^)]*\)\s*[;{]", line):
                continue                       # prose in a comment, the declaration, the definition
            if re.search(r"\borb_sigstore_set_devmode\s*\(", line):
                offenders.append(f"{p}:{ln}")
    t += 1; n += check(not offenders,
                       "no LAN, serial, boot or app path calls the setter with a value of its "
                       f"own: {offenders or 'none'} (the sigstore's own definition is the only "
                       "other text that names it, checked by lint_devmode_toggle_api)")
    t += 1; n += check(re.search(r"\"/api/v1/[a-z_]*dev", NET) is None and
                       NET.count("dev_mode") == body_dev.count("dev_mode"),
                       "orb_net.c only ever READS the flag: every mention of it sits inside "
                       "h_status(), and no route is registered under a dev-ish path")
    return n == t


# ---------------------------------------------------------------------------
# lint_facts_against_build
#
# A cross-check, not a substitute: when the IDF build has run, confirm the three symbols
# this step added really linked into the image (host_app_seal_test.py does the same).
# Skipped, not failed, without a build directory - `make`-style hosts set IDF_BUILD_DIR.
# ---------------------------------------------------------------------------

def lint_facts_against_build():
    """Cross-check against a real IDF build when one exists: the three symbols this
    step added must be linked into the image, which is the only check here that sees
    the shipped `#include` graph rather than a lifted window of it. Skipped, never
    failed, with no build directory - a lint suite must not require a toolchain."""
    build = os.environ.get("IDF_BUILD_DIR", os.path.join(ROOT, "build"))
    image = next((p for p in (os.path.join(build, "gorb-os.elf"),
                              os.path.join(build, "app.elf"),
                              os.path.join(build, "app.map"))
                  if os.path.exists(p)), None)
    if image is None:
        print(f"  skip no built image in {build} - run `bash docs/specs/k1-idf-build.sh` "
              "first (IDF_BUILD_DIR overrides)")
        return True
    for tool in ("xtensa-esp32s3-elf-nm", "esp32s3-elf-nm", "nm"):
        nm = shutil.which(tool)
        if not nm:
            continue
        run = subprocess.run([nm, "--defined-only", image], capture_output=True, text=True)
        if run.returncode == 0 and run.stdout.strip():
            break
    else:
        print("  skip no `nm` able to read the built image")
        return True
    syms = {ln.split()[-1] for ln in run.stdout.splitlines() if len(ln.split()) == 3}
    n = t = 0
    for sym in ("orb_sigstore_set_devmode", "input_router_press_physical", "orb_dev_badge_init"):
        t += 1; n += check(sym in syms, f"{sym} linked into {os.path.relpath(image, ROOT)}")
    return n == t


if __name__ == "__main__":
    sys.exit(run_all({
        "lint_devmode_toggle_api": lint_devmode_toggle_api,
        "lint_menu_row_page_and_badge": lint_menu_row_page_and_badge,
        "lint_badge_widget": lint_badge_widget,
        "lint_arm_confirm_need_real_press": lint_arm_confirm_need_real_press,
        "lint_restart_and_failed_write": lint_restart_and_failed_write,
        "lint_status_dev_mode": lint_status_dev_mode,
        "lint_router_press_physical": lint_router_press_physical,
        "lint_repo": lint_repo,
        "lint_facts_against_build": lint_facts_against_build,
    }))
