#!/usr/bin/env python3
"""host_check_app_versions_test.py — ruling 39 without committed bytes (release-flow-design §4.3).

Run:  python3 tools/host_check_app_versions_test.py
Exit 0 = every case ok; the suite stops at the first FAIL.

tools/check_app_versions.py measures HEAD against a released reference. Since the release flow the
tree commits no shelf file, so an OPEN app's reference bytes come from that release's
orb-shelf-<ref>.zip (--shelf-ref DIR, an unpacked copy, written here by the real
tools/orb-manager/packaging/orb-shelf.py) or, for every tag before the switch, from git history. A
CLOSED app's come from its pin: the row its vendored.json held at the tag it measures, on both
sides, and never from a shelf (docs/specs/vendored-shelf-design.md §11) — the stand-in of these
cases is `radar`, a closed app of this tree, so orb-shelf leaves it out of every zip here. With no
--ref, the reference is sought backwards past release-flow tags whose release was never published.
The firmware is held by its sources. Each case runs the real tool in a throw-away git root (the
tools under test copied in, the stand-in written by tools/orbapp.py):

  * via orb-shelf, a shelf of this tree's default apps that holds no closed app: a closed app's
    unchanged bytes pass and changed ones under the same version are refused, both by the
    reference tag's pin; a raised version passes and a lowered one is refused; an open app's
    changed bytes are refused by the shelf's own row; a shelf dir of another tag, a tampered
    file and a missing shelf.json are refused;
  * via git history (a tag that still committed its container, format 1 manifest): unchanged
    bytes pass, changed bytes under the same version are refused; a closed app with no row at
    that tag is measured against the container that tag committed (the apps split);
  * the release-flow walk: a never-published tag is skipped with a notice and the release before
    it measured — for a release that is gone or left a draft (no sha256sums.txt) and for one
    published without its shelf; two in a row print two notices and settle on the last real
    release; --ref naming one is a refusal; sums no trusted key carries are refused, not skipped;
  * the firmware: a change under main/ with version.txt unraised is refused, raised passes, a
    docs-only change passes;
  * by the module: a shelf reference refuses to speak for a closed app, and answers an open one;
  * no release tag reachable is refused in words.
(tools/host_vendored_shelf_test.py holds the vendored-row cases across the apps split.)
"""
import hashlib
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
sys.path.insert(0, HERE)
import orbapp                       # noqa: E402
import rebake_shelf                 # noqa: E402  (DEFAULTS: which theme each default app wears)

TOOLS = ("check_app_versions.py", "make_factory_apps.py", "vendored_apps.py", "orbapp.py", "release_bundle_check.py",
         "make_embeds.py", "vendor_app.py", "orbsign.py")
KEYS = os.path.join(ROOT, "tests", "fixtures", "keys")
PRIV_A = os.path.join(KEYS, "private", "TEST-ONLY-release-a.pem")
PRIV_UNTRUSTED = os.path.join(KEYS, "private", "TEST-ONLY-untrusted-release.pem")
# The stand-in is radar, a closed app of this tree: pack leaves it out of every shelf fixture here,
# and the tool measures it pin to pin, never as a file of a shelf.
SLUG = "radar"
DEFAULTS = sorted(rebake_shelf.DEFAULTS)     # this tree's default apps, as orb-shelf.py packs them
COMMIT = "ab" * 20
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
N = [0]
MANIFEST = "tools/orb-manager/apps/vendored.json"
EMBED = "tools/orb-manager/apps"


def ok(case, cond, detail=""):
    if not cond:
        print("FAIL  %s%s" % (case, (" — " + str(detail)[-600:]) if detail else ""))
        print("      (%d assertions passed before it)" % N[0])
        sys.exit(1)
    N[0] += 1
    print("ok    %s" % case)


def run(cmd, cwd, env=None):
    e = dict(GIT_ENV, **{k: v for k, v in (env or {}).items() if k == "ORB_RELEASE_DOWNLOAD"})
    r = subprocess.run(cmd, cwd=cwd, env=e, capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout + r.stderr


def git(d, *args):
    rc, out = run(["git"] + list(args), d)
    assert rc == 0, out


def check(d, *args, env=None):
    return run([sys.executable, "tools/check_app_versions.py"] + list(args), d, env=env)


def shelf_zip(work, name, tag, blobs=None):
    """orb-shelf-<tag>.zip of this tree's default apps, by the real packer (its bytes)."""
    src = shelf_src(work, name, blobs)
    out = os.path.join(work, name + "-zip")
    rc, txt = run([sys.executable, os.path.join(HERE, "orb-manager", "packaging", "orb-shelf.py"), tag, out,
                   os.path.join(work, name + "-src", "apps"), os.path.join(work, name + "-src", "themes")], ROOT)
    assert rc == 0, txt
    with open(os.path.join(out, "orb-shelf-%s.zip" % tag), "rb") as f:
        return f.read()


def flow_release(d, tag, assets, key=None):
    """A local published release <d>/<tag>/ carrying `assets` (name -> bytes), and with a key its
    signed sums too; the env that serves it. No key stands in for a release that published an asset
    and no sums, and an asset set without the shelf zip for one that published without its shelf."""
    r = os.path.join(d, tag)
    os.makedirs(r, exist_ok=True)
    lines = []
    for name, data in sorted(assets.items()):
        with open(os.path.join(r, name), "wb") as f:
            f.write(data)
        lines.append("%s  %s\n" % (hashlib.sha256(data).hexdigest(), name))
    if key:
        with open(os.path.join(r, "sha256sums.txt"), "w") as f:
            f.write("".join(lines))
        subprocess.run([sys.executable, os.path.join(HERE, "orbsign.py"), "sign-sums", "--key", key, "--tag", tag,
                        os.path.join(r, "sha256sums.txt"), os.path.join(r, "sha256sums.txt.sig")], check=True,
                       capture_output=True)
    return dict(os.environ, ORB_RELEASE_DOWNLOAD=d)


def passes(case, rc_out, needle=""):
    rc, out = rc_out
    ok(case, rc == 0 and needle in out, "rc %d:\n%s" % (rc, out))


def refused(case, rc_out, needle):
    rc, out = rc_out
    ok(case, rc == 1 and needle in out, "rc %d, wanted %r in:\n%s" % (rc, needle, out))


def blob(work, version, slug=SLUG, title=None):
    """One container's bytes, written by the tree's own writer."""
    d = tempfile.mkdtemp(dir=work)
    p = os.path.join(d, slug + ".orbapp")
    orbapp.write_container(p, slug, title or slug.title(), version=version,
                           serial=orbapp.serial_of_version(version))
    return open(p, "rb").read()


def worn(entry):
    """The theme file name a rebake_shelf.DEFAULTS entry wears."""
    return entry[1] if isinstance(entry, list) else entry


def shelf_src(work, name, blobs=None):
    """What the packer is handed for one fixture shelf: this tree's default apps and their worn
    themes, and among them the closed stand-in app and its closed theme, which pack leaves out."""
    src = os.path.join(work, name + "-src")
    for slug in DEFAULTS:
        put(src, "apps/%s.orbapp" % slug, (blobs or {}).get(slug, blob(work, "v1.0.0", slug=slug)))
    put(src, "apps/%s.orbapp" % SLUG, blob(work, "v1.0.0"))
    for entry in rebake_shelf.DEFAULTS.values():
        put(src, "themes/" + worn(entry), b"theme")
    put(src, "themes/%s-scope.orbtheme" % SLUG, b"theme")
    return src


def row(data, version):
    return {"slug": SLUG, "version": version, "sha256": hashlib.sha256(data).hexdigest(),
            "release": "%s-%s" % (SLUG, version), "commit": COMMIT, "mirror": "%s-%s.orbapp" % (SLUG, version),
            "notices": None, "editor_modules": [], "licence": "x", "os_min": None}


def put(d, rel, data):
    p = os.path.join(d, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())


def pin(d, data, version):
    put(d, MANIFEST, json.dumps({"format": 2, "apps": [row(data, version)]}))


def make_root(work, name):
    d = os.path.join(work, name)
    os.makedirs(os.path.join(d, "tools"))
    for t in TOOLS:
        shutil.copyfile(os.path.join(HERE, t), os.path.join(d, "tools", t))
    shutil.copytree(os.path.join(ROOT, "apps", "sdk"), os.path.join(d, "apps", "sdk"))
    put(d, "version.txt", "v1.0.0\n")
    put(d, "main/main.c", "int main;\n")
    put(d, ".gitignore", "__pycache__/\n")
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "core.hooksPath", "/dev/null")
    return d


def commit(d, msg, tag=None):
    git(d, "add", "-A")
    git(d, "commit", "-qm", msg)
    if tag:
        git(d, "tag", tag)


def shelf_ref(work, name, tag, blobs=None):
    """An unpacked orb-shelf-<tag>.zip of the default apps, by the real packer. The closed stand-in
    is in no part of it, which is what makes these fixtures a shelf a closed app cannot read."""
    shelf_zip(work, name, tag, blobs)
    dest = os.path.join(work, name)
    zipfile.ZipFile(os.path.join(work, name + "-zip", "orb-shelf-%s.zip" % tag)).extractall(dest)
    return dest


def main():
    work = tempfile.mkdtemp(prefix="app-versions-")
    try:
        cases(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("%d assertions ok" % N[0])
    print("ALL PASS")
    return 0


def cases(work):
    a = blob(work, "v1.0.0")
    b = blob(work, "v1.0.0", title="Other bytes")
    c = blob(work, "v1.0.1")
    old = blob(work, "v0.9.9")

    # 1. no release tag
    d = make_root(work, "notag")
    pin(d, a, "v1.0.0")
    commit(d, "no tag yet")
    refused("no vX.Y.Z tag reachable", check(d), "no vX.Y.Z release tag is reachable")

    # 2. via orb-shelf: the reference release committed no shelf file. Its zip carries the default
    #    apps and their themes only, so the closed stand-in is measured pin to pin and the open one
    #    by the shelf's row
    clk = blob(work, "v1.0.0", slug="clock")
    d = make_root(work, "shelf")
    pin(d, a, "v1.0.0")
    put(d, "apps/clock/app.json", json.dumps({"slug": "clock", "title": "Clock", "shelf": True}))
    put(d, "apps/clock/version.txt", "v1.0.0\n")
    put(d, "%s/clock.orbapp" % EMBED, clk)
    commit(d, "v1.0.0, released by CI", "v1.0.0")
    ref = shelf_ref(work, "ref1", "v1.0.0", {"clock": clk})
    ok("a shelf of this tree packs every default app and no closed file",
       all(os.path.isfile(os.path.join(ref, s + ".orbapp")) for s in DEFAULTS)
       and os.path.isfile(os.path.join(ref, worn(rebake_shelf.DEFAULTS["clock"])))
       and not os.path.exists(os.path.join(ref, SLUG + ".orbapp"))
       and not os.path.exists(os.path.join(ref, "%s-scope.orbtheme" % SLUG)))
    passes("unchanged bytes pass via orb-shelf", check(d, "--shelf-ref", ref), "bytes from orb-shelf-v1.0.0.zip")
    pin(d, b, "v1.0.0")
    refused("a closed app's changed bytes are refused by the reference tag's pin, which no shelf holds",
            check(d, "--shelf-ref", ref), "%s (vendored) changed since v1.0.0 but its version is v1.0.0" % SLUG)
    pin(d, c, "v1.0.1")
    passes("a raised version passes", check(d, "--shelf-ref", ref))
    pin(d, old, "v0.9.9")
    refused("a lowered version is refused", check(d, "--shelf-ref", ref), "its version is v0.9.9")
    pin(d, a, "v1.0.0")
    put(ref, SLUG + ".orbapp", b)
    passes("a closed app is not read from the shelf, not even from a stray file of it",
           check(d, "--shelf-ref", ref))
    os.remove(os.path.join(ref, SLUG + ".orbapp"))
    put(d, "%s/clock.orbapp" % EMBED, blob(work, "v1.0.0", slug="clock", title="Clock Restyled"))
    refused("an open app's changed bytes are refused by the shelf's row",
            check(d, "--shelf-ref", ref), "clock changed since v1.0.0 but its version is v1.0.0")
    put(d, "apps/clock/version.txt", "v1.0.1\n")
    passes("…and pass once its version.txt is raised", check(d, "--shelf-ref", ref))
    put(d, "apps/clock/version.txt", "v1.0.0\n")
    refused("a shelf dir of another release", check(d, "--shelf-ref", shelf_ref(work, "ref2", "v0.9.0")),
            "is the shelf of v0.9.0, and the reference release is v1.0.0")
    tampered = shelf_ref(work, "ref3", "v1.0.0", {"clock": clk})
    put(tampered, "clock.orbapp", b)
    refused("a shelf dir whose file is not the release's", check(d, "--shelf-ref", tampered), "not the release's file")
    os.remove(os.path.join(tampered, "shelf.json"))
    refused("a shelf dir with no shelf.json", check(d, "--shelf-ref", tampered), "shelf.json does not read")

    # 2b. release.yml's tag run: HEAD carries the tag being cut, and the workflow names the
    #     previous release with --ref (its `ref` step skips HEAD's own tag)
    d = make_root(work, "tagrun")
    pin(d, a, "v1.0.0")
    commit(d, "v1.0.0, released by CI", "v1.0.0")
    pin(d, c, "v1.0.1")
    commit(d, "v1.0.1: the app raised", "v1.0.1")
    passes("--ref names the reference when HEAD carries the tag being cut",
           check(d, "--ref", "v1.0.0", "--shelf-ref", ref), "bytes from orb-shelf-v1.0.0.zip")
    refused("without --ref the tag being cut is its own reference (why the workflow passes it)",
            check(d, "--shelf-ref", ref), "is the shelf of v1.0.0, and the reference release is v1.0.1")
    refused("--ref that is not a vX.Y.Z tag", check(d, "--ref", "v1.0.0-2"), "is not a vX.Y.Z release tag")
    refused("--ref with a trailing newline", check(d, "--ref", "v1.0.0\n"), "is not a vX.Y.Z release tag")

    # 2c. a release-flow tag (from v1.9.14, here v2.0.0): no shelf in git; its published, signed
    #     orb-shelf zip is the reference for the open apps, a closed app is still its pin, and a tag
    #     whose release was never published is no reference at all: the walk goes back one release.
    d = make_root(work, "flow")
    pin(d, a, "v1.0.0")
    commit(d, "v1.0.0, the git-history era", "v1.0.0")
    pin(d, c, "v1.0.1")
    commit(d, "v2.0.0, cut by the release flow", "v2.0.0")
    pin(d, c, "v1.0.1")
    put(d, "docs/after.md", "work after the release\n")
    commit(d, "after v2.0.0")
    keys = os.path.join(KEYS, "trusted")
    env_ok = flow_release(os.path.join(work, "flow-releases"), "v2.0.0",
                          {"orb-shelf-v2.0.0.zip": shelf_zip(work, "flowzip", "v2.0.0")}, PRIV_A)
    passes("a published release-flow tag is measured by its signed orb-shelf zip",
           check(d, "--keys-dir", keys, env=env_ok), "bytes from orb-shelf-v2.0.0.zip")
    pin(d, b, "v1.0.1")
    refused("…and a closed app's changed bytes are refused by that tag's pin, which is in no zip",
            check(d, "--keys-dir", keys, env=env_ok), "changed since v2.0.0")
    pin(d, c, "v1.0.1")
    # a release that is gone, or that was left a draft: the shelf zip is the first thing asked of it
    gone = dict(os.environ, ORB_RELEASE_DOWNLOAD=os.path.join(work, "flow-none"))
    os.makedirs(os.path.join(work, "flow-none", "v2.0.0"), exist_ok=True)
    out = check(d, "--keys-dir", keys, env=gone)
    passes("a never-published release-flow tag is skipped for the release before it, in words", out,
           "app versions: v2.0.0 was never published (no orb-shelf-v2.0.0.zip); measuring against the release before it")
    passes("…and the run names the release it settled on", out, "bytes from git history (v1.0.0")
    refused("…but --ref naming one is a refusal, not a fallback",
            check(d, "--ref", "v2.0.0", "--keys-dir", keys, env=gone),
            "--ref v2.0.0 was never published: no orb-shelf-v2.0.0.zip")
    # its shelf published, and no sums at all to say the bytes are the release's
    nosums = flow_release(os.path.join(work, "flow-nosums"), "v2.0.0",
                          {"orb-shelf-v2.0.0.zip": shelf_zip(work, "flowzip3", "v2.0.0")})
    out = check(d, "--keys-dir", keys, env=nosums)
    passes("a release that published its shelf and no sums is skipped too", out,
           "was never published (no sha256sums.txt)")
    passes("…and the run settles on the release before it", out, "bytes from git history (v1.0.0")
    put(d, "docs/two.md", "work after v2.0.0\n")
    commit(d, "v2.0.1, cut and never published", "v2.0.1")
    os.makedirs(os.path.join(work, "flow-none", "v2.0.1"), exist_ok=True)
    out = check(d, "--keys-dir", keys, env=gone)
    passes("two never-published tags print two notices, newest first", out,
           "app versions: v2.0.1 was never published")
    passes("…one for each, and one settled reference", out,
           "app versions: v2.0.0 was never published (no orb-shelf-v2.0.0.zip); measuring against the release before it")
    passes("…the last release that shipped", out, "bytes from git history (v1.0.0")
    refused("…and --ref on the newest of them is still a refusal",
            check(d, "--ref", "v2.0.1", "--keys-dir", keys, env=gone), "--ref v2.0.1 was never published")
    # the one shape a local mirror cannot answer the way GitHub does: no directory at all is a fetch
    # that failed, and a fetch that failed is refused, not skipped (over https a gone release is a 404)
    refused("a mirror that is not a directory is a fetch failure, not a release that never published",
            check(d, "--keys-dir", keys, env=dict(os.environ, ORB_RELEASE_DOWNLOAD=os.path.join(work, "flow-absent"))),
            "is not a directory")
    env_bad = flow_release(os.path.join(work, "flow-untrusted"), "v2.0.0",
                           {"orb-shelf-v2.0.0.zip": shelf_zip(work, "flowzip2", "v2.0.0")}, PRIV_UNTRUSTED)
    refused("a release-flow zip whose sums a key keys/ does not pin is refused, not skipped",
            check(d, "--ref", "v2.0.0", "--keys-dir", keys, env=env_bad), "does not verify")

    # 3. via git history: a tag of the committed-file era (container + format 1 row)
    d = make_root(work, "history")
    put(d, "tools/orb-manager/apps/%s.orbapp" % SLUG, a)
    put(d, MANIFEST, json.dumps({"format": 1, "apps": [{"slug": SLUG, "version": "v1.0.0",
         "sha256": hashlib.sha256(a).hexdigest(), "source": "x", "licence": "x", "os_min": None}]}))
    commit(d, "v1.0.0, the shelf committed", "v1.0.0")
    os.remove(os.path.join(d, "tools", "orb-manager", "apps", SLUG + ".orbapp"))
    pin(d, a, "v1.0.0")
    passes("unchanged bytes pass via git history", check(d), "bytes from git history")
    pin(d, b, "v1.0.0")
    refused("changed bytes under the same version are refused via git history", check(d),
            "%s (vendored) changed since v1.0.0 but its version is v1.0.0" % SLUG)
    pin(d, a, "v1.0.0")

    # 3b. where a tag's row and the container it committed disagree, the row rules: it is the record
    #     of the bytes that release shipped, and a closed app's file is in no shelf and no release
    d = make_root(work, "pins")
    put(d, "%s/%s.orbapp" % (EMBED, SLUG), a)
    put(d, MANIFEST, json.dumps({"format": 1, "apps": [{"slug": SLUG, "version": "v1.0.0",
         "sha256": hashlib.sha256(c).hexdigest(), "source": "x", "licence": "x", "os_min": None}]}))
    commit(d, "v1.0.0, the row is the record", "v1.0.0")
    pin(d, c, "v1.0.0")
    passes("the row's pin, not the committed container, is what a closed app is measured against", check(d),
           "bytes from git history")

    # 3c. and across the apps split (apps-split-design §5.3): vendored here, source-built at the tag,
    #     where no row named it and the tree committed its container
    d = make_root(work, "split")
    put(d, "%s/%s.orbapp" % (EMBED, SLUG), a)
    put(d, "apps/%s/version.txt" % SLUG, "v1.0.0\n")
    commit(d, "v1.0.0, %s built from source" % SLUG, "v1.0.0")
    pin(d, a, "v1.0.0")
    passes("a closed app with no row at the tag is measured against the container that tag committed",
           check(d), "bytes from git history")
    pin(d, b, "v1.0.0")
    refused("…and its changed bytes are refused the same way", check(d), "changed since v1.0.0")
    pin(d, a, "v1.0.0")

    # 4. the firmware, by its sources
    put(d, "docs/notes.md", "a docs change\n")
    passes("a change outside the firmware sources passes", check(d))
    put(d, "main/main.c", "int main = 1;\n")
    refused("a firmware source change under the same version.txt", check(d),
            "firmware sources (main components")
    put(d, "version.txt", "v1.0.1\n")
    passes("and passes once version.txt is raised", check(d))
    commit(d, "v1.0.1 sources")
    passes("committed, it still passes against the reference", check(d))

    # 5. the toolchain (test-v1.9.15-1, 2026-11-30): a build with another clang is refused as a
    #    toolchain difference, never reported as changed apps
    toolchain(work)

    # 6. by the module, in words: what a shelf reading answers for a closed app, and what the walk
    #    reads out of make_embeds' own messages
    by_module(work)


def toolchain(work):
    spec = importlib.util.spec_from_file_location("cav_under_test", os.path.join(HERE, "check_app_versions.py"))
    cav = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cav)
    fakes = {}
    for name, says in (("c18", "Ubuntu clang version 18.1.3 (1ubuntu1)"), ("c21", "Ubuntu clang version 21.1.8"),
                       ("cjunk", "not a compiler")):
        p = os.path.join(work, name)
        with open(p, "w") as fh:
            fh.write("#!/bin/sh\necho '%s'\n" % says)
        os.chmod(p, 0o755)
        fakes[name] = p
    ok("clang --version is read for its major", cav.clang_major(fakes["c18"]) == 18 and cav.clang_major(fakes["c21"]) == 21)
    ok("an unreadable or missing clang has no major",
       cav.clang_major(fakes["cjunk"]) is None and cav.clang_major(os.path.join(work, "nope")) is None)
    sdk = cav.make_factory_apps.orbsdk
    was = sdk.CLANG
    try:
        for name, want in (("c18", "here is clang 18"), ("cjunk", "here is not a readable clang")):
            sdk.CLANG = fakes[name]
            try:
                cav.require_shelf_clang()
                ok("%s is refused" % name, False, "no refusal")
            except cav.Refusal as e:
                ok("%s is refused as a toolchain, not as changed apps" % name,
                   want in str(e) and "clang 21" in str(e) and "changed since" not in str(e), e)
        sdk.CLANG = fakes["c21"]
        cav.require_shelf_clang()
        ok("clang 21 is the shelf's clang", True)
        # and the refusal stands in front of the build: HEAD's apps are never built with another clang
        sdk.CLANG = fakes["c18"]
        called = []
        real = cav.make_factory_apps.containers
        cav.make_factory_apps.containers = lambda: called.append(1) or []
        try:
            cav.Head().built("clock")
            ok("the build is refused before it runs", False, "no refusal")
        except cav.Refusal:
            ok("the build is refused before it runs", not called)
        except Exception as e:      # the build ran with the wrong clang (here: the stub, no apps)
            ok("the build is refused before it runs", False, "the build ran: %r" % e)
        finally:
            cav.make_factory_apps.containers = real
    finally:
        sdk.CLANG = was


def by_module(work):
    """The two readings and the walk's words, called directly: what a shelf answers, and which
    make_embeds messages the walk reads as a release that never published."""
    spec = importlib.util.spec_from_file_location("cav_words", os.path.join(HERE, "check_app_versions.py"))
    cav = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cav)
    ref = shelf_ref(work, "mod", "v1.0.0")
    shelf = cav.ShelfRef(ref, "v1.0.0")
    try:
        got = shelf.app(SLUG, True)
        ok("a shelf reading refuses to speak for a closed app", False, "it answered %r" % (got,))
    except cav.Refusal as e:
        ok("a shelf reading refuses to speak for a closed app, in words",
           "%s is a closed app" % SLUG in str(e) and "ships in no shelf" in str(e), e)
    ver, sha = shelf.app("clock", False)
    with open(os.path.join(ref, "clock.orbapp"), "rb") as fh:
        data = fh.read()
    ok("a shelf reading answers an open app from its row",
       ver == "v1.0.0" and sha == hashlib.sha256(data).hexdigest(), (ver, sha))
    one = blob(work, "v1.0.0")
    ok("a manifest's row answers a closed app, version and sha256 together",
       cav.vendored_row(json.dumps({"format": 2, "apps": [row(one, "v1.0.0")]}), SLUG) == row(one, "v1.0.0"))
    ok("no manifest, no row",
       cav.vendored_row(None, SLUG) is None and cav.vendored_row("not json", SLUG) is None
       and cav.vendored_row('{"format": 2, "apps": []}', SLUG) is None)
    name = "orb-shelf-v2.0.0.zip"
    ok("a release with no sums reads as never published, whatever it was",
       cav.unpublished_why("the release v2.0.0 has no sha256sums.txt (/mirror/v2.0.0)", "v2.0.0", name)
       == "no sha256sums.txt")
    ok("a release that shipped no shelf reads as published without one",
       cav.unpublished_why("the release v2.0.0 has no %s (/mirror/v2.0.0)" % name, "v2.0.0", name)
       == "no " + name)
    ok("a sums file that does not verify is no such notice",
       cav.unpublished_why("v2.0.0's sha256sums.txt.sig does not verify against keys/: unknown key", "v2.0.0", name)
       is None
       and cav.unpublished_why("fetching https://github.com/x: HTTP 503 Service Unavailable", "v2.0.0", name) is None
       and cav.unpublished_why("the release v1.9.9 has no sha256sums.txt (/mirror)", "v2.0.0", name) is None)


if __name__ == "__main__":
    sys.exit(main())
