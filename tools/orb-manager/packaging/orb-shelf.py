#!/usr/bin/env python3
"""orb-shelf.py — the release's shelf file: every shelf app and theme it embeds (release-flow §2.6).

    orb-shelf.py <tag> <out dir> <apps dir> <themes dir>
    orb-shelf.py --check <zip>...

`orb-shelf-<tag>.zip` is the public, signed record of what a release's Orb Manager embeds: the
seven release-signed `.orbapp` and every `.orbtheme` of its shelf (two for each source app since
app-platform-plan §72), flat at the zip's root, and a
manifest `shelf.json` first:

    {"format": 1, "tag": "v1.9.14",
     "apps":   [{"slug", "file", "version", "stamp", "sha256", "body_sha256", "signed"}],
     "themes": [{"file", "sha256"}]}

`sha256` is the file's as shipped (signed), `body_sha256` the build's under any signature
trailer — the hash a vendored pin names and ruling 39 compares (tools/check_app_versions.py
--shelf-ref reads an unpacked copy of this file). `version` is the header stamp's release, `stamp`
the stamp itself (the release plus the SDK's +<hash> build tail). Its uses (docs/specs/
release-flow-design.md §2.6, §4.3, §11.4): the reference for ruling 39 and the shelf job's
bake-or-reuse, and the released bakes `make embeds` falls back to where there is no Docker. The
release's sha256sums.txt and its signature cover it like every other asset; this file signs
nothing and verifies no signature (the seal job does that, with tools/orbsign.py).

The zip is reproducible the way orb-runtimes.py's is: shelf.json first, then apps and themes by
name, one fixed date, one mode, deflate level 9, no extra fields, no comment. Two packs of the same
files give one sha256, and the build proves it by packing twice and comparing.

`--check` re-reads a built file and refuses it, in words: not a plain zip, a folder or a nested
or hostile member name, a member stored other than stored/deflate, a bad CRC, a duplicate name; a
shelf.json that does not parse or is not format 1; a tag that is not the file's; a member the
manifest does not list or a listed file that is missing; a sha256 or body sha256 that differs; an
app whose header slug or stamp is not its entry's. It writes nothing.

Exit 0 ok, 1 refused, 2 usage. Python 3 stdlib plus the tree's own readers (tools/orbapp.py,
tools/vendored_apps.py's trailer parser).
"""
import hashlib
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import zipfile

PROG = "orb-shelf.py"
PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # tools/orb-manager
TOOLS = os.path.dirname(PKG)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


orbapp = _load("orbapp", os.path.join(TOOLS, "orbapp.py"))
vendored_apps = _load("vendored_apps", os.path.join(TOOLS, "vendored_apps.py"))

USAGE = ("usage: orb-shelf.py <tag> <out dir> <apps dir> <themes dir>\n"
         "       orb-shelf.py --check <zip>...\n")
MANIFEST = "shelf.json"
FORMAT = 1
TAG_RE = re.compile(r"^(?:test-)?v[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9]+)?$")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*\.(orbapp|orbtheme)$")
ZIP_NAME_RE = re.compile(r"^orb-shelf-(.+)\.zip$")
FIXED_DATE = (1980, 1, 1, 0, 0, 0)
FILE_MODE = 0o100644 << 16
MAX_ARCHIVE = 256 * 1024 * 1024
APP_KEYS = ("slug", "file", "version", "stamp", "sha256", "body_sha256", "signed")
THEME_KEYS = ("file", "sha256")


class Refuse(ValueError):
    pass


def sha(b):
    return hashlib.sha256(b).hexdigest()


def app_entry(name, data):
    """One app's manifest entry, read out of its bytes by the tree's reader."""
    body = vendored_apps.unsigned_body(data)
    try:
        h = orbapp.parse_header(body)
    except ValueError as e:
        raise Refuse("%s is not an app this tree reads: %s" % (name, e))
    stem = name[:-len(".orbapp")]
    if h["slug"] != stem:
        raise Refuse("%s's header names slug %r: a shelf app is filed under its slug" % (name, h["slug"]))
    stamp = h.get("version") or ""
    if not stamp:
        raise Refuse("%s carries no version stamp" % name)
    return {"slug": h["slug"], "file": name, "version": stamp.split("+")[0], "stamp": stamp,
            "sha256": sha(data), "body_sha256": sha(body), "signed": body is not data}


def manifest_bytes(doc):
    return (json.dumps(doc, indent=2, ensure_ascii=True) + "\n").encode("utf-8")


def zip_bytes(pairs):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as sink:
        for name, blob in pairs:
            info = zipfile.ZipInfo(name, FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = FILE_MODE
            sink.writestr(info, blob, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buf.getvalue()


def files_of(d, ext):
    if not os.path.isdir(d):
        raise Refuse("%s is not a directory" % d)
    out = []
    for n in sorted(os.listdir(d)):
        if not n.endswith(ext):
            continue                            # vendored.json and the like live beside them
        if not NAME_RE.match(n):
            raise Refuse("%s/%s is not a shelf file name (lower-case, digits, _ and -)" % (d, n))
        with open(os.path.join(d, n), "rb") as f:
            out.append((n, f.read()))
    return out


def pack(tag, apps_dir, themes_dir):
    if not TAG_RE.match(tag):
        raise Refuse("%r is not a release tag (vX.Y.Z, vX.Y.Z-N, or test-vX.Y.Z-N)" % tag)
    apps, themes = files_of(apps_dir, ".orbapp"), files_of(themes_dir, ".orbtheme")
    if not apps:
        raise Refuse("%s holds no .orbapp: run make embeds (or the release's shelf job) first" % apps_dir)
    if not themes:
        raise Refuse("%s holds no .orbtheme: run make embeds (or the release's shelf job) first" % themes_dir)
    doc = {"format": FORMAT, "tag": tag,
           "apps": [app_entry(n, b) for n, b in apps],
           "themes": [{"file": n, "sha256": sha(b)} for n, b in themes]}
    return zip_bytes([(MANIFEST, manifest_bytes(doc))] + apps + themes), doc


def build(tag, out_dir, apps_dir, themes_dir):
    blob, doc = pack(tag, apps_dir, themes_dir)
    again, _ = pack(tag, apps_dir, themes_dir)
    if blob != again:
        raise Refuse("two packs of the same files differ: the zip is not reproducible")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "orb-shelf-%s.zip" % tag)
    with tempfile.NamedTemporaryFile(dir=out_dir, delete=False) as f:
        f.write(blob)
    os.replace(f.name, out)
    check_bytes(blob, os.path.basename(out))
    print("%s: %d apps, %d themes, sha256 %s" % (out, len(doc["apps"]), len(doc["themes"]), sha(blob)))


def check_bytes(blob, name):
    """Every refusal of one built file; returns a one-line note when it holds."""
    if len(blob) > MAX_ARCHIVE:
        raise Refuse("the file is %d bytes, over %d" % (len(blob), MAX_ARCHIVE))
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as e:
        raise Refuse("not a zip: %s" % e)
    if zf.comment:
        raise Refuse("the zip carries a comment")
    names = [i.filename for i in zf.infolist()]
    if len(set(names)) != len(names):
        raise Refuse("a member name appears twice")
    members = {}
    for info in zf.infolist():
        n = info.filename
        if n != MANIFEST and not NAME_RE.match(n):
            raise Refuse("member %r is not a flat shelf file name" % n)
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise Refuse("member %s uses compression method %d" % (n, info.compress_type))
        if info.flag_bits & 0x1:
            raise Refuse("member %s is encrypted" % n)
        try:
            members[n] = zf.read(info)
        except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as e:
            raise Refuse("member %s does not read back: %s" % (n, e))
    if MANIFEST not in members:
        raise Refuse("no %s" % MANIFEST)
    if names[0] != MANIFEST:
        raise Refuse("%s is not the first member" % MANIFEST)
    try:
        doc = json.loads(members[MANIFEST].decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise Refuse("%s does not parse: %s" % (MANIFEST, e))
    if not isinstance(doc, dict) or set(doc) != {"format", "tag", "apps", "themes"}:
        raise Refuse("%s is not exactly {format, tag, apps, themes}" % MANIFEST)
    if doc["format"] != FORMAT:
        raise Refuse("%s is format %r; this reads format %d" % (MANIFEST, doc["format"], FORMAT))
    if not isinstance(doc["tag"], str) or not TAG_RE.match(doc["tag"]):
        raise Refuse("%s's tag %r is not a release tag" % (MANIFEST, doc["tag"]))
    m = ZIP_NAME_RE.match(name)
    if m and m.group(1) != doc["tag"]:
        raise Refuse("the file is named for %s and its %s says %s" % (m.group(1), MANIFEST, doc["tag"]))
    listed = set()
    for kind, keys, ext in (("apps", APP_KEYS, ".orbapp"), ("themes", THEME_KEYS, ".orbtheme")):
        if not isinstance(doc[kind], list) or not doc[kind]:
            raise Refuse("%s's %s is not a non-empty list" % (MANIFEST, kind))
        for e in doc[kind]:
            if not isinstance(e, dict) or set(e) != set(keys):
                raise Refuse("an entry of %s's %s is not exactly {%s}" % (MANIFEST, kind, ", ".join(keys)))
            f = e["file"]
            if not isinstance(f, str) or not f.endswith(ext) or not NAME_RE.match(f):
                raise Refuse("%s lists %r under %s" % (MANIFEST, f, kind))
            if f in listed:
                raise Refuse("%s lists %s twice" % (MANIFEST, f))
            listed.add(f)
            if f not in members:
                raise Refuse("%s lists %s, which the zip does not carry" % (MANIFEST, f))
            if sha(members[f]) != e["sha256"]:
                raise Refuse("%s is sha256 %s and %s says %s" % (f, sha(members[f]), MANIFEST, e["sha256"]))
            if kind == "apps":
                want = app_entry(f, members[f])
                for k in APP_KEYS:
                    if want[k] != e[k]:
                        raise Refuse("%s's %s is %r and %s says %r" % (f, k, want[k], MANIFEST, e[k]))
    extra = sorted(set(members) - listed - {MANIFEST})
    if extra:
        raise Refuse("the zip carries %s, which %s does not list" % (", ".join(extra), MANIFEST))
    return "%s: %d apps, %d themes" % (doc["tag"], len(doc["apps"]), len(doc["themes"]))


def check_file(path):
    with open(path, "rb") as f:
        return check_bytes(f.read(), os.path.basename(path))


def main(argv):
    args = argv[1:]
    if args and args[0] == "--check":
        if len(args) < 2:
            sys.stderr.write(USAGE)
            return 2
        rc = 0
        for path in args[1:]:
            try:
                note = check_file(path)
            except (Refuse, OSError) as exc:
                sys.stderr.write("%s: %s: %s\n" % (PROG, path, exc))
                rc = 1
            else:
                sys.stdout.write("ok   %s: %s\n" % (path, note))
        return rc
    if len(args) == 4 and not args[0].startswith("-"):
        try:
            build(*args)
        except Refuse as exc:
            sys.stderr.write("%s: %s\n" % (PROG, exc))
            return 1
        return 0
    sys.stderr.write(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
