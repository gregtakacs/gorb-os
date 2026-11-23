#!/usr/bin/env python3
"""The hub's journal rules, mutated (clock-bench-phase1-design §3.6, P1-8a).

Each mutant takes one rule out of journal.go or designs.go — the one-writer jrev check, the
anchor check, the art hash check, a cap, the prototype guard, the strict decode, a save ending
the journal, the save's rev check — in a copy of this package, and runs the journal's Go tests
against it. Every mutant must make them fail. The kit's half of the same rules is mutated by
web/runtime/_selftest/headless-journal.test.js --mutations.

Run:  python3 tools/orb-manager/journal_mutants.py      (needs Go; prints `mutants caught N/N`)
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = "TestJournal|TestSaveClearsTheJournal|TestForgetTakesTheJournal|TestDesignSaveRefusesAnOlderRev"

# name -> (file, the exact text, its replacement); the text must be in the file exactly once
MUTANTS = [
    ("no jrev check (two writers)", "journal.go", "\tif seen != have {\n", "\tif false {\n"),
    ("no anchor check", "journal.go",
     "if entryRev(e) != j.Anchor.Rev || sha256Hex(b) != j.Anchor.DocHash {", "if false {"),
    ("art bytes not checked against their hash", "journal.go",
     "if err != nil || int64(len(b)) != x.Size || sha256Hex(b) != h {", "if err != nil {"),
    ("art named but never held", "journal.go",
     "if fi, err := os.Stat(filepath.Join(dir, journalArtDir, h)); err != nil || fi.Size() != j.Art[h].Size {",
     "if false {"),
    ("no step cap", "journal.go", "if len(j.Steps) > journalMaxSteps {", "if false {"),
    ("no patch cap", "journal.go", "if patch > journalMaxPatchBytes {", "if false {"),
    ("a prototype path allowed", "journal.go",
     'if u == "__proto__" || u == "constructor" || u == "prototype" {', "if false {"),
    ("unknown members accepted", "journal.go", "\tdec.DisallowUnknownFields()\n", "\n"),
    ("a broken chain accepted", "journal.go", "\t\tif st.Before != prev {\n", "\t\tif false {\n"),
    ("a save leaves the journal", "designs.go",
     "if _, err := endJournal(dir, name); err != nil {\n\t\tlog.Printf(\"design save: %q saved, but its journal",
     "if _, err := func() (int64, error) { return 0, nil }(); err != nil {\n\t\tlog.Printf(\"design save: %q saved, but its journal"),
    ("the save's rev check off", "designs.go",
     "e != nil && entryRev(e) != rev {", "e != nil && false && entryRev(e) != rev {"),
]


def run(pkg):
    env = dict(os.environ, GOFLAGS=os.environ.get("GOFLAGS", "-buildvcs=false"))
    r = subprocess.run(["go", "test", "-count=1", "-run", TESTS, "."], cwd=pkg, env=env,
                       capture_output=True, text=True, timeout=900)
    return r.returncode, r.stdout + r.stderr


def main():
    tmp = tempfile.mkdtemp(prefix="journal-mutants-")
    pkg = os.path.join(tmp, "orb-manager")
    try:
        shutil.copytree(HERE, pkg, ignore=shutil.ignore_patterns("bin", "node_modules", ".git"))
        code, out = run(pkg)
        if code != 0:
            print("the unmutated tests fail; nothing to measure:\n" + out[-2000:])
            return 1
        caught = 0
        for name, fname, old, new in MUTANTS:
            path = os.path.join(pkg, fname)
            with open(os.path.join(HERE, fname)) as f:
                src = f.read()
            if src.count(old) != 1:
                print("mutant %-42s anchor found %d times" % (name, src.count(old)))
                continue
            with open(path, "w") as f:
                f.write(src.replace(old, new))
            code, out = run(pkg)
            with open(path, "w") as f:
                f.write(src)
            hit = code != 0
            caught += hit
            first = next((l.strip() for l in out.splitlines() if l.strip().startswith("journal_test.go") or "_test.go:" in l), "")
            print("mutant %-42s %s %s" % (name, "CAUGHT" if hit else "SURVIVED", first[:110] if hit else ""))
        print("mutants caught %d/%d" % (caught, len(MUTANTS)))
        return 0 if caught == len(MUTANTS) else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
