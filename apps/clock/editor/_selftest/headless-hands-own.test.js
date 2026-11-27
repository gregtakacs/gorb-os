#!/usr/bin/env node
'use strict';
// E1/E2/E3 (owner, 2026-11-26; ~/orb-bench/results-v193/FIX-BRIEF-editor.md): every hand is just a
// hand. The suite holds the schema 3 → 4 step to its promise -- every template and every stored
// design draws the same hands, twins and sub-dial drops before and after it -- and checks what the
// author gets in place of the hand set: a hand's own look and shadow, "Copy this look to…", the
// look a new hand starts with (and its tie-breaks), Moves on each hand, and the pace model pricing
// each actual shadow. The drag vectors (E3) are headless-motion's; the single sub-dial drop (E2)
// is headless-subdial's; the pixels are the Chrome identity proof's.
//
//   node headless-hands-own.test.js
const S = require('./headless-stub.js');
const fs = require('fs');
const path = require('path');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x === undefined ? '' : '  [' + x + ']')); if (!c) fails++; };
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
DCLogic.prototype.forceUpdate = function () { };
const Comp = global.ClockLogic(DCLogic), CWc = OrbStudio.words('clock');
const step = Comp.migrateHandsOwn;
const clone = (o) => JSON.parse(JSON.stringify(o));
const fixture = (n) => JSON.parse(fs.readFileSync(path.join(__dirname, '..', '_fixtures', n), 'utf8'));

// every shadow write a canvas sees, in order (the stub keeps no shadow state of its own)
const origGC = S.FakeCanvas.prototype.getContext;
S.FakeCanvas.prototype.getContext = function () {
  const ctx = origGC.apply(this, arguments);
  if (ctx.shLog) return ctx;
  ctx.shLog = [];
  for (const nm of ['shadowColor', 'shadowBlur', 'shadowOffsetX', 'shadowOffsetY']) {
    let v = ctx[nm];
    Object.defineProperty(ctx, nm, { configurable: true, get: () => v, set: (n) => { v = n; ctx.shLog.push([nm, n]); } });
  }
  return ctx;
};
const OPT = { finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 };
const AT = new Date(2026, 10, 26, 10, 9, 36, 250);
/* What a face draws for its hands and sub-dials, as data: each hand's record, its sprite's draw
 * log, its twin; the hands drawn with their shadows into one canvas; every sub-dial's shadow log. */
function drawn(F) {
  const hands = F.hands.map((h) => ({ id: h.id, kind: h.kind, x: h.x, y: h.y, len: h.len, wpx: h.wpx, capR: h.capR, cap: h.cap, flat: h.flat, fin: h.fin, marker: h.marker, trim: h.trim, h: h.h,
    sprite: h.sp && h.sp.c && h.sp.c.getContext ? { w: h.sp.c.width, h: h.sp.c.height, px: h.sp.px, py: h.sp.py, ops: h.sp.c.getContext('2d').ops, geom: h.sp.c.getContext('2d').geom } : null,
    twin: F.handShadow(h) }));
  const c = new S.FakeCanvas(466, 466), x = c.getContext('2d');
  F.drawHands(x, AT);
  return JSON.stringify({ hands, draws: x.draws, shLog: x.shLog, glass: F.glass.getContext('2d').shLog, subs: F.subLayers.map((l) => l.canvas.getContext('2d').shLog) });
}
const SH = ['shDist', 'shBlur', 'shOp', 'shColor', 'shMove', 'shRelief'];
// schema 3: the set's style and finish ('auto' = the template's), the shared shadow in the options
function face3(doc) {
  const P = E.template(doc.dial) || {}, c = doc.cfg || {}, o = Object.assign({}, OPT, { design: E.canonDesign(clone(doc.design)) });
  o.hands = doc.hands && doc.hands !== 'auto' ? doc.hands : P.hands; o.handFinish = doc.handFinish && doc.handFinish !== 'auto' ? doc.handFinish : P.handFinish;
  SH.forEach((k) => { if (c[k] !== undefined) o[k] = c[k]; });
  return E.face(o);
}
// schema 4: the document through the step; the options carry no shared shadow, only the light
function face4(doc) {
  const d = step(clone(doc)), P = E.template(doc.dial) || {};
  return E.face(Object.assign({}, OPT, { design: E.canonDesign(d.design), hands: P.hands, handFinish: P.handFinish }));
}

// ---- 1. the step itself: pure, frozen, and what it writes -------------------------------------
{
  const F3 = fixture('schema-3.orbdesign'), before = JSON.stringify(F3), d = step(F3);
  ok(JSON.stringify(F3) === before && d !== F3, 'the 3 → 4 step is pure: the document it is handed is untouched');
  ok(Comp.prototype.DESIGN_SCHEMA === undefined && new Comp({}).DESIGN_SCHEMA === 4 && new Comp({}).DESIGN_MIGRATE[3] === step, 'the clock reads schema 4, and its one step from 3 is migrateHandsOwn');
  const hands = d.design.comps.filter((c) => c.type === 'hand'), subs = d.design.comps.filter((c) => c.type === 'subdial');
  ok(hands.length === 7 && hands.every((h) => h.style && h.finish && h.shade && h.shadow && typeof h.shadow.dist === 'number'), 'every hand carries its own style, finish, shading and shadow', JSON.stringify(hands.map((h) => [h.id, h.style, h.finish, h.shade])));
  const by = (id) => d.design.comps.find((c) => c.id === id);
  ok(by('h4').style === 'dauphine' && by('h4').finish === 'steel' && by('h5').finish === 'gilt', 'the set’s style (dauphine) and the template’s finish (gilt, set ‘auto’) land on each hand, under its own override (h4 steel)');
  ok(by('h6').sec === 'flieger' && by('h7').sec === 'needle' && !('sec' in by('h4')), 'a seconds hand keeps its own seconds shape, else takes the dial’s (needle); no other hand gets one');
  ok(by('h5').lume === 'none' && by('h4').lume === '#cfe8b0' && by('h5').shade === '3d' && by('h4').shade === 'flat', 'its own lume and shading win, the dial’s fill the rest');
  ok(JSON.stringify(by('h1').shadow) === JSON.stringify({ dist: 1.6, blur: 0.7, op: 0.8, color: '#203040' }), 'the shared shadow becomes each hand’s own (distance, softness, opacity, colour)', JSON.stringify(by('h1').shadow));
  ok(Math.abs(by('c1').dropDist - 1.6 * 1.5) < 1e-12 && Math.abs(by('c3').dropDist - 1.6 * 2.2) < 1e-12 && by('c2').dropDist === 1.6 && by('c4').dropDist === 1.6 && subs.every((s) => s.dropBlur === 0.7 && s.dropOp === 0.8 && !('drop' in s)),
    'each sub-dial’s drop becomes its own absolute distance (the shared distance times 1 + its drop, raised only), softness and opacity', JSON.stringify(subs.map((s) => [s.id, s.dropDist, s.dropBlur, s.dropOp])));
  ok(!('hands' in d) && !('handFinish' in d) && !['secStyle', 'handLume', 'handShade'].some((k) => k in d.design) && !SH.some((k) => k in d.cfg) && d.cfg.shAngle === -1 && d.cfg.tick === '4',
    'the hand set and the shared shadow are gone; the light’s direction and the dial’s beat stay');
  ok(JSON.stringify(by('h5').motion) === JSON.stringify({ cadence: 'jump' }) && JSON.stringify(by('h7').motion) === JSON.stringify({ cadence: 'step', steps: 4 }) && !by('h6').motion, 'every hand’s motion is kept as it was (the beat hand still follows cfg.tick)');
  const off = step({ dial: 'skeleton', design: clone(E.PRESETS.skeleton.design), cfg: { shMove: 0, shRelief: 0, shOp: 0.5 } });
  ok(off.design.comps.filter((c) => c.type === 'hand').every((h) => h.shadow.off === true && h.shadow.op === 0.5) && off.design.comps.find((c) => c.type === 'subdial').dropOp === 0,
    'cast shadows off becomes each hand’s own off (its opacity kept); plate relief off becomes the drop’s opacity 0');
  const lumeOnly = step({ dial: 'plain', design: { comps: [{ id: 'h1', type: 'hand', shows: 'hour', lume: '#9fd8ff' }, { id: 'h2', type: 'hand', shows: 'minute' }], handLume: '#e8d6a0' } });
  const lumeSame = step({ dial: 'plain', design: { comps: [{ id: 'h1', type: 'hand', shows: 'hour', lume: 'none' }, { id: 'h2', type: 'hand', shows: 'minute' }], handLume: '#e8d6a0' } });
  ok(lumeOnly.design.overlay === '#e8d6a0' && E.overlayOf(lumeOnly.design) === '#e8d6a0' && !('overlay' in lumeSame.design) && E.overlayOf(lumeSame.design) === '#e8d6a0', 'the OS overlay keeps its colour: the old lume fallback is written only where the first lumed hand would not give it');
  const calTip = step({ dial: 'calendar', design: { comps: [{ id: 'p', type: 'hand', shows: 'date' }, { id: 'q', type: 'hand', shows: 'day', proportion: 'small' }] } });
  ok(calTip.design.comps[0].style === 'pennant' && calTip.design.comps[1].style === 'leaf', 'a calendar hand keeps the tip that names its data; one drawn small takes the set’s style');
  const fresh = step({ dial: 'nope', design: { comps: [{ id: 'h1', type: 'hand', shows: 'hour' }] } });
  ok(fresh.design.comps[0].style === 'breguet' && fresh.design.comps[0].finish === 'blued', 'a design of no template takes the engine’s own defaults, breguet and blued');
}

// ---- 2. identity: every template, and stored designs, draw the same before and after the step -----
{
  const VARIANTS = [{}, { shDist: 1.6, shBlur: 0.7, shOp: 0.8, shColor: '#203040' }, { shMove: 0 }, { shRelief: 0, shOp: 1.3 }];
  const bad = [];
  let n = 0;
  for (const dial of Object.keys(E.PRESETS)) {
    const P = E.PRESETS[dial];
    VARIANTS.forEach((cfg, vi) => {
      const doc = { dial, design: clone(P.design), cfg: Object.assign({}, P.cfg || {}, cfg), hands: vi === 1 ? 'dauphine' : 'auto', handFinish: vi === 2 ? 'royal' : 'auto' };
      if (vi === 3) doc.design.comps.forEach((c) => { if (c.type === 'subdial') c.drop = 0.75; });
      n++;
      if (drawn(face3(doc)) !== drawn(face4(doc))) bad.push(dial + '/' + vi);
    });
  }
  ok(!bad.length, 'every template, under four shadow and hand-set settings, draws its hands, twins, crown and sub-dial drops identically after the step (' + n + ' faces)', bad.join(','));
  ['schema-3.orbdesign'].forEach((f) => {
    const D3 = fixture(f), d2 = clone(D3);
    ok(drawn(face3(D3)) === drawn(face4(d2)), f + ' (overrides, secStyle, lume, flat shading, a jumping minute, raised and sunk faces with drops) draws identically after the step');
  });
  // the editor reads a template through the same step: its preset() design is the step's
  const it = new Comp({});
  ok(Object.keys(E.PRESETS).every((id) => JSON.stringify(it.preset(id).design) === JSON.stringify(step({ dial: id, design: E.PRESETS[id].design, cfg: {}, hands: E.PRESETS[id].hands, handFinish: E.PRESETS[id].handFinish }).design)),
    'every template opens through the same step (preset() is the step’s design)');
  ok(Object.keys(E.PRESETS).every((id) => it.preset(id).design.comps.filter((c) => c.type === 'hand').every((h) => h.style && h.finish && h.shadow)), 'so every template hand starts with its own look and shadow');
}

// ---- 3. a hand's pane: its own look and shadow, no hand set ------------------------------------
const mount = (dial) => {
  const it = new Comp({});
  it.ready = true; it.rendering = false; it.budget = () => ({ fps: 12, dev: { pace: 12, cross: 0, cov: 0, why: '' } });
  it.state.dial = dial; it.state.playing = false; it.state.hidden = {};
  return it;
};
const pane = (it, id) => { Object.assign(it.state, { sel: id, selKind: 'hand', step: 'parts', tab: 'hands' }); return it.renderVals(); };
const row = (v, key) => (v.fields || []).find((f) => f.key === key);
{
  const it = mount('modern'), D = it.design(), hour = D.comps.find((c) => c.type === 'hand' && c.shows === 'hour'), sec = it.beatHand();
  const v = pane(it, hour.id), st = row(v, 'clock.style'), fin = (v.fields || []).filter((f) => f.key === 'clock.finish').find((f) => f.opts.some((o) => E.HAND_FINISHES[o.v]));   // (its scale has a Finish of its own)
  ok(st && !st.opts.some((o) => o.v === 'auto') && st.opts.find((o) => o.sel).v === hour.style, 'Style lists the hand’s own value, and no hand-set entry', st && st.opts.find((o) => o.sel).v);
  ok(fin && !fin.opts.some((o) => o.v === 'auto') && fin.opts.find((o) => o.sel).v === hour.finish, 'so does Finish');
  ['clock.shading', 'clock.lume', 'clock.colour', 'clock.outline', 'clock.casts-a-shadow', 'clock.shadow-distance', 'clock.shadow-softness', 'clock.shadow-opacity', 'clock.shadow-tint'].forEach((k) => ok(!!row(v, k), 'the hand’s pane carries ' + k));
  ok(!(v.fields || []).some((f) => f.isChips && (f.opts || []).some((o) => /hand set/i.test(o.label))) && !(v.fields || []).some((f) => /hand set/i.test(f.label || '') || /hand set/i.test(f.note || '')), 'no row, chip or note names a hand set');
  const vs = pane(it, sec.id);
  ok(row(vs, 'clock.style') && !row(vs, 'clock.seconds-style') && row(vs, 'clock.style').opts.some((o) => o.v === 'needle'), 'a seconds hand has one Style, its seconds shapes: no separate seconds style');
  ok(row(vs, 'clock.smooth-seconds-shadow') && !row(v, 'clock.smooth-seconds-shadow'), 'the seconds shadow smoothing sits on a seconds hand’s Shadow');
  row(pane(it, hour.id), 'clock.shadow-distance').on({ target: { value: 2.25 } });
  ok(it.handComp(hour.id).shadow.dist === 2.25 && it.design().comps.filter((c) => c.type === 'hand' && c.id !== hour.id).every((c) => c.shadow.dist === 1), 'its shadow distance is its own: no other hand moves', JSON.stringify(it.handComp(hour.id).shadow));
  const F = it.face(), tw = (id) => F.handShadow(F.hands.find((h) => h.id === id));
  ok(Math.abs(tw(hour.id).dx / tw(sec.id).dx - 2.25 * F.hands.find((h) => h.id === hour.id).h / F.hands.find((h) => h.id === sec.id).h) < 1e-9, 'and the engine casts that hand’s twin at its own distance');
  it.setHandShadow(hour.id, { color: '#3050a0' });
  ok(it.face().handShadow(it.face().hands.find((h) => h.id === hour.id)).color === 'rgb(48,80,160)', 'its shadow colour is its own too');
  ok(!it.TABS.some(([t]) => t === 'hands') && !(it.renderVals().wholeOpts || []).some((w) => w.tab === 'hands'), 'the Hand set tab and its For the whole watch entry are gone');
}

// ---- 4. Copy this look to… ---------------------------------------------------------------------
{
  const it = mount('perpetual'), D = it.design(), hs = D.comps.filter((c) => c.type === 'hand'), src = hs.find((c) => c.shows === 'minute'), sec = hs.find((c) => c.shows === 'second');
  it.setHand(src.id, { style: 'sword', finish: 'royal', color: '#224466', outline: { width: 1.5, color: '#000000' }, lume: '#9fd8ff', shade: 'flat', shadow: { dist: 2, blur: 0.4, op: 1.2, color: '#102030' } });
  const keep = (c) => JSON.stringify([c.length, c.width, c.cap, c.angle, c.dist, c.host, c.motion, c.pivotX, c.scale, c.shows]);
  const before = {}; it.design().comps.forEach((c) => { if (c.type === 'hand') before[c.id] = keep(c); });
  const secShape = it.handComp(sec.id).sec;
  let v = pane(it, src.id), hands = row(v, 'clock.copy-look-hands');
  const boxes = (r) => r.opts.slice(0, -1), go = (r) => r.opts[r.opts.length - 1];   // one row: the boxes, then Copy
  ok(hands && boxes(hands).length === hs.length && /All hands/.test(hands.opts[0].label) && boxes(hands).every((o) => /^☐ /.test(o.label)), 'Copy this look to… has a box per other hand and one for All hands, all clear', hands && hands.opts.map((o) => o.label).join('|'));
  ok(/Tick/.test(go(hands).label), 'with nothing ticked, Copy asks for a hand');
  const hourId = hs.find((c) => c.shows === 'hour').id;
  hands.opts.find((o) => o.label.indexOf(it.partLabel3(it.handComp(hourId), D.comps)) >= 0).pick();
  v = pane(it, src.id);
  ok(row(v, 'clock.copy-look-hands').opts.filter((o) => /^☑ /.test(o.label)).length === 1 && /\(1\)/.test(go(row(v, 'clock.copy-look-hands')).label), 'ticking one hand ticks its box, and Copy counts it');
  go(row(v, 'clock.copy-look-hands')).pick();
  const LOOK = (c) => JSON.stringify(['style', 'finish', 'color', 'outline', 'lume', 'shade', 'shadow'].map((k) => c[k]));
  ok(LOOK(it.handComp(hourId)) === LOOK(it.handComp(src.id)) && keep(it.handComp(hourId)) === before[hourId], 'Copy writes the look onto the ticked hand and nothing else of it (length, width, place, pivot, motion, scale)');
  ok(/one hand/.test(it.state.status) && !it.state.copyTo, 'says so, and clears the boxes', it.state.status);
  ok(hs.filter((c) => c.id !== hourId && c.id !== src.id).every((c) => LOOK(it.handComp(c.id)) !== LOOK(it.handComp(src.id))), 'an unticked hand is untouched');
  row(pane(it, src.id), 'clock.copy-look-hands').opts[0].pick();   // All hands
  v = pane(it, src.id);
  ok(boxes(row(v, 'clock.copy-look-hands')).every((o) => /^☑ /.test(o.label)), 'All hands ticks every box');
  go(row(v, 'clock.copy-look-hands')).pick();
  ok(it.design().comps.filter((c) => c.type === 'hand').every((c) => LOOK(c) === LOOK(it.handComp(src.id)) && keep(c) === before[c.id]), 'and Copy gives every hand the look, keeping each one’s own size, place and motion', it.state.status);
  ok(secShape && it.handComp(sec.id).sec === secShape, 'a seconds hand keeps its own seconds shape (a minute hand has none to give)', JSON.stringify([secShape, it.handComp(sec.id).sec]));
  it.setHand(hourId, { finish: 'gilt' });
  ok(it.handComp(hourId).finish === 'gilt' && it.design().comps.filter((c) => c.type === 'hand' && c.id !== hourId).every((c) => c.finish === 'royal'), 'afterwards every hand is still its own: changing one changes no other');
  const a = { shows: 'second', style: 'baton', sec: 'needle', lume: 'none', length: 3 }, b = { shows: 'second', sec: 'classic', finish: 'gilt', length: 9 }, m = { shows: 'minute', style: 'leaf' };
  Comp.lookOnto(a, b);
  ok(b.sec === 'needle' && b.style === 'baton' && !('finish' in b) && b.lume === 'none' && b.length === 9, 'lookOnto: every look field copied, one the source lacks cleared, size untouched; seconds to seconds carries the seconds shape', JSON.stringify(b));
  const s2 = { shows: 'second', sec: 'lollipop' }; Comp.lookOnto(m, s2);
  ok(s2.sec === 'lollipop' && s2.style === 'leaf', 'from a minute hand the seconds shape stays the seconds hand’s own');
}

// ---- 5. a new hand's look: the one being edited, else the nearest pivot, else the layer, else below --
{
  const L = Comp.lookSource, H = (id, x, y, z) => ({ id, x, y, z });
  ok(L([H('a', 233, 233, 0), H('b', 100, 100, 1)], { x: 100, y: 100, z: 2 }, 'a') === 'a', 'the hand being edited wins, wherever it stands');
  ok(L([H('a', 233, 233, 0), H('b', 100, 100, 1)], { x: 102, y: 101, z: 2 }, null) === 'b', 'with none, the hand whose pivot is nearest');
  ok(L([H('a', 233, 233, 0), H('b', 233, 233, 1), H('c', 233, 233, 2)], { x: 233, y: 233, z: 3 }, null) === 'c', 'on a shared pivot, the nearest in the layer order');
  ok(L([H('a', 233, 233, 0), H('b', 233, 233, 2)], { x: 233, y: 233, z: 1 }, null) === 'a', 'between the one above and the one below, the one BELOW');
  ok(L([H('b', 233, 233, 2), H('a', 233, 233, 0)], { x: 233, y: 233, z: 1 }, null) === 'a', 'whatever order they are listed in');
  ok(L([H('a', 233, 233, 0), H('b', 233.3, 233, 2)], { x: 233, y: 233, z: 1 }, null) === 'a', 'half a pixel is the same pivot');
  ok(L([], { x: 0, y: 0, z: 0 }, 'x') === null, 'no hand at all: no source');
  // in the editor: Add a part › Hand
  const it = mount('perpetual');
  const D0 = it.design(), sec = D0.comps.find((c) => c.type === 'hand' && c.shows === 'second'), hour = D0.comps.find((c) => c.type === 'hand' && c.shows === 'hour');
  it.setHand(sec.id, { finish: 'red', shade: 'flat' }); it.setHand(hour.id, { finish: 'royal' });
  Object.assign(it.state, { sel: hour.id, selKind: 'hand' });
  it.addComp('hand');
  let n = it.design().comps[it.design().comps.length - 1];
  ok(n.type === 'hand' && n.finish === 'royal' && n.id === it.state.sel, 'a hand added while one is edited starts with that hand’s look', JSON.stringify([n.finish, n.shows]));
  it.delComp(n.id);
  Object.assign(it.state, { sel: null, selKind: null });
  it.addComp('hand');
  n = it.design().comps[it.design().comps.length - 1];
  const top = it.face().handOrder.filter((id) => id !== n.id && (it.handComp(id).host || 'dial') === 'dial').pop();
  ok(n.finish === it.handComp(top).finish && n.shade === it.handComp(top).shade, 'with none edited, a centre hand takes the look of the top hand on the centre arbour (the nearest layer, just below it)', JSON.stringify([top, n.finish]));
  it.delComp(n.id);
  const face = D0.comps.find((c) => c.type === 'subdial'), own = D0.comps.find((c) => c.type === 'hand' && c.host === face.id);
  it.setHand(own.id, { finish: 'magenta' });
  Object.assign(it.state, { sel: face.id, selKind: 'comp' });
  it.addComp('hand');
  n = it.design().comps[it.design().comps.length - 1];
  ok(n.host === face.id && n.finish === 'magenta', 'a hand added on a sub-dial takes the look of the hand on that sub-dial’s pivot', JSON.stringify([n.host, n.finish]));
  const it2 = mount('scratch');
  it2.addComp('hand');
  const h0 = it2.design().comps[0];
  ok(h0 && h0.style === 'breguet' && h0.finish === 'blued' && h0.shadow && h0.shadow.op === 1, 'on an empty watch the first hand starts with the defaults', JSON.stringify(h0));
}

// ---- 6. Moves, on each hand ---------------------------------------------------------------------
{
  const it = mount('modern'), D = it.design(), sec = it.beatHand(), min = D.comps.find((c) => c.type === 'hand' && c.shows === 'minute' && (c.host || 'dial') === 'dial'), hour = D.comps.find((c) => c.type === 'hand' && c.shows === 'hour' && (c.host || 'dial') === 'dial');
  const mv = (id) => row(pane(it, id), 'clock.moves');
  ok(mv(sec.id).opts.map((o) => o.label).join('|') === 'Sweep|1 tick / s|2 / s|4 / s|8 / s|12 / s|' + CWc('cadence.stop-to-go'), 'a seconds hand keeps its choices: sweep, the ticks a second (8 and 12 where the rate holds them) and stop-to-go', mv(sec.id).opts.map((o) => o.label).join('|'));
  ok(mv(min.id).opts.map((o) => o.label).join('|') === 'Sweep|Jump' && mv(hour.id).opts.map((o) => o.label).join('|') === 'Sweep|Jump', 'a minute or an hour hand sweeps or jumps');
  mv(min.id).opts.find((o) => o.label === 'Jump').pick(); mv(hour.id).opts.find((o) => o.label === 'Jump').pick();
  const F = it.face(), turn = (id, t) => F.hands.find((h) => h.id === id).turn(t);
  const t0 = new Date(2026, 10, 26, 10, 7, 0, 0), t1 = new Date(2026, 10, 26, 10, 7, 59, 900), t2 = new Date(2026, 10, 26, 10, 8, 0, 0), t3 = new Date(2026, 10, 26, 10, 59, 59, 0), t4 = new Date(2026, 10, 26, 11, 0, 0, 0);
  ok(turn(min.id, t0) === turn(min.id, t1) && turn(min.id, t2) > turn(min.id, t1), 'a jumping minute hand stands still through the minute and moves once at its turn', JSON.stringify([turn(min.id, t0), turn(min.id, t1), turn(min.id, t2)]));
  ok(turn(hour.id, t0) === turn(hour.id, t3) && turn(hour.id, t4) > turn(hour.id, t3), 'a jumping hour hand moves once an hour');
  mv(min.id).opts.find((o) => o.label === 'Sweep').pick();
  const F2 = it.face(), tm = (t) => F2.hands.find((h) => h.id === min.id).turn(t);
  ok(tm(t1) > tm(t0) && !it.handComp(min.id).motion, 'Sweep moves it all the minute again, and leaves no motion field on a turning hand');
  const it3 = mount('modern'), sub = it3.design().comps.find((c) => c.type === 'hand' && c.host && c.host !== 'dial');
  it3.setHand(sub.id, { shows: 'minute' });
  it3.setStepMotion(sub.id, 'jump');
  const F3 = it3.face(), ts = (t) => F3.hands.find((h) => h.id === sub.id).turn(t);
  ok(ts(t0) === ts(t1) && ts(t2) > ts(t1), 'a sub-dial hand jumps at its own unit (here its minute)');
  // the beat hand's ticks are the dial's beat (bake, sound, pace); another seconds hand's are its own
  mv(sec.id).opts.find((o) => o.label === '4 / s').pick();
  ok(it.cfg().tick === '4' && !(it.handComp(sec.id).motion || {}).cadence, 'the beat hand’s 4 / s is the dial’s beat');
  ok(row(pane(it, sec.id), 'clock.moves') && pane(it, sec.id).fields.some((f) => f.isNote && /dial’s beat/.test(f.note || '')), 'and its pane says it sets the beat');
  mv(sec.id).opts.find((o) => o.label === CWc('cadence.stop-to-go')).pick();
  ok(it.handComp(sec.id).motion.cadence === 'stop-to-go' && it.cfg().tick === '4', 'stop-to-go is that hand’s own cadence');
  ok(!(it.renderVals().wholeOpts || []).length || !row((Object.assign(it.state, { sel: null, selKind: null, step: 'dial', tab: 'timing' }), it.renderVals()), 'clock.moves'), 'Timing carries no hand’s motion');
}

// ---- 7. the pace model prices each actual shadow ----------------------------------------------
{
  const it = mount('perpetual');
  ok(it.dropHalo({ type: 'subdial', dropDist: 2, dropBlur: 0.5, dropOp: 1 }) === 14 * 2 + 10 * 0.5, 'a face’s halo is its own drop: 14 × its distance + 10 × its softness');
  ok(it.dropHalo({ type: 'subdial', dropDist: 2, dropBlur: 0.5, dropOp: 0 }) === 0 && it.dropHalo({ type: 'subdial', height: 0 }) === 0, 'a face whose drop is off, or that sits flush, prices none');
  ok(it.dropHalo({ type: 'subdial' }) === 24 && it.dropHalo({ type: 'subdial', drop: 1 }) === 38, 'a face naming none prices the default drop (a schema-3 drop held in memory stretches it)');
  ok(it.handCasts({ shadow: { op: 1 } }) && !it.handCasts({ shadow: { op: 1, off: true } }) && !it.handCasts({ shadow: { op: 0 } }) && it.handCasts({}), 'a hand’s twin is priced when it casts one: on, at some opacity');
  const ids = it.stackInput().shadows, sec = it.beatHand();
  ok(typeof ids === 'object' && ids[sec.id] === true, 'the stack counts a twin row per casting hand');
  it.setHandShadow(sec.id, { off: true });
  ok(it.stackInput().shadows[sec.id] === false, 'and none for a hand whose shadow is off');
}

S.FakeCanvas.prototype.getContext = origGC;
console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
