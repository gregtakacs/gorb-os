#!/usr/bin/env python3
"""host_runtimes_zip_test.py — the release's runtimes file, end to end, against a fake hub (SH1 step 1).

Run:  python3 tools/host_runtimes_zip_test.py
Exit 0 = every case ok. Stdlib only, no Go, no network.

`packaging/orb-runtimes.py` builds `orb-runtimes-<tag>.zip` from a built orb-manager, checks one
without building it, and carries its own hostile-archive self-test. This suite is the host half:
it drives the program as the release job will, from outside, over a fake `orb-manager` the test
writes and marks executable — `export-runtime <dir>` lays two ids down (`theme@1` with
`session.js` and `fonts/a.woff2`, `ui@1` with `ui.css`) plus a correct runtime.json whose hub
version this fake binary invents, `v9.9.9-test`. The real migration runner and the real editor API
contract come from the tree, because the zip has to carry what the checkout serves.

The cases: the self-test passing on its own; one build into two out dirs giving byte-identical
files and the two stdout lines it promises; the member list, order, date, method, mode and the
manifest's digests; `--check` accepting the build and refusing a rename whose name disagrees with
the manifest; every refusal that must leave the out dir as it found it (bad tags, an existing
output left untouched, a missing binary, an export that exits 3, an unlisted file in the tree,
a runtime.json that lies about a digest); and the usage line at exit 2.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import zipfile

import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY = os.path.join(ROOT, "tools", "orb-manager", "packaging", "orb-runtimes.py")
RUNNER = os.path.join(ROOT, "tools", "orb-manager", "web", "runtime", "_runner", "migrate.js")
CONTRACT = os.path.join(ROOT, "tools", "orb-manager", "contract", "editor-api.json")

FAKE_MANAGER = """#!/usr/bin/env python3
import hashlib, json, os, sys

# A stand-in for `orb-manager export-runtime <dir>`, the shape the packager reads: one
# runtime.json report and <id>/<file> under it. Two ids, one of them with a subfolder.
MODE = os.environ.get("FAKE_MANAGER_MODE", "ok")
if MODE == "exit3":
    sys.exit(3)
out = sys.argv[2]
files = {
    "theme@1": {"session.js": b"export const theme = 1;\\n",
                "fonts/a.woff2": b"WOFF2 fixture font bytes\\n"},
    "ui@1": {"ui.css": b".ui { color: #123456 }\\n"},
}
if MODE == "extra":
    files["theme@1"]["extra.txt"] = b"the report does not name me\\n"
if MODE == "lie":
    files["theme@1"]["session.js"] = b"export const theme = 2;\\n"
os.makedirs(out, exist_ok=True)
for rid in sorted(files):
    for name in sorted(files[rid]):
        blob = files[rid][name]
        path = os.path.join(out, rid, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(blob)
report_ids = []
for rid in sorted(files):
    entries = []
    for name in sorted(files[rid]):
        if MODE == "extra" and name == "extra.txt":
            continue                                # in the tree, not in the report
        blob = files[rid][name]
        digest = "0" * 64 if (MODE == "lie" and name == "session.js") \\
            else hashlib.sha256(blob).hexdigest()
        entries.append({"name": name, "bytes": len(blob), "sha256": digest})
    report_ids.append({"id": rid, "vendor": rid == "theme@1", "files": entries})
with open(os.path.join(out, "runtime.json"), "w") as handle:
    json.dump({"format": 1, "hub": "v9.9.9-test", "ids": report_ids}, handle, indent=2)
    handle.write("\\n")
"""


def sha256_hex(blob):
    return hashlib.sha256(blob).hexdigest()


class Suite:
    def __init__(self):
        self.fails = 0
        self.root = tempfile.mkdtemp(prefix="sh1-1-host-")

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

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)
        return 1 if self.fails else 0


def write_manager(path, mode="ok", executable=True):
    with open(path, "w") as handle:
        handle.write(FAKE_MANAGER)
    if executable:
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def make_manager(suite, name, mode="ok"):
    """The fake orb-manager, in its own folder so a case's out dirs stay clean of it."""
    folder = os.path.join(suite.root, name)
    os.makedirs(folder, exist_ok=True)
    return folder, write_manager(os.path.join(folder, "orb-manager"), mode)


def call(args, env=None):
    return subprocess.run([sys.executable, PY] + args, capture_output=True, text=True, env=env)


def out_dir_state(out_dir):
    """Everything the packager may have left behind: the zip it names and any temporary file."""
    if not os.path.isdir(out_dir):
        return []
    return sorted(os.listdir(out_dir))


# ---- the cases ----------------------------------------------------------------------------

def case_self_test(suite):
    done = call(["--self-test"])
    assert done.returncode == 0, "exit %d, last line: %s" % (
        done.returncode, done.stdout.strip().splitlines()[-1:] or "-")
    last = done.stdout.strip().splitlines()[-1]
    match = re.match(r"^self-test: 1 accepted, (\d+) refused as built$", last)
    assert match, "last line is %r" % last
    assert int(match.group(1)) >= 25, "only %s refusals" % match.group(1)


def build_both(suite):
    """Cases 2 and 3 share one build into two out dirs; the zip and its listing ride along."""
    folder, binary = make_manager(suite, "build")
    zip_a = os.path.join(suite.root, "build", "A", "orb-runtimes-v9.9.9.zip")
    zip_b = os.path.join(suite.root, "build", "B", "orb-runtimes-v9.9.9.zip")
    first = call([ "v9.9.9", os.path.join(suite.root, "build", "A"), binary])
    second = call(["v9.9.9", os.path.join(suite.root, "build", "B"), binary])
    assert first.returncode == 0, "build A exited %d: %s" % (first.returncode, first.stderr)
    assert second.returncode == 0, "build B exited %d: %s" % (second.returncode, second.stderr)
    with open(zip_a, "rb") as handle:
        blob_a = handle.read()
    with open(zip_b, "rb") as handle:
        blob_b = handle.read()
    assert blob_a == blob_b, "the two builds are %d B and %d B of different bytes" % (
        len(blob_a), len(blob_b))
    lines = first.stdout.splitlines()
    assert len(lines) == 2, "stdout is %d lines, not two: %r" % (len(lines), first.stdout)
    assert lines[0] == zip_a, "first stdout line is %r, not the written path" % lines[0]
    assert lines[1] == "%s  orb-runtimes-v9.9.9.zip" % sha256_hex(blob_a), \
        "second stdout line is %r, not the sha256 line" % lines[1]
    suite.zip = zip_a
    suite.zip_blob = blob_a


def case_members(suite):
    with zipfile.ZipFile(suite.zip) as archive:
        infos = archive.infolist()
    names = [info.filename for info in infos]
    want = ["orb-runtimes.json", "runtime/theme@1/fonts/a.woff2", "runtime/theme@1/session.js",
            "runtime/ui@1/ui.css", "runner/migrate.js", "contract/editor-api.json"]
    assert names == want, "members are %r, not the contract's order" % names
    for info in infos:
        assert info.date_time == (1980, 1, 1, 0, 0, 0), "%s carries %r" % (info.filename, info.date_time)
        assert info.compress_type == zipfile.ZIP_DEFLATED, "%s is method %d" % (
            info.filename, info.compress_type)
        assert stat.S_IMODE(info.external_attr >> 16) == 0o644 \
            and stat.S_ISREG(info.external_attr >> 16), "%s is mode %o" % (
                info.filename, info.external_attr >> 16)
        assert not info.is_dir()
    with zipfile.ZipFile(suite.zip) as archive:
        doc = json.loads(archive.read("orb-runtimes.json"))
        assert archive.read("runner/migrate.js") == open_bytes(RUNNER), \
            "the zip's runner is not the tree's web/runtime/_runner/migrate.js"
        assert archive.read("contract/editor-api.json") == open_bytes(CONTRACT), \
            "the zip's contract is not the tree's contract/editor-api.json"
    assert doc["format"] == 1 and doc["version"] == "v9.9.9" and doc["hub"] == "v9.9.9-test"
    assert [row["id"] for row in doc["runtimes"]] == ["theme@1", "ui@1"]
    assert doc["runtimes"][0]["vendor"] is True and doc["runtimes"][1]["vendor"] is False
    listed = {(row["id"], item["name"]): item for row in doc["runtimes"] for item in row["files"]}
    for (rid, name), item in listed.items():
        with zipfile.ZipFile(suite.zip) as archive:
            blob = archive.read("runtime/%s/%s" % (rid, name))
        assert item["bytes"] == len(blob) and item["sha256"] == sha256_hex(blob), \
            "%s/%s is listed as %s" % (rid, name, item)
    runner_row = next(row for row in doc["runner"] if row["name"] == "migrate.js")
    blob = open_bytes(RUNNER)
    assert runner_row == {"name": "migrate.js", "bytes": len(blob), "sha256": sha256_hex(blob)}
    contract_row = open_bytes(CONTRACT)
    assert doc["contract"] == {"bytes": len(contract_row), "sha256": sha256_hex(contract_row)}


def open_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def case_check(suite):
    done = call(["--check", suite.zip])
    assert done.returncode == 0, "--check exited %d: %s" % (done.returncode, done.stderr)
    assert done.stdout.startswith("ok   %s: 2 runtimes, " % suite.zip), repr(done.stdout)
    renamed = os.path.join(suite.root, "renamed", "orb-runtimes-v9.9.8.zip")
    os.makedirs(os.path.dirname(renamed))
    shutil.copyfile(suite.zip, renamed)
    done = call(["--check", renamed])
    assert done.returncode == 1, "--check of the rename exited %d" % done.returncode
    assert done.stderr.startswith("orb-runtimes.py: %s: " % renamed), repr(done.stderr)
    assert "v9.9.8" in done.stderr and "v9.9.9" in done.stderr, repr(done.stderr)


def case_test_tag(suite):
    # a test-v* release run packs the same file under its own tag (test-v1.9.15-2's build stopped
    # here, 2026-11-30: the packager knew no test tag), and --check reads it back by that name
    folder, binary = make_manager(suite, "testtag")
    out = os.path.join(folder, "out")
    done = call(["test-v9.9.9-2", out, binary])
    assert done.returncode == 0, "test tag exited %d: %s" % (done.returncode, done.stderr)
    built = os.path.join(out, "orb-runtimes-test-v9.9.9-2.zip")
    assert os.path.isfile(built), os.listdir(out)
    done = call(["--check", built])
    assert done.returncode == 0, "--check of the test file exited %d: %s" % (done.returncode, done.stderr)
    for tag in ["test-", "test-latest", "test-v1.8", "testv1.8.4", "test-test-v1.8.4"]:
        done = call([tag, os.path.join(folder, "no-" + re.sub(r"\W", "_", tag)), binary])
        assert done.returncode == 1 and "not a release tag" in done.stderr, "tag %r: %d %r" % (
            tag, done.returncode, done.stderr)


def case_refusals_leave_nothing(suite):
    folder, binary = make_manager(suite, "refuse")
    for tag in ["", "1.8.4", "latest", "v1.8", "../x", "v1.8.4/x"]:
        out = os.path.join(folder, "out-" + re.sub(r"\W", "_", tag) or "empty")
        done = call([tag, out, binary])
        assert done.returncode == 1, "tag %r exited %d" % (tag, done.returncode)
        assert done.stderr.startswith("orb-runtimes.py: "), repr(done.stderr)
        assert "not a release tag" in done.stderr, repr(done.stderr)
        assert not os.path.exists(out), "tag %r created %s" % (tag, out)
    # an existing output is refused and left untouched, byte for byte
    keeper = os.path.join(folder, "keep", "orb-runtimes-v9.9.9.zip")
    os.makedirs(os.path.dirname(keeper))
    with open(keeper, "wb") as handle:
        handle.write(b"not the packager's bytes\n")
    done = call(["v9.9.9", os.path.join(folder, "keep"), binary])
    assert done.returncode == 1 and done.stderr.startswith("orb-runtimes.py: "), repr(done.stderr)
    assert "already exists" in done.stderr, repr(done.stderr)
    assert open_bytes(keeper) == b"not the packager's bytes\n", "the existing output moved"
    assert out_dir_state(os.path.join(folder, "keep")) == ["orb-runtimes-v9.9.9.zip"]
    # a missing binary
    done = call(["v9.9.9", os.path.join(folder, "gone"), os.path.join(folder, "no-binary")])
    assert done.returncode == 1 and done.stderr.startswith("orb-runtimes.py: "), repr(done.stderr)
    assert "make manager" in done.stderr, repr(done.stderr)
    assert not os.path.exists(os.path.join(folder, "gone"))
    # a non-executable binary is the same refusal
    plain = write_manager(os.path.join(folder, "orb-manager.plain"), "ok", executable=False)
    done = call(["v9.9.9", os.path.join(folder, "gone2"), plain])
    assert done.returncode == 1 and "no executable orb-manager" in done.stderr, repr(done.stderr)
    # an export-runtime that exits 3
    folder3, binary3 = make_manager(suite, "refuse-exit3")
    env = dict(os.environ, FAKE_MANAGER_MODE="exit3")
    done = subprocess.run([sys.executable, PY, "v9.9.9", os.path.join(folder3, "out"), binary3],
                          capture_output=True, text=True, env=env)
    assert done.returncode == 1 and done.stderr.startswith("orb-runtimes.py: "), repr(done.stderr)
    assert "exited 3" in done.stderr, repr(done.stderr)
    assert out_dir_state(os.path.join(folder3, "out")) == []
    # a tree holding a file the report does not name
    refused_via_env(suite, "extra", "does not list")
    # a runtime.json that lies about one digest
    refused_via_env(suite, "lie", "bytes give")


def refused_via_env(suite, mode, phrase):
    folder, binary = make_manager(suite, "refuse-" + mode)
    env = dict(os.environ, FAKE_MANAGER_MODE=mode)
    out = os.path.join(folder, "out")
    done = subprocess.run([sys.executable, PY, "v9.9.9", out, binary],
                          capture_output=True, text=True, env=env)
    assert done.returncode == 1, "%s exited %d" % (mode, done.returncode)
    assert done.stderr.startswith("orb-runtimes.py: "), repr(done.stderr)
    assert phrase in done.stderr, repr(done.stderr)
    assert out_dir_state(out) == [], "%s left %r in the out dir" % (mode, out_dir_state(out))


def case_usage(suite):
    for args in [[], ["--check"], ["--self-test", "extra"], ["a", "b"], ["--tag", "v1.2.3", "x", "y"]]:
        done = call(args)
        assert done.returncode == 2, "%r exited %d" % (args, done.returncode)
        assert done.stderr.splitlines()[:3] == [
            "usage: orb-runtimes.py <tag> <out dir> <orb-manager binary>",
            "       orb-runtimes.py --check <zip>...",
            "       orb-runtimes.py --self-test"], repr(done.stderr)


def main():
    suite = Suite()
    suite.run("self-test exits 0 with its line", case_self_test)
    suite.run("one fake hub, two out dirs, one sha256", build_both)
    suite.run("the zip's members, dates, modes and manifest", case_members)
    suite.run("--check accepts the build and refuses a rename", case_check)
    suite.run("a test-v* tag packs and checks under its own name", case_test_tag)
    suite.run("refusals exit 1 and leave the out dir as they found it", case_refusals_leave_nothing)
    suite.run("usage errors exit 2 with the usage", case_usage)
    return suite.close()


if __name__ == "__main__":
    sys.exit(main())
