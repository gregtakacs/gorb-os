// glass-gen.page.js: the page half of glass-gen.js (the glass drawn in code). It asks the engine for
// each look and holds it to the suite's rules, and with `sheet` set it also draws the comparison:
// every stock photo and the look that replaces it, over real faces and alone, as data: URLs.
(async function () {
  const E = window.WatchEngine, res = { checks: [], times: {}, shots: [] };
  const ok = (c, n, x) => res.checks.push({ ok: !!c, name: n, detail: x === undefined ? '' : String(x) });
  const post = () => fetch('/done', { method: 'POST', body: JSON.stringify(res) });
  try {
    const cfg = await (await fetch('/cases')).json();
    const S = E.SIZE, C = S / 2;
    const hash = (c) => {
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let h = 0x811c9dc5; for (let i = 0; i < d.length; i++) { h ^= d[i]; h = Math.imul(h, 16777619); }
      return (h >>> 0).toString(16) + ':' + c.width;
    };
    const DEF = { tick: 'sweep', balance: '1', plate: 'train', spokes: 'train', etching: 'none', pinion: 'on', center: 'jewel', finish: 'train', glow: 1, temp: 2200, innerAngle: 90, outerLight: 1, outerAngle: 315, outerTemp: 2200, trainAngle: 0, plateAngle: 0, plateScale: 1, hue: 30, hueSat: 0, outerHue: 210, outerSat: 0, wb: 6500, orbD: 128, orbTip: 194, cageD: 107, rearFinish: 'train', shAngle: -1, shDist: 1, shBlur: 1, shOp: 1, caseStyle: 'none', caseMetal: 'auto', glassStyle: 'none', train: 'classic', seeds: { spokes: 1, pinion: 1, center: 1, finish: 1, etching: 1 }, frames: 8 };
    const faceOf = (preset, glare, over) => {
      const P = E.PRESETS[preset] || E.PRESETS.plain, d = JSON.parse(JSON.stringify(P.design));
      if (glare) d.glare = glare;
      return E.face(Object.assign({}, DEF, { train: P.train || 'classic', hands: P.hands, handFinish: P.handFinish, caseMetal: P.caseMetal || 'auto' }, P.cfg || {}, over || {}, { design: E.canonDesign(d) }));
    };
    const alphaSum = (c, outside) => {
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let sum = 0, out = 0;
      for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x++) {
        const a = d[(y * c.width + x) * 4 + 3]; sum += a;
        if (a && Math.hypot(x + 0.5 - C, y + 0.5 - C) > outside) out++;
      }
      return { sum, out };
    };
    const looks = Object.keys(E.GLASS_GEN);
    ok(looks.join() === 'room,cracked,cracked-top', 'three looks drawn in code: room, cracked, cracked-top', looks.join());
    const cov = Math.round(S * 1.14 * 1e4) / 1e4;
    // a face's glass carries its crown cap even with no crystal: the looks are measured above it
    const base0 = alphaSum(faceOf('plain', null).glass, 999).sum;
    for (const g of looks) {
      // 1. the same seed draws the same pixels, drawn afresh; another seed draws other pixels
      const t0 = performance.now(), a1 = E.glassGen(g, 1, cov, true), t1 = performance.now();
      const a2 = E.glassGen(g, 1, cov, true), a3 = E.glassGen(g, 2, cov, true), a4 = E.glassGen(g, 1, cov);
      ok(hash(a1.el) === hash(a2.el), g + ': seed 1 drawn twice gives the same pixels', hash(a1.el));
      ok(hash(a1.el) !== hash(a3.el), g + ': seed 2 gives other pixels', hash(a3.el));
      ok(a4 === E.glassGen(g, 1, cov) && hash(a4.el) === hash(a1.el), g + ': the drawn look is kept and reused, and is the same picture');
      // 2. the draw time: once per look, seed and size, when the face is built; and the face's glass
      // with it, cached, against the same glass with no overlay at all
      const runs = [t1 - t0];
      for (let i = 0; i < 4; i++) { const q = performance.now(); E.glassGen(g, 3 + i, cov, true); runs.push(performance.now() - q); }
      runs.sort((p, q) => p - q);
      const glare = { gen: g, opacity: 0.74, scale: 1.14 };
      const fq = [];
      for (let i = 0; i < 5; i++) { const q = performance.now(); faceOf('plain', glare); fq.push(performance.now() - q); }
      const fn = [];
      for (let i = 0; i < 5; i++) { const q = performance.now(); faceOf('plain', null); fn.push(performance.now() - q); }
      fq.sort((p, q) => p - q); fn.sort((p, q) => p - q);
      res.times[g] = { drawMs: +runs[2].toFixed(1), firstMs: +(t1 - t0).toFixed(1), faceExtraMs: +(fq[2] - fn[2]).toFixed(1) };
      ok(runs[2] < cfg.drawBound, g + ': drawn afresh in under ' + cfg.drawBound + ' ms (median of 5)', runs.map((v) => v.toFixed(1)).join(' '));
      ok(fq[2] - fn[2] < cfg.cachedBound, g + ': once drawn, a face with it builds within ' + cfg.cachedBound + ' ms of one without', (fq[2] - fn[2]).toFixed(1) + ' ms');
      // 3. inside the round screen, and inside a narrower edge when one is set
      const F = faceOf('plain', glare), A = alphaSum(F.glass, C + 1);
      ok(A.sum > base0 && A.out === 0, g + ': the face’s glass carries the look and nothing past the round screen', 'alpha ' + A.sum + ', outside ' + A.out);
      const Fe = faceOf('plain', Object.assign({}, glare, { edge: 150 })), Ae = alphaSum(Fe.glass, 152);
      ok(Ae.sum > base0 && Ae.out === 0, g + ': with edge 150 nothing past it (152 px, the clip’s own 1 px and its antialiased edge)', 'outside ' + Ae.out);
      // 4. opacity: the light it lays is in proportion
      const lo = alphaSum(faceOf('plain', Object.assign({}, glare, { opacity: 0.3 })).glass, 999).sum - base0, hi = alphaSum(faceOf('plain', Object.assign({}, glare, { opacity: 0.9 })).glass, 999).sum - base0;
      ok(Math.abs(lo / hi - 1 / 3) < 0.03, g + ': opacity 0.3 lays a third of what 0.9 does', (lo / hi).toFixed(3));
      // 5. turned and moved, the look moves with the numbers as the photo does
      const turned = faceOf('plain', Object.assign({}, glare, { rotate: 90, x: 20 }));
      ok(hash(turned.glass) !== hash(F.glass), g + ': rotate and x move it');
    }
    // the design keeps it: the name, the seed, and no picture
    const cd = E.canonDesign({ comps: [], glare: { gen: 'cracked', seed: 7, art: 'x', opacity: 0.74, scale: 1.14 } }).glare;
    ok(cd.gen === 'cracked' && cd.seed === 7 && !('art' in cd) && cd.mode === 'asis', 'canonDesign keeps a drawn look by name and seed, laid as it is, with no picture', JSON.stringify(cd));

    if (cfg.sheet) {
      // the comparison: each photo and its look, over the faces and alone (black, mid grey)
      try { await Promise.all([...document.fonts].map((f) => f.load().catch(() => null))); } catch (e) { /* the faces fall back */ }
      const photos = {};
      for (const p of cfg.photos) {
        const url = await new Promise(async (r) => { const b = await (await fetch(p.url)).blob(); const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(b); });
        const a = await E.assetFromUrl({ url, mediaType: 'image/png', name: 'photo-' + p.id, sha256: p.sha256 });
        if (a.error) throw new Error('photo ' + p.id + ': ' + a.error);
        photos[p.id] = a.id;
      }
      const M = E.movement(DEF), gt = M.render(0).gt, when = new Date(2026, 0, 6, 10, 10, 30);
      const shot = (F, bg) => {
        const c = document.createElement('canvas'); c.width = c.height = S; const x = c.getContext('2d');
        if (bg) { x.fillStyle = bg; x.fillRect(0, 0, S, S); x.drawImage(F.glass, 0, 0); }
        else E.compose(x, M, gt, F, when, {});
        // the round screen: nothing outside it is seen
        x.globalCompositeOperation = 'destination-in'; x.beginPath(); x.arc(C, C, C, 0, Math.PI * 2); x.fill();
        return c.toDataURL('image/png');
      };
      for (const pair of cfg.pairs) {
        const base = { opacity: pair.opacity, scale: pair.scale, mode: pair.mode };
        const variants = Object.assign(pair.photo ? { photo: Object.assign({ art: photos[pair.photo] }, base) } : {}, { code: Object.assign({ gen: pair.gen }, base) });
        for (const v of Object.keys(variants)) {
          for (const f of cfg.faces) res.shots.push({ name: pair.gen + '__' + f + '__' + v, url: shot(faceOf(f, variants[v])) });
          res.shots.push({ name: pair.gen + '__black__' + v, url: shot(faceOf('plain', variants[v]), '#000') });
          res.shots.push({ name: pair.gen + '__grey__' + v, url: shot(faceOf('plain', variants[v]), '#808080') });
        }
        for (const s of cfg.seeds || []) res.shots.push({ name: pair.gen + '__seed' + s + '__code', url: shot(faceOf('plain', Object.assign({ gen: pair.gen, seed: s }, base)), '#000') });
      }
    }
  } catch (e) {
    ok(false, 'the page ran to the end', (e && e.stack) || e);
  }
  await post();
})();
