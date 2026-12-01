#!/usr/bin/env python3
"""rebake_shelf.py — keep each app's shipped default theme baked by the app's own version.

The hub ships two default themes for each source app (tools/orb-manager/themes/; app-platform-plan
§72: every new orb gets Clock, News and Flights with two themes each): Skeleton and Phase for the
clock, Scope and Paper for flights and for news. The first of each pair is the one the app wears;
the second waits on the card. Every bump of an app's version.txt re-bakes its default with
that release's editor (owner, 2026-11-05), so the shelf never offers a theme "made with" an
older editor than the app it themes. A stale shelf copy is how flights' Scope read "made with v1.2.4"
beside flights v1.2.6 and offered an Update that changed nothing.

    python3 tools/rebake_shelf.py            # re-bake every stale default (any Chrome/Chromium)
    python3 tools/rebake_shelf.py clock      # re-bake one app's defaults, stale or not
    python3 tools/rebake_shelf.py --check    # no browser: each default's design names the
                                             # release in its app's version.txt, every
                                             # vendored default holds to its row, and the
                                             # shelf's bytes answer the dial's element
                                             # reader (BF11) — so this needs a C compiler

The bakes are the apps' own headless drivers, so a shelf theme is the bytes the editor's
Send would make: the clock's through _selftest/bank3-drive.html (with the editor's sound
engine, D39), flights' and news' through their editors' _selftest/bake_check.py. Every app bakes offline, under
`--network none` (Makefile's rebake-shelf): since v1.9.2-ed step 5 the clock's bake page loads the
repo's own sheet — the hub's vendor/fonts.css, staged one level above the page as fonts.css — and
says which faces it drew, so a bake with no network cannot ship fallback metrics by accident
(bake_clock refuses the dial that does not report them). Each new copy passes its gate before
it replaces the old one: make_default_theme.py's for the clock's, bake_check.py's for flights and news.

A vendored app (tools/orb-manager/apps/vendored.json) is baked in its own repository by the editor
inside its container, and its default ships as a vendored theme held to
tools/orb-manager/themes/vendored.json (docs/specs/apps-split-design.md §3): --check runs those
checks too (vendored_apps.verify_themes), and this tool never re-bakes one.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, os.pardir))
sys.path.insert(0, HERE)
import orbbundle as ob          # noqa: E402
import orbchrome as oc          # noqa: E402
import vendored_apps as va       # noqa: E402

SHELF = os.path.join(ROOT, "tools", "orb-manager", "themes")
BAKE_TIMEOUT_S = 180
CLOCK_STAGE_NAME, CLOCK_PROFILE_NAME = "rebake-shelf-clock", "rebake-shelf-profile"

# app slug -> the shelf files of its default themes, the one the app wears first (§72)
DEFAULTS = {"clock": ["skeleton.orbtheme", "clock-phase.orbtheme"], "flights": ["flights-scope.orbtheme", "flights-paper.orbtheme"], "news": ["news-scope.orbtheme", "news-paper.orbtheme"]}
# each shelf file -> what its app's bake calls it: the clock's preset and the name it is baked
# under (bank3-drive.html's ?dial= and ?name=), flights' kept file (its preset key), news' kept file
BAKED_AS = {"skeleton.orbtheme": ("skeleton", "Skeleton"), "clock-phase.orbtheme": ("phase", "Phase"),
            "flights-scope.orbtheme": "modern.orbtheme", "flights-paper.orbtheme": "paper.orbtheme",
            "news-scope.orbtheme": "news-scope.orbtheme", "news-paper.orbtheme": "news-paper.orbtheme"}
# the apps whose bake needs no browser (none: since news has its editor, every default bakes in Chrome)
NO_BROWSER = set()


def app_version(slug):
    return open(os.path.join(ROOT, "apps", slug, "version.txt")).read().strip()


def made_with(path):
    """The release named in the theme's design (its appVersion, build stamp dropped), or None."""
    d, _why = ob.read_design(open(path, "rb").read())
    if d is None:
        return None
    try:
        v = json.loads(d.decode("utf-8")).get("appVersion")
    except (ValueError, UnicodeDecodeError):
        return None
    return str(v).split("+")[0] if v else None


def shelf_files():
    """Every source app's default files, flat, in DEFAULTS' order."""
    return [f for slug in DEFAULTS for f in DEFAULTS[slug]]


def stale(slug):
    """Why the app's shelf defaults need a re-bake, or '' when each names the app's release."""
    why = []
    want = app_version(slug)
    for f in DEFAULTS[slug]:
        path = os.path.join(SHELF, f)
        if not os.path.exists(path):
            why.append("%s is missing" % os.path.relpath(path, ROOT))
            continue
        have = made_with(path)
        if have != want:
            why.append("%s was made with %s %s, and %s is %s" % (f, slug, have or "no release", slug, want))
    return "; ".join(why)


def shelf_fonts(text):
    """What the drive page reported about its faces, as a refusal sentence — or '' when the bake
    proved it drew real ones (v1.9.2-ed step 5).

    bank3-drive.html prints `BAKEFONTS {"Cormorant Garamond":true,"Silkscreen":true}` once its five
    hard-waited families resolve. The bake runs under --network none, so a face reporting false is a
    staged sheet that did not arrive: the dial would be fallback metrics, ship as the shelf default,
    and the drift would get blamed on the next UI change. A page that reports nothing is refused for
    the same reason — no proof is not a pass."""
    m = re.search(r"^BAKEFONTS (\{.*\})$", text, re.M)
    if not m:
        return ("bank3-drive.html reported no BAKEFONTS line: a bake that cannot name the faces it "
                "drew is a bake that may have drawn the fallbacks")
    try:
        got = json.loads(m.group(1))
    except ValueError:
        return "bank3-drive.html's BAKEFONTS line is not a JSON object: " + m.group(1)[:80]
    dead = sorted(k for k, v in got.items() if v is not True)
    return ("the bake's fonts did not load from the staged sheet: " + ", ".join(dead) +
            " — refusing a dial drawn in fallback faces") if dead else ""


def bake_clock(v):
    """Each clock default through bank3-drive.html (its preset, under its name), staged by the
    selftest deployer (which carries the editor's own clock-logic.js, so the stage is the editor
    as it stands), then installed by make_default_theme.py, whose gate each must pass."""
    ed = os.path.join(ROOT, "apps", "clock", "editor")
    sys.path.insert(0, os.path.join(ed, "_selftest"))
    import deploy_test_folder as dep          # noqa: E402
    chrome = oc.find_chrome()
    stage = oc.stage_dir(CLOCK_STAGE_NAME, chrome)
    subprocess.run([sys.executable, os.path.join(ed, "_selftest", "deploy_test_folder.py"), stage], check=True, capture_output=True)
    # The bake takes seconds. A page that never goes idle (a Save dialog nobody answered, E7
    # Stage 1) holds headless Chrome's virtual clock still, so the budget never runs out and
    # only the wall clock ends it: three minutes, then orbchrome stops the browser it started
    # and everything it spawned (a leftover one holds the profile, and the next bake exits 21).
    # ?fonts= is the staged sheet (Do it 3): the page's own default names the in-repo path, which is
    # right for a reviewer opening the file from a checkout and wrong for a bake folder. The page sits
    # in <stage>/_selftest/, so the sheet it must load is ../fonts.css.
    profile = oc.profile_dir(CLOCK_PROFILE_NAME, chrome)
    for f in DEFAULTS["clock"]:
        dial, name = BAKED_AS[f]
        url = dep.drive_url(stage, chrome) + "?dial=%s&name=%s&appv=%s&fonts=../fonts.css" % (dial, name, v)
        if not _bake_clock_one(chrome, url, profile, name):
            return False
    return True


def _bake_clock_one(chrome, url, profile, name):
    try:
        r = oc.run_headless(chrome, url, profile, BAKE_TIMEOUT_S,
                            extra=["--autoplay-policy=no-user-gesture-required", "--virtual-time-budget=600000"])
    except subprocess.TimeoutExpired:
        print("  the bake failed: bank3-drive.html did not finish in %d s (the page never went idle: a dialog, a hung promise)" % BAKE_TIMEOUT_S)
        return False
    m = re.search(r'<pre id="out">(.*?)</pre>', r.stdout, re.S)
    text = (m.group(1) if m else r.stdout[-3000:]).replace("&gt;", ">").replace("&lt;", "<").replace("&amp;", "&")
    refused = shelf_fonts(text)
    if refused:
        print("  the bake failed: " + refused)
        return False
    b64 = re.search(r"^B64:(\S+)", text, re.M)
    if "RESULT: PASS" not in text or not b64:
        print("  the bake failed:\n    " + re.sub(r"^B64:\S+", "", text, flags=re.M).strip()[-1500:].replace("\n", "\n    "))
        return False
    with tempfile.TemporaryDirectory(prefix="rebake.") as td:
        tmp = os.path.join(td, name + ".orbtheme")
        open(tmp, "wb").write(base64.b64decode(b64.group(1)))
        return subprocess.run([sys.executable, os.path.join(HERE, "make_default_theme.py"), tmp]).returncode == 0


def bake_flights(v):
    """Every flights theme through bake_check.py (which stamps flights' version.txt and gates
    each one), keeping flights' defaults."""
    with tempfile.TemporaryDirectory(prefix="rebake.") as keep:
        return _bake_flights(v, keep)


def _bake_flights(v, keep):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "apps", "flights", "editor", "_selftest", "bake_check.py")],
                       env=dict(os.environ, FLIGHTS_BAKE_KEEP=keep), capture_output=True, text=True)
    # flights' bake keeps each look under its preset key (modern.orbtheme, the look titled
    # Scope); the shelf files it as flights-<name> since ae048c4
    if r.returncode:
        print("  the bake failed:\n    " + (r.stdout + r.stderr).strip()[-1500:].replace("\n", "\n    "))
        return False
    return _keep_all(keep, "flights", v)


def _keep_all(keep, slug, v):
    """Every default of the app out of its bake's keep folder, each held to the release, then
    copied onto the shelf (none is copied unless all of them hold)."""
    got = [(os.path.join(keep, BAKED_AS[f]), f) for f in DEFAULTS[slug]]
    for src, f in got:
        if not os.path.exists(src):
            print("  the bake kept no %s (for %s)" % (BAKED_AS[f], f))
            return False
        if made_with(src) != v:
            print("  the bake names %s %s, not %s (%s)" % (slug, made_with(src), v, f))
            return False
    for src, f in got:
        shutil.copyfile(src, os.path.join(SHELF, f))
    return True


def bake_news(v):
    """Every news theme through the editor's bake_check.py (which stamps news' version.txt into
    each design and gates each one: Scope and Paper the hand-baked looks row for row, the dial's
    reader, main.c's binding), keeping Scope and Paper, the shelf's two (§72)."""
    with tempfile.TemporaryDirectory(prefix="rebake.") as keep:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "apps", "news", "editor", "_selftest", "bake_check.py")],
                           env=dict(os.environ, NEWS_BAKE_KEEP=keep), capture_output=True, text=True)
        if r.returncode:
            print("  the bake failed:\n    " + (r.stdout + r.stderr).strip()[-1500:].replace("\n", "\n    "))
            return False
        return _keep_all(keep, "news", v)


BAKE = {"clock": bake_clock, "flights": bake_flights, "news": bake_news}


def label_battery():
    """BF11: the themes on the shelf, asked the dial's question about their labels.

    --check used to read only stamps. A shelf theme whose clear label ships an empty
    panel — which is what four of the five here did through v1.9.1, and the dial refused
    to draw them (BF11) — is stale in a way no version string shows, so the bytes are in
    scope now. The check is the host suite, with both flags: `--mutations` so the gate
    includes the dropped-exception mutant (the regression itself) and the two vocabulary
    ids, and `--pre-fix` so it asserts the bench's A11.1 tally on the reader with the
    exception deleted. --check is therefore no longer a stamps-only command and needs a C
    compiler; its help and this docstring say so.

    Returns (a refusal sentence or None, the line the summary prints). A tree with no
    C source — the tools-only copy tools/host_vendored_shelf_test.py builds to test the
    stamps — has no reader to compile, and says so instead of claiming labels bind.
    """
    if not os.path.isfile(os.path.join(ROOT, "main", "art", "orb_elems.c")):
        return None, "label battery skipped: no main/art in this tree"
    if va.closed_absent():
        # ORB_CLOSED=absent (v1916-4): the battery's --pre-fix pass asserts the bench's A11.1
        # tally over the four themes that run names, three of which are closed builds, and it
        # reads the shelf directory, not the manifests. A build that carries only the open apps
        # is a smaller shelf, so that tally is not this tree's answer and the run would refuse
        # a build that is exactly what the switch asked for. Checked against the files, not the
        # switch alone: an absent-mode build made before the files went is still judged in full.
        gone = []
        try:
            gone = [r["file"] for r in va.load_themes(ROOT)
                    if not os.path.isfile(os.path.join(ROOT, va.THEMES_REL, r["file"]))]
        except va.VendorError:
            pass                     # the manifest's own words come from verify_themes, above
        if gone:
            return None, ("label battery skipped: this build carries no closed themes "
                          "(ORB_CLOSED=absent; %s out)" % ", ".join(gone))
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, "host_orbelems_test.py"),
                            "--mutations", "--pre-fix"],
                           capture_output=True, text=True, timeout=1800)
    except OSError as e:
        return "the shelf battery could not run: %s" % e, ""
    if r.returncode == 0:
        return None, "every shelf label binds"
    fails = [ln.strip()[5:] for ln in r.stdout.splitlines() if ln.strip().startswith("FAIL")]
    return ("the shelf's own themes do not all bind: %s"
            % (fails[0] if fails else (r.stdout.strip().splitlines() or ["no output"])[-1])), ""


def main():
    args = sys.argv[1:]
    if args == ["--check"]:
        bad = [s for s in (stale(slug) for slug in DEFAULTS) if s]
        for b in bad:
            sys.stderr.write("refused: %s — python3 tools/rebake_shelf.py re-bakes it\n" % b)
        try:
            vbad = va.verify_themes(ROOT, DEFAULTS)
        except va.VendorError as e:          # ORB_CLOSED with a value nobody typed (v1916-4)
            sys.stderr.write("refused: %s\n" % e)
            return 1
        for b in vbad:
            sys.stderr.write("refused: %s\n" % b)
        lrefuse, lnote = label_battery()
        if lrefuse:
            sys.stderr.write("refused: %s\n" % lrefuse)
        if not bad and not vbad and not lrefuse:
            rows = va.load_themes(ROOT)
            print("shelf defaults current — " + ", ".join("%s %s" % (f, app_version(s)) for s in DEFAULTS for f in DEFAULTS[s])
                  + "; vendored %d%s" % (len(rows), ": " * bool(rows) + ", ".join(
                      "%s %s" % (r["file"], r["app_version"]) for r in rows))
                  + "; " + lnote)
        return 1 if bad or vbad or lrefuse else 0
    try:
        themed = {r["app"] for r in va.load_themes(ROOT)}
        vendored = {r["slug"] for r in va.load(ROOT)} | themed
    except va.VendorError as e:
        sys.stderr.write("refused: %s\n" % e)
        return 1
    for a in args:
        if a in vendored and a not in DEFAULTS:
            sys.stderr.write(("%s's default is vendored" if a in themed else
                              "%s is a vendored app with no default on the shelf") % a +
                             ": re-bake it in gregtakacs/orb-apps (make rebake APP=%s) and re-vendor it "
                             "with tools/vendor_app.py --theme\n" % a)
            return 2
    unknown = [a for a in args if a not in DEFAULTS]
    if unknown:
        sys.stderr.write("usage: rebake_shelf.py [--check | %s ...]\n" % " | ".join(DEFAULTS))
        return 2
    todo = args or [s for s in DEFAULTS if stale(s)]
    if any(s not in NO_BROWSER for s in todo) and oc.find_chrome() is None:
        sys.stderr.write(oc.missing() + ": the bakes run in a browser\n")
        return 1
    if not todo:
        print("every shelf default is current")
        return 0
    fails = 0
    for slug in todo:
        v = app_version(slug)
        print("re-baking %s for %s %s…" % (", ".join(DEFAULTS[slug]), slug, v))
        ok = BAKE[slug](v)
        for f in DEFAULTS[slug]:
            print(("  ok: " if ok else "  FAILED: ") + f + (" made with %s" % made_with(os.path.join(SHELF, f)) if ok else ""))
        fails += not ok
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
