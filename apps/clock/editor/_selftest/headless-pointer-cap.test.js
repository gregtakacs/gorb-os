#!/usr/bin/env node
// v1.9.5 D4 (owner): the dial has CLK_AUX_MAX pointer slots (every hand beyond the centre hour,
// minute and seconds, and every sub-dial's hand). The Add a part catalogue refuses "+ Hand" and
// "+ Sub-dial" BEFORE the slots run out, in words, as it already refuses at the moving-layer cap;
// the bake's own refusal of a design over the slots says so in words, with no em dash.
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

const cap = window.GorbBake.caps.aux;
ok(cap === 8, 'the dial has eight pointer slots (CLK_AUX_MAX)', cap);
const it = new Comp({});
it.ready = true; it.rendering = false; it.budget = () => ({ fps: 8, dev: { pace: 8, cross: 0, cov: 0, why: '' } });
it.state.dial = 'plain'; it.state.playing = false; it.state.hidden = {};
it.state.designs = { plain: E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.plain.design))) };
const card = (label) => it.renderVals().catOpts.find((c) => c.label === label);
const rows = () => it.pointerRows3(it.design()).rows.length;
ok(rows() === 0, 'the plain clock ships no pointer row: its three hands sit in the centre slots', rows());
let added = 0;
// the author presses + Hand while the card allows it
for (let k = 0; k < 20; k++) {
  it.setState({ step: 'parts', tab: 'comps', sel: null, selKind: null });
  const h = card('+ Hand');
  if (!h || h.op < 1) break;
  h.go(); added++;
  ok(rows() <= cap, 'after ' + added + ' added hand(s) the design still fits the slots', rows() + ' of ' + cap);
}
it.setState({ step: 'parts', tab: 'comps', sel: null, selKind: null });
const h = card('+ Hand'), sd = card('+ Small dial');
ok(rows() === cap && added === cap, 'the card lets the author fill every slot and no more', rows() + ' rows after ' + added + ' presses');
ok(!!h && h.op < 1 && h.cursor === 'not-allowed' && h.blurb === W('clock.pointer-slots-full-hand', { cap }), '+ Hand is greyed with the reason in words once the slots are full', h && h.blurb);
ok(!!h && h.tag.includes(W('clock.cap-full-tag')) && !/\bR\d+\b/.test(h.tag + h.blurb), 'its tag says so in words, no rule code', h && h.tag);
ok(!!sd && sd.op < 1 && typeof it.pointersAfter3 === 'function' && it.pointersAfter3('subdial', 'dial', it.design()) === cap + 1, '+ Small dial (a sub-dial brings its own hand) is greyed too', sd && sd.label + ': ' + (sd && sd.blurb));
{ // and with room on the moving layers, a sub-dial is refused for the slots alone, in its own words
  const rc = window.OrbStack.rowCount(it.stackInput());
  ok(rc.rows + 1 <= rc.cap ? sd.blurb === W('clock.pointer-slots-full-subdial', { cap }) : sd.blurb === W('clock.r6-one-more-live-row-would-pass-the', { cap: rc.cap, next: rc.rows + 1 }), 'the small dial’s reason is the limit it meets first', sd && sd.blurb);
}
const before = JSON.stringify(it.design());
if (h) h.go();
ok(JSON.stringify(it.design()) === before && it.state.status === W('clock.pointer-slots-full-hand', { cap }), 'pressing it anyway adds nothing and says why', it.state.status);
// the bake's own refusal, for a design that arrives over the slots (an old file), in words
it.upd((d) => { d.comps.push({ id: 'hx', type: 'hand', host: 'dial', shows: 'hours24' }); });
const ref = it.pointerRows3(it.design()).refuses.join(' ');
const want = W('clock.rows-pointers-exceed-the-dial-s-cap', { rows: cap + 1, cap });
ok(rows() === cap + 1 && ref.indexOf(want) >= 0, 'a design over the slots (one that arrives so, from an old file) is refused at the bake, in those words', rows() + ': ' + ref);
ok(!/—/.test(want) && /Remove a hand/.test(want) && !/\{/.test(want), 'the bake’s refusal says it in words, with no em dash', want);
ok(!/—/.test(W('clock.pointer-slots-full-hand', { cap }) + W('clock.pointer-slots-full-subdial', { cap })), 'the cards’ reasons carry no em dash');

console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
