#!/usr/bin/env node
// make_text_vectors.js — the clock's formatter, written down: formats the editor compiles
// (watch-engine.js dtCompile) and what they write at chosen moments (dtRun), in
// tools/data/clock_text_vectors.json. tools/host_clock_text_test.py holds the clock app's own
// formatter (apps/clock/clk_text.h) to every line; headless-engine checks the file is current.
//
//   node make_text_vectors.js            write the file
//   node make_text_vectors.js --check    exit 1 when the file is not what the editor writes
'use strict';
const fs = require('fs');
const path = require('path');
require('./headless-stub.js');
const E = global.WatchEngine;
const OUT = path.join(__dirname, '..', '..', '..', '..', 'tools', 'data', 'clock_text_vectors.json');
const FORMATS = ['ddd DD MMM', 'DD', 'dddd D MMMM YYYY', '[Day] DDD - Do', '%a %d %b', '%-d/%-m/%y', '%j W WW Q E d',
  'MMM.YY', 'dd D', '%H:%M:%S', '%I:%M %p', '%-I:%M%p', '%e|%U|%V', 'Do MMMM', '%A, %B %-d %Y'];
const MOMENTS = [];
for (let t = new Date(2026, 0, 1, 0, 0, 0); t.getFullYear() < 2028; t.setTime(t.getTime() + 86400000 * 11 + 3600000 * 5 + 60000 * 7 + 1000 * 13)) MOMENTS.push(new Date(t.getTime()));
[new Date(2026, 11, 31, 23, 59, 59), new Date(2027, 0, 1, 0, 0, 0), new Date(2026, 1, 28, 12, 0, 0), new Date(2028, 1, 29, 13, 30, 5), new Date(2021, 0, 3, 9, 9, 9)].forEach((d) => MOMENTS.push(d));
const doy = (d) => Math.round((Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) - Date.UTC(d.getFullYear(), 0, 1)) / 864e5);
const cases = [];
['upper', 'asis', 'lower'].forEach((cs, ci) => FORMATS.forEach((fm) => {
  const prog = E.dt.compile(fm, cs);
  MOMENTS.forEach((d, k) => {
    if ((k + ci) % 3) return;                       // a third of the moments per case keeps the file small
    cases.push({ fmt: fm, cs: ci, prog, tm: [d.getSeconds(), d.getMinutes(), d.getHours(), d.getDate(), d.getMonth(), d.getFullYear(), d.getDay(), doy(d)], out: E.dt.run(prog, d, cs) });
  });
}));
const text = JSON.stringify({ about: 'clock text vectors: watch-engine.js dtCompile/dtRun, held by tools/host_clock_text_test.py against apps/clock/clk_text.h; written by apps/clock/editor/_selftest/make_text_vectors.js', cases }) + '\n';
if (process.argv.includes('--check')) {
  const have = fs.existsSync(OUT) ? fs.readFileSync(OUT, 'utf8') : '';
  console.log(have === text ? 'clock_text_vectors.json is current (' + cases.length + ' cases)' : 'clock_text_vectors.json is stale: run make_text_vectors.js');
  process.exit(have === text ? 0 : 1);
}
fs.writeFileSync(OUT, text);
console.log('wrote ' + path.relative(process.cwd(), OUT) + ': ' + cases.length + ' cases');
