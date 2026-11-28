#!/usr/bin/env node
// theme@1 GorbHost seam (orb-os-net design §6.3): the one host description the page sets
// before the editor loads. It normalises (hostInfo), rebuilds hub paths (hostUrl), and is
// byte-identical in send.js and session.js; kind "hub" (the default) changes nothing, kind
// "web" puts the hub's paths under another base and turns Send to orb into a download.
//
//   node headless-gorbhost.test.js
'use strict';
const path = require('path');
const fs = require('fs');
const { spawnSync } = require('child_process');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
setTimeout(() => { console.log('FAIL timed out (' + checked + ' checks run)'); process.exit(1); }, 20000);

// the window the runtime runs in: a storage store, an address, a parent, unload guards, a
// fetch that records every [method, url] and dispatches to the current handler, and an XHR
// whose construction is counted (a send: false post must build none).
const store = new Map();
global.window = globalThis;
global.localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
global.location = { origin: 'http://hub', search: '', pathname: '/' };
global.parent = { postMessage: () => {} };
global.addEventListener = () => {}; global.removeEventListener = () => {};
let calls = [], fetchHandler = () => { throw new Error('no fetch handler'); };
global.fetch = async (url, o) => { calls.push([(o && o.method) || 'GET', String(url)]); return fetchHandler(url, o); };
let xhr = null, xhrCount = 0;
global.XMLHttpRequest = function () {
  xhrCount++; xhr = this; this.upload = {}; this.status = 0; this.responseText = '';
  this.open = (m, u) => { this.url = u; }; this.setRequestHeader = () => {}; this.send = (b) => { this.body = b; };
  this.abort = () => { if (this.onabort) this.onabort(); };
};
const resp = (status, j) => ({ ok: status < 300, status, json: async () => j, text: async () => JSON.stringify(j), arrayBuffer: async () => new TextEncoder().encode(JSON.stringify(j)).buffer });

const fakeHub = require(path.join(__dirname, 'fake-hub.js'));
// the words lookup and the kit's words, loaded first as host@1/page.html loads them
require(require('path').join(__dirname, '..', 'ui@1', 'words.js'));
require(require('path').join(__dirname, '..', 'studio@1', 'words.en.js'));
require(path.join(__dirname, '..', 'theme@1', 'send.js'));
require(path.join(__dirname, '..', 'theme@1', 'session.js'));
const tick = async (n) => { for (let i = 0; i < (n || 4); i++) await new Promise((r) => setImmediate(r)); };

// the same made-up "tint" app headless-session.test.js drives, so a scenario here is a scenario there
const mk = () => {
  const app = { state: { color: 'red', size: 10, name: '', status: '' }, applied: [], downloads: [] };
  app.set = (p) => Object.assign(app.state, p);
  app.ses = OrbTheme.session({
    slug: 'tint', keys: () => ['color', 'size', 'name'], state: () => app.state, set: app.set, ready: () => true,
    say: (t) => { app.state.status = t; }, restore: (snap, text) => app.set(Object.assign({}, snap, { status: text })),
    burstMs: () => -1, schema: () => 1, migrate: () => ({}),
    content: async () => ({ color: app.state.color, size: app.state.size, name: app.state.name }),
    apply: (o, from) => { if (!o.color) return 'that design has no tint in it'; app.applied.push(from); app.set({ color: o.color, size: o.size, name: o.name || '' }); return null; },
    download: (blob, name) => app.downloads.push({ blob, name }),
  });
  return app;
};
const doc = (color) => ({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color, size: 5, name: 'One' });
// a scripted session: boot, save, list, open, forget the draft, keep another, open a theme.
// Records every [method, url] the fetch stub saw; `map` strips a web base back to /api for the hub.
async function scenario(host, pathname, themeQuery, map) {
  if (host === undefined) delete global.GorbHost; else global.GorbHost = host;
  location.pathname = pathname; location.search = ''; store.clear();
  const themeDoc = new TextEncoder().encode(JSON.stringify(doc('opened')));
  const hub = fakeHub({ source: { relation: 'same' }, rest: () => ({ ok: true, status: 200, arrayBuffer: async () => themeDoc.buffer }) });
  calls = [];
  fetchHandler = (url, o) => hub.fetch(map ? String(url).replace(/^\/studio-api/, '/api') : url, o);
  const a = mk();
  await a.ses.boot();
  await a.ses.saveDraft({ name: 'One', doc: doc('teal') });
  const sawOne = !!a.ses.libraryEntry('One');
  await a.ses.libraryRefresh();
  await a.ses.openEntry('One');
  await a.ses.forgetEntry('One', 'draft');
  await a.ses.saveDraft({ name: 'Two', doc: doc('plum') });
  location.search = themeQuery;
  await a.ses.openTheme();
  return { calls: calls.slice(), hubOrb: a.ses.hubOrb(), sawOne, openedColor: a.state.color, applied: a.applied.slice(), status: a.state.status };
}

(async () => {
  // ---- 1. the normalisation table
  window.__ORB_APP = { slug: 'tint', version: 'v1.3.0' };
  {
    const H = (g) => { global.GorbHost = g; return OrbTheme.hostInfo(); };
    const is = (g, kind, api, send) => { const i = H(g); return i.kind === kind && i.api === api && i.send === send; };
    ok(is(undefined, 'hub', '/api', true), 'no GorbHost is a hub');
    ok(is(null, 'hub', '/api', true) && is([], 'hub', '/api', true) && is('web', 'hub', '/api', true), 'null, an array and a bare string are a hub');
    ok(is({}, 'hub', '/api', true) && is({ kind: 'hub' }, 'hub', '/api', true) && is({ kind: 'WEB' }, 'hub', '/api', true), 'kind hub, an unknown kind and a wrong-case kind are all hub');
    ok(is({ kind: 'web' }, 'web', '/studio-api', false), 'kind web is /studio-api and cannot send');
    ok(is({ kind: 'web', api: '/x/y' }, 'web', '/x/y', false), 'a clean api base is taken verbatim');
    ok(['https://x', '//x', '/a/', '/a//b', 'a', '/a b', '/a/../b', '/..', ''].every((a) => is({ kind: 'web', api: a }, 'web', '/studio-api', false)), 'every malformed api base falls back to the kind default');
    ok(is({ kind: 'hub', api: '/x' }, 'hub', '/x', true) && H({ kind: 'web', api: 42 }).api === '/studio-api', 'a good api rides either kind; a non-string falls back');
    ok(H({ kind: 'hub', send: false }).send === false, 'a hub may opt out of send');
    ok(H({ kind: 'web', send: true }).send === true, 'and a web host may opt in');
    const f = H({ publish: 'yes', inbox: 1 });
    ok(f.publish === false && f.inbox === false, 'publish and inbox are only true for the literal true', JSON.stringify(f));
    ok(Object.isFrozen(H({ kind: 'web' })), 'the host info comes back frozen');
    try { H({ kind: 'hub' }).kind = 'web'; } catch (e) { /* strict: throws */ }
    global.GorbHost = { kind: 'web' }; const a1 = OrbTheme.hostInfo().kind; global.GorbHost = { kind: 'hub' }; const a2 = OrbTheme.hostInfo().kind;
    ok(a1 === 'web' && a2 === 'hub', 'it is read fresh on every call, never cached', a1 + '/' + a2);
    delete global.GorbHost;
    ok(OrbTheme.hostUrl('/library/entries?app=clock') === '/api/library/entries?app=clock', 'hostUrl prefixes the hub base', OrbTheme.hostUrl('/library/entries?app=clock'));
    global.GorbHost = { kind: 'web' };
    ok(OrbTheme.hostUrl('/library/entries?app=clock') === '/studio-api/library/entries?app=clock', 'and the web base', OrbTheme.hostUrl('/library/entries?app=clock'));
    delete global.GorbHost;
  }

  // ---- 2. the block is shared between the two files
  {
    const dir = path.join(__dirname, '..', 'theme@1');
    const seg = (f) => { const t = fs.readFileSync(path.join(dir, f), 'utf8').split('\n'); const a = t.findIndex((l) => l.includes('// ---- GorbHost: keep this block')); const b = t.findIndex((l) => l.includes('// ---- end GorbHost')); return t.slice(a, b + 1).join('\n'); };
    ok(seg('session.js') === seg('send.js'), 'the text between the two marker lines is byte-identical in send.js and session.js');
    const sendPath = path.join(dir, 'send.js');
    const r = spawnSync(process.execPath, ['-e', 'require(' + JSON.stringify(sendPath) + ');var i=globalThis.OrbTheme.hostInfo();process.stdout.write(JSON.stringify([typeof globalThis.OrbTheme.hostInfo,typeof globalThis.OrbTheme.hostUrl,i.kind,i.api,i.send]))'], { encoding: 'utf8' });
    const got = JSON.parse(r.stdout || '[]');
    ok(r.status === 0 && got[0] === 'function' && got[1] === 'function' && got[2] === 'hub' && got[3] === '/api', 'send.js alone defines hostInfo/hostUrl (a fresh process)', (r.stdout || '') + (r.stderr || ''));
  }

  // ---- 3. the hub is unchanged across an absent, an explicit and a base-named hub block
  {
    const base = await scenario(undefined, '/editor/192.0.2.7/tint/', '?theme=abc123&src=shelf');
    const ex = await scenario({ kind: 'hub' }, '/editor/192.0.2.7/tint/', '?theme=abc123&src=shelf');
    const named = await scenario({ kind: 'hub', api: '/api' }, '/editor/192.0.2.7/tint/', '?theme=abc123&src=shelf');
    ok(JSON.stringify(base.calls) === JSON.stringify(ex.calls) && JSON.stringify(ex.calls) === JSON.stringify(named.calls), 'an absent, an explicit and a base-named hub ask the same requests');
    ok(base.calls.every((c) => c[1].indexOf('/api/') === 0), 'and every hub url starts with /api/', base.calls.map((c) => c[1]).join(' '));
    ok(base.sawOne && base.openedColor === 'opened' && base.applied[base.applied.length - 1] === 'the hub’s shelf', 'the draft round-trips and the hub’s Edit door still opens a shelf theme');
    global.__hubBase = base.calls;
  }

  // ---- 4. web mode: same behaviour at /studio-api, no editor/source, the theme opens by id
  {
    const w = await scenario({ kind: 'web', api: '/studio-api', send: false, publish: true, inbox: true }, '/v1.4.2/', '?theme=abc123', true);
    // the journal's doors are the hub's alone until a site's GorbHost says `journal` (P1-8b), and
    // so are the versions' (Y1b: a site answers no version route yet; the panel says where they are)
    const keep = global.__hubBase.filter((c) => !/editor\/source/.test(c[1]) && !/\/library\/journal/.test(c[1]) && !/\/library\/versions?(\/|\?)/.test(c[1]));
    const want = keep.map((c) => [c[0], /\/theme\/design/.test(c[1]) ? '/studio-api/theme/design?id=abc123' : '/studio-api' + c[1].slice(4)]);
    ok(w.calls.every((c) => c[1].indexOf('/studio-api/') === 0) && w.calls.every((c) => c[1].indexOf('/api/') !== 0), 'every web url is under /studio-api and none is under /api', w.calls.map((c) => c[1]).join(' '));
    ok(!w.calls.some((c) => /editor\/source/.test(c[1])), 'a web host asks no editor/source');
    ok(JSON.stringify(w.calls) === JSON.stringify(want), 'the web recording is the hub’s moved under /studio-api, minus editor/source, the journal and the versions, theme opened by id', JSON.stringify(w.calls) + ' vs ' + JSON.stringify(want));
    ok(w.hubOrb && w.hubOrb.slug === 'tint' && w.hubOrb.ip === null, 'hubOrb is truthy under web, so the library UI works unchanged', JSON.stringify(w.hubOrb));
    ok(w.sawOne && w.applied[0] === 'the library', 'the draft round-trips on the site’s library');
    // v1.9.4: the open ends its own "Opening the design…" line, as every other open does (on the site
    // it stayed up for good, a busy line no one cleared)
    ok(w.status === 'Opened the design', 'the web open ends with Opened the design, not the busy line', w.status);
    ok(w.applied[w.applied.length - 1] === 'the design', 'a web theme open applies the design from “the design”', w.applied.join(','));
  }
  // ---- 5. sender with send: false: a download, never a request
  {
    global.GorbHost = { kind: 'web', send: false };
    const mkH = () => { const h = { status: '', dup: null, sending: null, orbSeen: 'unset', downloads: [] }; h.s = OrbTheme.sender({ say: (t) => { h.status = t; }, ask: (d) => { h.dup = d; }, sending: (v) => { h.sending = v; }, orb: (ip) => { h.orbSeen = ip; }, download: (b, n) => h.downloads.push({ b, n }) }); return h; };
    const bake = (n) => new Uint8Array(n || 4096);
    fetchHandler = () => { throw new Error('a send: false post must not fetch'); };
    calls = [];
    const h = mkH();
    ok(await h.s.findOrb() === null && h.orbSeen === null && calls.length === 0, 'findOrb resolves null, reports no orb and asks nothing');
    location.search = '?orb=192.0.2.9';
    const hn = mkH();
    ok(await hn.s.findOrb() === null && hn.orbSeen === null && calls.length === 0, 'and an ?orb= is ignored');
    location.search = '';
    xhrCount = 0;
    const p = mkH();
    await p.s.post(bake(), { name: 'Dial', stem: 'clock-dial-000000000000', summary: 'x' }, false);
    ok(calls.length === 0 && xhrCount === 0 && p.downloads.length === 1, 'a post makes zero fetches, builds no XHR, and downloads once', calls.length + '/' + xhrCount + '/' + p.downloads.length);
    const blob = p.downloads[0].b, bb = new Uint8Array(await blob.arrayBuffer());
    ok(blob.type === 'application/octet-stream' && bb.length === 4096 && bb.every((v) => v === 0), 'the download carries the exact bake bytes', blob.type + '/' + bb.length);
    ok(p.downloads[0].n === 'clock-dial-000000000000.orbtheme', 'named from the stem', p.downloads[0].n);
    ok(p.status === 'Downloaded "Dial" as clock-dial-000000000000.orbtheme — import it in Orb Manager to send it to an orb', 'and the exact status line', p.status);
    const pn = mkH();
    await pn.s.post(bake(8), { name: 'Glider', stem: null, summary: '' }, false);
    ok(pn.downloads[0].n === 'Glider.orbtheme', 'a null stem names it from the name', pn.downloads[0].n);
    const p2 = mkH();
    await p2.s.send('Dial', async () => { await p2.s.post(bake(16), { name: 'Dial', stem: 'd', summary: '' }, false); });
    ok(p2.s.active === false && p2.downloads.length === 1, 'a send runs as one modal act and ends in the download', p2.s.active);
  }

  // ---- 6. a web host that can send: the same flow, at the studio-api base
  {
    global.GorbHost = { kind: 'web', send: true, api: '/studio-api' };
    fetchHandler = (url) => {
      if (/orb\/known/.test(url)) return resp(200, { ok: true, data: { ip: '192.0.2.9' } });
      if (/precheck=1/.test(url)) return resp(200, { ok: true, data: { duplicate: false } });
      if (/upload-status/.test(url)) return resp(200, { ok: true, data: { phase: 'idle' } });
      return resp(404, { ok: false, error: 'no route' });
    };
    calls = []; xhr = null;
    const h = OrbTheme.sender({ say: () => {}, ask: () => {}, sending: () => {} });
    ok(await h.findOrb() === '192.0.2.9' && calls[0][1] === '/studio-api/orb/known', 'findOrb asks the studio-api base', calls[0] && calls[0][1]);
    xhr = null; calls = [];
    const bytes = (function () { const b = new Uint8Array(4096); new DataView(b.buffer).setUint32(20, 200, true); return b; })();
    const run = h.send('Dial', () => h.post(bytes, { name: 'Dial', stem: 'd', summary: '' }, false));
    await tick();
    const pre = calls.find((c) => /precheck=1/.test(c[1]));
    ok(pre && pre[1] === '/studio-api/theme/upload?ip=192.0.2.9&precheck=1', 'a post asks the studio-api upload door with the precheck first', pre && pre[1]);
    if (xhr) { xhr.status = 200; xhr.responseText = JSON.stringify({ ok: true, data: { store: 'stored', back: true } }); xhr.onload(); }
    await run;
  }
  // ---- 7. the two site flags
  {
    const H = (g) => { global.GorbHost = g; return OrbTheme.hostInfo(); };
    const w = H({ kind: 'web', api: '/studio-api', send: false, publish: false, inbox: false, assets: true, designIds: true });
    ok(w.assets === true && w.designIds === true, 'the site’s assets and designIds flags read true', JSON.stringify(w));
    const h = H({ kind: 'hub' });
    ok(h.assets === false && h.designIds === false, 'a hub sets neither', JSON.stringify(h));
    const n = H(undefined);
    ok(n.assets === false && n.designIds === false, 'and neither does a page with no GorbHost');
    const s = H({ kind: 'web', assets: 'yes', designIds: 1 });
    ok(s.assets === false && s.designIds === false, 'only the literal true counts, for either flag', JSON.stringify(s));
    delete global.GorbHost;
  }

  // the site's fake: the library, an entry's design in stored form, one asset per hash,
  // saves answered with a design id, and a shared bundle. Bodies it was posted are kept.
  const siteFetch = (cfg) => {
    const st = { bodies: [], assets: cfg.assets || new Map() };
    const res = (status, body, raw) => ({
      ok: status < 300, status,
      json: async () => (raw !== undefined ? JSON.parse(new TextDecoder().decode(raw)) : JSON.parse(JSON.stringify(body))),
      arrayBuffer: async () => (raw !== undefined ? raw.buffer : new TextEncoder().encode(JSON.stringify(body)).buffer),
    });
    st.fetch = async (url, o) => {
      const u = new URL(String(url), 'http://site');
      if (u.pathname === '/studio-api/library/entries') return res(200, { ok: true, data: cfg.entries || [] });
      if (u.pathname === '/studio-api/library/design') { const d = (cfg.designs || {})[u.searchParams.get('name')]; return d ? res(200, d) : res(404, { ok: false, error: 'no design for that name' }); }
      if (u.pathname === '/studio-api/theme/design') { const d = (cfg.themes || {})[u.searchParams.get('id')]; return d ? res(200, d) : res(404, { ok: false, error: 'no design with that id' }); }
      if (u.pathname === '/studio-api/asset') { const b = st.assets.get(u.searchParams.get('sha256')); return b ? res(200, undefined, b) : res(404, { ok: false, error: 'no such asset' }); }
      if (u.pathname === '/studio-api/shared/bundle') return cfg.bundleStatus ? res(cfg.bundleStatus, { ok: false, error: cfg.bundleError }) : res(200, cfg.bundle);
      if (u.pathname === '/studio-api/design/save') {
        let d = null; try { d = JSON.parse(o.body); } catch (e) { return res(400, { ok: false, error: 'that is not a design document' }); }
        st.bodies.push(d);
        // a save by id answers that design's id, as the site does; a new design answers a new one
        const a = cfg.save ? cfg.save(String(url), d, st.bodies.length - 1) : { design: u.searchParams.get('id') || 'D' + st.bodies.length };
        if (a.status) return res(a.status, { ok: false, error: a.error });
        return res(200, { ok: true, data: Object.assign({ name: u.searchParams.get('name') }, a.design ? { design: a.design } : {}) });
      }
      return res(404, { ok: false, error: 'no route ' + u.pathname });
    };
    return st;
  };
  // the same app again, this time with art: a design's `art` is strings, some of them images
  const mkArt = (extra) => {
    const app = { state: { color: 'red', size: 10, name: '', art: null, status: '' }, applied: [], docs: [], downloads: [], baked: [] };
    app.set = (p) => Object.assign(app.state, p);
    app.ses = OrbTheme.session(Object.assign({
      slug: 'tint', keys: () => ['color', 'size', 'name', 'art'], state: () => app.state, set: app.set, ready: () => true,
      say: (t) => { app.state.status = t; }, restore: (snap, text) => app.set(Object.assign({}, snap, { status: text })),
      burstMs: () => -1, schema: () => 1, migrate: () => ({}),
      content: async () => ({ color: app.state.color, size: app.state.size, name: app.state.name, art: app.state.art }),
      apply: (o, from) => { if (!o.color) return 'that design has no tint in it'; app.applied.push(from); app.docs.push(o); app.set({ color: o.color, size: o.size, name: o.name || '', art: o.art }); return null; },
      download: (blob, name) => app.downloads.push({ blob, name }),
    }, extra || {}));
    return app;
  };
  const sha256 = async (b) => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', b))).map((x) => (x < 16 ? '0' : '') + x.toString(16)).join('');
  const imgBytes = (n, seed) => { const u = new Uint8Array(n); for (let i = 0; i < n; i++) u[i] = (seed * 31 + i * 7) & 0xff; return u; };
  const dataUrl = (b, prefix) => (prefix || 'data:image/png;base64') + ',' + btoa(Array.from(b, (x) => String.fromCharCode(x)).join(''));
  const siteDoc = (nm) => ({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'teal', size: 5, name: nm });
  const saveUrl = (list) => (list.filter((c) => /design\/save/.test(c[1])).pop() || ['', ''])[1];
  // ---- 8. art by hash: a stored design inflates, and a save answers in refs
  {
    global.GorbHost = { kind: 'web', api: '/studio-api', send: false, assets: true, designIds: true };
    location.pathname = '/v1.4.2/'; location.search = '';
    const b1 = imgBytes(600, 3), b2 = imgBytes(512, 5), h1 = await sha256(b1), h2 = await sha256(b2);
    const u1 = dataUrl(b1), u2 = dataUrl(b2, 'data:image/jpeg;base64');
    const stored = () => ({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'teal', size: 5, name: 'Two pics',
      art: ['orb-asset:' + h1, { deep: 'orb-asset:' + h2, note: 'data:,' }],
      orbAssets: [{ sha256: h2, prefix: 'data:image/jpeg;base64', size: 512 }, { sha256: h1, prefix: 'data:image/png;base64', size: 600 }] });
    const two = (assets, entries) => siteFetch({ entries: entries === undefined ? [{ name: 'Two pics', state: 'draft', at: 1, design: 'D1' }] : entries, designs: { 'Two pics': stored() }, assets: assets });
    const open = async (site) => { calls = []; fetchHandler = (url, o) => site.fetch(url, o); const a = mkArt(); await a.ses.boot(); const r = await a.ses.openEntry('Two pics'); return { a, r, urls: calls.map((c) => c[1]) }; };
    const site = two(new Map([[h1, b1], [h2, b2]]));
    const o1 = await open(site);
    const assetUrls = o1.urls.filter((x) => /\/asset\?sha256=/.test(x));
    ok(o1.r && o1.a.state.art[0] === u1 && o1.a.state.art[1].deep === u2, 'an entry stored in refs opens with its images inline, at any depth', o1.a.state.status);
    ok(/refs=1/.test(o1.urls.filter((x) => /library\/design/.test(x))[0] || ''), 'and the read asked for the ref form', o1.urls.join(' '));
    ok(assetUrls.length === 2 && assetUrls[0] === '/studio-api/asset?sha256=' + h2 && assetUrls[1] === '/studio-api/asset?sha256=' + h1 && o1.urls[1] === '/studio-api/library/design?app=tint&name=Two%20pics&refs=1',
      'one fetch per sidecar entry, in its order, after the design read', JSON.stringify(o1.urls));
    ok(!('orbAssets' in o1.a.docs[0]) && o1.a.docs[0].art[1].note === 'data:,', 'the sidecar is gone before the app sees the design, and a non-asset string was left alone');
    ok(JSON.stringify(o1.a.ses.opened) === JSON.stringify({ id: 'D1', name: 'Two pics' }), 'the entry’s design id is what the session holds now', JSON.stringify(o1.a.ses.opened));
    await o1.a.ses.saveDraft({ name: 'Two pics', doc: await o1.a.ses.doc(true) });
    const body1 = site.bodies[0];
    ok(body1.art[0] === 'orb-asset:' + h1 && body1.art[1].deep === 'orb-asset:' + h2, 'saving it unchanged posts the two refs again', JSON.stringify(body1.art));
    const want2 = [{ sha256: h1, prefix: 'data:image/png;base64', size: 600 }, { sha256: h2, prefix: 'data:image/jpeg;base64', size: 512 }].sort((a, b) => (a.sha256 < b.sha256 ? -1 : 1));
    ok(JSON.stringify(body1.orbAssets) === JSON.stringify(want2),
      'with their sidecar, one entry per hash and sorted by it', JSON.stringify(body1.orbAssets));
    ok(JSON.stringify(body1).indexOf(';base64,') < 0, 'and not one image byte in the body');
    ok(/&id=D1(&|$)/.test(saveUrl(calls)), 'the save went to the design it opened', saveUrl(calls));
    const b3 = imgBytes(700, 9), h3 = await sha256(b3), u3 = dataUrl(b3);
    const b4 = imgBytes(800, 13), h4 = await sha256(b4), u4 = dataUrl(b4);
    o1.a.set({ art: [u4, u4] });
    await o1.a.ses.saveDraft({ name: 'Two pics', doc: await o1.a.ses.doc(true) });
    ok(site.bodies[1].art[0] === u4 && site.bodies[1].art[1] === u4, 'the same image twice still rides inline the first time it is saved');
    await o1.a.ses.saveDraft({ name: 'Two pics', doc: await o1.a.ses.doc(true) });
    ok(site.bodies[2].art[0] === 'orb-asset:' + h4 && site.bodies[2].art[1] === 'orb-asset:' + h4 && site.bodies[2].orbAssets.length === 1,
      'and is one ref twice over, with one sidecar entry', JSON.stringify(site.bodies[2].orbAssets));
    o1.a.set({ art: [u1, { deep: u3, note: 'data:,' }] });
    await o1.a.ses.saveDraft({ name: 'Two pics', doc: await o1.a.ses.doc(true) });
    const body2 = site.bodies[3];
    ok(body2.art[0] === 'orb-asset:' + h1 && body2.art[1].deep === u3 && body2.orbAssets.length === 1,
      'one new image posts one ref and one upload', JSON.stringify(body2.orbAssets));
    await o1.a.ses.saveDraft({ name: 'Two pics', doc: await o1.a.ses.doc(true) });
    ok(site.bodies[4].art[1].deep === 'orb-asset:' + h3 && site.bodies[4].orbAssets.length === 2, 'and the next save has learned it too', JSON.stringify(site.bodies[4].orbAssets));
    // the refusals: changed bytes, and an image the site does not answer
    const bad = await open(two(new Map([[h1, imgBytes(601, 3)], [h2, b2]])));
    ok(!bad.r && bad.a.state.status === 'Could not open “Two pics”: an image of this design came back changed' && !bad.a.applied.length,
      'bytes whose hash is not the one the design named refuse the open, and nothing is applied', bad.a.state.status);
    // a sidecar that is not a hash, and one image the design names twice
    const jdoc = siteFetch({ entries: [{ name: 'Two pics', state: 'draft', at: 1, design: 'D1' }], designs: { 'Two pics': Object.assign(stored(), { orbAssets: [{ sha256: 'nope' }, { sha256: h1.toUpperCase(), prefix: 'data:image/png;base64', size: 600 }] }) }, assets: new Map([[h1, b1]]) });
    calls = []; fetchHandler = (url, o) => jdoc.fetch(url, o);
    const g = mkArt(); await g.ses.boot();
    ok(await g.ses.openEntry('Two pics') && g.docs[0].art[1].deep === 'orb-asset:' + h2 && calls.filter((c) => /\/asset\?/.test(c[1])).length === 0,
      'a sidecar entry that is not a lower-case hex hash is left as the ref it is, and its image is never asked for', calls.map((c) => c[1]).join(' '));
    await g.ses.saveDraft({ name: 'Two pics', doc: await g.ses.doc(true) });
    ok(jdoc.bodies[0].art[0] === 'orb-asset:' + h1 && !('orbAssets' in jdoc.bodies[0]),
      'and a save posts a ref this session never inflated back as it stands, with no sidecar', JSON.stringify(jdoc.bodies[0].art));
    const gone = await open(two(new Map([[h2, b2]])));
    ok(!gone.r && gone.a.state.status === 'Could not open “Two pics”: could not fetch an image of this design (404)' && !gone.a.applied.length,
      'and an image the site does not answer says so with its status', gone.a.state.status);
    // no sidecar: nothing extra is asked, and a save with nothing to say about art is today's
    calls = []; fetchHandler = (url, o) => { const s = siteFetch({ entries: [{ name: 'One', state: 'draft', at: 1, design: 'D9' }] , designs: { One: siteDoc('teal') } }); return s.fetch(url, o); };
    const a4 = mkArt(); await a4.ses.boot();
    ok(await a4.ses.openEntry('One') && !/\/asset\?/.test(calls.map((c) => c[1]).join(' ')) && a4.state.color === 'teal',
      'a design stored with no sidecar asks for no image', calls.map((c) => c[1]).join(' '));
  }
  // ---- 9. saves by design id
  {
    location.pathname = '/v1.4.2/'; location.search = '';
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true };
    const site = siteFetch({ entries: [], save: (u, b, i) => ({ design: ['D1', 'D2', 'D3'][i] }) });
    calls = []; fetchHandler = (url, o) => site.fetch(url, o);
    const a = mkArt(); await a.ses.boot();
    ok(await a.ses.saveDraft({ name: 'One', doc: siteDoc('One') }) && /&saveAs=1/.test(saveUrl(calls)), 'a fresh editor’s save asks for a new design', saveUrl(calls));
    ok(JSON.stringify(a.ses.opened) === JSON.stringify({ id: 'D1', name: 'One' }), 'and the answer’s id is the design it holds', JSON.stringify(a.ses.opened));
    await a.ses.saveDraft({ name: 'One', doc: siteDoc('One') });
    ok(/&id=D1(&|$)/.test(saveUrl(calls)), 'the next save overwrites it by id', saveUrl(calls));
    await a.ses.saveDraft({ name: 'Two', doc: siteDoc('Two') });
    ok(/&id=D2(&|$)/.test(saveUrl(calls)) && JSON.stringify(a.ses.opened) === JSON.stringify({ id: 'D3', name: 'Two' }),
      'a renamed Save still names the design it opened, and the session follows the answer', JSON.stringify(a.ses.opened));
    await a.ses.saveAs({ name: 'Two', doc: siteDoc('Two') });
    ok(/&saveAs=1/.test(saveUrl(calls)), 'api.saveAs always asks for a new one', saveUrl(calls));
    const dup = siteFetch({ entries: [], save: () => ({ status: 409, error: 'you already have a design called “One”' }) });
    calls = []; fetchHandler = (url, o) => dup.fetch(url, o);
    const b = mkArt(); await b.ses.boot();
    ok(!(await b.ses.saveDraft({ name: 'One', doc: siteDoc('One') })) && b.state.status === 'Not saved: you already have a design called “One”',
      'a name the owner already has comes through in the site’s own sentence', b.state.status);
    ok(b.ses.opened === null, 'and a save that did not land named nothing');
    const bad = siteFetch({ entries: [{ name: 'One', state: 'draft', at: 1 }], designs: { One: siteDoc('teal') }, save: () => ({}) });
    calls = []; fetchHandler = (url, o) => bad.fetch(url, o);
    // v1.9.7 (on purpose): a new design under a name the library holds asks first (owner 2026-11-27,
    // never a silent overwrite or suffix); the answer it is given is a new design, never that entry
    let askedC = null;
    const c = mkArt({ renamePrompt: (o) => { askedC = o; return Promise.resolve('One fresh'); } }); await c.ses.boot();
    await c.ses.openEntry('One');
    await c.ses.saveDraft({ name: 'One', doc: siteDoc('One') });
    ok(askedC && /You already have a design called “One”/.test(askedC.bodyOf(askedC.suggest)) && c.ses.opened === null && /&name=One%20fresh&saveAs=1$/.test(saveUrl(calls)) && !/&id=/.test(saveUrl(calls)) && JSON.stringify(calls.filter((x) => /asset/.test(x[1]))) === '[]',
      'an entry with no design id asks for a new design, not an overwrite', saveUrl(calls));
    // the Edit door on a site: under designIds the id is a design and the library says its name
    const door = siteFetch({ entries: [{ name: 'Card one', state: 'theme', at: 1, design: 'D5' }], themes: { D5: siteDoc('teal') } });
    calls = []; fetchHandler = (url, o) => door.fetch(url, o);
    location.search = '?theme=D5';
    const f = mkArt(); await f.ses.boot();
    ok(await f.ses.openTheme() && JSON.stringify(f.ses.opened) === JSON.stringify({ id: 'D5', name: 'Card one' }) && !/&refs=1/.test(calls.map((c) => c[1]).join(' ')),
      'the site’s Edit door opens the design, names it from the library, and (no assets flag) asks for no ref form', JSON.stringify([f.ses.opened, saveUrl(calls)]));
    const door2 = siteFetch({ entries: [{ name: 'Card one', state: 'theme', at: 1, design: 'D6' }], themes: { D5: siteDoc('teal') } });
    calls = []; fetchHandler = (url, o) => door2.fetch(url, o);
    const g2 = mkArt(); await g2.ses.boot();
    ok(await g2.ses.openTheme() && g2.ses.opened === null, 'a design the library does not list is opened but never claimed', JSON.stringify(g2.ses.opened));
    location.search = '';
    // without the flag the url, the body and the session are exactly today's
    global.GorbHost = { kind: 'web', api: '/studio-api' };
    const off = siteFetch({ entries: [] });
    calls = []; fetchHandler = (url, o) => off.fetch(url, o);
    const d = mkArt(); await d.ses.boot();
    await d.ses.saveDraft({ name: 'One', doc: siteDoc('One') });
    ok(saveUrl(calls) === '/studio-api/design/save?app=tint&name=One' && !('orbAssets' in off.bodies[0]) && d.ses.opened === null,
      'a web host without the flags saves exactly as it does today', saveUrl(calls));
    // under the assets flag, only a real image becomes an asset
    global.GorbHost = { kind: 'web', api: '/studio-api', assets: true, designIds: true };
    const tiny = siteFetch({ entries: [] });
    calls = []; fetchHandler = (url, o) => tiny.fetch(url, o);
    const e = mkArt(); await e.ses.boot();
    e.set({ art: ['data:,', 'data:image/png;base64,e30=', 'not a url at all', { x: 'data:application/octet-stream;base64,' + btoa('short') }] });
    await e.ses.saveDraft({ name: 'One', doc: await e.ses.doc(true) });
    ok(JSON.stringify(tiny.bodies[0].art) === JSON.stringify(e.state.art) && !('orbAssets' in tiny.bodies[0]),
      'nothing malformed, not-base64 or under 512 bytes becomes an asset', JSON.stringify(tiny.bodies[0].art).slice(0, 60));
    const b5 = imgBytes(600, 11), u5 = dataUrl(b5);
    e.set({ art: ['data:,', u5] });
    await e.ses.saveDraft({ name: 'One', doc: await e.ses.doc(true) });
    ok(tiny.bodies[1].art[1] === u5 && !('orbAssets' in tiny.bodies[1]),
      'an image the site has not seen rides inline, with nothing to say about art', JSON.stringify(tiny.bodies[1].art).slice(0, 40));
    await e.ses.saveDraft({ name: 'One', doc: await e.ses.doc(true) });
    const side5 = tiny.bodies[2].orbAssets;
    ok(tiny.bodies[2].art[1] === 'orb-asset:' + await sha256(b5) && tiny.bodies[2].art[0] === 'data:,' && side5.length === 1 && side5[0].size === 600 && side5[0].prefix === 'data:image/png;base64',
      'and the save after that posts its ref with its sidecar entry', JSON.stringify(side5));
  }
  // ---- 9b. v1.9.7 (owner 2026-11-27): renaming renames, a copy is its own act, a taken name asks.
  // The fake hub as the site (fake-hub.js keeps library.ts's rules for saves by id: rename=1 renames
  // the design, saveAs=1 never overwrites, a taken name is 409 with the nearest free one).
  {
    location.pathname = '/v1.4.2/'; location.search = '';
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true };
    const fh = fakeHub({ site: true });
    const posts = () => calls.filter((c) => /design\/save/.test(c[1])).map((c) => c[1]);
    calls = []; fetchHandler = (url, o) => fh.fetch(String(url).replace(/^\/studio-api/, '/api'), o);
    const prompts = [];
    const answer = (v) => (o) => { prompts.push(o); return Promise.resolve(typeof v === 'function' ? v(o) : v); };
    // the site holds “Mine” and “Taken”, each saved by id
    const seedUp = mkArt(); await seedUp.ses.boot();
    await seedUp.ses.saveDraft({ name: 'Taken', doc: siteDoc('Taken') });
    const a = mkArt({ renamePrompt: answer((o) => o.suggest) }); await a.ses.boot();
    await a.ses.saveDraft({ name: 'Mine', doc: siteDoc('Mine') });
    const mineId = a.ses.opened && a.ses.opened.id;
    ok(mineId && /&saveAs=1$/.test(posts().pop()), 'a fresh design’s first save makes it, by saveAs=1', posts().join(' '));
    // a rename: the same design, by id, saying rename=1; the file under the new name
    await a.ses.saveDraft({ name: 'Mine renamed', doc: siteDoc('Mine renamed') });
    ok(posts().pop() === '/studio-api/design/save?app=tint&name=Mine%20renamed&id=' + mineId + '&rename=1', 'a save under a new name renames the design it holds (rename=1 beside its id)', posts().join(' '));
    ok(a.ses.opened.id === mineId && a.ses.opened.name === 'Mine renamed' && !fh.drafts.get('tint').has('Mine') && fh.drafts.get('tint').get('Mine renamed').name === 'Mine renamed',
      'and the page holds that same design under its new name; no copy was made', JSON.stringify([a.ses.opened, [...fh.drafts.get('tint').keys()]]));
    ok(a.state.status === 'Renamed “Mine” to “Mine renamed” and saved', 'the line says it was renamed', a.state.status);
    await a.ses.saveDraft({ name: 'Mine renamed', doc: siteDoc('Mine renamed') });
    ok(!/rename=1/.test(posts().pop()), 'a save under the name it has says no rename', posts().pop());
    // onto a name another design holds: asked before anything is posted, with the nearest free name
    const n0 = posts().length;
    prompts.length = 0;
    ok(await a.ses.saveDraft({ name: 'taken', doc: siteDoc('taken') }) && prompts.length === 1 && prompts[0].suggest === 'taken 2' &&
      /You already have a design called “Taken”\. Save as “taken 2”\?/.test(prompts[0].bodyOf(prompts[0].suggest)),
      'a rename onto another design’s name, any case, asks “You already have a design called …. Save as …?”', JSON.stringify(prompts.map((p) => p.bodyOf && p.bodyOf(p.suggest))));
    ok(posts().length === n0 + 1 && posts().pop() === '/studio-api/design/save?app=tint&name=taken%202&id=' + mineId + '&rename=1' && fh.drafts.get('tint').get('Taken').name === 'Taken',
      'the name chosen is the one saved, the same design renamed, and the other design untouched', posts().slice(n0).join(' '));
    ok(prompts[0].check('Taken') && prompts[0].check('TAKEN') && !prompts[0].check('Fresh name'), 'the sheet refuses a name another design holds as it is typed', String(prompts[0].check('Taken')));
    const no = mkArt({ renamePrompt: answer(null) }); await no.ses.boot();
    await no.ses.openEntry('taken 2');
    const n1 = posts().length;
    ok(!(await no.ses.saveDraft({ name: 'Taken', doc: siteDoc('Taken') })) && posts().length === n1 && no.state.status === 'Not saved: “Taken” is still the name of another of your designs',
      'answered No, nothing is posted and the line says why', no.state.status);
    // the site's own 409 (a name this page's list did not hold yet): the same question with its suggestion
    await seedUp.ses.saveAs({ name: 'Late', doc: siteDoc('Late') });
    prompts.length = 0;
    ok(await a.ses.saveDraft({ name: 'Late', doc: siteDoc('Late') }) && prompts.length === 1 && prompts[0].suggest === 'Late 2' && a.ses.opened.name === 'Late 2' && a.ses.opened.id === mineId,
      'a 409 from the site asks with the site’s free name, and the rename lands under the name chosen', JSON.stringify([prompts.map((p) => p.suggest), a.ses.opened]));
    // Save this version under a new name: a named version of the same design, never a copy
    const ver = mkArt({ renamePrompt: answer(null) }); await ver.ses.boot();
    await ver.ses.openEntry('Late 2');
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true, versions: true };
    await ver.ses.saveVersion({ name: 'Versioned', doc: siteDoc('Versioned') }, 'Before');
    ok(/&name=Versioned&id=[^&]+&rename=1&version=named&label=Before$/.test(posts().pop()) && ver.ses.opened.id === mineId,
      'Save this version under a new name renames the design and keeps the version, no copy', posts().pop());
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true };
    // Save as a copy: asked for the copy's name, pre-filled “<name> copy”, a new design; the original stays
    const cp = mkArt({ renamePrompt: answer((o) => o.suggest) }); await cp.ses.boot();
    await cp.ses.openEntry('Versioned');
    prompts.length = 0;
    const before = JSON.stringify(fh.drafts.get('tint').get('Versioned'));
    ok(await cp.ses.saveCopy({ name: 'Versioned', doc: siteDoc('Versioned copy') }) && prompts.length === 1 && prompts[0].suggest === 'Versioned copy' &&
      /&name=Versioned%20copy&saveAs=1$/.test(posts().pop()) && cp.ses.opened.id !== mineId && cp.ses.opened.name === 'Versioned copy',
      'Save as a copy asks for the copy’s name (“Versioned copy”) and makes a new design the page now holds', JSON.stringify([prompts.map((p) => p.suggest), posts().pop(), cp.ses.opened]));
    ok(JSON.stringify(fh.drafts.get('tint').get('Versioned')) === before && /Saved a copy of “Versioned” as “Versioned copy”/.test(cp.state.status),
      'and the design it came from is exactly as it was', cp.state.status);
    prompts.length = 0;
    await cp.ses.saveCopy({ name: 'Versioned copy', doc: siteDoc('Versioned copy') });
    ok(prompts[0].suggest === 'Versioned copy copy' && prompts[0].check('Versioned copy') && prompts[0].check('versioned COPY'),
      'a copy may not take the name of the design it copies, or any other', JSON.stringify(prompts.map((p) => p.suggest)));
    const cx = mkArt({ renamePrompt: answer(null) }); await cx.ses.boot();
    await cx.ses.openEntry('Versioned');
    const n2 = posts().length;
    ok(!(await cx.ses.saveCopy({ name: 'Versioned', doc: siteDoc('Versioned') })) && posts().length === n2 && cx.state.status === 'Not copied: nothing saved',
      'a copy cancelled posts nothing', cx.state.status);
    // Start over: a fresh design is nobody's, so its first save never lands on the design left
    const so = mkArt({ renamePrompt: answer(null) }); await so.ses.boot();
    await so.ses.openEntry('Versioned');
    so.ses.restart({ from: 'template:sea' });
    ok(so.ses.opened === null && so.ses.savedName() === null, 'Start over lets go of the design it was on', JSON.stringify(so.ses.opened));
    await so.ses.saveDraft({ name: 'Sea', doc: siteDoc('Sea') });
    ok(/&name=Sea&saveAs=1$/.test(posts().pop()) && fh.drafts.get('tint').has('Versioned'), 'and its first save makes a new design', posts().pop());
    delete global.GorbHost;
  }
  // ---- 9c. the save flow (docs/specs/editor-save-design.md), the session's half, against the fake
  // site with its versions and the share lock's studio doors (fake-hub siteVersions): saveState, Save
  // and its line, Use as draft, Save as new design (the original's journal cleared), Edit a copy,
  // Discard, the lock read at open, Unlock, the 409 backstop, pinCap
  {
    location.pathname = '/v1.4.2/'; location.search = '';
    global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true, journal: true, versions: true };
    const fh = fakeHub({ site: true, siteVersions: true });
    const posts = () => calls.filter((c) => /design\/save/.test(c[1])).map((c) => c[1]);
    calls = []; fetchHandler = (url, o) => {
      const u = String(url);
      if (/\/studio-api\/assets$/.test(u)) return { ok: true, status: 200, json: async () => ({ ok: true, data: { assets: [] } }) };
      return fh.fetch(u.replace(/^\/studio-api/, '/api'), o);
    };
    const prompts = [];
    const answer = (v) => (o) => { prompts.push(o); return Promise.resolve(typeof v === 'function' ? v(o) : v); };
    const a = mkArt({ renamePrompt: answer((o) => o.suggest) }); await a.ses.boot();
    a.ses.restart({ from: 'blank' });
    let st = a.ses.saveState();
    ok(!st.saved && st.dirty && st.version === null, 'a design never saved is a draft with no version', JSON.stringify(st));
    ok(await a.ses.saveNow({ name: 'Scope', doc: siteDoc('Scope') }) && a.ses.saveState().version === 1 && !a.ses.saveState().dirty && a.state.status === 'Saved version 1',
      'Save makes version 1 and says so; nothing left to save', a.state.status + ' ' + JSON.stringify(a.ses.saveState()));
    const id = a.ses.opened.id;
    ok(await a.ses.saveNow({ name: 'Scope', doc: Object.assign(siteDoc('Scope'), { size: 6 }) }) && a.state.status === 'Saved version 2' && a.ses.current.n === 2, 'the next Save is version 2', a.state.status);
    // Use as draft, then Save: "(from version 1)", history kept
    const vs = await a.ses.versions('Scope');
    ok(vs.pinCap === 9 && a.ses.pinCap(vs) === 9 && a.ses.pinCap({ cap: 10 }) === 9 && vs.versions.map((v) => v.n + (v.current ? '*' : '')).join() === '2*,1', 'the site’s list: current marked, pinCap 9 (and 9 for a hub’s cap of 10)', JSON.stringify(vs));
    ok(await a.ses.useVersion('Scope', vs.versions[1]) && a.ses.draftFrom === 1 && a.state.status === 'Version 1 is your draft. Save to make it current', 'Use as draft: version 1 is the draft', a.state.status);
    ok(await a.ses.saveNow({ name: 'Scope', doc: Object.assign(siteDoc('Scope'), { size: 5 }) }) && a.state.status === 'Saved version 3 (from version 1); older versions are kept' && a.ses.draftFrom === null,
      'Save adds it as version 3, said with where it came from', a.state.status);
    ok((await a.ses.versions('Scope')).versions.map((v) => v.n).join() === '3,2,1', 'and every older version is kept');
    // pins: nine allowed, the tenth refused in the kit's words
    for (let i = 0; i < 7; i++) await a.ses.saveNow({ name: 'Scope', doc: Object.assign(siteDoc('Scope'), { size: 20 + i }) });
    let all = (await a.ses.versions('Scope')).versions;
    for (const v of all.slice(0, 9)) await a.ses.labelVersion('Scope', v, { pinned: true });
    all = (await a.ses.versions('Scope')).versions;
    ok(all.filter((v) => v.pinned).length === 9, 'nine pinned', all.map((v) => v.n + (v.pinned ? 'p' : '')).join());
    ok(!(await a.ses.labelVersion('Scope', all[9], { pinned: true })) && a.state.status === 'The version was not changed: Unpin a version first: one place is kept for your next save.', 'the tenth pin is refused, in the kit’s words', a.state.status);
    // the lock: read at open, Save turned to Save as new; Unlock
    fh.locks.set(id, { locked: true, saves: 14, orbs: 9 });
    const b = mkArt({ renamePrompt: answer((o) => o.suggest) }); await b.ses.boot();
    location.search = '?theme=' + id;
    fetchHandler = (url, o) => {
      const u = String(url);
      if (/\/studio-api\/assets$/.test(u)) return { ok: true, status: 200, json: async () => ({ ok: true, data: { assets: [] } }) };
      if (/\/studio-api\/theme\/design\?id=/.test(u)) return fh.fetch('/api/library/design?app=tint&name=Scope', o);
      return fh.fetch(u.replace(/^\/studio-api/, '/api'), o);
    };
    await b.ses.openTheme(); await new Promise((r) => setTimeout(r, 30));   // the lock is read beside the open
    ok(b.ses.lock && b.ses.lock.locked && b.ses.lock.saves === 14 && b.ses.lock.orbs === 9 && b.ses.lock.name === 'Scope', 'a locked design is known at open, with who has it', JSON.stringify(b.ses.lock));
    prompts.length = 0;
    const n0 = posts().length;
    ok(await b.ses.saveNow({ name: 'Scope', doc: siteDoc('Scope') }) && prompts.length === 1 && prompts[0].suggest === 'Scope 2' && /saveAs=1$/.test(posts().pop()) && posts().length === n0 + 1,
      'Save on a locked design is Save as new design: asked, “Scope 2”, a new design', JSON.stringify([prompts.map((p) => p.suggest), posts().slice(n0)]));
    ok(b.ses.opened.name === 'Scope 2' && b.ses.opened.id !== id && b.ses.lock === null && b.state.status === 'Saved as “Scope 2”, a new private design', 'the page holds the new design, unlocked', b.state.status);
    const c = mkArt(); await c.ses.boot();
    await c.ses.openTheme(); await new Promise((r) => setTimeout(r, 30));   // the lock is read beside the open
    ok(c.ses.lock && await c.ses.unlock() && c.ses.lock === null && fh.locks.get(id).locked === false && c.state.status === 'Unlocked. Save now updates Scope for everyone', 'Unlock: the studio lock door, and said', c.state.status);
    ok(calls.some((x) => x[0] === 'POST' && /\/studio-api\/design\/lock\?app=tint&id=/.test(x[1])), 'through POST /studio-api/design/lock');
    // the backstop: locked since the open
    fh.locks.set(id, { locked: true, saves: 1, orbs: 0 });
    ok(!(await c.ses.saveNow({ name: 'Scope', doc: Object.assign(siteDoc('Scope'), { size: 40 }) })) && c.ses.saveRefused === 'locked' && c.ses.lock && c.ses.lock.saves === 1 && c.state.status === 'Not saved: this design is locked. Edit a copy, or unlock it.',
      'a save refused as locked reads the lock again and says so', c.state.status);
    // Edit a copy: no sheet, the first free name, the original's journal cleared
    prompts.length = 0;
    const d = mkArt({ renamePrompt: answer((o) => o.suggest) }); await d.ses.boot();
    await d.ses.openTheme(); await new Promise((r) => setTimeout(r, 30));   // the lock is read beside the open
    d.set({ color: 'navy' }); d.ses.track(); await new Promise((r) => setTimeout(r, 30)); d.ses.track();
    await d.ses.journalFlush();
    ok(await d.ses.saveAsNew({ name: 'Scope', doc: siteDoc('Scope') }, { name: d.ses.copyName('Scope') }) && !prompts.length && d.ses.opened.name === 'Scope 3' && d.state.status === 'You’re editing “Scope 3”, your private copy',
      'Edit a copy: “Scope 3” (Scope 2 is taken), no sheet, the page on it', d.state.status);
    const jj = fh.journals.get('tint') && fh.journals.get('tint').get('Scope');
    ok(!(jj && jj.body), 'and the original’s journal is cleared', jj && JSON.stringify(jj.body && jj.body.steps));
    // an older site: no info door; nothing is locked
    const e = mkArt(); await e.ses.boot();
    fetchHandler = (url, o) => (/design\/info/.test(String(url)) ? { ok: false, status: 404, json: async () => ({ ok: false, error: 'no route' }) } : (/theme\/design\?id=/.test(String(url)) ? fh.fetch('/api/library/design?app=tint&name=Scope', o) : fh.fetch(String(url).replace(/^\/studio-api/, '/api'), o)));
    await e.ses.openTheme(); await new Promise((r) => setTimeout(r, 30));   // the lock is read beside the open
    ok(e.ses.lock === null, 'a site without the info door: nothing is locked');
    location.search = '';
    delete global.GorbHost;
  }
  // ---- 10. the shared download (?shared=<id>[&download=1])
  {
    const SID = 'abcdefghijklmnopqrstuv';
    const b6 = imgBytes(600, 21), h6 = await sha256(b6), u6 = dataUrl(b6);
    const THEME3 = new Uint8Array([0x54, 0x52, 0x4f, 0x47, 3, 0, 0, 1]);
    const designOf2 = (name) => ({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'teal', size: 5, name: 'Skeleton',
      shared: name === null ? undefined : { name }, art: ['orb-asset:' + h6], orbAssets: [{ sha256: h6, prefix: 'data:image/png;base64', size: 600 }] });
    const bundleOf = (design, assets) => Object.assign({ format: 'orb-design-bundle', bundle: 1, design: design },
      assets === undefined ? { assets: Object.fromEntries([[h6, u6.split(',')[1]]]) } : { assets });
    global.GorbHost = { kind: 'web', api: '/studio-api', send: false, assets: true, designIds: true };
    location.pathname = '/v1.4.2/';
    const run = (o) => {
      const shared = o.name === undefined ? 'Skeleton by @greg' : o.name;
      location.search = '?shared=' + (o.shared || SID) + (o.dl === false ? '' : '&download=1');
      const site = siteFetch(Object.assign({ entries: [{ name: 'Skeleton', state: 'theme', at: 1, design: 'D7' }], bundle: bundleOf(designOf2(shared)) }, o.site || {}));
      calls = []; fetchHandler = (url, opt) => site.fetch(url, opt);
      const seq = o.names || [shared === null ? 'Skeleton' : shared];
      global.GorbBake = o.noBaker ? null : { verifyBundle3: () => ({ header: { name: seq[Math.min(o.i = (o.i || 0) + 1, seq.length) - 1] }, sections: [] }) };
      const a = mkArt(o.noBake ? {} : { bake: async () => { a.baked.push(a.ses.bakeName('Skeleton')); if (o.says) a.set({ status: o.says }); return o.bytes === null ? null : THEME3; } });
      return a;
    };
    // the happy path: a bundle in, one bake, a file out
    const a = run({});
    ok(a.ses.opening === 'Opening the shared design…', 'the cover says it while the bundle is on its way in', String(a.ses.opening));
    await a.ses.boot();
    ok(calls.length === 0, 'a shared link reads no library and moves no old browser designs');
    const done = await a.ses.openTheme();
    ok(done && calls.length === 1 && calls[0][1] === '/studio-api/shared/bundle?id=' + SID,
      'one request for the whole design, at /shared/bundle', JSON.stringify(calls));
    ok(a.state.art[0] === u6 && !('orbAssets' in a.docs[0]), 'its image came out of the bundle, inline', a.state.status);
    ok(a.baked[0] === 'Skeleton by @greg', 'the bake is asked for under the shared name', JSON.stringify(a.baked));
    ok(a.downloads.length === 1 && a.downloads[0].name === 'Skeleton by @greg.orbtheme', 'one file, named for the shared name', JSON.stringify(a.downloads.map((d) => d.name)));
    ok(a.downloads[0].blob.type === 'application/octet-stream' && new Uint8Array(await a.downloads[0].blob.arrayBuffer()).join() === THEME3.join(), 'carrying the bake’s own bytes');
    ok(a.state.status === 'Downloaded “Skeleton by @greg”', 'and the line says so', a.state.status);
    ok(a.ses.opened === null && a.ses.library().length === 0, 'nothing of it is this editor’s design to save', JSON.stringify([a.ses.opened, a.ses.library()]));
    ok(await a.ses.openTheme() && a.downloads.length === 2, 'and the link still works a second time');
    a.ses.apply(siteDoc('Mine'), 'the card');
    ok(a.ses.bakeName('Skeleton') === 'Skeleton', 'a later apply clears the shared name again');
    // a name with characters a file cannot hold
    const fs = run({ name: 'A/B:C*D?E"F<G>H|I' });
    await fs.ses.boot(); await fs.ses.openTheme();
    ok(fs.downloads[0].name === 'A_B_C_D_E_F_G_H_I.orbtheme', 'every one of them becomes an underscore in the file name', fs.downloads[0].name);
    // the refusals
    const bad = run({ site: { bundle: Object.assign(bundleOf(designOf2('X by @y')), { format: 'orb-json' }) } });
    await bad.ses.boot();
    ok(!(await bad.ses.openTheme()) && !bad.applied.length && !bad.downloads.length && bad.state.status === 'Could not open that design: that is not a design bundle',
      'a bundle of another format is refused before anything is applied', bad.state.status);
    const nores = run({ site: { bundleStatus: 404 } });
    await nores.ses.boot();
    ok(!(await nores.ses.openTheme()) && nores.state.status === 'Could not open that design: the server answered 404', 'a site with no such link says so in its status', nores.state.status);
    const said = run({ site: { bundleStatus: 403, bundleError: 'that design is not shared' } });
    await said.ses.boot();
    ok(!(await said.ses.openTheme()) && said.state.status === 'Could not open that design: that design is not shared', 'and in its own sentence when it has one', said.state.status);
    const missing = run({ site: { bundle: bundleOf(designOf2('Skeleton by @greg'), Object.fromEntries([])) } });
    await missing.ses.boot();
    ok(!(await missing.ses.openTheme()) && missing.state.status === 'Could not open that design: the bundle is missing an image', 'a bundle without an image it names is refused', missing.state.status);
    const anon = run({ name: null });
    await anon.ses.boot(); await anon.ses.openTheme();
    ok(anon.baked[0] === 'Skeleton' && anon.downloads[0].name === 'Skeleton.orbtheme', 'a bundle with no shared name bakes under the design’s own', JSON.stringify([anon.baked[0], anon.downloads[0].name]));
    // the bake leg
    const nobake = run({ noBake: true });
    await nobake.ses.boot(); await nobake.ses.openTheme();
    ok(nobake.applied.length === 1 && nobake.state.status === 'Not downloaded: this editor cannot bake here' && !nobake.downloads.length, 'an editor with no bake says so and still opens', nobake.state.status);
    const nullbake = run({ bytes: null });
    await nullbake.ses.boot(); await nullbake.ses.openTheme();
    ok(nullbake.state.status === 'Not downloaded: the bake did not finish', 'a bake that returns nothing says the fallback', nullbake.state.status);
    const whybake = run({ bytes: null, says: 'Not baked: the movement has not settled' });
    await whybake.ses.boot(); await whybake.ses.openTheme();
    ok(whybake.state.status === 'Not downloaded: Not baked: the movement has not settled', 'or the editor’s own line', whybake.state.status);
    const retry = run({ names: ['Skeleton', 'Skeleton', 'Skeleton by @greg'] });
    await retry.ses.boot(); await retry.ses.openTheme();
    ok(retry.baked.length === 3 && retry.downloads.length === 1, 'a bake that still named the old design is given three tries', JSON.stringify([retry.baked.length, retry.state.status]));
    const wrong = run({ names: ['Someone else'] });
    await wrong.ses.boot(); await wrong.ses.openTheme();
    ok(wrong.baked.length === 3 && !wrong.downloads.length && wrong.state.status === 'Not downloaded: the bake came out named “Someone else”',
      'and three is enough: it reports the name it got', wrong.state.status);
    const nobaker = run({ noBaker: true });
    await nobaker.ses.boot(); await nobaker.ses.openTheme();
    ok(nobaker.baked.length === 1 && nobaker.downloads.length === 1, 'with no baker to ask, one bake and the download', JSON.stringify([nobaker.baked.length, nobaker.downloads.length]));
    const both = run({});
    location.search = '?shared=' + SID + '&theme=D7&download=1';
    await both.ses.boot();
    ok(await both.ses.openTheme() && both.downloads.length === 1, 'and ?shared= wins over ?theme= on the same link');
    const nodl = run({ dl: false });
    await nodl.ses.boot(); await nodl.ses.openTheme();
    ok(nodl.applied.length === 1 && !nodl.baked.length && !nodl.downloads.length && nodl.state.art[0] === u6, 'without download=1 the shared design just opens');
    // what the link itself can refuse, and what a name can cost
    const tiny0 = run({ shared: 'short' });
    ok(tiny0.ses.opening === null && (await tiny0.ses.boot()) && !(await tiny0.ses.openTheme()) && !calls.some((c) => /shared/.test(c[1])),
      'a shared id that is not 22 characters asks the site for nothing', JSON.stringify(calls.map((c) => c[1])));
    const longish = run({ name: '—'.repeat(20), names: ['Skeleton'] });
    await longish.ses.boot(); await longish.ses.openTheme();
    ok(longish.baked[0] === 'Skeleton' && longish.downloads[0].name === 'Skeleton.orbtheme',
      'a shared name past 55 bytes is no shared name, so the design’s own is baked', JSON.stringify([longish.baked[0], longish.downloads[0] && longish.downloads[0].name]));
    const others = run({ site: { bundle: bundleOf(Object.assign(designOf2('X by @y'), { app: 'weather' })) } });
    await others.ses.boot();
    ok(!(await others.ses.openTheme()) && others.state.status === 'Could not open that design: that design is the weather app’s, not tint’s',
      'a bundle for another app is refused the way every open refuses it', others.state.status);
    const garbage = run({ site: { bundle: bundleOf(designOf2('X by @y'), Object.fromEntries([[h6, 'not base64!!']])) } });
    await garbage.ses.boot();
    ok(!(await garbage.ses.openTheme()) && garbage.state.status === 'Could not open that design: the bundle is missing an image',
      'and an asset that is not base64 is the same refusal', garbage.state.status);
    const offline = run({});
    await offline.ses.boot();
    fetchHandler = () => { throw new TypeError('Failed to fetch'); };
    ok(!(await offline.ses.openTheme()) && offline.state.status === 'Could not open that design: Failed to fetch',
      'a site that cannot be reached at all is said in its own words', offline.state.status);
    location.search = '';
    delete global.GorbBake; delete global.GorbHost;
  }

  // ---- 11. the hub page: ?import= is nothing (SA1, ruling 58), and the orb-less /editor/hub/<slug>/
  {
    const TICKET = '0123456789abcdef0123456789abcdef';
    // the hub's doors: just enough library for a boot. Its entries name a stale theme called One,
    // so a boot that opened or rebaked it shows in the calls; any other ask, /site/* included, is a 404
    const staleOne = { name: 'One', state: 'theme', at: 2, theme: { stem: 'one', made_with: 'v1.0.0', can_reopen: true, stale: 'v1.0.0', bytes: 128 } };
    const oneDoc = { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'plum', size: 5, name: 'One' };
    const ihub = () => ({
      fetch: async (url) => {
        const u = new URL(String(url), 'http://hub'), p = u.pathname.replace(/^\/studio-api/, '/api');
        if (p === '/api/editor/source') return resp(200, { ok: true, data: { relation: 'same' } });
        if (p === '/api/library/entries') return resp(200, { ok: true, data: [staleOne] });
        if (p === '/api/library/design') return u.searchParams.get('name') === 'One' ? resp(200, oneDoc) : resp(400, { ok: false, error: 'no design for that name' });
        return resp(404, { ok: false, error: 'no route ' + p });
      },
    });
    const posted = [];
    const lastParent = global.parent;
    global.parent = { postMessage: (m, origin) => posted.push({ m: m, origin: origin }) };
    const irun = (o) => {
      if (o.host === null) delete global.GorbHost; else global.GorbHost = o.host === undefined ? { kind: 'hub' } : o.host;
      location.pathname = o.pathname || '/editor/192.0.2.7/tint/';
      location.search = o.search || '';
      const hub = ihub();
      calls = []; fetchHandler = (url, opt) => hub.fetch(url, opt);
      const a = mkArt({ bake: async () => { a.baked.push(a.ses.bakeName('Skeleton')); return new Uint8Array([0x54, 0x52, 0x4f, 0x47]); } });
      a.hub = hub;
      return a;
    };
    // the Import from the design site is gone with the hub's site doors: a hub page opened with
    // ?import=<ticket> is the normal start, on an orb's page, the orb-less one and with no GorbHost
    for (const [pathname, host] of [['/editor/192.0.2.7/tint/', undefined], ['/editor/hub/tint/', undefined], ['/editor/192.0.2.7/tint/', null]]) {
      const im = irun({ pathname, host, search: '?import=' + TICKET });
      const at = pathname + (host === null ? ' (no GorbHost)' : '');
      ok(im.ses.opening === null, 'a hub page opened with ?import=<ticket> is not covered: ' + at, String(im.ses.opening));
      ok((await im.ses.boot()) === true && calls.some((c) => /library\/entries/.test(c[1])), 'its boot reads the library as any page does: ' + at, calls.map((c) => c[1]).join(' '));
      ok(!(await im.ses.openTheme()) && !im.applied.length && !im.baked.length && !im.downloads.length && !posted.length && im.ses.opened === null,
        'and nothing opens, bakes, downloads or tells the parent: the start it would have had anyway: ' + at, JSON.stringify([im.applied, im.baked, im.state.status]));
      ok(!calls.some((c) => /\/site\//.test(c[1])), 'and no fetch went to /site/: ' + at, calls.map((c) => c[1]).join(' '));
    }
    // and what the page was asked for beside it still happens
    const withEntry = irun({ search: '?import=' + TICKET + '&entry=One' });
    await withEntry.ses.boot();
    ok(withEntry.applied[0] === 'the library' && withEntry.state.color === 'plum' && !calls.some((c) => /\/site\//.test(c[1])),
      '?import= beside ?entry= no longer holds the entry back: it opens', JSON.stringify([withEntry.applied, withEntry.state.color]));
    // the hub's own editor with no orb (/editor/hub/<slug>/): Orb Manager's library copy, ruling 32
    const hb = irun({ pathname: '/editor/hub/tint/' });
    ok(hb.ses.hubOrb() && hb.ses.hubOrb().ip === null && hb.ses.hubOrb().slug === 'tint',
      'on /editor/hub/tint/ hubOrb answers {ip: null, slug: “tint”}, the shape a web host answers', JSON.stringify(hb.ses.hubOrb()));
    const ho = irun({ pathname: '/editor/192.0.2.7/tint/' });
    ok(ho.ses.hubOrb().ip === '192.0.2.7' && ho.ses.hubOrb().slug === 'tint', 'a page under an orb still answers that orb', JSON.stringify(ho.ses.hubOrb()));
    ok(irun({ pathname: '/editor/hub/' }).ses.hubOrb() === null && irun({ pathname: '/editor/hubx/tint/' }).ses.hubOrb() === null && irun({ pathname: '/' }).ses.hubOrb() === null,
      'no slug, /editor/hubx/ and a page off the hub answer nothing as before', '/editor/hub/ + /editor/hubx/tint/ + /');
    const webhub = irun({ host: { kind: 'web' }, pathname: '/editor/hub/tint/' });
    const webroot = irun({ host: { kind: 'web' }, pathname: '/' });
    ok(JSON.stringify(webhub.ses.hubOrb()) === JSON.stringify(webroot.ses.hubOrb()) && webroot.ses.hubOrb().ip === null && webroot.ses.hubOrb().slug === 'tint',
      'under a web host the hub path changes nothing: the answer is what web answers on /', JSON.stringify([webhub.ses.hubOrb(), webroot.ses.hubOrb()]));
    const webalt = irun({ host: { kind: 'web' }, pathname: '/editor/hub/other/' });
    ok(webalt.ses.hubOrb().slug === 'tint', 'and under web the path’s slug never becomes the answer', String(webalt.ses.hubOrb().slug));
    // the hub refuses the orb-less page's /editor/source ask, and boot swallows it
    const bad = irun({ pathname: '/editor/hub/tint/' });
    const badIn = bad.hub.fetch;
    let srcAsk = '';
    bad.hub.fetch = (u, o) => {
      const p = new URL(String(u), 'http://hub').pathname.replace(/^\/studio-api/, '/api');
      if (p === '/api/editor/source') { srcAsk = String(u); return Promise.resolve(resp(400, { ok: false, error: 'expected ?ip=<ipv4>&slug=<app>' })); }
      return badIn(u, o);
    };
    ok((await bad.ses.boot()) === true && bad.ses.orbNote === '' && !/Heads up/.test(bad.state.status) && /ip=null&slug=tint/.test(srcAsk),
      'the 400 costs the page nothing: boot is true, orbNote empty, no Heads up line', srcAsk + ' | ' + bad.state.status);
    // the orb-less page: the hub’s library is the page’s library, with no orb behind it
    const plain = irun({ pathname: '/editor/hub/tint/', search: '' });
    const plainIn = plain.hub.fetch;
    plain.hub.fetch = (u, o) => new URL(String(u), 'http://hub').pathname === '/api/design/save'
      ? Promise.resolve(resp(200, { ok: true, data: { name: 'Two' } })) : plainIn(u, o);
    await plain.ses.boot();
    ok(await plain.ses.saveDraft({ name: 'Two', doc: { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'teal', size: 5, name: 'Two' } }) &&
      plain.state.status === 'Saved “Two” to the library as a draft' && calls.some((c) => /design\/save\?app=tint&name=Two/.test(c[1])),
      'Save to the library works there, at the hub’s own base', plain.state.status + ' | ' + calls.map((c) => c[1]).join(' '));
    ok(await plain.ses.openEntry('One') && plain.applied[plain.applied.length - 1] === 'the library' && plain.state.color === 'plum',
      'and a library entry opens as it does under an orb', JSON.stringify([plain.applied, plain.state.color]));
    ok(irun({ pathname: '/editor/hub/tint' }).ses.hubOrb() === null && irun({ pathname: '/editor/hub/../tint/' }).ses.hubOrb() === null,
      'a hub path with no trailing slash, and one with a dot segment, answer nothing', '/editor/hub/tint + /editor/hub/../tint/');
    location.search = ''; location.pathname = '/';
    global.parent = lastParent;
    delete global.GorbBake; delete global.GorbHost;
  }

  // ---- K1 (v1.9.4): the back address a web host names, checked again here
  {
    const H = (g) => { global.GorbHost = g; return OrbTheme.hostInfo(); };
    const site = 'https://test.theorb.studio';
    const good = H({ kind: 'web', back: site + '/t/m2wU3bvRP1FcPd8QWuLRQg', from: 'theme' });
    ok(good.back === site + '/t/m2wU3bvRP1FcPd8QWuLRQg' && good.from === 'theme', 'a web host’s absolute site address and its word are taken', JSON.stringify(good));
    ok(H({ kind: 'web', back: 'http://127.0.0.1:9470/me/designs', from: 'design' }).back === 'http://127.0.0.1:9470/me/designs', 'a port is fine');
    // v1.9.7: a plain query is fine (the site's My designs view is /?mine=1&app=clock; refusing it
    // left the arrow doing nothing on v1.9.5), only letters, digits, . _ ~ = & -
    ok(H({ kind: 'web', back: site + '/?mine=1&app=clock', from: 'design' }).back === site + '/?mine=1&app=clock', 'a plain query is taken');
    const bad = ['//evil.com', '/me/designs', 'javascript:alert(1)', 'JAVASCRIPT:alert(1)', 'data:text/html,x', 'https://evil.com', 'https://a.b/x#y',
      'https://a.b/x?y=1#z', 'https://a.b/x?', 'https://a.b/x?y=%2F%2Fevil', 'https://a.b/x?y=<s>', 'https://a.b/x?y="1"', 'https://a.b/x?y=1?z', 'https://a.b/x?y=a b',
      'https://a.b/x?y=1\nz', 'https://a.b/x?' + 'y'.repeat(201), 'https://a.b/x?y=javascript:1',
      'https://a.b/\\evil', 'https://user@a.b/x', 'https://a.b/x y', 'https://a.b/' + 'x'.repeat(600), 'ftp://a.b/x', ' https://a.b/x', 42, null, {}];
    const kept = bad.filter((b) => H({ kind: 'web', back: b, from: 'design' }).back !== '');
    ok(!kept.length, 'every address of no shape is no address', JSON.stringify(kept));
    ok(H({ kind: 'hub', back: site + '/me', from: 'me' }).back === '' && H({ kind: 'hub', back: site + '/me', from: 'me' }).from === '', 'a hub carries none: its launcher routes the arrow');
    const words = ['Design', '1x', 'a'.repeat(25), 'x y', '', 7].filter((w) => H({ kind: 'web', back: site + '/me', from: w }).from !== '');
    ok(!words.length, 'a word of no token shape is no word', JSON.stringify(words));
    ok(H({ kind: 'web' }).back === '' && H({ kind: 'web' }).from === '', 'no back at all is none');
    delete global.GorbHost;
  }

  // ---- v1.9.5: the site's name a web host gives (orb-os-net siteName()), checked again here
  {
    const H = (g) => { global.GorbHost = g; return OrbTheme.hostInfo(); };
    ok(H({ kind: 'web', site: 'Test Studio' }).site === 'Test Studio', 'a web host’s name for itself is taken', JSON.stringify(H({ kind: 'web', site: 'Test Studio' })));
    ok(H({ kind: 'web', site: '  Test Studio ' }).site === 'Test Studio' && H({ kind: 'web', site: 'test.theorb.studio' }).site === 'test.theorb.studio',
      'trimmed, and a bare host (the site’s default name) is a name too');
    const bad = ['', '   ', 'x'.repeat(65), 'Evil\nSubject', 'a\u0000b', 'a\u007fb', '<b>Studio</b>', 'Studio‮drow', 'a⁦b⁩', 'a‎b', 42, null, {}, ['Studio'], true];
    const kept = bad.filter((s) => H({ kind: 'web', site: s }).site !== '');
    ok(!kept.length, 'a name of no shape (empty, over 64, control, bidi or angle-bracket characters, not a string) is none', JSON.stringify(kept));
    ok(H({ kind: 'web', site: 'x'.repeat(64) }).site.length === 64, 'exactly 64 characters is still a name');
    ok(H({ kind: 'hub', site: 'Test Studio' }).site === '' && H(undefined).site === '', 'a hub carries none: Orb Manager never names a site');
    delete global.GorbHost;
  }

  // ---- K3 (v1.9.4): the owner's orbs, through the web host's three doors
  {
    global.GorbHost = { kind: 'web', send: true };
    const seen = [];
    const ans = (status, j) => ({ ok: status < 300, status, json: async () => j });
    const orbs = [{ id: 'o1', name: 'Bronze', inSession: false, chosen: true, delivery: null, step: null },
      { id: 'o2', name: 'Kitchen', inSession: true, chosen: false, delivery: { state: 'installed', words: 'Installed', sentence: null }, step: { x: 2, n: 5 } },
      { name: 'no id' }];
    fetchHandler = async (url, o) => {
      seen.push([(o && o.method) || 'GET', url, o && o.body ? JSON.parse(o.body) : null]);
      if (url === '/studio-api/orbs') return ans(200, { ok: true, data: { orbs, all: false } });
      if (url === '/studio-api/orbs/target') return ans(200, { ok: true, data: { orbs, all: true } });
      if (url === '/studio-api/orbs/end') return ans(404, { ok: false, error: 'No such orb.' });
      return ans(404, { ok: false });
    };
    const l = await OrbTheme.orbs.list();
    ok(l.ok && l.orbs.length === 2 && l.orbs[1].inSession && l.orbs[1].step.n === 5 && l.orbs[1].delivery.words === 'Installed' && l.all === false,
      'list reads the site’s orbs, dropping a row with no id', JSON.stringify(l));
    await OrbTheme.orbs.target(['o1', 'o2'], 2);
    await OrbTheme.orbs.target(['o2'], 2);
    ok(JSON.stringify(seen.slice(1).map((c) => c[2])) === JSON.stringify([{ all: true }, { orbIds: ['o2'] }]) && seen.slice(1).every((c) => c[0] === 'POST' && c[1] === '/studio-api/orbs/target'),
      'target names every orb as all, and a subset by id', JSON.stringify(seen));
    const e = await OrbTheme.orbs.end('zz');
    ok(!e.ok && e.message === 'No such orb.', 'a refusal carries the site’s own sentence', JSON.stringify(e));
    fetchHandler = async () => { throw new Error('offline'); };
    const off = await OrbTheme.orbs.list();
    ok(!off.ok && /did not answer/.test(off.message), 'no answer is said, never thrown', JSON.stringify(off));
    fetchHandler = async () => ({ ok: false, status: 500, json: async () => { throw new Error('html'); } });
    const junk = await OrbTheme.orbs.list();
    ok(!junk.ok && /did not answer/.test(junk.message), 'a body that is not the site’s JSON is the same');
    delete global.GorbHost;
  }

  delete global.GorbHost;

  console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw: ' + (e && e.stack || e)); process.exit(1); });
