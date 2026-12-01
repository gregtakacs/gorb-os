#!/usr/bin/env python3
"""host_orb_shelf_test.py — the release's orb-shelf-<tag>.zip, written, left out of, and refused
(tools/orb-manager/packaging/orb-shelf.py; docs/specs/release-flow-design.md §2.6, §14;
docs/vendored-shelf-design.md §11).

Run:  python3 tools/host_orb_shelf_test.py
Exit 0 = every case ok; the suite stops at the first FAIL.

Stand-in shelf files only, of the three apps a shelf carries: clock, news and flights, written by
the tree's own writer (tools/orbapp.py), one of them release-signed with
tests/fixtures/keys/private/TEST-ONLY-release-a.pem when tools/orbsign.py and its cryptography
package are here, and theme files whose bytes the zip never parses. The closed apps' own files
(radar.orbapp, radar-scope.orbtheme) go into the same directories to prove the pack leaves them
out, and a real closed container goes into a hand-written shelf to prove --check refuses it too.
Cases: the build packs the default apps and their themes with each app's worn theme first, says one
"left out" line per closed file and no more, packs reproducibly, ignores vendored.json beside the
apps, and --check passes it; --check refuses a shelf that carries a closed app's file, an app that
is no default app, a theme order that does not wear the worn theme, a third theme for one app, an
unlisted member, a listed file the zip lacks, a changed member, a header whose stamp is not the
entry's, a shelf.json of another format or tag, a nested or upper-case member name, a file named for
another tag and a non-zip; the build refuses an empty apps dir, an app dir that is not the default
apps, a shelf file name that is not one and a tag that is not a release's. Exit codes: 0, 1, 2.
"""
import hashlib
import io
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(HERE, "orb-manager", "packaging", "orb-shelf.py")
sys.path.insert(0, HERE)
import orbapp                       # noqa: E402

# the tool as a module, for the rules that are worth measuring where they are written
_spec = importlib.util.spec_from_file_location("orb_shelf", TOOL)
shelf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(shelf)

N = [0]
ENV = dict(os.environ)


def ok(case, cond, detail=""):
    if not cond:
        print("FAIL  %s%s" % (case, (" — " + str(detail)[-600:]) if detail else ""))
        print("      (%d assertions passed before it)" % N[0])
        sys.exit(1)
    N[0] += 1
    print("ok    %s" % case)


def run(*args):
    r = subprocess.run([sys.executable, TOOL] + list(args), capture_output=True, text=True, env=ENV, timeout=120)
    return r.returncode, r.stdout + r.stderr


def refused(case, rc_out, needle):
    rc, out = rc_out
    ok(case, rc == 1 and needle in out, "rc %d, wanted %r in:\n%s" % (rc, needle, out))


def app(d, slug, version):
    orbapp.write_container(os.path.join(d, slug + ".orbapp"), slug, slug.title(), version=version,
                           serial=orbapp.serial_of_version(version))
    with open(os.path.join(d, slug + ".orbapp"), "rb") as f:
        return f.read()


def theme(d, name):
    """A theme file's bytes: the shelf carries them without parsing them."""
    path = os.path.join(d, name)
    with open(path, "wb") as f:
        f.write(b'{"theme_name": "' + name.split(".")[0].encode() + b'"}')
    with open(path, "rb") as f:
        return f.read()


def rezip(src, dst, edit):
    """A copy of zip `src` with `edit(members dict, ordered names)` applied."""
    zf = zipfile.ZipFile(src)
    members = {i.filename: zf.read(i) for i in zf.infolist()}
    names = [i.filename for i in zf.infolist()]
    names = edit(members, names) or names
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as out:
        for n in names:
            out.writestr(n, members[n])
    return dst


def entry(f, blob, slug=None):
    """A hand-written shelf.json entry for one file, so a check refusal can be aimed at one rule."""
    if f.endswith(".orbapp"):
        e = shelf.app_entry(f, blob)
        if slug:
            e["slug"] = slug
        return e
    return {"file": f, "sha256": hashlib.sha256(blob).hexdigest()}


def _reorder(m, files):
    """shelf.json with its themes in `files`, and the zip members in that order behind it."""
    d = json.loads(m["shelf.json"])
    by = {e["file"]: e for e in d["themes"]}
    d["themes"] = [by[f] for f in files]
    m["shelf.json"] = json.dumps(d).encode()
    return ["shelf.json", "clock.orbapp", "flights.orbapp", "news.orbapp"] + files


def main():
    work = tempfile.mkdtemp(prefix="orb-shelf-test-")
    try:
        cases(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("%d assertions ok" % N[0])
    print("ALL PASS")
    return 0


def cases(work):
    apps, themes = os.path.join(work, "apps"), os.path.join(work, "themes")
    os.makedirs(apps)
    os.makedirs(themes)
    c = app(apps, "clock", "v1.1.0")
    n = app(apps, "news", "v0.4.1")
    f = app(apps, "flights", "v1.1.0")
    try:
        import orbsign             # noqa: F401  (needs cryptography)
        key = os.path.join(ROOT, "tests", "fixtures", "keys", "private", "TEST-ONLY-release-a.pem")
        p = os.path.join(apps, "news.orbapp")
        subprocess.run([sys.executable, os.path.join(HERE, "orbsign.py"), "sign-app", "--key", key, p, p + ".s"],
                       check=True, capture_output=True)
        os.replace(p + ".s", p)
        n = open(p, "rb").read()
        signed = True
    except ImportError:
        print("skip the signed member: no cryptography package for tools/orbsign.py")
        signed = False
    with open(os.path.join(apps, "vendored.json"), "w") as fh:
        fh.write('{"format": 2, "apps": []}\n')
    # the closed app's own files, in the same directories the pack reads
    closed_app = app(apps, "radar", "v0.1.0")
    closed_theme = theme(themes, "radar-scope.orbtheme")
    # clock wears skeleton.orbtheme and has a second theme that sorts ahead of it by name
    skel = theme(themes, "skeleton.orbtheme")
    aaa = theme(themes, "aaa-clock.orbtheme")
    third = theme(themes, "clock-phase.orbtheme")
    news_worn = theme(themes, "news-scope.orbtheme")
    flights_worn = theme(themes, "flights-scope.orbtheme")
    plain = theme(themes, "plain.orbtheme")          # an open theme that names no default app
    os.remove(os.path.join(themes, "clock-phase.orbtheme"))   # clock wears two themes, not three

    out = os.path.join(work, "out")
    rc, txt = run("v9.9.9", out, apps, themes)
    zpath = os.path.join(out, "orb-shelf-v9.9.9.zip")
    ok("the build writes orb-shelf-<tag>.zip", rc == 0 and os.path.isfile(zpath) and "3 apps, 5 themes" in txt, txt)
    ok("the build says a closed app's file is left out, once per file",
       txt.count("left out radar.orbapp: a closed app is built into Orb Manager and ships in no file") == 1
       and txt.count("left out radar-scope.orbtheme: a closed app is built into Orb Manager and "
                     "ships in no file") == 1, txt)
    zf = zipfile.ZipFile(zpath)
    ok("shelf.json first, the three default apps by name, and each app's worn theme ahead of its other",
       zf.namelist() == ["shelf.json", "clock.orbapp", "flights.orbapp", "news.orbapp",
                         "skeleton.orbtheme", "aaa-clock.orbtheme", "flights-scope.orbtheme",
                         "news-scope.orbtheme", "plain.orbtheme"], zf.namelist())
    ok("no closed app's file is in the shelf",
       not ({"radar.orbapp", "radar-scope.orbtheme"} & set(zf.namelist())), zf.namelist())
    ok("an unattributed theme packs after the default apps' own themes",
       zipfile.ZipFile(zpath).namelist()[-1] == "plain.orbtheme")
    doc = json.loads(zf.read("shelf.json"))
    be = doc["apps"][2]
    ok("an entry names the file's sha256, the body's and the stamp",
       be["sha256"] == hashlib.sha256(n).hexdigest() and be["body_sha256"] == hashlib.sha256(
           shelf.vendored_apps.unsigned_body(n)).hexdigest()
       and be["version"] == "v0.4.1" and be["slug"] == "news" and be["signed"] is signed, json.dumps(be))
    ok("the shelf.json lists the apps by name and the themes in the order they wear",
       [e["file"] for e in doc["apps"]] == ["clock.orbapp", "flights.orbapp", "news.orbapp"]
       and [e["file"] for e in doc["themes"]] == ["skeleton.orbtheme", "aaa-clock.orbtheme",
                                                  "flights-scope.orbtheme", "news-scope.orbtheme",
                                                  "plain.orbtheme"], json.dumps(doc["themes"]))
    first = open(zpath, "rb").read()
    run("v9.9.9", out, apps, themes)
    ok("two builds of the same files give one sha256", open(zpath, "rb").read() == first)
    rc, txt = run("--check", zpath)
    ok("--check passes the build", rc == 0 and txt.startswith("ok   "), txt)

    # the worn theme leads because rebake_shelf.DEFAULTS names it, not because it sorts first;
    # an entry is one file name or a list of the app's files with the worn one FIRST (§72)
    ok("the theme order comes from rebake_shelf.DEFAULTS",
       shelf.worn_files() == {"clock": "skeleton.orbtheme", "flights": "flights-scope.orbtheme",
                              "news": "news-scope.orbtheme"}
       and shelf.worn_file(["skeleton.orbtheme", "clock-phase.orbtheme"]) == "skeleton.orbtheme"
       and shelf.worn_file("skeleton.orbtheme") == "skeleton.orbtheme", shelf.worn_files())
    saved = shelf.rebake_shelf.DEFAULTS
    for shape, defaults in (
            ("one file per app", {"clock": "skeleton.orbtheme", "news": "news-scope.orbtheme",
                                  "flights": "flights-scope.orbtheme"}),
            ("a list per app, worn first", {"clock": ["skeleton.orbtheme", "clock-phase.orbtheme"],
                                           "news": ["news-scope.orbtheme", "news-paper.orbtheme"],
                                           "flights": ["flights-scope.orbtheme", "flights-paper.orbtheme"]})):
        shelf.rebake_shelf.DEFAULTS = defaults
        try:
            order = [x[0] for x in shelf.order_themes([
                ("clock-phase.orbtheme", b"a"), ("news-paper.orbtheme", b"b"), ("skeleton.orbtheme", b"c"),
                ("news-scope.orbtheme", b"d"), ("plain.orbtheme", b"e")])]
        finally:
            shelf.rebake_shelf.DEFAULTS = saved
        ok("DEFAULTS as %s: each app's worn theme leads, clock-phase after skeleton" % shape,
           order == ["skeleton.orbtheme", "clock-phase.orbtheme", "news-scope.orbtheme",
                     "news-paper.orbtheme", "plain.orbtheme"], order)

    def bad(name, edit):
        return rezip(zpath, os.path.join(work, name), edit)

    def add_member(blob, f, slug=None):
        def edit(m, n2):
            m[f] = blob
            d = json.loads(m["shelf.json"])
            d["apps" if f.endswith(".orbapp") else "themes"].append(entry(f, blob, slug))
            m["shelf.json"] = json.dumps(d).encode()
            return n2 + [f]
        return edit

    refused("a closed app's .orbapp, though its digest is its own",
            run("--check", bad("closed.zip", add_member(closed_app, "radar.orbapp"))),
            "radar.orbapp: a closed app's file; orb-shelf carries only the default apps and their themes")
    refused("a closed app's .orbtheme",
            run("--check", bad("closedtheme.zip", add_member(closed_theme, "radar-scope.orbtheme"))),
            "radar-scope.orbtheme: a closed app's file; orb-shelf carries only the default apps and their themes")
    refused("a theme order that does not wear the worn theme",
            run("--check", bad("worn.zip", lambda m, n2: _reorder(m, ["aaa-clock.orbtheme", "skeleton.orbtheme",
                                                                     "flights-scope.orbtheme",
                                                                     "news-scope.orbtheme", "plain.orbtheme"]))),
            "clock's first theme is aaa-clock.orbtheme; its worn theme skeleton.orbtheme must come first")
    other = os.path.join(work, "a2")
    os.makedirs(other)
    refused("an app that is no default app of this tree",
            run("--check", bad("extra.zip", add_member(app(other, "standin", "v1.0.0"), "standin.orbapp"))),
            "standin.orbapp: standin is no default app of this tree")
    refused("a member shelf.json does not list",
            run("--check", bad("unlisted.zip", lambda m, n2: (m.__setitem__("gamma.orbapp", c), n2 + ["gamma.orbapp"])[1])),
            "carries gamma.orbapp, which shelf.json does not list")
    refused("a listed file the zip lacks",
            run("--check", bad("missing.zip", lambda m, n2: [x for x in n2 if x != "plain.orbtheme"])),
            "lists plain.orbtheme, which the zip does not carry")
    refused("a changed member",
            run("--check", bad("changed.zip", lambda m, n2: m.__setitem__("plain.orbtheme", b"other"))),
            "plain.orbtheme is sha256")
    refused("an app whose stamp is not its entry's (same slug, rebuilt)",
            run("--check", bad("stamp.zip", lambda m, n2: m.__setitem__("clock.orbapp",
                                                                      app(other, "clock", "v1.1.1")))),
            "clock.orbapp is sha256")

    def doc_edit(**kw):
        def edit(m, n2):
            d = json.loads(m["shelf.json"])
            d.update(kw)
            m["shelf.json"] = json.dumps(d).encode()
        return edit
    refused("a shelf.json of another format", run("--check", bad("fmt.zip", doc_edit(format=2))), "is format 2")
    refused("a shelf.json whose tag is not a release's", run("--check", bad("tag.zip", doc_edit(tag="main"))),
            "is not a release tag")
    refused("a shelf.json with a key the site's reader does not know",
            run("--check", bad("key.zip", doc_edit(worn="skeleton"))), "is not exactly {format, tag, apps, themes}")
    refused("a file named for another tag", run("--check", bad("orb-shelf-v9.9.8.zip", lambda m, n2: None)),
            "named for v9.9.8 and its shelf.json says v9.9.9")

    def entry_edit(m, n2):
        d = json.loads(m["shelf.json"])
        d["apps"][0]["stamp"] = "v1.1.0+0000000"
        m["shelf.json"] = json.dumps(d).encode()
    refused("an entry whose stamp is not the header's", run("--check", bad("entry.zip", entry_edit)),
            "clock.orbapp's stamp is")

    refused("a nested member name",
            run("--check", bad("nested.zip", lambda m, n2: (m.__setitem__("x/clock.orbapp", c), n2 + ["x/clock.orbapp"])[1])),
            "is not a flat shelf file name")
    refused("a member name that is not lower-case",
            run("--check", bad("upper.zip", lambda m, n2: (m.__setitem__("Clock.orbapp", c), n2 + ["Clock.orbapp"])[1])),
            "is not a flat shelf file name")
    refused("shelf.json not the first member",
            run("--check", bad("order.zip", lambda m, n2: n2[1:] + ["shelf.json"])), "is not the first member")
    junk = os.path.join(work, "junk.zip")
    with open(junk, "wb") as fh:
        fh.write(b"not a zip")
    refused("a file that is not a zip", run("--check", junk), "not a zip")

    # the build's refusals and the usage
    empty = os.path.join(work, "empty")
    os.makedirs(empty)
    refused("an apps dir with no .orbapp", run("v9.9.9", out, empty, themes), "holds no .orbapp")
    for slug in ("clock", "news"):
        os.remove(os.path.join(apps, slug + ".orbapp"))
    refused("an apps dir that is missing a default app", run("v9.9.9", out, apps, themes),
            "holds no clock.orbapp")
    for slug in ("clock", "news"):
        app(apps, slug, "v1.1.0" if slug == "clock" else "v0.4.1")
    app(apps, "ticker", "v1.0.0")
    refused("an open app that is no default app", run("v9.9.9", out, apps, themes), "is no default app of this tree")
    os.remove(os.path.join(apps, "ticker.orbapp"))
    with open(os.path.join(themes, "Bad Name.orbtheme"), "wb") as fh:
        fh.write(b"x")
    refused("a file name that is not a shelf name", run("v9.9.9", out, apps, themes), "is not a shelf file name")
    os.remove(os.path.join(themes, "Bad Name.orbtheme"))
    refused("a tag that is not a release's", run("main", out, apps, themes), "is not a release tag")
    ok("test-vX.Y.Z-N tags pack (the release's test mode)", run("test-v9.9.9-1", out, apps, themes)[0] == 0)
    ok("no arguments is usage (exit 2)", run()[0] == 2)
    ok("--check with no file is usage (exit 2)", run("--check")[0] == 2)
    ok("every member of the build passes its CRC", zipfile.ZipFile(io.BytesIO(first)).testzip() is None)

    listed = run("--closed")
    ok("--closed lists the closed shelf files, so a copy step can filter them without a new dependency",
       listed[0] == 0 and sorted(listed[1].split()) == sorted(shelf.closed_names())
       and "radar.orbapp" in listed[1] and "radar-scope.orbtheme" in listed[1], listed[1])


if __name__ == "__main__":
    sys.exit(main())

