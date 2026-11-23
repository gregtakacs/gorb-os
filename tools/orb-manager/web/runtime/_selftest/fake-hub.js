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
//
// The autosave journal (clock-bench-phase1-design §3.6, P1-8a) keeps journal.go's rules: the
// put's body is the journal, one writer by jrev (409 {jrev}), an entry's anchor must be its
// save (409 {rev}), the caps 413, the unsaved slot's starting document on every write, art the
// store does not hold refused, a save / keep / clear ending a journal and moving jrev on,
// forget removing it. opts.journal === false answers the routes as a host without them.
//
// opts.site: the site's half (orb-os-net site-journal) instead of the hub's, by its rules
// (ruling 42: an editor there only uses the owner's library; a new asset is added on the Assets
// page): no art bytes in a journal (an `upload` member is refused), every hash a journal names —
// its art map and the `orb-asset:` refs anywhere in it, base, steps and anchorDoc — must already
// be in the owner's library (hub.assets), else 400 {code: "missing-art", missing: [...]}; the body
// capped whole at 4 MB of changes plus 1 MB of anchor (base and anchorDoc count), 413; and the
// assets doors read-only: GET /assets with no query (the library's listing), GET /asset?sha256=
// (bytes), and no upload door (POST /asset answers 405).
'use strict';
const crypto = require('crypto');
module.exports = function fakeHub(opts) {
  opts = opts || {};
  const drafts = new Map(), themes = new Map(), journals = new Map(), calls = [], assets = new Map();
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
    drafts, themes, journals, calls, readTheme, sha, servedOf, assets, site: !!opts.site,
    journalStore: opts.journal !== false,   // false: a host with no journal routes (the site before its half)
    source: opts.source || { source: 'library', relation: 'same' },
    refuse: null,                       // a sentence: every save and keep answers with it
    at: 1000,
    entries(app) {
      const names = new Set([...of(drafts, app).keys(), ...of(themes, app).keys()]);
      return [...names].map((name) => {
        const d = of(drafts, app).get(name), t = of(themes, app).get(name);
        return {
          name, state: d && t ? 'changed' : t ? 'theme' : 'draft', at: Math.max(d ? d.saved.at : 0, t ? t.at || 0 : 0),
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
      if (hub.site && u.pathname === '/api/assets') return env({ assets: [...assets.entries()].map(([h, a]) => ({ sha256: h, kind: 'picture', prefix: a.prefix, size: a.bytes.length, name: a.name })) });
      if (hub.site && u.pathname === '/api/asset' && (!o || !o.method || o.method === 'GET')) {
        const a = assets.get(u.searchParams.get('sha256') || '');
        return a ? { ok: true, status: 200, arrayBuffer: async () => a.bytes.buffer.slice(a.bytes.byteOffset, a.bytes.byteOffset + a.bytes.length), json: async () => ({}) } : refuse(404, 'no such image');
      }
      if (hub.site && u.pathname === '/api/asset') return refuse(405, 'GET only');
      if (!u.pathname.startsWith('/api/design/') && !u.pathname.startsWith('/api/library/')) return opts.rest ? opts.rest(url, o) : no('no route ' + u.pathname);
      if (!/^[a-z0-9_-]{1,32}$/.test(app || '')) return no('expected ?app=<slug>');
      const ds = of(drafts, app), ts = of(themes, app);
      switch (u.pathname) {
        case '/api/design/save': {
          if (hub.refuse) return no(hub.refuse);
          let d; try { d = JSON.parse(o.body); } catch (e) { return no('that is not a design document'); }
          if (!d || d.format !== 'wc-design') return no('that is not a design document');
          if (d.app && d.app !== app) return no('that design is the ' + d.app + ' app’s, not ' + app + '’s');
          const rv = u.searchParams.get('rev');
          if (rv !== null && (ds.has(name) || ts.has(name)) && +rv !== revOf(app, name)) return refuse(409, '“' + name + '” was saved elsewhere since this design was opened', { at: revOf(app, name), code: 'saved-elsewhere' });
          d.saved = { name, at: ++hub.at, extra: (d.saved && d.saved.extra) || undefined };
          ds.set(name, d);
          end(app, name);
          if (u.searchParams.get('unsaved') === '1') end(app, '');
          return env({ name, rev: d.saved.at, docHash: sha(servedOf(app, name)) });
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
          if (u.searchParams.get('fold') !== '0') { ds.delete(t.name); end(app, t.name); }
          return env({ name: t.name, rev: revOf(app, t.name) });
        }
        case '/api/library/forget': {
          if (!ds.has(name) && !ts.has(name)) return no('no “' + name + '” in the ' + app + ' library on this hub');
          ds.delete(name);
          if (u.searchParams.get('what') === 'all') ts.delete(name);
          of(journals, app).delete(name);
          return env({ name });
        }
        case '/api/library/journal':
        case '/api/library/journal/put':
        case '/api/library/journal/clear': {
          if (!hub.journalStore) return no('no route ' + u.pathname);
          if (hub.journalDown) return res(503, { ok: false, error: 'the hub is busy' });
          const slot = name || '', J = slotOf(app, slot);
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
            const missing = [...named].filter((h) => !assets.has(h)).sort();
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
