#!/usr/bin/env node
// A digital watch (v1.9.5, orchestrator ruling; the old Orb Studio's CASIO themes hide every hand):
// a dial tells the time with a hand OR a shown line naming the hour and the minute -- a "Logo or
// words" Date (custom format) line or a custom Date window, in a colour that draws, on a face. Only a
// dial with neither is refused, and the refusal names both ways to fix it.
//
//   node headless-digital.test.js
'use strict';
require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
const Comp = global.ClockLogic(DCLogic), W = global.OrbStudio.words('clock');
const gate = (comps, turning) => (typeof Comp.noTimeRefusal === 'function' ? Comp.noTimeRefusal(E.canonDesign({ comps }), turning || 0) : 'no gate');
const line = (x) => Object.assign({ id: 'f1', type: 'flare', host: 'dial', angle: 0, dist: 60, size: 16, icon: 'datetext' }, x);
const win = (x) => Object.assign({ id: 'w1', type: 'window', host: 'dial', angle: 90, dist: 150, size: 1, style: 'frame', shows: 'custom' }, x);
const REFUSE = W('clock.not-baked-this-dial-tells-no-time');

// a CASIO-like dial: no hand at all, the time as a digits line, the date beside it
const casio = [line({ fmt: '%H:%M', timeDigits: true, font: 'dseg7', color: '#202020' }), line({ id: 'f2', fmt: 'ddd DD', dist: 120 })];
ok(gate(casio) === null, 'a hands-free digital dial (a %H:%M digits line) bakes', String(gate(casio)));
ok(gate([line({ fmt: '%-I:%M %p' })]) === null, 'a 12-hour words line with dashes tells the time');
ok(gate([win({ fmt: '%I:%M %p' })]) === null, 'so does a Date window naming the hour and minute');
// still refused
ok(gate([line({ fmt: 'ddd DD MMM' })]) === REFUSE, 'a dial with only a date line is still refused');
ok(gate([line({ fmt: '%H:%M', color: 'none' })]) === REFUSE, 'a time line drawn in no colour is still refused');
ok(gate([line({ fmt: '%H:%M', opacity: 0 })]) === REFUSE, 'so is one faded to nothing');
ok(gate([line({ fmt: '%H' })]) === REFUSE && gate([line({ fmt: '%M:%S' })]) === REFUSE, 'an hour without minutes, or minutes without the hour, does not tell the time');
ok(gate([line({ fmt: '%H:%M', host: 'plate' })]) === REFUSE, 'a line on the movement plate is not a dial line');
ok(gate([win({ shows: 'date' })]) === REFUSE && gate([]) === REFUSE, 'a built-in date window, or nothing at all, is refused');
ok(/hand/.test(REFUSE) && /%H:%M/.test(REFUSE) && REFUSE.indexOf('—') < 0, 'the refusal says what fixes it: a hand, or a line showing the hour and minute', REFUSE);
// hands, pointers and wheels tell the time as before; every template has them
ok(gate([], 1) === null, 'a dial with a turning row bakes as before');
const noTime = Object.keys(E.PRESETS).filter((k) => {
  const D = E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS[k].design)));
  return !(D.comps || []).some((c) => c.type === 'hand' || c.type === 'wheel') && Comp.timeLines(D).length === 0;
});
ok(!noTime.length, 'every template tells the time by a hand or a wheel, so none changes', noTime.join(','));
console.log(fails ? fails + ' of ' + checked + ' FAILED' : 'all ' + checked + ' digital checks pass');
process.exit(fails ? 1 : 0);
