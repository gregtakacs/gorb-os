#!/usr/bin/env python3
"""ci_wait_artifact.py — wait for one artifact of one other job of THIS run.

    ci_wait_artifact.py --name NAME --job-prefix PREFIX [--timeout SECONDS] [--interval SECONDS]

A job that reads one artifact of one other job does not have to wait for that job to START:
ci.yml's host-suite job builds its firmware for six minutes, and only its last step reads the
shelf's `embeds`. So that job `needs:` nothing and waits here instead, right before the step that
reads the artifact: this asks this run's own job list and artifact list until the file is there,
which lets the two jobs run at the same time.

Each round asks for the run's artifacts by name; the moment one is there it prints
`NAME is ready (after N s)` and exits 0. Until then it reads the run's jobs: a job whose name
starts with PREFIX (the shelf job's display name is longer than its id) that ended anything but
success means the file will never come, which is said in those words and exits 1. A PREFIX job
that succeeded has room for its upload step, which is a job's last one: 60 more seconds, then the
same exit 1. Nothing appearing within --timeout (default 2400 s, polled every --interval 10 s) is
a third exit 1.

A GitHub answer that is a server error, or no answer at all, is retried on the next round and
never fatal before the timeout: a flaky request is not a missing artifact. Only this run's
read-only token (GH_TOKEN) is used, and it is never printed.

Stdlib only: the job runs it inside the IDF container's own python3, before anything is installed.
Exit 0 ready, 1 not coming, 2 on a usage error (including an environment GitHub Actions did not set).
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

USAGE = ("usage: ci_wait_artifact.py --name NAME --job-prefix PREFIX "
         "[--timeout SECONDS] [--interval SECONDS]")
DEFAULT_TIMEOUT = 2400.0
DEFAULT_INTERVAL = 10.0
# The upload is its job's last step: a job that succeeded seconds ago may still be writing it.
GRACE_S = 60.0
REQUEST_TIMEOUT_S = 30.0


class ApiError(Exception):
    """One round's failure to read the API: a status line, never a token."""


def secs(x):
    """Seconds as the caller wrote them: 2400, not 2400.0."""
    return "%d" % x if float(x).is_integer() else "%g" % x


def get_json(url, token):
    """One GET: the parsed body, or ApiError saying the status."""
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "gorb-os-ci-wait-artifact",
    })
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise ApiError("HTTP %d" % e.code)
    except urllib.error.URLError as e:
        raise ApiError("%s" % e.reason)
    except (OSError, ValueError) as e:
        raise ApiError("%s: %s" % (type(e).__name__, e))


def artifact_count(body):
    """How many of this run's artifacts the answer names (the API filters by name for us)."""
    return int(body.get("total_count") or 0)


def ended_job(body, prefix):
    """(name, conclusion) of the first PREFIX job of this run that is over, or None. `success`
    counts as over: the caller has grace for its upload, and the artifact's absence after that is
    the finding."""
    for job in body.get("jobs") or []:
        name = str(job.get("name") or "")
        if not name.startswith(prefix) or job.get("status") != "completed":
            continue
        return name, str(job.get("conclusion") or "")
    return None


def wait(args):
    """The rounds. 0 when the artifact is up, 1 when it is not coming."""
    base = "%s/repos/%s/actions/runs/%s" % (args.api.rstrip("/"), urllib.parse.quote(args.repo, safe="/"),
                                            urllib.parse.quote(args.run, safe=""))
    started = time.monotonic()
    deadline = started + args.timeout
    ok_at, ok_job = None, None
    told = set()

    def complain(why):
        if why not in told:
            told.add(why)
            print("ci_wait_artifact: the API gave %s: trying again" % why)

    while True:
        # the timeout, or the grace once the producer job finished green
        limit = deadline if ok_at is None else min(deadline, ok_at + GRACE_S)
        now = time.monotonic()
        if now >= limit:
            break
        try:
            body = get_json("%s/artifacts?per_page=100&name=%s"
                            % (base, urllib.parse.quote(args.name)), args.token)
        except ApiError as why:
            complain(str(why))
            body = None
        if body is not None and artifact_count(body) >= 1:
            print("%s is ready (after %d s)" % (args.name, round(now - started)))
            return 0
        try:
            jobs = get_json("%s/jobs?per_page=100" % base, args.token)
        except ApiError as why:
            complain(str(why))
            jobs = None
        if jobs is not None:
            done = ended_job(jobs, args.prefix)
            if done is not None:
                name, conclusion = done
                if conclusion == "success":
                    if ok_at is None:
                        print("%s ended success: up to %d s for its %s upload"
                              % (name, GRACE_S, args.name))
                    ok_at, ok_job = now, name
                else:
                    print("::error::the %s job ended %s: there is no %s to test"
                          % (name, conclusion or "unknown", args.name))
                    return 1
        time.sleep(max(0.0, min(args.interval, limit - time.monotonic())))

    if ok_job is not None:
        print("::error::the %s job succeeded but no %s artifact appeared" % (ok_job, args.name))
    else:
        print("::error::%s did not appear within %s s" % (args.name, secs(args.timeout)))
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ci_wait_artifact.py", add_help=True,
                                 description="Wait for one artifact of one other job of this run.")
    ap.add_argument("--name", required=True, help="the artifact to wait for (embeds)")
    ap.add_argument("--job-prefix", required=True, dest="prefix",
                    help="the producing job's name, or its start (the API lists display names)")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, metavar="SECONDS",
                    help="give up after this long (default %s)" % secs(DEFAULT_TIMEOUT))
    ap.add_argument("--interval", type=float, default=DEFAULT_INTERVAL, metavar="SECONDS",
                    help="ask again this often (default %s)" % secs(DEFAULT_INTERVAL))
    args = ap.parse_args(argv)
    if args.timeout <= 0 or args.interval <= 0:
        sys.stderr.write("ci_wait_artifact: --timeout and --interval are seconds above zero\n%s\n" % USAGE)
        return 2
    args.api = os.environ.get("GITHUB_API_URL") or "https://api.github.com"
    args.token = os.environ.get("GH_TOKEN") or ""
    args.repo = os.environ.get("GITHUB_REPOSITORY") or ""
    args.run = os.environ.get("GITHUB_RUN_ID") or ""
    missing = [k for k, v in (("GITHUB_REPOSITORY", args.repo), ("GITHUB_RUN_ID", args.run),
                              ("GH_TOKEN", args.token)) if not v]
    if missing:
        sys.stderr.write("ci_wait_artifact: %s is not in the environment, and this is not a run\n%s\n"
                         % (", ".join(missing), USAGE))
        return 2
    return wait(args)


if __name__ == "__main__":
    sys.exit(main())
