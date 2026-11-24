#!/usr/bin/env python3
"""K1 step 5's structural check of the release workflows (written by the slice lead).

Run with a python that has PyYAML (in the worker image: the IDF venv's python):
    python3 docs/specs/k1-5-workflow-check.py
Exit 0 when release.yml and release-check.yml carry the signing wiring k1-5 specifies.
"""
import os
import re
import sys

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
WF = os.path.join(ROOT, ".github", "workflows")
SECRET = "secrets.ORB_RELEASE_SIGNING_KEY"
fails = []


def need(cond, msg):
    if not cond:
        fails.append(msg)


def load(name):
    with open(os.path.join(WF, name)) as f:
        text = f.read()
    doc = yaml.safe_load(text)
    if True in doc and "on" not in doc:
        doc["on"] = doc.pop(True)
    return doc, text


def steps_of(job):
    return job.get("steps", []) or []


def run_of(s):
    return s.get("run", "") or ""


def find(steps, pred):
    for i, s in enumerate(steps):
        if pred(s):
            return i
    return -1


def uses_secret_value(v):
    """A reference to the key's VALUE (not only a presence test like `!= ''`)."""
    if not isinstance(v, str) or SECRET not in v:
        return False
    return not re.fullmatch(r"\$\{\{\s*" + re.escape(SECRET) + r"\s*!=\s*''\s*\}\}", v.strip())


def signing_step_ok(s, what):
    env = s.get("env", {}) or {}
    r = run_of(s)
    need(any(uses_secret_value(v) for v in env.values()), f"{what}: the step that signs takes the key from its own env")
    need("umask 077" in r, f"{what}: the key file is written under umask 077")
    need("RUNNER_TEMP" in r, f"{what}: the key file lives under $RUNNER_TEMP")
    need(re.search(r"trap\b[^\n]*rm\b", r) is not None, f"{what}: a trap removes the key file")


rel, rel_text = load("release.yml")
jobs = rel.get("jobs", {})

# No job-level env and no `with:` may carry the key's value; steps only.
for jname, job in jobs.items():
    for k, v in (job.get("env", {}) or {}).items():
        need(not uses_secret_value(v), f"job {jname}: env {k} carries the release key's value (step env only)")
    for s in steps_of(job):
        for k, v in (s.get("with", {}) or {}).items():
            need(not uses_secret_value(v), f"job {jname}: a `with:` carries the release key")

# sign
sign = jobs.get("sign")
need(sign is not None, "release.yml has a `sign` job")
if sign:
    need(sign.get("environment") == "release", "sign: environment: release")
    need("tag" in str(sign.get("if", "")), "sign: runs only for a tag")
    ss = steps_of(sign)
    allrun = "\n".join(run_of(s) for s in ss)
    need("--release-check" in allrun, "sign: make_trusted_keys.py --release-check")
    need("make_trusted_keys.py --check" in allrun, "sign: make_trusted_keys.py --check")
    need("ORB_RELEASE_SIGNING_KEY is not set" in allrun, "sign: the missing-secret error names the secret")
    need("key-id" in allrun, "sign: the key's id is held to keys/release/")
    # BF21 (bf-v191 firmware spec §21, one build per release): the built-in bundle is the
    # firmware job's release file, signed there; the sign job takes it unchanged and signs
    # only the shelf apps. The key's handling is held exactly as before, on that step.
    sneeds = sign.get("needs", [])
    sneeds = [sneeds] if isinstance(sneeds, str) else sneeds
    need("firmware" in sneeds, "sign: needs firmware (it takes the one build's signed file)")
    need("build" not in sneeds, "sign: does not wait on build (build embeds what sign uploads)")
    i_sign = find(ss, lambda s: "sign-app" in run_of(s))
    need(i_sign >= 0, "sign: one step signs the shelf apps")
    if i_sign >= 0:
        signing_step_ok(ss[i_sign], "sign")
        need("key-id" in run_of(ss[i_sign]) and "keys/release/" in run_of(ss[i_sign]),
             "sign: the signing step holds the key's id to keys/release/")
    need("sign-bundle" not in allrun, "sign: never re-signs the bundle (the firmware job signed the one build)")
    sdl = find(ss, lambda s: "download-artifact" in str(s.get("uses", "")) and (s.get("with", {}) or {}).get("name") == "dist-firmware")
    need(sdl >= 0, "sign: downloads the firmware job's dist-firmware")
    semb = find(ss, lambda s: "internal/firmware/bundle/orb-firmware.zip" in run_of(s) and "cp " in run_of(s))
    need(sdl >= 0 and semb > sdl, "sign: the built-in bundle is dist-firmware's file, copied in")
    if semb >= 0:
        need("--digest-check" in run_of(ss[semb]) and "sha256sum" in run_of(ss[semb]),
             "sign: the embedded bundle's digest is held to dist-firmware's")
    need("verify-bundle" in allrun and "verify-app" in allrun, "sign: verifies the bundle and the apps it uploads")
    up = find(ss, lambda s: "upload-artifact" in str(s.get("uses", "")) and (s.get("with", {}) or {}).get("name") == "signed-embeds")
    need(up >= 0, "sign: uploads artifact signed-embeds")

# build
build = jobs.get("build", {})
needs = build.get("needs", [])
needs = [needs] if isinstance(needs, str) else needs
need("sign" in needs, "build: needs sign")
need("firmware" in needs, "build: needs firmware (it embeds the one build)")
bif = str(build.get("if", ""))
need("needs.sign.result" in bif and "skipped" in bif and "cancelled" in bif, "build: runs after a skipped sign (by-hand run)")
need("needs.firmware.result == 'success'" in bif, "build: runs only after the firmware job succeeded")
bs = steps_of(build)
dl = find(bs, lambda s: "download-artifact" in str(s.get("uses", "")) and (s.get("with", {}) or {}).get("name") == "signed-embeds")
need(dl >= 0, "build: downloads signed-embeds")
if dl >= 0:
    need("tag" in str(bs[dl].get("if", "")), "build: downloads signed-embeds only on a tag")
fdl = find(bs, lambda s: "download-artifact" in str(s.get("uses", "")) and (s.get("with", {}) or {}).get("name") == "dist-firmware")
need(fdl >= 0 and not bs[fdl].get("if"), "build: downloads dist-firmware on every run")
need(fdl > dl >= 0, "build: dist-firmware lands after signed-embeds, so nothing overwrites the embedded bundle after its check")
emb = find(bs, lambda s: "--digest-check" in run_of(s))
need(emb > fdl >= 0, "build: the embed step follows the dist-firmware download")
if emb >= 0:
    er = run_of(bs[emb])
    need("cp " in er and "internal/firmware/bundle/orb-firmware.zip" in er and 'want=$(sha256sum "${zips[0]}"' in er,
         "build: the embedded bundle digest == dist-firmware's (want taken from the artifact)")
need(any("::notice::" in run_of(s) and "unsigned" in run_of(s) for s in bs), "build: a by-hand run says it is unsigned")
need(SECRET not in yaml.safe_dump(build), "build: never sees the release key")

# firmware
fw = jobs.get("firmware", {})
need(fw.get("environment") == "release", "firmware: environment: release")
fs = steps_of(fw)
i_pack = find(fs, lambda s: "orb-firmware.sh '" in run_of(s) or "orb-firmware.sh \"" in run_of(s))
i_fsign = find(fs, lambda s: "sign-bundle" in run_of(s))
need(i_pack >= 0 and i_fsign > i_pack, "firmware: signs after packing")
if i_fsign >= 0:
    signing_step_ok(fs[i_fsign], "firmware")
    need("tag" in str(fs[i_fsign].get("if", "")) or "ref_type" in run_of(fs[i_fsign]), "firmware: signs only on a tag")
frun = "\n".join(run_of(s) for s in fs[i_fsign:]) if i_fsign >= 0 else ""
need("verify-bundle" in frun and "--check" in frun, "firmware: --check and verify-bundle after signing")
need(any("::notice::" in run_of(s) and "unsigned" in run_of(s) for s in fs), "firmware: a by-hand run says the file is unsigned")

# publish
pub = jobs.get("publish", {})
need(pub.get("environment") == "release", "publish: environment: release")
ps = steps_of(pub)
i_sums = find(ps, lambda s: s.get("name") == "Checksums")
i_sig = find(ps, lambda s: "sign-sums" in run_of(s))
i_draft = find(ps, lambda s: "gh release create" in run_of(s))
need(i_sums >= 0 and i_sums < i_sig < i_draft, "publish: sign-sums after Checksums and before the draft")
if i_sig >= 0:
    signing_step_ok(ps[i_sig], "publish")
    need("sha256sums.txt.sig" in run_of(ps[i_sig]) and '--tag "$VERSION"' in run_of(ps[i_sig]), "publish: signs into dist/sha256sums.txt.sig for $VERSION")
prun = "\n".join(run_of(s) for s in ps)
need("verify-sums" in prun, "publish: verify-sums")
checks = [run_of(s) for s in ps if "release_assets_check.py" in run_of(s)]
need(any("--dist" in r and "--require-sig" in r for r in checks), "publish: --dist check requires the .sig")
need(any("--release" in r and "--require-sig" in r for r in checks), "publish: --release check requires the .sig")

# apps still after publish; nobody else holds the key
need("publish" in (jobs.get("apps", {}).get("needs") or []), "apps: still needs publish")
for jname, job in jobs.items():
    if jname in ("sign", "firmware", "publish"):
        continue
    need(SECRET not in yaml.safe_dump(job), f"job {jname}: must not reference the release key")

# release-check.yml
rc, rc_text = load("release-check.yml")
need("verify-sums" in rc_text, "release-check.yml: verifies sha256sums.txt.sig when present")
need(SECRET not in rc_text, "release-check.yml: holds no key")

if fails:
    for f in fails:
        print("FAIL", f)
    print(f"k1-5-workflow-check: {len(fails)} failed")
    sys.exit(1)
print("k1-5-workflow-check: ok")
