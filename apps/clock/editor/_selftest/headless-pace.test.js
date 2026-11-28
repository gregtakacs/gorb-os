// Pace suite: what the seconds sweep costs the glass, locked as decisions a pixel diff
// cannot see. _devPace is the crossed-plate device-pace model in the Component; the field
// anchors it must reproduce were measured live on the orb (07d3411 and the 2026-10-24
// modern/neon pair), so the numbers below are the trip for the round-to-integer change:
// the old model floor-snapped raw fps to the [15,12,8,4] rungs and called both modern
// (raw 11.4) and neon (raw 11.1) "8"; the device actually held 10 and 12. Rounding to the
// nearest whole fps — clamped to the scheduler floor and the tier ceiling — is the fix.
// The mount mirrors probe_pace.cjs; run it standalone too, but this file is the enforced
// version the headless-test.js runner picks up.
require('./headless-stub.js');
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');

let fails = 0, checked = 0;
const ok = (cond, name, extra) => { checked++; console.log((cond ? 'PASS ' : 'FAIL ') + name + (extra ? '  [' + extra + ']' : '')); if (!cond) fails++; };
const eq = (a, b, name) => ok(a === b, name, JSON.stringify(a) + ' vs ' + JSON.stringify(b));

const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
const Comp = global.ClockLogic(DCLogic);
const E = global.WatchEngine;

// A mounted component reading a real preset, priced at the 15 tier as the probe does.
const mount = (id) => { const i = new Comp({}); i.ready = true; i.state.dial = id; return i; };
const paceAt = (id, b) => mount(id)._devPace(b || { fps: 15, measured: true, car: false });

// ---- the panel anchors, unchanged by the rounding edit -------------------------------
eq(paceAt('aviator').pace, 15, 'aviator (bare ring, cov 0) still holds the full tier');
eq(paceAt('sector').pace, 15, 'sector (bare ring, cov 0) still holds the full tier');
const pp = paceAt('perpetual');
eq(pp.pace, 4, 'perpetual (four banked gilt subdials, cov 0.32) still clamps to the floor 4');
// D43 P5d.3: its moon is a wheel now, whose plates sit at its cutout inside the moon face: a fifth crossing, on that face's bearing
// P5d.3c: its faces grew (50 -> 58 px) so their calendar names read at 2-3 ft
ok(pp.cross === 5 && pp.cov > 0.3 && pp.cov < 0.37, 'perpetual prices four crossed plates and the moon wheel\u2019s plates in one, at cov ~0.35', pp.cross + ' cov=' + pp.cov.toFixed(4));

// ---- the rounding edit: integer fps, no longer pinned to a rung ----------------------
const mp = paceAt('modern');
eq(mp.pace, 11, 'modern (banked running-seconds subdial) rounds to 11, not the old snapped 8');
ok(mp.pace % 1 === 0 && mp.pace > 8, 'a raw near 11.4 reads as 11, an off-rung whole number the rungs could not say', mp.pace);
eq(paceAt('diver').pace, 15, 'diver (a single thin date window, cov 0.01) rounds to 15, not the snapped 12');

// ---- a caged carrier is priced like any other dial (unified render path, slice 3) ----
// The exemption ("its carriage marks by chord, unmeasured") is gone: under the unified
// commit path the carriage dial's wedge re-blits the plates it crosses like every other
// dial's, so a caged dial with modern's subdials prices to modern's own figure.
eq(paceAt('modern', { fps: 15, measured: true, car: true }).pace, paceAt('modern').pace,
   'a caged dial is no longer exempt: it prices to the same crossed-arc figure as its uncaged twin');
ok(paceAt('modern', { fps: 15, measured: true, car: true }).pace < 15, 'and that figure is a number, not the untouched tier',
   paceAt('modern', { fps: 15, measured: true, car: true }).pace);

// ---- a static single plate under a MOVING twin still pays K_TWIN ---------------------
// The refuted plan step: do NOT narrow K_TWIN to moving plates only. Neon (a static moon
// crossed by a moving hand twin) measured 12 under shadows on, and perpetual's static
// calendar subdials clamp to 4 for the same reason. So the gate is shOn (the runtime
// twin), not the plate's own animation. Build the static-moon dial both ways.
const staticMoon = {
  print: 'baton',
  comps: [{ id: 'c9', type: 'moon', host: 'dial', angle: 180, dist: 100, rot: 0, size: 64, style: 'sphere' }].concat(global.hands3('hour', 'minute', 'second')),
};
const iS = mount('modern');
iS.state.designs.modern = staticMoon;
const onSh = iS._devPace({ fps: 15, measured: true, car: false });   // a hand that names no shadow casts one
// E1: the swept hand's OWN shadow is the twin priced; switching another hand's off changes nothing
iS.setHandShadow(iS.centreHand('second').id, { off: true });
const offSh = iS._devPace({ fps: 15, measured: true, car: false });
ok(onSh.cross === 1 && onSh.cov > 0, 'a static moon crossed by the sweep is priced (cov>0)', 'cov=' + onSh.cov.toFixed(4));
ok(onSh.pace < offSh.pace,
  'a static plate under a moving twin pays the doubled bill: shadows-off is strictly faster',
  onSh.pace + ' vs ' + offSh.pace);
// The gap is a whole re-blit, not a rung skip: both are whole integers in [4,15].
ok(onSh.pace >= 4 && offSh.pace <= 15 && onSh.pace % 1 === 0 && offSh.pace % 1 === 0,
  'both static-plate paces are whole integers inside the floor and ceiling', onSh.pace + ',' + offSh.pace);

// ---- P5d.3j: a tick repaints the same wedge a sweep frame does, at its own rate ----------------
// (owner: Modern read 9 fps on sweep and a green 12/s on a 12 tick; the old exemption is withdrawn)
const sweepM = mount('modern')._devPace({ fps: 12, measured: true, car: false });
const iT = mount('modern'); iT.setCfg('tick', '12');
const t12 = iT._devPace({ fps: 12, measured: true, car: false });
ok(t12.need === 12 && t12.pace === sweepM.pace && t12.pace < t12.need && t12.cross > 0, 'twelve ticks a second need twelve repaints, priced as a 12 fps sweep: Modern cannot hold them', JSON.stringify([t12.need, t12.pace, sweepM.pace]));
iT.setCfg('tick', '1');
const t1 = iT._devPace({ fps: 12, measured: true, car: false });
ok(t1.need === 1 && t1.pace >= t1.need, 'one tick a second needs one repaint, which every dial holds', JSON.stringify([t1.need, t1.pace]));

// ---- the beat a sweep ships is the plan's, gears or none (Bronze, 2026-11-28) -----------------
// A gearless dial's priced plan rides the budget as b.quote. sweepBeat3 read b.plan alone, so the
// bake fell to devFps(), min(b.fps, model), and b.fps is the bank-row ladder's tier, which floors at
// 4 for a dial whose rolling drums count as rows: Speedster read "Fits · 15 fps" (the quote) and
// shipped its seconds row with cad_arg 4, which the orb honours as a fluid cap of 4 (orb_sched.c).
const iQ = mount('speedster');
eq(iQ.cfg().tick, 'sweep', 'speedster sweeps');
const stubB = (b) => { iQ.budget = () => b; };
stubB({ fps: 4, dev: { model: 15, pace: 15, planned: true }, quote: { fps: 15, gears: 0 } });
eq(iQ.devFps(), 4, 'the trap: devFps reads the row ladder’s floor beside a 15 fps quote');
eq(iQ.sweepBeat3(null), 15, 'a gearless dial ships the beat its quote prices, not the row ladder’s floor');
stubB({ fps: 8, dev: { model: 4, pace: 15, planned: true }, plan: { fps: 15, gears: 7.5 } });
eq(iQ.sweepBeat3(null), 15, 'a geared dial still ships its plan’s hand grid');
stubB({ fps: 15, dev: { model: 4, pace: 4 } });
eq(iQ.sweepBeat3(null), 0, 'an unpriced dial names no beat (the bake falls back, and re-times once priced)');
stubB({ fps: 15, dev: { model: 4, pace: 15, planned: true }, quote: { fps: 15, gears: 0 } });
eq(iQ.sweepBeat3({ carriage: {} }), 0, 'a carriage keeps its own beat');

// ---- v1.9.8: the editor quotes what the orb sustains (owner 2026-11-28, the orb's log) ----------
// "Modern" baked beat sweep 12/s, the orb logged RUNG 12->8 fps (measured floor 9) and the editor
// said "Fits · 12 fps". A plan's rate is checked against the crossed-plate model at that rate, and
// a step-down is the orb's own rung. Speedster (its needle crosses nothing) keeps its 15.
{
  const realBudget = Comp.prototype._budget;
  const quoted = (id, q) => {
    const i = mount(id);
    i._budget = () => ({ fps: 15, measured: true, car: false, plan: q.gears ? q : null, quote: q.gears ? null : q });
    return i.budget();
  };
  const bm = quoted('modern', { fps: 12, gears: 4 });
  ok(bm.dev.pace <= 9 && bm.dev.need === 12 && bm.dev.steps === true, 'Modern planned at 12 says what the orb holds: 9 or under, not the plan’s 12', JSON.stringify([bm.dev.pace, bm.dev.need]));
  eq(bm.dev.pace, 8, 'Modern’s step-down is the orb’s own rung (RUNG 12->8, measured floor 9)');
  ok(/crosses a moving part/.test(bm.dev.why) && /runs at 8 fps/.test(bm.dev.why), 'and the readout says why', bm.dev.why);
  const bc = quoted('calendar', { fps: 15, gears: 5, prepaint: true });
  eq(bc.dev.pace, 15, 'Calendar’s still plates restore from the plate: its plan’s 15 held on the glass and stands');
  const bs = quoted('speedster', { fps: 15, gears: 0 });
  ok(bs.dev.pace >= 13 && bs.dev.pace <= 15 && !bs.dev.steps, 'Speedster keeps its plan: 13 to 15 (45-53 ms a frame inside 15 fps’s budget)', JSON.stringify([bs.dev.pace, bs.dev.need]));
  const ba = quoted('aviator', { fps: 15, gears: 4 });
  eq(ba.dev.pace, 15, 'a sweep that crosses no plate keeps the plan’s rate');
  // the host's fit reads the step-down as a slower glass, not a fit at the plan's rate
  ok(bm.dev.pace < bm.dev.need, 'pace under need: the fit panel says it runs slower than asked');
  Comp.prototype._budget = realBudget;
}

console.log('\n' + (fails ? fails + ' FAILED' : 'all green (' + checked + ' checks)'));
process.exit(fails ? 1 : 0);