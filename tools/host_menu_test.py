#!/usr/bin/env python3
"""host_menu_test.py — the on-dial menu's state machine, tested on the host.

Why this file exists
--------------------
The menu is the one part of the UI whose behaviour the bench cannot reach: it is
driven by a rotary knob nobody can turn here, and its failure modes are all
about WHICH ROW the cursor is on and WHAT the two-level (roaming vs armed) model
does about that. A wrong clamp is not visible on a serial console; it is a dial
where the owner cannot reach "<- back".

So, exactly as .clinerules requires for anything the bench cannot observe, the
shipped functions are lifted VERBATIM out of main/menu/menu_view.c and compiled
here — not re-typed in Python. An empty lift dies loudly, because a suite that
silently tests a stale copy is worse than no suite.

What is under test
------------------
  s_pages[]            the page table (P5.2): the single inventory of what each
                       page IS - its count, labels, title, hint, press and back
                       target - plus the structural lints over its text below
  page_rows()          one line of that table plus the armed gate: the single
                       authority for "how many rows exist"
  activate()           the press, liftable for the first time: the back row and
                       the top page's exit are answered before the page's act()
                       hears about the press, and the press checks below run
                       the shipped dispatcher instead of a counter
  go_back()            which row the cursor lands on when a sub-page is left,
                       read from the table: the parent's page row, or the
                       ordinal function where the parent's list moves under it
  label_*()            the labels, including the D19
                       counts, and the DISPLAY submenu's two rows (the dim
                       switch reads the real enable, the timeout row reads the
                       real seconds)
  menu_view_apply_input  the cursor clamp: one detent = one row, no wrapping
  menu_view_service()  a worker result landing while the screen is disarmed must
                       NOT paint a list on the title card
  the threading rule   no blocking orb_theme/orb_sd call may appear in a function
                       that touches widgets (a regex lint over _code_only())

Run:  python3 tools/host_menu_test.py
Mutations:  python3 tools/host_menu_test.py --mutations   (each must fail the suite)
"""

import json
import os, re, subprocess, sys

ROOT = (sys.argv[sys.argv.index("--root") + 1] if "--root" in sys.argv
        else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P = lambda *a: os.path.join(ROOT, *a)
MENU_C = P("main", "menu", "menu_view.c")
MENU_H = P("main", "menu", "menu_view.h")
ROUTER_C = P("main", "input", "input_router.c")
ROUTER_H = P("main", "input", "input_router.h")
for p in (MENU_C, MENU_H, ROUTER_C, ROUTER_H):
    if not os.path.exists(p):
        sys.exit("missing " + p + " — the lifts below have no fallback")

menu_src = open(MENU_C).read()
router_src = open(ROUTER_C).read()
router_hdr = open(ROUTER_H).read()


FAILS = []
def check(name, ok, detail=""):
    print(("ok    " if ok else "FAIL  ") + name + (("  " + detail) if detail else ""))
    if not ok:
        FAILS.append(name)
    return ok

def lift(text, pattern, where):
    m = re.search(pattern, text, re.S)
    if not m:
        sys.exit("could not lift %r from %s — did the code move? Dying here is the "
                 "point: an empty lift would keep this suite green while testing a "
                 "copy that no longer ships." % (pattern, where))
    return m.group(0)

# ---------------------------------------------------------------------------
# The lifts, verbatim from what compiles into the device.
#
# Lifts are computed by a function rather than at import, and take the source as
# an argument: --mutations replaces text in the source, and lifts that had already
# been extracted at import time would let the battery mutate a file while
# compiling an unmutated copy. Eleven of the twelve below "survived" until this
# was fixed, which is precisely the false-green a battery must never be able to do.
# ---------------------------------------------------------------------------
def lifts(src):
    """Return the (types, functions) spliced out of the given menu_view.c text."""
    # The model block, whole: the page ids, the navigation contract, both
    # structs, the table's linkage and the page cursor. One lift - the suite
    # reads the same inventory the dispatcher does, so a rename that splits
    # the two dies here at compile time instead of passing quietly against a
    # restated copy.
    model = lift(src, r"typedef enum \{\n    PG_LANDING[\s\S]*?"
                      r"#define TOP_EXIT [^\n]*", MENU_C)
    # The prototypes the table's rows name. Lifted, not restated: a hook the
    # shipped code renamed would otherwise compile against a harness-only
    # declaration and test a function no longer wired to anything.
    protos = lift(src, r"static int  rows_top\(void\);[\s\S]*?"
                       r"static void activate\(void\);", MENU_C)
    # The DISPLAY submenu's timeout ceiling, lifted rather than restated: the range
    # the knob edits IS the setting the owner chooses (docs/knob-edit-plan.md).
    # timeout_label is the same story one level up.
    presets = lift(src, r"#define TO_MIN_MAX[^\n]*", MENU_C)
    f_timeout = lift(src, r"static void timeout_label\(char \*out, size_t outsz\)\n\{[\s\S]*?\n\}", MENU_C)
    funcs = [
        lift(src, r"static int app_rows\(void\)\n\{[\s\S]*?\n\}", MENU_C),
        lift(src, r"static const orb_app_t \*app_row\(int i\)\n\{[\s\S]*?\n\}", MENU_C),
        f_timeout,
        # D12's shape predicates, lifted as a block: the app page's count and
        # label lean on them, and a harness that restated any one of them
        # would keep passing while the shipped shell hid the wrong rows.
        lift(src, r"static int owner_group\(int rows, int idx\)\n\{[\s\S]*?"
                   r"static void shape_check\(int rows\)\n\{[\s\S]*?\n\}", MENU_C),
        # D12's press half retired 2026-10-26: the header is inert, the shell
        # keeps no press of its own in act_app, and the lifted dispatcher block
        # carries the whole answer.
        # D19's pack and worker, pinned on their own: cap_pack exists because
        # the contract between a press and the NVS word it writes is the whole
        # shift arithmetic, and it stays checked even now that the press
        # itself lifts. It precedes the page block below because act_caps
        # names it, and C reads top to bottom.
        # The share card's page functions (PG_SHARE), one lift: they are
        # defined ahead of the shipped page block, and the lifted table names
        # them, so the lift keeps that order.
        lift(src, r"static int rows_share\(void\)[\s\S]*?"
                  r"static const char \*hint_share\(void\)\n\{[\s\S]*?\n\}", MENU_C),
        # The page block as one lift: the major row's words and icon slots (BF37, v192 §7 — the
        # two #define blocks stand above the sub-table that wears one of them, so the lift takes
        # them with it), the top sub-table, every count, label,
        # title, hint, press, ordinal, enter and leave the table names, and
        # the sub-table's helpers between them. They ship as one unit, and a
        # lift that took half of them would compile a half-moved shell.
        lift(src, r"#define ORB_MENU_W_LINK_ACCOUNT[\s\S]*?"
                   r"static const menu_row_t s_top\[\][\s\S]*?"
                   r"static const char \*hint_about\(void\)[^\n]*\n", MENU_C),
        # The app page's entry, the generic move, the inventory itself, and
        # the press: navigation is the shell and is now testable as such.
        lift(src, r"static void open_app\(const orb_app_t \*a\)\n\{[\s\S]*?"
                   r"static void activate\(void\)\n\{[\s\S]*?\n\}", MENU_C),
        # The four accessors the view calls, one lift: page_rows keeps the
        # armed gate, row_text keeps the label clear, and the suite must see
        # the shipped versions of both decisions.
        lift(src, r"static int page_rows\(void\)[\s\S]*?"
                   r"static const char \*page_hint\(void\)\n\{[\s\S]*?\n\}", MENU_C),
        # The menu's "where was I" block (item 3): the RAM mirror, the restorable
        # switch, and the two NVS helpers set_armed now calls. Lifted as one unit
        # ahead of set_armed, which names them; a fake nvs_* below makes the
        # round-trip run through the SHIPPED pos_save/pos_load, not a restated copy.
        lift(src, r"#define MENU_POS_NS[\s\S]*?nvs_close\(h\);\n\}", MENU_C),
        lift(src, r"void menu_view_set_armed\(bool armed\)\n\{[\s\S]*?\n\}", MENU_C),
        # k2-4: the pairing card's block and gate. The PAIRED page's own
        # functions ride the big s_top block above — they are inside its span.
        # These four lift as a unit in shipped order: the gate calls the two
        # helpers, the helpers write the record, and C reads top to bottom.
        lift(src, r"static int   s_pair_up;[\s\S]*?static char  s_pair_copy\[224\];[^\n]*\n[\s\S]*?"
                  r"static const char \*hint_pair\(void\)[^\n]*\n", MENU_C),
        lift(src, r"static void pair_code\(char \*out, size_t outsz, const char code\[7\]\)\n\{[\s\S]*?\n\}", MENU_C),
        lift(src, r"static void pair_copy_build\(void\)\n\{[\s\S]*?\n\}", MENU_C),
        # k2b-3: the reset card's block, its body and its gate, in shipped order for
        # the pairing card's reason: the gate calls the builder, the builder writes
        # the record the four lifted answers read, and C reads top to bottom. The
        # card's whole claim is that a physical press is the only thing that can
        # move it, and that is what the checks below drive it with.
        lift(src, r"static int  s_reset_up;[\s\S]*?static char s_reset_copy\[208\];[^\n]*\n[\s\S]*?"
                  r"static const char \*hint_reset\(void\)[^\n]*\n", MENU_C),
        lift(src, r"static void reset_copy_build\(void\)\n\{[\s\S]*?\n\}", MENU_C),
        # wm-3 §3.1: the moved card's block, its words builder, its claim and its exit,
        # then its gate — two lifts in the shipped order, for the reset card's reason:
        # the gate calls the builder and the claim, the builder writes the two buffers
        # the four lifted answers read, and C reads top to bottom. The card's claim is
        # that a physical event is the only thing that puts it away, and that is what
        # the checks below drive it with.
        lift(src, r"#define MOVED_UP_MS[\s\S]*?static void moved_down\(const char \*why\)\n\{[\s\S]*?\n\}", MENU_C),
        lift(src, r"bool menu_view_moved_gate\(int32_t delta, bool press, bool lpress\)\n\{[\s\S]*?\n\}", MENU_C),
        # The QR's address, lifted for the same reason the card's copy is: which
        # of the two answers the URL line prefers is the whole feature, and a
        # text check alone would let a build that reaches for the lease first pass
        # while pointing the phone at an address that expires.
        lift(src, r"static void qr_url\(char \*out, size_t outsz\)\n\{[\s\S]*?\n\}", MENU_C),
        lift(src, r"bool menu_view_pair_gate\(int32_t delta, bool press, bool lpress\)\n\{[\s\S]*?\n\}", MENU_C),
        lift(src, r"bool menu_view_reset_gate\(int32_t delta, bool press, bool lpress\)\n\{[\s\S]*?\n\}", MENU_C),
        # I4-2: the confirm card's gate, lifted beside its two siblings. Its
        # statics and the orb_confirm doors are harness-declared rather than
        # lifted (the pre-fix gate must compile against the same harness for the
        # --root run to say WHICH checks are new), so only the gate itself lifts.
        lift(src, r"bool menu_view_confirm_gate\(int32_t delta, bool press, bool lpress\)\n\{[\s\S]*?\n\}", MENU_C),
        # F10: the confirm card's title face, chosen by width so a long title
        # cannot run off the round glass. Lifted with its budget; the fake
        # lv_text_get_size below measures with the shipped face's advances.
        lift(src, r"#define CARD_TITLE_MAX_W [\s\S]*?static const lv_font_t \*card_title_font\(const char \*title\)\n\{[\s\S]*?\n\}", MENU_C),
        lift(src, r"void menu_view_apply_input\(int32_t delta, bool pressed\)\n\{[\s\S]*?\n\}", MENU_C),
        # Step 4: the plane answer for the row under the cursor, lifted so the
        # service() re-check compiles against the shipped translation and not a
        # restated one: it is the only path from the app's reaped plane to the
        # repaint decision this suite can observe. Ahead of the service lift —
        # C reads the spliced file top to bottom, and the shipped service()
        # calls it.
        lift(src, r"static const void \*app_preview\(uint16_t \*w, uint16_t \*h,"
                   r" uint32_t \*stamp\)\n\{[\s\S]*?\n\}", MENU_C),
        lift(src, r"void menu_view_service\(void\)\n\{[\s\S]*?\n    repaint\(\);\n\}", MENU_C),
        # D12: the long press that closes an open group instead of going home.
        # It touches no widget directly (repaint() is stubbed above), so it
        # lifts; the router's half of the bargain is pinned in input_router.c.
        lift(src, r"bool menu_view_opt_long\(void\)\n\{[\s\S]*?\n\}", MENU_C),
    ]
    consts = [
        lift(src, r"#define ROW_MAX\s+\d+[^\n]*", MENU_C),
        # The glyph floor, lifted whole: the table IS the answer to "what can
        # this dial draw", so a restated copy would keep the suite green while
        # the shipped face lost a mapping. dial_text() is pure, which is what
        # lets it lift at all — repaint() is a stub here.
        lift(src, r"typedef struct \{ unsigned cp; const char \*sub; \} glyph_fold_t;"
                  r"[\s\S]*?static void dial_text\(char \*dst, size_t dstsz, const char \*src\)"
                  r"\n\{[\s\S]*?\n\}", MENU_C),
        presets,
        model,
        protos,
        # I4-2: the confirm card's state and its doors, declared rather than
        # lifted, after the model block that names menu_page_t: the --root run
        # against the pre-fix tree must compile the OLD gate against this same
        # harness and go red only on the new checks, and s_confirm_took does not
        # exist there. The fakes live in the harness body below, beside the
        # pairing and reset card faces they stand for.
        "static const menu_page_t *s_confirm_prev;",
        "static bool s_confirm_on;",
        "static bool s_confirm_took;",
        "static uint32_t s_confirm_secs;",
        'bool orb_confirm_pending(const char **title, const char **body, uint32_t *left_ms);',
        'void orb_confirm_answer(bool yes);',
        'bool orb_confirm_card_off(bool took);',
        'void idle_dim_activity(const char *why);',
        # D19: the revocation ladder's state, the four caps, and the row
        # helpers - one block, lifted ahead of the page functions that call
        # into it. The orb_svc doors it reaches are declared by the real
        # orb_svc.h the harness includes and stubbed below with the registry's.
        lift(src, r"static const orb_app_t \*s_theme_of;[\s\S]*?static int perm_row_of\(const orb_app_t \*a\)\n\{[\s\S]*?\n\}", MENU_C),
        "static const orb_app_t *s_app;   /* the app PG_APP is showing */",
        # The one piece of D12 state the shell owns: which group is open, -1 = none.
        "static int s_group_open = -1;",
        "static bool s_busy;",
        "static bool orb_jobs_busy(void) { return s_busy; }",
        lift(src, r"typedef struct \{\n    char\s+status\[72\];[\s\S]*?\} ui_t;", MENU_C),
        # The worker's answer half and the recorder it publishes through -
        # after the ui_t lift, which its signature reads.
        "static uint32_t g_decl[4], g_grnt[4], g_dmask[4];",
        "static int g_setg_calls, g_publish_calls, g_setg_slot, g_setg_on;",
        "static orb_cap_t g_setg_cap;",
        "static char g_pub_line[72];",
        "static const char *esp_err_to_name(esp_err_t e)"
        " { static char b[16]; snprintf(b, sizeof b, \"0x%x\", (unsigned)e); return b; }",
        "static void worker_publish(const ui_t *src)"
        " { g_publish_calls++; snprintf(g_pub_line, sizeof g_pub_line, \"%s\", src->status); }",
        # The three jobs the shipped act_* functions post. job_post() itself is
        # stubbed below, so these exist to make the pointers the lifted presses
        # hand it real symbols; what they would do on a worker is the subject
        # of the dedicated suites, not this one.
        "static void job_dim_en(void *a) { (void)a; }",
        "static void job_dim_to(void *a) { (void)a; }",
        "static void job_dim_lit(void *a) { (void)a; }",
        "static void job_dim_lvl(void *a) { (void)a; }",
        "static void job_units(void *a) { (void)a; }",
        # §59: the rotation's choices, its row text and its two jobs, lifted whole and run
        # against the shipped orb_rotation.c (compiled beside, NVS left out).
        '#include "orb_rotation.h"',
        lift(src, r"static const uint32_t ROT_S\[\][\s\S]*?static void job_rot_member\(void \*arg\)\n\{[\s\S]*?\n\}", MENU_C),
        # go_to's exit answer reaches through the public door; the harness
        # declares it before the lifted dispatcher and defines the real one
        # among the funcs, so a press on the exit row is testable. g_setg_rc
        # rode the original consts block: the D19 toggle tests script the
        # broker's answer with it and read the status lines back.
        "void menu_view_set_armed(bool armed);",
        "static esp_err_t g_setg_rc;",
        'static int g_act_slot, g_act_calls, g_act_rc;',
        'static int g_en_calls, g_en_slot, g_en_on, g_en_rc;',
        'static const char *g_en_why;',
        'static int g_un_calls, g_un_slot, g_un_rc;',
        'static const char *g_un_why;',
        'static const char *g_fault_why;',
        'typedef struct { const char *version; } host_app_desc_t;',
        'static host_app_desc_t g_desc;',
        'static int g_sd_mounted;',
        'const orb_app_t *orb_app_current(void);',
        'static const char *g_sd_id;',
        'esp_err_t orb_app_activate(const orb_app_t *a);',
        'esp_err_t orb_app_clear_faults(const char *slug, char *why, size_t whysz);',
        'esp_err_t orb_app_uninstall(const char *slug, char *why, size_t whysz);',
        'const char *orb_svc_fault_reason(const orb_app_t *a);',
        'static const host_app_desc_t *esp_app_get_description(void);',
        'static const char *orb_net_ip_str(void);',
        'static const char *orb_net_tz_current(void);',
        # k2-4: the pairing face, the paired list, and the clock answer, faked
        # below the way the zone stub fakes the rest of the network.
        'bool orb_net_pair_on_glass(char code[7], char name[33], const char **kind);',
        'void orb_net_pair_answer(bool yes);',
        'int orb_net_paired_count(void);',
        'bool orb_net_paired_row(int i, char *name, size_t cap, const char **kind,'
        ' uint32_t *last_use);',
        'bool orb_net_paired_remove_row(int i);',
        'bool orb_net_time_synced(void);',
        'const char *orb_net_page_url(void);',
        'bool orb_net_reset_on_glass(char name[33], const char **kind);',
        'bool orb_net_reset_answer(bool yes);',
        # wm-3 §3.1/§3.2: the moved card's three network doors and the paired note's,
        # faked below beside the reset card's. Declared here because the lifted gate
        # reads them and the spliced consts must precede the spliced funcs.
        'bool orb_net_wifi_moved_take(char ip[16]);',
        'bool orb_net_invite_glass(char hex[33]);',
        'bool orb_net_invite_glass_live(void);',
        'void orb_net_invite_glass_cancel(void);',
        'bool orb_net_paired_note_take(char name[33]);',
        # The two headers the moved card reads its words and its note through, included
        # rather than restated: the size in the gate's own buffer is the shipped
        # ORB_LINK_NOTE_MAX, and the sentences are the shipped orb_wtry_word table.
        '#include "orb_link_badge.h"',
        '#include "orb_wtry.h"',
        'const orb_app_t *input_router_current(void);',
        'const orb_app_t *orb_app_home(void);',
        # k2-4: the share window's veto over the pairing card, compiled because
        # the harness turns CONFIG_ORB_USB_MSC on; the fake answers from a flag.
        'bool orb_usb_msc_window_open(void);',
        # ABOUT names the zone through orb_home (the home's IANA name while the
        # zone follows it); the stub answers the zone in force.
        '#include "orb_home.h"',
        'void orb_home_zone_label(char *o, size_t n) { snprintf(o, n, "%s", orb_net_tz_current()); }',
        # UNITS reads the choice in force and names it; the stub holds one record
        # and the real label table's spelling for the rows the checks read.
        '#include "orb_units.h"',
        'static orb_units_t g_units;',
        'void orb_units_get(orb_units_t *o) { *o = g_units; }',
        'int orb_units_count(int k) { return k == ORB_UNITS_TEMP || k == ORB_UNITS_TIME ? 2 : k < ORB_UNITS_KINDS ? 3 : 0; }',
        'const char *orb_units_label(int k, int v) { static const char *const L[5][3] = '
        '{ { "\\xC2\\xB0" "C", "\\xC2\\xB0" "F", NULL }, { "km/h", "mph", "kn" }, { "km", "mi", "nm" },'
        ' { "24-hour", "12-hour", NULL }, { "hPa", "inHg", "mmHg" } };'
        ' return v >= 0 && v < orb_units_count(k) ? L[k][v] : NULL; }',
        'static bool orb_sd_mounted(void);',
        # §58: an app's Themes sub-menu is the provider row's page, aimed at the app;
        # the fakes answer a settable count and active name and count the walks.
        '#include "themes_page.h"',
        'orb_app_t orb_app_themes_row = { .slug = "themes", .title = "Themes", .installed = true };',
        'static int g_th_n, g_th_walks; static const char *g_th_active; static char g_th_for[24];',
        'void themes_page_for(const char *s) { snprintf(g_th_for, sizeof g_th_for, "%s", s ? s : ""); }',
        'int themes_page_count_for(const char *s) { (void)s; return g_th_n; }',
        'const char *themes_page_active_for(const char *s) { (void)s; return g_th_active; }',
        'void themes_page_walk(void) { g_th_walks++; }',
        # theme-cache-plan (2026-11-09): why an app's theme is missing; none by default.
        'static bool g_th_absent;',
        'bool orb_theme_absent(const char *s, const char **b, char *w, size_t n) '
        '{ (void)s; (void)w; (void)n; if (b) *b = g_th_absent ? "no card" : NULL; return g_th_absent; }',
        # §61: the theme carousel, answered by a switch: off, the text list stands in.
        '#include "theme_strip.h"',
        'static bool g_ts_ok; static const orb_app_t *g_ts_app; static int g_ts_opens;',
        'bool theme_strip_open(const orb_app_t *a) { g_ts_opens++; g_ts_app = a; return g_ts_ok; }',
        'static const char *orb_sd_card_id(void);',
        # Item 3: a fake NVS with a real round-trip, so the lifted pos_save/
        # pos_load store and reload through this harness rather than a restated
        # copy. A two-key table (pg, cur) in the orb_menu namespace is all the
        # menu's memory uses; the read reports "not found" until a write lands,
        # which is the first-boot case the restore is checked to survive.
        'typedef int nvs_handle_t;',
        '#define NVS_READONLY  0',
        '#define NVS_READWRITE 1',
        '#define ESP_ERR_NVS_NOT_FOUND (-2)',
        'static int32_t g_nvs_pg, g_nvs_cur; static bool g_nvs_written;',
        '/* v1.9.16: a record under the old layout\'s key, which the menu must not read */',
        'static int32_t g_nvs_pg2; static bool g_nvs_pg2_set;',
        'static int g_nvs_opens;',
        'static esp_err_t nvs_open(const char *ns, int mode, nvs_handle_t *h)',
        '{ (void)ns; (void)mode; g_nvs_opens++; *h = 1; return ESP_OK; }',
        'static esp_err_t nvs_get_i32(nvs_handle_t h, const char *k, int32_t *out)',
        '{ (void)h; if (!g_nvs_written) return ESP_ERR_NVS_NOT_FOUND;',
        '  if (!strcmp(k, "pg3")) { *out = g_nvs_pg; return ESP_OK; }',
        '  if (!strcmp(k, "pg2") && g_nvs_pg2_set) { *out = g_nvs_pg2; return ESP_OK; }',
        '  if (!strcmp(k, "cur")) { *out = g_nvs_cur; return ESP_OK; }',
        '  return ESP_ERR_NVS_NOT_FOUND; }',
        'static esp_err_t nvs_set_i32(nvs_handle_t h, const char *k, int32_t v)',
        '{ (void)h; if (!strcmp(k, "pg3")) g_nvs_pg = v;',
        '  else if (!strcmp(k, "cur")) g_nvs_cur = v;',
        '  g_nvs_written = true; return ESP_OK; }',
        'static esp_err_t nvs_commit(nvs_handle_t h) { (void)h; return ESP_OK; }',
        'static esp_err_t nvs_close(nvs_handle_t h) { (void)h; return ESP_OK; }',
        'static void nvs_reset(void) { g_nvs_pg = 0; g_nvs_cur = 0;',
        '  g_nvs_written = false; g_nvs_pg2 = 0; g_nvs_pg2_set = false; }',
    ]
    return consts, funcs
    return consts, funcs

# The app registry owns what the menu is registered IN: the carousel order, the
# home entry, and the fact the router no longer names a single view. These were
# pinned here against the router's own INPUT_SCREEN_* enum until the registry
# replaced it (docs/app-platform-plan.md §1), so the lifts below moved to
# main/app/orb_app.c rather than being dropped: the contract the menu assumes
# ("rotate cycles me, long-press goes home") is still checked, and it still dies
# loudly if the table ever loses the menu row or the home flag.
APP_C = P("main", "app", "orb_app.c")
APP_H = P("main", "app", "orb_app.h")
for _p in (APP_C, APP_H):
    if not os.path.exists(_p):
        sys.exit("missing " + _p + " — the registry is where the menu's carousel "
                 "entry lives now; the lifts below have no fallback")
app_src = open(APP_C).read()

APP_TABLE = lift(app_src, r"static orb_app_t s_apps\[\] = \{[\s\S]*?\n\};", APP_C)
# Lifted from the roaming branch of the router's poll. Plan §51 (2026-11-06) retired
# the carousel walk: a turn on a face with no dial of its own opens the app list, the
# cursor moved one row in the list's own sense, and a press still arms. The list is
# reached through the registry, so the router still names no view.
ROAM = lift(router_src,
            r"if \(!screen_armed\(s_current\)\) \{[\s\S]*?\n    \}", ROUTER_C)
check("a roaming turn opens the app list in the list's own direction",
      "open_switcher(knob_row_step(delta)" in ROAM and "set_screen(" not in ROAM, ROAM.strip())
check("a roaming press still arms the view on the glass",
      "if (pressed) { arm_current(); return; }" in ROAM, ROAM.strip())
OPEN_SW = lift(router_src, r"static void open_switcher\(int step\)\n\{[\s\S]*?\n\}", ROUTER_C)
check("the app list opens on the home entry, through the registry's switch path",
      re.search(r"set_screen\(orb_app_home\(\), true\) != ESP_OK\) return;\s*"
                r"if \(!orb_app_open_switcher\(from, step\)\) return;", OPEN_SW) is not None,
      OPEN_SW.strip())
# The menu must still be a walkable carousel entry, tagged as shell chrome
# rather than pretending to be an app it is not.
check("the menu is a registered walkable entry",
      '"menu"' in APP_TABLE and "ORB_APP_KIND_SHELL" in APP_TABLE)
# And the long-press's target must still be the chrome, spelled as a table flag
# rather than as an enum value the router hardcodes. D35 (§35) moved homing off
# the dial: the clock is a factory card row now, uninstallable like any app, and
# the shell menu is the row that can never go away — so the flag lives there.
check("the shell menu is the registered home entry",
      re.search(r'\"menu\"[\s\S]{0,500}\.is_home\s*=\s*true', APP_TABLE) is not None)

# orb_theme_entry_t, from the shipped header — row_text() indexes its fields.
KNOB_C = P("main", "knob", "knob.c")
KNOB_H = P("main", "knob", "knob.h")
for _p in (KNOB_C, KNOB_H):
    if not os.path.exists(_p):
        sys.exit("missing " + _p + " — menu_view.c now gets its cursor direction from"
                 " the knob layer, so the lift below has no fallback and must not"
                 " invent one")
knob_src = open(KNOB_C).read()
# docs/knob-edit-plan.md: the edit mode's step maths, compiled in whole (the header's
# types and the shipped .c), ahead of the model that names knob_range_t.
KE_H = P("main", "menu", "knob_edit.h")
KE_C = P("main", "menu", "knob_edit.c")
KNOB_EDIT = (open(KE_H).read().replace("#pragma once", "")
             + open(KE_C).read().replace('#include "knob_edit.h"', "")
             + "\nstatic int64_t g_now_us = 1, g_tick_us = 500000;"
             + "\nstatic int64_t esp_timer_get_time(void) { return g_now_us += g_tick_us; }\n")
KNOB_HELPERS = (
    lift(open(KNOB_H).read(), r"#define KNOB_DIR_DOWN_IS_CW\s+\d+[^\n]*", KNOB_H) + "\n"
    + lift(knob_src, r"int knob_row_step\(int32_t delta\)\n\{[\s\S]*?\n\}", KNOB_C) + "\n"
    + lift(knob_src, r"int knob_col_step\(int32_t delta\)\n\{[\s\S]*?\n\}", KNOB_C))

TH_H = P("main", "art", "orb_theme.h")
th_hdr = open(TH_H).read()
ENTRY_T = lift(th_hdr, r"typedef struct \{\n    char      name\[[\s\S]*?\} orb_theme_entry_t;", TH_H)

# ---------------------------------------------------------------------------
# The C harness: the lifted functions, compiled, with the outside world stubbed.
#
# Only the pure state machine is lifted. repaint() and activate() are NOT, because
# they touch LVGL and the card — the checks below pin the model that drives them,
# and the threading rule that keeps them off the LVGL task is linted separately.
# ---------------------------------------------------------------------------
HARNESS = r"""
#include <stdbool.h>
#include <stddef.h>
#include "orb_app.h"   /* orb_app_t: the fake app the shell renders */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>   /* k2-4: the PAIRED page's last-use day maths */

typedef int esp_err_t;
struct lv_obj_t; typedef struct lv_obj_t lv_obj_t;
/* F10: just enough LVGL text measuring for card_title_font(). The two faces are
 * Montserrat Medium at 48 and 28 px, and each table entry is that face's
 * advance width in px for ' ' then 'A'..'Z' (glyph_dsc[].adv_w / 16, rounded,
 * from lvgl__lvgl/src/font/lv_font_montserrat_{48,28}.c). Kerning moves the
 * shipped titles by at most 2 px, so it is left out. Any byte outside the
 * table measures as the widest capital, so an unknown title errs toward the
 * small face, never off the glass. */
typedef struct { const char *name; unsigned char adv[27]; } lv_font_t;
typedef struct { int32_t x, y; } lv_point_t;
#define LV_COORD_MAX 536870911
#define LV_TEXT_FLAG_EXPAND 1
static const lv_font_t lv_font_montserrat_48 = { "48", {
    13,35,36,35,40,32,31,37,39,15,25,35,29,46,39,40,35,40,35,30,28,38,34,54,32,31,32 } };
static const lv_font_t lv_font_montserrat_28 = { "28", {
    8,21,21,20,23,19,18,22,23,9,14,20,17,27,23,24,20,24,20,17,16,22,20,32,19,18,18 } };
static void lv_text_get_size(lv_point_t *sz, const char *t, const lv_font_t *f,
                             int32_t letter_space, int32_t line_space,
                             int32_t max_width, int flag)
{
    (void)letter_space; (void)line_space; (void)max_width; (void)flag;
    int32_t w = 0;
    for (; *t; t++)
        w += *t == ' ' ? f->adv[0] : (*t >= 'A' && *t <= 'Z') ? f->adv[*t - 'A' + 1] : f->adv[23];
    sz->x = w;
    sz->y = f == &lv_font_montserrat_48 ? 52 : 30;
}

#define ESP_OK 0
#define ESP_ERR_INVALID_STATE_ 263   /* the doors' refusal code, named apart from
                                 * ESP_FAIL so a check cannot pass on the wrong one */
#define ESP_ERR_NOT_FOUND_ 259       /* orb_app_activate's no-screen refusal (P8 gap) */
#define ESP_ERR_NOT_FOUND ESP_ERR_NOT_FOUND_   /* the lifted act_appact reads the real name */
#define ESP_FAIL (-1)          /* the refused-write answer the D19 toggle's
                                * status line is checked against, spelled as
                                * esp_err.h spells it rather than as a bare -1 */
#define ESP_LOGI(tag, ...) ((void)0)
#define ESP_LOGW(tag, ...) ((void)0)
#define EXT_RAM_BSS_ATTR                /* PSRAM placement: nothing on a host */
static const char *TAG __attribute__((unused)) = "menu";
__SLUGDEF__
__UNUSED_OK__

/* The lifted repaint is a no-op in the pure-state harness; the real one's only
 * observable effect is that it stamps s_painted_rows, so the stub mirrors that
 * alone. Without it the app-grew reap check would never fire (s_painted_rows
 * would sit at 0 forever), and deleting that check from the shipped
 * menu_view_service() would leave the whole suite green — the exact
 * unfalsifiable-fix repaint_lint was later added to catch. */
static int  s_painted_rows;      /* stamped by the stub below, read by the lifted service() */
static int  page_rows(void);     /* the lifted definition follows */
static const void *app_preview(uint16_t *w, uint16_t *h, uint32_t *stamp);
                                 /* the lifted definition follows; the stub below
                                  * reads it the way the shipped repaint does */
/* Step 4: the plane the last repaint drew, the shipped paint_preview stamps.
 * The lifted service() reads these directly (the pv_landed re-check), and the
 * shipped repaint() is the writer, so the stub mirrors that stamping exactly —
 * otherwise the check below would pass against a service() that never repaints
 * for a plane, which is the "previews never show" bug the layout names. */
static uint32_t s_pv_stamp;
static uint16_t s_pv_w, s_pv_h;
static int  g_focus = -1;
/* The app's preview answer, settable per check: a fake plane the shell can be
 * made to see. The dispatcher itself is the real one (compiled from orb_app.c);
 * this fake stands for the clock's opt_preview hook. */
static uint8_t g_fake_plane[8];
static const void *g_pv_px;
static uint16_t g_pv_pw, g_pv_ph;
static uint32_t g_pv_pstamp;
static void pv_set(const void *px, uint16_t w, uint16_t h, uint32_t stamp)
{ g_pv_px = px; g_pv_pw = w; g_pv_ph = h; g_pv_pstamp = stamp; }
void orb_app_opt_focus(const orb_app_t *a, int i) { (void)a; g_focus = i; }
const void *orb_app_opt_preview(const orb_app_t *a, int i, uint16_t *w,
                                uint16_t *h, uint32_t *stamp)
{
    (void)a; (void)i;                     /* the fake answers every row the same */
    if (w) *w = g_pv_pw;
    if (h) *h = g_pv_ph;
    if (stamp) *stamp = g_pv_pstamp;
    return g_pv_px;
}
static int  g_repaints;
static const void *g_painted_pg;   /* F9: the page the LAST repaint drew */
static const void *host_painted_page(void);   /* s_pg, defined once it is declared */
static void repaint(void)
{
    g_repaints++;
    g_painted_pg = host_painted_page();
    s_painted_rows = page_rows();
    uint16_t w = 0, h = 0; uint32_t st = 0;
    const void *px = app_preview(&w, &h, &st);
    if (px) { s_pv_stamp = st; s_pv_w = w; s_pv_h = h; }
    else { s_pv_stamp = 0; }
}
/* The two records the park needs are declared here, above the fake that reads
 * them, so the fake can do what the shipped router's home does: leave the glass
 * showing home. Without that a card that parks once and a card that parks on
 * every poll look the same to the checks below. */
static const orb_app_t *g_current;
static const orb_app_t *g_home_of;
static int  g_homes;               /* the share card's park lands here */
/* F9 (bench 2026-11-20): the shipped home is disarm_all() -> the menu's own
 * set_armed(false), which puts the landing page back and repaints it, then the
 * switch's show hook repaints once more. A fake that only moved g_current let a
 * card claim its page *before* the switch and still look painted, while the
 * glass showed SETTINGS / push to open. Only a switch FROM another screen runs
 * them, as only that one reaches the router (the gates skip the call at home). */
void menu_view_set_armed(bool armed);   /* shipped definition spliced in later */
static void input_router_home(void)
{
    g_homes++;
    menu_view_set_armed(false);   /* disarm_all */
    g_current = g_home_of;
    repaint();                    /* set_screen -> orb_app_activate -> menu_show */
}
/* Item 3's exit door: the lifted go_to/opt_long reach the save only through
 * this, exactly as the shipped router does (menu_exit -> disarm_all -> the
 * menu's own set_armed(false)). Calling it is what keeps the store-on-exit
 * checks honest: a menu_exit stub that skipped the disarm would let the save
 * rot while every check stayed green. */
void menu_view_set_armed(bool armed);   /* shipped definition spliced in later */
static int  g_menu_exits;
static void input_router_menu_exit(void) { menu_view_set_armed(false); g_menu_exits++; }
/* §51: the app list's press opens the app through the router; recorded, not run. */
static const orb_app_t *g_shown;
static int input_router_show(const orb_app_t *a) { g_shown = a; return 0; }

/* The two DISPLAY rows ask the idle-dim layer what is in force. Stubbed here with
 * settable globals, the way the zone list stubs orb_net: the menu must show the
 * dim's real state and the timeout's real seconds, and which value counts as
 * "current" is exactly what the checks below pin. The presets themselves are not
 * stubbed — they are lifted from menu_view.c, so the rows this harness reads are
 * the rows the dial draws. */
static bool     g_dim_on  = true;
static uint32_t g_dim_to  = 600;
static bool     idle_dim_enabled(void)    { return g_dim_on; }
static uint32_t idle_dim_timeout_s(void)  { return g_dim_to; }
/* v1.9.16: the phone page's two levels, read by the DISPLAY page's rows. */
#define IDLE_DIM_LIT_MIN 5u
static uint8_t  g_lit = 80, g_dimlvl = 20;
static uint8_t  idle_dim_user_level(void) { return g_lit; }
static uint8_t  idle_dim_dim_level(void)  { return g_dimlvl; }
/* v1.9.16 bench (25): the DISPLAY edit's live level, recorded: how many, and the last one. */
static int      g_prev_calls, g_prev_last = -2;
static void     idle_dim_preview(int p)   { g_prev_calls++; g_prev_last = p; }

/* K1-4 DEVELOPER: the page reads the sigstore's flag, writes it only through the
 * setter, gates on the router's raw-press latch, and queues the restart through the
 * jobs layer. Stubbed the way idle_dim is — a settable global for the flag, a
 * recorded setter with a settable answer, a counted reboot, and a settable latch —
 * so the scenario below scripts every state the real layer could be in, including
 * the refused write the row has words for. */
static bool g_devmode;                    /* the flag as the sigstore holds it    */
static int  g_devmode_sets, g_devmode_rc; /* calls, and the answer the next one gives */
static bool g_devmode_set_last;
static bool orb_sigstore_devmode(void) { return g_devmode; }
static esp_err_t orb_sigstore_set_devmode(bool on)
{
    g_devmode_sets++; g_devmode_set_last = on;
    if (g_devmode_rc == ESP_OK) g_devmode = on;   /* an accepted write moves the flag */
    return g_devmode_rc;
}
static int  g_reboots;                    /* orb_jobs_reboot_soon: counted, not run */
static char g_reboot_why[40];
static esp_err_t g_reboot_rc;             /* the answer the next one gives (v1.9.16 RESTART) */
static esp_err_t orb_jobs_reboot_soon(const char *why)
{
    g_reboots++;
    snprintf(g_reboot_why, sizeof g_reboot_why, "%s", why);
    return g_reboot_rc;
}
static bool g_phys = true;                /* input_router_press_physical, per check */
static bool input_router_press_physical(void) { return g_phys; }
/* v1.9.16: the dial's FACTORY RESET row reaches the reset card's confirmed path; counted. */
static int  g_local_resets;
static void orb_net_factory_reset_local(void) { g_local_resets++; }

/* BF §3: the cable claim's words, a row on LINK TO ACCOUNT now that SET UP OVER USB is gone, fed
 * from a settable string so the walk below can move it. */
static char g_usb_said[48] = "not linked to a site";
static void orb_claim_describe(char *out, unsigned outsz) { snprintf(out, outsz, "%s", g_usb_said); }

/* O3 STUDIO MODE: Studio Mode's doors, kept as the module keeps them — a session on or off
 * (only when linked), the two settings, the check-in's notice — so the walk below drives the
 * page's every row. */
static bool g_st_linked = true, g_st_on, g_st_ask, g_st_checkin = true;
static int  g_st_starts, g_st_stops;
static char g_st_notice[64] = "";
static bool orb_studio_on(void) { return g_st_on; }
/* v192-fw 6: the top row reads the link edge, not the session, so the fake answers
 * with the same flag the start door refuses on — one source for both. */
static bool orb_studio_linked(void) { return g_st_linked; }
static bool orb_studio_start(bool ask)
{
    if (!g_st_linked || g_st_on) return false;
    g_st_on = true; g_st_ask = ask; g_st_starts++;
    return true;
}
static void orb_studio_stop(void) { g_st_on = false; g_st_stops++; }
static int  g_st_step_x, g_st_step_n;
static bool orb_studio_step(int *x, int *n) { *x = g_st_step_x; *n = g_st_step_n; return g_st_step_n > 0 && g_st_step_x > 0; }
static int  orb_studio_left_s(void) { return g_st_on ? 14 * 60 + 32 : 0; }
static void orb_studio_describe(char *out, unsigned outsz)
{
    snprintf(out, outsz, "%s", !g_st_linked ? "not linked: set up at /setup" : g_st_on ? "on - 15:00 left" : "off - press to start");
}
static bool orb_studio_checkin_enabled(void) { return g_st_checkin; }
static void orb_studio_set_checkin(bool on) { g_st_checkin = on; }
static void orb_studio_notice(char *out, unsigned outsz) { snprintf(out, outsz, "%s", g_st_notice); }
/* SV 2a: the wake channel's switch (orb_wake.h), kept as the module keeps it. */
#include "orb_reach.h"          /* the display's enum, not restated — the row's words hang on it */
static bool g_wk_reach = true;
static int  g_wk_sets;
bool orb_reach_reachable(void) { return g_wk_reach; }
/* Wake 2b (§2.4): the row wears orb_reach_display_state()'s word, and the precedence that
 * picks it is host_reach_test.py's to pin, over the shipped function itself. The harness
 * keeps the state as a settable word — the one rule it mirrors from the module is that a
 * toggled switch moves the row (off says off; back on, with no fake ever answering, sleeps). */
static orb_reach_display_t g_wk_disp = ORB_REACH_DISPLAY_ASLEEP;
orb_reach_display_t orb_reach_display_state(void) { return g_wk_disp; }
void orb_reach_set_reachable(bool on)
{
    g_wk_reach = on; g_wk_sets++;
    g_wk_disp = on ? ORB_REACH_DISPLAY_ASLEEP : ORB_REACH_DISPLAY_OFF;
}

/* WL LINK TO ACCOUNT (docs/specs/wl-wifi-link-firmware.md §5): the link's doors, kept as the
 * module keeps them — a press that starts only for a hand and stops for any press, a leave that
 * stops, a state, the glass's code — so the walk below drives the page's every row. */
#include "orb_claim_words.h"
#include "orb_link_core.h"
static int  g_lk_state, g_lk_starts, g_lk_stops, g_lk_leaves;
static void orb_claim_link_press(bool physical)
{
    if (g_lk_state != ORB_LINK_IDLE) { g_lk_state = ORB_LINK_IDLE; g_lk_stops++; }
    else if (physical) { g_lk_state = ORB_LINK_STARTING; g_lk_starts++; }
}
static void orb_claim_link_leave(void) { if (g_lk_state != ORB_LINK_IDLE) g_lk_stops++; g_lk_state = ORB_LINK_IDLE; g_lk_leaves++; }
static int  orb_claim_link_state(void) { return g_lk_state; }
static bool orb_claim_link_glass(char *qr, size_t qrcap, char *user, size_t usercap, char *typed, size_t typedcap)
{
    const bool on = g_lk_state == ORB_LINK_SHOWING;
    if (qr && qrcap) snprintf(qr, qrcap, "%s", on ? "https://theorb.studio/link?c=BCDF-GHJK" : "");
    if (user && usercap) snprintf(user, usercap, "%s", on ? "BCDF-GHJK" : "");
    if (typed && typedcap) snprintf(typed, typedcap, "%s", on ? "theorb.studio/link   id ee:ff" : "");
    return on;
}
static void orb_claim_link_row(char *out, unsigned outsz, bool qr_rested)
{
    snprintf(out, outsz, "%s", g_lk_state == ORB_LINK_SHOWING ? (qr_rested ? "code BCDF-GHJK - turn to show it" : "BCDF-GHJK - press to stop")
                              : g_lk_state == ORB_LINK_STARTING ? "getting a code..." : "press for a code");
}
static void orb_claim_link_site(char *out, unsigned outsz) { snprintf(out, outsz, "not linked - links to theorb.studio"); }

/* SM SITE MOVE (docs/specs/sm-site-move-firmware.md §4): the move's order and the page's header
 * while one runs, kept as the module keeps them — the order fills the header, and an idle orb's
 * header is nothing. */
static int  g_lk_moves;
static char g_lk_moving[96] = "";
static void orb_claim_link_move(const char *origin)
{
    g_lk_moves++;
    snprintf(g_lk_moving, sizeof g_lk_moving, "%s", origin);
}
static bool orb_claim_link_moving(char *out, unsigned outsz)
{
    if (!g_lk_moving[0]) { if (out && outsz) out[0] = '\0'; return false; }
    snprintf(out, outsz, "Moving to %s", g_lk_moving + 8);   /* the core strips the scheme */
    return true;
}
static void move_header_clear(void) { g_lk_moving[0] = '\0'; }

/* FreeRTOS semaphore calls inside menu_view_service(): the lifted code must keep
 * its publish/take pair, so these are recorded rather than dropped — deleting the
 * mutex from the lift would silently test a different function. */
static int g_takes, g_gives;
typedef void *SemaphoreHandle_t;
static SemaphoreHandle_t s_res_mx;
#define portMAX_DELAY 0xFFFFFFFFu
static int xSemaphoreTake(SemaphoreHandle_t m, unsigned t) { (void)m; (void)t; g_takes++; return 1; }
static int xSemaphoreGive(SemaphoreHandle_t m) { (void)m; g_gives++; return 1; }

/* The press lifts now — it reaches the card only through the stubs — and
 * g_activations survives as the opt_sel recorder: the lifted app dispatcher
 * below counts every press the shell hands its own app. */
static int g_activations;

/* job_post() is stubbed below, after the shell's own state: the queue is
 * FreeRTOS, and what matters here is that the cursor moved (or did not), not
 * that a packet was queued. The kind enum is lifted, not restated, so a job
 * kind the menu starts posting but this file never learned about fails to
 * compile instead of passing quietly. */
static void (*g_posted_fn)(void *);
static int g_posted_pack, g_posts;

__CONSTS__

static bool   s_armed;
static int    s_cur;
static ui_t   s_ui;
static bool   s_busy;   /* the shell worker's gate, faked below */
static bool   s_dirty;
static ui_t   s_shared;

static void job_post(void (*fn)(void *), int idx)
{
    /* The worker's own busy gate, not the menu's: orb_jobs_post answers
     * INVALID_STATE while a job is outstanding and job_post() swallows it, so
     * the fake has to drop the request the same way or the suite cannot tell a
     * row that respects it from one that posts twice. */
    if (s_busy) return;
    g_posted_fn = fn; g_posted_pack = idx; g_posts++;
}

__FUNCS__

/* ---- intent-based turns ----
 * These tests are about the CLAMP, not about which way the owner's knob points.
 * Asking for +1 literally hardcoded the old sense, so the day the mounting decided
 * that clockwise means up, seven of them went red for no reason — and a suite that
 * cries wolf gets ignored, which is worse than no suite. The direction itself is
 * pinned where it belongs, in tools/host_knob_test.py; here the turn is derived from
 * the shipped helper, so these checks say what they mean and survive a remount. */
static int g_delta_down;                 /* set from knob_row_step() before use */
static void turn_down(int detents) { menu_view_apply_input(g_delta_down * detents, false); }
static void turn_up(int detents)   { menu_view_apply_input(-g_delta_down * detents, false); }

static int fails;
static void ck(const char *name, int ok) {
    printf("%s %s\n", ok ? "PASS" : "FAIL", name);
    if (!ok) fails++;
}
/* A ring, not one static buffer: with a single buffer, every rowline() call in
 * one expression overwrites the last, so a check like
 *   !strcmp(rowline(1), "2 MIN") && !strcmp(rowline(6), "1 HOUR")
 * compares row 6 against both strings and can only pass by luck — and it passed
 * while the row it named was wrong. Sixteen slots is more than any single check
 * asks for; the count is not a tuning knob, going lower would reintroduce the
 * aliasing. */
static const char *rowline(int r) {
    static char b[16][96];
    static int i;
    char *const out = b[i = (i + 1) % 16];
    bool hi = false; row_text(r, out, 96, &hi);
    return out;
}
/* v1.9.16: the top page's row whose label starts with `label`, read off the glass, or -1. The
 * page must be PG_TOP; the cursor and the page are left as they were. */
static int toprow(const char *label) {
    const menu_page_t *keep = s_pg;
    s_pg = &s_pages[PG_TOP];
    int at = -1;
    for (int r = 0; r < page_rows(); r++)
        if (!strncmp(rowline(r), label, strlen(label))) { at = r; break; }
    s_pg = keep;
    return at;
}

/* ---- the registry, as the menu sees it ------------------------------------
 * The menu's only contact with an app is through the orb_app_opt_* dispatchers,
 * so those are what a fake has to answer. The dispatchers themselves are lifted
 * and tested against the real registry in host_app_registry_test.py; restating
 * them here would test a copy. */
static char g_opt_label0[40], g_opt_val0[40], g_opt_label1[40], g_opt_val1[40];
static int  g_opt_n;
static int  g_arms;
static int  g_last_opt_sel = -1;
static size_t g_opt_app_count = 1;
/* The service tier (orb_app.h's ORB_BEHAVIOUR_MENU_ONLY), off the same settable
 * count the face apps use: g_menu_n is 0 for every case that predates it, so the
 * rows checks below keep the geometry they were written against, and the service
 * cases set it to 1 to see where the row lands and what it prints. One service is
 * enough to test a tier: two would only test the harness's array. */
/* v1.9.16: the top page places the two service rows by slug, so the fakes carry the shipped
 * slugs and titles. g_menu_n: 0 lists none, 1 lists Sound only (a build without USB), 2 lists
 * both (the shipped MSC build) in the registry's order, USB first. */
static orb_app_t g_fake_service = { .slug = "usb-files", .title = (char *)("USB Drive") };
static orb_app_t g_fake_sound = { .slug = "sound", .title = (char *)("Sound") };
#define FAKE_SERVICE (&g_fake_service)
#define FAKE_SOUND (&g_fake_sound)
static size_t g_menu_n = 0;
size_t orb_app_menu_count(void) { return g_menu_n; }
const orb_app_t *orb_app_menu_at(size_t i)
{
    if (g_menu_n == 1) return i == 0 ? FAKE_SOUND : NULL;
    if (g_menu_n >= 2) return i == 0 ? FAKE_SERVICE : i == 1 ? FAKE_SOUND : NULL;
    return NULL;
}
bool orb_app_is_menu_only(const orb_app_t *a)
{ return a == FAKE_SERVICE || a == FAKE_SOUND || a == &orb_app_themes_row; }
static orb_app_t g_fake_app, g_fake_app2;
#define FAKE_APP (&g_fake_app)
#define FAKE_APP2 (&g_fake_app2)
bool orb_app_has_options(const orb_app_t *a) { (void)a; return g_opt_n > 0; }
int  orb_app_opt_count(const orb_app_t *a) { (void)a; return g_opt_n; }
const char *orb_app_opt_label(const orb_app_t *a, int i)
{ (void)a; return (i == 0) ? g_opt_label0 : g_opt_label1; }
const char *orb_app_opt_value(const orb_app_t *a, int i)
{ (void)a; return (i == 0) ? g_opt_val0 : g_opt_val1; }
void orb_app_opt_sel(const orb_app_t *a, int i) { (void)a; g_activations++; g_last_opt_sel = i; }
/* §58: row g_note_row answers a sentence instead of an action; -1 = none does. */
static int g_note_row = -1;
const char *orb_app_opt_note(const orb_app_t *a, int i)
{ (void)a; return i == g_note_row ? "Place 1 is set in Orb Manager." : NULL; }
/* docs/knob-edit-plan.md: row 0 of the fake app is knob-edited when g_opt_editable is
 * set (0..100 from 40, fast in fives), row 1 never is; the save is recorded. */
static bool g_opt_editable;
static int g_opt_set_i = -1;
static int32_t g_opt_set_v = -999;
bool orb_app_opt_edit(const orb_app_t *a, int i, orb_opt_edit_t *e)
{
    (void)a;
    if (!g_opt_editable || i != 0) return false;
    *e = (orb_opt_edit_t){ .min = 0, .max = 100, .value = 40, .step_max = 5 };
    return true;
}
const char *orb_app_opt_fmt(const orb_app_t *a, int i, int32_t v)
{ static char b[16]; (void)a; (void)i; snprintf(b, sizeof b, "%ld", (long)v); return b; }
void orb_app_opt_set(const orb_app_t *a, int i, int32_t v) { (void)a; g_opt_set_i = i; g_opt_set_v = v; }
void orb_app_opt_arm(const orb_app_t *a, bool on) { (void)a; g_arms += on ? 1 : -1; }
/* The page's own first refusal, pinned closed: every lifted long-press test here
 * exercises the shell's group rule, which is the fall-through path the real
 * dispatcher hands the shell when no app claims the hold. */
bool orb_app_opt_long(const orb_app_t *a) { (void)a; return false; }
/* D12's answer, off a settable table: the shape checks below are the whole point
 * of lifting the shell's nesting, and they need to hand it a page that nests.
 * g_kind_hook == 0 is the NULL hook — every row OPT_ROW, the page color_picker
 * still declares — and that regression is checked with the flag clear. The bounds
 * here mirror the real dispatcher in main/app/orb_app.c on purpose: the shell must
 * never be handed an index it did not count. */
static orb_opt_kind_t g_kind[24];
static int  g_nkind;
static bool g_kind_hook = true;
orb_opt_kind_t orb_app_opt_kind(const orb_app_t *a, int i)
{
    (void)a;
    if (!g_kind_hook || i < 0 || i >= g_nkind) return OPT_ROW;
    return g_kind[i];
}
size_t orb_app_count(void) { return g_opt_app_count; }
const orb_app_t *orb_app_at(size_t i)
{
    /* Only index 0 is a real entry. Past that there is nothing, so the row
     * after the app stays exit: a fake that ignored i would answer app_row(1)
     * with the same app and print its title where the word "exit" belongs. */
    if (!g_opt_app_count) return NULL;
    if (i == 0) return FAKE_APP;
    return (i == 1 && g_opt_app_count > 1) ? FAKE_APP2 : NULL;
}

/* ---- D19's side of the registry and the broker: the PERMISSIONS ladder reads
 * the raw rows (chrome included, because a row that filtered the shell out by
 * accident would pass every count check and still show MENU as an app), so
 * the fake table carries the kinds the shipped filter sorts on. */
static orb_app_t g_fake_shell;
static int g_app_rows_n = 3;
size_t orb_app_rows(void) { return (size_t)g_app_rows_n; }
const orb_app_t *orb_app_row(size_t i)
{
    /* Honours g_app_rows_n, not just the index: the worker's toggle writes by
     * slot number out of a pack, and the D19 guard that refuses a slot the
     * registry no longer has can only be tested if the table can actually
     * shrink from under it. */
    if ((int)i >= g_app_rows_n) return NULL;
    if (i == 0) return FAKE_APP;
    if (i == 1) return FAKE_APP2;
    if (i == 2) return &g_fake_shell;
    return NULL;
}
int orb_app_index_of(const orb_app_t *a)
{
    if (a == FAKE_APP) return 0;
    if (a == FAKE_APP2) return 1;
    if (a == &g_fake_shell) return 2;
    return -1;
}
/* declared is what the manifest asked for at install, grants is what the gate
 * will answer — the suite scripts them apart, because the menu's whole job on
 * these pages is showing the difference rather than one of them. */
uint32_t orb_svc_declared(const orb_app_t *a)
{
    const int i = orb_app_index_of(a);
    return i < 0 ? 0 : g_decl[i];
}
uint32_t orb_svc_grants(const orb_app_t *a)
{
    const int i = orb_app_index_of(a);
    return i < 0 ? 0 : g_grnt[i];
}
uint32_t orb_svc_denied_mask(const orb_app_t *a)
{
    const int i = orb_app_index_of(a);
    return i < 0 ? 0 : g_dmask[i];
}
const char *orb_svc_cap_name(orb_cap_t c)
{
    static const char *const N[10] = { "time", "config", "ui", "art", "power",
                                       "net", "sd_read", "themes", "sound", "location" };
    return (unsigned)c < 10u ? N[c] : "?";
}
esp_err_t orb_svc_set_grant(const orb_app_t *a, orb_cap_t c, bool on)
{
    g_setg_calls++;
    g_setg_slot = orb_app_index_of(a);
    g_setg_cap = c;
    g_setg_on = on ? 1 : 0;
    if (g_setg_rc == ESP_OK && g_setg_slot >= 0)
    {
        if (on) g_grnt[g_setg_slot] |= 1u << (unsigned)c;
        else    g_grnt[g_setg_slot] &= ~(1u << (unsigned)c);
    }
    return g_setg_rc;
}

/* ---- P5.3: the APPS page's doors and ABOUT's facts -------------------------
 * The catalog reaches the machine through calls the older pages never made.
 * Each is recorded rather than performed: this suite owns which row posts what
 * and which sentence lands on the status line, not the flash write behind it
 * (that is host_orbapp_install_test.py's subject). The refusal texts are
 * scripted per check because the row's job is to pass the door's own words
 * through verbatim.
 *
 * The slot a call names is resolved from the SLUG rather than an index: the
 * pack a press builds carries an index, so slug-out/slot-back is exactly the
 * round trip a wrong shift would corrupt without a sound. */
esp_err_t orb_app_activate(const orb_app_t *a)
{
    g_act_calls++; g_act_slot = orb_app_index_of(a);
    return (esp_err_t)g_act_rc;
}
esp_err_t orb_app_clear_faults(const char *slug, char *why, size_t whysz)
{
    g_en_calls++; g_en_on = 1;
    g_en_slot = (slug && !strcmp(slug, g_fake_app.slug))  ? 0 :
                (slug && !strcmp(slug, g_fake_app2.slug)) ? 1 :
                (slug && !strcmp(slug, g_fake_shell.slug))? 2 : -1;
    if (g_en_rc != ESP_OK && why && whysz) snprintf(why, whysz, "%s", g_en_why);
    return (esp_err_t)g_en_rc;
}
esp_err_t orb_app_uninstall(const char *slug, char *why, size_t whysz)
{
    g_un_calls++;
    g_un_slot = (slug && !strcmp(slug, g_fake_app.slug))  ? 0 :
                (slug && !strcmp(slug, g_fake_app2.slug)) ? 1 :
                (slug && !strcmp(slug, g_fake_shell.slug))? 2 : -1;
    if (g_un_rc != ESP_OK && why && whysz) snprintf(why, whysz, "%s", g_un_why);
    return (esp_err_t)g_un_rc;
}
/* Which entry the glass is showing decides both "on the dial" rows. Settable so
 * a check can put one of the fakes on the glass and watch the label follow. */
static const orb_app_t *g_current;
const orb_app_t *orb_app_current(void) { return g_current; }
/* k2-4: the pair gate parks the dial on the home entry before it paints, and
 * asks who is on the glass to know. The fakes answer with the same record the
 * rest of the suite steers, so the gate's park-once rule is real in the tests:
 * g_home_of answers what input_router_current will say afterwards. */
static const orb_app_t *g_home_of;
const orb_app_t *input_router_current(void) { return g_current; }
const orb_app_t *orb_app_home(void) { return g_home_of; }
const char *orb_svc_fault_reason(const orb_app_t *a) { (void)a; return g_fault_why; }
static const host_app_desc_t *esp_app_get_description(void) { return &g_desc; }
static const char *g_ip = "192.168.2.32";       /* "" = not on a network */
static const char *orb_net_ip_str(void) { return g_ip; }
static const char *orb_net_tz_current(void) { return "Europe/Bucharest"; }

/* k2-4: the pairing face and the paired list, faked the way the zone list fakes
 * the rest of the network. The request lives in these few lines: pair_answer
 * clears it, the way the gate does the moment an answer lands, so the card's own
 * leave-when-it-ends branch is driven by a real state change, not by a flag the
 * test nudges by hand. The list is plain data: rows read fresh on every repaint,
 * and a removal that shifts the list the way orb_net's does. */
static bool g_pair_on = false;
static char g_pair_code[7] = "491802";      /* six digits and the NUL, as the accessor takes */
static char g_pair_name[33] = "Pixel 9";
static char g_pair_kind[16] = "phone";
static int  g_pair_answers = 0;          /* how many answers the card handed the gate */
static bool g_pair_yes = false;          /* the last one's verdict */
static int  g_pair_reads = 0;

bool orb_net_pair_on_glass(char code[7], char name[33], const char **kind)
{
    g_pair_reads++;
    if (!g_pair_on) return false;
    snprintf(code, 7, "%s", g_pair_code);
    snprintf(name, 33, "%s", g_pair_name);
    *kind = g_pair_kind;
    return true;
}
void orb_net_pair_answer(bool yes)
{
    g_pair_answers++;
    g_pair_yes = yes;
    g_pair_on = false;                   /* the request ends with the answer */
}

static int  g_paired_n = 0;              /* paired rows, in list order */
static int  g_removed = -1;              /* the row the last removal took */
static int  g_removes = 0;
static bool g_time_synced = true;

/* k2b-3: the reset card's face, faked the way the pairing card's is above. The
 * ask lives in these few lines, and the answers end it the way the core's do: a
 * no is gone at once, a yes lands only once and leaves the card UP — because the
 * glass has to keep saying what it promised until the restart takes the orb
 * down, and a fake that dropped the card on the yes would test a state the
 * shipped accessor never reports. g_reset_confirm is the core's own arm delay:
 * while it says false, a press is neither a yes nor a no (§3.2). */
static bool g_reset_on = false;
static char g_reset_name[33] = "Orb Manager";
static char g_reset_kind[16] = "manager";
static int  g_reset_answers = 0;           /* how many answers the card handed the gate */
static bool g_reset_yes = false;           /* the last one's verdict */
static int  g_reset_reads = 0;             /* the poll's cheap question, counted */
static bool g_reset_confirm = true;        /* false: the arm delay swallows the press */
static bool g_reset_confirmed = false;     /* the core's state, once the yes landed */

bool orb_net_reset_on_glass(char name[33], const char **kind)
{
    g_reset_reads++;
    if (!g_reset_on) return false;
    snprintf(name, 33, "%s", g_reset_name);
    *kind = g_reset_kind;
    return true;
}
bool orb_net_reset_answer(bool yes)
{
    g_reset_answers++;
    g_reset_yes = yes;
    if (!yes) { g_reset_on = false; return false; }              /* the no ends the ask */
    if (!g_reset_confirm || g_reset_confirmed) return false;     /* not the press that counts */
    g_reset_confirmed = true;
    return true;
}
/* Every ask starts where the last one ended, and a test that forgets to say so
 * would inherit the previous card's state through the gate's own record. */
static void reset_clear(void)
{
    g_reset_on = false; g_reset_answers = 0; g_reset_yes = false; g_reset_reads = 0;
    g_reset_confirm = true; g_reset_confirmed = false;
    s_reset_up = 0; s_reset_painted = -1; s_reset_yes = false; s_reset_copy[0] = '\0';
    g_reset_name[0] = '\0'; snprintf(g_reset_name, sizeof g_reset_name, "%s", "Orb Manager");
    g_reset_kind[0] = '\0'; snprintf(g_reset_kind, sizeof g_reset_kind, "%s", "manager");
}

/* wm-3 §3.1/§3.2: the moved card's face, faked the way the reset card's above is. Two
 * once-flags and one invite are the whole state the card reads: the moved address is
 * spent by the take that returns it (the shipped flag is a once, and a fake that kept
 * answering would test a card that never comes down), the glass's invite is live until
 * something spends or cancels it, and the paired note is gone the moment it is read.
 * The badge recorder is the only way to see the note at all: the pill is LVGL, and this
 * harness has no display. */
static bool g_moved_flag = false;
static char g_moved_ip[16] = "192.168.9.11";
static int  g_moved_takes = 0;
static bool g_inv_glass = true;                /* false: a build or a moment with no rng */
static int  g_inv_mints = 0, g_inv_cancels = 0;
static bool g_inv_live = false;
static char g_inv_hex[33] = "0123456789abcdef0123456789abcdef";
bool orb_net_wifi_moved_take(char ip[16])
{
    g_moved_takes++;
    if (!g_moved_flag) { ip[0] = '\0'; return false; }
    g_moved_flag = false;
    snprintf(ip, 16, "%s", g_moved_ip);
    return true;
}
bool orb_net_invite_glass(char hex[33])
{
    g_inv_mints++;
    if (!g_inv_glass) { hex[0] = '\0'; return false; }
    snprintf(hex, 33, "%s", g_inv_hex);
    g_inv_live = true;                         /* a mint is the newest invite, and only that */
    return true;
}
bool orb_net_invite_glass_live(void) { return g_inv_live; }
void orb_net_invite_glass_cancel(void) { g_inv_cancels++; g_inv_live = false; }
static bool g_note_flag = false;
static char g_note_name[33] = "Kitchen phone";
static int  g_note_takes = 0;
static int  g_badge_calls;
static uint32_t g_badge_ms;
static char g_badge_note[ORB_LINK_NOTE_MAX + 1];
bool orb_net_paired_note_take(char name[33])
{
    g_note_takes++;
    if (!g_note_flag) { name[0] = '\0'; return false; }
    g_note_flag = false;
    snprintf(name, 33, "%s", g_note_name);
    return true;
}
void orb_link_badge_note(const char *text, uint32_t ms)
{
    g_badge_calls++;
    snprintf(g_badge_note, sizeof g_badge_note, "%s", text ? text : "");
    g_badge_ms = ms;
}
static void moved_clear(void)
{
    g_moved_flag = false; g_moved_takes = 0;
    g_inv_glass = true; g_inv_mints = 0; g_inv_cancels = 0; g_inv_live = false;
    g_note_flag = false; g_note_takes = 0; g_badge_calls = 0; g_badge_note[0] = '\0';
    s_moved_up = 0; s_moved_painted = -1; s_moved_until = 0; s_moved_invite = false;
    s_moved_addr[0] = '\0'; s_moved_url[0] = '\0';
}

/* I4-2: the K1 confirm ask, faked the way the pairing card's face above is. The
 * ask lives in g_cf_on and an answer ends it, the way the core's does, so the
 * card's own leave-when-it-ends branch is driven by a real state change rather
 * than a flag the test nudges by hand. The words and the patience figure are
 * settable because the shipped accessor answers all three per poll. */
static bool     g_cf_on;                               /* an ask is pending          */
static char     g_cf_title[24] = "OLDER FIRMWARE";     /* the card's title           */
static char     g_cf_body[180] = "Install firmware 9 over 10?";   /* and its body    */
static uint32_t g_cf_left = 30000;                     /* ms of patience the ask has */
static int      g_cf_answers = 0;                      /* answers the card handed the core */
static int      g_cf_yes = -1;                         /* the last one's verdict, -1 none */

bool orb_confirm_pending(const char **title, const char **body, uint32_t *left_ms)
{
    if (!g_cf_on) return false;
    if (title)   *title   = g_cf_title;
    if (body)    *body    = g_cf_body;
    if (left_ms) *left_ms = g_cf_left;
    return true;
}
void orb_confirm_answer(bool yes)
{
    g_cf_answers++;
    g_cf_yes = yes ? 1 : 0;
    g_cf_on = false;                        /* the ask ends with the answer */
}
/* F5: the ask's keep flag (orb_confirm_ask_keep); the exit hears it once, for a yes. */
static bool g_cf_keep;
static int  g_cf_offs, g_cf_off_took = -1;
bool orb_confirm_card_off(bool took)
{
    g_cf_offs++;
    g_cf_off_took = took ? 1 : 0;
    const bool k = g_cf_keep && g_cf_yes == 1;
    g_cf_keep = false;
    return k;
}
/* Every ask starts where the last one ended, for the gate's own record too: the
 * up-edge memory is the card-up flag now, and a spent card's page must not leak
 * into the next ask's edge. */
static void confirm_clear(void)
{
    g_cf_on = false; g_cf_answers = 0; g_cf_yes = -1; g_cf_left = 30000;
    g_cf_keep = false; g_cf_offs = 0; g_cf_off_took = -1;
    s_confirm_prev = NULL; s_confirm_took = false; s_confirm_on = false;
    s_confirm_secs = 0;
}
/* I4-2: every card wakes a dimmed glass on its way up. The router's own stamping
 * runs in a poll this suite does not drive, so every count here is a card's. */
static int g_dim_wakes = 0;
void idle_dim_activity(const char *why) { (void)why; g_dim_wakes++; }

struct fake_row { char name[33]; const char *kind; uint32_t last; };
static struct fake_row rows[4];

static void paired_set(int n, const char *n1, const char *k1, uint32_t l1,
                       const char *n2, const char *k2, uint32_t l2)
{
    g_paired_n = n;
    memset(rows, 0, sizeof(rows));
    if (n > 0) { snprintf(rows[0].name, 33, "%s", n1); rows[0].kind = k1; rows[0].last = l1; }
    if (n > 1) { snprintf(rows[1].name, 33, "%s", n2); rows[1].kind = k2; rows[1].last = l2; }
}

int orb_net_paired_count(void) { return g_paired_n; }
bool orb_net_paired_row(int i, char *name, size_t cap, const char **kind, uint32_t *last_use)
{
    if (i < 0 || i >= g_paired_n) return false;
    snprintf(name, cap, "%s", rows[i].name);
    *kind = rows[i].kind;
    *last_use = rows[i].last;
    return true;
}
bool orb_net_paired_remove_row(int i)
{
    if (i < 0 || i >= g_paired_n) return false;
    g_removed = i;
    g_removes++;
    for (int j = i; j < g_paired_n - 1; j++) rows[j] = rows[j + 1];
    g_paired_n--;
    return true;
}
bool orb_net_time_synced(void) { return g_time_synced; }
/* k2b-3: the settings page's address, faked from the same g_ip the ABOUT rows
 * read, so the code's URL and the address a check steers cannot disagree about.
 * The shipped answer is "" with no address, and the fake says the same: an empty
 * g_ip is exactly the window the shipped accessor answers empty. */
const char *orb_net_page_url(void)
{
    static char url[48];
    if (!g_ip || !g_ip[0]) return "";
    snprintf(url, sizeof url, "http://%s/", g_ip);
    return url;
}
static bool orb_sd_mounted(void) { return g_sd_mounted != 0; }
static const char *orb_sd_card_id(void) { return g_sd_id; }

/* ---- D38: the card-walk tier the catalog now lists, and its doors ---------
 * orb_app_find_slug answers the registry's installed view so slug_on_dial can
 * filter the snapshot; the scan hands back a settable table; install and rm
 * record their call and answer from a settable code, exactly as the enable and
 * uninstall fakes above do. The checks set g_scan_n to decide how many card
 * rows exist and g_scan_slot_* to name them. */
static orbapp_scan_entry_t g_scan[ORB_APP_SCAN_MAX];
static int g_scan_n;
const orb_app_t *orb_app_find_slug(const char *slug)
{
    if (!slug || !slug[0]) return NULL;
    if (!strcmp(slug, g_fake_app.slug))  return g_fake_app.installed  ? FAKE_APP  : NULL;
    if (!strcmp(slug, g_fake_app2.slug)) return g_fake_app2.installed ? FAKE_APP2 : NULL;
    return NULL;
}
int orb_app_scan(orbapp_scan_entry_t *out, int cap)
{
    int n = g_scan_n < cap ? g_scan_n : cap;
    for (int i = 0; i < n; i++) out[i] = g_scan[i];
    return n;
}
static int g_install_calls, g_install_rc, g_rm_calls, g_rm_rc;
static char g_install_stem[64], g_rm_rel[96];
esp_err_t orb_app_install(const char *stem, char *why, size_t whysz)
{
    g_install_calls++;
    if (stem) snprintf(g_install_stem, sizeof g_install_stem, "%s", stem);
    if (g_install_rc != ESP_OK && why && whysz) snprintf(why, whysz, "install refused");
    return (esp_err_t)g_install_rc;
}
esp_err_t orb_sd_fm_rm(const char *rel, bool recursive, int *removed_out)
{
    (void)recursive;
    g_rm_calls++;
    if (rel) snprintf(g_rm_rel, sizeof g_rm_rel, "%s", rel);
    if (g_rm_rc != ESP_OK) return (esp_err_t)g_rm_rc;
    if (removed_out) *removed_out = 1;
    return ESP_OK;
}

static const void *host_painted_page(void) { return s_pg; }

int main(void)
{
    /* The fake app carries a title so the header check means something. */
    g_fake_app.slug = "clock"; g_fake_app.title = "Clock";
    /* A distinct second app, so "a second app adds a row" cannot pass by
     * reading the first one's title twice. */
    g_fake_app2.slug = "hue"; g_fake_app2.title = "HSB";
    /* B3's third row: chrome that perm_rows must filter out by kind, not by
     * position — installed like an app, invisible to the ladder like chrome. */
    g_fake_shell.slug = "menu"; g_fake_shell.title = "Menu";
    g_fake_shell.kind = ORB_APP_KIND_SHELL; g_fake_shell.installed = true;
    g_fake_app.installed = true; g_fake_app2.installed = true;
    g_desc.version = "abc1234"; g_sd_mounted = 1; g_sd_id = "SDSC"; g_current = NULL;
    g_fault_why = ""; g_en_why = ""; g_un_why = "";

#ifndef CONFIG_ORB_LINK_UI
    /* ---- CONFIG_ORB_LINK_UI off (the shipped default since v1.9.15). Since v1.9.16 (owner
     * 2026-12-01) the switch no longer moves the top page at all: the major Link to account /
     * Studio Mode row left the dial with the STUDIO MODE page (the carousel links and opens
     * Studio Mode), so linked or not, the OFF build draws the same page, and no row of it wears
     * either of the link's words. This block is ALL the OFF build runs. */
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false; g_phys = true;
    g_opt_app_count = 0; g_opt_n = 0; g_menu_n = 2;
    for (int linked = 0; linked < 2; linked++) {
        g_st_linked = linked; g_st_on = linked;
        const int H = top_os_rows();
        ck(linked ? "link off: linked, the top page carries ten rows, then exit"
                  : "link off: unlinked, the top page carries ten rows, then exit",
           H == 10 && page_rows() == 11);
        int r, leak = 0;
        char t[96]; bool hi;
        for (r = 0; r < page_rows(); r++) {
            row_text(r, t, sizeof t, &hi);
            if (!strcmp(t, ORB_MENU_W_LINK_ACCOUNT) || !strcmp(t, ORB_LINK_W_PAGE) ||
                !strcmp(t, ORB_MENU_W_STUDIO_MODE) || strstr(t, "STUDIO"))
                leak = r + 1;
        }
        ck(linked ? "link off: linked, no row is a link or Studio Mode door"
                  : "link off: unlinked, no row is a link or Studio Mode door", !leak);
    }
    printf(fails ? "HARNESS FAILURES %d\n" : "HARNESS OK\n", fails);
    return fails ? 1 : 0;
#endif

    /* ---- unarmed is a title card, not a list ---- */
    s_armed = false; s_pg = &s_pages[PG_LANDING]; s_cur = 0; s_busy = false;
    g_delta_down = knob_row_step(1);
    ck("unarmed has no rows", page_rows() == 0);
    turn_down(1);
    ck("unarmed ignores rotate", s_cur == 0);
    g_activations = 0;
    menu_view_apply_input(0, true);
    /* The press is observed, not merely counted: activate() lifts, so a press
     * that leaked past the armed guard would reach the landing page's act() —
     * which is NULL, and the two g_ counters make that visible instead of a
     * counter that only existed to be incremented. */
    g_posts = 0;
    s_pg = &s_pages[PG_DISPLAY];  /* a list left set behind a disarm: only the
                                   * armed guard in apply_input answers this, not
                                   * the landing's missing rows — activate() would
                                   * post the dim write straight through it. */
    menu_view_apply_input(0, true);
    ck("unarmed ignores press",
       g_activations == 0 && g_posts == 0 && s_cur == 0 && s_pg == &s_pages[PG_DISPLAY]);
    s_pg = &s_pages[PG_LANDING];

    /* ---- armed top page ---- */
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false;
    /* One fake app declaring two option rows, which is what earns it a line on
     * the top page. g_opt_n starts at 0 for the earlier unarmed checks. */
    g_opt_app_count = 1; g_opt_n = 2;
    snprintf(g_opt_label0, sizeof g_opt_label0, "diver");
    snprintf(g_opt_val0, sizeof g_opt_val0, "on the dial");
    snprintf(g_opt_label1, sizeof g_opt_label1, "neon"); g_opt_val1[0] = '\0';
    /* v1.9.16 (owner 2026-12-01): what someone sets at the orb without a phone, in the owner's
     * order — DISPLAY, Sound, APPS, UNITS, PAIRING, DEVELOPER, RESTART, FACTORY RESET, USB
     * Drive, ABOUT — then exit. Sound and USB Drive are the service tier's own rows, placed
     * by slug: g_menu_n == 0 here lists neither, so the OS run reads alone first. Every index
     * past this block is read off the glass (toprow) or derived from top_os_rows(), because a
     * check that hardcodes "exit is row 5" goes red for the wrong reason the day a row moves. */
    g_menu_n = 0;
    const int OSN = top_os_rows(), EXIT = OSN;
    ck("with no service listed the top page is the OS's eight rows, then exit; an app with "
       "options adds none", OSN == 8 && page_rows() == 9);
    ck("row order DISPLAY/APPS/UNITS/PAIRING/DEVELOPER/RESTART/FACTORY RESET/ABOUT/EXIT (owner 2026-12-02: one case)",
       !strcmp(rowline(0),"DISPLAY") && !strcmp(rowline(1),"APPS") &&
       !strcmp(rowline(2),"UNITS") && !strcmp(rowline(3),"PAIRING") &&
       !strcmp(rowline(4),"DEVELOPER") && !strcmp(rowline(5),"RESTART") &&
       !strcmp(rowline(6),"FACTORY RESET") && !strcmp(rowline(7),"ABOUT") &&
       !strcmp(rowline(EXIT), "EXIT"));
    g_menu_n = 2; g_opt_val0[0] = '\0';
    ck("the shipped build (both services): Sound second, USB Drive above ABOUT, ten rows",
       top_os_rows() == 10 && page_rows() == 11 &&
       !strcmp(rowline(0),"DISPLAY") && !strcmp(rowline(1),"SOUND") &&
       !strcmp(rowline(2),"APPS") && !strcmp(rowline(3),"UNITS") &&
       !strcmp(rowline(4),"PAIRING") && !strcmp(rowline(5),"DEVELOPER") &&
       !strcmp(rowline(6),"RESTART") && !strcmp(rowline(7),"FACTORY RESET") &&
       !strcmp(rowline(8),"USB DRIVE") && !strcmp(rowline(9),"ABOUT") &&
       !strcmp(rowline(10), "EXIT"));
    g_menu_n = 1;
    ck("a build without USB has no USB row, and ABOUT moves up into its place",
       top_os_rows() == 9 && !strcmp(rowline(1),"SOUND") && !strcmp(rowline(7),"FACTORY RESET") &&
       !strcmp(rowline(8),"ABOUT") && !strcmp(rowline(9), "EXIT"));
    {   int leak = 0;
        for (int r = 0; r < page_rows(); r++)
            if (strstr(rowline(r), "STUDIO") || strstr(rowline(r), "STUDIO") ||
                strstr(rowline(r), "LINK") || strstr(rowline(r), "OF 8") ||
                strstr(rowline(r), "PAIRED")) leak = r + 1;
        ck("no STUDIO MODE row, no link row, no slot count, PAIRED renamed PAIRING", !leak); }
    g_menu_n = 0;
    /* UNITS (weather-plan §2.1): four knob-edited rows and back, each naming the
     * choice in force, and an edit's range is that quantity's choices. */
    { const page_t *spg = NULL; (void)spg;
      const menu_page_t *keep = s_pg; const int keepc = s_cur;
      s_pg = &s_pages[PG_UNITS];
      g_units = (orb_units_t){ ORB_UNIT_F, ORB_UNIT_KN, ORB_UNIT_NM, ORB_UNIT_12H, ORB_UNIT_MMHG };
      ck("UNITS lists temperature, speed, distance, time and pressure, then back",
         page_rows() == 6 && !strcmp(rowline(0), "TEMPERATURE:  \xC2\xB0" "F") &&
         !strcmp(rowline(1), "SPEED:  KN") && !strcmp(rowline(2), "DISTANCE:  NM") &&
         !strcmp(rowline(3), "TIME:  12-HOUR") && !strcmp(rowline(4), "PRESSURE:  MMHG") &&
         !strcmp(rowline(5), "<- BACK"));
      {   /* owner ruling (bench round 2, R12): capitals everywhere but inside parentheses */
          char cb[64];
          strlcpy(cb, "dim when idle:  on (supporting Text) <- back", sizeof cb);
          menu_caps(cb);
          ck("the dial menu's capitals stop at a parenthesis and start again after it",
             !strcmp(cb, "DIM WHEN IDLE:  ON (supporting Text) <- BACK"));
          strlcpy(cb, "a (b (c) d) e", sizeof cb);
          menu_caps(cb);
          ck("and a nested parenthesis keeps its case to the outer close", !strcmp(cb, "A (b (c) d) E"));
      }
      menu_edit_t e; memset(&e, 0, sizeof e);
      ck("a unit row edits through its own choices, wrapping",
         edit_units(0, &e) && e.r.min == 0 && e.r.max == 1 && e.r.wrap && e.v == ORB_UNIT_F &&
         edit_units(2, &e) && e.r.max == 2 && e.v == ORB_UNIT_NM &&
         edit_units(3, &e) && e.r.max == 1 && e.v == ORB_UNIT_12H &&
         edit_units(4, &e) && e.r.max == 2 && e.v == ORB_UNIT_MMHG && !edit_units(5, &e));
      g_units = (orb_units_t){ 0, 0, 0, 0, 0 };
      s_pg = keep; s_cur = keepc; }
    /* An app's settings are on its own APPS page now, so a second app that
     * declares options still adds nothing here. */
    g_opt_app_count = 2;
    ck("a second app declaring options adds no top row either", page_rows() == OSN + 1);
    g_opt_app_count = 1;

    /* ---- D36: the service tier, placed by slug (v1.9.16) -------------------
     * A row with options and no face. The registry owns which services exist; the menu's job
     * is to place the row where the owner's order puts it, print its state on it, and hand
     * the press to the same option hooks a face page uses. */
    g_menu_n = 2;
    snprintf(g_opt_label0, sizeof g_opt_label0, "Restart as card reader");
    g_opt_val0[0] = '\0';
    const int SVC = toprow("USB DRIVE"), SND = toprow("SOUND");
    ck("the USB row stands above ABOUT, Sound second", SVC == 8 && SND == 1 &&
       !strcmp(rowline(SVC + 1), "ABOUT"));
    snprintf(g_opt_val0, sizeof g_opt_val0, "armed");
    ck("a service row prints its own state", !strcmp(rowline(SVC), "USB DRIVE  (armed)") &&
       !strcmp(rowline(SND), "SOUND  (armed)"));
    {   int low = -1;    /* owner 2026-12-02 (bench 24): one case on the top page, values aside */
        for (int r = 0; r < page_rows(); r++) {
            const char *t = rowline(r);
            for (const char *c = t; *c && strncmp(c, "  (", 3); c++)
                if (*c >= 'a' && *c <= 'z') low = r;
        }
        ck("every top-page row label is in capitals (exit and the services' titles too), a value keeps its case",
           low < 0); }
    /* A service the registry does not list (a failed init, a build without it) has no row. */
    g_menu_n = 0;
    ck("a service with no registry entry has no row, and exit moves back up",
       page_rows() == OSN + 1 && !strcmp(rowline(OSN), "EXIT") && toprow("USB DRIVE") < 0);
    g_menu_n = 2;
    /* Pressing it goes to the option page and arms the knob, exactly as a face
     * app row does: the shell has no second code path for a service. */
    g_opt_n = 1;
    const int act0 = g_activations;
    s_pg = &s_pages[PG_TOP]; s_cur = SVC;
    menu_view_apply_input(0, true);
    ck("a press on a service row opens its page and arms the knob",
       s_pg == &s_pages[PG_APP] && s_cur == 0 && s_app == FAKE_SERVICE &&
       g_arms == 1 && page_rows() == 2 &&
       !strcmp(rowline(0), "RESTART AS CARD READER  (armed)") &&
       !strcmp(rowline(1), "<- BACK"));
    menu_view_apply_input(0, true);
    ck("the service answers the press through the same option hooks a face uses",
       g_activations == act0 + 1 && g_last_opt_sel == 0);
    s_cur = page_rows() - 1;
    menu_view_apply_input(0, true);
    ck("back from a service lands on its own top row and disarms",
       s_pg == &s_pages[PG_TOP] && s_cur == SVC && g_arms == 0);
    s_cur = SND;
    menu_view_apply_input(0, true);
    ck("the Sound row opens the Sound service's own page",
       s_pg == &s_pages[PG_APP] && s_app == FAKE_SOUND && g_arms == 1);
    s_cur = page_rows() - 1;
    menu_view_apply_input(0, true);
    ck("and back lands on the Sound row", s_pg == &s_pages[PG_TOP] && s_cur == SND);
    g_menu_n = 0;
    g_opt_n = 2;

    /* ---- the clamp, both ends, no wrap ---- */
    g_delta_down = knob_row_step(1);      /* derived, never assumed */
    ck("a list turn exists to ask for", g_delta_down != 0);
    s_cur = 0;
    turn_up(1);
    ck("rotate past the top clamps to 0", s_cur == 0);
    s_cur = EXIT;
    turn_down(1);
    ck("rotate past the bottom clamps to last", s_cur == EXIT);
    s_cur = 1;
    turn_down(99);
    ck("one detent per event, no flying", s_cur == 2);
    s_cur = 2;
    turn_up(99);
    ck("and not backwards either", s_cur == 1);
    menu_view_apply_input(0, false);
    ck("zero delta is not a move", s_cur == 1);

    /* ---- presses, through the table ----
     * The dispatcher lifted with the table, so the shell's navigation half is
     * testable here for the first time: which page a row opens, which cursor
     * it opens with, what the back row and the exit row do. Each answer used
     * to be a switch arm only the bench could reach. */
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false;
    g_homes = 0; g_menu_exits = 0; g_posts = 0; g_arms = 0; g_activations = 0;
    nvs_reset(); g_nvs_opens = 0;               /* the store-on-exit check below reads a clean slot */
    g_opt_n = 2; g_opt_app_count = 1; g_kind_hook = false;
    s_cur = toprow("DISPLAY");
    menu_view_apply_input(0, true);
    ck("DISPLAY opens at its first row",
       s_pg == &s_pages[PG_DISPLAY] && s_cur == 0);
    s_cur = 3; g_dim_to = 600;
    menu_view_apply_input(0, true);
    ck("the timeout row enters the knob edit on the value in force, on its own page",
       s_edit.on && s_pg == &s_pages[PG_DISPLAY] && s_cur == 3 && s_edit.e.v == 10);
    menu_view_apply_input(0, true);
    ck("a second press saves the value through the job and ends the edit",
       !s_edit.on && g_posts == 1 && g_posted_fn == job_dim_to && g_posted_pack == 10 &&
       s_pg == &s_pages[PG_DISPLAY] && s_cur == 3);
    g_posts = 0;
    s_pg = &s_pages[PG_TOP]; s_cur = toprow("APPS");
    menu_view_apply_input(0, true);
    ck("APPS opens the app list",
       s_pg == &s_pages[PG_APPS] && s_cur == 0);
    s_pg = &s_pages[PG_TOP]; s_cur = toprow("ABOUT");
    menu_view_apply_input(0, true);
    ck("the ABOUT row opens ABOUT on the address, as a row: the QR is the Phone card's alone",
       s_pg == &s_pages[PG_ABOUT] && s_cur == 0 && !about_qr_on());
    s_pg = &s_pages[PG_APPS]; s_cur = 0; g_scan_n = 0; s_card_n = 0;
    menu_view_apply_input(0, true);
    ck("an app row in APPS opens the app flat on its first row, knob armed",
       s_pg == &s_pages[PG_APP] && s_cur == 0 && s_group_open == -1 && g_arms == 1);
    menu_view_apply_input(0, true);
    ck("a press on an option row reaches the app at its own row number",
       g_activations == 1 && g_last_opt_sel == 0);
    s_cur = page_rows() - 1;
    menu_view_apply_input(0, true);
    ck("back from the app lands on that app's own row in APPS and disarms it",
       s_pg == &s_pages[PG_APPS] && s_cur == 0 && g_arms == 0);
    go_back();
    s_cur = page_rows() - 1;
    menu_view_apply_input(0, true);
    ck("the last row of the top page now exits through the new door",
       !s_armed && s_pg == &s_pages[PG_LANDING] && g_menu_exits == 1 && g_homes == 0);
    /* The ruling rides on the sub-pages too: a hold from anywhere in the menu,
     * with nothing open to collapse, is the door out — and the disarm inside
     * it is where item 3 stores the place the owner was working. */
    nvs_reset();
    s_armed = true; s_pg = &s_pages[PG_DISPLAY]; s_cur = 3;
    menu_view_opt_long();
    ck("the hold on DISPLAY takes the press and exits the menu",
       g_menu_exits == 2 && !s_armed && s_pg == &s_pages[PG_LANDING]);
    ck("the exit from DISPLAY stores the page and the row",
       g_nvs_written && g_nvs_pg == PG_DISPLAY && g_nvs_cur == 3);
    /* ---- K1-4 DEVELOPER: the mode row's two physical presses -----------------
     * The lifted page runs against the sigstore/jobs/router stubs above: the
     * flag is scripted, the setter records, the reboot counts, and the raw-press
     * latch answers exactly what each check asks for. The mutants below remove
     * one promise this walk makes apiece; none of them survives it. */
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = toprow("DEVELOPER"); s_busy = false;
    g_devmode = false; g_devmode_sets = 0; g_devmode_rc = ESP_OK; g_reboots = 0; g_phys = true;
    menu_view_apply_input(0, true);
    ck("the DEVELOPER row opens the DEVELOPER page at its mode row",
       s_pg == &s_pages[PG_DEV] && s_cur == 0);
    s_dev_arm = -1; s_dev_err = false; s_dev_restarting = false;
    ck("DEVELOPER is the mode row and back, off spelled as off",
       page_rows() == 2 && !strcmp(rowline(0), "DEVELOPER MODE:  OFF") &&
       !strcmp(rowline(1), "<- BACK"));
    ck("the page names itself and the hint says push: change",
       !strcmp(title_dev(), "DEVELOPER") &&
       !strcmp(page_hint(), "rotate: choose   push: change"));
    g_phys = false;                          /* an orb.inject / h_screen press    */
    menu_view_apply_input(0, true);
    ck("an injected press does not arm the mode row",
       g_devmode_sets == 0 && s_dev_arm == -1 &&
       !strcmp(rowline(0), "DEVELOPER MODE:  OFF"));
    g_phys = true;                           /* the encoder's own press           */
    menu_view_apply_input(0, true);
    ck("the first physical press arms, and the ask names the way it would turn",
       s_dev_arm == 0 && g_devmode_sets == 0 &&
       !strcmp(rowline(0), "PRESS AGAIN TO TURN ON (unsigned apps run; restarts)"));
    turn_down(1); turn_up(1);                /* one detent each way               */
    ck("a turn disarms, and the row is the plain flag again",
       s_dev_arm == -1 && g_devmode_sets == 0 &&
       !strcmp(rowline(0), "DEVELOPER MODE:  OFF"));
    menu_view_apply_input(0, true);          /* arm                               */
    g_phys = false; menu_view_apply_input(0, true);
    ck("an injected press while armed disarms instead of confirming",
       s_dev_arm == -1 && g_devmode_sets == 0);
    g_phys = true;
    menu_view_apply_input(0, true);          /* arm                               */
    menu_view_apply_input(0, true);          /* confirm: off -> on                */
    ck("the second physical press writes the flag the toggle way",
       g_devmode_sets == 1 && g_devmode_set_last == true && g_devmode == true);
    ck("an accepted write says restarting and queues the sanctioned reboot",
       g_reboots == 1 && !strcmp(g_reboot_why, "developer mode") &&
       !strcmp(rowline(0), "RESTARTING..."));
    s_dev_restarting = false;                /* the reboot lands; this boot seals on */
    ck("the row reads the flag it just moved",
       !strcmp(rowline(0), "DEVELOPER MODE:  ON"));
    g_devmode_rc = ESP_FAIL; g_devmode_sets = 0;
    menu_view_apply_input(0, true);          /* arm on the on flag                */
    ck("armed on an on flag, the ask names turning off",
       !strcmp(rowline(0), "PRESS AGAIN TO TURN OFF (unsigned apps stop; restarts)"));
    menu_view_apply_input(0, true);          /* confirm, refused by the store     */
    ck("a refused write shows its own words and changes nothing",
       !strcmp(rowline(0), "COULD NOT SAVE; NOTHING CHANGED") && g_devmode == true &&
       g_reboots == 1 && s_dev_arm == -1);
    g_devmode_rc = ESP_OK;
    menu_view_apply_input(0, true);          /* the refusal is a moment, not a state */
    ck("the row arms fresh after a refusal",
       !strcmp(rowline(0), "PRESS AGAIN TO TURN OFF (unsigned apps stop; restarts)"));
    menu_view_opt_long();                    /* a hold: unarm_arms, and the door out */
    ck("a long press disarms the developer row", s_dev_arm == -1);
    s_armed = true; s_pg = &s_pages[PG_DEV]; s_cur = 0; g_devmode_sets = 0;
    menu_view_apply_input(0, true);
    ck("and the press after that hold arms rather than confirms",
       s_dev_arm == 0 && g_devmode_sets == 0);
    s_cur = 1;                               /* the cursor onto the back row      */
    menu_view_apply_input(0, true);          /* and a press: leaving while armed  */
    ck("back from DEVELOPER lands on the top page's DEVELOPER row",
       s_pg == &s_pages[PG_TOP] && s_cur == toprow("DEVELOPER") && s_cur >= 0);
    ck("leaving the page with an arm up disarms it (no arm rides the page)",
       s_dev_arm == -1 && g_devmode_sets == 0);
    s_cur = toprow("DEVELOPER");
    menu_view_apply_input(0, true);          /* re-open DEVELOPER                 */
    ck("and the row greets re-entry with the plain flag, not the ask it was left on",
       s_pg == &s_pages[PG_DEV] && s_cur == 0 && s_dev_arm == -1 &&
       !strcmp(rowline(0), "DEVELOPER MODE:  ON"));
    dev_disarm();
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false;
    g_devmode = false; g_phys = true;
    s_uninst_arm = -1;
    ck("the walk leaves the shell clean for the checks below it",
       s_pg == &s_pages[PG_TOP] && s_cur == 0);
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0;

    /* ---- v1.9.16: RESTART and FACTORY RESET, two physical presses each ---------------------
     * For when no phone is around (owner 2026-12-01). The DEVELOPER page's ask: a physical
     * press arms, a second physical press on the same row does it, a turn, a hold or leaving
     * disarms, and an injected press neither arms nor confirms. */
    for (int sz = 0; sz < 3; sz++) {      /* the layout without services, with Sound, with both */
        g_menu_n = (size_t)sz;
        ck(sz == 0 ? "RESTART and FACTORY RESET sit together above ABOUT (no services)"
           : sz == 1 ? "RESTART and FACTORY RESET sit together above ABOUT (Sound only)"
                     : "RESTART and FACTORY RESET sit together, USB Drive between them and ABOUT",
           toprow("FACTORY RESET") == toprow("RESTART") + 1 &&
           toprow("ABOUT") == toprow("FACTORY RESET") + (sz == 2 ? 2 : 1) &&
           toprow("ABOUT") == top_os_rows() - 1);
    }
    g_menu_n = 2;
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = toprow("RESTART"); s_busy = false; g_phys = true;
    g_reboots = 0; g_reboot_rc = ESP_OK;
    menu_view_apply_input(0, true);
    ck("the RESTART row opens its page on the door, at rest",
       s_pg == &s_pages[PG_RESTART] && s_cur == 0 && page_rows() == 2 &&
       !strcmp(rowline(0), "RESTART THE ORB") && !strcmp(rowline(1), "<- BACK") &&
       !strcmp(page_title(), "RESTART") &&
       !strcmp(page_hint(), "push twice: the orb restarts   turn: cancel"));
    g_phys = false; menu_view_apply_input(0, true);
    ck("restart: an injected press does not arm", s_cfm_arm == -1 && g_reboots == 0 &&
       !strcmp(rowline(0), "RESTART THE ORB"));
    g_phys = true; menu_view_apply_input(0, true);
    ck("restart: the first physical press asks", s_cfm_arm == PG_RESTART && g_reboots == 0 &&
       !strcmp(rowline(0), "PRESS AGAIN TO RESTART"));
    turn_down(1);
    ck("restart: a turn cancels the ask and the cursor stays on the row (bench 26)",
       s_cfm_arm == -1 && s_cur == 0 && !strcmp(rowline(0), "RESTART THE ORB"));
    menu_view_apply_input(0, true); turn_up(1);
    ck("restart: a turn the other way (CW, at the top) cancels it too, cursor unmoved",
       s_cfm_arm == -1 && s_cur == 0 && g_reboots == 0);
    {   /* v1.9.16 bench (26): the arm runs out after 5 s with no second press. */
        menu_view_apply_input(0, true);
        cfm_tick(s_cfm_arm_us + CFM_ARM_US - 1);
        ck("restart: the arm stands just under 5 s", s_cfm_arm == PG_RESTART);
        cfm_tick(s_cfm_arm_us + CFM_ARM_US);
        ck("restart: and is gone at 5 s, the row at rest", s_cfm_arm == -1 && !strcmp(rowline(0), "RESTART THE ORB"));
        menu_view_apply_input(0, true);
        ck("restart: so the next press only asks again", s_cfm_arm == PG_RESTART && g_reboots == 0);
        turn_down(1); }
    menu_view_apply_input(0, true);
    g_phys = false; menu_view_apply_input(0, true);
    ck("restart: an injected second press disarms instead of restarting",
       s_cfm_arm == -1 && g_reboots == 0);
    g_phys = true;
    menu_view_apply_input(0, true); menu_view_apply_input(0, true);
    ck("restart: two physical presses queue the owner's reboot and say so",
       g_reboots == 1 && !strcmp(g_reboot_why, "restart on the dial") &&
       !strcmp(rowline(0), "RESTARTING..."));
    menu_view_apply_input(0, true);
    ck("restart: a press after that queues nothing more", g_reboots == 1);
    s_cur = 1; menu_view_apply_input(0, true);
    ck("back from RESTART lands on its own row", s_pg == &s_pages[PG_TOP] && s_cur == toprow("RESTART"));
    menu_view_apply_input(0, true);
    ck("re-entered, RESTART is at rest again", s_pg == &s_pages[PG_RESTART] &&
       !strcmp(rowline(0), "RESTART THE ORB"));
    g_reboot_rc = ESP_FAIL; g_reboots = 0;
    menu_view_apply_input(0, true); menu_view_apply_input(0, true);
    ck("restart: a reboot that cannot be armed says so and can be asked again",
       g_reboots == 1 && !strcmp(rowline(0), "COULD NOT RESTART; TRY AGAIN") && s_cfm_arm == -1);
    menu_view_apply_input(0, true);
    ck("restart: and the next press asks afresh", s_cfm_arm == PG_RESTART);
    g_reboot_rc = ESP_OK; dev_disarm();
    s_pg = &s_pages[PG_TOP]; s_cur = toprow("FACTORY RESET"); g_local_resets = 0;
    menu_view_apply_input(0, true);
    ck("the FACTORY RESET row opens its page on the door, the card's words in its hint",
       s_pg == &s_pages[PG_ERASE] && s_cur == 0 && page_rows() == 2 &&
       !strcmp(rowline(0), "ERASE THIS ORB") && !strcmp(page_title(), "FACTORY RESET") &&
       !strcmp(page_hint(), "Erases everything: Wi-Fi, settings, pairings, apps, themes and the card. Push twice to erase."));
    g_phys = false; menu_view_apply_input(0, true); menu_view_apply_input(0, true);
    ck("erase: injected presses neither arm nor erase", s_cfm_arm == -1 && g_local_resets == 0);
    g_phys = true; menu_view_apply_input(0, true);
    ck("erase: the first physical press asks", s_cfm_arm == PG_ERASE && g_local_resets == 0 &&
       !strcmp(rowline(0), "PRESS AGAIN TO ERASE"));
    turn_down(1);
    ck("erase: a turn disarms it without moving the cursor", s_cfm_arm == -1 && s_cur == 0 && g_local_resets == 0);
    menu_view_apply_input(0, true);
    cfm_tick(s_cfm_arm_us + CFM_ARM_US);
    ck("erase: the arm runs out at 5 s", s_cfm_arm == -1 && g_local_resets == 0 && !strcmp(rowline(0), "ERASE THIS ORB"));
    menu_view_apply_input(0, true);
    menu_view_opt_long();
    ck("erase: a hold disarms on its way out", s_cfm_arm == -1 && g_local_resets == 0);
    s_armed = true; s_pg = &s_pages[PG_ERASE]; s_cur = 0; enter_erase();
    menu_view_apply_input(0, true);
    s_cur = 1; menu_view_apply_input(0, true);
    ck("erase: leaving with the ask up disarms it, and back lands on its row",
       s_cfm_arm == -1 && g_local_resets == 0 && s_pg == &s_pages[PG_TOP] &&
       s_cur == toprow("FACTORY RESET"));
    {   /* An arm on RESTART is not an arm on FACTORY RESET: each page asks for itself. */
        s_pg = &s_pages[PG_ERASE]; s_cur = 0; enter_erase(); s_cfm_arm = PG_RESTART;
        menu_view_apply_input(0, true);
        ck("erase: another page's ask does not confirm this one",
           g_local_resets == 0 && s_cfm_arm == PG_ERASE); }
    menu_view_apply_input(0, true);
    ck("erase: two physical presses take the reset card's confirmed path, once",
       g_local_resets == 1 && !strcmp(rowline(0), "ERASING...") &&
       !strcmp(page_hint(), "Erasing. The orb restarts as a new orb in a moment."));
    menu_view_apply_input(0, true); menu_view_apply_input(0, true);
    ck("erase: and nothing after it erases twice", g_local_resets == 1);
    dev_disarm(); s_cfm_done = false;
    g_menu_n = 0;
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false; g_phys = true;

    /* ---- WL LINK TO ACCOUNT: the press, the code, the QR's rest, the leave -----------------
     * docs/specs/wl-wifi-link-firmware.md §1, §5: only a hand starts a link; any press stops
     * one; the code is the title while the QR is up; leaving the page stops it. */
    s_armed = false; s_pg = &s_pages[PG_LANDING]; s_cur = 0; s_busy = false; g_phys = true;
    g_lk_state = ORB_LINK_IDLE; g_lk_starts = g_lk_stops = g_lk_leaves = 0; s_link_qr_until = 0;
    menu_view_open_link();      /* v1.9.16: the carousel's Link card is the page's one door */
    ck("the carousel's Link card opens the page at the link row", s_armed && s_pg == &s_pages[PG_LINK] && s_cur == 0);
    ck("the page is the link, where it goes, the cable claim's words (BF §3), and back",
       page_rows() == 4 && !strcmp(rowline(0), "PRESS FOR A CODE") &&
       !strcmp(rowline(1), "NOT LINKED - LINKS TO THEORB.STUDIO") && !strcmp(rowline(2), "NOT LINKED TO A SITE") &&
       !strcmp(rowline(3), "<- BACK"));
    snprintf(g_usb_said, sizeof g_usb_said, "USB setup: confirm on the card");
    ck("the cable claim's row is the claim module's own words", !strcmp(rowline(2), "USB SETUP: CONFIRM ON THE CARD"));
    s_cur = 2; menu_view_apply_input(0, true);
    ck("a press on the cable claim's row does nothing", s_pg == &s_pages[PG_LINK] && g_lk_state == ORB_LINK_IDLE && g_lk_starts == 0);
    s_cur = 0;
    snprintf(g_usb_said, sizeof g_usb_said, "not linked to a site");
    ck("the page names itself from the words file", !strcmp(title_link(), ORB_LINK_W_PAGE) &&
       !strcmp(page_hint(), ORB_LINK_W_HINT));
    g_phys = false; menu_view_apply_input(0, true);
    ck("an injected press never starts a link", g_lk_state == ORB_LINK_IDLE && g_lk_starts == 0);
    g_phys = true; menu_view_apply_input(0, true);
    ck("a hand starts one", g_lk_state == ORB_LINK_STARTING && g_lk_starts == 1 && !strcmp(rowline(0), "GETTING A CODE..."));
    g_lk_state = ORB_LINK_SHOWING; s_link_qr_until = esp_timer_get_time() + LINK_QR_REST_US;
    ck("with the code up the QR takes the row's place", link_qr_on());
    ck("the code is the title, the hint says where", !strcmp(title_link(), "BCDF-GHJK") && !strcmp(page_hint(), ORB_LINK_W_HINT_CODE));
    s_link_qr_until = esp_timer_get_time() - 1;
    ck("after its two minutes the QR rests and the row names the code",
       !link_qr_on() && !strcmp(rowline(0), "CODE BCDF-GHJK - TURN TO SHOW IT") && !strcmp(title_link(), ORB_LINK_W_PAGE));
    s_link_qr_until = esp_timer_get_time() + LINK_QR_REST_US;
    s_cur = 1;
    ck("off its row the QR is down", !link_qr_on());
    s_cur = 0; g_phys = false; menu_view_apply_input(0, true);
    ck("an injected press stops a running link", g_lk_state == ORB_LINK_IDLE && g_lk_stops == 1);
    g_phys = true; menu_view_apply_input(0, true);
    ck("a hand starts again", g_lk_state == ORB_LINK_STARTING && g_lk_starts == 2);
    menu_view_apply_input(0, true);
    ck("a second press stops it", g_lk_state == ORB_LINK_IDLE && g_lk_stops == 2);
    menu_view_apply_input(0, true);
    s_cur = 3; menu_view_apply_input(0, true);
    ck("back from LINK TO ACCOUNT lands on the top page's first row and stops the link",
       s_pg == &s_pages[PG_TOP] && s_cur == 0 && g_lk_state == ORB_LINK_IDLE && g_lk_leaves >= 1);
    g_lk_state = ORB_LINK_IDLE;
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false; g_phys = true;

    /* ---- SM SITE MOVE: the same page, ordered by the site -----------------------------------
     * docs/specs/sm-site-move-firmware.md §4: the header names the site the orb is moving to,
     * the code and its QR are WL's, and the press still stops what the site started. */
    s_pg = &s_pages[PG_LINK]; s_cur = 0; g_phys = true;
    g_lk_state = ORB_LINK_SHOWING; s_link_qr_until = esp_timer_get_time() + LINK_QR_REST_US;
    move_header_clear(); g_lk_moves = 0; g_lk_stops = 0;   /* the SM block starts its own counters */
    ck("with no move on, the page's header is WL's (the code, while its QR is up)",
       !strcmp(title_link(), "BCDF-GHJK"));
    orb_claim_link_move("https://b.example");
    ck("the order is the claim module's door, not the page's", g_lk_moves == 1);
    ck("a moved link shows the code, its QR, and where it is going",
       link_qr_on() && !strcmp(title_link(), "Moving to b.example") &&
       !strcmp(rowline(0), "BCDF-GHJK - PRESS TO STOP"));
    const int stops_before = g_lk_stops;
    menu_view_apply_input(0, true);
    ck("the page's press stops a moved link as it stops a pressed one",
       g_lk_state == ORB_LINK_IDLE && g_lk_stops == stops_before + 1);
    move_header_clear();
    g_lk_state = ORB_LINK_SHOWING; s_link_qr_until = esp_timer_get_time() + LINK_QR_REST_US;
    ck("when no move runs the header is WL's again", !strcmp(title_link(), "BCDF-GHJK"));
    g_lk_state = ORB_LINK_IDLE;
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false; g_phys = true;

    /* ---- BF37's major row left the top page in v1.9.16 (owner 2026-12-01): the carousel's Link
     * card links an unlinked orb and opens Studio Mode on a linked one. Linked or not, open or
     * not, no top row is that door any more. */
    for (int k = 0; k < 4; k++) {
        g_st_linked = k & 1; g_st_on = (k >> 1) & 1;
        int door = 0;
        s_pg = &s_pages[PG_TOP];
        for (int r = 0; r < page_rows(); r++)
            if (!strcmp(rowline(r), "LINK TO ACCOUNT") || !strcmp(rowline(r), "STUDIO MODE") ||
                !strcmp(rowline(r), "LEAVE STUDIO MODE")) door = r + 1;
        ck(k == 0 ? "BF37: unlinked, no top row is the link's door"
           : k == 1 ? "BF37: linked, no top row is Studio Mode's door"
           : k == 2 ? "BF37: a window on an unlinked orb, no door either"
                    : "BF37: linked with the window open, no Leave Studio Mode row", !door);
    }
    ck("BF37: the carousel's card still says which door it is (menu_view_link_word)",
       (g_st_linked = false, !strcmp(menu_view_link_word(), "Link to account")) &&
       (g_st_linked = true, !strcmp(menu_view_link_word(), "Studio Mode")));
    g_st_on = false; g_st_linked = true; g_menu_exits = 0;
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false; g_phys = true;

    /* ---- an app's own page: its settings, Themes, then its doors (2026-11-07) ----
     * v1.9.16 (owner 2026-12-01): the Permissions sub-menu left the dial for the phone page
     * (POST /api/v1/apps/perms), and with it the refusal marks on APPS and the app's row:
     * nothing on the dial can act on them any more. */
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false;
    g_opt_app_count = 1; g_opt_n = 2; g_scan_n = 0; s_card_n = 0;
    g_th_n = 3; g_th_active = "Scope";
    snprintf(g_opt_label0, sizeof g_opt_label0, "diver");
    snprintf(g_opt_val0, sizeof g_opt_val0, "on the dial");
    g_decl[0] = (1u << CAP_POWER) | (1u << CAP_NET);
    g_decl[1] = 1u << CAP_THEMES;
    g_grnt[0] = g_decl[0]; g_grnt[1] = g_decl[1];
    g_dmask[0] = 1u << CAP_POWER;
    ck("a refusal marks nothing on the dial: the APPS row is its word alone",
       toprow("APPS") >= 0 && !strcmp(rowline(toprow("APPS")), "APPS"));
    s_pg = &s_pages[PG_APPS]; s_cur = 0;
    ck("nor the refused app's row of the list, chrome filtered",
       !strcmp(rowline(0), "CLOCK  INSTALLED") && !strcmp(rowline(1), "HSB  INSTALLED"));
    g_dmask[0] = 0;
    g_arms = 0;
    menu_view_apply_input(0, true);
    ck("an installed app's row opens its one page on the first row, knob armed",
       s_pg == &s_pages[PG_APP] && s_app == FAKE_APP && s_cur == 0 && g_arms == 1);
    ck("the page is its settings, a Themes row, its doors, then back: no Permissions row",
       page_rows() == 6 && !strcmp(rowline(0), "DIVER  (on the dial)") &&
       !strcmp(rowline(2), "THEMES  (Scope)") &&
       !strcmp(rowline(3), "UNINSTALL") && !strcmp(rowline(4), "REMOVE FROM CARD") &&
       !strcmp(rowline(5), "<- BACK"));
    {   int perm = 0;
        for (int r = 0; r < page_rows(); r++) if (strstr(rowline(r), "PERMISSIONS")) perm = r + 1;
        ck("no row of an app's page names its permissions, declared or refused",
           (g_dmask[0] = 1u << CAP_THEMES, !perm && page_rows() == 6)); }
    g_dmask[0] = 0;
    g_th_active = NULL;
    ck("with none of its themes on the dial, the Themes row says how many",
       !strcmp(rowline(2), "THEMES  (3)"));
    g_th_n = 0;
    ck("an app with no theme on the card has no Themes row",
       page_rows() == 5 && !strcmp(rowline(2), "UNINSTALL"));
    g_th_n = 3; g_th_active = "Scope";
    /* §61: the Themes row opens the carousel when it can, and the page stays under it. */
    s_cur = 2; g_ts_ok = true; g_ts_opens = 0;
    menu_view_apply_input(0, true);
    ck("the Themes row opens the theme carousel on this app, the page left as it was",
       g_ts_opens == 1 && g_ts_app == FAKE_APP &&
       s_pg == &s_pages[PG_APP] && s_app == FAKE_APP && s_cur == 2);
    g_ts_ok = false;
    /* The Themes sub-menu: the provider row's page, aimed at this app. */
    s_cur = 2; g_th_for[0] = '\0';
    menu_view_apply_input(0, true);
    ck("the Themes row opens the provider's page aimed at this app, headed by its name",
       s_pg == &s_pages[PG_APP] && s_app == &orb_app_themes_row &&
       s_theme_of == FAKE_APP && !strcmp(g_th_for, "clock") &&
       !strcmp(page_title(), "Clock THEMES") && own_rows() == 0);
    s_cur = page_rows() - 1;
    menu_view_apply_input(0, true);
    ck("back from Themes lands on the app's page at its Themes row",
       s_pg == &s_pages[PG_APP] && s_app == FAKE_APP && s_cur == 2 && s_theme_of == NULL);
    /* §59: while the rotation is on, the page carries an In rotation row after
     * Themes; a press posts the membership flip. */
    orb_rotation_set(true, 60, "");
    ck("with the rotation on, the page grows an In rotation row after Themes",
       page_rows() == 7 && !strcmp(rowline(3), "IN ROTATION  (no)") && !strcmp(rowline(4), "UNINSTALL"));
    s_cur = 3; g_posts = 0;
    menu_view_apply_input(0, true);
    ck("its press posts the flip into the rotation for this app",
       g_posts == 1 && g_posted_fn == job_rot_member && g_posted_pack == ((0 << 1) | 1));
    orb_rotation_set(false, 60, "");
    ck("off, the row goes", page_rows() == 6 && !strcmp(rowline(3), "UNINSTALL"));
    s_cur = page_rows() - 1;
    menu_view_apply_input(0, true);
    ck("back from an app's page lands on its own row in APPS and disarms it",
       s_pg == &s_pages[PG_APPS] && s_cur == 0 && g_arms == 0);
    s_cur = 1;
    menu_view_apply_input(0, true);
    ck("a second app's page is its own",
       s_app == FAKE_APP2 && page_rows() == 2 + 1 + 2 + 1 &&
       !strcmp(rowline(2), "THEMES  (Scope)") && !strcmp(rowline(3), "UNINSTALL"));
    s_cur = page_rows() - 1;
    menu_view_apply_input(0, true);
    ck("and its back lands on its own row",
       s_pg == &s_pages[PG_APPS] && s_cur == 1);
    ck("back from the list lands on the APPS row, wherever it sits",
       (go_back(), s_pg == &s_pages[PG_TOP] && s_cur == toprow("APPS") && s_cur >= 0));
    g_th_n = 0; g_th_active = NULL;
    ck("entering APPS walks the themes beside the apps, so a page has its row at once",
       (g_th_walks = 0, job_scan(&(int){0}), g_th_walks == 1));
    {   /* The busy rule the whole menu shares: no press acts while the worker
         * is down, so a double-tap cannot queue two writes. DISPLAY's dim row
         * would post its job, so the post count is what a leak would move. */
        s_pg = &s_pages[PG_DISPLAY]; s_cur = 1;
        s_busy = true; g_posts = 0;
        menu_view_apply_input(1, false);
        menu_view_apply_input(0, true);
        ck("a press while the worker is busy moves nothing and posts nothing",
           g_posts == 0 && s_cur == 1);
        s_busy = false;
        s_pg = &s_pages[PG_TOP]; s_cur = 0;
    }
    g_grnt[0] = 0; g_grnt[1] = 0;


    /* ---- the app options page, rendered from the registry ---- *
     * The theme rows themselves are answered by the clock app (B2), so what is
     * checked here is the SHELL's half: that it renders an app's label and value
     * through one line, clamps on its own cursor, and puts "<- back" after the
     * app's rows whatever the app says. The answers are pinned against the
     * shipped clock_themes.c in tools/host_clock_opts_test.py. */
    /* The shell renders an app's rows without knowing what they mean (B1/B2).
     * g_opt_n/g_opt_v are the fake app's answers; the clock's real ones are
     * pinned against the shipped clock_themes.c in host_clock_opts_test.py. */
    /* Run on the service page (2026-11-07): it is PG_APP like any app, but an
     * installed app's page also carries its caps and doors (checked in the D19
     * block above), and these checks are about the option rows alone. The fake
     * hooks answer the same for every entry. */
    g_menu_n = 2;
    s_pg = &s_pages[PG_APP]; s_app = FAKE_SERVICE; s_cur = 0; g_opt_n = 2;
    snprintf(g_opt_label0, sizeof g_opt_label0, "diver"); snprintf(g_opt_val0, sizeof g_opt_val0, "on the dial");
    snprintf(g_opt_label1, sizeof g_opt_label1, "neon");   g_opt_val1[0] = '\0';
    ck("an app row reads the app's label and value",
       !strcmp(rowline(0), "DIVER  (on the dial)"));
    ck("a row with no value reads the label alone", !strcmp(rowline(1), "NEON"));
    /* §58: a note row opens the message box instead of pressing, the box holds the
     * knob, and press, turn and hold each close it without touching the page. */
    g_note_row = 1; s_cur = 1; g_activations = 0; s_armed = true; g_menu_exits = 0;
    menu_view_apply_input(0, true);
    ck("a note row opens the box instead of reaching the app",
       g_activations == 0 && !strcmp(s_note, "Place 1 is set in Orb Manager.") &&
       !strcmp(page_hint(), "push: OK"));
    turn_down(1);
    ck("a turn with the box up closes it and does not move the cursor",
       s_note[0] == '\0' && s_cur == 1);
    menu_view_apply_input(0, true);           /* opens it again */
    menu_view_apply_input(0, true);           /* closes it */
    ck("a press closes it too, and never reaches the app",
       s_note[0] == '\0' && g_activations == 0);
    menu_view_apply_input(0, true);           /* open, for the hold */
    ck("a hold closes it and stays in the menu",
       menu_view_opt_long() && s_note[0] == '\0' && s_armed && g_menu_exits == 0);
    g_note_row = -1; s_cur = 0;
    ck("the app page ends with the shell's back row", !strcmp(rowline(2), "<- BACK"));
    ck("the shell counts the app's rows plus its own back row", page_rows() == 3);
    ck("the header is the page's own title",
       (s_app->title && !strcmp(page_title(), s_app->title)));
    ck("back from an app page returns to that app's row",
       (s_pg = &s_pages[PG_APP], go_back(), s_pg == &s_pages[PG_TOP] && s_cur == toprow("USB DRIVE")));

    /* ---- D12: one level of app-owned nesting, validated by the shell ----
     * The page is the clock's shape: a plain Factory default row, one GROUP
     * header, and the card's themes as its ITEMs. What is checked is the shell's
     * half — what gets drawn, where the cursor may go, and what the two
     * malformed shapes become — because the app that owns the answer must never
     * also own the owner's ability to reach a row. */
    s_armed = true; s_pg = &s_pages[PG_APP]; s_app = FAKE_SERVICE; s_cur = 0;
    g_opt_n = 5; g_nkind = 5; g_kind_hook = true;
    g_kind[0] = OPT_ROW; g_kind[1] = OPT_GROUP;
    g_kind[2] = g_kind[3] = g_kind[4] = OPT_ITEM;
    snprintf(g_opt_label1, sizeof g_opt_label1, "meadow");
    snprintf(g_opt_val1, sizeof g_opt_val1, "1 of 3: meadow");
    s_group_open = -1;
    ck("a shut group hides its items and leaves the plain row, header and back",
       page_rows() == 3 && vis_to_row(5, 2) == -1 && row_hidden(5, 2)
       && row_hidden(5, 4) && !row_hidden(5, 1));
    ck("a shut header answers with the app's own summary",
       !strcmp(rowline(1), "MEADOW  (1 of 3: meadow)"));
    /* Entering the app through the real door opens its one group with the page
     * (owner, 2026-10-26): the list is on the glass at once, the cursor rests
     * on the header, and nothing about the shape was reached by hand. */
    s_pg = &s_pages[PG_TOP]; s_cur = toprow("USB DRIVE"); g_arms = 0;
    menu_view_apply_input(0, true);
    ck("entering the app opens its group, cursor on the header, knob armed",
       s_pg == &s_pages[PG_APP] && s_cur == 0 && s_group_open == 1 && g_arms == 1);
    ck("open, the page counts every row and the back",
       page_rows() == 6 && vis_to_row(5, 4) == 4 && !row_hidden(5, 4));
    ck("the open header still answers with the app's own summary, not the shell's state",
       !strcmp(rowline(1), "MEADOW  (1 of 3: meadow)"));
    /* The inert header: the press reaches the app at the header's own number —
     * vis_to_row(5,1)==1 — and the shell owns no answer that hides the list
     * behind a row that cannot bring it back. */
    s_cur = 1; g_activations = 0;
    menu_view_apply_input(0, true);
    ck("a press on the header reaches the app and toggles nothing",
       g_activations == 1 && g_last_opt_sel == 1
       && s_group_open == 1 && s_pg == &s_pages[PG_APP]);
    ck("an item is indented, so nesting is on the glass and not only in the ABI",
       !strncmp(rowline(2), "  ", 2));
    g_opt_val1[0] = '\0';                     /* an item with no value: the other branch */
    ck("a valueless item is indented too", !strncmp(rowline(2), "  ", 2));
    snprintf(g_opt_val1, sizeof g_opt_val1, "1 of 3: meadow");
    ck("the hint names the plain gestures and no escape hatch",
       (s_pg = &s_pages[PG_APP], !strcmp(page_hint(), "rotate: choose   push: change")));
    s_cur = 2;
    for (int t = 0; t < 6; t++) turn_down(1);      /* one row per event, by design */
    ck("inside an open group the walk steps down onto the page's back row",
       s_cur == 5);
    for (int t = 0; t < 6; t++) turn_up(1);
    ck("and up it clamps at the group's header, then walks free above it",
       s_cur == 0);
    ck("the group's own position maps back to the app's row number",
       row_to_vis(5, 2) == 2 && row_to_vis(5, 4) == 4 && row_to_vis(5, 1) == 1);
    /* The back row answers one level up, no intermediate: activate() routes the
     * last row to go_back(), and PG_APP's ordinal is the app's own top-page row. */
    s_cur = 5;
    menu_view_apply_input(0, true);
    ck("the back row leaves the app for its own top-page row",
       s_pg == &s_pages[PG_TOP] && s_cur == toprow("USB DRIVE"));
    s_pg = &s_pages[PG_APP]; s_app = FAKE_SERVICE; s_cur = 3; s_armed = true; g_menu_exits = 0;
    /* Owner ruling, 2026-10-26: with the header inert, the hold on the app's
     * page exits the menu — collapsing a list under a row that cannot reopen
     * it would be a trap. The app's own long hook still takes it first. The
     * list rides out whole: the next open_app() raises it from the shape. */
    ck("the hold on the open group's page exits the menu, list and all",
       menu_view_opt_long() && g_menu_exits == 1 && !s_armed);
    s_armed = true; s_pg = &s_pages[PG_APP]; s_app = FAKE_SERVICE; s_cur = 0;
    ck("a shut group gives the page its three rows back",
       (s_group_open = -1, page_rows() == 3));
    /* The two malformed shapes, and the one answer that keeps them reachable. */
    g_kind[0] = OPT_ITEM;                       /* a leading ITEM, with nothing above it */
    s_group_open = -1;
    ck("a leading item with no header is drawn as a row, not swallowed",
       !row_hidden(5, 0) && vis_to_row(5, 0) == 0 && page_rows() == 3);
    /* The same row, judged while a group IS open: an orphan item and a hidden item
     * are only distinguishable here, because hidden means "owner's group is shut"
     * and an orphan has no owner to shut. Mutating drawn_kind's orphan branch to
     * OPT_ITEM hides the row in this state and nowhere else. */
    s_group_open = 1;
    ck("an orphan item stays drawn while another group is open",
       !row_hidden(5, 0) && visible_rows(5) == 5);
    s_group_open = -1;
    g_kind[0] = OPT_ROW; g_kind[2] = OPT_ROW; g_kind[3] = OPT_ROW;
    ck("an item with no group above it is a row too",
       !row_hidden(5, 2) && !row_hidden(5, 3));
    g_kind[2] = g_kind[3] = g_kind[4] = OPT_ITEM;
    /* The NULL hook is the whole pre-D12 ABI: color_picker declares no options and
     * every app written before nesting answered nothing. Nothing may disappear and
     * nothing may indent when there are no groups to ask about. */
    g_kind_hook = false; g_opt_n = 4; g_nkind = 4;
    s_group_open = -1; s_cur = 0;
    ck("a NULL-hook page is flat: every row counted, none hidden",
       page_rows() == 5 && !row_hidden(4, 0) && !row_hidden(4, 3));
    for (int t = 0; t < 3; t++) turn_down(1);
    ck("and its cursor reaches the last row and the back row", s_cur == 3);
    g_kind_hook = true; g_nkind = 0; g_opt_n = 2; g_opt_app_count = 1;
    s_group_open = -1; s_cur = 0;

    /* ---- the app's own scan landing must repaint the shell (B2 reachability) --
     * Entering the theme page posts the clock's card walk; that walk reaps in
     * orb_app_service_all() before menu_service runs, so the app already has its
     * rows and the menu's OWN s_dirty is still false. If menu_view_service()
     * repainted only on s_dirty, the page would open empty and only fill once
     * the owner turned the knob. g_repaints is the witness: the count going up
     * with s_dirty clear is exactly the fixed behaviour, and deleting the
     * app_grew re-check from the shipped file drops it back to no repaint. */
    g_opt_n = 0; s_pg = &s_pages[PG_APP]; s_app = FAKE_SERVICE; s_cur = 0; s_armed = true;
    s_dirty = false;
    repaint();                                 /* stamp the settled baseline */
    const int base_paints = g_repaints;
    g_opt_n = 4;                               /* the walk landed: rows appeared */
    s_dirty = false;                           /* ... and the menu's worker is idle */
    menu_view_service();
    ck("the app's scan landing repaints with the menu's own flag clear",
       g_repaints > base_paints && page_rows() == 5);
    menu_view_service();
    ck("and settles once it has caught up", g_repaints == base_paints + 1);
    /* §58: a Themes group that lands with the walk opens as entry would have. */
    g_opt_n = 1; g_kind_hook = true; g_nkind = 0; s_group_open = -1; s_dirty = false;
    repaint();
    g_opt_n = 4; g_nkind = 4;
    g_kind[0] = OPT_ROW; g_kind[1] = OPT_GROUP; g_kind[2] = g_kind[3] = OPT_ITEM;
    menu_view_service();
    ck("a group that lands after entry opens with its items on the glass",
       s_group_open == 1 && page_rows() == 5);
    g_kind_hook = false; g_nkind = 0; s_group_open = -1;
    g_opt_n = 2;

    /* ---- the preview plane landing repaints the shell (step 4) -------------
     * The plane arrives on the app's own worker, and it changes no row count:
     * a menu_view_service() that repainted only on s_dirty and app_grew would
     * sit showing text under a plane the app already has — the report "I still
     * don't see any previews". The fake answers with one plane after the
     * settle, and g_repaints is the witness again; the mutation list pins that
     * dropping the pv_landed re-check reddens this check. */
    g_opt_n = 3; g_kind_hook = true; g_nkind = 3;
    g_kind[0] = OPT_GROUP; g_kind[1] = OPT_ITEM; g_kind[2] = OPT_ITEM;
    g_pv_px = NULL;
    s_pg = &s_pages[PG_APP]; s_app = FAKE_SERVICE; s_cur = 0; s_armed = true;
    s_group_open = 0; s_cur = 1;                    /* cursor on an item row  */
    s_dirty = false;
    repaint();                                      /* settled: no plane yet  */
    const int pv_base = g_repaints;
    s_dirty = false;
    menu_view_service();
    ck("no plane, no repaint", g_repaints == pv_base && s_pv_stamp == 0);
    pv_set(g_fake_plane, 232, 232, 7);               /* the read landed        */
    s_dirty = false;
    menu_view_service();
    ck("the plane landing repaints with every menu flag clear",
       g_repaints > pv_base && s_pv_stamp == 7);
    menu_view_service();
    ck("and settles once it has caught up, plane stamped",
       g_repaints == pv_base + 1);
    pv_set(g_fake_plane, 232, 232, 9);               /* a re-read, new answer  */
    s_dirty = false;
    menu_view_service();
    ck("a stamp change repaints even on the same buffer", g_repaints > pv_base + 1);
    pv_set(NULL, 0, 0, 0);                           /* the plane withdrawn    */
    s_dirty = false;
    const int off_paints = g_repaints;
    menu_view_service();
    ck("a plane taken back repaints the list back",
       g_repaints > off_paints && s_pv_stamp == 0);
    g_kind_hook = false; g_opt_n = 2; g_app_rows_n = 3;
    s_group_open = -1; s_cur = 0;
    /* Entered properly: the go_back() above left PG_TOP with s_app cleared, and
     * an app page that was never entered proves nothing about leaving one. */
    g_opt_n = 0; s_pg = &s_pages[PG_APP]; s_app = FAKE_SERVICE; s_cur = 0;
    ck("an app page whose app answers nothing still lets you out", page_rows() == 1);
    ck("that one row is the back row", !strcmp(rowline(0), "<- BACK"));
    g_opt_n = 2;
    g_menu_n = 0; s_app = NULL;

    /* ---- a running job freezes the list ---- */
    /* page_rows() ignores s_busy, so apply_input's own guard is the only thing
     * holding the cursor here — the only place it can be seen. (The zone list,
     * the timeout presets, then the caps page carried this check until each
     * left the dial.) */
    s_pg = &s_pages[PG_UNITS]; s_cur = 0; s_busy = true;
    turn_down(1);
    ck("cursor frozen on a list while a job runs", s_cur == 0);
    g_posts = 0;
    menu_view_apply_input(0, true);
    ck("press frozen too", g_posts == 0);
    s_busy = false;
    turn_down(1);
    ck("the cursor moves again once the job lands", s_cur == 1);

    /* ---- the DISPLAY submenu: the phone page's display set (v1.9.16) ----
     * Brightness, dim when idle, dimmed to, the timeout and rotate apps every, in the phone
     * page's order, each read from the setting in force and written through the setters
     * POST /api/v1/display and /api/v1/carousel call, so the two surfaces never disagree. The
     * failure modes are invisible on a bench: a row that marks the wrong value tells the owner
     * a 10 minute timer is in force while the panel actually dims after 45 seconds. */
    s_pg = &s_pages[PG_DISPLAY]; s_cur = 0; g_dim_on = true; g_dim_to = 600;
    g_lit = 80; g_dimlvl = 20;
    ck("display page is brightness, dim, dimmed to, timeout, rotate apps and back",
       page_rows() == 6 && !strcmp(rowline(0), "BRIGHTNESS:  80 %") &&
       !strcmp(rowline(1), "DIM WHEN IDLE:  ON") && !strcmp(rowline(2), "DIMMED TO:  20 %") &&
       !strcmp(rowline(3), "TIMEOUT:  10 MIN") && !strcmp(rowline(4), "ROTATE APPS:  OFF") &&
       !strcmp(rowline(5), "<- BACK"));
    ck("the dim row follows the switch off",
       (g_dim_on = false, !strcmp(rowline(1), "DIM WHEN IDLE:  OFF")));
    g_dim_on = true;
    ck("a timeout no preset covers reads the truth, not the nearest preset",
       (g_dim_to = 45, !strcmp(rowline(3), "TIMEOUT:  45 S")));
    g_dim_to = 600;
    {   menu_edit_t e; memset(&e, 0, sizeof e);
        char t[48];
        ck("brightness edits from the lit floor to 100, on the level in force",
           edit_display(0, &e) && e.r.min == 5 && e.r.max == 100 && !e.r.wrap && e.v == 80);
        e.fmt(0, 55, t, sizeof t);
        ck("and reads the level being set", !strcmp(t, "brightness:  55 %"));
        g_posts = 0; e.commit(0, 55);
        ck("and saves through the lit-level job", g_posts == 1 && g_posted_fn == job_dim_lit && g_posted_pack == 55);
        ck("dimmed to edits 0 to 100 (0: the glass goes dark), on the level in force",
           edit_display(2, &e) && e.r.min == 0 && e.r.max == 100 && e.v == 20);
        g_posts = 0; e.commit(2, 0);
        ck("and saves through the dim-level job", g_posts == 1 && g_posted_fn == job_dim_lvl && g_posted_pack == 0);
        ck("rotate apps edits through the rotation's choices, off first",
           edit_display(4, &e) && e.r.min == 0 && e.r.max == ROT_N - 1 && e.v == 0 && !e.r.wrap);
        e.fmt(4, 3, t, sizeof t);
        ck("each choice reads as the interval", !strcmp(t, "rotate apps:  every 1 min"));
        g_posts = 0; e.commit(4, 3);
        ck("and saves through the rotation's job", g_posts == 1 && g_posted_fn == job_rot_every && g_posted_pack == 3);
        ck("the dim switch and back are no edit", !edit_display(1, &e) && !edit_display(5, &e));
        g_posts = 0; }
    ck("the display page offers push, not just rotate",
       (s_pg = &s_pages[PG_DISPLAY], !strcmp(page_hint(), "rotate: choose   push: change")));
    ck("back from display returns to the DISPLAY row",
       (s_pg = &s_pages[PG_DISPLAY], go_back(), s_pg == &s_pages[PG_TOP] && s_cur == toprow("DISPLAY")));
    {   /* The rotation's job writes what the owner chose, through the shipped orb_rotation.c. */
        int c = 2; g_publish_calls = 0;
        job_rot_every(&c);
        orb_rotation_t rr; orb_rotation_get(&rr);
        s_pg = &s_pages[PG_DISPLAY];
        ck("saving a choice turns the rotation on at that interval and says so",
           rr.on && rr.every_s == 30 && g_publish_calls == 1 && !strcmp(g_pub_line, "rotate apps: every 30 s") &&
           !strcmp(rowline(4), "ROTATE APPS:  EVERY 30 S"));
        int pk = (0 << 1) | 1;
        job_rot_member(&pk);
        ck("an app's In rotation press puts it in, by its own slug",
           orb_rotation_takes_part("clock") && strstr(g_pub_line, "in the rotation"));
        pk = 0 << 1;
        job_rot_member(&pk);
        ck("and the next takes it out again", !orb_rotation_takes_part("clock") && strstr(g_pub_line, "out of"));
        c = 0;
        job_rot_every(&c);
        orb_rotation_get(&rr);
        ck("choosing off turns it off and keeps the interval", !rr.on && rr.every_s == 30);
        s_pg = &s_pages[PG_TOP]; }

    /* ---- v1.9.16 bench (25): brightness and "dimmed to" act on the glass while turned ----
     * Entering the edit shows the level, each turn shows the new one, a hold (or leaving the
     * page) puts the level in force back, and a save leaves the preview to its job (which ends
     * it after the write, so the glass never flicks back between the press and the save). */
    {
        const int32_t up = knob_col_step(1) == 1 ? 1 : -1;
        s_pg = &s_pages[PG_DISPLAY]; s_cur = 2; g_lit = 80; g_dimlvl = 20; g_posts = 0; s_busy = false;
        g_tick_us = 500000; g_prev_calls = 0; g_prev_last = -2;
        menu_view_apply_input(0, true);
        ck("entering \"dimmed to\" shows the dim level on the glass at once",
           s_edit.on && g_prev_calls == 1 && g_prev_last == 20);
        menu_view_apply_input(up, false);
        ck("a turn shows the new level live", g_prev_calls == 2 && g_prev_last == 21 && g_posts == 0);
        menu_view_opt_long();
        ck("a hold cancels: nothing saved and the level in force comes back",
           !s_edit.on && g_posts == 0 && g_prev_last == -1);
        s_cur = 0; g_prev_calls = 0;
        menu_view_apply_input(0, true);
        menu_view_apply_input(-up, false);
        ck("brightness previews too", g_prev_calls == 2 && g_prev_last == 79);
        menu_view_apply_input(0, true);
        ck("a save posts the lit-level job and leaves the preview for it to end",
           !s_edit.on && g_posts == 1 && g_posted_fn == job_dim_lit && g_posted_pack == 79 && g_prev_last == 79);
        s_cur = 3; g_prev_calls = 0; g_posts = 0;
        menu_view_apply_input(0, true);
        menu_view_apply_input(up, false);
        menu_view_opt_long();
        ck("the timeout row previews nothing (it has no level)", g_prev_calls == 0);
        s_cur = 2; g_prev_calls = 0;
        menu_view_apply_input(0, true);
        s_pg = &s_pages[PG_TOP]; edit_end();
        ck("leaving the page mid-edit puts the level back", g_prev_last == -1);
        s_pg = &s_pages[PG_TOP]; s_cur = 0; g_posts = 0;
    }
    /* ---- docs/knob-edit-plan.md: the knob edit mode ----
     * The value's sense is the knob layer's: "more" is the column step's +1, the
     * same physical turn as "up" (knob.h), derived here and never assumed. The
     * clock advances 500 ms a call unless a check makes the turns fast. */
    const int32_t vup = knob_col_step(1) == 1 ? 1 : -1;
    s_pg = &s_pages[PG_DISPLAY]; s_cur = 3; g_dim_to = 600; g_posts = 0; s_busy = false;
    g_tick_us = 500000;
    menu_view_apply_input(0, true);
    ck("a press on the timeout enters the edit at its minutes", s_edit.on && s_edit.e.v == 10);
    ck("the edit's hint says how to save and how to leave",
       !strcmp(page_hint(), "rotate: adjust   push: save   hold: cancel"));
    menu_view_apply_input(vup, false);
    ck("a slow turn up moves the value by one, and the row reads it",
       s_edit.e.v == 11 && !strcmp(rowline(3), "TIMEOUT:  11 MIN"));
    ck("a turn in the edit leaves the cursor where it is", s_cur == 3);
    menu_view_apply_input(-vup, false);
    menu_view_apply_input(-vup, false);
    ck("a slow turn down moves it by one each", s_edit.e.v == 9);
    g_tick_us = 10000;                       /* a hundred detents a second */
    for (int k = 0; k < 12; k++) menu_view_apply_input(vup, false);
    ck("a fast run takes the large step and rests on its multiples",
       s_edit.e.v > 30 && s_edit.e.v % 5 == 0);
    g_tick_us = 500000;
    ck("a hold cancels the edit, and nothing is saved",
       menu_view_opt_long() && !s_edit.on && g_posts == 0);
    ck("after a cancel the row reads the value in force", !strcmp(rowline(3), "TIMEOUT:  10 MIN"));
    g_dim_to = 120;
    menu_view_apply_input(0, true);
    for (int k = 0; k < 4; k++) menu_view_apply_input(-vup, false);
    ck("the edit clamps at its floor of one minute", s_edit.e.v == 1);
    menu_view_apply_input(0, true);
    ck("and saves it", g_posts == 1 && g_posted_pack == 1);
    g_posts = 0; g_dim_to = 600;
    s_cur = 1;
    menu_view_apply_input(0, true);
    ck("the dim switch is still a press, never an edit",
       !s_edit.on && g_posts == 1 && g_posted_fn == job_dim_en);
    g_posts = 0; s_cur = 3;
    menu_view_apply_input(0, true);
    go_back();
    ck("leaving the page ends the edit", !s_edit.on);
    s_pg = &s_pages[PG_DISPLAY]; s_cur = 3;
    menu_view_apply_input(0, true);
    menu_view_set_armed(false);
    ck("disarming ends the edit", !s_edit.on);
    s_armed = true;
    /* An app's row: the app says whether the knob edits it. */
    s_pg = &s_pages[PG_APP]; s_app = FAKE_APP; g_opt_n = 2; g_kind_hook = false;
    g_opt_editable = true; g_activations = 0; g_opt_set_v = -999; s_cur = 0;
    snprintf(g_opt_label0, sizeof g_opt_label0, "Level");
    menu_view_apply_input(0, true);
    ck("an app row the app edits enters the edit at its value", s_edit.on && s_edit.e.v == 40);
    menu_view_apply_input(vup, false);
    ck("the app row reads the value being set", !strcmp(rowline(0), "LEVEL  (41)"));
    menu_view_apply_input(0, true);
    ck("the press saves through opt_set, never opt_sel",
       !s_edit.on && g_opt_set_i == 0 && g_opt_set_v == 41 && g_activations == 0);
    s_cur = 1;
    menu_view_apply_input(0, true);
    ck("an app row the app does not edit is still its press", !s_edit.on && g_activations == 1);
    g_opt_editable = false;
    s_cur = 0;
    menu_view_apply_input(0, true);
    ck("an app that edits nothing keeps every row a press", !s_edit.on && g_activations == 2);
    s_app = NULL;

    /* ---- a worker result landing while disarmed must NOT paint a list ---- */
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0;
    memset(&s_shared, 0, sizeof s_shared);
    snprintf(s_shared.status, sizeof s_shared.status, "zone set: Europe/Budapest");
    s_dirty = true;
    s_armed = false;                       /* the user rotated away mid-job */
    menu_view_service();
    ck("a landing never becomes a list because a result landed", page_rows() == 0);
    ck("the landing keeps its title", s_pg == &s_pages[PG_TOP]);


    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0;
    memset(&s_shared, 0, sizeof s_shared);
    snprintf(s_shared.status, sizeof s_shared.status, "zone set: Europe/Budapest");
    s_dirty = true;
    menu_view_service();
    /* Armed, the same result must NOT move the page: menu_view_service() used to
     * jump to the theme confirm screen whenever a stage landed, which yanked a
     * page out from under an owner who had already scrolled elsewhere. Whether a
     * staged theme deserves a question is the clock's decision now; the shell's
     * job is to repaint and stay put. */
    ck("armed, a landing result does not change the page", s_pg == &s_pages[PG_TOP]);
    ck("armed, the result line is taken from the worker",
       !strcmp(s_ui.status, "zone set: Europe/Budapest"));

    /* ---- P5.3: APPS, its doors, and ABOUT ---------------------------------
     * The catalog is the registry's installed tier and nothing else: chrome
     * stays out, a faulted app stays IN with its reason (§43.3: no other state).
     * The two doors are the shipped orb_app_clear_faults()/orb_app_uninstall(), so
     * what is checked here is which press posts which pack and what the line
     * says when the door refuses — not the flash write behind it. */
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = toprow("APPS"); s_busy = false;
    g_posts = 0; g_act_calls = 0; g_en_calls = 0; g_un_calls = 0;
    g_fake_app.failed = false; g_fake_app.active = false;
    g_fake_app2.failed = false; g_fake_app2.active = false;
    g_current = NULL; g_fault_why = "";
    menu_view_apply_input(0, true);
    ck("the APPS row opens the catalog on its first app",
       s_pg == &s_pages[PG_APPS] && s_cur == 0);
    ck("the catalog is every installed app, then back: no slot count, no rotation row (v1.9.16)",
       page_rows() == 3 && !strcmp(rowline(0), "CLOCK  INSTALLED") &&
       !strcmp(rowline(1), "HSB  INSTALLED") &&
       !strcmp(rowline(2), "<- BACK"));
    ck("an installed app reads installed — there is no off (§43.3)",
       strstr(rowline(0), "OFF") == NULL && strstr(rowline(0), "ENABLED") == NULL);
    ck("chrome keeps out of the catalog", strstr(rowline(0), "MENU") == NULL &&
       strstr(rowline(1), "MENU") == NULL);
    g_current = FAKE_APP2;
    ck("the entry the glass is showing says so",
       !strcmp(rowline(1), "HSB  ON THE DIAL"));
    g_current = NULL;
    g_fake_app.failed = true; g_fault_why = "two faults in a row";
    ck("a failed app shows its reason rather than a bare switch",
       !strcmp(rowline(0), "CLOCK  FAILED: TWO FAULTS IN A ROW"));
    g_fake_app.failed = false; g_fault_why = "";
    g_app_rows_n = 0;
    ck("no installed app is a back row, not an empty page",
       page_rows() == 1 && !strcmp(rowline(0), "<- BACK"));
    g_app_rows_n = 3;
    s_cur = page_rows() - 1; menu_view_apply_input(0, true);
    ck("the catalog's back row lands on its own top row",
       s_pg == &s_pages[PG_TOP] && s_cur == toprow("APPS"));

    /* the doors — D38: show, uninstall, remove from card. No enable switch and
     * no off state (§43.3): a faulted app's first row is retry, and the press
     * posts C2's fault clear. They close the app's own page (2026-11-07); with
     * no settings and no caps declared they are its first rows, which keeps
     * every index below what it was when they had a page of their own. */
    g_opt_n = 0; g_decl[0] = g_decl[1] = 0; g_dmask[0] = g_dmask[1] = 0;
    s_pg = &s_pages[PG_APPS]; s_cur = 0; s_door_slot = -1; s_uninst_arm = -1;
    s_doormode = 0; s_card_sub = -1; s_cardrm_arm = -1;
    menu_view_apply_input(0, true);
    ck("an app row opens that app's own page, whose doors are its last rows",
       s_pg == &s_pages[PG_APP] && s_app == FAKE_APP && s_cur == 0 && s_door_slot == 0);
    ck("the page carries the app's name, not the shell's",
       !strcmp(page_title(), "Clock"));
    /* "show on the dial" is gone (owner, 2026-11-07): the app list and the carousel
     * open apps, and the door swapped the glass behind the router's back. */
    ck("a running app's doors are the two removals and back, nothing that opens it",
       page_rows() == 3 && !strcmp(rowline(0), "UNINSTALL") &&
       !strcmp(rowline(1), "REMOVE FROM CARD") && !strcmp(rowline(2), "<- BACK"));
    ck("the app page's hint stays the one-line plain answer, clear of its last row",
       !strcmp(page_hint(), "rotate: choose   push: change"));
    g_act_calls = 0; s_cur = 0;
    for (int r = 0; r < page_rows(); r++) { char b[64]; bool h; row_text(r, b, sizeof b, &h);
        if (strstr(b, "dial")) g_act_calls++; }
    ck("no row of the page offers to put the app on the dial", g_act_calls == 0);

    /* §43.3: a faulted app leads with retry; the press is C2's fault clear. */
    g_fake_app.failed = true;
    ck("the faulted app's doors lead with retry, not a switch",
       !strcmp(rowline(0), "RETRY") && !strcmp(rowline(1), "UNINSTALL") &&
       strstr(rowline(0), "SWITCH") == NULL && strstr(rowline(1), "SWITCH") == NULL);
    g_posts = 0; s_cur = 0; menu_view_apply_input(0, true);
    ck("the retry press posts the fault clear with the slot",
       g_posts == 1 && g_posted_fn == job_clear && g_posted_pack == ((0 << 2) | 1));
    ck("the pack is still the slot-high, one-bit-low contract",
       door_pack(FAKE_APP, 1) == ((0 << 2) | 1) &&
       door_pack(FAKE_APP2, 0) == ((1 << 2) | 0));
    g_en_rc = 0; g_publish_calls = 0; g_posted_fn(&g_posted_pack);
    ck("the retry answer names the app and clears that app's faults",
       g_publish_calls == 1 && !strcmp(g_pub_line, "\"Clock\": fault cleared - it runs after the reboot") &&
       g_en_calls == 1 && g_en_slot == 0);
    g_en_rc = ESP_ERR_INVALID_STATE_; g_en_why = "a card job is running";
    g_posts = 0; g_publish_calls = 0; s_cur = 0; menu_view_apply_input(0, true);
    g_posted_fn(&g_posted_pack);
    ck("a refused retry prints the door's sentence, not the menu's",
       g_publish_calls == 1 && !strcmp(g_pub_line, "\"Clock\": a card job is running"));
    g_en_rc = 0; g_en_why = "";

    /* the two-press uninstall (row 1 of the off app's doors), and the
     * detent that cancels it — arm, prompt, cancel, and the worker's
     * refusal that must survive a cancel (bench, orb-B 2026-10-24). */
    g_posts = 0; s_cur = 1; menu_view_apply_input(0, true);
    ck("the first uninstall press arms and posts nothing",
       g_posts == 0 && s_uninst_arm == 0 &&
       strstr(s_ui.status, "press uninstall again") != NULL);
    ck("the armed row says so on the glass",
       !strcmp(rowline(1), "UNINSTALL - PRESS AGAIN"));
    turn_up(1);
    ck("a detent ends the arm", s_uninst_arm == -1);
    ck("and takes the confirmation's line off the status row",
       s_ui.status[0] == '\0');
    g_posts = 0; s_cur = 1; menu_view_apply_input(0, true);
    ck("the next press arms again rather than erasing",
       g_posts == 0 && g_un_calls == 0 && s_uninst_arm == 0);
    memset(&s_shared, 0, sizeof s_shared);
    snprintf(s_shared.status, sizeof s_shared.status, "\"Clock\": it is on the dial");
    s_dirty = true;
    menu_view_service();
    ck("a refusal landing while the row stands armed reaches the line",
       !strcmp(s_ui.status, "\"Clock\": it is on the dial") && s_uninst_arm == 0);
    turn_up(-1);
    ck("cancelling the arm leaves that answer where it is",
       s_uninst_arm == -1 && !strcmp(s_ui.status, "\"Clock\": it is on the dial"));
    g_posts = 0; s_cur = 1; menu_view_apply_input(0, true);
    s_cur = 1; menu_view_apply_input(0, true);
    ck("the second press on the same row posts the removal",
       g_posts == 1 && g_posted_fn == job_uninstall && g_posted_pack == (0 << 2) &&
       s_uninst_arm == -1);
    g_un_rc = 0; g_publish_calls = 0; g_posted_fn(&g_posted_pack);
    ck("a removal says the card copy survives",
       g_un_calls == 1 && g_un_slot == 0 &&
       !strcmp(g_pub_line, "\"Clock\": uninstalled, the card copy stays"));
    g_un_rc = ESP_ERR_INVALID_STATE_; g_un_why = "the dial would not leave the app";
    g_posts = 0; g_publish_calls = 0; s_cur = 1; menu_view_apply_input(0, true);
    s_cur = 1; menu_view_apply_input(0, true);
    g_posted_fn(&g_posted_pack);
    ck("a refused removal prints the door's reason",
       g_publish_calls == 1 && !strcmp(g_pub_line, "\"Clock\": the dial would not leave the app"));
    g_un_rc = 0; g_un_why = "";

    /* D38: remove from card — the row's own two arms, uninstall first,
     * and the file's own path to the file-manager door. */
    g_posts = 0; g_rm_calls = 0; g_un_calls = 0;
    s_cur = 2; menu_view_apply_input(0, true);
    ck("the first card-removal press arms its own row, not the uninstall",
       g_posts == 0 && s_cardrm_arm == 0 && s_uninst_arm == -1 &&
       strstr(s_ui.status, "press again to erase the card copy") != NULL);
    ck("the armed card row says so on the glass",
       !strcmp(rowline(2), "REMOVE FROM CARD - PRESS AGAIN"));
    turn_up(1);
    ck("a detent ends the card arm too", s_cardrm_arm == -1);
    ck("and its line off the glass", s_ui.status[0] == '\0');
    g_scan_n = 1;
    strcpy(g_scan[0].stem, "clock"); strcpy(g_scan[0].slug, "clock");
    strcpy(g_scan[0].title, "Clock"); g_scan[0].err = ESP_OK;
    g_rm_rc = 0; g_publish_calls = 0;
    g_posts = 0; s_cur = 2; menu_view_apply_input(0, true);
    s_cur = 2; menu_view_apply_input(0, true);
    ck("the second press posts the card removal",
       g_posts == 1 && g_posted_fn == job_cardrm && s_cardrm_arm == -1);
    g_posted_fn(&g_posted_pack);
    ck("the removal uninstalls first, then erases the card's own path",
       g_un_calls == 1 && g_rm_calls == 1 && !strcmp(g_rm_rel, "apps/clock.orbapp") &&
       !strcmp(g_pub_line, "\"Clock\": gone from the dial and the card"));
    g_scan_n = 0; g_un_calls = 0; g_rm_calls = 0; g_publish_calls = 0;
    g_posts = 0; s_cur = 2; menu_view_apply_input(0, true);
    s_cur = 2; menu_view_apply_input(0, true);
    g_posted_fn(&g_posted_pack);
    ck("a card with no file says so once rather than lying twice",
       g_un_calls == 1 && g_rm_calls == 0 &&
       !strcmp(g_pub_line, "\"Clock\": uninstalled; the card held no copy"));
    g_scan_n = 1;
    strcpy(g_scan[0].stem, "clock"); strcpy(g_scan[0].slug, "clock");
    strcpy(g_scan[0].title, "Clock"); g_scan[0].err = ESP_OK;
    g_rm_rc = ESP_FAIL; g_un_calls = 0; g_rm_calls = 0; g_publish_calls = 0;
    g_posts = 0; s_cur = 2; menu_view_apply_input(0, true);
    s_cur = 2; menu_view_apply_input(0, true);
    g_posted_fn(&g_posted_pack);
    ck("a card that refuses the delete says so",
       g_rm_calls == 1 && !strcmp(g_pub_line, "\"Clock\": the card refused the delete"));
    g_rm_rc = 0; g_scan_n = 0;
    g_opt_n = 2;
    s_pg = &s_pages[PG_APPS];                 /* leave the app page the way back does */

    /* D38: the catalog's card tier and the card file's doors. The
     * snapshot lands through the shipped path: entering APPS posts the walk,
     * and the worker runs it — here, by hand, on the fake card. */
    g_scan_n = 1;
    strcpy(g_scan[0].stem, "thermo"); strcpy(g_scan[0].slug, "thermo");
    strcpy(g_scan[0].title, "Thermo"); g_scan[0].err = ESP_OK;
    s_pg = &s_pages[PG_APPS];
    enter_apps();
    { int zero = 0; job_scan(&zero); }
    ck("the uninstalled card file rides under the registry rows",
       !strcmp(rowline(2), "THERMO  ON THE CARD") &&
       !strcmp(rowline(3), "<- BACK"));
    s_cur = 2; g_posts = 0;
    menu_view_apply_input(0, true);
    ck("a card file's doors: install, remove from card, back",
       s_pg == &s_pages[PG_APPACT] && s_doormode == 1 && page_rows() == 3 &&
       !strcmp(rowline(0), "INSTALL") &&
       !strcmp(rowline(1), "REMOVE FROM CARD") &&
       !strcmp(rowline(2), "<- BACK"));
    ck("a card file's title heads its doors page",
       !strcmp(page_title(), "Thermo APP"));
    g_install_rc = 0; g_install_calls = 0; g_en_calls = 0; g_posts = 0; g_publish_calls = 0;
    s_cur = 0; menu_view_apply_input(0, true);
    ck("the card install posts its own job, not the enable job",
       g_posts == 1 && g_posted_fn == job_install_card);
    g_posted_fn(&g_posted_pack);
    ck("the install runs the sync door on the file's own stem",
       g_install_calls == 1 && !strcmp(g_install_stem, "thermo") &&
       !strcmp(g_pub_line, "\"Thermo\": installed"));
    g_install_rc = ESP_FAIL; g_install_calls = 0; g_posts = 0; g_publish_calls = 0;
    s_cur = 0; menu_view_apply_input(0, true);
    g_posted_fn(&g_posted_pack);
    ck("a refused install prints the install door's sentence",
       g_install_calls == 1 && !strcmp(g_pub_line, "\"Thermo\": install refused"));
    g_install_rc = 0;
    g_scan[0].err = (esp_err_t)-2; strcpy(g_scan[0].why, "bad header");
    g_scan[0].slug[0] = '\0'; g_scan[0].title[0] = '\0';   /* pre-CRC blanking */
    { int zz = 0; job_scan(&zz); }
    s_doormode = 1;
    ck("a file the walk refuses offers no install, only its erasure",
       page_rows() == 2 && !strcmp(rowline(0), "REMOVE FROM CARD") &&
       !strcmp(rowline(1), "<- BACK"));
    s_pg = &s_pages[PG_APPS];
    ck("the catalog says the refused file cannot install",
       !strcmp(rowline(2), "THERMO  CANNOT INSTALL"));
    g_scan_n = 0;
    { int zz = 0; job_scan(&zz); }
    s_pg = &s_pages[PG_APPACT]; s_doormode = 0; s_door_slot = 0;
    s_cur = page_rows() - 1; menu_view_apply_input(0, true);
    ck("the doors page back lands on its own catalog row",
       s_pg == &s_pages[PG_APPS] && s_cur == 0);
    /* The two follow-throughs (Gold, 2026-11-07): a page whose subject changed
     * tier under it follows the app instead of drawing "? APP" over a lone back
     * row, which read as a hung dial. Install from the card lands on the app's
     * own page; uninstall from that page lands on its card file's doors. */
    g_scan_n = 1;
    strcpy(g_scan[0].stem, "hue"); strcpy(g_scan[0].slug, "hue");
    strcpy(g_scan[0].title, "HSB"); g_scan[0].err = ESP_OK;
    { int zz = 0; job_scan(&zz); }
    s_armed = true; s_pg = &s_pages[PG_APPACT]; s_doormode = 1; s_card_sub = 0; s_door_slot = -1;
    strcpy(s_pend_slug, "hue"); g_fake_app2.installed = true;
    memset(&s_shared, 0, sizeof s_shared);
    snprintf(s_shared.status, sizeof s_shared.status, "\"HSB\": installed");
    s_dirty = true;
    menu_view_service();
    ck("an install from the card follows the app onto its own page",
       s_pg == &s_pages[PG_APP] && s_app == FAKE_APP2 && s_cur == 0 && s_door_slot == 1);
    g_fake_app2.installed = false;
    snprintf(s_shared.status, sizeof s_shared.status, "\"HSB\": uninstalled, the card copy stays");
    s_dirty = true;
    menu_view_service();
    ck("an uninstall from its page follows the app to its card file's doors",
       s_pg == &s_pages[PG_APPACT] && s_doormode == 1 && s_card_sub == 0 && s_app == NULL &&
       !strcmp(rowline(0), "INSTALL"));
    g_fake_app2.installed = true; g_scan_n = 0; s_pend_slug[0] = '\0';
    { int zz = 0; job_scan(&zz); }
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = toprow("APPS"); menu_view_apply_input(0, true);
    ck("back into the catalog clears the subject and both arms with it",
       s_pg == &s_pages[PG_APPS] && s_door_slot == -1 && s_doormode == 0 &&
       s_card_sub == -1 && s_uninst_arm == -1 && s_cardrm_arm == -1);

    /* ABOUT, dead last (v1.9.16): four facts (the address, the image, the card, the zone; the
     * "installed n of 8" count went, owner 2026-12-01), the five credits (radar-plan §6.7), and
     * no press that does anything. Its QR page went too: the carousel's Phone card shows it. */
    s_pg = &s_pages[PG_TOP]; s_cur = toprow("ABOUT"); g_posts = 0;
    ck("ABOUT is the last row before exit", s_cur == top_os_rows() - 1);
    menu_view_apply_input(0, true);
    ck("ABOUT opens on its address row as a row, never the QR",
       s_pg == &s_pages[PG_ABOUT] && page_rows() == 10 && s_cur == 0 && !about_qr_on());
    ck("the hint says the page is read, not pressed",
       !strcmp(page_hint(), "rotate: read   push: nothing here"));
    ck("the facts are the address, the image, the card and the zone",
       !strcmp(rowline(0), "ADDRESS  192.168.2.32") &&
       !strcmp(rowline(1), "FIRMWARE  abc1234") &&
       !strcmp(rowline(2), "CARD  SDSC") &&
       !strcmp(rowline(3), "ZONE  Europe/Bucharest") &&
       !strcmp(rowline(9), "<- BACK"));
    {   int cnt = 0;
        for (int r = 0; r < page_rows(); r++) if (strstr(rowline(r), "OF 8") || strstr(rowline(r), "INSTALLED")) cnt = r + 1;
        ck("no row of ABOUT counts installed apps", !cnt); }
    ck("then the credits: OpenStreetMap and its licence's address, the tiles, the radar and the weather",
       !strcmp(rowline(4), "MAPS  OpenStreetMap contributors") &&
       !strcmp(rowline(5), "openstreetmap.org/copyright") &&
       !strcmp(rowline(6), "TILES  OpenMapTiles, OpenFreeMap") &&
       !strcmp(rowline(7), "RADAR  LibreWXR (CC BY 4.0)") &&
       !strcmp(rowline(8), "WEATHER  Open-Meteo (CC BY 4.0)"));
    turn_down(1);
    ck("a turn walks the list, no QR anywhere on the page",
       s_cur == 1 && !about_qr_on() && strstr(page_hint(), "nothing here") != NULL);
    menu_view_apply_input(0, true);
    ck("a press on a fact row does nothing at all",
       s_pg == &s_pages[PG_ABOUT] && s_cur == 1 && g_posts == 0);
    s_cur = 0; g_ip = "";
    ck("with no address there is no code to show, and the row says why",
       !about_qr_on() && !strcmp(rowline(0), "ADDRESS  NONE (not on Wi-Fi)")
       && strstr(page_hint(), "nothing here") != NULL);
    g_ip = "192.168.2.32";
    /* k2b-3: what the code points at. It is the orb's IP now, not its mDNS name:
     * the pairing a scan starts belongs to the address the phone opened, and a
     * name a good share of Androids cannot resolve is not an address an owner can
     * use. The shipped accessor's longest real answer is 23 bytes, and the shipped
     * buffer's size is part of the contract, so the widest address is what gets
     * measured here. All of it is the shipped qr_url, called as the painter calls
     * it. */
    {
        char qurl[32];
        qr_url(qurl, sizeof qurl);
        ck("the code points at the address the phone can open",
           !strcmp(qurl, "http://192.168.2.32/"));
        ck("and that address is the whole line the painter prints under the code",
           strlen(qurl) == strlen("http://192.168.2.32/"));
        const char *save = g_ip;
        g_ip = "255.255.255.255";
        qr_url(qurl, sizeof qurl);
        ck("the widest address there is still fits the code's buffer whole, with its NUL",
           !strcmp(qurl, "http://255.255.255.255/") && strlen(qurl) == 23
           && strlen(qurl) < sizeof qurl);
        g_ip = save;
        /* No lease, no address, nothing to point at: the honest answer is the empty
         * one, and the encode is refused rather than a blank square printed. */
        save = g_ip; g_ip = "";
        qr_url(qurl, sizeof qurl);
        ck("with no address the code's URL is empty, and it is not a half-built one",
           qurl[0] == '\0');
        g_ip = save;
        qr_url(qurl, sizeof qurl);
        ck("the code's line never carries the .local form the phone may not resolve",
           strstr(qurl, ".local") == NULL);
    }
    ck("the Phone card is the QR's one page", (s_pg = &s_pages[PG_PHONE], about_qr_on()));
    g_ip = "";
    ck("and with no address the Phone card has no code to show", !about_qr_on());
    g_ip = "192.168.2.32";
    s_armed = false;
    ck("unarmed, no QR whatever the page was", !about_qr_on());
    s_armed = true; s_pg = &s_pages[PG_ABOUT];
    g_sd_mounted = 0;
    ck("no card is stated, not left blank", !strcmp(rowline(2), "CARD  NONE"));
    g_sd_mounted = 1;
    s_cur = page_rows() - 1; menu_view_apply_input(0, true);
    ck("ABOUT back lands on its own top row",
       s_pg == &s_pages[PG_TOP] && s_cur == toprow("ABOUT"));
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false;

    /* ---- K2-4: the PAIRED page — who may write, and the door that takes it away
     * Read fresh every repaint, armed by one press and fired by the second on
     * the same row and name, dead the moment the cursor moves or the page is
     * left. The fakes shift the list under the arm to prove the name guard. */
    s_armed = true; s_busy = false; g_removes = 0; g_removed = -1;
    paired_set(2, "Pixel 9", "phone", (uint32_t)time(NULL),
               "hub", "manager", 0);
    s_pg = &s_pages[PG_PAIRED]; s_cur = 0; s_paired_arm = -1; s_paired_arm_name[0] = '\0';
    ck("PAIRING counts one row per caller and the back row", page_rows() == 3);
    ck("the title is the row's own word", !strcmp(s_pages[PG_PAIRED].title(), "PAIRING"));
    ck("a caller row names itself, its kind, and its last use",
       !strcmp(rowline(0), "PIXEL 9  PHONE  USED TODAY") &&
       !strcmp(rowline(1), "HUB  MANAGER  NEVER USED") &&
       !strcmp(rowline(2), "<- BACK"));
    ck("the hint offers the door it will open",
       !strcmp(page_hint(), "rotate: choose   push: remove"));
    ck("the top page's PAIRING row opens the paired list",
       (s_pg = &s_pages[PG_TOP], s_cur = toprow("PAIRING"), menu_view_apply_input(0, true),
        s_pg == &s_pages[PG_PAIRED] && s_cur == 0));
    menu_view_apply_input(0, true);
    ck("one press arms the row and says so on the row itself",
       s_paired_arm == 0 &&
       !strcmp(rowline(0), "PRESS AGAIN TO REMOVE PIXEL 9") &&
       g_removes == 0);
    turn_down(1);
    ck("a detent ends the arm and its line",
       s_paired_arm == -1 && s_cur == 1 && !strstr(s_ui.status, "press again"));
    s_cur = 0;
    menu_view_apply_input(0, true);                 /* arm on Pixel 9 again */
    rows[0] = rows[1]; g_paired_n = 1;               /* somebody leaves the list */
    menu_view_apply_input(0, true);
    ck("a different caller under the same row number re-arms, and removes nobody",
       g_removes == 0 && s_paired_arm == 0 &&
       !strcmp(rowline(0), "PRESS AGAIN TO REMOVE HUB"));
    menu_view_apply_input(0, true);
    ck("the second press on the same row and name removes that caller",
       g_removes == 1 && g_removed == 0 && g_paired_n == 0 &&
       s_paired_arm == -1 &&
       strstr(s_ui.status, "\"hub\" removed") != NULL);
    ck("the list comes back read fresh — now the empty form",
       page_rows() == 2 && !strcmp(rowline(0), "NOBODY IS PAIRED"));
    ck("an empty list is one inert row, not a blank page",
       !strcmp(rowline(1), "<- BACK"));
    ck("and it does not claim a door the empty page will not open",
       !strcmp(page_hint(), "rotate: read   push: nothing here"));
    menu_view_apply_input(0, true);
    ck("pressing the empty list's row removes nothing", g_removes == 1 && page_rows() == 2);
    s_cur = page_rows() - 1;                        /* and the back row still backs */
    menu_view_apply_input(0, true);
    ck("PAIRING lands back on its own top row", s_pg == &s_pages[PG_TOP] && s_cur == toprow("PAIRING"));
    paired_set(2, "a-very-long-caller-name-indeed", "manager", 0, "hub", "sdk", 0);
    s_pg = &s_pages[PG_PAIRED]; s_cur = 0;
    ck("a long name gives way but the row keeps its two other facts and its width",
       strlen(rowline(0)) <= 40 && strstr(rowline(0), "MANAGER") != NULL &&
       strstr(rowline(0), "NEVER USED") != NULL);
    paired_set(1, "hub", "manager", 12345u, "", "", 0);
    g_time_synced = false;
    ck("before the clock syncs the row blames the clock, not a number",
       strstr(rowline(0), "USED (no clock)") != NULL);
    g_time_synced = true;
    ck("and once it has, the same stored second reads as the day it belongs to",
       strstr(rowline(0), "USED (no clock)") == NULL &&
       strstr(rowline(0), "AGO") != NULL);
    /* The arm must not outlive the visit that made it. */
    s_cur = 0; menu_view_apply_input(0, true);
    ck("the arm stands ready until the page ends", s_paired_arm == 0);
    enter_paired();
    ck("re-entering the page ends the arm — rows move when the list does",
       s_paired_arm == -1 && s_paired_arm_name[0] == '\0');
    paired_set(0, "", "", 0, "", "", 0);

    /* ---- K2-4: the pairing card. A caller waits on the other side of a
     * number, and the knob is the whole answer: press yes, turn or hold no.
     * The gate is what the router's poll asks, so it is tested as the poll
     * asks it. */
    g_pair_on = false; g_pair_answers = 0; g_menu_exits = 0; g_homes = 0; g_pair_reads = 0;
    g_dim_wakes = 0;
    g_current = NULL; g_home_of = FAKE_SERVICE;   /* the glass shows an app, not the home */
    s_pg = &s_pages[PG_TOP]; s_cur = 0;
    ck("a poll with no pairing is the ordinary poll",
       !menu_view_pair_gate(0, false, false) && g_pair_reads == 1 && s_pg == &s_pages[PG_TOP]);
    g_pair_on = true;
    ck("a pairing on the glass spends the poll, even one with no gesture",
       (g_pair_reads = 0, menu_view_pair_gate(0, false, false) && g_pair_reads == 1));
    ck("the card is the glass, whatever page it cover",
       s_pg == &s_pages[PG_PAIR] && s_cur == 0 && page_rows() == 0);
    ck("it parks the dial on home on the way", g_homes == 1);
    ck("F9: arriving over an app, the last paint is the card, not the landing the home switch put back",
       g_painted_pg == &s_pages[PG_PAIR]);
    ck("the pairing card wakes a dimmed glass once, on its up-edge", g_dim_wakes == 1);
    ck("and the next poll neither wakes again nor parks again",
       menu_view_pair_gate(0, false, false) && g_dim_wakes == 1 && g_homes == 1);
    ck("the title is the page's own word", !strcmp(s_pages[PG_PAIR].title(), "PAIR"));
    ck("the number shows with the space the phone's copy uses",
       !strcmp(s_pair_code, "491 802"));
    ck("the body is the request, the test and both doors, in that order",
       !strcmp(s_pair_copy, "\"Pixel 9\" (phone) wants to pair. "
               "If your screen shows the same number, press the knob. "
               "Turn it to cancel."));
    ck("and the page's hint is that body, so no second wording exists to drift",
       !strcmp(page_hint(), s_pair_copy));
    ck("a press answers yes and only yes",
       menu_view_pair_gate(0, true, false) && g_pair_answers == 1 && g_pair_yes);
    g_pair_on = true;
    ck("a turn answers no",
       menu_view_pair_gate(g_delta_down, false, false) && g_pair_answers == 2 && !g_pair_yes);
    g_pair_on = true;
    ck("so does a hold",
       menu_view_pair_gate(0, false, true) && g_pair_answers == 3 && !g_pair_yes);
    g_pair_on = true;
    ck("and a press-and-turn keeps its promise to the press",
       menu_view_pair_gate(g_delta_down, true, false) &&
       g_pair_answers == 4 && g_pair_yes);
    g_pair_on = true;
    s_armed = true; s_pg = &s_pages[PG_PAIR]; s_cur = 0;
    menu_view_apply_input(0, true);
    ck("the dispatcher finds no rows and no press hook on the card",
       s_pg == &s_pages[PG_PAIR] && s_cur == 0 && g_pair_answers == 4);
    g_pair_on = false;
    ck("when the pairing is over the card comes off the glass, once",
       !menu_view_pair_gate(0, false, false) && g_menu_exits == 1);
    ck("and the next poll says nothing more about it",
       !menu_view_pair_gate(0, false, false) && g_menu_exits == 1);
    ck("and a gesture the moment after is the dial's again, never an answer",
       !menu_view_pair_gate(0, true, true) && g_pair_answers == 4 && g_menu_exits == 1);
    g_pair_on = true; g_pair_answers = 0;
    menu_view_pair_gate(0, false, false);
    snprintf(g_pair_code, sizeof g_pair_code, "%s", "000111");
    snprintf(g_pair_name, sizeof g_pair_name, "%s", "other");
    menu_view_pair_gate(0, false, false);
    ck("a different pairing takes the card's words with it — no stale number to answer",
       !strcmp(s_pair_code, "000 111") && strstr(s_pair_copy, "\"other\" (phone)") != NULL);
    g_pair_on = false;
    menu_view_pair_gate(0, false, false);           /* the exit the next poll owes */
    /* F9's other half: the same card arriving with Settings already on the glass
     * (the PHONE card open) parks nothing and still paints itself. */
    g_current = g_home_of; g_homes = 0; g_painted_pg = NULL;
    s_armed = true; s_pg = &s_pages[PG_PHONE]; s_cur = 0;
    g_pair_on = true;
    ck("F9: a pairing over the menu paints the card without a home switch",
       menu_view_pair_gate(0, false, false) && g_homes == 0
       && s_pg == &s_pages[PG_PAIR] && g_painted_pg == &s_pages[PG_PAIR]);
    g_pair_on = false;
    menu_view_pair_gate(0, false, false);
    s_paired_arm = -1; s_paired_arm_name[0] = '\0';
    s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false; g_current = NULL;

    /* ---- k2b-3: the factory-reset card. Somebody already paired asked the orb to
     * erase itself, and the answer belongs to the only hand the network cannot
     * forge: the encoder. The gate is what the router's poll asks, so it is tested
     * as the poll asks it. */
    reset_clear();
    g_menu_exits = 0; g_homes = 0; g_dim_wakes = 0;
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0;
    g_current = NULL; g_home_of = FAKE_SERVICE;
    ck("a poll with no reset ask is the ordinary poll",
       !menu_view_reset_gate(0, false, false) && g_reset_reads == 1
       && s_pg == &s_pages[PG_TOP] && g_menu_exits == 0);
    g_reset_on = true;
    ck("an ask on the glass spends the poll, even one with no gesture",
       (g_reset_reads = 0, menu_view_reset_gate(0, false, false) && g_reset_reads == 1));
    ck("the card is the glass, whatever page it covers",
       s_pg == &s_pages[PG_RESET] && s_cur == 0 && page_rows() == 0);
    ck("it parks the dial on home on the way", g_homes == 1);
    ck("F9: arriving over an app, the last paint is the card, not the landing the home switch put back",
       g_painted_pg == &s_pages[PG_RESET]);
    ck("the reset card wakes a dimmed glass once, on its up-edge", g_dim_wakes == 1);
    ck("and the next poll neither wakes again nor parks again",
       menu_view_reset_gate(0, false, false) && g_dim_wakes == 1 && g_homes == 1);
    ck("the title is the word the owner needs first", !strcmp(s_pages[PG_RESET].title(), "RESET"));
    ck("the row is the door, in the five words a glance reads",
       !strcmp(rowline(0), "press the knob to erase"));
    ck("the body is the ask, the scope, and both doors, in that order",
       !strcmp(s_reset_copy, "\"Orb Manager\" (manager) asks to erase this orb: "
               "Wi-Fi, settings, pairings, apps, themes and the card. Press the knob to erase. "
               "Turn it to cancel."));
    ck("the scope is stated rather than asked about: everything goes (owner, bench 27)",
       strstr(s_reset_copy, "pairings, apps, themes and the card") != NULL
       && strstr(s_reset_copy, "stay") == NULL);
    ck("and the page's hint is that body, so no second wording exists to drift",
       !strcmp(page_hint(), s_reset_copy));
    ck("no number on this card: nothing the caller can show proves the owner meant it",
       strstr(s_reset_copy, "491") == NULL && strstr(s_reset_copy, "number") == NULL);
    ck("a turn answers no, once",
       menu_view_reset_gate(g_delta_down, false, false) && g_reset_answers == 1 && !g_reset_yes);
    g_reset_on = true;
    ck("so does a hold",
       menu_view_reset_gate(0, false, true) && g_reset_answers == 2 && !g_reset_yes);
    g_reset_on = true;
    ck("and a press-and-turn keeps its promise to the press",
       menu_view_reset_gate(g_delta_down, true, false) &&
       g_reset_answers == 3 && g_reset_yes);
    g_reset_on = true;
    ck("the dispatcher finds no rows and no press hook on the card",
       (s_armed = true, s_pg = &s_pages[PG_RESET], s_cur = 0, menu_view_apply_input(0, true),
        s_pg == &s_pages[PG_RESET] && s_cur == 0 && g_reset_answers == 3));
    /* The press that counts: the core says so, the card changes its words, and the
     * knob stops being anybody's answer. */
    reset_clear();
    g_reset_on = true;
    ck("the press on the card is the yes, and the only answer it takes",
       menu_view_reset_gate(0, true, false) && g_reset_answers == 1 && g_reset_yes
       && g_reset_confirmed);
    ck("confirmed, the body is what is happening now, not an invitation",
       !strcmp(s_reset_copy, "Erasing. The orb restarts as a new orb in a moment."));
    ck("and the row says the same word the body ends on",
       !strcmp(rowline(0), "erasing..."));
    {
        char fb[40];
        dial_text(fb, sizeof fb, "erasing\xE2\x80\xA6");
        ck("and the design's ellipsis would have folded to the very row that ships",
           !strcmp(fb, "erasing..."));
    }
    ck("the card is still the glass, and the press is spent",
       s_pg == &s_pages[PG_RESET] && page_rows() == 0);
    ck("a second press answers nothing — no hand can unerase an orb",
       menu_view_reset_gate(0, true, false) && g_reset_answers == 1);
    ck("nor does a turn, nor a hold, once the erase is on its way",
       (menu_view_reset_gate(g_delta_down, false, false), menu_view_reset_gate(0, false, true),
        g_reset_answers == 1));
    /* The core's own arm delay: too soon is neither a yes nor a no, and the glass
     * must not pretend a swallowed press was a refusal either. */
    reset_clear();
    g_reset_on = true; g_reset_confirm = false;
    ck("a press inside the arm delay is spent on the card and changes nothing",
       menu_view_reset_gate(0, true, false) && g_reset_answers == 1
       && !g_reset_confirmed && s_pg == &s_pages[PG_RESET]
       && strstr(s_reset_copy, "asks to erase") != NULL);
    g_reset_confirm = true;
    ck("the same press once the arm is run out is the yes",
       menu_view_reset_gate(0, true, false) && g_reset_yes && g_reset_confirmed);
    /* The share card outranks the erase the same way it outranks the pairing —
     * during a window no frame reaches the panel at all. This build leaves the
     * window's own guard out of the compilation (CONFIG_ORB_USB_MSC=n), so the
     * veto is pinned where it is written, below, exactly as the pairing card's is,
     * and both cards have to carry it. */
    /* And the way off: an ask that timed out, or was answered behind our back,
     * takes the card with it — once, back where the owner was standing. */
    reset_clear();
    g_reset_on = true;
    menu_view_reset_gate(0, false, false);
    g_menu_exits = 0;
    g_reset_on = false;
    ck("when the ask is over the card comes off the glass, once",
       !menu_view_reset_gate(0, false, false) && g_menu_exits == 1);
    ck("and the next poll says nothing more about it",
       !menu_view_reset_gate(0, false, false) && g_menu_exits == 1);
    ck("and a gesture the moment after is the dial's again, never an answer",
       !menu_view_reset_gate(0, true, true) && g_reset_answers == 0 && g_menu_exits == 1);
    /* A repaint from the worker, or the home switch, can put a normal page back on
     * a glass the card still owns; the next poll puts the card up again, in the
     * words the state is in. */
    reset_clear();
    g_reset_on = true;
    s_armed = true;
    menu_view_reset_gate(0, false, false);
    g_repaints = 0; s_reset_painted = -1;
    menu_view_reset_gate(0, false, false);
    ck("a normal page painted over a live ask puts the card back",
       g_repaints == 1 && s_pg == &s_pages[PG_RESET]);
    menu_view_reset_gate(0, false, false);
    ck("and a poll that changed nothing does not repaint it again", g_repaints == 1);
    /* A second requester, while the first card is still up, is a different card: the
     * words change with it, or the owner is answering somebody else's ask. */
    snprintf(g_reset_name, sizeof g_reset_name, "%s", "Pixel 9");
    snprintf(g_reset_kind, sizeof g_reset_kind, "%s", "phone");
    menu_view_reset_gate(0, false, false);
    ck("a different requester takes the card's words with it — no stale ask to confirm",
       strstr(s_reset_copy, "\"Pixel 9\" (phone)") != NULL
       && strstr(s_reset_copy, "Orb Manager") == NULL);
    /* A confirmed card the worker repainted over still says Erasing, not the promise
     * that was already spent. */
    g_reset_confirm = true;
    menu_view_reset_gate(0, true, false);
    s_reset_painted = -1;
    menu_view_reset_gate(0, false, false);
    ck("and a confirmed card repaints as a confirmed card",
       s_reset_copy[0] == 'E' && !strcmp(rowline(0), "erasing..."));
    g_reset_on = false;
    menu_view_reset_gate(0, false, false);           /* the exit the next poll owes */
    ck("a fresh ask is a fresh ask: the spent press does not carry over",
       (g_reset_on = true, g_reset_answers = 0, g_reset_confirmed = false, s_reset_painted = -1,
        menu_view_reset_gate(0, false, false), strstr(s_reset_copy, "asks to erase") != NULL));
    reset_clear();
    g_reset_on = true;
    ck("the next ask can be confirmed, because the knob was never the thing that broke",
       menu_view_reset_gate(0, true, false) && g_reset_answers == 1 && g_reset_confirmed);
    g_reset_on = false;
    menu_view_reset_gate(0, false, false);
    s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false; g_current = NULL;

    /* ---- wm-3 §3.1/§3.2: the moved card and the paired note. The card is the one
     * thing the orb says out loud when a network change works, and the note is the one
     * thing an invite pairing says at all, so both ride the same gate — the poll the
     * router asks after the reset card's. The clock is driven by hand here (the exact
     * two minutes, not a count of ticks), and the address is the widest one a lease can
     * give, because the line that has to fit is the line the code carries. */
    moved_clear();
    g_tick_us = 0; g_now_us = 1000000;                     /* t = 1000 ms, no drift */
    g_menu_exits = 0; g_homes = 0; g_dim_wakes = 0;
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0;
    g_current = NULL; g_home_of = FAKE_SERVICE;            /* an app on the glass */
    ck("a poll with nothing to say asks the two cheap questions and leaves the page alone",
       !menu_view_moved_gate(0, false, false) && g_moved_takes == 1 && g_note_takes == 1
       && g_inv_mints == 0 && g_badge_calls == 0 && g_menu_exits == 0
       && s_pg == &s_pages[PG_TOP]);
    g_note_flag = true;
    ck("the paired note rides the poll the card is not on, and says the name in full",
       (menu_view_moved_gate(0, false, false), g_badge_calls == 1 && g_badge_ms == 4000
        && !strcmp(g_badge_note, "Paired: Kitchen phone") && s_pg == &s_pages[PG_TOP]));
    ck("and the note is a once: the next poll has nothing to post",
       (menu_view_moved_gate(0, false, false), g_badge_calls == 1 && g_note_takes == 3));
    g_note_flag = true; g_note_name[0] = '\0';
    strlcpy(g_note_name, "Ruth and Tom's bedroom speaker", sizeof g_note_name);
    ck("a long name is the note's problem, not the badge's: it is cut, never empty",
       (menu_view_moved_gate(0, false, false), g_badge_calls == 2
        && !strcmp(g_badge_note, "Paired: Ruth and Tom's bedroom speaker")));
    {
        char long_name[33];
        memset(long_name, 'x', 32); long_name[32] = '\0';
        g_note_flag = true; strlcpy(g_note_name, long_name, sizeof g_note_name);
        ck("the widest name the store can hold still fits the note's own buffer whole",
           (menu_view_moved_gate(0, false, false), g_badge_calls == 3
            && strlen(g_badge_note) == strlen("Paired: ") + 32));
        ck("and it is the name the sentence was built to carry",
           !strncmp(g_badge_note, "Paired: ", 8) && strlen(g_badge_note + 8) == 32);
    }
    ck("the note's sentence is the words table's, {name} and all",
       orb_wtry_word("orb.glass.paired-note") != NULL
       && !strcmp(orb_wtry_word("orb.glass.paired-note"), "Paired: {name}"));
    ck("and a key the table does not hold posts nothing rather than half a template",
       (g_badge_note[0] = 'X', orb_wtry_word_fill(g_badge_note, sizeof g_badge_note,
                                                  "orb.glass.nope", "x"), g_badge_note[0] == '\0'));
    g_moved_flag = true; g_moved_ip[0] = '\0';
    strlcpy(g_moved_ip, "192.168.2.32", sizeof g_moved_ip);
    ck("a moved address puts the card up over the app that was on the glass",
       (g_moved_takes = 0, menu_view_moved_gate(0, false, false)
        && s_pg == &s_pages[PG_MOVED] && s_cur == 0 && page_rows() == 0 && g_moved_takes == 1));
    ck("the flag is a once, and the card spends the poll it came up on",
       (g_moved_takes = 0, menu_view_moved_gate(0, false, false) && g_moved_takes == 0
        && s_pg == &s_pages[PG_MOVED]));
    ck("it mints the glass's own invite once, and puts that code in the URL",
       g_inv_mints == 1 && s_moved_invite && !strcmp(s_moved_url,
        "http://192.168.2.32/#invite=0123456789abcdef0123456789abcdef"));
    {
        char qurl[128];
        qr_url(qurl, sizeof qurl);
        ck("and the code the painter draws is the card's URL, not the page's",
           !strcmp(qurl, s_moved_url));
    }
    ck("the words under the code are the address alone — no invite for a person reading aloud",
       !strcmp(s_moved_addr, "http://192.168.2.32/") && !strcmp(rowline(0), "http://192.168.2.32/"));
    ck("and the two sentences are the words file's, not the dial's",
       !strcmp(page_title(), "MOVED")
       && !strcmp(page_hint(), "scan to open and pair; press to close"));
    {
        /* The widest address a lease can hand the card, because the line that has to fit
         * is the line the code carries: http://255.255.255.255/#invite=<32 hex> is 63
         * bytes, the shipped buffer's 80 holds it, and the encoder takes it — a byte-mode
         * segment is 4+8+8·63 = 516 bits, and the shipped qrcodegen's v5 at ECC medium
         * carries 86 data codewords = 688 bits (v4's 512 would be four bits short). The
         * card is put back exactly as the checks after this one script it — the same
         * address, the same t = 1000 ms up-edge, the same counters — so a wide-address
         * card here cannot borrow a later card's clock. */
        int dw = g_dim_wakes, hm = g_homes, me = g_menu_exits, im = g_inv_mints, ic = g_inv_cancels;
        moved_clear();
        g_moved_flag = true; s_armed = true;
        strlcpy(g_moved_ip, "255.255.255.255", sizeof g_moved_ip);
        menu_view_moved_gate(0, false, false);
        ck("the widest address there is fits the card's line whole, with its NUL",
           strlen(s_moved_url) == 63 && strlen(s_moved_url) < sizeof s_moved_url
           && !strcmp(s_moved_url, "http://255.255.255.255/#invite=0123456789abcdef0123456789abcdef"));
        char qurl[128];
        qr_url(qurl, sizeof qurl);
        ck("and it is the same line the painter hands the encoder — no truncation on the way",
           !strcmp(qurl, s_moved_url) && strlen(qurl) == 63);
        ck("and the address under the code stays the address alone, 23 bytes of it",
           !strcmp(s_moved_addr, "http://255.255.255.255/") && strlen(s_moved_addr) == 23);
        moved_clear();
        g_moved_flag = true; s_armed = true; g_now_us = 1000000;
        strlcpy(g_moved_ip, "192.168.2.32", sizeof g_moved_ip);
        menu_view_moved_gate(0, false, false);                 /* back to the scripted card */
        g_dim_wakes = dw; g_homes = hm; g_menu_exits = me; g_inv_mints = im; g_inv_cancels = ic;
    }
    ck("the card wakes a dimmed glass once, on its up-edge", g_dim_wakes == 1);
    ck("it parks the dial on home on the way, and F9 leaves the card painted",
       g_homes == 1 && g_painted_pg == &s_pages[PG_MOVED]);
    ck("a second poll paints nothing: the card's face is the one that is up",
       (g_repaints = 0, menu_view_moved_gate(0, false, false), g_repaints == 0));
    ck("and a page a worker put back on the glass is painted over again",
       (s_moved_painted = -1, g_repaints = 0, menu_view_moved_gate(0, false, false),
        g_repaints == 1 && s_moved_painted == 0));
    /* Two minutes to the millisecond: the card's own clock, on the monotonic wall. */
    g_now_us = (int64_t)(1000 + 119999) * 1000;
    ck("119.999 s is still inside the card's two minutes",
       menu_view_moved_gate(0, false, false) && s_moved_up && g_menu_exits == 0
       && g_inv_cancels == 0);
    g_now_us = (int64_t)(1000 + 120000) * 1000;
    ck("120.000 s is the card's last word: it comes down by itself",
       !menu_view_moved_gate(0, false, false) && !s_moved_up);
    ck("coming down cancels the invite the card was showing, and says so once",
       g_inv_cancels == 1 && !g_inv_live && g_menu_exits == 1 && !s_armed);
    ck("and the card's words go with it, so no later paint can repeat a spent address",
       s_moved_url[0] == '\0' && s_moved_addr[0] == '\0');
    s_pg = &s_pages[PG_TOP]; s_cur = 0; s_armed = true;
    /* The knob is the door, and any hand on it is the hand that is done reading. */
    g_moved_flag = true;
    ck("the card comes up again, and answers its poll",
       menu_view_moved_gate(0, false, false) && s_moved_up);
    /* v1.9.16 bench round 2 (R3): the hand's poll is spent on the card alone. A false here
     * handed the same turn to the carousel while the exit's switch to the clock was still
     * unpainted; the stall healer rebooted the orb. */
    ck("a turn puts the card away and spends its poll: the same turn moves nothing else",
       menu_view_moved_gate(1, false, false) && !s_moved_up && g_menu_exits == 2);
    ck("a long press does the same, because the card asks nothing a hold answers",
       (g_moved_flag = true, s_armed = true, menu_view_moved_gate(0, false, false),
        menu_view_moved_gate(0, false, true) && !s_moved_up && g_menu_exits == 3));
    ck("and so does a press, which is the one the hint promises",
       (g_moved_flag = true, s_armed = true, menu_view_moved_gate(0, false, false),
        menu_view_moved_gate(0, true, false) && !s_moved_up && g_menu_exits == 4));
    ck("every one of them took the invite with it — a code nobody scanned is not a door",
       g_inv_cancels == 4 && !g_inv_live);
    g_moved_flag = true; g_moved_ip[0] = '\0';
    strlcpy(g_moved_ip, "10.20.30.40", sizeof g_moved_ip);
    ck("a later move is a fresh card, with the new address in its every line",
       (s_armed = true, menu_view_moved_gate(0, false, false) && s_moved_up
        && !strcmp(s_moved_addr, "http://10.20.30.40/")
        && !strcmp(s_moved_url, "http://10.20.30.40/#invite=0123456789abcdef0123456789abcdef")));
    g_inv_live = false;                       /* the phone that scanned it spent the invite */
    ck("an invite the phone used takes the card down — the code on the glass is a lie now",
       !menu_view_moved_gate(0, false, false) && !s_moved_up && g_menu_exits == 5);
    ck("and the spent code is not left in the buffers a later paint could reach",
       s_moved_url[0] == '\0' && g_inv_cancels == 5);
    g_moved_flag = true; g_inv_glass = false;
    ck("a mint that cannot be had — no rng, or a busy moment — still tells the owner where it went",
       (s_armed = true, menu_view_moved_gate(0, false, false) && s_moved_up
        && !s_moved_invite && !strcmp(s_moved_addr, "http://10.20.30.40/")
        && !strcmp(s_moved_url, "http://10.20.30.40/")));
    ck("the address alone is a plain line: no fragment, no invite, no half-code",
       strchr(s_moved_url, '#') == NULL && g_inv_mints == 6);
    g_inv_live = false;
    ck("a card with no invite has no invite to lose, so a dead one does not end it",
       (g_now_us = (int64_t)(121000 + 119999) * 1000,          /* its up-edge was at 121000 ms */
        menu_view_moved_gate(0, false, false) && s_moved_up && g_menu_exits == 5));
    ck("and it goes down on its own two minutes like any other moved card",
       (g_now_us = (int64_t)(121000 + 120000) * 1000,
        !menu_view_moved_gate(0, false, false) && !s_moved_up && g_menu_exits == 6));
    g_inv_glass = true;
    moved_clear();
    g_tick_us = 500000;                                        /* back to the bench's clock */
    g_now_us = 1;
    s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false; g_current = NULL;
    /* ---- I4-2: the K1 confirm card takes the glass. F4 on the bench (Bronze,
     * 2026-11-19): with the clock current the ask was never seen — the card
     * claimed the MENU's page and painted there, and the orb waited its 60 s
     * refused. The gate now takes the glass the pairing card's way and gives it
     * back the pairing card's way, and it wakes a dimmed dial on its way up. The
     * gate is what the router's poll asks, so it is tested as the poll asks it. */
    confirm_clear();
    g_menu_exits = 0; g_homes = 0; g_dim_wakes = 0;
    g_current = NULL; g_home_of = FAKE_SERVICE;   /* an app on the glass, not home */
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0;
    g_cf_on = true;
    ck("confirm card: the poll the ask lands on is spent, with no gesture on it",
       menu_view_confirm_gate(0, false, false));
    ck("confirm card: the card claims its page before anything can repaint it away",
       s_pg == &s_pages[PG_CONFIRM] && s_cur == 0);
    ck("confirm card: an ask over an app takes the glass home", g_homes == 1);
    {
        /* F10 (bench 2026-11-20): the title rides the round glass at y=60. Every
         * title the two askers ship (the list host_menu_test.py pins against
         * orb_net.c and orb_app_install.c) is measured in the face the card picks,
         * and must sit inside the budget, which is inside the chord at the cap
         * line in either face (~331 px at 48, ~323 px at 28). */
        static const char *const titles[] = { CARD_TITLES };
        for (size_t i = 0; i < sizeof titles / sizeof titles[0]; i++) {
            lv_point_t sz;
            const lv_font_t *f = card_title_font(titles[i]);
            lv_text_get_size(&sz, titles[i], f, 0, 0, LV_COORD_MAX, LV_TEXT_FLAG_EXPAND);
            char nm[96];
            snprintf(nm, sizeof nm, "F10: confirm title \"%s\" fits the glass (%s px face, %d px)",
                     titles[i], f->name, (int)sz.x);
            ck(nm, sz.x <= CARD_TITLE_MAX_W);
        }
        ck("F10: OLDER FIRMWARE drops to the 28 px face (470 px at 48: the bench's DER FIRMWA)",
           card_title_font("OLDER FIRMWARE") == &lv_font_montserrat_28);
        ck("F10: so does SAME RELEASE (381 px at 48)",
           card_title_font("SAME RELEASE") == &lv_font_montserrat_28);
        ck("F10: a title that fits keeps the cards' 48 px face",
           card_title_font("OLDER APP") == &lv_font_montserrat_48
           && card_title_font("FIRMWARE") == &lv_font_montserrat_48
           && card_title_font("APP") == &lv_font_montserrat_48);
    }
    ck("confirm card: the ask wakes a dimmed glass once, on its up-edge", g_dim_wakes == 1);
    ck("confirm card: the next poll holds the glass, with no second park or wake",
       menu_view_confirm_gate(0, false, false) && s_pg == &s_pages[PG_CONFIRM]
       && g_homes == 1 && g_dim_wakes == 1);
    ck("confirm card: a press answers one yes",
       menu_view_confirm_gate(0, true, false) && g_cf_answers == 1 && g_cf_yes == 1);
    ck("confirm card: the ask ending gives the glass back once, the pairing way",
       !menu_view_confirm_gate(0, false, false) && g_menu_exits == 1
       && s_confirm_prev == NULL && s_confirm_took == false);
    ck("confirm card: the next poll says nothing more about it",
       !menu_view_confirm_gate(0, false, false) && g_menu_exits == 1);
    ck("confirm card: a gesture the moment after is the dial's again, never an answer",
       !menu_view_confirm_gate(0, true, true) && g_cf_answers == 1 && g_menu_exits == 1);
    /* A turn and a hold answer the same no's, and the exit that follows is the
     * glass's return, not a second card: each ask starts on an app's glass. */
    g_current = NULL; g_cf_on = true; g_homes = 0; g_dim_wakes = 0;
    ck("confirm card: a turn answers one no",
       menu_view_confirm_gate(g_delta_down, false, false)
       && g_cf_answers == 2 && g_cf_yes == 0 && g_homes == 1 && g_dim_wakes == 1);
    (void)menu_view_confirm_gate(0, false, false);   /* the give-back it owes */
    g_current = NULL; g_cf_on = true; g_homes = 0; g_dim_wakes = 0;
    menu_view_confirm_gate(0, false, false);
    ck("confirm card: a long press answers one no",
       menu_view_confirm_gate(0, false, true)
       && g_cf_answers == 3 && g_cf_yes == 0 && g_homes == 1 && g_dim_wakes == 1);
    ck("confirm card: the refused glass goes back too",
       !menu_view_confirm_gate(0, false, false) && g_menu_exits == 3);
    /* The timeout is the same exit with nobody on the knob: the asker's window
     * closes by itself and the next poll owes the give-back. */
    g_current = NULL; g_cf_on = true;
    menu_view_confirm_gate(0, false, false);
    g_cf_on = false;                        /* the patience ran out */
    ck("confirm card: an unanswered ask times out back to the entry it covered",
       !menu_view_confirm_gate(0, false, false) && g_menu_exits == 4
       && s_confirm_prev == NULL);
    /* And a second ask is a fresh ask: it recomputes its own up-edge, parks and
     * wakes again, and its end is the only thing that owes the exit again. */
    g_current = NULL; g_cf_on = true; g_homes = 0; g_dim_wakes = 0;
    ck("confirm card: a second ask starts fresh — its own up-edge parks and wakes",
       menu_view_confirm_gate(0, false, false) && g_homes == 1 && g_dim_wakes == 1);
    g_cf_on = false;
    (void)menu_view_confirm_gate(0, false, false);   /* the give-back it owes */

    /* F5 (v1.9.16c bench): the OTA's ask keeps the glass on a yes. Over an app, the yes
     * does NOT give the glass back (the clock's first frame then raced the update's park
     * and Settings stayed up for the transfer): the exit stays home, tells the asker the
     * card had taken the glass, and leaves the card drawn for the asker's backdrop. A no
     * to the same ask gives the glass back as ever. */
    confirm_clear();
    g_menu_exits = 0; g_homes = 0; g_dim_wakes = 0; g_repaints = 0;
    g_current = NULL; g_home_of = FAKE_SERVICE;
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0;
    g_cf_on = true; g_cf_keep = true;
    (void)menu_view_confirm_gate(0, false, false);
    (void)menu_view_confirm_gate(0, true, false);    /* the press: yes */
    {
        const int rp = g_repaints;
        ck("F5: a yes to a kept ask over an app stays home: no give-back, the asker told the card took the glass",
           !menu_view_confirm_gate(0, false, false) && g_menu_exits == 0 && g_cf_offs == 1
           && g_cf_off_took == 1 && s_confirm_prev == NULL && s_pg == &s_pages[PG_TOP]);
        ck("F5: and the card is left drawn for the asker's backdrop (no repaint of the page under it)",
           g_repaints == rp);
    }
    confirm_clear();
    g_menu_exits = 0; g_current = NULL; g_home_of = FAKE_SERVICE;
    g_cf_on = true; g_cf_keep = true;
    (void)menu_view_confirm_gate(0, false, false);
    (void)menu_view_confirm_gate(g_delta_down, false, false);   /* a turn: no */
    ck("F5: a no to the kept ask gives the glass back as ever",
       !menu_view_confirm_gate(0, false, false) && g_menu_exits == 1 && g_cf_offs == 1);
    confirm_clear();
    g_menu_exits = 0;

    /* The same ask over the menu's OWN glass (Settings current, today's path —
     * the bench saw the card at once there): no screen move, and the page under
     * the card comes back without the router being asked at all. */
    confirm_clear();
    g_menu_exits = 0; g_homes = 0; g_dim_wakes = 0;
    g_current = g_home_of = FAKE_SERVICE;   /* the home entry IS the glass now */
    s_pg = &s_pages[PG_DISPLAY]; s_cur = 2;
    g_cf_on = true;
    ck("confirm card: over the menu's own glass no screen moves",
       menu_view_confirm_gate(0, false, false) && g_homes == 0 && g_menu_exits == 0
       && g_dim_wakes == 1);
    ck("confirm card: the card covers the page it found", s_pg == &s_pages[PG_CONFIRM]);
    g_cf_on = false;
    ck("confirm card: the ask ends back on that same page, no menu exit owed",
       !menu_view_confirm_gate(0, false, false) && s_pg == &s_pages[PG_DISPLAY]
       && g_menu_exits == 0 && g_homes == 0);
    ck("confirm card: and the next poll says nothing more about it either",
       !menu_view_confirm_gate(0, false, false) && s_pg == &s_pages[PG_DISPLAY]
       && g_menu_exits == 0 && g_homes == 0);
    confirm_clear();
    s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false; g_current = NULL; g_dim_wakes = 0;

    /* ---- P5.4: the position readout on a list that scrolls -----------------
     * The header is the only place a long picker can say where the cursor is:
     * five physical rows show a window, and the highlight answers "which of
     * these" and never "how far from the end". The gate is the window's own, so
     * these checks pin the boundary in both directions and the count's
     * dependence on the cursor rather than on the page id. */
    static char hb[64];
    /* UNITS: five quantities and back, six rows on a five-row window. */
    s_armed = true; s_busy = false; s_pg = &s_pages[PG_UNITS]; s_cur = 0;
    title_line(hb, sizeof hb);
    ck("a scrolled page names the row and the total", !strcmp(hb, "UNITS  1/6"));
    s_cur = 5; title_line(hb, sizeof hb);
    ck("the readout reaches the last row, the back row included", !strcmp(hb, "UNITS  6/6"));
    s_cur = 3; turn_down(1); title_line(hb, sizeof hb);
    ck("the count moves with the cursor", !strcmp(hb, "UNITS  5/6"));
    s_cur = 0; turn_up(1); title_line(hb, sizeof hb);
    ck("and does not move past the clamp", !strcmp(hb, "UNITS  1/6"));
    s_pg = &s_pages[PG_DEV]; title_line(hb, sizeof hb);
    ck("a page that draws every row says no digits", !strcmp(hb, "DEVELOPER"));
    s_pg = &s_pages[PG_DISPLAY]; s_cur = 0; title_line(hb, sizeof hb);
    ck("DISPLAY's six rows overflow the window, so it counts (v1.9.16)", !strcmp(hb, "DISPLAY  1/6"));
    s_pg = &s_pages[PG_UNITS]; s_cur = 0; title_line(hb, sizeof hb);
    ck("six rows overflow the five-row window, so the page counts",
       page_rows() == 6 && !strcmp(hb, "UNITS  1/6"));
    /* The gate is the count crossing the glass, not a per-page flag: the same
     * page function gains the readout at 6 rows and has none at 5, which is the
     * only shape of this rule that survives a page nobody thought to annotate.
     * A service page's rows are its options plus back (an installed app's page
     * adds its caps and doors), so its option count walks the boundary. */
    g_menu_n = 2; s_ui.status[0] = '\0';
    s_pg = &s_pages[PG_APP]; s_app = FAKE_SERVICE; g_kind_hook = false; s_cur = 0; g_opt_n = 4;
    title_line(hb, sizeof hb);
    ck("five rows fill the window exactly and say no digits",
       page_rows() == 5 && !strcmp(hb, "USB Drive"));
    /* A status line takes the fifth row's place (Gold, 2026-11-07: "installed"
     * was drawn over the uninstall row), so the same five rows now scroll. */
    snprintf(s_ui.status, sizeof s_ui.status, "\"HSB\": installed");
    title_line(hb, sizeof hb);
    ck("with a status line up, four rows show and five rows count",
       rows_on_glass() == 4 && !strcmp(hb, "USB Drive  1/5"));
    s_ui.status[0] = '\0';
    g_opt_n = 5; title_line(hb, sizeof hb);
    ck("one row more than the glass and it counts",
       page_rows() == 6 && !strcmp(hb, "USB Drive  1/6"));
    s_armed = false; title_line(hb, sizeof hb);
    ck("unarmed, the count is gone whatever the page was",
       !strcmp(hb, "USB Drive"));
    g_opt_n = 2; s_app = NULL; g_menu_n = 0;
    s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 0; s_busy = false;

    /* ---- the glyph floor: what the dial can actually draw ------------------
     * The face is generated with `-r 0x20-0x7F,0xB0,0x2022` and there is no
     * fallback, so an unmapped codepoint paints LVGL's missing-glyph box — the
     * report this suite exists to make impossible. dial_text() is lifted, not
     * restated, so these vectors run against the shipped table. */
    {
        char gb[64];
        dial_text(gb, sizeof gb, "APPS");
        ck("ascii row text comes back untouched", !strcmp(gb, "APPS"));
        dial_text(gb, sizeof gb, "uninstall \xe2\x80\x94 press again");
        ck("the armed uninstall row draws a hyphen, not a box",
           !strcmp(gb, "uninstall - press again"));
        dial_text(gb, sizeof gb, "\xe2\x80\xa6loading");
        ck("an ellipsis takes three dots", !strcmp(gb, "...loading"));
        dial_text(gb, sizeof gb, "don\xe2\x80\x99t");
        ck("a curly apostrophe takes the straight one", !strcmp(gb, "don't"));
        dial_text(gb, sizeof gb, "21\xc2\xb0" "C");
        ck("U+00B0 survives — the face was generated with it",
           !strcmp(gb, "21\xc2\xb0" "C"));
        dial_text(gb, sizeof gb, "\xe2\x80\xa2one");
        ck("U+2022 survives, same reason", !strcmp(gb, "\xe2\x80\xa2one"));
        dial_text(gb, sizeof gb, "\xe4\xb8\x96");
        ck("a codepoint with no ASCII twin asks the question mark",
           !strcmp(gb, "?"));
        dial_text(gb, sizeof gb, "\xe2");                      /* lead, no tail */
        ck("a lone lead byte asks the question mark", !strcmp(gb, "?"));
        dial_text(gb, sizeof gb, "\xe2\x80");          /* lead + one of two tails */
        ck("torn UTF-8 marks each byte it cannot read, and stops at the string",
           !strcmp(gb, "??"));
        dial_text(gb, sizeof gb, "a\xe2\x80" "b");
        ck("so a torn byte in the middle costs two marks, not the rest of the row",
           !strcmp(gb, "a??b"));
        memset(gb, 0x5a, sizeof gb);                     /* canary the bound */
        dial_text(gb, 12, "uninstall \xe2\x80\x94 press again");
        ck("a tight bound truncates at a whole substitution, never half",
           !strcmp(gb, "uninstall -"));
        ck("and the fold never writes past the bound it was given",
           gb[12] == (char)0x5a);
        dial_text(gb, sizeof gb, "");
        ck("the empty line stays the empty line", gb[0] == '\0');
    }

    /* ---- item 3: the menu's own "where was I", across a disarm and a reboot --
     * The dial used to open every visit on the top page at row 0. These run the
     * SHIPPED pos_save/pos_load (lifted, not restated) through the fake NVS, so
     * the round-trip is the code that ships and the refusal paths are real. */
    {
        /* A first exit, on a restorable page, writes the record once. */
        nvs_reset(); s_pos_loaded = false; s_pos_pg = PG_TOP; s_pos_cur = 0;
        s_armed = true; s_pg = &s_pages[PG_TOP]; s_cur = 3; s_busy = false;
        menu_view_set_armed(false);
        ck("disarming stores the page and row the owner left",
           g_nvs_written && g_nvs_pg == PG_TOP && g_nvs_cur == 3);
        /* Re-arming reads it back through pos_load: DISPLAY has no enter() hook,
         * so the stored row is the cursor the dial opens on. */
        s_pos_loaded = false;
        s_pg = &s_pages[PG_DISPLAY]; s_cur = 0;
        menu_view_set_armed(false);
        s_pos_loaded = false;
        menu_view_set_armed(true);
        ck("re-arming opens on the page and row the last visit left",
           s_pg == &s_pages[PG_TOP] && s_cur == 3);

        /* The retired preset page (docs/knob-edit-plan.md): a store an older build
         * made of it opens the top page, never a page with no rows. */
        nvs_reset(); s_pos_loaded = false; s_pos_pg = PG_TOP; s_pos_cur = 0;
        g_nvs_written = true; g_nvs_pg = PG_TO_RETIRED; g_nvs_cur = 6;
        s_armed = false;
        menu_view_set_armed(true);
        ck("a remembered retired page opens the top page",
           s_pg == &s_pages[PG_TOP] && s_cur == 0);

        /* The stale-row clamp: a stored row past a page that shrank (an app
         * uninstalled since) is pulled back onto the glass, never left off it. */
        g_nvs_written = true; g_nvs_pg = PG_UNITS; g_nvs_cur = 40;
        s_pos_loaded = false; s_armed = false;
        menu_view_set_armed(true);           /* UNITS has no enter(); s_cur=40 */
        ck("a restored row past the count is clamped into the list by repaint",
           s_pg == &s_pages[PG_UNITS] && s_cur < page_rows());
        /* The retired PERMISSIONS page (2026-11-07): an older build's store of it
         * opens the top page, never a page with no rows. */
        nvs_reset(); s_pos_pg = PG_TOP; s_pos_cur = 0;
        g_nvs_written = true; g_nvs_pg = PG_PERMS; g_nvs_cur = 1;
        s_pos_loaded = false; s_armed = false;
        menu_view_set_armed(true);
        ck("a remembered PERMISSIONS page opens the top page",
           s_pg == &s_pages[PG_TOP] && s_cur == 0);

        /* v1.9.16: the layout moved, so the key did ("pg2" -> "pg3"). A record the old
         * layout left (TOP row 6 was STUDIO MODE; it is RESTART now) is never read: the
         * first open after the update is the top page's first row, whatever it said. */
        nvs_reset(); s_pos_pg = PG_TOP; s_pos_cur = 0;
        g_nvs_pg2 = PG_TOP; g_nvs_pg2_set = true; g_nvs_written = true; g_nvs_cur = 6;
        s_pos_loaded = false; s_armed = false;
        menu_view_set_armed(true);
        ck("a position the old layout stored (pg2) is ignored: the menu opens at the top",
           s_pg == &s_pages[PG_TOP] && s_cur == 0);
        nvs_reset(); s_pos_pg = PG_TOP; s_pos_cur = 0;
        g_nvs_pg2 = PG_DISPLAY; g_nvs_pg2_set = true; g_nvs_written = true; g_nvs_cur = 1;
        s_pos_loaded = false; s_armed = false;
        menu_view_set_armed(true);
        ck("an old record naming DISPLAY is ignored too, not opened on a moved row",
           s_pg == &s_pages[PG_TOP] && s_cur == 0);
        /* Under the new key, a stored top row past a top page that shrank since (a build
         * without USB, a service that failed its init) is clamped onto the glass. */
        nvs_reset(); g_menu_n = 2; s_pos_pg = PG_TOP; s_pos_cur = 0;
        g_nvs_written = true; g_nvs_pg = PG_TOP; g_nvs_cur = 10;
        s_pos_loaded = false; s_armed = false;
        menu_view_set_armed(true);
        ck("a stored row inside today's top page opens there (exit, row 10)",
           s_pg == &s_pages[PG_TOP] && s_cur == 10);
        g_menu_n = 0; s_pos_loaded = false; s_armed = false;
        menu_view_set_armed(true);
        ck("the same record on a shorter top page is clamped to its last row",
           s_pg == &s_pages[PG_TOP] && s_cur == page_rows() - 1);
        /* Nor do RESTART and FACTORY RESET store themselves: no menu reopens on a door. */
        nvs_reset(); s_pos_loaded = false; s_pos_pg = PG_TOP; s_pos_cur = 0;
        s_armed = true; s_pg = &s_pages[PG_ERASE]; s_cur = 0;
        menu_view_set_armed(false);
        ck("leaving from FACTORY RESET stores nothing", !g_nvs_written && s_pos_pg == PG_TOP);
        s_armed = true; s_pg = &s_pages[PG_RESTART]; s_cur = 0;
        menu_view_set_armed(false);
        ck("nor from RESTART", !g_nvs_written && s_pos_pg == PG_TOP);

        /* A non-restorable page is never stored, so leaving from an app page
         * cannot leave a pointer the next boot has no way to resolve. */
        nvs_reset(); s_pos_loaded = false; s_pos_pg = PG_TOP; s_pos_cur = 0;
        s_armed = true; s_pg = &s_pages[PG_APP]; s_app = FAKE_APP; s_cur = 2;
        menu_view_set_armed(false);
        ck("leaving from an app page stores nothing (the app may be gone)",
           !g_nvs_written && s_pos_pg == PG_TOP);
        s_app = NULL;
    }

    /* ---- plan §51: the app list a hold opens ---- */
    {
        g_opt_app_count = 2;                  /* Clock, then HSB, in the walk's order */
        nvs_reset(); g_nvs_written = false;
        menu_view_switcher(FAKE_APP2, 0);
        ck("the list opens armed, on the app it was opened from",
           s_armed && s_pg == &s_pages[PG_GO] && s_cur == 1);
        ck("one row per app, then settings, and no back row",
           page_rows() == 3 && s_pages[PG_GO].back_to == MENU_GO_NONE);
        char b[40]; bool hi;
        row_text(0, b, sizeof b, &hi); const bool r0 = strcmp(b, "CLOCK") == 0;
        row_text(2, b, sizeof b, &hi);
        ck("rows read the apps' titles, and the last is settings, in capitals (R12)", r0 && strcmp(b, "SETTINGS") == 0);
        menu_view_switcher(FAKE_APP, 1);
        ck("a turn's step moves the cursor off the app it came from", s_cur == 1);
        menu_view_switcher(FAKE_APP2, 5);
        ck("the step clamps at the last row", s_cur == 2);
        menu_view_switcher(FAKE_APP, -3);
        ck("and at the first", s_cur == 0);
        menu_view_switcher(&g_fake_shell, 0);
        ck("from a face that is not a row, the list starts at the top", s_cur == 0);
        g_shown = NULL;
        menu_view_switcher(FAKE_APP, 1);
        menu_view_apply_input(0, true);
        ck("a press on an app's row opens that app", g_shown == FAKE_APP2);
        menu_view_switcher(FAKE_APP, 2);
        menu_view_apply_input(0, true);
        ck("a press on settings opens the top page", s_armed && s_pg == &s_pages[PG_TOP] && s_cur == 0);
        menu_view_switcher(FAKE_APP, 0);
        menu_view_set_armed(false);
        ck("leaving the list stores no position (it always opens on an app)", !g_nvs_written);
        g_menu_exits = 0;
        menu_view_switcher(FAKE_APP, 0);
        ck("a hold on the list leaves the menu", menu_view_opt_long() && g_menu_exits == 1);
        g_opt_app_count = 1;
    }

    printf(fails ? "HARNESS FAILURES %d\n" : "HARNESS OK\n", fails);
    return fails ? 1 : 0;
}
"""


# The caps the shipped orb_theme_entry_t is sized with, lifted from the header
# alongside the struct itself: the row prints the name and addresses the theme by its
# id, and a harness that hardcoded either length would keep passing while the device's
# struct grew past it. The stem pair arrived with the 2026-10-24 card-naming rule.
ENTRY_DEFS = "\n".join(lift(th_hdr, r"#define " + k + r"\s+\d+[^\n]*", TH_H)
                      for k in ("ORB_THEME_NAME_MAX", "ORB_THEME_ID_HEX",
                                "ORB_THEME_HANDLE_MAX", "ORB_THEME_APP_MAX"))

# D38: the lifted APPS/APPACT block reaches for the card walk, the sync install,
# the file-manager rm, and strlcpy — none of which the pre-D38 harness knew.
# The scan row's shape is restated here at the shipped caps (asserted against
# the shipped orb_app.h's words), and the doors are fakes the checks set and
# read like the enable/uninstall fakes beside main().
SLUGDEF = r"""
static size_t host_strlcpy(char *d, const char *s, size_t n)
{
    const size_t l = strlen(s);
    if (n) { snprintf(d, n, "%s", s); d[n - 1] = '\0'; }
    return l;
}
#define strlcpy host_strlcpy
#define ORB_FILES_MAX_NAME   55   /* == orb_files.h's cap */
#define ORBAPP_SLUG_MAX      24u  /* == orb_app_manifest.h */
#define ORBAPP_TITLE_MAX     32u
#define ORBAPP_VERSION_MAX   32u
#define ORB_APP_SCAN_MAX     16
_Static_assert(ORBAPP_SLUG_MAX == ORB_APP_SLUG_MAX, "stub slug cap left the shipped one");
_Static_assert(ORBAPP_TITLE_MAX == ORB_APP_TITLE_MAX, "stub title cap left the shipped one");
typedef struct {
    char      stem[ORB_FILES_MAX_NAME + 1];
    char      slug[ORBAPP_SLUG_MAX];
    char      title[ORBAPP_TITLE_MAX];
    char      version[ORBAPP_VERSION_MAX];
    uint32_t  app_id, caps, period_ms, serial, n_settings, art_size, file_size;
    esp_err_t err;
    char      why[256];
} orbapp_scan_entry_t;
int orb_app_scan(orbapp_scan_entry_t *out, int cap);
esp_err_t orb_app_install(const char *stem, char *why, size_t whysz);
esp_err_t orb_sd_fm_rm(const char *rel, bool recursive, int *removed_out);
"""

def card_titles():
    """F10: every title the confirm card can be handed, read from the two askers
    (ota_confirm_words — which om-fw-2 moved into the OTA stager — and
    app_confirm_words) rather than restated, so a new or
    renamed title is measured against the round glass without anyone listing it."""
    found = []
    for rel in (("main", "net", "orb_ota_stage.c"), ("main", "app", "orb_app_install.c")):
        path = os.path.join(ROOT, *rel)
        got = re.findall(r'snprintf\(title, 16, "%s", "([^"]+)"\)', open(path).read())
        if len(got) < 3:
            sys.exit("could not read the confirm titles from %s — did the asker move?"
                     % os.path.relpath(path, ROOT))
        found += got
    return ", ".join('"%s"' % t for t in sorted(set(found)))


def assembled(src):
    """The harness source: the shipped types and functions, spliced verbatim."""
    consts, funcs = lifts(src)
    body = "\n".join(consts[:2] + [ENTRY_DEFS, ENTRY_T] + consts[2:])
    return ("#define CARD_TITLES " + card_titles() + "\n" + HARNESS
            .replace("__CONSTS__", KNOB_EDIT + "\n" + body + "\n" + KNOB_HELPERS)
            .replace("__FUNCS__", "\n".join(funcs))
            .replace("__SLUGDEF__", SLUGDEF)
            .replace("__UNUSED_OK__", ""))


def build_and_run(src, link_ui=True):
    """Compile and run the harness. link_ui picks the build: True is the
    CONFIG_ORB_LINK_UI=1 device, where the Link flow is the shipped behaviour;
    False is the default switch-off build, whose harness runs only the hidden
    state's own block and stops (v1.9.15: the same source, no define)."""
    import tempfile
    d = tempfile.mkdtemp(prefix="hostmenu_")
    # orb_app.h reaches for esp_err.h, which does not exist on a host. The two
    # stubs the registry header needs are written into the build dir so the
    # harness reads the SHIPPED orb_app.h rather than a restated struct — a
    # hand-copied orb_app_t would stay green while the device's field order
    # moved underneath it.
    for n, body in (("esp_err.h", "#pragma once\ntypedef int esp_err_t;\n"
                                   "#define ESP_OK 0\n"),
                    ("esp_log.h", "#pragma once\n#define ESP_LOGI(t,...)\n")):
        open(os.path.join(d, n), "w").write(body)
    exe = os.path.join(d, "h")
    cf = os.path.join(d, "h.c")
    with open(cf, "w") as f:
        f.write(src)
    r = subprocess.run(["cc", "-O0", "-std=gnu11", "-Wall", "-Wextra",
                        "-Wno-unused-parameter", "-Wno-unused-function",
                        "-Werror", "-I", d, "-I", P("main","app"), "-I", P("main","net"), "-I", P("main","menu"), "-DORB_ROTATION_HOST"]
                       + (["-DCONFIG_ORB_LINK_UI=1"] if link_ui else [])
                       + ["-o", exe, cf, P("main", "app", "orb_rotation.c"),
                          # wm-3 §3.3: the glass's words are the SHIPPED table, linked in and
                          # not restated — the moved card's title and hint are its rows, and a
                          # harness copy of them would keep passing while the device's drifted.
                          P("main", "net", "orb_wtry.c")],
                       capture_output=True, text=True)
    if r.returncode:
        return False, "COMPILE FAILED:\n" + r.stderr[-2500:]
    r = subprocess.run([exe], capture_output=True, text=True, timeout=30)
    return r.returncode == 0, r.stdout + r.stderr



# ---------------------------------------------------------------------------
# Source lints over the shipped file. These are not lifts: they read the text,
# the way lock_lint() does over the card code, and they exist for the same reason
# — the property they check is invisible on a bench with nobody turning the knob.
# ---------------------------------------------------------------------------
def _code_only(src):
    """Source with comments and string/char literals blanked, line count preserved.

    Not cosmetic: the threading lint below reads call sites, and a doc comment that
    names orb_theme_scan() would otherwise look like a call to orb_theme_scan().
    host_sd_test.py learned that the hard way (three phantom deadlocks).
    """
    out, i, n = [], 0, len(src)
    state = None
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if state is None:
            if c == "/" and nxt == "/": state = "//"; out.append("  "); i += 2; continue
            if c == "/" and nxt == "*": state = "/*"; out.append("  "); i += 2; continue
            if c in "\"'": state = c; out.append(c); i += 1; continue
            out.append(c); i += 1; continue
        if state == "//":
            if c == "\n": state = None; out.append("\n")
            else: out.append(" ")
            i += 1; continue
        if state == "/*":
            if c == "*" and nxt == "/": state = None; out.append("  "); i += 2; continue
            out.append("\n" if c == "\n" else " "); i += 1; continue
        if c == "\\": out.append(c + (nxt or "")); i += 2; continue
        if c == state: state = None
        out.append("\n" if c == "\n" else " "); i += 1
    return "".join(out)


BLOCKING = ("orb_theme_scan(", "orb_theme_install_bundle(")
THEME_C = P("main","art","orb_theme.c")
CT_C = P("main","menu","themes_page.c")   # §43: the Themes page is an OS row now
JOBS_C = P("main","app","orb_jobs.c")
WIDGET = r"lv_label_set_text\(|lv_obj_set_style_|lv_obj_invalidate\("


def threading_lint(src):
    """No blocking card call may sit in a function that also touches a widget.

    input_router's poll is an lv_timer on the LVGL task and the only reader of the
    knob, so a card call there freezes the dial and swallows input for as long as
    the card mutex is held elsewhere — 38-48 s behind a browser upload, measured.
    The card work used to sit in this file's own job_worker(); B2 gave the theme
    picker to the clock app, so the same rule is now checked across the shipped
    clock_themes.c (which issues the calls) and orb_jobs.c (which owns the one
    worker they run on). A call that migrates back into a widget-touching function
    is the regression this catches.
    """
    code = _code_only(src)
    defs = [(m.group(1), m.start())
            for m in re.finditer(r"^(?:static\s+)?[A-Za-z_][\w \*]*?\b(\w+)\s*\([^;]*?\)\s*\{",
                                 code, re.M)]
    defs.sort(key=lambda d: d[1])
    bad = []
    for i, (name, start) in enumerate(defs):
        end = defs[i + 1][1] if i + 1 < len(defs) else len(code)
        body = code[start:end]
        hit = next((b for b in BLOCKING if b in body), None)
        if hit and re.search(WIDGET, body):
            bad.append("%s() calls %s and also a widget" % (name, hit))
    return bad


def repaint_lint(src):
    """The landing must stay a landing when a worker result lands.

    The state machine above cannot see this: page_rows() already answers 0 while
    unarmed, so deleting the guard inside repaint() leaves every pure check green
    while the dial shows a title card wearing a menu's hint and status line — the
    screen looks interactive with nothing in it, which is the report "the knob
    stopped working" that this feature already had once. So the guard is read out
    of the shipped function rather than reimplemented here.
    """
    code = _code_only(src)
    m = re.search(r"static void repaint\(void\)\s*\{([\s\S]*?)\n\}", code)
    if not m:
        return ["repaint() is not a column-0 static any more; the landing rule cannot be checked"]
    body = m.group(1)
    bad = []
    if "if (!s_armed)" not in body:
        bad.append("repaint() no longer branches on s_armed, so a landed result can paint a list on the title card")
        return bad
    # The unarmed branch is the whole guard: it must restore the landing's own
    # title and hint, in that branch, before the else. Comparing the text cannot
    # work — _code_only() blanks string literals, so "MENU" is not findable and
    # never will be. What is findable is that the landing sets a big font and the
    # armed path sets the small one: swap them and the title card is gone.
    arm = body.index("if (!s_armed)")
    el = body.index("} else {", arm)
    unarmed, armed = body[arm:el], body[el:]
    if "lv_label_set_text(s_title" not in unarmed:
        bad.append("the unarmed branch no longer sets the landing's title")
    if "montserrat_48" not in unarmed:
        bad.append("the landing's title lost its large font, so a title card and a list header are now indistinguishable")
    if "montserrat_48" in armed:
        bad.append("the armed branch sets the large title, which is the landing's")
    if "s_ui.status" not in armed:
        bad.append("the result line is no longer written by the armed branch alone")
    # P5.4: the header the armed branch paints must be the composed one. Painting
    # page_title() here instead is invisible to every pure check — title_line()
    # would still pass its own checks while nothing called it, which is the same
    # unfalsifiable shape the guard above was added for.
    if "title_line(" not in armed:
        bad.append("the armed header is painted from page_title() directly, so the "
                   "position readout exists but nothing draws it")
    # F10: the confirm card paints a title somebody else chose, so its face must
    # come from the measuring helper, not a fixed 48 px that "OLDER FIRMWARE"
    # (470 px) runs off the round glass in.
    cf = re.search(r"orb_confirm_pending\(&ct, &cb, &cleft\)\)\s*\{([\s\S]*?)\breturn;", body)
    if not cf or "lv_obj_set_style_text_font(s_title, card_title_font(ct), 0)" not in cf.group(1):
        bad.append("the confirm card no longer sizes its title with card_title_font(), "
                   "so a long title runs off the round glass (F10)")
    return bad


def glyph_lint(src):
    """No dial-facing literal may hold a codepoint the shipped face lacks.

    lv_font_montserrat_14.c:4 records how the face was generated:
    `-r 0x20-0x7F,0xB0,0x2022` plus the FontAwesome symbol codepoints, and
    CONFIG_LV_FONT_MONTSERRAT_14 is the only face built in with no fallback set.
    Anything outside that prints as LVGL's missing-glyph box — which is the
    report this file's row "uninstall [box] press again" came in as on the bench
    (orb-B, 2026-10-24). dial_text() folds the common cases at the paint
    boundary so a door's refusal sentence keeps its wording, but a menu-owned
    row that needs a fold is a row written in the wrong characters: the fold
    costs bytes on a 64 B row buffer every repaint, and '-' is what the
    house style asks for on the glass anyway.

    ESP_LOG* statements are exempt, and deliberately: their text goes to the
    serial console and the HTTP log ring, both UTF-8, where the dash renders.
    That is also why this reads the literals rather than _code_only(), which
    blanks them out entirely (see the note in the mutation battery).
    """
    t = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    t = re.sub(r"//[^\n]*", "", t)
    t = re.sub(r"ESP_LOG[A-Z]+\s*\(.*?;", "", t, flags=re.S)
    bad = []
    for m in re.finditer(r'"((?:[^"\\\n]|\\.)*)"', t):
        lit = m.group(1)
        line = t[:m.start()].count("\n") + 1
        for esc in re.finditer(r"\\(?:u([0-9a-fA-F]{4})|U([0-9a-fA-F]{8}))", lit):
            cp = int(esc.group(1) or esc.group(2), 16)
            if not (0x20 <= cp <= 0x7E or cp in (0x00B0, 0x2022)):
                bad.append("line %d: escape U+%04X has no glyph in the face"
                           % (line, cp))
        for ch in re.sub(r"\\.", "", lit):
            cp = ord(ch)
            if cp > 127 and not (cp in (0x00B0, 0x2022)):
                bad.append("line %d: %r (U+%04X) has no glyph in the face"
                           % (line, ch, cp))
    return bad


def worker_lint(menu_src, ct=None):
    """The card calls run on the shell's one worker, whoever posted them.

    B2 moved the theme picker out of this file, and ruling D11 moved the install
    into orb_theme.c so the dial's picker and the browser's Load button post the
    identical job. So the pair that used to be checked inside menu_view.c's own
    job_worker() is now checked where it lives: the clock's job_*() walks the card,
    orb_theme.c's install job copies a container, and neither runs on the task that
    paints the dial. Two worker tasks would also be caught here, because the shell
    owns the only xTaskCreate below main.c's ladder and an app growing a private one
    is the duplication the shell worker exists to prevent.
    """
    bad = []
    ct = ct if ct is not None else open(CT_C).read()
    code = _code_only(ct)
    jobs = re.findall(r"static void (job_\w+)\(void \*arg\)\s*\{([\s\S]*?)\n\}", code)
    if not jobs:
        return ["clock_themes.c has no job_*() functions — the card work has no worker"]
    body = "".join(b for _, b in jobs)
    if "orb_theme_scan(" not in body:
        bad.append("no card job in clock_themes.c walks the card (orb_theme_scan)")
    if "orb_jobs_post(" not in code:
        bad.append("clock_themes.c never posts to the shell worker")
    # Ruling D11: the picker answers with a post, never with the install itself. A
    # direct call here would run a multi-second SD-to-flash copy on the LVGL task.
    if re.search(r"\borb_theme_install(_bundle)?\s*\(", code):
        bad.append("clock_themes.c calls the install door directly instead of "
                   "posting it — the copy would run on the task that paints the dial")
    if "orb_theme_post_bundle(" not in code:
        bad.append("clock_themes.c does not post the one store entry the page uses either")
    # A widget call inside a job would paint from the worker task.
    if re.search(WIDGET, body):
        bad.append("a card job in clock_themes.c touches a widget")
    # The install job itself, in the layer that owns the flash. Posted, not called.
    th = _code_only(open(THEME_C).read())
    tj = re.findall(r"static void (\w*job\w*)\(void \*arg\)\s*\{([\s\S]*?)\n\}", th)
    if not tj:
        bad.append("orb_theme.c has no job function — nothing runs the install off the caller")
    tjb = "".join(b for _, b in tj)
    if "orb_theme_install_bundle(" not in tjb:
        bad.append("orb_theme.c's job does not call orb_theme_install_bundle() — the store has no worker")
    if "orb_jobs_reboot_soon(" not in tjb:
        bad.append("orb_theme.c's default job never asks for the reboot that draws the factory dial (D13)")
    if "orb_jobs_post(" not in th:
        bad.append("orb_theme.c never posts to the shell worker")
    # The menu must not have grown a private task back.
    if "xTaskCreate" in _code_only(menu_src):
        bad.append("menu_view.c created its own worker task again")
    if "xTaskCreate" not in _code_only(open(JOBS_C).read()):
        bad.append("orb_jobs.c owns no task — nothing runs the posted jobs")
    return bad


MUTATIONS = [
    # (name, old text, new text). Each must make SOME check go red; a pin you can
    # delete without a failure is not a pin.
    # wake 2b §2.4: the row's word is chosen from the state — swapping two of the four
    # sentences must red the word check that names them.
    ("clamp removed at the bottom",
     "if (next >= rows) next = rows - 1;", "if (0) next = rows - 1;"),
    ("clamp removed at the top",
     "if (next < 0) next = 0;", "if (0) next = 0;"),
    ("unarmed menu starts accepting input",
     "if (!s_armed) return;                    /* the router owns the knob here */", ""),
    ("a running job no longer freezes the cursor",
     "    if (orb_jobs_busy()) return;\n\n    if (s_note[0]) {", "    if (0) return;\n\n    if (s_note[0]) {"),
    # The bug that made a theme page unreachable-but-not-obvious: the app's scan
    # lands with the menu's own worker idle, so a service() that repaints only on
    # s_dirty opens the page empty. Forcing that back must red the new check.
    # Step 4 added pv_landed to the same guard; each re-check is mutated out of
    # the shipped text separately, and each mutation is written against the
    # guard as it now ships.
    ("the app's scan landing no longer repaints the shell",
     "    if (!own_result && !app_grew && !pv_landed && !busy_flip) return;",
     "    (void)app_grew;\n    if (!own_result && !pv_landed && !busy_flip) return;"),
    # Step 4: the plane landing is the third reason. The shipped guard now
    # carries a fourth (busy_flip) since this pin was written, so the anchors
    # below read the guard as it ships; forcing one reason out must still
    # redden its own checks, exactly as the app_grew mutation reddens the
    # scan-landing check.
    ("the plane landing no longer repaints the shell",
     "    if (!own_result && !app_grew && !pv_landed && !busy_flip) return;",
     "    (void)pv_landed;\n    if (!own_result && !app_grew && !busy_flip) return;"),
    ("page_rows forgets that unarmed means no list",
     "static int page_rows(void) { return s_armed && s_pg->rows ? s_pg->rows() : 0; }",
     "static int page_rows(void) { return s_pg->rows ? s_pg->rows() : 0; }"),
    # The theme list's own rows left for the clock app (B2), so the two pins that
    # watched them now watch the shell's rendering of ANY app's answer: drop the
    # back row and the owner is trapped; drop the value and the page stops saying
    # which theme is on the dial. host_clock_opts_test.py pins the answers.
    # Same red seen through the shipped rows_app(), not a restatement of it:
    # the mutation drops the page's one back row out of the count.
    ("the back row is dropped from the app options page",
     "    return visible_rows(orb_app_opt_count(s_app)) + own_rows() + 1;",
     "    return visible_rows(orb_app_opt_count(s_app)) + own_rows();"),
    # 2026-11-07: an app's one page. Each pin is one way the merge can quietly
    # leave an app in pieces again.
    ("an app's page loses its caps and doors",
     "    return visible_rows(orb_app_opt_count(s_app)) + own_rows() + 1;",
     "    return visible_rows(orb_app_opt_count(s_app)) + 1;"),
    ("back from an app's page goes to the top page, not its APPS row",
     "    if (s_pg == P(PG_APP) && s_app && !orb_app_is_menu_only(s_app)) {\n        go_to(PG_APPS, perm_row_of(s_app));",
     "    if (0) {\n        go_to(PG_APPS, perm_row_of(s_app));"),
    ("an install from the card no longer follows the app",
     "            if (a && a->installed) s_pages[PG_APP].open(a);",
     "            (void)a;"),
    ("an uninstall leaves the page on a zeroed app",
     "            !s_app->installed && s_pend_slug[0]) {",
     "            0) {"),
    # P5.3's own pins. Each is one way the catalog or its doors can go wrong
    # while every older page still passes, which is what a new page needs red
    # before it reaches a dial.
    ("a status line draws over the fifth row again",
     "    return (s_ui.status[0] && !about_qr_on() && !link_qr_on()) ? ROW_MAX - 1 : ROW_MAX;",
     "    return ROW_MAX;"),
    ("a note row presses the app instead of showing its sentence",
     "    if (note) { strlcpy(s_note, note, sizeof s_note); repaint(); return; }",
     "    (void)note;"),
    ("the message box lets a turn through to the page under it",
     "        if (pressed || delta) { s_note[0] = '\\0'; repaint(); }\n        return;",
     "        if (pressed || delta) { s_note[0] = '\\0'; repaint(); }\n        if (pressed) return;"),
    ("a hold with the box up leaves the menu",
     "    if (s_note[0]) { s_note[0] = '\\0'; repaint(); return true; }",
     "    if (0) { s_note[0] = '\\0'; repaint(); return true; }"),
    ("a group that lands after entry stays shut behind its inert header",
     "    if (app_grew && s_group_open < 0) {",
     "    if (0) {"),
    ("the In rotation row stands with the rotation off",
     "static bool own_rotating(void) { orb_rotation_t r; orb_rotation_get(&r); return r.on; }",
     "static bool own_rotating(void) { return true; }"),
    ("the In rotation press asks to stay where it is",
     "                                 (orb_rotation_takes_part(s_app->slug) ? 0 : 1));",
     "                                 (orb_rotation_takes_part(s_app->slug) ? 1 : 0));"),
    ("choosing off leaves the rotation on",
     "    const char *why = orb_rotation_set(c > 0, c > 0 && c < ROT_N ? ROT_S[c] : r.every_s, NULL);",
     "    const char *why = orb_rotation_set(true, c > 0 && c < ROT_N ? ROT_S[c] : r.every_s, NULL);"),
    ("a failed app loses its reason",
     'snprintf(out, outsz, "%s  failed: %s", a->title ? a->title : a->slug,\n                 orb_svc_fault_reason(a));',
     'snprintf(out, outsz, "%s  failed", a->title ? a->title : a->slug);'),
    ("the entry on the glass stops winning over its enable bit",
     '    return a == orb_app_current() || a->active;',
     '    return false;'),
    ("the doors page drops uninstall",
     "        ids[n++] = ACT_UNINSTALL;\n",
     ""),
    ("an app's page forgets which app its doors are about",
     "    s_door_slot  = app_owned(a) ? orb_app_index_of(a) : -1;",
     "    s_door_slot  = -1;"),
    ("back from the doors page lands on row 0 rather than its own app",
     "    return a ? perm_row_of(a) : 0;",
     "    return 0;"),
    # §58: the app's two sub-menus and the doors that are left.
    ("a running app grows a door that is not a removal",
     "        if (a->failed) ids[n++] = ACT_INSTALL;",
     "        ids[n++] = ACT_INSTALL;"),
    ("the Themes row skips the theme carousel (§61)",
     "        if (theme_strip_open(a)) return;",
     "        (void)theme_strip_open;"),
    ("the Themes row opens the provider for the wrong app",
     "        themes_page_for(a->slug);",
     "        themes_page_for(\"\");"),
    ("back from Themes forgets whose they were",
     "    if (s_pg == P(PG_APP) && s_app == &orb_app_themes_row && s_theme_of) {",
     "    if (0) {"),
    ("an app with no themes keeps an empty Themes row",
     "    return themes_page_count_for(a->slug) > 0 || orb_theme_absent(a->slug, NULL, NULL, 0);",
     "    (void)a; return true;"),
    ("the APPS walk leaves the themes stale",
     "    themes_page_walk();      /* §58: each app's Themes row is ready when its page opens */",
     ""),
    ("the switch pack drops the slot, so one press writes another app",
     "    return (orb_app_index_of(a) << 2) | (on ? 1 : 0);",
     "    return (on ? 1 : 0);"),
    ("the retry clears a different app's faults",
     "const esp_err_t e = orb_app_clear_faults(a->slug, why, sizeof why);",
     "const esp_err_t e = orb_app_clear_faults(\"menu\", why, sizeof why);"),
    ("the first uninstall press fires it",
     "        if (s_uninst_arm != door_subject()) {",
     "        if (0) {"),
    ("a detent leaves the uninstall armed",
     "    unarm_arms();\n    s_cur = next;",
     "    s_cur = next;"),
    ("leaving the catalog keeps the previous subject and its arms",
     "static void enter_apps(void)\n{\n    s_theme_of   = NULL;\n    s_door_slot  = -1;\n    s_doormode   = 0;\n    s_card_sub   = -1;\n    unarm_arms();\n    job_post(job_scan, 0);\n}",
     "static void enter_apps(void)\n{\n}"),
    ("the refused retry gets the menu's words instead of the door's",
     'e == ESP_OK ? "fault cleared - it runs after the reboot" : why);',
     'e == ESP_OK ? "fault cleared - it runs after the reboot" : "not changed");'),
    ("a removal stops saying the card copy survives",
     'e == ESP_OK ? "uninstalled, the card copy stays" : why);',
     'e == ESP_OK ? "uninstalled" : why);'),
    # about_qr_on() grew a phone-page branch since these three pins were
    # written, so the anchors read the guard as it ships. Each mutation still
    # forces out exactly the one reason its name names.
    ("ABOUT shows a blank where the card answer belongs",
     'orb_sd_mounted() ? (orb_sd_card_id()[0] ? orb_sd_card_id() : "mounted")\n                                  : "none");',
     'orb_sd_mounted() ? "mounted" : "");'),
    ("an app's value stops being rendered",
     'const char *v = orb_app_opt_value(s_app, ar);',
     'const char *v = NULL;'),
    # D12's own pins. Each is one way the shell can get its one level of nesting
    # wrong, and each must turn one of the shape checks above red.
    ("a closed group stops hiding its items",
     "    if (drawn_kind(rows, idx) != OPT_ITEM) return false;\n"
     "    return owner_group(rows, idx) != s_group_open;",
     "    return false;"),
    ("an item with no header above it disappears instead of being drawn",
     "    return (owner_group(rows, idx) < 0) ? OPT_ROW : OPT_ITEM;",
     "    return OPT_ITEM;"),
    # "the cursor escapes an open group" retired 2026-11-01: input walks one row per
    # event, so a step off an item lands on the header or the back row before the
    # clamp in menu_view_apply_input can bind. The walk vectors above pin the
    # behaviour; no input reaches the clamp, so no mutant of it can be caught.
    ("the shell steals the header press back from the app",
     '    if (note) { strlcpy(s_note, note, sizeof s_note); repaint(); return; }\n    orb_app_opt_sel(s_app, ar);',
     '    if (note) { strlcpy(s_note, note, sizeof s_note); repaint(); return; }\n    if (drawn_kind(rows, ar) == OPT_GROUP) { s_group_open = ar; repaint(); return; }\n    orb_app_opt_sel(s_app, ar);'),
    ("items lose the indent that says they are inside a header",
     'snprintf(out, outsz, "%s%s", k == OPT_ITEM ? "  " : "",',
     'snprintf(out, outsz, "%s%s", "",'),
    # The table's own agreements, new to P5.2: where the old switch could drift
    # from the row that used it, these are one initializer each — and each of
    # these mutations says the old switch was right to fear.
    ("back from the app page loses its row in the dynamic run",
     ".act = act_app, .open = open_app, .ordinal = ord_app,",
     ".act = act_app, .open = open_app,"),
    ("the app page is left with its app armed",
     ".leave = leave_app, .back_to = PG_TOP, .back_cur = 0, .edit = edit_app },",
     ".back_to = PG_TOP, .back_cur = 0, .edit = edit_app },"),
    # Item 3: the menu's "where was I". Each is one way the restore can rot into a
    # lie while every pre-restore check stays green.
    ("item 3: disarming stops storing where the owner was",
     "    if (!armed && s_armed && pos_restorable((int)(s_pg - s_pages)))\n"
     "        pos_save((int)(s_pg - s_pages), s_cur);",
     "    if (0 && s_armed && pos_restorable((int)(s_pg - s_pages)))\n"
     "        pos_save((int)(s_pg - s_pages), s_cur);"),
    ("item 3: a stored row is restored with no clamp onto the live list",
     "        cursor_fit(page_rows());",
     "        ;"),
    ("item 3: the app page becomes restorable onto a pointer that may be gone",
     "                      | (1u << PG_ABOUT) | (1u << PG_UNITS);",
     "                      | (1u << PG_ABOUT) | (1u << PG_UNITS)\n"
     "                      | (1u << PG_APP);"),
    ("item 3: re-arming ignores the stored page and always opens at the top",
     "        s_pg  = P(s_pos_pg);",
     "        s_pg  = P(PG_TOP);"),
    ("the top page's last row stops being exit",
     ".act = act_top, .back_to = MENU_GO_EXIT },",
     ".act = act_top, .back_to = MENU_GO_NONE },"),
    # docs/knob-edit-plan.md: the knob edit mode, one guard each.
    ("the timeout edit opens on a value other than the one in force",
     "    e->v = (int32_t)((s + 30u) / 60u);",
     "    e->v = (int32_t)((s + 30u) / 6u);"),
    ("a press on a knob-edited row runs its press instead",
     "    if (edit_begin(s_cur)) return;      /* a knob-edited row: the press enters the edit */",
     "    (void)edit_begin;"),
    ("the edit's save forgets the value",
     "        s_edit.e.commit(s_edit.row, s_edit.e.v);",
     "        s_edit.e.commit(s_edit.row, 0);"),
    ("a hold during an edit leaves the menu instead of cancelling",
     "    if (s_edit.on) { edit_end(); repaint(); return true; }",
     "    if (0) { edit_end(); repaint(); return true; }"),
    ("an edit outlives the page it was made on",
     "    edit_end();                          /* an edit never outlives its page */",
     "    (void)0;"),
    ("an edit outlives the disarm",
     "    if (!armed) edit_end();",
     "    (void)0;"),
    ("a turn in the edit moves the cursor too",
     "    if (s_edit.on) { edit_input(delta, pressed); return; }",
     "    if (s_edit.on && pressed) { edit_input(delta, pressed); return; }"),
    ("the edit turns the value the wrong way",
     "knob_col_step(delta) * n, step, &s_edit.e.r);",
     "-knob_col_step(delta) * n, step, &s_edit.e.r);"),
    ("the edit ignores the turn's speed",
     "knob_speed_step(&s_edit.sp, n, esp_timer_get_time(), s_edit.e.r.step_max);",
     "1; (void)esp_timer_get_time;"),
    ("the edited row reads the saved value, not the one being set",
     "    if (s_edit.on && s_edit.pg == s_pg && row == s_edit.row) {   /* the value being edited */",
     "    if (0) {"),
    ("an app row the app edits is saved through its press",
     "    orb_app_opt_set(s_app, vis_to_row(orb_app_opt_count(s_app), row), v);",
     "    orb_app_opt_sel(s_app, vis_to_row(orb_app_opt_count(s_app), row));"),
     # BF37 (v192 §7 ruling 6): the major row is one row wearing two states, so the two ways it
     # can lie are the label not following the link and the press not following the label. The
     # walk above reads the row's words before and after the link moves, and one press after.
    ("a worker result paints a list onto the title card",
     "if (!s_armed) {\n        /* Rows are already blank", "if (0) {\n        /* Rows are already blank"),
    # Cross-file: the scan now lives in the clock app. Painting from the posted
    # job is the same regression the menu's own worker used to guard, so it is
    # mutated where the call sits.
    ("the card scan moves back onto the LVGL task",
     "        const int n = orb_theme_scan(out.e, THEME_MAX);",
     "        const int n = orb_theme_scan(out.e, THEME_MAX); lv_label_set_text(NULL, \"x\");",
     CT_C),
    # The DISPLAY submenu. Each of these is a way the two rows can lie about the
    # setting they claim to show, which is exactly the failure nobody notices
    # until the panel dims at the wrong time.
    ("the dim row stops reading the switch it is showing",
     'idle_dim_enabled() ? "on" : "off"', 'true ? "on" : "off"'),
    ("an off-preset timeout reads the nearest preset instead of the truth",
     'snprintf(out, outsz, "%lu s", (unsigned long)cur);',
     'snprintf(out, outsz, "%lu min", (unsigned long)(cur / 60u));'),
    ("D19: the chrome filter flips and lists the shell as an app",
     "if (a && a->kind == ORB_APP_KIND_APP && a->installed) n++;",
     "if (a && a->installed) n++;"),
    # The two facts the ladder exists to keep apart: what the app declared at
    # install, and what the owner has left running. Each pin breaks one of them
    # and only one, so the suite's (n of m) line is what catches it.
    # The press builds the pack through cap_pack(), so the two shifts that
    # decide which app and which cap the worker writes are pinned in the helper
    # the suite lifts and calls directly — and the dispatcher that reaches it
    # is pinned by the press checks above.
    # P5.4's position readout. The rule is a comparison against the window, so
    # each of these is one way it can be wrong at the boundary or wrong in the
    # digits, and each lands on a check that pins the exact header text.
    ("P5.4: the readout counts from zero",
     'snprintf(out, outsz, "%s  %d/%d", page_title(), s_cur + 1, rows);',
     'snprintf(out, outsz, "%s  %d/%d", page_title(), s_cur, rows);'),
    ("P5.4: the total drops the row the cursor stands on",
     'snprintf(out, outsz, "%s  %d/%d", page_title(), s_cur + 1, rows);',
     'snprintf(out, outsz, "%s  %d/%d", page_title(), s_cur + 1, rows - 1);'),
    ("P5.4: a page one row short of scrolling starts counting",
     "    if (rows > rows_on_glass())\n        snprintf(out, outsz, \"%s  %d/%d\"",
     "    if (rows >= rows_on_glass())\n        snprintf(out, outsz, \"%s  %d/%d\""),
    ("P5.4: the scrolled page stops naming its total",
     'snprintf(out, outsz, "%s  %d/%d", page_title(), s_cur + 1, rows);',
     'snprintf(out, outsz, "%s  %d", page_title(), s_cur + 1);'),
    ("P5.4: the header loses the page name and keeps only the count",
     'snprintf(out, outsz, "%s  %d/%d", page_title(), s_cur + 1, rows);',
     'snprintf(out, outsz, "%d/%d", s_cur + 1, rows);'),
    ("P5.4: the painted header bypasses the readout",
     "        title_line(head, sizeof head);\n        dial_text(gl, sizeof gl, head);\n        lv_label_set_text(s_title, gl);",
     "        lv_label_set_text(s_title, page_title());"),
    # The glyph floor, added after the bench read a missing-glyph box in the
    # armed uninstall row. Both halves are pinned: the literal, and the fold
    # that saves a borrowed sentence this file cannot rewrite.
    ("P5.4: an unrenderable codepoint goes back into a dial row",
     'armed_u ? " - press again" : "");',
     'armed_u ? " \u2014 press again" : "");'),
    ("P5.4: the fold loses its em-dash mapping",
     '{ 0x2014, "-"  }, { 0x2015, "-"  }, { 0x2212, "-"  },',
     '{ 0x2015, "-"  }, { 0x2212, "-"  },'),
    # A cancel is two halves of one fact. Each mutant keeps the arm correct and
    # breaks only what the owner can see — the shape the bug shipped in.
    ("P5.3: a detent ends the arm and leaves its prompt on the glass",
     "    unarm_arms();\n    s_cur = next;",
     "    s_uninst_arm = -1;\n    s_cur = next;"),
    ("P5.3: a cancel wipes the status line whatever is on it",
     'if (strstr(s_ui.status, "press uninstall again to confirm") ||\n'
     '        strstr(s_ui.status, "press again to erase the card copy") ||\n'
     '        strstr(s_ui.status, "press again to remove"))\n'
     "        s_ui.status[0] = '\\0';",
     "s_ui.status[0] = '\\0';"),
    # K1-4's two-press rule, one mutant per promise the DEVELOPER row makes. The
    # behavioural walk in the harness kills each: a row that arms on injection,
    # restarts on refusal, or keeps its arm across a detent, a page change or a
    # hold, fails a ck the moment the mutation is compiled in.
    ("K1-4: the developer arm outlives a cursor move",
     "    s_cardrm_arm = -1;\n    dev_disarm();",
     "    s_cardrm_arm = -1;"),
    ("K1-4: the developer arm outlives the page it was armed on",
     "    edit_end();                          /* an edit never outlives its page */\n"
     "    dev_disarm();                        /* K1-4: nor does the developer arm */",
     "    edit_end();                          /* an edit never outlives its page */"),
    ("K1-4: the mode row answers an injected press",
     "    if (!input_router_press_physical()) {       /* an injected press never arms and */",
     "    if (!input_router_press_physical() && false) { /* mutant */"),
    ("K1-4: the confirm forgets the write",
     "    const esp_err_t e = orb_sigstore_set_devmode(!s_dev_on_at_arm);",
     "    const esp_err_t e = ESP_OK; (void)s_dev_on_at_arm;"),
    ("K1-4: a refused write still restarts",
     "        s_dev_err = true;                       /* `could not save; nothing changed` */\n"
     "        repaint();\n"
     "        return;                                 /* and no restart: nothing changed   */",
     "        s_dev_err = true;\n"
     "        repaint();"),
    ("K1-4: the row stops reading the flag it gates on",
     "            const bool on = orb_sigstore_devmode();",
     "            const bool on = false;"),
    # ---- K2-4: each pin below is one promise the pairing card or the paired
    # list makes to the owner, written as the wrong code that breaks only it.
    # The pair's own two-press rule lives in the harness's behaviour checks; these
    # are the pins that say the checks would notice.
    ("k2-4: the third arm's prompt stays on the glass after a cancel",
     '        strstr(s_ui.status, "press again to erase the card copy") ||\n'
     '        strstr(s_ui.status, "press again to remove"))',
     '        strstr(s_ui.status, "press again to erase the card copy"))'),
    ("k2-4: a press on the card is not the yes",
     "if (press) orb_net_pair_answer(true);",
     "if (press) orb_net_pair_answer(false);"),
    ("k2-4: a turn on the card is not the no",
     "else if (delta != 0 || lpress) orb_net_pair_answer(false);",
     "else if (lpress) orb_net_pair_answer(false);"),
    ("k2-4: the card holds the glass after the pairing ends",
     "        s_pair_up = false;\n        s_pair_painted = -1;",
     "        s_pair_painted = -1;"),
    ("k2-4: the card never comes off when the pairing ends",
     "        ESP_LOGI(TAG, \"pairing over — the card comes off the glass\");\n"
     "        input_router_menu_exit();",
     "        ESP_LOGI(TAG, \"pairing over\");"),
    ("k2-4: a second caller inherits the first one's words",
     "    if (s_pair_painted != 0 || strcmp(want_code, s_pair_code) || strcmp(name, s_pair_name)) {",
     "    if (s_pair_painted != 0) {"),
    ("k2-4: the card answers a gesture it did not receive",
     "    if (!orb_net_pair_on_glass(code, name, &kind)) {",
     "    const bool g4ss = orb_net_pair_on_glass(code, name, &kind);\n    if (!g4ss && !press && !lpress && !delta) {"),
    ("k2-4: the removal fires at whoever slid into the armed row",
     "    if (s_paired_arm == row && !strcmp(s_paired_arm_name, name)) {\n"
     "        const bool gone = orb_net_paired_remove_row(row);",
     "    if (s_paired_arm == row) {\n"
     "        const bool gone = orb_net_paired_remove_row(row);"),
    ("k2-4: the paired list names a day the clock has not confirmed",
     '    if (!orb_net_time_synced()) { snprintf(out, outsz, "used (no clock)"); return; }',
     '    if (0) { snprintf(out, outsz, "used (no clock)"); return; }'),
    ("k2-4: an arm outlives the visit that made it",
     "static void enter_paired(void)\n{\n    /* Rows move when the list moves, so an arm carried across a visit is an arm\n"
     "     * on a position, and a position is not a caller. */\n"
     "    s_paired_arm = -1;\n    s_paired_arm_name[0] = '\\0';\n}",
     "static void enter_paired(void)\n{\n}"),
    ("k2-4: the empty list still promises a removal",
     '    return orb_net_paired_count() > 0 ? "rotate: choose   push: remove"\n'
     '                                      : "rotate: read   push: nothing here";',
     '    return "rotate: choose   push: remove";'),
    ("k2-4: an empty list is a blank page",
     "    return (n > 0 ? n : 1) + 1;",
     "    return n + 1;"),
    # k2b-3: the erase card. Every one of these is a way the card can stop being the
    # door the spec made it: a poll it did not own, a promise that outlives the press
    # that spent it, a body that drops the scope, a glyph the face cannot draw. The
    # enum's order and the card's restorability are pinned by the text checks above
    # instead, and cannot ride here: this battery judges the built harness and the
    # lints, not the table's shape.
    ("k2b-3: the QR keeps pointing at an address the orb no longer holds",
     "    const char *page = orb_net_page_url();\n"
     "    snprintf(out, outsz, \"%s\", (page && page[0]) ? page : \"\");",
     "    const char *page = orb_net_page_url();\n"
     "    static char held[48];\n"
     "    if (page && page[0]) snprintf(held, sizeof held, \"%s\", page);\n"
     "    snprintf(out, outsz, \"%s\", held);"),
    ("k2b-3: the erase card answers a poll that asked nothing of it",
     "    if (!orb_net_reset_on_glass(name, &kind)) {",
     "    const bool g4sr = orb_net_reset_on_glass(name, &kind);\n"
     "    if (!g4sr && !press && !lpress && !delta) {"),
    ("k2b-3: the card stays on the glass after the ask is over",
     "        ESP_LOGI(TAG, \"factory reset ask over \u2014 the card comes off the glass\");\n"
     "        input_router_menu_exit();",
     "        ESP_LOGI(TAG, \"factory reset ask over \u2014 the card stays put\");"),
    ("k2b-3: a turn on the erase card is read as a yes",
     "        } else if (delta != 0 || lpress) orb_net_reset_answer(false);",
     "        } else if (delta != 0 || lpress) orb_net_reset_answer(true);"),
    ("k2b-3: the knob keeps answering after the erase is committed",
     "    if (!s_reset_yes) {",
     "    if (1) {"),
    ("k2b-3: the erase card repaints on every poll",
     "    if (s_reset_painted != 0 || strcmp(name, s_reset_name)) {",
     "    if (1) {"),
    ("k2b-3: a second caller inherits the erase card's words",
     "    if (s_reset_painted != 0 || strcmp(name, s_reset_name)) {",
     "    if (s_reset_painted != 0) {"),
    ("k2b-3: the confirmed card keeps the promise it just spent",
     "                s_reset_yes = true;\n                reset_copy_build();",
     "                s_reset_yes = true;"),
    ("k2b-3: the erase body stops saying what the erase leaves alone",
     "\"Wi-Fi, settings, pairings, apps, themes and the card. Press the knob to erase. \"",
     "\"Wi-Fi, settings and pairings. Press the knob to erase. \""),
    ("k2b-3: the erase row asks the face for a glyph it does not carry",
     "             s_reset_yes ? \"erasing...\" : \"press the knob to erase\");",
     "             s_reset_yes ? \"erasing\u2026\" : \"press the knob to erase\");"),
    # I4-2: the confirm card's claim on the GLASS, and the wake every card owes a
    # dimmed dial. Each mutant is one way F4 comes back: the card painted where
    # nobody is looking, the glass kept after the ask, or a dimmed face sitting
    # dark through an ask the owner was never given the chance to see.
    ("i4-2: the confirm card stops taking the glass (F4)",
     "        input_router_home();\n        s_pg  = P(PG_CONFIRM);",
     "        s_pg  = P(PG_CONFIRM);"),
    # F9 (bench 2026-11-20): the home switch's disarm puts the landing back, so a
    # card that only claims its page before the switch paints SETTINGS over itself.
    ("f9: the pairing card's page is not claimed again after the home switch",
     "        s_pg  = P(PG_PAIR);\n        s_cur = 0;\n    }",
     "    }"),
    ("f9: the reset card's page is not claimed again after the home switch",
     "        s_pg  = P(PG_RESET);                     /* the pairing card's F9 re-claim */",
     ""),
    # F10: the confirm title back on a fixed 48 px face, two ways.
    ("f10: the confirm title's face is 48 px whatever the title measures",
     "    return sz.x <= CARD_TITLE_MAX_W ? &lv_font_montserrat_48 : &lv_font_montserrat_28;",
     "    return &lv_font_montserrat_48;"),
    ("f10: the confirm card stops asking the helper for its title face",
     "lv_obj_set_style_text_font(s_title, card_title_font(ct), 0);",
     "lv_obj_set_style_text_font(s_title, &lv_font_montserrat_48, 0);"),
    ("f9: the confirm card's page is not claimed again after the home switch",
     "        s_pg  = P(PG_CONFIRM);\n        s_cur = 0;\n    }",
     "    }"),
    ("i4-2: the confirm card keeps the glass it took",
     "            input_router_menu_exit();",
     ""),
    ("i4-2: the confirm card stops waking a dimmed glass",
     '\n        idle_dim_activity("card");  /* a dimmed glass lights for the ask */',
     ""),
    # wm-3 §3.1/§3.2: the moved card's four load-bearing lines. Each is a fault a
    # future refactor could reach for by accident — a card that wakes nothing, keeps
    # no clock, leaves a door open, or promises a note it never posts.
    ("wm-3: the moved card stops waking a dimmed glass",
     'idle_dim_activity("card");                  /* a dimmed glass lights for the card */',
     ""),
    ("wm-3: the moved card forgets its two minutes",
     'if (now >= s_moved_until)          { moved_down("its two minutes");    return false; }',
     'if (false)                         { moved_down("its two minutes");    return false; }'),
    ("wm-3: the moved card leaves its invite live",
     "    orb_net_invite_glass_cancel();\n    s_moved_url[0]",
     "    s_moved_url[0]"),
    ("wm-3: the paired note is taken and never shown",
     "        orb_link_badge_note(note, MOVED_NOTE_MS);",
     "        (void)note;"),
    ("i4-2: the pairing card stops waking a dimmed glass",
     "    s_pair_up = true;\n    if (!was_up) idle_dim_activity(\"card\");",
     "    s_pair_up = true;"),
    ("i4-2: the reset card stops waking a dimmed glass",
     "    s_reset_up = true;\n    if (!was_up) idle_dim_activity(\"card\");",
     "    s_reset_up = true;"),
    # CONFIG_ORB_LINK_UI (v1.9.15): the switch's own three guards. Each is a
    # shape a future refactor could reach for by accident, and each is visible
    # only to an OFF build — the ON build already carries every row the guard
    # removes. The battery's OFF retry (see run_mutations) is what catches them.
    # ---- v1.9.16 (owner 2026-12-01): the pared-down menu ----
    ("v1.9.16: the DISPLAY row drops off the top menu",
     '    { "DISPLAY",       PG_DISPLAY,   NULL, NULL },\n', ''),
    ("v1.9.16: the Sound row drops off the top menu",
     '    { "SOUND",         MENU_GO_NONE, NULL, MENU_SVC_SOUND },\n', ''),
    ("v1.9.16: the DEVELOPER row leaves the top page",
     '    { "DEVELOPER",     PG_DEV,       NULL, NULL },\n', ''),
    ("v1.9.16: the PAIRING row leaves the top page",
     '    { "PAIRING",       PG_PAIRED,    NULL, NULL },\n', ''),
    ("v1.9.16: ABOUT leaves the bottom of the menu",
     '    { "ABOUT",         PG_ABOUT,     NULL, NULL },\n', ''),
    ("v1.9.16: USB Drive drops below ABOUT",
     '    { "USB DRIVE",     MENU_GO_NONE, NULL, MENU_SVC_USB },\n    /* ABOUT, dead last: the facts and the credits. */\n    { "ABOUT",         PG_ABOUT,     NULL, NULL },\n',
     '    { "ABOUT",         PG_ABOUT,     NULL, NULL },\n    { "USB DRIVE",     MENU_GO_NONE, NULL, MENU_SVC_USB },\n'),
    ("v1.9.16: a service row stands when the registry lists none",
     "        if (s_top[k].svc && !svc_row(s_top[k].svc)) continue;\n", ""),
    ("v1.9.16: a service row opens a page by its press, not its own",
     "        s_pages[PG_APP].open(a);\n        repaint();\n        return;\n    }\n    if (r->act) r->act();",
     "        repaint();\n        return;\n    }\n    if (r->act) r->act();"),
    ("v1.9.16: back from a page lands on the top page's first row",
     "            return i;\n    }\n    return 0;\n}", "            return 0;\n    }\n    return 0;\n}"),
    ("v1.9.16: back from ABOUT loses its ordinal",
     ".hint = hint_about, .ordinal = ord_top, .back_to = PG_TOP, .back_cur = 0 },",
     ".hint = hint_about, .back_to = PG_TOP, .back_cur = 0 },"),
    ("v1.9.16: back from DEVELOPER loses its ordinal",
     ".hint = hint_dev, .act = act_dev, .ordinal = ord_top,",
     ".hint = hint_dev, .act = act_dev,"),
    ("v1.9.16: back from a service page loses its row",
     "static int ord_app(void) { return ord_top(); }", "static int ord_app(void) { return 0; }"),
    ("v1.9.16: the DISPLAY page loses a row",
     "static int rows_display(void) { return DISP_N + 1; }", "static int rows_display(void) { return DISP_N; }"),
    ("v1.9.16: brightness saves through the dim level's job",
     "    job_post(row == DISP_LIT ? job_dim_lit : row == DISP_DIMTO ? job_dim_lvl :",
     "    job_post(row == DISP_LIT ? job_dim_lvl : row == DISP_DIMTO ? job_dim_lit :"),
    ("v1.9.16: rotate apps is not a knob edit",
     "    } else if (row == DISP_ROT) {", "    } else if (0) {"),
    ("v1.9.16: brightness may go black",
     "        e->r = (knob_range_t){ (int32_t)IDLE_DIM_LIT_MIN, 100, false, 5 };",
     "        e->r = (knob_range_t){ 0, 100, false, 5 };"),
    ("v1.9.16: the catalog grows a row past its back row",
     "static int rows_apps(void)   { return perm_rows() + card_rows_n() + 1; }",
     "static int rows_apps(void)   { return perm_rows() + card_rows_n() + 2; }"),
    ("v1.9.16: ABOUT loses its back row",
     "static int rows_about(void)  { return 4 + ABOUT_CREDITS_N + 1; }",
     "static int rows_about(void)  { return 4 + ABOUT_CREDITS_N; }"),
    ("v1.9.16: the QR comes back on ABOUT",
     "    return s_armed && orb_net_ip_str()[0] && s_pg == P(PG_PHONE);",
     "    return s_armed && orb_net_ip_str()[0] && (s_pg == P(PG_PHONE) || s_pg == P(PG_ABOUT));"),
    ("v1.9.16: the QR shows over an unarmed menu",
     "    return s_armed && orb_net_ip_str()[0] && s_pg == P(PG_PHONE);",
     "    return orb_net_ip_str()[0] && s_pg == P(PG_PHONE);"),
    ("v1.9.16: the QR shows with no address to point at",
     "    return s_armed && orb_net_ip_str()[0] && s_pg == P(PG_PHONE);",
     "    return s_armed && s_pg == P(PG_PHONE);"),
    ("v1.9.16: ABOUT stops promising it is read-only",
     'static const char *hint_about(void)  { return "rotate: read   push: nothing here"; }',
     'static const char *hint_about(void)  { return "rotate: choose   push: change"; }'),
    ("v1.9.16: the old layout's saved position is read again",
     '#define MENU_POS_KEY_PG  "pg3"', '#define MENU_POS_KEY_PG  "pg2"'),
    ("v1.9.16: RESTART restarts on one press",
     "    if (!cfm_press(PG_RESTART)) return;\n", ""),
    ("v1.9.16: FACTORY RESET erases on one press",
     "    if (!cfm_press(PG_ERASE)) return;\n", ""),
    ("v1.9.16: an injected press arms and confirms the door pages",
     "    if (!input_router_press_physical()) {          /* an injection never arms, never confirms */",
     "    if (0) {"),
    ("v1.9.16: leaving keeps the door pages' ask up",
     "    if (s_cfm_arm >= 0) ESP_LOGI(TAG, \"%s disarmed: left\", cfm_name(s_cfm_arm));\n    s_cfm_arm = -1;\n}",
     "    if (s_cfm_arm >= 0) ESP_LOGI(TAG, \"%s disarmed: left\", cfm_name(s_cfm_arm));\n}"),
    ("v1.9.16 bench 26: a turn on an armed door page walks the cursor",
     "    if (s_cfm_arm >= 0) { cfm_disarm(\"a turn\"); return; }", "    if (s_cfm_arm >= 0) { cfm_disarm(\"a turn\"); }"),
    ("v1.9.16 bench 26: the arm never runs out",
     "    if (s_cfm_arm >= 0 && now_us - s_cfm_arm_us >= CFM_ARM_US) cfm_disarm",
     "    if (s_cfm_arm >= 0 && now_us - s_cfm_arm_us >= 1000 * CFM_ARM_US) cfm_disarm"),
    ("v1.9.16 bench 25: a hold leaves the preview on the glass",
     "    if (s_edit.on && s_edit.e.restore) {", "    if (0) {"),
    ("v1.9.16 bench 25: a turn shows nothing",
     "    if (s_edit.e.preview) s_edit.e.preview(s_edit.row, s_edit.e.v);\n    repaint();",
     "    repaint();"),
    ("v1.9.16: one door page's ask confirms the other",
     "    if (s_cfm_arm != pg) {                         /* the first press: ask */",
     "    if (s_cfm_arm < 0) {"),
    ("v1.9.16: a refused restart claims to restart",
     "    else s_cfm_err = true;", "    else s_cfm_done = true;"),
    ("v1.9.16: the erase page forgets the card's words",
     ': "Erases everything: Wi-Fi, settings, pairings, apps, themes and the card. Push twice to erase.";',
     ': "Erases everything. Push twice to erase.";'),
    ("v1.9.16: RESTART becomes a page a saved position reopens",
     "    const unsigned ok = (1u << PG_TOP) | (1u << PG_DISPLAY)",
     "    const unsigned ok = (1u << PG_TOP) | (1u << PG_DISPLAY) | (1u << PG_RESTART)"),
]

def run_mutations():
    rc = 0
    for entry in MUTATIONS:
        name, old, new, target = (entry + (MENU_C,))[:4] if len(entry) == 4 else (*entry, MENU_C)
        shipped = open(target).read()
        if shipped.count(old) != 1:
            print("FAIL  mutation %-54r target appears %d times in %s — the pin is stale"
                  % (name, shipped.count(old), os.path.relpath(target, ROOT)))
            rc = 1
            continue
        mutated = shipped.replace(old, new, 1)
        if target == MENU_C:
            ok_c, out_c = build_and_run(assembled(mutated))
            if ok_c and "FAIL" not in out_c:
                # The ON build cannot see this one: what it guards is already
                # there when the switch is on. The OFF build is where a guard's
                # absence bites, so the mutation runs there too — which is also
                # what makes the battery able to kill a dead switch.
                ok_c, out_c = build_and_run(assembled(mutated), link_ui=False)
        else:
            # A cross-file pin cannot be spliced into the menu harness; it is
            # checked by the lints that read that file, which is exactly how the
            # "painting from the worker" class of bug is caught.
            ok_c, out_c = True, ""   # judged by the lints over the mutated file
        # Every check the suite runs must be in this disjunction, or a pin can
        # "survive" simply because the lint that would catch it is not consulted
        # here — which is exactly what repaint_lint did until it was added.
        caught = ((not ok_c) or ("FAIL" in out_c)
                  or bool(threading_lint(mutated))
                  or bool(repaint_lint(mutated))
                  or (target == MENU_C and bool(glyph_lint(mutated)))
                  or bool(worker_lint(shipped,
                                      mutated if target == CT_C else None)))
        if caught:
            first = next((l for l in out_c.splitlines() if l.startswith("FAIL")),
                         (out_c.splitlines() or ["lint"])[0])
            print("ok    mutation %-54r caught: %s" % (name, first[:64]))
        else:
            print("FAIL  mutation %-54r SURVIVED — this check cannot fail" % (name,))
            rc = 1
    return rc


def main():
    if "--mutations" in sys.argv:
        return run_mutations()

    # Two builds of one harness: the switch ON, where the whole suite is today's
    # Link flow, and the switch OFF (the shipped default since v1.9.15), where
    # the same harness runs only the hidden state's block. The check lines name
    # their build; the OFF build's Link-flow checks do not exist to run.
    print("-- CONFIG_ORB_LINK_UI=y --")
    ok, out = build_and_run(assembled(menu_src))
    lines = [l for l in out.splitlines() if l.startswith(("PASS", "FAIL"))]
    for l in lines:
        check(l[5:], l.startswith("PASS"))
    if not lines:
        check("harness compiled and ran", ok, out.strip()[:1500])

    print("-- CONFIG_ORB_LINK_UI=n --")
    ok_n, out_n = build_and_run(assembled(menu_src), link_ui=False)
    lines_n = [l for l in out_n.splitlines() if l.startswith(("PASS", "FAIL"))]
    for l in lines_n:
        check(l[5:], l.startswith("PASS"))
    if not lines_n:
        check("the switch-off harness compiled and ran", ok_n, out_n.strip()[:1500])

    # The switch's own arithmetic is a function the model block names but does
    # not define: TOP_OS_N expands to top_os_n(), and the only honest copy of
    # it is the one that ships. It rides the big s_top lift (the span reaches
    # from the word defines to hint_about, and the definition sits inside it);
    # this says so out loud, so a narrowed span goes red by name rather than as
    # an implicit-declaration compile error nobody asked about.
    _c2, _f2 = lifts(menu_src)
    check("top_os_n() lifts verbatim with the s_top block",
          any("static int top_os_n(void)" in f for f in _f2))

    # v1.9.16 bench (25): the save's job ends the DISPLAY preview, after it writes the level.
    for job, setter in (("job_dim_lit", "idle_dim_set_user_level("), ("job_dim_lvl", "idle_dim_set_dim_level(")):
        m = re.search(r"static void %s\(void \*arg\)\n\{[\s\S]*?\n\}" % job, menu_src)
        body = m.group(0) if m else ""
        check("%s ends the live preview after it writes the level" % job,
              setter in body and "idle_dim_preview(-1)" in body and body.index(setter) < body.index("idle_dim_preview(-1)"))
    bad = threading_lint(menu_src)
    check("no blocking card call shares a function with a widget call",
          not bad, "; ".join(bad))
    rbad = repaint_lint(menu_src)
    check("a landed result cannot paint a list onto the title card",
          not rbad, "; ".join(rbad))
    gbad = glyph_lint(menu_src)
    check("every dial-facing literal is a glyph the shipped face carries",
          not gbad, "; ".join(gbad))
    wbad = worker_lint(menu_src)
    check("the worker task still owns both card calls", not wbad, "; ".join(wbad))
    check("rotate still owns the screen swap (router)",
          "if (!screen_armed(s_current))" in _code_only(router_src))
    check("long-press leaves for the app list (router, §51)",
          re.search(r"if \(lpress\) \{\s*open_switcher\(0\);", router_src) is not None)
    # Item 3 (owner ruling, 2026-10-25) armed the shell on a settled flick; §51 retired
    # the flick, and the list it opens is armed by the switcher itself.
    check("the switcher opens the menu armed on its app list (menu, §51)",
          re.search(r"void menu_view_switcher\(const orb_app_t \*from, int step\)\n\{[\s\S]*?"
                    r"s_armed = true;\s*s_pg = P\(PG_GO\);", menu_src) is not None)
    # And the exit door walks back to the entry the shell was entered from, so a
    # menu exit is not a trip to the landing card. A slug is resolved (a card row
    # can uninstall from inside the menu, and a stale pointer lands on a recycled
    # slot), and an empty memory falls back to the home entry (a boot that landed
    # on the menu has nowhere to walk back to). §61: an empty memory walks to the
    # carousel's first app, and Settings' landing only when no app will start.
    check("the menu exit resolves the remembered slug, then the first app, then home (router)",
          # F5: the resolution moved into input_router_shell_back (an update's park reads it
          # too); the exit sets exactly what it answers.
          re.search(r"void input_router_menu_exit\(void\)\n\{[^}]*?"
                    r"set_screen\(input_router_shell_back\(\), true\);\n\}", router_src) is not None and
          re.search(r"const orb_app_t \*input_router_shell_back\(void\)\n\{\s*"
                    r"const orb_app_t \*back = s_before_shell\[0\] \? orb_app_find_slug\(s_before_shell\) : NULL;"
                    r"\s*if \(!back\) back = first_app\(\);[^\n]*"
                    r"\s*return back \? back : orb_app_home\(\);",
                    router_src) is not None)
    check("a boot lands on the carousel's first app that starts, not where the glass stood (router, §61)",
          re.search(r"const esp_err_t err0 = boot_first\(home\);", router_src) is not None and
          re.search(r"static esp_err_t boot_first\(const orb_app_t \*home\)[\s\S]*?"
                    r"a->kind == ORB_APP_KIND_SHELL\) continue;[\s\S]*?set_screen\(home", router_src) is not None)
    # D12's one exception, in both halves: the entry gets first refusal, and the
    # home path survives underneath it. An entry with nothing open answers false and
    # the hold homes exactly as C8 rules, so a nesting feature that quietly swallowed
    # the escape hatch — or a router that never asks — is a red check here rather
    # than a dial somebody has to unplug.
    check("the router offers the long press to the entry before it homes",
          re.search(r"if \(lpress && orb_app_opt_long\(s_current\)\) \{\s*lpress = false;"
                    r"\s*\}\s*if \(lpress\) \{", router_src) is not None
          and "(*opt_long)(orb_app_t *app)" in open(APP_H).read())
    check("the shell entry wires that hook to the menu",
          re.search(r"\.opt_long\s*=\s*menu_long", app_src) is not None
          and re.search(r"static bool menu_long\(orb_app_t \*app\)\n\{\n[^}]*"
                        r"menu_view_opt_long\(\);", app_src) is not None)
    # Inverted since the registry landed: the router must NOT name a single view
    # any more, and the registry must name all three. The old form of this check
    # required menu_view_screen() to appear in input_router.c, which is precisely
    # the coupling docs/app-platform-plan.md §1 sets out to remove.
    # §43: the only view the registry still names is the menu's; every app's page is
    # the wasm shim's (orb_ui), reached through its one iface.
    check("the registry, not the router, names the views",
          all(n in app_src for n in ("menu_view_screen()", "menu_view_service()",
                                     "orb_wasm_iface"))
          # K2-4's one exception: the pairing gate is not a view's navigation,
          # it is the glass's owner, and the router must name it where it asks —
          # right after the share gate. With that one call spelled out, the
          # rule stands exactly as before: strip it and no view may be named.
          and "menu_view_pair_gate(" in _code_only(router_src)
          # k2b-3: the reset gate is the same kind of thing the pairing gate is — the
          # glass's owner, asked by name at the top of the poll — so the one
          # exception this rule already carries covers both of them.
          and "menu_view_reset_gate(" in _code_only(router_src)
          # wm-3 §3.1: the moved gate is the third of the same three — the glass's
          # owner, asked by name at the top of the poll — so the exception covers it
          # too, and stripping all three still leaves a router that names no view.
          and "menu_view_moved_gate(" in _code_only(router_src)
          and not any(n in _code_only(router_src).replace("menu_view_pair_gate", "")
                      .replace("menu_view_reset_gate", "")
                      .replace("menu_view_moved_gate", "")
                      for n in ("menu_view_", "color_picker_", "clock_view_")))
    # k2-4: and it is asked where the asking belongs — after the share window,
    # which outranks the card, and before anything that could spend the event.
    check("the router asks the pairing gate right after the share gate",
          re.search(r"if \(orb_app_share_gate\(pressed \|\| lpress\)\) return;\s*"
                    r"(?:/\*[\s\S]*?\*/\s*)*if \(menu_view_pair_gate\(phys_delta, phys_pressed, phys_lpress\)\) "
                    r"(?:return;|\{ s_card_held = true; return; \})",   # F21: the gate marks the card
                    router_src) is not None,
          "the pairing gate is not the poll's second owner, or it hears folded synthetic events")
    # wm-3 §3.1: the moved gate is the third in the row and the last of them — news,
    # not a question, so every ask that could be a decision outranks it — and it hears
    # the same three physical values, which is what keeps a reveal or an injected turn
    # from putting a card away the owner never touched (§3.1's "physical press or turn").
    check("the router asks the moved gate last of the three, on the physical numbers",
          re.search(r"if \(menu_view_reset_gate\(phys_delta, phys_pressed, phys_lpress\)\)\s*"
                    r"\{ s_card_held = true; return; \}\s*(?:/\*[\s\S]*?\*/\s*)*"
                    r"if \(menu_view_moved_gate\(phys_delta, phys_pressed, phys_lpress\)\)\s*"
                    r"\{ s_card_held = true; return; \}", router_src) is not None,
          "the moved gate is not the poll's third card gate, or it hears folded synthetic events")
    # The card hears only the physical knob: the values snapshotted before any injected or
    # control event is folded in, so a reveal racing the erasure above cannot be answered remotely.
    check("the pairing card hears only the physical knob",
          re.search(r"const int32_t phys_delta\s*=\s*delta;[\s\S]*?const bool\s+phys_lpress\s*=\s*lpress;"
                    r"[\s\S]*?const int32_t inj = s_inj_delta;", router_src) is not None,
          "the physical snapshot is gone or taken after the synthetic fold")
    # k2b-3: the address the code points at is the orb's IP — the one the phone can
    # both resolve and act on, and the one the pairing a scan starts belongs to. The
    # mDNS accessor is gone from the file, not merely unpreferred: a QR that reaches
    # for a name behind an Android that cannot ask for it is a code that reads as a
    # broken orb. And with no address at all the code must not encode nothing
    # quietly — the guard below is what keeps an empty URL from printing a square.
    _qr = re.search(r"static void qr_url\(char \*out, size_t outsz\)\n\{([\s\S]*?)\n\}",
                    menu_src)
    _qrc = _code_only(_qr.group(1)) if _qr else ""
    check("the QR points at the IP the phone opened, and at nothing else",
          _qr is not None
          and _qrc.find("orb_net_page_url()") >= 0
          and ".local" not in _qrc
          and "orb_mdns_hostname" not in _qrc
          and "orb_net_local" not in _qrc,
          "qr_url no longer answers from orb_net_page_url()")
    check("and no code is built when there is no address to point a phone at",
          re.search(r"static bool qr_build\(void\)\n\{[\s\S]*?if \(!url\[0\]\) \{\s*s_qr_side = 0;\s*return false;",
                    menu_src) is not None,
          "an empty URL reaches the encoder, which prints a square of noise")
    # The share window outranks the card, and the guard is compiled with the
    # window: the harness cannot watch a window that this build leaves out, so
    # the veto is pinned where it is written.
    check("the pairing card gives way to the share window",
          re.search(r"#if CONFIG_ORB_USB_MSC\n(?:[^\n]*\n)*?\s*if \(orb_usb_msc_window_open\(\)\) return false;",
                    menu_src) is not None,
          "the card no longer defers to an open share window")
    # k2b-3: the reset card carries the same veto for the same reason, and a card
    # that defers to the window only when it feels like it is a card that sometimes
    # paints over a frozen glass. Three guards, one per gate (wm-3 §3.1's moved card is
    # the third), and the moved card's sits ABOVE its take of the moved flag: the flag
    # is a once, so a window that swallowed it would lose the card, not just its paint.
    check("all three cards give way to an open share window",
          len(re.findall(r"#if CONFIG_ORB_USB_MSC\n(?:[^\n]*\n)*?\s*if \(orb_usb_msc_window_open\(\)\) return false;",
                         menu_src)) == 3
          and re.search(r"bool menu_view_reset_gate\(int32_t delta, bool press, bool lpress\)\n\{[\s\S]*?"
                        r"#if CONFIG_ORB_USB_MSC[\s\S]*?if \(orb_usb_msc_window_open\(\)\) return false;",
                        menu_src) is not None,
          "a card no longer defers to an open share window")
    check("and the moved card vetoes the window before it spends the moved flag",
          re.search(r"bool menu_view_moved_gate\(int32_t delta, bool press, bool lpress\)\n\{[\s\S]*?"
                    r"#if CONFIG_ORB_USB_MSC[\s\S]*?if \(orb_usb_msc_window_open\(\)\) return false;"
                    r"[\s\S]*?orb_net_wifi_moved_take\(ip\)",
                    menu_src) is not None,
          "the moved card's window veto moved below the take, where a window eats the once-flag")
    check("main.c builds the apps through the registry, not by name",
          "orb_app_init_all()" in open(P("main", "main.c")).read()
          and "stage_init()" not in _code_only(open(P("main", "main.c")).read()))

    # ---- P5.2: the table's shape, read as text --------------------------------
    # The harness above proves the table DRIVES the real dispatcher; these prove
    # it is still one table of the shape the dispatcher trusts, and that the
    # switch model it replaced stays dead. They exist because the whole point of
    # the refactor is that a new page is one entry — these fail the day someone
    # starts a second way to say what a page is.
    tcode = _code_only(menu_src)
    check("the pages are exactly one table",
          len(re.findall(r"s_pages\[PG_N\]\s*=\s*\{", tcode)) == 1)
    entry_ids = re.findall(r"(?m)^\s*\[PG_(\w+)\]\s*=", tcode)
    # P5.3 adds APPS (the catalog), APPACT (a card file's doors) and ABOUT;
    # 2026-11-07 retired PERMS and made CAPS one app's Permissions sub-menu. The
    # list is exact rather than "at least": a page that ships without a table row
    # is a page the dispatcher cannot reach.
    check("the table rows name every page id exactly once",
          sorted(entry_ids) == sorted(["LANDING", "TOP", "APP", "DISPLAY",
                                       "APPS", "APPACT",
                                       "ABOUT", "SHARE", "UNITS", "GO", "PHONE",
                                       "PAIR", "PAIRED", "RESET", "DEV", "LINK",
                                       "MOVED", "RESTART", "ERASE"])
          and len(entry_ids) == 19, ",".join(entry_ids))
    # The ids land after PHONE and before the count, so every page number stored
    # before K2 keeps its meaning (the same rule the retired rows obey).
    enum_ids = re.findall(r"(PG_\w+)[, ]*\n",
                          re.search(r"typedef enum \{[\s\S]*?\} page_t;", tcode).group(0))
    _et = enum_ids[enum_ids.index("PG_PHONE"):-1]
    check("PAIR and PAIRED land after PHONE, before the count",
          _et[:3] == ["PG_PHONE", "PG_PAIR", "PG_PAIRED"] and enum_ids[-1] == "PG_N",
          ",".join(_et))
    # k2b-3: and the reset card lands right after PAIRED — the same reason the two
    # K2 pages have: a page number a device stored before this shipped has to keep
    # meaning the page it meant then. The integration of K1 appends K1's confirm
    # card and DEVELOPER page after it, ahead of only the count.
    # O3 appends STUDIO MODE after DEV, ahead of only the count, for the same reason (BF §3
    # took O1-claim's USB page out from between them: no restorable page sits after DEV).
    # WL appends LINK TO ACCOUNT after STUDIO, ahead of only the count, for the same reason.
    # WM appends the moved card after LINK, ahead of only the count, for the same reason: a page
    # number a device stored before this shipped has to keep meaning the page it meant then.
    # v1.9.16 appends RESTART and ERASE after MOVED, ahead of only the count, for the same reason,
    # and O3's STUDIO keeps its number as a retired id (its page left the dial).
    check("the reset card follows PAIRED, then K1's CONFIRM and DEV, O3's STUDIO (retired), WL's "
          "LINK, WM's MOVED, v1.9.16's RESTART and ERASE, then the count",
          enum_ids[-9:] == ["PG_RESET", "PG_CONFIRM", "PG_DEV", "PG_STUDIO_RETIRED", "PG_LINK",
                            "PG_MOVED", "PG_RESTART", "PG_ERASE", "PG_N"]
          and enum_ids[-10] == "PG_PAIRED" and "PG_USB" not in enum_ids,
          ",".join(enum_ids[-10:]))
    check("the retired STUDIO MODE page keeps its number and nothing else",
          "PG_STUDIO_RETIRED" not in tcode[tcode.index("s_pages[PG_N] = {"):]
          and "1u << PG_STUDIO" not in tcode)
    # A stored position into a card is a cursor into an ask that ended while the orb
    # was off the shelf, so neither card may be restored into.
    check("neither card is a page a stored position can restore into",
          "1u << PG_PAIR" not in tcode and "1u << PG_RESET" not in tcode
          and "1u << PG_MOVED" not in tcode)
    check("neither door page is one a stored position can restore into",
          "1u << PG_RESTART" not in tcode and "1u << PG_ERASE" not in tcode)
    # The copy IS the feature: k2b-design §3.3 wrote it, and an owner's rewording
    # Since v1.9.16 (owner, bench 27) the scope is everything: apps, themes and the card too.
    # The two sentences are wrapped across adjacent literals, which is one string to
    # the compiler, so the seam comes out before the sentence is looked for.
    _flat = re.sub(r'"\s*\n\s*"', '', menu_src)
    check("the reset card's words are the design's words, ellipsis included",
          menu_src.count('asks to erase this orb: ') == 1
          and 'asks to erase' in _flat and 'Apps stay' not in _flat
          and "Wi-Fi, settings, pairings, apps, themes and the card. Press the knob to erase. "
              "Turn it to cancel." in _flat
          and "Erasing. The orb restarts as a new orb in a moment." in _flat
          and '"press the knob to erase"' in menu_src
          and '"erasing..."' in menu_src
          # The face has no U+2026, so the design's ellipsis is written as the three
          # dots the fold would have produced: same glass, no box in the row.
          and '"erasing…"' not in menu_src)
    # The retired page keeps its number, so a stored menu position keeps its
    # meaning, and is neither a page nor restorable; CAPS needs a selected app,
    # which a stored page id cannot re-derive.
    check("the retired permission list keeps its number and nothing else",
          re.search(r"PG_TO_RETIRED,[^\n]*\n[^\n]*\n[^\n]*\n\s*PG_PERMS,[^\n]*\n\s*PG_CAPS_RETIRED,", tcode)
          is not None
          and "PG_PERMS" not in tcode[tcode.index("s_pages[PG_N] = {"):]
          and "PG_CAPS" not in tcode[tcode.index("s_pages[PG_N] = {"):]
          and "1u << PG_PERMS" not in tcode and "1u << PG_CAPS" not in tcode)
    # docs/knob-edit-plan.md: the timeout presets' id stays in the enum, so a stored
    # menu position keeps its page numbers, and is neither a page nor restorable.
    check("the retired timeout page keeps its number and nothing else",
          re.search(r"PG_DISPLAY,[^\n]*\n\s*PG_TO_RETIRED,", tcode) is not None
          and "PG_TO_RETIRED" not in tcode[tcode.index("s_pages[PG_N] = {"):]
          and "1u << PG_TO_RETIRED" not in tcode)
    _tparts = re.split(r"\[PG_(\w+)\]\s*=\s*\{",
                       tcode[tcode.index("s_pages[PG_N] = {") + len("s_pages[PG_N] = {"):])
    entries = dict(zip(_tparts[1::2], _tparts[2::2]))
    def entry(pg):
        body = entries.get(pg, "")
        return body[:body.find("},")]
    # The card is the pairing card's shape for the pairing card's reasons, and the
    # one thing that must not ride along is a press hook: a row that could navigate
    # is a second answer to a question the knob already owns.
    check("the reset card is a page with no press hook and no parent to walk back to",
          re.search(r"\.rows = rows_reset\b.*\.label = label_reset\b.*"
                    r"\.title = title_reset\b.*\.hint = hint_reset\b", entry("RESET"), re.S) is not None
          and ".act" not in entry("RESET")
          and ".back_to = MENU_GO_NONE" in entry("RESET")
          and ".back_cur = 0" in entry("RESET"),
          "PG_RESET is not a card in the pairing card's shape")
    check("every page that can show rows says its count, its labels and its header",
          all(".rows" in entry(p) and ".label" in entry(p) and ".title" in entry(p)
              for p in entry_ids if p != "LANDING")
          and ".rows" not in entry("LANDING"))
    # APPACT joins the two that needed one in P5.2: its parent is APPS, whose
    # rows move when an app is uninstalled, so back has to be computed too.
    # v1.9.16: and every page the top page opens finds its row through ord_top, because the
    # rows the owner's order interleaves with the service tier move with the build.
    _top_children = ("DISPLAY", "APPS", "UNITS", "PAIRED", "ABOUT", "DEV", "RESTART", "ERASE")
    check("the ordinal answers where the parent's list moves: APPS's, and the top page's",
          all((".ordinal" in entry(p)) == (p in ("APP", "APPACT") + _top_children)
              for p in entry_ids)
          and all(".ordinal = ord_top" in entry(p) for p in _top_children)
          and ".ordinal = ord_app" in entry("APP"))
    check("a leaving app page says how to leave it",
          ".leave = leave_app" in entry("APP"))
    check("back lands on the sub-table row the page was opened from, found by what it opens",
          all(".back_to = PG_TOP" in entry(p) for p in _top_children)
          and re.search(r"static int ord_top\(void\)\n\{[\s\S]*?r->to == pg[\s\S]*?\n\}", tcode) is not None)
    # k2-4: the pairing card and the paired list, as table entries. The card is
    # the share card's shape — no press hook, so no navigation; the gate answers
    # its press. The list carries its own count, label and door, and lands back
    # on the top row it sits in.
    check("the pairing card is a reachable page in the share card's shape",
          re.search(r"\.rows = rows_pair\b.*\.title = title_pair\b.*"
                    r"\.hint = hint_pair\b", entry("PAIR"), re.S) is not None
          and ".act" not in entry("PAIR"),
          "PG_PAIR is not a title card with no press hook")
    check("the paired list is wired to its own count, label and door",
          re.search(r"\.rows = rows_paired\b.*\.label = label_paired\b.*"
                    r"\.act = act_paired\b", entry("PAIRED"), re.S) is not None
          and ".enter = enter_paired" in entry("PAIRED")
          and ".back_cur = 0" in entry("PAIRED"),
          "PG_PAIRED is not wired the way the pages with state are")
    check("the top page's last row is exit", ".back_to = MENU_GO_EXIT" in entry("TOP"))
    top_rows = re.search(r"menu_row_t s_top\[\] = \{([\s\S]*?)\n\};", menu_src)
    # WL's row names its label from the words file; resolve such a macro to its text. BF37's
    # major row names its unlinked label from a macro the menu file itself mirrors from the
    # words file, so that file resolves too.
    _words = dict(re.findall(r'#define (ORB_\w+)\s+"([^"]*)"', open(P("main", "net", "orb_claim_words.h")).read()))
    _words.update(dict(re.findall(r'#define (ORB_\w+)\s+"([^"]*)"', menu_src)))
    labels = [q or _words.get(m, m) for q, m in re.findall(r'\{\s*(?:"([^"]+)"|(ORB_\w+)),', top_rows.group(1))] if top_rows else []
    # The order IS the glass: the owner walks this sequence. v1.9.16 (owner 2026-12-01): what
    # someone sets or changes at the orb without a phone nearby, in his order, the service
    # tier's two rows placed by slug among the OS's own, ABOUT dead last. Every page it opens
    # finds its way back through ord_top, so no back_cur literal follows this order.
    _svc = re.findall(r'\{\s*"([^"]+)",\s*(\w+),\s*(\w+),\s*(\w+)\s*\}', top_rows.group(1)) if top_rows else []
    check("the top rows are DISPLAY, SOUND, APPS, UNITS, PAIRING, DEVELOPER, RESTART, FACTORY RESET, USB DRIVE, ABOUT",
          labels == ["DISPLAY", "SOUND", "APPS", "UNITS", "PAIRING", "DEVELOPER", "RESTART",
                     "FACTORY RESET", "USB DRIVE", "ABOUT"],
          ",".join(labels))
    check("Sound and USB Drive are the service tier's rows, by the shipped slugs",
          [(l, svc) for (l, _to, _a, svc) in _svc if svc != "NULL"] ==
          [("SOUND", "MENU_SVC_SOUND"), ("USB DRIVE", "MENU_SVC_USB")]
          and '#define MENU_SVC_SOUND "sound"' in menu_src and '#define MENU_SVC_USB   "usb-files"' in menu_src
          and '.slug      = "sound"' in open(P("main", "audio", "orb_sound_menu.c")).read()
          and '.slug      = "usb-files"' in open(P("main", "usb", "orb_usb_msc.c")).read())
    check("no top row is a Studio Mode, link or permissions door any more",
          "act_link_major" not in tcode and "PG_STUDIO," not in tcode and "PG_LINK," not in top_rows.group(1)
          and "rows_caps" not in tcode)
    # BF37's words and icon slots: the two labels the row wears are the words file's, byte for
    # byte (the same drift rule step 5 built for orb.link.studio-on-15), and the icon slot
    # macros name the committed cards, which is all the plumbing may say before the art round.
    _wtxt = json.loads(open(P("main", "net", "words.en.json")).read())
    for _m, _k in (("ORB_MENU_W_LINK_ACCOUNT", "orb.link.row-account"),
                   ("ORB_MENU_W_STUDIO_MODE", "orb.link.row-studio")):
        # v1.9.16: the leave and reach words left the dial with the STUDIO MODE page; the reach
        # family is the phone page's now (host_settings_page_test.py reads it there).
        _mir = re.search(r'#define %s\s+"((?:[^"\\]|\\.)*)"' % _m, menu_src)
        ck_ = _mir and _mir.group(1) == _wtxt.get(_k, {}).get("text")
        check("words: %s mirrors %s byte for byte" % (_m, _k), bool(ck_),
              "" if ck_ else "%r != %r" % (_mir and _mir.group(1), _wtxt.get(_k, {}).get("text")))
    # wake 2b §2.4: the family's shape, and the face's charset rule for the whole file.
    # v1.9.16: the reach family moved with the switch to the phone page, the site's words byte
    # for byte (wake 2b §2.4), and the dial-only leave words went with the STUDIO MODE page.
    _reach_keys = sorted(k for k in _wtxt if "reach-" in k and k.startswith(("orb.link.", "orb.settings.reach")))
    check("words: the reach family is the page's four keys, and no dial copy is left",
          _reach_keys == ["orb.settings.reach-nocover", "orb.settings.reach-now", "orb.settings.reach-off",
                          "orb.settings.reach-sleep"]
          and "orb.link.row-studio-leave" not in _wtxt and "orb.link.studio-leave-row" not in _wtxt,
          repr(_reach_keys))
    check("words: the four are the site's sentences",
          [_wtxt[k]["text"] for k in ("orb.settings.reach-now", "orb.settings.reach-sleep",
                                      "orb.settings.reach-off", "orb.settings.reach-nocover")] ==
          ["reachable remotely: on - reachable now", "reachable remotely: on - asleep",
           "reachable remotely: off", "reachable remotely: not covered by your plan"])
    _reach_txt = "".join(_wtxt[k]["text"] for k in _reach_keys)
    check("words: no em dash in any reach word (the face draws 0x20-0x7E, degree, bullet)",
          "—" not in _reach_txt)
    _rw = re.search(r"static const char \*studio_reach_word\(orb_reach_display_t d\)\n\{[\s\S]*?\n\}",
                    open(P("main", "net", "orb_net.c"), encoding="utf-8").read())
    _names = set(re.findall(r"ORB_REACH_DISPLAY_[A-Z]+", open(P("main", "net", "orb_reach.h"), encoding="utf-8").read()))
    check("display: the studio door's reach word names every state of orb_reach.h's enum and only those",
          _rw is not None and set(re.findall(r"ORB_REACH_DISPLAY_[A-Z]+", _rw.group(0))) == _names,
          "%s != %s" % (sorted(set(re.findall(r"ORB_REACH_DISPLAY_[A-Z]+", _rw.group(0)))) if _rw else None, sorted(_names)))
    check("the row's two words are in the words file with the exact copy ruling 6 gave",
          _wtxt.get("orb.link.row-account", {}).get("text") == "Link to account"
          and _wtxt.get("orb.link.row-studio", {}).get("text") == "Studio Mode")
    check("the pill's word is still step 5's entry, reused not reworded",
          _wtxt.get("orb.link.studio-on-15", {}).get("text")
          == "Studio Mode is on for 15 minutes; send a design now")
    # v1.9.16: the major row's icon slots went with the row; no line of the menu names the art.
    _cmt = re.sub(r"/\*[\s\S]*?\*/", "", menu_src)
    check("the major row's icon slots went with it", "orb_ui_icon" not in _cmt)
    # K1-4: DEVELOPER is the last row of the OS run, after APPS, and its page
    # says its own parent row. It is deliberately absent from pos_restorable:
    # the page it would restore to arms on a value a restart owns.
    check("DEVELOPER lands back on its own top row and presses through its gate",
          ".ordinal = ord_top" in entry("DEV") and ".back_to = PG_TOP" in entry("DEV")
          and ".act = act_dev" in entry("DEV") and ".hint = hint_dev" in entry("DEV")
          and ".rows = rows_dev" in entry("DEV") and ".label = label_dev" in entry("DEV"))
    # k2-4: PAIRED took the row above ABOUT, the door to who can write; ABOUT
    # keeps its inertness — no act hook means no press can do anything.
    check("the three sub-pages land back on their own top rows",
          all(".ordinal = ord_top" in entry(p) for p in ("APPS", "ABOUT", "PAIRED")))
    check("ABOUT has no press hook at all", ".act" not in entry("ABOUT"))
    check("UNITS lands back on its own top row and edits by knob",
          ".ordinal = ord_top" in entry("UNITS") and ".edit = edit_units" in entry("UNITS"))
    check("the door page reaches the machine through the two owner doors",
          ".open" not in entry("APPACT") and ".open = open_app" in entry("APP")
          and "orb_app_clear_faults" in tcode and "orb_app_uninstall" in tcode
          and "orb_app_activate" not in tcode)
    # Structural half of the two-press rule; the behavioural half is the check
    # in the harness that presses the uninstall row twice, and once either side
    # of a detent. The arm used to be cleared by four hand-written assignments,
    # and the cursor move's among them cleared ONLY the arm — which is how a
    # cancel left its own confirmation on the glass (bench, orb-B 2026-10-24).
    # One helper now clears the arm and its line together, so a cancel that
    # forgets the second half cannot be written by accident.
    check("both removal arms are owned by the one helper (D38)",
          # the declaration's initializer and the helper's own clear: two each,
          # or a site went back to disarming by hand and left its line behind.
          # D38 grew the uninstall's single arm into a pair — uninstall and
          # remove-from-card — and the helper takes both and both prompts.
          tcode.count("s_uninst_arm = -1") == 2
          and tcode.count("s_cardrm_arm = -1") == 2
          # three cancels call the helper: leaving the catalog, the firing press,
          # and the cursor move. Miss the one in apply_input and a detent leaves
          # an arm live; miss its line and the glass still says press again.
          # four: leaving the catalog, the two firing presses (D38's pair), and
          # the cursor move. Miss the one in apply_input and a detent leaves an
          # arm live; miss its line and the glass still says press again. The
          # five (2026-11-07) is leaving an app's own page, which carries the
          # doors now; the sixth (K1-4) is the hold's own leaving in
          # menu_view_opt_long, so a long press disarms every arm the menu owns
          # before it is out the door — the developer row's included.
          and tcode.count("unarm_arms();") == 6
          and tcode.count("s_uninst_arm != door_subject()") == 1
          and tcode.count("s_uninst_arm == door_subject()") == 1
          and tcode.count("s_cardrm_arm != door_subject()") == 1
          and tcode.count("s_cardrm_arm == door_subject()") == 1)
    # BF37 (v192 §7, ruling 6): the major door is also a carousel card beside Phone, its art and
    # its press following the link — the committed drawn cards, never a placeholder.
    strip_src = open(os.path.join(ROOT, "main", "display", "orb_strip.c")).read()
    check("the carousel's Link card draws Studio Mode when linked and Link to account when not",
          "orb_ui_icon_studio_z" in strip_src and "orb_ui_icon_link_z" in strip_src
          and "orb_studio_linked()" in strip_src
          and "kind = IT_LINK" in strip_src)
    check("the Link card opens LINK TO ACCOUNT unlinked and the studio window linked",
          re.search(r"IT_LINK && !s_link_linked\)\s*\{\s*input_router_open_link\(\);", strip_src) is not None
          and re.search(r"IT_LINK\)\s*\{.*?orb_studio_start\(true\)", strip_src, re.S) is not None
          and "s_pg = P(PG_LINK);" in menu_src)
    check("the switch model stays dead",
          "top_item_t" not in menu_src and re.search(r"\bs_page\b", menu_src) is None
          and not re.search(r"\bcase PG_", tcode))


    print("all host checks pass" if not FAILS else "%d FAILED" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

