#!/usr/bin/env node
// make_bench_designs.js — the designs the orb bench steps load (docs/specs/clock-text-design.md
// §7 "Bench steps", docs/specs/hand-gen-design.md "Bench steps"), written into bench/:
//
//   text-0-plain        the reference: Sectional's dial and hands, no words
//   text-a-seconds      + a digital clock with seconds (%H:%M:%S), a glyph label written every second
//   text-b-glow         + the same label with a glow baked into its glyphs
//   text-c-arcdate      + a date round the bottom (%A %-d %B), a glyph label written once a day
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

async function docOf(key, edit, name) {
  const P = E.PRESETS[key], it = new Comp({});
  it.ready = true; it.rendering = false;
  Object.assign(it.state, { dial: key, playing: false, hidden: {}, hands: 'auto', handFinish: 'auto', cfg: { ...(P.cfg || {}) }, train: P.train || 'classic',
    caseStyle: P.caseStyle || 'polished', caseMetal: P.caseMetal || 'auto', caseOpen: 221.5, glassStyle: P.glassStyle || 'domed', themeName: name });
  const d = JSON.parse(JSON.stringify(P.design)); if (edit) edit(d);
  it.state.designs = { [key]: E.canonDesign(d) };
  const doc = Object.assign({ format: 'wc-design', schema: ej.schema, app: 'clock' }, await it.designContent(false));
  delete doc.made;
  return doc;
}
const SECONDS = { id: 'b1', type: 'flare', host: 'dial', angle: 180, dist: 85, size: 10, icon: 'datetext', fmt: '%H:%M:%S', color: '#9ff2b6', bg: '#102018', bgW: 1.6, bgH: 1.8, bgR: 4 };
const ARCDATE = { id: 'b2', type: 'flare', host: 'dial', angle: 180, dist: 150, size: 8, icon: 'datetext', fmt: '%A %-d %B', arc: true, color: '#ffffff', bg: '#203050', bgR: 6 };

(async () => {
  const out = {};
  out['text-0-plain'] = await docOf('sectional', null, 'Bench text plain');
  out['text-a-seconds'] = await docOf('sectional', (d) => d.comps.push(Object.assign({}, SECONDS)), 'Bench text seconds');
  out['text-b-glow'] = await docOf('sectional', (d) => d.comps.push(Object.assign({}, SECONDS, { glow: { color: '#9ff2b6', blur: 3, opacity: 0.85 } })), 'Bench text glow');
  out['text-c-arcdate'] = await docOf('sectional', (d) => d.comps.push(Object.assign({}, ARCDATE)), 'Bench text arc date');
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
