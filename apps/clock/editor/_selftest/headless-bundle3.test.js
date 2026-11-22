#!/usr/bin/env node
// Mirror suite for the browser's FORMAT 3 bundle writer.
//
// D33 puts the product's format logic in the browser, so orbtheme-baker.js now emits
// FORMAT 3 as well as FORMAT 2, and one container can theme several apps. Four
// implementations read the one layout: tools/orbbundle.py (the authority), main/art/
// orb_bundle.c (the device's door), orbnet's themecontainer.go (the hub's pre-gate), and
// the writer below. Nothing compiles the JS against the Python, so this suite does:
// make_bundle_fixture.py --vectors dumps the model that generated the committed
// tests/fixtures/format3-pair.orbtheme, the checks feed that model to writeBundle3, and
// the bytes must match the fixture exactly — not agree on the fields, match byte for
// byte, because every byte of the index and of the two CRCs is a promise a reader uses.
//
// The failure modes pinned here are the ones that do not crash. An index record read with
// the wrong alignment paints a dial whose element count is somebody's ABI pair. A blob
// whose CRC covers the wrong span installs and then resolves to garbage. A table packed
// without check_element ships a row the device paints wrongly instead of refusing it, and
// §29's rule that an OS-paced region is a SPRITE row would be a convention nobody enforces.
//
//   ~/.local/share/nodeenv-gorb/bin/node apps/clock/editor/_selftest/headless-bundle3.test.js
//
// Needs node and a python3 that can import the repo's own tools/. The writer leg needs
// nothing else; the bake-path leg shells out to tools/verify_js_bake.py, which compiles the
// shipped orb_clock3.c and so wants gcc and zlib — without them it prints a SKIP.
'use strict';
const { spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const B = require(require('./runtime-paths.js').BAKER);

const ROOT = require('./runtime-paths.js').ROOT;
const PY = process.env.B3_PY || 'python3';
const GEN = path.join(ROOT, 'tools', 'make_bundle_fixture.py');
const FIX = path.join(ROOT, 'tests', 'fixtures', 'format3-pair.orbtheme');
const SIDE = FIX.replace(/\.orbtheme$/, '.json');
const OUT = process.env.B3_VEC || '/tmp/bundle3_vectors';
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const hex = (u8) => Buffer.from(u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.length)).toString('hex');
const firstDiff = (a, b) => {
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) if (a[i] !== b[i]) return i;
  return a.length === b.length ? -1 : n;
};
// A refusal is the CHECK, so a writer that throws nothing has failed. Returns the message.
const refuses = (fn, want, name) => {
  let msg = null;
  try { fn(); } catch (e) { msg = String((e && e.message) || e); }
  if (msg === null) return ok(false, name, 'no refusal at all');
  ok(msg.toLowerCase().indexOf(want.toLowerCase()) >= 0, name, msg.slice(0, 100));
};

// ---- the reference model, from the Python that defines the format ----------
const run = spawnSync(PY, [GEN, '--vectors', OUT], { encoding: 'utf8', maxBuffer: 1 << 26 });
if (run.status !== 0) {
  console.log('the reference vectors could not be produced:\n' +
    (run.stderr || run.stdout).split('\n').slice(0, 12).join('\n'));
  console.log('0 checks run — needs python3 with the repo\u2019s tools/ importable');
  process.exit(1);
}
const M = JSON.parse(fs.readFileSync(path.join(OUT, 'model.json'), 'utf8'));
const fixture = Uint8Array.from(fs.readFileSync(FIX));
const side = JSON.parse(fs.readFileSync(SIDE, 'utf8'));
// Art travels as a file rather than as a description of how to draw it, because the art is
// opaque to write_bundle. Node pools small reads into a shared ArrayBuffer, so copy: a
// Buffer's .buffer is not the file.
const model = {
  name: M.name, serial: M.serial, bakedMs: M.baked_ms,
  sections: M.sections.map(s => Object.assign({}, s, {
    art: s.art_file ? Uint8Array.from(fs.readFileSync(path.join(OUT, s.art_file))) : new Uint8Array(0)
  }))
};
const js = B.writeBundle3(model).bytes;

// ---- 1. the bytes, against the fixture every other reader is pinned to -----
ok(js.length === fixture.length, 'the JS bundle is the fixture\u2019s length',
   js.length + ' vs ' + fixture.length);
ok(firstDiff(js, fixture) === -1,
   'the JS bundle matches the committed fixture byte for byte',
   'first difference at ' + firstDiff(js, fixture));
ok(hex(js) === hex(Uint8Array.from(fs.readFileSync(path.join(OUT, 'container.bin')))),
   'and it matches the Python\u2019s freshly written container, not just the copy on disk');

// ---- 2. the reference READER opens what the browser wrote ------------------
// Byte equality already proves the layout. This leg still earns its place: it is
// read_bundle exercising the JS bytes, so a writer and a fixture that drifted into
// agreeing with EACH OTHER rather than with the authority get caught here.
fs.writeFileSync(path.join(OUT, 'from_js.orbtheme'), Buffer.from(js));
const rb = spawnSync(PY, [GEN, '--read-back', path.join(OUT, 'from_js.orbtheme')],
                     { encoding: 'utf8', maxBuffer: 1 << 26 });
if (rb.status !== 0) {
  ok(false, 'the authority read the JS bytes back', String(rb.stderr).split('\n')[0]);
} else {
  const got = JSON.parse(rb.stdout);
  const same = (k) => JSON.stringify(got[k]) === JSON.stringify(side[k]);
  ok(same('bytes') && same('n_sections') && same('geom_size') && same('art_size') &&
     same('geom_off') && same('art_off') && same('geom_crc') && same('art_crc'),
     'the authority reads the JS bytes with the sidecar\u2019s own header numbers',
     got.geom_size + ' B region, ' + got.art_size + ' B art');
  ok(same('slugs') && same('n_elem') && same('frames'),
     'and the same sections, element counts and animated rows', got.slugs.join(','));
  ok(same('name') && same('abi'), 'and the same name and ABI stamp',
     got.name + ' v' + got.abi);
}

// ---- 3. the element table refuses what the device would refuse -------------
// §29's animated-region rule lives in these rows: an OS-paced region must be a SPRITE, so
// a LAYER or a STATUS row carrying frames is refused, and a BANK carrying EF_OS_ADV is
// refused. A writer that packs without check_element produces a file the device paints
// wrongly, which looks like bad art rather than like a bug.
const E = (o) => Object.assign(B.blankElement(), { n: 1, n_frames: 1 }, o);
const SPRITE = B.classId('sprite'), LAYER = B.classId('layer'), BANK = B.classId('bank');
const HAND = B.classId('hand'), TEXT = B.classId('text'), STATUS = B.classId('status');
refuses(() => B.packElements([E({ class: 99 })]), 'not a class this build knows', 'an unknown class id is refused');
// Bit 7 is EF_SMOOTH since the unified render path's slice 5, so the u8 column's eight
// bits are all named: the unknown bit moves past the byte, and the smooth bit is refused
// on a class the painter never turns.
refuses(() => B.packElements([E({ class: SPRITE, flags: 0x100 })]), 'unknown flag bits', 'an unknown flag bit is refused rather than zeroed');
refuses(() => B.packElements([E({ class: BANK, flags: B.EF_SMOOTH, n_frames: 4 })]), 'smoothing', 'the smooth bit is refused on a class the painter never turns');
refuses(() => B.packElements([E({ class: SPRITE, flags: B.AUX_F_SHADOW3 })]), 'rule for class aux',
        'the pointer shadow twin means nothing on another class, and the door says whose bit it is');
refuses(() => B.packElements([E({ class: SPRITE, order: 64 })]), 'depth rungs', 'an order past the rungs is refused');
refuses(() => B.packElements([E({ class: SPRITE, n_frames: 0 })]), 'n_frames: 0 draws nothing', 'a zero-frame row is refused');
// the window ends one frame past the baker's own bound (theme_schema.ELEM_FRAMES_MAX), so the
// check follows the bound when it moves (T6 took it from 360 to 1024 and left 350+11 inside)
refuses(() => B.packElements([E({ class: SPRITE, frame0: B.ELEM_FRAMES_MAX - 10, n_frames: 11 })]), 'run past the art region', 'a frame window past the bound is refused');
{ let why = ''; try { B.packElements([E({ class: SPRITE, frame0: B.ELEM_FRAMES_MAX - 11, n_frames: 11 })]); } catch (e) { why = e.message; } ok(!why, 'and a window that ends on the bound is not', why); }
refuses(() => B.packElements([E({ class: SPRITE, degrees: 36000 })]), 'is not a direction', 'a direction of 36000 is refused');
refuses(() => B.packElements([E({ class: LAYER, n_frames: 4 })]), 'composited, not animated', 'an animated LAYER row is refused (§29)');
refuses(() => B.packElements([E({ class: STATUS, n_frames: 4 })]), 'composited, not animated', 'an animated STATUS row is refused (§29)');
refuses(() => B.packElements([E({ class: BANK, n_frames: 4, flags: B.EF_OS_ADV })]), 'must not advance its frames', 'a BANK with EF_OS_ADV is refused (§29)');
refuses(() => B.packElements([E({ class: TEXT, flags: B.EF_OS_ADV })]), 'must not advance its frames', 'TEXT with EF_OS_ADV is refused');
refuses(() => B.packElements([E({ class: HAND, w: 40, h: 200, pivot_x: 40, pivot_y: 0 })]), 'outside its own', 'a HAND pivoting off its own plate is refused');
refuses(() => B.packElements([E({ class: TEXT, radius: 50 })]), 'places glyphs', 'a TEXT row with a radius is refused');
refuses(() => B.packElements([E({ class: SPRITE, scale16: 8 })]), 'below one sixteenth', 'a sub-1/16 scale is refused');
refuses(() => B.packElements([E({ class: SPRITE, slot: 0 }), E({ class: SPRITE, slot: 0, n: 2 })]),
        'two rows claim class', 'two rows claiming one (class, slot) are refused');
refuses(() => B.packElements([E({ class: SPRITE }), E({ class: LAYER, n: 1 })]), 'row identity 1 repeats', 'two rows sharing an identity are refused');
const tooMany = [];
// plan §53: a table holds 128 rows (theme_schema.ELEM_MAX), the 129th refuses
for (let i = 0; i < 129; i++) tooMany.push(E({ class: SPRITE, slot: i, n: i + 1 }));
refuses(() => B.packElements(tooMany), 'past the bound of 128', '129 rows are refused');
// D42: every row that moves is an AUX row on the clock's v6 stamp, and the writer refuses
// what the dial's row_check refuses (theme_schema.check_element, rule for rule).
{
  const AUX = B.classId('aux'), SEC = B.SOURCES.indexOf('second'), MIN = B.SOURCES.indexOf('minute');
  const R = (o) => E(Object.assign({ class: AUX, w: 8, h: 90, pivot_x: 4, pivot_y: 80, src: MIN,
                                     span: 3600, vmax: 60, cadence: 3, end: 0 }, o));
  ok(B.packElements([R({})]).length === 33, 'D42: a jumping minute row packs 33 words at v6');
  ok(B.unpackElements(B.packElements([R({ dx: -12, end: 1, span: 1800 })]), 1)[0].dx === -12,
     'D42: a travel round-trips signed');
  refuses(() => B.packElements([R({})], undefined, B.GEOM_ABI3), 'app row is 23 words',
          'D42: an app pack refuses a clock row’s columns');
  ok(B.packElements([R({ ease: 120 })]).length === 33, 'D41: a jumping minute may settle');
  refuses(() => B.packElements([R({ cadence: 1, ease: 120 })]), 'nothing to ease',
          'D41: a sweeping minute has nothing to ease');
  refuses(() => B.packElements([R({ src: SEC, cadence: 2, cad_arg: 1, ease: 120 })]),
          'nothing to ease', 'D41: a seconds step never settles');
  refuses(() => B.packElements([R({ ease: 1500 })]), 'at most a second', 'D41: an ease runs at most a second');
  refuses(() => B.packElements([R({ cadence: 2 })]), 'step 0', 'D41: step 0 is refused');
  refuses(() => B.packElements([R({ cadence: 4 })]), 'seconds hand', 'D41: stop-to-go on the minute is refused');
  refuses(() => B.packElements([R({ cadence: 0 })]), 'names when it moves', 'D42: a moving row names its cadence');
  refuses(() => B.packElements([R({ src: 0 })]), 'still row', 'D42: a still row names no motion');
  refuses(() => B.packElements([R({ dx: 40 })]), 'P1 must look like P0', 'D42: a wrap cannot travel');
  refuses(() => B.packElements([R({ span: 1800 })]), 'P1 must look like P0', 'D42: a wrap needs a whole turn');
  refuses(() => B.packElements([R({ kind: 2 })]), 'so it reads source text', 'theme-text §2.2: a text row reads the app\u2019s string');
  refuses(() => B.packElements([R({ vmax: 0 })]), 'not above vmin', 'D42: a domain must divide');
  refuses(() => B.packElements([R({ span: 0, end: 2 })]), 'goes nowhere', 'D42: a moving row goes somewhere');
  refuses(() => B.packElements([R({ cadence: 1, cad_arg: 31, src: SEC })]), '30 at most', 'D42: a sweep’s rate is the panel’s');
  refuses(() => B.packElements([E({ class: HAND, slot: 1, span: 3600, vmax: 12 })]), 'does not move',
          'D42: a HAND row names no drive');
  refuses(() => B.packElements([E({ class: SPRITE, dx: 3 })]), 'moving row’s question',
          'D42: a pose on a class that does not move is refused');
  refuses(() => B.checkClockRows([R({ src: SEC, cadence: 4, cad_arg: 585 })]),
          'no minute row jumps', 'D41: stop-to-go needs a jumping minute');
  ok(JSON.stringify(B.checkClockRows([R({}), R({ n: 2, slot: 1, src: SEC, cadence: 4, cad_arg: 585 })])) === '[1,15]',
     'D41: stop-to-go under a jumping minute is accepted, and asks for the sweep tier');
  refuses(() => B.checkClockRows([R({ src: SEC, cadence: 2, cad_arg: 4 }),
                                  R({ n: 2, slot: 1, src: SEC, cadence: 2, cad_arg: 2 })]),
          'one beat', 'D42: seconds rows agree on one beat');
  ok(JSON.stringify(B.checkClockRows([R({ src: SEC, cadence: 2, cad_arg: 4 })])) === '[0,4]',
     'D42: a stepping seconds row is the dial’s beat');
  refuses(() => B.checkClockRows([R({ slot: B.CLK_ROW_MAX })]), 'seats ' + B.CLK_ROW_MAX,
          'D42: the row cap is ' + B.CLK_ROW_MAX + ' (plan \u00a753; 32 before, 24 until the plane pool)');
  ok((() => { try { B.checkClockRows([R({ slot: 31 })]); return true; } catch (e) { return false; } })(), 'and ptr31 is a seat');
  refuses(() => B.checkClockRows([R({ slot: 1, src: 0, span: 0, vmax: 0, cadence: 0, flags: B.AUX_F_SHADOW3 })]),
          'no row before it', 'D42: a twin follows its row');
}
ok(B.packElements([E({ class: SPRITE, n_frames: 12, flags: B.EF_OS_ADV | B.EF_LOOP })]).length === B.ELEMENT_WORDS,
   'an animated SPRITE row — the legal shape — packs to one fixed row');
ok(B.packElements([E({ class: BANK, n_frames: 4 })]).length === B.ELEMENT_WORDS,
   'and a value-per-plate BANK without OS_ADV packs too');

// ---- 4. the D29 gate, at the boundary rather than near it ------------------
// The sums are the INSTALL's: geometry against the dial's table area, payload against what
// the banks have left. == cap is legal. C1 rewrote the cap check: it used to assert the
// literal 4128768 under a comment claiming those were orb_theme.c's own numbers, and that
// is exactly how four tools shipped a cap the device had not reported since Migration 1 —
// a test that asserts the shipped value cannot notice the shipped value is wrong. The cap
// is now asserted AGAINST the baker's exported ORB_THEME_SLOT_CAP, which the writer itself
// gates on, and the boundary is probed at the same exported figure, not near an old one.
ok(B.GEOM_CAP === 61440 && B.ART_CAP === B.ORB_THEME_SLOT_CAP &&
   B.ORB_THEME_SLOT_CAP === 8323072,
   'the caps are orb_theme.c\u2019s own numbers: ART_CAP imports the exported ORB_THEME_SLOT_CAP, the 8 MB slot less its 64 KB header block',
   B.GEOM_CAP + ' / ' + B.ART_CAP);
let threw = false; try { B.checkBudget3(61440, B.ART_CAP); } catch (e) { threw = true; }
ok(!threw, '== cap on both sums is legal');
refuses(() => B.checkBudget3(61441, 0), 'overrun the pixels', 'one byte of geometry past the cap is refused');
refuses(() => B.checkBudget3(0, B.ART_CAP + 1), 'larger than a slot', 'one byte of payload past the cap is refused');

// ---- 5. the read-side gates, in the device's refusal order -----------------
// A hub or editor that validates in its own order reports a reason the dial will never
// print, and the owner then chases a problem the card never had.
const fmt2 = Uint8Array.from(fs.readFileSync(path.join(OUT, 'container.bin')));
fmt2[4] = 2;                                             // FORMAT word, little-endian byte 0
refuses(() => B.parseBundle3(fmt2), 'takes format 3', 'a FORMAT 2 container is refused as a format');
const fixed = Uint8Array.from(fixture); fixed[112] ^= 0xff;
refuses(() => B.parseBundle3(fixed), 'checksum mismatch', 'a damaged header CRC is refused');
const torn = Uint8Array.from(fixture).subarray(0, 64);      // under the header's 128 bytes
refuses(() => B.parseBundle3(torn), 'too short to hold a theme header', 'a short file is refused');
const cut = Uint8Array.from(fixture).subarray(0, fixture.length - 4096);
refuses(() => B.verifyBundle3(cut), 'runs past the end', 'a container truncated mid-art is refused');
const dmg = Uint8Array.from(js); dmg[140] ^= 0x01;
refuses(() => B.verifyBundle3(dmg), 'checksum mismatch', 'a flipped bit in the geometry region is refused');

// ---- 6. what the writer itself refuses ------------------------------------
refuses(() => B.writeBundle3({ name: '', sections: model.sections }), 'needs a name',
        'a bundle with no name is refused (R4: it is the theme_id input)');
refuses(() => B.writeBundle3({ name: 'X', sections: [] }), 'exactly one section', 'an empty bundle is refused');
refuses(() => B.writeBundle3({ name: 'X', sections: [
  { slug: 'clock', elements: [E({ class: SPRITE })], art: new Uint8Array(64) },
  { slug: 'weather', elements: [E({ class: SPRITE })], art: new Uint8Array(64) }] }),
  'exactly one section', 'two apps are refused: a card stem names one owner');
const nine = [];
for (let i = 0; i < 9; i++) nine.push({ slug: 'app' + i, elements: [E({ class: SPRITE })], art: new Uint8Array(64) });
refuses(() => B.writeBundle3({ name: 'X', sections: nine }), 'exactly one section', 'nine sections are refused');
refuses(() => B.writeBundle3({ name: 'X', sections: [
  { slug: 'clock', elements: [E({ class: SPRITE })], art: new Uint8Array(64) },
  { slug: 'clock', elements: [E({ class: SPRITE })], art: new Uint8Array(64) }] }),
  'twice', 'one slug listed twice is refused by the loop before the count gate (belt and braces)');
refuses(() => B.writeBundle3({ name: 'X', sections: [{ slug: 'Clock', elements: [E({ class: SPRITE })] }] }),
  'lowercase a-z 0-9 _', 'an uppercase slug is refused');
refuses(() => B.writeBundle3({ name: 'X', sections: [{ slug: 'a'.repeat(24), elements: [E({ class: SPRITE })] }] }),
  'lowercase a-z 0-9 _ of 1..23', 'a 24-char slug is refused');
refuses(() => B.writeBundle3({ name: 'X', sections: [{ slug: 'app' }] }),
  'neither elements nor art',
  'a section with elements and no art is legal (D31); one with NEITHER is refused');
ok(B.writeBundle3({ name: 'X', sections: [{ slug: 'app', elements: [E({ class: SPRITE })] }] }).artSize === 0,
   'and a table-only section really does write with an empty bank', 'art_size 0');
refuses(() => B.writeBundle3({ name: 'X', sections: [{ slug: 'app', art: new Uint8Array(64),
  sprites: [{ off: 0, size: 65, w: 1, h: 1 }] }] }),
  'runs past its own bank', 'a sprite catalogue pointing past its bank is refused');
// A name past the field is REFUSED by both writers, never cut in half: the header's name
// is the theme's identity, so a truncated one files the theme under the hash of a string
// its owner never typed. _setword learned this after the JS port was written, and the two
// now agree by this check rather than by whoever last read the other file.
const longName = 'Chronometer of the Long Now '.repeat(3);
refuses(() => B.packHeader3({ name: longName, geomSize: 0, geomCrc: 0, artSize: 0,
                              artCrc: 0, nSections: 1, artOff: 4096 }),
        'the header holds at most', 'a past-field name is refused by the browser writer');
const cutPy = spawnSync(PY, ['-c',
  'import sys; sys.path.insert(0, sys.argv[1]); import orbbundle as ob; ' +
  'ob.pack_header3(sys.argv[2], 1, 0, 0, 4096, 0, 0)',
  path.join(ROOT, 'tools'), longName], { encoding: 'utf8', maxBuffer: 1 << 20 });
ok(cutPy.status !== 0 && /header holds at most/.test(cutPy.stderr),
   'and the authority refuses the same name for the same reason',
   String(cutPy.stderr).trim().split('\n').pop());
ok(!B.nameOk(longName), 'and nameOk tells the studio before the bake, not after',
   B.nameBytes(longName) + ' > ' + (B.NAME_MAX - 1));

// ---- 7. the round trip, through the browser's own reader -------------------
// writeBundle3 then verifyBundle3 is the shortest path that catches a writer whose offsets
// disagree with its own reader, which is the bug class the D26 refusal sentences exist for.
const back = B.verifyBundle3(js);
ok(back.header.name === side.name && back.header.nSections === side.n_sections,
   'the browser reader opens what the browser wrote', back.header.name);
ok(back.sections.map(s => s.blob.slug).join(',') === side.slugs.join(','),
   'and finds the sections slug-sorted', back.sections.map(s => s.blob.slug).join(','));
ok(back.sections.every(s => s.blob.elements.length === side.n_elem[s.blob.slug]),
   'with the element count the index records and the blob carries agreeing');
const wx = back.sections.filter(s => s.blob.slug === 'clock')[0];
// The one-section fixture carries TWO multi-frame rows on purpose: the 12-frame sprite
// D32's animated region rides, and a 4-plate bank — weather's rows, merged into the
// owning section. Only the first may carry EF_OS_ADV, and §29's rule is exactly that
// distinction, so the check names both rather than counting rows.
const spr = wx.blob.elements.filter(e => e.class === SPRITE)[0];
const bnk = wx.blob.elements.filter(e => e.class === BANK)[0];
ok(spr && spr.n_frames === 12 && (spr.flags & B.EF_OS_ADV) !== 0,
   'the animated region survived as a SPRITE row with OS_ADV set (§29)',
   spr ? 'sprite:' + spr.n_frames + ' flags 0x' + spr.flags.toString(16) : 'no sprite row');
ok(bnk && bnk.n_frames === 4 && (bnk.flags & B.EF_OS_ADV) === 0,
   'and the value-per-plate BANK kept its frames with OS_ADV clear',
   bnk ? 'bank:' + bnk.n_frames + ' flags 0x' + bnk.flags.toString(16) : 'no bank row');
ok(wx.blob.elements.every(e => e.class !== LAYER || e.n_frames === 1),
   'and no composited row came back carrying frames');
const byByte = B.packIndex3(back.sections.map(s => s.rec));
const pyHead = Buffer.from(fs.readFileSync(path.join(OUT, 'container.bin')));
ok(hex(byByte) === pyHead.subarray(128, 128 + byByte.length).toString('hex'),
   'the index region the reader rebuilt re-packs to the bytes the writer wrote');

// ---- 8. the trap that cost the Go gate a fix -------------------------------
// The record leads with FOUR u16s, so n_elem lives at byte 8 and not at 4. A reader that
// assumed a u32 first read every later field eight bytes early and looked like a corrupt
// bundle rather than a wrong offset. Pinned here so no implementation rediscovers it.
ok(B.IDX_ORDER.slice(0, 4).join(',') === 'slug_off,slug_len,abi_min,abi_max' &&
   B.IDX_OFF[4] === 8 && B.IDX_OFF[5] === 12 && B.IDX_OFF[11] === 36 && B.IDX_WORDS === 10,
   'the index record\u2019s field offsets are the four-u16 layout, not a u32 alignment',
   'n_elem@' + B.IDX_OFF[4] + ' geom_off@' + B.IDX_OFF[5] + ' scr_w@' + B.IDX_OFF[11]);
// The file the other three readers are pinned against has to clear this gate too, or the
// browser would refuse a bundle the device installs.
let gateErr = null;
try { B.verifyBundle3(Uint8Array.from(fs.readFileSync(FIX))); } catch (e) { gateErr = String(e.message || e); }
ok(gateErr === null, 'the committed fixture passes the browser gate as written',
   gateErr ? gateErr.slice(0, 90) : side.bytes + ' B');

// Restamp one header word and repair the header CRC, so a check can reach the gate that
// sits BEHIND the checksum instead of tripping the checksum on the way. The span is the
// whole 128-byte header with word 28 itself zeroed — orbtheme.py's _hdr_crc, and the same
// span the firmware re-CRCs before it believes a card.
function restamp(src, word, value) {
  const out = Uint8Array.from(src), v = new DataView(out.buffer, out.byteOffset, out.length);
  v.setUint32(word * 4, value >>> 0, true);
  v.setUint32(112, 0, true);
  const z = new Uint8Array(128);
  for (let i = 0; i < 128; i++) z[i] = out[i];
  v.setUint32(112, B.crc32(z) >>> 0, true);
  return out;
}
refuses(() => B.parseBundle3(restamp(fixture, 2, 2)), 'reads v3',
        'a bundle ABI this build is not (v2) is refused as an ABI, not as damage');
refuses(() => B.parseBundle3(restamp(fixture, 2, 7)), 'reads v3',
        'and so is one stamped ahead of it (v7), which is the D24 no-backward-path rule');
refuses(() => B.parseBundle3(restamp(fixture, 2, 5)), 'reads v3',
        'and a clock stamped in a retired dialect (v5, D41\u2019s) — D42 keeps no legacy');
refuses(() => B.parseBundle3(restamp(fixture, 5, 61441)), 'overrun the pixels',
        'a header claiming more geometry than the table area is refused at the caps');
refuses(() => B.parseBundle3(restamp(fixture, 7, B.ORB_THEME_SLOT_CAP + 1)), 'larger than a slot',
        'and the same for the payload, before the name or the bounds get a turn');

// The container's own ABI stamp is a door check; a section's abi_min..abi_max pair is the
// RESOLVER's, and the two rules differ on purpose: the interval form lets one bundle carry
// a section for a future build while a current build still resolves the rest. A gate that
// conflated them would refuse a bundle the dial installs.
ok(B.sectionAbiOk({ abi_min: 3, abi_max: 3 }) && B.sectionAbiOk({ abi_min: 2, abi_max: 3 }) &&
   B.sectionAbiOk({ abi_min: 3, abi_max: 4 }) && B.sectionAbiOk({ abi_min: 6, abi_max: 6 }),
   'a section whose interval reaches v3 (an app) or v6 (a clock) resolves, including one aimed ahead');
ok(!B.sectionAbiOk({ abi_min: 1, abi_max: 2 }) && !B.sectionAbiOk({ abi_min: 4, abi_max: 5 }) &&
   !B.sectionAbiOk({ abi_min: 0, abi_max: 9 }),
   'and one that reaches neither does not');
const fwd = B.writeBundle3({ name: 'Forward', sections: [{ slug: 'weather', abi_min: 3, abi_max: 4,
  elements: [E({ class: SPRITE })], art: new Uint8Array(8192) }] });
ok(B.verifyBundle3(fwd.bytes).sections[0].rec.abi_max === 4,
   'the walk opens a forward-straddling section rather than refusing it');

// ---- 7. the bake path: planes in, a bundle the compiled dial projects out ----
// The writer takes encoded pixels; this is the encoding half, and its pass line is not
// "the door opens" but "orb_clock3.c seats it" — the projection is what turns a table into
// a drawable dial, and a bake the door accepts and the projection refuses looks exactly
// like a store bug to the person holding it.
const plateRgba = (w, h) => { const r = new Uint8Array(w * h * 4); for (let i = 0; i < w * h; i++) { r[i * 4] = 3; r[i * 4 + 1] = 7; r[i * 4 + 2] = 11; r[i * 4 + 3] = 255; } return r; };
const mkPlane = (w, h, a) => { const r = plateRgba(w, h); if (a !== undefined) for (let i = 0; i < w * h; i++) r[i * 4 + 3] = a; return r; };
const PL = { rgba: mkPlane(466, 466), w: 466, h: 466 };
const HK = { slot: 0, rgba: mkPlane(40, 200, 200), x: 233, y: 233, w: 40, h: 200, pivot_x: 20, pivot_y: 190 };
const SK = { slot: 0, rgba: mkPlane(40, 200, 90), x: 235, y: 235, w: 40, h: 200, pivot_x: 20, pivot_y: 190 };
const baked = B.bakeClock3({ name: 'Bench Bake', serial: 20261020, bakedMs: 1730000000000,
  plate: PL, hands: [HK], shadows: [SK], order: [0],
  // The composer's bake ships this scalar pair with every shadow row: a dial
  // that seats a shadow the flag keeps unbuilt is the "no shadows" bug in one
  // word, and the walk below reads it back so the two can never drift.
  scalars: { shadow_on: 1, shadow_dx: 2, shadow_dy: 2 } });
const walk = B.verifyBundle3(baked.bytes).sections[0];
// OS v1.2.12: the still plate is stored as the panel's disc (orb_disc.h), colour-only
const DISC = B.discBytes();
ok(baked.meter.artSize === DISC + 40 * 200 * 3 * 2,
   'the bank costs the plate colour-only and every sprite its alpha stride',
   baked.meter.artSize + ' B (w*h*2 then 2 w*h*3)');
ok(walk.blob.elements.length === 3 && walk.blob.sprites.length === 3 &&
   walk.blob.elements[1].frame0 === 1 && walk.blob.elements[2].frame0 === 2,
   'the bake walks back as three rows seated on three planes, each pointing at its own');
const AUXC = B.classId('aux');
ok(walk.blob.elements[1].class === AUXC && walk.blob.elements[1].slot === 0 &&
   walk.blob.elements[2].class === AUXC && walk.blob.elements[2].slot === 1 &&
   (walk.blob.elements[2].flags & B.AUX_F_SHADOW3) !== 0 && !walk.blob.scalars.shadow_on,
   'D42: the hand is a row and its shadow the twin in the next slot; no scalar says so',
   'rows ' + walk.blob.elements.map(e => e.class + ':' + e.slot).join(' '));
ok(walk.rec.art_size === baked.meter.artSize && walk.rec.scr_w === 466 && walk.rec.scr_h === 466,
   'the index record the dial reads carries the bank it names and the panel it was baked for');
// counts(16) + scalars(104) + rows(3 * 33 words * 4 = 396: D42's v6 row) + catalogue
// (3 * 6 words * 4 = 72: the delta catalogue the v6 stamp always carries) + 'clock'
// padded to words(8), behind the index head(8) and its one record(40). The line names
// the widths instead of a bare total.
ok(baked.meter.geomSize === 8 + 40 + 16 + 104 + 396 + 72 + 8,
   'the region is the index over one self-describing blob at D42’s 33-word rows',
   baked.meter.geomSize + ' B');
ok(baked.meter.geomCap === 61440 && baked.meter.artCap === B.ART_CAP,
   'the meter names both D29 install caps, not the file shape');
refuses(() => B.bakeClock3({ name: 'x', plate: { rgba: mkPlane(10, 10), w: 10, h: 10 } }),
        'full-screen', 'a plate that is not the whole panel is refused as the dial words it');
ok(!('tourbillon_n' in B.verifyBundle3(B.bakeClock3({ name: 'x', plate: PL,
     scalars: { tourbillon_n: 4 } }).bytes).sections[0].blob.scalars) ||
   B.verifyBundle3(B.bakeClock3({ name: 'x', plate: PL, scalars: { tourbillon_n: 4 } }).bytes)
     .sections[0].blob.scalars.tourbillon_n === 0,
   'D42: a retired scalar handed to the bake is carried as 0 — the rows say what it said');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, shadows: [SK] }),
        'no hand there', 'a shadow with no hand under it is refused, not silently drawn');
refuses(() => B.bank3([{ rgba: mkPlane(4, 4), w: 4, h: 5 }]), 'RGBA',
         'a plane whose bytes do not match its own extent is refused before an offset is spent');

// ---- 7a. the overlay colour (§64.9): the region's second head word --------------
// The OS draws its own overlays (the ring, the battery, the notices) in this one colour, and it
// rides the geometry region's second head word — the tag 0x01 names a colour, anything else names
// none (deciding that is the device's orb_bundle_overlay()'s rule, not a writer's). The editor's
// bake hands a concrete word for every theme; this pins that the browser's writer lays it, its
// reader reads it back, and the clock's own bakeClock3 forwards it to the head.
{
  const OVL = (0x01135c79) >>> 0;   // the owner's #135c79
  const back = B.verifyBundle3(B.writeBundle3(Object.assign({}, model, { overlay: OVL })).bytes);
  ok(back.overlay === OVL, 'an overlay colour round-trips through the browser writer and reader',
     '0x' + (back.overlay >>> 0).toString(16));
  // an untouched container still carries the zero every existing file holds
  ok(B.verifyBundle3(js).overlay === 0, 'a bundle written without one reads back as none (§64.9)',
     '0x' + (B.verifyBundle3(js).overlay >>> 0).toString(16));
  // a non-colour tag rides the word unchanged: the reader carries, it does not decide (§8.3)
  const BAD = (0x02ff0000) >>> 0;
  const bad = B.verifyBundle3(B.writeBundle3(Object.assign({}, model, { overlay: BAD })).bytes);
  ok(bad.overlay === BAD, 'a bad tag is stored raw, not refused or zeroed (absence is the device\u2019s call)',
     '0x' + (bad.overlay >>> 0).toString(16));
  // and the clock's own bake forwards it into the head, so a baked watch carries the accent (§8.6)
  const cbk = B.verifyBundle3(B.bakeClock3({ name: 'Ovl', plate: PL, hands: [HK], order: [0], overlay: OVL }).bytes);
  ok(cbk.overlay === OVL, 'bakeClock3 forwards the overlay word onto the region head',
     '0x' + (cbk.overlay >>> 0).toString(16));
}


// ---- 7b. the §31 keyframe plate bank: N whole-panel planes under one row ----
// The bake's claim is the dialect's own: one row, planes contiguous behind the
// plate, colour-only, and the scalars cross-set to agree. Then the shipped
// projection says so too — same bytes, same table, the browser end refusing
// what orb_clock3.c would refuse and accepting what it would project.
const kf = (tint) => { const r = mkPlane(466, 466); for (let i = 0; i < 466 * 466; i++) { r[i * 4] = (i * 7 + tint) & 0xFF; } return r; };
const APL = { rgba: kf(1), w: 466, h: 466, frames: [{ rgba: kf(1), w: 466, h: 466 },
                                                    { rgba: kf(9), w: 466, h: 466 },
                                                    { rgba: kf(17), w: 466, h: 466 }] };
const bakedA = B.bakeClock3({ name: 'Anim Bake', serial: 20261020, bakedMs: 1730000000000,
  plate: APL, hands: [HK], order: [0] });
const walkA = B.verifyBundle3(bakedA.bytes).sections[0];
ok(walkA.blob.elements[0].n_frames === 3 && walkA.blob.elements[0].frame0 === 0,
   'the animated plate projects as one row naming three contiguous planes',
   'n_frames ' + walkA.blob.elements[0].n_frames + ' frame0 ' + walkA.blob.elements[0].frame0);
ok(walkA.blob.sprites[0].size === DISC && walkA.blob.sprites[1].size === 466 * 466 * 2 &&
   walkA.blob.sprites[2].size === 466 * 466 * 2,
   'every keyframe costs the plate colour-only, the first stored as the panel\u2019s disc',
   'rows 0-2: ' + walkA.blob.sprites.slice(0, 3).map(s => s.size).join('/'));
// C1 rewrote this row as the CONTRACT (§4.2, §5.1), not the shipped output. The old
// assertion read `bg_mode === 0 && gif_frames === 0` and called it "delta vocabularies
// zero" — it pinned the exact accident that made the animated plate cost 3.97 MB and the
// tourbillon run at 4 fps. The contract: an animated row is a delta stream. Frame 0 is
// the base plane; every frame after it names a rect in the row's own box; the row carries
// its own delay; and the row names its parent, so the escapement rides the carriage's
// transform instead of being painted into a plate. The shipped bake zeroes all of that,
// so THIS CHECK IS RED ON PURPOSE: the red is the spec C2-C5 implement. Do not restore
// the old assertion and do not make this one read the current output — that is how this
// bug survived its last three test suites.
const dRowA = walkA.blob.elements[0];
// §37: the closing delta is the chain's last link — frame 0 carries the rect that
// returns the wrapped canvas to the keyframe — so every frame now owns a rect and
// APL, whose texels all move, prices that rect as a fourth full plane.
ok(walkA.blob.scalars.bg_loop === 1 && dRowA.n_frames === 3 &&
   dRowA.delay > 0 && dRowA.rect_count === dRowA.n_frames &&
   dRowA.diffw > 0 && dRowA.parent !== undefined &&
   (dRowA.flags & B.EF_DELTA_WRAP) !== 0,
   'the delta contract: every frame of an animated row carries a rect, §37 closes the loop, and the row names delay and parent',
   'n_frames ' + dRowA.n_frames + ' delay ' + dRowA.delay + ' rect_count ' + dRowA.rect_count + ' diffw ' + dRowA.diffw);
ok(bakedA.meter.artSize === DISC + 466 * 466 * 2 * 3 + 40 * 200 * 3,
   'the bank is three keyframes, §37\u2019s full-plane closing delta, and the masked hand',
   bakedA.meter.artSize + ' B');
// ---- 7b-i-pre. A preview plane rides the same section's art bank (theme-preview-plan §2).
// One row, class 9 slot 0, one plane of RGB565 (w*h*2), at the running end of the bank so
// no other row's frame0 shifts. The compiled dial skips it and the OS reads it by class
// through orb_elems.c. ----
const PREVIEW_PLANE = (() => {
  const r = new Uint8Array(232 * 232 * 4);
  for (let i = 0; i < 232 * 232; i++) { r[i * 4] = 20; r[i * 4 + 1] = 40; r[i * 4 + 2] = 60; r[i * 4 + 3] = 255; }
  return { rgba: r, w: 232, h: 232 };
})();
const bakedPrev = B.bakeClock3({ name: 'Bench Bake With Preview', serial: 20261021, bakedMs: 1730000001000,
  plate: PL, hands: [HK], shadows: [SK], order: [0],
  scalars: { shadow_on: 1, shadow_dx: 2, shadow_dy: 2 },
  preview: { plane: PREVIEW_PLANE } });
const walkPrev = B.verifyBundle3(bakedPrev.bytes).sections[0];
const prevRow = walkPrev.blob.elements[walkPrev.blob.elements.length - 1];
ok(walkPrev.blob.elements.length === 4 && prevRow.class === 9 && prevRow.slot === 0 &&
   prevRow.n_frames === 1 && prevRow.w === 232 && prevRow.h === 232,
   'the preview rides the last row, class 9 slot 0, one 232x232 plane',
   'class ' + prevRow.class + ' slot ' + prevRow.slot + ' n_frames ' + prevRow.n_frames);
// §60: the disc, deflated when that is smaller, and the stream inflates to exactly that disc
const pvSz = walkPrev.blob.sprites[prevRow.frame0].size;
ok(prevRow.frame0 === walkPrev.blob.sprites.length - 1 && pvSz < B.discBytes(232),
   'the row’s sprite is the bank’s last extent, and it is the disc deflated, smaller than the disc',
   'frame0 ' + prevRow.frame0 + ' size ' + pvSz);
{
  const zlibN = require('zlib');
  const at = walkPrev.rec.art_off + walkPrev.blob.sprites[prevRow.frame0].off;
  let back = null;
  try { back = zlibN.inflateSync(Buffer.from(bakedPrev.bytes.subarray(at, at + pvSz))); } catch (e) { back = null; }
  ok(back && back.length === B.discBytes(232), 'the stored preview inflates to its whole disc', back ? back.length : 'no inflate');
}
ok(bakedPrev.meter.artSize === baked.meter.artSize + pvSz,
   'the bank costs the same as the bake without a preview, plus the stored preview at the end',
   bakedPrev.meter.artSize + ' B against ' + baked.meter.artSize + ' + ' + pvSz);
// the encoder's own fallback: a noise plane does not shrink, so it is stored as the raw disc
{
  const noise = new Uint8Array(require('crypto').randomBytes(232 * 232 * 4));
  for (let i = 3; i < noise.length; i += 4) noise[i] = 255;
  const bn = B.bakeClock3({ name: 'x', plate: PL, hands: [HK], shadows: [SK], order: [0], preview: { plane: { rgba: noise, w: 232, h: 232 } }, dither: false });
  const wn = B.verifyBundle3(bn.bytes).sections[0], rn = wn.blob.elements[wn.blob.elements.length - 1];
  ok(wn.blob.sprites[rn.frame0].size === B.discBytes(232), 'a preview that will not shrink is kept as its raw disc',
     wn.blob.sprites[rn.frame0].size);
}
// A preview plane past the glass is refused (§60: the whole glass is the most a preview is).
refuses(() => B.bakeClock3({ name: 'x', plate: PL, hands: [HK], shadows: [SK], order: [0],
  preview: { plane: { rgba: new Uint8Array(470 * 470 * 4), w: 470, h: 470 } } }),
  'the glass itself',
  'a preview plane past the glass is refused at the bake’s own door');
// A non-square preview is refused: the OS card is square, so the plane is too.
refuses(() => B.bakeClock3({ name: 'x', plate: PL, hands: [HK], shadows: [SK], order: [0],
  preview: { plane: { rgba: new Uint8Array(100 * 200 * 4), w: 100, h: 200 } } }),
  'square',
  'a preview plane that is not square is refused');
// A preview plane naming no pixels is refused before its extent is measured.
refuses(() => B.bakeClock3({ name: 'x', plate: PL, hands: [HK], shadows: [SK], order: [0],
  preview: { plane: { rgba: null, w: 232, h: 232 } } }),
  'no plane',
  'a preview plane naming no pixels is refused');
// ---- 7b-ii. §36: the delta encoder's floor and its self-check read ONE number ----
// The encoder drops a texel whose summed |dR|+|dG|+|dB|+|dA| is at or under DELTA_TOL, so the
// verifier may only refuse drift PAST that same floor. The old byte-exact self-check refused the
// sub-floor dither the encoder throws away on purpose, which is what made an animated Skeleton
// bake fail with "does not composite back" for art that projects clean. These three pins derive
// their probe magnitudes from B.DELTA_TOL so the boundary lives in the codec, not the test.
const TOL36 = B.DELTA_TOL;
const driftPlate = (corner) => {
  const W = 466, H = 466, mk = () => { const r = new Uint8Array(W * H * 4); for (let i = 0; i < W * H; i++) { r[i*4]=3; r[i*4+1]=7; r[i*4+2]=11; r[i*4+3]=255; } return r; };
  const f0 = mk(), f1 = mk();
  for (let y = 220; y < 240; y++) for (let x = 220; x < 240; x++) { const a = (y * W + x) * 4; f1[a]=200; f1[a+1]=200; f1[a+2]=200; }
  f1[(300 * W + 300) * 4] = 3 + corner;   // one faint texel at (300,300), far outside the 20x20 block, red channel only
  return { rgba: f0, w: W, h: H, frames: [{ rgba: f0, w: W, h: H }, { rgba: f1, w: W, h: H }] };
};
const driftWalk = (corner) => B.verifyBundle3(B.bakeClock3({
  name: 'drift ' + corner, plate: driftPlate(corner), hands: [HK], order: [0] }).bytes).sections[0];
const diffw36 = (w) => w && w.blob ? w.blob.elements[0].diffw : -1;
// (a) a lone sub-floor dither texel: it must bake, where the byte-exact verifier refused it. RED until the tolerance fix.
let d36 = null;
try { d36 = driftWalk(TOL36 - 1); } catch (e) { d36 = { threw: String((e && e.message) || e) }; }
ok(d36 && d36.blob, '§36 the sub-floor dither bakes instead of refusing drift the encoder drops on purpose', d36 && d36.threw ? d36.threw.slice(0, 70) : 'diffw ' + diffw36(d36));
// (b) the dropped texel neither ships nor widens the delta rect: it stays the tight 20-wide block.
ok(diffw36(d36) === 20, '§36 the sub-floor texel neither ships nor stretches the delta rect', 'diffw ' + diffw36(d36));
// (c) the floor still bites real motion: one step past DELTA_TOL is a change the rect must reach.
ok(diffw36(driftWalk(TOL36 + 1)) > 20, '§36 a change past the floor is motion, so the delta rect grows to cover it', 'diffw ' + diffw36(driftWalk(TOL36 + 1)));
// (d) exactly at the floor is the still diffRect named, not a drift selfVerify3 refuses: one boundary, two readers.
ok(diffw36(driftWalk(TOL36)) === 20, '§36 a change of exactly DELTA_TOL is read the same by the encoder and the self-check', 'diffw ' + diffw36(driftWalk(TOL36)));
refuses(() => B.bakeClock3({ name: 'x', plate: { rgba: kf(1), w: 466, h: 466, frames: [kf(1)] },
   }), 'two or more', 'a one-frame bank is a still plate and the bake says which');
refuses(() => B.bakeClock3({ name: 'x', plate: APL, scalars: { bg_frames: 4 } }),
        'animation', 'a scalar disagreeing with the row is refused at the bake');
refuses(() => B.bakeClock3({ name: 'x', plate: APL, scalars: { gif_frames: 15 } }),
        'no delta rects', 'a keyframe bank with a gif count on it is refused');
refuses(() => B.bakeClock3({ name: 'x', plate: { rgba: kf(1), w: 466, h: 466, loop: 0,
          frames: [{ rgba: kf(1), w: 466, h: 466 }, { rgba: kf(9), w: 466, h: 466 }] } }),
        'no tempo', 'a one-shot bank with no fps is refused, not frozen');
refuses(() => B.bakeClock3({ name: 'x', plate: { rgba: kf(1), w: 466, h: 466,
          frames: Array.from({ length: 21 }, () => ({ rgba: kf(1), w: 466, h: 466 })) } }),
        'no room for', 'a twenty-one-frame bank (past CLK_BG_MAX, 20) is refused before a byte is encoded');
// ---- 7c. §31's other carrier: the carriage bank, the motion's bbox ----
const CARF = (a) => ({ rgba: mkPlane(64, 64, a), w: 64, h: 64 });
// Bank AND carriage in one bundle — the answer splitPolicy3 now gives an orbital dial
// whose train also moves. The two carriers were mutually exclusive in the old single
// verdict, which is how every orbital bake lost its orbit. Both scalars must cross-set
// and the row must still seat at hand slot 5.
const bakedAC = B.bakeClock3({ name: 'Bank And Carriage', serial: 20261022, bakedMs: 1730000000002,
  plate: APL, hands: [HK], order: [0],
  carriage: { x: 200, y: 200, w: 64, h: 64, pivot_x: 32, pivot_y: 32, degrees: 0, fps: 4,
              frames: [CARF(200), CARF(220), CARF(240)] } });
const walkAC = B.verifyBundle3(bakedAC.bytes).sections[0];
// Since the unified render path's slice 4 the moving plate under a carriage bakes as the
// delta bank every other moving plate is (design §3): the device restores it from its
// canvas instead of redrawing a keyframe through LVGL on every advance.
const carAC = walkAC.blob.elements.find(e => e.class === AUXC && e.n_frames > 1);
ok(walkAC.blob.scalars.bg_mode === 1 && walkAC.blob.scalars.gif_frames === 3 && walkAC.blob.scalars.bg_frames === 0
   && carAC && carAC.n_frames === 3 && carAC.delay === 250,
   'a moving plate and a carriage row ride together: a three-frame delta loop, a three-frame animated row at 4 fps',
   'bg_mode ' + walkAC.blob.scalars.bg_mode + ' gif_frames ' + walkAC.blob.scalars.gif_frames + ' carriage '
     + (carAC ? carAC.n_frames + ' @ ' + carAC.delay + ' ms' : 'none'));
ok(walkAC.rec.abi_min === 6 && walkAC.rec.abi_max === 6,
   'and the section is stamped v6, the one clock dialect (D42)',
   'abi ' + walkAC.rec.abi_min + '..' + walkAC.rec.abi_max);
ok(carAC && B.SOURCES[carAC.src] === 'second' && carAC.span === 3600 && carAC.end === 0 && carAC.order === 1,
   'and the carriage is the animated row, turning with the seconds at geartrain depth',
   carAC ? 'src ' + carAC.src + ' span ' + carAC.span + ' order ' + carAC.order : 'none');
// The beat is the rows' (D42): a carriage turning with the seconds sweeps, and with no
// sweep rate of its own it rides the fastest animation the dial names — its own 4 fps.
const tempo = (w) => B.clockTempo(w.blob.elements, w.blob.scalars).join(',');
ok(tempo(walkAC) === '1,4',
   'the bank-plus-carriage dial sweeps at the carriage tempo', tempo(walkAC));
const APLT = { rgba: kf(1), w: 466, h: 466, fps: 6,
  frames: [{ rgba: kf(1), w: 466, h: 466 }, { rgba: kf(9), w: 466, h: 466 }] };
const walkAT = B.verifyBundle3(B.bakeClock3({ name: 'Tempo Bake', serial: 20261023,
  bakedMs: 1730000000003, plate: APLT, hands: [HK], order: [0] }).bytes).sections[0];
ok(tempo(walkAT) === '0,1' && walkAT.blob.scalars.bg_fps === 6,
   'a dial with no seconds row keeps a 1 Hz beat; its plate bank asks its own 6 fps',
   tempo(walkAT) + ' bg_fps ' + walkAT.blob.scalars.bg_fps);
const walkAD = B.verifyBundle3(B.bakeClock3({ name: 'Deadbeat Bake', serial: 20261024,
  bakedMs: 1730000000004, plate: APL, hands: [HK], order: [0],
  scalars: { second_sweep: 0 } }).bytes).sections[0];
ok(tempo(walkAD) === '0,1' && !walkAD.blob.scalars.second_sweep,
   'the retired second_sweep scalar is not carried, and the dial’s beat is its rows’',
   tempo(walkAD));
// The STILL dial's cadence — the Station defect of Oct 30. A bake with no plate bank
// and no carriage has no tempo on the wire to borrow, and the old floor of 1 packed
// tick_rate 1 against second_sweep 1: the pane drew a 15 fps sweep, the board clamped
// the 1 Hz ask to its 4 fps panel floor, and the glass stepped the seconds hand twice
// a second while the log said "sweep on". A declared sweep now names the sweep tier,
// and the author's own beat still wins over it in both directions.
const HS = { slot: 2, rgba: mkPlane(8, 200, 200), x: 229, y: 233, w: 8, h: 200, pivot_x: 4, pivot_y: 190 };
const walkAS = B.verifyBundle3(B.bakeClock3({ name: 'Still Sweep Bake', serial: 20261030,
  bakedMs: 1730000000030, plate: { rgba: kf(1), w: 466, h: 466 }, hands: [HK, HS], order: [0, 2] })
  .bytes).sections[0];
ok(walkAS.blob.scalars.bg_frames === 0 && walkAS.blob.scalars.gif_frames === 0
   && !walkAS.blob.elements.some(e => e.n_frames > 1 && e.class === AUXC),
   'the still bake carries no bank and no carriage, so nothing else names a tempo');
ok(tempo(walkAS) === '1,15',
   'a sweeping seconds hand on a dial with nothing animated asks the sweep tier, not the 1 Hz floor',
   tempo(walkAS));
const walkAU = B.verifyBundle3(B.bakeClock3({ name: 'Named Beat Bake', serial: 20261031,
  bakedMs: 1730000000031, plate: { rgba: kf(1), w: 466, h: 466 }, hands: [HK, HS], order: [0, 2],
  scalars: { second_sweep: 0, tick_rate: 4 } }).bytes).sections[0];
ok(tempo(walkAU) === '0,4',
   'a deadbeat second the author named steps 4 a second, as its row says', tempo(walkAU));
const walkAX = B.verifyBundle3(B.bakeClock3({ name: 'Author Tier Bake', serial: 20261032,
  bakedMs: 1730000000032, plate: { rgba: kf(1), w: 466, h: 466 }, hands: [HK, HS], order: [0, 2],
  scalars: { tick_rate: 8 } }).bytes).sections[0];
ok(tempo(walkAX) === '1,8',
   'and an author naming a slower sweep keeps THAT figure — the sweep’s own rate rides its row',
   tempo(walkAX));

const bakedC = B.bakeClock3({ name: 'Carriage Bake', serial: 20261020, bakedMs: 1730000000001,
  plate: PL, hands: [HK], order: [0],
  carriage: { x: 200, y: 200, w: 64, h: 64, pivot_x: 32, pivot_y: 32, degrees: 4500, fps: 12,
              frames: [CARF(200), CARF(220), CARF(240)] } });
const walkC = B.verifyBundle3(bakedC.bytes).sections[0];
const carRow = walkC.blob.elements[walkC.blob.elements.length - 1];
ok(carRow.class === AUXC && carRow.n_frames === 3 && carRow.frame0 === 2,
   'the carriage seats as one animated row naming three contiguous planes',
   'class ' + carRow.class + ' slot ' + carRow.slot + ' n ' + carRow.n_frames + ' frame0 ' + carRow.frame0);
ok(carRow.delay === 83 && carRow.zero === 450 && carRow.degrees === 0,
   'its frame time is 12 fps and its start orientation its P0 angle (zero), not degrees',
   'delay ' + carRow.delay + ' zero ' + carRow.zero + ' deg ' + carRow.degrees);
ok(walkC.blob.sprites[2].size === 64 * 64 * 3 && walkC.blob.sprites[4].off === walkC.blob.sprites[2].off + 2 * 64 * 64 * 3,
   'carriage frames are masked planes, contiguous, three strides deep',
   walkC.blob.sprites.slice(2, 5).map(s => s.size).join('/'));
// §32.6 (D32 ruling C reversed): the carriage row now carries order 1 — one rung above
// the plate's 0, below every hand — so the classic LVGL path and the L4 tile sort both
// composite it UNDER the hands, as the preview draws it. Its own row and the hand row it
// now rides beneath are read back off the shipped bundle.
const carDepth = walkC.blob.elements[walkC.blob.elements.length - 1];
const handDepth = walkC.blob.elements.find(el => el.class === AUXC && el.slot === 0);
ok(carDepth.order === 1 && handDepth.order === 2,
   'the carriage bakes at geartrain depth (order 1) under the hand (order 2)',
   'carriage order ' + carDepth.order + ' hand order ' + handDepth.order);
refuses(() => B.bakeClock3({ name: 'x', plate: PL,
          carriage: { x: 0, y: 0, w: 64, h: 64, pivot_x: 32, pivot_y: 32, fps: 12, frames: [CARF(200)] } }),
        'is an animation', 'a one-frame carriage is a static hand and the bake says which');
refuses(() => B.bakeClock3({ name: 'x', plate: PL,
          carriage: { x: 0, y: 0, w: 64, h: 64, pivot_x: 32, pivot_y: 32, fps: 0, frames: [CARF(200), CARF(220)] } }),
        'no tempo', 'a carriage with no fps is refused, not frozen');
refuses(() => B.bakeClock3({ name: 'x', plate: PL,
          carriage: { x: 0, y: 0, w: 64, h: 64, pivot_x: 32, pivot_y: 32, fps: 12,
                      frames: [CARF(200), { rgba: mkPlane(32, 32, 220), w: 32, h: 32 }] } }),
        'one bank is one extent', 'a carriage frame smaller than its row is refused');

// ---- 7d. splitPolicy3: the one arithmetic, every measurement ----
// C1 re-anchored every otherB/compB below by +4,194,304 — the difference between the
// stale 4 MB slot these vectors were tuned against and the exported ORB_THEME_SLOT_CAP
// the device actually reports (§7.4: "the boundary tests inherit the error too").
// The ROOM each vector prices — cap less the other art — is the number the decision
// depends on, and it is unchanged; so every expected carrier, keyframe count and
// thinning step below pins the same boundary as before, now against the true cap.
const sp = (m) => B.splitPolicy3(m);
ok(sp({ frames: 15, fps: 15, unionPx: 65, bboxW: 368, bboxH: 265, otherB: 75696, hasCage: false }).carrier === 'still',
   'a 65-px union of AA shimmer bakes the still, not a lie of motion');
// The plate is now baked WITHOUT the carriage, so a caged dial that names no measured
// box cannot be priced at all — and answering 'bank' here would silently drop the
// tourbillon out of the bake. Refuse.
const pBlind = sp({ frames: 8, fps: 4, unionPx: 49312, bboxW: 402, bboxH: 359, otherB: 4253374, hasCage: true });
ok(pBlind.carrier === 'refuse' && /was not measured/.test(pBlind.sentence),
   'a caged dial with no measured carriage box refuses: the plate would ship without its tourbillon',
   pBlind.sentence);
// §49.15: a frame past the keyframe costs its delta rect, so the thin bites a WHOLE-PANEL motion
const pThin = sp({ frames: 15, fps: 15, unionPx: 1402, bboxW: 466, bboxH: 466, otherB: 4251754, hasCage: false });
ok(pThin.carrier === 'bank' && pThin.keyframes === 7 && pThin.decim === 2,
   'a whole-panel 15-frame loop thins to what fits rather than refusing: 7 keyframes by step 2', pThin.sentence);
const pSmall = sp({ frames: 20, fps: 20, unionPx: 1402, bboxW: 120, bboxH: 120, otherB: 4251754, hasCage: false });
ok(pSmall.carrier === 'bank' && pSmall.keyframes === 20 && pSmall.decim === 1,
   'a small cutout keeps all 20 frames: a keyframe and twenty small rects, fps x cutout', pSmall.sentence);
const pSmall0 = sp({ frames: 20, fps: 20, unionPx: 1402, bboxW: 466, bboxH: 466, otherB: 4251754, hasCage: false });
ok(pSmall0.decim > 1, 'the same 20 frames over the whole panel do not fit and thin', pSmall0.sentence);
// The carriage row and the plate carrier are two decisions now. A caged dial whose
// ONLY motion is the cage measures under the shimmer band un-caged, and the plate
// rides the still while the row carries the loop at full length.
const pSp = sp({ frames: 15, fps: 15, unionPx: 65, bboxW: 146, bboxH: 146, otherB: 4251754,
                 hasCage: true, carriageW: 146, carriageH: 146 });
ok(pSp.carrier === 'sprite' && pSp.carriage && pSp.carriage.keyframes === 15 && pSp.keyframes === 1,
   'a cage that is the only motion rides the carriage at full length over a still plate', pSp.sentence);
// Bank AND carriage: a caged dial whose train moves too. The row is billed FIRST, so
// the plate thins against the room left rather than stealing bytes the row needs.
const pBoth = sp({ frames: 15, fps: 15, unionPx: 5000, bboxW: 466, bboxH: 466, otherB: 4251754,
                   hasCage: true, carriageW: 146, carriageH: 146 });
ok(pBoth.carrier === 'bank' && pBoth.carriage && pBoth.carriage.keyframes === 15 && pBoth.keyframes === 5,
   'a moving train on a caged dial bakes the bank thin and keeps the carriage whole', pBoth.sentence);
const pNoCar = sp({ frames: 15, fps: 15, unionPx: 5000, bboxW: 466, bboxH: 466, otherB: 4251754, hasCage: false });
ok(pBoth.keyframes < pNoCar.keyframes,
   'the carriage bills the bank budget before the thin: the same dial without a row keeps more keyframes',
   'bank ' + pNoCar.keyframes + ' vs ' + pBoth.keyframes + ' with the row');
// The orbital arrow: the motion box is the whole dial BECAUSE the carriage is the
// seconds hand, so the old locality gate refused it the carrier and shipped the orbit
// frozen into the plate. It now takes the row, and the plate rides the still.
const pOrb = sp({ frames: 8, fps: 4, unionPx: 49312, bboxW: 402, bboxH: 359, otherB: 4253374,
                  hasCage: true, orbital: true, carriageW: 389, carriageH: 389 });
ok(pOrb.carrier === 'sprite' && pOrb.carriage && pOrb.carriage.keyframes === 8 && pOrb.carriage.fps === 4,
   'an orbital carriage takes the row at its own tempo over a still plate — the bank could never turn it',
   pOrb.sentence);
const pOrbRef = sp({ frames: 8, fps: 4, unionPx: 49312, bboxW: 402, bboxH: 359, otherB: 7494304,
                      hasCage: true, orbital: true, carriageW: 389, carriageH: 389 });
ok(pOrbRef.carrier === 'refuse' && /frozen orbit/.test(pOrbRef.sentence),
   'an orbital carriage that will not fit refuses and says the byte, rather than banking a frozen orbit',
   pOrbRef.sentence);
const pOrbCaged = sp({ frames: 8, fps: 4, unionPx: 49312, bboxW: 402, bboxH: 359, otherB: 8244304,
                        hasCage: true, carriageW: 146, carriageH: 146 });
ok(pOrbCaged.carrier === 'refuse' && /baked without it/.test(pOrbCaged.sentence),
   'a plain tourbillon whose row will not fit refuses too: the strip is in the plate either way',
   pOrbCaged.sentence);

// ---- 7e. the row's price IS the rect it ships ----
/* The over-cap bake of 2026-10-22: a caged orbital dial whose bake refused at 7,064,426 B
 * against a 4,128,768 B slot, on a policy verdict that had already been told the row was
 * affordable. The cause was two functions deciding the row's box — the measure counted
 * ink at alpha >= 8 and added no pad, while alphaBbox crops at alpha > 0 and
 * bakeTourbillon pads by 2. Under-pricing is the direction a budget miss must never go,
 * so the baker answers the rect and the composer bills it. These vectors hold that line:
 * build a cage canvas whose real ink sits in a 100x100 window, optionally with ONE faint
 * texel far from it, price it, bake it, and read the shipped bytes off the finished file.
 * Both figures must be the same number, or the policy is estimating. */
const cagePlane = (seed, faint) => {
  const r = new Uint8Array(466 * 466 * 4);
  for (let y = 200; y < 300; y++) for (let x = 200; x < 300; x++) {
    const o = (y * 466 + x) * 4;
    r[o] = (x + seed) & 0xFF; r[o + 1] = (y * 3) & 0xFF; r[o + 2] = 128; r[o + 3] = 200;
  }
  if (faint) r[(faint[1] * 466 + faint[0]) * 4 + 3] = faint[2];
  return { rgba: r, w: 466, h: 466 };
};
const rectTight = B.carriageRect3([cagePlane(1, null), cagePlane(2, null)]);
ok(rectTight[0] === 198 && rectTight[1] === 198 && rectTight[2] === 302 && rectTight[3] === 302,
   'the row rect pads the ink box by 2 on every side, the way the bake crops it',
   'rect ' + rectTight.join(','));
const rectFaint = B.carriageRect3([cagePlane(1, [460, 460, 3]), cagePlane(2, [460, 460, 3])]);
ok(rectFaint[2] === 463 && rectFaint[3] === 463,
   'one alpha-3 texel moves the row rect: alpha > 0 governs the crop, not a tidier threshold',
   'rect ' + rectFaint.join(',') + ' over a 104x104 ink box');
const carPrice = (rect) => B.splitPolicy3({ frames: 2, fps: 2, unionPx: 0, bboxW: 0, bboxH: 0,
  otherB: 24000, hasCage: true, carriageW: rect[2] - rect[0], carriageH: rect[3] - rect[1] });
const noRow = B.bakeClock3({ name: 'Price Ship', serial: 1, bakedMs: 1, plate: PL, hands: [HK], order: [0] });
const shipRow = (planes) => B.bakeClock3({ name: 'Price Ship', serial: 1, bakedMs: 1, plate: PL,
  hands: [HK], order: [0], carriage: { x: 0, y: 0, w: 466, h: 466, pivot_x: 250, pivot_y: 250,
                                       degrees: 0, fps: 2, frames: planes } }).meter.artSize;
const cpTight = carPrice(rectTight), shipTight = shipRow([cagePlane(1, null), cagePlane(2, null)]);
ok(cpTight.carriage && cpTight.carriage.bytes === shipTight - noRow.meter.artSize,
   'the row bills the bytes it ships: padded crop priced, padded crop encoded, to the letter',
   cpTight.carriage.bytes + ' B priced against ' + (shipTight - noRow.meter.artSize) + ' B shipped');
const cpFaint = carPrice(rectFaint), shipFaint = shipRow([cagePlane(1, [460, 460, 3]), cagePlane(2, [460, 460, 3])]);
ok(cpFaint.carriage && cpFaint.carriage.bytes === shipFaint - noRow.meter.artSize,
   'and it still agrees when faint rim texels widen the row — the miss that blew the slot',
   cpFaint.carriage.bytes + ' B priced against ' + (shipFaint - noRow.meter.artSize) + ' B shipped');
ok(cpFaint.carriage.bytes > cpTight.carriage.bytes * 6,
   'the faint texel costs the bake six times the row it hides: the tight measure was the lie',
   cpTight.carriage.bytes + ' B billed, ' + cpFaint.carriage.bytes + ' B true');

// The row's start orientation reaches the wire NEGATED. The preview draws
// rotate(seconds*TAU - cageOff) and the kit publishes zeroRotationDeg = -cageOff, but
// slot 5 ADDS the wire figure to the seconds angle (clock_view.c's c_a = a + s_car_start_10).
// A sign flipped here is a carriage seated twice its offset off the take-up angle on the
// glass, and no byte count anywhere shows it — which is how the shipped orbital arrow
// carried +17.69 deg for a pose the editor had drawn at -17.69.
const D2R = Math.PI / 180;
ok(B.carriageStart3(0) === 0, 'a carriage with no cage offset starts at zero');
ok(B.carriageStart3(17.69 * D2R) === 36000 - 1769,
   'a +17.69 deg cage offset ships 342.31: adding it turns the row by minus the offset',
   'wire ' + B.carriageStart3(17.69 * D2R));
ok(B.carriageStart3(-17.69 * D2R) === 1769,
   'and the mirror offset mirrors back: the fold negates, it does not clamp',
   'wire ' + B.carriageStart3(-17.69 * D2R));
ok([0, 1, 90, 180, 359.99, -45, -179, 720].every((d) => {
     const v = B.carriageStart3(d * D2R); return v >= 0 && v < 36000; }),
   'every offset folds into the 0..35999 hundredths the C reader takes without a negative modulo');

// A row cropped away from the point it turns about is art the dial swings off its pin, so
// the rect holds the pivot and the bill grows to match. Widening costs nothing on a closed
// orbit, which always contains its own centre.
const rectPiv = B.carriageRect3([cagePlane(1, null)], { pivot: [100, 250] });
ok(rectPiv[0] === 100 && rectPiv[1] === 198 && rectPiv[2] === 302 && rectPiv[3] === 302,
   'a pivot outside the ink box widens the row rect to hold it', 'rect ' + rectPiv.join(','));
const cpPiv = carPrice(rectPiv);
const shipPiv = B.bakeClock3({ name: 'Pivot Row', serial: 1, bakedMs: 1, plate: PL, hands: [HK], order: [0],
  carriage: { x: 0, y: 0, w: 466, h: 466, pivot_x: 100, pivot_y: 250, degrees: 0, fps: 2,
              frames: [cagePlane(1, null), cagePlane(2, null)] } }).meter.artSize;
ok(cpPiv.carriage && cpPiv.carriage.bytes === shipPiv - noRow.meter.artSize,
   'and the widened row bills its widened box, to the byte',
   cpPiv.carriage.bytes + ' B priced against ' + (shipPiv - noRow.meter.artSize) + ' B shipped');


const pNoCage = sp({ frames: 15, fps: 15, unionPx: 2222, bboxW: 146, bboxH: 146, otherB: 4251754, hasCage: false });
ok(pNoCage.carrier === 'bank' && !pNoCage.carriage,
   'the same box without a cage is still a bank — the carriage row is the cage, and nothing else');
const pRef = sp({ frames: 15, fps: 15, unionPx: 40000, bboxW: 466, bboxH: 466, otherB: 8194304, hasCage: false });
ok(pRef.carrier === 'refuse' && /exceed/.test(pRef.sentence),
   'a bake with no room left names the byte it tripped on', pRef.sentence);
const pAux = sp({ frames: 15, fps: 15, unionPx: 1402, bboxW: 466, bboxH: 466, otherB: 4251754, auxB: 3 * 466 * 466 * 2, hasCage: false });
ok(pAux.carrier === 'bank' && pAux.keyframes < pThin.keyframes,
   'pointer plates bill the bank budget before the thin: three whole-panel plates take three keyframes away',
   pThin.sentence + ' | ' + pAux.sentence);
// liveComps3: the one count behind the button note and the export guard. The §31
// first cut refused every comp row and quoted the raw count — it called Skeleton's
// own opening a "live complication" while its note had promised the bake.
ok(B.liveComps3([{ type: 'opening' }, { type: 'flare', icon: 'star' }, { type: 'window', shows: 'custom' }]).length === 0,
   'openings, engraved flares and custom art windows are not live: the baked plate carries them');
ok(B.liveComps3([{ type: 'window', shows: 'date' }, { type: 'moon' }, { id: 's', type: 'subdial' }, { type: 'hand', host: 's', shows: 'second' }, { type: 'flare', icon: 'datetext' }]).filter((c) => c.type !== 'hand').length === 2,
   'calendar windows and moons are live in the comp table; date words are the clock\u2019s own rows (clockText), not comps');
ok(B.liveComps3([{ type: 'subdial', scale: 'none' }]).length === 0 && B.liveComps3([{ id: 's', type: 'subdial' }]).length === 0
   && B.liveComps3([{ id: 's', type: 'subdial', scale: 'date' }, { type: 'hand', host: 's', shows: 'date' }]).length === 1,
   'a sub-dial is never live, whatever it reads or hosts (D43 P5e): it is face paint, and its hands are hands');
ok(B.liveComps3([{ type: 'whatever-comes-next' }]).length === 1,
   'an unrecognised comp counts live — the safe direction is the refusal the author can see');
ok(B.liveComps3(undefined).length === 0 && B.liveComps3([]).length === 0,
   'a design with no comps is no comp');
// ---- 7e. compPlan3: the design table, as window rows the dial drives itself ----
// D32 ruling A/B: every live comp becomes one window row over its calendar
// domain, and only what the element row truly cannot carry (glyph work,
// unknown types) refuses. The plan is the single source behind the note, the
// guard and the bake. D43 P5e: a sub-dial is a face, so it leaves the plan
// empty-handed — its hands are pointer rows and its wheels are wheels.
const cpCal = B.compPlan3([{ id: 'c1', type: 'opening' },
                           { id: 'c2', type: 'window', host: 'dial', shows: 'day' },
                           { id: 'c3', type: 'window', host: 'dial', shows: 'month' },
                           { id: 'c4', type: 'subdial', host: 'dial', scale: 'date' },
                           { id: 'c5', type: 'moon', host: 'c4' }]);
ok(cpCal.refuses.length === 0 && cpCal.rows.length === 3,
   'the calendar compiles whole: two windows and a moon, and the date sub-dial that hosts the moon is face paint with no row (D43 P5e)');
const cpBy = {}; cpCal.rows.forEach((r) => { cpBy[r.id] = r; });
ok(cpBy.c2.src === 'weekday' && cpBy.c2.count === 7 && cpBy.c3.count === 12 && cpBy.c5.src === 'moon_age' && cpBy.c5.count === 30,
   'rows name the source and the domain\u2019s own count, never a number the bake invented');
ok(cpCal.rows.map((r) => r.id).join(',') === 'c2,c3,c5' && cpCal.rows[2].hosted === null,
   'a moon whose host is a face is one plain unhosted row: the face is not a row to punch over, so the moon stands on the plate');
const cpReg = B.compPlan3([{ id: 'c1', type: 'subdial', scale: 'hours' },
                           { id: 'c2', type: 'subdial', scale: 'seconds' },
                           { id: 'c3', type: 'window', host: 'c1', shows: 'date' }]);
ok(cpReg.rows.map((r) => r.id).join(',') === 'c3' && cpReg.rows[0].hosted === null,
   'the regulator leaves the bank its one hosted window: both its rings are faces now, not rows, and the window over them stands alone (D43 P5e)');
const cpPhase = B.compPlan3([{ id: 'c1', type: 'subdial', scale: 'none' },
                             { id: 'c2', type: 'moon', host: 'c1' }]);
ok(cpPhase.rows.length === 1 && cpPhase.rows[0].src === 'moon_age' && !cpPhase.rows[0].hosted,
   'a moon over an engraved no-hand subdial is one plain row: the static plate rides in the bank');
const cpFlare = B.compPlan3([{ id: 'c9', type: 'flare', icon: 'datetext' }]);
ok(cpFlare.rows.length === 0 && !cpFlare.refuses.length,
   'a date-printing flare plans no comp and refuses nothing: its words bake as the clock\u2019s rows (clock-text-design)');
const cpUnk = B.compPlan3([{ id: 'z1', type: 'astrolabe' }]);
ok(cpUnk.rows.length === 0 && /astrolabe/.test(cpUnk.refuses[0] || ''),
   'an unknown comp type refuses rather than freezes silently');
const cpMany = B.compPlan3(Array.from({ length: 17 }, (_, i) => ({ id: 'w' + i, type: 'window', shows: 'date' })));
ok(cpMany.rows.length === 17 && cpMany.refuses.length === 1 && /cap of 16/.test(cpMany.refuses[0]),
   'seventeen windows exceed the dial\u2019s 16 complication slots and say so before the guard runs');
// ---- 7e2. the pointer row, D43 P5e ----
// The pointer table the baker used to plan is retired: a sub-dial is a face, so its hands
// are pointer rows the editor (clock-logic.js) plans and the writer bakes through bakeClock3's
// aux seam. What the bake must still guarantee is the row SHAPE the editor feeds it —
// one whole-turn, one-frame, wrapping rotate row over the hand's domain. The face
// itself never reaches the bank: compPlan3 skips it, so it is neither plated nor
// refused.
const ptSecRow = { id: 'c2', type: 'subdial', src: 'second', vmin: 0, vmax: 60, span: 3600, zero: 0, motion: 'rotate' };
ok(B.compPlan3([{ id: 'c2', type: 'subdial', scale: 'seconds' },
                { id: 'c1', type: 'subdial', scale: 'hours' },
                { id: 'c9', type: 'window', host: 'c1', shows: 'date' }]).rows.map((r) => r.id).join(',') === 'c9',
   'no face plans a bank row now: the regulator\u2019s two rings leave the plate bank, its one window stays (D43 P5e)');
ok(B.compPlan3([{ id: 'c2', type: 'subdial', scale: 'date', carrier: 'pointer' }]).rows.length === 0,
   'a date face plans nothing whatever an old design asked: the carrier field is ignored, the hand is the row, not the face',
   JSON.stringify(B.compPlan3([{ id: 'c2', type: 'subdial', scale: 'date', carrier: 'pointer' }])));
// the editor's pointer-row shape must bake through bakeClock3's aux seam, unmodified but for art
const bakedPT = B.bakeClock3({ name: 'pt-plan', serial: 7, bakedMs: 1, plate: PL, hands: [HK], order: [0],
  aux: [Object.assign({}, ptSecRow, { slot: 0, x: 300, y: 120, w: 28, h: 64,
        pivot_x: 14, pivot_y: 56, plane: { rgba: mkPlane(28, 64, 200), w: 28, h: 64 } })] });
// D42 retired the order table: the D34 off-by-one (order:[1] for a hand at slot 0, which
// drew nothing) cannot be written, because every hand is a row with its own depth.
const offByOne = B.verifyBundle3(B.bakeClock3({ name: 'off-by-one', serial: 9, bakedMs: 1,
  plate: PL, hands: [HK], order: [1] }).bytes).sections[0];
ok(offByOne.blob.elements.some((e) => e.class === B.CLASS_AUX && B.SOURCES[e.src] === 'hour12'),
   'D42: a hand is a row whatever an old order table said, so it cannot go undrawn');
const walkPT = B.verifyBundle3(bakedPT.bytes).sections[0];
const ptRow = walkPT.blob.elements.filter((e) => e.class === B.CLASS_AUX && B.SOURCES[e.src] === 'second')[0];
ok(!!ptRow && ptRow.kind === 0 && ptRow.span === 3600 && ptRow.vmax === 60 && ptRow.end === 0 &&
   ptRow.cadence === 1 && ptRow.n_frames === 1,
   'the planned row bakes as one whole-turn, sweeping, one-frame row the shipped C projects');
// ---- 7f. the comp table baked: bank rows, masked contiguous planes ----
const CMP = (slot, src, n, w, h) => ({ slot, src, x: 8, y: 8, w, h,
  planes: Array.from({ length: n }, (_, v) => ({ rgba: mkPlane(w, h, (slot * 100 + v) & 0xFF), w, h })) });
const bakedK = B.bakeClock3({ name: 'Comp Bake', serial: 20261020, bakedMs: 1730000000000,
  plate: PL, hands: [HK], order: [0], comps: [CMP(0, 'date', 31, 40, 24), CMP(1, 'second', 60, 32, 32)] });
const walkK = B.verifyBundle3(bakedK.bytes).sections[0];
const bank0 = walkK.blob.elements[2], bank1 = walkK.blob.elements[3];
ok(walkK.blob.elements.length === 4 && bank0.class === 5 && bank0.kind === 0 && bank0.src === 3 &&
   bank0.n_frames === 31 && bank1.class === 5 && bank1.src === 7 && bank1.n_frames === 60,
   'two bank rows walk back over the plate and the hand: window kind, date and second by id, their domains\u2019 own counts');
ok(bank0.slot === 0 && bank1.slot === 1 && bank0.frame0 === 2 && bank1.frame0 === 33 &&
   walkK.blob.sprites.length === 93 && walkK.blob.sprites[2].size === 40 * 24 * 3 &&
   walkK.blob.sprites[92].size === 32 * 32 * 3,
   'the catalogue seats 31 + 60 masked planes contiguous behind the hand, every tile at w*h*3');
ok(bakedK.meter.artSize === DISC + 40 * 200 * 3 + (40 * 24 * 3 * 31) + (32 * 32 * 3 * 60),
   'the bank sums to plate colour, one hand, and the comp tiles at stride',
   bakedK.meter.artSize + ' B');
ok(walkK.rec.abi_min === 6 && walkK.rec.abi_max === 6 && B.parseBundle3(bakedK.bytes).abi === 6,
   'a comp-carrying bake declares the clock\u2019s one dialect, v6, at the header and both index ends');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, comps: [CMP(0, 'date', 30, 40, 24)] }),
        'indexes 31 plates', 'a date window handed thirty plates is refused, not padded');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, comps: [CMP(0, 'text', 1, 40, 24)] }),
        'no such input', 'a comp the wall clock cannot drive refuses as orb_clock3.c words it');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, comps: [CMP(16, 'date', 31, 40, 24)] }),
        'may not invent one', 'a seventeenth complication slot is the dial\u2019s own sentence');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, comps: [{ slot: 0, src: 'date', x: 440, y: 8, w: 40, h: 24,
  planes: Array.from({ length: 31 }, () => ({ rgba: mkPlane(40, 24), w: 40, h: 24 })) }] }),
        'off the glass', 'a window that would hang over the panel edge refuses at the bake');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, comps: [CMP(0, 'date', 31, 40, 24), CMP(0, 'moon_age', 30, 20, 20)] }),
        'two rows claim', 'two comps on one bank slot is the duplicate the table already refuses');
// C1 re-anchored this vector at the true 8 MB slot (the same over-cap bake, now at
// 230x230 tiles: 60 whole-second plates plus the plate and hand blow 8,323,072 B
// exactly like the 4 MB slot made the old 200x200 ones do). The refusal and its
// sentence — the comp bytes an owner can trade away — are the contract; the old
// literal tile size was one more cap-relative constant, nothing more.
refuses(() => B.bakeClock3({ name: 'x', plate: PL, comps: [CMP(0, 'second', 60, 230, 230)] }),
        'complication tiles cost', 'the over-cap sentence names the comp bytes an owner can trade away');
const pCompR = sp({ frames: 8, fps: 4, unionPx: 49312, bboxW: 402, bboxH: 359, otherB: 4253374,
                    compB: 4000000, hasCage: true, carriageW: 146, carriageH: 146 });
ok(pCompR.carrier === 'refuse' && /4000000 B of complication tiles/.test(pCompR.sentence),
   'a comp table that eats the bank forces the refusal, and the sentence names its cost', pCompR.sentence);
const pCompT = sp({ frames: 15, fps: 15, unionPx: 1402, bboxW: 466, bboxH: 466, otherB: 4251754,
                    compB: 1300000, hasCage: false });
ok(pCompT.carrier === 'bank' && pCompT.keyframes === 5 && pCompT.decim === 3,
   'the same bank thins for the tile bill first: 15 frames to 5 by step 3', pCompT.sentence);
const bkPath = '/tmp/js_bake_parity.orbtheme', bkAnim = '/tmp/js_bake_anim.orbtheme';
const bkCar = '/tmp/js_bake_carriage.orbtheme', bkComp = '/tmp/js_bake_comp.orbtheme',
  bkAux = '/tmp/js_bake_aux.orbtheme';
fs.writeFileSync(bkPath, Buffer.from(baked.bytes));
fs.writeFileSync(bkAnim, Buffer.from(bakedA.bytes));
fs.writeFileSync(bkCar, Buffer.from(bakedC.bytes));
fs.writeFileSync(bkComp, Buffer.from(bakedK.bytes));
// ---- 8. D34: the pointer row, baked here and projected by the shipped C ----
// A sub-dial hand used to cost one whole dial per value: Skeleton's 78.5 px small
// seconds was 60 plates and 3.8 MB, which the D29 guard refused by that number. The
// AUX class carries the same indication as ONE masked plate that MOVES, with the span,
// the origin and the domain written by the theme. The row is the unit of the check, so
// these assertions are about the row's fields, not about a picture.
const AXW = { rgba: mkPlane(28, 64, 120), w: 28, h: 64 };
const auxSec = { slot: 0, src: 'second', motion: 'rotate', span: 3600, zero: 0,
                 vmin: 0, vmax: 60, x: 300, y: 120, w: 28, h: 64,
                 pivot_x: 14, pivot_y: 56, order: 3, plane: AXW };
const auxBar = { slot: 1, src: 'battery', motion: 'slide-x', span: 90, zero: -45,
                 vmin: 0, vmax: 100, x: 200, y: 400, w: 90, h: 10,
                 order: 4, plane: { rgba: mkPlane(90, 10, 90), w: 90, h: 10 } };
const bakedX = B.bakeClock3({ name: 'Pointer Bake', serial: 20261021, bakedMs: 1730000000000,
  plate: PL, hands: [HK], order: [0], aux: [auxSec, auxBar] });
const walkX = B.verifyBundle3(bakedX.bytes).sections[0];
const auxRows = walkX.blob.elements.filter((e) => e.class === B.CLASS_AUX && B.SOURCES[e.src] !== 'hour12');
ok(auxRows.length === 2, 'two pointer rows walk back as rows beside the hand',
   walkX.blob.elements.map((e) => B.CLASS_NAMES[e.class]).join(','));
ok(auxRows[0].src === B.SOURCES.indexOf('second') && auxRows[0].span === 3600 &&
   auxRows[0].vmax === 60 && auxRows[0].vmin === 0 && auxRows[0].end === 0,
   'the rotate row carries its own drive back off its own bytes: a whole turn that wraps',
   JSON.stringify(auxRows.map((r) => [r.src, r.span, r.vmin, r.vmax, r.end])));
ok(auxRows[1].span === 0 && auxRows[1].dx === 90 && auxRows[1].x === 155 && auxRows[1].end === 1,
   'D42: the slide is a travel of 90 px from its placement, the old zero folded into x',
   JSON.stringify([auxRows[1].span, auxRows[1].dx, auxRows[1].x, auxRows[1].end]));
ok(bakedX.meter.artSize === DISC + 40 * 200 * 3 + (28 * 64 * 3) + (90 * 10 * 3),
   'the bank costs a pointer ONE masked plate, whatever its domain covers',
   bakedX.meter.artSize + ' B');
// Sixty seconds on a sub-dial is one row now. The number the old model spent.
// The claim is the one the class exists for, stated as the ratio it actually is:
// one masked plate against one plate per second of a minute, at a tile the size of
// the sub-dial itself. Over 50x on a 40 px dial; Skeleton's real 78.5 px small seconds
// measured 3.8 MB, which is the number the guard quoted, and this row is ~5 KB.
ok(28 * 64 * 3 * 50 < 60 * 40 * 40 * 3,
   'one pointer plate is over fifty times under the 60 whole dials it replaces',
   (28 * 64 * 3) + ' B against ' + (60 * 40 * 40 * 3) + ' B');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, aux: [Object.assign({}, auxSec, { vmax: 0 })] }),
        'not above vmin', 'a pointer over a domain of nothing refuses rather than divide by zero');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, aux: [Object.assign({}, auxSec, { src: 'none' })] }),
        'still row', 'a pointer driven by a value that never changes is a still row, and names no motion');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, aux: [Object.assign({}, auxSec, { span: 7200 })] }),
        'within one turn', 'a pointer cannot travel past one turn');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, aux: [Object.assign({}, auxSec, { pivot_x: 400 })] }),
        'outside its own', 'a pointer cannot turn about a point that is not on it');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, aux: [Object.assign({}, auxBar, { span: 900 })] }),
        'px panel', 'a slide longer than the glass refuses in the panel\u2019s own pixels');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, hands: [HK],
          aux: Array.from({ length: B.CLK_ROW_MAX }, (_, i) => Object.assign({}, auxSec, { slot: i })) }),
        'moving rows', 'D42: a hand and ' + B.CLK_ROW_MAX + ' pointers are past the dial\u2019s ' + B.CLK_ROW_MAX + ' rows');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, aux: [Object.assign({}, auxSec, { motion: 'spin' })] }),
        'names none of them', 'a motion the vocabulary has no word for refuses by name');
// §26 slice 4: the pointer's shadow twin. The row that darkens a sub-dial hand is a
// SECOND aux row — flagged with AUX_F_SHADOW3 in the u8 column, slotted directly after
// its hand — whose pivot column lands its centre on hand centre + light, the same
// §25.2 placement the centred hands' shadows carry. The hand above is 28x64 at
// (300,120) about (14,56); its twin pads two and takes the light (4,4): the plate
// draws at (302,122) turning about (16,58), centre (318,180).
const TWP = { rgba: mkPlane(32, 68, 60), w: 32, h: 68 };
const auxTwin = Object.assign({}, auxSec, {
  shadow: { rgba: TWP.rgba, w: 32, h: 68, x: 302, y: 122, pivot_x: 16, pivot_y: 58 } });
const bakedT = B.bakeClock3({ name: 'Twin Bake', serial: 20261022, bakedMs: 1730000000001,
  plate: PL, hands: [HK], order: [0], aux: [auxTwin, auxBar] });
const walkT = B.verifyBundle3(bakedT.bytes).sections[0];
const twRows = walkT.blob.elements.filter((e) => e.class === B.CLASS_AUX && B.SOURCES[e.src] !== 'hour12');
ok(twRows.length === 3, 'a shadowed pointer bakes as two rows and the battery bar keeps its own, renumbered',
   JSON.stringify(twRows.map((r) => r.slot)));
ok(!(twRows[0].flags & B.AUX_F_SHADOW3) && (twRows[1].flags & B.AUX_F_SHADOW3),
   'the twin row carries the shadow bit and its hand row carries none',
   JSON.stringify(twRows.map((r) => r.flags)));
ok(twRows[1].slot === twRows[0].slot + 1 && twRows[2].slot === twRows[1].slot + 1,
   'the twin takes the slot directly after its hand, and every pointer behind it shifts by one',
   JSON.stringify(twRows.map((r) => r.slot)));
ok(twRows[1].x + twRows[1].pivot_x === twRows[0].x + twRows[0].pivot_x + 4 &&
   twRows[1].y + twRows[1].pivot_y === twRows[0].y + twRows[0].pivot_y + 4,
   'the twin’s centre is the hand’s centre plus the light (4,4): §25.2 in three numbers',
   JSON.stringify(twRows.map((r) => [r.x + r.pivot_x, r.y + r.pivot_y])));
refuses(() => B.bakeClock3({ name: 'x', plate: PL, aux: [Object.assign({}, auxTwin, { shadow: { rgba: mkPlane(32, 68, 60), w: 30, h: 68, x: 302, y: 122, pivot_x: 16, pivot_y: 58 } })] }),
        'one row, one extent', 'a twin plate that lies about its size refuses at the bake');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, aux: [Object.assign({}, auxTwin, { shadow: Object.assign({}, auxTwin.shadow, { pivot_x: 400 }) })] }),
        'outside its own', 'a twin turning about a point off its own plate refuses at the bake');
refuses(() => B.bakeClock3({ name: 'x', plate: PL, aux: Array.from({ length: B.CLK_ROW_MAX / 2 + 1 }, (_, i) => Object.assign({}, auxTwin, { slot: i })) }),
        'twins counted', 'shadowed pointers fill the ' + B.CLK_ROW_MAX + ' rows; one more refuses before any art is drawn');
const bkTwin = '/tmp/js_bake_twin.orbtheme';
const bkBoth = '/tmp/js_bake_bank_and_carriage.orbtheme';
const bkCrop = '/tmp/js_bake_row_crop.orbtheme';
fs.writeFileSync(bkTwin, Buffer.from(bakedT.bytes));
fs.writeFileSync(bkBoth, Buffer.from(bakedAC.bytes));
// The row the crop exists for: a cage canvas at full panel carrying a 100x100 ink window.
// The dial must seat the row at the crop's top-left, at the crop's size.
const bakedCrop = B.bakeClock3({ name: 'Row Crop Projection', serial: 20261022, bakedMs: 1730000000003,
  plate: PL, hands: [HK], order: [0],
  carriage: { x: 0, y: 0, w: 466, h: 466, pivot_x: 250, pivot_y: 250, degrees: 0, fps: 2,
              frames: [cagePlane(1, null), cagePlane(2, null)] } });
fs.writeFileSync(bkCrop, Buffer.from(bakedCrop.bytes));
fs.writeFileSync(bkAux, Buffer.from(bakedX.bytes));
const hasGcc = spawnSync('sh', ['-c', 'command -v gcc >/dev/null && test -f /usr/include/zlib.h']).status === 0;
if (!hasGcc) {
  console.log('SKIP the shipped projection: no gcc or no zlib.h on this bench');
} else {
  const pr = spawnSync(PY, [path.join(ROOT, 'tools', 'verify_js_bake.py'), bkPath, bkAnim, bkCar, bkComp, bkAux, bkTwin], { encoding: 'utf8' });
  // The one claim this slice adds at the device's own door: a plate bank AND a
  // carriage row in the same section. Run ALONE, so both detail lines are the
  // coexistence bundle's and not another fixture's.
  const prBoth = spawnSync(PY, [path.join(ROOT, 'tools', 'verify_js_bake.py'), bkBoth], { encoding: 'utf8' });
  const prCrop = spawnSync(PY, [path.join(ROOT, 'tools', 'verify_js_bake.py'), bkCrop], { encoding: 'utf8' });
  ok(prCrop.status === 0 && /carriage\[\d\] 104x104 draws at \(198,198\)/.test(prCrop.stdout),
     'the compiled dial seats the cropped row at the crop\'s own box, the byte the policy billed',
     (prCrop.stdout.match(/carriage[^\n]*/) || [(prCrop.stdout || prCrop.stderr).trim().split('\n')[0]])[0]);
  ok(prBoth.status === 0 && /plate bank: 2 extra keyframes/.test(prBoth.stdout)
     && /carriage\[\d\] 64x64 draws at \(200,200\)/.test(prBoth.stdout),
     'and the compiled dial projects a plate bank and a carriage row in one section',
     (prBoth.stdout || prBoth.stderr).trim().split('\\n')[0]);
  ok(new RegExp('row\\[0\\] ptr0 arm src=hour12 box 40x200 at \\(233,233\\) colour_off ' + DISC + ' turn 3600 from 0').test(pr.stdout),
     'and seats the hour hand as row 0 at the element rect, the plate-colour size its offset',
     (pr.stdout.match(/row\[0\] ptr0.*/) || ['none'])[0]);
  // D42's shadow contract across the wire: the twin's centre is its row's centre plus
  // the light, and its arbour in its own art is the hand's centre less its draw point —
  // the composer's whole shadow placement in three numbers.
  ok(/row\[1\] ptr1 arm src=none box 40x200 at \(237,237\).*shadow-twin/.test(pr.stdout),
     'and seats the shadow as the twin in the next slot, its draw point the crop\u2019s',
     (pr.stdout.match(/row\[1\] ptr1.*/) || ['none'])[0]);
  ok(/row\[1\] shadow centre \(255,425\) = row centre \(253,423\) \+ light \(2,2\), crop pivot \(18,188\)/.test(pr.stdout),
     'and the light offset survives the projection exactly as the composer encoded it',
     (pr.stdout.match(/row\[1\] shadow centre.*/) || ['none'])[0]);
  ok(new RegExp('plate bank: 2 extra keyframes at ' + DISC + ', ' + (DISC + 466 * 466 * 2)).test(pr.stdout),
     'and the projection fills the bgAnim table with the keyframes\' own offsets',
     (pr.stdout.match(/plate bank.*/) || ['none'])[0]);
  ok(/carriage\[\d\] 64x64 draws at \(200,200\)/.test(pr.stdout) && /carriage: row \d+, 3 frames @ 12 fps/.test(pr.stdout),
     'and the browser\'s carriage bake projects as the animated row at its box and tempo',
     (pr.stdout.match(/carriage.*/) || ['none'])[0]);
  ok(/comp\[0\] window src=date box 40x24 at \(8,8\) 31 plates .* stride 2880 value_min 1/.test(pr.stdout) &&
     /comp\[1\] window src=second .* 60 plates .* stride 3072/.test(pr.stdout),
     'and the dial\u2019s own projection seats both comp rows: date over 31 plates from value 1, second over 60',
     (pr.stdout.match(/comp\[0\].*/) || ['none'])[0]);
  // D34's pointers across the wire, as D42 rows: the browser wrote them, the SHIPPED C
  // read them into clk_row_t. A pointer the dial cannot seat is a hand that sits at
  // twelve and reads as a watch that is simply wrong.
  ok(/row\[1\] ptr1 arm src=second box 28x64 at \(300,120\) colour_off \d+ turn 3600 from 0 travel \(0,0\) over 0\.\.60 end wrap/.test(pr.stdout),
     'and the rotate row arrives with its own turn, origin and domain',
     (pr.stdout.match(/row\[1\] ptr1 arm src=second.*/) || ['none'])[0]);
  ok(/row\[2\] ptr2 arm src=battery box 90x10 at \(155,400\) colour_off \d+ turn 0 from 0 travel \(90,0\) over 0\.\.100 end flyback/.test(pr.stdout),
     'and the slide arrives as a travel in pixels from its placement, not as an angle',
     (pr.stdout.match(/row\[2\] ptr2 arm src=battery.*/) || ['none'])[0]);
  ok(/row\[2\] ptr2 arm src=none box 32x68 at \(302,122\).*shadow-twin/.test(pr.stdout),
     'the pointer twin projects as a flagged row in the slot after its pointer',
     (pr.stdout.match(/row\[2\] ptr2 arm src=none.*/) || ['none'])[0]);
  ok(/row\[2\] shadow centre \(318,180\) = row centre \(314,176\) \+ light \(4,4\)/.test(pr.stdout),
     'and the pointer twin keeps the §25.2 light identity exactly as the composer encoded it',
     (pr.stdout.match(/row\[2\] shadow centre.*/) || ['none'])[0]);
  ok(pr.status === 0, 'the shipped orb_clock3.c projects all six browser bakes, comp table included',
     (pr.stdout || pr.stderr).trim().split('\n')[0]);
}

// ---- P7 (D43 §8): an app's design rides after the banks, pointed at by words 29..31 -----
{
  const D = new TextEncoder().encode(JSON.stringify({ format: 'wc-design', schema: 1, note: 'caf\u00e9 \u2014 round trip' }));
  const jd = B.writeBundle3(Object.assign({}, model, { design: D })).bytes;
  const dPath = path.join(OUT, 'from_js_design.orbtheme'), pyPath = path.join(OUT, 'from_py_design.orbtheme');
  fs.mkdirSync(OUT, { recursive: true }); fs.writeFileSync(dPath, jd);
  const pyw = spawnSync(PY, ['-c',
    'import sys; sys.path.insert(0, sys.argv[1]); import orbbundle as ob, make_bundle_fixture as m; ' +
    'ob.write_bundle(sys.argv[2], m.NAME, m.SECTIONS, serial=m.SERIAL, baked_ms=m.BAKED_MS, design=bytes.fromhex(sys.argv[3])); ' +
    'raw = open(sys.argv[4], "rb").read(); ob.read_bundle(sys.argv[4]); d, why = ob.read_design(raw); print(d.hex() if d is not None else "NONE " + why)',
    path.join(ROOT, 'tools'), pyPath, Buffer.from(D).toString('hex'), dPath], { encoding: 'utf8', maxBuffer: 1 << 26 });
  ok(pyw.status === 0, 'the authority writes and reads a design', String(pyw.stderr).trim().split('\n').pop());
  const py = pyw.status === 0 ? new Uint8Array(fs.readFileSync(pyPath)) : new Uint8Array(0);
  ok(py.length === jd.length && firstDiff(py, jd) === -1, 'browser and authority write a design byte for byte alike', 'first diff ' + firstDiff(py, jd));
  ok(String(pyw.stdout).trim() === Buffer.from(D).toString('hex'), 'the authority reads the browser\u2019s design back exactly');
  ok(jd.length === js.length + D.length && firstDiff(jd.subarray(128, js.length), js.subarray(128)) === -1, 'the design only appends: region and banks are the design-less file\u2019s');
  const rd = B.readDesign3(jd);
  ok(rd.design && hex(rd.design) === hex(D) && B.verifyBundle3(jd).header.designSize === D.length, 'the browser reads it back, and still verifies the dial');
  ok(B.readDesign3(js).design === null && /carries no design/.test(B.readDesign3(js).why), 'a file without one says it cannot be reopened');
  const bad = jd.slice(); bad[bad.length - 1] ^= 0xff;
  let dialOk = true; try { B.verifyBundle3(bad); } catch (e) { dialOk = false; }
  ok(dialOk && /damaged/.test(B.readDesign3(bad).why), 'a damaged design is refused as a design while the dial still verifies');
  ok(/past the end/.test(B.readDesign3(jd.subarray(0, jd.length - 3)).why), 'a torn one names that');
  refuses(() => B.writeBundle3(Object.assign({}, model, { design: new Uint8Array(B.THEME_UPLOAD_MAX) })), 'more than the', 'a design that would push the file past the upload cap is refused at the writer');
  const capC = fs.readFileSync(path.join(ROOT, 'main', 'art', 'orb_theme.h'), 'utf8').match(/#define ORB_THEME_UPLOAD_MAX\s+\(0x([0-9a-f]+)u \+ 0x([0-9a-f]+)u\)/i);
  ok(capC && parseInt(capC[1], 16) + parseInt(capC[2], 16) === B.THEME_UPLOAD_MAX, 'the browser\u2019s cap is the firmware\u2019s ORB_THEME_UPLOAD_MAX', capC && capC[0]);
}

// clock-text (docs/specs/clock-text-design.md): the dial's words as rows and the clock's text table
{
  const cov = (w, h) => { const r = new Uint8Array(w * h * 4); for (let i = 0; i < w * h; i++) { r[i * 4] = r[i * 4 + 1] = r[i * 4 + 2] = 255; r[i * 4 + 3] = i % 3 ? 255 : 0; } return r; };
  const glyphs = Array.from({ length: 95 }, (_, g) => (g >= 16 && g <= 26 ? { rgba: cov(8, 12), w: 8, h: 12 } : null));
  const ctB = B.bakeClock3({ name: 'Words', plate: PL, clockText: {
    fonts: [{ w: 8, h: 12, space: 4, track: 1, colour: '#88ff88', planes: glyphs }],
    picks: [{ x: 200, y: 100, w: 10, h: 14, planes: Array.from({ length: 4 }, () => ({ rgba: mkPlane(10, 14, 200), w: 10, h: 14 })), src: 'date', digit: 'tens', vmin: 0 }],
    labels: [{ x: 150, y: 300, w: 100, h: 16, panel: { rgba: new Uint8Array(100 * 16 * 4), w: 100, h: 16 }, font: 0, pad: 1, halign: 1, valign: 1, prog: [0x95, 58, 0x97, 58, 0x98], cs: 0 }] } });
  const wk = B.verifyBundle3(ctB.bytes).sections[0], els = wk.blob.elements;
  const vals = els.find((e) => e['class'] === B.CLASS_VALUES), vsp = wk.blob.sprites[vals.frame0], vb = Array.from(wk.art.subarray(vsp.off, vsp.off + vsp.size));
  const pick = els.find((e) => e['class'] === 8 && e.n_frames === 4), lab = els.find((e) => e['class'] === 8 && e.kind === 2), font = els.find((e) => e['class'] === 0);
  ok(vals.src === 1 && vb[0] === 2 && vb[1] === pick.slot && vb[2] === 1 && vb[3] === B.SOURCES.indexOf('date') && vb[4] === B.DIGITS.indexOf('tens') && vb[6] === lab.slot && vb[7] === 2 && vb[8] === 0 && vb[9] === 5 && vb[10] === 0x95,
    'the words bake a picked cell, a label and the clock\u2019s text table (layout 1) naming their slots', JSON.stringify(vb));
  ok(font && font.n_frames === 95 && lab.src === B.SOURCES.indexOf('text') && (lab.str & 0xF) === 0 && lab.digit === 1 && lab.end === 1 && pick.src === 0,
    'a coverage font of the glyphs the format writes, the label naming it for its normal tone, the cell a still row of frames');
  refuses(() => B.bakeClock3({ name: 'x', plate: PL, clockText: { fonts: [], labels: [{ x: 0, y: 0, w: 10, h: 10, panel: { rgba: new Uint8Array(400), w: 10, h: 10 }, font: 0, prog: [65] }] } }),
    'names font 0 of 0', 'a label naming a font the words do not carry is refused');
  /* a panel that draws nothing ships as an empty frame (0x0, 0 B; orb_clock3.c flags the row
   * CLK_FLAG_LABEL_CLEAR and the stage composes onto a cleared plane); a drawn one whole */
  const panelOf = (panel) => {
    const b = B.bakeClock3({ name: 'Words', plate: PL, clockText: { fonts: [{ w: 8, h: 12, space: 4, track: 1, colour: '#88ff88', planes: glyphs }],
      labels: [{ x: 150, y: 300, w: 100, h: 16, panel, font: 0, pad: 1, halign: 1, valign: 1, prog: [0x95], cs: 0 }] } });
    const s = B.verifyBundle3(b.bytes).sections[0], l = s.blob.elements.find((e) => e['class'] === 8 && e.kind === 2);
    return { sp: s.blob.sprites[l.frame0], l, art: s.art.length };
  };
  const clr = panelOf({ rgba: new Uint8Array(100 * 16 * 4), w: 100, h: 16 }), none = panelOf(null);
  const drawnRgba = new Uint8Array(100 * 16 * 4); drawnRgba[4 * 777 + 3] = 1;    // one faint texel
  const drawn = panelOf({ rgba: drawnRgba, w: 100, h: 16 });
  ok(clr.sp.size === 0 && clr.sp.w === 0 && clr.sp.h === 0 && clr.l.w === 100 && clr.l.h === 16,
    'a clear label panel ships as an empty frame, the row keeping its 100x16 box', JSON.stringify(clr.sp));
  ok(none.sp.size === 0 && none.art === clr.art, 'no panel at all bakes the same bank as a clear one', none.art + ' / ' + clr.art);
  ok(drawn.sp.size === 100 * 16 * 3 && drawn.sp.w === 100 && drawn.art - clr.art === 100 * 16 * 3,
    'a panel with one texel drawn ships whole (w*h*3), the difference the clear one saves', drawn.sp.size + ' B, banks ' + drawn.art + ' / ' + clr.art);
}

console.log(fails ? fails + ' FAILED of ' + checked : 'RESULT: PASS  ' + checked + ' checks');
process.exit(fails ? 1 : 0);