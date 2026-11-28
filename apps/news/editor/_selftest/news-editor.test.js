#!/usr/bin/env node
// The news editor's suite, node alone (the browser's half is bake_check.py):
//   - the templates are the hand-baked looks: Scope and Paper baked by news-bake.js hold every row
//     of hand-baked.json (the plan theme_plan.py took of apps/news/art/bake_theme.py's two files
//     before the editor replaced it): every field and every frame's bytes, the preview apart;
//   - every control the editor offers changes the bake (the ones node can bake: colours, rules,
//     rings, the masthead's word, the faces and sizes the glyph sheets hold; the size of ten on
//     the glass and of the source lines change only to sizes the sheets lack: bake_check.py's);
//   - hostile designs: a huge or non-ASCII masthead, an unknown face, a missing picture, colours
//     that are not colours, sizes that are not numbers, a design that is not a news one;
//   - the words: the orb's words as words.h spells them, every key the code names is in the file,
//     no em dash, and the depth table names only fields the steps draw;
//   - the layout port against layout.c's own numbers (the faces and blocks host_news_test.py holds).
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const HERE = __dirname, ED = path.dirname(HERE), ROOT = path.resolve(ED, '..', '..', '..');
const RT = path.join(ROOT, 'tools', 'orb-manager', 'web', 'runtime');
global.window = global;
require(path.join(RT, 'ui@1', 'words.js'));
require(path.join(ED, 'news-words.en.js'));
require(path.join(ED, 'news-templates.en.js'));
require(path.join(ED, 'news-depth.js'));
require(path.join(ED, 'news-art.js'));
require(path.join(ED, 'news-layout.js'));
require(path.join(ED, 'news-bake.js'));
require(path.join(ED, 'news-editor.js'));
window.GorbBake = require(path.join(RT, 'baker@1', 'orbtheme-baker.js'));
const B = window.NewsBake, L = window.NewsLayout, GB = window.GorbBake;
const HAND = JSON.parse(fs.readFileSync(path.join(HERE, 'hand-baked.json'), 'utf8'));
const FIELDS = ['class', 'flags', 'order', 'alpha', 'slot', 'n_frames', 'x', 'y', 'w', 'h', 'pivot_x', 'pivot_y',
  'radius', 'kind', 'src', 'span', 'vmin', 'vmax', 'end', 'digit', 'str'];
const PREVIEW = 9;

let fails = 0, checks = 0;
const ok = (c, msg) => { checks++; if (!c) { fails++; console.log('FAIL ' + msg); } return c; };

// theme_plan.py's plan, in JS: each row's fields and one digest of its frames
function plan(bytes) {
  const sec = GB.verifyBundle3(bytes).sections[0], els = sec.blob.elements, spr = sec.blob.sprites, art = sec.art;
  const rows = [];
  let preview = null;
  for (const e of els) {
    const h = crypto.createHash('sha256');
    let n = 0;
    for (let i = e.frame0; i < e.frame0 + e.n_frames && i < spr.length; i++) {
      const s = spr[i];
      h.update(s.w + 'x' + s.h + ':');
      h.update(Buffer.from(art.subarray(s.off, s.off + s.size)));
      n++;
    }
    const rec = {};
    for (const k of FIELDS) rec[k] = e[k] | 0;
    rec.frames = n + ':' + h.digest('hex').slice(0, 24);
    if (e['class'] === PREVIEW) preview = rec; else rows.push(rec);
  }
  return { rows, preview };
}
const rowName = (r) => 'class ' + r['class'] + ' slot ' + r.slot;
function diffRows(got, want) {
  const out = [];
  if (got.length !== want.length) out.push(got.length + ' rows, not ' + want.length);
  for (let i = 0; i < Math.min(got.length, want.length); i++) {
    const g = got[i], w = want[i], bad = FIELDS.concat(['frames']).filter((k) => g[k] !== w[k]);
    if (bad.length) out.push(rowName(w) + ': ' + bad.map((k) => k + ' ' + g[k] + ' != ' + w[k]).join(', '));
  }
  return out;
}
const DOC = (d) => new TextEncoder().encode(JSON.stringify({ format: 'wc-design', schema: B.SCHEMA, app: 'news', appVersion: 'test', design: d }));
const bake = (d) => B.bake(d, { design: DOC(d), bakedS: 0 });
const digest = (p) => crypto.createHash('sha256').update(JSON.stringify(p.rows)).digest('hex');

async function templates() {
  for (const [key, file] of [['scope', 'news-scope.orbtheme'], ['paper', 'news-paper.orbtheme']]) {
    const d = B.preset(key), r = await bake(d), p = plan(r.bytes), want = HAND[file];
    const bad = diffRows(p.rows, want.rows);
    ok(!bad.length, key + ' is not the hand-baked ' + file + ':\n    ' + bad.join('\n    '));
    ok(p.preview && p.preview.w === 232 && p.preview.h === 232, key + ': no 232 px preview');
    if (!bad.length) console.log('ok   template ' + key + ' = hand-baked ' + file + ': ' + p.rows.length + ' rows, every field and frame; '
      + r.bytes.length + ' B, ' + Math.round(r.psram / 1024) + ' KB of label planes (hand-baked: ' + want.art_bytes + ' B of art)');
  }
}

// every control the editor offers that node can bake, each changing the bake
const CONTROLS = {
  'plate.kind flat': (d) => { d.plate.kind = 'flat'; },
  'plate.centre': (d) => { d.plate.centre = '#203040'; },
  'plate.rim': (d) => { d.plate.rim = '#401020'; },
  'plate.rings off': (d) => { d.plate.rings = false; },
  'plate.ring': (d) => { d.plate.ring = '#FF0000'; },
  'masthead.text': (d) => { d.masthead.text = 'Headlines'; },
  'masthead.face': (d) => { d.masthead.face = 'DejaVu Serif'; d.masthead.px = 30; },
  'masthead.px': (d) => { d.masthead.face = 'DejaVu Serif'; d.masthead.px = 30; d.masthead.bold = true; },
  'masthead.top': (d) => { d.masthead.top = '#FFFFFF'; },
  'masthead.foot': (d) => { d.masthead.foot = '#000000'; },
  'masthead.rule double': (d) => { d.masthead.rule = 'double'; },
  'masthead.rule none': (d) => { d.masthead.rule = 'none'; },
  'masthead.ruleColour': (d) => { d.masthead.ruleColour = '#FFFFFF'; },
  'head.face': (d) => { d.head.face = 'DejaVu Serif'; },
  'head.px': (d) => { d.head.px = 12; },
  'head.ink': (d) => { d.head.ink = '#FFFFFF'; },
  'head.accent': (d) => { d.head.accent = '#FF00FF'; },
  'meta.face': (d) => { d.meta.face = 'DejaVu Serif'; },
  'meta.colour': (d) => { d.meta.colour = '#123456'; },
  'meta.warning': (d) => { d.meta.warning = '#FF0000'; },
  'card.face': (d) => { d.card.face = 'DejaVu Serif'; },
  'card.px': (d) => { d.card.px = 12; },
  'card.ink': (d) => { d.card.ink = '#FFFF00'; },
  'card.rule off': (d) => { d.card.rule = false; },
  'card.ruleColour': (d) => { d.card.ruleColour = '#00FFFF'; },
  'footer.face': (d) => { d.footer.face = 'DejaVu Serif'; },
  'footer.px': (d) => { d.footer.px = 17; },
  'footer.colour': (d) => { d.footer.colour = '#ABCDEF'; },
  'footer.warning': (d) => { d.footer.warning = '#FF0000'; },
};

async function controls() {
  const base = digest(plan((await bake(B.preset('scope'))).bytes));
  let n = 0;
  for (const [name, f] of Object.entries(CONTROLS)) {
    const d = B.preset('scope');
    f(d);
    const r = await bake(d), p = plan(r.bytes);
    n += ok(digest(p) !== base, 'the control ' + name + ' does not change the bake');
    bound(name, r, d);
  }
  console.log('ok   ' + n + ' of ' + Object.keys(CONTROLS).length + ' controls change the bake, every one binding as main.c reads it');
}

// the theme as apps/news/main.c binds it: every block's label, the faces' fonts named by the
// labels, the values' layout and length, the summary's own labels all or none and in its font
function bound(name, r, d) {
  const sec = GB.verifyBundle3(r.bytes).sections[0], els = sec.blob.elements;
  const lab = {}, fonts = {};
  for (const e of els) {
    if (e['class'] === GB.classId('aux') && e.kind === 2) lab[e.slot] = e;
    if (e['class'] === GB.classId('text')) fonts[e.slot] = e;
  }
  for (let s = 0; s < 28; s++) if (!ok(!!lab[s], name + ': no label ' + s)) return;
  const own = [31, 32, 33, 34].filter((s) => lab[s]);
  ok(own.length === 0 || own.length === 4, name + ': ' + own.length + ' of the summary’s own labels');
  const body = lab[24].str & 15, head = lab[0].str & 15;
  ok((own.length === 4) === (body !== head), name + ': the summary has its own font but no labels of its own, or the other way');
  own.forEach((s) => ok((lab[s].str & 15) === body, name + ': label ' + s + ' is not in the summary’s font'));
  for (const e of Object.values(lab)) for (let k = 0; k < 4; k++) {
    const f = (e.str >> (4 * k)) & 15;
    ok(f === 15 || !!fonts[f], name + ': label ' + e.slot + ' names font ' + f + ', which the theme lacks');
  }
  const vals = els.filter((e) => e['class'] === 11);
  ok(vals.length === 1, name + ': ' + vals.length + ' values rows');
  const vb = vals.length && sec.blob.sprites[vals[0].frame0];
  const two = d.masthead.text !== B.APP_TITLE;
  ok(vals.length && vals[0].src === (two ? 2 : 1) && vb.w === (two ? 579 + d.masthead.text.length : 578),
    name + ': values of layout ' + (vals[0] && vals[0].src) + ', ' + (vb && vb.w) + ' B');
  ok(els.length <= 64, name + ': ' + els.length + ' rows, past CLK_ROW_MAX');
}

async function hostile() {
  const cases = [
    ['a huge masthead', (d) => { d.masthead.text = 'X'.repeat(100000); }, (d, r) => r && B.complete(d).masthead.text.length === 24],
    ['a non-ASCII masthead', (d) => { d.masthead.text = 'Les nouvelles été — \u{1F4F0}'; }, (d, r) => r && /^[\x20-\x7E]+$/.test(B.complete(d).masthead.text)],
    ['a masthead of nothing printable', (d) => { d.masthead.text = '\u0000\u0001​'; }, (d, r) => r && B.complete(d).masthead.text === B.APP_TITLE],
    ['an unknown face', (d) => { d.head.face = 'No Such Face'; d.card.face = 'own12345678'; }, (d, r) => !!r],
    // (the clamped sizes the sheets do not hold bake in the browser: bake_check.py's own-sizes)
    ['sizes that are not numbers', (d) => { d.head.px = 'big'; d.head.small = null; }, (d, r) => {
      const c = B.complete(Object.assign(B.preset('scope'), { meta: { px: -40 }, masthead: { px: 1e9 }, card: { px: NaN } }));
      return r && B.complete(d).head.px === 17 && c.meta.px === B.SIZES.meta[0] && c.masthead.px === B.SIZES.title[1] && c.card.px === 17;
    }],
    ['a missing picture', (d) => { d.plate.kind = 'picture'; d.plate.picture = null; }, null, 'news.bake.need-picture'],
    ['a picture that is a script', (d) => { d.plate.kind = 'picture'; d.plate.picture = 'javascript:alert(1)'; }, null, 'news.check.picture'],
    ['a colour that is not one', (d) => { d.head.ink = 'red; background: url(x)'; }, null, 'news.check.colour'],
    ['not a news design', () => ({ scope: {}, arm: {} }), null, 'news.check.not-news'],
    ['own fonts that are not a list', (d) => { d.fonts = 'x'; }, null, 'news.check.fonts'],
  ];
  for (const [name, f, good, refused] of cases) {
    let d = B.preset('scope');
    const nd = f(d);
    if (nd) d = nd;
    let r = null, err = null;
    try { r = await bake(d); } catch (e) { err = e; }
    if (refused) ok(err && err.code === refused, name + ': ' + (err ? 'refused as ' + err.code : 'baked') + ', not refused as ' + refused);
    else ok(!err && good(d, r), name + ': ' + (err ? 'refused: ' + err.message : 'baked wrong'));
  }
  console.log('ok   ' + cases.length + ' hostile designs: clamped, folded or refused for their reason');
}

function words() {
  const W = window.OrbData['words:news@en'];
  const wordsH = fs.readFileSync(path.join(ED, '..', 'words.h'), 'utf8');
  const C = {};
  for (const m of wordsH.matchAll(/#define\s+(W_[A-Z0-9_]+)\s+"([^"]*)"/g)) C[m[1]] = m[2];
  const orb = { 'news.orb.updated': ['W_UPDATED', '%s', '{t}'], 'news.orb.count': ['W_COUNT', '%d of %d', '{i} of {n}'],
    'news.orb.age-now': ['W_AGE_NOW'], 'news.orb.age-min': ['W_AGE_MIN', '%d', '{n}'], 'news.orb.age-hour': ['W_AGE_HOUR', '%d', '{n}'],
    'news.orb.age-day': ['W_AGE_DAY', '%d', '{n}'], 'news.orb.offline': ['W_WHY_OFFLINE'], 'news.orb.offline-2': ['W_WHY_OFFLINE_2'],
    'news.orb.feeds-failing': ['W_FEEDS_FAILING', '%s, %d', '{t}, {n}'] };
  for (const [k, [c, from, to]] of Object.entries(orb)) {
    const want = from ? C[c].replace(from === '%d of %d' ? /%d of %d/ : from, to) : C[c];
    ok(W[k] && W[k].text === want, k + ' says ' + JSON.stringify(W[k] && W[k].text) + ', words.h ' + c + ' ' + JSON.stringify(want));
  }
  ok(W['news.orb.meta-sep'].text === C.W_META.replace(/%s/g, ''), 'news.orb.meta-sep is not words.h W_META’s separator');
  ok(B.APP_TITLE === C.W_TITLE, 'news-bake.js APP_TITLE is not words.h W_TITLE');
  // every key the code names is in the file
  let named = 0;
  for (const f of ['news-bake.js', 'news-layout.js', 'news-editor.js']) {
    const p = path.join(ED, f);
    if (!fs.existsSync(p)) continue;
    const src = fs.readFileSync(p, 'utf8');
    for (const m of src.matchAll(/['"](news\.[a-z0-9.-]+[a-z0-9])['"]/g)) {
      if (/\.$/.test(m[1]) || /news\.sample\.$/.test(m[1])) continue;
      named++;
      // a prefix the code completes (PREFIX's 'news.mast' + '.face') names the keys under it
      ok(W[m[1]] || Object.keys(W).some((k) => k.startsWith(m[1] + '.')), f + ' names ' + m[1] + ', which the words file lacks');
    }
  }
  // no em dash in the editor's words
  for (const [k, e] of Object.entries(W)) for (const v of Object.values(e)) ok(!/—/.test(v), k + ' has an em dash');
  // the samples: ASCII (the orb folds), and at least one long enough to fill the card
  const S = B.samples();
  ok(S.length >= 10, S.length + ' sample stories');
  S.forEach((s, i) => ok(/^[\x20-\x7E]*$/.test(s.title + s.sum + s.src), 'sample ' + (i + 1) + ' is not ASCII'));
  ok(S.some((s) => s.sum.length > 500), 'no sample summary fills the card');
  console.log('ok   words: the orb’s ' + Object.keys(orb).length + ' words as words.h has them, ' + named + ' keys named by the code, no em dash, ' + S.length + ' stories');
}

// the depth table names only fields the steps draw: every key of a step's look and fine is a
// field's key in some state of that step (a picture background, one colour, rings off, a summary
// in a face of its own), and every field the steps draw has a words key
async function depth() {
  const E = window.NewsEditor, T = window.OrbData['depth:news'];
  const K = new Proxy({}, { get: (_, kind) => (label) => ({ kind, key: label && typeof label === 'object' ? label.key : '' }) });
  const states = [B.preset('scope'), B.preset('paper'), Object.assign(B.preset('scope'), { plate: Object.assign(B.preset('scope').plate, { kind: 'flat' }) }),
    Object.assign(B.preset('scope'), { plate: Object.assign(B.preset('scope').plate, { kind: 'picture' }) }), Object.assign(B.preset('scope'), { card: Object.assign(B.preset('scope').card, { face: 'DejaVu Serif' }) })];
  const seen = {};
  for (const d of states) {
    const b = await B.built(B.complete(d)), ui = { built: { key: E.keyOf(d), b } };
    for (const [step] of E.STEPS) {
      const rows = E.fields(step, { d, K, upd() {}, set() {}, base: d, say() {}, getIn: (o, p) => p.split('.').reduce((x, k) => x == null ? x : x[k], o), ui });
      ok(rows.length >= 2, step + ' draws ' + rows.length + ' fields');
      rows.forEach((r) => { if (r.kind !== 'Nt' && r.kind !== 'H') { ok(!!r.key, step + ': a ' + r.kind + ' with no words key'); (seen[step] = seen[step] || {})[r.key] = 1; } });
    }
  }
  let n = 0;
  for (const [step, g] of Object.entries(T)) for (const k of (g.look || []).concat(g.fine || [])) { n++; ok(seen[step] && seen[step][k], 'the depth table names ' + k + ' on ' + step + ', which no field of it carries'); }
  ok(Object.keys(T).sort().join() === E.STEPS.map((x) => x[0]).sort().join(), 'the depth table\u2019s panes are the steps');
  console.log('ok   depth: ' + n + ' keys, each a field its step draws, over ' + states.length + ' designs');
}

async function layout() {
  // the system faces' line heights are faces.h's; the port must lay the same screen layout.c lays:
  // spot checks host_news_test.py holds the C to (no line off the glass, the list above the footer)
  const b = await B.built(B.complete(B.preset('scope'))), fc = b.fc, Wd = B.orbWords(), list = B.samples();
  for (let ladder = 0; ladder < 3; ladder++) for (let sel = 0; sel < list.length; sel++) {
    const s = L.nlList(fc, Wd, list, sel, L.nlTop(sel, 0, list.length, ladder), ladder, 'Updated 10:42', 0);
    for (let i = 0; i < L.B.N; i++) {
      const bl = s.b[i];
      if (!bl.lines) continue;
      const f = fc.f[bl.face], lines = (i === L.B.CBODY ? s.body : bl.text).split('\n');
      lines.forEach((ln, k) => {
        const y = bl.y + k * f.lh, w = L.ntW(f, ln);
        ok(w <= L.lineW(y, f.lh) && w <= L.blockMaxW(i), 'ladder ' + ladder + ' sel ' + sel + ' block ' + i + ' line ' + k + ' is ' + w + ' px, past its room');
      });
    }
    ok(s.markY >= 0, 'ladder ' + ladder + ' sel ' + sel + ': no selection on the glass');
  }
  const card = L.nlCard(fc, Wd, list, 0);
  ok(card.b[L.B.CBODY].lines >= 8 && card.body.slice(-3) === '...', 'the long sample does not fill the card to its cut (' + card.b[L.B.CBODY].lines + ' lines)');
  const plan = L.stagePlan(card, fc, b.lab, B.PAD);
  const carried = plan.labels.filter((x) => [24, 0, 1, 2, 3, 4].indexOf(x.slot) >= 0).map((x) => x.text.split('\n').length).reduce((a, c) => a + c, 0);
  ok(carried === card.b[L.B.CBODY].lines, 'the card’s summary rides ' + carried + ' lines of labels, not its ' + card.b[L.B.CBODY].lines);
  plan.labels.forEach((x) => ok(x.text.length <= L.LABEL_TEXT_MAX, 'label ' + x.slot + ' carries ' + x.text.length + ' bytes, past LABEL_TEXT_MAX'));
  console.log('ok   layout: 3 ladders x ' + list.length + ' selections inside the glass; the card’s ' + card.b[L.B.CBODY].lines + ' summary lines on its labels');
}

(async () => {
  try {
    await templates();
    await controls();
    await hostile();
    words();
    await depth();
    await layout();
  } catch (e) {
    fails++;
    console.log('FAIL the suite threw: ' + (e && e.stack || e));
  }
  console.log(checks + ' checks, ' + fails + ' failed');
  console.log('news-editor.test: ' + (fails ? 'FAILED' : 'all passed'));
  process.exit(fails ? 1 : 0);
})();
