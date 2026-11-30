#!/usr/bin/env node
'use strict';
// v1.9.5, the glass overlay (owner, 2026-11-27: "Implement the glass overlay", "add the zion specific
// ones as stock asset that can be selected", "implement the CRT line"). The suite holds:
//   1. the 4 -> 5 step: a schema-4 design is handed the numbers that draw its old pixels (luma, the
//      442 px cover, the 221 px edge, the lines' phase and order), a converter's schema-5 glare in an
//      older document is left alone, and the step is pure;
//   2. canonDesign: every overlay and line number held to its control, hostile ones included;
//   1b. the 5 -> 6 step: the stock glass photos become the looks drawn in code, numbers kept;
//   3. the Glass pane: the glass's choice (None, the three looks drawn in code, your own picture),
//      its numbers and a look's pattern in Fine-tune, the CRT lines, the readout, and what each
//      pick writes (the stock photos and their loader are gone since schema 6).
// The pixels (the old look kept, Orb Studio's light, the lines in the baked glass) are bake-parity's
// crt and glass-overlay cases and glass-pixels.page's.
//
//   node headless-glass-overlay.test.js
const S = require('./headless-stub.js');
const fs = require('fs');
const path = require('path');
const nodeCrypto = require('crypto');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x === undefined ? '' : '  [' + x + ']')); if (!c) fails++; };
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
DCLogic.prototype.forceUpdate = function () { };
const Comp = global.ClockLogic(DCLogic);
const W = OrbStudio.words('clock');
const clone = (o) => JSON.parse(JSON.stringify(o));
const fixture = (n) => JSON.parse(fs.readFileSync(path.join(__dirname, '..', '_fixtures', n), 'utf8'));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  // ---- 1. the 4 -> 5 step ---------------------------------------------------------------------
  const step = Comp.migrateGlassOverlay, it0 = new Comp({});
  ok(typeof step === 'function' && it0.DESIGN_SCHEMA === 6 && it0.DESIGN_MIGRATE[4] === step && it0.DESIGN_MIGRATE[5] === Comp.migrateGlassDrawn && Object.keys(it0.DESIGN_MIGRATE).join() === '1,2,3,4,5',
    'the clock reads schema 6: its step from 4 is migrateGlassOverlay, from 5 migrateGlassDrawn', it0.DESIGN_SCHEMA + ' ' + Object.keys(it0.DESIGN_MIGRATE));
  const hostText = fs.readFileSync(path.join(__dirname, '..', 'clock-host.js'), 'utf8');
  ok(/schema: 6,/.test(hostText) && /4: Base\.migrateGlassOverlay/.test(hostText) && /5: Base\.migrateGlassDrawn/.test(hostText), 'the hub’s host declares the same schema and the same steps');
  const ej = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'editor.json'), 'utf8'));
  ok(ej.schema === 6 && ej.runtime.indexOf('stock@1') < 0, 'editor.json: schema 6, and no stock runtime asked for', JSON.stringify([ej.schema, ej.runtime]));
  const F4 = fixture('schema-4.orbdesign'), before = JSON.stringify(F4), m4 = step(F4);
  ok(JSON.stringify(F4) === before, 'the step is pure: the document it is handed is untouched');
  ok(m4.design.glare.mode === 'luma' && m4.design.glare.scale === 442 / 466 && m4.design.glare.edge === 221 && m4.design.glare.opacity === 0.45 && m4.design.glare.art === F4.design.glare.art,
    'a schema-4 light glare keeps its pixels: white light (luma), the 442 px cover, the 221 px dial edge, its strength', JSON.stringify(m4.design.glare));
  ok(m4.design.crt.edge === 221 && m4.design.crt.phase === 2 && m4.design.crt.over === true && m4.design.crt.spacing === 3,
    'and its lines: from y 11 (phase 11 mod 3), inside the dial, over the glare as schema 4 drew them', JSON.stringify(m4.design.crt));
  const asis = step({ schema: 4, design: { comps: [], glare: { art: 'a', mode: 'asis' } } }).design.glare;
  ok(asis.mode === 'asis' && asis.scale === 442 / 466 && asis.edge === 221, 'an as-is glare stays as it is, placed as schema 4 placed it', JSON.stringify(asis));
  const lines = [2, 3, 4, 5, 6, 7, 8].map((sp) => step({ schema: 4, design: { comps: [], crt: { strength: 0.35, spacing: sp, weight: 1 } } }).design.crt);
  ok(lines.every((c, i) => c.phase === 11 % (i + 2) && c.edge === 221 && !c.over), 'lines alone: every spacing keeps its first line at y 11, and nothing over them', lines.map((c) => c.phase).join());
  const conv = { schema: 3, design: { comps: [], glare: { art: 'g', mode: 'light', opacity: 0.74, scale: 1.14, edge: 233 }, crt: { strength: 0.5, spacing: 3, weight: 1, edge: 233, phase: 0 } } };
  const mc = step(conv);
  ok(JSON.stringify(mc.design) === JSON.stringify(conv.design), 'a glare and lines that already carry schema 5’s placement (a converter’s) are left as they are', JSON.stringify(mc.design));
  const none = { schema: 4, design: { comps: [{ id: 'h1', type: 'hand', shows: 'hour' }] } };
  ok(JSON.stringify(step(none)) === JSON.stringify(none) && step(none) !== none, 'a design with nothing in its glass comes back a copy of itself');
  ok(JSON.stringify(step({ schema: 4 })) === '{"schema":4}', 'a document with no design is returned as it is');
  const canonM = E.canonDesign(clone(m4.design));
  ok(canonM.glare.scale === 442 / 466 && canonM.glare.edge === 221 && canonM.glare.mode === 'luma' && canonM.crt.edge === 221 && canonM.crt.phase === 2 && canonM.crt.over === true,
    'canonDesign keeps every number the step wrote', JSON.stringify([canonM.glare, canonM.crt]));

  // ---- 1b. the 5 -> 6 step: the stock photos become the looks drawn in code --------------------
  {
    const six = Comp.migrateGlassDrawn, LOOK = Comp.GLASS_PHOTO_LOOK, shas = Object.keys(LOOK);
    const big = nodeCrypto.randomBytes(200001);
    ok([Buffer.alloc(0), Buffer.from('abc'), Buffer.alloc(55, 7), Buffer.alloc(56, 7), Buffer.alloc(64, 9), big].every((b) => Comp.sha256Hex(new Uint8Array(b)) === nodeCrypto.createHash('sha256').update(b).digest('hex')),
      'the step’s own SHA-256 agrees with node’s (empty, abc, the 55/56/64-byte edges, 200 KB)');
    ok(shas.length === 3 && LOOK[shas[0]] === 'room' && LOOK[shas[1]] === 'cracked' && LOOK[shas[2]] === 'cracked-top', 'three photos known by sha-256: glare, cracked-1, cracked-2', JSON.stringify(LOOK));
    const placed = { mode: 'light', opacity: 0.61, scale: 1.3, rotate: 40, x: -12, y: 7, edge: 200 };
    const docOf = (art, rec, extra) => ({ schema: 5, dial: 'plain', design: Object.assign({ comps: [], glare: Object.assign({ art }, placed) }, extra || {}), art: true, assets: rec ? [rec, { id: 'other-1', dataUrl: 'data:image/png;base64,AAAA' }] : [] });
    // each photo by the three ways a document names its bytes
    ['room', 'cracked', 'cracked-top'].forEach((look, i) => {
      const h = shas[i], id = 'glass-x-' + h.slice(0, 8);
      const byRef = six(docOf(id, { id, dataUrl: 'orb-asset:' + h }));
      const bySha = six(docOf(id, { id, sha256: h }));            // a record that states the hash and carries no bytes
      const byId = six(docOf(id, null));
      [byRef, bySha].forEach((m) => ok(JSON.stringify(m.design.glare) === JSON.stringify(Object.assign({ gen: look }, placed)) && !m.assets.some((a) => a.id === id) && m.assets.some((a) => a.id === 'other-1'),
        look + ': the photo becomes the look, every number kept, seed 1, the photo dropped from the assets and the rest kept', JSON.stringify([m.design.glare, m.assets.map((a) => a.id)])));
      ok(byId.design.glare.gen === look && !('art' in byId.design.glare), look + ': a design with no asset record is known by the stock pick’s id', JSON.stringify(byId.design.glare));
    });
    // a picture of your own: the bytes are hashed and do not match, so nothing changes
    const own = docOf('mine-12345678', { id: 'mine-12345678', dataUrl: 'data:image/png;base64,' + big.toString('base64') });
    ok(JSON.stringify(six(own)) === JSON.stringify(own), 'your own picture (its bytes hashed) is left exactly as it is');
    // bytes win over what a record claims: inline bytes that are not the photo are not the photo
    const liar = docOf('glass-glare-' + shas[0].slice(0, 8), { id: 'glass-glare-' + shas[0].slice(0, 8), dataUrl: 'data:image/png;base64,AAAA', sha256: 'f'.repeat(64) });
    ok(JSON.stringify(six(liar)) === JSON.stringify(liar), 'a record whose bytes and sha are not a stock photo’s is left alone, whatever its id says');
    // a photo something else still names stays in the assets
    const shared = docOf('glass-y-' + shas[1].slice(0, 8), { id: 'glass-y-' + shas[1].slice(0, 8), dataUrl: 'orb-asset:' + shas[1] }, { wdArt: 'glass-y-' + shas[1].slice(0, 8) });
    const ms = six(shared);
    ok(ms.design.glare.gen === 'cracked' && ms.assets.some((a) => a.id === 'glass-y-' + shas[1].slice(0, 8)), 'a photo the dial also wears keeps its bytes for the dial');
    // pure and idempotent
    const d0 = docOf('glass-z-' + shas[2].slice(0, 8), { id: 'glass-z-' + shas[2].slice(0, 8), dataUrl: 'orb-asset:' + shas[2] }), b0 = JSON.stringify(d0), once = six(d0), twice = six(once);
    ok(JSON.stringify(d0) === b0 && JSON.stringify(twice) === JSON.stringify(once) && twice !== once, 'pure (its input untouched) and idempotent (a second pass changes nothing)');
    ok(JSON.stringify(six({ schema: 5 })) === '{"schema":5}' && JSON.stringify(six({ schema: 5, design: { comps: [] } })) === '{"schema":5,"design":{"comps":[]}}', 'no design, or no glare: returned as it is');
    ok(E.canonDesign(clone(once.design)).glare.gen === 'cracked-top', 'canonDesign keeps what the step wrote');
  }

  // ---- 2. canonDesign, hostile numbers ---------------------------------------------------------
  const cg = (g) => E.canonDesign({ comps: [], glare: Object.assign({ art: 'p' }, g) }).glare;
  const hv = [cg({ scale: NaN, rotate: NaN, x: NaN, y: NaN, opacity: NaN, edge: NaN }), cg({ scale: 1e9, rotate: 1e9 + 7, x: 1e9, y: -1e9, opacity: 1e9, edge: 1e9 }),
    cg({ scale: -3, rotate: -30, x: -5.6, y: 12.4, opacity: -1, edge: -5 }), cg({ scale: 'x', rotate: '45', mode: 'evil', x: '<b>' })];
  ok(JSON.stringify(hv[0]) === JSON.stringify({ art: 'p', mode: 'light', opacity: 0.5 }), 'NaN everywhere: the defaults, and no field for any of them', JSON.stringify(hv[0]));
  ok(hv[1].scale === 2.5 && hv[1].x === 200 && hv[1].y === -200 && hv[1].opacity === 1 && !('edge' in hv[1]) && hv[1].rotate === (1e9 + 7) % 360,
    'huge numbers: size 2.5, moved at most 200 px, strength 1, the whole glass, a turn of the circle', JSON.stringify(hv[1]));
  ok(hv[2].scale === 0.1 && hv[2].rotate === 330 && hv[2].x === -6 && hv[2].y === 12 && hv[2].opacity === 0.05 && hv[2].edge === 1,
    'negative and fractional: size 0.1, -30 degrees is 330, whole pixels, strength 0.05, an edge of 1 px', JSON.stringify(hv[2]));
  ok(!('scale' in hv[3]) && hv[3].rotate === 45 && hv[3].mode === 'light' && !('x' in hv[3]), 'text: a number that reads is taken, a mode the clock has not got is Light only, the rest are no field', JSON.stringify(hv[3]));
  const cc = (c) => E.canonDesign({ comps: [], crt: c }).crt;
  const cv = [cc({ strength: 0.5, spacing: 3, weight: 1, phase: 7, edge: 999, over: 'yes' }), cc({ strength: NaN, spacing: NaN, weight: NaN, phase: -1, edge: 100.6 })];
  ok(JSON.stringify(cv[0]) === JSON.stringify({ strength: 0.5, spacing: 3, weight: 1, phase: 1 }), 'lines: a phase past the spacing wraps, an edge past the glass is the glass, only true is over', JSON.stringify(cv[0]));
  ok(JSON.stringify(cv[1]) === JSON.stringify({ strength: 0.35, spacing: 3, weight: 1, phase: 2, edge: 101 }), 'and NaN lines are the defaults, a negative phase wraps, the edge a whole pixel', JSON.stringify(cv[1]));
  ok(!('glare' in E.canonDesign({ comps: [], glare: { mode: 'light' } })) && !('glare' in E.canonDesign({ comps: [], glare: { art: 7 } })), 'an overlay with no picture is no field');
  // the glass drawn in code (owner 2026-11-28): a look by name and seed stands where a picture would
  const gg = (g) => E.canonDesign({ comps: [], glare: g }).glare;
  ok(Object.keys(E.GLASS_GEN).join() === 'room,cracked,cracked-top' && E.GLASS_GEN.room.mode === 'light' && E.GLASS_GEN.cracked.mode === 'asis' && E.GLASS_GEN['cracked-top'].mode === 'asis',
    'three looks drawn in code, each with the blend of the photo it stands for', Object.keys(E.GLASS_GEN).join());
  ok(JSON.stringify(gg({ gen: 'room' })) === JSON.stringify({ gen: 'room', mode: 'light' }) && JSON.stringify(gg({ gen: 'cracked', seed: 1 })) === JSON.stringify({ gen: 'cracked', mode: 'asis' }),
    'a look alone: its own blend, and seed 1 is no field', JSON.stringify([gg({ gen: 'room' }), gg({ gen: 'cracked', seed: 1 })]));
  const gh = [gg({ gen: 'cracked-top', seed: 1e12, art: 'p', mode: 'light', opacity: 0.74, scale: 1.14, rotate: 30, x: -12 }), gg({ gen: 'room', seed: -4.6 }), gg({ gen: 'room', seed: 'x' }), gg({ gen: 'room', seed: 41.6 })];
  ok(JSON.stringify(gh[0]) === JSON.stringify({ gen: 'cracked-top', seed: 999999, mode: 'light', opacity: 0.74, scale: 1.14, rotate: 30, x: -12 }),
    'a look keeps every placement number a photo keeps, a blend it is given, and no picture; a huge seed is the last one', JSON.stringify(gh[0]));
  ok(!('seed' in gh[1]) && !('seed' in gh[2]) && gh[3].seed === 42, 'a seed under 1 or that does not read is seed 1, and a seed is a whole number', JSON.stringify(gh.slice(1)));
  ok(!('glare' in E.canonDesign({ comps: [], glare: { gen: 'toString' } })) && !('glare' in E.canonDesign({ comps: [], glare: { gen: '__proto__' } })) && gg({ gen: 'evil', art: 'p' }).art === 'p' && !('gen' in gg({ gen: 'evil', art: 'p' })),
    'a look the clock has not got is no look: no field alone, the picture kept beside one');

  // ---- 3. the Glass pane --------------------------------------------------------------------
  const mount = (dial, st) => {
    const it = new Comp({});
    it.ready = true; it.rendering = false; it.budget = () => ({ fps: 8, dev: { pace: 8, cross: 0, cov: 0, why: '' } });
    Object.assign(it.state, { dial, playing: false, hidden: {}, tab: 'glass', step: 'finish', sel: null, selKind: null }, st || {});
    it.state.designs = { [dial]: E.canonDesign(clone(E.PRESETS[dial].design)) };
    return it;
  };
  const rows = (it) => it.renderVals().fields.filter((f) => f && f.isRow);
  const byKey = (it, k) => rows(it).find((f) => f.key === k);
  const it = mount('sectional');
  // v1.9.8 (owner 2026-11-28): one Glass picker, the crystal and the glass in one grid of tiles
  const gp = (x) => x.renderVals().glassPick;
  const tiles = (x, g) => gp(x)[g].opts;
  const photoOn = (x) => (tiles(x, 'photo').find((o) => o.on) || {}).key;
  const crystalOn = (x) => tiles(x, 'crystal').filter((o) => o.on).map((o) => o.key).join();
  ok(!!gp(it) && gp(it).label === W('layer.glass') && gp(it).crystal.label === 'Crystal' && gp(it).photo.label === W('clock.glass-overlay-head'),
    'the Glass pane has one picker: Crystal, then In the glass', gp(it) && JSON.stringify([gp(it).label, gp(it).crystal.label, gp(it).photo.label]));
  ok(tiles(it, 'crystal').map((o) => o.key).join() === Object.keys(E.GLASS_STYLES).map((k) => 'c:' + k).join() && crystalOn(it) === 'c:' + (it.state.glassStyle || 'domed'),
    'a crystal tile each, the design’s crystal marked', tiles(it, 'crystal').map((o) => o.key + (o.on ? '*' : '')).join());
  ok(tiles(it, 'photo').map((o) => o.key).join() === 'p:none,p:gen:room,p:gen:cracked,p:gen:cracked-top,p:own' && photoOn(it) === 'p:none',
    'the glass tiles: No photo, the three looks drawn in code, Your own picture last; No photo marked', tiles(it, 'photo').map((o) => o.key + ':' + o.label).join(' | '));
  ok(tiles(it, 'photo').slice(1, 4).map((o) => o.label).join('|') === 'Room glare|Cracked glass|Cracked glass (top)' && tiles(it, 'photo').every((o) => typeof o.ref === 'function'),
    'each look is named in words, and every tile draws the real result', tiles(it, 'photo').map((o) => o.label).join('|'));
  ok(typeof it.loadGlassStock === 'undefined' && typeof it.pickGlassStock === 'undefined' && !('GLASS_STOCK_BASE' in it), 'no stock pictures are fetched: the stock loader is gone');
  const ownT = tiles(it, 'photo')[4];
  ok(ownT.own && !ownT.has && typeof ownT.onFile === 'function' && typeof ownT.lib === 'function' && /image\/png/.test(ownT.accept) && /svg/.test(ownT.accept) && ownT.label === W('clock.your-own-overlay'),
    'Your own picture: a file (where the host takes one) and Your library (where it offers it)', JSON.stringify(ownT.accept));
  ok(!byKey(it, 'clock.glass-overlay') && !byKey(it, 'clock.your-own-overlay'), 'the two old rows are gone: the picker is the choice');
  ok(!byKey(it, 'clock.overlay-strength') && !byKey(it, 'clock.on-the-orb') && !byKey(it, 'clock.glass-pattern'), 'with no overlay and no lines there are no numbers to set and nothing to cost');
  const g = OrbStudio.depthGroups(it.renderVals().fields, it.renderVals().depth);
  ok(g.look.some((r) => r.key === 'clock.screen-lines'), 'the screen lines show first (Look)', g.look.filter((r) => r.isRow).map((r) => r.key).join());
  // the crystal: a pick writes glassStyle and nothing of the glass
  Object.assign(it.state, { glassStyle: 'domed' });
  tiles(it, 'crystal').find((o) => o.key === 'c:flat').pick();
  ok(it.state.glassStyle === 'flat' && crystalOn(it) === 'c:flat' && !('glare' in it.design()), 'picking a crystal sets it, marks it, and lays no photo');
  // a look: drawn in code, at Orb Studio's own start (0.74, 1.14) and the look's blend, the old placement gone
  it.upd((d) => { d.glare = { art: 'x', mode: 'asis', opacity: 0.2, rotate: 40, x: 9 }; });
  tiles(it, 'photo').find((o) => o.key === 'p:gen:room').pick();
  let gl = it.design().glare;
  ok(JSON.stringify(gl) === JSON.stringify({ gen: 'room', mode: 'light', opacity: 0.74, scale: 1.14 }), 'picking Room glare lays the look at its own start, the old picture and placement gone', JSON.stringify(gl));
  ok(photoOn(it) === 'p:gen:room' && it.state.glassStyle === 'flat' && crystalOn(it) === 'c:flat', 'and its tile is the one chosen, the crystal kept under it and still marked', JSON.stringify([photoOn(it), crystalOn(it)]));
  tiles(it, 'photo').find((o) => o.key === 'p:gen:cracked').pick();
  gl = it.design().glare;
  ok(gl.gen === 'cracked' && gl.mode === 'asis' && photoOn(it) === 'p:gen:cracked' && /Cracked glass/.test(it.state.status), 'Cracked glass: laid as it is, chosen, and said on the status line', JSON.stringify([gl, it.state.status]));
  const fine = ['clock.glass-pattern', 'clock.overlay-blend', 'clock.overlay-strength', 'clock.overlay-size', 'clock.overlay-rotate', 'clock.overlay-across', 'clock.overlay-up'];
  ok(fine.every((k) => byKey(it, k)), 'a look brings its numbers: pattern, laid as, strength, size, rotate, move across, move up', fine.filter((k) => !byKey(it, k)).join());
  const g2 = OrbStudio.depthGroups(it.renderVals().fields, it.renderVals().depth);
  ok(fine.every((k) => g2.fine.some((r) => r.key === k)), 'and they are in Fine-tune', g2.fine.filter((r) => r.isRow).map((r) => r.key || r.label).join());
  // the pattern: the slider writes the seed; Shuffle always moves to another one
  ok(byKey(it, 'clock.glass-pattern').valText === 'No. 1', 'the pattern reads No. 1 for a fresh look', byKey(it, 'clock.glass-pattern').valText);
  byKey(it, 'clock.glass-pattern').on({ target: { value: '37' } });
  ok(it.design().glare.seed === 37 && byKey(it, 'clock.glass-pattern').valText === 'No. 37', 'the pattern slider writes the seed', JSON.stringify(it.design().glare));
  const shuf = rows(it).concat(it.renderVals().fields.filter((f) => f && f.isChips)).find((f) => f.isChips && f.opts && f.opts.some((o) => o.label === W('clock.glass-shuffle')));
  const seen = new Set();
  const seedOf = () => { const sd = it.design().glare.seed; return sd == null ? 1 : sd; };   // pattern 1 is the default: the design stores it as absent
  for (let i = 0; i < 20; i++) { const was = seedOf(); shuf.opts[0].pick(); const now = seedOf(); seen.add(now); if (now === was || !(now >= 1 && now <= 999) || now !== Math.round(now)) { seen.add('bad'); break; } }
  ok(!!shuf && !seen.has('bad') && seen.size > 3, 'Shuffle the pattern always gives another whole pattern from 1 to 999', [...seen].join(','));
  ok(E.canonDesign(clone(it.design())).glare.seed === it.design().glare.seed, 'and the seed survives canonDesign');
  byKey(it, 'clock.overlay-rotate').on({ target: { value: '90' } });
  byKey(it, 'clock.overlay-up').on({ target: { value: '30' } });
  byKey(it, 'clock.overlay-size').on({ target: { value: '1.5' } });
  byKey(it, 'clock.overlay-blend').opts.find((o) => o.label === W('clock.light-only')).pick();
  const g3 = it.design().glare;
  ok(g3.rotate === 90 && g3.y === -30 && g3.scale === 1.5 && g3.mode === 'light' && g3.gen === 'cracked', 'the sliders write the design: rotate 90, up 30 px is y -30, size 1.5, laid as Light only', JSON.stringify(g3));
  ok(byKey(it, 'clock.overlay-blend').opts.length === 2, 'Light only or As it is: two choices');
  // the readout: a look carries no picture bytes; the dial's own glass carries it
  let rd = byKey(it, 'clock.on-the-orb');
  ok(!!rd && /No extra work per frame/.test(rd.valText) && /515,604 B/.test(rd.valText) && !/KB more in the theme file/.test(rd.valText), 'the readout: no extra work in a glass drawn anyway, and no picture in the theme for a look', rd && rd.valText);
  Object.assign(it.state, { glassStyle: 'none', caseStyle: 'none' });
  rd = byKey(it, 'clock.on-the-orb');
  ok(!!rd && /^Adds the glass row/.test(rd.valText), 'with no glass or case of its own the readout says the overlay adds the glass row', rd && rd.valText);
  // the lines
  byKey(it, 'clock.screen-lines').opts.find((o) => o.label === W('clock.crt-lines')).pick();
  ok(JSON.stringify(it.design().crt) === JSON.stringify({ strength: 0.35, spacing: 3, weight: 1 }) && ['clock.line-strength', 'clock.line-spacing', 'clock.line-weight'].every((k) => byKey(it, k)),
    'CRT lines on: 0.35, 3 px, 1 px, with their three sliders', JSON.stringify(it.design().crt));
  // your own picture: pickArt's tail, laid as light when the picture has no alpha of its own
  it.pickGlassOwn('mine-1234abcd');
  const own = it.design().glare;
  ok(own.art === 'mine-1234abcd' && own.mode === 'light' && own.opacity === 0.74 && !('scale' in own) && !('gen' in own), 'your own picture starts at the full glass, Light only, 0.74', JSON.stringify(own));
  ok(photoOn(it) === 'p:own' && tiles(it, 'photo')[tiles(it, 'photo').length - 1].has === true && !byKey(it, 'clock.glass-pattern'), 'and its tile, last, is drawn and chosen; a picture has no pattern');
  rd = byKey(it, 'clock.on-the-orb');
  E.assetRestore([{ id: 'mine-1234abcd', dataUrl: 'data:image/png;base64,' + Buffer.alloc(3000).toString('base64') }]);
  rd = byKey(it, 'clock.on-the-orb');
  ok(!!rd && /KB more in the theme file/.test(rd.valText), 'your own picture’s bytes ride in the theme, and the readout says so', rd && rd.valText);
  tiles(it, 'photo').find((o) => o.key === 'p:none').pick();
  ok(!('glare' in it.design()) && 'crt' in it.design(), 'None takes the overlay away and leaves the lines');
  // v1.9.8: the names are the site's, letter for letter (orb-os-net assetName keeps [A-Za-z0-9 ._'()-])
  {
    const siteName = (raw) => raw.normalize('NFC').replace(/[^A-Za-z0-9 ._'()-]+/g, ' ').replace(/ {2,}/g, ' ').replace(/^[ .]+|[ .]+$/g, '').slice(0, 60).replace(/^[ .]+|[ .]+$/g, '');
    const names = Object.keys(E.GLASS_GEN).map((g0) => it.glassLookName(g0));
    ok(names.every((n) => siteName(n) === n) && names[2] === 'Cracked glass (top)', 'every look’s name is one the site keeps as it is', names.join(' | '));
  }
  // the tiles draw the real result: a crystal tile with the design's glass laid in it, a glass tile
  // under the design's crystal (the engine's glassLayer is asked for the tile's own crystal)
  {
    const T = mount('sectional', { glassStyle: 'box' });
    const asked = [], laid = [];
    const gL = E.glassLayer; E.glassLayer = (o) => { asked.push(o.glassStyle); return gL(o); };
    T.layGlassPhoto = (x, ph) => laid.push(ph.gen + ':' + ph.opacity + ':' + ph.seed);
    T.face = () => ({ outer: document.createElement('canvas') }); T.gt = [{}]; T.base = {};
    const cmp = E.compose; E.compose = () => {};
    const el = () => { const c = document.createElement('canvas'); c.width = c.height = 96; return c; };
    T.gpEls = { 'c:flat': el(), 'p:gen:cracked-top': el(), 'p:none': el() };
    T.drawGlassPick('p:gen:cracked-top'); T.drawGlassPick('p:none');
    ok(asked.join() === 'box,box' && laid.join() === 'cracked-top:0.74:1', 'a look’s tile sits under the design’s crystal, at its own start; No photo lays nothing', JSON.stringify([asked, laid]));
    asked.length = 0; laid.length = 0;
    T.upd((d) => { d.glare = { gen: 'room', seed: 9, mode: 'light', opacity: 0.5 }; });
    T.drawGlassPick('c:flat');
    ok(asked.join() === 'flat' && laid.join() === 'room:0.5:9', 'a crystal tile wears the look the design wears, at its own numbers and pattern', JSON.stringify([asked, laid]));
    E.compose = cmp; E.glassLayer = gL;
  }

  console.log(fails ? 'RESULT: FAIL ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw ' + (e && e.stack || e)); process.exit(1); });
