#!/usr/bin/env python3
"""vendor_app.py — put a built .orbapp on the shelf without its source (vendored shelf apps).

    python3 tools/vendor_app.py PATH.orbapp --source TEXT [--licence TEXT] [--theme PATH.orbtheme ...]
                                [--strip-signature] [--root DIR]
    python3 tools/vendor_app.py --theme PATH.orbtheme --source TEXT [--licence TEXT] [--root DIR]

For an app whose source is not in this tree — the gallery, built in gregtakacs/orb-apps under a
licence that is not this repo's MIT (docs/specs/vendored-shelf-design.md). The tool reads the slug,
stamp and os_min out of the container itself, copies the bytes to
tools/orb-manager/apps/<slug>.orbapp, and writes the app's row in vendored.json beside it (sha256
computed here). --source says where the build came from (e.g. "gregtakacs/orb-apps
gallery-v1.0.0"); --licence defaults to "proprietary, free to use with gorb-os".

It refuses, writing nothing:
  * a slug that is an app of this tree (apps/<slug>/), shelf or not: one slug, one app;
  * a signed input — the shelf holds the UNSIGNED build and the release signs it. With
    --strip-signature a well-formed trailer is dropped and the body vendored; a damaged one is
    refused either way;
  * a container tools/orbapp.py or the SDK's page rules refuse;
  * new bytes under a version that is not higher than the row they replace (ruling 39).
Re-vendoring the same bytes only rewrites the row's source and licence.

--theme (repeatable) vendors a vendored app's built default theme with it, in the same run
(docs/specs/apps-split-design.md §3): the file keeps its name in tools/orb-manager/themes/ and
gets its row in themes/vendored.json (app and app_version read out of its design, sha256 computed
here). A theme replaces the app's earlier default, whose file is removed. Without an app path it
re-vendors a theme alone. Either way it refuses a theme whose design does not name the vendored
app's version (made with another editor), a theme for an app that is not vendored or that is a
source app here, and a file the tree's theme reader refuses.

Every refusal comes before anything is written, and the whole shelf (vendored apps and vendored
themes) is judged before exit 0. It never commits: review the diff and commit the files and both
manifests together.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vendored_apps as va          # noqa: E402


def _vkey(v):
    return tuple(int(x) for x in v[1:].split("."))


def strip_trailer(data, name):
    """The body under a well-formed signature trailer, by orbsign's own parser."""
    try:
        import orbsign                  # its crypto imports are only needed here
    except ImportError as e:
        raise va.VendorError("--strip-signature reads the trailer with tools/orbsign.py, which "
                             "needs the cryptography package (%s)" % e)
    try:
        body_len, _recs = orbsign.parse_app_trailer(data)
    except orbsign.Verdict as v:
        raise va.VendorError("%s: the signature trailer is %s (%s); vendor an unsigned build"
                             % (name, v.word, v.why))
    return data[:body_len]


def plan_app(root, path, source, licence, strip):
    """(row, bytes, what will happen) for one app, writing nothing. VendorError for every refusal."""
    name = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    if va.has_trailer(data):
        if not strip:
            raise va.VendorError("%s is signed: the shelf holds the UNSIGNED build, and the release "
                                 "signs every shelf app itself. Vendor the unsigned build, or pass "
                                 "--strip-signature to drop this trailer" % name)
        data = strip_trailer(data, name)
    info = va.inspect(data, name)
    slug = info["slug"]
    if slug in va.tree_slugs(root):
        raise va.VendorError("%s is the slug of apps/%s/ in this tree: a source-built app is "
                             "never vendored, and two apps cannot share a slug" % (slug, slug))
    shelf = os.path.join(root, va.SHELF_REL)
    if not os.path.isdir(shelf):
        raise va.VendorError("%s has no %s: --root must be a gorb-os checkout" % (root, va.SHELF_REL))
    rows = va.load(root)
    old = next((r for r in rows if r["slug"] == slug), None)
    row = {"slug": slug, "version": info["version"], "sha256": va.sha256_hex(data),
           "source": source, "licence": licence, "os_min": info["os_min"]}
    if old is not None and old["sha256"] != row["sha256"] and \
            _vkey(row["version"]) <= _vkey(old["version"]):
        raise va.VendorError("%s %s is new bytes under a version that is not higher than the "
                             "vendored %s: raise the app's version and rebuild it"
                             % (slug, row["version"], old["version"]))
    for k in ("source", "licence"):
        if not row[k].strip():
            raise va.VendorError("--%s is empty: say where the build came from and under what licence" % k)
    va.check_row(row, data, name)                  # the committed-file check, before the write
    what = ("added" if old is None else
            "row updated (same bytes)" if old["sha256"] == row["sha256"] else
            "replaced %s" % old["version"])
    return row, data, what


def source_defaults():
    """rebake_shelf.DEFAULTS: the source apps' defaults, which are never vendored."""
    import rebake_shelf                 # noqa: E402  (its browser tools load, nothing runs)
    return rebake_shelf.DEFAULTS


def plan_theme(root, path, source, licence, app_rows, theme_rows, defaults):
    """(row, bytes, what will happen, the file it replaces or None) for one theme, writing
    nothing. `app_rows` are apps/vendored.json's rows as they will be after this run."""
    fname = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    if not va.THEME_FILE_RE.match(fname):
        raise va.VendorError("%s is not a shelf theme's name (like weather-scope.orbtheme): the file "
                             "keeps its name on the shelf, so rename it first" % fname)
    _slug, app, made = va.inspect_theme(data, fname)
    if not app:
        raise va.VendorError("%s's design names no app" % fname)
    if app in va.tree_slugs(root) or app in defaults:
        raise va.VendorError("%s themes %s, a source app of this tree: its default is baked here "
                             "(tools/rebake_shelf.py), never vendored" % (fname, app))
    if fname in defaults.values():
        raise va.VendorError("%s is a source app's default: one file, one home" % fname)
    if not os.path.isdir(os.path.join(root, va.THEMES_REL)):
        raise va.VendorError("%s has no %s: --root must be a gorb-os checkout" % (root, va.THEMES_REL))
    other = next((r for r in theme_rows if r["file"] == fname and r["app"] != app), None)
    if other is not None:
        raise va.VendorError("%s is already %s's vendored default: one file, one app" % (fname, other["app"]))
    row = {"file": fname, "app": app, "app_version": made or "", "sha256": va.sha256_hex(data),
           "source": source, "licence": licence}
    for k in ("source", "licence"):
        if not row[k].strip():
            raise va.VendorError("--%s is empty: say where the build came from and under what licence" % k)
    if not made or not va.VERSION_RE.match(made):
        raise va.VendorError("%s's design names no release of %s (appVersion %r)" % (fname, app, made))
    va.check_theme_row(row, data, fname, app_rows)  # sha, slug, design, version vs the app row
    old = next((r for r in theme_rows if r["app"] == app), None)
    gone = old["file"] if old is not None and old["file"] != fname else None
    what = ("added" if old is None else
            "row updated (same bytes)" if old["sha256"] == row["sha256"] and not gone else
            "replaced %s (%s)" % (old["file"], old["app_version"]))
    return row, data, what, gone


def _write(dest, data, mode="wb"):
    tmp = dest + ".vendor-tmp"
    with open(tmp, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        f.write(data)
    os.replace(tmp, dest)


def vendor(root, path, source, licence, strip, themes=()):
    """Vendors an app (path, or None) and its themes. Returns (app row or None, what happened,
    [(theme row, what happened)]). VendorError for every refusal, before anything is written."""
    rows = va.load(root)
    trows = va.load_themes(root)
    app = None
    if path is not None:
        app = plan_app(root, path, source, licence, strip)
        rows = [r for r in rows if r["slug"] != app[0]["slug"]] + [app[0]]
    planned = []
    if themes:
        defaults = source_defaults()
        for t in themes:
            row, data, what, gone = plan_theme(root, t, source, licence, rows, trows, defaults)
            if any(p[0]["app"] == row["app"] or p[0]["file"] == row["file"] for p in planned):
                raise va.VendorError("--theme names two defaults for %s, and the shelf has one per app"
                                     % row["app"])
            planned.append((row, data, what, gone))
    if app is not None:
        _write(os.path.join(root, va.SHELF_REL, app[0]["slug"] + ".orbapp"), app[1])
        _write(os.path.join(root, va.MANIFEST_REL), va.render(rows), "w")
    for row, data, _what, gone in planned:
        _write(os.path.join(root, va.THEMES_REL, row["file"]), data)
        if gone:
            os.remove(os.path.join(root, va.THEMES_REL, gone))
        trows = [r for r in trows if r["app"] != row["app"]] + [row]
    if planned:
        _write(os.path.join(root, va.THEMES_MANIFEST_REL), va.render_themes(trows), "w")
    return (app[0] if app else None, app[2] if app else None, [(p[0], p[2]) for p in planned])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vendor_app.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("path", nargs="?", help="the built, unsigned .orbapp (omit to vendor --theme alone)")
    ap.add_argument("--source", required=True, help='where the build came from, e.g. "gregtakacs/orb-apps gallery-v1.0.0"')
    ap.add_argument("--licence", default=va.LICENCE_DEFAULT, help="the licence the files carry (default: %(default)s)")
    ap.add_argument("--theme", action="append", default=[], metavar="PATH.orbtheme",
                    help="a built default theme of the vendored app, vendored with it (repeatable)")
    ap.add_argument("--strip-signature", action="store_true", help="drop a well-formed signature trailer first")
    ap.add_argument("--root", default=os.path.abspath(os.path.join(HERE, os.pardir)),
                    help="the gorb-os checkout to vendor into (default: this one)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    if a.path is None and not a.theme:
        sys.stderr.write("vendor_app: name a built .orbapp, or --theme PATH.orbtheme to vendor a theme alone\n")
        return 2
    for p in ([a.path] if a.path else []) + a.theme:
        if not os.path.isfile(p):
            sys.stderr.write("vendor_app: %s is not a file\n" % p)
            return 2
    try:
        row, what, themed = vendor(root, a.path, a.source.strip(), a.licence.strip(), a.strip_signature, a.theme)
    except va.VendorError as e:
        sys.stderr.write("refused: %s\n" % e)
        return 1
    if row is not None:
        print("vendored %s %s (%s): %s/%s.orbapp, sha256 %s, os_min %s"
              % (row["slug"], row["version"], what, va.SHELF_REL, row["slug"], row["sha256"], row["os_min"]))
    for t, twhat in themed:
        print("vendored theme %s for %s %s (%s): %s/%s, sha256 %s"
              % (t["file"], t["app"], t["app_version"], twhat, va.THEMES_REL, t["file"], t["sha256"]))
    # the whole shelf as make check-apps will judge it; every in-tree slug counts as built here,
    # and make_factory_apps.py --check is the gate that holds those to their sources
    bad = va.verify(root, va.tree_slugs(root)) + va.verify_themes(root, source_defaults())
    for b in bad:
        sys.stderr.write("the shelf still fails: %s\n" % b)
    if bad:
        return 1
    named = ([va.MANIFEST_REL] if row is not None else []) + ([va.THEMES_MANIFEST_REL] if themed else [])
    print("next: make check-apps check-hub, then commit the files above with %s together" % " and ".join(named))
    return 0


if __name__ == "__main__":
    sys.exit(main())
