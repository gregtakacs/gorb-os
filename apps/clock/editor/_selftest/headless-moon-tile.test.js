#!/usr/bin/env node
// A rendered moon (a moon display: a window of 30 tiles) shows live in the editor the tile the orb
// shows (2026-11-28: the editor drew the true phase 0.587 while the orb showed tile 17, 0.567, so
// the orb's moon ran up to a day behind the editor's). The orb picks the tile by the moon's age in
// whole days (apps/clock/main.c comp_value, from MOON_NEW_MOON_S over MOON_SYNODIC_S), then
// main/stage/orb_stage.c comp_frame_index over moon_age's domain 0..30, ported below the way the
// bake-parity painter ports them; the tile is baked at phase k / 30. A moon wheel keeps turning
// continuously (it does on the orb too), and the preview pose keeps PREVIEW_MOON.
'use strict';
require('./headless-stub.js');
const fs = require('fs');
const path = require('path');
const E = global.WatchEngine;
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };

// ---- the orb's side, read from the firmware's own source ----
const MAIN = fs.readFileSync(path.join(__dirname, '..', '..', 'main.c'), 'utf8');
const def = (n) => Number((MAIN.match(new RegExp('#define\\s+' + n + '\\s+(\\d+)LL')) || [])[1]);
const NEW_S = def('MOON_NEW_MOON_S'), SYN_S = def('MOON_SYNODIC_S');
ok(NEW_S > 0 && SYN_S > 0, 'main.c names the new moon and the synodic month in whole seconds', NEW_S + ' ' + SYN_S);
const compValue = (d) => { let m = (Math.floor(d.getTime() / 1000) - NEW_S) % SYN_S; if (m < 0) m += SYN_S; return Math.floor(m / 86400); };
const frameIndex = (v, count, vmin, scale) => {            // orb_stage.c comp_frame_index
  const s = scale || 16; let idx = (v - vmin) * s;
  idx = idx >= 0 ? Math.floor((idx + 8) / 16) : -Math.floor((-idx + 8) / 16);
  if (idx < 0) idx = 0; if (idx >= count) idx %= count; return idx;
};
const orbTile = (d) => frameIndex(compValue(d), 30, 0, 16);

// several dates: ordinary days, both sides of tile boundaries (the instant the age turns a whole
// day), a new moon, the last tile of a month, before the epoch, and the report's 2026-11-28
const at = (n, k, ds) => new Date((NEW_S + n * SYN_S + k * 86400 + ds) * 1000);
const DATES = [new Date(2026, 10, 28, 12), new Date(2026, 10, 24, 10, 9, 36), new Date(2026, 0, 1), new Date(2027, 5, 15, 23, 59),
  new Date(1999, 11, 31, 6), at(330, 0, 0), at(330, 0, -1), at(331, 17, 0), at(331, 17, -1), at(331, 29, 0), at(331, 29, 43000), at(332, 0, -1)];
DATES.forEach((d) => {
  ok(E.moonTile(d) === orbTile(d) && E.moonShown(d) === orbTile(d) / 30,
    'live, the editor\'s moon tile is the orb\'s on ' + d.toISOString(), E.moonTile(d) + ' vs ' + orbTile(d));
});
ok(orbTile(at(331, 17, -1)) === 16 && orbTile(at(331, 17, 0)) === 17 && orbTile(at(331, 29, 43000)) === 29 && orbTile(at(332, 0, -1)) === 29 && orbTile(at(332, 0, 0)) === 0,
  'the port turns a tile at the whole day of age and wraps after tile 29');

// ---- the drawing: the moon's lit limb is drawn at the tile's phase, not the true one ----
const face = () => E.face({ design: E.canonDesign({ print: 'roman', comps: [{ id: 'm', type: 'moon', host: 'dial', angle: 180, dist: 100, size: 64, style: 'sphere' }] }),
  finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
// moonRound's terminator: an ellipse of rx = rr * |cos(p * TAU)| about the disc of radius rr
const limb = (f, d) => { const e = f.comps(d, null).dial.getContext('2d').geom.filter((g) => g.op === 'ellipse').pop(); return e ? e.a[2] / e.a[3] : NaN; };
const rxOf = (p) => Math.max(0.01, Math.abs(Math.cos(p * Math.PI * 2)));
const near = (a, b) => Math.abs(a - b) < 1e-9;
{
  const d = new Date(Date.UTC(2026, 10, 28, 12)), tile = orbTile(d), truth = E.moonPhase(d);
  ok(Math.abs(truth - tile / 30) > 0.01, 'the chosen date shows the gap the report saw', truth.toFixed(3) + ' vs ' + (tile / 30).toFixed(3));
  const r = limb(face(), d);
  ok(near(r, rxOf(tile / 30)) && !near(r, rxOf(truth)), 'a live moon display draws the orb\'s tile, not the true phase', r + ' tile ' + rxOf(tile / 30) + ' true ' + rxOf(truth));
}
{
  // two instants of one calendar day either side of a tile's turn draw two tiles (the canvas cache
  // keys on the tile, not only on the day)
  let b = null;
  for (let k = 1; k < 30 && !b; k++) { const t = at(331, k, 0), lo = new Date(t - 60e3), hi = new Date(+t + 60e3); if (lo.toDateString() === hi.toDateString()) b = [lo, hi]; }
  const f = face(), r0 = limb(f, b[0]), r1 = limb(f, b[1]);
  ok(b && near(r0, rxOf(orbTile(b[0]) / 30)) && near(r1, rxOf(orbTile(b[1]) / 30)) && orbTile(b[0]) !== orbTile(b[1]),
    'the tile turns at the moon\'s day inside one calendar day', b[0].toISOString() + ' ' + r0 + ' / ' + r1);
}
{
  const r = limb(face(), E.previewDate());
  ok(near(r, rxOf(E.PREVIEW_MOON)) && E.moonShown(E.previewDate()) === E.PREVIEW_MOON, 'the preview pose keeps PREVIEW_MOON', r + '');
  const c = E.cycleDate(new Date(2026, 0, 1), 7);
  ok(E.moonShown(c) === 7 / 30, 'a cycled preview keeps its own tile');
}
{
  // a moon wheel turns continuously, from the true phase, as the orb's does
  const w = E.wheelSpec('moon'), d = new Date(Date.UTC(2026, 10, 28, 12));
  ok(near(w.at(d), E.moonPhase(d) * 29.530588853) && Math.abs(w.at(d) / 29.530588853 - E.moonTile(d) / 30) > 0.01, 'a moon wheel still reads the continuous phase', w.at(d) + '');
}

console.log((fails ? 'FAIL' : 'PASS') + ' headless-moon-tile: ' + (checked - fails) + '/' + checked);
process.exit(fails ? 1 : 0);
