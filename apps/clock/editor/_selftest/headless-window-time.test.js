#!/usr/bin/env node
// D3 (v1.9.5, owner: "Window shows time too"): a Date window whose custom format names the time is
// written live (the stage redraws it as its value changes) and baked as the dial's words rows, the
// way "Logo or words · Date (custom format)" is, with the same "Time as digits" choice; its moving
// layers are counted; a date-only window is drawn and planned exactly as before. And the Tokens help
// names the time tokens (%H %I %M %S %p) wherever it shows.
//
//   node headless-window-time.test.js
'use strict';
require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
require('../stack.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const O = { finish: 'brass', train: 'classic', frames: 4, tick: 'sweep', beats: 1 };
const win = (extra) => Object.assign({ id: 'w1', type: 'window', host: 'dial', angle: 90, dist: 150, size: 1, style: 'frame', shows: 'custom', fmt: 'ddd DD' }, extra || {});
const faceOf = (c) => E.face(Object.assign({}, O, { design: E.canonDesign({ print: 'roman', color: 'cream', comps: [c] }) }));

// ---- the engine: a time window is a blank disc plus a live words line ----------------------------
{
  const f = faceOf(win({ fmt: '%H:%M:%S' })), lay = f.lay;
  const line = lay.flares.find((q) => q.winText && q.id === 'w1'), disc = lay.comps.find((q) => q.id === 'w1');
  ok(!!line && line.icon === 'datetext' && line.fmt === '%H:%M:%S' && line.host === 'dial', 'a %H:%M:%S window carries its words as a datetext line on its host', line && [line.icon, line.fmt, line.host].join(' '));
  ok(!!disc && disc.blank === true && disc.liveTime === true, 'and its disc draws no text of its own (the frame and the disc stay plate paint)');
  ok(Math.abs(line.size * 2 - 15 * disc.k) < 1e-9 && line.weight === 'bold', 'the line is set at the window’s own type size (700, 15 px x its size)', line.size + ' ' + disc.k);
  const a = f.dateFlares(new Date(2026, 10, 27, 9, 24, 5)), b = f.dateFlares(new Date(2026, 10, 27, 9, 24, 5)), c = f.dateFlares(new Date(2026, 10, 27, 9, 24, 6));
  ok(a && a === b && c !== a, 'the stage’s words redraw when the second changes and are reused within it (09:24:05 -> 09:24:06)');
  const P = E.dt.plan(line);
  ok(P.time && P.secs && P.mode === 'glyph', 'as words, the line is one label the orb writes every second', [P.time, P.secs, P.mode].join(' '));
  const fd = faceOf(win({ fmt: '%H:%M', timeDigits: true })), ld = fd.lay.flares.find((q) => q.winText);
  const Pd = E.dt.plan(ld), cells = Pd.mode === 'fixed' ? Pd.parts.filter((p) => p.cell).map((p) => p.cell.texts.length).join(',') : Pd.mode;
  ok(ld.timeDigits === true && cells === '3,10,6,10', 'Time as digits: %H:%M is four digit-image cells, 3+10+6+10 frames, as the words’ own', cells);
  const fr = faceOf(win({ fmt: '%-I:%M %p', wshape: 'circle', textColor: '#ff0000' })), lr = fr.lay.flares.find((q) => q.winText);
  ok(lr.rot === 0 && lr.color === '#ff0000', 'a round window’s line stands level and takes the window’s text colour', lr.rot + ' ' + lr.color);
  const fl = faceOf(win({ fmt: '%H:%M', disc: 'dark' })), ll = fl.lay.flares.find((q) => q.winText);
  ok(ll.color === '#ecdfbf', 'auto ink on a dark disc is the window’s light ink', ll.color);
}
// ---- a date-only window: nothing about it changes ---------------------------------------------
{
  const f = faceOf(win({ fmt: 'ddd DD MMM' })), disc = f.lay.comps.find((q) => q.id === 'w1');
  ok(!f.lay.flares.length && !('blank' in disc) && !('liveTime' in disc), 'a date-only window adds no line and keeps its own text', Object.keys(disc).join(','));
  ok(f.dateFlares(new Date(2026, 10, 27, 9, 24, 5)) === null, 'and the face has no live words at all, so its stage and bake are as before');
  const fdate = faceOf(win({ shows: 'date', fmt: undefined }));
  ok(!fdate.lay.flares.length, 'a built-in date window likewise');
  const fs = faceOf(win({ fmt: 'ddd DD', timeDigits: true }));
  ok(!fs.lay.flares.length && !('blank' in fs.lay.comps[0]), 'a date-only format with the flag left on (the words’ own rule) still draws as a date window');
  const canonD = E.canonDesign({ comps: [win({ shows: 'date', timeDigits: true })] }).comps[0];
  ok(!('timeDigits' in canonD), 'and off any non-custom window');
  const kept = E.canonDesign({ comps: [win({ fmt: '%H:%M', timeDigits: true })] }).comps[0];
  ok(kept.timeDigits === true, 'a custom time window keeps its choice through the serializer');
}
// ---- the moving layers: counted the way the bake ships them ------------------------------------
{
  const S = global.OrbStack, rc = (c) => S.rowCount({ comps: [c], hands: [] }).rows;
  ok(rc(win({ fmt: 'ddd DD' })) === 1 && rc(win({ shows: 'date' })) === 1, 'a date window counts as it did (1)');
  ok(rc(win({ fmt: '%H:%M:%S' })) === 1, 'a time window as words: one line', rc(win({ fmt: '%H:%M:%S' })));
  ok(rc(win({ fmt: '%H:%M:%S', timeDigits: true })) === 6, 'a time window as digits: one row per digit (%H:%M:%S: 6)', rc(win({ fmt: '%H:%M:%S', timeDigits: true })));
  // E7 (v1.9.5): a "Logo or words" Date (custom format) line naming the time is counted the same way
  const line = (x) => Object.assign({ id: 'f1', type: 'flare', host: 'dial', angle: 0, dist: 90, size: 9, icon: 'datetext' }, x);
  ok(rc(line({ fmt: '%H:%M:%S' })) === 1, 'a words line naming the time, as words: one row', rc(line({ fmt: '%H:%M:%S' })));
  ok(rc(line({ fmt: '%H:%M:%S', timeDigits: true })) === 6, 'and as digits: one row per digit (6)', rc(line({ fmt: '%H:%M:%S', timeDigits: true })));
  ok(rc(line({ fmt: '%-I:%M %p', arc: true, timeDigits: true })) === 1, 'round the dial it is one written line whatever the flag', rc(line({ fmt: '%-I:%M %p', arc: true, timeDigits: true })));
  ok(rc(line({ fmt: 'ddd DD MMM' })) === 0 && rc(line({ fmt: undefined })) === 0 && rc({ id: 'f2', type: 'flare', icon: 'star' }) === 0,
    'a date-only line, the default format and a logo keep their count (none)');
  ok(rc(line({ fmt: '%H:%M', host: 'plate' })) === 0 && rc(line({ fmt: '%H:%M', color: 'none' })) === 0, 'a line on the plate or in no colour ships no words rows and counts none');
  {
    const D2 = E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.modern.design)));
    const hands = D2.comps.filter((c) => c.type === 'hand').map((c) => ({ id: c.id }));
    const base = S.rowCount({ comps: D2.comps, hands }).rows, plus = S.rowCount({ comps: D2.comps.concat([line({ fmt: '%H:%M:%S' })]), hands }).rows;
    ok(plus === base + 1, 'adding a %H:%M:%S line to a dial moves its count by one', base + ' -> ' + plus);
  }
}
// ---- the pane: the choice, its count, the tokens help -----------------------------------------
{
  const DCLogic = function () { };
  DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
  DCLogic.prototype.forceUpdate = function () { };
  const Comp = global.ClockLogic(DCLogic), W = global.OrbStudio.words('clock');
  const it = new Comp({});
  it.ready = true; it.rendering = false; it.budget = () => ({ fps: 8, dev: { pace: 8, cross: 0, cov: 0, why: '' } });
  it.state.dial = 'modern'; it.state.playing = false; it.state.hidden = {};
  const D = E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.modern.design)));
  D.comps.push(win({ id: 'tw', fmt: '%H:%M:%S' }), { id: 'tf', type: 'flare', host: 'dial', angle: 0, dist: 90, size: 9, icon: 'datetext', fmt: 'ddd DD' });
  it.state.designs = { modern: D };
  const pane = (id) => { Object.assign(it.state, { sel: id, selKind: 'comp', step: 'parts', tab: 'comps' }); return it.renderVals().fields; };
  const text = (fs) => fs.map((f) => [f.label, f.valText, f.note, f.tip, (f.opts || []).map((o) => o.label).join('|')].join(' ')).join('\n');
  const tw = text(pane('tw'));
  ok(tw.indexOf(W('clock.time-as-digits')) >= 0 && tw.indexOf(W('clock.as-digits')) >= 0, 'the window’s pane offers Time as digits for a time format');
  ok(tw.indexOf(W('clock.window-time-rows', { rows: 1 })) >= 0, 'and says how many moving layers it costs');
  const help = W('clock.time-tokens-help');
  ['%H', '%I', '%M', '%S', '%p', '24-hour', '12-hour'].forEach((t) => ok(help.indexOf(t) >= 0, 'the time tokens help names ' + t));
  ok(tw.indexOf(help) >= 0, 'the window’s pane shows the time tokens');
  const tf = text(pane('tf'));
  ok(tf.indexOf(help) >= 0, 'the words’ Date (custom format) pane shows them too');
  // E7: the Add-a-part catalogue greys the live parts once the time's words rows fill the cap
  {
    const cat = () => { Object.assign(it.state, { sel: null, selKind: null, step: 'parts', tab: 'comps' }); return it.renderVals().catOpts || []; };
    const winRow = () => cat().find((o) => o.label.indexOf(W('comp.window')) >= 0);
    const free = winRow();
    const lines = [0, 1, 2, 3].map((i) => ({ id: 'tl' + i, type: 'flare', host: 'dial', angle: 90 * i, dist: 60, size: 9, icon: 'datetext', fmt: '%H:%M:%S', timeDigits: true }));
    D.comps.push(...lines);
    const full = winRow();
    ok(free && free.op === 1 && full && full.op < 1 && full.tag.indexOf(W('clock.cap-full-tag')) >= 0 && !/\bR\d\b/.test(full.tag), 'four %H:%M:%S lines as digits (24 rows) grey the Date window out of Add a part, tagged in words (no rule code)', (free && free.op) + ' -> ' + (full && full.op + ' ' + full.tag));
    D.comps.splice(D.comps.length - 4, 4);
  }
  D.comps.find((c) => c.id === 'tw').fmt = 'ddd DD';
  const td = text(pane('tw'));
  ok(td.indexOf(W('clock.time-as-digits')) < 0, 'a date-only window is not offered the time choice');
}
// ---- the bake: the window's words are the clock's own label, its panel clear (the empty frame) ----
{
  const DCLogic = function () { };
  DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
  DCLogic.prototype.forceUpdate = function () { };
  const Comp = global.ClockLogic(DCLogic), it = new Comp({});
  it.ready = true; it.rendering = false; it.budget = () => ({ fps: 8, dev: { pace: 8, cross: 0, cov: 0, why: '' } });
  it.state.dial = 'modern'; it.state.playing = false; it.state.hidden = {};
  const D = E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.modern.design)));
  D.comps.push(win({ id: 'tw', fmt: '%H:%M:%S' }));
  it.state.designs = { modern: D };
  const fc = it.face(), blank = () => new Uint8Array(466 * 466 * 4);
  const ct = it.textPass3(fc, blank);
  ok(ct && !ct.refuse && ct.labels.length === 1 && ct.labels[0].panel === null && ct.fonts.length === 1,
    'baked: a time window as words is one label the clock writes, with no panel (the baker ships the empty 0x0 frame)', JSON.stringify(ct && { labels: ct.labels.length, panel: ct.labels[0] && ct.labels[0].panel, fonts: ct.fonts.length }));
  const B = global.GorbBake;
  if (B && B.bakeClock3) {
    const pl = { rgba: new Uint8Array(466 * 466 * 4).fill(255), w: 466, h: 466 };
    const lb = ct.labels[0], fo = ct.fonts[0];
    const sec = B.verifyBundle3(B.bakeClock3({ name: 'w', plate: pl, clockText: { fonts: [fo], picks: [], labels: [lb] } }).bytes).sections[0];
    const l = sec.blob.elements.find((e) => e['class'] === 8 && e.kind === 2), sp = l && sec.blob.sprites[l.frame0];
    ok(!!sp && sp.size === 0 && sp.w === 0 && sp.h === 0 && l.w === lb.w && l.h === lb.h,
      'and the baker ships that label\u2019s panel as the empty frame (0x0, 0 B), the row keeping its own box', JSON.stringify(sp) + ' ' + (l && l.w + 'x' + l.h));
  }
}
console.log(fails ? fails + ' of ' + checked + ' FAILED' : 'all ' + checked + ' window-time checks pass');
process.exit(fails ? 1 : 0);
