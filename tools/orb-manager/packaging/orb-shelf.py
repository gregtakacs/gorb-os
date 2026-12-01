#!/usr/bin/env python3
"""orb-shelf.py — the release's shelf file: its default apps and their themes (release-flow §2.6).

    orb-shelf.py <tag> <out dir> <apps dir> <themes dir>
    orb-shelf.py --check <zip>...

`orb-shelf-<tag>.zip` is the public, signed record of the DEFAULT apps a release's Orb Manager
embeds — the source-built shelf apps of this tree (clock, news, flights) and their themes (owner
ruling, docs/specs/vendored-shelf-design.md §11): a closed app (a row of
`tools/orb-manager/apps/vendored.json`) is built into the hub and ships in no public file, and so
does its default theme (a row of `tools/orb-manager/themes/vendored.json`). `pack` reads both
manifests of this tree and leaves every closed file it is handed out, one line each; what is
packed is the shelf apps flat at the zip's root, and a manifest `shelf.json` first:

    {"format": 1, "tag": "v1.9.14",
     "apps":   [{"slug", "file", "version", "stamp", "sha256", "body_sha256", "signed"}],
     "themes": [{"file", "sha256"}]}

`sha256` is the file's as shipped (signed), `body_sha256` the build's under any signature
trailer — the hash a vendored pin names and ruling 39 compares (tools/check_app_versions.py
--shelf-ref reads an unpacked copy of this file; a CLOSED app is never asked of this zip, since
ruling 39 measures it by the pin of the reference tag's own vendored.json). `version` is the header
stamp's release, `stamp` the stamp itself (the release plus the SDK's +<hash> build tail). Its uses
(docs/specs/release-flow-design.md §2.6, §4.3, §11.4): the reference for ruling 39's open apps and
the shelf job's bake-or-reuse, the default apps the Orb Studio site seeds a new orb with, and the
released bakes `make embeds` falls back to where there is no Docker. The release's sha256sums.txt
and its signature cover it like every other asset; this file signs nothing and verifies no signature
(the seal job does that, with tools/orbsign.py).

The zip is reproducible the way orb-runtimes.py's is: shelf.json first, then the apps by name, then
the themes with each default app's WORN theme ahead of that app's other themes by name (the site
wears the first theme it reads for an app, and tools/rebake_shelf.py's DEFAULTS is the one source of
which theme that is), then any theme that names no default app by name. One fixed date, one mode,
deflate level 9, no extra fields, no comment. Two packs of the same files give one sha256, and the
build proves it by packing twice and comparing. The order is the whole carrier of "worn": the
manifest has no key for it, because the site's reader takes the manifest's four keys exactly.

`--check` re-reads a built file and refuses it, in words: not a plain zip, a folder or a nested
or hostile member name, a member stored other than stored/deflate, a bad CRC, a duplicate name; a
shelf.json that does not parse or is not format 1; a tag that is not the file's; a member the
manifest does not list or a listed file that is missing; a sha256 or body sha256 that differs; an
app whose header slug or stamp is not its entry's. It then re-reads it the way the site does
(`check_site_rules`, the rules of orb-os-net's src/lib/shelf-zip.ts): every closed app and closed
theme refused by name or by header slug, an app that is none of this tree's defaults, a default app
not filed as `<slug>.orbapp`, a version that is not its stamp before the `+`, a third theme for one
app, and a default app whose first theme is not its worn one. Whether an app is release-signed is
not one of them: this file signs nothing, a dry run packs unsigned apps, and the seal job and the
site's reader are where a default app's signature is proven. It writes nothing.

Exit 0 ok, 1 refused, 2 usage. Python 3 stdlib plus the tree's own readers (tools/orbapp.py,
tools/vendored_apps.py's trailer parser, tools/rebake_shelf.py's DEFAULTS, and
tools/make_factory_apps.py's app list).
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
ROOT = os.path.dirname(TOOLS)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


orbapp = _load("orbapp", os.path.join(TOOLS, "orbapp.py"))
vendored_apps = _load("vendored_apps", os.path.join(TOOLS, "vendored_apps.py"))
rebake_shelf = _load("rebake_shelf", os.path.join(TOOLS, "rebake_shelf.py"))
make_factory_apps = _load("make_factory_apps", os.path.join(TOOLS, "make_factory_apps.py"))

USAGE = ("usage: orb-shelf.py <tag> <out dir> <apps dir> <themes dir>\n"
         "       orb-shelf.py --check <zip>...\n"
         "       orb-shelf.py --closed\n")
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
MAX_THEMES = 2                 # the site's SEED_THEMES_PER_APP: a third theme of one app is ignored
                               # there, so it never rides the shelf zip


class Refuse(ValueError):
    pass


def sha(b):
    return hashlib.sha256(b).hexdigest()


# ---- what this tree ships, and what it never ships -------------------------------------------

def closed_app_slugs():
    """Every closed app's slug: a row of this tree's apps/vendored.json. Built into the hub, and it
    ships in no file (docs/specs/vendored-shelf-design.md §11)."""
    return {r["slug"] for r in vendored_apps.load(ROOT)}


def closed_theme_files():
    """Every closed app's default theme's file name: a row of this tree's themes/vendored.json."""
    return {r["file"] for r in vendored_apps.load_themes(ROOT)}


def closed_names():
    """Every closed shelf file name, apps and themes together (orb-web.sh filters on these)."""
    return sorted({"%s.orbapp" % s for s in closed_app_slugs()} | closed_theme_files())


def default_apps():
    """The default apps' slugs: this tree's shelf apps, built from source under apps/."""
    return {s for s, m in make_factory_apps.app_dirs().items() if m.get("shelf")}


def worn_themes():
    """app -> the entry of tools/rebake_shelf.py's DEFAULTS that says which theme the app wears when
    a site first reads the shelf, which is the one source of it and is not copied here. An entry is
    the theme's file name, or a list of the app's theme files (the shape v1916-themes landed) whose
    FIRST entry is the worn one."""
    return {app: entry for app, entry in rebake_shelf.DEFAULTS.items()}


def worn_file(entry):
    """The file name a DEFAULTS entry wears: the entry when it names the file, its first file when it
    is a list (worn first, the second waits on the card)."""
    if isinstance(entry, list):
        return entry[0]
    return entry


def worn_files():
    """app -> the file name of its worn theme, as themes/ holds it."""
    return {app: worn_file(entry) for app, entry in worn_themes().items()}


def theme_app(name, worn):
    """Which default app a theme file themes, judged by its name: an app's worn theme, or a file
    whose name carries the app's slug as a dash-separated word (`clock-phase`, `flights-dusk`).
    None for a theme of another app and for an open theme that names no default app: those carry no
    order of their own and pack last. The site judges a theme by its bytes; the order this gives
    keeps each default app's worn theme ahead of any other theme that could be read as its."""
    stem = name[: -len(".orbtheme")]
    for app, f in worn.items():
        if f == name:
            return app
    for app in default_apps():
        if app in stem.split("-"):
            return app
    return None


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


def shelf_files(d, ext, closed, announce=True):
    """`files_of`, with every closed shelf file left out — one line per file left out, because a
    packer that silently dropped a file is a packer that gets blamed for the missing one."""
    out = []
    for n, blob in files_of(d, ext):
        if n in closed:
            if announce:
                print("left out %s: a closed app is built into Orb Manager and ships in no file" % n)
            continue
        out.append((n, blob))
    return out


def theme_groups(names):
    """app -> the theme files that name it, in the order given, refusing an app with more than
    MAX_THEMES of them. `names` are file names ending `.orbtheme`."""
    worn = worn_files()
    groups = {}
    for n in names:
        app = theme_app(n, worn)
        if app is None:
            continue
        if len(groups.setdefault(app, [])) + 1 > MAX_THEMES:
            raise Refuse("%s has %d themes; the shelf carries at most %d per app (the worn one first)"
                         % (app, len(groups[app]) + 1, MAX_THEMES))
        groups[app].append(n)
    return groups, worn


def theme_order(groups, worn):
    """Refuse a shelf that carries a default app's worn theme anywhere but ahead of that app's other
    themes: the site wears the first theme it reads for an app."""
    for app, group in sorted(groups.items()):
        want = worn[app]
        if want in group and group[0] != want:
            raise Refuse("%s's first theme is %s; its worn theme %s must come first" % (app, group[0], want))


def order_themes(themes):
    """The theme files in the order the zip and shelf.json carry them: for each default app that has
    one, its WORN theme and then that app's other themes by name; then any theme that names no
    default app, by name. The site wears the first theme it reads for an app, so the worn one leads
    (the site lead, 2026-11-30); no manifest key says "worn", because the site's reader takes the
    manifest's keys exactly and order carries it. At most MAX_THEMES per app, and a theme naming no
    default app carries no order of its own."""
    groups, worn = theme_groups([n for n, _ in themes])
    by_app = {app: sorted(g, key=lambda n: (n != worn[app], n)) for app, g in groups.items()}
    theme_order(by_app, worn)
    have = {n for g in groups.values() for n in g}
    names = [n for app in sorted(by_app) for n in by_app[app]]
    names += [n for n, _ in sorted(themes, key=lambda t: t[0]) if n not in have]
    blob = dict(themes)
    return [(n, blob[n]) for n in names]


def pack(tag, apps_dir, themes_dir, announce=True):
    if not TAG_RE.match(tag):
        raise Refuse("%r is not a release tag (vX.Y.Z, vX.Y.Z-N, or test-vX.Y.Z-N)" % tag)
    apps = shelf_files(apps_dir, ".orbapp", {"%s.orbapp" % s for s in closed_app_slugs()}, announce)
    themes = shelf_files(themes_dir, ".orbtheme", closed_theme_files(), announce)
    if not apps:
        raise Refuse("%s holds no .orbapp: run make embeds (or the release's shelf job) first" % apps_dir)
    if not themes:
        raise Refuse("%s holds no .orbtheme: run make embeds (or the release's shelf job) first" % themes_dir)
    want = default_apps()
    have = {n[: -len(".orbapp")] for n, _ in apps}
    for slug in sorted(want - have):
        raise Refuse("%s holds no %s.orbapp: the shelf carries every default app of this tree "
                     "(run make embeds or the release's shelf job first)" % (apps_dir, slug))
    for n, _ in sorted(apps):
        if n[: -len(".orbapp")] not in want:
            raise Refuse("%s/%s is no default app of this tree: orb-shelf carries the default apps and "
                         "their themes, and a closed app is built into Orb Manager" % (apps_dir, n))
    themes = order_themes(themes)
    doc = {"format": FORMAT, "tag": tag,
           "apps": [app_entry(n, b) for n, b in apps],
           "themes": [{"file": n, "sha256": sha(b)} for n, b in themes]}
    return zip_bytes([(MANIFEST, manifest_bytes(doc))] + apps + themes), doc


def build(tag, out_dir, apps_dir, themes_dir):
    blob, doc = pack(tag, apps_dir, themes_dir)
    again, _ = pack(tag, apps_dir, themes_dir, announce=False)
    if blob != again:
        raise Refuse("two packs of the same files differ: the zip is not reproducible")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "orb-shelf-%s.zip" % tag)
    with tempfile.NamedTemporaryFile(dir=out_dir, delete=False) as f:
        f.write(blob)
    os.replace(f.name, out)
    check_file(out)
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
    """`--check`'s two readings of one built file: the site's rules first, then the tree's own
    reading of its bytes and its digests. A file the site could not read, or would wear wrongly, is
    refused before anything is said about the digests in it."""
    with open(path, "rb") as f:
        blob = f.read()
    check_site_rules(blob)
    return check_bytes(blob, os.path.basename(path))


def check_site_rules(blob):
    """The rules the Orb Studio site's own reader holds a shelf to (orb-os-net
    src/lib/shelf-zip.ts, the reader of the release pull), applied to the file's raw
    bytes after the tree's own reading of it. The site reads one `.orbapp` per shelf
    and every theme beside it, and it wears the first theme it reads for an app; this
    tree's shelf carries the default apps and their themes, so the rules that say a
    file's name and its header's slug are one name, that no closed app's file rides
    along, that every app is a default app, that the version is the release form of
    the stamp, that an app wears at most two themes and the worn one first, and that
    nothing the manifest does not list is in the zip. What it does not check is the
    site's proof that an app is signed by a trusted release key: orb-shelf.py signs
    nothing (the release's shelf job signs the embeds it hands over, and a dry run's
    shelf is unsigned on purpose), and the seal job and the site are where a signature
    is proven. `blob` is the file's bytes. Refuse for the first break; returns a
    one-line note when it holds."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as e:
        raise Refuse("not a zip: %s" % e)
    names = [i.filename for i in zf.infolist()]
    if names and names[0] != MANIFEST:
        raise Refuse("%s is not the first member" % MANIFEST)
    members = {n: zf.read(n) for n in names}
    for name in names:
        if name != MANIFEST and not NAME_RE.match(name):
            raise Refuse("member %r is not a flat shelf file name" % name)
        if name != MANIFEST and not (name.endswith(".orbapp") or name.endswith(".orbtheme")):
            raise Refuse("member %s is neither an .orbapp nor an .orbtheme" % name)
    doc = json.loads(members[MANIFEST].decode("utf-8"))
    closed_slugs, closed_files = closed_app_slugs(), closed_theme_files()
    defaults = default_apps()
    worn = worn_files()
    seen = set()
    for e in doc["apps"]:
        f = e["file"]
        if f in seen:
            raise Refuse("%s lists %s twice" % (MANIFEST, f))
        seen.add(f)
        if f not in members:
            raise Refuse("%s lists %s, which the zip does not carry" % (MANIFEST, f))
        if f in closed_files or e["slug"] in closed_slugs or _header_slug(f, members[f]) in closed_slugs:
            raise Refuse("%s: a closed app's file; orb-shelf carries only the default apps and their "
                         "themes" % f)
        if e["slug"] not in defaults:
            raise Refuse("%s: %s is no default app of this tree; the site reads the default apps and "
                         "their themes" % (f, e["slug"]))
        if f != "%s.orbapp" % e["slug"]:
            raise Refuse("%s: a %s app ships as %s.orbapp" % (f, e["slug"], e["slug"]))
        header = _header_slug(f, members[f])
        if header is not None and header != e["slug"]:
            raise Refuse("%s: its header names slug %r, and the site reads the header's slug" % (f, header))
        if e["version"] != e["stamp"].split("+")[0]:
            raise Refuse("%s: version %r is not the stamp before its +" % (f, e["version"]))
    for e in doc["themes"]:
        f = e["file"]
        if f in seen:
            raise Refuse("%s lists %s twice" % (MANIFEST, f))
        seen.add(f)
        if f not in members:
            raise Refuse("%s lists %s, which the zip does not carry" % (MANIFEST, f))
        if f in closed_files:
            raise Refuse("%s: a closed app's file; orb-shelf carries only the default apps and their "
                         "themes" % f)
    for name in names:
        if name != MANIFEST and name not in seen:
            raise Refuse("the zip carries %s, which %s does not list" % (name, MANIFEST))
    groups, files_worn = theme_groups([e["file"] for e in doc["themes"]])
    theme_order(groups, files_worn)
    return "%d apps, %d themes, as the site reads them" % (len(doc["apps"]), len(doc["themes"]))


def _header_slug(name, data):
    """The slug an app member's header names, or None when its bytes are no app: the closed-app
    guard reads it, so a closed build filed under another name is still recognized."""
    try:
        return orbapp.parse_header(vendored_apps.unsigned_body(data))["slug"]
    except (ValueError, KeyError):
        return None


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
    if args == ["--closed"]:
        for n in closed_names():
            sys.stdout.write(n + "\n")
        return 0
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
