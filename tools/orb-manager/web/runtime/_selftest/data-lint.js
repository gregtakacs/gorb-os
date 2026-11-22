#!/usr/bin/env node
// The data files' lint (clock-bench-phase1-design §4.1, §4.5 layer 1). A words, templates or
// depth file is a .js file a browser runs, so this lint refusing any other shape is what makes it
// data. It runs over every data file in the tree, then over each hostile fixture in
// data-lint-fixtures/, each of which must fail with the reason its first line names
// (`// expect: <reason>`).
//
//   node data-lint.js              the tree, then the fixtures
//   node data-lint.js <file>...    those files only (as one set), no fixtures
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..', '..', '..', '..');
const FIXTURES = path.join(__dirname, 'data-lint-fixtures');

// the one statement a data file holds, under any number of `//` comment lines
const SHAPE = /^\(window\.OrbData = window\.OrbData \|\| \{\}\)\["([a-z]+):([a-z0-9-]+)(?:@([a-z]{2,3}(?:-[A-Z]{2})?))?"\] = ([\s\S]*);\s*$/;
const KEY = /^[a-z0-9]+(\.[a-z0-9-]+)+$/;
const PLACE = /\{([^{}]*)\}/g;
const ENTITY = /&(#[0-9]+|#x[0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]*);/;
const FORMS = ['zero', 'one', 'two', 'few', 'many', 'other'];
const LIMIT = { text: 300, hint: 400, web: 300 };
const ENTRY_FIELDS = ['text', 'hint', 'web'];

// every data file in the tree: a .js file whose first statement assigns into window.OrbData
function treeFiles() {
  const out = [];
  const skip = new Set(['node_modules', '.git', 'vendor', 'build', 'bin', 'data-lint-fixtures']);
  const walk = (d) => {
    let ents = [];
    try { ents = fs.readdirSync(d, { withFileTypes: true }); } catch (e) { return; }
    for (const e of ents) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) { if (!skip.has(e.name)) walk(p); continue; }
      if (!/\.js$/.test(e.name)) continue;
      // a file named as data must be data; any other file is data if it starts like one
      const named = /(^|[-.])(words|templates)\.[a-z]{2,3}(-[A-Z]{2})?\.js$|(^|[-.])depth\.js$/.test(e.name);
      let head = '';
      try { head = fs.readFileSync(p, 'utf8').slice(0, 4096); } catch (err) { continue; }
      if (named || /^(\s*\/\/[^\n]*\n)*\s*\(window\.OrbData\b/.test(head)) out.push(p);
    }
  };
  walk(path.join(ROOT, 'apps'));
  walk(path.join(ROOT, 'tools', 'orb-manager', 'web'));
  return out.sort();
}

// one file: its shape and its JSON. Answers {id, kind, app, locale, data} or throws a reason
function parse(file) {
  const raw = fs.readFileSync(file, 'utf8');
  const lines = raw.split('\n');
  let i = 0;
  while (i < lines.length && (/^\s*\/\//.test(lines[i]) || /^\s*$/.test(lines[i]))) i++;
  const body = lines.slice(i).join('\n');
  const m = SHAPE.exec(body);
  if (!m) throw new Error('not data: the file must be one `(window.OrbData = window.OrbData || {})["<kind>:<app>@<locale>"] = {…};` under // comments');
  const [, kind, app, locale, json] = m;
  if (/\/\*|\*\//.test(body.replace(/"(?:[^"\\]|\\.)*"/g, '""'))) throw new Error('not data: a block comment');
  let data;
  if (!/^\{[\s\S]*\}$/.test(json.trim())) throw new Error('not data: the value is not one JSON object');
  try { data = JSON.parse(json); } catch (e) { throw new Error('not data: not one JSON object (' + e.message + ')'); }
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('not data: the value is not one JSON object');
  if (!['words', 'templates', 'depth'].includes(kind)) throw new Error('unknown kind "' + kind + '"');
  if (kind === 'depth' && locale) throw new Error('a depth file has no locale');
  if (kind !== 'depth' && !locale) throw new Error('a ' + kind + ' file needs a locale');
  return { id: kind + ':' + app + (locale ? '@' + locale : ''), kind, app, locale: locale || '', data };
}

// a words value: a string, or plural forms of strings
function value(where, v, limit, why) {
  const strs = [];
  if (typeof v === 'string') strs.push(v);
  else if (v && typeof v === 'object' && !Array.isArray(v)) {
    const forms = Object.keys(v);
    if (!forms.length || !forms.includes('other')) why.push(where + ': plural forms need "other"');
    forms.forEach((f) => { if (!FORMS.includes(f)) why.push(where + ': unknown plural form "' + f + '"'); else if (typeof v[f] !== 'string') why.push(where + '.' + f + ': not a string'); else strs.push(v[f]); });
  } else { why.push(where + ': not a string'); return; }
  for (const s of strs) {
    if (!s.trim()) why.push(where + ': empty');
    if (s.length > limit) why.push(where + ': over ' + limit + ' characters (' + s.length + ')');
    // a tag's edges: "< 1 KB" is words, "<b>" or "<img onerror>" is markup
    if (/<[a-zA-Z\/!?]|[a-zA-Z"'\/]>/.test(s)) why.push(where + ': markup (a tag)');
    if (ENTITY.test(s)) why.push(where + ': an HTML entity');
    let m; PLACE.lastIndex = 0;
    while ((m = PLACE.exec(s))) if (!/^[a-z]+$/.test(m[1])) why.push(where + ': placeholder {' + m[1] + '}');
    if (/[{}]/.test(s.replace(/\{[a-z]+\}/g, ''))) why.push(where + ': a stray brace');
  }
}

function lintWords(f, why) {
  for (const [k, e] of Object.entries(f.data)) {
    if (!KEY.test(k)) { why.push(f.id + ': key "' + k + '" is not a words key'); continue; }
    if (!e || typeof e !== 'object' || Array.isArray(e)) { why.push(f.id + ' ' + k + ': an entry is an object'); continue; }
    // a label or a sentence has text; a note drawn only as a row's hover may be a hint alone
    if (!('text' in e) && !('hint' in e)) why.push(f.id + ' ' + k + ': no text');
    for (const field of Object.keys(e)) {
      if (!ENTRY_FIELDS.includes(field)) { why.push(f.id + ' ' + k + ': unknown field "' + field + '"'); continue; }
      value(f.id + ' ' + k + '.' + field, e[field], LIMIT[field], why);
    }
  }
}

function lintDepth(f, why) {
  const seen = {};
  for (const [pane, groups] of Object.entries(f.data)) {
    if (!/^[a-z0-9-]+$/.test(pane)) why.push(f.id + ': pane "' + pane + '"');
    if (!groups || typeof groups !== 'object' || Array.isArray(groups)) { why.push(f.id + ' ' + pane + ': not an object'); continue; }
    for (const [tag, keys] of Object.entries(groups)) {
      if (tag !== 'look' && tag !== 'fine') { why.push(f.id + ' ' + pane + ': unknown depth "' + tag + '"'); continue; }
      if (!Array.isArray(keys) || keys.some((k) => typeof k !== 'string' || !KEY.test(k))) { why.push(f.id + ' ' + pane + '.' + tag + ': not a list of keys'); continue; }
      if (tag === 'look' && keys.length > 5) why.push(f.id + ' ' + pane + ': a look of ' + keys.length + ' (at most 5)');
      for (const k of keys) {
        const at = pane + ':' + k;
        if (seen[at]) why.push(f.id + ' ' + pane + ': "' + k + '" in two depths');
        seen[at] = tag;
      }
    }
  }
}

// templates: names and notes per preset key; the keys are checked against PRESETS by whoever
// knows the engine (presets: a set of keys, or null when no engine is known for the app)
function lintTemplates(f, why, presets) {
  const d = f.data;
  for (const k of Object.keys(d)) if (k !== 'recommend' && k !== 'names') why.push(f.id + ': unknown field "' + k + '"');
  if (d.recommend != null && typeof d.recommend !== 'string') why.push(f.id + ': recommend is a template key');
  if (d.recommend != null && presets && !presets.has(d.recommend)) why.push(f.id + ': recommend "' + d.recommend + '" is not a preset');
  if (!d.names || typeof d.names !== 'object' || Array.isArray(d.names)) { why.push(f.id + ': no names'); return; }
  for (const [k, e] of Object.entries(d.names)) {
    if (presets && !presets.has(k)) why.push(f.id + ': template "' + k + '" is not a preset');
    if (!e || typeof e !== 'object') { why.push(f.id + ' ' + k + ': not an object'); continue; }
    for (const field of Object.keys(e)) {
      if (!['name', 'note', 'untitled'].includes(field)) { why.push(f.id + ' ' + k + ': unknown field "' + field + '"'); continue; }
      value(f.id + ' ' + k + '.' + field, e[field], field === 'note' ? 300 : 48, why);
    }
    if (!('name' in e)) why.push(f.id + ' ' + k + ': no name');
  }
}

// the clock's presets, read from its engine without running it in a page
function presetsOf(app) {
  if (app !== 'clock') return null;
  if (presetsOf.cache) return presetsOf.cache;
  // the engine runs in the clock suites' stand-in page (canvas and image stubs)
  const E = require(path.join(ROOT, 'apps', 'clock', 'editor', '_selftest', 'headless-stub.js')).E;
  if (!E || !E.PRESETS) throw new Error('the clock engine has no PRESETS');
  return (presetsOf.cache = new Set(Object.keys(E.PRESETS)));
}

// a set of files: each alone, then together (one file per id, en for every kind, no key a
// translation has that en lacks). Answers the reasons, [] when the set is clean.
function lintSet(files) {
  const why = [], parsed = [];
  for (const file of files) {
    const rel = path.relative(ROOT, file);
    try { parsed.push(Object.assign(parse(file), { file: rel })); } catch (e) { why.push(rel + ': ' + e.message); }
  }
  const byId = {};
  for (const f of parsed) {
    if (byId[f.id]) why.push(f.id + ': claimed by two files (' + byId[f.id].file + ', ' + f.file + ')');
    byId[f.id] = f;
    if (f.kind === 'words') lintWords(f, why);
    else if (f.kind === 'depth') lintDepth(f, why);
    else lintTemplates(f, why, presetsOf(f.app));
  }
  for (const f of parsed) {
    if (!f.locale || f.locale === 'en') continue;
    const en = byId[f.kind + ':' + f.app + '@en'];
    if (!en) { why.push(f.id + ': no en file for ' + f.kind + ':' + f.app); continue; }
    const enKeys = new Set(Object.keys(f.kind === 'templates' ? en.data.names || {} : en.data));
    for (const k of Object.keys(f.kind === 'templates' ? f.data.names || {} : f.data)) if (!enKeys.has(k)) why.push(f.id + ': key "' + k + '" that en lacks');
    const gaps = [...enKeys].filter((k) => !(k in (f.kind === 'templates' ? f.data.names || {} : f.data)));
    if (gaps.length) console.log('note ' + f.id + ': ' + gaps.length + ' key(s) fall back to en');
  }
  return { why, parsed };
}

module.exports = { parse, lintSet, treeFiles, ROOT };

if (require.main === module) {
  const args = process.argv.slice(2);
  let bad = 0;
  const files = args.length ? args.map((a) => path.resolve(a)) : treeFiles();
  const r = lintSet(files);
  r.why.forEach((w) => console.log('FAIL ' + w));
  if (r.why.length) bad++;
  else console.log('PASS ' + files.length + ' data file(s): ' + r.parsed.map((f) => f.id).join(', '));
  if (!args.length) {
    // each hostile fixture fails, and for the reason it names
    const fx = fs.existsSync(FIXTURES) ? fs.readdirSync(FIXTURES).filter((n) => /\.js$/.test(n)).sort() : [];
    if (!fx.length) { console.log('FAIL no fixtures in ' + path.relative(ROOT, FIXTURES)); bad++; }
    for (const n of fx) {
      const p = path.join(FIXTURES, n), first = fs.readFileSync(p, 'utf8').split('\n')[0];
      const m = /^\/\/ expect: (.+)$/.exec(first);
      if (!m) { console.log('FAIL fixture ' + n + ' names no expected reason'); bad++; continue; }
      // a fixture that needs a partner (a translation, a second claimant) names it: `// with: <file>`
      const withs = fs.readFileSync(p, 'utf8').split('\n').map((l) => /^\/\/ with: (.+)$/.exec(l)).filter(Boolean).map((w) => path.join(FIXTURES, 'partners', w[1]));
      const fr = lintSet([p].concat(withs));
      const hit = fr.why.some((w) => w.includes(m[1]));
      if (!hit) { console.log('FAIL fixture ' + n + ' did not fail with "' + m[1] + '"' + (fr.why.length ? ' (it said: ' + fr.why.join(' | ') + ')' : ' (it passed)')); bad++; }
      else if (process.env.VERBOSE) console.log('PASS fixture ' + n + ': ' + m[1]);
    }
    if (fx.length && !bad) console.log('PASS ' + fx.length + ' hostile fixture(s) each refused for its reason');
  }
  process.exit(bad ? 1 : 0);
}
