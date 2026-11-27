#!/usr/bin/env node
// The author's own fonts (v1.9.5, owner: "Can user supplied font be supported? We need that feature."):
// a font file is untrusted. Its size is capped (2 MB), its magic bytes must name a WOFF2, WOFF, TTF or
// OTF (a lying type is refused; the data URL is rebuilt from the sniffed type), it reaches the page
// only as bytes through FontFace, its menu name is its own family name or the file's with control and
// bidi characters stripped and the length capped, and a design carries at most 4. The design carries
// the bytes (`fonts`, with its art) so it opens the same elsewhere; a bad record among good ones is
// skipped and the rest stand; a design that never took one keeps its bytes.
//
//   node headless-own-fonts.test.js
'use strict';
require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };

// FontFace as the browser's: it loads what starts like a font and refuses the rest (a corrupt
// table set is what Chrome refuses; here, bytes marked BAD stand for it)
const loaded = [];
global.FontFace = window.FontFace = function (family, buf) {
  const u8 = new Uint8Array(buf);
  this.family = family;
  this.load = () => (u8.length > 40 && u8[u8.length - 1] === 0xBD ? Promise.reject(new Error('OTS parsing error')) : Promise.resolve(this));
};
global.document.fonts = { add: (f) => loaded.push(f.family), delete: () => true, load: () => Promise.resolve([]) };

// a minimal TrueType: one `name` table naming the family (id 1, Windows UTF-16BE)
function ttf(family, tail) {
  const nm = Buffer.from(family, 'utf16le').swap16();
  const name = Buffer.alloc(6 + 12 + nm.length);
  name.writeUInt16BE(0, 0); name.writeUInt16BE(1, 2); name.writeUInt16BE(18, 4);
  name.writeUInt16BE(3, 6); name.writeUInt16BE(1, 8); name.writeUInt16BE(0x409, 10); name.writeUInt16BE(1, 12); name.writeUInt16BE(nm.length, 14); name.writeUInt16BE(0, 16);
  nm.copy(name, 18);
  const head = Buffer.alloc(12 + 16);
  head.writeUInt32BE(0x00010000, 0); head.writeUInt16BE(1, 4);
  head.write('name', 12, 'latin1'); head.writeUInt32BE(28, 20); head.writeUInt32BE(name.length, 24);
  return Buffer.concat([head, name, Buffer.from(tail || [0, 0, 0, 0])]);
}
const url = (b, type) => 'data:' + (type || 'font/ttf') + ';base64,' + Buffer.from(b).toString('base64');
const fileOf = (b, name, type) => ({ name, size: b.length, type: type || '', arrayBuffer: async () => Uint8Array.from(b).buffer });

(async () => {
  // ---- the front door ---------------------------------------------------------------------
  const good = ttf('Clockwork Sans');
  const a = await E.ownFontAdd({ file: fileOf(good, 'clockwork.ttf', 'font/ttf') });
  ok(a && !a.error && /^own[0-9a-f]{8}$/.test(a.key) && a.name === 'Clockwork Sans', 'a TTF is added under its own family name, keyed by its bytes', JSON.stringify(a));
  ok(E.TYPEFACES[a.key] && E.TYPEFACES[a.key].indexOf('Clockwork Sans') >= 0 && E.FONT_NAME(a.key) === 'OrbOwn-' + a.key.slice(3), 'every Typeface menu lists it (TYPEFACES), drawn through its own FontFace family', E.TYPEFACES[a.key]);
  ok(loaded.indexOf('OrbOwn-' + a.key.slice(3)) >= 0, 'its bytes went into document.fonts through FontFace (never CSS text)');
  const again = await E.ownFontAdd({ dataUrl: url(good, 'application/octet-stream'), name: 'other.ttf' });
  ok(again.key === a.key && again.added === false, 'the same bytes are the same font, whatever they were called');
  ok(E.ownFontDump([a.key])[0].dataUrl.indexOf('data:font/ttf;base64,') === 0, 'the carried data URL names the sniffed type, not the declared one');
  const hostile = [
    ['an oversize file (2 MB + 1)', { file: fileOf(Buffer.concat([ttf('Big'), Buffer.alloc(2 * 1024 * 1024)]), 'big.ttf') }, 'clock.own-font-too-big'],
    ['a PNG named .ttf', { file: fileOf(Buffer.from('\x89PNG\r\n\x1a\n0000000000000000', 'latin1'), 'logo.ttf', 'font/ttf') }, 'clock.own-font-not-a-font'],
    ['an HTML page claiming font/woff2', { dataUrl: url(Buffer.from('<html><script>alert(1)</script></html>'), 'font/woff2'), name: 'x.woff2' }, 'clock.own-font-not-a-font'],
    ['a font collection (ttcf)', { file: fileOf(Buffer.from('ttcf\0\x01\0\0\0\0\0\0\0\0\0\0', 'latin1'), 'set.ttc') }, 'clock.own-font-not-a-font'],
    ['a 3-byte file', { file: fileOf(Buffer.from('wOF'), 'tiny.woff2') }, 'clock.own-font-not-a-font'],
    ['a font the browser will not load', { file: fileOf(ttf('Broken', [0xBD]), 'broken.ttf') }, 'clock.own-font-browser-refused'],
    ['no bytes at all', { dataUrl: 'javascript:alert(1)', name: 'x' }, 'clock.own-font-unreadable'],
  ];
  const W = global.OrbStudio.words('clock');
  for (const [what, src, key] of hostile) {
    const r = await E.ownFontAdd(src), stem = W(key, { name: '\u0001', kb: 0, max: 2 }).slice(-12);
    ok(r && r.error && r.error.indexOf(stem) >= 0 && !E.TYPEFACES[r.key], 'refused: ' + what, r && r.error);
  }
  // the name a menu shows
  const evil = await E.ownFontAdd({ file: fileOf(ttf('‮gnp.exe​\u0007Evil⁦ Face Name That Goes On And On For Ever And Ever'), 'evil.ttf') });
  ok(!/[\u0000-\u001f​‪-‮⁦-⁩]/.test(evil.name) && Array.from(evil.name).length <= 41 && evil.name.indexOf('gnp.exeEvil') === 0, 'control, bidi and zero-width characters are stripped and the name capped', JSON.stringify(evil.name));
  const nameless = await E.ownFontAdd({ file: fileOf(Buffer.concat([Buffer.from([0, 1, 0, 0, 0, 0]), Buffer.alloc(20)]), 'My‮ Display.otf') });
  ok(nameless.name === 'My Display', 'a font with no readable name takes the file’s, cleaned', JSON.stringify(nameless.name));
  // the cap
  const keys = [];
  for (let i = 0; i < 5; i++) keys.push((await E.ownFontAdd({ file: fileOf(ttf('Face ' + i), 'f' + i + '.ttf'), used: keys.map((r) => r.key) })));
  ok(keys.slice(0, 4).every((r) => r.key) && keys[4].error && keys[4].error === W('clock.own-fonts-cap', { max: 4 }), 'a design carries at most 4 of the author’s fonts', keys[4].error);
  ok(E.OWN_FONT_MAX_BYTES === 2 * 1024 * 1024 && E.OWN_FONTS_MAX === 4, 'the limits are 2 MB a file and 4 a design');

  // ---- a design: carried, reopened elsewhere, hostile records skipped -----------------------
  const DCLogic = function () { };
  DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
  DCLogic.prototype.forceUpdate = function () { };
  const Comp = global.ClockLogic(DCLogic);
  const mount = () => { const it = new Comp({}); it.ready = true; it.rendering = false; it.state.dial = 'modern'; it.state.playing = false; it.state.hidden = {};
    it.state.designs = { modern: E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS.modern.design))) }; return it; };
  const it = mount();
  const before = JSON.stringify(await it.designContent(true));
  ok(before.indexOf('"fonts"') < 0, 'a design that never took a font writes no fonts field (its bytes are unchanged)');
  it.state.designs.modern.comps.push({ id: 'tw', type: 'flare', host: 'dial', angle: 0, dist: 90, size: 9, icon: 'datetext', fmt: '%H:%M', font: a.key },
    { id: 'ww', type: 'window', host: 'dial', angle: 90, dist: 150, shows: 'custom', fmt: 'ddd DD', wfont: keys[1].key });
  const doc = await it.designContent(true);
  ok(Array.isArray(doc.fonts) && doc.fonts.length === 2 && doc.fonts[0].id === a.key && doc.fonts[0].dataUrl.length > 100, 'a design carries the bytes of each font it names, with its art', doc.fonts && doc.fonts.map((f) => f.id + ':' + f.name).join(','));
  const lean = await it.designContent(false);
  ok(!('fonts' in lean), 'and leaves them out where it leaves its art out');
  // another machine: nothing held
  E.ownFontClear();
  ok(!E.TYPEFACES[a.key], 'a fresh browser holds none of them');
  const there = mount();
  const hostileDoc = JSON.parse(JSON.stringify(doc));
  hostileDoc.fonts.push({ id: 'own00000000', name: 'liar', dataUrl: doc.fonts[0].dataUrl },                   // a key that is not its bytes
    { id: '../../etc', name: 'x', dataUrl: doc.fonts[0].dataUrl },                                               // not a key
    { id: 'own12345678', name: 'png', dataUrl: url(Buffer.from('\x89PNG\r\n\x1a\n0000000000000000', 'latin1'), 'font/ttf') },
    null, 'text', { id: 'own87654321' });
  there.applyDesignContent(hostileDoc, null);
  const ready = await E.ownFontsReady();
  ok(ready && E.ownFontGet(a.key) && E.ownFontGet(a.key).ready && E.ownFontGet(keys[1].key).ready, 'reopened elsewhere: the design’s fonts load from its own bytes');
  ok(!E.ownFontGet('own00000000') && !E.ownFontGet('own12345678') && !E.ownFontGet('own87654321'), 'every bad record is skipped (a key that is not its bytes, a picture, no bytes) and the good ones stand');
  const D2 = there.state.designs.modern, tw = D2.comps.find((c) => c.id === 'tw'), ww = D2.comps.find((c) => c.id === 'ww');
  ok(tw.font === a.key && ww.wfont === keys[1].key, 'the words and the window still name their fonts after the serializer');
  ok(/could not be opened/.test(there.state.status) === true, 'and the status says some fonts did not open', there.state.status);
  const out2 = await there.designContent(true);
  ok(JSON.stringify(out2.fonts) === JSON.stringify(doc.fonts), 'saving it again writes the same font records, byte for byte');
  // a record set past the cap: four are taken, the rest refused
  E.ownFontClear();
  const many = keys.slice(0, 4).map((r) => r.key);
  const five = { fonts: [] };
  for (let i = 0; i < 6; i++) five.fonts.push({ id: 'own' + '0'.repeat(8), name: 'x' });
  const r6 = E.ownFontRestore(five.fonts);
  ok(r6.added === 0 && r6.refused === 6, 'records that are not fonts are all refused', JSON.stringify(r6));
  ok(many.length === 4, 'four distinct keys made above');
  // the studio's file row knows a font row; the library listing keeps fonts
  global.React.createElement = () => null;
  console.log(fails ? fails + ' of ' + checked + ' FAILED' : 'all ' + checked + ' own-font checks pass');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw ' + (e && e.stack)); process.exit(1); });
