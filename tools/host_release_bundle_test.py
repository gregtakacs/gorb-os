#!/usr/bin/env python3
"""host_release_bundle_test.py — spec 21's one-build wiring, file by file.

The behavior lives in tools/release_bundle_check.py (its --self-test carries the rule:
a tag at its bundle's stamp commit passes, an edit to any firmware source path after
the stamp refuses it - A21.2; a hub whose embedded bundle hashes differently from the
release asset refuses to compile - A21.1). What this file guards is the wiring around
it, which no in-process test can reach:

  1 release.yml runs one firmware build: the firmware job needs only preflight and makes
    its checkout a safe directory first, sign-embeds needs the firmware job and is the one
    place the bundle is signed, the build job needs both, draft needs sign-embeds, and
    idf.py is invoked exactly once in the workflow (docs/specs/release-flow-design.md §2).
  2 the build job overwrites the embed paths with the signed-embeds artifact, downloads
    dist-firmware into embed-staging and refuses the pair unless the digests match
    (--digest-check, --want computed from the artifact).
  3 release-check.yml verifies the published firmware and reads its stamp, with a full
    fetch (the committed bundle and its stamp gate went with the committed binaries).
  4 the Makefile's firmware comment calls the bundle target a dev convenience, and the
    firmware-check target is gone (release-flow-design §4.2: no bundle is committed, so no
    committed bundle can be stale).
  5 RELEASING.md says the repository commits no built binary and lists the firmware
    job first.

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
    sg = job_body(yml, "sign-embeds") or ""
    dr = job_body(yml, "draft") or ""

    # 1 one build, and it is the first (release flow §2.3-2.6)
    need(fw and re.search(r"needs: \[preflight\]", fw) and not re.search(r"needs:.*\bbuild\b", fw),
         "the firmware job needs only preflight (it is the release's first build)")
    need(bd and re.search(r"needs: \[[^\]]*\bfirmware\b[^\]]*\]", bd),
         "the build job needs the firmware job")
    need(sg and re.search(r"needs: \[[^\]]*\bfirmware\b[^\]]*\]", sg) and not re.search(r"needs:.*\bbuild\b", sg),
         "sign-embeds follows the firmware job, not the build")
    need(bd and re.search(r"needs: \[[^\]]*\bsign-embeds\b[^\]]*\]", bd),
         "the build job waits for sign-embeds (it embeds the signed bundle and shelf)")
    need(sg and "sign-bundle" in sg and re.search(r"release_bundle_check\.py --digest-check(?!-)", sg)
         and "out/internal/firmware/bundle/orb-firmware.zip" in sg,
         "sign-embeds signs the firmware job's file and embeds exactly those bytes, digest-held")
    need(yml.count("sign-bundle") == sg.count("sign-bundle"),
         "the bundle is signed in sign-embeds and nowhere else")
    need(dr and re.search(r"needs: \[[^\]]*\bsign-embeds\b[^\]]*\]", dr),
         "draft waits for sign-embeds, so unsigned embeds never draft")
    need(len(re.findall(r"^\s+idf\.py build\s*$", yml, re.M)) == 1,
         "idf.py build runs exactly once in the workflow (a real step line)")
    need(re.search(r"steps:\n(?:\s+#[^\n]*\n)*\s+- name: The checkout is a safe directory\n"
                   r"\s+run: git config --global --add safe\.directory", fw),
         "the firmware job's first step makes the checkout a safe directory (v1.9.13)")

    # 2 the embed: download, digest-gate (A21.1)
    need(re.search(r"name: dist-firmware\n\s+path: tools/orb-manager/embed-staging\n", bd),
         "the build job downloads the release's firmware artifact to embed-staging")
    need("name: signed-embeds" in bd and re.search(r"name: signed-embeds\n\s+path: tools/orb-manager\n", bd),
         "the signed embeds overwrite the embed paths before the hub compiles")
    need("--digest-check" in bd and "--bundle internal/firmware/bundle" in bd,
         "the embed step runs the digest gate on the embedded bundle")
    need('want=$(sha256sum "${zips[0]}"' in bd,
         "the expected digest comes from the artifact, not from the embed copy")
    need(bd.find("download-artifact") < bd.find('make release VERSION'),
         "the embed lands before make release compiles the hub")

    # 3 the published firmware, held to its tag (release-check.yml; the committed bundle and
    #   its stamp gate are gone with the committed binaries)
    rc = job_body(chk, "firmware") or ""
    need("verify-bundle" in rc and re.search(r"tools/orbsign\.py image-version \"", rc),
         "release-check.yml verifies the published firmware and reads its stamp")
    need("fetch-depth: 0" in rc,
         "the release-check firmware job fetches the tags the stamp is held to")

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
        real = bz   # no bundle is committed any more (release-flow-design §4.1): a built one
        digest = __import__("hashlib").sha256(open(real, "rb").read()).hexdigest()
        r = checker_run(tool, "--digest-check", "--bundle", real, "--want", digest,
                        cwd=ROOT)
        need(r.returncode == 0, "digest-check passes a bundle against its own digest")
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
        need(flow_built("v1.9.14") and flow_built("v1.9.14-2") and flow_built("v1.10.0")
             and not flow_built("v1.9.13") and not flow_built("v1.9.13-2") and not flow_built("test-v1.9.14-1"),
             "tags from v%s on are release-flow tags; v1.9.13-2 and older committed their bundle"
             % ".".join(map(str, FLOW_FROM)))
        for tag in git("tag", "-l", "v*").split():
            if not judged(tag):
                continue
            own = subprocess.run(["git", "show", "%s:tools/orb-manager/internal/firmware/bundle/orb-firmware.zip" % tag],
                                 cwd=ROOT, capture_output=True)
            if flow_built(tag):
                # cut by the release flow (release-flow-design §4.1): CI builds the bundle and the
                # release job's BuiltInBundleIsReleasable holds its stamp, so the tag commits none
                need(own.returncode != 0, "the release-flow tag %s commits no bundle (CI builds it)" % tag)
                continue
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
    need("commits no built binary" in rel.replace("\n", " "),
         "RELEASING.md says the repository commits no built binary")
    need("`firmware` job runs first" in rel.replace("\n", " "),
         "RELEASING.md's job list puts firmware first")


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


# The first release cut by the release flow (CI builds and signs every embed; nothing built is
# committed). From here on a tag must commit NO bundle, the opposite of the committed-file era.
FLOW_FROM = (1, 9, 14)


def flow_built(tag):
    """True for a release tag vX.Y.Z[-...] at or after FLOW_FROM."""
    m = re.match(r"^v(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$", tag)
    return bool(m) and tuple(int(x) for x in m.groups()) >= FLOW_FROM


YML = ".github/workflows/release.yml"
CHK = ".github/workflows/release-check.yml"
TOOL = "tools/release_bundle_check.py"

MUTANTS = {
    "firmware_back_on_build": (YML, "  firmware:\n    needs: [preflight]",
                               "  firmware:\n    needs: [preflight, build]"),
    "build_skips_sign": (YML, "needs: [preflight, firmware, shelf, sign-embeds]",
                         "needs: [preflight, firmware, shelf]"),
    "build_skips_firmware": (YML, "needs: [preflight, firmware, shelf, sign-embeds]",
                             "needs: [preflight, shelf, sign-embeds]"),
    "embed_overwrite_gone": (YML, "name: signed-embeds\n          path: tools/orb-manager\n",
                             "name: signed-embeds\n          path: tools/orb-manager/unused\n"),
    "embed_downloaded_elsewhere": (YML, "name: dist-firmware\n          path: tools/orb-manager/embed-staging",
                                   "name: dist-firmware\n          path: tools/orb-manager/bin/dist"),
    "digest_gate_gone": (YML, "python3 ../../tools/release_bundle_check.py --digest-check",
                         "python3 ../../tools/release_bundle_check.py --no-digest-check"),
    "sign_digest_gate_gone": (YML, '"$IDF_PYTHON_ENV_PATH/bin/python" tools/release_bundle_check.py --digest-check',
                              '"$IDF_PYTHON_ENV_PATH/bin/python" tools/release_bundle_check.py --no-digest-check'),
    "sign_after_build_relapse": (YML, "  sign-embeds:\n    needs: [preflight, firmware, shelf]\n",
                                 "  sign-embeds:\n    needs: [preflight, build]\n"),
    "bundle_signed_twice": (YML, "      - name: Firmware stamp\n",
                            "      - name: Sign again\n        run: python3 ../../tools/orbsign.py sign-bundle --key k a b\n      - name: Firmware stamp\n"),
    "draft_ignores_sign": (YML, "needs: [preflight, build, sign-embeds, windows, macos]",
                           "needs: [preflight, build, windows, macos]"),
    "safe_directory_late": (YML, "      - name: The checkout is a safe directory\n        run: git config --global --add safe.directory \"$GITHUB_WORKSPACE\"\n",
                            ""),
    "release_check_job_gone": (CHK, "  firmware:\n", "  firmware-x:\n"),
    "release_check_reads_no_stamp": (CHK, "tools/orbsign.py image-version", "tools/orbsign.py image-versionx"),
    "stamp_gate_always_refuses": (TOOL, "if diff.returncode == 0:", "if True:"),
    "stamp_gate_inverted": (TOOL, "if diff.returncode == 0:",
                            "if diff.returncode != 0:"),
    "version_field_moved": (TOOL, "APP_DESC_OFF, APP_VER_OFF, VER_LEN = 32, 16, 32",
                            "APP_DESC_OFF, APP_VER_OFF, VER_LEN = 32, 48, 32"),
    "path_list_narrowed": (TOOL, '    "sdkconfig.defaults",\n', ""),
    "digest_trusts_the_embed_copy": (TOOL, "    want = args.want.strip().lower()",
                                     "    want = digest"),
    "make_gate_back": ("tools/orb-manager/Makefile",
                       "## library: mirror the two shelf kinds",
                       "firmware-check:\n\t@python3 $(REPO)/tools/release_bundle_check.py --stamp-check\n\n"
                       "## library: mirror the two shelf kinds"),
    "makefile_doc_relapse": ("tools/orb-manager/Makefile",
                             "Dev convenience (docs/specs",
                             "Release prerequisite (docs/specs"),
    "doc_relapse": ("RELEASING.md", "commits no built binary", "commits a built binary"),
    "doc_order_relapse": ("RELEASING.md", "The `firmware` job runs first",
                          "The `firmware` job runs last"),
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
