#!/usr/bin/env python3
"""make_dev.py — `make dev`: a development build, signed or not, never committed (release-flow §11).

    make dev                                    firmware (idf.py build + pack) and the in-tree shelf apps
    make dev APP=clock                          one app only, no firmware
    make dev SIGN_KEY=/path/outside/repo.pem    the same, signed with that key
    python3 tools/make_dev.py [--app SLUG] [--sign-key PEM] [--keys-dir DIR] [--out DIR]

For fast iteration on DOCKER-BOY or a laptop (docs/specs/release-flow-design.md §11, as ruled
2026-11-29, Q8). Every output lands under the gitignored dist/dev/ and its name carries
`-dev-<git describe>`, so a file found on an orb or a disk is recognisable as a dev build:

    dist/dev/firmware/orb-firmware-<version>-dev-<describe>.zip
    dist/dev/apps/<slug>-dev-<describe>.orbapp

Then pick the file in a released Orb Manager: Flash firmware -> "A file from this computer", or
Library -> import the .orbapp -> Install (§11.3). `make embeds EMBED_FROM=dist/dev` builds an Orb
Manager around them instead (§11.4).

The firmware is `idf.py build` when ESP-IDF is exported (IDF_PATH set and idf.py on PATH), then
tools/orb-manager/packaging/orb-firmware.sh over build/; with no ESP-IDF but a build/ already
there it packs that build and says so; with neither it says it skipped the firmware. The apps are
tools/make_factory_apps.py --out, every shelf app or --app's one.

Signing (ruled Q8: dev builds are signed with the release keys, so a test build installs on any
orb without developer mode): with --sign-key / SIGN_KEY, tools/orbsign.py is the one signer —
`sign-bundle` on the firmware, `sign-app` on each app — and each output is verified against the
pinned keys afterwards (`verify-bundle` / `verify-app --keys-dir`). Before anything is built the
key is refused when:
  * its path (symlinks resolved) is inside this repository: a key never lives in a checkout,
    where one `git add -f` publishes it;
  * its id — `orbsign.py key-id` of its public half, which `openssl pkey -pubout` writes — is not
    one of the ids of <keys dir>/release/*.pem (keys/ by default; KEYS_DIR= points it at a
    fixture set for tests).
The private key is read only by openssl (for its public half) and tools/orbsign.py; nothing here
prints, copies or writes it. Exit 0 built, 1 refused or a step failed, 2 usage.
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, os.pardir))
ORBSIGN = os.path.join(HERE, "orbsign.py")
PACK_FW = os.path.join(ROOT, "tools", "orb-manager", "packaging", "orb-firmware.sh")


class DevError(RuntimeError):
    pass


def run(cmd, what, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-15:])
        raise DevError("%s failed (exit %d):\n%s" % (what, r.returncode, tail))
    return r.stdout


def describe():
    r = subprocess.run(["git", "-C", ROOT, "describe", "--tags", "--match", "v[0-9]*", "--always", "--dirty"],
                       capture_output=True, text=True)
    d = r.stdout.strip() if r.returncode == 0 else ""
    return d or "unknown"


def key_id(pem):
    return run([sys.executable, ORBSIGN, "key-id", pem], "orbsign.py key-id %s" % os.path.basename(pem)).strip()


def check_key(key, keys_dir):
    """Refuse a key inside the repo or one whose id is not a pinned release key's; returns its id."""
    real = os.path.realpath(key)
    if not os.path.isfile(real):
        raise DevError("SIGN_KEY %s is not a file" % key)
    root = os.path.realpath(ROOT)
    if os.path.commonpath([real, root]) == root:
        raise DevError("SIGN_KEY %s is inside the repository (%s): keep the key outside every checkout "
                       "(DOCKER-BOY: ~/docker/secrets/, mode 600)" % (key, root))
    pinned = sorted(glob.glob(os.path.join(keys_dir, "release", "*.pem")))
    if not pinned:
        raise DevError("%s/release/ holds no .pem to hold the key to" % keys_dir)
    ids = {key_id(p): os.path.basename(p) for p in pinned}
    with tempfile.TemporaryDirectory(prefix="make-dev-pub-") as td:
        pub = os.path.join(td, "key.pub.pem")
        r = subprocess.run(["openssl", "pkey", "-in", real, "-pubout", "-out", pub, "-passin", "pass:"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode or not os.path.isfile(pub):
            raise DevError("openssl could not read the public half of SIGN_KEY %s (not a private key, or an "
                           "encrypted one)" % key)
        kid = key_id(pub)
    if kid not in ids:
        raise DevError("the signing key (%s) is not one of the ids in %s/release/ (%s)"
                       % (kid, keys_dir, ", ".join("%s %s" % (n, i[:12]) for i, n in sorted(ids.items()))))
    return kid, ids[kid]


def idf_ready():
    return bool(os.environ.get("IDF_PATH")) and shutil.which("idf.py") is not None


def firmware(out, tag, key, keys_dir, scratch):
    """The firmware zip under out/firmware/, or a SKIP line."""
    build = os.path.join(ROOT, "build")
    if idf_ready():
        # reconfigure first: CMake caches the version stamp (version.txt, the commit, -dirty) at
        # configure time, so a build/ configured before a commit or a version bump would pack a
        # stale stamp, and orbpack refuses a -dirty one even once the tree is clean
        print("firmware: idf.py reconfigure build")
        r = subprocess.run(["idf.py", "reconfigure", "build"], cwd=ROOT, stdout=subprocess.DEVNULL)
        if r.returncode:
            raise DevError("idf.py build failed (run it yourself to see why)")
    elif os.path.isfile(os.path.join(build, "flasher_args.json")):
        print("firmware: no ESP-IDF exported; packing the build/ already there (it may be older than the tree)")
    else:
        return "SKIP firmware: no ESP-IDF exported (. $IDF_PATH/export.sh) and no build/ to pack"
    with open(os.path.join(ROOT, "version.txt")) as f:
        version = f.read().strip()
    base = version.split("-")[0] if version.count("-") == 1 and version.split("-")[1].isdigit() else version
    tmp = os.path.join(scratch, "firmware")
    run([PACK_FW, base, tmp, build], "orb-firmware.sh")
    got = glob.glob(os.path.join(tmp, "orb-firmware-*.zip"))
    if len(got) != 1:
        raise DevError("orb-firmware.sh left %d zips in its out dir" % len(got))
    dest = os.path.join(out, "firmware", "orb-firmware-%s-dev-%s.zip" % (base, tag))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if key:
        run([sys.executable, ORBSIGN, "sign-bundle", "--key", key, got[0], got[0] + ".signed"], "orbsign.py sign-bundle")
        os.replace(got[0] + ".signed", got[0])
        run([sys.executable, ORBSIGN, "verify-bundle", "--keys-dir", keys_dir, got[0]], "orbsign.py verify-bundle")
    shutil.move(got[0], dest)
    return "firmware: %s%s" % (os.path.relpath(dest, ROOT) if dest.startswith(ROOT) else dest,
                               " (signed, verified)" if key else " (unsigned)")


def apps(out, tag, only, key, keys_dir, scratch):
    tmp = os.path.join(scratch, "apps")
    run([sys.executable, os.path.join(HERE, "make_factory_apps.py"), "--out", tmp], "make_factory_apps.py --out")
    built = sorted(f[:-len(".orbapp")] for f in os.listdir(tmp) if f.endswith(".orbapp"))
    if only and only not in built:
        raise DevError("APP=%s is not a shelf app of this tree (%s)" % (only, ", ".join(built)))
    lines = []
    for slug in ([only] if only else built):
        src = os.path.join(tmp, slug + ".orbapp")
        if key:
            run([sys.executable, ORBSIGN, "sign-app", "--key", key, src, src + ".signed"], "orbsign.py sign-app %s" % slug)
            os.replace(src + ".signed", src)
            run([sys.executable, ORBSIGN, "verify-app", "--keys-dir", keys_dir, src], "orbsign.py verify-app %s" % slug)
        dest = os.path.join(out, "apps", "%s-dev-%s.orbapp" % (slug, tag))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.move(src, dest)
        lines.append("app: %s%s" % (os.path.relpath(dest, ROOT) if dest.startswith(ROOT) else dest,
                                    " (signed, verified)" if key else " (unsigned)"))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(prog="make_dev.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--app", metavar="SLUG", help="one shelf app only, and no firmware (APP=)")
    ap.add_argument("--sign-key", metavar="PEM", help="sign every output with this release key (SIGN_KEY=)")
    ap.add_argument("--keys-dir", default=os.path.join(ROOT, "keys"),
                    help="the pinned keys the signing key and the outputs are held to (KEYS_DIR=; default keys/)")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist", "dev"), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    out, keys_dir = os.path.abspath(a.out), os.path.abspath(a.keys_dir)
    try:
        key = None
        if a.sign_key:
            kid, name = check_key(a.sign_key, keys_dir)
            key = os.path.realpath(a.sign_key)
            print("signing with %s (%s, the id of %s/release/%s)" % (a.sign_key, kid[:12], keys_dir, name))
        tag = describe()
        with tempfile.TemporaryDirectory(prefix="make-dev-") as scratch:
            lines = [] if a.app else [firmware(out, tag, key, keys_dir, scratch)]
            lines += apps(out, tag, a.app, key, keys_dir, scratch)
    except DevError as e:
        sys.stderr.write("refused: %s\n" % e)
        return 1
    for ln in lines:
        print(ln)
    print("dev: outputs under %s, never committed (dist/ is gitignored); import them in a released Orb Manager"
          % (os.path.relpath(out, ROOT) if out.startswith(ROOT) else out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
