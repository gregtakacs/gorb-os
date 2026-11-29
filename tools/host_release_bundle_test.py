#!/usr/bin/env python3
"""host_release_bundle_test.py — spec 21's one-build wiring, file by file.

The behavior lives in tools/release_bundle_check.py (its --self-test carries the rule:
a tag at its bundle's stamp commit passes, an edit to any firmware source path after
the stamp refuses it - A21.2; a hub whose embedded bundle hashes differently from the
release asset refuses to compile - A21.1). What this file guards is the wiring around
it, which no in-process test can reach:

  1 release.yml runs one firmware build: the firmware job carries no need on build,
    the sign job needs the firmware job (it takes that job's signed file as the built-in
    bundle and never re-signs it), the build job needs both, and idf.py is invoked exactly
    once in the workflow.
  2 the build job overwrites the embedded bundle with the dist-firmware artifact
    (download into embed-staging, cp over internal/firmware/bundle/) and refuses the
    pair unless the digests match (--digest-check, --want computed from the artifact).
  3 the tag path runs --stamp-check before the IDF build, and release-check.yml
    re-runs it on the tag with a full fetch.
  4 the Makefile's firmware comment calls the bundle target a dev convenience, and the
    firmware-check target is gone (release-flow-design §4.2: no bundle is committed, so no
    committed bundle can be stale).
  5 RELEASING.md tells the tagger both halves: the workflow embeds the run's own
    build, and a stale bundle still refuses the tag.

--mutations plants the relapse each line rules out - the old job order, the missing
overwrite, a digested check wired to nothing, a stamp gate deleted, a checker that
always passes or never passes, a version field moved off byte 48, a firmware path
dropped from the gate, a narrow path list - and every one must be caught.

Run:  python3 tools/host_release_bundle_test.py [--mutations]
"""
import os
import re
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))

FILES = [
    "tools/release_bundle_check.py",
    ".github/workflows/release.yml",
    ".github/workflows/release-check.yml",
    "RELEASING.md",
    "tools/orb-manager/Makefile",
]

RESULTS = []


def load_files():
    out = {}
    for rel in FILES:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            out[rel] = f.read()
    return out


def job_body(text, job):
    """the slice of a workflows jobs: block for one job, up to the next job key."""
    m = re.search(r"^  %s:\n" % re.escape(job), text, re.M)
    if not m:
        return None
    rest = text[m.end():]
    nxt = re.search(r"^  [a-z][a-z0-9_-]*:\n", rest, re.M)
    return rest[: nxt.start()] if nxt else rest


def checker_run(text, *argv, cwd=None):
    """run the checker source-as-given (a mutant is text first, a file second)."""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(text)
        path = f.name
    try:
        return subprocess.run([sys.executable, path] + list(argv), cwd=cwd,
                              capture_output=True, text=True)
    finally:
        os.unlink(path)


def fake_image(version):
    image = bytearray(160)
    image[32:36] = b"\x32\x54\xcd\xab"
    v = version.encode("latin-1")[:31]
    image[48:48 + len(v)] = v
    return bytes(image)


def fake_bundle(version):
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("images/gorb-os.bin", fake_image(version))
    return buf.getvalue()


def check(files):
    def need(ok, what):
        RESULTS.append((bool(ok), what))

    yml = files[".github/workflows/release.yml"]
    chk = files[".github/workflows/release-check.yml"]
    tool = files["tools/release_bundle_check.py"]
    rel = files["RELEASING.md"]
    mk = files["tools/orb-manager/Makefile"]

    fw = job_body(yml, "firmware") or ""
    bd = job_body(yml, "build") or ""
    sg = job_body(yml, "sign") or ""
    pb = job_body(yml, "publish") or ""

    # 1 one build, and it is the first
    need(fw and not re.search(r"needs:.*\bbuild\b", fw),
         "the firmware job needs no build (it is the release's first build)")
    need(bd and re.search(r"needs: \[[^\]]*firmware[^\]]*\]", bd),
         "the build job needs the firmware job")
    need(sg and re.search(r"needs: \[[^\]]*firmware[^\]]*\]", sg) and not re.search(r"needs:.*\bbuild\b", sg),
         "the sign job follows the firmware job, not the build")
    need(bd and re.search(r"needs: \[[^\]]*\bsign\b[^\]]*\]", bd),
         "the build job waits for sign (it embeds the signed shelf apps)")
    need(sg and "sign-bundle" not in sg and "name: dist-firmware" in sg
         and 'cp "${zips[0]}" tools/orb-manager/internal/firmware/bundle/orb-firmware.zip' in sg
         and re.search(r"release_bundle_check\.py --digest-check(?!-)", sg),
         "the sign job embeds the firmware job's signed file and never re-signs the bundle")
    need(pb and re.search(r"needs: \[[^\]]*sign[^\]]*\]", pb),
         "publish waits for sign, so unsigned embeds never draft")
    need(len(re.findall(r"^\s+idf\.py build\s*$", yml, re.M)) == 1,
         "idf.py build runs exactly once in the workflow (a real step line)")

    # 2 the embed: download, overwrite, digest-gate (A21.1)
    need("name: dist-firmware" in bd
         and "path: tools/orb-manager/embed-staging" in bd,
         "the build job downloads the release's firmware artifact to embed-staging")
    need('cp "${zips[0]}" internal/firmware/bundle/orb-firmware.zip' in bd,
         "the artifact overwrites the embedded bundle before the hub compiles")
    need("--digest-check" in bd and "--bundle internal/firmware/bundle" in bd,
         "the embed step runs the digest gate on the embedded bundle")
    need('want=$(sha256sum "${zips[0]}"' in bd,
         "the expected digest comes from the artifact, not from the embed copy")
    need(bd.find("download-artifact") < bd.find("make release VERSION"),
         "the embed lands before make release compiles the hub")

    # 3 the stamp gate (A21.2) on the tag paths
    need(re.search(r"--stamp-check(?!-)", fw) and "release_bundle_check.py" in fw,
         "the firmware job runs the stamp gate")
    need(re.search(r"working-directory: .[^\n]*\n\s+run: \|\n"
                   r"\s+python3 tools/release_bundle_check\.py --stamp-check", fw),
         "the stamp step overrides the manager-dir default cwd to run at the root")
    need("github.ref_type == 'tag'" in fw,
         "the stamp gate runs on the tag path")
    need("--stamp-check" in (job_body(chk, "bundle-stamp") or ""),
         "release-check.yml re-runs the stamp gate on the tag")
    need("fetch-depth: 0" in (job_body(chk, "bundle-stamp") or ""),
         "the release-check stamp job fetches the history the diff needs")

    # 4 the checker's own rules, executed
    r = checker_run(tool, "--self-test")
    need(r.returncode == 0 and "SELF-TEST PASSED" in r.stdout,
         "release_bundle_check.py --self-test passes")
    for path in ("main", "components", "sdkconfig.defaults", "partitions.csv",
                 "CMakeLists.txt", "version.txt"):
        need('"%s",' % path in tool or '"%s"' % path in tool,
             "the gate's path list carries %s" % path)

    # 5 hostile and honest runs against the real repository, deterministic:
    #    A21.2, live: the second-newest commit touching main/ is, by the newer
    #    one's existence, a ref whose tree differs from HEAD on a firmware path -
    #    the acceptance row is "firmware source edited after the bundle commit
    #    refuses the tag", run here against the real git history.
    def git(*a):
        r = subprocess.run(["git"] + list(a), cwd=ROOT, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ""

    main_commits = git("log", "--format=%H", "--", "main").split()
    hostile = main_commits[1][:7] if len(main_commits) > 1 else "0123456"
    with tempfile.TemporaryDirectory() as td:
        bz = os.path.join(td, "b.zip")
        with open(bz, "wb") as f:
            f.write(fake_bundle("v9.9.9+" + hostile))
        r = checker_run(tool, "--stamp-check", "--bundle", bz, "--ref", "HEAD",
                        cwd=ROOT)
        need(r.returncode == 1 and "REFUSED" in r.stderr,
             "a bundle stamped at HEAD~1 refuses HEAD (A21.2, live history)")
        real = os.path.join(ROOT, "tools/orb-manager/internal/firmware/bundle/"
                            "orb-firmware.zip")
        digest = __import__("hashlib").sha256(open(real, "rb").read()).hexdigest()
        r = checker_run(tool, "--digest-check", "--bundle", real, "--want", digest,
                        cwd=ROOT)
        need(r.returncode == 0, "digest-check passes the committed bundle against itself")
        r = checker_run(tool, "--digest-check", "--bundle", real,
                        "--want", ("f" if digest[0] != "f" else "0") * 1 + digest[1:],
                        cwd=ROOT)
        need(r.returncode == 1 and "does not match" in r.stderr,
             "digest-check refuses one flipped hex digit")
        # Every release tag from JUDGED_FROM on passes the stamp gate with the bundle committed
        # at that tag. v1.9.0 and older were two-stamp releases cut before spec 21 (BF21)
        # existed, so they are not judged; the gate itself is unchanged.
        need(judged("v1.9.1") and judged("v1.9.1-rc2") and judged("v2.0.0") and judged("v1.10.0")
             and not judged("v1.9.0") and not judged("v1.8.3-2") and not judged("release-x"),
             "release tags from %s on are judged; the pre-BF21 ones are not" % ".".join(map(str, JUDGED_FROM)))
        for tag in git("tag", "-l", "v*").split():
            if not judged(tag):
                continue
            own = subprocess.run(["git", "show", "%s:tools/orb-manager/internal/firmware/bundle/orb-firmware.zip" % tag],
                                 cwd=ROOT, capture_output=True)
            if own.returncode != 0:
                need(False, "release tag %s carries a committed bundle" % tag)
                continue
            tb = os.path.join(td, "tag.zip")
            with open(tb, "wb") as f:
                f.write(own.stdout)
            r = checker_run(tool, "--stamp-check", "--bundle", tb, "--ref", tag, cwd=ROOT)
            if tag in KNOWN_BAD_TAGS:
                # Known bad (KNOWN_BAD_TAGS says why): it must still FAIL the stamp gate, so this
                # list can never hide a tag that is fine or a new bad one.
                need(r.returncode != 0,
                     "the known-bad %s tag still fails the stamp gate (else drop it from KNOWN_BAD_TAGS)" % tag)
                continue
            need(r.returncode == 0, "the released %s tag passes the stamp gate its own bundle carries" % tag)

    # 6 docs and laptop gates
    need("dev convenience" in mk or "Dev convenience" in mk,
         "the Makefile calls the committed bundle a dev convenience")
    # retired with the committed bundle (release-flow-design §4.2): no make target holds a
    # committed bundle's stamp to HEAD any more, because no bundle is committed
    need("firmware-check:" not in mk and "--stamp-check" not in mk,
         "make firmware-check (the committed-bundle stamp gate) is retired")
    need("dev convenience" in rel and "firmware-check" in rel,
         "RELEASING.md tells step 1 both halves of spec 21")
    need("`firmware` job runs first" in rel.replace("\n", " "),
         "RELEASING.md's now-runs paragraph puts firmware first")


# The first release tag the stamp gate is held to over the real history (owner, 2026-11-24): the
# releases before it carried two stamps, made before spec 21's one-build rule existed.
JUDGED_FROM = (1, 9, 1)
# Release tags that shipped a bundle the stamp gate refuses, each with its reason. A tag here must
# keep failing the gate (the loop asserts it), so the list only ever names a known, explained fault.
KNOWN_BAD_TAGS = {
    # The v1.9.9 build reused a stale IDF build folder from an aborted first build, so Orb
    # Manager's built-in bundle is stamped v1.9.9+58a728e, a commit before the Studio-update
    # fixes. The release's own firmware zip was built clean (v1.9.9+885994a). Superseded by
    # v1.9.11; the release script builds the bundle from an empty build folder since.
    "v1.9.9": "built-in bundle packed from a stale incremental build (stamp 58a728e)",
}


def judged(tag):
    """True for a release tag vX.Y.Z[-...] at or after JUDGED_FROM."""
    m = re.match(r"^v(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$", tag)
    return bool(m) and tuple(int(x) for x in m.groups()) >= JUDGED_FROM


YML = ".github/workflows/release.yml"
CHK = ".github/workflows/release-check.yml"
TOOL = "tools/release_bundle_check.py"

MUTANTS = {
    "firmware_back_on_build": (YML, "  firmware:\n    needs: []",
                               "  firmware:\n    needs: build"),
    "build_skips_sign": (YML, "needs: [firmware, sign]", "needs: [firmware]"),
    "build_skips_firmware": (YML, "needs: [firmware, sign]", "needs: [sign]"),
    "embed_overwrite_gone": (YML,
                             'cp "${zips[0]}" internal/firmware/bundle/orb-firmware.zip',
                             'cp "${zips[0]}" bin/dist/orb-firmware-unused.zip'),
    "embed_downloaded_elsewhere": (YML, "path: tools/orb-manager/embed-staging",
                                   "path: tools/orb-manager/bin/dist"),
    "digest_gate_gone": (YML, "python3 ../../tools/release_bundle_check.py --digest-check",
                         "python3 ../../tools/release_bundle_check.py --no-digest-check"),
    "sign_digest_gate_gone": (YML, "python3 tools/release_bundle_check.py --digest-check",
                              "python3 tools/release_bundle_check.py --no-digest-check"),
    "stamp_gate_gone": (YML, "--stamp-check", "--stamp-check-disabled"),
    "sign_first_relapse": (YML, "  sign:\n    needs: [firmware]\n", "  sign:\n"),
    "sign_after_build_relapse": (YML, "  sign:\n    needs: [firmware]\n", "  sign:\n    needs: [build]\n"),
    "sign_resigns_the_bundle": (YML, "          for app in tools/orb-manager/apps/*.orbapp; do\n            python3 tools/orbsign.py sign-app",
                                "          python3 tools/orbsign.py sign-bundle --key \"$key\" b b.new\n          for app in tools/orb-manager/apps/*.orbapp; do\n            python3 tools/orbsign.py sign-app"),
    "publish_ignores_sign": (YML, "needs: [build, sign, windows, macos]",
                             "needs: [build, windows, macos]"),
    "stamp_gate_always_refuses": (TOOL, "if diff.returncode == 0:", "if True:"),
    "stamp_gate_inverted": (TOOL, "if diff.returncode == 0:",
                            "if diff.returncode != 0:"),
    "version_field_moved": (TOOL, "APP_DESC_OFF, APP_VER_OFF, VER_LEN = 32, 16, 32",
                            "APP_DESC_OFF, APP_VER_OFF, VER_LEN = 32, 48, 32"),
    "path_list_narrowed": (TOOL, '    "sdkconfig.defaults",\n', ""),
    "digest_trusts_the_embed_copy": (TOOL, "    want = args.want.strip().lower()",
                                     "    want = digest"),
    "release_check_job_gone": (CHK, "  bundle-stamp:\n", "  bundle-stamp-x:\n"),
    "make_gate_back": ("tools/orb-manager/Makefile",
                       "## library: mirror the two shelf kinds",
                       "firmware-check:\n\t@python3 $(REPO)/tools/release_bundle_check.py --stamp-check\n\n"
                       "## library: mirror the two shelf kinds"),
    "makefile_doc_relapse": ("tools/orb-manager/Makefile",
                             "Dev convenience (docs/specs",
                             "Release prerequisite (docs/specs"),
    "doc_relapse": ("RELEASING.md", "dev convenience now", "frozen contract now"),
    "doc_order_relapse": ("RELEASING.md", "`firmware` job runs first",
                          "`firmware` job runs last"),
}


def main():
    files = load_files()
    del RESULTS[:]
    check(files)
    fails = [(ok, what) for ok, what in RESULTS if not ok]
    for ok, what in RESULTS:
        if not ok:
            print("FAIL: %s" % what)
    print("%d checks, %d failures" % (len(RESULTS), len(fails)))
    if "--mutations" not in sys.argv:
        return 1 if fails else 0
    if fails:
        sys.exit("the unmutated tree is red")
    rc = 0
    for name, (which, old, new) in MUTANTS.items():
        f2 = dict(files)
        if f2[which].count(old) < 1:
            print("MUT-FAIL stale anchor: %s" % name)
            rc = 1
            continue
        f2[which] = f2[which].replace(old, new, 1)
        del RESULTS[:]
        check(f2)
        mred = [what for ok, what in RESULTS if not ok]
        print("%s %s :: %s" % ("MUT-ESCAPED" if not mred else "MUT-CAUGHT", name,
                               "; ".join(mred)[:160]))
        rc |= 1 if not mred else 0
    return rc


if __name__ == "__main__":
    sys.exit(main())
