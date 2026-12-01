#!/usr/bin/env python3
"""host_make_embeds_test.py — `make embeds`' sources and refusals (tools/make_embeds.py).

Run:  python3 tools/host_make_embeds_test.py
Exit 0 = every case ok; the suite stops at the first FAIL.

make_embeds.py fills Orb Manager's gitignored embed paths (docs/specs/release-flow-design.md
§11.4). Its vendored half is vendor_app.py --fetch-pinned (tools/host_vendored_shelf_test.py holds
every refusal of that); this suite holds the rest, in-process against a throw-away root so
nothing is written into this checkout:

  * the reference release's file is taken only when its sha256 is in that release's
    sha256sums.txt AND the sums' signature verifies against the pinned keys: a fixture release
    signed with TEST-ONLY-release-a (tests/fixtures/keys/private) against
    tests/fixtures/keys/trusted passes; a changed file, a sums file that does not list it, a
    signature bound to another tag, an untrusted key and a missing file are each refused;
  * the firmware's order of sources: --from DIR's one bundle (two are refused), a bundle
    already there is kept, and with neither the reference release's file is fetched;
  * --from DIR's apps/<slug>-dev-*.orbapp lands under the slug, and a file naming no shelf app
    is refused;
  * bad arguments exit 2.
No key is created and none but the TEST-ONLY fixtures is read.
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
sys.path.insert(0, HERE)
import make_embeds as me            # noqa: E402

KEYS = os.path.join(ROOT, "tests", "fixtures", "keys")
TRUSTED = os.path.join(KEYS, "trusted")
PRIV_A = os.path.join(KEYS, "private", "TEST-ONLY-release-a.pem")
PRIV_UNTRUSTED = os.path.join(KEYS, "private", "TEST-ONLY-untrusted-release.pem")
TAG = "v9.9.9"
N = [0]


def ok(case, cond, detail=""):
    if not cond:
        print("FAIL  %s%s" % (case, (" — " + str(detail)[-600:]) if detail else ""))
        print("      (%d assertions passed before it)" % N[0])
        sys.exit(1)
    N[0] += 1
    print("ok    %s" % case)


def refused(case, fn, needle):
    try:
        fn()
    except me.EmbedError as e:
        ok(case, needle in str(e), "wanted %r in %r" % (needle, str(e)))
        return
    ok(case, False, "no refusal (wanted %r)" % needle)


def sign_sums(sums, out, tag, key=PRIV_A):
    subprocess.run([sys.executable, os.path.join(HERE, "orbsign.py"), "sign-sums", "--key", key, "--tag", tag,
                    sums, out], check=True, capture_output=True)


def release(d, files, tag=TAG, listed=None, sig_tag=None, key=PRIV_A):
    """A local release folder <d>/<tag>/ with files, sha256sums.txt and its .sig."""
    r = os.path.join(d, tag)
    os.makedirs(r, exist_ok=True)
    for n, data in files.items():
        with open(os.path.join(r, n), "wb") as f:
            f.write(data)
    with open(os.path.join(r, "sha256sums.txt"), "w") as f:
        for n in sorted(listed if listed is not None else files):
            f.write("%s  %s\n" % (hashlib.sha256(files[n]).hexdigest(), n))
    sign_sums(os.path.join(r, "sha256sums.txt"), os.path.join(r, "sha256sums.txt.sig"), sig_tag or tag, key)
    return d


def main():
    work = tempfile.mkdtemp(prefix="make-embeds-")
    try:
        cases(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("%d assertions ok" % N[0])
    print("ALL PASS")
    return 0


def bundle_zip(version):
    """A firmware bundle carrying only what make_embeds reads: flash.json's version."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("flash.json", json.dumps({"format": 1, "version": version, "chip": "esp32s3"}))
    return b.getvalue()


def cases(work):
    zipb = bundle_zip(TAG + "+abc1234")         # the reference release's bundle, stamped as CI stamps it
    name = "orb-firmware-%s.zip" % TAG

    # 1. the reference release's file, held to its signed sums
    good = release(os.path.join(work, "good"), {name: zipb})
    ok("a file listed in signed sums is taken", me.release_file(TAG, name, TRUSTED, good) == zipb)
    bad = release(os.path.join(work, "changed"), {name: zipb})
    with open(os.path.join(bad, TAG, name), "wb") as f:
        f.write(zipb + b"x")
    refused("a file whose sha256 is not the signed sums'", lambda: me.release_file(TAG, name, TRUSTED, bad),
            "is not the signed sums'")
    nol = release(os.path.join(work, "unlisted"), {name: zipb, "other.txt": b"x"}, listed=["other.txt"])
    refused("a file the signed sums do not list", lambda: me.release_file(TAG, name, TRUSTED, nol), "does not list")
    other = release(os.path.join(work, "othertag"), {name: zipb}, sig_tag="v9.9.8")
    refused("sums signed for another tag", lambda: me.release_file(TAG, name, TRUSTED, other), "does not verify")
    untr = release(os.path.join(work, "untrusted"), {name: zipb}, key=PRIV_UNTRUSTED)
    refused("sums signed by a key keys/ does not pin", lambda: me.release_file(TAG, name, TRUSTED, untr),
            "does not verify")
    refused("a release without the file", lambda: me.release_file(TAG, "orb-shelf-%s.zip" % TAG, TRUSTED, good),
            "has no orb-shelf-%s.zip" % TAG)
    refused("a release folder that is not there", lambda: me.release_file("v0.0.1", name, TRUSTED, good),
            "is not a directory")
    os.environ[me.RELEASE_ENV] = good
    ok("ORB_RELEASE_DOWNLOAD names the release source", me.release_file(TAG, name, TRUSTED) == zipb)

    # 2. the firmware's order of sources, against a throw-away root
    root = os.path.join(work, "root")
    os.makedirs(root)
    me.ROOT = root
    with open(os.path.join(root, "version.txt"), "w") as f:
        f.write(TAG + "\n")
    me.idf_ready = lambda: False                 # this host's ESP-IDF must not decide the cases
    me.idf_exportable = lambda: False
    bundle = os.path.join(root, me.BUNDLE_REL)
    real_ref = me.reference_tag
    me.reference_tag = lambda: TAG
    line = me.firmware(None, TRUSTED)
    ok("no --from, no build/, no bundle: the reference release's file, verified",
       open(bundle, "rb").read() == zipb and "signed sums verified" in line, line)
    ok("a bundle already there is kept", "kept" in me.firmware(None, TRUSTED))
    # main after its version bump: version.txt moved past every release
    with open(os.path.join(root, "version.txt"), "w") as f:
        f.write("v9.9.10\n")
    refused("a kept bundle older than version.txt is not kept, and no release has this version",
            lambda: me.firmware(None, TRUSTED), "version.txt says v9.9.10 and the newest release is v9.9.9")
    ok("…and the refusal left the old bundle as it was", open(bundle, "rb").read() == zipb)
    with open(os.path.join(root, "version.txt"), "w") as f:
        f.write("v9.9.9-2\n")
    ok("a hub-only rebuild (-2) takes its release's firmware", "kept" in me.firmware(None, TRUSTED))
    calls = []
    real_run = me.subprocess.run
    me.idf_ready = lambda: True
    me.subprocess.run = lambda cmd, *a, **k: (calls.append(cmd), subprocess.CompletedProcess(cmd, 1, "", ""))[1]
    try:
        refused("with ESP-IDF exported it rebuilds the tree's own firmware, reconfigured first",
                lambda: me.firmware(None, TRUSTED), "idf.py reconfigure build failed")
        ok("…as one idf.py reconfigure build", calls and calls[0][:3] == ["idf.py", "reconfigure", "build"], calls)
    finally:
        me.subprocess.run = real_run
        me.idf_ready = lambda: False
    # IDF installed but not exported in this shell (a gate exporting it only inside one subshell):
    # the reconfigure still runs, through export.sh, so a build/ made over uncommitted edits is
    # not packed with its stale -dirty stamp (v1916 worker rounds, 2026-11-30)
    calls = []
    me.idf_exportable = lambda: True
    me.subprocess.run = lambda cmd, *a, **k: (calls.append(cmd), subprocess.CompletedProcess(cmd, 1, "", ""))[1]
    try:
        refused("with ESP-IDF installed but not exported it still reconfigures, through export.sh",
                lambda: me.firmware(None, TRUSTED), "idf.py reconfigure build failed")
        ok("…as bash sourcing export.sh, then idf.py reconfigure build",
           calls and calls[0][:2] == ["bash", "-c"] and "export.sh" in calls[0][2] and "idf.py reconfigure build" in calls[0][2], calls)
    finally:
        me.subprocess.run = real_run
        me.idf_exportable = lambda: False
    with open(os.path.join(root, "version.txt"), "w") as f:
        f.write(TAG + "\n")
    src = os.path.join(work, "from")
    os.makedirs(os.path.join(src, "firmware"))
    with open(os.path.join(src, "firmware", "orb-firmware-v1.9.14-dev-v1.9.13-5-gabc.zip"), "wb") as f:
        f.write(b"dev bundle")
    line = me.firmware(src, TRUSTED)
    ok("--from DIR's one bundle wins", open(bundle, "rb").read() == b"dev bundle" and "from" in line, line)
    with open(os.path.join(src, "firmware", "orb-firmware-second.zip"), "wb") as f:
        f.write(b"x")
    refused("two bundles under --from are refused", lambda: me.firmware(src, TRUSTED), "holds 2 bundles")
    os.remove(bundle)
    me.reference_tag = lambda: None
    refused("nothing to take the firmware from", lambda: me.firmware(None, TRUSTED), "no vX.Y.Z release tag")
    me.reference_tag = real_ref

    # 3. --from apps: a make dev output lands under its slug; a stranger is refused
    shelf = os.path.join(root, "tools", "orb-manager", "apps")
    os.makedirs(shelf)
    with open(os.path.join(shelf, "clock.orbapp"), "wb") as f:
        f.write(b"fresh build")
    os.makedirs(os.path.join(src, "apps"))
    with open(os.path.join(src, "apps", "clock-dev-v1.9.13-5-gabc.orbapp"), "wb") as f:
        f.write(b"dev clock")
    real_run = me.subprocess.run
    me.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, "wrote tools/orb-manager/apps", "")
    try:
        lines = me.in_tree_apps(src)
        ok("a make dev app overlays the fresh build under its slug",
           open(os.path.join(shelf, "clock.orbapp"), "rb").read() == b"dev clock" and any("from" in x for x in lines), lines)
        with open(os.path.join(src, "apps", "ghost-dev-x.orbapp"), "wb") as f:
            f.write(b"x")
        refused("a --from app that names no shelf app", lambda: me.in_tree_apps(src), "names no shelf app of this tree")
    finally:
        me.subprocess.run = real_run

    # 4. arguments
    r = subprocess.run([sys.executable, os.path.join(HERE, "make_embeds.py"), "--from", os.path.join(work, "nowhere")],
                       capture_output=True, text=True)
    ok("--from a directory that is not there exits 2", r.returncode == 2 and "is not a directory" in r.stderr, r.stderr)
    r = subprocess.run([sys.executable, os.path.join(HERE, "make_embeds.py"), "--bogus"], capture_output=True, text=True)
    ok("an unknown flag exits 2", r.returncode == 2, r.stderr)


if __name__ == "__main__":
    sys.exit(main())
