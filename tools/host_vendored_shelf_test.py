#!/usr/bin/env python3
"""host_vendored_shelf_test.py — vendored shelf apps, every refusal (docs/specs/vendored-shelf-design.md).

Run:  python3 tools/host_vendored_shelf_test.py [--mutations]
Exit 0 = every case ok. The suite stops at the first FAIL.

A vendored shelf app is a built .orbapp committed under tools/orb-manager/apps/ with no source
in this tree, held to its row in vendored.json. The app under test is a STAND-IN, never a real
vendored app: tests/fixtures/pagefix (a page app, the gallery's shape) copied to a scratch
directory, renamed `vendor_standin`, given an os_min, and packed by this tree's own SDK. Nothing
the suite builds is written into this checkout.

Each case builds a throw-away gorb-os root — the tools under test copied from tools/, the SDK
from apps/sdk/, an empty shelf, a git history where ruling 39 needs one — and runs the real
commands there as subprocesses: tools/vendor_app.py, tools/make_factory_apps.py --check (the
check `make check-apps` runs) and tools/check_app_versions.py. The refusals: sha mismatch,
stamp mismatch, serial mismatch, os_min mismatch, a shelf file with no row, a row with no file,
a slug that collides with an in-tree app (in the helper and in the check), changed bytes under
an unraised version (in the helper and against the last release tag), a signed input, a
committed file signed by anything but the release key (a release-signed one passes, held to its
row by the body under the trailer), a damaged trailer, an unreadable file, a page member the orb cannot
serve, a region stamp that names another app, and a malformed manifest.

The apps split (docs/specs/apps-split-design.md) adds three. Vendored default themes (§3):
tools/vendor_app.py --theme and every refusal of rebake_shelf.py --check against
themes/vendored.json, a stand-in theme written by tools/orbbundle.py beside the tree's real
source defaults. Ruling 39 across a move (§5.3): an app source-built at the tag and vendored
since is measured against its version.txt there.
The closed-path guard (§4.4): tools/check_closed_paths.py over a working tree, over every commit
of a range (a commit in the middle that adds closed source, a path only a middle commit lists,
source already public at the base passing unchanged and refused once changed), --unpushed,
tools/git-hooks/pre-push, make hooks, and the wiring in the Makefile, CI and .gitignore.

--mutations removes each guard in turn from a private copy of the tools and expects the suite
to fail: an uncaught mutant is a rule nobody is enforcing.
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
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "pagefix")
# K1's signing tool: on a line without it (v1.9.0) no shelf file is ever signed, so the signed-input
# cases (section 9) and their mutants have nothing to test and are skipped, said out loud.
HAS_SIGN = os.path.exists(os.path.join(HERE, "orbsign.py"))
TOOLS = ("vendored_apps.py", "vendor_app.py", "make_factory_apps.py", "check_app_versions.py",
         "orbapp.py", "rebake_shelf.py", "orbbundle.py", "orbtheme.py", "theme_schema.py",
         "latin_marks.py", "orbchrome.py", "check_closed_paths.py", "release_bundle_check.py",
         "check_no_binaries.py") + (("orbsign.py",) if HAS_SIGN else ())
SLUG = "vendor_standin"
COMMIT = "1234567" + "89abcdef" * 4 + "0"     # a stand-in orb-apps commit: 40 hex, names nothing
SOURCE = "gregtakacs/orb-apps %s-v1.0.0 (1234567)" % SLUG   # source_of() of the stand-in's v1.0.0 row
SHELF = os.path.join("tools", "orb-manager", "apps")
MANIFEST = os.path.join(SHELF, "vendored.json")
# The suite owns ORB_CLOSED (v1916-4): a case that wants the build without the closed apps says
# so in its own env, and an ambient one (docs/specs/v1916-absent-gate.sh runs this whole file under
# the switch) must not reach a case that did not ask for it and quietly pass half of them.
GIT_ENV = dict(((k, v) for k, v in os.environ.items() if k != "ORB_CLOSED"),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
D = tempfile.mkdtemp(prefix="vendored-shelf-")
TOOLS_SRC = os.environ.get("VENDORED_TOOLS_SRC", HERE)    # --mutations points this at a mutant

sys.path.insert(0, HERE)
import orbapp                       # noqa: E402  (the writer, for the hand-made bad regions)
import orbbundle                    # noqa: E402  (the theme writer, for the stand-in themes)
import rebake_shelf                 # noqa: E402  (DEFAULTS: the source apps' defaults, read live)
import vendored_apps                # noqa: E402  (the default theme licence a new theme row gets)


def va_theme_licence():
    return vendored_apps.THEME_LICENCE_DEFAULT


ABSENT_LINE = vendored_apps.CLOSED_ABSENT_LINE      # ORB_CLOSED=absent's one answer (v1916-4)
THEMES = os.path.join("tools", "orb-manager", "themes")
TMANIFEST = os.path.join(THEMES, "vendored.json")
TFILE = "standin-scope.orbtheme"


def run(cmd, cwd, check=False):
    r = subprocess.run(cmd, cwd=cwd, env=GIT_ENV, capture_output=True, text=True, timeout=120)
    if check:
        assert r.returncode == 0, "%s: %s%s" % (" ".join(cmd), r.stdout, r.stderr)
    return r.returncode, r.stdout + r.stderr


# ---- the stand-in ------------------------------------------------------------------------

def standin(name, version, page_extra=b"", os_min="v1.9.0"):
    """The stand-in container: pagefix renamed, re-versioned, packed by this tree's SDK."""
    src = os.path.join(D, "src-" + name)
    shutil.copytree(FIXTURE, src)
    with open(os.path.join(src, "app.json")) as f:
        m = json.load(f)
    m.update(slug=SLUG, title="Vendor stand-in")
    if os_min:
        m["os_min"] = os_min
    with open(os.path.join(src, "app.json"), "w") as f:
        json.dump(m, f)
    with open(os.path.join(src, "version.txt"), "w") as f:
        f.write(version + "\n")
    with open(os.path.join(src, "page", "index.html"), "ab") as f:
        f.write(page_extra)
    out = os.path.join(D, "out-" + name)
    run([sys.executable, os.path.join(ROOT, "apps", "sdk", "orbsdk.py"), "pack", src, "-o", out], ROOT, check=True)
    with open(os.path.join(out, SLUG + ".orbapp"), "rb") as f:
        blob = f.read()
    path = os.path.join(D, name + ".orbapp")       # an input not filed under its slug, on purpose
    with open(path, "wb") as f:
        f.write(blob)
    return path, blob


def handmade(name, members, version="v1.0.0", serial=None):
    """A container with a hand-built region, through the tree's one writer: for the region
    refusals the SDK would never write."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n, data, ct in members:
            info = zipfile.ZipInfo(n, date_time=(2026, 1, 1, 0, 0, 0))
            zf.writestr(info, data, compress_type=ct)
    td = os.path.join(D, "hand-" + name)
    os.makedirs(td)
    p = os.path.join(td, SLUG + ".orbapp")
    orbapp.write_container(p, SLUG, "Vendor stand-in", editor=buf.getvalue(), version=version,
                           serial=orbapp.serial_of_version(version) if serial is None else serial)
    return p


def stamp(slug=SLUG, version="v1.0.0"):
    return ("window.__ORB_APP = %s;\n" % json.dumps({"slug": slug, "version": version, "os_min": "v1.9.0"},
                                                    sort_keys=True)).encode()


# ---- a throw-away gorb-os root -------------------------------------------------------------

N = [0]


def make_root(in_tree=()):
    """tools/ (the tools under test), apps/sdk/, an empty shelf with an empty manifest, and an
    apps/<slug>/app.json for every slug in `in_tree` (no source: only the slug claim)."""
    N[0] += 1
    d = os.path.join(D, "root%d" % N[0])
    os.makedirs(os.path.join(d, "tools"))
    for t in TOOLS:
        shutil.copyfile(os.path.join(TOOLS_SRC, t), os.path.join(d, "tools", t))
    shutil.copytree(os.path.join(ROOT, "apps", "sdk"), os.path.join(d, "apps", "sdk"))
    # the pinned keys a release-signed shelf file is checked against: the test fixtures' trusted set
    shutil.copytree(os.path.join(ROOT, "tests", "fixtures", "keys", "trusted"), os.path.join(d, "keys"))
    os.makedirs(os.path.join(d, SHELF))
    with open(os.path.join(d, MANIFEST), "w") as f:
        f.write('{"format": 2, "apps": []}\n')
    for s in in_tree:
        os.makedirs(os.path.join(d, "apps", s))
        with open(os.path.join(d, "apps", s, "app.json"), "w") as f:
            json.dump({"slug": s, "title": s, "shelf": False}, f)
    return d


def vendor(d, *args):
    if args and args[0] == "--theme":        # a theme alone: the app row's commit is already pinned
        return run([sys.executable, "tools/vendor_app.py"] + list(args), d)
    return run([sys.executable, "tools/vendor_app.py"] + list(args) + ["--commit", COMMIT], d)


def check(d):
    """make_factory_apps.py --check with no source app: the vendored verdict alone."""
    return run([sys.executable, "tools/make_factory_apps.py", "--check"], d)


def rows(d):
    with open(os.path.join(d, MANIFEST)) as f:
        return json.load(f)["apps"]


def set_rows(d, rs):
    with open(os.path.join(d, MANIFEST), "w") as f:
        json.dump({"format": 2, "apps": rs}, f)


def shelf_file(d):
    return os.path.join(d, SHELF, SLUG + ".orbapp")


def git(d, *args):
    run(["git"] + list(args), d, check=True)


def commit(d, msg, tag=None):
    git(d, "add", "-A")
    git(d, "commit", "-qm", msg)
    if tag:
        git(d, "tag", tag)


class Suite:
    def __init__(self):
        self.n = 0

    def ok(self, case, cond, detail=""):
        if not cond:
            print("FAIL  %s%s" % (case, (" — " + detail[-600:]) if detail else ""))
            print("      (%d assertions passed before it)" % self.n)
            sys.exit(1)
        self.n += 1
        print("ok    %s" % case)

    def refused(self, case, rc_out, needle):
        rc, out = rc_out
        self.ok(case, rc != 0 and needle in out, "rc %d, wanted %r in:\n%s" % (rc, needle, out))

    def passes(self, case, rc_out, needle=""):
        rc, out = rc_out
        self.ok(case, rc == 0 and needle in out, "rc %d:\n%s" % (rc, out))


def p256_key(path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    k = ec.generate_private_key(ec.SECP256R1())
    with open(path, "wb") as f:
        f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()))



def signed_cases(s, a_path, a_blob):
    """Section 9, on a line with K1's signing tool."""
    key = os.path.join(D, "test-app-key.pem")
    p256_key(key)
    signed = os.path.join(D, "signed.orbapp")
    run([sys.executable, os.path.join(ROOT, "tools", "orbsign.py"), "sign-app", "--key", key, a_path, signed], ROOT, check=True)
    sblob = open(signed, "rb").read()
    s.ok("the signed input carries a trailer", sblob.startswith(a_blob) and sblob.endswith(b"ORBSIG01"))
    d = make_root()
    s.refused("a signed input is refused", vendor(d, signed), "is signed: the shelf holds the UNSIGNED build")
    s.ok("and writes nothing", not os.path.exists(shelf_file(d)))
    s.passes("--strip-signature vendors the body", vendor(d, signed, "--strip-signature"), "(added)")
    s.ok("the committed bytes are the unsigned build", open(shelf_file(d), "rb").read() == a_blob)
    # the committed file as the release signed it (§5 as amended for v1.9.1: the release commit
    # carries the sign job's bytes): the release key's trailer is checked, then the body under it
    # is held to the row, whose sha256 stays the unsigned build's
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import orbsign                      # noqa: E402  (to forge the trailers the check must refuse)
    priv = os.path.join(ROOT, "tests", "fixtures", "keys", "private")

    def signed_by(key, out):
        run([sys.executable, os.path.join(ROOT, "tools", "orbsign.py"), "sign-app", "--key",
             os.path.join(priv, key), a_path, out], ROOT, check=True)
        return open(out, "rb").read()

    def commit(blob, sha=None):
        with open(shelf_file(d), "wb") as f:
            f.write(blob)
        r = rows(d)
        r[0]["sha256"] = sha or hashlib.sha256(a_blob).hexdigest()
        set_rows(d, r)

    rblob = signed_by("TEST-ONLY-release-a.pem", os.path.join(D, "release-signed.orbapp"))
    commit(rblob)
    s.passes("a release-signed committed file passes, its body held to the row", check(d), "vendored 1: %s v1.0.0" % SLUG)
    commit(rblob, hashlib.sha256(rblob).hexdigest())
    s.refused("a row whose sha256 is the signed bytes', not the build's, is refused", check(d), "the bytes moved")
    commit(sblob)
    s.refused("a committed file signed by no key this tree pins is refused", check(d), "is not the release's: unsigned")
    commit(signed_by("TEST-ONLY-untrusted-release.pem", os.path.join(D, "untrusted.orbapp")))
    s.refused("an untrusted release-shaped key is refused", check(d), "is not the release's: unsigned")
    commit(signed_by("TEST-ONLY-app-a.pem", os.path.join(D, "app-signed.orbapp")))
    s.refused("a trusted app key never signs the built-in shelf", check(d), "only the release key signs")
    body_len, recs = orbsign.parse_app_trailer(rblob)
    role, alg, n, kid, sig = recs[0]
    commit(rblob[:body_len] + orbsign.build_trailer([(role, alg, n, kid, bytes([sig[0] ^ 1]) + sig[1:])]))
    s.refused("a release trailer whose signature does not match is refused", check(d), "tampered")
    other = bytearray(rblob)
    other[body_len - 1] ^= 1            # the body moved under the release's trailer: the signature
    commit(bytes(other))                # no longer holds, and that is judged before the row
    s.refused("a body changed under the release's trailer is refused", check(d), "tampered")
    commit(rblob[:-12] + b"\0\0\0\0" + rblob[-8:])
    s.refused("a damaged trailer on a committed file is refused", check(d), "damaged")
    damaged = os.path.join(D, "damaged.orbapp")
    with open(damaged, "wb") as f:
        f.write(sblob[:-12] + b"\0\0\0\0" + sblob[-8:])
    d = make_root()
    s.refused("a damaged trailer is refused even with --strip-signature", vendor(d, damaged, "--strip-signature"),
              "the signature trailer is damaged")

def cases(s):
    a_path, a_blob = standin("a", "v1.0.0")
    b_path, b_blob = standin("b", "v1.0.0", page_extra=b"<!-- other bytes -->\n")
    c_path, c_blob = standin("c", "v1.0.1", page_extra=b"<!-- other bytes -->\n")
    s.ok("the stand-ins differ in bytes", len({a_blob, b_blob, c_blob}) == 3)

    # 1. the helper vendors the stand-in, and the check holds it
    d = make_root()
    s.passes("vendor_app.py pins an unsigned page app", vendor(d, a_path), "pinned %s v1.0.0 (added)" % SLUG)
    r = rows(d)
    s.ok("one format 2 row, read from the container", len(r) == 1 and r[0] == {
        "slug": SLUG, "version": "v1.0.0", "sha256": hashlib.sha256(a_blob).hexdigest(),
        "release": SLUG + "-v1.0.0", "commit": COMMIT, "mirror": SLUG + "-v1.0.0.orbapp",
        "notices": None, "editor_modules": [], "licence": "proprietary, free to use with gorb-os",
        "os_min": "v1.9.0"}, json.dumps(r))
    s.ok("the bytes are copied in unchanged, under the slug", open(shelf_file(d), "rb").read() == a_blob)
    s.passes("make_factory_apps.py --check holds the vendored row", check(d), "vendored 1: %s v1.0.0" % SLUG)
    s.passes("re-vendoring the same bytes rewrites the row only", vendor(d, a_path, "--licence", "another licence"),
             "row updated (same bytes)")
    s.ok("the licence came from --licence", rows(d)[0]["licence"] == "another licence")
    s.refused("new bytes under the same version are refused by the helper", vendor(d, b_path),
              "new bytes under a version that is not higher")
    s.ok("and nothing was written", open(shelf_file(d), "rb").read() == a_blob)
    s.passes("a raised version replaces the row", vendor(d, c_path), "replaced v1.0.0")
    s.passes("the check holds the replacement", check(d), "vendored 1: %s v1.0.1" % SLUG)

    # 2. sha mismatch: other valid bytes under the row
    d = make_root()
    vendor(d, a_path)
    with open(shelf_file(d), "wb") as f:
        f.write(b_blob)
    s.refused("sha mismatch", check(d), "the bytes moved — fetch it again by its pin (make embeds)")

    # 3. stamp mismatch: the row's version is not the header's, the sha still matches
    d = make_root()
    vendor(d, a_path)
    r = rows(d)
    r[0].update(version="v1.0.1", release=SLUG + "-v1.0.1", mirror=SLUG + "-v1.0.1.orbapp")
    set_rows(d, r)
    s.refused("stamp mismatch", check(d), "is stamped v1.0.0+")

    # 4. os_min mismatch
    r[0].update(version="v1.0.0", release=SLUG + "-v1.0.0", mirror=SLUG + "-v1.0.0.orbapp", os_min=None)
    set_rows(d, r)
    s.refused("os_min mismatch", check(d), "region says os_min v1.9.0 and vendored.json says None")

    # 5. a shelf file with no row
    d = make_root()
    vendor(d, a_path)
    set_rows(d, [])
    s.refused("a vendored file without a manifest row", check(d), "has no row in vendored.json")

    # 6. a row with no file
    d = make_root()
    vendor(d, a_path)
    os.remove(shelf_file(d))
    s.refused("a row without its file", check(d), "and %s is missing" % os.path.join(SHELF, SLUG + ".orbapp"))

    # 7. slug collision, in the helper and in the check
    d = make_root(in_tree=(SLUG,))
    s.refused("the helper refuses a slug that is an in-tree app", vendor(d, a_path), "is the slug of apps/%s/" % SLUG)
    s.ok("and writes nothing", not os.path.exists(shelf_file(d)) and rows(d) == [])
    d = make_root()
    vendor(d, a_path)
    os.makedirs(os.path.join(d, "apps", SLUG))
    with open(os.path.join(d, "apps", SLUG, "app.json"), "w") as f:
        json.dump({"slug": SLUG, "title": "x", "shelf": False}, f)
    rc, out = run([sys.executable, "-c", "import sys; sys.path.insert(0, 'tools'); import vendored_apps as v; "
                   "e = v.verify('.', set()); print('\\n'.join(e)); sys.exit(1 if e else 0)"], d)
    s.refused("the check refuses a row whose slug is an in-tree app", (rc, out), "a source-built app is never vendored")

    # 8. ruling 39: changed bytes under an unraised version, against the last release tag
    d = make_root()
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.name", "Vendored Test")
    git(d, "config", "user.email", "vendored-test@example.invalid")
    vendor(d, a_path)
    commit(d, "v1.0.0", "v1.0.0")
    s.passes("unchanged bytes pass ruling 39", run([sys.executable, "tools/check_app_versions.py"], d),
             "app versions: 2 checked against v1.0.0")
    with open(shelf_file(d), "wb") as f:
        f.write(b_blob)
    r = rows(d)
    r[0]["sha256"] = hashlib.sha256(b_blob).hexdigest()
    set_rows(d, r)
    s.passes("the hand-made row is otherwise sound", check(d))
    s.refused("changed bytes under the tag's version are refused",
              run([sys.executable, "tools/check_app_versions.py"], d),
              "%s (vendored) changed since v1.0.0 but its version is v1.0.0" % SLUG)
    vendor(d, c_path)
    s.passes("a raised row passes", run([sys.executable, "tools/check_app_versions.py"], d))
    r = rows(d)
    r[0].update(version="v0.9.9", release=SLUG + "-v0.9.9", mirror=SLUG + "-v0.9.9.orbapp")
    set_rows(d, r)
    s.refused("a lowered row is refused", run([sys.executable, "tools/check_app_versions.py"], d),
              "its version is v0.9.9, the same as or lower than v1.0.0")
    set_rows(d, [dict(rows(d)[0], version="v1")])
    s.refused("ruling 39 refuses a malformed manifest", run([sys.executable, "tools/check_app_versions.py"], d),
              "version 'v1' is not vX.Y.Z")

    # 8b. ruling 39 across the move (apps-split-design §5.3): source-built at the tag, vendored
    #     since. The tag's manifest has no row, so its version is apps/<slug>/version.txt there.
    d = make_root()
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.name", "Vendored Test")
    git(d, "config", "user.email", "vendored-test@example.invalid")
    os.makedirs(os.path.join(d, "apps", SLUG))
    with open(os.path.join(d, "apps", SLUG, "app.json"), "w") as f:
        json.dump({"slug": SLUG, "title": "x", "shelf": False}, f)
    with open(os.path.join(d, "apps", SLUG, "version.txt"), "w") as f:
        f.write("v1.0.0\n")
    with open(shelf_file(d), "wb") as f:
        f.write(b_blob)
    commit(d, "v1.0.0, the app source-built", "v1.0.0")
    shutil.rmtree(os.path.join(d, "apps", SLUG))
    os.remove(shelf_file(d))
    s.passes("the moved app vendors once its source is gone", vendor(d, a_path), "(added)")
    s.refused("moved, changed bytes at the version.txt the tag had are refused",
              run([sys.executable, "tools/check_app_versions.py"], d),
              "%s (vendored) changed since v1.0.0 but its version is v1.0.0, the same as or lower than v1.0.0" % SLUG)
    os.remove(shelf_file(d))
    set_rows(d, [])
    vendor(d, c_path)
    s.passes("moved, changed bytes at a raised version pass (the tag's version.txt is the reference)",
             run([sys.executable, "tools/check_app_versions.py"], d), "checked against v1.0.0")

    # 9. signed inputs: refused, stripped on request, a damaged trailer refused either way
    if not HAS_SIGN:
        print("skip section 9 (signed inputs): this line has no tools/orbsign.py, so nothing is signed")
    else:
        signed_cases(s, a_path, a_blob)

    # 10. unreadable inputs and regions the orb cannot serve
    d = make_root()
    torn = os.path.join(D, "torn.orbapp")
    with open(torn, "wb") as f:
        f.write(a_blob[:-100])
    s.refused("a torn container is refused", vendor(d, torn), "does not read back with tools/orbapp.py")
    junk = os.path.join(D, "junk.orbapp")
    with open(junk, "wb") as f:
        f.write(b"not a container at all" * 10)
    s.refused("a non-container is refused", vendor(d, junk), "is not an app this tree reads")
    stored = handmade("stored", [("orb-app.js", stamp(), zipfile.ZIP_STORED),
                                 ("page/index.html", b"<p>hi</p>", zipfile.ZIP_STORED)])
    s.refused("a stored page member is refused", vendor(d, stored), "is not deflated, the one kind the orb serves")
    badpath = handmade("badpath", [("orb-app.js", stamp(), zipfile.ZIP_STORED),
                                   ("page/.hidden", b"x", zipfile.ZIP_DEFLATED)])
    s.refused("a page path the orb refuses is refused", vendor(d, badpath), "is not a path the orb serves")
    other = handmade("other", [("orb-app.js", stamp(slug="gallery"), zipfile.ZIP_STORED),
                               ("page/index.html", b"<p>hi</p>", zipfile.ZIP_DEFLATED)])
    s.refused("a region stamp naming another app is refused", vendor(d, other), "region stamp names gallery v1.0.0")
    nostamp = handmade("nostamp", [("page/index.html", b"<p>hi</p>", zipfile.ZIP_DEFLATED)])
    s.refused("a region with no stamp is refused", vendor(d, nostamp), "carries no orb-app.js stamp")
    good = handmade("good", [("orb-app.js", stamp(), zipfile.ZIP_STORED),
                             ("page/index.html", b"<p>hi</p>", zipfile.ZIP_DEFLATED)])
    s.passes("the same hand-made shape, done right, is accepted", vendor(d, good), "(added)")
    d = make_root()
    serial = handmade("serial", [("orb-app.js", stamp(), zipfile.ZIP_STORED),
                                 ("page/index.html", b"<p>hi</p>", zipfile.ZIP_DEFLATED)], serial=5)
    s.refused("a serial that is not the version's is refused", vendor(d, serial), "serial 5 is not v1.0.0's")

    # 11. a malformed manifest fails the check
    d = make_root()
    vendor(d, a_path)
    base = rows(d)[0]
    for what, bad, needle in (
            ("an unknown key", [dict(base, extra=1)], "a row is exactly"),
            ("a missing key", [{k: v for k, v in base.items() if k != "licence"}], "a row is exactly"),
            ("a duplicate slug", [base, base], "the slug is listed twice"),
            ("a bad version", [dict(base, version="1.0.0")], "is not vX.Y.Z"),
            ("a bad sha", [dict(base, sha256="ABC")], "64 lower-case hex"),
            ("an empty licence", [dict(base, licence=" ")], "licence is empty"),
            ("a release that is not <slug>-<version>", [dict(base, release=SLUG + "-v9.9.9")], "the orb-apps tag of"),
            ("a short commit", [dict(base, commit="1234567")], "full 40-hex orb-apps commit"),
            ("a mirror name of another release", [dict(base, mirror=SLUG + "-v9.9.9.orbapp")], "the closed source's asset name for"),
            ("notices that are not an object", [dict(base, notices="x")], "notices is neither null nor exactly"),
            ("notices under another name", [dict(base, notices={"mirror": "x.txt", "sha256": "0" * 64})],
             "notices mirror 'x.txt' is not"),
            ("notices with a bad sha", [dict(base, notices={"mirror": SLUG + "-v1.0.0-NOTICES.txt", "sha256": "x"})],
             "notices sha256 is not"),
            ("editor_modules that are not names", [dict(base, editor_modules=["../x.js"])], "editor_modules is not a list"),
            ("editor_modules out of order", [dict(base, editor_modules=["b.js", "a.js"])], "must be sorted"),
            ("editor_modules the container does not carry", [dict(base, editor_modules=["ghost.js"])],
             "editor region carries modules none and vendored.json says ['ghost.js']"),
            ("a bad os_min", [dict(base, os_min="1.9")], "neither null nor a release")):
        set_rows(d, bad)
        s.refused("a malformed manifest: " + what, check(d), needle)
    with open(os.path.join(d, MANIFEST), "w") as f:
        f.write('{"format": 1, "apps": []}')
    s.refused("a manifest of format 1 (the committed-file era) in the working tree", check(d), "this tree reads format 2")

    # 12. the licence: NOTICE names the manifest, README and CONTRIBUTING name NOTICE, and the
    #     notice a hub package carries (packaging/dist.sh) lists each row with its licence
    notice = open(os.path.join(ROOT, "NOTICE")).read()
    s.ok("NOTICE names the manifest and the MIT exception",
         "tools/orb-manager/apps/vendored.json" in notice and "not covered by the MIT License" in notice)
    for doc in ("README.md", "CONTRIBUTING.md"):
        s.ok("%s points at NOTICE" % doc, "[NOTICE](NOTICE)" in open(os.path.join(ROOT, doc)).read())
    s.ok("dist.sh ships NOTICE.txt on every platform",
         open(os.path.join(ROOT, "tools", "orb-manager", "packaging", "dist.sh")).read().count('notice "$d/NOTICE.') == 3)
    d = make_root()
    shutil.copyfile(os.path.join(ROOT, "NOTICE"), os.path.join(d, "NOTICE"))
    s.passes("an empty manifest's notice says none", run([sys.executable, "tools/vendored_apps.py", "--notice"], d),
             "embedded in this build:\n  none\n")
    vendor(d, a_path, "--licence", "proprietary, free to use with gorb-os")
    s.passes("a vendored row's notice names it, its source and its licence",
             run([sys.executable, "tools/vendored_apps.py", "--notice"], d),
             "  %s v1.0.0 — %s; licence: proprietary, free to use with gorb-os\n" % (SLUG, SOURCE))

    theme_cases(s, a_path, c_path)
    fetch_cases(s, a_path, b_blob, c_path)
    guard_cases(s, a_path)


# ---- vendored default themes (docs/specs/apps-split-design.md §3) --------------------------

def theme(name, app=SLUG, version="v1.0.0", section=None, design=True, art=b"\x01"):
    """A stand-in default theme through the tree's own writer: one section (`section`, the
    app's slug by default) and a design naming `app` at `version` (+ a build tail, as the
    editors stamp it), or no design at all."""
    path = os.path.join(D, "theme-" + name, TFILE)
    os.makedirs(os.path.dirname(path))
    d = json.dumps({"format": 1, "schema": 1, "app": app, "appVersion": version + "+0123abcd",
                    "design": {"name": name}}).encode() if design else b""
    orbbundle.write_bundle(path, "Stand-in " + name, [{"slug": section or app, "art": art * 64}], design=d)
    with open(path, "rb") as f:
        return path, f.read()


def theme_root(in_tree=()):
    """make_root plus the theme shelf: an empty themes/vendored.json, and every source app's
    real default with its real version.txt, so rebake_shelf.py --check judges the source half
    exactly as it does in this tree and the stand-in is the only thing that can fail it."""
    d = make_root(in_tree)
    os.makedirs(os.path.join(d, THEMES))
    with open(os.path.join(d, TMANIFEST), "w") as f:
        f.write('{"format": 2, "themes": []}\n')
    for slug, files in rebake_shelf.DEFAULTS.items():
        for f in files:
            shutil.copyfile(os.path.join(ROOT, THEMES, f), os.path.join(d, THEMES, f))
        os.makedirs(os.path.join(d, "apps", slug), exist_ok=True)
        shutil.copyfile(os.path.join(ROOT, "apps", slug, "version.txt"), os.path.join(d, "apps", slug, "version.txt"))
    return d


def rebake_check(d):
    return run([sys.executable, "tools/rebake_shelf.py", "--check"], d)


def trows(d):
    with open(os.path.join(d, TMANIFEST)) as f:
        return json.load(f)["themes"]


def set_trows(d, rs):
    with open(os.path.join(d, TMANIFEST), "w") as f:
        json.dump({"format": 2, "themes": rs}, f)


def theme_file(d, name=TFILE):
    return os.path.join(d, THEMES, name)


def theme_cases(s, a_path, c_path):
    t_path, t_blob = theme("a")
    o_path, o_blob = theme("other-bytes", art=b"\x02")
    n_path, n_blob = theme("newer", version="v1.0.1")
    s.ok("the stand-in themes differ in bytes", len({t_blob, o_blob, n_blob}) == 3)

    # 13. the helper vendors an app and its default in one run, and --check holds both
    d = theme_root()
    s.passes("vendor_app.py --theme pins the app and its default", vendor(d, a_path, "--theme", t_path),
             "pinned theme %s for %s v1.0.0 (added)" % (TFILE, SLUG))
    s.ok("one format 2 theme row, read from the design, its source the app pin's", trows(d) == [{
        "file": TFILE, "app": SLUG, "app_version": "v1.0.0", "sha256": hashlib.sha256(t_blob).hexdigest(),
        "release": SLUG + "-v1.0.0", "mirror": SLUG + "-v1.0.0-scope.orbtheme", "source": SOURCE,
        "licence": va_theme_licence()}], json.dumps(trows(d)))
    s.ok("the theme is copied in unchanged, under its own name", open(theme_file(d), "rb").read() == t_blob)
    s.passes("rebake_shelf.py --check holds the source defaults and the vendored one", rebake_check(d),
             "; vendored 1: %s v1.0.0" % TFILE)
    s.passes("make_factory_apps.py --check still holds the app", check(d), "vendored 1: %s v1.0.0" % SLUG)
    set_trows(d, [dict(trows(d)[0], source="hand-written provenance")])
    s.passes("re-pinning the same theme rewrites the row only", vendor(d, "--theme", t_path), "(row updated (same bytes))")
    s.ok("and keeps the row's own provenance while the bytes are the same",
         trows(d)[0]["source"] == "hand-written provenance")
    rc, out = run([sys.executable, "tools/rebake_shelf.py", SLUG], d)
    s.ok("rebake_shelf.py <a vendored app> sends you to orb-apps (exit 2)",
         rc == 2 and "%s's default is vendored: re-bake it in gregtakacs/orb-apps" % SLUG in out, out)

    # 13b. two defaults per source app (app-platform-plan §72): --check holds the second as it
    # holds the first, and the second is a source default the helper never vendors
    s.ok("every source app lists two defaults, the worn one first",
         all(isinstance(v, list) and len(v) == 2 for v in rebake_shelf.DEFAULTS.values())
         and rebake_shelf.DEFAULTS["clock"][0] == "skeleton.orbtheme", json.dumps(rebake_shelf.DEFAULTS))
    import make_default_theme       # noqa: E402  (the clock's gate names the same two files)
    s.ok("make_default_theme.py's SHIPPED is the clock's DEFAULTS, in order",
         list(make_default_theme.SHIPPED.values()) == rebake_shelf.DEFAULTS["clock"]
         and make_default_theme.SHIPPED[make_default_theme.THEME_NAME] == rebake_shelf.DEFAULTS["clock"][0],
         json.dumps(make_default_theme.SHIPPED))
    second = rebake_shelf.DEFAULTS["clock"][1]
    d3 = theme_root()
    os.remove(os.path.join(d3, THEMES, second))
    s.refused("rebake_shelf.py --check refuses an app whose second default is missing", rebake_check(d3),
              "%s/%s is missing" % (THEMES, second))
    as_second = os.path.join(tempfile.mkdtemp(prefix="vshelf-second."), second)
    shutil.copyfile(t_path, as_second)
    s.refused("the helper refuses a theme filed under a source app's second default", vendor(d, "--theme", as_second),
              "%s is a source app's default: one file, one home" % second)

    # 14. made with another editor: the app moves on and its default does not
    s.refused("an app pinned past its default, with no theme, is refused by the helper", vendor(d, c_path),
              "pins %s at %s v1.0.0, and this pins %s v1.0.1 with no theme" % (TFILE, SLUG, SLUG))
    s.ok("and writes nothing", rows(d)[0]["version"] == "v1.0.0" and trows(d)[0]["app_version"] == "v1.0.0")
    d2 = theme_root()                    # the same drift made by hand: the app moved, its default did not
    vendor(d2, c_path)
    shutil.copyfile(theme_file(d), theme_file(d2))
    set_trows(d2, trows(d))
    s.refused("rebake_shelf.py --check refuses a default made with another editor", rebake_check(d2),
              "was made with another editor: %s v1.0.0, and the shelf's %s is v1.0.1" % (SLUG, SLUG))
    s.passes("the app and its default re-baked with that release, pinned together", vendor(d, c_path, "--theme", n_path),
             "pinned theme %s for %s v1.0.1 (replaced %s (v1.0.0))" % (TFILE, SLUG, TFILE))
    s.passes("and --check holds it", rebake_check(d), "vendored 1: %s v1.0.1" % TFILE)
    s.refused("the helper refuses a default made with an older editor", vendor(d, "--theme", t_path),
              "was made with another editor")
    s.ok("and writes nothing", open(theme_file(d), "rb").read() == n_blob and trows(d)[0]["app_version"] == "v1.0.1")
    d = theme_root()
    s.refused("an app and a default made with another of its releases, in one run", vendor(d, a_path, "--theme", n_path),
              "was made with another editor: %s v1.0.1, and the shelf's %s is v1.0.0" % (SLUG, SLUG))
    s.ok("and writes neither", rows(d) == [] and trows(d) == [] and not os.path.exists(shelf_file(d)))

    # 15. the committed theme against its row
    def vendored_root():
        d = theme_root()
        vendor(d, a_path, "--theme", t_path)
        return d

    d = vendored_root()
    with open(theme_file(d), "wb") as f:
        f.write(o_blob)
    s.refused("theme sha mismatch", rebake_check(d), "the bytes moved — fetch it again by its pin (make embeds)")

    def hand_row(d, blob, **kw):
        with open(theme_file(d, kw.pop("file", TFILE)), "wb") as f:
            f.write(blob)
        r = dict(trows(d)[0], sha256=hashlib.sha256(blob).hexdigest())
        r.update(kw)
        # the pin follows the row's app and version (format 2)
        r["release"] = "%s-%s" % (r["app"], r["app_version"])
        r["mirror"] = "%s-%s-scope.orbtheme" % (r["app"], r["app_version"])
        set_trows(d, [r])

    d = vendored_root()
    hand_row(d, t_blob[:-200])
    s.refused("an unreadable theme", rebake_check(d), "is not a theme this tree reads")
    d = vendored_root()
    hand_row(d, theme("section", section="other_app")[1])
    s.refused("a theme whose one section is another app's", rebake_check(d), "themes app 'other_app' and its row says")
    d = vendored_root()
    hand_row(d, theme("nodesign", design=False)[1])
    s.refused("a theme with no design", rebake_check(d), "carries no design to say which editor made it")
    d = vendored_root()
    hand_row(d, theme("designapp", app="other_app", section=SLUG)[1])
    s.refused("a theme whose design names another app", rebake_check(d), "design names app 'other_app'")
    d = vendored_root()
    hand_row(d, t_blob, app_version="v1.0.1")
    s.refused("a row whose app_version is not the design's", rebake_check(d),
              "design was made with %s v1.0.0 and its row says v1.0.1" % SLUG)
    d = vendored_root()
    os.remove(shelf_file(d))
    set_rows(d, [])
    s.refused("a vendored theme for an app that is not vendored", rebake_check(d),
              "which has no row in apps/vendored.json")
    d = vendored_root()
    os.remove(theme_file(d))
    s.refused("a theme row without its file", rebake_check(d), "and %s is missing" % os.path.join(THEMES, TFILE))

    # 16. one slug, one home; one file, one home; no orphan theme
    src = next(k for k in sorted(rebake_shelf.DEFAULTS) if k != "clock")   # the clock writes ABI 6 only
    d = vendored_root()
    hand_row(d, t_blob, app=src)
    s.refused("a vendored theme for a source app's slug (DEFAULTS)", rebake_check(d),
              "lists %s for %s, which is a source app of this tree" % (TFILE, src))
    d = vendored_root()
    os.makedirs(os.path.join(d, "apps", SLUG))
    with open(os.path.join(d, "apps", SLUG, "app.json"), "w") as f:
        json.dump({"slug": SLUG, "title": "x", "shelf": False}, f)
    s.refused("a vendored theme for an in-tree app (apps/<app>/app.json)", rebake_check(d),
              "which is a source app of this tree")
    for srcfile in rebake_shelf.DEFAULTS[src]:   # the worn default and the second (§72) alike
        d = vendored_root()
        r = dict(trows(d)[0], file=srcfile)
        os.remove(theme_file(d))
        set_trows(d, [r])
        s.refused("a vendored row over a source app's default file (%s)" % srcfile, rebake_check(d),
                  "lists %s, a source app's default: one file, one home" % srcfile)
    d = vendored_root()
    shutil.copyfile(t_path, theme_file(d, "stray.orbtheme"))
    s.refused("an orphan theme on the shelf", rebake_check(d),
              "stray.orbtheme is no source app's default and has no row in themes/vendored.json")

    # 17. the helper's refusals write nothing
    d = theme_root()
    s.refused("--theme for an app that is not vendored", vendor(d, "--theme", t_path),
              "which has no row in apps/vendored.json")
    s.ok("and writes nothing", not os.path.exists(theme_file(d)) and trows(d) == [])
    s.refused("an app run whose --theme is refused writes neither", vendor(d, a_path, "--theme", o_path, "--theme", t_path),
              "--theme names two defaults")
    s.ok("no app, no theme", not os.path.exists(shelf_file(d)) and rows(d) == [] and not os.path.exists(theme_file(d)))
    clock_path = theme("source-app", app=src)[0]
    s.refused("--theme for a source app is refused", vendor(d, a_path, "--theme", clock_path),
              "a source app of this tree: its default is baked here")
    s.ok("and writes nothing", rows(d) == [] and trows(d) == [])
    bad_name = os.path.join(D, "Bad Name.orbtheme")
    shutil.copyfile(t_path, bad_name)
    s.refused("a theme file name the shelf cannot carry", vendor(d, a_path, "--theme", bad_name), "is not a shelf theme's name")
    torn = os.path.join(D, "torn-scope.orbtheme")
    with open(torn, "wb") as f:
        f.write(t_blob[:-300])
    s.refused("a torn theme is refused by the helper", vendor(d, a_path, "--theme", torn), "is not a theme this tree reads")
    s.ok("and writes nothing", rows(d) == [] and trows(d) == [])

    # 18. a malformed theme manifest fails the check
    d = vendored_root()
    base = trows(d)[0]
    for what, bad, needle in (
            ("an unknown key", [dict(base, extra=1)], "a row is exactly"),
            ("a missing key", [{k: v for k, v in base.items() if k != "licence"}], "a row is exactly"),
            ("a path for a file", [dict(base, file="../" + TFILE)], "is not a bare name"),
            ("a duplicate file", [base, dict(base, app="another")], "the file is listed twice"),
            ("two defaults for one app", [base, dict(base, file="second.orbtheme")], "already has a vendored default"),
            ("a bad app slug", [dict(base, app="Bad Slug")], "app 'Bad Slug'"),
            ("a bad app_version", [dict(base, app_version="1.0.0")], "is not vX.Y.Z"),
            ("a bad sha", [dict(base, sha256="ABC")], "64 lower-case hex"),
            ("an empty licence", [dict(base, licence="")], "licence is empty"),
            ("a release of another version", [dict(base, release=SLUG + "-v9.9.9")], "the orb-apps tag its design"),
            ("a mirror name of another release", [dict(base, mirror="x-scope.orbtheme")], "the closed source's asset name for")):
        set_trows(d, bad)
        s.refused("a malformed theme manifest: " + what, rebake_check(d), needle)
    with open(os.path.join(d, TMANIFEST), "w") as f:
        f.write('{"format": 1, "themes": []}')
    s.refused("a theme manifest of format 1 in the working tree", rebake_check(d), "this tree reads format 2")

    # 19. the notice names each vendored theme with its licence
    d = vendored_root()
    shutil.copyfile(os.path.join(ROOT, "NOTICE"), os.path.join(d, "NOTICE"))
    s.passes("the notice names a vendored theme, its app's release, its source and its licence",
             run([sys.executable, "tools/vendored_apps.py", "--notice"], d),
             "default themes embedded in this build:\n  %s (%s v1.0.0) — %s; licence: %s\n"
             % (TFILE, SLUG, SOURCE, va_theme_licence()))


# ---- pins and the mirror (release-flow-design §3.2, §14) ------------------------------------

def mirror_dir(name, files):
    """A local mirror: {asset name: bytes} in a fresh directory (the bootstrap and test form of
    ORB_VENDOR_MIRROR)."""
    m = os.path.join(D, "mirror-" + name)
    os.makedirs(m)
    for n, data in files.items():
        with open(os.path.join(m, n), "wb") as f:
            f.write(data)
    return m


def fetch_cases(s, a_path, b_blob, c_path):
    a_blob = open(a_path, "rb").read()
    c_blob = open(c_path, "rb").read()
    t_path, t_blob = theme("fetch-a")
    n_path, n_blob = theme("fetch-c", version="v1.0.1")
    notices = b"stand-in notices: no third-party code\n"
    app1, thm1, not1 = SLUG + "-v1.0.0.orbapp", SLUG + "-v1.0.0-scope.orbtheme", SLUG + "-v1.0.0-NOTICES.txt"
    app2, thm2 = SLUG + "-v1.0.1.orbapp", SLUG + "-v1.0.1-scope.orbtheme"
    good = mirror_dir("good", {app1: a_blob, thm1: t_blob, not1: notices, app2: c_blob, thm2: n_blob})

    def fetch(d, *args, env=None):
        r = subprocess.run([sys.executable, "tools/vendor_app.py"] + list(args), cwd=d,
                           env=dict(GIT_ENV, **(env or {})), capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + r.stderr

    # 24. --fetch pins a release from the mirror: app, theme and notices, rows written, no tracked file
    d = theme_root()
    git_root(d)
    put(d, ".gitignore", "__pycache__/\n/tools/orb-manager/apps/*.orbapp\n/tools/orb-manager/themes/*.orbtheme\n")
    commit(d, "base")
    s.refused("--fetch with no commit and no row to keep one from", fetch(d, "--fetch", SLUG + "-v1.0.0", "--mirror", good),
              "say which orb-apps commit %s-v1.0.0 names (--commit SHA" % SLUG)
    s.passes("--fetch pins the release", fetch(d, "--fetch", SLUG + "-v1.0.0", "--commit", COMMIT, "--mirror", good),
             "pinned %s v1.0.0 (added): %s-v1.0.0 at %s" % (SLUG, SLUG, COMMIT[:12]))
    r = rows(d)[0]
    s.ok("the row pins the mirror names, the commit and the notices",
         r["release"] == SLUG + "-v1.0.0" and r["mirror"] == app1 and r["commit"] == COMMIT and
         r["notices"] == {"mirror": not1, "sha256": hashlib.sha256(notices).hexdigest()}, json.dumps(r))
    s.ok("the theme row came with it", trows(d) and trows(d)[0]["mirror"] == thm1 and trows(d)[0]["source"] == SOURCE,
         json.dumps(trows(d)))
    st = run(["git", "status", "--porcelain"], d, check=True)[1].split("\n")
    s.ok("no file but the two manifests changed in tracked paths",
         sorted(x[3:] for x in st if x) == sorted([MANIFEST.replace(os.sep, "/"), TMANIFEST.replace(os.sep, "/")]),
         repr(st))
    s.passes("and the shelf checks hold the fetched files", check(d), "vendored 1: %s v1.0.0" % SLUG)
    s.passes("a re-fetch of the pinned release keeps its commit", fetch(d, "--fetch", SLUG + "-v1.0.0", "--mirror", good),
             "row updated (same bytes)")
    s.passes("ORB_VENDOR_MIRROR is the mirror when --mirror is not given",
             fetch(d, "--fetch", SLUG + "-v1.0.0", env={"ORB_VENDOR_MIRROR": good}), "row updated (same bytes)")
    s.refused("a tag that is not <slug>-vX.Y.Z", fetch(d, "--fetch", "radar-1.9.6", "--mirror", good),
              "is not an orb-apps release tag")
    s.refused("a release the mirror lacks", fetch(d, "--fetch", SLUG + "-v2.0.0", "--commit", COMMIT, "--mirror", good),
              "the closed-app source lacks %s-v2.0.0.orbapp" % SLUG)
    s.refused("a mirror that is neither https nor a directory", fetch(d, "--fetch", SLUG + "-v1.0.0", "--mirror", "http://x"),
              "neither an https base URL nor a local directory")
    s.passes("--fetch of a raised release replaces both rows",
             fetch(d, "--fetch", SLUG + "-v1.0.1", "--commit", COMMIT, "--mirror", good), "replaced v1.0.0")
    s.ok("the theme moved with it", trows(d)[0]["app_version"] == "v1.0.1")
    nonot = mirror_dir("nonotices", {app2: c_blob, thm2: n_blob})
    s.passes("a mirror without the release's notices pins notices null, said out loud",
             fetch(d, "--fetch", SLUG + "-v1.0.1", "--mirror", nonot), "so the row pins no notices")
    s.ok("notices is null", rows(d)[0]["notices"] is None)
    notheme = mirror_dir("notheme", {app2: c_blob})
    d2 = theme_root()
    s.passes("pin v1.0.0 with its theme", fetch(d2, "--fetch", SLUG + "-v1.0.0", "--commit", COMMIT, "--mirror", good))
    s.refused("a raised release whose theme the mirror lacks leaves the old default pinned: refused",
              fetch(d2, "--fetch", SLUG + "-v1.0.1", "--commit", COMMIT, "--mirror", notheme),
              "a vendored default is pinned with its app")
    s.ok("and writes nothing", rows(d2)[0]["version"] == "v1.0.0")

    # 25. --fetch-pinned: every row by its pin, sha256 held, nothing written on any refusal
    out = os.path.join(D, "dest-good")
    s.passes("--fetch-pinned fetches every pin", fetch(d2, "--fetch-pinned", "--mirror", good, "--dest-root", out),
             "every pin fetched and held to its sha256")
    s.ok("into --dest-root, under the embed names",
         open(os.path.join(out, SHELF, SLUG + ".orbapp"), "rb").read() == a_blob and
         open(os.path.join(out, THEMES, trows(d2)[0]["file"]), "rb").read() == t_blob)
    swapped = mirror_dir("swapped", {app1: b_blob, thm1: t_blob, not1: notices})
    out = os.path.join(D, "dest-swapped")
    rc_out = fetch(d2, "--fetch-pinned", "--mirror", swapped, "--dest-root", out)
    s.refused("a download whose sha256 is not the pin's", rc_out,
              "%s: sha256 %s is not the pin's %s" % (app1, hashlib.sha256(b_blob).hexdigest(), hashlib.sha256(a_blob).hexdigest()))
    s.ok("and nothing is written, not even the rows that held", not os.path.exists(out))
    gone = mirror_dir("gone", {app1: a_blob, not1: notices})
    s.refused("a pinned name the mirror lacks", fetch(d2, "--fetch-pinned", "--mirror", gone), "the closed-app source lacks %s" % thm1)
    badnot = mirror_dir("badnotices", {app1: a_blob, thm1: t_blob, not1: b"changed\n"})
    s.refused("notices whose sha256 is not the pin's", fetch(d2, "--fetch-pinned", "--mirror", badnot),
              "%s: sha256 %s is not the pin's" % (not1, hashlib.sha256(b"changed\n").hexdigest()))
    r = rows(d2)
    set_rows(d2, [dict(r[0], sha256=hashlib.sha256(c_blob).hexdigest())])
    other = mirror_dir("header", {app1: c_blob, thm1: t_blob, not1: notices})
    s.refused("a fetched file whose header disagrees with its pin", fetch(d2, "--fetch-pinned", "--mirror", other),
              "is stamped v1.0.1+")
    set_rows(d2, r)
    signed = os.path.join(D, "fetch-signed.orbapp")
    if HAS_SIGN:
        run([sys.executable, os.path.join(HERE, "orbsign.py"), "sign-app", "--key",
             os.path.join(ROOT, "tests", "fixtures", "keys", "private", "TEST-ONLY-app-a.pem"), a_path, signed], ROOT, check=True)
        sblob = open(signed, "rb").read()
        set_rows(d2, [dict(r[0], sha256=hashlib.sha256(sblob).hexdigest())])
        s.refused("a signed file on the mirror, pinned by its own hash, is still refused",
                  fetch(d2, "--fetch-pinned", "--mirror", mirror_dir("signed", {app1: sblob, thm1: t_blob, not1: notices})),
                  "ends in a signature trailer")
        set_rows(d2, r)
    s.refused("--commit is not a --fetch-pinned flag", fetch(d2, "--fetch-pinned", "--commit", COMMIT), "goes with --fetch")
    s.refused("--dest-root goes with --fetch-pinned only", fetch(d2, "--fetch", SLUG + "-v1.0.0", "--dest-root", out),
              "--dest-root goes with --fetch-pinned")

    # 26. --check-pins: the pins alone, with no bytes and no mirror listing (v1916-4 retires
    # `--assets`: the public vendored-shelf prerelease is gone, so the only listing left is the
    # private release's, which vendor_app.py's OrbApps reads itself, by row).
    def pins(d, *args, env=None):
        r = subprocess.run([sys.executable, "tools/vendored_apps.py", "--check-pins"] + list(args),
                           cwd=d, env=dict(GIT_ENV, **(env or {})), capture_output=True, text=True,
                           timeout=120)
        return r.returncode, r.stdout + r.stderr
    s.passes("--check-pins holds sound pins", pins(d2), "pins: 1 app, 1 theme, format 2")
    s.refused("--check-pins does not take --assets any more", pins(d2, "--assets", os.path.join(D, "nope.json")),
              "unrecognized arguments: --assets")
    set_trows(d2, [dict(trows(d2)[0], app_version="v1.0.1", release=SLUG + "-v1.0.1", mirror=thm2)])
    s.refused("--check-pins: a theme pinned at another version than its app", pins(d2), "pin the two together")
    with open(os.path.join(d2, MANIFEST), "w") as f:
        f.write('{"format": 1, "apps": []}')
    s.refused("--check-pins: format 1 in the working tree", pins(d2), "this tree reads format 2")

    # 27. ORB_CLOSED: the switch that builds without the closed apps (v1916-4). The verdict that
    # judges them lives in vendored_apps.verify/verify_themes, so these cases go through the two
    # checks that call it: the shipped words, and no traceback for a typo.
    def checked(d, env):
        """make_factory_apps.py --check under an environment the case owns."""
        r = subprocess.run([sys.executable, "tools/make_factory_apps.py", "--check"], cwd=d,
                           env=dict(GIT_ENV, **env), capture_output=True, text=True, timeout=180)
        return r.returncode, r.stdout + r.stderr

    def rebaked(d, env):
        """rebake_shelf.py --check under an environment the case owns: the theme half of the same
        rule, which only this check runs."""
        r = subprocess.run([sys.executable, "tools/rebake_shelf.py", "--check"], cwd=d,
                           env=dict(GIT_ENV, **env), capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout + r.stderr

    d3 = theme_root()
    s.passes("pin the stand-in app and its theme, to have a closed row to be without",
             fetch(d3, "--fetch", SLUG + "-v1.0.0", "--commit", COMMIT, "--mirror", good))
    embed = os.path.join(d3, SHELF, SLUG + ".orbapp")
    thembed = os.path.join(d3, THEMES, trows(d3)[0]["file"])
    kept = (open(embed, "rb").read(), open(thembed, "rb").read())
    os.remove(embed)
    os.remove(thembed)
    s.passes("a closed file that is simply absent is fine under ORB_CLOSED=absent",
             checked(d3, {"ORB_CLOSED": "absent"}))
    s.passes("and the theme half of the shelf is judged the same way",
             rebaked(d3, {"ORB_CLOSED": "absent"}))
    s.refused("without the switch, that same absent file is the refusal it always was",
              checked(d3, {}), "is missing")
    with open(embed, "wb") as f:
        f.write(kept[0])
    with open(thembed, "wb") as f:
        f.write(kept[1])
    s.passes("a build that does carry the closed app is judged in full under the switch too",
             checked(d3, {"ORB_CLOSED": "absent"}), "vendored 1: %s v1.0.0" % SLUG)
    s.passes("and so is its theme", rebaked(d3, {"ORB_CLOSED": "absent"}), "vendored 1")
    with open(embed, "wb") as f:
        f.write(b"torn")
    s.refused("ORB_CLOSED=absent excuses an absent file, never a file that is not the pin's",
              checked(d3, {"ORB_CLOSED": "absent"}), "the bytes moved")
    with open(embed, "wb") as f:
        f.write(kept[0])
    for bad in (lambda: checked(d3, {"ORB_CLOSED": "yes"}), lambda: rebaked(d3, {"ORB_CLOSED": "yes"}),
                lambda: pins(d3, env={"ORB_CLOSED": "yes"})):
        rc, out = bad()
        s.ok("ORB_CLOSED=yes is a typo, and every check that reads the switch says so in words",
             rc != 0 and "ORB_CLOSED must be empty or absent, not yes" in out and "Traceback" not in out,
             "rc %d, wanted the refusal in words, not a traceback:\n%s" % (rc, out[-500:]))
    s.passes("ORB_CLOSED=absent still judges the pins, which are bytes-free either way",
             pins(d3, env={"ORB_CLOSED": "absent"}), "pins: 1 app, 1 theme, format 2")
    s.passes("ORB_CLOSED set to nothing is today's rules", checked(d3, {"ORB_CLOSED": ""}),
             "vendored 1: %s v1.0.0" % SLUG)
    absent_out = os.path.join(D, "dest-absent")
    rc, out = fetch(d3, "--fetch-pinned", "--mirror", good, "--dest-root", absent_out,
                    env={"ORB_CLOSED": "absent"})
    s.passes("--fetch-pinned under ORB_CLOSED=absent answers the one line, with a mirror to fetch from",
             (rc, out), ABSENT_LINE)
    s.ok("and writes nothing, although every name it needs is on that mirror",
         not os.path.exists(absent_out), "%s exists" % absent_out)
    s.ok("and does not go on to say it fetched every pin", "every pin fetched" not in out, out[-200:])
    import vendor_app as vp                          # the same rule, one layer down
    held_out = os.path.join(D, "dest-absent-direct")
    os.environ["ORB_CLOSED"] = "absent"
    try:
        answer = vp.fetch_pinned(d3, vp.Mirror(good), held_out)
    finally:
        del os.environ["ORB_CLOSED"]
    s.ok("fetch_pinned itself answers the one line, whoever calls it", answer == [ABSENT_LINE], repr(answer)[:200])
    s.ok("and that call wrote nothing either", not os.path.exists(held_out), "%s exists" % held_out)


# ---- the closed-path guard (apps-split-design §4.4) ------------------------------------------

def guard(d, *args):
    return run([sys.executable, "tools/check_closed_paths.py"] + list(args), d)


def put(d, rel, data):
    p = os.path.join(d, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())


def git_root(d):
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.name", "Vendored Test")
    git(d, "config", "user.email", "vendored-test@example.invalid")
    git(d, "config", "core.hooksPath", "/dev/null")


def head(d):
    return run(["git", "rev-parse", "HEAD"], d, check=True)[1].strip()


def guard_cases(s, a_path):
    # an editor-carrying stand-in, so the editor.json rule has a module to find
    ed = handmade("editor", [("orb-app.js", stamp(), zipfile.ZIP_STORED),
                             ("editor.json", b'{"editor": 1, "module": ["standin-bake.js"]}', zipfile.ZIP_DEFLATED),
                             ("standin-bake.js", b"// the closed editor\n", zipfile.ZIP_DEFLATED)])

    # 20. the working tree
    d = make_root()
    git_root(d)
    vendor(d, ed)
    s.passes("the guard passes a tree that holds the vendored app as bytes only", guard(d),
             "closed paths: the working tree clean (vendored: %s; 0 listed paths)" % SLUG)
    put(d, "apps/%s/main.c" % SLUG, "int main;\n")
    s.refused("a file under apps/<vendored slug>/", guard(d), "apps/%s/main.c: apps/%s/ is the vendored app" % (SLUG, SLUG))
    os.remove(os.path.join(d, "apps", SLUG, "main.c"))
    put(d, "apps/rdr/app.json", json.dumps({"slug": SLUG, "title": "renamed"}))
    s.refused("an app.json carrying a vendored slug under another name", guard(d), "apps/rdr/app.json: its slug %r" % SLUG)
    shutil.rmtree(os.path.join(d, "apps", "rdr"))
    put(d, "apps/other/editor/editor.json", json.dumps({"editor": 1, "module": ["other.js", "standin-bake.js"]}))
    s.refused("an editor.json naming a vendored editor's module", guard(d),
              "apps/other/editor/editor.json: it names standin-bake.js, a module of the vendored %s" % SLUG)
    os.remove(shelf_file(d))
    put(d, "apps/other/editor/editor.json", json.dumps({"editor": 1, "module": ["standin-bake.js"]}))
    s.refused("the row's editor_modules name the module with no container in the tree (format 2)", guard(d),
              "apps/other/editor/editor.json: it names standin-bake.js, a module of the vendored %s" % SLUG)
    shutil.rmtree(os.path.join(d, "apps", "other"))
    put(d, "tools/closed_paths.txt", "# moved\ntools/host_standin_test.py\n")
    put(d, "tools/host_standin_test.py", "print('the closed suite')\n")
    s.refused("a path listed in tools/closed_paths.txt", guard(d),
              "tools/host_standin_test.py: it is listed in tools/closed_paths.txt")
    os.remove(os.path.join(d, "tools", "host_standin_test.py"))
    s.passes("and a clean tree again", guard(d), "1 listed path")

    # 20b. an older commit's format 1 manifest has no editor_modules: the container it still carried says
    d = make_root()
    git_root(d)
    vendor(d, ed)
    with open(shelf_file(d), "rb") as f:
        ed_blob = f.read()
    put(d, MANIFEST.replace(os.sep, "/"), json.dumps({"format": 1, "apps": [
        {"slug": SLUG, "version": "v1.0.0", "sha256": hashlib.sha256(ed_blob).hexdigest(),
         "source": "test fixture build", "licence": "x", "os_min": "v1.9.0"}]}))
    commit(d, "the committed-file era: format 1 and the container", "old")
    put(d, "apps/other/editor/editor.json", json.dumps({"editor": 1, "module": ["standin-bake.js"]}))
    commit(d, "a copy of the closed editor's module list")
    s.refused("history mode falls back to the committed container for a format 1 row", guard(d, "--range", "old..HEAD"),
              "apps/other/editor/editor.json: it names standin-bake.js, a module of the vendored %s" % SLUG)

    # 21. history: every commit's tree, not only the tip
    d = make_root()
    git_root(d)
    vendor(d, a_path)
    commit(d, "base", "base")
    put(d, "apps/%s/main.c" % SLUG, "int closed;\n")
    commit(d, "adds the closed source")
    added = head(d)
    shutil.rmtree(os.path.join(d, "apps", SLUG))
    commit(d, "and deletes it")
    s.passes("the tip alone is clean", guard(d))
    s.refused("--range refuses a commit in the middle that added closed source, though the tip deleted it",
              guard(d, "--range", "base..HEAD"), "%s apps/%s/main.c" % (added[:12], SLUG))
    git(d, "update-ref", "refs/remotes/origin/main", "base")
    s.refused("--unpushed measures from what the remote already has", guard(d, "--unpushed", "HEAD"),
              "%s apps/%s/main.c" % (added[:12], SLUG))
    git(d, "update-ref", "refs/remotes/origin/main", "HEAD")
    s.passes("and passes when the remote has it all", guard(d, "--unpushed", "HEAD"), "0 commits of HEAD not on origin")

    # 22. a listed path that only the middle commits list (the union over every commit)
    d = make_root()
    git_root(d)
    vendor(d, a_path)
    commit(d, "base", "base")
    put(d, "tools/closed_paths.txt", "tools/host_standin_test.py\n")
    put(d, "tools/host_standin_test.py", "print('closed')\n")
    commit(d, "lists and adds a closed suite")
    os.remove(os.path.join(d, "tools", "closed_paths.txt"))
    os.remove(os.path.join(d, "tools", "host_standin_test.py"))
    commit(d, "and drops both")
    s.refused("a path closed by a middle commit's own list is refused", guard(d, "--range", "base..HEAD"),
              "tools/host_standin_test.py: it is listed in tools/closed_paths.txt")

    # 23. the move itself: source published before the move is not new, a change to it is
    d = make_root()
    git_root(d)
    put(d, "apps/%s/main.c" % SLUG, "int published_mit;\n")
    put(d, "apps/%s/notes.txt" % SLUG, "published\n")
    commit(d, "the app's MIT source, already public", "public")
    vendor(d, a_path)
    commit(d, "vendored, the published source still in the tree")
    s.passes("a commit that still carries the published source unchanged passes",
             guard(d, "--range", "public..HEAD"), "1 commit of public..HEAD clean")
    put(d, "apps/%s/main.c" % SLUG, "int published_mit; int newer_closed;\n")
    commit(d, "changes it")
    changed = head(d)
    shutil.rmtree(os.path.join(d, "apps", SLUG))
    commit(d, "deletes it (the move)")
    s.refused("a change to it before the delete is new closed source", guard(d, "--range", "public..HEAD"),
              "%s apps/%s/main.c" % (changed[:12], SLUG))
    s.ok("and only the changed file is named",
         "notes.txt" not in guard(d, "--range", "public..HEAD")[1])
    s.refused("--range wants two revisions", (lambda r: (r[0] if r[0] == 2 else 0, r[1]))(guard(d, "--range", "HEAD")),
              "--range wants A..B")

    # 24. the pre-push hook runs the same over what a push sends
    hook = os.path.join(D, "pre-push")
    shutil.copyfile(os.path.join(ROOT, "tools", "git-hooks", "pre-push"), hook)
    z = "0" * 40

    def push(d, line):
        r = subprocess.run(["sh", hook, "origin", "https://example.invalid/x.git"], cwd=d, env=GIT_ENV,
                           input=line + "\n", capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + r.stderr

    tip = head(d)
    pub = run(["git", "rev-parse", "public"], d, check=True)[1].strip()
    s.refused("pre-push refuses a push whose range adds closed source",
              push(d, "refs/heads/main %s refs/heads/main %s" % (tip, pub)), "pre-push: refused; nothing was pushed")
    git(d, "update-ref", "refs/remotes/origin/main", "public")
    s.refused("pre-push measures a new branch from what the remote has",
              push(d, "refs/heads/new %s refs/heads/new %s" % (tip, z)), "%s apps/%s/main.c" % (changed[:12], SLUG))
    s.passes("pre-push lets a deletion through", push(d, "(delete) %s refs/heads/old %s" % (z, pub)))
    s.passes("pre-push passes a clean range", push(d, "refs/heads/main %s refs/heads/main %s" % (pub, pub)))

    # 25. the wiring: make check-apps runs the guard, CI runs --range, make hooks enables the
    #     hook, and .gitignore keeps a stray copy of a closed app out of `git add .`
    mk = open(os.path.join(ROOT, "Makefile")).read()
    s.ok("make check-apps runs make check-closed", "\ncheck-apps: check-closed\n" in mk and
         "\ncheck-closed:\n\t$(PYTHON) tools/check_closed_paths.py\n" in mk)
    ci = open(os.path.join(ROOT, ".github", "workflows", "ci.yml")).read()
    s.ok("CI runs the guard over every commit of a pull request and a push",
         '--range "$PR_BASE..$PR_HEAD"' in ci and '--range "$BEFORE..$AFTER"' in ci)
    d = make_root()
    git_root(d)
    s.passes("make hooks points this clone at tools/git-hooks",
             run(["make", "-s", "-f", os.path.join(ROOT, "Makefile"), "hooks"], d), "core.hooksPath is tools/git-hooks")
    s.ok("and git reads it", run(["git", "config", "core.hooksPath"], d)[1].strip() == "tools/git-hooks")
    ign = open(os.path.join(ROOT, ".gitignore")).read().split("\n")
    s.ok(".gitignore keeps every closed app's directory out",
         all("apps/%s/" % x in ign for x in ("gallery", "radar", "weather", "pomodoro", "color_picker")))


# ---- --mutations ---------------------------------------------------------------------------

MUTANTS = [
    ("vendored_apps.py", "sha mismatch", 'if got != row["sha256"]:', "if False:"),
    ("vendored_apps.py", "stamp mismatch", 'if not stamped(info["stamp"], row["version"]):', "if False:"),
    ("vendored_apps.py", "serial mismatch", 'if info["serial"] != orbapp.serial_of_version(row["version"]):', "if False:"),
    ("vendored_apps.py", "os_min mismatch", 'if info["os_min"] != row["os_min"]:', "if False:"),
    ("vendored_apps.py", "row without file", 'if not os.path.exists(path):\n            errs.append("vendored.json lists',
     'if False:\n            errs.append("vendored.json lists'),
    ("vendored_apps.py", "file without row", "if slug not in built and slug not in named:", "if False:"),
    ("vendored_apps.py", "collision in the check", 'if r["slug"] in in_tree:', "if False:"),
    ("vendored_apps.py", "signed committed file", '    if v.word != "ok":\n', "    if False:\n"),
    ("vendored_apps.py", "release role only", "    if v.role != RELEASE_ROLE:\n", "    if False:\n"),
    ("vendored_apps.py", "the body under the release trailer", "        data = release_body(data, name, root)\n",
     "        pass\n"),
    ("vendored_apps.py", "deflated page", "if info.compress_type != zipfile.ZIP_DEFLATED:", "if False:"),
    ("vendored_apps.py", "page path", "if not orbsdk.page_path_ok(", "if False and not orbsdk.page_path_ok("),
    ("vendored_apps.py", "region stamp", 'if stamp.get("slug") != slug or stamp.get("version") != base:', "if False:"),
    ("vendored_apps.py", "no stamp", "if stamp is None:\n        raise", "if False:\n        raise"),
    ("vendored_apps.py", "duplicate slug", 'if r["slug"] in seen:', "if False:"),
    ("vendored_apps.py", "row keys", "if set(r) != set(keys):\n            raise VendorError(\"%s carries %s; a row is exactly %s\" % (at, ", "if False:\n            raise VendorError(\"%s carries %s; a row is exactly %s\" % (at, "),
    ("vendored_apps.py", "manifest format", 'if doc["format"] not in formats:', "if False:"),
    ("vendored_apps.py", "format 2 release", 'if r["release"] != release_of(r["slug"], r["version"]):', "if False:"),
    ("vendored_apps.py", "format 2 commit", 'if not isinstance(r["commit"], str) or not COMMIT_RE.match(r["commit"]):', "if False:"),
    ("vendored_apps.py", "format 2 mirror", 'if r["mirror"] != mirror_app(r["slug"], r["version"]):', "if False:"),
    ("vendored_apps.py", "row modules held to the region", 'if "editor_modules" in row and editor_modules(data) != row["editor_modules"]:', "if False:"),
    ("vendored_apps.py", "read_container", "h, _st, _g, _a = orbapp.read_container(path)",
     'h = dict(h, editor=data[h["editor_off"]:h["editor_off"] + h["editor_size"]])'),
    ("vendor_app.py", "collision in the helper", 'if slug in va.tree_slugs(root):', "if False:"),
    ("vendor_app.py", "signed input", "        if not strip:\n", "        if False:\n"),
    ("vendor_app.py", "same version new bytes", 'if old is not None and old["sha256"] != row["sha256"] and \\',
     'if False and \\'),
    ("vendor_app.py", "damaged trailer", "    except orbsign.Verdict as v:\n        raise",
     "    except orbsign.Verdict as v:\n        return data\n        raise"),
    ("check_app_versions.py", "vendored refs", "    for r in vendored_apps.load(ROOT):\n",
     "    for r in []:\n"),
    ("make_factory_apps.py", "the check runs the verdict", "bad = vendored_apps.verify(root, set(files) | set(held))",
     "bad = []"),
    ("check_app_versions.py", "the version.txt fallback across the move", "        if ver is None:\n",
     "        if False:\n"),
    # the closed-path guard (apps-split-design §4.4)
    ("check_closed_paths.py", "guard: apps/<vendored slug>/",
     'if len(top) >= 3 and top[0] == "apps" and top[1] in self.slugs:', "if False:"),
    ("check_closed_paths.py", "guard: listed paths",
     'if path in self.paths or any(path.startswith(p + "/") for p in self.paths):', "if False:"),
    ("check_closed_paths.py", "guard: app.json slug", 'if base == "app.json" and doc.get("slug") in self.slugs:', "if False:"),
    ("check_closed_paths.py", "guard: editor.json modules",
     "if isinstance(mod, str) and posixpath.basename(mod) in self.modules:", "if False:"),
    ("check_closed_paths.py", "guard: every commit, not the tip", "for c in reversed(commits):", "for c in commits[:1]:"),
    ("check_closed_paths.py", "guard: each commit's own closed set", "    for c in commits:\n        closed.add_tree(",
     "    for c in commits[:1]:\n        closed.add_tree("),
    ("check_closed_paths.py", "guard: published means path and bytes", "if (path, oid) in published or",
     "if path in {p for p, _ in published} or"),
    ("check_closed_paths.py", "guard: published content is not new", "if (path, oid) in published or", "if False or"),
    ("check_closed_paths.py", "guard: --unpushed measures from the remote", '"--not", "--remotes=%s" % a.remote', '"--not"'),
    # vendored default themes (apps-split-design §3)
    ("vendored_apps.py", "theme sha mismatch", 'if tgot != row["sha256"]:', "if False:"),
    ("vendored_apps.py", "theme unreadable", 'raise VendorError("%s is not a theme this tree reads: %s" % (name, e))',
     'secs = [{"blob": {"slug": None}}]'),
    ("vendored_apps.py", "theme section slug", 'if slug != row["app"]:', "if False:"),
    ("vendored_apps.py", "theme no design", "if d is None:\n        raise VendorError(\"%s carries no design",
     "if False:\n        raise VendorError(\"%s carries no design"),
    ("vendored_apps.py", "theme design app", 'if app != row["app"]:', "if False:"),
    ("vendored_apps.py", "theme stamp mismatch", 'if made != row["app_version"]:', "if False:"),
    ("vendored_apps.py", "theme for a non-vendored app", "if a is None:\n        raise", "if False:\n        raise"),
    ("vendored_apps.py", "theme made with another editor", 'if a["version"] != row["app_version"]:', "if False:"),
    ("vendored_apps.py", "theme slug home", 'if r["app"] in in_tree or r["app"] in source_defaults:', "if False:"),
    ("vendored_apps.py", "theme file home", 'if r["file"] in source_defaults.values():', "if False:"),
    ("vendored_apps.py", "theme row without file", 'if not os.path.exists(path):\n            errs.append("themes/',
     'if False:\n            errs.append("themes/'),
    ("vendored_apps.py", "orphan theme", "if f not in named and f not in source_defaults.values():", "if False:"),
    ("vendored_apps.py", "theme row keys", "if set(r) != set(keys):\n            raise VendorError(\"%s carries %s; a row is exactly %s\"\n", "if False:\n            raise VendorError(\"%s carries %s; a row is exactly %s\"\n"),
    ("vendored_apps.py", "theme format 2 release", 'if r["release"] != release_of(r["app"], r["app_version"]):', "if False:"),
    ("vendored_apps.py", "theme file name", 'if not isinstance(r["file"], str) or not THEME_FILE_RE.match(r["file"]):',
     "if False:"),
    ("vendored_apps.py", "theme file twice", 'if r["file"] in files:', "if False:"),
    ("vendored_apps.py", "one default per app", 'if r["app"] in apps:', "if False:"),
    ("vendored_apps.py", "theme app slug", 'orbapp.check_slug(r["app"])', "pass"),
    ("vendored_apps.py", "theme app_version", 'if not isinstance(r["app_version"], str) or not VERSION_RE.match(r["app_version"]):',
     "if False:"),
    ("vendored_apps.py", "theme manifest format", 'if tdoc["format"] not in formats:', "if False:"),
    ("vendored_apps.py", "notice lists themes", "    for r in ts:\n", "    for r in []:\n"),
    ("rebake_shelf.py", "--check runs the theme verdict", "vbad = va.verify_themes(ROOT, DEFAULTS)", "vbad = []"),
    ("rebake_shelf.py", "a vendored app is not re-baked here", "if a in vendored and a not in DEFAULTS:", "if False:"),
    ("vendor_app.py", "--theme for a source app", "if app in va.tree_slugs(root) or app in defaults:", "if False:"),
    ("vendor_app.py", "--theme checks its row", "va.check_theme_row(row, data, fname, app_rows)", "pass"),
    ("vendor_app.py", "--theme file name", "if not va.THEME_FILE_RE.match(fname):", "if False:"),
    ("vendor_app.py", "--theme two defaults", 'if any(p[0]["app"] == row["app"]', 'if False and any(p[0]["app"] == row["app"]'),
    ("vendor_app.py", "the helper judges the themes", " + va.verify_themes(root, source_defaults())", ""),
    # pins and the mirror (release-flow-design §3.2, §14)
    ("vendor_app.py", "--fetch-pinned holds the sha256", "        if got != want:\n", "        if False:\n"),
    ("vendor_app.py", "--fetch-pinned runs the row checks", "            va.check_row(r, data, r[\"mirror\"])\n",
     "            pass\n"),
    ("vendor_app.py", "--fetch-pinned writes nothing on a refusal", "    if errs:\n        raise va.VendorError(\"\\n\".join(errs))\n",
     "    if False:\n        pass\n"),
    ("vendor_app.py", "an app pinned without its default", 'if kept is not None and kept["app_version"] != app[0]["version"] and \\',
     'if False and \\'),
    ("vendor_app.py", "--fetch needs a commit", '        if old is None or old["release"] != tag:\n', "        if False:\n"),
    ("vendored_apps.py", "ORB_CLOSED=absent excuses a missing vendored app",
     "        if not os.path.exists(path) and absent:\n            continue\n", "        if False:\n"),
    ("vendored_apps.py", "ORB_CLOSED=absent excuses a missing vendored theme",
     "        if absent and not os.path.exists(path):\n            continue\n", "        if False:\n"),
    ("vendored_apps.py", "ORB_CLOSED is only ever empty or absent",
     "    if value == CLOSED_ABSENT:\n        return True\n", "    if False:\n"),
    ("vendored_apps.py", "--check-pins reads the ORB_CLOSED switch before it answers",
     "        closed_absent()             # a build mode is not something a typo buys, in any mode\n", "        pass\n"),
    ("vendor_app.py", "ORB_CLOSED=absent fetches nothing",
     "    if va.closed_absent():\n        return [va.CLOSED_ABSENT_LINE]\n", "    if False:\n"),
    ("vendor_app.py", "ORB_CLOSED=absent is answered in main, not by the fetch",
     "            if va.closed_absent():\n                print(va.CLOSED_ABSENT_LINE)\n                return 0\n",
     "            if False:\n                pass\n"),
    ("vendored_apps.py", "--check-pins theme and app together", '        elif a["version"] != t["app_version"]:\n', "        elif False:\n"),
    ("check_closed_paths.py", "guard: the row's editor_modules",
     '            if isinstance(r.get("editor_modules"), list):\n', "            if False:\n"),
    ("check_closed_paths.py", "guard: the container fallback for a format 1 row",
     "            if mods is None:\n", "            if False:\n"),
]


SIGN_MUTANTS = ("signed committed file", "release role only", "the body under the release trailer",
                "signed input", "damaged trailer")   # only section 9 sees them


def mutations():
    caught = 0
    muts = [m for m in MUTANTS if HAS_SIGN or m[1] not in SIGN_MUTANTS]
    if len(muts) != len(MUTANTS):
        print("skip %d signing mutants: this line has no tools/orbsign.py" % (len(MUTANTS) - len(muts)))
    for f, what, old, new in muts:
        src = open(os.path.join(HERE, f)).read()
        if src.count(old) != 1:
            print("BAD MUTANT  %s: %r appears %d times in %s" % (what, old, src.count(old), f))
            return 1
        md = tempfile.mkdtemp(prefix="vendored-mut-")
        for t in TOOLS:
            shutil.copyfile(os.path.join(HERE, t), os.path.join(md, t))
        with open(os.path.join(md, f), "w") as fh:
            fh.write(src.replace(old, new))
        r = subprocess.run([sys.executable, os.path.abspath(__file__)], capture_output=True, text=True,
                           env=dict(os.environ, VENDORED_TOOLS_SRC=md), timeout=600)
        shutil.rmtree(md, ignore_errors=True)
        fails = [ln for ln in r.stdout.splitlines() if ln.startswith("FAIL")]
        if r.returncode == 0:
            print("SURVIVED  %s (%s)" % (what, f))
            continue
        caught += 1
        print("caught    %s (%s): %s" % (what, f, fails[0] if fails else r.stdout[-200:]))
    print("%d/%d mutants caught" % (caught, len(muts)))
    return 0 if caught == len(muts) else 1


def main():
    if "--mutations" in sys.argv[1:]:
        return mutations()
    s = Suite()
    try:
        cases(s)
    finally:
        shutil.rmtree(D, ignore_errors=True)
    print("%d assertions ok" % s.n)
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
