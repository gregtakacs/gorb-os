/* theme@1/preview — how an editor shows the glass (theme-editor-kit-plan K3).
 *
 * Any app's editor gets, without carrying it:
 *   - OrbTheme.screen: the panel's physical facts (466 px across 1.75 in) and the true-size
 *     calibration, one number per browser (owner ruling, 2026-11-03: per browser, local
 *     data) shared by every app, set with a ruler or a bank card;
 *   - OrbTheme.view: the stage's views (Fit, 1:1, True size, Magnify), one function from
 *     the view to the stage box, the ruler and the captions, so they cannot disagree;
 *   - OrbTheme.panel: Panel and Split, the device's RGB565 blend of the app's layers
 *     through GorbBake's panel mirror (held to orb_gfx.c by headless-panel);
 *   - OrbTheme.ticker and OrbTheme.previewTime: the frame clock (with the slow mode) and
 *     the time the preview shows (live, a fixed pose, or an app's own mode).
 *
 * Plain JS, no React. The app draws its own layers; this decides how big, how they blend,
 * and when the next frame is due.
 */
(function (root) {
  'use strict';
  var OrbTheme = root.OrbTheme = root.OrbTheme || {};
  /* the kit's words (clock-bench-phase1-design §4.2), from ui@1/words.js, which loads first*/
  var Wd = function (key, vars) { var S = root.OrbStudio; return S && S.words ? S.words('kit')(key, vars) : '\u2039' + key + '\u203a'; };
  var W = 466;

  /* ---- the screen. A page cannot measure its own monitor: it knows css px, and a css
   * inch is 96 px only on a 96 dpi screen at 100 %. The calibration is the factor that
   * corrects it, and it describes the monitor, so it lives with the browser, never with
   * a design, a kit or the artwork. Storage can throw (file://, private mode): every
   * touch is guarded, and "calibrated" is what this page set or read, never assumed. */
  var screen = OrbTheme.screen = {
    PANEL: { px: W, inch: 1.75, cssInch: 96 },
    RULER_MM: 40,
    CARD_MM: [85.6, 53.98, 3.18],          // ISO/IEC 7810 ID-1: width, height, corner radius
    MIN: 0.5, MAX: 3,
    KEY: 'orb.screen.cal',
    LEGACY: ['wc.viewCal'],                 // the clock editor's key before K3: read once, carried over
  };
  screen.MM_PER_PX = (screen.PANEL.inch * 25.4) / screen.PANEL.px;
  // the panel's width as captions print it: 1.75 in is 44.45 mm, and toFixed(1) on the
  // float (44.4499…) would say 44.4
  screen.PANEL_MM = String(+(screen.PANEL.inch * 25.4).toFixed(2));
  screen.REAL_CSS = Math.round(screen.PANEL.inch * screen.PANEL.cssInch);
  screen.REAL_Z = screen.REAL_CSS / screen.PANEL.px;
  var ok = function (v) { return v >= screen.MIN && v <= screen.MAX; };
  screen.clamp = function (v) { return +Math.min(screen.MAX, Math.max(screen.MIN, +v || 1)).toFixed(4); };
  // {cal, set}: the stored factor, or 1 and set=false when this browser holds none
  screen.load = function () {
    try {
      var v = +root.localStorage.getItem(screen.KEY);
      if (ok(v)) return { cal: v, set: true };
      for (var i = 0; i < screen.LEGACY.length; i++) {
        var o = +root.localStorage.getItem(screen.LEGACY[i]);
        if (ok(o)) { try { root.localStorage.setItem(screen.KEY, String(o)); } catch (e) { /* kept for this page */ } return { cal: o, set: true }; }
      }
    } catch (e) { /* no storage: calibrate per page */ }
    return { cal: 1, set: false };
  };
  // the clamped factor, written to this browser when it can be
  screen.save = function (v) {
    var c = screen.clamp(v);
    try { root.localStorage.setItem(screen.KEY, String(c)); } catch (e) { /* this page only */ }
    return c;
  };
  // past 2× a 0.005 step moves the true-size face about 0.8 css px, finer than the stage shows
  screen.step = function (cal) { return cal > 2 ? 0.01 : 0.005; };
  screen.realCss = function (cal) { return Math.max(60, Math.round(screen.REAL_CSS * (cal > 0 ? cal : 1))); };
  screen.rulerPx = function (cal) { return Math.round((screen.RULER_MM / 25.4) * screen.PANEL.cssInch * (cal > 0 ? cal : 1)); };
  screen.screenInch = function (css, cal) { return css / (screen.PANEL.cssInch * (cal > 0 ? cal : 1)); };
  // the bank card's outline at true size, in css px
  screen.cardCss = function (cal) {
    var k = (screen.PANEL.cssInch * (cal > 0 ? cal : 1)) / 25.4;
    return { w: Math.round(screen.CARD_MM[0] * k), h: Math.round(screen.CARD_MM[1] * k), r: Math.round(screen.CARD_MM[2] * k) };
  };
  /* The two instruments. The ruler is drawn RULER_MM long and the user types what a real
   * ruler reads against it; the card outline is drawn at the card's size and the user
   * types how wide it really measures (or 0 when the card matches). Either solves the
   * factor outright. null when the reading is out of range. */
  screen.fromRuler = function (cal, mm) {
    var m = +mm;
    if (!(m >= 5 && m <= 300)) return null;
    return screen.clamp(cal * (screen.RULER_MM / m));
  };
  screen.fromCard = function (cal, measuredMm) {
    var m = +measuredMm;
    if (!(m >= 20 && m <= 400)) return null;
    return screen.clamp(cal * (screen.CARD_MM[0] / m));
  };

  /* ---- the stage's views. One number, the scale k, drives the box the canvas sits in,
   * the ruler and the captions, so none can disagree with another. Past 466 css px the box
   * stops growing and the frame scrolls through it: every layer is drawn at 466 px, so a
   * bigger view enlarges the artwork without inventing detail. */
  OrbTheme.VIEWS = [
    ['fit', Wd('preview.fit'), Wd('preview.the-whole-face-as-large-as-the-stage')],
    ['full', '1:1', Wd('preview.the-artwork-at-its-own-466-px-one')],
    ['true', Wd('preview.true-size'), Wd('preview.the-face-at-the-size-the-panel')],
    ['zoom', Wd('preview.magnify'), Wd('preview.scroll-a-bigger-frame-through-the')],
  ];
  OrbTheme.ZOOMS = [1.5, 2, 3, 4];
  OrbTheme.viewK = function (s) {
    if (s.view === 'fit') return (+s.fitPx || W) / W;
    if (s.view === 'full') return 1;
    if (s.view === 'zoom') return Math.min(4, Math.max(1, +s.zoom || 2));
    return screen.REAL_Z * (s.cal > 0 ? s.cal : 1);
  };
  // s: {view, zoom, fitPx, cal, calibrated}
  OrbTheme.view = function (s) {
    var cal = s.cal > 0 ? s.cal : 1, k = OrbTheme.viewK(s), v = s.view;
    var css = v === 'true' ? screen.realCss(cal) : Math.max(60, Math.round(W * k)), inch = screen.screenInch(css, cal);
    var zoomed = v === 'zoom' || css > W;
    var ring = Math.max(3, Math.min(12, Math.round((12 * css) / W)));
    var mm = screen.RULER_MM, mmPanel = screen.PANEL_MM, ticks = [];
    for (var i = 0; i <= mm; i++) ticks.push({ left: (i / mm) * 100, h: i % 10 === 0 ? 14 : i % 5 === 0 ? 10 : 6, op: i % 5 === 0 ? '0.9' : '0.45', lab: i % 10 === 0 ? String(i) : '' });
    return {
      k: k, css: css, win: zoomed ? W : css, zoomed: zoomed, ring: ring, flow: zoomed ? 'auto' : 'hidden', inch: inch,
      tag: (v === 'fit' ? Wd('preview.fit-value', { value: k.toFixed(2) }) : (v === 'full' ? Wd('preview.1-1-466-px') : (v === 'true' ? Wd('preview.true-size-value-in', { value: inch.toFixed(2) }) : Wd('preview.k-scroll-to-pan', { k: k })))),
      // the ruler belongs to true size only: the others magnify the artwork, and a physical
      // claim drawn there would be a claim about the zoom, not the orb
      showRuler: v === 'true', rulerPx: screen.rulerPx(cal), rulerMm: mm, rulerTicks: ticks, card: screen.cardCss(cal),
      calText: Wd('preview.value-cssinch-css-px-per-screen-in', { value: cal.toFixed(3), cssinch: Math.round(screen.PANEL.cssInch * cal) }),
      text: (v === 'fit' ? Wd('preview.fitted-to-the-stage-value-the', { value: k.toFixed(2), valuex: inch.toFixed(2), valuey: screen.MM_PER_PX.toFixed(4) }) : (v === 'full' ? Wd('preview.shown-at-the-artwork-s-own-scale', { value: inch.toFixed(2), valuex: (inch / screen.PANEL.inch).toFixed(1), valuey: screen.MM_PER_PX.toFixed(4) }) : (v === 'zoom' ? Wd('preview.magnified-value-the-frame-is-drawn', { value: k.toFixed(2), valuex: screen.MM_PER_PX.toFixed(4) }) : s.calibrated
            ? Wd('preview.true-size-calibrated', { inch: inch.toFixed(2), panel: mmPanel, mm: screen.MM_PER_PX.toFixed(4) })
            // uncalibrated, 168 px is only an assumption: say so, and point at the fix
            : Wd('preview.true-size-uncalibrated', { inch: inch.toFixed(2), mm: screen.MM_PER_PX.toFixed(4) })))),
    };
  };

  /* ---- Panel and Split. layers: the app's stage split the way the device stacks it, as
   * RGBA pixel arrays at 466×466: {under, live: [{px, still}], top, keep}. under is the
   * plate (stored RGB565, dithered), live the moving rows bottom first (truncated sprites;
   * a still row dithered, as the bake ships it), top the glass and case (dithered), keep
   * an optional per-texel mask of plate texels the bake leaves undithered. In Split the
   * design pixels already on the canvas keep the right of the wipe. */
  /* As the Orb shows it (owner, 2026-11-29, restoring the Clock Bench prototype's "the Orb's way";
   * clock-yes-items-design Q13 as amended): the orb's glass shows colours brighter than a monitor
   * does, so Panel shows the device's RGB565 blend with Orb Studio's fixed look on top, the CSS
   * filter saturate(1.28) contrast(1.06) brightness(1.03) done here in sRGB with the same maths
   * (each step clamped, as the browser clamps between filter functions). No sliders, nothing
   * stored: it is the same for everyone. Display only: the codes, the bake and every check that
   * reads them are untouched. Alpha is left as it is. */
  OrbTheme.ORB_WAY = { saturate: 1.28, contrast: 1.06, brightness: 1.03 };
  OrbTheme.orbWay = function (px) {
    var s = OrbTheme.ORB_WAY.saturate, c = OrbTheme.ORB_WAY.contrast, b = OrbTheme.ORB_WAY.brightness;
    var m00 = 0.213 + 0.787 * s, m01 = 0.715 - 0.715 * s, m02 = 0.072 - 0.072 * s;
    var m10 = 0.213 - 0.213 * s, m11 = 0.715 + 0.285 * s, m12 = 0.072 - 0.072 * s;
    var m20 = 0.213 - 0.213 * s, m21 = 0.715 - 0.715 * s, m22 = 0.072 + 0.928 * s;
    var lut = new Uint8ClampedArray(256);            /* contrast then brightness, on a clamped 0..1 */
    for (var v = 0; v < 256; v++) {
      var k = Math.min(1, Math.max(0, (v / 255 - 0.5) * c + 0.5));
      lut[v] = Math.round(Math.min(1, k * b) * 255);
    }
    for (var i = 0; i < px.length; i += 4) {
      var r = px[i], g = px[i + 1], bl = px[i + 2];
      var r2 = m00 * r + m01 * g + m02 * bl, g2 = m10 * r + m11 * g + m12 * bl, b2 = m20 * r + m21 * g + m22 * bl;
      px[i] = lut[r2 < 0 ? 0 : r2 > 255 ? 255 : Math.round(r2)];
      px[i + 1] = lut[g2 < 0 ? 0 : g2 > 255 ? 255 : Math.round(g2)];
      px[i + 2] = lut[b2 < 0 ? 0 : b2 > 255 ? 255 : Math.round(b2)];
    }
    return px;
  };
  OrbTheme.panel = function (ctx, layers, opts) {
    var G = root.GorbBake;
    if (!G || !G.panelPlate) return false;
    opts = opts || {};
    var codes = G.panelPlate(layers.under, W, W, true);
    if (layers.keep) {
      var tr = G.panelPlate(layers.under, W, W, false);
      for (var p = 0; p < layers.keep.length; p++) if (layers.keep[p]) codes[p] = tr[p];
    }
    (layers.live || []).forEach(function (l) { G.panelLayer(codes, W, l.px, W, W, { dither: !!l.still }); });
    if (layers.top) G.panelLayer(codes, W, layers.top, W, W, { dither: true });
    var img = ctx.createImageData(W, W);
    G.panelRGBA(codes, img.data);
    OrbTheme.orbWay(img.data);
    if (opts.mode === 'compare') {
      var w = Math.max(0, Math.min(W, opts.wipe | 0));
      if (w > 0) ctx.putImageData(img, 0, 0, 0, 0, w, W);
      ctx.save(); ctx.strokeStyle = 'rgba(88,166,255,.9)'; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(w + 0.5, 0); ctx.lineTo(w + 0.5, W); ctx.stroke(); ctx.restore();
    } else ctx.putImageData(img, 0, 0);
    return true;
  };
  OrbTheme.RENDERS = [
    ['design', Wd('preview.design'), Wd('preview.the-artwork-as-the-editor-draws-it-8')],
    ['panel', Wd('preview.panel'), Wd('preview.rgb565-what-the-orb-will-show-the')],
    ['compare', Wd('preview.split'), Wd('preview.panel-on-the-left-of-the-split')],
  ];

  /* ---- the frame clock. fps() is read at each start, so an editor that re-prices its
   * pace calls start() again; slow plays at a fifth of it. Returns the running ticker. */
  OrbTheme.ticker = function (fps, slow, onTick) {
    var F = Math.max(1, +fps || 1), id = setInterval(onTick, slow ? 1000 / Math.max(1, F / 5) : 1000 / F);
    return { stop: function () { clearInterval(id); }, fps: F, slow: !!slow };
  };
  /* The time the preview shows: 'live' is now, 'pose' the picture pose (10:09:36, the
   * hands' most legible spread), and any other mode is the app's own (modes[mode](now)). */
  OrbTheme.previewTime = function (mode, modes) {
    var d = new Date();
    if (mode === 'pose') { d.setHours(10, 9, 36, 0); return d; }
    if (mode && mode !== 'live' && modes && typeof modes[mode] === 'function') return modes[mode](d);
    return d;
  };
})(typeof window !== 'undefined' ? window : globalThis);
