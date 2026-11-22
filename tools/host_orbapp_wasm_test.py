#!/usr/bin/env python3
"""host_orbapp_wasm_test.py — the sentinel for the wasm3 code tier's load gate (P7.2).

The engine (m3_Parse/Load/Call) cannot run off the board, so this suite does what
host_orbapp_install_test.py does for install_decide: lift the PURE decision that says
whether a module may run at all, and pin it with hand-authored header words rather
than a real .wasm. The pure decision is orb_wasm_plan() in main/app/orb_app_wasm.c:
given a slot header the reader already accepted, it answers load-or-refuse and the
exact D27 memory cap to arm. A guest that cannot fit the bound never reaches the
engine, exactly as D27 promises, so this is the last toolchain-free gate.

THE PURE DECISION. orb_wasm_plan is lifted verbatim (dying by name if it moves) and
recompiled with host gcc -Werror against the SHIPPED orbapp_hdr_t (orb_app_manifest.h).
Its code_size / wasm_mem_max fields are set directly per vector — the honest input,
since plan() reads only those words.

THE ENTRY VOCABULARY. The suite lifts the export-name table (s_entries) and pins, via
the COMPILED table, that exactly one export (orb_tick) is required and the name set is
fixed and ordered. A rename, a dropped required flag, or a made-up hook turns a row
red here, not on the dial.

THE DEVICE HALF. The m3 calls cannot run here, so their ORDER is pinned by a
structural lint over the shipped text: the ceiling is armed before LoadModule, links
attach AFTER Load (m3_bind.c refuses to link an unloaded module — a bench-caught P7.2
ordering bug), the raw-fn signatures carry m3's results(params) notation (the bench
refused the first import-bearing module over the dump-style underscore spelling), the
PSRAM image copy precedes Parse, and the trap path bills C2 —
orb_svc_note_fault at the report, and the engine released only once the broker's
second-strike flag lands (P7.3). The seam lints cover the upload identity tuple too:
D20 made the code region the app's payload, so a code-only re-upload is a different
app, and the bench proved the pre-P7 tuple silently kept the old bytes. Reordering or
dropping any of those is a lint failure here.

Run:      python3 tools/host_orbapp_wasm_test.py
Mutants:  python3 tools/host_orbapp_wasm_test.py --mutations
Exit 0 = every vector matched (and, with --mutations, every mutant caught).
"""
import os
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WASM_C = os.path.join(ROOT, "main", "app", "orb_app_wasm.c")
INSTALL_C = os.path.join(ROOT, "main", "app", "orb_app_install.c")
MAIN_C = os.path.join(ROOT, "main", "main.c")
WASM_H = os.path.join(ROOT, "main", "app", "orb_app_wasm.h")
MANIFEST_H = os.path.join(ROOT, "main", "app", "orb_app_manifest.h")
NL = "\n"


def read(p):
    if not os.path.exists(p):
        sys.exit("missing " + p + " — the lifts below have no fallback")
    return open(p, encoding="utf-8").read()


def lift(text, pattern, where):
    m = re.search(pattern, text, re.S)
    if not m:
        sys.exit("could not lift %r from %s — did the code move? Dying here is the "
                 "point: an empty lift would keep this suite green while testing "
                 "nothing." % (pattern[:60], where))
    return m.group(0)


src = read(WASM_C)
hdr = read(WASM_H)
F_PLAN = lift(src, r"orb_wasm_plan_t orb_wasm_plan\(const orbapp_hdr_t \*h\)\s*\{[\s\S]*?\n\}", WASM_C)
F_ENTRY_ENUM = lift(src, r"enum \{\s*W_INIT = 0,[\s\S]*?W_COUNT\s*\};", WASM_C)
F_ENTRY_STRUCT = lift(src, r"typedef struct \{\s*\n\s*const char \*export_name;[\s\S]*?\} wasm_entry_t;", WASM_C)
F_ENTRIES = lift(src, r"static const wasm_entry_t s_entries\[W_COUNT\] = \{[\s\S]*?\n\};", WASM_C)
F_PLANSTRUCT = lift(hdr, r"typedef struct \{\s*\n\s*bool\s+load;[\s\S]*?\} orb_wasm_plan_t;", WASM_H)
F_MEMMAX = lift(hdr, r"#ifndef ORB_WASM_MEM_MAX\s*\n#define ORB_WASM_MEM_MAX[^\n]*\n#endif\n", WASM_H)


SHIM_ESP_ERR = "#pragma once\ntypedef int esp_err_t;\n"

# ---- the harness -------------------------------------------------------------
# Two modes.
#   plan    : reads a vector file (u32 n, then per case code_size, wasm_mem_max),
#             builds an orbapp_hdr_t, runs orb_wasm_plan, prints per line
#             "<i> <load 0/1> <mem_cap> <hex why>".
#   entries : prints the lifted s_entries table, one row per line as
#             "<index> <required 0/1> <name>", pinning the vocabulary by the
#             compiled table rather than a Python copy.
HARNESS_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_app_manifest.h"   /* orbapp_hdr_t */

@MEMMAX@
@PLANSTRUCT@
@PLAN@

@ENTRYENUM@
@ENTRYSTRUCT@
@ENTRIES@

static FILE *F;
static uint32_t rd32(void) { uint32_t v; if (fread(&v, 4, 1, F) != 1) exit(2); return v; }
static void puthex0(const char *s)
{
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) printf("%02x", *p);
}

int main(int argc, char **argv)
{
    if (argc < 3) return 2;
    if (strcmp(argv[1], "entries") == 0) {
        for (int i = 0; i < W_COUNT; i++)
            printf("%d %d %s\n", i, s_entries[i].required ? 1 : 0,
                   s_entries[i].export_name);
        return 0;
    }
    F = fopen(argv[2], "rb");
    if (!F) return 2;
    const uint32_t n = rd32();
    for (uint32_t i = 0; i < n; i++) {
        orbapp_hdr_t h; memset(&h, 0, sizeof h);
        h.code_size    = rd32();
        h.wasm_mem_max = rd32();
        orb_wasm_plan_t p = orb_wasm_plan(&h);
        printf("%u %d %u ", i, (int)p.load, (unsigned)(p.load ? p.mem_cap : 0));
        puthex0(p.why ? p.why : "");
        printf("\n");
    }
    fclose(F);
    return 0;
}
"""


def compile_harness(tmp, mutate=None):
    """Build the lifted plan + entry table against the shipped headers. `mutate`
    is (kind, fn); kind "plan" rewrites the lifted orb_wasm_plan text, kind
    "entries" rewrites the lifted s_entries text. Each mutation must turn a vector
    or a table row red — an uncaught mutant means the vectors do not pin what they
    claim."""
    shim = os.path.join(tmp, "shim")
    os.makedirs(shim, exist_ok=True)
    open(os.path.join(shim, "esp_err.h"), "w").write(SHIM_ESP_ERR)
    open(os.path.join(tmp, "orb_app_manifest.h"), "w").write(read(MANIFEST_H))
    plan, entries = F_PLAN, F_ENTRIES
    if mutate:
        kind, fn = mutate
        if kind == "plan":
            plan = fn(plan)
        else:
            entries = fn(entries)
    harness = (HARNESS_C
               .replace("@MEMMAX@", F_MEMMAX)
               .replace("@PLANSTRUCT@", F_PLANSTRUCT)
               .replace("@PLAN@", plan)
               .replace("@ENTRYENUM@", F_ENTRY_ENUM)
               .replace("@ENTRYSTRUCT@", F_ENTRY_STRUCT)
               .replace("@ENTRIES@", entries))
    hac = os.path.join(tmp, "harness.c")
    open(hac, "w").write(harness)
    binp = os.path.join(tmp, "harness")
    cc = subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra",
                         "-Wno-unused-function", "-Werror",
                         "-I", tmp, "-I", os.path.join(ROOT, "main"),
                         "-I", os.path.join(ROOT, "main", "assets"),
                         "-I", os.path.join(ROOT, "main", "art"),
                         "-I", os.path.join(ROOT, "assets"),
                         "-I", shim, "-o", binp, hac],
                        capture_output=True, text=True)
    if cc.returncode:
        raise SystemExit("harness build failed:" + NL + cc.stderr[-3000:])
    return binp


# ---- the vectors -------------------------------------------------------------
# A case is (name, code_size, wasm_mem_max, expect_load, expect_cap, expect_why).
# expect_why is the exact refusal sentence (hex on the wire) or "" for a load.
# ORB_WASM_MEM_MAX is the shipped ceiling, restated here as the number vectors push
# past — the suite and the device must refuse the SAME word.
MEM_MAX = 128 * 1024
NO_CODE = "the app names the wasm tier but carries no code \u2014 re-export it".encode().hex()
TOO_MUCH = "the app asks for more memory than this dial can give it".encode().hex()


def vecs_plan():
    return [
        # Honest module: code present, positive bound at or under the ceiling.
        ("load 64 KB under the ceiling",   4096, 65536,     True,  65536,      ""),
        ("load the exact ceiling",         4096, MEM_MAX,   True,  MEM_MAX,    ""),
        ("load the smallest bound",           1,     1,     True,      1,      ""),
        ("load one under the ceiling",        1, MEM_MAX-1, True, MEM_MAX-1,   ""),
        # Zero code: the code gate fires first, before the memory gate is read.
        ("refuse empty code",                 0,  1024,    False,     0,  NO_CODE),
        ("refuse empty code, zero bound",     0,     0,    False,     0,  NO_CODE),
        # Zero bound allocates nothing; D27 consent must be positive.
        ("refuse zero bound",              1024,     0,    False,     0, TOO_MUCH),
        # Over the ceiling: exactly one past, and far past.
        ("refuse one over the ceiling",    1024, MEM_MAX+1, False, 0, TOO_MUCH),
        ("refuse 4 GiB over",              1024, 0xFFFFFFFF, False, 0, TOO_MUCH),
        # Code refusal outranks memory: with neither, the CODE sentence prints. A
        # reordering that lifted the memory check first would print TOO_MUCH here.
        ("code refusal outranks memory",      0, MEM_MAX+1, False, 0, NO_CODE),
    ]


def pack_plan(cases):
    out = bytearray(struct.pack("<I", len(cases)))
    for (_n, code, mem, _l, _c, _w) in cases:
        out += struct.pack("<II", code, mem)
    return bytes(out)


def run_plan(binp, cases, cases_file):
    open(cases_file, "wb").write(pack_plan(cases))
    r = subprocess.run([binp, "plan", cases_file], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("plan harness rc=%d\n%s%s" % (r.returncode, r.stdout, r.stderr))
    lines = r.stdout.strip().split("\n")
    assert len(lines) == len(cases), "harness printed %d lines, expected %d" % (
        len(lines), len(cases))
    fails = []
    for (name, _c, _m, want_load, want_cap, want_why), line in zip(cases, lines):
        _i, got_load, got_cap, got_why = line.split(" ", 3)
        ok = (int(got_load) == int(bool(want_load))
              and int(got_cap) == (want_cap if want_load else 0)
              and got_why == want_why)
        if not ok:
            fails.append("  %s: got load=%s cap=%s why=%s ; want load=%d cap=%d why=%s" % (
                name, got_load, got_cap, got_why,
                int(want_load), want_cap if want_load else 0, want_why or "(empty)"))
    return fails


# The vocabulary the device half and the guest both depend on: (index, required, name).
# Only orb_init is required (§43): a module that never builds itself is not an app;
# every other hook — the beat included — is optional, as its compiled twin may be NULL.
# apps/sdk/orb.h lists the same names for the app's author. The orb_opt_* hooks are gone
# (§57): an app's options page is the OS's, rendered from its manifest's settings schema.
EXPECT_ENTRIES = [
    (0, 1, "orb_init"),
    (1, 0, "orb_activate"),
    (2, 0, "orb_tick"),
    (3, 0, "orb_suspend"),
    (4, 0, "orb_resume"),
    (5, 0, "orb_input"),
    (6, 0, "orb_service"),
    (7, 0, "orb_show"),
    (8, 0, "orb_set_armed"),
    (9, 0, "orb_push"),
]


def run_entries(binp):
    r = subprocess.run([binp, "entries", "-"], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("entries harness rc=%d\n%s%s" % (r.returncode, r.stdout, r.stderr))
    rows = []
    for line in r.stdout.strip().split("\n"):
        i, req, name = line.split(" ", 2)
        rows.append((int(i), int(req), name))
    if rows != EXPECT_ENTRIES:
        return ["  s_entries drifted from the pinned vocabulary:\n    got  %r\n    want %r"
                % (rows, EXPECT_ENTRIES)]
    return []


# ---- the device-half lint ----------------------------------------------------
# The m3 calls cannot run off the board, so their ORDER — the load facts D27 depends
# on — is pinned by a structural read of the shipped orb_app_wasm.c text. Reordering
# any of these is a failure here, not a crash on the dial.
def lint(text):
    fails = []

    def pos(pat, label):
        m = re.search(pat, text, re.S)
        if not m:
            fails.append("  device lint: %s is gone from orb_app_wasm.c" % label)
            return -1
        return m.start()

    def order(a, b, whya, whyb, why):
        pa, pb = pos(a, whya), pos(b, whyb)
        if pa >= 0 and pb >= 0 and not (pa < pb):
            fails.append("  device lint: %s must come before %s (%s)" % (whya, whyb, why))

    # D27: arm the memory ceiling before LoadModule instantiates memory.
    order(r"m3_SetResourceLimit\([^;]*c_m3Limit_MemoryBytes[^;]*\)",
          r"m3_LoadModule\s*\(",
          "SetResourceLimit(MemoryBytes)", "LoadModule",
          "arm the ceiling before the module can allocate past the owner's consent")
    # Links attach after the CALL to Load: m3_LinkRawFunction throws moduleNotLinked
    # on a module whose runtime pointer is still NULL (bench, 2026-10-21).
    order(r"m3_LoadModule\s*\(", r"=\s*bind_imports\s*\(",
          "LoadModule", "bind_imports", "m3 refuses to link an unloaded module")
    # The image is copied to owned PSRAM (m3 keeps a pointer) before the parse.
    order(r"memcpy\s*\(\s*s->code", r"m3_ParseModule\s*\(",
          "PSRAM image copy", "ParseModule",
          "the code bytes the runtime keeps outlive the caller's buffer")
    # A trap bills C2: the trap path calls orb_svc_note_fault with the built reason.
    if not re.search(r"orb_svc_note_fault\s*\(\s*s->app\s*,\s*why\s*\)", text):
        fails.append("  device lint: the trap path does not bill orb_svc_note_fault — "
                     "D27's trapping-module rule is unbuilt")
    # Raw-fn signatures are written in m3's results(params) notation. The module-dump
    # underscore spelling throws in SignatureToFuncType (m3_bind.c has no case for
    # '_'): the bench refused the first import-bearing module over it, 2026-10-21.
    if not re.search(r"\{\s*\"orb\",\s*\"now\",\s*\"i\(ii\)\"", text):
        fails.append("  device lint: the orb.now binding is not in m3's results(params) "
                     "notation — the underscore form throws return-count-overflow")
    order(r"trapped in", r"orb_svc_note_fault\s*\(",
          "trap report", "orb_svc_note_fault",
          "the fault is billed where the trap is reported, in one place")
    # The strike cap is honoured live: release happens only once the broker says the
    # row is faulted, so a single trap keeps the app running and two end it.
    # §43.4: the time budget. The strong m3_Yield answers the overrun trap, and the
    # deadline is armed before the guest's stack call and stopped after it.
    if not re.search(r"M3Result m3_Yield\(void\)\s*\{\s*return s_overrun \? s_overrun_trap : m3Err_none;", text):
        fails.append("  device lint: m3_Yield no longer answers the overrun trap — a spinning "
                     "app freezes the dial")
    # The call-site arm, spelled with its guard: budget_fire re-arms the same timer for
    # an I/O slip (orb_io_window.h), and that re-arm is not the call's own deadline.
    order(r"if \(s_budget\) esp_timer_start_once\(s_budget", r"xstack_run\(xcall_fn, NULL\)",
          "budget armed", "the guest call", "the deadline must run while the guest does")
    order(r"xstack_run\(xcall_fn, NULL\)", r"esp_timer_stop\(s_budget\)",
          "the guest call", "budget stopped", "a finished call must not trip the next one")
    # The stack switch fills the guest stack once, at allocation. ESP-IDF's own switch
    # refilled all 64 KB of it on every call with interrupts off, ~1.8 ms a call and
    # three quarters of what the guests cost the display task (2026-11-04).
    m = re.search(r"static void xstack_run\([^)]*\)\s*\{(.*?)\n\}", text, re.S)
    if not m:
        fails.append("  device lint: xstack_run is gone — the guest stack switch moved")
    elif "memset" in m.group(1) or "esp_execute_shared_stack_function" in text.split("static void xstack_run", 1)[1]:
        fails.append("  device lint: the guest stack is refilled per call again — 64 KB of PSRAM "
                     "with interrupts off on every guest entry")
    # F26: the engine's compile runs on the guest stack, never on its caller's. wasm3
    # compiles each export where it is resolved, recursing once per nested block; on
    # main's 6 KB the clock-art clock's orb_tick (43 deep) overran into the heap and the
    # next flash read hung the boot. Every engine entry that parses, loads or compiles
    # lives in xload_fn, the one function orb_wasm_load hands to engine_run.
    xl = re.search(r"static void xload_fn\(void\)\s*\{(.*?)\n\}", text, re.S)
    if not xl:
        fails.append("  device lint: xload_fn is gone — the load no longer has a guest-stack half")
    else:
        code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        body = re.sub(r"/\*.*?\*/", "", xl.group(1), flags=re.S)
        for call in ("m3_ParseModule", "m3_LoadModule", "m3_FindFunction", "m3_CompileModule",
                     "m3_GetTableFunction", "m3_FindFunctionIn"):
            n_all = len(re.findall(r"\b%s\s*\(" % call, code))
            n_in = len(re.findall(r"\b%s\s*\(" % call, body))
            if n_all != n_in:
                fails.append("  device lint: %s is called outside xload_fn (%d of %d) — it "
                             "compiles on whatever stack calls it" % (call, n_all - n_in, n_all))
        if not re.search(r"fr\s*&&\s*fr\s*!=\s*m3Err_functionLookupFailed\s*\)\s*\{\s*"
                         r"job->stage\s*=\s*XL_EXPORT_BROKEN", body):
            fails.append("  device lint: an export that will not compile no longer refuses "
                         "the module — an app past the nesting bound would load without it")
    ld = re.search(r"esp_err_t orb_wasm_load\(int slot[^)]*\)\s*\{(.*?)\n\}", text, re.S)
    if not ld or not re.search(r"=\s*engine_run\(\s*xload_fn\s*,", ld.group(1)):
        fails.append("  device lint: orb_wasm_load does not hand its engine half to "
                     "engine_run(xload_fn, ...) — the compile is back on the caller's stack")
    er = re.search(r"static const char \*engine_run\([^)]*\)\s*\{(.*?)\n\}", text, re.S)
    if not er or "xstack_run(fn, arg);" not in er.group(1):
        fails.append("  device lint: engine_run does not switch onto the guest stack")
    # "Already on it" is a question about this task: a load on the worker while the LVGL
    # task is inside a guest call must wait for the lock, not compile on its own stack.
    if not re.search(r"static bool on_xstack\(void\)\s*\{\s*return s_xowner != NULL && "
                     r"s_xowner == xTaskGetCurrentTaskHandle\(\);", text):
        fails.append("  device lint: on_xstack no longer asks about the calling task")
    order(r"xSemaphoreTake\(s_xlock", r"s_xowner = xTaskGetCurrentTaskHandle\(\)",
          "the guest-stack lock", "the owner set",
          "only the lock holder may say it is on the guest stack")
    order(r"s_xowner = NULL;", r"xSemaphoreGive\(s_xlock\)",
          "the owner cleared", "the lock given",
          "the next holder must not inherit the last one's claim")
    order(r"orb_svc_faulted\s*\(", r"orb_wasm_unload\s*\(",
          "orb_svc_faulted check", "orb_wasm_unload",
          "the engine is released only at the second strike, not the first")
    return fails


# ---- the boot rung, run -------------------------------------------------------
# orb_app_install_apply_code lifted from the install text it is handed (so the seam
# mutants reach it), compiled against stubs that keep the real signatures, and run
# over three code rows: healthy, faulted, healthy. The faulted row must never reach
# wasm_row_load; both healthy ones must, once each.
APPLY_CODE_RE = r"void orb_app_install_apply_code\(void\)\n\{.*?\n\}\n"

BOOT_RUNG_C = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
typedef int esp_err_t;
#define ESP_OK 0
typedef struct { int unused; } esp_partition_t;
enum { ORB_BEHAVIOUR_WASM = 2 };
#define ORB_APP_BASE 1
typedef struct {
    const char *slug;
    bool installed, failed;
    int behaviour_kind;
    bool faulted;      /* the stub's orb_svc_faulted answer */
    int loads;         /* how many times the rung handed this row to the engine */
} orb_app_t;
#define ESP_LOGW(tag, ...) ((void)(tag))
static const char *TAG = "boot-rung";
static esp_partition_t s_part;
static orb_app_t s_rows[4];
static const esp_partition_t *apps_partition(void) { return &s_part; }
size_t orb_app_rows(void) { return 4; }
const orb_app_t *orb_app_row(size_t i) { return i < 4 ? &s_rows[i] : NULL; }
bool orb_svc_faulted(const orb_app_t *a) { return a->faulted; }
void orb_svc_note_refused(const orb_app_t *a, const char *why) { (void)a; (void)why; }
/* F26: the reset record's stamp. A load the stamp does not name is one whose death the
 * next boot would bill to nobody, and the boot after it would die the same way. */
static const orb_app_t *g_stamp;
static int g_unstamped;
void orb_svc_boot_stamp(const orb_app_t *a) { g_stamp = a; }
static esp_err_t wasm_row_load(const esp_partition_t *p, orb_app_t *row, char *why, size_t whysz)
{
    (void)p; (void)why; (void)whysz;
    if (g_stamp != row) g_unstamped++;
    row->loads++;
    return ESP_OK;
}
void orb_app_install_apply_code(void);
@APPLY@
int main(void)
{
    s_rows[1] = (orb_app_t){ "healthy",  true, false, ORB_BEHAVIOUR_WASM, false, 0 };
    s_rows[2] = (orb_app_t){ "faulted",  true, false, ORB_BEHAVIOUR_WASM, true,  0 };
    s_rows[3] = (orb_app_t){ "healthy2", true, false, ORB_BEHAVIOUR_WASM, false, 0 };
    orb_app_install_apply_code();
    for (int i = 1; i < 4; i++) printf("%s %d\n", s_rows[i].slug, s_rows[i].loads);
    printf("unstamped %d\n", g_unstamped);
    printf("left_stamped %d\n", g_stamp != NULL);
    return 0;
}
"""


def boot_rung_check(inst):
    m = re.search(APPLY_CODE_RE, inst, re.S)
    if not m:
        return ["  seam lint: orb_app_install_apply_code is gone from orb_app_install.c"]
    tmp = tempfile.mkdtemp(prefix="bootrung")
    c = os.path.join(tmp, "rung.c")
    open(c, "w").write(BOOT_RUNG_C.replace("@APPLY@", m.group(0)))
    binp = os.path.join(tmp, "rung")
    cc = subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                         "-o", binp, c], capture_output=True, text=True)
    if cc.returncode:
        return ["  seam boot rung: the lifted orb_app_install_apply_code would not build "
                "against its stubs:" + NL + cc.stderr[-1500:]]
    r = subprocess.run([binp], capture_output=True, text=True)
    loads = dict(l.split() for l in r.stdout.split(NL) if l.strip())
    fails = []
    if loads.get("faulted") != "0":
        fails.append("  seam boot rung: a C2-quarantined code row was loaded at boot "
                     "(%s loads) — it must stay cold" % loads.get("faulted"))
    for ok_row in ("healthy", "healthy2"):
        if loads.get(ok_row) != "1":
            fails.append("  seam boot rung: healthy code row %s was loaded %s times, want 1"
                         % (ok_row, loads.get(ok_row)))
    # F26: each load runs under the reset record's stamp for its own row, and the rung
    # leaves no stamp behind it (a later crash would be billed to the last app loaded).
    if loads.get("unstamped") != "0":
        fails.append("  seam boot rung: %s code row load(s) ran without the boot stamp naming "
                     "the row — a load that ends the boot would end every boot after it"
                     % loads.get("unstamped"))
    if loads.get("left_stamped") != "0":
        fails.append("  seam boot rung: the rung left a row stamped after its load — the next "
                     "crash anywhere in the boot would be billed to it")
    return fails


# ---- the P7.4 seam lint ------------------------------------------------------
# orb_wasm_load has no caller a board could forget: the load rung in
# orb_app_install.c is the engine's ONLY door besides the enable door, and both
# must verify before handing bytes over and bind only after the engine takes them.
# main.c's rung ORDER is pinned too: applying code before the enable words would
# load disabled apps at full D27 cost, and after init_all would build a dial where
# every code app failed its init.
def lint_seam(inst, mn):
    fails = []

    def pos(pat, label, text):
        m = re.search(pat, text, re.S)
        if not m:
            fails.append("  seam lint: %s is gone" % label)
            return -1
        return m.start()

    def order(a, b, whya, whyb, why, text):
        pa, pb = pos(a, whya, text), pos(b, whyb, text)
        if pa >= 0 and pb >= 0 and not (pa < pb):
            fails.append("  seam lint: %s must come before %s (%s)" % (whya, whyb, why))

    # The read-back CRC guards the engine: the compare sits in the reject guard
    # that gates the load, not merely somewhere before it.
    if not re.search(r"if \(e == ESP_OK && esp_rom_crc32_le\(0, buf, "
                     r"h\.code_size\) != h\.code_crc\)[\s\S]{0,200}?orb_wasm_load\(slot", inst):
        fails.append("  seam lint: the code read-back CRC does not guard the engine — "
                     "orb_wasm_load must run only after the compare rejects a rotted slot")
    # The row is bound only once the engine took the module.
    order(r"orb_wasm_load\(slot", r"orb_wasm_bind_app\(slot",
          "orb_wasm_load", "orb_wasm_bind_app",
          "the row pointer only ever names a live instance", inst)
    # The boot rung skips C2-quarantined rows: a failed app must not hold its memory.
    # Read inside the rung's own body: the file has other orb_svc_faulted(row) calls
    # ahead of it, and one of those satisfied a file-wide order with the skip deleted.
    rung = re.search(APPLY_CODE_RE, inst, re.S)
    order(r"orb_svc_faulted\(row\)", r"wasm_row_load\(p,",
          "orb_svc_faulted skip", "wasm_row_load",
          "quarantined code apps stay cold", rung.group(0) if rung else "")
    # F26: the load runs under the stamp naming its row, cleared right after.
    order(r"orb_svc_boot_stamp\(row\);", r"wasm_row_load\(p,",
          "the boot stamp", "wasm_row_load",
          "a load that ends the boot must be billed to its app", rung.group(0) if rung else "")
    order(r"wasm_row_load\(p,", r"orb_svc_boot_stamp\(NULL\);",
          "wasm_row_load", "the stamp cleared",
          "a later death must not be billed to the last app loaded", rung.group(0) if rung else "")
    # And in behaviour: the rung itself, run over a faulted row between two healthy ones.
    fails += boot_rung_check(inst)
    # F26: the boot guard watches the stamps from before apply_code to after init_all
    # (the card tier's builds run app code too), and while an app is stamped the
    # watchdog panics and main is on its list.
    order(r"orb_svc_boot_watch\(boot_guard\);", r"orb_app_install_apply_code\s*\(\s*\)\s*;",
          "the boot guard registered", "apply_code",
          "a wedged load must end in a reset the next boot can bill", mn)
    order(r"ESP_ERROR_CHECK\(orb_app_init_all\(\)\);", r"orb_svc_boot_watch\(NULL\);",
          "orb_app_init_all", "the boot guard unregistered",
          "the builds run app code too", mn)
    if not re.search(r"\.trigger_panic\s*=\s*guard,", mn):
        fails.append("  seam lint: the boot guard does not panic while armed — a wedged rung "
                     "prints every 5 s forever, the F26 hang")
    if not re.search(r"if \(on\) \{\s*if \(esp_task_wdt_reconfigure\(&c\) != ESP_OK \|\| "
                     r"esp_task_wdt_add\(NULL\) != ESP_OK\)", mn):
        fails.append("  seam lint: arming the boot guard does not put main on the watchdog's list — "
                     "a load that blocks without starving CPU 0 would never trip it")
    # main.c's ladder: the broker's words (grants, faults), then code, then init. There
    # is no enable rung (§43.3); a code app installed live reboots into its module.
    order(r"orb_svc_init\s*\(\s*\)",
          r"orb_app_install_apply_code\s*\(\s*\)\s*;",
          "orb_svc_init", "apply_code",
          "quarantined code apps never pay their D27 memory at boot", mn)
    order(r"orb_app_install_apply_code\s*\(\s*\)\s*;",
          r"orb_app_init_all\s*\(\s*\)",
          "apply_code", "orb_app_init_all",
          "the wasm init answers OK only for a module this rung already loaded", mn)
    # The upload dup gate prices the code region: D20 made the module the app's
    # payload, so a re-upload that changed only the code is a new app, not the
    # "unchanged" quiet-accept — the bench watched a serial-numbered overwrite
    # silently keep the old bytes until the tuple grew the code pair, 2026-10-21.
    if not re.search(r"geom_crc == h\.geom_crc &&\s*oh\.code_crc == h\.code_crc &&\s*"
                     r"oh\.code_size == h\.code_size &&", inst):
        fails.append("  seam lint: the upload identity tuple ignores the code region — "
                     "two files whose modules differ must never read as unchanged")
    return fails


# ---- mutations ---------------------------------------------------------------
# (name, kind, rewrite). kind picks which lifted text is rewritten; each must turn at
# least one vector (plan) or table row (entries) red. An uncaught mutant means the
# vectors do not pin what they claim.
class StaleAnchor(Exception):
    """A mutation's anchor no longer matches the text it rewrites. Not a SystemExit
    on purpose: the plan/entries loop counts a harness that will not compile as a
    catch, and a stale anchor plants no defect at all, so it must fail the run."""


def _sub(old, new):
    def fn(t):
        if old not in t:
            raise StaleAnchor("mutation anchor absent — code moved: %r" % old[:60])
        return t.replace(old, new, 1)
    return fn


def _rex(pat, repl):
    def fn(t):
        out, n = re.subn(pat, repl, t, count=1)
        if n != 1:
            raise StaleAnchor("mutation regex matched nothing — code moved: %r" % pat)
        return out
    return fn


MUTATIONS = [
    # plan: drop the zero-code guard — the "carries no code" vectors would load.
    ("drop zero-code guard", "plan", _sub("if (h->code_size == 0) {", "if (0) {")),
    # plan: accept a zero bound — the module could allocate nothing and never runs.
    ("accept zero bound", "plan", _sub("h->wasm_mem_max == 0 ||", "0 ||")),
    # plan: read the ceiling as unlimited — the over-ceiling vectors would load.
    ("ignore the ceiling", "plan", _sub("h->wasm_mem_max > ORB_WASM_MEM_MAX", "0")),
    # plan: pass a bogus cap — a legal load now reports the wrong bound.
    ("wrong cap", "plan", _sub("p.mem_cap = h->wasm_mem_max;", "p.mem_cap = 1;")),
    # entries: init stops being required — a module that never builds would load.
    ("init not required", "entries", _rex(r'("orb_init",\s*)true', r'\1false')),
    # entries: an export is renamed — the guest contract drifts silently.
    ("rename tick", "entries", _rex(r'"orb_tick"', '"orb_frame"')),
    # entries: a second required export appears — an optional hook turns mandatory.
    ("activate required", "entries", _rex(r'("orb_activate",\s*)false', r'\1true')),
    # lint: the trap path stops billing C2 (D27's trapping-module rule goes unbuilt).
    ("drop note_fault", "lint", _sub("orb_svc_note_fault(s->app, why);", ";")),
    # lint: the engine is released on the FIRST trap, not at the second strike.
    ("unload without the faulted gate", "lint",
     _sub("if (s->app && orb_svc_faulted(s->app)) {", "if (s->app) {")),
    # lint: the fault is billed before the trap is reported (the seam moves, the
    # report no longer proves a bill happened at it).
    ("bill before report", "lint",
     _sub("snprintf(why, sizeof why, \"wasm trapped in %s\", s_entries[entry].export_name);",
          "orb_svc_note_fault(s->app, why); snprintf(why, sizeof why, \"wasm %s\", "
          "s_entries[entry].export_name);")),
    # lint: links attach before the module is in the runtime — the exact shape the
    # bench caught (m3_bind.c:134, 2026-10-21): the loader must never go back to it.
    ("link before the runtime holds the module", "lint",
     _rex(r"(    r = m3_LoadModule\(s->rt, s->mod\);[^\n]*\n    if \(r\) \{[^\n]*\})\n\n"
          r"(    /\* Link AFTER Load[\s\S]*?\*/\n    job->stage = XL_BIND;\n"
          r"    M3Result br = bind_imports\(s->mod\);)",
          r"\2\n\n\1")),
    # F26 lint: the load runs its engine half in place — the compile is back on main's
    # 6 KB at boot, the exact overrun Bronze hung on.
    ("load compiles on the caller's stack", "lint",
     _sub("const char *nostack = engine_run(xload_fn, &job);",
          "s_xarg = &job; xload_fn(); const char *nostack = NULL;")),
    # F26 lint: engine_run forgets to switch stacks.
    ("engine_run stays on its own stack", "lint",
     _rex(r"(static const char \*engine_run\([^)]*\)\s*\{[\s\S]*?)xstack_run\(fn, arg\);",
          r"\1s_xarg = arg; fn();")),
    # F26 lint: a FindFunction outside the guest-stack half (a lookup "just to check").
    ("an export resolved on the caller's stack", "lint",
     _sub("    s->hdr = *hdr;\n    s->code_len = len;",
          "    { IM3Function f0; (void)m3_FindFunction(&f0, s->rt, \"orb_init\"); }\n"
          "    s->hdr = *hdr;\n    s->code_len = len;")),
    # F26 lint: "already on it" asked of the board, not the task.
    ("on_xstack asks the board", "lint",
     _sub("return s_xowner != NULL && s_xowner == xTaskGetCurrentTaskHandle();",
          "return s_xowner != NULL;")),
    # F26 lint: the owner claim outlives the lock.
    ("owner cleared after the lock", "lint",
     _sub("    s_xowner = NULL;\n    xSemaphoreGive(s_xlock);",
          "    xSemaphoreGive(s_xlock);\n    s_xowner = NULL;")),
    # F26 lint: an optional export that will not compile is skipped, not refused.
    ("broken export skipped", "lint",
     _sub("if (fr && fr != m3Err_functionLookupFailed) { job->stage = XL_EXPORT_BROKEN; return; }",
          "")),
    # F26 seam: the rung loads without naming the row in the reset record.
    ("load without the boot stamp", "seam",
     _sub("        orb_svc_boot_stamp(row);\n", "")),
    # F26 seam: the stamp is never cleared after the load.
    ("boot stamp left on", "seam",
     _sub("        orb_svc_boot_stamp(NULL);\n        if (le != ESP_OK) {",
          "        if (le != ESP_OK) {")),
    # F26 seam_main: no boot guard — a wedged rung hangs every boot, as on Bronze.
    ("no boot guard", "seam_main",
     _sub("    orb_svc_boot_watch(boot_guard);      /* F26: each stamped app runs under the guard */\n", "")),
    # F26 seam_main: the guard is armed but only prints, as the watchdog always did.
    ("boot guard never panics", "seam_main",
     _sub(".trigger_panic  = guard,", ".trigger_panic  = false,")),
    # F26 seam_main: the guard goes off before the builds, which run app code too.
    ("boot guard off before init_all", "seam_main",
     _rex(r"(    orb_app_install_apply_code\(\);\n)(    ESP_ERROR_CHECK\(orb_app_init_all\(\)\);\n)"
          r"    orb_svc_boot_watch\(NULL\);\n", r"\1    orb_svc_boot_watch(NULL);\n\2")),
    # F26 seam_main: main never joins the guard's list.
    ("main not watched", "seam_main",
     _sub("esp_task_wdt_add(NULL) != ESP_OK", "0")),
    # seam: the read-back becomes a size nod instead of a CRC — a rotted slot would
    # reach the engine, the exact thing verify_slot_geom refuses for geometry.
    ("drop code read-back CRC", "seam",
     _sub("if (e == ESP_OK && esp_rom_crc32_le(0, buf, h.code_size) != h.code_crc) {",
          "if (e == ESP_OK && h.code_size != 0) {")),
    # seam: the row is bound before the engine has taken the module.
    ("bind before load", "seam",
     _rex(r"(e = orb_wasm_load\(slot, &h, buf, h\.code_size\);\s*\n\s*if \(e == ESP_OK\) )"
          r"(orb_wasm_bind_app\(slot, row\);)", r"\2\n        \1")),
    # seam: the boot rung loads a C2-quarantined code app — its memory held hostage.
    ("load despite fault words", "seam",
     _sub("if (orb_svc_faulted(row)) continue;", "/* no quarantine check */")),
    # seam_main: the boot ladder skips the rung — installed code apps never load.
    ("no code rung at boot", "seam_main",
     _sub("orb_app_install_apply_code();", "/* rung skipped */")),
    # seam_main: the rung runs BEFORE the broker's words — a quarantined code app
    # pays its D27 memory, and the fault check reads words not yet loaded.
    ("rung before the broker", "seam_main",
     _rex(r"(    ESP_ERROR_CHECK\(orb_svc_init\(\)\);)",
          r"    orb_app_install_apply_code();\n\1")),
    # lint: m3_Yield stops answering the deadline — a call-free loop runs forever.
    ("yield ignores the deadline", "lint",
     _sub("return s_overrun ? s_overrun_trap : m3Err_none;", "return m3Err_none;")),
    # lint: the deadline is never armed.
    ("budget never armed", "lint",
     _sub("if (s_budget) esp_timer_start_once(s_budget, (uint64_t)s_budget_ms * 1000u);", ";")),
    # lint: the raw-call sig reverts to the module-dump underscore spelling — the
    # bench bug of 2026-10-21: m3_bind.c parses it as returns and refuses the link.
    ("underscore sig notation", "lint",
     _sub("\"orb\", \"now\",           \"i(ii)\"", "\"orb\", \"now\",           \"ii_i\"")),
    # seam: the upload identity tuple drops the code pair again — a code-only
    # re-upload reads as "unchanged" and the old module survives on the card.
    ("tuple ignores the code region", "seam",
     _sub("oh.geom_crc == h.geom_crc && oh.code_crc == h.code_crc &&\n"
          "                oh.code_size == h.code_size &&",
          "oh.geom_crc == h.geom_crc &&")),
]


def run_mutations(tmp):
    caught, missed = 0, []
    for name, kind, fn in MUTATIONS:
        if kind in ("lint", "seam", "seam_main"):
            # A shipped-text rewrite: its lint must go red on the mutant. An
            # absent anchor is a MISS, not a catch: the code moved and the
            # mutant silently stopped mutating anything.
            noted = False
            try:
                if kind == "lint":
                    red = bool(lint(fn(src)))
                else:
                    red = bool(lint_seam(
                        fn(read(INSTALL_C)) if kind == "seam" else read(INSTALL_C),
                        fn(read(MAIN_C)) if kind == "seam_main" else read(MAIN_C)))
            except StaleAnchor as e:
                red, noted = False, True
                missed.append("stale anchor: %s (%s)" % (name, e))
            except SystemExit:
                red, noted = False, True
                missed.append(name + " (anchor moved)")
            if red:
                caught += 1
            elif not noted:
                missed.append(name)
            continue
        try:
            binp = compile_harness(tmp, mutate=(kind, fn))
        except StaleAnchor as e:
            missed.append("stale anchor: %s (%s)" % (name, e))
            continue
        except SystemExit:
            caught += 1   # a mutation that stops the harness compiling is still caught
            continue
        fails = (run_plan(binp, vecs_plan(), os.path.join(tmp, "v.bin"))
                 if kind == "plan" else run_entries(binp))
        if fails:
            caught += 1
        else:
            missed.append(name)
    return caught, missed


def main():
    mutate = "--mutations" in sys.argv
    fails = []
    with tempfile.TemporaryDirectory() as tmp:
        binp = compile_harness(tmp)
        fails += run_plan(binp, vecs_plan(), os.path.join(tmp, "v.bin"))
        fails += run_entries(binp)
        fails += lint(read(WASM_C))
        fails += lint_seam(read(INSTALL_C), read(MAIN_C))
        app_c = read(os.path.join(ROOT, "main", "app", "orb_app.c"))
        if not re.search(r"\{\s*ORB_BEHAVIOUR_WASM\s*,\s*&orb_wasm_iface\s*\}", app_c):
            fails.append("  device lint: orb_app.c does not register the wasm module")
        if mutate:
            caught, missed = run_mutations(tmp)
            print("%d/%d mutants caught" % (caught, len(MUTATIONS)))
            for m in missed:
                fails.append("  UNCAUGHT MUTANT: %s" % m)
    if fails:
        for f in fails:
            print("FAIL " + f)
        sys.exit(1)
    tail = ""
    if mutate:
        tail = ", all %d mutants caught" % len(MUTATIONS)
    print("all host checks pass (%d plan vectors, %d table rows, %d lint rules%s)" % (
        len(vecs_plan()), len(EXPECT_ENTRIES), 8 + 7 + 13, tail))


if __name__ == "__main__":
    main()
