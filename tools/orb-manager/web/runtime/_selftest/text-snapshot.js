#!/usr/bin/env node
// The words snapshot (clock-bench-phase1-design P1-2, P1-3, P1-4): every text an area's suites
// draw, recorded by text-capture.js, held equal to a list captured before the words moved
// into files. The list names the suites it was captured over, so a check runs exactly those.
//
//   node text-snapshot.js --area kit|clock --write <file>   capture (twice: an unstable string
//                                                           — a clock time, a random id — is dropped)
//   node text-snapshot.js --check <file>                    capture again and compare
'use strict';
const { spawnSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..', '..', '..', '..');
const DIRS = { kit: __dirname, clock: path.join(ROOT, 'apps', 'clock', 'editor', '_selftest') };
const CAPTURE = path.join(__dirname, 'text-capture.js');

function capture(dir, suites) {
  const out = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'words-')), 'text.jsonl');
  const env = Object.assign({}, process.env, { TEXT_CAPTURE_OUT: out, TZ: 'UTC',
    NODE_OPTIONS: ((process.env.NODE_OPTIONS || '') + ' --require=' + CAPTURE).trim() });
  const bad = [];
  for (const s of suites) {
    const r = spawnSync(process.execPath, [path.join(dir, s)], { cwd: dir, env, encoding: 'utf8', maxBuffer: 1 << 26 });
    if (r.status !== 0) bad.push(s);
  }
  const all = new Set();
  if (fs.existsSync(out)) fs.readFileSync(out, 'utf8').split('\n').filter(Boolean).forEach((l) => JSON.parse(l).forEach((t) => all.add(t)));
  fs.rmSync(path.dirname(out), { recursive: true, force: true });
  return { text: all, bad };
}

const args = process.argv.slice(2);
const opt = (n) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : null; };
if (opt('--write')) {
  const area = opt('--area'), dir = DIRS[area];
  if (!dir) { console.error('--area kit|clock'); process.exit(2); }
  const suites = fs.readdirSync(dir).filter((f) => /^headless-.*\.test\.js$/.test(f) && f !== 'headless-words.test.js').sort();
  const a = capture(dir, suites), b = capture(dir, suites);
  if (a.bad.length || b.bad.length) { console.error('a suite failed while capturing: ' + [...new Set(a.bad.concat(b.bad))].join(', ')); process.exit(1); }
  const text = [...a.text].filter((t) => b.text.has(t)).sort();
  const unstable = a.text.size + b.text.size - 2 * text.length;
  fs.writeFileSync(opt('--write'), JSON.stringify({ area, suites, unstable, text }, null, 0).replace(/","/g, '",\n"') + '\n');
  console.log('wrote ' + text.length + ' texts from ' + suites.length + ' suites (' + unstable + ' unstable dropped)');
  process.exit(0);
}
if (opt('--check')) {
  const want = JSON.parse(fs.readFileSync(opt('--check'), 'utf8'));
  const got = capture(DIRS[want.area], want.suites);
  if (got.bad.length) { console.log('FAIL a suite failed while capturing: ' + got.bad.join(', ')); process.exit(1); }
  const lost = want.text.filter((t) => !got.text.has(t));
  // a text drawn now that was not before: new, or an old one changed (an unstable one, a time or
  // a random id, is neither: it was dropped from the list and matches nothing either way)
  const before = new Set(want.text);
  const fresh = [...got.text].filter((t) => !before.has(t));
  const marks = [...got.text].filter((t) => /‹[a-z0-9.-]+›/.test(t));
  lost.slice(0, 40).forEach((t) => console.log('FAIL no longer drawn: ' + JSON.stringify(t)));
  marks.slice(0, 40).forEach((t) => console.log('FAIL a missing key drawn: ' + JSON.stringify(t)));
  if (process.env.VERBOSE) fresh.slice(0, 80).forEach((t) => console.log('note new: ' + JSON.stringify(t)));
  const pass = !lost.length && !marks.length;
  console.log((pass ? 'PASS ' : 'FAIL ') + want.area + ' text snapshot: ' + want.text.length + ' texts over ' + want.suites.length + ' suites, ' + lost.length + ' lost, ' + marks.length + ' missing keys' + (fresh.length ? ', ' + fresh.length + ' not in the list' : ''));
  process.exit(pass ? 0 : 1);
}
console.error('usage: text-snapshot.js --area kit|clock --write <file> | --check <file>');
process.exit(2);
