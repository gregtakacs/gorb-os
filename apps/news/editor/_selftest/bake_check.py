#!/usr/bin/env python3
"""The news editor's bake, checked in real Chrome (the browser's half of news-editor.test.js).

    python3 apps/news/editor/_selftest/bake_check.py

Stages bake.html beside the runtime's baker, words and fonts sheet and the editor's own files in
a folder Chrome can read, runs it headless, and checks every theme it prints:
  - Scope and Paper are the hand-baked looks: every row and frame of hand-baked.json, as the
    node suite proves of node's bake, now of the browser's;
  - it reads back through orbbundle and theme_schema, and the shipped orb_clock3.c projects it
    under the news slug (the dial's reader), every label's panel as the reader takes it;
  - it binds as apps/news/main.c binds it: tools/host_news_test.py's check_theme, compiled with
    the shipped main/stage/orb_label.c: each face's values are exactly the OS's measure of the
    font its labels name, the values are layout 1 or 2, and every screen fits the glass in them;
  - the design region is carried, stamped with news' version.txt;
and prints each one's size and the PSRAM its label planes take while the app shows. A design
refused must be refused for its reason. NEWS_BAKE_KEEP=<dir> keeps the themes (rebake_shelf.py
keeps Scope and Paper from it for the shelf, the two news defaults).
"""
import base64
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import orbbundle as ob          # noqa: E402
import theme_schema as ts       # noqa: E402
import host_clock3_test as H3   # noqa: E402
import orbchrome as oc          # noqa: E402
import theme_plan as tp         # noqa: E402

_hn = importlib.util.spec_from_file_location("host_news_test", os.path.join(ROOT, "tools", "host_news_test.py"))
HN = importlib.util.module_from_spec(_hn)
_hn.loader.exec_module(HN)

STAGE_NAME, PROFILE_NAME = "news-bake-check", "news-bake-profile"
RUNTIME = os.path.join(ROOT, "tools", "orb-manager", "web", "runtime")
EDITOR = os.path.dirname(HERE)
APPV = open(os.path.join(EDITOR, "..", "version.txt")).read().strip()
HAND = json.load(open(os.path.join(HERE, "hand-baked.json")))
EQUAL = {"scope": "news-scope.orbtheme", "paper": "news-paper.orbtheme"}
REFUSE = {"picture-missing": "news.bake.need-picture", "headlines-too-tall": "news.bake.list-too-tall"}
OWNERR = {"evil": "news.own.not-a-font"}


def stage(stage_dir):
    for src in [os.path.join(HERE, "bake.html"), os.path.join(RUNTIME, "baker@1", "orbtheme-baker.js"),
                os.path.join(RUNTIME, "ui@1", "words.js"), os.path.join(RUNTIME, "vendor", "fonts.css")] + \
            [os.path.join(EDITOR, f) for f in ("news-words.en.js", "news-art.js", "news-fonts.js", "news-layout.js", "news-bake.js")]:
        shutil.copy(src, stage_dir)
    shutil.copytree(os.path.join(RUNTIME, "vendor", "fonts"), os.path.join(stage_dir, "fonts"))


def run_chrome(chrome, stage_dir, profile):
    url = oc.file_url(os.path.join(stage_dir, "bake.html"), chrome) + "?appv=" + APPV
    return oc.run_headless(chrome, url, profile, 600, extra=["--virtual-time-budget=300000"]).stdout


def check(name, raw, news_exe, h3_exe, tmp):
    bad = []
    path = os.path.join(tmp, name + ".orbtheme")
    open(path, "wb").write(raw)
    _hdr, secs = ob.read_bundle(path)
    sec = secs[0]
    els = sec["blob"]["elements"]
    if sec["blob"]["slug"] != "news":
        bad.append("section slug %r" % sec["blob"]["slug"])
    try:
        ts.check_clock_rows(els)
    except ValueError as e:
        bad.append("theme_schema refused it: %s" % e)
    if not any(int(e["class"]) == ts.CLASS_PREVIEW for e in els):
        bad.append("no preview")
    d, why = ob.read_design(raw)
    if why or d is None:
        bad.append("the design region is not carried (%s)" % why)
    elif json.loads(d.decode("utf-8")).get("appVersion") != APPV:
        bad.append("the design names news %s, not %s" % (json.loads(d.decode("utf-8")).get("appVersion"), APPV))
    if name in EQUAL:
        want = HAND[EQUAL[name]]["rows"]
        got = tp.plan(path)["rows"]
        diffs = [i for i in range(max(len(got), len(want))) if i >= len(got) or i >= len(want) or got[i] != want[i]]
        if diffs:
            bad.append("not the hand-baked %s: rows %s differ" % (EQUAL[name], diffs[:6]))
    rc, out, err = H3.run(h3_exe, "--dump3f", path, "news")
    if rc != 0:
        bad.append("orb_clock3.c refused it: %s" % (out or err).strip()[:200])
    else:
        bad += H3.label_panel_faults(sec, out)
    # main.c's binding: the faces' fonts, the values = the OS's measure, every screen in the glass
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        nb = HN.check_theme(news_exe, tmp, path)
    if nb:
        bad.append("host_news_test refused it: " + " | ".join(ln for ln in buf.getvalue().splitlines() if "FAIL" in ln)[:300])
    labs = [e for e in els if int(e["class"]) == ts.CLASS_AUX and int(e["kind"]) == ts.SHAPE_TEXT]
    return bad, len(raw), len(labs), len(els)


def main():
    chrome = oc.find_chrome()
    if chrome is None:
        print(oc.missing() + ": this check runs where a browser is")
        return 1
    stage_dir = oc.stage_dir(STAGE_NAME, chrome)
    stage(stage_dir)
    profile = oc.profile_dir(PROFILE_NAME, chrome)
    dom = run_chrome(chrome, stage_dir, profile)
    keep = os.environ.get("NEWS_BAKE_KEEP")
    fails, seen, plans = 0, 0, {}
    with tempfile.TemporaryDirectory(prefix="news-bake.") as tmp:
        news_exe = HN.build(tmp)
        h3_exe = H3.build()
        if not news_exe or not h3_exe:
            print("FAIL the host drivers did not build")
            return 1
        text = re.sub(r"<[^>]+>", "\n", dom).replace("&gt;", ">").replace("&lt;", "<").replace("&amp;", "&")
        for line in text.splitlines():
            if line.startswith("OWNERR "):
                _, name, code = line.split(" ", 2)
                good = OWNERR.get(name) == code
                print("%s own font %-14s refused as %s" % ("ok  " if good else "FAIL", name, code))
                fails += not good
                seen += 1
            elif line.startswith("REFUSED "):
                _, name, code = line.split(" ", 2)
                good = REFUSE.get(name) == code
                print("%s %-18s refused as %s" % ("ok  " if good else "FAIL", name, code))
                fails += not good
                seen += 1
            elif line.startswith("ERR "):
                print("FAIL " + line[4:])
                fails += 1
            elif line.startswith("B64 "):
                _, name, psram, nfonts, b64 = line.split(" ", 4)
                seen += 1
                raw = base64.b64decode(b64)
                if keep:
                    open(os.path.join(keep, "news-%s.orbtheme" % name), "wb").write(raw)
                bad, n, nlab, nel = check(name, raw, news_exe, h3_exe, tmp)
                rows = tp.plan(os.path.join(tmp, name + ".orbtheme"))["rows"]
                plans[name] = rows
                if name.startswith(("size-", "bold-", "regular-")) and rows == plans.get("scope"):
                    bad.append("the control does not change the bake")
                if name in REFUSE:
                    bad.append("baked, where it must be refused as %s" % REFUSE[name])
                print("%s %-18s %8d B  %2d fonts  %2d labels  %2d rows  label planes %4d KB (PSRAM)%s  %s" % (
                    "ok  " if not bad else "FAIL", name, n, int(nfonts), nlab, nel, int(psram) // 1024,
                    "  = hand-baked" if name in EQUAL and not bad else "", "; ".join(bad)))
                fails += bool(bad)
    if "DONE" not in dom:
        print("FAIL the page did not finish (virtual time ran out, or it threw)")
        fails += 1
    print("%d themes baked or refused, %d failed" % (seen, fails))
    return 1 if fails or not seen else 0


if __name__ == "__main__":
    sys.exit(main())
