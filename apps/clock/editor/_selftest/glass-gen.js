#!/usr/bin/env node
// glass-gen.js: the glass drawn in code (owner, 2026-11-28: "eliminate all non-generative assets
// from the app"; watch-engine.js GLASS_GEN / glassGen), in a real browser, since its pixels are the
// point.
//
//   node glass-gen.js [--chrome <path>] [--sheet <dir> [--photos <dir>]]
//
// Each look (room, cracked, cracked-top) is held to: the same seed draws the same pixels when drawn
// afresh, another seed draws others; the drawn look is kept and reused; it is drawn within
// DRAW_BOUND ms and, once drawn, adds under CACHED_BOUND ms to building a face; the face's glass
// carries it and nothing past the round screen (nor past a narrower edge); opacity lays light in
// proportion; rotate and x move it; canonDesign keeps it by name and seed with no picture.
// --sheet <dir> also writes the pictures: each look over the Skeleton, Aviator and Plain faces at
// 10:10:30 and alone on black and mid grey, 466 px PNGs named <look>__<face>__code.png, and the
// timings as times.json. The stock photos the looks replaced left the tree with schema 6; --photos
// <dir> names a folder holding their glass.json and glass/*.png (git show 9e5aa822:tools/orb-manager/
// web/runtime/stock@1/...) and draws each beside its look as <look>__<face>__photo.png.
// Needs Chromium, like bake-parity.js, and runs it in real time (no virtual time: the timings are
// real); `make check-editor` runs it. Deliberately not
// headless-*.test.js (those run under node alone).
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');
const { spawn, spawnSync } = require('child_process');

const HERE = __dirname, ED = path.dirname(HERE);
const RUNTIME = require('./runtime-paths.js').RUNTIME;
const arg = (n, f) => { const i = process.argv.indexOf('--' + n); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : f; };
const SHEET = arg('sheet', ''), PHOTOS = arg('photos', '');
// the bounds: a look is drawn once per seed and size when its face is built (a photo is decoded
// once too), so it is held to a face build's budget, not a frame's; once drawn it costs a copy
const DRAW_BOUND = 250, CACHED_BOUND = 30;

function chromePath() {
  const named = arg('chrome', process.env.CHROME || '');
  if (named) return fs.existsSync(named) ? named : '';
  for (const c of ['chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable']) {
    const r = spawnSync('sh', ['-c', 'command -v ' + c], { encoding: 'utf8' });
    if (r.status === 0 && r.stdout.trim()) return r.stdout.trim();
  }
  return '';
}
const CHROME = chromePath();
if (!CHROME) {
  console.log('no Chromium: pass --chrome <path>, set CHROME, or put chromium, chromium-browser or google-chrome on PATH');
  process.exit(2);
}
const STOCK = PHOTOS ? JSON.parse(fs.readFileSync(path.join(PHOTOS, 'glass.json'), 'utf8')).glass : [];
// each look at the numbers its photo started at (Orb Studio's: strength 0.74, size 1.14)
const PAIRS = [['room', 'glare', 'light'], ['cracked', 'cracked-1', 'asis'], ['cracked-top', 'cracked-2', 'asis']].map(([gen, photo, mode]) => (
  { gen, photo: STOCK.some((s) => s.id === photo) ? photo : null, mode, opacity: 0.74, scale: 1.14 }));
const CFG = { drawBound: DRAW_BOUND, cachedBound: CACHED_BOUND, sheet: !!SHEET, faces: ['skeleton', 'aviator', 'plain'], seeds: [2, 3], pairs: PAIRS,
  photos: STOCK.map((s) => ({ id: s.id, sha256: s.sha256, url: '/photos/' + s.file })) };
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.woff2': 'font/woff2', '.png': 'image/png' };
const PAGE = ['<!doctype html><meta charset="utf-8"><title>glass-gen</title>',
  '<link rel="stylesheet" href="/rt/vendor/fonts.css">',
  // a script that will not load or parse reports at once, rather than leaving the browser to the timer
  '<script>addEventListener("error", (e) => fetch("/done", { method: "POST", body: JSON.stringify({ checks: [{ ok: false, name: "the page ran", detail: e.message + " " + (e.filename || "") + ":" + (e.lineno || "") }], times: {}, shots: [] }) }));</script>',
  ...['/rt/ui@1/words.js', '/rt/studio@1/words.en.js', '/ed/clock-words.en.js', '/ed/dial-renderer.js', '/ed/watch-engine.js', '/ed/_selftest/glass-gen.page.js'].map((s) => '<script src="' + s + '"></script>')].join('\n');

function run() {
  return new Promise((resolve) => {
    let done = null, child = null;
    const file = (base, rel) => { const f = path.resolve(base, rel); return f.startsWith(base) && fs.existsSync(f) && fs.statSync(f).isFile() ? f : null; };
    const srv = http.createServer((req, res) => {
      const u = decodeURIComponent(req.url.split('?')[0]);
      const send = (code, body, type) => { res.writeHead(code, { 'content-type': type || 'text/plain' }); res.end(body); };
      if (req.method === 'POST' && u === '/done') {
        let b = ''; req.on('data', (d) => { b += d; }); req.on('end', () => { send(200, 'ok'); try { done = JSON.parse(b); } catch (e) { done = null; } if (child) child.kill('SIGKILL'); });
        return;
      }
      if (u === '/' || u === '/page.html') return send(200, PAGE, TYPES['.html']);
      if (u === '/cases') return send(200, JSON.stringify(CFG), TYPES['.json']);
      let f = null;
      if (u.startsWith('/ed/')) f = file(ED, u.slice(4));
      else if (u.startsWith('/rt/')) f = file(RUNTIME, u.slice(4));
      else if (PHOTOS && u.startsWith('/photos/')) f = file(path.resolve(PHOTOS), u.slice(8));
      if (!f) return send(404, 'no ' + u);
      send(200, fs.readFileSync(f), TYPES[path.extname(f)] || 'application/octet-stream');
    });
    srv.listen(0, '127.0.0.1', () => {
      const prof = fs.mkdtempSync(path.join(os.tmpdir(), 'glass-gen-chrome-'));
      child = spawn(CHROME, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run', '--user-data-dir=' + prof,
        '--remote-debugging-port=0', 'http://127.0.0.1:' + srv.address().port + '/page.html'], { stdio: ['ignore', 'ignore', 'ignore'] });
      const timer = setTimeout(() => { if (child) child.kill('SIGKILL'); }, 300000);
      child.on('exit', () => {
        clearTimeout(timer); srv.close();
        try { fs.rmSync(prof, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }); } catch (e) { /* tmp */ }
        resolve(done);
      });
    });
  });
}

(async () => {
  const r = await run();
  if (!r) { console.log('FAIL the page never reported (the browser ended first)'); process.exit(1); }
  let fails = 0;
  r.checks.forEach((c) => { if (!c.ok) fails++; if (!c.ok || process.env.VERBOSE) console.log((c.ok ? 'PASS ' : 'FAIL ') + c.name + (c.detail ? '  [' + c.detail + ']' : '')); });
  Object.keys(r.times).forEach((g) => console.log('time ' + g + ': drawn in ' + r.times[g].drawMs + ' ms (first ' + r.times[g].firstMs + ' ms), a face with it builds ' + r.times[g].faceExtraMs + ' ms longer once drawn'));
  if (SHEET) {
    const dir = path.resolve(SHEET); fs.mkdirSync(dir, { recursive: true });
    r.shots.forEach((s) => fs.writeFileSync(path.join(dir, s.name + '.png'), Buffer.from(s.url.split(',')[1], 'base64')));
    fs.writeFileSync(path.join(dir, 'times.json'), JSON.stringify(r.times, null, 1));
    console.log('sheet: ' + r.shots.length + ' pictures in ' + dir);
  }
  console.log((fails ? 'FAIL' : 'PASS') + ' glass-gen: ' + (r.checks.length - fails) + '/' + r.checks.length);
  process.exit(fails ? 1 : 0);
})();
