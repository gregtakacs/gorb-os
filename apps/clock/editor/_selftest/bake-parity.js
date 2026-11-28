#!/usr/bin/env node
// bake-parity.js — the bake against the editor's own picture (owner, 2026-11-21: "the baker has
// to bake it correctly so it looks correct on the dial").
//
//   node bake-parity.js [--chrome <path>] [--out <dir>] [--only <case>] [--design <file>]...
//
// Bronze, 2026-11-21: a design with a whole-dial picture and picture hands baked, through the
// hosted editor, as the template's cream face and blue Dauphine hands, while the editor's stage
// drew the pictures. Every suite then passed, because none of them looked at the baked theme the
// way the orb shows it. This one does, end to end:
//
//   1. the clock editor is packed from this tree (orbsdk.py's editor_region, the region the hub
//      and the site serve) and every case is baked through the migration runner
//      (_runner/migrate.js --bake): host@1's page, clock-host.js's bake, the real door;
//   2. bake-parity.page.js opens each design in the editor class, draws it with the engine at
//      10:10:30 on 2026-01-06 (the stage's compose, every layer on), paints the .orbtheme as the
//      orb does at the same date and time (plate, windows at the frame the dial picks — the moon
//      at its tile of the day's age, 17 here, waning gibbous — rows turned about their pivots
//      and moved by their drive columns), and compares the two texel for texel. A design with a
//      rendered moon holds the stage at that tile's phase, so both panels show one moon.
//
// Cases: `pictures`, a whole-dial picture and two picture hands (drawn here, so the suite needs
// no artwork); `drawn`, the same dial with its drawn hands; `day-turn` and `day-fan`, a day hand
// turning a whole turn and sweeping a retrograde fan; `no-hands`, Orbit, which draws no hand; `styled`, those hands in their own
// colours, outlined and hollow; `skeleton`, the shelf's own theme design; `styled-sub`, Skeleton
// with its sub-dial hand coloured and outlined; `moon-rim`, Luna, its moon's gilt frame on the tiles; and `lost-picture`, a design whose dial picture cannot decode, which must refuse in
// words instead of baking the fallback. --design adds a design file of your own as a case
// (Brass and Steam, Bronze's design). --out keeps the bakes and writes one sheet per case
// (editor on screen | baked, painted as the orb | difference). Needs Chromium and python3, like
// svg-vectors.js; `make check-editor` runs it. Deliberately not headless-*.test.js.
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');
const zlib = require('zlib');
const { spawn, spawnSync } = require('child_process');

const HERE = __dirname;
const RP = require('./runtime-paths.js');
const ROOT = RP.ROOT, RUNTIME = RP.RUNTIME, ED = path.dirname(HERE);
const arg = (n, f) => { const i = process.argv.indexOf('--' + n); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : f; };
const args = (n) => process.argv.map((a, i) => (a === '--' + n ? process.argv[i + 1] : null)).filter(Boolean);
const ONLY = arg('only', ''), OUT = arg('out', ''), PY = process.env.PY || 'python3', SCRAMBLE = process.argv.includes('--scramble');
// 10:10:30 on a Tuesday: every hand apart, the seconds on the half; the moon 17 days old
const WHEN = [2026, 0, 6, 10, 10, 30];
// the tolerances: a texel is "off" when every one of the baked texel and its eight neighbours
// differs from it by more than 48 of 255 in a channel (the page's BAD): the orb samples a turned
// row nearest and the stage draws it smoothed, so an edge may land a texel over. A hand drawn
// wrong (a template hand for a picture hand) puts most of its texels off; a dial drawn wrong
// puts most of the dial off.
const MAX_OFF_PCT = 1, MAX_HAND_OFF_PCT = 8, MAX_MEAN = 6;

function chromePath() {
  const named = arg('chrome', process.env.CHROME || '');
  if (named) return fs.existsSync(named) ? named : null;
  for (const c of ['chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable']) {
    for (const dir of (process.env.PATH || '').split(path.delimiter)) {
      if (dir && fs.existsSync(path.join(dir, c))) return path.join(dir, c);
    }
  }
  return null;
}
const CHROME = chromePath();
if (!CHROME) {
  console.log('no Chromium: pass --chrome <path>, set CHROME, or put chromium, chromium-browser or google-chrome on PATH');
  process.exit(2);
}

let fails = 0, checked = 0;
const ok = (c, n, x) => {
  checked++;
  if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x !== undefined ? '  [' + x + ']' : ''));
  if (!c) fails++;
};

// ---- PNG, for the fixture pictures ---------------------------------------------------------
const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
const crc32 = (b) => { let c = 0xffffffff; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
function png(w, h, px) {                                  // px(x, y) -> [r, g, b, a]
  const raw = Buffer.alloc((w * 4 + 1) * h);
  for (let y = 0; y < h; y++) {
    raw[y * (w * 4 + 1)] = 0;
    for (let x = 0; x < w; x++) { const v = px(x, y), o = y * (w * 4 + 1) + 1 + x * 4; raw[o] = v[0]; raw[o + 1] = v[1]; raw[o + 2] = v[2]; raw[o + 3] = v[3]; }
  }
  const chunk = (t, d) => { const l = Buffer.alloc(4); l.writeUInt32BE(d.length); const td = Buffer.concat([Buffer.from(t), d]); const c = Buffer.alloc(4); c.writeUInt32BE(crc32(td)); return Buffer.concat([l, td, c]); };
  const ih = Buffer.alloc(13); ih.writeUInt32BE(w, 0); ih.writeUInt32BE(h, 4); ih[8] = 8; ih[9] = 6;
  return 'data:image/png;base64,' + Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ih), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]).toString('base64');
}
/* The fixture pictures carry what owners' exports do: texels too faint to see (alpha under the
 * engine's INVISIBLE_ALPHA) round the art. The engine drops those on load and decodes the picture
 * a second time (watch-engine.js assetLoad), which is the late arrival that left Bronze's bake
 * with the fallback dial and hands: a picture whose bytes land after the face was built. */
// and a photograph's grain, so their bytes are a photograph's size and take a photograph's time
// to decode and re-encode (Brass and Steam's dial is 274 KB, its hands 70-95 KB)
const grain = (x, y) => { let h = (x * 374761393 + y * 668265263) | 0; h = Math.imul(h ^ (h >>> 13), 1274126177); return ((h ^ (h >>> 16)) & 15) - 8; };
// the whole dial: twelve coloured sectors and dark rings, opaque inside the dial, so a dial drawn
// wrong is seen; its corners, outside the glass, carry the faint texels
const dialPng = () => png(466, 466, (x, y) => {
  const dx = x - 233, dy = y - 233, r = Math.hypot(dx, dy), s = Math.floor(((Math.atan2(dy, dx) + Math.PI) / (2 * Math.PI)) * 12) % 12;
  if (r > 240) return [60, 60, 60, 3];
  if (Math.abs(r % 36 - 18) < 2) return [30, 24, 20, 255];
  const g = grain(x, y);
  return s % 2 ? [196 + g, 120 + s * 8 + g, 60 + g, 255] : [60 + g, 110 + s * 6 + g, 170 + g, 255];
});
// a hand picture as owners upload them: 1024 square, transparent, the arbour at the centre and the
// hand standing up from it, 4x4 supersampled so its edges carry partial alpha, in a faint halo
const handPng = (tip, wBase, col) => png(1024, 1024, (x, y) => {
  let n = 0;
  for (let sy = 0; sy < 4; sy++) for (let sx = 0; sx < 4; sx++) {
    const X = x + (sx + 0.5) / 4 - 512, Y = y + (sy + 0.5) / 4 - 512;
    const hub = X * X + Y * Y <= 26 * 26, tail = Y >= 0 && Y <= 90 && Math.abs(X) <= 9;
    const blade = Y <= 0 && Y >= -tip && Math.abs(X) <= wBase * (1 + Y / tip) + 2;
    if (hub || tail || blade) n++;
  }
  if (n) { const g = grain(x, y); return [col[0] + g, col[1] + g, col[2] + g, Math.round(255 * n / 16)]; }
  const X = x + 0.5 - 512, Y = y + 0.5 - 512, near = X * X + Y * Y <= 30 * 30 || (Y >= -tip - 4 && Y <= 94 && Math.abs(X) <= wBase + 6);
  return near ? [col[0], col[1], col[2], 3] : [0, 0, 0, 0];         // the faint halo
});

// ---- the designs ---------------------------------------------------------------------------
function makeCases(dir) {
  require('./headless-stub.js');
  const E = global.WatchEngine, G = global.GorbBake;
  global.React = { createRef: () => ({ current: null }) };
  require('../clock-logic.js');
  const DCLogic = function () { };
  DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
  const Comp = global.ClockLogic(DCLogic);
  const ej = JSON.parse(fs.readFileSync(path.join(ED, 'editor.json'), 'utf8'));
  const docOf = async (key, edit, name, cfg, cap) => {
    const P = E.PRESETS[key], it = new Comp({});
    it.ready = true; it.rendering = false;
    Object.assign(it.state, { dial: key, playing: false, hidden: {}, hands: 'auto', handFinish: 'auto', cfg: { ...(P.cfg || {}), ...(cfg || {}) }, train: P.train || 'classic',
      caseStyle: P.caseStyle || 'polished', caseMetal: P.caseMetal || 'auto', caseOpen: 221.5, glassStyle: P.glassStyle || 'domed', themeName: name });
    const d = JSON.parse(JSON.stringify(P.design)); if (edit) edit(d);
    it.state.designs = { [key]: E.canonDesign(d) };
    const doc = Object.assign({ format: 'wc-design', schema: ej.schema, app: 'clock' }, await it.designContent(false));
    if (cap) cap.pace = paceOf(it);
    return doc;
  };
  const handsOf = (d) => (d.comps || []).filter((c) => c.type === 'hand' && (c.host || 'dial') === 'dial');
  // the pace the editor would quote for a mounted design (the crossed-plate device model), so a
  // twin pair can be shown to price the same (clock-yes 20: plate paint must not cost tempo)
  const paceOf = (it) => { const p = it._devPace({ fps: 15, measured: true, car: false }); return { pace: p.pace, need: p.need, cross: p.cross, cov: p.cov }; };
  /* the pictures case is Bronze's shape: a whole-dial picture, picture hands, and no other part.
   * No part (nor a hand's printed scale) names a face the page has still to load, so nothing re-keys the face once the
   * pictures land: the face built while they decoded is the one a bake meets, unless their
   * arrival rebuilds it (the hosted __assetDirty) */
  const pictures = (d) => {
    d.comps = (d.comps || []).filter((c) => c.type === 'hand').map((c) => { const h = Object.assign({}, c); delete h.scale; return h; });
    d.wdArt = 'pd-dial';
    handsOf(d).forEach((h) => {
      if (h.shows === 'hour') Object.assign(h, { art: 'pd-hour', pivotX: 512, pivotY: 512, zoom: 1, style: 'auto' });
      if (h.shows === 'minute') Object.assign(h, { art: 'pd-minute', pivotX: 512, pivotY: 512, zoom: 1, style: 'auto' });
    });
  };
  const ASSETS = [
    { id: 'pd-dial', name: 'dial.png', mime: 'image/png', kind: 'png', dataUrl: dialPng() },
    { id: 'pd-hour', name: 'hour.png', mime: 'image/png', kind: 'png', dataUrl: handPng(330, 22, [212, 160, 23]) },
    { id: 'pd-minute', name: 'minute.png', mime: 'image/png', kind: 'png', dataUrl: handPng(450, 16, [32, 178, 170]) },
  ];
  return (async () => {
    const out = [];
    const put = (name, doc, extra) => { const f = path.join(dir, name + '.orbdesign'); fs.writeFileSync(f, JSON.stringify(doc)); out.push(Object.assign({ name, file: f }, extra || {})); };
    const capPic = {}, capDrawn = {}, capSkel = {};
    const pic = await docOf('sectional', pictures, 'Parity pictures', null, capPic);
    if (!(pic.design.wdArt === 'pd-dial' && handsOf(pic.design).filter((h) => h.art).length === 2)) throw new Error('the pictures case lost its pictures: ' + JSON.stringify(handsOf(pic.design)));
    put('pictures', Object.assign(pic, { art: true, assets: ASSETS }), { pictures: true, pace: capPic.pace });
    put('drawn', await docOf('sectional', null, 'Parity drawn', null, capDrawn), { pace: capDrawn.pace });
    /* the day of the week (2026-11-28): a day hand on a small dial at 9, turning a whole turn (Sunday
     * first, the clock's Monday-first week moved on six days by the baker) and as a retrograde fan
     * (Monday first, as the clock reads it), painted on a Tuesday; and Orbit, whose movement draws
     * no hand at all, so the hand check has nothing to hold and must say so rather than fail */
    const dayHand = (motion) => (d) => {
      d.comps.push({ id: 'dd', type: 'subdial', host: 'dial', angle: 270, dist: 106, size: 58, style: 'azure', open: 0 },
        Object.assign({ id: 'hdd', type: 'hand', host: 'dd', shows: 'day', length: 49.29, width: 4.06, cap: 4.872, proportion: 'small', scale: { style: 'classic', gap: 8.71 } }, motion ? { motion } : {}));
    };
    put('day-turn', await docOf('sectional', dayHand(null), 'Parity day turn'));
    put('day-fan', await docOf('sectional', dayHand({ path: 'retrograde', start: 240, span: 240, cadence: 'jump' }), 'Parity day fan'));
    put('no-hands', await docOf('orbit', null, 'Parity no hands'), { noHands: true });
    // the dial's shadow colour: the same twin rows as drawn's, recoloured (owner, 2026-11-21)
    put('shadow-colour', await docOf('sectional', null, 'Parity shadow colour', { shColor: '#802040' }), { sameShadowsAs: 'drawn' });
    // drawn hands in their own colours and outlines (owner, 2026-11-21: Orb Studio's hands)
    const sty = await docOf('sectional', (d) => handsOf(d).forEach((h) => {
      if (h.shows === 'hour') Object.assign(h, { color: '#e0c040', outline: { width: 4.5, color: '#8aa41c' } });
      if (h.shows === 'minute') Object.assign(h, { color: 'none', outline: { width: 2, color: '#ffffff' } });
      if (h.shows === 'second') Object.assign(h, { color: '#ff3300' });
    }), 'Parity styled');
    put('styled', sty, { styled: true });
    // Your colours (clock-yes-items-design §5): the same design carrying a palette its hands follow
    // bakes the same geometry and art bytes: the palette is the editor's, and no bake reads it
    const pal = JSON.parse(JSON.stringify(sty)), ph = handsOf(pal.design);
    const hid = (k) => (ph.find((h) => h.shows === k) || {}).id;
    pal.palette = { on: true, slots: [{ name: 'Gold', hex: '#e0c040', role: 'hands' }, { name: 'Red', hex: '#ff3300', role: 'accent' }],
      links: { ['comp:' + hid('hour') + '/color']: 0, ['comp:' + hid('second') + '/color']: 1, ['comp:' + hid('hour') + '/outline']: 0 } };
    put('palette', pal, { styled: true, sameBytesAs: 'styled' });
    // words on a band (clock-text §3): straight words with a cornered plate, aligned to their
    // start; curved words along the top and the bottom on bands bent along their arcs
    put('band', await docOf('sectional', (d) => {
      d.comps.push({ id: 'b1', type: 'flare', host: 'dial', angle: 270, dist: 90, size: 9, icon: 'text', text: 'GORB 21', color: '#ffffff', bg: '#203050', bgW: 3.2, bgH: 1.4, bgR: 6, align: 'start' },
        { id: 'b2', type: 'flare', host: 'dial', angle: 0, dist: 150, size: 8, icon: 'arctext', text: 'CHRONOMETER', color: '#ffe9b0', bg: '#7a2020', bgR: 7 },
        { id: 'b3', type: 'flare', host: 'dial', angle: 180, dist: 150, size: 8, icon: 'arctext', text: 'BOTTOM LINE', color: '#ffffff', bg: '#205a30', bgR: 0 });
    }, 'Parity band'));
    // the dial's words (clock-text §4-5): a fixed set along a line on a band (weekday, day as two
    // digit cells, month), the day alone along the top on a band (Aviator's banner), a digital
    // clock with seconds as a glyph label the clock writes every second, and a glyph label round
    // the bottom (the weekday and the year: the orb's arc composer)
    put('words', await docOf('sectional', (d) => {
      d.comps = d.comps.filter((c) => c.type === 'hand');
      d.comps.push({ id: 'w1', type: 'flare', host: 'dial', angle: 90, dist: 95, size: 8, icon: 'datetext', fmt: 'ddd DD MMM', color: '#ffffff', bg: '#203050', bgW: 4.2, bgH: 1.5, bgR: 5 },
        { id: 'w2', type: 'flare', host: 'dial', angle: 0, dist: 150, size: 9, icon: 'datetext', fmt: 'DD', arc: true, color: '#ffe9b0', bg: '#7a2020', bgR: 6 },
        { id: 'w3', type: 'flare', host: 'dial', angle: 180, dist: 85, size: 9, icon: 'datetext', fmt: '%H:%M:%S', color: '#9ff2b6', bg: '#102018', bgW: 4.4, bgH: 1.5, bgR: 4 },
        { id: 'w4', type: 'flare', host: 'dial', angle: 180, dist: 150, size: 8, icon: 'datetext', fmt: '%A YYYY', arc: true, color: '#ffffff', bg: '#203050', bgR: 6 });
    }, 'Parity words'), { words: true });
    // the same words with a glow baked in (clock-text ruling 5): into the fixed sets' images and
    // into the glyph cells (colour cells, the body inset by a halo); the orb does no glow work
    const GL = { color: '#fff6c8', blur: 3, opacity: 0.85 };
    put('glow', await docOf('sectional', (d) => {
      d.comps = d.comps.filter((c) => c.type === 'hand');
      d.comps.push({ id: 'w1', type: 'flare', host: 'dial', angle: 90, dist: 95, size: 8, icon: 'datetext', fmt: 'ddd DD MMM', color: '#ffffff', bg: '#203050', bgW: 1.6, bgH: 1.6, bgR: 5, glow: GL },
        { id: 'w2', type: 'flare', host: 'dial', angle: 0, dist: 150, size: 9, icon: 'datetext', fmt: 'DD', arc: true, color: '#ffe9b0', bg: '#7a2020', bgR: 6, glow: GL },
        { id: 'w3', type: 'flare', host: 'dial', angle: 180, dist: 85, size: 9, icon: 'datetext', fmt: '%H:%M:%S', color: '#9ff2b6', bg: '#102018', bgW: 1.6, bgH: 1.8, bgR: 4, glow: Object.assign({}, GL, { color: '#9ff2b6' }) },
        { id: 'w4', type: 'flare', host: 'dial', angle: 180, dist: 150, size: 8, icon: 'datetext', fmt: '%A YYYY', arc: true, color: '#ffffff', bg: '#203050', bgR: 6, glow: GL });
    }, 'Parity glow'), { words: true });
    // generated hands (hand-gen step 1): a hollow hour with a tail and a round weight, a straight
    // railway minute with a disc three quarters out, a seconds hand with a diamond weight
    put('gen', await docOf('sectional', (d) => handsOf(d).forEach((h) => {
      if (h.shows === 'hour') Object.assign(h, { style: 'gen', gen: { tipW: 3, tail: 30, hollow: 0.55, weight: { shape: 'round', r: 7 } } });
      if (h.shows === 'minute') Object.assign(h, { style: 'gen', gen: { straight: true, tail: 24, tailW: 9, tipW: 5, round: 0, weight: { shape: 'round', r: 8, at: 140 } } });
      if (h.shows === 'second') Object.assign(h, { style: 'gen', gen: { tipW: 1, tail: 40, tailW: 2, weight: { shape: 'diamond', r: 6, at: -40 } } });
    }), 'Parity generated'), { gen: true });
    /* an off-centre seconds as a small dial with its own hand (the Clock Bench list's answer for
     * Orb Studio's moved hands, Aviator's small seconds): a transparent sub-dial at 300 deg, 70 px
     * out, under the hour hand's path. Its hand must draw under the centre hands (2026-11-21) */
    put('small-dial-seconds', await docOf('sectional', (d) => {
      d.comps = d.comps.filter((c) => !(c.type === 'hand' && c.shows === 'second'));
      d.comps.push({ id: 'sd1', type: 'subdial', host: 'dial', angle: 300, dist: 70, size: 34, style: 'transparent' },
        { id: 'sh1', type: 'hand', host: 'sd1', shows: 'second', length: 30, width: 2.4 });
    }, 'Parity small-dial seconds'), { under: 'sh1' });
    const sk = G.readDesign3(new Uint8Array(fs.readFileSync(path.join(ROOT, 'tools', 'orb-manager', 'themes', 'skeleton.orbtheme'))));
    const skd = JSON.parse(Buffer.from(sk.design).toString('utf8'));
    await docOf('skeleton', null, 'Parity skeleton', null, capSkel);   // the preset's copy, for its pace twin below
    put('skeleton', skd, { pace: capSkel.pace });
    // and a sub-dial's hand, which the bake turns as a pointer row
    const sub = JSON.parse(JSON.stringify(skd)), subHand = (sub.design.comps || []).find((c) => c.type === 'hand' && (c.host || 'dial') !== 'dial');
    if (!subHand) throw new Error('Skeleton has no sub-dial hand to style');
    Object.assign(subHand, { color: '#19d6ec', outline: { width: 2.5, color: '#101010' } });
    put('styled-sub', Object.assign(sub, { themeName: 'Parity styled sub' }), { styled: true });
    /* a glow behind the print (clock-yes 20, Y2): the same designs with one scale glowing —
     * Sectional's chapter on its hour hand, Skeleton's small seconds on its c2 hand. The bake
     * is the editor's render within tolerance, the row table is its twin's row for row (the
     * glow is plate paint: no plane grows, no row appears), and the pace the editor quotes is
     * equal; the art banks, reported below, grow by the one glowing plate's bytes. */
    const capPG = {}, capPGS = {};
    put('print-glow', await docOf('sectional', (d) => {
      const h = handsOf(d).find((q) => q.shows === 'hour' && q.scale);
      if (!h) throw new Error('Sectional has no chaptered hour hand');
      h.scale.glow = { color: '#fff6c8', blur: 3, opacity: 0.85 };
    }, 'Parity print glow', null, capPG), { sameRowsAs: 'drawn', pace: capPG.pace });
    const skg = JSON.parse(JSON.stringify(skd));
    const gHand = (skg.design.comps || []).find((c) => c.type === 'hand' && (c.host || 'dial') === 'c2' && c.scale);
    if (!gHand) throw new Error('Skeleton\u2019s small seconds prints no scale');
    gHand.scale.glow = { color: '#9fe8ff', blur: 3, opacity: 0.85 };
    await docOf('skeleton', (d) => { const q = (d.comps || []).find((x) => x.type === 'hand' && (x.host || 'dial') === 'c2'); q.scale.glow = gHand.scale.glow; }, 'Parity print glow sub', null, capPGS);
    put('print-glow-sub', Object.assign(skg, { themeName: 'Parity print glow sub' }), { sameRowsAs: 'skeleton', pace: capPGS.pace });
    /* clock-yes 21 (Y3): picture adjustments. The pictures dial with all four adjustments at
     * once, and the Skeleton's open centre over a washed plate backdrop. The bake is the
     * editor's render within tolerance, the row table is the unadjusted twin's row for row and
     * the pace the editor quotes is its equal (the adjustments change the pixels of plates that
     * exist, never the rows), two bakes are the same bytes (the reverse re-bake below), and the
     * texels they move lie inside the dial's disc: the probe rides the glow's, with the twin
     * being the same design with no Adj field at all. The art banks, reported below, move by
     * the adjusted plates' re-encode. */
    const capAdj = {}, capBG = {}, capBGA = {};
    const adjDoc = await docOf('sectional', (d) => {
      pictures(d);
      d.wdAdj = { darken: 0.3, blur: 2, tint: { color: '#ff8000', amount: 0.6 }, grad: { from: '#203040', to: '#f0e0c0', angle: 35, amount: 0.55 } };
    }, 'Parity art adjust', null, capAdj);
    put('art-adjust', Object.assign(adjDoc, { art: true, assets: ASSETS }), { sameRowsAs: 'pictures', pace: capAdj.pace, adjusted: true });
    put('plate-bg', Object.assign(await docOf('skeleton', (d) => { d.bgArt = 'pd-dial'; }, 'Parity plate backdrop', null, capBG), { art: true, assets: ASSETS }), { pace: capBG.pace });
    const adjBDoc = await docOf('skeleton', (d) => {
      d.bgArt = 'pd-dial';
      d.bgAdj = { grad: { from: '#203040', to: '#f0e0c0', angle: 35, amount: 0.55 } };
    }, 'Parity art adjust backdrop', null, capBGA);
    put('art-adjust-bg', Object.assign(adjBDoc, { art: true, assets: ASSETS }), { sameRowsAs: 'plate-bg', pace: capBGA.pace, adjusted: true });
    /* v1.9.5 (owner, 2026-11-27): what lies in the glass, baked. `crt`: Sectional's drawn dial with
     * CRT lines at 0.5, every 4 px, 1 px; the bake's glass plane must carry them (a dark band every
     * 4 rows down the centre). `glass-overlay`: the same dial wearing a light-on-black photo as its
     * glass overlay (Light only, 0.8, size 1.3, turned 30 degrees, moved 24 px right and 18 up),
     * under the hands and over them as the orb lays its glass; and `glass-overlay-asis`, a picture
     * with its own alpha laid as it is. Each is held to the editor's own picture like every case. */
    /* 2026-11-28: Luna's gilt frame round its moon. The moon tiles were measured against the holed
     * dial, which draws the frame, while the plate under them ships sealed and without it: the
     * frame's texels entered the tiles transparent and the orb showed the plate's bare dial there,
     * dark against the moon's sky (0.326% of the dial off). Measured against the sealed plate the
     * frame rides the tiles; held tighter than the shared bound so a frame lost again fails here. */
    put('moon-rim', await docOf('luna', null, 'Parity moon rim'), { offMax: 0.1 });
    put('crt', await docOf('sectional', (d) => { d.crt = { strength: 0.5, spacing: 4, weight: 1 }; }, 'Parity CRT'), { crt: { spacing: 4 } });
    const GLASS_ASSETS = [
      { id: 'pd-glare', name: 'glare.png', mime: 'image/png', kind: 'png', dataUrl: png(400, 300, (x, y) => {
        // two window panes and a lamp on black: a reflection photographed the way Orb Studio asked for one
        const pane = (x > 60 && x < 150 && y > 40 && y < 200) || (x > 170 && x < 260 && y > 40 && y < 200), lamp = Math.hypot(x - 320, y - 230) < 34;
        const v = pane ? 170 + (grain(x, y) & 7) : lamp ? 235 : 0;
        return [v, v, Math.max(0, v - 20), 255];
      }) },
      { id: 'pd-crack', name: 'crack.png', mime: 'image/png', kind: 'png', dataUrl: png(256, 256, (x, y) => {
        const on = Math.abs((x - 40) - (y - 20) * 0.8) < 2 || Math.abs((y - 128) + (x - 128) * 0.3) < 1.5;
        return on ? [240, 240, 250, 220] : [0, 0, 0, 0];
      }) },
    ];
    put('glass-overlay', Object.assign(await docOf('sectional', (d) => { d.glare = { art: 'pd-glare', mode: 'light', opacity: 0.8, scale: 1.3, rotate: 30, x: 24, y: -18 }; }, 'Parity glass overlay'),
      { art: true, assets: GLASS_ASSETS }), { overlay: true });
    put('glass-overlay-asis', Object.assign(await docOf('sectional', (d) => { d.glare = { art: 'pd-crack', mode: 'asis', opacity: 1 }; }, 'Parity glass overlay as it is'),
      { art: true, assets: GLASS_ASSETS }), { overlay: true });
    // its own id: the engine's picture store keeps an id it has met, so pd-dial would be the good one
    const lost = JSON.parse(JSON.stringify(pic));
    lost.design.wdArt = 'pd-dial-lost';
    lost.assets = ASSETS.map((a) => (a.id === 'pd-dial' ? Object.assign({}, a, { id: 'pd-dial-lost', dataUrl: 'data:image/png;base64,AAAA' }) : a));
    put('lost-picture', Object.assign(lost, { themeName: 'Parity lost' }), { refuse: /^clock\.(not-baked-lost$|map-did-not-reach-the-bake-)/ });
    args('design').forEach((f) => { const n = path.basename(f).replace(/\.[^.]+$/, ''); const t = path.join(dir, n + '.orbdesign'); fs.copyFileSync(f, t); out.push({ name: n, file: t, own: true }); });
    return out.filter((c) => !ONLY || c.name === ONLY);
  })();
}

// ---- the packed editor and the runner's bakes ---------------------------------------------
function pack(dir) {
  const py = [
    'import io, sys, zipfile',
    'sys.path.insert(0, sys.argv[1] + "/apps/sdk")',
    'import orbsdk as o',
    'd = sys.argv[1] + "/apps/clock"; m = o.manifest(d)',
    'zipfile.ZipFile(io.BytesIO(o.editor_region(d, m, o.version(d)))).extractall(sys.argv[2])',
  ].join('\n');
  const r = spawnSync(PY, ['-c', py, ROOT, dir], { encoding: 'utf8' });
  if (r.status !== 0) throw new Error('packing the clock editor failed: ' + (r.stderr || r.stdout).slice(-400));
}
function bake(editor, outDir, files, json) {
  return new Promise((resolve) => {
    const child = spawn(process.execPath, [path.join(RUNTIME, '_runner', 'migrate.js'), '--runtime', RUNTIME, '--editor', editor,
      '--chrome', CHROME, '--bake', outDir, '--json', json, '--timeout', '900'].concat(files), { stdio: ['ignore', 'pipe', 'pipe'] });
    let log = ''; child.stdout.on('data', (d) => { log += d; }); child.stderr.on('data', (d) => { log += d; });
    child.on('exit', () => { let j = null; try { j = JSON.parse(fs.readFileSync(json, 'utf8')); } catch (e) { /* the log says */ } resolve({ log, json: j }); });
  });
}

// ---- --scramble (clock-bench-phase1-design §4.5 layer 3): the words cannot reach a bake --------
/* Every words value replaced by a hostile but lint-valid one: right-to-left text and emoji, as long
 * as the lint allows, its own placeholders kept so the code still fills it. */
function scrambled(v) {
  if (v && typeof v === 'object') { const o = {}; for (const k of Object.keys(v)) o[k] = scrambled(v[k]); return o; }
  const ph = (String(v).match(/\{[a-z]+\}/g) || []).join(' ');
  let t = 'שלום 🌍 ' + ph + ' مرحبا 🎨';
  while (t.length < 120) t += ' עוד ✨';
  return t;
}
function scrambleFile(file, extraLocale) {
  const raw = fs.readFileSync(file, 'utf8'), m = /^([\s\S]*?\] = )(\{[\s\S]*\});\s*$/.exec(raw);
  const data = JSON.parse(m[2]), out = {};
  for (const [k, e] of Object.entries(data)) { out[k] = {}; for (const f of Object.keys(e)) out[k][f] = scrambled(e[f]); }
  fs.writeFileSync(file, m[1] + JSON.stringify(out) + ';\n');
  // a second locale with every key, beside it (no page picks it: it must change nothing either)
  if (extraLocale) fs.writeFileSync(file.replace(/\.en\.js$/, '.' + extraLocale + '.js'), m[1].replace(/@en"\]/, '@' + extraLocale + '"]') + JSON.stringify(out) + ';\n');
}
/* The depth table's two extremes (P2-1), each lint-valid: every listed field as shallow as the
 * lint allows (a pane's first five in Look, the rest in Fine-tune), and every field in Watchmaker. */
function depthVariants(file) {
  const raw = fs.readFileSync(file, 'utf8'), m = /^([\s\S]*?\] = )(\{[\s\S]*\});\s*$/.exec(raw), T = JSON.parse(m[2]);
  const shallow = {}, deep = {};
  for (const [pane, e] of Object.entries(T)) {
    const all = [...new Set([].concat(e.look || [], e.fine || []))];
    shallow[pane] = { look: all.slice(0, 5), fine: all.slice(5) };
    deep[pane] = {};
  }
  return [{ name: 'all-look', text: m[1] + JSON.stringify(shallow) + ';\n' }, { name: 'all-watchmaker', text: m[1] + JSON.stringify(deep) + ';\n' }];
}
function copyTree(from, to) {
  fs.mkdirSync(to, { recursive: true });
  for (const e of fs.readdirSync(from, { withFileTypes: true })) {
    const a = path.join(from, e.name), b = path.join(to, e.name);
    if (e.isDirectory()) copyTree(a, b); else fs.copyFileSync(a, b);
  }
}

// ---- the comparison page -------------------------------------------------------------------
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.woff2': 'font/woff2' };
const PAGE = ['<!doctype html><meta charset="utf-8"><title>bake-parity</title>',
  '<link rel="stylesheet" href="/rt/vendor/fonts.css"><body>',
  '<script>window.React = { createRef: () => ({ current: null }) };</script>',
  ...['/rt/ui@1/words.js', '/rt/studio@1/words.en.js', '/ed/clock-words.en.js', '/ed/dial-renderer.js', '/ed/watch-engine.js', '/ed/stack.js', '/ed/sound-engine.js', '/rt/baker@1/orbtheme-baker.js',
    '/rt/theme@1/send.js', '/rt/theme@1/session.js', '/rt/theme@1/preview.js', '/rt/theme@1/measure.js', '/ed/clock-logic.js',
    '/ed/_selftest/bake-parity.page.js'].map((s) => '<script src="' + s + '"></script>')].join('\n');
function compare(cases) {
  return new Promise((resolve) => {
    let done = null, child = null;
    const file = (base, rel) => { const f = path.resolve(base, rel); return f.startsWith(base) && fs.existsSync(f) && fs.statSync(f).isFile() ? f : null; };
    const srv = http.createServer((req, res) => {
      const u = decodeURIComponent(req.url.split('?')[0]);
      const send = (code, body, type) => { res.writeHead(code, { 'content-type': type || 'text/plain' }); res.end(body); };
      if (req.method === 'POST' && u === '/done') {
        let b = ''; req.on('data', (d) => { b += d; }); req.on('end', () => { send(200, 'ok'); try { done = JSON.parse(b); } catch (e) { done = [{ name: '(page)', error: 'unreadable result' }]; } if (child) child.kill('SIGKILL'); });
        return;
      }
      if (u === '/' || u === '/page.html') return send(200, PAGE, TYPES['.html']);
      if (u === '/cases') return send(200, JSON.stringify({ when: WHEN, cases: cases.map((c, i) => ({ name: c.name, doc: '/case/' + i + '/doc', bake: '/case/' + i + '/bake',
        glowOff: c.sameRowsAs && cases.findIndex((q) => q.name === c.sameRowsAs) >= 0 ? '/case/' + cases.findIndex((q) => q.name === c.sameRowsAs) + '/doc' : null })) }), TYPES['.json']);
      let m = /^\/case\/(\d+)\/(doc|bake)$/.exec(u);
      if (m) { const c = cases[+m[1]]; return send(200, fs.readFileSync(m[2] === 'doc' ? c.file : c.bake), m[2] === 'doc' ? TYPES['.json'] : 'application/octet-stream'); }
      let f = null;
      if (u.startsWith('/ed/')) f = file(ED, u.slice(4));
      else if (u.startsWith('/rt/')) f = file(RUNTIME, u.slice(4)) || file(path.join(RUNTIME, 'vendor'), u.slice(4).replace(/^vendor\//, ''));
      if (!f) return send(404, 'no ' + u);
      send(200, fs.readFileSync(f), TYPES[path.extname(f)] || 'application/octet-stream');
    });
    srv.listen(0, '127.0.0.1', () => {
      const prof = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-parity-chrome-'));
      child = spawn(CHROME, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run', '--user-data-dir=' + prof,
        '--virtual-time-budget=3600000', '--dump-dom', 'http://127.0.0.1:' + srv.address().port + '/page.html'], { stdio: ['ignore', 'ignore', 'ignore'] });
      const timer = setTimeout(() => { if (child) child.kill('SIGKILL'); }, 900000);
      child.on('exit', () => {
        clearTimeout(timer); srv.close();
        try { fs.rmSync(prof, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }); } catch (e) { /* tmp */ }
        resolve(done || [{ name: '(page)', error: 'the browser ended before the page reported' }]);
      });
    });
  });
}

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-parity-'));
  const work = OUT ? path.resolve(OUT) : tmp;
  fs.mkdirSync(path.join(work, 'designs'), { recursive: true }); fs.mkdirSync(path.join(work, 'bakes'), { recursive: true });
  try {
    const cases = await makeCases(path.join(work, 'designs'));
    pack(path.join(tmp, 'editor'));
    const b = await bake(path.join(tmp, 'editor'), path.join(work, 'bakes'), cases.map((c) => c.file), path.join(tmp, 'runner.json'));
    const res = (b.json && b.json.results) || [];
    const bakeOf = (c) => res.find((r) => r.file === c.file) || {};
    for (const c of cases) {
      const r = bakeOf(c), f = path.join(work, 'bakes', c.name + '.orbtheme');
      if (c.refuse) { ok(typeof r.bake === 'string' && c.refuse.test(r.bakeKey || '') && !fs.existsSync(f), c.name + ': a picture that cannot be drawn refuses the bake in words, by its entry (' + r.bakeKey + ')', r.bakeKey + ': ' + r.bake); continue; }
      ok(typeof r.bake === 'number' && fs.existsSync(f), c.name + ': the hosted editor bakes it', typeof r.bake === 'number' ? r.bake + ' B' : r.bake || b.log.slice(-300));
      if (fs.existsSync(f)) c.bake = f;
    }
    /* A bake is the design's alone (2026-11-22: Skeleton baked after other designs in one session
     * came out ~2 KB different from Skeleton baked alone): every case is baked again in one session
     * in the reverse order (each after the cases it followed now before it), and alone (the first
     * case of the first session, the last of the second), and its geometry and art regions must be
     * byte for byte the first session's. The header's own time and serial words are not compared. */
    if (!ONLY && !args('design').length) {
      const again = cases.filter((c) => c.bake).reverse(), dir2 = path.join(tmp, 'bakes-again');
      fs.mkdirSync(dir2, { recursive: true });
      await bake(path.join(tmp, 'editor'), dir2, again.map((c) => c.file), path.join(tmp, 'runner2.json'));
      const regions = (f) => { const b = fs.readFileSync(f), w = (i) => b.readUInt32LE(i * 4); return Buffer.concat([b.subarray(w(4), w(4) + w(5)), b.subarray(w(13), w(13) + w(7))]); };
      const moved = again.filter((c) => { const f2 = path.join(dir2, c.name + '.orbtheme'); return !fs.existsSync(f2) || !regions(c.bake).equals(regions(f2)); }).map((c) => c.name);
      ok(!moved.length, 'every bake is the same bytes baked alone, first or after the others in one session (' + again.length + ' designs, reverse order)', moved.join(', ') || 'all identical');
    }
    for (const c of cases.filter((x) => x.sameBytesAs && x.bake)) {
      const o = cases.find((x) => x.name === c.sameBytesAs), rg = (f) => { const b = fs.readFileSync(f), w = (i) => b.readUInt32LE(i * 4); return Buffer.concat([b.subarray(w(4), w(4) + w(5)), b.subarray(w(13), w(13) + w(7))]); };
      ok(!!o && !!o.bake && rg(c.bake).equals(rg(o.bake)), c.name + ': the same geometry and art bytes as ' + c.sameBytesAs, o && o.bake ? rg(c.bake).length + ' B' : 'no bake of ' + c.sameBytesAs);
    }
    /* --scramble: the same cases baked by an editor whose words (the clock's and the kit's) are all
     * hostile — right-to-left and emoji, a second locale beside them — must come out with the same
     * geometry and art regions byte for byte, and the same design once its `made` stamp is set aside */
    /* and the depth table (P2-1) cannot reach one either: the scrambled run twice, once with every
     * field as shallow as the lint allows (each pane's first five in Look, the rest in Fine-tune),
     * once with every field in Watchmaker (each pane's entry empty) */
    const depths = SCRAMBLE ? depthVariants(path.join(tmp, 'editor', 'clock-depth.js')) : [];
    for (const dv of depths) {
      const ed2 = path.join(tmp, 'editor-scrambled-' + dv.name), rt2 = path.join(tmp, 'runtime-scrambled-' + dv.name), dir3 = path.join(tmp, 'bakes-scrambled-' + dv.name);
      copyTree(path.join(tmp, 'editor'), ed2); copyTree(RUNTIME, rt2); fs.mkdirSync(dir3, { recursive: true });
      fs.writeFileSync(path.join(ed2, 'clock-depth.js'), dv.text);
      const words = fs.readdirSync(ed2).filter((n) => /-words\.en\.js$/.test(n));
      words.forEach((n) => scrambleFile(path.join(ed2, n), 'de'));
      scrambleFile(path.join(rt2, 'studio@1', 'words.en.js'), 'de');
      ok(words.length >= 1, '--scramble (' + dv.name + '): the packed editor carries its words file (' + words.join(', ') + ')');
      const lint = spawnSync(process.execPath, [path.join(RUNTIME, '_selftest', 'data-lint.js')].concat(words.map((n) => path.join(ed2, n)), [path.join(rt2, 'studio@1', 'words.en.js'), path.join(ed2, 'clock-depth.js')]), { encoding: 'utf8' });
      ok(lint.status === 0, '--scramble (' + dv.name + '): the hostile words and the depth table are lint-valid, so only the lint could have stopped them', (lint.stdout || '').split('\n').filter((l) => /FAIL/.test(l)).slice(0, 3).join(' | '));
      const sb = await new Promise((resolve) => {
        const child = spawn(process.execPath, [path.join(RUNTIME, '_runner', 'migrate.js'), '--runtime', rt2, '--editor', ed2,
          '--chrome', CHROME, '--bake', dir3, '--json', path.join(tmp, 'runner3.json'), '--timeout', '900'].concat(cases.map((c) => c.file)), { stdio: ['ignore', 'pipe', 'pipe'] });
        let log = ''; child.stdout.on('data', (d) => { log += d; }); child.stderr.on('data', (d) => { log += d; });
        child.on('exit', () => { let j = null; try { j = JSON.parse(fs.readFileSync(path.join(tmp, 'runner3.json'), 'utf8')); } catch (e) { /* the log says */ } resolve({ log, json: j }); });
      });
      const G = require(RP.BAKER);
      const regions = (f) => { const b = fs.readFileSync(f), w = (i) => b.readUInt32LE(i * 4); return Buffer.concat([b.subarray(w(4), w(4) + w(5)), b.subarray(w(13), w(13) + w(7))]); };
      const designOf = (f) => { const d = G.readDesign3(new Uint8Array(fs.readFileSync(f))); if (!d.design) throw new Error(d.why); const doc = JSON.parse(Buffer.from(d.design).toString('utf8')); delete doc.made; return JSON.stringify(doc); };
      const res3 = (sb.json && sb.json.results) || [];
      for (const c of cases) {
        const f3 = path.join(dir3, c.name + '.orbtheme'), r3 = res3.find((r) => r.file === c.file) || {};
        if (c.refuse) { ok(typeof r3.bake === 'string' && c.refuse.test(r3.bakeKey || '') && !fs.existsSync(f3), c.name + ' (' + dv.name + '): with every word scrambled it still refuses, by its entry (' + r3.bakeKey + ')', r3.bakeKey + ': ' + r3.bake); continue; }
        if (!c.bake) continue;
        ok(fs.existsSync(f3) && regions(c.bake).equals(regions(f3)), c.name + ' (' + dv.name + '): scrambled words, the same geometry and art bytes', fs.existsSync(f3) ? regions(f3).length + ' B' : (r3.bake || sb.log.slice(-300)));
        if (fs.existsSync(f3)) {
          let same = false, why = '';
          try { same = designOf(c.bake) === designOf(f3); } catch (e) { why = e.message; }
          ok(same, c.name + ' (' + dv.name + '): and the same design, its made stamp aside', why);
        }
      }
    }
    const shown = await compare(cases.filter((c) => c.bake));
    for (const s of shown) {
      if (s.error) { ok(false, s.name + ': the page compared it', s.error.slice(0, 400)); continue; }
      const c = cases.find((x) => x.name === s.name), st = s.stats;
      if (OUT) fs.writeFileSync(path.join(work, s.name + '-sheet.png'), Buffer.from(s.sheet.split(',')[1], 'base64'));
      const tag = st.offPct + '% of the dial off, ' + st.handOffPct + '% of the hands, mean ' + st.mean + ', art bank ' + s.artSize + ' B';
      console.log('     ' + s.name + ': ' + tag + (s.unposed.length ? ', rows not posed: ' + s.unposed.join(',') : ''));
      // what each hand costs the orb: its row's plane (the bake cost greg's rule asks for)
      console.log('       hand rows: ' + s.rows.map((r) => r.src + ' ' + r.w + 'x' + r.h + ' (' + (r.w * r.h * 3) + ' B)').join(', '));
      if (c && (c.words || (c.own && s.words.labels.length))) console.log('       words: fonts ' + s.words.fonts.join('; ') + ' | fixed-set cells ' + s.words.picks.join('; ') + ' | labels ' + s.words.labels.join('; '));
      // a glyph label's panel is plate paint (a band), so the label ships none: an empty frame,
      // not its box of clear texels (the orb composes onto a cleared plane, orb_label_panel)
      if (c && c.words) ok(s.words.panels.length > 0 && s.words.panels.every((n) => n === 0), s.name + ': its glyph labels ship no panel (an empty frame each)', 'panels ' + s.words.panels.join(', ') + ' B');
      ok(!s.lost.length, s.name + ': the editor drew every picture it names', s.lost.join(','));
      ok(st.offPct <= MAX_OFF_PCT && st.mean <= MAX_MEAN, s.name + ': the baked dial looks as the editor draws it', tag);
      if (c && c.offMax != null) ok(st.offPct <= c.offMax, s.name + ': within ' + c.offMax + '% of the dial off (the aperture\u2019s frame rides its tiles)', tag);
      /* a design whose movement draws no hand at all (Orbit: three rings read at an index) may
       * have no hand texels to hold; one that draws hands must show them, or a hand drawn nowhere
       * passes. Whatever the hands layer does carry (Rink's turning rings) is held all the same. */
      if (c && c.noHands) ok(s.hands === 0, s.name + ': the editor draws no hand on it (the case the hand check must pass without hand texels)', s.hands + ' hands');
      ok((s.hands === 0 || st.handPx > 0) && st.handOffPct <= MAX_HAND_OFF_PCT, s.name + ': and so do its hands' + (s.hands === 0 ? ' (it draws none)' : ''), tag);
      if (c && c.sameShadowsAs) {
        const o = shown.find((x) => x.name === c.sameShadowsAs);
        ok(!!o && s.shadows.length > 0 && JSON.stringify(s.shadows) === JSON.stringify(o.shadows), s.name + ': its shadow rows are ' + c.sameShadowsAs + '\u2019s, sizes and bytes, recoloured',
          JSON.stringify(s.shadows) + ' vs ' + JSON.stringify(o && o.shadows));
      }
      if (c && c.sameRowsAs) {
        /* clock-yes 20 (Y2) and 21 (Y3): a glow behind the print and a picture's adjustments are
         * both plate paint on plates that exist — the row table is the twin's row for row and the
         * pace the editor quotes is its equal, and the texels they move (the page renders the
         * same design without the glow or the Adj field) lie inside the host face's disc. The art
         * bank moves by the glowing or adjusted plates' bytes: reported, with the re-encode of an
         * adjusted picture allowed to run either way (it can compress smaller than a blurred,
         * washed one plainly did). */
        const o = shown.find((x) => x.name === c.sameRowsAs), oc = cases.find((x) => x.name === c.sameRowsAs);
        const what = c.adjusted ? 'the adjustments' : 'a glow';
        const tab = (q) => JSON.stringify(q.rows.map((r) => [r.src, r.w, r.h, r.order, r.pivot, r.ink]));
        ok(!!o && tab(s) === tab(o), s.name + ': its row table is ' + c.sameRowsAs + '\u2019s row for row: ' + what + ' is plate paint, not a new plane',
          o ? s.rows.length + ' rows vs ' + o.rows.length : 'no ' + c.sameRowsAs + ' shown');
        ok(!!oc && JSON.stringify(c.pace) === JSON.stringify(oc.pace), s.name + ': and its pace is ' + c.sameRowsAs + '\u2019s, the same plates the seconds sweep crosses',
          JSON.stringify(c.pace) + ' vs ' + JSON.stringify(oc && oc.pace));
        const g = o ? s.artSize - o.artSize : 0;
        if (s.probe) console.log('       ' + (c.adjusted ? 'adjustments' : 'glow') + ': art bank ' + s.artSize + ' B vs ' + o.artSize + ' B plain (' + (g >= 0 ? '+' : '') + g + ' B, ' + (100 * g / o.artSize).toFixed(1) + '%), texels moved ' + s.probe.inN + ' inside the host disc (r=' + s.probe.disc[2] + '), ' + s.probe.outN + ' outside, strongest ' + s.probe.inMax);
        ok(!!s.probe && s.probe.outN === 0, s.name + ': ' + what + ' lie inside the host face\u2019s disc: no texel outside it changes',
          s.probe ? 'inside ' + s.probe.inN + ', outside ' + s.probe.outN + ' (strongest outside ' + s.probe.outMax + ')' : 'the page probed nothing');
        ok(!!s.probe && s.probe.inN > 0 && Math.abs(g) < s.artSize * (c.adjusted ? 0.25 : 0.15), s.name + ': ' + (c.adjusted ? 'they move the plate they stand on, and the bank moves by that plate\u2019s pixels only' : 'it lights the plate, and the bank grows by that plate\u2019s pixels only'),
          s.probe ? (g >= 0 ? '+' : '') + g + ' B (' + (100 * g / o.artSize).toFixed(1) + '%)' : 'no probe');
      }
      if (c && (c.crt || c.overlay)) {
        // the glass plane as baked, against the same dial without (drawn): CRT lines are dark bands
        // at the spacing down the dial's centre; an overlay is texels the plain glass did not carry
        const o = shown.find((x) => x.name === 'drawn'), g = s.glass, g0 = o && o.glass;
        ok(!!g && g.w === 466 && g.h === 466, s.name + ': the bake carries the glass plane (466 px, the OS\u2019s slot 1)', g ? g.w + 'x' + g.h + ', ' + g.bytes + ' B' : 'no glass plane');
        if (g && g0 && c.crt) {
          const sp = c.crt.spacing, band = g.prof.map((v, y) => v - g0.prof[y]), inside = band.slice(40, 426);
          let best = -1, bestPh = 0;
          for (let ph = 0; ph < sp; ph++) { let t = 0, n = 0; inside.forEach((v, i) => { if ((i + 40) % sp === ph) { t += v; n++; } }); if (t / n > best) { best = t / n; bestPh = ph; } }
          const off = inside.filter((v, i) => (i + 40) % sp !== bestPh), offMean = off.reduce((p, q) => p + q, 0) / off.length;
          console.log('       glass plane: lines every ' + sp + ' px from y ' + bestPh + ', alpha ' + best.toFixed(1) + ' on a line vs ' + offMean.toFixed(1) + ' between, ' + g.inked + ' inked texels (' + (g0 ? g0.inked : '?') + ' without)');
          ok(best > 100 && best - offMean > 80 && bestPh === 0, s.name + ': the baked glass carries the lines, one every ' + sp + ' px from the top of the screen', 'line ' + best.toFixed(1) + ' vs between ' + offMean.toFixed(1) + ', phase ' + bestPh);
        }
        if (g && g0 && c.overlay) {
          console.log('       glass plane: ' + g.inked + ' inked texels vs ' + g0.inked + ' without the overlay');
          ok(g.inked > g0.inked + 2000, s.name + ': the baked glass carries the overlay', g.inked + ' vs ' + g0.inked);
        }
      }
      if (c && c.under) {
        // the small dial's hand under the centre's: below them in the engine's order and in the bake's rungs
        const doc = JSON.parse(fs.readFileSync(c.file, 'utf8')), ids = {};
        (doc.design.comps || []).filter((x) => x.type === 'hand' && (x.host || 'dial') === 'dial').forEach((x) => { ids[x.shows] = String(x.id); });
        const ho = s.handOrder.map(String), at = ho.indexOf(c.under);
        ok(at >= 0 && at < ho.indexOf(ids.hour) && at < ho.indexOf(ids.minute), s.name + ': the editor draws the small dial\u2019s hand under the centre hands', ho.join(' < '));
        const rung = (src) => s.rows.filter((r) => r.src === src).map((r) => r.order);
        ok(Math.max(...rung('second')) < Math.min(...rung('hour12'), ...rung('minute')), s.name + ': and the bake puts its row under theirs',
          'second ' + rung('second') + ', hour ' + rung('hour12') + ', minute ' + rung('minute'));
      }
      if (c && (c.pictures || c.gen || c.name === 'styled')) {
        // the trim: a centre picture hand's or generated/outlined hand's plane is its ink at drawn
        // size and a 1 px margin, no square (a sub-dial's pointer rows are the baker's own crop)
        const pic = s.rows.filter((r) => (c.styled ? r.src === 'hour12' : r.src === 'hour12' || r.src === 'minute'));
        const loose = pic.filter((r) => !r.ink || r.ink[0] > 2 || r.ink[1] > 2 || r.w - r.ink[2] > 2 || r.h - r.ink[3] > 2 || (r.w === r.h && r.w >= 300));
        ok(pic.length === (c.styled ? 1 : 2) && !loose.length, s.name + ': each ' + (c.pictures ? 'picture' : 'drawn-from-numbers or outlined') + ' hand ships trimmed to its ink', pic.map((r) => r.src + ' ' + r.w + 'x' + r.h + ' ink ' + JSON.stringify(r.ink)).join('; '));
      }
    }
    console.log(fails ? 'RESULT: FAIL ' + fails + ' of ' + checked : 'RESULT: PASS  ' + checked + ' checks' + (OUT ? ' (sheets in ' + work + ')' : ''));
  } catch (e) {
    console.log('FAIL threw ' + (e && e.stack || e)); fails++;
  } finally {
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) { /* tmp */ }
  }
  process.exit(fails ? 1 : 0);
})();
