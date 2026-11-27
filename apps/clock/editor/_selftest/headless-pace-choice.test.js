#!/usr/bin/env node
// v1.9.5 (owner): "we used to have a setting that allowed us to prioritize same frame rate for the
// entire watch or faster moves for hands and slower moves for gears. Where did this go?" Timing
// offers the choice whenever both fit, each named by its rates; the default stays the hands'.
'use strict';
require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
const B = require(require('./runtime-paths.js').BAKER);
global.GorbBake = window.GorbBake = window.GorbBake || B;
require('../clock-logic.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
DCLogic.prototype.forceUpdate = function () { };
const Comp = global.ClockLogic(DCLogic);
const W = OrbStudio.words('clock');
const G4 = window.GorbBake;

// the baker's half: the one-rate plan beside the frontier, and the favour that picks it
const split = { fps: 15, gears: 5, prepaint: true }, even12 = { fps: 12, gears: 12 }, even5 = { fps: 5, gears: 5 };
ok(G4.isEven4(even12) && !G4.isEven4(split) && !G4.isEven4({ fps: 15, gears: 0 }), 'isEven4: gears on every frame of the grid, and only that');
ok(G4.bestPlan4([split, even12], 'even') === even12 && G4.bestPlan4([split, even5, even12], 'even') === even12, 'the even favour picks the fastest one-rate plan');
ok(G4.bestPlan4([split], 'even') === split, 'with no one-rate plan the even favour falls back to the default’s pick');
ok(G4.bestPlan4([split, even12], 'sweep') === split, 'the default (sweep) still picks the faster hands');

const mount = (plans, even, favour) => {
  const it = new Comp({});
  it.ready = true; it.rendering = false;
  it.state.dial = 'sector'; it.state.playing = false; it.state.hidden = {}; it.state.tab = 'timing'; it.state.step = 'timing';
  it.state.designs = { sector: E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.sector.design))) };
  if (favour) it.state.cfg = { favour };
  const pk = favour === 'even' ? G4.bestPlan4(plans, 'even') : (G4.bestPlan4(plans.filter((x) => !G4.isEven4(x)), 'sweep') || plans[0]);
  it.budget = () => ({ fps: pk.gears, want: pk.gears, plan: pk, plans, measured: true, dev: { pace: pk.fps, need: pk.fps, gears: pk.gears, prepaint: !!pk.prepaint, planned: true, why: '' } });
  it._plan4 = { ak: 'x', tick: 'sweep', shs: 0, live: true, explore: false, key: G4.planKey4(pk), est: { plans, even } };
  return it;
};
const rowOf = (it, key) => it.renderVals().fields.find((f) => f && f.key === key);
// a pill row: the chosen pill wears 'on'; [0] is the whole watch, [1] the split
const chosen = (r) => (r && r.opts ? ['even', 'split'][r.opts.findIndex((o) => o.cls === 'on')] : null);
{
  const it = mount([split, even12], even12);
  const r = rowOf(it, 'clock.pace');
  ok(!!r, 'Sector (5/15 pre-painted, 12/12 verified): Timing offers the choice', JSON.stringify(it.renderVals().fields.map((f) => f && (f.key || f.label))));
  const labels = r ? (r.opts || []).map((o) => o.label) : [];
  ok(labels.join(' | ') === W('clock.pace-one-rate', { fps: 12 }) + ' | ' + W('clock.pace-split', { fps: 15, gears: 5 }), 'each choice names its rates', labels.join(' | '));
  ok(chosen(r) === 'split', 'the default stays the hands’ plan', chosen(r));
  ok(!it.renderVals().fields.some((f) => f && f.isRead && f.key === 'clock.plan'), 'and the read-only “the only plan this dial fits” line is gone');
  r.opts[0].pick();
  ok(it.cfg().favour === 'even' && !it.cfg().plan, 'choosing the whole watch at one rate sets the favour (and clears an exact plan)', JSON.stringify(it.state.cfg));
}
{
  const it = mount([split, even12], even12, 'even');
  const r = rowOf(it, 'clock.pace');
  ok(chosen(r) === 'even', 'chosen, the row shows it', chosen(r));
  ok(it.planOf4(it._plan4, it.cfg()) === even12, 'and the plan the budget and the bake read is the one-rate plan', JSON.stringify(it.planOf4(it._plan4, it.cfg())));
  r.opts[1].pick();
  ok(it.cfg().favour === 'sweep', 'and the other choice goes back to the hands’ plan', it.cfg().favour);
}
{
  const it = mount([{ fps: 15, gears: 15 }], { fps: 15, gears: 15 });
  ok(!rowOf(it, 'clock.pace'), 'a dial whose fastest plan is already one rate has nothing to choose');
}
console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
