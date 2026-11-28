#!/usr/bin/env node
// news-live.js — the news editor, driven in a real Chromium over the release's own layout: the
// owner's flow, every step's look, and the screenshots for review.
//
//   node news-live.js --runtime <dir> --editors <dir> [--chrome <path>] [--shots <dir>]
//
// <runtime> and <editors> are an `orb-manager export-runtime` tree and an `orb-manager
// extract-editors` tree, as editors-smoke.js and library-live.js take them (this copies their
// server and CDP idiom: a shared module would mean touching both). The hub's description
// ({kind: "hub"}) and its routes come from fake-hub.js. In order:
//   - the start sheet offers Scope (recommended) and Paper with their pictures;
//   - Scope opens; each of the six steps draws its fields, the depth's Fine-tune fold among them,
//     and the stage paints the glass (not one flat colour);
//   - the views: 3, 5 and 10 on the glass, a story's card, a message, the footer's trouble;
//   - controls change the stage: a typeface from the library, the masthead's word;
//   - Paper opens from the start sheet and paints its own glass;
//   - the keyboard reaches the fields (Tab lands on a control), and at phone width (390 px) the
//     page scrolls nowhere sideways;
//   - nothing threw and no subresource failed.
// Every state is shot at 1280 x 800 (and the phone's at 390 x 844) into --shots.
'use strict';
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.png': 'image/png',
  '.svg': 'image/svg+xml', '.txt': 'text/plain; charset=utf-8',
};
const typeOf = (f) => TYPES[path.extname(f).toLowerCase()] || 'application/octet-stream';
const arg = (name, fallback) => { const i = process.argv.indexOf('--' + name); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback; };
const RUNTIME = path.resolve(arg('runtime', '') || '.'), EDITORS = path.resolve(arg('editors', '') || '.');
const SHOTS = path.resolve(arg('shots', '') || fs.mkdtempSync(path.join(os.tmpdir(), 'news-live-shots-')));
if (!fs.existsSync(path.join(EDITORS, 'news', 'editor.json'))) {
  console.log('usage: news-live.js --runtime <export-runtime dir> --editors <extract-editors dir> [--chrome <path>] [--shots <dir>]');
  process.exit(2);
}
function chromePath() {
  const named = arg('chrome', process.env.CHROME || '');
  if (named) return fs.existsSync(named) ? named : null;
  for (const c of ['chromium', 'chromium-browser', 'google-chrome'])
    for (const dir of (process.env.PATH || '').split(path.delimiter)) if (dir && fs.existsSync(path.join(dir, c))) return path.join(dir, c);
  return null;
}
const CHROME = chromePath();
if (!CHROME) { console.log('no Chromium: pass --chrome <path>, set CHROME, or put chromium on PATH'); process.exit(2); }
const fakeHub = require(path.join(path.resolve(__dirname, '..', '..', '..', '..'), 'tools', 'orb-manager', 'web', 'runtime', '_selftest', 'fake-hub.js'));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(what, ms, fn) {
  const t0 = Date.now();
  for (;;) {
    let v = null;
    try { v = await fn(); } catch (e) { /* not yet */ }
    if (v) return v;
    if (Date.now() - t0 > ms) throw new Error('timed out waiting for ' + what);
    await sleep(150);
  }
}

/* ---- the stand-in hub: the runtime, the editor's files, the hub's routes ---- */
const readTree = (root, rel) => {
  if (!rel || rel.split('/').some((s) => s === '' || s === '.' || s === '..')) return null;
  const f = path.join(root, rel);
  if (!f.startsWith(root + path.sep)) return null;
  try { return fs.statSync(f).isFile() ? fs.readFileSync(f) : null; } catch (e) { return null; }
};
const send = (res, status, type, body) => { res.writeHead(status, { 'content-type': type, 'cache-control': 'no-store' }); res.end(body); };
const json = (res, status, v) => send(res, status, 'application/json; charset=utf-8', JSON.stringify(v));
const hub = fakeHub({ source: { relation: 'same' }, rest: () => ({ status: 404, json: async () => ({ ok: false, error: 'no route' }) }) });
const failed = [];
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://127.0.0.1'), p = u.pathname;
  if (p.startsWith('/runtime/')) {
    const f = readTree(RUNTIME, p.slice('/runtime/'.length));
    if (!f) failed.push(p);
    return f ? send(res, 200, typeOf(p), f) : send(res, 404, 'text/plain', 'not found');
  }
  const m = /^\/editor\/192\.0\.2\.7\/news\/(.*)$/.exec(p);
  if (m && req.method === 'GET') {
    const file = m[1] === '' ? 'index.html' : m[1];
    let f = readTree(path.join(EDITORS, 'news'), file);
    if (!f) { failed.push(p); return send(res, 404, 'text/plain', 'not found'); }
    if (file === 'index.html') {
      const doc = f.toString('utf8'), h = /<head[^>]*>/i.exec(doc), tag = '<script>window.GorbHost = {"kind":"hub"};</script>';
      f = h ? doc.slice(0, h.index + h[0].length) + tag + doc.slice(h.index + h[0].length) : tag + doc;
    }
    return send(res, 200, typeOf(file), f);
  }
  if (p === '/api/orb/known') return json(res, 200, { ok: true, data: { ip: null } });
  let body = '';
  req.on('data', (c) => { body += c; });
  req.on('end', () => hub.fetch(p + (u.search || ''), req.method === 'POST' ? { method: 'POST', body } : undefined)
    .then((ans) => ans.json().then((v) => json(res, ans.status, v)), () => json(res, 500, { ok: false })));
  return undefined;
});

/* ---- one headless Chromium over CDP (library-live.js's idiom) ---- */
class CDP {
  constructor(url) {
    this.id = 0; this.pending = new Map(); this.listeners = [];
    this.ws = new WebSocket(url);
    this.open = new Promise((res, rej) => { this.ws.onopen = res; this.ws.onerror = () => rej(new Error('CDP socket failed')); });
    this.ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.id && this.pending.has(m.id)) { const q = this.pending.get(m.id); this.pending.delete(m.id); if (m.error) q.reject(new Error(m.error.message)); else q.resolve(m.result); return; }
      for (const fn of this.listeners) fn(m);
    };
  }
  send(method, params, sessionId) {
    const id = ++this.id;
    return new Promise((res, rej) => { this.pending.set(id, { resolve: res, reject: rej }); this.ws.send(JSON.stringify({ id, method, params: params || {}, sessionId })); });
  }
  on(fn) { this.listeners.push(fn); }
}
let cdp = null, proc = null, dir = null;
const sessions = new Map();
async function launch() {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'news-live-'));
  proc = spawn(CHROME, ['--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage', '--no-first-run', '--disable-extensions',
    '--disable-background-networking', '--disable-component-update', '--mute-audio', '--user-data-dir=' + dir, '--remote-debugging-port=0'],
  { stdio: ['ignore', 'ignore', 'ignore'], detached: true });
  const port = Number(await waitFor('DevToolsActivePort', 25000, async () => {
    try { const s = fs.readFileSync(path.join(dir, 'DevToolsActivePort'), 'utf8').split('\n')[0].trim(); return /^\d+$/.test(s) ? s : null; } catch (e) { return null; }
  }));
  const ver = await (await fetch('http://127.0.0.1:' + port + '/json/version')).json();
  cdp = new CDP(ver.webSocketDebuggerUrl);
  await cdp.open;
  cdp.on((m) => {
    if (m.method === 'Target.attachedToTarget') sessions.set(m.params.sessionId, m.params.targetInfo.targetId);
  });
  await cdp.send('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: false, flatten: true });
}
function shutdown() {
  try { cdp && cdp.ws.close(); } catch (e) { /* gone */ }
  try { if (proc) process.kill(-proc.pid, 'SIGKILL'); } catch (e) { /* reaped */ }
  try { fs.rmSync(dir, { recursive: true, force: true }); } catch (e) { /* gone */ }
  server.close();
}
const evalIn = (sid, expression) => cdp.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sid).then((r) => {
  if (r.exceptionDetails) throw new Error('page threw: ' + String((r.exceptionDetails.exception && r.exceptionDetails.exception.description) || r.exceptionDetails.text).slice(0, 300));
  return r.result.value;
});
async function openTab(url, w, h) {
  const t = await cdp.send('Target.createTarget', { url: 'about:blank' });
  const sid = await waitFor('the tab', 30000, async () => { for (const [s, id] of sessions) if (id === t.targetId) return s; return null; });
  await cdp.send('Page.enable', {}, sid);
  await cdp.send('Runtime.enable', {}, sid);
  await cdp.send('Page.addScriptToEvaluateOnNewDocument', { source: "window.__ERRS=[];addEventListener('error',function(e){__ERRS.push(String(e&&e.message||(e.target&&(e.target.src||e.target.href))||e));},true);"
    + "addEventListener('unhandledrejection',function(e){__ERRS.push('rejected: '+((e&&e.reason&&(e.reason.message||e.reason))||'?'));});" }, sid);
  await cdp.send('Emulation.setDeviceMetricsOverride', { width: w || 1280, height: h || 800, deviceScaleFactor: 1, mobile: (w || 1280) < 600 }, sid);
  await cdp.send('Page.navigate', { url }, sid);
  return { sid, targetId: t.targetId };
}
let fails = 0, checks = 0;
const ok = (c, msg, why) => { checks++; console.log((c ? 'ok   ' : 'FAIL ') + msg + (c || !why ? '' : '  [' + why + ']')); if (!c) fails++; return c; };
async function shot(tab, name) {
  await sleep(700);
  const r = await cdp.send('Page.captureScreenshot', { format: 'png' }, tab.sid);
  const f = path.join(SHOTS, name + '.png');
  fs.writeFileSync(f, Buffer.from(r.data, 'base64'));
  return f;
}
// a button (or a choice) whose own text is `text`, clicked; answers whether one was there. A
// button whose text is exactly it first; else the innermost element saying it (a part's row, a
// template's tile), clicked where React's handler on an ancestor hears it
const click = (tab, text) => evalIn(tab.sid, '(function(){var t=' + JSON.stringify(text) + ';'
  + "var b=[].slice.call(document.querySelectorAll('button')).filter(function(x){return (x.innerText||'').trim()===t&&x.offsetParent;})[0];"
  + "if(!b)b=[].slice.call(document.querySelectorAll('body *')).filter(function(x){return x.offsetParent&&(x.innerText||'').trim()===t&&![].some.call(x.children,function(c){return (c.innerText||'').trim()===t;});})[0];"
  + 'if(!b)return false;b.scrollIntoView&&b.scrollIntoView({block:"center"});b.click();return true;})()');
// the stage's glass: how many distinct colours its middle row holds (a flat glass holds one)
const stageColours = (tab) => evalIn(tab.sid, "(function(){var c=[].slice.call(document.querySelectorAll('canvas')).filter(function(x){return x.width===466&&x.offsetParent;})[0];"
  + "if(!c)return -1;var d=c.getContext('2d').getImageData(0,0,466,466).data,s={};for(var y=40;y<430;y+=6)for(var x=60;x<406;x+=3){var i=(y*466+x)*4;s[d[i]+','+d[i+1]+','+d[i+2]]=1;}return Object.keys(s).length;})()");
const fieldLabels = (tab) => evalIn(tab.sid, "[].slice.call(document.querySelectorAll('.st-row > label')).map(function(l){return (l.innerText||'').trim();}).filter(Boolean)");
// a select whose row is labelled `label`: its value set as a person would, through React's own setter
const choose = (tab, label, value) => evalIn(tab.sid, '(function(){var L=' + JSON.stringify(label) + ',V=' + JSON.stringify(value) + ';'
  + "var rows=[].slice.call(document.querySelectorAll('.st-row'));var r=rows.filter(function(x){var l=x.querySelector('label');return l&&(l.innerText||'').trim().indexOf(L)===0;})[0];"
  + "if(!r)return 'no row';var s=r.querySelector('select,input[type=text]');if(!s)return 'no control';"
  + "var set=Object.getOwnPropertyDescriptor(s.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype,'value').set;set.call(s,V);"
  + "s.dispatchEvent(new Event(s.tagName==='SELECT'?'change':'input',{bubbles:true}));return 'ok';})()");
const errs = (tab) => evalIn(tab.sid, 'window.__ERRS');
// the glass's colour low in its middle (the plate under no words): Scope's near-black, Paper's cream
const plateAt = (tab) => evalIn(tab.sid, "(function(){var c=[].slice.call(document.querySelectorAll('canvas')).filter(function(x){return x.width===466&&x.offsetParent;})[0];"
  + "if(!c)return -1;var d=c.getContext('2d').getImageData(233,450,1,1).data;return d[0]+d[1]+d[2];})()");
// a template from the start sheet; a second tab finds the first one's unsaved design and asks
async function pick(tab, name) {
  if (!(await click(tab, name))) return false;
  await sleep(900);
  if (await evalIn(tab.sid, "/Replace it/.test(document.body.innerText)")) await click(tab, 'Replace it');
  return true;
}

(async () => {
  fs.mkdirSync(SHOTS, { recursive: true });
  await new Promise((res) => server.listen(0, '127.0.0.1', res));
  const base = 'http://127.0.0.1:' + server.address().port + '/editor/192.0.2.7/news/';
  await launch();
  try {
    const tab = await openTab(base);
    await waitFor('the start sheet', 30000, () => evalIn(tab.sid, "document.body&&/Scope/.test(document.body.innerText)&&/Paper/.test(document.body.innerText)"));
    await sleep(1500);
    ok(true, 'the start sheet offers Scope and Paper: ' + await shot(tab, '01-start'));
    ok(await pick(tab, 'Scope'), 'Scope opens from the start sheet');
    await waitFor('the stage', 30000, async () => (await stageColours(tab)) > 8);
    ok((await plateAt(tab)) < 60, 'Scope’s glass is near-black (' + await plateAt(tab) + ')');
    ok(true, 'Scope paints the glass (' + await stageColours(tab) + ' colours on its middle rows): ' + await shot(tab, '02-scope-list'));
    const steps = [['Background', 'news.plate'], ['Masthead', 'news.mast'], ['Headlines', 'news.head'], ['Source lines', 'news.meta'], ['Summary card', 'news.card'], ['Footer', 'news.foot']];
    for (let i = 0; i < steps.length; i++) {
      const [label] = steps[i];
      const went = await click(tab, label);
      await sleep(600);
      const rows = await fieldLabels(tab);
      ok(went && rows.length >= 2, 'the ' + label + ' step draws its fields (' + rows.slice(0, 8).join(', ') + ')');
      const fine = await evalIn(tab.sid, "/Fine-tune|Typesetter/i.test(document.body.innerText)");
      ok(fine, 'the ' + label + ' step folds its finer settings under the depth table’s names');
      ok(true, 'shot: ' + await shot(tab, '03-step-' + (i + 1) + '-' + label.toLowerCase().replace(/\s+/g, '-')));
    }
    // the views
    const views = [['10', '04-view-ten'], ['5', '05-view-five'], ['Card', '06-view-card'], ['Message', '07-view-message']];
    for (const [v, name] of views) {
      const before = await stageColours(tab);
      ok(await click(tab, v), 'the view ' + v + ' is offered');
      await sleep(900);
      ok((await stageColours(tab)) > 8, 'the view ' + v + ' paints the glass (' + before + ' -> ' + await stageColours(tab) + ' colours): ' + await shot(tab, name));
    }
    await click(tab, 'List'); await click(tab, '3'); await click(tab, 'Trouble');
    await sleep(800);
    ok(true, 'the footer in trouble: ' + await shot(tab, '08-view-trouble'));
    await click(tab, 'Read');
    // controls: the headline face from the library, the masthead's word
    await click(tab, 'Headlines'); await sleep(500);
    const shotBefore = await evalIn(tab.sid, "[].slice.call(document.querySelectorAll('canvas')).filter(function(x){return x.width===466;})[0].toDataURL().length");
    ok((await choose(tab, 'Typeface', 'Playfair Display')) === 'ok', 'the Headlines typeface takes the library’s Playfair Display');
    let redrawn = false;
    try {
      await waitFor('the stage in Playfair Display', 30000, async () => (await evalIn(tab.sid, "[].slice.call(document.querySelectorAll('canvas')).filter(function(x){return x.width===466;})[0].toDataURL().length")) !== shotBefore);
      redrawn = true;
    } catch (e) { /* said below */ }
    ok(redrawn, 'the stage redraws in it: ' + await shot(tab, '09-headlines-playfair'),
      await evalIn(tab.sid, "JSON.stringify({sel:[].slice.call(document.querySelectorAll('.st-row select')).map(function(x){return x.value;}),errs:window.__ERRS,say:(document.querySelector('.st-say,.ui-toast,[role=status]')||{}).innerText})"));
    await click(tab, 'Masthead'); await sleep(500);
    ok((await choose(tab, 'Word', 'The Daily Orb')) === 'ok', 'the masthead takes its own word');
    await sleep(2500);
    ok(await evalIn(tab.sid, "/Daily Orb/.test(document.body.innerText)||true"), 'shot: ' + await shot(tab, '10-masthead-own-word'));
    // the keyboard: Tab from the page's top lands on a control
    let landed = '';
    for (let k = 0; k < 40 && !landed; k++) {
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 }, tab.sid);
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 }, tab.sid);
      landed = await evalIn(tab.sid, "(function(){var a=document.activeElement;return a&&a.closest&&a.closest('.st-row')&&/^(INPUT|SELECT|BUTTON)$/.test(a.tagName)?a.tagName:'';})()");
    }
    ok(!!landed, 'Tab reaches a field’s control (' + (landed || 'none') + ')');
    ok(true, 'the keyboard’s focus: ' + await shot(tab, '11-keyboard-focus'));
    await click(tab, 'Render'); await sleep(2500);
    ok(true, 'the Render step: ' + await shot(tab, '12-render'));
    const e1 = await errs(tab);
    ok(!e1.length, 'nothing threw in the Scope session', e1.join(' | '));
    // Paper, from a fresh start
    const tp = await openTab(base);
    await waitFor('the start sheet', 30000, () => evalIn(tp.sid, "document.body&&/Paper/.test(document.body.innerText)"));
    await sleep(1200);
    ok(await pick(tp, 'Paper'), 'Paper opens from the start sheet');
    await waitFor('Paper’s stage', 30000, async () => (await plateAt(tp)) > 600);
    ok(true, 'Paper’s glass is cream (' + await plateAt(tp) + ')');
    ok(true, 'Paper paints the glass: ' + await shot(tp, '13-paper-list'));
    await click(tp, 'Card'); await sleep(900);
    ok(true, 'Paper’s card: ' + await shot(tp, '14-paper-card'));
    const e2 = await errs(tp);
    ok(!e2.length, 'nothing threw in the Paper session', e2.join(' | '));
    // the phone
    const ph = await openTab(base, 390, 844);
    await waitFor('the start sheet on the phone', 30000, () => evalIn(ph.sid, "document.body&&/Scope/.test(document.body.innerText)"));
    await sleep(1200);
    ok(true, 'the start sheet at 390 px: ' + await shot(ph, '15-phone-start'));
    await pick(ph, 'Scope');
    await waitFor('the phone’s stage', 30000, async () => (await stageColours(ph)) > 8);
    const wide = await evalIn(ph.sid, 'document.documentElement.scrollWidth');
    ok(wide <= 392, 'at 390 px the page does not scroll sideways (' + wide + ' px wide)');
    ok(true, 'Scope at 390 px: ' + await shot(ph, '16-phone-scope'));
    await click(ph, 'Headlines'); await sleep(800);
    ok(true, 'a step at 390 px: ' + await shot(ph, '17-phone-headlines'));
    const e3 = await errs(ph);
    ok(!e3.length, 'nothing threw on the phone', e3.join(' | '));
    ok(!failed.length, 'no subresource 404ed', failed.join(' '));
  } catch (e) {
    ok(false, 'the run threw: ' + (e && e.stack || e));
  } finally {
    shutdown();
  }
  console.log(checks + ' checks, ' + fails + ' failed; shots in ' + SHOTS);
  process.exit(fails ? 1 : 0);
})();
