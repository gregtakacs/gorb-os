#!/usr/bin/env node
// The words' literal lint (clock-bench-phase1-design §4.2, the owner's standing ruling: every
// user-facing string lives in a words file). The words files hold the sentences; this lint holds
// the code to them: every string literal or template in the files below that reads as words a
// person sees (a sentence, a label, a title) and is not in a context that is code (a key, a
// selector, a style, a URL, a log line, a refusal's English message beside its code) fails,
// unless words-literals-held.json names it, word for word, with the reason it stays in the code.
// A held entry the file no longer has fails too, so the list never outlives its text.
// The pages' static HTML is held the same way: an element's text needs data-w, an attribute
// people read (title, placeholder, aria-label, alt) its data-w-<attribute>.
// The orb's own two pages (main/net/settings.html, setup.html: words-all) have no runtime lookup:
// their markup says {{key}} and their scripts W("key"), filled in by the build (tools/
// orb_page_words.py). Their scripts are read like the files above, and stricter: a literal handed
// to a call that shows text (say, saving, el's text, confirm, an Error, .textContent = …) is words
// whatever its shape ("saved" reads as words there), and every W("orb.…", {vars}) must pass exactly
// the {placeholders} its entry has (n too for a plural). Their markup's texts and read attributes
// (title, placeholder, aria-label, alt, value) must be {{key}}s.
//
// Where the line is drawn, and why (named, not guessed):
//   - a refusal's English message (refusal / clockRefusal / OrbStudio.refusal's third argument)
//     is the text callers that print a message read; its code is the words (P1-2b);
//   - console.* and the engines' own tables (watch-engine.js, sound-engine.js, dial-renderer.js:
//     their user-facing names are words through the clock's families, P1-4) are not scanned;
//   - a single all-capitals token (ALL, LONELY, GET, R8) is a protocol word or a typed
//     confirmation, never prose.
//
//   node words-literals.js            the files, then the self-check
//   node words-literals.js --list     every literal it would hold the files to, held or not
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..', '..', '..', '..');
const B = require(path.join(__dirname, '..', 'vendor', 'babel.min.js'));
const HELD_FILE = path.join(__dirname, 'words-literals-held.json');

// the code that draws words: the clock editor, the news editor, the flights editor, the kit,
// Orb Manager's page
const FILES = [
  'apps/clock/editor/clock-host.js', 'apps/clock/editor/clock-logic.js', 'apps/clock/editor/stack.js',
  'apps/news/editor/news-editor.js', 'apps/news/editor/news-bake.js', 'apps/news/editor/news-layout.js',
  'apps/flights/editor/flights-editor.js', 'apps/flights/editor/flights-bake.js', 'apps/flights/editor/flights-map.js',
  'tools/orb-manager/web/runtime/host@1/host.js', 'tools/orb-manager/web/runtime/studio@1/studio.js',
  'tools/orb-manager/web/runtime/theme@1/session.js', 'tools/orb-manager/web/runtime/theme@1/send.js',
  'tools/orb-manager/web/runtime/theme@1/preview.js', 'tools/orb-manager/web/runtime/theme@1/measure.js',
  'tools/orb-manager/web/runtime/ui@1/theme.js', 'tools/orb-manager/web/runtime/ui@1/words.js',
  'tools/orb-manager/web/app.js', 'tools/orb-manager/web/tabs.js',
];
const PAGES = ['tools/orb-manager/web/index.html', 'tools/orb-manager/web/runtime/host@1/page.html'];
const ORB_PAGES = ['main/net/settings.html', 'main/net/setup.html'];
const ORB_WORDS = 'main/net/words.en.json';
// the calls on the orb's pages that put their argument in front of a person: callee -> argument
const ORB_SINKS = {
  'main/net/settings.html': { say: 1, saving: 2, el: 2, confirm: 0, alert: 0, 'window.alert': 0, Error: 0 },
  'main/net/setup.html': { say: 0, sdwSay: 0, tiptxt: 0, ack: 0, Error: 0 },
};

// ---- what reads as words
const LETTERS = /\p{L}{2,}/u;
function prose(s) {
  const t = s.replace(/\{\}/g, ' ').trim();
  if (!LETTERS.test(t)) return false;
  if (/^[A-Z0-9_]+$/.test(t)) return false;                                   // ALL, GET, R8
  if (/^[\w$.:\/#@?=&%+|-]+$/.test(t) && !/^\p{Lu}\p{Ll}+$/u.test(t)) return false;   // a key, a path, a name
  if (/^</.test(t) && !/\p{L}{2,}/u.test(t.replace(/<[^>]*>?/g, ''))) return false;         // markup with no words in it
  if (t.split(/\s+/).every((w) => /^(-?[\d.]+(px|em|rem|%|s|ms|fr|deg|vh|vw)?|auto|none|inherit|solid|dashed)$/.test(w))) return false;   // a css value
  if (/^[\w-]+\/[\w.+-]+(;.*)?$/.test(t)) return false;                       // a mime type
  if (/^(\.|#|\[|@|:|\*|https?:|data:|blob:|javascript:)/.test(t) && !/\s\p{Ll}{2,}\s\p{Ll}{2,}/u.test(t)) return false;   // a selector, a URL
  if (/[;{]/.test(t) && /[\w-]+\s*:\s*[^;]+;?/.test(t) && !/\s\p{Ll}{3,}\s\p{Ll}{3,}\s/u.test(t.replace(/[\w-]+\s*:\s*[^;]+;?/g, ''))) return false;   // css
  if (/^[\w-]+\s*:\s*[^\s;]+;?$/.test(t)) return false;                       // one css declaration
  if (/^(repeating-)?(linear|radial|conic)-gradient\(/.test(t)) return false;  // a css gradient
  if (/^(italic |bold |normal )?\d{3}?\s*[\d.]+px/.test(t) || /^\d+px /.test(t)) return false;   // a canvas font
  if (/^[\w-]+(\s+[\w-]+)*$/.test(t) && /^[a-z]/.test(t) && /(^|\s)[a-z]+-/.test(t) && !/\s[a-z]{3,}\s[a-z]{3,}\s/.test(t.replace(/\S*-\S*/g, ''))) return false;   // class lists
  if (/^\p{Lu}\p{Ll}+$/u.test(t)) return true;                                  // a capitalised word: a label
  return /\s/.test(t) || /[.!?…:]$/.test(t);
}

// ---- contexts that are code
const calleeName = (c) => (!c ? '' : c.type === 'Identifier' ? c.name : c.type === 'MemberExpression' && !c.computed ? calleeName(c.object) + '.' + (c.property.name || '') : c.type === 'CallExpression' ? calleeName(c.callee) + '()' : '');
const CODE_CALLS = /(^|\.)(require|getElementById|querySelector|querySelectorAll|closest|matches|addEventListener|removeEventListener|getItem|setItem|removeItem|indexOf|lastIndexOf|test|split|replace|replaceAll|startsWith|endsWith|includes|match|join|padStart|padEnd|encodeURIComponent|parse|stringify|setAttribute|getAttribute|removeAttribute|hasAttribute|createElement|createElementNS|setProperty|getPropertyValue|fetch|hubFetch|digest|getContext|matchMedia|RegExp|Symbol|define|dispatchEvent|CustomEvent|Event|toggle|contains|add|remove|has|get|delete|W|CW|SW|has|keyOf|family|label|hint|rich|insertAdjacentHTML|measureText|font|load|check)$/;
const REFUSALS = /(^|\.)(refusal|clockRefusal)$/;
const CODE_KEYS = new Set(['className', 'class', 'cls', 'key', 'type', 'accept', 'kind', 'id', 'href', 'src', 'format', 'mode', 'slug', 'method', 'rel', 'target', 'role', 'state', 'side', 'icon', 'color', 'background', 'border', 'font', 'fontFamily', 'width', 'height', 'cursor', 'display', 'transform', 'transition', 'contentType', 'Content-Type', 'credentials', 'cache', 'path', 'code', 'k', 'v', 'slot', 'mime', 'cmd', 'name_', 'ref', 'step', 'tag', 'theme', 'app', 'url', 'origin', 'via', 'selector']);
function codeContext(n, parent, up) {
  if (!parent) return 'top';
  const t = parent.type;
  if ((t === 'ObjectProperty' || t === 'Property' || t === 'ObjectMethod' || t === 'ClassMethod') && parent.key === n) return 'key';
  if ((t === 'ObjectProperty' || t === 'Property') && parent.value === n) {
    const k = parent.key.type === 'Identifier' ? parent.key.name : parent.key.value;
    const outer = up && up[0] && up[0].type === 'ObjectExpression' && up[1] && (up[1].type === 'ObjectProperty' || up[1].type === 'Property') ? up[1] : null;
    if (outer && /^style$/.test(outer.key.type === 'Identifier' ? outer.key.name : String(outer.key.value))) return 'style';
    if (CODE_KEYS.has(k) || /^(style|on[A-Z]|data-|aria-hidden)/.test(String(k))) return 'prop ' + k;
  }
  if (t === 'BinaryExpression' && /^(===|!==|==|!=|in|instanceof|<|>|<=|>=)$/.test(parent.operator)) return 'compare';
  if (t === 'SwitchCase') return 'case';
  if (t === 'MemberExpression' && parent.property === n) return 'index';
  if (t === 'ExpressionStatement' || t === 'Directive' || t === 'DirectiveLiteral') return 'statement';
  if (t === 'ImportDeclaration') return 'import';
  if ((t === 'CallExpression' || t === 'NewExpression') && parent.arguments.includes(n)) {
    const c = calleeName(parent.callee), i = parent.arguments.indexOf(n);
    if (/^console\./.test(c) || /(^|\.)(log|warn|debug|trace)$/.test(c)) return 'console';
    if (REFUSALS.test(c) && i >= 2) return 'refusal message';
    if (/(^|\.)(h|createElement)$/.test(c) && i === 0) return 'tag';
    // an attribute people read is words: setAttribute('title' | 'aria-label' | …, words)
    if (/(^|\.)setAttribute$/.test(c) && i === 1 && parent.arguments[0] && /^(title|aria-label|aria-description|aria-valuetext|placeholder|alt)$/.test(textOf(parent.arguments[0]) || '')) return null;
    if (CODE_CALLS.test(c)) return 'call ' + c;
  }
  if (t === 'AssignmentExpression' && parent.right === n && parent.left.type === 'MemberExpression' && !parent.left.computed &&
    /^(className|id|href|src|type|cssText|font|fillStyle|strokeStyle|textAlign|textBaseline|globalCompositeOperation|value_|display|cursor|transform|transition|background)$/.test(parent.left.property.name)) return 'assign ' + parent.left.property.name;
  if (t === 'AssignmentExpression' && parent.right === n && parent.left.type === 'MemberExpression' && parent.left.object && parent.left.object.type === 'MemberExpression' && !parent.left.object.computed && parent.left.object.property.name === 'style') return 'style';
  return null;
}

// a template's text, each ${…} as {}
const textOf = (n) => (n.type === 'StringLiteral' || (n.type === 'Literal' && typeof n.value === 'string')) ? n.value
  : n.type === 'TemplateLiteral' ? n.quasis.map((q) => q.value.cooked == null ? q.value.raw : q.value.cooked).join('{}') : null;

// the expression a literal is part of: up through +, ?:, ||, && and the parts of a template, so
// a sentence built by concatenation is judged where the whole of it goes
const JOINS = new Set(['BinaryExpression', 'LogicalExpression', 'ConditionalExpression', 'TemplateLiteral', 'ParenthesizedExpression']);
function climb(chain) {
  let i = chain.length - 1;
  while (i > 0) {
    const n = chain[i], p = chain[i - 1];
    if (!JOINS.has(p.type)) break;
    if (p.type === 'BinaryExpression' && p.operator !== '+') break;
    if (p.type === 'ConditionalExpression' && p.test === n) break;
    i--;
  }
  return { node: chain[i], parent: chain[i - 1] || null, up: [chain[i - 2], chain[i - 3]] };
}

// a literal on an orb page that a call shows to a person: an argument of one of the page's sinks
// (or a cell of the seg() choices it draws), or a .textContent / .placeholder / .title assigned
function sunk(c, sinks) {
  const p = c.parent;
  if (!p) return false;
  if ((p.type === 'CallExpression' || p.type === 'NewExpression') && p.arguments.includes(c.node)) {
    const name = calleeName(p.callee), i = p.arguments.indexOf(c.node);
    return Object.prototype.hasOwnProperty.call(sinks, name) && sinks[name] === i;
  }
  if (p.type === 'ArrayExpression' && c.up[0] && c.up[0].type === 'CallExpression' && calleeName(c.up[0].callee) === 'seg' && c.up[0].arguments[0] === p) return true;
  return p.type === 'AssignmentExpression' && p.right === c.node && p.left.type === 'MemberExpression' && !p.left.computed &&
    /^(textContent|placeholder|title)$/.test(p.left.property.name);
}
// the orb pages' own code calls: el's tag and class, $'s id, W's key
function orbCode(c) {
  const p = c.parent;
  if (!p || p.type !== 'CallExpression' || !p.arguments.includes(c.node)) return false;
  const name = calleeName(p.callee), i = p.arguments.indexOf(c.node);
  return (name === 'el' && i < 2) || (name === '$' && i === 0) || (name === 'W' && i === 0);
}

// every literal of one source that reads as words, outside the contexts that are code
function literals(src, file, orb) {
  const ast = B.packages.parser.parse(src, { sourceType: 'script', allowReturnOutsideFunction: true, plugins: ['jsx'] });
  const sinks = orb ? orb.sinks : null;
  const out = [], chain = [];
  const SKIP = new Set(['loc', 'start', 'end', 'leadingComments', 'trailingComments', 'innerComments', 'extra', 'range']);
  (function walk(n) {
    if (!n || typeof n.type !== 'string') return;
    chain.push(n);
    const t = n.type === 'TemplateLiteral' ? n.quasis.map((q) => (q.value.cooked == null ? q.value.raw : q.value.cooked)).join('{}') : textOf(n);
    const p = chain[chain.length - 2];
    // p + 'Art': a field's name built from its prefix (camelCase), not a word
    const built = p && p.type === 'BinaryExpression' && p.operator === '+' && p.right === n && p.left.type === 'Identifier' && /^[A-Z][A-Za-z]*$/.test(t || '');
    if (t != null && n.type !== 'TemplateLiteral' && !built && (prose(t) || (sinks && LETTERS.test(t)))) {
      const c = climb(chain);
      const shown = sinks && LETTERS.test(t) && sunk(c, sinks);
      const ctx = orb && orbCode(c) ? 'orb code' : codeContext(c.node, c.parent, c.up);
      if (shown || (prose(t) && !ctx)) out.push({ file, line: n.loc.start.line + (orb ? orb.line - 1 : 0), text: t });
    }
    if (orb && n.type === 'CallExpression' && n.callee.type === 'Identifier' && n.callee.name === 'W') orb.calls.push({ n, line: n.loc.start.line + orb.line - 1 });
    if (n.type === 'TemplateLiteral' && n.quasis.some((q) => prose(q.value.cooked || ''))) {
      const c = climb(chain);
      if (!codeContext(c.node, c.parent, c.up)) n.quasis.forEach((q) => { if (prose(q.value.cooked || '')) out.push({ file, line: q.loc.start.line, text: q.value.cooked }); });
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

// a page's static words: text with no data-w, a read attribute with no data-w-<attribute>
function pageLiterals(src, file) {
  const out = [];
  const lineAt = (i) => src.slice(0, i).split('\n').length;
  const body = src.replace(/<(script|style)\b[\s\S]*?<\/\1>/gi, (m) => m.replace(/[^\n]/g, ' ')).replace(/<!--[\s\S]*?-->/g, (m) => m.replace(/[^\n]/g, ' '));
  const re = /<([a-zA-Z][\w-]*)([^>]*)>([^<]*)/g;
  let m;
  while ((m = re.exec(body))) {
    const [, tag, attrs, text] = m;
    const t = text.replace(/&[a-z]+;|&#\d+;/g, ' ').replace(/\s+/g, ' ').trim();
    if (t && /\p{L}{2,}/u.test(t) && !/\bdata-w(-slot)?=/.test(attrs) && !/^(title)$/i.test(tag) && !/\{\{|\$\{/.test(t)) out.push({ file, line: lineAt(m.index), text: t });
    const ar = /\s(title|placeholder|aria-label|alt)="([^"]*)"/g;
    let a;
    while ((a = ar.exec(attrs))) {
      if (/\p{L}{2,}/u.test(a[2]) && !new RegExp('\\sdata-w-' + a[1] + '=').test(attrs)) out.push({ file, line: lineAt(m.index), text: a[1] + '=' + a[2] });
    }
  }
  return out;
}

// one orb page: its scripts' literals (with the sinks' rule), its markup's words that are not
// {{key}}s, and every W call's vars against its entry's placeholders
const KEYREF = /\{\{orb\.[a-z0-9._-]+\}\}/g;
function orbPageLiterals(src, file, words) {
  const out = [], calls = [];
  const lineAt = (i) => src.slice(0, i).split('\n').length;
  const blank = (m) => m.replace(/[^\n]/g, ' ');
  const text = src.replace(/\{\{#[\s\S]*?\}\}/g, blank);
  const sc = /(<script\b[^>]*>)([\s\S]*?)<\/script>/gi;
  let m;
  while ((m = sc.exec(text))) {
    const at = m.index + m[1].length;
    out.push(...literals(m[2], file, { sinks: ORB_SINKS[file] || {}, line: lineAt(at), calls }));
  }
  const body = text.replace(/<(script|style)\b[\s\S]*?<\/\1>/gi, blank).replace(/<!--[\s\S]*?-->/g, blank);
  const tag = /<([a-zA-Z][\w-]*)((?:\s+[^\s=>]+(?:=(?:"[^"]*"|'[^']*'|[^\s>]+))?)*)\s*\/?>([^<]*)/g;
  while ((m = tag.exec(body))) {
    const t = m[3].replace(KEYREF, ' ').replace(/&[a-z]+;|&#\d+;/g, ' ').replace(/\s+/g, ' ').trim();
    if (/\p{L}{2,}/u.test(t)) out.push({ file, line: lineAt(m.index), text: t });
    const ar = /\s(title|placeholder|aria-label|alt|value)=(?:"([^"]*)"|'([^']*)'|([^\s>]+))/g;
    let a;
    while ((a = ar.exec(m[2]))) {
      const v = (a[2] != null ? a[2] : a[3] != null ? a[3] : a[4]).replace(KEYREF, ' ');
      if (/\p{L}{2,}/u.test(v)) out.push({ file, line: lineAt(m.index), text: a[1] + '=' + v.trim() });
    }
  }
  const why = [];
  for (const { n, line } of calls) {
    if (!n.arguments[0] || n.arguments[0].type !== 'StringLiteral') continue;   // a sentence already said (orbSaid's table)
    const key = n.arguments[0].value;
    if (!/^orb\./.test(key)) { why.push(file + ':' + line + ': W("' + key + '") names no key of the orb\'s words'); continue; }
    const e = words[key];
    if (!e) { why.push(file + ':' + line + ': W("' + key + '") has no entry in ' + ORB_WORDS); continue; }
    const forms = typeof e.text === 'string' ? [e.text] : [e.text.one, e.text.other];
    const want = new Set(forms.flatMap((f) => [...String(f).matchAll(/\{([a-z]+)\}/g)].map((x) => x[1])));
    if (typeof e.text !== 'string') want.add('n');
    const v = n.arguments[1];
    if (v && v.type !== 'ObjectExpression') continue;                 // a vars object built elsewhere
    const got = new Set(v ? v.properties.map((p) => (p.key.type === 'Identifier' ? p.key.name : p.key.value)) : []);
    const miss = [...want].filter((x) => !got.has(x)), extra = [...got].filter((x) => !want.has(x));
    if (miss.length || extra.length) why.push(file + ':' + line + ': W("' + key + '") ' + (miss.length ? 'leaves {' + miss.join('}, {') + '} unfilled' : '') + (miss.length && extra.length ? ' and ' : '') + (extra.length ? 'passes ' + extra.join(', ') + ', which its words never say' : ''));
  }
  return { found: out, why };
}

// the files against the held list: answers the reasons, [] when clean
function lint(found, held, files) {
  const why = [];
  const seen = {};
  for (const f of found) {
    const h = held[f.file] || {};
    if (Object.prototype.hasOwnProperty.call(h, f.text)) { seen[f.file + '\u0000' + f.text] = 1; continue; }
    why.push(f.file + ':' + f.line + ': words outside the words files: ' + JSON.stringify(f.text.slice(0, 160)));
  }
  for (const file of files) {
    for (const [text, reason] of Object.entries(held[file] || {})) {
      if (!reason || typeof reason !== 'string' || !reason.trim()) why.push(file + ': the held text ' + JSON.stringify(text.slice(0, 80)) + ' names no reason');
      if (!seen[file + '\u0000' + text]) why.push(file + ': the held text ' + JSON.stringify(text.slice(0, 80)) + ' is no longer in the file');
    }
  }
  for (const file of Object.keys(held)) if (!files.includes(file)) why.push('words-literals-held.json names ' + file + ', which this lint does not read');
  return why;
}

// the lint must refuse what it is for: a hostile source, and a held entry gone stale
function selfCheck() {
  const why = [];
  const hostile = [
    ["el.textContent = 'Saved to the library';", 1],
    ["say('Could not undo: ' + why);", 1],
    ["return h('button', { title: 'Switch between light and dark' }, 'Dark mode');", 2],
    ['btn.textContent = `${n} steps waiting`;', 1],
    ["x.hint = W('studio.value', { value: ok ? 'Nothing has reached the orb yet' : 'The orb is storing it' });", 2],
    ["const L = { restore: 'Restore', notNow: 'Not now' };", 2],
    ["btn.setAttribute('aria-label', (show ? 'Hide' : 'Show') + ' the passphrase');", 3],
  ];
  const clean = [
    "el.textContent = W('session.journal.saved'); q.querySelector('#a .b'); h('div', { className: 'st-x on' });",
    "throw refusal('studio.not-a-sound', {}, 'That file is not a sound this browser can read: ' + must + ' at most');",
    "d[p + 'Art'] = 1; var k = 'wheel:' + id + '|design:' + x; var ks = [p + 'Fit', p + 'Zoom'];",
    "console.warn('the frame went away and nothing else'); if (x === 'Not now') f();",
    "el.setAttribute('data-k', 'a b'); el.setAttribute('class', 'tab sub');",
    "el.style.cssText = 'width:100%;margin:0'; c.font = '600 40px \"IBM Plex Sans\"'; t.textContent = ' · ';",
  ];
  hostile.forEach(([src, n]) => {
    const got = literals(src, 'hostile.js').length;
    if (got !== n) why.push('self-check: ' + JSON.stringify(src) + ' should find ' + n + ' literal(s), found ' + got);
  });
  clean.forEach((src) => {
    const got = literals(src, 'clean.js');
    if (got.length) why.push('self-check: ' + JSON.stringify(src) + ' should find nothing, found ' + JSON.stringify(got.map((g) => g.text)));
  });
  const page = pageLiterals('<p>Plain words</p><p data-w="k.a">Kept</p><button title="Tip">x</button><button data-w-title="k.b" title="Tip">x</button>', 'p.html');
  if (page.length !== 2) why.push('self-check: the page lint should find 2 (a text, a title), found ' + JSON.stringify(page.map((g) => g.text)));
  const orbSrc = '<title>{{orb.settings.t}}</title><p>Plain words</p><p>{{orb.settings.t}} <b>x</b></p><input placeholder="Type here" aria-label="{{orb.settings.t}}">' +
    '<script>say(m, "saved"); say(m, W("orb.settings.t")); el("div", "row sub", "Nothing here"); el("div", "row sub"); x.textContent = cond ? "on" : W("orb.settings.t");' +
    ' W("orb.settings.f", { name: a }); W("orb.settings.f"); W("orb.settings.f", { name: a, why: b }); W("orb.settings.p", { n: 2 }); W("orb.settings.p", { m: 2 }); W("orb.settings.gone");</script>';
  const orbWords = { 'orb.settings.t': { text: 'Title' }, 'orb.settings.f': { text: 'Hello {name}' }, 'orb.settings.p': { text: { one: '{n} day', other: '{n} days' } } };
  const orbHit = orbPageLiterals(orbSrc, 'main/net/settings.html', orbWords);
  const orbWant = ['saved', 'Nothing here', 'on', 'Plain words', 'placeholder=Type here'];
  if (JSON.stringify(orbHit.found.map((g) => g.text)) !== JSON.stringify(orbWant)) why.push('self-check: the orb page lint should find ' + JSON.stringify(orbWant) + ', found ' + JSON.stringify(orbHit.found.map((g) => g.text)));
  const varsWhy = orbHit.why.map((w) => w.replace(/^[^:]+:\d+: /, ''));
  const varsWant = ['W("orb.settings.f") leaves {name} unfilled', 'W("orb.settings.f") passes why, which its words never say', 'W("orb.settings.p") leaves {n} unfilled and passes m, which its words never say', 'W("orb.settings.gone") has no entry in main/net/words.en.json'];
  if (JSON.stringify(varsWhy) !== JSON.stringify(varsWant)) why.push('self-check: the W vars check should say ' + JSON.stringify(varsWant) + ', said ' + JSON.stringify(varsWhy));
  const stale = lint([], { 'a.js': { 'Gone words': 'a reason' } }, ['a.js']);
  if (!stale.some((s) => /no longer in the file/.test(s))) why.push('self-check: a stale held entry was not refused');
  const bare = lint([{ file: 'a.js', line: 1, text: 'Kept words' }], { 'a.js': { 'Kept words': '' } }, ['a.js']);
  if (!bare.some((s) => /names no reason/.test(s))) why.push('self-check: a held entry with no reason was not refused');
  return why;
}

if (require.main === module) {
  const held = JSON.parse(fs.readFileSync(HELD_FILE, 'utf8'));
  const found = [];
  for (const f of FILES) found.push(...literals(fs.readFileSync(path.join(ROOT, f), 'utf8'), f));
  for (const f of PAGES) found.push(...pageLiterals(fs.readFileSync(path.join(ROOT, f), 'utf8'), f));
  const orbWords = JSON.parse(fs.readFileSync(path.join(ROOT, ORB_WORDS), 'utf8'));
  const orbWhy = [];
  for (const f of ORB_PAGES) {
    const r = orbPageLiterals(fs.readFileSync(path.join(ROOT, f), 'utf8'), f, orbWords);
    found.push(...r.found);
    orbWhy.push(...r.why);
  }
  if (process.argv.includes('--list')) {
    found.forEach((f) => console.log(f.file + ':' + f.line + '\t' + ((held[f.file] || {})[f.text] ? 'held\t' : 'NEW\t') + JSON.stringify(f.text)));
    process.exit(0);
  }
  const why = lint(found, held, FILES.concat(PAGES, ORB_PAGES)).concat(orbWhy, selfCheck());
  if (why.length) {
    why.forEach((w) => console.log('FAIL ' + w));
    console.log('FAIL the words literal lint: ' + why.length + ' problem(s)');
    process.exit(1);
  }
  const n = Object.values(held).reduce((a, h) => a + Object.keys(h).length, 0);
  console.log('PASS words literals: ' + (FILES.length + PAGES.length + ORB_PAGES.length) + ' files, no words outside the words files but the ' + n + ' held by name; self-check refused every hostile case');
}

module.exports = { literals, pageLiterals, orbPageLiterals, lint, prose };
