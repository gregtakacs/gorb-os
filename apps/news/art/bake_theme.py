#!/usr/bin/env python3
"""Bake the news app's two looks, Scope and Paper (docs/news-app.md §7). No editor yet, so the
themes are baked by hand, as flights' were before its editor (apps/flights/art/bake_theme.py).

    python3 apps/news/art/bake_theme.py [--look scope|paper] [--out DIR] [--version vX.Y.Z]

Needs Pillow and node. The art is drawn with Pillow, the theme assembled by the OS's own stage
bake (baker@1's GorbBake.stage3) under node, so its planes, checks and packing are the editors'.

What a news theme holds, and what apps/news/main.c expects of it:
  - the plate: the background, the whole glass;
  - seven fonts (theme-text-plan §2.1), ASCII, in the look's typeface: headline and its accent,
    the small face and its accent (ten on the glass), quiet and warning, and the masthead;
  - a label (§2.2) for every block apps/news/layout.h numbers, at the same slot: ten headlines,
    ten source lines, the masthead, the footer, the card's headline, source, summary and count,
    and the two message lines. Each is baked at the top of the glass and posed by the app to the
    block's height; its tones name its fonts (a headline's warning and quiet tones are the small
    face, plain and selected, which the app uses for ten on the glass);
  - slot 28, the selection's dot, slot 29, the card's rule, and slot 30, the masthead's rule,
    each posed (or hidden) by the app;
  - the values (layout 1): the labels' padding, then for each of layout.h's six faces its line
    height and its 95 ASCII advances, measured exactly as the OS measures them
    (main/stage/orb_label.c orb_font_measure), so the app fits its words to the theme's fonts.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(APP))
BAKER = os.path.join(ROOT, "tools", "orb-manager", "web", "runtime", "baker@1", "orbtheme-baker.js")
FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
GLASS, CX = 466, 233
ASCII = tuple(chr(c) for c in range(0x20, 0x7F))
NONE = 0xF
PAD = 2
BOX_W = 404                           # layout.h NL_MAXW 400 plus the padding, centred
SHORT_W, TITLE_W, COUNT_W = 300, 240, 160   # layout.h NL_SHORT_W, NL_TITLE_W, NL_COUNT_W plus the padding
VALUES_VER = 1
MARK_SLOT, RULE_SLOT, MAST_SLOT = 28, 29, 30

# The looks. Each is its own (app-design-rules "Looks": nothing borrowed between looks).
LOOKS = {
    "scope": dict(name="News Scope", face="DejaVuSans.ttf", title_face="DejaVuSans-Bold.ttf",
                  bg=("#0E1613", "#030605"), ink="#E6F0EA", accent="#7CFF6B", quiet="#8A9A90",
                  warning="#FFB23C", title=("#B6FF9E", "#4FD94A"), rule="#2A6A44", ring="#14281D",
                  head_px=17, small_px=12, title_px=28),
    "paper": dict(name="News Paper", face="DejaVuSerif.ttf", title_face="DejaVuSerif-Bold.ttf",
                  bg=("#F6F0E1", "#E4D9C0"), ink="#1E1B16", accent="#A3241B", quiet="#6E6455",
                  warning="#B85C00", title=("#1E1B16", "#1E1B16"), rule="#1E1B16", ring=None,
                  head_px=17, small_px=12, title_px=30),
}

# Fonts by slot: (which face, size key, colour key).
FONTS = (("face", "head_px", "ink"), ("face", "head_px", "accent"), ("face", "small_px", "ink"),
         ("face", "small_px", "accent"), ("face", "small_px", "quiet"), ("face", "small_px", "warning"),
         ("title_face", "title_px", "title"))
F_HEAD, F_HEAD_A, F_SMALL, F_SMALL_A, F_QUIET, F_WARN, F_TITLE = range(7)
# layout.h's faces, in its order: TITLE, HEAD, HEAD_S, META, BODY, FOOT
LAYOUT_FACES = (F_TITLE, F_HEAD, F_SMALL, F_QUIET, F_HEAD, F_QUIET)


def labels():
    """Every label: (slot, lines, width, the font each tone names: normal, accent, warning,
    quiet). A label's plane is PSRAM the stage holds while the app shows (w x h x 3), so the
    short lines (sources, masthead, footer, count) get narrower boxes than the headlines."""
    out = []
    for k in range(10):                   # headlines: 3 lines for the first three, 2 for the next two
        n = 3 if k < 3 else 2 if k < 5 else 1
        out.append((k, n, BOX_W, (F_HEAD, F_HEAD_A, F_SMALL, F_SMALL_A)))
    for k in range(10):                   # their source lines
        out.append((10 + k, 1, SHORT_W, (F_QUIET, F_SMALL_A, F_WARN, F_QUIET)))
    out += [(20, 1, TITLE_W, (F_TITLE, F_TITLE, NONE, NONE)),   # masthead
            (21, 1, SHORT_W, (F_QUIET, NONE, F_WARN, F_QUIET)), # footer
            (22, 4, BOX_W, (F_HEAD, F_HEAD_A, NONE, NONE)),     # card: headline
            (23, 1, SHORT_W, (F_QUIET, NONE, NONE, F_QUIET)),   # card: source
            (24, 12, BOX_W, (F_HEAD, NONE, NONE, NONE)),        # card: summary
            (25, 1, COUNT_W, (F_QUIET, NONE, NONE, F_QUIET)),   # card: count
            (26, 2, BOX_W, (F_HEAD, NONE, NONE, NONE)),         # message
            (27, 3, BOX_W, (F_QUIET, NONE, F_WARN, F_QUIET))]   # its second part
    return out


def colour(c):
    return c if isinstance(c, tuple) else (c, c)


def font(look, which):
    """One font: every ASCII glyph in a cell of one size, its ink from the cell's left edge on a
    shared baseline. Returns (cell w, cell h, glyph images, space advance, tracking, advances)."""
    face_key, px_key, col_key = FONTS[which]
    f = ImageFont.truetype(FONT_DIR + look[face_key], look[px_key])
    boxes = {c: f.getbbox(c) for c in ASCII}
    top = min(b[1] for b in boxes.values() if b[2] > b[0])
    bottom = max(b[3] for b in boxes.values() if b[2] > b[0])
    asc, desc = f.getmetrics()
    top, bottom = min(top, 0), max(bottom, asc + desc)
    w = max(b[2] - b[0] for b in boxes.values())
    h = bottom - top
    space, track = max(1, round(f.getlength(" "))), 1
    c0, c1 = colour(look[col_key])
    glyphs, adv = [], []
    for c in ASCII:
        mask = Image.new("L", (w, h), 0)
        l, _t, r, _b = boxes[c]
        if r > l:
            ImageDraw.Draw(mask).text((-l, -top), c, font=f, fill=255)
        img = Image.new("RGBA", (w, h), c0)
        img.putalpha(mask)
        glyphs.append(img)
        # the OS's measure: the rightmost column with any ink, plus one, plus tracking
        cols = [x for x in range(w) if any(mask.getpixel((x, y)) for y in range(h))]
        adv.append(cols[-1] + 1 + track if cols else space)
    return dict(w=w, h=h, glyphs=glyphs, space=space, track=track, adv=adv, top=c0, foot=c1)


def plate(look):
    """The background: a gradient from the middle out (and the scope's faint range rings)."""
    k = 2
    img = Image.new("RGBA", (GLASS * k, GLASS * k))
    a = tuple(int(look["bg"][0][i:i + 2], 16) for i in (1, 3, 5))
    b = tuple(int(look["bg"][1][i:i + 2], 16) for i in (1, 3, 5))
    g = ImageDraw.Draw(img)
    for r in range(CX * k, 0, -2):
        t = (r / (CX * k)) ** 1.6
        g.ellipse((CX * k - r, CX * k - r, CX * k + r, CX * k + r),
                  fill=tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3)) + (255,))
    if look["ring"]:
        for r in (150, 210):
            g.ellipse(((CX - r) * k, (CX - r) * k, (CX + r) * k, (CX + r) * k), outline=look["ring"], width=k)
    return img.resize((GLASS, GLASS), Image.LANCZOS)


def masthead_rule(look):
    """Under the masthead: the scope's short rule, or a newspaper's double rule."""
    if look["ring"]:
        return Image.new("RGBA", (120, 2), look["rule"])
    img = Image.new("RGBA", (240, 6), (0, 0, 0, 0))
    g = ImageDraw.Draw(img)
    g.rectangle((0, 0, 239, 1), fill=look["rule"])
    g.rectangle((0, 5, 239, 5), fill=look["rule"])
    return img


def dot(col, d=8):
    big = Image.new("RGBA", (d * 4, d * 4), (0, 0, 0, 0))
    ImageDraw.Draw(big).ellipse((0, 0, d * 4 - 1, d * 4 - 1), fill=col)
    return big.resize((d, d), Image.LANCZOS)


def rule(col):
    img = Image.new("RGBA", (180, 2), col)
    return img


def preview(bg, look, fonts):
    """The picker's picture: the look's list, at 232 px."""
    g = bg.copy()
    mr = masthead_rule(look)
    g.alpha_composite(mr, (CX - mr.width // 2, 34 + fonts[F_TITLE]["h"] + 6))
    d = ImageDraw.Draw(g)
    tf = ImageFont.truetype(FONT_DIR + look["title_face"], look["title_px"])
    hf = ImageFont.truetype(FONT_DIR + look["face"], look["head_px"])
    sf = ImageFont.truetype(FONT_DIR + look["face"], look["small_px"])
    d.text((CX, 34), "News", font=tf, fill=colour(look["title"])[0], anchor="mt")
    y = 110
    for i, (h1, h2, m) in enumerate((("Harbour bridge reopens", "after a week of repairs", "BBC, 12 min ago"),
                                     ("Council keeps the", "night buses running", "NPR, 1 h ago"),
                                     ("Probe sends its first", "pictures home", "NASA, 3 h ago"))):
        ink = look["accent"] if i == 0 else look["ink"]
        d.text((CX, y), h1, font=hf, fill=ink, anchor="mt")
        d.text((CX, y + fonts[F_HEAD]["h"]), h2, font=hf, fill=ink, anchor="mt")
        d.text((CX, y + 2 * fonts[F_HEAD]["h"]), m, font=sf, fill=look["accent"] if i == 0 else look["quiet"], anchor="mt")
        y += 2 * fonts[F_HEAD]["h"] + fonts[F_QUIET]["h"] + 16
    return g.resize((232, 232), Image.LANCZOS)


def values(fonts):
    b = bytearray([PAD, len(LAYOUT_FACES)])
    for which in LAYOUT_FACES:
        f = fonts[which]
        if f["h"] > 255 or any(a > 255 for a in f["adv"]):
            sys.exit("a font too big for the values' bytes")
        b.append(f["h"])
        b.extend(f["adv"])
    return bytes(b)


STAGE_JS = r"""
const B = require(process.argv[1]), m = JSON.parse(require('fs').readFileSync(process.argv[2], 'utf8'));
const fs = require('fs'), rd = (f, w, h) => ({ w, h, rgba: new Uint8Array(fs.readFileSync(f)) });
const S = B.stage3({ dither: true }), AUX = B.classId('aux');
S.row({ n: S.id(), class: B.classId('plate'), slot: 0, x: 0, y: 0, w: m.glass, h: m.glass, order: 0,
        alpha: 255, n_frames: 1 }, rd(m.bg, m.glass, m.glass), false, true);
for (const f of m.fonts)
  S.font({ n: S.id(), class: B.classId('text'), slot: f.slot, x: 0, y: 0, w: f.w, h: f.h, order: 0,
           n_frames: f.files.length, pivot_x: f.space, pivot_y: f.track },
         f.files.map((g) => rd(g, f.w, f.h)), f.top, f.foot);
for (const l of m.labels)
  S.label({ n: S.id(), class: AUX, slot: l.slot, kind: 2, src: B.SOURCES.indexOf('text'), x: l.x, y: l.y,
            w: l.w, h: l.h, pivot_x: l.w >> 1, pivot_y: l.h >> 1, order: 4, alpha: 255, n_frames: 1,
            str: l.str, radius: l.pad, digit: 1, end: 0 }, null);
for (const r of m.rows)
  S.row({ n: S.id(), class: AUX, slot: r.slot, x: r.x, y: r.y, w: r.w, h: r.h, pivot_x: r.w >> 1,
          pivot_y: r.h >> 1, order: 3, alpha: 255, n_frames: 1 }, rd(r.file, r.w, r.h), true, true);
S.values(new Uint8Array(fs.readFileSync(m.values)), m.values_ver);
S.preview({ plane: rd(m.preview, 232, 232), x: 0, y: 0, order: 3 });
const b = S.finish({ name: m.name, slug: 'news', serial: m.serial, abi: B.GEOM_ABI6,
                     design: new Uint8Array(Buffer.from(JSON.stringify(m.design))) });
fs.writeFileSync(m.out, Buffer.from(b.bytes));
process.stdout.write(JSON.stringify({ bytes: b.bytes.length }));
"""


def bake(key, outdir, node, version):
    look = LOOKS[key]
    tmp = tempfile.mkdtemp(prefix="news-bake.")
    def raw(img, n):
        p = os.path.join(tmp, n)
        open(p, "wb").write(img.convert("RGBA").tobytes())
        return p
    fonts = [font(look, i) for i in range(len(FONTS))]
    bg = plate(look)
    m = {"glass": GLASS, "bg": raw(bg, "bg"), "name": look["name"], "serial": 1, "values_ver": VALUES_VER,
         "design": {"app": "news", "appVersion": version, "look": key, "baked": "apps/news/art/bake_theme.py"},
         "out": os.path.join(outdir, "news-%s.orbtheme" % key)}
    m["fonts"] = [{"slot": i, "w": f["w"], "h": f["h"], "space": f["space"], "track": f["track"],
                   "top": f["top"], "foot": f["foot"],
                   "files": [raw(g, "f%d_%03d" % (i, j)) for j, g in enumerate(f["glyphs"])]}
                  for i, f in enumerate(fonts)]
    m["labels"] = []
    for slot, lines, bw, tones in labels():
        lh = max(fonts[t]["h"] for t in tones if t != NONE)
        m["labels"].append({"slot": slot, "x": CX - bw // 2, "y": 0, "w": bw, "h": lines * lh + 2 * PAD,
                            "pad": PAD, "str": sum(t << (4 * k) for k, t in enumerate(tones))})
    m["rows"] = [{"slot": MARK_SLOT, "x": CX - 4, "y": CX - 4, "w": 8, "h": 8, "file": raw(dot(look["accent"]), "mark")},
                 {"slot": RULE_SLOT, "x": CX - 90, "y": CX - 1, "w": 180, "h": 2, "file": raw(rule(look["rule"]), "rule")}]
    mr = masthead_rule(look)
    m["rows"].append({"slot": MAST_SLOT, "x": CX - mr.width // 2, "y": CX - mr.height // 2, "w": mr.width,
                      "h": mr.height, "file": raw(mr, "mast")})
    vp = os.path.join(tmp, "values")
    open(vp, "wb").write(values(fonts))
    m["values"] = vp
    m["preview"] = raw(preview(bg, look, fonts), "preview")
    mf = os.path.join(tmp, "m.json")
    json.dump(m, open(mf, "w"))
    r = subprocess.run([node, "-e", STAGE_JS, BAKER, mf], capture_output=True, text=True, timeout=600)
    if r.returncode:
        sys.exit("the stage bake refused %s:\n%s" % (look["name"], (r.stderr or r.stdout)[-2000:]))
    shutil.rmtree(tmp)
    got = json.loads(r.stdout)
    print("baked %-50s %8d B, line heights %s" % (m["out"], got["bytes"],
                                                  "/".join(str(fonts[i]["h"]) for i in LAYOUT_FACES)))
    return m["out"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--look", choices=list(LOOKS), action="append")
    ap.add_argument("--out", default=os.path.join(APP, "build", "themes"))
    ap.add_argument("--version", default=open(os.path.join(APP, "version.txt")).read().strip())
    a = ap.parse_args()
    node = shutil.which("node")
    if not node:
        sys.exit("bake_theme.py needs node")
    os.makedirs(a.out, exist_ok=True)
    for key in a.look or list(LOOKS):
        bake(key, a.out, node, a.version)


if __name__ == "__main__":
    main()
