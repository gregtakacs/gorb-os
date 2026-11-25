// Engine suite: the decisions watch-engine.js makes about uploaded art, with no browser.
// Pins that an art-free design serializes byte-identically (so no Design ID already in
// the field changes), that a transparent subdial ships no plate and punches nothing, and
// that the registry, the fit gate and the sprite pivot maths behave.
const { E, SIZES } = require('./headless-stub.js');
const legacy3 = global.legacy3, hand3 = global.hand3;
let fails = 0;
let checked = 0;
const ok = (cond, name, extra) => { checked++; console.log((cond ? 'PASS ' : 'FAIL ') + name + (extra ? '  [' + extra + ']' : '')); if (!cond) fails++; };
const eq = (a, b, name) => ok(JSON.stringify(a) === JSON.stringify(b), name, JSON.stringify(a) + ' vs ' + JSON.stringify(b));
const base = legacy3({ print: 'roman', color: 'cream', comps: [{ id: 'c1', type: 'subdial', angle: 30, dist: 100, size: 60, scale: 'seconds', style: 'enamel' }], centre: { hour: 1, minute: 1 } });

// ---- canonDesign: an art-free design must be byte-identical to the old one ---------
const clean = E.canonDesign(JSON.parse(JSON.stringify(base)));
const withArt = E.canonDesign(legacy3(JSON.parse(JSON.stringify(Object.assign({}, base, {
  bgArt: '', bgFit: 'cover', bgX: 0, bgY: 0, bgSize: 442, bgOpacity: 1,
  hands: { 'centre-hour': { art: '', pivotX: 0, pivotY: 0 } },
})))));
eq(withArt, clean, 'canonDesign: empty art fields vanish, so an old Design ID still matches');
const placed = E.canonDesign(legacy3(JSON.parse(JSON.stringify(Object.assign({}, base, {
  bgArt: 'sky-abcd1234', bgFit: 'contain', bgX: 12, bgSize: 442, hands: { 'centre-hour': { art: 'h-11112222', pivotX: 20, pivotY: 33 } },
})))));
ok(placed.bgArt === 'sky-abcd1234' && placed.bgFit === 'contain' && placed.bgX === 12, 'canonDesign: set bg fields survive');
ok(!('bgSize' in placed), 'canonDesign: the default bgSize 442 is deleted');
ok(hand3(placed, 'centre-hour').art === 'h-11112222' && hand3(placed, 'centre-hour').pivotY === 33, 'canonDesign: hand art and authored pivot survive');
const zeroPivot = E.canonDesign(legacy3(JSON.parse(JSON.stringify(Object.assign({}, base, { hands: { 'centre-hour': { art: 'h-1', pivotX: 0, pivotY: 0 } } })))));
ok(hand3(zeroPivot, 'centre-hour').pivotX === undefined, 'canonDesign: a 0,0 pivot falls back to hub-ink auto');
const noArt = E.canonDesign(legacy3(JSON.parse(JSON.stringify(Object.assign({}, base, { hands: { 'centre-hour': { pivotX: 44, pivotY: 9 } } })))));
ok(!hand3(noArt, 'centre-hour') || hand3(noArt, 'centre-hour').pivotX === undefined, 'canonDesign: a pivot with no art reference vanishes');
// the surface slot is its own decision: filling it must not leave plate keys on the design
const sfOnly = E.canonDesign(JSON.parse(JSON.stringify(Object.assign({}, base, { sfArt: 'face-99990000', sfFit: 'contain', sfX: 7, sfSize: 442, sfOpacity: 1 }))));
ok(sfOnly.sfArt === 'face-99990000' && sfOnly.sfFit === 'contain' && sfOnly.sfX === 7, 'canonDesign: set sf fields survive');
ok(!('sfSize' in sfOnly) && !('sfOpacity' in sfOnly), 'canonDesign: default sf size and opacity are deleted');
ok(!('bgArt' in sfOnly) && !('bgFit' in sfOnly) && !('bgX' in sfOnly), 'canonDesign: a surface-only design carries no plate-backdrop keys at all');
const sfBlank = E.canonDesign(JSON.parse(JSON.stringify(Object.assign({}, base, { sfArt: '', sfFit: 'cover', sfX: 3, sfY: 4, sfSize: 300, sfOpacity: 0.5 }))));
eq(sfBlank, clean, 'canonDesign: an empty sf reference drops the whole group, stale offsets included');
ok(E.artInDial({}, 'no-such-asset', {}) === false, 'artInDial refuses an id with no bytes instead of drawing nothing silently');
ok(!!E.COMP_STYLES.subdial.transparent, 'COMP_STYLES.subdial carries the transparent entry');

// ---- owner, 2026-11-05: a sub-dial lends a hand its centre and its layer, never its look ----
{
  const OPT = { finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, hands: 'breguet', handFinish: 'blued' };
  const sd = (hand, face) => E.face(Object.assign({ design: E.canonDesign({ comps: [Object.assign({ id: 's1', type: 'subdial', angle: 180, dist: 100, size: 60, style: 'enamel' }, face),
    Object.assign({ id: 'p1', type: 'hand', host: 's1', shows: 'second' }, hand), { id: 'p2', type: 'hand', host: 'dial', shows: 'minute' }] }) }, OPT));
  const fin = (f, id) => f.hands.find((h) => h.id === id).fin;
  const plain = sd({}, {}), gilt = sd({}, { hfinish: 'gilt' }), own = sd({ finish: 'steel' }, { hfinish: 'gilt' });
  ok(JSON.stringify(fin(gilt, 'p1')) === JSON.stringify(fin(plain, 'p1')) && !('hfinish' in E.canonDesign({ comps: [{ id: 's1', type: 'subdial', hfinish: 'gilt', hstyle: 'leaf' }] }).comps[0]),
    'a face offers its hands no finish: the field is gone, and a hand on it looks as it would anywhere');
  ok(JSON.stringify(fin(gilt, 'p2')) === JSON.stringify(fin(plain, 'p2')), 'and a hand on the dial is untouched by it');
  ok(JSON.stringify(fin(own, 'p1')) === JSON.stringify(sd({ finish: 'steel' }, {}).hands.find((h) => h.id === 'p1').fin), 'a hand that names its own finish breaks the link');
  const c0 = E.canonDesign({ comps: [{ id: 's1', type: 'subdial', scale: 'seconds', hstyle: 'auto', hfinish: 'auto' }] }).comps[0];
  ok(!('hstyle' in c0) && !('hfinish' in c0), 'canon drops a face\u2019s auto defaults, so an untouched sub-dial keeps its Design ID');
}

// ---- layout()/buildSubdials(): the plate really is gone ----------------------------
const faceOf = (style, bgId) => {
  const d = E.canonDesign(legacy3({ print: 'roman',
    comps: [{ id: 'c1', type: 'subdial', angle: 30, dist: 100, size: 60, scale: 'seconds', style: style, open: 0.5 },
      { id: 'c2', type: 'window', host: 'c1', angle: 0, dist: 0, size: 1, shows: 'custom' }],
    centre: { hour: 1, minute: 1 } }));
  return E.face(Object.assign({ design: d, finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 }, bgId ? { bgArt: bgId, bgSize: 442 } : {}));
};
const solid = faceOf('enamel'), ghost = faceOf('transparent');
ok(solid.lay.dialHoles.filter((h) => h.hidden).length === 1, 'layout: an open enamel subdial still punches its hidden centre');
ok(ghost.lay.dialHoles.filter((h) => h.hidden).length === 0, 'layout: a transparent subdial punches nothing, so art under it survives');
ok(ghost.lay.dialHoles.filter((h) => h.seal).length >= 1, 'layout: a window hosted on a transparent subdial is carried by the dial');
ok(solid.lay.subHoles['c1'] && solid.lay.subHoles['c1'].length === 1, 'layout: a window on a real subdial still cuts that subdial');
ok(ghost.subLayers.length === 1 && ghost.subLayers[0].transparent === true, 'buildSubdials: the transparent plate is flagged');
ok((ghost.handOrder || []).indexOf('c1-hand') >= 0, 'the pointer hand on a transparent subdial is still mounted', (ghost.handOrder || []).join(','));
ok(!!(ghost.hands || []).find((h) => h.id === 'c1-hand'), 'the transparent subdial keeps its hand record for the kit');
console.log('   solid dialHoles=' + JSON.stringify(solid.lay.dialHoles.map((h) => [h.kind, !!h.hidden, !!h.seal])));
console.log('   ghost dialHoles=' + JSON.stringify(ghost.lay.dialHoles.map((h) => [h.kind, !!h.hidden, !!h.seal])));
ok(solid.lay.dialHoles.filter((h) => h.hidden).length - ghost.lay.dialHoles.filter((h) => h.hidden).length === 1,
  'exactly one punch disappears when the plate becomes transparent (the open centre)');
ok(ghost.lay.subHoles['c1'].length === 0, 'nothing is left to cut on a plate that does not ship');

// ---- the art registry --------------------------------------------------------------
const mk = (id, w, h, kind) => { const u = 'data:image/' + (kind === 'svg' ? 'svg+xml' : 'png') + ';base64,' + Buffer.from(id).toString('base64'); SIZES[u] = [w, h]; return u; };
const urlA = mk('alpha-1', 90, 40, 'png');
E.assetRestore([{ id: 'alpha-1', name: 'alpha.png', mime: 'image/png', kind: 'png', dataUrl: urlA }]);
E.assetRestore([{ id: 'beta-svg', name: 'beta.svg', mime: 'image/svg+xml', kind: 'svg', dataUrl: mk('beta-svg', 512, 512, 'svg') }]);
setTimeout(() => {
  ok(E.assetReady('alpha-1') && E.assetGet('alpha-1').w === 90, 'a restored png decodes and records its natural size');
  ok(E.assetReady('beta-svg') && E.assetGet('beta-svg').w === 512, 'a restored svg decodes at its stamped size');
  ok(!!E.assetGet('alpha-1').sha, 'a sha32 identity is computed at rest');
  ok(E.assetFits('alpha-1', 60, 60, 'contain').ok === true, 'assetFits: contain into a smaller box is allowed');
  const cov = E.assetFits('alpha-1', 60, 60, 'cover');
  ok(cov.ok === false && cov.scale > 1.4 && cov.scale < 1.6, 'assetFits: cover prices the real fill scale, not the box', JSON.stringify(cov.scale));
  const up = E.assetFits('alpha-1', 200, 200, 'cover');
  ok(up.ok === false && up.upscale === true, 'assetFits: an upsample is refused with the numbers named', up.why);
  ok(up.why.indexOf('90×40') > 0 && up.why.indexOf('200×200') > 0, 'assetFits names source and box');
  ok(E.assetFits('alpha-1', 20, 9, 'stretch').ok === true, 'assetFits: stretch shrinks both axes, so nothing is magnified');
  ok(E.assetFits('beta-svg', 900, 900).ok === true, 'assetFits: vector art is never an upsample');
  ok(E.assetFits('nope-1', 10, 10).ok === false, 'assetFits: a dangling reference reports as missing');
  ok(E.assetDump(true).filter((r) => r.dataUrl).length === 2, 'assetDump(true) round-trips the bytes');
  ok(E.assetDump(false).every((r) => !r.dataUrl), 'assetDump(false) is references only, which is what a Design ID carries');
  ok(E.assetBytes() > 0, 'assetBytes reports the store size');
  ok(E.assetRestore([{ id: 'alpha-1', kind: 'png', name: 'alpha.png', dataUrl: urlA }]).added === 0, 're-restoring an id already decoded is a no-op');
  const needy = E.assetRestore([{ id: 'gamma-9', kind: 'png', name: 'gamma.png' }]);
  ok(needy.added === 0 && needy.needBytes === 1, 'a reference with no bytes is counted as needing them');
  const sp = E.handSpriteAsset('alpha-1', { maxW: 200, maxH: 200 });
  ok(sp && sp.c && isFinite(sp.px) && isFinite(sp.py), 'handSpriteAsset answers the {c,px,py} contract');
  ok(sp && sp.snapped === true, 'no authored pivot takes the hub-ink centroid');
  const sp2 = E.handSpriteAsset('alpha-1', { maxW: 200, maxH: 200, pivotX: 45, pivotY: 20 });
  ok(sp2 && Math.abs(sp2.px - 45 * sp2.scale) < 1e-6 && Math.abs(sp2.py - 20 * sp2.scale) < 1e-6, 'an authored source pivot scales with the sprite');
  ok(E.handSpriteAsset('nope-1') === null, 'a missing asset yields no sprite rather than a blank hand');
  const big = E.handSpriteAsset('beta-svg', { maxW: 30, maxH: 30 });
  ok(big && big.c.width <= 30 && big.c.height <= 30, 'a sprite is capped to the box the hand could sweep');
  // a dangling reference must not take the render down with it
  const dangling = E.face({ design: E.canonDesign(legacy3({ print: 'roman', bgArt: 'gone-1', comps: [], centre: { hour: 1 } })), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
  ok(!!dangling.dial && !!dangling.outer, 'face() with a dangling art reference still builds every layer');
  ok(E.drawAsset(dangling.dial.getContext('2d'), 'gone-1', { x: 233, y: 233, w: 100, h: 100 }) === false, 'drawAsset says false for art that cannot draw');
  ok(E.drawAsset(dangling.dial.getContext('2d'), 'alpha-1', { x: 233, y: 233, w: 100, h: 100 }) === true, 'drawAsset draws held art');

  // ---- the backdrop really lands at the plate slot, under the geartrain -----------
  const { CANVASES, ALPHAS } = require('./headless-stub.js');
  const before = CANVASES.length;
  E.movement({ design: { comps: [] }, finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, plate: 'classic', bgArt: 'alpha-1', bgSize: 300, bgX: 10, bgY: -5, bgFit: 'contain', bgOpacity: 0.5 });
  const painted = CANVASES.slice(before).some((c) => (c._ctx && c._ctx.draws || []).some((d) => d.src && d.src === urlA));
  ok(painted, 'movement() draws the held backdrop into the plate canvas');
  const before2 = CANVASES.length;
  E.movement({ design: { comps: [] }, finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, plate: 'classic' });
  ok(!CANVASES.slice(before2).some((c) => (c._ctx && c._ctx.draws || []).some((d) => d.src && d.src === urlA)), 'no backdrop, no draw: the plate stays procedural');

  /* ---- ordering: the dial-surface art must be laid BEFORE the print -----------------
   * A stub cannot show colour, but it can show sequence. On the dial canvas the art's
   * drawImage has to come before the first numeral fillText; art drawn after the print
   * would bury the numerals, markers and chapter ring the user sets themselves. */
  const SF = { comps: [{ id: 'h', type: 'hand', host: 'dial', shows: 'hour', scale: { style: 'roman', at: 'fixed', radius: 216 } }, { id: 'm', type: 'hand', host: 'dial', shows: 'minute' }] };
  const sfFace = E.face({ design: E.canonDesign(Object.assign({ sfArt: 'alpha-1' }, JSON.parse(JSON.stringify(SF)))), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
  const sfOps = sfFace.dial.getContext('2d').ops || [];
  const iArt = sfOps.findIndex((o) => o.op === 'drawImage' && o.src === urlA);
  const iTxt = sfOps.findIndex((o) => o.op === 'fillText');
  ok(iArt >= 0, 'face() draws the surface art into the dial canvas', 'ops=' + sfOps.length);
  ok(iTxt >= 0, 'that dial really prints numerals (its hour hand\u2019s Roman scale) for the art to sit under', 'ops=' + sfOps.length);
  ok(iArt >= 0 && iTxt >= 0 && iArt < iTxt, 'the art is under the print, not over it', 'art@' + iArt + ' first text@' + iTxt);
  ok(iArt > 0 && sfOps.slice(Math.max(0, iArt - 3), iArt).some((o) => o.op === 'clip'), 'the art is clipped to the dial circle as it is laid');
  const noSf = E.face({ design: E.canonDesign(JSON.parse(JSON.stringify(SF))), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
  ok(!(noSf.dial.getContext('2d').ops || []).some((o) => o.op === 'drawImage' && o.src === urlA), 'a design with no surface art leaves the dial procedural');
  // both slots at once: one image, two different canvases
  const both = E.movement({ design: { comps: [] }, finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, plate: 'classic', bgArt: 'alpha-1' });
  const bothFace = E.face({ design: E.canonDesign(Object.assign({ sfArt: 'alpha-1' }, JSON.parse(JSON.stringify(SF)))), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, bgArt: 'alpha-1' });
  const plateHit = (both.plate._ctx || both.plate.getContext('2d')).draws.some((d) => d.src === urlA);
  const dialHit = (bothFace.dial._ctx || bothFace.dial.getContext('2d')).draws.some((d) => d.src === urlA);
  ok(plateHit && dialHit, 'the same stored image draws into the plate canvas and the dial face separately, so the slots cannot overwrite each other', 'plate=' + plateHit + ' dial=' + dialHit);

  // ---- the alpha<6 kill runs once, at ingest, and re-encodes ----------------------
  const w = 4, h = 4, data = new Uint8ClampedArray(w * h * 4);
  for (let i = 3; i < data.length; i += 4) data[i] = 200;                // solid ink
  data[3] = 3; data[7 * 4 + 3] = 5; data[11 * 4 + 3] = 0;                // two sub-threshold, one already clear
  const faintUrl = 'data:image/png;base64,' + Buffer.from('faint.png').toString('base64');
  SIZES[faintUrl] = [w, h]; ALPHAS[faintUrl] = data;
  E.assetRestore([{ id: 'faint-1', name: 'faint.png', kind: 'png', dataUrl: faintUrl }]);
  setTimeout(() => {
    const f = E.assetGet('faint-1');
    ok(!!f && f.dataUrl !== faintUrl, 'sub-threshold texels forced a re-encode at ingest');
    const body = JSON.parse(Buffer.from(f.dataUrl.split(',')[1], 'base64').toString('utf8'));
    ok(body.faint === 0, 'the stored bytes hold no alpha in 1..5 (prep_watch_kit INVISIBLE agrees)', JSON.stringify(body));
    ok(body.ink === w * h - 3, 'real ink survived the clean (16 texels, 2 sub-threshold, 1 already clear)', JSON.stringify(body));
    // centroid maths, on ink the stub hands back directly
    const c2 = new (require('./headless-stub.js').FakeCanvas)(); c2.width = 10; c2.height = 10;
    const d2 = new Uint8ClampedArray(10 * 10 * 4);
    d2[(0 * 10 + 0) * 4 + 3] = 255;                                       // ink at the top-left corner
    d2[(0 * 10 + 9) * 4 + 3] = 255;                                       // and the top-right
    c2._alpha = d2;
    const ct = E.inkCentroidOf(c2);
    ok(Math.abs(ct[0] - 4.5) < 1e-6 && ct[1] === 0, 'inkCentroidOf weighs the ink, not the box', JSON.stringify(ct));
    // ---- art zoom: the box that is drawn must be the box that is priced -------------
    const FC2 = require('./headless-stub.js').FakeCanvas;
    const zoomDraw = (z) => { const c = new FC2(); c.width = 466; c.height = 466; E.drawAsset(c.getContext('2d'), 'alpha-1', { x: 233, y: 233, w: 100, h: 100, fit: 'stretch', zoom: z }); return c.getContext('2d').draws.slice(-1)[0].args; };
    const zb1 = zoomDraw(1), zb25 = zoomDraw(2.5);
    ok(Math.abs(zb25[2] - zb1[2] * 2.5) < 1e-6 && Math.abs(zb25[3] - zb1[3] * 2.5) < 1e-6, 'drawAsset multiplies the drawn box by zoom', JSON.stringify([zb1.slice(2), zb25.slice(2)]));
    ok(zb1[0] === -zb1[2] / 2 && zb1[1] === -zb1[3] / 2 && zb25[0] === -zb25[2] / 2 && zb25[1] === -zb25[3] / 2, 'the box stays centred on the anchor at every zoom, so scaling never slides the art off its offset', JSON.stringify([zb1.slice(0, 2), zb25.slice(0, 2)]));
    ok(E.assetFits('alpha-1', 60, 60, 'contain', 1).ok === true, 'contain at zoom 1 is allowed');
    const zup = E.assetFits('alpha-1', 60, 60, 'contain', 2);
    ok(zup.ok === false && zup.upscale === true, 'that same contain at zoom 2 is an upscale and is refused, not silently resampled', zup.why);
    const abz = E.artBox('alpha-1', { x: 253, y: 223, w: 100, h: 100, fit: 'stretch', zoom: 1.5 });
    ok(abz.w === 150 && abz.x === 253, 'artBox reports the zoomed box in dial space, which is what the guide frames', JSON.stringify(abz));
    const drawn = new FC2(); drawn.width = 466; drawn.height = 466;
    E.drawAsset(drawn.getContext('2d'), 'alpha-1', { x: 253, y: 223, w: 100, h: 100, fit: 'stretch', zoom: 1.5 });
    const dArgs = drawn.getContext('2d').draws.slice(-1)[0].args;
    ok(Math.abs(dArgs[2] - abz.w) < 1e-6 && Math.abs(dArgs[3] - abz.h) < 1e-6, 'and the guide box is the box drawAsset paints: one implementation, no drift', JSON.stringify([dArgs, abz.w, abz.h]));
    ok(!('sfZoom' in E.canonDesign({ sfArt: 'alpha-1', sfZoom: 1 })), 'a zoom of 1 is the identity and does not reach the Design ID');
    const z = E.canonDesign({ sfArt: 'alpha-1', sfZoom: 1.4 });
    ok(!('sfZoom' in z) && z.sfSize === Math.round(442 * 1.4), 'an old zoom folds into Size, the one scale an art slot keeps (owner, 2026-11-05)', JSON.stringify(z));
    ok(E.canonDesign({ sfArt: 'alpha-1', sfSize: 300, sfZoom: 2 }).sfSize === 600, 'over an authored Size too');
    const k = E.canonDesign({ mkArt: 'alpha-1', mkKey: '#FFFFFF', mkKeyTol: 10.4, mkKeyEdge: 300 });
    ok(k.mkKey === '#FFFFFF' && k.mkKeyTol === 10 && !('mkKeyEdge' in k), 'a see-through colour keeps its clear distance, rounded, and drops an out-of-range solid one', JSON.stringify(k));
    ok(!('wdKeyTol' in E.canonDesign({ wdArt: 'alpha-1', wdKeyTol: 20 })), 'a window with no see-through colour is not a choice');
    // white key, clear within 24, solid from 160: white and near-white clear; a grey edge pixel is
    // read as part-covered ink with the white taken back out (a dark pixel, part clear); black stays
    const px = E.seeThrough(new Uint8ClampedArray([255, 255, 255, 255, 240, 240, 240, 255, 128, 128, 128, 255, 0, 0, 0, 255]), 255, 255, 255, 24, 160);
    ok(px[3] === 0 && px[7] === 0 && px[15] === 255 && px[12] === 0, 'see-through: clear within the window, ink past the solid distance untouched', Array.from(px).join(','));
    // the unmix at that coverage: 128 = a*c + (1 - a)*255 gives c ~ 87, a dark ink well below the grey it read as
    const a8 = px[11] / 255, c8 = (128 - (1 - a8) * 255) / a8;
    ok(px[11] === Math.round(255 * (127 - 24) / 136) && Math.abs(px[8] - c8) <= 1 && px[8] < 128, 'and an edge pixel between them is antialiased ink, not a light rim: part clear, its colour unmixed from the key', Array.from(px.slice(8, 12)).join(',') + ' vs ' + c8.toFixed(1));
    const hard = E.seeThrough(new Uint8ClampedArray([128, 128, 128, 255]), 255, 255, 255, 24, 24);
    ok(hard[3] === 255 && hard[0] === 128, 'solid at or inside clear is a hard edge: only the clear window acts', Array.from(hard).join(','));
    /* ---- the arbour outside the ink ----------------------------------------------
     * A hand whose hub hides under a subdial has a pivot with no ink under it. The
     * old code threw that number away and used the centroid, so the author could never
     * say so. The plane must grow to hold the pivot instead, and the ink must not move
     * relative to the arbour while it does. */
    const tall = mk('tall-1', 20, 100, 'png'); E.assetRestore([{ id: 'tall-1', name: 'tall.png', kind: 'png', dataUrl: tall }]);
    /* The length-normalisation fixtures carry real ink, so the measuring pass has
     * something to find: an upright bar with its arbour under the tip, an identical
     * bar lying east out of a left-hand hub, and the first bar again buried in
     * transparent padding. tall-1 above deliberately has no ALPHAS entry: it is the
     * no-ink control that must keep the old box fit. */
    const inkBar = (tag, w, h, x0, x1, y0, y1) => {
      const d = new Uint8ClampedArray(w * h * 4);
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) { const i = (y * w + x) * 4; d[i] = d[i + 1] = d[i + 2] = 200; d[i + 3] = 255; }
      const u = 'data:image/png;base64,' + Buffer.from('ink-' + tag).toString('base64'); SIZES[u] = [w, h]; ALPHAS[u] = d; return u;
    };
    E.assetRestore([
      { id: 'bar-up', name: 'barUp.png', kind: 'png', dataUrl: inkBar('up', 30, 240, 12, 18, 20, 219) },
      { id: 'bar-east', name: 'barEast.png', kind: 'png', dataUrl: inkBar('east', 480, 40, 20, 419, 16, 24) },
      { id: 'bar-pad', name: 'barPad.png', kind: 'png', dataUrl: inkBar('pad', 400, 400, 190, 210, 100, 300) },
    ]);
    setTimeout(() => {
      const inb = E.handSpriteAsset('tall-1', { maxW: 466, maxH: 466, pivotX: 10, pivotY: 95 });
      ok(inb && inb.padded === false && inb.c.height === 100, 'a pivot on the ink leaves the plane the size of the art');
      const offp = E.handSpriteAsset('tall-1', { maxW: 466, maxH: 466, pivotX: 10, pivotY: 140 });
      ok(offp && offp.padded === true && offp.snapped === false, 'a pivot beyond the ink is accepted, not discarded', JSON.stringify(offp && [offp.py, offp.snapped]));
      ok(offp && offp.py >= 2 && offp.py <= offp.c.height - 2 && offp.c.height > 100, 'the grown plane holds that pivot clear of every edge', JSON.stringify(offp && [offp.c.width, offp.c.height, offp.px, offp.py]));
      ok(offp && offp.px === 10, 'the pad is added only where the arbour is, so the ink itself never shifts');
      ok(E.handSpriteAsset('tall-1', { maxW: 466, maxH: 466, pivotX: null, pivotY: null }).snapped === true, 'the centroid fallback is reserved for a pivot that was never set');
      ok(E.handSpriteAsset('tall-1', { maxW: 466, maxH: 466, pivotX: 10 }).snapped === true, 'a lone pivot with no partner falls back rather than turning about half a point');
      const zz = E.handSpriteAsset('tall-1', { maxW: 466, maxH: 466, zoom: 2 });
      ok(zz && zz.c.height === 200 && zz.scale === 2, 'a hand zoom rescales the plane, so a small upload still reaches a long hand');
      /* ---- the facing of art that was not drawn pointing north ---------------------
       * Two probes 40 px from the arbour: straight up, and straight to the right. The
       * art is 20×100 with its arbour on the bottom edge, so 40 is past the 10 px
       * half-width and inside the 95 px reach — a probe answers only along whichever
       * axis the ink actually lies on, which is exactly the thing Facing sets, so this
       * pair fails if rot0 is parsed but never actually turns anything. */
      const HF = (rot0) => E.face({ design: E.canonDesign(legacy3({ print: 'none', numerals: 'none', comps: [], centre: { hour: 0, minute: 0, second: 1 }, hands: { 'centre-second': { art: 'tall-1', rot0: rot0, pivotX: 10, pivotY: 95 } } })), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
      const t0 = new Date(2026, 0, 1, 10, 9, 0);
      const hd0 = HF(0).hands.find((q) => q.id === 'centre-second');
      const hd90 = HF(90).hands.find((q) => q.id === 'centre-second');
      ok(hd0 && hd0.artRot === 0, 'art with no facing set turns with no correction');
      ok(hd90 && Math.abs(hd90.artRot - Math.PI / 2) < 1e-9, 'the facing rides the hand record in radians', String(hd90 && hd90.artRot));
      const tipX = (hd, s) => E.handHit(hd, hd.x + s, hd.y, t0), tipY = (hd, s) => E.handHit(hd, hd.x, hd.y - s, t0);
      ok(tipY(hd0, 40) && !tipX(hd0, 40), 'at facing 0 the art reads up out of the arbour, the way it was drawn', JSON.stringify([tipY(hd0, 40), tipX(hd0, 40)]));
      ok(!tipY(hd90, 40) && tipX(hd90, 40), 'at facing 90 the same art reads to the right: the correction really turns it', JSON.stringify([tipY(hd90, 40), tipX(hd90, 40)]));
      ok(E.handZeroDeg(hd0) === 0 && E.handZeroDeg(hd90) === 90, 'zeroRotationDeg ships the facing, so the device turns the sprite the same way', JSON.stringify([E.handZeroDeg(hd0), E.handZeroDeg(hd90)]));
      const cal = legacy3({ print: 'none', numerals: 'none', comps: [{ id: 'c1', type: 'subdial', host: 'dial', angle: 90, dist: 100, rot: 30, size: 60, scale: 'seconds', style: 'azure' }], centre: { hour: 0, minute: 0, second: 0 }, hands: { c1: { art: 'tall-1', rot0: 45, start: 30 } } });
      const hdSub = E.face({ design: E.canonDesign(JSON.parse(JSON.stringify(cal))), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 }).hands.find((q) => q.id === 'c1-hand');
      ok(hdSub && Math.abs(E.handZeroDeg(hdSub) - 75) < 0.01, 'a hand fitted to a tilted face ships that zero AND its own facing as one angle', String(hdSub && E.handZeroDeg(hdSub)));
      const noArt = E.canonDesign(legacy3({ hands: { 'centre-hour': { rot0: 90, pivotX: 4, pivotY: 4 } } }));
      ok(!noArt.hands, 'a facing and pivot on a hand with no art under them are stripped, not shipped as a no-op');
      /* ---- what a click lands on ---------------------------------------------------
       * The face answered for complications alone, so grabbing a hand or the dial read
       * as empty space and deselected whatever the author had picked. The complication
       * here is a SUBDIAL: its hit radius is geometric, while a window's is measured
       * from its text -- which a stub cannot measure, and an assertion built on it
       * would be about the stub rather than about the engine. */
      const PF = legacy3({ print: 'none', numerals: 'none', comps: [{ id: 'c1', type: 'subdial', host: 'dial', angle: 0, dist: 110, rot: 0, size: 60, scale: 'seconds', style: 'azure' }], centre: { hour: 1, minute: 1, second: 1 } });
      const fp = E.face({ design: E.canonDesign(JSON.parse(JSON.stringify(PF))), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
      const hdS = fp.hands.find((q) => q.id === 'centre-second');
      const sub = fp.lay.subs[0];
      const edge = fp.hands.reduce((m, q) => Math.max(m, Math.hypot(q.x, q.y)), 0);
      ok(fp.pick(465, 465, t0) === null, 'a corner beyond the dial and clear of every hand picks nothing, as it always did', JSON.stringify([edge, fp.pick(465, 465, t0)]));
      /* At 10:09:00 the hour hand reads 10, the minute 9 and the seconds 12, so the
       * lower-right diagonal is the one stretch of face with nothing drawn on it. */
      const bare = fp.pick(318, 318, t0);
      ok(bare && bare.kind === 'dial', 'a bare stretch of face picks the dial, which is what makes its art draggable at all', JSON.stringify(bare));
      const stack = fp.pickAll(sub.x, sub.y, t0);
      ok(stack.length > 1 && stack[0].kind === 'hand', 'the subdial hand lies over its own plate, so the stack names both with the hand on top', JSON.stringify(stack));
      ok(stack.some((q) => q.kind === 'comp' && q.id === 'c1'), 'and the plate under it is in that stack, which is what lets a second click reach it', JSON.stringify(stack));
      ok(fp.hit(sub.x, sub.y) === 'c1', 'F.hit is untouched, so every caller that wanted a complication still gets exactly one');
      const onHand = fp.pick(hdS.x, hdS.y - 8, t0);
      ok(onHand && onHand.kind === 'hand' && onHand.id === 'centre-second', 'a hand is clickable now, which is the whole basis for dragging one', JSON.stringify(onHand));
      /* ---- no case: nothing drawn at all, and the opening fits the drawn face --------
       * The device owns its own metal and the author's own image carries it, so the case
       * layer must be empty. It used to ship an opaque mask instead: a black circle that
       * sat at the rim at full width and marched inward as the opening shrank, painting
       * their printed case out. The opening is now the ring the guide paints -- and the
       * lens the DRAWN content is eased through (dynScale), never the author's art. */
      const NC = legacy3({ print: 'none', numerals: 'none', comps: [], centre: { hour: 1, minute: 1 } });
      const mkFace = (o) => E.face(Object.assign({ design: E.canonDesign(JSON.parse(JSON.stringify(NC))), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 }, o));
      ok(mkFace({ caseStyle: 'polished' }).inset === 1, 'a plain case leaves the content at full size');
      ok(Math.abs(mkFace({ caseStyle: 'tachy' }).inset - 193.5 / 221) < 1e-9, 'a bezel style keeps its own fixed opening, exactly as before');
      ok(mkFace({ caseStyle: 'none' }).inset === 1, 'no case at the default opening matches the old blank rim');
      const none1 = mkFace({ caseStyle: 'none', caseOpen: 160 });
      ok(none1.caseOpen === 160 && none1.inset === 1 && Math.abs(none1.dynK - 160 / 221) < 1e-9, 'a smaller authored opening changes the author\'s pixels NOT at all: it is the hardware\'s rim, quoted for the guide, and the handle that eases the drawn face to fit it', JSON.stringify([none1.caseOpen, none1.inset, none1.dynK]));
      ok(E.dynScale({ caseStyle: 'none', caseOpen: 90 }) === 90 / 221 && E.dynScale({ caseStyle: 'none', caseOpen: 233 }) === 1 && E.dynScale({ caseStyle: 'polished', caseOpen: 90 }) === 1,
        'dynScale is the opening\'s other half: under None the drawn content fits the ring, and only the authorable opening moves it', JSON.stringify([E.dynScale({ caseStyle: 'none', caseOpen: 90 }), E.dynScale({ caseStyle: 'none', caseOpen: 233 }), E.dynScale({ caseStyle: 'polished', caseOpen: 90 })]));
      const fLens = mkFace({ caseStyle: 'none', caseOpen: 160 });
      const bLens = E.movement({ design: { comps: [] }, finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, plate: 'classic' });
      const cLens = document.createElement('canvas'); cLens.width = cLens.height = 466; const cxL = cLens.getContext('2d');
      E.compose(cxL, bLens, {}, fLens, new Date(2026, 0, 1, 10, 9, 0), {});
      const nLens = cxL.geom.filter((g) => g.op === 'scale' && Math.abs(g.a[0] - 160 / 221) < 1e-9).length;
      ok(nLens >= 5, 'compose turns the plate, train, haze, complications, subdials, hands and glass through the opening scale -- and blends the dial and the backdrop art as baked', 'scaled layers=' + nLens);
      /* Canvas draws shadows in DEVICE space -- shadowOffsetX/Y and shadowBlur ignore the
       * CTM. The opening's lens must therefore pre-scale every hand cast by dynK itself,
       * or the projection peels off the shrinking hand and the hands read as lifted off
       * the dial. The two runs below take the identical code path compose uses; each
       * cast's recorded device-space offsets must be exactly the full-opening cast × dynK. */
      const castOf = (open) => {
        const f = mkFace({ caseStyle: 'none', caseOpen: open });
        const c = document.createElement('canvas'); c.width = c.height = 466; const x = c.getContext('2d');
        E.compose(x, null, null, f, new Date(2026, 0, 1, 10, 9, 0), { movement: 1, geartrain: 1, complications: 1, subdials: 1, dial: 1, glass: 1, outer: 1 });
        return x.draws.filter((d) => d.sh && d.sh.x > 1000).map((d) => [d.sh.x, d.sh.y, d.sh.b]);
      };
      const castFull = castOf(221.5), castFit = castOf(160), kFit = 160 / 221;
      ok(castFull.length >= 4 && castFit.length === castFull.length, 'every hand ships its two shadow passes at both openings', JSON.stringify([castFull.length, castFit.length]));
      ok(castFull.length === castFit.length && castFull.every((row, i) =>
        Math.abs(castFit[i][0] - row[0] * kFit) < 1e-6 && Math.abs(castFit[i][1] - row[1] * kFit) < 1e-6 && Math.abs(castFit[i][2] - row[2] * kFit) < 1e-6),
        'the projected hand shadows are pinned to the hands: offsets and blur at opening 160 are the full cast times dynK, not the unscaled device-space numbers',
        JSON.stringify([castFull[0], castFit[0]]));

      /* ---- D43 P5c: a hand is there or it is not ------------------------------------
       * The old per-hand eye (hands[id].on) is gone with the hands map: a hand is a part,
       * and Remove takes it off the dial. A stray `on` on a hand comp is noise canon drops,
       * and an `on: false` does not hide a hand some other way. */
      const NC3 = E.canonDesign(JSON.parse(JSON.stringify(NC)));
      const withOn = JSON.parse(JSON.stringify(NC3)); global.hand3(withOn, 'centre-hour').on = false;
      const cOn = E.canonDesign(withOn);
      ok(!('on' in global.hand3(cOn, 'centre-hour')), 'canon drops a stray on from a hand', JSON.stringify(global.hand3(cOn, 'centre-hour')));
      const fOn = E.face({ design: cOn, finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, caseStyle: 'polished' });
      ok(fOn.hands.some((h) => h.id === 'centre-hour') && fOn.hands.some((h) => h.id === 'centre-minute'), 'and the hand is drawn: there is no hidden hand, only a removed one', fOn.hands.map((h) => h.id).join(','));
      const gone = JSON.parse(JSON.stringify(NC3)); gone.comps = gone.comps.filter((c) => c.id !== 'centre-hour');
      const fGone = E.face({ design: E.canonDesign(gone), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, caseStyle: 'polished' });
      ok(!fGone.hands.some((h) => h.id === 'centre-hour') && !fGone.handSlots.some((x) => x.id === 'centre-hour'), 'a removed hand leaves no drawn hand and no slot');
      ok(E.faceScale({ caseStyle: 'none', caseOpen: 90 }) === 1 && E.faceScale({ caseStyle: 'tachy' }) === 193.5 / 221,
        'faceScale agrees: the authorable opening never shrinks the face, a bezel style always does', JSON.stringify([E.faceScale({ caseStyle: 'none', caseOpen: 90 }), E.faceScale({ caseStyle: 'tachy' })]));
      ok(mkFace({ caseStyle: 'polished', caseOpen: 120 }).inset === 1, 'and an opening typed in beside a style that cannot use it changes nothing at all');
      ok(mkFace({ caseStyle: 'none', caseOpen: 5 }).caseOpen === 90 && mkFace({ caseStyle: 'none', caseOpen: 9999 }).caseOpen === 233, 'a wild opening is clamped into the range the panel can show');
      ok(E.caseOpenR({ caseStyle: 'tachy', caseOpen: 100 }) === 193.5, 'a bezel style ignores the authored opening it cannot use');
      const noneG = E.caseLayer({ caseStyle: 'none', caseOpen: 160, outerTemp: 2200 }).getContext('2d').geom;
      ok(noneG.filter((o) => o.op === 'stroke').length === 0, 'the no-case layer strokes no rim, groove or specular line', 'strokes=' + noneG.filter((o) => o.op === 'stroke').length);
      const polG = E.caseLayer({ caseStyle: 'polished', caseOpen: 160, outerTemp: 2200 }).getContext('2d').geom.filter((o) => o.op === 'stroke').length;
      ok(polG > 0, 'the same probe on a real case finds its rim lines, so the check above is not vacuous', 'strokes=' + polG);
      ok(noneG.length === 0, 'the no-case layer draws NOTHING: no mask, no ring, no shade -- any pixel it painted would sit on top of the case in the author\'s own image, which is what "None" promises', JSON.stringify(noneG.slice(0, 3).map((o) => o.op)));
      ok(E.caseLayer({ caseStyle: 'polished', caseOpen: 160, outerTemp: 2200 }).getContext('2d').geom.length > 0, 'and a drawn case still paints its geometry, so the empty layer above is the option and not a broken probe');
      ok(E.artClipR({ caseStyle: 'none' }) === E.PANEL_R && E.artClipR({ caseStyle: 'polished' }) === 221 && E.artClipR({}) === 221,
        'the author\'s art is clipped to the panel under None, where their image carries the case, and to the dial circle under a drawn one, where the metal covers the rim',
        JSON.stringify([E.artClipR({ caseStyle: 'none' }), E.artClipR({ caseStyle: 'polished' }), E.artClipR({})]));
      /* ---- what actually shapes a seconds hand --------------------------------------
       * The hands pane put the hand-style dropdown on the seconds row as well, and it
       * changed nothing: that branch of handParts() reads `style` in exactly one place,
       * to decide whether the counterweight is hollow. So the row now offers the seconds
       * list. If a hand style ever starts shaping a seconds hand for real, the first
       * check fails and the row has to give the control back. */
      const sig = (f) => { const log = []; const g = { moveTo: (...a) => log.push('M' + a), lineTo: (...a) => log.push('L' + a), arc: (...a) => log.push('A' + a), closePath: () => log.push('Z'), quadraticCurveTo: (...a) => log.push('Q' + a), bezierCurveTo: (...a) => log.push('B' + a), rect: (...a) => log.push('R' + a) }; ['save', 'restore', 'beginPath', 'translate', 'scale', 'rotate', 'transform', 'clip', 'fill', 'stroke', 'setLineDash'].forEach((k) => { g[k] = () => { }; }); f(g); return log.join(';'); };
      const partsOf = (style, kind, sec) => { const p = E.handParts(style, kind, 200, 3, kind === 'second' ? 52 : 32, sec); return { body: p.Pp.map(sig).join('|'), holes: p.cut.map(sig).join('|'), span: Math.round(p.span * 100) }; };
      const base = partsOf('dauphine', 'second', 'classic');
      const off = Object.keys(E.HAND_STYLES).filter((s) => { const p = partsOf(s, 'second', 'classic'); return p.body !== base.body || p.holes !== base.holes || p.span !== base.span; });
      ok(off.length === 2 && off.every((s) => s === 'breguet' || s === 'spade'),
        'only two entries in the whole hand-style list reach a seconds sprite at all, so the style dropdown on that row chose nothing', JSON.stringify(off));
      ok(off.every((s) => partsOf(s, 'second', 'classic').body === base.body),
        'and even those two leave the seconds hand shaped identically: the style only punched the counterweight hole', JSON.stringify(off.map((s) => partsOf(s, 'second', 'classic').holes.length)));
      const holesClassic = partsOf('breguet', 'second', 'classic').holes, holesLolly = partsOf('breguet', 'second', 'lollipop').holes;
      ok(holesClassic !== holesLolly && partsOf('dauphine', 'second', 'lollipop').body !== base.body,
        'while the seconds list moves the ink a hand style never touched', JSON.stringify([holesClassic.split(';').length, holesLolly.split(';').length]));
      ok(partsOf('poire', 'hour', null).body !== partsOf('leaf', 'hour', null).body, 'the same probe on an hour hand finds the style does shape it, so the seconds checks above are not vacuous');
      /* ---- a round window -----------------------------------------------------------
       * The shape has to reach the hole, or the device ships a square disc inside a
       * round punch and the four corners sit over the dial. */
      const CW = legacy3({ print: 'none', numerals: 'none', centre: { hour: 1, minute: 1 }, comps: [{ id: 'w9', type: 'window', shows: 'custom', host: 'dial', angle: 0, dist: 120, size: 30, wshape: 'circle' }] });
      const fcw = E.face({ design: E.canonDesign(JSON.parse(JSON.stringify(CW))), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
      const hole9 = fcw.lay.comps.find((c) => c.id === 'w9').hole;
      ok(hole9.kind === 'circle' && isFinite(hole9.r) && hole9.r > 0, 'a window asked for round is laid out round', JSON.stringify(hole9));
      const dRound = E.canonDesign(JSON.parse(JSON.stringify(CW)));
      const dSquare = E.canonDesign(JSON.parse(JSON.stringify(Object.assign({}, CW, { comps: [{ id: 'w9', type: 'window', shows: 'custom', host: 'dial', angle: 0, dist: 120, size: 30 }] }))));
      ok(dRound.comps[0].wshape === 'circle' && !('wshape' in dSquare.comps[0]), 'round is authored; square is the identity and stays out of the Design ID');
      const dg = E.canonDesign({ comps: [{ id: 'x', type: 'subdial', wshape: 'circle' }] });
      ok(!('wshape' in dg.comps[0]), 'a shape on a complication that has no aperture is dropped');
      const frect = E.face({ design: dSquare, finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
      ok(frect.lay.comps.find((c) => c.id === 'w9').hole.kind === 'rect', 'an unmarked window stays square, as every design made before this keeps it');
      ok(fcw.lay.hits.some((h) => h.id === 'w9'), 'a round window is still clickable');
      /* ---- Length 100% is the hand's reach, not the upload's pixel count -----------
       * The complaint this answers: an uploaded hand's length used to follow its
       * source resolution. The sprite is now scaled -- up OR down -- until the
       * farthest ink along the reading axis lands at the reach of the drawn hand.
       * bar-up: ink rows 20..219 under the arbour at (15,220): length 200 source px. */
      const FIT = { maxW: 466, maxH: 466, pivotX: 15, pivotY: 220 };
      const f1 = E.handSpriteAsset('bar-up', Object.assign({ fitTo: 100 }, FIT));
      ok(!!f1 && Math.abs(f1.scale - 0.5) < 1e-6, 'art bigger than the reach is shrunk until its tip lands at it', f1 && f1.scale);
      const f2 = E.handSpriteAsset('bar-up', Object.assign({ fitTo: 400 }, FIT));
      ok(!!f2 && f2.scale > 1.99 && f2.scale < 2.01, 'art smaller than the reach enlarges to the same promise: 100% is the hand, never the image', f2 && f2.scale);
      const f3 = E.handSpriteAsset('bar-up', Object.assign({ fitTo: 100, zoom: 2 }, FIT));
      ok(!!f3 && Math.abs(f3.scale - 1) < 1e-6, 'and the author zoom still rides on top of the length fit', f3 && f3.scale);
      const e1 = E.handSpriteAsset('bar-east', { maxW: 960, maxH: 960, pivotX: 20, pivotY: 20, fitTo: 199.5, rot0: -90 });
      ok(!!e1 && Math.abs(e1.scale - 0.5) < 1e-6, 'art drawn east is measured along the axis the facing points at 12: its 399.5 px of ink draw at half scale', e1 && e1.scale);
      const e2 = E.handSpriteAsset('bar-east', { maxW: 960, maxH: 960, pivotX: 20, pivotY: 20, fitTo: 200, rot0: 0 });
      ok(!!e2 && e2.scale === 3000 / 480, 'with the ink lying across the reading axis the fit would ask for a giant, and the plane cap is what stops one', e2 && e2.scale);
      const p1 = E.handSpriteAsset('bar-pad', { maxW: 960, maxH: 960, pivotX: 200, pivotY: 310, fitTo: 168 });
      ok(!!p1 && Math.abs(p1.scale * 210 - 168) < 0.5, 'a hand buried in transparent padding reaches the same ring as the tight crop of the same bar', p1 && p1.scale);
      const fb = E.handSpriteAsset('tall-1', { maxW: 466, maxH: 466, pivotX: 10, pivotY: 95, fitTo: 200 });
      ok(!!fb && fb.scale === 1, 'an asset with no measurable ink keeps the old fit-to-box, unenlarged', fb && fb.scale);
      const MF = (lk) => E.face({ design: E.canonDesign(legacy3({ print: 'roman', numerals: 'none', comps: [], centre: { hour: 0, minute: 1 }, hands: { 'centre-minute': Object.assign({ art: 'bar-up', pivotX: 15, pivotY: 220 }, lk === 1 ? {} : { length: lk * Math.min(216, 205 * 0.96) }) } })), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 }).hands.find((q) => q.id === 'centre-minute');
      const m1 = MF(1), mh = MF(0.5), mReac = Math.min(216, 205 * 0.96);
      ok(!!m1 && !!m1.art && Math.abs(m1.sp.scale * 200 - mReac) < 0.5, 'at Length 100% an uploaded minute hand tips exactly where the drawn one would', m1 && m1.sp.scale.toFixed(4));
      ok(!!mh && !!m1 && Math.abs(mh.sp.scale - m1.sp.scale / 2) < 1e-9, 'and half the length halves that reach, whichever way the pixels came', mh && mh.sp.scale.toFixed(4));
      /* ---- the metal an aperture is framed in --------------------------------------
       * The ring used to be gilt by decree of the movement finish. The choice rides
       * to the cut as hole.fc; the default never enters the Design ID. */
      const GF = (o) => E.face({ design: E.canonDesign(legacy3({ print: 'none', numerals: 'none', centre: { hour: 1, minute: 1 }, comps: [Object.assign({ id: 'g1', type: 'window', shows: 'custom', host: 'dial', angle: 0, dist: 120, size: 30 }, o)] })), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 }).lay.dialHoles.find((h) => !h.hidden);
      ok(GF({ style: 'frame', frameColor: 'steel' }).fc === 'steel', 'a window struck in steel carries its metal down to the cut');
      ok(!GF({ style: 'frame' }).fc, 'with no choice the frame is the movement metal and nothing rides along');
      ok(!GF({ style: 'frame', frameColor: 'gilt' }).fc, 'naming Gilt is that same no-choice, and the field stays out of the Design ID');
      ok(!GF({ style: 'bevel', frameColor: 'steel' }).fc, 'a bevel strikes no frame, so the metal choice is dropped with it');
      ok(!('frameColor' in E.canonDesign(legacy3({ print: 'none', centre: { hour: 1 }, comps: [{ id: 'g1', type: 'moon', style: 'sphere', frameColor: 'steel' }] })).comps[0]), 'a moon carries no frame colour: the field vanishes on types that draw no ring');
      ok(!!(E.FRAME_COLORS && E.FRAME_COLORS.gilt && E.FRAME_COLORS.steel), 'the metal list ships with the engine');
      /* ---- art rotation, oval apertures, and the finish blended over the art -------
       * Three author decisions the pixels must obey: a backdrop may turn about its own
       * centre, a round window may stand taller than it is wide, and the dial's surface
       * finish may be pressed back over an opaque image in a chosen colour. Identities
       * (0°, off, equal Width/Height) serialise to nothing, so no Design ID in the
       * field moves until the author actually chooses. */
      const { FakeCanvas } = require('./headless-stub.js');
      const CAN = (o) => E.canonDesign(Object.assign(JSON.parse(JSON.stringify(base)), o));
      ok(!('bgRot' in CAN({ bgArt: 'x-1', bgRot: 0 })), 'a 0° backdrop rotation is the identity and stays out of the Design ID');
      const rotShip = CAN({ bgArt: 'x-1', bgRot: 37, sfArt: 'y-2', sfRot: 180 });
      ok(rotShip.bgRot === 37 && rotShip.sfRot === 180, 'a real rotation is authored and shipped on both art slots');
      ok(!('bgRot' in CAN({ bgRot: 37 })), 'a rotation with no art reference vanishes with the rest of its group');
      const bl = CAN({ bgArt: 'x-1', bgFinishBlend: 'multiply', bgFinishColor: '#223344' });
      ok(bl.bgFinishBlend === 'multiply' && bl.bgFinishColor === '#223344', 'the finish blend and its target colour ride with the art');
      ok(!('bgFinishBlend' in CAN({ bgArt: 'x-1', bgFinishBlend: 'off' })), 'off is the identity here too');
      ok(!('bgFinishBlend' in CAN({ bgArt: 'x-1', bgFinishBlend: 'xor' })), 'a mode the canvas cannot run is dropped, and the colour goes with it');
      ok(!('bgFinishColor' in CAN({ bgArt: 'x-1', bgFinishColor: '#223344' })), 'a target colour with no blend mode paints nothing and is deleted');
      ok(!('bgFinishBlend' in CAN({ bgFinishBlend: 'multiply', bgFinishColor: '#223344' })), 'a blend with no art reference vanishes with the art group');
      // the colour key rides with its blend, and its tolerance rides with the key
      const ky = CAN({ bgArt: 'x-1', bgFinishBlend: 'multiply', bgFinishKey: '#ff0044', bgFinishKeyTol: 18 });
      ok(ky.bgFinishKey === '#ff0044' && ky.bgFinishKeyTol === 18, 'the key colour and its tolerance ride with the art');
      ok(CAN({ bgArt: 'x-1', bgFinishBlend: 'multiply', bgFinishKeyTol: 18 }).bgFinishKeyTol === undefined, 'a tolerance with no key colour is deleted, being a decision about a key that does not exist');
      ok(!('bgFinishKey' in CAN({ bgArt: 'x-1', bgFinishKey: '#ff0044', bgFinishKeyTol: 18 })), 'a key with no blend mode gates nothing and goes');
      ok(!('bgFinishKey' in CAN({ bgArt: 'x-1', bgFinishBlend: 'multiply', bgFinishKey: 'none' })), 'None is the identity: no key reaches the Design ID');
      ok(!('bgFinishKey' in CAN({ bgArt: 'x-1', bgFinishBlend: 'multiply', bgFinishKey: 'red' })), 'a colour the engine cannot read is dropped rather than shipped');
      ok(CAN({ bgArt: 'x-1', bgFinishBlend: 'multiply', bgFinishKey: '#ff0044', bgFinishKeyTol: 0 }).bgFinishKeyTol === 0, 'tolerance 0 is an authored choice and survives');
      ok(CAN({ bgArt: 'x-1', bgFinishBlend: 'multiply', bgFinishKey: '#ff0044', bgFinishKeyTol: 300 }).bgFinishKeyTol === undefined, 'a tolerance outside the slider is not shipped');
      ok(!('bgFinishKey' in CAN({ bgFinishBlend: 'multiply', bgFinishKey: '#ff0044' })), 'a key with no art reference vanishes with the art group');
      const OW = (o) => E.face({ design: E.canonDesign(legacy3({ print: 'none', numerals: 'none', centre: { hour: 1, minute: 1 }, aging: 0, stains: 0, dust: 0, comps: [Object.assign({ id: 'w1', type: 'window', shows: 'custom', host: 'dial', angle: 0, dist: 120, size: 1 }, o)] })), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
      const oRound = OW({ wshape: 'circle' }).lay.dialHoles.find((h) => !h.hidden && h.kind === 'circle');
      // P5d.3d: a date window is a wheel now; the aperture rules stay with the rendered text window.
      // Round takes the square aperture's longer side as its diameter; Width and Height pull it apart
      const sq = OW({}).lay.dialHoles.find((h) => !h.hidden && h.kind === 'rect'), nr = (a, b) => Math.abs(a - b) < 1e-6;
      ok(oRound.ry == null && nr(oRound.r, Math.max(sq.w, sq.h) / 2), 'an untouched round window is the long-side circle it always was', oRound.r + ' vs ' + sq.w + 'x' + sq.h);
      const oOval = OW({ wshape: 'circle', ww: 2, wh: 1 });
      const oHole = oOval.lay.dialHoles.find((h) => !h.hidden && h.kind === 'circle');
      const sq2 = OW({ ww: 2, wh: 1 }).lay.dialHoles.find((h) => !h.hidden && h.kind === 'rect');
      ok(nr(oHole.r, sq2.w / 2) && nr(oHole.ry, sq2.h / 2), 'pulling Width away from Height turns the round aperture into a true ellipse', oHole.r + ',' + oHole.ry);
      ok(oOval.dial.getContext('2d').geom.some((g) => g.op === 'ellipse' && Math.abs(g.a[2] - oHole.r) < 1e-6 && Math.abs(g.a[3] - oHole.ry) < 1e-6), 'and the punch itself cuts the ellipse, not a circle that could only approximate it');
      const fo = (f) => { const x = new FakeCanvas().getContext('2d'); const drew = E.finishOver(x, f, 100); return { drew, mode: x.globalCompositeOperation, strokes: x.geom.filter((g) => g.op === 'stroke'), cells: x.geom.filter((g) => g.op === 'fillRect'), fills: x.geom.filter((g) => g.op === 'fill'), turns: x.geom.filter((g) => g.op === 'rotate'), }; };
      const fGu = fo({ style: 'guilloche', blend: 'multiply', color: '#223344' });
      ok(fGu.drew === true && fGu.strokes.length > 100 && fGu.mode === 'multiply', 'the sunburst texture is pressed over the art under multiply', fGu.strokes.length);
      ok(fGu.strokes.some((g) => /^rgba\(34,51,68,/.test(String(g.a[0]))), 'the pressed-in lines carry the author’s target colour, not the dial’s own ink');
      const fSc = fo({ style: 'guilloche', blend: 'screen', color: '#223344' });
      ok(fSc.drew === true && fSc.mode === 'screen' && fSc.strokes.length > 0, 'screen brushes the raised strokes on instead');
      ok(fo({ style: 'matte', blend: 'screen', color: '#fffaf0' }).drew === true, 'the grained finish blends too');
      ok(fo({ style: 'guilloche', blend: 'overlay', color: '#223344' }).mode === 'overlay', 'overlay runs the whole texture through one composite');
      ok(fo({ style: 'enamel', blend: 'multiply', color: '#223344' }).drew === false, 'enamel has no texture to press through');
      // the two carbon finishes build their look from greyscale, so the value field is the mask
      const fCb = fo({ style: 'carbon', blend: 'multiply', color: '#223344' });
      ok(fCb.drew === true && fCb.mode === 'multiply' && fCb.cells.length > 100, 'the woven carbon fibre is pressed over the art as a cell field', fCb.cells.length);
      const fCs = fo({ style: 'carbon', blend: 'screen', color: '#223344' });
      ok(fCs.drew === true && fCs.mode === 'screen' && fCs.cells.length > 100, 'screen brushes the lit bundles on instead');
      ok(Math.abs(fCb.cells.length - fCs.cells.length) <= 4, 'the two passes split the same checker, one the sunken cells and one the lit', fCb.cells.length + '/' + fCs.cells.length);
      const fCw = fo({ style: 'carbon', blend: 'overlay', color: '#223344', weave: { ang: 30, sc: 1 } });
      ok(fCw.mode === 'overlay' && fCw.turns.some((t) => Math.abs(t.a[0] - 30 * Math.PI / 180) < 1e-9), 'the weave angle turns the blended relief with it, exactly as the finish itself does');
      const fFb = fo({ style: 'forged', blend: 'multiply', color: '#223344' });
      ok(fFb.drew === true && fFb.fills.length > 200, 'forged carbon blends too: its flakes are the mask', fFb.fills.length);
      ok(fFb.fills.some((g) => /^rgba\(34,51,68,/.test(String(g.a[0]))), 'and each flake carries the author’s colour, not carbon’s own grey');
      const fFo = fo({ style: 'forged', blend: 'overlay', color: '#223344' });
      ok(fFo.fills.length > fFb.fills.length, 'overlay runs both the lit and the shadowed flakes, where multiply takes only the shadowed half', fFo.fills.length + ' vs ' + fFb.fills.length);
      ok(fo({ style: 'carbon', blend: 'off' }).drew === false && fo({ style: 'forged', blend: 'off' }).drew === false, 'off paints nothing on either carbon');
      ok(fo({ style: 'guilloche', blend: 'off' }).drew === false, 'off paints nothing at all');
      /* The colour key. A stub cannot composite, so what it CAN prove is the decision:
       * the mask is built as data (the alpha the texels get), the texture is laid on a
       * throwaway layer instead of the art, and the layer reaches the destination as one
       * blended composite. Art fixture: half the flake is the key red, half a green no
       * key colour comes near, over a clip of 100. */
      const NK = 200, art = new Uint8ClampedArray(NK * NK * 4);
      for (let y = 0; y < NK; y++) for (let q = 0; q < NK; q++) {
        const i = (y * NK + q) * 4; art[i + 3] = 255;
        if (q < NK / 2) { art[i] = 255; art[i + 1] = 0; art[i + 2] = 68; } else { art[i] = 0; art[i + 1] = 180; art[i + 2] = 68; }
      }
      const y0 = 100;
      const fkey = (f, data) => {
        const c0 = new FakeCanvas(), x = c0.getContext('2d'); c0._alpha = data || art;
        const b4 = CANVASES.length, drew = E.finishOver(x, f, 100), made = CANVASES.slice(b4);
        const lay = made[made.length - 1], msk = made[made.length - 2];
        return { drew, mode: x.globalCompositeOperation, dstDraws: x.draws.length, dstGeom: x.geom.length,
          layer: (lay && lay._ctx && lay._ctx.geom) || [], mask: (msk && msk._ctx && msk._ctx.canvas._alpha) || null };
      };
      const kOn = { style: 'forged', blend: 'multiply', color: '#223344', keyColor: '#ff0044', keyTol: 24 };
      const fk = fkey(kOn);
      ok(fk.drew === true && fk.dstDraws === 1, 'a keyed pass lays its texture on a layer and composites it onto the art in one blend', fk.dstDraws);
      ok(fk.dstGeom <= 2, 'and the destination receives no loose geometry of its own', fk.dstGeom);
      ok(fk.mode === 'multiply' && fk.layer.filter((g) => g.op === 'fill').length > 200, 'the flake field is still all there, on the layer', fk.layer.length);
      ok(fk.mask && fk.mask[(y0 * NK + 40) * 4 + 3] === 255 && fk.mask[(y0 * NK + 160) * 4 + 3] === 0, 'the mask keeps the keyed half and erases the other half', fk.mask && [fk.mask[(y0 * NK + 40) * 4 + 3], fk.mask[(y0 * NK + 160) * 4 + 3]]);
      ok(fkey(Object.assign({}, kOn, { keyTol: 255 })).layer.filter((g) => g.op === 'fill').length === fo({ style: 'forged', blend: 'multiply', color: '#223344' }).fills.length, 'a tolerance wide enough to take the whole picture lays exactly the field the unkeyed blend lays');
      const kZero = fkey(Object.assign({}, kOn, { keyTol: 0 }), (() => { const z = new Uint8ClampedArray(NK * NK * 4); for (let i = 3; i < z.length; i += 4) z[i] = 255; for (let y = 0; y < NK; y++) for (let q = 0; q < NK; q++) { const i = (y * NK + q) * 4; z[i] = 254; z[i + 1] = 0; z[i + 2] = 68; } return z; })());
      ok(kZero.mask && kZero.mask.every((v, i) => i % 4 !== 3 || v === 0), 'tolerance 0 refuses a picture one level off the key, which is the whole point of the slider');
      const kClear = fkey({ style: 'forged', blend: 'multiply', color: '#223344', keyColor: '#000000', keyTol: 255 }, (() => { const z = new Uint8ClampedArray(NK * NK * 4); return z; })());
      ok(kClear.mask && kClear.mask.every((v, i) => i % 4 !== 3 || v === 0), 'clear art matches no key, so nothing is blended onto a hole in the picture');
      ok(fkey(Object.assign({}, kOn, { style: 'enamel' })).drew === false, 'enamel still declines, keyed or not');
      ok(fkey(Object.assign({}, kOn, { style: 'carbon', keyColor: 'nope' })).mask === null, 'a key that is not a colour leaves the plain whole-image blend in charge');
      // the rotation reaches the pixels: drawAsset turns the picture about its centre
      const Rf = (rot) => E.face({ design: E.canonDesign(legacy3({ print: 'none', numerals: 'none', centre: { hour: 1, minute: 1 }, comps: [], sfArt: 'alpha-1', sfRot: rot })), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, caseStyle: 'none' });
      ok(Rf(45).dial.getContext('2d').geom.some((g) => g.op === 'rotate' && Math.abs(g.a[0] - 45 * Math.PI / 180) < 1e-9), 'a 45° dial-surface art really turns on the glass');
      ok(!Rf(0).dial.getContext('2d').geom.some((g) => g.op === 'rotate' && Math.abs(g.a[0] - 0) < 1e-9 && g.a.length === 1), 'an unrotated art is drawn exactly as it was before the slider existed');
      // ---- the two shadow gates: the MOVING twin versus the STATIC plate relief ----
      {
        const { FakeCanvas } = require('./headless-stub.js');
        const shFace = (o) => E.face(Object.assign({ design: E.canonDesign(legacy3({ print: 'roman',
          comps: [{ id: 'c1', type: 'subdial', angle: 30, dist: 100, size: 60, scale: 'seconds', style: 'enamel', height: 0.8 }],
          centre: { hour: 1, minute: 1, second: 1 } })),
          finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 }, o));
        const shOn = shFace({}), shOff = shFace({ shMove: 0 }), shFlat = shFace({ shOp: 0 });
        eq([shOn.shadow.mv, shOff.shadow.mv, shFlat.shadow.mv], [1, 0, 1], 'shMove is on unless the author says otherwise, and the static gate ignores it');
        const twinA = (f) => f.handShadow(f.hands[0]).alpha;
        ok(twinA(shOn) > 0.01 && twinA(shOff) === 0 && twinA(shFlat) === 0,
          'every bake gate reads the twin alpha, which either gate can zero', [twinA(shOn), twinA(shOff), twinA(shFlat)].join('/'));
        const tape = (f) => { const x = new FakeCanvas().getContext('2d'); f.drawHands(x, new Date(2024, 0, 1, 10, 8, 30)); return x.draws.filter((g) => g.sh).length; };
        const tOn = tape(shOn), tOff = tape(shOff);
        ok(tOn >= 2 && tOff === 0, 'Cast shadows off takes the twin passes off the tape entirely, ink included', tOn + ' -> ' + tOff);
        const gOf = (f) => { const g = f.subLayers[0].canvas.getContext('2d').geom; return g.length + ':' + g.map((e) => e.op).join(''); };
        ok(gOf(shOn) === gOf(shOff) && gOf(shOn).indexOf('fill') > 0,
          'a raised subdial keeps its baked drop exactly as it was, drawn for drawn, when the twins go off');
        /* ---- the hub cap ships, on the crystal -----------------------------
         * Station's red seconds disc was plainly visible in the preview and absent on
         * the glass on 30 Oct. It was drawn at the tail of drawHands, after the sprite
         * blit, and the export ships that sprite alone (hands/NN_id.png is h.sp.c), so
         * the cap was the one piece of a dial the preview painted and the wire never
         * carried: the nearest red texel of the shipped seconds plate sat 10 px off the
         * arbour. The cap now rides F.glass, the layer clock_view.c composites above
         * every hand, so both the preview and every bake read the same pixels. The
         * stub cannot show colour, so the check is placement: which canvas the disc's
         * arc lands in, and that only the top pointer of an arbour is crowned. */
        const capFace = E.face({ design: E.canonDesign(legacy3({ print: 'station', numerals: 'all', color: 'white', secStyle: 'station', handShade: 'flat', comps: [], centre: { hour: 1, minute: 1, second: 1 }, hands: { 'centre-second': { finish: 'red' } } })), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, hands: 'station', handFinish: 'black' });
        const capped = capFace.hands.filter((h) => h.cap > 0);
        ok(capped.length === 1 && capped[0].id === 'centre-second',
          'one crown per arbour, on the top pointer — here the seconds hand',
          capFace.hands.map((h) => h.id + ':' + h.cap).join(' '));
        const capR = capped[0].cap, cx = capped[0].x, cy = capped[0].y;
        const glassArcs = (f) => (f.glass.getContext('2d').geom || []).filter((e) => e.op === 'arc'
          && Math.abs(e.a[0] - cx) < 0.5 && Math.abs(e.a[1] - cy) < 0.5 && Math.abs(e.a[2] - capR) < 0.01);
        ok(glassArcs(capFace).length === 1,
          'the cap is painted into the crystal layer, where every bake path reads it',
          'arcs at the arbour with the cap radius: ' + glassArcs(capFace).length);
        const handTape = new FakeCanvas().getContext('2d');
        capFace.drawHands(handTape, new Date(2024, 0, 1, 10, 8, 30));
        ok(!(handTape.geom || []).some((e) => e.op === 'arc' && Math.abs(e.a[2] - capR) < 0.01),
          'and drawHands leaves it alone, so the preview shows one disc and not two',
          'arcs on the hands tape: ' + (handTape.geom || []).filter((e) => e.op === 'arc').length);
        /* A sub-dial is its own arbour, so buildHands crowns it too. The crystal carries
         * ONE cap: the crown of the whole dial. Bake a sub-dial hub into the glass and it
         * floats above the main hands that sweep across that sub-dial, inverting the depth
         * the preview shows — the plane is the top of the stack by construction. So a lower
         * arbour's hub is baked into its OWN hand plate, which is the seat the wire ships
         * (hands/NN_id.png IS sp.c) and which the rows above it still paint over. */
        const subFace = E.face({ design: E.canonDesign(legacy3({ print: 'roman', numerals: 'all', color: 'white',
          centre: { hour: 1, minute: 1, second: 0 }, comps: [
            { id: 'c2', type: 'subdial', host: 'dial', angle: 135, dist: 80.6, rot: 0, size: 78.5, style: 'enamel', scale: 'seconds', open: 0 }] })),
          finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, hands: 'breguet', handFinish: 'blued' });
        const subCapped = subFace.hands.filter((h) => h.cap > 0);
        const subCrown = subFace.hands[subFace.hands.length - 1];
        const subSub = subCapped.filter((h) => h !== subCrown);
        ok(subCapped.length === 2 && subSub.length === 1 && subSub[0].id === 'c2-hand' && subCrown.id === 'centre-minute',
          'a subdial dials crowned arbour: the sub-dial keeps its own, and the crown is the top row',
          subFace.hands.map((h) => h.id + ':' + h.cap).join(' '));
        const capArcs = (f, h) => (f.glass.getContext('2d').geom || []).filter((e) => e.op === 'arc'
          && Math.abs(e.a[0] - h.x) < 0.5 && Math.abs(e.a[1] - h.y) < 0.5 && Math.abs(e.a[2] - h.cap) < 0.01);
        ok(capArcs(subFace, subCrown).length === 1,
          'only the crown rides the crystal: its arc sits on the crown arbour',
          'crown arcs on the glass: ' + capArcs(subFace, subCrown).length);
        ok(capArcs(subFace, subSub[0]).length === 0,
          'a subdial hub must not float above the main hands that cross it',
          'subdial arcs on the glass: ' + capArcs(subFace, subSub[0]).length);
        /* The hub is in the plate the export ships, on the texel the device turns about —
         * pivot_x/pivot_y are i16, so a disc off that texel would trace a circle as it swept. */
        const plateArcs = (h) => (h.sp.c.getContext('2d').geom || []).filter((e) => e.op === 'arc'
          && e.a[0] === Math.round(h.sp.px) && e.a[1] === Math.round(h.sp.py) && Math.abs(e.a[2] - h.cap) < 0.01);
        ok(plateArcs(subSub[0]).length === 1 && subSub[0].capSprite > 0,
          'the subdial hub is baked into its own hand plate, so the wire carries it too',
          'arcs on the c2 plate at the integral pivot: ' + plateArcs(subSub[0]).length + ' r=' + subSub[0].capSprite);
        ok(plateArcs(subCrown).length === 0,
          'the crown is baked on the crystal and NOT in its plate, so one disc and not two',
          'arcs on the crown plate: ' + plateArcs(subCrown).length);
        const subTape = new FakeCanvas().getContext('2d');
        subFace.drawHands(subTape, new Date(2024, 0, 1, 10, 8, 30));
        ok(!(subTape.geom || []).some((e) => e.op === 'arc' && Math.abs(e.a[0] - subSub[0].x) < 0.5
          && Math.abs(e.a[1] - subSub[0].y) < 0.5),
          'and no cap is trailed at the seat any more — every hub has a plane that ships',
          'arcs on the hands tape: ' + JSON.stringify((subTape.geom || []).filter((e) => e.op === 'arc').map((e) => [Math.round(e.a[0]), Math.round(e.a[1]), +e.a[2].toFixed(1)])));
      }
      // owner, 2026-11-21: a drawn hand's own colour and outline (Orb Studio's hands)
      {
        const hands = (extra) => [Object.assign({ id: 'h1', type: 'hand', host: 'dial', shows: 'hour' }, extra), { id: 'h2', type: 'hand', host: 'dial', shows: 'minute' }];
        const cd = (extra) => E.canonDesign({ comps: hands(extra) });
        const kept = cd({ color: '#8AA41C', outline: { width: 4.56, color: '#112233' } }).comps[0];
        ok(kept.color === '#8AA41C' && kept.outline.width === 4.6 && kept.outline.color === '#112233', 'a hand keeps its own colour and outline', JSON.stringify(kept));
        const bad = cd({ color: 'green', outline: { width: 0, color: '#112233' } }).comps[0];
        ok(!('color' in bad) && !('outline' in bad), 'a colour that is no hex and an outline of no width are no fields', JSON.stringify(bad));
        ok(cd({ outline: { width: 3, color: 'red' } }).comps[0].outline.color === '#000000' && cd({ outline: { width: 99 } }).comps[0].outline.width === 12 && cd({ color: 'none' }).comps[0].color === 'none',
          'an outline colour defaults to black, its width stops at 12 px, and None (hollow) is a colour');
        const fc = (extra) => E.face({ design: cd(extra), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
        const sp = (f) => f.hands.find((h) => h.id === 'h1').sp, plain = sp(fc({})), ringed = sp(fc({ outline: { width: 4, color: '#8aa41c' } }));
        const outer = sp(fc({ outline: { width: 4, color: '#8aa41c', at: 'out' } }));
        ok(ringed.c.width === plain.c.width + 4 && ringed.c.height === plain.c.height + 4 && ringed.px === plain.px + 2 && ringed.py === plain.py + 2,
          'a centred outline (the default, as Orb Studio draws its edge) grows the plane by half its width on every side, the pivot with it', [plain.c.width, plain.c.height, ringed.c.width, ringed.c.height].join(','));
        ok(outer.c.width === plain.c.width + 8 && outer.py === plain.py + 4 && cd({ outline: { width: 4, at: 'out' } }).comps[0].outline.at === 'out' && !('at' in cd({ outline: { width: 4, at: 'mid' } }).comps[0].outline),
          'an outside outline grows it by its whole width, and only "out" is a field', [outer.c.width, outer.c.height].join(','));
        const shF = (c) => E.face({ design: cd({}), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1, shColor: c });
        ok(shF('#802040').handShadow(shF().hands[0]).color === 'rgb(128,32,64)' && shF().handShadow(shF().hands[0]).color === 'rgb(0,0,0)' && shF('red').handShadow(shF().hands[0]).color === 'rgb(0,0,0)',
          'the dial\u2019s shadow colour reaches every hand\u2019s shadow, black unset or unreadable');
        const coloured = fc({ color: '#8aa41c' }), named = fc({ finish: 'blued' });
        ok(sp(coloured).c.width === plain.c.width && coloured.hands.find((h) => h.id === 'h1').fin.m === '#8aa41c' && named.hands.find((h) => h.id === 'h1').fin.m !== '#8aa41c',
          'a colour is the hand\u2019s body and leaves its plane as it was');
        // the hand generator (docs/specs/hand-gen-design.md): its numbers kept as numbers, its sprite sized by them
        const g1 = cd({ style: 'gen', gen: { tipW: '3.04', tail: 40, tailW: -2, straight: 'yes', round: 0.333, hollow: 2, weight: { shape: 'star', r: 9, at: -40 }, junk: 1 } }).comps[0];
        ok(JSON.stringify(g1.gen) === JSON.stringify({ tipW: 3, tail: 40, round: 0.33, hollow: 0.9, weight: { shape: 'round', r: 9, at: -40 } }),
          'a generated hand keeps its numbers to a tenth, drops what says nothing, caps the hollow at 0.9 and takes an unknown weight as round', JSON.stringify(g1.gen));
        ok(!('gen' in cd({ style: 'baton', gen: { tail: 40 } }).comps[0]), 'a hand of a drawn style carries no gen');
        const gsp = (gen, extra) => sp(fc(Object.assign({ style: 'gen', length: 120, width: 8, gen }, extra || {})));
        const g0 = gsp({}), gLong = gsp({ tail: 60 }), gNone = gsp({ tail: 0 }), gW = gsp({ tail: 0, weight: { r: 10, at: 150 } });
        ok(g0.c && g0.c.height > 0 && gLong.c.height - g0.c.height >= 60 - 0.16 * 120 - 1 && gNone.c.height < g0.c.height,
          'Generated with no numbers is a hand, and its tail sets how far the plane runs past the pivot', [g0.c.height, gLong.c.height, gNone.c.height].join(','));
        // clock text (clock-text §4-5): a format compiles to the program the orb runs, and runs to
        // what the editor's own formatter writes, for every day of a year and every case
        {
          const fmts = ['ddd DD MMM', 'DD', 'dddd D MMMM YYYY', '[Day] DDD - Do', '%a %d %b', '%-d/%-m/%y', '%j W WW Q E d', 'MMM.YY', 'dd D'], bad = [];
          ['upper', 'lower', 'asis'].forEach((cs) => fmts.forEach((fm) => { for (let t = new Date(2026, 0, 1); t.getFullYear() === 2026; t.setDate(t.getDate() + 3)) { const a = E.dt.run(E.dt.compile(fm, cs), t, cs), b = E.fmtDate(fm, t, cs); if (a !== b && bad.length < 4) bad.push(fm + ' ' + cs + ' ' + t.toDateString() + ': ' + a + ' / ' + b); } }));
          ok(!bad.length, 'a compiled format writes what fmtDate writes, every case, a year of days', bad.join(' | '));
          ok(E.dt.run(E.dt.compile('DD \u00b7 MMM', 'upper'), new Date(2026, 0, 2), 'upper') === '02 ? JAN', 'a letter outside the orb\u2019s alphabet is written as ?, on the stage as on the orb');
          const tm = new Date(2026, 10, 22, 7, 5, 9);
          ok(E.dt.run(E.dt.compile('%H:%M:%S %I%p %-I', 'upper'), tm, 'upper') === '07:05:09 07AM 7' && E.fmtDate('%H:%M:%S', tm) === '07:05:09', 'and the time: hours, minutes, seconds, AM/PM', E.dt.run(E.dt.compile('%H:%M:%S %I%p %-I', 'upper'), tm, 'upper'));
          const pl = (fm) => E.dt.plan({ icon: 'datetext', fmt: fm });
          ok(pl('ddd DD MMM').mode === 'fixed' && pl('DD').parts.length === 2 && pl('%H:%M:%S').mode === 'glyph' && pl('%H:%M:%S').secs && pl('dddd D MMMM YYYY').mode === 'glyph',
            'weekday, day and month names and numbers are fixed sets (a day as tens and units); the time, a year are glyph labels');
          const gk = E.canonDesign({ comps: [{ id: 'g1', type: 'flare', host: 'dial', icon: 'datetext', fmt: 'DD', glow: { color: '#FFEEAA', blur: 30, opacity: 0.8 } }, { id: 'g2', type: 'flare', host: 'dial', icon: 'text', glow: { color: '#ffffff' } }] }).comps;
          ok(JSON.stringify(gk[0].glow) === JSON.stringify({ color: '#FFEEAA', blur: 8 }) && !('glow' in gk[1]), 'a date word\u2019s glow keeps its colour, its blur to 8 px, its strength unless the default; other words carry none', JSON.stringify(gk[0].glow));
          const f0 = E.dt.glyphFont({ icon: 'datetext', fmt: '%H', size: 9 }), f1 = E.dt.glyphFont({ icon: 'datetext', fmt: '%H', size: 9, glow: { color: '#ffffff', blur: 3 } }, '#88ff88');
          ok(f0.bpp === 1 && !f0.halo && f1.bpp === 3 && f1.halo === 6 && f1.w === f0.w + 12 && f1.h === f0.h + 12, 'a glowing font is colour cells with a halo (blur 3: 6 px) round the plain cell', [f0.w, f0.h, f1.w, f1.h, f1.halo].join(','));
          // bench prototype 1: the time as digit images (timeDigits): %H:%M is four cells of 3, 10, 6 and 10
          const td = E.dt.plan({ icon: 'datetext', fmt: '%H:%M', timeDigits: true }), tdI = E.dt.plan({ icon: 'datetext', fmt: '%I', timeDigits: true });
          const tdn = td.mode === 'fixed' ? td.parts.filter((p) => p.cell).map((p) => p.cell.texts.length).join(',') : td.mode;
          const at0 = new Date(2026, 0, 1, 0, 7, 0), i0 = tdI.parts.map((p) => E.dt.cellValue(p.cell, at0)).join('');
          ok(tdn === '3,10,6,10' && pl('%H:%M').mode === 'glyph' && i0 === '12' && td.parts.filter((p) => p.cell).length === 4 && pl('%H:%M').secs === false,
            'with timeDigits the time is four digit-image cells (%H:%M: 3+10+6+10), without it a glyph label; 12-hour midnight reads 12', tdn + ' ' + i0);
          // Z1-F1's round trip: the flag the panel's row writes survives the serializer and the parse
          // byte for byte, the bench design made through that row holds it, and a line round the
          // dial still draws glyphs whatever the flag says (the panel's row is not offered there).
          {
            const fs = require('fs'), pth = require('path');
            const doc = JSON.parse(fs.readFileSync(pth.join(__dirname, 'bench', 'proto-digits-control.orbdesign'), 'utf8'));
            const comp = (extra) => Object.assign({ id: 'z1', type: 'flare', host: 'dial', angle: 180, dist: 80, size: 16, icon: 'datetext', fmt: '%H:%M', color: '#ffffff' }, extra || {});
            const ser = (c) => E.canonDesign({ comps: [c] }), one = ser(comp({ timeDigits: true }));
            const round = ser(JSON.parse(JSON.stringify(one.comps[0])));
            const tds = (d) => { const P = E.dt.plan(Object.assign({}, d.comps[0])); return P.mode === 'fixed' ? P.parts.filter((p) => p.cell).map((p) => p.cell.texts.length).join(',') : P.mode; };
            ok(JSON.stringify(round) === JSON.stringify(one) && round.comps[0].timeDigits === true,
              'a design that asked for the time as digits serializes, parses and serializes again as the same bytes, with its flag', JSON.stringify(round.comps[0]));
            ok(tds(one) === '3,10,6,10' && tds(ser(comp({}))) === 'glyph',
              'and the plan the round-tripped design answers with is the cell set the engine holds', tds(one));
            ok(!('timeDigits' in ser(Object.assign(comp({ timeDigits: true }), { icon: 'text' })).comps[0])
              && E.dt.plan({ icon: 'datetext', fmt: '%A %-d %B', arc: true, timeDigits: true }).mode === 'glyph',
              'the field stays a date-word one: a text flare loses it in the normalizer, and an arc line of names is a glyph label whatever the flag says');
            const z = (doc.design.comps || []).find((c) => c.icon === 'datetext');
            ok(!!z && z.fmt === '%H:%M' && z.timeDigits === true && tds(ser(JSON.parse(JSON.stringify(z)))) === '3,10,6,10',
              'bench/proto-digits-control.orbdesign — written through the panel\u2019s row — carries the format and the flag the suite pins', z && [z.fmt, z.timeDigits].join(' '));
          }
          // bench prototypes 2 and 3: CRT lines and photo glare in the glass, kept to their ranges
          const cg = E.canonDesign({ comps: [], crt: { strength: 2, spacing: 1, weight: 9 }, glare: { art: 'p1', mode: 'odd', opacity: 0.333 } }), cn = E.canonDesign({ comps: [], crt: 'x', glare: { mode: 'light' } });
          ok(JSON.stringify(cg.crt) === JSON.stringify({ strength: 1, spacing: 2, weight: 3 }) && JSON.stringify(cg.glare) === JSON.stringify({ art: 'p1', mode: 'light', opacity: 0.33 }) && !('crt' in cn) && !('glare' in cn),
            'CRT lines keep strength 0-1, spacing 2-8 px, weight 0.5-3 px; glare keeps its picture, light or as-is, and its strength; nonsense is no field', JSON.stringify([cg.crt, cg.glare]));
          const fcg = E.face({ design: E.canonDesign({ comps: [], glare: { art: 'not-here', mode: 'light' } }), finish: 'brass', train: 'classic', frames: 16, tick: 'sweep', beats: 1 });
          ok(fcg.artLost.some((l) => l.slot === 'glare' && l.id === 'not-here'), 'a glare photo that is not loaded is a lost picture the bake refuses by name');
          const dd = pl('DD').parts.map((p) => p.cell.texts.length).join(','), cv0 = E.dt.cellValue(pl('DD').parts[0].cell, new Date(2026, 0, 27)), cv1 = E.dt.cellValue(pl('DD').parts[1].cell, new Date(2026, 0, 27));
          ok(dd === '4,10' && cv0 === 2 && cv1 === 7, 'the day is 4 tens and 10 units images, not 31 (the 27th: tens 2, units 7)', dd + ' ' + cv0 + cv1);
        }
        // words on a band (clock-text §3): corners and alignment kept when they say something, a curved
        // line keeps its band
        const fl = (c) => E.canonDesign({ comps: [Object.assign({ id: 'f1', type: 'flare', host: 'dial', icon: 'text', text: 'X' }, c)] }).comps[0];
        const b1 = fl({ bg: '#102030', bgR: 55.55, align: 'start' }), b2 = fl({ icon: 'arctext', bg: '#102030', bgR: 4, bgShape: 'pill', align: 'end' }), b3 = fl({ bgR: 4, align: 'centre' });
        ok(b1.bgR === 40 && b1.align === 'start' && b2.bg === '#102030' && b2.bgR === 4 && !('bgShape' in b2) && !('align' in b2) && !('bgR' in b3) && !('align' in b3),
          'a band keeps its corners (to 40 px) and a straight line its alignment; a curved line keeps its band, not a plate shape', JSON.stringify([b1, b2, b3]));
        // hollow h cuts out the blade at (1 - h) of its width: 0.4 on a 10 px hand leaves a 6 px cut-out
        const pts = (path) => { const P = []; const x = { moveTo: (a, b) => P.push([a, b]), lineTo: (a, b) => P.push([a, b]), ellipse() {}, closePath() {} }; path(x); return P; };
        const gp = E.genParts({ hollow: 0.4, tail: 30 }, 120, 10), cutAtPivot = Math.max(...pts(gp.cut[0]).filter((q) => Math.abs(q[1]) < 1e-9).map((q) => Math.abs(q[0])));
        ok(gp.cut.length === 1 && Math.abs(cutAtPivot - 3) < 1e-9, 'a hollow of 0.4 cuts out 60% of the blade\u2019s width (Orb Studio\u2019s meaning)', 'cut half-width at the pivot ' + cutAtPivot);
        // clock-yes 20 (Y2): a glow behind the print. The canon keeps it clamped; the engine
        // lays the print from a layer -- soft copy first, plain over it -- under a clip to the
        // disc of the face it stands on.
        const hg = (gl) => E.canonDesign({ comps: [{ id: 'h1', type: 'hand', host: 'dial', shows: 'hour', scale: Object.assign({ style: 'roman' }, gl === undefined ? {} : { glow: gl }) }] }).comps[0].scale;
        ok(JSON.stringify(hg({ color: '#7fd4ff', blur: 30, opacity: 0.8 }).glow) === JSON.stringify({ color: '#7fd4ff', blur: 8 })
          && JSON.stringify(hg({ color: '#7fd4ff' }).glow) === JSON.stringify({ color: '#7fd4ff' })
          && hg({ color: 'red', blur: 3 }).glow === undefined
          && JSON.stringify(hg({ color: '#7fd4ff', blur: 0.2, opacity: 0.01 }).glow) === JSON.stringify({ color: '#7fd4ff', blur: 0.5, opacity: 0.05 })
          && JSON.stringify(hg({ color: '#7fd4ff', blur: 2.7, opacity: 0.555 }).glow) === JSON.stringify({ color: '#7fd4ff', blur: 2.5, opacity: 0.56 }),
          'a glow keeps its colour (no colour, no glow), its softness to 0.5-8 px and its strength to 0.05-1, and keeps its defaults off the record',
          JSON.stringify([hg({ color: '#7fd4ff', blur: 30, opacity: 0.8 }).glow, hg({ color: '#7fd4ff' }).glow, hg({ color: '#7fd4ff', blur: 0.2, opacity: 0.01 }).glow, hg({ color: '#7fd4ff', blur: 2.7, opacity: 0.555 }).glow]));
        const GO = { finish: 'brass', train: 'classic', frames: 4, tick: 'sweep', beats: 1 };
        const gface = (sc) => { const n = CANVASES.length;
          E.face(Object.assign({ design: E.canonDesign({ comps: [{ id: 'h1', type: 'hand', host: 'dial', shows: 'hour', scale: Object.assign({ style: 'roman', at: 'fixed', radius: 216 }, sc ? { glow: { color: '#7fd4ff' } } : {}) }, { id: 'h2', type: 'hand', host: 'dial', shows: 'minute' }] }) }, GO));
          return CANVASES.slice(n).map((c) => c._ctx || c.getContext('2d')); };
        const gTape = gface(1).filter((x) => x.draws.some((d) => d.sh && d.sh.c === '#7fd4ff'))[0];
        const gi = gTape && gTape.draws.findIndex((d) => d.sh && d.sh.c === '#7fd4ff');
        ok(!!gTape && gTape.draws[gi].sh.b === 3 && gTape.draws[gi].args.length === 2 && !!gTape.draws[gi + 1] && gTape.draws[gi + 1].args.length === 2 && !(gTape.draws[gi + 1].sh && gTape.draws[gi + 1].sh.c === '#7fd4ff') && gTape.ops.some((o) => o.op === 'clip'),
          'the glowing print comes off a layer: the soft copy at its own blur first, the plain one straight over it, under a clip', 'gi=' + gi);
        const gArc = gTape && gTape.geom.filter((e) => e.op === 'arc')[0];
        ok(!!gArc && Math.abs(gArc.a[2] - 221) < 1e-9 && gi === 0, 'the layer clip is the dial disc itself, and the soft pass is the first thing the layer paints', gArc && String(gArc.a[2]));
        ok(!gface(0).some((x) => x.draws.some((d) => d.sh && d.sh.c === '#7fd4ff')), 'no glow, no layer: not one draw runs under the glow colour');
        const n2 = CANVASES.length;
        E.face(Object.assign({ design: E.canonDesign({ comps: [{ id: 's1', type: 'subdial', angle: 180, dist: 100, size: 60, style: 'enamel' }, { id: 'p1', type: 'hand', host: 's1', shows: 'second', scale: Object.assign({ style: 'classic' }, { glow: { color: '#7fd4ff' } }) }] }) }, GO));
        const sTape = CANVASES.slice(n2).map((c) => c._ctx || c.getContext('2d')).filter((x) => x.draws.some((d) => d.sh && d.sh.c === '#7fd4ff'))[0];
        const sArc = sTape && sTape.geom.filter((e) => e.op === 'arc')[0];
        ok(!!sTape && !!sArc && Math.abs(sArc.a[2] - 60) < 1e-9, 'a scale on a sub-dial glows inside that plate, not the dial', sArc && String(sArc.a && sArc.a[2]));
        // clock-yes 21 (Y3): picture adjustments. The canon clamps the record; adjOf re-reads it
        // defensively; adjPicture is the pipeline's pixel work as data -- the keyed alpha back on
        // texel for texel, then darken, then colourise -- and the pipeline's own order is asserted
        // off the tape the stub canvas records (the wash rides as a source-atop fill after them).
        const ha = (ad) => E.canonDesign({ wdArt: 'alpha-1', wdAdj: ad }).wdAdj;
        ok(JSON.stringify(ha({ darken: 4, blur: 30, tint: { color: '#ff8000', amount: 9 }, grad: { from: '#0000ff', to: '#ffffff', angle: 370, amount: 0.555 } }))
            === JSON.stringify({ darken: 1, blur: 8, tint: { color: '#ff8000' }, grad: { from: '#0000ff', to: '#ffffff', angle: 10, amount: 0.56 } }),
          'the adjustments keep darken to 0-1, blur to half-pixel steps under 8, strengths to 0-1 and the angle mod 360',
          JSON.stringify(ha({ darken: 4, blur: 30, tint: { color: '#ff8000', amount: 9 }, grad: { from: '#0000ff', to: '#ffffff', angle: 370, amount: 0.555 } })));
        ok(JSON.stringify(ha({ darken: 0.5, grad: { from: '#0000ff', to: 'white', angle: 10 } })) === JSON.stringify({ darken: 0.5, grad: { from: '#0000ff' } })
            && E.adjOf({ grad: { from: '#0000ff', angle: 10 } }) === null,
          'a wash colour that is not a hex is dropped and the wash stays a draft the engine ignores: the record keeps what the author chose', JSON.stringify(ha({ darken: 0.5, grad: { from: '#0000ff', to: 'white', angle: 10 } })));
        ok(ha({ darken: 0, blur: 0, tint: { color: '#ff8000', amount: 0 } }) === undefined
            && JSON.stringify(ha({ darken: 0.5, blur: 2, tint: { color: '#ff8000', amount: 1 } })) === JSON.stringify({ darken: 0.5, blur: 2, tint: { color: '#ff8000' } })
            && JSON.stringify(ha({ blur: 2.7 })) === JSON.stringify({ blur: 2.5 })
            && !('wdAdj' in E.canonDesign({ wdFit: 'contain', wdAdj: { darken: 0.5 } }))
            && !('wdAdj' in E.canonDesign({ wdArt: 'alpha-1', wdAdj: 'dark' })),
          'every default stays off the record -- full strength and angle 0 are not written, a record of all-defaults is no field, and no picture means no adjustments',
          JSON.stringify([ha({ darken: 0, blur: 0, tint: { color: '#ff8000', amount: 0 } }), ha({ darken: 0.5, blur: 2, tint: { color: '#ff8000', amount: 1 } }), ha({ blur: 2.7 })]));
        const ao = E.adjOf;
        ok(ao(null) === null && ao('x') === null && ao({}) === null && ao({ darken: 0, tint: { color: 'red' }, grad: { from: 'red', to: '#000000' } }) === null
            && ao({ darken: -3 }) === null && ao({ tint: { color: '#0f0f0f', amount: 0 } }) === null
            && JSON.stringify(ao({ blur: 9 })) === JSON.stringify({ blur: 8 }) && JSON.stringify(ao({ darken: 0.4, tint: { color: '#0f0f0f' } })) === JSON.stringify({ darken: 0.4, tint: { color: '#0f0f0f', amount: 1 } }),
          'the engine re-reads an Adj defensively: junk, dropped colours and zero strengths are no adjustment, and an amount left off means full strength',
          JSON.stringify([ao({ blur: 9 }), ao({ darken: 0.4, tint: { color: '#0f0f0f' } })]));
        // the pixel work: blur's copy took near-white spread into a keyed hole's texels; the
        // keyed alpha (hole 0, ink 255) must come back exactly, and a half-alpha edge stays half
        const bx4 = new Uint8ClampedArray([200, 200, 200, 255, 250, 250, 250, 255, 10, 10, 10, 255, 10, 10, 10, 128]);
        E.adjPicture(bx4, new Uint8ClampedArray([0, 0, 0, 255, 0, 0, 0, 0, 0, 0, 0, 255, 0, 0, 0, 128]), { darken: 0.5, tint: { color: '#ff8000', amount: 1 } });
        ok(bx4[3] === 255 && bx4[7] === 0 && bx4[11] === 255 && bx4[15] === 128
            && bx4[0] === 100 && bx4[1] === 50 && bx4[2] === 0 && bx4[4] === 250 && bx4[5] === 250 && bx4[6] === 250
            && bx4[8] === 5 && bx4[9] === 3 && bx4[10] === 0 && bx4[12] === 5 && bx4[13] === 3 && bx4[14] === 0,
          'the keyed alpha returns texel for texel (a hole stays a hole, an edge keeps its coverage), then darken halves and colourise carries the luminance in the tint',
          Array.from(bx4).join(','));
        const dk1 = new Uint8ClampedArray([200, 100, 50, 255]);
        E.adjPicture(dk1, null, { darken: 0.25 });
        const tn1 = new Uint8ClampedArray([200, 100, 50, 255]);
        E.adjPicture(tn1, null, { tint: { color: '#ff8000', amount: 0.5 } });
        ok(dk1[0] === 150 && dk1[1] === 75 && dk1[2] === 38 && tn1[0] > 150 && tn1[1] > 75 && tn1[2] < 50
            && tn1[0] === 162 && tn1[1] === 81 && tn1[2] === 25,
          'darken multiplies toward black; colourise pulls each channel halfway to its tint shade at that texel\u2019s luminance', [dk1.join(','), tn1.join(',')].join(' | '));
        // the pipeline as tape: an adjusted picture always draws on its own layer (a fresh
        // canvas takes the picture, the face gets one canvas draw over it); a blur runs through
        // the canvas filter on a COPY of that layer, whose keyed alpha is then put back texel
        // for texel; the wash is a source-atop fill over the whole layer, laid last.
        const { ALPHAS: AL3, FakeCanvas: FCV } = require('./headless-stub.js');
        AL3[urlA] = new Uint8ClampedArray([10, 10, 10, 0, 99, 99, 99, 128, 200, 200, 200, 255, 200, 200, 200, 255]);
        const aCall = (adj, see) => { const n = CANVASES.length; const fcv = new FCV(); const fx = fcv.getContext('2d');
          const drew = E.artInDial(fx, 'alpha-1', { adj: adj, see: see, finish: null });
          return { drew: drew, face: fx, fresh: CANVASES.slice(n).map((c) => c._ctx || c.getContext('2d')) }; };
        const aPlain = aCall(null), aAdj = aCall({ darken: 0.5 });
        const l0 = aPlain.fresh.find((x) => x.draws.some((d) => d.src === urlA));
        const l1 = aAdj.fresh.find((x) => x.draws.some((d) => d.src === urlA));
        ok(aPlain.drew === true && aAdj.drew === true && !!l0 && !!l1 && aPlain.face.draws.some((d) => d.src === urlA)
            && l1 !== aAdj.face && !aAdj.face.draws.some((d) => d.src === urlA)
            && aAdj.face.draws.some((d) => d.src == null && d.args.length === 2),
          'no adjustments lay the picture straight on the face; any adjustment lays it on a layer and the face gets that layer as one draw', JSON.stringify([!!l0, !!l1]));
        const aBlur = aCall({ blur: 3, darken: 0.5 }, { color: '#0b0b0b', tol: 4, edge: 8 });
        const bLay = aBlur.fresh.find((x) => x.draws.some((d) => d.src === urlA));
        const bCopy = aBlur.fresh.find((x) => x !== bLay && x.draws.some((d) => d.fl));
        const bDraw = bCopy && bCopy.draws.find((d) => d.fl);
        ok(!!bLay && !!bCopy && bDraw.args.length === 2 && bDraw.fl === 'blur(3px)',
          'the blur rides the canvas filter on a copy of the keyed layer, drawn from its corner', JSON.stringify(bDraw && bDraw.fl));
        ok(!!bLay.canvas._alpha && !!bCopy && !!bCopy.canvas._alpha
            && bCopy.canvas._alpha[3] === 0 && bCopy.canvas._alpha[7] === 128 && bCopy.canvas._alpha[11] === 255 && bCopy.canvas._alpha[15] === 255,
          'the keyed alpha comes back texel for texel under the blur: a hole stays a hole, an edge keeps its coverage', bCopy && Array.from(bCopy.canvas._alpha.slice(0, 16)).join(','));
        const aWash = aCall({ grad: { from: '#203040', to: '#f0e0c0', angle: 90, amount: 0.5 } });
        const wLay = aWash.fresh.find((x) => x.geom.some((g0) => g0.op === 'fillRect' && g0.a[2] >= 466));
        ok(!!wLay && wLay.globalCompositeOperation === 'source-atop' && wLay.globalAlpha === 0.5
            && !!wLay.fillStyle && wLay.fillStyle.cs.join('|') === '#203040|#f0e0c0'
            && Math.abs(wLay.fillStyle.ax[0] - wLay.fillStyle.ax[2]) < 1e-6 && wLay.fillStyle.ax[1] < wLay.fillStyle.ax[3],
          'the wash is a linear gradient from the first colour to the second, laid source-atop at its strength over the whole layer, running down the slot at 90 degrees', JSON.stringify(wLay && wLay.fillStyle && wLay.fillStyle.cs));
        AL3[urlA] = null;
        ok(gW.py - gNone.py >= 150 + 10 - 120 - 1 && gW.c.width >= 2 * 10, 'a weight placed past the point grows the plane to hold it', [gNone.py, gW.py, gW.c.width].join(','));

      }
      if (checked < 72) { fails++; console.log('FAIL only ' + checked + ' checks ran'); }
  console.log(fails ? '\n' + fails + ' FAILED' : '\nall green (' + checked + ' checks)');
    process.exit(fails ? 1 : 0);
    }, 20);
  }, 20);
}, 20);

