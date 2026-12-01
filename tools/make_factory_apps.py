#!/usr/bin/env python3
"""make_factory_apps.py — bake the hub's shelf .orbapp containers (D36).

Apps ship on the hub, not in the firmware (plan §0.11). Every directory under apps/
with an app.json is an app; the ones whose manifest says "shelf": true are written
into ``tools/orb-manager/apps/``, which the hub compiles in and seeds every user's
library from. Each container goes through apps/sdk/orbsdk.py, the same build and the
same writer (``orbapp.write_container``) an app outside this tree uses, so folding an
app in is copying its directory into apps/.

    python3 tools/make_factory_apps.py              # the embed path (make apps, make embeds)
    python3 tools/make_factory_apps.py --out DIR    # DIR instead (make dev: dist/dev/apps)
    python3 tools/make_factory_apps.py --check      # the embed path against its sources

Since the release flow (docs/specs/release-flow-design.md §4) the embed path is a gitignored
build output: nothing is committed, `make embeds` fills it locally and the release's own
`shelf` job in CI. --check holds what is there to the sources: each shelf container must
equal a fresh build (the body under a release-key trailer, when the release signed it), and
that build must equal a SECOND build of a copy of the app in a temporary directory — the
reproducibility claim the old byte-compare against a committed file stood for, now made
directly. A stray .orbapp no source and no vendored.json row explains is refused, and so is
an unreleased ("shelf": false) app on the shelf.

Deterministic by construction: the two containers carry no art, no code, and no
timestamps beyond ``baked_ms`` — which is pinned to a constant so a rebuild of
an unchanged spec re-emits identical bytes. Each app's header version and serial
come from its own apps/<slug>/version.txt (owner 2026-11-02: apps are versioned apart
from the OS), so the string an operator reads and the number the install ladder orders
on are one fact; the header's stamp also carries the container's content hash, so a
changed byte is a changed stamp, and the freshness gate below holds the committed
containers to their sources. A container the release signed (its sign job, committed with
the release) is held to its source by the body under that trailer, once the trailer is proven
the release key's (tools/vendored_apps.py release_body).
"""
import importlib.util
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("orbapp", os.path.join(HERE, "orbapp.py"))
orbapp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(orbapp)

# S4: the clock's editor travels inside its own container. Since E7 Stage 2
# (theme-editor-kit-plan §8.12) it is a hosted editor directory like every other
# app's, packed by orbsdk; make_clock_region and its derived dc document retired.

# §43: an app's code is a wasm module built from apps/<slug>/ against apps/sdk and
# nothing else. orbsdk is the one compiler and packer of those modules; this file picks
# which apps ship and adds the editor regions only this tree can build.
_sdk = importlib.util.spec_from_file_location(
    "orbsdk", os.path.join(HERE, os.pardir, "apps", "sdk", "orbsdk.py"))
orbsdk = importlib.util.module_from_spec(_sdk)
_sdk.loader.exec_module(orbsdk)

# Vendored shelf apps (docs/specs/vendored-shelf-design.md): built elsewhere, committed as
# built containers beside the ones below, and held to tools/orb-manager/apps/vendored.json
# instead of to a source this tree does not have. This file never writes one; --check runs
# that module's verdict with its own.
_va = importlib.util.spec_from_file_location("vendored_apps", os.path.join(HERE, "vendored_apps.py"))
vendored_apps = importlib.util.module_from_spec(_va)
_va.loader.exec_module(vendored_apps)

APPS_DIR = os.path.normpath(os.path.join(HERE, os.pardir, "apps"))

OUT_DIR = os.path.join(HERE, "..", "tools", "orb-manager", "apps")

# The caps each app declares (D19: the declaration is the consent) are its own
# app.json's "caps". The clock ticks and chimes (D39), so it names sound; the picker owns
# nothing (its settings ride the free config cap); the flight tracker opens sockets and
# reads the home location, so it declares net and location.

# Each app carries its own release (owner, 2026-11-02): an app is atomic and independent
# of the OS, so its stamp is apps/<slug>/version.txt, read by orbsdk.container and nowhere typed twice.
# The tree's own version.txt stamps the firmware image and nothing else; an app moves
# when its own bytes do, and an OS release leaves every app's stamp where it was.
#
# One stamp names one set of bytes (D43 ruling 9, now per app). Since 2026-11-03 the SDK
# makes that true by construction: the header's stamp is version.txt plus the container's
# own content hash (orbsdk.container), so a changed byte is a changed stamp and the hub's
# same-stamp shelf gate can never hand an author another build's editor. version.txt
# moves once per release (a push), not once per commit. Rebuilding unchanged sources
# re-emits identical bytes, hash included.
#
# The serial rides at major*10000 + minor*100 + patch so the numeric word the install
# ladder orders on and the string an operator reads are one fact stated once; the
# sentinel (host_orbapp_install_test.py) recomputes it from the same file.
def app_dirs():
    """slug -> manifest for every app in the tree. The directory name is the slug."""
    out = {}
    for d in sorted(os.listdir(APPS_DIR)):
        if not os.path.isfile(os.path.join(APPS_DIR, d, "app.json")):
            continue
        m = orbsdk.manifest(os.path.join(APPS_DIR, d))
        if m["slug"] != d:
            raise SystemExit("make_factory_apps: apps/%s/app.json names slug %r; an in-tree "
                             "app lives in the directory of its slug" % (d, m["slug"]))
        out[d] = m
    return out


# An app whose manifest says "shelf": false is built and checked with the rest, but kept
# off the hub's shelf until the owner releases it (2026-11-01: the flight tracker is not
# ready). `--unreleased DIR` writes those to DIR for a bench install; the shelf never
# carries them, and --check fails if one turns up there.

def editor_region(slug, m):
    """The one place a factory container's editor region is built: app.json's "editor"
    names a builder this tree owns, or a directory of the app, which orbsdk packs
    (flight-tracker-design §12.2)."""
    key = m.get("editor")
    if key and orbsdk.editor_dir(os.path.join(APPS_DIR, slug), m):
        return b""                      # orbsdk.container packs the directory
    if key:
        raise SystemExit("make_factory_apps: no editor builder named %r" % key)
    return b""


def containers():
    """Every app's container bytes, through orbsdk's build and the writer's checks."""
    return [(slug, m, orbsdk.container(os.path.join(APPS_DIR, slug),
                                       editor=editor_region(slug, m)))
            for slug, m in app_dirs().items()]


def main():
    apps = containers()
    files = {slug: blob for slug, _m, blob in apps}
    held = {slug: files.pop(slug) for slug, m, _b in apps if not m.get("shelf")}
    args = sys.argv[1:]
    if "--unreleased" in args:
        i = args.index("--unreleased")
        if i + 1 >= len(args):
            sys.stderr.write("usage: make_factory_apps.py --unreleased DIR\n")
            return 2
        dest = args[i + 1]
        os.makedirs(dest, exist_ok=True)
        for slug, blob in held.items():
            with open(os.path.join(dest, slug + ".orbapp"), "wb") as f:
                f.write(blob)
        print("wrote unreleased %s to %s" % (", ".join(held), dest))
        return 0
    if "--check" in args:
        return check(files, held)
    out = OUT_DIR
    if "--out" in args:
        i = args.index("--out")
        if len(args) != 2 or i != 0 or args[1].startswith("--"):
            sys.stderr.write("usage: make_factory_apps.py [--out DIR | --check | --unreleased DIR]\n")
            return 2
        out = args[i + 1]
    elif args:
        sys.stderr.write("usage: make_factory_apps.py [--out DIR | --check | --unreleased DIR]\n")
        return 2
    os.makedirs(out, exist_ok=True)
    for slug, blob in files.items():
        with open(os.path.join(out, slug + ".orbapp"), "wb") as f:
            f.write(blob)
    rel = os.path.relpath(out, os.path.join(HERE, os.pardir))
    print("wrote %s: %s"
          % (out if rel.startswith(os.pardir) else rel,
             ", ".join("%s %s %d B" % (k, orbapp.parse_header(v)["version"], len(v)) for k, v in files.items())))
    return 0


def second_build(slugs):
    """slug -> container bytes, each built from a copy of apps/<slug>/ (its build/ left out) in a
    temporary directory: the same sources at another path, so a build that leaks its location,
    a clock or a stale build/ product into the bytes differs here."""
    out = {}
    with tempfile.TemporaryDirectory(prefix="factory-second-") as td:
        for slug in slugs:
            src = os.path.join(APPS_DIR, slug)
            dst = os.path.join(td, "apps", slug)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("build", "__pycache__"))
            m = orbsdk.manifest(dst)
            out[slug] = orbsdk.container(dst, editor=editor_region(slug, m))
    return out


def check(files, held):
    """--check: see the module docstring. Returns the exit code."""
    rc = 0
    for slug in held:
        if os.path.exists(os.path.join(OUT_DIR, slug + ".orbapp")):
            sys.stderr.write("%s.orbapp is unreleased and must not ship on the shelf\n" % slug)
            rc = 1
    # an embedded container is the build, unsigned or as the release signed it: the body
    # under a release-key trailer is what is held to the source (vendored_apps.release_body)
    root = os.path.normpath(os.path.join(HERE, os.pardir))
    for slug, blob in files.items():
        path = os.path.join(OUT_DIR, slug + ".orbapp")
        if not os.path.exists(path):
            sys.stderr.write("tools/orb-manager/apps/%s.orbapp is missing — run make embeds (or make apps)\n" % slug)
            rc = 1
            continue
        have = open(path, "rb").read()
        try:
            have = vendored_apps.release_body(have, "%s.orbapp" % slug, root)
        except vendored_apps.VendorError as e:
            sys.stderr.write("refused: %s\n" % e)
            rc = 1
            continue
        if have != blob:
            sys.stderr.write("%s.orbapp is stale — run make apps (or make embeds)\n" % slug)
            rc = 1
    again = second_build(sorted(files))
    for slug, blob in files.items():
        if again[slug] != blob:
            sys.stderr.write("%s.orbapp is not reproducible: a second build of the same sources in a "
                             "temporary directory differs (%d B vs %d B)\n" % (slug, len(again[slug]), len(blob)))
            rc = 1
    # the vendored half: every shelf file no source here builds needs its row, and every
    # row its file, its sha256, its stamp and a clean read (held apps are refused above). The
    # verdict also reads ORB_CLOSED (v1916-4): a build mode nobody typed is refused in its words,
    # not as a traceback out of a check a person runs before committing.
    try:
        bad = vendored_apps.verify(root, set(files) | set(held))
    except vendored_apps.VendorError as e:
        sys.stderr.write("refused: %s\n" % e)
        return 1
    for b in bad:
        sys.stderr.write("refused: %s\n" % b)
        rc = 1
    if rc == 0:
        rows = vendored_apps.load(root)
        print("seed containers fresh and reproducible (%d containers: %s)%s"
              % (len(files), ", ".join("%s %d B" % (k, len(v)) for k, v in files.items()),
                 "; vendored %d: %s" % (len(rows), ", ".join("%s %s" % (r["slug"], r["version"]) for r in rows))
                 if rows else "; vendored none"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
