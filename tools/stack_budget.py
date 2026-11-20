#!/usr/bin/env python3
"""stack_budget.py — no function in the firmware's own code may take a stack frame over the
budget, as the compiler measured it (main/CMakeLists.txt builds main/ with -fstack-usage, so
every .o under build/esp-idf/main has a .su beside it).

Why (2026-11-20): gal7-2 put two 3.5 KB name batches on gal_walk_photos' frame, which came to
11,632 B on the photo worker's 8 KB stack. Every gallery pass ran past the end of that stack
into orbserial's, and Gold crash-looped ~4 s into every boot (InstrFetchProhibited in
orbserial). The host suites compile the same C under ASan and passed: a host thread's stack is
megabytes. The compiler's own count was there all along; this reads it.

  python3 tools/stack_budget.py [BUILD_DIR]    # default: build
  python3 tools/stack_budget.py --self-test

Exit 0 when every frame fits; 1 with one line per offender; 2 when there is nothing to read
(no build, or a build without -fstack-usage — refusing to pass on no evidence).
"""
import glob
import os
import re
import sys
import tempfile

BUDGET = 2048          # bytes: a quarter of the 8 KB worker stacks, half of the 4 KB ones

# Frames already over the budget when it arrived, each pinned at its size so it cannot grow,
# with where it runs. A new entry needs the same: the task, that task's stack, and the reason.
ALLOW = {
    ("orb_gfx.c", "ah_build_row"): (2400, "LVGL task (8 KB, internal): one row of the "
                                          "anti-aliased hand, built once per bake"),
    ("orb_net.c", "h_carousel_post"): (2144, "httpd task: the form body (640 B) and the "
                                             "order list on the frame"),
}

SU_LINE = re.compile(r"^(?P<file>[^:]+):\d+:\d+:(?P<fn>[^\t]+)\t(?P<bytes>\d+)\t(?P<kind>\S+)")


def base_name(fn):
    """gcc suffixes clones: name.constprop.0, name.isra, name$part$0 — the source name is first."""
    return re.split(r"[.$]", fn, maxsplit=1)[0]


def read_su(paths):
    rows = []
    for p in paths:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = SU_LINE.match(line.strip())
                if m:
                    rows.append((os.path.basename(m["file"]), base_name(m["fn"]), m["fn"],
                                 int(m["bytes"]), m["kind"]))
    return rows


def check(rows):
    bad = []
    for src, fn, raw, n, kind in rows:
        cap = ALLOW.get((src, fn), (BUDGET, ""))[0]
        if n > cap or kind.startswith("dynamic"):
            why = "dynamic (alloca or a VLA): no bound at all" if kind.startswith("dynamic") else \
                  "%d B > %d B" % (n, cap)
            bad.append("%s: %s — %s" % (src, raw, why))
    return bad


def self_test():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "x.c.su")
        with open(p, "w") as f:
            f.write("/w/main/gallery/orb_photo.c:3062:13:gal_walk_photos.constprop.isra\t11632\tstatic\n"
                    "/w/main/gfx/orb_gfx.c:1525:13:ah_build_row\t2400\tstatic\n"
                    "/w/main/gfx/orb_gfx.c:1525:13:ah_build_row\t2401\tstatic\n"
                    "/w/main/a.c:1:1:small\t2048\tstatic\n"
                    "/w/main/a.c:2:1:vla\t64\tdynamic,bounded\n")
        bad = check(read_su([p]))
        want = ["gal_walk_photos.constprop.isra — 11632 B > 2048 B", "ah_build_row — 2401 B > 2400 B",
                "vla — dynamic"]
        ok = len(bad) == 3 and all(any(w in b for b in bad) for w in want)
        print("stack_budget self-test:", "ok" if ok else "FAIL %r" % bad)
        return 0 if ok else 1


def main(argv):
    if argv[1:] == ["--self-test"]:
        return self_test()
    build = argv[1] if len(argv) > 1 else "build"
    paths = glob.glob(os.path.join(build, "esp-idf", "main", "**", "*.su"), recursive=True)
    if not paths:
        print("stack_budget: no .su files under %s/esp-idf/main — build the firmware "
              "(main/CMakeLists.txt adds -fstack-usage)" % build)
        return 2
    rows = read_su(paths)
    bad = check(rows)
    for b in bad:
        print("FAIL stack frame %s" % b)
    biggest = max(rows, key=lambda r: r[3]) if rows else None
    if not bad:
        print("ok   stack frames: %d functions in %d files, all within budget (%d B, or their pinned size; largest %s %d B)"
              % (len(rows), len(paths), BUDGET, biggest[2] if biggest else "-", biggest[3] if biggest else 0))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
