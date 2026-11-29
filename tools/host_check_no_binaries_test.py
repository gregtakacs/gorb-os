#!/usr/bin/env python3
"""host_check_no_binaries_test.py — no built binary in a tracked path (tools/check_no_binaries.py,
docs/specs/release-flow-design.md §5, §10).

Run:  python3 tools/host_check_no_binaries_test.py
Exit 0 = every case ok; the suite stops at the first FAIL.

Each case runs the real guard in a throw-away git repository (the tool copied in, a .gitignore
carrying the release flow's embed rules) and never touches this checkout's history:
  * the working tree: a clean tree passes; a shelf app forced past .gitignore (`git add -f`) is
    refused in §10's words; so are a theme, a firmware bundle and an .elf by name; a container
    renamed to hide it (orbapp and orbtheme magic), an ESP application image under another name,
    and a zip carrying a bundle's images/ are refused by their bytes; an untracked file git would
    add counts; an ignored one and the fixture directories pass; a known exception passes;
  * history: commits before the cutover (their .gitignore has no embed rule) committed built
    files and pass; the cutover commit itself passes; a later commit that forces one in is refused
    by its id, and --unpushed sees it too; a deletion is never refused; --range wants A..B;
  * the wiring: `make check-closed` runs the guard and pre-push runs it with --range/--unpushed;
    this checkout's .gitignore carries the embed rules and dist/; and this tree itself is clean.
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
IGNORE = ("/tools/orb-manager/apps/*.orbapp\n/tools/orb-manager/themes/*.orbtheme\n"
          "/tools/orb-manager/internal/firmware/bundle/orb-firmware.zip\n/dist/\n__pycache__/\n")
N = [0]


def ok(case, cond, detail=""):
    if not cond:
        print("FAIL  %s%s" % (case, (" — " + str(detail)[-800:]) if detail else ""))
        print("      (%d assertions passed before it)" % N[0])
        sys.exit(1)
    N[0] += 1
    print("ok    %s" % case)


def run(cmd, cwd):
    r = subprocess.run(cmd, cwd=cwd, env=GIT_ENV, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


def git(d, *args):
    rc, out = run(["git"] + list(args), d)
    assert rc == 0, out
    return out.strip()


def guard(d, *args):
    return run([sys.executable, "tools/check_no_binaries.py"] + list(args), d)


def passes(case, rc_out, needle=""):
    rc, out = rc_out
    ok(case, rc == 0 and needle in out, "rc %d:\n%s" % (rc, out))


def refused(case, rc_out, needle):
    rc, out = rc_out
    ok(case, rc == 1 and needle in out, "rc %d, wanted %r in:\n%s" % (rc, needle, out))


def put(d, rel, data):
    p = os.path.join(d, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())


def esp_head(chip=9):
    """The first bytes of an ESP application image: magic, segments, SPI mode, the extended header."""
    h = bytearray(64)
    h[0], h[1], h[2], h[3] = 0xE9, 4, 2, 0x4F
    struct.pack_into("<H", h, 12, chip)
    return bytes(h)


def bundle_zip():
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("flasher_args.json", "{}")
        z.writestr("images/gorb-os.bin", esp_head())
    return buf.getvalue()


ORBAPP = struct.pack("<I", 0x00415247) + b"\x00" * 60
ORBTHEME = struct.pack("<I", 0x474F5254) + b"\x00" * 60


def make_repo(work, name, ignore=IGNORE):
    d = os.path.join(work, name)
    os.makedirs(os.path.join(d, "tools"))
    shutil.copyfile(os.path.join(HERE, "check_no_binaries.py"), os.path.join(d, "tools", "check_no_binaries.py"))
    put(d, ".gitignore", ignore)
    put(d, "README.md", "a repo\n")
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "core.hooksPath", "/dev/null")
    return d


def commit(d, msg):
    git(d, "add", "-A")
    git(d, "commit", "-qm", msg)
    return git(d, "rev-parse", "HEAD")


def main():
    work = tempfile.mkdtemp(prefix="no-binaries-")
    try:
        cases(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("%d assertions ok" % N[0])
    print("ALL PASS")
    return 0


def cases(work):
    # 1. the working tree
    d = make_repo(work, "tree")
    commit(d, "base")
    passes("a tree of sources passes", guard(d), "no binaries: the working tree clean")
    put(d, "tools/orb-manager/apps/clock.orbapp", ORBAPP)
    passes("a built app in the gitignored embed path passes", guard(d))
    git(d, "add", "-f", "tools/orb-manager/apps/clock.orbapp")
    refused("git add -f of a shelf app is refused in §10's words", guard(d),
            "tools/orb-manager/apps/clock.orbapp: a built shelf app in a tracked path")
    git(d, "rm", "-q", "--cached", "tools/orb-manager/apps/clock.orbapp")
    passes("and git rm --cached mends it", guard(d))
    for rel, data, needle in (
            ("assets/x.orbtheme", b"anything", "assets/x.orbtheme: a built shelf theme"),
            ("out/orb-firmware-v1.zip", b"anything", "out/orb-firmware-v1.zip: a built firmware bundle"),
            ("build2/app.elf", b"anything", "build2/app.elf: a built ELF"),
            ("assets/clock.dat", ORBAPP, "assets/clock.dat: a built shelf app (an orbapp container)"),
            ("assets/look.png", ORBTHEME, "assets/look.png: a built shelf theme (an orbtheme container)"),
            ("assets/blob.bin", esp_head(), "assets/blob.bin: an ESP application image"),
            ("assets/stuff.zip", bundle_zip(), "assets/stuff.zip: a built firmware bundle (a zip")):
        put(d, rel, data)
        refused("an untracked file git would add: " + rel, guard(d), needle)
        os.remove(os.path.join(d, *rel.split("/")))
    put(d, "assets/near.bin", esp_head(chip=0x3F))
    put(d, "assets/plain.zip", b"PK\x03\x04" + b"\x00" * 60)
    passes("an E9 file with no real chip id and a zip of something else pass", guard(d))
    for rel in ("tests/fixtures/k1/app.orbapp", "apps/clock/editor/_fixtures/a.orbtheme",
                "tools/orb-manager/testdata/old.orbapp"):
        put(d, rel, ORBAPP)
    put(d, "tools/orb-manager/lonely/lonely.bin", esp_head())
    passes("the fixture directories and a known exception pass", guard(d), "known: 1")

    # 2. history
    d = make_repo(work, "history", ignore="__pycache__/\n")
    first = commit(d, "a readme")
    put(d, "tools/orb-manager/apps/clock.orbapp", ORBAPP)
    commit(d, "the committed-file era")
    put(d, "tools/orb-manager/apps/clock.orbapp", ORBAPP + b"v2")
    commit(d, "a re-bake, committed as the old flow did")
    put(d, ".gitignore", "__pycache__/\n" + IGNORE)
    git(d, "rm", "-q", "--cached", "tools/orb-manager/apps/clock.orbapp")
    cut = commit(d, "the cutover: untrack the built files")
    passes("commits before the cutover, and the cutover, pass", guard(d, "--range", "%s..HEAD" % first), "(1 after the cutover)")
    put(d, "notes.md", "docs\n")
    commit(d, "a docs change")
    git(d, "add", "-f", "tools/orb-manager/apps/clock.orbapp")
    bad = commit(d, "forces a built app back in")
    put(d, "more.md", "docs\n")
    commit(d, "another docs change")
    refused("a later commit that forces one in is refused by its id", guard(d, "--range", "%s..HEAD" % cut),
            "%s tools/orb-manager/apps/clock.orbapp: a built shelf app in a tracked path" % bad[:12])
    refused("--unpushed sees it with no remote", guard(d, "--unpushed", "HEAD"), bad[:12])
    git(d, "rm", "-q", "--cached", "tools/orb-manager/apps/clock.orbapp")
    commit(d, "untracks it again")
    passes("a range after the mend passes (a deletion is never refused)", guard(d, "--range", "%s..HEAD" % bad))
    rc, out = guard(d, "--range", "HEAD")
    ok("--range wants two revisions (exit 2)", rc == 2 and "--range wants A..B" in out, out)

    # 3. the wiring, and this tree
    mk = open(os.path.join(ROOT, "Makefile")).read()
    ok("make check-closed runs the guard", "\ncheck-closed:\n\t$(PYTHON) tools/check_closed_paths.py\n"
       "\t$(PYTHON) tools/check_no_binaries.py\n" in mk)
    hook = open(os.path.join(ROOT, "tools", "git-hooks", "pre-push")).read()
    ok("pre-push runs it with --range and --unpushed", "check_no_binaries.py" in hook and '--range "$rsha..$lsha"' in hook
       and '--unpushed "$lsha"' in hook)
    ign = open(os.path.join(ROOT, ".gitignore")).read().split("\n")
    ok(".gitignore carries the embed paths and dist/",
       all(x in ign for x in IGNORE.split("\n") if x and x != "__pycache__/"), ign)
    passes("this checkout's working tree is clean", run([sys.executable, os.path.join(HERE, "check_no_binaries.py")], ROOT))


if __name__ == "__main__":
    sys.exit(main())
