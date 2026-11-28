#!/usr/bin/env node
// make_preset_designs.js — every template the clock's start sheet offers, written as the design
// the editor makes when it is started from that template and saved under the template's own name
// (owner 2026-11-28: the site publishes them as the owner's shared designs).
//
//   node make_preset_designs.js <out dir> [--with-start]
//
// One <key>.orbdesign per preset in watch-engine.js's PRESETS, named after the template's display
// name in clock-templates.en.js (Regulator, Open tourbillon, …) — the start sheet's own words, the
// name a person's Save would file it under. `skeleton` is left out: the shelf already ships it
// (tools/orb-manager/themes/skeleton.orbtheme). The recommended start (`plain`, "A plain clock")
// is not a finished watch and is written only with --with-start. The design is written exactly as
// make_bench_designs.js writes one: the composer started on the template, its design canonical,
// `designContent(false)` with the made stamp dropped. Bake each with
// `node bake-parity.js --design <file> --out <dir>` (tools/bake_clock_presets.py does all of them).
//
// Prints one line per design with its fit (the live rows against the dial's cap, the editor's fit
// verdict), then a JSON line {"presets": [...]} naming key, name, file, rows, cap and fits.
'use strict';
const fs = require('fs');
const path = require('path');
require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
require('../clock-templates.en.js');
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
const Comp = global.ClockLogic(DCLogic);
const ej = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'editor.json'), 'utf8'));
const T = (global.window || global).OrbData['templates:clock@en'];

const SHELF = new Set(['skeleton']);

async function docOf(key, name) {
  const P = E.PRESETS[key], it = new Comp({});
  it.ready = true; it.rendering = false;
  Object.assign(it.state, { dial: key, playing: false, hidden: {}, cfg: { ...(P.cfg || {}) }, train: P.train || 'classic',
    caseStyle: P.caseStyle || 'polished', caseMetal: P.caseMetal || 'auto', caseOpen: 221.5, glassStyle: P.glassStyle || 'domed', themeName: name });
  it.state.designs = { [key]: E.canonDesign(JSON.parse(JSON.stringify(it.preset(key).design))) };
  const doc = Object.assign({ format: 'wc-design', schema: ej.schema, app: 'clock' }, await it.designContent(false));
  delete doc.made;
  // the editor's fit verdict's first input (clock-host.js fit, OrbTheme.fit): the live rows against
  // the dial's cap — over the cap is "Too many live layers for the orb"
  const S = (global.window || global).OrbStack, inp = it.stackInput();
  const fit = S && inp ? S.rowCount(inp) : null;
  return { doc, fit };
}

(async () => {
  const argv = process.argv.slice(2);
  const withStart = argv.includes('--with-start');
  const rest = argv.filter((a) => a !== '--with-start');
  if (rest.length !== 1 || rest[0].startsWith('-')) {
    console.log('usage: make_preset_designs.js <out dir> [--with-start]');
    process.exit(2);
  }
  const out = path.resolve(rest[0]);
  fs.mkdirSync(out, { recursive: true });
  const made = [];
  for (const key of Object.keys(E.PRESETS)) {
    if (SHELF.has(key) || (key === T.recommend && !withStart)) continue;
    const words = T.names[key];
    if (!words || typeof words.name !== 'string' || words.name === '') {
      console.log('refused: the preset ' + key + ' has no display name in clock-templates.en.js');
      process.exit(1);
    }
    const { doc, fit } = await docOf(key, words.name);
    if (!fit) {
      console.log('refused: ' + key + ': the stack model did not load, so its fit cannot be read');
      process.exit(1);
    }
    if (doc.themeName !== words.name) {
      console.log('refused: ' + key + ' came out named ' + JSON.stringify(doc.themeName) + ', not ' + JSON.stringify(words.name));
      process.exit(1);
    }
    const file = path.join(out, key + '.orbdesign');
    fs.writeFileSync(file, JSON.stringify(doc, null, 1) + '\n');
    made.push({ key, name: words.name, file, start: key === T.recommend, rows: fit.rows, cap: fit.cap, fits: !fit.over });
    console.log('wrote ' + key + '.orbdesign  ' + words.name + '  ' + fit.rows + ' of ' + fit.cap + ' live rows' + (fit.over ? '  OVER: does not fit an orb' : ''));
  }
  console.log(JSON.stringify({ presets: made }));
  process.exit(0);
})().catch((e) => { console.log('failed: ' + (e && e.stack || e)); process.exit(1); });
