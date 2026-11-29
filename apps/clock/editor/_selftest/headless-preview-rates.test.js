#!/usr/bin/env node
// preview-rates 2 (docs/specs/preview-rates-2-rate-preview-tests.md): the rate-preview suite. The
// owner ruling of 2026-11-28 says the preview moves exactly as the readout states — hands at the
// hands' rate, gears at the gears' rate, N fps is N discrete steps, one clock when the two numbers
// are equal. Step 1 (delegate/two-clock-timer) put one `_ratePair()` under all three of the ticker,
// the restart key and the slow chip, and ran the beat machine over one ticker with integer
// accumulators. This file is the contract those seams owe, decided without a browser and without
// real time: a fake `OrbTheme.ticker` records every beat source and hands back a manual pump, and
// the wall clock is a field, so every count below is a number and not a tolerance.
'use strict';
require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
const G4 = require(require('./runtime-paths.js').BAKER);
global.GorbBake = window.GorbBake = window.GorbBake || G4;
require('../clock-logic.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const DCLogic = function () { };
// The commit draws: React's own commit ends in componentDidUpdate's unconditional drawMain, so a
// beat that only moved the bank is observable through the same spy that sees a beat that moved the
// pose. One spy, one number: a beat never paints more than one picture.
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); if (this._commitDraw) this.drawMain(); };
DCLogic.prototype.forceUpdate = function () { };
const Comp = global.ClockLogic(DCLogic);
const W = OrbStudio.words('clock');

// ---- one fake clock for the whole file ----------------------------------------------------------
// The ticker is a recorder: it keeps (fps, slow, cb) and hands back a manual pump, so a beat is a
// call we make and not a wait. Date.now is a field too, and the kit's own previewTime is kept
// reading that field — live is now, pose is 10:09:36, cycle asks the component — because timeMode's
// semantics are part of what H and I pin, and the shared stub ticks a millisecond per read, which
// is not a clock a grid can be asserted against.
const tickers = [];   // {fps, slow, cb, stopped}, in the order they were handed out
global.window.OrbTheme.ticker = (fps, slow, cb) => { const t = { fps, slow, cb, stopped: false }; tickers.push(t); return { stop() { t.stopped = true; } }; };
let NOW = 1764320000000;   // exactly on the second, so a tick's own floor is readable
global.Date.now = () => NOW;
const RealDate = Date;
global.window.OrbTheme.previewTime = function (mode, modes) {
  const d = new RealDate(NOW);
  if (mode === 'pose') { d.setHours(10, 9, 36, 0); return d; }
  if (mode && mode !== 'live' && modes && typeof modes[mode] === 'function') return modes[mode](d);
  return d;
};

// budgets in the shapes _devPace actually lands: a priced one-rate plan, a landed split, an
// unmeasured tier, and the symmetric heavy-train pair design §7 names.
const bud = (o) => Object.assign({ measured: true }, o, { dev: Object.assign({ cross: 0, cov: 0, why: '' }, o.dev) });
const SPLIT = bud({ fps: 15, dev: { pace: 11, need: 11, model: 11, gears: 4, planned: true } });     // "11 fps · gears 4"
const ONE = bud({ fps: 15, dev: { pace: 11, need: 11, model: 11 } });                                // measured, no split term
const UNMEASURED = bud({ fps: 30, measured: false, dev: { pace: 30, model: null } });               // never measured: the tier
const HEAVY = bud({ fps: 15, dev: { pace: 4, need: 4, model: 4, gears: 11, planned: true } });       // a cheap hand beside a heavy train
const EVEN15 = bud({ fps: 15, dev: { pace: 15, need: 15, model: 15, gears: 15, planned: true } });   // the pair the storm flips to
const GRID = 1000 / 11, EPS = 1e-3;                     // the 1/11 s grid; NOW's own ulp is ~2.4e-4 ms

// the mount: a component that reads an injected budget, with a bank on show and a drawMain that
// records the (pose, frame) pair it pictures — and keeps the bookkeeping the product's own drawMain
// does, because §4's stillness skip reads that pair and not a counter.
const mount = (budget, o) => {
  const it = new Comp({});
  it.ready = true; it.rendering = false;
  it.state.dial = 'sector'; it.state.hidden = {};
  it.state.playing = !(o && o.playing === false);
  it.state.timeMode = (o && o.timeMode) || 'live';
  it.state.slow = !!(o && o.slow);
  it.budget = typeof budget === 'function' ? budget : () => budget;
  it.gt = (o && o.bank === false) ? [] : new Array(it.B).fill(0).map(() => ({ c: 1 }));  // length B, all truthy
  const rec = { draws: 0, poses: [], dates: [], frames: [], perBeat: 0, maxPerBeat: 0 };
  it._commitDraw = true;
  it.drawMain = () => {
    const d = it.poseNow();                                        // what the canvas would be posed at
    it._drawnMs = d.getTime(); it._drawnFrame = it.state.frame;    // as clock-logic.js's drawMain does
    rec.draws++; rec.perBeat++; rec.maxPerBeat = Math.max(rec.maxPerBeat, rec.perBeat);
    rec.poses.push(it._poseMs); rec.dates.push(d.getTime()); rec.frames.push(it.state.frame);
  };
  return { it, rec };
};
// the wall clock a real ticker would have seen: beat i of a master running `master` beats a second,
// in whole milliseconds and never before the grid point that beat is worth. The index is per mount
// and cumulative across restarts, so the wall never runs backwards under a re-price.
const clock = (T0) => ({ i: 0, T0, step(master) { this.i++; NOW = T0 + Math.ceil(this.i * 1000 / master); return NOW; } });
// one beat: advance the fake wall, pump the live ticker, and report what moved
const beat = (it, rec, w, master) => {
  const T = tickers[tickers.length - 1];
  const p0 = it._poseMs, f0 = it.state.frame, d0 = rec.draws;
  rec.perBeat = 0;
  w.step(master); T.cb();
  return { pose: it._poseMs > p0 ? 1 : 0, frame: (it.state.frame - f0 + it.B) % it.B, draws: rec.draws - d0 };
};
const count = (it, rec, w, master, n) => {
  let poses = 0, frames = 0, draws = 0;
  for (let i = 0; i < n; i++) { const m = beat(it, rec, w, master); poses += m.pose; frames += m.frame; draws += m.draws; }
  return { poses, frames, draws };
};
const distinct = (a) => [...new Set(a)].length;
const live = (from) => tickers.slice(from).filter((t) => !t.stopped);
const NOOP = ['buildGate', 'liveSoon', 'selectSomething', 'drawLayers', 'drawHandOpts', 'drawArtThumbs',
  'dialThumbs', 'caseThumbs', 'glassPickThumbs', 'ensureFont', 'scrollToAnchor'];

// ================================= A. the one rate function ========================================
{
  const it = mount(SPLIT).it;
  const p = it._ratePair();
  ok(p.hands === 11 && p.gears === 4, 'A1 a landed split prices the pair the readout quotes', JSON.stringify(p));
  ok(it.devFps() === 11 && it.devFps() === p.hands, 'A1b devFps() is one source: the pair’s own hands rate', String(it.devFps()));
  const one = mount(ONE).it._ratePair(), un = mount(UNMEASURED).it._ratePair();
  ok(one.hands === 11 && one.gears === one.hands, 'A2 a measured dial with no split term runs one clock', JSON.stringify(one));
  ok(un.hands === 30 && un.gears === 30, 'A2b a budget that was never measured is the tier, both rates', JSON.stringify(un));
  const hostile = [0, NaN, Infinity, -3, 4.7].map((g) => mount(bud({ fps: 15, dev: { pace: 11, model: 11, gears: g, planned: true } })).it._ratePair());
  ok(hostile.every((q) => Number.isInteger(q.gears) && q.gears >= 1 && q.gears <= 15),
    'A3 a split term of 0, NaN, Infinity, -3 or 4.7 lands inside [1, b.fps] as an integer', hostile.map((q) => q.gears).join(','));
  ok(hostile[4].gears === 5, 'A3b 4.7 rounds to the grid it is priced on: 5', String(hostile[4].gears));
  ok(hostile.every((q) => q.hands === 11), 'A3c a hostile gears term never moves the hands rate', hostile.map((q) => q.hands).join(','));
  const nan = mount(bud({ fps: 15, dev: { pace: NaN, model: NaN } })).it._ratePair();
  ok(nan.hands === 15 && nan.gears === 15, 'A3d a pace and a model that are both NaN fall back to the tier, both clocks', JSON.stringify(nan));
  let threw = null, zero = null;
  try { zero = mount(bud({ fps: 0, dev: { pace: NaN, model: null } })).it._ratePair(); } catch (e) { threw = e.message; }
  ok(!threw && Number.isFinite(zero.hands) && Number.isFinite(zero.gears) && zero.hands >= 1 && zero.gears >= 1,
    'A4 a budget whose tier is 0 costs no throw and no NaN: the clamp’s floor answers', threw || JSON.stringify(zero));
}

// ================== B. one ticker drives it; equal rates are exactly today ========================
{
  const base = tickers.length;
  const { it, rec } = mount(ONE, {});
  it.startTimer();
  ok(tickers.length - base === 1, 'B1 one ticker drives the one canvas — the kit’s one-interval contract stands', String(tickers.length - base));
  const T = tickers[base];
  ok(T.fps === it.devFps() && T.fps === 11, 'B2 the equal-rate pair beats at devFps(), the number the pane quotes', T.fps + ' fps');
  ok(T.slow === it.state.slow, 'B3 the ticker carries the state’s own slow flag', String(T.slow));
  it._tick.stop();
  ok(T.stopped === true, 'B4 the handle’s stop is the beat’s stop', String(T.stopped));
  it.startTimer();
  ok(T.stopped === true && tickers.length - base === 2, 'B5 a restart stops its predecessor before it asks for a beat source', String(tickers.length - base));
  ok(live(base).length === 1, 'B6 and so exactly one interval is live across a restart', String(live(base).length));
  it._tick.stop();
  ok(live(base).length === 0, 'B7 componentWillUnmount’s stop is a stopped ticker, not a leaked one', String(live(base).length));
}

// ================= C. a split runs the master clock and the beats are exact =======================
{
  const base = tickers.length;
  const { it, rec } = mount(SPLIT, {});
  it.startTimer();
  ok(tickers[base].fps === 11, 'C1 the split runs one ticker at the master rate, max(11, 4)', String(tickers[base].fps));
  const w = clock(NOW);
  const c1 = count(it, rec, w, 11, 11);
  ok(c1.poses === 11 && c1.frames === 4, 'C2 11 master beats move 11 hand poses and 4 gear frames, exactly', JSON.stringify(c1));
  const c15 = count(it, rec, w, 11, 165 - 11);
  ok(c15.poses === 165 - 11 && c15.frames === 60 - 4, 'C3 the next 14 seconds add 154 poses and 56 frames: 165 and 60 by now — the accumulators are exact', JSON.stringify(c15));
  const c60 = count(it, rec, w, 11, 660 - 165);
  ok(c60.poses === 660 - 165 && c60.frames === 240 - 60, 'C4 to the minute it is 660 poses and 240 frames, the readout’s own two numbers', JSON.stringify(c60));
  const c900 = count(it, rec, w, 11, 9900 - 660);
  ok(c900.poses === 9900 - 660 && c900.frames === 3600 - 240,
    'C5 fifteen of those minutes add 9240 poses and 3360 frames — no phase drift, no lost beat', JSON.stringify(c900));
  ok(rec.maxPerBeat <= 1, 'C6 no beat ever paints twice: one canvas, one composite a beat', String(rec.maxPerBeat));
  it._tick.stop();
}

// ============== D. quantization — "11 fps" is eleven discrete steps, not a blur ===================
{
  const { it, rec } = mount(ONE, {});           // a sweep stub at hands 11
  it.startTimer();
  const w = clock(NOW);
  count(it, rec, w, 11, 11);                    // one pumped second
  const posed = [...new Set(rec.poses)];
  ok(distinct(rec.dates) === 11, 'D1 one pumped second shows 11 distinct posed times and only those 11', distinct(rec.dates) + ' distinct');
  ok(posed.every((ms) => Math.abs(ms * 11 / 1000 - Math.round(ms * 11 / 1000)) < EPS),
    'D2 every posed time sits on the 1/11 s grid: no intermediate millisecond reaches the canvas', posed.length + ' posed times');
  ok(posed.slice(1).every((ms, i) => Math.abs((ms - posed[i]) - GRID) < EPS),
    'D3 consecutive poses are exactly one 1/11 s step apart', ((posed[posed.length - 1] - posed[0]) / GRID).toFixed(3) + ' steps over ' + posed.length + ' poses');
  rec.poses.length = 0; rec.dates.length = 0;
  count(it, rec, { step() { return NOW; } }, 11, 5);   // five beats with the wall held still
  ok(distinct(rec.poses) <= 1, 'D4 hold the wall and the pose holds: a beat paints no sub-beat motion', distinct(rec.poses) + ' posed time(s) over 5 held beats');
  it._tick.stop();
}

// =========== E. a ticked hand is stepped by the same clock, at its own number of steps ===========
{
  const base = tickers.length;
  const { it, rec } = mount(ONE, {});            // the readout says 11 fps whatever the seconds hand does
  it.setCfg('tick', '2');                       // owner's "2" step: the hand beats twice a second
  ok(it.cfg().tick === '2', 'E1 the ticked regime is the one the pane is priced with', String(it.cfg().tick));
  rec.poses.length = 0; rec.dates.length = 0; rec.draws = 0;   // setCfg drew once, on the way in
  it.startTimer();
  ok(tickers[base].fps === 11, 'E2 a ticked seconds hand does not slow the clock the preview runs on', String(tickers[base].fps));
  const w = clock(NOW);
  count(it, rec, w, 11, 10);                     // ten beats: still inside the first second
  const posed = [...new Set(rec.poses)];
  const face = (tick) => E.face(Object.assign({
    design: E.canonDesign({ comps: [{ id: 'h3', type: 'hand', host: 'dial', shows: 'second' }] })
  }, { finish: 'brass', train: 'classic', frames: 16, beats: 1, hands: 'breguet', handFinish: 'blued', tick }));
  const handOf = (tick) => face(tick).hands.find((x) => x.id === 'h3');
  const tw = handOf('2'), sw = handOf('sweep');
  const ticked = distinct(posed.map((ms) => E.handAngle(tw, new Date(ms)).toFixed(12)));
  const swept = distinct(posed.map((ms) => E.handAngle(sw, new Date(ms)).toFixed(12)));
  ok(posed.length === 10 && ticked === 2,
    'E3 the ticked hand takes exactly its own 2 steps across the 10 posed times of that second', ticked + ' angles over ' + posed.length + ' poses');
  ok(swept === posed.length, 'E4 the same posed times move a sweep hand every beat: one clock, two readings of it', swept + ' of ' + posed.length);
  it._tick.stop();
}

// ================== F. a beat can move one clock and not the other ===============================
{
  // The symmetric row of design §7: a heavy train beside a cheap hand. The master is the train's
  // 11, so the first two beats step the bank and leave the hands on their old time.
  const base = tickers.length;
  const { it, rec } = mount(HEAVY, {});
  it.startTimer();
  ok(tickers[base].fps === 11, 'F1 the master is the faster of the two rates, whichever side it sits on', String(tickers[base].fps));
  const w = clock(NOW);
  let gearOnly = 0, handOnly = 0, both = 0, neither = 0;
  for (let i = 0; i < 11; i++) {
    const m = beat(it, rec, w, 11);
    if (m.frame && !m.pose) gearOnly++; else if (m.pose && !m.frame) handOnly++; else if (m.pose && m.frame) both++; else neither++;
  }
  ok(gearOnly === 7 && handOnly === 0 && both === 4 && neither === 0,
    'F2 11 beats of (hands 4, gears 11): 7 bank-only beats, 4 beats where both move, none idle', JSON.stringify({ gearOnly, handOnly, both, neither }));
  ok(rec.maxPerBeat === 1, 'F3 a bank-only beat still paints exactly one picture — the frame rides the same commit', String(rec.maxPerBeat));
  it._tick.stop();
  // and the other way round: (11, 4) opens with two hand-only beats before the train's first step
  const { it: it2, rec: rec2 } = mount(SPLIT, {});
  it2.startTimer();
  const w2 = clock(NOW);
  const m1 = beat(it2, rec2, w2, 11), m2 = beat(it2, rec2, w2, 11);
  ok(m1.pose === 1 && m1.frame === 0 && m2.pose === 1 && m2.frame === 0,
    'F4 the first two beats of (11, 4) move the hands and hold the bank', JSON.stringify([m1, m2]));
  ok(rec2.draws === 2 && distinct(rec2.frames) === 1, 'F5 and the bank really did not move on them', rec2.draws + ' draws, frames ' + JSON.stringify(rec2.frames));
  it2._tick.stop();
}

// ============================ G. a re-price storm, one live ticker ===============================
{
  const base = tickers.length;
  let n = 0;                                       // flips the priced pair before every other beat
  const { it, rec } = mount(() => (n % 2 ? SPLIT : EVEN15), {});
  NOOP.forEach((k) => { it[k] = () => { } });
  it.remeasureSoon = () => 'priced';               // the dial-only branch: nothing to re-price here
  it.startTimer();
  let backwards = 0, restarts = 0, prevPose = it._poseMs, prevFrame = it.state.frame;
  for (let i = 1; i <= 100; i++) {
    if (i % 2 === 0) n++;
    NOW += 100;                                    // monotone wall: the two grids both fit inside it
    const before = tickers.length;
    it.componentDidUpdate();                       // §3's restart key: hands|gears|slow
    if (tickers.length > before) restarts++;
    const T = live(base)[0];
    T.cb();
    const fwd = (it.state.frame - prevFrame + it.B) % it.B;
    if (it._poseMs < prevPose || fwd > it.B / 2) backwards++;
    prevPose = it._poseMs; prevFrame = it.state.frame;
  }
  ok(restarts === 50, 'G1 fifty re-prices restart the beat source exactly fifty times', String(restarts));
  ok(live(base).length === 1 && tickers.length - base === 51, 'G2 one live interval across the whole storm, fifty retired with it', live(base).length + ' live of ' + (tickers.length - base));
  ok(backwards === 0, 'G3 no restart ever moved a posed time or a bank frame backwards', backwards + ' reversals in 100 beats');
  n = 1; it.componentDidUpdate();                  // settle on the split for good
  const T = live(base)[0];
  ok(T.fps === 11 && it._lastF === 11 && it._lastG === 4, 'G4 the settled pair is the one the ticker beats at', T.fps + ' fps, pair ' + JSON.stringify(it._ratePair()));
  const w = clock(NOW);
  const c = count(it, rec, w, 11, 11);
  ok(c.poses === 11 && c.frames === 4, 'G5 and after settling the beats match that pair with C’s exact numbers', JSON.stringify(c));
  it._tick.stop();
}

// =================== H. a still pose stays still: no repaint, whatever the pump ===================
{
  const NB = 30;                                   // beats to pump per case
  // H1: the paused PHOTOGRAPH. §4's stillness is a stopped repaint, not a slower one.
  const { it, rec } = mount(SPLIT, { playing: false, timeMode: 'pose' });
  it.startTimer();
  const d1 = it.poseNow().getTime();
  count(it, rec, clock(NOW), 11, NB);
  ok(rec.draws === 1 && distinct(rec.dates) === 1, 'H1 a paused photograph takes 30 beats and one repaint: the first', rec.draws + ' draws, ' + distinct(rec.dates) + ' posed date');
  ok(rec.dates[0] === d1, 'H1b and the date it holds is the 10:09:36 pose it started on', new Date(rec.dates[0]).toISOString().slice(11, 19));
  it._tick.stop();
  // H2: paused on live time with no bank on show — the same stillness from the other side.
  const { it: it2, rec: rec2 } = mount(SPLIT, { playing: false, timeMode: 'live', bank: false });
  it2.startTimer();
  const d2 = it2.poseNow().getTime();
  count(it2, rec2, clock(NOW), 11, NB);
  ok(rec2.draws === 1 && distinct(rec2.dates) === 1 && rec2.dates[0] === d2,
    'H2 paused with nothing to step: one repaint, and the moment E6 froze is the moment held', rec2.draws + ' draws');
  it2._tick.stop();
  // H3: the review's Q1 — paused, the train still turns; only the hands hold their moment.
  const { it: it3, rec: rec3 } = mount(SPLIT, { playing: false, timeMode: 'live' });
  it3.startTimer();
  const d3 = it3.poseNow().getTime();
  const r3 = count(it3, rec3, clock(NOW), 11, NB);
  ok(r3.frames === 10, 'H3 Q1: paused, the gears of an 11/4 plan still step 10 bank frames in 30 beats', JSON.stringify(r3));
  ok(distinct(rec3.dates) === 1 && rec3.dates[0] === d3, 'H3b and the hands held the instant the pause took', distinct(rec3.dates) + ' posed date over ' + rec3.draws + ' repaints');
  it3._tick.stop();
}

// ==================== I. a hidden window: no restart, no burst, no lost moment ===================
{
  const base = tickers.length;
  const { it, rec } = mount(ONE, {});
  it.startTimer();                                 // the clock is running; this clause is the handler
  const added = [];
  global.window.addEventListener = (t, fn) => added.push([t, fn]);
  global.window.removeEventListener = () => { };
  global.document.addEventListener = (t, fn) => added.push([t, fn]);
  it.buildMovement = async () => { };               // the mount's first build is not this clause
  it.componentDidMount().catch(() => { });          // the async tail is the art bank, not the clock
  const vis = added.find((a) => a[0] === 'visibilitychange');
  ok(!!vis && vis[1] === it._vis, 'I1 the mount subscribes the component’s own visibilitychange handler', added.map((a) => a[0]).join(','));
  const T = live(base)[0];
  ok(!!T && tickers.length - base === 1, 'I2 the handler’s own mount costs no second beat source', String(tickers.length - base));
  global.document.hidden = true; vis[1]();
  ok(it.state.playing === true && live(base).length === 1 && live(base)[0] === T,
    'I3 hiding changes nothing about the clock: same rate, same interval, still playing as shipped', 'playing ' + it.state.playing + ', live ' + live(base).length);
  it.rendering = true; vis[1](); it.rendering = false;
  ok(it.state.status === W('clock.movement-render-paused-this-window'),
    'I4 the one thing hiding says is what a frozen task queue owes the render loop', JSON.stringify(it.state.status));
  // a throttled pump: the timer starves a hidden window, so one beat per fake second and a minute
  // of wall between them. The accumulators are phase-relative: they replay nothing.
  const t0 = NOW;
  let steps = 0, draws0 = rec.draws, prev = it._poseMs;
  for (let i = 0; i < 5; i++) {
    NOW = t0 + (i + 1) * 60007; T.cb();
    if (it._poseMs > prev) steps++;
    prev = it._poseMs;
  }
  ok(steps === 5 && rec.draws - draws0 === 5, 'I5 five throttled beats over five minutes: five poses, five repaints — no catch-up burst, no skipped moment', steps + '/' + (rec.draws - draws0));
  global.document.hidden = false; vis[1]();
  NOW += 300; T.cb();
  ok(Math.abs(it._poseMs - it.quantize(new Date(NOW))) < EPS,
    'I6 the first beat back re-poses on the quantized wall time, within a step of it', (NOW - it._poseMs).toFixed(3) + ' ms behind');
  ok(live(base).length === 1 && live(base)[0] === T, 'I7 and showing the window again restarts nothing', String(live(base).length));
  it._tick.stop();
  global.document.hidden = false;
}

// ======================= J. slow is a fifth, and says so with both rates =========================
{
  const base = tickers.length;
  const face = E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.sector.design)));
  const chip = (slow) => {
    const { it } = mount(SPLIT, { slow });
    it.state.tab = 'timing'; it.state.step = 'timing';
    it.state.designs = { sector: face };
    return it.renderVals0();
  };
  const v = chip(true);
  ok(v.slowLabel === W('clock.dev-fps-gears-gears', { dev: 2, gears: 1 }),
    'J1 the slow chip quotes both fifths of an 11/4 plan, on the key the pane already uses', JSON.stringify(v.slowLabel));
  ok(chip(false).slowLabel === W('clock.dev-fps-gears-gears', { dev: 11, gears: 4 }),
    'J2 out of slow the same chip says what the readout says, both whole rates', JSON.stringify(chip(false).slowLabel));
  const { it } = mount(SPLIT, { slow: true });
  it.startTimer();
  ok(tickers[base].fps === 11 && tickers[base].slow === true,
    'J3 the ticker is handed the master rate and the flag — the kit’s fifth is the kit’s own', tickers[base].fps + ' fps, slow ' + tickers[base].slow);
  it._tick.stop();
  NOOP.forEach((k) => { it[k] = () => { } }); it.remeasureSoon = () => 'priced';
  it.state.slow = false; it.componentDidUpdate();
  ok(live(base).length === 1 && live(base)[0].fps === 11 && live(base)[0].slow === false,
    'J4 leaving slow re-prices the one beat source and only that one', live(base).length + ' live, slow ' + live(base)[0].slow);
  it._tick.stop();
}

// ================================ K. the rate path added no words ================================
{
  const fs = require('fs'), path = require('path');
  const src = fs.readFileSync(path.join(__dirname, '..', 'clock-logic.js'), 'utf8');
  const words = (window.OrbData || {})['words:clock@en'] || {};
  // only whole literals: 'clock.opt.' + fam + '.' + slug is a family prefix, and the lint walks
  // the same line at tools/text-snapshot.js, which is the gate this clause guards.
  const keys = [...src.matchAll(/\bCW\(\s*'([a-z0-9.-]+)'(?!\s*\+)/g)].map((m) => m[1]);
  const missing = [...new Set(keys)].filter((k) => !(k in words));
  ok(missing.length === 0, 'K1 every word the clock’s own code names is a key the shipped table carries', keys.length + ' uses, ' + missing.slice(0, 4).join(','));
  ok('clock.dev-fps-gears-gears' in words && 'clock.movement-render-paused-this-window' in words,
    'K2 the two copies this feature reads are the pre-existing ones — no key was coined for it', 'clock.dev-fps-gears-gears');
}

console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
