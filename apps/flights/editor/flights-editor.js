/* flights-editor.js: the flight tracker's part of its theme editor (flight-tracker-design
 * §12, §12.5; theme-editor-kit-plan §8, E3).
 *
 * Orb Manager owns the page (host@1): the start step, the library, import, the Render step,
 * the stage with its frame clock, Design, Panel and Split and its controls, Reset, the fit,
 * history and the send. What is the tracker's is here, registered with OrbHost: the design
 * and its fields, the parts list, and the preview's simulated traffic under the turning arm,
 * on the owner's own home map at the toolbar's range. */
(function (root) {
  'use strict';
  var T = root.OrbTheme, B = root.FlightsBake, M = root.FlightsMap;
  var word = function (hub, web) { return T && T.hostText ? T.hostText(hub, web) : hub; };
  var A = function () { return root.FlightsArt; };
  /* Every word a person can read here is in the flights words file under flights.*: heads,
   * labels, captions, notes, refusals and the preview's sentence. editor.json loads
   * flights-words.en.js before this file, so a lookup is safe even in a table built at load.
   * Nothing here is a sentence, so the plain lookups are the whole adapter (kit-text-in-file
   * rules 1 and 2), and a key the words file forgot says so out loud (‹flights.x.y›).
   * FWN() pairs a row's own key with the caption the words file gives it: the ids stay where the
   * drawing needs them, the words come from the file, and every key is asked for by name so the
   * file holds no entry this editor never asks for. */
  /* The words file, read by hand: only for a tool that pulls this file in without the kit, and
   * only what the kit's own lookup does for these entries (ui@1/words.js) since nothing here is
   * plural and nothing here carries a site's own text. A key the file forgot says so out loud. */
  var raw = function (key) {
    var f = root.OrbData && root.OrbData['words:flights@en'];
    return f && Object.prototype.hasOwnProperty.call(f, key) ? f[key] : null;
  };
  var filled = function (text, vars) {
    return typeof text !== 'string' || !vars ? text
      : text.replace(/\{([a-z0-9_]+)\}/g, function (m, n) { return vars[n] == null ? '' : String(vars[n]); });
  };
  var saidBy = function (key, vars) {
    var e = raw(key);
    return e && typeof e.text === 'string' ? filled(e.text, vars) : '\u2039' + key + '\u203a';
  };
  var FW = function (key, vars) {
    var S = root.OrbStudio;
    return S && typeof S.words === 'function' ? S.words('flights')(key, vars) : saidBy(key, vars);
  };
  var FWh = function (key) {
    var S = root.OrbStudio, e;
    if (S && typeof S.words === 'function') return S.words('flights').hint(key);
    e = raw(key);
    return e && typeof e.hint === 'string' ? e.hint : '';
  };
  // a row's label as the kit takes it: its key, its text, its hint as the row's tip
  var FWL = function (key) {
    var S = root.OrbStudio;
    if (S && typeof S.words === 'function') return S.words('flights').label(key);
    return { key: key, text: saidBy(key), hint: FWh(key), tag: '' };
  };
  // a section head: its key rides along so a translation reaches it, and no tip, which a head
  // has never worn
  var FWK = function (key) { return { key: key, text: FW(key), hint: '', tag: '' }; };
  // a row that keeps its own key while its caption comes from another entry (the ground's two
  // colours are named for what they are on it, Enamel on brass and Paper on a chart), so the
  // depth table places the row whatever it is called
  var FWN = function (key, nameKey) { return { key: key, text: cap(nameKey), hint: '', tag: '' }; };
  /* The words file is what all those keys name, and with no table every one of them draws as
   * ‹flights.…›, the kit's mark for a hole. The editor's editor.json always loads
   * flights-words.en.js before this file, and a browser has no require to reach a sibling of
   * its own; this is only for the tools that pull this single file in on its own, the kit's
   * pickers suite, which reads the rows built here against what the kit drew before the words
   * moved into files (the Makefile's kit text check, Makefile:171). Borrowing the file there
   * keeps those rows drawing the plain English they always drew; nothing on the page changes,
   * and a key the words file itself forgot still shows ‹flights.…›, which is the point. */
  if (typeof require === 'function' && typeof module !== 'undefined' && module &&
    !(root.OrbData && root.OrbData['words:flights@en'])) {
    try {
      // the file's one statement writes window.OrbData, and a node tool that pulls this file in
      // to read its rows has no window: give it the global under that name for the load
      if (typeof window === 'undefined') root.window = root;
      require('./flights-words.en.js');
    } catch (e) { /* nothing on a disk to borrow */ }
  }

  /* A table's entry is the words file's key, or the text itself where no key could say it (the
   * scope's figure sets are letter groups: 'N E S W'). One lookup, at the row: read a caption
   * twice and the second pass takes the English for a key and draws ‹With the rose›. */
  function cap(k) { return typeof k === 'string' && k.indexOf('flights.') === 0 ? FW(k) : k; }

  /* The engines' own ids (flights-bake.js, flights-map.js) and the caption the words file gives
   * each one. A design stores the id, so the tables there stay code; what a person reads is here,
   * and every key is named so the words file holds nothing this editor never asks for. nm() pairs
   * an engine's ids with these captions in the engine's order. */
  var GROUND_NAMES = { scope: 'flights.ground.scope', chart: 'flights.ground.chart',
    sectional: 'flights.ground.sectional', brass: 'flights.ground.brass',
    blueprint: 'flights.ground.blueprint', galaxy: 'flights.ground.galaxy',
    colour: 'flights.ground.colour', image: 'flights.ground.image' };
  var LOOK_NAMES = { modern: 'flights.start.modern', paper: 'flights.start.paper',
    brass: 'flights.start.brass', blueprint: 'flights.start.blueprint',
    station: 'flights.start.station', celestial: 'flights.start.celestial',
    silver: 'flights.start.silver', sectional: 'flights.start.sectional' };
  var MAP_LOOKS = { hint: 'flights.map.look-hint', chart: 'flights.map.look-chart',
    drafting: 'flights.map.look-drafting' };
  var MAP_LOOK_NOTES = { hint: 'flights.map.look-note-hint', chart: 'flights.map.look-note-chart',
    drafting: 'flights.map.look-note-drafting' };
  var MAP_INKS = { water: 'flights.map.ink-water', river: 'flights.map.ink-river',
    urban: 'flights.map.ink-urban', road1: 'flights.map.ink-road1', road2: 'flights.map.ink-road2',
    airport: 'flights.map.ink-airport', runway: 'flights.map.ink-runway', town: 'flights.map.ink-town',
    border: 'flights.map.ink-border', names: 'flights.map.ink-names' };
  var MAP_LINES = { road1: 'flights.map.line-road1', road2: 'flights.map.line-road2',
    river: 'flights.map.line-river', border: 'flights.map.line-border', runway: 'flights.map.line-runway' };
  var MAP_SYMBOLS = { diamond: 'flights.map.symbol-diamond', diamondLine: 'flights.map.symbol-diamond-outline',
    ring: 'flights.map.symbol-ring', ticked: 'flights.map.symbol-ticked', square: 'flights.map.symbol-square',
    dot: 'flights.map.symbol-dot' };
  var MAP_LAKES = { big: 'flights.map.lakes-big', medium: 'flights.map.lakes-medium', all: 'flights.map.lakes-all' };
  var MAP_NAMES = { off: 'flights.map.names-off', few: 'flights.map.names-few',
    normal: 'flights.map.names-normal', many: 'flights.map.names-many' };
  var MAP_WATER = { all: 'flights.map.water-all', lakes: 'flights.map.water-lakes', off: 'flights.opt.none' };
  var MAP_ROADS = { motorways: 'flights.map.roads-motorways', main: 'flights.map.roads-main', off: 'flights.opt.none' };
  var MAP_AIRPORTS = { runways: 'flights.map.airports-runways', symbols: 'flights.map.airports-symbols', off: 'flights.opt.none' };
  var MAP_FIELDS = { airline: 'flights.map.fields-airline', all: 'flights.map.fields-all' };
  var MAP_WHICH = { cities: 'flights.map.which-cities', towns: 'flights.map.which-towns' };
  var DASHES = { solid: 'flights.opt.solid', long: 'flights.opt.dashed', short: 'flights.opt.short-dashes',
    dot: 'flights.opt.dotted', dashdot: 'flights.opt.dash-dot' };
  var HEADING_CUES = { none: 'flights.opt.none', trail: 'flights.opt.trail', arrow: 'flights.opt.arrow' };
  var MARK_NAMES = { ring: 'flights.opt.ring', dashed: 'flights.opt.dashed', double: 'flights.opt.double',
    brackets: 'flights.opt.brackets', crosshair: 'flights.opt.crosshair', diamond: 'flights.opt.diamond' };
  var FRAME_NAMES = { none: 'flights.frame.none', square: 'flights.frame.square', rounded: 'flights.frame.rounded',
    pill: 'flights.frame.pill', double: 'flights.frame.double', brass: 'flights.frame.brass',
    silver: 'flights.frame.silver', bronze: 'flights.frame.bronze', gold: 'flights.frame.gold',
    drafting: 'flights.frame.drafting', chart: 'flights.frame.chart', picture: 'flights.frame.picture' };
  var DOT_NAMES = { bands: 'flights.dots.bands', plain: 'flights.dots.plain', off: 'flights.dots.off' };
  // the altitude bands, in the order flights-art.js lists them: the manifest holds their colours,
  // the words file their names, and the design stores the seven by index
  var BAND_NAMES = ['flights.planes.band-ground', 'flights.planes.band-none', 'flights.planes.band-under-3k',
    'flights.planes.band-under-10k', 'flights.planes.band-under-20k', 'flights.planes.band-under-30k',
    'flights.planes.band-over-30k'];
  var TICK_NAMES = { line: 'flights.opt.lines', dot: 'flights.opt.dots', wedge: 'flights.opt.wedges' };
  var FIGURE_NAMES = { none: 'flights.opt.none', cardinal: 'N E S W', compass: 'N 30 60 E', degrees: '030 060', tens: '3 6 9' };
  var TOWN_NAMES = { dot: 'flights.opt.dot', ring: 'flights.opt.ring', square: 'flights.opt.square',
    squareLine: 'flights.opt.square-outline' };
  var PLACE_NAMES = { auto: 'flights.frames.place-auto', bottom: 'flights.frames.place-bottom', top: 'flights.frames.place-top' };
  function nm(ids, names) { return ids.map(function (id) { return [id, cap(names[id])]; }); }
  // the rows the tracker poses (arm, planes, rings, labels, the far dots) and, with a map,
  // its six names; an app seats CLK_ROW_MAX of them
  var G = 466, CX = 233, ROW_CAP = 64, CARD_MARGIN = 20;
  var liveRows = function (d) { return 1 + 15 + 2 + 4 + 1 + (d.planes.dots && d.planes.dots.show !== 'off' ? 9 : 0) + (d.map && d.map.on ? 6 : 0); };
  // main.c's ladder, nearest first (radar's four closest zooms, z11 to z8): the ring's reach in
  // km at a latitude (range_km_at); and a unit's km
  var RANGE_NAMES = [FW('flights.range.close'), FW('flights.range.city'), FW('flights.range.area'), FW('flights.range.local')], UNIT_KM = { km: 1, mi: 1.609344, nm: 1.852 };
  function rangeKm(lat, k) { return 156543.03392 * Math.cos((lat || 0) * Math.PI / 180) / Math.pow(2, 11 - k) * 184 / 1000; }
  var MODES = [['roam', FW('flights.mode.roam'), FWh('flights.mode.roam')],
    ['info', FW('flights.mode.info'), FWh('flights.mode.info')],
    ['alert', FW('flights.mode.alert'), FWh('flights.mode.alert')]];
  var BAND_OF = function (alt) {        // apps/flights/main.c band_of: the seven bands, ground first
    if (alt === 0) return 0; if (alt == null) return 1;
    return alt < 3000 ? 2 : alt < 10000 ? 3 : alt < 20000 ? 4 : alt < 30000 ? 5 : 6;
  };
  // main.c stack_key: the ground under everything, no altitude above it, then by feet
  var STACK = function (alt) { return alt === 0 ? -2 : alt == null ? -1 : alt; };
  // made-up traffic: [shape slot, altitude ft (0 ground, null none), range 0..1, bearing, track, callsign, type, px/s]
  var TRAFFIC = [[3, 34000, .82, 40, 130, 'UAL1532', 'B38M', 9], [4, 38000, .55, 300, 95, 'AAL31', 'B77W', 10], [3, 12000, .38, 140, 60, 'SWA2210', 'B737', 7],
    [0, 2500, .22, 230, 150, 'N4521K', 'C172', 4], [1, 8000, .66, 190, 280, 'ENY3301', 'E75L', 6], [2, 41000, .9, 110, 20, 'EJA512', 'C68A', 11],
    [5, 1200, .3, 330, 240, 'N911TH', 'EC35', 4], [6, null, .72, 270, 0, 'ADSB01', '', 5], [3, 0, .12, 80, 200, 'DAL88', 'A321', 1.5],
    [3, 26000, .48, 20, 110, 'FFT1290', 'A20N', 8], [4, 31000, .95, 210, 300, 'QTR731', 'A35K', 10], [1, 14000, .6, 60, 330, 'SKW4410', 'CRJ9', 6]];
  var SEL = 0, EMERGENCY = 6;
  /* the recorded scene's traffic (motion-preview-design.md): its own made-up flights, its words
   * flights.scene.* (no real airline, flight or route), faster than the preview's so a strip of
   * a few seconds shows them moving, and nobody squawking. [as TRAFFIC, with the words' keys in
   * place of the callsign and type] */
  var SCENE_TRAFFIC = [[3, 34000, .65, 285, 80, 'flights.scene.call-1', 'flights.scene.type-1', 30],
    [4, 38000, .7, 40, 170, 'flights.scene.call-2', 'flights.scene.type-2', 34], [3, 12000, .45, 140, 20, 'flights.scene.call-3', 'flights.scene.type-3', 30],
    [0, 2500, .25, 220, 150, 'flights.scene.call-4', 'flights.scene.type-4', 16], [1, 8000, .8, 200, 290, 'flights.scene.call-5', 'flights.scene.type-5', 26],
    [2, 41000, .9, 110, 340, 'flights.scene.call-6', 'flights.scene.type-6', 42], [5, 1200, .45, 250, 40, 'flights.scene.call-7', 'flights.scene.type-7', 14],
    [3, 26000, .85, 250, 20, 'flights.scene.call-8', 'flights.scene.type-8', 32], [1, 14000, .6, 170, 300, 'flights.scene.call-9', 'flights.scene.type-9', 28]];
  // the traffic a frame flies: the preview's, or the scene's {list, sel, em (-1: none), scene}
  var PREVIEW_SET = { list: TRAFFIC, sel: SEL, em: EMERGENCY, scene: false };
  function sceneSet() {
    return { list: SCENE_TRAFFIC.map(function (c) { return [c[0], c[1], c[2], c[3], c[4], FW(c[5]), FW(c[6]), c[7]]; }),
      sel: 0, em: -1, scene: true };
  }

  /* ---- the design ---- */
  var clone = function (o) { return JSON.parse(JSON.stringify(o)); };
  // a design opened from anywhere: every part present and in range, or why not
  function checkDesign(x) {
    if (!x || !x.scope || !x.arm || !x.planes || !x.words || !x.frames) return FW('flights.check.no-theme');
    if (!x.scope.ticks || !x.scope.labels || !x.scope.rings || !x.scope.home || !x.scope.cross || !x.scope.lubber) return FW('flights.check.scope-part');
    if (x.planes.family !== 'custom' && !A().families[x.planes.family]) return FW('flights.check.family') + x.planes.family + ')';
    if (!B.ARMS.some(function (a) { return a[0] === x.arm.kind; })) return FW('flights.check.arm');
    if (x.arm.picture != null && typeof x.arm.picture !== 'object') return FW('flights.arm.check-picture');
    if (x.arm.picture && x.arm.picture.image != null && (typeof x.arm.picture.image !== 'string' || !/^data:image\//.test(x.arm.picture.image))) return FW('flights.arm.check-picture');
    if (x.arm.picture && x.arm.picture.pivot != null && !(Array.isArray(x.arm.picture.pivot) && x.arm.picture.pivot.length === 2 && x.arm.picture.pivot.every(function (v) { return isFinite(+v); }))) return FW('flights.arm.check-pivot');
    if (!Array.isArray(x.planes.bands) || x.planes.bands.length !== 7) return FW('flights.check.bands');
    if (!x.frames.card) return FW('flights.check.card');
    return null;
  }
  // a picture read from a file, at most `max` px on its longer side (never past the 1024 the
  // shelf keeps art inside). Since S3b an SVG comes back as the text it arrived as: the kit
  // checks it against the design's rules and refuses the file here if it breaks one. And a
  // raster is drawn down to pixels. The studio kit does the work when it is on the page.
  function readPicture(f, max) {
    var cap = Math.min(max, 1024);
    if (root.OrbStudio && typeof root.OrbStudio.fitPicture === 'function') {
      return root.OrbStudio.fitPicture(f, { max: cap }).then(function (r) { return r.dataUrl; });
    }
    return new Promise(function (ok, bad) {
      var rd = new FileReader();
      rd.onerror = function () { bad(new Error(FW('flights.file.unreadable'))); };
      rd.onload = function () {
        var url = String(rd.result);
        var svg = /svg/.test(f.type) || /^data:image\/svg/i.test(url);
        B.image(url).then(function (im) {
          var w = im.naturalWidth || im.width || 0, h = im.naturalHeight || im.height || 0;
          if (svg && !(w > 0 && h > 0)) { w = cap; h = cap; }
          var long = Math.max(w, h) || 1;
          var k = svg ? cap / long : Math.min(1, cap / long);
          if (!isFinite(k) || k <= 0) k = 1;
          var c = document.createElement('canvas');
          c.width = Math.max(1, Math.round(w * k)); c.height = Math.max(1, Math.round(h * k));
          c.getContext('2d').drawImage(im, 0, 0, c.width, c.height);
          ok(c.toDataURL('image/png'));
        }, bad);
      };
      rd.readAsDataURL(f);
    });
  }

  /* ---- the preview's parts, each drawn again only when its own part of the design changes
   * (the host keeps them, c.part) ---- */
  // the orb's distance unit, as main.c reads it (a unit it has no ranges for is km)
  var unitOf = function (c) { return UNIT_KM[c.unit] ? c.unit : 'km'; };
  // the scale, as main.c draws it (fscale-design): the round length is the largest nice number
  // whose bar/ring fits; a ring's cap is the scope's own ring, a bar's the theme's longest
  var RING_R = 184, SCALE_Y = 420, SCALE_LBL = 400;
  var UNIT_M = { km: 1000, mi: 1609.344, nm: 1852 }, NICE = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000];
  function scaleFig(d, rKm, unit) {
    var ring = !(d.layout && d.layout.scale === 'bar'), S = d.scale || {};
    var m = Math.max(60, Math.min(200, S.max == null ? 150 : S.max | 0)), cap = ring ? RING_R : m;
    var u = UNIT_M[unit] || 1000, mpp = rKm * 1000 / RING_R, best = 1;
    NICE.forEach(function (n) { if (n * u / mpp <= cap) best = n; });
    var px = Math.round(best * u / mpp);
    return { ring: ring, len: best, px: px, cap: cap };
  }
  // draw the scale's figure on the preview canvas, mirroring main.c scale_draw/scale_pos
  function drawScale(x, d, fig) {
    var SC = d.scale || {}, ink = SC.ink || '#8F8F8F', edge = SC.edge, W = d.words || {}, SW = W.scale || {};
    if (fig.ring) {
      if (fig.px > 0) { x.strokeStyle = ink; x.lineWidth = 1; x.beginPath(); x.arc(CX, CX, fig.px, 0, 2 * Math.PI); x.stroke(); }
      return { x: CX + Math.round(fig.px * 7071 / 10000) + 30, y: CX - Math.round(fig.px * 7071 / 10000) - 6 };
    }
    var h = Math.max(2, Math.min(8, SC.width == null ? 2 : SC.width | 0)), t = Math.max(0, Math.min(24, SC.tick == null ? 9 : SC.tick | 0));
    var x0 = CX - fig.px / 2, x1 = x0 + fig.px;
    if (edge) {                                   // the edge a pixel round the bar and its ticks
      x.fillStyle = edge;
      x.fillRect(x0 - 2, SCALE_Y - 1, (x1 + 1) - (x0 - 2), (SCALE_Y + h) - (SCALE_Y - 1));
      if (t) { x.fillRect(x0 - 2, SCALE_Y - t - 1, 3, t + 1); x.fillRect(x1 - 2, SCALE_Y - t - 1, 3, t + 1); }
    }
    x.fillStyle = ink; x.fillRect(x0, SCALE_Y, fig.px - 1, h - 1);
    if (t) { x.fillRect(x0, SCALE_Y - t, 1, t); x.fillRect(x1 - 2, SCALE_Y - t, 1, t); }
    return { x: CX, y: SCALE_LBL };
  }
  function partsOf(d, c) {
    var plate = c.part('plate', JSON.stringify(d.scope), function () { return B.plateCanvas(d); });
    var arm = c.part('arm', armKey(d) + d.scope.face, async function () { var a = await B.armArt(d); return { c: a.c, piv: a.pivot }; });
    var planes = c.part('planes', JSON.stringify(d.planes), async function () {
      var mk = B.markers(d);
      return { frames: await B.planeFrames(d), px: B.planeBox(d),
        sel: await B.rast(mk[0][2], 56, 56), em: await B.rast(mk[1][2], 64, 64) };
    });
    var words = c.part('words', JSON.stringify(d.words) + JSON.stringify(d.frames), async function () {
      var L = B.layout(d), out = { layout: L, panels: {} };
      for (var n in L) out.panels[n] = await B.panelCanvas(d, n);
      var z = B.sizes(d);
      try { await document.fonts.load(z.body + 'px "' + d.words.face + '"'); await document.fonts.load(z.quiet + 'px "' + d.words.face + '"'); } catch (e) { /* fallback face */ }
      return out;
    });
    // the owner's home map at the toolbar's range, drawn as the orb draws it, names and all;
    // a level kept per range, so a step back is at once
    var home = c.home, unit = unitOf(c), rng = c.view.range, map = null;
    if (home && d.map && d.map.on && root.GorbMaps) {
      var rKm = rangeKm(home.lat, rng), z = M.levelOf(home.lat, rKm).z;
      var b = c.part('level' + rng, home.lat + '|' + home.lon + '|' + z, function () { return root.GorbMaps.fetchLevel(home.lat, home.lon, z); }, { fresh: true });
      if (b) map = c.part('map' + rng, JSON.stringify(d.map) + '|' + z + '|' + home.lat, function () {
        return document.fonts.load((d.map.nameSize | 0) + 'px "' + (d.map.nameFace || d.words.face) + '"').catch(function () {})
          .then(function () { return M.view(d.map, b, home.lat, rKm, rng); });
      });
    }
    return { plate: plate, arm: arm, planes: planes, words: words, map: map,
      geo: { rKm: rangeKm(home ? home.lat : 0, rng), unit: unit } };
  }

  /* ---- the traffic: each contact flies a straight chord across its circle and comes back in
   * where it left, so the scope never empties; ground traffic keeps to the field ---- */
  function where(c, t, rr) {
    var R0 = c[1] === 0 ? rr * 0.3 : rr, br = c[3] * Math.PI / 180, tr = c[4] * Math.PI / 180;
    var px = c[2] * R0 * Math.sin(br), py = -c[2] * R0 * Math.cos(br), dx = Math.sin(tr), dy = -Math.cos(tr);
    var b = px * dx + py * dy, q = Math.sqrt(Math.max(0, b * b - (px * px + py * py - R0 * R0)));
    var s0 = -b - q, len = 2 * q || 1, s = s0 + (((-s0 + c[7] * t / 1000) % len) + len) % len;
    return [CX + px + s * dx, CX + py + s * dy];
  }
  // where the card stands: home, or mirrored across the middle while its contact is under it
  // (main.c card_dy, hysteresis and all)
  function cardDy(box, x, y, was) {
    var cx = box[0] + box[2] / 2, cy = box[1] + box[3] / 2, mx = box[2] / 2 + CARD_MARGIN, my = box[3] / 2 + CARD_MARGIN;
    if (Math.abs(x - cx) < mx && Math.abs(y - cy) < my) return 2 * (CX - cy);
    return Math.abs(x - cx) >= mx + CARD_MARGIN || Math.abs(y - cy) >= my + CARD_MARGIN ? 0 : was;
  }

  // the map's layer as the orb blends it, and its names where main.c puts them
  function drawMap(x, d, mp) {
    x.drawImage(mp.canvas, 0, 0);
    var m = d.map;
    x.save();
    x.globalAlpha = M.alphaOf(m, 'names');
    x.fillStyle = m.ink.names; x.font = (m.nameSize | 0) + 'px "' + (m.nameFace || d.words.face) + '", sans-serif';
    x.textAlign = 'center'; x.textBaseline = 'middle';
    mp.names.forEach(function (n) { x.fillText(n.text, n.x, n.y); });
    x.restore();
  }

  // the words the app says, in the theme's face and tones, inside each label's box
  function drawWords(x, d, P, mode, cardY, fx) {
    var W = d.words, Z = B.sizes(d);
    var say = function (name, lines, tone, dy) {
      var p = P.layout[name], b = p.box, y0b = b[1] + (dy || 0), size = Z[tone];
      x.drawImage(P.panels[name], b[0], y0b);
      x.font = size + 'px "' + W.face + '", sans-serif';
      x.textAlign = 'center'; x.textBaseline = 'middle';
      var col = W[tone];
      if (tone === 'accent' && W.accent2) { var g = x.createLinearGradient(0, y0b, 0, y0b + b[3]); g.addColorStop(0, W.accent); g.addColorStop(1, W.accent2); col = g; }
      x.fillStyle = col;
      var lh = Math.round(size * 1.35), y0 = y0b + b[3] / 2 - (lines.length - 1) * lh / 2;
      lines.forEach(function (s, i) { x.fillText(s, b[0] + b[2] / 2, y0 + i * lh); });
    };
    fx = fx || PREVIEW_SET;
    var c = fx.list[fx.sel];
    say('header', [mode === 'roam' ? FW('flights.preview.roam-count', { n: fx.list.length }) : fx.scene ? FW('flights.scene.count', { i: fx.sel + 1, n: fx.list.length }) : FW('flights.words.sample-count')], mode === 'roam' ? 'body' : 'accent');
    say('footer', [mode === 'alert' ? FW('flights.words.sample-down') : fx.scene ? FW('flights.scene.feed') : FW('flights.words.sample-live')], mode === 'alert' ? 'warning' : 'quiet');
    if (mode !== 'roam') say('card', [FW('flights.preview.card-line', { callsign: c[5], type: c[6] }), fx.scene ? FW('flights.scene.route') : FW('flights.preview.route'),
      FW('flights.preview.altitude-climb', { alt: c[1], fpm: 1800 }), FW('flights.preview.ground-speed', { gs: 452, track: c[4] })], 'body', cardY);
  }

  // one frame of the scope at time t (ms): the plate, the arm turned, the traffic flown along
  // its chords and stacked by altitude, the rings on their contacts, the words. live: the
  // moving layer alone on a clear canvas (Panel's live row), no plate under it. st: what one
  // frame leaves the next (the card's place). fx: the traffic (PREVIEW_SET when left out)
  function drawFrame(x, d, parts, t, hidden, mode, live, st, fx) {
    fx = fx || PREVIEW_SET;
    var TR = fx.list;
    x.clearRect(0, 0, G, G);
    if (live) { /* the plate is Panel's under */ }
    else if (parts.plate && !hidden.scope) x.drawImage(parts.plate, 0, 0);
    else { x.fillStyle = '#000'; x.fillRect(0, 0, G, G); }
    if (!live && parts.map && !hidden.map && d.map && d.map.on) drawMap(x, d, parts.map);
    var rr = A().ring_r, ms = B.period(d) * 1000;
    // the arm under the planes, or over them and under the rings (§12.9), as the orb draws it
    var drawArm = function () {
      if (!parts.arm || hidden.arm || d.arm.kind === 'none') return;
      x.save(); x.translate(CX, CX); x.rotate(((t % ms) / ms) * 2 * Math.PI);
      x.drawImage(parts.arm.c, -parts.arm.piv[0], -parts.arm.piv[1]); x.restore();
    };
    var over = d.arm.layer === 'over';
    if (!over) drawArm();
    var P = parts.planes, sel = null;
    if (P && !hidden.planes) {
      var order = TR.map(function (c, i) { return i; }).sort(function (a, b) { return STACK(TR[a][1]) - STACK(TR[b][1]); });
      order.forEach(function (i) {
        var c = TR[i], p = where(c, t, rr), f = P.frames[c[0] * 7 + BAND_OF(c[1])];
        x.save(); x.translate(p[0], p[1]); if (c[1] !== 0) x.rotate(c[4] * Math.PI / 180); x.drawImage(f, -P.px / 2, -P.px / 2); x.restore();
        if (i === fx.sel) sel = p;
      });
      if (over) drawArm();
      if (mode !== 'roam' && sel) x.drawImage(P.sel, sel[0] - 28, sel[1] - 28);
      // the preview's N911TH squawks 7700 throughout; the scene's traffic has no emergency
      if (fx.em >= 0) { var e = where(TR[fx.em], t, rr); x.drawImage(P.em, e[0] - 32, e[1] - 32); }
    } else if (over) drawArm();
    // the scale's figure and its length, on the glass (fscale-2), under the card
    if (parts.geo && !hidden.scope) {
      var fig = scaleFig(d, parts.geo.rKm, parts.geo.unit), sp = drawScale(x, d, fig), SWl = (d.words && d.words.scale) || {}, Wz = d.words || {};
      x.fillStyle = SWl.colour || Wz.quiet || '#8F8F8F';
      x.font = Math.max(14, Math.min(40, SWl.px == null ? B.sizes(d).quiet : SWl.px | 0)) + 'px "' + (SWl.face || Wz.face) + '", sans-serif';
      x.textAlign = 'center'; x.textBaseline = 'middle';
      x.fillText(fig.len + ' ' + parts.geo.unit, sp.x, sp.y);
    }
    if (parts.words && !hidden.words) {
      var cb = parts.words.layout.card;
      if (st) st.dy = cb.clear && sel ? cardDy(cb.box, sel[0], sel[1], st.dy || 0) : 0;
      drawWords(x, d, parts.words, mode, st ? st.dy : 0, fx);
    }
  }

  /* ---- the Arm step (f1-arms-design §3): every word from the flights words file ---- */
  // the arm's part key: its picture by length and tail, not its whole data URL, every frame
  function armKey(d) {
    return JSON.stringify(d.arm, function (k, v) { return k === 'image' && typeof v === 'string' ? v.length + ':' + v.slice(-48) : v; });
  }
  // what the arm measures and costs: the bake's own functions on the sprite it ships, worked out
  // off the frame a quarter second after the arm last changed (a slider drags through many),
  // into the editor's ui as {key, fit, cost}. Until it lands the last answer stands.
  function armMeasure(c) {
    var d = c.d, key = armKey(d) + '|' + d.scope.face, M = c.ui && c.ui.armM;
    if (M && M.key === key) return M;
    if (armMeasure.want !== key) {
      armMeasure.want = key;
      clearTimeout(armMeasure.timer);
      armMeasure.timer = setTimeout(async function () {
        if (armMeasure.want !== key) return;
        var fit = null, cost = null;
        try { fit = d.arm.kind === 'picture' ? await B.armPictureFit(d) : null; } catch (e) { fit = null; }
        try { cost = d.arm.kind === 'none' ? null : await B.armCost(d); } catch (e) { cost = null; }
        if (armMeasure.want === key && c.setUi) c.setUi({ armM: { key: key, fit: fit, cost: cost } });
      }, 250);
    }
    return M || null;
  }
  // the pivot's thumbnail: the picture fitted into the canvas on a checker, the pivot a cross
  function pivotThumb(el, d, fit) {
    if (!el || !fit) return;
    B.pictureSource(d.arm.picture).then(function (src) {
      if (!src) return;
      var x = el.getContext('2d'), W = el.width, s = Math.min((W - 8) / src.w, (W - 8) / src.h), ox = (W - src.w * s) / 2, oy = (W - src.h * s) / 2;
      x.clearRect(0, 0, W, W);
      for (var i = 0; i < W; i += 8) for (var j = 0; j < W; j += 8) { x.fillStyle = (i + j) % 16 ? '#2A2D33' : '#3A3E46'; x.fillRect(i, j, 8, 8); }
      x.imageSmoothingQuality = 'high'; x.drawImage(src.c, ox, oy, src.w * s, src.h * s);
      var px = ox + fit.pivot[0] * src.q * s, py = oy + fit.pivot[1] * src.q * s;
      x.lineWidth = 3; x.strokeStyle = '#000';
      x.beginPath(); x.moveTo(px - 9, py); x.lineTo(px + 9, py); x.moveTo(px, py - 9); x.lineTo(px, py + 9); x.stroke();
      x.lineWidth = 1.5; x.strokeStyle = '#FF3B6B';
      x.beginPath(); x.moveTo(px - 8, py); x.lineTo(px + 8, py); x.moveTo(px, py - 8); x.lineTo(px, py + 8); x.stroke();
      el._map = { s: s * src.q, ox: ox, oy: oy, w: src.w0, h: src.h0 };   // the picture's own px
    });
  }
  function armFields(c, F, h) {
    var a = A(), d = c.d, K = c.K, upd = c.upd, setD = c.set, m = d.arm, opt = h.opt, C = h.C, num = h.num, pct = h.pct;
    var p = m.picture || B.pictureOf(), pic = m.kind === 'picture', drawn = !pic && m.kind !== 'none';
    var px = function (v) { return FW('flights.arm.px', { n: v }); };
    var deg = function (v) { return FW('flights.arm.degrees', { n: v }); };
    var chips = function (list) {
      return K.mk({ label: ' ', isChips: true, opts: list.map(function (o) { return { label: o[0], bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--fg)', pick: o[1] }; }) });
    };
    F.push(K.H(FWK('flights.arm.head')));
    F.push(K.Ch(FWL('flights.arm.style'), m.kind, opt(B.ARMS.map(function (r) { return [r[0], FW('flights.arm.kind.' + r[0])]; })), function (v) {
      setD(function (o) {
        var n = clone(o), was = o.arm;
        n.arm = Object.assign(B.armOf(v, was.period), { length: was.length, layer: was.layer, shadow: was.shadow,
          picture: was.picture || B.pictureOf(), hub: was.hub || B.hubOf(was.colour) });
        return n;
      });
    }));
    if (m.kind === 'none') return;
    var M = armMeasure(c), fit = M && M.fit, cost = M && M.cost;
    F.push(num(FWL('flights.arm.one-turn'), 'arm.period', B.PERIOD_MIN, B.PERIOD_MAX, 1, function (v) { return FW('flights.arm.seconds', { n: v }); }));
    var reach = pic ? (fit ? fit.reach : 0) : a.ring_r * (+m.length || 1);
    var jump = Math.round(2 * Math.PI * reach / (B.period(d) * B.SWEEP_FPS));
    if (reach) F.push(K.Nt('', FW('flights.arm.jump-note', { jump: jump, fps: B.SWEEP_FPS })));
    F.push(h.pick(FWL('flights.arm.depth'), 'arm.layer', [['under', FW('flights.arm.under')], ['over', FW('flights.arm.over')]]));
    F.push(K.Nt('', FW('flights.arm.depth-note')));
    if (drawn) {
      F.push(K.Rg(FWL('flights.arm.length'), +m.length || 1, B.LENGTH_MIN, B.LENGTH_MAX, 0.01, function (nv) { upd('arm.length', nv); }, pct(+m.length || 1)));
      F.push(C(FWL(m.kind === 'pointer' ? 'flights.arm.metal' : m.kind === 'needle' ? 'flights.arm.blade' : 'flights.arm.colour'), 'arm.colour'));
      if (m.kind === 'wedge' || m.kind === 'needle') F.push(C(FWL(m.kind === 'needle' ? 'flights.arm.tip' : 'flights.arm.lead-line'), 'arm.lead'));
      if (m.kind === 'wedge' || m.kind === 'line') F.push(num(FWL('flights.arm.line-width'), 'arm.width', 1, 12, 0.5, px));
    }
    if (pic) {
      F.push(K.H(FWK('flights.arm.picture-head')));
      F.push(K.Fi(FWL('flights.arm.picture'), function (e) {
        var f = e.target.files && e.target.files[0]; if (!f) return;
        readPicture(f, B.PIC_MAX).then(function (v) {
          setD(function (o) { var n = clone(o); n.arm.picture = Object.assign(B.pictureOf(), { image: v }); return n; });
        }, function (er) { c.say(FW('flights.arm.not-read', { why: er.message })); });
      }, p.image ? (fit ? fit.w + ' × ' + fit.h : '…') : FW('flights.arm.picture-none'), null, function (pk) {
        setD(function (o) { var n = clone(o); n.arm.picture = Object.assign(B.pictureOf(), { image: pk.url }); return n; });
      }));
      if (!p.image) F.push(K.Nt('', FW('flights.arm.picture-hint')));
      else {
        if (fit) F.push(K.Nt('', FW('flights.arm.picture-note', { w: fit.w, h: fit.h, sw: Math.round(fit.w * fit.scale), sh: Math.round(fit.h * fit.scale),
          reach: Math.round(fit.reach), ring: a.ring_r })));
        var setPivot = function (e) {
          var el = e.currentTarget, mp = el && el._map; if (!mp) return;
          var r = el.getBoundingClientRect(), k = el.width / r.width;
          var x = ((e.clientX - r.left) * k - mp.ox) / mp.s, y = ((e.clientY - r.top) * k - mp.oy) / mp.s;
          upd('arm.picture.pivot', [Math.round(Math.max(0, Math.min(mp.w, x))), Math.round(Math.max(0, Math.min(mp.h, y)))]);
        };
        F.push(K.Cv(FWL('flights.arm.pivot'), function (el) { pivotThumb(el, d, fit); }, 112, 96, setPivot,
          function (e) { if (e.buttons & 1) setPivot(e); }, FWh('flights.arm.pivot')));
        F.push(K.Nt('', FW('flights.arm.pivot-note')));
        if (fit) F.push(K.Rd('', FW(fit.auto ? 'flights.arm.pivot-found' : 'flights.arm.pivot-at', { x: Math.round(fit.pivot[0]), y: Math.round(fit.pivot[1]) })));
        F.push(chips([
          [FW('flights.arm.pivot-centre'), function () { if (fit) upd('arm.picture.pivot', [Math.round(fit.w / 2), Math.round(fit.h / 2)]); }],
          [FW('flights.arm.pivot-foot'), function () { if (fit) upd('arm.picture.pivot', [Math.round(fit.w / 2), fit.h]); }],
          [FW('flights.arm.pivot-find'), function () { upd('arm.picture.pivot', null); }]]));
        var turn = +p.turn || 0, turnBy = function (k) { return function () { upd('arm.picture.turn', ((Math.round(turn + k) % 360) + 360) % 360); }; };
        F.push(K.Rg(FWL('flights.arm.facing'), turn, 0, 359, 1, function (nv) { upd('arm.picture.turn', nv); }, deg(turn)));
        F.push(chips([['−15°', turnBy(-15)], ['+15°', turnBy(15)], [FW('flights.arm.facing-12'), function () { upd('arm.picture.turn', 0); }]]));
        var zoom = p.zoom == null ? 1 : +p.zoom;
        F.push(K.Rg(FWL('flights.arm.size'), zoom, B.ZOOM_MIN, B.ZOOM_MAX, 0.01, function (nv) { upd('arm.picture.zoom', nv); }, FW('flights.arm.zoom', { n: zoom.toFixed(2) })));
        F.push(chips([[FW('flights.arm.fit-ring'), function () {
          if (fit) upd('arm.picture.zoom', +Math.max(B.ZOOM_MIN, Math.min(B.ZOOM_MAX, fit.ringZoom)).toFixed(3));
        }], [FW('flights.arm.drawn-again'), function () {
          setD(function (o) { var n = clone(o), was = o.arm; n.arm = Object.assign(B.armOf('line', was.period), { length: was.length, layer: was.layer, shadow: was.shadow, hub: was.hub || B.hubOf(was.colour) }); return n; });
        }]]));
        F.push(K.Ch(FWL('flights.arm.cut'), p.cut || 'none', opt(B.CUTS.map(function (k) { return [k, FW('flights.arm.cut.' + k)]; })), function (v) { upd('arm.picture.cut', v); }));
      }
    }
    F.push(K.H(FWK(pic ? 'flights.arm.tail-only-head' : 'flights.arm.tail-head')));
    F.push(num(FWL('flights.arm.tail'), 'arm.tail', 0, 90, 1, function (v) { return v ? deg(v) : FW('flights.arm.none'); }));
    if (m.tail) {
      F.push(C(FWL('flights.arm.tail-colour'), 'arm.tailColour'));
      F.push(K.Rg(FWL('flights.arm.tail-strength'), m.strength == null ? B.STRENGTH : +m.strength, 0.1, 1, 0.01, function (nv) { upd('arm.strength', nv); }, pct(m.strength == null ? B.STRENGTH : +m.strength)));
    }
    if (drawn) {
      F.push(num(FWL('flights.arm.halo'), 'arm.halo', 0, 10, 0.5, function (v) { return v ? px(v) : FW('flights.arm.none'); }));
      F.push(K.Nt('', FW('flights.arm.halo-note')));
    }
    var hub = m.hub || B.hubOf(m.colour);
    F.push(K.H(FWK('flights.arm.hub-head')));
    F.push(K.Ch(FWL('flights.arm.hub'), hub.on ? 'on' : 'off', opt([['on', FW('flights.arm.hub-on')], ['off', FW('flights.arm.hub-off')]]), function (v) {
      setD(function (o) { var n = clone(o); n.arm.hub = Object.assign(B.hubOf(o.arm.colour), o.arm.hub || {}, { on: v === 'on' }); return n; });
    }));
    if (hub.on) {
      F.push(C(FWL('flights.arm.hub-colour'), 'arm.hub.colour'));
      F.push(num(FWL('flights.arm.hub-size'), 'arm.hub.size', 1, 40, 0.5, px));
      F.push(num(FWL('flights.arm.hub-glow'), 'arm.hub.glow', 0, 30, 0.5, function (v) { return v ? px(v) : FW('flights.arm.none'); }));
      if (+hub.glow) F.push(C(FWL('flights.arm.hub-glow-colour'), 'arm.hub.glowColour'));
    }
    F.push(K.H(FWK('flights.arm.shadow-head')));
    F.push(h.onOff(FWL('flights.arm.shadow'), 'arm.shadow.on', 'flights.arm.shadow-on', 'flights.arm.shadow-off'));
    if (m.shadow && m.shadow.on) {
      F.push(num(FWL('flights.arm.softness'), 'arm.shadow.blur', 0.5, 6, 0.5, px));
      F.push(num(FWL('flights.arm.strength'), 'arm.shadow.opacity', 0.1, 1, 0.05, pct));
    }
    F.push(K.Nt('', FW('flights.arm.baked-note')));
    F.push(K.Rd(FWL('flights.arm.cost'), !cost ? FW('flights.arm.cost-measuring')
      : cost.fps >= B.SWEEP_FPS ? FW('flights.arm.cost-fps', { fps: cost.fps }) : FW('flights.arm.cost-slow', { fps: cost.fps, want: B.SWEEP_FPS }),
      cost ? FW('flights.arm.cost-why', { kpx: cost.restored_kpx, walk: cost.walk_kpx, ms: cost.ms }) : ''));
  }

  /* ---- the fields of each step ---- */
  function fields(step, c) {
    var a = A(), d = c.d, K = c.K, upd = c.upd, setD = c.set, base = c.base, say = c.say, getIn = c.getIn, home = c.home;
    var opt = function (pairs) { return pairs.map(function (p) { return { v: p[0], label: p[1] }; }); };
    // An engine table's ids with the caption the words file gives each one: the ids stay where the
    // drawing needs them (flights-bake.js and flights-map.js are geometry and ids), the names are
    // here, asked for by key so the words file holds no entry this editor never asks for.
    var nm = function (ids, names) {
      var out = [];
      ids.forEach(function (id) { out.push([id, cap(names[id])]); });
      return out;
    };
    // a colour at a path, the preset's own offered first
    var C = function (label, path, X) {
      var v = getIn(d, path);
      return K.Co(label, v == null ? 'none' : v, function (nv) { upd(path, nv === 'none' ? null : nv); }, '', path,
        Object.assign({ noAuto: true, preset: getIn(base, path), addr: path }, X || {}));
    };
    var onOff = function (label, path, on, off) { return K.Ch(label, getIn(d, path) ? 'on' : 'off', opt([['on', cap(on || 'flights.opt.on')], ['off', cap(off || 'flights.opt.off')]]), function (v) { upd(path, v === 'on'); }); };
    var num = function (label, path, min, max, stp, fmt) { var v = +getIn(d, path); return K.Rg(label, v, min, max, stp, function (nv) { upd(path, nv); }, fmt ? fmt(v) : String(v)); };
    var pick = function (label, path, pairs) { return K.Ch(label, getIn(d, path), opt(pairs), function (v) { upd(path, v); }); };
    var pct = function (v) { return Math.round(v * 100) + '%'; };
    var fields = [], sc = d.scope;
    if (step === 'scope') {
      var fName = { brass: 'flights.scope.face-enamel', chart: 'flights.scope.face-paper', sectional: 'flights.scope.face-paper', galaxy: 'flights.scope.face-space' }[sc.ground] || 'flights.scope.face-face';
      var dLabel = { scope: 'flights.scope.detail-graticule', chart: 'flights.scope.detail-grid', sectional: 'flights.scope.detail-grid', brass: 'flights.scope.detail-bezel',
        blueprint: 'flights.scope.detail-grid', galaxy: 'flights.scope.detail-nebula' }[sc.ground];
      fields.push(K.H(FWK('flights.scope.head-ground')));
      fields.push(K.Ch(FWL('flights.scope.ground'), sc.ground, opt(nm(B.GROUNDS, GROUND_NAMES)), function (v) {
        setD(function (o) { var n = clone(o), g = B.SCOPES[v]; n.scope.ground = v; if (g) { n.scope.face = g.face; n.scope.detail = g.detail; n.scope.grid = g.grid; n.scope.gridWidth = g.gridWidth; } return n; });
      }));
      if (B.SCOPES[sc.ground]) fields.push(K.Ch('', '', [{ v: 'look', label: FW('flights.scope.take-look') }], function () {
        setD(function (o) { var n = clone(o), im = n.scope.image; n.scope = B.scopeOf(sc.ground); n.scope.image = im; return n; }); say(FW('flights.scope.took-look', { name: cap(GROUND_NAMES[sc.ground]) }));
      }));
      if (sc.ground === 'image') fields.push(K.Fi(FWL('flights.scope.ground-picture'), function (e) {
        var f = e.target.files && e.target.files[0]; if (!f) return;
        readPicture(f, 932).then(function (v) { upd('scope.image', v); }, function (er) { say(FW('flights.file.not-read', { why: er.message })); });
      }, sc.image ? FW('flights.scope.pic-cut') : FW('flights.scope.pic-none'), null, function (pk) { upd('scope.image', pk.url); }));
      if (sc.ground !== 'image') fields.push(C(FWN('flights.scope.face', fName), 'scope.face'));
      if (dLabel) fields.push(C(FWN('flights.scope.detail', dLabel), 'scope.detail'));
      if (sc.ground === 'galaxy') fields.push(onOff(FWL('flights.scope.ground-stars'), 'scope.grid', 'flights.opt.dense', 'flights.opt.sparse'));
      if (sc.ground === 'scope' || sc.ground === 'chart' || sc.ground === 'sectional' || sc.ground === 'blueprint') {
        fields.push(onOff(FWL('flights.scope.ground-grid'), 'scope.grid', 'flights.opt.shown', 'flights.opt.off'));
        if (sc.grid) fields.push(num(FWL('flights.scope.ground-grid-weight'), 'scope.gridWidth', 0.3, 4, 0.1, function (v) { return v.toFixed(1) + ' px'; }));
      }
      fields.push(K.H(FWK('flights.scope.head-bezel-ticks')));
      fields.push(onOff(FWL('flights.scope.ticks'), 'scope.ticks.on', 'flights.opt.shown', 'flights.opt.off'));
      if (sc.ticks.on) {
        fields.push(C(FWL('flights.scope.ticks-colour'), 'scope.ticks.colour'));
        fields.push(pick(FWL('flights.scope.ticks-style'), 'scope.ticks.style', nm(['line', 'dot', 'wedge'], TICK_NAMES)));
        fields.push(pick(FWL('flights.scope.bezel-ticks-every'), 'scope.ticks.minor', [[0, FW('flights.opt.majors')], [1, '1°'], [2, '2°'], [5, '5°'], [10, '10°']]));
        fields.push(pick(FWL('flights.scope.bezel-ticks-major-every'), 'scope.ticks.major', [[10, '10°'], [15, '15°'], [30, '30°'], [45, '45°'], [90, '90°']]));
        fields.push(num(FWL('flights.scope.bezel-ticks-length'), 'scope.ticks.len', 4, 24, 1, function (v) { return v + ' px'; }));
        fields.push(num(FWL('flights.scope.bezel-ticks-weight'), 'scope.ticks.width', 0.5, 4, 0.1, function (v) { return v.toFixed(1) + ' px'; }));
        fields.push(num(FWL('flights.scope.bezel-ticks-radius'), 'scope.ticks.r', 150, 228, 1, function (v) { return v + ' px'; }));
        fields.push(onOff(FWL('flights.scope.bezel-ticks-rim-line'), 'scope.ticks.edge', 'flights.opt.drawn', 'flights.opt.none'));
      }
      fields.push(K.H(FWK('flights.scope.head-bearing-figures')));
      fields.push(pick(FWL('flights.scope.figures'), 'scope.labels.kind', nm(['none', 'cardinal', 'compass', 'degrees', 'tens'], FIGURE_NAMES)));
      if (sc.labels.kind !== 'none') {
        if (sc.labels.kind !== 'cardinal') fields.push(pick(FWL('flights.scope.bearing-figures-every'), 'scope.labels.every', [[30, '30°'], [45, '45°'], [90, '90°']]));
        fields.push(K.Sl(FWL('flights.scope.bearing-figures-typeface'), sc.labels.face, B.FACES.map(function (k) { return { v: k, label: k }; }), function (v) { upd('scope.labels.face', v); }));
        fields.push(num(FWL('flights.scope.bearing-figures-size'), 'scope.labels.size', 10, 28, 1, function (v) { return v + ' px'; }));
        fields.push(C(FWL('flights.scope.bearing-figures-colour'), 'scope.labels.colour'));
        fields.push(pick(FWL('flights.scope.bearing-figures-turn'), 'scope.labels.turn', nm(['upright', 'radial'], { upright: 'flights.opt.upright', radial: 'flights.opt.with-rose' })));
        fields.push(num(FWL('flights.scope.bearing-figures-radius'), 'scope.labels.r', 110, 226, 1, function (v) { return v + ' px'; }));
        fields.push(onOff(FWL('flights.scope.bearing-figures-north-south'), 'scope.labels.skip', 'flights.opt.left-clear', 'flights.opt.figured'));
        fields.push(K.Nt('', FW('flights.scope.note-left-clear')));
      }
      fields.push(K.H(FWK('flights.scope.head-cross')));
      fields.push(onOff(FWL('flights.scope.cross'), 'scope.cross.on', 'flights.opt.drawn', 'flights.opt.none'));
      if (sc.cross.on) {
        fields.push(pick(FWL('flights.scope.cross-style'), 'scope.cross.style', nm(['solid', 'dashed', 'dashdot', 'hatched'], { solid: 'flights.opt.solid', dashed: 'flights.opt.dashed', dashdot: 'flights.opt.dash-dot', hatched: 'flights.opt.hatched' })));
        fields.push(C(FWL('flights.scope.cross-colour'), 'scope.cross.colour'));
        fields.push(num(FWL('flights.scope.cross-opacity'), 'scope.cross.opacity', 0.1, 1, 0.05, pct));
      }
      fields.push(K.H(FWK('flights.scope.head-lubber-mark')));
      fields.push(onOff(FWL('flights.scope.lubber'), 'scope.lubber.on', 'flights.opt.drawn', 'flights.opt.none'));
      if (sc.lubber.on) fields.push(C(FWL('flights.scope.lubber-mark-colour'), 'scope.lubber.colour'));
      fields.push(K.H(FWK('flights.scope.head-range-rings')));
      fields.push(num(FWL('flights.scope.rings'), 'scope.rings.n', 0, 4, 1, function (v) { return v ? String(v) : 'none'; }));
      if (sc.rings.n) {
        fields.push(pick(FWL('flights.scope.range-rings-style'), 'scope.rings.dash', nm(['solid', 'dashed', 'dotted'], { solid: DASHES.solid, dashed: DASHES.long, dotted: DASHES.dot })));
        fields.push(num(FWL('flights.scope.range-rings-weight'), 'scope.rings.width', 0.5, 4, 0.1, function (v) { return v.toFixed(1) + ' px'; }));
        fields.push(C(FWL('flights.scope.range-rings-colour'), 'scope.rings.colour'));
        fields.push(num(FWL('flights.scope.range-rings-opacity'), 'scope.rings.opacity', 0.1, 1, 0.05, pct));
      }
      fields.push(K.H(FWK('flights.scope.head-home')));
      fields.push(num(FWL('flights.scope.home'), 'scope.home.size', 0, 8, 0.5, function (v) { return v ? v + ' px' : 'none'; }));
      if (sc.home.size) fields.push(C(FWL('flights.scope.home-colour'), 'scope.home.colour'));
      var Ly = d.layout || {}, SWd = (d.words && d.words.scale) || {};
      fields.push(K.H(FWK('flights.scope.head-scale')));
      fields.push(K.Ch(FWL('flights.scope.scale'), Ly.scale || 'ring', opt([['ring', FW('flights.opt.scale-ring')], ['bar', FW('flights.opt.scale-bar')]]), function (v) { upd('layout.scale', v); }));
      if (Ly.scale === 'bar') {
        fields.push(C(FWL('flights.scope.scale-bar'), 'scale.ink'));
        fields.push(C(FWL('flights.scope.scale-edge'), 'scale.edge', { none: true }));
        fields.push(num(FWL('flights.scope.scale-thickness'), 'scale.width', 2, 8, 1, function (v) { return v + ' px'; }));
        fields.push(num(FWL('flights.scope.scale-end-ticks'), 'scale.tick', 0, 24, 1, function (v) { return v ? v + ' px' : 'none'; }));
        fields.push(num(FWL('flights.scope.scale-longest'), 'scale.max', 60, 200, 5, function (v) { return v + ' px'; }));
      } else {
        fields.push(C(FWL('flights.scope.scale-ring'), 'scale.ink'));
      }
      fields.push(K.H(FWK('flights.scope.head-scale-label')));
      fields.push(K.Sl(FWL('flights.scope.scale-label-typeface'), SWd.face || (d.words && d.words.face), B.FACES.map(function (k) { return { v: k, label: k }; }), function (v) { upd('words.scale.face', v); }));
      fields.push(num(FWL('flights.scope.scale-label-size'), 'words.scale.px', 14, 40, 1, function (v) { return v + ' px'; }));
      fields.push(C(FWL('flights.scope.scale-label-colour'), 'words.scale.colour'));
      fields.push(K.Nt('', FW('flights.scope.note-scale')));
      fields.push(K.H(FWK('flights.scope.head-the-oss-overlay')));
      fields.push(K.Co(FWL('flights.scope.overlay'), B.overlayOf(d), function (nv) { upd('overlay', nv); }, '', 'overlay',
        { noAuto: true, preset: getIn(base, 'words.accent'), addr: 'overlay' }));
      fields.push(K.Nt('', FW('flights.scope.note-overlay')));
    } else if (step === 'map') {
      var mp = d.map, base0 = d.base;
      fields.push(K.H(FWK('flights.map.head-map')));
      fields.push(onOff(FWL('flights.map.map'), 'map.on', 'flights.opt.under-scope', 'flights.opt.none'));
      if (!mp.on) fields.push(K.Nt('', FW('flights.map.note-off')));
      if (mp.on) {
        fields.push(K.Ch(FWL('flights.map.look'), mp.look, opt(nm(M.LOOKS, MAP_LOOKS)), function (v) { setD(function (o) { var n = clone(o); n.map = M.applyLook(o.map, v, base0); return n; }); }));
        fields.push(K.Nt('', FW('flights.map.look-note', { note: cap(MAP_LOOK_NOTES[mp.look]) })));
        fields.push(num(FWL('flights.map.strength'), 'map.strength', 0.1, 1, 0.05, function (v) { return Math.abs(v - 0.5) < 0.001 ? FW('flights.map.strength-own') : FW('flights.map.strength-of', { n: Math.round(v / 0.5 * 100) }); }));
        fields.push(K.Nt('', FW('flights.map.note-strength')));
        fields.push(K.H(FWK('flights.map.head-what-is-drawn')));
        fields.push(pick(FWL('flights.map.water'), 'map.water', nm(['all', 'lakes', 'off'], MAP_WATER)));
        if (mp.water !== 'off') fields.push(pick(FWL('flights.map.what-is-drawn-lakes'), 'map.lakes', nm(M.LAKES, MAP_LAKES)));
        fields.push(pick(FWL('flights.map.roads'), 'map.roads', nm(['motorways', 'main', 'off'], MAP_ROADS)));
        fields.push(pick(FWL('flights.map.airports'), 'map.airports', nm(['runways', 'symbols', 'off'], MAP_AIRPORTS)));
        if (mp.airports !== 'off') {
          fields.push(pick(FWL('flights.map.what-is-drawn-symbol'), 'map.symbol', nm(M.SYMBOLS, MAP_SYMBOLS)));
          fields.push(pick(FWL('flights.map.what-is-drawn-which'), 'map.fields', nm(['airline', 'all'], MAP_FIELDS)));
        }
        fields.push(onOff(FWL('flights.map.dots'), 'map.dots', 'flights.opt.drawn', 'flights.opt.none'));
        fields.push(pick(FWL('flights.map.names'), 'map.names', nm(M.NAMES, MAP_NAMES)));
        if (mp.dots || mp.names !== 'off') fields.push(pick(FWL('flights.map.what-is-drawn-towns'), 'map.which', nm(['cities', 'towns'], MAP_WHICH)));
        if (mp.names !== 'off') fields.push(onOff(FWL('flights.map.what-is-drawn-airport-codes'), 'map.codes', 'flights.opt.named', 'flights.opt.not-named'));
        fields.push(onOff(FWL('flights.map.what-is-drawn-built-up-areas'), 'map.urban', 'flights.opt.tinted', 'flights.opt.not-tinted'));
        fields.push(onOff(FWL('flights.map.what-is-drawn-borders'), 'map.borders', 'flights.map.borders-lines', 'flights.opt.none'));
        fields.push(K.Nt('', FW('flights.map.note-detail')));
        fields.push(K.H(FWK('flights.map.head-colours')));
        M.INKS.forEach(function (ik) {
          if (ik === 'urban' && !mp.urban) return;
          if ((ik === 'airport' || ik === 'runway') && mp.airports === 'off') return;
          if (ik === 'runway' && mp.airports !== 'runways') return;
          if (ik === 'town' && !mp.dots) return;
          if (ik === 'names' && mp.names === 'off') return;
          if ((ik === 'water' || ik === 'river') && mp.water === 'off') return;
          if (ik === 'river' && mp.water !== 'all') return;
          if ((ik === 'road1' || ik === 'road2') && mp.roads === 'off') return;
          if (ik === 'road2' && mp.roads !== 'main') return;
          if (ik === 'border' && !mp.borders) return;
          fields.push(C(FWN(MAP_INKS[ik], MAP_INKS[ik]), 'map.ink.' + ik));
          fields.push(num(FWL('flights.map.colours-opacity'), 'map.alpha.' + ik, 0, 1, 0.05, pct));
        });
        fields.push(K.H(FWK('flights.map.head-lines')));
        M.LINES.forEach(function (ln) {
          if (ln === 'runway' && mp.airports !== 'runways') return;
          if ((ln === 'road1' && mp.roads === 'off') || (ln === 'road2' && mp.roads !== 'main')) return;
          if (ln === 'river' && mp.water !== 'all') return;
          if (ln === 'border' && !mp.borders) return;
          var L = mp.line[ln];
          fields.push(K.Ch(FWN(MAP_LINES[ln], MAP_LINES[ln]), L[1], nm(['solid', 'long', 'short', 'dot', 'dashdot'], DASHES),
            function (v) { upd('map.line.' + ln, [L[0], v]); }));
          fields.push(K.Rg(FWL('flights.map.lines-weight'), L[0], 1, 4, 1, function (v) { upd('map.line.' + ln, [v, L[1]]); }, L[0] + ' px'));
        });
        if (mp.dots) fields.push(pick(FWL('flights.map.lines-town-dot'), 'map.town', nm(['dot', 'ring', 'square', 'squareLine'], TOWN_NAMES)));
        if (mp.names !== 'off') {
          fields.push(K.H(FWK('flights.map.head-names')));
          fields.push(K.Sl(FWL('flights.map.typeface'), mp.nameFace || d.words.face, B.FACES.map(function (k) { return { v: k, label: k }; }), function (v) { upd('map.nameFace', v); }));
          fields.push(num(FWL('flights.map.size'), 'map.nameSize', 14, 22, 1, function (v) { return v + ' px'; }));
          fields.push(K.Nt('', (mp.nameFace || d.words.face) === d.words.face && (mp.nameSize | 0) === (d.words.size | 0)
            ? FW('flights.map.note-faces-free')
            : FW('flights.map.note-faces-cost')));
        }
        fields.push(K.Nt('', home ? FW('flights.map.note-home', { name: home.name }) : FW('flights.map.note-no-home')));
      }
    } else if (step === 'arm') {
      armFields(c, fields, { C: C, onOff: onOff, num: num, pick: pick, pct: pct, opt: opt });
    } else if (step === 'planes') {
      var p = d.planes, custom = p.family === 'custom';
      fields.push(K.H(FWK('flights.planes.head-planes')));
      if (!custom) fields.push(K.Ch(FWL('flights.planes.draw'), p.form, opt([['types', FW('flights.planes.draw-types')], ['single', FW('flights.planes.draw-single')]]), function (v) { upd('planes.form', v); }));
      fields.push(K.Ch(FWL('flights.planes.family'), p.family, opt(B.PRESETS.map(function (k) { return [k, a.families[k].title]; }).concat([['custom', FW('flights.planes.family-custom')]])), function (v) {
        setD(function (o) { var n = clone(o); n.planes.family = v; if (v === 'custom') n.planes.form = 'single'; return n; });
      }));
      if (custom) {
        fields.push(K.Fi(FWL('flights.planes.planes-picture'), function (e) {
          var f = e.target.files && e.target.files[0]; if (!f) return;
          readPicture(f, 192).then(function (v) { upd('planes.custom.image', v); say(FW('flights.planes.own-tip')); }, function (er) { say(FW('flights.file.not-read', { why: er.message })); });
        }, p.custom && p.custom.image ? FW('flights.planes.pic-set') : FW('flights.planes.pic-none'), 'image/png,image/svg+xml,image/webp', function (pk) {
          upd('planes.custom.image', pk.url);
          say(FW('flights.planes.own-tip'));
        }));
        fields.push(K.Nt('', FW('flights.planes.own-note')));
      } else fields.push(K.Nt('', p.form === 'single' ? a.families[p.family].single : a.families[p.family].band));
      fields.push(num(FWL('flights.planes.size'), 'planes.size', 30, 48, 1, function (v) { return (v * T.screen.MM_PER_PX).toFixed(1) + ' mm'; }));
      fields.push(K.H(FWK('flights.planes.head-altitude-colours')));
      fields.push(onOff(FWL(custom ? 'flights.planes.colour-tint' : 'flights.planes.colour-colours'), 'planes.colour',
        'flights.planes.colour-bands', custom ? 'flights.planes.colour-as-drawn' : 'flights.opt.off'));
      if (p.colour) a.bands.forEach(function (bd, i) {
        fields.push(K.Co(FWN(BAND_NAMES[i], BAND_NAMES[i]), p.bands[i], function (v) { var s = d.planes.bands.slice(); s[i] = v; upd('planes.bands', s); }, '', 'band' + i, { noAuto: true, preset: base.planes.bands[i], addr: 'planes.bands.' + i }));
      });
      fields.push(K.H(FWK('flights.planes.head-heading')));
      fields.push(pick(FWL('flights.planes.heading'), 'planes.heading.style', nm(B.HEADINGS, HEADING_CUES)));
      if (p.heading && p.heading.style !== 'none') {
        if (p.heading.style === 'trail') fields.push(num(FWL('flights.planes.heading-length'), 'planes.heading.length', 0.3, 1, 0.05, pct));
        if (!p.colour) fields.push(C(FWL('flights.planes.heading-colour'), 'planes.heading.colour'));
        fields.push(K.Nt('', (p.heading.style === 'trail' ? FW('flights.planes.heading-trail') : FW('flights.planes.heading-arrow')) + FW('flights.planes.heading-drawn-in') +
          (p.colour ? FW('flights.planes.heading-altitude') : FW('flights.planes.heading-period')) + FW('flights.planes.heading-note')));
      }
      fields.push(K.H(FWK('flights.planes.head-ground-traffic')));
      fields.push(K.Ch(FWL('flights.planes.ground'), p.ground > 0 ? 'on' : 'off', opt([['on', FW('flights.opt.shown')], ['off', FW('flights.opt.off')]]), function (v) { upd('planes.ground', v === 'on' ? (p.ground > 0 ? p.ground : 0.6) : 0); }));
      if (p.ground > 0) {
        fields.push(num(FWL('flights.planes.ground-traffic-opacity'), 'planes.ground', 0.1, 1, 0.05, pct));
        fields.push(onOff(FWL('flights.planes.ground-traffic-colour'), 'planes.groundGrey', 'flights.planes.grey-yes', 'flights.planes.grey-no'));
      }
      fields.push(K.H(FWK('flights.planes.head-far-aircraft')));
      var dt = p.dots || { show: 'off' };
      fields.push(pick(FW('flights.planes.dots-label', { n: B.PLANE_ROWS }), 'planes.dots.show', nm(B.DOTS, DOT_NAMES)));
      if (dt.show === 'plain') fields.push(C(FWL('flights.planes.far-aircraft-colour'), 'planes.dots.colour'));
      if (dt.show !== 'off') fields.push(num(FWL('flights.planes.far-aircraft-size'), 'planes.dots.size', 4, 10, 1, function (v) { return v + ' px'; }));
      fields.push(K.Nt('', dt.show === 'off'
        ? FW('flights.planes.dots-note-off', { n: B.PLANE_ROWS })
        : FW('flights.planes.dots-note', { n: B.PLANE_ROWS, m: B.DOT_SLOTS.length }) +
          (dt.show === 'bands' ? FW('flights.planes.dots-note-bands') : FW('flights.planes.dots-note-plain'))));
      fields.push(K.H(FWK('flights.planes.head-shadow')));
      fields.push(onOff(FWL('flights.planes.shadow'), 'planes.shadow.on', 'flights.planes.shadow-under', 'flights.opt.none'));
      if (p.shadow && p.shadow.on) {
        fields.push(num(FWL('flights.planes.shadow-softness'), 'planes.shadow.blur', 0.5, 5, 0.5, function (v) { return v + ' px'; }));
        fields.push(num(FWL('flights.planes.shadow-strength'), 'planes.shadow.opacity', 0.1, 1, 0.05, pct));
        fields.push(K.Nt('', FW('flights.planes.shadow-note', { px: B.planeBox(d) - B.planePx(d) })));
      }
      fields.push(K.H(FWK('flights.planes.head-selection-ring')));
      fields.push(pick(FWL('flights.planes.sel-style'), 'planes.selStyle', nm(B.MARKS, MARK_NAMES)));
      fields.push(num(FWL('flights.planes.selection-ring-weight'), 'planes.selWidth', 1, 6, 0.5, function (v) { return v + ' px'; }));
      fields.push(C(FWL('flights.planes.sel-colour'), 'planes.sel'));
      fields.push(K.H(FWK('flights.planes.head-emergency-ring')));
      fields.push(pick(FWL('flights.planes.em-style'), 'planes.emStyle', nm(B.MARKS, MARK_NAMES)));
      fields.push(num(FWL('flights.planes.emergency-ring-weight'), 'planes.emWidth', 1, 6, 0.5, function (v) { return v + ' px'; }));
      fields.push(C(FWL('flights.planes.em-colour'), 'planes.em'));
      fields.push(K.Nt('', FW('flights.planes.note-emergency')));
    } else if (step === 'words') {
      var W = d.words, Z = B.sizes(d), F = d.frames;
      var sample = function (tone, text) {
        var st = { color: W[tone], background: F.style === 'none' ? (sc.ground === 'image' ? '#000' : sc.face) : F.fill, fontFamily: '"' + W.face + '", sans-serif', fontSize: Z[tone] + 'px', borderColor: F.line };
        if (tone === 'accent' && W.accent2) Object.assign(st, { background: 'linear-gradient(' + W.accent + ',' + W.accent2 + ') text', color: 'transparent', WebkitBackgroundClip: 'text', backgroundColor: F.fill });
        return K.Sa('', text, st);
      };
      fields.push(K.H(FWK('flights.words.head-typeface')));
      fields.push(K.Sl(FWL('flights.words.face'), W.face, B.FACES.map(function (k) { return { v: k, label: k }; }), function (v) { upd('words.face', v); }));
      fields.push(num(FWL('flights.words.size'), 'words.size', 14, 22, 1, function (v) { return v + ' px'; }));
      fields.push(K.Nt('', FW('flights.words.note-sizes')));
      fields.push(K.H(FWK('flights.words.head-body')));
      fields.push(C(FWL('flights.words.body'), 'words.body')); fields.push(sample('body', FW('flights.words.sample-traffic')));
      fields.push(K.Nt('', FW('flights.words.note-traffic')));
      fields.push(K.H(FWK('flights.words.head-accent')));
      fields.push(C(FWL('flights.words.accent'), 'words.accent')); fields.push(C(FWL('flights.words.accent2'), 'words.accent2', { none: true })); fields.push(sample('accent', FW('flights.words.sample-count')));
      fields.push(K.Nt('', FW('flights.words.note-header')));
      fields.push(K.H(FWK('flights.words.head-quiet')));
      fields.push(C(FWL('flights.words.quiet'), 'words.quiet')); fields.push(sample('quiet', FW('flights.words.sample-live')));
      fields.push(K.Nt('', FW('flights.words.note-footer')));
      fields.push(K.H(FWK('flights.words.head-warning')));
      fields.push(C(FWL('flights.words.warning'), 'words.warning')); fields.push(sample('warning', FW('flights.words.sample-down')));
      fields.push(K.Nt('', FW('flights.words.note-warning')));
    } else if (step === 'frames') {
      var Fr = d.frames, L = B.layout(d);
      fields.push(K.H(FWK('flights.frames.head-frames')));
      fields.push(pick(FWL('flights.frames.style'), 'frames.style', nm(B.FRAME_STYLES, FRAME_NAMES)));
      if (Fr.style === 'picture') {
        var fit = B.pictureFit(d);
        fields.push(K.Fi(FWL('flights.frames.frames-picture'), function (e) {
          var f = e.target.files && e.target.files[0]; if (!f) return;
          readPicture(f, 1200).then(function (v) { upd('frames.image', v); }, function (er) { say(FW('flights.file.not-read', { why: er.message })); });
        }, Fr.image ? FW('flights.frames.pic-set') : FW('flights.frames.pic-none'), 'image/png,image/svg+xml,image/webp', function (pk) { upd('frames.image', pk.url); }));
        fields.push(K.Nt('', FW('flights.frames.pic-note', { w: fit[0], h: fit[1] })));
        fields.push(num(FWL('flights.frames.frames-corners'), 'frames.corner', 4, 32, 1, function (v) { return v + ' px'; }));
        fields.push(num(FWL('flights.frames.opacity'), 'frames.opacity', 0.3, 1, 0.02, pct));
      } else if (Fr.style !== 'none') {
        fields.push(C(FWL('flights.frames.fill'), 'frames.fill'));
        fields.push(num(FWL('flights.frames.opacity'), 'frames.opacity', 0.3, 1, 0.02, pct));
        fields.push(num(FWL('flights.frames.edge'), 'frames.edge', 0, 4, 0.25, function (v) { return v ? v + ' px' : 'none'; }));
        if (Fr.edge && !/^(brass|silver|bronze|gold)$/.test(Fr.style)) fields.push(C(FWL('flights.frames.frames-edge-colour'), 'frames.line'));
      }
      fields.push(num(FWL('flights.frames.pad'), 'frames.pad', 2, 16, 1, function (v) { return v + ' px'; }));
      if (Fr.style !== 'none') {
        fields.push(K.H(FWK('flights.frames.head-the-cards-shadow')));
        fields.push(onOff(FWL('flights.frames.shadow'), 'frames.shadow.on', 'flights.opt.under-it', 'flights.opt.none'));
        if (Fr.shadow && Fr.shadow.on) {
          fields.push(num(FWL('flights.frames.the-cards-shadow-softness'), 'frames.shadow.blur', 0.5, 6, 0.5, function (v) { return v + ' px'; }));
          fields.push(num(FWL('flights.frames.the-cards-shadow-drop'), 'frames.shadow.drop', 0, 8, 1, function (v) { return v + ' px'; }));
          fields.push(num(FWL('flights.frames.the-cards-shadow-strength'), 'frames.shadow.opacity', 0.1, 1, 0.05, pct));
        }
      }
      fields.push(K.H(FWK('flights.frames.head-the-info-card')));
      fields.push(num(FWL('flights.frames.card-width'), 'frames.card.width', 200, 320, 4, function (v) { return v + ' × ' + L.card.inner[3] + ' px'; }));
      fields.push(pick(FWL('flights.frames.card-place'), 'frames.card.place', nm(['auto', 'bottom', 'top'], PLACE_NAMES)));
      fields.push(K.Nt('', Fr.card.place === 'auto'
        ? FW('flights.frames.note-place-auto')
        : FW('flights.frames.note-place', { place: cap(PLACE_NAMES[Fr.card.place]) })));
    }

    return fields;
  }

  // the moving layers alone, or the still ones the bake stores (Panel's two halves), or the whole frame
  function draw(x, d, c) {
    var P = partsOf(d, c), st = c.memo.frame || (c.memo.frame = {}), mode = c.view.mode, fx = c.view.traffic === 'scene' ? sceneSet() : null;
    if (c.layer === 'under') {
      x.clearRect(0, 0, G, G);
      if (P.plate) x.drawImage(P.plate, 0, 0);
      if (P.map && !c.hidden.map && d.map && d.map.on) drawMap(x, d, P.map);
      return;
    }
    if (c.layer === 'live') { drawFrame(x, d, P, c.t, c.hidden, mode, true, { dy: st.dy }, fx); return; }
    drawFrame(x, d, P, c.t, c.hidden, mode, false, st, fx);
  }

  var app = {
    slug: 'flights', title: FW('flights.app.title'), schema: B.SCHEMA,
    // schema 1 -> 2 (the background's numbers), 2 -> 3 (the arm's picture, hub, strength, width)
    migrate: { 1: function (o) { o.design = B.upgrade1(o.design); return o; }, 2: function (o) { o.design = B.upgrade2(o.design); return o; } },
    check: checkDesign, complete: B.complete,
    blank: { note: FW('flights.blank-note'), make: function () { var d = B.preset('blank'); d.name = FW('flights.blank-name'); return d; } },
    // the template table (v192-ed FE2): names and notes are words, per locale, and a preset the
    // file leaves out falls back to the engine's own title and ground-and-arm blurb, exactly as
    // the clock's getter does (clock-host.js). `recommend` is the table's, and it is what makes
    // the host draw the start sheet (host.js: recT gates the sheet prop).
    get templates() {
      var tab = ((root.OrbData || {})['templates:flights@en'] || {}).names || {};
      return B.STARTS.map(function (k) {
        var f = B.startInfo(k), w = tab[k] || {};
        var pd = B.preset(k);
        return { key: k, name: w.name || f.title,
          note: w.note || (B.GROUND_TITLES[pd.scope.ground] + ' · ' + (B.ARMS.find(function (r) { return r[0] === pd.arm.kind; }) || [0, pd.arm.kind])[1]),
          make: function () { return B.preset(k); } };
      });
    },
    get recommend() { return ((root.OrbData || {})['templates:flights@en'] || {}).recommend || undefined; },
    start: 'modern',
    // the depth table (v192-ed FE1): the pane's entry from the app's own `depth:flights` data
    // file, and the three names flights' depths wear. The host hands both to S.Fields; the kit
    // folds with them, and an app that declares neither renders as flat as it does today.
    depth: function (step) { var T = (root.OrbData || {})['depth:flights']; return (T && T[step]) || null; },
    depthTitles: { look: FW('flights.depth.look'), fine: FW('flights.depth.fine'), wm: FW('flights.depth.wm'),
      fineTip: FW('flights.depth.fine-tip'), wmTip: FW('flights.depth.wm-tip') },
    picture: function (d, px) { return B.thumb(d, px); },
    steps: [['scope', FW('flights.step.scope')], ['map', FW('flights.step.map')], ['arm', FW('flights.step.arm')], ['planes', FW('flights.step.planes')], ['words', FW('flights.step.words')], ['frames', FW('flights.step.frames')]],
    // the steps are a Go to menu (v192-ed FE3), the clock's own choice
    nav: 'list',
    parts: [
      { id: 'scope', label: FW('flights.step.scope'), icon: '◎', note: function (d) { return B.GROUND_TITLES[d.scope.ground]; } },
      { id: 'map', label: FW('flights.step.map'), icon: '▦', note: function (d) { return d.map && d.map.on ? cap(MAP_LOOKS[d.map.look]) : FW('flights.part.map-off'); } },
      { id: 'arm', label: FW('flights.step.arm'), icon: '◜', note: function (d) { return d.arm.kind === 'none' ? FW('flights.arm.none') : FW('flights.arm.kind.' + d.arm.kind) + ' · ' + FW('flights.arm.seconds', { n: B.period(d) }); } },
      { id: 'planes', label: FW('flights.step.planes'), icon: '✈', note: function (d) { return d.planes.family === 'custom' ? FW('flights.part.planes-own') : A().families[d.planes.family].title; } },
      { id: 'words', label: FW('flights.step.words'), icon: 'A', note: function (d) { return d.words.face; }, also: ['frames'] },
    ],
    fields: fields,
    views: [
      { key: 'mode', label: FW('flights.view.mode'), tip: FWh('flights.view.mode'), options: MODES, init: 'info' },
      { key: 'range', label: FW('flights.view.range'), tip: FWh('flights.view.range'), init: 2, show: function (d) { return !!(d.map && d.map.on); },
        options: function () {
          return RANGE_NAMES.map(function (r, k) { return [k, r, FW('flights.view.range-tip', { name: r })]; });
        } },
    ],
    // the scope's pages (v1916-editors K3): Roam (the map), Info (a flight's card), Alert; the
    // kit draws them as the preview's Page switcher, and In turn plays them as the orb pages
    pages: { key: 'mode' },
    /* the motion its designs record (motion-preview-design.md): the scene's made-up traffic
     * flying about under the arm in real time, then the first flight's card opening over it */
    scene: function () {
      var out = [], t = 0, at = function (mode, hold) { out.push({ page: mode, t: t, hold: hold, view: { traffic: 'scene' } }); t += hold; };
      for (var i = 0; i < 24; i++) at('roam', 100);
      for (var j = 0; j < 8; j++) at('info', 100);
      at('info', 2400);
      return out;
    },
    play: { fps: function () { return B.SWEEP_FPS; }, what: FW('flights.play.traffic') },
    paceBy: ['mode'],
    layers: true,
    draw: draw,
    bake: function (d, o) {
      if (d.planes.family === 'custom' && !(d.planes.custom && d.planes.custom.image)) return Promise.reject(new Error(FW('flights.planes.need-picture')));
      if (d.arm.kind === 'picture' && !(d.arm.picture && d.arm.picture.image)) return Promise.reject(new Error(FW('flights.arm.need-picture')));
      return B.bake(d, o);
    },
    // the rows; the host adds the measured rate against the sweep's (theme-editor-kit-plan
    // §8.1 ruling 9 took back the rows-only verdict of 2026-11-04)
    fit: function (d) { return { rows: liveRows(d), cap: ROW_CAP }; },
  };

  root.FlightsEditor = { app: app, drawFrame: drawFrame, checkDesign: checkDesign, TRAFFIC: TRAFFIC, where: where, cardDy: cardDy };
  if (root.OrbHost) root.OrbHost.register(app);
})(typeof window !== 'undefined' ? window : globalThis);
