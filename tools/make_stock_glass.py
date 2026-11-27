#!/usr/bin/env python3
"""The stock glass overlays (v1.9.5, owner 2026-11-27: "add the zion specific ones as stock asset
that can be selected"): Orb Studio's own glass photos, as the runtime `stock@1` ships them to every
editor, on the site and in Orb Manager.

    python3 tools/make_stock_glass.py --src glare=<png> --src cracked-1=<png> --src cracked-2=<png>
    python3 tools/make_stock_glass.py --check

The photos are Orb Studio's (Zion's): its default theme's glare (app/public/assets/glare-default.png)
and the two cracked-glass photos his own themes wear. They are not in this repository as sources:
`--src` names each file where the migration keeps it, and the run writes the stock form of each
under tools/orb-manager/web/runtime/stock@1/glass/<id>.png with stock@1/glass.json beside them.
`--check` (no sources) holds the committed files to glass.json: every listed file present, its
sha-256, size and pixel digest as recorded, no file unlisted, and every picture already in its
stock form.

The stock form is the photo with every texel the clock editor would drop (alpha 1..5, its
INVISIBLE_ALPHA, watch-engine.js) dropped here instead, and the colour under alpha 0 zeroed, so the
editor keeps the bytes exactly as they arrive (assetLoad re-encodes a picture only when it finds
such texels) and a design that wears one names the same sha-256 the site's stock row holds. A photo
with nothing to drop is kept byte for byte.

`pixels` is the sha-256 of the stock form's RGBA texels (row by row, 8 bits a channel): the
site's registration (orb-os-net scripts/orb-studio-stock.ts, kind glass) and its importer decode an
Orb Studio photo, drop the same texels and compare this digest, which names the picture without
naming Orb Studio's own asset id.
"""
import argparse, hashlib, io, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'tools', 'orb-manager', 'web', 'runtime', 'stock@1')
INVISIBLE_ALPHA = 6           # watch-engine.js INVISIBLE_ALPHA: one rule for "no ink"
MAX_SIDE = 1024               # a design's pictures (ruling 35)
MAX_BYTES = 1500000           # watch-engine.js MAX_ASSET_BYTES: what one picture of a design may be
ID_RE = re.compile(r'^[a-z][a-z0-9-]{0,23}$')

# What a fresh pick of each starts at: Orb Studio's own reset values (studio.tsx, the Glass sheen
# card: Strength 0.74, Size 1.14), and the blend its hint asks for -- a photo of light on black is
# taken as light, a picture with its own transparency as it is.
DEFAULTS = {'opacity': 0.74, 'scale': 1.14}


def stock_form(src_bytes):
    """(png bytes, w, h, rgba texels) of the stock form of one PNG."""
    from PIL import Image
    im = Image.open(io.BytesIO(src_bytes))
    if im.format != 'PNG':
        raise ValueError('not a PNG')
    w, h = im.size
    if w > MAX_SIDE or h > MAX_SIDE:
        raise ValueError('%d x %d is past the %d a side a design picture may be' % (w, h, MAX_SIDE))
    plain = im.mode == 'RGBA' and im.info.get('transparency') is None
    px = bytearray(im.convert('RGBA').tobytes())
    changed = not plain
    for i in range(3, len(px), 4):
        a = px[i]
        if a < INVISIBLE_ALPHA and (a or px[i - 1] or px[i - 2] or px[i - 3]):
            px[i] = px[i - 1] = px[i - 2] = px[i - 3] = 0
            changed = True
    if not changed:
        return src_bytes, w, h, bytes(px)
    out = io.BytesIO()
    Image.frombytes('RGBA', (w, h), bytes(px)).save(out, 'PNG', compress_level=9)
    return out.getvalue(), w, h, bytes(px)


def entry(gid, png, w, h, px):
    opaque = all(px[i] == 255 for i in range(3, len(px), 4))
    return {'id': gid, 'file': 'glass/%s.png' % gid, 'bytes': len(png), 'sha256': hashlib.sha256(png).hexdigest(),
            'pixels': hashlib.sha256(px).hexdigest(), 'w': w, 'h': h,
            'mode': 'light' if opaque else 'asis', 'opacity': DEFAULTS['opacity'], 'scale': DEFAULTS['scale']}


def write(srcs):
    os.makedirs(os.path.join(OUT, 'glass'), exist_ok=True)
    items = []
    for gid, path in srcs:
        png, w, h, px = stock_form(open(path, 'rb').read())
        if len(png) > MAX_BYTES:
            raise SystemExit('%s: the stock form is %d B, past the %d B one picture of a design may be' % (gid, len(png), MAX_BYTES))
        open(os.path.join(OUT, 'glass', gid + '.png'), 'wb').write(png)
        items.append(entry(gid, png, w, h, px))
        print('%-10s %4d x %-4d %8d B  %s' % (gid, w, h, len(png), items[-1]['sha256'][:12]))
    keep = {e['file'] for e in items}
    for n in sorted(os.listdir(os.path.join(OUT, 'glass'))):
        if 'glass/' + n not in keep:
            os.remove(os.path.join(OUT, 'glass', n))
    doc = {'format': 1, 'note': 'written by tools/make_stock_glass.py; do not edit', 'glass': items}
    open(os.path.join(OUT, 'glass.json'), 'w').write(json.dumps(doc, indent=1) + '\n')


def check():
    bad = []
    doc = json.load(open(os.path.join(OUT, 'glass.json')))
    if doc.get('format') != 1 or not isinstance(doc.get('glass'), list) or not doc['glass']:
        raise SystemExit('FAIL glass.json: not format 1 with a list of glass')
    seen = set()
    for e in doc['glass']:
        gid = e.get('id', '')
        if not ID_RE.match(str(gid)) or gid in seen:
            bad.append('%r: not an id, or listed twice' % gid)
            continue
        seen.add(gid)
        p = os.path.join(OUT, 'glass', gid + '.png')
        if e.get('file') != 'glass/%s.png' % gid or not os.path.isfile(p):
            bad.append('%s: its file is not glass/%s.png' % (gid, gid))
            continue
        b = open(p, 'rb').read()
        png, w, h, px = stock_form(b)
        want = entry(gid, png, w, h, px)
        if png != b:
            bad.append('%s: the file is not in its stock form (texels the editor would drop)' % gid)
        for k in ('bytes', 'sha256', 'pixels', 'w', 'h', 'mode'):
            if e.get(k) != want[k]:
                bad.append('%s: %s is %r, the file says %r' % (gid, k, e.get(k), want[k]))
        if not (0 < float(e.get('opacity', 0)) <= 1 and 0.5 <= float(e.get('scale', 0)) <= 2.5):
            bad.append('%s: its opacity or scale is outside the overlay sliders' % gid)
        if len(b) > MAX_BYTES:
            bad.append('%s: %d B, past %d' % (gid, len(b), MAX_BYTES))
    for n in sorted(os.listdir(os.path.join(OUT, 'glass'))):
        if n[:-4] not in seen:
            bad.append('glass/%s: a file glass.json does not list' % n)
    for b in bad:
        print('FAIL ' + b)
    print('stock glass: %d overlays, %s' % (len(seen), 'FAILED' if bad else 'ok'))
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--src', action='append', default=[], help='<id>=<png>, in the order the picker lists them')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    if a.check:
        sys.exit(check())
    srcs = []
    for s in a.src:
        gid, _, path = s.partition('=')
        if not ID_RE.match(gid) or not path:
            ap.error('--src wants <id>=<png>, the id lower-case letters, digits and dashes')
        srcs.append((gid, path))
    if not srcs:
        ap.error('name the photos with --src, or --check the committed ones')
    write(srcs)
    sys.exit(check())


if __name__ == '__main__':
    main()
