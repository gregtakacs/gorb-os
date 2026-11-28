#!/usr/bin/env python3
"""The news editor's art, drawn once here with Pillow so its two templates bake exactly the looks
that were baked by hand before it (docs/news-app.md §7), and written as data the editor reads:

    python3 apps/news/art/make_art.py          writes apps/news/editor/news-art.js and news-fonts.js
    python3 apps/news/art/make_art.py --check  fails when either file is not what it would write

news-art.js (window.NewsArt) holds the templates' designs (Scope and Paper as the hand bake had them,
and the plain start), the faces the editor offers, the app's own masthead (words.h W_TITLE), and
what a browser cannot draw the way Pillow drew it:
  - the glyph sheets of the templates' six fonts (DejaVu Sans 17 and 12, Sans Bold 28; Serif 17
    and 12, Serif Bold 30): every ASCII glyph's coverage in a cell of one size, its ink from the
    cell's left edge on a shared baseline, as FreeType drew it. A design in one of those faces at
    one of those sizes bakes from these sheets; any other face or size the editor draws itself;
  - the plate's rings of colour: the background was drawn at twice the glass as 233 discs from
    the rim in, and the map says which disc each pixel took its colour from (1..233, 0 none) and
    `t` each disc's share of the way from the middle's colour to the rim's, so the editor colours
    any gradient as Pillow did (and shrinks it as Pillow's LANCZOS did); the range rings apart;
  - the selection dot's disc, drawn at four times its 8 px.
news-fonts.js (window.NewsFonts) holds the four DejaVu faces cut to ASCII, for the editor to draw
them at sizes the sheets do not hold (DejaVu's licence is in DejaVu-LICENSE.txt beside it).

Needs Pillow, and fontTools for news-fonts.js. Each sheet is zlib, then base64.
"""
import argparse
import base64
import io
import json
import os
import sys
import zlib

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
EDITOR = os.path.join(APP, "editor")
FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
GLASS, CX, K = 466, 233, 2
ASCII = tuple(chr(c) for c in range(0x20, 0x7F))
RINGS = (150, 210)
ART_VERSION = 1
# the faces, as the editor names them, and their files
FACES = {"DejaVu Sans": "DejaVuSans.ttf", "DejaVu Sans Bold": "DejaVuSans-Bold.ttf",
         "DejaVu Serif": "DejaVuSerif.ttf", "DejaVu Serif Bold": "DejaVuSerif-Bold.ttf"}
# the templates' fonts: Scope's and Paper's (the retired apps/news/art/bake_theme.py LOOKS, as it was)
SHEETS = (("DejaVu Sans", 17), ("DejaVu Sans", 12), ("DejaVu Sans Bold", 28),
          ("DejaVu Serif", 17), ("DejaVu Serif", 12), ("DejaVu Serif Bold", 30))
# the faces the editor offers: DejaVu (regular and bold, the sheets' and news-fonts.js's names),
# then the runtime's library (fonts@1, tools/orb-manager/web/runtime/vendor/fonts.css) that
# draws ASCII as a theme font must
DEJAVU = {"DejaVu Sans": ["DejaVu Sans", "DejaVu Sans Bold"], "DejaVu Serif": ["DejaVu Serif", "DejaVu Serif Bold"]}
LIBRARY = ["Inter", "IBM Plex Sans", "IBM Plex Mono", "Newsreader", "Playfair Display", "Bodoni Moda", "Cormorant Garamond",
           "DM Serif Display", "Abril Fatface", "Montserrat", "Manrope", "Poppins", "Jost", "Space Grotesk", "Space Mono", "Oswald",
           "Barlow Condensed", "Bebas Neue", "Big Shoulders Display", "Syne", "Unbounded", "Orbitron", "Michroma", "Audiowide",
           "Righteous", "Cinzel", "Special Elite", "UnifrakturMaguntia", "Lobster", "Pacifico", "Shrikhand", "VT323", "Silkscreen",
           "Press Start 2P", "Major Mono Display"]


def app_title():
    """The app's own masthead, words.h W_TITLE: a theme that keeps it bakes values layout 1."""
    import re
    m = re.search(r'#define\s+W_TITLE\s+"([^"]*)"', open(os.path.join(APP, "words.h")).read())
    return m.group(1)


def looks():
    """The templates' designs: Scope and Paper as the retired apps/news/art/bake_theme.py LOOKS had
    them (its art is this file's sheets, plate map and dot), and the plain start."""
    t = app_title()
    def part(face, bold, px, **kw):
        return dict(face=face, bold=bold, px=px, **kw)
    return {
        "scope": {"name": "Scope",
                  "plate": {"kind": "gradient", "centre": "#0E1613", "rim": "#030605", "picture": None, "rings": True, "ring": "#14281D"},
                  "masthead": part("DejaVu Sans", True, 28, text=t, top="#B6FF9E", foot="#4FD94A", rule="short", ruleColour="#2A6A44"),
                  "head": part("DejaVu Sans", False, 17, small=12, ink="#E6F0EA", accent="#7CFF6B"),
                  "meta": part("DejaVu Sans", False, 12, colour="#8A9A90", warning="#FFB23C"),
                  "card": part("DejaVu Sans", False, 17, ink="#E6F0EA", rule=True, ruleColour="#2A6A44"),
                  "footer": part("DejaVu Sans", False, 12, colour="#8A9A90", warning="#FFB23C")},
        "paper": {"name": "Paper",
                  "plate": {"kind": "gradient", "centre": "#F6F0E1", "rim": "#E4D9C0", "picture": None, "rings": False, "ring": "#C9BC9C"},
                  "masthead": part("DejaVu Serif", True, 30, text=t, top="#1E1B16", foot="#1E1B16", rule="double", ruleColour="#1E1B16"),
                  "head": part("DejaVu Serif", False, 17, small=12, ink="#1E1B16", accent="#A3241B"),
                  "meta": part("DejaVu Serif", False, 12, colour="#6E6455", warning="#B85C00"),
                  "card": part("DejaVu Serif", False, 17, ink="#1E1B16", rule=True, ruleColour="#1E1B16"),
                  "footer": part("DejaVu Serif", False, 12, colour="#6E6455", warning="#B85C00")},
        "blank": {"name": "",
                  "plate": {"kind": "flat", "centre": "#101010", "rim": "#101010", "picture": None, "rings": False, "ring": "#2A2A2A"},
                  "masthead": part("DejaVu Sans", True, 28, text=t, top="#F2F2F2", foot="#F2F2F2", rule="none", ruleColour="#5A5A5A"),
                  "head": part("DejaVu Sans", False, 17, small=12, ink="#EDEDED", accent="#FFFFFF"),
                  "meta": part("DejaVu Sans", False, 12, colour="#9A9A9A", warning="#FFB23C"),
                  "card": part("DejaVu Sans", False, 17, ink="#EDEDED", rule=False, ruleColour="#5A5A5A"),
                  "footer": part("DejaVu Sans", False, 12, colour="#9A9A9A", warning="#FFB23C")},
    }


def z64(b):
    return base64.b64encode(zlib.compress(bytes(b), 9)).decode("ascii")


def sheet(face, px):
    """One font's glyphs exactly as the hand bake made them (the retired bake_theme.py font())."""
    f = ImageFont.truetype(FONT_DIR + FACES[face], px)
    boxes = {c: f.getbbox(c) for c in ASCII}
    top = min(b[1] for b in boxes.values() if b[2] > b[0])
    bottom = max(b[3] for b in boxes.values() if b[2] > b[0])
    asc, desc = f.getmetrics()
    top, bottom = min(top, 0), max(bottom, asc + desc)
    w = max(b[2] - b[0] for b in boxes.values())
    h = bottom - top
    space = max(1, round(f.getlength(" ")))
    cov = bytearray()
    for c in ASCII:
        mask = Image.new("L", (w, h), 0)
        l, _t, r, _b = boxes[c]
        if r > l:
            ImageDraw.Draw(mask).text((-l, -top), c, font=f, fill=255)
        cov += mask.tobytes()
    return {"w": w, "h": h, "space": space, "z": z64(cov)}


def plate_maps():
    """Which disc each pixel of the doubled glass took (the retired bake_theme.py plate()), and the rings."""
    n = GLASS * K
    disc = Image.new("L", (n, n), 0)
    g = ImageDraw.Draw(disc)
    for r in range(CX * K, 0, -2):
        g.ellipse((CX * K - r, CX * K - r, CX * K + r, CX * K + r), fill=r // 2)
    ring = Image.new("L", (n, n), 0)
    gr = ImageDraw.Draw(ring)
    for i, r in enumerate(RINGS):
        gr.ellipse(((CX - r) * K, (CX - r) * K, (CX + r) * K, (CX + r) * K), outline=i + 1, width=K)
    # each disc's share of the way from the middle's colour to the rim's, as the hand bake took it
    t = [0.0] + [((v * 2) / (CX * K)) ** 1.6 for v in range(1, CX * K // 2 + 1)]
    return {"k": K, "n": n, "discs": CX * K // 2, "disc": z64(disc.tobytes()), "ring": z64(ring.tobytes()),
            "rings": list(RINGS), "t": t}


def dot_mask(d=8):
    big = Image.new("L", (d * 4, d * 4), 0)
    ImageDraw.Draw(big).ellipse((0, 0, d * 4 - 1, d * 4 - 1), fill=255)
    return {"d": d, "n": d * 4, "z": z64(big.tobytes())}


def art_js():
    art = {"version": ART_VERSION, "glass": GLASS, "cx": CX, "app_title": app_title(), "looks": looks(),
           "faces": {"dejavu": DEJAVU, "library": LIBRARY, "default": "DejaVu Sans", "fallback": "sans-serif"},
           "sheets": {"%s|%d" % (face, px): sheet(face, px) for face, px in SHEETS},
           "plate": plate_maps(), "dot": dot_mask()}
    return ("/* news-art.js: written by apps/news/art/make_art.py; do not edit. */\n"
            "window.NewsArt = " + json.dumps(art, sort_keys=True, separators=(",", ":")) + ";\n")


def fonts_js():
    from fontTools import subset
    from fontTools.ttLib import TTFont
    out = {}
    for face, fn in FACES.items():
        tt = TTFont(FONT_DIR + fn, recalcTimestamp=False)
        opt = subset.Options()
        opt.layout_features = ["kern"]
        opt.hinting = False
        opt.name_IDs = ["*"]
        opt.notdef_outline = True
        sub = subset.Subsetter(opt)
        sub.populate(unicodes=list(range(0x20, 0x7F)))
        sub.subset(tt)
        tt["head"].modified = tt["head"].created     # the same bytes every run
        b = io.BytesIO()
        tt.save(b)
        out[face] = "data:font/ttf;base64," + base64.b64encode(b.getvalue()).decode("ascii")
    return ("/* news-fonts.js: written by apps/news/art/make_art.py; do not edit. DejaVu Sans and Serif,\n"
            " * regular and bold, cut to ASCII (the theme's fonts draw ASCII alone). The licence is\n"
            " * DejaVu-LICENSE.txt beside this file. */\n"
            "window.NewsFonts = " + json.dumps(out, sort_keys=True, separators=(",", ":")) + ";\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    bad = 0
    for name, make in (("news-art.js", art_js), ("news-fonts.js", fonts_js)):
        p = os.path.join(EDITOR, name)
        if name == "news-fonts.js" and a.check:
            try:
                import fontTools  # noqa: F401
            except ImportError:
                print("skip %s: no fontTools here to cut the faces with" % name)
                continue
        text = make()
        if a.check:
            same = os.path.exists(p) and open(p, encoding="utf-8").read() == text
            print("%s %s" % ("ok  " if same else "FAIL", name))
            bad += not same
        else:
            os.makedirs(EDITOR, exist_ok=True)
            open(p, "w", encoding="utf-8").write(text)
            print("wrote %s, %d B" % (os.path.relpath(p, os.path.dirname(os.path.dirname(APP))), len(text)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
