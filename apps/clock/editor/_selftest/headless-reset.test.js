#!/usr/bin/env node
'use strict';
// clock-bench-phase1-design §3.3 / P1-7: one reset per part. The clock's own Reset goes to one
// selection at a time — the part the inspector is looking at, back the way the design's template
// had it — so this suite mounts the editor as the hub hosts it (clock-host.js's contract over
// theme@1/session and fake-hub.js) and, for every part kind, dirties it, presses the inspector's
// Reset once, and reads what came back: the template's copy for a part the template has (Skeleton,
// Station), the part's own beginning for one the author added, and for both the empty case. It
// checks too that a press is one undo step with no second press asked, that a sub-dial's Reset
// stops at its face, that an id reused by another kind is not answered with the wrong part's copy,
// and that the hand set leaves the hands' depth alone.
require('./headless-stub.js');
const path = require('path');
const E = global.WatchEngine;
require('../stack.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x === undefined ? '' : '  [' + x + ']')); if (!c) fails++; };
const realSetTimeout = setTimeout;
realSetTimeout(() => { console.log('FAIL timed out (' + checked + ' checks run)'); process.exit(1); }, 90000).unref();
const wait = (ms) => new Promise((r) => realSetTimeout(r, ms));

global.React = window.React = {
  createElement: (type, props, ...kids) => ({ type, props: props || {}, kids }),
  createRef: () => ({ current: null }),
  useState: (v) => [v, () => {}],
  useEffect: (f) => { f(); },
  Fragment: 'frag',
};
require(require('./runtime-paths.js').STUDIO);
let app = null;
window.OrbHost = { register: (a) => { app = a; } };
window.__keys = []; window.addEventListener = () => {};
require('../clock-logic.js');
require('../clock-host.js');
const fakeHub = require(path.join(require('./runtime-paths.js').RUNTIME, '_selftest', 'fake-hub.js'));
const fh = fakeHub();
global.fetch = (url, o) => fh.fetch(url, o);
global.location = window.location = { origin: 'http://hub', pathname: '/editor/192.0.2.7/clock/', search: '', replace() {} };
global.history = window.history = { state: null, replaceState() {} };

// what a part is dirtied with: two fields of the kind itself, each a value the engine keeps
const DIRT = {
  opening: { size: 90, style: 'lip' },
  subdial: { size: 44, style: 'azure', open: 18 },
  wheel: { size: 70, form: 'slider', inner: 30 },
  cutout: { shape: 'rect', w: 60, h: 40 },
  index: { istyle: 'pips' },
  window: { fmt: 'DD', size: 6 },
  moon: { size: 30 },
  flare: { size: 26, opacity: 0.4 },
  hand: { length: 60, width: 5 },
};

(async () => {
  // the controller, mounted as the hosted page mounts it (the same rig headless-journal.test.js runs)
  const c = { d: null, step: 'dial', goStep() {}, size: 466, push: (nd) => onPush(nd), say() {}, ui: {}, setUi() {} };
  const draw = () => { const el = app.panes.left(c); el.type(el.props); };
  let onPush = () => {};
  draw();
  const ctl = window.ClockHost.ctl();
  await ctl.__mount;

  // the host's side of the session over one design, as host@1/host.js wires it: burstMs -1 keeps
  // every edit its own undo step, so a press's step count is the press's own
  const page = () => {
    const P = { d: null, said: [], offers: [] };
    P.ses = OrbTheme.session({
      slug: 'clock', keys: () => ['d'], state: () => ({ d: P.d }), set() {}, ready: () => true,
      say: (t) => P.said.push(t),
      restore: (snap) => { P.d = snap.d; app.adopt(P.d); },
      schema: () => app.schema, migrate: () => app.migrate || {},
      content: async (withArt) => app.toDoc(P.d, withArt), apply: () => null,
      offer: (o) => { P.offers.push(o); return null; },
      burstMs: () => -1,
    });
    onPush = (nd) => { P.d = nd; P.ses.track(); };
    return P;
  };
  // a design opened as a fresh one, and the canonical design as it stands on screen
  const open = async (key) => {
    const P = page();
    P.d = window.ClockHost[key === 'scratch' ? 'scratchSnap' : 'templateSnap'](key);
    app.adopt(P.d);
    await P.ses.boot();
    P.ses.track();
    return P;
  };
  const on = () => JSON.stringify(ctl.design());
  // dirty one part, press the inspector's Reset once, and report where it landed
  const resetOne = async (P, cid, kind, patch) => {
    const d0 = on();
    ctl.upd((d) => { const q = d.comps.find((x) => x.id === cid); Object.assign(q, patch); });
    draw(); await wait(20);
    const dirtied = on(), u0 = P.ses.undoStack.length;
    ctl.setState({ sel: cid, selKind: kind, step: 'parts', tab: kind === 'hand' ? 'hands' : 'comps' });
    const tip = ctl.renderVals().tabResetLabel, shown = ctl.renderVals().hasTabReset;
    ctl.renderVals().tabReset(); draw(); await wait(20);
    return { d0, dirtied, after: on(), tip, shown, steps: P.ses.undoStack.length - u0, said: ctl.state.status };
  };
  // every part of a template: dirtied, reset, and back where the template has it
  const fromTemplate = async (key) => {
    const P = await open(key);
    const T = ctl.design().comps.map((cc) => ({ id: cc.id, type: cc.type }));
    const names = [], tips = [];
    let armed = false;
    for (const t of T) {
      const r = await resetOne(P, t.id, t.type === 'hand' ? 'hand' : 'comp', DIRT[t.type]);
      ok(r.dirtied !== r.d0, key + '’s ' + t.type + ' ' + t.id + ' takes the dirt it is given');
      ok(r.after === r.d0, key + '’s ' + t.type + ' ' + t.id + ' comes back as the template has it');
      ok(r.steps === 1, key + '’s ' + t.type + ' ' + t.id + ': one press, one undo step', r.steps);
      ok(r.shown === true, 'and the inspector shows its Reset for a selected ' + t.type);
      tips.push(r.tip);
      if (/again/i.test(r.said)) armed = true;
      names.push(t.type);
    }
    ctl.setState({ sel: null, selKind: null });
    ok(ctl.renderVals().hasTabReset === false, 'with nothing selected there is no Reset: the list is the way to a part');
    return { names, tips, armed };
  };

  // ---- Skeleton: an opening, a sub-dial and three hands ---------------------------------------
  const sk = await fromTemplate('skeleton');
  ok(sk.names.sort().join(',') === 'hand,hand,hand,opening,subdial', 'Skeleton’s five parts are an opening, a sub-dial and three hands', sk.names.join(','));
  ok(sk.tips.every((t) => /^Put this .+ back the way Skeleton had it$/.test(t)), 'each tip names the part and the template it goes back to', sk.tips[0]);
  ok(!sk.armed, 'no press asks for a second one: the status line is the reset itself', ctl.state.status);

  // ---- Station: a flare and three hands ------------------------------------------------------
  const stn = await fromTemplate('station');
  ok(stn.names.sort().join(',') === 'flare,hand,hand,hand', 'Station’s four parts are its flare and three hands', stn.names.join(','));
  ok(stn.tips.every((t) => /^Put this .+ back the way Station had it$/.test(t)), 'and the tip names the template this design was started from', stn.tips[0]);
  ok(!stn.armed, 'no press there asks for a second one either', ctl.state.status);

  // ---- the empty case: every kind the author adds, back as it was added ----------------------
  {
    const P = await open('scratch');
    ctl.setDial(true); draw(); await wait(20);
    ok(ctl.design().comps.length === 0, 'the empty case starts with no parts at all', ctl.design().comps.length);
    const added = [];
    // add a part, dirty it, press Reset once: the design must land back where it stood
    const addAndReset = async (type, kind) => {
      ctl.addComp(type); draw(); await wait(20);
      const cid = ctl.state.sel;
      const r = await resetOne(P, cid, kind || 'comp', DIRT[type]);
      ok(r.dirtied !== r.d0, 'an added ' + type + ' takes the dirt it is given');
      ok(r.after === r.d0, 'and its Reset brings the design back to where it stood before the dirt', type);
      ok(r.steps === 1, 'one press, one undo step for the added ' + type, r.steps);
      ok(/^Put this .+ back as it was added$/.test(r.tip), 'and the tip says so, rather than naming a template it is not in', r.tip);
      added.push(type);
      return { cid, r };
    };
    await addAndReset('subdial');
    const wheel = await addAndReset('wheel');            // on the face just added, with its cutout
    const cut = ctl.design().comps.find((q) => q.type === 'cutout' && q.host === wheel.cid);
    ok(!!cut, 'the wheel came with the cutout it is read through');
    const rc = await resetOne(P, cut.id, 'comp', DIRT.cutout);
    ok(rc.after === rc.d0 && rc.steps === 1, 'and that cutout resets the same way', rc.steps);
    await addAndReset('index');
    await addAndReset('window');
    await addAndReset('moon');
    await addAndReset('flare');
    await addAndReset('opening');
    await addAndReset('hand', 'hand');
    ok(added.join(',') === 'subdial,wheel,index,window,moon,flare,opening,hand', 'every kind the Add list carries was reset in the empty case', added.join(','));
    // the kind's own defaults, named rather than compared with the function that writes them
    const w = ctl.design().comps.find((q) => q.type === 'wheel'), f = ctl.design().comps.find((q) => q.id === w.host);
    ok(w.form === 'ring' && w.size === Math.max(14, Math.round(+f.size * 0.94)) && w.read === 90,
      'a wheel added on a face comes back filling that face, as a ring at the dial default’s proportions', JSON.stringify([w.form, w.size, f.size]));
    // what the author named, placed and aimed at survives: a reset is the part's look, not its identity
    ctl.setComp(w.id, { name: 'Big date', shows: 'month', angle: 40, dist: 30 }); draw(); await wait(20);
    const r3 = await resetOne(P, w.id, 'comp', { form: 'barrel', size: 20 });
    const w2 = ctl.design().comps.find((q) => q.id === w.id);
    ok(w2.name === 'Big date' && w2.shows === 'month' && w2.angle === 40 && w2.dist === 30, 'a part’s own name, place and what it shows are kept', JSON.stringify([w2.name, w2.shows, w2.angle, w2.dist]));
    ok(w2.form === 'ring' && w2.size !== 20, 'while its look goes back to the defaults', JSON.stringify([w2.form, w2.size]));
    ok(r3.after !== r3.dirtied, 'which is a change the author can see, and undo', r3.after === r3.dirtied);
    // the second press asks for nothing: it changes nothing and costs no step
    const u = P.ses.undoStack.length;
    ctl.setState({ sel: w.id, selKind: 'comp', step: 'parts', tab: 'comps' });
    ctl.renderVals().tabReset(); draw(); await wait(20);
    ctl.renderVals().tabReset(); draw(); await wait(20);
    ok(P.ses.undoStack.length === u, 'pressing it twice in a row costs one undo step, not two', P.ses.undoStack.length - u);
    ok(!/again/i.test(ctl.state.status), 'and no press ever asks to be pressed again', ctl.state.status);
  }

  // ---- an id another kind uses: the copy the template holds is not for it --------------------
  {
    const P = await open('station');
    const flare = ctl.design().comps.find((q) => q.type === 'flare');
    // the author removed the flare and put a wheel where it stood: the same id, another kind
    ctl.upd((d) => { d.comps = d.comps.filter((q) => q.id !== flare.id).concat([{ id: flare.id, type: 'wheel', host: 'dial', angle: 0, dist: 108, rot: 0, size: 70, form: 'barrel', shows: 'day' }]); });
    draw(); await wait(20);
    const r = await resetOne(P, flare.id, 'comp', DIRT.wheel);
    const w = ctl.design().comps.find((q) => q.id === flare.id);
    ok(w.type === 'wheel', 'a reused id is answered with its own kind’s defaults, not the template’s copy under that id', w.type);
    ok(w.form === 'ring' && w.shows === 'day' && w.angle === 0 && w.dist === 108, 'and it keeps its place, its host and what it shows', JSON.stringify([w.form, w.shows, w.angle, w.dist]));
    ok(/^Put this .+ back as it was added$/.test(r.tip), 'and the tip says which way it goes back', r.tip);
  }

  // ---- a sub-dial is its face: the parts on it keep their own dirt ---------------------------
  {
    const P = await open('skeleton');
    const f = ctl.design().comps.find((q) => q.type === 'subdial'), hd = ctl.design().comps.find((q) => q.type === 'hand' && q.host === f.id);
    ctl.setComp(hd.id, { length: 33, width: 9 }); draw(); await wait(20);
    const dirty = JSON.stringify(ctl.design().comps.find((q) => q.id === hd.id));
    const r = await resetOne(P, f.id, 'comp', DIRT.subdial);
    ok(r.dirtied !== r.d0, 'the face takes the dirt it is given');
    ok(r.after === r.d0, 'the face is back where Skeleton has it, the hand dirt it was not given and all');
    ok(JSON.stringify(ctl.design().comps.find((q) => q.id === hd.id)) === dirty, 'and the hand on it is exactly as it was left: a sub-dial’s Reset stops at its face', dirty);
    ok(r.steps === 1, 'which is still one press and one undo step', r.steps);
  }

  // ---- the hand set leaves the hands' depth: a part's Reset is not the stack's ---------------
  {
    const P = await open('modern');
    ok(ctl.design().order === undefined, 'a fresh design carries no depth of its own', JSON.stringify(ctl.design().order));
    const h = ctl.design().comps.find((q) => q.type === 'hand' && q.shows === 'minute');
    ctl.moveHand(h.id, -1); draw(); await wait(30);
    const deep = JSON.stringify(ctl.design().order);
    ok(!!ctl.design().order, 'the author moves one hand and the design carries a depth', deep);
    const r = await resetOne(P, h.id, 'hand', DIRT.hand);
    ok(JSON.stringify(ctl.design().order) === deep, 'resetting that hand leaves the depth where it was', JSON.stringify(ctl.design().order));
    ok(r.after === r.d0, 'while the hand itself comes back as the template has it');
    // and the category's own reset, which the row's Reset reaches, no longer walks the order back
    ctl.resetTab('hands'); draw(); await wait(30);
    ok(JSON.stringify(ctl.design().order) === deep, 'the hand set’s reset leaves the depth alone (P1-7: it is the row’s own)', JSON.stringify(ctl.design().order));
  }

  // ---- the template's copy is the copy: an author's name on it goes too ----------------------
  {
    const P = await open('skeleton');
    const before = on();
    const f = ctl.design().comps.find((q) => q.type === 'subdial');
    ctl.setComp(f.id, { name: 'Small seconds' }); draw(); await wait(20);
    ok(on() !== before, 'the face carries the author’s name');
    const r = await resetOne(P, f.id, 'comp', { size: 30 });
    ok(r.after === before, 'the reset returns the template’s copy, name included',
      JSON.stringify(ctl.design().comps.find((q) => q.id === f.id).name));
    ok(r.steps === 1, 'one press, one undo step', r.steps);
  }

  console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw: ' + (e && e.stack)); process.exit(1); });
