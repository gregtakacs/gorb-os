#!/usr/bin/env python3
"""check_no_binaries.py — no built binary in a tracked path, ever (release-flow-design §5).

Since the release flow the repository holds sources and pins, never what is built from them: the
firmware bundle, the shelf's .orbapp and .orbtheme files and every vendored file are gitignored
build outputs, made by `make embeds` locally and by the release's own jobs in CI (§4). .gitignore
keeps them out of `git add .`; `git add -f` is the one way past it, and this guard is what catches
that. It refuses, outside the fixture directories below:

  * a file named *.orbapp, *.orbtheme, orb-firmware*.zip or *.elf;
  * a file that is one by its bytes, whatever its name: an orbapp container (tools/orbapp.py's
    magic), an orbtheme container (tools/orbtheme.py's), an ESP application image (0xE9, a
    segment count, an SPI mode and the extended header's chip id), or a zip that carries a
    firmware bundle's images/ or flasher_args.json.

    python3 tools/check_no_binaries.py                  # tracked files, and untracked ones git would add
    python3 tools/check_no_binaries.py --range A..B     # what each commit in A..B adds or changes
    python3 tools/check_no_binaries.py --unpushed B [--remote origin]
                                                        # the same, for every commit of B no remote ref has

The history modes check only commits made after the cutover — the commit that untracked the
built files — which this file names by CUTOVER_MARKER, the .gitignore rule that commit added,
rather than by a hash: a commit whose tree's .gitignore carries the rule is after it, whatever a
rebase or a squash-merge did to its id. Older commits did commit built files, as the release flow
of their day required, and are history, not a refusal. In a later commit, a file it adds or
changes (against its first parent) is judged; a deletion never is.

`make check-closed` runs the working-tree mode beside tools/check_closed_paths.py, and
tools/git-hooks/pre-push (`make hooks`) runs --range / --unpushed over every commit a push sends.
Exit 0 clean, 1 refused, 2 bad arguments or no git.
"""
import argparse
import fnmatch
import io
import os
import struct
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, os.pardir))

# Where a built binary is a test's subject, not a build output: reviewed like code.
ALLOW = ("tests/fixtures/*", "apps/*/editor/_fixtures/*", "tools/orb-manager/testdata/*")
# Committed binaries the release flow did not move (§4.1 names fourteen files; these are not among
# them), each with why it stays. A new entry is a design decision, never a way past a refusal.
KNOWN = {
    "tools/orb-manager/lonely/lonely.bin":
        "the hub's //go:embed lonely image, built from tools/orb-manager/lonely/ by its build.sh; "
        "not one of release-flow-design §4.1's fourteen, so its own retirement is a separate decision",
}
CUTOVER_MARKER = "/tools/orb-manager/apps/*.orbapp"
NAMES = (("*.orbapp", "a built shelf app"), ("*.orbtheme", "a built shelf theme"),
         ("orb-firmware*.zip", "a built firmware bundle"), ("*.elf", "a built ELF"))
ORBAPP_MAGIC = struct.pack("<I", 0x00415247)       # tools/orbapp.py MAGIC
ORBTHEME_MAGIC = struct.pack("<I", 0x474F5254)     # tools/orbtheme.py MAGIC
ESP_CHIPS = {0, 2, 5, 9, 12, 13, 16, 18, 20, 23}   # esp_chip_id_t: ESP32, S2, C3, S3, C2, C6, H2, P4, C61, C5
BUNDLE_MEMBERS = ("flasher_args.json", "flash.json", "images/")
HEAD_BYTES = 64
ZIP_MAX = 64 << 20


class GitError(RuntimeError):
    pass


def git(root, *args, binary=False):
    r = subprocess.run(["git", "-C", root] + list(args), capture_output=True)
    if r.returncode:
        raise GitError("git %s: %s" % (" ".join(args), r.stderr.decode("utf-8", "replace").strip()))
    return r.stdout if binary else r.stdout.decode("utf-8", "replace")


def allowed(path):
    return any(fnmatch.fnmatch(path, p) for p in ALLOW) or path in KNOWN


def by_name(path):
    base = path.rsplit("/", 1)[-1]
    for pat, what in NAMES:
        if fnmatch.fnmatch(base, pat):
            return what
    return None


def esp_image(head):
    if len(head) < 24 or head[0] != 0xE9:
        return False
    segments, spi_mode = head[1], head[2]
    chip = struct.unpack_from("<H", head, 12)[0]
    return 1 <= segments <= 16 and spi_mode <= 5 and chip in ESP_CHIPS and head[23] in (0, 1)


def by_bytes(read_head, read_all):
    """What a file is by its bytes, or None. `read_head()` answers its first HEAD_BYTES, `read_all()`
    the whole file (only a zip is read whole)."""
    head = read_head()
    if head[:4] == ORBAPP_MAGIC:
        return "a built shelf app (an orbapp container)"
    if head[:4] == ORBTHEME_MAGIC:
        return "a built shelf theme (an orbtheme container)"
    if esp_image(head):
        return "an ESP application image (built firmware)"
    if head[:4] == b"PK\x03\x04":
        data = read_all()
        if data is not None and len(data) <= ZIP_MAX:
            try:
                names = zipfile.ZipFile(io.BytesIO(data)).namelist()
            except (zipfile.BadZipFile, ValueError, OSError):
                return None
            if any(n == m or (m.endswith("/") and n.startswith(m)) for n in names for m in BUNDLE_MEMBERS):
                return "a built firmware bundle (a zip with a bundle's images)"
    return None


def why(path, read_head, read_all):
    if allowed(path):
        return None
    return by_name(path) or by_bytes(read_head, read_all)


# ---- the working tree ----------------------------------------------------------------------------

def check_worktree(root):
    try:
        files = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    except (GitError, OSError) as e:
        raise GitError("the working-tree mode lists files with git: %s" % e)
    errs = []
    for rel in sorted(set(f for f in files if f)):
        p = os.path.join(root, *rel.split("/"))
        if not os.path.isfile(p) or os.path.islink(p):
            continue                    # deleted in the working tree, or a link (no bytes of its own)

        def head(p=p):
            with open(p, "rb") as f:
                return f.read(HEAD_BYTES)

        def whole(p=p):
            if os.path.getsize(p) > ZIP_MAX:
                return None
            with open(p, "rb") as f:
                return f.read()
        w = why(rel, head, whole)
        if w:
            errs.append("%s: %s in a tracked path" % (rel, w))
    return errs, "the working tree"


# ---- history ---------------------------------------------------------------------------------------

def after_cutover(root, commit):
    try:
        text = git(root, "show", "%s:.gitignore" % commit)
    except GitError:
        return False
    return CUTOVER_MARKER in text.splitlines()


def changed_blobs(root, commit):
    """[(path, blob id)] a commit adds or changes against its first parent (the root commit: all)."""
    raw = git(root, "diff-tree", "-r", "-z", "--no-commit-id", "--root", "-m", "--first-parent",
              "--diff-filter=ACMRT", commit)
    parts = raw.split("\0")
    out, i = [], 0
    while i < len(parts) - 1:
        meta = parts[i]
        if not meta.startswith(":"):
            i += 1
            continue
        fields = meta[1:].split()
        status = fields[4]
        path = parts[i + 2] if status[0] in "RC" else parts[i + 1]
        i += 3 if status[0] in "RC" else 2
        if fields[1] in ("120000", "160000"):
            continue                    # a symlink or a gitlink carries no file bytes
        out.append((path, fields[3]))
    return out


def check_history(root, revs, label):
    commits = [c for c in git(root, "rev-list", *revs).split() if c]
    blobs = {}

    def blob(oid):
        if oid not in blobs:
            blobs[oid] = git(root, "cat-file", "blob", oid, binary=True)
        return blobs[oid]

    errs, seen, checked = [], set(), 0
    for c in reversed(commits):         # oldest first, so a refusal names the commit that added it
        if not after_cutover(root, c):
            continue
        checked += 1
        for path, oid in changed_blobs(root, c):
            if (path, oid) in seen:
                continue
            w = why(path, lambda oid=oid: blob(oid)[:HEAD_BYTES], lambda oid=oid: blob(oid))
            if w:
                seen.add((path, oid))
                errs.append("%s %s: %s in a tracked path" % (c[:12], path, w))
    return errs, "%d commit%s of %s (%d after the cutover)" % (
        len(commits), "" if len(commits) == 1 else "s", label, checked)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="check_no_binaries.py", description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--range", metavar="A..B", help="what each commit in A..B adds or changes")
    g.add_argument("--unpushed", metavar="B", help="every commit of B that no ref of --remote has")
    ap.add_argument("--remote", default="origin", help="the remote --unpushed measures against (default: %(default)s)")
    ap.add_argument("--root", default=ROOT, help="the checkout (default: this one)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    try:
        if a.range:
            if ".." not in a.range or "..." in a.range or a.range.startswith("..") or a.range.endswith(".."):
                sys.stderr.write("check_no_binaries: --range wants A..B, two revisions\n")
                return 2
            errs, what = check_history(root, [a.range], a.range)
        elif a.unpushed:
            errs, what = check_history(root, [a.unpushed, "--not", "--remotes=%s" % a.remote],
                                       "%s not on %s" % (a.unpushed, a.remote))
        else:
            errs, what = check_worktree(root)
    except GitError as e:
        sys.stderr.write("check_no_binaries: %s\n" % e)
        return 2
    for e in errs:
        sys.stderr.write("refused: %s — built files are gitignored build outputs, never committed "
                         "(docs/specs/release-flow-design.md §5): git rm --cached it\n" % e)
    if errs:
        return 1
    print("no binaries: %s clean (fixtures: %s; known: %d)" % (what, ", ".join(ALLOW), len(KNOWN)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
