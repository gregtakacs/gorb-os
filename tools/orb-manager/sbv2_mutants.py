#!/usr/bin/env python3
"""The hub's firmware-signature rules, mutated (spec §19, BF19).

Each mutant takes one refusal rule out of internal/firmware/sbv2.go — the block CRC, the
magic byte, the trusted-key membership, the PSS verify, the digest-vs-image compare, the
sector-without-its-image guard, the no-sector size case — in a copy of this package, and
runs the firmware package's Go tests against it. Every mutant must make them fail: a rule
nothing catches is a rule the hostile-fixture suite does not actually pin.

Run:  python3 tools/orb-manager/sbv2_mutants.py      (needs Go; prints `mutants caught N/N`)
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join("internal", "firmware")
FILE = os.path.join(PKG, "sbv2.go")
TESTS = ("TestTrustedKeysMatchCheckout|TestShippedBundleIsSignedWithTheReleaseKey"
         "|TestSignatureOf|TestSwappedSectorIsNotAResigning")

# name -> (file, the exact text, its replacement); the text must be in the file exactly once
MUTANTS = [
    ("no block CRC check", FILE,
     "if binary.LittleEndian.Uint32(blk[sigBlockCRC:]) != crc32.ChecksumIEEE(blk[:sigBlockCRC]) {",
     "if false && binary.LittleEndian.Uint32(blk[sigBlockCRC:]) != crc32.ChecksumIEEE(blk[:sigBlockCRC]) {"),
    ("the magic byte is not checked", FILE,
     "if blk[sigMagicOff] != sbMagic {",
     "if false {"),
    ("every key trusted", FILE,
     "if _, trusted := trustedKeyIDs[key]; !trusted {",
     "if false {"),
    ("the PSS signature not verified", FILE,
     "&rsa.PSSOptions{SaltLength: sha256.Size}); err != nil {",
     "&rsa.PSSOptions{SaltLength: sha256.Size}); err != nil && false {"),
    ("the sector's digest not checked against the image", FILE,
     "if imageDigest != nil && !bytes.Equal(blockDigest, imageDigest) {",
     "if false && imageDigest != nil && !bytes.Equal(blockDigest, imageDigest) {"),
    ("a lone sector may claim a release signature", FILE,
     "if imageDigest == nil {",
     "if false {"),
    ("an image plus no sector reads as something else", FILE,
     "\tcase len(app) == length:",
     "\tcase false:"),
    ("a non-RSA-3072/e=65537 block may be a firmware key", FILE,
     "if e != 65537 || n.BitLen() != 3072 {",
     "if false {"),
]


def run(pkg):
    env = dict(os.environ, GOFLAGS=os.environ.get("GOFLAGS", "-buildvcs=false"))
    r = subprocess.run(["go", "test", "-count=1", "-run", TESTS, "."], cwd=pkg, env=env,
                       capture_output=True, text=True, timeout=900)
    return r.returncode, r.stdout + r.stderr


def main():
    tmp = tempfile.mkdtemp(prefix="sbv2-mutants-")
    pkg = os.path.join(tmp, "orb-manager")
    try:
        shutil.copytree(HERE, pkg, ignore=shutil.ignore_patterns("bin", "node_modules", ".git"))
        # The suite reads the release keys and the fixture keys from the checkout, which
        # the package copy has no part of; bring both along so the mutants are measured
        # against the same ground truth.
        repo = os.path.dirname(os.path.dirname(HERE))
        for part in ("keys", os.path.join("tests", "fixtures")):
            dst = os.path.join(pkg, "tests", "fixtures") if part.startswith("tests") else os.path.join(pkg, "keys")
            shutil.copytree(os.path.join(repo, part), dst)
        code, out = run(os.path.join(pkg, PKG))
        if code != 0:
            print("the unmutated tests fail; nothing to measure:\n" + out[-2000:])
            return 1
        caught = 0
        for name, path, old, new in MUTANTS:
            full = os.path.join(pkg, path)
            with open(full, encoding="utf-8") as f:
                src = f.read()
            if src.count(old) != 1:
                print("STALE   %s (anchor found %d times)" % (name, src.count(old)))
                continue
            with open(full, "w", encoding="utf-8") as f:
                f.write(src.replace(old, new, 1))
            code, out = run(os.path.join(pkg, PKG))
            if code == 0:
                print("ESCAPED %s" % name)
            else:
                caught += 1
                first = next((ln for ln in out.splitlines() if "FAIL" in ln or "--- FAIL" in ln), "")
                print("CAUGHT  %s :: %s" % (name, first.strip()[:110]))
            with open(full, "w", encoding="utf-8") as f:
                f.write(src)
        print("mutants caught %d/%d" % (caught, len(MUTANTS)))
        return 0 if caught == len(MUTANTS) else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
