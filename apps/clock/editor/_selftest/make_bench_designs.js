#!/usr/bin/env node
// make_bench_designs.js — the designs the orb bench steps load (docs/specs/clock-text-design.md
// §7 "Bench steps", docs/specs/hand-gen-design.md "Bench steps"), written into bench/:
//
//   text-0-plain        the reference: Sectional's dial and hands, no words
//   text-a-seconds      + a digital clock with seconds (%H:%M:%S), a glyph label written every second
//   text-b-glow         + the same label with a glow baked into its glyphs
//   text-c-arcdate      + a date round the bottom (%A %-d %B), a glyph label written once a day
//   proto-digits-images bench prototype 1: the time (%H:%M) as four digit images the clock picks
//   proto-digits-label  the same time as a glyph label the clock writes once a minute
//   proto-digits-seconds %H:%M:%S as six digit images (the units cell flips every second)
//   proto-digits-control  proto-digits-images made through the panel's Time as digits row (Z1-F1)
//   proto-0-glass       Sectional with a domed glass (the glass row the orb already draws)
//   proto-crt           + CRT screen lines in that glass
//   proto-glare-light   + a photo's light as glare in that glass
//   proto-glare-asis    + the photo itself as glare in that glass
//   hand-0-plain        Skeleton as the shelf ships it
//   hand-a-outlined     Skeleton with its small-dial seconds hand outlined (2.5 px)
//
//   node make_bench_designs.js            write them
//   node make_bench_designs.js --check    exit 1 when a file is not what this writes
//
// Each pair differs in one thing, so the bench's frame time (mean, p95, the fps held) and its
// PSRAM read the cost of that one thing. Bake them like any design (the hub's Rebake, or
// `node bake-parity.js --design bench/<name>.orbdesign --out <dir>` for the .orbtheme).
'use strict';
const fs = require('fs');
const path = require('path');
require('./headless-stub.js');
const E = global.WatchEngine, G = global.GorbBake;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
const Comp = global.ClockLogic(DCLogic);
const ROOT = path.join(__dirname, '..', '..', '..', '..');
const OUT = path.join(__dirname, 'bench');
const ej = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'editor.json'), 'utf8'));

async function docOf(key, edit, name, st, press) {
  const P = E.PRESETS[key], it = new Comp({});
  it.ready = true; it.rendering = false;
  Object.assign(it.state, { dial: key, playing: false, hidden: {}, cfg: { ...(P.cfg || {}) }, train: P.train || 'classic',
    caseStyle: P.caseStyle || 'polished', caseMetal: P.caseMetal || 'auto', caseOpen: 221.5, glassStyle: P.glassStyle || 'domed', themeName: name }, st || {});
  // the template as schema 4 reads it (E1/E2: every hand its own look, every sub-dial its own drop)
  const d = JSON.parse(JSON.stringify(it.preset(key).design)); if (edit) edit(d);
  it.state.designs = { [key]: E.canonDesign(d) };
  // `press` is the editor's own write rather than a field this file typed: it runs the part's patch
  // through setComp, exactly as the panel's row does, so a design that claims a control's value is
  // one the control can really make (canonDesign included, which deletes what it will not hold).
  if (press) press(it);
  const doc = Object.assign({ format: 'wc-design', schema: ej.schema, app: 'clock' }, await it.designContent(false));
  delete doc.made;
  return doc;
}
// a photo for the glare prototype: soft window light (two bright panes and a lamp) on dark,
// drawn here so the bench needs no artwork; 233 x 233, upscaled by the cover fit like a photo
const zlib = require('zlib');
function png(w, h, px) {
  const CRC = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; CRC[n] = c >>> 0; }
  const crc32 = (b) => { let c = 0xffffffff; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  const raw = Buffer.alloc((w * 4 + 1) * h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const v = px(x, y), o = y * (w * 4 + 1) + 1 + x * 4; raw[o] = v[0]; raw[o + 1] = v[1]; raw[o + 2] = v[2]; raw[o + 3] = 255; }
  const chunk = (t, d) => { const l = Buffer.alloc(4); l.writeUInt32BE(d.length); const td = Buffer.concat([Buffer.from(t), d]); const c = Buffer.alloc(4); c.writeUInt32BE(crc32(td)); return Buffer.concat([l, td, c]); };
  const ih = Buffer.alloc(13); ih.writeUInt32BE(w, 0); ih.writeUInt32BE(h, 4); ih[8] = 8; ih[9] = 6;
  return 'data:image/png;base64,' + Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ih), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]).toString('base64');
}
const GLARE_PHOTO = { id: 'bench-glare', name: 'window-light.png', mime: 'image/png', kind: 'png', dataUrl: png(233, 233, (x, y) => {
  const pane = (cx, cy, w, h) => Math.max(0, 1 - Math.max(Math.abs(x - cx) / w, Math.abs(y - cy) / h)) ** 0.6;
  const lamp = Math.exp(-((x - 180) ** 2 + (y - 190) ** 2) / 300);
  const v = Math.min(1, 0.9 * pane(70, 60, 28, 40) + 0.8 * pane(125, 60, 28, 40) + 0.7 * lamp + 0.04);
  return [Math.round(255 * v), Math.round(245 * v), Math.round(225 * v)];
}) };
const DIGITS = { id: 'p1', type: 'flare', host: 'dial', angle: 180, dist: 80, size: 16, icon: 'datetext', fmt: '%H:%M', color: '#ffffff', bg: '#102030', bgW: 1.4, bgH: 1.4, bgR: 6 };
const SECONDS = { id: 'b1', type: 'flare', host: 'dial', angle: 180, dist: 85, size: 10, icon: 'datetext', fmt: '%H:%M:%S', color: '#9ff2b6', bg: '#102018', bgW: 1.6, bgH: 1.8, bgR: 4 };
const ARCDATE = { id: 'b2', type: 'flare', host: 'dial', angle: 180, dist: 150, size: 8, icon: 'datetext', fmt: '%A %-d %B', arc: true, color: '#ffffff', bg: '#203050', bgR: 6 };

(async () => {
  const out = {};
  out['text-0-plain'] = await docOf('sectional', null, 'Bench text plain');
  out['text-a-seconds'] = await docOf('sectional', (d) => d.comps.push(Object.assign({}, SECONDS)), 'Bench text seconds');
  out['text-b-glow'] = await docOf('sectional', (d) => d.comps.push(Object.assign({}, SECONDS, { glow: { color: '#9ff2b6', blur: 3, opacity: 0.85 } })), 'Bench text glow');
  out['text-c-arcdate'] = await docOf('sectional', (d) => d.comps.push(Object.assign({}, ARCDATE)), 'Bench text arc date');
  // bench prototype 1: the time as digits, as four digit images (timeDigits) and as a glyph label
  out['proto-digits-images'] = await docOf('sectional', (d) => d.comps.push(Object.assign({}, DIGITS, { timeDigits: true })), 'Bench digits images');
  out['proto-digits-label'] = await docOf('sectional', (d) => d.comps.push(Object.assign({}, DIGITS)), 'Bench digits label');
  out['proto-digits-seconds'] = await docOf('sectional', (d) => d.comps.push(Object.assign({}, DIGITS, { fmt: '%H:%M:%S', size: 12, timeDigits: true })), 'Bench digits seconds');
  // the same four digit images, reached the way an author reaches them: the panel's Time as digits
  // row (Z1-F1) writes this comp's timeDigits through setComp, so the bench loads a design the
  // control makes rather than one this file typed
  out['proto-digits-control'] = await docOf('sectional', (d) => d.comps.push(Object.assign({}, DIGITS)), 'Bench digits control', null, (it) => it.setComp('p1', { timeDigits: true }));
  // bench prototypes 2 and 3: against the same dial with its glass (a glass row the orb already draws)
  const GLASS = { glassStyle: 'domed' };
  out['proto-0-glass'] = await docOf('sectional', null, 'Bench glass', GLASS);
  out['proto-crt'] = await docOf('sectional', (d) => { d.crt = { strength: 0.35, spacing: 3, weight: 1 }; }, 'Bench CRT lines', GLASS);
  out['proto-glare-light'] = Object.assign(await docOf('sectional', (d) => { d.glare = { art: GLARE_PHOTO.id, mode: 'light', opacity: 0.45 }; }, 'Bench glare light', GLASS), { art: true, assets: [GLARE_PHOTO] });
  out['proto-glare-asis'] = Object.assign(await docOf('sectional', (d) => { d.glare = { art: GLARE_PHOTO.id, mode: 'asis', opacity: 0.35 }; }, 'Bench glare as is', GLASS), { art: true, assets: [GLARE_PHOTO] });
  const sk = G.readDesign3(new Uint8Array(fs.readFileSync(path.join(ROOT, 'tools', 'orb-manager', 'themes', 'skeleton.orbtheme'))));
  const skd = JSON.parse(Buffer.from(sk.design).toString('utf8'));
  delete skd.made;
  out['hand-0-plain'] = Object.assign({}, skd, { themeName: 'Bench hand plain' });
  const ho = JSON.parse(JSON.stringify(skd)), sub = (ho.design.comps || []).find((c) => c.type === 'hand' && (c.host || 'dial') !== 'dial');
  Object.assign(sub, { outline: { width: 2.5, color: '#101010' } });
  out['hand-a-outlined'] = Object.assign(ho, { themeName: 'Bench hand outlined' });
  const check = process.argv.includes('--check');
  let stale = 0;
  fs.mkdirSync(OUT, { recursive: true });
  for (const [n, d] of Object.entries(out)) {
    const f = path.join(OUT, n + '.orbdesign'), text = JSON.stringify(d, null, 1) + '\n';
    if (check) { if (!fs.existsSync(f) || fs.readFileSync(f, 'utf8') !== text) { stale++; console.log('stale: bench/' + n + '.orbdesign'); } }
    else fs.writeFileSync(f, text);
  }
  console.log(check ? (stale ? stale + ' bench design(s) stale: run make_bench_designs.js' : 'bench designs current (' + Object.keys(out).length + ')') : 'wrote ' + Object.keys(out).length + ' bench designs into bench/');
  process.exit(stale ? 1 : 0);
})();
