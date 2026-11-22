#!/usr/bin/env python3
"""SH1 step 3's structural check of the apps job in release.yml (written by the slice lead).

Run with a python that has PyYAML (in the worker image: the IDF venv's python):
    python3 docs/specs/sh1-3-workflow-check.py
It holds the job that handles ORB_SITE_TOKEN to the shape sh1-3 specifies: tag pushes only,
after the draft, the secret in one step's env and nowhere else, a skip with a notice without it.
"""
import os
import re
import sys

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PATH = os.path.join(ROOT, ".github", "workflows", "release.yml")
fails = []


def need(cond, msg):
    if not cond:
        fails.append(msg)


text = open(PATH).read()
doc = yaml.safe_load(text)
if True in doc and "on" not in doc:
    doc["on"] = doc.pop(True)
jobs = doc["jobs"]

need("pull_request" not in doc["on"] and "pull_request_target" not in doc["on"],
     "release.yml runs on pull requests")
need("orb-studio.net" not in text, "release.yml names orb-studio.net")
need(len(re.findall(r"secrets\.ORB_SITE_TOKEN", text)) == 2,
     "secrets.ORB_SITE_TOKEN appears %d times, not 2" % len(re.findall(r"secrets\.ORB_SITE_TOKEN", text)))

apps = jobs.get("apps")
need(apps is not None, "no apps job")
if apps:
    need(apps.get("if") == "github.event_name == 'push' && github.ref_type == 'tag'",
         "apps job if is %r" % apps.get("if"))
    need(set(apps.get("needs") or []) >= {"build", "publish"}, "apps job does not need build and publish")
    need(apps.get("permissions") == {"contents": "read"}, "apps job permissions are not contents: read")
    env = apps.get("env") or {}
    need(env.get("HAS_SITE_TOKEN") == "${{ secrets.ORB_SITE_TOKEN != '' }}", "HAS_SITE_TOKEN is not computed from the secret")
    need(env.get("ORB_SITE") == "${{ vars.ORB_SITE || 'orb.takacsfamily.com' }}", "ORB_SITE default is not orb.takacsfamily.com via vars.ORB_SITE")
    need("ORB_SITE_TOKEN" not in env, "the token is in the job's env")
    steps = apps.get("steps") or []
    co = [s for s in steps if str(s.get("uses", "")).startswith("actions/checkout")]
    need(co and co[0].get("with", {}).get("fetch-depth") == 0, "apps checkout lacks fetch-depth: 0")
    need(co and co[0].get("with", {}).get("persist-credentials") is False, "apps checkout persists credentials")
    tok = [s for s in steps if "ORB_SITE_TOKEN" in (s.get("env") or {})]
    need(len(tok) == 1, "%d steps carry ORB_SITE_TOKEN in env, not 1" % len(tok))
    if tok:
        s = tok[0]
        need(s.get("if") == "env.HAS_SITE_TOKEN == 'true'", "the token step's if is %r" % s.get("if"))
        need(s["env"]["ORB_SITE_TOKEN"] == "${{ secrets.ORB_SITE_TOKEN }}", "the token step does not take the secret")
        r = s.get("run") or ""
        need("tools/publish_shelf.py" in r and "--dry-run" not in r, "the token step does not run publish_shelf.py")
        need("${{" not in r, "the token step interpolates an expression into its script")
        need(not re.search(r"set -x|echo \"?\$ORB_SITE_TOKEN|printenv|env\b\s*$", r), "the token step may print the token")
    skip = [s for s in steps if s.get("if") == "env.HAS_SITE_TOKEN != 'true'"]
    need(len(skip) == 1, "no single skip step for a missing token")
    if skip:
        r = skip[0].get("run") or ""
        need("::notice::" in r and "--dry-run" in r, "the skip step does not dry-run and notice")
        need("ORB_SITE_TOKEN" not in (skip[0].get("env") or {}), "the skip step carries the token")

for name, job in jobs.items():
    if name == "apps":
        continue
    need("ORB_SITE_TOKEN" not in yaml.safe_dump(job), "job %s mentions ORB_SITE_TOKEN" % name)

for f in fails:
    print("FAIL " + f)
if fails:
    sys.exit(1)
print("sh1-3 workflow check: ok")
