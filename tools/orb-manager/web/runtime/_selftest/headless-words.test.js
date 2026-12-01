#!/usr/bin/env node
// The words plumbing (clock-bench-phase1-design §4.2, P1-1): OrbStudio.words, its locales and
// plurals, the label objects fieldKit takes, the engine's grey tag, inherit links by value, and
// coded refusals. Rendered through the same recording stand-in for React headless-studio uses.
//
//   node headless-words.test.js
'use strict';
const path = require('path');
const fs = require('fs');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };

global.window = globalThis;
const FRAG = Symbol('fragment');
global.React = { Fragment: FRAG, createElement: (type, props, ...kids) => ({ type, props: props || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false) }),
  useRef: (v) => ({ current: v }), useLayoutEffect: () => {}, useEffect: () => {}, useState: (v) => [v, () => {}] };
// the page's order (host@1/page.html): the lookup and the kit's words first
require(path.join(__dirname, '..', 'ui@1', 'words.js'));
require(path.join(__dirname, '..', 'studio@1', 'words.en.js'));
global.GorbBake = require(path.join(__dirname, '..', 'baker@1', 'orbtheme-baker.js'));
require(path.join(__dirname, '..', 'theme@1', 'preview.js'));
require(path.join(__dirname, '..', 'theme@1', 'measure.js'));
require(path.join(__dirname, '..', 'studio@1', 'studio.js'));
const S = OrbStudio;
const expand = (n) => {
  if (n == null || typeof n !== 'object') return n;
  if (typeof n.type === 'function') return expand(n.type(Object.assign({}, n.props, n.kids.length ? { children: n.kids.length === 1 ? n.kids[0] : n.kids } : {})));
  return { type: n.type, props: n.props, kids: n.kids.map(expand).filter((k) => k !== null && k !== undefined) };
};
const all = (n, f, out) => { out = out || []; if (n && typeof n === 'object') { if (f(n)) out.push(n); (n.kids || []).forEach((k) => all(k, f, out)); } return out; };
const text = (n) => (n == null ? '' : typeof n !== 'object' ? String(n) : (n.kids || []).map(text).join(''));

// a test app's words, and a test locale with three plural forms (Polish: one, few, many)
const D = window.OrbData;
D['words:demo@en'] = {
  'demo.hello': { text: 'Hello, {name}.' },
  'demo.two': { text: 'From {a} to {b}' },
  'demo.parts': { text: { one: '{n} part', other: '{n} parts' } },
  'demo.label': { text: 'Logo or words', hint: 'Printed or applied text, a logo or a mark' },
  'demo.only-en': { text: 'Only in English' },
  'demo.site': { text: 'On the hub', web: 'On the site' },
  'kit.error.unknown': { text: 'Oops: {why}' },
};
D['words:demo@pl'] = {
  'demo.hello': { text: 'Cześć, {name}.' },
  'demo.parts': { text: { one: '{n} część', few: '{n} części', many: '{n} częściów', other: '{n} części*' } },
};

// ---- the lookup
{
  S.words.reset();
  const W = S.words('demo');
  ok(W('demo.hello', { name: 'Zion' }) === 'Hello, Zion.', 'a key answers its text with the placeholders filled');
  ok(W('demo.two', { a: 1 }) === 'From 1 to ', 'a placeholder the call does not pass renders as nothing, never as {b}');
  const miss = W('demo.nope');
  ok(miss === '‹demo.nope›', 'a missing key answers the key in angle quotes', miss);
  let threw = false; try { W(''); W(null); } catch (e) { threw = true; }
  ok(!threw, 'a missing or empty key never throws');
  ok(S.words.missing().includes('demo.nope'), 'and is counted, so the walk fails on it');
  ok(W.has('demo.hello') && !W.has('demo.nope'), 'has() tells a held key from a missing one');
  ok(W('demo.parts', { n: 1 }) === '1 part' && W('demo.parts', { n: 3 }) === '3 parts' && W('demo.parts', { n: 0 }) === '0 parts', 'en plurals: one, other');
  ok(W.hint('demo.label') === 'Printed or applied text, a logo or a mark' && W.hint('demo.hello') === '', 'hint() is the entry’s hint, or nothing');
}
// ---- a locale: three forms, and the key-by-key fallback to en, counted
{
  S.words.reset();
  const P = S.words('demo', 'pl');
  ok(P('demo.parts', { n: 1 }) === '1 część' && P('demo.parts', { n: 3 }) === '3 części' && P('demo.parts', { n: 5 }) === '5 częściów', 'a three-form locale picks one, few and many by Intl.PluralRules');
  ok(P('demo.hello', { name: 'Zion' }) === 'Cześć, Zion.', 'a translated key answers the translation');
  ok(S.words.fallbacks() === 0, 'nothing has fallen back yet');
  ok(P('demo.only-en') === 'Only in English', 'a key the translation lacks falls back to en, key by key');
  ok(S.words.fallbacks() === 1, 'and the fallback is counted, so a translation’s gaps are visible');
  ok(P('demo.nowhere') === '‹demo.nowhere›', 'a key in neither is still missing, not a hidden English copy');
}
// ---- the kit's words and an app's override
{
  const K = S.words('kit');
  ok(K('kit.error.unknown', { why: 'x' }) === 'Something went wrong: x', 'the kit’s own file is loaded');
  S.words.app = 'demo';
  ok(K('kit.error.unknown', { why: 'x' }) === 'Oops: x', 'the app the kit draws for may override a kit key');
  ok(S.words('demo')('kit.error.unknown', { why: 'y' }) === 'Oops: y', 'and its own lookup reads the override too');
  S.words.app = '';
  ok(K('kit.error.unknown', { why: 'x' }) === 'Something went wrong: x', 'with no app, the kit’s own words');
  ok(S.words('other')('demo.hello') === '‹demo.hello›', 'one app’s file is not another’s');
}
// ---- the site's variant
{
  const W = S.words('demo');
  ok(W('demo.site') === 'On the hub', 'with no host, the hub’s sentence');
  const T0 = window.OrbTheme;
  window.OrbTheme = { hostText: (hub, web) => web };
  ok(W('demo.site') === 'On the site', 'under the site, the entry’s web variant');
  window.OrbTheme = T0;
}
// ---- v1.9.5: {site}, the site's name, from the host and never a domain in the words
{
  const D2 = window.OrbData;
  D2['words:demo@en']['demo.named'] = { text: 'Kept on {site}.', web: 'Saved on {site}, {name}.' };
  const W = S.words('demo');
  const T0 = window.OrbTheme;
  delete window.OrbTheme;
  ok(W('demo.named') === 'Kept on Orb Studio.', 'with no host, the kit’s own name: Orb Studio', W('demo.named'));
  window.OrbTheme = { hostInfo: () => ({ kind: 'hub', site: '' }), hostText: (hub) => hub };
  ok(W('demo.named') === 'Kept on Orb Studio.', 'a hub, which names no site: Orb Studio', W('demo.named'));
  window.OrbTheme = { hostInfo: () => ({ kind: 'web', site: 'Test Studio' }), hostText: (hub, web) => web };
  ok(W('demo.named', { name: 'Ann' }) === 'Saved on Test Studio, Ann.', 'a web host’s name fills {site}, web variant included', W('demo.named', { name: 'Ann' }));
  ok(W('demo.named', { site: 'Given' }) === 'Saved on Given, .', 'a {site} the call passes wins');
  ok(W.rich('demo.named', { name: 'Ann' }).join('') === 'Saved on Test Studio, Ann.', 'and the rich form fills it the same');
  window.OrbTheme = { hostInfo: () => { throw new Error('boom'); }, hostText: (hub) => hub };
  ok(W('demo.named') === 'Kept on Orb Studio.', 'a host that cannot answer is no name: Orb Studio');
  window.OrbTheme = { hostInfo: () => ({ kind: 'web', site: '{name}' }), hostText: (hub, web) => web };
  ok(W('demo.named', { name: 'Ann' }) === 'Saved on {name}, Ann.', 'a name is text, never read again as a placeholder');
  window.OrbTheme = T0;
  delete D2['words:demo@en']['demo.named'];
}
// ---- refusals as codes
{
  const W = S.words('demo');
  D['words:demo@en']['demo.refused'] = { text: 'The picture “{name}” has not loaded.' };
  const e = S.refusal('demo.refused', { name: 'dial.png' }, 'The picture "dial.png" has not loaded.');
  ok(e instanceof Error && e.code === 'demo.refused' && e.vars.name === 'dial.png' && /dial\.png/.test(e.message), 'a refusal is an Error with a code, vars, and its English message');
  ok(W.error(e) === 'The picture “dial.png” has not loaded.', 'W.error renders a coded refusal through the words');
  ok(W.error(new Error('fetch failed')) === 'Oops: fetch failed', 'one without a code is its message inside "Something went wrong"');
  ok(W.why(new Error('fetch failed')) === 'fetch failed' && W.why(e) === W.error(e), 'W.why is the refusal’s own sentence');
  ok(W.error({ code: 'demo.unheard', message: 'raw' }) === 'Oops: raw', 'a code no file holds falls back to its message');
}
// ---- label objects in fieldKit, the grey tag drawn and not drawn
{
  const W = S.words('demo');
  const K = S.fieldKit();
  const L = W.label('demo.label', { tag: 'Flare' });
  ok(L.key === 'demo.label' && L.text === 'Logo or words' && L.hint && L.tag === 'Flare', 'W.label answers {key, text, hint, tag}');
  const f = K.Sl(L, 'a', [{ v: 'a', label: 'A' }], () => {});
  ok(f.key === 'demo.label' && f.label === 'Logo or words' && f.tip === L.hint && f.tag === 'Flare', 'a builder given a label object carries key, text, hint as tip, and tag');
  const g = K.Sl('Plain', 'a', [{ v: 'a', label: 'A' }], () => {});
  ok(g.label === 'Plain' && g.key === '' && g.tag === '', 'a string label works as it always did');
  const rows = [K.H(W.label('demo.label', { tag: 'Flare' })), f, K.Rg(W.label('demo.label', { tag: 'logo OR WORDS' }), 1, 0, 2, 1, () => {}), g];
  const tree = expand(S.Fields({ fields: rows }));
  const tags = all(tree, (n) => n.type === 'small' && n.props.className === 'st-etag').map(text);
  ok(tags.length === 2 && tags.every((t) => t === 'Flare'), 'the engine tag is drawn beside a differing label and its section head', tags.join());
  ok(!all(tree, (n) => n.type === 'small' && text(n) === 'logo OR WORDS').length, 'a tag equal to the label (case-insensitive) is not drawn');
  const Co = K.Co(W.label('demo.label'), '#ff0000', () => {});
  ok(Co.label === 'Logo or words', 'a colour row takes a label object too');
  // the layer rows: etag beside the row's label, the "above the hands" tag kept
  const lr = S.layerRows([{ id: 'f1', band: 'b', label: 'Logo or words', movable: false }, { id: 'f2', band: 'b', label: 'Flare', movable: false }],
    { move: () => ({ ok: false, reason: '' }), etag: () => 'Flare', tag: () => 'above the hands' });
  ok(lr[1].etag === 'Flare' && lr[2].etag === '' && lr[1].tag === 'above the hands', 'layerRows: etag when the engine name differs, none when it is the label');
  const lt = expand(S.Layers({ rows: lr }));
  ok(all(lt, (n) => n.type === 'small' && n.props.className === 'st-etag').map(text).join() === 'Flare', 'Layers draws the etag grey, once');
}
// ---- inherit by value: rewording an option keeps the link
{
  const K = S.fieldKit({ inherit: [{ v: ['same', 'match'], src: 'the dial' }, { v: 'default', src: 'the defaults' }] });
  const opts = [{ v: 'same', label: 'Zxq qqq' }, { v: 'red', label: 'Red' }];
  const linked = K.Sl('Colour', 'same', opts, () => {});
  ok(linked.hasLink && /the dial/.test(linked.linkText), 'a reworded "Same as dial" still links to the dial, by value', linked.linkText);
  let got = null;
  const over = K.Sl('Colour', 'red', opts, (v) => { got = v; });
  over.relink();
  ok(over.hasLink && got === 'same', 'and re-linking picks the follow option by value');
  const byK = K.Sl('Disc', 'x', [{ v: 'x', k: 'match', label: 'Nonsense' }], () => {});
  ok(byK.hasLink, 'an option’s k matches too');
  const kOnly = S.fieldKit({ inherit: [{ k: ['match'], src: 'the dial' }] });
  ok(kOnly.Sl('Rear', 'x', [{ v: 'match', label: 'Match wheels' }], () => {}).hasLink === false && kOnly.Sl('Disc', 'x', [{ v: 'auto', k: 'match', label: 'Zz' }], () => {}).hasLink,
    'a rule by k follows only the options marked so, never one whose value happens to be the same word');
  const sw = kOnly.Sw('Colour', 'match', [{ k: 'red', label: 'Red', bg: '#f00' }], () => {}, [{ k: 'match', label: 'Qqq', text: '=' }], (o) => (o.k === 'match' ? 'match' : o.label));
  ok(sw.hasLink && /the dial/.test(sw.linkText), 'a swatch’s extra option keeps its k, so a reworded Match dial still follows the dial');
  const old = S.fieldKit({ inherit: [{ re: /^Same as dial/, src: 'the dial' }] });
  ok(old.Sl('Colour', 'same', [{ v: 'same', label: 'Same as dial' }], () => {}).hasLink, 'a caller that passes only re (flights, weather) still matches the label');
  ok(!S.fieldKit().Sl('Colour', 'a', [{ v: 'a', label: 'Defaulted' }], () => {}).hasLink && S.fieldKit().Sl('C', 'a', [{ v: 'a', label: 'Default (x)' }], () => {}).hasLink, 'the kit’s default rule is unchanged');
}
// ---- a hostile string is drawn as text
{
  const K = S.fieldKit();
  const evil = '<img src=x onerror="window.__pwned=1">';
  const tree = expand(S.Fields({ fields: [K.Sl(evil, 'a', [{ v: 'a', label: evil }], () => {})] }));
  const strs = []; all(tree, (n) => { (n.kids || []).forEach((k) => { if (typeof k === 'string') strs.push(k); }); return false; });
  ok(strs.includes(evil) && !window.__pwned, 'a value with markup is a text child, never markup');
  const src = fs.readFileSync(path.join(__dirname, '..', 'studio@1', 'studio.js'), 'utf8') + fs.readFileSync(path.join(__dirname, '..', 'host@1', 'host.js'), 'utf8');
  ok(!/dangerouslySetInnerHTML|innerHTML\s*=/.test(src), 'and the kit never writes HTML from a string');
}
// ---- the data files load as data
{
  ok(window.OrbData && window.OrbData['words:kit@en'] && typeof window.OrbData['words:kit@en'] === 'object', 'studio@1/words.en.js registers words:kit@en');
  const page = fs.readFileSync(path.join(__dirname, '..', 'host@1', 'page.html'), 'utf8');
  const at = (f) => page.indexOf('/runtime/' + f);
  ok(at('ui@1/words.js') > 0 && at('ui@1/words.js') < at('studio@1/words.en.js') && at('studio@1/words.en.js') < at('theme@1/send.js') && at('theme@1/send.js') < at('studio@1/studio.js'),
    'the editor page loads the lookup and the kit\u2019s words before theme@1 and studio@1, so their tables can be words');
  ok(OrbStudio.words === S.words && typeof S.refusal === 'function', 'ui@1/words.js defines OrbStudio.words, the name the editors call it by');
}

// ---- the fit: a button whose click shows its readings (§3.4)
{
  const fit = { dot: '#3fb950', text: 'Fits · 6 fps · 3,413 KB', tip: 't', panel: [{ label: 'Live rows', text: '3 of 24 live rows' }, { label: 'Frame rate', text: '~6 of 8 fps' }, { label: 'Size', text: '3,413 KB' }] };
  const shut = expand(S.TopBar({ crumb: 'Clock', fit }));
  const btn = all(shut, (n) => n.type === 'button' && n.props.className === 'st-fit')[0];
  ok(btn && text(btn) === 'Fits · 6 fps · 3,413 KB' && !all(shut, (n) => n.props && n.props.className === 'st-fit-panel').length, 'the fit is a button, its readings closed');
  const us = React.useState; React.useState = () => [true, () => {}];
  const open = expand(S.TopBar({ crumb: 'Clock', fit }));
  React.useState = us;
  const pan = all(open, (n) => n.props && n.props.className === 'st-fit-panel')[0];
  ok(pan && pan.kids.map(text).join('|') === 'Live rows3 of 24 live rows|Frame rate~6 of 8 fps|Size3,413 KB', 'pressed, it shows the moving layers, the frame rate and the size', pan && pan.kids.map(text).join('|'));
  const bare = expand(S.TopBar({ crumb: 'Clock', fit: { dot: '#fff', text: 'Fits', tip: '' } }));
  ok(all(bare, (n) => n.type === 'div' && n.props.className === 'st-fit').length === 1, 'a fit with no readings is the dot and its words, as before');
  // §3.4: the verdict's words are the kit's own, said from its numbers. measure.js keeps its
  // English for any caller that is not the host, so the two no longer read the same — what still
  // binds them is the verdict and every number in it.
  const nums = (s) => (String(s).match(/\d+/g) || []).join(',');
  [{ rows: 3, cap: 24, want: 8, pace: 6 }, { rows: 30, cap: 24 }, { rows: 3, cap: 24 }, { rows: 3, cap: 24, want: 8, pace: 8 }, { rows: 3, cap: 24, want: 8, pace: 2 }].forEach((o) => {
    const v = OrbTheme.fit(o), x = S.verdictWords(v);
    ok(!/\{[a-z]+\}/.test(x.text + x.note + x.short) && x.text !== v.text
      && nums(x.text + ' ' + x.note + ' ' + x.short) === nums(v.text + ' ' + v.note + ' ' + v.short),
      'the verdict in words says what measure.js says, in the owner’s words, for ' + JSON.stringify(o), JSON.stringify(x) + ' vs ' + v.text);
  });
}
// ---- every key the kit asks for is in words:kit@en
{
  const kit = window.OrbData['words:kit@en'];
  const files = ['host@1/host.js', 'studio@1/studio.js', 'theme@1/session.js', 'theme@1/send.js', 'theme@1/preview.js', 'ui@1/words.js', 'baker@1/orbtheme-baker.js'];
  const asked = new Set();
  for (const f of files) {
    const src = fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
    for (const m of src.matchAll(/\b(?:W|Wd|W\.rich|W\.label|W\.hint|refusal|S\.refusal)\('([a-z0-9]+(?:\.[a-z0-9-]+)+)'/g)) asked.add(m[1]);
    for (const m of src.matchAll(/'(svg_[a-z0-9_]+)'/g)) asked.add('studio.' + m[1].replace(/_/g, '-'));
  }
  const lacking = [...asked].filter((k) => !kit[k]);
  ok(asked.size > 300 && !lacking.length, 'every key the kit’s code asks for is in studio@1/words.en.js (' + asked.size + ')', lacking.join(', '));
  const unused = Object.keys(kit).filter((k) => !asked.has(k) && !/^(kit\.error\.unknown$|fit\.)/.test(k));
  if (unused.length) console.log('note keys no kit code names (Zion may write ahead): ' + unused.join(', '));
  // a refusal said in words reads as its English message
  const e = S.refusal('send.the-hub-closed-the-connection-mid', {}, 'the hub closed the connection mid-send');
  ok(S.words('kit').error(e) === e.message, 'a kit refusal rendered by code reads as its message');
}

// ---- the baker's refusals are codes (P1-2b)
{
  const kit = window.OrbData['words:kit@en'];
  const src = fs.readFileSync(path.join(__dirname, '..', 'baker@1', 'orbtheme-baker.js'), 'utf8');
  const bare = (src.match(/new Error\(/g) || []).length;
  ok(bare === 1 && /function refusal\(code, vars, message\) \{\n\s*var e = new Error\(message\);/.test(src), 'the baker builds no Error but through refusal()', bare + ' new Error(');
  const codes = [...src.matchAll(/\brefusal\('([^']+)'/g)].map((m) => m[1]);
  const throws = (src.match(/\bthrow\b/g) || []).length;
  const rethrows = (src.match(/\bthrow (e|err|x|ex|e2)\b;?/g) || []).length;
  ok(codes.length >= 300 && codes.length >= throws - rethrows, 'every throw in the baker carries a code (' + codes.length + ' refusals, ' + throws + ' throws, ' + rethrows + ' rethrows)');
  const lacking = [...new Set(codes)].filter((k) => !kit[k] || !/^baker\./.test(k));
  ok(!lacking.length, 'and every code is a words:kit@en key under baker.', lacking.slice(0, 8).join(', '));
  // provoked: each reads in words exactly as its English message, an undefined value included
  const G = global.GorbBake, Wk = S.words('kit');
  const inputs = [[], [null], [{}], [new Uint8Array(16)], ['x'], [{ name: '' }], [[{}, {}]], [{}, {}], [{ rects: [1, 2] }], [{ name: 'x'.repeat(200) }]];
  let n = 0; const seen = new Set(), off = [];
  for (const k of ['caps', 'aux', 'bank', 'rects', 'packHeader', 'writeContainer', 'nameBytes', 'checkClockRows', 'packGeom', 'packSpr', 'tourb', 'gifs', 'bakeAux', 'blankRecord', 'fieldsOf', 'nameToken', 'clockTempo', 'v6Drive', 'framesToU16']) {
    if (typeof G[k] !== 'function') continue;
    for (const a of inputs) {
      let e = null;
      try { G[k](...a); } catch (x) { e = x; }
      // garbage in may also trip a plain TypeError before the baker's own check: not a refusal
      if (!e || e instanceof TypeError || !/^Error$/.test(e.name)) continue;
      n++;
      if (!e.code) { off.push(k + ': no code: ' + e.message); continue; }
      seen.add(e.code);
      // v1.9.16: the words lost their em dashes before the baker's own English did (a later slice);
      // until then a message that still carries one is compared with its dash and the punctuation that replaced it set aside
      const loose = (t) => t.replace(/\s*[\u2014:;,]\s*/g, ' ');
      if (/\u2014/.test(e.message) ? loose(Wk.error(e)) !== loose(e.message) : Wk.error(e) !== e.message) off.push(k + ': ' + e.code + ' reads "' + Wk.error(e) + '"');
    }
  }
  ok(n >= 20 && seen.size >= 5 && !off.length, 'a provoked baker refusal carries its code and reads in words as its message (' + n + ' refusals, ' + seen.size + ' codes)', off.slice(0, 4).join(' | '));
}

// v1.9.16 (owner): no user-facing word carries an em dash, in Orb Manager's words or the kit's
{
  const vm = require('vm');
  const said = (v) => (v && typeof v === 'object') ? Object.keys(v).map((f) => said(v[f])).join(' ') : String(v == null ? '' : v);
  const dashedIn = (file) => {
    const sandbox = { window: {} };
    vm.runInNewContext(fs.readFileSync(file, 'utf8'), sandbox);
    const bag = sandbox.window.OrbData;
    const out = []; let n = 0;
    Object.keys(bag).forEach((b) => Object.keys(bag[b]).forEach((k) => { n++; const e = bag[b][k]; if (/\u2014/.test(said(e.text) + ' ' + said(e.hint) + ' ' + said(e.web))) out.push(k); }));
    return { n, out };
  };
  const hubW = dashedIn(path.join(__dirname, '..', '..', 'words.en.js'));
  ok(hubW.n > 500 && !hubW.out.length, 'no Orb Manager word carries an em dash (' + hubW.n + ' words)', hubW.out.slice(0, 6).join(', '));
  const kitW = dashedIn(path.join(__dirname, '..', 'studio@1', 'words.en.js'));
  ok(kitW.n > 300 && !kitW.out.length, 'no editor kit word carries an em dash (' + kitW.n + ' words)', kitW.out.slice(0, 6).join(', '));
}

console.log(fails ? 'FAIL ' + fails + ' of ' + checked : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
