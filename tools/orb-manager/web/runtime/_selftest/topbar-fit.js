#!/usr/bin/env node
// topbar-fit.js — the editors' top bar never overlaps or cuts its words, at any window width an
// Orb Manager window has (v1.9.16, owner: "this gets too crowded when orb manager is windowed";
// the weather editor at about 1650 px drew its title and Draft chip over its step tabs).
//
//   node topbar-fit.js --runtime <dir>[,<dir>...] --editors <dir> [--chrome <path>] [--only <slug>]
//                      [--widths 1650,1366,1024,800] [--shots <dir>]
//
// <runtime> is an `orb-manager export-runtime` tree (or several, the first that has a file
// answers: a source runtime@ tree before a built one checks a change without a rebuild) and
// <editors> an `orb-manager extract-editors` tree, as editors-smoke.js takes them. Every editor
// on the theme runtime is opened in headless Chromium at each width, light and dark, as the hub
// opens it; the probe presses New (the four ways to start; on the sheet, the Recommended card)
// so the bar carries everything a design being edited carries, types a theme name as long as
// a real one, waits, and then measures the bar the way a reader sees it:
//   * every run of text in it (each text node's own line boxes, not its element's box, because
//     the bug was text painted outside the element that held it) and every input;
//   * two of those from different elements that intersect: overlap;
//   * one that reaches outside the bar, the window, or an ancestor that clips (overflow other
//     than visible, which is how an ellipsis hides words): clipped;
//   * a control (button, input, the chip) not wholly inside the window and the bar, anything in
//     the bar that scrolls sideways, or a menu standing in for controls: hidden (owner rule
//     2026-11-30: nothing in the bar is ever hidden or out of view; it takes rows instead);
//   * Save, Send and Download not whole and in view: the acts (owner, 2026-11-30: Save had
//     rolled off the right edge);
//   * and below the bar (v1916-editors): a word in the side panes or the preview's rows cut by a
//     clipping ancestor, or outside the window, or the page scrolling sideways.
// Any of them fails. The measure is the test's own, not the kit's S.topCrowded, so the kit
// cannot pass by agreeing with itself. --shots keeps one PNG per editor, width and theme.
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
const IP = '192.0.2.7'; // the hub's address as it appears in an editor URL: TEST-NET-1

function arg(name, fallback) {
  const i = process.argv.indexOf('--' + name);
  return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
const RUNTIMES = String(arg('runtime', '')).split(',').filter(Boolean).map((d) => path.resolve(d));
const EDITORS = arg('editors', '') ? path.resolve(arg('editors', '')) : '';
const ONLY = arg('only', null);
const SHOTS = arg('shots', null);
const WIDTHS = String(arg('widths', '1650,1366,1024,800')).split(',').map(Number).filter((n) => n > 0);
const HEIGHT = 900;
if (!RUNTIMES.length || !EDITORS) {
  console.log('usage: topbar-fit.js --runtime <dir>[,<dir>] --editors <extract-editors dir> [--chrome <path>] [--only <slug>] [--widths a,b] [--shots <dir>]');
  process.exit(2);
}
if (!fs.existsSync(path.join(EDITORS, 'editors.json'))) {
  console.log('no editors.json in ' + EDITORS + ': run orb-manager extract-editors on the release file first');
  process.exit(2);
}
function chromePath() {
  const named = arg('chrome', process.env.CHROME || '');
  if (named) return fs.existsSync(named) ? named : null;
  for (const c of ['chromium', 'chromium-browser', 'google-chrome']) {
    for (const dir of (process.env.PATH || '').split(path.delimiter)) {
      if (dir && fs.existsSync(path.join(dir, c))) return path.join(dir, c);
    }
  }
  return null;
}
const CHROME = chromePath();
if (!CHROME) {
  console.log('no Chromium: pass --chrome <path>, set CHROME, or put chromium, chromium-browser or google-chrome on PATH');
  process.exit(2);
}
const fakeHub = require(path.join(__dirname, 'fake-hub.js'));

// The probe: press New, give the editor time to settle (fonts, the first fit), then measure the
// bar and post what it found. It runs inside the page, so it is a string.
const PROBE = "(function(){"
  + "function start(){var c=document.querySelectorAll('button.st-choice');"
  + "for(var i=0;i<c.length;i++){var b=c[i].getElementsByTagName('b')[0];if(b&&(b.textContent||'').trim()==='New'){c[i].click();return true;}}"
  // an app whose start is the sheet (the clock, flights, news) opens its recommended card
  + "var r=document.querySelector('.st-starts > :first-child');if(r){r.click();return true;}return false;}"
  + "function shown(el){for(var e=el;e&&e.nodeType===1;e=e.parentElement){var s=getComputedStyle(e);if(s.display==='none'||s.visibility==='hidden'||+s.opacity===0)return false;}return true;}"
  + "function clipper(el,top){for(var e=el.parentElement;e&&e!==top.parentElement;e=e.parentElement){var s=getComputedStyle(e);if(s.overflowX!=='visible'&&e.tagName!=='INPUT')return e;}return null;}"
  + "function measure(){var top=document.querySelector('header.st-top');if(!top)return{bar:false};"
  + "var hb=top.getBoundingClientRect(),vw=document.documentElement.clientWidth,runs=[],n,w=document.createTreeWalker(top,NodeFilter.SHOW_TEXT);"
  + "while((n=w.nextNode())){var el=n.parentElement;if(!n.nodeValue.trim()||!shown(el)||el.closest('[role=menu],.st-fit-panel'))continue;"
  + "var rg=document.createRange();rg.selectNodeContents(n);var rs=rg.getClientRects();"
  + "for(var i=0;i<rs.length;i++){if(rs[i].width>0.5&&rs[i].height>0.5)runs.push({el:el,t:n.nodeValue.trim().slice(0,40),r:rs[i]});}}"
  + "top.querySelectorAll('input').forEach(function(x){var r=x.getBoundingClientRect();if(r.width>0&&shown(x))runs.push({el:x,t:'['+(x.value||x.placeholder||'').slice(0,40)+']',r:r});});"
  + "var lap=[],cut=[],e=0.5;"
  + "runs.forEach(function(a,i){var r=a.r;"
  + "if(r.left<hb.left-e||r.right>hb.right+e||r.top<hb.top-e||r.bottom>hb.bottom+e||r.left<-e||r.right>vw+e)cut.push(a.t+' outside the bar');"
  + "else{var c=a.el.tagName==='INPUT'?null:clipper(a.el,top);if(c){var cr=c.getBoundingClientRect();if(r.left<cr.left-e||r.right>cr.right+e||r.top<cr.top-e||r.bottom>cr.bottom+e)cut.push(a.t+' cut by '+(c.className||c.tagName));}}"
  + "for(var j=i+1;j<runs.length;j++){var b=runs[j];if(a.el===b.el)continue;var q=b.r;"
  + "if(r.left<q.right-e&&q.left<r.right-e&&r.top<q.bottom-e&&q.top<r.bottom-e)lap.push(a.t+' x '+b.t);}});"
  + "var out=[];top.querySelectorAll('button,input,select,a,[role=status]').forEach(function(x){if(!shown(x)||x.closest('[role=menu],.st-fit-panel'))return;var r=x.getBoundingClientRect();if(r.width<=0)return;"
  + "if(r.left<-e||r.right>vw+e||r.left<hb.left-e||r.right>hb.right+e||r.top<hb.top-e||r.bottom>hb.bottom+e)out.push((x.textContent||x.value||x.title||x.tagName).trim().slice(0,30)+' at '+Math.round(r.left)+'..'+Math.round(r.right));});"
  + "var scroll=[];[top].concat([].slice.call(top.querySelectorAll('*'))).forEach(function(x){var s=getComputedStyle(x);if(x.tagName!=='INPUT'&&(s.overflowX==='auto'||s.overflowX==='scroll')&&x.scrollWidth>x.clientWidth+1)scroll.push(x.className||x.tagName);});"
  + "if(top.scrollWidth>top.clientWidth+1)scroll.push('the bar');"
  + "var acts=[];top.querySelectorAll('.st-save,.st-caret,.st-alt,.st-main,.ui-primary').forEach(function(x){var r=x.getBoundingClientRect();acts.push({t:(x.textContent||x.getAttribute('aria-label')||'').trim(),ok:shown(x)&&!x.closest('[role=menu]')&&r.width>0&&r.left>=-e&&r.right<=vw+e});});"
  + "var menus=top.querySelectorAll('[aria-haspopup=menu]:not(.st-caret)').length;"
  + "return{bar:true,outside:out,scroll:scroll,acts:acts,menus:menus,cls:top.className,h:Math.round(hb.height),w:Math.round(hb.width),runs:runs.length,overlap:lap,clipped:cut,"
  + "steps:top.querySelectorAll('.st-steps button').length,words:runs.map(function(a){return a.t;}),panes:panes()};}"
  + "function panes(){var vw=document.documentElement.clientWidth,e=0.5,cut=[],out=[],n,w;"
  + "document.querySelectorAll('aside.st-side,.st-tool').forEach(function(box){w=document.createTreeWalker(box,NodeFilter.SHOW_TEXT);"
  + "while((n=w.nextNode())){var el=n.parentElement;if(!n.nodeValue.trim()||!shown(el)||el.closest('select,[role=menu],.st-modal'))continue;"
  + "var rg=document.createRange();rg.selectNodeContents(n);var rs=rg.getClientRects();"
  + "for(var i=0;i<rs.length;i++){var r=rs[i];if(r.width<=0.5)continue;"
  + "if(r.left<-e||r.right>vw+e){out.push(n.nodeValue.trim().slice(0,30));continue;}"
  + "for(var a=el;a&&a!==box.parentElement;a=a.parentElement){var cs=getComputedStyle(a);if(cs.overflowX!=='visible'&&a.tagName!=='INPUT'){var cr=a.getBoundingClientRect();"
  + "if(r.left<cr.left-e||r.right>cr.right+e){cut.push(n.nodeValue.trim().slice(0,30)+' cut by '+(a.className||a.tagName));break;}}}}}});"
  + "var de=document.documentElement;return{cut:cut,outside:out,scroll:de.scrollWidth>de.clientWidth+1||document.body.scrollWidth>de.clientWidth+1};}"
  // the owner's design carried a name; type one as long as a real one, as a person would
  + "function name(){var i=document.querySelector('header.st-top input.st-name');if(!i)return;var set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;"
  + "set.call(i,'Sectional chart at dusk');i.dispatchEvent(new Event('input',{bubbles:true}));}"
  + "window.__topbar={start:start,name:name,measure:measure};"
  // framed (the resize case below), the frame page drives the probe instead
  + "if(window.parent===window)window.addEventListener('load',function(){setTimeout(function(){var went=start();setTimeout(function(){try{name();}catch(x){}},1200);setTimeout(function(){var m;try{m=measure();}catch(x){m={bar:false,err:String(x)};}"
  + "m.started=went;fetch('/__fit',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(m)});},3500);},5000);});})();";

// The resize case: Orb Manager frames an editor, and a window made narrower or wider after the
// editor opened only resizes that frame. The frame page opens the editor at 1650, presses New,
// then sets the frame to 800 and back to 1650, measuring after each: the bar must step down
// cleanly and come back up to the rows it had.
const SEQ = [1650, 800, 1650];
const framePage = (slug) => '<!doctype html><meta charset="utf-8"><body style="margin:0">'
  + '<iframe id="f" src="/editor/' + IP + '/' + slug + '/?ui=light" style="border:0;width:' + SEQ[0] + 'px;height:860px"></iframe><script>'
  + "var f=document.getElementById('f'),seq=" + JSON.stringify(SEQ) + ",out=[];"
  + "function step(i){if(i>=seq.length){fetch('/__fit',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({bar:true,seq:out})});return;}"
  // the frame's new width is the parent's layout: force it, then tell the editor. A browser sends
  // the resize event with its next frame, and headless --screenshot under a virtual time budget
  // draws no frames until the picture (a requestAnimationFrame here never fires), so the page
  // sends the event the browser would have sent, once the new width is laid out
  + "f.style.width=seq[i]+'px';void f.offsetWidth;f.contentWindow.dispatchEvent(new Event('resize'));setTimeout(function(){var m;try{m=f.contentWindow.__topbar.measure();}catch(x){m={bar:false,err:String(x)};}m.width=seq[i];out.push(m);step(i+1);},600);}"
  + "f.addEventListener('load',function(){setTimeout(function(){var T=f.contentWindow.__topbar;var went=T&&T.start();"
  + "setTimeout(function(){try{T.name();}catch(x){}},1200);setTimeout(function(){out.started=went;step(0);},3500);},5000);});"
  + '</script>';

let load = null;
let bySlug = {};
const readTree = (root, rel) => {
  if (!rel || rel.split('/').some((s) => s === '' || s === '.' || s === '..')) return null;
  const f = path.join(root, rel);
  if (!f.startsWith(root + path.sep)) return null;
  try { return fs.statSync(f).isFile() ? fs.readFileSync(f) : null; } catch (e) { return null; }
};
const send = (res, status, type, body) => { res.writeHead(status, { 'content-type': type, 'cache-control': 'no-store' }); res.end(body); };
const json = (res, status, v) => send(res, status, 'application/json; charset=utf-8', JSON.stringify(v));
function inject(doc) {
  const s = doc.toString('utf8'), tag = '<script>' + PROBE + '</script>', m = /<head[^>]*>/i.exec(s);
  return m ? s.slice(0, m.index + m[0].length) + tag + s.slice(m.index + m[0].length) : tag + s;
}
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://127.0.0.1');
  const p = u.pathname;
  if (req.method === 'POST' && p === '/__fit') {
    let text = '';
    req.on('data', (c) => { text += c; });
    req.on('end', () => { try { load.report = JSON.parse(text); } catch (e) { load.report = { bar: false, err: 'unreadable: ' + text.slice(0, 80) }; } });
    return json(res, 204, { ok: true });
  }
  const fr = /^\/__frame\/([a-z0-9_-]{1,23})$/.exec(p);
  if (fr && bySlug[fr[1]]) return send(res, 200, 'text/html; charset=utf-8', framePage(fr[1]));
  if (p.startsWith('/runtime/')) {
    for (const r of RUNTIMES) {
      const f = readTree(r, p.slice('/runtime/'.length));
      if (f) return send(res, 200, typeOf(p), f);
    }
    return send(res, 404, 'text/plain; charset=utf-8', 'not found');
  }
  const m = /^\/editor\/192\.0\.2\.7\/([a-z0-9_-]{1,23})\/(.*)$/.exec(p);
  if (m && bySlug[m[1]] && req.method === 'GET') {
    const row = bySlug[m[1]], file = m[2];
    if (file === '' || file === 'editor.json') {
      const doc = readTree(path.join(EDITORS, row.slug), row.editor.entry);
      return doc ? send(res, 200, 'text/html; charset=utf-8', inject(doc)) : send(res, 404, 'text/plain; charset=utf-8', 'not found');
    }
    const f = readTree(path.join(EDITORS, row.slug), file);
    return f ? send(res, 200, typeOf(file), f) : send(res, 404, 'text/plain; charset=utf-8', 'not found');
  }
  if (p === '/api/orb/known') return json(res, 200, { ok: true, data: { ip: null } });
  if (p === '/api/theme/stem') return json(res, 400, { ok: false, error: 'no stem here' });
  if (p.startsWith('/api/')) {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      const hub = load.hub || (load.hub = fakeHub({ source: { relation: 'same' },
        rest: () => ({ status: 404, json: async () => ({ ok: false, error: 'no route' }) }) }));
      hub.fetch(p + (u.search || ''), { method: req.method, body }).then((ans) => ans.json().then((v) => json(res, ans.status, v)));
    });
    return undefined;
  }
  return json(res, 404, { ok: false, error: 'no route' });
});

let fails = 0, checked = 0;
const ok = (c, n, x) => {
  checked++;
  if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : ''));
  if (!c) fails++;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// one page, one picture: the probe posts its measure before the virtual time runs out, and the
// screenshot is the same page at the end of it
function run(url, width, file) {
  return new Promise((resolve) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'orb-topbar-'));
    const child = spawn(CHROME, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run', '--hide-scrollbars',
      '--user-data-dir=' + dir, '--window-size=' + width + ',' + HEIGHT, '--virtual-time-budget=12000', '--screenshot=' + file, url], { stdio: 'ignore' });
    const timer = setTimeout(() => { try { child.kill('SIGKILL'); } catch (e) { /* gone */ } }, 120000);
    child.on('exit', () => { clearTimeout(timer); fs.rmSync(dir, { recursive: true, force: true }); resolve(fs.existsSync(file) ? fs.statSync(file).size : 0); });
  });
}
async function reported() {
  for (let i = 0; i < 40 && !load.report; i++) await sleep(50);
  return load.report;
}

const report = JSON.parse(fs.readFileSync(path.join(EDITORS, 'editors.json'), 'utf8'));
const rows = (report.apps || []).filter((a) => a.status === 'ok' && (a.editor.runtime || []).includes('theme@1') && (!ONLY || a.slug === ONLY));

(async () => {
  if (!rows.length) { console.log('no theme editor in ' + EDITORS + (ONLY ? ' named ' + ONLY : '')); process.exit(1); }
  for (const r of rows) bySlug[r.slug] = r;
  await new Promise((res) => server.listen(0, '127.0.0.1', res));
  const shotDir = SHOTS ? path.resolve(SHOTS) : fs.mkdtempSync(path.join(os.tmpdir(), 'orb-topbar-shots-'));
  fs.mkdirSync(shotDir, { recursive: true });
  for (const row of rows) {
    for (const width of WIDTHS) {
      for (const theme of ['light', 'dark']) {
        load = { report: null, hub: null };
        const at = row.slug + ' ' + width + ' ' + theme;
        const file = path.join(shotDir, row.slug + '-' + width + '-' + theme + '.png');
        const bytes = await run('http://127.0.0.1:' + server.address().port + '/editor/' + IP + '/' + row.slug + '/?ui=' + theme, width, file);
        const m = await reported();
        ok(!!(m && m.bar), at + ': the editor drew its top bar', m ? m.err || '' : 'no report');
        if (!m || !m.bar) continue;
        ok(m.started, at + ': New opened a design to edit');
        ok(m.overlap.length === 0, at + ': no two words in the bar overlap (' + m.runs + ' runs, bar ' + m.w + 'x' + m.h + ', ' + m.cls + ')', m.overlap.slice(0, 6).join(' | '));
        ok(m.clipped.length === 0, at + ': no word in the bar is cut', m.clipped.slice(0, 6).join(' | '));
        ok(m.outside.length === 0, at + ': every control in the bar is inside the window and the bar', m.outside.slice(0, 6).join(' | '));
        ok(m.scroll.length === 0, at + ': nothing in the bar scrolls sideways', m.scroll.join(' '));
        ok(m.menus === 0, at + ': no overflow menu hides a control (owner rule 2026-11-30)');
        ok(m.acts.length > 0 && m.acts.every((a) => a.ok), at + ': Save, Send and Download are whole and in view (' + m.acts.map((a) => a.t).join(', ') + ')',
          JSON.stringify(m.acts.filter((a) => !a.ok)));
        // v1916-editors (owner rule 2026-11-30, the same as the bar's): the panes and the preview's
        // rows under the glass cut no word, nothing in them is outside the window, the page never
        // scrolls sideways
        const P = m.panes || { cut: ['no pane report'], outside: [], scroll: false };
        ok(P.cut.length === 0, at + ': no word in the panes or the preview rows is cut', P.cut.slice(0, 6).join(' | '));
        ok(P.outside.length === 0, at + ': nothing in the panes or the preview rows is outside the window', P.outside.slice(0, 6).join(' | '));
        ok(!P.scroll, at + ': the page does not scroll sideways');
        ok(bytes > 10000, at + ': a picture (' + bytes + ' B)', file);
        if (process.env.VERBOSE) console.log('  ' + at + ': ' + m.words.join(' | '));
      }
    }
  }
  for (const row of rows) {
    load = { report: null, hub: null };
    const file = path.join(shotDir, row.slug + '-resized.png');
    await run('http://127.0.0.1:' + server.address().port + '/__frame/' + row.slug, SEQ[0] + 50, file);
    const r = await reported(), seq = (r && r.seq) || [];
    ok(seq.length === SEQ.length, row.slug + ' resized: the framed editor was measured after each resize', r ? r.err || '' : 'no report');
    seq.forEach((m, i) => {
      const at = row.slug + ' resized to ' + m.width;
      ok(m.bar && Math.abs(m.w - m.width) <= 1, at + ': the bar was measured at the frame\'s new width', 'bar ' + m.w);
      ok(m.bar && !m.overlap.length && !m.clipped.length && !m.outside.length && !m.scroll.length && m.acts.length && m.acts.every((a) => a.ok),
        at + ': nothing overlaps, is cut or is out of view, Save, Send and Download whole (' + m.cls + ')',
        m.err || [].concat(m.overlap || [], m.clipped || [], m.outside || [], m.scroll || []).slice(0, 6).join(' | '));
    });
    if (seq.length === 3) {
      ok(seq[1].cls !== seq[0].cls, row.slug + ' resized: at 800 the bar took more rows than at 1650 (' + seq[0].cls + ' -> ' + seq[1].cls + ')');
      ok(seq[2].cls === seq[0].cls, row.slug + ' resized: back at 1650 it came back to the rows it had (' + seq[2].cls + ')');
    }
  }
  server.close();
  console.log('shots in ' + shotDir);
  console.log(fails ? fails + ' FAILED' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw: ' + ((e && e.stack) || e)); server.close(); process.exit(1); });
