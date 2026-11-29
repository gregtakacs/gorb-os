#!/usr/bin/env node
// theme@1/session's autosave journal (clock-bench-phase1-design §3.6, §6; P1-8b and P1-8c),
// driven like headless-session.test.js with the made-up "tint" app against fake-hub.js, on a
// fake clock so the debounce, the 15 s bound and the retry ladder are counted, not waited for.
// Every journal row of §6 is a case here: what is written and when, the line from the anchor
// under undo and redo, the caps, the store down and back, the refusals, the never-cases, and
// coming back — restore, decline, saved elsewhere, a corrupt or hostile journal, missing art, a
// newer schema, an editor updated in between — with storage spies proving nothing reaches
// localStorage or sessionStorage.
//
//   node headless-journal.test.js [--mutations]
'use strict';
const path = require('path');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const realSetTimeout = setTimeout, realSetImmediate = setImmediate;
realSetTimeout(() => { console.log('FAIL timed out (' + checked + ' checks run)'); process.exit(1); }, 120000).unref();

/* ---- --mutations: each mutant is session.js with one rule taken out; the suite, run against it
 * in a child, must fail. `mutants caught N/N` and no SURVIVED is the pass (the repo's style). */
const MUTANTS = {
  'no debounce': [['var quiet = J.headSize > J_BIG ? J_QUIET_BIG : J_QUIET;', 'var quiet = 0;']],
  'no 15 s bound': [['(J.firstAt || Date.now()) + J_MAX_WAIT', 'Infinity']],
  'no cap': [['if (J.steps.length >= J_STEPS || J.patch >= J_PATCH) { J.capped = true; jSay(); return; }', ''],
    ['if (J.steps.length + 1 > J_STEPS || J.patch + size > J_PATCH) { J.capped = true; jSay(); return; }', '']],
  'the undo cap truncates the journal': [['J.sizes.push(size); J.patch += size;\n        J.head = c.doc;', 'J.sizes.push(size); J.patch += size;\n        while (J.steps.length > undoMax()) { J.steps.shift(); J.sizes.shift(); }\n        J.head = c.doc;']],
  'a 409 (another window) not respected': [['if (r.status === 409) {', 'if (r.status === 409 && false) {']],
  'no anchor check': [['var matches = A.rev === rev && A.docHash === docHash && stored === docHash;', 'var matches = true;']],
  'replay onto a mismatched base': [['await hashText(canon(base)) !== J.anchor.baseHash', 'false']],
  'replay a step that does not follow': [['if (st.before !== prev) { out.why = JW.notNext; break; }', '']],
  'replay without checking a step’s result': [['if (await hashText(canon(next)) !== st.after) { out.why = JW.notAfter; break; }', '']],
  'art hash not verified': [['if (await shaHex(bytes) !== need[i]) { jpay.delete(need[i]); return false; }', '']],
  'a browser storage write': [['J.writing = true; jSay();', 'J.writing = true; jSay(); try { root.localStorage.setItem(\'orb.journal.\' + api.slug(), \'1\'); } catch (e) { /* none */ }']],
  'a write onto another entry': [["jurl('put', J.name,", "jurl('put', '',"]],
  'journaling during Rebake all': [["!(q && q.get('rebake') === '1') &&", '']],
  'journaling under the migration runner': [["typeof root.GorbRunner !== 'function' &&", '']],
  'unheld art is journaled anyway': [['if (lib.missing && lib.missing.length) r =', 'if (false) r =']],
  'the starting document’s art not checked': [['var named = refsIn(put.anchorDoc || null, new Set(used));', 'var named = new Set(used);']],
  'a patch path may name a prototype member': [["if (badSeg(u)) throw new Error(JW.noPath);", '']],
  // Y1b (clock-yes-items-design §2): opening a version is one journal step and writes nothing to it
  'opening a version merges into the last edit': [['      api.snapAt = 0;\n      var why = api.apply(o, W(\'session.a-version\'));', '      api.snapAt = Date.now();\n      var why = api.apply(o, W(\'session.a-version\'));']],
  'opening a version leaves the last edit settling': [['if (jn && !jn.dead && jn.pend && jn.pend.length) { clearTimeout(jn.settleT); await jSettle(jn); }', '']],
  'opening a version writes the version': [["if (!api.lastMade) say(W('session.opened-label-undo-goes-back'", "api.putVersion(nm, v); if (!api.lastMade) say(W('session.opened-label-undo-goes-back'"]],
  'a journal write makes a version': [["if (!r) r = await jcall(jurl('put', J.name, '&jrev=' + J.jrev),", "if (!r && J.name) await fetch(vUrl('save', J.name, '&label=j'), { method: 'POST' }); if (!r) r = await jcall(jurl('put', J.name, '&jrev=' + J.jrev),"]],
  'Save this version leaves the journal': [["if (ver) u += '&version=named&label=' + encodeURIComponent(ver.label || '');", "if (ver) { u = vUrl('save', name, '&label=' + encodeURIComponent(ver.label || '')); }"]],
};
if (process.argv.includes('--mutations')) {
  const fs = require('fs'), os = require('os'), { spawnSync } = require('child_process');
  const src = fs.readFileSync(path.join(__dirname, '..', 'theme@1', 'session.js'), 'utf8');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'journal-mutants-'));
  let caught = 0; const names = Object.keys(MUTANTS);
  for (const name of names) {
    let m = src, anchored = true;
    for (const [from, to] of MUTANTS[name]) { if (m.split(from).length !== 2) { anchored = false; break; } m = m.replace(from, to); }
    if (!anchored) { console.log('mutant ' + name + ': anchor not found once — FAIL'); continue; }
    const file = path.join(dir, 'session.js'); fs.writeFileSync(file, m);
    const r = spawnSync(process.execPath, [__filename], { env: Object.assign({}, process.env, { JOURNAL_SESSION: file }), encoding: 'utf8', timeout: 180000 });
    const bit = r.status !== 0;
    if (bit) caught++;
    const first = String(r.stdout || '').split('\n').filter((l) => /^FAIL /.test(l))[0] || '';
    console.log('mutant ' + name + ': ' + (bit ? 'CAUGHT  ' + first.slice(0, 120) : 'SURVIVED'));
  }
  fs.rmSync(dir, { recursive: true, force: true });
  console.log('mutants caught ' + caught + '/' + names.length);
  process.exit(caught === names.length ? 0 : 1);
}

/* ---- a fake clock: the session's timers and Date.now run on it; crypto and promises run real */
let NOW = 1_700_000_000_000, timers = [], tid = 0;
const realNow = Date.now;
Date.now = () => NOW;
global.setTimeout = (fn, ms) => { const id = ++tid; timers.push({ id, at: NOW + Math.max(0, +ms || 0), fn }); return id; };
global.clearTimeout = (id) => { timers = timers.filter((t) => t.id !== id); };
const settle = async () => { for (let i = 0; i < 40; i++) await new Promise((r) => realSetImmediate(r)); await new Promise((r) => realSetTimeout(r, 2)); for (let i = 0; i < 20; i++) await new Promise((r) => realSetImmediate(r)); };
// move the clock on, running every timer that falls due on the way, in order
const advance = async (ms) => {
  const end = NOW + ms;
  await settle();
  for (;;) {
    timers.sort((a, b) => a.at - b.at || a.id - b.id);
    const t = timers[0];
    if (!t || t.at > end) break;
    timers.shift();
    NOW = Math.max(NOW, t.at);
    try { t.fn(); } catch (e) { console.log('FAIL a timer threw: ' + (e && e.stack)); fails++; }
    await settle();
  }
  NOW = end;
  await settle();
};

/* ---- the window: storage spies, an address with history, the hub */
const writes = [];
const spy = (name) => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => { writes.push(name + ':' + k); m.set(k, String(v)); }, removeItem: (k) => { m.delete(k); } }; };
global.window = globalThis;
global.localStorage = spy('localStorage');
global.sessionStorage = spy('sessionStorage');
const replaced = [];
global.location = { origin: 'http://hub', search: '', pathname: '/editor/192.0.2.7/tint/', replace: (u) => replaced.push(String(u)) };
const addresses = [];
global.history = { state: null, replaceState: (s, t, u) => { addresses.push(String(u)); const q = String(u).indexOf('?'); location.search = q >= 0 ? String(u).slice(q) : ''; } };
const fakeHub = require(path.join(__dirname, 'fake-hub.js'));
let fh = fakeHub();
let down = false;
global.fetch = async (url, o) => {
  if (down) throw new TypeError('Failed to fetch');
  return fh.fetch(url, o);
};
// the words lookup and the kit's words, loaded first as host@1/page.html loads them
require(path.join(__dirname, '..', 'ui@1', 'words.js'));
require(path.join(__dirname, '..', 'studio@1', 'words.en.js'));
require(process.env.JOURNAL_SESSION || path.join(__dirname, '..', 'theme@1', 'session.js'));
const ON_HUB = '/editor/192.0.2.7/tint/';

// a picture the design carries: a data URL the art-by-hash rule takes (over 512 bytes)
const PIC = 'data:image/png;base64,' + Buffer.from('P'.repeat(900)).toString('base64');
const PIC2 = 'data:image/png;base64,' + Buffer.from('Q'.repeat(900)).toString('base64');

/* the made-up app: colour, size, name and a picture are its design */
const mk = (opts) => {
  const app = { state: { color: 'red', size: 10, name: 'Untitled', pic: '', sel: null, status: '' }, applied: [], offers: [], answers: [], schema: 1, steps: {}, said: [] };
  app.set = (p) => Object.assign(app.state, p);
  app.ses = OrbTheme.session(Object.assign({
    slug: 'tint',
    keys: () => ['color', 'size', 'name', 'pic'],
    state: () => app.state, set: app.set,
    ready: () => true,
    say: (t) => { app.state.status = t; app.said.push(t); },
    restore: (snap, text) => app.set(Object.assign({}, snap, { status: text })),
    burstMs: () => -1,
    schema: () => app.schema, migrate: () => app.steps,
    content: async (withArt) => ({ color: app.state.color, size: app.state.size, name: app.state.name, pic: withArt ? app.state.pic : '' }),
    apply: (o, from) => { if (!o.color) return 'that design has no tint in it'; app.applied.push(from); app.set({ color: o.color, size: o.size, name: o.name || '', pic: o.pic || '' }); return null; },
    offer: (o) => { app.offers.push(o); const a = app.answers.length ? app.answers.shift() : null; return a; },
    rename: (n) => { app.set({ name: n }); app.ses.track(); },
  }, opts || {}));
  return app;
};
const edit = (app, p) => { app.set(p); app.ses.track(); };
const puts = () => fh.calls.filter((u) => /\/library\/journal\/put/.test(u));
const slot = (name) => fh.journals.has('tint') ? fh.journals.get('tint').get(name || '') : undefined;
const body = (name) => { const s = slot(name); return s && s.body; };
const doc = (color, extra) => Object.assign({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color, size: 5, name: 'Sectional', pic: '' }, extra || {});
// a fresh hub with one entry, and a page booted on it at ?entry=
const fresh = (opts) => { fh = fakeHub(opts); timers = []; writes.length = 0; addresses.length = 0; replaced.length = 0; down = false; location.pathname = ON_HUB; location.search = ''; global.GorbHost = undefined; };
const seed = (name, d) => { if (!fh.drafts.has('tint')) fh.drafts.set('tint', new Map()); fh.drafts.get('tint').set(name, Object.assign(d, { saved: { name, at: ++fh.at } })); };
const boot = async (search, opts, answers) => {
  location.search = search || '';
  const a = mk(opts);
  if (answers) a.answers = answers.slice();
  a.ses.track();
  await a.ses.boot();
  a.ses.track();            // as the host's effect does after every design it is handed
  await advance(10);
  return a;
};
// the page as a person leaves it: n edits, each its own step, then the writes land
const edits = async (a, n, f) => { for (let i = 0; i < n; i++) { edit(a, f ? f(i) : { size: 100 + i }); await advance(80); } };
const quiet = () => advance(20000);

(async () => {
  // ---- the patches: a random walk of 500 edits, each step's ops on its before give its after, by hash
  {
    const P = mk().ses.journalPatch;
    let seed32 = 7; const rnd = (n) => { seed32 = (seed32 * 1103515245 + 12345) & 0x7fffffff; return seed32 % n; };
    const keys = ['a', 'b', 'c/d', 'e~f', '__x', 'k'];
    const mut = (v, depth) => {
      if (depth > 3 || rnd(4) === 0) return [rnd(100), 'w' + rnd(50), null, true, [1, 2], { z: rnd(9) }][rnd(6)];
      if (Array.isArray(v)) { const c = v.slice(); const op = rnd(3); if (op === 0) c.push(mut(null, depth + 1)); else if (op === 1 && c.length) c.splice(rnd(c.length), 1); else if (c.length) c[rnd(c.length)] = mut(c[0], depth + 1); return c; }
      if (v && typeof v === 'object') { const c = Object.assign({}, v); const k = keys[rnd(keys.length)]; if (rnd(4) === 0) delete c[k]; else c[k] = mut(c[k], depth + 1); return c; }
      return rnd(2) ? { a: v, list: [v] } : [v];
    };
    const crypto = require('crypto'), h = (x) => crypto.createHash('sha256').update(P.canon(x)).digest('hex');
    let d = { a: 1, list: [1, 2, 3], nest: { b: 'x' } }, bad = 0;
    for (let i = 0; i < 500; i++) {
      const n = mut(d, 0);
      const nd = n && typeof n === 'object' && !Array.isArray(n) ? n : { wrapped: n };
      const ops = P.diff(d, nd);
      // an edit that changes nothing is no step: no ops, the same document
      let got; try { got = ops.length ? P.apply(d, ops) : d; } catch (e) { got = { threw: e.message }; }
      if (h(got) !== h(nd)) bad++;
      d = nd;
    }
    ok(bad === 0, 'a random walk of 500 edits: every patch applied to its before document gives its after, by hash', bad + ' of 500 off');
    let threw = 0;
    for (const p of ['/__proto__/x', '/constructor/prototype/x', '/a/~2', 'a', '/list/01', '/list/9']) {
      try { P.apply({ a: { b: 1 }, list: [1] }, [{ op: 'replace', path: p, value: 1 }]); } catch (e) { threw++; }
    }
    let proto = null; try { proto = P.apply({ a: 1 }, [{ op: 'add', path: '/__proto__', value: { polluted: true } }]); } catch (e) { proto = 'threw'; }
    ok(proto === 'threw', 'an add of a document’s own __proto__ throws: nothing reaches an object’s prototype', JSON.stringify(proto && proto.polluted));
    ok(threw === 6 && ({}).x === undefined, 'a patch naming a prototype member, a bad escape, a relative path or an index that is not there throws, and pollutes nothing', threw);
  }

  // ---- a fresh template start, never edited: nothing written
  {
    fresh();
    const a = await boot('');
    a.ses.restart({ from: 'template:sun' }); a.ses.track();
    await quiet();
    ok(!puts().length && !body(''), 'a fresh template start that is never edited writes nothing', puts().join());
    ok(a.ses.journalStatus() && a.ses.journalStatus().text === 'Saved', 'and the top bar says Saved', JSON.stringify(a.ses.journalStatus()));
  }

  // ---- a fresh design with steps, then another fresh start: asked first; one slot, never an entry
  {
    fresh();
    const a = await boot('');
    a.ses.restart({ from: 'template:sun' }); a.ses.track(); await advance(10);
    await edits(a, 3);
    await quiet();
    const b = body('');
    ok(b && b.steps.length === 3 && b.anchor.from === 'template:sun' && b.anchor.name === '' && b.anchorDoc && b.anchorDoc.format === 'wc-design', 'a fresh design journals its steps into the unsaved slot, carrying the design it started from', JSON.stringify(b && b.anchor));
    ok(addresses.some((u) => /[?&]unsaved=1/.test(u)), 'and the address says ?unsaved=1, so a reload reopens it', addresses.join());
    ok(a.ses.freshNeedsAsk(), 'another fresh start has a question to ask');
    a.answers = ['cancel'];
    ok(!(await a.ses.beforeFresh()) && /will be replaced/.test(a.offers[a.offers.length - 1].body) && /3 steps/.test(a.offers[a.offers.length - 1].body), 'asking first: “Your unsaved new design (3 steps) will be replaced”, and Cancel keeps it', a.offers.length && a.offers[a.offers.length - 1].body);
    a.answers = ['replace'];
    ok(await a.ses.beforeFresh(), 'Replace it goes on');
    a.ses.restart({ from: 'blank' }); a.ses.track(); await advance(10);
    await edits(a, 2, (i) => ({ color: 'c' + i }));
    await quiet();
    const slots = [...fh.journals.get('tint').keys()];
    ok(slots.length === 1 && slots[0] === '' && body('').steps.length === 2 && body('').anchor.from === 'blank', 'the next fresh design replaced the slot: never a second one', JSON.stringify(slots));
    ok(!fh.drafts.has('tint') || fh.drafts.get('tint').size === 0, 'and journaling made no entry');
  }

  // ---- v1.9.8 (owner 2026-11-28): Undo replace. greg lost a 41-step design to Replace it: the
  // store keeps the replaced slot 24 h, the page offers Undo at once and the start screen offers it
  // back while it is kept; a bring-back swaps, so the new design's steps are kept the same way.
  {
    fresh();
    const a = await boot('');
    a.ses.restart({ from: 'template:sun' }); a.ses.track(); await advance(10);
    await edits(a, 4);
    await quiet();
    a.answers = ['replace'];
    ok(await a.ses.beforeFresh(), 'Replace it goes on');
    ok(fh.calls.some((u) => /\/library\/journal\/set-aside\?/.test(u)), 'and asks the store to keep what it replaces', fh.calls.filter((u) => /journal/.test(u)).join(' '));
    const rp = a.ses.takeReplaced();
    ok(rp && rp.text === 'Your unsaved design (4 steps) was replaced. It is kept for 24 hours' && rp.undo === 'Undo replace', 'the page has a line and an Undo to say, once', JSON.stringify(rp));
    ok(a.ses.takeReplaced() === null, 'and only once');
    const pv = a.ses.previousSlot();
    ok(pv && pv.steps === 4 && pv.expires === NOW + 24 * 3600 * 1000, 'the start screen knows the replaced design for 24 hours', JSON.stringify(pv));
    ok(/^Bring back the design you replaced \(4 steps, \d\d:\d\d\)$/.test(a.ses.previousLabel()), 'and offers it: “Bring back the design you replaced (4 steps, time)”', a.ses.previousLabel());
    a.ses.restart({ from: 'blank' }); a.ses.track(); await advance(10);
    await edits(a, 2, (i) => ({ color: 'c' + i }));
    await quiet();
    ok(body('').steps.length === 2 && body('').anchor.from === 'blank', 'the new design journals into the unsaved slot from its first step', body('') && body('').steps.length);
    // Undo: the 4 steps come back on screen, the 2 new ones are kept as the replaced design now
    ok(await a.ses.bringBack(), 'Undo replace brings the design back');
    ok(body('').steps.length === 4 && body('').anchor.from === 'template:sun' && a.state.size === 103, 'its four steps are on screen and in the unsaved slot', JSON.stringify([body('').steps.length, a.state.size]));
    ok(/The design you replaced is back \(4 steps\)/.test(a.said.join(' | ')), 'and the page says so', a.said.slice(-2).join(' | '));
    ok(a.ses.previousSlot() && a.ses.previousSlot().steps === 2, 'the design it replaced in turn is kept, so the undo lost nothing', JSON.stringify(a.ses.previousSlot()));
    a.ses.track(); await advance(10);          // as the host's effect does after the design it is handed
    edit(a, { size: 999 }); await quiet();
    ok(body('').steps.length === 5, 'and work carries on in the brought-back design', body('').steps.length);
    // 24 hours on the kept design is gone, and a late Undo says so
    NOW += 24 * 3600 * 1000 + 1;
    ok(!a.ses.previousSlot(), 'after 24 hours nothing is offered');
    ok(!(await a.ses.bringBack()) && /not kept any more/.test(a.said[a.said.length - 1]), 'a late bring-back says the design is not kept any more', a.said[a.said.length - 1]);
  }
  // a boot reads the kept design, so the start screen offers it after a reload
  {
    fresh();
    const a = await boot('');
    a.ses.restart({ from: 'template:sun' }); a.ses.track(); await advance(10);
    await edits(a, 3); await quiet();
    a.answers = ['replace']; await a.ses.beforeFresh();
    const b2 = await boot('');
    ok(b2.ses.previousSlot() && b2.ses.previousSlot().steps === 3, 'a reload offers the replaced design back', JSON.stringify(b2.ses.previousSlot()));
  }
  // an older store (no set-aside door): Replace it is what it was, and nothing is offered
  {
    fresh({ previous: false });
    const a = await boot('');
    a.ses.restart({ from: 'template:sun' }); a.ses.track(); await advance(10);
    await edits(a, 3); await quiet();
    a.answers = ['replace'];
    ok(await a.ses.beforeFresh() && a.ses.takeReplaced() === null && !a.ses.previousSlot(), 'a store without the doors: the replace goes on, no Undo, nothing kept');
    a.ses.restart({ from: 'blank' }); a.ses.track(); await advance(10);
    await edits(a, 1, () => ({ color: 'x' })); await quiet();
    ok(body('').steps.length === 1, 'and the new design replaces the slot as before', body('') && body('').steps.length);
  }

  // ---- slider drags and typing: one step per burst, one write per pause, at most one per 15 s
  {
    fresh();
    const a = await boot('', { burstMs: () => 600 });
    a.ses.restart({ from: 'blank' }); a.ses.track(); await advance(10);
    for (let i = 0; i < 10; i++) { edit(a, { size: 200 + i }); await advance(50); }   // a drag: one burst
    await advance(700);
    ok(a.ses.journal().steps.length === 1, 'a drag of ten moves inside the burst window is one step', a.ses.journal().steps.length);
    await advance(2100);
    ok(puts().length === 1, 'and one write, 2 s after the step closed', puts().length);
    const p0 = puts().length;
    // typing for 40 s without a pause long enough: steps keep closing, writes are bounded at 15 s
    for (let i = 0; i < 40; i++) { edit(a, { name: 'N' + i }); await advance(1000); }
    const during = puts().length - p0;
    ok(during >= 2 && during <= 3, 'forty steps a second apart: a write at most every 15 s', during);
    await advance(3000);
    ok(a.ses.journal().written === a.ses.journal().ver && body('').steps.length === a.ses.journal().steps.length, 'the pause after writes the rest');
    // a document over 2 MB waits 5 s
    const big = 'x'.repeat(2.1 * 1024 * 1024);
    edit(a, { name: big }); await advance(700);
    const before = puts().length;
    await advance(2500);
    ok(puts().length === before, 'over 2 MB: no write at 2 s');
    await advance(3000);
    ok(puts().length === before + 1, 'and the write at 5 s', puts().length - before);
  }

  // ---- undo, then a new edit: the undone steps leave the journal; undo back to the anchor: Saved
  {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    ok(a.state.color === 'teal', 'the entry opened');
    await edits(a, 4, (i) => ({ color: 'c' + i }));
    await quiet();
    ok(body('Sectional').steps.length === 4, 'four steps kept for the entry', body('Sectional') && body('Sectional').steps.length);
    ok(addresses.some((u) => /entry=Sectional/.test(u)), 'the address names the entry', addresses.join());
    a.ses.undo(); a.ses.track(); a.ses.undo(); a.ses.track(); await advance(200);
    ok(a.ses.journal().steps.length === 2 && a.ses.journal().redo.length === 2, 'two undos walk the journal back two steps', a.ses.journal().steps.length);
    a.ses.redo(); a.ses.track(); await advance(200);
    ok(a.ses.journal().steps.length === 3, 'a redo puts one back', a.ses.journal().steps.length);
    edit(a, { size: 77 }); await advance(200);
    ok(a.ses.journal().steps.length === 4 && !a.ses.journal().redo.length && a.ses.journal().steps[3].ops.some((o) => o.path === '/size'), 'an edit after an undo drops what was undone', a.ses.journal().steps.length);
    await quiet();
    ok(body('Sectional').steps.length === 4, 'and the journal written says so');
    for (let i = 0; i < 4; i++) { a.ses.undo(); a.ses.track(); await advance(100); }
    await quiet();
    ok(body('Sectional').steps.length === 0 && a.ses.journalStatus().text === 'Saved', 'undo back to the anchor writes an empty journal: Saved', JSON.stringify(a.ses.journalStatus()));
  }

  // ---- more than 100 steps: every one kept; after a reload the last 100 are the undo stack
  {
    fresh();
    seed('Long', doc('teal', { name: 'Long' }));
    const a = await boot('?entry=Long');
    await edits(a, 130);
    await quiet();
    ok(a.ses.undoStack.length === 100 && body('Long').steps.length === 130, 'the undo stack stops at 100, the journal keeps all 130', a.ses.undoStack.length + ' / ' + (body('Long') && body('Long').steps.length));
    const b = await boot('?entry=Long', {}, ['restore']);
    // the save flow's coming back (editor-save §2.5): two answers, the time and the count once
    ok(b.offers.length === 1 && b.offers[0].title === 'You have unsaved changes' && /^Changes to “Long” from .+ aren’t saved yet: 130 changes\.$/.test(b.offers[0].body) &&
      (b.offers[0].body.match(/130/g) || []).length === 1 && b.offers[0].buttons.map((x) => x.label + '=' + x.value).join(' / ') === 'Discard them=discard / Keep editing them=restore',
      'a reload asks “You have unsaved changes”: Discard them or Keep editing them, the change count once', b.offers[0] && b.offers[0].title + ' | ' + b.offers[0].body);
    const W0 = global.OrbStudio.words('kit');
    ok(W0('session.journal.changes', { n: 1 }) === '1 change' && W0('session.journal.back-body-renamed', { name: 'Scope', at: '3:12 PM', steps: '2 changes', to: 'Scope night' }) === 'Changes to “Scope” from 3:12 PM aren’t saved yet: 2 changes, renamed to “Scope night”.',
      'one change reads as one, and a rename among them is named');
    // one step is said as one change, not “1 steps”
    const W1 = global.OrbStudio.words('kit');
    const one = W1('session.journal.restore-body', { n: 1, at: '09:30' });
    ok(one === 'Puts back the one change you made since your last save, at 09:30. Undo takes it back off.', 'the restore body for a single step reads as one change', one);
    ok(b.state.size === 229 && b.ses.undoStack.length === 100 && b.ses.journal().steps.length === 130, 'Restore replays all 130; the last 100 are the undo stack', b.state.size + ' ' + b.ses.undoStack.length);
    b.ses.undo(); b.ses.track(); await advance(200);
    ok(b.state.size === 228 && b.said.indexOf('Undoing a restored step…') >= 0, 'Undo opens the step before it through the app: “Undoing a restored step…”', b.state.size);
    ok(b.ses.journal().steps.length === 129, 'and the journal walks back with it', b.ses.journal().steps.length);
  }

  // ---- reload, declined, then a reload: offered again (kept until the first edit)
  {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    await edits(a, 3, (i) => ({ color: 'c' + i }));
    await quiet();
    const b = await boot('?entry=Sectional', {}, ['no']);
    ok(b.state.color === 'teal' && b.offers.length === 1, 'declining opens the saved entry');
    await quiet();
    ok(body('Sectional').steps.length === 3, 'and keeps the journal');
    const c = await boot('?entry=Sectional', {}, ['restore']);
    ok(c.offers.length === 1 && c.state.color === 'c2', 'a reload offers it again, and restores it', c.state.color);
    // a declined journal is replaced by the first edit after the decline
    const d = await boot('?entry=Sectional', {}, ['no']);
    await edits(d, 1, () => ({ size: 1 }));
    await quiet();
    ok(body('Sectional').steps.length === 1 && body('Sectional').steps[0].ops.some((o) => o.path === '/size'), 'the first edit after declining replaces it', JSON.stringify(body('Sectional').steps.map((s) => s.ops)));
  }

  // ---- saved elsewhere (rev), or the file replaced under the same rev (docHash): never replayed onto it
  for (const how of ['rev', 'hash']) {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    await edits(a, 2, (i) => ({ color: 'c' + i, pic: i ? PIC : '' }));
    await quiet();
    if (how === 'rev') seed('Sectional', doc('olive'));
    else fh.drafts.get('tint').get('Sectional').size = 99;      // the bytes changed, the stamp did not
    const b = await boot('?entry=Sectional', {}, ['new']);
    ok(b.offers.length === 1 && /saved elsewhere after these 2 steps were made/.test(b.offers[0].body) && !b.offers[0].buttons.some((x) => x.value === 'restore'),
      how + ': ““Sectional” was saved elsewhere after these 2 steps were made”, and no Restore onto it', b.offers[0] && b.offers[0].body);
    ok(b.state.color === 'c1' && b.state.pic === PIC && /\(unsaved changes\)$/.test(b.state.name) && b.ses.journal().name === '', how + ': Open them as a new design replays them onto their own base, named “… (unsaved changes)”', b.state.color + ' ' + b.state.name);
    await quiet();
    ok(body('') && body('').steps.length >= 2 && (!body('Sectional') || body('Sectional').steps.length === 0) && fh.drafts.get('tint').get('Sectional').color === (how === 'rev' ? 'olive' : 'teal'),
      how + ': the steps now live in the unsaved slot, the entry’s journal is gone, the entry is untouched', JSON.stringify([body('') && body('').steps.length, body('Sectional') && body('Sectional').steps.length]));
    const c = await boot('?entry=Sectional', {}, []);
    ok(!c.offers.length, how + ': and the entry offers nothing more');
  }

  // ---- discard
  {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    await edits(a, 2);
    await quiet();
    seed('Sectional', doc('olive'));
    const b = await boot('?entry=Sectional', {}, ['discard']);
    ok(b.state.color === 'olive' && !body('Sectional') && /Discarded/.test(b.state.status), 'Discard them: the saved entry, the journal gone', b.state.status);
  }

  // ---- a deleted entry takes its journal with it
  {
    fresh();
    seed('Gone', doc('teal', { name: 'Gone' }));
    const a = await boot('?entry=Gone');
    await edits(a, 2);
    await quiet();
    ok(body('Gone'), 'a journal for the entry');
    await a.ses.forgetEntry('Gone', 'all');
    ok(!slot('Gone'), 'forget takes the entry’s journal with it');
  }

  // ---- truncated or corrupt journals, an unknown path, missing art: stop at the last good step
  {
    const mutateCases = [
      ['a broken hash chain', (j) => { j.steps[2].before = 'f'.repeat(64); }, 2],
      ['a flipped value', (j) => { j.steps[1].ops[0].value = 'flipped'; }, 1],
      ['a cut journal', (j) => { j.steps.length = 3; j.steps.push({ n: 4 }); j.steps.push({ n: 5, ops: '' }); }, 3],
      ['a patch naming an unknown path', (j) => { j.steps[3].ops = [{ op: 'replace', path: '/nope/deep', value: 1 }]; }, 3],
      ['a prototype path', (j) => { j.steps[0].ops = [{ op: 'add', path: '/__proto__/x', value: 1 }]; }, 0],
    ];
    for (const [what, mutate, good] of mutateCases) {
      fresh();
      seed('Sectional', doc('teal'));
      const a = await boot('?entry=Sectional');
      await edits(a, 5, (i) => ({ color: 'c' + i }));
      await quiet();
      mutate(body('Sectional'));
      const b = await boot('?entry=Sectional', {}, ['restore']);
      const o = b.offers[0] || {};
      ok(/could not be replayed/.test(o.body || '') && new RegExp('Step ' + (good + 1) + ' of 5').test(o.body), what + ': the offer says which step and why', o.body);
      if (good) ok(b.state.color === 'c' + (good - 1) && b.ses.journal().steps.length === good, what + ': Restore gives the ' + good + ' good steps', b.state.color);
      else ok(!o.buttons.some((x) => x.value === 'restore') && b.state.color === 'teal', what + ': nothing good to restore, the saved entry stands');
    }
    // a base that is not the one the journal recorded: refused for that, before any step
    {
      fresh();
      seed('Sectional', doc('teal'));
      const t0 = await boot('?entry=Sectional');
      await edits(t0, 2, (i) => ({ color: 'c' + i }));
      await quiet();
      body('Sectional').base.size = 999;
      const t1 = await boot('?entry=Sectional', {}, ['restore']);
      ok(/Step 1 of 2 could not be replayed: the design it starts from is not the one recorded/.test((t1.offers[0] || {}).body) && t1.state.color === 'teal', 'a tampered base: never replayed onto, and said so', (t1.offers[0] || {}).body);
    }
    // a step whose picture is not in the store
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    await edits(a, 3, (i) => ({ pic: [PIC, PIC2, PIC][i], size: i }));
    await quiet();
    const h2 = require('crypto').createHash('sha256').update(Buffer.from('Q'.repeat(900))).digest('hex');
    slot('Sectional').art.delete(h2);
    const b = await boot('?entry=Sectional', {}, ['restore']);
    ok(/Step 2 of 3 could not be replayed: a picture or sound it uses is not in the store/.test((b.offers[0] || {}).body) && b.state.pic === PIC && b.state.size === 0, 'a step whose picture the store lost: stopped at the step before it, naming the picture', (b.offers[0] || {}).body);
    // a picture the store hands back as other bytes than its hash: not taken, stopped there too
    slot('Sectional').art.set(h2, Buffer.from('R'.repeat(900)).toString('base64'));
    const b2 = await boot('?entry=Sectional', {}, ['restore']);
    ok(/Step 2 of 3 could not be replayed: a picture or sound it uses is not in the store/.test((b2.offers[0] || {}).body) && b2.state.pic === PIC, 'a picture that came back as other bytes than its hash is refused, stopping the replay before it', (b2.offers[0] || {}).body);
    // a damaged file (the hub says so): Discard or Not now
    fresh();
    seed('Sectional', doc('teal'));
    const c0 = await boot('?entry=Sectional');
    await edits(c0, 1);
    await quiet();
    slot('Sectional').body = { format: 'zip' };
    const c = await boot('?entry=Sectional', {}, ['discard']);
    ok(c.offers.length === 1 && c.state.color === 'teal', 'a journal that is not one is offered for discarding, never replayed', (c.offers[0] || {}).body);
  }

  // ---- art by hash: uploaded once, never inside a patch
  {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    await edits(a, 1, () => ({ pic: PIC }));
    await quiet();
    await edits(a, 1, () => ({ size: 3 }));
    await quiet();
    const all = JSON.stringify(body('Sectional'));
    const ups = fh.calls.filter((u) => /journal\/put/.test(u)).length;
    ok(all.indexOf(PIC.slice(30, 90)) < 0 && /orb-asset:[0-9a-f]{64}/.test(all) && slot('Sectional').art.size === 1, 'a picture rides by hash: the journal holds the ref, the store the bytes once', ups);
  }

  // ---- the editor was updated: replayed in the recording schema, then migrated once
  {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    await edits(a, 2, (i) => ({ color: 'c' + i }));
    await quiet();
    const b = await (async () => {
      location.search = '?entry=Sectional';
      const x = mk();
      x.schema = 2; x.steps = { 1: (d) => Object.assign(d, { color: String(d.color).toUpperCase() }) };
      x.answers = ['restore'];
      x.ses.track(); await x.ses.boot(); await advance(10);
      return x;
    })();
    ok(b.state.color === 'C1', 'a journal recorded by schema 1, restored by a schema 2 editor: the steps applied in schema 1, the result migrated once', b.state.color);
    await quiet();
    ok(body('Sectional').anchor.schema === 2 && body('Sectional').steps.length === 2, 'and the journal is written again in this editor’s schema', JSON.stringify(body('Sectional').anchor));
    // a journal from a newer schema: not replayed, kept, said
    const c = await (async () => { location.search = '?entry=Sectional'; const x = mk(); x.schema = 1; x.ses.track(); await x.ses.boot(); await advance(10); return x; })();
    ok(c.state.color === 'teal' && /newer editor \(design schema 2\)/.test(c.state.status), 'a journal from a newer schema is not replayed, and says so', c.state.status);
    edit(c, { size: 1 }); await quiet();
    ok(body('Sectional').anchor.schema === 2, 'and it is kept: this page does not write over it');
  }

  // ---- two windows on one entry: the second writer is refused and stops
  {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    const b = await boot('?entry=Sectional');
    await edits(a, 1, () => ({ color: 'a' }));
    await quiet();
    await edits(b, 1, () => ({ color: 'b' }));
    await quiet();
    ok(b.ses.journalStatus().warn && /being changed in another window/.test(b.ses.journalStatus().text) && body('Sectional').steps[0].ops[0].value === 'a', 'the second window is refused (jrev), says ““Sectional” is being changed in another window” and stops', b.ses.journalStatus().text);
    ok(b.state.color === 'b' && b.ses.journalUnkept(), 'its work stays on screen, with the leave question on');
    const n = puts().length;
    await edits(b, 2); await quiet();
    ok(puts().length === n, 'and it writes no more');
  }

  // ---- the caps: Save soon at 80 %, then journaling stops with the work on screen
  {
    fresh();
    const a = await boot('');
    a.ses.restart({ from: 'blank' }); a.ses.track(); await advance(10);
    const MB = 'y'.repeat(1.2 * 1024 * 1024);
    for (let i = 0; i < 3; i++) { edit(a, { name: i + MB }); await advance(100); }
    await advance(200);
    ok(a.ses.journalStatus().text === 'Save soon: many unsaved changes', 'over 80 % of the 4 MB: “Save soon: many unsaved changes”', a.ses.journalStatus().text);
    edit(a, { name: '3' + MB }); await advance(100);
    edit(a, { name: '4' + MB }); await advance(100);
    ok(a.ses.journalStatus().text === 'Too many unsaved changes to keep: Save to library' && a.ses.journalUnkept() && a.state.name.charAt(0) === '4', 'at the cap: journaling stops, the work stays on screen, the leave question is on, Save asked', a.ses.journalStatus().text);
    ok(a.ses.journal().steps.length <= 4, 'and no step past the cap is recorded', a.ses.journal().steps.length);
  }

  // ---- the hub down mid-edit, then back: 5 s, 15 s, 60 s, “Kept again”; nothing in the browser
  {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    down = true;
    await edits(a, 1);
    await advance(2100);
    ok(a.ses.journalStatus().warn && /can’t be reached — keep this page open/.test(a.ses.journalStatus().text), 'a failed write says the hub can’t be reached', a.ses.journalStatus().text);
    const tries = [];
    const real = global.fetch;
    global.fetch = async (u, o) => { if (/journal\/put/.test(u)) tries.push(NOW); return real(u, o); };
    await advance(5000); await advance(15000); await advance(60000); await advance(60000);
    const gaps = tries.slice(1).map((t, i) => t - tries[i]);
    ok(tries.length === 4 && gaps[0] === 15000 && gaps[1] === 60000 && gaps[2] === 60000, 'retries after 5 s, 15 s, then every 60 s', JSON.stringify(gaps) + ' ' + tries.length);
    down = false;
    await advance(60000);
    global.fetch = real;
    ok(a.ses.journalStatus().text === 'Kept again' && a.said.indexOf('Kept again') >= 0 && body('Sectional').steps.length === 1, 'back: “Kept again”', a.ses.journalStatus().text);
    ok(!writes.length, 'nothing was written to localStorage or sessionStorage', writes.join());
    // a new step while failing tries at once
    down = true; await edits(a, 1, () => ({ size: 501 })); await advance(2100);
    down = false; const n = puts().length; await edits(a, 1, () => ({ size: 502 })); await advance(100);
    ok(puts().length > n, 'a new step while failing retries at once');
  }

  // ---- a 413 or 403 refusal: stops retrying, says why
  for (const st of [413, 403]) {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    fh.journalRefuse = { status: st, error: 'the account is full' };
    await edits(a, 1); await advance(2100);
    const n = puts().length;
    await advance(200000);
    ok(puts().length === n && /Unsaved changes not kept: the account is full/.test(a.ses.journalStatus().text), st + ': no retry, and the reason said', a.ses.journalStatus().text);
  }

  // ---- an explicit save: cleared in the same request; the next step starts on the new anchor
  {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    await edits(a, 2); await quiet();
    const rev0 = body('Sectional').anchor.rev;
    ok(await a.ses.saveDraft({ name: 'Sectional', doc: await a.ses.doc(true) }), 'Save to library');
    const saveUrl = fh.calls.filter((u) => /design\/save/.test(u)).pop();
    ok(/rev=\d+/.test(saveUrl) && !body('Sectional') && slot('Sectional').jrev > 0, 'the save names its rev, and the hub ended the journal in the same request', saveUrl);
    await edits(a, 1, () => ({ color: 'after' })); await quiet();
    ok(body('Sectional').steps.length === 1 && body('Sectional').anchor.rev > rev0, 'the next step starts a new journal on the new anchor', JSON.stringify(body('Sectional').anchor));
    // a save made elsewhere since: the rev check refuses, and the file stands
    seed('Sectional', doc('olive'));
    ok(!(await a.ses.saveDraft({ name: 'Sectional', doc: await a.ses.doc(true) })) && /saved elsewhere since you opened it/.test(a.state.status) && fh.drafts.get('tint').get('Sectional').color === 'olive', 'a save over a save made elsewhere is refused by its rev', a.state.status);
    // the unsaved new design saved: its slot ends with the save (unsaved=1)
    const b = await boot('');
    b.ses.restart({ from: 'blank' }); b.ses.track(); await advance(10);
    await edits(b, 2); await quiet();
    ok(body('').steps.length === 2, 'the unsaved design journals');
    edit(b, { name: 'Fresh' }); await advance(100);
    ok(await b.ses.saveDraft({ name: 'Fresh', doc: await b.ses.doc(true) }) && /unsaved=1/.test(fh.calls.filter((u) => /design\/save/.test(u)).pop()) && !body(''), 'saving it makes an entry and ends the unsaved slot in the same request');
    await edits(b, 1); await quiet();
    ok(body('Fresh') && body('Fresh').steps.length === 1 && !body(''), 'its next step journals under the entry');
  }

  // ---- ?unsaved=1: the slot's steps offered back, and the start screen's Carry on
  {
    fresh();
    const a = await boot('');
    a.ses.restart({ from: 'template:sun' }); a.ses.track(); await advance(10);
    await edits(a, 3, (i) => ({ color: 'u' + i }));
    await quiet();
    const b = await boot('?unsaved=1', {}, ['restore']);
    ok(b.offers.length === 1 && /your new design .*3 changes/.test(b.offers[0].body) && b.state.color === 'u2' && b.ses.undoStack.length === 3, '?unsaved=1 offers the unsaved design back, and restores it with its undo stack', b.state.color + ' | ' + (b.offers[0] && b.offers[0].body));
    const c = await boot('');
    ok(c.ses.unsavedSlot() && /Carry on with your unsaved new design \(3 steps, Sun, \d\d:\d\d\)/.test(c.ses.carryLabel('Sun')), 'the start screen: “Carry on with your unsaved new design (3 steps, Sun, …)”', c.ses.carryLabel('Sun'));
    ok(await c.ses.carryOn(false) && c.state.color === 'u2', 'Carry on restores it');
  }

  // ---- v1.9.7 (owner 2026-11-27): Not now on ?unsaved=1 opens nothing and changes nothing; the
  // start screen stays, and the steps are still there to carry on with (it used to open the start
  // they came from, and the first edit there replaced the steps just declined)
  {
    fresh();
    const a = await boot('');
    a.ses.restart({ from: 'template:sun' }); a.ses.track(); await advance(10);
    await edits(a, 3, (i) => ({ color: 'u' + i }));
    await quiet();
    const before = JSON.stringify(body(''));
    const b = await boot('?unsaved=1', {}, ['no']);
    await quiet();
    ok(b.offers.length === 1 && b.state.color !== 'u2', 'Not now: the steps are not put back', b.state.color);
    ok(!b.ses.journal(), 'and no editing session starts, so no edit can replace the declined steps', JSON.stringify(b.ses.journal() && b.ses.journal().anchor && b.ses.journal().anchor.from));
    ok(JSON.stringify(body('')) === before && body('').steps.length === 3, 'and the unsaved slot is exactly as it was', body('') && body('').steps.length);
    const c = await boot('');
    ok(c.ses.unsavedSlot() && /3 steps/.test(c.ses.carryLabel('Sun')) && await c.ses.carryOn(false) && c.state.color === 'u2', 'the start screen still offers Carry on, and it restores all three', c.state.color);
  }

  // ---- never: Rebake all, a shared link, the runner, off the hub
  {
    for (const [what, search, prep] of [['Rebake all', '?rebake=1', null], ['the migration runner', '', () => { global.GorbRunner = () => {}; }], ['off the hub', '', () => { location.pathname = '/v1.2.3/'; }]]) {
      fresh();
      seed('Sectional', doc('teal'));
      if (prep) prep();
      const a = await boot(search);
      a.ses.restart({ from: 'blank' }); a.ses.track();
      await edits(a, 3); await quiet();
      ok(!fh.calls.some((u) => /library\/journal/.test(u)) && a.ses.journalStatus() === null, 'nothing is journaled during ' + what, fh.calls.filter((u) => /journal/.test(u)).join());
      delete global.GorbRunner;
    }
    fresh();
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true };
    location.pathname = '/v1.2.3/';
    fh = fakeHub();
    const webFetch = async (url, o) => fh.fetch(String(url).replace('/studio-api/', '/api/'), o);
    global.fetch = webFetch;
    location.search = '?shared=' + 'A'.repeat(22) + '&download=1';
    const s = mk(); s.ses.track(); await s.ses.boot();
    s.ses.restart({ from: 'blank' }); s.ses.track(); await edits(s, 2); await quiet();
    ok(!fh.calls.some((u) => /journal/.test(u)) && s.ses.journalStatus() === null, 'nothing is journaled for a shared link’s bake-and-download');
    // a site whose GorbHost does not say journal: “Save to keep your work”, and no journal door asked
    location.search = '';
    const w = mk(); w.ses.track(); await w.ses.boot();
    w.ses.restart({ from: 'blank' }); w.ses.track(); await edits(w, 2); await quiet();
    ok(w.ses.journalStatus() && w.ses.journalStatus().text === 'Save to keep your work' && !fh.calls.some((u) => /journal/.test(u)), 'a host with no journal store says “Save to keep your work” and asks no journal door', JSON.stringify(w.ses.journalStatus()));
    // the same site once its GorbHost says journal: the same doors under /studio-api
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true, journal: true };
    const seen = [];
    global.fetch = async (url, o) => { seen.push(String(url)); return webFetch(url, o); };
    const w2 = mk(); w2.ses.track(); await w2.ses.boot();
    w2.ses.restart({ from: 'blank' }); w2.ses.track(); await advance(10); await edits(w2, 2); await quiet();
    ok(seen.some((u) => /^\/studio-api\/library\/journal\/put\?app=tint&jrev=0$/.test(u)) && !seen.some((u) => /journal\/put/.test(u) && /upload/.test(u)), 'a site that says journal gets the journal under /studio-api', seen.filter((u) => /journal/.test(u)).join(' '));
    ok(body('') && !('upload' in body('')), 'and no art bytes ride in a site’s journal');
    // the site's stale-editor refusal on a journal write: journaling stops, no reload behind the owner's back
    fh.journalRefuse = { status: 409, error: 'this editor is out of date', extra: { updated: { version: 'v9.9.9' } } };
    await edits(w2, 1); await quiet();
    ok(/This editor was updated/.test(w2.ses.journalStatus().text) && !replaced.length, 'a stale-editor refusal stops journaling and reloads nothing', w2.ses.journalStatus().text + ' ' + replaced.join());
    global.GorbHost = undefined; global.fetch = async (url, o) => { if (down) throw new TypeError('Failed to fetch'); return fh.fetch(url, o); };
  }

  // ---- the Versions panel on a site (orb-os-net v1.9.5): offered when GorbHost says versions
  {
    fresh(); fh = fakeHub({ site: true });
    location.pathname = '/v1.2.3/';
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true, journal: true };
    const v0 = await boot('');
    ok(v0.ses.versionsHere() === false, 'a site page whose GorbHost does not say versions keeps none here');
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true, journal: true, versions: true };
    const v1 = await boot('');
    ok(v1.ses.versionsHere() === true && OrbTheme.hostInfo().versions === true, 'a site page whose GorbHost says versions has the Versions panel');
    global.GorbHost = { kind: 'web', api: '/studio-api', versions: 'yes' };
    ok(OrbTheme.hostInfo().versions === false, 'a versions flag that is not a boolean is no flag');
    global.GorbHost = undefined; location.pathname = ON_HUB;
    ok(OrbTheme.hostInfo().versions === true, 'the hub always has its versions');
    global.fetch = async (url, o) => { if (down) throw new TypeError('Failed to fetch'); return fh.fetch(url, o); };
  }

  // ---- the site: a journal names only art the owner's library holds (ruling 42); the kit uploads none
  {
    const site = () => {
      fresh(); fh = fakeHub({ site: true });
      global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true, journal: true };
      location.pathname = '/v1.2.3/';
      const seen = [];
      global.fetch = async (url, op) => { seen.push((op && op.method || 'GET') + ' ' + String(url)); if (down) throw new TypeError('Failed to fetch'); return fh.fetch(String(url).replace('/studio-api/', '/api/'), op); };
      return seen;
    };
    const crypto = require('crypto');
    const hashOf = (u) => crypto.createHash('sha256').update(Buffer.from(u.slice(u.indexOf(',') + 1), 'base64')).digest('hex');
    const hold = (u) => fh.assets.set(hashOf(u), { prefix: u.slice(0, u.indexOf(',')), bytes: new Uint8Array(Buffer.from(u.slice(u.indexOf(',') + 1), 'base64')), name: 'p.png' });
    const NOT_HELD = 'This design uses a picture or sound that isn’t in your library. Add it on the Assets page, then save.';
    const lists = (seen) => seen.filter((u) => u === 'GET /studio-api/assets').length;
    const sitePuts = (seen) => seen.filter((u) => /^POST \/studio-api\/library\/journal\/put/.test(u)).length;
    const uploads = (seen) => seen.filter((u) => /^POST \/studio-api\/assets?(\?|$)/.test(u)).length;
    // the fake keeps the site's doors: no upload, the listing with no query
    {
      site();
      const up = await fh.fetch('/api/asset', { method: 'POST', body: JSON.stringify({ name: 'p.png', data: PIC }) });
      const q = await fh.fetch('/api/assets?app=tint');
      ok(up.status === 405 && fh.assets.size === 0 && q.status === 400, 'the fake site has no art upload door (405) and lists the library with no query', up.status + ' ' + q.status);
    }
    // a picture the library holds: named by hash, the listing read once a session, nothing uploaded
    let seen = site();
    hold(PIC);
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    ok(a.state.color === 'teal' && a.ses.journal() && a.ses.journal().name === 'Sectional', 'site: the entry opens with its journal anchored');
    await edits(a, 1, () => ({ pic: PIC })); await quiet();
    ok(body('Sectional') && body('Sectional').steps.length === 1 && body('Sectional').art[hashOf(PIC)] && !('upload' in body('Sectional')) && !uploads(seen),
      'site: a picture the library holds is named by its hash in the journal, and no art bytes go anywhere', seen.filter((u) => /asset|journal\/put/.test(u)).join(' '));
    await edits(a, 2, (i) => ({ size: 9 + i })); await quiet();
    ok(body('Sectional').steps.length === 3 && lists(seen) === 1, 'site: the library’s listing is read once a session, not on every write', lists(seen) + ' listings');
    // the reload: the art comes back by hash from the library
    const b = await boot('?entry=Sectional', {}, ['restore']);
    ok(b.state.pic === PIC && b.state.size === 10, 'site: Restore brings the picture back from the library by its hash', String(b.state.pic).slice(0, 40));
    // a design with no art never reads the listing
    seen = site();
    seed('Sectional', doc('teal'));
    const c = await boot('?entry=Sectional');
    await edits(c, 2); await quiet();
    ok(body('Sectional') && body('Sectional').steps.length === 2 && !lists(seen), 'site: a design with no art is journaled without reading the listing');
    // a picture the library does not hold: no journal names it, nothing is uploaded, and it says what to do
    seen = site();
    seed('Sectional', doc('teal'));
    const d = await boot('?entry=Sectional');
    await edits(d, 1, () => ({ pic: PIC })); await quiet();
    ok(!sitePuts(seen) && !uploads(seen) && !body('Sectional') && d.ses.journalStatus().text === NOT_HELD && d.ses.journalUnkept(),
      'site: a picture not in the library stops the journal before a write: “Add it on the Assets page, then save”, nothing uploaded, the leave question on', d.ses.journalStatus().text + ' ' + seen.filter((u) => /asset|journal\/put/.test(u)).join(' '));
    const n = seen.length; await edits(d, 2); await quiet();
    ok(!seen.slice(n).some((u) => /journal\/put|asset/.test(u)) && d.ses.journalStatus().text === NOT_HELD, 'site: and it stops trying', seen.slice(n).join(' '));
    // the listing gone stale one way: removed from the library since it was read, the site refuses 400 missing-art
    seen = site();
    hold(PIC);
    seed('Sectional', doc('teal'));
    const e = await boot('?entry=Sectional');
    await edits(e, 1, () => ({ pic: PIC })); await quiet();
    fh.assets.clear();
    await edits(e, 1, () => ({ size: 33 })); await quiet();
    ok(sitePuts(seen) === 2 && lists(seen) === 2 && body('Sectional').steps.length === 1 && e.ses.journalStatus().text === NOT_HELD && e.ses.journalUnkept(),
      'site: a missing-art refusal reads the listing again, and a picture gone from the library stops the journal in the same words', sitePuts(seen) + ' puts, ' + lists(seen) + ' listings: ' + e.ses.journalStatus().text);
    // and the other way: added on the Assets page (another tab) since it was read: checked again before it is called missing
    seen = site();
    hold(PIC2);
    seed('Sectional', doc('teal'));
    const g = await boot('?entry=Sectional');
    await edits(g, 1, () => ({ pic: PIC2 })); await quiet();
    hold(PIC);
    await edits(g, 1, () => ({ pic: PIC })); await quiet();
    ok(body('Sectional').steps.length === 2 && lists(seen) === 2 && !uploads(seen) && g.ses.journalStatus().text !== NOT_HELD,
      'site: a picture added to the library after the listing was read is found by reading it again, and journaled', lists(seen) + ' listings, ' + g.ses.journalStatus().text);
    // the listing out of reach (no network): the work stays on screen and the write is tried again
    seen = site();
    hold(PIC);
    seed('Sectional', doc('teal'));
    const k = await boot('?entry=Sectional');
    down = true;
    await edits(k, 1, () => ({ pic: PIC })); await advance(3000);
    ok(lists(seen) === 1 && !sitePuts(seen) && /can’t be reached/.test(k.ses.journalStatus().text) && k.ses.journalUnkept(), 'site: the listing unreachable is the store down: said, and kept trying', k.ses.journalStatus().text);
    down = false; await quiet();
    ok(body('Sectional') && body('Sectional').steps.length === 1 && lists(seen) === 2, 'site: and once it answers, the journal is kept', lists(seen) + ' listings');
    // the unsaved design's starting document counts too: a ref only in its anchorDoc is checked
    seen = site();
    const s0 = await boot('');
    s0.ses.restart({ from: 'blank' }); s0.ses.track(); await advance(10);
    await edits(s0, 2); await quiet();
    ok(body('') && body('').steps.length === 2 && body('').anchorDoc, 'site: the unsaved design is journaled with its starting document');
    body('').anchorDoc.pic = 'orb-asset:' + hashOf(PIC2);   // a start that names a picture the library does not hold
    const before = sitePuts(seen);
    const s1 = await boot('?unsaved=1', {}, ['restore']);
    await edits(s1, 1, () => ({ size: 44 })); await quiet();
    ok(s1.state.size === 44 && sitePuts(seen) === before && s1.ses.journalStatus().text === NOT_HELD && body('').steps.length === 2,
      'site: a picture named only by the unsaved design’s starting document is checked too: no write, the same words', sitePuts(seen) - before + ' puts: ' + (s1.ses.journalStatus() || {}).text);
    // orb-os-net v1.9.5: the address names what a reload reopens on the site too, as the site
    // launches an editor: ?unsaved=1 for the unsaved design, ?theme=<design id> once it is saved
    seen = site();
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true, journal: true };
    const w0 = await boot('?back=x');
    w0.ses.restart({ from: 'blank' }); w0.ses.track(); await advance(10);
    await edits(w0, 1); await quiet();
    ok(/[?&]unsaved=1/.test(addresses[addresses.length - 1] || '') && /back=x/.test(addresses[addresses.length - 1] || ''), 'site: the unsaved design\u2019s address says ?unsaved=1, the rest of the query kept', addresses.join());
    ok(await w0.ses.saveDraft({ name: 'Fresh', doc: await w0.ses.doc(true) }), 'site: Save makes it a design');
    await edits(w0, 1, () => ({ size: 77 })); await quiet();
    const wid = (w0.ses.opened || {}).id || '';
    ok(wid.length === 22 && new RegExp('[?&]theme=' + wid).test(addresses[addresses.length - 1] || '') && !/unsaved=1/.test(addresses[addresses.length - 1] || ''), 'site: once saved, the address opens it by its design id, as the site launches it', addresses.join());
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true };
    addresses.length = 0;
    const w1 = await boot('');
    w1.ses.restart({ from: 'blank' }); w1.ses.track(); await advance(10);
    await edits(w1, 1); await quiet();
    ok(!addresses.length, 'site: a page that keeps no journal leaves its address alone', addresses.join());
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true, journal: true };
    // orb-os-net v1.9.5: a template of the editor release itself carries a picture. The site counts
    // it as held by everyone (its listing's `held`), so the unsaved design started from it is
    // journaled, and a reload brings the picture back through the asset door, by its hash
    seen = site();
    fh.held.set(hashOf(PIC2), { prefix: PIC2.slice(0, PIC2.indexOf(',')), bytes: new Uint8Array(Buffer.from(PIC2.slice(PIC2.indexOf(',') + 1), 'base64')) });
    const t0 = await boot('');
    edit(t0, { pic: PIC2 });   // the template's own picture, on screen before the journal starts
    t0.ses.restart({ from: 'template:plate' }); t0.ses.track(); await advance(10);
    await edits(t0, 2, (i) => ({ size: 60 + i })); await quiet();
    ok(body('') && body('').steps.length === 2 && body('').art[hashOf(PIC2)] && body('').anchor.from === 'template:plate' && !uploads(seen) && t0.ses.journalStatus().text !== NOT_HELD,
      'site: a design started from a template with a picture the release carries is journaled (the listing says it is held), nothing uploaded', (t0.ses.journalStatus() || {}).text);
    const t1 = await boot('?unsaved=1', {}, ['restore']);
    ok(t1.state.pic === PIC2 && t1.state.size === 61, 'site: and Restore brings the template\u2019s picture back from the site by its hash', String(t1.state.pic).slice(0, 40) + ' ' + t1.state.size);
    fh.held.clear();
    // the site's 413 cap counts the whole body, base and the unsaved design's anchorDoc included
    seen = site();
    const f = await boot('');
    edit(f, { name: 'B'.repeat(1.5 * 1024 * 1024) });   // a big start: base and anchorDoc both carry it
    f.ses.restart({ from: 'blank' }); f.ses.track(); await advance(10);
    for (let i = 0; i < 3; i++) { edit(f, { name: i + 'C'.repeat(1.3 * 1024 * 1024) }); await advance(100); }
    await quiet();
    ok(f.ses.journal().patch < 4 << 20 && /Unsaved changes not kept: that journal holds more than the 4 MB/.test(f.ses.journalStatus().text) && f.ses.journalUnkept(),
      'site: a body over the site’s cap (patches under 4 MB, base and anchorDoc over it) is refused 413: stopped and said', f.ses.journalStatus().text + ' patch ' + f.ses.journal().patch);
    global.GorbHost = undefined; location.pathname = ON_HUB;
    global.fetch = async (url, o) => { if (down) throw new TypeError('Failed to fetch'); return fh.fetch(url, o); };
  }

  // ---- the library listing marks an entry with a journal
  {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional');
    await edits(a, 2); await quiet();
    await a.ses.libraryRefresh();
    const e = a.ses.libraryEntry('Sectional');
    ok(e && e.journal && e.journal.steps === 2 && a.ses.library().length === 1, 'an entry with a journal is listed as it was, with its step count beside it', JSON.stringify(e && e.journal));
  }

  // ---- Y1b: named versions and the journal (clock-yes-items-design §2). Only an explicit save
  // makes a version, the journal never does; Save this version is an explicit save that clears the
  // journal; opening a version is one step of its own, undoable, journaled, and writes no version;
  // after a reload the journal brings the opened version back as its step.
  {
    fresh();
    seed('Sectional', doc('teal'));
    const a = await boot('?entry=Sectional', { burstMs: () => 600 });
    const vlist = () => (fh.versions.get('tint') && fh.versions.get('tint').get('Sectional') || { list: [] }).list;
    // each edit its own step under the 600 ms burst: the last one's window still open at the open
    const slow = async (n, f) => { for (let i = 0; i < n; i++) { edit(a, f(i)); await advance(i < n - 1 ? 700 : 80); } };
    const vcalls = () => fh.calls.filter((u) => /\/library\/version\/(save|put|label|delete)/.test(u)).length;
    await slow(2, (i) => ({ size: 100 + i })); await quiet();
    ok(body('Sectional') && body('Sectional').steps.length === 2 && !vlist().length && !vcalls(), 'two journaled edits make no version', vlist().length);
    ok(await a.ses.saveVersion({ name: 'Sectional', doc: await a.ses.doc(true) }, 'Before the lume'), 'Save this version saves', a.state.status);
    await quiet();
    ok(vlist().length === 1 && vlist()[0].label === 'Before the lume' && vlist()[0].pinned && vlist()[0].doc.size === 101,
      'Save this version keeps what is on screen as a named, pinned version', JSON.stringify(vlist().map((v) => [v.n, v.label, v.pinned])));
    ok(!body('Sectional') && fh.drafts.get('tint').get('Sectional').size === 101, 'and is an explicit save: the entry is saved and its journal cleared', JSON.stringify(body('Sectional') && body('Sectional').steps.length));
    await slow(3, (i) => ({ size: 200 + i }));
    await a.ses.journalFlush(); await advance(10);
    const steps0 = 3,  // the three edits since the save, the last still settling when the version opens
       undo0 = a.ses.undoStack.length, before = JSON.stringify(vlist()), calls0 = vcalls();
    ok(vlist().length === 1, 'three more edits, still one version', vlist().length);
    // opened inside the burst window of the last edit: still a step of its own
    const vs = await a.ses.versions('Sectional');
    ok(await a.ses.openVersion('Sectional', vs.versions[0]), 'a version opens', a.state.status);
    a.ses.track(); await quiet();
    ok(a.state.size === 101 && OrbStudio.words.keyOf(a.state.status) === 'session.opened-label-undo-goes-back', 'what is on screen is the version', a.state.size + ' ' + a.state.status);
    ok(a.ses.undoStack.length === undo0 + 1, 'opening a version is one undo step of its own', (a.ses.undoStack.length - undo0) + ' steps');
    ok(a.ses.journal().steps.length === steps0 + 1 && body('Sectional').steps.length === steps0 + 1, 'and one journal step, written', (a.ses.journal().steps.length - steps0) + ' steps');
    ok(JSON.stringify(vlist()) === before && vcalls() === calls0, 'opening never writes the version, nor any other', vcalls() - calls0);
    a.ses.undo(); a.ses.track(); await quiet();
    ok(a.state.size === 202 && a.ses.journal().steps.length === steps0, 'Undo puts back what was there before the open, journaled too', a.state.size + ' / ' + a.ses.journal().steps.length);
    a.ses.redo(); a.ses.track(); await quiet();
    const kept = a.ses.journal().steps.length;
    // a reload: the journal offers the steps, the open among them, and Restore brings it back
    const b = await boot('?entry=Sectional', {}, ['restore']);
    ok(b.state.size === 101 && kept === steps0 + 1 && body('Sectional').steps.length === kept, 'after a reload, Restore brings the opened version back as the journal\'s last step', b.state.size + ' / ' + kept + ' / ' + body('Sectional').steps.length);
    ok(JSON.stringify(vlist()) === before, 'and the reload wrote no version');
    // a plain save makes an unnamed version; the same design saved again makes none
    await b.ses.saveDraft({ name: 'Sectional', doc: await b.ses.doc(true) });
    ok(vlist().length === 1, 'a save of the design the newest version holds keeps no second copy of it', vlist().length);
    edit(b, { size: 300 }); await advance(80);
    await b.ses.saveDraft({ name: 'Sectional', doc: await b.ses.doc(true) });
    await b.ses.saveDraft({ name: 'Sectional', doc: await b.ses.doc(true) });
    ok(vlist().length === 2 && !vlist()[0].pinned && vlist()[0].by === 'save', 'an explicit save keeps one unnamed version, and the same design again none', JSON.stringify(vlist().map((v) => [v.n, v.by])));
  }

  ok(!writes.length, 'over the whole suite, the journal never touched localStorage or sessionStorage', writes.join());
  console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw: ' + (e && e.stack)); process.exit(1); });
