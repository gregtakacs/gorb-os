#!/usr/bin/env python3
"""vendor_app.py — pin a built .orbapp on the shelf without its source (vendored shelf apps).

    python3 tools/vendor_app.py --fetch <slug>-vX.Y.Z [--commit SHA] [--mirror SRC] [--root DIR]
    python3 tools/vendor_app.py --fetch-pinned [--mirror SRC] [--dest-root DIR] [--root DIR]
    python3 tools/vendor_app.py PATH.orbapp --commit SHA [--release TAG] [--notices PATH]
                                [--theme PATH.orbtheme ...] [--licence TEXT] [--strip-signature] [--root DIR]
    python3 tools/vendor_app.py --theme PATH.orbtheme [--root DIR]

For an app whose source is not in this tree — the gallery, built in gregtakacs/orb-apps under a
licence that is not this repo's MIT (docs/specs/vendored-shelf-design.md). Since the release flow
(docs/specs/release-flow-design.md §3, §4) the repository commits no built binary: it commits the
PIN, a format 2 row of tools/orb-manager/apps/vendored.json (and of themes/vendored.json for the
app's default theme), and the bytes live in the PRIVATE gregtakacs/orb-apps release as
`<slug>-<ver>.orbapp`, `<slug>-<ver>-scope.orbtheme` and `<slug>-<ver>-NOTICES.txt`: the release
`<slug>-<ver>` carries them under their own names, which is what a row's `mirror` name stands for.

--fetch <slug>-vX.Y.Z downloads that release's app (and its theme and notices, when the mirror has
them) and pins it: every check below, then both manifests' rows are written and the files land in
the gitignored embed paths (tools/orb-manager/apps/, themes/), so `make check-apps` runs at once. No
tracked file but the two manifests is written. The mirror cannot say which orb-apps commit the tag
names, so --commit says it (the vendor run's job summary prints the pin row); a re-fetch of the
release a row already pins keeps that row's commit.

--fetch-pinned is what `make embeds` and the release's `shelf` job run: for every row of both
manifests, the bytes the row pins are downloaded, its sha256 held to the row's (the hash of the
unsigned build; a mismatch is refused in words before anything is written), every vendored check
run, and the file written into the embed path (or under --dest-root DIR). The NOTICES file, when a
row pins one, is fetched and held to its sha256 too; it is not embedded. Under ORB_CLOSED=absent
this reads nothing, writes nothing and contacts no host: one line says the build carries only the
open apps (docs/specs/v1916-shelf-design.md §4).

By default the closed builds are read from the private gregtakacs/orb-apps release through GitHub's
release API, with a read-only token: ORB_APPS_READ, else GH_TOKEN, else `gh auth token` (so a
developer who is logged in needs no setup). The token is only ever an unredirected Authorization
header, never printed, logged or written. ORB_APPS_API points at the API for the tests and refuses
anything but api.github.com and a loopback http URL.

--mirror SRC (or ORB_VENDOR_MIRROR in the environment) reads the pinned bytes from an https base URL
or a local directory holding the assets under their mirror names instead: tests, `make_embeds.py`
reading gorb-os's own public releases, and any build that wants a directory; the default, with
neither given, is the private release. Integrity rests on the sha256 in the committed pin, never on
where the bytes came from.

The PATH form pins a local build (what vendor.yml runs in a scratch --root before it mirrors the
files): the slug, stamp, os_min and editor modules are read out of the container itself, release
is `<slug>-<version>` (--release, when given, must say the same: a tag that names another build is
refused), and --notices PATH pins that release's NOTICES file. --licence defaults to
"proprietary, free to use with gorb-os".

It refuses, writing nothing:
  * a slug that is an app of this tree (apps/<slug>/), shelf or not: one slug, one app;
  * a signed input — the shelf holds the UNSIGNED build and the release signs it. With
    --strip-signature a well-formed trailer is dropped and the body pinned; a damaged one is
    refused either way;
  * a container tools/orbapp.py or the SDK's page rules refuse;
  * new bytes under a version that is not higher than the row they replace (ruling 39);
  * (fetching) a download whose sha256 is not the pin's, and a mirror that lacks a pinned name.
Re-pinning the same bytes only rewrites the row's commit, notices and licence.

--theme (repeatable) pins a vendored app's built default theme with it, in the same run
(docs/specs/apps-split-design.md §3): the file keeps its name in tools/orb-manager/themes/ and
gets its row in themes/vendored.json (app and app_version read out of its design, release and
mirror derived from them, sha256 computed here; `source` is the app row's, or the old row's when
the bytes did not move). A theme replaces the app's earlier default, whose file is removed. Without
an app path it re-pins a theme alone. Either way it refuses a theme whose design does not name the
vendored app's version (made with another editor), a theme for an app that is not vendored or that
is a source app here, and a file the tree's theme reader refuses.

Every refusal comes before anything is written, and the whole shelf (vendored apps and vendored
themes) is judged before exit 0. It never commits: review the diff and commit both manifests.
Exit 0 ok, 1 refused, 2 usage.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vendored_apps as va          # noqa: E402

MIRROR_ENV = "ORB_VENDOR_MIRROR"
TAG_RE = re.compile(r"^([a-z][a-z0-9_]*)-(v[0-9]+\.[0-9]+\.[0-9]+)$")
FETCH_TIMEOUT_S = 120
FETCH_MAX = 64 << 20                # no shelf file is near this; a runaway answer stops here


def _vkey(v):
    return tuple(int(x) for x in v[1:].split("."))


# ---- the mirror --------------------------------------------------------------------------------

class Mirror:
    """Where the pinned bytes are read from: an https base URL or a local directory. get(name)
    answers the asset's bytes, or None when the mirror has no such name; any other failure is a
    VendorError naming the URL. Names are only ever a row's validated mirror names."""

    def __init__(self, src):
        src = (src or "").strip()
        if src.startswith("https://"):
            self.base, self.dir = src if src.endswith("/") else src + "/", None
        elif "://" in src:
            raise va.VendorError("the mirror %r is neither an https base URL nor a local directory" % src)
        elif os.path.isdir(src):
            self.base, self.dir = None, os.path.abspath(src)
        else:
            raise va.VendorError("the mirror %r is not a directory (and not an https base URL)" % src)

    def __str__(self):
        return self.base or self.dir

    def get(self, name):
        if self.dir is not None:
            p = os.path.join(self.dir, name)
            if not os.path.isfile(p):
                return None
            with open(p, "rb") as f:
                return f.read(FETCH_MAX + 1)[:FETCH_MAX + 1]
        url = self.base + name
        req = urllib.request.Request(url, headers={"User-Agent": "gorb-os-vendor-app"})
        try:
            with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as r:
                data = r.read(FETCH_MAX + 1)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise va.VendorError("fetching %s: HTTP %d %s" % (url, e.code, e.reason))
        except (urllib.error.URLError, OSError) as e:
            raise va.VendorError("fetching %s: %s" % (url, getattr(e, "reason", e)))
        if len(data) > FETCH_MAX:
            raise va.VendorError("%s is larger than %d bytes, which no shelf file is" % (url, FETCH_MAX))
        return data


# ---- the private source -------------------------------------------------------------------------
#
# The closed builds are not on any public mirror: since v1.9.6 they are read from the PRIVATE
# gregtakacs/orb-apps release (docs/specs/v1916-shelf-design.md §4), the same repository that builds
# them, where a release `<slug>-<ver>` carries `<slug>.orbapp`, `<slug>-scope.orbtheme` and
# `<slug>-NOTICES.txt`. Reading that release needs a token, so this source is chosen by the
# environment rather than by a URL default, and it says so in words when nothing reads it. The
# mirror name a row pins stays `<slug>-<ver>.orbapp` and friends: the release's own asset name is
# derived from it, and the pin's sha256 still decides whether the bytes are the ones.

API_ENV = "ORB_APPS_API"
API_DEFAULT = "https://api.github.com"
API_REPO = "gregtakacs/orb-apps"
API_VERSION = "2022-11-28"
API_TOKEN_TIMEOUT_S = 15            # `gh auth token`, which should answer at once
NO_TOKEN = ("the closed builds are read from the private %s release and no token reads it: set "
            "ORB_APPS_READ, or log in with gh (gh auth login), or point ORB_VENDOR_MIRROR at a "
            "directory holding them, or set ORB_CLOSED=absent to build without them" % API_REPO)


def api_base():
    """The release API's base: ORB_APPS_API, or GitHub's. Only the real one or a loopback test
    server is accepted: a read token travels in every request, so where it goes is not free text."""
    base = (os.environ.get(API_ENV) or API_DEFAULT).strip().rstrip("/")
    try:
        url = urllib.parse.urlsplit(base)
    except ValueError:
        url = None
    # A base is a scheme, a host and a port, and nothing else: a path on it would move the release
    # lookup somewhere the words above do not describe, and the token would go there anyway.
    if url is not None and url.path not in ("", "/"):
        url = None
    loopback = (url is not None and url.scheme == "http" and url.port is not None
                and url.hostname in ("127.0.0.1", "localhost", "::1"))
    real = (url is not None and url.scheme == "https" and url.netloc == "api.github.com")
    if not ((real or loopback) and not url.query and not url.fragment):
        raise va.VendorError("%s must be https://api.github.com (or a loopback test server); "
                             "the read token is sent there" % API_ENV)
    return base


def read_token():
    """The orb-apps read token: ORB_APPS_READ, then GH_TOKEN, then `gh auth token` (a developer's
    own login). "" for none. A token is never echoed: no message, log or file this tool writes
    carries it, and none of them is reached on an exception path either."""
    for name in ("ORB_APPS_READ", "GH_TOKEN"):
        token = (os.environ.get(name) or "").strip()
        if token:
            return token
    gh = shutil.which("gh")
    if gh:
        try:
            done = subprocess.run([gh, "auth", "token"], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, timeout=API_TOKEN_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError):
            return ""               # a gh that will not answer: as good as no gh
        if done.returncode == 0:
            return done.stdout.decode("utf-8", "replace").strip()
    return ""


class OrbApps:
    """The closed builds, read from the private gregtakacs/orb-apps release through GitHub's
    release API. `get(name)` takes a row's mirror name, looks up the release that name pins (once
    per release per process) and downloads the asset it is stored as there. The same answer shape
    as `Mirror`, so `fetch` and `fetch_pinned` use either without knowing which: the bytes, or None
    when the release exists and has no such asset.

    The token is attached with `add_unredirected_header`, so a 302 (which is how every GitHub
    asset download starts, to a host the release does not control) carries the download and not
    the token.
    """

    def __init__(self):
        self.base = api_base()
        self._release = {}          # tag -> {asset name: url}, or None for no such release

    def __str__(self):
        return "the private %s release" % API_REPO

    @staticmethod
    def asset_of(name):
        """(release tag, asset name) a mirror name stands for: `radar-v1.9.6-scope.orbtheme` is
        release `radar-v1.9.6`'s asset `radar-scope.orbtheme`. Any other name is a VendorError."""
        m = re.match(r"^([a-z][a-z0-9_]*)-(v\d+\.\d+\.\d+)(\.orbapp|-scope\.orbtheme|-NOTICES\.txt)$",
                     name)
        if not m:
            raise va.VendorError("%r is not a closed-app asset name (a manifest's mirror name)" % name)
        slug, ver, tail = m.groups()
        return (slug + "-" + ver, slug + ".orbapp") if tail == ".orbapp" else (slug + "-" + ver, slug + tail)

    def get(self, name):
        release, asset = self.asset_of(name)
        assets = self.assets(release)
        if assets is None or asset not in assets:
            return None
        return self.download(assets[asset], name, release)

    def same_host(self, url):
        """Whether an asset URL the release API listed is on the host the token was given. GitHub's
        own asset URLs are (they are `/repos/.../assets/<id>` on api.github.com); anything else is a
        listing that would take the read token somewhere else, and the answer is a refusal."""
        want, got = urllib.parse.urlsplit(self.base), urllib.parse.urlsplit(url or "")
        return (got.scheme, got.netloc) == (want.scheme, want.netloc)

    def request(self, path, accept, token=True):
        """One request: the versioned headers, and the token where a redirect cannot take it."""
        req = urllib.request.Request(self.base + path if path.startswith("/") else path,
                                     headers={"Accept": accept,
                                              "X-GitHub-Api-Version": API_VERSION,
                                              "User-Agent": "gorb-os-vendor-app"})
        if token:
            secret = read_token()
            if not secret:
                raise va.VendorError(NO_TOKEN)
            req.add_unredirected_header("Authorization", "Bearer " + secret)
        return req

    def answer(self, req, release, missing_ok=False):
        """(status, body) for a request, with the refusal words for every answer that is neither an
        ok nor, when `missing_ok` says a 404 is an answer rather than a failure, a 404. No token,
        and no repository name beyond the release's own, in any of them."""
        try:
            with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as r:
                return r.status, r.read(FETCH_MAX + 1)
        except urllib.error.HTTPError as e:
            if e.code == 404 and missing_ok:
                return 404, b""
            if e.code == 401:
                raise va.VendorError("the orb-apps read token was refused (HTTP 401): it has expired "
                                     "or was revoked (RELEASING.md, \"The orb-apps read token\")")
            if e.code == 403:
                raise va.VendorError("the orb-apps read token may not read %s (HTTP 403: missing "
                                     "Contents: read, or the API rate limit)" % API_REPO)
            if e.code == 404:
                raise va.VendorError("%s has no release %s, or the token was not given that "
                                     "repository (HTTP 404)" % (API_REPO, release))
            raise va.VendorError("GitHub answered HTTP %d for %s release %s"
                                 % (e.code, API_REPO, release))
        except (urllib.error.URLError, OSError) as e:
            raise va.VendorError("reading %s release %s: %s"
                                 % (API_REPO, release, getattr(e, "reason", e)))

    def assets(self, release):
        """The release's assets as {name: url}, read once per release per process; None when there
        is no such release, which is also what a token without access to this repository sees."""
        if release not in self._release:
            status, body = self.answer(self.request("/repos/%s/releases/tags/%s" % (API_REPO, release),
                                                    "application/json"), release)
            self._release[release] = None if status != 200 else self.assets_of(body, release)
        return self._release[release]

    @staticmethod
    def assets_of(body, release):
        """The {name: url} of an asset-listing answer: the one part of the release object that says
        where the pinned bytes are."""
        try:
            doc = json.loads(body.decode("utf-8"))
            out = {a["name"]: a["url"] for a in doc["assets"]}
        except (ValueError, KeyError, TypeError, UnicodeDecodeError, AttributeError):
            raise va.VendorError("%s release %s: the API answered something that is not a release's "
                                 "asset list" % (API_REPO, release))
        if not out:
            raise va.VendorError("%s release %s lists no assets at all" % (API_REPO, release))
        return out

    def download(self, url, name, release):
        """An asset's bytes, following the redirect GitHub answers with. A 404 here is the listing
        having gone stale under us: the answer is that the source lacks the name."""
        if not self.same_host(url):
            raise va.VendorError("%s release %s lists an asset at a URL that is not on %s: the read "
                                 "token does not go there"
                                 % (API_REPO, release, urllib.parse.urlsplit(self.base).netloc))
        status, data = self.answer(self.request(url, "application/octet-stream"), release,
                                   missing_ok=True)
        if status == 404:
            return None
        if len(data) > FETCH_MAX:
            raise va.VendorError("%s is larger than %d bytes, which no shelf file is" % (name, FETCH_MAX))
        return data


def mirror_from(arg):
    """--mirror, else ORB_VENDOR_MIRROR, else the private orb-apps release."""
    src = (arg or os.environ.get(MIRROR_ENV) or "").strip()
    return Mirror(src) if src else OrbApps()


# ---- one local build -------------------------------------------------------------------------

def strip_trailer(data, name):
    """The body under a well-formed signature trailer, by orbsign's own parser."""
    try:
        import orbsign                  # its crypto imports are only needed here
    except ImportError as e:
        raise va.VendorError("--strip-signature reads the trailer with tools/orbsign.py, which "
                             "needs the cryptography package (%s)" % e)
    try:
        body_len, _recs = orbsign.parse_app_trailer(data)
    except orbsign.Verdict as v:
        raise va.VendorError("%s: the signature trailer is %s (%s); vendor an unsigned build"
                             % (name, v.word, v.why))
    return data[:body_len]


def plan_app(root, path, release, commit, notices, licence, strip):
    """(row, bytes, what will happen) for one app, writing nothing. `notices` is the NOTICES
    file's bytes or None. VendorError for every refusal."""
    name = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    if va.has_trailer(data):
        if not strip:
            raise va.VendorError("%s is signed: the shelf holds the UNSIGNED build, and the release "
                                 "signs every shelf app itself. Vendor the unsigned build, or pass "
                                 "--strip-signature to drop this trailer" % name)
        data = strip_trailer(data, name)
    info = va.inspect(data, name)
    slug = info["slug"]
    if slug in va.tree_slugs(root):
        raise va.VendorError("%s is the slug of apps/%s/ in this tree: a source-built app is "
                             "never vendored, and two apps cannot share a slug" % (slug, slug))
    shelf = os.path.join(root, va.SHELF_REL)
    if not os.path.isdir(shelf):
        raise va.VendorError("%s has no %s: --root must be a gorb-os checkout" % (root, va.SHELF_REL))
    tag = va.release_of(slug, info["version"])
    if release and release != tag:
        raise va.VendorError("the release %s names another build: %s is %s %s, whose orb-apps tag is %s"
                             % (release, name, slug, info["version"], tag))
    if not isinstance(commit, str) or not va.COMMIT_RE.match(commit):
        raise va.VendorError("--commit wants the full 40-hex orb-apps commit %s names, not %r" % (tag, commit))
    if not licence.strip():
        raise va.VendorError("--licence is empty: say under what licence the build ships")
    rows = va.load(root)
    old = next((r for r in rows if r["slug"] == slug), None)
    row = {"slug": slug, "version": info["version"], "sha256": va.sha256_hex(data),
           "release": tag, "commit": commit, "mirror": va.mirror_app(slug, info["version"]),
           "notices": None if notices is None else {"mirror": va.mirror_notices(slug, info["version"]),
                                                    "sha256": va.sha256_hex(notices)},
           "editor_modules": va.editor_modules(data), "licence": licence, "os_min": info["os_min"]}
    if old is not None and old["sha256"] != row["sha256"] and \
            _vkey(row["version"]) <= _vkey(old["version"]):
        raise va.VendorError("%s %s is new bytes under a version that is not higher than the "
                             "vendored %s: raise the app's version and rebuild it"
                             % (slug, row["version"], old["version"]))
    va.check_row(row, data, name)                  # the embed-path check, before the write
    what = ("added" if old is None else
            "row updated (same bytes)" if old["sha256"] == row["sha256"] else
            "replaced %s" % old["version"])
    return row, data, what


def source_defaults():
    """rebake_shelf.DEFAULTS: the source apps' defaults, which are never vendored."""
    import rebake_shelf                 # noqa: E402  (its browser tools load, nothing runs)
    return rebake_shelf.DEFAULTS


def plan_theme(root, path, app_rows, theme_rows, defaults):
    """(row, bytes, what will happen, the file it replaces or None) for one theme, writing
    nothing. `app_rows` are apps/vendored.json's rows as they will be after this run."""
    fname = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    if not va.THEME_FILE_RE.match(fname):
        raise va.VendorError("%s is not a shelf theme's name (like weather-scope.orbtheme): the file "
                             "keeps its name on the shelf, so rename it first" % fname)
    _slug, app, made = va.inspect_theme(data, fname)
    if not app:
        raise va.VendorError("%s's design names no app" % fname)
    if app in va.tree_slugs(root) or app in defaults:
        raise va.VendorError("%s themes %s, a source app of this tree: its default is baked here "
                             "(tools/rebake_shelf.py), never vendored" % (fname, app))
    if fname in va.default_files(defaults):
        raise va.VendorError("%s is a source app's default: one file, one home" % fname)
    if not os.path.isdir(os.path.join(root, va.THEMES_REL)):
        raise va.VendorError("%s has no %s: --root must be a gorb-os checkout" % (root, va.THEMES_REL))
    other = next((r for r in theme_rows if r["file"] == fname and r["app"] != app), None)
    if other is not None:
        raise va.VendorError("%s is already %s's vendored default: one file, one app" % (fname, other["app"]))
    if not made or not va.VERSION_RE.match(made):
        raise va.VendorError("%s's design names no release of %s (appVersion %r)" % (fname, app, made))
    a = next((r for r in app_rows if r["slug"] == app), None)
    if a is None:
        raise va.VendorError("%s themes %s, which has no row in apps/vendored.json: a vendored default "
                             "themes a vendored app" % (fname, app))
    old = next((r for r in theme_rows if r["app"] == app), None)
    sha = va.sha256_hex(data)
    row = {"file": fname, "app": app, "app_version": made, "sha256": sha,
           "release": va.release_of(app, made), "mirror": va.mirror_theme(app, made),
           # provenance: the old row's own words while the bytes are the same, else the app's pin
           "source": old["source"] if old is not None and old["sha256"] == sha else va.source_of(a),
           "licence": old["licence"] if old is not None else va.THEME_LICENCE_DEFAULT}
    va.check_theme_row(row, data, fname, app_rows)  # sha, slug, design, version vs the app row
    gone = old["file"] if old is not None and old["file"] != fname else None
    what = ("added" if old is None else
            "row updated (same bytes)" if old["sha256"] == row["sha256"] and not gone else
            "replaced %s (%s)" % (old["file"], old["app_version"]))
    return row, data, what, gone


def _write(dest, data, mode="wb"):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".vendor-tmp"
    with open(tmp, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        f.write(data)
    os.replace(tmp, dest)


def vendor(root, path, release, commit, notices, licence, strip, themes=()):
    """Pins an app (path, or None) and its themes. Returns (app row or None, what happened,
    [(theme row, what happened)]). VendorError for every refusal, before anything is written."""
    rows = va.load(root)
    trows = va.load_themes(root)
    app = None
    if path is not None:
        app = plan_app(root, path, release, commit, notices, licence, strip)
        rows = [r for r in rows if r["slug"] != app[0]["slug"]] + [app[0]]
    planned = []
    if themes:
        defaults = source_defaults()
        for t in themes:
            row, data, what, gone = plan_theme(root, t, rows, trows, defaults)
            if any(p[0]["app"] == row["app"] or p[0]["file"] == row["file"] for p in planned):
                raise va.VendorError("--theme names two defaults for %s, and the shelf has one per app"
                                     % row["app"])
            planned.append((row, data, what, gone))
    if app is not None:
        kept = next((t for t in trows if t["app"] == app[0]["slug"]), None)
        if kept is not None and kept["app_version"] != app[0]["version"] and \
                not any(p[0]["app"] == kept["app"] for p in planned):
            raise va.VendorError("themes/vendored.json pins %s at %s %s, and this pins %s %s with no theme: "
                                 "a vendored default is pinned with its app (--theme)"
                                 % (kept["file"], kept["app"], kept["app_version"], app[0]["slug"], app[0]["version"]))
        _write(os.path.join(root, va.SHELF_REL, app[0]["slug"] + ".orbapp"), app[1])
        _write(os.path.join(root, va.MANIFEST_REL), va.render(rows), "w")
    for row, data, _what, gone in planned:
        _write(os.path.join(root, va.THEMES_REL, row["file"]), data)
        if gone and os.path.exists(os.path.join(root, va.THEMES_REL, gone)):
            os.remove(os.path.join(root, va.THEMES_REL, gone))
        trows = [r for r in trows if r["app"] != row["app"]] + [row]
    if planned:
        _write(os.path.join(root, va.THEMES_MANIFEST_REL), va.render_themes(trows), "w")
    return (app[0] if app else None, app[2] if app else None, [(p[0], p[2]) for p in planned])


# ---- from the mirror ---------------------------------------------------------------------------

def fetch(root, tag, commit, mirror, scratch):
    """--fetch: the release's files from the mirror into `scratch`, then pinned exactly as the
    PATH form pins a local build. Returns vendor()'s answer."""
    m = TAG_RE.match(tag or "")
    if not m:
        raise va.VendorError("%r is not an orb-apps release tag like radar-v1.9.6" % tag)
    slug, ver = m.groups()
    old = next((r for r in va.load(root) if r["slug"] == slug), None)
    if not commit:
        if old is None or old["release"] != tag:
            raise va.VendorError("say which orb-apps commit %s names (--commit SHA: the vendor run's job "
                                 "summary prints the pin row); the mirror cannot know it" % tag)
        commit = old["commit"]
    data = mirror.get(va.mirror_app(slug, ver))
    if data is None:
        raise va.VendorError("the closed-app source lacks %s (%s): publish that release first "
                             "(Actions -> vendor)"
                             % (va.mirror_app(slug, ver), mirror))
    app_path = os.path.join(scratch, va.mirror_app(slug, ver))
    with open(app_path, "wb") as f:
        f.write(data)
    themes = []
    tdata = mirror.get(va.mirror_theme(slug, ver))
    if tdata is not None:
        trow = next((t for t in va.load_themes(root) if t["app"] == slug), None)
        tpath = os.path.join(scratch, trow["file"] if trow else "%s-scope.orbtheme" % slug)
        with open(tpath, "wb") as f:
            f.write(tdata)
        themes.append(tpath)
    notices = mirror.get(va.mirror_notices(slug, ver))
    licence = old["licence"] if old is not None else va.LICENCE_DEFAULT
    return vendor(root, app_path, tag, commit, notices, licence, False, themes), notices is not None


def fetch_pinned(root, mirror, dest):
    """--fetch-pinned: every row's bytes from the closed-app source, each held to its pin and
    checked, then written under `dest`. Returns the lines to print; VendorError (every refusal, one
    per line) before anything is written. Under ORB_CLOSED=absent it reads nothing, writes nothing
    and contacts no host: the answer is the one line that says so."""
    if va.closed_absent():
        return [va.CLOSED_ABSENT_LINE]
    rows, trows = va.load(root), va.load_themes(root)
    in_tree = va.tree_slugs(root)
    defaults = source_defaults() if trows else {}
    errs, writes = [], []

    def held(name, want):
        data = mirror.get(name)
        if data is None:
            errs.append("the closed-app source lacks %s (%s)" % (name, mirror))
            return None
        got = va.sha256_hex(data)
        if got != want:
            errs.append("%s: sha256 %s is not the pin's %s" % (name, got, want))
            return None
        return data

    for r in rows:
        if r["slug"] in in_tree:
            errs.append("vendored.json pins %s, which is also apps/%s/ in this tree: one slug, one app"
                        % (r["slug"], r["slug"]))
            continue
        data = held(r["mirror"], r["sha256"])
        if data is None:
            continue
        try:
            va.check_row(r, data, r["mirror"])
        except va.VendorError as e:
            errs.append(str(e))
            continue
        if r["notices"] is not None and held(r["notices"]["mirror"], r["notices"]["sha256"]) is None:
            continue
        writes.append((os.path.join(dest, va.SHELF_REL, r["slug"] + ".orbapp"), data,
                       "%s %s" % (r["slug"], r["version"])))
    for t in trows:
        if t["app"] in in_tree or t["app"] in defaults or t["file"] in defaults.values():
            errs.append("themes/vendored.json pins %s for %s, a source app of this tree: one slug, one home"
                        % (t["file"], t["app"]))
            continue
        data = held(t["mirror"], t["sha256"])
        if data is None:
            continue
        try:
            va.check_theme_row(t, data, t["mirror"], rows)
        except va.VendorError as e:
            errs.append(str(e))
            continue
        writes.append((os.path.join(dest, va.THEMES_REL, t["file"]), data,
                       "%s (%s %s)" % (t["file"], t["app"], t["app_version"])))
    if errs:
        raise va.VendorError("\n".join(errs))
    out = []
    for path, data, what in writes:
        _write(path, data)
        out.append("fetched %s -> %s" % (what, os.path.relpath(path, dest)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vendor_app.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("path", nargs="?", help="a built, unsigned .orbapp to pin (omit with --fetch, --fetch-pinned, "
                                            "or to pin --theme alone)")
    ap.add_argument("--fetch", metavar="SLUG-vX.Y.Z", help="fetch that orb-apps release from the mirror and pin it")
    ap.add_argument("--fetch-pinned", action="store_true",
                    help="every pinned row's bytes from the mirror into the embed paths, sha256 held")
    ap.add_argument("--mirror", metavar="SRC",
                    help="read the pinned bytes from an https base URL or a local directory "
                         "(default: $%s, else the private %s release)" % (MIRROR_ENV, API_REPO))
    ap.add_argument("--dest-root", metavar="DIR", help="with --fetch-pinned: write under DIR instead of --root")
    ap.add_argument("--commit", help="the full orb-apps commit the release tag names")
    ap.add_argument("--release", help="the orb-apps tag of PATH (must be <slug>-<its version>)")
    ap.add_argument("--notices", metavar="PATH", help="the release's NOTICES file, pinned with PATH")
    ap.add_argument("--licence", default=va.LICENCE_DEFAULT, help="the licence the app ships under (default: %(default)s)")
    ap.add_argument("--theme", action="append", default=[], metavar="PATH.orbtheme",
                    help="a built default theme of the vendored app, pinned with it (repeatable)")
    ap.add_argument("--strip-signature", action="store_true", help="drop a well-formed signature trailer first")
    ap.add_argument("--this-app-only", action="store_true",
                    help="with --fetch: the closing shelf check fails only on this app's own rows; another "
                         "vendored app whose file is simply absent is noted (vendor.yml's fresh runner has none)")
    ap.add_argument("--root", default=os.path.abspath(os.path.join(HERE, os.pardir)),
                    help="the gorb-os checkout whose manifests are read and written (default: this one)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    modes = sum(bool(x) for x in (a.fetch, a.fetch_pinned, a.path or a.theme))
    if modes != 1:
        sys.stderr.write("vendor_app: name one of --fetch TAG, --fetch-pinned, a built .orbapp, or --theme "
                         "PATH.orbtheme alone\n")
        return 2
    if a.dest_root and not a.fetch_pinned:
        sys.stderr.write("vendor_app: --dest-root goes with --fetch-pinned\n")
        return 2
    if (a.fetch or a.fetch_pinned) and (a.release or a.notices or a.strip_signature):
        sys.stderr.write("vendor_app: --release, --notices and --strip-signature go with a built .orbapp\n")
        return 2
    if a.fetch_pinned and a.commit:
        sys.stderr.write("vendor_app: --fetch-pinned takes every commit from the pins; --commit goes with --fetch\n")
        return 2
    if (a.path or a.theme) and a.mirror:
        sys.stderr.write("vendor_app: --mirror goes with --fetch or --fetch-pinned\n")
        return 2
    try:
        if a.fetch_pinned:
            if va.closed_absent():
                print(va.CLOSED_ABSENT_LINE)
                return 0
            for line in fetch_pinned(root, mirror_from(a.mirror), os.path.abspath(a.dest_root or root)):
                print(line)
            print("vendored shelf: every pin fetched and held to its sha256")
            return 0
        notices_seen = None
        if a.fetch:
            with tempfile.TemporaryDirectory(prefix="vendor-fetch-") as scratch:
                (row, what, themed), notices_seen = fetch(root, a.fetch, a.commit, mirror_from(a.mirror), scratch)
        else:
            for p in ([a.path] if a.path else []) + a.theme + ([a.notices] if a.notices else []):
                if not os.path.isfile(p):
                    sys.stderr.write("vendor_app: %s is not a file\n" % p)
                    return 2
            if a.notices and not a.path:
                sys.stderr.write("vendor_app: --notices goes with a built .orbapp\n")
                return 2
            notices = open(a.notices, "rb").read() if a.notices else None
            row, what, themed = vendor(root, a.path, a.release, a.commit, notices, a.licence.strip(),
                                       a.strip_signature, a.theme)
    except va.VendorError as e:
        for line in str(e).split("\n"):
            sys.stderr.write("refused: %s\n" % line)
        return 1
    if row is not None:
        print("pinned %s %s (%s): %s at %s, sha256 %s, os_min %s, editor modules %s, notices %s"
              % (row["slug"], row["version"], what, row["release"], row["commit"][:12], row["sha256"],
                 row["os_min"], ", ".join(row["editor_modules"]) or "none",
                 row["notices"]["mirror"] if row["notices"] else "none"))
    if notices_seen is False:
        print("note: the mirror has no %s, so the row pins no notices"
              % va.mirror_notices(row["slug"], row["version"]))
    for t, twhat in themed:
        print("pinned theme %s for %s %s (%s): %s/%s, sha256 %s"
              % (t["file"], t["app"], t["app_version"], twhat, va.THEMES_REL, t["file"], t["sha256"]))
    # the whole shelf as make check-apps will judge it; every in-tree slug counts as built here,
    # and make_factory_apps.py --check is the gate that holds those to their sources
    bad = va.verify(root, va.tree_slugs(root)) + va.verify_themes(root, source_defaults())
    if a.this_app_only and row is not None:
        # vendor.yml mirrors one app on a runner that holds no other closed app's file: those rows'
        # absence is not this run's business (CI's `make embeds` fetches every pin and checks the whole
        # shelf). Anything else, and anything naming this app, still fails.
        mine = row["slug"]
        absent = [b for b in bad if "is missing" in b and mine not in b]
        bad = [b for b in bad if b not in absent]
        for b in absent:
            print("note (not this app): %s" % b)
    for b in bad:
        sys.stderr.write("the shelf still fails: %s\n" % b)
    if bad:
        return 1
    named = ([va.MANIFEST_REL] if row is not None else []) + ([va.THEMES_MANIFEST_REL] if themed else [])
    print("next: make check-apps check-hub, then commit %s (the files themselves are build outputs)"
          % " and ".join(named))
    return 0


if __name__ == "__main__":
    sys.exit(main())
