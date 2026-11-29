#!/usr/bin/env node
'use strict';
// clock-bench-phase1-design §3.6 / P1-8c: the clock's own journal, through the hosted contract
// (clock-host.js: adopt, toDoc, fromDoc) and theme@1/session against fake-hub.js. Thirty edits a
// person makes — sub-dial sizes, hands added, the dial's colours, two sound uploads and a picture
// — are journaled; a reload (the engine's art registry and the class's uploads emptied, a new
// session) restores them, and the document on screen is the very one before the reload: the
// same sha256 over its canonical JSON with every picture and sound in it, and the same toDoc.
require('./headless-stub.js');
const path = require('path');
const crypto = require('crypto');
const E = global.WatchEngine;
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const realSetTimeout = setTimeout;
realSetTimeout(() => { console.log('FAIL timed out (' + checked + ' checks run)'); process.exit(1); }, 120000).unref();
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

// the hub: the library's routes and the journal's, as journal.go keeps them
const fakeHub = require(path.join(require('./runtime-paths.js').RUNTIME, '_selftest', 'fake-hub.js'));
const fh = fakeHub();
global.fetch = (url, o) => fh.fetch(url, o);
global.location = window.location = { origin: 'http://hub', pathname: '/editor/192.0.2.7/clock/', search: '', replace() {} };
global.history = window.history = { state: null, replaceState(s, t, u) { const q = String(u).indexOf('?'); location.search = q >= 0 ? String(u).slice(q) : ''; } };
const storageWrites = [];
const spyStore = (w) => { const s = window[w]; const set = s.setItem; s.setItem = (k, v) => { storageWrites.push(w + ':' + k); return set.call(s, k, v); }; };
spyStore('localStorage');

const PATCH = OrbTheme.session({ slug: 'x', keys: () => [], state: () => ({}), set() {}, ready: () => true, say() {}, restore() {}, schema: () => 1, migrate: () => ({}), content: async () => ({}), apply: () => null }).journalPatch;
const canonHash = (o) => crypto.createHash('sha256').update(PATCH.canon(o)).digest('hex');

(async () => {
  // the controller, mounted as the hosted page mounts it
  const c = { d: null, step: 'dial', goStep() {}, size: 466, push: (nd) => onPush(nd), say() {}, ui: {}, setUi() {} };
  const draw = () => { const el = app.panes.left(c); el.type(el.props); };
  let onPush = () => {};
  draw();
  const ctl = window.ClockHost.ctl();
  await ctl.__mount;

  // the host's side of the session, as host@1/host.js wires it (CFG), over one snapshot `d`
  const page = (offers) => {
    const P = { d: null, said: [], offers: [], answers: offers || [] };
    P.ses = OrbTheme.session({
      slug: 'clock', keys: () => ['d'], state: () => ({ d: P.d }), set() {}, ready: () => true,
      say: (t) => P.said.push(t),
      restore: (snap) => { P.d = snap.d; app.adopt(P.d); },
      schema: () => app.schema, migrate: () => app.migrate || {},
      content: async (withArt) => app.toDoc(P.d, withArt),
      apply: (doc) => { const dd = app.fromDoc(doc); const why = !dd ? 'that design carries no theme' : app.check(dd); if (!why) { P.d = dd; app.adopt(P.d); } return why; },
      offer: (o) => { P.offers.push(o); return P.answers.shift() || null; },
      burstMs: () => -1,
    });
    onPush = (nd) => { P.d = nd; P.ses.track(); };
    return P;
  };

  // a library entry to edit: the Modern template, saved
  const A = page();
  A.d = Object.assign(window.ClockHost.templateSnap('modern'), { name: 'Journal bench' });
  app.adopt(A.d);
  await A.ses.boot();
  ok(await A.ses.saveDraft({ name: 'Journal bench', doc: await A.ses.doc(true) }), 'the design is saved to the library', A.said.join(' | '));
  location.search = '?entry=' + encodeURIComponent('Journal bench');
  ok(await A.ses.openEntry('Journal bench'), 'and opened from it');
  A.ses.track(); await wait(150);
  ok(A.ses.journal() && A.ses.journal().name === 'Journal bench', 'its journal is anchored to the entry');

  // thirty edits a person makes, each its own step
  const PIC = 'data:image/png;base64,' + Buffer.alloc(1400, 'p').toString('base64');
  require('./headless-stub.js').SIZES[PIC] = [256, 256];
  const pcm = (n, f) => { const a = new Int16Array(n); for (let i = 0; i < n; i++) a[i] = Math.round(8000 * Math.sin(i / f)); return a; };
  // each edit's document by hash: an edit the engine canonicalises away is no step
  const edits = [], changed = [];
  let last = canonHash(JSON.parse(JSON.stringify(await app.toDoc(A.d, true))));
  const step = async (what, fn) => {
    fn(); draw(); await wait(120); edits.push(what);
    const h = canonHash(JSON.parse(JSON.stringify(await app.toDoc(A.d, true))));
    if (h !== last) changed.push(what); else console.log('  (no change: ' + what + ')');
    last = h;
  };
  const sub = () => ctl.design().comps.find((x) => x.type === 'subdial');
  for (let i = 0; i < 8; i++) await step('sub-dial size ' + i, () => { const s = sub(); ctl.setComp(s.id, { size: (s.size || 40) + 1 }); });
  await step('a hand', () => ctl.addComp('hand'));
  await step('a sub-dial', () => ctl.addComp('subdial'));
  for (let i = 0; i < 6; i++) await step('dial colour ' + i, () => ctl.upd((d) => { d.dialColor = ['#102030', '#203040', '#304050', '#405060', '#506070', '#607080'][i]; }));
  await step('a tick sound upload', () => ctl.sndUpd((x) => { x.tick = 'upload'; x.up.tick_loop = { name: 'tick.wav', pcm: pcm(1200, 3), loop: true, rate: 22050, first: 0 }; }));
  await step('a picture', () => { E.assetRestore([{ id: 'bench-pic', name: 'bench.png', mime: 'image/png', kind: 'png', dataUrl: PIC }]); ctl.upd((d) => { d.bgArt = 'bench-pic'; }); });
  await wait(50);
  for (let i = 0; i < 6; i++) await step('picture zoom ' + i, () => ctl.upd((d) => { d.bgZoom = 1 + (i + 1) / 10; }));
  await step('a second sound upload', () => ctl.sndUpd((x) => { x.tick = 'upload'; x.up.tick_loop = { name: 'tock.wav', pcm: pcm(1500, 5), loop: true, rate: 22050, first: 0 }; }));
  for (let i = 0; i < 5; i++) await step('hand length ' + i, () => { const h = ctl.design().comps.find((x) => x.type === 'hand'); ctl.setComp(h.id, { length: 60 + i }); });
  ok(edits.length === 30, 'thirty edits', edits.length);
  await wait(3000);   // the 2 s debounce, and the write
  const J = A.ses.journal();
  const body = fh.journals.get('clock').get('Journal bench').body;
  ok(changed.length >= 28, 'at least 28 of them change the document', changed.length);
  ok(J.steps.length === changed.length && body && body.steps.length === J.steps.length && J.ver === J.written, 'the journal on the hub holds one step per change', J.steps.length + ' / ' + (body && body.steps.length) + ' / ' + changed.length);
  const hasPic = /orb-asset:[0-9a-f]{64}/.test(JSON.stringify(body));
  ok(hasPic && JSON.stringify(body).indexOf(PIC.slice(40, 120)) < 0, 'its picture and sounds ride by hash, never in a patch');
  const artHeld = fh.journals.get('clock').get('Journal bench').art.size;
  ok(artHeld >= 3, 'the picture and both sounds are in the store', artHeld);
  const before = await app.toDoc(A.d, true);
  const hBefore = canonHash(JSON.parse(JSON.stringify(before)));
  ok(before.assets.some((a) => a.dataUrl === PIC) && /tock\.wav/.test(JSON.stringify(before.sounds.up)), 'what is on screen holds the picture and the second sound');

  // the reload: the engine's art and the class's uploads gone, a new page, the entry reopened
  E.assetClear();
  app.adopt(window.ClockHost.templateSnap('station'));
  ok(!E.assetKnown('bench-pic'), 'the picture is gone from this page');
  const B = page(['restore']);
  B.ses.track();
  await B.ses.boot();
  B.ses.track(); await wait(400);
  // the save flow's coming back (gorb-os docs/specs/editor-save-design.md §2.5)
  ok(B.offers.length === 1 && B.offers[0].title === 'You have unsaved changes' && /^Changes to “Journal bench” from .+ aren’t saved yet: \d+ changes\.$/.test(B.offers[0].body), 'the reload offers the unsaved changes back', B.offers[0] && B.offers[0].body);
  await wait(500);
  const after = await app.toDoc(B.d, true);
  const hAfter = canonHash(JSON.parse(JSON.stringify(after)));
  ok(hAfter === hBefore, 'restored: the same document, by sha256 over its canonical JSON, the picture and the sounds in it', hAfter + ' vs ' + hBefore);
  ok(E.assetKnown('bench-pic') && after.assets.some((a) => a.dataUrl === PIC), 'the picture came back from the store, its bytes the same');
  ok(((ctl.sndDesign().up || {}).tick_loop || {}).name === 'tock.wav' && ctl.sndDesign().up.tick_loop.pcm instanceof Int16Array, 'the sound came back as samples the class plays');
  ok(B.ses.undoStack.length === J.steps.length, 'the replayed steps are the undo stack', B.ses.undoStack.length);
  B.ses.undo(); B.ses.track(); await wait(400);
  const undone = await app.toDoc(B.d, true);
  ok(undone.sounds.up.tick_loop.name === 'tick.wav' || JSON.stringify(undone.design.comps) !== JSON.stringify(after.design.comps), 'Undo walks back through a replayed step');
  ok(!storageWrites.some((k) => /journal|orb\./.test(k)), 'nothing of the journal in the browser’s storage', storageWrites.join());
  console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw: ' + (e && e.stack)); process.exit(1); });
