#!/usr/bin/env node
// host@1 (theme-editor-kit-plan §8): the editor page Orb Manager owns, driven with a made-up
// app ("tint") so nothing of a real app's can hide in it. A small hooks runtime stands in
// for React (state, refs, memos and effects, re-rendering until it settles; components
// below the editor are expanded with throwaway hooks), the hub is fake-hub.js, and the orb's
// home, places and units are answered here. What the host owns is held: the start step's
// order and its starts, the views (the address, init, show, active, the place list, the two
// rows and their captions), the frame clock (dt only on a tick), Panel and Split, kept parts
// (a promise drawing again, fresh), Reset, the pointer in glass px, the app's own state, the
// Render step, and off the hub.
//
//   node headless-host.test.js
'use strict';
const path = require('path');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
// a hang guard, not a pace: the merged v1.9.1 suite (journal + sheet + Go to + Versions) runs ~40 s
setTimeout(() => { console.log('FAIL timed out (' + checked + ' checks run)'); process.exit(1); }, 90000);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

/* ---- a hooks runtime: enough React for one editor ---- */
const FRAG = Symbol('fragment');
const same = (a, b) => !!a && !!b && a.length === b.length && a.every((x, i) => Object.is(x, b[i]));
let cur = null;
global.window = globalThis;
global.__keys = []; global.addEventListener = (t, f) => { if (t === 'keydown') global.__keys.push(f); };
global.removeEventListener = (t, f) => { if (t === 'keydown') global.__keys = global.__keys.filter((x) => x !== f); };
global.React = {
  Fragment: FRAG,
  createElement: (type, props, ...kids) => ({ type, props: props || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false) }),
  useState(init) {
    const H = cur, i = H.i++;
    if (!(i in H.hooks)) H.hooks[i] = { v: typeof init === 'function' ? init() : init };
    const slot = H.hooks[i];
    return [slot.v, (x) => { const nv = typeof x === 'function' ? x(slot.v) : x; if (!Object.is(nv, slot.v)) { slot.v = nv; H.dirty = true; } }];
  },
  useRef(v) { const H = cur, i = H.i++; if (!(i in H.hooks)) H.hooks[i] = { current: v }; return H.hooks[i]; },
  useMemo(fn, deps) { const H = cur, i = H.i++, s = H.hooks[i]; if (!s || !same(s.deps, deps)) H.hooks[i] = { v: fn(), deps }; return H.hooks[i].v; },
  useCallback(fn, deps) { return React.useMemo(() => fn, deps); },
  useEffect(fn, deps) {
    const H = cur, i = H.i++, s = H.hooks[i];
    if (!s || !deps || !same(s.deps, deps)) H.effects.push(() => { if (s && s.cleanup) s.cleanup(); const c = fn(); H.hooks[i] = { deps, cleanup: typeof c === 'function' ? c : null }; });
  },
  useLayoutEffect() { /* the glass measures itself in a browser */ },
};
// a canvas: a 2d context that answers every call, and a box 466 px across at the origin
const ctxCalls = [];
const fakeCtx = () => new Proxy({}, { get: (o, k) => k in o ? o[k] : k === 'getImageData' ? () => ({ data: new Uint8ClampedArray(466 * 466 * 4) }) : (...a) => { ctxCalls.push(k); }, set: (o, k, v) => { o[k] = v; return true; } });
const fakeCanvas = () => ({ width: 466, height: 466, getContext: fakeCtx, getBoundingClientRect: () => ({ left: 0, top: 0, width: 233, height: 233 }), toDataURL: () => 'data:image/jpeg;base64,AA' });
// a body element: enough of one for the journal's own question sheet (session.js's domOffer)
const elOf = (tag) => ({ tagName: String(tag).toUpperCase(), className: '', textContent: '', attrs: {}, kids: [], parentNode: null, style: {}, focus() {}, select() {},
  setAttribute(k, v) { this.attrs[k] = v; }, appendChild(c) { c.parentNode = this; this.kids.push(c); return c; },
  removeChild(c) { this.kids = this.kids.filter((x) => x !== c); c.parentNode = null; return c; },
  addEventListener() {}, removeEventListener() {} });
const boxes = [];
const modal = () => boxes.filter((b) => b.parentNode)[0] || null;
const walk = (n, f, out) => { out = out || []; if (n && f(n)) out.push(n); (n.kids || []).forEach((k) => walk(k, f, out)); return out; };
const said = () => { const m = modal(); const t = (n) => (n.textContent || '') + (n.kids || []).map(t).join(''); return m ? t(m) : ''; };
const asked = () => (modal() ? walk(modal(), (n) => n.tagName === 'BUTTON').map((b) => b.textContent).join('|') : '');
const answer = async (H, label) => {
  const b = walk(modal(), (n) => n.tagName === 'BUTTON' && n.textContent === label)[0];
  if (!b) throw new Error('no question button ' + label + ' [' + asked() + ']');
  b.onclick(); await wait(20); H.render(); await H.settle();
};
global.document = { createElement: (tag) => (!tag || tag === 'canvas' ? fakeCanvas() : elOf(tag)), getElementById: () => null,
  addEventListener() {}, removeEventListener() {},
  body: { appendChild(c) { c.parentNode = this; boxes.push(c); }, removeChild(c) { const i = boxes.indexOf(c); if (i >= 0) boxes.splice(i, 1); } } };
const glass = fakeCanvas();
// expand function components with throwaway hooks, and hand the canvas its ref
const expand = (n) => {
  if (n == null || typeof n !== 'object') return n;
  if (typeof n.type === 'function') {
    if (n.type.name === 'FitButton') global.__lastFit = n.props.fit;
    const was = cur; cur = { hooks: {}, i: 0, effects: [] };
    try { return expand(n.type(Object.assign({}, n.props, n.kids.length ? { children: n.kids.length === 1 ? n.kids[0] : n.kids } : {}))); } finally { cur = was; }
  }
  if (n.type === 'canvas' && n.props.ref && typeof n.props.ref === 'object' && n.props.width === 466) n.props.ref.current = glass;
  return Object.assign({}, n, { kids: n.kids.map(expand), props: Object.assign({}, n.props, n.props.children ? { children: undefined } : {}) });
};
function mount(Comp, props) {
  const H = { hooks: {}, i: 0, effects: [], dirty: false, tree: null };
  const render = () => {
    for (let k = 0; k < 40; k++) {
      H.i = 0; H.effects = []; H.dirty = false; cur = H;
      let t; try { t = Comp(props); } finally { cur = null; }
      H.tree = expand(t);
      H.effects.forEach((e) => e());
      if (!H.dirty) return;
    }
    throw new Error('the editor never settled');
  };
  H.render = render;
  // every effect's cleanup, as an unmount runs them: a stopped editor's clock draws nothing more
  H.unmount = () => { Object.values(H.hooks).forEach((h) => { if (h && typeof h.cleanup === 'function') h.cleanup(); }); H.render = () => {}; };
  H.settle = async (ms) => { for (let k = 0; k < 10; k++) { await wait(ms || 5); if (H.dirty) render(); } };
  render();
  return H;
}
const all = (n, f, out) => { out = out || []; if (n && typeof n === 'object') { if (f(n)) out.push(n); (n.kids || []).forEach((k) => all(k, f, out)); } return out; };
const text = (n) => (n == null ? '' : typeof n !== 'object' ? String(n) : (n.kids || []).map(text).join(''));
const by = (n, tag, cls) => all(n, (x) => x.type === tag && (!cls || String(x.props.className || '').split(' ').includes(cls)));
const button = (H, label) => by(H.tree, 'button').filter((b) => text(b).trim() === label)[0];
const press = async (H, label) => { const b = button(H, label); if (!b) throw new Error('no button ' + label); b.props.onClick({ stopPropagation() {} }); H.render(); await H.settle(); };

/* ---- the world: the runtime, the hub, an orb with home and two places ---- */
global.location = { origin: 'http://hub', search: '', pathname: '/editor/192.0.2.7/tint/' };
global.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
global.GorbBake = require(path.join(__dirname, '..', 'baker@1', 'orbtheme-baker.js'));
// the words lookup and the kit's words, loaded first as host@1/page.html loads them
require(require('path').join(__dirname, '..', 'ui@1', 'words.js'));
require(require('path').join(__dirname, '..', 'studio@1', 'words.en.js'));
['send.js', 'session.js', 'preview.js', 'measure.js'].forEach((f) => require(path.join(__dirname, '..', 'theme@1', f)));
require(path.join(__dirname, '..', 'studio@1', 'studio.js'));
require(path.join(__dirname, '..', 'host@1', 'host.js'));
const T = OrbTheme, HOST = OrbHost;
const panels = []; T.panel = (x, layers, o) => { panels.push(o.mode); return true; };
let orbAnswers = {
  home: { home: { set: true, lat: 32.75, lon: -97.33, place: 'near Fort Worth', zone: 'America/Chicago' }, tz_offset: -360 },
  // Lisbon as OS v1.2.38 answers a place (its zone and offset); London as older firmware does (none)
  places: { places: [{ i: 0, set: true, lat: 38.72, lon: -9.14, name: 'Lisbon', zone: 'Europe/Lisbon', tz_offset: 60, dst: true }, { i: 1, set: false },
    { i: 2, set: true, lat: 51.5, lon: -0.12, name: 'London' }] },
  units: { dist: 'mi' },
};
const fh = require(path.join(__dirname, 'fake-hub.js'))({ rest: async (url) => {
  const m = /^\/orb\/[\d.]+\/api\/v1\/(\w+)$/.exec(url);
  if (m && orbAnswers[m[1]]) return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(orbAnswers[m[1]])) };
  return { ok: false, status: 404, json: async () => ({ error: 'no route ' + url }) };
} });
global.fetch = async (url, o) => fh.fetch(url, o);

/* ---- the made-up app ---- */
const draws = [], made = [];
let lastFields = null, bakeWhy = null;
const tint = (name, color) => ({ name, color, size: 1 });
const app = {
  slug: 'tint', title: 'Tint', schema: 1,
  check: (d) => (d && d.color ? null : 'that design has no tint in it'),
  blank: { note: 'Plain grey', make: () => tint('Blank', 'grey') },
  templates: [{ key: 'sea', name: 'Sea', note: 'Deep blue', make: () => tint('Sea', 'blue') }, { key: 'sun', name: 'Sun', note: 'Warm', make: () => tint('Sun', 'gold') }],
  start: 'sun',
  picture: async () => fakeCanvas(),
  steps: [['colour', 'Colour'], ['shape', 'Shape']],
  parts: [{ id: 'colour', label: 'Colour', icon: 'C', also: ['shape'], note: (d) => d.color }],
  fields: (step, c) => { lastFields = { step, c }; return [c.K.Nt('', 'the ' + step + ' step')]; },
  views: [
    { key: 'size', label: 'Size', options: [['s', 'Small'], ['m', 'Medium'], ['l', 'Large']], init: 'm' },
    { key: 'mood', kind: 'select', label: 'Mood', tip: 'How it feels', options: [['calm', 'Calm'], ['storm', 'Storm']], active: (v) => v.size === 'l', idle: 'Large only' },
    { key: 'extra', label: 'Extra', options: [['a', 'A']], show: (d) => d.color === 'blue' },
    { key: 'where', kind: 'place', label: 'Place' },
  ],
  ui: { picked: 'dot' },
  play: { fps: 100, on: (v) => v.size !== 's', what: 'the tint' },
  paceBy: ['size'],
  layers: true,
  draw: (x, d, c) => {
    const p = c.part('swatch', d.color, () => { made.push(d.color); return d.color === 'blue' ? wait(30).then(() => 'slow ' + d.color) : 'fast ' + d.color; });
    const f = c.part('fresh', d.color, () => wait(30).then(() => 'fresh ' + d.color), { fresh: true });
    draws.push({ layer: c.layer, dt: c.dt, t: c.t, view: Object.assign({}, c.view), place: c.place && c.place.key, zone: c.place && [c.place.zone, c.place.offset_min], home: c.home && c.home.name, unit: c.unit, ui: c.ui, color: d.color, p, f });
  },
  pointer: {
    down: (pt, c) => { app.pointer.at = ['down', Math.round(pt[0]), Math.round(pt[1]), c.step]; c.setUi({ picked: 'grabbed' }); return true; },
    move: (pt, c) => { app.pointer.at = ['move', Math.round(pt[0]), Math.round(pt[1])]; c.set((o) => Object.assign({}, o, { size: 9 })); },
    up: () => { app.pointer.at = ['up']; },
    cursor: (c) => (c.step === 'shape' ? 'grab' : 'default'),
  },
  bake: async () => { if (bakeWhy) throw new Error(bakeWhy); return { bytes: new Uint8Array(4096) }; },
  fit: (d) => ({ rows: d.size === 9 ? 99 : 3, cap: 64 }),
};
const last = () => draws[draws.length - 1];

(async () => {
  // ---- the start step (§8.10): four ways, one at a time; New straight to editing; the start it opens on
  {
    const H = mount(HOST.Editor, { app });
    await H.settle(20);
    const way = (t) => by(H.tree, 'button', 'st-choice').filter((b) => text(by(b, 'b')[0]) === t)[0];
    ok(by(H.tree, 'button', 'st-choice').map((b) => text(by(b, 'b')[0])).join('|') === 'New|From a template|From my library|Import a file' &&
       !by(H.tree, 'div', 'st-gc').length, 'the editor opens on four ways to start, no previews under them');
    ok(/2 looks/.test(text(way('From a template'))) && /Nothing saved yet|saved design/.test(text(way('From my library'))), 'each says what it holds');
    ok(/Plain grey/.test(text(way('New'))) && !/every part present/.test(text(way('New'))),
       'the New card says the app’s own blank note, unwrapped', text(way('New')));
    ok(last().color === 'gold' && !button(H, 'Reset to Sun'), 'the design under it is the app’s start (Sun), and the start step has no Reset', last().color);
    // nothing chosen yet: the start is all there is (owner, 2026-11-08: Scope was shown, its
    // steps and layers, before anything was picked)
    let unchosenBakes = 0;
    const realBake = app.bake;
    app.bake = async (d, o) => { unchosenBakes++; return realBake(d, o); };
    await wait(1500); await H.settle();
    ok(unchosenBakes === 0, 'and nothing is baked to measure it', unchosenBakes);
    app.bake = realBake;
    const top = by(H.tree, 'header')[0];
    ok(!by(top, 'nav')[0].kids.length && !by(top, 'input').length && !button(H, 'Send') && !all(top, (x) => String(x.props.className || '').split(' ').includes('st-fit')).length &&
       !by(H.tree, 'aside')[0].kids.length, 'before a choice: no steps, no name, no Send, no readout, no layers', text(top));
    await press(H, '▶').catch(() => {});
    await wait(60);
    ok(!by(H.tree, 'button', 'st-play').length || !/Pause/.test(by(H.tree, 'button', 'st-play')[0].props.title), 'and nothing plays');
    way('From a template').props.onClick(); H.render(); await H.settle();
    const tiles = by(H.tree, 'div', 'st-gc').map((t) => text(by(t, 'b')[0]));
    ok(by(H.tree, 'h2').map(text).join() === 'From a template' && tiles.join() === 'Sea,Sun', 'From a template: the app’s templates alone', tiles.join());
    ok(text(by(H.tree, 'div', 'st-gc').filter((t) => /\bon\b/.test(t.props.className))[0] || '').indexOf('Sun') >= 0, 'the start it opened on marked');
    by(H.tree, 'div', 'st-gc')[0].props.onClick(); H.render(); await H.settle();
    ok(last().color === 'blue' && /Starting from Sea/.test(text(by(H.tree, 'div', 'st-toast')[0])), 'a tile picks its template', last().color);
    await press(H, 'Continue with Sea');
    ok(lastFields && lastFields.step === 'colour', 'Continue goes to the app’s first step', lastFields && lastFields.step);
    ok(by(by(H.tree, 'header')[0], 'nav')[0].kids.length === 4 && button(H, 'Send') && by(by(H.tree, 'header')[0], 'input').length === 1,
       'once chosen, the steps, the name and Send are there');
    // back to Start: the four again, whichever panel was open
    await press(H, 'Start');
    ok(by(H.tree, 'button', 'st-choice').length === 4, 'the Start step shows the four again');
    way('New').props.onClick(); H.render(); await H.settle();
    ok(last().color === 'grey' && lastFields.step === 'colour' && !by(H.tree, 'button', 'st-choice').length, 'New starts the blank design and goes straight to editing', last().color);
    H.unmount();
    location.search = '?start=library';
    const L = mount(HOST.Editor, { app });
    await L.settle(20);
    ok(by(L.tree, 'h2').map(text).join() === 'From my library' && !by(L.tree, 'div', 'st-gc').length, '?start=library opens on the library alone', by(L.tree, 'h2').map(text).join());
    L.unmount(); location.search = '';
  }

  // ---- land (v1.9.7): an app may name the step a chosen design lands on, by the design; a name that
  // is not one of its steps, or a land that throws, falls back to the first step
  {
    for (const [land, want, why] of [
      [(d) => (d.color === 'blue' ? 'shape' : 'colour'), 'shape', 'land(doc) picks the step from the design chosen'],
      ['shape', 'shape', 'a plain step name works too'],
      [() => 'nowhere', 'colour', 'a step the app does not have falls back to the first'],
      [() => { throw new Error('boom'); }, 'colour', 'a land that throws falls back to the first'],
    ]) {
      const H = mount(HOST.Editor, { app: Object.assign({}, app, { land }) });
      await H.settle(20);
      const way = (t) => by(H.tree, 'button', 'st-choice').filter((b) => text(by(b, 'b')[0]) === t)[0];
      way('From a template').props.onClick(); H.render(); await H.settle();
      by(H.tree, 'div', 'st-gc')[0].props.onClick(); H.render(); await H.settle();
      lastFields = null;
      await press(H, 'Continue with Sea');
      ok(lastFields && lastFields.step === want, why, lastFields && lastFields.step);
      H.unmount();
    }
  }

  // ---- the sheet mode (clock-bench-phase1-design §3.2, P1-6): an app registered with a
  // `recommend` gets the prototype's sheet instead of the four choices. A made-up app with eight
  // templates, one of them the recommended, and its own words for the sheet's one line.
  {
    global.OrbData['words:reco@en'] = { 'host.sheet-line': { text: 'Every choice gives you a reco that already hums. Change anything afterwards.' } };
    const others = ['Alpha', 'Bravo', 'Cedar', 'Delta', 'Echo', 'Foxtrot', 'Golf'].map((n) => ({
      key: n.toLowerCase(), name: n, note: 'note ' + n, make: () => tint(n, 'teal') }));
    const recoApp = {
      slug: 'reco', title: 'Reco', schema: 1,
      check: (d) => (d && d.color ? null : 'that design has no tint in it'),
      blank: { note: 'Nothing preset. You add every part yourself.', make: () => tint('Blank', 'grey') },
      templates: [{ key: 'plain', name: 'A plain reco', note: 'A reco and three dots.', make: () => tint('Untitled reco', 'plain') }].concat(others),
      recommend: 'plain',
      start: 'plain',
      picture: async () => fakeCanvas(),
      steps: [['colour', 'Colour']],
      parts: [{ id: 'colour', label: 'Colour', icon: 'C', note: (d) => d.color }],
      fields: (step, c) => { lastFields = { step, c }; return [c.K.Nt('', 'the ' + step + ' step')]; },
      draw: app.draw, bake: async () => ({ bytes: new Uint8Array(4096) }), fit: (d) => ({ rows: 3, cap: 64 }),
    };
    const realRandom = Math.random;
    let rseed = 20261122;
    Math.random = () => { rseed = (rseed * 1664525 + 1013904223) >>> 0; return rseed / 4294967296; };
    HOST.register(recoApp);   // the registering is what names the app its words file draws for
    const H = mount(HOST.Editor, { app: recoApp });
    await H.settle(20);
    const cards = by(H.tree, 'button', 'st-start');
    ok(text(by(H.tree, 'div', 'st-sheet-eyebrow')[0]) === 'New reco' && by(H.tree, 'h2').map(text).join() === 'What should we start from?',
       'the sheet wears the eyebrow and the heading the prototype gives it', by(H.tree, 'h2').map(text).join());
    ok(/already hums/.test(text(by(H.tree, 'div', 'st-cap')[0])), 'and the app’s own words for the sheet’s line', text(by(H.tree, 'div', 'st-cap')[0]));
    ok(cards.length === 3 && by(cards[0], 'b').map(text).join() === 'A plain reco' && by(cards[1], 'b').map(text).join() === 'From my designs' && by(cards[2], 'b').map(text).join() === 'Open a file',
       'three cards in a row: Recommended, From my designs, Open a file', cards.map((c) => by(c, 'b').map(text).join()).join(' | '));
    ok(text(by(cards[0], 'small')[0]) === 'Recommended' && /A reco and three dots/.test(text(cards[0])) && !by(H.tree, 'button', 'st-choice').length,
       'the first card carries the Recommended tag and the plain template’s own note, and the four choices are gone');
    const gal0 = by(H.tree, 'div', 'st-tpls')[0];
    const keys0 = by(gal0, 'div', 'st-gc').map((t) => by(t, 'b').map(text).join());
    ok(by(gal0, 'div', 'st-gc').length === 6 && HOST.START_GALLERY === 6 && keys0.indexOf('A plain reco') < 0 && new Set(keys0).size === 6,
       'the gallery shows six presets, never the recommended one, none twice', keys0.join(','));
    ok(/Or start from a finished reco/.test(text(by(H.tree, 'div', 'st-sheet-line')[0])),
       'the gallery line says what the sheet’s gallery is', text(by(H.tree, 'div', 'st-sheet-line')[0]));
    // v1.9.5 D2: the start's right pane says what the editor is now, and lists no steps (N1: none to go to)
    const startHint = by(H.tree, 'div', 'ui-mut').map(text).filter((x) => /^Start new, from one of/.test(x));
    ok(startHint.length === 1 && /list on the left/.test(startHint[0]) && !/steps after it/.test(startHint[0]) && !/Colour/.test(startHint[0]) && !/\{/.test(startHint[0]),
       'D2: the start pane describes the list and the three depths, with no step list', startHint.join(' | '));
    // v1.9.5 (owner): the gallery is shuffled once per editor load: every render after it, and every
    // Start over, shows the same handful in the same order
    const galKeys = () => by(by(H.tree, 'div', 'st-tpls')[0], 'div', 'st-gc').map((t) => by(t, 'b').map(text).join()).join(',');
    for (let k = 0; k < 10; k++) H.render();
    ok(galKeys() === keys0.join(','), 'the gallery keeps its handful across renders (one shuffle per editor load)', galKeys() + ' vs ' + keys0.join(','));
    // and across loads the shuffle still reaches every preset (a fresh load is a fresh shuffle)
    const seen = new Set();
    for (let k = 0; k < 40; k++) HOST.shuffleGallery(recoApp).forEach((t) => seen.add(t.name));
    ok(others.every((t) => seen.has(t.name)) && !seen.has('A plain reco'), 'every preset appears across enough loads, never the recommended one', [...seen].join(','));
    const expert = by(H.tree, 'div', 'st-expert')[0];
    ok(/For experts:/.test(text(expert)) && text(by(expert, 'button')[0]).includes('Start with an empty case') && text(by(expert, 'button')[0]).includes('Nothing preset. You add every part yourself.'),
       'the experts line names the empty case in the app’s own blank words', text(expert));
    ok(!by(expert, 'button').map(text).join().includes('Keep what I have'), 'and on the very first start, Keep what I have is not drawn');
    cards[0].props.onClick({}); H.render(); await H.settle(20);
    ok(last().color === 'plain' && lastFields.step === 'colour' && !by(H.tree, 'button', 'st-start').length,
       'one press on the recommended card starts from it and goes straight to editing', last().color);
    ok(by(by(H.tree, 'header')[0], 'input')[0].props.value === 'Untitled reco', 'the design it started is named Untitled reco, not the template’s name', by(by(H.tree, 'header')[0], 'input')[0].props.value);
    await press(H, 'Start');
    const cards2 = by(H.tree, 'button', 'st-start');
    ok(galKeys() === keys0.join(','), 'Start over shows the same gallery the first start showed, not a fresh shuffle', galKeys() + ' vs ' + keys0.join(','));
    const expert2 = by(H.tree, 'div', 'st-expert')[0];
    ok(cards2.length === 3 && /Keep what I have/.test(text(expert2)), 'from Start over, the sheet comes back and Keep what I have is drawn with it', text(expert2));
    const keepB = by(expert2, 'button').filter((x) => text(x).trim() === 'Keep what I have')[0];
    keepB.props.onClick({}); H.render(); await H.settle();
    ok(last().color === 'plain' && !by(H.tree, 'button', 'st-start').length, 'Keep what I have closes the sheet and changes nothing', last().color);
    await press(H, 'Start');
    by(H.tree, 'div', 'st-expert')[0].kids[1].props.onClick({}); H.render(); await H.settle(20);
    ok(last().color === 'grey' && !by(H.tree, 'button', 'st-start').length, 'the empty-case button in the experts line starts the blank and goes straight to editing', last().color);
    await press(H, 'Start');
    const tile = by(H.tree, 'div', 'st-tpls')[0];
    const tk = by(tile, 'div', 'st-gc').map((t) => by(t, 'b').map(text).join());
    by(tile, 'div', 'st-gc')[0].props.onClick(); H.render(); await H.settle(20);
    ok(last().color === 'teal' && by(by(H.tree, 'header')[0], 'input')[0].props.value === tk[0], 'one press on a gallery tile starts from that template', last().color + ' ' + tk[0]);
    await press(H, 'Start');
    const lib = by(H.tree, 'button', 'st-start')[1];
    lib.props.onClick({}); H.render(); await H.settle();
    ok(by(H.tree, 'h2').map(text).join() === 'From my library', 'From my designs opens the library list', by(H.tree, 'h2').map(text).join());
    H.unmount();
    Math.random = realRandom;
    HOST.app = app; OrbStudio.words.app = '';
  }

  // ---- nav 'list' (clock-bench-phase1 §5.2, P2-3): an app whose own list reaches every pane has no
  // step tabs (and, N1 v1.9.4, no Go to menu either); an app without nav keeps its step tabs
  {
    location.search = '?step=colour';
    const T = mount(HOST.Editor, { app });
    await T.settle(20);
    const nav0 = by(by(T.tree, 'header')[0], 'nav')[0];
    ok(nav0.kids.length === 4 && by(nav0, 'button').map(text).join() === 'Start,Colour,Shape,Render' && !by(nav0, 'select').length, 'an app without nav keeps its step tabs', by(nav0, 'button').map(text).join());
    T.unmount();
    const N = mount(HOST.Editor, { app: Object.assign({}, app, { nav: 'list' }) });
    await N.settle(20);
    // N1 (v1.9.4, owner): no Go to menu at all; the list reaches every step, and Render is its last row
    const nav1 = by(by(N.tree, 'header')[0], 'nav')[0];
    ok(!by(nav1, 'button').length && !by(N.tree, 'select').filter((x) => x.props['aria-label'] === 'Go to').length && !/Go to/.test(text(by(N.tree, 'header')[0])),
      'nav \u2018list\u2019: no step tabs and no Go to menu in the bar', text(by(N.tree, 'header')[0]));
    const rowNames = () => by(N.tree, 'span', 'st-nm').map(text);
    ok(rowNames().join() === 'Colour,Shape', 'a step a part names in its `also` is a row of its own under it', rowNames().join());
    const shapeRow = by(N.tree, 'div', 'st-lr').filter((r) => text(by(r, 'span', 'st-nm')[0]) === 'Shape')[0];
    ok(/child/.test(shapeRow.props.className) && by(shapeRow, 'button', 'st-eye')[0].props.style.visibility === 'hidden', 'indented under its part, with no eye (nothing to hide)');
    shapeRow.props.onClick(); N.render(); await N.settle();
    ok(lastFields && lastFields.step === 'shape' && /\bon\b/.test(by(N.tree, 'div', 'st-lr').filter((r) => text(by(r, 'span', 'st-nm')[0]) === 'Shape')[0].props.className),
      'picking it opens its pane, and it is the row lit', lastFields && lastFields.step);
    const rrow = () => by(N.tree, 'button', 'st-lrender')[0];
    ok(rrow() && /Render/.test(text(rrow())) && /Save, size/.test(text(rrow())) && rrow().props['aria-pressed'] === 'false', 'the list ends with the Render row', rrow() && text(rrow()));
    rrow().props.onClick(); N.render(); await N.settle();
    ok(!!by(N.tree, 'div', 'st-render').length || /Export \.orbtheme/.test(text(N.tree)), 'the Render row opens Render: size, frame rate, send, export', '');
    ok(rrow().props['aria-pressed'] === 'true', 'and shows it is open');
    by(N.tree, 'div', 'st-lr')[0].props.onClick(); N.render(); await N.settle();
    ok(lastFields && lastFields.step === 'colour' && rrow().props['aria-pressed'] === 'false', 'a part picked in the list leaves Render', lastFields && lastFields.step);
    const fitGo = global.__lastFit && global.__lastFit.go;
    ok(fitGo && fitGo.label === 'Open Render', 'the readout\u2019s panel still opens Render too');
    ok(button(N, 'Send'), 'Send stays the primary action');
    N.unmount(); location.search = '';
  }

  // ---- the views: the address leads, then init, then the first option; show, active, captions
  {
    location.search = '?size=l&mood=storm&preset=sea&where=p3';
    const H = mount(HOST.Editor, { app });
    await H.settle(20);
    ok(last().view.size === 'l' && last().view.mood === 'storm', 'the address names the views', JSON.stringify(last().view));
    ok(last().color === 'blue', 'and the start (?preset=)');
    H.unmount();
    location.search = '';
    const H2 = mount(HOST.Editor, { app });
    await H2.settle(20);
    ok(last().view.size === 'm' && last().view.mood === 'calm', 'without it a view starts at its init, else its first option', JSON.stringify(last().view));
    const rows = by(H2.tree, 'div', 'st-tool');
    ok(rows.length === 2, 'two rows under the glass', rows.length);
    const caps = by(rows[0], 'span', 'st-lab').map(text);
    ok(caps.join() === 'Size,Mood,Place', 'the upper row: the app’s views under their captions (Extra hidden: the design is not blue)', caps.join());
    // v1916-editors K1: play is the shared preview row's, beside the view and Render, as the clock's
    ok(!by(rows[0], 'button', 'st-play').length && by(rows[1], 'button', 'st-play').length === 1, 'the play button is in the preview row, the lower');
    ok(/View/.test(text(rows[1])) && /Render/.test(text(rows[1])) && !/Size/.test(text(rows[1])), 'the lower: how the glass is shown, and the render');
    const sel = by(rows[0], 'select')[0];
    ok(sel && sel.props.disabled && sel.props.title === 'Large only', 'a view that does not act here is off, its idle tip said', sel && sel.props.title);
    await press(H2, 'Large');
    const sel2 = by(by(H2.tree, 'div', 'st-tool')[0], 'select')[0];
    ok(!sel2.props.disabled && sel2.props.title === 'How it feels', 'and on when it acts');
    sel2.props.onChange({ target: { value: 'storm' } }); H2.render(); await H2.settle();
    ok(last().view.mood === 'storm', 'a dropdown’s pick reaches the frame');
    // the place list is the host's: home, then the orb's set places
    const placeOpts = by(by(H2.tree, 'div', 'st-tool')[0], 'button').map(text).filter((t) => /Home|Lisbon|London/.test(t));
    ok(placeOpts.join() === 'Home,Lisbon,London', 'a place view lists home and the orb’s set places', placeOpts.join());
    ok(last().place === 'home' && last().home === 'Home' && last().unit === 'mi', 'the frame has home (named Home), the place and the orb’s unit', JSON.stringify([last().place, last().home, last().unit]));
    ok(JSON.stringify(last().zone) === '["America/Chicago",-360]', 'home carries the orb’s zone and its offset now', JSON.stringify(last().zone));
    await press(H2, 'Lisbon');
    ok(JSON.stringify(last().zone) === '["Europe/Lisbon",60]', 'a place carries its own zone and offset, as the orb answers them', JSON.stringify(last().zone));
    await press(H2, 'London');
    ok(last().place === 'p3', 'picking a place reaches the frame', last().place);
    ok(JSON.stringify(last().zone) === '["",null]', 'a place from firmware that answers no zone has none, not a guess', JSON.stringify(last().zone));
    H2.unmount();
  }

  // ---- the frame clock: dt on a tick and only there; a view where nothing moves stops it
  {
    location.search = '?size=m&preset=sun';
    draws.length = 0;
    const H = mount(HOST.Editor, { app });
    await H.settle(20);
    const before = draws.length;
    await wait(80);
    const ticks = draws.slice(before);
    ok(ticks.length >= 3 && ticks.every((d) => d.dt === 10) && ticks[ticks.length - 1].t > ticks[0].t, 'it ticks at the app’s rate, each tick 10 ms on', ticks.length + ' ticks');
    H.render();
    ok(last().dt === 0, 'a frame drawn for any other reason moves nothing', last().dt);
    await press(H, '❚❚');
    const n = draws.length; await wait(60);
    ok(draws.length === n, 'pause stops it', draws.length - n);
    await press(H, '▶');
    await press(H, 'Small');
    const play = by(H.tree, 'button', 'st-play')[0];
    ok(play.props.title === 'the tint does not move in this view' && play.props.children === undefined, 'a view it does not play in says so', play.props.title);
    const m = draws.length; await wait(60);
    ok(draws.length === m, 'and does not tick', draws.length - m);
    H.unmount(); location.search = '';
  }

  // ---- Panel and Split: the host draws the layers apart and blends them
  {
    draws.length = 0; panels.length = 0;
    location.search = '?preset=sun';
    const H = mount(HOST.Editor, { app });
    await H.settle(20);
    await press(H, '❚❚');
    await press(H, 'Panel');
    const layers = draws.slice(-3).map((d) => d.layer).join();
    ok(layers === 'all,under,live' && panels[panels.length - 1] === 'panel', 'Panel: the frame, then its still and moving layers, blended', layers + ' ' + panels.join());
    await press(H, 'Split');
    ok(panels[panels.length - 1] === 'compare' && by(H.tree, 'input').some((i) => i.props.type === 'range'), 'Split blends with the wipe slider');
    await press(H, 'Design');
    const k = panels.length; H.render();
    ok(panels.length === k && last().layer === 'all', 'Design draws the frame alone');
    H.unmount();
  }

  // ---- kept parts: drawn once per key; a promise draws again when it lands; fresh is nothing till then
  {
    location.search = '?preset=sun&start=template';
    made.length = 0; draws.length = 0;
    const H = mount(HOST.Editor, { app });
    await H.settle(20);
    await press(H, '❚❚');
    ok(made.filter((c) => c === 'gold').length === 1 && last().p === 'fast gold', 'a part is made once for its key', made.join());
    await wait(50); H.render();
    ok(last().f === 'fresh gold', 'a promised part lands and is drawn');
    by(H.tree, 'div', 'st-gc')[0].props.onClick(); H.render();
    ok(last().p === 'fast gold' && last().f === null, 'while a new key’s promise is out, the last part stands; a fresh one is nothing', JSON.stringify([last().p, last().f]));
    await wait(60); await H.settle();
    ok(last().p === 'slow blue' && last().f === 'fresh blue', 'and both are drawn again when theirs lands', JSON.stringify([last().p, last().f]));
    H.unmount(); location.search = '';
  }

  // ---- Reset, the pointer, the app's own state, the fields' context
  {
    location.search = '?preset=sea&step=shape';
    const H = mount(HOST.Editor, { app });
    await H.settle(20);
    await press(H, '❚❚');
    ok(lastFields.step === 'shape' && lastFields.c.ui.picked === 'dot' && lastFields.c.unit === 'mi' && lastFields.c.home.name === 'Home' && lastFields.c.view.size === 'm', 'the fields see the view, the app’s state, home and the unit');
    const cv = by(H.tree, 'canvas').filter((c) => c.props.width === 466)[0];
    ok(cv.props.style.cursor === 'grab' && cv.props.style.touchAction === 'none', 'the app’s cursor on the glass', cv.props.style.cursor);
    let captured = false;
    cv.props.onPointerDown({ clientX: 100, clientY: 50, pointerId: 1, currentTarget: { setPointerCapture: () => { captured = true; } } });
    H.render(); await H.settle();
    ok(app.pointer.at.join() === 'down,200,100,shape' && captured, 'a press reaches the app in glass px, and is captured', app.pointer.at.join());
    ok(last().ui.picked === 'grabbed', 'the app’s own state reaches the frame');
    cv.props.onPointerMove({ clientX: 10, clientY: 10 }); H.render(); await H.settle();
    ok(app.pointer.at[0] === 'move' && /Over/.test(text(by(H.tree, 'header')[0])), 'a drag edits the design (the fit follows it)', text(by(H.tree, 'header')[0]).slice(0, 120));
    cv.props.onPointerUp({}); ok(app.pointer.at[0] === 'up', 'and lets go');
    await wait(700);                 // past the session's 600 ms burst, as a person is: the drag is its own step
    // Start over… (spec §3.3, P1-7): the bar's “Reset to <base>” is gone; what stands in its place
    // opens the Start screen over the design you were working on.
    ok(!button(H, 'Reset to Sea'), 'the top bar holds no Reset to the base any more');
    const so = button(H, 'Start over…');
    ok(!!so && /nothing changes until you pick/.test(so.props.title), 'and holds Start over… in its place, saying what it opens', so && text(so) + ' | ' + so.props.title);
    await press(H, 'Start over…');
    ok(by(H.tree, 'div', 'st-sheet').length === 1 && /Over/.test(text(by(H.tree, 'header')[0])), 'the Start screen comes up over the design you were working on');
    await press(H, 'Keep what I have');
    ok(!by(H.tree, 'div', 'st-sheet').length, 'Keep what I have closes it');
    ok(/Over/.test(text(by(H.tree, 'header')[0])), 'and leaves the design exactly as it was');
    await press(H, '↶');
    ok(!/Over/.test(text(by(H.tree, 'header')[0])), 'Undo takes the drag back');
    // the keys (owner review, 2026-11-09): Ctrl+Z and Ctrl+Shift+Z on the page, a text box's own
    const keys = (global.__keys || []).slice(-1);
    const key = (k, shift, target) => keys.forEach((f) => f({ key: k, ctrlKey: true, shiftKey: !!shift, target: target || { tagName: 'CANVAS' }, preventDefault() {} }));
    key('Z', true); H.render(); await H.settle();
    ok(keys.length === 1 && /Over/.test(text(by(H.tree, 'header')[0])), 'Ctrl+Shift+Z redoes the drag', keys.length);
    key('z'); H.render(); await H.settle();
    ok(!/Over/.test(text(by(H.tree, 'header')[0])), 'Ctrl+Z undoes it again');
    key('Z', true, { tagName: 'INPUT', type: 'text' }); H.render(); await H.settle();
    ok(!/Over/.test(text(by(H.tree, 'header')[0])), 'and in a text box the keys are the box\u2019s own');
    H.unmount(); location.search = '';
    ok(!(global.__keys || []).includes(keys[0]), 'a closed editor lets go of the keys');
  }


  // ---- §ED1: the arrow returns to where the editor was opened from, and Start again is on the
  // spine. `from` is one opaque token read off the address with the rest of the session's state:
  // it goes back out on the close and names the tooltip, and an unknown one is today's arrow.
  {
    const posted = [];
    global.parent = { postMessage: (m) => posted.push(m) };
    const KIT = global.OrbData['words:kit@en'];
    const arrowOf = (H) => by(by(H.tree, 'header')[0], 'button').filter((b) => text(b).trim() === '←')[0];
    const headRow = (H) => by(H.tree, 'div', 'st-ph')[0] || null;
    const spine = (H) => (headRow(H) ? by(headRow(H), 'button') : []);
    const barStart = (H) => by(by(H.tree, 'header')[0], 'button').filter((b) => text(b).trim() === 'Start over…')[0];
    const opened = (H) => by(H.tree, 'div', 'st-sheet').length === 1 && by(H.tree, 'button', 'st-choice').length === 4;

    // no token: the same close the arrow has always posted, and the same line on it
    location.search = '?preset=sea&step=colour';
    const H0 = mount(HOST.Editor, { app });
    await H0.settle(20);
    await press(H0, '←');
    ok(posted.length === 1 && posted[0].type === 'theme.close' && posted[0].from === null,
       'with no `from`: the arrow posts theme.close with from null', JSON.stringify(posted[0]));
    ok(arrowOf(H0).props.title === 'Back to the Themes page', 'and it carries the line it has always carried', arrowOf(H0).props.title);
    H0.unmount(); posted.length = 0;

    // a token the kit speaks for: the destination rides out, the tooltip names the place
    for (const tok of ['orb', 'page', 'manage', 'library', 'design', 'app', 'me']) {
      location.search = '?preset=sea&step=colour&from=' + tok;
      const H = mount(HOST.Editor, { app });
      await H.settle(20);
      const a = arrowOf(H);
      ok(a.props.title === KIT['host.back.' + tok].text,
         'from=' + tok + ': the tooltip says the place in the kit’s own words', a.props.title);
      ok(!/‹/.test(a.props.title) && a.props.title !== 'Back to the Themes page', 'and no token is left without a tooltip');
      posted.length = 0;
      await press(H, '←');
      ok(posted.length === 1 && posted[0].type === 'theme.close' && posted[0].from === tok,
         'from=' + tok + ': the close carries the token, opaque, to whoever framed this', JSON.stringify(posted[0]));
      H.unmount();
    }

    // a token the kit has no words for is today's arrow: the line it always had, and the token
    // still goes out as it came, because whoever launched the frame is the one who reads it
    location.search = '?preset=sea&step=colour&from=nonsense';
    const HN = mount(HOST.Editor, { app });
    await HN.settle(20);
    ok(arrowOf(HN).props.title === 'Back to the Themes page', 'an unknown token leaves the arrow’s line alone', arrowOf(HN).props.title);
    posted.length = 0;
    await press(HN, '←');
    ok(posted[0].from === 'nonsense', 'and its close still carries it, unread by the kit', JSON.stringify(posted[0]));
    HN.unmount(); posted.length = 0;

    // a token of no shape is no token, and the arrow posts from null as if none was ever sent
    for (const bad of ['../orb', 'a'.repeat(40), 'A', 'x y']) {
      location.search = '?preset=sea&step=colour&from=' + encodeURIComponent(bad);
      const H = mount(HOST.Editor, { app });
      await H.settle(20);
      ok(arrowOf(H).props.title === 'Back to the Themes page', 'a token of no shape reads the old line');
      posted.length = 0;
      await press(H, '←');
      ok(posted[0].from === null, 'and posts no destination', JSON.stringify(posted[0]) + '  for [' + bad + ']');
      H.unmount();
    }

    // Start again on the spine: the parts list’s head row, one control, the bar's own words, and
    // the same handler the Done panel's overflow item already holds (§3.3's one door).
    location.search = '?preset=sea&step=colour';
    const HB = mount(HOST.Editor, { app });
    await HB.settle(20);
    ok(!!headRow(HB) && spine(HB).length === 1, 'the head row holds exactly one control, at the top of the list',
       spine(HB).length);
    ok(spine(HB)[0].props.className === 'ui-ghost st-sm' && text(spine(HB)[0]) === 'Start over…',
       'and it is the bar’s own ghost button with the bar’s own words, no new style', spine(HB)[0].props.className + ' ' + text(spine(HB)[0]));
    ok(!!barStart(HB) && spine(HB)[0].props.onClick === barStart(HB).props.onClick,
       'spine and overflow are wired to one handler, not to two copies of the reset');
    ok(spine(HB)[0].props.title === barStart(HB).props.title, 'and they say the same thing', spine(HB)[0].props.title);
    // the flag (:421-424's shape): Start over… is the only thing that records the step being left,
    // and the sheet says so with Keep what I have. Both handles set it; neither invents its own.
    await press(HB, 'Start over…');
    ok(opened(HB), 'the overflow item draws the start screen again over the design on the screen');
    ok(!!button(HB, 'Keep what I have'), 'and the sheet says the design it opened over is kept');

    // the spine's handle: the same, from a clean mount, and it is gone once the sheet is open
    HB.unmount();
    location.search = '?preset=sea&step=colour&start=library';
    const HC = mount(HOST.Editor, { app });
    await HC.settle(20);
    ok(spine(HC).length === 1, 'the spine holds it while a step is being edited');
    spine(HC)[0].props.onClick({ stopPropagation() {} }); HC.render(); await HC.settle();
    ok(opened(HC), 'pressing it draws the start screen again over that design', by(HC.tree, 'h2').map(text).join());
    ok(!!button(HC, 'Keep what I have'), 'and the flag says it was opened over a design, not a fresh start');
    ok(spine(HC).length === 0, 'on the start step the control is not drawn, where the sheet is the control');
    await press(HC, 'Keep what I have');
    ok(!by(HC.tree, 'div', 'st-sheet').length && lastFields.step === 'colour', 'Keep what I have goes back to the step, as the bar’s does', lastFields.step);
    ok(spine(HC).length === 1 && spine(HC)[0].props.title === barStart(HC).props.title, 'and the spine holds it again');
    HC.unmount();

    // an app with no parts to list has no head row to hold it: the bar stays whole and the
    // overflow item is the way, exactly as it was. host@1 serves four apps, so it must.
    const bare = Object.assign({}, app, { title: 'Bare' });
    delete bare.parts;
    location.search = '?preset=sea&step=colour&from=orb';
    const HD = mount(HOST.Editor, { app: bare });
    await HD.settle(20);
    ok(!headRow(HD) && !spine(HD).length, 'a component-less app draws no head row, so it draws no control in one');
    ok(!!arrowOf(HD) && arrowOf(HD).props.title === KIT['host.back.orb'].text, 'and its bar’s arrow still says where it goes', arrowOf(HD).props.title);
    ok(!!button(HD, 'Send') && !!barStart(HD), 'the bar is usable, and Start again is in the overflow where it always was');
    posted.length = 0;
    await press(HD, '←');
    ok(posted[0].from === 'orb', 'whose token it posts is the app’s, not the parts list’s', JSON.stringify(posted[0]));
    HD.unmount();
    location.search = '';
    global.parent = undefined;
  }

  // ---- the preview pose's date is pinned (v192-ed, owner ruling R3). The pose always wore
  // 10:09:36 and a fixed moon; its calendar day used to ride the wall clock, so the preview,
  // its baked words and the clock's text snapshot changed at every midnight. Two child runs,
  // each with the engine loaded under a different fake Date.now (the wall clock rolled), must
  // answer the same pose; a caller that names its own date — "Pick a time", a bake's instant —
  // must still get that date, at the pose's time of day.
  {
    const { spawnSync } = require('child_process');
    const fs = require('fs');
    const os = require('os');
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pose-'));
    const probe = path.join(dir, 'probe.js');
    fs.writeFileSync(probe,
      "Date.now = () => Number(process.env.FAKE_NOW);\n" +
      "require(process.env.CLOCK_SELFTEST + '/headless-stub.js');\n" +
      'const E = global.window.WatchEngine, p = E.previewDate(), q = E.previewDate(new Date(2030, 5, 15, 8, 0, 0));\n' +
      'console.log(JSON.stringify({ p: [p.getFullYear(), p.getMonth(), p.getDate(), p.getDay(), p.getHours(), p.getMinutes(), p.getSeconds()],\n' +
      '  q: [q.getFullYear(), q.getMonth(), q.getDate(), q.getHours(), q.getMinutes(), q.getSeconds()] }));\n');
    const run = (iso) => {
      const r = spawnSync(process.execPath, [probe], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'],
        env: Object.assign({}, process.env, { FAKE_NOW: Date.parse(iso),
          CLOCK_SELFTEST: path.resolve(__dirname, '../../../../../apps/clock/editor/_selftest') }) });
      let out = null; try { out = JSON.parse(r.stdout.trim().split('\n').pop()); } catch (e) { /* reported below */ }
      return { code: r.status, out };
    };
    const A = run('2026-11-24T12:00:00Z'), B = run('2027-06-05T23:30:00Z');   // a Tuesday, then a Saturday in June
    fs.rmSync(dir, { recursive: true, force: true });
    ok(A.code === 0 && B.code === 0 && A.out && B.out, 'the engine loads and answers under a clock wound to either date', [A.code, B.code].join('/'));
    ok(A.out && B.out && JSON.stringify(A.out.p) === JSON.stringify(B.out.p),
      'the pose is the same on two different real dates', A.out && B.out && JSON.stringify([A.out.p, B.out.p]));
    ok(A.out && JSON.stringify(A.out.p) === JSON.stringify([2026, 10, 24, 2, 10, 9, 36]),
      'and it is the pinned day, at the classic time: Tuesday 24 November 2026, 10:09:36', A.out && JSON.stringify(A.out.p));
    ok(B.out && JSON.stringify(B.out.q) === JSON.stringify([2030, 5, 15, 10, 9, 36]),
      'a caller that names its date keeps it, wound to the pose’s time of day', B.out && JSON.stringify(B.out.q));
  }


  // ---- Start over… (§3.3): a template picked there starts a NEW design in the unsaved slot. The
  // design being left is left exactly as it was — its entry's bytes unchanged, its journal written
  // first — and the session's history restarts for the new one, as an open's does.
  {
    if (!fh.themes.get('tint')) fh.themes.set('tint', new Map());
    const store = fh.themes.get('tint');
    const seed = (nm, color) => store.set(nm, { design: { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v0.9.0', design: tint(nm, color) }, at: 5 });
    seed('Brass', 'gold'); seed('Copper', 'teal');
    const bytes = (nm) => JSON.stringify(store.get(nm) && store.get(nm).design);
    const steps = (nm) => { const j = (fh.journals.get('tint') || new Map()).get(nm); return (j && j.body && j.body.steps.length) || 0; };
    const edit = async (H) => {                          // a drag, as the passing block above does it:
      if (button(H, '❚❚')) await press(H, '❚❚');                              // paused, captured, drawn between every move
      const cv = by(H.tree, 'canvas').filter((c) => c.props.width === 466)[0];
      cv.props.onPointerDown({ clientX: 100, clientY: 50, pointerId: 1, currentTarget: { setPointerCapture() {} } });
      H.render(); await H.settle();
      cv.props.onPointerMove({ clientX: 10, clientY: 10 }); H.render(); await H.settle();
      cv.props.onPointerUp({}); H.render(); await H.settle();
    };
    const way = (H, t) => by(H.tree, 'button', 'st-choice').filter((b) => text(by(b, 'b')[0]) === t)[0];
    const tile = (H, nm) => by(H.tree, 'div', 'st-gc').filter((t) => text(by(t, 'b')[0]) === nm)[0];

    location.search = '?entry=Brass&step=shape';
    const H = mount(HOST.Editor, { app });
    await H.settle(20);
    ok(last().color === 'gold', 'the editor opened “Brass” from the library', last().color);
    await edit(H);
    await wait(700);                                    // past the session's 600 ms burst: the drag is its own step
    const left0 = bytes('Brass');
    const c0 = fh.calls.length;
    await press(H, 'Start over…');
    ok(by(H.tree, 'div', 'st-sheet').length === 1 && last().color === 'gold', 'and the Start screen comes up over it, drawing nothing new');
    way(H, 'From a template').props.onClick(); H.render(); await H.settle();
    tile(H, 'Sea').props.onClick(); H.render(); await H.settle(20);
    const toast = text(by(H.tree, 'div', 'st-toast')[0] || {});
    ok(last().color === 'blue' && by(H.tree, 'button', 'st-start').length === 0, 'the tile starts a new design from Sea, straight to editing', last().color);
    ok(by(by(H.tree, 'header')[0], 'input')[0].props.value === 'Sea', 'and its name is the template’s own', by(by(H.tree, 'header')[0], 'input')[0].props.value);
    ok(/Started a new tint from Sea\./.test(toast) && /“Brass” is as you left it in your library\./.test(toast), 'the line names the design left and where it stands', toast);
    ok(fh.calls.slice(c0).some((u) => /journal\/put/.test(u) && /name=Brass/.test(u)),
      'the pick wrote “Brass”’s journal to the hub before it switched', JSON.stringify(fh.calls.slice(c0).filter((u) => /journal/.test(u))));
    ok(steps('Brass') === 1 && bytes('Brass') === left0, '“Brass” is left with its one step journaled and its entry’s bytes unchanged', steps('Brass') + ' ' + (bytes('Brass') === left0));
    ok(steps('') <= 1, 'the new design’s history starts from the switch itself, not from Brass’s steps', steps(''));
    H.unmount(); location.search = '';
    store.delete('Brass'); store.delete('Copper');
  }

  // ---- Start over… over an unsaved new design: the slot would be replaced, so the host asks first
  {
    const steps = (nm) => { const j = (fh.journals.get('tint') || new Map()).get(nm); return (j && j.body && j.body.steps.length) || 0; };
    const edit = async (H) => {
      if (button(H, '❚❚')) await press(H, '❚❚');
      const cv = by(H.tree, 'canvas').filter((c) => c.props.width === 466)[0];
      cv.props.onPointerDown({ clientX: 100, clientY: 50, pointerId: 1, currentTarget: { setPointerCapture() {} } });
      H.render(); await H.settle();
      cv.props.onPointerMove({ clientX: 10, clientY: 10 }); H.render(); await H.settle();
      cv.props.onPointerUp({}); H.render(); await H.settle();
    };
    const way = (H, t) => by(H.tree, 'button', 'st-choice').filter((b) => text(by(b, 'b')[0]) === t)[0];
    const tile = (H, nm) => by(H.tree, 'div', 'st-gc').filter((t) => text(by(t, 'b')[0]) === nm)[0];
    const askedUp = async () => { for (let k = 0; k < 60; k++) { if (modal()) return true; await wait(50); } return false; };
    location.search = '?step=shape&preset=sun';
    const H = mount(HOST.Editor, { app });
    await H.settle(20);
    // a design that came from the app's own start journals too: Start over… to Sun, then an edit
    await press(H, 'Start over…');
    way(H, 'From a template').props.onClick(); H.render(); await H.settle();
    tile(H, 'Sun').props.onClick(); H.render(); await H.settle(20);
    await edit(H);
    await wait(700);                                    // the burst closes: the drag is the slot's one step
    await press(H, 'Start over…');
    ok(by(H.tree, 'div', 'st-sheet').length === 1 && last().color === 'gold', 'the screen comes up over the unsaved design', last().color);
    way(H, 'From a template').props.onClick(); H.render(); await H.settle();
    tile(H, 'Sea').props.onClick();
    ok(await askedUp(), 'replacing the unsaved slot is asked first', said() + ' [' + asked() + ']');
    ok(steps('') === 1, 'the step the edit made is on the hub by then', steps(''));
    ok(/unsaved/.test(said()) && /Cancel/.test(asked()) && /Replace it/.test(asked()), 'in the words the journal asks with', said() + ' [' + asked() + ']');
    ok(last().color === 'gold', 'and the design on the screen has not changed while the question stands', last().color);
    await answer(H, 'Cancel');
    ok(last().color === 'gold' && by(H.tree, 'div', 'st-sheet').length === 1, 'Cancel leaves the question’s design where it was', last().color);
    tile(H, 'Sea').props.onClick();
    await askedUp();
    await answer(H, 'Replace it');
    // v1.9.8 (owner 2026-11-28): the store kept what it replaced, so the line says so with an Undo
    // (it was "Started a new tint from Sea." before: changed on purpose)
    await H.settle(10);
    const toast = () => by(H.tree, 'div', 'st-toast')[0] || {};
    ok(last().color === 'blue' && /^Your unsaved design \(1 step\) was replaced\. It is kept for 24 hours/.test(text(toast())) && !/library/.test(text(toast())),
      'Replace it starts the new one, and says the replaced design is kept, without claiming a library copy', last().color + ' ' + text(toast()));
    const undo = by(toast(), 'button', 'st-act')[0];
    ok(!!undo && text(undo) === 'Undo replace', 'the line carries its Undo replace button', undo && text(undo));
    undo.props.onClick(); H.render(); await H.settle(20);
    ok(last().color === 'gold' && steps('') === 1, 'Undo replace puts the replaced design back on screen, its step with it', last().color + ' ' + steps(''));
    ok(!by(H.tree, 'button', 'st-act').length, 'and the Undo is gone with its line');
    // the start screen offers a replaced design back while it is kept
    await press(H, 'Start over…');
    way(H, 'From a template').props.onClick(); H.render(); await H.settle();
    tile(H, 'Sea').props.onClick();
    await askedUp(); await answer(H, 'Replace it'); await H.settle(10);
    await press(H, 'Start over…'); H.render(); await H.settle();
    way(H, 'From a template').props.onClick(); H.render(); await H.settle();
    const back = by(H.tree, 'button').filter((b) => /^Bring back the design you replaced \(1 step, Sun, \d\d:\d\d\)$/.test(text(b)))[0];
    ok(!!back, 'the start screen offers: Bring back the design you replaced (1 step, Sun, time)', by(H.tree, 'button').map(text).filter((t) => /back|Carry/.test(t)).join(' | '));
    if (back) { back.props.onClick(); H.render(); await H.settle(20); }
    ok(last().color === 'gold', 'and it brings the design back', last().color);
    H.unmount(); location.search = '';
    fh.previous.clear();
    await fh.fetch('/api/library/journal/clear?app=tint&name=');       // the block's own steps leave the slot with it
  }

  // ---- switching documents when the journal cannot be written (§3.3): asked, with the way out
  {
    if (!fh.themes.get('tint')) fh.themes.set('tint', new Map());
    const store = fh.themes.get('tint');
    const put = (nm, color, at) => store.set(nm, { design: { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v0.9.0', design: tint(nm, color) }, at: at });
    put('Brass', 'gold', 5); put('Copper', 'teal', 6);
    const steps = (nm) => { const j = (fh.journals.get('tint') || new Map()).get(nm); const s = j && j.body && j.body.steps; return (s && s.length) || 0; };
    // a drag and a rename, each past the burst: the first settles as the journal's base, the second
    // is a step (§3.6), so what follows has something the hub is asked to hold
    const edit = async (H, nm) => {
      if (button(H, '❚❚')) await press(H, '❚❚');
      const cv = by(H.tree, 'canvas').filter((c) => c.props.width === 466)[0];
      cv.props.onPointerDown({ clientX: 100, clientY: 50, pointerId: 1, currentTarget: { setPointerCapture() {} } });
      H.render(); await H.settle();
      cv.props.onPointerMove({ clientX: 10, clientY: 10 }); H.render(); await H.settle();
      cv.props.onPointerUp({}); H.render(); await H.settle();
      await wait(700);
      const i = by(by(H.tree, 'header')[0], 'input')[0];
      i.props.onChange({ target: { value: nm } }); H.render(); await H.settle();
      await wait(700);
    };
    const way = (H, t) => by(H.tree, 'button', 'st-choice').filter((b) => text(by(b, 'b')[0]) === t)[0];
    const askedUp = async (want) => { for (let k = 0; k < 60; k++) { if (!!modal() === want) return true; await wait(50); } return !!modal() === want; };
    const openRow = async (H, nm) => {
      const row = by(H.tree, 'div', 'st-lib-row').filter((r) => text(by(r, 'b')[0]) === nm)[0];
      const btn = by(row, 'button').filter((b) => text(b) === 'Open')[0];
      btn.props.onClick({ stopPropagation() {} });
    };
    const toLib = async (H) => {
      await press(H, 'Start over…');
      way(H, 'From my library').props.onClick(); H.render(); await H.settle();
      ok(by(H.tree, 'h2').map(text).join() === 'From my library', 'the library list, as ever', by(H.tree, 'h2').map(text).join());
    };
    // what an earlier block left in the journals is not this one’s business: a fresh hub here
    await fh.fetch('/api/library/journal/clear?app=tint&name=');
    await fh.fetch('/api/library/journal/clear?app=tint&name=Brass');
    await fh.fetch('/api/library/journal/clear?app=tint&name=Copper');
    location.search = '?entry=Brass&step=shape';
    const H = mount(HOST.Editor, { app });
    await H.settle(20);
    await edit(H, 'Edited');
    fh.journalDown = true;                                       // and now the hub will not hold it
    await toLib(H);                                              // the leave itself is the write's due
    await openRow(H, 'Copper');
    ok(await askedUp(true), 'the switch waits for the write that will not land, and asks', said() + ' [' + asked() + ']');
    ok(/Your changes to “Edited” are not kept/.test(said()) && /Try again/.test(asked()) && /Open without keeping them/.test(asked()) && /Cancel/.test(asked()),
      'in its three questions, named for the design being left', said() + ' [' + asked() + ']');
    ok(last().color === 'gold', 'and Copper is not opened while the question stands', last().color);
    await answer(H, 'Cancel');
    ok(last().color === 'gold' && by(H.tree, 'div', 'st-sheet').length === 1, 'Cancel leaves the design being left', last().color);
    await openRow(H, 'Copper');
    await askedUp(true);
    await answer(H, 'Try again');
    ok((await askedUp(true)) && /Try again/.test(asked()), 'Try again with the hub still down: refused again, the question stands again', asked());
    fh.journalDown = false;
    await answer(H, 'Try again');
    ok(await askedUp(false) && last().color === 'teal', 'Try again with the hub back: the write lands and the switch goes on', last().color);
    ok(steps('Brass') >= 1, 'and the step that could not be written is on the hub now', steps('Brass'));
    // the same again over Copper, this time ending the way the owner can always end it
    fh.journalDown = true;
    await edit(H, 'Moved');
    await toLib(H);
    await openRow(H, 'Brass');
    ok(await askedUp(true) && /Your changes to “Moved” are not kept/.test(said()),
      'a second switch asks again while the hub is still down', said());
    await answer(H, 'Open without keeping them');
    ok(last().color === 'gold', 'and going without it opens the design', last().color);
    // a refusal that stops the journal keeps asking its question: only going without is left
    fh.journalDown = false;
    fh.journalRefuse = { status: 409, error: 'held elsewhere' };
    location.search = '?entry=Copper&step=shape';
    H.unmount();
    const H2 = mount(HOST.Editor, { app });
    await H2.settle(20);
    await edit(H2, 'Renamed');
    await toLib(H2);
    await openRow(H2, 'Brass');
    ok(await askedUp(true) && /Your changes to “Renamed” are not kept/.test(said()),
      'a journal the hub refused outright asks the same question at the next switch', said());
    await answer(H2, 'Open without keeping them');
    ok(last().color === 'gold', 'and going without it opens the design', last().color);
    H2.unmount(); location.search = '';
    fh.journalDown = false; fh.journalRefuse = null;
    store.delete('Brass'); store.delete('Copper');
  }

  // ---- the Render step and the live size: baked a pause after the last edit, kept for Send and
  // Export, said in the top bar and on Render; an app's refusal said there; an edit starts the wait again
  {
    HOST.SIZE_PAUSE_MS = 300;
    let bakes = 0;
    const was = app.bake;
    app.bake = async (d, o) => { bakes++; return was(d, o); };
    location.search = '?step=render&preset=sun';
    const H = mount(HOST.Editor, { app });
    await H.settle(20);
    await press(H, '❚❚');
    const big = by(H.tree, 'button', 'st-big').map((b) => text(by(b, 'b')[0]));
    // the save flow (editor-save §2.1, on purpose): Save and Save as new design live in the top bar
    ok(big.join(' / ') === 'Send to orb / Export .orbtheme', 'Render: send, export (no saves here, and Check the bake is gone)', big.join(' / '));
    const sizeLine = () => text(by(H.tree, 'div', 'hs-size')[0]);
    // the fit is a button now (its click shows the readings): found by its class, whatever the tag
    const fitText = () => text(all(H.tree, (x) => String(x.props.className || '').split(' ').includes('st-fit'))[0]);
    ok(/Measuring its size once you stop changing it/.test(sizeLine()) && /…$/.test(fitText()), 'before the pause it says it will measure', sizeLine() + ' / ' + fitText());
    await wait(350); await H.settle(10);
    ok(bakes === 1 && /^Size4 KB of the 8,320 KB an orb takes \(0%\) · baked in /.test(sizeLine()), 'after it, the size against what an orb takes', sizeLine());
    ok(/· 4 KB$/.test(fitText()), 'and in the top bar, in the same KB', fitText());
    const e = by(H.tree, 'button', 'st-big')[1];          // Export: the kept bake, no second one
    window.showSaveFilePicker = async () => { const x = new Error('closed'); x.name = 'AbortError'; throw x; };
    e.props.onClick(); await wait(30); H.render(); await H.settle(10);
    ok(bakes === 1, 'Export sends the kept bake: nothing changed, nothing baked again', bakes);
    // an edit starts the wait again; two edits inside it bake once
    by(H.tree, 'input').filter((i) => /name/i.test(i.props.placeholder || ''))[0].props.onChange({ target: { value: 'Sun 2' } }); H.render();
    await wait(60);
    by(H.tree, 'input').filter((i) => /name/i.test(i.props.placeholder || ''))[0].props.onChange({ target: { value: 'Sun 3' } }); H.render();
    ok(/Measuring/.test(sizeLine()), 'an edit puts the size back to measuring', sizeLine());
    await wait(80); await H.settle(5);
    ok(bakes === 1, 'an edit inside the pause restarts it', bakes);
    await wait(400); await H.settle(10);
    ok(bakes === 2 && /^Size4 KB/.test(sizeLine()), 'and the pause after the last edit bakes once', bakes + ' ' + sizeLine());
    // E6: the frame rate, once the size settles: each paceBy option measured, a view the app
    // does not play in still, and the top bar's fit given the rate of the view on the glass
    await wait(900); H.render(); await H.settle(20);
    const rate = () => text(by(H.tree, 'div', 'hs-size')[1]);
    ok(/Small still: nothing moves/.test(rate()) && /Medium about 20 of 20 frames a second/.test(rate()) && /Large about 20 of 20 frames a second/.test(rate()),
       'Render lists each paceBy option’s rate; a view it does not play in is still', rate());
    ok(/· 20 fps · /.test(fitText()), 'the top bar says the rate of the view on the glass', fitText());
    // an app's refusal is the readout's line, and Send's
    bakeWhy = 'pick a picture first';
    by(H.tree, 'input').filter((i) => /name/i.test(i.props.placeholder || ''))[0].props.onChange({ target: { value: 'Sun 4' } }); H.render();
    await wait(450); await H.settle(10);
    // N1 (v1.9.4): the readout's first word says it (never Fits beside a red dot), the rate kept
    ok(/Not baked: pick a picture first/.test(sizeLine()) && /^Not baked( · \d+(\.\d+)? fps)?$/.test(fitText()), 'an app’s refusal is said on Render and in the top bar', sizeLine() + ' | ' + fitText());
    bakeWhy = null;
    // a theme an orb will not take says so
    const big2 = HOST.sizeWords({ state: 'done', bytes: 9 << 20, ms: 1500 }, GorbBake.THEME_UPLOAD_MAX);
    ok(big2.over && /an orb will refuse it/.test(big2.line) && big2.short === '9,216 KB', 'a theme past what an orb takes is said to be refused', big2.line);
    H.unmount(); app.bake = was; delete window.showSaveFilePicker;
    location.search = ''; location.pathname = '/';
    const off = mount(HOST.Editor, { app });
    ok(/Open this editor from Orb Manager/.test(text(off.tree)) && !by(off.tree, 'canvas').length, 'off the hub it says where it opens');
    off.unmount();
    location.pathname = '/editor/192.0.2.7/tint/';
  }

  // ---- an orb with no home and no places: the place control is home's alone; home: false hides it
  {
    orbAnswers = { home: { home: { set: false } }, places: { places: [] }, units: {} };
    const H = mount(HOST.Editor, { app: Object.assign({}, app, { views: [app.views[3], { key: 'away', kind: 'place', home: false, label: 'Away' }] }) });
    await H.settle(20);
    const caps = by(by(H.tree, 'div', 'st-tool')[0], 'span', 'st-lab').map(text);
    ok(caps.join() === 'Place' && last().place === null, 'no places set: home’s place view shows Home alone, a home-less one shows no control, and the frame has no place', caps.join() + ' ' + last().place);
    ok(last().unit === 'km', 'and the unit is km', last().unit);
    H.unmount();
  }

  // ---- a stateful app (§8.12): its own state the truth, its own panes; the host's design mirrors it
  {
    orbAnswers = { home: { home: { set: false } }, places: { places: [] }, units: {} };
    const adopted = [];
    let inner = null;                                   // the app's own state
    const counter = {
      slug: 'tint', title: 'Counter', schema: 1, check: (d) => (d && typeof d.n === 'number' ? null : 'no counter'),
      blank: { note: 'zero', make: () => ({ name: 'Zero', n: 0 }) },
      templates: [{ key: 'ten', name: 'Ten', note: 'ten', make: () => ({ name: 'Ten', n: 10 }) }],
      start: 'ten', picture: async () => fakeCanvas(), steps: [['count', 'Count']],
      adopt: (d) => { adopted.push(d.n); inner = { name: d.name, n: d.n }; },
      panes: {
        left: (c) => React.createElement('div', { className: 'ctr-left' }, 'count ' + (inner ? inner.n : '?')),
        right: (c) => React.createElement('button', { className: 'ctr-inc', onClick: () => { inner = { name: inner.name, n: inner.n + 1 }; c.push(Object.assign({}, inner)); } }, 'Add one'),
        stage: (c) => React.createElement('div', { className: 'ctr-stage', 'data-size': c.size }, String(inner ? inner.n : '')),
        tool: (c) => React.createElement('button', { className: 'ctr-tool' }, 'Guide'),
      },
      bake: async (d) => ({ bytes: new Uint8Array(1024 * (d.n + 1)) }),
      fit: () => ({ rows: 1, cap: 64 }),
      // its files have a shape of their own: n and label at the top level
      toDoc: async (d) => ({ n: d.n, label: d.name }),
      fromDoc: (doc) => (typeof doc.n === 'number' ? { name: doc.label, n: doc.n } : null),
    };
    location.search = '?preset=ten';
    const H = mount(HOST.Editor, { app: counter });
    await H.settle(20);
    ok(adopted.join() === '10', 'the app is handed the first design', adopted.join());
    ok(by(H.tree, 'div', 'ctr-stage').length === 1 && !by(H.tree, 'canvas').filter((c) => c.props.width === 466).length, 'its own stage stands in the glass, no host canvas');
    ok(by(H.tree, 'button', 'ctr-tool').length === 1 && by(H.tree, 'div', 'ctr-left').length === 1, 'its tool button and its left pane are in their slots');
    await press(H, 'Count');
    ok(by(H.tree, 'button', 'ctr-inc').length === 1, 'its right pane stands for the fields');
    by(H.tree, 'button', 'ctr-inc')[0].props.onClick(); H.render(); await H.settle();
    by(H.tree, 'button', 'ctr-inc')[0].props.onClick(); H.render(); await H.settle();
    ok(adopted.join() === '10' && inner.n === 12, 'what the app changes itself it pushes: the host is not handed it back', adopted.join() + ' ' + inner.n);
    await wait(700);
    await press(H, '↶');
    ok(adopted[adopted.length - 1] === 10 && inner.n === 10, 'Undo hands the app the design before', adopted.join());
    await press(H, 'Start');
    by(H.tree, 'button', 'st-choice').filter((b) => /New/.test(text(b)))[0].props.onClick(); H.render(); await H.settle();
    ok(adopted[adopted.length - 1] === 0 && inner.n === 0, 'New hands it the blank', adopted.join());
    // its own document shape, both ways: a save stores it; an import opens it
    location.pathname = '/editor/192.0.2.7/tint/';
    await press(H, 'Render');
    by(H.tree, 'button', 'st-save')[0].props.onClick(); await wait(30); H.render(); await H.settle();
    const saved = fh.drafts.get('tint') && fh.drafts.get('tint').get('Zero');
    ok(saved && saved.n === 0 && saved.label === 'Zero' && !('design' in saved), 'a saved design is the app’s own document', JSON.stringify(saved && { n: saved.n, label: saved.label }));
    await press(H, 'Start');
    const file = by(H.tree, 'input').filter((i) => i.props.type === 'file')[0];
    const doc = { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v1.0.0', n: 7, label: 'Seven' };
    file.props.onChange({ target: { value: 'x', files: [{ name: 'seven.orbdesign', arrayBuffer: async () => new TextEncoder().encode(JSON.stringify(doc)).buffer }] } });
    await wait(60); H.render(); await H.settle();
    ok(adopted[adopted.length - 1] === 7 && inner.name === 'Seven' && fh.drafts.get('tint').has('Seven'), 'an imported file in its shape is opened through fromDoc and kept', adopted.join());
    H.unmount(); location.search = '';
  }

  // ---- a bake that never answers frees the queue in words, and a press's bake can say its
  // wait (Export once sat on "Baking…" behind a bake that never finished, 2026-11-08)
  {
    const toast = (H) => text(by(H.tree, 'div', 'st-toast')[0] || null);
    let mode = 'hang', saidSeen = '';
    const bapp = Object.assign({}, app, { bake: async (d, o) => {
      if (mode === 'hang') return new Promise(() => {});
      ok(typeof o.say === 'function', 'a press hands the app a say for its waits');
      o.say('Waiting for the test'); await wait(40); Hb.render(); saidSeen = text(by(Hb.tree, 'div', 'st-toast')[0] || null);
      return { bytes: new Uint8Array(2048) };
    } });
    const cap0 = HOST.BAKE_CAP_MS; HOST.BAKE_CAP_MS = 80;
    location.search = '?step=render&preset=sun';
    const Hb = mount(HOST.Editor, { app: bapp });
    await Hb.settle(20);
    window.showSaveFilePicker = async () => { const x = new Error('closed'); x.name = 'AbortError'; throw x; };
    by(Hb.tree, 'button', 'st-big')[1].props.onClick(); await wait(250); Hb.render(); await Hb.settle(10);
    ok(/Not baked: the Tint bake did not answer in 0 s/.test(toast(Hb)), 'a bake that never answers fails in words at the cap', toast(Hb));
    mode = 'ok';
    by(Hb.tree, 'button', 'st-big')[1].props.onClick(); await wait(150); Hb.render(); await Hb.settle(10);
    ok(saidSeen === 'Waiting for the test', 'the app\u2019s wait is said on the status line while it bakes', saidSeen);
    ok(/Not exported|Exported/.test(toast(Hb)), 'and the next bake runs: the stuck one no longer holds the queue', toast(Hb));
    HOST.BAKE_CAP_MS = cap0; Hb.unmount(); location.search = '';
  }

  // ---- status notes (owner, 2026-11-09): a prompt fades, an error stays until its × or a new note
  {
    const toast = (H) => text(by(H.tree, 'div', 'st-toast')[0] || null);
    const S = OrbStudio, ms0 = S.NOTE_MS; S.NOTE_MS = 60;
    location.search = '';
    const Hn = mount(HOST.Editor, { app });
    await Hn.settle(20);
    const way = (t) => by(Hn.tree, 'button', 'st-choice').filter((b) => text(b).indexOf(t) >= 0)[0];
    way('From a template').props.onClick(); Hn.render(); await Hn.settle(10);
    by(Hn.tree, 'div', 'st-gc')[0].props.onClick(); Hn.render(); await Hn.settle(5);
    ok(/Starting from .*: Continue when you are ready/.test(toast(Hn)), 'a template pick says its prompt', toast(Hn));
    await wait(150); Hn.render(); await Hn.settle(5);
    ok(toast(Hn) === '', 'and the prompt fades', toast(Hn));
    await press(Hn, 'Continue with Sea');
    app.__bakeWhy = bakeWhy; bakeWhy = 'no hand at all';
    await press(Hn, 'Render');
    by(Hn.tree, 'button', 'st-big')[1].props.onClick(); await wait(40); Hn.render(); await Hn.settle(5);
    ok(/^Not baked: no hand at all/.test(toast(Hn)), 'a refusal is said', toast(Hn));
    await wait(150); Hn.render(); await Hn.settle(5);
    ok(/^Not baked/.test(toast(Hn)), 'and stays: an error does not fade', toast(Hn));
    by(Hn.tree, 'button', 'st-x')[0].props.onClick(); Hn.render(); await Hn.settle(5);
    ok(toast(Hn) === '', 'until its × dismisses it');
    bakeWhy = app.__bakeWhy; S.NOTE_MS = ms0; Hn.unmount();
  }

  // ---- Rebake all on the real host (Gold, 2026-11-08): it opens each stale theme and bakes
  // straight away, before React draws again, so the bake must see the opened design; a failed
  // bake is named in its own words, not the status line the open left
  {
    if (!fh.themes.get('tint')) fh.themes.set('tint', new Map());
    fh.themes.get('tint').set('Old sea', { design: { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v0.9.0', design: tint('Old sea', 'teal') }, stale: 'bundle geometry v5', at: 9 });
    const seen = [];
    const rapp = Object.assign({}, app, { bake: async (d) => { seen.push(d.color); throw new Error('the test stops here'); } });
    location.search = '?rebake=1';
    const H = mount(HOST.Editor, { app: rapp });
    await H.settle(30); await wait(80); H.render(); await H.settle(30);
    ok(seen[0] === 'teal', 'Rebake all bakes the theme it opened, not the design before it', seen.join());
    const st = text(H.tree);
    ok(/not rebaked: Old sea \(the test stops here\)/.test(st), 'and a failed bake is named in its own words', (st.match(/Rebaked[^]*?\)/) || [''])[0]);
    H.unmount(); location.search = ''; fh.themes.get('tint').delete('Old sea');
  }

  // ---- a design opened under a shared name (a site's ?shared= link) bakes under that name,
  // whatever the app's own design calls itself; the design held is not renamed
  {
    fh.themes.get('tint').set('Old sea', { design: { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v0.9.0', design: tint('Old sea', 'teal'), shared: { name: 'Old sea by @greg' } }, stale: 'bundle geometry v5', at: 9 });
    const named = [];
    const sapp = Object.assign({}, app, { bake: async (d) => { named.push(d.name); throw new Error('the test stops here'); } });
    location.search = '?rebake=1';
    const H = mount(HOST.Editor, { app: sapp });
    await H.settle(30); await wait(80); H.render(); await H.settle(30);
    ok(named[0] === 'Old sea by @greg', 'the bake takes the shared name', named.join());
    H.unmount(); location.search = ''; fh.themes.get('tint').delete('Old sea');
  }

  // ---- the Versions dialog (editor-save §2.3; clock-yes-items-design §2): the top bar's Versions
  // button opens it; its states, from a stand-in session, and its acts handed to the session or the editor
  {
    const E = mount(HOST.Editor, { app });
    await E.settle(20);
    ok(!button(E, 'Versions'), 'the start step shows no Versions button');
    by(E.tree, 'button', 'st-choice').filter((b) => text(by(b, 'b')[0]) === 'New')[0].props.onClick(); E.render(); await E.settle(60);
    ok(!by(E.tree, 'section', 'hs-vers').length && !/Save this version/.test(text(E.tree)), 'no Versions box under the stage, and no Save this version anywhere');
    await press(E, 'Versions'); await E.settle(20);
    const dlg = by(E.tree, 'div', 'st-vers')[0];
    ok(dlg && /^Versions of “/.test(text(by(dlg, 'div', 'st-mtitle')[0])) && /Older versions are always kept/.test(text(dlg)), 'the top bar’s Versions opens the dialog', dlg && text(dlg).slice(0, 120));
    await press(E, 'Close'); await E.settle(5);
    ok(!by(E.tree, 'div', 'st-vers').length, 'Close closes it');
    E.unmount();
    const row = (n, o) => Object.assign({ n, label: '', pinned: false, at: Date.now() - n * 60000, appVersion: 'v1.9.1', by: 'save', current: false, version: true }, o || {});
    const fake = (list, o) => Object.assign({
      versionsRev: 0, calls: [], fail: false, list: { versions: list, cap: 10, pinCap: 9 },
      hubOrb: () => ({ ip: '192.0.2.7', slug: 'tint' }), versionsHere: () => true,
      pinCap: (vs) => (vs && vs.pinCap > 0 ? vs.pinCap : ((vs && vs.cap) || 10) - 1),
      async versions() { if (this.fail) throw new Error('the hub is busy'); return JSON.parse(JSON.stringify(this.list)); },
      async labelVersion(nm, v, x) { this.calls.push(['label', nm, v.n, x]); return true; },
    }, o || {});
    const acts = []; let closed = 0;
    const panel = async (ses) => {
      const P = mount(HOST.VersionsDialog, { ses, name: 'Sectional', rev: 0, close: () => { closed++; },
        useVersion: async (v) => { acts.push(['use', v.n]); return true; } });
      await P.settle(40);
      return P;
    };
    let P = await panel(fake([], { versionsHere: () => false }));
    ok(/kept on Orb Studio’s design page/.test(text(P.tree)) && !button(P, 'Use as draft'), 'without versions here: where they are kept, nothing offered', text(P.tree));
    P = await panel(fake([], { versionsHere: () => false, hubOrb: () => null }));
    ok(/open this editor from Orb Manager/.test(text(P.tree)), 'off the hub: said', text(P.tree));
    P = await panel(fake([]));
    ok(/No versions yet: Save makes the first one\./.test(text(P.tree)), 'no versions: the empty line', text(P.tree));
    const down = fake([], { fail: true });
    P = await panel(down);
    ok(/could not be read: the hub is busy/.test(text(P.tree)) && button(P, 'Try again'), 'the store down: said, with Try again', text(P.tree));
    down.fail = false; down.list.versions = [row(1, { current: true })];
    await press(P, 'Try again'); await P.settle(40);
    ok(/Version 1/.test(text(by(P.tree, 'ul', 'st-vlist')[0])) && !/could not be read/.test(text(P.tree)), 'and Try again reads them', text(P.tree));
    const ses = fake([row(4, { current: true }), row(3, { label: 'Before the lume', pinned: true }), row(2, { missing: true }), row(1, { by: 'send' })]);
    P = await panel(ses);
    const lis = () => by(P.tree, 'li');
    const names = lis().map((li) => text(by(li, 'b')[0]));
    ok(names.join('|') === 'Version 4|Before the lume|Version 2|Version 1', 'rows newest first: a label, else “Version N”', names.join('|'));
    ok(/\(current\)/.test(text(lis()[0])) && !/\(current\)/.test(text(lis()[1])), 'the current version is marked', text(lis()[0]));
    ok(by(lis()[1], 'span', 'st-vpin').length === 1 && !by(lis()[0], 'span', 'st-vpin').length, 'a pinned version is marked');
    const labels = (li) => by(li, 'button').map((b) => text(b).trim());
    ok(labels(lis()[0]).join('|') === 'Rename|Pin' && labels(lis()[1]).join('|') === 'Rename|Unpin|Use as draft', 'the current row: Rename and Pin; an older one: Rename, Pin or Unpin, Use as draft', labels(lis()[0]).join('|') + ' / ' + labels(lis()[1]).join('|'));
    ok(!/Save over|Delete|Send this version|Save this version/.test(text(P.tree)), 'nothing in the dialog rewrites history: no Save over, Delete, Send this version');
    ok(/1 of 9 pins used/.test(text(P.tree)), 'the pins line', text(P.tree));
    const miss = lis()[2];
    ok(/File missing/.test(text(miss)) && by(miss, 'button').filter((b) => text(b) === 'Use as draft')[0].props.disabled, 'a missing file is listed and cannot be used', text(miss));
    by(lis()[3], 'button').filter((b) => text(b) === 'Use as draft')[0].props.onClick(); await P.settle(10);
    ok(acts.some((x) => x[0] === 'use' && x[1] === 1) && closed === 1, 'Use as draft hands the version to the editor, and the dialog closes', JSON.stringify(acts) + ' ' + closed);
    by(lis()[0], 'button').filter((b) => text(b) === 'Pin')[0].props.onClick(); await P.settle(5);
    ok(ses.calls.some((c) => c[0] === 'label' && c[2] === 4 && c[3].pinned === true), 'Pin pins it', JSON.stringify(ses.calls));
    by(lis()[1], 'button').filter((b) => text(b) === 'Unpin')[0].props.onClick(); await P.settle(5);
    ok(ses.calls.some((c) => c[0] === 'label' && c[2] === 3 && c[3].pinned === false), 'Unpin unpins it', JSON.stringify(ses.calls.slice(-1)));
    by(lis()[3], 'button').filter((b) => text(b) === 'Rename')[0].props.onClick(); P.render();
    const rn = by(P.tree, 'input')[0];
    ok(rn && rn.props.autoFocus, 'Rename is inline, in the row');
    rn.props.onChange({ target: { value: 'Sunday' } }); P.render();
    by(P.tree, 'input')[0].props.onKeyDown({ key: 'Enter' }); await P.settle(5);
    ok(ses.calls.some((c) => c[0] === 'label' && c[2] === 1 && c[3].label === 'Sunday') && !by(P.tree, 'input').length, 'Enter keeps the name', JSON.stringify(ses.calls.slice(-1)));
    by(lis()[3], 'button').filter((b) => text(b) === 'Rename')[0].props.onClick(); P.render();
    const n0 = ses.calls.length;
    by(P.tree, 'input')[0].props.onKeyDown({ key: 'Escape', stopPropagation() {} }); P.render();
    ok(!by(P.tree, 'input').length && ses.calls.length === n0 && closed === 1, 'Escape leaves the rename, changes nothing, and keeps the dialog');
    // nine pinned: a tenth refused here (one place kept for the next save); ten (from before the rule)
    P = await panel(fake([row(10, { current: true })].concat(Array.from({ length: 9 }, (x, i) => row(9 - i, { pinned: true, label: 'p' + i })))));
    const pinB = by(by(P.tree, 'li')[0], 'button').filter((b) => text(b) === 'Pin')[0];
    ok(/9 of 9 pins used/.test(text(P.tree)) && /Unpin a version first: one place is kept for your next save\./.test(text(P.tree)) && pinB.props.disabled, 'nine pinned: Pin is off and the dialog says why', text(P.tree).slice(-260));
    ok(by(by(P.tree, 'li')[1], 'button').filter((b) => text(b) === 'Unpin')[0].props.disabled === false, 'and an Unpin still works');
    P = await panel(fake(Array.from({ length: 10 }, (x, i) => row(10 - i, { pinned: true, label: 'p' + i, current: i === 0 }))));
    ok(/All places are pinned: unpin one so your saves keep their versions/.test(text(P.tree)) && /9 of 9 pins used/.test(text(P.tree)), 'ten pinned (before the rule): said as all places pinned', text(P.tree).slice(-200));
    // a hub's list says no pinCap: the editor keeps the same nine
    P = await panel(Object.assign(fake([row(1, { current: true })]), { list: { versions: [row(1)], cap: 10 } }));
    ok(/0 of 9 pins used/.test(text(P.tree)), 'a hub (no pinCap): nine all the same', text(P.tree));
  }

  // ---- Y5 (clock-yes-items-design §5, Y4a and Y4b): Your colours, on a made-up app whose colour
  // rows are host-drawn (their addresses are the paths they hand c.upd) with three roles
  {
    const H5 = HOST;
    // the palette's rules alone first: five slots at most, a non-hex slot dropped with its links,
    // a link to a slot or an address that is not there dropped, off holds no links
    const A0 = { colourAt: (d, a) => (a in d ? d[a] : undefined), setColour: (d, a, v) => Object.assign({}, d, { [a]: v }) };
    const c0 = H5.palCanon({ on: true, slots: [{ name: 'A', hex: '#111111' }, { name: 'bad', hex: 'red' }, { name: 'C', hex: '#333333' }, { hex: '#444444' }, { hex: '#555555' }, { hex: '#666666' }, { hex: '#777777' }],
      links: { x: 0, y: 1, z: 2, w: 9, gone: 0, '__proto__': 0 } }, A0, { x: '#111111', y: '#222222', z: '#333333', w: '#000000' });
    ok(c0.slots.length === 4 && c0.slots.map((x) => x.hex).join() === '#111111,#333333,#444444,#555555', 'five slots read at most, a non-hex one dropped', JSON.stringify(c0.slots.map((x) => x.hex)));
    ok(JSON.stringify(c0.links) === JSON.stringify({ x: 0, z: 1 }), 'its links dropped, the later slots re-indexed, a missing slot and a gone address dropped', JSON.stringify(c0.links));
    ok(!Object.keys(H5.palCanon({ on: false, slots: [{ hex: '#111111' }], links: { x: 0 } }, A0, { x: '#111111' }).links).length, 'off, a palette holds no links');
    ok(H5.palOut(H5.palBlank()) === null, 'a palette never used is not written at all');

    const roles = [{ addr: 'color', role: 'main', label: 'Colour' }, { addr: 'rim', role: 'main', label: 'Rim' }, { addr: 'band', role: 'main', label: 'Band' },
      { addr: 'ink', role: 'ink', label: 'Ink' }, { addr: 'glow', role: 'main', label: 'Glow' }];
    const app5 = Object.assign({}, app, {
      slug: 'tint5', title: 'Tint5',
      blank: { note: 'Plain', make: () => ({ name: 'Blank', color: '#808080', rim: '#808080', band: '#ff0000', ink: '#101010', glow: 'none', size: 1 }) },
      templates: [], start: undefined,
      colourRoles: () => roles, colourRoleNames: [['main', 'Main'], ['ink', 'Ink']],
      paletteSeed: (d) => [{ name: 'Paper', hex: '#f3efe6', role: 'main' }, { name: 'Night', hex: '#0a0a20', role: '' }],
    });
    const E5 = mount(HOST.Editor, { app: app5 });
    await E5.settle(20);
    by(E5.tree, 'button', 'st-choice').filter((b) => text(by(b, 'b')[0]) === 'New')[0].props.onClick(); E5.render(); await E5.settle(20);
    const ses = () => lastFields.c;   // the host's field context on the latest draw
    const d5 = () => ses().d;
    const co = (addr, X) => ses().K.Co('Colour', d5()[addr], (v) => ses().upd(addr, v), '', null, Object.assign({ addr }, X || {}));
    const undoN = () => { const b = by(by(E5.tree, 'header')[0], 'button').filter((x) => x.props.title === 'Undo')[0]; return b ? b.props.style && b.props.style.opacity : null; };
    ok(!co('color').yours && !by(E5.tree, 'div', 'hs-pal').length, 'off by default: a colour row is today’s picker, nothing of the palette drawn');
    await press(E5, 'Your colours…');
    const sheet = () => by(E5.tree, 'div', 'hs-pal')[0];
    const onBox = () => by(sheet(), 'input').filter((i) => i.props.type === 'checkbox')[0];
    ok(sheet() && !onBox().props.checked, 'Your colours… opens the sheet, off');
    const before = JSON.stringify(d5());
    onBox().props.onChange({ target: { checked: true } }); E5.render(); await E5.settle(5);
    ok(JSON.stringify(d5()) === before, 'turning it on changes no colour the design has', d5().color);
    const f1 = co('color', { none: true });
    ok(f1.yours && f1.yours.slots.length === 2 && f1.yours.slots[0].bg === '#f3efe6', 'on: Your colours, seeded from the app’s suggestion', JSON.stringify(f1.yours && f1.yours.slots.map((x) => x.bg)));
    ok(f1.lead === 2 && f1.opts[0].text === '∅' && f1.opts[1].text === 'A', 'None and Auto stay first, then Your colours', f1.lead);
    // pick slot 0 for colour and for ink: written and linked; rim is not
    co('color').yours.slots[0].pick(); E5.render(); await E5.settle(5);
    co('ink').yours.slots[0].pick(); E5.render(); await E5.settle(5);
    ok(d5().color === '#f3efe6' && d5().ink === '#f3efe6' && d5().rim === '#808080', 'a pick writes the slot’s hex into the field', JSON.stringify(d5()));
    ok(co('color').yours.follows === 'Paper' && co('rim').yours.follows === '', 'and links it, the others not', co('color').yours.follows);
    // a slot change: every linked field, and no other, in one undo step (past the edit burst)
    await press(E5, 'Done'); await press(E5, 'Your colours…');
    await wait(700);
    const slotIn = () => by(sheet(), 'input').filter((i) => i.props.type === 'color')[0];
    slotIn().props.onChange({ target: { value: '#204060' } }); E5.render(); await E5.settle(5);
    ok(d5().color === '#204060' && d5().ink === '#204060' && d5().rim === '#808080' && d5().band === '#ff0000', 'a slot’s change updates every linked field and no other', JSON.stringify(d5()));
    await press(E5, 'Done'); await wait(700);
    by(by(E5.tree, 'header')[0], 'button').filter((x) => x.props.title === 'Undo')[0].props.onClick(); E5.render(); await E5.settle(5);
    ok(d5().color === '#f3efe6' && d5().ink === '#f3efe6' && co('color').yours.slots[0].bg === '#f3efe6', 'one Undo puts the slot and both fields back', JSON.stringify(d5()));
    by(by(E5.tree, 'header')[0], 'button').filter((x) => x.props.title === 'Redo')[0].props.onClick(); E5.render(); await E5.settle(5);
    ok(d5().color === '#204060' && co('color').yours.follows === 'Paper', 'and Redo brings both back, still linked');
    await wait(700);
    // editing a linked field another way unlinks it, the other stays
    co('ink').opts.filter((o) => o.text === '' && o.bg && o.bg[0] === '#')[0].pick(); E5.render(); await E5.settle(5);
    ok(co('ink').yours.follows === '' && co('color').yours.follows === 'Paper', 'a hand edit unlinks that field alone', co('ink').yours.follows);
    const inkNow = d5().ink;
    await press(E5, 'Your colours…'); slotIn().props.onChange({ target: { value: '#306030' } }); E5.render(); await E5.settle(5); await press(E5, 'Done');
    ok(d5().color === '#306030' && d5().ink === inkNow, 'so a slot change no longer reaches it', d5().ink);
    // a hex typed into the linked field: unlinked too
    co('color').onHex({ target: { value: '#123456' } }); E5.render(); await E5.settle(5);
    ok(co('color').yours.follows === '' && d5().color === '#123456', 'typing a hex unlinks it');
    co('color').yours.slots[0].pick(); E5.render(); await E5.settle(5);
    await wait(700);
    // a field whose part goes away (its address no longer resolves) loses its link, and Undo brings both back
    ses().set((o) => { const n = Object.assign({}, o); delete n.color; return n; }); E5.render(); await E5.settle(5);
    ok(co('color').yours.follows === '', 'a field that is gone loses its link');
    await wait(700);
    by(by(E5.tree, 'header')[0], 'button').filter((x) => x.props.title === 'Undo')[0].props.onClick(); E5.render(); await E5.settle(5);
    ok(d5().color === '#306030' && co('color').yours.follows === 'Paper', 'and Undo brings the field and its link back together', d5().color + ' ' + co('color').yours.follows);
    // off freezes every field and drops the links; on again brings none back
    await press(E5, 'Your colours…');
    onBox().props.onChange({ target: { checked: false } }); E5.render(); await E5.settle(5);
    ok(d5().color === '#306030' && !co('color').yours, 'off: every field keeps its colour, the pickers are today’s');
    onBox().props.onChange({ target: { checked: true } }); E5.render(); await E5.settle(5);
    ok(co('color').yours && co('color').yours.follows === '', 'on again: no old link comes back');
    slotIn().props.onChange({ target: { value: '#999999' } }); E5.render(); await E5.settle(5);
    ok(d5().color === '#306030', 'so a slot change changes nothing by itself');
    // five at most
    for (let i = 0; i < 4; i++) { const b = button(E5, 'Add a colour'); if (b) { b.props.onClick(); E5.render(); await E5.settle(5); } }
    ok(co('color').yours.slots.length === 5 && !button(E5, 'Add a colour') && /Five colours at most/.test(text(sheet())), 'five colours at most', co('color').yours.slots.length);
    // a slot taken away: its links go, the fields keep their colours
    co('rim').yours.slots[4].pick(); E5.render(); await E5.settle(5);
    by(sheet(), 'button').filter((b) => /^Remove /.test(b.props['aria-label'] || ''))[4].props.onClick(); E5.render(); await E5.settle(5);
    ok(co('rim').yours.slots.length === 4 && co('rim').yours.follows === '' && /^#/.test(d5().rim), 'removing a slot unlinks what followed it, keeping the colour', d5().rim);

    // ---- Y4b: Recolour the design, deliberate, previewed, ticked, one step
    const slotName = (i) => by(sheet(), 'input').filter((x) => x.props.type === 'text')[i];
    const role = (i) => by(sheet(), 'select')[i];
    role(0).props.onChange({ target: { value: 'main' } }); E5.render(); await E5.settle(5);
    slotIn().props.onChange({ target: { value: '#808080' } }); E5.render(); await E5.settle(5);
    ses().upd('band', '#ff0000'); ses().upd('color', '#808080'); ses().upd('rim', '#808080'); E5.render(); await E5.settle(5);
    slotIn().props.onChange({ target: { value: '#c0ffee' } }); E5.render(); await E5.settle(5);
    const dBefore = JSON.stringify(d5());
    await wait(700);
    await press(E5, 'Recolour the design with your colours…');
    const rec = () => by(E5.tree, 'div', 'hs-rec')[0];
    ok(rec() && JSON.stringify(d5()) === dBefore, 'the button shows the preview and changes nothing yet');
    ok(by(rec(), 'canvas').length === 2 && /Now/.test(text(rec())) && /Recoloured/.test(text(rec())), 'the design now and recoloured, side by side');
    const rows = () => by(rec(), 'label', 'hs-rrow');
    const rowOf = (l) => rows().filter((r) => text(by(r, 'span', 'hs-rlabel')[0]) === l)[0];
    const ticked = (l) => by(rowOf(l), 'input')[0].props.checked;
    ok(rowOf('Colour') && rowOf('Rim') && rowOf('Band') && !rowOf('Ink') && !rowOf('Glow'), 'every field of the role a slot names, none of a role no slot names, nothing set to None', rows().map((r) => text(r)).join(' | '));
    ok(ticked('Colour') && ticked('Rim') && !ticked('Band') && /set on its own/.test(text(rowOf('Band'))), 'ticked at first but a colour set on its own', rows().map((r) => text(r)).join(' | '));
    // Cancel changes nothing
    await press(E5, 'Cancel');
    ok(!rec() && JSON.stringify(d5()) === dBefore, 'Cancel changes nothing');
    await press(E5, 'Recolour the design with your colours…');
    by(rowOf('Rim'), 'input')[0].props.onChange(); E5.render(); await E5.settle(5);
    ok(!ticked('Rim') && /Recolour 1/.test(text(rec())), 'a field unticked');
    await press(E5, 'Recolour 1');
    ok(d5().color === '#c0ffee' && d5().rim === '#808080' && d5().band === '#ff0000' && d5().ink !== '#c0ffee', 'confirm changes exactly the ticked fields', JSON.stringify(d5()));
    ok(co('color').yours.follows !== '', 'and links what it changed, so later slot edits follow');
    by(by(E5.tree, 'header')[0], 'button').filter((x) => x.props.title === 'Undo')[0].props.onClick(); E5.render(); await E5.settle(5);
    ok(JSON.stringify(d5()) === dBefore && co('color').yours.follows === '', 'one Undo puts every field and every link back', JSON.stringify(d5()));
    // a whole role unticked: the role's fields untouched
    await press(E5, 'Your colours…'); await press(E5, 'Recolour the design with your colours…');
    by(by(rec(), 'legend')[0], 'input')[0].props.onChange(); E5.render(); await E5.settle(5);
    ok(rows().every((r) => !by(r, 'input')[0].props.checked) && button(E5, 'Recolour 0').props.disabled, 'a role unticked leaves its fields alone, and nothing is left to do');
    await press(E5, 'Cancel'); await press(E5, 'Done');
    // switching on, editing a slot or seeding never ran it: those all happened above, and only the
    // confirmed recolour changed band-role fields at once (checked by the dBefore comparisons)
    E5.unmount();
  }

  // ---- v1.9.4 (owner rulings, 2026-11-26). K1: on the site the editor is the top window, so the
  // arrow goes to the site page the host named; framed (the hub) it posts theme.close as before.
  // K2: an app drawing its own left pane gets the Start over… door in it. K3: the main act is Send
  // (the site's panel of orbs, or the hub's own send with Download beside it), or Download with no
  // orb. E7: a refused bake's reason never takes the frame rate's place.
  {
    const KIT = global.OrbData['words:kit@en'];
    const top = (H) => by(H.tree, 'header')[0];
    const arrowOf = (H) => by(top(H), 'button').filter((b) => text(b).trim() === '←')[0];
    // the main act: the bar's last button before Versions and the save flow's Save (editor-save §2.1)
    const lastTop = (H) => { const bs = by(top(H), 'button').filter((b) => !/\b(st-vbtn|st-save|st-caret)\b/.test(String(b.props.className || ''))); return bs[bs.length - 1]; };
    const realFetch = global.fetch, realSave = T.saveFile;
    const seen = [], saved = [], assigned = [], posted = [];
    let orbRows = [];
    const json = (j) => ({ ok: true, status: 200, json: async () => j, text: async () => JSON.stringify(j), arrayBuffer: async () => new TextEncoder().encode(JSON.stringify(j)).buffer });
    global.fetch = async (url, o) => {
      const u = String(url);
      if (!u.startsWith('/studio-api/')) return realFetch(url, o);
      seen.push([(o && o.method) || 'GET', u, o && typeof o.body === 'string' ? JSON.parse(o.body) : null]);
      if (u === '/studio-api/orbs') return json({ ok: true, data: { orbs: orbRows, all: false } });
      if (u === '/studio-api/orbs/target') return json({ ok: true, data: { orbs: orbRows, all: false } });
      if (u.startsWith('/studio-api/orb/known')) return json({ ok: true, data: { ip: 'your orbs' } });
      return json({ ok: true, data: {} });
    };
    T.saveFile = async (blob, nm) => { saved.push(nm); return 'downloaded'; };
    location.assign = (u) => assigned.push(u);
    const site = 'https://test.theorb.studio';

    // K1: unframed web, the host's page and word; an address token does not override them
    global.GorbHost = { kind: 'web', send: true, back: site + '/a/tint', from: 'page' };
    global.parent = globalThis;
    location.search = '?preset=sea&step=colour&from=orb';
    const W1 = mount(HOST.Editor, { app });
    await W1.settle(20);
    ok(arrowOf(W1).props.title === KIT['host.back.page'].text, 'K1: on the site the arrow’s tooltip names the page the host gave', arrowOf(W1).props.title);
    await press(W1, '←');
    ok(assigned.join() === site + '/a/tint', 'K1: unframed on the site the arrow goes to that page', assigned.join());
    W1.unmount(); assigned.length = 0;

    // ...and on the start screen too, before any design is chosen
    location.search = '';
    const W0 = mount(HOST.Editor, { app });
    await W0.settle(20);
    ok(by(W0.tree, 'button', 'st-choice').length === 4 && !!arrowOf(W0), 'K1: the start screen has the arrow');
    await press(W0, '←');
    ok(assigned.join() === site + '/a/tint', 'K1: and it goes back from the start screen as well', assigned.join());
    W0.unmount(); assigned.length = 0;

    // a hostile address from the host is no address: the arrow never navigates there
    // v1.9.7: a plain query is a shape now (the site's /?mine=1&app=clock); these are still none
    for (const bad of ['//evil.com', 'javascript:alert(1)', 'https://evil.com/x?y=1#z', 'https://evil.com/x?y=%2F%2Fa', 'https://evil.com/x?', '/me/designs']) {
      global.GorbHost = { kind: 'web', send: true, back: bad, from: 'design' };
      location.search = '?preset=sea&step=colour';
      const WB = mount(HOST.Editor, { app });
      await WB.settle(20);
      await press(WB, '←');
      WB.unmount();
    }
    ok(!assigned.length, 'K1: a back of no shape is never followed', assigned.join());
    // …and a plain query is followed exactly (v1.9.7)
    {
      global.GorbHost = { kind: 'web', send: true, back: site + '/?mine=1&app=tint', from: 'design' };
      location.search = '?preset=sea&step=colour';
      const WQ = mount(HOST.Editor, { app });
      await WQ.settle(20);
      await press(WQ, '←');
      WQ.unmount();
      ok(assigned.join() === site + '/?mine=1&app=tint', 'K1 (v1.9.7): a back with a plain query is followed as given', assigned.join());
      assigned.length = 0;
    }

    // framed (a hub, or a site page framing it one day): the message, as before, and no navigation
    global.GorbHost = { kind: 'web', send: true, back: site + '/me', from: 'me' };
    global.parent = { postMessage: (m) => posted.push(m) };
    location.search = '?preset=sea&step=colour';
    const WF = mount(HOST.Editor, { app });
    await WF.settle(20);
    await press(WF, '←');
    ok(!assigned.length && posted.length === 1 && posted[0].type === 'theme.close', 'K1: framed, the arrow posts theme.close and does not navigate', JSON.stringify(posted));
    WF.unmount(); posted.length = 0;
    global.parent = globalThis;

    // K3, site with an orb: Send opens the panel of orbs; ticks become the target; then it sends
    global.GorbHost = { kind: 'web', send: true, back: site + '/me/designs', from: 'design' };
    orbRows = [{ id: 'o1', name: 'Bronze', inSession: false, chosen: true, delivery: null, step: null },
      { id: 'o2', name: 'Kitchen', inSession: true, chosen: true, delivery: null, step: null }];
    location.search = '?preset=sea&step=colour';
    const S1 = mount(HOST.Editor, { app });
    await S1.settle(20);
    ok(text(lastTop(S1)) === 'Send' && lastTop(S1).props['aria-haspopup'] === 'dialog' && !by(top(S1), 'button', 'st-alt').length,
      'K3: on the site with an orb the main button reads Send and opens a panel', text(lastTop(S1)));
    seen.length = 0;
    lastTop(S1).props.onClick(); S1.render(); await S1.settle(10);
    const panel = () => by(S1.tree, 'div', 'st-sp')[0];
    ok(!!panel() && seen.some((c) => c[1] === '/studio-api/orbs'), 'K3: the panel reads the owner’s orbs', JSON.stringify(seen));
    const boxes = () => by(panel(), 'input');
    ok(boxes().length === 2 && boxes().every((b) => b.props.checked), 'K3: two orbs, a checkbox each, ticked as the site last chose');
    ok(/In Studio Mode/.test(text(panel())) && /Not in Studio Mode/.test(text(panel())), 'K3: each orb’s Studio Mode is said in the panel');
    boxes()[0].props.onChange(); S1.render(); await S1.settle(5);
    ok(!boxes()[0].props.checked && boxes()[1].props.checked, 'K3: a tick turns off');
    const sendIn = by(panel(), 'button').filter((b) => text(b) === 'Send')[0];
    seen.length = 0;
    sendIn.props.onClick(); S1.render(); await S1.settle(20); await wait(1500); await S1.settle(20);
    const ti = seen.findIndex((c) => c[1] === '/studio-api/orbs/target');
    ok(ti === 0 && JSON.stringify(seen[0][2]) === JSON.stringify({ orbIds: ['o2'] }), 'K3: Send names the ticked orbs as the target first', JSON.stringify(seen.slice(0, 3)));
    ok(!panel() && seen.slice(ti + 1).some((c) => /^\/studio-api\/theme\/upload/.test(c[1])), 'K3: then the panel shuts and the theme goes up the site’s send door', JSON.stringify(seen.map((c) => c[1])));
    // End session, and the panel's Download
    lastTop(S1).props.onClick(); S1.render(); await S1.settle(10);
    seen.length = 0;
    by(panel(), 'button').filter((b) => text(b) === 'End session')[0].props.onClick(); S1.render(); await S1.settle(10);
    ok(seen.some((c) => c[0] === 'POST' && c[1] === '/studio-api/orbs/end' && c[2].orbId === 'o2'), 'K3: End session asks the site to end that orb’s session', JSON.stringify(seen));
    by(panel(), 'button').filter((b) => text(b) === 'Download')[0].props.onClick(); S1.render(); await S1.settle(20); await wait(50);
    ok(!panel() && saved.length === 1 && /\.orbtheme$/.test(saved[0]), 'K3: Download in the panel bakes and downloads instead', saved.join());
    S1.unmount(); saved.length = 0;

    // one orb: no checkbox, and Send targets it
    orbRows = [{ id: 'o1', name: 'Bronze', inSession: false, chosen: false, delivery: null, step: null }];
    const S2 = mount(HOST.Editor, { app });
    await S2.settle(20);
    lastTop(S2).props.onClick(); S2.render(); await S2.settle(10);
    const p2 = by(S2.tree, 'div', 'st-sp')[0];
    ok(p2 && !by(p2, 'input').length && /Bronze/.test(text(p2)), 'K3: one orb: just that orb, nothing to tick', p2 && text(p2));
    seen.length = 0;
    by(p2, 'button').filter((b) => text(b) === 'Send')[0].props.onClick(); S2.render(); await S2.settle(10);
    ok(seen[0] && seen[0][1] === '/studio-api/orbs/target' && JSON.stringify(seen[0][2]) === JSON.stringify({ all: true }), 'K3: and Send targets it', JSON.stringify(seen[0]));
    await wait(1500); await S2.settle(20);
    S2.unmount();

    // K3, site with no orb: the main button reads Download and simply downloads
    global.GorbHost = { kind: 'web', send: false, back: site + '/me/designs', from: 'design' };
    const S3 = mount(HOST.Editor, { app });
    await S3.settle(20);
    seen.length = 0;
    ok(text(lastTop(S3)) === 'Download' && !lastTop(S3).props['aria-haspopup'], 'K3: with no orb the main button reads Download', text(lastTop(S3)));
    lastTop(S3).props.onClick(); S3.render(); await S3.settle(20); await wait(50);
    ok(saved.length === 1 && !by(S3.tree, 'div', 'st-sp').length && !seen.some((c) => /orbs|upload/.test(c[1])), 'K3: and it downloads, asking no orb anything', JSON.stringify([saved, seen]));
    S3.unmount(); saved.length = 0;

    // K3, the hub: Send sends as it always has, and Download is beside it
    delete global.GorbHost;
    global.fetch = realFetch;
    const S4 = mount(HOST.Editor, { app });
    await S4.settle(20);
    const sec = by(top(S4), 'button', 'st-alt')[0];
    ok(text(lastTop(S4)) === 'Send' && !lastTop(S4).props['aria-haspopup'] && sec && text(sec) === 'Download', 'K3: on the hub, Send with Download beside it', by(top(S4), 'button').map(text).join('|'));
    sec.props.onClick(); S4.render(); await S4.settle(20); await wait(50);
    ok(saved.length === 1, 'K3: the hub’s Download downloads', saved.join());
    S4.unmount(); saved.length = 0;

    // K2: an app that draws its own left pane is handed the Start over… door, only over a design
    let leftCtx = null;
    const paned = Object.assign({}, app, { panes: { left: (c) => { leftCtx = c; return null; } } });
    location.search = '?preset=sea&step=colour';
    const P1 = mount(HOST.Editor, { app: paned });
    await P1.settle(20);
    ok(leftCtx && leftCtx.startOver && leftCtx.startOver.label === 'Start over…' && leftCtx.startOver.title === by(top(P1), 'button').filter((b) => text(b) === 'Start over…')[0].props.title,
      'K2: the pane context carries Start over…, the bar’s own words', JSON.stringify(leftCtx && leftCtx.startOver));
    leftCtx.startOver.on(); P1.render(); await P1.settle(10);
    ok(by(P1.tree, 'div', 'st-sheet').length === 1 && !!button(P1, 'Keep what I have') && leftCtx.startOver === null,
      'K2: it opens the start screen over the design, with the way back, and is not offered on the start itself');
    await press(P1, 'Keep what I have');
    ok(!by(P1.tree, 'div', 'st-sheet').length && leftCtx.startOver !== null, 'K2: Keep what I have returns to the design');
    P1.unmount();

    // E7: a refused bake's reason and the frame rate, together
    const paced = Object.assign({}, app, { fit: () => ({ rows: 3, cap: 64, want: 15, pace: 12 }) });
    bakeWhy = 'the moving parts need 9,100 KB';
    const E7 = mount(HOST.Editor, { app: paced });
    await E7.settle(20); await wait(HOST.SIZE_PAUSE_MS + 400); await E7.settle(20);
    const fit = global.__lastFit, rate = (fit.panel || []).filter((r) => r.label === 'Frame rate')[0];
    ok(fit.dot === 'var(--danger)' && fit.text === 'Not baked · 12 fps', 'E7/N1: the readout says Not baked first and keeps the fps beside it', fit.text);
    ok(rate && /about 12 of 15/.test(rate.text), 'E7: and the panel’s frame rate row still has the rate', JSON.stringify(fit.panel));
    bakeWhy = null;
    E7.unmount();

    // v1.9.5 (owner, Honest readout): gears stepping at another rate than the hands are named, in the
    // bar and in the panel's Frame rate row; an app that names no gear rate reads as before
    // an app with its own pace model and no frame clock of the host's (the clock's shape)
    const geared = Object.assign({}, app, { play: undefined, fit: () => ({ rows: 3, cap: 64, want: 15, pace: 15, gears: 5 }) });
    const GR = mount(HOST.Editor, { app: geared });
    await GR.settle(20); await wait(HOST.SIZE_PAUSE_MS + 400); await GR.settle(20);
    const gfit = global.__lastFit, grate = (gfit.panel || []).filter((r) => r.label === 'Frame rate')[0];
    ok(/^Fits · 15 fps · gears 5 · /.test(gfit.text), 'the readout says the hands’ rate and the gears’ (Fits · 15 fps · gears 5 · size)', gfit.text);
    ok(grate && /about 15 of 15 frames a second, the gears 5 a second/.test(grate.text), 'and its Frame rate row says both', grate && grate.text);
    GR.unmount();
    const same = Object.assign({}, app, { play: undefined, fit: () => ({ rows: 3, cap: 64, want: 15, pace: 15, gears: 15 }) });
    const SM = mount(HOST.Editor, { app: same });
    await SM.settle(20); await wait(HOST.SIZE_PAUSE_MS + 400); await SM.settle(20);
    ok(/^Fits · 15 fps · /.test(global.__lastFit.text) && !/gears/.test(global.__lastFit.text), 'gears at the hands’ own rate: the readout as before', global.__lastFit.text);
    SM.unmount();
    ok(HOST.gearsOf({ pace: 15, gears: 5 }) === 5 && HOST.gearsOf({ pace: 15, gears: 15 }) === 0 && HOST.gearsOf({ pace: 15 }) === 0 && HOST.gearsOf({ pace: 15, gears: 'x' }) === 0 && HOST.gearsOf(null) === 0,
      'gearsOf: a gear rate only when it is a number that differs from the hands’');

    location.search = '';
    T.saveFile = realSave;
    delete location.assign;
    global.parent = undefined;
    delete global.GorbHost;
  }

  // ---- v1.9.7 (owner 2026-11-27): the first edit after an open is a journal step, a rename above
  // all. The store's answer takes real time; the open's own render runs while it is on its way,
  // and the journal begun after it used to take the first edit as its base, so a rename typed
  // first left the top bar on Saved with nothing kept. Both opens, the hub's ?entry= and a site's
  // ?theme=<id>, with every journal answer 80 ms late.
  {
    const ID = 'B'.repeat(22), realFetch = global.fetch, was = { search: location.search, path: location.pathname };
    const late = async (u) => { if (/journal/.test(String(u))) await wait(80); };
    for (const mode of ['the hub’s ?entry=', 'a site’s ?theme=<id>']) {
      if (!fh.drafts.has('tint')) fh.drafts.set('tint', new Map());
      fh.drafts.get('tint').set('Brass', { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v0.9.0', design: tint('Brass', 'gold'), saved: { name: 'Brass', at: ++fh.at } });
      await fh.fetch('/api/library/journal/clear?app=tint&name=Brass');
      if (/site/.test(mode)) {
        global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true, journal: true };
        location.pathname = '/v1.2.3/'; location.search = '?theme=' + ID;
        global.fetch = async (url, o) => {
          const u = String(url); await late(u);
          if (/\/studio-api\/theme\/design\?id=/.test(u)) return fh.fetch('/api/library/design?app=tint&name=Brass', o);
          const r = await fh.fetch(u.replace('/studio-api/', '/api/'), o);
          if (!/library\/entries/.test(u)) return r;
          const j = await r.json(); j.data.forEach((e) => { if (e.name === 'Brass') e.design = ID; });
          return { ok: true, status: 200, json: async () => j };
        };
      } else {
        location.search = '?entry=Brass';
        global.fetch = async (url, o) => { await late(url); return fh.fetch(url, o); };
      }
      const H = mount(HOST.Editor, { app });
      await H.settle(30); await wait(300); await H.settle(30);
      const inp = by(by(H.tree, 'header')[0], 'input')[0];
      const chip = () => text(by(H.tree, 'span', 'st-state')[0] || {});
      ok(inp && inp.props.value === 'Brass' && /^Saved/.test(chip()) && by(H.tree, 'button', 'st-save')[0].props.disabled, mode + ': “Brass” opens, Saved, and Save has nothing to do', inp && inp.props.value + ' | ' + chip());
      inp.props.onChange({ target: { value: 'Brass renamed' } }); H.render(); await H.settle();
      await wait(2800); await H.settle();
      const j = (fh.journals.get('tint') || new Map()).get('Brass');
      ok(j && j.body && j.body.steps.length === 1 && /^Draft, not saved yet · kept safe \d+ s ago$/.test(chip()) && !by(H.tree, 'button', 'st-save')[0].props.disabled,
        mode + ': a rename typed first is one journal step, a draft the chip says is kept safe, and Save is on', (j && j.body && j.body.steps.length) + ' ' + chip());
      ok(!by(H.tree, 'button', 'st-saved').length && !/Unsaved changes kept/.test(text(H.tree)), mode + ': no “Unsaved changes kept” pill any more');
      H.unmount();
      delete global.GorbHost; global.fetch = realFetch; location.search = was.search; location.pathname = was.path;
      fh.drafts.get('tint').delete('Brass');
    }
  }

  // ---- the save flow (editor-save §2.1, §2.2): one Save and its menu. Save as new design… asks the
  // name (pre-filled "<name> 2"), the design on screen takes it so the file says it, the original
  // keeps its last save and loses the draft that moved; an edit is a draft until Save (or Ctrl+S);
  // Discard unsaved changes goes back to the last save
  {
    if (!fh.drafts.has('tint')) fh.drafts.set('tint', new Map());
    const brass = { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v0.9.0', design: tint('Bronze', 'gold'), saved: { name: 'Bronze', at: ++fh.at } };
    fh.drafts.get('tint').set('Bronze', brass);
    const was = JSON.stringify(brass);
    await fh.fetch('/api/library/journal/clear?app=tint&name=Bronze');
    await fh.fetch('/api/library/journal/clear?app=tint&name=Bronze%202');
    boxes.forEach((b) => { b.parentNode = null; }); boxes.length = 0;   // a question an earlier block left standing
    location.search = '?entry=Bronze';
    const H = mount(HOST.Editor, { app });
    await H.settle(30); await wait(200); await H.settle(30);
    ok(!modal(), 'nothing is asked on the open', said());
    const chip = () => text(by(H.tree, 'span', 'st-state')[0] || {});
    const saveB = () => by(H.tree, 'button', 'st-save')[0];
    ok(/^Saved/.test(chip()) && saveB().props.disabled && text(saveB()) === 'Save', 'opened: Saved, and Save is off', chip());
    const menuItems = async () => { const c = by(H.tree, 'button', 'st-caret')[0]; c.props.onClick(); H.render(); await H.settle(); return by(H.tree, 'div', 'st-smenu')[0]; };
    // two edits that end where they began: the journal holds steps, the name is the saved one
    const nameIn = () => by(by(H.tree, 'header')[0], 'input')[0];
    nameIn().props.onChange({ target: { value: 'Bronze ' } }); H.render(); await H.settle(); await wait(700);
    nameIn().props.onChange({ target: { value: 'Bronze' } }); H.render(); await H.settle(); await wait(2800); H.render(); await H.settle();
    const jb = () => (fh.journals.get('tint') || new Map()).get('Bronze');
    ok(jb() && jb().body && jb().body.steps.length === 2, 'the original’s journal holds the draft', jb() && jb().body && jb().body.steps.length);
    let m = await menuItems();
    ok(m && /Save as new design…A new private design; this one isn’t touched/.test(text(m)) && /Discard unsaved changesGo back to the last saved version/.test(text(m)) &&
      !by(m, 'button').filter((b) => /^Discard/.test(text(b)))[0].props.disabled, 'the arrow: Save as new design… and Discard unsaved changes (on: there is a draft)', m && text(m));
    by(m, 'button').filter((b) => /^Save as new design/.test(text(b)))[0].props.onClick(); await wait(60); H.render(); await H.settle();
    const field = modal() && walk(modal(), (n) => n.tagName === 'INPUT')[0];
    ok(field && field.value === 'Bronze 2' && /Save as new design/.test(said()) && /“Bronze” isn’t touched/.test(said()), 'the sheet asks the new design’s name, pre-filled “Bronze 2”', said() + ' [' + (field && field.value) + ']');
    await answer(H, 'Save new design');
    await wait(400); H.render(); await H.settle(20);
    const copy = fh.drafts.get('tint').get('Bronze 2');
    ok(copy && copy.design.name === 'Bronze 2' && copy.design.color === 'gold', 'the new design is saved under its name, and its file says that name', JSON.stringify(copy && copy.design));
    ok(JSON.stringify(fh.drafts.get('tint').get('Bronze')) === was, 'the design it came from is untouched');
    ok(!(jb() && jb().body), 'and its journal is cleared: the draft moved to the new design, coming back asks nothing (D4)', jb() && JSON.stringify(jb().body && jb().body.steps.length));
    ok(by(by(H.tree, 'header')[0], 'input')[0].props.value === 'Bronze 2' && /^Saved · version 1$/.test(chip()), 'and the page is on the new design, Saved · version 1', by(by(H.tree, 'header')[0], 'input')[0].props.value + ' | ' + chip());
    // an edit is a draft; Ctrl+S saves it as the next version
    app.pointer.at = null;
    const drag = async () => {
      const cv = by(H.tree, 'canvas').filter((c) => c.props.width === 466)[0];
      if (cv) { cv.props.onPointerDown({ clientX: 100, clientY: 50, pointerId: 1, currentTarget: { setPointerCapture() {} } }); H.render(); await H.settle(); cv.props.onPointerMove({ clientX: 10, clientY: 10 }); H.render(); await H.settle(); cv.props.onPointerUp({}); H.render(); await H.settle(); }
      await wait(2800); H.render(); await H.settle();
    };
    await drag();
    ok(/^Draft, not saved yet/.test(chip()) && !saveB().props.disabled && fh.drafts.get('tint').get('Bronze 2').design.size !== 9, 'an edit: the chip says Draft, Save is on, and nothing is saved yet', chip());
    const keys = global.__keys.slice();
    let prevented = 0;
    keys.forEach((f) => f({ key: 's', ctrlKey: true, target: { tagName: 'INPUT', type: 'text' }, preventDefault() { prevented++; } }));
    for (let k = 0; k < 20 && !/version 2/.test(chip()); k++) { await wait(100); H.render(); await H.settle(5); }
    ok(prevented >= 1 && fh.drafts.get('tint').get('Bronze 2').design.size === 9 && /^Saved · version 2$/.test(chip()), 'Ctrl+S (in a text box too) saves: Saved · version 2', chip());
    ok(/Saved version 2/.test(text(H.tree)), 'and says the version it made');
    // Discard unsaved changes: back to the saved version, the journal cleared
    const before = fh.drafts.get('tint').get('Bronze 2').design.size;
    by(by(H.tree, 'header')[0], 'input')[0].props.onChange({ target: { value: 'Bronze 2 night' } }); H.render(); await H.settle();
    await wait(2800); H.render(); await H.settle();
    ok(/^Draft, not saved yet/.test(chip()), 'a rename is a draft too', chip());
    m = await menuItems();
    by(m, 'button').filter((b) => /^Discard/.test(text(b)))[0].props.onClick(); await wait(400); H.render(); await H.settle(20);
    const j2 = (fh.journals.get('tint') || new Map()).get('Bronze 2');
    ok(by(by(H.tree, 'header')[0], 'input')[0].props.value === 'Bronze 2' && /^Saved/.test(chip()) && fh.drafts.get('tint').get('Bronze 2').design.size === before && !(j2 && j2.body && j2.body.steps && j2.body.steps.length),
      'Discard unsaved changes: the saved name and design back, Saved, the journal empty', by(by(H.tree, 'header')[0], 'input')[0].props.value + ' | ' + chip());
    ok(!fh.drafts.get('tint').has('Bronze 2 night'), 'and no rename happened');
    H.unmount(); location.search = '';
    fh.drafts.get('tint').delete('Bronze'); fh.drafts.get('tint').delete('Bronze 2');
  }

  // ---- a locked design (editor-save §2.4), under a site: the banner at open with the real numbers,
  // Save turned into Save as new design…, Edit a copy, Unlock and edit (asked, with the numbers), and
  // the save door's 409 as the backstop
  {
    const realFetch = global.fetch, was = { search: location.search, path: location.pathname };
    const fs = require('./fake-hub.js')({ site: true, siteVersions: true });
    const seedSite = (name, color) => {
      if (!fs.drafts.has('tint')) fs.drafts.set('tint', new Map());
      fs.drafts.get('tint').set(name, { format: 'wc-design', schema: 1, app: 'tint', appVersion: 'v0.9.0', design: tint(name, color), saved: { name, at: ++fs.at } });
      if (!fs.ids.has('tint')) fs.ids.set('tint', new Map());
      const id = (name.replace(/[^A-Za-z]/g, '') + 'x'.repeat(22)).slice(0, 22);
      fs.ids.get('tint').set(name, id);
      return id;
    };
    const open = async (id) => {
      global.GorbHost = { kind: 'web', api: '/studio-api', designIds: true, journal: true, versions: true };
      location.pathname = '/v1.2.3/'; location.search = '?theme=' + id;
      global.fetch = async (url, o) => {
        const u = String(url);
        const m = /\/studio-api\/theme\/design\?id=([A-Za-z0-9_-]+)/.exec(u);
        if (m) { const nm = [...fs.ids.get('tint').entries()].filter((x) => x[1] === m[1]).map((x) => x[0])[0]; return fs.fetch('/api/library/design?app=tint&name=' + encodeURIComponent(nm), o); }
        if (/\/studio-api\/assets/.test(u)) return { ok: true, status: 200, json: async () => ({ ok: true, data: { assets: [] } }) };
        return fs.fetch(u.replace('/studio-api/', '/api/'), o);
      };
      const H = mount(HOST.Editor, { app });
      await H.settle(30); await wait(300); await H.settle(30);
      return H;
    };
    const id = seedSite('Scope', 'gold');
    fs.locks.set(id, { locked: true, saves: 14, orbs: 9 });
    let H = await open(id);
    const bar = () => by(H.tree, 'div', 'st-lockbar')[0];
    ok(bar() && text(bar()).indexOf('Scope is shared and locked. 14 people saved it and it is on 9 orbs. To change it, edit a copy, or unlock it.') === 0, 'a locked design: the banner at open, with the real numbers', bar() && text(bar()));
    ok(/Locked/.test(text(by(H.tree, 'span', 'st-lockchip')[0] || {})) && text(by(H.tree, 'button', 'st-save')[0]) === 'Save as new design…', 'the Locked mark, and Save is Save as new design…', text(by(H.tree, 'button', 'st-save')[0]));
    by(bar(), 'button', 'st-lockx')[0].props.onClick(); H.render(); await H.settle();
    ok(!bar() && text(by(H.tree, 'button', 'st-save')[0]) === 'Save as new design…', 'closing the banner keeps tinkering allowed, and Save stays Save as new design…');
    H.unmount();
    // Edit a copy: "Scope 2", private, the editor on it
    H = await open(id);
    by(bar(), 'button').filter((b) => text(b) === 'Edit a copy')[0].props.onClick(); await wait(400); H.render(); await H.settle(20);
    const cid = fs.ids.get('tint').get('Scope 2');
    ok(cid && fs.drafts.get('tint').get('Scope 2').design.name === 'Scope 2' && !bar() && by(by(H.tree, 'header')[0], 'input')[0].props.value === 'Scope 2' && text(by(H.tree, 'button', 'st-save')[0]) === 'Save',
      'Edit a copy: “Scope 2” saved as a new design, the banner gone, Save is Save again', by(by(H.tree, 'header')[0], 'input')[0].props.value);
    ok(/You’re editing “Scope 2”, your private copy/.test(text(H.tree)) && fs.drafts.get('tint').get('Scope').saved.name === 'Scope', 'said, and Scope untouched');
    ok(fs.calls.some((u) => /design\/save.*saveAs=1/.test(u) && /name=Scope%202/.test(u)), 'through the save door as a new design (saveAs=1)');
    H.unmount();
    // Unlock and edit: asked with the numbers, then the site's studio lock door
    H = await open(id);
    by(bar(), 'button').filter((b) => text(b) === 'Unlock and edit…')[0].props.onClick(); H.render(); await H.settle();
    const cf = by(H.tree, 'div', 'st-modal')[0];
    ok(cf && /Unlock “Scope”\?/.test(text(cf)) && /14 people saved this design and it is on 9 orbs\. Changes you save will reach them\./.test(text(cf)) && /You can lock it again any time\./.test(text(cf)),
      'Unlock and edit… asks first, with the real numbers', cf && text(cf));
    ok(fs.locks.get(id).locked === true, 'and nothing is unlocked yet');
    by(cf, 'button').filter((b) => text(b) === 'Unlock and edit')[0].props.onClick(); await wait(100); H.render(); await H.settle(10);
    ok(fs.locks.get(id).locked === false && !bar() && text(by(H.tree, 'button', 'st-save')[0]) === 'Save' && /Unlocked\. Save now updates Scope for everyone/.test(text(H.tree)), 'yes: unlocked, the banner gone, Save is Save', text(by(H.tree, 'button', 'st-save')[0]));
    H.unmount();
    // the backstop: locked after the open (another tab); the save is refused and the banner comes back
    fs.locks.set(id, { locked: false, saves: 2, orbs: 1 });
    H = await open(id);
    ok(!bar(), 'unlocked: no banner');
    by(by(H.tree, 'header')[0], 'input')[0].props.onChange({ target: { value: 'Scope night' } }); H.render(); await H.settle();
    await wait(2800); H.render(); await H.settle();
    fs.locks.set(id, { locked: true, saves: 2, orbs: 1 });
    by(H.tree, 'button', 'st-save')[0].props.onClick(); await wait(300); H.render(); await H.settle(10);
    ok(bar() && /2 people saved it and it is on 1 orb\./.test(text(bar())) && /Not saved: this design is locked/.test(text(H.tree)) && fs.drafts.get('tint').has('Scope') && !fs.drafts.get('tint').has('Scope night'),
      'a save the site refuses as locked: said, nothing renamed, and the banner shows', bar() && text(bar()));
    H.unmount();
    delete global.GorbHost; global.fetch = realFetch; location.search = was.search; location.pathname = was.path;
  }

  console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw: ' + (e && e.stack || e)); process.exit(1); });
