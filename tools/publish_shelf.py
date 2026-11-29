#!/usr/bin/env python3
"""publish_shelf.py — a release posts its raised shelf apps to the site (SH1, rulings 45 and 57).

    publish_shelf.py --site HOST --tag TAG [--shelf DIR] [--root DIR] [--dry-run]

The shelf apps are ordinary apps on the site now (ruling 45), owned by the owner's developer
account, and one developer token publishes every app that account owns (ruling 57) — so this
repo, which holds them all, needs one secret. On a release tag this tool is what the `apps`
job of release.yml runs: it reads every `"shelf": true` app out of the tag's tree (never out
of the working tree: the release is the tag's bytes, not whatever the checkout holds), finds
the previous release among the tags the tag reaches, and posts to the site's CI door —
through `apps/sdk/orbsdk.py publish`, the same client an outside developer runs — each app
whose `apps/<slug>/version.txt` went up since that previous release. An app that did not move
is already on the site under that stamp; posting it again would be noise, so it is reported
unchanged and not sent. Everything the site answers comes back as one line per app.

Vendored rows (vendored.json) are never posted (orb-os-net ruling Q1, 2026-11-22; release-flow-
design §2.7): orb-apps is the one publisher of the closed apps, from its own release, so each row is
reported `not published: orb-apps publishes this` and counted apart.

The container bytes: --shelf DIR reads `<slug>.orbapp` from DIR — the release run's own
`signed-embeds` artifact, since the tree commits no shelf file any more (release-flow §4) — and
without it the tag's committed container is read with `git show` (every tag before the switch).

Every app is judged before anything is sent: a version.txt the release forgot to raise, a
container whose header still carries the old stamp (`run make apps`), a version that went
down, is a failure of the release, not of the site. And a refusal stops no other app — each
raised, checked app is attempted even after one is refused. A refused app exits 1, which
fails the job; the release itself is already drafted by then, so the release stands and the
publish takes a second push of the tag (the re-send answers `already published`, not a double).

With no ORB_SITE_TOKEN in the environment the tool asks for nothing, says so per app and with
one `::notice::` line, and exits 0: a fork, or a repo that never talks to a site, still
releases. --dry-run is the same without even needing the question: it lists what would go.
The token travels only in ORB_SITE_TOKEN, never in argv, and is never printed: every byte
captured from the child has the token replaced with *** before it can reach a log.
"""
import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

# Ruling 39's guard is the nearest neighbour: same containers, same stamps, same parse.
# Reuse its version reader rather than restating what vX.Y.Z means (it in turn loads
# make_factory_apps and the SDK; importing it is import-safe).
_ck = importlib.util.spec_from_file_location(
    "check_app_versions", os.path.join(HERE, "check_app_versions.py"))
check_app_versions = importlib.util.module_from_spec(_ck)
_ck.loader.exec_module(check_app_versions)
parse_version = check_app_versions.parse_version
vendored_apps = check_app_versions.vendored_apps

_oa = importlib.util.spec_from_file_location(
    "orbapp", os.path.join(HERE, "orbapp.py"))
orbapp = importlib.util.module_from_spec(_oa)
_oa.loader.exec_module(orbapp)

# A release tag, rebuild suffix included: unlike check_app_versions' reference, a -N tag is
# a release that published apps, so a bump measured from it is measured from real bytes.
RELEASE_TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-(\d+))?$")
SITE_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:[0-9]{1,5})?$")
SHELF_DIR = os.path.join("tools", "orb-manager", "apps")
SDK_PUBLISH_TIMEOUT = 300


def git_bytes(root, *args):
    """git output as bytes, or None when the command fails (an absent object says so)."""
    r = subprocess.run(["git", "-C", root] + list(args), capture_output=True)
    return None if r.returncode != 0 else r.stdout


def git_show(root, rev, rel):
    return git_bytes(root, "show", "%s:%s" % (rev, rel))


def git_text(root, *args):
    raw = git_bytes(root, *args)
    return None if raw is None else raw.decode("utf-8", "replace")


def shelf_apps(root, tag, shelf=None):
    """(slug, version, container bytes-or-None, vendored) for every shelf app in the tag's tree,
    by slug: each "shelf": true app of apps/, and each row of the tag's vendored.json
    (docs/specs/vendored-shelf-design.md), whose version is its row's. An in-tree app's bytes are
    `shelf`/<slug>.orbapp when a directory is given, else the tag's committed container."""
    out = []
    raw = git_bytes(root, "ls-tree", "--name-only", tag, "apps/") or b""
    for entry in raw.decode("utf-8", "replace").splitlines():
        if not entry.startswith("apps/") or entry.count("/") != 1:
            continue                              # apps/README.md; deeper paths live inside an app
        slug = entry[len("apps/"):]
        doc = git_show(root, tag, "apps/%s/app.json" % slug)
        if doc is None:
            continue
        try:
            m = json.loads(doc.decode("utf-8", "replace"))
        except ValueError:
            continue
        if not isinstance(m, dict) or m.get("shelf") is not True:
            continue
        ver = git_show(root, tag, "apps/%s/version.txt" % slug)
        ver = "absent" if ver is None else ver.decode("utf-8", "replace").strip()
        if shelf is not None:
            p = os.path.join(shelf, slug + ".orbapp")
            blob = open(p, "rb").read() if os.path.isfile(p) else None
        else:
            blob = git_show(root, tag, "%s/%s.orbapp" % (SHELF_DIR, slug))
        out.append((slug, ver, blob, False))
    raw = git_show(root, tag, vendored_apps.MANIFEST_GIT)
    if raw is not None:
        try:
            rows = vendored_apps.parse_manifest(raw.decode("utf-8", "replace"), formats=vendored_apps.READ_FORMATS)
        except vendored_apps.VendorError as e:
            # the tag's own manifest is broken: every row is unknown, so the release fails
            rows = [{"slug": "vendored.json", "version": "absent", "error": str(e)}]
        for r in rows:
            if "error" in r:
                out.append((r["slug"], r["version"], None, r["error"]))
                continue
            out.append((r["slug"], r["version"], None, True))      # never read: never posted
    return sorted(out, key=lambda t: t[0])


def previous_release(root, tag):
    """The greatest release tag merged into TAG — excluding TAG itself and every tag standing
    on TAG's own commit — or None. `--merged` keeps it honest about reachability: a newer tag
    on a side branch is not this release's history, and a second name on this very commit
    (an rc kept for the record) is not an earlier release either."""
    commit = (git_text(root, "rev-parse", "--verify", "--quiet", "%s^{commit}" % tag) or "").strip()
    names = (git_text(root, "tag", "--merged", tag) or "").split()
    best, best_key = None, None
    for name in names:
        m = RELEASE_TAG_RE.match(name)
        if not m or name == tag:
            continue
        at = (git_text(root, "rev-parse", "--verify", "--quiet", "%s^{commit}" % name) or "").strip()
        if not at or at == commit:
            continue
        key = (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4) or 0))
        if best_key is None or key > best_key:
            best, best_key = name, key
    return best


VENDORED = "not published: orb-apps publishes this"
SHELF_FROM = []                     # the --shelf directory, for the words (main sets it)


def shelf_where(tag):
    return SHELF_FROM[0] if SHELF_FROM else "%s at %s" % (SHELF_DIR, tag)


def stamped(hdr_v, ver):
    """The header stamp is version.txt plus the content hash (make_factory_apps' comment);
    agreement means the stamp's base is this app's version."""
    return hdr_v == ver or hdr_v.startswith(ver + "+")


def judge(root, tag, prev, slug, ver, blob, vendored=False):
    """The verdict for one app before any request: has its version gone up, and do its bytes
    answer to that promise? Returns (header, None) for a raised app or (None, outcome line).
    A vendored row is never posted (ruling Q1: orb-apps publishes it); a string in place of
    `vendored` is the tag's manifest refusing to parse, which fails the release."""
    if isinstance(vendored, str):
        return None, "failed: %s" % vendored
    if vendored:
        return None, VENDORED
    cur = parse_version(ver)
    if cur is None:
        return None, "failed: version.txt says %s, which is not vX.Y.Z" % ver
    if prev:
        at = git_show(root, prev, "apps/%s/version.txt" % slug)
        at = None if at is None else at.decode("utf-8", "replace").strip()
        prev_k = parse_version(at or "")
        if at is not None and prev_k is not None:
            if cur == prev_k:
                return None, "not published: %s unchanged since %s" % (ver, prev)
            if cur < prev_k:
                return None, "failed: %s is lower than %s at %s" % (ver, at, prev)
        # absent there, or stamped with something unparseable: nothing to measure against,
        # so the app counts as raised — the site keeps its own review either way.
    if blob is None:
        return None, "failed: no %s.orbapp in %s" % (slug, shelf_where(tag))
    try:
        hdr = orbapp.parse_header(blob)
    except ValueError as e:
        return None, "failed: %s.orbapp: %s" % (slug, e)
    if hdr["slug"] != slug or not stamped(hdr.get("version") or "", ver):
        return None, ("failed: the shelf container says %s %s, apps/%s/version.txt says %s: "
                      "run make apps" % (hdr["slug"], hdr.get("version") or "", slug, ver))
    return hdr, None


def publish_one(root, site, path):
    """One container through the SDK's CI-door client — the token rides in the inherited
    environment, never in argv. Returns (outcome phrase, every byte the child printed)."""
    cmd = [sys.executable, os.path.join(root, "apps", "sdk", "orbsdk.py"),
           "publish", "--site", site, path]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=SDK_PUBLISH_TIMEOUT)
        rc, out = r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return "refused: timed out", ""
    line = None
    for ln in out.splitlines():
        if ln.startswith("publish: "):
            line = ln[len("publish: "):].strip()
    if rc == 0 and line:
        for suffix, phrase in ((" -> pending", "pending review"), (" -> live", "live"),
                               (" -> skipped", "skipped by the site"),
                               (" -> already published", "already published")):
            if line.endswith(suffix):
                return phrase, out
        return "refused: " + line, out
    return "refused: " + (line if line else "no answer"), out


def esc(cell):
    return cell.replace("|", "\\|")


def write_summary(site, tag, prev, rows):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n### Shelf apps on %s\n\n" % site)
            f.write("Tag %s, against %s.\n\n" % (tag, prev or "no earlier release"))
            f.write("| App | Version | Outcome |\n| --- | --- | --- |\n")
            for slug, ver, outcome in rows:
                f.write("| %s | %s | %s |\n" % (esc(slug), esc(ver), esc(outcome)))
    except OSError:
        pass                                    # a summary is a courtesy; the run log is the record


def main(argv=None):
    ap = argparse.ArgumentParser(prog="publish_shelf.py",
                                 description="Publish a release's raised shelf apps to the site.")
    ap.add_argument("--site", required=True,
                    help="the Orb Studio site's host (or host:port), no scheme")
    ap.add_argument("--tag", required=True, help="the release tag to publish")
    ap.add_argument("--root", default=os.path.abspath(os.path.join(HERE, os.pardir)),
                    help="the repository to read (default: this checkout)")
    ap.add_argument("--shelf", metavar="DIR",
                    help="read each in-tree app's .orbapp from DIR (the run's signed embeds), not the tag's tree")
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would go; ask for no token, send no request")
    a = ap.parse_args(argv)

    root = os.path.abspath(a.root)
    if not SITE_RE.match(a.site):
        sys.stderr.write("publish_shelf: --site wants the Orb Studio site's host (or host:port), "
                         "no scheme, not %r\n" % a.site)
        return 2
    if (git_text(root, "rev-parse", "--verify", "--quiet", "%s^{commit}" % a.tag) or "").strip() == "":
        sys.stderr.write("publish_shelf: %s is not a commit in %s\n" % (a.tag, root))
        return 2

    if a.shelf is not None:
        if not os.path.isdir(a.shelf):
            sys.stderr.write("publish_shelf: --shelf %s is not a directory\n" % a.shelf)
            return 2
        SHELF_FROM[:] = [a.shelf]
    prev = previous_release(root, a.tag)
    token = os.environ.get("ORB_SITE_TOKEN") or ""
    no_token = not token and not a.dry_run

    # judge every app before a single request goes out: a bad stamp is this repo's
    # failure and must not hide behind a site's silence
    rows = []                                    # [slug, version, outcome], slug order
    raised = []                                  # (row index, slug, container bytes)
    for slug, ver, blob, vendored in shelf_apps(root, a.tag, a.shelf):
        hdr, verdict = judge(root, a.tag, prev, slug, ver, blob, vendored)
        if verdict:
            rows.append([slug, ver, verdict])
        else:
            rows.append([slug, ver, None])
            raised.append((len(rows) - 1, slug, blob))

    tmp = None
    for idx, slug, blob in raised:
        if a.dry_run:
            rows[idx][2] = "would publish to %s" % a.site
        elif no_token:
            rows[idx][2] = "not sent: ORB_SITE_TOKEN is not set"
        else:
            if tmp is None:
                tmp = tempfile.TemporaryDirectory(prefix="publish-shelf-")
            path = os.path.join(tmp.name, slug + ".orbapp")
            with open(path, "wb") as f:
                f.write(blob)
            outcome, _child = publish_one(root, a.site, path)
            if token:                            # orbsdk never prints it; this is the second
                outcome = outcome.replace(token, "***")   # line: a site sentence could quote it
            rows[idx][2] = outcome               # nothing else the child said is ever printed

    print("shelf apps for %s on %s, against %s" % (a.tag, a.site, prev or "no earlier release"))
    published = unchanged = failed = vendored = 0
    for slug, ver, outcome in rows:
        print("%s %s: %s" % (slug, ver, outcome))
        if outcome in ("live", "pending review", "skipped by the site", "already published"):
            published += 1
        elif outcome == VENDORED:
            vendored += 1
        elif outcome.startswith("not published: "):
            unchanged += 1
        elif outcome.startswith("failed: ") or outcome.startswith("refused: "):
            failed += 1
    print("shelf apps: %d published, %d unchanged, %d failed%s"
          % (published, unchanged, failed, ", %d vendored (orb-apps publishes them)" % vendored if vendored else ""))
    if no_token:
        print("::notice::ORB_SITE_TOKEN is not set, so no shelf app was published to %s "
              "(RELEASING.md)" % a.site)
    write_summary(a.site, a.tag, prev, rows)
    if tmp is not None:
        tmp.cleanup()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
