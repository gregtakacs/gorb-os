#!/usr/bin/env python3
"""v1.9.8 (Bronze, 2026-11-28): a new build of a FAILED app is not failed.

Two consecutive crashes mark a slot "FAILED until reinstall" (main/app/orb_svc.c), and the
fault words live in NVS per slot. Before v1.9.8 only the APPS page's clear
(orb_app_clear_faults) lifted them, so installing a NEW build of the same slug into its own
slot kept the old build's verdict and the message's promise did not hold.

This suite holds the fix in two halves:

1. THE PURE DECISION. install_new_build() in main/app/orb_app_install.c is lifted verbatim,
   compiled with host gcc -Werror against the shipped manifest header, and driven with
   vectors: every member of the build tuple (geometry, the code pair, the editor, the
   release stamp) that differs is a new build; the identical tuple is not; serial (the
   slot's, kept on reuse) and the caps say nothing about the build; an unknown previous
   build is a new one.
2. THE LADDER. install_ladder() reads the slot's previous build before the copy, and clears
   the slot's faults (orb_svc_clear_faults, and the row's failed/fault_count) only for a
   slug's own slot, only when install_new_build says so, after the header is live and the
   row is in the registry, and before the function returns into the install's reboot.

Run: python3 tools/host_install_faults_test.py   (exit 0 = green, mutants included)
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
INSTALL_C = os.path.join(ROOT, "main", "app", "orb_app_install.c")
INSTALL_H = os.path.join(ROOT, "main", "app", "orb_app_install.h")
MANIFEST_H = os.path.join(ROOT, "main", "app", "orb_app_manifest.h")

fails = []


def check(ok, why):
    print(("ok    " if ok else "FAIL  ") + why)
    if not ok:
        fails.append(why)


def read(p):
    return open(p, encoding="utf-8").read()


def lift(text, pattern, what):
    m = re.search(pattern, text, re.S)
    if not m:
        # Dying here is the point: the old code has no such function, and an empty lift
        # would keep this suite green over the very bug it pins.
        print("FAIL  could not lift %s — the v1.9.8 new-build rule is missing" % what)
        sys.exit(1)
    return m.group(0)


src = read(INSTALL_C)
hdr = read(INSTALL_H)
f_build = lift(hdr, r"typedef struct \{[^}]*\} orbapp_build_t;", "orbapp_build_t")
f_new = lift(src, r"bool install_new_build\(const orbapp_build_t \*was, const orbapp_hdr_t \*h\)\n\{.*?\n\}", "install_new_build")

HARNESS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "orb_app_manifest.h"
@BUILD@
@NEW@
static unsigned long w(const char *s) { return strtoul(s, NULL, 0); }
int main(int argc, char **argv)
{
    /* argv: known geom code size editor version | geom code size editor version serial caps */
    if (argc != 13) return 2;
    orbapp_build_t was; memset(&was, 0, sizeof was);
    was.known = w(argv[1]) != 0;
    was.geom_crc = w(argv[2]); was.code_crc = w(argv[3]); was.code_size = w(argv[4]);
    was.editor_crc = w(argv[5]); snprintf(was.version, sizeof was.version, "%s", argv[6]);
    orbapp_hdr_t h; memset(&h, 0, sizeof h);
    h.geom_crc = w(argv[7]); h.code_crc = w(argv[8]); h.code_size = w(argv[9]);
    h.editor_crc = w(argv[10]); snprintf(h.version, sizeof h.version, "%s", argv[11]);
    h.serial = w(argv[12]); h.caps = 0xffffffffu;
    printf("%d\n", install_new_build(&was, &h) ? 1 : 0);
    printf("%d\n", install_new_build(NULL, &h) ? 1 : 0);
    return 0;
}
"""


def build(tmp, new_text):
    shim = os.path.join(tmp, "shim")
    os.makedirs(os.path.join(shim, "mbedtls"), exist_ok=True)
    open(os.path.join(shim, "esp_err.h"), "w").write("#pragma once\ntypedef int esp_err_t;\n#define ESP_OK 0\n")
    open(os.path.join(shim, "mbedtls", "sha256.h"), "w").write("#pragma once\n")
    open(os.path.join(tmp, "orb_app_manifest.h"), "w").write(read(MANIFEST_H))
    c = os.path.join(tmp, "h.c")
    open(c, "w").write(HARNESS.replace("@BUILD@", f_build).replace("@NEW@", new_text))
    exe = os.path.join(tmp, "h")
    cc = subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Wno-unused-function", "-Werror",
                         "-I", tmp, "-I", os.path.join(ROOT, "main"),
                         "-I", os.path.join(ROOT, "main", "assets"), "-I", os.path.join(ROOT, "main", "art"),
                         "-I", os.path.join(ROOT, "assets"), "-I", shim, "-o", exe, c],
                        capture_output=True, text=True)
    if cc.returncode:
        print("FAIL  harness build:\n" + cc.stderr[-3000:])
        sys.exit(1)
    return exe


BASE = dict(known=1, geom=0x1111, code=0x2222, size=4096, editor=0x3333, ver="v1.9.7")


def vec(exe, was=None, **new):
    a = dict(BASE, **(was or {}))
    n = dict(geom=BASE["geom"], code=BASE["code"], size=BASE["size"], editor=BASE["editor"],
             ver=BASE["ver"], serial=7)
    n.update(new)
    args = [str(a["known"]), hex(a["geom"]), hex(a["code"]), str(a["size"]), hex(a["editor"]), a["ver"],
            hex(n["geom"]), hex(n["code"]), str(n["size"]), hex(n["editor"]), n["ver"], str(n["serial"])]
    out = subprocess.run([exe] + args, capture_output=True, text=True).stdout.split()
    return out


# (name, was overrides, new overrides, expected new-build?)
VECTORS = [
    ("the identical build again keeps its record", None, {}, "0"),
    ("a different serial alone is the same build (serial is the slot's)", None, dict(serial=99), "0"),
    ("a new geometry is a new build", None, dict(geom=0x1112), "1"),
    ("a new code checksum is a new build", None, dict(code=0x2223), "1"),
    ("a new code size is a new build", None, dict(size=4100), "1"),
    ("a new editor region is a new build", None, dict(editor=0x3334), "1"),
    ("a new release stamp is a new build", None, dict(ver="v1.9.8"), "1"),
    ("an unknown previous build is a new build", dict(known=0), {}, "1"),
]


def run_vectors(exe):
    bad = []
    for name, was, new, want in VECTORS:
        out = vec(exe, was, **new)
        if not out or out[0] != want:
            bad.append(name)
        if len(out) < 2 or out[1] != "1":
            bad.append("a NULL previous build is a new build")
    return bad


MUTANTS = [
    ("ignores the editor", lambda t: t.replace("|| was->editor_crc != h->editor_crc", "")),
    ("ignores the version", lambda t: t.replace("||\n           strcmp(was->version, h->version) != 0", "")),
    ("ignores the code checksum", lambda t: t.replace("was->code_crc != h->code_crc ||", "")),
    ("an unknown build is the same", lambda t: t.replace("return true;", "return false;", 1)),
    ("always new", lambda t: re.sub(r"return was->.*?;", "return h != NULL;", t, flags=re.S)),
]


def ladder_lint():
    m = re.search(r"static esp_err_t install_ladder\(.*?\n\}", src, re.S)
    check(m is not None, "install_ladder found")
    if not m:
        return
    body = m.group(0)

    def at(s):
        return body.find(s)

    read_old = at("orbapp_build_t was;")
    copy = at("esp_err_t e = copy_prefix(p, src, h, v.slot, &fw);")
    header = at("if (e == ESP_OK) e = write_slot_header(p, v.slot, raw, &fw);")
    upsert = at("if (orb_app_card_upsert(&row) < 0) {")
    gate = at("if (v.slot == sl.existing_slot && install_new_build(&was, h)) {")
    clear = at("orb_svc_clear_faults(nr) == ESP_OK")
    out = at("\nout:")
    check(read_old >= 0 and copy >= 0 and read_old < copy,
          "the slot's previous build is read before the copy overwrites it")
    check(re.search(r"if \(v\.slot == sl\.existing_slot\) \{\s*const orb_app_t \*old = orb_app_find_slug\(h->slug\);", body) is not None,
          "the previous build is read only for the slug's own slot, from its registry row")
    for f in ("geom_crc", "code_crc", "code_size", "editor_crc"):
        check(re.search(r"was\.%s\s*= old->%s;" % (f, f), body) is not None,
              "the previous build carries the row's %s" % f)
    check("strlcpy(was.version, old->version" in body, "the previous build carries the row's release stamp")
    check(gate >= 0 and header >= 0 and upsert >= 0 and header < gate and upsert < gate,
          "the faults clear only after the header is live and the row is in the registry")
    check(clear > gate >= 0 and out > clear, "the clear is inside the new-build gate, before the ladder returns into its reboot")
    check(re.search(r"orb_svc_clear_faults\(nr\) == ESP_OK\) \{\s*nr->failed = false;\s*nr->fault_count = 0;", body) is not None,
          "the row says not failed once the record is cleared")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        exe = build(tmp, f_new)
        bad = run_vectors(exe)
        for name, _w, _n, _e in VECTORS:
            check(name not in bad, name)
        check("a NULL previous build is a new build" not in bad, "a NULL previous build is a new build")
        for name, fn in MUTANTS:
            mt = fn(f_new)
            if mt == f_new:
                check(False, "mutant %r did not apply (the source moved)" % name)
                continue
            mdir = os.path.join(tmp, "m_" + re.sub(r"\W", "_", name))
            os.makedirs(mdir)
            check(bool(run_vectors(build(mdir, mt))), "mutant caught: %s" % name)
    ladder_lint()
    print("%d FAILURE(S)" % len(fails) if fails else "all green")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
