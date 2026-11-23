#!/usr/bin/env node
// tokens-lint.js — the files Zion owns cannot break the look or a bake (Clock Bench phase 1, §4.5).
//
//   node tokens-lint.js [tokens.css ...]
//
// The tokens: ui@1/tokens.css (or each file named) is the one token set the hub's pages and every
// editor wear (§3.5). It must be data and nothing else, and both themes must be whole and legible:
//   - only a `:root{…}` block and a `:root[data-theme="dark"]{…}` block, in that order;
//   - only custom properties in them, no url(, @import, expression( or a stray selector;
//   - every kit token defined (directly, or through var() to a token that is) in both themes, and
//     every colour the light block sets set again in the dark block (else the light value shows in
//     dark);
//   - every colour token parses as a colour (#rgb[a], #rrggbb[aa], rgb()/rgba());
//   - text against its background at least 4.5:1 in both themes (fg/bg, mut/bg, fg/card, the
//     primary button's text on --prim, links, the status words), and 3:1 for what is not body
//     text (the quiet third ink, the focus ring, the warn hue on paper).
// Then it lints hostile copies of the same file (the §6 rows) and fails if any one passes, so a
// lint that stopped looking is caught too.
'use strict';
const fs = require('fs');
const path = require('path');

const RUNTIME = path.join(__dirname, '..');
const TOKENS = path.join(RUNTIME, 'ui@1', 'tokens.css');

// what studio.css, ui.css, the apps' modules and the hub's app.css read (§3.5), and what tokens.css adds
const KIT = ['--bg', '--fg', '--mut', '--dim', '--card', '--line', '--well', '--raise', '--hover', '--sel', '--acc', '--warn',
  '--danger', '--focus', '--prim', '--prim-fg', '--sans', '--mono', '--display', '--line-2', '--accent', '--accent-ink',
  '--stage', '--good', '--bad', '--good-bg', '--warn-bg', '--bad-bg', '--scrim', '--on-warn', '--r', '--r-pill', '--shadow'];
const NOT_COLOUR = new Set(['--sans', '--mono', '--display', '--r', '--r-pill', '--shadow']);
// [text, background, the least contrast]
const PAIRS = [['--fg', '--bg', 4.5], ['--mut', '--bg', 4.5], ['--fg', '--card', 4.5], ['--mut', '--card', 4.5], ['--prim-fg', '--prim', 4.5],
  ['--accent-ink', '--bg', 4.5], ['--danger', '--bg', 4.5], ['--acc', '--bg', 4.5], ['--fg', '--sel', 4.5], ['--danger', '--bad-bg', 4.5], ['--on-warn', '--warn', 4.5], ['--fg', '--well', 4.5],
  ['--dim', '--bg', 3], ['--focus', '--bg', 3], ['--warn', '--bg', 3], ['--warn', '--warn-bg', 3]];

function parseColour(v) {
  v = String(v).trim().toLowerCase();
  let m = /^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/.exec(v);
  if (m) {
    let h = m[1];
    if (h.length <= 4) h = h.split('').map((c) => c + c).join('');
    return { r: parseInt(h.slice(0, 2), 16), g: parseInt(h.slice(2, 4), 16), b: parseInt(h.slice(4, 6), 16), a: h.length === 8 ? parseInt(h.slice(6, 8), 16) / 255 : 1 };
  }
  m = /^rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,\s*(0|1|0?\.\d+|1\.0+))?\s*\)$/.exec(v);
  if (m && [m[1], m[2], m[3]].every((x) => +x <= 255)) return { r: +m[1], g: +m[2], b: +m[3], a: m[4] === undefined ? 1 : +m[4] };
  return null;
}
const lum = (c) => [c.r, c.g, c.b].map((x) => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); })
  .reduce((s, x, i) => s + x * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };

// lintTokens(text) -> { errors: [...], themes: {light: {...}, dark: {...}} }
function lintTokens(css) {
  const errors = [];
  const src = String(css).replace(/\/\*[\s\S]*?\*\//g, '');
  if (/url\s*\(|@import|expression\s*\(|javascript:|\\/i.test(src)) errors.push('a token file holds data only: no url(, @import, expression( or escape');
  const blocks = [];
  const re = /([^{}]*)\{([^{}]*)\}/g;
  let m, end = 0;
  while ((m = re.exec(src))) { blocks.push({ sel: m[1].trim().replace(/\s+/g, ' '), body: m[2] }); end = re.lastIndex; }
  if (src.slice(end).trim()) errors.push('text after the last block: ' + src.slice(end).trim().slice(0, 40));
  const sels = blocks.map((b) => b.sel);
  if (sels.length !== 2 || sels[0] !== ':root' || !/^:root\[data-theme=("dark"|'dark'|dark)\]$/.test(sels[1] || '')) {
    errors.push('exactly two blocks, :root then :root[data-theme="dark"]; found: ' + JSON.stringify(sels));
  }
  const decls = (b, name) => {
    const out = {};
    b.body.split(';').map((d) => d.trim()).filter(Boolean).forEach((d) => {
      const i = d.indexOf(':');
      const k = i > 0 ? d.slice(0, i).trim() : d;
      if (!/^--[a-z][a-z0-9-]*$/.test(k)) { errors.push(name + ': only custom properties, found "' + d.slice(0, 40) + '"'); return; }
      if (k in out) errors.push(name + ': ' + k + ' is set twice');
      out[k] = d.slice(i + 1).trim();
    });
    return out;
  };
  const light = blocks[0] ? decls(blocks[0], 'light') : {};
  const darkOwn = blocks[1] ? decls(blocks[1], 'dark') : {};
  const dark = Object.assign({}, light, darkOwn);
  const resolve = (set, k, seen) => {
    const v = set[k];
    if (v === undefined) return undefined;
    const r = /^var\(\s*(--[a-z0-9-]+)\s*\)$/.exec(v);
    if (!r) return v;
    if ((seen || []).includes(k)) return undefined;
    return resolve(set, r[1], (seen || []).concat(k));
  };
  for (const k of Object.keys(light)) {
    const v = light[k];
    if (/^var\(/.test(v) || NOT_COLOUR.has(k)) continue;
    if (parseColour(v) && !(k in darkOwn)) errors.push('dark: ' + k + ' is missing, so the light value would show in dark');
  }
  for (const [name, set] of [['light', light], ['dark', dark]]) {
    for (const k of KIT) {
      const v = resolve(set, k);
      if (v === undefined || v === '') { errors.push(name + ': kit token ' + k + ' is not defined'); continue; }
      if (!NOT_COLOUR.has(k) && !parseColour(v)) errors.push(name + ': ' + k + ' is not a colour: "' + v + '"');
      if ((k === '--r' || k === '--r-pill') && !/^\d+(\.\d+)?px$/.test(v)) errors.push(name + ': ' + k + ' is not a length in px: "' + v + '"');
    }
    for (const k of Object.keys(set)) {
      const v = resolve(set, k);
      if (v === undefined) { errors.push(name + ': ' + k + ' refers to a token that is not defined'); continue; }
      if (!NOT_COLOUR.has(k) && !/^--(sans|mono|display)/.test(k) && /^#|^rgb/i.test(v) && !parseColour(v)) errors.push(name + ': ' + k + ' is not a colour: "' + v + '"');
    }
    for (const [fg, bg, min] of PAIRS) {
      const a = parseColour(resolve(set, fg) || ''), b = parseColour(resolve(set, bg) || '');
      if (!a || !b) continue;   // already named above
      const c = contrast(a, b);
      if (c < min) errors.push(name + ': ' + fg + ' on ' + bg + ' is ' + c.toFixed(2) + ':1, below ' + min + ':1');
    }
  }
  return { errors, themes: { light, dark }, resolve };
}

function report(file, css) {
  const r = lintTokens(css);
  if (r.errors.length) { console.log('FAIL ' + file); r.errors.forEach((e) => console.log('  ' + e)); return false; }
  const pairs = ['light', 'dark'].map((t) => t + ' ' + PAIRS.map(([a, b]) => {
    const x = parseColour(r.resolve(r.themes[t], a)), y = parseColour(r.resolve(r.themes[t], b));
    return a.slice(2) + '/' + b.slice(2) + ' ' + contrast(x, y).toFixed(2);
  }).join(', ')).join('\n  ');
  console.log('PASS ' + path.relative(process.cwd(), file) + ' (' + Object.keys(r.themes.light).length + ' tokens)\n  ' + pairs);
  return true;
}

if (require.main === module) {
  const files = process.argv.slice(2).length ? process.argv.slice(2) : [TOKENS];
  let ok = true;
  for (const f of files) ok = report(f, fs.readFileSync(f, 'utf8')) && ok;
  // the §6 rows, against a copy of the shipped file: each must fail, naming what it broke
  const base = fs.readFileSync(TOKENS, 'utf8');
  const hostile = [
    ['an invalid colour', base.replace('--accent:#a65e3f', '--accent:#12345z'), /--accent is not a colour|--focus is not a colour/],
    ['a token missing from the dark block', base.replace(/(:root\[data-theme="dark"\]\{[\s\S]*?)--ink-2:#c4baa8;/, '$1'), /dark: --ink-2 is missing/],
    ['a pair below 4.5:1', base.replace('--ink-2:#5c5a57', '--ink-2:#b0aeab'), /--mut on --bg is [0-9.]+:1, below 4.5/],
    ['a selector', base + '\n.st-lr{display:none}', /exactly two blocks/],
    ['a url(', base.replace('--stage:#e9e8e6;', '--stage:url(https://example.com/x.png);'), /no url\(/],
    ['an @import', '@import "x.css";\n' + base, /@import/],
    ['a rule that is not a token', base.replace('--r:3px;', '--r:3px; display:none;'), /only custom properties/],
    ['the dark ink in the light block', base.replace('--ink:#2a2622', '--ink:#f2ede3'), /light: --fg on --bg/],
    ['a kit token gone', base.replace('--danger:var(--bad);', ''), /kit token --danger is not defined/],
    ['a loop of var()', base.replace('--bg:var(--paper);', '--bg:var(--bg);'), /--bg is not defined|refers to a token/],
  ];
  for (const [what, css, want] of hostile) {
    const e = lintTokens(css).errors;
    const caught = e.some((x) => want.test(x));
    console.log((caught ? 'PASS ' : 'FAIL ') + 'the lint refuses ' + what + (caught ? '' : ': ' + (e.join(' | ') || 'it passed')));
    ok = ok && caught;
  }
  console.log(ok ? 'tokens-lint: all green' : 'tokens-lint: FAIL');
  process.exit(ok ? 0 : 1);
}

module.exports = { lintTokens, parseColour, contrast, KIT };
