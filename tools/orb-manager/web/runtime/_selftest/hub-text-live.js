#!/usr/bin/env node
// hub-text-live.js — Orb Manager's words snapshot (clock-bench-phase1-design P1-11a, P1-11b):
// every text Orb Manager's own page draws, captured from a live hub in headless Chromium,
// held equal to a list captured before its words moved into web/words.en.js.
//
//   node hub-text-live.js --write <file> [--tree <dir>]   capture (two tours; a string only one
//                                                         tour drew, a time or a count, is dropped)
//   node hub-text-live.js --check <file>                  capture again (two tours) and compare
//   … --shots <dir>                                       also a screenshot after each step of the first tour
//
// It builds the hub and the bench fake orb from the tree (go), seeds the clock on the app shelf,
// Skeleton on the theme shelf and a library draft, adopts the fake orb, and drives the page over
// CDP through the manage view, the Add by IP dialog, the orb's four faces (Orb settings,
// Firmware, Apps, Themes) and their dialogs (Reset, Flash firmware), waiting for a face whose
// card line repaints as its reads land to finish reading, and then to hold still, before the
// next look. The Location, Wi-Fi
// and Pairing faces are gone from the hub (7cb2a755: the orb serves its own settings page), so
// their words are the orb's page's, not this file's. A preload records every text the page shows:
// each text node and each title,
// placeholder, aria-label and alt as it lands in the document (parsed, appended or set later,
// hidden dialogs included), every textContent the code sets, and what alert/confirm/prompt are
// given. Whitespace is collapsed as the browser draws it; the hub's and the fake orb's ports read
// as <ctl>, <ed> and <orb>, and a release's build stamp (v1.8.4+45363e9) as v1.8.4+<build>: the
// seeds and the built-in firmware are the tree's, and a repack changes the stamp, not a word;
// an age in seconds (a tile's "22s") reads as <n>s, since how long the tour took is not a word.
// The tree's version (v1.9.15) reads as v<ver>, and a firmware image's byte counts and sha256 as
// <n> B and <sha>: a version bump or a rebuild changes those, not a word.
// Exits 0 only when nothing was lost and nothing is new.
'use strict';
const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');
const { spawn, spawnSync } = require('child_process');

const args = process.argv.slice(2);
const opt = (n) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : null; };
const SHOTS = opt('--shots') ? path.resolve(opt('--shots')) : '';
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const TREE = path.resolve(opt('--tree') || path.join(__dirname, '..', '..', '..', '..', '..'));
const GO_ROOT = path.join(TREE, 'tools', 'orb-manager');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const say = (s) => process.stderr.write(s + '\n');

function freePort() {
  return new Promise((res, rej) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => { const p = srv.address().port; srv.close(() => res(p)); });
    srv.on('error', rej);
  });
}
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
function spawnLogged(cmd, argv, log, env) {
  const out = fs.openSync(log, 'a');
  const p = spawn(cmd, argv, { cwd: TREE, env: env || process.env, stdio: ['ignore', out, out], detached: true });
  fs.closeSync(out);
  return { proc: p, kill() { try { process.kill(-p.pid, 'SIGKILL'); } catch (e) { /* reaped */ } } };
}
function goTool() {
  for (const c of [process.env.GO, 'go', '/usr/local/go/bin/go', path.join(os.homedir(), 'go', 'bin', 'go')].filter(Boolean)) {
    const r = spawnSync(c, ['version'], { encoding: 'utf8' });
    if (!r.error && r.status === 0) return c;
  }
  return 'go';
}
function chromePath() {
  if (process.env.CHROME && fs.existsSync(process.env.CHROME)) return process.env.CHROME;
  for (const c of ['chromium', 'chromium-browser', 'google-chrome', 'chrome']) {
    for (const dir of (process.env.PATH || '').split(path.delimiter)) if (dir && fs.existsSync(path.join(dir, c))) return path.join(dir, c);
  }
  return null;
}

// CDP over the platform WebSocket: one page session is all a tour needs
class CDP {
  constructor(url) {
    this.id = 0; this.pending = new Map(); this.listeners = [];
    this.ws = new WebSocket(url);
    this.open = new Promise((res, rej) => { this.ws.onopen = res; this.ws.onerror = () => rej(new Error('CDP socket failed')); });
    this.ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.id && this.pending.has(m.id)) {
        const p = this.pending.get(m.id); this.pending.delete(m.id);
        if (m.error) p.reject(new Error(m.error.message)); else p.resolve(m.result);
      } else this.listeners.forEach((f) => f(m));
    };
  }
  send(method, params, sessionId) {
    const id = ++this.id;
    return new Promise((res, rej) => { this.pending.set(id, { resolve: res, reject: rej }); this.ws.send(JSON.stringify({ id, method, params: params || {}, sessionId })); });
  }
  close() { try { this.ws.close(); } catch (e) { /* gone */ } }
}

// the preload: what the page shows, recorded as it lands
const PRELOAD = `(function () {
  var seen = window.__HUBTEXT = {};
  var keep = function (s) {
    if (typeof s !== 'string') return;
    s = s.replace(/\\s+/g, ' ').trim();
    if (!s || !/\\p{L}/u.test(s) || s.length > 600) return;
    seen[s] = 1;
  };
  var ATTRS = ['title', 'placeholder', 'aria-label', 'alt', 'label'];
  var walk = function (n) {
    if (!n) return;
    if (n.nodeType === 3) { var p = n.parentNode; if (!p || !/^(SCRIPT|STYLE)$/.test(p.nodeName)) keep(n.data); return; }
    if (n.nodeType !== 1 && n.nodeType !== 9 && n.nodeType !== 11) return;
    if (n.nodeType === 1) { if (/^(SCRIPT|STYLE)$/.test(n.nodeName)) return; ATTRS.forEach(function (a) { if (n.hasAttribute(a)) keep(n.getAttribute(a)); }); }
    for (var c = n.firstChild; c; c = c.nextSibling) walk(c);
  };
  window.__hubTextWalk = function () { walk(document); keep(document.title); };
  new MutationObserver(function (recs) {
    recs.forEach(function (r) {
      if (r.type === 'childList') r.addedNodes.forEach(walk);
      else if (r.type === 'characterData') walk(r.target);
      else if (r.type === 'attributes' && r.target.getAttribute) keep(r.target.getAttribute(r.attributeName));
    });
  }).observe(document, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  var tc = Object.getOwnPropertyDescriptor(Node.prototype, 'textContent');
  Object.defineProperty(Node.prototype, 'textContent', { configurable: true, get: tc.get, set: function (v) { keep(String(v)); tc.set.call(this, v); } });
  ['alert', 'confirm', 'prompt'].forEach(function (f) { window[f] = function (m) { keep(String(m)); return f === 'prompt' ? null : f === 'confirm' ? false : undefined; }; });
})();`;

async function tour(bin, ports, dirs, n) {
  const kids = [];
  let cdp = null, browser = null;
  try {
    const orb = spawnLogged(path.join(bin, 'orbfake'), ['-addr', '127.0.0.1:' + ports.orb, '-fw', 'v1.2.30'], path.join(dirs.logs, 'orbfake' + n + '.log'));
    kids.push(orb);
    const home = path.join(dirs.tmp, 'home' + n);
    fs.mkdirSync(path.join(home, '.config'), { recursive: true });
    const hub = spawnLogged(path.join(bin, 'orb-manager'), ['-no-window', '-addr', '127.0.0.1:' + ports.ctl, '-editor-addr', '127.0.0.1:' + ports.ed,
      '-orb-port', String(ports.orb), '-library-apps', dirs.apps + n, '-library-themes', dirs.themes + n, '-no-autoinstall', '-probe-cables=false'],
    path.join(dirs.logs, 'hub' + n + '.log'), Object.assign({}, process.env, { HOME: home, XDG_CONFIG_HOME: path.join(home, '.config') }));
    kids.push(hub);
    const base = 'http://127.0.0.1:' + ports.ctl;
    const index = await waitFor('the hub', 40000, async () => { const r = await fetch(base + '/', { signal: AbortSignal.timeout(2000) }).catch(() => null); return r && r.ok ? r.text() : null; });
    await waitFor('the fake orb', 40000, async () => { const r = await fetch('http://127.0.0.1:' + ports.orb + '/api/v1/status', { signal: AbortSignal.timeout(2000) }).catch(() => null); return r && r.ok; });
    const token = (index.match(/window\.__ORB_TOKEN__ = "([^"]+)"/) || [])[1];
    const api = async (p, o) => {
      const r = await fetch(base + p, Object.assign({ signal: AbortSignal.timeout(120000) }, o || {}, { headers: Object.assign({ 'X-Orb-Token': token, 'Content-Type': 'application/json' }, (o || {}).headers || {}) }));
      return { status: r.status, text: await r.text() };
    };
    const add = await api('/api/orb/add', { method: 'POST', body: JSON.stringify({ ip: '127.0.0.1' }) });
    if (!/"ok"\s*:\s*true/.test(add.text)) throw new Error('adopt: ' + add.text.slice(0, 200));
    const inst = await api('/api/library/install?ip=127.0.0.1&only=clock', { method: 'POST' });
    if (inst.status !== 200) throw new Error('install clock: ' + inst.text.slice(0, 200));

    const profile = path.join(dirs.tmp, 'profile' + n);
    const exe = chromePath();
    if (!exe) throw new Error('no Chromium found (set $CHROME)');
    const b = spawnLogged(exe, ['--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage', '--disable-background-networking',
      '--disable-component-update', '--no-first-run', '--disable-extensions', '--mute-audio', '--window-size=1280,900',
      '--host-resolver-rules=MAP *.localhost 127.0.0.1', '--user-data-dir=' + profile, '--remote-debugging-port=0'], path.join(dirs.logs, 'chrome' + n + '.log'));
    kids.push(b);
    const dport = Number(await waitFor('DevToolsActivePort', 20000, async () => { try { const s = fs.readFileSync(path.join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0].trim(); return /^\d+$/.test(s) ? s : null; } catch (e) { return null; } }));
    const ver = await (await fetch('http://127.0.0.1:' + dport + '/json/version')).json();
    cdp = new CDP(ver.webSocketDebuggerUrl);
    await cdp.open;
    const t = await cdp.send('Target.createTarget', { url: 'about:blank' });
    const { sessionId: s } = await cdp.send('Target.attachToTarget', { targetId: t.targetId, flatten: true });
    await cdp.send('Page.enable', {}, s);
    await cdp.send('Runtime.enable', {}, s);
    await cdp.send('Page.addScriptToEvaluateOnNewDocument', { source: PRELOAD }, s);
    const ev = async (expr) => {
      const r = await cdp.send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true }, s);
      if (r.exceptionDetails) throw new Error('page threw: ' + ((r.exceptionDetails.exception && r.exceptionDetails.exception.description) || r.exceptionDetails.text).slice(0, 300));
      return r.result.value;
    };
    const click = (sel) => ev('(function(){var b=document.querySelector(' + JSON.stringify(sel) + ');if(!b)return false;b.click();return true;})()');
    await cdp.send('Page.navigate', { url: base + '/' }, s);
    await waitFor('the page', 30000, () => ev('document.readyState === "complete" && !!window.__HUBTEXT').catch(() => null));
    // the fleet's tile for the fake orb
    await waitFor('the orb tile', 30000, () => ev('!!document.querySelector("#mn-find li")').catch(() => null));
    await sleep(2500);
    const steps = [];
    const shot = async (name) => {
      if (!SHOTS || n !== 1) return;
      const r = await cdp.send('Page.captureScreenshot', { format: 'png' }, s);
      fs.writeFileSync(path.join(SHOTS, name + '.png'), Buffer.from(r.data, 'base64'));
    };
    const step = async (name, fn, wait) => {
      try { steps.push(name + ':' + await fn()); } catch (e) { steps.push(name + ':' + e.message.slice(0, 60)); }
      await sleep(wait == null ? 1500 : wait);
      await shot(name);
    };
    await shot('manage');
    await step('add-by-ip', () => click('#ad-open'));
    await step('add-by-ip-cancel', () => click('#ad-cancel'), 500);
    await step('open-orb', () => ev('(function(){var li=document.querySelector("#mn-find li");if(!li||!li._open)return false;li._open();return true;})()'), 3000);
    // v1.9.5 H1: on the Apps face every press holds its words, at the hub's wide and narrow widths
    // (Remove from hub library had run out of its 10.5em column)
    const fit = { pressed: 0, over: [] };
    const pressesFit = async () => {
      for (const [w, h] of [[1600, 1000], [1280, 900], [900, 900]]) {
        await cdp.send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false }, s);
        await sleep(400);
        const r = await ev('(function(){var bs=[].filter.call(document.querySelectorAll("#mn-appscard .acts>button"),function(b){return !!b.offsetParent});'
          + 'return {n:bs.length,over:bs.filter(function(b){return b.scrollWidth>b.clientWidth+1||b.scrollHeight>b.clientHeight+1}).map(function(b){return ' + w + '+"px: "+b.textContent+" ("+b.scrollWidth+" in "+b.clientWidth+")"})};})()');
        fit.pressed += r.n; fit.over.push.apply(fit.over, r.over);
      }
      await cdp.send('Emulation.clearDeviceMetricsOverride', {}, s);
      return fit.pressed;
    };
    // The Themes face is the one card line that lands in stages: the placeholder index.html
    // ships, the read's own "reading…" line, the read-ahead's "{line} · reading ahead 1 of 3…",
    // and the finished sentence, which then grows the hub library's count. A tour that looks at
    // the wrong moment writes the same words down twice over and reads the difference back as a
    // lost text and a new one — and a face clicked before the orb's pane is wired never answers
    // at all, which reads as two lost texts. So: read the placeholder first, press the face, and
    // press it again unless the line ends by answering something (no ellipsis, not the
    // placeholder), with the read's own spin marker gone and the words held still.
    const THEMES_LINE = '#mn-themestate';
    // index.html ships this in the span, and app.js writes it again while the read is open;
    // neither is the hub's answer, so neither ends a tour.
    const THEMES_NOT_YET = ['Themes load when this tab first opens.', 'reading which apps on this orb can take themes…'];
    const themesLine = () => ev('(document.querySelector(' + JSON.stringify(THEMES_LINE) + ')||{}).textContent||""');
    // the finished line is the one that names the answer: "3 themes for clock — …", which is
    // the only Themes state with a dash in it and no ellipsis at the end.
    const themesAnswer = (raw) => {
      const s = String(raw || '').replace(/\s+/g, ' ').trim();
      return !!s && s.indexOf('\u2014') > 0 && !/\u2026$/.test(s) && THEMES_NOT_YET.indexOf(s) < 0;
    };
    const themesAnswered = async () => {
      for (let pass = 0; pass < 4; pass++) {
        await click('#orb-tabs [data-tab="themes"]');
        try {
          await waitFor('the Themes face to paint', 20000, () => ev('!!document.querySelector("#mn-themes li")').catch(() => null));
          await waitFor('the Themes read to finish', 30000, () => ev('!document.querySelector(' + JSON.stringify(THEMES_LINE) + '.spin-wait)').catch(() => null));
          await waitFor('the Themes line to answer', 30000, async () => themesAnswer(await themesLine()));
          // the read-ahead ends by counting what the hub library holds, and that count is the
          // line the baseline keeps, so a tour that moves on without it reads a lost text.
          await waitFor('the Themes line to count the hub library', 30000, async () => /in the hub library/.test(String(await themesLine())));
        } catch (e) { /* the pass below is the answer to a face that never painted */ }
        if (await settled(THEMES_LINE, 1500, 20000)) {
          const t = await themesLine();
          if (themesAnswer(t) && /in the hub library/.test(String(t))) return true;
        }
        await sleep(1200);
      }
      return false;
    };
    const settled = async (sel, gap, max) => {
      const t0 = Date.now();
      let last = '', same = 0;
      for (;;) {
        const t = String(await ev('(document.querySelector(' + JSON.stringify(sel) + ')||{}).textContent||""'));
        same = t === last ? same + 200 : 0;
        last = t;
        if (t.trim() && same >= gap) return true;
        if (Date.now() - t0 > max) return false;
        await sleep(200);
      }
    };
    // the hub's four faces, as today's index.html lists them. The Location, Wi-Fi and Pairing
    // faces left for the orb's own page (7cb2a755), so their words are the orb's, not the hub's.
    for (const tab of ['settings', 'fw', 'apps', 'themes']) {
      await step('tab-' + tab, () => click('#orb-tabs [data-tab="' + tab + '"]'), 4000);
      if (tab === 'apps' && n === 1) await pressesFit();
      // Themes face answers in stages (apps count, then the wear/SD/wearOS answer,
      // then free space), and the panel is only wired a beat after a click lands.
      // Read its line only once the answer has actually arrived: themesAnswered
      // re-presses the tab until it does.
      if (tab === 'themes') {
        await step('themes-settled', themesAnswered, 1500);
        // A Themes face that never answered is not the hub's words having drifted, it is a tour
        // that stopped reading them: say so instead of reporting the difference as drift.
        if (!steps.some((x) => x === 'themes-settled:true')) throw new Error('the Themes face never answered in four presses');
      }
    }
    await step('fw-tab', () => click('#orb-tabs [data-tab="fw"]'), 2000);
    await step('reset-dialog', () => click('#mn-resetbtn'));
    await step('reset-cancel', () => click('#rt-cancel'), 500);
    await step('flash-dialog', () => click('#mn-flashbtn'));
    await step('flash-cancel', () => click('#ff-cancel'), 500);
    await step('back', () => ev('(function(){var b=[].find.call(document.querySelectorAll("button"),function(x){return /Orbs$/.test(x.textContent.trim())&&x.offsetParent});if(!b)return false;b.click();return true;})()'), 2500);
    await ev('window.__hubTextWalk()');
    const text = await ev('Object.keys(window.__HUBTEXT)');
    const norm = (x) => x.split(String(ports.ctl)).join('<ctl>').split(String(ports.ed)).join('<ed>').split(String(ports.orb)).join('<orb>')
      .replace(/(v\d+\.\d+\.\d+)\+[0-9a-f]{7,}/g, '$1+<build>').replace(/(^|[\s·(])\d+s\b/g, '$1<n>s')
      .replace(/\bv\d+\.\d+\.\d+\b/g, 'v<ver>').replace(/\(\d+ B\)/g, '(<n> B)').replace(/\bsha256 [0-9a-f]{8,}/g, 'sha256 <sha>');
    // The Themes face's status line is a live sentence built from words (counts, the card, what the
    // app wears, and an unreachable orb's network error in this rig), repainted in stages: a tour
    // catches it at whatever stage it was in, so it is no fixed text and the snapshot skips it.
    const live = (x) => /^\d+ themes? for /.test(x);
    return { text: new Set(text.map(norm).filter((x) => !live(x))), steps, fit };
  } finally {
    if (cdp) cdp.close();
    kids.reverse().forEach((k) => k.kill());
    await sleep(300);
  }
}

async function capture() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'hub-text-'));
  const dirs = { tmp, logs: path.join(tmp, 'logs'), apps: path.join(tmp, 'apps'), themes: path.join(tmp, 'themes') };
  fs.mkdirSync(dirs.logs);
  const bin = path.join(tmp, 'bin');
  try {
    say('building the hub and the fake orb from ' + TREE + ' (go)…');
    for (const [out, pkg] of [['orb-manager', '.'], ['orbfake', './cmd/orbfake']]) {
      const r = spawnSync(goTool(), ['build', '-o', path.join(bin, out), pkg], { cwd: GO_ROOT, encoding: 'utf8' });
      if (r.status !== 0) throw new Error('go build ' + pkg + ': ' + String(r.stderr || r.error).slice(0, 400));
    }
    const runs = [];
    let fit = null;
    for (const n of [1, 2]) {
      fs.mkdirSync(dirs.apps + n); fs.mkdirSync(dirs.themes + n);
      fs.copyFileSync(path.join(GO_ROOT, 'apps', 'clock.orbapp'), path.join(dirs.apps + n, 'clock.orbapp'));
      fs.copyFileSync(path.join(GO_ROOT, 'themes', 'skeleton.orbtheme'), path.join(dirs.themes + n, 'skeleton.orbtheme'));
      const ports = { ctl: await freePort(), ed: await freePort(), orb: await freePort() };
      const r = await tour(bin, ports, dirs, n);
      say('tour ' + n + ': ' + r.text.size + ' texts; ' + r.steps.join(' '));
      runs.push(r.text);
      if (n === 1) fit = r.fit;
    }
    const stable = [...runs[0]].filter((t) => runs[1].has(t)).sort();
    const dropped = runs[0].size + runs[1].size - 2 * stable.length;
    return { stable, dropped, fit };
  } catch (e) {
    say('logs kept in ' + dirs.logs);
    throw e;
  } finally {
    if (!process.env.KEEP) fs.rmSync(bin, { recursive: true, force: true });
  }
}

(async () => {
  const w = opt('--write'), c = opt('--check');
  if (!w && !c) { console.error('usage: hub-text-live.js --write <file> [--tree <dir>] | --check <file>'); process.exit(2); }
  const r = await capture();
  if (w) {
    fs.writeFileSync(w, JSON.stringify({ captured: 'Orb Manager, live, two tours', dropped: r.dropped, text: r.stable }, null, 1) + '\n');
    console.log('wrote ' + r.stable.length + ' texts to ' + w + ' (' + r.dropped + ' drawn by one tour only, dropped)');
    return;
  }
  const before = new Set(JSON.parse(fs.readFileSync(path.resolve(c), 'utf8')).text), after = new Set(r.stable);
  const lost = [...before].filter((t) => !after.has(t)), added = [...after].filter((t) => !before.has(t));
  lost.slice(0, 40).forEach((t) => console.log('LOST ' + JSON.stringify(t)));
  added.slice(0, 40).forEach((t) => console.log('NEW  ' + JSON.stringify(t)));
  // v1.9.5 H1: and every press on the Apps face held its words at 1600, 1280 and 900 px
  const fit = r.fit || { pressed: 0, over: [] };
  fit.over.forEach((t) => console.log('OVER ' + t));
  const fits = fit.pressed > 0 && !fit.over.length;
  console.log((fits ? 'PASS' : 'FAIL') + ' the Apps face\u2019s presses hold their words: ' + fit.pressed + ' presses checked at three widths, ' + fit.over.length + ' overflowing');
  const ok = !lost.length && !added.length && fits;
  console.log((!lost.length && !added.length ? 'PASS' : 'FAIL') + ' Orb Manager words snapshot: ' + before.size + ' texts before, ' + after.size + ' now; ' + lost.length + ' lost, ' + added.length + ' new');
  process.exit(ok ? 0 : 1);
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
