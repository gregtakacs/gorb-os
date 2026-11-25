#!/usr/bin/env node
// check_vendor_fonts.js — the repo's own font sheet covers what the two bakeable apps can draw
// with, and nothing under the clock's selftest reaches for a CDN (docs/specs/v192-ed-design.md
// §"The bake's fonts must be in the repo, not on a CDN", owner ruling 2026-11-20: "Just COPY THE
// FONTS into gorb-os, so they work in an offline bake").
//
//   node tools/check_vendor_fonts.js
//
// Why a check and not a comment: vendor/fonts.css is GENERATED (tools/vendor_app.py's sibling, the
// faces on disk are renamed hashes, and the sheet's own families are the only list a bake reads),
// so a family dropping out of it, or one url() pointing back at fonts.gstatic.com, is invisible
// until a headless bake quietly draws DejaVu and the shelf drifts. Four names, and the pages:
//
//   1. every family the engine's FONTS table or flights-bake.js's FACES can put on a dial has at
//      least one @font-face in the sheet;
//   2. every @font-face src is a relative path under fonts/ — no url() off the disk, no @import;
//   3. every src it names exists on disk;
//   4. no page under apps/clock/editor/_selftest/ links fonts.googleapis.com: the bake is served
//      from a flat staged folder (--network none for every app since v1.9.2-ed step 5) and the
//      sheet it must load is the staged copy of this one.
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const VENDOR = path.join(ROOT, 'tools', 'orb-manager', 'web', 'runtime', 'vendor');
const SHEET = path.join(VENDOR, 'fonts.css');
const fail = [];
const bad = (msg) => fail.push(msg);

// ---- the sheet ------------------------------------------------------------------------------
const css = fs.readFileSync(SHEET, 'utf8');
const faces = [];                                      // {family, srcs:[..]} per @font-face block
const blockRe = /@font-face\s*\{[^}]*\}/g;
let m;
while ((m = blockRe.exec(css))) {
  const b = m[0];
  const fam = /font-family:\s*['"]([^'"]+)['"]/.exec(b);
  const srcs = [...b.matchAll(/url\(\s*['"]?([^'")]+)['"]?\s*\)/g)].map((u) => u[1]);
  faces.push({ family: fam ? fam[1] : null, srcs, at: m.index });
}
const sheetFamilies = new Set(faces.map((f) => f.family).filter(Boolean));
if (!faces.length) bad('the sheet holds no @font-face block at all: ' + path.relative(ROOT, SHEET));
if (/@import/.test(css)) bad('the sheet @imports something: a generated sheet must carry its own faces');

let missingOnDisk = 0, remoteSrc = 0, offDisk = 0;
const srcCount = faces.reduce((n, f) => n + f.srcs.length, 0);
for (const f of faces) {
  if (!f.family) bad('an @font-face with no font-family (block near offset ' + f.at + ')');
  if (!f.srcs.length) bad('an @font-face with no src for ' + f.family);
  for (const u of f.srcs) {
    const remote = /^([a-z]+:)?\/\//i.test(u) || /^data:/i.test(u);
    const local = /^fonts\/[^/\\]/.test(u) && !u.includes('..');
    if (remote) { remoteSrc++; bad('a remote src in the sheet: ' + u); }
    else if (!local) { offDisk++; bad('a src that is not a path under fonts/: ' + u); }
    else if (!fs.existsSync(path.join(VENDOR, u))) { missingOnDisk++; bad('a src whose file is not on disk: fonts/' + u.slice('fonts/'.length)); }
  }
}

// ---- the families the two apps can draw with -------------------------------------------------
const engine = fs.readFileSync(path.join(ROOT, 'apps', 'clock', 'editor', 'watch-engine.js'), 'utf8');
const i0 = engine.indexOf('const FONTS = {');
if (i0 < 0) bad("watch-engine.js has no `const FONTS = {` table to read");
const engineFamilies = [];
if (i0 >= 0) {
  const block = engine.slice(i0, engine.indexOf('\n  };', i0));
  // one entry per key; the family is the first quoted name of its CSS stack ('auto' has none)
  for (const e of block.matchAll(/([A-Za-z_][\w]*)\s*:\s*\[([^\]]*)\]/g)) {
    const f = /"([^"]+)"/.exec(e[2]);
    if (f) engineFamilies.push(f[1]);
  }
}
const flightsSrc = fs.readFileSync(path.join(ROOT, 'apps', 'flights', 'editor', 'flights-bake.js'), 'utf8');
const fm = /var FACES = \[([\s\S]*?)\]/.exec(flightsSrc);
if (!fm) bad("flights-bake.js has no `var FACES = [` list to read");
const flightsFamilies = fm ? fm[1].split("'").filter((s, k) => k % 2) : [];

const wanted = [...new Set(engineFamilies.concat(flightsFamilies))];
for (const f of wanted) if (!sheetFamilies.has(f)) bad('a family an app can put on a dial has no @font-face in the sheet: ' + f);

// ---- the bake's pages stay off the CDN -------------------------------------------------------
const SELFTEST = path.join(ROOT, 'apps', 'clock', 'editor', '_selftest');
const cdnPages = [];
(function walk(dir) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p);
    else if (/\.html$/.test(e.name) && fs.readFileSync(p, 'utf8').includes('fonts.googleapis.com')) cdnPages.push(path.relative(ROOT, p));
  }
})(SELFTEST);
for (const p of cdnPages) bad('a selftest page still links the Google Fonts CDN (an offline bake would draw fallback faces): ' + p);

// ---- the answer ------------------------------------------------------------------------------
console.log('vendor/fonts.css: ' + faces.length + ' @font-face blocks, ' + sheetFamilies.size + ' families, '
  + srcCount + ' src (' + (srcCount - remoteSrc - offDisk - missingOnDisk) + ' local and on disk)');
console.log('watch-engine.js FONTS: ' + engineFamilies.length + ' families; flights-bake.js FACES: ' + flightsFamilies.length
  + '; the two together: ' + wanted.length + ' named, ' + wanted.filter((f) => sheetFamilies.has(f)).length + ' in the sheet');
console.log('apps/clock/editor/_selftest/*.html: links fonts.googleapis.com in ' + cdnPages.length + ' page(s)');
if (fail.length) {
  console.error('check_vendor_fonts: ' + fail.length + ' problem(s)');
  for (const f of fail) console.error('  ' + f);
  process.exit(1);
}
console.log('check_vendor_fonts: ok — every dial face the apps name is in the repo\'s sheet, every src is a local file, no CDN page');
