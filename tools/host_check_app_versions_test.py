#!/usr/bin/env python3
"""host_check_app_versions_test.py — ruling 39 without committed bytes (release-flow-design §4.3).

Run:  python3 tools/host_check_app_versions_test.py
Exit 0 = every case ok; the suite stops at the first FAIL.

tools/check_app_versions.py measures HEAD against the newest vX.Y.Z tag. Since the release flow
the tree commits no shelf file, so the reference's bytes come from that release's
orb-shelf-<ref>.zip (--shelf-ref DIR, an unpacked copy, written here by the real
tools/orb-manager/packaging/orb-shelf.py) or, for every tag before the switch, from git history; the
firmware is held by its sources. Each case runs the real tool in a throw-away git root (the tools
under test copied in, a stand-in vendored app written by tools/orbapp.py, no in-tree app):

  * via orb-shelf: unchanged bytes pass; changed bytes under the same version are refused; a
    raised version passes; a lowered one is refused; a shelf dir of another tag, a tampered
    file and a missing shelf.json are refused;
  * via git history (a tag that still committed its container, format 1 manifest): unchanged
    bytes pass, changed bytes under the same version are refused;
  * the firmware: a change under main/ with version.txt unraised is refused, raised passes, a
    docs-only change passes;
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

TOOLS = ("check_app_versions.py", "make_factory_apps.py", "vendored_apps.py", "orbapp.py", "release_bundle_check.py",
         "make_embeds.py", "vendor_app.py", "orbsign.py")
KEYS = os.path.join(ROOT, "tests", "fixtures", "keys")
PRIV_A = os.path.join(KEYS, "private", "TEST-ONLY-release-a.pem")
PRIV_UNTRUSTED = os.path.join(KEYS, "private", "TEST-ONLY-untrusted-release.pem")
SLUG = "standin"
COMMIT = "ab" * 20
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
N = [0]
MANIFEST = "tools/orb-manager/apps/vendored.json"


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


def shelf_zip(work, name, tag, data):
    """orb-shelf-<tag>.zip carrying `data` as the stand-in, by the real packer (its bytes)."""
    src = os.path.join(work, name + "-src")
    put(src, "apps/%s.orbapp" % SLUG, data)
    put(src, "themes/x-scope.orbtheme", b"theme")
    out = os.path.join(work, name + "-zip")
    rc, txt = run([sys.executable, os.path.join(HERE, "orb-manager", "packaging", "orb-shelf.py"), tag, out,
                   os.path.join(src, "apps"), os.path.join(src, "themes")], ROOT)
    assert rc == 0, txt
    with open(os.path.join(out, "orb-shelf-%s.zip" % tag), "rb") as f:
        return f.read()


def flow_release(d, tag, zipb, key):
    """A local published release <d>/<tag>/ with the shelf zip and signed sums; the env that serves it."""
    r = os.path.join(d, tag)
    os.makedirs(r, exist_ok=True)
    name = "orb-shelf-%s.zip" % tag
    with open(os.path.join(r, name), "wb") as f:
        f.write(zipb)
    with open(os.path.join(r, "sha256sums.txt"), "w") as f:
        f.write("%s  %s\n" % (hashlib.sha256(zipb).hexdigest(), name))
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


def blob(work, version, title="Stand-in"):
    d = tempfile.mkdtemp(dir=work)
    p = os.path.join(d, SLUG + ".orbapp")
    orbapp.write_container(p, SLUG, title, version=version, serial=orbapp.serial_of_version(version))
    return open(p, "rb").read()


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


def shelf_ref(work, name, tag, data):
    """An unpacked orb-shelf-<tag>.zip carrying `data` as the stand-in, by the real packer."""
    src = os.path.join(work, name + "-src")
    put(src, "apps/%s.orbapp" % SLUG, data)
    put(src, "themes/x-scope.orbtheme", b"theme")
    out = os.path.join(work, name + "-zip")
    rc, txt = run([sys.executable, os.path.join(HERE, "orb-manager", "packaging", "orb-shelf.py"), tag, out,
                   os.path.join(src, "apps"), os.path.join(src, "themes")], ROOT)
    assert rc == 0, txt
    dest = os.path.join(work, name)
    zipfile.ZipFile(os.path.join(out, "orb-shelf-%s.zip" % tag)).extractall(dest)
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

    # 2. via orb-shelf: the reference release committed no shelf file
    d = make_root(work, "shelf")
    pin(d, a, "v1.0.0")
    commit(d, "v1.0.0, released by CI", "v1.0.0")
    ref = shelf_ref(work, "ref1", "v1.0.0", a)
    passes("unchanged bytes pass via orb-shelf", check(d, "--shelf-ref", ref), "bytes from orb-shelf-v1.0.0.zip")
    pin(d, b, "v1.0.0")
    refused("changed bytes under the same version are refused via orb-shelf", check(d, "--shelf-ref", ref),
            "%s (vendored) changed since v1.0.0 but its version is v1.0.0" % SLUG)
    pin(d, c, "v1.0.1")
    passes("a raised version passes", check(d, "--shelf-ref", ref))
    pin(d, old, "v0.9.9")
    refused("a lowered version is refused", check(d, "--shelf-ref", ref), "its version is v0.9.9")
    pin(d, a, "v1.0.0")
    refused("a shelf dir of another release", check(d, "--shelf-ref", shelf_ref(work, "ref2", "v0.9.0", a)),
            "is the shelf of v0.9.0, and the reference release is v1.0.0")
    tampered = shelf_ref(work, "ref3", "v1.0.0", a)
    put(tampered, SLUG + ".orbapp", b)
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
    #     orb-shelf zip is the reference, and one that was never published is no reference at all
    d = make_root(work, "flow")
    pin(d, a, "v1.0.0")
    commit(d, "v1.0.0, the git-history era", "v1.0.0")
    pin(d, c, "v1.0.1")
    commit(d, "v2.0.0, cut by the release flow", "v2.0.0")
    pin(d, c, "v1.0.1")
    put(d, "docs/after.md", "work after the release\n")
    commit(d, "after v2.0.0")
    rel = os.path.join(work, "flow-releases")
    env_ok = flow_release(rel, "v2.0.0", shelf_zip(work, "flowzip", "v2.0.0", c), PRIV_A)
    passes("a published release-flow tag is measured by its signed orb-shelf zip",
           check(d, "--keys-dir", os.path.join(KEYS, "trusted"), env=env_ok), "orb-shelf-v2.0.0.zip")
    pin(d, b, "v1.0.1")
    refused("…and bytes changed under its version are refused against that zip",
            check(d, "--keys-dir", os.path.join(KEYS, "trusted"), env=env_ok), "changed since v2.0.0")
    pin(d, c, "v1.0.1")
    env_none = dict(os.environ, ORB_RELEASE_DOWNLOAD=os.path.join(work, "flow-none"))
    os.makedirs(os.path.join(work, "flow-none", "v2.0.0"), exist_ok=True)
    passes("an unpublished release-flow tag is skipped for the release before it",
           check(d, "--keys-dir", os.path.join(KEYS, "trusted"), env=env_none), "v2.0.0 was never published")
    refused("…but not when --ref names it", check(d, "--ref", "v2.0.0", "--keys-dir", os.path.join(KEYS, "trusted"),
            env=env_none), "--ref v2.0.0 was never published")
    rel_bad = os.path.join(work, "flow-untrusted")
    env_bad = flow_release(rel_bad, "v2.0.0", shelf_zip(work, "flowzip2", "v2.0.0", c), PRIV_UNTRUSTED)
    refused("a release-flow zip whose sums a key keys/ does not pin is refused, not skipped",
            check(d, "--keys-dir", os.path.join(KEYS, "trusted"), env=env_bad), "does not verify")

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


if __name__ == "__main__":
    sys.exit(main())
