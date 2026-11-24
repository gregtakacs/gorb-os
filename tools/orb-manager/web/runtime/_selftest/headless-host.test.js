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
setTimeout(() => { console.log('FAIL timed out (' + checked + ' checks run)'); process.exit(1); }, 30000);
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
const elOf = (tag) => ({ tagName: String(tag).toUpperCase(), className: '', textContent: '', attrs: {}, kids: [], parentNode: null,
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
    ok(!by(top, 'nav')[0].kids.length && !by(top, 'input').length && !button(H, 'Send to orb') && !all(top, (x) => String(x.props.className || '').split(' ').includes('st-fit')).length &&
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
    ok(by(by(H.tree, 'header')[0], 'nav')[0].kids.length === 4 && button(H, 'Send to orb') && by(by(H.tree, 'header')[0], 'input').length === 1,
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
    const seen = new Set();
    for (let k = 0; k < 40; k++) { H.render(); by(by(H.tree, 'div', 'st-tpls')[0], 'div', 'st-gc').forEach((t) => seen.add(by(t, 'b').map(text).join())); }
    ok(others.every((t) => seen.has(t.name)), 'every preset appears across enough draws', [...seen].join(','));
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

  // ---- nav 'list' (clock-bench-phase1 §5.2, P2-3): an app whose own list reaches every pane has its
  // steps as a Go to menu; an app without nav keeps its step tabs
  {
    location.search = '?step=colour';
    const T = mount(HOST.Editor, { app });
    await T.settle(20);
    const nav0 = by(by(T.tree, 'header')[0], 'nav')[0];
    ok(nav0.kids.length === 4 && by(nav0, 'button').map(text).join() === 'Start,Colour,Shape,Render' && !by(nav0, 'select').length, 'an app without nav keeps its step tabs', by(nav0, 'button').map(text).join());
    T.unmount();
    const N = mount(HOST.Editor, { app: Object.assign({}, app, { nav: 'list' }) });
    await N.settle(20);
    const nav1 = by(by(N.tree, 'header')[0], 'nav')[0], sel = by(nav1, 'select')[0];
    ok(!by(nav1, 'button').length && sel && sel.kids.map(text).join() === 'Start,Colour,Shape,Render' && sel.props.value === 'colour', 'nav \u2018list\u2019: the steps are one Go to menu, the step in it', sel && sel.props.value);
    sel.props.onChange({ target: { value: 'shape' } }); N.render(); await N.settle();
    ok(lastFields && lastFields.step === 'shape', 'and choosing in it is still a way to a step', lastFields && lastFields.step);
    sel.props.onChange({ target: { value: 'nowhere' } }); N.render(); await N.settle();
    ok(by(by(by(N.tree, 'header')[0], 'nav')[0], 'select')[0].props.value === 'shape', 'a value that is no step goes nowhere');
    ok(button(N, 'Send to orb'), 'Send stays the primary action');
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
    ok(by(rows[0], 'button', 'st-play').length === 1 && !by(rows[1], 'button', 'st-play').length, 'the play button leads the upper row');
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
    ok(last().color === 'blue' && /Started a new tint from Sea\./.test(text(by(H.tree, 'div', 'st-toast')[0] || {})) && !/library/.test(text(by(H.tree, 'div', 'st-toast')[0] || {})),
      'Replace it starts the new one, and says so without claiming a library copy', last().color);
    H.unmount(); location.search = '';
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
    ok(big.join(' / ') === 'Save to library / Send to orb / Export .orbtheme', 'Render: save, send, export (Check the bake is gone)', big.join(' / '));
    const sizeLine = () => text(by(H.tree, 'div', 'hs-size')[0]);
    // the fit is a button now (its click shows the readings): found by its class, whatever the tag
    const fitText = () => text(all(H.tree, (x) => String(x.props.className || '').split(' ').includes('st-fit'))[0]);
    ok(/Measuring its size when you pause/.test(sizeLine()) && /…$/.test(fitText()), 'before the pause it says it will measure', sizeLine() + ' / ' + fitText());
    await wait(350); await H.settle(10);
    ok(bakes === 1 && /^Size4 KB of the 8,320 KB an orb takes \(0%\) · baked in /.test(sizeLine()), 'after it, the size against what an orb takes', sizeLine());
    ok(/· 4 KB$/.test(fitText()), 'and in the top bar, in the same KB', fitText());
    const e = by(H.tree, 'button', 'st-big')[2];          // Export: the kept bake, no second one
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
    ok(/Not baked: pick a picture first/.test(sizeLine()) && /not baked$/.test(fitText()), 'an app’s refusal is said on Render and in the top bar', sizeLine());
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
    by(H.tree, 'button', 'st-big').filter((b) => /Save to library/.test(text(b)))[0].props.onClick(); await wait(30); H.render(); await H.settle();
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
    by(Hb.tree, 'button', 'st-big')[2].props.onClick(); await wait(250); Hb.render(); await Hb.settle(10);
    ok(/Not baked: the Tint bake did not answer in 0 s/.test(toast(Hb)), 'a bake that never answers fails in words at the cap', toast(Hb));
    mode = 'ok';
    by(Hb.tree, 'button', 'st-big')[2].props.onClick(); await wait(150); Hb.render(); await Hb.settle(10);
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
    by(Hn.tree, 'button', 'st-big')[2].props.onClick(); await wait(40); Hn.render(); await Hn.settle(5);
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

  console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw: ' + (e && e.stack || e)); process.exit(1); });
