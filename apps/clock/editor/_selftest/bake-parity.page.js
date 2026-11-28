/* bake-parity.page.js — the page half of bake-parity.js (owner, 2026-11-21: "the baker has to
 * bake it correctly so it looks correct on the dial").
 *
 * For each case the driver hands it (a design file and the .orbtheme the hosted editor baked
 * from it through the migration runner), this page opens the design in the editor class, lets
 * its pictures decode, and draws it with the editor's own engine (frameCanvas: the stage's
 * compose, every layer on, white-balanced as the stage shows it) at one fixed time. Then it
 * reads the baked theme back with the baker's own verifyBundle3 and paints it the way the orb
 * does: the stored plate, every window (date, day, month, the moon's 30 tiles) at the frame the
 * dial picks for that date (main.c comp_value, orb_stage.c comp_frame_index), every hand,
 * pointer and wheel row turned about its own pivot column to the angle and moved by the travel
 * its drive columns give at that time, riding its parent's pose (apps/clock/main.c drive_units,
 * drive_t, row_pose and rows_pose, ported for every source and cadence), sampled nearest as the L4
 * painter does, the case and crystal rows over them, in row order, blended with the device's
 * 565 blend (GorbBake.blendPx). The two pictures are compared texel for texel; the driver holds
 * the numbers to its tolerances and writes the side-by-side sheets. */
(function () {
  'use strict';
  const E = window.WatchEngine, G = window.GorbBake, S = 466, C = 233;
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const post = (u, b) => fetch(u, { method: 'POST', headers: { 'content-type': 'application/json' }, body: b });
  const SHADOW = 16;                                       // AUX_F_SHADOW3: a hand's cast-shadow twin
  const CLS = (e) => (e.cls !== undefined ? e.cls : e['class']);

  // ---- the editor, as the composer's page mounts it (theme-check.html's bare class) ----------
  const DCLogic = function () { };
  DCLogic.prototype.setState = function (p, cb) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); if (cb) cb(); };
  const IT = new (window.ClockLogic(DCLogic))({});
  IT.forceUpdate = () => { };
  IT.state.playing = false; IT.state.hidden = {};
  window.__assetDirty = () => { if (IT.ready) IT.artDirty(); };   // as componentDidMount binds it
  const settle = async () => {
    for (let i = 0; i < 600; i++) {
      IT.componentDidUpdate();
      if (!IT.rendering && IT._mk === IT.mvKey() && IT.gt.length === IT.B && IT.gt.every(Boolean)) return true;
      await wait(40);
    }
    return false;
  };

  // ---- the baked theme, read back ------------------------------------------------------------
  function decode(bytes) {
    const w = G.verifyBundle3(bytes), s = w.sections.find((x) => x.blob.slug === 'clock');
    const els = s.blob.elements, spr = s.blob.sprites, art = s.art;
    /* one plane: RGB565 LE colour, then an A8 plane when the size says it has one; a full-panel
     * plate or glass is stored as its disc (orb_disc.h: row y keeps discSpan(y) only) */
    const sprite = (k) => {
      const sp = spr[k], n = sp.w * sp.h, b = art.subarray(sp.off, sp.off + sp.size);
      const codes = new Uint16Array(n), alpha = new Uint8Array(n);
      const dpx = sp.w === sp.h ? G.discPx(sp.w) : -1;
      if (dpx > 0 && (sp.size === dpx * 2 || sp.size === dpx * 3)) {
        const hasA = sp.size === dpx * 3;
        for (let y = 0, o = 0; y < sp.h; y++) {
          const span = G.discSpan(y, sp.w);
          for (let x = span[0]; x <= span[1]; x++, o++) { const i = y * sp.w + x; codes[i] = b[2 * o] | (b[2 * o + 1] << 8); alpha[i] = hasA ? b[2 * dpx + o] : 255; }
        }
      } else {
        const hasA = sp.size === n * 3;
        if (!hasA && sp.size !== n * 2) throw new Error('plane ' + k + ' is ' + sp.size + ' B for ' + sp.w + 'x' + sp.h + ': not a form this reader knows');
        for (let i = 0; i < n; i++) { codes[i] = b[2 * i] | (b[2 * i + 1] << 8); alpha[i] = hasA ? b[2 * n + i] : 255; }
      }
      return { w: sp.w, h: sp.h, codes, alpha };
    };
    // the clock's text table (clk_text.h), off the values row, keyed by row slot
    const texts = {}, vals = els.find((e) => CLS(e) === 11);
    if (vals) {
      const sp = spr[vals.frame0], v = art.subarray(sp.off, sp.off + sp.size);
      let at = 1;
      for (let k = 0; k < v[0]; k++) {
        const tag = v[at], kind = v[at + 1]; at += 2;
        if (kind === 1) { texts[tag] = { kind, src: G.SOURCES[v[at]], digit: G.DIGITS[v[at + 1]], vmin: v[at + 2] }; at += 3; }
        else { const len = v[at + 1]; texts[tag] = { kind, cs: ['upper', 'asis', 'lower'][v[at]], prog: Array.from(v.subarray(at + 2, at + 2 + len)) }; at += 2 + len; }
      }
    }
    // a font (a TEXT row): its coverage cells by glyph, its advances as orb_font_measure takes them
    const fonts = {};
    els.filter((e) => CLS(e) === 0).forEach((e) => {
      const cells = [], n = e.w * e.h;
      let bpp = 1, bytes = 0;
      for (let g = 0; g < e.n_frames; g++) {
        const sp = spr[e.frame0 + g]; bytes += sp.size;
        if (!sp.size) { cells.push(null); continue; }
        const raw = art.subarray(sp.off, sp.off + sp.size);
        if (sp.size === n) { cells.push(raw); continue; }
        bpp = 3;                                       // a glowing font: colour cells, RGB565 then alpha
        const o = new Uint8Array(n * 4);
        for (let i = 0; i < n; i++) { const v = raw[2 * i] | (raw[2 * i + 1] << 8), c = rgbOf(v); o[i * 4] = c[0]; o[i * 4 + 1] = c[1]; o[i * 4 + 2] = c[2]; o[i * 4 + 3] = raw[2 * n + i]; }
        cells.push(o);
      }
      const F = { w: e.w, h: e.h, cells, bpp, halo: e.radius | 0, space: e.pivot_x, track: e.pivot_y, c: e.vmin, bytes };
      const alphaAt = (cell, i) => (bpp === 1 ? cell[i] : cell[i * 4 + 3]);
      F.adv = cells.map((cell) => { if (!cell) return F.space; let right = -1; for (let x = F.w - 1; x >= 0 && right < 0; x--) for (let y = 0; y < F.h; y++) if (alphaAt(cell, y * F.w + x)) { right = x; break; } return Math.max(1, Math.min(255, right < 0 ? F.space : right + 1 + F.track - 2 * F.halo)); });
      fonts[e.slot] = F;
    });
    return { els, spr, sprite, artSize: s.art.length, texts, fonts };
  }
  /* The clock app's own values at `when`, ported from apps/clock/main.c so this page predicts
   * the orb rather than the editor: comp_value (every source a row or window reads, the moon's
   * age from the same new moon and synodic month in whole seconds), drive_finer, digit_of,
   * comp_next, drive_units (every cadence), drive_t and row_pose (angle and travel). `t` is the
   * epoch second the orb reads, `when`'s getters its local tm. */
  const MOON_NEW_MOON_S = 947182440, MOON_SYNODIC_S = 2551443;        // main.c, 2000-01-06 18:14 UTC; 29.530588853 d
  const epochOf = (when) => Math.floor(when.getTime() / 1000);
  const moonSecs = (t) => { let m = (t - MOON_NEW_MOON_S) % MOON_SYNODIC_S; if (m < 0) m += MOON_SYNODIC_S; return m; };
  const leap = (y) => (y % 4 === 0) && (y % 100 !== 0 || y % 400 === 0);
  const DIM = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  const ydayOf = (when) => Math.round((Date.UTC(when.getFullYear(), when.getMonth(), when.getDate()) - Date.UTC(when.getFullYear(), 0, 1)) / 864e5);
  function isoWeek(when) {                                   // main.c comp_iso_week
    const yday1 = ydayOf(when) + 1, wd7 = (when.getDay() + 6) % 7 + 1, y = when.getFullYear();
    const pdays = leap(y) ? 366 : 365, th = yday1 + 4 - wd7;
    if (th > pdays) return 1;
    if (th >= 1) return Math.trunc((yday1 + 10 - wd7) / 7);
    const pyd = leap(y - 1) ? 366 : 365, m7 = (a) => ((a % 7) + 7) % 7;
    const jan1 = m7(wd7 - 1 - (ydayOf(when) % 7)) + 1, d31 = m7(jan1 - 2) + 1, d28 = m7(d31 - 4) + 1;
    return Math.trunc((pyd - 3 + 10 - d28) / 7);
  }
  function compValue(src, when) {                            // main.c comp_value; null: no input on this device
    switch (src) {
      case 'none': return 0;
      case 'weekday': return (when.getDay() + 6) % 7;
      case 'month': return when.getMonth();
      case 'date': return when.getDate();
      case 'hour12': return when.getHours() % 12;
      case 'hour24': return when.getHours();
      case 'minute': return when.getMinutes();
      case 'second': return when.getSeconds();
      case 'ampm': return when.getHours() >= 12 ? 1 : 0;
      case 'week': return isoWeek(when);
      case 'day_of_year': return ydayOf(when) + 1;
      case 'quarter': return Math.floor(when.getMonth() / 3) + 1;
      case 'year': return when.getFullYear();
      case 'moon_age': return Math.floor(moonSecs(epochOf(when)) / 86400);
      default: return null;
    }
  }
  function driveFiner(src, when) {                           // main.c drive_finer: [fraction, unit_min]
    const frac = (when.getTime() % 1000) / 1000, h = when.getHours(), m = when.getMinutes(), s = when.getSeconds();
    const day = (h * 3600 + m * 60 + s + frac) / 86400, y = when.getFullYear();
    switch (src) {
      case 'second': return [frac, 1 / 60];
      case 'minute': return [(s + frac) / 60, 1];
      case 'hour12': case 'hour24': return [(m * 60 + s + frac) / 3600, 60];
      case 'date': case 'weekday': case 'day_of_year': return [day, 1440];
      case 'month': { const dim = when.getMonth() === 1 && leap(y) ? 29 : DIM[when.getMonth()]; return [(when.getDate() - 1 + day) / dim, 1440 * dim]; }
      case 'moon_age': return [((moonSecs(epochOf(when)) % 86400) + frac) / 86400, 1440];
      case 'year': { const yd = leap(y) ? 366 : 365; return [(ydayOf(when) + day) / yd, 1440 * yd]; }
      default: return [0, 0];
    }
  }
  function digitOf(src, digit, v) {                          // main.c digit_of
    if (digit === 'whole') return v;
    if (src === 'hour12') v = v || 12; else if (src === 'month') v = v + 1;
    return digit === 'units' ? v % 10 : digit === 'tens' ? Math.floor(v / 10) % 10 : digit === 'hundreds' ? Math.floor(v / 100) % 10 : Math.floor(v / 1000) % 10;
  }
  function compNext(src, when, v) {                          // main.c comp_next; null: none
    const y = when.getFullYear();
    switch (src) {
      case 'weekday': return (v + 1) % 7;
      case 'month': return (v + 1) % 12;
      case 'date': { const dim = when.getMonth() === 1 && leap(y) ? 29 : DIM[when.getMonth()]; return v >= dim ? 1 : v + 1; }
      case 'hour12': return (v + 1) % 12;
      case 'hour24': return (v + 1) % 24;
      case 'minute': case 'second': return (v + 1) % 60;
      case 'day_of_year': return v >= (leap(y) ? 366 : 365) ? 1 : v + 1;
      case 'year': case 'moon_age': return v + 1;
      default: return null;
    }
  }
  function driveUnits(e, when) {                             // main.c drive_units; null: not drawn
    const src = G.SOURCES[e.src], cad = G.CADENCES[e.cadence], digit = G.DIGITS[e.digit] || 'whole';
    let v = compValue(src, when);
    if (v === null) return null;
    let [f, unitMin] = driveFiner(src, when);
    if (cad === 'roll') {
      const figs = e.vmax - e.vmin, a = digitOf(src, digit, v), nx = compNext(src, when, v);
      if (figs <= 0 || nx === null) return a;
      const b = digitOf(src, digit, nx);
      return a + ((((b - a) % figs) + figs) % figs) * f;
    }
    if (digit === 'units') v = digitOf(src, digit, v);
    else if (digit !== 'whole') {
      const place = digit === 'tens' ? 10 : digit === 'hundreds' ? 100 : 1000;
      const w = src === 'hour12' ? (v || 12) : src === 'month' ? v + 1 : v;
      f = ((w % place) + f) / place; unitMin *= place; v = digitOf(src, digit, v);
    }
    let shown = 0;
    if (cad === 'sweep') shown = f;
    else if (cad === 'step') { const n = e.cad_arg || 1; shown = Math.floor(f * n) / n; }
    else if (cad === 'stop-to-go') { const run = (v + f) * 600 / (e.cad_arg || 585); return run < e.vmax ? run : e.vmax; }
    else if (cad === 'drag') {
      const w = e.cad_arg || 120;
      if (unitMin > 0) { const ww = Math.min(w, unitMin), into = f * unitMin - (unitMin - ww); shown = into > 0 ? into / ww : 0; }
    }
    return v + shown;
  }
  const rnd = (a) => (a >= 0 ? Math.floor(a + 0.5) : -Math.floor(-a + 0.5));
  function rowPose(e, units) {                               // main.c drive_t and row_pose: {a, ox, oy}
    const w = e.vmax - e.vmin;
    let t = w > 0 ? (units - e.vmin) / w : 0;
    if (G.ENDS[e.end] === 'wrap') t -= Math.floor(t); else t = Math.max(0, Math.min(1, t));
    let a = rnd(e.zero + t * e.span) % 3600; if (a < 0) a += 3600;
    return { a, ox: rnd(t * e.dx), oy: rnd(t * e.dy) };
  }
  /* A window's frame (main/stage/orb_stage.c comp_frame_index over orb_clock3.c's projection):
   * the source's fixed domain (WINDOW_DOMAIN) or the row's own count, the value's offset from
   * its first value at scale16 (0 reads 16), round to nearest, clamped below and wrapped at the
   * count; an instanced row reads its one plane for every value. null: a source with no input. */
  const WINDOW_DOMAIN = { weekday: [0, 7], month: [0, 12], date: [1, 31], hour12: [0, 12], hour24: [0, 24], minute: [0, 60], second: [0, 60],
    moon_age: [0, 30], ampm: [0, 2], week: [1, 53], day_of_year: [1, 366], quarter: [1, 4] };
  const EF_INSTANCE = 32;
  function windowFrame(e, when) {
    const src = G.SOURCES[e.src];
    if (src === 'none') return 0;
    const v = compValue(src, when);
    if (v === null) return null;
    const dom = WINDOW_DOMAIN[src], count = dom ? dom[1] : e.n_frames | 0, vmin = dom ? dom[0] : 0, s = e.scale16 || 16;
    if (!count) return 0;
    let idx = (v - vmin) * s;
    idx = idx >= 0 ? Math.trunc((idx + 8) / 16) : -Math.trunc((-idx + 8) / 16);
    if (idx < 0) idx = 0;
    if (idx >= count) idx %= count;
    return (e.flags & EF_INSTANCE) ? 0 : idx;
  }
  // the orb's picture at `when`: RGB565 codes, the plate and every row over it in row order
  function paint(b, when) {
    const out = new Uint16Array(S * S);
    const blend = (X, Y, code, a) => {
      if (X < 0 || Y < 0 || X >= S || Y >= S || !a) return;
      const p = Y * S + X; out[p] = a >= 255 ? code : G.blendPx(out[p], code, a, 0);
    };
    const flat = (e, r) => {
      const ra = e.alpha === undefined ? 255 : e.alpha;
      for (let y = 0; y < r.h; y++) for (let x = 0; x < r.w; x++) { const i = y * r.w + x; blend(e.x + x, e.y + y, r.codes[i], Math.round(r.alpha[i] * ra / 255)); }
    };
    const turned = (e, r, a10, ox, oy) => {
      const th = a10 * Math.PI / 1800, cs = Math.cos(th), sn = Math.sin(th), ra = e.alpha === undefined ? 255 : e.alpha;
      const cx = e.x + (ox | 0) + e.pivot_x, cy = e.y + (oy | 0) + e.pivot_y;
      let R = 0; [[0, 0], [r.w, 0], [0, r.h], [r.w, r.h]].forEach((q) => { R = Math.max(R, Math.hypot(q[0] - e.pivot_x, q[1] - e.pivot_y)); });
      R = Math.ceil(R) + 1;
      for (let Y = cy - R; Y <= cy + R; Y++) for (let X = cx - R; X <= cx + R; X++) {
        const u = X - cx, v = Y - cy, sx = e.pivot_x + Math.round(cs * u + sn * v), sy = e.pivot_y + Math.round(-sn * u + cs * v);
        if (sx < 0 || sy < 0 || sx >= r.w || sy >= r.h) continue;
        const i = sy * r.w + sx; blend(X, Y, r.codes[i], Math.round(r.alpha[i] * ra / 255));
      }
    };
    const plateEl = b.els.find((e) => CLS(e) === 3 && !(e.slot & 0xffff));
    flat(Object.assign({}, plateEl, { alpha: 255 }), b.sprite(plateEl.frame0));
    const rows = b.els.map((e, i) => ({ e, i })).filter((q) => (CLS(q.e) === 3 && (q.e.slot & 0xffff)) || CLS(q.e) === 5 || CLS(q.e) === 8);
    // a shadow twin shares its hand's rung and draws under it (the baker's pairing)
    const tw = (e) => (CLS(e) === 8 && (e.flags & SHADOW) ? 0 : 1);
    rows.sort((p, q) => (p.e.order - q.e.order) || (tw(p.e) - tw(q.e)) || (p.i - q.i));
    const unposed = [];
    /* every moving row's pose as main.c rows_pose leaves it: its own (a still row and a label
     * unturned, a source with no input hidden), then the poses it rides (its parent's by tag, two
     * links at most), then each shadow twin takes its hand's, the row before it */
    const own = b.els.map((e) => {
      if (CLS(e) !== 8) return null;
      const src = G.SOURCES[e.src];
      if (src === 'none' || src === 'text') return { a: 0, ox: 0, oy: 0 };
      const u = driveUnits(e, when);
      return u === null ? null : rowPose(e, u);
    });
    const byTag = {}; b.els.forEach((e, i) => { if (CLS(e) === 8) byTag[e.n] = i; });
    const pose = own.map((p, i) => {
      const e = b.els[i];
      if (!p || e.parent === undefined || e.parent === 0xFFFF) return p;
      const q = Object.assign({}, p);
      for (let tag = e.parent, hops = 0; tag && tag !== 0xFFFF && hops < 2; hops++) {
        const pi = byTag[tag];
        if (pi === undefined || !own[pi]) break;
        q.a = (q.a + own[pi].a) % 3600; q.ox += own[pi].ox; q.oy += own[pi].oy;
        tag = b.els[pi].parent;
      }
      return q;
    });
    for (let i = 1; i < pose.length; i++) if (CLS(b.els[i]) === 8 && (b.els[i].flags & SHADOW)) pose[i] = pose[i - 1];
    rows.forEach(({ e, i }) => {
      if (e.flags & 8) return;                                          // EF_HIDDEN
      if (CLS(e) === 3) return flat(e, b.sprite(e.frame0));
      if (CLS(e) === 5) {
        const f = windowFrame(e, when);                 // the frame the dial picks (orb_stage.c), not frame 0
        if (f === null || f >= (e.n_frames | 0)) { unposed.push(i); return; }
        return flat(e, b.sprite((e.frame0 | 0) + f));
      }
      const tx = b.texts[e.slot];
      if (tx && tx.kind === 1) {                       // a fixed set's cell: the frame the clock picks
        // the clock app's comp_value and digit_of (apps/clock/main.c)
        let v = tx.src === 'weekday' ? (when.getDay() + 6) % 7 : tx.src === 'month' ? when.getMonth() : tx.src === 'hour24' ? when.getHours() : tx.src === 'hour12' ? when.getHours() % 12
          : tx.src === 'minute' ? when.getMinutes() : tx.src === 'second' ? when.getSeconds() : when.getDate();
        if (tx.digit !== 'whole') { if (tx.src === 'month') v += 1; if (tx.src === 'hour12') v = v || 12; v = tx.digit === 'units' ? v % 10 : Math.floor(v / 10) % 10; }
        return flat(e, b.sprite(e.frame0 + v - tx.vmin));
      }
      if (tx && tx.kind === 2) {                       // a label: the string the clock writes, as the stage composes it
        const F = b.fonts[e.str & 0xF], rgb = rgbOf(F.c), txt = E.dt.run(tx.prog, when, tx.cs);
        // its panel under it when the theme ships one; an empty frame is none (orb_label_panel)
        let panel = null;
        if (b.spr[e.frame0].size) {
          const r = b.sprite(e.frame0); panel = new Uint8Array(e.w * e.h * 4);
          for (let i = 0; i < e.w * e.h; i++) { const c = rgbOf(r.codes[i]); panel[i * 4] = c[0]; panel[i * 4 + 1] = c[1]; panel[i * 4 + 2] = c[2]; panel[i * 4 + 3] = r.alpha[i]; }
        }
        const pl = e.span ? E.dt.composeArc(F, txt, e.w, e.h, e.dx, e.dy, e.span, e.zero, rgb, panel) : E.dt.compose(F, txt, e.w, e.h, e.radius, e.digit, e.end, rgb, panel);
        for (let y = 0; y < e.h; y++) for (let x = 0; x < e.w; x++) { const i4 = (y * e.w + x) * 4; blend(e.x + x, e.y + y, to565(pl[i4], pl[i4 + 1], pl[i4 + 2]), pl[i4 + 3]); }
        return;
      }
      const p = pose[i];
      // a drum is the OS's roll of a strip about its radius (orb_stage.c gfx_drum), not drawn here
      if (!p || G.SHAPES[e.kind] === 'drum') { unposed.push(i); return; }
      turned(e, b.sprite(e.frame0), p.a, p.ox, p.oy);
    });
    return { codes: out, unposed };
  }

  // ---- the comparison ------------------------------------------------------------------------
  const rgbOf = (v) => [((v >> 11) << 3) | (v >> 13), (((v >> 5) & 63) << 2) | (((v >> 5) & 63) >> 4), ((v & 31) << 3) | ((v & 31) >> 2)];
  const to565 = (r, g, bl) => ((r >> 3) << 11) | ((g >> 2) << 5) | (bl >> 3);
  const pixOf = (c) => IT.wbPix(new Uint8Array(c.getContext('2d').getImageData(0, 0, S, S).data.slice().buffer));
  function compare(eng, engNoHands, baked) {
    const BAD = 48, RIN = 228;                    // a texel is off when a channel is out by more than BAD (inside the glass)
    let n = 0, bad = 0, sum = 0, hn = 0, hbad = 0;
    const diff = new Uint8Array(S * S);
    for (let p = 0; p < S * S; p++) {
      const x = p % S, y = (p / S) | 0;
      if ((x - C + 0.5) ** 2 + (y - C + 0.5) ** 2 > RIN * RIN) continue;
      /* The orb turns a row nearest-neighbour and the stage draws it smoothed, so a hand's edge
       * texel may land one texel over: a texel is held against the best of the baked texel and
       * its eight neighbours. A hand drawn wrong is wrong in its body, which no shift explains. */
      const q = rgbOf(to565(eng[p * 4], eng[p * 4 + 1], eng[p * 4 + 2]));
      let d = 255;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const r = rgbOf(baked[(y + dy) * S + x + dx]);
        d = Math.min(d, Math.max(Math.abs(q[0] - r[0]), Math.abs(q[1] - r[1]), Math.abs(q[2] - r[2])));
      }
      diff[p] = Math.min(255, d); n++; sum += d; if (d > BAD) bad++;
      const hand = Math.max(Math.abs(eng[p * 4] - engNoHands[p * 4]), Math.abs(eng[p * 4 + 1] - engNoHands[p * 4 + 1]), Math.abs(eng[p * 4 + 2] - engNoHands[p * 4 + 2])) > 24;
      if (hand) { hn++; if (d > BAD) hbad++; }
    }
    return { stats: { px: n, offPct: +(100 * bad / n).toFixed(3), mean: +(sum / n).toFixed(2), handPx: hn, handOffPct: hn ? +(100 * hbad / hn).toFixed(2) : 0 }, diff };
  }
  function sheet(name, eng, baked, diff, st) {
    const c = document.createElement('canvas'); c.width = S * 3 + 8; c.height = S + 28;
    const x = c.getContext('2d');
    x.fillStyle = '#111'; x.fillRect(0, 0, c.width, c.height);
    const put = (ox, fill) => { const im = x.createImageData(S, S); for (let p = 0; p < S * S; p++) { const v = fill(p); im.data[p * 4] = v[0]; im.data[p * 4 + 1] = v[1]; im.data[p * 4 + 2] = v[2]; im.data[p * 4 + 3] = 255; } x.putImageData(im, ox, 28); };
    put(0, (p) => [eng[p * 4], eng[p * 4 + 1], eng[p * 4 + 2]]);
    put(S + 4, (p) => rgbOf(baked[p]));
    put(2 * S + 8, (p) => (diff[p] > 48 ? [255, 40, 40] : [diff[p] * 3, diff[p] * 3, diff[p] * 3].map((v) => Math.min(255, v))));
    x.fillStyle = '#ddd'; x.font = '13px sans-serif';
    x.fillText(name + ' — editor on screen', 6, 18);
    x.fillText('baked, painted as the orb', S + 10, 18);
    x.fillText('difference (red: > 48) — ' + st.offPct + '% off, hands ' + st.handOffPct + '%', 2 * S + 14, 18);
    return c.toDataURL('image/png');
  }
  // a picture hand's plane against its own ink: the trim's promise (the margin it keeps)
  function shadowRows(b) {
    return b.els.filter((e) => CLS(e) === 8 && (e.flags & SHADOW)).map((e) => { const sp = b.spr[e.frame0]; return [sp.w, sp.h, sp.size]; });
  }
  function inkMargins(b) {
    return b.els.filter((e) => CLS(e) === 8 && !(e.flags & SHADOW) && e.src).map((e) => {
      const r = b.sprite(e.frame0);
      let x0 = r.w, y0 = r.h, x1 = -1, y1 = -1;
      for (let y = 0; y < r.h; y++) for (let x = 0; x < r.w; x++) if (r.alpha[y * r.w + x]) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
      return { src: G.SOURCES[e.src], w: r.w, h: r.h, order: e.order, pivot: [e.pivot_x, e.pivot_y], ink: x1 < 0 ? null : [x0, y0, x1 + 1, y1 + 1] };
    });
  }

  // clock-yes 20 (Y2) and 21 (Y3): the disc the moved texels must lie inside, in dial space. A
  // glowing print is clipped to its host face's own disc (a transparent sub-dial is carried by
  // the dial, so the dial's is its clip); an adjusted picture is clipped to the art's clip, which
  // under a case of "none" opens to the whole panel — the author's picture carries the device.
  function glowDisc(doc, fc) {
    const h = (doc.design.comps || []).find((q) => q.type === 'hand' && q.scale && q.scale.glow && q.scale.glow.color);
    const dial = { x: C, y: C, r: E.DIAL_R };
    if (['wd', 'sf', 'mk', 'bg'].some((p) => doc.design[p + 'Adj'])) return doc.caseStyle === 'none' ? { x: C, y: C, r: E.PANEL_R } : dial;
    const host = !h ? 'dial' : (h.host || 'dial');
    if (host === 'dial') return dial;
    const hs = (fc.lay.subs || []).find((q) => String(q.id) === String(host));
    return !hs || hs.transparent ? dial : { x: hs.x, y: hs.y, r: hs.r };
  }

  async function one(c, at) {
    const doc = await (await fetch(c.doc)).json();
    /* The one date both panels read. The orb shows a rendered moon (a moon display, a window of
     * 30 tiles) as the tile of the moon's whole day of age (main.c comp_value) and the editor drew
     * tile v at phase v / 30 (clock-logic.js compPass3), so the stage is held at that tile's phase
     * (the engine's __moon, as previewDate holds it) and the two moons are one. A moon wheel turns
     * by the age itself, which the engine's own phase of the date already is, so a design with no
     * rendered moon keeps it. toDateString carries the phase: the engine caches by it. */
    const when = new Date(at.getTime());
    if ((doc.design.comps || []).some((q) => q && q.type === 'moon')) {
      const v = compValue('moon_age', when), ds = when.toDateString();
      when.__moon = v / 30; when.toDateString = () => ds + ' moon-' + v;
    }
    const bytes = new Uint8Array(await (await fetch(c.bake)).arrayBuffer());
    const why = IT.applyDesignContent(doc, 'the parity check');
    if (why) throw new Error(c.name + ': ' + why);
    const ids = (doc.assets || []).map((a) => a.id);
    for (let i = 0; i < 200 && ids.some((id) => { const a = E.assetGet(id); return a && !a.el && !a.missing; }); i++) await wait(50);
    IT.artDirty();
    if (!await settle()) throw new Error(c.name + ': the movement never settled');
    const fc = IT.face();
    const eng = pixOf(IT.frameCanvas(0, {}, when)), engNoHands = pixOf(IT.frameCanvas(0, { hands: 1 }, when));
    const b = decode(bytes), painted = paint(b, when), cmp = compare(eng, engNoHands, painted.codes);
    /* clock-yes 20 (Y2): the containment probe. The same design with the glow off, drawn by the
     * same engine at the same time: every texel the two differ by is the glow's own light, and a
     * clip to the host's disc promises not one of them lies outside that disc. */
    let probe = null;
    if (c.glowOff) {
      const off = await (await fetch(c.glowOff)).json();
      if (IT.applyDesignContent(off, 'the parity twin')) throw new Error(c.name + ': the glow-free twin would not open');
      IT.artDirty();
      if (!await settle()) throw new Error(c.name + ': the glow-free twin never settled');
      const twin = pixOf(IT.frameCanvas(0, { hands: 1 }, when)), disc = glowDisc(doc, fc);
      let inN = 0, outN = 0, inMax = 0, outMax = 0;
      for (let p = 0; p < S * S; p++) {
        const d = Math.max(Math.abs(engNoHands[p * 4] - twin[p * 4]), Math.abs(engNoHands[p * 4 + 1] - twin[p * 4 + 1]), Math.abs(engNoHands[p * 4 + 2] - twin[p * 4 + 2]));
        if (d <= 8) continue;
        const x = p % S + 0.5, y = ((p / S) | 0) + 0.5;
        if (Math.hypot(x - disc.x, y - disc.y) <= disc.r + 0.75) { inN++; inMax = Math.max(inMax, d); } else { outN++; outMax = Math.max(outMax, d); }
      }
      probe = { inN, outN, inMax, outMax, disc: [disc.x, disc.y, disc.r] };
    }
    // what the words cost the theme: their fonts, the fixed sets' images, the labels' panels
    const wsz = { fonts: Object.values(b.fonts).map((F) => F.w + 'x' + F.h + (F.bpp === 3 ? ' colour, halo ' + F.halo : ' coverage') + ': ' + F.bytes + ' B'),
      picks: b.els.filter((e) => CLS(e) === 8 && b.texts[e.slot] && b.texts[e.slot].kind === 1).map((e) => e.n_frames + 'x' + e.w + 'x' + e.h + ': ' + Array.from({ length: e.n_frames }, (_, k) => b.spr[e.frame0 + k].size).reduce((p, q) => p + q, 0) + ' B'),
      labels: b.els.filter((e) => CLS(e) === 8 && b.texts[e.slot] && b.texts[e.slot].kind === 2).map((e) => e.w + 'x' + e.h + (e.span ? ' arc' : '') + ': panel ' + b.spr[e.frame0].size + ' B + plane ' + e.w * e.h * 3 + ' B'),
      panels: b.els.filter((e) => CLS(e) === 8 && b.texts[e.slot] && b.texts[e.slot].kind === 2).map((e) => b.spr[e.frame0].size) };
    /* v1.9.5: the glass plane as it was baked (slot 1, the OS's glass): its mean alpha down the
     * column band x 213..253 row by row, and how many of its texels carry any alpha at all, so
     * the suite can see CRT lines and an overlay IN the bake rather than trust the editor */
    const glassEl = b.els.find((e) => CLS(e) === 3 && (e.slot & 0xffff) === 1);
    let glass = null;
    if (glassEl) {
      const g = b.sprite(glassEl.frame0), prof = [];
      let inked = 0;
      for (let i = 0; i < g.alpha.length; i++) if (g.alpha[i] > 2) inked++;
      for (let y = 0; y < g.h; y++) { let t = 0; for (let x = 213; x < 253; x++) t += g.alpha[y * g.w + x]; prof.push(Math.round(t / 40)); }
      glass = { w: g.w, h: g.h, inked, prof, bytes: b.spr[glassEl.frame0].size };
    }
    return { name: c.name, words: wsz, handOrder: (fc.handOrder || []).slice(), hands: (fc.hands || []).length, stats: cmp.stats, unposed: painted.unposed, artSize: b.artSize, lost: (fc.artLost || []).map((l) => l.id),
             probe, glass, rows: inkMargins(b), shadows: shadowRows(b), sheet: sheet(c.name, eng, painted.codes, cmp.diff, cmp.stats) };
  }

  (async () => {
    const fams = ['700 31px "Cormorant Garamond"', 'italic 600 30px "Cormorant Garamond"', '600 40px "IBM Plex Sans"', '500 21px "IBM Plex Sans"', 'italic 600 30px "IBM Plex Sans"'];
    try { await Promise.race([Promise.all(fams.map((f) => document.fonts.load(f))), wait(4000)]); } catch (e) { /* fallback faces */ }
    IT.ready = true;
    const job = await (await fetch('/cases')).json(), when = new Date(job.when[0], job.when[1], job.when[2], job.when[3], job.when[4], job.when[5]);
    const out = [];
    for (const c of job.cases) {
      try { out.push(await one(c, when)); } catch (e) { out.push({ name: c.name, error: String(e && e.stack || e) }); }
    }
    await post('/done', JSON.stringify(out));
  })().catch((e) => post('/done', JSON.stringify([{ name: '(page)', error: String(e && e.stack || e) }])));
})();
