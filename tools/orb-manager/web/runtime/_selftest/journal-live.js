#!/usr/bin/env node
// journal-live.js — the autosave journal live (clock-bench-phase1-design §3.6, P1-8c's live
// gate): a hub built from THIS tree on a temp library root, a seeded clock design, the real
// clock editor in headless Chromium. Window A edits through the editor's own controls, the
// hub's disk holds one step per edit, a reload asks "You have unsaved changes", Keep editing them
// gives back the very document (by hash), Undo walks back through a replayed step; window B
// opens the same entry, discards them, changes one thing and saves; A is told another window is changing it, a reload
// replays nothing onto B's save, and with the clear lost on purpose the anchor check refuses
// the replay and offers the steps as a new design. Screenshots and report.json land in DIR.
//
//   node journal-live.js [DIR]       (needs Go, Node and Chromium; make check-journal-live)
'use strict';
const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { spawn, spawnSync } = require('child_process');

const REPO = path.resolve(__dirname, '..', '..', '..', '..', '..');
const SHELF_THEME = path.join(REPO, 'tools', 'orb-manager', 'themes', 'skeleton.orbtheme');
const SHELF_CLOCK = path.join(REPO, 'tools', 'orb-manager', 'apps', 'clock.orbapp');
const GO_ROOT = path.join(REPO, 'tools', 'orb-manager');
const FLAGS = { chrome: process.env.CHROME || '' };
function say(s) { process.stderr.write(s + '\n'); }
// the gate's counter: every check names itself, a failure says what it saw
let nChecks = 0, nFails = 0;
function check(name, cond, seen) {
  nChecks++;
  if (!cond) { nFails++; say('FAIL ' + name + (seen === undefined ? '' : '  [' + String(seen).slice(0, 300) + ']')); }
  else if (process.env.VERBOSE) say('PASS ' + name);
  return !!cond;
}
function freePort() {
  return new Promise((res, rej) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => { const p = srv.address().port; srv.close(() => res(p)); });
    srv.on('error', rej);
  });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(name, ms, fn) {
  const t0 = Date.now();
  for (;;) {
    let v = null, err = null;
    try { v = await fn(); } catch (e) { err = e; }
    if (v) return v;
    if (Date.now() - t0 > ms) throw new Error('waited ' + (ms / 1000) + 's for ' + name + (err ? ': ' + err.message : ''));
    await sleep(150);
  }
}
function spawnLogged(cmd, args, opts) {
  const out = fs.openSync(opts.log, 'a');
  const p = spawn(cmd, args, {
    cwd: opts.cwd || REPO, env: opts.env || process.env, stdio: ['ignore', out, out], detached: true,
  });
  fs.closeSync(out);
  return { proc: p, kill() { try { process.kill(-p.pid, 'SIGKILL'); } catch (e) { /* reaped */ } } };
}
function spawnSync3(cmd, args, cwd) {
  return spawnSync(cmd, args, { cwd: cwd || REPO, encoding: 'utf8' });
}

// ---------- designFile, ported from designs.go so the seed lands where the hub would file it ----------
// A name's file is a readable stem plus a hash of the EXACT name: two names that fold to one
// stem never share a file, and the same name always lands on the same one. This port must
// match the Go byte for byte — a seeded draft must be the file the hub itself would have
// written for that name, or a save-over would create a SECOND entry and the probe would be
// lying about the owner's situation.
function designFile(name) {
  const lower = String(name).toLowerCase();   // Go strings.ToLower, then a rune walk
  let s = '', dash = false;
  for (const r of lower) {                     // JS for..of walks code points, like Go range-over-runes
    const isAl = (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9');
    if (isAl) { s += r; dash = false; }
    else if (!dash && s.length > 0) { s += '-'; dash = true; }
    if (s.length >= 40) break;                 // Go breaks AFTER writing, on the builder's byte length
  }
  let stem = s.replace(/^-+/, '').replace(/-+$/, '');   // Go strings.Trim(s, "-")
  if (stem === '') stem = 'design';
  const h = crypto.createHash('sha256').update(name, 'utf8').digest();   // sha256 of the raw name
  return stem + '-' + h.subarray(0, 4).toString('hex') + '.orbdesign';
}

// The clock design's real shape, read out of the shipped Skeleton default exactly the way
// editor-origin-live.js reads its draftDoc: the .orbtheme container's design section (header
// words 29/30/31 are its offset, size and CRC). This is the document the hub files, so a
// seeded draft is one the owner could really have made.
const W_DESIGN_OFF = 29, W_DESIGN_SIZE = 30;
function shelfDesignDoc() {
  const b = fs.readFileSync(SHELF_THEME);
  const w = (i) => b.readUInt32LE(i * 4);
  if (w(0) !== 0x474f5254 || w(1) !== 3) throw new Error('seed: skeleton.orbtheme is not a FORMAT 3 container');
  const off = w(W_DESIGN_OFF), size = w(W_DESIGN_SIZE);
  if (size === 0) throw new Error('seed: skeleton.orbtheme carries no design to clone');
  const doc = JSON.parse(b.subarray(off, off + size).toString('utf8'));
  if (doc.format !== 'wc-design') throw new Error('seed: skeleton design is not a wc-design document');
  return doc;
}

// seedDesignFiles writes each probe design into the library's designs folder as the hub would
// have filed it: the file the name's designFile names, a copy of the clock's real design whose
// saved.name (and themeName, the field the editor opens it under) is the probe name. The hub
// creates designs/<app> beside the writable themes dir on its first save; we make it by hand
// before the hub starts, so an owner meeting these designs finds them already sitting there.
// ---------- CDP over the platform WebSocket (no npm, no puppeteer), per the live gate ----------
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

// Driver tracks every attached target and, on the two write doors the probe cares about, the
// request that reached them and the answer the hub gave. Bodies are pulled at responseReceived
// while the request is still in the Network buffer.
class Driver {
  constructor(cdp, edPort) {
    this.cdp = cdp; this.edPort = edPort;
    this.sessions = new Map();      // sessionId -> {type,url}
    this.requests = [];             // captured /api/design/save and /api/library/keep
    this.reqUrl = new Map();        // requestId -> {url, sessionId}
    this.pendingBody = new Map();   // requestId -> record awaiting its answer body
    this.mainSession = null;
    cdp.on((m) => this._event(m));
  }
  async start() {
    await this.cdp.send('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: false, flatten: true });
  }
  _isProbeUrl(u) { return /\/api\/(design\/save|library\/keep|library\/journal)/.test(u); }
  _event(m) {
    if (m.method === 'Target.attachedToTarget') {
      const { sessionId, targetInfo } = m.params;
      this.sessions.set(sessionId, { type: targetInfo.type, url: targetInfo.url, targetId: targetInfo.targetId });
      this.cdp.send('Runtime.enable', {}, sessionId).catch(() => {});
      this.cdp.send('Network.enable', {}, sessionId).catch(() => {});
      this.cdp.send('Network.setCacheDisabled', { cacheDisabled: true }, sessionId).catch(() => {});
    } else if (m.method === 'Target.detachedFromTarget') {
      this.sessions.delete(m.params.sessionId);
    } else if (m.method === 'Target.targetInfoChanged') {
      const info = this.sessions.get(m.params.sessionId);
      if (info && m.params.targetInfo) { info.url = m.params.targetInfo.url; info.type = m.params.targetInfo.type; }
    } else if (m.method === 'Network.requestWillBeSent') {
      const url = (m.params.request && m.params.request.url) || '';
      const sid = m.sessionId || '';
      this.reqUrl.set(m.params.requestId, { url, sessionId: sid });
      if (this._isProbeUrl(url)) {
        const rec = { url, method: (m.params.request && m.params.request.method) || '',
          postData: (m.params.request && m.params.request.postData) || null,
          status: null, responseBody: null, at: Date.now() };
        this.requests.push(rec);
        this.pendingBody.set(m.params.requestId, rec);
      }
    } else if (m.method === 'Network.responseReceived') {
      const info = this.reqUrl.get(m.params.requestId);
      const rec = this.pendingBody.get(m.params.requestId);
      if (!rec) return;
      rec.status = m.params.response.status;
      this.cdp.send('Network.getResponseBody', { requestId: m.params.requestId }, (info && info.sessionId) || undefined)
        .then((r) => { rec.responseBody = r && r.body != null ? (r.base64Encoded ? '<binary>' : r.body) : null; })
        .catch((e) => { rec.responseBody = '<unreadable: ' + e.message + '>'; })
        .finally(() => this.pendingBody.delete(m.params.requestId));
    }
  }
  async openFirstPage(url) {
    const s = await waitFor('first page session', 20000, async () => {
      for (const [sid, info] of this.sessions) if (info.type === 'page') return sid;
      await sleep(100); return null;
    });
    this.mainSession = s;
    await this.cdp.send('Page.enable', {}, s);
    await this.cdp.send('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: false, flatten: true }, s);
    await this.cdp.send('Page.navigate', { url }, s);
    return s;
  }
  evalIn(sessionId, expression) {
    return this.cdp.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sessionId)
      .then((r) => {
        if (r.exceptionDetails) {
          const d = r.exceptionDetails;
          throw new Error('page threw: ' + ((d.exception && d.exception.description) || d.text).slice(0, 300));
        }
        return r.result.value;
      });
  }
  async newTab(url) {
    const t = await this.cdp.send('Target.createTarget', { url });
    const s = await waitFor('tab session for ' + url, 20000, async () => {
      // by the target this call made: a tab's url in the attach record can lag its navigations
      for (const [sid, info] of this.sessions) if (info.type === 'page' && info.targetId === t.targetId) return sid;
      await sleep(100); return null;
    });
    return { targetId: t.targetId, sessionId: s };
  }
  async screenshot(sessionId, outPath) {
    const r = await this.cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true }, sessionId);
    const buf = Buffer.from(r.data, 'base64');
    fs.writeFileSync(outPath, buf);
    return buf.length;
  }
}

async function launchChromium(profileDir, logFile) {
  const exe = chromePath();
  if (!exe) throw new Error('no Chromium found (set --chrome or $CHROME)');
  const args = [
    '--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
    '--disable-background-networking', '--disable-component-update', '--no-first-run',
    '--disable-extensions', '--mute-audio',
    '--host-resolver-rules=MAP *.localhost 127.0.0.1',
    '--user-data-dir=' + profileDir, '--remote-debugging-port=0',
  ];
  const p = spawnLogged(exe, args, { log: logFile });
  const portFile = path.join(profileDir, 'DevToolsActivePort');
  const port = Number(await waitFor('DevToolsActivePort', 20000, async () => {
    try { const s = fs.readFileSync(portFile, 'utf8').split('\n')[0].trim(); return /^\d+$/.test(s) ? s : null; } catch (e) { return null; }
  }));
  return { proc: p, port };
}
function chromePath() {
  const named = FLAGS.chrome;
  if (named) return fs.existsSync(named) ? named : null;
  for (const c of ['chromium', 'chromium-browser', 'google-chrome', 'chrome']) {
    for (const dir of (process.env.PATH || '').split(path.delimiter)) {
      if (dir && fs.existsSync(path.join(dir, c))) return path.join(dir, c);
    }
  }
  return null;
}

function clickByTextExpr(selector, src, flags) {
  return '(function(){var bs=[].slice.call(document.querySelectorAll(' + JSON.stringify(selector) + '));' +
    'var rx=new RegExp(' + JSON.stringify(src) + ', ' + JSON.stringify(flags || '') + ');' +
    'var m=bs.filter(function(x){return rx.test(x.textContent);})[0];' +
    'if(!m)return "no-button";m.click();return "clicked";})()';
}
async function editorReady(driver, edPort, contains, ms) {
  const isClock = (h) => !!h && h.startsWith('http://clock.localhost:' + edPort);
  return waitFor('editor session ' + contains, ms || 90000, async () => {
    for (const [sid, info] of driver.sessions) {
      if (info.type !== 'iframe' && info.type !== 'page') continue;
      const href = await driver.evalIn(sid, 'location.href').catch(() => null);
      if (!isClock(href)) continue;
      if (contains && href.indexOf(contains) < 0) continue;
      const done = await driver.evalIn(sid, 'document.readyState === "complete" ? "done" : null').catch(() => null);
      if (done) return sid;
    }
    await sleep(150); return null;
  });
}
// hookSession opens the very URL the hub just framed, as its own top-level tab, and installs
// the session seam (host.js calls window.GorbRunner(session) at mount — the seam check-migrations
// uses) at document start. A cross-origin iframe is a flattened session we can read but the
// Page domain's document-start injection is top-level-only; the same document at the same
// origin, loaded standalone, is the honest place to drive an edit. Everything the Edit press
// chose — origin, token, entry — stays the editor's own.
async function httpJSON(url, ms) {
  const r = await fetch(url, { signal: AbortSignal.timeout(ms || 5000) });
  const t = await r.text();
  let j = null; try { j = JSON.parse(t); } catch (e) { /* raw below */ }
  if (!j) throw new Error(url + ' answered ' + r.status + ': ' + t.slice(0, 160));
  return { status: r.status, env: j };
}
// ---------- the journal live check (clock-bench-phase1-design §3.6, P1-8c's live gate) ----------
// The page is driven in a top-level tab of the editor's own URL. The session is reached by a
// wrapper on OrbTheme.session installed at document start (window.__SESS collects every session
// made), never window.GorbRunner: that seam is the migration runner's, which never journals.
const WRAP = 'window.OrbTheme={};(function(){var real=null;Object.defineProperty(window.OrbTheme,"session",{configurable:true,' +
  'get:function(){return real&&function(h){var a=real(h);(window.__SESS=window.__SESS||[]).push(a);return a;};},set:function(v){real=v;}});})();';
// the session that keeps the journal (the hosted page's; the clock class makes one of its own that never boots)
const SES = '(window.__SESS||[]).filter(function(s){return s.journal&&s.journal();})[0]';
// the design on screen as the journal hashes it: content with art, its canonical text, sha256 in the page
const DOCHASH = '(async function(){var s=' + SES + ';if(!s)return null;var d=await s.doc(true);delete d.made;' +
  'var t=s.journalPatch.canon(JSON.parse(JSON.stringify(d)));var b=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(t));' +
  'return Array.from(new Uint8Array(b)).map(function(x){return(x<16?"0":"")+x.toString(16);}).join("");})()';
const STATE = '(function(){var s=' + SES + ';var j=s&&s.journal();var st=s&&s.journalStatus();' +
  'var m=document.querySelector(".st-journal");' +
  'return JSON.stringify({steps:j?j.steps.length:null,written:j?j.ver===j.written:null,name:j?j.name:null,status:st,undo:s?s.undoStack.length:null,' +
  'offer:m?{title:m.querySelector(".st-mtitle").textContent,body:m.querySelector(".st-mbody").textContent,buttons:[].slice.call(m.querySelectorAll("button")).map(function(b){return b.textContent;})}:null,' +
  'top:(document.querySelector(".st-state")||{}).textContent||null,search:location.search});})()';
async function stateOf(driver, sid) { return JSON.parse(await driver.evalIn(sid, STATE)); }
async function offerPress(driver, sid, label) {
  return driver.evalIn(sid, '(function(){var m=document.querySelector(".st-journal");if(!m)return "no-offer";' +
    'var b=[].slice.call(m.querySelectorAll("button")).find(function(x){return x.textContent===' + JSON.stringify(label) + '});' +
    'if(!b)return "no-button";b.click();return "clicked";})()');
}
// one edit an owner makes: a chip, a swatch or a card in the step's own pane, not the one that is on
async function editOnce(driver, sid, k) {
  return driver.evalIn(sid, '(function(){var bs=[].slice.call(document.querySelectorAll(".st-right .ui-chips button, .st-right .wc-cards button")).filter(function(b){return !/(^|\\s)on(\\s|$)/.test(b.className)&&!b.disabled&&b.offsetParent;});' +
    'if(!bs.length)return "none";var b=bs[' + k + '%bs.length];b.click();return b.textContent;})()');
}
async function stepTab(driver, sid, label) {
  return driver.evalIn(sid, '(function(){var b=[].slice.call(document.querySelectorAll(".st-steps button")).find(function(x){return x.textContent.trim()===' + JSON.stringify(label) + '});if(!b)return "no-tab";b.click();return "clicked";})()');
}
async function openTab(driver, href) {
  const tab = await driver.newTab('about:blank');
  await driver.cdp.send('Page.enable', {}, tab.sessionId);
  await driver.cdp.send('Page.addScriptToEvaluateOnNewDocument', { source: WRAP }, tab.sessionId);
  await driver.cdp.send('Page.navigate', { url: href }, tab.sessionId);
  return tab;
}
async function sessionOf(driver, href, not) {
  return waitFor('editor tab ' + href, 90000, async () => {
    for (const [s2, info] of driver.sessions) {
      if (info.type !== 'page' || (not || []).indexOf(s2) >= 0) continue;
      const ok = await driver.evalIn(s2, 'location.origin+location.pathname===' + JSON.stringify(href.split('?')[0]) + '&&document.readyState==="complete"&&!!(' + SES + ')').catch(() => null);
      if (ok) return s2;
    }
    await sleep(200); return null;
  });
}
// a reload of the tab, and the editor back up in it (the same target keeps its session)
async function reload(driver, sid) {
  await driver.cdp.send('Page.reload', { ignoreCache: true }, sid);
  await sleep(1500);
  await waitFor('editor back after reload', 90000, async () => (await driver.evalIn(sid, 'document.readyState==="complete"&&!!(' + SES + ')').catch(() => null)));
  return sid;
}
async function shot(driver, sid, name, report) {
  const p = path.join(OUT, name + '.png');
  await driver.screenshot(sid, p);
  report.screenshots.push(p);
}

const OUT = path.resolve(process.argv[2] || './.journal-live');
async function main() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'orb-journal-'));
  const dirs = { home: path.join(tmp, 'home'), apps: path.join(tmp, 'apps'), themes: path.join(tmp, 'themes'), bin: path.join(tmp, 'bin'), profile: path.join(tmp, 'profile'), logs: path.join(OUT, 'logs') };
  for (const d of Object.values(dirs)) fs.mkdirSync(d, { recursive: true });
  fs.mkdirSync(path.join(dirs.home, '.config'), { recursive: true });
  const children = []; let cdp = null, browser = null;
  const killAll = () => { if (cdp) cdp.close(); if (browser) browser.proc.kill(); for (const c of children) c.kill(); fs.rmSync(tmp, { recursive: true, force: true }); };
  const report = { generated: new Date().toISOString(), screenshots: [], steps: [], hashes: [] };
  const note = (k, v) => { report.steps.push({ k, v }); say('  ' + k + ': ' + (typeof v === 'string' ? v : JSON.stringify(v)).slice(0, 300)); };
  try {
    say('journal-live: building hub and orbfake from this tree (go)…');
    for (const [out, pkg] of [['orb-manager', '.'], ['orbfake', './cmd/orbfake']]) {
      const r = spawnSync3(process.env.GO || 'go', ['build', '-o', path.join(dirs.bin, out), pkg], GO_ROOT);
      if (r.status !== 0) throw new Error('go build ' + pkg + ': ' + String(r.stderr || r.error || '').slice(0, 400));
    }
    fs.copyFileSync(SHELF_CLOCK, path.join(dirs.apps, 'clock.orbapp'));
    const designsDir = path.join(path.dirname(dirs.themes), 'designs', 'clock');
    fs.mkdirSync(designsDir, { recursive: true });
    const seedDoc = shelfDesignDoc(); seedDoc.themeName = 'Sectional'; seedDoc.saved = { name: 'Sectional', at: Date.now() };
    fs.writeFileSync(path.join(designsDir, designFile('Sectional')), JSON.stringify(seedDoc));
    const ctlPort = await freePort(), edPort = await freePort(), fakePort = await freePort();
    children.push(spawnLogged(path.join(dirs.bin, 'orbfake'), ['-addr', '127.0.0.1:' + fakePort, '-fw', 'v1.2.30'], { log: path.join(dirs.logs, 'orbfake.log') }));
    const hub = spawnLogged(path.join(dirs.bin, 'orb-manager'), ['-no-window', '-addr', '127.0.0.1:' + ctlPort, '-editor-addr', '127.0.0.1:' + edPort,
      '-orb-port', String(fakePort), '-library-apps', dirs.apps, '-library-themes', dirs.themes, '-no-autoinstall', '-probe-cables=false'],
      { log: path.join(dirs.logs, 'hub.log'), env: Object.assign({}, process.env, { HOME: dirs.home, XDG_CONFIG_HOME: path.join(dirs.home, '.config') }) });
    children.push(hub);
    note('hub pid', String(hub.proc.pid));
    await waitFor('orbfake status', 40000, () => httpJSON('http://127.0.0.1:' + fakePort + '/api/v1/status', 2000).catch(() => null));
    const indexHtml = await waitFor('hub index', 40000, async () => { const r = await fetch('http://127.0.0.1:' + ctlPort + '/', { signal: AbortSignal.timeout(2000) }).catch(() => null); return r && r.ok ? r.text() : null; });
    const token = (indexHtml.match(/window\.__ORB_TOKEN__ = "([^"]+)"/) || [])[1];
    const api = async (p, opts) => {
      const r = await fetch('http://127.0.0.1:' + ctlPort + p, Object.assign({ signal: AbortSignal.timeout(60000) }, opts || {}, { headers: Object.assign({ 'X-Orb-Token': token }, (opts || {}).headers || {}) }));
      const t = await r.text(); let j = null; try { j = JSON.parse(t); } catch (e) { /* raw */ } return { status: r.status, env: j, text: t };
    };
    const journal = async () => (await api('/api/library/journal?app=clock&name=Sectional&head=1')).env.data;
    const add = await api('/api/orb/add', { method: 'POST', body: JSON.stringify({ ip: '127.0.0.1' }), headers: { 'Content-Type': 'application/json' } });
    if (!add.env || add.env.ok !== true) throw new Error('adopt: ' + add.text.slice(0, 200));
    await api('/api/library/install?ip=127.0.0.1&only=clock', { method: 'POST' });

    browser = await launchChromium(dirs.profile, path.join(dirs.logs, 'chrome.log'));
    note('chromium pid', String(browser.proc.proc.pid));
    const version = await httpJSON('http://127.0.0.1:' + browser.port + '/json/version', 5000);
    cdp = new CDP(version.env.webSocketDebuggerUrl); await cdp.open;
    const driver = new Driver(cdp, edPort); await driver.start(); globalThis.__driver = driver;
    const page = await driver.openFirstPage('http://127.0.0.1:' + ctlPort + '/');
    await waitFor('hub page', 30000, async () => await driver.evalIn(page, '!!window.editorFrameSrc && !!window.loadThemes').catch(() => null));
    await driver.evalIn(page, 'loadThemes("127.0.0.1")').catch(() => null);
    const press = await waitFor('Edit Sectional', 30000, async () => (await driver.evalIn(page, '(function(){var row=(typeof themeAppsRows!=="undefined"?themeAppsRows:[]).find(function(a){return a.slug==="clock"});if(!row)return null;openThemeEditor(row,{entry:"Sectional"});return "clicked";})()').catch(() => null)));
    note('Themes-tab Edit', press);
    const framed = await editorReady(driver, edPort, 'entry=Sectional');
    const href = await driver.evalIn(framed, 'location.href');
    await driver.evalIn(page, '(function(){var f=document.querySelector("iframe");if(f)f.remove();})()').catch(() => null);   // one window on the entry
    await sleep(500);

    // ---- window A: edit, wait, see the journal on the hub's disk
    await openTab(driver, href);
    const A = await sessionOf(driver, href);
    await waitFor('A opened Sectional', 60000, async () => (await driver.evalIn(A, SES + '.doc(false).then(function(d){return d.themeName==="Sectional";})').catch(() => null)));
    await sleep(1500);
    const h0 = await driver.evalIn(A, DOCHASH);
    report.hashes.push(h0);
    let n = 0;
    for (const tab of ['Dial', 'Finish', 'Movement', 'Parts']) {
      check('step tab ' + tab, (await stepTab(driver, A, tab)) === 'clicked');
      await sleep(900);
      if (process.env.DUMP) note('controls on ' + tab, await driver.evalIn(A, '(function(){return [].slice.call(document.querySelectorAll(".st-right button, .st-right select, .st-right input")).slice(0,40).map(function(b){return b.tagName+"."+b.className+"|"+(b.parentNode&&b.parentNode.className)+"|"+String(b.textContent||b.value).slice(0,20);}).join(" ; ");})()'));
      for (let k = 0; k < 4; k++) {
        const what = await editOnce(driver, A, k * 3 + n);
        await sleep(1100);
        const h = await driver.evalIn(A, DOCHASH);
        if (what !== 'none' && h !== report.hashes[report.hashes.length - 1]) { report.hashes.push(h); n++; }
      }
    }
    note('edits that changed the design', n);
    check('at least 8 real edits made through the editor', n >= 8, n);
    await sleep(4000);
    const sa = await stateOf(driver, A);
    note('A after edits', sa);
    check('the address names the entry (?entry=Sectional)', /entry=Sectional/.test(sa.search), sa.search);
    check('the top bar says “Unsaved changes kept”', sa.top === 'Unsaved changes kept', sa.top);
    const j1 = await journal();
    note('hub journal head', j1);
    // the journal holds the history's steps: a control that changes the document without being a
    // history step (a preview light) is no step of either, and rides in the next step's patch, so
    // the count is the session's, the hub's equal to it, and a real number of edits behind it
    check('the hub holds the journal the page wrote', j1.steps === sa.steps && sa.steps >= 8 && sa.steps <= n, j1.steps + ' / ' + sa.steps + ' / ' + n);
    const N = sa.steps;
    check('nothing of it in the browser’s storage', (await driver.evalIn(A, 'Object.keys(localStorage).concat(Object.keys(sessionStorage)).filter(function(k){return /journal|wc\\.session/.test(k);}).length')) === 0);
    await shot(driver, A, '1-edited', report);
    const before = await driver.evalIn(A, DOCHASH);

    // ---- reload: the offer, Restore, the same document, Undo walks back
    const A2 = await reload(driver, A);
    const offer = await waitFor('restore offer', 60000, async () => { const s = await stateOf(driver, A2).catch(() => null); return s && s.offer ? s : null; });
    note('offer after reload', offer.offer);
    // the save flow's coming back (docs/specs/editor-save-design.md §2.5)
    check('the reload asks “Changes to “Sectional” from … aren’t saved yet: ' + N + ' changes.”', new RegExp('^Changes to “Sectional” from .+ aren’t saved yet: ' + N + ' changes\\.$').test(offer.offer.body), offer.offer.body);
    await shot(driver, A2, '2-restore-offer', report);
    check('Keep editing them pressed', (await offerPress(driver, A2, 'Keep editing them')) === 'clicked');
    await sleep(3500);
    const after = await driver.evalIn(A2, DOCHASH);
    const sr = await stateOf(driver, A2);
    note('A after Keep editing them', sr);
    check('restored: the very document that was on screen, by hash', after === before, after + ' vs ' + before);
    check('the replayed steps are the undo stack', sr.undo === Math.min(N, 100) && sr.steps === N, JSON.stringify(sr));
    await shot(driver, A2, '3-restored', report);
    await driver.evalIn(A2, '(function(){var b=[].slice.call(document.querySelectorAll("button")).find(function(x){return x.textContent==="↶";});b.click();})()');
    await sleep(3500);
    const undone = await driver.evalIn(A2, DOCHASH);
    const su = await stateOf(driver, A2);
    note('A after one Undo', su);
    check('Undo after the restore opens the step before: the document of edit ' + (n - 1), undone === report.hashes[n - 1], undone + ' vs ' + report.hashes[n - 1]);
    check('and the journal walks back with it', su.steps === N - 1, su.steps);
    await shot(driver, A2, '4-undone', report);
    await sleep(3000);
    const j2 = await journal();
    check('the hub journal follows: ' + (N - 1) + ' steps', j2.steps === N - 1, j2.steps);

    // ---- a mismatch: a second window saves the entry; window A's steps are never replayed onto it
    const keep = path.join(tmp, 'journal-copy');
    fs.cpSync(path.join(designsDir, designFile('Sectional').replace('.orbdesign', '.journal')), keep, { recursive: true });
    await openTab(driver, href);
    const B = await sessionOf(driver, href, [A]);
    const ob = await waitFor('B offer', 60000, async () => { const s = await stateOf(driver, B).catch(() => null); return s && s.offer ? s : null; });
    check('window B, opening the same entry, is offered the steps too', /aren’t saved yet/.test(ob.offer.body), ob.offer.body);
    check('B discards them', (await offerPress(driver, B, 'Discard them')) === 'clicked');
    await sleep(1500);
    // the save flow: a design with nothing changed has nothing to save, so B changes one thing first
    await stepTab(driver, B, 'Dial'); await sleep(600);
    await editOnce(driver, B, 3); await sleep(1500);
    check('B presses Save', (await driver.evalIn(B, clickByTextExpr('header button.st-save', '^Save$'))) === 'clicked');
    await sleep(3000);
    const bSaved = await driver.evalIn(B, DOCHASH);
    const j3 = await journal();
    note('hub journal after B saved', j3);
    check('B’s save ended the journal in the same request (no steps, jrev moved on)', j3.steps === 0 && j3.journal === null && j3.jrev > j2.jrev, JSON.stringify(j3));
    // A's next edit is refused: one writer
    await driver.cdp.send('Page.bringToFront', {}, A2);   // a background tab's timers are throttled
    await stepTab(driver, A2, 'Dial'); await sleep(600);
    await editOnce(driver, A2, 5);
    const sx = await waitFor('A told', 20000, async () => { const x = await stateOf(driver, A2); return /another window/.test(x.top || '') ? x : null; }).catch(async () => stateOf(driver, A2));
    note('A after its next edit', sx);
    check('window A is told “Sectional” is being changed in another window, its work kept on screen', /being changed in another window/.test(sx.top || ''), sx.top);
    await shot(driver, A2, '5-other-window', report);
    // reload A: nothing to replay, the entry B saved is what opens
    const A3 = await reload(driver, A2);
    await sleep(5000);
    const s3 = await stateOf(driver, A3);
    const a3h = await driver.evalIn(A3, DOCHASH);
    note('A after reload, post-save', s3);
    check('after B’s save a reload of A offers nothing and shows B’s save', !s3.offer && a3h === bSaved, JSON.stringify(s3.offer) + ' ' + a3h + ' vs ' + bSaved);
    // the clear lost (the journal copied back as it was): the anchor check refuses the replay
    const jd = path.join(designsDir, designFile('Sectional').replace('.orbdesign', '.journal'));
    fs.rmSync(jd, { recursive: true, force: true }); fs.cpSync(keep, jd, { recursive: true });
    const A4 = await reload(driver, A3);
    const o4 = await waitFor('mismatch offer', 60000, async () => { const s = await stateOf(driver, A4).catch(() => null); return s && s.offer ? s : null; });
    note('offer with the clear lost', o4.offer);
    check('a journal over another save: ““Sectional” was saved elsewhere after these ' + (N - 1) + ' steps were made”, no Restore onto it',
      /saved elsewhere after these/.test(o4.offer.body) && o4.offer.buttons.indexOf('Restore') < 0 && o4.offer.buttons.indexOf('Open them as a new design') >= 0, JSON.stringify(o4.offer));
    await shot(driver, A4, '6-saved-elsewhere', report);
    const a4h = await driver.evalIn(A4, DOCHASH);
    check('until answered the saved entry is on screen, not the steps', a4h === bSaved, a4h);
    check('Open them as a new design', (await offerPress(driver, A4, 'Open them as a new design')) === 'clicked');
    await sleep(4000);
    const s4 = await stateOf(driver, A4);
    const nm = await driver.evalIn(A4, SES + '.doc(false).then(function(d){return d.themeName;})');
    note('A after Open them as a new design', { state: s4, name: nm });
    check('opened as a new design named “Sectional (unsaved changes)”, journaling into the unsaved slot', nm === 'Sectional (unsaved changes)' && s4.name === '', nm + ' ' + JSON.stringify(s4));
    await sleep(3500);
    const slot = (await api('/api/library/journal?app=clock&head=1')).env.data;
    const ent = (await api('/api/library/journal?app=clock&name=Sectional&head=1')).env.data;
    check('the steps now sit in the unsaved slot, the entry’s journal is gone, the entry is B’s save',
      slot.steps >= N - 1 && ent.steps === 0, JSON.stringify({ slot: slot.steps, entry: ent.steps }));
    await shot(driver, A4, '7-as-new-design', report);
    const entries = (await api('/api/library/entries?app=clock')).env.data;
    check('the library still holds one entry: journals are never entries', entries.length === 1, entries.map((e) => e.name).join());

    report.checks = { total: nChecks, failed: nFails };
    fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(report, null, 2) + '\n');
    killAll();
    say('journal-live: ' + (nChecks - nFails) + '/' + nChecks + ' passed; evidence in ' + OUT);
    process.exit(nFails === 0 && nChecks >= 20 ? 0 : 1);
  } catch (e) {
    report.error = String((e && e.stack) || e);
    // what each tab shows, for the report
    try {
      report.tabs = [];
      for (const [sid, info] of (globalThis.__driver ? globalThis.__driver.sessions : [])) {
        const ev = (x) => Promise.race([globalThis.__driver.evalIn(sid, x).catch((e) => 'threw ' + e.message), sleep(3000).then(() => 'no answer')]);
        report.tabs.push({ sid, type: info.type, url: info.url, href: await ev('location.href'), ready: await ev('document.readyState'),
          ses: await ev('JSON.stringify((window.__SESS||[]).map(function(s){return !!(s.journal&&s.journal());}))'),
          text: await ev('String(document.body&&document.body.innerText).slice(0,300)') });
      }
      say(JSON.stringify(report.tabs).slice(0, 2000));
    } catch (w) { /* best effort */ }
    try { fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(report, null, 2) + '\n'); } catch (w) { /* best effort */ }
    say('journal-live failed: ' + report.error);
    killAll();
    process.exit(1);
  }
}
main();
