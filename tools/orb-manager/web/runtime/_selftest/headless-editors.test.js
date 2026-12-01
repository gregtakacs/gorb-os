#!/usr/bin/env node
// The editors work like the Clock's (app-platform-plan §73, docs/specs/v1916-editors-design.md):
// what the kit now owns for every editor, held against the real Flights and News editors and a
// made-up app of two pages.
//   - layout: an editor with a parts list keeps no part tabs in the top bar (nav 'list');
//   - levels: every pane opens on at most five labelled controls (the clock's Look), and a
//     labelled control the depth table cannot place (no words key) never lands in the first level;
//   - preview: the kit's plan (OrbHost.previewOf) gives both editors play, a Page switcher of
//     two pages or more with In turn, and Render (Design / Panel / Split: the vivid view);
//   - mounted (the made-up app): the switcher in the preview row and not the scenario row, In
//     turn stepping the pages, Panel for an app without layers, the pane's head, and the scene
//     (OrbHost.scene) drawing each page at its time through Panel, for a recorder;
//   - the recorded scene (motion-preview-design.md, "Every app records its motion"): Flights' and
//     News' scripted scenes inside the strip's bounds and drawn from their own made-up sets, the
//     kit refusing a scene out of bounds (H.sceneFor), and the made-up app's scene recorded through
//     the editor's motion (the views' first options under each step's view, its own memo, dt the
//     time since the step before, nothing hidden, the layers handed to the strip recorder).
// It fails on the Flights and News editors of v1916-header (EDITORS_FROM=<dir> reads flights/ and
// news/ from another tree, as the branch's own check did).
//
//   node headless-editors.test.js
'use strict';
const path = require('path');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
setTimeout(() => { console.log('FAIL timed out (' + checked + ' checks run)'); process.exit(1); }, 60000);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const RT = path.join(__dirname, '..'), ROOT = path.resolve(RT, '..', '..', '..', '..');
const FROM = process.env.EDITORS_FROM ? path.resolve(process.env.EDITORS_FROM) : path.join(ROOT, 'apps');
const ED = (slug) => (process.env.EDITORS_FROM ? path.join(FROM, slug) : path.join(FROM, slug, 'editor'));

/* ---- a hooks runtime: enough React for one editor (headless-host.test.js's) ---- */
const FRAG = Symbol('fragment');
const same = (a, b) => !!a && !!b && a.length === b.length && a.every((x, i) => Object.is(x, b[i]));
let cur = null;
global.window = globalThis;
global.addEventListener = () => {}; global.removeEventListener = () => {};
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
  useLayoutEffect() {},
};
const fakeCtx = () => new Proxy({}, { get: (o, k) => k in o ? o[k] : k === 'getImageData' ? () => ({ data: new Uint8ClampedArray(466 * 466 * 4) }) : () => {}, set: (o, k, v) => { o[k] = v; return true; } });
const fakeCanvas = () => ({ width: 466, height: 466, getContext: fakeCtx, getBoundingClientRect: () => ({ left: 0, top: 0, width: 466, height: 466 }), toDataURL: () => 'data:image/jpeg;base64,AA' });
const elOf = (tag) => ({ tagName: String(tag).toUpperCase(), kids: [], style: {}, setAttribute() {}, appendChild(c) { this.kids.push(c); return c; }, removeChild() {}, addEventListener() {}, removeEventListener() {}, focus() {} });
global.document = { createElement: (tag) => (!tag || tag === 'canvas' ? fakeCanvas() : elOf(tag)), getElementById: () => null, addEventListener() {}, removeEventListener() {},
  body: { appendChild() {}, removeChild() {} } };
const glass = fakeCanvas();
const expand = (n) => {
  if (n == null || typeof n !== 'object') return n;
  if (typeof n.type === 'function') {
    const was = cur; cur = { hooks: {}, i: 0, effects: [] };
    try { return expand(n.type(Object.assign({}, n.props, n.kids.length ? { children: n.kids.length === 1 ? n.kids[0] : n.kids } : {}))); } finally { cur = was; }
  }
  if (n.type === 'canvas' && n.props.ref && typeof n.props.ref === 'object' && n.props.width === 466) n.props.ref.current = glass;
  return Object.assign({}, n, { kids: n.kids.map(expand) });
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

/* ---- the world: the runtime, a hub with no orb ---- */
global.location = { origin: 'http://hub', search: '', pathname: '/editor/192.0.2.7/pager/' };
global.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
global.GorbBake = require(path.join(RT, 'baker@1', 'orbtheme-baker.js'));
require(path.join(RT, 'ui@1', 'words.js'));
require(path.join(RT, 'studio@1', 'words.en.js'));
['send.js', 'session.js', 'preview.js', 'measure.js'].forEach((f) => require(path.join(RT, 'theme@1', f)));
require(path.join(RT, 'studio@1', 'studio.js'));
require(path.join(RT, 'host@1', 'host.js'));
require(path.join(RT, 'maps@1', 'orbmap.js'));
const S = OrbStudio, T = OrbTheme, HOST = OrbHost;
const panels = []; T.panel = (x, layers, o) => { panels.push({ mode: o.mode, live: (layers.live || []).length, under: !!layers.under }); return true; };
const fh = require(path.join(__dirname, 'fake-hub.js'))({ rest: async (url) => ({ ok: false, status: 404, json: async () => ({ error: 'no route ' + url }) }) });
global.fetch = async (url, o) => fh.fetch(url, o);

/* ---- the real editors, as their editor.json loads them ---- */
const loadApp = (slug, global) => {
  const ed = require(path.join(ED(slug), 'editor.json'));
  ed.module.forEach((f) => require(path.join(ED(slug), f)));
  return window[global].app;
};
const apps = { flights: loadApp('flights', 'FlightsEditor'), news: loadApp('news', 'NewsEditor') };
const getIn = (o, p) => p.split('.').reduce((v, k) => (v == null ? v : v[k]), o);
const ctx = (A, step, d) => ({ d: d, K: S.fieldKit({ drafts: {}, refresh: () => {}, scope: () => step }), upd: () => {}, set: () => {},
  base: d, say: () => {}, getIn: getIn, view: HOST.viewInit(A, d), env: {}, ui: Object.assign({}, A.ui || {}), setUi: () => {}, home: null, places: [], unit: 'km' });
const labelled = (f) => S.isControl(f) && !!String(f.label || '').trim();

(async () => {
  for (const slug of Object.keys(apps)) {
    const A = apps[slug];
    // ---- layout: the parts list does the navigating, nothing in the top bar
    ok(Array.isArray(A.parts) && A.parts.length > 0 && A.nav === 'list', slug + ': a parts list on the left and no part tabs in the top bar (nav list)');
    // ---- levels: the clock's first level, at most five, for every pane of every template
    const over = [], loose = [];
    let panes = 0;
    A.templates.forEach((t) => {
      const d = A.complete ? A.complete(t.make()) : t.make();
      A.steps.forEach((s) => {
        const step = s[0], dep = A.depth(step);
        let F;
        try { F = A.fields(step, ctx(A, step, d)) || []; } catch (e) { over.push(t.key + '/' + step + ' threw ' + e.message); return; }
        panes++;
        const g = S.depthGroups(F, dep), n = g.look.filter(labelled);
        if (n.length > 5) over.push(t.key + '/' + step + ': ' + n.length + ' (' + n.slice(0, 8).map((f) => f.label).join(', ') + ')');
        g.look.filter((f) => labelled(f) && !f.key).forEach((f) => loose.push(t.key + '/' + step + ': ' + f.label));
      });
    });
    ok(panes > 0 && !over.length, slug + ': every pane opens on at most five controls, the clock’s first level (' + panes + ' panes)', over.slice(0, 4).join(' | '));
    ok(!loose.length, slug + ': no control without a words key stands in the first level', [...new Set(loose)].slice(0, 6).join(' | '));
    ok(!!A.depthTitles && !!A.depthTitles.fine && !!A.depthTitles.wm, slug + ': three levels, each named');
    // ---- preview: the plan every editor shares
    const P = HOST.previewOf ? HOST.previewOf(A, A.templates[0].make()) : {};
    ok(!!P.pageKey && (A.views || []).some((w) => w.key === P.pageKey), slug + ': names its page view (pages.key)', String(P.pageKey));
    ok(P.pages && P.pages.length >= 2 && P.turn === true, slug + ': two pages or more, so the Page switcher and In turn', P.pages && P.pages.map((o) => o[1]).join(', '));
    ok(P.render === true, slug + ': Render (Design / Panel / Split), the vivid view');
    ok(!!(A.play || P.turn), slug + ': the preview plays (its motion, or its pages in turn)');
    const sc = HOST.sceneOf ? HOST.sceneOf(A, A.templates[0].make()) : [];
    ok(sc.length === (P.pages || []).length && sc.every((s, i) => s.page === P.pages[i][0] && s.hold >= 250 && s.t === (i ? sc[i - 1].t + sc[i - 1].hold : 0)),
      slug + ': its scene is every page in turn, each held, the clock running across them', JSON.stringify(sc));
    // ---- the recorded scene: the strip's bounds (2..48 frames, 40..5000 ms each, 15 s at most),
    // and at most 35 frames, so its 466 px strip stays a WebP (16,383 px)
    const rs = HOST.sceneFor(A, A.templates[0].make()), sum = rs.reduce((n, s) => n + s.hold, 0);
    const pageVals = (P.pages || []).map((o) => o[0]);
    ok(rs.length >= 2 && rs.length <= 35 && rs.every((s) => s.hold >= 40 && s.hold <= 5000) && sum <= 15000,
      slug + ': it scripts a scene the strip can hold (frames, holds, total)', rs.length + ' frames, ' + sum + ' ms');
    ok(rs.every((s) => pageVals.includes(s.page)) && new Set(rs.map((s) => s.page)).size >= 2, slug + ': every frame is one of its pages, and more than one page shows',
      [...new Set(rs.map((s) => s.page))].join());
    ok(rs.every((s, i) => s.t === (i ? rs[i - 1].t + rs[i - 1].hold : 0)), slug + ': in real time, each frame at the holds before it');
  }
  // ---- the scenes' own made-up sets (the words files' news.scene.* and flights.scene.*)
  {
    const NB = window.NewsBake, mine = NB.samples('scene'), theirs = NB.samples();
    const nsc = HOST.sceneFor(apps.news, apps.news.templates[0].make());
    ok(nsc.every((s) => s.view.stories === 'scene'), 'news: every frame of its scene draws the scene’s own stories');
    ok(mine.length >= 3 && mine.every((s) => /^[\x20-\x7E]*$/.test(s.title + s.sum + s.src) && s.title && s.src && s.sum) && mine.some((s) => s.sum.length > 200),
      'news: the scene’s stories are whole, ASCII, and one fills the card', mine.length + ' stories');
    ok(!mine.some((s) => theirs.some((t) => t.src === s.src || t.title === s.title)), 'news: none of the scene’s outlets or headlines is the preview’s',
      mine.map((s) => s.src).join(', '));
    const fsc = HOST.sceneFor(apps.flights, apps.flights.templates[0].make());
    ok(fsc.every((s) => s.view.traffic === 'scene'), 'flights: every frame of its scene flies the scene’s own traffic');
    const W = S.words('flights'), calls = [];
    for (let i = 1; W.has('flights.scene.call-' + i); i++) calls.push(W('flights.scene.call-' + i));
    const pre = window.FlightsEditor.TRAFFIC.map((c) => c[5]);
    ok(calls.length >= 5 && !calls.some((c) => pre.includes(c)) && W('flights.scene.route') !== W('flights.preview.route'),
      'flights: the scene’s callsigns and route are its own, none the preview’s', calls.join(' ') + ' | ' + W('flights.scene.route'));
    const em = [...Object.entries(window.OrbData['words:news@en']), ...Object.entries(window.OrbData['words:flights@en'])]
      .filter(([k, e]) => /^(news|flights)\.scene\./.test(k) && /\u2014/.test(e.text));
    ok(!em.length, 'no em dash in the scenes’ words', em.map((x) => x[0]).join());
  }
  // ---- H.sceneFor refuses a scene the strip could not hold, whole
  {
    const sf = (scene) => HOST.sceneFor({ scene: () => scene }, {});
    ok(HOST.sceneFor({}, {}).length === 0, 'an app that scripts no scene records none');
    const two = sf([{ page: 'a', hold: 100, view: { x: 1 } }, { page: 'b', hold: 300 }]);
    ok(JSON.stringify(two) === JSON.stringify([{ page: 'a', t: 0, hold: 100, view: { x: 1 } }, { page: 'b', t: 100, hold: 300, view: {} }]),
      'a scene made safe: t the holds before it, every view an object', JSON.stringify(two));
    ok(sf([{ hold: 39 }, { hold: 100 }]).length === 0 && sf([{ hold: 5001 }, { hold: 100 }]).length === 0 && sf([{ hold: 'x' }, { hold: 100 }]).length === 0,
      'a hold under 40 ms, over 5000 ms or not a number refuses the scene');
    ok(sf(Array.from({ length: 49 }, () => ({ hold: 100 }))).length === 0 && sf(Array.from({ length: 48 }, () => ({ hold: 100 }))).length === 48,
      'more than 48 frames refuses it, 48 does not');
    ok(sf([{ hold: 100, t: -1 }, { hold: 100 }]).length === 0 && sf('steps').length === 0 && HOST.sceneFor({ scene: () => { throw new Error('x'); } }, {}).length === 0,
      'a negative time, a scene that is not a list, or one that throws: no scene');
  }

  // ---- the clock is an app of one page: no switcher, a scene of one step
  {
    const one = { views: [], draw: () => {}, panes: { stage: () => null } };
    const P = HOST.previewOf(one, {});
    ok(P.pageKey === null && P.turn === false && P.render === false, 'an app of one page with its own stage: no switcher, its own render');
    ok(HOST.sceneOf(one, {}).length === 1, 'and a scene of one step');
    const r = expand(React.createElement(S.PreviewControls, { pages: { opts: [{ label: 'Only' }] }, render: [{ label: 'Design' }] }));
    ok(!by(r, 'div', 'st-pages').length && /Render/.test(text(r)), 'the preview controls draw no switcher for one page');
  }

  // ---- mounted: a made-up app of three pages, nothing layered, nothing moving on Quiet
  const draws = [];
  const pager = {
    slug: 'pager', title: 'Pager', schema: 1,
    check: (d) => (d && d.ink ? null : 'not a pager design'),
    blank: { note: 'Plain', make: () => ({ name: 'Blank', ink: 'grey' }) },
    templates: [{ key: 'one', name: 'One', note: 'A', make: () => ({ name: 'One', ink: 'red' }) }],
    picture: async () => fakeCanvas(),
    steps: [['ink', 'Ink']], nav: 'list',
    parts: [{ id: 'ink', label: 'Ink', icon: 'I', note: (d) => d.ink }],
    fields: (step, c) => [c.K.Nt('', 'the ' + step + ' step')],
    views: [{ key: 'screen', label: 'Screen', options: [['list', 'List'], ['story', 'Story'], ['quiet', 'Quiet']] }, { key: 'size', label: 'Size', options: [['s', 'Small'], ['l', 'Large']] }],
    pages: { key: 'screen', hold: { list: 300, story: 300, quiet: 300 } },
    play: { fps: 50, on: (v) => v.screen !== 'quiet', what: 'the pager' },
    draw: (x, d, c) => { draws.push({ page: c.view.screen, t: c.t, layer: c.layer, size: c.view.size, dt: c.dt, memo: c.memo, hidden: c.hidden, step: c.step, place: c.place }); },
    scene: () => [{ page: 'list', hold: 100, view: { size: 'l' } }, { page: 'story', hold: 250 }, { page: 'quiet', t: 900, hold: 400 }],
    bake: async () => ({ bytes: new Uint8Array(4096) }),
    fit: () => ({ rows: 3, cap: 64 }),
  };
  location.search = '?preset=one&step=ink';
  let runnerCfg = null;
  global.GorbRunner = (ses, cfg) => { runnerCfg = cfg; };     // the migration runner's seam: the session's host side
  const H = mount(HOST.Editor, { app: pager });
  delete global.GorbRunner;
  await H.settle(20);
  const rows = () => by(H.tree, 'div', 'st-tool');
  ok(rows().length === 2, 'two rows under the glass: the scenario, then the preview', rows().length);
  ok(/Size/.test(text(rows()[0])) && !/Screen|List|Story/.test(text(rows()[0])), 'the scenario row keeps the app’s views but its page', text(rows()[0]));
  const low = rows()[1], seg = by(low, 'div', 'st-pages')[0];
  ok(!!seg && by(seg, 'button').map(text).join() === 'List,Story,Quiet,In turn', 'the preview row’s Page switcher: the pages, then In turn', seg && by(seg, 'button').map(text).join());
  const order = all(low, (x) => x.type === 'button' || (x.type === 'span' && /st-lab/.test(x.props.className || ''))).map((x) => x.props.className === 'st-play' ? 'play' : text(x)).filter((t) => /^(View|play|Page|Render)$/.test(t));
  ok(order.join() === 'View,play,Page,Render', 'in the clock’s order: the view, play, the page, Render', order.join());
  ok(/Design/.test(text(low)) && /Panel/.test(text(low)) && /Split/.test(text(low)), 'Render offers Design, Panel and Split to an app without layers');
  ok(by(H.tree, 'div', 'st-phead').length === 1 && /Ink/.test(text(by(H.tree, 'div', 'st-phead')[0])) && /Part/.test(text(by(H.tree, 'div', 'st-phead')[0])),
    'the right pane opens on its head: the part it edits');
  ok(by(H.tree, 'div', 'st-list').some((x) => /\bst-wrap\b/.test(x.props.className)) && by(H.tree, 'div', 'st-ph').some((x) => /\bst-wrap\b/.test(x.props.className)),
    'the parts list wraps a long name rather than cutting it');
  ok(!by(by(H.tree, 'header')[0], 'nav')[0] || !by(by(H.tree, 'header')[0], 'nav')[0].kids.length, 'no part tabs in the top bar');
  await press(H, 'Story');
  ok(draws[draws.length - 1].page === 'story', 'a page pressed is the page on the glass');
  await press(H, 'Panel');
  ok(panels.length && panels[panels.length - 1].mode === 'panel' && panels[panels.length - 1].live === 0 && panels[panels.length - 1].under,
    'Panel shows an app without layers as a still through the panel path', JSON.stringify(panels[panels.length - 1]));
  await press(H, 'Design');
  await press(H, 'In turn');
  const seen = new Set([draws[draws.length - 1].page]);
  for (let k = 0; k < 30 && seen.size < 3; k++) { await wait(60); H.render(); await H.settle(); seen.add(draws[draws.length - 1].page); }
  ok(seen.size === 3, 'In turn plays every page, each for its hold', [...seen].join());
  const play = by(H.tree, 'button', 'st-play')[0];
  ok(play && /Pause/.test(play.props.title), 'and the play button pauses it', play && play.props.title);
  play.props.onClick(); H.render(); await H.settle();
  const at = draws[draws.length - 1].page;
  await wait(700); H.render(); await H.settle();
  ok(draws[draws.length - 1].page === at, 'paused, the page stays on the glass', at + ' -> ' + draws[draws.length - 1].page);
  // ---- the scene: what a recorder reads, through the kit alone
  ok(typeof HOST.scene === 'function', 'the mounted editor offers its scene (OrbHost.scene)');
  const n0 = panels.length, d0 = draws.length;
  const frames = await HOST.scene(HOST.sceneOf(pager, {}));
  const drawn = draws.slice(d0).filter((x) => x.layer === 'all');
  ok(frames.length === 3 && frames.map((f) => f.page).join() === 'list,story,quiet' && frames.every((f) => f.px && f.px.length === 466 * 466 * 4),
    'the scene answers a 466 px frame per page', frames.map((f) => f.page + '@' + f.t).join());
  ok(drawn.map((x) => x.page + '@' + x.t).join() === 'list@0,story@300,quiet@600', 'each drawn by the app’s own draw at that page and that time', drawn.map((x) => x.page + '@' + x.t).join());
  ok(panels.length - n0 === 3 && panels.slice(n0).every((p) => p.mode === 'panel'), 'through Panel, as the orb shows it');
  // ---- the recorded scene: through the editor's motion (what a save and the rebake runner call)
  await press(H, 'Large');                 // the author's own view: the strip must not wear it
  let rec = null;
  T.stripRecorder = async (o) => { rec = o; return { meta: { frames: o.holds.length, holds: o.holds.slice() } }; };
  ok(!!runnerCfg && typeof runnerCfg.motion === 'function', 'an app that scripts a scene has a motion to record');
  const d1 = draws.length, liveMemo = draws[draws.length - 1].memo;
  const m = await runnerCfg.motion();
  const rd = draws.slice(d1).filter((x) => x.layer === 'all');
  ok(!!m && JSON.stringify(m.meta.holds) === '[100,250,400]' && rec && JSON.stringify(rec.holds) === '[100,250,400]', 'the recorder is handed the scene’s holds', m && JSON.stringify(m.meta));
  ok(rd.map((x) => x.page + '@' + x.t).join() === 'list@0,story@100,quiet@900', 'each frame drawn at its page and its time', rd.map((x) => x.page + '@' + x.t).join());
  ok(rd.map((x) => x.size).join() === 'l,s,s', 'each frame wears its own view over the views’ first options, never the author’s', rd.map((x) => x.size).join());
  ok(rd.map((x) => x.dt).join() === '0,100,800', 'dt is the time since the frame before, once per frame', rd.map((x) => x.dt).join());
  ok(rd.every((x) => x.memo === rd[0].memo) && rd[0].memo !== liveMemo, 'the scene keeps a memo of its own, not the glass’s');
  ok(rd.every((x) => x.step === null && x.place === null && !Object.keys(x.hidden).length), 'no step’s pick, no orb’s place, nothing hidden');
  const lay = [0, 1, 2].map((i) => rec.layersFor(new Date(0), i));
  ok(lay.every((l) => l && l.under && l.under.length === 466 * 466 * 4 && Array.isArray(l.live) && !l.live.length) && rec.layersFor(new Date(0), 3) == null,
    'the recorder reads each frame’s layers (a still: the whole frame, nothing live), and none past the last');
  T.stripRecorder = null;
  ok(await runnerCfg.motion() === null, 'with no recorder loaded, no motion and no throw');
  H.unmount();
  ok(HOST.scene === null, 'an editor gone offers no scene');

  console.log(fails ? 'RESULT: FAIL, ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw: ' + (e && e.stack || e)); process.exit(1); });
