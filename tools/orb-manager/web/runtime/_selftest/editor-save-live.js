#!/usr/bin/env node
// editor-save-live.js — the editor save flow's live gate (docs/specs/editor-save-design.md): the
// real clock editor, from the release's own layout, in a real Chromium, over a stand-in site
// (fake-hub.js as the site, with its versions and the share lock's studio doors: siteVersions).
//
//   node editor-save-live.js --runtime <dir> --editors <dir> [--chrome <path>] [--shots <dir>]
//
// <runtime> and <editors> are the trees `make web` and `orb-manager extract-editors` give, as for
// library-live.js. The owner's three scenarios, end to end, each checked and (with --shots)
// screenshotted light, dark and at phone width:
//   1. your private design: Saved · version N at open, an edit is a draft "saved to this browser",
//      Save makes the next version, the arrow's menu, the Versions dialog, Use as draft, Save as
//      new design…;
//   2. a shared, locked design: the banner at open with the numbers, Save as new design… in Save's
//      place, Unlock and edit… asked with the numbers, Edit a copy;
//   3. coming back to unsaved changes: a reload asks "You have unsaved changes", Keep editing them.
// It prints `editor-save-live: all green (N checks)` and exits non-zero on any failed check.
// It needs Node, Chromium and a minute, so it is not part of `make check`; `make check-editor-save-live` runs it.
'use strict';
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.png': 'image/png', '.svg': 'image/svg+xml',
};
const typeOf = (f) => TYPES[path.extname(f).toLowerCase()] || 'application/octet-stream';
function arg(name, fallback) {
  const i = process.argv.indexOf('--' + name);
  return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
const RUNTIME = path.resolve(arg('runtime', '') || '');
const EDITORS = path.resolve(arg('editors', '') || '');
const SHOTS = arg('shots', null);
if (!arg('runtime', '') || !arg('editors', '')) {
  console.log('usage: editor-save-live.js --runtime <export-runtime dir> --editors <extract-editors dir> [--chrome <path>] [--shots <dir>]');
  process.exit(2);
}
if (!fs.existsSync(path.join(EDITORS, 'editors.json'))) { console.log('no editors.json in ' + EDITORS); process.exit(2); }
function chromePath() {
  const named = arg('chrome', process.env.CHROME || '');
  if (named) return fs.existsSync(named) ? named : null;
  for (const c of ['chromium', 'chromium-browser', 'google-chrome']) {
    for (const dir of (process.env.PATH || '').split(path.delimiter)) if (dir && fs.existsSync(path.join(dir, c))) return path.join(dir, c);
  }
  return null;
}
const CHROME = chromePath();
if (!CHROME) { console.log('no Chromium: pass --chrome <path>, set CHROME, or put chromium on PATH'); process.exit(2); }
const fakeHub = require(path.join(__dirname, 'fake-hub.js'));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(what, ms, fn) {
  const t0 = Date.now();
  for (;;) {
    let v = null;
    try { v = await fn(); } catch (e) { /* the page may not answer yet */ }
    if (v) return v;
    if (Date.now() - t0 > ms) throw new Error('timed out waiting for ' + what);
    await sleep(120);
  }
}

/* ---- the stand-in site: the editor trees, the runtime, and the studio origin's doors ---- */
const readTree = (root, rel) => {
  if (!rel || rel.split('/').some((s) => s === '' || s === '.' || s === '..')) return null;
  const f = path.join(root, rel);
  if (!f.startsWith(root + path.sep)) return null;
  try { return fs.statSync(f).isFile() ? fs.readFileSync(f) : null; } catch (e) { return null; }
};
const send = (res, status, type, body) => { res.writeHead(status, { 'content-type': type, 'cache-control': 'no-store' }); res.end(body); };
const json = (res, status, v) => send(res, status, 'application/json; charset=utf-8', JSON.stringify(v));
// the site's studio session as orb-os-net injects it for a signed-in owner (gorb-host.ts)
const SITE_HOST = { kind: 'web', api: '/studio-api', send: false, publish: false, inbox: false, assets: false, designIds: true, library: true, journal: true, versions: true };
let bySlug = {};
const hub = fakeHub({ site: true, siteVersions: true });
const posts = [];
function inject(doc) {
  const tag = '<script>window.GorbHost = ' + JSON.stringify(SITE_HOST) + ';</script>';
  const t = doc.toString('utf8'), m = /<head[^>]*>/i.exec(t);
  return m ? t.slice(0, m.index + m[0].length) + tag + t.slice(m.index + m[0].length) : tag + t;
}
function apiRoute(res, url, body) {
  const u = new URL(url, 'http://site');
  // the owner's library holds no assets; the release's own art is held by everyone (v1.9.5)
  if (u.pathname === '/studio-api/assets') return json(res, 200, { ok: true, data: { assets: [], held: [...hub.held.keys()] } });
  if (u.pathname === '/studio-api/orb/known') return json(res, 200, { ok: true, data: { ip: null } });
  // the editor's open door: the design by its id, as the site serves it
  if (u.pathname === '/studio-api/theme/design') {
    const nm = [...(hub.ids.get('clock') || new Map()).entries()].filter((x) => x[1] === u.searchParams.get('id')).map((x) => x[0])[0];
    if (nm === undefined) return json(res, 400, { ok: false, error: 'no such design' });
    return send(res, 200, 'application/json; charset=utf-8', hub.servedOf('clock', nm));
  }
  if (typeof body === 'string') posts.push(u.pathname + u.search);
  return hub.fetch(url.replace(/^\/studio-api/, '/api'), typeof body === 'string' ? { method: 'POST', body } : undefined)
    .then((ans) => ans.json().then((v) => json(res, ans.status, v)));
}
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://127.0.0.1');
  const p = u.pathname;
  if (p.startsWith('/runtime/')) {
    const f = readTree(RUNTIME, p.slice('/runtime/'.length));
    return f ? send(res, 200, typeOf(p), f) : send(res, 404, 'text/plain; charset=utf-8', 'not found');
  }
  const m = /^\/studio\/([a-z0-9_-]{1,23})\/(.*)$/.exec(p);
  if (m && bySlug[m[1]] && req.method === 'GET') {
    if (m[2] === '' || m[2] === 'editor.json') {
      const doc = readTree(path.join(EDITORS, m[1]), bySlug[m[1]].editor.entry);
      return doc ? send(res, 200, 'text/html; charset=utf-8', inject(doc)) : send(res, 404, 'text/plain; charset=utf-8', 'not found');
    }
    const f = readTree(path.join(EDITORS, m[1]), m[2]);
    return f ? send(res, 200, typeOf(m[2]), f) : send(res, 404, 'text/plain; charset=utf-8', 'not found');
  }
  if (p.startsWith('/studio-api/')) {
    if (req.method === 'POST') {
      let text = '';
      req.on('data', (c) => { text += c; });
      req.on('end', () => Promise.resolve(apiRoute(res, p + (u.search || ''), text)).catch((e) => json(res, 500, { ok: false, error: 'stand-in site: ' + e.message })));
      return undefined;
    }
    return Promise.resolve(apiRoute(res, p + (u.search || ''), null)).catch((e) => json(res, 500, { ok: false, error: 'stand-in site: ' + e.message }));
  }
  return json(res, 404, { ok: false, error: 'no route' });
});

let chromeProc = null, chromeDir = null;
/* ---- one headless Chromium, CDP over the platform WebSocket (rename-live.js's idiom) ---- */
class CDP {
  constructor(url) {
    this.url = url; this.id = 0; this.pending = new Map(); this.listeners = [];
    this.ws = new WebSocket(url);
    this.open = new Promise((res, rej) => { this.ws.onopen = res; this.ws.onerror = () => rej(new Error('CDP socket failed')); });
    this.ws.onmessage = (e) => this._onMessage(JSON.parse(e.data));
  }
  _onMessage(m) {
    if (m.id && this.pending.has(m.id)) {
      const p = this.pending.get(m.id); this.pending.delete(m.id);
      if (m.error) p.reject(new Error(m.method + ': ' + m.error.message)); else p.resolve(m.result);
      return;
    }
    for (const fn of this.listeners) fn(m);
  }
  send(method, params, sessionId) {
    const id = ++this.id;
    return new Promise((res, rej) => {
      this.pending.set(id, { resolve: res, reject: rej });
      this.ws.send(JSON.stringify({ id, method, params: params || {}, sessionId }));
    });
  }
  on(fn) { this.listeners.push(fn); }
  close() { try { this.ws.close(); } catch (e) { /* gone */ } }
}

const sessions = new Map();   // sessionId -> {type, url}
let cdp = null;
function attachEvents() {
  cdp.on((m) => {
    if (m.method === 'Target.attachedToTarget') {
      const { sessionId, targetInfo } = m.params;
      sessions.set(sessionId, { type: targetInfo.type, url: targetInfo.url, targetId: targetInfo.targetId });
      cdp.send('Runtime.enable', {}, sessionId).catch(() => {});
    } else if (m.method === 'Target.detachedFromTarget') {
      sessions.delete(m.params.sessionId);
    } else if (m.method === 'Target.targetInfoChanged') {
      const info = sessions.get(m.params.sessionId);
      if (info && m.params.targetInfo) { info.url = m.params.targetInfo.url; info.type = m.params.targetInfo.type; }
    }
  });
}
async function launchChromium() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'orb-editor-save-live-'));
  const args = ['--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
    '--disable-background-networking', '--disable-component-update', '--no-first-run',
    '--disable-extensions', '--mute-audio', '--user-data-dir=' + dir, '--remote-debugging-port=0'];
  const proc = spawn(CHROME, args, { stdio: ['ignore', 'ignore', 'ignore'], detached: true });
  try {
    const port = Number(await waitFor('DevToolsActivePort', 25000, async () => {
      try { const s = fs.readFileSync(path.join(dir, 'DevToolsActivePort'), 'utf8').split('\n')[0].trim(); return /^\d+$/.test(s) ? s : null; } catch (e) { return null; }
    }));
    const ver = await (await fetch('http://127.0.0.1:' + port + '/json/version')).json();
    cdp = new CDP(ver.webSocketDebuggerUrl);
    await cdp.open;
    attachEvents();
    await cdp.send('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: false, flatten: true });
    return { proc, dir };
  } catch (e) {
    try { process.kill(-proc.pid, 'SIGKILL'); } catch (e2) { /* gone */ }
    fs.rmSync(dir, { recursive: true, force: true });
    throw e;
  }
}
function shutdown(proc, dir) {
  try { cdp && cdp.close(); } catch (e) { /* gone */ }
  try { if (proc) process.kill(-proc.pid, 'SIGKILL'); } catch (e) { /* reaped */ }
  fs.rmSync(dir, { recursive: true, force: true });
}

// one tab, at the site's window size, with its document driven by plain page expressions.
async function openTab(url, view) {
  view = view || { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false };
  const t = await cdp.send('Target.createTarget', { url: 'about:blank' });
  const sid = await waitFor('tab session for target ' + t.targetId, 30000, async () => {
    for (const [s, info] of sessions) if (info.targetId === t.targetId) return s;
    return null;
  });
  await cdp.send('Page.enable', {}, sid);
  await cdp.send('Page.addScriptToEvaluateOnNewDocument', {
    source: "window.__ERRS=[];window.addEventListener('error',function(e){if(window.__ERRS.length<20)window.__ERRS.push(String(e&&e.message||e));});"
      + "window.addEventListener('unhandledrejection',function(e){if(window.__ERRS.length<20)window.__ERRS.push('rejected: '+((e&&e.reason&&(e.reason.message||e.reason))||'?'));});",
  }, sid);
  await cdp.send('Emulation.setDeviceMetricsOverride', view, sid);
  await cdp.send('Page.navigate', { url }, sid);
  await waitFor('the page at ' + url, 30000, async () =>
    (await evalIn(sid, 'location.href')) === url ? true : null);
  return { targetId: t.targetId, sid };
}
async function closeTab(tab) {
  try { await cdp.send('Target.closeTarget', { targetId: tab.targetId }); } catch (e) { /* gone */ }
  await sleep(150);
}
function evalIn(sid, expression) {
  return cdp.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sid)
    .then((r) => {
      if (r.exceptionDetails) throw new Error('page threw: ' + String((r.exceptionDetails.exception && r.exceptionDetails.exception.description) || r.exceptionDetails.text).slice(0, 200));
      return r.result.value;
    });
}

/* ---- the page side, in the studio's own classes and words ---- */
const J = (v) => JSON.stringify(v);
// the start: the clock's sheet leads with its recommended card (A plain clock)
const EX_NEW = "(function(){var r=document.querySelector('button.st-start-reco');if(r){r.click();return true;}"
  + "var c=document.querySelectorAll('button.st-choice');"
  + "for(var i=0;i<c.length;i++){var b=c[i].getElementsByTagName('b')[0];"
  + "if(b&&(b.textContent||'').trim()==='New'){c[i].click();return true;}}return false;})()";
const exName = (v) => "(function(){var i=document.querySelector('header input.st-name');if(!i)return false;"
  + "var set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;set.call(i," + J(v) + ");"
  + "i.dispatchEvent(new Event('input',{bubbles:true}));return true;})()";
const EX_STATE = "(function(){var s=document.querySelector('header .st-state');return s?(s.textContent||'').trim():null;})()";
const EX_NAME = "(function(){var i=document.querySelector('header input.st-name');return i?i.value:null;})()";
const EX_SAVE_LABEL = "(function(){var b=document.querySelector('header button.st-save');return b?((b.disabled?'off:':'')+(b.textContent||'').trim()):null;})()";
const EX_SAVE = "(function(){var b=document.querySelector('header button.st-save');if(!b||b.disabled)return false;b.click();return true;})()";
const EX_CARET = "(function(){var b=document.querySelector('header button.st-caret');if(!b)return false;b.click();return true;})()";
const EX_MENU = "(function(){var m=document.querySelector('.st-smenu');return m?(m.textContent||'').trim():null;})()";
const EX_TOAST = "(function(){var t=document.querySelector('.st-toast');return t?(t.textContent||'').trim():'';})()";
const EX_BANNER = "(function(){var b=document.querySelector('.st-lockbar');return b?(b.textContent||'').trim():null;})()";
const EX_DIALOG = "(function(){var m=[].slice.call(document.querySelectorAll('.st-modal')).filter(function(x){return x.offsetParent!==null||getComputedStyle(x).display!=='none';});"
  + "return m.length?(m[m.length-1].textContent||'').replace(/\\s+/g,' ').trim():null;})()";
const exIn = (scope, label) => "(function(){var r=" + scope + ";if(!r)return false;var b=[].slice.call(r.querySelectorAll('button'))"
  + ".find(function(x){return (x.textContent||'').trim().indexOf(" + J(label) + ")===0&&!x.disabled;});if(!b)return false;b.click();return true;})()";
const MODAL = "[].slice.call(document.querySelectorAll('.st-modal')).pop()";
const exRowUse = (n) => "(function(){var li=[].slice.call(document.querySelectorAll('.st-vers li')).find(function(x){var b=x.querySelector('b');var t=(b&&b.textContent||'').trim();return t==='Version " + n + "'||(" + n + "===1&&t==='First try');});"
  + "if(!li)return false;var u=[].slice.call(li.querySelectorAll('button')).find(function(x){return (x.textContent||'').trim()==='Use as draft';});if(!u)return false;u.click();return true;})()";
// a row's own button, the row found by its "Version N" name (so: before it is renamed)
const exRowAct = (n, label) => "(function(){var li=[].slice.call(document.querySelectorAll('.st-vers li')).find(function(x){var b=x.querySelector('b');return b&&/^Version " + n + "$/.test((b.textContent||'').trim());});"
  + "if(!li)return false;var u=[].slice.call(li.querySelectorAll('button')).find(function(x){return (x.textContent||'').trim()===" + J(label) + ";});if(!u)return false;u.click();return true;})()";
const EX_ESC = "(function(){window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));return true;})()";
const EX_CTRL_S = "(function(){var e=new KeyboardEvent('keydown',{key:'s',ctrlKey:true,bubbles:true,cancelable:true});var i=document.querySelector('header input.st-name');(i||document.body).dispatchEvent(e);return e.defaultPrevented;})()";
const EX_ERRS = "(function(){return JSON.stringify(window.__ERRS||[]);})()";

/* ---- the checks ---- */
let fails = 0, checked = 0;
function ok(cond, name, seen) {
  checked++;
  if (cond) console.log('PASS ' + name);
  else { fails++; console.log('FAIL ' + name + (seen === undefined ? '' : ': ' + String(seen).slice(0, 300))); }
  return !!cond;
}
async function check(name, fn) {
  try { await fn(); ok(true, name); } catch (e) { ok(false, name, (e && e.message) || e); }
}
const want = (cond, why) => { if (!cond) throw new Error(why); };

const MODES = [
  { key: 'light', q: '&ui=light', view: { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false } },
  { key: 'dark', q: '&ui=dark', view: { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false } },
  { key: 'phone', q: '&ui=light', view: { width: 390, height: 844, deviceScaleFactor: 2, mobile: true } },
];
async function shot(tab, name) {
  if (!SHOTS) return;
  await cdp.send('Target.activateTarget', { targetId: tab.targetId });
  await sleep(250);
  const r = await cdp.send('Page.captureScreenshot', { format: 'png' }, tab.sid);
  fs.mkdirSync(SHOTS, { recursive: true });
  const f = path.join(SHOTS, name + '.png');
  fs.writeFileSync(f, Buffer.from(r.data, 'base64'));
  console.log('SHOT ' + f);
}
// the version the stand-in site holds as Scope's newest: what its chip should say once open
const newest = () => { const V = hub.versions.get('clock'); const nm = [...hub.ids.get('clock').entries()].filter((x) => x[1] === ID.v).map((x) => x[0])[0]; const L = V && V.get(nm); return L && L.list.length ? Math.max(...L.list.map((x) => x.n)) : 0; };
const ID = { v: null };
const SAVED = () => 'Saved · version ' + newest();
const base = () => 'http://127.0.0.1:' + server.address().port + '/studio/clock/';
const until = async (tab, what, expr, test, ms) => {
  let last;
  try { return await waitFor(what, ms || 30000, async () => { const v = last = await evalIn(tab.sid, expr); return test(v) ? (v === '' ? ' ' : v || true) : null; }); }
  catch (e) {
    throw new Error(e.message + ' (last seen: ' + JSON.stringify(last) + '; toast: ' + JSON.stringify(await evalIn(tab.sid, EX_TOAST).catch(() => '?'))
      + '; dialog: ' + JSON.stringify(await evalIn(tab.sid, EX_DIALOG).catch(() => '?')) + '; name: ' + JSON.stringify(await evalIn(tab.sid, EX_NAME).catch(() => '?')) + ')');
  }
};
async function openDesign(id, mode) {
  const tab = await openTab(base() + '?theme=' + id + mode.q, mode.view);
  await until(tab, 'the design open', EX_NAME, (v) => typeof v === 'string' && v.length > 0, 60000);
  await until(tab, 'the chip', EX_STATE, (v) => /^(Saved|Draft)/.test(v || ''), 30000);
  await sleep(1200);                 // as a person does: the journal anchors to the open before the first edit
  return tab;
}

(async () => {
  const report = JSON.parse(fs.readFileSync(path.join(EDITORS, 'editors.json'), 'utf8'));
  for (const r of (report.apps || []).filter((a) => a.status === 'ok')) bySlug[r.slug] = r;
  if (!bySlug.clock) { console.log('FAIL no clock editor in ' + EDITORS); process.exitCode = 1; return; }
  await new Promise((res) => server.listen(0, '127.0.0.1', res));
  const chrome = await launchChromium();
  chromeProc = chrome.proc; chromeDir = chrome.dir;
  let id = null;

  // ---- the design the scenarios use: "Scope", saved three times through the editor itself
  await check('a new clock design saved as “Scope”, then renamed and back: three versions', async () => {
    const tab = await openTab(base(), MODES[0].view);
    await waitFor('the start sheet', 60000, async () => await evalIn(tab.sid, EX_NEW) === true).catch(async (e) => {
      throw new Error(e.message + ' — the page said: ' + String(await evalIn(tab.sid, "(document.body&&document.body.innerText||'').replace(/\\s+/g,' ').slice(0,400)").catch(() => '?'))
        + ' — errors: ' + await evalIn(tab.sid, EX_ERRS).catch(() => '?'));
    });
    await until(tab, 'the chip on a new design', EX_STATE, (v) => /^Draft, not saved yet/.test(v || ''));
    want(await evalIn(tab.sid, exName('Scope')) === true, 'no name field');
    await sleep(900);
    want(await evalIn(tab.sid, EX_SAVE) === true, 'Save was off on a new design');
    await until(tab, 'Saved · version 1', EX_STATE, (v) => v === 'Saved · version 1');
    id = ID.v = hub.ids.get('clock') && hub.ids.get('clock').get('Scope');
    want(id && posts.some((u) => /design\/save\?app=clock&name=Scope&saveAs=1/.test(u)), 'the first save was not a saveAs: ' + posts.join(' '));
    want(await evalIn(tab.sid, exName('Scope night')) === true, 'no name field');
    await until(tab, 'a draft', EX_STATE, (v) => /^Draft, not saved yet/.test(v || ''));
    want(await evalIn(tab.sid, EX_SAVE) === true, 'Save was off on a draft');
    await until(tab, 'Saved · version 2', EX_STATE, (v) => v === 'Saved · version 2');
    want(hub.ids.get('clock').get('Scope night') === id && posts.some((u) => /name=Scope%20night&id=.*&rename=1/.test(u)), 'the renamed save was not this design renamed');
    want(await evalIn(tab.sid, exName('Scope')) === true, 'no name field');
    await until(tab, 'a draft', EX_STATE, (v) => /^Draft/.test(v || ''));
    want(await evalIn(tab.sid, EX_CTRL_S) === true, 'Ctrl+S was not the editor’s');
    await until(tab, 'Saved · version 3 by Ctrl+S', EX_STATE, (v) => v === 'Saved · version 3');
    want(JSON.parse(await evalIn(tab.sid, EX_ERRS)).length === 0, 'page errors: ' + await evalIn(tab.sid, EX_ERRS));
    await closeTab(tab);
  });
  if (!id) { console.log('FAIL no design to go on with'); process.exitCode = 1; return; }

  // ---- scenario 1: your private design
  for (const mode of MODES) {
    await check('1 · your private design (' + mode.key + '): Saved, a draft saved to this browser, the menu, Versions', async () => {
      const tab = await openDesign(id, mode);
      await until(tab, 'Saved · version N', EX_STATE, (v) => v === SAVED());
      want(await evalIn(tab.sid, EX_SAVE_LABEL) === 'off:Save', 'Save was not off with nothing to save');
      await shot(tab, '1-saved-' + mode.key);
      want(await evalIn(tab.sid, exName('Scope bright')) === true, 'no name field');
      const st = await until(tab, 'saved to this browser', EX_STATE, (v) => /^Draft, not saved yet · saved to this browser \d+ s ago$/.test(v || ''));
      want(await evalIn(tab.sid, EX_SAVE_LABEL) === 'Save', 'Save was off on a draft: ' + st);
      await shot(tab, '1-draft-' + mode.key);
      want(await evalIn(tab.sid, EX_CARET) === true, 'no arrow beside Save');
      const menu = await until(tab, 'the menu', EX_MENU, (v) => !!v);
      want(/^Save as new design…A new private design; this one isn’t touchedDiscard unsaved changesGo back to the last saved version$/.test(menu), 'the menu read: ' + menu);
      await shot(tab, '1-menu-' + mode.key);
      // Discard: back to "Scope", Saved · version 3, nothing renamed
      want(await evalIn(tab.sid, exIn("document.querySelector('.st-smenu')", 'Discard unsaved changes')) === true, 'no Discard in the menu');
      await until(tab, 'Saved after Discard', EX_STATE, (v) => v === SAVED());
      want(await evalIn(tab.sid, EX_NAME) === 'Scope' && !hub.ids.get('clock').has('Scope bright'), 'Discard left the name ' + await evalIn(tab.sid, EX_NAME));
      // Versions
      want(await evalIn(tab.sid, "(function(){var b=document.querySelector('header .st-vbtn');if(!b)return false;b.click();return true;})()") === true, 'no Versions button');
      const dl = await until(tab, 'the Versions dialog', EX_DIALOG, (v) => /^Versions of “Scope”/.test(v || '') && /pins used/.test(v || ''));
      want(new RegExp('Version ' + newest() + '\\s*\\(current\\)').test(dl) && /[0-9] of 9 pins used/.test(dl) && /Older versions are always kept\./.test(dl), 'the dialog read: ' + dl);
      await shot(tab, '1-versions-' + mode.key);
      if (mode.key === 'light') {
        // named and pinned versions: Rename inline (Enter keeps it) and Pin, in the dialog
        want(await evalIn(tab.sid, exRowAct(1, 'Rename')) === true, 'no Rename on version 1');
        want(await evalIn(tab.sid, "(function(){var i=document.querySelector('.st-vers .st-vren input');if(!i)return false;var set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;"
          + "set.call(i,'First try');i.dispatchEvent(new Event('input',{bubbles:true}));i.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));return true;})()") === true, 'no rename box');
        await until(tab, 'the name kept', EX_DIALOG, (v) => /First try/.test(v || '') && !/Version 1 /.test(v || ''));
        want(await evalIn(tab.sid, exRowAct(2, 'Pin')) === true, 'no Pin on version 2');
        const named = await until(tab, 'two pins', EX_DIALOG, (v) => /2 of 9 pins used/.test(v || ''));
        want(hub.versions.get('clock').get('Scope').list.filter((v) => v.pinned).map((v) => v.n).sort().join() === '1,2', 'the site holds pins on ' + named);
        await shot(tab, '1-versions-named-light');
        want(await evalIn(tab.sid, exRowUse(1)) === true, 'no Use as draft on version 1');
        await until(tab, 'Draft from version 1', EX_STATE, (v) => v === 'Draft from version 1, not saved yet');
        await shot(tab, '1-draft-from-version-light');
        want(await evalIn(tab.sid, EX_SAVE) === true, 'Save was off on a draft from a version');
        // the line comes before the background bake's own lines (BF9) take the toast
        await until(tab, 'the save’s line', EX_TOAST, (v) => /^Saved version 4 \(from version 1\); older versions are kept/.test(v || ''), 20000);
        await until(tab, 'Saved · version 4', EX_STATE, (v) => v === 'Saved · version 4');
        await shot(tab, '1-saved-from-version-light');
        // Save as new design…: the sheet, then Cancel
        want(await evalIn(tab.sid, EX_CARET) === true, 'no arrow');
        await until(tab, 'the menu', EX_MENU, (v) => !!v);
        want(await evalIn(tab.sid, exIn("document.querySelector('.st-smenu')", 'Save as new design')) === true, 'no Save as new design');
        const sh = await until(tab, 'the sheet', EX_DIALOG, (v) => /Save as new design/.test(v || '') && /isn’t touched/.test(v || ''));
        const sug = await evalIn(tab.sid, "(function(){var i=document.querySelector('.st-rename input');return i?i.value:null;})()");
        want(sug === 'Scope 2', 'the sheet suggested ' + sug + ' (' + sh + ')');
        await shot(tab, '1-save-as-new-light');
        want(await evalIn(tab.sid, exIn("document.querySelector('.st-rename')", 'Cancel')) === true, 'no Cancel on the sheet');
      } else await evalIn(tab.sid, exIn(MODAL, 'Close'));
      want(JSON.parse(await evalIn(tab.sid, EX_ERRS)).length === 0, 'page errors: ' + await evalIn(tab.sid, EX_ERRS));
      await closeTab(tab);
    });
  }

  // ---- scenario 2: a shared, locked design
  hub.locks.set(id, { locked: true, saves: 14, orbs: 9 });
  for (const mode of MODES) {
    await check('2 · a shared, locked design (' + mode.key + '): the banner at open, Save as new design…, Unlock and edit… asked', async () => {
      const tab = await openDesign(id, mode);
      const b = await until(tab, 'the banner', EX_BANNER, (v) => !!v);
      want(b.indexOf('Scope is shared and locked. 14 people saved it and it is on 9 orbs. To change it, edit a copy, or unlock it.') === 0, 'the banner read: ' + b);
      want(await evalIn(tab.sid, EX_SAVE_LABEL) === 'Save as new design…', 'Save read ' + await evalIn(tab.sid, EX_SAVE_LABEL));
      await shot(tab, '2-locked-' + mode.key);
      want(await evalIn(tab.sid, exIn("document.querySelector('.st-lockbar')", 'Unlock and edit')) === true, 'no Unlock and edit… in the banner');
      const cf = await until(tab, 'the unlock question', EX_DIALOG, (v) => /^Unlock “Scope”\?/.test(v || ''));
      want(/14 people saved this design and it is on 9 orbs\. Changes you save will reach them\./.test(cf) && /You can lock it again any time\./.test(cf), 'the question read: ' + cf);
      await shot(tab, '2-unlock-ask-' + mode.key);
      want(await evalIn(tab.sid, exIn(MODAL, 'Cancel')) === true, 'no Cancel');
      want(hub.locks.get(id).locked === true, 'Cancel unlocked it');
      if (mode.key === 'light') {
        want(await evalIn(tab.sid, "(function(){var b=document.querySelector('.st-lockbar .st-lockx');if(!b)return false;b.click();return true;})()") === true, 'no close on the banner');
        await until(tab, 'the banner closed', EX_BANNER, (v) => v === null);
        want(await evalIn(tab.sid, exName('Scope tried')) === true, 'no name field');
        await until(tab, 'a draft on the locked design', EX_STATE, (v) => /^Draft/.test(v || ''));
        want(await evalIn(tab.sid, EX_SAVE_LABEL) === 'Save as new design…', 'Save read ' + await evalIn(tab.sid, EX_SAVE_LABEL));
        await shot(tab, '2-banner-closed-light');
        await evalIn(tab.sid, EX_CARET); await until(tab, 'the menu', EX_MENU, (v) => !!v);
        want(await evalIn(tab.sid, exIn("document.querySelector('.st-smenu')", 'Discard unsaved changes')) === true, 'no Discard');
        await until(tab, 'Saved', EX_STATE, (v) => /^Saved/.test(v || ''));
      }
      await closeTab(tab);
    });
  }
  await check('2 · Edit a copy: “Scope 2”, private, the editor on it; Scope untouched', async () => {
    const tab = await openDesign(id, MODES[0]);
    await until(tab, 'the banner', EX_BANNER, (v) => !!v);
    const before = hub.servedOf('clock', 'Scope');
    want(await evalIn(tab.sid, exIn("document.querySelector('.st-lockbar')", 'Edit a copy')) === true, 'no Edit a copy');
    await until(tab, 'the copy open', EX_NAME, (v) => v === 'Scope 2');
    await until(tab, 'the copy saved', EX_STATE, (v) => v === 'Saved · version 1');
    want(await evalIn(tab.sid, EX_BANNER) === null && await evalIn(tab.sid, EX_SAVE_LABEL) === 'off:Save', 'the banner or Save stayed locked');
    want(hub.ids.get('clock').get('Scope 2') && hub.ids.get('clock').get('Scope 2') !== id && hub.servedOf('clock', 'Scope') === before, 'the copy was not a new design, or Scope changed');
    want(/You’re editing “Scope 2”, your private copy/.test(await evalIn(tab.sid, EX_TOAST)), 'the line read ' + await evalIn(tab.sid, EX_TOAST));
    await shot(tab, '2-edit-a-copy-light');
    await closeTab(tab);
  });
  await check('2 · Unlock and edit: the studio lock door, then Save is Save', async () => {
    const tab = await openDesign(id, MODES[0]);
    await until(tab, 'the banner', EX_BANNER, (v) => !!v);
    want(await evalIn(tab.sid, exIn("document.querySelector('.st-lockbar')", 'Unlock and edit')) === true, 'no Unlock and edit…');
    await until(tab, 'the unlock question', EX_DIALOG, (v) => /^Unlock “Scope”\?/.test(v || ''));
    want(await evalIn(tab.sid, exIn(MODAL, 'Unlock and edit')) === true, 'no yes');
    await until(tab, 'the banner gone', EX_BANNER, (v) => v === null);
    want(hub.locks.get(id).locked === false && posts.some((u) => /^\/studio-api\/design\/lock\?app=clock&id=/.test(u)), 'the lock door was not called');
    want(await evalIn(tab.sid, EX_SAVE_LABEL) === 'off:Save', 'Save read ' + await evalIn(tab.sid, EX_SAVE_LABEL));
    want(/Unlocked\. Save now updates Scope for everyone/.test(await evalIn(tab.sid, EX_TOAST)), 'the line read ' + await evalIn(tab.sid, EX_TOAST));
    await shot(tab, '2-unlocked-light');
    await closeTab(tab);
  });

  // ---- scenario 3: coming back to unsaved changes
  for (const mode of MODES) {
    await check('3 · coming back (' + mode.key + '): a reload asks, Keep editing them puts the changes back', async () => {
      let tab = await openDesign(id, mode);
      await until(tab, 'Saved', EX_STATE, (v) => /^Saved/.test(v || ''));
      want(await evalIn(tab.sid, exName('Scope night')) === true, 'no name field');
      await until(tab, 'saved to this browser', EX_STATE, (v) => /saved to this browser/.test(v || ''));
      await closeTab(tab);
      tab = await openDesign(id, mode);
      const q = await until(tab, 'the question', EX_DIALOG, (v) => /You have unsaved changes/.test(v || ''), 40000);
      want(/Changes to “Scope” from .+ aren’t saved yet: 1 change, renamed to “Scope night”\./.test(q) && /Discard them/.test(q) && /Keep editing them/.test(q), 'the question read: ' + q);
      await shot(tab, '3-coming-back-' + mode.key);
      if (mode.key === 'light') {
        want(await evalIn(tab.sid, exIn(MODAL, 'Keep editing them')) === true, 'no Keep editing them');
        await until(tab, 'the changes back', EX_NAME, (v) => v === 'Scope night');
        await until(tab, 'a draft', EX_STATE, (v) => /^Draft, not saved yet/.test(v || ''));
        await shot(tab, '3-kept-light');
      }
      // leave it clean for the next mode: discard what came back
      if (mode.key === 'light') {
        want(await evalIn(tab.sid, EX_CARET) === true, 'no arrow beside Save');
        await until(tab, 'the menu', EX_MENU, (v) => !!v);
        want(await evalIn(tab.sid, exIn("document.querySelector('.st-smenu')", 'Discard unsaved changes')) === true, 'no Discard');
      } else want(await evalIn(tab.sid, exIn(MODAL, 'Discard them')) === true, 'no Discard them');
      await until(tab, 'Saved again', EX_STATE, (v) => /^Saved/.test(v || ''));
      want(await evalIn(tab.sid, EX_NAME) === 'Scope', 'the name after discarding was ' + await evalIn(tab.sid, EX_NAME));
      await closeTab(tab);
    });
  }

  console.log(fails ? 'editor-save-live: ' + fails + ' FAILED of ' + checked : 'editor-save-live: all green (' + checked + ' checks)');
  process.exitCode = fails ? 1 : 0;
})().catch((e) => {
  console.log('FAIL threw: ' + ((e && e.stack) || e));
  process.exitCode = 1;
}).finally(() => {
  try { server.close(); } catch (e) { /* not listening */ }
  try { shutdown(chromeProc, chromeDir); } catch (e) { /* gone */ }
});
