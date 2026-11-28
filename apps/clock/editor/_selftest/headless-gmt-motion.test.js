#!/usr/bin/env node
// A GMT hand keeps its zone whatever its motion (2026-11-28: a GMT hand at +3 given a cadence of its
// own drew, and baked, local time; the drive twin read the offset from the motion, where no design
// stores it). For a GMT hand at +3 with each motion the editor offers on a whole turn, the editor
// draws it at the zone, not at local time, and the pointer row the editor plans, baked through
// bakeClock3's aux seam and posed as the clock poses it (apps/clock/main.c drive_t, row_pose for
// the hour24 source), stands where the editor draws it. On an arc (a fan, a slider) the hand takes
// no zone (owner, 2026-11-28), in the editor as on the orb, and its pane says so.
'use strict';
require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
const B = require(require('./runtime-paths.js').BAKER);
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const pl = (w, h, a) => { const r = new Uint8Array(w * h * 4); for (let i = 0; i < w * h; i++) { r[i * 4] = 9; r[i * 4 + 3] = a; } return r; };
const PLATE = () => ({ rgba: pl(466, 466, 255), w: 466, h: 466 });
const deg = (r) => r * 180 / Math.PI, mod = (a) => ((a % 360) + 360) % 360;
const near = (a, b, e) => Math.min(mod(a - b), mod(b - a)) <= (e || 0.15);

// the clock's angle of an hour24 row at a whole hour (the finer fraction 0): drive_t, row_pose
function orbTenths(e, d) {
  const v = d.getHours(), w = e.vmax - e.vmin;
  let t = w > 0 ? (v - e.vmin) / w : 0;
  if (B.ENDS[e.end] === 'wrap') t -= Math.floor(t); else t = Math.max(0, Math.min(1, t));
  const a = e.zero + t * e.span, r = a >= 0 ? Math.floor(a + 0.5) : -Math.floor(-a + 0.5);
  return ((r % 3600) + 3600) % 3600;
}
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
const it = new (global.ClockLogic(DCLogic))({});
it.ready = true; it.rendering = false; it.budget = () => ({ fps: 8, dev: { pace: 8, cross: 0, cov: 0, why: '' } });
it.state.hidden = {};
const LIFT = new Date(2026, 0, 1, 0, 0, 0);                       // pointerRows3's rest pose for hour24
const HOURS = [0, 5, 10, 21, 23].map((h) => new Date(2026, 0, 6, h, 0, 0));

function plan(hand) {
  const d = E.canonDesign(global.legacy3({ print: 'roman', centre: { hour: 1, minute: 1 }, comps: [
    Object.assign({ id: 'hg', type: 'hand', host: 'dial', shows: 'gmt', length: 120, width: 4 }, hand)] }));
  it.state.dial = 'g'; it.state.designs = { g: d }; it.faces = {};
  const pr = it.pointerRows3(it.design(), B.compPlan3(it.design().comps));
  const row = pr.rows.find((r) => r.id === 'hg'), hd = (it.face().hands || []).find((h) => String(h.id) === 'hg');
  return { row, hd, stored: it.design().comps.find((c) => c.id === 'hg') };
}
function bake(row) {
  const baked = B.bakeClock3({ name: 'gmt', plate: PLATE(),
    aux: [Object.assign({}, row, { slot: 0, x: 213, y: 100, w: 40, h: 160, pivot_x: 20, pivot_y: 133, plane: { rgba: pl(40, 160, 255), w: 40, h: 160 } })] });
  return B.verifyBundle3(baked.bytes).sections[0].blob.elements.find((x) => x.class === B.classId('aux') && x.src);
}

const TURNS = [
  ['a GMT hand at +3 with no motion of its own', {}],
  ['a GMT hand at +3 that jumps', { motion: { cadence: 'jump' } }],
  ['a GMT hand at +3 that sweeps', { motion: { cadence: 'sweep' } }],
  ['a GMT hand at +3 that steps', { motion: { cadence: 'step', steps: 4 } }],
  ['a GMT hand at +3 on a turning disc', { motion: { path: 'disc', start: 90 } }],
  ['a GMT hand at -5 that jumps', { offset: -5, motion: { cadence: 'jump' } }]
];
for (const [label, extra] of TURNS) {
  const zone = extra.offset != null ? extra.offset : 3;
  const P = plan(Object.assign({ offset: 3 }, extra)), L = plan(Object.assign({}, extra, { offset: 0 }));
  if (!P.row || !P.hd || !L.hd) { ok(false, label + ': the editor plans it as a pointer row', JSON.stringify(P.row)); continue; }
  ok(P.stored.offset === zone, label + ': the design stores the zone on the hand', JSON.stringify(P.stored.offset));
  P.hd.freeze = null; L.hd.freeze = null;
  const ed = HOURS.map((d) => mod(deg(E.handAngle(P.hd, d)))), local = HOURS.map((d) => mod(deg(E.handAngle(L.hd, d))));
  ok(HOURS.every((d, k) => near(ed[k], local[k] + (!!(extra.motion && extra.motion.path === 'disc') !== (P.hd.dir === 'ccw') ? -15 : 15) * zone)), label + ': the editor draws it ' + zone + ' h from local time',
     HOURS.map((d, k) => d.getHours() + 'h ' + ed[k].toFixed(1) + ' vs local ' + local[k].toFixed(1)).join('; '));
  // the plane's standing angle as lifted: a motion row at its rest pose, a still one at hour 0
  const e = bake(P.row);
  let plane;
  if (P.row.freeze) { P.hd.freeze = 0; plane = mod(deg(E.handAngle(P.hd, LIFT))); P.hd.freeze = null; } else plane = mod(deg(E.handAngle(P.hd, LIFT)) - (orbTenths(e, LIFT) - e.zero) / 10);
  const orb = HOURS.map((d) => mod(plane + (orbTenths(e, d) - (P.row.freeze ? 0 : e.zero)) / 10));
  const off = HOURS.map((d, k) => near(ed[k], orb[k]) ? '' : d.getHours() + 'h editor ' + ed[k].toFixed(1) + ' orb ' + orb[k].toFixed(1)).filter(Boolean);
  ok(!off.length, label + ': and the baked row stands where the editor draws it, every hour', off.join('; ') || 'row ' + e.vmin + '..' + e.vmax + ' zero ' + e.zero + ' span ' + e.span);
}

// ---- arcs (owner, 2026-11-28): a GMT hand on a fan or a slider takes no zone. The editor draws it
// as at offset 0, which is what the orb shows (an arc clamps, so no domain carries a zone across
// midnight); the stored offset is kept, and the hand reads it again the moment it turns a whole
// turn. Its pane offers no offset, and says why in words. ----
const ARCS = [
  ['a GMT fan at +3', { path: 'retrograde', start: 240, span: 240, cadence: 'jump' }],
  ['a GMT slider at +3', { path: 'slide', angle: 0, travel: 160, cadence: 'sweep' }]
];
for (const [label, m] of ARCS) {
  const P = plan({ offset: 3, motion: m }), L = plan({ offset: 0, motion: m });
  if (!P.row || !P.hd || !L.hd) { ok(false, label + ': the editor plans it as a pointer row', JSON.stringify(P.row)); continue; }
  P.hd.freeze = null; L.hd.freeze = null;
  const pose = (hd, d) => { const a = deg(E.handAngle(hd, d)), xy = hd.slide ? hd.slide(d) : [0, 0]; return [mod(a), xy[0], xy[1]]; };
  const same = HOURS.every((d) => { const p = pose(P.hd, d), q = pose(L.hd, d); return near(p[0], q[0]) && Math.abs(p[1] - q[1]) < 1e-6 && Math.abs(p[2] - q[2]) < 1e-6; });
  ok(same, label + ': the editor draws it where it draws the same hand at offset 0', HOURS.map((d) => d.getHours() + 'h ' + pose(P.hd, d).map((v) => v.toFixed(1)).join(',') + ' vs ' + pose(L.hd, d).map((v) => v.toFixed(1)).join(',')).join('; '));
  ok(P.stored.offset === 3, label + ': the stored offset is kept, not cleared', JSON.stringify(P.stored.offset));
  const e = bake(P.row), e0 = bake(L.row);
  ok(JSON.stringify([e.vmin, e.vmax, e.zero, e.span, e.dx, e.dy, e.end]) === JSON.stringify([e0.vmin, e0.vmax, e0.zero, e0.span, e0.dx, e0.dy, e0.end]),
     label + ': and it bakes as the offset-0 hand does, the orb\u2019s local time', [e.vmin, e.vmax, e.zero, e.span, e.dx, e.dy].join(','));
  // switching it back to a whole turn: the zone returns, in the drawing and in the bake
  const R = plan({ offset: 3, motion: Object.assign({}, m, { path: 'rotate', start: undefined, span: undefined }) }), R0 = plan({ offset: 0, motion: Object.assign({}, m, { path: 'rotate', start: undefined, span: undefined }) });
  R.hd.freeze = null; R0.hd.freeze = null;
  ok(near(mod(deg(E.handAngle(R.hd, HOURS[2]))), mod(deg(E.handAngle(R0.hd, HOURS[2])) + 45)) && bake(R.row).vmin === 21,
     label + ': turned a whole turn again, it reads its stored zone (+3 h, 45\u00b0) and bakes it (vmin 21)', mod(deg(E.handAngle(R.hd, HOURS[2]))).toFixed(1) + ' vs ' + mod(deg(E.handAngle(R0.hd, HOURS[2]))).toFixed(1));
}
{
  const W = OrbStudio.words('clock');
  const pane = (hand) => {
    it.state.dial = 'g'; it.faces = {};
    it.state.designs = { g: E.canonDesign(global.legacy3({ print: 'roman', centre: { hour: 1, minute: 1 }, comps: [Object.assign({ id: 'hg', type: 'hand', host: 'dial', shows: 'gmt', length: 120, width: 4, offset: 3 }, hand)] })) };
    Object.assign(it.state, { sel: 'hg', selKind: 'hand', step: 'parts', tab: 'hands' });
    return (it.renderVals().fields || []).find((f) => f.key === 'clock.zone-offset');
  };
  const turn = pane({}), fan = pane({ motion: { path: 'retrograde', start: 240, span: 240 } }), slider = pane({ motion: { path: 'slide', travel: 160 } });
  ok(!!turn && turn.isRange && turn.value === 3, 'a GMT hand on a whole turn offers its zone offset as a slider, at its stored +3', turn && JSON.stringify({ isRange: turn.isRange, value: turn.value }));
  const why = W('clock.zone-offset-needs-a-full-turn');
  ok(!!fan && !fan.isRange && fan.isNote && fan.note === why, 'on a fan the zone offset is no slider: a note says why', fan && JSON.stringify({ isRange: fan.isRange, note: fan.note }));
  ok(!!slider && !slider.isRange && slider.note === why, 'and on a slider', slider && slider.note);
  ok(why === 'An hour offset needs a full turn: this hand sweeps an arc.' && !/\u2014/.test(why), 'the reason is in the words file, in words, with no em dash', why);
}

console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
