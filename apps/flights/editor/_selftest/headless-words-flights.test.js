#!/usr/bin/env node
// The flights words, walked: every start design, every step, with every choice the step offers
// taken in turn, draws no missing key (‹key›) and no unfilled placeholder; every key the editor
// asks for is in the words file and every entry the words file holds is asked for; the rows carry
// their key so a translation reaches them; and once every text is reworded to nonsense of the same
// shape the same walk still draws, in the same order. Node alone; what needs a canvas is
// bake_check.py's, in Chrome.
//
//   node headless-words-flights.test.js
'use strict';
const path = require('path');
const fs = require('fs');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };

const HERE = __dirname;
const ROOT = process.env.ROOT || path.resolve(HERE, '..', '..', '..', '..');
const RT = path.join(ROOT, 'tools', 'orb-manager', 'web', 'runtime');
const ED = path.join(ROOT, 'apps', 'flights', 'editor');

global.window = globalThis;
global.document = { createElement: (t) => ({ tagName: String(t), style: {}, setAttribute: () => {}, appendChild: () => {} }) };
global.React = { Fragment: Symbol('fragment'), createElement: (type, props, ...kids) => ({ type, props: props || {},
  kids: kids.flat(Infinity).filter((k) => k != null && k !== false) }), useRef: (v) => ({ current: v }),
  useLayoutEffect: () => {}, useEffect: () => {}, useState: (v) => [v, () => {}], useMemo: (f) => f(),
  useCallback: (f) => f(), useReducer: (r, v) => [v, () => {}], createRef: () => ({ current: null }), forwardRef: (f) => f };

// the page's order (editor.json): the lookup, the kit's words, the app's words, then the modules
require(path.join(RT, 'ui@1', 'words.js'));
require(path.join(RT, 'studio@1', 'words.en.js'));
global.GorbBake = require(path.join(RT, 'baker@1', 'orbtheme-baker.js'));
require(path.join(RT, 'theme@1', 'preview.js'));
require(path.join(RT, 'theme@1', 'measure.js'));
require(path.join(RT, 'theme@1', 'session.js'));
require(path.join(RT, 'studio@1', 'studio.js'));
require(path.join(RT, 'maps@1', 'orbmap.js'));
require(path.join(ED, 'flights-words.en.js'));
require(path.join(ED, 'flights-templates.en.js'));
require(path.join(ED, 'flights-depth.js'));
require(path.join(ED, 'flights-art.js'));
require(path.join(ED, 'flights-map.js'));
require(path.join(ED, 'flights-bake.js'));
require(path.join(ED, 'flights-editor.js'));

const W = OrbStudio.words('flights'), D = window.OrbData, E = window.FlightsEditor, B = window.FlightsBake;
const WD = D['words:flights@en'];
const clone = (o) => JSON.parse(JSON.stringify(o));

/* ---- the words file as a file: shape, keys, and no em dash in what it says ---- */
{
  const keys = Object.keys(WD);
  ok(keys.length > 400, 'the words file holds the editor\u2019s copy (' + keys.length + ' entries)');
  ok(keys.every((k) => /^flights\.[a-z0-9.-]+$/.test(k)), 'every key is a flights.* key of its own',
    keys.filter((k) => !/^flights\.[a-z0-9.-]+$/.test(k)).slice(0, 5).join(', '));
  ok(keys.every((k) => WD[k] && typeof WD[k].text === 'string' && WD[k].text),
    'every entry carries its text', keys.filter((k) => !(WD[k] && WD[k].text)).slice(0, 5).join(', '));
  const dash = keys.filter((k) => /\u2014/.test(WD[k].text + ' ' + (WD[k].hint || '')));
  ok(!dash.length, 'no flights word carries an em dash', dash.slice(0, 6).join(', '));
  const files = ['flights-words.en.js', 'flights-templates.en.js', 'flights-depth.js',
    'flights-editor.js', 'flights-bake.js', 'flights-map.js', 'flights-art.js'];
  const srcs = files.map((f) => [f, fs.readFileSync(path.join(ED, f), 'utf8')]);
  ok(!srcs.some(([f, s]) => /\u2014/.test(s)), 'no file in the editor carries an em dash at all',
    srcs.filter(([f, s]) => /\u2014/.test(s)).map(([f]) => f).join(', '));
  // and every text the code fills in carries the placeholder it fills: a sentence that lost its
  // {n} draws ' aircraft' where it should draw '12 aircraft', which no walk of the labels catches
  const empty = [];
  for (const [f, s] of srcs) {
    for (const m of s.matchAll(/F[WL]*\(\s*'(flights\.[a-z0-9.-]+)'\s*,\s*\{([^}]*)\}/g)) {
      if (!WD[m[1]]) continue;
      for (const a of m[2].matchAll(/([a-zA-Z]+)\s*:/g)) {
        if (WD[m[1]].text.indexOf('{' + a[1] + '}') < 0) empty.push(m[1] + ' wants {' + a[1] + '} in ' + f);
      }
    }
  }
  ok(!empty.length, 'every text the code fills in carries its placeholder', empty.slice(0, 4).join(' | '));
  // every key the code names by name is held; a family key ('flights.arm.kind.' + id) is asked
  // for by its prefix and checked against the engine's own ids below.
  // a key is asked for by name wherever the code writes it: in a lookup, or as the entry of one
  // of the caption tables the rows are built from
  const asked = new Set(), prefixes = [];
  for (const [f, s] of srcs) {
    for (const m of s.matchAll(/'(flights\.[a-z0-9.-]*[-.])'\s*\+/g)) prefixes.push(m[1]);
    for (const m of s.matchAll(/'(flights\.[a-z0-9-]+(?:\.[a-z0-9-]+)*)'/g)) asked.add(m[1]);
    for (const m of s.matchAll(/"(flights\.[a-z0-9-]+(?:\.[a-z0-9-]+)*)"/g)) asked.add(m[1]);
  }
  const lacking = [...asked].filter((k) => !W.has(k));
  ok(asked.size > 300 && !lacking.length, 'every key the flights code names is in its words file (' + asked.size + ')',
    lacking.slice(0, 8).join(', '));
  ok(prefixes.length > 0 && prefixes.every((p) => keys.some((k) => k.indexOf(p) === 0)),
    'every family the code builds a key from has its members (' + prefixes.length + ' families)',
    prefixes.filter((p) => !keys.some((k) => k.indexOf(p) === 0)).join(', '));
  // and the other way round: nothing in the file is dead copy
  const used = keys.filter((k) => asked.has(k) || prefixes.some((p) => k.indexOf(p) === 0));
  ok(used.length === keys.length, 'the words file holds no entry the code never asks for',
    keys.filter((k) => used.indexOf(k) < 0).slice(0, 10).join(', '));
}

/* ---- the walk: one editor session, as host@1 hands it to the app's fields() ---- */
function session(design) {
  const box = { d: design };
  const put = (at, v) => {
    const seg = String(at).split('.'), own = seg[seg.length - 1];
    const hold = seg.slice(0, -1).reduce((x, k) => (x == null ? x : x[k]), box.d);
    if (hold == null) throw new Error('upd: no such path ' + at);
    hold[own] = v;
  };
  return box.c = {
    d: box.d, K: OrbStudio.fieldKit({}), base: clone(design), upd: put,
    set: (fn) => { box.d = box.c.d = fn(box.d); }, msgs: [], say: (m) => box.c.msgs.push(m),
    getIn: (o, p) => String(p).split('.').reduce((x, k) => (x == null ? x : x[k]), o),
    home: {}, memo: {}, view: { count: 3, mode: 'watch' }, ui: {}, env: { count: 3, range: 12 }, geo: {},
  };
}
// the props a row's drawn English travels in, and nothing else: a row's key, its design address
// and its handlers are code, and reading them as text would say a key is a caption
const SAID = new Set(['label', 'text', 'hint', 'tip', 'note', 'valText', 'linkText', 'linkTip', 'title',
  'placeholder', 'aria-label', 'alt', 'blurb', 'options']);
function strings(v, out, depth) {
  out = out || []; depth = depth == null ? 4 : depth;
  if (typeof v === 'string') out.push(v);
  else if (Array.isArray(v) && depth > 0) v.forEach((x) => strings(x, out, depth - 1));
  else if (v && typeof v === 'object' && depth > 0) {
    for (const k of Object.keys(v)) {
      if (!SAID.has(k) || typeof v[k] === 'function') continue;
      strings(v[k], out, depth - 1);
    }
  }
  return out;
}
// a row's every option, driven the way the kit drives it: a select through its change event,
// a chip or a pill through its own pick
function choose(f, o) {
  if (o.v === '' || o.v == null) return false;
  if (typeof o.pick === 'function') o.pick();
  else if (typeof f.on === 'function') f.on({ target: { value: String(o.v) } });
  else return false;
  return true;
}
// the states worth walking: each start as it opens, and the states where a step shows more
const STATES = [
  ['as it opens', function () { }],
  ['with the map', function (d) { d.map = Object.assign({}, d.map, { on: true }); }],
  ['on a picture', function (d) { d.scope.ground = 'image'; }],
  ['with your own planes', function (d) { d.planes.family = 'custom'; }],
  ['with a drawn card', function (d) { d.frames.style = 'picture'; }],
  ['with no map, no words, no card', function (d) { d.map.on = false; d.words.on = false; d.frames.card.on = false; }],
];
function walk() {
  const drawn = [], rows = [], sig = [];
  const starts = Object.keys(((window.OrbData || {})['templates:flights@en'] || {}).names || {})
    .concat(['blank']);
  for (const id of starts) {
    for (const [what, mut] of STATES) {
      const d0 = clone(B.preset(id)); mut(d0);
      for (const step of E.app.steps.map((s) => s[0])) {
        const c = session(d0);
        let list;
        try { list = E.app.fields(step, c); } catch (e) { drawn.push('THREW ' + id + '/' + what + '/' + step + ': ' + e.message); continue; }
        drawn.push(...strings(list));
        rows.push(...list.filter((f) => f && typeof f === 'object'));
        sig.push(id + '/' + what + '/' + step + ': ' + list.map((f) => (f && f.key) || '-').join(','));
        // every choice the step offers, taken in turn, with the step drawn again after it
        for (const f of list) {
          if (!f || (!f.isSelect && !f.isChips) || !f.opts) continue;
          for (const o of f.opts) {
            let took = false;
            try { took = choose(f, o); } catch (e) { drawn.push('CHOICE THREW ' + id + '/' + step + ' ' + f.key + '=' + o.v + ': ' + e.message); continue; }
            if (!took) continue;
            const again = E.app.fields(step, c);
            drawn.push(...strings(again));
          }
        }
      }
    }
  }
  return { drawn, rows, sig };
}
const holes = (a) => [...new Set(a.drawn.filter((t) => /\u2039[^\u203a]*\u203a/.test(t)))];
const unfilled = (a) => [...new Set(a.drawn.filter((t) => /\{[a-z]+\}/.test(t)))];

{
  const A = walk();
  const threw = A.drawn.filter((t) => /^THREW |^CHOICE THREW /.test(t));
  ok(A.sig.length >= 140 && !threw.length,
    'every start draws every step in every state, and every choice it offers lands (' + A.sig.length + ' views)',
    threw.slice(0, 3).join(' | '));
  ok(!holes(A).length && !OrbStudio.words.missing().length, 'the walk draws no missing key anywhere',
    holes(A).slice(0, 5).join(' | ') + ' ' + OrbStudio.words.missing().slice(0, 5).join(', '));
  ok(!unfilled(A).length, 'the walk draws no unfilled placeholder', unfilled(A).slice(0, 5).join(' | '));
  // a caption read twice resolves the English as if it were a key: nothing drawn may be a key's text
  const twice = [...new Set(A.drawn.filter((t) => /^flights\.[a-z0-9.-]+$/.test(t)))];
  ok(!twice.length, 'no row wears a words key in its caption: every table resolves once', twice.slice(0, 6).join(', '));
  // the rows speak through words, so a translation can reach them
  const keyed = A.rows.filter((f) => (f.isRow || f.isHead) && f.key);
  ok(keyed.length > 100, 'the rows the editor draws carry their key (' + keyed.length + ')');
  // A keyed row says its key's words, or one of that key's variants: the ground's two colours keep
  // one key each so the depth table places them, and wear the caption of the variant the ground
  // calls them by (Detail, or Graticule, or Grid). A caption that is neither is plain English the
  // words file was never asked for. Captions holding a {n} are excluded: they are filled.
  const saidBySome = (key, text) => Object.keys(WD).some((k) => k.indexOf(key + '-') === 0
    && !/\{[a-z]+\}/.test(WD[k].text) && WD[k].text === text);
  const off = keyed.filter((f) => {
    const t = typeof f.label === 'string' ? f.label : f.label && f.label.text;
    if (typeof t !== 'string' || /\{[a-z]+\}/.test(t) || !WD[f.key] || /\{[a-z]+\}/.test(WD[f.key].text)) return false;
    return t !== W(f.key) && !saidBySome(f.key, t);
  });
  ok(!off.length, 'each keyed row says its key\u2019s words, or a variant of them',
    off.slice(0, 4).map((f) => f.key + '=' + JSON.stringify(f.label)).join(', '));
  // and nothing the steps draw is English written into the code: every caption, chip and option
  // label is a words value, a literal the lint holds by name (a font, an SVG fragment, a figure
  // set, a preset's own title), or carries no letters at all
  const heldJson = JSON.parse(fs.readFileSync(path.join(RT, '_selftest', 'words-literals-held.json'), 'utf8'));
  const held = new Set(Object.keys(heldJson)
    .filter((f) => /^apps\/flights\/editor\//.test(f))
    .reduce((all, f) => all.concat(Object.keys(heldJson[f])), []));
  // two classes of caption are not prose and translate as themselves: the typefaces the bake offers,
  // which the design asks for by name, and the bearing figures, which are the glyphs the rose draws
  const glyphs = new Set(['N E S W', 'N 30 60 E', '030 060', '3 6 9'].concat(B.FACES || []));
  const kit = D['words:kit@en'] || {};
  // and the art the site generates (flights-art.js, written by apps/flights/art/make_art.py): a
  // preset's title is the manifest's own string, and it travels inside the design as written
  const art = JSON.stringify(window.FlightsArt);
  const said = new Set(Object.keys(WD).map((k) => WD[k].text)
    .concat(Object.keys(kit).map((k) => (kit[k] || {}).text)));
  const labels = [];
  for (const f of A.rows) {
    const add = (v) => { if (typeof v === 'string') labels.push(v); else if (v && typeof v.text === 'string') labels.push(v.text); };
    if (f.isRow || f.isHead) add(f.label);
    (f.opts || []).forEach((o) => add(o.label));
  }
  // a caption the code filled from a words text carrying that placeholder is still words
  const filled = (t) => [...said].some((v) => {
    if (!/\{[a-z]+\}/.test(v)) return false;
    return new RegExp('^' + v.split(/\{[a-z]+\}/)
      .map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('[\\s\\S]+') + '$').test(t);
  });
  const english = [...new Set(labels)].filter((t) => /[A-Za-z]/.test(t) && !/\u2039/.test(t)
    && !said.has(t) && !held.has(t) && !glyphs.has(t) && art.indexOf('"' + t + '"') < 0
    && !filled(t));
  ok(!english.length, 'every caption the steps draw is words, held by name, or letterless',
    english.slice(0, 6).join(' | '));
}

/* ---- reworded: the same walk with every text replaced by nonsense of the same shape ---- */
const reword = (v, i) => {
  if (v && typeof v === 'object') { const o = {}; Object.keys(v).forEach((k) => { o[k] = reword(v[k], i); }); return o; }
  return 'Zq' + i + ' ' + (String(v).match(/\{[a-z]+\}/g) || []).join(' ') + ' xv';
};
{
  const A = walk();
  const orig = {};
  for (const id of ['words:flights@en', 'words:kit@en']) {
    orig[id] = D[id];
    const o = {}; let i = 0;
    for (const [k, e] of Object.entries(D[id])) { o[k] = {}; for (const f of Object.keys(e)) o[k][f] = reword(e[f], i); i++; }
    D[id] = o;
  }
  const B2 = walk();
  D['words:flights@en'] = orig['words:flights@en']; D['words:kit@en'] = orig['words:kit@en'];
  ok(!B2.drawn.filter((t) => /^THREW |^CHOICE THREW /.test(t)).length, 'reworded: every start still draws every step, state and choice');
  ok(!holes(B2).length && !unfilled(B2).length, 'reworded: no missing key and no unfilled placeholder');
  ok(B2.sig.join('\n') === A.sig.join('\n'), 'reworded: the same rows in the same order, keyed by key (' + B2.sig.length + ' views)',
    B2.sig.filter((x, i) => x !== A.sig[i]).slice(0, 2).join(' || ') + ' WAS ' + A.sig.filter((x, i) => x !== B2.sig[i]).slice(0, 2).join(' || '));
}

console.log(fails ? 'FAIL ' + fails + ' of ' + checked : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
