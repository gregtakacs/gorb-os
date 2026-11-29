#!/usr/bin/env python3
"""check_closed_paths.py — no closed app's source in this public tree (apps-split-design §4.4).

The apps on Orb Manager's shelf that are built in the private gregtakacs/orb-apps ship here as
built files only (tools/orb-manager/apps/vendored.json). Their source must never enter a commit
of this repository, because every commit that is pushed is public, and a commit that adds a file
and a later one that deletes it still publish it. This guard refuses, in a tree:

  * any path under apps/<slug>/ for a slug in apps/vendored.json;
  * any path listed in tools/closed_paths.txt (a closed app's tests or tools kept outside
    apps/, one exact path per line; # starts a comment), and anything under a listed directory
    (a closed app that left the shelf: apps/<slug>/ stays closed without a vendored.json row);
  * any app.json, anywhere, whose "slug" is a vendored slug (a copy under another name);
  * any editor.json, anywhere, whose "module" list names a module file a vendored container's
    editor region carries: the row's `editor_modules` (vendored.json format 2, which
    tools/vendor_app.py holds to the container's real region on every fetch), or, for a row of an
    older commit that has no such field, the module names read out of the container that commit
    still carried (the shelf files were committed until the release flow, release-flow-design §4).

    python3 tools/check_closed_paths.py                    # the working tree: tracked files and
                                                          # untracked ones git would add
    python3 tools/check_closed_paths.py --range A..B       # every commit in A..B, each tree whole
    python3 tools/check_closed_paths.py --unpushed B [--remote origin]
                                                          # every commit of B no remote ref has

In the two history modes every commit's tree is checked, not only the tip, and the closed set
is the union of the tip's and each commit's own (manifest and list). A file whose path AND bytes
are already in the tree of a boundary commit (A, or the commits the remote already has) is not
new: it is already public, so it is not refused. That is how a commit that still carries an
app's earlier MIT source, as published before the app moved, passes, while any change to that
source, or a copy of it elsewhere, does not.

`make check-closed` (in `make check-apps`) runs the working-tree mode; CI runs --range over each
push and pull request, and tools/git-hooks/pre-push (`make hooks`) runs it before a push leaves.
Exit 0 clean, 1 refused, 2 bad arguments or no git.
"""
import argparse
import json
import os
import posixpath
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, os.pardir))
sys.path.insert(0, HERE)
import vendored_apps as va          # noqa: E402

LIST_GIT = "tools/closed_paths.txt"
MANIFEST_GIT = va.MANIFEST_GIT
SHELF_GIT = "tools/orb-manager/apps"
ZERO = "0" * 40


class GitError(RuntimeError):
    pass


def git(root, *args, binary=False):
    r = subprocess.run(["git", "-C", root] + list(args), capture_output=True)
    if r.returncode:
        raise GitError("git %s: %s" % (" ".join(args), r.stderr.decode("utf-8", "replace").strip()))
    return r.stdout if binary else r.stdout.decode("utf-8", "replace")


# ---- the closed set, from one tree --------------------------------------------------------

def parse_list(text):
    """tools/closed_paths.txt's exact paths (repo-relative, forward slashes)."""
    out = set()
    for ln in (text or "").splitlines():
        ln = ln.split("#", 1)[0].strip()
        if ln:
            out.add(posixpath.normpath(ln.lstrip("/")))
    return out


def rows_of(manifest_text, where):
    """The rows a manifest names, format 1 (an older commit's) or 2; a manifest that does not
    parse is a refusal of its own (the guard cannot say what is closed without it)."""
    if manifest_text is None:
        return []
    try:
        return va.parse_manifest(manifest_text, where, formats=va.READ_FORMATS)
    except va.VendorError as e:
        raise GitError(str(e))


def slugs_of(manifest_text, where):
    """The vendored slugs a manifest names."""
    return {r["slug"] for r in rows_of(manifest_text, where)}


def editor_modules(data):
    """The module files a container's editor region carries, as a set (va.editor_modules)."""
    return set(va.editor_modules(data))


class Closed:
    """What is closed: vendored slugs, listed paths, and module file name -> vendored slug."""

    def __init__(self):
        self.slugs, self.paths, self.modules = set(), set(), {}
        self.row_modules = {}           # slug -> module names, from rows that carry the field

    def add_tree(self, read):
        """`read(rel)` answers a file's bytes in one tree, or None."""
        m = read(MANIFEST_GIT)
        rows = rows_of(None if m is None else m.decode("utf-8", "replace"), MANIFEST_GIT)
        new = {r["slug"] for r in rows}
        self.slugs |= new
        for r in rows:
            if isinstance(r.get("editor_modules"), list):
                self.row_modules.setdefault(r["slug"], set()).update(r["editor_modules"])
        lst = read(LIST_GIT)
        self.paths |= parse_list(None if lst is None else lst.decode("utf-8", "replace"))
        return new

    def add_modules(self, read):
        """Each closed slug's editor modules: every row's `editor_modules` seen, and for a slug
        no row lists them for, the container `read` still finds (a commit before format 2)."""
        for s in sorted(self.slugs):
            mods = self.row_modules.get(s)
            if mods is None:
                mods = editor_modules(read("%s/%s.orbapp" % (SHELF_GIT, s)) or b"")
            for mod in sorted(mods):
                self.modules.setdefault(mod, s)

    def why(self, path, content):
        """Why `path` (with `content()`, its bytes, read only when needed) is closed, or None."""
        top = path.split("/")
        if len(top) >= 3 and top[0] == "apps" and top[1] in self.slugs:
            return "apps/%s/ is the vendored app %s's source" % (top[1], top[1])
        if path in self.paths or any(path.startswith(p + "/") for p in self.paths):
            return "it is listed in %s" % LIST_GIT
        base = top[-1]
        if base not in ("app.json", "editor.json"):
            return None
        try:
            doc = json.loads(content().decode("utf-8"))
        except (ValueError, UnicodeDecodeError, AttributeError):
            return None
        if not isinstance(doc, dict):
            return None
        if base == "app.json" and doc.get("slug") in self.slugs:
            return "its slug %r is a vendored app's" % doc["slug"]
        if base == "editor.json" and isinstance(doc.get("module"), list):
            for mod in doc["module"]:
                if isinstance(mod, str) and posixpath.basename(mod) in self.modules:
                    return "it names %s, a module of the vendored %s's editor" % (mod, self.modules[posixpath.basename(mod)])
        return None


# ---- the working tree ---------------------------------------------------------------------

def check_worktree(root):
    def read(rel):
        p = os.path.join(root, *rel.split("/"))
        if not os.path.isfile(p):
            return None
        with open(p, "rb") as f:
            return f.read()
    closed = Closed()
    closed.add_tree(read)
    closed.add_modules(read)
    try:
        files = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    except (GitError, OSError):
        files = []
        for d, dirs, fs in os.walk(root):
            dirs[:] = [x for x in dirs if x != ".git"]
            files += [os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/") for f in fs]
    errs = []
    for rel in sorted(set(f for f in files if f)):
        if not os.path.lexists(os.path.join(root, *rel.split("/"))):
            continue                    # deleted in the working tree
        w = closed.why(rel, lambda rel=rel: read(rel))
        if w:
            errs.append("%s: %s" % (rel, w))
    return closed, errs, "the working tree"


# ---- history --------------------------------------------------------------------------------

def tree(root, commit):
    """{path: blob id} of one commit's whole tree (gitlinks and trees left out)."""
    out = {}
    for rec in git(root, "ls-tree", "-r", "-z", "--full-tree", commit).split("\0"):
        if not rec:
            continue
        meta, path = rec.split("\t", 1)
        _mode, kind, oid = meta.split()
        if kind == "blob":
            out[path] = oid
    return out


def check_history(root, revs, label):
    """Every commit `git rev-list --boundary <revs>` lists, each tree whole; a (path, blob)
    already in a boundary commit's tree is not new."""
    lines = git(root, "rev-list", "--boundary", *revs).split()
    commits = [c for c in lines if not c.startswith("-")]
    bounds = [c[1:] for c in lines if c.startswith("-")]
    blobs = {}

    def blob(oid):
        if oid not in blobs:
            blobs[oid] = git(root, "cat-file", "blob", oid, binary=True)
        return blobs[oid]

    def reader(t):
        return lambda rel: blob(t[rel]) if rel in t else None

    trees = {c: tree(root, c) for c in commits}
    published = set()
    for b in bounds:
        published |= set(tree(root, b).items())
    closed = Closed()
    tip = commits[0] if commits else None
    for c in commits:
        closed.add_tree(reader(trees[c]))
    if tip:
        closed.add_modules(reader(trees[tip]))
    errs, seen = [], set()
    for c in reversed(commits):         # oldest first, so a refusal names the commit that added it
        for path, oid in sorted(trees[c].items()):
            if (path, oid) in published or (path, oid) in seen:
                continue
            w = closed.why(path, lambda oid=oid: blob(oid))
            if w:
                seen.add((path, oid))
                errs.append("%s %s: %s" % (c[:12], path, w))
    return closed, errs, "%d commit%s of %s" % (len(commits), "" if len(commits) == 1 else "s", label)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="check_closed_paths.py", description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--range", metavar="A..B", help="every commit in A..B, each tree whole")
    g.add_argument("--unpushed", metavar="B", help="every commit of B that no ref of --remote has")
    ap.add_argument("--remote", default="origin", help="the remote --unpushed measures against (default: %(default)s)")
    ap.add_argument("--root", default=ROOT, help="the checkout (default: this one)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    try:
        if a.range:
            if ".." not in a.range or "..." in a.range or a.range.startswith("..") or a.range.endswith(".."):
                sys.stderr.write("check_closed_paths: --range wants A..B, two revisions\n")
                return 2
            closed, errs, what = check_history(root, [a.range], a.range)
        elif a.unpushed:
            closed, errs, what = check_history(root, [a.unpushed, "--not", "--remotes=%s" % a.remote],
                                               "%s not on %s" % (a.unpushed, a.remote))
        else:
            closed, errs, what = check_worktree(root)
    except GitError as e:
        sys.stderr.write("check_closed_paths: %s\n" % e)
        return 2
    for e in errs:
        sys.stderr.write("refused: %s — closed source never enters this public repository "
                         "(docs/specs/apps-split-design.md §4.4)\n" % e)
    if errs:
        return 1
    print("closed paths: %s clean (vendored: %s; %d listed path%s)"
          % (what, ", ".join(sorted(closed.slugs)) or "none", len(closed.paths), "" if len(closed.paths) == 1 else "s"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
