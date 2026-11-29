#!/usr/bin/env python3
"""host_make_dev_test.py — `make dev`'s outputs, its signing and its key refusals (tools/make_dev.py).

Run:  python3 tools/host_make_dev_test.py
Exit 0 = every case ok; the suite stops at the first FAIL.

Only TEST-ONLY keys, never a real one: tests/fixtures/keys/private/TEST-ONLY-release-a.pem is
copied to a scratch directory OUTSIDE this checkout (make dev refuses a key inside it), and the
pinned set is tests/fixtures/keys/trusted (--keys-dir, the Makefile's KEYS_DIR=). Outputs go to a
scratch --out, so nothing lands in this tree's dist/dev/. Cases (release-flow-design §11.1, §11.2
as ruled):
  * APP=clock, signed: one dist/dev-style file named <slug>-dev-<git describe>.orbapp, release-signed
    and verified by tools/orbsign.py against the pinned set; `git status` unchanged;
  * unsigned: the same name, no trailer;
  * refused before anything is built: a key path inside the repository (the fixture's own path),
    a key not in <keys dir>/release/ (TEST-ONLY-untrusted-release), an app key (another role, and
    a P-256 key), the fixture key against the REAL keys/ (its id is no release key's), a file that
    is no key, a missing file, an unknown APP; and argparse's exit 2.
The firmware half (idf.py build + orb-firmware.sh) needs ESP-IDF and minutes; it is exercised by
`make dev` itself in the toolchain image, not here.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(HERE, "make_dev.py")
PRIV = os.path.join(ROOT, "tests", "fixtures", "keys", "private")
TRUSTED = os.path.join(ROOT, "tests", "fixtures", "keys", "trusted")
N = [0]


def ok(case, cond, detail=""):
    if not cond:
        print("FAIL  %s%s" % (case, (" — " + str(detail)[-800:]) if detail else ""))
        print("      (%d assertions passed before it)" % N[0])
        sys.exit(1)
    N[0] += 1
    print("ok    %s" % case)


def run(*args):
    r = subprocess.run([sys.executable, TOOL] + list(args), capture_output=True, text=True, timeout=600)
    return r.returncode, r.stdout + r.stderr


def refused(case, rc_out, needle):
    rc, out = rc_out
    ok(case, rc == 1 and needle in out and "app: " not in out, "rc %d, wanted %r in:\n%s" % (rc, needle, out))


def status():
    return subprocess.run(["git", "-C", ROOT, "status", "--porcelain"], capture_output=True, text=True).stdout


def main():
    work = tempfile.mkdtemp(prefix="make-dev-test-")
    try:
        cases(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("%d assertions ok" % N[0])
    print("ALL PASS")
    return 0


def cases(work):
    keys = os.path.join(work, "keys")
    os.makedirs(keys, mode=0o700)
    for n in ("TEST-ONLY-release-a.pem", "TEST-ONLY-untrusted-release.pem", "TEST-ONLY-app-a.pem"):
        shutil.copyfile(os.path.join(PRIV, n), os.path.join(keys, n))
        os.chmod(os.path.join(keys, n), 0o600)
    key = os.path.join(keys, "TEST-ONLY-release-a.pem")
    before = status()
    out = os.path.join(work, "dev")

    rc, txt = run("--app", "clock", "--sign-key", key, "--keys-dir", TRUSTED, "--out", out)
    ok("APP=clock SIGN_KEY=<outside the repo> builds", rc == 0, txt)
    files = sorted(os.listdir(os.path.join(out, "apps")))
    ok("one output, named <slug>-dev-<git describe>.orbapp",
       len(files) == 1 and re.match(r"^clock-dev-[0-9A-Za-z.+_-]+\.orbapp$", files[0]), files)
    ok("and no firmware for APP=", not os.path.exists(os.path.join(out, "firmware")))
    p = os.path.join(out, "apps", files[0])
    v = subprocess.run([sys.executable, os.path.join(HERE, "orbsign.py"), "verify-app", "--keys-dir", TRUSTED, p],
                       capture_output=True, text=True)
    ok("it is release-signed and verifies against the pinned set", v.returncode == 0 and "release" in v.stdout,
       v.stdout + v.stderr)
    ok("the tree's git status did not move", status() == before, status())

    out2 = os.path.join(work, "dev-unsigned")
    rc, txt = run("--app", "clock", "--out", out2)
    f2 = os.listdir(os.path.join(out2, "apps"))
    data = open(os.path.join(out2, "apps", f2[0]), "rb").read()
    ok("without SIGN_KEY the app is built unsigned", rc == 0 and data[-8:] != b"ORBSIG01" and "(unsigned)" in txt, txt)

    nokey = os.path.join(work, "dev-refused")
    refused("a key path inside the repository",
            run("--app", "clock", "--sign-key", os.path.join(PRIV, "TEST-ONLY-release-a.pem"), "--keys-dir", TRUSTED,
                "--out", nokey), "is inside the repository")
    link = os.path.join(work, "link.pem")
    os.symlink(os.path.join(PRIV, "TEST-ONLY-release-a.pem"), link)
    refused("a symlink outside the repo to a key inside it", run("--app", "clock", "--sign-key", link, "--keys-dir",
            TRUSTED, "--out", nokey), "is inside the repository")
    refused("a release key the pinned set does not carry",
            run("--app", "clock", "--sign-key", os.path.join(keys, "TEST-ONLY-untrusted-release.pem"), "--keys-dir",
                TRUSTED, "--out", nokey), "is not one of the ids in")
    refused("an app key (another role)",
            run("--app", "clock", "--sign-key", os.path.join(keys, "TEST-ONLY-app-a.pem"), "--keys-dir", TRUSTED,
                "--out", nokey), "is not one of the ids in")
    refused("the fixture key against the real keys/ (its id is no release key's)",
            run("--app", "clock", "--sign-key", key, "--out", nokey), "is not one of the ids in %s" % os.path.join(ROOT, "keys"))
    junk = os.path.join(keys, "junk.pem")
    with open(junk, "w") as f:
        f.write("not a key\n")
    refused("a file that is no key", run("--app", "clock", "--sign-key", junk, "--keys-dir", TRUSTED, "--out", nokey),
            "openssl could not read the public half")
    refused("a key file that is not there",
            run("--app", "clock", "--sign-key", os.path.join(keys, "nope.pem"), "--keys-dir", TRUSTED, "--out", nokey),
            "is not a file")
    refused("an APP that is not a shelf app", run("--app", "ghost", "--out", nokey), "APP=ghost is not a shelf app")
    ok("and the refusals wrote nothing", not os.path.exists(os.path.join(nokey, "apps")))
    rc, _ = run("--bogus")
    ok("an unknown flag exits 2", rc == 2)


if __name__ == "__main__":
    sys.exit(main())
