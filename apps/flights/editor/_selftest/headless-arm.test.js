#!/usr/bin/env node
// The flights arm, schema 3 (docs/specs/f1-arms-design.md): the migration, the arm every
// schema-2 design drew (its SVG, against the list captured before F1), the hub, the tail's
// strength and the line's width, the picture's fit, pivot and cut, the frame-cost geometry and
// its grid rule, and the Arm step's every word from the words file. Node alone: what needs a
// canvas is bake_check.py's, in Chrome.
//
//   node headless-arm.test.js
//   ROOT=<a gorb-os tree> node headless-arm.test.js --capture <file>   (the before list: run once,
//                                       on the tree before F1, with this file's case list)
'use strict';
const path = require('path');
const fs = require('fs');
const crypto = require('crypto');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };

const HERE = __dirname;
const ROOT = process.env.ROOT || path.resolve(HERE, '..', '..', '..', '..');
const RT = path.join(ROOT, 'tools', 'orb-manager', 'web', 'runtime');
const ED = path.join(ROOT, 'apps', 'flights', 'editor');
const capture = process.argv[2] === '--capture' ? process.argv[3] : null;

global.window = globalThis;
global.React = { Fragment: Symbol('fragment'), createElement: (type, props, ...kids) => ({ type, props: props || {}, kids }),
  useRef: (v) => ({ current: v }), useLayoutEffect: () => {}, useEffect: () => {}, useState: (v) => [v, () => {}] };
// the page's order (editor.json): the lookup, the kit's words, the app's words, then the modules
require(path.join(RT, 'ui@1', 'words.js'));
require(path.join(RT, 'studio@1', 'words.en.js'));
global.GorbBake = require(path.join(RT, 'baker@1', 'orbtheme-baker.js'));
require(path.join(RT, 'theme@1', 'preview.js'));
require(path.join(RT, 'theme@1', 'measure.js'));
require(path.join(RT, 'studio@1', 'studio.js'));
require(path.join(RT, 'maps@1', 'orbmap.js'));
if (!capture) require(path.join(ED, 'flights-words.en.js'));
if (!capture) require(path.join(ED, 'flights-templates.en.js'));
if (!capture) require(path.join(ED, 'flights-depth.js'));
require(path.join(ED, 'flights-art.js'));
require(path.join(ED, 'flights-map.js'));
require(path.join(ED, 'flights-bake.js'));
const B = window.FlightsBake;
const clone = (o) => JSON.parse(JSON.stringify(o));
const sha = (s) => crypto.createHash('sha256').update(s).digest('hex');

/* ---- the cases: every start, the blank, each drawn kind three ways, the bake check's arm
 * variants, and a schema-1 design walked forward. Built with what the tree before F1 had. ---- */
const V1 = { name: 'Old brass', scope: { bg: 'brass', colour: '#161815', image: null, rings: 3, ringColour: '#C9A24E', ringOpacity: 0.45, home: '#E8C46A' },
  arm: { kind: 'wedge', trail: 45, colour: '#3DFF8E', lead: '#D8FFE8' },
  planes: { family: 'brass', form: 'types', size: 38, shapes: B.SHAPES.slice(), colour: false, bands: ['#888888', '#C0C0C0', '#FF5A3C', '#FFB23C', '#C8FF3C', '#39FF14', '#3CE0FF'], ground: 0.45, sel: '#E8C46A', em: '#FF2020' },
  words: { face: 'Cormorant Garamond', body: '#F2E6C8', accent: '#F8E7A8', accent2: '#B8892E', quiet: '#A8946A', warning: '#FF9A3C', card: { fill: '#161815', opacity: 0.88, edge: '#C9A24E' }, plaques: true } };
function cases() {
  const out = [];
  (B.STARTS || B.PRESETS).forEach((k) => out.push(['start:' + k, B.preset(k)]));
  out.push(['blank', B.preset('blank')]);
  ['wedge', 'line', 'needle', 'pointer', 'drafting', 'none'].forEach((k) => {
    const plain = B.preset('modern'); plain.arm = Object.assign(B.armOf(k, 8), { shadow: { on: false, opacity: 0.6, blur: 2.5 }, layer: 'under' });
    out.push(['kind:' + k, plain]);
    const tail = clone(plain); tail.arm.tail = 45; tail.arm.halo = 4; tail.arm.length = 0.6; tail.arm.layer = 'over';
    out.push(['kind:' + k + ':tail-halo-short', tail]);
    const sh = clone(plain); sh.arm.shadow = { on: true, opacity: 0.8, blur: 6 }; sh.arm.colour = '#123456'; sh.arm.lead = '#ABCDEF';
    out.push(['kind:' + k + ':shadow', sh]);
  });
  const w90 = B.preset('modern'); w90.arm = B.armOf('wedge', 30); w90.arm.tail = 90; w90.arm.halo = 10; out.push(['wedge-90-slow', w90]);
  const ps = B.preset('modern'); ps.arm = B.armOf('pointer', 12); ps.arm.length = 0.6; ps.arm.tail = 40; ps.arm.halo = 4; out.push(['pointer-short', ps]);
  out.push(['from-schema-1', B.upgrade1(clone(V1))]);
  const sb = B.preset('paper'); delete sb.arm.shadow; out.push(['saved-before-fields', B.complete(sb)]);
  const bo = B.preset('blank'); bo.arm.layer = 'over'; out.push(['blank-arm-over', bo]);
  return out;
}
// a design as schema 2 saved it: no arm field F1 added
const NEW_FIELDS = ['strength', 'width', 'picture', 'hub'];
const asSchema2 = (d) => { const x = clone(d); NEW_FIELDS.forEach((k) => delete x.arm[k]); return x; };

if (capture) {
  const list = {};
  cases().forEach(([name, d]) => { list[name] = sha(B.arm(d).svg); });
  fs.writeFileSync(capture, JSON.stringify({ note: 'sha256 of FlightsBake.arm(d).svg per headless-arm.test.js case, captured before F1', cases: list }, null, 1) + '\n');
  console.log('captured ' + Object.keys(list).length + ' arm SVGs to ' + capture);
  process.exit(0);
}

/* ---- the schema and the migration ---- */
ok(B.SCHEMA === 3, 'the design is schema 3', B.SCHEMA);
ok(JSON.parse(fs.readFileSync(path.join(ED, 'editor.json'), 'utf8')).schema === 3, "editor.json's schema is the bake's");
{
  const d2 = asSchema2(B.preset('brass')), d3 = B.upgrade2(d2);
  ok(d3.arm.strength === B.STRENGTH && d3.arm.width === B.LINE_W, 'the migration adds the tail strength and line width at their schema-2 numbers', d3.arm.strength + ' ' + d3.arm.width);
  ok(JSON.stringify(d3.arm.picture) === JSON.stringify(B.pictureOf()), 'the migration adds an empty picture', JSON.stringify(d3.arm.picture));
  ok(d3.arm.hub && d3.arm.hub.on === false && d3.arm.hub.colour === d2.arm.colour && d3.arm.hub.glowColour === d2.arm.colour, 'the migration adds a hub, off, in the arm colour', JSON.stringify(d3.arm.hub));
  const rest = (x) => { const y = clone(x); NEW_FIELDS.forEach((k) => delete y.arm[k]); return JSON.stringify(y); };
  ok(rest(d3) === rest(d2), 'the migration touches nothing else');
  ok(JSON.stringify(B.upgrade2(d3)) === JSON.stringify(d3), 'the migration is idempotent: a schema-3 design walks through as is');
  const set = clone(d3); set.arm.strength = 0.9; set.arm.hub.on = true; set.arm.picture.zoom = 2;
  ok(JSON.stringify(B.upgrade2(set)) === JSON.stringify(set), 'the migration keeps a schema-3 design’s own values');
  ok(JSON.stringify(d2) === JSON.stringify(asSchema2(B.preset('brass'))), 'the migration does not change the design it was handed');
  const v13 = B.upgrade2(B.upgrade1(clone(V1)));
  ok(v13.arm.kind === 'wedge' && v13.arm.tail === 45 && v13.arm.strength === B.STRENGTH && v13.arm.hub && v13.arm.picture, 'a schema-1 design walks to 3 through both steps', JSON.stringify(v13.arm).slice(0, 120));
  ok(B.upgrade2({ name: 'no arm' }).name === 'no arm', 'a design with no arm walks through without a throw');
  // the editor registers both steps with the migration runner's numbering
  require(path.join(ED, 'flights-editor.js'));
  const app = window.FlightsEditor.app;
  ok(app.schema === 3 && typeof app.migrate[1] === 'function' && typeof app.migrate[2] === 'function', 'the editor registers the steps from 1 and from 2');
  const o = app.migrate[2]({ design: asSchema2(B.preset('silver')) });
  ok(o.design.arm.hub && o.design.arm.picture && o.design.arm.width === 2, "the editor's step 2 is upgrade2");
}

/* ---- byte-identical: every schema-2 case draws the arm it drew before F1 ---- */
{
  const before = JSON.parse(fs.readFileSync(path.join(HERE, 'arm-svg-before.json'), 'utf8')).cases;
  const now = cases(), off = [], offMig = [];
  let n = 0;
  now.forEach(([name, d]) => {
    if (!(name in before)) { off.push(name + ': not in the before list'); return; }
    n++;
    if (sha(B.arm(d).svg) !== before[name]) off.push(name);
    if (sha(B.arm(B.upgrade2(asSchema2(d))).svg) !== before[name]) offMig.push(name);
  });
  ok(n === Object.keys(before).length && n >= 30, 'every case of the before list is drawn (' + n + ')', Object.keys(before).length);
  ok(!off.length, 'every start and variant draws its arm SVG byte for byte as before F1', off.join(', '));
  ok(!offMig.length, 'every one, saved as schema 2 and migrated, draws it byte for byte too', offMig.join(', '));
}

/* ---- the new numbers in the drawn arm ---- */
{
  const base = () => { const d = B.preset('modern'); d.arm = B.armOf('wedge', 8); d.arm.tail = 30; d.arm.halo = 0; return d; };
  const d0 = base(), s0 = B.arm(d0).svg;
  ok(/fill-opacity="0\.420"/.test(s0), 'the tail starts at 0.42 by default', (s0.match(/fill-opacity="[0-9.]+"/) || [''])[0]);
  const d1 = base(); d1.arm.strength = 0.8;
  ok(/fill-opacity="0\.800"/.test(B.arm(d1).svg), 'Tail strength sets the tail’s strength at the blade');
  d1.arm.strength = 7; ok(/fill-opacity="1\.000"/.test(B.arm(d1).svg), 'and is held to 1');
  const dw = base(); dw.arm.width = 6;
  const sw = B.arm(dw);
  ok(/stroke-width="6"/.test(sw.svg) && sw.size[0] >= B.arm(d0).size[0], 'Line width draws the lead line that wide, in a box that holds it');
  const dl = base(); dl.arm.length = 1.25; dl.arm.tail = 0;
  ok(/y2="-230"/.test(B.arm(dl).svg), 'Length 125% reaches the glass’s edge, 230 px', (B.arm(dl).svg.match(/y2="[-0-9]+"/) || [''])[0]);
  dl.arm.length = 3; ok(/y2="-230"/.test(B.arm(dl).svg), 'and no further');
  const dh = base(); dh.arm.hub = Object.assign(B.hubOf('#FFCC00'), { on: true, size: 9 });
  const sh = B.arm(dh);
  ok(/<circle cx="0" cy="0" r="9" fill="#FFCC00"\/>/.test(sh.svg) && !/hub-glow/.test(sh.svg), 'the hub is a cap of its size and colour on the pivot');
  ok(sh.svg.lastIndexOf('r="9"') > sh.svg.indexOf('stroke-width'), 'drawn over the blade');
  dh.arm.hub.glow = 6; dh.arm.hub.glowColour = '#00FFAA';
  const sg = B.arm(dh);
  ok(/radialGradient id="hub-glow"[^>]*r="15"/.test(sg.svg) && /stop-color="#00FFAA"/.test(sg.svg), 'its glow fades out 6 px past the cap in the glow colour');
  ok(-sg.pivot[0] <= -17 && sg.size[1] - sg.pivot[1] >= 17, 'and the box holds the glow round the pivot', sg.pivot + ' ' + sg.size);
  const dn = base(); dn.arm.kind = 'none'; dn.arm.hub.on = true;
  ok(!/circle/.test(B.arm(dn).svg), 'no hub on an arm that is not drawn');
  ok(B.ARMS.some((r) => r[0] === 'picture') && B.ARMS[B.ARMS.length - 1][0] === 'none', 'Your picture is a style, before None');
}

/* ---- the picture's fit, pivot, reach and cut ---- */
{
  ok(Math.abs(B.picScale(960, 960, { zoom: 1 }) - 466 / 960) < 1e-9, 'a 960 × 960 picture fits the 466 px glass');
  ok(B.picScale(100, 300, { zoom: 1 }) === 1, 'a small picture keeps its own pixels: never enlarged');
  ok(B.picScale(100, 300, { zoom: 2 }) === 2 && B.picScale(100, 300, { zoom: 9 }) === B.ZOOM_MAX && B.picScale(100, 300, { zoom: 0.01 }) === B.ZOOM_MIN, 'Size multiplies the fit, within 0.1..3');
  ok(B.picScale(1024, 512, null) === 466 / 1024, 'the fit is the longer side’s');
  const ff = B.pictureFit(B.preset('modern'));
  ok(Array.isArray(ff) && ff.length === 2 && typeof B.armPictureFit === 'function' && B.armPictureFit !== B.pictureFit, 'the frame picture’s fit and the arm picture’s are two functions, neither hiding the other', JSON.stringify(ff));
  const rgba = (w, h, f) => { const px = new Uint8ClampedArray(w * h * 4); for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const v = f(x, y); if (v) { const i = (y * w + x) * 4; px[i] = v[0]; px[i + 1] = v[1]; px[i + 2] = v[2]; px[i + 3] = v[3]; } } return px; };
  const sq = rgba(100, 96, (x, y) => (x > 60 && y < 30 ? [255, 255, 255, 255] : null));
  ok(JSON.stringify(B.autoPivot(sq, 100, 96)) === '[50,48]', 'a square picture turns about its centre, wherever its ink is', JSON.stringify(B.autoPivot(sq, 100, 96)));
  // a hand pointing up: a 4 px blade, a 30 px boss about (25, 200), a 10 px counterweight below
  const hand = rgba(50, 240, (x, y) => {
    if ((x - 25) ** 2 + (y - 200) ** 2 <= 15 * 15) return [200, 160, 80, 255];
    if (y < 200 && Math.abs(x - 25) <= 2) return [40, 60, 120, 255];
    if (y > 200 && y < 232 && Math.abs(x - 25) <= 5) return [40, 60, 120, 255];
    return null;
  });
  const hp = B.autoPivot(hand, 50, 240);
  ok(Math.abs(hp[0] - 25.5) <= 1 && Math.abs(hp[1] - 200.5) <= 1.5, 'a hand turns about its boss, the widest part across it', JSON.stringify(hp));
  const side = rgba(240, 50, (x, y) => ((x - 40) ** 2 + (y - 25) ** 2 <= 144 || (x > 40 && Math.abs(y - 25) <= 2) ? [255, 0, 0, 255] : null));
  const sp = B.autoPivot(side, 240, 50);
  ok(Math.abs(sp[0] - 40.5) <= 1.5 && Math.abs(sp[1] - 25.5) <= 1, 'a hand drawn lying down too', JSON.stringify(sp));
  ok(JSON.stringify(B.autoPivot(new Uint8ClampedArray(30 * 80 * 4), 30, 80)) === '[15,40]', 'a picture with no ink falls back to its centre');
  ok(Math.abs(B.reachOf(hand, 50, 240, [25.5, 200.5]) - 200) < 1.5, 'the reach is the farthest ink from the pivot', B.reachOf(hand, 50, 240, [25.5, 200.5]).toFixed(1));
  const wb = rgba(3, 1, (x) => [[255, 255, 255, 255], [240, 236, 238, 255], [20, 30, 40, 255]][x]);
  B.cutOut(wb, 'white');
  ok(wb[3] === 0 && wb[7] === 0 && wb[11] === 255, 'Cut out white keys a white and a near-white ground out and keeps the ink', [wb[3], wb[7], wb[11]].join(','));
  const ramp = rgba(1, 1, () => [200, 200, 200, 255]); B.cutOut(ramp, 'white');
  ok(ramp[3] > 0 && ramp[3] < 255, 'an edge between the two is ramped, not cut hard', ramp[3]);
  const bk = rgba(2, 1, (x) => [[0, 0, 0, 255], [255, 255, 255, 255]][x]); B.cutOut(bk, 'black');
  ok(bk[3] === 0 && bk[7] === 255, 'Cut out black keys black');
  const keep = rgba(1, 1, () => [255, 255, 255, 255]); B.cutOut(keep, 'none');
  ok(keep[3] === 255, 'Keep the background keys nothing');
}

/* ---- what a frame costs (f1-arms-design §6): estimate4's geometry and numbers ---- */
{
  const GB = GorbBake, E = GB.EST4;
  ok(GB.geom4 && ['inkStrips4', 'spans4', 'segNew4', 'segAdd4', 'segPieces4'].every((k) => typeof GB.geom4[k] === 'function'), "the baker hands out estimate4's row geometry");
  const solid = (w, h) => new Uint8Array(w * h).fill(255);
  const cost = (al, w, h, piv, per, smooth) => B.armCostOf(al, w, h, piv, per, B.SWEEP_FPS, smooth, GB);
  const none = cost(new Uint8Array(1), 1, 1, [0, 0], 8, true);
  ok(none.fps === B.SWEEP_FPS && none.ok && none.ms === +E.FIXED.toFixed(1), 'an arm with no ink costs the fixed frame and holds the arm’s rate', none.ms);
  const thin = cost(solid(4, 184), 4, 184, [2, 184], 8, false);
  ok(thin.fps === 20 && thin.ok, 'a 4 × 184 line, nearest, holds 20 fps', thin.ms + ' ms');
  const thinS = cost(solid(4, 184), 4, 184, [2, 184], 8, true);
  ok(Math.abs(thinS.plans[0].ms - (thin.plans[0].ms + E.AA * thin.plans[0].walk_kpx)) < 0.15, 'smoothing adds the bilinear term on what it walks', thin.plans[0].ms + ' -> ' + thinS.plans[0].ms);
  const big = cost(solid(466, 466), 466, 466, [233, 233], 8, true);
  ok(big.fps <= 4 && big.ms > 250, 'a dial-sized opaque picture prices at a few fps', big.fps + ' fps, ' + big.ms + ' ms');
  const p = big.plans.filter((x) => x.fps === big.fps)[0];
  ok(p && p.fits === (p.ms * (1 + E.SLOP) + E.MARGIN <= Math.floor(60 / p.fps) * E.SCAN), 'a rate holds when its frame x 1.15 + 20 ms fits its period (estimate4’s rule)');
  ok(thin.plans.every((x) => x.fps <= B.SWEEP_FPS) && thin.plans[0].fps === B.SWEEP_FPS, 'no rate past the arm’s own is offered');
  const at60 = cost(solid(4, 184), 4, 184, [2, 184], 60, false);
  ok(Math.abs(at60.plans[0].step_deg - 0.3) < 1e-6 && Math.abs(thin.plans[0].step_deg - 2.25) < 1e-6, 'the step is the arm’s own: 2.25° a frame for an 8 s turn at 20 fps, a seconds sweep’s 0.3° at 60 s');
  ok(at60.plans[0].restored_kpx < thin.plans[0].restored_kpx, 'a faster turn restores more each frame', at60.plans[0].restored_kpx + ' < ' + thin.plans[0].restored_kpx);
  const mid = cost(solid(100, 300), 100, 300, [50, 236], 8, true);
  ok(big.ms > mid.ms && mid.ms > thinS.ms, 'more ink costs more', [thinS.ms, mid.ms, big.ms].join(' < '));
  const ring = new Uint8Array(200 * 200);
  for (let y = 0; y < 200; y++) for (let x = 0; x < 200; x++) { const r = Math.hypot(x - 99.5, y - 99.5); if (r < 100 && r > 90) ring[y * 200 + x] = 255; }
  const rc = cost(ring, 200, 200, [100, 100], 8, true), disc = cost(solid(200, 200), 200, 200, [100, 100], 8, true);
  ok(rc.restored_kpx < disc.restored_kpx * 0.6, 'a ring’s hollow middle is not restored (the gap the firmware keeps)', rc.restored_kpx + ' vs ' + disc.restored_kpx);
}

/* ---- the Arm step: every word it draws is the flights words file's ---- */
{
  const S = window.OrbStudio;
  const K = S.fieldKit({ drafts: {}, refresh: () => {}, scope: () => 'arm' });
  const app = window.FlightsEditor.app;
  const getIn = (o, p) => p.split('.').reduce((v, k) => (v == null ? v : v[k]), o);
  const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
  const designs = ['wedge', 'line', 'needle', 'pointer', 'drafting', 'picture', 'none'].map((k) => {
    const d = B.preset('modern'); d.arm = Object.assign(B.armOf(k, 8), { shadow: { on: true, opacity: 0.6, blur: 2.5 }, layer: 'under', tail: 30 });
    d.arm.hub.on = true; d.arm.hub.glow = 4;
    if (k === 'picture') d.arm.picture.image = PNG;
    return [k, d];
  });
  const fit = { w: 100, h: 300, pivot: [50, 236], auto: true, scale: 1, reach: 230, ringZoom: 0.8 };
  const cost = { fps: 12, ms: 54.5, ok: true, restored_kpx: 19.8, walk_kpx: 18.2 };
  const strayText = [], strayKeys = [];
  let rows = 0, heads = 0, pivotRow = false, costRow = false;
  designs.forEach(([k, d]) => {
    const key = JSON.stringify(d.arm, (kk, v) => (kk === 'image' && typeof v === 'string' ? v.length + ':' + v.slice(-48) : v)) + '|' + d.scope.face;
    const ui = { armM: { key: key, fit: k === 'picture' ? fit : null, cost: k === 'none' ? null : cost } };
    const F = app.fields('arm', { d: d, K: K, upd: () => {}, set: () => {}, base: B.preset('modern'), say: () => {}, getIn: getIn, ui: ui, setUi: () => {} });
    F.forEach((f) => {
      rows++;
      if (f.isHead) heads++;
      if (f.isCanvas) pivotRow = true;
      if (f.key === 'flights.arm.cost') costRow = costRow || /12 fps/.test(f.valText);
      const said = (t, where) => {
        if (t == null || t === '' || t === ' ') return;
        const kk = S.words.keyOf(t);
        if (!/^flights\./.test(kk)) strayText.push(k + ' ' + where + ': ' + t);
      };
      said(f.label, 'label'); if (f.isNote) said(f.note, 'note');
      if ((f.isSelect || f.isChips || (f.opts && f.opts.length && !f.isColor))) f.opts.forEach((o) => {
        if (!/^[−+]15°$/.test(o.label)) said(o.label, 'option');
      });
      if (f.label && f.key && !/^flights\./.test(f.key)) strayKeys.push(f.key);
    });
  });
  ok(rows > 60 && heads >= 20, 'the Arm step draws its rows for every style', rows + ' rows, ' + heads + ' heads');
  ok(!strayText.length, 'every label, note and choice of the Arm step is a flights words entry', strayText.slice(0, 6).join(' | '));
  ok(!strayKeys.length, 'every row label carries its flights key', strayKeys.slice(0, 4).join(', '));
  ok(!S.words.missing().filter((x) => /^flights\./.test(x)).length, 'no flights key it asks for is missing from the file', S.words.missing().join(', '));
  ok(pivotRow, 'a picture arm offers the pivot thumbnail');
  // drawn as the page draws them (S.Fields folds each note into the row above as its hover
  // marker): no glyph stands alone where a font might not carry it, and no marker on a row
  // with no label (a lone mark under nothing reads as a stray character)
  const expand = (n) => {
    if (n == null || typeof n !== 'object') return n;
    if (Array.isArray(n)) return n.map(expand);
    if (typeof n.type === 'function') return expand(n.type(Object.assign({}, n.props, n.kids.length ? { children: n.kids.length === 1 ? n.kids[0] : n.kids } : {})));
    return { type: n.type, props: n.props, kids: [].concat(...n.kids.map((k) => (Array.isArray(k) ? k : [k]))).map(expand).filter((k) => k != null && k !== false) };
  };
  const lone = [], bare = [];
  designs.forEach(([k, d]) => {
    const key = JSON.stringify(d.arm, (kk, v) => (kk === 'image' && typeof v === 'string' ? v.length + ':' + v.slice(-48) : v)) + '|' + d.scope.face;
    const F = app.fields('arm', { d: d, K: K, upd: () => {}, set: () => {}, base: B.preset('modern'), say: () => {}, getIn: getIn,
      ui: { armM: { key: key, fit: k === 'picture' ? fit : null, cost: cost } }, setUi: () => {} });
    const walk = (n, inTip, rowLabel) => {
      if (n == null || n === false) return;
      if (typeof n !== 'object') {
        const t = String(n).trim();
        if (t && /^[^\p{L}\p{N}]$/u.test(t) && !inTip && !/^[−+×°·▾▸…]$/.test(t)) lone.push(k + ': ' + t);
        return;
      }
      const cls = String((n.props && n.props.className) || '');
      if (/\bst-row\b/.test(cls)) {
        const lab = (n.kids || []).filter((c) => c && c.type === 'label')[0];
        const text = (x) => (x == null ? '' : typeof x !== 'object' ? String(x) : (x.kids || []).filter((c) => !(c && c.props && /st-tip/.test(c.props.className || ''))).map(text).join(''));
        const tipped = lab && (lab.kids || []).some((c) => c && c.props && /st-tip/.test(c.props.className || ''));
        if (tipped && !text(lab).trim()) bare.push(k + ': a row ' + JSON.stringify(text(n).slice(0, 40)));
      }
      (n.kids || []).forEach((c) => walk(c, inTip || /\bst-tip\b/.test(cls), rowLabel));
    };
    walk(expand(S.Fields({ fields: F })), false);
  });
  ok(!lone.length, 'no glyph of the Arm step stands alone outside the drawn hover marker', lone.slice(0, 6).join(' | '));
  ok(!bare.length, 'no row of the Arm step carries a hover marker without a label of its own', bare.slice(0, 6).join(' | '));
  const css = fs.readFileSync(path.join(RT, 'studio@1', 'studio.css'), 'utf8');
  const tipRule = (css.match(/\.st-tip,\.st-row>label>span\.st-tip\{[^}]*\}/) || [''])[0];
  ok(/font-size:0/.test(tipRule) && /display:inline-block/.test(tipRule) && /\.st-tip::before\{content:'i'/.test(css),
    'the hover marker is drawn (its ⓘ set at size 0, an i in a ring), inline even inside a label: no font has to carry U+24D8', tipRule.slice(0, 80));
  ok(costRow, 'the arm’s price reads on the step: about 12 fps');
  // and the file holds no entry the code never asks for (a stale word is a lie in waiting)
  const src = fs.readFileSync(path.join(ED, 'flights-editor.js'), 'utf8');
  const unused = Object.keys(window.OrbData['words:flights@en']).filter((key) => {
    if (src.indexOf("'" + key + "'") >= 0) return false;
    const m = key.match(/^(flights\.arm\.(?:kind|cut))\.([a-z]+)$/);
    return !(m && src.indexOf("'" + m[1] + ".'") >= 0);
  });
  ok(!unused.length, 'every entry of the words file is one the editor asks for', unused.join(', '));
}

/* ---- the flights parity (v192-ed-design §FE1, §FE2, §FE3): the depth table, the start sheet,
 * the list navigation, and the steps' and parts' words ---- */
{
  const S = window.OrbData;
  const St = window.OrbStudio;
  const app = window.FlightsEditor.app;
  const T = S['depth:flights'];
  const TT = S['templates:flights@en'];
  ok(!!T && typeof T === 'object', 'the app ships a depth:flights table');
  ok(JSON.parse(fs.readFileSync(path.join(ED, 'editor.json'), 'utf8')).module.join() ===
    ['flights-words.en.js', 'flights-templates.en.js', 'flights-depth.js', 'flights-art.js', 'flights-map.js', 'flights-bake.js', 'flights-editor.js'].join(),
    'editor.json loads the words, the template table and the depth table, the depth beside the words as the clock\'s does');
  const steps = (app.steps || []).map((s) => s[0]).sort();
  ok(Object.keys(T).sort().join() === steps.join(), 'the table has an entry per step and no other pane', Object.keys(T).join(', '));
  ok(Object.values(T).every((g) => Object.keys(g).every((t) => t === 'look' || t === 'fine') && g.look.length <= 5),
    'every pane lists a look of at most five and a fine, nothing else');
  ok(Object.values(T).every((g) => !g.fine.some((k) => g.look.indexOf(k) >= 0)), 'no key stands in two depths of one pane');
  // every key of a pane is a key some field of that step carries (the lint cannot know this; the
  // suite can): build each step's rows with the conditionals the keys ride under switched on
  const getIn = (o, p) => p.split('.').reduce((v, k) => (v == null ? v : v[k]), o);
  const ctx = (step, d) => ({ d: d, K: St.fieldKit({ drafts: {}, refresh: () => {}, scope: () => step }), upd: () => {}, set: () => {},
    base: B.preset('modern'), say: () => {}, getIn: getIn, view: 'info', env: {}, ui: {}, setUi: () => {} });
  const shown = (step, fix) => { const d = B.preset('modern'); d.scope.ticks.on = true; d.scope.cross.on = true; d.scope.rings.n = 2;
    d.scope.home.size = 2; d.layout = { scale: 'bar' }; d.map.on = true; d.map.names = 'few'; d.map.dots = true; d.map.urban = true;
    d.map.airports = 'runways'; d.planes.shadow = { on: true, blur: 2, opacity: 0.5 }; d.planes.ground = 0.6;
    (fix || function () {})(d); return app.fields(step, ctx(step, d)); };
  const keysOf = (F) => new Set(F.filter((f) => f.key).map((f) => f.key));
  const missing = [];
  Object.keys(T).forEach((pane) => {
    let held;
    if (pane === 'arm') {
      held = keysOf(shown('arm', (d) => { d.arm = Object.assign(B.armOf('wedge', 8), { tail: 30, halo: 4, hub: Object.assign(B.hubOf('#fff'), { on: true }) }); }));
      keysOf(shown('arm', (d) => { d.arm = Object.assign(B.armOf('picture', 8), { tail: 0, picture: Object.assign(B.pictureOf(), { image: 'data:image/png;base64,AAAA' }) }); })).forEach((k) => held.add(k));
      keysOf(shown('arm', (d) => { d.arm = Object.assign(B.armOf('pointer', 8), { tail: 0 }); })).forEach((k) => held.add(k));
      keysOf(shown('arm', (d) => { d.arm = Object.assign(B.armOf('needle', 8), { tail: 0 }); })).forEach((k) => held.add(k));
    } else held = keysOf(shown(pane));
    // v1916-editors: a row a ground, a family or a frame style alone draws is held under that one
    if (pane === 'scope') B.GROUNDS.forEach((gr) => keysOf(shown('scope', (d) => { d.scope.ground = gr; })).forEach((k) => held.add(k)));
    if (pane === 'planes') keysOf(shown('planes', (d) => { d.planes.family = 'custom'; d.planes.form = 'single'; })).forEach((k) => held.add(k));
    if (pane === 'frames') keysOf(shown('frames', (d) => { d.frames.style = 'picture'; })).forEach((k) => held.add(k));
    T[pane].look.concat(T[pane].fine).forEach((k) => { if (!held.has(k)) missing.push(pane + ': ' + k); });
  });
  ok(!missing.length, 'every key of the depth table is a key a field of that step really carries', missing.slice(0, 6).join(', '));
  // the kit's no-row-lost rule over flights' rows: unlisted rows land in the third drawer, and
  // the three groups together hold every row that went in
  const F1 = shown('scope');
  const rowsIn = F1.filter((f) => f.isRow && !f.isNote).length;
  const g = St.depthGroups(F1, T.scope);
  const rowsOut = ['look', 'fine', 'wm'].reduce((n, t) => n + g[t].filter((f) => f.isRow && !f.isNote).length, 0);
  ok(rowsOut === rowsIn, 'grouped by its table, every row of the Scope step is somewhere', rowsIn + ' -> ' + rowsOut);
  ok(g.wm.length > 0 && g.fine.length > 0 && g.look.length > 0, 'and the step really splits three ways',
    'look ' + g.look.length + ', fine ' + g.fine.length + ', pilot ' + g.wm.length);

  // titles: flights draws More and Pilot; without titles the kit keeps its own (the clock's line)
  const headsOf = (node) => {
    const out = [];
    const walk = (n) => {
      if (n == null || typeof n !== 'object') return;
      if (Array.isArray(n)) { n.forEach(walk); return; }
      const cls = String((n.props && n.props.className) || '');
      if (/\bst-dhead\b/.test(cls)) out.push(String(((n.kids || [])[0] || {}).kids?.[0] ?? ''));
      (n.kids || []).forEach(walk);
    };
    walk(node); return out;
  };
  const hFlights = headsOf(St.Fields({ fields: F1, depth: T.scope, depthTitles: app.depthTitles, fold: {} }));
  ok(hFlights.length === 2 && hFlights[0] === 'More' && hFlights[1] === 'Pilot', 'the flights pane names its depths More and Pilot', hFlights.join(' / '));
  const hKit = headsOf(St.Fields({ fields: F1, depth: T.scope, fold: {} }));
  ok(hKit.length === 2 && hKit[0] === 'Fine-tune' && hKit[1] === 'Watchmaker', 'with no titles the kit keeps its own: the clock is untouched', hKit.join(' / '));
  const flat = St.Fields({ fields: F1 });
  ok(flat && flat.props.className === 'st-fields', 'a pane with no depth entry renders exactly as before');
  ok(app.depth('no-such-pane') === null && app.depth('scope') === T.scope, 'the app hands the host the pane\'s entry, and null for no entry');
  ok(app.depthTitles && app.depthTitles.look === 'Basic' && app.depthTitles.fine === 'More' && app.depthTitles.wm === 'Pilot',
    'the app names its three depths Basic, More and Pilot');
  ok(app.depthTitles.fineTip === St.words('flights')('flights.depth.fine-tip') && app.depthTitles.wmTip === St.words('flights')('flights.depth.wm-tip'),
    'and their tips are flights words too');
  // FE2: the table answers with a recommend, and it is a real preset the getter can build
  ok(TT && TT.recommend === 'modern' && app.recommend === 'modern' && app.start === 'modern',
    'the table recommends the start preset, and the app says so');
  const tpls = app.templates;
  ok(tpls.map((t) => t.key).join() === B.STARTS.join(), 'the getter lists every start preset', tpls.map((t) => t.key).join());
  ok(tpls.every((t) => t.name && t.note && typeof t.make === 'function'), 'every template row carries a name, a note and a make');
  ok(tpls.filter((t) => t.key === TT.recommend)[0].name === TT.names.modern.name &&
     tpls.filter((t) => t.key === TT.recommend)[0].note === TT.names.modern.note,
    'the recommended card speaks the table\'s words');
  { // the engine's own line answers for a preset the table leaves out (and the table wins over it)
    const save = TT.names.station; delete TT.names.station;
    const t = app.templates.filter((x) => x.key === 'station')[0];
    const pd = B.preset('station');
    ok(t.name === B.startInfo('station').title && t.note === B.GROUND_TITLES[pd.scope.ground] + ' · ' + (B.ARMS.filter((r) => r[0] === pd.arm.kind)[0] || ['', pd.arm.kind])[1],
      'a preset with no table entry falls back to the engine\'s title and ground-and-arm note', t.name + ' | ' + t.note);
    TT.names.station = save;
  }
  ok(app.templates.filter((t) => t.key === app.recommend)[0].make(), 'the recommended preset builds');
  // FE3: the clock's navigation, and labels that come from the words file
  ok(app.nav === 'list', 'the app registers nav: list, so its list (not step tabs) navigates');
  // N1 (v1.9.4): no Go to menu, so every step is a row of the list: a part, or a step a part names
  // in its `also` (Frames, under Words); Start and Render have their own doors in the kit
  const reach = new Set(app.parts.map((p) => p.id).concat(...app.parts.map((p) => p.also || [])));
  ok(app.steps.every((st) => reach.has(st[0])), 'every flights step is reachable from the list', app.steps.map((st) => st[0]).filter((id) => !reach.has(id)).join());
  const src = fs.readFileSync(path.join(ED, 'flights-editor.js'), 'utf8');
  ok(/steps: \[\['scope', FW\('flights\.step\.scope'\)/.test(src) && !/steps: \[\['scope', 'Scope'/.test(src),
    'the steps declare their labels through the words file, not as literals');
  const strayParts = (app.parts || []).filter((x) => x.label !== St.words('flights')('flights.step.' + x.id)).map((x) => x.id);
  ok(!strayParts.length, 'every part label is the words file\'s answer', strayParts.join(', '));
  ok(!/label: '(Scope|Map|Arm|Planes|Words|Frames)'/.test(src), 'no parts label is a bare literal anymore');
  ok(!St.words.missing().filter((x) => /^flights\./.test(x)).length, 'the new keys are all in the words file', St.words.missing().join(', '));
  const unused4 = Object.keys(S['words:flights@en']).filter((key) => src.indexOf("'" + key + "'") < 0 && !/^flights\.arm\./.test(key));
  ok(!unused4.length, 'the words file holds no new entry the editor never asks for', unused4.join(', '));
}

/* ---- FE1 across every pane, and FE2's sheet as the kit draws it (v192-ed-design §FE1, §FE2) -- */
{
  const S = window.OrbData, St = window.OrbStudio, app = window.FlightsEditor.app, T = S['depth:flights'];
  const getIn = (o, p) => p.split('.').reduce((v, k) => (v == null ? v : v[k]), o);
  const ctx = (step, d) => ({ d: d, K: St.fieldKit({}), upd: () => {}, set: () => {}, base: B.preset('modern'),
    say: () => {}, getIn: getIn, view: 'info', env: {}, ui: {}, setUi: () => {}, geo: {} });
  // a design with every conditional row switched on, so a pane is measured at its fullest
  const full = (step) => {
    const d = B.preset('modern');
    d.scope.ticks.on = true; d.scope.cross.on = true; d.scope.rings.n = 2; d.scope.home.size = 2;
    d.layout = { scale: 'bar' }; d.map.on = true; d.map.names = 'few'; d.map.dots = true; d.map.urban = true;
    d.map.airports = 'runways'; d.planes.ground = 0.6; d.planes.shadow = { on: true, blur: 2, opacity: 0.5 };
    if (step === 'arm') d.arm = Object.assign(B.armOf('wedge', 8), { tail: 30, halo: 4, hub: Object.assign(B.hubOf('#fff'), { on: true }) });
    return app.fields(step, ctx(step, d));
  };
  const bad = [];
  Object.keys(T).forEach((pane) => {
    const F = full(pane);
    const node = St.Fields({ fields: F, depth: T[pane], depthTitles: app.depthTitles, fold: {} });
    if (!/\bst-depths\b/.test(String((node.props || {}).className || ''))) bad.push(pane + ': no st-depths');
    const g = St.depthGroups(F, T[pane]);
    const nIn = F.filter((f) => f.isRow && !f.isNote).length;
    const nOut = ['look', 'fine', 'wm'].reduce((m, t) => m + g[t].filter((f) => f.isRow && !f.isNote).length, 0);
    if (nIn !== nOut) bad.push(pane + ': ' + nIn + ' rows in, ' + nOut + ' out');
    if (!g.look.length) bad.push(pane + ': nothing at the shallowest depth');
    if (!g.fine.length) bad.push(pane + ': nothing behind More');
    const want = (g.fine.length ? ['More'] : []).concat(g.wm.length ? ['Pilot'] : []);
    const heads = [];
    const walk = (n) => {
      if (n == null || typeof n !== 'object') return;
      if (Array.isArray(n)) { n.forEach(walk); return; }
      if (/st-dhead/.test(String((n.props || {}).className || ''))) heads.push(String(((n.kids || [])[0] || {}).kids?.[0] ?? ''));
      (n.kids || []).forEach(walk);
    };
    walk(node);
    if (heads.join('|') !== want.join('|')) bad.push(pane + ': heads ' + heads.join('/') + ' want ' + want.join('/'));
  });
  ok(!bad.length, 'each of the six panes folds three ways, names its drawers More and Pilot, and loses no row',
    bad.slice(0, 4).join(' | '));

  // FE2: every word the host reads to build the sheet, from the app; then the sheet the kit draws
  const tpls = app.templates, rec = tpls.filter((t) => t.key === app.recommend)[0];
  ok(!!rec && app.start === app.recommend && typeof app.blank.note === 'string' && typeof rec.name === 'string' && typeof rec.note === 'string',
    'the app gives the host a recommendation, a start that matches it, a Build-your-own note and a named card');
  ok(app.pilotLabel === undefined,
    'flights names no Pilot-mode row, so the sheet keeps the kit\'s own line (kit words move in another step)');
  // the sheet exactly as host.js:1022-1046 builds it for an app that answers `recommend`: the
  // chrome is the host's words, the card's name and note are the app's table's
  const HW = St.words('host'), low = 'flights';
  const SH = { eyebrow: HW('host.sheet-eyebrow', { title: low }), heading: HW('host.sheet-heading'),
    line: HW('host.sheet-line', { title: low }),
    reco: { key: rec.key, name: rec.name, tag: HW('host.sheet-recommended'), note: rec.note,
      tip: HW('host.start-from-name-note', { name: rec.name, note: rec.note }), draw: () => {}, on: () => {} },
    myDesigns: { title: HW('host.sheet-my-designs'), note: HW('host.sheet-my-designs-note', { title: low }), on: () => {} },
    openFile: { title: HW('host.sheet-open-file'), note: HW('host.sheet-open-file-note') },
    galleryLine: HW('host.sheet-gallery', { title: low }),
    gallery: tpls.map((t) => ({ key: t.key, name: t.name, short: t.note, draw: () => {}, on: () => {} })),
    experts: { lead: HW('host.sheet-experts'), label: HW('host.sheet-empty-case'), note: app.blank.note, on: () => {} },
    keep: null };
  const sheet = St.StartFlow({ tiles: [], pick: '', setPick: () => {}, sheet: SH, library: {}, importFile: {} });
  const cls = [], texts = [];
  const walk2 = (n) => {
    if (n == null || typeof n !== 'object') return;
    if (Array.isArray(n)) { n.forEach(walk2); return; }
    if (typeof n.props.className === 'string') cls.push(n.props.className);
    if (typeof n.props.title === 'string') texts.push(n.props.title);
    (n.kids || []).forEach((k) => { if (typeof k === 'string') texts.push(k); else walk2(k); });
  };
  walk2(sheet);
  ok(cls.indexOf('st-sheet-eyebrow') >= 0 && texts.indexOf('New flights') >= 0
    && texts.indexOf('What should we start from?') >= 0 && texts.indexOf('Or start from a finished flights') >= 0,
    'the sheet draws its eyebrow, its heading and its gallery line, all of them the host\'s words');
  const card = (n) => {
    if (n == null || typeof n !== 'object') return null;
    if (Array.isArray(n)) { for (const k of n) { const r = card(k); if (r) return r; } return null; }
    if (/st-start-reco/.test(String(n.props.className || ''))) return n;
    for (const k of n.kids || []) { const r = card(k); if (r) return r; }
    return null;
  };
  const reco = card(sheet);
  const cardName = ((reco.kids.filter((k) => k && k.type === 'b')[0] || {}).kids || [])[0];
  ok(!!reco && cardName === 'Scope' && texts.indexOf(rec.note) >= 0,
    'the recommended card is the table\'s `modern` preset, named Scope', String(cardName));
  const gal = (function find(n) {
    if (n == null || typeof n !== 'object') return null;
    if (Array.isArray(n)) { for (const k of n) { const r = find(k); if (r) return r; } return null; }
    if (/st-tpls/.test(String(n.props.className || ''))) return n;
    for (const k of n.kids || []) { const r = find(k); if (r) return r; }
    return null;
  })(sheet);
  const galTiles = [].concat.apply([], gal ? gal.kids : []);
  ok(!!gal && galTiles.length === B.STARTS.length, 'the gallery row carries every start preset', String(galTiles.length));
  ok(texts.indexOf('From my designs') >= 0 && texts.indexOf('Open a file') >= 0
    && texts.indexOf('Start with an empty case') >= 0,
    'the sheet\'s other three ways — my designs, a file, an empty case — are the host\'s words');
  ok(texts.indexOf('Every choice gives you a flights that already works. Change anything afterwards.') >= 0,
    'and the sheet\'s line says flights, from the host\'s {title}');
}

console.log(fails ? 'FAIL ' + fails + ' of ' + checked : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
