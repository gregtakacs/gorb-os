#!/usr/bin/env python3
"""font-gap audit: does tools/orb-manager/web/runtime/vendor/fonts.css cover what the clock's
engine catalogue actually draws (watch-engine.js's FONTS table, at the weights FW and the
document.fonts.load() calls ask for)? Evidence and pre-flight for step 5 of v192-ed-chain.json.
The second mode reports what the bake's Google Fonts drive sheet asks the CDN for, so the two
lists can be compared. Run from the repo root:

  python3 docs/specs/v192-ed-font-audit.py --engine
  python3 docs/specs/v192-ed-font-audit.py <served-cdn-css>        (network evidence, optional)
"""
import re, sys, json, collections, urllib.request

# The weights and styles the clock's engine actually draws: FW (watch-engine.js:2524) is
# {bold: '700', regular: '500', italic: 'italic 600'}; the engine's own ctx.font lines use 600 and
# 700 (watch-engine.js:1772, :2530, :1346) and the editor's font preload asks for
# '700', '500', 'italic 600', '600' (clock-logic.js:1253, clock-host.js:190).
DRAWN = [('700', 'normal'), ('500', 'normal'), ('600', 'normal'), ('600', 'italic')]

VENDOR = 'tools/orb-manager/web/runtime/vendor/fonts.css'
DRIVE = 'apps/clock/editor/_selftest/bank3-drive.html'
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'

def faces(css):
    """[(family, weight_spec, style, subsets)] from an @font-face sheet."""
    out = []
    for blk in re.findall(r'@font-face\s*\{([^}]*)\}', css, re.S):
        fam = re.search(r"font-family:\s*'([^']+)'", blk)
        w = re.search(r'font-weight:\s*([^;]+)', blk)
        st = re.search(r'font-style:\s*([^;]+)', blk)
        ur = re.search(r'unicode-range:\s*([^;]+)', blk)
        if not fam:
            continue
        sub = 'latin'
        if ur:
            subs = re.findall(r'U\+([0-9A-F]+)', ur.group(1))
            sub = 'latin-ext' if subs and int(subs[0], 16) > 0 and int(subs[0], 16) < 0x250 and 'U+0000-00FF' not in ur.group(1) else 'latin'
        out.append((fam.group(1), (w.group(1).strip() if w else '400'), (st.group(1).strip() if st else 'normal'), sub))
    return out

def _covers(vendor_spec, asked):
    """A vendor `font-weight` of '400 900' is a variable range and covers the 600 we ask for;
    a bare '700' covers only 700 (the browser would synthesise a heavier or lighter cut)."""
    parts = vendor_spec.replace('..', ' ').split()
    if len(parts) == 2:
        return int(parts[0]) <= int(asked) <= int(parts[1])
    try:
        return int(parts[0]) == int(asked)
    except ValueError:
        return False


vendor = faces(open(VENDOR, encoding='utf8').read())
# the vendor's latin subset only (that is what the dial draws)
vset = collections.defaultdict(set)
for fam, w, st, sub in vendor:
    vset[fam].add((w, st))

if '--engine' in sys.argv:
    """Every face the engine can draw with, at every weight it draws with, against the vendor sheet."""
    eng = open('apps/clock/editor/watch-engine.js', encoding='utf8').read()
    table = eng[eng.index('const FONTS = {'):eng.index('const FONT_NAME')]
    fams = sorted({m for m in re.findall(r'"([^"]+)",', table)})
    out = {}
    for f in fams:
        if f not in vset:
            out[f] = ['not in the vendored sheet at all']
            continue
        miss = ['%s/%s' % (w, st) for (w, st) in DRAWN
                if not any(st == hst and _covers(hw, w) for hw, hst in vset[f])]
        if miss:
            out[f] = miss
    print(json.dumps({'engine_faces': len(fams), 'weights_drawn': [list(x) for x in DRAWN],
                      'GAPS': out}, indent=1))
    sys.exit(1 if out else 0)

drive_html = open(DRIVE, encoding='utf8').read()
links = re.findall(r'href="(https://fonts\.googleapis\.com/css2\?[^"]+)"', drive_html)
want = collections.defaultdict(set)
axes = collections.defaultdict(set)   # family -> requested axis strings
for url in links:
    for spec in re.findall(r'family=([^&|]+)', url):
        name, axis = (spec.split(':', 1) + [''])[:2] if ':' in spec else (spec, '')
        name = name.replace('+', ' ')
        axes[name].add(axis)
        if not axis:
            want[name].add(('400', 'normal'))
            continue
        # css2 axis syntax: "<axis>[,<axis>]@<tuples>", tuple = "w" or "ital,w" or "w.A-B"
        keys, _, tuples = axis.partition('@')
        axes_names = keys.split(',')
        for tup in tuples.split(';'):
            vals = tup.split(',')
            if len(vals) == 2 and axes_names[0] == 'ital':      # ital,wght → 1,600
                ital, w = ('italic' if vals[0] == '1' else 'normal'), vals[1]
            else:
                ital, w = 'normal', vals[-1]
            if '..' in w:                                  # variable axis: 400..900
                lo, hi = w.split('..')
                want[name].add((lo, ital))
                want[name].add((hi, ital))
            else:
                want[name].add((w, ital))

# what the CDN actually served, for the same URLs (evidence: real weights on offer)
served = collections.defaultdict(set)
try:
    css = open(sys.argv[1], encoding='utf8').read() if len(sys.argv) > 1 else ''
except OSError:
    css = ''
for fam, w, st, sub in faces(css):
    served[fam].add((w, st))

def _covers(vendor_spec, asked):
    """A vendor `font-weight` of '400 900' is a variable range and covers the 600 we ask for;
    a bare '700' covers only 700 (the browser would synthesise a heavier or lighter cut)."""
    parts = vendor_spec.replace('..', ' ').split()
    if len(parts) == 2:
        return int(parts[0]) <= int(asked) <= int(parts[1])
    try:
        return int(parts[0]) == int(asked)
    except ValueError:
        return False


gaps = {}
for f in sorted(want):
    have = vset.get(f)
    if have is None:
        continue
    for (w, st) in sorted(want[f]):
        ok = any(st == hst and _covers(hw, w) for hw, hst in have)
        if not ok:
            gaps.setdefault(f, []).append('%s/%s' % (w, st))

cdn_urls = re.findall(r'url\((https://fonts\.gstatic\.com/[^)]+\.woff2)\)', css)
sample = []
for u in cdn_urls[:6]:
    try:
        req = urllib.request.Request(u, headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            body = r.read()
        sample.append({'bytes': len(body), 'family': re.search(r'/([a-z0-9-]+)-v\d+/', u).group(1)})
    except Exception as e:                        # the sample is evidence, not a requirement
        sample.append({'error': str(e)[:60], 'url': u[:60]})

print(json.dumps({
    'drive_sheet_links': len(links),
    'families_asked': len(want),
    'families_vendored': len(vset),
    'vendor_font_face_rules': len(vendor),
    'cdn_font_face_rules': len(served),
    'cdn_woff2_urls_pulled_by_one_bake': len(cdn_urls),
    'sampled_woff2_sizes': sample,
    'MISSING_FROM_VENDOR': sorted(f for f in want if f not in vset),
    'WEIGHT_OR_STYLE_GAPS': gaps,
    'VARIABLE_AXIS_FAMILIES': {f: sorted(axes[f]) for f in sorted(axes) if any('..' in a for a in axes[f])},
}, indent=1))
