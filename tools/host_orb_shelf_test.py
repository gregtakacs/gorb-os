#!/usr/bin/env python3
"""host_orb_shelf_test.py — the release's orb-shelf-<tag>.zip, written and refused
(tools/orb-manager/packaging/orb-shelf.py; docs/specs/release-flow-design.md §2.6, §14).

Run:  python3 tools/host_orb_shelf_test.py
Exit 0 = every case ok; the suite stops at the first FAIL.

Stand-in shelf files only: two apps written by the tree's own writer (tools/orbapp.py), one of
them release-signed with tests/fixtures/keys/private/TEST-ONLY-release-a.pem when tools/orbsign.py
and its cryptography package are here, and two theme files whose bytes the zip never parses.
Cases: the build packs every file and a shelf.json whose sums and body sums are the files', packs
reproducibly (two builds, one sha256), ignores vendored.json beside the apps, and --check passes
it; --check refuses a zip carrying an unlisted member, a listed file the zip lacks, a changed
member, a header whose stamp is not the entry's, a shelf.json of another format or tag, a nested
member name, a file named for another tag and a non-zip; the build refuses an empty apps dir, a
file name that is not a shelf name and a tag that is not a release's. Exit codes: 0, 1, 2.
"""
import hashlib
import io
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
    a = app(apps, "alpha", "v1.2.3")
    b = app(apps, "beta", "v2.0.0")
    signed = False
    try:
        import orbsign             # noqa: F401  (needs cryptography)
        key = os.path.join(ROOT, "tests", "fixtures", "keys", "private", "TEST-ONLY-release-a.pem")
        p = os.path.join(apps, "beta.orbapp")
        subprocess.run([sys.executable, os.path.join(HERE, "orbsign.py"), "sign-app", "--key", key, p, p + ".s"],
                       check=True, capture_output=True)
        os.replace(p + ".s", p)
        b_signed = open(p, "rb").read()
        signed = True
    except ImportError:
        print("skip the signed member: no cryptography package for tools/orbsign.py")
        b_signed = b
    with open(os.path.join(apps, "vendored.json"), "w") as f:
        f.write('{"format": 2, "apps": []}\n')
    # an app ships two themes (app-platform-plan §72): both are packed, by name
    for n in ("alpha-scope.orbtheme", "alpha-paper.orbtheme", "skeleton.orbtheme"):
        with open(os.path.join(themes, n), "wb") as f:
            f.write(b"theme bytes of " + n.encode())

    out = os.path.join(work, "out")
    rc, txt = run("v9.9.9", out, apps, themes)
    zpath = os.path.join(out, "orb-shelf-v9.9.9.zip")
    ok("the build writes orb-shelf-<tag>.zip", rc == 0 and os.path.isfile(zpath) and "2 apps, 3 themes" in txt, txt)
    zf = zipfile.ZipFile(zpath)
    ok("shelf.json first, then the apps and themes by name, vendored.json left out",
       zf.namelist() == ["shelf.json", "alpha.orbapp", "beta.orbapp", "alpha-paper.orbtheme", "alpha-scope.orbtheme",
                         "skeleton.orbtheme"],
       zf.namelist())
    doc = json.loads(zf.read("shelf.json"))
    be = doc["apps"][1]
    ok("an entry names the file's sha256, the body's and the stamp",
       be["sha256"] == hashlib.sha256(b_signed).hexdigest() and be["body_sha256"] == hashlib.sha256(b).hexdigest()
       and be["version"] == "v2.0.0" and be["slug"] == "beta" and be["signed"] is signed, json.dumps(be))
    first = open(zpath, "rb").read()
    run("v9.9.9", out, apps, themes)
    ok("two builds of the same files give one sha256", open(zpath, "rb").read() == first)
    rc, txt = run("--check", zpath)
    ok("--check passes the build", rc == 0 and txt.startswith("ok   "), txt)

    # --check's refusals
    def bad(name, edit):
        return rezip(zpath, os.path.join(work, name), edit)

    refused("a member shelf.json does not list",
            run("--check", bad("extra.zip", lambda m, n: (m.__setitem__("gamma.orbapp", a), n + ["gamma.orbapp"])[1])),
            "carries gamma.orbapp, which shelf.json does not list")
    refused("a listed file the zip lacks",
            run("--check", bad("missing.zip", lambda m, n: [x for x in n if x != "skeleton.orbtheme"])),
            "lists skeleton.orbtheme, which the zip does not carry")
    refused("a changed member",
            run("--check", bad("changed.zip", lambda m, n: m.__setitem__("skeleton.orbtheme", b"other"))),
            "skeleton.orbtheme is sha256")
    other = os.path.join(work, "a2")
    os.makedirs(other)
    a2 = app(other, "alpha", "v1.2.4")
    refused("an app whose stamp is not its entry's (same slug, rebuilt)",
            run("--check", bad("stamp.zip", lambda m, n: m.__setitem__("alpha.orbapp", a2))), "alpha.orbapp is sha256")

    def doc_edit(**kw):
        def edit(m, n):
            d = json.loads(m["shelf.json"])
            d.update(kw)
            m["shelf.json"] = json.dumps(d).encode()
        return edit
    refused("a shelf.json of another format", run("--check", bad("fmt.zip", doc_edit(format=2))), "is format 2")
    refused("a shelf.json whose tag is not a release's", run("--check", bad("tag.zip", doc_edit(tag="main"))),
            "is not a release tag")
    refused("a file named for another tag", run("--check", bad("orb-shelf-v9.9.8.zip", lambda m, n: None)),
            "named for v9.9.8 and its shelf.json says v9.9.9")

    def entry_edit(m, n):
        d = json.loads(m["shelf.json"])
        d["apps"][0]["stamp"] = "v1.2.3+0000000"
        m["shelf.json"] = json.dumps(d).encode()
    refused("an entry whose stamp is not the header's", run("--check", bad("entry.zip", entry_edit)),
            "alpha.orbapp's stamp is")
    refused("a nested member name",
            run("--check", bad("nested.zip", lambda m, n: (m.__setitem__("x/alpha.orbapp", a), n + ["x/alpha.orbapp"])[1])),
            "is not a flat shelf file name")
    junk = os.path.join(work, "junk.zip")
    with open(junk, "wb") as f:
        f.write(b"not a zip")
    refused("a file that is not a zip", run("--check", junk), "not a zip")

    # the build's refusals and the usage
    empty = os.path.join(work, "empty")
    os.makedirs(empty)
    refused("an apps dir with no .orbapp", run("v9.9.9", out, empty, themes), "holds no .orbapp")
    with open(os.path.join(themes, "Bad Name.orbtheme"), "wb") as f:
        f.write(b"x")
    refused("a file name that is not a shelf name", run("v9.9.9", out, apps, themes), "is not a shelf file name")
    os.remove(os.path.join(themes, "Bad Name.orbtheme"))
    refused("a tag that is not a release's", run("main", out, apps, themes), "is not a release tag")
    ok("test-vX.Y.Z-N tags pack (the release's test mode)", run("test-v9.9.9-1", out, apps, themes)[0] == 0)
    ok("no arguments is usage (exit 2)", run()[0] == 2)
    ok("--check with no file is usage (exit 2)", run("--check")[0] == 2)
    ok("every member of the build passes its CRC", zipfile.ZipFile(io.BytesIO(first)).testzip() is None)


if __name__ == "__main__":
    sys.exit(main())
