#!/usr/bin/env python3
"""Draw apps/news/icon.png: the shelf's dark disc and thin rim (as flights' and the clock's),
a cream newspaper page, and its headline in amber (shape and colour; no third thing).

    python3 apps/news/art/make_icon.py      # needs Pillow
"""
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "icon.png")
SIDE, K = 232, 4                      # the shelf's icon size, drawn 4x and reduced
BG, RIM, INK, AMBER = (28, 26, 24), (88, 80, 68), (240, 234, 220), (214, 160, 90)


def main():
    s = SIDE * K
    im = Image.new("RGB", (s, s), (0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, s - 1, s - 1), fill=BG)
    w = 3 * K
    d.ellipse((7 * K, 7 * K, s - 7 * K, s - 7 * K), outline=RIM, width=w)
    # the page: a rounded sheet, its fold a narrower column at the left
    x0, y0, x1, y1 = 62 * K, 66 * K, 172 * K, 166 * K
    d.rounded_rectangle((44 * K, 92 * K, 90 * K, y1), radius=9 * K, outline=INK, width=8 * K)
    d.rounded_rectangle((x0, y0, x1, y1), radius=9 * K, fill=BG, outline=INK, width=8 * K)
    # the headline, then two lines of story
    d.rounded_rectangle((80 * K, 84 * K, 154 * K, 100 * K), radius=4 * K, fill=AMBER)
    for y in (116, 136):
        d.rounded_rectangle((80 * K, y * K, 154 * K, (y + 7) * K), radius=3 * K, fill=INK)
    im.resize((SIDE, SIDE), Image.LANCZOS).save(OUT, optimize=True)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
