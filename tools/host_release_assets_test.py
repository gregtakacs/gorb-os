#!/usr/bin/env python3
"""host_release_assets_test.py — a release's files and its sha256sums.txt, held to each other (SH1 step 2).

Run:  python3 tools/host_release_assets_test.py
Exit 0 = every case ok. Stdlib only, no network, no gh.

`tools/release_assets_check.py` is the gate the release workflows run: the merged `dist/` before
anything is drafted, the draft after `gh release create`, and a published release on the other
side of `release-check.yml` and `notarize.yml`. It mirrors what the Orb Studio site's release pull
does with the same two files (src/lib/release-pull.ts), where one disagreement refuses the whole
release — which is exactly what happened to v1.7.0 through v1.8.3, published without the
`orb-web-<tag>.tar.gz` their own checksums list. So the sentences are part of the contract: a
failure that does not name the file leaves whoever reads the run guessing.

This suite drives the program in a subprocess, over a temp `dist/` it writes (the checksums come
from the real `sha256sum -- *` when the image has one, so the format under test is the one the
publish job writes) and over `gh release view --json assets` documents it builds by hand. Every
case asserts the exit code and the phrase; the two-problems case asserts that both lines print,
because a check that stops at the first finding makes a person fix and re-run to learn about the
second. The closed-name cases use this checkout's own manifests, read here rather than copied: a
closed app's container and its default theme's file are refused in both modes, listed or served,
and `--root` says which tree's manifests decide that.
"""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECK = os.path.join(ROOT, "tools", "release_assets_check.py")
SUMS = "sha256sums.txt"

OK = "release assets: "


class Suite:
    def __init__(self):
        self.fails = 0
        self.root = tempfile.mkdtemp(prefix="sh1-2-host-")

    def folder(self, name):
        path = os.path.join(self.root, name)
        os.makedirs(path, exist_ok=True)
        return path

    def ok(self, case):
        print("ok   %s" % case)

    def fail(self, case, why):
        self.fails += 1
        print("FAIL %s: %s" % (case, why))

    def run(self, case, fn):
        try:
            fn(self)
        except AssertionError as exc:
            self.fail(case, exc)
        except Exception as exc:  # noqa: BLE001 - a crash fails the case, not the suite
            self.fail(case, "%s: %s" % (type(exc).__name__, exc))
        else:
            self.ok(case)

    def exits(self, case, rc, want):
        assert rc == want, "%s: exit %d, not %d" % (case, rc, want)

    def line(self, case, out, phrase):
        assert phrase in out, "%s: %r not printed\n%s" % (case, phrase, out)

    def error(self, case, out, phrase):
        """One annotation line, naming the file: what the workflow shows a person."""
        hits = [ln for ln in out.splitlines()
                if ln.startswith("::error::") and phrase in ln]
        assert len(hits) == 1, "%s: no single ::error:: line naming %r\n%s" % (case, phrase, out)

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)
        return 1 if self.fails else 0


def call(args):
    return subprocess.run([sys.executable, CHECK] + args, capture_output=True, text=True)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def run_sums(files):
    """The lines for `sha256sum -- *`, by the real tool when this image has one."""
    names = sorted(files)
    exe = shutil.which("sha256sum")
    if exe:
        d = tempfile.mkdtemp(prefix="sh1-2-sums-")
        try:
            for name in names:
                with open(os.path.join(d, name), "w") as handle:
                    handle.write(files[name])
            done = subprocess.run([exe] + names, cwd=d, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr
            return done.stdout
        finally:
            shutil.rmtree(d, ignore_errors=True)
    return "".join("%s  %s\n" % (digest(files[n]), n) for n in names)


def make_dist(suite, name, files, sums=None, extra=()):
    """A dist/ holding `files`, whose checksums file is `sums` (default: exactly them)."""
    d = suite.folder(name)
    for f, blob in files.items():
        with open(os.path.join(d, f), "w") as handle:
            handle.write(blob)
    with open(os.path.join(d, SUMS), "w") as handle:
        handle.write(sums if sums is not None else run_sums(files))
    for rel in extra:
        path = os.path.join(d, rel)
        if rel.endswith("/"):
            os.makedirs(path, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as handle:
                handle.write("not written by the run\n")
    return d


def assets_json(entries):
    """The document `gh release view --json assets` writes."""
    return json.dumps({"assets": list(entries)}, indent=1)


def asset(name, blob, state="uploaded", digest_value=True):
    """One release asset, as GitHub reports it, with the digest it would have computed."""
    out = {"name": name, "size": len(blob), "state": state}
    if digest_value is None:
        out["digest"] = None
    elif digest_value is True:
        out["digest"] = "sha256:" + digest(blob)
    else:
        out["digest"] = digest_value
    return out


def write_assets(suite, name, doc):
    path = os.path.join(suite.folder(name + "-assets"), name + ".json")
    with open(path, "w") as handle:
        handle.write(doc)
    return path


THREE = {"orb-manager-v9.9.9-linux-amd64.tar.gz": "linux\n",
         "orb-firmware-v9.9.9.zip": "firmware\n",
         "orb-runtimes-v9.9.9.zip": "runtimes\n"}


def suite_error(out, phrase):
    """The one ::error:: line naming `phrase`; a case that gets none or two has failed."""
    hits = [ln[len("::error::"):] for ln in out.splitlines()
            if ln.startswith("::error::") and phrase in ln]
    assert len(hits) == 1, "no single ::error:: line naming %r\n%s" % (phrase, out)
    return hits[0]


# ---- the cases -------------------------------------------------------------------------------

def case_dist_green(suite):
    d = make_dist(suite, "green", THREE)
    done = call(["--dist", d])
    suite.exits("a good dist", done.returncode, 0)
    suite.line("a good dist", done.stdout, OK + "3 files")
    suite.line("a good dist", done.stdout, "each listed in sha256sums.txt with its digest")
    assert "::error::" not in done.stdout, done.stdout
    assert done.stderr == "", repr(done.stderr)


def case_dist_extra_file(suite):
    """A file in dist/ that no line names: the release would attach what nobody checksums."""
    d = make_dist(suite, "extra", THREE, extra=("orb-stray.tar.gz",))
    done = call(["--dist", d])
    suite.exits("a file in dist that is not listed", done.returncode, 1)
    suite.error("a file in dist that is not listed", done.stdout,
                "orb-stray.tar.gz is in dist/ but sha256sums.txt does not list it")


def case_dist_missing_file(suite):
    """The v1.8.3 shape, exactly: the sums name orb-web-v1.8.3.tar.gz and the release has none."""
    files = dict(THREE)
    sums = run_sums(dict(files, **{"orb-web-v1.8.3.tar.gz": "web\n"}))
    d = make_dist(suite, "missing", files, sums=sums)
    done = call(["--dist", d])
    suite.exits("a listed file that is not there", done.returncode, 1)
    suite.error("a listed file that is not there", done.stdout,
                "orb-web-v1.8.3.tar.gz is listed in sha256sums.txt but is not in dist/")


def case_dist_wrong_digest(suite):
    d = make_dist(suite, "digest", THREE)
    with open(os.path.join(d, "orb-runtimes-v9.9.9.zip"), "w") as handle:
        handle.write("different bytes\n")
    done = call(["--dist", d])
    suite.exits("a file whose bytes are not the listed digest", done.returncode, 1)
    line = suite_error(done.stdout, "orb-runtimes-v9.9.9.zip")
    assert "is in dist/ with sha256 " in line and "but sha256sums.txt lists " in line, line
    assert digest("different bytes\n") in line, line   # the got, so a person sees which is which


def case_dist_subdirectory(suite):
    d = make_dist(suite, "subdir", THREE, extra=("stage/",))
    done = call(["--dist", d])
    suite.exits("a subdirectory in dist", done.returncode, 1)
    suite.error("a subdirectory in dist", done.stdout, "stage in dist/ is a directory")


def case_dist_symlink(suite):
    d = make_dist(suite, "symlink", THREE)
    os.symlink("orb-firmware-v9.9.9.zip", os.path.join(d, "orb-manager-v9.9.9-macos.dmg"))
    done = call(["--dist", d])
    suite.exits("a symlink in dist", done.returncode, 1)
    suite.error("a symlink in dist", done.stdout,
                "orb-manager-v9.9.9-macos.dmg in dist/ is a symlink")


def case_require(suite):
    d = make_dist(suite, "require", THREE)
    done = call(["--dist", d, "--require", "orb-runtimes-v9.9.9.zip",
                 "--require", "orb-firmware-v9.9.9.zip"])
    suite.exits("--require of listed names", done.returncode, 0)
    done = call(["--dist", d, "--require", "orb-web-v9.9.9.tar.gz"])
    suite.exits("--require of a name nobody lists", done.returncode, 1)
    suite.error("--require of a name nobody lists", done.stdout,
                "orb-web-v9.9.9.tar.gz is required of this release")


def case_sums_self_line(suite):
    """The sums listing itself: no file can carry its own hash, so the whole file is untrustworthy."""
    d = make_dist(suite, "self", THREE, extra=("nope",))
    with open(os.path.join(d, SUMS), "w") as handle:
        handle.write(run_sums(THREE) + "%s  %s\n" % (digest("x"), SUMS))
    os.remove(os.path.join(d, "nope"))
    done = call(["--dist", d])
    suite.exits("sums listing themselves", done.returncode, 1)
    suite.error("sums listing themselves", done.stdout, "sha256sums.txt lists itself")


def case_sums_malformed(suite):
    d = make_dist(suite, "malformed", THREE)
    with open(os.path.join(d, SUMS), "a") as handle:
        handle.write("not a checksum line\n")
    done = call(["--dist", d])
    suite.exits("a sums line that is not one", done.returncode, 1)
    suite.error("a sums line that is not one", done.stdout,
                "has a line that is not a checksum and a file")


def case_sums_duplicate(suite):
    """The same file twice, with two digests: only a hand edit does that, and neither can win."""
    lines = run_sums(THREE).splitlines(True)
    again = lines[1].split("  ")[0][:20] + "0" * 44 + "  orb-firmware-v9.9.9.zip\n"
    d = make_dist(suite, "dup", THREE, sums="".join(lines + [again]))
    done = call(["--dist", d])
    suite.exits("a name listed twice with two digests", done.returncode, 1)
    suite.error("a name listed twice with two digests", done.stdout,
                "orb-firmware-v9.9.9.zip twice")


def case_sums_duplicate_line(suite):
    """The same name on two well-formed lines: sha256sum -- * never does it; a hand edit does."""
    lines = run_sums(THREE).splitlines(True)
    d = make_dist(suite, "dup2", THREE, sums="".join(lines + [lines[0]]))
    done = call(["--dist", d])
    suite.exits("a name written on two checksum lines", done.returncode, 1)
    suite.error("a name written on two checksum lines", done.stdout,
                "orb-firmware-v9.9.9.zip twice")


def case_sums_binary_mode(suite):
    """`*name`, the binary-mode marker GNU writes with --binary: the same file, the same digest."""
    sums = "".join(ln.replace("  ", " *", 1) + "\n" for ln in run_sums(THREE).splitlines())
    d = make_dist(suite, "binary", THREE, sums=sums)
    done = call(["--dist", d])
    suite.exits("a binary-mode sums line", done.returncode, 0)
    suite.line("a binary-mode sums line", done.stdout, OK + "3 files")


def case_dist_no_sums(suite):
    d = suite.folder("nosums")
    with open(os.path.join(d, "orb-firmware-v9.9.9.zip"), "w") as handle:
        handle.write("firmware\n")
    done = call(["--dist", d])
    suite.exits("a dist with no checksums file", done.returncode, 1)
    suite.error("a dist with no checksums file", done.stdout, "does not exist")


def case_two_problems(suite):
    """Everything found prints: one run tells the person all that is wrong with the release."""
    files = dict(THREE)
    del files["orb-runtimes-v9.9.9.zip"]
    sums = run_sums(dict(files, **{"orb-web-v1.8.3.tar.gz": "web\n"}))
    d = make_dist(suite, "two", files, sums=sums, extra=("orb-stray.tar.gz",))
    done = call(["--dist", d])
    suite.exits("two problems", done.returncode, 1)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith("::error::")]
    assert len(lines) == 2, "printed %d error lines:\n%s" % (len(lines), done.stdout)
    suite.line("two problems", done.stdout, "orb-web-v1.8.3.tar.gz")
    suite.line("two problems", done.stdout, "orb-stray.tar.gz")


def release_case(suite, name, files, entries, args=()):
    """A dist/ and its checksums file, an asset report built by hand: runs --release on them."""
    d = make_dist(suite, name, files)
    path = write_assets(suite, name, assets_json(entries))
    return call(["--release", path, "--sums", os.path.join(d, SUMS)] + list(args))


def case_release_green(suite):
    entries = [asset(n, b) for n, b in sorted(THREE.items())] + \
              [asset(SUMS, run_sums(THREE))]
    done = release_case(suite, "rel-green", THREE, entries)
    suite.exits("a good release", done.returncode, 0)
    suite.line("a good release", done.stdout, OK + "3 files")
    assert "::error::" not in done.stdout, done.stdout


def case_release_unattached_asset(suite):
    """The bug in its published form: the edit page adds a file the sums never named."""
    entries = [asset(n, b) for n, b in sorted(THREE.items())] + \
              [asset(SUMS, run_sums(THREE)), asset("orb-web-v9.9.9.tar.gz", "web\n")]
    done = release_case(suite, "rel-extra", THREE, entries)
    suite.exits("an asset the sums do not list", done.returncode, 1)
    suite.error("an asset the sums do not list", done.stdout,
                "orb-web-v9.9.9.tar.gz is attached to the release but sha256sums.txt does not list it")


def case_release_missing_asset(suite):
    """v1.8.3: the sums name a file and the release carries none of it."""
    files = dict(THREE)
    del files["orb-runtimes-v9.9.9.zip"]
    entries = [asset(SUMS, run_sums(THREE))] + \
              [asset(n, b) for n, b in sorted(files.items())]
    d = make_dist(suite, "rel-missing", files, sums=run_sums(THREE))
    path = write_assets(suite, "rel-missing", assets_json(entries))
    done = call(["--release", path, "--sums", os.path.join(d, SUMS)])
    suite.exits("a listed name with no asset", done.returncode, 1)
    suite.error("a listed name with no asset", done.stdout,
                "orb-runtimes-v9.9.9.zip is listed in sha256sums.txt but is not attached to the release")


def case_release_digest_mismatch(suite):
    entries = [asset(n, b if n != "orb-firmware-v9.9.9.zip" else "other bytes\n")
               for n, b in sorted(THREE.items())] + [asset(SUMS, run_sums(THREE))]
    done = release_case(suite, "rel-digest", THREE, entries)
    suite.exits("an asset whose digest is not the listed one", done.returncode, 1)
    line = suite_error(done.stdout, "orb-firmware-v9.9.9.zip")
    assert "is attached with sha256 " in line and "but sha256sums.txt lists " in line, line
    assert digest("other bytes\n") in line, line


def case_release_null_digest(suite):
    """GitHub has computed no sha256 for it: the release cannot be checked, which is a failure."""
    entries = [asset(n, b, digest_value=None) if n == "orb-runtimes-v9.9.9.zip" else asset(n, b)
               for n, b in sorted(THREE.items())] + [asset(SUMS, run_sums(THREE))]
    done = release_case(suite, "rel-null", THREE, entries)
    suite.exits("an asset with no digest", done.returncode, 1)
    suite.error("an asset with no digest", done.stdout,
                "GitHub reports no sha256 for orb-runtimes-v9.9.9.zip, so it cannot be checked")


def case_release_starter_state(suite):
    entries = [asset(n, b, state="starter") if n == "orb-firmware-v9.9.9.zip" else asset(n, b)
               for n, b in sorted(THREE.items())] + [asset(SUMS, run_sums(THREE))]
    done = release_case(suite, "rel-starter", THREE, entries)
    suite.exits("an asset still in state starter", done.returncode, 1)
    suite.error("an asset still in state starter", done.stdout,
                "orb-firmware-v9.9.9.zip is attached to the release in state \"starter\"")


def case_release_duplicate_asset(suite):
    entries = [asset(n, b) for n, b in sorted(THREE.items())] + \
              [asset(SUMS, run_sums(THREE)), asset(SUMS, run_sums(THREE))]
    done = release_case(suite, "rel-dup", THREE, entries)
    suite.exits("one asset name twice", done.returncode, 1)
    suite.error("one asset name twice", done.stdout, "sha256sums.txt is attached to the release twice")


def case_release_no_sums_asset(suite):
    """The manifest is an asset of its own; a release that lost it lost its own list of files."""
    entries = [asset(n, b) for n, b in sorted(THREE.items())]
    done = release_case(suite, "rel-nosums", THREE, entries)
    suite.exits("a release with no sha256sums.txt", done.returncode, 1)
    suite.error("a release with no sha256sums.txt", done.stdout,
                "sha256sums.txt is not attached to the release")


def case_release_two_problems(suite):
    entries = [asset(SUMS, run_sums(THREE))] + \
              [asset(n, b) for n, b in sorted(THREE.items()) if n != "orb-runtimes-v9.9.9.zip"] + \
              [asset("orb-stray.tar.gz", "x\n")]
    files = dict(THREE)
    del files["orb-runtimes-v9.9.9.zip"]
    d = make_dist(suite, "rel-two", files, sums=run_sums(THREE))
    path = write_assets(suite, "rel-two", assets_json(entries))
    done = call(["--release", path, "--sums", os.path.join(d, SUMS)])
    suite.exits("two problems on one release", done.returncode, 1)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith("::error::")]
    assert len(lines) == 2, "printed %d error lines:\n%s" % (len(lines), done.stdout)
    suite.line("two problems on one release", done.stdout,
               "orb-runtimes-v9.9.9.zip is listed in sha256sums.txt but is not attached to the release")
    suite.line("two problems on one release", done.stdout,
               "orb-stray.tar.gz is attached to the release but sha256sums.txt does not list it")


def case_release_not_the_shape(suite):
    shapes = [("[]", "no assets list"),
              ("{}", "no assets list"),
              ('{"assets": {}}', "no assets list"),
              ("this is not JSON", "not the JSON")]
    for i, (doc, phrase) in enumerate(shapes):
        name = "shape%d" % i
        d = make_dist(suite, name, THREE)
        path = write_assets(suite, name, doc)
        done = call(["--release", path, "--sums", os.path.join(d, SUMS)])
        suite.exits("an asset report that is %r" % doc[:12], done.returncode, 1)
        suite.error("an asset report that is %r" % doc[:12], done.stdout, phrase)
    d = make_dist(suite, "shape-utf16", THREE)
    path = os.path.join(suite.folder("utf16-assets"), "utf16.json")
    with open(path, "wb") as handle:
        handle.write('{"assets": []}'.encode("utf-16"))
    done = call(["--release", path, "--sums", os.path.join(d, SUMS)])
    suite.exits("an asset report that is not UTF-8", done.returncode, 1)
    suite.error("an asset report that is not UTF-8", done.stdout, "not UTF-8")


def case_dist_sig_allowed(suite):
    """K1 step 5: sha256sums.txt.sig is the one file a release carries that the list
    does not name — it signs the list, and a list cannot name its own signature."""
    d = make_dist(suite, "sig-ok", THREE, extra=(SUMS + ".sig",))
    done = call(["--dist", d])
    suite.exits("a dist with its .sig", done.returncode, 0)
    assert "::error::" not in done.stdout, done.stdout
    suite.line("a dist with its .sig", done.stdout, OK + "3 files")  # the sig is not a listed file


def case_dist_require_sig_missing(suite):
    d = make_dist(suite, "sig-missing", THREE)
    done = call(["--dist", d, "--require-sig"])
    suite.exits("a dist without its .sig under --require-sig", done.returncode, 1)
    suite.error("a dist without its .sig under --require-sig", done.stdout, SUMS + ".sig")


def case_dist_require_sig_present(suite):
    d = make_dist(suite, "sig-required", THREE, extra=(SUMS + ".sig",))
    done = call(["--dist", d, "--require-sig"])
    suite.exits("a dist with its .sig under --require-sig", done.returncode, 0)


def case_dist_sig_stray_still_refused(suite):
    """The .sig allowance is one name, not a new class of tolerated files."""
    d = make_dist(suite, "sig-and-stray", THREE, extra=(SUMS + ".sig", "stray.txt"))
    done = call(["--dist", d])
    suite.exits("a dist whose .sig shares it with a stray", done.returncode, 1)
    suite.error("a dist whose .sig shares it with a stray", done.stdout, "stray.txt")
    assert "sha256sums.txt.sig" not in done.stdout, done.stdout


def case_dist_sig_must_be_a_file(suite):
    d = make_dist(suite, "sig-dir", THREE)
    os.makedirs(os.path.join(d, SUMS + ".sig"))
    done = call(["--dist", d])
    suite.exits("a dist whose .sig is a directory", done.returncode, 1)
    suite.error("a dist whose .sig is a directory", done.stdout, SUMS + ".sig")


def case_release_sig_allowed(suite):
    entries = [asset(n, b) for n, b in sorted(THREE.items())]
    entries.append(asset(SUMS, run_sums(THREE)))
    entries.append(asset(SUMS + ".sig", "orb-release-sums-v1\n"))
    doc = write_assets(suite, "release-sig", assets_json(entries))
    d = make_dist(suite, "release-sig", THREE)
    done = call(["--release", doc, "--sums", os.path.join(d, SUMS)])
    suite.exits("a release carrying its .sig unlisted", done.returncode, 0)
    done = call(["--release", doc, "--sums", os.path.join(d, SUMS), "--require-sig"])
    suite.exits("that release under --require-sig", done.returncode, 0)


def case_release_require_sig_missing(suite):
    entries = [asset(n, b) for n, b in sorted(THREE.items())]
    entries.append(asset(SUMS, run_sums(THREE)))
    doc = write_assets(suite, "release-nosig", assets_json(entries))
    d = make_dist(suite, "release-nosig", THREE)
    done = call(["--release", doc, "--sums", os.path.join(d, SUMS)])
    suite.exits("a release with no .sig, unsigned mode", done.returncode, 0)
    done = call(["--release", doc, "--sums", os.path.join(d, SUMS), "--require-sig"])
    suite.exits("a release with no .sig under --require-sig", done.returncode, 1)
    suite.error("a release with no .sig under --require-sig", done.stdout, SUMS + ".sig")


def case_release_sig_half_uploaded_still_refused(suite):
    """The .sig joins the asset rules like any file: a signature GitHub is still
    scanning is not a released signature."""
    entries = [asset(n, b) for n, b in sorted(THREE.items())]
    entries.append(asset(SUMS, run_sums(THREE)))
    entries.append(asset(SUMS + ".sig", "orb-release-sums-v1\n", state="starter"))
    doc = write_assets(suite, "release-sig-starter", assets_json(entries))
    d = make_dist(suite, "release-sig-starter", THREE)
    done = call(["--release", doc, "--sums", os.path.join(d, SUMS)])
    suite.exits("a release whose .sig is still being scanned", done.returncode, 1)
    suite.error("a release whose .sig is still being scanned", done.stdout, SUMS + ".sig")


# ---- the closed apps' names ---------------------------------------------------------------------
#
# The gate refuses these because the tree's two vendored manifests say so, and it reads them with
# json alone: a name the closed apps own is never a release file, in either mode, listed or served.
APPS_MANIFEST = os.path.join("tools", "orb-manager", "apps", "vendored.json")
THEMES_MANIFEST = os.path.join("tools", "orb-manager", "themes", "vendored.json")
NEVER = "%s: a closed app's file is never a release file (vendored-shelf-design §11)"


def manifest_names(path, key, field, ext):
    with open(path, encoding="utf-8") as handle:
        doc = json.load(handle)
    return ["%s%s" % (row[field], ext) for row in doc[key]]


def closed_here():
    """(an app's file, a theme's file) of this checkout, read from its own manifests: the closed set
    the default --root means. A checkout with no closed apps has nothing to refuse, and saying so in
    a failing case is honest: this tree ships closed apps."""
    apps = manifest_names(os.path.join(ROOT, APPS_MANIFEST), "apps", "slug", ".orbapp")
    themes = manifest_names(os.path.join(ROOT, THEMES_MANIFEST), "themes", "file", "")
    assert apps and themes, "%s: no closed apps, so the closed-name rule cannot be shown" % CHECK
    return sorted(apps)[0], sorted(themes)[0]


def closed_tree(suite, name, pairs):
    """A tree whose two manifests name `pairs` (app slugs, theme files): the closed set --root means."""
    d = suite.folder(name)
    apps = os.path.join(d, *APPS_MANIFEST.split(os.sep))
    themes = os.path.join(d, *THEMES_MANIFEST.split(os.sep))
    for path in (apps, themes):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    # the gate reads the names alone (its docstring says so), so the rows carry nothing else here
    with open(apps, "w") as handle:
        json.dump({"format": 2, "apps": [{"slug": s} for s in pairs[0]]}, handle)
    with open(themes, "w") as handle:
        json.dump({"format": 2, "themes": [{"file": f} for f in pairs[1]]}, handle)
    return d


def case_closed_dist(suite):
    """A closed app's container, checksummed and in dist/: the release would ship what ships in no
    file, and this is where it gets caught before anything is drafted."""
    app, theme = closed_here()
    d = make_dist(suite, "closed-dist", dict(THREE, **{app: "closed\n", theme: "theme\n"}))
    done = call(["--dist", d])
    suite.exits("a dist holding a closed app's file", done.returncode, 1)
    suite.error("a dist holding a closed app's file", done.stdout, NEVER % app)
    suite.error("…and its closed theme", done.stdout, NEVER % theme)


def case_closed_listed_only(suite):
    """dist/ has no such file and the checksums name it: the sums are the release's word, and the
    word itself is the finding."""
    app, _theme = closed_here()
    sums = run_sums(dict(THREE, **{app: "closed\n"}))
    d = make_dist(suite, "closed-listed", THREE, sums=sums)
    done = call(["--dist", d])
    suite.exits("a closed app's file in the checksums alone", done.returncode, 1)
    suite.error("a closed app's file in the checksums alone", done.stdout, NEVER % app)


def case_closed_release(suite):
    """The same file on the published side, attached with a digest that matches: matching bytes are
    not the point. A closed app's file is no release file at all."""
    app, theme = closed_here()
    files = dict(THREE, **{app: "closed\n", theme: "theme\n"})
    entries = [asset(n, b) for n, b in sorted(files.items())] + [asset(SUMS, run_sums(files))]
    done = release_case(suite, "closed-release", files, entries)
    suite.exits("a release carrying a closed app's file", done.returncode, 1)
    suite.error("a release carrying a closed app's file", done.stdout, NEVER % app)
    suite.error("…and its closed theme", done.stdout, NEVER % theme)


def case_root_selects_the_tree(suite):
    """--root is the gate's only window onto which checkout's closed apps it means: a stand-in name
    is refused under the tree that names it and ordinary under the tree that does not."""
    files = dict(THREE, **{"radar.orbapp": "closed\n"})
    sums = run_sums(files)
    d = make_dist(suite, "root-selects", files, sums=sums)
    mine = closed_tree(suite, "tree-closed", (["radar"], []))
    done = call(["--dist", d, "--root", mine])
    suite.exits("a name the rooted tree closes", done.returncode, 1)
    suite.error("a name the rooted tree closes", done.stdout, NEVER % "radar.orbapp")
    bare = suite.folder("tree-open")          # no vendored.json: an open-source-only checkout
    done = call(["--dist", d, "--root", bare])
    suite.exits("the same name under a tree that closes nothing", done.returncode, 0)
    suite.line("the same name under a tree that closes nothing", done.stdout, OK + "4 files")


def case_root_unparsable(suite):
    """A manifest that is there and does not parse: the set it names is what the answer rests on, so
    this is a wrong command line, not a finding about a release."""
    d = suite.folder("tree-bad")
    path = os.path.join(d, *APPS_MANIFEST.split(os.sep))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write("not json")
    done = call(["--dist", make_dist(suite, "root-bad", THREE), "--root", d])
    suite.exits("a vendored manifest that does not parse", done.returncode, 2)
    assert "does not read as a vendored manifest" in done.stderr, repr(done.stderr)
    assert "::error::" not in done.stdout, done.stdout


def case_usage(suite):
    for args in ([], ["--dist"], ["--release"], ["--sums", "s"], ["--require", "r"],
                 ["--dist", "d", "--release", "a.json"], ["--release", "a.json"],
                 ["--release", "a.json", "--sums"], ["--dist", "d", "--sums", "s"],
                 ["--dist", "d", "--require"], ["--frobnicate"]):
        done = call(args)
        suite.exits("%r exits 2" % (args,), done.returncode, 2)
        assert "usage: release_assets_check.py --dist DIR" in done.stderr, repr(done.stderr)
        assert "::error::" not in done.stdout, done.stdout

    # A file the command line names that cannot be read is a wrong command, not a bad release.
    d = make_dist(suite, "unreadable", THREE)
    done = call(["--release", os.path.join(d, "gone.json"), "--sums", os.path.join(d, SUMS)])
    suite.exits("an asset report that is not there", done.returncode, 2)
    assert "cannot read" in done.stderr, repr(done.stderr)
    done = call(["--release", write_assets(suite, "unreadable", assets_json([])),
                 "--sums", os.path.join(d, "nope.txt")])
    suite.exits("a checksums file that is not there", done.returncode, 2)
    assert "cannot read" in done.stderr, repr(done.stderr)


def case_executable(suite):
    """The workflows call it through python3, so the bit is a courtesy; it carries one anyway."""
    assert os.access(CHECK, os.X_OK), "%s is not executable" % CHECK
    assert os.stat(CHECK).st_mode & stat.S_IXUSR


def main():
    suite = Suite()
    suite.run("--dist takes three files and the checksums written for them", case_dist_green)
    suite.run("--dist refuses a file it holds that nothing lists", case_dist_extra_file)
    suite.run("--dist refuses a listed file that is not there (v1.8.3)", case_dist_missing_file)
    suite.run("--dist refuses bytes that are not the listed digest", case_dist_wrong_digest)
    suite.run("--dist refuses a subdirectory", case_dist_subdirectory)
    suite.run("--dist refuses a symlink", case_dist_symlink)
    suite.run("--dist refuses a dist with no checksums file", case_dist_no_sums)
    suite.run("--require holds the release to its named files", case_require)
    suite.run("--dist refuses the sums listing themselves", case_sums_self_line)
    suite.run("--dist refuses a line that is not a checksum and a file", case_sums_malformed)
    suite.run("--dist refuses a name written on two checksum lines", case_sums_duplicate_line)
    suite.run("--dist refuses a name the file names twice", case_sums_duplicate)
    suite.run("--dist accepts a binary-mode sums line", case_sums_binary_mode)
    suite.run("--dist prints every problem, not the first", case_two_problems)
    suite.run("--release takes the draft's own assets", case_release_green)
    suite.run("--release refuses an asset nothing lists", case_release_unattached_asset)
    suite.run("--release refuses a listed name with no asset", case_release_missing_asset)
    suite.run("--release refuses a digest that is not the listed one", case_release_digest_mismatch)
    suite.run("--release refuses an asset with no digest", case_release_null_digest)
    suite.run("--release refuses an asset in state starter", case_release_starter_state)
    suite.run("--release refuses one name attached twice", case_release_duplicate_asset)
    suite.run("--release refuses a release with no sha256sums.txt", case_release_no_sums_asset)
    suite.run("--release prints every problem, not the first", case_release_two_problems)
    suite.run("--release refuses an asset report that is not the shape", case_release_not_the_shape)
    suite.run("--dist allows the one unlisted file, sha256sums.txt.sig", case_dist_sig_allowed)
    suite.run("--require-sig refuses a dist without its .sig", case_dist_require_sig_missing)
    suite.run("--require-sig accepts a dist with its .sig", case_dist_require_sig_present)
    suite.run("the .sig allowance leaves every other stray file refused", case_dist_sig_stray_still_refused)
    suite.run("--dist refuses a .sig that is not a regular file", case_dist_sig_must_be_a_file)
    suite.run("--release allows and requires the .sig asset", case_release_sig_allowed)
    suite.run("--require-sig refuses a release without the .sig asset", case_release_require_sig_missing)
    suite.run("--release refuses a .sig asset GitHub has not finished scanning", case_release_sig_half_uploaded_still_refused)
    suite.run("a closed app's file in dist is refused, and its closed theme with it", case_closed_dist)
    suite.run("a closed app's file named by the checksums alone is refused too", case_closed_listed_only)
    suite.run("a closed app's file attached to a release is refused with a matching digest", case_closed_release)
    suite.run("--root says which tree's closed apps the gate means", case_root_selects_the_tree)
    suite.run("a vendored manifest that does not parse exits 2 with the usage", case_root_unparsable)
    suite.run("usage errors exit 2 with the usage", case_usage)
    suite.run("the check is an executable program", case_executable)
    return suite.close()


if __name__ == "__main__":
    sys.exit(main())
