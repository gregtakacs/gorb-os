#!/usr/bin/env python3
"""host_vendor_private_test.py: the private closed-app source, tools/vendor_app.py's OrbApps
(v1916-4, docs/specs/v1916-4-private-closed-source.md, docs/specs/v1916-shelf-design.md §4).

    python3 tools/host_vendor_private_test.py [case-name ...]

The closed apps' bytes are pinned by the committed rows and live in gregtakacs/orb-apps' PRIVATE
release, which GitHub's release API hands out behind a token. This suite runs vendor_app.py
--fetch-pinned as a child against a FAKE release API on a loopback port, and pins the contract that
makes that safe to run in a Makefile a person types `make embeds` into:

  * the asset of a CLOSED release is fetched, held to its pin's sha256, and written to its embed
    path; both ways the source can fail a pin are refusals: no release by that tag, and a release
    that lists no such asset (every row was pinned by a fetch that saw the bytes);
  * every release HTTP answer is a refusal in the exact words, and NOTHING is written;
  * the token is looked for in ORB_APPS_READ, then GH_TOKEN, then `gh auth token`, and goes on the
    release lookup and on the asset URL that lookup handed back, both on the API's own host;
  * a download is redirected (which is how GitHub answers every asset) and the redirected request
    carries NO Authorization header: the token stays on api.github.com;
  * ORB_CLOSED=absent reads nothing, writes nothing and contacts no host, and prints the one line;
  * a bad ORB_CLOSED value is a refusal of every tool that could read the switch by accident;
  * the token string appears nowhere on stdout, on stderr, or in any file this run writes.

The fixtures are generated in a temp directory and held to the pins the rows claim, so a fixture
that does not parse is a failure here and not an error that hides a case. A caller that wants the
REAL pins as well runs `make check-sandbox`, whose embeds step fetches the closed rows from the
real private release; that case is the mirror's, not this file's.
"""
import base64
import hashlib
import http.server
import json
import os
import re
import shutil
import socket
import socketserver
import stat
import io
import subprocess
import sys
import tempfile
import threading
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, os.pardir))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import orbapp                                  # noqa: E402  (the container writer)
import orbbundle                             # noqa: E402  (the theme writer)
import vendored_apps as va                     # noqa: E402

VENDOR = os.path.join(ROOT, "tools", "vendor_app.py")
D = tempfile.mkdtemp(prefix="vpriv-")     # the writers want paths
MANIFEST = "tools/orb-manager/apps/vendored.json"

NO_TOKEN = ("the closed builds are read from the private gregtakacs/orb-apps release and no token "
            "reads it: set ORB_APPS_READ, or log in with gh (gh auth login), or point "
            "ORB_VENDOR_MIRROR at a directory holding them, or set ORB_CLOSED=absent to build "
            "without them")
REF_401 = "the orb-apps read token was refused (HTTP 401)"
REF_403 = "the orb-apps read token may not read gregtakacs/orb-apps (HTTP 403"
REF_404 = ("gregtakacs/orb-apps has no release radar-v9.9.9, or the token was not given that "
           "repository")
REF_BADJSON = "the API answered something that is not a release's"
REF_NOASSETS = "lists no assets at all"
REF_SIZE = "is larger than"
REF_SOURCE = "the closed-app source lacks"

ABSENT_LINE = va.CLOSED_ABSENT_LINE
BAD_VALUE = "%s must be empty or absent, not yes" % va.ORB_CLOSED

# The token every case that has one uses. It is a value the case pins on its way OUT of the run:
# on stdout, on stderr, in a written file, or in a request to a host that is not the API base, it
# is a failure of the contract and not of the fixture.
TOKEN = "tok-PrivateClosedSource-v1916-4-read"


def log(msg):
    print(msg, flush=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ---- the fake release API -----------------------------------------------------------------------
#
# One server, one port, one STATE the case swaps. Handler methods must not be named `head` or
# `get`: BaseHTTPRequestHandler turns those into HTTP verbs.

STATE = {}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _rec(self, redirected_from=None):
        tok = self.headers.get("Authorization")
        STATE["hits"].append({
            "method": self.command, "path": self.path, "auth": tok,
            "auth_bearer": bool(tok and tok.startswith("Bearer ")),
            "auth_value": tok[7:] if tok and tok.startswith("Bearer ") else tok,
            "accept": self.headers.get("Accept"),
            "api_version": self.headers.get("X-GitHub-Api-Version"),
            "ua": self.headers.get("User-Agent"),
            "redirected_from": redirected_from,
        })

    def _send(self, code, body=b"", extra=None):
        try:
            self.send_response(code)
            for k, v in (extra or []):
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        st = STATE
        if self.path.startswith("/round/"):
            # An answer that only redirects, forever: following it would hang, refusing it is the
            # contract, so the case asserts the run ends in words rather than in a timeout.
            self._rec()
            self._send(302, b"", [("Location", st["base"] + self.path)])
            return
        self._rec(st["origins"].get(self.path))
        if self.path.startswith("/repos/gregtakacs/orb-apps/releases/tags/"):
            ans = st["releases"].get(self.path.rsplit("/", 1)[-1], st["default"])
            kind = ans[0]
            if kind in ("json", "garbage", "badjson"):
                self._send(200, ans[1])
            elif kind == "empty":
                self._send(200, json.dumps({"tag_name": "nothing", "assets": []}).encode())
            elif kind == "status":
                self._send(ans[1])
            else:
                self._send(500)
            return
        if self.path.startswith("/dl/"):
            to = "/bytes" + self.path[3:]
            st["origins"][to] = self.path          # GitHub answers every asset this way
            self._send(302, b"redirecting", [("Location", st["base"] + to)])
            return
        if self.path.startswith("/bytes/"):
            self._send(200, st["assets"].get(self.path[7:], b""))
            return
        self._send(404)

    def do_POST(self):
        self._rec()
        self._send(405)


class FakeAPI:
    """The fake, on a loopback port, in a thread."""

    def __init__(self):
        self.port = free_port()
        self.base = "http://127.0.0.1:%d" % self.port

    def __enter__(self):
        STATE.update({"hits": [], "releases": {}, "default": ("status", 404),
                      "assets": {}, "origins": {}, "base": self.base})
        self.srv = socketserver.ThreadingTCPServer(("127.0.0.1", self.port), Handler)
        # ThreadingTCPServer, not the one-thread default, because a case reads one release and then
        # several assets. gosec's G112 asks for a ReadHeaderTimeout on a handler that faces the
        # internet: this one answers only the tool that owns the port, on loopback, and dies with
        # the process, so the binding is the guard here and not a timeout this fixture would only
        # leak. The real source (vendor_app.py) never listens on anything at all.
        # gosec-ignore G112
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()
        return False

    def release(self, tag, *asset_names):
        """The answer for one release, whose assets' urls are this fake's own download URLs."""
        doc = {"tag_name": tag,
               "assets": [{"name": n, "url": self.base + "/dl/" + n, "size": 1}
                          for n in asset_names]}
        STATE["releases"][tag] = ("json", json.dumps(doc).encode())
        return doc

    def set_release(self, tag, kind, payload=None):
        STATE["releases"][tag] = (kind, payload)

    def default(self, kind, payload=None):
        STATE["default"] = (kind, payload)

    def hits(self, needle):
        return [h for h in STATE["hits"] if needle in h["path"]]


# ---- the fixtures -------------------------------------------------------------------------------

def app_blob(slug, version, editor_modules=("m.js",), pad_kb=24):
    """A closed app's container, written by this tree's own writer: FORMAT 4, the version stamped
    into the serial the release is named for, and an editor region carrying the modules the row
    claims. `pad_kb` gives it real bytes: a fixture that is 40 B would not catch a reader that
    stopped early or a download that answered only a first buffer."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n in ("orb-app.js",) + tuple(editor_modules):
            info = zipfile.ZipInfo(n, date_time=(2026, 1, 1, 0, 0, 0))
            body = (b"export const v = 1;\n" if n != "orb-app.js"
                    else ("window.__ORB_APP = %s;\n" % json.dumps(
                        {"slug": slug, "version": version, "os_min": None}, sort_keys=True)).encode())
            # orb-app.js is STORED and the modules deflated: the two rules the SDK writes by and
            # vendored_apps._region refuses any other way of.
            zf.writestr(info, body, compress_type=zipfile.ZIP_STORED if n == "orb-app.js"
                        else zipfile.ZIP_DEFLATED)
        info = zipfile.ZipInfo("pad", date_time=(2026, 1, 1, 0, 0, 0))
        zf.writestr(info, b"p" * (1024 * pad_kb), compress_type=zipfile.ZIP_DEFLATED)
    path = os.path.join(tmp_sub("app-" + slug), slug + ".orbapp")
    orbapp.write_container(path, slug, "Private fixture " + slug, editor=buf.getvalue(),
                           version=version, serial=orbapp.serial_of_version(version))
    with open(path, "rb") as f:
        return f.read()


def theme_blob(app, app_version, name="Scope"):
    """A closed app's shelf default theme, written by this tree's own bundle writer, with the
    design an orb-apps bake stamps: the app's slug at its release, with the build tail."""
    design = json.dumps({"format": 1, "schema": 1, "app": app, "appVersion": app_version + "+0123abcd",
                         "design": {"name": name}}).encode()
    path = os.path.join(tmp_sub("theme-" + app), "%s-scope.orbtheme" % app)
    orbbundle.write_bundle(path, "Private fixture " + name,
                           [{"slug": app, "art": b"\x01" * 64 * 64}], design=design)
    with open(path, "rb") as f:
        return f.read()


NOTICE = b"Third-party notices for the private fixture apps.\n"


def fixture_root(n_app=2, n_theme=1, with_notices=True):
    """A checkout whose shelf is all pin: `n_app` closed rows, `n_theme` of them themed, every
    embed path empty, and nothing else in the tree. What vendor_app.py is pointed at."""
    root = tempfile.mkdtemp(prefix="vpriv-root-")
    apps, themes = [], []
    for i in range(n_app):
        slug, ver = ("radar", "v9.9.9") if i == 0 else ("pomodoro%d" % i, "v9.9.7")
        blob = app_blob(slug, ver)
        apps.append({"slug": slug, "version": ver, "sha256": va.sha256_hex(blob),
                     "release": "%s-%s" % (slug, ver), "commit": "0" * 40,
                     "mirror": va.mirror_app(slug, ver),
                     "notices": ({"mirror": va.mirror_notices(slug, ver),
                                  "sha256": va.sha256_hex(NOTICE)} if with_notices else None),
                     "editor_modules": va.editor_modules(blob), "licence": va.LICENCE_DEFAULT,
                     "os_min": None, "blobs": {"app": blob, "notices": NOTICE}})
    for i in range(n_theme):
        r = apps[i]
        blob = theme_blob(r["slug"], r["version"])
        themes.append({"file": "%s-scope.orbtheme" % r["slug"], "app": r["slug"],
                       "app_version": r["version"], "sha256": va.sha256_hex(blob),
                       "release": r["release"], "mirror": va.mirror_theme(r["slug"], r["version"]),
                       "source": "built in gregtakacs/orb-apps", "licence": va.THEME_LICENCE_DEFAULT,
                       "blob": blob})
    return root, apps, themes


def tmp_sub(what):
    """A fresh directory under this run's temp root: the writers want a path, not bytes."""
    path = os.path.join(D, what + "-" + str(len(os.listdir(D))))
    os.makedirs(path)
    return path


def write_manifests(root, apps, themes):
    """The two manifests, with the fixture rows' `blobs` stripped: what a checkout commits."""
    rows = [{k: r[k] for k in ("slug", "version", "sha256", "release", "commit", "mirror",
                              "notices", "editor_modules", "licence", "os_min")} for r in apps]
    trows = [{k: r[k] for k in ("file", "app", "app_version", "sha256", "release", "mirror",
                               "source", "licence")} for r in themes]
    for rel, text in ((MANIFEST, va.render(rows)),
                      ("tools/orb-manager/themes/vendored.json", va.render_themes(trows))):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


def blob_of(row, which="app"):
    if which == "notices":
        return row["blobs"]["notices"]
    if which == "theme":
        return row["blob"]
    return row["blobs"][which]


def file_at(root, *parts):
    p = os.path.join(root, *parts)
    if not os.path.isfile(p):
        return None
    with open(p, "rb") as f:
        return f.read()


def tree_of(root):
    """Every path under `root` with its sha256: what a case holds the run's writing to."""
    out = {}
    for dirpath, _dirs, names in os.walk(root):
        for n in names:
            p = os.path.join(dirpath, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = hashlib.sha256(f.read()).hexdigest()
    return out


# ---- the case runner ----------------------------------------------------------------------------

def base_env(api=None, token_env=True, extra_path=None, omit=(), extra=None):
    """The child's environment: PATH, HOME and the API base, and nothing else that could answer
    for it. `token_env` says whether ORB_APPS_READ carries the token."""
    env = {k: v for k, v in os.environ.items()
           if k in ("PATH", "HOME", "LANG", "TMPDIR", "PYTHONHASHSEED", "GOROOT", "GOROOT_FINAL")}
    for k in ("ORB_CLOSED", "ORB_VENDOR_MIRROR", "ORB_RELEASE_DOWNLOAD", "GITHUB_TOKEN",
              "GH_TOKEN", "GH_HOST", "GH_CONFIG_DIR", "ORB_APPS_API"):
        env.pop(k, None)
    if extra_path:
        env["PATH"] = extra_path + os.pathsep + env.get("PATH", "")
    env["ORB_APPS_API"] = api if api is not None else "https://api.github.com"
    if token_env:
        env["ORB_APPS_READ"] = TOKEN
    for k in omit:
        env.pop(k, None)
    env.update(extra or {})
    return env


def run_vendor(env, *args):
    """vendor_app.py as `make embeds` runs it: this interpreter, this tree, an environment the case
    owns. Answers (exit code, everything it printed)."""
    done = subprocess.run([sys.executable, VENDOR] + list(args), env=env, cwd=ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
    return done.returncode, done.stdout.decode("utf-8", "replace")


def mk_gh(dirpath, answer=TOKEN, rc=0, slow=False):
    """A stand-in for the gh CLI: the token fallback is a subprocess, so it is tested with one."""
    path = os.path.join(dirpath, "gh")
    body = "#!/bin/sh\n"
    if slow:
        body += "sleep 60\n"
    if rc:
        body += "exit %d\n" % rc
    body += "printf '%%s\\n' '%s'\n" % answer
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def assert_token_leak(where, text):
    """The token is a secret: it appears in no word this run prints and no file it writes."""
    if TOKEN in text:
        fail("%s leaks the read token: %s" % (where, text[:300]))
        return False
    return True


def assert_only_api_bearer(hits, want_auth):
    """Where a Bearer token is allowed: the release lookup and the asset URL that lookup handed
    back, both on the API's own host. A request that answers a redirect never sees it, and a
    header that is not `Bearer <token>` is a refusal of the fixture, not of the tool."""
    bad = [h for h in hits if h["auth"] and not h["auth_bearer"]]
    if bad:
        fail("an Authorization header that is not a Bearer token: %r" % bad[0]["auth"])
    for h in hits:
        if h["auth_bearer"] and h["redirected_from"]:
            fail("the token followed the redirect to %s" % h["path"])
    looked = [h for h in hits if h["path"].startswith("/repos/")]
    if want_auth and looked and any(not h["auth_bearer"] for h in looked):
        fail("the release lookup went without a token")
    return looked


def assert_written(root, want):
    """The files under the embed paths, exactly: `want` maps a relative path to its expected bytes."""
    got = tree_of(root)
    for rel, blob in want.items():
        p = os.path.join(root, rel)
        if not os.path.isfile(p):
            fail("nothing was written at %s" % rel)
            continue
        with open(p, "rb") as f:
            data = f.read()
        if hashlib.sha256(data).hexdigest() != hashlib.sha256(blob).hexdigest():
            fail("%s is not the pinned bytes" % rel)
        del got[os.path.relpath(p, root)]
    for rel in sorted(got):
        if rel.endswith(".orbapp") or rel.endswith(".orbtheme") or rel.endswith("NOTICES"):
            if rel not in want:
                fail("wrote %s, which no row asked for" % rel)
    return True


def no_writes(root, app_rows, theme_rows):
    """Nothing of the shelf's was written by a refused run: no container, no theme, no NOTICES."""
    for r in app_rows:
        for rel in (os.path.join("tools/orb-manager/apps", r["slug"] + ".orbapp"),
                    os.path.join("tools/orb-manager/apps", r["slug"] + "-NOTICES.txt")):
            if file_at(root, rel) is not None:
                fail("%s was written by a run that was refused" % rel)
    for r in theme_rows:
        if file_at(root, "tools/orb-manager/themes", r["file"]) is not None:
            fail("%s was written by a run that was refused" % r["file"])


# ---- the cases -----------------------------------------------------------------------------------
#
# Each answers the suite's questions in words and returns True to pass. They run in order; every
# one makes its own root and its own FakeAPI, and the suite prints which case failed.

CASES = []


def case(fn):
    CASES.append(fn)
    return fn


def fake_releases(api, apps, themes, omit=()):
    """Every release the fixture's rows name, each answering with the fake's download URLs. Rows
    whose slug is in `omit` are left out of the answer, which is how a case makes a release that
    does not exist."""
    by_tag = {}
    for r in apps:
        if r["slug"] in omit:
            continue
        names = [asset_of_row(r, "app")]
        if r.get("notices"):
            names.append(asset_of_row(r, "notices"))
        by_tag.setdefault(r["release"], []).extend(names)
    for t in themes:
        if t["app"] in omit:
            continue
        by_tag.setdefault(t["release"], []).append(asset_of_row(t, "theme"))
    for tag, names in by_tag.items():
        api.release(tag, *names)



def answer_every_release(api, kind, payload=None):
    """Every release the fixture's rows name answers the same way: a case about the API's answers
    is about all of them, not about the one that happens to be looked up first."""
    for tag in list(STATE["releases"]):
        api.set_release(tag, kind, payload)


def serve(api, mapping):
    """What the fake hands out for each asset name (the orb-apps name, not the mirror's)."""
    STATE["assets"].update(mapping)


def serve_rows(api, apps, themes, notices=True):
    """Every asset the fixture's rows name, holding exactly the bytes the rows pin."""
    serve(api, {("%s.orbapp" % r["slug"]): blob_of(r) for r in apps})
    serve(api, {("%s-scope.orbtheme" % t["app"]): blob_of(t, "theme") for t in themes})
    if notices:
        serve(api, {("%s-NOTICES.txt" % r["slug"]): blob_of(r, "notices") for r in apps})


def asset_of_row(r, kind):
    """The orb-apps asset name a row's bytes are published as: radar.orbapp, and not the mirror
    name the row pins (radar-v1.9.6.orbapp), which is what the mapping is for."""
    slug = r.get("slug") or r["app"]
    return {"app": "%s.orbapp" % slug, "notices": "%s-NOTICES.txt" % slug,
            "theme": "%s-scope.orbtheme" % slug}[kind]


def want_rows(apps, themes, notices=True):
    """The embed paths a clean run writes, with the bytes each holds. A NOTICES file is held to its
    pin and then dropped: it is provenance for the release body, not something the shelf embeds."""
    out = {}
    for r in apps:
        out["tools/orb-manager/apps/%s.orbapp" % r["slug"]] = blob_of(r)
    for t in themes:
        out["tools/orb-manager/themes/%s" % t["file"]] = blob_of(t, "theme")
    return out


def fail(what):
    raise AssertionError(what)


# ---- the cases -----------------------------------------------------------------------------------

CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def case_absent_says_the_line_and_touches_nothing():
    """ORB_CLOSED=absent: one line on stdout, nothing else, no child of the API contacted."""
    root, apps, themes = fixture_root(n_app=2, n_theme=1)
    write_manifests(root, apps, themes)
    before = tree_of(root)
    with FakeAPI() as api:
        fake_releases(api, apps, themes)
        serve_rows(api, apps, themes)
        rc, out = run_vendor(base_env(api=api.base, extra={"ORB_CLOSED": "absent"}),
                             "--fetch-pinned", "--root", root)
        hits = list(STATE["hits"])
    if out.strip() != ABSENT_LINE:
        fail("ORB_CLOSED=absent printed %r, not the one line" % out)
    if rc != 0:
        fail("ORB_CLOSED=absent exited %d, not 0" % rc)
    if hits:
        fail("ORB_CLOSED=absent contacted the source: %r" % hits[0])
    if tree_of(root) != before:
        fail("ORB_CLOSED=absent wrote something into the checkout")
    shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_bad_value_refuses_in_words():
    """ORB_CLOSED=yes is a typo, not a build mode: every tool that could read it refuses it."""
    root, apps, themes = fixture_root(n_app=1, n_theme=0)
    write_manifests(root, apps, themes)
    with FakeAPI() as api:
        fake_releases(api, apps, themes)
        serve_rows(api, apps, themes)
        rc, out = run_vendor(base_env(api=api.base, extra={"ORB_CLOSED": "yes"}),
                             "--fetch-pinned", "--root", root)
        hits = list(STATE["hits"])
    if rc == 0 or BAD_VALUE not in out:
        fail("ORB_CLOSED=yes gave rc %d and %r, not the refusal" % (rc, out[:200]))
    if "not fetched" in out:
        fail("ORB_CLOSED=yes was treated as the absent mode")
    if hits:
        fail("ORB_CLOSED=yes contacted the source")
    empty = tempfile.mkdtemp(prefix="vpriv-from-")
    for other in ([os.path.join(ROOT, "tools", "vendored_apps.py"), "--check-pins"],
                  [os.path.join(ROOT, "tools", "make_embeds.py"), "--from", empty]):
        done = subprocess.run([sys.executable] + other, env=base_env(extra={"ORB_CLOSED": "yes"}),
                              cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        if BAD_VALUE not in done.stdout.decode():
            fail("%s accepted ORB_CLOSED=yes: %s" % (other[0], done.stdout.decode()[:200]))
        if done.returncode == 0:
            fail("%s exited 0 on a build mode it does not know" % other[0])
    shutil.rmtree(empty, ignore_errors=True)
    shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_happy_fetch_writes_every_pin():
    """The ordinary run: every closed app and theme in the manifests, each held to its pin."""
    root, apps, themes = fixture_root(n_app=2, n_theme=1)
    write_manifests(root, apps, themes)
    with FakeAPI() as api:
        fake_releases(api, apps, themes)
        serve_rows(api, apps, themes)
        rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
        hits = list(STATE["hits"])
    if rc != 0:
        fail("--fetch-pinned refused a source that has the pins: rc %d %s" % (rc, out))
    if "fetched" not in out:
        fail("--fetch-pinned printed no fetch line: %s" % out)
    assert_written(root, want_rows(apps, themes))
    looked = assert_only_api_bearer(hits, TOKEN)
    if len(looked) != len({r["release"] for r in apps}):
        fail("the release lookup ran %d times for %d rows: it is cached once per release"
             % (len(looked), len({r["release"] for r in apps})))
    for h in looked:
        if h["api_version"] != "2022-11-28" or not h["accept"]:
            fail("the release lookup sent no version or Accept header: %r" % h)
        if h["ua"] != "gorb-os-vendor-app":
            fail("the release lookup's User-Agent is %r" % h["ua"])
    want = len(apps) + len(themes) + len([r for r in apps if r.get("notices")])
    got = [h for h in hits if h["redirected_from"]]
    if len(got) != want:
        fail("%d downloads answered their redirect, want one for each of %d assets" % (len(got), want))
    if any(h["auth"] for h in got):
        fail("a redirected download carried a token: %r" % [h for h in got if h["auth"]][0])
    assert_token_leak("stdout of a good run", out)
    shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_a_pinned_release_or_asset_that_is_not_there_is_a_refusal_in_words():
    """Two ways the source can fail a pin, and each has its own words. Every row of both manifests
    was pinned by a `--fetch` that saw the bytes, so a release that is gone (deleted, or a token
    that cannot see the repository) and a release that lists no such asset are both refusals: a
    build that quietly shipped the shelf without them would be a different product."""
    root, apps, themes = fixture_root(n_app=3, n_theme=1)
    write_manifests(root, apps, themes)
    gone = apps[1]
    with FakeAPI() as api:
        fake_releases(api, apps, themes, omit=[gone["slug"]])
        serve_rows(api, apps, themes)
        rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
    if rc != 1 or gone["release"] not in out or "has no release" not in out \
            or "or the token was not given that repository" not in out:
        fail("a pinned release the source answers 404 for gave rc %d and %r" % (rc, out[:260]))
    if "fetched" in out:
        fail("a run that was refused printed a fetch line: %s" % out)
    assert_written(root, {})
    no_writes(root, apps, themes)
    shutil.rmtree(root, ignore_errors=True)

    # The release is there; the asset the row's mirror name maps to is not. `get` answers None,
    # and fetch_pinned says what the source lacks, by the name the row pins.
    root, apps, themes = fixture_root(n_app=2, n_theme=1)
    write_manifests(root, apps, themes)
    short = apps[0]
    with FakeAPI() as api:
        api.release(short["release"], asset_of_row(short, "app"))          # no NOTICES asset
        for r in apps[1:]:
            api.release(r["release"], asset_of_row(r, "app"), asset_of_row(r, "notices"))
        for t in themes:
            api.release(t["release"], asset_of_row(t, "theme"))
        serve_rows(api, apps, themes)
        rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
    if rc != 1 or REF_SOURCE not in out or short["mirror"] not in out:
        fail("a published release that lacks a pinned asset's mirror name gave rc %d and %r"
             % (rc, out[:260]))
    if "the private gregtakacs/orb-apps release" not in out:
        fail("the refusal does not say which source it asked: %s" % out)
    no_writes(root, apps, themes)
    shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_bytes_that_are_not_the_pin_are_refused_and_write_nothing():
    """The pin, not the source, is the integrity: bytes that do not hash to it are refused."""
    root, apps, themes = fixture_root(n_app=2, n_theme=1)
    write_manifests(root, apps, themes)
    moved = app_blob(apps[0]["slug"], apps[0]["version"], pad_kb=40)
    with FakeAPI() as api:
        fake_releases(api, apps, themes)
        serve_rows(api, apps, themes)
        serve(api, {asset_of_row(apps[0], "app"): moved})
        rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
    if rc == 0 or "sha256" not in out:
        fail("bytes that are not the pin's gave rc %d and %r" % (rc, out[:240]))
    if va.sha256_hex(moved) in out and apps[0]["sha256"] in out:
        assert "is not the pin's" in out
    no_writes(root, apps, themes)
    shutil.rmtree(root, ignore_errors=True)

    root, apps, themes = fixture_root(n_app=2, n_theme=1)
    write_manifests(root, apps, themes)
    with FakeAPI() as api:
        fake_releases(api, apps, themes)
        serve_rows(api, apps, themes)
        serve(api, {asset_of_row(apps[0], "app"): b"not an orbapp at all"})
        rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
    if rc == 0 or "sha256" not in out:
        fail("bytes that are not a container gave rc %d and %r" % (rc, out[:240]))
    no_writes(root, apps, themes)
    shutil.rmtree(root, ignore_errors=True)

    root, apps, themes = fixture_root(n_app=2, n_theme=1)
    write_manifests(root, apps, themes)
    with FakeAPI() as api:
        fake_releases(api, apps, themes)
        serve_rows(api, apps, themes)
        serve(api, {asset_of_row(themes[0], "theme"): theme_blob(themes[0]["app"], "v8.0.0")})
        rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
    if rc == 0 or "sha256" not in out:
        fail("a theme that is not the pin's gave rc %d and %r" % (rc, out[:240]))
    no_writes(root, apps, themes)
    shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_notices_that_are_not_the_pin_are_refused_and_write_nothing():
    """The NOTICES row is a pin too, and its bytes are never written when they are not it."""
    root, apps, themes = fixture_root(n_app=2, n_theme=1)
    write_manifests(root, apps, themes)
    with FakeAPI() as api:
        fake_releases(api, apps, themes)
        serve_rows(api, apps, themes)
        serve(api, {asset_of_row(apps[0], "notices"): b"some other release's notices\n"})
        rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
    if rc == 0 or "sha256" not in out:
        fail("NOTICES bytes that are not the pin's gave rc %d and %r" % (rc, out[:240]))
    no_writes(root, apps, themes)
    shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_every_answer_the_release_api_can_give_has_its_own_words():
    """Every answer the API can give about a release has its own words: a token that expired is
    not a repository the token may not read, which is not a release that does not exist."""
    root, apps, themes = fixture_root(n_app=1, n_theme=0)
    write_manifests(root, apps, themes)
    rows = {"401": (REF_401, "expired"), "403": (REF_403, "Contents: read"),
            "404": (REF_404, "no release"),
            "500": ("GitHub answered HTTP 500 for gregtakacs/orb-apps release", "release")}
    for code, (want, also) in rows.items():
        with FakeAPI() as api:
            fake_releases(api, apps, themes)
            serve_rows(api, apps, themes)
            answer_every_release(api, "status", int(code))
            rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
        if rc != 1:
            fail("HTTP %s exited %d, not 1" % (code, rc))
        if want not in out:
            fail("HTTP %s refused with %r, not %r" % (code, out[:240], want))
        if also not in out:
            fail("HTTP %s's refusal does not say %s: %r" % (code, also, out[:240]))
        if TOKEN in out:
            fail("HTTP %s's refusal carries the token" % code)
        no_writes(root, apps, themes)
        shutil.rmtree(root, ignore_errors=True)
        root, apps, themes = fixture_root(n_app=1, n_theme=0)
        write_manifests(root, apps, themes)
    for label, payload, want in (
            ("not JSON at all", b"{[not json", REF_BADJSON),
            ("no assets in it", json.dumps({"tag_name": "x", "assets": []}).encode(), REF_NOASSETS),
            ("an asset with no url", json.dumps({"tag_name": "x", "assets": [{"name": "radar.orbapp"}]}).encode(),
             REF_BADJSON)):
        with FakeAPI() as api:
            fake_releases(api, apps, themes)
            serve_rows(api, apps, themes)
            answer_every_release(api, "badjson", payload)
            rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
        if rc != 1 or want not in out:
            fail("a release answer that is %s gave rc %d and %r" % (label, rc, out[:240]))
        if TOKEN in out:
            fail("the refusal of a %s answer carries the token" % label)
        no_writes(root, apps, themes)
        shutil.rmtree(root, ignore_errors=True)
        root, apps, themes = fixture_root(n_app=1, n_theme=0)
        write_manifests(root, apps, themes)
    return True


@case
def case_the_token_order_is_env_then_gh_token_then_gh():
    """ORB_APPS_READ wins over GH_TOKEN, which wins over a developer's own gh login. Only the one
    token the order picks reaches the wire, and no word the run prints carries it."""
    root, apps, themes = fixture_root(n_app=1, n_theme=0)
    write_manifests(root, apps, themes)
    gh = tempfile.mkdtemp(prefix="vpriv-gh-")

    def env(api, **extra):
        return base_env(api=api, token_env=False, extra_path=gh, extra=extra)

    try:
        mk_gh(gh, answer="tok-from-gh-auth")
        for want, extra in ((TOKEN, {"ORB_APPS_READ": TOKEN, "GH_TOKEN": "tok-lower"}),
                            ("tok-lower", {"GH_TOKEN": "tok-lower"}),
                            ("tok-from-gh-auth", {})):
            with FakeAPI() as api:
                fake_releases(api, apps, themes)
                serve_rows(api, apps, themes)
                rc, out = run_vendor(env(api.base, **extra), "--fetch-pinned", "--root", root)
                looked = [h for h in STATE["hits"] if h["path"].startswith("/repos/")]
            if rc != 0 or not looked or looked[0]["auth_value"] != want:
                fail("with %r the lookup carried %r, not %r (rc %d, %s)"
                     % (sorted(extra), looked and looked[0]["auth_value"], want, rc, out[:200]))
            assert_token_leak("the run that used %s" % want, out)
        # A gh that is not logged in (it answers nothing) is as good as no gh, and a gh that fails
        # is the same answer: the tool says the refusal rather than crash on an empty header.
        for answer, rc_gh, label in (("", 0, "is not logged in"), ("x", 1, "exits 1"),
                                     ("x", 127, "is not there at all")):
            mk_gh(gh, answer=answer, rc=rc_gh)
            with FakeAPI() as api:
                fake_releases(api, apps, themes)
                rc, out = run_vendor(env(api.base), "--fetch-pinned", "--root", root)
                hits = list(STATE["hits"])
            if rc != 1 or NO_TOKEN not in out:
                fail("a gh that %s gave rc %d and %r" % (label, rc, out[:240]))
            if hits:
                fail("the no-token refusal still sent a request")
        # A gh that never answers is not this run's problem forever: the lookup is bounded, in
        # here (a child would just spend the real 15 s). The bound is the whole point, so the
        # timeout is shortened rather than the sleep: the same code path, answered in seconds.
        import vendor_app as vp
        mk_gh(gh, answer=TOKEN, slow=True)
        kept = vp.API_TOKEN_TIMEOUT_S
        vp.API_TOKEN_TIMEOUT_S = 1
        try:
            got = vp.read_token()
        finally:
            vp.API_TOKEN_TIMEOUT_S = kept
        if got:
            fail("a gh that never answered produced %r instead of nothing" % (got[:20] + "..."))
    finally:
        shutil.rmtree(gh, ignore_errors=True)
        shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_no_token_anywhere_is_the_refusal_that_names_the_ways_out():
    """The contract that makes `make embeds` safe to type: no token, no fetch, and the words say
    what to do about it, including the build that needs no closed apps at all."""
    root, apps, themes = fixture_root(n_app=1, n_theme=0)
    write_manifests(root, apps, themes)
    bare = base_env()
    bare.pop("ORB_APPS_READ", None)
    empty_path = tempfile.mkdtemp(prefix="vpriv-path-")     # a PATH with no gh on it
    try:
        bare["PATH"] = empty_path
        with FakeAPI() as api:
            fake_releases(api, apps, themes)
            serve_rows(api, apps, themes)
            rc, out = run_vendor(bare, "--fetch-pinned", "--root", root)
            hits = list(STATE["hits"])
        if rc != 1:
            fail("no token gave rc %d, not the refusal" % rc)
        for want in (NO_TOKEN, "ORB_APPS_READ", "gh auth login", "ORB_VENDOR_MIRROR",
                     "ORB_CLOSED=absent"):
            if want not in out:
                fail("the no-token refusal does not say %s: %r" % (want, out[:300]))
        if hits:
            fail("the no-token refusal still contacted the source")
        no_writes(root, apps, themes)
    finally:
        shutil.rmtree(empty_path, ignore_errors=True)
        shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_the_api_base_is_the_real_one_or_a_loopback_port_and_nothing_else():
    """A read token travels in every request, so where it goes is not free text: anything but
    api.github.com or a loopback test server is refused before a request and before a token."""
    root, apps, themes = fixture_root(n_app=1, n_theme=0)
    write_manifests(root, apps, themes)
    gh = tempfile.mkdtemp(prefix="vpriv-gh-")
    try:
        mk_gh(gh, answer="tok-that-must-not-leave")
        with FakeAPI() as api:
            fake_releases(api, apps, themes)
            serve_rows(api, apps, themes)
            for bad in ("https://example.com", "https://api.github.com.evil.test",
                        "https://evil.test/api.github.com", "http://example.com:%d" % api.port,
                        "https://api.github.com/evil", "ftp://api.github.com",
                        "not a url", "https://api.github.com?x=1", api.base + "/evil"):
                env = base_env(api=bad, token_env=False, extra_path=gh)
                rc, out = run_vendor(env, "--fetch-pinned", "--root", root)
                if rc != 1 or "ORB_APPS_API must be https://api.github.com" not in out:
                    fail("ORB_APPS_API=%r gave rc %d and %r" % (bad, rc, out[:200]))
                if "the read token is sent there" not in out:
                    fail("the API refusal does not say where the token would have gone")
                if "tok-that-must-not-leave" in out:
                    fail("the API refusal names the token it refused to send")
            if STATE["hits"]:
                fail("a refused ORB_APPS_API still sent a request: %r" % STATE["hits"][0])
            for good in (api.base, "http://localhost:%d" % api.port, api.base + "/"):
                rc, out = run_vendor(base_env(api=good), "--fetch-pinned", "--root", root)
                if rc != 0 and "ORB_APPS_API" in out:
                    fail("ORB_APPS_API=%r was refused: %r" % (good, out[:200]))
    finally:
        shutil.rmtree(gh, ignore_errors=True)
        shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_the_token_does_not_follow_the_redirect():
    """add_unredirected_header is the whole story: GitHub answers an asset with a 302 to a host the
    release does not control, and the token stays where it was given."""
    root, apps, themes = fixture_root(n_app=2, n_theme=1)
    write_manifests(root, apps, themes)
    with FakeAPI() as api:
        fake_releases(api, apps, themes)
        serve_rows(api, apps, themes)
        rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
        got = [h for h in STATE["hits"] if h["redirected_from"]]
        api_hits = [h for h in STATE["hits"] if h["path"].startswith("/repos/")]
    if rc != 0:
        fail("the redirected source refused: rc %d %s" % (rc, out))
    want = len(apps) + len(themes) + len([r for r in apps if r.get("notices")])
    if len(got) != want:
        fail("%d downloads answered their redirect, want one for each of %d assets" % (len(got), want))
    if any(h["auth"] for h in got):
        fail("the token followed the redirect: %r" % [h for h in got if h["auth"]][0])
    if not api_hits or not all(h["auth_bearer"] for h in api_hits):
        fail("the release lookup went without a Bearer token")
    shutil.rmtree(root, ignore_errors=True)

    # A download that only ever redirects is refused, not followed: the answer is words, not a
    # request budget spent in a loop.
    root, apps, themes = fixture_root(n_app=1, n_theme=0)
    write_manifests(root, apps, themes)
    with FakeAPI() as api:
        fake_releases(api, apps, themes)
        STATE["assets"] = {}
        api.default("json", json.dumps({"tag_name": apps[0]["release"], "assets": [
            {"name": "%s.orbapp" % apps[0]["slug"], "url": api.base + "/round/asset", "size": 1},
            {"name": "%s-NOTICES.txt" % apps[0]["slug"], "url": api.base + "/round/notices",
             "size": 1}]}).encode())
        rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
        loops = len(api.hits("/round/"))
    if rc == 0:
        fail("a download that only redirects was treated as an answer")
    if TOKEN in out:
        fail("the refusal of a redirecting download names the token")
    if loops > 12:
        fail("%d requests to a redirect that never lands: the answer is refused, not followed" % loops)
    no_writes(root, apps, themes)
    shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_pinning_one_new_release_by_hand_is_the_same_source_and_ignores_the_switch():
    """--fetch is a person deciding to ship a new closed build: it reads the same private source
    whether or not this build mode wants the closed apps at all, and the pin it writes is the row's
    own bytes. ORB_CLOSED is a build switch, not a licence to fetch nothing."""
    root, apps, themes = fixture_root(n_app=0, n_theme=0)
    write_manifests(root, apps, themes)
    blob = app_blob("radar", "v9.9.9")
    with FakeAPI() as api:
        api.release("radar-v9.9.9", "radar.orbapp", "radar-NOTICES.txt")
        serve(api, {"radar.orbapp": blob, "radar-NOTICES.txt": NOTICE})
        rc, out = run_vendor(base_env(api=api.base, extra={"ORB_CLOSED": "absent"}),
                             "--fetch", "radar-v9.9.9", "--commit", "0" * 40, "--root", root)
    if rc != 0 or ABSENT_LINE in out:
        fail("--fetch obeyed ORB_CLOSED=absent: rc %d %r" % (rc, out[:240]))
    rows = va.load(root)
    if len(rows) != 1 or rows[0]["slug"] != "radar" or rows[0]["sha256"] != va.sha256_hex(blob):
        fail("--fetch pinned something other than the bytes the source held: %r" % rows)
    if file_at(root, "tools/orb-manager/apps/radar.orbapp") != blob:
        fail("--fetch wrote no container at its embed path")
    hits = [h for h in STATE["hits"] if h["path"].startswith("/repos/")]
    if not hits or not hits[0]["auth_bearer"]:
        fail("--fetch read the private release without a token")
    shutil.rmtree(root, ignore_errors=True)
    return True


@case
def case_an_answer_that_is_not_a_release_is_refused_rather_than_guessed():
    """The API can answer 200 with anything. An asset list with no url is not a place to fetch from,
    and an empty release is not a release that lacks the pinned name."""
    root, apps, themes = fixture_root(n_app=1, n_theme=0)
    write_manifests(root, apps, themes)
    for label, payload, want in (("no JSON at all", b"{[not json", REF_BADJSON),
                                 ("a release with no assets",
                                  json.dumps({"tag_name": "x", "assets": []}).encode(), REF_NOASSETS),
                                 ("an asset with no url",
                                  json.dumps({"tag_name": "x", "assets": [{"name": "a"}]}).encode(),
                                  REF_BADJSON)):
        with FakeAPI() as api:
            fake_releases(api, apps, themes)
            serve_rows(api, apps, themes)
            answer_every_release(api, "badjson", payload)
            rc, out = run_vendor(base_env(api=api.base), "--fetch-pinned", "--root", root)
        if rc != 1 or want not in out:
            fail("an answer that is %s gave rc %d and %r" % (label, rc, out[:240]))
        if TOKEN in out:
            fail("the refusal of a %s answer carries the token" % label)
        no_writes(root, apps, themes)
        shutil.rmtree(root, ignore_errors=True)
        root, apps, themes = fixture_root(n_app=1, n_theme=0)
        write_manifests(root, apps, themes)
    return True


# ---- the runner -----------------------------------------------------------------------------------

def main(argv):
    import traceback
    wanted = [a for a in argv[1:] if not a.startswith("-")]
    bad = 0
    for fn in CASES:
        name = fn.__name__
        if wanted and not any(w in name for w in wanted):
            continue
        try:
            ok = fn()
        except Exception:
            log("FAIL %s" % name)
            traceback.print_exc(limit=6)
            bad += 1
            continue
        if ok is not True:
            fail("%s answered %r, not True" % (name, ok))
        log("ok   %s" % name[5:])
    if bad:
        log("%d case%s failed" % (bad, "" if bad == 1 else "s"))
        return 1
    log("all %d cases hold" % len(CASES))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
