#!/usr/bin/env node
// theme@1/session (theme-editor-kit-plan K2, K9): the OS's session, driven by a small made-up
// app ("tint": a colour and a size) rather than the clock, so nothing clock-shaped can hide in
// it. History with bursts, no autosave, per-app slugs, the app's library on the hub (K10,
// fake-hub.js: drafts, themes, unsent changes, opening at the newest design, discarding,
// forgetting, ?entry=, Rebake all), the move of a browser's old designs, the hub's word on
// the orb's release, the design envelope with its migrations and refusals, the older-design
// note, opening a design file, an .orbtheme's design and the hub's Edit door, and a site's
// stale-editor hand-off: a save refused with a newer version carried through sessionStorage into
// the reloaded editor (orb-os-net §6.5).
//
//   node headless-session.test.js
'use strict';
const path = require('path');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
setTimeout(() => { console.log('FAIL timed out (' + checked + ' checks run)'); process.exit(1); }, 20000);

// the window: a browser store that can be made to refuse, an address, and the hub
const store = new Map(); let refuse = false;
const sstore = new Map(); let ssRefuse = false, replaced = [];
global.window = globalThis;
global.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { if (refuse) { const e = new Error('full'); e.name = 'QuotaExceededError'; throw e; } store.set(k, String(v)); },
  removeItem: (k) => { store.delete(k); },
};
global.sessionStorage = {
  getItem: (k) => (sstore.has(k) ? sstore.get(k) : null),
  setItem: (k, v) => { if (ssRefuse) { const e = new Error('full'); e.name = 'QuotaExceededError'; throw e; } sstore.set(k, String(v)); },
  removeItem: (k) => { sstore.delete(k); },
};
global.location = { origin: 'http://hub', search: '', pathname: '/', replace: (u) => { replaced.push(String(u)); } };
let hub = null;
// a status line by the entry that said it (clock-bench-phase1-design §4.2): the suite matches
// keys, not words, so a rewording or a translation never breaks it
const said = (line) => globalThis.OrbStudio.words.keyOf(line);
const fakeHub = require(path.join(__dirname, 'fake-hub.js'));
let fh = fakeHub({ rest: (url, o) => hub(url, o) });
global.fetch = async (url, o) => fh.fetch(url, o);
const ON_HUB = '/editor/192.0.2.7/tint/';
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// the words lookup and the kit's words, loaded first as host@1/page.html loads them
require(require('path').join(__dirname, '..', 'ui@1', 'words.js'));
require(require('path').join(__dirname, '..', 'studio@1', 'words.en.js'));
require(path.join(__dirname, '..', 'theme@1', 'session.js'));

// the made-up app: two fields are its design; `sel` is view state that history ignores
const mk = (opts) => {
  const app = { state: { color: 'red', size: 10, name: '', sel: null, status: '' }, applied: [], downloads: [], schema: 1, steps: {} };
  app.set = (p) => Object.assign(app.state, p);
  app.ses = OrbTheme.session(Object.assign({
    slug: 'tint',
    keys: () => ['color', 'size', 'name'],
    state: () => app.state, set: app.set,
    ready: () => true,
    say: (t) => { app.state.status = t; },
    restore: (snap, text) => app.set(Object.assign({}, snap, { status: text })),
    burstMs: () => -1,
    schema: () => app.schema, migrate: () => app.steps,
    content: async (withArt) => ({ color: app.state.color, size: app.state.size, name: app.state.name, art: withArt, assets: withArt ? [{ id: 'a1' }] : [] }),
    apply: (o, from) => { if (!o.color) return 'that design has no tint in it'; app.applied.push(from); app.set({ color: o.color, size: o.size, name: o.name || '' }); return null; },
    download: (blob, name) => app.downloads.push({ blob, name }),
  }, opts || {}));
  return app;
};
const edit = (app, p) => { app.set(p); app.ses.track(); };

(async () => {
  // ---- history
  {
    const a = mk();
    a.ses.track();
    edit(a, { color: 'blue' }); edit(a, { size: 12 });
    ok(a.ses.undoStack.length === 2, 'two edits, two undo steps', a.ses.undoStack.length);
    edit(a, { sel: 'x' });
    ok(a.ses.undoStack.length === 2, 'a change outside the named keys is not a step');
    a.ses.undo();
    ok(a.state.size === 10 && a.state.color === 'blue' && said(a.state.status) === 'session.undone', 'undo puts the last step back', JSON.stringify(a.state));
    a.ses.track();
    a.ses.undo();
    ok(a.state.color === 'red' && said(a.state.status) === 'session.undone-back-to-where-this-session', 'and says when it reaches the start', a.state.status);
    a.ses.track();
    a.ses.redo(); a.ses.track();
    ok(a.state.color === 'blue' && a.ses.redoStack.length === 1, 'redo walks forward');
    edit(a, { size: 30 });
    ok(!a.ses.redoStack.length, 'a new edit drops the redo branch');
    a.ses.restart(); a.ses.undo();
    ok(said(a.state.status) === 'session.nothing-to-undo', 'a restart empties the history', a.state.status);
    // a burst: edits inside the window are one step
    const b = mk({ burstMs: () => 60000 });
    b.ses.track(); edit(b, { size: 1 }); edit(b, { size: 2 }); edit(b, { size: 3 });
    ok(b.ses.undoStack.length === 1, 'a burst of edits is one undo step', b.ses.undoStack.length);
    // the depth is bounded
    const c = mk({ undoMax: () => 3 });
    c.ses.track(); for (let i = 0; i < 6; i++) edit(c, { size: i });
    ok(c.ses.undoStack.length === 3, 'history keeps only the depth it is given', c.ses.undoStack.length);
  }

  // ---- no autosave (K9): edits write nothing to this browser, and boot drops the old copy
  {
    store.clear();
    store.set('wc.session.tint', JSON.stringify({ v: 1, at: 1, color: 'green' }));
    const a = mk();
    a.ses.track(); edit(a, { color: 'green', name: 'Mine' });
    await wait(800);
    ok(store.size === 1 && !('save' in a.ses) && !('load' in a.ses), 'an edit writes nothing to the browser, and there is no autosave to call');
    await a.ses.boot();
    ok(!store.has('wc.session.tint'), 'boot drops the session a browser kept before K9');
    location.search = '?app=clock';
    const other = mk();
    ok(other.ses.slug() === 'clock' && other.ses.mineKey() === 'wc.mine.clock', '?app= names the app');
    location.search = '?app=../evil';
    ok(mk().ses.slug() === 'tint', 'and a slug that is not one falls back to the host’s');
    location.search = '';
  }

  // ---- the library, on the hub (K10)
  {
    store.clear();
    const G = require(path.join(__dirname, '..', 'baker@1', 'orbtheme-baker.js'));
    const bake = (name, design) => G.writeBundle3({ name, design: design ? new TextEncoder().encode(JSON.stringify(design)) : undefined,
      sections: [{ slug: 'tint', elements: [], scalars: {}, sprites: [], art: new Uint8Array(16) }] }).bytes;
    const off = mk();
    ok(!(await off.ses.saveDraft({ name: 'One', doc: { format: 'wc-design' } })) && said(off.state.status) === 'session.not-saved-offhub', 'off the hub a save says where the library lives', off.state.status);
    ok(!(await off.ses.boot()) && !off.ses.library().length, 'and boot reads nothing');
    location.pathname = ON_HUB;
    const doc = (color, ver) => ({ format: 'wc-design', schema: 1, app: 'tint', appVersion: ver || 'v1.3.0', color, size: 5, assets: [{ id: 'a1', dataUrl: 'data:,x' }] });
    const a = mk();
    ok(await a.ses.saveDraft({ name: 'One', doc: doc('teal'), dial: 'round' }) && said(a.state.status) === 'session.saved-as-a-draft', 'a design is saved to the library as a draft', a.state.status);
    // v1.9.7 (on purpose): a page's saves are of the design on it, and one saved under another
    // entry's name is a rename of its own; other designs are other pages here
    await mk().ses.saveDraft({ name: 'Two', doc: doc('plum') });
    await a.ses.saveDraft({ name: 'One', doc: doc('gold'), dial: 'square' });
    const l = a.ses.library();
    ok(l.length === 2 && l[0].name === 'One' && l[0].state === 'draft' && l[0].dial === 'square', 'a save under a draft’s name replaces it, newest first, with the app’s listing extras', JSON.stringify(l.map((e) => [e.name, e.state, e.dial])));
    ok(fh.drafts.get('tint').get('One').assets[0].dataUrl === 'data:,x', 'the hub holds the draft with its art');
    // a theme on the shelf, and a draft saved under its name: one entry, with unsent changes
    fh.themes.get('tint').set('Reef', { design: doc('coral', 'v1.2.0+1111111'), at: 5 });
    const rf = mk(); await rf.ses.libraryRefresh();
    await rf.ses.saveDraft({ name: 'Reef', doc: doc('navy') });
    const reef = rf.ses.libraryEntry('Reef');
    ok(reef && reef.state === 'changed' && said(rf.state.status) === 'session.saved-as-unsent-changes', 'a draft under a theme’s name is that theme’s unsent changes', rf.state.status);
    // v1.9.7: the page that saved “One” renaming it onto “Two” asks first, and writes nothing unasked
    let clash = null;
    const one = mk({ renamePrompt: (o) => { clash = o; return Promise.resolve(null); } });
    await one.ses.libraryRefresh();
    ok(await one.ses.openEntry('One') && !(await one.ses.saveDraft({ name: 'two', doc: doc('plum') })) && clash && clash.suggest === 'two 2' &&
      said(one.state.status) === 'session.not-saved-name-kept' && fh.drafts.get('tint').get('Two').color === 'plum',
      'on a hub, renaming the entry on screen onto another entry’s name (any case) asks, and a No writes nothing', JSON.stringify(clash && clash.suggest) + ' ' + one.state.status);
    ok(!(await one.ses.saveDraft({ name: 'Two', doc: doc('plum') }, true)) && one.ses.saveRefused === 'name-held' && clash.suggest === 'two 2' &&
      said(one.state.status) === 'session.not-saved-name-held', 'a send’s quiet save asks nothing: it refuses, and says the send stops on it', one.state.status);
    ok(await one.ses.saveDraft({ name: 'One b', doc: doc('gold') }) && fh.drafts.get('tint').has('One') && fh.drafts.get('tint').has('One b') &&
      one.state.status === 'Saved “One b” to the library. “One” is still there under its old name.' && one.ses.savedName() === 'One b',
      'a hub files by name: a rename is saved under the new name and says the old entry stays', one.state.status);
    fh.drafts.get('tint').delete('One b');
    const b = mk(); await b.ses.boot();
    ok(b.ses.library().length === 3, 'another page of the same app sees the same library');
    b.ses.track(); edit(b, { size: 6 }); edit(b, { size: 7 });
    ok(await b.ses.openEntry('Reef') && b.state.color === 'navy' && b.applied[0] === 'the library' && !b.ses.undoStack.length && b.ses.snap === null, 'an entry opens at its newest design, its unsent changes, and its history starts there', b.state.color);
    ok(await b.ses.forgetEntry('Reef', 'draft') && b.ses.libraryEntry('Reef').state === 'theme' && said(b.state.status) === 'session.discarded-the-unsent-changes-to-nm', 'Discard changes leaves the theme as it was baked', b.state.status);
    window.__ORB_APP = { slug: 'tint', version: 'v1.3.0+6a5c661' };
    ok(await b.ses.openEntry('Reef') && b.state.color === 'coral' && said(b.state.status) === 'session.opened-what-made-with-slug-lastmade', 'a theme an older editor made opens with the update note', b.state.status);
    ok(await b.ses.openEntry('One') && said(b.state.status) === 'session.opened-nm-from-the-library', 'and one this release made just says it opened', b.state.status);
    ok(!(await b.ses.openEntry('Nope')) && said(b.state.status) === 'session.could-not-open-nm-why', 'a name the hub does not hold says so', b.state.status);
    await a.ses.forgetEntry('Two', 'all');
    ok(!a.ses.libraryEntry('Two') && said(a.state.status) === 'session.removed-nm-from-the-library', 'Delete takes the entry out of the library');
    fh.refuse = 'the hub has no writable library directory to keep designs in';
    ok(!(await a.ses.saveDraft({ name: 'Three', doc: doc('red') })) && said(a.state.status) === 'session.not-saved-why', 'a refused save says so in the hub’s words', a.state.status);
    fh.refuse = null;
    // ---- S3b: the hub's name rules, asked before the post so a bad name is a sentence,
    // not a failed save (sitelimits.go's checkThemeName, mirrored here).
    {
      const CHARS = "a design's name can use only letters (A\u2013Z, a\u2013z), numbers, spaces, dots, underscores and dashes";
      ok(a.ses.checkName('One') === null, 'a name the library already holds exactly is never refused', String(a.ses.checkName('One')));
      ok(a.ses.checkName('one') !== null && /under another spelling of its name$/.test(a.ses.checkName('one')),
        'a name that differs only by case collides with the design already on the stem', a.ses.checkName('one'));
      for (const good of ['Scope', 'My Design_1', 'a.b-c', 'Reef by @pilch'])
        ok(a.ses.checkName(good) === null, 'a basic name is accepted: ' + good, String(a.ses.checkName(good)));
      for (const bad of ['R\u00e9ef', 'emoji \ud83d\udd25', 'a/b', 'semi;colon', '<script>', '   ', ''])
        ok(a.ses.checkName(bad) === (bad.trim() ? CHARS : 'a design needs a name'),
          'a name outside the basic characters is refused before the post: ' + JSON.stringify(bad), String(a.ses.checkName(bad)));
      ok(a.ses.checkName('Reef by @pilch') === null && a.ses.checkName('Reef by @A') !== null
        && a.ses.checkName('Reef by @A') === CHARS && a.ses.checkName(' by @pilch') === CHARS,
        'a shared name is its plain part plus a handle-shaped author', String(a.ses.checkName('Reef by @A')));
      ok(!(await a.ses.saveDraft({ name: 'R\u00e9ef', doc: doc('rose') })) && said(a.state.status) === 'session.not-saved-bad',
        'and such a name never reaches the hub', a.state.status);
      ok(a.ses.libraryEntry('R\u00e9ef') === null && fh.drafts.get('tint').has('One'),
        'the library is exactly what it was before that save', JSON.stringify(a.ses.library().map((e) => e.name)));
    }
    // ---- fu2-4: a name the library already holds that breaks the rule is a dead end no more:
    // the save offers a rename pre-filled with a cleaned, unique suggestion, and posts the
    // normal save under the new name. A bad name the library does not hold keeps S3b's refusal.
    {
      const CHARS = "a design's name can use only letters (A\u2013Z, a\u2013z), numbers, spaces, dots, underscores and dashes";
      const seed = (name, color) => { const d = doc(color); d.saved = { name, at: 1, extra: {} }; fh.drafts.get('tint').set(name, d); };
      seed('caf\u00e9 \u2728', 'rose'); seed('Cafe', 'foam');
      await a.ses.libraryRefresh();
      let asked = null, nPrompt = 0;
      const p = mk({ renamePrompt: (o) => { asked = o; nPrompt++; return Promise.resolve(o.suggest); } });
      await p.ses.libraryRefresh();
      ok(p.ses.renameSuggest('caf\u00e9 \u2728').toLowerCase() === 'cafe 2',
        'the held bad name suggests the cleaned one, suffixed past the case-fold clash', p.ses.renameSuggest('caf\u00e9 \u2728'));
      ok(p.ses.checkName(p.ses.renameSuggest('caf\u00e9 \u2728')) === null, 'and the suggestion is one the hub accepts');
      ok(p.ses.renameSuggest('N\u00f6el \u2728') === 'Noel', 'accents fold, no-mapping symbols drop', p.ses.renameSuggest('N\u00f6el \u2728'));
      ok(p.ses.renameSuggest('a/b') === 'a b', 'a separator is a word boundary', p.ses.renameSuggest('a/b'));
      ok(p.ses.renameSuggest('\u2728 \u2728') === 'design', 'a name with nothing left falls back to the default', p.ses.renameSuggest('\u2728 \u2728'));
      ok(p.ses.renameSuggest('... x ...') === 'x', 'spaces and periods trim from both ends', p.ses.renameSuggest('... x ...'));
      ok(!(await p.ses.saveDraft({ name: 'R\u00e9ef', doc: doc('rose') })) && said(p.state.status) === 'session.not-saved-bad',
        'a bad name the library does not hold keeps the plain refusal', p.state.status);
      ok(nPrompt === 0, 'and no prompt stood behind it', nPrompt);
      ok(await p.ses.saveDraft({ name: 'caf\u00e9 \u2728', doc: doc('fern') }) && said(p.state.status) === 'session.renamed-and-saved-as-a-draft',
        'the held bad name is offered the rename instead', p.state.status);
      ok(nPrompt === 1 && asked && asked.from === 'caf\u00e9 \u2728', 'the prompt was asked once, for the name it holds', JSON.stringify(asked));
      ok(fh.drafts.get('tint').get('cafe 2') && fh.drafts.get('tint').has('caf\u00e9 \u2728'),
        'the save posted under the new name and the old entry stands until it is deleted',
        JSON.stringify([...fh.drafts.get('tint').keys()]));
      const q = mk({ renamePrompt: () => Promise.resolve(null) });
      await q.ses.libraryRefresh();
      const nBefore = fh.drafts.get('tint').size;
      ok(!(await q.ses.saveDraft({ name: 'caf\u00e9 \u2728', doc: doc('x') })) && said(q.state.status) === 'session.rename-cancelled-nothing-saved',
        'cancelling saves nothing and says so without an error', q.state.status);
      ok(fh.drafts.get('tint').size === nBefore, 'and the hub did not hear about it', fh.drafts.get('tint').size);
      let cQuiet = 0;
      const s = mk({ renamePrompt: () => { cQuiet++; return Promise.resolve(null); } });
      await s.ses.libraryRefresh();
      ok(!(await s.ses.saveDraft({ name: 'caf\u00e9 \u2728', doc: doc('rose') }, true)) && cQuiet === 0 && !/^session\.not-saved-/.test(said(s.state.status)),
        'Send to orb\u2019s quiet step keeps the silent refusal: no modal mid-send', cQuiet);
      const r = mk({ renamePrompt: (o) => Promise.resolve(o.suggest + ' ') });
      await r.ses.libraryRefresh();
      ok(await r.ses.saveDraft({ name: 'caf\u00e9 \u2728', doc: doc('moss') }) && fh.drafts.get('tint').has('cafe 3'),
        'an edited suggestion is trimmed and saved as typed', JSON.stringify([...fh.drafts.get('tint').keys()]));
      const g = mk({ renamePrompt: () => Promise.resolve('\u2728') });
      await g.ses.libraryRefresh();
      ok(!(await g.ses.saveDraft({ name: 'caf\u00e9 \u2728', doc: doc('moss') })) && said(g.state.status) === 'session.not-saved-bad',
        'a prompt answered with a name the rule refuses is the old refusal', g.state.status);
    }
    // ?entry= opens that entry once the library is read
    location.search = '?entry=One';
    const e = mk(); await e.ses.boot();
    ok(e.state.color === 'gold' && e.applied[0] === 'the library', '?entry= opens the entry the Themes tab pressed Edit on', e.state.color);
    location.search = '';
    // a browser's designs from before K9 move into the library as drafts, then the key goes
    store.set('wc.mine.tint', JSON.stringify([{ name: 'Old', at: 5, doc: doc('olive'), dial: 'round' }, { name: 'Legacy id', id: 'WCD5-abc' }]));
    const m = mk(); await m.ses.boot();
    ok(m.ses.library().some((x) => x.name === 'Old' && x.state === 'draft' && x.dial === 'round') && !store.has('wc.mine.tint'), 'boot moves the browser’s old designs into the library and drops the key', JSON.stringify(m.ses.library().map((x) => x.name)));
    ok(!m.ses.library().some((x) => x.name === 'Legacy id'), 'an entry with no document is not moved');
    fh.refuse = 'disk full';
    store.set('wc.mine.tint', JSON.stringify([{ name: 'Kept', doc: doc('rust') }]));
    await mk().ses.boot();
    ok(store.has('wc.mine.tint'), 'a move the hub refuses leaves the browser’s copy for the next boot');
    fh.refuse = null; store.clear();
    // the hub's word on the orb's release
    fh.source = { source: 'orb', relation: 'newer', hub_version: 'v1.3.0+6a5c661', orb_version: 'v1.2.9+0000000' };
    const n = mk(); await n.ses.boot();
    ok(/this is the orb’s own tint v1\.2\.9\+0000000 editor; the hub has v1\.3\.0\+6a5c661 — update the app on the orb to edit with it/.test(n.ses.orbNote) && said(n.state.status) === 'session.heads-up-orbnote', 'an orb behind the hub is edited with its own editor, and says the hub has a newer one', n.ses.orbNote);
    fh.source = { source: 'library', relation: 'same', hub_version: 'v1.3.0+6a5c661', orb_version: 'v1.3.0+6a5c661' };
    const sm = mk(); await sm.ses.boot();
    ok(sm.ses.orbNote === '', 'and the same release says nothing');
    // Rebake all: each stale theme, from its own design (never the unsent changes beside it),
    // kept on the shelf in its place with its changes left standing; one without a design is named
    fh.themes.get('tint').set('Stale A', { design: doc('amber', 'v1.1.0'), stale: 'bundle geometry v5', at: 6 });
    fh.themes.get('tint').set('Stale B', { design: null, stale: 'bundle geometry v5', at: 7 });
    fh.themes.get('tint').set('Fine', { design: doc('lime'), at: 8 });
    await a.ses.saveDraft({ name: 'Stale A', doc: doc('unsent') });
    const baked = [];
    const r = mk({ bake: async () => { baked.push(r.state.color); return bake(r.state.name || 'Stale A', doc(r.state.color)); } });
    r.set = (p) => Object.assign(r.state, p);
    const out = await r.ses.rebakeAll();
    ok(out && out.done.join() === 'Stale A' && baked.join() === 'amber', 'Rebake all rebakes each stale theme from the design it carries, not its unsent changes', JSON.stringify([out, baked]));
    ok(out.failed.length === 1 && /Stale B \(it carries no design to rebake from\)/.test(out.failed[0]), 'and names the one it cannot', out.failed[0]);
    const sa = r.ses.libraryEntry('Stale A');
    ok(sa && sa.state === 'changed' && !sa.theme.stale && fh.drafts.get('tint').get('Stale A').color === 'unsent', 'the rebaked theme replaces the stale one and its unsent changes stand', JSON.stringify(sa && sa.theme));
    ok(said(r.state.status) === 'session.rebaked-dones-of-todos-done-not', 'and the status says what happened', r.state.status);
    ok((await r.ses.rebakeAll()).done.length === 0 && said(r.state.status) === 'session.rebaked-dones-of-todos-not-rebaked-2', 'a second press finds only what it cannot rebake', r.state.status);
    const nb = mk(); ok((await nb.ses.rebakeAll()) === null && said(nb.state.status) === 'session.this-editor-cannot-rebake-its-themes', 'an editor with no bake says it cannot rebake');
    fh.themes.get('tint').set('Stale C', { design: doc('cyan', 'v1.1.0'), stale: 'bundle geometry v5', at: 9 });
    const w = mk({ bake: async () => bake('Another name', doc('cyan')) });
    const wo = await w.ses.rebakeAll();
    ok(wo.failed.some((f) => /Stale C \(it baked as “Another name”, so the stale “Stale C” is still in the library\)/.test(f)), 'a bake that names itself differently is reported, not counted as done', JSON.stringify(wo));
    location.pathname = '/';
    delete window.__ORB_APP;
  }

  // ---- the design document
  window.__ORB_APP = { slug: 'tint', version: 'v1.3.0+6a5c661' };
  {
    const a = mk(); a.set({ color: 'teal', name: 'Reef' });
    const doc = await a.ses.doc(true);
    ok(doc.format === 'wc-design' && doc.schema === 1 && doc.app === 'tint' && doc.appVersion === 'v1.3.0+6a5c661' && doc.color === 'teal' && doc.art === true,
      'the envelope names format, schema, app and release, round the app’s content', JSON.stringify(doc).slice(0, 120));
    ok(Object.keys(doc).slice(0, 5).join() === 'format,schema,app,appVersion,made', 'the envelope comes first, so the bytes a theme carries keep their order');
    const b = mk();
    ok(b.ses.apply(JSON.parse(JSON.stringify(doc)), 'the card') === null && b.state.color === 'teal' && b.applied[0] === 'the card', 'the app’s own design opens');
    ok(/not one this editor wrote/.test(b.ses.apply({ format: 'wckit' })), 'a foreign document is refused');
    ok(/the clock app’s, not tint’s/.test(b.ses.apply(Object.assign({}, doc, { app: 'clock' }))), 'another app’s design is refused by name');
    ok(/that design has no tint in it/.test(b.ses.apply(Object.assign({}, doc, { color: '' }))), 'then the app’s own refusal');
    const newer = b.ses.apply(Object.assign({}, doc, { appVersion: 'v1.4.0+0000000' }));
    ok(newer === null && b.state.color === 'teal' && b.ses.lastMade === null, 'a same-schema design from a newer release opens, saved as this release (ruling 21)', String(newer));
    ok(b.ses.apply(Object.assign({}, doc, { appVersion: 'v9.0.0' })) === null, 'and so does a much newer release: only the schema says what an editor can read');
    ok(b.ses.apply(Object.assign({}, doc, { appVersion: 'v1.3.0+fffffff' })) === null, 'another build of this release opens: the hash never orders');
    ok(b.ses.apply(Object.assign({}, doc, { appVersion: 'v1.2.9' })) === null, 'and one from an older release opens');
    const future = b.ses.apply(Object.assign({}, doc, { schema: 2 }));
    ok(/design schema 2\); this editor \(v1\.3\.0\+6a5c661\) reads schema 1/.test(future || ''), 'a newer schema names what this editor reads', future);
    const oldbuild = b.ses.apply(Object.assign({}, doc, { schema: 2, appVersion: 'v1.2.0' }));
    ok(/reads schema 1/.test(oldbuild || ''), 'and a newer schema is refused whatever release made it', oldbuild);
    [0, 1.5, 'abc', null].forEach((bad, i) => {
      const d2 = Object.assign({}, doc);
      if (bad === null) delete d2.schema; else d2.schema = bad;
      const w = b.ses.apply(d2);
      ok(/reads schema 1/.test(w || ''), 'a schema that is not a whole number from 1 is refused, not half-read (#' + i + ')', w);
    });
    ok(b.ses.apply(Object.assign({}, doc, { schema: '1' })) === null, 'a schema spelled as a numeric string is still this schema, so it opens');
    // migrations: one pure step per bump, never guessed
    const m = mk(); m.schema = 3; m.steps = { 1: (d) => Object.assign(d, { color: 'from-1' }), 2: (d) => Object.assign(d, { size: 77 }) };
    const mig = m.ses.migrate(Object.assign({}, doc));
    ok(mig.doc && mig.doc.schema === 3 && mig.doc.color === 'from-1' && mig.doc.size === 77 && doc.schema === 1, 'an older design walks forward one step at a time, leaving the original alone');
    m.steps = { 1: (d) => d };
    ok(/no step from schema 2 to 3/.test(m.ses.apply(Object.assign({}, doc)) || ''), 'a missing step is refused by name');
    // the start check (design §6.5 point 1): editor.json's schema and this editor's are one fact
    const startThrow = (stamp) => {
      window.__ORB_APP = stamp;
      try { mk(); return null; } catch (e) { return e; }
    };
    const drift = startThrow({ slug: 'tint', version: 'v1.3.0', schema: 2 });
    ok(drift instanceof Error && /reads design schema 1, but its editor\.json says 2/.test(drift.message),
      'a session whose editor.json names another schema refuses to start', drift && drift.message);
    ok(startThrow({ slug: 'tint', version: 'v1.3.0', schema: 1 }) === null, 'and starts when the two agree');
    ok(startThrow({ slug: 'tint', version: 'v1.3.0' }) === null, 'and when the stamp names no schema: an app built before the key');
    ok(startThrow(null) === null, 'and when there is no stamp at all: an unpackaged editor');
    window.__ORB_APP = { slug: 'tint', version: 'v1.3.0+6a5c661' };
  }

  // ---- opening a file: an .orbdesign someone already has (K10 retired the download), an .orbtheme
  {
    const a = mk(); a.set({ color: 'navy', name: 'Deep sea' });
    ok(!('exportDoc' in a.ses), 'K10: there is no design-file download; the theme is the one file that leaves the hub');
    const fileOf = async (bytes, name) => ({ name, arrayBuffer: async () => bytes.buffer });
    const enc = new TextEncoder();
    const body = enc.encode(JSON.stringify(await a.ses.doc(true)));
    const b = mk();
    b.ses.track(); edit(b, { size: 5 });
    ok(await b.ses.openFile(await fileOf(body, 'Deep sea-1.orbdesign')) && b.state.color === 'navy' && b.applied[0] === 'Deep sea-1.orbdesign', 'a design file opens');
    ok(!b.ses.undoStack.length && b.ses.snap === null, 'and is where the history starts');
    ok(!(await b.ses.openFile(await fileOf(enc.encode('nope'), 'x.txt'))) && said(b.state.status) === 'session.not-opened-that-is-neither-an', 'a file that is neither is refused', b.state.status);
    // an .orbtheme: its design region, read by the OS baker
    let read = null;
    window.GorbBake = { readDesign3: (bytes) => { read = bytes.length; return bytes[4] === 1 ? { design: body } : { design: null, why: 'that theme carries no design' }; } };
    const theme = new Uint8Array([0x54, 0x52, 0x4f, 0x47, 1, 0, 0, 0]);
    const c = mk();
    ok(await c.ses.openFile(await fileOf(theme, 'reef.orbtheme')) && read === 8 && c.state.color === 'navy', 'an .orbtheme opens through its design region');
    theme[4] = 0;
    ok(!(await c.ses.openFile(await fileOf(theme, 'bare.orbtheme'))) && said(c.state.status) === 'session.not-opened-why', 'and one without a design says so', c.state.status);
    // the hub's Edit door
    const asked = [];
    hub = async (url) => { asked.push(url); return /bad/.test(url) ? { ok: false, status: 404, json: async () => ({ error: 'no such theme on the card' }) } : { ok: true, status: 200, arrayBuffer: async () => body.buffer }; };
    location.search = '?theme=tint-reef-000000000000&orb=192.0.2.7';
    const d = mk();
    ok(await d.ses.openTheme() && asked[0] === '/api/theme/design?ip=192.0.2.7&id=tint-reef-000000000000' && d.applied[0] === 'the card', 'the Edit door opens a card theme through the hub', asked[0]);
    ok(said(d.state.status) === 'session.opened-the-theme-from-the-card', 'and says it opened: the Opening line does not outlive the open (Gold, 2026-11-08)', d.state.status);
    location.search = '?theme=tint-reef-000000000000&src=shelf';
    const e = mk(); await e.ses.openTheme();
    ok(asked[1] === '/api/theme/design?name=tint-reef-000000000000' && e.applied[0] === 'the hub’s shelf', 'and a shelf theme by name', asked[1]);
    location.search = '?theme=bad-000000000000&orb=192.0.2.7';
    const f = mk();
    ok(!(await f.ses.openTheme()) && said(f.state.status) === 'session.could-not-reopen-that-theme-w', 'a theme the hub cannot find is said in the hub’s words', f.state.status);
    location.search = '?theme=../../etc';
    ok(!(await mk().ses.openTheme()), 'a theme name that is not a card stem is not asked for');
    location.search = '';
    ok(!(await mk().ses.openTheme()), 'and no ?theme= is no open');
  }

  // ---- import (theme-editor-kit-plan §8.1 ruling 5): into the library first, then open
  {
    const G = require(path.join(__dirname, '..', 'baker@1', 'orbtheme-baker.js'));
    window.GorbBake = G;
    location.pathname = ON_HUB; location.search = '';
    const enc = new TextEncoder();
    const fileOf = (bytes, name) => ({ name, arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) });
    const dsn = (name, color, app) => ({ format: 'wc-design', schema: 1, app: app || 'tint', appVersion: 'v1.3.0', color, size: 7, name });
    const bake = (name, design) => G.writeBundle3({ name, design: design ? enc.encode(JSON.stringify(design)) : undefined,
      sections: [{ slug: 'tint', elements: [], scalars: {}, sprites: [], art: new Uint8Array(16) }] }).bytes;
    let asks = [];
    // the question is asked with no opening cover over it (a cover would take its clicks)
    let coveredAsk = null;
    const o = (yes) => ({ nameOf: (d) => d.name, thumb: async (d) => 'data:image/jpeg;base64,' + d.color, confirm: async (nm) => { asks.push(nm); coveredAsk = a.ses.opening || c0.ses.opening; return yes; } });
    const keeps = () => fh.calls.filter((u) => /\/api\/library\/keep/.test(u)).length;
    const a = mk(); await a.ses.boot();
    let c0 = a;
    const k0 = keeps();
    ok(await a.ses.importFile(fileOf(bake('Coral', dsn('Coral', 'coral')), 'coral.orbtheme'), o(true)), 'an .orbtheme imports');
    ok(keeps() === k0 + 1 && fh.themes.get('tint').has('Coral'), 'it is kept on the hub shelf, as a theme', String(keeps() - k0));
    ok(a.ses.libraryEntry('Coral') && a.ses.libraryEntry('Coral').state === 'theme', 'and is in the library before it opens');
    ok(a.state.color === 'coral' && said(a.state.status) === 'session.imported-name-into-the-library-as-a', 'then it opens', a.state.status);
    ok(!asks.length, 'a new name asks nothing');
    const b = mk(); await b.ses.boot();
    ok(await b.ses.importFile(fileOf(enc.encode(JSON.stringify(dsn('Kelp', 'green'))), 'Kelp.orbdesign'), o(true)) &&
      fh.drafts.get('tint').has('Kelp') && b.ses.libraryEntry('Kelp').state === 'draft', 'a design file imports as a draft');
    ok(b.ses.libraryEntry('Kelp').thumb === 'data:image/jpeg;base64,green' && b.state.color === 'green', 'with its picture, and opens', b.state.status);
    // a name already in the library asks; a no leaves the library's own as it was
    asks = [];
    const c = mk(); await c.ses.boot(); c.set({ color: 'grey' }); c0 = c;
    ok(!(await c.ses.importFile(fileOf(bake('Coral', dsn('Coral', 'red')), 'coral2.orbtheme'), o(false))), 'a refused replace imports nothing');
    ok(asks[0] === 'Coral' && fh.themes.get('tint').get('Coral').design.color === 'coral' && c.state.color === 'grey', 'it asked, kept the library’s own and opened nothing', c.state.status);
    ok(said(c.state.status) === 'session.not-imported-name-is-still-the', 'and says so', c.state.status);
    ok(coveredAsk === null, 'and asked with no opening cover over the question', String(coveredAsk));
    ok(await c.ses.importFile(fileOf(bake('Coral', dsn('Coral', 'red')), 'coral2.orbtheme'), o(true)) && fh.themes.get('tint').get('Coral').design.color === 'red', 'a yes replaces it');
    // refusals come before anything is kept
    const k1 = keeps();
    ok(!(await c.ses.importFile(fileOf(bake('Alien', dsn('Alien', 'blue', 'clock')), 'alien.orbtheme'), o(true))) && keeps() === k1 &&
      said(c.state.status) === 'session.not-imported-why', 'another app’s theme is refused, and not kept', c.state.status);
    ok(!(await c.ses.importFile(fileOf(enc.encode('nope'), 'x.txt'), o(true))) && said(c.state.status) === 'session.not-imported-that-is-neither-an', 'a file that is neither is refused');
    ok(!(await c.ses.importFile(fileOf(enc.encode(JSON.stringify(dsn('', 'red'))), 'anon.orbdesign'), o(true))) && said(c.state.status) === 'session.not-imported-that-design-names-no', 'a design with no name is refused', c.state.status);
    // a theme with no design is kept (it installs) but does not open
    const d = mk(); await d.ses.boot(); d.set({ color: 'grey' });
    ok(await d.ses.importFile(fileOf(bake('Bare'), 'bare.orbtheme'), o(true)) && fh.themes.get('tint').has('Bare') && d.state.color === 'grey' &&
      said(d.state.status) === 'session.imported-name-into-the-library-it', 'a theme with no design is kept, not opened', d.state.status);
    // B2: on a hub host (no GorbHost) the keep is asked for at the hub's own base
    ok(fh.calls.indexOf('/api/library/keep?app=tint') >= 0, 'on a hub host an .orbtheme import posts to /api/library/keep?app=tint', String(fh.calls[fh.calls.length - 1]));
    // B2: under a web host the same import posts to the site's base, like every other library call
    global.GorbHost = { kind: 'web', api: '/studio-api' };
    const webAsked = [];
    const wasRest = hub;
    hub = async (url, o) => { webAsked.push(String(url)); return fh.fetch(String(url).replace(/^\/studio-api/, '/api'), o); };
    location.pathname = '/v1.4.2/';
    const w = mk(); await w.ses.boot();
    ok(await w.ses.importFile(fileOf(bake('Weft', dsn('Weft', 'navy')), 'weft.orbtheme'), o(true)) &&
      webAsked.indexOf('/studio-api/library/keep?app=tint') >= 0 && fh.themes.get('tint').has('Weft') && w.state.color === 'navy',
      'under a web host an .orbtheme import posts to /studio-api/library/keep?app=tint', webAsked.join(' '));
    hub = wasRest; delete global.GorbHost;
    location.pathname = '/';
    ok(!(await mk().ses.importFile(fileOf(bake('Off', dsn('Off', 'red')), 'off.orbtheme'), o(true))), 'off the hub nothing imports');
    // the export's Save dialog, and the download where there is none
    const blob = { size: 3 }, wrote = [];
    let picked = null;
    window.showSaveFilePicker = async (x) => { picked = x; return { createWritable: async () => ({ write: async (b) => wrote.push(b), close: async () => {} }) }; };
    ok(await OrbTheme.saveFile(blob, 'reef.orbtheme') === 'saved' && picked.suggestedName === 'reef.orbtheme' && wrote[0] === blob, 'export asks where to save, and writes there');
    window.showSaveFilePicker = async () => { const e = new Error('closed'); e.name = 'AbortError'; throw e; };
    ok(await OrbTheme.saveFile(blob, 'reef.orbtheme') === 'cancelled', 'closing the dialog saves nothing');
    const dl = []; const was = OrbTheme.download; OrbTheme.download = (b, n) => dl.push(n);
    delete window.showSaveFilePicker;
    ok(await OrbTheme.saveFile(blob, 'reef.orbtheme') === 'downloaded' && dl[0] === 'reef.orbtheme', 'a browser with no dialog downloads it');
    OrbTheme.download = was;
  }

  // ---- the site's two flags, seen from the hub: nothing at all changes
  {
    location.pathname = ON_HUB; location.search = '';
    const asked = [];
    const inner = global.fetch;
    global.fetch = async (u, o) => { asked.push(String(u)); return inner(u, o); };
    const b64of = (n, seed) => { const u = new Uint8Array(n); for (let i = 0; i < n; i++) u[i] = (seed * 7 + i * 13) & 0xff; return btoa(Array.from(u, (x) => String.fromCharCode(x)).join('')); };
    const url = 'data:image/png;base64,' + b64of(600, 3);
    const artDoc = () => ({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'teal', size: 5, name: 'Hashed', art: [url, { deep: url }] });
    const a = mk();
    ok(await a.ses.saveDraft({ name: 'Hashed', doc: artDoc() }), 'on the hub a design with a large image still saves');
    const held = fh.drafts.get('tint').get('Hashed');
    ok(held.art[0] === url && held.art[1].deep === url, 'the hub holds that art inline, exactly as it did', JSON.stringify(held.art).slice(0, 30));
    ok(!('orbAssets' in held) && JSON.stringify(held).indexOf('orb-asset:') < 0, 'with no refs and no sidecar asked for by anything', JSON.stringify(held).slice(0, 40));
    ok(a.ses.opened === null && a.ses.sharedName === null && a.ses.bakeName('Mine') === 'Mine', 'and the session holds no design id and its own bake name');
    await a.ses.libraryRefresh();
    ok(await a.ses.openEntry('Hashed') && !asked.some((u2) => /refs=1|\/asset\?/.test(u2)), 'an open asks for no ref form and no image', asked.join(' ').slice(0, 90));
    ok(await a.ses.saveAs({ name: 'Hashed two', doc: artDoc() }) && !asked.some((u2) => /saveAs|&id=/.test(u2)), 'and so does a Save As', asked.slice(-1)[0]);
    const s = mk();
    location.search = '?shared=abcdefghijklmnopqrstuv';
    ok(s.ses.opening === null, 'a hub page opened with ?shared= gets no shared cover');
    ok((await s.ses.boot()) === true && s.ses.library().length > 0, 'a hub page ignores ?shared= and reads its library as it always did');
    ok(!(await s.ses.openTheme()) && !asked.some((u2) => /shared\/bundle/.test(u2)), 'and its openTheme asks the hub for no bundle', asked.slice(-1)[0]);
    location.search = '';
    global.fetch = inner;
  }

  // ---- the bake name
  {
    const a = mk();
    ok(a.ses.bakeName('Mine') === 'Mine' && a.ses.sharedName === null, 'an editor bakes under its own name');
    a.ses.apply({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'teal', shared: { name: 'Skeleton by @greg' } }, 'the shared design');
    ok(a.ses.sharedName === 'Skeleton by @greg' && a.ses.bakeName('Mine') === 'Skeleton by @greg', 'a design opened under a shared name bakes under that name', a.ses.sharedName);
    a.ses.apply({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'teal', shared: { name: '—'.repeat(20) } }, 'the shared design');
    ok(a.ses.sharedName === null, 'a name longer than 55 bytes is not a shared name', String(a.ses.sharedName));
    a.ses.apply({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'teal', shared: { name: '  ' } }, 'the shared design');
    ok(a.ses.sharedName === '  ' && a.ses.bakeName('Mine') === '  ', 'a short one stands as it was written');
    a.ses.apply({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'teal' }, 'the card');
    ok(a.ses.sharedName === null && a.ses.bakeName('Mine') === 'Mine', 'and opening anything else puts the editor’s own name back');
    a.ses.apply({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: 'teal', shared: 'not an object' }, 'the card');
    ok(a.ses.sharedName === null, 'a shared field that is not an object is no shared name');
    ok(a.ses.bakeName(undefined) === undefined, 'with nothing to say, bakeName says nothing');
  }

  // ---- the host's words (design §6.3): the session's own lines change with the host, and a
  // site's session never says a word about a hub or a Send to orb
  {
    const WEB = { kind: 'web', api: '/studio-api', send: false, publish: true, inbox: true };
    const dsg = (c) => ({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color: c });
    const keepVer = window.__ORB_APP, keepFetch = global.fetch;
    window.__ORB_APP = { slug: 'tint', version: 'v1.3.0' };
    // the same session, the same routes, the same order: two hub runs differ by nothing but the words
    const words = async (host) => {
      global.GorbHost = host; location.pathname = '/editor/192.0.2.7/tint/'; location.search = ''; store.clear();
      fh.drafts.clear(); fh.themes.clear(); fh.calls.length = 0; fh.refuse = null; fh.source = { source: 'library', relation: 'same' };
      fh.themes.set('tint', new Map([['One', { design: dsg('shelved'), stale: '', at: 1, bytes: 64 }]]));
      // a web host addresses /studio-api; map it back onto the fake hub's /api so both run the same routes
      global.fetch = (url, o) => fh.fetch(String(url).replace(/^\/studio-api/, '/api'), o);
      const a = mk();
      await a.ses.boot();
      const out = {};
      out.refused = (a.ses.check({ format: 'wc-design', schema: 9, app: 'tint', appVersion: 'v9.9.9' }) || {}).why || '';
      await a.ses.saveDraft({ name: 'One', doc: dsg('teal') }); out.savedChanged = a.state.status;
      const a2 = mk(); await a2.ses.boot();
      await a2.ses.saveDraft({ name: 'Two', doc: dsg('teal') }); out.savedDraft = a2.state.status;
      const keep = global.fetch;
      global.fetch = async () => ({ ok: false, status: 404, json: async () => ({ ok: false }) });   // /library/design with no sentence of its own
      await a.ses.openEntry('Missing'); out.missing = a.state.status;
      global.fetch = async () => ({ ok: false, status: 500, json: async () => ({ ok: false }) });
      await a.ses.libraryRefresh(); out.refreshFail = a.state.status;
      global.fetch = keep;
      location.pathname = '/v1.4.2/';                                                                // off any hub's editor url: no library
      await a.ses.saveDraft({ name: 'Three', doc: dsg('teal') }); out.noLibrary = a.state.status;
      await a.ses.openEntry('One'); out.offHubOpen = a.state.status;
      return out;
    };
    const said = await words(undefined), hubbed = await words({ kind: 'hub' }), webbed = await words(WEB);
    delete global.GorbHost;
    global.fetch = keepFetch; if (keepVer) window.__ORB_APP = keepVer; else delete window.__ORB_APP;
    ok(JSON.stringify(said) === JSON.stringify(hubbed), 'every session line is the same string with no GorbHost as with kind "hub"');
    const HUB_SED = {
      refused: 'that design was made by tint v9.9.9 (design schema 9); this editor (v1.3.0) reads schema 1 — update the app on this orb',
      savedChanged: 'Saved “One” to the library as unsent changes to its theme — Send to orb bakes them in',
      savedDraft: 'Saved “Two” to the library as a draft',
      missing: 'Could not open “Missing”: the hub has no design for “Missing”',
      refreshFail: 'The library could not be read from the hub: the hub answered 500',
      noLibrary: 'Not saved: the library is kept on the hub: open this editor from the hub, or download the .orbtheme',
      offHubOpen: 'the library is kept on the hub: open this editor from the hub, or download the .orbtheme',
    };
    ok(Object.keys(HUB_SED).every((k) => hubbed[k] === HUB_SED[k]), 'and each of them is the hub’s sentence, byte for byte',
      Object.keys(HUB_SED).map((k) => k + '=' + hubbed[k]).join(' | '));
    const WEB_SED = {
      refused: 'that design was made by tint v9.9.9 (design schema 9); this editor (v1.3.0) reads schema 1 — update the app on your orb to read it',
      savedChanged: 'Saved “One” to the library as unsent changes to its theme — Download .orbtheme bakes them in',
      savedDraft: 'Saved “Two” to the library as a draft',
      missing: 'Could not open “Missing”: the server has no design for “Missing”',
      refreshFail: 'The library could not be read: the server answered 500',
    };
    ok(Object.keys(WEB_SED).every((k) => webbed[k] === WEB_SED[k]), 'under a web host each is the site’s sentence instead',
      Object.keys(WEB_SED).map((k) => k + '=' + webbed[k]).join(' | '));
    ok(!/hub|Send to orb|Themes tab/i.test(Object.keys(WEB_SED).map((k) => webbed[k]).join(' ')),
      'and no site sentence says hub, Send to orb or Themes tab', Object.keys(WEB_SED).map((k) => webbed[k]).join(' ').slice(0, 300));
    // hostText itself: the hub's sentence is the default, and only kind "web" picks the other
    global.GorbHost = undefined;
    ok(OrbTheme.hostText('on the hub', 'in your library') === 'on the hub', 'no GorbHost is the hub’s words');
    global.GorbHost = { kind: 'hub' };
    ok(OrbTheme.hostText('on the hub', 'in your library') === 'on the hub', 'kind "hub" is the hub’s words');
    global.GorbHost = { kind: 'web' };
    ok(OrbTheme.hostText('on the hub', 'in your library') === 'in your library', 'kind "web" is the site’s words');
    delete global.GorbHost;
  }

  // ---- a tab left open across an update (orb-os-net §6.5): a site that refuses a save because its
  // editor was updated hands the design to the newer one through sessionStorage, and that editor
  // opens it back on boot. Nothing is lost, and the user saves again.
  {
    const WEB = { kind: 'web', api: '/studio-api', designIds: true };
    const WEBART = { kind: 'web', api: '/studio-api', assets: true, designIds: true };
    const keepVer = window.__ORB_APP, keepFetch = global.fetch, ssWas = global.sessionStorage;
    window.__ORB_APP = { slug: 'tint', version: 'v1.0.0' };
    const KEY = 'orb.handoff.tint', ID = 'abcdefghijklmnopqrstuv';
    const UPD = { status: 409, body: { ok: false, error: "Clock's editor was updated", updated: { version: 'v9.9.9' } } };
    const dsg = (c, extra) => Object.assign({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.0.0', color: c, size: 5 }, extra || {});
    const stashOf = () => JSON.parse(sstore.get(KEY) || 'null');
    const reset = () => { sstore.clear(); store.clear(); replaced.length = 0; fh.drafts.clear(); fh.themes.clear(); fh.ids.clear(); fh.calls.length = 0; fh.refuse = null; fh.source = { source: 'library', relation: 'same' }; location.pathname = '/v1.0.0/'; location.search = ''; };
    // the fake hub as a site at /studio-api, with /design/save answered as `ans` says (null: as usual)
    const site = (ans) => async (url, o) => {
      const u = String(url).replace(/^\/studio-api/, '/api');
      if (ans && /^\/api\/design\/save/.test(u)) return { ok: false, status: ans.status, json: async () => JSON.parse(JSON.stringify(ans.body)) };
      return fh.fetch(u, o);
    };
    const saidReload = "Not saved: Clock's editor was updated. Reopening your design in v9.9.9…";
    const saidTooBig = "Not saved: Clock's editor was updated, and this design is too big to carry over to it: use Export to keep it as a file, then reload and import it";
    const web = (host) => { reset(); global.GorbHost = host; global.fetch = site(UPD); };

    ok(mk().ses.handoffKey() === KEY, 'the stash is keyed by the runtime and the app', mk().ses.handoffKey());
    location.search = '?app=clock';
    ok(mk().ses.handoffKey() === 'orb.handoff.clock', 'and two apps of one site never share it');

    // 1. a save refused with a newer version: the design is stashed and the tab reloaded into it
    web(WEB);
    location.search = '?theme=D1';
    const a = mk(); await a.ses.boot();
    a.ses.opened = { id: ID, name: 'One' };
    const t0 = Date.now();
    const r1 = await a.ses.saveDraft({ name: 'One', doc: dsg('teal'), dial: 'round' });
    const st1 = stashOf();
    ok(r1 === false, 'a save the site refused because its editor was updated did not save');
    ok(replaced.length === 1 && replaced[0] === '/v9.9.9/', 'the tab reloaded into the version the site named, at the same page, its query dropped', JSON.stringify(replaced));
    ok(st1 && st1.format === 1 && st1.app === 'tint' && st1.to === 'v9.9.9' && st1.from === 'v1.0.0', 'the design went into sessionStorage with where it came from and where it is going', JSON.stringify(st1 && [st1.format, st1.app, st1.to, st1.from]));
    ok(st1.name === 'One' && JSON.stringify(st1.doc) === JSON.stringify(dsg('teal')) && JSON.stringify(st1.extra) === JSON.stringify({ dial: 'round' }), 'the entry’s name, its document, and the extras the library lists it by', JSON.stringify(st1 && st1.extra));
    ok(JSON.stringify(st1.opened) === JSON.stringify({ id: ID, name: 'One' }), 'and the design id this page held, so the new one saves back over it', JSON.stringify(st1 && st1.opened));
    ok(typeof st1.at === 'number' && st1.at >= t0 && st1.at <= Date.now(), 'stamped with the moment it was written', String(st1 && st1.at));
    ok(a.state.status === saidReload, 'and the line says the site’s sentence and the reload', a.state.status);
    // the document the stash holds is the editor's own, not the ref form the save posts
    web(WEBART);
    const bytes = new Uint8Array(600); for (let i = 0; i < 600; i++) bytes[i] = (i * 7 + 3) & 0xff;
    const sha = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))).map((x) => (x < 16 ? '0' : '') + x.toString(16)).join('');
    const pic = 'data:image/png;base64,' + btoa(Array.from(bytes, (x) => String.fromCharCode(x)).join(''));
    const artDoc = { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.0.0', color: 'teal', size: 5, art: [pic] };
    global.fetch = site(null);
    const wt = mk(); await wt.ses.boot();
    // the first save posts that image inline for the site to keep, the next one sends the ref it
    // learned from that — the shape this site wants a save to look like, and what the stash is not
    ok(await wt.ses.saveDraft({ name: 'One', doc: artDoc }) && await wt.ses.saveDraft({ name: 'One', doc: artDoc }) &&
      fh.drafts.get('tint').get('One').art[0] === 'orb-asset:' + sha,
      'a site with the assets flag was sent that image as a ref once it knew it', String(fh.drafts.get('tint').get('One').art[0]).slice(0, 22));
    global.fetch = site(UPD);
    ok(wt.ses.opened && wt.ses.opened.name === 'One', 'the page holds the design its first save made', JSON.stringify(wt.ses.opened));
    ok(!(await wt.ses.saveDraft({ name: 'One', doc: artDoc })) && stashOf().doc.art[0] === pic && artDoc.art[0] === pic,
      'and the stash carries the document as the editor built it, its art inline and its own copy unchanged', String(stashOf().doc.art[0]).slice(0, 24));
    // 2. a design the browser will not hold is not carried, and the tab does not reload
    web(WEB); ssRefuse = true;
    const q = mk(); await q.ses.boot();
    ok(!(await q.ses.saveDraft({ name: 'One', doc: dsg('teal') })) && !replaced.length && !sstore.size,
      'a stash the browser refuses keeps the page where it is');
    ok(q.state.status === saidTooBig, 'and names Export as the way to keep the design', q.state.status);
    ssRefuse = false;
    delete global.sessionStorage;
    const nz = mk(); await nz.ses.boot();
    ok(!(await nz.ses.saveDraft({ name: 'One', doc: dsg('teal') })) && !replaced.length && nz.state.status === saidTooBig,
      'a browser with no sessionStorage at all says the same line and reloads nothing');
    global.sessionStorage = ssWas;
    // 3. every other refusal is exactly today's
    web(WEB); global.fetch = site({ status: 409, body: { ok: false, error: 'you already have a design called “One”' } });
    const n1 = mk(); await n1.ses.boot();
    ok(!(await n1.ses.saveDraft({ name: 'One', doc: dsg('teal') })) && !replaced.length && !sstore.size &&
      said(n1.state.status) === 'session.not-saved-why', 'a 409 naming no new version says only its sentence', n1.state.status);
    global.fetch = site({ status: 400, body: { ok: false, error: 'that is not a design document' } });
    ok(!(await mk().ses.saveDraft({ name: 'One', doc: dsg('teal') })) && !replaced.length && !sstore.size, 'and so does a 400');
    global.fetch = site({ status: 409, body: { ok: false, error: 'the editor was updated', updated: { version: 'latest' } } });
    const n2 = mk();
    ok(!(await n2.ses.saveDraft({ name: 'One', doc: dsg('teal') })) && !replaced.length && !sstore.size && said(n2.state.status) === 'session.not-saved-why',
      'an updated whose version is not one is no hand-off: the grammar is the whole of the trust', n2.state.status);
    global.fetch = site({ status: 409, body: { ok: false, error: 'the editor was updated', updated: 'v9.9.9' } });
    ok(!(await mk().ses.saveDraft({ name: 'One', doc: dsg('teal') })) && !replaced.length && !sstore.size,
      'and an updated that is not an object is none either');
    // 4. a hub given the same answer changes nothing
    const underHub = async (host) => {
      web(undefined); global.GorbHost = host; location.pathname = ON_HUB;
      const h = mk(); await h.ses.boot();
      const no = await h.ses.saveDraft({ name: 'One', doc: dsg('teal') });
      return [no, replaced.length, sstore.size, h.state.status];
    };
    delete global.GorbHost;
    ok(JSON.stringify(await underHub(undefined)) === JSON.stringify([false, 0, 0, "Not saved: Clock's editor was updated"]),
      'under no GorbHost at all the same refusal is today’s: nothing stashed, no reload');
    ok(JSON.stringify(await underHub({ kind: 'hub' })) === JSON.stringify([false, 0, 0, "Not saved: Clock's editor was updated"]),
      'and the same under kind "hub"');
    // 5. the new editor's boot: the stash is migrated by its own steps and opens in its place
    // arms a site page for a boot with `stash` in sessionStorage, and records the urls it asks for
    const arm = (stash, search) => {
      const urls = [];
      reset(); global.GorbHost = WEB; location.search = search || '';
      global.fetch = (u, o) => { urls.push(String(u)); return site(null)(u, o); };
      if (stash !== null) sstore.set(KEY, typeof stash === 'string' ? stash : JSON.stringify(stash));
      return urls;
    };
    const of5 = (o) => Object.assign({ format: 1, app: 'tint', to: 'v1.0.0', from: 'v0.9.9', name: 'One', doc: dsg('teal', { schema: 1, appVersion: 'v0.9.9' }), extra: { dial: 'round' }, opened: { id: ID, name: 'One' }, at: 5 }, o || {});
    const seen5 = [];
    const m5 = mk({ apply: (o, from) => { seen5.push({ o: o, from: from }); m5.set({ color: o.color, size: o.size, name: o.name || '' }); return null; } });
    m5.schema = 2; m5.steps = { 1: (d) => Object.assign(d, { color: 'migrated-' + d.color }) };
    const urls5 = arm(of5(), '?entry=One');
    fh.drafts.set('tint', new Map([['One', { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.0.0', color: 'plum', size: 5, saved: { name: 'One', at: 4, extra: {} } }]]));
    fh.ids.set('tint', new Map([['One', ID]]));   // the site's id for it, as its listing names it
    ok((await m5.ses.boot()) === true, 'a boot that reopened a design still says it booted');
    ok(seen5.length === 1 && seen5[0].from === 'the design you were editing' && seen5[0].o.schema === 2 && seen5[0].o.color === 'migrated-teal',
      'the stashed design came through this editor’s check and its step up to this schema', JSON.stringify(seen5[0] && seen5[0].o));
    ok(!sstore.has(KEY), 'the key is gone the moment it is read, so a design that throws cannot loop');
    ok(JSON.stringify(m5.ses.opened) === JSON.stringify({ id: ID, name: 'One' }), 'and the page holds the design id the old one held');
    ok(m5.state.status === "tint's editor was updated to v1.0.0: your design is back as you left it. Save it again to keep it", 'the line says who updated and what to do', m5.state.status);
    ok(!urls5.some((u) => /library\/design/.test(u)), 'and the ?entry= this reloaded page carried was not opened', urls5.join(' '));
    await m5.ses.saveDraft({ name: 'One', doc: dsg('teal') });
    ok(urls5.some((u) => /design\/save\?app=tint&name=One&id=abcdefghijklmnopqrstuv$/.test(u)), 'the next Save overwrites that very design', urls5[urls5.length - 1]);
    // 6. a stash this editor has no step for
    const m6 = mk(); m6.schema = 3; m6.steps = {};
    arm(of5());
    ok((await m6.ses.boot()) === true && !sstore.has(KEY) && !m6.applied.length,
      'a design it cannot read is dropped, and the boot goes on as if there were no stash');
    ok(said(m6.state.status) === 'session.your-design-from-from-could-not-be',
      'and check’s own sentence is said in full', m6.state.status);
    ok(m6.ses.opened === null, 'the page holds no design id, so the next Save asks for a new one');
    // 7. what is not this app's stash, in any of the ways
    for (const bad of [of5({ app: 'clock' }), of5({ format: 2 }), 'not json at all {', '{"format":1,"app":"tint"', JSON.stringify(of5({ doc: null }))]) {
      const e7 = mk(); arm(bad);
      await e7.ses.boot();
      ok(!sstore.has(KEY) && !e7.applied.length, 'a stash that is not one this editor can reopen is removed and opened by nothing: ' + String(JSON.stringify(bad)).slice(0, 24));
    }
    const e7b = mk(); arm(of5({ doc: null }));
    await e7b.ses.boot();
    ok(said(e7b.state.status) === 'session.your-design-from-from-could-not-be',
      'a stash with no document says why in the same line', e7b.state.status);
    const e7c = mk({ apply: (o, from) => { e7c.set({ color: o.color, size: o.size, name: o.name || '' }); return null; } });
    arm(of5({ opened: { id: 'too-short', name: 'One' } }));
    await e7c.ses.boot();
    ok(e7c.state.color === 'teal' && e7c.ses.opened === null && said(e7c.state.status) === 'session.slug-s-editor-was-updated-to-version',
      'an id that is not one is no design id: the design opens and the next Save makes a new one', JSON.stringify(e7c.ses.opened));
    // 8. a hub never reads or removes the key, in either of its two spellings
    const held8 = JSON.stringify(of5());
    for (const host of [undefined, { kind: 'hub' }]) {
      const h8 = mk(); arm(null); global.GorbHost = host; location.pathname = host === undefined || host.kind === 'hub' ? ON_HUB : '/v1.0.0/';
      sstore.set(KEY, held8);
      await h8.ses.boot();
      ok(sstore.get(KEY) === held8 && !h8.applied.length, 'a hub boot leaves a stash it has no part in exactly where it was');
    }
    // a shared link page reads no stash, and a page already on the version the site named still goes
    const s9 = mk(); arm(of5(), '?shared=' + ID);
    ok((await s9.ses.boot()) === true && sstore.has(KEY) && !s9.applied.length,
      'a ?shared= page returns before the stash, which stands for the next page');
    web(WEB); location.pathname = '/v9.9.9/';
    const r9 = mk(); await r9.ses.boot(); r9.ses.opened = { id: ID, name: 'One' };
    ok(!(await r9.ses.saveDraft({ name: 'One', doc: dsg('teal') })) && replaced.length === 1 && replaced[0] === '/v9.9.9/' && sstore.size === 1,
      'the site decides, even when this page is already on that version: it stashes and reloads', JSON.stringify(replaced));
    web(WEB);
    const q10 = mk(); await q10.ses.boot();
    ok(!(await q10.ses.saveDraft({ name: 'One', doc: dsg('teal') }, true)) && sstore.size === 1 && replaced.length === 1,
      'a quiet save (Send’s first step) is handed over the same way', q10.state.status);
    reset(); delete global.GorbHost; location.pathname = '/'; global.fetch = keepFetch;
    if (keepVer) window.__ORB_APP = keepVer; else delete window.__ORB_APP;
    global.sessionStorage = ssWas;
  }

  // ---- Y5 (clock-yes-items-design §5): the palette rides in the envelope beside the design's
  // own fields, through save and open; a host without one (an older editor) drops the key
  {
    delete global.GorbHost;
    fh = fakeHub({ rest: (url, o) => hub(url, o) }); global.fetch = async (url, o) => fh.fetch(url, o);
    location.pathname = ON_HUB; location.search = '';
    const PAL = { on: true, slots: [{ name: 'Paper', hex: '#f3efe6', role: 'dial' }], links: { color: 0 } };
    let held = null, got = [];
    const p = mk({ palette: () => held, apply: (o) => { got.push(o.palette || null); p.set({ color: o.color, size: o.size }); return null; } });
    ok(!('palette' in (await p.ses.doc(false))), 'a palette never used is not in the document');
    held = PAL;
    const dp = await p.ses.doc(true);
    ok(JSON.stringify(dp.palette) === JSON.stringify(PAL) && dp.format === 'wc-design' && dp.color === 'red', 'the session writes the palette in the envelope, beside the design', JSON.stringify(dp.palette));
    ok(await p.ses.saveDraft({ name: 'Pal', doc: dp }) && JSON.stringify(fh.drafts.get('tint').get('Pal').palette) === JSON.stringify(PAL), 'a save keeps it');
    ok(await p.ses.openEntry('Pal') && JSON.stringify(got.pop()) === JSON.stringify(PAL), 'an open hands it back to the host');
    const old = mk();
    ok(await old.ses.openEntry('Pal') && !('palette' in (await old.ses.doc(true))), 'an editor that keeps no palette opens the design and drops the key: its colours keep their hexes');
  }

  // ---- Y1b: named versions (clock-yes-items-design §2) through the session, against fake-hub.js's
  // copy of versions.go's rules: ten in total per entry, pinned ones included
  {
    delete global.GorbHost;
    fh = fakeHub({ rest: (url, o) => hub(url, o) }); global.fetch = async (url, o) => fh.fetch(url, o);
    location.pathname = ON_HUB; location.search = '';
    const vdoc = (color, size) => ({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.3.0', color, size: size || 5, name: 'Sectional' });
    const a = mk();
    a.set({ name: 'Sectional' }); a.ses.track();
    ok(a.ses.versionsHere(), 'on the hub an editor has versions');
    ok((await a.ses.versions('Sectional')).versions.length === 0, 'an entry never saved has none');
    ok(await a.ses.saveDraft({ name: 'Sectional', doc: vdoc('teal') }) && (await a.ses.versions('Sectional')).versions.length === 1, 'an explicit save keeps an unnamed version');
    ok(await a.ses.saveVersion({ name: 'Sectional', doc: vdoc('rose') }, '  Rose / first  ') && said(a.state.status) === 'session.kept-label-as-a-version-of-name',
      'Save this version saves and says what it kept', a.state.status);
    let vs = (await a.ses.versions('Sectional')).versions;
    ok(vs.length === 2 && vs[0].label === 'Rose first' && vs[0].pinned && vs[0].by === 'named' && fh.drafts.get('tint').get('Sectional').color === 'rose',
      'as a named, pinned version, its label cleaned, the entry saved too', JSON.stringify(vs[0]));
    ok(await a.ses.saveVersion({ name: 'Sectional', doc: vdoc('fern') }, '') && (await a.ses.versions('Sectional')).versions[0].label === 'Version 3', 'no label is Version n');
    // open the unnamed first one: on screen, undoable, the version untouched
    a.ses.track(); const undo0 = a.ses.undoStack.length;
    vs = (await a.ses.versions('Sectional')).versions;
    const first = vs.find((v) => v.n === 1), keep = JSON.stringify(fh.versions.get('tint').get('Sectional'));
    ok(await a.ses.openVersion('Sectional', first) && a.state.color === 'teal' && said(a.state.status) === 'session.opened-label-undo-goes-back', 'a version opens', a.state.status);
    a.ses.track();
    ok(a.ses.undoStack.length === undo0 + 1 && JSON.stringify(fh.versions.get('tint').get('Sectional')) === keep, 'as one undo step, and nothing of the versions changed');
    a.ses.undo(); a.ses.track();
    ok(a.state.color !== 'teal', 'Undo goes back to what was there', a.state.color);
    // rename, pin, unpin, save over, delete
    ok(await a.ses.labelVersion('Sectional', first, { label: 'The start' }), 'rename');
    vs = (await a.ses.versions('Sectional')).versions;
    ok(vs.find((v) => v.n === 1).label === 'The start' && vs.find((v) => v.n === 1).pinned, 'naming an unnamed version pins it');
    ok(await a.ses.labelVersion('Sectional', first, { pinned: false }) && !(await a.ses.versions('Sectional')).versions.find((v) => v.n === 1).pinned, 'unpin');
    a.set({ color: 'ochre' }); a.ses.track();
    ok(await a.ses.putVersion('Sectional', first) && fh.versions.get('tint').get('Sectional').list.find((v) => v.n === 1).doc.color === 'ochre', 'Save over writes what is on screen into the version');
    ok(fh.versions.get('tint').get('Sectional').list.find((v) => v.n === 1).label === 'The start', 'and keeps its name');
    ok(await a.ses.deleteVersion('Sectional', first) && !(await a.ses.versions('Sectional')).versions.some((v) => v.n === 1), 'delete');
    // a version made by a newer schema is listed and refused on open, in words; the screen stays
    const V = fh.versions.get('tint').get('Sectional');
    V.list.unshift({ n: V.next++, label: 'From the future', pinned: true, at: ++fh.at, appVersion: 'v9.0.0', by: 'named', sum: 'x', doc: Object.assign(vdoc('violet'), { schema: 9, appVersion: 'v9.0.0' }) });
    vs = (await a.ses.versions('Sectional')).versions;
    ok(vs[0].label === 'From the future', 'a newer schema’s version is listed');
    ok(!(await a.ses.openVersion('Sectional', vs[0])) && a.state.color === 'ochre' && said(a.state.status) === 'session.could-not-open-label-why' && /schema/.test(a.state.status),
      'and refused on open in words, the design on screen kept', a.state.status);
    // a version whose file went missing: listed, refused on open
    V.list[0].missing = true;
    ok(!(await a.ses.openVersion('Sectional', (await a.ses.versions('Sectional')).versions[0])) && said(a.state.status) === 'session.could-not-open-label-why', 'a missing file is refused on open', a.state.status);
    V.list.shift();
    // ten pinned: a plain save still saves, with no version, and says so; Save this version is refused, nothing saved
    for (let i = 0; i < 12; i++) await a.ses.saveVersion({ name: 'Sectional', doc: vdoc('c' + i) }, 'p' + i);
    vs = (await a.ses.versions('Sectional')).versions;
    ok(vs.length === 10 && vs.every((v) => v.pinned) && a.ses.versionsFull({ versions: vs, cap: 10 }), 'ten pinned: the eleventh and twelfth named saves were refused', vs.length);
    ok(said(a.state.status) === 'session.version-not-kept-why' && /Every version is pinned/.test(a.state.status), 'Save this version over ten pins is refused in those words', a.state.status);
    ok(fh.drafts.get('tint').get('Sectional').color === 'c7', 'and the refused ones saved nothing (two pinned before, eight fitted)', fh.drafts.get('tint').get('Sectional').color);
    ok(await a.ses.saveDraft({ name: 'Sectional', doc: vdoc('plain') }) && said(a.state.status) === 'session.line-every-version-is-pinned' && fh.drafts.get('tint').get('Sectional').color === 'plain',
      'Save to library over ten pins saves, keeps no version, and says every version is pinned', a.state.status);
    ok((await a.ses.versions('Sectional')).versions.length === 10, 'still ten');
    // the store down: said, and the design stays on screen
    fh.versionsDown = true;
    const col = a.state.color;
    let threw = null; try { await a.ses.versions('Sectional'); } catch (e) { threw = e; }
    ok(threw && threw.status === 503, 'a list with the store down throws the hub’s answer', threw && threw.message);
    ok(!(await a.ses.labelVersion('Sectional', vs[0], { pinned: false })) && said(a.state.status) === 'session.version-not-changed-why' && a.state.color === col, 'a change with the store down is said, the design kept', a.state.status);
    fh.versionsDown = false;
    // forget all takes them with the entry; Discard changes leaves them
    await a.ses.forgetEntry('Sectional', 'draft');
    ok(fh.versions.get('tint').has('Sectional'), 'Discard changes leaves the versions');
    fh.drafts.get('tint').set('Sectional', Object.assign(vdoc('x'), { saved: { name: 'Sectional', at: ++fh.at } }));
    await a.ses.forgetEntry('Sectional', 'all');
    ok(!fh.versions.get('tint').has('Sectional'), 'forgetting the entry takes its versions');
    // a site: no version route is asked, the panel says where its versions are; off the hub, none
    global.GorbHost = { kind: 'web' }; location.pathname = '/v1.0.0/';
    const w = mk(); fh.calls.length = 0;
    ok(!w.ses.versionsHere() && (await w.ses.versions('Sectional')) === null && !(await w.ses.openVersion('Sectional', { n: 1 })) && !fh.calls.some((u) => /version/.test(u)),
      'a site asks no version route', fh.calls.join());
    ok(!(await w.ses.saveVersion({ name: 'Sectional', doc: vdoc('x') }, 'x')) && said(w.state.status) === 'session.versions-are-kept-on-the-hub', 'and Save this version there says why not', w.state.status);
    delete global.GorbHost; location.pathname = '/';
    const off = mk();
    ok(!off.ses.versionsHere() && (await off.ses.versions('Sectional')) === null, 'off the hub there are none');
    location.pathname = ON_HUB;
  }

  // ---- C-2 (motion-design.md §5): the strips beside the bake that stands kept ----
  {
    const WEB = { kind: 'web', api: '/studio-api', designIds: true };
    const keepVer = window.__ORB_APP, keepFetch = global.fetch;
    window.__ORB_APP = { slug: 'tint', version: 'v1.0.0' };
    sstore.clear(); store.clear(); fh.drafts.clear(); fh.themes.clear(); fh.ids.clear(); fh.calls.length = 0; fh.refuse = null;
    global.GorbHost = WEB; location.pathname = '/v1.0.0/'; location.search = '';
    const ID = 'abcdefghijklmnopqrstuv';
    const G3 = require(path.join(__dirname, '..', 'baker@1', 'orbtheme-baker.js'));
    const doc2 = (c) => ({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.0.0', color: c, size: 5 });
    const wb3 = (nm) => G3.writeBundle3({ name: nm, design: new TextEncoder().encode(JSON.stringify(doc2('teal'))),
      sections: [{ slug: 'tint', elements: [], scalars: {}, sprites: [], art: new Uint8Array(16) }] }).bytes;
    const STRIPS = { card: new Uint8Array([1, 2, 3, 4, 5]), page: new Uint8Array([9, 8, 7]),
      meta: { frames: 4, fps: 1, ms: 4000, card: { w: 288, type: 'webp' }, page: { w: 466, type: 'png' } } };
    let mot = [], asked = [], bakeAns = 0, motionAns = 0;
    // postBake runs its round detached behind the save, like the BF9 bake does: let it land
    const settle = async (n) => { for (let i = 0; i < (n || 8); i++) await new Promise((r) => setTimeout(r, 0)); };
    global.fetch = async (url, o) => {
      const u = String(url);
      if (u.startsWith('/studio-api/theme/motion')) { asked.push({ u, o }); return { ok: !motionAns, status: motionAns || 200, json: async () => ({ ok: false, error: 'the site would not take it' }) }; }
      if (u.startsWith('/studio-api/theme/bake')) { asked.push({ u, o }); return { ok: !bakeAns, status: bakeAns || 200, json: async () => (bakeAns ? { ok: false, error: 'the site would not take it' } : { ok: true }) }; }
      return fh.fetch(u.replace(/^\/studio-api/, '/api'), o);
    };
    const parts = (o) => Promise.all(Array.from(o.body, async (p) => ({ name: p[0], type: p[1] && p[1].type, bytes: new Uint8Array(await p[1].arrayBuffer()) })));
    const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
    const motAsked = () => asked.filter((a) => /theme\/motion/.test(a.u));
    const app = mk({ bake: async () => { mot.push('bake'); return wb3(app.ses.bakeName('One') || 'One'); }, motion: async () => { mot.push('motion'); return STRIPS; } });
    const p1 = await app.ses.postBake({ name: 'One' }, { design: ID, version: 7 }, true);
    await settle();
    const m1 = motAsked();
    ok(p1 === true && m1.length === 1, 'the bake that stood was followed by one motion post');
    ok(m1[0] && m1[0].u === '/studio-api/theme/motion?app=tint&design=' + ID + '&version=7', 'to the door beside the bake\u2019s, keyed by design and version', m1[0] && m1[0].u);
    const q1 = m1[0] && m1[0].o;
    ok(q1 && q1.method === 'POST' && q1.body instanceof FormData && !(q1.headers && Object.keys(q1.headers).some((h) => /^content-type$/i.test(h))),
      'a POST with a FormData body and no Content-Type of ours');
    const pr1 = q1 && await parts(q1);
    ok(pr1 && pr1.map((p) => p.name).join() === 'meta,card,page', 'the parts ride in the order the site reads them', pr1 && pr1.map((p) => p.name).join());
    ok(pr1 && pr1[0].type === 'application/json' && JSON.stringify(JSON.parse(String(await new Response(pr1[0].bytes).text()))) === JSON.stringify(STRIPS.meta),
      'the meta first, as the recorder wrote it');
    ok(pr1 && pr1[1].type === 'image/webp' && same(pr1[1].bytes, STRIPS.card) && pr1[2].type === 'image/png' && same(pr1[2].bytes, STRIPS.page),
      'each strip typed by the meta, not by its bytes');
    // a shared design: the credited bake is followed by the same strips, re-posted untouched
    app.ses.apply(Object.assign(doc2('teal'), { shared: { name: 'One by @greg' } }), 'the shared design');
    const p2 = await app.ses.postBake({ name: 'One' }, { design: ID, version: 8 }, true);
    await settle();
    const m2 = motAsked();
    ok(p2 === true && m2.length === 3 && !/&kind=/.test(m2[1].u) && /&kind=credited$/.test(m2[2].u),
      'the credited round posts its own motion, and the credited url says so', JSON.stringify(m2 && m2.map((a) => a.u.slice(-24))));
    ok(m2[2].u === '/studio-api/theme/motion?app=tint&design=' + ID + '&version=8&kind=credited', 'keyed the same way, kind last', m2[2].u);
    ok(mot.filter((x) => x === 'motion').length === 2, 'the recorder ran once per bake run, not once per round', String(mot.length));
    const prA = await parts(m2[1].o), prB = await parts(m2[2].o);
    ok(prA[1].bytes.length === 5 && prB[1].bytes.length === 5 && prA.map((p) => p.name + p.type).join() === prB.map((p) => p.name + p.type).join(),
      'and the credited post carries the same strips, not a second recording');
    // silent as stone: 403, 409, 500 cost nothing; no motion, no post; a dead recorder says no word
    const sw = (n) => { motionAns = n; asked.length = 0; };
    const w1 = mk({ bake: async () => wb3('One'), motion: async () => STRIPS });
    const sRes = [];
    for (const st of [403, 409, 500]) { sw(st); const r = await w1.ses.postBake({ name: 'One' }, { design: ID, version: 9 }, true); await settle(); sRes.push([r, motAsked().length, w1.state.status]); }
    ok(sRes.every(([r, n]) => r === true && n === 1) && sRes.every(([, , line]) => line === ''),
      'a refused motion post is silent: the bake stands, the save never hears of it', JSON.stringify(sRes.map(([r, n]) => [r, n])));
    sw(0); bakeAns = 500; asked.length = 0;
    const w2 = mk({ bake: async () => wb3('One'), motion: async () => STRIPS });
    const r2 = await w2.ses.postBake({ name: 'One' }, { design: ID, version: 9 }); await settle();
    ok(r2 && motAsked().length === 0 && said(w2.state.status) === 'session.couldn-t-prepare-the-quick',
      'a bake the site refused posts no motion beside it');
    bakeAns = 0; asked.length = 0;
    const w3 = mk({ bake: async () => wb3('One') });
    const r3 = await w3.ses.postBake({ name: 'One' }, { design: ID, version: 9 }); await settle();
    ok(r3 && motAsked().length === 0,
      'an app with no recorder posts nothing motion-shaped and the bake is unharmed');
    const w4 = mk({ bake: async () => wb3('One'), motion: async () => { throw new Error('the recorder fell over'); } });
    const r4 = await w4.ses.postBake({ name: 'One' }, { design: ID, version: 9 }); await settle();
    ok(r4 && motAsked().length === 0,
      'and a recorder that throws costs nothing either');
    const w5 = mk({ bake: async () => wb3('One'), motion: async () => null });
    const r5 = await w5.ses.postBake({ name: 'One' }, { design: ID, version: 9 }); await settle();
    ok(r5 && motAsked().length === 0 && said(w5.state.status) === '',
      'a recorder that answers null (an encode that failed) posts nothing, and the bake stands');
    global.fetch = keepFetch; window.__ORB_APP = keepVer; delete global.GorbHost; location.pathname = ON_HUB;
  }

  // ---- R7 (motion-preview-design.md): a Save As from an opened design names its source ----
  {
    const WEB = { kind: 'web', api: '/studio-api', designIds: true };
    sstore.clear(); store.clear(); fh.drafts.clear(); fh.themes.clear(); fh.ids.clear(); fh.calls.length = 0;
    global.GorbHost = WEB; location.pathname = '/v1.0.0/'; location.search = '';
    const keepVer = window.__ORB_APP; window.__ORB_APP = { slug: 'tint', version: 'v1.0.0' };
    global.fetch = (url, o) => fh.fetch(String(url).replace(/^\/studio-api/, '/api'), o);
    const ID2 = 'zyxwvutsrqponmlkjihgfe';
    const dsg = (c) => ({ format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.0.0', color: c, size: 5 });
    const a = mk(); a.ses.opened = { id: ID2, name: 'One' };
    ok(await a.ses.saveAs({ name: 'Copy', doc: dsg('teal') }), 'a Save As from an opened design saves');
    const su = fh.calls.filter((u) => /design\/save/.test(u)).slice(-1)[0];
    ok(su.includes('&saveAs=1') && su.includes('&from=' + ID2), 'and the url carries the lineage pair: saveAs and from, beside the name', su);
    ok(/&name=Copy&saveAs=1$/.test(su), 'the url still ends exactly the way every save url ended', su.slice(-30));
    const b = mk();
    ok(await b.ses.saveDraft({ name: 'Fresh', doc: dsg('teal') }), 'the first save of a new design saves');
    const su2 = fh.calls.filter((u) => /design\/save/.test(u)).slice(-1)[0];
    ok(su2 === '/api/design/save?app=tint&name=Fresh&saveAs=1', 'nothing opened: the old url, exactly, with no from at all', su2);
    window.__ORB_APP = keepVer; delete global.GorbHost; location.pathname = ON_HUB;
  }

  console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw: ' + (e && e.stack || e)); process.exit(1); });
