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
STROKE = 0.034            # the ink line, in dial radii: ~8 px on the 466 glass, ~4 px at 232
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
    two hairline rings at the rim, like a card's border in the Studio."""
    img = GROUND_2 + (GROUND - GROUND_2) * np.clip(1 - R, 0, 1)[..., None] ** 0.6
    img = paint(img, stroke(R - 0.955, 0.012), LINE_2)
    img = paint(img, stroke(R - 0.915, 0.006), LINE)
    return img.astype(np.float32)


def save(img, path):
    img = np.clip(img * cov(1.0 - R)[..., None], 0, 1)
    Image.fromarray((img * 255 + 0.5).astype(np.uint8), "RGB").resize((N, N), Image.BOX).save(path)


def settings(out):
    img = card()
    teeth, r_root, r_tip = 10, 0.43, ENVELOPE
    f = (TH / (2 * math.pi) * teeth) % 1.0
    t = np.clip(np.minimum((f - 0.08) / 0.12, (0.62 - f) / 0.12), 0, 1)
    prof = t * t * (3 - 2 * t)
    d = (r_root + (r_tip - r_root) * prof) - R                     # the gear's outline
    img = paint(img, stroke(d), INK)
    img = paint(img, stroke(R - 0.22), INK)                         # the bore
    img = paint(img, cov(0.075 - R), ACCENT)                        # the jewel, the one accent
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
    img = paint(img, stroke(rbox(X, Y + 0.02, hw - 0.065, hh - 0.11, 0.03), STROKE * 0.5), INK_3)
    img = paint(img, cov(0.022 - np.hypot(X, Y - (hh - 0.055))), INK_2)
    def finder(cx, cy, s):
        d = np.maximum(np.abs(X - cx), np.abs(Y - cy))
        return np.maximum(stroke(d - s * 0.8, s * 0.32), cov(s * 0.32 - d))
    q, oy = 0.085, -0.05
    f = np.maximum(np.maximum(finder(-0.11, oy - 0.13, q), finder(0.11, oy - 0.13, q)), finder(-0.11, oy + 0.09, q))
    for dx, dy in ((0.07, 0.05), (0.13, 0.09), (0.09, 0.14), (0.15, 0.17)):
        f = np.maximum(f, cov(0.022 - np.maximum(np.abs(X - dx), np.abs(Y - dy - oy))))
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
    r0, r1 = ENVELOPE - 0.13, ENVELOPE
    band = cov(np.minimum(R - r0, r1 - R))
    spec = hsv_rgb(hue, np.full_like(R, 0.62), np.full_like(R, 0.86))   # a print's spectrum, not a screen's
    img = paint(img, band, 0)
    img = img + spec * band[..., None]
    img = paint(img, stroke(R - r1, STROKE * 0.5), INK)
    img = paint(img, stroke(R - r0, STROKE * 0.5), INK)
    img = paint(img, stroke(R - 0.24), INK)                         # the face, as a plain ink circle
    img = paint(img, np.maximum(stroke(seg(X, Y, -0.09, 0, 0.09, 0), STROKE * 0.6),
                                stroke(seg(X, Y, 0, -0.09, 0, 0.09), STROKE * 0.6)), INK_2)
    sa = -(210 / 360 - 0.25) * 2 * math.pi
    sx, sy = (r0 + r1) / 2 * math.cos(sa), (r0 + r1) / 2 * math.sin(sa)
    ds = np.hypot(X - sx, Y - sy)
    img = paint(img, cov(0.085 - ds), GROUND)
    img = paint(img, stroke(ds - 0.085, STROKE * 0.8), INK)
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
        ln = 0.10 if k % 3 == 0 else 0.055
        x0, y0 = (r - 0.07) * math.sin(a), -(r - 0.07) * math.cos(a)
        x1, y1 = (r - 0.07 - ln) * math.sin(a), -(r - 0.07 - ln) * math.cos(a)
        img = paint(img, stroke(seg(X, Y, x0, y0, x1, y1), STROKE * (0.8 if k % 3 == 0 else 0.5)), INK_2)
    img = paint(img, hand((10 + 9 / 60) * 30, 0.27, STROKE * 1.25), INK)        # 10:09, the catalogue pose
    img = paint(img, hand(9 * 6, 0.43, STROKE), INK)
    img = paint(img, np.maximum(hand(36 * 6, 0.47, STROKE * 0.45),              # the seconds at :36,
                                hand(36 * 6 + 180, 0.10, STROKE * 0.45)), ACCENT)  # with its tail, the accent
    img = paint(img, cov(0.04 - R), ACCENT)
    save(img, out + "/clock.png")


def flights(out):
    img = card()
    u, v = rot(X / 1.22, Y / 1.22, 45)                               # the plane's frame: nose up, then turned
    u, v = u, v + 0.06                                               # to head up and to the right; 1.22x
    w = STROKE * 1.5
    body = stroke(seg(u, v, 0, -0.34, 0, 0.26), w)                    # the fuselage
    wings = np.maximum(stroke(seg(u, v, 0, -0.04, -0.34, 0.10), w), stroke(seg(u, v, 0, -0.04, 0.34, 0.10), w))
    tail = np.maximum(stroke(seg(u, v, 0, 0.24, -0.13, 0.33), w * 0.8), stroke(seg(u, v, 0, 0.24, 0.13, 0.33), w * 0.8))
    img = paint(img, np.maximum.reduce([body, wings, tail]), INK)
    for k in range(5):                                               # the trail behind it, in brass
        t = 0.40 + k * 0.10
        tx, ty = -t * math.sin(math.radians(45)), t * math.cos(math.radians(45))
        tx, ty = tx - 0.012 * k * k, ty - 0.012 * k * k * 0.3
        img = paint(img, cov((0.032 - 0.004 * k) - np.hypot(X - tx, Y - ty)), ACCENT)
    save(img, out + "/flights.png")


def weather(out):
    img = card()
    sx, sy, sr = 0.14, -0.16, 0.20                                    # the sun, behind the cloud
    img = paint(img, cov(sr - np.hypot(X - sx, Y - sy)), ACCENT)
    for k in range(8):
        a = math.radians(k * 45)
        img = paint(img, stroke(seg(X, Y, sx + (sr + 0.06) * math.cos(a), sy + (sr + 0.06) * math.sin(a),
                                    sx + (sr + 0.13) * math.cos(a), sy + (sr + 0.13) * math.sin(a)),
                                STROKE * 0.7), ACCENT)
    cloud = np.maximum.reduce([0.16 - np.hypot(X + 0.10, Y - 0.10), 0.13 - np.hypot(X - 0.10, Y - 0.14),
                               0.11 - np.hypot(X + 0.28, Y - 0.18),
                               np.minimum(np.minimum(0.29 - Y, Y - 0.12), np.minimum(X + 0.39, 0.25 - X))])
    img = paint(img, cov(cloud + STROKE / 2), GROUND)                # the cloud covers the sun
    img = paint(img, stroke(cloud), INK)
    save(img, out + "/weather.png")


def radar(out):
    img = card()
    r = ENVELOPE
    for k, rr in enumerate((r, r * 0.66, r * 0.33)):                 # range rings
        img = paint(img, stroke(R - rr, STROKE * (1.0 if k == 0 else 0.5)), INK if k == 0 else INK_3)
    img = paint(img, np.maximum(stroke(seg(X, Y, -r, 0, r, 0), STROKE * 0.4),
                                stroke(seg(X, Y, 0, -r, 0, r), STROKE * 0.4)), INK_3)
    wedge = arcmask(20, 60) & (R < r)                                 # the sweep, fading behind its line
    a = np.mod(np.degrees(np.arctan2(X, -Y)), 360)
    fade = np.clip((a - 20) / 40, 0, 1) * 0.22
    img = img + (np.asarray(INK, np.float32) * (fade * wedge)[..., None])
    img = paint(img, hand(60, r, STROKE * 0.8), INK)
    for bx, by, br in ((0.24, -0.20, 0.06), (0.32, -0.08, 0.04), (0.17, -0.32, 0.035)):   # a storm cell
        img = paint(img, cov(br - np.hypot(X - bx, Y - by)), ACCENT)
    save(img, out + "/radar.png")


def pomodoro(out):
    img = card()
    r = ENVELOPE
    img = paint(img, stroke(R - r, STROKE * 0.5), INK_3)             # the hour's track
    img = paint(img, stroke(R - r, STROKE * 1.3) * arcmask(0, 150), ACCENT)   # time left, in brass
    tom = 0.37 - np.hypot(X / 1.12, (Y - 0.06) * (1 + 0.12 * (Y < 0.06)))  # the tomato: wide, a little flat on top
    img = paint(img, stroke(tom), INK)
    cy = -0.27                                                        # its calyx: a five-point star of leaves
    for k in range(5):
        a = math.radians(-90 + k * 72 + 36)
        img = paint(img, stroke(seg(X, Y, 0, cy, 0.22 * math.cos(a), cy + 0.12 * math.sin(a)), STROKE), INK)
    img = paint(img, stroke(seg(X, Y, 0, cy, 0.05, cy - 0.15), STROKE), INK)        # the stem
    save(img, out + "/pomodoro.png")


if __name__ == "__main__":
    out = sys.argv[1]
    for f in (settings, back, phone, hsb, clock, flights, weather, radar, pomodoro):
        f(out)
