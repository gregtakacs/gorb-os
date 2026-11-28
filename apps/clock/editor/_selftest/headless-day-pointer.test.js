#!/usr/bin/env node
// A day-of-week pointer reads on the orb the weekday the editor shows (2026-11-28: Perpetual's day
// hand on the orb read Monday on a Tuesday). The editor's weekday 0 is Sunday and it lifts a day
// pointer's plane at Sunday (pointerRows3's rest pose); the clock's weekday runs Monday 0 ..
// Sunday 6 (apps/clock/main.c comp_value). For every day pointer the editor plans, baked through
// bakeClock3's aux seam, the row's pose on each weekday (main.c drive_units, drive_t, row_pose,
// ported below for the weekday) must be the turn the editor draws from that Sunday rest. A day
// hand on an arc reads Monday first in the editor (owner, 2026-11-28), as the clock does.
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

// the clock's pose of a weekday row at local midnight (the day's fraction 0, so every cadence
// reads the whole value): main.c comp_value, drive_t, row_pose; the angle in tenths
function orbTenths(e, d) {
  const v = (d.getDay() + 6) % 7, w = e.vmax - e.vmin;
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
const dOf = (hand) => E.canonDesign(global.legacy3({ print: 'roman', centre: { hour: 1, minute: 1 }, comps: [
  { id: 's', type: 'subdial', host: 'dial', angle: 270, dist: 106, size: 58, scale: 'none', style: 'guilloche' },
  Object.assign({ id: 'hd', type: 'hand', host: 's', shows: 'day', length: 40, width: 4 }, hand)] }));
const SUNDAY = new Date(2026, 0, 4), WEEK = [0, 1, 2, 3, 4, 5, 6].map((k) => new Date(2026, 0, 4 + k));   // Sun .. Sat
const NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const deg = (r) => r * 180 / Math.PI, mod = (a) => ((a % 360) + 360) % 360;
const near = (a, b) => Math.min(mod(a - b), mod(b - a)) <= 0.15;

function bakeDay(label, hand) {
  it.state.dial = 'day'; it.state.designs = { day: dOf(hand) }; it.faces = {};
  const pr = it.pointerRows3(it.design(), B.compPlan3(it.design().comps));
  const row = pr.rows.find((r) => r.id === 'hd');
  if (!row) { ok(false, label + ': the editor plans the day pointer as a row', JSON.stringify(pr)); return null; }
  const hd = (it.face().hands || []).find((h) => String(h.id) === 'hd');
  hd.freeze = null;
  const baked = B.bakeClock3({ name: 'day', plate: PLATE(),
    aux: [Object.assign({}, row, { slot: 0, x: 100, y: 200, w: 40, h: 120, pivot_x: 20, pivot_y: 100, plane: { rgba: pl(40, 120, 255), w: 40, h: 120 } })] });
  const e = B.verifyBundle3(baked.bytes).sections[0].blob.elements.find((x) => x.class === B.classId('aux') && x.src);
  // the turn the editor draws from the Sunday the plane was lifted at, day by day, and the orb's
  // turn from the row's P0 (the plane as lifted) on the same day
  const ed = WEEK.map((d) => mod(deg(E.handAngle(hd, d) - E.handAngle(hd, SUNDAY))));
  const orb = WEEK.map((d) => mod((orbTenths(e, d) - e.zero) / 10));
  return { e, ed, orb, row };
}

// ---- whole turns: the editor's day order on the orb, every weekday ----
const TURNS = [
  ['a plain day hand (clockwise, jump)', {}],
  ['a day hand turned counter-clockwise', { dir: 'ccw' }],
  ['a day hand that sweeps', { motion: { path: 'rotate', cadence: 'sweep' } }],
  ['a day hand that jumps by its own cadence', { motion: { path: 'rotate', cadence: 'jump' } }],
  ['a day disc indexed at 3 o’clock', { motion: { path: 'disc', start: 90 } }]
];
for (const [label, hand] of TURNS) {
  const r = bakeDay(label, hand);
  if (!r) continue;
  const off = WEEK.map((d, k) => near(r.ed[k], r.orb[k]) ? '' : NAMES[k] + ' editor ' + r.ed[k].toFixed(1) + ' orb ' + r.orb[k].toFixed(1)).filter(Boolean);
  ok(B.ENDS[r.e.end] === 'wrap', label + ': bakes as a whole turn that wraps', B.ENDS[r.e.end] + ' span ' + r.e.span);
  ok(!off.length, label + ': reads the weekday the editor shows on every day of the week', off.join('; ') || 'Sun..Sat agree');
  ok(r.e.vmin === 6 && r.e.vmax === 13, label + ': through the domain moved on six days (6..13), not an angle', r.e.vmin + '..' + r.e.vmax + ', zero ' + r.e.zero);
}

// ---- arcs: a fan or a slide clamps rather than wraps, so the editor reads it Monday first
// (owner, 2026-11-28: Monday at the start, Sunday at the far end, its printed track the same) and
// the row bakes over the clock's own 0..7: each weekday's fraction of the arc agrees ----
const ARCS = [
  ['a retrograde day fan', { path: 'retrograde', start: 240, span: 240, cadence: 'jump' }],
  ['a retrograde day fan run anticlockwise', { path: 'retrograde', start: 120, span: -240, cadence: 'jump' }],
  ['a day slider', { path: 'slide', angle: 0, travel: 120, cadence: 'jump' }]
];
for (const [label, m] of ARCS) {
  const r = bakeDay(label, { motion: m });
  if (!r) continue;
  const e = r.e, span = e.vmax - e.vmin;
  const orbT = (d) => Math.max(0, Math.min(1, (((d.getDay() + 6) % 7) - e.vmin) / span));
  const edQ = (d) => Math.max(0, Math.min(1, E.driveUnits('day', m, d) / 7));
  const off = WEEK.map((d, k) => Math.abs(orbT(d) - edQ(d)) < 1e-9 ? '' : NAMES[k] + ' editor ' + edQ(d).toFixed(3) + ' orb ' + orbT(d).toFixed(3)).filter(Boolean);
  ok(B.ENDS[e.end] !== 'wrap' && e.vmin === 0 && e.vmax === 7, label + ': bakes over the clock\u2019s own week, 0..7, clamped', e.vmin + '..' + e.vmax + ' ' + B.ENDS[e.end]);
  ok(!off.length, label + ': stands at the same fraction of its arc as the editor draws it, every day of the week', off.join('; ') || 'Mon..Sun agree');
  ok(edQ(WEEK[1]) === 0 && Math.abs(edQ(WEEK[0]) - 6 / 7) < 1e-9, label + ': Monday at the start of the arc, Sunday at its far end', 'Mon ' + edQ(WEEK[1]) + ', Sun ' + edQ(WEEK[0]).toFixed(3));
}
// a whole turn stays Sunday first in the editor, whatever its motion
ok(E.driveUnits('day', { path: 'rotate', cadence: 'jump' }, SUNDAY) === 0 && E.driveUnits('day', { path: 'disc' }, SUNDAY) === 0,
   'a day hand that turns a whole turn still reads Sunday as 0 (Sunday first, as its round scale prints)');

console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
