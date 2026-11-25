#!/usr/bin/env python3
"""The orb's drawn cards (app-platform-plan §61) in Orb Studio's dark paper-and-ink language
(owner, 2026-11-19, after the Clock Bench mock-up): a flat warm-charcoal ground, two hairline
rings for a border, every glyph one ink line weight inside the same envelope, and one brass
accent. The firmware carries Settings, Back and Phone; every app ships its own icon in its
.orbapp (orb.icon). The polished-metal set is kept in draw_metal.py.

tools/ui_icons/draw.py OUTDIR -> OUTDIR/settings.png, back.png, phone.png, and the app icons
    hsb, clock, flights, weather, radar, pomodoro (.png, 466 px)

Run through tools/ui_icons/make.py, which writes the firmware arrays and the app icons.
Deterministic: fixed supersampling, Pillow's BOX filter, no noise."""
import math
import sys

import numpy as np
from PIL import Image

N, SS = 466, 3
M = N * SS
yy, xx = np.mgrid[0:M, 0:M].astype(np.float32)
c = (M - 1) / 2.0
X = (xx - c) / (M / 2.0)
Y = (yy - c) / (M / 2.0)
R = np.sqrt(X * X + Y * Y)
TH = np.arctan2(Y, X)
AA = 1.2 / (M / 2.0)


def hexc(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], np.float32)


GROUND, GROUND_2 = hexc("#1e1a15"), hexc("#141210")
LINE, LINE_2 = hexc("#332c22"), hexc("#453c2f")
INK, INK_2, INK_3 = hexc("#f2ede3"), hexc("#c4baa8"), hexc("#a39683")
ACCENT = hexc("#cba36a")      # the Studio's dark-theme accent (brass)
STROKE = 0.068            # the ink line, in dial radii: ~16 px on the 466 glass, ~8 px at 232
THIN = 0.052              # the floor for every other line: ~6 px at 232, ~3 px on a 110 px side
                          # disc — the carousel nearest-samples 232 -> 110 (2.1 source px a step),
                          # so a line under ~5 px at 232 breaks into dashes there (owner,
                          # 2026-11-20: the first set's hairlines drew badly off the centre)
ENVELOPE = 0.60           # every glyph inside this radius


def cov(d):
    return np.clip(d / AA + 0.5, 0, 1).astype(np.float32)


def stroke(d, w=STROKE):
    """Coverage of a line of width w along the zero set of a signed distance d."""
    return cov(w / 2 - np.abs(d))


def paint(img, mask, colour):
    return img * (1 - mask)[..., None] + np.asarray(colour, np.float32) * mask[..., None]


def rbox(x, y, hw, hh, r):
    qx, qy = np.abs(x) - (hw - r), np.abs(y) - (hh - r)
    return -(np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r)


def rot(x, y, deg):
    a = math.radians(deg)
    return x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a)


def seg(x, y, ax, ay, bx, by):
    """Distance to a segment (unsigned)."""
    px, py, dx, dy = x - ax, y - ay, bx - ax, by - ay
    t = np.clip((px * dx + py * dy) / (dx * dx + dy * dy), 0, 1)
    return np.hypot(px - t * dx, py - t * dy)


def card():
    """The dial every card shares: a flat warm ground with the faintest lift to the centre and
    one ring at the rim, like a card's border in the Studio — one, and wide enough to stay a
    ring on a side disc."""
    img = GROUND_2 + (GROUND - GROUND_2) * np.clip(1 - R, 0, 1)[..., None] ** 0.6
    img = paint(img, stroke(R - 0.935, 0.03), LINE_2)
    return img.astype(np.float32)


def save(img, path):
    img = np.clip(img * cov(1.0 - R)[..., None], 0, 1)
    Image.fromarray((img * 255 + 0.5).astype(np.uint8), "RGB").resize((N, N), Image.BOX).save(path)


def settings(out):
    img = card()
    r_root, r_tip = 0.43, ENVELOPE - STROKE / 2
    d = r_root - R                                                  # the gear, as a true distance:
    for k in range(8):                                              # the hub and eight teeth, so the
        u, v = rot(X, Y, k * 45 + 22.5)                             # line holds its weight round every
        d = np.maximum(d, rbox(u - (r_root + r_tip) / 2, v, (r_tip - r_root) / 2 + 0.04, 0.085, 0.03))
    img = paint(img, stroke(d), INK)
    img = paint(img, stroke(R - 0.20), INK)                         # the bore
    img = paint(img, cov(0.085 - R), ACCENT)                        # the jewel, the one accent
    save(img, out + "/settings.png")


def back(out):
    img = card()
    global X, Y, R, TH
    X0, Y0, R0, TH0 = X, Y, R, TH
    X = X0 + -0.065                                                  # centre the glyph: the head hangs left
    R, TH = np.sqrt(X * X + Y * Y), np.arctan2(Y, X)
    rc = 0.36
    a = np.mod(TH, 2 * math.pi)
    start, end = math.radians(180), math.radians(405)
    aa = np.where(a < math.radians(90), a + 2 * math.pi, a)
    on = (aa >= start) & (aa <= end)
    arc = np.where(on, stroke(R - rc), 0)                            # the same line as every card
    ex, ey = rc * math.cos(end), rc * math.sin(end)
    arc = np.maximum(arc, cov(STROKE / 2 - np.hypot(X - ex, Y - ey)))
    hx, hy = rc * math.cos(start), rc * math.sin(start)              # the arc's left end
    tipy = hy + 0.13                                                 # the arc runs on, down, into the head
    arc = np.maximum(arc, stroke(seg(X, Y, hx, hy, hx, tipy)))
    img = paint(img, arc, INK)
    L = 0.13                                                         # the head: a chevron on the tip
    head = np.maximum(stroke(seg(X, Y, hx, tipy, hx - L, tipy - L)),
                      stroke(seg(X, Y, hx, tipy, hx + L, tipy - L)))
    head = np.maximum(head, cov(STROKE / 2 - np.hypot(X - hx, Y - tipy)))
    img = paint(img, head, ACCENT)
    X, Y, R, TH = X0, Y0, R0, TH0
    save(img, out + "/back.png")


def phone(out):
    img = card()
    hw, hh = 0.30, ENVELOPE * 0.86
    body = rbox(X, Y, hw, hh, 0.09)
    img = paint(img, stroke(body), INK)
    img = paint(img, cov(0.032 - np.hypot(X, Y - (hh - 0.075))), INK_2)        # the home dot; no inner
    def finder(cx, cy, s):                                                       # screen line, so the code
        d = np.maximum(np.abs(X - cx), np.abs(Y - cy))                           # has the room to read
        return np.maximum(stroke(d - s * 0.8, s * 0.34), cov(s * 0.30 - d))
    q, oy = 0.10, -0.04
    f = np.maximum(np.maximum(finder(-0.12, oy - 0.14, q), finder(0.12, oy - 0.14, q)), finder(-0.12, oy + 0.10, q))
    for dx, dy in ((0.06, 0.05), (0.15, 0.10), (0.08, 0.16)):
        f = np.maximum(f, cov(0.032 - np.maximum(np.abs(X - dx), np.abs(Y - dy - oy))))
    img = paint(img, f, ACCENT)
    save(img, out + "/phone.png")


def hsv_rgb(h, s, v):
    i = np.floor(h * 6).astype(int) % 6
    f = h * 6 - np.floor(h * 6)
    p, q, t = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
    ch = [np.stack(x, -1) for x in ((v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q))]
    out = np.zeros(h.shape + (3,), np.float32)
    for k in range(6):
        out = np.where((i == k)[..., None], ch[k], out)
    return out


def hsb(out):
    img = card()
    hue = np.mod(-TH / (2 * math.pi) + 0.25, 1.0)
    r0, r1 = ENVELOPE - 0.16, ENVELOPE
    band = cov(np.minimum(R - r0, r1 - R))
    spec = hsv_rgb(hue, np.full_like(R, 0.62), np.full_like(R, 0.86))   # a print's spectrum, not a screen's
    img = paint(img, band, 0)
    img = img + spec * band[..., None]
    img = paint(img, stroke(R - 0.22), INK)                         # the face, as a plain ink circle
    img = paint(img, np.maximum(stroke(seg(X, Y, -0.08, 0, 0.08, 0), THIN),
                                stroke(seg(X, Y, 0, -0.08, 0, 0.08), THIN)), INK_2)
    sa = -(210 / 360 - 0.25) * 2 * math.pi
    sx, sy = (r0 + r1) / 2 * math.cos(sa), (r0 + r1) / 2 * math.sin(sa)
    ds = np.hypot(X - sx, Y - sy)
    img = paint(img, cov(0.10 - ds), GROUND)
    img = paint(img, stroke(ds - 0.10, THIN), INK)
    save(img, out + "/hsb.png")


def arcmask(a0, a1):
    """Angles from twelve, clockwise, in degrees: a mask of the wedge a0..a1."""
    a = np.mod(np.degrees(np.arctan2(X, -Y)), 360)
    return (a >= a0) & (a <= a1) if a1 >= a0 else (a >= a0) | (a <= a1)


def hand(ang_deg, length, w):
    a = math.radians(ang_deg)
    return stroke(seg(X, Y, 0, 0, length * math.sin(a), -length * math.cos(a)), w)


def clock(out):
    img = card()
    r = ENVELOPE
    img = paint(img, stroke(R - r), INK)                            # the case
    for k in range(12):                                             # twelve hour marks
        a = math.radians(k * 30)
        if k % 3 == 0:                                              # the quarters: a bar each
            x0, y0 = (r - 0.10) * math.sin(a), -(r - 0.10) * math.cos(a)
            x1, y1 = (r - 0.20) * math.sin(a), -(r - 0.20) * math.cos(a)
            img = paint(img, stroke(seg(X, Y, x0, y0, x1, y1), THIN * 1.15), INK_2)
        else:                                                       # the hours between: a dot,
            px, py = (r - 0.12) * math.sin(a), -(r - 0.12) * math.cos(a)   # which no sampling breaks
            img = paint(img, cov(0.028 - np.hypot(X - px, Y - py)), INK_3)
    img = paint(img, hand((10 + 9 / 60) * 30, 0.26, STROKE * 1.1), INK)         # 10:09, the catalogue pose
    img = paint(img, hand(9 * 6, 0.40, STROKE * 0.9), INK)
    img = paint(img, np.maximum(hand(36 * 6, 0.42, THIN * 0.8),                 # the seconds at :36,
                                hand(36 * 6 + 180, 0.09, THIN * 0.8)), ACCENT)  # with its tail, the accent
    img = paint(img, cov(0.06 - R), ACCENT)
    save(img, out + "/clock.png")


def flights(out):
    img = card()
    u, v = rot(X / 1.22, Y / 1.22, 45)                               # the plane's frame: nose up, then turned
    u, v = u, v + 0.06                                               # to head up and to the right; 1.22x
    w = STROKE * 1.05
    body = stroke(seg(u, v, 0, -0.34, 0, 0.26), w)                    # the fuselage
    wings = np.maximum(stroke(seg(u, v, 0, -0.04, -0.34, 0.10), w), stroke(seg(u, v, 0, -0.04, 0.34, 0.10), w))
    tail = np.maximum(stroke(seg(u, v, 0, 0.24, -0.13, 0.33), w * 0.8), stroke(seg(u, v, 0, 0.24, 0.13, 0.33), w * 0.8))
    img = paint(img, np.maximum.reduce([body, wings, tail]), INK)
    for k in range(5):                                               # the trail behind it, in brass
        t = 0.40 + k * 0.10
        tx, ty = -t * math.sin(math.radians(45)), t * math.cos(math.radians(45))
        tx, ty = tx - 0.012 * k * k, ty - 0.012 * k * k * 0.3
        img = paint(img, cov((0.042 - 0.004 * k) - np.hypot(X - tx, Y - ty)), ACCENT)
    save(img, out + "/flights.png")


def weather(out):
    img = card()
    sx, sy, sr = 0.14, -0.16, 0.20                                    # the sun, behind the cloud
    img = paint(img, cov(sr - np.hypot(X - sx, Y - sy)), ACCENT)
    for k in range(8):
        a = math.radians(k * 45)
        img = paint(img, stroke(seg(X, Y, sx + (sr + 0.08) * math.cos(a), sy + (sr + 0.08) * math.sin(a),
                                    sx + (sr + 0.16) * math.cos(a), sy + (sr + 0.16) * math.sin(a)),
                                THIN), ACCENT)
    cloud = np.maximum.reduce([0.16 - np.hypot(X + 0.10, Y - 0.10), 0.13 - np.hypot(X - 0.10, Y - 0.14),
                               0.11 - np.hypot(X + 0.28, Y - 0.18),
                               np.minimum(np.minimum(0.29 - Y, Y - 0.12), np.minimum(X + 0.39, 0.25 - X))])
    img = paint(img, cov(cloud + STROKE / 2), GROUND)                # the cloud covers the sun
    img = paint(img, stroke(cloud), INK)
    save(img, out + "/weather.png")


def radar(out):
    img = card()
    r = ENVELOPE
    img = paint(img, stroke(R - r), INK)                             # the scope
    img = paint(img, stroke(R - r * 0.5, THIN), INK_3)               # one range ring: no hairlines
    wedge = arcmask(20, 60) & (R < r)                                 # the sweep, fading behind its line
    a = np.mod(np.degrees(np.arctan2(X, -Y)), 360)
    fade = np.clip((a - 20) / 40, 0, 1) * 0.30
    img = img + (np.asarray(INK, np.float32) * (fade * wedge)[..., None])
    img = paint(img, hand(60, r, STROKE * 0.85), INK)
    img = paint(img, cov(0.05 - R), INK)
    for bx, by, br in ((0.25, -0.19, 0.075), (0.34, -0.06, 0.05), (0.15, -0.33, 0.045)):  # a storm cell
        img = paint(img, cov(br - np.hypot(X - bx, Y - by)), ACCENT)
    save(img, out + "/radar.png")


def pomodoro(out):
    img = card()
    r = ENVELOPE
    img = paint(img, stroke(R - r, THIN), LINE_2 * 0.4 + INK_3 * 0.6)     # the hour's track
    img = paint(img, stroke(R - r, STROKE * 1.15) * arcmask(0, 150), ACCENT)   # time left, in brass
    tom = 0.33 - np.hypot(X / 1.12, (Y - 0.07) * (1 + 0.12 * (Y < 0.07)))  # the tomato: wide, a little flat on top
    img = paint(img, stroke(tom), INK)
    top = 0.07 - 0.33 / 1.12                                          # where the outline crowns
    cx, cy = 0.0, top                                                 # its calyx: a solid five-point star
    ang = np.arctan2(X - cx, -(Y - cy))                               # on the crown, cut out of the outline
    rr = np.hypot(X - cx, Y - cy)                                     # by a ground-coloured halo, so a side
    k = np.abs(((ang / (2 * math.pi) * 5 + 0.5) % 1.0) - 0.5) * 2     # disc keeps it a shape of its own
    star = (0.055 + (0.155 - 0.055) * (1 - k) ** 1.6) - rr
    img = paint(img, cov(star + 0.035), GROUND)
    img = paint(img, cov(star), INK)
    img = paint(img, stroke(seg(X, Y, 0, top - 0.04, 0.045, top - 0.17), STROKE * 0.8), INK)  # the stem
    save(img, out + "/pomodoro.png")


def link(out):
    """Link to account: two chain links on a diagonal in ink, the clasp where they meet in brass."""
    img = card()

    def ring(cx, cy):
        u, v = rot(X - cx, Y - cy, -45)
        return rbox(u, v, 0.27, 0.135, 0.135)

    img = paint(img, stroke(ring(-0.15, 0.15)), INK)
    img = paint(img, stroke(ring(0.15, -0.15)), INK)
    img = paint(img, stroke(seg(X, Y, -0.09, 0.09, 0.09, -0.09)), ACCENT)
    save(img, out + "/link.png")


def studio(out):
    """Studio Mode: a four-point spark (an astroid, sides curved in) in ink with a brass core."""
    img = card()
    a = ENVELOPE - STROKE / 2
    k = 2.0 / 3.0
    astroid = (np.abs(X) ** k + np.abs(Y) ** k) ** 1.5 - a
    img = paint(img, stroke(astroid * 0.36), INK)
    img = paint(img, cov(0.085 - R), ACCENT)
    save(img, out + "/studio.png")


if __name__ == "__main__":
    out = sys.argv[1]
    for f in (settings, back, phone, link, studio, hsb, clock, flights, weather, radar, pomodoro):
        f(out)
