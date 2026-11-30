#!/usr/bin/env python3
"""vendored_apps.py — the shelf's vendored apps: built elsewhere, held to a manifest here.

A vendored shelf app is a BUILT .orbapp in tools/orb-manager/apps/ (a gitignored embed path
since the release flow, filled by `make embeds`) whose source is not in this tree (docs/specs/vendored-shelf-design.md): the gallery's lives in a private repo,
under a licence that is not this repo's MIT. Nothing here can rebuild it, so where a source-built
shelf app is held to its source byte for byte (make_factory_apps.py --check), a vendored one is
held to its row in tools/orb-manager/apps/vendored.json (format 2, docs/specs/release-flow-design.md
§3.2):

    {"format": 2, "apps": [{"slug", "version", "sha256", "release", "commit", "mirror", "notices",
                            "editor_modules", "licence", "os_min"}]}

A row is a PIN, not a description of a committed file: since the release flow the repository commits
no built binary (release-flow §4), and the bytes a row names are fetched from the public mirror (the
`vendored-shelf` prerelease, `mirror` is the asset's name there) by tools/vendor_app.py
--fetch-pinned and held to `sha256`, the hash of the UNSIGNED build. `release` is the orb-apps tag
(`<slug>-vX.Y.Z`) and `commit` the orb-apps commit it names; the human `source` line NOTICE.txt
prints is derived from those two (source_of). `notices` is the mirror's NOTICES file for that release
({"mirror", "sha256"}), or null for a release that published none (the v1.9.5 builds predate them).
`editor_modules` lists the module files the container's editor region carries, so the closed-path
guard (tools/check_closed_paths.py) knows them with no container in the tree; every fetch holds the
row to the region's real list. Format 1 rows (`source` in place of release/commit/mirror/notices/
editor_modules) are still READ for history (parse_manifest(..., formats=READ_FORMATS)), never written.

This module is the one reader and checker of that file. make_factory_apps.py --check runs
verify(); check_app_versions.py and publish_shelf.py read rows with parse_manifest(); and
tools/vendor_app.py writes rows with inspect() and render(). It reads containers with the tree's
own reader (tools/orbapp.py, every CRC) and judges a page region by the SDK's own page rules
(apps/sdk/orbsdk.py), so a vendored file is accepted by exactly what accepts the others.

A vendored app's default theme is held the same way to its row in the sibling manifest
tools/orb-manager/themes/vendored.json (docs/specs/apps-split-design.md §3): verify_themes(),
run by rebake_shelf.py --check, and vendor_app.py --theme writes those rows.

A committed shelf file is the build, unsigned between releases or as the release signed it (§5 of
the spec, as amended for v1.9.1): the release's sign job signs every shelf file with the release
key and the release commit carries those signed bytes. release_body() is the one judge of a
trailer: a file that ends in one must carry a release-role signature that verifies against
keys/release/ (tools/orbsign.py's own check), and everything this tree holds a shelf file to — its
source build, its row's sha256, its stamp — is then held against the body under it. A damaged,
tampered or untrusted trailer, or one signed by a key of another role, is refused.
"""
import hashlib
import importlib.util
import io
import json
import os
import posixpath
import re
import struct
import sys
import tempfile
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SHELF_REL = os.path.join("tools", "orb-manager", "apps")
MANIFEST_REL = os.path.join(SHELF_REL, "vendored.json")
MANIFEST_GIT = "tools/orb-manager/apps/vendored.json"        # the same path, for `git show`
FORMAT = 2
READ_FORMATS = (1, 2)            # what a reader of an older commit's manifest accepts
LICENCE_DEFAULT = "proprietary, free to use with gorb-os"
THEME_LICENCE_DEFAULT = ("the theme (its design and art): CC0 1.0, shared by @gregtakacs on Orb Studio; "
                         "the app's code stays proprietary, free to use with gorb-os")
KEYS_V1 = ("slug", "version", "sha256", "source", "licence", "os_min")
KEYS = ("slug", "version", "sha256", "release", "commit", "mirror", "notices", "editor_modules",
        "licence", "os_min")
NOTICES_KEYS = ("mirror", "sha256")
ORB_APPS = "gregtakacs/orb-apps"  # where every vendored release is built (source_of)
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
MODULE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.js$")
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


def unsigned_body(data):
    """The bytes under a structurally well-formed trailer (its block length in range and its CRC
    good), else the bytes themselves. No signature is verified here: this is for comparing two
    builds (check_app_versions.py), never for accepting one — release_body() accepts."""
    if not has_trailer(data):
        return data
    n = len(data)
    block_len = struct.unpack_from("<I", data, n - 16)[0]
    crc = struct.unpack_from("<I", data, n - 12)[0]
    if block_len < 16 or block_len >= n or \
            (zlib.crc32(data[n - block_len:n - 16]) & 0xFFFFFFFF) != crc:
        return data
    return data[:n - block_len]


RELEASE_ROLE = 1                 # orbsign.ROLE_NAMES: the release key signs the shelf
KEYS_REL = "keys"


def release_body(data, name, root):
    """The build a committed shelf file carries: the bytes themselves when unsigned, or the body
    under a trailer whose signature is the RELEASE key's (keys/release/ under `root`), checked by
    tools/orbsign.py's app_check — the reference checker the orb's C twin is held to. Every other
    trailer is a VendorError: damaged, tampered, from no key this tree pins, or a trusted key of
    another role (an app or fleet key never signs the built-in shelf)."""
    if not has_trailer(data):
        return data
    try:
        orbsign = _load("orbsign", os.path.join(HERE, "orbsign.py"))
    except ImportError as e:
        raise VendorError("%s ends in a signature trailer, and checking it needs tools/orbsign.py "
                          "with the cryptography package (%s)" % (name, e))
    keys = orbsign.load_role_keys(os.path.join(root, KEYS_REL))
    try:
        v = orbsign.app_check(data, keys)
    except orbsign.Verdict as e:
        v = e
    if v.word != "ok":
        raise VendorError("%s ends in a signature trailer that is not the release's: %s — commit "
                          "the unsigned build, or the release's own signed bytes"
                          % (name, orbsign.fmt_verdict(v)))
    if v.role != RELEASE_ROLE:
        raise VendorError("%s is signed by the %s key %s, and only the release key signs the "
                          "built-in shelf" % (name, orbsign.ROLE_NAMES.get(v.role, "?"), v.key_id.hex()))
    body_len, _recs = orbsign.parse_app_trailer(data)
    return data[:body_len]


# ---- the manifest ----------------------------------------------------------------------------

def release_of(slug, version):
    """The orb-apps release tag of one app version: `<slug>-vX.Y.Z` (orb-apps build.yml's rule)."""
    return "%s-%s" % (slug, version)


def mirror_app(slug, version):
    """The asset names on the `vendored-shelf` prerelease (release-flow §14): app, default
    theme and notices of one release."""
    return "%s-%s.orbapp" % (slug, version)


def mirror_theme(app, version):
    return "%s-%s-scope.orbtheme" % (app, version)


def mirror_notices(slug, version):
    return "%s-%s-NOTICES.txt" % (slug, version)


def source_of(row):
    """The human line NOTICE.txt prints for a row: a format 1 row's own `source`, else derived
    from the pin (`gregtakacs/orb-apps radar-v1.9.5 (be8a1e3)`)."""
    if row.get("source"):
        return row["source"]
    return "%s %s (%s)" % (ORB_APPS, row["release"], row["commit"][:7])


def _check_v2(r, at):
    """The format 2 fields of one app row (slug and version already checked)."""
    if r["release"] != release_of(r["slug"], r["version"]):
        raise VendorError("%s: release %r is not %s, the orb-apps tag of %s %s"
                          % (at, r["release"], release_of(r["slug"], r["version"]), r["slug"], r["version"]))
    if not isinstance(r["commit"], str) or not COMMIT_RE.match(r["commit"]):
        raise VendorError("%s: commit is not the full 40-hex orb-apps commit the tag names" % at)
    if r["mirror"] != mirror_app(r["slug"], r["version"]):
        raise VendorError("%s: mirror %r is not %s, the vendored-shelf asset of %s"
                          % (at, r["mirror"], mirror_app(r["slug"], r["version"]), r["release"]))
    n = r["notices"]
    if n is not None:
        if not isinstance(n, dict) or set(n) != set(NOTICES_KEYS):
            raise VendorError("%s: notices is neither null nor exactly {%s}" % (at, ", ".join(NOTICES_KEYS)))
        if n["mirror"] != mirror_notices(r["slug"], r["version"]):
            raise VendorError("%s: notices mirror %r is not %s"
                              % (at, n["mirror"], mirror_notices(r["slug"], r["version"])))
        if not isinstance(n["sha256"], str) or not SHA_RE.match(n["sha256"]):
            raise VendorError("%s: notices sha256 is not 64 lower-case hex digits" % at)
    mods = r["editor_modules"]
    if not isinstance(mods, list) or not all(isinstance(m, str) and MODULE_RE.match(m) for m in mods):
        raise VendorError("%s: editor_modules is not a list of module file names like radar-editor.js" % at)
    if mods != sorted(set(mods)):
        raise VendorError("%s: editor_modules must be sorted, each name once" % at)


def parse_manifest(text, where=MANIFEST_REL, formats=(FORMAT,)):
    """The rows of a manifest's text, each checked on its own; VendorError names the first
    problem. An absent manifest is the caller's business (load() reads it as no rows).
    `formats` is what the caller reads: the working tree's manifest is format 2 only; a reader of
    an older commit's (ruling 39, publish_shelf, the closed-path guard's history) passes
    READ_FORMATS, and a format 1 row comes back with its own keys (no release, no
    editor_modules: callers use .get)."""
    try:
        doc = json.loads(text)
    except ValueError as e:
        raise VendorError("%s is not JSON: %s" % (where, e))
    if not isinstance(doc, dict) or set(doc) != {"format", "apps"}:
        raise VendorError('%s must be {"format": %d, "apps": [...]}' % (where, FORMAT))
    if doc["format"] not in formats:
        raise VendorError("%s is format %r; this tree reads format %s"
                          % (where, doc["format"], " or ".join(str(f) for f in formats)))
    keys = KEYS if doc["format"] == 2 else KEYS_V1
    if not isinstance(doc["apps"], list):
        raise VendorError("%s's apps is not a list" % where)
    rows, seen = [], set()
    for i, r in enumerate(doc["apps"]):
        at = "%s row %d" % (where, i + 1)
        if not isinstance(r, dict):
            raise VendorError("%s is not an object" % at)
        if set(r) != set(keys):
            raise VendorError("%s carries %s; a row is exactly %s" % (at, ", ".join(sorted(r)), ", ".join(keys)))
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
        for k in (("source", "licence") if doc["format"] == 1 else ("licence",)):
            if not isinstance(r[k], str) or not r[k].strip():
                raise VendorError("%s: %s is empty; say where the build came from and under what licence" % (at, k))
        if doc["format"] == 2:
            _check_v2(r, at)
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
    and for a signed one (a committed file comes here through release_body)."""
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


def editor_modules(data):
    """The module files a container's editor region carries (its .js members that are neither
    the SDK's stamp nor a page file), as a sorted list; an unreadable container carries none
    here (inspect() refuses it on its own). The closed-path guard's fourth rule names these, and
    a format 2 row carries them so the guard needs no container in the tree."""
    try:
        h = orbapp.parse_header(data)
        if not h.get("editor_size"):
            return []
        region = data[h["editor_off"]:h["editor_off"] + h["editor_size"]]
        names = zipfile.ZipFile(io.BytesIO(region)).namelist()
    except (ValueError, KeyError, zipfile.BadZipFile):
        return []
    return sorted({posixpath.basename(n) for n in names
                   if n.endswith(".js") and n != "orb-app.js" and not n.startswith("page/")})


def check_row(row, data, name, root=None):
    """Every refusal a committed file can earn against its own row; returns the inspect()
    answer when it agrees. With `root`, a release-signed file is judged by its body (the row's
    sha256 is the unsigned build's, the bytes the release signs); without it a trailer is refused."""
    if root is not None:
        data = release_body(data, name, root)
    got = sha256_hex(data)
    if got != row["sha256"]:
        raise VendorError("%s's sha256 is %s and vendored.json says %s: the bytes moved — fetch "
                          "it again by its pin (make embeds), or pin the new release with "
                          "tools/vendor_app.py --fetch" % (name, got, row["sha256"]))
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
    if "editor_modules" in row and editor_modules(data) != row["editor_modules"]:
        raise VendorError("%s's editor region carries modules %s and vendored.json says %s: the "
                          "closed-path guard reads the row, so the row must name them all"
                          % (name, editor_modules(data) or "none", row["editor_modules"] or "none"))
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
            errs.append("vendored.json lists %s, and %s is missing: run make embeds (vendor_app.py "
                        "--fetch-pinned fetches it by its pin)" % (r["slug"], name))
            continue
        with open(path, "rb") as fh:
            data = fh.read()
        try:
            check_row(r, data, name, root)
        except VendorError as e:
            errs.append(str(e))
    return errs


# ---- vendored default themes -----------------------------------------------------------------
#
# A vendored app's shelf default theme is a BUILT .orbtheme committed under
# tools/orb-manager/themes/, baked in the app's own repository by the editor inside the vendored
# container, and held to its row in the sibling manifest tools/orb-manager/themes/vendored.json
# (docs/specs/apps-split-design.md §3; format 2 since the release flow, release-flow-design §3.2):
#
#     {"format": 2, "themes": [{"file", "app", "app_version", "sha256", "release", "mirror",
#                               "source", "licence"}]}
#
# Like an app row, a theme row is a pin: `mirror` names the `vendored-shelf` asset
# (`<app>-<app_version>-scope.orbtheme`) that vendor_app.py --fetch-pinned fetches into the embed path,
# `release` the orb-apps tag it came with. `source` stays free text: a theme's provenance can say
# more than its tag (pomodoro's default was re-baked as a design of its own).
#
# A sibling, not a second format of apps/vendored.json, so every app check above is untouched;
# not an .orbtheme, so the hub's //go:embed never carries it.

THEMES_REL = os.path.join("tools", "orb-manager", "themes")
THEMES_MANIFEST_REL = os.path.join(THEMES_REL, "vendored.json")
THEME_KEYS_V1 = ("file", "app", "app_version", "sha256", "source", "licence")
THEME_KEYS = ("file", "app", "app_version", "sha256", "release", "mirror", "source", "licence")
THEME_EXT = ".orbtheme"
THEME_FILE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*\.orbtheme$")
_ORBBUNDLE = []


def orbbundle():
    """tools/orbbundle.py, loaded on first use: only the theme checks need it (it imports
    orbtheme and theme_schema from beside it)."""
    if not _ORBBUNDLE:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import orbbundle as ob          # noqa: E402
        _ORBBUNDLE.append(ob)
    return _ORBBUNDLE[0]


def parse_themes(text, where=THEMES_MANIFEST_REL, formats=(FORMAT,)):
    """The rows of a theme manifest's text, each checked on its own; VendorError names the
    first problem. `formats` as parse_manifest's."""
    try:
        tdoc = json.loads(text)
    except ValueError as e:
        raise VendorError("%s is not JSON: %s" % (where, e))
    if not isinstance(tdoc, dict) or set(tdoc) != {"format", "themes"}:
        raise VendorError('%s must be {"format": %d, "themes": [...]}' % (where, FORMAT))
    if tdoc["format"] not in formats:
        raise VendorError("%s is format %r; this tree reads format %s"
                          % (where, tdoc["format"], " or ".join(str(f) for f in formats)))
    keys = THEME_KEYS if tdoc["format"] == 2 else THEME_KEYS_V1
    if not isinstance(tdoc["themes"], list):
        raise VendorError("%s's themes is not a list" % where)
    rows, files, apps = [], set(), set()
    for i, r in enumerate(tdoc["themes"]):
        at = "%s row %d" % (where, i + 1)
        if not isinstance(r, dict):
            raise VendorError("%s is not an object" % at)
        if set(r) != set(keys):
            raise VendorError("%s carries %s; a row is exactly %s"
                              % (at, ", ".join(sorted(r)), ", ".join(keys)))
        if not isinstance(r["file"], str) or not THEME_FILE_RE.match(r["file"]):
            raise VendorError("%s: file %r is not a bare name like weather-scope.orbtheme" % (at, r["file"]))
        at = "%s (%s)" % (at, r["file"])
        if r["file"] in files:
            raise VendorError("%s: the file is listed twice" % at)
        files.add(r["file"])
        try:
            orbapp.check_slug(r["app"])
        except (ValueError, TypeError) as e:
            raise VendorError("%s: app %r: %s" % (at, r["app"], e))
        if r["app"] in apps:
            raise VendorError("%s: %s already has a vendored default, and the shelf has one default "
                              "per app" % (at, r["app"]))
        apps.add(r["app"])
        if not isinstance(r["app_version"], str) or not VERSION_RE.match(r["app_version"]):
            raise VendorError("%s: app_version %r is not vX.Y.Z" % (at, r["app_version"]))
        if not isinstance(r["sha256"], str) or not SHA_RE.match(r["sha256"]):
            raise VendorError("%s: sha256 is not 64 lower-case hex digits" % at)
        for k in ("source", "licence"):
            if not isinstance(r[k], str) or not r[k].strip():
                raise VendorError("%s: %s is empty; say where the build came from and under what licence"
                                  % (at, k))
        if tdoc["format"] == 2:
            if r["release"] != release_of(r["app"], r["app_version"]):
                raise VendorError("%s: release %r is not %s, the orb-apps tag its design was made with"
                                  % (at, r["release"], release_of(r["app"], r["app_version"])))
            if r["mirror"] != mirror_theme(r["app"], r["app_version"]):
                raise VendorError("%s: mirror %r is not %s, the vendored-shelf asset of %s"
                                  % (at, r["mirror"], mirror_theme(r["app"], r["app_version"]), r["release"]))
        rows.append(dict(r))
    return rows


def load_themes(root):
    """The working tree's theme rows; no theme manifest is no vendored themes."""
    path = os.path.join(root, THEMES_MANIFEST_REL)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return parse_themes(f.read())


def render_themes(rows):
    """The theme manifest's canonical text: rows by file, keys in THEME_KEYS order."""
    out = {"format": FORMAT,
           "themes": [{k: r[k] for k in THEME_KEYS} for r in sorted(rows, key=lambda r: r["file"])]}
    return json.dumps(out, indent=2, ensure_ascii=False) + "\n"


def inspect_theme(data, name="the theme"):
    """(section slug, the design's app, the design's appVersion without its +build tail) read
    out of a theme's bytes by the tree's own reader: every header, region, blob and bank CRC,
    exactly one section. VendorError for a file it refuses and for one with no readable design
    (without one, nothing says which editor made it)."""
    ob = orbbundle()
    with tempfile.TemporaryDirectory(prefix="vendored.") as td:
        path = os.path.join(td, "t" + THEME_EXT)
        with open(path, "wb") as f:
            f.write(data)
        try:
            _h, secs = ob.read_bundle(path, theme=True)
        except (ValueError, KeyError, IndexError, struct.error) as e:
            raise VendorError("%s is not a theme this tree reads: %s" % (name, e))
    slug = secs[0]["blob"]["slug"]
    d, why = ob.read_design(data)
    if d is None:
        raise VendorError("%s carries no design to say which editor made it: %s" % (name, why))
    try:
        design = json.loads(d.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        design = None
    if not isinstance(design, dict):
        raise VendorError("%s's design is not a JSON object" % name)
    v = design.get("appVersion")
    return slug, design.get("app"), (str(v).split("+")[0] if v else None)


def check_theme_row(row, data, name, app_rows):
    """Every refusal a committed vendored theme can earn against its own row and against the
    vendored app it themes (`app_rows`: apps/vendored.json's rows)."""
    tgot = sha256_hex(data)
    if tgot != row["sha256"]:
        raise VendorError("%s's sha256 is %s and themes/vendored.json says %s: the bytes moved — "
                          "fetch it again by its pin (make embeds), or pin the new release with "
                          "tools/vendor_app.py --fetch" % (name, tgot, row["sha256"]))
    slug, app, made = inspect_theme(data, name)
    if slug != row["app"]:
        raise VendorError("%s themes app %r and its row says %r" % (name, slug, row["app"]))
    if app != row["app"]:
        raise VendorError("%s's design names app %r and its row says %r" % (name, app, row["app"]))
    if made != row["app_version"]:
        raise VendorError("%s's design was made with %s %s and its row says %s"
                          % (name, row["app"], made or "no release", row["app_version"]))
    a = next((r for r in app_rows if r["slug"] == row["app"]), None)
    if a is None:
        raise VendorError("themes/vendored.json lists %s for %s, which has no row in apps/vendored.json: "
                          "a vendored default themes a vendored app" % (row["file"], row["app"]))
    if a["version"] != row["app_version"]:
        raise VendorError("%s was made with another editor: %s %s, and the shelf's %s is %s — re-bake it "
                          "with that release and vendor the two together"
                          % (row["file"], row["app"], row["app_version"], row["app"], a["version"]))
    return slug


def default_files(source_defaults):
    """Every file rebake_shelf.DEFAULTS names, flat (an app maps to a list of its defaults)."""
    return {f for v in source_defaults.values() for f in ([v] if isinstance(v, str) else v)}


def verify_themes(root, source_defaults):
    """Every refusal for the vendored half of the shelf's default themes, as sentences (empty
    when it holds). `source_defaults` maps each source-built app to its defaults' files
    (rebake_shelf.DEFAULTS, two per app since §72), which rebake_shelf judges against the app's
    version.txt."""
    try:
        rows = load_themes(root)
        app_rows = load(root)
    except VendorError as e:
        return [str(e)]
    errs = []
    in_tree = tree_slugs(root)
    named = {r["file"] for r in rows}
    source_files = default_files(source_defaults)
    shelf = os.path.join(root, THEMES_REL)
    files = sorted(f for f in (os.listdir(shelf) if os.path.isdir(shelf) else []) if f.endswith(THEME_EXT))
    for f in files:
        if f not in named and f not in source_files:
            errs.append("%s/%s is no source app's default and has no row in themes/vendored.json: "
                        "vendor it with tools/vendor_app.py --theme, or delete it" % (THEMES_REL, f))
    for r in rows:
        name = "%s/%s" % (THEMES_REL, r["file"])
        if r["app"] in in_tree or r["app"] in source_defaults:
            errs.append("themes/vendored.json lists %s for %s, which is a source app of this tree: one "
                        "slug, one home — its default is baked here (rebake_shelf.py)" % (r["file"], r["app"]))
            continue
        if r["file"] in source_files:
            errs.append("themes/vendored.json lists %s, a source app's default: one file, one home" % r["file"])
            continue
        path = os.path.join(root, name)
        if not os.path.exists(path):
            errs.append("themes/vendored.json lists %s, and %s is missing: run make embeds (vendor_app.py "
                        "--fetch-pinned fetches it by its pin)" % (r["file"], name))
            continue
        with open(path, "rb") as fh:
            data = fh.read()
        try:
            check_theme_row(r, data, name, app_rows)
        except VendorError as e:
            errs.append(str(e))
    return errs


# ---- the notice a hub package carries --------------------------------------------------------

def notice(root):
    """NOTICE, then the vendored apps and the vendored default themes this tree's Orb Manager
    embeds, one per line: a package carries neither vendored.json, so the licences they name
    travel in NOTICE.txt (packaging/dist.sh)."""
    with open(os.path.join(root, "NOTICE"), encoding="utf-8") as f:
        text = f.read().rstrip("\n") + "\n"
    rs = load(root)
    text += "\nVendored shelf apps embedded in this build:\n"
    if not rs:
        text += "  none\n"
    for r in rs:
        text += "  %s %s — %s; licence: %s\n" % (r["slug"], r["version"], source_of(r), r["licence"])
    ts = load_themes(root)
    text += "\nVendored default themes embedded in this build:\n"
    if not ts:
        text += "  none\n"
    for r in ts:
        text += "  %s (%s %s) — %s; licence: %s\n" % (r["file"], r["app"], r["app_version"],
                                                     r["source"], r["licence"])
    return text


# ---- the pins alone (release-flow preflight) -------------------------------------------------

def mirror_names(rows, trows):
    """Every vendored-shelf asset name the pins need, as (name, which row) pairs."""
    out = []
    for r in rows:
        out.append((r["mirror"], "apps/vendored.json %s" % r["slug"]))
        if r.get("notices"):
            out.append((r["notices"]["mirror"], "apps/vendored.json %s notices" % r["slug"]))
    for t in trows:
        out.append((t["mirror"], "themes/vendored.json %s" % t["file"]))
    return out


def asset_names(text, where):
    """The asset names in a `gh release view vendored-shelf --json assets` dump ({"assets":
    [{"name": ...}, ...]}), or a bare list of such objects."""
    try:
        doc = json.loads(text)
    except ValueError as e:
        raise VendorError("%s is not JSON: %s" % (where, e))
    items = doc.get("assets") if isinstance(doc, dict) else doc
    if not isinstance(items, list) or not all(isinstance(a, dict) and isinstance(a.get("name"), str)
                                              for a in items):
        raise VendorError('%s is not a `gh release view --json assets` dump ({"assets": [{"name": ...}]})' % where)
    return {a["name"] for a in items}


def check_pins(root, assets=None):
    """Every refusal of the pins alone, no bytes needed (release-flow §2.2 preflight): both
    manifests parse as format 2, no vendored slug is an in-tree app, every theme row themes a
    vendored app at that app's version, and — with `assets`, the set of names on the
    vendored-shelf prerelease — every mirror name a row needs is there."""
    try:
        rows = load(root)
        trows = load_themes(root)
    except VendorError as e:
        return [str(e)]
    errs = []
    in_tree = tree_slugs(root)
    for slug in sorted(in_tree & {r["slug"] for r in rows}):
        errs.append("vendored.json lists %s, which is also apps/%s/ in this tree: one slug, one app"
                    % (slug, slug))
    by_slug = {r["slug"]: r for r in rows}
    for t in trows:
        a = by_slug.get(t["app"])
        if a is None:
            errs.append("themes/vendored.json lists %s for %s, which has no row in apps/vendored.json"
                        % (t["file"], t["app"]))
        elif a["version"] != t["app_version"]:
            errs.append("themes/vendored.json pins %s at %s %s, and apps/vendored.json pins %s %s: "
                        "pin the two together (vendor_app.py --fetch)"
                        % (t["file"], t["app"], t["app_version"], t["app"], a["version"]))
    if assets is not None:
        for name, row in mirror_names(rows, trows):
            if name not in assets:
                errs.append("vendored-shelf lacks %s (%s): mirror that release first (Actions -> vendor)"
                            % (name, row))
    return errs


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="vendored_apps.py", description=(
        "The vendored shelf's pins. --notice prints NOTICE plus the vendored rows (packaging/dist.sh); "
        "--check-pins judges both manifests with no bytes (release-flow preflight). The byte checks "
        "run from make_factory_apps.py --check and rebake_shelf.py --check."))
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--notice", action="store_true", help="NOTICE and the vendored rows, for NOTICE.txt")
    g.add_argument("--check-pins", action="store_true", help="both manifests well-formed, format %d" % FORMAT)
    ap.add_argument("--assets", metavar="FILE",
                    help="with --check-pins: a `gh release view vendored-shelf --json assets` dump; every "
                         "row's mirror names must be listed in it")
    ap.add_argument("--root", default=os.path.normpath(os.path.join(HERE, os.pardir)),
                    help="the gorb-os checkout (default: this one)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    if a.assets and not a.check_pins:
        sys.stderr.write("vendored_apps: --assets goes with --check-pins\n")
        return 2
    if a.notice:
        try:
            sys.stdout.write(notice(root))
        except (OSError, VendorError) as e:
            sys.stderr.write("vendored_apps: %s\n" % e)
            return 1
        return 0
    assets = None
    if a.assets:
        try:
            with open(a.assets, encoding="utf-8") as f:
                assets = asset_names(f.read(), a.assets)
        except OSError as e:
            sys.stderr.write("vendored_apps: %s\n" % e)
            return 2
        except VendorError as e:
            sys.stderr.write("refused: %s\n" % e)
            return 1
    errs = check_pins(root, assets)
    for e in errs:
        sys.stderr.write("refused: %s\n" % e)
    if errs:
        return 1
    rows, trows = load(root), load_themes(root)
    print("pins: %d app%s, %d theme%s, format %d%s"
          % (len(rows), "" if len(rows) == 1 else "s", len(trows), "" if len(trows) == 1 else "s", FORMAT,
             "; every mirror name is on vendored-shelf (%d asset%s listed)"
             % (len(assets), "" if len(assets) == 1 else "s") if assets is not None else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
