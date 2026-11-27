#!/usr/bin/env python3
"""E4 (CE5 option B, owner ruling 2026-11-26): every case tile must read as a DIFFERENT
CASE, not a different label.

What the eye decides in the editor is the tile: one 112x112 canvas, shown round, that crops
the editor's own 466 px render of the style. This script measures, for every pair of case
styles, how far apart the two tiles actually are: the mean absolute channel difference over
the visible disc at 64px and 96px, and the share of the disc that visibly changes at full
size. It does that for the crop the editor draws with (CASE_THUMB_CROP: the case perimeter at
half past one, about 2x) and, for comparison only, for v1.9.3's 130 px slice of the top arc.

How: it drives _selftest/bank3-drive.html in chromium headless (the same page and pipeline
the shelf re-bake uses, tools/orbchrome.py), which mounts the editor on the Flux preset,
renders one tile per CASE_STYLES id at both crops with the editor's own drawCaseThumb, and
prints the rasters. Python decodes, resizes, scores every pair and prints the table.

The crop in use is the gate: every pair must clear both floors, or the run exits 1. The
v1.9.3 crop is printed beside it, never asserted.

Run:  python3 apps/clock/editor/_selftest/case_distinguishability.py   (make check-editor runs it)
Flags: --verbose | --dump (PNGs to $DUMP_DIR) | --floor=N (mean floor) | --area=N (visible % floor)
Exit codes: 0 every pair apart / 1 a pair too alike / 2 drive or parse.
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
# The floors. A style is named by a feature on its band (a rivet, the reeding, a ledge), so two
# tiles share most of their pixels however good the crop is, and the mean is small even when the
# eye tells them apart at once. The floors sit where v1.9.3's crop failed and the eye agreed
# (coin edge / riveted there: 0.81 and 1.4%, one band of metal); a single rivet on the 2x rim is
# about 3.5% of the disc. Below either floor a pair is called one case.
SEP_FLOOR = 2.5        # mean abs channel diff (0..255) over the disc a pair must reach
AREA_FLOOR = 2.5       # percent of the disc that must visibly change between two styles
VIS_STEP = 24          # a channel step the eye sees on a 112 px tile
PASS_MARK = "RESULT: PASS"

VERBOSE = "--verbose" in sys.argv
DUMP = "--dump" in sys.argv           # write every tile as a PNG (--dump-dir), for the eye
for _a in sys.argv:                   # --floor=N / --area=N move the floors the table prints against
    if _a.startswith("--floor="):
        SEP_FLOOR = float(_a.split("=", 1)[1])
    if _a.startswith("--area="):
        AREA_FLOOR = float(_a.split("=", 1)[1])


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


def in_disc(n):
    """The tile is drawn round (clock-host.js tiles(): border-radius 50%), so only the pixels
    inside the inscribed circle are ever seen: the corners are left out of every score."""
    r = n / 2.0
    return [[(x + 0.5 - r) ** 2 + (y + 0.5 - r) ** 2 <= r * r for x in range(n)] for y in range(n)]


def score(a, b):
    """Mean absolute channel difference (0..255) over the visible disc of two RGB grids."""
    mask = in_disc(len(a))
    tot = n = 0
    for ra, rb, rm in zip(a, b, mask):
        for ca, cb, m in zip(ra, rb, rm):
            if m:
                tot += sum(abs(ca[c] - cb[c]) for c in range(3))
                n += 3
    return tot / n


def visible_area(a, b):
    """Percent of the visible disc where the two tiles differ by at least VIS_STEP in some
    channel at full tile size: how much of the tile the eye can see change, which the mean
    understates when a style differs in a thin band (coin edge's reeding, a rivet)."""
    mask = in_disc(len(a))
    hit = n = 0
    for ra, rb, rm in zip(a, b, mask):
        for ca, cb, m in zip(ra, rb, rm):
            if m:
                n += 1
                hit += max(abs(ca[c] - cb[c]) for c in range(3)) >= VIS_STEP
    return 100.0 * hit / n


def pair_scores(tiles, ids):
    """{(a, b): [mean@64, mean@96, visible % @112]} for every pair, tiles decoded once."""
    full = {i: decode_tile(tiles[i]) for i in ids}
    grids = {i: [downscale(full[i], n) for n in MEASURES] for i in ids}
    return {(a, b): [score(grids[a][k], grids[b][k]) for k in range(len(MEASURES))]
            + [visible_area(full[a], full[b])]
            for i, a in enumerate(ids) for b in ids[i + 1:]}


def clears(s):
    return min(s[:len(MEASURES)]) >= SEP_FLOOR and s[-1] >= AREA_FLOOR


def report_pairs(scores, label):
    """Print every pair worst-first; return (all clear both floors?, the pairs that do not)."""
    say(f"\n### {label}")
    ranked = sorted(scores.items(), key=lambda kv: min(kv[1][:len(MEASURES)]))
    for (a, b), s in ranked:
        flag = "ok" if clears(s) else "TOO ALIKE"
        say(f"  {a:<8} vs {b:<8}  64px {s[0]:6.2f}  96px {s[1]:6.2f}  visible {s[2]:5.1f}%  {flag}")
    worst_mean = ranked[0]
    worst_area = min(scores.items(), key=lambda kv: kv[1][-1])
    say(f"  worst mean {worst_mean[0][0]} vs {worst_mean[0][1]} = {min(worst_mean[1][:len(MEASURES)]):.2f}"
        f" (floor {SEP_FLOOR}); least visible {worst_area[0][0]} vs {worst_area[0][1]}"
        f" = {worst_area[1][-1]:.1f}% (floor {AREA_FLOOR}%)")
    bad = [(a, b) for (a, b), s in scores.items() if not clears(s)]
    return not bad, bad


def main():
    payload = drive()
    ids, tiles, crops = payload["ids"], payload["tiles"], payload["crops"]
    verbose(f"[drive] {len(ids)} case styles at crops {', '.join(crops)}; drive reported clean")
    say("E4 case-tile distinguishability: every pair of case tiles, as the round tile shows them")
    say(f"  {TILE_PX}px tiles; mean abs channel diff at {'/'.join(str(n) + 'px' for n in MEASURES)}"
        f" (floor {SEP_FLOOR}) and the share of the disc that visibly changes, any channel"
        f" >= {VIS_STEP} (floor {AREA_FLOOR}%)")
    cur, before = payload["current"], payload["before"]
    if DUMP:
        ddir = os.environ.get("DUMP_DIR") or os.getcwd()
        os.makedirs(ddir, exist_ok=True)
        for p in payload["presets"]:
            for i in ids:
                write_png(os.path.join(ddir, f"{p}-{i}.png"), decode_rgba(tiles[p][i]), TILE_PX)
        say(f"  tiles dumped as PNGs under {ddir}")
    _, before_bad = report_pairs(pair_scores(tiles[before], ids),
                                 f"BEFORE: v1.9.3's crop {crops[before]}, reported, not a gate")
    green, bad = report_pairs(pair_scores(tiles[cur], ids),
                              f"IN USE: the editor's CASE_THUMB_CROP {crops[cur]}")
    say("\n## Summary")
    say(f"  v1.9.3's crop: {len(before_bad)} pair(s) too alike")
    if not green:
        say(f"  crop in use: {len(bad)} pair(s) too alike: " + ", ".join(f"{a}/{b}" for a, b in bad))
        say("\nE4 GATE: RED, the case tiles in use do not tell every style apart.")
        return 1
    say(f"  crop in use: all {len(ids) * (len(ids) - 1) // 2} pairs clear both floors")
    say("\nE4 GATE: GREEN, every case tile in use is measurably its own.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
