#!/usr/bin/env node
// The orb's own pages' words snapshot (words-all, B25/B26): every text main/net/settings.html and
// main/net/setup.html could show before their words moved into main/net/words.en.json, held
// against the pages as the build makes them (tools/orb_page_words.py inline). The kit's and the
// clock's snapshots record what their suites draw; these pages have no such suite, so the list is
// read off the pages themselves: every markup text, every attribute a person reads, and every
// string literal of their scripts that has two letters in a row (code tokens included: one the
// code still uses is still there, so it costs nothing and misses nothing).
//
// A text written whole in the old page must be one of the built page's texts exactly; a piece of a
// sentence the old code assembled with + must sit inside one of them (the entry that says the whole
// sentence now, its {placeholders} where the code's values went). A text the move deliberately
// changed is named in the list's "fixed" with its new form and the reason, and checked as that; a
// literal the old code joined to another through a variable (a table's cells said as one line) is
// named in "joined" with the reason, and checked as a piece.
//
//   PY=python3 node orb-page-text.js --write <file>    capture (the pages before the move)
//   PY=python3 node orb-page-text.js --check <file>    build the pages and compare
'use strict';
const { spawnSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..', '..', '..', '..');
const B = require(path.join(__dirname, '..', 'vendor', 'babel.min.js'));
const PAGES = { settings: 'main/net/settings.html', setup: 'main/net/setup.html' };
const READ_ATTRS = /^(title|placeholder|aria-label|alt|value|content|label)$/i;
const LETTERS = /\p{L}{2,}/u;

const unescape = (s) => s.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, e) => {
  if (e[0] === '#') return String.fromCodePoint(e[1] === 'x' || e[1] === 'X' ? parseInt(e.slice(2), 16) : +e.slice(1));
  const named = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", hellip: '…', rsquo: '’', lsquo: '‘', ldquo: '“', rdquo: '”', nbsp: ' ', middot: '·', mdash: '—', ndash: '–' };
  return Object.prototype.hasOwnProperty.call(named, e.toLowerCase()) ? named[e.toLowerCase()] : m;
});

// the literals of one script: {text, whole}; whole unless the code joined it to more with +
function scriptTexts(src) {
  const ast = B.packages.parser.parse(src, { sourceType: 'script', allowReturnOutsideFunction: true });
  const out = [], chain = [];
  const SKIP = new Set(['loc', 'start', 'end', 'leadingComments', 'trailingComments', 'innerComments', 'extra', 'range']);
  (function walk(n) {
    if (!n || typeof n.type !== 'string') return;
    chain.push(n);
    const lit = n.type === 'StringLiteral' ? [n.value] : n.type === 'TemplateLiteral' ? n.quasis.map((q) => q.value.cooked || '') : [];
    for (const t of lit) {
      if (!LETTERS.test(t)) continue;
      let whole = n.type !== 'TemplateLiteral' || n.quasis.length === 1;
      for (let i = chain.length - 2; i >= 0 && whole; i--) {
        const p = chain[i];
        if (p.type === 'BinaryExpression' && p.operator === '+') whole = false;
        else if (!/^(ConditionalExpression|LogicalExpression|ParenthesizedExpression)$/.test(p.type)) break;
      }
      out.push({ text: t, whole });
    }
    for (const k of Object.keys(n)) {
      if (SKIP.has(k)) continue;
      const v = n[k];
      if (Array.isArray(v)) v.forEach(walk);
      else if (v && typeof v.type === 'string') walk(v);
    }
    chain.pop();
  })(ast.program);
  return out;
}

// every text of one page: its markup's texts and read attributes, its scripts' literals
function pageTexts(html) {
  const out = [];
  const scripts = [];
  const body = html.replace(/<script\b[^>]*>([\s\S]*?)<\/script>/gi, (m, s) => { scripts.push(s); return '<script></script>'; })
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, '<style></style>').replace(/<!--[\s\S]*?-->/g, '');
  const tag = /<([a-zA-Z][\w-]*)((?:\s+[^\s=>]+(?:=(?:"[^"]*"|'[^']*'|[^\s>]+))?)*)\s*\/?>([^<]*)/g;
  let m;
  while ((m = tag.exec(body))) {
    const t = unescape(m[3]).replace(/\s+/g, ' ').trim();
    if (LETTERS.test(t)) out.push({ text: t, whole: true });
    const ar = /\s([^\s=>]+)(?:=(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/g;
    let a;
    while ((a = ar.exec(m[2]))) {
      const v = unescape(a[2] != null ? a[2] : a[3] != null ? a[3] : a[4] || '');
      if (READ_ATTRS.test(a[1]) && LETTERS.test(v)) out.push({ text: v, whole: true });
    }
  }
  scripts.forEach((s) => out.push(...scriptTexts(s)));
  return out;
}

function built(name) {
  const py = process.env.PY || 'python3';
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'orbpage-'));
  const out = path.join(dir, name + '.html');
  const r = spawnSync(py, [path.join(ROOT, 'tools', 'orb_page_words.py'), 'inline', path.join(ROOT, PAGES[name]),
    path.join(ROOT, 'main', 'net', 'words.en.json'), out], { encoding: 'utf8' });
  if (r.status !== 0) { console.log('FAIL the ' + name + ' page does not build: ' + (r.stdout + r.stderr).trim()); process.exit(1); }
  const html = fs.readFileSync(out, 'utf8');
  fs.rmSync(dir, { recursive: true, force: true });
  return html;
}

// the list against one page's texts: what is lost
function lost(want, have) {
  const all = [...new Set(have.map((h) => h.text))];
  const set = new Set(all);
  return want.filter((w) => (w.whole ? !set.has(w.text) : !all.some((h) => h.includes(w.text))));
}

function selfCheck() {
  const why = [];
  const before = pageTexts('<p>Saved &amp; sent</p><input placeholder="Name it"><script>say("Pair " + who + " now"); var k = "OK";</script>');
  const want = ['Saved & sent', 'Name it', 'Pair ', ' now', 'OK'];
  if (JSON.stringify(before.map((b) => b.text)) !== JSON.stringify(want)) why.push('self-check: the capture read ' + JSON.stringify(before.map((b) => b.text)));
  const kept = pageTexts('<p>Saved &amp; sent</p><input placeholder="Name it"><script>say(W("Pair {who} now", {who: who})); var k = W("OK");</script>');
  if (lost(before, kept).length) why.push('self-check: a faithful move lost ' + JSON.stringify(lost(before, kept)));
  const broke = pageTexts('<p>Saved and sent</p><input placeholder="Name"><script>say(W("Pair {who} later", {who: who})); var k = W("Ok");</script>');
  if (lost(before, broke).length !== 4) why.push('self-check: a changed word went unseen (' + JSON.stringify(lost(before, broke)) + ')');
  return why;
}

const args = process.argv.slice(2);
const opt = (n) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : null; };
if (opt('--write')) {
  const pages = {};
  for (const name of Object.keys(PAGES)) {
    const seen = new Set();
    pages[name] = pageTexts(built(name)).filter((t) => { const k = t.whole + '\u0000' + t.text; if (seen.has(k)) return false; seen.add(k); return true; })
      .sort((a, b) => (a.text < b.text ? -1 : a.text > b.text ? 1 : a.whole - b.whole));
  }
  fs.writeFileSync(opt('--write'), JSON.stringify({ pages, fixed: [], joined: [] }, null, 0).replace(/\},\{/g, '},\n{') + '\n');
  console.log('wrote ' + Object.entries(pages).map(([n, l]) => n + ' ' + l.length).join(', ') + ' texts');
  process.exit(0);
}
if (opt('--check')) {
  const want = JSON.parse(fs.readFileSync(opt('--check'), 'utf8'));
  const why = selfCheck();
  let n = 0;
  for (const name of Object.keys(PAGES)) {
    const have = pageTexts(built(name));
    const fixed = (want.fixed || []).filter((f) => f.page === name);
    const joined = (want.joined || []).filter((f) => f.page === name);
    const list = want.pages[name].map((w) => {
      const f = fixed.find((x) => x.was === w.text);
      if (f) return { text: f.now, whole: w.whole };
      return joined.some((x) => x.text === w.text) ? { text: w.text, whole: false } : w;
    });
    joined.forEach((f) => { if (!want.pages[name].some((w) => w.text === f.text)) why.push(name + ': "joined" names ' + JSON.stringify(f.text) + ', which the list does not hold'); if (!f.why) why.push(name + ': the join of ' + JSON.stringify(f.text) + ' names no reason'); });
    fixed.forEach((f) => { if (!want.pages[name].some((w) => w.text === f.was)) why.push(name + ': "fixed" names ' + JSON.stringify(f.was) + ', which the list does not hold'); if (!f.why) why.push(name + ': the fix of ' + JSON.stringify(f.was) + ' names no reason'); });
    lost(list, have).forEach((w) => why.push(name + ': no longer shown' + (w.whole ? '' : ' (a piece of a sentence)') + ': ' + JSON.stringify(w.text)));
    n += list.length;
  }
  if (why.length) {
    why.slice(0, 60).forEach((w) => console.log('FAIL ' + w));
    console.log('FAIL the orb pages\' words snapshot: ' + why.length + ' problem(s)');
    process.exit(1);
  }
  console.log('PASS orb pages\' words: ' + n + ' texts the pages showed before the move, every one still shown (0 lost, ' + (want.fixed || []).length + ' fixed by name); self-check saw every changed word');
  process.exit(0);
}
console.error('usage: orb-page-text.js --write <file> | --check <file>');
process.exit(2);
