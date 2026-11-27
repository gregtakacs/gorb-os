#!/usr/bin/env node
// v1.9.5 (owner): "when the geartrain is selected the dial and wheel layers fade to a 50% or less
// opacity so we can see through it to see the gear train selection behind them". The stage, and
// only the stage, draws every part above the plate at SEE_TRAIN while the geartrain or the clock
// insides is the selection; the design, the bake's compose and the Panel view never change.
'use strict';
const { FakeCanvas } = require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
DCLogic.prototype.forceUpdate = function () { };
const Comp = global.ClockLogic(DCLogic);

// ---- the engine: compose lays everything above the plate over the train at the asked opacity ----
const OPTS = { finish: 'train', plate: 'train', tick: 'sweep', glow: 1, beats: 1, spokes: 'train', etching: 'none', pinion: 'on', center: 'jewel', temp: 2200, innerAngle: 90, outerLight: 1, outerAngle: 315, outerTemp: 2200, trainAngle: 0, plateAngle: 0, plateScale: 1, hue: 30, hueSat: 0, outerHue: 210, outerSat: 0 };
const P = E.PRESETS.calendar, d0 = E.canonDesign(JSON.parse(JSON.stringify(P.design)));
const fc = E.face(Object.assign({}, OPTS, { design: d0, train: P.train || 'classic', hands: P.hands, handFinish: P.handFinish }));
const gt = new FakeCanvas(); gt.width = gt.height = 466;
const spy = (cv) => { const x = cv.getContext('2d'), log = []; const di = x.drawImage; x.drawImage = function (img) { log.push({ img, alpha: this.globalAlpha }); return di.apply(this, arguments); }; return { x, log }; };
const at = new Date(2026, 10, 27, 10, 9, 30);
{
  const a = spy(new FakeCanvas()); E.compose(a.x, null, gt, fc, at, {});
  ok(a.log.some((e) => e.img === fc.dial && e.alpha === 1), 'without it the dial is drawn on the stage itself at full strength');
  ok(!fc._see || !a.log.some((e) => e.img === fc._see), 'and no see-through layer is laid');
}
{
  const a = spy(new FakeCanvas()); E.compose(a.x, null, gt, fc, at, { seeTrain: 0.45 });
  const lay = a.log.find((e) => e.img === fc._see);
  ok(!!fc._see && !!lay && lay.alpha === 0.45, 'with seeTrain 0.45 the parts above the plate are laid over the train at 45%', lay && lay.alpha);
  ok(!a.log.some((e) => e.img === fc.dial), 'the dial is not drawn on the stage at full strength under it');
  const own = fc._see.getContext('2d').draws.map((q) => q.src);
  ok(a.log.some((e) => e.img === gt && e.alpha === 1), 'the train itself is drawn at full strength, under the faded layer');
  const iSee = a.log.indexOf(lay), iGlass = a.log.findIndex((e) => e.img === fc.glass), iTrain = a.log.findIndex((e) => e.img === gt);
  ok(iTrain >= 0 && iTrain < iSee && iSee < iGlass && a.log[iGlass].alpha === 1, 'order: train, the faded parts, then the glass at full strength', [iTrain, iSee, iGlass].join());
  ok(Array.isArray(own) && fc._see.getContext('2d').draws.length > 0, 'the faded layer holds the drawn parts', own.length);
  ok(a.x.globalAlpha === 1, 'the stage context is left at full opacity afterwards', a.x.globalAlpha);
}
{
  const a = spy(new FakeCanvas()); E.compose(a.x, null, gt, fc, at, { seeTrain: 1 });
  ok(a.log.some((e) => e.img === fc.dial && e.alpha === 1) && !a.log.some((e) => e.img === fc._see), 'an opacity of 1 (or none) composes exactly as before');
}

// ---- the editor: which selections ask for it, and that it never touches the design ----
const it = new Comp({});
it.ready = true; it.rendering = false; it.budget = () => ({ fps: 8, dev: { pace: 8, cross: 0, cov: 0, why: '' } });
it.state.dial = 'calendar'; it.state.playing = false; it.state.hidden = {};
it.state.designs = { calendar: E.canonDesign(JSON.parse(JSON.stringify(P.design))) };
ok(it.SEE_TRAIN > 0 && it.SEE_TRAIN <= 0.5, 'the see-through is 50% or less', it.SEE_TRAIN);
const sel = (s) => { Object.assign(it.state, { sel: null, selKind: null, tab: 'dial', render: 'design' }, s); return it.seeTrain(); };
ok(sel({ sel: 'geartrain', selKind: 'move', tab: 'move' }) === it.SEE_TRAIN, 'the geartrain selected: the stage sees through to it');
ok(sel({ sel: 'movement', selKind: 'move', tab: 'insides' }) === it.SEE_TRAIN, 'the clock insides selected (the same plate): the stage sees through too');
ok(sel({ sel: 'dial', selKind: 'dial', tab: 'dial' }) === 0, 'the dial selected: full strength');
ok(sel({ sel: 'c2', selKind: 'comp', tab: 'comps' }) === 0, 'a wheel selected: full strength');
ok(sel({}) === 0, 'nothing selected: full strength');
ok(sel({ sel: 'geartrain', selKind: 'move', tab: 'move', render: 'panel' }) === 0 && sel({ sel: 'geartrain', selKind: 'move', tab: 'move', render: 'compare' }) === 0,
  'the Panel and Compare views keep the baked look');
// drawMain hands compose the see-through only while the train is selected, and changes nothing else
const calls = [], real = E.compose;
E.compose = function (x, base, g, f, d, hidden) { calls.push(hidden); };
try {
  it.mainRef.current = new FakeCanvas();
  const before = JSON.stringify(it.design()), undo0 = JSON.stringify(it.state.past || null);
  sel({ sel: 'geartrain', selKind: 'move', tab: 'move' }); it.drawMain();
  sel({ sel: 'dial', selKind: 'dial', tab: 'dial' }); it.drawMain();
  ok(calls.length === 2 && calls[0].seeTrain === it.SEE_TRAIN && !calls[1].seeTrain, 'the stage draws see-through for the geartrain and at full strength again the moment the selection moves', JSON.stringify(calls));
  ok(!it.state.hidden.seeTrain, 'the layers’ own eye switches are untouched');
  ok(JSON.stringify(it.design()) === before && JSON.stringify(it.state.past || null) === undo0, 'the design and the undo history are unchanged');
} finally { E.compose = real; }

console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
