#!/usr/bin/env node
// One news theme baked by the editor's own news-bake.js under node, for the suites that run the
// app against a theme the shelf does not carry (tools/host_news_wasm_test.py: the masthead's own
// word, the summary's own labels). The design is Scope with the parts given as JSON merged over
// it; node has no canvas, so it may name only the faces and sizes the glyph sheets hold.
//
//   node bake_variant.js <out.orbtheme> '{"masthead": {"text": "The Daily Orb"}}'
'use strict';
const fs = require('fs');
const path = require('path');

const ED = path.dirname(__dirname), RT = path.resolve(ED, '..', '..', '..', 'tools', 'orb-manager', 'web', 'runtime');
global.window = global;
require(path.join(RT, 'ui@1', 'words.js'));
['news-words.en.js', 'news-art.js', 'news-layout.js', 'news-bake.js'].forEach((f) => require(path.join(ED, f)));
window.GorbBake = require(path.join(RT, 'baker@1', 'orbtheme-baker.js'));

const [out, over] = process.argv.slice(2);
if (!out) { console.log('usage: bake_variant.js <out.orbtheme> [<json parts>]'); process.exit(2); }
const B = window.NewsBake, d = B.preset('scope'), parts = over ? JSON.parse(over) : {};
for (const k of Object.keys(parts)) Object.assign(d[k], parts[k]);
const doc = new TextEncoder().encode(JSON.stringify({ format: 'wc-design', schema: B.SCHEMA, app: 'news', design: d }));
B.bake(d, { design: doc, bakedS: 0 }).then((r) => {
  fs.writeFileSync(out, Buffer.from(r.bytes));
  console.log('baked ' + out + ': ' + r.bytes.length + ' B, ' + r.rows + ' rows, the summary ' + (r.carried ? 'on its own labels' : 'on the headlines’'));
}, (e) => { console.log('refused: ' + (e && e.message || e)); process.exit(1); });
