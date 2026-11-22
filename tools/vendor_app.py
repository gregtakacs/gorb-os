#!/usr/bin/env python3
"""vendor_app.py — put a built .orbapp on the shelf without its source (vendored shelf apps).

    python3 tools/vendor_app.py PATH.orbapp --source TEXT [--licence TEXT] [--strip-signature] [--root DIR]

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
Re-vendoring the same bytes only rewrites the row's source and licence. It never commits:
review the diff and commit the .orbapp and vendored.json together.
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


def vendor(root, path, source, licence, strip):
    """Returns (row, what happened). VendorError for every refusal, before anything is written."""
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
    dest = os.path.join(shelf, slug + ".orbapp")
    tmp = dest + ".vendor-tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)
    rows = [r for r in rows if r["slug"] != slug] + [row]
    mtmp = os.path.join(root, va.MANIFEST_REL + ".vendor-tmp")
    with open(mtmp, "w", encoding="utf-8") as f:
        f.write(va.render(rows))
    os.replace(mtmp, os.path.join(root, va.MANIFEST_REL))
    what = ("added" if old is None else
            "row updated (same bytes)" if old["sha256"] == row["sha256"] else
            "replaced %s" % old["version"])
    return row, what


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vendor_app.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("path", help="the built, unsigned .orbapp")
    ap.add_argument("--source", required=True, help='where the build came from, e.g. "gregtakacs/orb-apps gallery-v1.0.0"')
    ap.add_argument("--licence", default=va.LICENCE_DEFAULT, help="the licence the file carries (default: %(default)s)")
    ap.add_argument("--strip-signature", action="store_true", help="drop a well-formed signature trailer first")
    ap.add_argument("--root", default=os.path.abspath(os.path.join(HERE, os.pardir)),
                    help="the gorb-os checkout to vendor into (default: this one)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    if not os.path.isfile(a.path):
        sys.stderr.write("vendor_app: %s is not a file\n" % a.path)
        return 2
    try:
        row, what = vendor(root, a.path, a.source.strip(), a.licence.strip(), a.strip_signature)
    except va.VendorError as e:
        sys.stderr.write("refused: %s\n" % e)
        return 1
    print("vendored %s %s (%s): %s/%s.orbapp, sha256 %s, os_min %s"
          % (row["slug"], row["version"], what, va.SHELF_REL, row["slug"], row["sha256"], row["os_min"]))
    # the whole shelf as make check-apps will judge it; every in-tree slug counts as built here,
    # and make_factory_apps.py --check is the gate that holds those to their sources
    bad = va.verify(root, va.tree_slugs(root))
    for b in bad:
        sys.stderr.write("the shelf still fails: %s\n" % b)
    if bad:
        return 1
    print("next: make check-apps check-hub, then commit %s/%s.orbapp and %s together"
          % (va.SHELF_REL, row["slug"], va.MANIFEST_REL))
    return 0


if __name__ == "__main__":
    sys.exit(main())
