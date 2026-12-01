#!/usr/bin/env python3
"""host_ci_wait_artifact_test.py — the CI artifact waiter, against a stand-in API (design 11.3).

Run:  python3 tools/host_ci_wait_artifact_test.py
Exit 0 = every case ok, 1 on the first FAIL.

ci.yml's host-suite job `needs:` nothing: it builds for six minutes and waits for the shelf's
`embeds` only at the step that reads it. That wait is this tool, and every interesting part of it
is an answer from GitHub's API about a run that is still going: the artifact is there, it is not
there yet, the job that would make it ended `failure`, it ended `cancelled`, it ended `success`
and its upload never came, the API answered 500 once and 200 after, the timeout ran out, and the
environment was not a run at all. None of that can be provoked on purpose inside a real workflow
run, so this suite stands the API in: an http.server on 127.0.0.1 answers the two endpoints the
tool reads from a scripted queue, and records the headers it got.

The tool is driven in a subprocess with --interval well under a second, so the whole suite runs in
seconds, and with a token every case searches for in everything it printed: the waiter is handed
GH_TOKEN and must never say it back.
"""
import http.server
import json
import os
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(HERE, "ci_wait_artifact.py")

REPO = "gregtakacs/gorb-os"
RUN = "1841693204"
TOKEN = "ghp_hostWaitTestToken_9d41c2"    # fake, and searched for in every line of output
SHELF = "shelf (apps, vendored, baked themes)"    # the display name ci.yml's prefix matches
FAST = ["--interval", "0.02"]


class Suite:
    """One ok line per case, and it dies on the first FAIL."""

    def __init__(self):
        self.n = 0

    def ok(self, case, cond, detail=""):
        if not cond:
            print("FAIL %s%s" % (case, (": " + detail) if detail else ""))
            sys.exit(1)
        self.n += 1
        print("ok   %s" % case)

    def exits(self, case, got, want, out):
        self.ok("%s (exit %d)" % (case, want), got == want,
                "exit %d, want %d\n%s" % (got, want, out))


# ---- the stand-in API ---------------------------------------------------------------------

def start_api():
    """A GitHub in one class: /artifacts and /jobs answer from queues, last answer sticking."""
    state = {"artifacts": [], "jobs": [], "hits": [], "auth": [], "lock": threading.Lock()}

    def answer(kind):
        with state["lock"]:
            q = state[kind]
            got = q.pop(0) if len(q) > 1 else (q[0] if q else (200, {}))
            state["hits"].append(kind)
        return got

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            kind = "artifacts" if "/artifacts" in self.path else "jobs"
            with state["lock"]:
                state["auth"].append(self.headers.get("authorization"))
            st, payload = answer(kind)
            if kind == "artifacts" and st == 200 and "total_count" not in payload:
                payload = dict(payload, total_count=0, artifacts=[])
            if kind == "jobs" and st == 200 and "jobs" not in payload:
                payload = dict(payload, jobs=[])
            raw = json.dumps(payload).encode()
            self.send_response(st)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_a):
            pass

    class Quiet(http.server.ThreadingHTTPServer):
        def handle_error(self, *_a):
            pass

    srv = Quiet(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    return srv, state


def script(state, artifacts=(), jobs=()):
    """The answers the next rounds get, in order; the last of each list sticks."""
    with state["lock"]:
        state["artifacts"], state["jobs"] = list(artifacts), list(jobs)
        state["hits"] = []


def job(name, status, conclusion=None):
    return {"name": name, "status": status, "conclusion": conclusion}


GOING = job(SHELF, "in_progress")
UP = (200, {"total_count": 1, "artifacts": [{"name": "embeds"}]})
DOWN = (200, {"total_count": 0, "artifacts": []})
DONE = lambda j: (200, {"jobs": [j]})


# ---- driving the tool ---------------------------------------------------------------------

def child_env(api, run=RUN, token=TOKEN, repo=REPO):
    """The runner's environment for one case: the token in the env only, and no proxies (the
    cases dial 127.0.0.1, and an egress proxy would answer before the stub does)."""
    e = dict(os.environ)
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
              "all_proxy", "ALL_PROXY"):
        e.pop(k, None)
    e["no_proxy"] = e["NO_PROXY"] = "localhost,127.0.0.1,::1"
    e["GITHUB_API_URL"] = "http://127.0.0.1:%d" % api
    e["GITHUB_REPOSITORY"], e["GITHUB_RUN_ID"], e["GH_TOKEN"] = repo or "", run or "", token or ""
    return e


def wait(env, extra=FAST, timeout=60):
    """One run of the waiter; returns (rc, every byte it printed)."""
    r = subprocess.run([sys.executable, TOOL, "--name", "embeds", "--job-prefix", "shelf"] + extra,
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def say(s, state, case, api, env_kw, script_kw, want_rc, wants=(), absent=(), extra=()):
    """One case: script it, run the waiter, check the exit code and the lines."""
    script(state, **script_kw)
    rc, out = wait(child_env(api, **env_kw), FAST + list(extra))
    s.exits(case, rc, want_rc, out)
    for w in wants:
        s.ok("%s: says %r" % (case, w), w in out, out)
    for a in (TOKEN,) + tuple(absent):
        s.ok("%s: prints no %s" % (case, "token" if a == TOKEN else a), a not in out, out)
    return out


def cases(s, state, api):
    # 1. The artifact is already up: one round, no waiting, and the shelf's job is never asked
    #    about at all (the answer the 2026-11-30 run would have taken was 12 s of this job's time).
    out = say(s, state, "an artifact that is already there", api, {},
              dict(artifacts=[UP], jobs=[DONE(GOING)]), 0,
              wants=["embeds is ready (after"])
    with state["lock"]:
        hits = list(state["hits"])
    s.ok("the round that finds it is the first artifact answer",
         hits == ["artifacts"], "%r" % hits)

    # 2. It appears on the third round: the waiter keeps asking and stops the moment it is up.
    out = say(s, state, "an artifact that comes late", api, {},
              dict(artifacts=[DOWN, DOWN, UP], jobs=[DONE(GOING)]), 0,
              wants=["embeds is ready (after"])
    with state["lock"]:
        hits = list(state["hits"])
    s.ok("the third round is the third artifact answer", hits.count("artifacts") == 3, "%r" % hits)
    s.ok("a job that is still going is not a reason to give up", hits.count("jobs") == 2, "%r" % hits)

    # 3. The shelf failed: the file will never come, and the words say which job and how.
    say(s, state, "the producer job failed", api, {},
        dict(artifacts=[DOWN], jobs=[DONE(job(SHELF, "completed", "failure"))]), 1,
        wants=["::error::the shelf (apps, vendored, baked themes) job ended failure: "
               "there is no embeds to test"],
        absent=["did not appear within"])

    # 4. A cancelled run is the same finding in another word, not a timeout.
    say(s, state, "the producer job was cancelled", api, {},
        dict(artifacts=[DOWN], jobs=[DONE(job(SHELF, "completed", "cancelled"))]), 1,
        wants=["ended cancelled"], absent=["did not appear within"])

    # 5. The producer's name is matched at the start, so a display name with a matrix suffix
    #    (or an `if:` that renamed it) is still the job the wait is about.
    say(s, state, "a matrix-suffixed display name still matches the prefix", api, {},
        dict(artifacts=[DOWN], jobs=[DONE(job("shelf (apps, vendored, baked themes) (ubuntu-24.04)",
                                             "completed", "skipped"))]), 1,
        wants=["ended skipped"])

    # 6. It went green and the upload never came: the grace is spent looking, and then said.
    #    --timeout 1 caps the 60 s grace at the caller's own deadline, which is the other half
    #    of what this proves: the grace never outlives the timeout the workflow asked for.
    say(s, state, "a green job whose upload never came", api, {},
        dict(artifacts=[DOWN], jobs=[DONE(job(SHELF, "completed", "success"))]), 1,
        wants=["ended success: up to 60 s for its embeds upload",
               "::error::the shelf (apps, vendored, baked themes) job succeeded but no embeds "
               "artifact appeared"],
        absent=["is ready"], extra=["--timeout", "1"])

    # 7. The grace is a wait, not an answer: an upload that lands during it still wins, and the
    #    caller never sees a failure for a file that is there.
    say(s, state, "an upload that lands during the grace", api, {},
        dict(artifacts=[DOWN, DOWN, UP], jobs=[DONE(job(SHELF, "completed", "success"))]), 0,
        wants=["embeds is ready (after", "up to 60 s for its embeds upload"],
        extra=["--timeout", "30"])

    # 8. One 500 is a bad round, not a bad outcome; and one bad status is told once, not per round.
    out = say(s, state, "the API answers 500 once", api, {},
              dict(artifacts=[(500, {"message": "Server Error"}), (500, {}), UP],
                   jobs=[DONE(GOING)]), 0,
              wants=["the API gave HTTP 500: trying again", "embeds is ready"])
    s.ok("a repeated 500 is told once", out.count("HTTP 500") == 1, out)

    # 9. Nothing comes: the timeout is the finding, in the seconds the caller asked for.
    say(s, state, "the artifact never comes", api, {},
        dict(artifacts=[DOWN], jobs=[DONE(GOING)]), 1,
        wants=["::error::embeds did not appear within 0.3 s"], absent=["is ready"],
        extra=["--timeout", "0.3"])

    # 10. Every request carried the run's own token, and only the run's.
    with state["lock"]:
        auths = list(state["auth"])
    s.ok("every request bore the run's token as its bearer",
         auths and all(a == "Bearer " + TOKEN for a in auths), "%r" % auths[:3])

    # 11. Not a run: the missing piece of the environment is named, and so is the usage line.
    for key, kw in (("GITHUB_RUN_ID", "run"), ("GITHUB_REPOSITORY", "repo"), ("GH_TOKEN", "token")):
        rc, out = wait(child_env(api, **{kw: ""}))
        s.exits("%s unset is a usage error" % key, rc, 2, out)
        s.ok("%s unset names the variable" % key, key in out, out)
        s.ok("%s unset prints the usage line" % key, "usage: ci_wait_artifact.py" in out, out)

    # 12. Seconds below zero are a usage error, before the first request.
    for bad in (["--interval", "0"], ["--timeout", "0"], ["--interval", "-1"]):
        rc, out = wait(child_env(api), FAST + bad)
        s.exits("%s is refused" % " ".join(bad), rc, 2, out)
        s.ok("%s is refused before the first request" % " ".join(bad), "usage:" in out, out)

    # 13. The default ci.yml relies on is still the one in its step: 2400 s of shelf.
    r = subprocess.run([sys.executable, TOOL, "--help"], cwd=ROOT, env=child_env(api),
                       capture_output=True, text=True, timeout=60)
    s.exits("--help exits 0", r.returncode, 0, r.stdout + r.stderr)
    s.ok("--help names the default timeout the workflow depends on",
         "default 2400" in r.stdout, r.stdout)


def main():
    s = Suite()
    srv, state = start_api()
    api = srv.server_address[1]
    try:
        cases(s, state, api)
    finally:
        srv.shutdown()
    print("%d cases ok" % s.n)
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
