#!/usr/bin/env node
// The clock's words, walked (clock-bench-phase1-design §4.5 layer 2, P1-3): every preset, on every
// tab, with every part selected in turn, draws no missing key (‹key›) and no unfilled placeholder;
// every member of every family (comp, cadence, path, hand, layer) has its words; the fields the
// clock labels in words carry their key; and once every value is reworded to nonsense the same
// walk still draws, the inherit links still follow the dial, and the Match dial swatch still
// reads as the dial's colour.
//
//   node headless-words.test.js
'use strict';
const S = require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
DCLogic.prototype.forceUpdate = function () { };
const Comp = global.ClockLogic(DCLogic);
const W = OrbStudio.words('clock'), D = window.OrbData;

const mount = (dial) => {
  const it = new Comp({});
  it.ready = true; it.rendering = false; it.budget = () => ({ fps: 8, dev: { pace: 8, cross: 0, cov: 0, why: '' } });
  it.state.dial = dial; it.state.playing = false; it.state.hidden = {};
  it.state.designs = { [dial]: E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS[dial].design))) };
  return it;
};
// every string a renderVals answer carries, a few levels down (functions and designs aside)
const strings = (v, out, depth) => {
  out = out || []; depth = depth == null ? 6 : depth;
  if (typeof v === 'string') out.push(v);
  else if (v && typeof v === 'object' && depth > 0) {
    for (const k of Object.keys(v)) { if (k === 'design' || k === 'designs' || typeof v[k] === 'function') continue; strings(v[k], out, depth - 1); }
  }
  return out;
};
// the walk: each preset, each tab, nothing selected and then each part; what it drew
function walk() {
  const drawn = [], fields = [], rows = [];
  for (const dial of Object.keys(E.PRESETS)) {
    const it = mount(dial);
    const comps = it.design().comps || [];
    for (const [tab] of it.TABS) {
      const sels = [{ sel: null, selKind: null }].concat(comps.map((c) => ({ sel: c.id, selKind: c.type === 'hand' ? 'hand' : 'comp' })));
      for (const x of sels) {
        if (x.sel && tab !== 'comps' && tab !== 'hands') continue;
        Object.assign(it.state, { tab, step: null }, x);
        let v;
        try { v = it.renderVals(); } catch (e) { drawn.push('THREW ' + dial + '/' + tab + ': ' + e.message); continue; }
        drawn.push(...strings(v));
        (v.fields || []).concat(v.handRows || [], v.selFields || []).forEach((f) => { if (f && typeof f === 'object') fields.push(f); });
        (v.stackRows || []).forEach((r) => { if (r && typeof r === 'object') rows.push(r); });
      }
    }
  }
  return { drawn, fields, rows };
}

// ---- the words as they are
const A = walk();
const threw = A.drawn.filter((t) => /^THREW /.test(t));
ok(!threw.length, 'every preset draws every tab, and every part selected', threw.slice(0, 3).join(' | '));
const marks = [...new Set(A.drawn.filter((t) => /‹[a-z0-9.-]+›/.test(t)))];
ok(!marks.length && !OrbStudio.words.missing().length, 'no missing key drawn anywhere', marks.slice(0, 5).join(' | ') + ' ' + OrbStudio.words.missing().slice(0, 5).join(', '));
const holes = [...new Set(A.drawn.filter((t) => /\{[a-z]+\}/.test(t)))];
ok(!holes.length, 'no placeholder left unfilled', holes.slice(0, 5).join(' | '));
// the families: every member of the engine tables the code walks has its words
const fam = OrbStudio.words.families();
for (const f of ['comp', 'cadence', 'path', 'hand', 'layer']) {
  const keys = fam[f] || [];
  const lacking = keys.filter((k) => !W.has(k));
  ok(keys.length > 0 && !lacking.length, 'the ' + f + ' family: every member has its words (' + keys.length + ')', lacking.join(', '));
}
// P1-5 (§3.4): the owner words took the part names, so the engine's own name rides along as a
// grey tag wherever a part speaks -- on its card in the catalogue and on its row in Layers.
const reworded = Object.keys(E.COMP_TYPES).filter((t) => W('comp.' + t) !== E.COMP_TYPES[t]);
ok(reworded.length === Object.keys(E.COMP_TYPES).length,
  'the comp family reads as the owner’s words, not the engine’s names', reworded.join(', '));
const etags = [...new Set(A.rows.filter((r) => r.isRow && r.etag).map((r) => r.etag))];
ok(etags.length > 0 && etags.every((t) => Object.values(E.COMP_TYPES).includes(t)),
  'the Layers panel draws the engine’s name in grey beside each reworded part (' + etags.join(', ') + ')', etags.join(', '));
// every tag the owner's words left behind, each drawn where it belongs. Some of them need a
// state the walk never reaches -- a second hand on the railway, a see-through art slot --
// so one dial is driven through those states and the tags it draws are collected.
{
  const it = new Comp({});
  it.ready = true; it.rendering = false; it.budget = () => ({ fps: 8, dev: { pace: 8, cross: 0, cov: 0, why: '' } });
  it.state.dial = 'calendar'; it.state.playing = false; it.state.hidden = {};
  it.state.designs = { calendar: E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.calendar.design))) };
  const seen = new Set();
  const note = (v, d) => {
    if (typeof v === 'string') { if (v.length < 120) seen.add(v); return; }
    if (Array.isArray(v)) { if (d > 0) v.forEach((x) => note(x, d - 1)); return; }
    if (v && typeof v === 'object' && d > 0) for (const k of Object.keys(v)) { if (k === 'design' || k === 'designs' || typeof v[k] === 'function') continue; note(v[k], d - 1); }
  };
  const everyTab = () => { for (const [tab] of it.TABS) { it.state.tab = tab; it.state.step = null; it.state.sel = null; it.state.selKind = null; note(it.renderVals(), 8); } };
  everyTab();
  // a seconds hand on the railway: the cadence select wears the engine's name, not the owner's
  const secs = (it.design().comps || []).filter((c) => c.type === 'hand' && c.shows === 'second');
  ok(secs.length > 0, 'the drive finds a seconds hand to put on the railway');
  const sec = secs[0];
  it.state.tab = 'hands'; it.state.step = 'parts'; it.state.sel = sec && sec.id; it.state.selKind = 'hand';
  if (sec) it.setMotion(sec.id, { cadence: 'stop-to-go' });
  note(it.renderVals(), 8);
  // R6: fill the live rows to the cap so a refused card wears the rule's id in its grey tag
  it.setState({ step: 'parts', tab: 'comps', sel: null, selKind: null });
  let guard = 0;
  while (!it.renderVals().catOpts.some((c) => /\bR6\b/.test(c.tag || '')) && guard++ < 40) it.addComp('hand');
  note(it.renderVals(), 8);
  // a see-through colour in the dial's art, and a keyed blend on the plate's
  const d = it.state.designs.calendar;
  d.bgArt = d.sfArt = 'ui-art'; d.sfKey = '#112233'; d.surface = 'forged';
  d.bgFinishBlend = 'multiply'; d.bgFinishKey = '#c8322a';
  everyTab();
  const wantTags = ['R6', 'R8', 'Flare', 'Opening', 'Subdial', 'Wheel', 'Cutout', 'Index', 'Rendered display', 'Stop-to-go', 'Clear within', 'Solid beyond', 'Key tolerance'];
  const missing = wantTags.filter((t) => ![...seen].some((s) => new RegExp('\\b' + t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\b').test(s)));
  ok(!missing.length, 'the owner’s words leave the engine’s and rules’ tags drawn: ' + wantTags.join(', '), missing.join(', '));
  // and the refused row tells the cap and the next row's number, in the owner's words
  const rc = window.OrbStack.rowCount(it.stackInput());
  const card = it.renderVals().catOpts.find((c) => /\bR6\b/.test(c.tag || '') && c.label === '+ Hand');
  ok(!!card && rc.rows >= rc.cap, 'R6: the row the cap refuses carries the rule in its tag', JSON.stringify(rc));
  ok(!!card && card.blurb === W('clock.r6-one-more-live-row-would-pass-the', { cap: rc.cap, next: rc.rows + 1 })
    && !/\{/.test(card.blurb), 'R6: and it says the cap and the next row, filled', card && card.blurb);
}
const keyed = A.fields.filter((f) => f.key), clockKeyed = keyed.filter((f) => /^clock\./.test(f.key));
ok(clockKeyed.length > 200, 'the fields the clock labels in words carry their key (' + clockKeyed.length + ' keyed rows)');
const entryOf = (k) => D['words:clock@en'][k] || D['words:kit@en'][k] || {};
const plain = keyed.filter((f) => !/\{[a-z]+\}/.test(JSON.stringify(entryOf(f.key).text || '')));
const off = plain.filter((f) => W(f.key) !== f.label);
ok(keyed.every((f) => W.has(f.key)) && !off.length, 'and each keyed row reads its key’s words', off.slice(0, 4).map((f) => f.key + '=' + JSON.stringify(f.label)).join(', '));
// P1-4 (owner ruling Q8): every field the clock draws has a key, so a translation can reach it
const unkeyed = [...new Set(A.fields.filter((f) => (f.isRow || f.isHead) && f.label && typeof f.label === 'string' && !f.key).map((f) => f.label))];
ok(!unkeyed.length, 'every field the clock draws has a words key', unkeyed.length + ': ' + unkeyed.join(' | '));
// P1-4: every refusal the clock builds carries a code its words file holds (the helper aside)
{
  const fs = require('fs'), path = require('path'), ED = path.join(__dirname, '..');
  const files = ['clock-logic.js', 'clock-host.js', 'stack.js', 'sound-engine.js', 'watch-engine.js'];
  const bare = [], codes = [];
  for (const f of files) {
    const src = fs.readFileSync(path.join(ED, f), 'utf8');
    src.split('\n').forEach((l, i) => { if (/new Error\(/.test(l) && !/clockRefusal = /.test(l) && !/^\s*: Object\.assign\(new Error\(message\)/.test(l)) bare.push(f + ':' + (i + 1)); });
    for (const m of src.matchAll(/clockRefusal\('([a-z0-9.-]+)'/g)) codes.push(m[1]);
  }
  ok(!bare.length, 'the clock builds no Error but as a coded refusal', bare.join(', '));
  ok(codes.length >= 8 && codes.every((k) => W.has(k)), 'every clock refusal’s code is in clock-words.en.js (' + codes.length + ')', codes.filter((k) => !W.has(k)).join(', '));
  // and every key the clock's code names is held (a dynamic family key is checked as a family)
  const asked = new Set();
  for (const f of files) for (const m of fs.readFileSync(path.join(ED, f), 'utf8').matchAll(/\bCW(?:\.label|\.hint)?\('([a-z0-9]+(?:\.[a-z0-9-]+)+)'/g)) if (!/[-.]$/.test(m[1])) asked.add(m[1]);   // 'clock.slot-' + k: a family
  const lacking = [...asked].filter((k) => !W.has(k));
  ok(asked.size > 900 && !lacking.length, 'every key the clock’s code names is in its words (' + asked.size + ')', lacking.slice(0, 8).join(', '));
}
const sws = A.fields.filter((f) => f.isSwatch);
ok(sws.length > 0, 'the walk meets swatch rows (' + sws.length + ', ' + sws.filter((f) => f.hasLink).length + ' linked)');
const linked = new Set(A.fields.filter((f) => f.hasLink && f.key).map((f) => f.key + ':' + f.linkText));
ok(linked.size > 0, 'some rows follow the dial or the defaults (' + linked.size + ')');

// ---- reworded: every value replaced by nonsense of the same shape
const reword = (v, i) => {
  if (v && typeof v === 'object') { const o = {}; Object.keys(v).forEach((k) => { o[k] = reword(v[k], i); }); return o; }
  return 'Zq' + i + ' ' + (String(v).match(/\{[a-z]+\}/g) || []).join(' ') + ' xv';
};
const orig = {};
for (const id of ['words:clock@en', 'words:kit@en']) {
  orig[id] = D[id];
  const o = {}; let i = 0;
  for (const [k, e] of Object.entries(D[id])) { o[k] = {}; for (const f of Object.keys(e)) o[k][f] = reword(e[f], i); i++; }
  D[id] = o;
}
const B = walk();
ok(!B.drawn.filter((t) => /^THREW /.test(t)).length, 'reworded: every preset still draws every tab and part');
ok(!B.drawn.some((t) => /‹[a-z0-9.-]+›/.test(t)) && !B.drawn.some((t) => /\{[a-z]+\}/.test(t)), 'reworded: no missing key and no unfilled placeholder');
const linkedB = new Set(B.fields.filter((f) => f.hasLink && f.key).map((f) => f.key));
ok([...linked].every((k) => linkedB.has(k.split(':')[0])), 'reworded: every row that followed the dial or the defaults still follows it', [...linked].filter((k) => !linkedB.has(k.split(':')[0])).slice(0, 4).join(', '));
// the Match dial swatch: every swatch row that followed the dial still does, its option read by k
const swA = new Set(A.fields.filter((f) => f.isSwatch && f.hasLink && f.key).map((f) => f.key));
const swB = new Set(B.fields.filter((f) => f.isSwatch && f.hasLink && f.key).map((f) => f.key));
ok(swA.size > 0 && [...swA].every((k) => swB.has(k)), 'reworded: the Match dial swatches still follow the dial (' + swA.size + ')', [...swA].filter((k) => !swB.has(k)).join(', '));
for (const id of Object.keys(orig)) D[id] = orig[id];

console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
