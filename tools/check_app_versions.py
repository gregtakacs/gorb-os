#!/usr/bin/env python3
"""check_app_versions.py — one stamp names one set of bytes, across releases (ruling 39).

Every shelf ``.orbapp`` and the hub's firmware ship under a version string. That version is a
promise: the bytes behind it do not move without it moving too. An app that re-bakes to
different bytes under the same ``version.txt`` is a silent re-release — an operator who already
installed v1.7.0 is handed a different v1.7.0 and the install ladder (its serial rides the same
version) refuses the update, so the changed bytes never reach the orb. Ruling 39 makes that a
gate failure here, at the tree, before it ships.

    python3 tools/check_app_versions.py [--shelf-ref DIR]

The REFERENCE is the newest reachable *release* tag (``vX.Y.Z``): the last thing that left this
tree as an artifact. A suffixed hub-rebuild tag (``v1.2.9-2``) is a re-cut of the same OS
version, not a release, so it is never the reference.

Since the release flow (docs/specs/release-flow-design.md §4.3) the tree commits no built
binary, so neither side of the comparison is a committed file:

  * HEAD's bytes: an in-tree shelf app is the embed path's file when `make embeds` filled it
    (the body under any signature trailer), else a fresh build of its source (make_factory_apps,
    clang 21); a vendored app is its pin, the row's sha256 in vendored.json.
  * The reference's bytes: with --shelf-ref DIR, an unpacked ``orb-shelf-<ref>.zip`` from that
    release (every file and its shelf.json, tools/orb-manager/packaging/orb-shelf.py: the CI job
    that downloads it verifies the release's signed sums first), versions from its shelf.json;
    else ``git show <ref>:tools/orb-manager/apps/<slug>.orbapp``: every tag before the switch
    still carries its containers, with versions from that tag's version.txt / vendored.json.
    Bodies under trailers are compared, so the release's signature moves nothing.
  * A CLOSED app's bytes, on both sides: its pin, the row's version and sha256 in the
    ``vendored.json`` of the tree it measures (HEAD's read from disk, the reference's read from
    that tag with ``git show``). A closed app ships in no file (docs/specs/vendored-shelf-design.md
    §11): its container is in no shelf zip and no commit, so its row is the only record of the
    bytes it released with, and the shelf reading is never asked about one.

With no ``--ref``, the reference is sought backwards: a release-flow tag (``vX.Y.Z`` at or above
FLOW_FROM) whose release was never published (deleted, left a draft, or shipped no shelf zip)
is skipped with a notice, and the release before it is measured against. ``--ref`` naming such a
tag is a refusal, not a fallback: the caller picked it. ``settled_release`` is that walk, and
``tools/make_embeds.py`` walks it too, so the release ``make embeds`` fetches from and the one
ruling 39 measures against are never two different releases.

For each app: bytes changed since the reference while its version is not strictly higher is a
refusal. Same bytes pass whatever the version says; a raised version over still bytes is a
harmless bump. An app the reference never shipped has nothing to measure against.

The FIRMWARE is source-based: if any firmware source path (tools/release_bundle_check.py's
FIRMWARE_PATHS, the set its stamp gate reads) differs between the reference and this working
tree, the tree's ``version.txt`` must be strictly higher than the reference's. A ``-N`` tag
reuses the published firmware (release-flow §2.3), so it never ships new firmware bytes under
an old version.

Exit 0 when every check holds, 1 on a refusal (each said in words).
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, os.pardir))
sys.path.insert(0, HERE)
_mk = importlib.util.spec_from_file_location(
    "make_factory_apps", os.path.join(HERE, "make_factory_apps.py"))
make_factory_apps = importlib.util.module_from_spec(_mk)
_mk.loader.exec_module(make_factory_apps)
vendored_apps = make_factory_apps.vendored_apps
import release_bundle_check        # noqa: E402  (FIRMWARE_PATHS: one list of what builds the firmware)

RELEASE_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
SHELF_DIR = os.path.join("tools", "orb-manager", "apps")
SHELF_GIT = "tools/orb-manager/apps"
SHELF_JSON = "shelf.json"


class Refusal(RuntimeError):
    pass


def git_show(tag, rel):
    """Raw bytes of ``rel`` at ``tag``, or None when the object/path is absent."""
    r = subprocess.run(["git", "show", "%s:%s" % (tag, rel)], cwd=ROOT,
                       capture_output=True)
    return None if r.returncode != 0 else r.stdout


def newest_release_tag():
    """Greatest reachable vX.Y.Z tag, or None. Suffixed hub-rebuild tags are not releases."""
    r = subprocess.run(["git", "tag", "--merged", "HEAD"], cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    best, best_key = None, None
    for name in r.stdout.split():
        m = RELEASE_RE.match(name)
        if not m:
            continue
        key = tuple(int(g) for g in m.groups())
        if best_key is None or key > best_key:
            best, best_key = name, key
    return best


# The first release cut by the release flow: from here on a tag commits no shelf files (CI builds
# them into the release's orb-shelf-<tag>.zip), so git history cannot be its reference; the
# published, signed zip is (host_release_bundle_test.py holds the same boundary for the bundle).
FLOW_FROM = (1, 9, 14)


def release_tags():
    """Every reachable vX.Y.Z tag, newest first."""
    r = subprocess.run(["git", "tag", "--merged", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    tags = [n for n in r.stdout.split() if RELEASE_RE.match(n)] if r.returncode == 0 else []
    return sorted(tags, key=lambda n: tuple(int(g) for g in RELEASE_RE.match(n).groups()), reverse=True)


def key_of(tag):
    """vX.Y.Z -> (X, Y, Z), for comparing tags (RELEASE_RE has already said it is one)."""
    return tuple(int(g) for g in RELEASE_RE.match(tag).groups())


def reachable_release_tags():
    """Every reachable vX.Y.Z tag at or below the newest one, newest first: what ruling 39 and
    `make embeds` walk. A tag above the newest reachable one is nothing either can measure."""
    newest = newest_release_tag()
    return [n for n in release_tags() if newest is None or key_of(n) <= key_of(newest)]


def settled_release(tags, keys_dir, work, note):
    """The newest of `tags` (newest first) whose release published, as `(tag, dir)`: for a release-flow
    tag, its published orb-shelf zip unpacked under `work`; for a tag of the committed era, None for
    dir, since that release's shelf is its own commit. `(None, None)` when no release published
    anything. `note(tag, why)` hears each tag whose release never published, in the words it prints,
    and may raise: --ref naming one is a refusal, not a walk (main).

    The one walk of its kind: tools/make_embeds.py takes the same answer for the release it fetches
    from, so a release that is gone, was left a draft or shipped no shelf is behind for both."""
    for tag in tags:
        if key_of(tag) < FLOW_FROM:
            return tag, None
        try:
            return tag, published_shelf(tag, keys_dir, work)
        except Unpublished as e:
            note(tag, str(e))
    return None, None


class Unpublished(Exception):
    """A release-flow tag with no published orb-shelf zip: it never shipped, so it is no reference."""


def unpublished_why(msg, tag, name):
    """Why one release-flow tag counts as never published, read out of make_embeds' own message, or
    None when the message says something else (a fetch that failed, sums that do not verify, a file
    whose bytes are not the signed ones) and the run is refused for it. make_embeds asks for the
    shelf zip first, so a release that was deleted or left a draft answers that for it, and one that
    published its shelf and no sums has nothing anybody can trust: either way the release shipped no
    shelf, which is the whole test."""
    m = re.match(r"^the release %s has no (.+?) \(.+\)$" % re.escape(tag), msg)
    if not m:
        return None
    what = m.group(1)
    return "no " + ("orb-shelf-%s.zip" % tag if what == name else what)


def published_shelf(tag, keys_dir, work):
    """The release-flow tag's published orb-shelf-<tag>.zip, its sha256 held to the release's signed
    sums (make_embeds.release_file), unpacked under `work`; Unpublished when the release was never
    published, with the reason the notice prints."""
    import zipfile
    import io
    import make_embeds                  # noqa: E402  (only for a release-flow reference)
    name = "orb-shelf-%s.zip" % tag
    try:
        data = make_embeds.release_file(tag, name, keys_dir)
    except make_embeds.EmbedError as e:
        why = unpublished_why(str(e), tag, name)
        if why is None:
            raise Refusal("%s: %s" % (tag, e))
        raise Unpublished(why)
    d = os.path.join(work, tag)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(d)
    return d


def parse_version(v):
    """vX.Y.Z -> (X, Y, Z), or None if it does not parse."""
    m = RELEASE_RE.match((v or "").strip())
    return tuple(int(g) for g in m.groups()) if m else None


def vendored_row(text, slug):
    """A vendored app's whole row in a manifest's text (format 1 or 2), or None (no manifest, no
    row, or one that does not parse)."""
    if text is None:
        return None
    try:
        rows = vendored_apps.parse_manifest(text, formats=vendored_apps.READ_FORMATS)
    except vendored_apps.VendorError:
        return None
    return next((r for r in rows if r["slug"] == slug), None)


def body_sha(data):
    return None if data is None else hashlib.sha256(vendored_apps.unsigned_body(data)).hexdigest()


# ---- the two sides ----------------------------------------------------------------------------

# The clang the shelf is built with (BUILDING.md, the CI and release `shelf` jobs). Another major
# version compiles the same source to other bytes, so comparing its build with a released shelf
# would call every in-tree app "changed" (test-v1.9.15-1's preflight, 2026-11-30, the runner's own
# clang): a toolchain difference is refused as one, never reported as an app change.
SHELF_CLANG_MAJOR = 21


def clang_major(clang):
    """The major version `clang --version` names, or None when it cannot be run or read."""
    try:
        out = subprocess.run([clang, "--version"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"clang version (\d+)\.", out)
    return int(m.group(1)) if m else None


def require_shelf_clang():
    clang = make_factory_apps.orbsdk.CLANG
    major = clang_major(clang)
    if major != SHELF_CLANG_MAJOR:
        raise Refusal("the shelf apps are compared as clang %d builds them, and %s here is %s: another "
                      "clang makes other bytes from the same source, so no app is judged (install clang %d "
                      "and set ORB_CLANG, as the shelf job does)"
                      % (SHELF_CLANG_MAJOR, clang, "clang %d" % major if major else "not a readable clang",
                         SHELF_CLANG_MAJOR))


class Head:
    """This tree's side: every shelf app's (label, slug, version, body sha256, vendored)."""

    def __init__(self):
        self._built = None

    def built(self, slug):
        if self._built is None:
            require_shelf_clang()
            try:
                self._built = {s: b for s, _m, b in make_factory_apps.containers()}
            except SystemExit as e:
                raise Refusal("the shelf apps do not build here, so there are no HEAD bytes to compare "
                              "(run make embeds first): %s" % e)
        return self._built[slug]

    def apps(self):
        out = []
        for slug, m in sorted(make_factory_apps.app_dirs().items()):
            if not m.get("shelf"):
                continue
            path = os.path.join(ROOT, SHELF_DIR, slug + ".orbapp")
            if os.path.exists(path):
                with open(path, "rb") as f:
                    data = f.read()
            else:
                data = self.built(slug)
            with open(os.path.join(ROOT, "apps", slug, "version.txt")) as f:
                ver = f.read().strip()
            out.append((slug, slug, ver, body_sha(data), False))
        for r in vendored_apps.load(ROOT):
            out.append((r["slug"] + " (vendored)", r["slug"], r["version"], r["sha256"], True))
        return out


class GitRef:
    """The reference as its tag's tree carries it (every tag before the release flow)."""

    def __init__(self, tag):
        self.tag = tag
        raw = git_show(tag, vendored_apps.MANIFEST_GIT)
        self.manifest = None if raw is None else raw.decode("utf-8", "replace")
        self.what = "git history (%s's committed shelf)" % tag

    def app(self, slug, vendored):
        """(version, body sha256) at the reference, either None when absent."""
        if vendored:
            # a closed app ships in no file (docs/specs/vendored-shelf-design.md §11): no shelf and
            # no commit carries its bytes, so the row the release pinned is its record. Only where
            # the manifest names no row at all is a committed container read for it, which is the
            # apps split (docs/specs/apps-split-design.md §5.3): source-built there, vendored here.
            row = vendored_row(self.manifest, slug)
            if row is not None:
                return row["version"], row["sha256"]
        sha = body_sha(git_show(self.tag, "%s/%s.orbapp" % (SHELF_GIT, slug)))
        ver = (git_show(self.tag, "apps/%s/version.txt" % slug) or b"").decode("utf-8", "replace").strip() or None
        return ver, sha


class ShelfRef:
    """The reference as its release's orb-shelf-<ref>.zip carries it, unpacked in a directory."""

    def __init__(self, d, tag):
        self.what = "orb-shelf-%s.zip (%s)" % (tag, d)
        path = os.path.join(d, SHELF_JSON)
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError) as e:
            raise Refusal("--shelf-ref %s: %s does not read: %s" % (d, SHELF_JSON, e))
        if not isinstance(doc, dict) or not isinstance(doc.get("apps"), list):
            raise Refusal("--shelf-ref %s: %s is not an orb-shelf manifest" % (d, SHELF_JSON))
        if doc.get("tag") != tag:
            raise Refusal("--shelf-ref %s is the shelf of %s, and the reference release is %s"
                          % (d, doc.get("tag"), tag))
        self.rows = {}
        for e in doc["apps"]:
            if not isinstance(e, dict):
                raise Refusal("--shelf-ref %s: an apps entry of %s is not an object" % (d, SHELF_JSON))
            f = os.path.join(d, os.path.basename(str(e.get("file", ""))))
            if not os.path.isfile(f):
                raise Refusal("--shelf-ref %s lists %s, which is not there" % (d, e.get("file")))
            with open(f, "rb") as fh:
                sha = body_sha(fh.read())
            if sha != e.get("body_sha256"):
                raise Refusal("--shelf-ref %s: %s's body is sha256 %s and shelf.json says %s: not the "
                              "release's file" % (d, e.get("file"), sha, e.get("body_sha256")))
            self.rows[e.get("slug")] = (e.get("version"), sha)

    def app(self, slug, vendored):
        if vendored:
            raise Refusal("%s is a closed app: it ships in no shelf, and its pin in the reference's "
                          "vendored.json measures it" % slug)
        return self.rows.get(slug, (None, None))


def firmware_check(tag):
    """The refusal for the firmware, or None (release-flow §4.3)."""
    r = subprocess.run(["git", "diff", "--quiet", tag, "--"] + release_bundle_check.FIRMWARE_PATHS, cwd=ROOT)
    if r.returncode not in (0, 1):
        raise Refusal("git diff %s over the firmware sources failed" % tag)
    if r.returncode == 0:
        return None
    with open(os.path.join(ROOT, "version.txt")) as f:
        cur = f.read().strip()
    at = (git_show(tag, "version.txt") or b"").decode("utf-8", "replace").strip() or None
    cur_k, tag_k = parse_version(cur), parse_version(at)
    if cur_k is not None and tag_k is not None and cur_k > tag_k:
        return None
    return ("firmware sources (%s) changed since %s but version.txt is %s, the same as or lower than %s "
            "at %s: raise it" % (" ".join(release_bundle_check.FIRMWARE_PATHS), tag, cur or "absent",
                                at or "absent", tag))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="check_app_versions.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--shelf-ref", metavar="DIR",
                    help="the reference release's orb-shelf-<ref>.zip, unpacked: its bytes instead of git history")
    ap.add_argument("--ref", metavar="TAG",
                    help="the reference release to measure against (release.yml passes its `ref` step's pick, "
                         "which skips the tag being cut); default: the newest reachable vX.Y.Z tag")
    ap.add_argument("--keys-dir", default=os.path.join(ROOT, "keys"),
                    help="the trusted keys a release-flow reference's signed sums verify against (default keys/)")
    a = ap.parse_args(argv)
    if a.ref is not None and (not RELEASE_RE.match(a.ref) or a.ref != a.ref.strip()):
        sys.stderr.write("check_app_versions: --ref %r is not a vX.Y.Z release tag\n" % a.ref)
        return 1
    if a.ref:
        tags = [a.ref]
    else:
        tags = reachable_release_tags()
    tag = tags[0] if tags else None
    if tag is None:
        sys.stderr.write(
            "check_app_versions: no vX.Y.Z release tag is reachable from HEAD; ruling 39 "
            "needs a released reference (git tag --merged HEAD). Fetch tags — in CI the "
            "checkout must run with fetch-depth: 0.\n")
        return 1
    fails, apps = [], []
    try:
        if a.shelf_ref:
            ref = ShelfRef(a.shelf_ref, tag)
        else:
            work = tempfile.mkdtemp(prefix="app-versions-ref-")

            def note(skipped, why):
                if a.ref:
                    raise Refusal("--ref %s was never published: %s" % (skipped, why))
                print("app versions: %s was never published (%s); measuring against the release before it"
                      % (skipped, why))

            tag, shelf_dir = settled_release(tags, a.keys_dir, work, note)
            if tag is None:
                raise Refusal("no published release is reachable from HEAD to measure against")
            ref = ShelfRef(shelf_dir, tag) if shelf_dir else GitRef(tag)
        apps = Head().apps()
        # a closed app is measured by the row the settled release pinned, at that tag: its shelf
        # never carries one, whatever shape the settled reference itself has
        pins = ref if isinstance(ref, GitRef) else GitRef(tag)
        for label, slug, cur, sha, vendored in apps:
            tag_v, tag_sha = (pins if vendored else ref).app(slug, vendored)
            if tag_sha is None and tag_v is None:
                continue                     # the reference never shipped it
            if sha is not None and sha == tag_sha:
                continue
            cur_k, tag_k = parse_version(cur), parse_version(tag_v)
            if not (cur_k is not None and tag_k is not None and cur_k > tag_k):
                fails.append("%s changed since %s but its version is %s, the same as or lower than "
                             "%s at %s: raise it" % (label, tag, cur or "absent", tag_v or "absent", tag))
        fw = firmware_check(tag)
        if fw:
            fails.append(fw)
    except (Refusal, vendored_apps.VendorError) as e:
        fails.append(str(e))
    for f in fails:
        sys.stderr.write("refused: %s\n" % f)
    if fails:
        return 1
    print("app versions: %d checked against %s, bytes from %s; firmware sources held to version.txt"
          % (len(apps) + 1, tag, ref.what))
    return 0


if __name__ == "__main__":
    sys.exit(main())
