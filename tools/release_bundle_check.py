#!/usr/bin/env python3
"""release_bundle_check.py — the BF21 bundle gates (spec 21, one build per release).

Three modes:

  --digest-check --bundle <zip> --want <sha256>
      refuse unless the embedded bundle's digest (sha256 of the raw zip bytes,
      the number the Orb Manager hub reports as firmware.sha256 for this
      bundle) equals the release asset's digest. The build job of
      .github/workflows/release.yml runs this after overwriting
      internal/firmware/bundle/orb-firmware.zip with the artifact the release
      publishes: a hub built around a bundle that differs from the release
      firmware is a hub that misreports the device, so it does not ship.

  --stamp-check --bundle <zip> --ref <git-ref>
      refuse a release tag whose firmware sources changed after the commit the
      committed bundle was stamped with - the A21.2 gate. The bundle's stamp
      (vX.Y.Z+<7hex>, the commit of the sources inside the zip) lives in the
      esp_app_desc_t version field of images/gorb-os.bin. Until the
      one-build-per-release flow of spec 21 lands for good, this is what keeps
      "tagged and built from it" from meaning "ran a binary nobody built":
      `git diff --quiet <stamp>..<ref>` over the firmware source paths
      (main/ components/ sdkconfig.defaults partitions.csv CMakeLists.txt
      version.txt) must report no change.

  --self-test
      in-process fixtures: a throwaway git repo whose tag sits on the stamp
      commit passes, a firmware-source edit after the stamp commit refuses, a
      non-firmware edit passes, a mismatched digest refuses, a matching digest
      passes.

Stdlib only. Exit: 0 = gate passed, 1 = refused, 2 = usage.
"""
import argparse
import hashlib
import io
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

# the paths a firmware build runs from; anything else (docs, host tools,
# manager UI) cannot change what the device runs
FIRMWARE_PATHS = [
    "main",
    "components",
    "sdkconfig.defaults",
    "partitions.csv",
    "CMakeLists.txt",
    "version.txt",
]

GORB_OS_MEMBER = "images/gorb-os.bin"
# esp_app_desc_t as this image carries it: magic at image byte 32, version at
# descriptor +16 — byte 48 of the image (verified against the committed 1.9.0
# bundle: v1.9.0+49cd7b1 at 48, project gorb-os at 80, time at 112)
APP_DESC_OFF, APP_VER_OFF, VER_LEN = 32, 16, 32
# v1.9.0+49cd7b1 or v1.9.1+49cd7b1-N: the build stamp's commit is 7 hex after +
STAMP_RE = re.compile(r"\+([0-9a-f]{7})(?:-N)?(?![0-9a-f])")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def bundle_stamp(raw):
    """(full stamp, 7-hex commit) of the bundle's app image, or (None, None)."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            image = z.read(GORB_OS_MEMBER)
    except (zipfile.BadZipFile, KeyError):
        return None, None
    if len(image) < APP_DESC_OFF + APP_VER_OFF + VER_LEN:
        return None, None
    start = APP_DESC_OFF + APP_VER_OFF
    ver = image[start: start + VER_LEN].split(b"\x00", 1)[0].decode("latin-1")
    m = STAMP_RE.search(ver)
    if m is None:
        return None, None
    return ver, m.group(1)


def _git(args, cwd, capture=True):
    return subprocess.run(["git"] + args, cwd=str(cwd),
                          capture_output=capture, text=True)


def cmd_digest_check(args):
    digest = sha256_file(args.bundle)
    want = args.want.strip().lower()
    if digest == want:
        print(f"OK: embedded bundle {digest} is the release asset's build")
        return 0
    print("FAIL: embedded bundle does not match the release asset", file=sys.stderr)
    print(f"      embedded:      {digest}", file=sys.stderr)
    print(f"      release asset: {want}", file=sys.stderr)
    return 1


def cmd_stamp_check(args):
    root = _git(["rev-parse", "--show-toplevel"], args.repo).stdout.strip()
    if not root:
        print(f"REFUSED: {args.repo} is not a git repository", file=sys.stderr)
        return 1
    # every git call below runs at the top level: FIRMWARE_PATHS are root-relative,
    # and a subdirectory cwd would silently match no pathspec and pass anything.
    raw = Path(args.bundle).read_bytes()
    stamp, commit = bundle_stamp(raw)
    if stamp is None:
        print(f"REFUSED: {args.bundle} carries no build stamp "
              "(no images/gorb-os.bin version in the vX.Y.Z+<sha> form)",
              file=sys.stderr)
        return 1
    if not _git(["rev-parse", "--verify", "--quiet", commit + "^{commit}"],
                root).stdout.strip():
        print(f"REFUSED: bundle stamp commit {commit} is not in this repository "
              f"(refusing to let a stale binary ship as tag {args.ref})",
              file=sys.stderr)
        return 1
    diff = _git(["diff", "--quiet", f"{commit}..{args.ref}", "--"] + FIRMWARE_PATHS,
                root)
    if diff.returncode == 0:
        print(f"OK: bundle stamp {stamp} is current against {args.ref}")
        return 0
    print("REFUSED: firmware source changed after the committed bundle was stamped.",
          file=sys.stderr)
    print(f"      bundle stamp commit: {commit}", file=sys.stderr)
    print(f"      target ref:          {args.ref}", file=sys.stderr)
    print("      paths:                 " + ", ".join(FIRMWARE_PATHS), file=sys.stderr)
    print("      A release runs the one firmware it publishes; this tag would run a "
          "binary built elsewhere. Until the one-build-per-release flow lands, tag "
          "only from a commit whose bundle is current (RELEASING.md step 1).",
          file=sys.stderr)
    return 1


# ------------------------------------------------------------------ self-test

class _Args:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _zip_with_version(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def _fake_image(version):
    """Minimal blob a bundle_stamp() read succeeds on: version at the descriptor."""
    image = bytearray(80)
    v = version.encode("latin-1")[:VER_LEN - 1]
    image[APP_DESC_OFF + APP_VER_OFF: APP_DESC_OFF + APP_VER_OFF + len(v)] = v
    return bytes(image)


def cmd_self_test():
    fails = []

    def need(cond, label):
        print(("ok   " if cond else "FAIL ") + label)
        if not cond:
            fails.append(label)

    work = Path(tempfile.mkdtemp(prefix="rbc-self-"))
    repo = work / "repo"
    (repo / "main").mkdir(parents=True)
    (repo / "components" / "drv").mkdir(parents=True)
    (repo / "docs").mkdir()
    (repo / "version.txt").write_text("1.9.0\n")
    (repo / "main" / "main.c").write_text("void app_main(void) {}\n")
    (repo / "components" / "drv" / "drv.c").write_text("int drv = 1;\n")
    (repo / "CMakeLists.txt").write_text("project(gorb-os)\n")

    def run(*a):
        r = subprocess.run(list(a), cwd=str(repo), capture_output=True, text=True)
        assert r.returncode == 0, (a, r.stderr)

    run("git", "init", "-q")
    run("git", "config", "user.email", "self@test")
    run("git", "config", "user.name", "self")
    run("git", "add", "-A")
    run("git", "commit", "-qm", "stamp commit")
    stamp_sha = _git(["rev-parse", "--short=7", "HEAD"], repo).stdout.strip()

    bundle = repo / "bundle.zip"
    bundle.write_bytes(_zip_with_version(
        {GORB_OS_MEMBER: _fake_image("v1.9.0+" + stamp_sha)}))

    # 1. tag sitting on the stamp commit: current, passes
    run("git", "tag", "v1.9.0")
    need(cmd_stamp_check(_Args(bundle=bundle, ref="v1.9.0", repo=repo)) == 0,
         "a tag at the bundle's stamp commit passes")

    # 2. tag ahead of the stamp commit with only a docs change: passes
    (repo / "docs" / "a.md").write_text("prose\n")
    run("git", "add", "-A")
    run("git", "commit", "-qm", "docs")
    run("git", "tag", "v191-docs")
    need(cmd_stamp_check(_Args(bundle=bundle, ref="v191-docs", repo=repo)) == 0,
         "a tag ahead of the stamp with no firmware-source change passes")

    # 3. A21.2: every firmware source path, edited after the stamp, refuses
    for rel in FIRMWARE_PATHS:
        tag = "v192-" + re.sub(r"\W+", "", rel)
        if rel == "main":
            (repo / "main" / "main.c").write_text("void app_main(void) { boot(); }\n")
        elif rel == "components":
            (repo / "components" / "drv" / "drv.c").write_text("int drv = 2;\n")
        else:
            (repo / rel).write_text("changed\n")
        run("git", "add", "-A")
        run("git", "commit", "-qm", "firmware edit: " + rel)
        run("git", "tag", tag)
        need(cmd_stamp_check(_Args(bundle=bundle, ref=tag, repo=repo)) == 1,
             "edit to " + rel + " after the stamp commit refuses the tag")

    # 4. untraceable stamp: the 7 hex are not in the repo
    orphan = work / "orphan.zip"
    orphan.write_bytes(_zip_with_version({GORB_OS_MEMBER: _fake_image("v1.9.0+deadbee")}))
    need(cmd_stamp_check(_Args(bundle=orphan, ref="v1.9.0", repo=repo)) == 1,
         "a bundle whose stamp commit is not in the repo is refused")

    # 4b. called from a subdirectory (--repo points at docs/), the refusal must
    # still see the root-relative firmware paths, not match nothing and pass
    need(cmd_stamp_check(_Args(bundle=bundle, ref="v192-main", repo=repo / "docs")) == 1,
         "the gate refuses from a subdirectory cwd, not a silent pass")

    # 5. digest check: exact bytes match, any edit refuses
    other = work / "other.zip"
    other.write_bytes(b"PK\x03\x04different bytes")
    want = sha256_file(bundle)
    need(cmd_digest_check(_Args(bundle=bundle, want=want)) == 0,
         "digest-check passes when the bundle hashes to the release asset")
    need(cmd_digest_check(_Args(bundle=other, want=want)) == 1,
         "digest-check refuses when the bundle differs from the release asset")

    # 6. stamp parsing: a -N build stamp still yields its commit, junk does not
    nbuild = _zip_with_version({GORB_OS_MEMBER: _fake_image("v1.9.1+" + stamp_sha + "-N")})
    need(bundle_stamp(nbuild) == ("v1.9.1+" + stamp_sha + "-N", stamp_sha),
         "a -N build stamp parses to its commit")
    need(bundle_stamp(b"not a zip") == (None, None),
         "a bundle with no readable image yields no stamp")

    # 7. layout pin (not derived from the constants above): the real
    # esp_app_desc_t carries the version at byte 32+12 of the image; if a
    # refactor moves the constants, this fixture refuses to follow.
    real = bytearray(160)
    real[32:36] = b"\x32\x54\xcd\xab"           # esp_app_desc magic, LE
    real[48:62] = b"v9.9.9+abcdef0"             # version at image byte 48
    need(bundle_stamp(_zip_with_version({GORB_OS_MEMBER: bytes(real)}))
         == ("v9.9.9+abcdef0", "abcdef0"),
         "the version field is read at byte 48 of the image")

    if fails:
        print("\nSELF-TEST FAILED (%d cases)" % len(fails))
        return 1
    print("\nSELF-TEST PASSED")
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="release_bundle_check.py")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--digest-check", action="store_true")
    mode.add_argument("--stamp-check", action="store_true")
    mode.add_argument("--self-test", action="store_true")
    ap.add_argument("--bundle", default="internal/firmware/bundle/orb-firmware.zip")
    ap.add_argument("--want", default="")
    ap.add_argument("--ref", default="HEAD")
    ap.add_argument("--repo", default=".")
    args = ap.parse_args(argv)
    if args.self_test:
        return cmd_self_test()
    if args.digest_check:
        if not args.want:
            print("need --want <sha256>", file=sys.stderr)
            return 2
        return cmd_digest_check(args)
    return cmd_stamp_check(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
