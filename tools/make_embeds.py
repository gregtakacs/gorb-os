#!/usr/bin/env python3
"""make_embeds.py — fill Orb Manager's gitignored embed paths (`make embeds`, release-flow §11.4).

    python3 tools/make_embeds.py [--from DIR] [--mirror SRC] [--keys-dir DIR]

Since the release flow (docs/specs/release-flow-design.md §4) the repository commits no built
binary. What the hub compiles in — tools/orb-manager/internal/firmware/bundle/orb-firmware.zip,
tools/orb-manager/apps/*.orbapp and tools/orb-manager/themes/*.orbtheme — is a build output, made
by the release's own jobs in CI and by this command on a contributor's machine. Each kind comes
from the first source that has it:

  firmware   --from DIR's firmware/orb-firmware*.zip (one file: `make dev`'s output, or a
             bootstrap copy); else a current `idf.py build` in build/ (`make -C tools/orb-manager
             firmware`, which packs and checks it; over uncommitted edits it packs a -dirty dev
             bundle with ALLOW_DIRTY=1 and says so); else the embed already there, kept; else the
             reference release's orb-firmware-<tag>.zip, its sha256 held to that release's
             sha256sums.txt and the sums' signature verified against keys/ (tools/orbsign.py).
  in-tree    `make apps` (tools/make_factory_apps.py, clang 21), then --from DIR's
  apps       apps/<slug>.orbapp or apps/<slug>-dev-*.orbapp over the fresh build, when given.
  vendored   tools/vendor_app.py --fetch-pinned from the closed-app source: the PRIVATE
  apps and   gregtakacs/orb-apps release by default (a read-only token: $ORB_APPS_READ, else
  themes     $GH_TOKEN, else `gh auth token`), or --mirror / $ORB_VENDOR_MIRROR's https base or
             directory; every pin's sha256 held. Never from --from: a vendored file is only ever
             its pin's bytes. ORB_CLOSED=absent skips it entirely, no host contacted.
  in-tree    --from DIR's themes/<file>; else the file already there when its design names the
  themes     app's release (rebake_shelf.py's own staleness rule); else `make rebake-shelf APPS=...`
             in the pinned baker when Docker is on PATH; else tools/rebake_shelf.py with this
             machine's Chrome/Chromium (ORB_CHROME, else on PATH: a dev bake); else the reference
             release's orb-shelf-<tag>.zip (verified as the firmware is), with a note that those
             are the released bakes. A reference below the release flow published no shelf zip, and
             that refusal says so: no released bakes exist to take.

The reference release is ruling 39's, by ruling 39's own walk (check_app_versions.settled_release):
the newest vX.Y.Z release reachable from HEAD that published, a release-flow tag whose release is
gone, was left a draft or shipped no shelf walked past. So the release `make embeds` fills itself
from and the one a preflight measures against are never two different releases. Its files are read
from https://github.com/gregtakacs/gorb-os/releases/download/<tag>/ (ORB_RELEASE_DOWNLOAD names
another https base or a local directory holding <tag>/<file>). Nothing here needs a token but
the vendored half, which reads a private release: see the token order above, or ORB_CLOSED=absent.

Exit 0 when every embed path is filled, 1 when one could not be (each refusal in words), 2 for
bad arguments. Then `make -C tools/orb-manager manager` (or `run`, `check`).
"""
import argparse
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, os.pardir))
sys.path.insert(0, HERE)
import vendor_app                   # noqa: E402
import vendored_apps as va          # noqa: E402

BUNDLE_REL = os.path.join("tools", "orb-manager", "internal", "firmware", "bundle", "orb-firmware.zip")
RELEASE_DOWNLOAD = "https://github.com/gregtakacs/gorb-os/releases/download/"
RELEASE_ENV = "ORB_RELEASE_DOWNLOAD"


class EmbedError(RuntimeError):
    """A kind that could not be filled, worded for the person running make embeds."""


_SETTLED = []          # the walk's answer, once per run: deciding it means fetching that release's shelf


def settled_release(keys_dir):
    """Ruling 39's walk (``check_app_versions.settled_release``: a release-flow tag whose release is
    gone, was left a draft or shipped no shelf is no release to take anything from), as
    ``(tag, dir)``: the reference release's published ``orb-shelf-<tag>.zip`` unpacked under a temp
    directory, or None for dir where the tag predates the release flow and its shelf is its own
    commit. ``(None, None)`` with nothing reachable. Read once, and the temp directory goes with the
    process: the themes below are inside that same zip."""
    if not _SETTLED:
        import atexit
        import tempfile
        import check_app_versions      # noqa: E402  (loads the SDK; only when a release is needed)
        work = tempfile.mkdtemp(prefix="orb-embeds-ref-")
        atexit.register(shutil.rmtree, work, ignore_errors=True)
        try:
            out = check_app_versions.settled_release(check_app_versions.reachable_release_tags(),
                                                    keys_dir, work, lambda tag, why: None)
        except check_app_versions.Refusal as e:
            raise EmbedError(str(e))
        _SETTLED.append(out)
    return _SETTLED[0]


def reference_tag(keys_dir=None):
    """Ruling 39's reference: the newest vX.Y.Z release that published, reachable from HEAD, or None.
    Below the release flow a tag's committed tree is the reference; at or above it, the published
    release is, and one that never published is walked past (``settled_release``)."""
    return settled_release(keys_dir or os.path.join(ROOT, "keys"))[0]


def idf_ready():
    """ESP-IDF exported in this shell (make_dev.py's own test)."""
    return bool(os.environ.get("IDF_PATH")) and shutil.which("idf.py") is not None


def idf_exportable():
    """ESP-IDF installed (IDF_PATH names an export.sh) but not exported here, and a build/ exists to
    reconfigure: a gate that exported IDF only inside one subshell."""
    return os.path.isfile(os.path.join(os.environ.get("IDF_PATH", ""), "export.sh")) \
        and os.path.isfile(os.path.join(ROOT, "build", "flasher_args.json"))


def tree_release():
    """version.txt's release: vX.Y.Z, with a hub-only rebuild's -N dropped (it ships vX.Y.Z's firmware)."""
    with open(os.path.join(ROOT, "version.txt")) as f:
        return release_of_tag(f.read().strip())


def release_of_tag(tag):
    """vX.Y.Z-N -> vX.Y.Z; anything else unchanged."""
    head, sep, n = tag.rpartition("-")
    return head if sep and n.isdigit() and head.startswith("v") else tag


def bundle_release(path):
    """The release a firmware bundle carries (flash.json's version, its +commit stamp dropped, as the
    hub's own TestBuiltInBundleCarriesTheTreesRelease compares it), or None when there is none."""
    try:
        with zipfile.ZipFile(path) as z:
            v = json.loads(z.read("flash.json")).get("version")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None
    return v.split("+", 1)[0] if isinstance(v, str) else None


def release_file(tag, name, keys_dir, src=None):
    """One asset of the published release `tag`, its sha256 held to that release's
    sha256sums.txt and the sums' release signature verified against `keys_dir`. EmbedError for a
    missing file, a sums line that is not there or differs, and a signature that does not verify."""
    base = src or os.environ.get(RELEASE_ENV) or RELEASE_DOWNLOAD
    if "://" in base:
        base = base.rstrip("/") + "/" + tag
    else:
        base = os.path.join(base, tag)
    try:
        m = vendor_app.Mirror(base)
        data, sums, sig = m.get(name), m.get("sha256sums.txt"), m.get("sha256sums.txt.sig")
    except va.VendorError as e:
        raise EmbedError(str(e))
    for what, b in ((name, data), ("sha256sums.txt", sums), ("sha256sums.txt.sig", sig)):
        if b is None:
            raise EmbedError("the release %s has no %s (%s)" % (tag, what, m))
    try:
        import orbsign                  # noqa: E402  (needs the cryptography package)
    except ImportError as e:
        raise EmbedError("checking %s's signed sums needs tools/orbsign.py with the cryptography package (%s)"
                         % (tag, e))
    try:
        v = orbsign.verify_sum(sums, sig, tag, orbsign.load_role_keys(keys_dir))
    except orbsign.Verdict as e:
        v = e
    if v.word != "ok":
        raise EmbedError("%s's sha256sums.txt.sig does not verify against %s: %s"
                         % (tag, keys_dir, orbsign.fmt_verdict(v)))
    want = None
    for ln in sums.decode("utf-8", "replace").splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[1].lstrip("*") in (name, "./" + name):
            want = parts[0]
    if want is None:
        raise EmbedError("%s's signed sha256sums.txt does not list %s" % (tag, name))
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise EmbedError("%s from %s: sha256 %s is not the signed sums' %s" % (name, tag, got, want))
    return data


def _write(rel, data):
    path = os.path.join(ROOT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".embeds-tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def from_files(src, sub, pattern):
    return sorted(glob.glob(os.path.join(src, sub, pattern))) if src else []


def firmware(src, keys_dir):
    """The firmware bundle; returns the line saying where it came from."""
    got = from_files(src, "firmware", "orb-firmware*.zip")
    if len(got) > 1:
        raise EmbedError("%s/firmware holds %d bundles (%s): leave one" % (src, len(got), ", ".join(map(os.path.basename, got))))
    if got:
        with open(got[0], "rb") as f:
            _write(BUNDLE_REL, f.read())
        return "firmware: %s (from %s)" % (BUNDLE_REL, got[0])
    tree = tree_release()
    exportable = not idf_ready() and idf_exportable()
    if idf_ready() or exportable:
        # The tree's own firmware, always: a build/ configured before a commit or a version bump
        # caches its stamp (a build made over uncommitted edits keeps "-dirty" after the commit,
        # and orbpack then refuses it on the clean tree), so reconfigure first (incremental, so a
        # current build/ costs seconds). A shell that has IDF_PATH but did not export it (a gate
        # that exports only inside one subshell) still gets the reconfigure, through export.sh.
        cmd = ["idf.py", "reconfigure", "build"] if idf_ready() else \
            ["bash", "-c", '. "$IDF_PATH/export.sh" >/dev/null 2>&1 && idf.py reconfigure build']
        r = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.DEVNULL)
        if r.returncode:
            raise EmbedError("idf.py reconfigure build failed (run it yourself to see why)")
    if os.path.isfile(os.path.join(ROOT, "build", "flasher_args.json")):
        # A local gate runs over uncommitted work as often as not, and this bundle is a gitignored
        # dev embed that no release ever ships (a release embeds its own CI build): so a -dirty
        # build is packed here with orbpack's -force, and said so. A release-grade bundle is still
        # `make -C tools/orb-manager firmware` on a clean tree, which refuses a -dirty one.
        dirty = bool(subprocess.run(["git", "-C", ROOT, "status", "--porcelain", "--untracked-files=no"],
                                    capture_output=True, text=True).stdout.strip())
        cmd = ["make", "--no-print-directory", "-C", os.path.join(ROOT, "tools", "orb-manager"), "firmware"]
        if dirty:
            cmd.append("ALLOW_DIRTY=1")
        r = subprocess.run(cmd)
        if r.returncode:
            raise EmbedError("make -C tools/orb-manager firmware failed on this clone's build/ (rerun idf.py build, "
                             "or remove build/ to take the reference release's bundle)")
        got_rel = bundle_release(os.path.join(ROOT, BUNDLE_REL))
        if got_rel != tree:
            raise EmbedError("build/ packed firmware %s, and version.txt says %s: build/ was configured before the "
                             "version moved. Export ESP-IDF (. $IDF_PATH/export.sh) and rerun, so make embeds "
                             "rebuilds it, or run idf.py reconfigure build" % (got_rel, tree))
        if dirty:
            return ("firmware: %s (packed from build/ over uncommitted edits: a -dirty DEV bundle, never a "
                    "release's)" % BUNDLE_REL)
        return "firmware: %s (packed from build/)" % BUNDLE_REL
    kept = bundle_release(os.path.join(ROOT, BUNDLE_REL))
    if kept is not None and kept == tree:
        return "firmware: %s kept (no build/ and no --from; it is %s, the tree's version)" % (BUNDLE_REL, kept)
    tag = reference_tag(keys_dir)
    if tag is None:
        raise EmbedError("no firmware: no --from DIR/firmware, no idf.py build in build/, and no published vX.Y.Z "
                         "release tag reachable from HEAD to fetch one from (git fetch --tags)")
    if release_of_tag(tag) != tree:
        # the newest published release is not this tree's version (a release branch after its bump):
        # its firmware would put the hub's built-in firmware behind the floor the hub ships
        raise EmbedError("version.txt says %s and the newest published release is %s, so there is no released "
                         "firmware for this tree%s. Export ESP-IDF (. $IDF_PATH/export.sh) and rerun, so make "
                         "embeds builds it, or EMBED_FROM=dist/dev after make dev"
                         % (tree, tag, "" if kept is None else " (the bundle there is %s)" % kept))
    _write(BUNDLE_REL, release_file(tag, "orb-firmware-%s.zip" % tag, keys_dir))
    return "firmware: %s (the released orb-firmware-%s.zip, its signed sums verified)" % (BUNDLE_REL, tag)


def in_tree_apps(src):
    r = subprocess.run([sys.executable, os.path.join(HERE, "make_factory_apps.py")], capture_output=True, text=True)
    if r.returncode:
        raise EmbedError("make apps failed:\n%s" % (r.stdout + r.stderr).strip())
    lines = [r.stdout.strip()]
    for path in from_files(src, "apps", "*.orbapp"):
        base = os.path.basename(path)[:-len(".orbapp")]
        slug = base.split("-dev-")[0]
        target = os.path.join(va.SHELF_REL, slug + ".orbapp")
        if not os.path.isfile(os.path.join(ROOT, target)):
            raise EmbedError("%s names no shelf app of this tree (%s is not built here)" % (path, slug))
        with open(path, "rb") as f:
            _write(target, f.read())
        lines.append("app: %s (from %s)" % (target, path))
    return lines


def vendored(mirror):
    if va.closed_absent():
        return [va.CLOSED_ABSENT_LINE]    # an absent build names no source, so none is built
    try:
        return vendor_app.fetch_pinned(ROOT, vendor_app.mirror_from(mirror), ROOT)
    except va.VendorError as e:
        raise EmbedError("the vendored shelf:\n  " + str(e).replace("\n", "\n  "))


def in_tree_themes(src, keys_dir, docker=None):
    import rebake_shelf                 # noqa: E402  (DEFAULTS and the staleness rule)
    lines, need = [], []
    for slug, files in sorted(rebake_shelf.DEFAULTS.items()):
        given = {f: from_files(src, "themes", f) for f in files}
        if all(given.values()):
            for fname in files:
                rel = os.path.join(va.THEMES_REL, fname)
                with open(given[fname][0], "rb") as f:
                    _write(rel, f.read())
                lines.append("theme: %s (from %s)" % (rel, given[fname][0]))
        elif rebake_shelf.stale(slug) or any(given.values()):
            # an app's defaults bake together, so a --from that carries only some of them is baked
            need.append(slug)
        else:
            lines += ["theme: %s kept (made with %s %s)" % (os.path.join(va.THEMES_REL, f), slug, rebake_shelf.app_version(slug))
                      for f in files]
    if not need:
        return lines
    if docker is None:
        docker = shutil.which("docker")
    if docker:
        r = subprocess.run(["make", "--no-print-directory", "-C", ROOT, "rebake-shelf", "APPS=" + " ".join(need)])
        if r.returncode:
            raise EmbedError("make rebake-shelf APPS='%s' failed" % " ".join(need))
        return lines + ["theme: %s baked in the pinned baker" % ", ".join(f for s in need for f in rebake_shelf.DEFAULTS[s])]
    # No Docker (a toolchain container, such as the delegate worker's): bake with this machine's
    # own Chrome or Chromium, as `make rebake` always could. These are dev bakes for the local
    # gates and a local hub; the release bakes in the pinned baker (CI's shelf job) whatever is here.
    chrome = os.environ.get("ORB_CHROME") or next(
        (p for p in (shutil.which(n) for n in ("chromium", "chromium-browser", "google-chrome",
                                                "google-chrome-stable")) if p), None)
    if chrome:
        for slug in need:
            r = subprocess.run([sys.executable, os.path.join(HERE, "rebake_shelf.py"), slug], cwd=ROOT)
            if r.returncode:
                raise EmbedError("python3 tools/rebake_shelf.py %s failed (with %s)" % (slug, chrome))
        return lines + ["theme: %s baked with %s (no Docker here for the pinned baker: a dev bake; the "
                        "release bakes in the baker)" % (", ".join(f for s in need for f in rebake_shelf.DEFAULTS[s]), chrome)]
    tag, shelf = settled_release(keys_dir)
    if tag is None:
        raise EmbedError("no baker for %s: no Docker (make rebake-shelf), no --from DIR/themes, and no published "
                         "release to take the released bakes from" % ", ".join(need))
    if shelf is None:
        # the newest published release predates the flow (FLOW_FROM), and a pre-flow release carried no
        # orb-shelf zip: this tree's bakes are in no released file, so there is nothing to take
        raise EmbedError("no baker for %s: no Docker (make rebake-shelf) and no --from DIR/themes, and the newest "
                         "published release is %s, before any release carried a shelf zip: no released bakes to "
                         "take. Run make rebake-shelf where Docker is, or cut a release"
                         % (", ".join(need), tag))
    try:
        for slug in need:
            for fname in rebake_shelf.DEFAULTS[slug]:
                with open(os.path.join(shelf, fname), "rb") as f:
                    _write(os.path.join(va.THEMES_REL, fname), f.read())
    except OSError as e:
        raise EmbedError("orb-shelf-%s.zip does not carry the theme: %s" % (tag, e))
    lines.append("theme: %s from orb-shelf-%s.zip: the RELEASED bakes (no Docker here to bake them); "
                 "make rebake-shelf where Docker is to bake this tree's"
                 % (", ".join(f for s in need for f in rebake_shelf.DEFAULTS[s]), tag))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(prog="make_embeds.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="src", metavar="DIR",
                    help="take firmware/, apps/ and themes/ files from DIR first (EMBED_FROM; make dev writes dist/dev)")
    ap.add_argument("--mirror", metavar="SRC", help="read the vendored bytes from this https base or directory "
                                                    "instead of the private orb-apps release (default: $ORB_VENDOR_MIRROR)")
    ap.add_argument("--keys-dir", default=os.path.join(ROOT, "keys"),
                    help="the pinned keys a fetched release's sums are verified against (default: keys/)")
    a = ap.parse_args(argv)
    if a.src and not os.path.isdir(a.src):
        sys.stderr.write("make_embeds: --from %s is not a directory\n" % a.src)
        return 2
    try:
        va.closed_absent()          # a build mode is not something a typo buys: usage-level refusal
    except va.VendorError as e:
        sys.stderr.write("make_embeds: %s\n" % e)
        return 2
    src = os.path.abspath(a.src) if a.src else None
    fails = []
    for step in (lambda: [firmware(src, a.keys_dir)], lambda: in_tree_apps(src), lambda: vendored(a.mirror),
                 lambda: in_tree_themes(src, a.keys_dir)):
        try:
            for ln in step():
                print(ln)
        except EmbedError as e:
            fails.append(str(e))
    for f in fails:
        sys.stderr.write("refused: %s\n" % f)
    if fails:
        return 1
    print("embeds: every embed path filled; next make -C tools/orb-manager manager (or check)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
