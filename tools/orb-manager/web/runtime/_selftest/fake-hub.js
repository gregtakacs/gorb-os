// A stand-in for the hub's library routes, for node suites that drive theme@1/session
// (theme-editor-kit-plan K9, K10): drafts (/api/design/save), the entries an app's library
// lists, an entry's design, keeping a baked theme, forgetting, and /api/editor/source. It
// keeps libentries.go's rules: one entry per name, a draft beside a theme is "changed",
// keeping a theme folds its draft unless fold=0. Anything else goes to `rest`.
//
//   const hub = require('.../fake-hub.js')({ source: { relation: 'newer', orb_version: 'v1.2.0' } });
//   global.fetch = (url, opts) => hub.fetch(url, opts);
//   hub.drafts  // Map app -> Map name -> the saved document
//   hub.themes  // Map app -> Map name -> {design, stale, bytes}: the shelf
//   hub.journals // Map app -> Map slot ('' for the unsaved design) -> {jrev, body, art: Map sha256 -> base64}
//   hub.ids      // Map app -> Map name -> the site's design id, for an entry a save by id (or a test) named
//
// The autosave journal (clock-bench-phase1-design §3.6, P1-8a) keeps journal.go's rules: the
// put's body is the journal, one writer by jrev (409 {jrev}), an entry's anchor must be its
// save (409 {rev}), the caps 413, the unsaved slot's starting document on every write, art the
// store does not hold refused, a save / keep / clear ending a journal and moving jrev on,
// forget removing it. opts.journal === false answers the routes as a host without them.
//
// Named versions (clock-yes-items-design §2, Y1a/Y1b) keep versions.go's rules: ten in total per
// entry, pinned ones included; a save (/api/design/save) and a keep (fold) keep an unnamed one,
// unless it repeats the newest version's design; &version=named&label= a named, pinned one,
// refused before the save is written when every version is pinned; the oldest unpinned dropped
// past ten; numbers never reused; forget what=all takes them, what=draft leaves them. The fake's
// site (opts.site) answers none of the version routes: orb-os-net answers them since v1.9.5 (its
// own suites hold them), and the kit offers them there only when GorbHost says versions.
//   hub.versions // Map app -> Map name -> {next, list: [{n, label, pinned, at, appVersion, by, sum, doc}]}
// opts.siteVersions (the editor save flow, orb-os-net editor-save-site): the site's half answers the
// version routes as the site does since v1.9.5 — every save a version, the newest `current`, at most
// nine pins (the tenth refused 409 pins_full), `pinCap: 9` — and the share lock's studio doors:
// GET /design/info?id= and POST /design/lock?id= ({locked}), a save by id onto a locked design 409
// design_locked. hub.locks: Map design id -> {locked, saves, orbs}.
//
// opts.site: the site's half (orb-os-net site-journal) instead of the hub's, by its rules
// (ruling 42: an editor there only uses the owner's library; a new asset is added on the Assets
// page): no art bytes in a journal (an `upload` member is refused), every hash a journal names —
// its art map and the `orb-asset:` refs anywhere in it, base, steps and anchorDoc — must already
// be in the owner's library (hub.assets), else 400 {code: "missing-art", missing: [...]}; the body
// capped whole at 4 MB of changes plus 1 MB of anchor (base and anchorDoc count), 413; and the
// assets doors read-only: GET /assets with no query (the library's listing), GET /asset?sha256=
// (bytes), and no upload door (POST /asset answers 405).
// hub.held (orb-os-net v1.9.5): the art the site's pinned editor release carries itself (its
// templates' pictures and sounds), sha256 -> {prefix, bytes}: held by everyone, as stock art is.
// The listing names it as `held` (no row of the library), the asset door serves it, and a journal
// naming it is taken.
'use strict';
const crypto = require('crypto');
module.exports = function fakeHub(opts) {
  opts = opts || {};
  const drafts = new Map(), themes = new Map(), journals = new Map(), calls = [], assets = new Map(), versions = new Map(), held = new Map();
  // the site's design ids (orb-os-net W4b step 3), for an entry a save by id made: app -> name -> id
  const ids = new Map();
  const res = (status, body) => ({ ok: status < 300, status, json: async () => JSON.parse(JSON.stringify(body)), arrayBuffer: async () => new TextEncoder().encode(JSON.stringify(body)).buffer });
  const env = (data) => res(200, { ok: true, data });
  const no = (error) => res(400, { ok: false, error });
  const of = (m, app) => { if (!m.has(app)) m.set(app, new Map()); return m.get(app); };
  const sha = (t) => crypto.createHash('sha256').update(t).digest('hex');
  const HEX = /^[0-9a-f]{64}$/;
  // what /api/library/design serves for an entry, as bytes: the docHash is their sha256
  const servedOf = (app, name) => {
    const d = of(drafts, app).get(name), t = of(themes, app).get(name);
    return d ? JSON.stringify(d) : t && t.design ? JSON.stringify(t.design) : null;
  };
  const revOf = (app, name) => {
    const d = of(drafts, app).get(name), t = of(themes, app).get(name);
    return d ? d.saved.at : t ? t.at || 0 : 0;
  };
  const slotOf = (app, name) => { const m = of(journals, app); if (!m.has(name)) m.set(name, { jrev: 0, body: null, art: new Map() }); return m.get(name); };
  // v1.9.8: the replaced unsaved slot, kept until its expiry (hub.now(), a test may move it)
  const prevOf = (app) => { const P = hub.previous.get(app); if (P && P.expires <= hub.now()) { hub.previous.delete(app); return null; } return P || null; };
  const end = (app, name) => { const m = of(journals, app); if (m.has(name)) { const j = m.get(name); j.jrev++; j.body = null; j.art = new Map(); } };
  const refuse = (status, error, extra) => res(status, Object.assign({ ok: false, error }, extra || {}));
  const POINTER = /^(\/([^~/]|~[01])*)*$/;
  // journal.go's checkJournal, in short: the refusals a browser's journal can meet
  const checkJournal = (j, app, name) => {
    const KEYS = ['format', 'v', 'app', 'anchor', 'base', 'steps', 'art', 'at', 'anchorDoc', 'upload', 'jrev'];
    if (!j || typeof j !== 'object' || Array.isArray(j) || Object.keys(j).some((k) => !KEYS.includes(k))) return [400, 'that is not a journal'];
    if (j.format !== 'orb-journal' || j.v !== 1 || j.app !== app) return [400, 'that journal is not one this hub reads'];
    const a = j.anchor || {};
    if (Object.keys(a).some((k) => !['name', 'rev', 'docHash', 'from', 'appVersion', 'schema', 'baseHash'].includes(k))) return [400, 'that is not a journal'];
    if (a.name !== name || !HEX.test(a.baseHash || '') || !Number.isInteger(a.schema)) return [400, 'that journal names another design'];
    if (!(name ? /^(draft|theme)$/ : /^(blank|template:[A-Za-z0-9_.-]{1,64})$/).test(a.from || '')) return [400, 'that journal names a start it cannot have'];
    if (name ? !(a.rev > 0 && HEX.test(a.docHash || '')) : (a.rev !== 0 || a.docHash !== '')) return [400, 'that journal does not name the save it continues'];
    if (!j.base || typeof j.base !== 'object' || Array.isArray(j.base)) return [400, 'that journal has no base document'];
    if (!Array.isArray(j.steps)) return [400, 'that is not a journal'];
    if (j.steps.length > 2000) return [413, 'that journal is over the 2000 steps a journal may hold: save to the library'];
    if (name && j.anchorDoc !== undefined) return [400, 'that journal for an entry carries a starting document of its own'];
    if (!name && j.steps.length && (!j.anchorDoc || j.anchorDoc.format !== 'wc-design')) return [400, 'that journal for an unsaved design does not carry the document it started from'];
    let prev = a.baseHash, patch = 0;
    for (let i = 0; i < j.steps.length; i++) {
      const st = j.steps[i];
      if (!st || st.n !== i + 1 || st.before !== prev || !HEX.test(st.after || '') || !Array.isArray(st.ops) || !st.ops.length) return [400, 'that journal breaks its chain at step ' + (i + 1)];
      if (Object.keys(st).some((k) => !['n', 'at', 'before', 'after', 'ops'].includes(k))) return [400, 'that is not a journal'];
      for (const op of st.ops) {
        if (!op || Object.keys(op).some((k) => !['op', 'path', 'value'].includes(k)) || !['add', 'remove', 'replace'].includes(op.op) ||
          typeof op.path !== 'string' || !POINTER.test(op.path) || (op.path === '' && op.op !== 'replace') ||
          op.path.split('/').some((x) => ['__proto__', 'constructor', 'prototype'].includes(x.replace(/~1/g, '/').replace(/~0/g, '~'))) ||
          (op.op === 'remove') === ('value' in op)) return [400, 'that journal names a path outside the design at step ' + (i + 1)];
        patch += op.path.length + (op.value === undefined ? 0 : JSON.stringify(op.value).length) + 24;
      }
      prev = st.after;
    }
    if (patch > 4 << 20) return [413, 'that journal is over the 4 MB of changes a journal may hold: save to the library'];
    return null;
  };
  // versions.go's store, in short
  const KEPT = 10;
  const vsOf = (app, name) => { const m = of(versions, app); if (!m.has(name)) m.set(name, { next: 1, list: [] }); return m.get(name); };
  // the whole document, keys sorted at every depth (a replacer array of the top keys alone would drop
  // every nested key, and two different designs would read as a repeat)
  const canon = (v) => (Array.isArray(v) ? v.map(canon) : v && typeof v === 'object' ? Object.keys(v).sort().reduce((o, k) => { o[k] = canon(v[k]); return o; }, {}) : v);
  const sumOf = (d) => { const c = Object.assign({}, d); delete c.made; delete c.saved; return sha(JSON.stringify(canon(c))); };
  const cleanLabel = (raw) => String(raw || '').replace(/[^A-Za-z0-9._-]+/g, ' ').trim().slice(0, 60).trim();
  const allPinned = (V) => V.list.filter((v) => v.pinned).length >= KEPT;
  const PINNED = 'Every version is pinned: unpin one to keep more';
  // keep doc as the entry's next version: null when none was made (a repeat, or every one pinned)
  const addVersion = (app, name, doc, by, label) => {
    const V = vsOf(app, name), sum = sumOf(doc);
    // the hub keeps no repeat of its newest version; the site (siteVersions) makes one of every save
    if (label == null && !hub.siteVersions && V.list.length && V.list[0].sum === sum) return null;
    while (V.list.length >= KEPT) {
      const un = V.list.filter((v) => !v.pinned);
      if (!un.length) return null;
      const old = un.reduce((a, b) => (a.n < b.n ? a : b));
      V.list.splice(V.list.indexOf(old), 1);
    }
    const n = V.next++;
    const row = { n, label: label != null ? (cleanLabel(label) || 'Version ' + n) : '', pinned: label != null, at: hub.siteVersions ? Date.now() : ++hub.at, appVersion: doc.appVersion || '', by: label != null ? 'named' : by, sum, doc: JSON.parse(JSON.stringify(doc)) };
    V.list.unshift(row);
    return row;
  };
  const rowOut = (v) => { const o = Object.assign({}, v); delete o.doc; if (v.missing) o.missing = true; return o; };
  // a theme's name and design as the baker writes them: the header's name field (word 14,
  // 56 bytes) and the design the last three header words point at
  const readTheme = (b) => {
    const u = b instanceof Uint8Array ? b : new Uint8Array(b), dv = new DataView(u.buffer, u.byteOffset, u.byteLength);
    let end = 56; for (let i = 0; i < 56; i++) if (u[56 + i] === 0) { end = i; break; }
    const name = new TextDecoder().decode(u.subarray(56, 56 + end));
    const off = dv.getUint32(29 * 4, true), size = dv.getUint32(30 * 4, true);
    let design = null; try { design = size ? JSON.parse(new TextDecoder().decode(u.subarray(off, off + size))) : null; } catch (e) { design = null; }
    return { name, design, bytes: u.length };
  };
  const hub = {
    drafts, themes, journals, versions, calls, readTheme, sha, servedOf, assets, held, ids, site: !!opts.site,
    siteVersions: !!opts.siteVersions, locks: new Map(),
    journalStore: opts.journal !== false,   // false: a host with no journal routes (the site before its half)
    previous: new Map(), previousDoors: opts.previous, now: () => Date.now(),   // v1.9.8: Undo replace
    source: opts.source || { source: 'library', relation: 'same' },
    refuse: null,                       // a sentence: every save and keep answers with it
    at: 1000,
    entries(app) {
      const names = new Set([...of(drafts, app).keys(), ...of(themes, app).keys()]);
      return [...names].map((name) => {
        const d = of(drafts, app).get(name), t = of(themes, app).get(name);
        return {
          name, state: d && t ? 'changed' : t ? 'theme' : 'draft', at: Math.max(d ? d.saved.at : 0, t ? t.at || 0 : 0),
          design: of(ids, app).get(name),
          draft: d ? { name, at: d.saved.at, appVersion: d.appVersion, extra: d.saved.extra } : undefined,
          journal: (() => { const j = of(journals, app).get(name); return j && j.body && Array.isArray(j.body.steps) ? { steps: j.body.steps.length, at: j.body.at, jrev: j.jrev, anchor: j.body.anchor } : undefined; })(),
          theme: t ? { at: t.at || 0, stem: name.toLowerCase(), made_with: t.design ? t.design.appVersion : '', can_reopen: !!t.design, stale: t.stale || '', bytes: t.bytes || 0 } : undefined,
        };
      }).sort((a, b) => b.at - a.at);
    },
    async fetch(url, o) {
      calls.push(url);
      const u = new URL(url, 'http://hub'), app = u.searchParams.get('app'), name = u.searchParams.get('name');
      if (u.pathname === '/api/editor/source') return env(hub.source);
      if (hub.site && u.pathname === '/api/assets' && (o && o.method && o.method !== 'GET')) return refuse(405, 'GET only');
      if (hub.site && u.pathname === '/api/assets' && u.search) return no('the library listing takes no query');
      if (hub.site && u.pathname === '/api/assets') return env(Object.assign({ assets: [...assets.entries()].map(([h, a]) => ({ sha256: h, kind: 'picture', prefix: a.prefix, size: a.bytes.length, name: a.name })) }, held.size ? { held: [...held.keys()].sort() } : {}));
      if (hub.site && u.pathname === '/api/asset' && (!o || !o.method || o.method === 'GET')) {
        const a = assets.get(u.searchParams.get('sha256') || '') || held.get(u.searchParams.get('sha256') || '');
        return a ? { ok: true, status: 200, arrayBuffer: async () => a.bytes.buffer.slice(a.bytes.byteOffset, a.bytes.byteOffset + a.bytes.length), json: async () => ({}) } : refuse(404, 'no such image');
      }
      if (hub.site && u.pathname === '/api/asset') return refuse(405, 'GET only');
      if (!u.pathname.startsWith('/api/design/') && !u.pathname.startsWith('/api/library/')) return opts.rest ? opts.rest(url, o) : no('no route ' + u.pathname);
      // the share lock's studio doors (orb-os-net editor-save-site §2): the owner's own design by id
      if (hub.siteVersions && (u.pathname === '/api/design/info' || u.pathname === '/api/design/lock')) {
        const id = u.searchParams.get('id') || '', nm = [...of(ids, app || '').entries()].filter((x) => x[1] === id).map((x) => x[0])[0];
        if (nm === undefined) return refuse(404, 'No such design.');
        const L = hub.locks.get(id) || { locked: false, saves: 0, orbs: 0 };
        if (u.pathname === '/api/design/info') return env({ design: id, name: nm, locked: !!L.locked, saves: L.saves, orbs: L.orbs });
        let b = null; try { b = JSON.parse(o.body); } catch (e) { b = null; }
        if (!b || typeof b.locked !== 'boolean') return no('Send {"locked": true} or {"locked": false}.');
        hub.locks.set(id, Object.assign({}, L, { locked: b.locked }));
        return env({ locked: b.locked, saves: L.saves, orbs: L.orbs });
      }
      if (!/^[a-z0-9_-]{1,32}$/.test(app || '')) return no('expected ?app=<slug>');
      const ds = of(drafts, app), ts = of(themes, app);
      switch (u.pathname) {
        case '/api/design/save': {
          if (hub.refuse) return no(hub.refuse);
          let d; try { d = JSON.parse(o.body); } catch (e) { return no('that is not a design document'); }
          if (!d || d.format !== 'wc-design') return no('that is not a design document');
          if (d.app && d.app !== app) return no('that design is the ' + d.app + ' app’s, not ' + app + '’s');
          // the site's save by design id (orb-os-net v1.9.7, as library.ts keeps it): saveAs=1 is a
          // new design and never overwrites (409 with the nearest free name); id= beside rename=1 under
          // another name renames that design (its draft, theme, versions and journal move with it),
          // the new name free among the others; id= beside a changed name without it is a Save As
          // the share lock, before anything is written (a rename included), as library.ts refuses it
          const lk = hub.siteVersions && u.searchParams.has('id') && u.searchParams.get('saveAs') !== '1' ? hub.locks.get(u.searchParams.get('id')) : null;
          if (lk && lk.locked) return refuse(409, 'This design is locked so a change can\u2019t reach the people who have it by accident', { code: 'design_locked' });
          const byId = u.searchParams.has('id') || u.searchParams.get('saveAs') === '1';
          if (byId) {
            const im = of(ids, app), fold = (n) => String(n).toLowerCase();
            const openedName = u.searchParams.has('id') ? [...im.entries()].filter((x) => x[1] === u.searchParams.get('id')).map((x) => x[0])[0] : undefined;
            if (u.searchParams.has('id') && openedName === undefined && u.searchParams.get('saveAs') !== '1') return refuse(404, 'no such design');
            const renaming = openedName !== undefined && openedName !== name && u.searchParams.get('rename') === '1' && u.searchParams.get('saveAs') !== '1';
            const asNew = u.searchParams.get('saveAs') === '1' || (openedName !== name && !renaming);
            const holder = [...new Set([...ds.keys(), ...ts.keys()])].filter((n) => fold(n) === fold(name) && (asNew || n !== openedName))[0];
            if (holder !== undefined) {
              let k = 2, sug = name; const all = new Set([...ds.keys(), ...ts.keys()].map(fold));
              while (all.has(fold(sug))) sug = name + ' ' + k++;
              return refuse(409, 'you already have a design named “' + holder + '”', { taken: holder, suggest: sug });
            }
            if (renaming) {
              for (const m of [ds, ts, of(versions, app), of(journals, app)]) if (m.has(openedName)) { m.set(name, m.get(openedName)); m.delete(openedName); }
              im.set(name, im.get(openedName)); im.delete(openedName);
            }
            if (asNew) im.set(name, crypto.createHash('sha256').update(app + '/' + name + '/' + (++hub.at)).digest('base64').replace(/[^A-Za-z0-9]/g, 'x').slice(0, 22));
          }
          const rv = u.searchParams.get('rev');
          if (rv !== null && (ds.has(name) || ts.has(name)) && +rv !== revOf(app, name)) return refuse(409, '“' + name + '” was saved elsewhere since this design was opened', { at: revOf(app, name), code: 'saved-elsewhere' });
          const named = !hub.site && u.searchParams.get('version') === 'named';
          if (named && allPinned(vsOf(app, name))) return refuse(400, PINNED, { code: 'hub.refuse.every-version-is-pinned' });
          d.saved = { name, at: ++hub.at, extra: (d.saved && d.saved.extra) || undefined };
          ds.set(name, d);
          if (!hub.site || hub.siteVersions) addVersion(app, name, d, 'save', named ? u.searchParams.get('label') || '' : null);
          end(app, name);
          if (u.searchParams.get('unsaved') === '1') end(app, '');
          // the site answers a save by design id with the id it wrote (orb-os-net W4b step 3)
          const did = byId ? of(ids, app).get(name) : null;
          return env(Object.assign({ name, rev: d.saved.at, docHash: sha(servedOf(app, name)) }, did ? { design: did } : {}));
        }
        case '/api/library/entries':
          return env(hub.entries(app));
        case '/api/library/design': {
          const d = ds.get(name), t = ts.get(name);
          if (d && !(u.searchParams.get('from') === 'theme' && t)) return res(200, d);
          if (t && t.design) return res(200, t.design);
          return no(t ? 'this theme carries no design, so it cannot be reopened' : 'no “' + name + '” in the ' + app + ' library on this hub');
        }
        case '/api/library/keep': {
          if (hub.refuse) return no(hub.refuse);
          const t = readTheme(o.body);
          ts.set(t.name, { design: t.design, stale: '', bytes: t.bytes, at: ++hub.at });
          if (u.searchParams.get('fold') !== '0') { ds.delete(t.name); end(app, t.name); if (!hub.site && t.design) addVersion(app, t.name, t.design, 'send', null); }
          return env({ name: t.name, rev: revOf(app, t.name) });
        }
        case '/api/library/forget': {
          if (!ds.has(name) && !ts.has(name)) return no('no “' + name + '” in the ' + app + ' library on this hub');
          ds.delete(name);
          if (u.searchParams.get('what') === 'all') { ts.delete(name); of(versions, app).delete(name); }
          of(journals, app).delete(name);
          return env({ name });
        }
        case '/api/library/versions':
        case '/api/library/version/save':
        case '/api/library/version/get':
        case '/api/library/version/label':
        case '/api/library/version/put':
        case '/api/library/version/delete': {
          if (hub.site && !hub.siteVersions) return refuse(404, 'no route ' + u.pathname);
          if (hub.versionsDown) return res(503, { ok: false, error: 'the hub is busy' });
          if (!name) return no('a design needs a name');
          const V = vsOf(app, name), op = u.pathname.split('/').pop();
          if (op === 'versions' && hub.siteVersions) return env({ versions: V.list.map(rowOut).sort((a, b) => b.n - a.n).map((r, i) => Object.assign(r, { current: i === 0, version: true })), cap: KEPT, pinCap: KEPT - 1 });
          if (op === 'versions') return env({ versions: V.list.map(rowOut).sort((a, b) => b.n - a.n), cap: KEPT });
          if (op === 'save') {
            const served = servedOf(app, name);
            if (!ds.has(name) && !ts.has(name)) return no('no “' + name + '” in the ' + app + ' library on this hub');
            if (served === null) return no('“' + name + '” has no design to keep as a version');
            if (allPinned(V)) return refuse(400, PINNED, { code: 'hub.refuse.every-version-is-pinned' });
            return env(rowOut(addVersion(app, name, JSON.parse(served), 'named', u.searchParams.get('label') || '')));
          }
          const raw = u.searchParams.get('n'), n = /^[1-9][0-9]*$/.test(raw || '') ? +raw : 0;
          if (!n) return no('expected ?n=<version number>');
          const v = V.list.find((x) => x.n === n);
          if (!v) return no('there is no version ' + n + ' of “' + name + '”');
          if (op === 'get') return v.missing ? no('version ' + n + ' is listed but its file is missing: delete it from the list') : res(200, v.doc);
          if (op === 'delete') { V.list.splice(V.list.indexOf(v), 1); return env({ versions: V.list.map(rowOut), cap: KEPT }); }
          if (op === 'put') {
            let d; try { d = JSON.parse(o.body); } catch (e) { return no('that is not a design document'); }
            if (!d || d.format !== 'wc-design') return no('that is not a design document');
            if (d.app && d.app !== app) return no('that design is the ' + d.app + ' app’s, not ' + app + '’s');
            Object.assign(v, { doc: d, at: ++hub.at, appVersion: d.appVersion || '', sum: sumOf(d), missing: false });
            return env(rowOut(v));
          }
          const hasLabel = u.searchParams.has('label'), pin = u.searchParams.get('pinned');
          if ((pin !== null && pin !== '0' && pin !== '1') || (!hasLabel && pin === null)) return no('expected &label=<name> or &pinned=1|0');
          if (hub.siteVersions && !v.pinned && (pin === '1' || (hasLabel && pin === null && !v.label)) && V.list.filter((x) => x.pinned).length >= KEPT - 1) {
            return refuse(409, 'Unpin a version first: one place is kept for your next save.', { code: 'pins_full', words: 'session.pins-full', vars: {} });
          }
          if (hasLabel) {
            const l = cleanLabel(u.searchParams.get('label'));
            if (!l) return no('a version\'s name needs at least one letter or number');
            if (!v.label) v.pinned = true;
            v.label = l;
          }
          if (pin !== null) v.pinned = pin === '1';
          return env(rowOut(v));
        }
        case '/api/library/journal/set-aside':
        case '/api/library/journal/bring-back': {
          // v1.9.8 (docs/specs/v198-undo-replace-site.md): the replaced unsaved slot, kept 24 h.
          // opts.previous === false is a host without these doors (an older site): no route.
          if (!hub.journalStore || hub.previousDoors === false) return no('no route ' + u.pathname);
          if (name) return no('only an unsaved new design is kept when it is replaced');
          const U = slotOf(app, ''), P = prevOf(app);
          const headOut = (x) => x ? { steps: x.body.steps.length, at: x.body.at, expires: x.expires, from: x.body.anchor.from } : null;
          if (u.pathname === '/api/library/journal/set-aside') {
            if (!U.body || !U.body.steps.length) return env({ jrev: U.jrev, previous: headOut(P) });
            const kept = { body: U.body, art: U.art, expires: hub.now() + 24 * 3600 * 1000 };
            hub.previous.set(app, kept);
            end(app, '');
            return env({ jrev: slotOf(app, '').jrev, previous: headOut(kept) });
          }
          if (!P) return refuse(404, 'the design you replaced is not kept any more', { code: 'no-previous' });
          const swap = U.body && U.body.steps.length ? { body: U.body, art: U.art, expires: hub.now() + 24 * 3600 * 1000 } : null;
          U.jrev++; U.body = Object.assign({}, P.body, { jrev: U.jrev }); U.art = P.art;
          if (swap) hub.previous.set(app, swap); else hub.previous.delete(app);
          return env({ jrev: U.jrev, steps: U.body.steps.length, at: U.body.at, previous: headOut(swap) });
        }
        case '/api/library/journal':
        case '/api/library/journal/put':
        case '/api/library/journal/clear': {
          if (!hub.journalStore) return no('no route ' + u.pathname);
          if (hub.journalDown) return res(503, { ok: false, error: 'the hub is busy' });
          const slot = name || '', J = slotOf(app, slot);
          if (u.pathname === '/api/library/journal' && !slot && u.searchParams.get('previous') === '1' && hub.previousDoors !== false) {
            const P = prevOf(app);
            return env({ store: 'journal@1', slot: 'previous', design: null, name: '', jrev: 0, steps: P ? P.body.steps.length : 0, at: P ? P.body.at : null,
              expires: P ? P.expires : null, anchor: null, journal: null });
          }
          if (u.pathname === '/api/library/journal') {
            const served = slot ? servedOf(app, slot) : null;
            const b = J.body;
            return env({ store: 'journal@1', design: null, name: slot, jrev: J.jrev, steps: b && Array.isArray(b.steps) ? b.steps.length : 0, bytes: b ? JSON.stringify(b).length : 0, at: b ? b.at : null,
              anchor: served ? Object.assign({ n: 0, rev: revOf(app, slot) }, hub.site ? {} : { docHash: sha(served) }) : null,
              journal: b && u.searchParams.get('head') !== '1' ? b : null,
              art: b && u.searchParams.get('head') !== '1' && !hub.site ? Object.fromEntries(J.art) : undefined });
          }
          if (u.pathname === '/api/library/journal/clear') { end(app, slot); return env({ jrev: slotOf(app, slot).jrev }); }
          if (hub.journalRefuse) return refuse(hub.journalRefuse.status, hub.journalRefuse.error, hub.journalRefuse.extra);
          const seen = u.searchParams.get('jrev');
          if (!/^[0-9]{1,15}$/.test(seen || '')) return no('expected jrev=<the journal\'s revision>');
          if (hub.site && Buffer.byteLength(o.body) > 5 << 20) return refuse(413, 'that journal holds more than the 4 MB of changes one may keep: save to library');
          let j; try { j = JSON.parse(o.body); } catch (e) { return no('that is not a journal'); }
          if (hub.site && j && 'upload' in j) return no('a journal carries no art: upload it through the library first');
          const bad = checkJournal(j, app, slot);
          if (bad) return refuse(bad[0], bad[1], { code: bad[0] === 413 ? 'cap' : 'bad' });
          if (+seen !== J.jrev) return refuse(409, 'these changes are being kept by another window', { jrev: J.jrev, code: 'jrev' });
          if (slot) {
            const served = servedOf(app, slot);
            if (served === null) return refuse(409, '“' + slot + '” is no longer in the ' + app + ' library on this hub', { code: 'gone' });
            if (j.anchor.rev !== revOf(app, slot) || (!hub.site && j.anchor.docHash !== sha(served))) return refuse(409, '“' + slot + '” was saved elsewhere after these changes were made', { rev: revOf(app, slot), code: 'saved-elsewhere' });
          }
          if (hub.site) {
            // the site's membership rule, checked as it is inside the write's lock: every hash named
            const named = new Set(Object.keys(j.art && typeof j.art === 'object' ? j.art : {}));
            const walk = (v) => { if (typeof v === 'string') { const m = /^orb-asset:([0-9a-f]{64})$/.exec(v); if (m) named.add(m[1]); } else if (v && typeof v === 'object') for (const k of Object.keys(v)) walk(v[k]); };
            walk(j);
            const missing = [...named].filter((h) => !assets.has(h) && !held.has(h)).sort();
            if (missing.length) return refuse(400, 'a picture or sound these changes use is not in your library: save to library to keep it', { code: 'missing-art', missing: missing.slice(0, 64) });
          }
          const art = new Map(J.art);
          for (const [h, b64] of Object.entries(j.upload || {})) {
            if (!j.art || !j.art[h] || sha(Buffer.from(b64, 'base64')) !== h) return no('a picture or sound arrived as other bytes than its hash');
            art.set(h, b64);
          }
          for (const h of Object.keys(j.art || {})) if (!hub.site && !art.has(h)) return refuse(400, 'the hub does not hold a picture or sound these changes use', { code: 'missing-art', missing: h });
          for (const h of [...art.keys()]) if (!(j.art || {})[h]) art.delete(h);
          delete j.upload;
          J.jrev++; j.jrev = J.jrev; J.body = j; J.art = art;
          return env({ jrev: J.jrev, steps: j.steps.length, bytes: o.body.length });
        }
      }
      return no('no route ' + u.pathname);
    },
  };
  return hub;
};
