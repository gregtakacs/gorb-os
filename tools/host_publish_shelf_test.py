#!/usr/bin/env python3
"""host_publish_shelf_test.py — publish_shelf.py against a stand-in site (SH1, rulings 45 and 57).

Run:  python3 tools/host_publish_shelf_test.py
Exit 0 = every case ok. The suite stops at the first FAIL.

publish_shelf.py decides, per release tag, which shelf apps go through the site's CI door,
drives apps/sdk/orbsdk.py publish for each of them, and turns every answer into one reported
line. Nothing here talks to a real site: an http.server bound to 127.0.0.1:0 stands in (the
same stub host_publish_test.py uses, with the same scripted answers and recorded hits), and
each case builds a throw-away git repo — apps/<slug>/app.json, apps/<slug>/version.txt, and
tools/orb-manager/apps/<slug>.orbapp copied from THIS repo's real shelf containers, so the
header checks read real bytes — commits and tags it, and runs the tool with --root pointed
there. The tool then runs this repo's orbsdk.py for the actual POSTs, so the whole chain is
the shipped one, from `git show` of a tag's tree to the Authorization header the stub got.

The thirteen cases: the raised app posts and the unchanged one doesn't; a refusal is quoted
and the run continues to the next app; no token sends nothing and only notices; --dry-run
needs no token at all; the previous release is the greatest earlier tag including -N rebuilds
and excluding names on the tag's own commit; a first release posts everything; a lowered
version and a stale container header are the release's failure, not the site's; a "shelf":
false app is invisible; a duplicate answer is `already published`, not a failure; bad
--site/--tag are usage errors that dial nothing; GITHUB_STEP_SUMMARY gets the table appended
after what was there; and across every case the token string never appears in any output.
And the vendored shelf apps (docs/specs/vendored-shelf-design.md): since ruling Q1 a vendored.json
row is never posted — orb-apps publishes it — but reported and counted apart, and a tag whose
manifest does not parse still fails. --shelf DIR (release-flow-design §2.7) posts DIR's bytes, not
the tag's tree's, and fails an app DIR lacks.
"""
import http.server
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PUB = os.path.join(HERE, "publish_shelf.py")
SDK = os.path.join(ROOT, "apps", "sdk", "orbsdk.py")
ORBAPP = os.path.join(ROOT, "tools", "orbapp.py")

TOKEN = "host-publish-shelf-token-7c13"
D = tempfile.mkdtemp(prefix="publish-shelf-")

# the real shelf containers, so header slugs, stamps and content hashes are the genuine bytes
_oa = importlib.util.spec_from_file_location("orbapp_t", ORBAPP)
orbapp = importlib.util.module_from_spec(_oa)
_oa.loader.exec_module(orbapp)

CONT = {}    # slug -> container bytes
HDRV = {}    # slug -> full header stamp, e.g. v1.8.2+8da806e
BASEV = {}   # slug -> the stamp's base, the version.txt it agrees with
for _slug in ("clock", "weather", "flights"):
    _blob = open(os.path.join(ROOT, "tools", "orb-manager", "apps", _slug + ".orbapp"), "rb").read()
    _h = orbapp.parse_header(_blob)
    CONT[_slug] = _blob
    HDRV[_slug] = _h["version"]
    BASEV[_slug] = _h["version"].split("+")[0]


# ---- the stand-in site (host_publish_test.py's, same contract) ------------------------

def start_stub(bind):
    """A site in one class: it answers POSTs from state["script"] and records every hit."""
    state = {"script": [], "hits": [], "lock": threading.Lock()}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(n)
            with state["lock"]:
                state["hits"].append({"method": self.command, "path": self.path,
                                      "auth": self.headers.get("authorization"),
                                      "ctype": self.headers.get("content-type"),
                                      "bytes": n, "body": body})
                answer = state["script"].pop(0) if state["script"] else \
                    (500, {"error": "stub site: nothing scripted"})
                st, payload = answer[:2]
                extra = answer[2] if len(answer) > 2 else {}
            raw = payload if isinstance(payload, (bytes, bytearray)) else \
                json.dumps(payload).encode()
            self.send_response(st)
            for k, v in extra.items():
                self.send_header(k, v)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_a):
            pass

    class Quiet(http.server.ThreadingHTTPServer):
        def handle_error(self, *_a):
            pass

    srv = Quiet((bind, 0), Handler)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                     daemon=True).start()
    return srv, state


def script(state, *answers):
    with state["lock"]:
        state["script"].extend(answers)


def hits(state):
    with state["lock"]:
        return len(state["hits"])


# ---- building a throw-away release history ---------------------------------------------

GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)


def git(d, *args):
    r = subprocess.run(["git"] + list(args), cwd=d, env=GIT_ENV,
                       capture_output=True, text=True)
    assert r.returncode == 0, "git %s: %s%s" % (" ".join(args), r.stdout, r.stderr)


def make_repo(name, commits):
    """A fresh repo whose history is [(files, tags), ...]: commit everything in `files`
    (rel -> str or bytes), then tag the commit with every name in `tags`."""
    d = os.path.join(D, name)
    os.makedirs(d)
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.name", "Shelf Test")
    git(d, "config", "user.email", "shelf-test@example.invalid")
    for files, tags in commits:
        for rel, data in files.items():
            p = os.path.join(d, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data.encode() if isinstance(data, str) else data)
        git(d, "add", "-A")
        git(d, "commit", "-qm", name)
        for t in tags:
            git(d, "tag", t)
    # the SDK the tool drives, from this repo, in the working tree only: the tool runs
    # ROOT/apps/sdk/orbsdk.py, and the tool reads repo content from the tag's tree, never
    # from here. tools/orbapp.py rides along because the SDK looks for it there.
    os.makedirs(os.path.join(d, "apps", "sdk"))
    open(os.path.join(d, "apps", "sdk", "orbsdk.py"), "wb").write(open(SDK, "rb").read())
    open(os.path.join(d, "tools", "orbapp.py"), "wb").write(open(ORBAPP, "rb").read())
    return d


def app_files(slug, ver, shelf=True, blob=None):
    """The commit content for one app at one version: manifest, stamp, container."""
    files = {"apps/%s/app.json" % slug: json.dumps({"slug": slug, "shelf": shelf}),
             "apps/%s/version.txt" % slug: ver}
    if blob is not None:
        files["tools/orb-manager/apps/%s.orbapp" % slug] = blob
    return files


SUMMARY_FILES = []


def run_publish(d, args, token=TOKEN, summary=None):
    """The tool, in a CI-shaped environment; returns (rc, stdout, stderr). The token never
    leaves the environment, and its string never reaches any output this suite can see."""
    e = dict(os.environ)
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
              "all_proxy", "ALL_PROXY", "GITHUB_STEP_SUMMARY"):
        e.pop(k, None)
    e["no_proxy"] = e["NO_PROXY"] = "localhost,127.0.0.1,::1"
    e.pop("ORB_SITE_TOKEN", None)
    if token is not None:
        e["ORB_SITE_TOKEN"] = token
    if summary is not None:
        e["GITHUB_STEP_SUMMARY"] = summary
        SUMMARY_FILES.append(summary)
    r = subprocess.run([sys.executable, PUB, "--root", d] + list(args),
                       cwd=ROOT, env=e, capture_output=True, text=True, timeout=300)
    assert TOKEN not in r.stdout and TOKEN not in r.stderr, "the token reached the output"
    return r.returncode, r.stdout, r.stderr


def plain_lines(text):
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


class Suite:
    """One ok line per assertion, and it dies on the first FAIL."""

    def __init__(self):
        self.n = 0

    def ok(self, case, cond, detail=""):
        if not cond:
            print("FAIL  %s%s" % (case, (" — " + detail) if detail else ""))
            print("      (%d assertions passed before it)" % self.n)
            sys.exit(1)
        self.n += 1
        print("ok    %s" % case)

    def exits(self, case, rc, want):
        self.ok("%s exits %s" % (case, want), rc == want, "got rc %d" % rc)

    def exact(self, case, out, want):
        """One printed line says exactly this."""
        got = [ln for ln in plain_lines(out) if ln == want]
        self.ok("%s prints %r" % (case, want), len(got) == 1,
                "%d such lines; output was: %r" % (len(got), out[:500]))


# ---- the cases ------------------------------------------------------------------------

def cases(s, site, host):
    def both(first, second):
        return dict(first, **second)

    # 1. one release, one raised app: the raised one goes to the door, the still one stays
    repo = make_repo("one", [
        (both(app_files("clock", "v1.0.0", blob=CONT["clock"]),
              app_files("weather", BASEV["weather"], blob=CONT["weather"])), ["v1.0.0"]),
        (app_files("clock", BASEV["clock"], blob=CONT["clock"]), ["v1.0.1"]),
    ])
    n = hits(site)
    script(site, (200, {"status": "live", "version": BASEV["clock"]}))
    rc, out, err = run_publish(repo, ["--site", host, "--tag", "v1.0.1"])
    s.exits("raised and unchanged", rc, 0)
    s.exact("raised and unchanged", out, "shelf apps for v1.0.1 on %s, against v1.0.0" % host)
    s.exact("the live answer rides the app", out, "clock %s: live" % BASEV["clock"])
    s.exact("the still app names its reference", out,
            "weather %s: not published: %s unchanged since v1.0.0" % (BASEV["weather"], BASEV["weather"]))
    s.exact("the counts close", out, "shelf apps: 1 published, 1 unchanged, 0 failed")
    s.ok("exactly one POST", hits(site) == n + 1, "%d new hits" % (hits(site) - n))
    h = site["hits"][-1]
    s.ok("the door is the CI door", h["path"] == "/api/dev/release", h["path"])
    s.ok("the bearer is the token from the environment", h["auth"] == "Bearer " + TOKEN, repr(h["auth"]))
    s.ok("the upload is the clock container, raw",
         h["body"] == CONT["clock"] and h["ctype"] == "application/octet-stream",
         "%d B" % h["bytes"])

    # 2. a 403 on the first app: quoted verbatim, and the second is still attempted
    repo2 = make_repo("two", [
        (both(app_files("clock", "v1.0.0", blob=CONT["clock"]),
              app_files("weather", "v1.0.0", blob=CONT["weather"])), ["v1.0.0"]),
        (both(app_files("clock", BASEV["clock"], blob=CONT["clock"]),
              app_files("weather", BASEV["weather"], blob=CONT["weather"])), ["v1.0.1"]),
    ])
    n = hits(site)
    script(site, (403, {"error": "this token cannot publish clock"}),
               (200, {"status": "pending", "version": BASEV["weather"]}))
    rc, out, err = run_publish(repo2, ["--site", host, "--tag", "v1.0.1"])
    s.exits("refused then pending", rc, 1)
    s.exact("the site's sentence rides the refused app", out,
            "clock %s: refused: this token cannot publish clock" % BASEV["clock"])
    s.exact("the next app in slug order was still posted", out,
            "weather %s: pending review" % BASEV["weather"])
    s.exact("a refusal counts as failed", out, "shelf apps: 1 published, 0 unchanged, 1 failed")
    s.ok("both raised apps reached the door", hits(site) == n + 2, "%d new hits" % (hits(site) - n))
    s.ok("in slug order", site["hits"][-2]["body"] == CONT["clock"]
         and site["hits"][-1]["body"] == CONT["weather"], "clock before weather")

    # 3. no token, not --dry-run: nothing is dialed, every raised app says so, the job passes
    n = hits(site)
    rc, out, err = run_publish(repo, ["--site", host, "--tag", "v1.0.1"], token=None)
    s.exits("no token", rc, 0)
    s.exact("no token reports per app", out,
            "clock %s: not sent: ORB_SITE_TOKEN is not set" % BASEV["clock"])
    s.exact("no token notices", out, "::notice::ORB_SITE_TOKEN is not set, so no shelf app "
                                     "was published to %s (RELEASING.md)" % host)
    s.ok("no token dials nothing", hits(site) == n, "%d new hits" % (hits(site) - n))
    rc, out, err = run_publish(repo, ["--site", host, "--tag", "v1.0.1"], token="")
    s.exits("an empty token is the same no token", rc, 0)
    s.ok("an empty token dials nothing too", hits(site) == n, "%d new hits" % (hits(site) - n))

    # 4. --dry-run: no token needed, nothing dialed, the raised apps named with the site
    rc, out, err = run_publish(repo, ["--site", host, "--tag", "v1.0.1", "--dry-run"], token=None)
    s.exits("--dry-run without a token", rc, 0)
    s.exact("--dry-run names where it would have gone", out,
            "clock %s: would publish to %s" % (BASEV["clock"], host))
    s.ok("--dry-run dials nothing", hits(site) == n, "%d new hits" % (hits(site) - n))

    # 5. the reference is the greatest earlier release tag: a -N rebuild counts, a second
    #    name on this very commit does not
    repo5 = make_repo("five", [
        (both(app_files("clock", "v1.0.0", blob=CONT["clock"]),
              app_files("weather", "v1.0.0", blob=CONT["weather"])), ["v1.0.0"]),
        (both(app_files("clock", BASEV["clock"], blob=CONT["clock"]),
              app_files("weather", BASEV["weather"], blob=CONT["weather"])), ["v1.0.0-2"]),
        ({"notes.md": "a hub-only rebuild of the same apps\n"}, ["v1.0.1", "v1.0.1-2"]),
    ])
    n = hits(site)
    rc, out, err = run_publish(repo5, ["--site", host, "--tag", "v1.0.1"])
    s.exits("reference choice", rc, 0)
    s.exact("the rebuild tag is the reference, the same-commit name is not", out,
            "shelf apps for v1.0.1 on %s, against v1.0.0-2" % host)
    s.exact("measured against it, clock never moved", out,
            "clock %s: not published: %s unchanged since v1.0.0-2" % (BASEV["clock"], BASEV["clock"]))
    s.ok("a release that raised nothing dials nothing", hits(site) == n, "%d new hits" % (hits(site) - n))
    # 6. the first release: no earlier tag, every shelf app is new, every one goes
    repo6 = make_repo("six", [
        (both(app_files("clock", BASEV["clock"], blob=CONT["clock"]),
              app_files("weather", BASEV["weather"], blob=CONT["weather"])), ["v2.0.0"]),
    ])
    n = hits(site)
    script(site, (200, {"status": "live", "version": BASEV["clock"]}),
               (200, {"status": "live", "version": BASEV["weather"]}))
    rc, out, err = run_publish(repo6, ["--site", host, "--tag", "v2.0.0"])
    s.exits("first release", rc, 0)
    s.exact("first release", out, "shelf apps for v2.0.0 on %s, against no earlier release" % host)
    s.exact("first release posts clock", out, "clock %s: live" % BASEV["clock"])
    s.exact("first release posts weather", out, "weather %s: live" % BASEV["weather"])
    s.ok("first release posted both", hits(site) == n + 2, "%d new hits" % (hits(site) - n))

    # 7. a version that went down is the release's failure, and nothing is dialed
    repo7 = make_repo("seven", [
        (app_files("clock", BASEV["clock"], blob=CONT["clock"]), ["v3.0.0"]),
        (app_files("clock", "v1.0.0", blob=CONT["clock"]), ["v3.0.1"]),
    ])
    n = hits(site)
    rc, out, err = run_publish(repo7, ["--site", host, "--tag", "v3.0.1"])
    s.exits("a lowered version", rc, 1)
    s.exact("a lowered version names the reference", out,
            "clock v1.0.0: failed: v1.0.0 is lower than %s at v3.0.0" % BASEV["clock"])
    s.ok("a lowered version dials nothing", hits(site) == n, "%d new hits" % (hits(site) - n))

    # 8. raised version.txt over a container whose header still says the old stamp — or a
    #    container for a different slug: run make apps, and nothing goes to the door
    # The raise is one patch past the shipped container's own base: the release line's shelf
    # weather is itself v1.8.3 (the integration-9 merge), so a fixed v1.8.3 was no raise there.
    _maj, _min, _pat = BASEV["weather"].lstrip("v").split(".")
    raised = "v%s.%s.%d" % (_maj, _min, int(_pat) + 1)
    repo8 = make_repo("eight", [
        (app_files("weather", "v1.8.0", blob=CONT["weather"]), ["v1.0.0"]),
        (app_files("weather", raised, blob=CONT["weather"]), ["v1.0.1"]),
    ])
    n = hits(site)
    rc, out, err = run_publish(repo8, ["--site", host, "--tag", "v1.0.1"])
    s.exits("a stale container stamp", rc, 1)
    s.exact("a stale container stamp says run make apps", out,
            "weather %s: failed: the shelf container says weather %s, "
            "apps/weather/version.txt says %s: run make apps" % (raised, HDRV["weather"], raised))
    s.ok("a stale container dials nothing", hits(site) == n, "%d new hits" % (hits(site) - n))
    repo8b = make_repo("eightb", [
        (app_files("flights", "v1.0.0", blob=CONT["clock"]), ["v1.0.0"]),
        (app_files("flights", BASEV["flights"], blob=CONT["clock"]), ["v1.0.1"]),
    ])
    rc, out, err = run_publish(repo8b, ["--site", host, "--tag", "v1.0.1"])
    s.exits("a container for the wrong slug", rc, 1)
    s.exact("a container for the wrong slug is named as such", out,
            "flights %s: failed: the shelf container says clock %s, apps/flights/version.txt "
            "says %s: run make apps" % (BASEV["flights"], HDRV["clock"], BASEV["flights"]))
    s.ok("a wrong-slug container dials nothing", hits(site) == n, "%d new hits" % (hits(site) - n))

    # 9. a "shelf": false app is not the shelf's business: unreported, unposted
    repo9 = make_repo("nine", [
        (both(app_files("clock", "v1.0.0", blob=CONT["clock"]),
              app_files("notes", "v1.0.0", shelf=False)), ["v1.0.0"]),
        (app_files("clock", BASEV["clock"], blob=CONT["clock"]), ["v1.0.1"]),
    ])
    n = hits(site)
    script(site, (200, {"status": "live", "version": BASEV["clock"]}))
    rc, out, err = run_publish(repo9, ["--site", host, "--tag", "v1.0.1"])
    s.exits("a shelf-false app", rc, 0)
    s.ok("an unshelved app is not reported",
         not any(ln.startswith("notes") for ln in plain_lines(out)), out[:300])
    s.exact("an unshelved app is not counted", out, "shelf apps: 1 published, 0 unchanged, 0 failed")
    s.ok("an unshelved app is not posted", hits(site) == n + 1, "%d new hits" % (hits(site) - n))

    # 10. a duplicate answer is not a failure: a re-pushed tag re-sends, the site keeps one
    repo10 = make_repo("ten", [
        (both(app_files("clock", BASEV["clock"], blob=CONT["clock"]),
              app_files("weather", BASEV["weather"], blob=CONT["weather"])), ["v2.0.0"]),
    ])
    script(site, (200, {"status": "duplicate"}), (200, {"status": "duplicate"}))
    rc, out, err = run_publish(repo10, ["--site", host, "--tag", "v2.0.0"])
    s.exits("a duplicate answer", rc, 0)
    s.exact("a duplicate is already published", out, "clock %s: already published" % BASEV["clock"])
    s.exact("a duplicate is already published", out, "weather %s: already published" % BASEV["weather"])
    s.exact("a duplicate counts as published", out, "shelf apps: 2 published, 0 unchanged, 0 failed")

    # 11. usage errors, before any dial: a scheme, a path, a tag that is not a commit
    n = hits(site)
    rc, out, err = run_publish(repo, ["--site", "https://x", "--tag", "v1.0.1"])
    s.exits("--site https://x", rc, 2)
    s.ok("--site https://x names the rule",
         "--site wants the Orb Studio site's host (or host:port), no scheme, not 'https://x'" in err, err[:200])
    rc, out, err = run_publish(repo, ["--site", "x/y", "--tag", "v1.0.1"])
    s.exits("--site x/y", rc, 2)
    rc, out, err = run_publish(repo, ["--site", host, "--tag", "nosuch"])
    s.exits("--tag nosuch", rc, 2)
    s.ok("--tag nosuch names the repo", "nosuch is not a commit in" in err, err[:200])
    s.ok("a usage error dials nothing", hits(site) == n, "%d new hits" % (hits(site) - n))

    # 12. GITHUB_STEP_SUMMARY: the section is appended, the file's own words kept first; and
    #     no site sentence anywhere below smuggled the token into the summary (case 13)
    summary = os.path.join(D, "step-summary.md")
    with open(summary, "w") as f:
        f.write("before\n")
    rc, out, err = run_publish(repo, ["--site", host, "--tag", "v1.0.1", "--dry-run"],
                               token=None, summary=summary)
    s.exits("a step summary", rc, 0)
    body = open(summary).read()
    s.ok("the summary keeps what was there", body.startswith("before\n"), repr(body[:40]))
    s.ok("the summary names the section", "### Shelf apps on %s" % host in body, repr(body[:400]))
    s.ok("the summary carries the table header", "| App | Version | Outcome |" in body)
    rows = [ln for ln in body.splitlines() if ln.startswith("| clock |") or ln.startswith("| weather |")]
    s.ok("one table row per shelf app", len(rows) == 2, str(rows))
    s.ok("the summary holds no token", TOKEN not in body)

    # 14. vendored shelf apps (docs/specs/vendored-shelf-design.md): never posted since ruling Q1
    #     (release-flow-design §2.7) — orb-apps publishes them — each reported and counted apart,
    #     whatever its row says, raised, lowered or disagreeing with a container.
    def vend(slug, ver):
        return {"tools/orb-manager/apps/vendored.json": json.dumps({"format": 2, "apps": [
            {"slug": slug, "version": ver, "sha256": "0" * 64, "release": "%s-%s" % (slug, ver),
             "commit": "ab" * 20, "mirror": "%s-%s.orbapp" % (slug, ver), "notices": None,
             "editor_modules": [], "licence": "test fixture", "os_min": None}]})}
    vrepo = make_repo("vendored", [
        (both(app_files("clock", BASEV["clock"], blob=CONT["clock"]),
              dict(vend("weather", "v1.0.0"),
                   **{"tools/orb-manager/apps/weather.orbapp": CONT["weather"]})), ["v1.0.0"]),
        (vend("weather", BASEV["weather"]), ["v1.0.1"]),
        (vend("weather", "v0.0.1"), ["v1.0.2"]),
    ])
    n = hits(site)
    rc, out, err = run_publish(vrepo, ["--site", host, "--tag", "v1.0.1"])
    s.exits("a raised vendored row is no failure", rc, 0)
    s.exact("the vendored app is reported, not posted", out,
            "weather %s: not published: orb-apps publishes this" % BASEV["weather"])
    s.exact("the source-built app beside it is unchanged", out,
            "clock %s: not published: %s unchanged since v1.0.0" % (BASEV["clock"], BASEV["clock"]))
    s.exact("the counts name the vendored row apart", out,
            "shelf apps: 0 published, 1 unchanged, 0 failed, 1 vendored (orb-apps publishes them)")
    s.ok("nothing reached the site", hits(site) == n, "%d new hits" % (hits(site) - n))
    rc, out, err = run_publish(vrepo, ["--site", host, "--tag", "v1.0.2", "--dry-run"], token=None)
    s.exits("a lowered vendored row is not this repo's to judge any more", rc, 0)
    s.exact("and is reported the same way", out, "weather v0.0.1: not published: orb-apps publishes this")

    # 14b. --shelf DIR: the bytes come from the run's embeds, not the tag's tree
    shelf = tempfile.mkdtemp(prefix="publish-shelf-dir-")
    with open(os.path.join(shelf, "clock.orbapp"), "wb") as f:
        f.write(CONT["clock"])
    srepo = make_repo("shelfdir", [
        (app_files("clock", "v0.0.1"), ["v1.0.0"]),
        (app_files("clock", BASEV["clock"], blob=b"not the bytes to post"), ["v1.0.1"]),
    ])
    n = hits(site)
    script(site, (200, {"status": "live", "version": BASEV["clock"]}))
    rc, out, err = run_publish(srepo, ["--site", host, "--tag", "v1.0.1", "--shelf", shelf])
    s.exits("--shelf posts a raised app", rc, 0)
    s.ok("the upload is DIR's container, not the tag's committed bytes",
         hits(site) == n + 1 and site["hits"][-1]["body"] == CONT["clock"], "%d new hits" % (hits(site) - n))
    os.remove(os.path.join(shelf, "clock.orbapp"))
    rc, out, err = run_publish(srepo, ["--site", host, "--tag", "v1.0.1", "--shelf", shelf, "--dry-run"], token=None)
    s.exits("--shelf without the app's file fails", rc, 1)
    s.exact("and names the directory", out, "clock %s: failed: no clock.orbapp in %s" % (BASEV["clock"], shelf))
    rc, out, err = run_publish(srepo, ["--site", host, "--tag", "v1.0.1", "--shelf", os.path.join(shelf, "nope")])
    s.exits("--shelf that is not a directory is a usage error", rc, 2)
    os.rmdir(shelf)
    broken = make_repo("vendored-broken", [
        (both(app_files("clock", BASEV["clock"], blob=CONT["clock"]),
              {"tools/orb-manager/apps/vendored.json": "{not json"}), ["v1.0.0"]),
    ])
    rc, out, err = run_publish(broken, ["--site", host, "--tag", "v1.0.0", "--dry-run"], token=None)
    s.exits("a tag whose vendored.json does not parse fails the release", rc, 1)
    s.ok("and says which file", "vendored.json absent: failed: tools/orb-manager/apps/vendored.json is not JSON" in out, out)


def main():
    s = Suite()
    srv, site = start_stub("127.0.0.1")
    host = "127.0.0.1:%d" % srv.server_address[1]
    try:
        cases(s, site, host)
    finally:
        srv.shutdown()
    for p in SUMMARY_FILES:
        assert TOKEN not in open(p).read(), "the token reached the step summary"
    print("%d assertions ok" % s.n)
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

