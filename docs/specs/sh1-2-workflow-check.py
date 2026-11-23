#!/usr/bin/env python3
"""SH1 step 2's structural check of the release workflows (written by the slice lead).

Run with a python that has PyYAML (in the worker image: the IDF venv's python):
    python3 docs/specs/sh1-2-workflow-check.py
Exit 0 when release.yml, release-check.yml and notarize.yml carry the wiring sh1-2 specifies.
"""
import os
import re
import sys

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
WF = os.path.join(ROOT, ".github", "workflows")
fails = []


def need(cond, msg):
    if not cond:
        fails.append(msg)


def load(name):
    with open(os.path.join(WF, name)) as f:
        doc = yaml.safe_load(f)
    # PyYAML reads the bare key `on` as True
    if True in doc and "on" not in doc:
        doc["on"] = doc.pop(True)
    return doc


def runs(steps):
    return [(s.get("name", ""), s.get("run", "") or "", s) for s in steps]


def index_of(steps, pred):
    for i, s in enumerate(steps):
        if pred(s):
            return i
    return -1


rel = load("release.yml")
jobs = rel["jobs"]
build = jobs["build"]["steps"]
uploads = [s for s in build if str(s.get("uses", "")).startswith("actions/upload-artifact")]
names = [s.get("with", {}).get("name") for s in uploads]
need("dist-web" not in names, "build still uploads orb-web as a dist-* artifact (dist-web)")
need("web-release" in names, "build does not keep orb-web as the web-release artifact")
need("dist-runtimes" in names, "build does not upload dist-runtimes")
rt = [s for s in uploads if s.get("with", {}).get("name") == "dist-runtimes"]
need(rt and "bin/runtimes/orb-runtimes-" in rt[0]["with"].get("path", ""),
     "dist-runtimes does not upload bin/runtimes/orb-runtimes-*.zip")
i_build = index_of(build, lambda s: "packaging/orb-runtimes.py" in (s.get("run") or "")
                   and "--check" not in (s.get("run") or ""))
i_check = index_of(build, lambda s: "packaging/orb-runtimes.py --check" in (s.get("run") or ""))
i_up = index_of(build, lambda s: s.get("with", {}).get("name") == "dist-runtimes")
need(i_build >= 0, "build has no step running packaging/orb-runtimes.py")
need(i_check > i_build, "the runtimes --check does not run after the runtimes build")
need(i_up > i_check, "dist-runtimes is uploaded before the runtimes check")
if i_check >= 0:
    r = build[i_check]["run"]
    need("python3 -m zipfile -e" in r and "sha256sum" in r,
         "the runtimes way-out check does not unpack with python's zipfile and re-hash with sha256sum")
need(any("packaging/orb-web.sh" in (s.get("run") or "") for s in build), "orb-web is no longer built")

pub = jobs["publish"]["steps"]
i_sums = index_of(pub, lambda s: "sha256sum -- *" in (s.get("run") or ""))
i_dist = index_of(pub, lambda s: "release_assets_check.py --dist" in (s.get("run") or ""))
i_draft = index_of(pub, lambda s: "gh release create" in (s.get("run") or ""))
i_after = index_of(pub, lambda s: "release_assets_check.py --release" in (s.get("run") or ""))
need(i_sums >= 0 and i_dist > i_sums, "publish: the --dist check does not follow the Checksums step")
need(i_draft > i_dist, "publish: the --dist check does not run before the draft")
need(i_after > i_draft, "publish: the --release check does not run after the draft")
if i_dist >= 0:
    r = pub[i_dist]["run"]
    for want in ('--require "orb-runtimes-$VERSION.zip"', '--require "orb-firmware-$os.zip"'):
        need(want in r, "publish: the --dist check lacks %s" % want)
if i_after >= 0:
    need("gh release view" in pub[i_after]["run"] and "--json assets" in pub[i_after]["run"],
         "publish: the after-draft check does not read the draft's assets with gh release view --json assets")
need(jobs["publish"].get("if") == "github.ref_type == 'tag'", "publish's if changed")

rc = load("release-check.yml")
need(rc["on"].get("release", {}).get("types") == ["published"], "release-check: not on release published")
need("tag" in (rc["on"].get("workflow_dispatch") or {}).get("inputs", {}), "release-check: no tag input")
need(rc.get("permissions") == {"contents": "read"}, "release-check: permissions are not contents: read")
text = open(os.path.join(WF, "release-check.yml")).read()
need("secrets." not in text, "release-check uses a secret")
for job in rc["jobs"].values():
    for s in job.get("steps", []):
        r = s.get("run") or ""
        need(not re.search(r"\$\{\{[^}]*(inputs\.|github\.event\.)", r),
             "release-check: an untrusted value is interpolated into a run script (step %r)" % s.get("name"))
need("release_assets_check.py --release" in text, "release-check does not run release_assets_check.py --release")

nz = load("notarize.yml")
for job in nz["jobs"].values():
    st = job.get("steps", [])
    i_att = index_of(st, lambda s: "gh release upload" in (s.get("run") or ""))
    if i_att >= 0:
        i_chk = index_of(st, lambda s: "release_assets_check.py --release" in (s.get("run") or ""))
        need(i_chk > i_att, "notarize: no release_assets_check.py --release after the upload")
        if i_chk >= 0:
            need(not re.search(r"\$\{\{[^}]*inputs\.", st[i_chk].get("run") or ""),
                 "notarize: the check interpolates inputs into its script")

for f in fails:
    print("FAIL " + f)
if fails:
    sys.exit(1)
print("sh1-2 workflow check: ok")
