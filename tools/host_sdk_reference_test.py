#!/usr/bin/env python3
"""Host suite for apps/SDK-REFERENCE.md: the reference may not drift from the SDK.

    python3 tools/host_sdk_reference_test.py

Checks that
  * every call named in a "Call" table of the reference is an import in binds.json, or a helper
    the SDK headers (orb.h, orb_stage.h, orb_dial.h, orb_rt.c) define;
  * every import binds.json lists appears in the reference;
  * the caps the reference's cap table names are exactly the firmware's owned caps
    (orbapp_caps_names in main/app/orb_app_manifest.c);
  * the file rides the SDK tarball's members.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "apps", "sdk")
DOC = open(os.path.join(ROOT, "apps", "SDK-REFERENCE.md")).read()

FAILS = []
CHECKS = [0]


def ck(cond, what):
    CHECKS[0] += 1
    if not cond:
        FAILS.append(what)
        print("FAIL:", what)


binds = set(json.load(open(os.path.join(SDK, "binds.json")))["binds"])
imports = {"orb_" + b for b in binds}
# libc math shims name the OS's trig imports differently (orb_sin ... in libc/math.h): those
# are reached as sin(), not as orb_sin(), and the reference does not list them.
helpers = set()
for f in ("orb.h", "orb_stage.h", "orb_dial.h", "orb_rt.c"):
    text = open(os.path.join(SDK, f)).read()
    for m in re.finditer(r"^(?:static inline [^(\n]*?|void |int32_t )\b(orb_\w+)\s*\(", text, re.M):
        helpers.add(m.group(1))

named = []
in_calls = False
for line in DOC.splitlines():
    if line.startswith("|"):
        if re.match(r"\|\s*(Call|Entry point|Gesture|Cap|What|Group)\b", line):
            in_calls = line.lstrip("| ").startswith("Call")
        if not in_calls:
            continue
    m = re.match(r"\|\s*`(orb_\w+)`\s*\|", line)
    if m:
        named.append(m.group(1))

ck(len(named) > 100, "the reference names its calls in tables (%d found)" % len(named))
for n in named:
    ck(n in imports or n in helpers, "%s is in binds.json or a header helper" % n)
bare = {n for n in named}
for b in sorted(binds):
    if b in ("sin", "cos", "asin", "acos", "atan2", "fmod"):
        continue  # reached through math.h
    ck("orb_" + b in bare, "binds.json's %s is in the reference" % b)

# caps
fw = open(os.path.join(ROOT, "main", "app", "orb_app_manifest.c")).read()
m = re.search(r"NAMES\[CAP_N - CAP_POWER\] = \{([^}]*)\}", fw)
fw_caps = set(re.findall(r'"(\w+)"', m.group(1))) if m else set()
ck(len(fw_caps) >= 9, "the firmware's cap table was read (%d)" % len(fw_caps))
sec = DOC.split("### How the owner sees a cap", 1)[1].split("What the refusals look like", 1)[0]
doc_caps = set(re.findall(r"^\|\s*`(\w+)`\s*\|", sec, re.M))
ck(doc_caps == fw_caps, "the cap table names the firmware's caps (doc %s, firmware %s)" % (sorted(doc_caps), sorted(fw_caps)))

# the tarball
sdk_py = open(os.path.join(SDK, "orbsdk.py")).read()
ck('"SDK-REFERENCE.md"' in sdk_py, "orbsdk.py's dist members carry SDK-REFERENCE.md")

print("%d checks, %d failed" % (CHECKS[0], len(FAILS)))
sys.exit(1 if FAILS else 0)
