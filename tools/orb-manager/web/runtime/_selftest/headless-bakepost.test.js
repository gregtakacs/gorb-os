#!/usr/bin/env node
// v191 BF9 (owner ruling Q5): every explicit save on a site bakes the design in the background
// and posts the bake to POST /studio-api/theme/bake?app=&design=&version=&sha256=[&kind=credited],
// body the .orbtheme bytes. The journal's autosave steps never post; a hub (Orb Manager's own
// /editor/hub/ page included) never posts; a shared design posts its credited bake too; a failed
// post costs one save-status line, leaves the save green, and is tried again at the next save.
//
//   node headless-bakepost.test.js
'use strict';
const path = require('path');
const crypto = require('crypto');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
setTimeout(() => { console.log('FAIL timed out (' + checked + ' checks run)'); process.exit(1); }, 30000);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const settle = async (n) => { for (let i = 0; i < (n || 8); i++) await sleep(0); };
const shaHex = (b) => crypto.createHash('sha256').update(Buffer.from(b)).digest('hex');

// the window the runtime runs in (the same stubs headless-gorbhost.test.js stands on)
const store = new Map();
global.window = globalThis;
global.localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
global.location = { origin: 'http://site', search: '', pathname: '/' };
global.parent = { postMessage: () => {} };
global.addEventListener = () => {}; global.removeEventListener = () => {};
let calls = [], fetchHandler = () => { throw new Error('no fetch handler'); };
global.fetch = async (url, o) => { calls.push([(o && o.method) || 'GET', String(url), o]); return fetchHandler(url, o); };

require(path.join(__dirname, '..', 'ui@1', 'words.js'));
require(path.join(__dirname, '..', 'studio@1', 'words.en.js'));
require(path.join(__dirname, '..', 'theme@1', 'send.js'));
require(path.join(__dirname, '..', 'theme@1', 'session.js'));

const LINE = "couldn\u2019t prepare the quick send; Send still works";
const doc = (color, extra) => Object.assign({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.9.1', color, size: 5, name: 'One' }, extra || {});
// an app that can bake: every bake hands out its own bytes and records the name it baked under
const mk = (extra) => {
  const app = { state: { color: 'red', size: 10, name: '', status: '' }, applied: [], downloads: [], baked: [], bakes: 0 };
  app.set = (p) => Object.assign(app.state, p);
  app.ses = OrbTheme.session(Object.assign({
    slug: 'tint', keys: () => ['color', 'size', 'name'], state: () => app.state, set: app.set, ready: () => true,
    say: (t) => { app.state.status = t; }, restore: (snap, text) => app.set(Object.assign({}, snap, { status: text })),
    burstMs: () => -1, schema: () => 1, migrate: () => ({}),
    content: async () => ({ color: app.state.color, size: app.state.size, name: app.state.name }),
    apply: (o, from) => { if (!o.color) return 'that design has no tint in it'; app.applied.push(from); app.set({ color: o.color, size: o.size, name: o.name || '' }); return null; },
    download: (blob, name) => app.downloads.push({ blob, name }),
    bake: async () => { app.bakes++; const nm = app.ses.bakeName('One'), b = new Uint8Array([0x54, 0x52, 0x4f, 0x47, 3, 0, app.bakes, ...Buffer.from(nm).slice(0, 12)]); app.baked.push(nm); return b; },
  }, extra || {}));
  return app;
};
// the site's fake: a library of one entry, its design, saves answered with the design id and a
// fresh rev, and BF9's bake door, which records what it was posted and answers as st.bakeStatus says.
const site = (cfg) => {
  const st = { rev: 0, bake: [], bakeStatus: cfg.bakeStatus || 0, shared: cfg.shared ? { name: cfg.shared } : null };
  const res = (status, body) => ({ ok: status < 300, status, json: async () => JSON.parse(JSON.stringify(body)), text: async () => JSON.stringify(body), arrayBuffer: async () => new TextEncoder().encode(JSON.stringify(body)).buffer });
  st.fetch = async (url, o) => {
    const u = new URL(String(url), 'http://site'), q = Object.fromEntries(u.searchParams);
    if (u.pathname === '/studio-api/library/entries') return res(200, { ok: true, data: [{ name: 'One', state: 'draft', at: 1, design: 'D1' }] });
    if (u.pathname === '/studio-api/library/design') return st.shared ? res(200, doc('teal', { shared: st.shared })) : res(200, doc('teal'));
    if (u.pathname === '/studio-api/library/journal') return q.head === '1' ? res(200, { ok: true, data: { jrev: 0, steps: 0 } }) : res(400, { ok: false, error: 'no slot' });
    if (u.pathname === '/studio-api/library/journal/put') { st.jput = (st.jput || 0) + 1; return res(200, { ok: true, data: { jrev: st.jput } }); }
    if (u.pathname === '/studio-api/design/save') {
      let d = null; try { d = JSON.parse(o.body); } catch (e) { return res(400, { ok: false, error: 'that is not a design document' }); }
      return res(200, { ok: true, data: { name: q.name, design: 'D1', rev: ++st.rev, docHash: shaHex(JSON.stringify(d)) } });
    }
    if (u.pathname === '/studio-api/theme/bake' && o && o.method === 'POST') {
      st.bake.push({ q, bytes: o.body });
      if (st.bakeStatus) return res(st.bakeStatus, { ok: false, error: 'the site would not take it' });
      return res(200, { ok: true, data: { ok: true } });
    }
    return res(404, { ok: false, error: 'no route ' + u.pathname });
  };
  return st;
};
const WEB = { kind: 'web', api: '/studio-api', designIds: true, journal: true };
const start = async (cfg) => {
  global.GorbHost = cfg.hub === false ? undefined : WEB;
  location.pathname = cfg.pathname || '/'; location.search = ''; store.clear(); calls = [];
  const st = site(cfg), a = mk();
  fetchHandler = (url, o) => st.fetch(url, o);
  await a.ses.boot();
  if (!cfg.noOpen && await a.ses.openEntry('One') === false) throw new Error('openEntry failed: ' + a.state.status);
  return { a, st };
};

(async () => {
  // ---- 1. an explicit save on the site posts the own bake, keyed by app, design, version, sha256
  {
    const { a, st } = await start({});
    ok(await a.ses.saveDraft({ name: 'One', doc: doc('teal') }) === true, 'the save itself says it saved');
    await settle();
    ok(st.bake.length === 1, 'the save posted one bake', String(st.bake.length));
    const q = st.bake[0] && st.bake[0].q;
    ok(q && q.app === 'tint' && q.design === 'D1', 'the query names the app and the design', JSON.stringify(q));
    ok(q && q.version === '1' && !q.kind, 'the version is the save\u2019s rev and the own bake carries no kind', q && (q.version + ' ' + q.kind));
    ok(q && /^[0-9a-f]{64}$/.test(q.sha256 || '') && q.sha256 === shaHex(st.bake[0].bytes), 'the sha256 is the hex of the posted bytes', q && q.sha256);
    ok(st.bake[0] && String.fromCharCode(...st.bake[0].bytes.slice(0, 4)) === 'TROG', 'the body is the .orbtheme bytes, TROG magic and all', st.bake[0] && (Object.prototype.toString.call(st.bake[0].bytes) + ' ' + st.bake[0].bytes.length));
    ok(a.baked.join() === 'One', 'baked under the design\u2019s own name', a.baked.join());
    await a.ses.saveDraft({ name: 'One', doc: doc('plum') });
    await settle();
    ok(st.bake.length === 2 && st.bake[1].q.version === '2', 'the next save posts again at the next rev', JSON.stringify(st.bake[1] && st.bake[1].q));
  }

  // ---- 2. a journal step is not a save: it journals and posts no bake
  {
    const { a, st } = await start({});
    a.set({ size: 20 }); a.ses.track(); await sleep(140);
    a.set({ size: 30 }); a.ses.track(); await sleep(140);
    await a.ses.journalFlush();
    await settle();
    ok(st.jput > 0, 'the step did reach the journal', String(st.jput));
    ok(st.bake.length === 0, 'and no bake was posted for it', JSON.stringify(st.bake.map((b) => b.q)));
    await a.ses.saveDraft({ name: 'One', doc: doc('teal') });
    await settle();
    ok(st.bake.length === 1, 'the save that follows posts a bake of its own', String(st.bake.length));
  }

  // ---- 3. the credited bake rides only with a shared name
  {
    const { a, st } = await start({ shared: 'One by @Ada' });
    await a.ses.saveDraft({ name: 'One', doc: doc('teal') });
    await settle();
    const own = st.bake.filter((b) => !b.q.kind), cr = st.bake.filter((b) => b.q.kind === 'credited');
    ok(own.length === 1 && cr.length === 1, 'a shared design posts an own bake and a credited one', JSON.stringify(st.bake.map((b) => b.q.kind || 'own')));
    ok(a.baked.join() === 'One by @Ada,One' || a.baked.join() === 'One,One by @Ada', 'baked under both names', a.baked.join());
    ok(cr.length && cr[0].q.app === 'tint' && cr[0].q.design === 'D1' && own.length && cr[0].q.version === own[0].q.version, 'the credited bake carries the same app, design and version', cr.length && JSON.stringify(cr[0].q));
    ok(cr.length && own.length && cr[0].q.sha256 !== own[0].q.sha256, 'and it is a different bake, named for the credit');
  }
  {
    const { a, st } = await start({});
    await a.ses.saveDraft({ name: 'One', doc: doc('teal') });
    await settle();
    ok(st.bake.length === 1 && !st.bake[0].q.kind, 'an unshared design posts only the own bake', JSON.stringify(st.bake.map((b) => b.q.kind)));
  }

  // ---- 4. a refused post: the save stands, the one line shows, and the next save tries once more
  {
    const { a, st } = await start({ bakeStatus: 403 });
    ok(await a.ses.saveDraft({ name: 'One', doc: doc('teal') }) === true, 'a refused bake post does not unsave the save');
    await settle();
    ok(st.bake.length === 1, 'the door was asked once', String(st.bake.length));
    ok(a.state.status === LINE, 'the one line shows where the save line was', a.state.status);
    ok(a.ses.bakeOwed().join() === 'D1', 'the design is owed until a post lands', a.ses.bakeOwed().join());
    await a.ses.saveDraft({ name: 'One', doc: doc('plum') });   // still refused
    await settle();
    ok(st.bake.length === 2 && a.state.status === LINE, 'the next save tried it again, and said the line again', String(st.bake.length) + ' ' + a.state.status);
    st.bakeStatus = 0;                                           // the door opens
    await a.ses.saveDraft({ name: 'One', doc: doc('teal') });
    await settle();
    ok(st.bake.length === 3 && a.ses.bakeOwed().length === 0, 'a save that posts clears the debt', String(st.bake.length) + ' owed=' + a.ses.bakeOwed().join());
    ok(/saved/i.test(a.state.status), 'and the save line stands again', a.state.status);
  }

  // ---- 5. Orb Manager\u2019s local hub page: saves as always, and nothing is posted to any bake door
  {
    const { a } = await start({ hub: false, pathname: '/editor/hub/tint/', noOpen: true });
    const hub = require(path.join(__dirname, 'fake-hub.js'))({});
    hub.drafts.set('tint', new Map([['One', doc('teal', { saved: { name: 'One', at: 1 } })]]));
    fetchHandler = (url, o) => hub.fetch(url, o);
    calls = [];
    await a.ses.boot();
    const saved = await a.ses.saveDraft({ name: 'One', doc: doc('plum') });
    await settle();
    const sv = calls.filter((c) => /design\/save/.test(c[1]));
    const bake = calls.filter((c) => /bake/.test(c[1]));
    ok(saved === true && sv.length === 1, 'the hub page still saves (nothing rotted)', JSON.stringify(sv.map((c) => c[1])));
    ok(bake.length === 0, 'and the hub sees no bake door at all', JSON.stringify(bake.map((c) => c[1])));
  }

  console.log((fails ? 'FAIL ' : 'RESULT: PASS \u2014 ') + checked + ' checks' + (fails ? ', ' + fails + ' failed' : ''));
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL crashed: ' + (e && e.stack || e)); process.exit(1); });
