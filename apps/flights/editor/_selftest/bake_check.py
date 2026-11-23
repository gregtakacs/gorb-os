#!/usr/bin/env python3
"""The flights editor's bake, checked in real Chrome (flight-tracker-design §12.3, E3).

    python3 apps/flights/editor/_selftest/bake_check.py

Stages bake.html beside the runtime's baker and fonts and the editor's art and bake in a
folder Windows Chrome can read, runs it headless, and checks every theme it prints: it
reads back through orbbundle and theme_schema, the shipped orb_clock3.c projects it under
the flights slug, and its rows are the ones apps/flights/main.c finds (the arm at slot 0,
fifteen planes of 49 picked frames, the marker rings at 16 and 17, four fonts (the pill's and
the scale label's), the header,
footer and range at 20, 21 and 23 and the card at 22 or, keeping clear, at 24, the far-contact
dots at 18, 19 and 25..31 when the design shows them, the preview),
the arm's vmax its turn in seconds (§12.5), with the design region carried.

F1 (docs/specs/f1-arms-design.md §8): a picture arm's row hangs its pivot on the glass centre,
the texel its pivot names is ink (the 960 x 960 sweep's: its light hub dot), its sprite is cut
to the glass's reach, and its price is printed beside estimate4's for the same bytes; a picture
arm with no picture is refused, as the page says it must be.
"""
import base64
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import orbbundle as ob          # noqa: E402
import theme_schema as ts       # noqa: E402
import host_clock3_test as H3   # noqa: E402
import orbchrome as oc          # noqa: E402

STAGE_NAME, PROFILE_NAME = "flights-bake-check", "flights-bake-profile"
RUNTIME = os.path.join(ROOT, "tools", "orb-manager", "web", "runtime")
EDITOR = os.path.dirname(HERE)
APPV = open(os.path.join(EDITOR, "..", "version.txt")).read().strip()

# §64.9 / gate §8.6: the region's second head word is the OS's overlay colour, tagged 0x01.
OVL_TAG = 0x01000000
EXPECT_OVL = {"modern": OVL_TAG | 0x39FF14,               # the modern (scope) look's word accent, #39FF14
              "overlay-set": OVL_TAG | 0x135C79}          # the owner's #135c79, set on the design


def stage(stage_dir):
    for src in (os.path.join(HERE, "bake.html"), os.path.join(HERE, "arm-pictures.js"), os.path.join(EDITOR, "flights-art.js"),
                os.path.join(EDITOR, "flights-bake.js"), os.path.join(EDITOR, "flights-map.js"),
                os.path.join(RUNTIME, "maps@1", "orbmap.js"), os.path.join(RUNTIME, "baker@1", "orbtheme-baker.js"),
                os.path.join(RUNTIME, "vendor", "fonts.css")):
        shutil.copy(src, stage_dir)
    shutil.copytree(os.path.join(RUNTIME, "vendor", "fonts"), os.path.join(stage_dir, "fonts"))


def run_chrome(chrome, stage_dir, profile):
    url = oc.file_url(os.path.join(stage_dir, "bake.html"), chrome) + "?appv=" + APPV
    return oc.run_headless(chrome, url, profile, 600, extra=["--virtual-time-budget=300000"]).stdout


VALUES_B = 136                                  # main.c fl_values_t, layout 2 (fscale-2)


def _pill_wears_frame(raw, sec, pill):
    """fscale-3 §7.5: the range pill's backing is the card's frame, not a flat fill. The
    design region names the frame; a style that draws no line (none/picture) carries no
    stroke to find and passes. Any other style must show, in the pill's own sprite, more
    than one colour among its near-opaque texels — the fill and the frame's line — or the
    bake has quietly gone back to a lozenge."""
    d, why = ob.read_design(raw)
    if why:
        return True                              # no design to read it from: not this check's call
    fr = (json.loads(d.decode("utf-8")).get("design") or {}).get("frames") or {}
    if fr.get("style") in (None, "none", "picture") or not fr.get("line"):
        return True
    sp = sec["blob"]["sprites"][int(pill["frame0"])]
    w, h = int(sp["w"]), int(sp["h"])
    art = sec["art"][int(sp["off"]):int(sp["off"]) + int(sp["size"])]
    opaque = [0] * 512
    seen = 0
    for i in range(w * h):
        a = art[w * h * 2 + i]                   # the alpha plane follows the colour plane
        if a <= 200:
            continue
        v = art[i * 2] | (art[i * 2 + 1] << 8)   # native-LE RGB565
        r, g, b = v >> 11, (v >> 5) & 0x3F, v & 0x1F     # 5-, 6-, 5-bit channels
        opaque[(r >> 2 << 6) | (g >> 3 << 3) | (b >> 2)] += 1
        seen += 1
    if not seen:
        return False                             # the frame promised a line and drew no pixels
    return (seen - max(opaque)) * 100 >= 3 * seen  # a second colour is at least 3% of the ink


GLASS_R = 233                                  # flights-bake.js PIC_REACH: the glass's radius
SHADOW_PAD = 2 * (15 + 2)                      # its shadow's reach past it (blur 6 x 2.5) and the margin


def _arm_faults(sec, aux, info):
    """F1: the arm row as main.c turns it. Every arm hangs its pivot on the glass centre; a
    picture arm's pivot texel is ink, its box no larger than the glass's reach, and the 960 x
    960 sweep's pivot is its own light hub dot."""
    bad = []
    e = aux.get(0)
    if e is None or info is None:
        return bad
    if int(e["x"]) + int(e["pivot_x"]) != 233 or int(e["y"]) + int(e["pivot_y"]) != 233:
        bad.append("the arm's pivot is not on the glass centre")
    if [int(e["w"]), int(e["h"]), int(e["pivot_x"]), int(e["pivot_y"])] != [info["w"], info["h"], info["px"], info["py"]]:
        bad.append("the arm row is not the sprite the bake measured")
    # the price: the arm's own model at a seconds sweep's 60 s turn is estimate4's on these bytes
    # (within 3%, or a ms: the arm is priced off the canvas, estimate4 off the stored alpha)
    if info.get("est4") is None or abs(info["mine60"] - info["est4"]) > max(1.0, 0.03 * info["est4"]):
        bad.append("the arm's price at 60 s, %s ms, is not estimate4's %s" % (info.get("mine60"), info.get("est4")))
    if bool(info.get("smooth")) != bool(info.get("pic")):
        bad.append("the arm row is %s: a picture arm turns smoothed, a drawn one nearest as before" % ("smoothed" if info.get("smooth") else "nearest"))
    if not info.get("pic"):
        return bad
    if int(e["w"]) > 2 * GLASS_R + SHADOW_PAD or int(e["h"]) > 2 * GLASS_R + SHADOW_PAD:
        bad.append("the picture arm is %dx%d, past the glass's reach" % (int(e["w"]), int(e["h"])))
    sp = sec["blob"]["sprites"][int(e["frame0"])]
    w, h = int(sp["w"]), int(sp["h"])
    art = sec["art"][int(sp["off"]):int(sp["off"]) + int(sp["size"])]
    i = int(e["pivot_y"]) * w + int(e["pivot_x"])
    if len(art) < w * h * 3 or art[w * h * 2 + i] <= 200:
        bad.append("the picture's pivot texel is not ink")
    elif info.get("name") in ("picture-sweep-960", "picture-sweep-2000"):
        v = art[i * 2] | (art[i * 2 + 1] << 8)
        if (v >> 11) < 22 or ((v >> 5) & 0x3F) < 55:
            bad.append("the sweep's pivot is not its light hub dot (0x%04x)" % v)
    return bad


def check(name, raw, exe, card, period, mapped, arm=None):
    bad = []
    path = os.path.join(tempfile.mkdtemp(prefix="flb."), name + ".orbtheme")
    open(path, "wb").write(raw)
    hdr, secs = ob.read_bundle(path)
    sec = secs[0]
    els = sec["blob"]["elements"]
    # §64.9 / gate §8.6: the region's second head word is the OS's overlay colour, tagged 0x01;
    # an untouched design bakes its words' accent, an owner's setting wins.
    ov = ob.file_overlay(path)
    if (ov & 0xFF000000) != OVL_TAG:
        bad.append("overlay word 0x%08x: no 0x01 colour tag" % ov)
    if name in EXPECT_OVL and ov != EXPECT_OVL[name]:
        bad.append("overlay 0x%08x, expected 0x%08x" % (ov, EXPECT_OVL[name]))
    if sec["blob"]["slug"] != "flights":
        bad.append("section slug %r" % sec["blob"]["slug"])
    try:
        ts.check_clock_rows(els)
    except ValueError as e:
        bad.append("theme_schema refused it: %s" % e)
    aux = {int(e["slot"]): e for e in els if int(e["class"]) == ts.CLASS_AUX}
    fonts = [e for e in els if int(e["class"]) == ts.CLASS_TEXT]
    if 0 not in aux:
        bad.append("no arm at slot 0")
    planes = [aux.get(s) for s in range(1, 16)]
    if not all(p is not None and int(p["n_frames"]) == 49 and not int(p["delay"]) for p in planes):
        bad.append("the plane pool is not fifteen rows of 49 picked frames")
    if 16 not in aux or 17 not in aux:
        bad.append("a marker ring is missing")
    # the far-contact dots (main.c DOT_SLOTS): all nine or none, 7 band frames or 1, picked
    dot_slots = (18, 19, 25, 26, 27, 28, 29, 30, 31)
    dots = [aux.get(s) for s in dot_slots]
    if any(dots) and not all(d is not None and int(d["n_frames"]) in (1, 7) and not int(d["delay"])
                             and int(d["n_frames"]) == int(dots[0]["n_frames"]) for d in dots):
        bad.append("the dot pool is not nine rows of 1 or 7 picked frames")
    want_fonts = [0, 1, 2, 3, 4, 5, 6] if mapped else [0, 1, 2, 3, 5, 6]    # 4: names, 5: pill, 6: scale
    if sorted(int(f["slot"]) for f in fonts) != want_fonts:
        bad.append("fonts: %s" % [int(f["slot"]) for f in fonts])
    # the map (flights-map-plan §2.2): six names at 32..37, or none (a no-map theme has no font 4)
    names = [s for s in range(32, 38) if s in aux and int(aux[s]["kind"]) == ts.SHAPE_TEXT]
    if names != (list(range(32, 38)) if mapped else []):
        bad.append("map names at %s" % names)
    # every theme carries the scale's values (fscale-2): one row at layout 2, 136 B, map or not
    vals = [e for e in els if int(e["class"]) == ts.CLASS_VALUES]
    if len(vals) != 1 or int(vals[0]["src"]) != 2:
        bad.append("no values of layout 2")
    else:
        b = sec["blob"]["sprites"][int(vals[0]["frame0"])]
        if not b or int(b["w"]) != VALUES_B:
            bad.append("values of %r B, not fl_values_t's %d" % (b and b["w"], VALUES_B))
    pill = aux.get(38)                   # main.c PILL_SLOT: the range while it changes
    if pill is None or int(pill["kind"]) != ts.SHAPE_TEXT or (int(pill["str"]) & 0xF) != 5:
        bad.append("no range pill at 38 in font 5")
    elif not _pill_wears_frame(raw, sec, pill):
        bad.append("the range pill's backing is a flat fill, not the card's frame (fscale-3 §7.5)")
    labels = [aux.get(s) for s in (20, 21, 23, card)]
    if not all(lb is not None and int(lb["kind"]) == ts.SHAPE_TEXT for lb in labels):
        bad.append("the labels are not at 20, 21, 23 and %d" % card)
    if (22 if card == 24 else 24) in aux:
        bad.append("a second card")
    if 0 in aux and int(aux[0]["vmax"]) != period:
        bad.append("the arm's vmax is %s, not its %d s turn" % (aux[0]["vmax"], period))
    bad += _arm_faults(sec, aux, arm)
    if not any(int(e["class"]) == ts.CLASS_PREVIEW for e in els):
        bad.append("no preview")
    with open(path, "rb") as f:
        head = f.read()
    if b'"wc-design"' not in head:
        bad.append("the design region is not carried")
    rc, out, err = H3.run(exe, "--dump3f", path, "flights")
    if rc != 0:
        bad.append("orb_clock3.c refused it: %s" % (out or err).strip()[:200])
    else:   # a clear label ships the empty frame, flagged by the reader; a drawn one whole
        bad += H3.label_panel_faults(sec, out)
    return bad, len(raw), ov


def main():
    chrome = oc.find_chrome()
    if chrome is None:
        print(oc.missing() + ": this check runs where a browser is")
        return 1
    stage_dir = oc.stage_dir(STAGE_NAME, chrome)
    stage(stage_dir)
    profile = oc.profile_dir(PROFILE_NAME, chrome)
    dom = run_chrome(chrome, stage_dir, profile)
    exe = H3.build()
    fails, seen = 0, 0
    keep = os.environ.get("FLIGHTS_BAKE_KEEP")    # a folder to keep the themes in, to look at
    arms = {}
    for line in re.sub(r"<[^>]+>", "\n", dom).splitlines():
        if line.startswith("ARM "):
            _, name, js = line.split(" ", 2)
            arms[name] = dict(json.loads(js), name=name)
        elif line.startswith("REFUSED "):
            print("ok   %-18s refused, as it must be: %s" % tuple(line[8:].split(" ", 1)))
            seen += 1
        elif line.startswith("ERR "):
            print("FAIL " + line[4:])
            fails += 1
        elif line.startswith("B64 "):
            _, name, ms, card, period, mapped, b64 = line.split(" ", 6)
            seen += 1
            raw = base64.b64decode(b64)
            if keep:
                open(os.path.join(keep, name + ".orbtheme"), "wb").write(raw)
            arm = arms.get(name)
            bad, n, ov = check(name, raw, exe, int(card), int(period), mapped == "1", arm)
            price = ("  arm %dx%d ~%d fps %.1f ms (at 60 s: %.1f ms, estimate4 %s)" % (
                arm["w"], arm["h"], arm["fps"], arm["ms"], arm["mine60"], arm["est4"])) if arm else ""
            print("%s %-18s %8d B  ovl=0x%08x%s  %s" % ("ok  " if not bad else "FAIL", name, n, ov, price, "; ".join(bad)))
            fails += bool(bad)
    if "DONE" not in dom:
        print("FAIL the page did not finish (virtual time ran out, or it threw)")
        fails += 1
    print("%d themes baked, %d failed" % (seen, fails))
    return 1 if fails or not seen else 0


if __name__ == "__main__":
    sys.exit(main())
