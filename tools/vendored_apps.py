#!/usr/bin/env python3
"""vendored_apps.py — the shelf's vendored apps: built elsewhere, held to a manifest here.

A vendored shelf app is a BUILT .orbapp committed under tools/orb-manager/apps/ whose source is
not in this tree (docs/specs/vendored-shelf-design.md): the gallery's lives in a private repo,
under a licence that is not this repo's MIT. Nothing here can rebuild it, so where a source-built
shelf app is held to its source byte for byte (make_factory_apps.py --check), a vendored one is
held to its row in tools/orb-manager/apps/vendored.json:

    {"format": 1, "apps": [{"slug", "version", "sha256", "source", "licence", "os_min"}]}

This module is the one reader and checker of that file. make_factory_apps.py --check runs
verify(); check_app_versions.py and publish_shelf.py read rows with parse_manifest(); and
tools/vendor_app.py writes rows with inspect() and render(). It reads containers with the tree's
own reader (tools/orbapp.py, every CRC) and judges a page region by the SDK's own page rules
(apps/sdk/orbsdk.py), so a vendored file is accepted by exactly what accepts the others.

The tree holds the UNSIGNED build (§5 of the spec): the release's sign job signs every shelf file
once, so a committed file that already ends in a signature trailer is refused.
"""
import hashlib
import importlib.util
import io
import json
import os
import re
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SHELF_REL = os.path.join("tools", "orb-manager", "apps")
MANIFEST_REL = os.path.join(SHELF_REL, "vendored.json")
MANIFEST_GIT = "tools/orb-manager/apps/vendored.json"        # the same path, for `git show`
FORMAT = 1
LICENCE_DEFAULT = "proprietary, free to use with gorb-os"
KEYS = ("slug", "version", "sha256", "source", "licence", "os_min")
TRAILER_MAGIC = b"ORBSIG01"      # tools/orbsign.py's; read here without its crypto imports
VERSION_RE = re.compile(r"^v\d+\.\d+\.\d+$")
OS_MIN_RE = re.compile(r"^v\d{1,2}\.\d{1,2}\.\d{1,2}$")       # orbsdk.manifest's own rule
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
STAMP_RE = re.compile(rb"^window\.__ORB_APP = (\{.*\});\n$", re.S)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


orbapp = _load("orbapp", os.path.join(HERE, "orbapp.py"))
orbsdk = _load("orbsdk", os.path.join(HERE, os.pardir, "apps", "sdk", "orbsdk.py"))


class VendorError(ValueError):
    """A refusal, worded for the person who has to fix it."""


def sha256_hex(b):
    return hashlib.sha256(b).hexdigest()


def stamped(hdr_v, ver):
    """publish_shelf.stamped's rule: the header stamp is the release, or the release plus the
    SDK's +<hash> build tail."""
    return hdr_v == ver or hdr_v.startswith(ver + "+")


def has_trailer(data):
    """True when the bytes end in a signature trailer's magic (signed, or a damaged trailer)."""
    return len(data) >= 16 and data[-8:] == TRAILER_MAGIC


# ---- the manifest ----------------------------------------------------------------------------

def parse_manifest(text, where=MANIFEST_REL):
    """The rows of a manifest's text, each checked on its own; VendorError names the first
    problem. An absent manifest is the caller's business (load() reads it as no rows)."""
    try:
        doc = json.loads(text)
    except ValueError as e:
        raise VendorError("%s is not JSON: %s" % (where, e))
    if not isinstance(doc, dict) or set(doc) != {"format", "apps"}:
        raise VendorError('%s must be {"format": %d, "apps": [...]}' % (where, FORMAT))
    if doc["format"] != FORMAT:
        raise VendorError("%s is format %r; this tree reads format %d" % (where, doc["format"], FORMAT))
    if not isinstance(doc["apps"], list):
        raise VendorError("%s's apps is not a list" % where)
    rows, seen = [], set()
    for i, r in enumerate(doc["apps"]):
        at = "%s row %d" % (where, i + 1)
        if not isinstance(r, dict):
            raise VendorError("%s is not an object" % at)
        if set(r) != set(KEYS):
            raise VendorError("%s carries %s; a row is exactly %s" % (at, ", ".join(sorted(r)), ", ".join(KEYS)))
        try:
            orbapp.check_slug(r["slug"])
        except (ValueError, TypeError) as e:
            raise VendorError("%s: slug %r: %s" % (at, r["slug"], e))
        at = "%s (%s)" % (at, r["slug"])
        if r["slug"] in seen:
            raise VendorError("%s: the slug is listed twice" % at)
        seen.add(r["slug"])
        if not isinstance(r["version"], str) or not VERSION_RE.match(r["version"]):
            raise VendorError("%s: version %r is not vX.Y.Z" % (at, r["version"]))
        if not isinstance(r["sha256"], str) or not SHA_RE.match(r["sha256"]):
            raise VendorError("%s: sha256 is not 64 lower-case hex digits" % at)
        for k in ("source", "licence"):
            if not isinstance(r[k], str) or not r[k].strip():
                raise VendorError("%s: %s is empty; say where the build came from and under what licence" % (at, k))
        if r["os_min"] is not None and (not isinstance(r["os_min"], str) or not OS_MIN_RE.match(r["os_min"])):
            raise VendorError("%s: os_min %r is neither null nor a release like v1.9.0" % (at, r["os_min"]))
        rows.append(dict(r))
    return rows


def load(root):
    """The working tree's rows; no manifest file is no vendored apps."""
    path = os.path.join(root, MANIFEST_REL)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return parse_manifest(f.read())


def render(rows):
    """The manifest's canonical text: rows by slug, keys in KEYS order, two-space indent."""
    out = {"format": FORMAT,
           "apps": [{k: r[k] for k in KEYS} for r in sorted(rows, key=lambda r: r["slug"])]}
    return json.dumps(out, indent=2, ensure_ascii=False) + "\n"


# ---- one container ---------------------------------------------------------------------------

def _region(slug, region):
    """The region's stamp, judged by the SDK's page rules: a zip with no comment whose members
    all read back, orb-app.js stored, every page/ member deflated under a path the orb serves.
    Returns (stamp dict, has_page)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(region))
    except zipfile.BadZipFile as e:
        raise VendorError("%s's editor region is not a zip: %s" % (slug, e))
    if zf.comment:
        raise VendorError("%s's editor region ends in a comment, which the orb's reader refuses" % slug)
    page, stamp = False, None
    for info in zf.infolist():
        try:
            data = zf.read(info)
        except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as e:
            raise VendorError("%s's region member %s does not read back: %s" % (slug, info.filename, e))
        if info.filename.startswith("page/"):
            if info.compress_type != zipfile.ZIP_DEFLATED:
                raise VendorError("%s's page member %s is not deflated, the one kind the orb serves"
                                  % (slug, info.filename))
            if not orbsdk.page_path_ok(info.filename[len("page/"):]) or \
                    len(info.filename) > orbsdk.PAGE_MEMBER_MAX:
                raise VendorError("%s's page member %s is not a path the orb serves" % (slug, info.filename))
            page = True
        elif info.filename == "orb-app.js":
            if info.compress_type != zipfile.ZIP_STORED:
                raise VendorError("%s's orb-app.js is not stored" % slug)
            m = STAMP_RE.match(data)
            try:
                stamp = json.loads(m.group(1)) if m else None
            except ValueError:
                stamp = None
            if not isinstance(stamp, dict):
                raise VendorError("%s's orb-app.js is not the SDK's stamp" % slug)
    if stamp is None:
        raise VendorError("%s's editor region carries no orb-app.js stamp" % slug)
    if len(zf.infolist()) > 0 and int.from_bytes(region[-10:-6], "little") > orbsdk.PAGE_CD_MAX:
        raise VendorError("%s's region file list is longer than the orb reads in one piece" % slug)
    return stamp, page


def inspect(data, name="the container"):
    """What a vendored row is made of, read out of the bytes alone: slug, the header stamp, its
    release (stamp minus the build tail), serial, os_min (region stamp, or None), and whether
    the region carries a page or an editor. VendorError for a file the tree's reader refuses,
    and for a signed one (the tree holds the unsigned build)."""
    if has_trailer(data):
        raise VendorError("%s ends in a signature trailer: the shelf holds the UNSIGNED build "
                          "and the release signs it (vendor_app.py --strip-signature drops a "
                          "well-formed trailer)" % name)
    try:
        h = orbapp.parse_header(data)
    except ValueError as e:
        raise VendorError("%s is not an app this tree reads: %s" % (name, e))
    slug = h["slug"]
    with tempfile.TemporaryDirectory(prefix="vendored.") as td:
        path = os.path.join(td, (slug or "unnamed") + orbapp.EXT)
        with open(path, "wb") as f:
            f.write(data)
        try:
            h, _st, _g, _a = orbapp.read_container(path)
        except ValueError as e:
            raise VendorError("%s does not read back with tools/orbapp.py: %s" % (name, e))
    ver = h["version"]
    if not ver:
        raise VendorError("%s carries no version stamp" % name)
    base = ver.split("+")[0]
    out = {"slug": slug, "stamp": ver, "version": base, "serial": h["serial"],
           "os_min": None, "page": False, "editor": False}
    if h.get("editor_size"):
        stamp, page = _region(slug, h["editor"])
        if stamp.get("slug") != slug or stamp.get("version") != base:
            raise VendorError("%s's region stamp names %s %s, the header %s %s"
                              % (name, stamp.get("slug"), stamp.get("version"), slug, base))
        out["os_min"] = stamp.get("os_min")
        out["page"] = page
        out["editor"] = "editor.json" in zipfile.ZipFile(io.BytesIO(h["editor"])).namelist()
    return out


def check_row(row, data, name):
    """Every refusal a committed file can earn against its own row; returns the inspect()
    answer when it agrees."""
    got = sha256_hex(data)
    if got != row["sha256"]:
        raise VendorError("%s's sha256 is %s and vendored.json says %s: the bytes moved — "
                          "re-vendor it with tools/vendor_app.py" % (name, got, row["sha256"]))
    info = inspect(data, name)
    if info["slug"] != row["slug"]:
        raise VendorError("%s's header names slug %r, its row %r" % (name, info["slug"], row["slug"]))
    if not stamped(info["stamp"], row["version"]):
        raise VendorError("%s is stamped %s and vendored.json says %s" % (name, info["stamp"], row["version"]))
    if info["serial"] != orbapp.serial_of_version(row["version"]):
        raise VendorError("%s's serial %d is not %s's" % (name, info["serial"], row["version"]))
    if info["os_min"] != row["os_min"]:
        raise VendorError("%s's region says os_min %s and vendored.json says %s"
                          % (name, info["os_min"], row["os_min"]))
    return info


# ---- the whole shelf -------------------------------------------------------------------------

def tree_slugs(root):
    """Every in-tree app's slug (apps/<slug>/app.json), shelf or not."""
    d = os.path.join(root, "apps")
    if not os.path.isdir(d):
        return set()
    return {s for s in os.listdir(d) if os.path.isfile(os.path.join(d, s, "app.json"))}


def verify(root, built):
    """Every refusal for the vendored half of the shelf, as sentences (empty when it holds).
    `built` is the set of slugs whose shelf file is built from source here; a shelf file that is
    neither built nor vendored is a vendored file without its row."""
    errs = []
    try:
        rows = load(root)
    except VendorError as e:
        return [str(e)]
    in_tree = tree_slugs(root)
    named = {r["slug"] for r in rows}
    shelf = os.path.join(root, SHELF_REL)
    files = sorted(f for f in (os.listdir(shelf) if os.path.isdir(shelf) else [])
                   if f.endswith(orbapp.EXT))
    for f in files:
        slug = f[:-len(orbapp.EXT)]
        if slug not in built and slug not in named:
            errs.append("%s/%s is built from no source in apps/ and has no row in vendored.json: "
                        "vendor it with tools/vendor_app.py, or delete it" % (SHELF_REL, f))
    for r in rows:
        name = "%s/%s%s" % (SHELF_REL, r["slug"], orbapp.EXT)
        if r["slug"] in in_tree:
            errs.append("vendored.json lists %s, which is also apps/%s/ in this tree: one slug, "
                        "one app — a source-built app is never vendored" % (r["slug"], r["slug"]))
            continue
        path = os.path.join(root, name)
        if not os.path.exists(path):
            errs.append("vendored.json lists %s, and %s is missing" % (r["slug"], name))
            continue
        with open(path, "rb") as fh:
            data = fh.read()
        try:
            check_row(r, data, name)
        except VendorError as e:
            errs.append(str(e))
    return errs


# ---- the notice a hub package carries --------------------------------------------------------

def notice(root):
    """NOTICE, then the vendored apps this tree's Orb Manager embeds, one per line: a package
    carries no vendored.json, so the licences it names travel in NOTICE.txt (packaging/dist.sh)."""
    with open(os.path.join(root, "NOTICE"), encoding="utf-8") as f:
        text = f.read().rstrip("\n") + "\n"
    rs = load(root)
    text += "\nVendored shelf apps embedded in this build:\n"
    if not rs:
        text += "  none\n"
    for r in rs:
        text += "  %s %s — %s; licence: %s\n" % (r["slug"], r["version"], r["source"], r["licence"])
    return text


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--notice"]:
        try:
            sys.stdout.write(notice(os.path.normpath(os.path.join(HERE, os.pardir))))
        except (OSError, VendorError) as e:
            sys.stderr.write("vendored_apps: %s\n" % e)
            sys.exit(1)
        sys.exit(0)
    sys.stderr.write("usage: vendored_apps.py --notice   (the checks run from make_factory_apps.py --check)\n")
    sys.exit(2)
