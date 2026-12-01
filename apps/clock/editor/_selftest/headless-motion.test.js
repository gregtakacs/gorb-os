// D41 G3: a hand's motion in the composer. The drive twin must land where the dial's
// own drive function lands (the figures here are tools/host_drive_test.py's hand-worked
// vectors), the bake must encode each path in the columns orb_clock3.c reads, and the
// Hands tab must offer the controls. The two exercise presets ride every path.
require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const near = (a, b, e) => Math.abs(a - b) <= (e || 1e-9);
const at = (h, m, s, ms) => new Date(2026, 10, 1, h, m, s, ms || 0);

// ---- the drive twin, against the firmware's vectors ----
ok(near(E.driveUnits('second', { cadence: 'step', steps: 2 }, at(1, 2, 10, 600)), 10.5), 'step 2: 10.6 s shows 10.5');
ok(near(E.driveUnits('second', { cadence: 'step', steps: 2 }, at(1, 2, 10, 400)), 10), 'step 2: 10.4 s shows 10.0');
ok(near(E.driveUnits('second', { cadence: 'step', steps: 8 }, at(1, 2, 10, 300)), 10.25), 'step 8: 10.3 s shows 10.25');
ok(near(E.driveUnits('minute', { cadence: 'jump' }, at(12, 34, 59, 900)), 34), 'jump: the minute holds at 12:34:59.9');
ok(near(E.driveUnits('minute', { cadence: 'sweep' }, at(12, 34, 30)), 34.5), 'sweep: 12:34:30 is 34.5');
ok(near(E.driveUnits('second', { cadence: 'stop-to-go' }, at(1, 2, 29, 250)), 30), 'stop-to-go: 29.25 s is half way round');
ok(near(E.driveUnits('second', { cadence: 'stop-to-go' }, at(1, 2, 59, 900)), 60), 'stop-to-go: rests at the top past 58.5 s');
ok(near(E.driveUnits('hour', { cadence: 'jump' }, at(18, 59, 59)), 6), 'jump hour: 18:59 still reads 6');

// ---- the paths ----
const deg = (r) => (r * 180) / Math.PI;
ok(near(deg(E.motionPose({ path: 'retrograde', start: 210, span: 120 }, 12, 6).a), 270), 'a fan from 210 over 120: 6 o’clock reads at 270');
ok(near(deg(E.motionPose({ path: 'retrograde', start: 210, span: 120 }, 12, 14).a), 330), 'and stops at its span past the domain');
ok(near(deg(E.motionPose({ path: 'disc', start: 90 }, 12, 3).a), 0), 'a disc indexed at 3 o’clock turns 3 under it');
const sl = E.motionPose({ path: 'slide-x', from: -70, travel: 160 }, 60, 30);
ok(sl.a === 0 && near(sl.d[0], 10) && sl.d[1] === 0, 'a slide from -70 over 160 sits at +10 at half its domain', JSON.stringify(sl));
ok(E.motionPose({ path: 'slide-y', from: -70, travel: 160 }, 60, 60).d[1] === 90, 'a vertical slide travels on y');
ok(!E.motionOn({ path: 'rotate', cadence: 'inherit' }) && E.motionOn({ cadence: 'jump' }) && E.motionOn({ path: 'disc' }),
   'only a path or a cadence of its own counts as motion');

// ---- ease: the same curves the dial's ease_pose draws, read from the wall clock ----
const ezs = E.easeOf('minute', { cadence: 'jump', ease: 120 });
ok(ezs(at(1, 2, 0, 0)) && near(ezs(at(1, 2, 0, 60)).bump, 1), 'a jumping minute settles: half way through 120 ms is the full overshoot');
ok(ezs(at(1, 2, 0, 130)) === null, 'and the settle is over by 120 ms');
ok(E.easeOf('second', { cadence: 'step', steps: 1, ease: 120 })(at(1, 2, 3, 10)) === null, 'a seconds step never settles');
const ezf = E.easeOf('minute', { path: 'retrograde', cadence: 'sweep', ease: 400 });
ok(ezf(at(1, 0, 0, 200)).fly && near(ezf(at(1, 0, 0, 200)).sm, 0.5), 'a minute fan flies back over 400 ms at the top of the hour');
ok(ezf(at(1, 0, 1, 0)) === null, 'and travels plainly after');
ok(E.easeOf('hour', { cadence: 'jump' })(at(1, 0, 0)) === null, 'no ease, no animation');

// ---- the presets that exercise them ----
const OPTS = { finish: 'train', plate: 'train', tick: 'sweep', glow: 1, temp: 2200 };
const faceOf = (k) => { const P = E.PRESETS[k]; return E.face(Object.assign({}, OPTS, { design: E.canonDesign(JSON.parse(JSON.stringify(P.design))), train: P.train || 'classic', hands: P.hands, handFinish: P.handFinish })); };
const flux = faceOf('flux'), orbit = faceOf('orbit');
// D43 P5c: a preset's hands are comps with their own ids; 'centre-<shows>' names the dial's hand of that kind
const fh = (f, id) => f.hands.find((h) => h.id === id) || f.hands.find((h) => !h.sub && 'centre-' + h.kind === id);
// D43 P5d.2: Flux is built from faces -- its hour and minute sweep fans, its seconds a slider. Since
// 2026-11-05 a face never drives a hand: each hand owns the arc or the track it was fitted to
const fluxD = E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.flux.design))), fluxH = (id) => fluxD.comps.find((c) => c.id === id);
ok(fh(flux, 'h1').motion.path === 'retrograde' && fh(flux, 'h2').motion.path === 'retrograde' && !fh(flux, 'h1').motion.fromFace && fluxH('h1').motion.path === 'retrograde' && fluxH('h1').motion.span === 240,
   'Flux: hour and minute sweep retrograde arcs of their own, fitted from their fans');
ok(typeof fh(flux, 'h3').slide === 'function' && fh(flux, 'h3').motion.path === 'slide', 'Flux: the seconds rides its slider');
const fs = fh(flux, 'h3'), xy0 = E.handXY(fs, at(1, 0, 1)), xy30 = E.handXY(fs, at(1, 0, 31));   // past :00, where the bar flies back
ok(near(xy30[0] - xy0[0], 75) && near(xy30[1], xy0[1]), 'Flux: the seconds travels half its 150 px track in half a minute', JSON.stringify([xy0, xy30]));
ok(E.handXY(fs, at(1, 0, 0, 200))[0] > E.handXY(fs, at(1, 0, 0, 300))[0] && E.handXY(fs, at(1, 0, 0, 300))[0] > xy0[0], 'Flux: at :00 the bar flies back along its track');
ok(near(Math.abs(((deg(E.handAngle(fh(flux, 'h1'), at(6, 59, 0))) + 180) % 360) - 180), 0), 'Flux: the jumping hour reads 6 at 06:59, the middle of its 240\u00b0 fan from 240\u00b0');
// D43 P5d.3m: Orbit's turning-disc hands are exposed rings now, read at a laser index at 3 o'clock
const ow = orbit.lay.wheels;
ok(ow.length === 3 && ow.every((w) => w.exposed && w.form === 'ring' && near(w.read, Math.PI / 2)) && !orbit.hands.length, 'Orbit: three exposed rings, read at 3 o\u2019clock, no hands', ow.map((w) => w.spec.n).join(','));
ok(ow.find((w) => w.spec.n === 60 && w.ease > 0).spec.held(at(3, 15, 59)) === 15, 'Orbit: the jumping minute ring holds 15 under the 3 o\u2019clock index');
// P5d.3n: the index is a part of its own, spanning all three rings from inside the hour ring to past the seconds
const oi = orbit.lay.indexes;
ok(oi.length === 1 && oi[0].style === 'lens' && near(oi[0].a, Math.PI / 2) && oi[0].r0 < Math.min(...ow.map((w) => w.ri)) && oi[0].r1 > Math.max(...ow.map((w) => w.r)), 'Orbit: its laser lens is an index part on the crystal, across all three rings', JSON.stringify(oi[0] && [oi[0].r0, oi[0].r1]));

// ---- the bake's encoding and the Hands tab ----
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
const it = new (global.ClockLogic(DCLogic))({});
it.ready = true; it.rendering = false; it.budget = () => ({ fps: 8, dev: { pace: 8, cross: 0, cov: 0, why: '' } });
it.state.dial = 'flux'; it.state.tab = 'hands'; it.state.playing = false; it.state.hidden = {};
it.state.designs = { flux: E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.flux.design))) };
const hr = it.driveCols3('hour', { path: 'retrograde', start: 210, span: 120, cadence: 'jump' });
ok(hr.motion === 'retrograde' && hr.span === 1200 && hr.zero === 2100 - 3600 && hr.cadence === 3 && hr.src === 'hour12' && hr.vmax === 12,
   'a fan from 210 encodes zero -1500: under the span, so the dial’s absolute clamp never fires', JSON.stringify(hr));
// the firmware's arithmetic over that encoding lands where the preview drew it
const fw = (c, u) => { let t = c.zero + (u * c.span) / c.vmax; if (c.motion === 'retrograde' && ((c.span >= 0 && t > c.span) || (c.span < 0 && t < c.span))) t = c.span; return ((t % 3600) + 3600) % 3600 / 10; };
ok([0, 3, 6, 9, 12].every((u) => near(fw(hr, u), deg(E.motionPose({ path: 'retrograde', start: 210, span: 120 }, 12, u).a) % 360, 1e-6)),
   'the dial and the preview agree along the whole fan');
const dc = it.driveCols3('minute', { path: 'disc', start: 90, cadence: 'jump' });
ok(dc.motion === 'rotate' && dc.span === -3600 && dc.zero === 900, 'a disc encodes a whole turn backwards from its index', JSON.stringify(dc));
ok([0, 15, 30, 59].every((u) => near(fw(dc, u), ((deg(E.motionPose({ path: 'disc', start: 90 }, 60, u).a) % 360) + 360) % 360, 1e-6)), 'the dial and the preview agree around the disc');
const sc = it.driveCols3('second', { path: 'slide-x', from: -70, travel: 160, cadence: 'step', steps: 1 });
ok(sc.motion === 'slide-x' && sc.span === 160 && sc.zero === -70 && sc.cadence === 2 && sc.cad_arg === 1, 'a slide encodes its start as zero and its travel as span', JSON.stringify(sc));
ok(it.driveCols3('minute', { path: 'retrograde', start: 30, span: 120 }).cadence === 1, 'an inherited cadence on a path of its own is written as sweep');
ok(it.driveCols3('hour', { path: 'rotate' }) === null, 'a plain rotation writes nothing');
ok(it.driveCols3('hour', { path: 'retrograde', start: 210, span: 120, cadence: 'jump', ease: 200 }).ease === 200, 'the bake carries the ease');
// D43 P5c: Flux's hands are comps; name them by what they show
const hid = (k) => it.design().comps.find((c) => c.type === 'hand' && c.shows === k).id;
const pp = it.pointerRows3(it.design(), { rows: [] }), pr = (k) => pp.rows.find((r) => r.id === hid(k)) || {};
ok(pp.rows.length === 3 && pr('hour').motion === 'retrograde' && pr('minute').motion === 'retrograde' && pr('second').motion === 'slide-x' && pr('second').angle === 0 && pp.rows.every((r) => r.freeze),
   'Flux: every hand rides the pointer table -- two fans and a slide -- lifted at rest', JSON.stringify(pp.rows.map((r) => r.id + ':' + r.motion)));
// a hand's panel shows when that hand is selected, on Parts
const panel = (k) => { it.setState({ sel: hid(k), selKind: 'hand', step: 'parts', tab: 'hands' }); return it.renderVals().handRows[0]; };
const hrRow = panel('hour');
ok(hrRow && hrRow.canMove && hrRow.pathOpts.length === Object.keys(E.MOTION_PATHS).length && hrRow.pathOpts.find((o) => o.sel).v === 'retrograde' && hrRow.isRetro && hrRow.bVal === 240,
   'a hand fitted to a fan carries its own sweep, and every path stays offered', hrRow && hrRow.pathOpts.map((o) => o.label).join('|'));
// a hand on a fan flies back, and its flyback time is offered even when it sweeps (it was hidden)
const mnRow = panel('minute');
ok(mnRow && mnRow.showMotionNums && !mnRow.easeOff && /Flyback/.test(mnRow.easeTip) && mnRow.ease === 700, 'a fan\u2019s sweeping hand offers its flyback ease', mnRow && JSON.stringify([mnRow.showMotionNums, mnRow.easeOff, mnRow.ease]));
ok(hrRow.moveVal === 'jump' && hrRow.moveOpts.map((o) => o.v).join() === 'sweep,jump' && !hrRow.moveOpts.some((o) => o.v === 'stop'), 'and Moves: Sweep or Jump; stop-to-go only on a seconds hand', JSON.stringify([hrRow.moveVal, hrRow.moveOpts]));
const secRow = panel('second');
ok(secRow.isSlide && secRow.pathOpts.find((o) => o.sel).v === 'slide' && secRow.bLabel === 'Travel' && secRow.bVal === 150 && secRow.trackAngle === 0,
   'a hand fitted to a slider slides along its own track, its travel and angle its own', JSON.stringify([secRow.bLabel, secRow.bVal, secRow.trackAngle]));
hrRow.onPath({ target: { value: 'disc' } });
ok(global.hand3(it.design(), hid('hour')).motion.path === 'disc' && global.hand3(it.design(), hid('hour')).motion.cadence === 'jump', 'a hand on a fan face may take any path; its cadence stays');
// a hand that names a fan path of its own (an older design) keeps it, and may still change it
it.setState({ designs: { flux: E.canonDesign({ print: 'none', comps: [{ id: 'old', type: 'hand', host: 'dial', shows: 'hour', motion: { path: 'retrograde', start: 210, span: 120, cadence: 'jump' } }] }) }, sel: 'old', selKind: 'hand', step: 'parts', tab: 'hands' });
const oldRow = it.renderVals().handRows[0];
ok(oldRow.pathOpts.some((o) => o.v === 'retrograde' && o.sel) && oldRow.pathOpts.some((o) => o.v === 'disc') && oldRow.pathOpts.some((o) => o.v === 'slide'), 'a hand on the dial keeps its own sweep path, beside every other');
oldRow.onPath({ target: { value: 'disc' } });
ok(global.hand3(it.design(), 'old').motion.path === 'disc' && global.hand3(it.design(), 'old').motion.cadence === 'jump', 'picking a path keeps the cadence');

// ---- D42: the v6 row the bake writes lands where the preview draws ----
// The bake turns each authored motion into a v6 row (GorbBake.v6Drive: two poses and an
// end rule); the dial poses that row by orb_clock3.c's row_pose, whose arithmetic
// tools/host_drive_test.py pins against hand-worked vectors: t = (u - vmin) / (vmax -
// vmin), a wrap takes t modulo one and a flyback clamps it, the angle is zero + t * span
// and the pivot's travel t * (dx, dy), plus the placement shift a slide's start became.
// Every motion hand of the motion presets, sampled across its whole domain.
{
  const B = require(require('./runtime-paths.js').BAKER);
  const v6Pose = (r, u) => {
    let t = (u - r.vmin) / (r.vmax - r.vmin);
    if (r.end === 0) t -= Math.floor(t); else t = Math.min(1, Math.max(0, t));
    const a = r.zero + t * r.span;
    return { deg: (((a / 10) % 360) + 360) % 360, x: r.x + t * r.dx, y: r.y + t * r.dy };
  };
  const DOM = { hour: 12, minute: 60, second: 60 };
  let rows = 0, bad = [];
  // the engine's own motion for each hand: a face-made fan or slide included (D43 P5d.2)
  for (const key of ['flux', 'orbit', 'station']) {
    for (const hd of faceOf(key).hands) {
      const id = hd.id, m = hd.motion, role = DOM[hd.kind] ? hd.kind : null;
      if (!m || !role || !E.motionOn(m)) continue;
      const cols = it.driveCols3(role, m);
      if (!cols) continue;                       // a cadence-only hand keeps its slot's turn
      const r = B.v6Drive(cols.motion, cols, 0, 0);
      rows++;
      const n = DOM[role];
      for (let k = 0; k <= 4 * n; k++) {
        const u = k / 4;
        const want = E.motionPose(m, n, u), got = v6Pose(r, u);
        const wdeg = ((((want.a || 0) * 180 / Math.PI) % 360) + 360) % 360;
        const dd = Math.abs(((got.deg - wdeg + 540) % 360) - 180);
        const wx = (want.d && want.d[0]) || 0, wy = (want.d && want.d[1]) || 0;
        if (dd > 1e-6 || Math.abs(got.x - wx) > 1e-6 || Math.abs(got.y - wy) > 1e-6) {
          bad.push(key + ' ' + id + ' u=' + u + ' preview ' + wdeg.toFixed(3) + '/(' + wx + ',' + wy +
                   ') row ' + got.deg.toFixed(3) + '/(' + got.x + ',' + got.y + ')');
          break;
        }
      }
    }
  }
  ok(rows >= 5 && !bad.length, 'D42: every motion hand of Flux, Orbit and Station bakes to a v6 row that poses where the preview draws, across its whole domain',
     rows + ' rows' + (bad.length ? '; ' + bad[0] : ''));
}

// ---- E3 (owner, 2026-11-26): pivots snap, not hours ------------------------------------------
// The drag path (onDown -> onMove -> flushDrag): a hand's pivot snaps to the dial's centre, a
// sub-dial's centre and another hand's pivot; a sub-dial's centre snaps to a hand's pivot and the
// dial's centre (never another sub-dial's) and carries what is mounted on it; Alt places freely.
// A flare, an opening and the balance wheel stand where they are put, as before.
{
  global.requestAnimationFrame = () => 1;                                 // onMove defers; the test flushes by hand
  it.forceUpdate = () => { };
  it.now = () => at(10, 9, 36);                                           // a fixed time keeps the hands where the aims are
  const stageEl = { getBoundingClientRect: () => ({ left: 0, top: 0, width: 466, height: 466 }), setPointerCapture() { } };
  const ev = (x, y, mod) => ({ clientX: x, clientY: y, pointerId: 1, currentTarget: stageEl, altKey: !!mod });
  const kOf = () => { const f = it.face(); return (f.inset || 1) * (f.dynK || 1); };
  const toScreen = (x, y) => [233 + (x - 233) * kOf(), 233 + (y - 233) * kOf()];
  const pos = (id) => { const g = it.face().lay.G[id]; return [g.x, g.y]; };
  const near = (a, b, e) => Math.hypot(a[0] - b[0], a[1] - b[1]) <= (e == null ? 0.02 : e);
  // grab the part at its own point (no offset), move the cursor to dial point (x, y), let go
  function dragTo(id, x, y, mod) {
    const fc = it.face(), g = fc.lay.G[id];
    it.drag = null; it._pend = null; it._clickAt = null; it.setState({ status: '' });
    it.onDown(ev(...toScreen(g.x, g.y)));
    if (!it.drag || it.drag.id !== id) it.drag = { kind: 'comp', id, ox: 0, oy: 0, carry: it.carriedBy(id, fc) };
    it.onMove(ev(...toScreen(x, y), mod));
    const snap = it._snap, pend = it._pend;
    it.flushDrag();
    const status = it.state.status;
    it.onUp();
    return { snap, pend, status, at: pos(id) };
  }
  const sk0 = () => it.setState({ designs: { skeleton: E.canonDesign(JSON.parse(JSON.stringify(it.preset('skeleton').design))) }, dial: 'skeleton', sel: null, selKind: null });
  sk0();
  const SUB = 'c2', HR = 'h2', MN = 'h3', SEC = 'h1';                    // Skeleton: small seconds h1 on c2, hour and minute on the dial
  ok(it.design().comps.find((c) => c.id === SEC).host === SUB && !('dragDetent' in it) && !('detentOf' in it), 'Skeleton is the bench, and the CE6 hour magnet is gone');
  const c2 = pos(SUB);
  let r = dragTo(HR, c2[0] + 8, c2[1] - 5);
  ok(near(r.at, c2) && r.snap && r.snap.kind === 'sub', 'a hand dragged 9 px from a sub-dial’s centre lands its pivot exactly on it', JSON.stringify([r.at, c2, r.pend]));
  ok(/centre of/.test(r.status) && /Alt/.test(r.status), 'and the status line says what it snapped to, and how not to', r.status);
  r = dragTo(HR, 233 + 6, 233 + 7);
  ok(near(r.at, [233, 233]) && r.pend.dist === 0, 'dragged 9 px from the dial’s centre it lands on the centre: distance 0', JSON.stringify(r.pend));
  ok(/dial’s centre/.test(r.status), 'and says so', r.status);
  r = dragTo(HR, 233 + 6, 233 + 7, true);
  ok(!r.snap && Math.abs(r.pend.dist - 9) <= 0.5 && /freely/.test(r.status), 'with Alt the same drag places it freely (9 px out), and says nothing snapped', JSON.stringify([r.pend, r.status]));
  r = dragTo(HR, 233 + 20, 233);
  ok(!r.snap && r.pend.dist === 20 && r.pend.angle === 90, 'outside the magnet (20 px) it goes where it is put, on the half-pixel and the whole degree', JSON.stringify(r.pend));
  // another hand's pivot: park the minute hand somewhere free, then bring the hour hand near it
  dragTo(MN, 233 + 60, 233 + 90, true);
  const mn = pos(MN);
  r = dragTo(HR, mn[0] - 7, mn[1] + 6);
  ok(near(r.at, mn) && r.snap && r.snap.kind === 'pivot' && String(r.snap.id) === MN, 'a hand dragged near another hand’s pivot lands on that pivot', JSON.stringify([r.at, mn]));
  ok(/pivot of/.test(r.status), 'and names the hand it snapped to', r.status);
  ok(it.constructor.SNAP_R >= 12, 'the magnet reaches far enough to feel in use: ' + it.constructor.SNAP_R + ' px');
  // a sub-dial: snaps to a hand's pivot and carries the hands mounted on it
  sk0();
  dragTo(HR, ...pos(SUB));                                                // the hour hand pivots at c2's centre (hosted on the dial)
  dragTo(MN, 233 - 80, 233 + 60, true);                                   // the minute hand stands elsewhere
  const mn2 = pos(MN), carry = it.carriedBy(SUB, it.face());
  ok(carry.length === 1 && String(carry[0]) === HR, 'the sub-dial carries the hand pivoted at its centre (its own hand rides it already)', JSON.stringify(carry));
  r = dragTo(SUB, mn2[0] + 6, mn2[1] - 8);
  ok(near(r.at, mn2) && r.snap && r.snap.kind === 'pivot', 'a sub-dial dragged near a hand’s pivot centres on it', JSON.stringify([r.at, mn2]));
  ok(near(pos(HR), r.at) && near(pos(SEC), r.at), 'and carries what is mounted on it: the hand pivoted at its centre and its own seconds hand', JSON.stringify([pos(HR), pos(SEC), r.at]));
  ok(/carrying/.test(r.status), 'the status line says it carried them', r.status);
  r = dragTo(SUB, 233 + 5, 233 - 6);
  ok(near(r.at, [233, 233]) && near(pos(HR), [233, 233]), 'and near the dial’s centre it centres there, still carrying them', JSON.stringify(r.at));
  // never onto another sub-dial's centre: Perpetual has four
  it.setState({ designs: { perpetual: E.canonDesign(JSON.parse(JSON.stringify(it.preset('perpetual').design))) }, dial: 'perpetual' });
  const p2 = pos('c2');
  r = dragTo('c1', p2[0] + 5, p2[1] + 5);
  ok(!r.snap && !near(r.at, p2, 1), 'a sub-dial is not pulled onto another sub-dial’s centre (nor onto the hand standing there)', JSON.stringify([r.at, p2]));
  ok(it.constructor.snapTargets({ id: 'c1', type: 'subdial' }, it.face().lay.G, it.face().lay.subs, it.face().hands.map((h) => h.id), []).every((t) => t.kind !== 'sub'), 'its targets hold no sub-dial centre at all');
  // a part that is not a hand or a sub-dial goes where it is put
  it.setState({ designs: { skeleton: E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.skeleton.design))) }, dial: 'skeleton' });
  it.addComp('flare'); it.addComp('opening'); it.addComp('opening');
  const cs0 = it.design().comps, flId = cs0.filter((c) => c.type === 'flare').pop().id;
  const opIds = cs0.filter((c) => c.type === 'opening').map((c) => c.id), balId = opIds[opIds.length - 1], opId = opIds[opIds.length - 2];
  it.setComp(balId, { show: 'balance' });
  // (deg, dist) about the centre the part is aligned to, as its own angle and distance read
  const aimAt = (id, deg, dist) => { const g = it.face().lay.G[id], a = (deg * Math.PI) / 180 + (g.hrot || 0); return [g.hx + Math.sin(a) * dist, g.hy - Math.cos(a) * dist]; };
  r = dragTo(flId, ...aimAt(flId, 88, 110));
  ok(r.pend.angle === 88 && r.pend.dist === 110 && !r.snap, 'a flare goes where it is put', JSON.stringify(r.pend));
  r = dragTo(opId, ...aimAt(opId, 92, 120));
  ok(r.pend.angle === 92 && r.pend.dist === 120 && !r.snap, 'and an opening', JSON.stringify(r.pend));
  r = dragTo(balId, ...aimAt(balId, 88, 120));
  ok(r.pend && !('dist' in r.pend), 'the balance wheel still writes its angle only', JSON.stringify(r.pend));
}

/* ================= the strip recorder (theme@1/motion.js) =================
 * motion-fw-2: the §4 policy pinned to the letter — frames and spacing from _ratePair,
 * the Bresenham gears the preview ran on, both canvas sizes and the downscale coords,
 * the caps and qualities, WebP→PNG, and the null that a failed encode answers. The
 * recorder takes raw layer sets (466² RGBA arrays) and fake canvas bytes: this is the
 * recorder's own policy under test, not the Panel blend (headless-panel owns the pixels). */
console.log('\n== strip recorder (theme@1/motion.js) ==');
const RT = require('path').join(__dirname, '..', '..', '..', '..', 'tools', 'orb-manager', 'web', 'runtime');
const NFS = require('fs'), NP = require('path');
require(RT + '/baker@1/orbtheme-baker.js');                  // GorbBake.panelPlate and kin
require(RT + '/theme@1/preview.js');                         // OrbTheme.panel, OrbTheme.previewTime
const MOTION_PATH = require('path').resolve(RT + '/theme@1/motion.js');

const plate = () => new Uint8ClampedArray(466 * 466 * 4).fill(7);   // an opaque slate
const LAY = { under: plate(), live: [{ px: plate(), still: false }], top: null, keep: null };

/* toBlob and the WebP probe, fake: MODE says what this page's encoder answers — whether it
 * knows WebP at all, its per-kind byte sizes, or nothing at all. A 1×1 probe canvas answers
 * png whenever MODE.webp is unset, which is how a browser with no WebP encoder behaves. */
let MODE = {}, BLOBS = [], SCALES = [];
const mkBlob = (n, type) => new Blob([new Uint8Array(n)], { type });
const SAVED_CE = global.document.createElement;   // the file's own fs/path are taken at line 57
global.document.createElement = (t) => {
  const c = SAVED_CE.call(global.document, t);
  if (t !== 'canvas') return c;
  c.toBlob = (cb, type, q) => {
    const probe = c.width === 1 && c.height === 1;
    const kind = c.width === 288 ? 'card' : 'page';
    BLOBS.push({ type, q, w: c.width, h: c.height });
    if (MODE.throwIt) throw new Error('synthetic toBlob failure');
    const n = probe ? 64 : (MODE.sizes && MODE.sizes[kind]) || MODE.def || 96;
    // a browser without a WebP encoder answers the probe's 1×1 with its fallback type
    setTimeout(() => cb(MODE.fail ? null : mkBlob(n, probe && !MODE.webp ? 'image/png' : type)), 0);
  };
  const g = c.getContext;
  c.getContext = () => { const cx = g.call(c); Object.defineProperty(cx, 'draws', { get: () => SCALES, configurable: true }); return cx; };
  return c;
};
/* one run of the recorder: re-require resets the page's one WebP probe, then record. A third
 * argument poses the run: the seconds hand of that face is read, at every date the recorder
 * asks for, through E.handAngle — the same call the dial's own drawing turns its hands with —
 * so item 9 compares the strip's frames with the engine's pose and not with a second opinion.
 * A fourth argument adds to the opts, last of all, so a case can pass a scene's `holds` or a
 * layersFor of its own; a first argument of undefined leaves rates out of the call altogether,
 * which is how a scene with no hand rate of its own is recorded. */
let FACE = null, ANG = [];
const handDeg = (f, date) => { const h = fh(f, 'h1'); return ((deg(E.handAngle(h, date)) % 360) + 360) % 360; };
const rec = async (rates, opt, posed, extra) => {
  MODE = opt || {}; BLOBS = []; SCALES = []; FACE = posed || null; ANG = [];
  delete require.cache[require.resolve(MOTION_PATH)];
  require(MOTION_PATH);
  const o = { layersFor: (d, s) => { DATES.push(new Date(d.getTime())); GSTEPS.push(s); if (FACE) ANG.push(handDeg(FACE, d)); return LAY; } };
  if (rates !== undefined) o.rates = () => rates;
  const r = await global.OrbTheme.stripRecorder(Object.assign(o, extra || {}));
  if (r && r.meta && rates !== undefined && !(extra && extra.holds !== undefined)) RUNS.push({ rates, meta: r.meta });
  FACE = null;
  return r;
};
let DATES = [], GSTEPS = [], RUNS = [];
const POSE = () => global.OrbTheme.previewTime('pose').getTime();
const blobCall = (w, h) => BLOBS.filter((b) => b.w === w && b.h === h);

async function stripChecks() {
// ---- the frame policy: count, spacing, ms (motion-design §4, C-4's caps) ----
const pose0 = POSE();
const pd = new Date(pose0);
ok(pd.getHours() === 10 && pd.getMinutes() === 9 && pd.getSeconds() === 36,
  'the recorder starts at the preview’s own pose, 10:09:36');
{
  DATES = []; GSTEPS = [];
  const r = await rec({ hands: 1, gears: 1 }, { webp: true });
  ok(!!r && r.meta.frames === 4 && r.meta.fps === 1 && r.meta.ms === 4000, '{1,1}: 4 frames, fps 1, ms 4000');
  ok(DATES.length === 4 && DATES[0].getTime() === pose0
    && DATES[1] - DATES[0] === 1000 && DATES[2] - DATES[1] === 1000 && DATES[3] - DATES[2] === 1000,
    'the frames ride the pose time, one second apart');
  ok(GSTEPS.every((g, k) => g === k + 1), '1:1 gears step on every hand beat');
}
{
  DATES = []; GSTEPS = [];
  const r = await rec({ hands: 3, gears: 3 }, { webp: true });
  ok(!!r && r.meta.frames === 12 && r.meta.ms === 4000 && r.meta.fps === 3, '{3,3}: 12 frames, ms 4000');
  ok(DATES[11] - DATES[0] === Math.floor(11 * 1000 / 3), 'the spacing is exact to the whole millisecond a Date can hold');
}
{
  DATES = []; GSTEPS = [];
  const r = await rec({ hands: 11, gears: 4 }, { webp: true });
  ok(!!r && r.meta.frames === 44 && r.meta.ms === 4000 && r.meta.fps === 11, '{11,4}: 44 frames, ms 4000');
  ok(DATES.length === 44 && DATES[1] - DATES[0] === 90, 'posed at k·1000/11: frame 1 lands 90 ms out, a Date\u2019s whole ms');
  // the Bresenham table the preview's startTimer runs: master 11, hands always step,
  // gears add 4 per beat and subtract 11 on a pass — the strip must wear it frame for frame
  let gacc = 0, steps = 0; const tabs = [];
  for (let b = 0; b < 44; b++) { gacc += 4; if (gacc >= 11) { gacc -= 11; steps++; } tabs.push(steps); }
  ok(JSON.stringify(GSTEPS) === JSON.stringify(tabs), 'gears land on the preview\u2019s own beat table', JSON.stringify(GSTEPS.slice(0, 13)));
}
{
  DATES = []; GSTEPS = [];
  const r = await rec({ hands: 15, gears: 15 }, { webp: true });
  ok(!!r && r.meta.frames === 48 && r.meta.ms === 3200, '{15,15}: 48 frames, ms 3200 — the four-second wall');
  ok(GSTEPS.length === 48 && GSTEPS[47] === 48, 'and every frame carries its gear step');
}
{
  DATES = []; GSTEPS = [];
  const r = await rec({ hands: 30 }, { webp: true });
  ok(!!r && r.meta.frames === 48 && r.meta.ms === 1600, '{30}: 48 frames, ms 1600');
  const r2 = await rec({ hands: 60 }, { webp: true });
  ok(!!r2 && r2.meta.frames === 48 && r2.meta.fps === 60 && r2.meta.ms === 800, '{60}: 48 frames, ms 800, still inside C-4');
  ok(blobCall(466, 48 * 466)[0].type === 'image/png' && blobCall(288, 48 * 288)[0].type === 'image/webp',
    'a 48-frame page passes WebP\u2019s 16383-px height ceiling: PNG page, WebP card', JSON.stringify(blobCall(466, 48 * 466)[0]));
}
// C-4's arithmetic holds for every pair the frame-policy block above recorded: the loop is the
// rule, not one of the cases.
ok(RUNS.every(({ rates, meta }) => meta.ms === Math.round((1000 * meta.frames) / rates.hands)),
  'every run’s ms is Math.round(1000·frames/hands)', JSON.stringify(RUNS.map(({ meta }) => [meta.frames, meta.fps, meta.ms])));
// ---- both sizes from one draw ----
{
  DATES = []; GSTEPS = [];
  const r = await rec({ hands: 3, gears: 3 }, { webp: true });
  const page = blobCall(466, 12 * 466), card = blobCall(288, 12 * 288);
  ok(!!r && !!page[0] && !!card[0], 'the strip is written at 466·466n and 288·288n');
  ok(SCALES.length === 24, 'one drawImage per frame into each strip');
  let good = true;
  for (let k = 0; k < 12; k++) {
    const p = SCALES[2 * k].args, c = SCALES[2 * k + 1].args;   // the page first, then the card, per frame
    if (!(p[0] === 0 && p[1] === 0 && p[2] === 466 && p[3] === 466 && p[4] === 0 && p[5] === k * 466 && p[6] === 466 && p[7] === 466
      && c[0] === 0 && c[1] === 0 && c[2] === 466 && c[3] === 466 && c[4] === 0 && c[5] === k * 288 && c[6] === 288 && c[7] === 288)) good = false;
  }
  ok(good, 'page keeps the frame at home, the card downscales the same 466 source to 288');
}
// ---- the caps and the qualities (C-4): 1.5 MiB card, 4 MiB page, one over drops that kind ----
{
  const r = await rec({ hands: 3, gears: 3 }, { webp: true, sizes: { card: 1572865 } });
  ok(!!r && !r.meta.card, 'a 1,572,865-byte card is one over cap: that kind is dropped, the run survives');
  ok(blobCall(288, 3456).map((b) => b.type).join() === 'image/webp,image/png', 'the card was asked for webp, then png once');
  ok(!!r.meta.page && r.meta.page.type === 'webp', 'the page, unharmed, rides on as WebP');
}
{
  const r = await rec({ hands: 3, gears: 3 }, { webp: true, sizes: { page: 4194305 } });
  ok(!!r && !r.meta.page && r.meta.card.type === 'webp', 'a 4,194,305-byte page is over its cap: the page kind alone drops');
  ok(blobCall(466, 5592).map((b) => b.type).join() === 'image/webp,image/png', 'the page was asked for webp, then png once');
}
{
  const r = await rec({ hands: 3, gears: 3 }, { webp: true, def: 96 });
  const cb = blobCall(288, 3456)[0], pb = blobCall(466, 5592)[0];
  ok(cb.q === 0.80 && pb.q === 0.82, 'WebP quality 0.80 for the card, 0.82 for the page (R3)', JSON.stringify([cb.q, pb.q]));
  ok(!!r && r.meta.card.type === 'webp' && r.meta.page.type === 'webp', 'a plain run hands back both strips as WebP');
}
// ---- a page with no WebP encoder: PNG for both, and the meta says so ----
{
  const r = await rec({ hands: 3, gears: 3 }, { def: 96 });
  ok(!!r && r.meta.card.type === 'png' && r.meta.page.type === 'png', 'no WebP support: the strips come out PNG');
  ok(!!blobCall(288, 3456)[0] && !!blobCall(466, 5592)[0], 'and the sizes asked for are the same strips', JSON.stringify(BLOBS.map((b) => [b.w, b.h])));
  ok(BLOBS.filter((b) => !(b.w === 1 && b.h === 1)).every((b) => b.type === 'image/png'),
    'past the probe, the encoder is never asked for webp', JSON.stringify(BLOBS.map((b) => b.type)));
}
// ---- when the encoder answers nothing, the recorder is a null and the save goes on ----
{
  const r = await rec({ hands: 3, gears: 3 }, { webp: true, fail: true });
  ok(r === null, 'toBlob answering null: the recorder answers null');
}
{
  const r = await rec({ hands: 3, gears: 3 }, { webp: true, throwIt: true });
  ok(r === null, 'toBlob throwing: the recorder answers null, never a rejection');
}
// ---- the seconds hand moves exactly as it does on the orb (review item 9) ----
/* Every frame below is posed the way the dial's own drawing poses it: E.handAngle over the
 * seconds hand of a face the engine built, at the instant the recorder asked layersFor for.
 * The claims come from those angles, not from pixels: a design's cadence survives the strip,
 * and the recorder interpolates nothing the design does not. */
const posedFace = (mot) => {
  const d = E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.skeleton.design)));
  d.comps.find((c) => c.type === 'hand' && c.shows === 'second').motion = mot;
  return E.face(Object.assign({}, OPTS, { design: d, train: 'classic', hands: E.PRESETS.skeleton.hands }));
};
const TICK = { path: 'rotate', cadence: 'step', steps: 1 };   // whole seconds: 6° a step
const SWEEP = { path: 'rotate', cadence: 'sweep' };           // continuous: 6° a second
const nearAll = (a, b, tol) => a.length === b.length && a.every((x, i) => Math.abs(x - b[i]) <= tol);
// what the engine poses at the instant the recorder lands on: its Date floors fractional ms, so a
// continuous hand reads the ms-floor and a stepped hand the whole step it has reached.
const stepDeg = (n, hands, k) => 216 + (6 * Math.floor(n * (Math.floor((k * 1000) / hands) / 1000))) / n;
const sweepDeg = (hands, k) => 216 + (6 * Math.floor((k * 1000) / hands)) / 1000;
{
  const f = posedFace(TICK), n0 = DATES.length, r = await rec({ hands: 1, gears: 1 }, { webp: true }, f);
  ok(!!r && ANG.length === 4 && nearAll(ANG, [0, 1, 2, 3].map((k) => stepDeg(1, 1, k)), 1e-9),
    'ticking at hands 1: four frames, one whole second of advance (6°) in each', JSON.stringify(ANG));
  const ds = DATES.slice(n0);
  ok(ds.length === 4 && nearAll(ds.map((d) => d.getTime() - pose0), [0, 1000, 2000, 3000], 0) && ds.every((d) => d.getMilliseconds() === 0),
    'and the instants are the whole seconds themselves, exactly 1000/hands apart', JSON.stringify(ds.map((d) => d.getTime() - pose0)));
}
{
  const f = posedFace(TICK), r = await rec({ hands: 6, gears: 6 }, { webp: true }, f);
  ok(!!r && ANG.length === 24 && nearAll(ANG, Array.from({ length: 24 }, (_, k) => stepDeg(1, 6, k)), 1e-9),
    'ticking at hands 6: the hand holds for 5 frames and jumps on the 6th, every second', JSON.stringify(ANG));
  ok(ANG.every((a) => Math.abs(a % 6) < 1e-9 || Math.abs((a % 6) - 6) < 1e-9),
    'never a position between the ticks: every frame stands on a whole 6° mark', JSON.stringify(ANG.slice(0, 8)));
  ok(ANG[5] === 216 && ANG[6] === 222 && ANG[11] === 222 && ANG[12] === 228,
    'and the jump lands the moment the second turns over, a whole second after the last', JSON.stringify([ANG[5], ANG[6], ANG[11], ANG[12]]));
  ok(handDeg(f, new Date(pose0 + 999)) === 216 && handDeg(f, new Date(pose0 + 1000)) === 222,
    'and the tick is the orb\'s own: at 999 ms the preview still holds 216°, at 1000 ms it turns to frame 6\'s 222°',
    JSON.stringify([handDeg(f, new Date(pose0 + 999)), handDeg(f, new Date(pose0 + 1000))]));
}
{
  const f = posedFace(SWEEP), r = await rec({ hands: 6, gears: 6 }, { webp: true }, f);
  ok(!!r && ANG.length === 24 && nearAll(ANG, Array.from({ length: 24 }, (_, k) => sweepDeg(6, k)), 1e-9),
    'sweeping at hands 6: one degree of advance in every frame, exactly as the orb poses it', JSON.stringify(ANG.slice(0, 4)));
  const dv = ANG.slice(1).map((a, i) => a - ANG[i]);
  ok(dv.every((v) => v > 0.99 && v < 1.01) && Math.abs(ANG[6] - ANG[0] - 6) < 1e-9,
    'no frame holds and no frame jumps: a second sweeps past in six of them, 6° over', JSON.stringify(dv.slice(0, 6).map((v) => +v.toFixed(3))));
  ok(handDeg(f, new Date(pose0 + 500)) === ANG[3],
    'the third frame wears the pose the dial would show at that very instant, computed on its own', String(ANG[3]));
}
{
  const f = posedFace({ path: 'rotate', cadence: 'step', steps: 8 }), r = await rec({ hands: 16, gears: 16 }, { webp: true }, f);
  ok(!!r && ANG.length === 48 && nearAll(ANG, Array.from({ length: 48 }, (_, k) => stepDeg(8, 16, k)), 1e-6),
    'a beat of 8 steps a second, sampled at hands 16: it moves in its own 0.75° steps, two frames to the beat',
    JSON.stringify(ANG.slice(0, 8)));
  const dv = ANG.slice(1).map((a, i) => a - ANG[i]);
  ok(dv.every((v) => Math.abs(v) < 1e-9 || Math.abs(v - 0.75) < 1e-6) && Math.abs(ANG[16] - ANG[0] - 6) < 1e-6,
    'holds and quarter-degree beats only, eight to the second: 8 beats in the first 16 frames',
    JSON.stringify(dv.slice(0, 8).map((v) => +v.toFixed(3))));
}
{
  const f = posedFace(TICK), r = await rec({ hands: 2, gears: 2 }, { webp: true }, f);
  ok(!!r && ANG.length === 8 && nearAll(ANG, Array.from({ length: 8 }, (_, k) => stepDeg(1, 2, k)), 1e-9),
    'a heavy design brought down to hands 2 keeps its jerky truth: 2 poses a second, in held pairs', JSON.stringify(ANG));
  const dv = ANG.slice(1).map((a, i) => a - ANG[i]);
  ok(dv.every((v, i) => (i % 2 ? Math.abs(v - 6) < 1e-9 : Math.abs(v) < 1e-9)),
    'nothing smoothed between the two poses of a second: a hold, then the whole tick', JSON.stringify(dv.map((v) => +v.toFixed(2))));
}
/* ---- v1916-1: holds mode (motion-preview-design.md, “Every app records its motion”) ----
 * A scene that is more a slide show than a movement hands the recorder one hold time per frame
 * instead of a hand rate: the frames are posed at the running sum of them, the meta carries the
 * list back, and the bounds are the site validator's. What the recorder refuses is a null and an
 * untouched layersFor; what it accepts must not move a clock strip by a byte. */
{
  // the same clock strip, recorded twice: once with no holds key, once with a key of undefined
  const a = await rec({ hands: 3, gears: 3 }, { webp: true });
  const asked = BLOBS.map((u) => [u.type, u.q, u.w, u.h].join(':')).join('|');
  const b = await rec({ hands: 3, gears: 3 }, { webp: true }, null, { holds: undefined });
  const asked2 = BLOBS.map((x) => [x.type, x.q, x.w, x.h].join(':')).join('|');
  ok(!!a && !!b && Buffer.compare(Buffer.from(a.card), Buffer.from(b.card)) === 0
    && Buffer.compare(Buffer.from(a.page), Buffer.from(b.page)) === 0
    && JSON.stringify(a.meta) === JSON.stringify(b.meta),
    'no holds key and a key of undefined: the same bytes, the same meta, the clock stands still');
  ok(asked === asked2, 'and the encoder was asked for the very same strips in the same order');
  ok(!('holds' in a.meta) && !('holds' in b.meta) && Object.keys(b.meta).join() === 'frames,fps,ms,card,page',
    'and neither meta grew a holds key: the order is the one C-4 always had', JSON.stringify(Object.keys(b.meta)));
}
{
  DATES = []; GSTEPS = [];
  const H = [1200, 800, 2000];
  const r = await rec(undefined, { webp: true }, null, { holds: H });
  ok(!!r && r.meta.frames === 3 && r.meta.ms === 4000 && r.meta.fps === 1,
    'a scene of 1200/800/2000: frames 3, ms the sum, fps rounded down to 1', r && JSON.stringify(r.meta));
  ok(DATES.length === 3 && DATES[0].getTime() === pose0 && DATES[1].getTime() === pose0 + 1200 && DATES[2].getTime() === pose0 + 2000,
    'the frames are posed at the running sum of the holds, the first at the picture’s own pose', JSON.stringify(DATES.map((d) => d.getTime() - pose0)));
  ok(GSTEPS.join() === '0,1,2', 'and every frame is handed its own index: a scene has no gear steps', JSON.stringify(GSTEPS));
  ok(!!r && r.meta.holds !== H && JSON.stringify(r.meta.holds) === JSON.stringify(H),
    'and the meta names a copy of the list, never the caller’s array');
  ok(!!r && Object.keys(r.meta).join() === 'frames,fps,ms,holds,card,page',
    'and the keys come in the order the site reads them', r && JSON.stringify(Object.keys(r.meta)));
  ok(!!blobCall(466, 3 * 466)[0] && blobCall(466, 3 * 466)[0].type === 'image/webp'
    && blobCall(288, 3 * 288)[0].type === 'image/webp', 'a short scene fits WebP’s height ceiling: both strips WebP');
}
{
  // a scene has no hand rate: rates is not asked for, and a given one is not read
  const r = await rec(undefined, { webp: true }, null, { holds: [1000, 1000], rates: () => { throw new Error('a scene has no hand rate to give'); } });
  ok(!!r && r.meta.frames === 2 && r.meta.ms === 2000 && r.meta.holds.join() === '1000,1000',
    'holds mode with no rates and with a rates that would throw: the scene is recorded, the rate unread', r && JSON.stringify(r.meta));
  const bare = await rec(undefined, { webp: true });
  ok(bare === null, 'and an even run without its rates is still the refusal it always was');
}
{
  const lo = await rec(undefined, { webp: true }, null, { holds: [40, 40] });
  ok(!!lo && lo.meta.frames === 2 && lo.meta.ms === 80 && lo.meta.fps === 25,
    'the floor of the bounds: two holds of 40 ms, ms 80, fps 25 — C-4’s 500 ms wall is the even clock’s', lo && JSON.stringify(lo.meta));
  const hi = await rec(undefined, { webp: true }, null, { holds: [5000, 5000, 5000] });
  ok(!!hi && hi.meta.ms === 15000 && hi.meta.fps === 1,
    'the ceiling of them: three holds of 5000 ride the 15000 total exactly, and the fps floor reads 1', hi && JSON.stringify(hi.meta));
}
{
  DATES = []; GSTEPS = [];
  const r0 = await rec(undefined, { webp: true }, null, { holds: new Array(48).fill(5000) });
  ok(r0 === null && DATES.length === 0, '48 holds of 5000 is a 240-second scene: refused, and layersFor never asked');
  const r = await rec(undefined, { webp: true }, null, { holds: new Array(48).fill(300) });
  const raw = r && JSON.stringify(r.meta);
  ok(!!r && r.meta.frames === 48 && r.meta.ms === 14400 && r.meta.fps === 3 && r.meta.holds.length === 48,
    '48 holds of 300: the whole frame cap, ms 14400, fps 3', r && JSON.stringify([r.meta.frames, r.meta.fps, r.meta.ms]));
  ok(!!raw && raw.length <= 512, 'and a 48-frame holds meta still fits C-2’s 512 bytes', raw && String(raw.length));
  // the byte-widest list the bounds are open to: every hold at 4 digits or below (a bigger one
  // is past HOLD_MAX, and 48 of them past the total), the sum at the 15000 ceiling exactly
  const worst = [].concat(new Array(11).fill(1000), new Array(36).fill(100), [400]);
  const w = await rec(undefined, { webp: true }, null, { holds: worst });
  const wraw = w && JSON.stringify(w.meta);
  ok(!!w && w.meta.ms === 15000 && !!wraw && wraw.length <= 512,
    'and so is the widest list the bounds allow: eleven holds of 1000, thirty-six of 100, one of 400', wraw && String(wraw.length));
}
{
  const caps = await rec(undefined, { webp: true, sizes: { card: 1572865 } }, null, { holds: [800, 800] });
  ok(!!caps && !caps.meta.card && caps.meta.page.type === 'webp' && caps.meta.frames === 2,
    'a scene whose card is one byte over cap drops that kind alone, the same rule as the even clock');
  const both = await rec(undefined, { webp: true, sizes: { card: 1572865, page: 4194305 } }, null, { holds: [800, 800] });
  ok(both === null, 'and a scene whose both kinds are over cap is a null: no motion, and no word about it');
  let calls = 0;
  const nl = await rec(undefined, { webp: true }, null, { holds: [1000, 1000], layersFor: () => { calls++; return null; } });
  ok(nl === null && calls === 1, 'a scene frame with nothing to draw: the recorder answers null');
  const p = await rec(undefined, { webp: true }, null, { holds: new Array(36).fill(400) });
  ok(!!p && !!blobCall(466, 36 * 466)[0] && blobCall(466, 36 * 466)[0].type === 'image/png'
    && blobCall(288, 36 * 288)[0].type === 'image/webp',
    '36 frames of a scene pass WebP’s 16,383 px side: PNG page, WebP card, as for the clock', p && JSON.stringify([p.meta.card, p.meta.page]));
}
{
  const BAD = [
    ['a string', 'holds'], ['a number', 42], ['null', null], ['true', true], ['an object', {}],
    ['an array-like', { length: 2, 0: 100, 1: 100 }], ['none at all', []], ['just one', [1000]],
    ['forty-nine', new Array(49).fill(40)],
    ['a fraction', [1200, 800.5, 1000]], ['NaN', [1200, NaN, 1000]], ['Infinity', [1200, Infinity, 1000]],
    ['a hold as a string', [1200, '800', 1000]], ['a hold as null', [1200, null, 1000]],
    ['a hold as an array', [[100], [100]]], ['a hole in the list', [1000, , 1000]],
    ['one ms under the floor', [39, 1000]], ['a negative hold', [-800, 1000]], ['a hold of zero', [0, 1000]],
    ['one ms over the ceiling', [5001, 1000]], ['a whole second over', [15000, 1000]],
    ['the total over', [5000, 5000, 5001]], ['the total over at the cap', new Array(48).fill(313)],
  ];
  let bad = [];
  for (const [what, hs] of BAD) {
    DATES = []; GSTEPS = [];
    const r = await rec(undefined, { webp: true }, null, { holds: hs });
    if (r !== null || DATES.length !== 0) bad.push(what + (r === null ? '' : ' (recorded!)'));
  }
  ok(bad.length === 0, 'every refusal the bounds name comes back a null, with layersFor never called', bad.join('; '));
}
// ---- the runner's C-3 writes (migrate.js), Node-only: a fake Chromium replays the page half ----
{
  const { spawnSync } = require('child_process');
  const os = require('os');
  const TMP = NFS.mkdtempSync(NP.join(os.tmpdir(), 'orb-motion-runner-'));
  const MIG = NP.join(RT, '_runner', 'migrate.js');
  const ED = NP.join(__dirname, '..');
  const META = JSON.stringify({ frames: 4, fps: 1, ms: 4000, card: { w: 288, type: 'webp' }, page: { w: 466, type: 'png' } });
  const CARD = Uint8Array.from([87, 69, 66, 80, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
  const PAGEB = new Uint8Array(24).fill(9);
  const FAKE = NP.join(TMP, 'fake-chromium.js');
  // the page's protocol, from the outside: designs, a bake, the motion parts, one result a row,
  // done. Row 0 posts a good motion; row 1 a card one byte over C-4's cap; row 2 a strip whose
  // meta never came. The status of every motion post and every result is written to fake-log.
  NFS.writeFileSync(FAKE, `#!/usr/bin/env node
'use strict';
const url = process.argv[process.argv.length - 1];
const base = url.slice(0, url.indexOf('/studio/'));
const meta = ${JSON.stringify(META)};
const card = Uint8Array.from(${JSON.stringify(Array.from(CARD))});
const page = Uint8Array.from(${JSON.stringify(Array.from(PAGEB))});
const big = new Uint8Array(1572865);
const log = { posts: [] };
const post = async (p, body) => {
  const r = await fetch(base + p, { method: 'POST', headers: { 'content-type': 'application/octet-stream' }, body: Buffer.from(body) });
  log.posts.push({ p, status: r.status });
  return r.status;
};
const row = (i, name, motion) => post('/__runner/result', Buffer.from(JSON.stringify({
  i, name, ok: true, stable: true, from: 1, to: 6, appVersion: 'v1.9.7 (test)', bake: 8, bakeKey: '', motion })));
(async () => {
  const rows = await (await fetch(base + '/__runner/designs')).json();
  const nm = (i) => rows[i] && rows[i].name;
  const skipBake = process.env.FAKE_NOBAKE === '1';
  if (!skipBake) await post('/__runner/bake?i=0', Buffer.from(card));
  await post('/__runner/motion?i=0&k=meta', Buffer.from(meta));
  await post('/__runner/motion?i=0&k=card', Buffer.from(card));
  await post('/__runner/motion?i=0&k=page', Buffer.from(page));
  await row(0, nm(0), {});
  if (!skipBake) await post('/__runner/bake?i=1', Buffer.from(card));
  await post('/__runner/motion?i=1&k=meta', Buffer.from(meta));
  await post('/__runner/motion?i=1&k=card', Buffer.from(big));
  await row(1, nm(1), {});
  if (!skipBake) await post('/__runner/bake?i=2', Buffer.from(card));
  await post('/__runner/motion?i=2&k=card', Buffer.from(card));
  await row(2, nm(2), {});
  require('fs').writeFileSync(process.env.FAKE_LOG, JSON.stringify(log));
  await post('/__runner/done', Buffer.from(JSON.stringify({ errors: [], session: true, schema: 6, version: 'v1.9.7 (test)', slug: 'clock' })));
})().catch((e) => { console.error('fake chromium fell over: ' + e); process.exit(1); });
`, { mode: 0o755 });
  NFS.chmodSync(FAKE, 0o755);
  const files = ['a', 'b', 'c'].map((n) => {
    const f = NP.join(TMP, n + '.json');
    NFS.writeFileSync(f, JSON.stringify({ format: 'wc-design', schema: 1, app: 'clock', appVersion: 'v1.9.7', base: 'classic', hands: { h: 'sw' }, parts: {} }));
    return f;
  });
  const run = (extra, env) => spawnSync(process.execPath, [MIG, '--runtime', RT, '--editor', ED,
    '--slug', 'clock', '--chrome', FAKE, ...extra, ...files],
  { encoding: 'utf8', timeout: 60000, env: Object.assign({}, process.env, { FAKE_LOG: NP.join(TMP, 'fake-log.json') }, env) });
  // run one: with --bake, in a bake dir of its own
  const BAKE = NP.join(TMP, 'baked');
  NFS.rmSync(NP.join(TMP, 'fake-log.json'), { force: true });
  const r1 = run(['--bake', BAKE, '--json', NP.join(TMP, 'report.json')], {});
  const rep = JSON.parse(NFS.readFileSync(NP.join(TMP, 'report.json'), 'utf8'));
  const rows = rep.results;
  const listed = NFS.readdirSync(BAKE).sort();
  ok(r1.status === 0 && rows.every((v) => v.ok), 'the run held: three designs ok, motion sentences costing nothing', r1.stdout.trim().split('\n').slice(-1)[0]);
  ok(listed.includes('a.orbtheme') && listed.includes('a.motion.json') && listed.includes('a.card.webp') && listed.includes('a.page.png'),
    'a row whose meta came first writes .motion.json, .card.webp, .page.png beside the .orbtheme', listed.join(' '));
  const mraw = NFS.readFileSync(NP.join(BAKE, 'a.motion.json'));
  ok(mraw.toString('utf8') === META,
    'the motion.json is the meta byte for byte, not a re-serialization');
  ok(Buffer.compare(NFS.readFileSync(NP.join(BAKE, 'a.card.webp')), Buffer.from(CARD)) === 0, 'the card strip landed as the bytes that were posted');
  ok(rows[0].motion === mraw.length + CARD.length + PAGEB.length, 'and the row names the whole byte-sum', String(rows[0].motion));
  ok(!listed.some((f) => /^b\./.test(f) && !/\.orbtheme$/.test(f)) && /past the 1572864/.test(String(rows[1].motion)),
    'a card one byte over cap: one sentence in the row, no strip file', JSON.stringify([rows[1].motion, listed.filter((f) => /^b\./.test(f))]));
  ok(!listed.some((f) => /^c\./.test(f) && !/\.orbtheme$/.test(f)) && /no meta to speak for it/.test(String(rows[2].motion)),
    'a strip before its meta: the same sentence-and-nothing-written deal', String(rows[2].motion));
  ok(rows[1].ok === true && rows[2].ok === true, 'a dropped motion never fails a design that baked');
  // run two: no --bake, so the door itself is shut (the first run's files go, to see clearly)
  NFS.rmSync(BAKE, { recursive: true, force: true });
  NFS.rmSync(NP.join(TMP, 'fake-log.json'), { force: true });
  const r2 = run([], { FAKE_NOBAKE: '1' });
  const log2 = JSON.parse(NFS.readFileSync(NP.join(TMP, 'fake-log.json'), 'utf8'));
  const mp = log2.posts.filter((p) => /motion/.test(p.p));
  ok(r2.status === 0 && mp.length === 6 && mp.every((p) => p.status === 400),
    'with no --bake the motion door answers 400 to every part', JSON.stringify(mp.map((p) => p.status)));
  const strays = [];
  (function walk(d) { for (const e of NFS.readdirSync(d, { withFileTypes: true })) {
    if (e.isDirectory()) walk(NP.join(d, e.name)); else if (/motion|\.card\.|\.page\./.test(e.name)) strays.push(e.name); } })(TMP);
  ok(strays.length === 0, 'and the run left nothing motion-shaped anywhere', strays.join(' '));
  NFS.rmSync(TMP, { recursive: true, force: true });
}

}
stripChecks().then(() => {
  console.log(fails ? fails + ' FAILED of ' + checked : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
}, (e) => { console.log('FAIL strip recorder harness threw: ' + (e && e.stack)); process.exit(1); });
