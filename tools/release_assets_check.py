#!/usr/bin/env python3
"""release_assets_check.py — a release's files and its sha256sums.txt, held to each other (SH1 step 2).

    release_assets_check.py --dist DIR [--require NAME]... [--require-sig] [--root DIR]
    release_assets_check.py --release ASSETS.json --sums FILE [--require NAME]... [--require-sig] [--root DIR]
    release_assets_check.py --help

A release carries `sha256sums.txt`: one line per file the run attached, written once, at draft
time, by `sha256sum -- *`. v1.7.0 through v1.8.3 were published without the
`orb-web-<tag>.tar.gz` their own checksums list, and the Orb Studio site's release pull refuses a
release whose files and checksums disagree — it requires every listed name to be served and
refuses every served name that is not listed (src/lib/release-pull.ts: parseSha256Sums,
verifyAssets). One disagreement therefore costs the whole release at the site. This program is
that same pair of rules, run by gorb-os itself: before the draft, on the draft, and on every
published release, so a file removed or added on the edit page turns red here instead of there.

Two modes, one set of rules:

  --dist DIR         the merged artifact directory, before anything is drafted. Every entry of
                     DIR other than sha256sums.txt must be a regular file listed in
                     DIR/sha256sums.txt, and every listed name must be a regular file in DIR
                     whose sha256 is the listed one.
  --release JSON     the release as GitHub reports it — the output of
                     `gh release view <tag> --json assets` — together with the checksums file
                     (--sums), read back from the release. Names, `digest` and `state` must say
                     exactly what the checksums file says, and sha256sums.txt must be an asset.

--require NAME (repeatable) says the release must carry NAME at all: a release that lost a whole
file to a failed upload is not the release that was drafted.

sha256sums.txt.sig — the detached signature over sha256sums.txt (orbsign.py sign-sums, K1 step
5) — is the one file a release may carry that sha256sums.txt does not list, in both modes: it is
the signature over the list, and a list cannot name its own signature. --require-sig says the
release must carry it: an unsigned release is a finding, not a warning, wherever the flag is set.

--root DIR names the checkout whose two vendored manifests say which apps are closed (default:
the tree this program lives in). A closed app is built into Orb Manager and ships in no file
(docs/specs/vendored-shelf-design.md §11), so none of the names its manifests own — each closed
app's `<slug>.orbapp` and each closed app's default theme's file — is ever a release file: one in
`dist/`, attached to a release, or listed in `sha256sums.txt` is a finding in both modes, whatever
its digest. A tree with no vendored manifest has no closed apps, which is what an open-source-only
checkout looks like; a manifest that is there and does not parse is a usage error, because the set
it names is what the answer rests on.

Every problem found is printed, one per line, as a GitHub `::error::` annotation, and the exit
code is 1. A clean release prints one line and exits 0. A wrong command line, or a file named on
it that cannot be read, exits 2 with the usage.

Python 3 stdlib only: this runs on the GitHub ubuntu runner and in the worker image's system
python, neither of which has packages to spare.
"""

import hashlib
import json
import os
import re
import stat
import sys

PROG = "release_assets_check.py"
SUMS = "sha256sums.txt"
SIG = SUMS + ".sig"   # the detached signature over SUMS: the one file a release may carry unlisted

# The site's cap on the checksums file: it is tens of lines, and that is the most of it the
# pull parses (release-pull.ts MAX_SUMS_BYTES). Over it, nothing is trusted.
MAX_SUMS_BYTES = 64 * 1024

# GNU sha256sum's output: the digest, one space, then the text-mode marker (a space) or the
# binary-mode marker (a star), then the name. A name is never empty and carries no space, no
# slash and no backslash: the release attaches plain files, and a path in a subdirectory would
# name no asset. The site reads the same shape, laxer about the case of the hex and the run of
# spaces; being stricter here costs nothing and keeps the file what every reader relies on.
SUM_LINE = re.compile(r"^([0-9a-f]{64}) [ *]([^/\\\s][^/\\]*)$")

# GitHub's answer for an asset's digest: `sha256:<lowercase hex>`, or null when GitHub has
# computed none — an asset in state starter is being scanned and carries neither.
GITHUB_SHA256 = re.compile(r"^sha256:([0-9a-f]{64})$")

USAGE = "usage: release_assets_check.py --dist DIR [--require NAME]... [--require-sig] [--root DIR]\n" \
        "       release_assets_check.py --release ASSETS.json --sums FILE [--require NAME]... " \
        "[--require-sig] [--root DIR]\n"


class UsageExit(Exception):
    """The command line, or a file it names: main turns this into exit 2, not into annotations."""


# The tree's two vendored manifests, by their paths. Read here with json alone rather than by
# importing tools/vendored_apps.py: that reads the hub's SDK, and this program's own rule is that
# it needs nothing but the standard library.
APPS_MANIFEST = os.path.join("tools", "orb-manager", "apps", "vendored.json")
THEMES_MANIFEST = os.path.join("tools", "orb-manager", "themes", "vendored.json")
ROOT_DEFAULT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLOSED_NEVER = "%s: a closed app's file is never a release file (vendored-shelf-design §11)"


def closed_files(root):
    """Every file name a closed app owns in the tree at `root`: each closed app's `<slug>.orbapp`
    and each closed app's default theme's file name, out of the two vendored manifests. No manifest
    is no closed app; a manifest that does not parse is a usage error, since the set it names is
    what the answer rests on."""
    out = set()
    for rel, key, field, ext in ((APPS_MANIFEST, "apps", "slug", ".orbapp"),
                                 (THEMES_MANIFEST, "themes", "file", "")):
        path = os.path.join(root, rel)
        if not os.path.exists(path):
            continue
        try:
            with open(path, "rb") as handle:
                doc = json.loads(handle.read().decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            sys.stderr.write("%s: %s does not read as a vendored manifest: %s\n" % (PROG, path, exc))
            sys.stderr.write(USAGE)
            raise UsageExit
        rows = doc.get(key) if isinstance(doc, dict) else None
        if not isinstance(rows, list):
            sys.stderr.write("%s: %s has no %s list\n" % (PROG, path, key))
            sys.stderr.write(USAGE)
            raise UsageExit
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get(field), str) and row[field]:
                out.add(row[field] + ext)
    return out


def check_closed(names, closed, problems):
    """None of the names a release carries or lists is one a closed app owns. One line per name,
    from the two listings and the checksums file together."""
    for name in sorted(set(names) & set(closed)):
        problems.append(CLOSED_NEVER % name)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1 << 20)
            if not chunk:
                return h.hexdigest()
            h.update(chunk)


def read_named(path):
    """Bytes of a file the command line names. Unreadable is a usage error, not a finding."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as exc:
        cannot_read(path, exc)


def cannot_read(path, exc):
    sys.stderr.write("%s: cannot read %s: %s\n" % (PROG, path, exc.strerror or exc))
    sys.stderr.write(USAGE)
    raise UsageExit


def parse_sums(blob, where, problems):
    """Checksums text -> [(name, hexdigest)] in the file's order, or None with problems.

    Every refusal here is the site's own (parseSha256Sums): a line that is not a checksum and a
    file, the file listing itself, a name twice, a file with no lines, and a file over the size
    the site parses — none of them can be reconciled with a release.
    """
    if len(blob) > MAX_SUMS_BYTES:
        problems.append("%s is %d bytes, over the %d a release's checksums file is"
                        % (where, len(blob), MAX_SUMS_BYTES))
        return None
    try:
        text = blob.decode("utf-8")
    except UnicodeDecodeError:
        problems.append("%s is not UTF-8 text" % where)
        return None
    listed = []
    seen = set()
    for line in text.splitlines():
        if line.strip() == "":
            continue
        m = SUM_LINE.match(line)
        if m is None:
            problems.append("%s has a line that is not a checksum and a file: %s"
                            % (where, json.dumps(line)))
            continue
        digest, name = m.group(1), m.group(2)
        if name == SUMS:
            problems.append("%s lists itself, which no checksum file can do" % where)
            continue
        if name in seen:
            problems.append("%s names %s twice" % (where, name))
            continue
        seen.add(name)
        listed.append((name, digest))
    if not listed:
        problems.append("%s names no files to check" % where)
        return None
    return listed


def check_requires(listed, requires, problems):
    """Every --require name is one of the names the checksums file lists."""
    names = {name for name, _ in listed}
    for want in requires:
        if want not in names:
            problems.append("%s is required of this release, but %s does not list it"
                            % (want, SUMS))


def what_instead(path):
    """None when path is a regular file to hash; else the word for what it is instead."""
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        return "a symlink"
    if stat.S_ISDIR(st.st_mode):
        return "a directory"
    if not stat.S_ISREG(st.st_mode):
        return "not a regular file"
    return None


def digest_of(path, name, problems):
    try:
        return sha256_of(path)
    except OSError as exc:
        problems.append("%s is in dist/ and cannot be read: %s" % (name, exc.strerror or exc))
        return None


def check_dist(directory, requires, problems, require_sig=False, closed=frozenset()):
    """The merged artifact directory: its files and its checksums agree, counting both ways."""
    sums_path = os.path.join(directory, SUMS)
    if not os.path.exists(sums_path):
        # A dist/ with no checksums file is a finding about the release, not a wrong command
        # line: the publish job points at a directory, and the file is the directory's own.
        problems.append("%s does not exist, and a release's files are listed nowhere else" % sums_path)
        return None
    listed = parse_sums(read_named(sums_path), sums_path, problems)
    if listed is None:
        return None
    check_requires(listed, requires, problems)
    want = dict(listed)

    try:
        entries = sorted(os.listdir(directory))
    except OSError as exc:
        cannot_read(directory, exc)
    check_closed(set(entries) | set(want), closed, problems)

    for name in entries:
        if name == SUMS:
            continue
        path = os.path.join(directory, name)
        try:
            kind = what_instead(path)
        except OSError as exc:
            cannot_read(path, exc)
        if kind is not None:
            problems.append("%s in dist/ is %s, and the release attaches files" % (name, kind))
            continue
        if name == SIG:
            continue   # the signature over the list: the one file allowed unlisted, in any dist
        if name not in want:
            problems.append("%s is in dist/ but %s does not list it" % (name, SUMS))
            continue
        got = digest_of(path, name, problems)
        if got is not None and got != want[name]:
            problems.append("%s is in dist/ with sha256 %s, but %s lists %s"
                            % (name, got, SUMS, want[name]))

    for name, _digest in listed:
        if not os.path.exists(os.path.join(directory, name)):
            problems.append("%s is listed in %s but is not in dist/" % (name, SUMS))
    if require_sig and not os.path.exists(os.path.join(directory, SIG)):
        problems.append("%s is required of this release, and the release carries no signature "
                        "over %s" % (SIG, SUMS))
    return len(listed)


def assets_of(blob, problems):
    """`gh release view --json assets` -> {name: asset}, or None with the shape's problem.

    The one thing a draft can hide is an asset half-listed: an answer that is not an object
    with an `assets` array of objects with names says nothing about the release, so it is one
    refusal and no further counting.
    """
    try:
        text = blob.decode("utf-8")
    except UnicodeDecodeError:
        problems.append("the release's asset report is not UTF-8 text")
        return None
    try:
        doc = json.loads(text)
    except ValueError as exc:
        problems.append("the release's asset report is not the JSON gh release view gives: %s" % exc)
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("assets"), list):
        problems.append("the release's asset report has no assets list; it is not what "
                        "gh release view --json assets writes")
        return None
    out = {}
    for asset in doc["assets"]:
        if not isinstance(asset, dict) or not isinstance(asset.get("name"), str) or \
                asset["name"] == "":
            problems.append("the release carries an asset with no name: %s" % json.dumps(asset)[:200])
            continue
        name = asset["name"]
        if name in out:
            problems.append("%s is attached to the release twice" % name)
            continue
        out[name] = asset
    return out


def check_release(assets_path, sums_path, requires, problems, require_sig=False, closed=frozenset()):
    """The draft or published release, as GitHub reports it, against the checksums file."""
    assets = assets_of(read_named(assets_path), problems)
    if assets is None:
        return None
    listed = parse_sums(read_named(sums_path), sums_path, problems)
    if listed is None:
        return None
    check_requires(listed, requires, problems)
    want = dict(listed)
    check_closed(set(assets) | set(want), closed, problems)

    if SUMS not in assets:
        problems.append("%s is not attached to the release, and it is the release's own list of "
                        "its files" % SUMS)
    if require_sig and SIG not in assets:
        problems.append("%s is required of this release, and the release carries no signature "
                        "over %s" % (SIG, SUMS))

    for name, asset in sorted(assets.items()):
        state = asset.get("state")
        if state != "uploaded":
            problems.append("%s is attached to the release in state %s, and a file GitHub has "
                            "not finished with is not a released file"
                            % (name, json.dumps(state)))
        digest = asset.get("digest")
        if digest is None:
            problems.append("GitHub reports no sha256 for %s, so it cannot be checked" % name)
            continue
        m = GITHUB_SHA256.match(digest) if isinstance(digest, str) else None
        if m is None:
            problems.append("%s is attached with a digest that is not a GitHub sha256: %s"
                            % (name, json.dumps(digest)))
            continue
        if name in (SUMS, SIG):
            continue   # the manifest and its signature: checked as assets, and they list the rest
        got = m.group(1)
        if name not in want:
            problems.append("%s is attached to the release but %s does not list it" % (name, SUMS))
        elif got != want[name]:
            problems.append("%s is attached with sha256 %s, but %s lists %s"
                            % (name, got, SUMS, want[name]))

    for name, _digest in listed:
        if name not in assets:
            problems.append("%s is listed in %s but is not attached to the release" % (name, SUMS))
    return len(listed)


def main(argv):
    mode, directory, assets_path, sums_path, requires = None, None, None, None, []
    require_sig, root = False, ROOT_DEFAULT
    args = list(argv[1:])
    while args:
        a = args.pop(0)
        if a in ("--help", "-h"):
            sys.stdout.write(USAGE)
            return 0
        elif a == "--require-sig":
            require_sig = True
        elif a == "--root":
            if not args:
                sys.stderr.write(USAGE)
                return 2
            root = args.pop(0)
        elif a == "--dist":
            if mode or not args:
                sys.stderr.write(USAGE)
                return 2
            mode, directory = "dist", args.pop(0)
        elif a == "--release":
            if mode or not args:
                sys.stderr.write(USAGE)
                return 2
            mode, assets_path = "release", args.pop(0)
        elif a == "--sums":
            if not args:
                sys.stderr.write(USAGE)
                return 2
            sums_path = args.pop(0)
        elif a == "--require":
            if not args:
                sys.stderr.write(USAGE)
                return 2
            requires.append(args.pop(0))
        else:
            sys.stderr.write("%s: unknown argument %s\n" % (PROG, a))
            sys.stderr.write(USAGE)
            return 2

    if mode is None or (mode == "dist" and sums_path is not None) or \
            (mode == "release" and sums_path is None):
        # Both modes at once, and --release without --sums, are the same mistake: the checker
        # cannot say which of a release's two halves it looked at.
        sys.stderr.write(USAGE)
        return 2

    problems = []
    try:
        closed = closed_files(root)
        if mode == "dist":
            count = check_dist(directory, requires, problems, require_sig, closed)
        else:
            count = check_release(assets_path, sums_path, requires, problems, require_sig, closed)
    except UsageExit:
        return 2

    if problems:
        for problem in problems:
            sys.stdout.write("::error::%s\n" % problem)
        return 1
    sys.stdout.write("release assets: %d files, each listed in %s with its digest, "
                     "and every listed file present\n" % (count, SUMS))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
