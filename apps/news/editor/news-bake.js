/* news-bake.js — the news app's theme, from a design to an .orbtheme (docs/news-app.md §7).
 *
 * A design names what apps/news/main.c and layout.c draw on a theme: the plate (a gradient, one
 * colour or a picture, and the scope's two range rings), the masthead (its word, face and colours,
 * and the rule under it), the headlines (a face, the size for 3 and 5 on the glass and the size
 * for 10), the source and age lines, the summary card (its face and colour, and its rule), the
 * footer, and the accent the selection wears. The bake turns that into the rows main.c finds:
 *
 *   - the plate, the whole glass;
 *   - a font for every (face, size, colour) a label tone names, ASCII, its glyphs measured exactly
 *     as the OS measures them (main/stage/orb_label.c orb_font_measure). Fonts are numbered in
 *     the order Scope and Paper always had them (headline, its accent, the small face and its
 *     accent, quiet, warning, the masthead), then any the design adds (the selected source line,
 *     the summary, the footer and its warning) when they differ from those;
 *   - a label for every block layout.h numbers (slots 0..27), baked at the top of the glass and
 *     posed by the app; and, when the summary's font is not the headlines', four labels of its own
 *     at 31..34 (main.c CARRY0), which carry it in place of the headline labels;
 *   - the selection's dot (28), the card's rule (29) and the masthead's (30);
 *   - the values: layout 1, the labels' padding then each of layout.h's six faces' line height
 *     and 95 advances; layout 2 when the masthead is not the app's own word, that word after them.
 *
 * Where a design is one of the hand-baked looks' (DejaVu at their sizes, a gradient plate), the
 * bake draws from news-art.js, which make_art.py drew with Pillow as the hand bake did, and
 * shrinks with a copy of Pillow's own LANCZOS, so a template is the hand-baked theme pixel for
 * pixel. Anything else the browser draws. Also here, pure and node-testable: the design's model
 * (presets, complete, check), the layout (a port of layout.c and text.c), the values, the label
 * plan and its PSRAM, and the label compositor the preview draws with (orb_label_compose). */
(function (root) {
  'use strict';
  var A = function () { return root.NewsArt; };
  var SCHEMA = 1, G = 466, CX = 233, PAD = 2, NONE = 15, TRACK = 1;
  var VALUES_VER = 1, VALUES_VER2 = 2, MAST_MAX = 24;
  var BOX_W = 404, SHORT_W = 300, TITLE_W = 240, COUNT_W = 160;     // layout.h's widths plus the padding
  var MARK_SLOT = 28, RULE_SLOT = 29, MAST_SLOT = 30, CARRY0 = 31, CARRY_N = 4, CARRY_LINES = 4, BODY_LINES = 12;
  // words.h W_TITLE: the app's own masthead. A design that keeps it bakes layout 1, as the hand bake did.
  var APP_TITLE = 'News';
  var OWN_FONT_MAX_BYTES = 2 * 1024 * 1024, OWN_FONTS_MAX = 4, OWN_NAME_MAX = 40, PICTURE_MAX = 1024;
  var SIZES = { head: [12, 28], small: [9, 20], meta: [9, 20], title: [16, 40], card: [10, 24], foot: [9, 20] };

  /* ---- faces ---- */
  // DejaVu, the hand-baked looks' own (news-fonts.js), then the runtime's library (fonts@1)
  var DEJAVU = ['DejaVu Sans', 'DejaVu Serif'];
  var LIBRARY = ['Inter', 'IBM Plex Sans', 'IBM Plex Mono', 'Newsreader', 'Playfair Display', 'Bodoni Moda', 'Cormorant Garamond',
    'DM Serif Display', 'Abril Fatface', 'Montserrat', 'Manrope', 'Poppins', 'Jost', 'Space Grotesk', 'Space Mono', 'Oswald',
    'Barlow Condensed', 'Bebas Neue', 'Big Shoulders Display', 'Syne', 'Unbounded', 'Orbitron', 'Michroma', 'Audiowide',
    'Righteous', 'Cinzel', 'Special Elite', 'UnifrakturMaguntia', 'Lobster', 'Pacifico', 'Shrikhand', 'VT323', 'Silkscreen',
    'Press Start 2P', 'Major Mono Display'];
  var FACES = DEJAVU.concat(LIBRARY);
  var OWN_KEY = /^own[0-9a-f]{8}$/;
  var isOwn = function (k) { return typeof k === 'string' && OWN_KEY.test(k); };
  var OWN = {};          // key -> {key, name, family, ready, failed}
  function cssFamily(face) {
    if (isOwn(face)) return '"OrbOwn-' + face.slice(3) + '"';
    if (DEJAVU.indexOf(face) >= 0) return '"News ' + face + '"';
    return '"' + face + '"';
  }
  var faceKnown = function (f) { return FACES.indexOf(f) >= 0 || (isOwn(f) && !!OWN[f] && !OWN[f].failed); };

  /* ---- the author's own fonts (as the clock editor takes them, watch-engine.js ownFontAdd): a
   * font file is untrusted. It is held to OWN_FONT_MAX_BYTES, its magic bytes must name a WOFF2,
   * WOFF, TrueType or OpenType font (the declared type is never believed: the data URL is rebuilt
   * from the sniffed one), and it reaches the page only as bytes through FontFace. The name a menu
   * shows is the file's, cleaned of control and bidi characters and capped. A design carries at
   * most OWN_FONTS_MAX, as `fonts` ({id, name, dataUrl}); the bake draws with them, and the orb
   * gets only the glyphs. A key is 'own' + the bytes' FNV identity: the same file, the same font. */
  function fontSniff(u8) {
    if (!u8 || u8.length < 12) return null;
    var t = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
    if (t === 'wOF2') return 'font/woff2';
    if (t === 'wOFF') return 'font/woff';
    if (t === 'OTTO') return 'font/otf';
    if ((u8[0] === 0 && u8[1] === 1 && u8[2] === 0 && u8[3] === 0) || t === 'true') return 'font/ttf';
    return null;
  }
  function nameClean(s) {
    var t = Array.from(String(s == null ? '' : s).replace(/\.(woff2?|ttf|otf)$/i, '').replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\p{Co}\p{Cn}]/gu, '').replace(/\s+/g, ' ').trim());
    return t.length > OWN_NAME_MAX ? t.slice(0, OWN_NAME_MAX).join('').trim() + '\u2026' : t.join('');
  }
  function fnv(u8) { var h = 0x811c9dc5; for (var i = 0; i < u8.length; i++) { h ^= u8[i]; h = Math.imul(h, 0x01000193) >>> 0; } return ('0000000' + h.toString(16)).slice(-8); }
  function b64Of(u8) { var s = ''; for (var i = 0; i < u8.length; i += 32768) s += String.fromCharCode.apply(null, u8.subarray(i, i + 32768)); return btoa(s); }
  async function ownLoad(a, u8) {
    if (typeof FontFace !== 'function' || typeof document === 'undefined' || !document.fonts) return false;
    try {
      var ff = new FontFace(a.family, u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength));
      await ff.load(); document.fonts.add(ff); a.ready = true; return true;
    } catch (e) { a.failed = true; return false; }
  }
  // bytes in ({file} or {dataUrl, name}), {key, name, rec} or {error: words key, vars} out, never a throw
  async function ownAdd(src, used) {
    var u8 = null, fname = nameClean(src && (src.file ? src.file.name : src.name)) || '?';
    try {
      if (src && src.file) {
        if (src.file.size > OWN_FONT_MAX_BYTES) return { error: 'news.own.too-big', vars: { name: fname, kb: Math.round(src.file.size / 1024), max: OWN_FONT_MAX_BYTES / 1048576 } };
        u8 = new Uint8Array(await src.file.arrayBuffer());
      } else if (src && typeof src.dataUrl === 'string' && /^data:[^,]*;base64,/.test(src.dataUrl)) {
        if (src.dataUrl.length > OWN_FONT_MAX_BYTES * 1.4 + 64) return { error: 'news.own.too-big', vars: { name: fname, kb: Math.round(src.dataUrl.length * 3 / 4 / 1024), max: OWN_FONT_MAX_BYTES / 1048576 } };
        u8 = bytesOf(src.dataUrl.slice(src.dataUrl.indexOf(',') + 1));
      }
    } catch (e) { u8 = null; }
    if (!u8) return { error: 'news.own.unreadable', vars: { name: fname } };
    if (u8.length > OWN_FONT_MAX_BYTES) return { error: 'news.own.too-big', vars: { name: fname, kb: Math.round(u8.length / 1024), max: OWN_FONT_MAX_BYTES / 1048576 } };
    var mime = fontSniff(u8);
    if (!mime) return { error: 'news.own.not-a-font', vars: { name: fname } };
    var key = 'own' + fnv(u8), list = Array.isArray(used) ? used : [];
    if (!list.some(function (r) { return r && r.id === key; }) && list.length >= OWN_FONTS_MAX) return { error: 'news.own.cap', vars: { max: OWN_FONTS_MAX } };
    var rec = { id: key, name: fname, dataUrl: 'data:' + mime + ';base64,' + b64Of(u8) };
    if (OWN[key] && OWN[key].ready) return { key: key, name: OWN[key].name, rec: rec };
    var a = { key: key, name: fname, family: 'OrbOwn-' + key.slice(3), ready: false, failed: false };
    if (!(await ownLoad(a, u8))) return { error: 'news.own.refused', vars: { name: fname } };
    OWN[key] = a;
    return { key: key, name: fname, rec: rec };
  }
  // a design's own fonts back into this page: a record that is not a font this editor takes (too
  // big, a lying type, a key that is not its bytes', past the cap) is skipped; answers how many stand
  async function ownRestore(list) {
    var n = 0;
    var recs = (Array.isArray(list) ? list : []).slice(0, OWN_FONTS_MAX);
    for (var i = 0; i < recs.length; i++) {
      var r = recs[i];
      if (!r || !isOwn(r.id) || typeof r.dataUrl !== 'string' || r.dataUrl.length > OWN_FONT_MAX_BYTES * 1.4 + 64) continue;
      if (OWN[r.id] && OWN[r.id].ready) { n++; continue; }
      var u8 = null;
      try { u8 = bytesOf(r.dataUrl.slice(r.dataUrl.indexOf(',') + 1)); } catch (e) { u8 = null; }
      if (!u8 || !fontSniff(u8) || 'own' + fnv(u8) !== r.id) continue;
      var a = { key: r.id, name: nameClean(r.name) || r.id, family: 'OrbOwn-' + r.id.slice(3), ready: false, failed: false };
      if (await ownLoad(a, u8)) { OWN[r.id] = a; n++; }
    }
    return n;
  }

  /* ---- bytes ---- */
  function bytesOf(b64) {
    if (typeof Buffer !== 'undefined' && typeof window === 'undefined') return new Uint8Array(Buffer.from(b64, 'base64'));
    var s = atob(b64), u = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) u[i] = s.charCodeAt(i);
    return u;
  }
  async function inflate(b64) {
    var z = bytesOf(b64);
    if (typeof DecompressionStream === 'function' && typeof Response === 'function' && typeof Blob === 'function') {
      return new Uint8Array(await new Response(new Blob([z]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());
    }
    return new Uint8Array(require('zlib').inflateSync(Buffer.from(z)));
  }
  var memo = {};
  function once(key, make) { if (!memo[key]) memo[key] = Promise.resolve().then(make); return memo[key]; }
  var hex = function (c) { var n = parseInt(String(c).slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; };
  var isHex = function (c) { return typeof c === 'string' && /^#[0-9a-fA-F]{6}$/.test(c); };
  var clone = function (o) { return JSON.parse(JSON.stringify(o)); };

  /* ---- Pillow's LANCZOS (Resample.c, 8 bpc) and its premultiplied RGBA (Convert.c) ---- */
  var PREC = 22, HALF = 1 << (PREC - 1), ONE = 1 << PREC;
  function sinc(x) { if (x === 0) return 1; x = x * Math.PI; return Math.sin(x) / x; }
  function lanczos(x) { return -3 <= x && x < 3 ? sinc(x) * sinc(x / 3) : 0; }
  function coeffs(inSize, outSize) {
    var scale = inSize / outSize, fs = scale < 1 ? 1 : scale, support = 3 * fs, ksize = Math.ceil(support) * 2 + 1;
    var bounds = new Int32Array(outSize * 2), kk = new Int32Array(outSize * ksize), k = new Float64Array(ksize);
    for (var xx = 0; xx < outSize; xx++) {
      var center = (xx + 0.5) * scale, ww = 0, ss = 1 / fs, x;
      var xmin = Math.trunc(center - support + 0.5); if (xmin < 0) xmin = 0;
      var xmax = Math.trunc(center + support + 0.5); if (xmax > inSize) xmax = inSize;
      xmax -= xmin;
      for (x = 0; x < xmax; x++) { var w = lanczos((x + xmin - center + 0.5) * ss); k[x] = w; ww += w; }
      for (x = 0; x < xmax; x++) if (ww !== 0) k[x] /= ww;
      for (x = 0; x < ksize; x++) {
        var v = x < xmax ? k[x] : 0;
        kk[xx * ksize + x] = v < 0 ? Math.trunc(-0.5 + v * ONE) : Math.trunc(0.5 + v * ONE);
      }
      bounds[xx * 2] = xmin; bounds[xx * 2 + 1] = xmax;
    }
    return { bounds: bounds, kk: kk, ksize: ksize };
  }
  var clip8 = function (ss) { var v = Math.floor(ss / ONE); return v < 0 ? 0 : v > 255 ? 255 : v; };
  // an RGBA image (w x h) to (ow x oh), as PIL's Image.resize(LANCZOS) answers it
  function pilResize(src, w, h, ow, oh) {
    var n = w * h, pm = new Uint8Array(n * 4), i, c;
    for (i = 0; i < n; i++) {
      var a = src[i * 4 + 3];
      for (c = 0; c < 3; c++) { var t = src[i * 4 + c] * a + 128; pm[i * 4 + c] = ((t >> 8) + t) >> 8; }
      pm[i * 4 + 3] = a;
    }
    var H = coeffs(w, ow), V = coeffs(h, oh), mid = new Uint8Array(ow * h * 4), out = new Uint8Array(ow * oh * 4);
    for (var y = 0; y < h; y++) {
      for (var xx = 0; xx < ow; xx++) {
        var xmin = H.bounds[xx * 2], xmax = H.bounds[xx * 2 + 1], kb = xx * H.ksize;
        for (c = 0; c < 4; c++) {
          var ss = HALF;
          for (var x = 0; x < xmax; x++) ss += pm[(y * w + x + xmin) * 4 + c] * H.kk[kb + x];
          mid[(y * ow + xx) * 4 + c] = clip8(ss);
        }
      }
    }
    for (var yy = 0; yy < oh; yy++) {
      var ymin = V.bounds[yy * 2], ymax = V.bounds[yy * 2 + 1], vb = yy * V.ksize;
      for (var x2 = 0; x2 < ow; x2++) {
        for (c = 0; c < 4; c++) {
          var s2 = HALF;
          for (var yk = 0; yk < ymax; yk++) s2 += mid[((yk + ymin) * ow + x2) * 4 + c] * V.kk[vb + yk];
          out[(yy * ow + x2) * 4 + c] = clip8(s2);
        }
      }
    }
    for (i = 0; i < ow * oh; i++) {
      var al = out[i * 4 + 3];
      if (al === 255 || al === 0) continue;
      for (c = 0; c < 3; c++) { var u = Math.trunc((255 * out[i * 4 + c]) / al); out[i * 4 + c] = u > 255 ? 255 : u; }
    }
    return out;
  }

  /* ---- the design ---- */
  // the hand-baked looks (the retired apps/news/art/bake_theme.py LOOKS, as they were) and a plain start
  var PRESETS = {
    scope: { name: 'Scope',
      plate: { kind: 'gradient', centre: '#0E1613', rim: '#030605', picture: null, rings: true, ring: '#14281D' },
      masthead: { text: APP_TITLE, face: 'DejaVu Sans', bold: true, px: 28, top: '#B6FF9E', foot: '#4FD94A', rule: 'short', ruleColour: '#2A6A44' },
      head: { face: 'DejaVu Sans', bold: false, px: 17, small: 12, ink: '#E6F0EA', accent: '#7CFF6B' },
      meta: { face: 'DejaVu Sans', bold: false, px: 12, colour: '#8A9A90', warning: '#FFB23C' },
      card: { face: 'DejaVu Sans', bold: false, px: 17, ink: '#E6F0EA', rule: true, ruleColour: '#2A6A44' },
      footer: { face: 'DejaVu Sans', bold: false, px: 12, colour: '#8A9A90', warning: '#FFB23C' } },
    paper: { name: 'Paper',
      plate: { kind: 'gradient', centre: '#F6F0E1', rim: '#E4D9C0', picture: null, rings: false, ring: '#C9BC9C' },
      masthead: { text: APP_TITLE, face: 'DejaVu Serif', bold: true, px: 30, top: '#1E1B16', foot: '#1E1B16', rule: 'double', ruleColour: '#1E1B16' },
      head: { face: 'DejaVu Serif', bold: false, px: 17, small: 12, ink: '#1E1B16', accent: '#A3241B' },
      meta: { face: 'DejaVu Serif', bold: false, px: 12, colour: '#6E6455', warning: '#B85C00' },
      card: { face: 'DejaVu Serif', bold: false, px: 17, ink: '#1E1B16', rule: true, ruleColour: '#1E1B16' },
      footer: { face: 'DejaVu Serif', bold: false, px: 12, colour: '#6E6455', warning: '#B85C00' } },
    blank: { name: '',
      plate: { kind: 'flat', centre: '#101010', rim: '#101010', picture: null, rings: false, ring: '#2A2A2A' },
      masthead: { text: APP_TITLE, face: 'DejaVu Sans', bold: true, px: 28, top: '#F2F2F2', foot: '#F2F2F2', rule: 'none', ruleColour: '#5A5A5A' },
      head: { face: 'DejaVu Sans', bold: false, px: 17, small: 12, ink: '#EDEDED', accent: '#FFFFFF' },
      meta: { face: 'DejaVu Sans', bold: false, px: 12, colour: '#9A9A9A', warning: '#FFB23C' },
      card: { face: 'DejaVu Sans', bold: false, px: 17, ink: '#EDEDED', rule: false, ruleColour: '#5A5A5A' },
      footer: { face: 'DejaVu Sans', bold: false, px: 12, colour: '#9A9A9A', warning: '#FFB23C' } },
  };
  var STARTS = ['scope', 'paper'];
  var PARTS = ['plate', 'masthead', 'head', 'meta', 'card', 'footer'];
  function preset(k) { var d = clone(PRESETS[k] || PRESETS.scope); d.fonts = []; return d; }
  // a design opened from anywhere: every part present, every value in range (a gap takes Scope's)
  function complete(x) {
    var d = clone(x || {}), S = PRESETS.scope;
    PARTS.forEach(function (p) {
      if (!d[p] || typeof d[p] !== 'object' || Array.isArray(d[p])) d[p] = {};
      for (var k in S[p]) if (d[p][k] === undefined) d[p][k] = clone(S[p][k]);
    });
    if (typeof d.name !== 'string') d.name = '';
    if (!Array.isArray(d.fonts)) d.fonts = [];
    var clampPx = function (part, key, r) { var raw = d[part][key], v = typeof raw === 'number' || (typeof raw === 'string' && raw.trim()) ? Math.round(+raw) : NaN; d[part][key] = isFinite(v) ? Math.max(r[0], Math.min(r[1], v)) : S[part][key]; };
    clampPx('head', 'px', SIZES.head); clampPx('head', 'small', SIZES.small); clampPx('meta', 'px', SIZES.meta);
    clampPx('masthead', 'px', SIZES.title); clampPx('card', 'px', SIZES.card); clampPx('footer', 'px', SIZES.foot);
    ['head', 'meta', 'card', 'footer', 'masthead'].forEach(function (p) { d[p].bold = !!d[p].bold; });
    d.plate.rings = !!d.plate.rings; d.card.rule = !!d.card.rule;
    if (['gradient', 'flat', 'picture'].indexOf(d.plate.kind) < 0) d.plate.kind = 'gradient';
    if (['short', 'double', 'none'].indexOf(d.masthead.rule) < 0) d.masthead.rule = 'short';
    d.masthead.text = mastText(d.masthead.text);
    return d;
  }
  // the masthead's word as the app takes it: printable ASCII, 1..24 bytes (else the app's own)
  function mastText(t) {
    var s = String(t == null ? '' : t).replace(/[^\x20-\x7E]/g, '').replace(/\s+/g, ' ').trim().slice(0, MAST_MAX).trim();
    return s || APP_TITLE;
  }
  // why a design is not a news theme this editor can bake (a words key), or null
  function checkDesign(x) {
    if (!x || typeof x !== 'object') return 'news.check.not-news';
    for (var i = 0; i < PARTS.length; i++) if (!x[PARTS[i]] || typeof x[PARTS[i]] !== 'object') return 'news.check.not-news';
    var cols = [x.plate.centre, x.plate.rim, x.plate.ring, x.masthead.top, x.masthead.foot, x.masthead.ruleColour, x.head.ink, x.head.accent,
      x.meta.colour, x.meta.warning, x.card.ink, x.card.ruleColour, x.footer.colour, x.footer.warning];
    if (cols.some(function (c) { return c != null && !isHex(c); })) return 'news.check.colour';
    if (x.plate.picture != null && (typeof x.plate.picture !== 'string' || !/^data:image\//.test(x.plate.picture))) return 'news.check.picture';
    if (x.fonts != null && !Array.isArray(x.fonts)) return 'news.check.fonts';
    return null;
  }
  // a face a design names that this page cannot draw: the faces it falls back to (Scope's)
  function faceOf(f) { return faceKnown(f) ? f : 'DejaVu Sans'; }

  /* ---- the fonts the labels name ---- */
  var ROLE_ORDER = ['head', 'headA', 'small', 'smallA', 'metaQ', 'metaW', 'title', 'metaA', 'body', 'foot', 'footW'];
  function roles(d) {
    var H = d.head, M = d.meta, C = d.card, F = d.footer, T = d.masthead;
    var sp = function (o, px) { return { face: faceOf(o.face), bold: !!o.bold, px: px }; };
    return {
      head: [sp(H, H.px), H.ink, H.ink], headA: [sp(H, H.px), H.accent, H.accent],
      small: [sp(H, H.small), H.ink, H.ink], smallA: [sp(H, H.small), H.accent, H.accent],
      metaQ: [sp(M, M.px), M.colour, M.colour], metaW: [sp(M, M.px), M.warning, M.warning],
      title: [sp(T, T.px), T.top, T.foot || T.top],
      metaA: [sp(M, M.px), H.accent, H.accent], body: [sp(C, C.px), C.ink, C.ink],
      foot: [sp(F, F.px), F.colour, F.colour], footW: [sp(F, F.px), F.warning, F.warning],
    };
  }
  var specKey = function (s) { return s.face + '|' + (s.bold ? 1 : 0) + '|' + s.px; };
  var fontKey = function (r) { return specKey(r[0]) + '|' + String(r[1]).toUpperCase() + '|' + String(r[2]).toUpperCase(); };
  // the theme's fonts, deduplicated in the hand bake's order, and the slot each role takes
  function fontPlan(d) {
    var R = roles(d), fonts = [], slot = {}, seen = {};
    ROLE_ORDER.forEach(function (role) {
      var k = fontKey(R[role]);
      if (seen[k] == null) { seen[k] = fonts.length; fonts.push({ spec: R[role][0], top: R[role][1], foot: R[role][2], key: k }); }
      slot[role] = seen[k];
    });
    return { fonts: fonts, slot: slot, own: specKey(R.body[0]) !== specKey(R.head[0]) || fontKey(R.body) !== fontKey(R.head) };
  }
  // layout.h's six faces, by role: TITLE, HEAD, HEAD_S, META, BODY, FOOT
  var LAYOUT_ROLES = ['title', 'head', 'small', 'metaQ', 'body', 'foot'];

  /* ---- glyphs ---- */
  // the sheet's key for a spec (news-art.js), or null when the sheets do not hold it
  function sheetKey(s) {
    if (DEJAVU.indexOf(s.face) < 0) return null;
    var k = s.face + (s.bold ? ' Bold' : '') + '|' + s.px;
    return A() && A().sheets[k] ? k : null;
  }
  // a font's coverage: {w, h, space, cov (95 cells of w x h), adv (the OS's measure)}
  async function glyphs(s) {
    var sk = sheetKey(s);
    var g = sk ? await once('sheet:' + sk, async function () {
      var sh = A().sheets[sk];
      return { w: sh.w, h: sh.h, space: sh.space, cov: await inflate(sh.z) };
    }) : await once('draw:' + specKey(s), function () { return drawGlyphs(s); });
    if (!g.adv) g.adv = measure(g);
    return g;
  }
  // main/stage/orb_label.c orb_font_measure: the rightmost inked column, plus one, plus tracking
  function measure(g) {
    var adv = new Uint8Array(95), n = g.w * g.h;
    for (var gi = 0; gi < 95; gi++) {
      var right = -1, base = gi * n;
      for (var x = g.w - 1; x >= 0 && right < 0; x--)
        for (var y = 0; y < g.h; y++) if (g.cov[base + y * g.w + x]) { right = x; break; }
      var a = right < 0 ? g.space : right + 1 + TRACK;
      adv[gi] = a < 1 ? 1 : a > 255 ? 255 : a;
    }
    return adv;
  }
  async function loadFace(s) {
    if (typeof document === 'undefined' || !document.fonts) return;
    if (DEJAVU.indexOf(s.face) >= 0) await dejavuReady();
    try { await document.fonts.load((s.bold ? '700 ' : '400 ') + s.px + 'px ' + cssFamily(s.face), 'AaGg'); } catch (e) { /* the fallback face draws */ }
  }
  function dejavuReady() {
    return once('dejavu', async function () {
      var F = root.NewsFonts || {};
      if (typeof FontFace !== 'function' || !document.fonts) return;
      for (var i = 0; i < DEJAVU.length; i++) for (var b = 0; b < 2; b++) {
        var src = F[DEJAVU[i] + (b ? ' Bold' : '')];
        if (!src) continue;
        try {
          var ff = new FontFace('News ' + DEJAVU[i], bytesOf(src.slice(src.indexOf(',') + 1)).buffer, { weight: b ? '700' : '400' });
          await ff.load(); document.fonts.add(ff);
        } catch (e) { /* the face stays the browser's fallback */ }
      }
    });
  }
  // a face the sheets do not hold, drawn as the hand bake drew its fonts: each glyph's ink in a
  // cell of one size, from the cell's left edge, on a baseline every glyph shares
  async function drawGlyphs(s) {
    await loadFace(s);
    var font = (s.bold ? '700 ' : '400 ') + s.px + 'px ' + cssFamily(s.face) + ', sans-serif';
    var P = Math.ceil(s.px * 1.5) + 4, SW = P * 4, SH = P * 3;
    var cv = canvas(SW, SH), x = cv.getContext('2d', { willReadFrequently: true });
    x.font = font; x.textBaseline = 'alphabetic';
    var fm = x.measureText('Hg'), asc = Math.round(fm.fontBoundingBoxAscent || s.px * 0.93), desc = Math.round(fm.fontBoundingBoxDescent || s.px * 0.24);
    var ox = P, oy = P + asc, boxes = [], cells = [];
    for (var c = 0; c < 95; c++) {
      x.clearRect(0, 0, SW, SH); x.fillStyle = '#fff'; x.fillText(String.fromCharCode(32 + c), ox, oy);
      var px = x.getImageData(0, 0, SW, SH).data, l = SW, r = -1, t = SH, b = -1;
      for (var yy = 0; yy < SH; yy++) for (var xx = 0; xx < SW; xx++) if (px[(yy * SW + xx) * 4 + 3]) {
        if (xx < l) l = xx; if (xx > r) r = xx; if (yy < t) t = yy; if (yy > b) b = yy;
      }
      boxes.push(r >= l ? [l - ox, t - P, r + 1 - ox, b + 1 - P] : null);
      cells.push(px);
    }
    var inked = boxes.filter(Boolean);
    if (!inked.length) throw refusal('news.bake.no-glyphs', { face: s.face });
    var top = Math.min(0, Math.min.apply(null, inked.map(function (q) { return q[1]; })));
    var bottom = Math.max(asc + desc, Math.max.apply(null, inked.map(function (q) { return q[3]; })));
    var w = Math.max.apply(null, inked.map(function (q) { return q[2] - q[0]; })), h = bottom - top;
    var cov = new Uint8Array(95 * w * h);
    for (var gi = 0; gi < 95; gi++) {
      var q = boxes[gi]; if (!q) continue;
      var src = cells[gi];
      for (var y = 0; y < h; y++) for (var x2 = 0; x2 < w; x2++) {
        var sx = ox + q[0] + x2, sy = P + top + y;
        if (sx < 0 || sy < 0 || sx >= SW || sy >= SH) continue;
        cov[gi * w * h + y * w + x2] = src[(sy * SW + sx) * 4 + 3];
      }
    }
    var space = Math.max(1, Math.round(x.measureText(' ').width));
    return { w: w, h: h, space: space, cov: cov };
  }
  function canvas(w, h) {
    if (typeof OffscreenCanvas === 'function') return new OffscreenCanvas(w, h);
    var c = document.createElement('canvas'); c.width = w; c.height = h; return c;
  }
  // a glyph cell as the bake's plane: the font's colour, the glyph's coverage as alpha
  function cellPlane(g, gi, col) {
    var n = g.w * g.h, rgba = new Uint8Array(n * 4), c = hex(col);
    for (var i = 0; i < n; i++) { rgba[i * 4] = c[0]; rgba[i * 4 + 1] = c[1]; rgba[i * 4 + 2] = c[2]; rgba[i * 4 + 3] = g.cov[gi * n + i]; }
    return { w: g.w, h: g.h, rgba: rgba };
  }

  /* ---- the plate and the small rows ---- */
  async function plateMaps() {
    return once('plate', async function () {
      var P = A().plate;
      return { n: P.n, t: P.t, disc: await inflate(P.disc), ring: await inflate(P.ring) };
    });
  }
  // a picture, read once: its pixels drawn to cover the doubled glass
  async function pictureCover(url, n) {
    var im = await image(url), c = canvas(n, n), x = c.getContext('2d', { willReadFrequently: true });
    var w = im.naturalWidth || im.width, h = im.naturalHeight || im.height, k = Math.max(n / w, n / h);
    x.drawImage(im, (n - w * k) / 2, (n - h * k) / 2, w * k, h * k);
    return x.getImageData(0, 0, n, n).data;
  }
  function image(url) {
    return new Promise(function (ok, bad) {
      var im = new Image();
      im.onload = function () { ok(im); };
      im.onerror = function () { bad(refusal('news.bake.picture-unreadable')); };
      im.src = url;
    });
  }
  // the whole glass, RGBA 466 x 466: the hand bake's plate (the retired bake_theme.py plate())
  async function plateRGBA(d) {
    var M = await plateMaps(), n = M.n, P = d.plate, big = new Uint8Array(n * n * 4);
    var a = hex(P.centre), b = P.kind === 'flat' ? a : hex(P.rim), ring = hex(P.ring), lut = [];
    for (var v = 1; v < M.t.length; v++) {
      var t = M.t[v];
      lut[v] = [Math.trunc(a[0] + (b[0] - a[0]) * t), Math.trunc(a[1] + (b[1] - a[1]) * t), Math.trunc(a[2] + (b[2] - a[2]) * t)];
    }
    var pic = P.kind === 'picture' && P.picture ? await pictureCover(P.picture, n) : null;
    for (var i = 0; i < n * n; i++) {
      var dv = M.disc[i];
      if (!dv) continue;
      var c = lut[dv];
      if (pic) {                     // the picture over the middle's colour, inside the glass
        var pa = pic[i * 4 + 3] / 255;
        c = [Math.round(pic[i * 4] * pa + a[0] * (1 - pa)), Math.round(pic[i * 4 + 1] * pa + a[1] * (1 - pa)), Math.round(pic[i * 4 + 2] * pa + a[2] * (1 - pa))];
      }
      if (P.rings && M.ring[i]) c = ring;
      big[i * 4] = c[0]; big[i * 4 + 1] = c[1]; big[i * 4 + 2] = c[2]; big[i * 4 + 3] = 255;
    }
    return pilResize(big, n, n, G, G);
  }
  // the selection's dot: a disc drawn at four times its size, shrunk (the retired bake_theme.py dot())
  async function dotRGBA(col) {
    var D = A().dot, m = await once('dot', function () { return inflate(D.z); }), c = hex(col), big = new Uint8Array(D.n * D.n * 4);
    for (var i = 0; i < D.n * D.n; i++) if (m[i]) { big[i * 4] = c[0]; big[i * 4 + 1] = c[1]; big[i * 4 + 2] = c[2]; big[i * 4 + 3] = 255; }
    return { w: D.d, h: D.d, rgba: pilResize(big, D.n, D.n, D.d, D.d) };
  }
  function solid(w, h, col, rows) {
    var rgba = new Uint8Array(w * h * 4), c = hex(col);
    for (var y = 0; y < h; y++) {
      if (rows && rows.indexOf(y) < 0) continue;
      for (var x = 0; x < w; x++) { var i = (y * w + x) * 4; rgba[i] = c[0]; rgba[i + 1] = c[1]; rgba[i + 2] = c[2]; rgba[i + 3] = 255; }
    }
    return { w: w, h: h, rgba: rgba };
  }
  // under the masthead: the scope's short rule, a newspaper's double rule, or none
  function mastRule(d) {
    var T = d.masthead;
    if (T.rule === 'short') return solid(120, 2, T.ruleColour);
    if (T.rule === 'double') return solid(240, 6, T.ruleColour, [0, 1, 5]);
    return null;
  }

  /* ---- the labels ---- */
  // every label: slot, lines, box width and the fonts its four tones name (normal, accent,
  // warning, quiet), as main.c poses them; a box's PSRAM is w x h x 3 while the app shows
  function labelPlan(d, fp) {
    var s = fp.slot, out = [];
    for (var k = 0; k < 10; k++) out.push({ slot: k, lines: k < 3 ? 3 : k < 5 ? 2 : 1, w: BOX_W, tones: [s.head, s.headA, s.small, s.smallA] });
    for (k = 0; k < 10; k++) out.push({ slot: 10 + k, lines: 1, w: SHORT_W, tones: [s.metaQ, s.metaA, s.metaW, s.metaQ] });
    out.push({ slot: 20, lines: 1, w: TITLE_W, tones: [s.title, s.title, NONE, NONE] },
      { slot: 21, lines: 1, w: SHORT_W, tones: [s.foot, NONE, s.footW, s.foot] },
      { slot: 22, lines: 4, w: BOX_W, tones: [s.head, s.headA, NONE, NONE] },
      { slot: 23, lines: 1, w: SHORT_W, tones: [s.metaQ, NONE, NONE, s.metaQ] },
      { slot: 24, lines: fp.own ? CARRY_LINES : BODY_LINES, w: BOX_W, tones: [s.body, NONE, NONE, NONE] },
      { slot: 25, lines: 1, w: COUNT_W, tones: [s.foot, NONE, NONE, s.foot] },
      { slot: 26, lines: 2, w: BOX_W, tones: [s.head, NONE, NONE, NONE] },
      { slot: 27, lines: 3, w: BOX_W, tones: [s.metaQ, NONE, s.metaW, s.metaQ] });
    if (fp.own) for (k = 0; k < CARRY_N; k++) out.push({ slot: CARRY0 + k, lines: CARRY_LINES, w: BOX_W, tones: [s.body, NONE, NONE, NONE] });
    return out;
  }
  var toneStr = function (t) { return t.reduce(function (a, f, k) { return a + f * Math.pow(16, k); }, 0); };
  function labelBoxes(d, fp, gl) {
    return labelPlan(d, fp).map(function (L) {
      var lh = Math.max.apply(null, L.tones.filter(function (t) { return t !== NONE; }).map(function (t) { return gl[t].h; }));
      return Object.assign({}, L, { x: CX - (L.w >> 1), h: L.lines * lh + 2 * PAD, str: toneStr(L.tones) });
    });
  }

  /* ---- the values ---- */
  function valuesOf(d, fp, gl) {
    var two = d.masthead.text !== APP_TITLE, b = [PAD, LAYOUT_ROLES.length];
    LAYOUT_ROLES.forEach(function (role) {
      var g = gl[fp.slot[role]];
      if (g.h > 255) throw refusal('news.bake.font-too-big');
      b.push(g.h); for (var i = 0; i < 95; i++) b.push(g.adv[i]);
    });
    if (two) { var t = d.masthead.text; b.push(t.length); for (var j = 0; j < t.length; j++) b.push(t.charCodeAt(j)); }
    return { bytes: new Uint8Array(b), ver: two ? VALUES_VER2 : VALUES_VER };
  }
  // the faces as layout.c takes them, from the values
  function facesOf(vals) {
    var v = vals.bytes, f = [];
    for (var k = 0; k < 6; k++) f.push({ lh: v[2 + 96 * k], adv: v.subarray(2 + 96 * k + 1, 2 + 96 * (k + 1)) });
    return { f: f, title: vals.ver === VALUES_VER2 ? String.fromCharCode.apply(null, v.subarray(579)) : null };
  }

  /* ---- the list's room: layout.c lays each ladder's stories from LIST_TOP, each taking its
   * headline's lines and a source line, and leaves off a story that would end below LIST_BOTTOM;
   * tools/host_news_test.py holds a theme to showing all 3, 5 or 10 however long the headlines.
   * Answers the ladders that would not, [{per, shown}] ---- */
  function listFit(fc) {
    var L = root.NewsLayout, out = [];
    L.LADDER.forEach(function (ld) {
      var hl = fc.f[ld.small ? 2 : 1].lh, ml = fc.f[3].lh, y = L.Y.LIST_TOP, shown = 0;
      for (var k = 0; k < ld.per; k++) {
        if (k) y += ld.small ? 0 : 4;
        if (y + ld.lines * hl + ml > L.Y.LIST_BOTTOM && k) break;
        y += ld.lines * hl + ml; shown++;
      }
      if (shown < ld.per) out.push({ per: ld.per, shown: shown });
    });
    return out;
  }

  /* ---- the fonts, built ---- */
  async function fontsOf(d) {
    var fp = fontPlan(d), gl = [];
    for (var i = 0; i < fp.fonts.length; i++) gl.push(await glyphs(fp.fonts[i].spec));
    return { fp: fp, gl: gl };
  }

  /* ---- a design, built: everything the bake and the preview draw from ---- */
  async function built(d) {
    if (d.fonts && d.fonts.length) await ownRestore(d.fonts);
    var F = await fontsOf(d), fp = F.fp, gl = F.gl;
    var fonts = fp.fonts.map(function (f, i) { return Object.assign({}, gl[i], { c0: hex(f.top), c1: hex(f.foot), top: f.top, foot: f.foot }); });
    var vals = valuesOf(d, fp, gl), boxes = labelBoxes(d, fp, gl), lab = {};
    boxes.forEach(function (b) { lab[b.slot] = b; });
    return { d: d, fp: fp, fonts: fonts, vals: vals, fc: facesOf(vals), boxes: boxes, lab: lab,
      plate: await plateRGBA(d), dot: await dotRGBA(d.head.accent), mast: mastRule(d), rule: d.card.rule ? solid(180, 2, d.card.ruleColour) : null };
  }
  // the label plane's PSRAM while the app shows (orb_stage.c: RGB565 and alpha, 3 bytes a pixel)
  var psramOf = function (b) { return b.boxes.reduce(function (n, L) { return n + L.w * L.h * 3; }, 0); };

  /* ---- the orb's words, as words.h spells them, for the preview's stories ---- */
  function orbWords() {
    var w = function (k, v) { var S = root.OrbStudio; return S && typeof S.words === 'function' ? S.words('news')(k, v) : k; };
    return { title: APP_TITLE, sep: w('news.orb.meta-sep'),
      count: function (i, n) { return w('news.orb.count', { i: i, n: n }); },
      age: function (s) { return s < 60 ? w('news.orb.age-now') : s < 3600 ? w('news.orb.age-min', { n: Math.floor(s / 60) }) : s < 86400 ? w('news.orb.age-hour', { n: Math.floor(s / 3600) }) : w('news.orb.age-day', { n: Math.min(999, Math.floor(s / 86400)) }); },
      w: w };
  }
  // the bundled stories (the words file's news.sample.*), each with its age said
  function samples() {
    var W = orbWords(), S = root.OrbStudio, has = S && typeof S.words === 'function' ? S.words('news').has : function () { return false; }, out = [];
    for (var i = 1; i <= 12 && has('news.sample.' + i + '.title'); i++) {
      var k = 'news.sample.' + i + '.', age = +W.w(k + 'age');
      out.push({ title: W.w(k + 'title'), sum: W.w(k + 'sum') + (has(k + 'sum2') ? W.w(k + 'sum2') : ''), src: W.w(k + 'src'), age: age, ageText: W.age(age) });
    }
    return out;
  }
  // a screen the app would draw: {kind: 'list'|'card'|'message', ladder, sel, top, foot, footTone, l1, l2, tone2}
  function screenOf(b, v, list) {
    var L = root.NewsLayout, W = orbWords(), fc = b.fc;
    if (v.kind === 'card') return L.nlCard(fc, W, list, v.sel || 0);
    if (v.kind === 'message') return L.nlMessage(fc, W, v.l1, v.l2, v.tone2 == null ? L.T.QUIET : v.tone2);
    var ladder = v.ladder || 0, sel = v.sel || 0, top = L.nlTop(sel, v.top || 0, list.length, ladder);
    return L.nlList(fc, W, list, sel, top, ladder, v.foot == null ? W.w('news.orb.updated', { t: '10:42' }) : v.foot, v.footTone == null ? L.T.QUIET : v.footTone);
  }
  // the glass as the orb shows that screen on this theme: RGBA 466 x 466
  function render(b, v, list, hidden) {
    var L = root.NewsLayout, s = screenOf(b, v, list || samples()), plan = L.stagePlan(s, b.fc, b.lab, PAD), rgba = new Uint8Array(b.plate);
    hidden = hidden || {};
    var over = function (p, cx, cy) {
      if (!p) return;
      var x0 = cx - (p.w >> 1), y0 = cy - (p.h >> 1);
      for (var y = 0; y < p.h; y++) for (var x = 0; x < p.w; x++) {
        var gx = x0 + x, gy = y0 + y, a = p.rgba[(y * p.w + x) * 4 + 3] / 255;
        if (!a || gx < 0 || gy < 0 || gx >= G || gy >= G) continue;
        var o = (gy * G + gx) * 4;
        for (var k = 0; k < 3; k++) rgba[o + k] = Math.round(p.rgba[(y * p.w + x) * 4 + k] * a + rgba[o + k] * (1 - a));
      }
    };
    if (!hidden.extras) {
      if (plan.extras.mast) over(b.mast, plan.extras.mast[0], plan.extras.mast[1]);
      if (plan.extras.rule) over(b.rule, plan.extras.rule[0], plan.extras.rule[1]);
      if (plan.extras.mark) over(b.dot, plan.extras.mark[0], plan.extras.mark[1]);
    }
    if (!hidden.words) plan.labels.forEach(function (it) {
      var box = b.lab[it.slot];
      if (!box) return;
      var t = box.tones[it.tone & 3], f = b.fonts[t === NONE ? box.tones[0] : t];
      L.compose(rgba, G, G, box.x, it.y, box.w, box.h, PAD, f, it.text);
    });
    return { rgba: rgba, screen: s, plan: plan };
  }

  /* ---- the bake ---- */
  // the bake's serial is its content (flights-bake.js serialOf): FNV-1a over the design document
  function serialOf(d, doc) {
    var bytes = doc && doc.length ? doc : new TextEncoder().encode(JSON.stringify(d)), h = 0x811c9dc5;
    for (var i = 0; i < bytes.length; i++) { h ^= bytes[i]; h = Math.imul(h, 0x01000193) >>> 0; }
    var tag = 'news-art:' + (A().version || '');
    for (var k = 0; k < tag.length; k++) { h ^= tag.charCodeAt(k) & 255; h = Math.imul(h, 0x01000193) >>> 0; }
    return h > 1 ? h : h + 2;
  }
  // the design baked: {bytes, meter, est, rows, psram, fonts}. o: {design (the document's bytes), serial, bakedS}
  async function bake(design, o) {
    o = o || {};
    var why = checkDesign(design);
    if (why) throw refusal(why);
    var d = complete(design);
    if (d.plate.kind === 'picture' && !d.plate.picture) throw refusal('news.bake.need-picture');
    var GB = root.GorbBake, S = GB.stage3({ dither: true }), AUX = GB.classId('aux'), TEXT = GB.classId('text');
    var b = await built(d), tall = listFit(b.fc);
    if (tall.length) throw refusal('news.bake.list-too-tall', tall[0]);
    S.row({ n: S.id(), 'class': GB.classId('plate'), slot: 0, x: 0, y: 0, w: G, h: G, order: 0, alpha: 255, n_frames: 1 },
      { w: G, h: G, rgba: b.plate }, false, true);
    b.fonts.forEach(function (f, i) {
      var planes = [];
      for (var g = 0; g < 95; g++) planes.push(cellPlane(f, g, f.top));
      S.font({ n: S.id(), 'class': TEXT, slot: i, x: 0, y: 0, w: f.w, h: f.h, order: 0, n_frames: 95,
        pivot_x: Math.min(f.space, f.w), pivot_y: TRACK }, planes, f.top, f.foot);
    });
    b.boxes.forEach(function (L) {
      S.label({ n: S.id(), 'class': AUX, slot: L.slot, kind: 2, src: GB.SOURCES.indexOf('text'), x: L.x, y: 0, w: L.w, h: L.h,
        pivot_x: L.w >> 1, pivot_y: L.h >> 1, order: 4, alpha: 255, n_frames: 1, str: L.str, radius: PAD, digit: 1, end: 0 }, null);
    });
    var still = function (slot, p, x, y) {
      S.row({ n: S.id(), 'class': AUX, slot: slot, x: x, y: y, w: p.w, h: p.h, pivot_x: p.w >> 1, pivot_y: p.h >> 1, order: 3,
        alpha: 255, n_frames: 1 }, p, true, true);
    };
    still(MARK_SLOT, b.dot, CX - 4, CX - 4);
    if (b.rule) still(RULE_SLOT, b.rule, CX - 90, CX - 1);
    if (b.mast) still(MAST_SLOT, b.mast, CX - (b.mast.w >> 1), CX - (b.mast.h >> 1));
    S.values(b.vals.bytes, b.vals.ver);
    var pic = render(b, { kind: 'list', ladder: 0, sel: 0 });
    S.preview({ plane: { w: 232, h: 232, rgba: pilResize(pic.rgba, G, G, 232, 232) }, x: 0, y: 0, order: 3 });
    var out = S.finish({ name: d.name || APP_TITLE, slug: 'news', serial: o.serial || serialOf(d, o.design), abi: GB.GEOM_ABI6,
      design: o.design || null, bakedS: o.bakedS != null ? o.bakedS : Math.floor(Date.now() / 1000) });
    return { bytes: out.bytes, meter: out.meter, est: out.est, rows: S.elements.length, psram: psramOf(b), fonts: b.fonts.length, carried: b.fp.own };
  }

  /* ---- the refusals ---- */
  function refusal(key, vars) {
    var S = root.OrbStudio, msg = S && typeof S.words === 'function' ? S.words('news')(key, vars) : key;
    var e = new Error(msg); e.code = key; return e;
  }

  root.NewsBake = {
    SCHEMA: SCHEMA, G: G, CX: CX, PAD: PAD, NONE: NONE, APP_TITLE: APP_TITLE, MAST_MAX: MAST_MAX, SIZES: SIZES,
    MARK_SLOT: MARK_SLOT, RULE_SLOT: RULE_SLOT, MAST_SLOT: MAST_SLOT, CARRY0: CARRY0, CARRY_N: CARRY_N,
    FACES: FACES, DEJAVU: DEJAVU, LIBRARY: LIBRARY, PRESETS: PRESETS, STARTS: STARTS, LAYOUT_ROLES: LAYOUT_ROLES,
    OWN: OWN, OWN_FONT_MAX_BYTES: OWN_FONT_MAX_BYTES, OWN_FONTS_MAX: OWN_FONTS_MAX, OWN_NAME_MAX: OWN_NAME_MAX, PICTURE_MAX: PICTURE_MAX,
    isOwn: isOwn, cssFamily: cssFamily, ownAdd: ownAdd, ownRestore: ownRestore, fontSniff: fontSniff, nameClean: nameClean, faceKnown: faceKnown, faceOf: faceOf,
    preset: preset, complete: complete, checkDesign: checkDesign, mastText: mastText,
    roles: roles, fontPlan: fontPlan, labelPlan: labelPlan, labelBoxes: labelBoxes, toneStr: toneStr,
    glyphs: glyphs, measure: measure, fontsOf: fontsOf, valuesOf: valuesOf, facesOf: facesOf, cellPlane: cellPlane,
    built: built, psramOf: psramOf, listFit: listFit, samples: samples, orbWords: orbWords, screenOf: screenOf, render: render, bake: bake, serialOf: serialOf,
    plateRGBA: plateRGBA, dotRGBA: dotRGBA, mastRule: mastRule, solid: solid, pilResize: pilResize,
    inflate: inflate, bytesOf: bytesOf, refusal: refusal, canvas: canvas, image: image, hex: hex, isHex: isHex,
  };
})(typeof window !== 'undefined' ? window : globalThis);
