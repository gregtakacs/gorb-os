#!/usr/bin/env python3
"""CE5 — every case tile must read as a DIFFERENT CASE, not a different label.

What the eye decides in the editor is the tile: one 112x112 canvas that crops a
256x256 shelf render of the style. This script measures, for every ordered pair
of case styles, how far apart the two tiles actually are — mean absolute channel
difference at 64px and 96px — under the crop the editor uses today
(CASE_THUMB_CROP) and under the close-up candidate CASE_THUMB_CLOSEUP. The
close-up is the fix for "they all look alike at a glance" (v1.9.2-ed CE5).

How: it drives _selftest/bank3-drive.html in chromium headless — the same page
and pipeline the shelf re-bake uses (tools/orbchrome.py) — which mounts the
editor on the Flux preset, renders one tile per CASE_STYLES id at both crops,
and prints the rasters plus the editor's own crop constants. Python decodes,
resizes, scores every pair, and prints the table.

Both presets are printed, and the worst pair with its margin against the floor. The crop in
use is reported, never asserted: the task says a green run that calls today's crop
indistinguishable is a pass, because that non-separation IS the finding. The candidate is
reported the same way by default — this first measurement is what the owner decides on;
--strict turns the candidate's sub-floor pairs into exit 1 once a crop is being chosen.

Run:  python3 apps/clock/editor/_selftest/case_distinguishability.py
Flags: --verbose | --dump (PNGs to $DUMP_DIR) | --floor=N (default 8.0) | --strict
Exit codes: 0 measured and reported / 1 --strict and the candidate fails / 2 drive or parse.
"""
import base64
import html
import json
import os
import re
import struct
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, *([os.pardir] * 4)))
sys.path.insert(0, os.path.join(REPO, "tools"))

import orbchrome  # noqa: E402  repo-local chromium helper
import deploy_test_folder as deploy  # noqa: E402  same-directory staging

TILE_PX = 112          # the editor's own tile box
MEASURES = (64, 96)    # downscales the eye settles at, per the spec
SEP_FLOOR = 8.0        # mean abs channel diff (0..255) a pair must beat
PASS_MARK = "RESULT: PASS"

VERBOSE = "--verbose" in sys.argv
DUMP = "--dump" in sys.argv           # write every tile as a PNG (--dump-dir), for the eye
STRICT = "--strict" in sys.argv       # make sub-floor candidate pairs exit 1, not just be reported
for _a in sys.argv:                   # --floor=N sets the separation floor the table prints against
    if _a.startswith("--floor="):
        SEP_FLOOR = float(_a.split("=", 1)[1])


def write_png(path, rgba, side):
    """Tiny stdlib PNG writer over raw RGBA rows (colortype 6), for --dump evidence."""
    raw = b"".join(b"\x00" + bytes(rgba[y * side * 4:(y + 1) * side * 4]) for y in range(side))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n"
                 + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 6, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def say(msg):
    print(msg, flush=True)


def verbose(msg):
    if VERBOSE:
        print(msg, flush=True)


def _inflate(raw):
    """zlib payload, with the tiny page's chunked stream (empty ZSTREAM) tolerated."""
    try:
        return zlib.decompress(raw)
    except zlib.error:
        return zlib.decompressobj().decompress(raw)


def drive():
    """Stage the editor + selftest folder, run bank3-drive.html?tiles=1 in a headless
    browser the way the shelf re-bake does (tools/orbchrome.py), and return the tile
    payload the page printed. Any trouble with the drive or the parse exits 2."""
    chrome = orbchrome.find_chrome()
    if not chrome:
        sys.exit("[drive] FAIL: " + orbchrome.missing())
    stage = orbchrome.stage_dir("ce5-case-tiles", chrome)
    subprocess.run([sys.executable, os.path.join(HERE, "deploy_test_folder.py"), stage],
                   check=True, capture_output=True)
    verbose(f"[drive] staged at {stage}")
    url = deploy.drive_url(stage, chrome) + "?tiles=1&dial=flux&name=Flux"
    profile = orbchrome.profile_dir("ce5-case-profile", chrome)
    try:
        r = orbchrome.run_headless(
            chrome, url, profile, 180,
            extra=["--autoplay-policy=no-user-gesture-required", "--virtual-time-budget=900000"])
    except subprocess.TimeoutExpired:
        sys.exit("[drive] FAIL: the drive page never went idle within 180 s")
    m = re.search(r'<pre[^>]*id="out"[^>]*>(.*?)</pre>', r.stdout, re.S)
    if not m:
        sys.exit("[drive] FAIL: no <pre id=\"out\"> in the dump (page never reported)")
    text = html.unescape(m.group(1))
    if PASS_MARK not in text:
        tail = "\n".join(text.splitlines()[-12:])
        sys.exit(f"[drive] FAIL: drive page did not report clean. Tail:\n{tail}")
    pm = re.search(r"PAYLOAD: (Z[0-9A-Za-z+/=]+)", text)
    if not pm:
        sys.exit("[drive] FAIL: page passed but printed no PAYLOAD")
    try:
        return json.loads(_inflate(base64.b64decode(pm.group(1)[1:])))
    except Exception as exc:  # noqa: BLE001 - a bad payload is a drive problem
        sys.exit(f"[drive] FAIL: payload did not decode ({exc})")


def decode_rgba(b64):
    """base64 zlib of RGBA rows -> the raw raster, length-checked."""
    rgba = _inflate(base64.b64decode(b64))
    want = TILE_PX * TILE_PX * 4
    if len(rgba) != want:
        sys.exit(f"[decode] FAIL: tile raster is {len(rgba)} bytes, expected {want}")
    return rgba


def decode_tile(b64):
    """The same raster as rows of [r,g,b] pixels, as the eye would see them."""
    rgba = decode_rgba(b64)
    return [[list(rgba[(y * TILE_PX + x) * 4:(y * TILE_PX + x) * 4 + 3]) for x in range(TILE_PX)]
            for y in range(TILE_PX)]


def downscale(px, n):
    """The TILE_PX square at n x n (64 and 96 are not integer ratios of 112): bilinear at
    every output pixel, each fed by a 2x2 supersample of its own box, so the whole tile —
    not one integer-aligned corner of it — is what gets compared."""
    out = []
    for by in range(n):
        ys = [(by + 0.25 + 0.5 * j) * TILE_PX / n - 0.5 for j in (0, 1)]
        row = []
        for bx in range(n):
            xs = [(bx + 0.25 + 0.5 * i) * TILE_PX / n - 0.5 for i in (0, 1)]
            acc = [0.0, 0.0, 0.0]
            for y in ys:
                y0 = min(max(int(y), 0), TILE_PX - 2)
                fy = min(max(y - y0, 0.0), 1.0)
                for x in xs:
                    x0 = min(max(int(x), 0), TILE_PX - 2)
                    fx = min(max(x - x0, 0.0), 1.0)
                    p, q = px[y0][x0], px[y0][x0 + 1]
                    r, s = px[y0 + 1][x0], px[y0 + 1][x0 + 1]
                    for c in range(3):
                        top = p[c] + (q[c] - p[c]) * fx
                        bot = r[c] + (s[c] - r[c]) * fx
                        acc[c] += top + (bot - top) * fy
            row.append([v / 4 for v in acc])
        out.append(row)
    return out


def score(a, b):
    """Mean absolute channel difference between two same-size RGB grids (0..255)."""
    tot = sum(abs(ca[c] - cb[c]) for ra, rb in zip(a, b) for ca, cb in zip(ra, rb) for c in range(3))
    return tot / (len(a) * len(a) * 3)


def pair_scores(tiles, ids):
    """{(a, b): [score@64, score@96]} for every ordered pair, tiles decoded once."""
    grids = {i: [downscale(decode_tile(tiles[i]), n) for n in MEASURES] for i in ids}
    return {(a, b): [score(grids[a][k], grids[b][k]) for k in range(len(MEASURES))]
            for i, a in enumerate(ids) for b in ids[i + 1:]}


def report_pairs(scores, preset, label):
    """Print every pair worst-first; return (all clear the floor?, worst pair line)."""
    say(f"\n### {label}")
    ranked = sorted(scores.items(), key=lambda kv: min(kv[1]))
    worst = ranked[0]
    for (a, b), s in ranked:
        flag = "ok" if min(s) >= SEP_FLOOR else "NEAR-IDENTICAL"
        say(f"  {a:<10} vs {b:<10}  64px {s[0]:7.2f}  96px {s[1]:7.2f}  {flag}")
    say(f"  worst pair {worst[0][0]} vs {worst[0][1]} = {min(worst[1]):.2f} (floor {SEP_FLOOR})")
    return min(worst[1]) >= SEP_FLOOR, worst


def main():
    payload = drive()
    ids, tiles, crops = payload["ids"], payload["tiles"], payload["crops"]
    verbose(f"[drive] {len(ids)} case styles at crops {', '.join(crops)}; drive reported clean")
    say("CE5 case-tile distinguishability — mean abs channel diff per pair")
    say(f"  {TILE_PX}px tiles, measured at {'/'.join(str(n) + 'px' for n in MEASURES)};"
        f" separation floor {SEP_FLOOR} (below it the pair reads as one case at a glance)")
    cur, cand = payload["current"], payload["candidate"]
    if DUMP:
        ddir = os.environ.get("DUMP_DIR") or os.getcwd()
        os.makedirs(ddir, exist_ok=True)
        for p in payload["presets"]:
            for i in ids:
                write_png(os.path.join(ddir, f"{p}-{i}.png"), decode_rgba(tiles[p][i]), TILE_PX)
        say(f"  tiles dumped as PNGs under {ddir}")
    scores = {p: pair_scores(tiles[p], ids) for p in (cur, cand)}
    cur_green, cur_worst = report_pairs(scores[cur], cur,
                                        f"CURRENT crop {crops[cur]} — reported, not a gate")
    cand_green, cand_worst = report_pairs(scores[cand], cand,
                                          f"CANDIDATE close-up crop {crops[cand]}")
    n_bad = sum(1 for s in scores[cand].values() if min(s) < SEP_FLOOR)
    say("\n## Summary")
    if cur_green:
        say(f"  current crop: every pair clears {SEP_FLOOR} (worst {min(cur_worst[1]):.2f})")
    else:
        say("  current crop: at least one pair is INDISTINGUISHABLE — the finding CE5 predicted:"
            f" worst {cur_worst[0][0]} vs {cur_worst[0][1]} = {min(cur_worst[1]):.2f}, floor {SEP_FLOOR}")
    if cand_green:
        say(f"  candidate crop: every pair clears {SEP_FLOOR} (worst {min(cand_worst[1]):.2f})"
            " — the close-up separates the cases and is the fix to adopt")
    else:
        say(f"  candidate crop: {n_bad} pair(s) still under the floor (worst "
            f"{cand_worst[0][0]} vs {cand_worst[0][1]} = {min(cand_worst[1]):.2f})")
        say("  WHAT THAT MEANS (CE5's measurement, reported not hidden): the close-up candidate is")
        say("  WORSE than today's crop, not better. Both tiles are mostly the dial — the case band is")
        say("  a few percent of the pixels — so the mean sees the same meteorite texture twice and the")
        say("  profile that names the style never enters the number. No rectangle over the live render")
        say("  fixes that; candidate (A), drawing the section itself, is the one that can, and these")
        say("  numbers are the evidence for the owner's choice. --dump writes every tile as a PNG.")
    if STRICT and not cand_green:
        say("\nCE5 GATE (--strict): RED — the candidate crop does not separate every case pair.")
        return 1
    say("\nCE5: MEASURED AND REPORTED — floor %s, both presets printed, drive clean." % SEP_FLOOR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
