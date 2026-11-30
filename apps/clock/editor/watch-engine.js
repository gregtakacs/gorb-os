// Layered, fully procedural watch-face engine (466×466), built on DialRenderer's materials.
  (() => {
    const P0 = CanvasRenderingContext2D.prototype; if (P0.__wcSafe) return; P0.__wcSafe = 1;
    const rg = P0.createRadialGradient, ar = P0.arc, pa = Path2D.prototype.arc, nn = (v) => (v > 0 ? v : 0);
    P0.createRadialGradient = function (x0, y0, r0, x1, y1, r1) { return rg.call(this, x0, y0, nn(r0), x1, y1, nn(r1)); };
    P0.arc = function (x, y, r, a0, a1, ccw) { return ar.call(this, x, y, nn(r), a0, a1, ccw); };
    Path2D.prototype.arc = function (x, y, r, a0, a1, ccw) { return pa.call(this, x, y, nn(r), a0, a1, ccw); };
  })();
// Stack bottom→top: static movement plate · geartrain (both lit by the inner light) · discs under dial · dial · discs under elevated dials ·
// elevated dials · hands · glass · case & outer light. A design = chapter ring + an ordered list of complications;
// the layout it produces decides where every hand sits and how long it is.
(function () {
  // the clock's words (clock-words.en.js, loaded before this file): the engine's own sentences
  const CW = (k, v) => (window.OrbStudio && window.OrbStudio.words ? window.OrbStudio.words('clock')(k, v) : '\u2039' + k + '\u203a');
  const S = 466, C = 233, DR = 221, WIN = 160, TAU = Math.PI * 2, OFF = 3000;
  const SERIF0 = '"Cormorant Garamond", Georgia, serif', SANS0 = '"IBM Plex Sans", "Helvetica Neue", Arial, sans-serif';
  let SERIF = SERIF0, SANS = SANS0;
  const FONTS = {
    auto: ['Ring default'], garamond: ['Garamond', '"Cormorant Garamond", Georgia, serif'], bodoni: ['Bodoni', '"Bodoni Moda", Didot, serif'],
    plex: ['Plex Sans', SANS0], jost: ['Geometric (Jost)', '"Jost", Futura, sans-serif'], barlow: ['Condensed (Barlow)', '"Barlow Condensed", "Arial Narrow", sans-serif'],
    playfair: ['Playfair Display', '"Playfair Display", Georgia, serif'], cinzel: ['Cinzel (inscription)', '"Cinzel", Georgia, serif'], abril: ['Abril Fatface', '"Abril Fatface", Georgia, serif'], dmserif: ['DM Serif Display', '"DM Serif Display", Georgia, serif'],
    blackletter: ['Blackletter (Unifraktur)', '"UnifrakturMaguntia", serif'], oswald: ['Oswald', '"Oswald", "Arial Narrow", sans-serif'], bebas: ['Bebas Neue', '"Bebas Neue", "Arial Narrow", sans-serif'],
    grotesk: ['Space Grotesk', '"Space Grotesk", sans-serif'], spacemono: ['Space Mono', '"Space Mono", monospace'], michroma: ['Michroma (wide)', '"Michroma", sans-serif'], orbitron: ['Orbitron', '"Orbitron", sans-serif'],
    audiowide: ['Audiowide', '"Audiowide", sans-serif'], syne: ['Syne', '"Syne", sans-serif'], unbounded: ['Unbounded', '"Unbounded", sans-serif'],
    bungee: ['Funky · Bungee', '"Bungee", sans-serif'], bungeeshade: ['Funky · Bungee Shade', '"Bungee Shade", sans-serif'], monoton: ['Funky · Monoton', '"Monoton", sans-serif'], righteous: ['Funky · Righteous', '"Righteous", sans-serif'],
    rubikmono: ['Funky · Rubik Mono', '"Rubik Mono One", sans-serif'], majormono: ['Funky · Major Mono', '"Major Mono Display", monospace'], glitch: ['Funky · Rubik Glitch', '"Rubik Glitch", sans-serif'], rampart: ['Funky · Rampart', '"Rampart One", sans-serif'],
    shrikhand: ['Funky · Shrikhand', '"Shrikhand", serif'], lobster: ['Funky · Lobster', '"Lobster", cursive'], pacifico: ['Funky · Pacifico', '"Pacifico", cursive'], creepster: ['Funky · Creepster', '"Creepster", cursive'],
    blackops: ['Funky · Black Ops', '"Black Ops One", sans-serif'], silkscreen: ['Pixel · Silkscreen', '"Silkscreen", monospace'], pressstart: ['Pixel · Press Start', '"Press Start 2P", monospace'], vt323: ['Pixel · VT323', '"VT323", monospace'],
    // v1.9.5 (owner, 2026-11-27): the faces the old Orb Studio's text-time themes used, by how often
    // (dseg7 300, bigshoulders 148, inter 105, sairastencil 40, montserrat 22, ...); the importer maps to these keys
    dseg7: ['Digital · DSEG7', '"DSEG7 Classic", monospace'], bigshoulders: ['Big Shoulders Display', '"Big Shoulders Display", "Arial Narrow", sans-serif'],
    inter: ['Inter', '"Inter", "Helvetica Neue", Arial, sans-serif'], sairastencil: ['Saira Stencil One', '"Saira Stencil One", sans-serif'],
    montserrat: ['Montserrat', '"Montserrat", sans-serif'], manrope: ['Manrope', '"Manrope", sans-serif'], poppins: ['Poppins', '"Poppins", sans-serif'],
    specialelite: ['Special Elite (typewriter)', '"Special Elite", "Courier New", monospace'], newsreader: ['Newsreader', '"Newsreader", Georgia, serif'],
    cinzeldeco: ['Cinzel Decorative', '"Cinzel Decorative", Georgia, serif'], plexmono: ['IBM Plex Mono', '"IBM Plex Mono", monospace'],
  };
  const FONT_NAME = (k) => { const f = FONTS[k] && FONTS[k][1], m = f && f.match(/"([^"]+)"/); return m ? m[1] : null; };
  const TYPEFACES = Object.fromEntries(Object.entries(FONTS).filter(([k]) => k !== 'auto').map(([k, v]) => [k, v[0]]));
  function setFace(k) { const f = FONTS[k] && FONTS[k][1]; SERIF = f || SERIF0; SANS = f || SANS0; }
  const DAYS = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];
  const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
  const ROMAN = ['XII', 'I', 'II', 'III', 'IIII', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI'];
  const L = () => window.DialRenderer._;
  const cv = (w, h) => { const c = document.createElement('canvas'); c.width = Math.ceil(w); c.height = Math.ceil(h == null ? w : h); return c; };
  const P = (x, y, r, a) => [x + Math.cos(a) * r, y + Math.sin(a) * r];
  const rad = (d) => (d * Math.PI) / 180;
  const rotAbout = (x, y, a) => { const c = Math.cos(a), s = Math.sin(a), dx = x - C, dy = y - C; return [C + dx * c - dy * s, C + dx * s + dy * c]; };
  // inner = axis of the warm sources under the dial ring; outer = direction the room light comes from (canvas radians)
  const LIGHT = { inner: 0, outer: rad(225), outerK: 1 };
  const OUTER0 = rad(225);
  function spun(src, a) { if (!a) return src; const c = cv(S), x = c.getContext('2d'); x.translate(C, C); x.rotate(a); x.translate(-C, -C); x.drawImage(src, 0, 0); x.setTransform(1, 0, 0, 1, 0, 0); return c; }
  const away = (m, L0) => { const a = (L0 || LIGHT).outer + Math.PI; return [Math.cos(a) * m, Math.sin(a) * m]; };
  const moonPhase = (d) => d && d.__moon != null ? d.__moon : ((((d.getTime() - Date.UTC(2000, 0, 6, 18, 14)) / 864e5 / 29.530588853) % 1) + 1) % 1;
  /* The phase a rendered moon (a moon display: a window of 30 tiles) shows on the orb. The orb
   * picks tile k of 30, drawn at phase k / 30, by the moon's age in whole days, from the same new
   * moon and a synodic month in whole seconds (apps/clock/main.c comp_value, MOON_NEW_MOON_S and
   * MOON_SYNODIC_S; orb_stage.c comp_frame_index over moon_age's domain 0..30). Live, the editor
   * draws that tile, not the true phase, so its moon never runs up to a day ahead of the orb's. A
   * moon wheel turns continuously on the orb too and keeps moonPhase; a held pose (previewDate's
   * PREVIEW_MOON, cycleDate, a bake's tile) carries __moon and is drawn as it says. */
  const MOON_NEW_MOON_S = 947182440, MOON_SYNODIC_S = 2551443;
  const moonTile = (d) => { let m = (Math.floor(d.getTime() / 1000) - MOON_NEW_MOON_S) % MOON_SYNODIC_S; if (m < 0) m += MOON_SYNODIC_S; return Math.floor(m / 86400); };
  const moonShown = (d) => d && d.__moon != null ? d.__moon : moonTile(d) / 30;
  // preview helper: every calendar complication steps once per n (date, weekday, month, moon), time stays live
  function cycleDate(base, n) {
    const d = new Date(base.getTime()), dd = (n % 31) + 1, wd = n % 7, mo = n % 12;
    d.getDate = () => dd; d.getDay = () => wd; d.getMonth = () => mo; d.__moon = (n % 30) / 30; d.toDateString = () => 'cycle-' + n;
    return d;
  }
  // Kit preview pose: the marketing look every shipped theme is judged by. Hands at
  // 10:09:36 (both needles off the 12, mirrors reading up), and the moon held at a
  // waxing gibbous -- phase 0.34 lights ~77% of the disc with the terminator clear of
  // both the new-moon empty frame and the full-moon coin, so a shipped preview.png
  // always shows a moon rather than a bare sky.
  // toDateString is overridden on purpose: F.comps and F.dateFlares cache their canvas
  // by date.toDateString(), so a pose that kept the real string would be served the
  // already-cached live-date canvas (tonight's real phase) instead of this one.
  const PREVIEW_MOON = 0.34;
  // The pose carries a fixed day too (v192-ed design, owner ruling R3): a preview date that
  // rode the live calendar drew a different weekday-and-date on every midnight, so the shipped
  // preview and its words rotted with the wall clock. Tuesday 24 November 2026: the day the
  // pose's texts were first captured, a day any calendar reads. This is the PREVIEW pose only:
  // "Live" keeps the real clock (it never calls previewDate), "Pick a time" and the glass's own
  // picked day pass a base and keep that date, and a bake names its instant outright, so the
  // baked bytes are unchanged (bake-parity holds).
  const PREVIEW_DAY = [2026, 10, 24];
  function previewDate(base) {
    const d = base ? new Date(base.getTime()) : new Date(PREVIEW_DAY[0], PREVIEW_DAY[1], PREVIEW_DAY[2]);
    d.setHours(10, 9, 36, 0); d.__moon = PREVIEW_MOON; d.toDateString = () => 'preview-1009';
    return d;
  }
  const TURN = {
    hour: (t) => ((t.getHours() % 12) + t.getMinutes() / 60 + t.getSeconds() / 3600) / 12,
    minute: (t) => (t.getMinutes() + t.getSeconds() / 60) / 60,
    second: (t) => (t.getSeconds() + t.getMilliseconds() / 1000) / 60,
    date: (t) => (t.getDate() - 1) / 31,
    day: (t) => t.getDay() / 7,
    month: (t) => (t.getMonth() + (t.getDate() - 1) / 31) / 12,
    hours24: (t) => (t.getHours() + t.getMinutes() / 60 + t.getSeconds() / 3600) / 24,
  };
  // A GMT hand is a second hour hand wound to another zone: the same 24-hour
  // revolution, offset in WHOLE hours so it still lands squarely on a bezel hour.
  const gmtTurn = (off) => { const o = Math.round(+off || 0); return (t) => ((((t.getHours() + o) % 24) + 24) % 24 + t.getMinutes() / 60 + t.getSeconds() / 3600) / 24; };
  /* D43 P5c: a hand is a complication -- a comps entry { type: 'hand', host, shows } -- placed
   * on the dial or on a sub-dial, in any number. `shows` is what it indicates; it turns by
   * TURN[shows], a GMT hand by gmtTurn(its own offset). */
  const HAND_SHOWS = { hour: 'Hour', minute: 'Minute', second: 'Seconds', hours24: '24-hour', gmt: 'GMT · second time zone', day: 'Day of week', date: 'Date', month: 'Month' };
  // One spec per perimeter scale: splits, which are emphasised, their label, and the tick
  // geometry. Index 0 always sits at 12 o'clock and runs clockwise, matching TURN above.
  const PERIM_SPEC = {
    hours24: { n: 24, maj: (i) => i % 6 === 0, lab: (i) => String(i || 24), fs: 9.5, tw: 2.4, qw: 0.9, tl: 9 },
    date: { n: 31, maj: (i) => (i + 1) % 5 === 0 || i === 30, lab: (i) => String(i + 1), fs: 9, tw: 2.2, qw: 0.8, tl: 8 },
    day: { n: 7, maj: () => true, lab: (i) => DAYS[i], fs: 11, tw: 3, qw: 3, tl: 10 },
  };
  // The panel this dial ships on is a 466x466 CO5300 AMOLED 1.75 in across, so one engine px
  // is 0.095 mm on the wrist. A preview drawn 2.7x the real dial flatters small type, and that
  // is how a dial gets authored with day names nobody can read at arm's length. The composer
  // therefore quotes print sizes in millimetres and can draw the dial at true size.
  const PANEL = { px: S, inch: 1.75, cssInch: 96 };
  const MM_PER_PX = (PANEL.inch * 25.4) / PANEL.px;
  const pxMm = (px) => px * MM_PER_PX;
  /* Legibility (owner 2026-11-02: the dial is 1.75 in across and read from 2-3 ft). The
   * owner's measure is Modern's date window as it shipped before P5d.3c: its figure set at
   * 18 px, a cap height of 1.2 mm (4.5 arcmin at 3 ft, 6.8' at 2 ft). Digits stand ~0.7 em,
   * so no text the dial prints is set below LEGIBLE_PX (18); where a scale cannot fit its
   * labels at that size it prints fewer. */
  const LEGIBLE = { capMm: 1.2, capEm: 0.7 };
  const LEGIBLE_PX = Math.ceil(LEGIBLE.capMm / MM_PER_PX / LEGIBLE.capEm);
  const legible = (px) => Math.max(LEGIBLE_PX, px);
  // CSS px the whole dial occupies at true size, and the zoom factor that means (1.0 = today's
  // 466 px stage). 1 CSS in is nominally 96 px, but the page cannot measure the screen it lands
  // on: Chrome draws 1 CSS px as 1 device px at 100% zoom, so the same 168 px is 1.75 in on a
  // 96 ppi monitor and 0.9 in on a 185 ppi one, and browser zoom shifts it again. True size
  // therefore carries a user calibration, and the composer draws a ruler of RULER_MM the user
  // matches against a real one. The claimed size stays 1.75 in at any calibration — what the
  // calibration decides is whether the CSS px chosen actually realise it on this screen.
  const REAL_CSS = Math.round(PANEL.inch * PANEL.cssInch);
  const REAL_Z = REAL_CSS / PANEL.px;
  const RULER_MM = 40;
  const realCss = (cal) => Math.max(60, Math.round(REAL_CSS * (cal > 0 ? cal : 1)));
  const rulerPx = (cal) => Math.round((RULER_MM / 25.4) * PANEL.cssInch * (cal > 0 ? cal : 1));
  const screenInch = (css, cal) => css / (PANEL.cssInch * (cal > 0 ? cal : 1));

  const SEC_STYLES = { classic: 'Classic counterweight', lollipop: 'Lollipop', ring: 'Open ring', arrowtip: 'Arrow tip', paddle: 'Lume paddle', bolt: 'Lightning', boltarrow: 'Lightning \u00b7 arrow tip', crescent: 'Crescent tail', star: 'Star tail', needle: 'Long needle', station: 'Station · disc at tip', flieger: 'Flieger · three lume discs', disc: 'Lume disc · paddle tail' };
  const HAND_STYLES = { station: 'Station bar', aviator: 'Aviator sword', cathedral: 'Cathedral', poire: 'Poire', fleur: 'Fleur-de-lis', serpentine: 'Serpentine', louis: 'Louis XV', breguet: 'Breguet', spade: 'Spade', leaf: 'Leaf', baton: 'Baton', sword: 'Sword', dauphine: 'Dauphine', pencil: 'Pencil', skeleton: 'Skeleton', framed: 'Framed lume', rails: 'Twin rail', arrow: 'Arrow', broad: 'Broad arrow', crescent: 'Crescent tip', diamond: 'Diamond tip', sunburst: 'Sunburst tip', pierced: 'Pierced ring', pennant: 'Pennant', gen: 'Generated' };
  const HAND_FINISHES = { blued: 'Blued', gilt: 'Gilt', black: 'Black', steel: 'Steel', white: 'White', orange: 'Orange', red: 'Red', magenta: 'Magenta', yellow: 'Yellow', lime: 'Lime', mint: 'Mint', cyan: 'Cyan', violet: 'Violet', royal: 'Royal blue', green: 'Green' };
  const DENSITY = { all: () => true, even: (h) => h % 2 === 0, quarters: (h) => h % 3 === 0, twelve: (h) => h === 0, none: () => false };
  const NUMERALS = { all: 'All twelve', even: 'Even hours', quarters: 'Quarters', twelve: '12 only', none: 'None' };
  const OPENWORK = { none: 'Solid dial', x: 'X bridges', xarch: 'X bridges + arch', cross: 'Cross', star: 'Six spokes', ring: 'Chapter ring only' };
  const SURFACES = { enamel: 'Enamel', guilloche: 'Sunburst', azure: 'Azurage', matte: 'Grained', metal: 'Silvered metal', carbon: 'Carbon · woven', forged: 'Carbon · forged', wave: 'Waves', chart: 'Chart paper' };
  const DIAL_COLORS = {
    cream: ['#efe5cb', '#c9b388'], porcelain: ['#f8f4ea', '#e0d9c8'], ivory: ['#f3ead6', '#d8c9a6'], white: ['#fbfaf7', '#e2e0da'], salmon: ['#efc2a4', '#c98b6a'], sky: ['#c9dcea', '#8eaac2'],
    slate: ['#5a636d', '#2b3036'], navy: ['#2a3f66', '#0f1a2e'], forest: ['#2f5243', '#122219'], burgundy: ['#6b2430', '#2c0b11'], charcoal: ['#2c2823', '#0f0d0a'], black: ['#26241f', '#0c0b09'],
    magenta: ['#ff2a9d', '#a10c5c'], bubblegum: ['#ff9fd2', '#e0559c'], red: ['#ff3b3b', '#a3121a'], tangerine: ['#ff8a1f', '#c24a00'], sunflower: ['#ffd12a', '#d08f00'], acid: ['#e4ff3a', '#93b300'],
    lime: ['#7dff4a', '#2f9e12'], mint: ['#7ff5c8', '#22b383'], turquoise: ['#1fe0c4', '#06807a'], electric: ['#2f7bff', '#0a2fb0'], violet: ['#9a4dff', '#4214a8'], ultraviolet: ['#4b17d6', '#14054a'],
  };
  const COLOR_GROUPS = { classic: ['cream', 'porcelain', 'ivory', 'white', 'salmon', 'sky', 'slate', 'navy', 'forest', 'burgundy', 'charcoal', 'black'], vivid: ['magenta', 'bubblegum', 'red', 'tangerine', 'sunflower', 'acid', 'lime', 'mint', 'turquoise', 'electric', 'violet', 'ultraviolet'] };
  const COLOR_NAMES = Object.fromEntries(Object.keys(DIAL_COLORS).map((k) => [k, k[0].toUpperCase() + k.slice(1)]));
  const NO_TINT = ['cream', 'porcelain', 'ivory', 'white', 'charcoal', 'black'];
  const isHex = (v) => typeof v === 'string' && /^#[0-9a-f]{6}$/i.test(v);
  // the lume ink: a lume finish's own glow, and the colour a new glow starts on (clock-yes 20)
  const LUME_INK = '#e8f4cf';
  const shade = (hex, k) => '#' + [1, 3, 5].map((i) => Math.max(0, Math.min(255, Math.round(parseInt(hex.slice(i, i + 2), 16) * k))).toString(16).padStart(2, '0')).join('');
  function colorEn(base, key) {
    if (isHex(key)) { const n = parseInt(key.slice(1), 16), lum = (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255, dark = lum < 0.5, sat = Math.max(n >> 16, (n >> 8) & 255, n & 255) - Math.min(n >> 16, (n >> 8) & 255, n & 255);
      return { a: key, b: shade(key, dark ? 0.45 : 0.8), ink: dark ? '#f6f3ec' : '#1a140c', stain: 0, dark: dark ? 1 : 0, tint: sat < 18 ? null : key }; }
    if (!DIAL_COLORS[key]) key = 'cream';
    const c = DIAL_COLORS[key], n = parseInt(c[0].slice(1), 16), lum = (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255, dark = lum < 0.5;
    return { a: c[0], b: c[1], ink: dark ? (NO_TINT.includes(key) ? '#efe4c8' : '#f6f3ec') : '#1a140c', stain: 0, dark: dark ? 1 : 0, tint: NO_TINT.includes(key) ? null : c[0] };
  }
  const BEZEL = { mariner: 1, tachy: 1, scallop: 1 }, BEZEL_IN = 193.5;
  const ROUND_MOON = { sphere: 1, graphic: 1, neon: 1 };
  const PLATES = { train: 'Movement default', classic: 'Warm gilt', anthracite: 'Anthracite graining', stripes: 'Geneva stripes', sandblast: 'Sandblasted', carbon: 'Carbon · woven', forged: 'Carbon · forged' };
  const tickTurn = (n) => (!n ? TURN.second : (t) => Math.floor((t.getSeconds() + t.getMilliseconds() / 1000) * n) / n / 60);
  /* D41: a hand's motion -- the path its value travels and the cadence it keeps --
   * read the way the dial reads it. driveUnits is clock_view.c's drive_units for the
   * three time sources (the whole value plus as much of the next finer field as the
   * cadence shows), and motionPose its drive_travel: rotate and the disc turn by
   * value/domain, a retrograde fan stops at its span, a slide travels px. The bake
   * writes the same numbers into the v5 row, so the preview and the glass agree. */
  // the paths any hand can take, wherever it stands (owner, 2026-11-05); a slide runs along a
  // straight track at any angle (0 = rightward, clockwise in degrees). Older slide-x and
  // slide-y are that track at 0 and 90, and canonDesign renames them.
  const MOTION_PATHS = { rotate: 'Rotate', retrograde: 'Retrograde \u00b7 sweeps an arc and flies back', slide: 'Slide \u00b7 along a straight track', disc: 'Turning disc' };
  const CADENCES = { inherit: 'Default', sweep: 'Sweep', step: 'Step', jump: 'Jump', 'stop-to-go': 'Stop-to-go' };
  // a hand's drive: [source, units in one sweep, the source's first value]. D43 P5d.2: every
  // measure a hand can show, so a fan or a slider can carry any of them
  const DRIVE_DOM = { hour: ['hour12', 12], minute: ['minute', 60], second: ['second', 60], hours24: ['hour24', 24], gmt: ['hour24', 24],
    day: ['weekday', 7], date: ['date', 31, 1], month: ['month', 12] };
  /* A day hand on an arc (a retrograde fan, a slide) reads Monday first, Monday at its start and
   * Sunday at its far end, and its printed track does too (TRACK.day); one that turns a whole
   * turn reads Sunday first, as every round day scale prints. The orb's weekday runs Monday 0 ..
   * Sunday 6 (apps/clock/main.c comp_value) and an arc clamps rather than wraps, so this is the
   * order the orb can show on an arc (owner, 2026-11-28); a whole turn the baker turns by six
   * days of its domain instead. */
  const dayArc = (m) => !!m && (m.path === 'retrograde' || m.path === 'slide' || m.path === 'slide-x' || m.path === 'slide-y');
  /* A GMT hand's zone: its stored offset on a whole turn, none on an arc (owner, 2026-11-28). An arc
   * clamps rather than wraps, so the orb cannot carry a zone across midnight on one; the stored
   * value is kept, and returns the moment the hand turns a whole turn again. */
  const gmtZone = (hc) => (dayArc(hc && hc.motion) ? 0 : Math.round(+(hc && hc.offset) || 0));
  const motionOn = (m) => !!m && ((m.path && m.path !== 'rotate') || (m.cadence && m.cadence !== 'inherit'));
  function driveUnits(kind, m, t) {
    const h = t.getHours() % 12, mi = t.getMinutes(), s = t.getSeconds(), fr = t.getMilliseconds() / 1000;
    // the whole units since the domain's start, and the fraction into the next; the
    // calendar measures move once a day (their TURN has no fraction either)
    const h24 = kind === 'gmt' ? ((t.getHours() + Math.round(+m.off || 0)) % 24 + 24) % 24 : t.getHours();
    const v = kind === 'hour' ? h : kind === 'minute' ? mi : kind === 'second' ? s : kind === 'hours24' || kind === 'gmt' ? h24
      : kind === 'day' ? (dayArc(m) ? (t.getDay() + 6) % 7 : t.getDay()) : kind === 'date' ? t.getDate() - 1 : kind === 'month' ? t.getMonth() : s;
    const f = kind === 'hour' || kind === 'hours24' || kind === 'gmt' ? (mi * 60 + s + fr) / 3600 : kind === 'minute' ? (s + fr) / 60
      : kind === 'second' ? fr : kind === 'month' ? (t.getDate() - 1) / 31 : 0;
    switch (m.cadence) {
      case 'step': { const n = Math.max(1, +m.steps | 0); return v + Math.floor(f * n) / n; }
      case 'jump': return v;
      case 'stop-to-go': return Math.min(60, ((v + f) * 600) / (+m.p || 585));
      default: return v + f;
    }
  }
  const SLIDE_TRAVEL = 280;
  // the slide's span and start, px: from -travel/2 to +travel/2 about the arbour unless set
  const slideGeom = (m) => { const tr = +m.travel || SLIDE_TRAVEL; return [m.from != null ? +m.from : -tr / 2, tr]; };
  function motionPose(m, vmax, u) {
    const q = Math.max(0, Math.min(1, u / vmax));
    switch (m.path) {
      case 'retrograde': return { a: rad(+m.start || 0) + rad(m.span != null ? +m.span : 180) * q };
      case 'disc': return { a: rad(+m.start || 0) - (TAU * u) / vmax };
      case 'slide-x': case 'slide-y': { const [f0, tr] = slideGeom(m), o = f0 + tr * q; return { a: 0, d: m.path === 'slide-x' ? [o, 0] : [0, o] }; }
      // D43 P5d.2: a slider face's track at any angle (0 = rightward, clockwise in degrees)
      case 'slide': { const [f0, tr] = slideGeom(m), o = f0 + tr * q, g = rad(+m.angle || 0); return { a: 0, d: [Math.cos(g) * o, Math.sin(g) * o] }; }
      default: return { a: (TAU * u) / vmax };
    }
  }
  const SHAPES = { circle: 'Circle', square: 'Square', hex: 'Hexagon', oct: 'Octagon', slot: 'Slot', arch: 'Arch' };
  /* D43 P5d.3d: the window is retired for the wheel (a date, day or month window is a wheel read
   * through a cutout: canonDesign converts it), and the classic moon disc for the moon wheel.
   * What stays under the two old type names is what is not mechanical: a line of text and a
   * moon redrawn per value -- the Rendered displays. The names are only stored; the catalogue
   * and Layers call them by what they are. */
  const COMP_TYPES = { opening: 'Opening', subdial: 'Subdial', wheel: 'Wheel', cutout: 'Cutout', index: 'Index', window: 'Rendered display · text', moon: 'Rendered display · moon', flare: 'Flare' };
  const FLARE_ICONS = { star: 'Star', spark: 'Spark', bolt: 'Bolt', crown: 'Crown', heart: 'Heart', shield: 'Shield', diamond: 'Diamond', cross: 'Cross', ring: 'Ring', chevron: 'Chevron', triangle: 'Triangle', flame: 'Flame', eye: 'Eye', chevL: 'Chevron left', chevR: 'Chevron right', plus: 'Plus (slim)', swiss: 'Swiss cross', arrowL: 'Arrow left', arrowR: 'Arrow right', rect: 'Rectangle', pill: 'Pill', dot: 'Dot', stick: 'Hockey stick', puck: 'Puck', helmet: 'Helmet', datetext: 'Date (custom format)', text: 'Text logo', arctext: 'Curved text', image: 'Image (upload)' };
  const FLARE_SVG = {
    chevL: 'M20 2h-6.5L4 12l9.5 10H20l-9.5-10z', chevR: 'M4 2h6.5l9.5 10-9.5 10H4l9.5-10z', plus: 'M10.4 3h3.2v7.4H21v3.2h-7.4V21h-3.2v-7.4H3v-3.2h7.4z',
    // the Swiss flag's cross: arms 6 wide, each a sixth longer than wide, 20 across (federal
    // proportions); on a square plate of bgW = bgH = 4/3 the flag is the official 32 to its 20
    swiss: 'M9 2h6v7h7v6h-7v7H9v-7H2V9h7z',
    arrowL: 'M22 9.8H9.5V4.5L2 12l7.5 7.5v-5.3H22z', arrowR: 'M2 9.8h12.5V4.5L22 12l-7.5 7.5v-5.3H2z', rect: 'M1 6.5h22v11H1z', pill: 'M7.5 6.5h9a5.5 5.5 0 0 1 0 11h-9a5.5 5.5 0 0 1 0-11z', dot: 'M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18z',
    // a hockey stick: a thin shaft leaning right, its blade curving along the ice to a rounded toe
    stick: 'M18.2 1.4L20.1 2.3 12.7 18.9Q12.1 22.3 9.6 22.3 6 22.3 3.2 21.6 1.4 21.1 1.8 19.6 2.2 18.3 3.8 18.6 6.6 19.1 10 19Z',
    // a puck seen from a little above: its top face and the band of its edge
    puck: 'M12 5C7 5 3 6.6 3 8.7v6.6C3 17.4 7 19 12 19s9-1.6 9-3.7V8.7C21 6.6 17 5 12 5zm0 1.8c4 0 7 1.1 7 1.9S16 10.6 12 10.6 5 9.5 5 8.7s3-1.9 7-1.9z',
    // a hockey helmet in profile, facing right: the shell, its ear hole, and the cage over the face
    helmet: 'M2.8 13.6C2.8 7.9 7.1 3.6 12.6 3.6 17.4 3.6 20.6 6.8 21.1 10.9H15.2V18.6H13V20.6H5.1C3.8 20.6 2.8 19.6 2.8 18.3ZM7.6 11.6a1.6 1.6 0 1 0 0 3.2 1.6 1.6 0 1 0 0-3.2ZM16.2 12.1H22V13.1H16.2ZM16.2 14.9H21.6V15.9H16.2ZM16.2 17.7H20.6V18.7H16.2ZM18.1 12.1H19.1V20.2H18.1ZM20.4 12.1H21.4V18.4H20.4Z',
    star: 'M12 2l2.9 6.6 7.1.6-5.4 4.7 1.6 7L12 17.3 5.8 20.9l1.6-7L2 9.2l7.1-.6z', spark: 'M12 1c1 6 5 10 11 11-6 1-10 5-11 11-1-6-5-10-11-11 6-1 10-5 11-11z',
    bolt: 'M13.5 1L4 13.5h6.5L9 23l10-13h-6.5z', crown: 'M3 19h18l1.2-12-5.7 4.5L12 3.5l-4.5 8L1.8 7z', heart: 'M12 21.5s-9-5.6-9-12a5 5 0 0 1 9-3 5 5 0 0 1 9 3c0 6.4-9 12-9 12z',
    shield: 'M12 1.5l9 3.4v6.4c0 5.5-3.9 9.8-9 11.7-5.1-1.9-9-6.2-9-11.7V4.9z', diamond: 'M12 1.5l8.5 10.5L12 22.5 3.5 12z', cross: 'M9.5 2h5v7.5H22v5h-7.5V22h-5v-7.5H2v-5h7.5z',
    ring: 'M12 2.5a9.5 9.5 0 1 0 0 19a9.5 9.5 0 1 0 0-19zm0 3.5a6 6 0 1 1 0 12a6 6 0 1 1 0-12z', chevron: 'M2 5l10 7 10-7v5.5l-10 7-10-7z', triangle: 'M2 3.5h20L12 21.5z',
    flame: 'M12 1c1.2 4.4 7 6.6 7 13.3A7 7 0 0 1 5 14.3c0-3.3 2.2-5.6 3.4-7.7 0 2.3 1.1 3.4 2.3 3.4C10.7 6.6 9.8 4.3 12 1z', eye: 'M12 4.5C5.5 4.5 1 12 1 12s4.5 7.5 11 7.5S23 12 23 12s-4.5-7.5-11-7.5zm0 3.7a3.8 3.8 0 1 1 0 7.6a3.8 3.8 0 1 1 0-7.6z',
  };
  let FLARE_P = null;
  // ---------------------------------------------------------------------------
  // Uploaded art. An asset record holds the BYTES plus everything a re-render
  // needs, so a design can be rebuilt from a bundle alone and the art never has
  // to be re-supplied by hand: `dataUrl` is the source of record, `el` is only a
  // session cache of the decoded image, `sha` is the identity the Design ID and
  // the kit manifest reference it by. IMAGES stays as the element view the flare
  // path already reads, so the existing code keeps working.
  // ---------------------------------------------------------------------------
  const ASSETS = new Map();
  const IMAGES = {};
  const INVISIBLE_ALPHA = 6;        // == prep_watch_kit.py INVISIBLE: one rule for "no ink"
  const MAX_ASSET_BYTES = 1.5e6;    // one upload stays well inside what a design file and a theme carry; refuse big files at ingest
  const ASSET_TOTAL_BYTES = 4e6;    // warn past this much art held in the browser
  // FNV-1a-32 over the bytes: an identity for dedupe and for spotting a stale
  // cache, NOT a security claim. The kit manifest asks for a real sha256 too
  // (sha256Of below) and records honestly when the browser will not give one.
  const sha32 = (u8) => { let h = 0x811c9dc5; for (let i = 0; i < u8.length; i++) { h ^= u8[i]; h = (h + (h << 1) + (h << 4) + (h << 7) + (h << 8) + (h << 24)) >>> 0; } return ('0000000' + h.toString(16)).slice(-8); };
  const bytesOf = (dataUrl) => { const b = atob(String(dataUrl).slice(String(dataUrl).indexOf(',') + 1)), u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return u; };
  const textOf = (dataUrl) => { try { return new TextDecoder().decode(bytesOf(dataUrl)); } catch (e) { return ''; } };
  /* SubtleCrypto is absent outside a secure context, file:// included, so the
   * 64-hex digest is best effort. null means "the browser would not", which the
   * manifest records rather than invents. */
  function sha256Of(u8) {
    if (!window.crypto || !window.crypto.subtle || !window.crypto.subtle.digest) return Promise.resolve(null);
    return window.crypto.subtle.digest('SHA-256', u8).then((buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('')).catch(() => null);
  }
  /* A viewBox-only SVG carries no intrinsic size, so the browser's fallback
   * (300x150 in Chrome) silently decides how drawImage scales it: the art lands
   * blurry or gone. Stamp explicit width/height off the viewBox before decode. */
  const isSvgUrl = (u) => /^data:image\/svg/i.test(String(u));
  function svgStamp(dataUrl) {
    const t = textOf(dataUrl);
    const vb = t.match(/viewBox\s*=\s*["']\s*([-\d.eE+]+)[\s,]+([-\d.eE+]+)[\s,]+([-\d.eE+]+)[\s,]+([-\d.eE+]+)\s*["']/);
    if (!vb) return dataUrl;
    const w = +vb[3], h = +vb[4];
    if (!(w > 0 && h > 0)) return dataUrl;
    const tag = t.match(/<svg\b[^>]*>/i);
    if (!tag) return dataUrl;
    let open = tag[0];
    open = /\bwidth\s*=/.test(open) ? open.replace(/\bwidth\s*=\s*["'][^"']*["']/i, 'width="' + w + '"') : open.replace(/<svg/i, '<svg width="' + w + '"');
    open = /\bheight\s*=/.test(open) ? open.replace(/\bheight\s*=\s*["'][^"']*["']/i, 'height="' + h + '"') : open.replace(/<svg/i, '<svg height="' + h + '"');
    const fixed = t.replace(tag[0], open);
    return 'data:image/svg+xml;base64,' + btoa(unescape(encodeURIComponent(fixed)));
  }
  function assetPut(rec) {
    if (!rec || !rec.id || !rec.dataUrl) return null;
    const a = { id: rec.id, name: rec.name || rec.id, mime: rec.mime || (isSvgUrl(rec.dataUrl) ? 'image/svg+xml' : 'image/png'),
      kind: rec.kind || (isSvgUrl(rec.dataUrl) ? 'svg' : 'png'), dataUrl: rec.dataUrl, sha: rec.sha || null,
      w: rec.w || 0, h: rec.h || 0, el: null, missing: false };
    if (!a.sha) { try { a.sha = sha32(bytesOf(a.dataUrl)); } catch (e) { a.sha = 'unread'; } }
    ASSETS.set(a.id, a); return a;
  }
  /* Decode, and for a bitmap drop texels the eye cannot weigh so they cost the
   * device nothing and so prep_watch_kit's fold proof sees the same alpha the
   * bake does. Re-encoding happens once, here -- never per draw. */
  function assetLoad(a, done) {
    const im = new Image();
    im.onload = () => {
      a.missing = false;
      if (a.kind === 'svg') { a.el = im; IMAGES[a.id] = im; a.w = a.w || im.naturalWidth || im.width || 0; a.h = a.h || im.naturalHeight || im.height || 0; if (typeof window.__assetDirty === 'function') window.__assetDirty(a.id); done(a); return; }
      a.w = im.naturalWidth || im.width || 0; a.h = im.naturalHeight || im.height || 0;
      if (!a.w || !a.h) { a.el = im; IMAGES[a.id] = im; done(a); return; }
      let cleaned = a.dataUrl;
      try {
        const c = cv(a.w, a.h), x = c.getContext('2d');
        x.drawImage(im, 0, 0, a.w, a.h);
        const d = x.getImageData(0, 0, a.w, a.h), p = d.data; let faint = 0;
        for (let i = 3; i < p.length; i += 4) if (p[i] > 0 && p[i] < INVISIBLE_ALPHA) { p[i] = 0; faint++; }
        if (faint) { x.putImageData(d, 0, 0); cleaned = c.toDataURL('image/png'); }
      } catch (e) { /* a weird source can taint the canvas: keep the original bytes */ }
      const finish = (el) => { a.el = el; IMAGES[a.id] = el; if (typeof window.__assetDirty === 'function') window.__assetDirty(a.id); done(a); };
      if (cleaned === a.dataUrl) { finish(im); return; }
      a.dataUrl = cleaned; try { a.sha = sha32(bytesOf(cleaned)); } catch (e) { }
      const im2 = new Image();
      im2.onload = () => finish(im2); im2.onerror = () => finish(im); im2.src = cleaned;
    };
    im.onerror = () => { a.missing = true; a.el = null; IMAGES[a.id] = null; done(a); };
    im.src = a.dataUrl;
  }
  /* The one front door for an upload: read, normalise, decode, report. A failure
   * carries the measured numbers, because "your art is too small" only helps if
   * it says how small and how big it needed to be. */
  function assetFromFile(file) {
    return new Promise((res) => {
      if (!file) { res({ error: 'No file chosen' }); return; }
      const mime = String(file.type || '');
      const png = mime === 'image/png', svg = mime === 'image/svg+xml';
      if (!png && !svg) { res({ error: CW('clock.accepted-types-are-image-png-and', { mime: mime || 'unknown' }) }); return; }
      /* Ruling 35, amended by S3b: the studio kit scales a picked picture down to fit
       * 1024 × 1024 and keeps an SVG as the text it arrived as, so the art a design holds
       * is a PNG the site accepts or an SVG the site's rules accept, and the 1.5 MB limit
       * is measured on those bytes rather than on whatever was picked. A picked file the
       * rules refuse is refused by the fit, with the hub's own sentence. An SVG's stamping
       * is moot once the bytes must not change: the fit's width and height say what the
       * viewBox names, and that is what the design records. With no studio kit on the page
       * (the node suite's stub world) today's path runs below, stamping and all. */
      if (window.OrbStudio && typeof window.OrbStudio.fitPicture === 'function') {
        window.OrbStudio.fitPicture(file, { max: 1024 }).then((r) => {
          const url = String((r && r.dataUrl) || '');
          const kept = /^data:image\/svg/i.test(url);
          let n = 0; try { n = bytesOf(url).length; } catch (e) { }
          if (!/^data:image\//i.test(url)) { res({ error: (kept ? CW('clock.that-svg-could-not-be-decoded-name', { name: file.name }) : CW('clock.that-png-could-not-be-decoded-name', { name: file.name })) }); return; }
          if (!kept && n > MAX_ASSET_BYTES) { res({ error: CW('clock.name-is-value-kb-the-limit-is-valuex', { name: file.name, value: (n / 1024).toFixed(0), valuex: (MAX_ASSET_BYTES / 1e6).toFixed(1) }) }); return; }
          let sha = 'unread'; try { sha = sha32(bytesOf(url)); } catch (e) { }
          const stem = (file.name.replace(/\.[a-z0-9]+$/i, '').replace(/[^\w.-]+/g, '-') || 'art').slice(0, 40);
          const a = assetPut({ id: stem + '-' + sha.slice(0, 8), name: file.name, mime: kept ? 'image/svg+xml' : 'image/png', dataUrl: url, sha, w: r.width, h: r.height });
          assetLoad(a, () => a.missing ? res({ error: (kept ? CW('clock.that-svg-could-not-be-decoded-name', { name: file.name }) : CW('clock.that-png-could-not-be-decoded-name', { name: file.name })) }) : res(a));
        }, (er) => res({ error: String((er && er.message) || er || CW('clock.that-file-is-not-a-picture-this')) + ': ' + file.name }));
        return;
      }
      if (file.size > MAX_ASSET_BYTES) { res({ error: CW('clock.name-is-value-kb-the-limit-is-valuex', { name: file.name, value: (file.size / 1024).toFixed(0), valuex: (MAX_ASSET_BYTES / 1e6).toFixed(1) }) }); return; }
      const rd = new FileReader();
      rd.onerror = () => res({ error: CW('clock.that-file-could-not-be-read') });
      rd.onload = () => {
        let url = String(rd.result);
        if (svg) url = svgStamp(url);
        let sha = 'unread'; try { sha = sha32(bytesOf(url)); } catch (e) { }
        const stem = (file.name.replace(/\.[a-z0-9]+$/i, '').replace(/[^\w.-]+/g, '-') || 'art').slice(0, 40);
        const a = assetPut({ id: stem + '-' + sha.slice(0, 8), name: file.name, mime, dataUrl: url, sha });
        assetLoad(a, () => a.missing ? res({ error: (svg ? CW('clock.that-svg-could-not-be-decoded-name', { name: file.name }) : CW('clock.that-png-could-not-be-decoded-name', { name: file.name })) }) : res(a));
      };
      rd.readAsDataURL(file);
    });
  }
  /* L1 (§4.4, ruling 42): the same front door for a picture the owner's library holds. The pick
   * already carries the bytes as a data URL and the SHA-256 the site names them by, so the only
   * thing this does the upload does not is keep them EXACTLY as they arrived — no fitPicture, no
   * re-draw, no SVG stamping, no re-encode. On the next save theme@1 turns that URL back into the
   * same `orb-asset:<sha256>` the design holds and the site stores nothing new. The id is the pick's
   * name and the first eight of its own sha256; the `sha` stays the engine's 8-hex digest of the
   * bytes, computed the way the file path computes it. A mediaType the dial cannot hold, or a
   * picture that will not decode, answers `{ error }` like a refused upload. */
  function assetFromUrl(pick) {
    return new Promise((res) => {
      const url = pick && typeof pick.url === 'string' ? pick.url : '';
      const mime = String((pick && pick.mediaType) || '');
      const png = mime === 'image/png', svg = mime === 'image/svg+xml';
      if (!url || url.slice(0, 5) !== 'data:') { res({ error: CW('clock.that-library-picture-holds-no-bytes') }); return; }
      if (!png && !svg) { res({ error: CW('clock.accepted-types-are-image-png-and', { mime: mime || 'unknown' }) }); return; }
      let sha = 'unread'; try { sha = sha32(bytesOf(url)); } catch (e) { }
      const sha256 = String((pick && pick.sha256) || '');
      const stem = (String(pick.name || 'art').replace(/\.[a-z0-9]+$/i, '').replace(/[^\w.-]+/g, '-') || 'art').slice(0, 40);
      const a = assetPut({ id: stem + '-' + sha256.slice(0, 8), name: pick.name || stem, mime, dataUrl: url, sha });
      assetLoad(a, () => a.missing ? res({ error: (svg ? CW('clock.that-svg-could-not-be-decoded-name', { name: pick.name || '' }) : CW('clock.that-png-could-not-be-decoded-name', { name: pick.name || '' })) }) : res(a));
    });
  }
  const assetGet = (id) => (id ? ASSETS.get(id) || null : null);
  /* Ready means drawable in this session: bytes present AND decoded. A design
   * restored from a bare Design ID holds references with no bytes, and the UI has
   * to be able to say so instead of quietly drawing nothing. */
  const assetReady = (id) => { const a = assetGet(id); return !!(a && a.el && !a.missing); };
  const assetKnown = (id) => !!assetGet(id);
  const assetCount = () => ASSETS.size;
  function assetBytes() { let n = 0; ASSETS.forEach((a) => { n += a.dataUrl.length; }); return n; }
  /* Refuse a bitmap that would be resampled UP into its box: the device still samples
   * hand rotations nearest wherever the AA capability rule says it must (every
   * animated dial, and a sweeping seconds hand on a still one — clock_view.c
   * hand_aa_for), so that loss is plainly visible there and stays the author's call,
   * not a silent default. The scale that matters is the one the chosen fit will
   * actually apply -- cover fills and so magnifies the short axis, contain fits and
   * magnifies nothing, stretch ignores the aspect on each axis. */
  function assetFits(id, w, h, fit, zoom) {
    const a = assetGet(id);
    if (!a) return { ok: false, why: CW('clock.asset-id-is-not-in-this-browser-load', { id: id }) };
    const z = zoom == null ? 1 : Math.max(0.05, +zoom || 1);
    if (a.kind === 'svg') return { ok: true, vector: true, srcW: a.w, srcH: a.h, drawW: w * z, drawH: h * z };
    w = w * z; h = h * z;                        // the zoomed box is the box that gets drawn, so it is the box that gets priced
    const iw = a.w || 1, ih = a.h || 1;
    const f = fit || 'cover';
    const k = f === 'contain' ? Math.min(w / iw, h / ih) : f === 'stretch' ? Math.max(w / iw, h / ih) : Math.max(w / iw, h / ih);
    if (k > 1.02) return { ok: false, upscale: true, fit: f, srcW: a.w, srcH: a.h, drawW: w, drawH: h, scale: +k.toFixed(3),
      why: CW('clock.name-is-w-h-but-f-fills-a-wx-hx-box', { name: a.name, w: a.w, h: a.h, f: f, wx: Math.round(w), hx: Math.round(h), value: k.toFixed(2), iw: Math.ceil(iw * k), ih: Math.ceil(ih * k) }) };
    return { ok: true, fit: f, srcW: a.w, srcH: a.h, drawW: w, drawH: h, scale: +k.toFixed(3) };
  }
  /* Draw centred on (o.x, o.y) into a w×h box. cover fills the box and lets the
   * caller clip (the dial already clips to DR); contain letterboxes inside it;
   * stretch ignores the source aspect. Returns false when the asset cannot draw,
   * so a caller can flag the gap instead of shipping a silently blank layer. */
  /* One implementation of "where does the art actually land", used by the draw path
   * AND by the composer's alignment guide, so the frame on the screen can never drift
   * away from the pixels the engine laid down. zoom multiplies the box the fit runs in,
   * which keeps cover/contain/stretch meaning what they always meant; callers clip
   * separately (artInDial clips to the dial), so zooming in cannot spill past the rehaut. */
  function artBox(id, o) {
    o = o || {};
    const a = assetGet(id);
    const z = o.zoom == null ? 1 : Math.max(0.05, +o.zoom || 1);
    const w = (o.w == null ? 2 * DR : +o.w) * z, h = (o.h == null ? 2 * DR : +o.h) * z;
    let sw = w, sh = h;
    if (a && a.w && a.h) {
      const fit = o.fit || 'cover';
      if (fit === 'cover') { const k = Math.max(w / a.w, h / a.h); sw = a.w * k; sh = a.h * k; }
      else if (fit === 'contain') { const k = Math.min(w / a.w, h / a.h); sw = a.w * k; sh = a.h * k; }
    }
    return { x: +o.x || 0, y: +o.y || 0, w: sw, h: sh, box: w, ok: !!(a && a.w && a.h) };
  }
  function drawAsset(ctx, id, o) {
    const a = assetGet(id);
    if (!a || !a.el || a.missing) return false;
    const b = artBox(id, o);
    if (!(b.w > 0 && b.h > 0)) return false;
    ctx.save();
    if (ctx.imageSmoothingQuality != null) ctx.imageSmoothingQuality = 'high';
    ctx.translate(b.x, b.y);
    if (o.rot) ctx.rotate(o.rot);
    if (o.alpha != null) ctx.globalAlpha *= o.alpha;
    ctx.drawImage(a.el, -b.w / 2, -b.h / 2, b.w, b.h);
    ctx.restore();
    return true;
  }
  /* Art laid into a static layer. The clip is the rehaut, and the rehaut only exists when
   * the composer draws the case: under "none" the author's own image carries the device's
   * metal, and clipping it to the dial circle would cut their case off and leave a black
   * ring in its place -- so the clip opens to the whole panel and their pixels decide where
   * the watch ends. Every art slot (plate backdrop, painted surface, markings, whole dial)
   * draws through here so they behave identically. Returns false when the id has no bytes,
   * letting the caller report the gap instead of shipping a blank layer.
   * o.see: {color, tol, soft} -- a see-through colour. The art is drawn on a layer of its
   * own first and the key erases from that layer alone, so what it opens shows whatever
   * lies under the art (the surface, a painted surface, or the movement under a whole dial),
   * never a hole punched through them.
   * o.adj: {darken, blur, tint:{color, amount}, grad:{from, to, angle, amount}} -- the
   * picture adjustments (clock-yes 21): the layer always exists with one, and the pipeline
   * runs key, blur, darken, colourise, wash, in that order, before the layer is laid down. */
  function artInDial(ctx, id, o) {
    if (!id || !assetReady(id)) return false;
    ctx.save();
    const r = o.clipR == null ? DR : +o.clipR;
    if (r > 0) { ctx.beginPath(); ctx.arc(C, C, r, 0, TAU); ctx.clip(); }
    const see = o.see && isHex(o.see.color) ? o.see : null, adj = adjOf(o.adj);
    // an adjusted picture always draws on a layer of its own: the pipeline works on its pixels
    const lay = (see || adj) ? cv(S) : null, dst = lay ? lay.getContext('2d') : ctx;
    const drew = drawAsset(dst, id, { x: C + (+o.x || 0), y: C + (+o.y || 0), w: o.size == null ? 2 * DR : +o.size, h: o.size == null ? 2 * DR : +o.size,
      fit: o.fit || 'cover', zoom: o.zoom, alpha: o.opacity == null ? 1 : +o.opacity, rot: o.rot });
    if (drew && lay) {
      let use = lay;
      if (see) {
        const kn = parseInt(String(see.color).slice(1), 16);
        try {
          const im = dst.getImageData(0, 0, S, S);
          seeThrough(im.data, kn >> 16, (kn >> 8) & 255, kn & 255, see.tol == null ? SEE_TOL_DEF : +see.tol, see.edge == null ? SEE_EDGE_DEF : +see.edge);
          dst.putImageData(im, 0, 0);
        } catch (e) { /* a tainted canvas keeps the art whole: drawn, just not keyed */ }
      }
      /* clock-yes 21 (Y3): the picture adjustments in their one order -- the key above on
       * the picture's own colours, then blur, darken, colourise, then the wash. Blur is a
       * canvas filter on a COPY of the keyed layer with that layer's own alpha put back
       * texel for texel (adjPicture): colour may spread, edges may not, and a keyed hole
       * stays a hole. A canvas that will not answer getImageData yields no pixel adjustment
       * at all, the key's promise repeated: drawn, not adjusted; the wash reads no pixels
       * and so rides a tainted canvas with the art as it is. */
      if (adj) {
        try {
          if (adj.blur) {
            const bc = cv(S), bx = bc.getContext('2d');
            bx.filter = 'blur(' + adj.blur + 'px)'; bx.drawImage(lay, 0, 0); bx.filter = 'none';
            const bl = bx.getImageData(0, 0, S, S);
            adjPicture(bl.data, dst.getImageData(0, 0, S, S).data, adj);
            bx.putImageData(bl, 0, 0);
            if (adj.grad) gradWash(bx, adj.grad);
            use = bc;
          } else {
            if (adj.darken || adj.tint) { const im = dst.getImageData(0, 0, S, S); adjPicture(im.data, null, adj); dst.putImageData(im, 0, 0); }
            if (adj.grad) gradWash(dst, adj.grad);
          }
        } catch (e) { /* as above: drawn, not adjusted */ }
      }
      ctx.drawImage(use, 0, 0);
    }
    // The surface finish the dial would have worn without the art, laid back over it.
    // surface() prints UNDER the art, so an opaque image buries the texture; this is the
    // author's way to press it in (multiply), brush it on (screen) or both (overlay).
    if (drew) finishOver(ctx, o.finish, r);
    ctx.restore();
    return drew;
  }
  const FINISH_BLENDS = ['multiply', 'screen', 'overlay'];
  /* The see-through key's defaults, in 8-bit units of the widest channel gap from the key
   * colour. Two absolute distances, so moving one never moves the other (owner, 2026-11-05):
   * within TOL a texel is the background and goes clear; from EDGE out it is ink and stays
   * as drawn; between them it is an antialiased mix of the two. */
  const SEE_TOL_DEF = 24, SEE_EDGE_DEF = 160;
  /* The key as a chroma key does it. A mixed texel P is read as coverage t of ink over the
   * key K, t running 0 at tol to 1 at edge: its alpha becomes t, and the key is taken back
   * out of its colour (ink = K + (P - K) / t), so a grey edge pixel between a black tick and
   * a white sheet becomes a part-covered BLACK pixel -- an antialiased edge, not a light rim.
   * edge <= tol is a hard cut. Pure data, so the suite can assert the ramp itself. */
  function seeThrough(px, kr, kg, kb, tol, edge) {
    tol = Math.max(0, +tol || 0); edge = Math.max(0, +edge || 0);
    const K = [kr, kg, kb], span = edge - tol;
    for (let i = 0; i < px.length; i += 4) {
      if (!px[i + 3]) continue;
      const d = Math.max(Math.abs(px[i] - kr), Math.abs(px[i + 1] - kg), Math.abs(px[i + 2] - kb));
      if (d <= tol) { px[i + 3] = 0; continue; }
      if (span <= 0 || d >= edge) continue;
      const t = (d - tol) / span;
      for (let c = 0; c < 3; c++) px[i + c] = Math.max(0, Math.min(255, Math.round(K[c] + (px[i + c] - K[c]) / t)));
      px[i + 3] = Math.round(px[i + 3] * t);
    }
    return px;
  }
  /* The picture adjustments (clock-yes 21, Y3) as the engine reads them: canonDesign keeps
   * the record clamped, this re-reads it defensively the way wordGlow does a design that
   * never met canon. Every field off its default, no adjustment; a colour that is not a
   * hex drops its adjustment, not the record. Blur keeps to half-pixel steps like a glow's
   * softness; the wash's angle is degrees from the right, running clockwise, as a hand's is. */
  function adjOf(a) {
    if (!a || typeof a !== 'object') return null;
    const o = {};
    if (numOk(a.darken) && +a.darken > 0) o.darken = Math.min(1, +a.darken);
    if (numOk(a.blur) && +a.blur > 0) o.blur = Math.min(8, Math.round(+a.blur * 2) / 2);
    const tn = a.tint;
    if (tn && typeof tn === 'object' && isHex(tn.color)) {
      const am = numOk(tn.amount) ? Math.max(0, Math.min(1, +tn.amount)) : 1;
      if (am > 0) o.tint = { color: tn.color, amount: am };
    }
    const gr = a.grad;
    if (gr && typeof gr === 'object' && isHex(gr.from) && isHex(gr.to)) {
      const am = numOk(gr.amount) ? Math.max(0, Math.min(1, +gr.amount)) : 1;
      if (am > 0) o.grad = { from: gr.from, to: gr.to, angle: numOk(gr.angle) ? (((+gr.angle % 360) + 360) % 360) : 0, amount: am };
    }
    return o.darken || o.blur || o.tint || o.grad ? o : null;
  }
  /* The blur pass's promise as data: the blurred texels (px, off the filter copy) take the
   * layer's own alpha (keyed) back texel for texel -- colour spread, edges did not, a keyed
   * hole stays a hole -- and then darken (multiply toward black) and colourise (the texel's
   * luminance carried in the tint colour, mixed toward it by amount), in that order, as the
   * pipeline runs them. The wash is not here: gradWash is pure canvas work. Kept out of the
   * canvas like seeThrough, so the suite can assert the pixels themselves. */
  function adjPicture(px, keyed, a) {
    const dk = a.darken ? 1 - Math.min(1, +a.darken) : 0;
    const tn = a.tint && isHex(a.tint.color) ? a.tint : null;
    const tc = tn && [1, 3, 5].map((i) => parseInt(tn.color.slice(i, i + 2), 16));
    const ta = tn ? (tn.amount == null || tn.amount === '' || !isFinite(+tn.amount) ? 1 : Math.max(0, Math.min(1, +tn.amount))) : 0;
    for (let i = 0; i < px.length; i += 4) {
      if (keyed && keyed !== px) px[i + 3] = keyed[i + 3];
      if (!px[i + 3]) continue;
      if (dk) { px[i] = Math.round(px[i] * dk); px[i + 1] = Math.round(px[i + 1] * dk); px[i + 2] = Math.round(px[i + 2] * dk); }
      if (tn && ta) {
        const lum = 0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2];
        for (let c = 0; c < 3; c++) px[i + c] = Math.round(px[i + c] + (Math.round(tc[c] * lum / 255) - px[i + c]) * ta);
      }
    }
    return px;
  }
  /* The two-colour wash: a linear gradient across the slot at its angle, laid source-atop
   * so it covers the picture's texels and nothing beside them, at its strength. */
  function gradWash(x, g) {
    const a = (+g.angle || 0) * Math.PI / 180, ux = Math.cos(a), uy = Math.sin(a), L = S * Math.SQRT2 / 2;
    const gr = x.createLinearGradient(C - ux * L, C - uy * L, C + ux * L, C + uy * L);
    gr.addColorStop(0, g.from); gr.addColorStop(1, g.to);
    x.save(); x.globalCompositeOperation = 'source-atop'; x.globalAlpha = g.amount == null ? 1 : +g.amount;
    x.fillStyle = gr; x.fillRect(0, 0, S, S); x.restore();
  }
  /* Per-channel window, in 8-bit units, that a colour-key default opens: wide enough to
   * take the antialiased rim of the keyed region, narrow enough to leave a neighbouring
   * tone of the art alone. The composer's slider covers 0-128. */
  const KEY_TOL_DEF = 40;
  /* The key window as data: destination px -> mask alpha. Distance is the widest single
   * channel gap, so a red key stays a red key when the art's green channel drifts. Inside
   * the window the texel is kept whole; across a one-window feather outside it the texel
   * fades, which is what stops the keyed edge reading as a hard cut on antialiased art.
   * Past tol+feather, nothing. Kept out of finishOver so the suite can assert the mask
   * itself, not just what a canvas did with it. */
  function keyMask(src, n, kr, kg, kb, tol, out) {
    const feather = tol * 0.5;
    for (let p = 0, i = 0; p < n; p++, i += 4) {
      const d = i + 3 < src.length ? Math.max(Math.abs(src[i] - kr), Math.abs(src[i + 1] - kg), Math.abs(src[i + 2] - kb)) : 255;
      out[i + 3] = (i + 3 < src.length && src[i + 3] < 8) ? 0
        : d <= tol ? 255 : (feather > 0 && d <= tol + feather) ? Math.round(255 * (1 - (d - tol) / feather)) : 0;
      out[i] = out[i + 1] = out[i + 2] = 0;
    }
    return out;
  }
  /* The colour key. A hex in f.keyColor gates the blend to the art pixels that are that
   * colour, so a two-tone picture can take the carbon weave on its dark half only. The
   * whole-dial blend is untouched: with no key this runs the pass exactly as it shipped
   * before the option existed. With one, the same geometry is laid on a throwaway layer,
   * the texels outside the window are erased from it, and what survives is blended --
   * so a keyed result differs from a plain one only in which pixels made it there.
   * The read is of the COMPOSITED canvas, so the key matches what the author sees: an
   * opacity, a rotation or a zoom applied to the art is already in the pixels tested.
   * A canvas that will not answer getImageData yields no blend, not a silent whole-dial
   * one: an author who asked for a key and did not get one must see that. */
  function finishOver(ctx, f, clipR) {
    if (!f || !f.blend || f.blend === 'off' || FINISH_BLENDS.indexOf(f.blend) < 0) return false;
    if ((f.style || 'enamel') === 'enamel') return false;
    if (!((f.tex == null ? 1 : +f.tex) > 0)) return false;
    if (!isHex(f.keyColor)) return finishTex(ctx, f, clipR);
    const r0 = clipR == null ? DR : +clipR;
    if (!(r0 > 0)) return false;
    const ri = Math.ceil(r0), n2 = Math.max(2, ri * 2);
    let src = null;
    try { src = ctx.getImageData(C - ri, C - ri, n2, n2); } catch (e) { return false; }
    if (!src || !src.data || !src.data.length) return false;
    const kn = parseInt(String(f.keyColor).slice(1), 16);
    const tol = f.keyTol == null ? KEY_TOL_DEF : Math.max(0, Math.min(255, +f.keyTol || 0));
    const msk = cv(n2, n2), mc = msk.getContext('2d');
    const md = mc.createImageData(n2, n2);
    keyMask(src.data, n2 * n2, kn >> 16, (kn >> 8) & 255, kn & 255, tol, md.data);
    mc.putImageData(md, 0, 0);
    const lay = cv(n2, n2), lc = lay.getContext('2d');
    lc.translate(ri - C, ri - C);                       // the dial centre is the layer centre
    if (!finishTex(lc, f, ri)) return false;
    lc.globalCompositeOperation = 'destination-in';
    lc.drawImage(msk, C - ri, C - ri);
    ctx.save();
    ctx.beginPath(); ctx.arc(C, C, r0, 0, TAU); ctx.clip();
    ctx.globalCompositeOperation = f.blend;
    ctx.drawImage(lay, C - ri, C - ri);
    ctx.restore();
    return true;
  }
  /* The finish's texture alone, one composite pass over loaded art. Same geometry the
   * surface() texture block draws -- sunburst rays, azurage rings, grained specks and the
   * travelling conic sheen -- but every stroke lands in the author's target colour under
   * the chosen blend mode instead of the dial's own light/dark pair. enamel has no
   * texture to lay, so it declines. carbon and forged build their look from their own
   * greyscale palette (the weave's lit cells, the forged flakes, the diagonal sheen);
   * those are real geometry, replayed here as the mask and painted in the author's
   * colour, so the two finishes blend like the rest. The colour key lives in the caller
   * above, which decides whether this lands on the art directly or on a masked layer. */
  function finishTex(ctx, f, clipR) {
    if (!f || !f.blend || f.blend === 'off' || FINISH_BLENDS.indexOf(f.blend) < 0) return false;
    const style = f.style || 'enamel';
    if (style === 'enamel') return false;
    const T = f.tex == null ? 1 : +f.tex;
    if (!(T > 0)) return false;
    const mode = f.blend, r = clipR == null ? DR : +clipR, x = C, y = C;
    const hex = isHex(f.color) ? f.color : (mode === 'multiply' ? '#3a2a14' : '#fffaf0');
    const n = parseInt(hex.slice(1), 16), rgb = (n >> 16) + ',' + ((n >> 8) & 255) + ',' + (n & 255);
    const ink = (a) => 'rgba(' + rgb + ',' + Math.min(0.9, a) + ')';
    ctx.save();
    ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.clip();
    ctx.globalCompositeOperation = mode;
    if (style === 'guilloche') {
      const n2 = Math.round(r * 2.6); ctx.lineWidth = 0.6;
      if (mode !== 'screen') { ctx.strokeStyle = ink(0.24 * T); for (let i = 0; i < n2; i += 2) { const q = P(x, y, r, (i / n2) * TAU); ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(q[0], q[1]); ctx.stroke(); } }
      if (mode !== 'multiply') { ctx.strokeStyle = ink(0.20 * T); for (let i = 1; i < n2; i += 2) { const q = P(x, y, r, (i / n2) * TAU); ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(q[0], q[1]); ctx.stroke(); } }
      if (mode !== 'multiply') { const cg = ctx.createConicGradient(LIGHT.outer, x, y);
        [[0, 0.2], [0.25, 0], [0.5, 0.2], [0.75, 0], [1, 0.2]].forEach(([p, a]) => cg.addColorStop(p, ink(Math.min(0.6, a * T)))); ctx.fillStyle = cg; ctx.fillRect(x - r, y - r, 2 * r, 2 * r); }
      if (mode === 'overlay') { const cd = ctx.createConicGradient(LIGHT.outer, x, y);
        [[0, 0], [0.25, 0.18], [0.5, 0], [0.75, 0.18], [1, 0]].forEach(([p, a]) => cd.addColorStop(p, ink(Math.min(0.5, a * T)))); ctx.fillStyle = cd; ctx.fillRect(x - r, y - r, 2 * r, 2 * r); }
    } else if (style === 'azure' || style === 'metal') {
      ctx.lineWidth = 0.7; let i = 0;
      for (let q = 2; q < r; q += style === 'metal' ? 1.2 : 1.5, i++) {
        if (mode === 'screen' && i % 2) continue; if (mode === 'multiply' && !(i % 2)) continue;
        ctx.strokeStyle = ink((i % 2 ? 0.18 : 0.2) * T); ctx.beginPath(); ctx.arc(x, y, q, 0, TAU); ctx.stroke();
      }
      if (mode !== 'multiply') { const cz = ctx.createConicGradient(LIGHT.outer + Math.PI / 2, x, y);
        [[0, 0.16], [0.07, 0], [0.43, 0], [0.5, 0.16], [0.57, 0], [0.93, 0], [1, 0.16]].forEach(([p, a]) => cz.addColorStop(p, ink(Math.min(0.55, a * T)))); ctx.fillStyle = cz; ctx.fillRect(x - r, y - r, 2 * r, 2 * r); }
    } else if (style === 'matte') {
      const R = L().rng((f.seed == null ? 11 : +f.seed) * 7 + 3), n2 = Math.round(r * r * 0.5);
      for (let i = 0; i < n2; i++) { const a = R() * TAU, d = Math.sqrt(R()) * r, up = R() < 0.5;
        if (mode === 'screen' && !up) continue; if (mode === 'multiply' && up) continue;
        ctx.fillStyle = ink(R() * (up ? 0.14 : 0.18) * T); ctx.fillRect(x + Math.cos(a) * d, y + Math.sin(a) * d, 1, 1); }
    } else if (style === 'wave') {
      waveGrooves(ctx, x, y, r, (lw, a) => { ctx.lineWidth = lw; ctx.strokeStyle = ink(a * T); }, mode === 'screen' ? 0 : 0.5, mode === 'multiply' ? 0 : 0.3);
    } else if (style === 'carbon' || style === 'forged') {
      /* The two carbon finishes build their look from a greyscale palette, so there is no
       * light/dark pair to copy -- the value field carbon() computes IS the mask. Same
       * cell pitch, weave angle, flake field and sheen, with each element's brightness
       * turned into an alpha on the author's one colour: multiply keeps what the light
       * missed, screen what it caught, overlay runs both. No base fill is painted, which
       * is what keeps the art visible underneath. */
      const Wv = f.weave || {}, tk = Math.min(1.8, T), La = LIGHT.outer;
      const wa = rad(Wv.ang != null ? +Wv.ang : 0), wsc = Math.max(0.3, Wv.sc != null ? +Wv.sc : 1);
      if (style === 'carbon') {
        /* carbon() paints every cell as a bundle: dark at its two edges, brightest along
         * the middle, the gradient running across the fibres. So the crest (the lit
         * middle) is what screen brushes on and the groove (the dark edges) is what
         * multiply presses in -- both with a floor, because at the default weave angle
         * the two families catch the same light and a pure difference would paint nothing. */
        const c = 8 * wsc, lh = (0.3 + 0.7 * Math.abs(Math.cos(La - wa))) * tk, lv = (0.3 + 0.7 * Math.abs(Math.sin(La - wa))) * tk;
        const crestHz = lh >= lv;
        ctx.save(); ctx.translate(x, y); ctx.rotate(wa); ctx.translate(-x, -y);
        const bundle = (crest, a) => {
          for (let gy = Math.floor((y - r * 1.45) / c) * c; gy < y + r * 1.45; gy += c) for (let gx = Math.floor((x - r * 1.45) / c) * c; gx < x + r * 1.45; gx += c) {
            if (Math.hypot(gx + c / 2 - x, gy + c / 2 - y) > r + c * 1.5) continue;
            const i = Math.round(gx / c), j = Math.round(gy / c), hz = (((i + j) % 4) + 4) % 4 < 2;
            if (hz !== (crest ? crestHz : !crestHz)) continue;    // crest = the family the light favours, groove = the one it passes over
            const g = hz ? ctx.createLinearGradient(0, gy, 0, gy + c) : ctx.createLinearGradient(gx, 0, gx + c, 0);
            const edge = ink(crest ? 0 : a), mid = ink(crest ? a : 0);
            g.addColorStop(0, edge); g.addColorStop(0.5, mid); g.addColorStop(1, edge);
            ctx.fillStyle = g; ctx.fillRect(gx, gy, c + 0.25, c + 0.25);
          }
        };
        if (mode !== 'screen') bundle(false, Math.min(0.5, 0.44 - Math.min(lh, lv) * 0.2));
        if (mode !== 'multiply') bundle(true, Math.min(0.45, 0.12 + Math.max(lh, lv) * 0.32));
        ctx.restore();
      } else {
        const R = L().rng((f.seed == null ? 11 : +f.seed) * 7 + 11);
        const n2 = (2400 * (r / DR) * (r / DR) + 200) / Math.max(0.5, wsc);
        for (let i = 0; i < n2; i++) {
          // consume the flake's whole draw sequence before the pass test, or the two
          // carbon styles would diverge from the field carbon() actually laid down
          const a = R() * TAU, d = Math.sqrt(R()) * (r + 6), px = x + Math.cos(a) * d, py = y + Math.sin(a) * d, rot = R() * Math.PI, fw = (4 + R() * 16) * wsc, fh = (2 + R() * 7) * wsc;
          const fl = Math.pow(Math.abs(Math.cos(rot - La)), 3), v = 12 + 20 * R() + 72 * fl * tk, pts = [];
          for (let q = 0; q < 5; q++) { const aa = (q / 5) * TAU, rr = 0.6 + R() * 0.5; pts.push([Math.cos(aa) * fw / 2 * rr, Math.sin(aa) * fh / 2 * rr]); }
          const caught = v >= 48;
          if (mode === 'multiply' && caught) continue; if (mode === 'screen' && !caught) continue;
          ctx.save(); ctx.translate(px, py); ctx.rotate(rot); ctx.beginPath();
          pts.forEach((q, i2) => { i2 ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]); });
          ctx.closePath(); ctx.fillStyle = ink(caught ? Math.min(0.45, v / 255 * 0.6 * T) : Math.min(0.5, (48 - v) / 48 * 0.4 * T)); ctx.fill(); ctx.restore();
        }
      }
      const lite = mode === 'multiply' ? 0 : Math.min(0.5, 0.14 * tk), shad = mode === 'screen' ? 0 : Math.min(0.5, 0.3 * tk);
      const cg = ctx.createLinearGradient(x - r, y - r, x + r, y + r);
      cg.addColorStop(0, ink(lite)); cg.addColorStop(0.5, ink(0)); cg.addColorStop(1, ink(shad));
      ctx.fillStyle = cg; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
    } else { ctx.restore(); return false; }
    ctx.restore();
    return true;
  }
  /* Alpha-weighted centroid of the ink in a canvas: the same "the hub sits on the
   * pivot" intent bake_clock.py:snap_pivot_to_hub enforces at bake time, applied
   * here so the authored number starts right instead of being corrected later. */
  function inkCentroidOf(canvas) {
    const w = canvas.width, h = canvas.height, x = canvas.getContext('2d');
    let d; try { d = x.getImageData(0, 0, w, h).data; } catch (e) { return [w / 2, h / 2]; }
    let sw = 0, sx = 0, sy = 0;
    for (let i = 3; i < d.length; i += 4) { const a = d[i]; if (!a) continue; const p = (i - 3) / 4, px = p % w, py = (p / w) | 0; sw += a; sx += px * a; sy += py * a; }
    return sw ? [sx / sw, sy / sw] : [w / 2, h / 2];
  }
  /* Tight box around the visible ink, alpha >= 8 so an antialiased halo cannot stretch
   * it. The composer frames this inside the (possibly padded) plane so an author sees
   * the gap between the artwork and an arbour that sits outside it. */
  function inkBoundsOf(canvas) {
    const w = canvas.width, h = canvas.height, x = canvas.getContext('2d');
    let d; try { d = x.getImageData(0, 0, w, h).data; } catch (e) { return [0, 0, w, h]; }
    let x0 = w, y0 = h, x1 = -1, y1 = -1;
    for (let i = 3; i < d.length; i += 4) {
      if (d[i] < 8) continue;
      const p = (i - 3) / 4, px = p % w, py = (p / w) | 0;
      if (px < x0) x0 = px; if (px > x1) x1 = px; if (py < y0) y0 = py; if (py > y1) y1 = py;
    }
    return x1 < 0 ? [0, 0, w, h] : [x0, y0, x1 + 1, y1 + 1];
  }
  /* Snap an art slot to the dial: the Size and offset that lay the image's VISIBLE paint
   * (alpha, after the slot's see-through colour) across the dial's diameter, centred, at the
   * slot's fit and rotation. An SVG drawn on a larger canvas (a 600 box holding a 534 disc)
   * then fills the dial instead of floating inside it. margin says the paint is smaller than
   * the image, which is when the composer snaps on upload by itself; a full-bleed picture
   * keeps the cover fit. Measured on a copy at most 1024 px on its long side. */
  function artSnap(id, fit, see, rotDeg) {
    const a = assetGet(id);
    if (!a || !a.el || !(a.w > 0 && a.h > 0)) return null;
    const q = Math.min(1, 1024 / Math.max(a.w, a.h)), n = cv(Math.max(1, Math.round(a.w * q)), Math.max(1, Math.round(a.h * q)));
    const x = n.getContext('2d');
    try { x.drawImage(a.el, 0, 0, n.width, n.height); } catch (e) { return null; }
    if (see && isHex(see.color)) {
      try {
        const im = x.getImageData(0, 0, n.width, n.height), kn = parseInt(String(see.color).slice(1), 16);
        seeThrough(im.data, kn >> 16, (kn >> 8) & 255, kn & 255, see.tol == null ? SEE_TOL_DEF : +see.tol, see.edge == null ? SEE_EDGE_DEF : +see.edge);
        x.putImageData(im, 0, 0);
      } catch (e) { /* unkeyed measure */ }
    }
    const b = inkBoundsOf(n), x0 = b[0] / q, y0 = b[1] / q, x1 = b[2] / q, y1 = b[3] / q, iw = x1 - x0, ih = y1 - y0;
    if (!(iw > 0 && ih > 0)) return null;
    const k = 2 * DR / Math.max(iw, ih);                 // drawn px per source px
    const size = Math.round(k * (fit === 'contain' || fit === 'stretch' ? Math.max(a.w, a.h) : Math.min(a.w, a.h)));
    const cx = ((x0 + x1) / 2 - a.w / 2) * k, cy = ((y0 + y1) / 2 - a.h / 2) * k, r = (+rotDeg || 0) * Math.PI / 180;
    return { size, x: Math.round(-(cx * Math.cos(r) - cy * Math.sin(r))), y: Math.round(-(cx * Math.sin(r) + cy * Math.cos(r))),
      margin: iw < a.w * 0.98 || ih < a.h * 0.98 };
  }
  /* The hand's length in source pixels: the farthest visible ink measured along
   * the direction the device will point this art, from the arbour. That slice --
   * not the image's frame -- is what Length 100% normalizes to, so a 3000 px
   * export and a 40 px doodle of the same drawing land the same tip on the
   * chapter. th is the standing turn in radians (the author's facing plus the
   * tilt of the subdial the hand rides): rotating the plane about the pivot
   * carries the ink with it, so the slice that reads at the time angle sits at
   * -th in the unrotated image. Measured once per asset and pivot from a copy
   * reduced to at most 512 px; at that size the sub-pixel error is under one
   * sprite pixel at the scales the composer actually draws. */
  function inkTipOf(a, gx, gy, th) {
    const snap = !(isFinite(gx) && isFinite(gy));
    const key = (snap ? 's' : Math.round(gx) + ',' + Math.round(gy)) + '@' + Math.round((th * 180) / Math.PI);
    a._tips = a._tips || {};
    if (a._tips[key] != null) return a._tips[key];
    const s0 = Math.min(1, 512 / Math.max(a.w, a.h)), rw = Math.max(1, Math.round(a.w * s0)), rh = Math.max(1, Math.round(a.h * s0));
    const c = cv(rw, rh), x = c.getContext('2d');
    x.drawImage(a.el, 0, 0, rw, rh);
    let d; try { d = x.getImageData(0, 0, rw, rh).data; } catch (e) { return (a._tips[key] = 0); }
    let px = snap ? NaN : gx * s0, py = snap ? NaN : gy * s0;
    if (snap) {                                                  // no authored arbour: the ink's own centre of mass is the hub
      let sw = 0, sx = 0, sy = 0;
      for (let i = 3; i < d.length; i += 4) { const al = d[i]; if (al < 8) continue; const p = (i - 3) / 4; sw += al; sx += (p % rw) * al; sy += ((p / rw) | 0) * al; }
      if (!sw) return (a._tips[key] = 0);
      px = sx / sw; py = sy / sw;
    }
    const sn = Math.sin(th), cs = Math.cos(th);
    let best = 0;
    for (let i = 3; i < d.length; i += 4) {
      if (d[i] < 8) continue;
      const p = (i - 3) / 4, u = (px - (p % rw)) * sn + (py - ((p / rw) | 0)) * cs;
      if (u > best) best = u;
    }
    return (a._tips[key] = best / s0);
  }
  /* A hand sprite from art. Everything downstream (drawHands, the shadow
   * silhouette, the manifest's pivot/centre/size, prep's integral-margin proof)
   * reads exactly { c, px, py } off handSprite, so an image-backed record takes
   * the same path with no change anywhere else. (px,py) is the authored pivot in
   * sprite pixels, or the hub-ink centroid when the author did not set one.
   *
   * o.fitTo is the reach the tip of this art must land at, in device px -- the
   * length the drawn hand of the same role has at Length 100%, times the author's
   * Length slider. The scale then comes out of the measure in either direction:
   * a huge upload shrinks, a small one enlarges, and the upload's own resolution
   * never decides how long the hand is. With no measurable ink the old fit-to-box
   * still decides, so an art-free stub and a vector frame keep their numbers.
   *
   * The pivot is NOT required to be inside the artwork. A hand whose arbour is
   * hidden behind a subdial, or one drawn so its hub sits off the ink, legitimately
   * puts it outside the visible bbox, and the author must be able to say so. The
   * device rotates the plane about its stored pivot, so the pivot has to sit inside
   * the plane: rather than reject the number, grow the canvas transparently until it
   * does. The ink never moves -- the whole image shifts by the pad and the pivot
   * shifts with it, so the point that lands on the arbour is the same point either
   * way, and prep's _placed() paste at (cx-px, cy-py) needs no change at all. */
  function handSpriteAsset(id, o) {
    const a = assetGet(id);
    if (!a || !a.el || a.missing) return null;
    const maxW = (o && o.maxW) || 466, maxH = (o && o.maxH) || 466;
    const w = a.w, h = a.h; if (!w || !h) return null;
    // zoom is the author's, on top of the fit-to-length fit: the pivot is a point IN
    // the image, so it scales with it and the arbour stays on the same texel. Past 1
    // on a raster that is an upscale, which the composer states rather than hides --
    // the ceiling of 8 keeps a mistyped 800 from allocating a canvas the size of a wall.
    const z = !o || o.zoom == null ? 1 : Math.min(8, Math.max(0.05, +o.zoom || 1));
    const gx = o && o.pivotX, gy = o && o.pivotY;
    const given = gx != null && gy != null && isFinite(+gx) && isFinite(+gy);
    // The standing turn the device applies on top of the data angle: the author's
    // facing, plus the tilt of the subdial this pointer rides on. The measuring
    // pass looks for the tip along that axis, so Length means the same thing for
    // art drawn at 12 and for art drawn across the movement.
    const th = rad(+(o && o.rot0) || 0) + (+(o && o.aimRad) || 0);
    let k;
    if (o && o.fitTo != null && isFinite(+o.fitTo) && +o.fitTo > 0) {
      const tip = inkTipOf(a, given ? +gx : NaN, given ? +gy : NaN, th);
      k = tip > 0.5 ? (+o.fitTo / tip) * z : Math.min(1, maxW / w, maxH / h) * z;
      k = Math.min(k, 3000 / Math.max(w, h));       // no canvas the size of a wall, whatever the two numbers ask for
    } else k = Math.min(1, maxW / w, maxH / h) * z;
    const cw = Math.ceil(w * k), ch = Math.ceil(h * k);
    const c = cv(cw, ch), x = c.getContext('2d');
    if (x.imageSmoothingQuality != null) x.imageSmoothingQuality = 'high';
    x.drawImage(a.el, 0, 0, cw, ch);
    let px = given ? (+gx * k) : NaN, py = given ? (+gy * k) : NaN;
    let snapped = !given;
    if (!isFinite(px) || !isFinite(py)) { const hub = inkCentroidOf(c); px = hub[0]; py = hub[1]; }
    let ink = inkBoundsOf(c);
    // PAD keeps the pivot clear of the plane edge, so a whole-pixel rounding at bake
    // time cannot drop it exactly on the last column the rotator samples.
    const PAD = 2, off = px < PAD || py < PAD || px > cw - PAD || py > ch - PAD;
    if (off) {
      const bx = Math.min(0, Math.floor(px) - PAD), tx = Math.max(cw, Math.ceil(px) + PAD);
      const by = Math.min(0, Math.floor(py) - PAD), ty = Math.max(ch, Math.ceil(py) + PAD);
      const p = cv(tx - bx, ty - by);
      p.getContext('2d').drawImage(c, -bx, -by);
      px -= bx; py -= by; c.width = p.width; c.height = p.height;
      c.getContext('2d').drawImage(p, 0, 0);
      ink = [ink[0] - bx, ink[1] - by, ink[2] - bx, ink[3] - by];
    }
    return { c, px, py, ink, asset: id, name: a.name, srcW: a.w, srcH: a.h, scale: k, zoom: z, rot0: +((o && o.rot0) || 0), snapped, padded: given && off };
  }
  /* Serialise for localStorage and .wckit: the references a Design ID carries,
   * plus the bytes a bundle carries. */
  function assetDump(withBytes) {
    const out = [];
    ASSETS.forEach((a) => { const r = { id: a.id, name: a.name, mime: a.mime, kind: a.kind, sha: a.sha, w: a.w, h: a.h }; if (withBytes) r.dataUrl = a.dataUrl; out.push(r); });
    return out;
  }
  function assetRestore(list) {
    let added = 0, needBytes = 0;
    (Array.isArray(list) ? list : []).forEach((r) => {
      if (!r || !r.id) return;
      const have = ASSETS.get(r.id);
      if (have && (have.el || !r.dataUrl)) return;
      if (!r.dataUrl) { needBytes++; return; }
      assetLoad(assetPut(r), () => { if (typeof window.__assetDirty === 'function') window.__assetDirty(); }); added++;
    });
    return { added, needBytes };
  }
  function assetDrop(id) { ASSETS.delete(id); delete IMAGES[id]; }
  function assetClear() { ASSETS.clear(); for (const k in IMAGES) delete IMAGES[k]; }

  // ---------------------------------------------------------------------------
  // The author's own fonts (v1.9.5, owner: "Can user supplied font be supported? We need that
  // feature."). A font file is UNTRUSTED: it is held to a size (OWN_FONT_MAX_BYTES), its magic bytes
  // must name a WOFF2, WOFF, TrueType or OpenType font (the declared type is never believed: the
  // data URL is rebuilt from the sniffed one), and it reaches the page only as bytes through
  // FontFace -- never as CSS text, never as a URL. The name a menu shows is the font's own family
  // name (its `name` table, where the browser can read it) or the file's, with control and bidi
  // characters stripped and the length capped. A design carries at most OWN_FONTS_MAX of them, as
  // `fonts` beside its `assets`: the bytes travel with it (a library entry, a theme, the site), the
  // bake draws with them offline, and the orb never needs them (the words are baked into images).
  // A key is 'own' + the bytes' 8-hex FNV identity: the same file is the same font everywhere.
  // ---------------------------------------------------------------------------
  const OWN_FONT_MAX_BYTES = 2 * 1024 * 1024, OWN_FONTS_MAX = 4, OWN_NAME_MAX = 40;
  const OWN = new Map();                     // key -> { key, name, mime, dataUrl, family, ready, failed }
  const OWN_KEY = /^own[0-9a-f]{8}$/;
  const isOwnFont = (k) => typeof k === 'string' && OWN_KEY.test(k);
  function fontSniff(u8) {
    if (!u8 || u8.length < 12) return null;
    const t = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
    if (t === 'wOF2') return 'font/woff2';
    if (t === 'wOFF') return 'font/woff';
    if (t === 'OTTO') return 'font/otf';
    if ((u8[0] === 0 && u8[1] === 1 && u8[2] === 0 && u8[3] === 0) || t === 'true') return 'font/ttf';
    return null;                              // a collection (ttcf), a picture, a page, anything else
  }
  // a name a menu may show: no control, format (bidi, zero-width) or separator characters, one line, capped
  function fontNameClean(s) {
    const t = Array.from(String(s == null ? '' : s).replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\p{Co}\p{Cn}]/gu, '').replace(/\s+/g, ' ').trim());
    return (t.length > OWN_NAME_MAX ? t.slice(0, OWN_NAME_MAX).join('').trim() + '…' : t.join(''));
  }
  // the family name in an sfnt's `name` table: the typographic family (16), else the family (1);
  // Windows (UTF-16BE) or Mac Roman records. Every read is bounds-checked; a malformed table is no name.
  function sfntFamily(u8) {
    try {
      const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength), n = dv.getUint16(4);
      if (n > 512) return '';
      let off = -1, len = 0;
      for (let i = 0; i < n; i++) { const r = 12 + i * 16; if (r + 16 > u8.length) return ''; if (dv.getUint32(r) === 0x6e616d65) { off = dv.getUint32(r + 8); len = dv.getUint32(r + 12); } }
      return off < 0 ? '' : nameTableFamily(u8.subarray(off, Math.min(u8.length, off + len)));
    } catch (e) { return ''; }
  }
  function nameTableFamily(t) {
    try {
      const dv = new DataView(t.buffer, t.byteOffset, t.byteLength), count = dv.getUint16(2), store = dv.getUint16(4);
      const pick = {};
      for (let i = 0; i < count && 6 + i * 12 + 12 <= t.length; i++) {
        const r = 6 + i * 12, plat = dv.getUint16(r), enc = dv.getUint16(r + 2), id = dv.getUint16(r + 6), ln = dv.getUint16(r + 8), o = store + dv.getUint16(r + 10);
        if ((id !== 16 && id !== 1) || o + ln > t.length || ln > 512) continue;
        let s = '';
        if (plat === 3 || plat === 0) { for (let j = 0; j + 1 < ln; j += 2) s += String.fromCharCode((t[o + j] << 8) | t[o + j + 1]); }
        else if (plat === 1 && enc === 0) { for (let j = 0; j < ln; j++) s += t[o + j] < 128 ? String.fromCharCode(t[o + j]) : ''; }
        else continue;
        if (s && !pick[id]) pick[id] = s;
      }
      return pick[16] || pick[1] || '';
    } catch (e) { return ''; }
  }
  // a WOFF's `name` table is zlib-compressed: inflated where the browser can (DecompressionStream)
  async function woffFamily(u8) {
    try {
      const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength), n = dv.getUint16(12);
      if (n > 512) return '';
      for (let i = 0; i < n; i++) {
        const r = 44 + i * 20; if (r + 20 > u8.length) return '';
        if (dv.getUint32(r) !== 0x6e616d65) continue;
        const off = dv.getUint32(r + 4), comp = dv.getUint32(r + 8), orig = dv.getUint32(r + 12);
        if (off + comp > u8.length || orig > 1 << 20) return '';
        const raw = u8.subarray(off, off + comp);
        if (comp === orig) return nameTableFamily(raw);
        if (typeof DecompressionStream !== 'function') return '';
        const out = new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());
        return out.length === orig ? nameTableFamily(out) : '';
      }
    } catch (e) { /* no readable name: the file's stands */ }
    return '';
  }
  const fileStem = (s) => String(s || '').replace(/\.(woff2?|ttf|otf)$/i, '');
  const b64Of = (u8) => { let s = ''; for (let i = 0; i < u8.length; i += 32768) s += String.fromCharCode.apply(null, u8.subarray(i, i + 32768)); return btoa(s); };
  const ownMenuLabel = (name) => CW('clock.own-font-label', { name });
  function ownRegister(a) {
    FONTS[a.key] = [ownMenuLabel(a.name), '"' + a.family + '", ' + SANS0];
    TYPEFACES[a.key] = FONTS[a.key][0];
  }
  function ownUnregister(key) { delete FONTS[key]; delete TYPEFACES[key]; }
  /* The one front door: bytes (from a file or a data URL) in, { key, name } or { error } out, never
   * an exception. `name` is the file's name (or the library's); the font's own wins where it reads. */
  async function ownFontAdd(src) {
    let u8 = null;
    try {
      if (src && src.file) {
        if (src.file.size > OWN_FONT_MAX_BYTES) return { error: CW('clock.own-font-too-big', { name: fontNameClean(src.file.name), kb: Math.round(src.file.size / 1024), max: OWN_FONT_MAX_BYTES / 1048576 }) };
        u8 = new Uint8Array(await src.file.arrayBuffer());
      } else if (src && typeof src.dataUrl === 'string' && src.dataUrl.slice(0, 5) === 'data:' && src.dataUrl.indexOf(';base64,') > 0) {
        if (src.dataUrl.length > OWN_FONT_MAX_BYTES * 1.4 + 64) return { error: CW('clock.own-font-too-big', { name: fontNameClean(src.name), kb: Math.round(src.dataUrl.length * 3 / 4 / 1024), max: OWN_FONT_MAX_BYTES / 1048576 }) };
        u8 = bytesOf(src.dataUrl);
      }
    } catch (e) { u8 = null; }
    const fname = fontNameClean(fileStem(src && (src.file ? src.file.name : src.name)));
    if (!u8) return { error: CW('clock.own-font-unreadable', { name: fname || '?' }) };
    if (u8.length > OWN_FONT_MAX_BYTES) return { error: CW('clock.own-font-too-big', { name: fname || '?', kb: Math.round(u8.length / 1024), max: OWN_FONT_MAX_BYTES / 1048576 }) };
    const mime = fontSniff(u8);
    if (!mime) return { error: CW('clock.own-font-not-a-font', { name: fname || '?' }) };
    const key = 'own' + sha32(u8), have = OWN.get(key), used = src && Array.isArray(src.used) ? src.used.filter(isOwnFont) : [];
    // a design carries at most OWN_FONTS_MAX: a new one past that is refused before it is held
    if (used.indexOf(key) < 0 && used.length >= OWN_FONTS_MAX) return { error: CW('clock.own-fonts-cap', { max: OWN_FONTS_MAX }) };
    if (have && have.ready) return { key, name: have.name, mime: have.mime, added: false };
    const own = fontNameClean(mime === 'font/woff2' ? '' : mime === 'font/woff' ? await woffFamily(u8) : sfntFamily(u8));
    const name = own || fname || CW('clock.own-font');
    const a = { key, name, mime, dataUrl: 'data:' + mime + ';base64,' + b64Of(u8), family: 'OrbOwn-' + key.slice(3), ready: false, failed: false };
    const r = await ownLoad(a, u8);
    if (!r) return { error: CW('clock.own-font-browser-refused', { name: fname || name }) };
    OWN.set(key, a); ownRegister(a);
    return { key, name, mime, added: true };
  }
  // the bytes through FontFace and into document.fonts; false when the browser will not read them
  async function ownLoad(a, u8) {
    if (typeof FontFace !== 'function' || typeof document === 'undefined' || !document.fonts) return false;
    try {
      const ff = new FontFace(a.family, u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength));
      await ff.load();
      document.fonts.add(ff);
      a.ready = true; a.face = ff;
      return true;
    } catch (e) { a.failed = true; return false; }
  }
  let ownPending = [];
  /* A design's `fonts` back into the registry, synchronously named (so the serializer keeps the
   * keys that point at them) and loaded in the background; a record that is not a font this
   * editor takes -- too big, a lying type, a key that does not match its bytes, past the cap --
   * is skipped and counted, and the rest stand. A font the browser will not load is taken back
   * out when that is known, and the face is redrawn through __assetDirty either way. */
  function ownFontRestore(list) {
    let added = 0, refused = 0, taken = 0;
    (Array.isArray(list) ? list : []).forEach((r) => {
      if (!r || typeof r !== 'object' || !isOwnFont(r.id) || typeof r.dataUrl !== 'string') { refused++; return; }
      if (taken >= OWN_FONTS_MAX) { refused++; return; }
      if (OWN.has(r.id) && !OWN.get(r.id).failed) { taken++; return; }
      let u8 = null;
      try { u8 = r.dataUrl.length <= OWN_FONT_MAX_BYTES * 1.4 + 64 && r.dataUrl.slice(0, 5) === 'data:' ? bytesOf(r.dataUrl) : null; } catch (e) { u8 = null; }
      const mime = u8 && u8.length <= OWN_FONT_MAX_BYTES ? fontSniff(u8) : null;
      if (!mime || 'own' + sha32(u8) !== r.id) { refused++; return; }
      const a = { key: r.id, name: fontNameClean(r.name) || CW('clock.own-font'), mime, dataUrl: 'data:' + mime + ';base64,' + b64Of(u8), family: 'OrbOwn-' + r.id.slice(3), ready: false, failed: false };
      OWN.set(a.key, a); ownRegister(a); taken++; added++;
      const p = ownLoad(a, u8).then((ok) => { if (!ok) ownUnregister(a.key); if (typeof window.__assetDirty === 'function') window.__assetDirty(); return ok; });
      ownPending.push(p);
    });
    return { added, refused };
  }
  // every font a restore started, settled: the bake waits on this before it draws a word
  function ownFontsReady() { const p = ownPending; ownPending = []; return Promise.all(p).then((r) => r.every(Boolean)); }
  // the own fonts a design names (its words, windows, wheels and scales), in first-use order
  function ownFontsOf(D) {
    const out = [];
    const see = (k) => { if (isOwnFont(k) && out.indexOf(k) < 0) out.push(k); };
    (D && Array.isArray(D.comps) ? D.comps : []).forEach((c) => {
      if (!c) return;
      see(c.font); see(c.wfont);
      if (c.scale) { see(c.scale.font); see(c.scale.font12); see(c.scale.fontQ); }
    });
    see(D && D.font); see(D && D.n12Font); see(D && D.nQFont);
    return out;
  }
  // what a design file carries for those keys: the bytes as one canonical data URL each
  function ownFontDump(keys) {
    return (keys || []).slice(0, OWN_FONTS_MAX).map((k) => OWN.get(k)).filter((a) => a && a.ready).map((a) => ({ id: a.key, name: a.name, mime: a.mime, dataUrl: a.dataUrl }));
  }
  const ownFontGet = (k) => { const a = OWN.get(k); return a ? { key: a.key, name: a.name, mime: a.mime, ready: a.ready, failed: a.failed } : null; };
  function ownFontClear() { OWN.forEach((a) => { ownUnregister(a.key); try { if (a.face && document.fonts) document.fonts.delete(a.face); } catch (e) { } }); OWN.clear(); ownPending = []; }

  const COMP_STYLES = {
    opening: { bevel: 'Bevelled', lip: 'Lit lip (centred)', frame: 'Gilt frame', plain: 'Plain cut' },
    subdial: { enamel: 'Enamel', guilloche: 'Sunburst', azure: 'Azurage', matte: 'Grained', metal: 'Silvered metal', carbon: 'Carbon · woven', forged: 'Carbon · forged', transparent: 'Transparent · no plate (art lives in the dial)' },
    window: { frame: 'Gilt frame', bevel: 'Bevelled', plain: 'Plain cut' },
    moon: { classic: 'Navy & gold', silver: 'Silver night', black: 'Black sky', sphere: 'Realistic sphere', graphic: 'Graphic', neon: 'Neon' },
    flare: { print: 'Printed', applied: 'Applied metal', lume: 'Lume', engraved: 'Engraved' },
    wheel: { print: 'Printed disc' },
    cutout: { frame: 'Gilt frame', bevel: 'Bevelled', lip: 'Lit lip', plain: 'Plain cut' },
  };
  /* D43 P5d.3: a wheel is a printed disc for any measure -- or one digit of it -- turning
   * under a face, read through the cutouts it owns (a wheel's pointer is its cutout, the
   * way a face's pointer is its hand). WHEEL_SHOWS is what it can show; wheelSpec gives
   * its figures (n of them, label(i)) and where it stands at an instant: a continuous index
   * whose whole part is the figure under the reference cutout. A tens wheel of the date
   * runs 0..3, its units wheel 0..9 -- a big date is two of them behind joined cutouts. */
  const WHEEL_SHOWS = { date: 'Date', day: 'Day of week', month: 'Month', year: 'Year', hour: 'Hour', hours24: '24-hour', minute: 'Minute', second: 'Seconds', moon: 'Moon phase' };
  const WHEEL_DIGITS = { whole: 'Whole', thousands: 'Thousands', hundreds: 'Hundreds', tens: 'Tens', units: 'Units' };
  const WHEEL_SRC = { date: 'date', day: 'weekday', month: 'month', year: 'year', hour: 'hour12', hours24: 'hour24', minute: 'minute', second: 'second', moon: 'moon_age' };
  const SYNODIC = 29.530588853;
  const WHEEL_FORMS = { disc: 'Disc', ring: 'Ring', barrel: 'Barrel' };
  /* D43 P5d.3g: a wheel's figures stand at any angle to its ring -- `fang` degrees from tops-out
   * (0 tops to the rim, 90 and -90 along the tangent, 180 tops to the centre) with face 'ring' --
   * or level where the wheel reads (face 'up', the default), which follows Reads at. The older
   * 'out' and 'in' are fang 0 and 180, and canon writes them so. */
  const WHEEL_FACES = { up: 'Level where it reads', ring: 'At an angle to the ring' };
  // D43 P5d.3m: a wheel's look beyond its colours -- ticks at its figures, which figures carry a label,
  // a rim line in an accent colour, how its face is finished, and (exposed) the index it is read at
  const WHEEL_TICKS = { none: 'None', major: 'At labelled figures', all: 'At every figure', between: 'Between figures', both: 'At and between' };
  // where a tick stands across the band: from an edge (or both), or centred on the figures' radius
  const TICK_POS = { outer: 'Outer edge', inner: 'Inner edge', both: 'Both edges', centre: 'On the figures' };
  const WHEEL_RIMS = { none: 'None', line: 'Line', double: 'Double line' };
  const RIM_POS = { outer: 'Outer edge', inner: 'Inner edge', both: 'Both edges' };
  /* P5d.3n: an index is its own part, painted on the crystal at its wheel's reading point: a plain
   * line, a glowing laser with its two pips, the laser under a smoked lens, the pips alone, or a
   * reading frame. It spans its own wheel or every whole wheel sharing that centre and point. */
  const INDEX_STYLES = { line: 'Line', laser: 'Laser', lens: 'Laser lens', pips: 'Pips', frame: 'Frame' };
  const INDEX_SPANS = { all: 'Every ring it crosses', own: 'Its own wheel' };
  const WHEEL_FINISHES = { flat: 'Flat', gradient: 'Gradient', sunray: 'Sunray' };
  const FACE_SNAPS = [['Tops out', 0], ['Tangent ↻', 90], ['Tops in', 180], ['Tangent ↺', -90]];
  const normDeg = (d) => { d = ((+d % 360) + 540) % 360 - 180; return d === -180 ? 180 : d; };
  // D43 P5d.3f: how a cutout lies -- with its wheel's figures (level where they are level, along the
  // ring where they follow it, and turned with their turn), or level, or along the ring, whatever they do
  const CUT_LIES = { auto: 'With the figures', level: 'Level', ring: 'Along the ring' };
  const WHEEL_STYLES = { bold: 'Bold', regular: 'Regular', italic: 'Italic', bolditalic: 'Bold italic' };
  const dimOf = (t) => new Date(t.getFullYear(), t.getMonth() + 1, 0).getDate();
  const yearLen = (t) => (new Date(t.getFullYear() + 1, 0, 1) - new Date(t.getFullYear(), 0, 1)) / 864e5;
  const dayFrac = (t) => (t.getHours() * 3600 + t.getMinutes() * 60 + t.getSeconds() + t.getMilliseconds() / 1000) / 86400;
  /* A wheel's figures and where it stands. `at(t)` is the figure index at t: it holds its
   * figure and, in the last unit before the figure changes, rolls on to the next one (the
   * dial's CLK_CAD_ROLL, apps/clock/main.c) -- forward round the wheel, to the value the
   * calendar really goes to (the 28th of a February runs on to the 1st). `idx(v)` is a
   * value's figure, `unit` the source's unit in ms. A digit reads the number the dial
   * shows: a 12-hour wheel's 0 is 12, a month is 1..12. The moon is a disc with two moons,
   * a half turn per lunation: 60 figure places, continuous. */
  function wheelSpec(shows, digit, blank0) {
    if (shows === 'moon') { const at = (t) => moonPhase(t) * SYNODIC; return { n: 60, dg: 'whole', unit: 864e5, moon: true, lab: () => '', at, held: (t) => Math.floor(at(t)), since: (t) => (at(t) % 1) * 864e5 }; }
    let dg = WHEEL_DIGITS[digit] && digit !== 'whole' ? digit : 'whole';
    if (shows === 'year' && dg === 'whole') dg = 'units';       // a year has no ring of its own: it reads by digit
    // the measure's whole value at t (an integer), the fraction of its unit gone, and the next value
    const W = {
      date: { n: 31, v: (t) => t.getDate(), f: dayFrac, unit: 864e5, lab: (i) => String(i + 1), off: 1, next: (t, v) => (v >= dimOf(t) ? 1 : v + 1) },
      day: { n: 7, v: (t) => t.getDay(), f: dayFrac, unit: 864e5, lab: (i) => DAYS[i] },
      month: { n: 12, v: (t) => t.getMonth(), f: (t) => (t.getDate() - 1 + dayFrac(t)) / dimOf(t), unit: 864e5 * 31, lab: (i) => MONTHS[i], show1: true },
      year: { n: 10000, v: (t) => t.getFullYear(), f: (t) => ((t - new Date(t.getFullYear(), 0, 1)) / 864e5) / yearLen(t), unit: 864e5 * 365, lab: String, next: (t, v) => v + 1 },
      hour: { n: 12, v: (t) => t.getHours() % 12, f: (t) => (t.getMinutes() * 60 + t.getSeconds()) / 3600, unit: 36e5, lab: (i) => String(i || 12), h12: true },
      hours24: { n: 24, v: (t) => t.getHours(), f: (t) => (t.getMinutes() * 60 + t.getSeconds()) / 3600, unit: 36e5, lab: (i) => String(i) },
      minute: { n: 60, v: (t) => t.getMinutes(), f: (t) => (t.getSeconds() + t.getMilliseconds() / 1000) / 60, unit: 6e4, lab: (i) => String(i).padStart(2, '0') },
      second: { n: 60, v: (t) => t.getSeconds(), f: (t) => t.getMilliseconds() / 1000, unit: 1e3, lab: (i) => String(i).padStart(2, '0') },
    }[shows] || null;
    if (!W) return null;
    const off = W.off || 0, next = W.next || ((t, v) => (v + 1) % W.n);
    const place = { units: 1, tens: 10, hundreds: 100, thousands: 1000 }[dg];
    const shown = (v) => (W.h12 ? v || 12 : W.show1 ? v + 1 : v);
    const fig = dg === 'whole' ? (v) => v - off : (v) => Math.floor(shown(v) / place) % 10;
    // a digit wheel carries as many figures as that digit of the shown number ever reads
    const n = dg === 'whole' ? W.n : shows === 'year' || dg !== 'tens' ? 10
      : Math.max(Math.floor(Math.max(...Array.from({ length: W.n }, (_, i) => shown(i + off))) / 10) + 1, 2);
    const at = (t) => { const v = W.v(t), a = fig(v), b = fig(next(t, v)); return a + ((((b - a) % n) + n) % n) * W.f(t); };
    // a jumping wheel stands on its figure; `since` is how long ago the unit turned, for its ease
    return { n, dg, unit: W.unit, at, idx: fig, held: (t) => fig(W.v(t)), since: (t) => W.f(t) * W.unit, lab: dg === 'whole' ? W.lab : (i) => (dg === 'tens' && i === 0 && blank0 ? '' : String(i)) };
  }
  /* The metal an aperture's raised frame is struck in -- the 'frame' style on an
   * opening or a window. Gilt is the movement's own finish and stays the default;
   * each other entry is a standing hi/mid/lo gradient so the ring still reads as
   * metal under the lights instead of a flat crayon line. */
  const FRAME_COLORS = { gilt: 'Gilt (movement metal)', steel: 'Steel', rose: 'Rose gold', rhodium: 'White gold', gunmetal: 'Gunmetal', black: 'Blackened' };
  const FRAME_PALS = {
    steel: { hi: '#f4f6f8', mid: '#8b9198', lo: '#3a3e44' },
    rose: { hi: '#f6cbb6', mid: '#a8705e', lo: '#5d3122' },
    rhodium: { hi: '#f7f9fb', mid: '#b3b9c0', lo: '#4a5057' },
    gunmetal: { hi: '#d4d7db', mid: '#7f858c', lo: '#2c3034' },
    black: { hi: '#6a6a68', mid: '#232120', lo: '#080706' },
  };
  /* A date magnifier on the crystal over a cutout. The wheel turns under its window on the
   * orb, so nothing can resample the pixels below: the figures are cut larger instead (mag)
   * and the window kept to one figure, and the glass is drawn on the crystal plane above
   * the hands, where a cyclops sits. */
  const LENSES = { none: 'None', cyclops: 'Cyclops · 2.5× style', bubble: 'Bubble' };
  const LENS_MAG = { cyclops: 1.5, bubble: 1.35 };
  function drawLens(ctx, hole) {
    const b = holeBox(hole), cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2, la = LIGHT.outer, lx = Math.cos(la), ly = Math.sin(la);
    ctx.save(); ctx.translate(cx, cy);
    const path = hole.lens === 'bubble'
      ? (() => { const r = Math.max(b[2] - b[0], b[3] - b[1]) * 0.75 + 4; return { r, f: (x) => { x.beginPath(); x.arc(0, 0, r, 0, TAU); } }; })()
      : (() => { const w = (b[2] - b[0]) * 1.3 + 8, h = (b[3] - b[1]) * 1.3 + 8, rr = Math.min(w, h) * 0.3, r = Math.max(w, h) / 2;
        return { r, f: (x) => { x.beginPath(); x.roundRect(-w / 2, -h / 2, w, h, rr); } }; })();
    const r = path.r;
    // the lens's shadow on the crystal's underside, away from the light
    ctx.save(); ctx.translate(-lx * 2, -ly * 2); path.f(ctx); ctx.strokeStyle = 'rgba(0,0,0,.28)'; ctx.lineWidth = 2.4; ctx.stroke(); ctx.restore();
    // the body: clear in the middle, darkening into the refracting edge
    path.f(ctx); ctx.save(); ctx.clip();
    let g = ctx.createRadialGradient(0, 0, r * 0.35, 0, 0, r * 1.05);
    g.addColorStop(0, 'rgba(255,255,255,0.04)'); g.addColorStop(0.62, 'rgba(210,225,240,0.08)'); g.addColorStop(0.86, 'rgba(10,20,30,0.42)'); g.addColorStop(1, 'rgba(5,10,16,0.7)');
    ctx.fillStyle = g; ctx.fillRect(-r * 2, -r * 2, r * 4, r * 4);
    // the refracting band just inside the edge, where the dial below is bent out of sight
    ctx.save(); path.f(ctx); ctx.lineWidth = Math.max(3, r * 0.16); ctx.strokeStyle = 'rgba(8,14,22,0.45)'; ctx.stroke(); ctx.restore();
    // the long specular toward the light, and the caustic thrown to the far side
    g = ctx.createRadialGradient(lx * r * 0.5, ly * r * 0.5, 0, lx * r * 0.5, ly * r * 0.5, r * 0.62);
    g.addColorStop(0, 'rgba(255,255,255,0.7)'); g.addColorStop(0.3, 'rgba(255,255,255,0.22)'); g.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.fillStyle = g; ctx.fillRect(-r * 2, -r * 2, r * 4, r * 4);
    g = ctx.createRadialGradient(-lx * r * 0.62, -ly * r * 0.62, 0, -lx * r * 0.62, -ly * r * 0.62, r * 0.4);
    g.addColorStop(0, 'rgba(255,250,235,0.3)'); g.addColorStop(1, 'rgba(255,250,235,0)');
    ctx.fillStyle = g; ctx.fillRect(-r * 2, -r * 2, r * 4, r * 4);
    ctx.restore();
    // the rim: a bright line where the light catches it, dark where it turns away
    path.f(ctx);
    g = ctx.createLinearGradient(lx * r, ly * r, -lx * r, -ly * r);
    g.addColorStop(0, 'rgba(255,255,255,0.85)'); g.addColorStop(0.5, 'rgba(255,255,255,0.18)'); g.addColorStop(1, 'rgba(0,0,0,0.45)');
    ctx.strokeStyle = g; ctx.lineWidth = 1.6; ctx.stroke();
    ctx.restore();
  }
  const SHOWS = { date: 'Date', day: 'Day', month: 'Month', custom: 'Custom format' };
  // date formatting: moment/Unicode-style tokens (YYYY MMMM MMM MM M DDDD DDD DD D Do dddd ddd dd d E WW W Q) and strftime (%Y %y %B %b %m %d %e %j %A %a %u %w %V %U %q); [text] is literal
  const LDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'], LMONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  function fmtDate(fmt, d, cs) {
    const Y = d.getFullYear(), M = d.getMonth(), D = d.getDate(), wd = d.getDay(), p2 = (n) => String(n).padStart(2, '0');
    const doy = Math.round((Date.UTC(Y, M, D) - Date.UTC(Y, 0, 1)) / 864e5) + 1;
    const iso = (() => { const t = new Date(Date.UTC(Y, M, D)), dn = (wd + 6) % 7; t.setUTCDate(t.getUTCDate() - dn + 3); const y0 = new Date(Date.UTC(t.getUTCFullYear(), 0, 4)); return 1 + Math.round(((t - y0) / 864e5 - 3 + ((y0.getUTCDay() + 6) % 7)) / 7); })();
    const wsun = Math.floor((doy + 6 - wd) / 7), ord = (n) => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th');
    const T = { YYYY: Y, YY: p2(Y % 100), MMMM: LMONTHS[M], MMM: LMONTHS[M].slice(0, 3), MM: p2(M + 1), M: M + 1, DDDD: String(doy).padStart(3, '0'), DDD: doy, Do: ord(D), DD: p2(D), D, dddd: LDAYS[wd], ddd: LDAYS[wd].slice(0, 3), dd: LDAYS[wd].slice(0, 2), d: wd, E: wd || 7, WW: p2(iso), W: iso, Q: Math.floor(M / 3) + 1 };
    const S = { Y, y: p2(Y % 100), B: LMONTHS[M], b: LMONTHS[M].slice(0, 3), h: LMONTHS[M].slice(0, 3), m: p2(M + 1), d: p2(D), e: String(D).padStart(2, ' '), j: String(doy).padStart(3, '0'), A: LDAYS[wd], a: LDAYS[wd].slice(0, 3), u: wd || 7, w: wd, V: p2(iso), U: p2(wsun), q: Math.floor(M / 3) + 1, '%': '%', H: p2(d.getHours()), I: p2(d.getHours() % 12 || 12), M: p2(d.getMinutes()), S: p2(d.getSeconds()), p: d.getHours() < 12 ? 'AM' : 'PM' };
    const out = String(fmt == null ? '' : fmt).replace(/\[([^\]]*)\]|%([-]?)([A-Za-z%])|YYYY|YY|MMMM|MMM|MM|M|DDDD|DDD|Do|DD|D|dddd|ddd|dd|d|E|WW|W|Q/g, (m, lit, dash, sp) => {
      if (lit != null) return '\u0000' + lit + '\u0001';
      if (sp != null) { let v = S[sp]; if (v == null) return m; v = String(v); return dash ? v.replace(/^[0 ]+(?=.)/, '') : v; }
      return String(T[m]);
    });
    const parts = out.split(/(\u0000[^\u0001]*\u0001)/);
    return parts.map((p) => (p[0] === '\u0000' ? p.slice(1, -1) : cs === 'lower' ? p.toLowerCase() : cs === 'asis' ? p : p.toUpperCase())).join('');
  }
  // a hand's default reach and stroke as a share of the dial's print reach (centre hands), and
  // the calendar hands' likewise; the 2026-11-06 migration turns them into each hand's own px
  const HAND_DIMS = { hour: [0.66, 0.05], minute: [0.96, 0.038], second: [0.98, 0.012] };
  const CAL_DIMS = { hours24: [0.85, 0.0155], gmt: [0.865, 0.015], day: [0.8, 0.017], date: [0.835, 0.0165], month: [0.82, 0.016] };
  const SIZE_RANGE = { opening: [12, 200, 1], subdial: [26, 110, 0.5], window: [0.6, 1.8, 0.05], moon: [14, 110, 1], flare: [4, 120, 0.5], wheel: [14, 230, 0.5] };
  const WIN_SIZE = { date: [30, 22], day: [52, 22], month: [52, 22], custom: [72, 22] };
  /* From scratch (owner, 2026-11-06): a template of its own, never one of the gallery's -- it had
   * borrowed Skeleton's slot, so it took Skeleton's name and showed Skeleton as edited. Nothing in
   * it: no dial, no parts, no case, no glass. Its light is As designed (owner, 2026-11-07: it was
   * No light, and a watch built in the dark read as broken until the author found the Light tab).
   * Not in PRESETS, so the gallery, the benches and the preset suites never see it; template()
   * finds both. */
  const SCRATCH = { name: 'Untitled', blurb: 'Nothing yet: you build every piece', design: { noDial: true, comps: [] },
    cfg: {}, train: 'classic', caseStyle: 'none', caseMetal: 'auto', glassStyle: 'none' };
  const template = (id) => (id === 'scratch' ? SCRATCH : PRESETS[id]);
  // Presets are just starting designs. angle: degrees clockwise from 12 · dist: px from the host's centre · rot: degrees.
  // Every hand is a comp of type 'hand' on its host's arbour, listed bottom to top (D43 P5c).
  const PRESETS = {
    /* The starter design (spec §3.1, P1-6): the clock New opens — the default enamel dial,
     * twelve hours in arabic numerals, hour, minute and seconds hands, nothing else. No
     * finish keys at all: it carries the engine's defaults (cream enamel, polished steel,
     * domed sapphire) on purpose, so it reads as "nothing preset" while still telling the
     * time. The sound that comes with it is the sound engine's own `plain` preset. */
    plain: { name: 'Plain', blurb: 'Enamel dial · Arabic chapter · three hands', hands: 'baton', handFinish: 'blued', design: {
      comps: [
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 135.3, width: 10.25, cap: 6.97, scale: { style: 'numerals', gap: 80.7 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 196.8, width: 7.79, cap: 6.97 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', length: 196, width: 2.4, cap: 6.8 },
      ] } },
    skeleton: { name: 'Skeleton', blurb: 'Open centre · Roman chapter · small seconds', hands: 'breguet', handFinish: 'blued', design: {
      comps: [
        { id: 'c1', type: 'opening', host: 'dial', angle: 0, dist: 0, rot: 0, size: 160, style: 'lip', show: 'free', hour: 12 },
        { id: 'c2', type: 'subdial', host: 'dial', angle: 135, dist: 80.6, rot: 0, size: 78.5, style: 'enamel', open: 0 },
        { id: 'h1', type: 'hand', host: 'c2', shows: 'second', length: 68.355, width: 2.041, cap: 2.6, scale: { style: 'classic', gap: 10.145 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'hour', length: 135.3, width: 10.25, cap: 6.97, scale: { style: 'roman', gap: 80.7 } },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'minute', length: 196.8, width: 7.79, cap: 6.97 },
      ] } },
    calendar: { name: 'Triple calendar', blurb: 'Open heart · day & month wheels · pointer date + moon disc', hands: 'leaf', handFinish: 'gilt', design: {
      comps: [
        { id: 'c1', type: 'opening', host: 'dial', angle: 349, dist: 138, rot: 0, size: 41, style: 'bevel', show: 'balance', hour: 12 },
        // v1.9.5 (owner): the day and the month rings had shared one band about the centre (66..117),
        // which only a virtual watch can do. Each is now a disc on its own arbour below its window,
        // read at its top, so the two windows stand where they stood (91 px out at 9 and at 3) and
        // read the day and the month as before; the discs clear each other by 2 px.
        { id: 'c2', type: 'wheel', host: 'dial', angle: 230.5, dist: 118, rot: 0, size: 90, form: 'disc', trad: 75, read: 0, shows: 'day', fpx: 18 },
        { id: 'c2k', type: 'cutout', host: 'c2', at: 0 },
        { id: 'c3', type: 'wheel', host: 'dial', angle: 129.5, dist: 118, rot: 0, size: 90, form: 'disc', trad: 75, read: 0, shows: 'month', fpx: 18 },
        { id: 'c3k', type: 'cutout', host: 'c3', at: 0 },
        { id: 'c4', type: 'subdial', host: 'dial', angle: 180, dist: 102, rot: 0, size: 62, style: 'guilloche', open: 0 },
        { id: 'c5', type: 'wheel', host: 'c4', angle: 0, dist: 2, rot: 0, size: 29, shows: 'moon' },
        { id: 'c5k', type: 'cutout', host: 'c5', at: 0, shape: 'moon' },
        { id: 'h1', type: 'hand', host: 'c4', shows: 'date', length: 53.01, width: 4.34, cap: 5.208, proportion: 'small', scale: { style: 'classic', gap: 8.99 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'hour', length: 132, width: 10, cap: 6.8, scale: { style: 'breguet', gap: 84 } },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'minute', length: 192, width: 7.6, cap: 6.8 },
        { id: 'h4', type: 'hand', host: 'dial', shows: 'second', length: 196, width: 2.4, cap: 6.8 },
      ] } },
    modern: { name: 'Modern', blurb: 'Railway track · hex escapement window · date at 3', hands: 'dauphine', handFinish: 'steel', design: {
      surface: 'guilloche', color: 'slate', aging: 0.3, stains: 0, dust: 0.4, comps: [
        { id: 'c1', type: 'opening', host: 'dial', angle: 315, dist: 140, rot: 0, size: 42, shape: 'hex', style: 'bevel', show: 'balance', hour: 12 },
        { id: 'c2', type: 'wheel', host: 'dial', angle: 0, dist: 0, rot: 0, size: 170, form: 'ring', inner: 130, trad: 150, read: 90, shows: 'date', fpx: 18, wbg: '#1b1916', wink: '#ecdfbf' },
        { id: 'c2k', type: 'cutout', host: 'c2', at: 90, style: 'plain' },
        { id: 'c3', type: 'subdial', host: 'dial', angle: 180, dist: 104, rot: 0, size: 58, style: 'azure', open: 0, color: 'black' },
        { id: 'h1', type: 'hand', host: 'c3', shows: 'second', length: 49.29, width: 1.8, cap: 2.6, scale: { style: 'classic', gap: 8.71 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'hour', length: 133.32, width: 10.1, cap: 6.868, scale: { style: 'railway', figures: 'quarters', gap: 82.68 } },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'minute', length: 193.92, width: 7.676, cap: 6.868 },
        { id: 'h4', type: 'hand', host: 'dial', shows: 'second', length: 197.96, width: 2.424, cap: 6.868 },
      ] } },
    sector: { name: 'Sector', blurb: 'Bauhaus sector rings · geometric type · orange seconds', hands: 'pencil', handFinish: 'black', design: {
      surface: 'metal', color: 'white', aging: 0, stains: 0, dust: 0, comps: [
        { id: 'c1', type: 'opening', host: 'dial', angle: 0, dist: 0, rot: 0, size: 30, shape: 'circle', style: 'bevel', show: 'balance', hour: 12 },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 135.3, width: 10.25, cap: 6.97, scale: { style: 'sector', font: 'jost', gap: 80.7 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 196.8, width: 7.79, cap: 6.97 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', finish: 'orange', length: 200.9, width: 2.46, cap: 6.97 },
      ] } },
    diver: { name: 'Broad arrow', blurb: 'Black grained dial · lume plots · broad arrow hands', hands: 'broad', handFinish: 'steel', design: {
      surface: 'matte', color: 'black', aging: 0.4, stains: 0, dust: 0.5, comps: [
        { id: 'c1', type: 'wheel', host: 'dial', angle: 0, dist: 0, rot: 0, size: 170, form: 'ring', inner: 130, trad: 150, read: 90, shows: 'date', fpx: 18, wbg: '#1b1916', wink: '#ecdfbf' },
        { id: 'c1k', type: 'cutout', host: 'c1', at: 90, style: 'plain' },
        { id: 'c2', type: 'opening', host: 'dial', angle: 0, dist: 0, rot: 0, size: 26, shape: 'slot', style: 'bevel', show: 'balance', hour: 12 },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 132, width: 10, cap: 6.8, scale: { style: 'plots', gap: 84 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 192, width: 7.6, cap: 6.8 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', length: 196, width: 2.4, cap: 6.8 },
      ] } },
    wave: { name: 'Wave', blurb: 'Navy wave-groove dial · bracket track · blue-framed lume plots · date at 3', hands: 'rails', handFinish: 'royal', caseStyle: 'scallop', caseMetal: 'steel', design: {
      bezelInk: '#1c3a63', surface: 'wave', color: 'navy', aging: 0, stains: 0, dust: 0.15, handLume: '#e4eaec', secStyle: 'disc', comps: [
        { id: 'c1', type: 'wheel', host: 'dial', angle: 0, dist: 0, rot: 0, size: 186, form: 'ring', inner: 146, trad: 166, read: 90, shows: 'date', fpx: 18, wbg: '#f2f0ea', wink: '#16140f', wfont: 'grotesk' },
        { id: 'c1k', type: 'cutout', host: 'c1', at: 90, style: 'frame', frameColor: 'rhodium' },
        { id: 'c2', type: 'flare', host: 'dial', angle: 180, dist: 88, rot: 0, size: 6.5, style: 'print', icon: 'text', text: 'AUTOMATIC', font: 'grotesk', weight: 'bold', spacing: 0.12, color: '#ecebe6' },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 134.64, width: 10.2, cap: 6.936, scale: { style: 'framed', color: '#e4eaec', rim: '#1f45e0', font: 'grotesk', gap: 81.36 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 195.84, width: 7.752, cap: 6.936 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', length: 199.92, width: 2.448, cap: 6.936 },
      ] } },
    orbital: { name: 'Orbital arrow', blurb: 'Open dial · arrow tourbillon sweeps the seconds', hands: 'skeleton', handFinish: 'steel', train: 'orbital', design: {
      color: 'black', aging: 0, stains: 0, dust: 0, comps: [
        { id: 'c1', type: 'opening', host: 'dial', angle: 0, dist: 0, rot: 0, size: 200, shape: 'circle', style: 'lip', show: 'free', hour: 12 },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 133.32, width: 10.1, cap: 6.868, scale: { style: 'railway', figures: 'none', font: 'barlow', gap: 82.68 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 193.92, width: 7.676, cap: 6.868 },
      ] } },
    aviator: { name: 'Aviator', blurb: 'Pilot dial · triangle and dots at 12 · lumed spear hands', hands: 'aviator', handFinish: 'black', caseMetal: 'steel', design: {
      surface: 'matte', color: 'black', aging: 0.15, stains: 0, dust: 0.3, handLume: '#e8d6a0', secStyle: 'flieger', comps: [
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 134.64, width: 10.2, cap: 6.936, scale: { style: 'pilot', color: '#e8d6a0', font: 'grotesk', gap: 81.36 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 195.84, width: 7.752, cap: 6.936 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', length: 199.92, width: 2.448, cap: 2.4 },
      ] } },
    opentour: { name: 'Open tourbillon', blurb: 'X-bridge skeleton · carbon depth · tourbillon at 6 · tachymetre', hands: 'baton', handFinish: 'steel', train: 'skeltour', caseStyle: 'tachy', caseMetal: 'gunmetal', cfg: { temp: 4000, glow: 0.35, finish: 'rhodium' }, design: {
      surface: 'metal', color: 'slate', aging: 0, stains: 0, dust: 0.15, openwork: 'xarch', owBar: 17, owRing: 178, owHub: 24, owRim: 7, owInlay: 1, owDepth: 1.4, handLume: '#f4f1e6', secStyle: 'needle', comps: [
        { id: 'c1', type: 'opening', host: 'dial', angle: 180, dist: 107, rot: 0, size: 56, shape: 'circle', style: 'bevel', show: 'balance', hour: 12 },
        { id: 'c2', type: 'subdial', host: 'dial', angle: 270, dist: 92, rot: 0, size: 50, style: 'metal', open: 0.55, color: 'charcoal', height: 1.3 },
        { id: 'c3', type: 'subdial', host: 'dial', angle: 90, dist: 92, rot: 0, size: 50, style: 'metal', open: 0.55, color: 'charcoal', height: 1.3 },
        { id: 'c4', type: 'flare', host: 'dial', angle: 0, dist: 105, rot: 0, size: 6.5, style: 'applied', icon: 'arctext', text: 'TOURBILLON', font: 'grotesk', weight: 'bold', spacing: 0.3, color: 'auto' },
        { id: 'h1', type: 'hand', host: 'c2', shows: 'hour', length: 41.85, width: 3.5, cap: 4.2, proportion: 'small', scale: { style: 'ticks', font: 'grotesk', gap: 8.15 } },
        { id: 'h2', type: 'hand', host: 'c3', shows: 'second', length: 41.85, width: 1.8, cap: 2.6, scale: { style: 'ticks', font: 'grotesk', gap: 8.15 } },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'hour', length: 132, width: 10, cap: 6.8, scale: { style: 'batons', font: 'grotesk', gap: 84 } },
        { id: 'h4', type: 'hand', host: 'dial', shows: 'minute', length: 192, width: 7.6, cap: 6.8 },
        { id: 'h5', type: 'hand', host: 'dial', shows: 'second', length: 196, width: 2.4, cap: 6.8 },
      ] } },
    kitetour: { name: 'Kite tourbillon', blurb: 'Open dial · kite carriage with blued inlay sweeps the seconds', hands: 'dauphine', handFinish: 'steel', train: 'kite', caseMetal: 'steel', cfg: { temp: 4200, glow: 0.45 }, design: {
      surface: 'metal', color: 'slate', aging: 0, stains: 0, dust: 0.1, comps: [
        { id: 'c1', type: 'opening', host: 'dial', angle: 0, dist: 0, rot: 0, size: 200, shape: 'circle', style: 'bevel', show: 'free', hour: 12 },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 135.3, width: 10.25, cap: 6.97, scale: { style: 'sticks', font: 'grotesk', gap: 80.7 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 196.8, width: 7.79, cap: 6.97 },
      ] } },
    station: { name: 'Station', blurb: 'Railway-clock style · jumping minute · stop-to-go red disc seconds', hands: 'station', handFinish: 'black', caseStyle: 'polished', caseMetal: 'steel', design: {
      handShade: 'flat', color: 'white', aging: 0, stains: 0, dust: 0, secStyle: 'station', comps: [
        { id: 'c1', type: 'flare', host: 'dial', angle: 0, dist: 108, rot: 0, size: 11, style: 'print', icon: 'swiss', color: '#ffffff', bg: '#e3000f', bgShape: 'rect', bgW: 1.3333333333333333, bgH: 1.3333333333333333 },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 141.24, width: 10.7, cap: 7.276, scale: { style: 'station', color: '#111111', gap: 74.76 } },
        // D41: the station clock's own rhythm -- the minute jumps on the boundary and the
        // red seconds disc runs round in 58.5 s, then waits at 12 for the minute to release it
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', motion: { cadence: 'jump', ease: 150 }, length: 205.44, width: 8.132, cap: 7.276 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', finish: 'red', motion: { cadence: 'stop-to-go' }, length: 209.72, width: 2.568, cap: 7.276 },
      ] } },
    // flights-map-plan §4: the Sectional set's clock, a flight chart made up: chart paper, a
    // blue railway rose, a magenta and a blue airport ring and a magenta reporting point
    // §64.16 (owner, 2026-11-12): the chart itself, as every other app's Sectional wears it --
    // the grid, the dashed magenta line and the magenta edge band, and no watch case round it
    sectional: { name: 'Sectional', blurb: 'Chart paper · blue rose · magenta airport rings · magenta seconds', hands: 'pencil', handFinish: 'royal', caseStyle: 'none', glassStyle: 'none', caseMetal: 'steel', design: {
      surface: 'chart', color: '#eef1e4', aging: 0, stains: 0, dust: 0, comps: [
        { id: 'c1', type: 'flare', host: 'dial', angle: 0, dist: 64, rot: 0, size: 6, style: 'print', icon: 'text', text: 'SECTIONAL', font: 'barlow', weight: 'bold', spacing: 0.32, color: '#2a5db0' },
        { id: 'c2', type: 'flare', host: 'dial', angle: 305, dist: 82, rot: 0, size: 15, style: 'print', icon: 'ring', color: '#c2187a' },
        { id: 'c3', type: 'flare', host: 'dial', angle: 128, dist: 84, rot: 0, size: 13, style: 'print', icon: 'ring', color: '#2a5db0' },
        { id: 'c4', type: 'flare', host: 'dial', angle: 228, dist: 74, rot: 0, size: 8, style: 'print', icon: 'triangle', color: '#c2187a' },
        { id: 'c5', type: 'flare', host: 'dial', angle: 180, dist: 66, rot: 0, size: 5.5, style: 'print', icon: 'text', text: 'CLASS E 700', font: 'barlow', weight: 'bold', spacing: 0.2, color: '#c2187a' },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 133.32, width: 10.1, cap: 6.868, scale: { style: 'railway', color: '#2a5db0', font: 'barlow', gap: 82.68 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 193.92, width: 7.676, cap: 6.868 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', finish: 'magenta', length: 197.96, width: 2.424, cap: 6.868 },
      ] } },
    luna: { name: 'Luna', blurb: 'Midnight sunburst · big realistic moon at 6', hands: 'dauphine', handFinish: 'gilt', design: {
      surface: 'guilloche', color: 'navy', aging: 0, stains: 0, dust: 0.2, comps: [
        { id: 'c1', type: 'moon', host: 'dial', angle: 180, dist: 96, rot: 0, size: 92, style: 'sphere' },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 135.3, width: 10.25, cap: 6.97, scale: { style: 'sticks', font: 'bodoni', gap: 80.7 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 196.8, width: 7.79, cap: 6.97 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', length: 200.9, width: 2.46, cap: 6.97 },
      ] } },
    neon: { name: 'Neon moon', blurb: 'Violet forged carbon · neon moon · vivid hands', hands: 'arrow', handFinish: 'cyan', design: {
      surface: 'forged', color: 'violet', aging: 0, stains: 0, dust: 0, comps: [
        { id: 'c1', type: 'moon', host: 'dial', angle: 0, dist: 100, rot: 0, size: 70, style: 'neon' },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 135.3, width: 10.25, cap: 6.97, scale: { style: 'sans', figures: 'quarters', font: 'jost', gap: 80.7 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 196.8, width: 7.79, cap: 6.97 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', finish: 'magenta', length: 200.9, width: 2.46, cap: 6.97 },
      ] } },
    phase: { name: 'Phase', blurb: 'Porcelain · graphic moon subdial · date at 3', hands: 'pencil', handFinish: 'black', design: {
      color: 'porcelain', aging: 0, stains: 0, dust: 0, comps: [
        { id: 'c1', type: 'subdial', host: 'dial', angle: 180, dist: 100, rot: 0, size: 56, style: 'azure', open: 0, color: 'white', rim: 1 },
        { id: 'c2', type: 'moon', host: 'c1', angle: 0, dist: 0, rot: 0, size: 70, style: 'graphic' },
        { id: 'c3', type: 'wheel', host: 'dial', angle: 0, dist: 0, rot: 0, size: 170, form: 'ring', inner: 130, trad: 150, read: 90, shows: 'date', fpx: 18, wbg: '#f2ecdd', wink: '#18120b', wfont: 'jost' },
        { id: 'c3k', type: 'cutout', host: 'c3', at: 90, style: 'plain' },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 133.32, width: 10.1, cap: 6.868, scale: { style: 'railway', font: 'jost', gap: 82.68 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 193.92, width: 7.676, cap: 6.868 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', finish: 'red', length: 197.96, width: 2.424, cap: 6.868 },
      ] } },
    regulator: { name: 'Regulator', blurb: 'Centre minutes · hours at 12 · date at 3 · open seconds', hands: 'spade', handFinish: 'blued', design: {
      comps: [
        { id: 'c1', type: 'subdial', host: 'dial', angle: 0, dist: 103, rot: 0, size: 64, style: 'azure', open: 0 },
        { id: 'c2', type: 'subdial', host: 'dial', angle: 180, dist: 103, rot: 0, size: 64, style: 'enamel', open: 0.64 },
        { id: 'c3', type: 'wheel', host: 'dial', angle: 0, dist: 0, rot: 0, size: 170, form: 'ring', inner: 130, trad: 150, read: 90, shows: 'date', fpx: 18 },
        { id: 'c3k', type: 'cutout', host: 'c3', at: 90 },
        { id: 'h1', type: 'hand', host: 'c1', shows: 'hour', length: 54.87, width: 4.48, cap: 5.376, proportion: 'small', scale: { style: 'classic', gap: 9.13 } },
        { id: 'h2', type: 'hand', host: 'c2', shows: 'second', length: 54.87, width: 1.8, cap: 2.6, scale: { style: 'classic', gap: 9.13 } },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'minute', length: 197.76, width: 7.828, cap: 7.004, scale: { style: 'regulator', gap: 18.24 } },
      ] } },
    // after a black lacquer tourbillon with green lume: framed batons, a lightning seconds hand, a
    // green case; the 12 is left for a logo (a crown and the name are flares to retype)
    noir: { name: 'Noir tourbillon', blurb: 'Black lacquer · framed batons · green lume and lightning seconds · tourbillon at 6', hands: 'framed', handFinish: 'steel', train: 'noirtour', caseMetal: 'green', cfg: { temp: 2700, glow: 0.9, outerTemp: 2900 }, design: {
      surface: 'enamel', color: 'black', aging: 0, stains: 0, dust: 0, handLume: '#141618', secStyle: 'boltarrow', comps: [
        { id: 'c1', type: 'opening', host: 'dial', angle: 180, dist: 107, rot: 0, size: 72, shape: 'circle', style: 'bevel', show: 'balance', hour: 12 },
        { id: 'c2', type: 'flare', host: 'dial', angle: 0, dist: 156, rot: 0, size: 15, style: 'applied', icon: 'crown', color: 'auto' },
        { id: 'c3', type: 'flare', host: 'dial', angle: 0, dist: 117, rot: 0, size: 13, style: 'applied', icon: 'text', text: 'GORB', font: 'dmserif', weight: 'bold', spacing: 0.08, color: 'auto' },
        { id: 'c4', type: 'flare', host: 'dial', angle: 0, dist: 90, rot: 0, size: 9, style: 'print', icon: 'text', text: 'TOURBILLON', font: 'plex', weight: 'regular', spacing: 0.08, color: '#ecebe6' },
        { id: 'c5', type: 'flare', host: 'dial', angle: 0, dist: 68, rot: 0, size: 9, style: 'print', icon: 'text', text: 'NOIR', font: 'jost', weight: 'regular', spacing: 0.4, color: '#1fbf4a' },
        { id: 'h1', type: 'hand', host: 'dial', shows: 'hour', length: 128, width: 11, cap: 6.8, scale: { style: 'noir', color: '#1fbf4a', gap: 88 } },
        { id: 'h2', type: 'hand', host: 'dial', shows: 'minute', length: 186, width: 8.4, cap: 6.8 },
        { id: 'h3', type: 'hand', host: 'dial', shows: 'second', finish: 'green', length: 198, width: 3, cap: 5.6 },
      ] } },
    // D41's two exercise dials: every path a hand can take, on faces built around them.
    // D43 P5d.2: Flux rebuilt from faces -- the retrograde fans and the sliding bar are a fan
    // and a slider sub-dial now, printing their own scales, and its hands ride them
    flux: { name: 'Flux', blurb: 'Retrograde hour & minute fans · sliding seconds bar · acid on forged carbon', hands: 'pencil', handFinish: 'steel', caseMetal: 'gunmetal', design: {
      surface: 'forged', color: 'black', aging: 0, stains: 0, dust: 0, handShade: 'flat', comps: [
        { id: 'c1', type: 'flare', host: 'dial', angle: 180, dist: 96, rot: 0, size: 7, style: 'print', icon: 'text', text: 'FLUX', font: 'unbounded', weight: 'bold', spacing: 0.4, color: '#c6ff00' },
        { id: 's1', type: 'subdial', host: 'dial', angle: 270, dist: 100, rot: 0, size: 80, style: 'forged', open: 0, height: 0.6 },
        { id: 's2', type: 'subdial', host: 'dial', angle: 90, dist: 100, rot: 0, size: 80, style: 'forged', open: 0, height: 0.6 },
        { id: 's3', type: 'subdial', host: 'dial', angle: 180, dist: 160, rot: 0, size: 26, style: 'forged', open: 0, form: 'slider', slideLen: 150, slotStyle: 'lip', height: 0.4 },
        { id: 'h1', type: 'hand', host: 's1', shows: 'hour', finish: 'lime', motion: { cadence: 'jump', ease: 200, path: 'retrograde', start: 240, span: 240 }, length: 69.75, width: 7.84, cap: 9.408, proportion: 'small', scale: { style: 'bold', font: 'unbounded', color: '#c6ff00', gap: 10.25 } },
        { id: 'h2', type: 'hand', host: 's2', shows: 'minute', finish: 'white', motion: { cadence: 'sweep', ease: 700, path: 'retrograde', start: 240, span: 240 }, length: 69.75, width: 5.6, cap: 6.72, proportion: 'small', scale: { style: 'rail', font: 'unbounded', color: '#f2f2f2', gap: 10.25 } },
        { id: 'h3', type: 'hand', host: 's3', shows: 'second', finish: 'red', motion: { cadence: 'step', steps: 1, ease: 400, path: 'slide', angle: 0, from: -75, travel: 150 }, dist: 4.48, angle: 0, length: 13.671, width: 5.4, cap: 6.48, scale: { style: 'ticks', font: 'unbounded', color: '#ff3b30', gap: 12.329 } },
      ] } },
    orbit: { name: 'Orbit', blurb: 'Three exposed rings · wandering hour, jumping minute, ticking seconds · laser index', hands: 'baton', handFinish: 'magenta', caseMetal: 'gunmetal', design: {
      surface: 'guilloche', color: '#140a24', aging: 0, stains: 0, dust: 0, comps: [
        { id: 'c1', type: 'flare', host: 'dial', angle: 0, dist: 0, rot: 0, size: 9, style: 'print', icon: 'text', text: 'ORBIT', font: 'orbitron', weight: 'bold', spacing: 0.5, color: '#ff2bd6' },
        // D43 P5d.3m: three exposed rings read at a laser index at 3 o'clock (the turning-disc hands they were)
        { id: 'w1', type: 'wheel', host: 'dial', angle: 0, dist: 0, rot: 0, size: 142, form: 'ring', inner: 104, read: 90, shows: 'hour', cadence: 'smooth', exposed: true, wbg: '#1c0d33', wink: '#ffffff', accent: '#ff2bd6', ticks: 'all', rim: 'line', wfont: 'orbitron' },
        { id: 'w2', type: 'wheel', host: 'dial', angle: 0, dist: 0, rot: 0, size: 182, form: 'ring', inner: 146, read: 90, shows: 'minute', ease: 160, exposed: true, wbg: '#120f1c', wink: '#e9e4ff', accent: '#ff2bd6', ticks: 'all', every: 5, rim: 'line', wfont: 'orbitron' },
        { id: 'w3', type: 'wheel', host: 'dial', angle: 0, dist: 0, rot: 0, size: 218, form: 'ring', inner: 186, read: 90, shows: 'second', exposed: true, wbg: '#0a0910', wink: '#bdb6d6', accent: '#ff2bd6', ticks: 'all', every: 5, rim: 'line', wfont: 'orbitron' },
        // P5d.3n: the laser lens they are read at, a part of its own on the crystal (across all three rings)
        { id: 'x1', type: 'index', host: 'w1', istyle: 'lens', color: '#ff2bd6' },
      ] } },
    // §49.15 bench dial: three ring sub-dials, hour at 10, minute at 2, seconds at 6, each read
    // at its own top under a short index, with a stick, a puck and a helmet at their hearts. The
    // seconds ring is a sub-dial's ring, not the whole face, so it prices against Orbit's.
    rink: { name: 'Rink', blurb: 'Three ring sub-dials in victory green on forged carbon · woven hearts with a stick, a puck and a helmet', hands: 'baton', handFinish: 'silver', caseMetal: 'gunmetal',
      cfg: { finish: 'rhodium' },   // the sub-dials' raised band is the movement metal: silver, not the default brass
      design: {
      surface: 'forged', color: '#04140d', aging: 0, stains: 0, dust: 0, comps: [
        // each ring's heart: an engraved woven-carbon sub-dial (no scale, no hand: plate art, nothing moves)
        { id: 's1', type: 'subdial', host: 'dial', angle: 300, dist: 112, rot: 0, size: 55, style: 'carbon', open: 0, rim: 1 },
        { id: 's2', type: 'subdial', host: 'dial', angle: 60, dist: 112, rot: 0, size: 55, style: 'carbon', open: 0, rim: 1 },
        { id: 's3', type: 'subdial', host: 'dial', angle: 180, dist: 112, rot: 0, size: 55, style: 'carbon', open: 0, rim: 1 },
        { id: 'r1', type: 'wheel', host: 'dial', angle: 300, dist: 112, rot: 0, size: 74, form: 'ring', inner: 52, read: 0, shows: 'hour', cadence: 'smooth', exposed: true, wbg: '#00341f', wink: '#ffffff', accent: '#a7b0b5', ticks: 'all', rim: 'line', wfont: 'barlow' },
        { id: 'r2', type: 'wheel', host: 'dial', angle: 60, dist: 112, rot: 0, size: 74, form: 'ring', inner: 52, read: 0, shows: 'minute', ease: 160, exposed: true, wbg: '#00341f', wink: '#ffffff', accent: '#a7b0b5', ticks: 'all', every: 5, rim: 'line', wfont: 'barlow' },
        { id: 'r3', type: 'wheel', host: 'dial', angle: 180, dist: 112, rot: 0, size: 74, form: 'ring', inner: 52, read: 0, shows: 'second', exposed: true, wbg: '#006847', wink: '#ffffff', accent: '#c8ced2', ticks: 'all', every: 5, rim: 'line', wfont: 'barlow' },
        { id: 'x1', type: 'index', host: 'r1', istyle: 'laser', span: 'own', color: '#2fd18a' },
        { id: 'x2', type: 'index', host: 'r2', istyle: 'laser', span: 'own', color: '#2fd18a' },
        { id: 'x3', type: 'index', host: 'r3', istyle: 'laser', span: 'own', color: '#2fd18a' },
        { id: 'f1', type: 'flare', host: 's1', angle: 0, dist: 0, rot: 0, size: 27, style: 'print', icon: 'stick', color: '#c8ced2', font: 'barlow' },
        { id: 'f2', type: 'flare', host: 's2', angle: 0, dist: 0, rot: 0, size: 23, style: 'print', icon: 'puck', color: '#c8ced2', font: 'barlow' },
        { id: 'f3', type: 'flare', host: 's3', angle: 0, dist: 0, rot: 0, size: 26, style: 'print', icon: 'helmet', color: '#c8ced2', font: 'barlow' },
      ] } },
    // D43: a car's instrument. A retrograde seconds needle sweeps a 240-degree speedometer fan,
    // and an odometer of six drums below it rolls the time: the seconds units continuously, the
    // seconds tens on the carry (an odometer's roll), minutes and hours jumping with a short ease
    speedster: { name: 'Speedster', blurb: 'Speedometer seconds needle over an odometer of rolling hour, minute and second drums', hands: 'baton', handFinish: 'red', caseMetal: 'gunmetal', design: {
      surface: 'carbon', color: 'black', aging: 0, stains: 0, dust: 0, comps: [
        { id: 's1', type: 'subdial', host: 'dial', angle: 0, dist: 0, rot: 0, size: 190, style: 'carbon', open: 0 },
        { id: 'h1', type: 'hand', host: 's1', shows: 'second', finish: 'red', motion: { cadence: 'sweep', ease: 600, path: 'retrograde', start: 240, span: 240 }, length: 172.05, width: 9.88, cap: 11.856, scale: { style: 'bold', font: 'barlow', color: '#f2f2f2', gap: 17.95 } },   // flies back over 0.6 s
        { id: 'd1', type: 'wheel', host: 's1', angle: 217.9, dist: 139.3, rot: 0, form: 'barrel', size: 34, len: 26, fpx: 22, shows: 'hours24', digit: 'tens', ease: 400, wbg: '#0b0b0c', wink: '#f2f2f2', wfont: 'michroma', edge: 0.55 },
        { id: 'd1k', type: 'cutout', host: 'd1', w: 24, h: 34, style: 'plain' },
        { id: 'd2', type: 'wheel', host: 's1', angle: 207.2, dist: 123.7, rot: 0, form: 'barrel', size: 34, len: 26, fpx: 22, shows: 'hours24', digit: 'units', ease: 400, wbg: '#0b0b0c', wink: '#f2f2f2', wfont: 'michroma', edge: 0.55 },
        { id: 'd2k', type: 'cutout', host: 'd2', w: 24, h: 34, style: 'plain' },
        { id: 'd3', type: 'wheel', host: 's1', angle: 187.5, dist: 111, rot: 0, form: 'barrel', size: 34, len: 26, fpx: 22, shows: 'minute', digit: 'tens', ease: 400, wbg: '#0b0b0c', wink: '#f2f2f2', wfont: 'michroma', edge: 0.55 },
        { id: 'd3k', type: 'cutout', host: 'd3', w: 24, h: 34, style: 'plain' },
        { id: 'd4', type: 'wheel', host: 's1', angle: 172.5, dist: 111, rot: 0, form: 'barrel', size: 34, len: 26, fpx: 22, shows: 'minute', digit: 'units', ease: 400, wbg: '#0b0b0c', wink: '#f2f2f2', wfont: 'michroma', edge: 0.55 },
        { id: 'd4k', type: 'cutout', host: 'd4', w: 24, h: 34, style: 'plain' },
        { id: 'd5', type: 'wheel', host: 's1', angle: 152.8, dist: 123.7, rot: 0, form: 'barrel', size: 34, len: 26, fpx: 22, shows: 'second', digit: 'tens', cadence: 'smooth', wbg: '#0b0b0c', wink: '#f2f2f2', wfont: 'michroma', edge: 0.55 },
        { id: 'd5k', type: 'cutout', host: 'd5', w: 24, h: 34, style: 'plain' },
        { id: 'd6', type: 'wheel', host: 's1', angle: 142.1, dist: 139.3, rot: 0, form: 'barrel', size: 34, len: 26, fpx: 22, shows: 'second', digit: 'units', cadence: 'smooth', wbg: '#0b0b0c', wink: '#f2f2f2', wfont: 'michroma', edge: 0.55 },
        { id: 'd6k', type: 'cutout', host: 'd6', w: 24, h: 34, style: 'plain' },
        { id: 'f1', type: 'flare', host: 's1', angle: 197.9, dist: 115.6, rot: 0, size: 10, style: 'print', icon: 'text', text: ':', font: 'michroma', weight: 'bold', color: '#f2f2f2' },
        { id: 'f2', type: 'flare', host: 's1', angle: 162.1, dist: 115.6, rot: 0, size: 10, style: 'print', icon: 'text', text: ':', font: 'michroma', weight: 'bold', color: '#f2f2f2' },
        { id: 'f3', type: 'flare', host: 's1', angle: 0, dist: 58, rot: 0, size: 8, style: 'print', icon: 'text', text: 'SPEEDSTER', font: 'barlow', weight: 'bold', spacing: 0.4, color: '#ff3b30' },
        { id: 'f4', type: 'flare', host: 's1', angle: 180, dist: 162, rot: 0, size: 6, style: 'print', icon: 'text', text: 'HRS   MIN   SEC', font: 'barlow', weight: 'bold', spacing: 0.3, color: '#8c8c8c' },
      ] } },
    perpetual: { name: 'Perpetual calendar', blurb: 'Day · date · month subdials · moon at 6', hands: 'baton', handFinish: 'gilt', design: {
      comps: [
        { id: 'c1', type: 'subdial', host: 'dial', angle: 0, dist: 106, rot: 0, size: 58, style: 'azure', open: 0 },
        { id: 'c2', type: 'subdial', host: 'dial', angle: 90, dist: 106, rot: 0, size: 58, style: 'azure', open: 0 },
        { id: 'c3', type: 'subdial', host: 'dial', angle: 270, dist: 106, rot: 0, size: 58, style: 'azure', open: 0 },
        { id: 'c4', type: 'subdial', host: 'dial', angle: 180, dist: 106, rot: 0, size: 58, style: 'azure', open: 0, rim: 1 },
        { id: 'c5', type: 'wheel', host: 'c4', angle: 180, dist: 8, rot: 0, size: 34, shows: 'moon' },
        { id: 'c5k', type: 'cutout', host: 'c5', at: 0, shape: 'moon' },
        { id: 'h1', type: 'hand', host: 'c1', shows: 'month', length: 49.29, width: 4.06, cap: 4.872, proportion: 'small', scale: { style: 'classic', gap: 8.71 } },
        { id: 'h2', type: 'hand', host: 'c2', shows: 'date', length: 49.29, width: 4.06, cap: 4.872, proportion: 'small', scale: { style: 'classic', gap: 8.71 } },
        { id: 'h3', type: 'hand', host: 'c3', shows: 'day', length: 49.29, width: 4.06, cap: 4.872, proportion: 'small', scale: { style: 'classic', gap: 8.71 } },
        { id: 'h4', type: 'hand', host: 'dial', shows: 'hour', length: 132, width: 10, cap: 6.8, scale: { style: 'batons', gap: 84 } },
        { id: 'h5', type: 'hand', host: 'dial', shows: 'minute', length: 192, width: 7.6, cap: 6.8 },
        { id: 'h6', type: 'hand', host: 'dial', shows: 'second', length: 196, width: 2.4, cap: 6.8 },
      ] } },
  };
  const NEW_COMP = {
    opening: { angle: 0, dist: 120, rot: 0, size: 34, style: 'bevel', show: 'free', hour: 12 },
    subdial: { angle: 180, dist: 100, rot: 0, size: 52, style: 'enamel', open: 0 },   // a plain face: its hand prints the scale (Rim is the author's)
    window: { angle: 90, dist: 150, rot: 0, size: 1, style: 'frame', shows: 'custom', fmt: 'ddd DD', disc: 'auto' },
    moon: { angle: 180, dist: 110, rot: 0, size: 48, style: 'sphere' },
    flare: { angle: 0, dist: 110, rot: 0, size: 16, style: 'print', icon: 'star', color: 'auto', opacity: 1, text: 'BRAND' },
    // D43 P5d.3: a wheel under a face, and the cutout it is read through (at: degrees clockwise from 12, about the wheel)
    wheel: { angle: 0, dist: 0, rot: 0, size: 192, form: 'ring', inner: 140, shows: 'date', read: 90 },   // a date ring under the dial: one legible figure per window
    cutout: { at: 90 },
    index: { istyle: 'laser' },
  };

  // ---------- apertures: one path builder cuts the host, casts its shadow and frames the opening
  let MC = null;
  const winFont = (c, k) => '700 ' + Math.round((c.shows === 'date' || c.type === 'date' ? 18 : 15) * (k || 1)) + 'px ' + ((FONTS[c.wf || c.wfont] && FONTS[c.wf || c.wfont][1]) || SERIF);
  function customWidth(c) {
    MC = MC || cv(4).getContext('2d'); MC.font = winFont({ wfont: c.wfont, shows: 'custom' }, 1);
    const sp = 'letterSpacing' in MC; if (sp) MC.letterSpacing = '1.5px';
    if (sp) MC.letterSpacing = '0px';
    // width from rounded per-glyph advances over every date this year and next, so the dial window matches the device text kit
    const adv = {}, A = (ch) => adv[ch] ?? (adv[ch] = Math.max(1, Math.round(MC.measureText(ch).width + 1.5)));
    let w = 0; const y0 = new Date().getFullYear();
    for (let t = new Date(y0, 0, 1); t.getFullYear() <= y0 + 1; t.setDate(t.getDate() + 1)) { let tw = 0; for (const ch of fmtDate(c.fmt || 'ddd DD MMM', t, c.fcase)) tw += A(ch); w = Math.max(w, tw); }
    return Math.max(22, Math.ceil(w + 2 * Math.max(2.5, 3) + 10));
  }
  function holePath(h) {
    return (ctx, dx = 0, dy = 0) => {
      const x = h.x + dx, y = h.y + dy;
      // D43 P5d.3: an arc cutout, an annular sector about its wheel's centre
      if (h.kind === 'arc') { const cx = h.cx + dx, cy = h.cy + dy; ctx.moveTo(cx + Math.cos(h.a0) * h.r1, cy + Math.sin(h.a0) * h.r1); ctx.arc(cx, cy, h.r1, h.a0, h.a1); ctx.arc(cx, cy, h.r0, h.a1, h.a0, true); ctx.closePath(); return; }
      if (h.kind === 'circle') {
        // an oval window carries an independent vertical radius; a round hole never sets it
        if (h.ry != null && h.ry !== h.r) { ctx.ellipse(x, y, Math.max(0.1, h.r), Math.max(0.1, h.ry), 0, 0, TAU); return; }
        ctx.moveTo(x + h.r, y); ctx.arc(x, y, h.r, 0, TAU); return;
      }
      const m = ctx.getTransform(); ctx.translate(x, y); ctx.rotate(h.rot || 0);
      if (h.kind === 'rect') ctx.roundRect(-h.w / 2, -h.h / 2, h.w, h.h, h.rad || 0);
      else if (h.kind === 'slot') ctx.roundRect(-h.w / 2, -h.h / 2, h.w, h.h, h.h / 2);
      else if (h.kind === 'arch') { ctx.moveTo(-h.w / 2, h.h / 2); ctx.lineTo(-h.w / 2, -h.h / 2 + h.w / 2); ctx.arc(0, -h.h / 2 + h.w / 2, h.w / 2, Math.PI, TAU); ctx.lineTo(h.w / 2, h.h / 2); ctx.closePath(); }
      else if (h.kind === 'poly') { for (let i = 0; i < h.n; i++) { const a = -Math.PI / 2 + (i / h.n) * TAU + Math.PI / h.n; i ? ctx.lineTo(Math.cos(a) * h.r, Math.sin(a) * h.r) : ctx.moveTo(Math.cos(a) * h.r, Math.sin(a) * h.r); } ctx.closePath(); }
      else {
        const a = h.a, hh = a * 0.36;
        ctx.moveTo(-a, 0); ctx.arc(0, 0, a, Math.PI, TAU);
        ctx.lineTo(a / 2 + hh, 0); ctx.arc(a / 2, 0, hh, 0, Math.PI, true);
        ctx.lineTo(-a / 2 + hh, 0); ctx.arc(-a / 2, 0, hh, 0, Math.PI, true);
        ctx.closePath();
      }
      ctx.setTransform(m);
    };
  }
  // points round a hole's outline (D43 P5d.3e: is a cutout backed by its wheel all the way round?)
  function holePts(h) {
    if (h.kind === 'arc') { const out = []; for (let i = 0; i <= 12; i++) { const a = h.a0 + ((h.a1 - h.a0) * i) / 12; out.push([h.cx + Math.cos(a) * h.r0, h.cy + Math.sin(a) * h.r0], [h.cx + Math.cos(a) * h.r1, h.cy + Math.sin(a) * h.r1]); } return out; }
    if (h.kind === 'circle') return Array.from({ length: 24 }, (_, i) => [h.x + Math.cos((i / 24) * TAU) * h.r, h.y + Math.sin((i / 24) * TAU) * (h.ry || h.r)]);
    if (h.kind === 'rect' || h.kind === 'slot') {
      const c = Math.cos(h.rot || 0), sn = Math.sin(h.rot || 0), out = [];
      for (let i = 0; i <= 8; i++) for (const [u, v] of [[-1 + i / 4, -1], [-1 + i / 4, 1], [-1, -1 + i / 4], [1, -1 + i / 4]]) { const lx = (u * h.w) / 2, ly = (v * h.h) / 2; out.push([h.x + lx * c - ly * sn, h.y + lx * sn + ly * c]); }
      return out;
    }
    return [];
  }
  function holeBox(h) {
    if (h.kind === 'arc') { const xs = [], ys = []; for (let i = 0; i <= 8; i++) { const a = h.a0 + ((h.a1 - h.a0) * i) / 8; [h.r0, h.r1].forEach((r) => { xs.push(h.cx + Math.cos(a) * r); ys.push(h.cy + Math.sin(a) * r); }); } return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]; }
    if (h.kind === 'circle' || h.kind === 'poly') { const rr = Math.max(h.r, h.ry || 0); return [h.x - rr, h.y - rr, h.x + rr, h.y + rr]; }
    if (h.kind === 'moon' && !h.rot) return [h.x - h.a, h.y - h.a, h.x + h.a, h.y];
    if (h.rot) { const r = h.kind === 'moon' ? h.a : Math.hypot(h.w, h.h) / 2; return [h.x - r, h.y - r, h.x + r, h.y + r]; }
    return [h.x - h.w / 2, h.y - h.h / 2, h.x + h.w / 2, h.y + h.h / 2];
  }
  /* The hole's width and height along its OWN axes, before any rotation is expanded:
   * what a disc or a text strip has to be cut to. holeBox is not it -- for a rotated
   * hole that returns the circumscribed square, which would widen every window by the
   * extra reach the diagonal sweeps. Only the two shapes a data window can take arrive
   * here: an opening's slot/arch/poly holes never reach drawComp or textKits. */
  function holeExtents(h) {
    if (h.kind === 'arc') return [(h.r0 + h.r1) / 2 * (h.a1 - h.a0), h.r1 - h.r0];
    if (h.kind === 'circle') return [2 * h.r, 2 * (h.ry != null ? h.ry : h.r)];
    return [h.w, h.h];
  }
  // true shape test (in the opening's own rotated frame), so a round centre window no longer hides numerals beside it
  function inside(h, x, y, m) {
    if (h.hidden) return false;
    if (h.kind === 'arc') { const d = Math.hypot(x - h.cx, y - h.cy); let a = Math.atan2(y - h.cy, x - h.cx); while (a < h.a0) a += TAU; return d > h.r0 - m && d < h.r1 + m && a <= h.a1 + m / Math.max(1, d); }
    if (h.kind === 'circle') {
      if (h.ry != null && h.ry !== h.r) { const ddx = (x - h.x) / (h.r + m), ddy = (y - h.y) / (h.ry + m); return ddx * ddx + ddy * ddy < 1; }
      return Math.hypot(x - h.x, y - h.y) < h.r + m;
    }
    const c = Math.cos(-(h.rot || 0)), sn = Math.sin(-(h.rot || 0)), dx = x - h.x, dy = y - h.y, lx = dx * c - dy * sn, ly = dx * sn + dy * c;
    if (h.kind === 'poly') return Math.hypot(lx, ly) < h.r + m;
    if (h.kind === 'moon') return Math.abs(lx) < h.a + m && ly > -h.a - m && ly < m;
    return Math.abs(lx) < h.w / 2 + m && Math.abs(ly) < h.h / 2 + m;
  }
  const blocked = (x, y, holes, m) => holes.some((h) => inside(h, x, y, m));

  // absolute position of every complication; children of a subdial ride on its centre and rotation
  function geom(design, phi) {
    const _ = L(), comps = design.comps || [], byId = {}, G = {};
    comps.forEach((c) => (byId[c.id] = c));
    const place = (c, depth) => {
      if (G[c.id]) return G[c.id];
      let hx = C, hy = C, hr = 0, host = 'dial';
      const hc = c.type !== 'subdial' && c.host && c.host !== 'dial' ? byId[c.host] : null;
      if (hc && hc.type === 'subdial' && depth < 4) { const hg = place(hc, depth + 1); hx = hg.x; hy = hg.y; hr = hg.rot; host = hc.id; }
      let x, y;
      if (c.type === 'opening' && c.show === 'balance') { const q = rotAbout(_.BAL0.x, _.BAL0.y, phi || 0); x = q[0]; y = q[1]; host = 'dial'; hx = C; hy = C; hr = 0; }
      else { const a = rad(+c.angle || 0) + hr, d = +c.dist || 0; x = hx + Math.sin(a) * d; y = hy - Math.cos(a) * d; }
      return (G[c.id] = { id: c.id, x, y, rot: rad(+c.rot || 0) + hr, host, hx, hy, hrot: hr });
    };
    comps.forEach((c) => place(c, 0));
    return G;
  }
  function layout(design, phi) {
    const G = geom(design, phi), list = design.comps || [], comps = [], flares = [], subs = [], dialHoles = [], subHoles = {}, hits = [], subZ = {};
    let wearIn = 0;
    list.forEach((c) => {
      if (c.type !== 'subdial') return;
      const g = G[c.id], r = Math.max(10, +c.size || 50);
      const s = { id: c.id, x: g.x, y: g.y, r, rot: g.rot, rim: c.rim || null, style: c.style || 'enamel', color: c.color || 'match', open: c.open > 0 ? r * Math.min(0.85, +c.open) : 0,
        height: c.height == null ? 1 : +c.height, tex: c.tex, wa: c.weaveAngle, ws: c.weaveScale,
        /* CE4 (v1.9.2-ED): the drop lifts this face's own cast shadow off the shared light
         * distance — the shadow falls further (or nearer, below 0) without the plate moving.
         * Missing and 0 are the same drawing: the factor is exactly 1. */
        drop: Math.max(-1, Math.min(3, +c.drop || 0)),
        /* E2 (owner, 2026-11-26; schema 4): the face's OWN drop -- its distance (absolute: no
         * shared slider scales it), softness and opacity. null when the face names none, and
         * then it casts the dial's as schema 3 did. Its direction is the watch's one light. */
        dropDist: numOk(c.dropDist) ? Math.max(0, +c.dropDist) : null, dropBlur: numOk(c.dropBlur) ? Math.max(0, +c.dropBlur) : null,
        dropOp: numOk(c.dropOp) ? Math.max(0, +c.dropOp) : null };
      /* D43 P5d.2: a face's form. A slider is a plate along a track `slideLen` px long at
       * `slideAngle` degrees (0 = the lowest value at the left), with a slot cut through it a
       * hand may ride in (faceFit sets the hand's slide to the slot). */
      s.form = c.form === 'slider' ? 'slider' : 'round';
      if (s.form === 'slider') {
        const len = Math.max(40, Math.min(400, c.slideLen == null ? Math.round(r * 2) : +c.slideLen)), ang = rad(c.slideAngle == null ? 0 : +c.slideAngle);
        const hh = Math.max(14, r * 0.5), hl = len / 2 + Math.max(10, r * 0.3), ux = Math.cos(ang), uy = Math.sin(ang), nx = -uy, ny = ux;
        const off = -hh * 0.32, sw = Math.max(5, Math.min(hh * 0.8, c.slotW == null ? r * 0.16 : +c.slotW));
        s.slide = { len, ang, ux, uy, nx, ny, hh, hl, rad: hh * 0.55, sx: g.x + nx * off, sy: g.y + ny * off, sw, floor: c.slotFloor === 'movement' ? 'movement' : 'dial' };
        s.open = 0;
      }
      subs.push(s); subHoles[c.id] = []; subZ[c.id] = 1 + subs.length * 0.01;
      if (s.form === 'slider' && !s.transparent) {
        // the slot is a real cut: through the plate onto the dial, or on through the dial to the movement
        const sl = s.slide, hole = { kind: 'slot', x: sl.sx, y: sl.sy, w: sl.len + sl.sw, h: sl.sw, rot: sl.ang, style: c.slotStyle || 'bevel' };
        if (hole.style === 'frame' && c.frameColor && c.frameColor !== 'gilt') hole.fc = c.frameColor;
        subHoles[c.id].push(hole);
        if (sl.floor === 'movement') dialHoles.push(Object.assign({}, hole, { hidden: true }));
      }
      // The open-centre punch exists to expose the movement under a plate that is
      // otherwise opaque. A transparent subdial lays no plate, so punching would only
      // erase the author's baked-in art: the layout skips it and exportKit skips the
      // layer, which is the same "no subdial in this kit" route prep already supports.
      s.transparent = s.style === 'transparent';
      if (s.open && !s.transparent) dialHoles.push({ kind: 'circle', x: s.x, y: s.y, r: s.open + 4, hidden: true });
      hits.push({ id: c.id, x: g.x, y: g.y, r: (s.form === 'slider' ? Math.max(s.slide.hl, s.slide.hh) : r) + 2.5, z: subZ[c.id] });
    });
    /* D43 P5d.3c: a wheel is a disc, a ring or a barrel the author sizes outright: its outer
     * radius (`size`), a ring's inner radius, the radius its figures sit on (`trad`), their
     * px size, face and turn, and its edge's curvature. It reads its value at `read`
     * degrees round its own centre (a barrel: at its front). A cutout is its own part: it
     * stands at `at` along the wheel's figures (the reading point, unless moved) and then
     * wherever its offset and turn put it; its size never touches the figures. */
    const wheels = [], bars = { dial: [] };
    const firstAt = {}; list.forEach((c) => { if (c.type === 'cutout' && firstAt[c.host] == null) firstAt[c.host] = +c.at || 0; });
    list.forEach((c) => {
      if (c.type !== 'wheel') return;
      const g = G[c.id], r = Math.max(10, +c.size || 40), onSub = g.host !== 'dial' && subHoles[g.host] ? g.host : null;
      const spec = wheelSpec(c.shows || 'date', c.digit, !!c.blank0); if (!spec) return;
      const form = spec.moon ? 'disc' : WHEEL_FORMS[c.form] ? c.form : 'disc';
      const ri = form === 'ring' ? Math.max(2, Math.min(r - 4, c.inner != null ? +c.inner : r * 0.62)) : 0;
      // a wheel the author has given no figure size takes the largest its figures fit round it without
      // touching (never below the legible floor)
      const len0 = Math.max(1, ...Array.from({ length: Math.min(spec.n, 60) }, (_, i) => String(spec.lab(i)).length));
      const r0 = form === 'ring' ? (c.trad != null ? +c.trad : (r + ri) / 2) : c.trad != null ? +c.trad : r * 0.86;
      /* P5d.3n: how far a figure reaches across the band, per px of figure size. The figures keep
       * one angle to the radius all the way round (level ones turn with the wheel's reading), so a
       * level figure read at 3 o'clock lays its width across the band, one tangent to it its height. */
      const fangR = c.face === 'ring' ? rad(+c.fang || 0) : null;
      const across = Math.abs(fangR != null ? Math.sin(fangR + rad(+c.trot || 0)) : Math.sin(rad(c.read != null ? +c.read : firstAt[c.id] != null ? firstAt[c.id] : 90) - rad(+c.trot || 0)));
      const reach = across * (0.62 * len0 + 0.1) + Math.sqrt(Math.max(0, 1 - across * across)) * 0.8;
      // a ring's own figures fit across its band as well as round it
      const fsFit = Math.min(r * 0.3, form === 'barrel' ? r * 0.9 : (TAU * r0) / spec.n / (0.62 * len0 + 0.35), form === 'ring' ? Math.max(1, r - ri - 4) / reach : Infinity);
      // under a magnifier the figures are cut larger, as the lens would show them
      const mag = Math.max(1, ...list.filter((q) => q.type === 'cutout' && q.host === c.id && LENS_MAG[q.lens]).map((q) => LENS_MAG[q.lens]));
      const fs = legible((c.fpx != null ? +c.fpx : fsFit) * mag);   // the author's px, or the largest that fits, never below the floor
      const lr = form === 'barrel' ? 0 : Math.max(ri + 1, Math.min(r - 1, c.trad != null ? +c.trad : form === 'ring' ? (r + ri) / 2 : r - fs * 0.85));
      const longest = Math.max(1, ...Array.from({ length: Math.min(spec.n, 60) }, (_, i) => String(spec.lab(i)).length));
      wheels.push({ id: c.id, x: g.x, y: g.y, r, ri, form, host: onSub || 'dial', spec, fs, lr, longest,
        read: rad(c.read != null ? +c.read : firstAt[c.id] != null ? firstAt[c.id] : 90), face: WHEEL_FACES[c.face] ? c.face : 'up', trot: rad(+c.trot || 0),
        fang: fangR,
        style: WHEEL_STYLES[c.fstyle] ? c.fstyle : 'bold', edge: c.edge == null ? 0.15 : Math.max(0, Math.min(1, +c.edge)),
        len: form === 'barrel' ? Math.max(fs, c.len != null ? +c.len : fs * (0.62 * longest + 0.6)) : 0,
        dir: c.dir === 'ccw' ? -1 : 1, smooth: c.cadence === 'smooth', ease: +c.ease || 0,
        overhang: onSub && c.overhang === 'shown', bg: c.wbg, ink: c.wink, font: c.wfont, mstyle: c.mstyle,
        exposed: !spec.moon && c.exposed === true, ticks: WHEEL_TICKS[c.ticks] ? c.ticks : 'none', every: Math.max(1, +c.every | 0 || 1),
        rim: WHEEL_RIMS[c.rim] ? c.rim : 'none', accent: c.accent && c.accent !== 'auto' ? c.accent : null, finish: WHEEL_FINISHES[c.wfinish] ? c.wfinish : 'flat',
        // the markers: where the ticks stand, how long (0 fits them to the figures), how thick, how far in from the edge; the rim lines likewise
        tpos: TICK_POS[c.tpos] && (form === 'ring' || c.tpos === 'outer' || c.tpos === 'centre') ? c.tpos : 'outer', tlen: Math.max(0, +c.tlen || 0),
        tw: c.tw != null ? Math.max(0.3, Math.min(6, +c.tw)) : 1.6, tm: c.tm != null ? Math.max(0, Math.min(20, +c.tm)) : 1.5,
        rpos: RIM_POS[c.rpos] && (form === 'ring' || c.rpos === 'outer') ? c.rpos : form === 'ring' ? 'both' : 'outer',
        rw: c.rw != null ? Math.max(0.3, Math.min(6, +c.rw)) : 1.2, rm: c.rm != null ? Math.max(0, Math.min(20, +c.rm)) : 0.2, rgap: c.rgap != null ? Math.max(1, Math.min(12, +c.rgap)) : 3,
        fe: (fs * reach) / 2,
        msize: spec.moon ? Math.max(0.12, Math.min(0.48, c.msize != null ? +c.msize : 0.33)) : 0, mpos: spec.moon ? Math.max(0.2, Math.min(0.8, c.mpos != null ? +c.mpos : 0.5)) : 0, seed: String(c.id).split('').reduce((h, ch) => (h * 31 + ch.charCodeAt(0)) | 0, 7) & 0xffff, cut: [], holes: [] });
      // a wheel lies under the dial, so it is grabbed only near its arbour (r x 0.35) and the
      // dial keeps the rest of its pixels; its selection outline still traces the whole wheel (o)
      hits.push({ id: c.id, x: g.x, y: g.y, r: form === 'barrel' ? r : r * 0.35, o: r, z: (onSub ? subZ[onSub] : 0) - 0.5 });
    });
    const wheelOf = {}; wheels.forEach((w) => { wheelOf[w.id] = w; });
    // where a cutout stands: along the wheel's figures at `at` (its reading point by default), then moved
    const cutAt = (w, c) => {
      const at = c.at != null ? rad(+c.at) : w.read, bx = w.form === 'barrel' ? w.x : w.x + Math.sin(at) * w.lr, by = w.form === 'barrel' ? w.y : w.y - Math.cos(at) * w.lr;
      // with the figures: the turn a figure has where this cutout stands on the ring
      const lie = CUT_LIES[c.lie] ? c.lie : 'auto';
      const tilt = w.form === 'barrel' ? w.trot : lie === 'ring' ? at : lie === 'level' ? 0 : (w.fang != null ? at + w.fang : 0) + w.trot;
      return { at, x: bx + (+c.dx || 0), y: by + (+c.dy || 0), rot: rad(+c.rot || 0) + tilt };
    };
    // a cutout's size when the author has not set one: the widest figure and a margin, at the figure size
    const cutW = (w) => w.fs * (0.62 * w.longest + 0.55), cutH = (w) => w.fs * 1.3;
    const cuts = list.filter((c) => c.type === 'cutout' && wheelOf[c.host]), taken = {};
    cuts.forEach((c) => {
      if (taken[c.id]) return;
      const w = wheelOf[c.host], p = cutAt(w, c), at = p.at, cx = p.x, cy = p.y;
      let cw = Math.max(6, +c.w || cutW(w)), ch = Math.max(6, +c.h || cutH(w)); const style = c.style || 'frame';
      // on a ring, a cutout the author has not sized stays inside the band across its radius
      if (w.form === 'ring') { const lim = Math.max(8, w.r - w.ri - 4); if (Math.abs(Math.sin(at)) > 0.5) { if (!+c.w) cw = Math.min(cw, lim); } else if (!+c.h) ch = Math.min(ch, lim); }
      // a magnified window shows one figure: no wider round the wheel than a figure's pitch
      if (LENS_MAG[c.lens] && w.form !== 'barrel' && !w.spec.moon) { const pitch = Math.max(8, (TAU * w.lr) / w.spec.n - 2); if (Math.abs(Math.sin(at)) > 0.5) { if (!+c.h) ch = Math.min(ch, pitch); } else if (!+c.w) cw = Math.min(cw, pitch); }
      // a moon cutout is the moonphase's aperture: a half circle over the wheel's own centre,
      // opening toward `at`, its two humps hiding the moon that is not in season
      // (its aperture's width is the author's, or the disc's own diameter)
      // a moon wheel's cutout is locked to its disc: on its centre, facing where the wheel reads, its
      // aperture a share of the disc (ap); the wheel's own size and Opening faces move it
      let hole = c.shape === 'moon' || w.spec.moon ? { kind: 'moon', x: w.x, y: w.y, a: w.r, rot: w.read }   // the aperture is the disc (owner: locked at 100%)
        : c.shape === 'round' ? { kind: 'circle', x: cx, y: cy, r: Math.max(cw, ch) / 2 }
        : c.shape === 'slot' ? { kind: 'slot', x: cx, y: cy, w: cw * 1.4, h: ch * 0.8, rot: at + Math.PI / 2 + p.rot }
        : c.shape === 'arc' && w.form !== 'barrel' ? (() => { const half = Math.max(rad(4), Math.min(Math.PI, rad(+c.span || 36) / 2)), r0 = w.lr - ch / 2, r1 = w.lr + ch / 2;
          return { kind: 'arc', x: cx, y: cy, cx: w.x + (+c.dx || 0), cy: w.y + (+c.dy || 0), r0, r1, a0: at - half - Math.PI / 2, a1: at + half - Math.PI / 2 }; })()
        : { kind: 'rect', x: cx, y: cy, w: cw, h: ch, rad: 2, rot: p.rot };
      // two joined windows read as one frame, with a bar across the seam (a big date)
      const mate = c.join ? cuts.find((q) => q.id === c.join && !taken[q.id]) : null;
      if (mate && hole.kind === 'rect' && !hole.rot && (mate.shape || 'window') === 'window') {
        const w2 = wheelOf[mate.host], p2 = cutAt(w2, mate), m = { x: p2.x, y: p2.y, w: Math.max(6, +mate.w || cutW(w2)), h: Math.max(6, +mate.h || cutH(w2)) };
        const x0 = Math.min(cx - cw / 2, m.x - m.w / 2), x1 = Math.max(cx + cw / 2, m.x + m.w / 2), y0 = Math.min(cy - ch / 2, m.y - m.h / 2), y1 = Math.max(cy + ch / 2, m.y + m.h / 2);
        hole = { kind: 'rect', x: (x0 + x1) / 2, y: (y0 + y1) / 2, w: x1 - x0, h: y1 - y0, rad: 2, rot: 0 };
        taken[mate.id] = true;
        if (c.bar !== false) (bars[w.host] = bars[w.host] || []).push({ x: (cx + m.x) / 2, y: (y0 + y1) / 2, h: y1 - y0, fc: c.frameColor });
        w2.cut.push({ id: mate.id, at: p2.at }); w2.holes.push(hole);
      }
      /* a cutout is backed by its wheel all the way round, or it opens onto the movement: one the
       * author has not sized shrinks until it is, one the author sized is flagged for the panel */
      if (w.form !== 'barrel' && hole.kind !== 'moon' && !mate) {   // (a joined frame spans two wheels: each backs its own half)
        const lo = (w.form === 'ring' ? w.ri : 0) + 0.5, hi = w.r - 0.5;
        const off = (q) => holePts(q).some(([px, py]) => { const d = Math.hypot(px - w.x, py - w.y); return d > hi || d < lo; });
        if (off(hole) && !(+c.w) && !(+c.h)) {
          for (let i = 0; i < 40 && off(hole); i++) {
            if (hole.kind === 'arc') { const m = (hole.r0 + hole.r1) / 2, hw = (hole.r1 - hole.r0) * 0.47; hole.r0 = m - hw; hole.r1 = m + hw; }
            else if (hole.kind === 'circle') hole.r *= 0.95; else { hole.w *= 0.95; hole.h *= 0.95; }
          }
        }
        if (off(hole)) hole.uncovered = true;
      }
      /* owner, 2026-11-06: a sub-dial's cutout is never off the sub-dial. One on a wheel that sits
       * on a face is shrunk until it fits inside that face (sized by the author or not), and if
       * its centre lies off the face it is drawn in toward the face's centre until it fits. */
      const face = w.host !== 'dial' ? subs.find((q) => q.id === w.host) : null;
      if (face && hole.kind !== 'moon') {
        const lim = face.r - 1, outF = (q) => holePts(q).some(([px, py]) => Math.hypot(px - face.x, py - face.y) > lim);
        for (let i = 0; i < 40 && outF(hole); i++) {
          if (hole.kind === 'arc') { const m = (hole.r0 + hole.r1) / 2, hw = (hole.r1 - hole.r0) * 0.47; hole.r0 = m - hw; hole.r1 = m + hw; }
          else if (hole.kind === 'circle') hole.r *= 0.95; else { hole.w *= 0.95; hole.h *= 0.95; }
        }
        for (let i = 0; i < 120 && outF(hole) && hole.kind !== 'arc'; i++) {
          const dx = hole.x - face.x, dy = hole.y - face.y, d = Math.hypot(dx, dy) || 1, k = Math.max(0, d - 1) / d;
          hole.x = face.x + dx * k; hole.y = face.y + dy * k;
        }
      }
      hole.style = style === 'lip' ? 'frame' : style; if (hole.style === 'frame' && c.frameColor && c.frameColor !== 'gilt') hole.fc = c.frameColor;
      // the stage's eye with the wheel switched off (viewBare, never in a saved design): the hole
      // stays open onto what lies under it, without the face's shadow falling into it
      if (c.viewBare) hole.bare = true;
      if (LENS_MAG[c.lens]) hole.lens = c.lens;
      // a cutout on a dial-hosted wheel is sealed like a dial window: the value is composited, no hole ships
      if (w.host === 'dial') hole.seal = true;
      (w.host === 'dial' ? dialHoles : subHoles[w.host]).push(hole);
      w.cut.push({ id: c.id, at }); w.holes.push(hole);
      const b = holeBox(hole);
      // `of`: what shows through it is its wheel, which a click there reaches first (pickAll)
      hits.push({ id: c.id, of: w.id, x: (b[0] + b[2]) / 2, y: (b[1] + b[3]) / 2, r: Math.max(b[2] - b[0], b[3] - b[1]) / 2 + 2, z: w.host === 'dial' ? 0.002 : subZ[w.host] + 0.006 });
    });
    /* P5d.3n: an index, on the crystal at its wheel's reading point, out from its centre across the
     * wheel (or every wheel there that shares the centre and the point and is not read through cutouts
     * of its own), a little past each edge */
    const indexes = [];
    list.forEach((c) => {
      const w = c.type === 'index' && wheelOf[c.host]; if (!w || w.spec.moon || w.form === 'barrel') return;
      const key = (q) => Math.abs(q.x - w.x) < 0.5 && Math.abs(q.y - w.y) < 0.5 && Math.abs(normDeg(((q.read - w.read) * 180) / Math.PI)) < 0.5;
      const span = INDEX_SPANS[c.span] ? c.span : 'all', on = span === 'own' ? [w] : wheels.filter((q) => q === w || (q.form !== 'barrel' && !q.spec.moon && key(q) && (q.exposed || !q.cut.length)));
      const inner = (q) => (q.form === 'ring' ? q.ri : Math.max(0, q.lr - q.fs)), over = c.over != null ? Math.max(0, Math.min(30, +c.over)) : 4;
      const style = INDEX_STYLES[c.istyle] ? c.istyle : 'laser';
      indexes.push({ id: c.id, wheel: w.id, x: w.x, y: w.y, a: w.read, r0: Math.max(0, Math.min(...on.map(inner)) - over), r1: Math.max(...on.map((q) => q.r)) + over, style,
        color: c.color && c.color !== 'auto' ? c.color : w.accent || '#ff2d55', thick: c.thick != null ? Math.max(0.5, Math.min(6, +c.thick)) : 2,
        glow: c.glow != null ? Math.max(0, Math.min(1, +c.glow)) : style === 'line' || style === 'frame' ? 0 : 1, hw: c.iw != null ? Math.max(2, Math.min(40, +c.iw)) : null });
      const r = (indexes[indexes.length - 1].r0 + indexes[indexes.length - 1].r1) / 2;
      hits.push({ id: c.id, x: w.x + Math.sin(w.read) * r, y: w.y - Math.cos(w.read) * r, r: 10, z: 1.9 });
    });
    list.forEach((c) => {
      if (c.type === 'subdial' || c.type === 'hand' || c.type === 'wheel' || c.type === 'cutout' || c.type === 'index') return;   // a hand is drawn by buildHands; wheels, cutouts and indexes above
      // legibility: a window's text is 18 px (a date) or 15 px at size 1, so a window is never set
      // smaller than the size that lands it on LEGIBLE_PX -- its aperture grows with it
      const g = G[c.id], sz = c.type === 'window' ? Math.max(+c.size || 1, LEGIBLE_PX / (c.shows === 'date' || !c.shows ? 18 : 15)) : +c.size || 1, onSub = g.host !== 'dial' && subHoles[g.host] ? g.host : null;
      // A transparent subdial ships no plate of its own, so anything hosted on it has
      // to be carried by the dial instead -- otherwise it exists only in the pointer
      // hand's geometry and vanishes from both the preview and the kit.
      const thost = onSub ? subs.some((q) => q.id === onSub && q.transparent) : false;
      if (c.type === 'flare') {
        const onPlate = c.host === 'plate';
        flares.push(Object.assign({}, c, { x: g.x, y: g.y, rot: g.rot, hx: g.hx, hy: g.hy, host: onPlate ? 'plate' : onSub || 'dial' }));
        hits.push({ id: c.id, x: g.x, y: g.y, r: Math.max(8, sz * Math.max(c.icon === 'text' ? 2.2 : 1.15, c.bg && c.bg !== 'none' ? Math.max(+c.bgW || 1.6, +c.bgH || 1) : 0)), z: onPlate ? -1 : (onSub ? subZ[onSub] : 0) + 0.008 });
        return;
      }
      let hole;
      if (c.type === 'opening') {
        const centred = Math.hypot(g.x - C, g.y - C) < 4, sh = c.shape || 'circle', b = { x: g.x, y: g.y, rot: g.rot };
        hole = sh === 'square' ? Object.assign(b, { kind: 'rect', w: sz * 1.8, h: sz * 1.8, rad: sz * 0.2 })
          : sh === 'hex' ? Object.assign(b, { kind: 'poly', n: 6, r: sz }) : sh === 'oct' ? Object.assign(b, { kind: 'poly', n: 8, r: sz })
          : sh === 'slot' ? Object.assign(b, { kind: 'slot', w: sz * 2.6, h: sz * 1.2 }) : sh === 'arch' ? Object.assign(b, { kind: 'arch', w: sz * 1.5, h: sz * 2 })
          : { kind: 'circle', x: g.x, y: g.y, r: sz };
        hole.style = c.style === 'lip' && !(centred && sh === 'circle') ? 'frame' : c.style || 'bevel';
        if (hole.style === 'frame' && c.frameColor && c.frameColor !== 'gilt') hole.fc = c.frameColor;
        if (centred && sh === 'circle' && !onSub) wearIn = Math.max(wearIn, sz);
        if (onSub && !thost) { subHoles[onSub].push(hole); dialHoles.push(Object.assign({}, hole, { hidden: true })); } else dialHoles.push(hole);
        const bb = holeBox(hole);
        hits.push({ id: c.id, x: g.x, y: g.y, r: Math.max(bb[2] - bb[0], bb[3] - bb[1]) / 2, z: onSub ? subZ[onSub] + 0.005 : 0 });
        return;
      }
      if (c.type === 'moon') hole = ROUND_MOON[c.style] ? { kind: 'circle', x: g.x, y: g.y, r: sz * 0.62, style: c.style === 'sphere' ? 'frame' : 'bevel' } : { kind: 'moon', x: g.x, y: g.y, a: sz, rot: g.rot, style: 'frame' };
      else {
        const ws = c.shows === 'custom' ? [customWidth(c), 22] : WIN_SIZE[c.shows] || WIN_SIZE.date;
        const w = ws[0] * sz * (+c.ww || 1), h = ws[1] * sz * (+c.wh || 1);
        /* A round date window is a real complication (a cyclops under a domed crystal,
         * an opening punched through a enamel dial for a single numeral), so the
         * aperture shape is the author's and not a consequence of the data it shows.
         * The circle takes the LONGER side as its diameter: flipping a square window
         * to round then keeps the text it framed instead of shrinking to the short
         * axis and clipping the glyph. Once the author pulls Width and Height apart
         * the round aperture becomes a true ellipse: half of each side is a radius,
         * which is the only way a window can be taller than it is wide and still
         * show its whole date. */
        const squarer = (+c.ww || 1) === (+c.wh || 1);
        hole = c.wshape === 'circle' ? (squarer
            ? { kind: 'circle', x: g.x, y: g.y, r: Math.max(w, h) / 2, style: c.style || 'frame' }
            : { kind: 'circle', x: g.x, y: g.y, r: w / 2, ry: h / 2, style: c.style || 'frame' })
          : { kind: 'rect', x: g.x, y: g.y, w, h, rad: 2.5 * sz, rot: g.rot, style: c.style || 'frame' };
        if (hole.style === 'frame' && c.frameColor && c.frameColor !== 'gilt') hole.fc = c.frameColor;
      }
      // A dial-hosted window/moon is an opaque data disc, not a viewport: seal its
      // aperture so the shipped dial carries no hole there. The value is composited
      // over the dial at frame build (once a day); the bank never DMA's under it. A
      // subdial-hosted disc is NOT sealed -- the subdial is opaque already, so its
      // punch stays to show the disc, and the geartrain under it is culled by the
      // subdial itself. Skeleton openings ('opening', below) keep their holes.
      if (!onSub || thost) hole.seal = true;
      /* D3 (v1.9.5, owner: "Window shows time too"): a custom window whose format names the time
       * is a window frame and disc with no text of its own, and its words are a datetext line in
       * the window -- the same line "Logo or words · Date (custom format)" is, with its "Time as
       * digits" choice -- so the stage writes it live and the bake carries it as the dial's words
       * rows (clockText) instead of one day's text frozen into the plate. A window that names no
       * time is drawn exactly as it always was. */
      const wt = c.type === 'window' && c.shows === 'custom' && fmtHasTime(c.fmt || 'ddd DD MMM');
      comps.push(Object.assign({ id: c.id, rrot: c.type === 'moon' && ROUND_MOON[c.style] ? rad(+c.rot || 0) : 0, type: c.type === 'moon' ? 'moon' : c.shows || 'date', fmt: c.fmt || 'ddd DD MMM', fcase: c.fcase, style: c.style, disc: c.disc || 'auto', dc: c.discColor, tc: c.textColor, wf: c.wfont, mc: c.moonColor, mc2: c.moonColor2, mbg: c.moonBg, host: onSub || 'dial', hole, k: sz }, wt ? { blank: true, liveTime: true } : {}));
      // the window's text size (drawComp: 700 at 15 px x its size) as a flare's (2 x size), its 1.5 px tracking as a share of that
      if (wt) flares.push({ id: c.id, type: 'flare', icon: 'datetext', winText: true, fmt: c.fmt || 'ddd DD MMM', fcase: c.fcase, font: c.wfont, weight: 'bold', size: 7.5 * sz, spacing: 0.2,
        style: 'print', color: 'auto', winTc: c.textColor, winDisc: c.disc || 'auto', ...(c.timeDigits === true ? { timeDigits: true } : {}), ...(c.glow && isHex(c.glow.color) ? { glow: c.glow } : {}),
        ...(() => { const r = c.wshape === 'circle' ? 0 : g.rot || 0, dx = 0.75 * sz, dy = sz; return { x: g.x + dx * Math.cos(r) - dy * Math.sin(r), y: g.y + dx * Math.sin(r) + dy * Math.cos(r), rot: r }; })(),
        hx: g.hx, hy: g.hy, host: onSub || 'dial' });
      (onSub && !thost ? subHoles[onSub] : dialHoles).push(hole);
      const b = holeBox(hole);
      hits.push({ id: c.id, x: (b[0] + b[2]) / 2, y: (b[1] + b[3]) / 2, r: Math.max(b[2] - b[0], b[3] - b[1]) / 2 + 2, z: onSub ? subZ[onSub] + 0.005 : 0 });
    });
    hits.sort((a, b) => a.z - b.z || b.r - a.r);
    return { comps, flares, subs, dialHoles, subHoles, wearIn, hits, G, wheels, bars, indexes };
  }

  function cutHoles(ctx, holes, pal, glow) {
    const _ = L();
    ctx.save(); ctx.globalCompositeOperation = 'destination-out'; ctx.fillStyle = '#000';
    holes.forEach((h) => { ctx.beginPath(); holePath(h)(ctx); ctx.fill(); });
    ctx.restore();
    const vis = holes.filter((h) => !h.hidden); if (!vis.length) return;
    // overlapping openings read as one merged opening: shadows come only from real dial edges, rims vanish inside a neighbour
    const bx = vis.map(holeBox), ov = (i, j) => bx[i][0] < bx[j][2] + 6 && bx[j][0] < bx[i][2] + 6 && bx[i][1] < bx[j][3] + 6 && bx[j][1] < bx[i][3] + 6;
    const solid = cv(S), so = solid.getContext('2d'); so.fillStyle = '#000'; so.fillRect(0, 0, S, S);
    so.globalCompositeOperation = 'destination-out'; holes.forEach((h) => { so.beginPath(); holePath(h)(so); so.fill(); });
    const SL = cv(S), sl = SL.getContext('2d'), BL = cv(S), bl = BL.getContext('2d');
    const erase = (x, list) => { if (!list.length) return; x.save(); x.setTransform(1, 0, 0, 1, 0, 0); x.globalCompositeOperation = 'destination-out'; x.filter = 'none'; x.fillStyle = '#000'; list.forEach((o) => { x.beginPath(); holePath(o)(x); x.fill(); }); x.restore(); };
    vis.forEach((h, i) => {
      // the inner shade scales with the opening's depth across: a box's height, an arc's band (its box
      // grows with its sweep, which had darkened a longer arc for no reason)
      const p = holePath(h), b = bx[i], k = Math.max(0.25, Math.min(1, (h.kind === 'arc' ? h.r1 - h.r0 : b[3] - b[1]) / 320)), ak = 0.45 + 0.55 * k;
      const near = vis.filter((o, j) => j !== i && ov(i, j)), before = vis.filter((o, j) => j < i && ov(i, j));
      sl.clearRect(0, 0, S, S);
      if (!h.bare) [[5, 8, 0.85], [-5, 8, 0.85], [16, 28, 0.75], [-16, 28, 0.75], [30, 50, 0.5], [-30, 50, 0.5], [0, 6, 0.5]].forEach(([oy, blr, al]) => {
        sl.save(); sl.beginPath(); p(sl); sl.clip();
        sl.shadowColor = 'rgba(0,0,0,' + al * ak + ')'; sl.shadowBlur = blr * k; sl.shadowOffsetY = oy * k;
        sl.drawImage(solid, 0, 0); sl.restore();
      });
      erase(sl, before); ctx.drawImage(SL, 0, 0);
      bl.clearRect(0, 0, S, S); let lt = null;
      if (h.style === 'lip') {
        let g = bl.createRadialGradient(h.x, h.y, h.r - 22, h.x, h.y, h.r);
        g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.4)');
        bl.fillStyle = g; bl.beginPath(); p(bl); bl.fill();
        bl.strokeStyle = 'rgba(0,0,0,.65)'; bl.lineWidth = 2.5; bl.beginPath(); bl.arc(h.x, h.y, h.r + 0.5, 0, TAU); bl.stroke();
        bl.strokeStyle = 'rgba(255,250,235,.35)'; bl.lineWidth = 1; bl.beginPath(); bl.arc(h.x, h.y, h.r + 2.6, 0, TAU); bl.stroke();
        lt = cv(S); const lx = lt.getContext('2d'); lx.globalCompositeOperation = 'lighter';
        g = lx.createRadialGradient(h.x, h.y, h.r - 6, h.x, h.y, h.r + 22);
        const t1 = _.tint('255,150,60'); g.addColorStop(0, `rgba(${t1},0)`); g.addColorStop(0.3, `rgba(${t1},${Math.min(1, 0.08 * glow)})`); g.addColorStop(1, `rgba(${t1},0)`);
        lx.fillStyle = g; lx.beginPath(); lx.arc(h.x, h.y, h.r + 22, 0, TAU); lx.arc(h.x, h.y, h.r + 1.5, 0, TAU, true); lx.fill();
        _.sideWash(lx, 0.75, 70, '255,170,70', 0.55 * glow, h.r + 1);
        _.specular(lx, h.r - 1.5, 3.2, [[0, 0.42, 1], [Math.PI, 0.42, 1]], '255,165,70', 0.95 * glow, 4, 21);
        _.specular(lx, h.r + 2.4, 1.8, [[0, 0.3, 0.8], [Math.PI, 0.3, 0.8], [Math.PI * 1.3, 0.35, 0.35]], '255,232,190', 0.7 * glow, 2, 22);
      } else if (h.style === 'frame') {
        // The raised ring is struck in the author's metal; gilt -- no choice made -- is
        // still the movement's own finish, so an untouched dial keeps the palette it
        // always had and the hairlines that go with its warmth.
        const fp = h.fc && FRAME_PALS[h.fc] ? FRAME_PALS[h.fc] : pal;
        bl.beginPath(); p(bl); bl.lineWidth = 2.6; bl.strokeStyle = _.grad(bl, h.x, h.y, (b[2] - b[0]) / 2 + 3, fp); bl.stroke();
        bl.beginPath(); p(bl, -0.5, -0.6); bl.lineWidth = 0.6; bl.strokeStyle = fp === pal ? 'rgba(255,240,200,.55)' : 'rgba(255,255,255,.5)'; bl.stroke();
        bl.beginPath(); p(bl, 0.4, 0.8); bl.lineWidth = 0.6; bl.strokeStyle = 'rgba(0,0,0,.55)'; bl.stroke();
      } else if (h.style !== 'plain') {
        bl.beginPath(); p(bl); bl.lineWidth = 2.2; bl.strokeStyle = 'rgba(0,0,0,.55)'; bl.stroke();
        const CH = _.tint('255,205,130');
        bl.save(); bl.filter = 'blur(0.6px)'; bl.lineWidth = 1.3;
        const ix = Math.cos(LIGHT.inner) * 1.3, iy = Math.sin(LIGHT.inner) * 1.3;
        bl.beginPath(); p(bl, ix, iy); bl.strokeStyle = `rgba(${CH},${Math.min(1, 0.4 * glow)})`; bl.stroke();
        bl.beginPath(); p(bl, -ix, -iy); bl.strokeStyle = `rgba(${CH},${Math.min(1, 0.28 * glow)})`; bl.stroke();
        bl.restore();
      }
      erase(bl, near); ctx.drawImage(BL, 0, 0);
      if (lt) { let sp = spun(lt, LIGHT.inner); if (sp === lt && near.length) { sp = cv(S); sp.getContext('2d').drawImage(lt, 0, 0); } erase(sp.getContext('2d'), near); ctx.save(); ctx.globalCompositeOperation = 'lighter'; ctx.drawImage(sp, 0, 0); ctx.restore(); }
    });
  }

  // ---------- printing
  function inkCtx(ctx, en) { ctx.strokeStyle = en.ink; ctx.fillStyle = en.ink; ctx.globalAlpha = 0.86; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; }
  function drawPerimeter(ctx, D, en, holes, g) {
    const spec = g.spec, okc = (v) => v && v !== 'auto';
    const NI = okc(D.perimColor) ? D.perimColor : en.ink;
    const radial = D.perimOrient === 'radial';
    const A = (i, n) => ((i + (g.between ? 0.5 : 0)) / n) * TAU - Math.PI / 2 + g.rotR;
    const TA = (i, n) => (i / n) * TAU - Math.PI / 2 + g.rotR;
    ctx.save(); inkCtx(ctx, en); ctx.strokeStyle = NI; ctx.fillStyle = NI;
    ctx.lineWidth = 0.6;
    ctx.beginPath(); ctx.arc(C, C, g.out + 1.6, 0, TAU); ctx.stroke();
    ctx.beginPath(); ctx.arc(C, C, g.inr - 1.6, 0, TAU); ctx.stroke();
    for (let i = 0; i < spec.n; i++) {
      const a = TA(i, spec.n), p1 = P(C, C, g.tick1, a), p2 = P(C, C, g.tick0, a);
      if (blocked(p2[0], p2[1], holes, 1)) continue;
      ctx.lineWidth = spec.maj(i) ? spec.tw : spec.qw;
      ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke();
    }
    const fk = D.perimFont || 'auto';
    setFace(fk);
    ctx.font = '600 ' + g.fs.toFixed(2) + 'px ' + (FONTS[fk] ? FONTS[fk][1] : SANS);
    for (let i = 0; i < spec.n; i++) {
      const a = A(i, spec.n), q = P(C, C, g.lab, a); if (blocked(q[0], q[1], holes, g.fs * 0.55)) continue;
      if (radial) { ctx.save(); ctx.translate(q[0], q[1]); ctx.rotate(a + Math.PI / 2); ctx.fillText(spec.lab(i), 0, 0.5); ctx.restore(); }
      else ctx.fillText(spec.lab(i), q[0], q[1] + 0.5);
    }
    ctx.restore();
  }
  // ---------- printing
  /* A chapter style, drawn for the units its hand reads (owner, 2026-11-06): N figure positions
   * (12 for hours, and for minutes or seconds, each five of them), KM ticks to a position (5, so
   * 60 round an hour's or a minute's turn), the quarters every N/4. An hour hand's units are the
   * very figures this code was written for, so an hour scale draws exactly the old chapter. */
  function printMain(ctx, D, en, holes, NX) {
    const N = D.__N || 12, KM = D.__K || 5, M = N * KM, Q = N % 4 === 0 ? N / 4 : 0, HALF = N % 2 === 0 ? N / 2 : -1;
    const labF = D.__lab || ((h) => String(h || 12)), romF = D.__rom || ((h) => ROMAN[h]), isQ = (h) => !!Q && h % Q === 0;
    const show = D.__show && (!D.numerals || D.numerals === 'all') ? D.__show : D.numerals === 'quarters' ? (h) => isQ(h) : DENSITY[D.numerals] || DENSITY.all, radial = (D.numOrient || (D.print === 'roman' ? 'radial' : 'upright')) === 'radial';
    const NI = D.numColor && D.numColor !== 'auto' ? D.numColor : en.ink, ns = Math.max(0.3, +D.numScale || 1);
    const okc = (v) => v && v !== 'auto', hS = (h) => ns * (h === 0 ? +D.n12Scale || 1 : h != null && isQ(h) ? +D.nQScale || 1 : 1);
    const fam = (k) => (k && FONTS[k] && FONTS[k][1]) || null, F12 = fam(D.n12Font), FQ = fam(D.nQFont);
    const hF = (h) => { const f = h === 0 ? F12 : h != null && isQ(h) ? FQ : null; if (!f) return ctx.font; const m = ctx.font.match(/^(.*?[\d.]+px)\s+(.*)$/); return m ? m[1] + ' ' + f : ctx.font; };
    const hC = (h, base) => (h === 0 && okc(D.n12Color) ? D.n12Color : h != null && isQ(h) && h !== 0 && okc(D.nQColor) ? D.nQColor : base);
    ctx.save(); inkCtx(ctx, en);
    const X = NX || ctx;
    const ring = (r) => { ctx.beginPath(); ctx.arc(C, C, r, 0, TAU); ctx.stroke(); };
    const tickN = (a, r0, r1, lw, col) => { const p1 = P(C, C, r0, a), p2 = P(C, C, r1, a); if (blocked(p2[0], p2[1], holes, 1)) return; X.save(); X.lineCap = 'butt'; X.globalAlpha = NX ? 1 : ctx.globalAlpha; X.strokeStyle = col; X.lineWidth = lw; X.beginPath(); X.moveTo(p1[0], p1[1]); X.lineTo(p2[0], p2[1]); X.stroke(); X.restore(); };
    const A = (i, n) => (i / n) * TAU - Math.PI / 2;
    const tick = (a, r0, r1, lw) => { const p1 = P(C, C, r0, a), p2 = P(C, C, r1, a); if (blocked(p2[0], p2[1], holes, 1)) return; ctx.lineWidth = lw; ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke(); };
    // legibility: a numeral lands at its font px x its scale x the frame's (a chapter drawn small
    // about a hand, K < 1), and never below LEGIBLE_PX
    const K = +D.__k || 1, slOf = (fpx, sc) => (fpx * sc * K < LEGIBLE_PX ? LEGIBLE_PX / (fpx * K) : sc);
    const put = (s, a, r, h) => {
      const sc = h == null ? ns : hS(h);
      const x = C + Math.cos(a) * r, y = C + Math.sin(a) * r;
      if (blocked(x, y, holes, 6 * sc)) return;
      X.save(); X.font = hF(h); X.globalAlpha = NX ? 1 : ctx.globalAlpha; X.textAlign = 'center'; X.textBaseline = 'middle';
      const fpx = parseFloat((X.font.match(/([\d.]+)px/) || [])[1]) || LEGIBLE_PX, sl = slOf(fpx, sc);
      X.translate(x, y); if (radial) X.rotate(a + Math.PI / 2); X.scale(sl, sl); X.fillStyle = hC(h, NI);
      if (!NX) { X.shadowColor = 'rgba(0,0,0,.4)'; const sk = devS(X); X.shadowBlur = 1.3 * sk; X.shadowOffsetY = sk; } X.fillText(s, 0, 1); X.restore();
    };
    /* At full size every figure is set as it comes. Drawn smaller, the figures are held and each
     * ring of them thinned to every k-th -- the smallest k of 1, 2, 3, 4, 6, 12 at which no two
     * collide -- as a small face's are (printSub), so a chapter on a short hand keeps 12, 3, 6, 9
     * rather than a smudge. */
    const held = K < 1 ? [] : null;
    const txt = (s, a, r, h) => { if (held) held.push({ s, a, r, h, font: ctx.font, alpha: ctx.globalAlpha }); else put(s, a, r, h); };
    const setHeld = () => {
      const rings = [];
      held.forEach((w) => { let g = rings.find((q) => Math.abs(q.r - w.r) < 0.5 && q.font === w.font); if (!g) rings.push(g = { r: w.r, font: w.font, items: [] }); g.items.push(w); });
      rings.forEach((g) => {
        const pos = g.items.map((w) => {
          ctx.font = w.font; const f = hF(w.h), fpx = parseFloat((f.match(/([\d.]+)px/) || [])[1]) || LEGIBLE_PX, sl = slOf(fpx, w.h == null ? ns : hS(w.h));
          ctx.font = f; return { w, x: Math.cos(w.a) * w.r, y: Math.sin(w.a) * w.r, hw: (Math.max(ctx.measureText(w.s).width / 2, fpx * 0.36) + 1) * sl };
        });
        const fits = (c) => c.every((p, i) => c.every((o, j) => j <= i || Math.hypot(p.x - o.x, p.y - o.y) >= p.hw + o.hw));
        let pick = [];
        for (const k of [1, 2, 3, 4, 6, 12]) { const c = pos.filter((_, j) => j % k === 0); if (fits(c)) { pick = c; break; } if (c.length > 2 && fits(c.slice(0, -1))) { pick = c.slice(0, -1); break; } }
        pick.forEach((p) => { ctx.font = p.w.font; ctx.globalAlpha = p.w.alpha; put(p.w.s, p.w.a, p.w.r, p.w.h); });
      });
    };
    const dot = (r, rr, h) => { const q = P(C, C, r, A(h, N)); if (blocked(q[0], q[1], holes, 2)) return; ctx.beginPath(); ctx.arc(q[0], q[1], rr, 0, TAU); ctx.fill(); };
    const P_ = D.print;
    if (P_ === 'roman') {
      ctx.lineWidth = 0.8; ring(203); ring(215);
      for (let i = 0; i < M; i++) { const big = i % KM === 0; tick(A(i, M), big ? 201 : 205, 215, big ? 2.4 : 0.9); }
      ctx.globalAlpha = 0.92; ctx.font = '700 31px ' + SERIF;
      for (let h = 0; h < N; h++) if (show(h)) txt(romF(h), A(h, N), 181, h);
    } else if (P_ === 'arabic') {
      ctx.lineWidth = 0.7; ring(208); ring(216);
      for (let i = 0; i < M; i++) tick(A(i, M), 208, 216, i % KM ? 0.7 : 1.8);
      for (let i = 0; i < N; i++) dot(212, 2.1, i);
      ctx.globalAlpha = 0.92; ctx.font = 'italic 600 30px ' + SERIF;
      for (let h = 0; h < N; h++) if (show(h)) txt(labF(h), A(h, N), 190, h);
    } else if (P_ === 'regulator') {
      ctx.lineWidth = 0.8; ring(204); ring(216);
      for (let i = 0; i < M; i++) { const big = i % KM === 0; tick(A(i, M), big ? 199 : 204, 216, big ? 2 : 0.8); }
      ctx.globalAlpha = 0.92; ctx.font = '600 19px ' + SERIF;
      for (let h = 0; h < N; h++) if (show(h)) txt(D.__lab ? labF(h) : String(h * 5 || 60), A(h, N), 188, h);
    } else if (P_ === 'baton') {
      ctx.lineWidth = 0.7; ring(210); ring(218);
      for (let i = 0; i < M; i++) tick(A(i, M), 210, 218, i % KM ? 0.7 : 1.6);
    } else if (P_ === 'minimal') {
      for (let i = 0; i < M; i++) tick(A(i, M), 211, 217, i % KM ? 0.6 : 1.2);
      ctx.globalAlpha = 0.95;
      for (let h = 0; h < N; h++) tickN(A(h, N), show(h) ? 208 - 26 * hS(h) : 200, 208, show(h) ? (isQ(h) ? 4.2 : 2.6) * Math.sqrt(hS(h)) : 2, hC(h, NI));
    } else if (P_ === 'sans') {
      for (let i = 0; i < M; i++) tick(A(i, M), 210, 217, i % KM ? 0.6 : 1.6);
      ctx.globalAlpha = 0.95;
      for (let h = 0; h < N; h++) {
        if (!show(h)) { dot(195, 2.8, h); continue; }
        ctx.font = '600 ' + (isQ(h) ? 40 : 26) + 'px ' + SANS; txt(labF(h), A(h, N), isQ(h) ? 182 : 188, h);
      }
    } else if (P_ === 'sector') {
      ctx.lineWidth = 0.9; ring(217); ring(205); ring(172); ring(150);
      for (let i = 0; i < M; i++) tick(A(i, M), i % KM ? 209 : 205, 217, i % KM ? 0.8 : 2.2);
      ctx.lineWidth = 0.7;
      [0, 1, 2, 3].forEach((q) => { const a = A(q, 4); for (let d = 6; d < 150; d += 6) { const p1 = P(C, C, d - 6, a), p2 = P(C, C, d, a); if (blocked(p2[0], p2[1], holes, 1) || blocked(p1[0], p1[1], holes, 1)) continue; ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke(); } });
      ctx.globalAlpha = 0.95; ctx.font = '500 19px ' + SANS;
      for (let h = 0; h < N; h++) if (show(h)) txt(labF(h), A(h, N), 161, h);
      ctx.font = '500 11px ' + SANS;
      if (N === 12 && !D.__lab) for (let i = 1; i <= 12; i++) txt(String(i * 5), A(i, 12), 191);   // an hour sector's minute ring
    } else if (P_ === 'diver') {
      ctx.lineWidth = 0.8;
      for (let i = 0; i < M; i++) tick(A(i, M), 209, 218, i % KM ? 0.9 : 2.4);
      for (let h = 0; h < N; h++) {
        if (!show(h)) continue;
        const hs = hS(h), a = A(h, N), q = P(C, C, 204 - 16 * hs, a); if (blocked(q[0], q[1], holes, 4 * hs)) continue;
        X.save(); X.translate(q[0], q[1]); X.rotate(a + Math.PI / 2); X.scale(hs, hs); X.globalAlpha = 1; X.beginPath();
        if (h === 0) { X.moveTo(-13, -12); X.lineTo(13, -12); X.lineTo(0, 12); X.closePath(); }
        else if (isQ(h)) X.rect(-5.5, -16, 11, 32);
        else { X.moveTo(9, 0); X.arc(0, 0, 9, 0, TAU); }
        if (!NX) { X.shadowColor = 'rgba(0,0,0,.6)'; const sk = devS(X); X.shadowBlur = 2 * sk; X.shadowOffsetY = 1.2 * sk; }
        X.fillStyle = hC(h, okc(D.numColor) ? D.numColor : '#efe8d2'); X.fill(); X.shadowColor = 'transparent';
        if (!NX) { X.lineWidth = 1.4 / hs; X.strokeStyle = 'rgba(190,190,190,.9)'; X.stroke(); }
        X.restore();
      }
    } else if (P_ === 'framed') {
      // a bracket track: each five minutes a frame holding its four minutes, the hour a bar in
      // the gap between two frames; inside it lume plots framed in the rim colour -- a pair of
      // bars at 12, a bar at 3, 6 and 9, a disc at the other hours
      const fr = (a0, a1) => { const m = P(C, C, 213, (a0 + a1) / 2); if (blocked(m[0], m[1], holes, 2)) return; ctx.beginPath(); ctx.arc(C, C, 213, a0, a1); ctx.stroke(); tick(a0, 205, 213, 1.9); tick(a1, 205, 213, 1.9); };
      for (let h = 0; h < N; h++) {
        ctx.lineWidth = 1.9; fr(A(h * KM + (KM === 5 ? 0.85 : 0.17 * KM), M), A(h * KM + (KM === 5 ? 4.15 : 0.83 * KM), M));
        for (let m = 1; m < KM; m++) tick(A(h * KM + m, M), 208.5, 213, 1.1);
        tick(A(h * KM, M), 204, 217, 2.8);
      }
      const rim = okc(D.plotRim) ? D.plotRim : 'rgba(190,190,190,.9)';
      for (let h = 0; h < N; h++) {
        if (!show(h)) continue;
        const hs = hS(h), a = A(h, N), q = P(C, C, 192 - 20 * hs, a); if (blocked(q[0], q[1], holes, 4 * hs)) continue;
        X.save(); X.translate(q[0], q[1]); X.rotate(a + Math.PI / 2); X.scale(hs, hs); X.globalAlpha = 1; X.beginPath();
        if (h === 0) { X.rect(-12, -17, 9.5, 34); X.rect(2.5, -17, 9.5, 34); }
        else if (isQ(h)) X.rect(-6.5, -17, 13, 34);
        else { X.moveTo(13.5, 0); X.arc(0, 0, 13.5, 0, TAU); }
        if (!NX) { X.shadowColor = 'rgba(0,0,0,.6)'; const sk = devS(X); X.shadowBlur = 2 * sk; X.shadowOffsetY = 1.2 * sk; }
        X.fillStyle = hC(h, okc(D.numColor) ? D.numColor : '#e4eaec'); X.fill(); X.shadowColor = 'transparent';
        if (!NX) { X.lineWidth = 3.2 / hs; X.lineJoin = 'round'; X.strokeStyle = rim; X.stroke(); }
        X.restore();
      }
    } else if (P_ === 'noir') {
      // fine minute ticks at the rim, a lume square at each hour in their place (a wider one at
      // 12); the framed batons are applied (applied())
      ctx.lineWidth = 0.8;
      for (let i = 0; i < M; i++) if (i % KM) tick(A(i, M), 207, 215, 0.8);
      for (let h = 0; h < N; h++) {
        const hs = hS(h), a = A(h, N), q = P(C, C, 211, a); if (blocked(q[0], q[1], holes, 4 * hs)) continue;
        X.save(); X.translate(q[0], q[1]); X.rotate(a + Math.PI / 2); X.scale(hs, hs); X.globalAlpha = 1; X.beginPath();
        if (h === 0) X.rect(-7.5, -4.5, 15, 9); else X.rect(-4.5, -4.5, 9, 9);
        if (!NX) { X.shadowColor = 'rgba(0,0,0,.6)'; const sk = devS(X); X.shadowBlur = 1.5 * sk; X.shadowOffsetY = sk; }
        X.fillStyle = hC(h, okc(D.numColor) ? D.numColor : '#1fbf4a'); X.fill(); X.restore();
      }
    } else if (P_ === 'station') {
      for (let i = 0; i < M; i++) {
        const hr = i % KM === 0, h = i / KM, big = hr && show(h), hs = big ? hS(h) : 1;
        if (big) tickN(A(i, M), DR * (1 - 0.234 * hs), DR * 0.998, DR * 0.055 * Math.sqrt(hs), hC(h, NI));
        else tickN(A(i, M), DR * 0.868, DR * 0.986, DR * 0.0265, NI);
      }
    } else if (P_ === 'pilot') {
      for (let i = 0; i < M; i++) if (i % KM) tickN(A(i, M), 197, 214, 3, NI);
      const six = HALF > 0 && show(HALF);
      for (let h = 0; h < N; h++) if (!(h === HALF && six)) tickN(A(h, N), 180, 214, 8.5 * Math.sqrt(hS(h)), hC(h, NI));
      if (six) tickN(A(HALF, N), 140, 190, 8.5 * Math.sqrt(hS(HALF)), hC(HALF, NI));
      ctx.globalAlpha = 0.97; ctx.font = '600 44px ' + SANS;
      for (let h = 1; h < N; h++) if (h !== HALF && show(h)) txt(D.__lab ? labF(h) : String(h), A(h, N), 150, h);
      if (show(0)) {
        const hs = hS(0), a = A(0, N), q = P(C, C, 141.5, a);
        if (!blocked(q[0], q[1], holes, 12 * hs)) {
          X.save(); X.translate(q[0], q[1]); X.rotate(a + Math.PI / 2); X.scale(hs, hs); X.globalAlpha = NX ? 1 : 0.97; X.fillStyle = hC(0, NI);
          if (!NX) { X.shadowColor = 'rgba(0,0,0,.4)'; const sk = devS(X); X.shadowBlur = 1.3 * sk; X.shadowOffsetY = sk; }
          X.beginPath(); X.moveTo(0, -25.5); X.lineTo(28, 25.5); X.lineTo(-28, 25.5); X.closePath(); X.fill();
          [-1, 1].forEach((sd) => { X.beginPath(); X.arc(sd * 27, -10.5, 6.6, 0, TAU); X.fill(); });
          X.restore();
        }
      }
    } else if (P_ === 'railway') {
      ctx.lineWidth = 0.8; ring(207); ring(217);
      for (let i = 0; i < M; i++) tick(A(i, M), i % KM ? 207 : 203, 217, i % KM ? 0.7 : 2.2);
      ctx.globalAlpha = 0.95; ctx.font = '500 21px ' + SANS;
      for (let h = 0; h < N; h++) if (show(h)) txt(labF(h), A(h, N), 188, h);
    }
    if (held) setHeld();
    ctx.restore();
  }
  function applied(ctx, D, pal, holes) {
    if (D.print === 'noir') return appliedNoir(ctx, D, pal, holes);
    if (D.print !== 'baton') return;
    const N = D.__N || 12, Q = N % 4 === 0 ? N / 4 : 0, isQ = (h) => !!Q && h % Q === 0;
    const show = D.__show && (!D.numerals || D.numerals === 'all') ? D.__show : D.numerals === 'quarters' ? isQ : DENSITY[D.numerals] || DENSITY.all, ns = Math.max(0.3, +D.numScale || 1);
    for (let h = 0; h < N; h++) {
      const a = (h / N) * TAU - Math.PI / 2, m = P(C, C, 192, a);
      if (!show(h) || blocked(m[0], m[1], holes, 2)) continue;
      (h === 0 ? [-4.5, 4.5] : [0]).forEach((o) => {
        const hs = ns * (h === 0 ? +D.n12Scale || 1 : isQ(h) ? +D.nQScale || 1 : 1), w = (isQ(h) ? 6 : 4.5) * Math.sqrt(hs), r0 = 204 - (isQ(h) ? 28 : 20) * hs;
        ctx.save(); ctx.translate(C, C); ctx.rotate(a); ctx.translate(0, o);
        ctx.save(); ctx.shadowColor = 'rgba(0,0,0,.65)'; const sk = devS(ctx); ctx.shadowBlur = 3 * sk; [ctx.shadowOffsetX, ctx.shadowOffsetY] = away(2.1 * sk);
        ctx.fillStyle = pal.lo; ctx.fillRect(r0, -w / 2, 204 - r0, w); ctx.restore();
        const g = ctx.createLinearGradient(0, -w / 2, 0, w / 2);
        g.addColorStop(0, pal.hi); g.addColorStop(0.48, pal.mid); g.addColorStop(0.52, pal.lo); g.addColorStop(1, pal.mid);
        ctx.fillStyle = g; ctx.fillRect(r0, -w / 2, 204 - r0, w);
        ctx.restore();
      });
    }
  }
  /* Noir's batons: a long polished frame with a black lacquer inlay at every hour but 12, which
   * it leaves to a logo; a shown hour's size scales its baton as the baton print's does */
  function appliedNoir(ctx, D, pal, holes) {
    const N = D.__N || 12, Q = N % 4 === 0 ? N / 4 : 0, isQ = (h) => !!Q && h % Q === 0;
    const show = D.__show && (!D.numerals || D.numerals === 'all') ? D.__show : D.numerals === 'quarters' ? isQ : DENSITY[D.numerals] || DENSITY.all, ns = Math.max(0.3, +D.numScale || 1);
    for (let h = 1; h < N; h++) {
      const a = (h / N) * TAU - Math.PI / 2, m = P(C, C, 174, a);
      if (!show(h) || blocked(m[0], m[1], holes, 2)) continue;
      const hs = ns * (isQ(h) ? +D.nQScale || 1 : 1), w = 15 * Math.sqrt(hs), r1 = 198, r0 = r1 - 46 * hs, b = Math.max(2, w * 0.17);
      ctx.save(); ctx.translate(C, C); ctx.rotate(a);
      ctx.save(); ctx.shadowColor = 'rgba(0,0,0,.65)'; const sk = devS(ctx); ctx.shadowBlur = 3 * sk; [ctx.shadowOffsetX, ctx.shadowOffsetY] = away(2.1 * sk);
      ctx.fillStyle = pal.lo; ctx.fillRect(r0, -w / 2, r1 - r0, w); ctx.restore();
      let g = ctx.createLinearGradient(0, -w / 2, 0, w / 2);
      g.addColorStop(0, pal.hi); g.addColorStop(0.48, pal.mid); g.addColorStop(0.52, pal.lo); g.addColorStop(1, pal.mid);
      ctx.fillStyle = g; ctx.fillRect(r0, -w / 2, r1 - r0, w);
      g = ctx.createLinearGradient(0, -w / 2 + b, 0, w / 2 - b);
      g.addColorStop(0, '#3a3e44'); g.addColorStop(0.35, '#0d0e10'); g.addColorStop(1, '#16181b');
      ctx.fillStyle = g; ctx.fillRect(r0 + b, -w / 2 + b, r1 - r0 - b * 2, w - b * 2);
      ctx.restore();
    }
  }
  function printSub(ctx, s, en, holes, dialFont) {
    // a round face is proportioned as one up to the largest sub-dial (110 px): past that its band
    // and figures keep that size and only the ring grows, so a long hand's scale is not a poster.
    // An arc or a track scales on (Speedster's speedometer is 190 px).
    const t = s.t || {}, { x, y, r } = s, k = (s.form === 'fan' || s.form === 'slider' ? r : Math.min(r, 110)) / 46, bi = s.open || 0, sz = +t.size || 1, ccw = t.dir === 'ccw', radial = t.orient === 'radial';
    setFace(t.font && t.font !== 'dial' ? t.font : dialFont);
    const wt = t.weight === 'regular' ? '500 ' : t.weight === 'italic' ? 'italic 600 ' : '700 ';
    // legibility: no label is set below LEGIBLE_PX; how far a label grew is remembered, so it
    // can stand that much further in from the ticks it was placed against
    let asked = 0;
    const font = (px) => { asked = Math.round(px * sz); return wt + Math.max(LEGIBLE_PX, asked) + 'px ' + SERIF; };
    ctx.save(); inkCtx(ctx, en);
    if (t.color && t.color !== 'auto') { ctx.fillStyle = t.color; ctx.strokeStyle = t.color; }
    const A = (i, n) => (ccw ? -1 : 1) * (i / n) * TAU - Math.PI / 2 + (s.rot || 0);
    const ring = (rr, lw) => { ctx.lineWidth = lw; ctx.beginPath(); ctx.arc(x, y, rr, 0, TAU); ctx.stroke(); };
    const tick = (a, r0, r1, lw) => { const m = P(x, y, (r0 + r1) / 2, a); if (blocked(m[0], m[1], holes, 1.5)) return; const p1 = P(x, y, r0, a), p2 = P(x, y, r1, a); ctx.lineWidth = lw; ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke(); };
    const put = (str, a, rr) => {
      const q = P(x, y, rr, a); if (blocked(q[0], q[1], holes, 3)) return;
      if (radial) { ctx.save(); ctx.translate(q[0], q[1]); ctx.rotate(a + Math.PI / 2); ctx.fillText(str, 0, 0.5); ctx.restore(); } else ctx.fillText(str, q[0], q[1] + 0.5);
    };
    /* The labels are held and set together (labels()), each ring of them thinned to every
     * k-th -- the smallest k of 1, 2, 3, 4, 6, 12 at which no two collide -- so a face too
     * small for twelve legible hours prints 12, 3, 6, 9, and one too small for any prints
     * its ticks alone. */
    const want = [];
    // (an open face has no room inward of its band: its labels keep their radius and only thin)
    const txt = (str, a, rr) => { want.push({ str, a, rr, f: ctx.font, grow: bi ? 0 : Math.max(0, LEGIBLE_PX - asked) }); };
    const labels = () => {
      const rings = [];
      want.forEach((w) => { let g = rings.find((q) => q.f === w.f && Math.abs(q.rr - w.rr) < 0.5); if (!g) rings.push(g = { f: w.f, rr: w.rr, items: [] }); g.items.push(w); });
      rings.forEach((g) => {
        ctx.font = g.f;
        const fpx = parseFloat((g.f.match(/([\d.]+)px/) || [])[1]) || LEGIBLE_PX;
        const pos = g.items.map((w) => { const rr = w.rr - w.grow * 0.55, q = P(x, y, rr, w.a); return { w, rr, q, h: Math.max(ctx.measureText(w.str).width / 2, fpx * 0.36) + 1 }; })
          .filter((p) => p.rr > fpx * 0.6);
        const fits = (c) => c.every((p, i) => c.every((o, j) => j <= i || Math.hypot(p.q[0] - o.q[0], p.q[1] - o.q[1]) >= p.h + o.h));
        const thin = (ps) => {
          for (const k of [1, 2, 3, 4, 6, 12]) {
            const c = ps.filter((_, j) => j % k === 0);
            if (fits(c)) return c;
            // a count k does not divide meets its first label again at the wrap: drop the last
            if (c.length > 2 && fits(c.slice(0, -1))) return c.slice(0, -1);
          }
          return [];
        };
        let pick = thin(pos);
        // names too wide to keep half of them: their initials instead (S M T W T F S), if that keeps more
        if (pick.length * 2 < pos.length && pos.some((p) => /^[A-Z]{3,}$/.test(p.w.str))) {
          const ini = pos.map((p) => Object.assign({}, p, { w: Object.assign({}, p.w, { str: p.w.str[0] }), h: Math.max(ctx.measureText(p.w.str[0]).width / 2, fpx * 0.36) + 1 }));
          const alt = thin(ini); if (alt.length > pick.length) pick = alt;
        }
        pick.forEach((p) => put(p.w.str, p.w.a, p.rr));
      });
      want.length = 0;
    };
    const ro = bi ? r - 3 : r - 4 * k, st = t.style || 'classic';
    if (s.form === 'fan' || s.form === 'slider') { printTrack(ctx, s, st, { tick, txt, font, k, holes, ccw }); labels(); ctx.restore(); setFace(dialFont); return; }
    if (st !== 'classic') { subDisplay(ctx, s, st, { A, ring, tick, txt, font, ro, k, bi, x, y, holes }); labels(); ctx.restore(); setFace(dialFont); return; }
    ring(ro, 0.7);
    if (s.scale === 'seconds') {
      const ri = bi ? ro - 5 : ro - 7.5 * k; ring(ri, 0.5);
      for (let i = 0; i < 60; i++) { const big = i % 5 === 0; tick(A(i, 60), big ? ri : (ri + ro) / 2, ro, big ? 2 : 0.8); }
      ctx.font = font(bi ? Math.min(12 * k, (ri - bi) * 0.8) : 12 * k);
      [60, 10, 20, 30, 40, 50].forEach((n, i) => txt(String(n), A(i, 6), bi ? (bi + ri) / 2 : r - 20 * k));
    } else if (s.scale === 'date') {
      const ri = ro - 5 * k; ring(ri, 0.5);
      for (let i = 0; i < 31; i++) tick(A(i, 31), ri, ro, (i + 1) % 5 === 0 || i === 30 ? 1.6 : 0.6);
      ctx.font = font(10 * k);
      [5, 10, 15, 20, 25, 31].forEach((n) => txt(String(n), A(n - 1, 31), r - 15 * k));
    } else if (s.scale === 'day') {
      for (let i = 0; i < 7; i++) tick(A(i, 7), ro - 3 * k, ro, 1.4);
      ctx.font = font(8.6 * k);
      DAYS.forEach((d, i) => txt(d, A(i, 7), r - 14 * k));
    } else if (s.scale === 'month') {
      for (let i = 0; i < 12; i++) tick(A(i, 12), ro - 3 * k, ro, 1.2);
      ctx.font = font(7.4 * k);
      MONTHS.forEach((m, i) => txt(m, A(i, 12), r - 13 * k));
    } else if (s.scale === 'hours') {
      const ri = ro - 5 * k; ring(ri, 0.5);
      for (let i = 0; i < 48; i++) tick(A(i, 48), i % 4 ? (ri + ro) / 2 : ri, ro, i % 4 ? 0.7 : 1.8);
      ctx.font = font(11 * k);
      for (let i = 0; i < 12; i++) txt(String(i || 12), A(i, 12), r - 16 * k);
    } else if (s.scale === 'hours24') {
      const ri = ro - 5 * k; ring(ri, 0.5);
      for (let i = 0; i < 48; i++) tick(A(i, 48), i % 6 ? (ri + ro) / 2 : ri, ro, i % 6 ? 0.7 : 1.8);
      ctx.font = font(10 * k);
      for (let i = 0; i < 8; i++) txt(String(i * 3 || 24), A(i, 8), r - 16 * k);
    }
    labels();
    ctx.restore();
    setFace(dialFont);
  }

  function subDisplay(ctx, s, st, o) {
    const { A, ring, tick, txt, font, ro, k, bi, x, y, holes } = o, r = s.r;
    const SC = {
      seconds: { n: 60, maj: (i) => i % 5 === 0, lab: [60, 10, 20, 30, 40, 50].map((v, i) => [String(v), i * 10]), fs: 12, lr: 20, w: 7.5, tw: 2 },
      date: { n: 31, maj: (i) => (i + 1) % 5 === 0 || i === 30, lab: [5, 10, 15, 20, 25, 31].map((v) => [String(v), v - 1]), fs: 10, lr: 15, w: 5, tw: 1.6 },
      day: { n: 7, maj: () => true, lab: DAYS.map((d, i) => [d, i]), fs: 8.6, lr: 14, w: 3, tw: 1.4 },
      month: { n: 12, maj: () => true, lab: MONTHS.map((m, i) => [m, i]), fs: 7.4, lr: 13, w: 3, tw: 1.2 },
      hours: { n: 48, maj: (i) => i % 4 === 0, lab: Array.from({ length: 12 }, (_, i) => [String(i || 12), i * 4]), fs: 11, lr: 16, w: 5, tw: 1.8 },
      hours24: { n: 24, maj: (i) => i % 3 === 0, lab: Array.from({ length: 8 }, (_, i) => [String(i * 3 || 24), i * 3]), fs: 10, lr: 16, w: 5, tw: 1.8 },
    }[s.scale];
    if (!SC) return;
    const ri = bi ? ro - 5 : ro - SC.w * k, many = SC.n > 12;
    let lr = bi ? (bi + ri) / 2 : r - SC.lr * k, fs = bi ? Math.min(SC.fs * k, (ri - bi) * 0.8) : SC.fs * k;
    const dot = (a, rr, rad) => { const q = P(x, y, rr, a); if (blocked(q[0], q[1], holes, 1.5)) return; ctx.beginPath(); ctx.arc(q[0], q[1], rad, 0, TAU); ctx.fill(); };
    if (st === 'bold' || st === 'numerals') { fs *= 1.4; if (!bi) lr -= SC.fs * k * 0.3; }
    if (st === 'railway') {
      const rt = ro - 3.5 * k; ring(ro, 0.7); ring(rt, 0.6);
      for (let i = 0; i < SC.n; i++) { const m = SC.maj(i); tick(A(i, SC.n), m ? rt - 2.5 * k : rt, ro, m ? SC.tw : 0.6); }
      if (!bi) lr = Math.min(lr, rt - 2.5 * k - fs * 0.8);
    } else if (st === 'dots') {
      for (let i = 0; i < SC.n; i++) { const m = SC.maj(i); if (m) dot(A(i, SC.n), ro - 2.2 * k, 1.5 * k); else if (many) dot(A(i, SC.n), ro - 2.2 * k, 0.55 * k); }
    } else if (st === 'minimal') {
      for (let i = 0; i < SC.n; i++) { const m = SC.maj(i); tick(A(i, SC.n), m ? ro - 7 * k : ro - 2.5 * k, ro, m ? SC.tw * 1.2 : 0.6); }
    } else if (st === 'bold') {
      for (let i = 0; i < SC.n; i++) if (SC.maj(i)) tick(A(i, SC.n), ro - 4 * k, ro, SC.tw * 1.7);
    } else if (st === 'sector') {
      ring(ro, 0.7); if (many) ring(ri, 0.5);
      for (let i = 0; i < SC.n; i++) { const m = SC.maj(i); tick(A(i, SC.n), many ? (m ? ri : (ri + ro) / 2) : ro - 3 * k, ro, m ? SC.tw * 0.8 : 0.6); }
      const rin = lr - fs * 0.8;
      if (rin > (bi || 6)) {
        ring(rin, 0.6);
        for (let q = 0; q < 4; q++) { const a = A(q, 4); for (let d = bi || 0; d < rin - 0.5; d += 4) tick(a, d, Math.min(rin, d + 4), 0.6); }
      }
    }
    if (st !== 'minimal') { ctx.font = font(fs); SC.lab.forEach(([str, i]) => txt(str, A(i, SC.n), lr)); }
  }
  /* D43 P5d.2: the scale of a fan or a slider face. The same tables the round faces print
   * from (TRACK), laid along the fan's arc or the slider's slot instead of a full turn.
   * Index i of n sits at fraction i/n of the sweep, exactly where the hand's pose puts that
   * value (motionPose's q = u / vmax), and a measure that reaches its top (seconds,
   * minutes, hours) prints its last figure at the far end. The display styles keep their
   * character: railway and classic draw the track line, dots draws dots for marks, minimal
   * draws no figures but the majors' marks, bold doubles the figures. */
  const TRACK = {
    seconds: { n: 60, top: true, maj: (i) => i % 5 === 0, lab: (i) => (i % 10 === 0 ? String(i) : null) },
    hours: { n: 12, top: true, maj: () => true, lab: (i) => String(i || 12) },
    hours24: { n: 24, top: true, maj: (i) => i % 3 === 0, lab: (i) => (i % 6 === 0 ? String(i || 24) : null) },
    date: { n: 31, top: false, maj: (i) => (i + 1) % 5 === 0 || i === 0 || i === 30, lab: (i) => ((i + 1) % 5 === 0 || i === 0 ? String(i + 1) : null) },
    day: { n: 7, top: false, maj: () => true, lab: (i) => DAYS[(i + 1) % 7] },   // Monday first (dayArc)
    month: { n: 12, top: false, maj: () => true, lab: (i) => MONTHS[i] },
  };
  function printTrack(ctx, s, st, o) {
    const T = TRACK[s.scale]; if (!T) return;
    const { tick, txt, font, k } = o, last = T.top ? T.n : T.n - 1, big = st === 'bold' || st === 'numerals';
    // Dots prints its figures along a track as it does round a face (owner, 2026-11-06); only Fine ticks has none
    const marks = st !== 'numerals', figs = st !== 'minimal', line = st === 'classic' || st === 'railway' || st === 'sector';
    if (s.form === 'fan') {
      const { x, y } = s, ro = s.r - 4 * k, a0 = rad(s.fan.start) - Math.PI / 2 + (s.rot || 0), sp = rad(s.fan.span);
      // figures stand inside the ticks, and shrink to the arc a crowded short fan gives each one
      const at = (i) => a0 + (sp * i) / T.n, fs0 = (T.n > 12 ? 10 : 8.6) * k * (big ? 1.35 : 1);
      if (line) { ctx.lineWidth = 0.8; ctx.beginPath(); ctx.arc(x, y, ro, at(0), at(last), sp < 0); ctx.stroke(); if (st === 'railway') { ctx.beginPath(); ctx.arc(x, y, ro - 3.5 * k, at(0), at(last), sp < 0); ctx.stroke(); } }
      for (let i = 0; i <= last; i++) {
        const m = T.maj(i), a = at(i);
        if (marks && st === 'dots') { const q = P(x, y, ro - 2.2 * k, a); ctx.beginPath(); ctx.arc(q[0], q[1], (m ? 1.5 : 0.55) * k, 0, TAU); ctx.fill(); }
        else if (marks && (m || T.n > 12)) tick(a, m ? ro - 6 * k : ro - 3 * k, ro, m ? 1.6 : 0.6);
      }
      if (figs) {
        const nl = Array.from({ length: last + 1 }, (_, i) => T.lab(i % T.n === 0 && i ? 0 : i)).filter(Boolean).length || 1;
        const wide = s.scale === 'day' || s.scale === 'month' ? 1.9 : 1.2, r0 = ro - 6.5 * k;
        const fs = Math.max(4.5, Math.min(fs0, (Math.abs(sp) * (r0 - fs0)) / (nl * wide))), rl = r0 - fs * 0.75;
        ctx.font = font(fs);
        for (let i = 0; i <= last; i++) { const l = T.lab(i % T.n === 0 && i ? 0 : i) || null; if (l && (i < T.n || T.top)) txt(i === T.n && T.n === 60 ? '60' : l, at(i), rl); }
      }
      return;
    }
    // a slider: ticks just under the slot, figures under the ticks, along the track
    const sl = s.slide, L = sl.len, ux = sl.ux, uy = sl.uy, nx = sl.nx, ny = sl.ny, dirS = o.ccw ? -1 : 1;
    const pt = (i, d) => { const u = (sl.u0 || 0) + (dirS * ((i / T.n) - 0.5)) * L; return [sl.sx + ux * u + nx * d, sl.sy + uy * u + ny * d]; };
    const t0 = sl.sw / 2 + 2 * k;
    for (let i = 0; i <= last; i++) {
      const m = T.maj(i);
      if (!marks || (!m && T.n <= 12)) continue;
      const a = pt(i, t0), b = pt(i, t0 + (m ? 6 : 3) * k);
      if (st === 'dots') { ctx.beginPath(); ctx.arc(a[0], a[1], (m ? 1.4 : 0.5) * k, 0, TAU); ctx.fill(); continue; }
      ctx.lineWidth = m ? 1.5 : 0.6; ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
    }
    if (figs) {
      ctx.font = font((T.n > 12 ? 9 : 8) * k * (big ? 1.3 : 1));
      const prev = ctx.textAlign; ctx.textAlign = 'center';
      for (let i = 0; i <= last; i++) { const l = i === T.n ? (T.n === 60 ? '60' : T.lab(0)) : T.lab(i); if (!l) continue; const q = pt(i, t0 + 13 * k); ctx.save(); ctx.translate(q[0], q[1]); ctx.rotate(sl.ang > Math.PI / 2 && sl.ang < 3 * Math.PI / 2 ? sl.ang + Math.PI : sl.ang); ctx.fillText(l, 0, 0); ctx.restore(); }
      ctx.textAlign = prev;
    }
  }
  /* ---------- a hand's scale (owner, 2026-11-06)
   * Every printed scale is a hand's: the dial and a sub-dial are plain sheets. A scale is a look
   * (style), drawn for the units its hand reads and along the path its hand travels -- a full
   * turn about the hand's arbour from the hand's zero in the hand's direction, a retrograde fan,
   * or a slider's track -- at a radius set from the hand's tip (tip + gap) or outright. Each look
   * is the very code that drew it when it was the dial's or the face's own print, so an hour
   * hand's Roman at 216 is the old Roman chapter, pixel for pixel; only the counts follow the
   * units and the frame follows the hand.
   *   chapter looks -- the old chapter prints, drawn about the hand at radius/216 of their size
   *   face looks    -- the old sub-dial displays, drawn as a face of that radius (k = r/46)
   *   ring          -- the old calendar perimeter ring, its outer ticks at the radius
   * A fan or a slider takes the face look nearest each chapter look (TRACK_OF). */
  const SCALE_STYLES = { none: 'None', roman: 'Roman', breguet: 'Breguet arabic', regulator: 'Regulator', sans: 'Modern sans', railway: 'Railway', sector: 'Sector',
    batons: 'Applied batons', sticks: 'Minimal batons', station: 'Station bars', pilot: 'Pilot · triangle & dots', plots: 'Lume plots', framed: 'Bracket track · framed plots', noir: 'Noir · framed batons, lume squares',
    classic: 'Classic', rail: 'Fine railway', dots: 'Dots', ticks: 'Fine ticks', bold: 'Bold figures', numerals: 'Figures only', quadrant: 'Quadrant', ring: 'Calendar ring' };
  const FIGURES = { all: 'All', even: 'Even', quarters: 'Quarters', twelve: 'The top one', none: 'None \u00b7 marks only' };
  const CHAPTER_OF = { roman: 'roman', breguet: 'arabic', regulator: 'regulator', sans: 'sans', railway: 'railway', sector: 'sector', batons: 'baton', sticks: 'minimal', station: 'station', pilot: 'pilot', plots: 'diver', framed: 'framed', noir: 'noir' };
  const FACE_OF = { classic: 'classic', rail: 'railway', dots: 'dots', ticks: 'minimal', bold: 'bold', numerals: 'numerals', quadrant: 'sector' };
  const TRACK_OF = { roman: 'classic', breguet: 'classic', regulator: 'classic', sans: 'bold', railway: 'railway', sector: 'sector', batons: 'minimal', sticks: 'minimal', station: 'minimal', pilot: 'bold', plots: 'dots', framed: 'dots', noir: 'minimal', ring: 'classic' };
  const scaleFamily = (st) => (st === 'ring' ? 'ring' : CHAPTER_OF[st] ? 'chapter' : FACE_OF[st] ? 'face' : null);
  // the gap a new scale leaves beyond its hand's tip
  const SCALE_GAP = { chapter: 16, face: 10, ring: 8 };
  // the units a hand reads, as the face tables name them
  const UNIT_OF = { second: 'seconds', minute: 'seconds', hour: 'hours', date: 'date', day: 'day', month: 'month', hours24: 'hours24', gmt: 'hours24' };
  // the chapter counts of each unit: figure positions, ticks to a position, labels, which figures print
  const CHAPTER_UNITS = {
    hours: {},
    seconds: { __lab: (h) => String(h * 5 || 60), __rom: (h) => String(h * 5 || 60) },
    date: { __N: 31, __K: 1, __lab: (h) => String(h + 1), __rom: (h) => String(h + 1), __show: (h) => h === 0 || (h + 1) % 5 === 0 },
    day: { __N: 7, __K: 1, __lab: (h) => DAYS[h], __rom: (h) => DAYS[h] },
    month: { __N: 12, __K: 1, __lab: (h) => MONTHS[h], __rom: (h) => MONTHS[h] },
    hours24: { __N: 24, __K: 1, __lab: (h) => String(h || 24), __rom: (h) => String(h || 24), __show: (h) => h % 2 === 0 },
  };
  // the ring of each unit (the three the dial's perimeter offered, and the rest drawn the same way)
  const RING_UNITS = Object.assign({
    seconds: { n: 60, maj: (i) => i % 5 === 0, lab: (i) => (i % 5 === 0 ? String(i || 60) : ''), fs: 9, tw: 2.2, qw: 0.8, tl: 8 },
    hours: { n: 12, maj: () => true, lab: (i) => String(i || 12), fs: 11, tw: 2.6, qw: 2.6, tl: 10 },
    month: { n: 12, maj: () => true, lab: (i) => MONTHS[i], fs: 10, tw: 2.4, qw: 2.4, tl: 9 },
  }, PERIM_SPEC);
  function ringGeom(spec, out, size, between) {
    // ticks occupy the outer part of the band, labels the inner part; legibility: never below LEGIBLE_PX
    const fs = legible(spec.fs * Math.min(2.6, Math.max(0.6, +size || 1))), tl = spec.tl, tick1 = out - tl, lab = tick1 - fs * 0.52 - 3;
    return { spec, out, inr: lab - fs * 0.62 - 3, tl, fs, between: !!between, rot: 0, rotR: 0, tick0: out, tick1, lab };
  }
  const numOk = (v) => v != null && v !== '' && isFinite(+v);
  // the radius a hand's scale stands at: from its tip, or outright
  function scaleRadius(sc, hd) {
    const fam = scaleFamily(sc.style) || 'face';
    if (sc.at === 'fixed' && +sc.radius > 0) return +sc.radius;
    return Math.max(6, (+hd.len || 0) + (numOk(sc.gap) ? +sc.gap : SCALE_GAP[fam]));
  }
  // holes, in the hand's scale frame: about its arbour, from its zero, 1/k of the size, mirrored anticlockwise
  function frameHoles(holes, hx, hy, z, k, mir) {
    if (hx === C && hy === C && !z && k === 1 && !mir) return holes;
    const c = Math.cos(-z), si = Math.sin(-z);
    return holes.map((h) => {
      const dx = h.x - hx, dy = h.y - hy; let x = C + (dx * c - dy * si) / k; const y = C + (dx * si + dy * c) / k;
      let rot = (h.rot || 0) - z; if (mir) { x = 2 * C - x; rot = -rot; }
      return Object.assign({}, h, { x, y, r: (h.r || 0) / k, ry: h.ry == null ? h.ry : h.ry / k, w: h.w / k, h: h.h / k, rot: h.rot == null && !z ? h.rot : rot });
    });
  }
  /* Every scale of the hands on one host (the dial, or a sub-dial's plate), bottom hand first.
   * Returns what lands after the plate's weathering: .applied(ctx) lays the applied batons in the
   * plate's own frame, .finish(ctx) composites a numeral finish's mask at the canvas's identity.
   * A scale that glows (clock-yes 20) has its whole print lifted onto a layer and laid back down
   * twice -- once soft (a coloured shadow, no offset) and faint, once plain -- under a clip to the
   * host's own disc, so the glow lies inside the face it belongs to and no texel outside changes.
   * The numeral finish's mask, the metal of applied batons and a lume finish's own fixed glow keep
   * their light: the glow joins the print, not the hardware. */
  function drawScales(ctx, host, lay, en, holes, pal, lensK) {
    const after = [], fins = [], kk = lensK || 1, RES = Math.max(1, kk), subOf = {}; lay.subs.forEach((q) => { subOf[q.id] = q; });
    (lay.__hands || []).forEach((hd) => {
      const sc = hd.scale, fam = sc && scaleFamily(sc.style); if (!fam) return;
      const hs = subOf[hd.host], on = hd.host === 'dial' || (hs && hs.transparent) ? 'dial' : hd.host;
      if (on !== host) return;
      const m = hd.motion || {}, R = scaleRadius(sc, hd), z = hd.rot || 0, ccw = hd.dir === 'ccw', unit = UNIT_OF[hd.kind] || 'hours';
      const fan = m.path === 'retrograde', slid = isSlide(m);
      const glow = sc.glow && sc.glow.color ? { color: sc.glow.color, blur: sc.glow.blur == null ? 3 : sc.glow.blur, opacity: sc.glow.opacity == null ? 0.8 : sc.glow.opacity } : null;
      // the host's own disc, in the plate's coordinates (a transparent sub-dial is carried by the dial)
      const disc = on === 'dial' || !hs ? { x: C, y: C, r: DR } : { x: hs.x, y: hs.y, r: hs.r };
      // the print of one hand on a layer, then the two passes back on the plate
      const glowLayer = (half, dp) => {
        const bx = { x0: hd.x - half, y0: hd.y - half, w: half * 2, h: half * 2 };
        const lc = cv(bx.w * RES, bx.h * RES), lx = lc.getContext('2d');
        lx.scale(RES, RES); lx.translate(bx.x0, bx.y0);
        dp(lx);
        const out = cv(bx.w * RES, bx.h * RES), ox = out.getContext('2d');
        ox.save();
        ox.beginPath(); ox.arc((disc.x - bx.x0) * RES, (disc.y - bx.y0) * RES, disc.r * RES, 0, TAU); ox.clip();
        ox.globalAlpha = glow.opacity; ox.shadowColor = glow.color; ox.shadowBlur = glow.blur * RES;
        ox.drawImage(lc, 0, 0);
        ox.shadowColor = 'transparent'; ox.shadowBlur = 0; ox.globalAlpha = 1;
        ox.drawImage(lc, 0, 0);
        ox.restore();
        after.push((ux) => { ux.save(); ux.beginPath(); ux.arc(disc.x, disc.y, disc.r, 0, TAU); ux.clip(); ux.drawImage(out, bx.x0, bx.y0, bx.w, bx.h); ux.restore(); });
      };
      if (fam === 'chapter' && !fan && !slid) {
        const D = Object.assign({ print: CHAPTER_OF[sc.style], numerals: sc.figures, numOrient: sc.orient, numColor: sc.color, numScale: sc.size, n12Scale: sc.size12, nQScale: sc.sizeQ,
          n12Font: sc.font12, nQFont: sc.fontQ, n12Color: sc.color12, nQColor: sc.colorQ, numStyle: sc.finish, plotRim: sc.rim }, CHAPTER_UNITS[unit] || {});
        const k = R / 216; D.__k = k;
        const nst = D.print !== 'baton' && D.numStyle && D.numStyle !== 'print' ? D.numStyle : null, NM = nst ? cv(S) : null, nx = NM && NM.getContext('2d');
        const frame = (x2) => { x2.save(); x2.translate(hd.x, hd.y); if (z) x2.rotate(z); if (k !== 1) x2.scale(k, k); x2.translate(-C, -C); };
        if (nx && kk !== 1) { nx.save(); nx.translate(C, C); nx.scale(kk, kk); nx.translate(-C, -C); }
        const dp = (x2) => {
          frame(x2); if (nx) frame(nx);
          const unM = ccw ? mirrorPrint([x2, nx]) : null;
          setFace(sc.font || 'auto');
          printMain(x2, D, en, frameHoles(holes, hd.x, hd.y, z, k, ccw), nx);
          if (unM) unM();
          x2.restore(); if (nx) nx.restore();
        };
        if (glow) glowLayer(k * 233 + 2 * glow.blur + 4, dp); else dp(ctx);
        if (nx && kk !== 1) nx.restore();
        if (D.print === 'baton' || D.print === 'noir') after.push((ux) => { frame(ux); applied(ux, D, pal, frameHoles(holes, hd.x, hd.y, z, k, false)); ux.restore(); });
        if (NM) fins.push((ux) => {
          const okc = (v) => v && v !== 'auto', explicit = [D.numColor, D.n12Color, D.nQColor].some(okc), gx = C + (hd.x - C) * kk, gy = C + (hd.y - C) * kk;
          finishMask(ux, NM, nst, { fill: explicit ? null : nst === 'applied' ? L().grad(ux, gx, gy, DR * 0.9 * k * kk, pal) : nst === 'lume' ? LUME_INK : null, glow: okc(D.numColor) ? D.numColor : LUME_INK });
        });
      } else if (fam === 'ring' && !fan && !slid) {
        const g2 = ringGeom(RING_UNITS[unit] || RING_UNITS.hours, R, sc.size, sc.between);
        const dp = (x2) => {
          x2.save(); x2.translate(hd.x, hd.y); if (z) x2.rotate(z); x2.translate(-C, -C);
          const unP = ccw ? mirrorPrint([x2]) : null;
          drawPerimeter(x2, { perimColor: sc.color, perimFont: sc.font, perimOrient: sc.orient }, en, frameHoles(holes, hd.x, hd.y, z, 1, ccw), g2);
          if (unP) unP();
          x2.restore();
        };
        if (glow) glowLayer(g2.out + g2.fs + 10 + 2 * glow.blur, dp); else dp(ctx);
      } else {
        // a face of radius R about the arbour; an open plate it is centred on keeps its band
        const st = fan || slid ? (FACE_OF[sc.style] || TRACK_OF[sc.style] || 'classic') : FACE_OF[sc.style];
        const centred = hs && !hs.slide && Math.hypot(hs.x - hd.x, hs.y - hd.y) < 0.5;
        const f = { id: hd.id, x: hd.x, y: hd.y, r: R, rot: z, open: centred ? hs.open || 0 : 0, scale: unit, form: fan ? 'fan' : slid ? 'slider' : 'round',
          t: { font: sc.font || 'auto', orient: sc.orient, dir: ccw ? 'ccw' : 'cw', weight: sc.weight, size: sc.size, style: st, color: sc.color } };
        if (fan) f.fan = { start: +m.start || 0, span: m.span != null ? +m.span : 180 };
        if (slid) {
          const [f0, tr] = slideGeom(m), V = slideVec(m), ang = Math.atan2(V[1], V[0]);
          const sw = hs && hs.slide ? hs.slide.sw : Math.max(5, Math.min(Math.max(14, R * 0.5) * 0.8, R * 0.16));
          f.slide = { len: Math.abs(tr), ang: ((ang % TAU) + TAU) % TAU, ux: V[0], uy: V[1], nx: -V[1], ny: V[0], sx: hd.x, sy: hd.y, u0: f0 + tr / 2, sw };
        }
        if (glow) glowLayer((slid ? f.slide.len / 2 + f.slide.sw : R) + 10 + 2 * glow.blur, (x2) => printSub(x2, f, en, holes, 'auto'));
        else printSub(ctx, f, en, holes, 'auto');
      }
    });
    setFace('auto');
    return { applied: (ux) => after.forEach((a) => a(ux)), finish: (ux) => fins.forEach((a) => a(ux)) };
  }
  // ---------- dial & elevated dials
  function surfaceShade(ctx, x, y, r) {
    let g = ctx.createRadialGradient(x, y, r * 0.55, x, y, r);
    g.addColorStop(0, 'rgba(255,250,235,.05)'); g.addColorStop(0.85, 'rgba(60,35,10,0)'); g.addColorStop(1, 'rgba(40,22,6,.45)');
    ctx.fillStyle = g; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
    const lx = Math.cos(LIGHT.outer) * r, ly = Math.sin(LIGHT.outer) * r, k = Math.min(1.6, LIGHT.outerK);
    g = ctx.createLinearGradient(x + lx, y + ly, x - lx, y - ly);
    g.addColorStop(0, 'rgba(255,248,225,' + 0.2 * k + ')'); g.addColorStop(0.5, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(40,22,6,.3)');
    ctx.fillStyle = g; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
  }
  // carbon fibre: woven twill (bundle brightness follows the light) or forged (random flakes)
  function carbon(ctx, x, y, r, kind, seed, T, tint, W) {
    ctx.save(); ctx.fillStyle = '#0b0c0e'; ctx.fillRect(x - r - 2, y - r - 2, 2 * r + 4, 2 * r + 4);
    const La = LIGHT.outer, tk = Math.min(1.8, T), wa = rad(W && W.ang != null ? +W.ang : 0), wsc = Math.max(0.3, W && W.sc != null ? +W.sc : 1);
    if (kind === 'carbon') {
      const c = 8 * wsc, lh = 0.3 + 0.7 * Math.abs(Math.cos(La - wa)), lv = 0.3 + 0.7 * Math.abs(Math.sin(La - wa));
      ctx.save(); ctx.translate(x, y); ctx.rotate(wa); ctx.translate(-x, -y);
      for (let gy = Math.floor((y - r * 1.45) / c) * c; gy < y + r * 1.45; gy += c) for (let gx = Math.floor((x - r * 1.45) / c) * c; gx < x + r * 1.45; gx += c) {
        if (Math.hypot(gx + c / 2 - x, gy + c / 2 - y) > r + c * 1.5) continue;
        const i = Math.round(gx / c), j = Math.round(gy / c), hz = (((i + j) % 4) + 4) % 4 < 2, b = (hz ? lh : lv) * tk;
        const g = hz ? ctx.createLinearGradient(0, gy, 0, gy + c) : ctx.createLinearGradient(gx, 0, gx + c, 0), hi = Math.round(22 + 58 * b);
        g.addColorStop(0, 'rgb(7,7,9)'); g.addColorStop(0.5, 'rgb(' + hi + ',' + hi + ',' + (hi + 4) + ')'); g.addColorStop(1, 'rgb(7,7,9)');
        ctx.fillStyle = g; ctx.fillRect(gx, gy, c + 0.25, c + 0.25);
      }
      ctx.restore();
    } else {
      const R = L().rng(seed * 7 + 11);
      for (let n = 0; n < (2400 * (r / DR) * (r / DR) + 200) / Math.max(0.5, wsc); n++) {
        const a = R() * TAU, d = Math.sqrt(R()) * (r + 6), px = x + Math.cos(a) * d, py = y + Math.sin(a) * d, rot = R() * Math.PI, w = (4 + R() * 16) * wsc, h = (2 + R() * 7) * wsc;
        const lum = Math.pow(Math.abs(Math.cos(rot - La)), 3), v = Math.round(12 + 20 * R() + 72 * lum * tk);
        ctx.save(); ctx.translate(px, py); ctx.rotate(rot); ctx.beginPath();
        for (let q = 0; q < 5; q++) { const aa = (q / 5) * TAU, rr = 0.6 + R() * 0.5, qx = (Math.cos(aa) * w) / 2 * rr, qy = (Math.sin(aa) * h) / 2 * rr; q ? ctx.lineTo(qx, qy) : ctx.moveTo(qx, qy); }
        ctx.closePath(); ctx.fillStyle = 'rgba(' + v + ',' + v + ',' + (v + 3) + ',.88)'; ctx.fill(); ctx.restore();
      }
    }
    if (tint) {
      ctx.globalCompositeOperation = 'color'; ctx.globalAlpha = 0.9; ctx.fillStyle = tint; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
      ctx.globalCompositeOperation = 'soft-light'; ctx.globalAlpha = 0.55; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
      ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
    }
    const g = ctx.createLinearGradient(x - r, y - r, x + r, y + r);
    g.addColorStop(0, 'rgba(255,255,255,.09)'); g.addColorStop(0.5, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.28)');
    ctx.fillStyle = g; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
    ctx.restore();
  }
  /* The wave dial's grooves: rows of one gentle swell across the face, their phase drifting
   * row by row so the field rolls. `pen(lw, alpha, lip)` sets the stroke; each row is drawn
   * as its trough, then (lipA > 0) the lit lip just below it. */
  function waveGrooves(ctx, x, y, r, pen, troughA, lipA) {
    const gap = Math.max(6, r * 0.062), amp = r * 0.05, wl = r * 0.95;
    const row = (y0, dy) => { ctx.beginPath(); for (let px = x - r - 4; px <= x + r + 4; px += 3) { const py = y0 + dy + amp * Math.sin(((px - x) / wl) * TAU + ((y0 - y) / r) * 1.1); px === x - r - 4 ? ctx.moveTo(px, py) : ctx.lineTo(px, py); } ctx.stroke(); };
    ctx.lineCap = 'round';
    for (let y0 = y - r - gap; y0 < y + r + gap; y0 += gap) {
      if (troughA > 0) { pen(Math.max(1.2, gap * 0.3), troughA, 0); row(y0, 0); }
      if (lipA > 0) { pen(Math.max(0.7, gap * 0.1), lipA, 1); row(y0, gap * 0.26); }
    }
  }
  // shared by the main dial and every subdial: base colour, finish texture, then light
  function surface(ctx, s, en, seed, recess) {
    const _ = L(), { x, y, r } = s, T = s.tex == null ? 1 : +s.tex;
    ctx.beginPath(); ctx.arc(x, y, r, 0, TAU);
    if (s.style === 'carbon' || s.style === 'forged') { ctx.save(); ctx.clip(); carbon(ctx, x, y, r, s.style, seed, T, en.tint, s.weave); ctx.restore(); }
    else if (s.style === 'metal') {
      const g0 = ctx.createLinearGradient(x - r, y - r, x + r, y + r);
      g0.addColorStop(0, '#ece9e2'); g0.addColorStop(0.5, '#aeaaa2'); g0.addColorStop(1, '#5f5c56');
      ctx.fillStyle = g0; ctx.fill();
      if (en.tint) { ctx.save(); ctx.clip(); ctx.globalCompositeOperation = 'multiply'; ctx.globalAlpha = 0.75; ctx.fillStyle = en.tint; ctx.fillRect(x - r, y - r, 2 * r, 2 * r); ctx.restore(); }
    } else _.enamelFill(ctx, x, y, r, Object.assign({}, en, { stain: 0 }), seed);
    ctx.save(); ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.clip();
    const lite = (en.dark ? 0.13 : 0.19) * T, dk = (en.dark ? 0.26 : 0.16) * T;
    if (s.style === 'guilloche') {
      const n = Math.round(r * 2.6); ctx.lineWidth = 0.6;
      for (let i = 0; i < n; i++) { const q = P(x, y, r, (i / n) * TAU); ctx.strokeStyle = i % 2 ? 'rgba(255,250,235,' + lite + ')' : 'rgba(0,0,0,' + dk + ')'; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(q[0], q[1]); ctx.stroke(); }
      const cg = ctx.createConicGradient(LIGHT.outer, x, y);
      [[0, 0.24], [0.25, 0], [0.5, 0.24], [0.75, 0], [1, 0.24]].forEach(([p, a]) => cg.addColorStop(p, 'rgba(255,250,235,' + Math.min(0.8, a * T) + ')'));
      ctx.fillStyle = cg; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
      const cd = ctx.createConicGradient(LIGHT.outer, x, y);
      [[0, 0], [0.25, 0.2], [0.5, 0], [0.75, 0.2], [1, 0]].forEach(([p, a]) => cd.addColorStop(p, 'rgba(0,0,0,' + Math.min(0.7, a * T) + ')'));
      ctx.fillStyle = cd; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
    } else if (s.style === 'azure' || s.style === 'metal') {
      ctx.lineWidth = 0.7;
      for (let q = 2, i = 0; q < r; q += s.style === 'metal' ? 1.2 : 1.5, i++) { ctx.strokeStyle = i % 2 ? 'rgba(255,250,235,' + lite + ')' : 'rgba(0,0,0,' + dk * 0.8 + ')'; ctx.beginPath(); ctx.arc(x, y, q, 0, TAU); ctx.stroke(); }
      const cz = ctx.createConicGradient(LIGHT.outer + Math.PI / 2, x, y);
      [[0, 0.2], [0.07, 0], [0.43, 0], [0.5, 0.2], [0.57, 0], [0.93, 0], [1, 0.2]].forEach(([p, a]) => cz.addColorStop(p, 'rgba(255,250,235,' + Math.min(0.7, a * T) + ')'));
      ctx.fillStyle = cz; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
    } else if (s.style === 'matte') {
      const R = _.rng(seed * 7 + 3), n = Math.round(r * r * 0.5);
      for (let i = 0; i < n; i++) { const a = R() * TAU, d = Math.sqrt(R()) * r; ctx.fillStyle = R() < 0.5 ? 'rgba(0,0,0,' + R() * 0.12 * T + ')' : 'rgba(255,255,255,' + R() * 0.1 * T + ')'; ctx.fillRect(x + Math.cos(a) * d, y + Math.sin(a) * d, 1, 1); }
    } else if (s.style === 'wave') {
      // brushed across, then the grooves: a shadowed trough under a lit lip, light from above
      const bs = ctx.createLinearGradient(x - r, y, x + r, y);
      [[0, 0], [0.22, 0.12], [0.4, 0], [0.62, 0.1], [0.8, 0], [1, 0.06]].forEach(([p, a]) => bs.addColorStop(p, 'rgba(255,250,235,' + Math.min(0.5, a * T) + ')'));
      ctx.fillStyle = bs; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
      waveGrooves(ctx, x, y, r, (lw, a, dy) => { ctx.lineWidth = lw; ctx.strokeStyle = (dy ? 'rgba(255,250,235,' : 'rgba(0,0,0,') + Math.min(0.85, a * T) + ')'; }, en.dark ? 0.7 : 0.45, lite * 1.8);
    }
    if (s.style === 'chart') {
      // The Sectional look's chart (§64.16): the same paper the other apps' Sectional wears --
      // a fine blue grid at their 46 px pitch, a dashed magenta line corner to corner, and the
      // magenta band a chart shades in from its edge -- scaled from the 466 px glass to this
      // dial. Flat paper: no shading, no recess.
      const k = r / 233, pitch = 46 * k;
      ctx.lineWidth = Math.max(0.6, k); ctx.strokeStyle = 'rgba(62,90,128,0.28)';
      for (let g = x - r + 40 * k; g < x + r; g += pitch) { ctx.beginPath(); ctx.moveTo(g, y - r); ctx.lineTo(g, y + r); ctx.stroke(); }
      for (let g = y - r + 40 * k; g < y + r; g += pitch) { ctx.beginPath(); ctx.moveTo(x - r, g); ctx.lineTo(x + r, g); ctx.stroke(); }
      ctx.save(); ctx.setLineDash([10 * k, 6 * k]); ctx.lineWidth = 2 * k; ctx.strokeStyle = 'rgba(194,24,122,0.45)';
      ctx.beginPath(); ctx.moveTo(x - 173 * k, y + 167 * k); ctx.lineTo(x + 173 * k, y - 167 * k); ctx.stroke(); ctx.restore();
      const band = ctx.createRadialGradient(x, y, 196 * k, x, y, r);
      band.addColorStop(0, 'rgba(194,24,122,0)'); band.addColorStop(0.55, 'rgba(194,24,122,0.10)'); band.addColorStop(1, 'rgba(194,24,122,0.32)');
      ctx.fillStyle = band; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
      ctx.restore();
      return;
    }
    surfaceShade(ctx, x, y, r);
    if (recess) {
      const g = ctx.createRadialGradient(x, y, r * 0.75, x, y, r);
      g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.25)');
      ctx.fillStyle = g; ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
    }
    ctx.restore();
  }
  // ageing (patina, yellowing, crazing), stains (blotches, pits, chips) and dust (scratches, specks), each 0…1.5
  const wearOf = (D) => ({ age: D.aging == null ? 1 : +D.aging, stain: D.stains == null ? 1 : +D.stains, dust: D.dust == null ? 1 : +D.dust });
  function weather(ctx, x, y, rIn, rOut, seed, en, W, sc) {
    const age = W.age * sc, st = W.stain * sc, du = W.dust * sc;
    if (age + st + du <= 0.001) return;
    const R = L().rng(seed), dark = !!en.dark;
    const GR = dark ? '120,104,78' : '48,28,8', BL = dark ? '140,120,88' : '70,44,16', AR = dark ? '150,132,100' : '50,30,10';
    ctx.save(); ctx.beginPath(); ctx.arc(x, y, rOut, 0, TAU); if (rIn > 0) ctx.arc(x, y, rIn, 0, TAU, true); ctx.clip('evenodd');
    const pt = () => { const a = R() * TAU, d = rIn + Math.sqrt(R()) * (rOut - rIn); return [x + Math.cos(a) * d, y + Math.sin(a) * d, a, d]; };
    if (age > 0) {
      const ga = dark ? 0.35 : 1, g = ctx.createRadialGradient(x, y, rIn, x, y, rOut);
      g.addColorStop(0, 'rgba(' + GR + ',' + 0.55 * age * ga + ')'); g.addColorStop(0.16, 'rgba(' + GR + ',0)');
      g.addColorStop(0.8, 'rgba(' + GR + ',0)'); g.addColorStop(1, 'rgba(' + GR + ',' + 0.6 * age * ga + ')');
      ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
      if (!dark) { ctx.globalCompositeOperation = 'multiply'; ctx.fillStyle = 'rgba(205,165,95,' + Math.min(0.35, 0.09 * age) + ')'; ctx.fillRect(0, 0, S, S); ctx.globalCompositeOperation = 'source-over'; }
      ctx.lineCap = 'round';
      for (let i = 0; i < 70 * age; i++) {
        let [px, py] = pt(), dir = R() * TAU;
        ctx.beginPath(); ctx.moveTo(px, py);
        const n = 3 + ((R() * 9) | 0);
        for (let j = 0; j < n; j++) { dir += (R() - 0.5) * 1.6; px += Math.cos(dir) * (3 + R() * 7); py += Math.sin(dir) * (3 + R() * 7); ctx.lineTo(px, py); }
        ctx.strokeStyle = dark ? 'rgba(190,172,140,' + (0.04 + R() * 0.07) * age + ')' : 'rgba(60,38,14,' + (0.12 + R() * 0.22) * age + ')'; ctx.lineWidth = 0.45; ctx.stroke();
      }
      for (let i = 0; i < 40 * age; i++) {
        const [, , a, d] = pt(), span = 0.05 + R() * 0.35;
        ctx.strokeStyle = 'rgba(' + AR + ',' + (0.06 + R() * 0.12) * age * (dark ? 0.6 : 1) + ')'; ctx.lineWidth = 0.4;
        ctx.beginPath(); ctx.arc(x, y, d, a, a + span); ctx.stroke();
      }
    }
    if (st > 0) {
      for (let i = 0; i < 30 * st; i++) {
        const [px, py] = pt(), sr = 10 + R() * 40;
        ctx.save(); ctx.translate(px, py); ctx.rotate(R() * TAU); ctx.scale(1, 0.35 + R() * 0.65);
        const q = ctx.createRadialGradient(0, 0, 0, 0, 0, sr);
        q.addColorStop(0, 'rgba(' + BL + ',' + (0.06 + R() * 0.12) * st * (dark ? 0.6 : 1) + ')'); q.addColorStop(1, 'rgba(' + BL + ',0)');
        ctx.fillStyle = q; ctx.fillRect(-sr, -sr, sr * 2, sr * 2); ctx.restore();
      }
      for (let i = 0; i < 900 * st; i++) {
        const [px, py] = pt();
        ctx.fillStyle = (dark ? 'rgba(32,29,25,' : 'rgba(232,220,192,') + (0.3 + R() * 0.5) * Math.min(1, st) + ')';
        ctx.fillRect(px, py, 0.6 + R() * 1.4, 0.6 + R() * 1.2);
      }
      for (let i = 0; i < 400 * st; i++) {
        const [px, py] = pt();
        ctx.fillStyle = dark ? 'rgba(170,150,115,' + (0.05 + R() * 0.12) + ')' : 'rgba(60,40,18,' + (0.08 + R() * 0.2) + ')';
        ctx.fillRect(px, py, 0.5 + R() * 1.2, 0.5 + R());
      }
      for (let i = 0; i < 14 * st; i++) {
        const [px, py] = pt(), cr = 0.6 + Math.pow(R(), 2) * 2.6;
        ctx.beginPath();
        for (let j = 0; j < 7; j++) { const a = (j / 7) * TAU, rr = cr * (0.6 + R() * 0.7); j ? ctx.lineTo(px + Math.cos(a) * rr, py + Math.sin(a) * rr) : ctx.moveTo(px + Math.cos(a) * rr, py + Math.sin(a) * rr); }
        ctx.closePath(); ctx.fillStyle = dark ? 'rgba(128,116,96,' + (0.5 + R() * 0.35) + ')' : 'rgba(28,16,5,' + (0.45 + R() * 0.35) + ')'; ctx.fill();
        ctx.strokeStyle = dark ? 'rgba(0,0,0,.5)' : 'rgba(255,250,235,.35)'; ctx.lineWidth = 0.5; ctx.stroke();
      }
    }
    if (du > 0) {
      for (let i = 0; i < 140 * du; i++) {
        const [px, py] = pt(), dir = R() * TAU, len = 3 + Math.pow(R(), 2) * 38, cvv = (R() - 0.5) * 0.6;
        const ex = px + Math.cos(dir) * len, ey = py + Math.sin(dir) * len, mx = (px + ex) / 2 + Math.cos(dir + 1.57) * len * cvv, my = (py + ey) / 2 + Math.sin(dir + 1.57) * len * cvv;
        ctx.lineWidth = 0.35 + R() * 0.45;
        ctx.strokeStyle = dark ? 'rgba(255,240,210,' + (0.06 + R() * 0.12) * du + ')' : 'rgba(40,24,8,' + (0.1 + R() * 0.2) * du + ')';
        ctx.beginPath(); ctx.moveTo(px, py); ctx.quadraticCurveTo(mx, my, ex, ey); ctx.stroke();
        ctx.strokeStyle = dark ? 'rgba(0,0,0,' + (0.2 + R() * 0.3) * du + ')' : 'rgba(255,252,240,' + (0.1 + R() * 0.2) * du + ')';
        ctx.beginPath(); ctx.moveTo(px + 0.5, py + 0.5); ctx.quadraticCurveTo(mx + 0.5, my + 0.5, ex + 0.5, ey + 0.5); ctx.stroke();
      }
      for (let i = 0; i < 1400 * du; i++) {
        const [px, py] = pt();
        ctx.fillStyle = R() < 0.5 ? (dark ? 'rgba(0,0,0,' + R() * 0.35 + ')' : 'rgba(50,30,10,' + R() * 0.25 + ')') : 'rgba(255,250,235,' + R() * (dark ? 0.1 : 0.18) + ')';
        ctx.fillRect(px, py, 0.6 + R() * 0.8, 0.6 + R() * 0.8);
      }
    }
    ctx.restore();
  }
  const surfaceEn = (en, style) => (style === 'metal' ? Object.assign({}, en, { ink: '#1a140c', dark: 0 }) : style === 'carbon' || style === 'forged' ? Object.assign({}, en, { ink: '#f2ede2', dark: 1 }) : en);
  // ---------- flares: logos, icons and doodads printed or applied onto their host
  const FW = { bold: '700', regular: '500', italic: 'italic 600' };
  function flareMask(f, date, words) {
    if (f.icon === 'datetext') return dtPlan(f).mode === 'fixed' ? dtFixedMask(f, date || new Date(), words && typeof words === 'object' ? words : words === 'static' ? 'static' : 'all').m : cv(S);
    const s0 = (+f.size || 16) * (f.icon === 'arctext' ? 1 : +f.fgScale || 1), isText = f.icon === 'text' || f.icon === 'arctext' || f.icon === 'datetext';
    // legibility: lettering is set at 2 x its size, never below LEGIBLE_PX
    const m = cv(S), x = m.getContext('2d'), s = isText ? Math.max(s0, LEGIBLE_PX / 2) : s0, txt = f.icon === 'datetext' ? fmtDate(f.fmt == null ? 'ddd DD MMM' : f.fmt, date || new Date(), f.fcase) : String(f.text == null ? 'BRAND' : f.text);
    const fam = (FONTS[f.font] && FONTS[f.font][1]) || SANS, font = (FW[f.weight] || '700') + ' ' + (s * 2).toFixed(1) + 'px ' + fam;
    x.fillStyle = '#fff'; x.textAlign = 'center'; x.textBaseline = 'middle';
    if (f.icon === 'arctext') {
      const { R, a0, low } = arcPlace(f), sp = (+f.spacing || 0) * s;
      x.font = font;
      const ch = [...txt], ws = ch.map((c) => x.measureText(c).width + sp), tot = ws.reduce((a, b) => a + b, 0) - sp;
      let u = -tot / 2;
      ch.forEach((c, i) => {
        const da = (u + (ws[i] - sp) / 2) / R, an = low ? a0 - da : a0 + da;
        x.save(); x.translate(f.hx + Math.sin(an) * R, f.hy - Math.cos(an) * R); x.rotate(an + (low ? Math.PI : 0)); x.fillText(c, 0, 0); x.restore();
        u += ws[i];
      });
      return m;
    }
    x.translate(f.x, f.y); x.rotate(f.rot || 0);
    if (f.icon === 'text' || f.icon === 'datetext') { x.font = font; x.textAlign = ALIGN_CSS[f.align] || 'center'; if (sp0(f)) x.letterSpacing = sp0(f) * s + 'px'; x.fillText(txt, 0, 0); }
    else if (f.icon === 'image') {
      const im = IMAGES[f.img];
      if (im && im.width) { const k = (2 * s) / Math.max(im.width, im.height); x.drawImage(im, (-im.width * k) / 2, (-im.height * k) / 2, im.width * k, im.height * k); }
      else { x.strokeStyle = '#fff'; x.setLineDash([3, 3]); x.lineWidth = 1.2; x.strokeRect(-s, -s, 2 * s, 2 * s); }
    } else {
      if (!FLARE_P) FLARE_P = Object.fromEntries(Object.entries(FLARE_SVG).map(([k, d]) => [k, new Path2D(d)]));
      x.scale(s / 12, s / 12); x.translate(-12, -12); x.fill(FLARE_P[f.icon] || FLARE_P.star, 'evenodd');
    }
    return m;
  }
  const sp0 = (f) => +f.spacing || 0;
  /* Words on a band (owner, 2026-11-21, docs/specs/clock-text-design.md §3). A curved line's
   * circle: its radius about the centre it bends round, where it sits (clockwise from 12) and
   * whether it runs along the bottom (anticlockwise, read upright). A straight line's alignment
   * about its point. The arc line's length is measured as flareMask sets it. */
  const ALIGN_CSS = { start: 'left', end: 'right', centre: 'center' };
  const arcPlace = (f) => { const R = Math.max(10, Math.hypot(f.x - f.hx, f.y - f.hy)), a0 = Math.atan2(f.x - f.hx, -(f.y - f.hy)); return { R, a0, low: Math.cos(a0) < -0.01 }; };
  function arcLength(f, txt) {
    const s0 = +f.size || 16, s = Math.max(s0, LEGIBLE_PX / 2), fam = (FONTS[f.font] && FONTS[f.font][1]) || SANS, x = cv(4).getContext('2d'), sp = (+f.spacing || 0) * s;
    x.font = (FW[f.weight] || '700') + ' ' + (s * 2).toFixed(1) + 'px ' + fam;
    const ws = [...txt].map((c) => x.measureText(c).width + sp);
    return { tot: ws.reduce((a, b) => a + b, 0) - sp, s };
  }
  /* The band's outline, filled white into bx (a canvas the size of the dial). A straight band
   * is the plate behind the words: its shape, or a rectangle with corners of bgR px when that
   * is set, moved by the alignment so it stays under the line. A curved band is an annulus
   * sector behind the arc line: as tall as a straight band, the line's length plus the band's
   * width margin, its ends rounded by bgR. */
  /* ---------- clock text: date and time words the clock writes (docs/specs/clock-text-design.md)
   * A datetext flare's format compiles to a small program the bake ships in the clock's values
   * and the clock app runs (apps/clock/clk_text.h): literal bytes (already cased) and token bytes
   * (0x80 | op; 0xC0 | op strips leading zeros and spaces, strftime's %-x). The same program draws
   * the words on the stage, so the editor, the bake and the orb read one format one way.
   * A format of fixed sets only (weekday and month names, the day and the month as numbers) is
   * baked as one image per value, the numbers split into digits; anything else ships a glyph
   * set and a label the orb composes when its string changes. */
  const DT = { YYYY: 0x00, YY: 0x01, MMMM: 0x02, MMM: 0x03, MM: 0x04, M: 0x05, DDDD: 0x06, DDD: 0x07, Do: 0x08, DD: 0x09, D: 0x0A, dddd: 0x0B, ddd: 0x0C, dd: 0x0D, d: 0x0E, E: 0x0F, WW: 0x10, W: 0x11, Q: 0x12 };
  const DT_STRF = { Y: 0x00, y: 0x01, B: 0x02, b: 0x03, h: 0x03, m: 0x04, d: 0x09, e: 0x13, j: 0x06, A: 0x0B, a: 0x0C, u: 0x0F, w: 0x0E, V: 0x10, U: 0x14, q: 0x12, H: 0x15, I: 0x16, M: 0x17, S: 0x18, p: 0x19 };
  const DT_RE = /\[([^\]]*)\]|%([-]?)([A-Za-z%])|YYYY|YY|MMMM|MMM|MM|M|DDDD|DDD|Do|DD|D|dddd|ddd|dd|d|E|WW|W|Q/g;
  const dtCase = (s, cs) => (cs === 'lower' ? s.toLowerCase() : cs === 'asis' ? s : s.toUpperCase());
  // D3: does a format name the time of day (%H %I %M %S %p, dashed or not)?
  const fmtHasTime = (fmt) => dtCompile(fmt, 'upper').some((b) => b >= 0x80 && (b & 0x3F) >= 0x15 && (b & 0x3F) <= 0x19);
  function dtCompile(fmt, cs) {
    const out = [], lit = (s) => { for (const ch of s) { const c = ch.charCodeAt(0); out.push(c >= 0x20 && c < 0x7F ? c : 0x3F); } };
    const src = String(fmt == null ? 'ddd DD MMM' : fmt);
    let at = 0, m;
    DT_RE.lastIndex = 0;
    while ((m = DT_RE.exec(src))) {
      if (m.index > at) lit(dtCase(src.slice(at, m.index), cs));
      at = DT_RE.lastIndex;
      if (m[1] != null) { lit(m[1]); continue; }
      if (m[3] != null) {
        if (m[3] === '%') { lit('%'); continue; }
        const op = DT_STRF[m[3]];
        if (op == null) { lit(dtCase(m[0], cs)); continue; }
        out.push((m[2] ? 0xC0 : 0x80) | op); continue;
      }
      out.push(0x80 | DT[m[0]]);
    }
    if (at < src.length) lit(dtCase(src.slice(at), cs));
    return out;
  }
  const p2 = (n) => String(n).padStart(2, '0');
  function dtIso(d) { const Y = d.getFullYear(), M = d.getMonth(), D = d.getDate(), wd = d.getDay(); const t = new Date(Date.UTC(Y, M, D)), dn = (wd + 6) % 7; t.setUTCDate(t.getUTCDate() - dn + 3); const y0 = new Date(Date.UTC(t.getUTCFullYear(), 0, 4)); return 1 + Math.round(((t - y0) / 864e5 - 3 + ((y0.getUTCDay() + 6) % 7)) / 7); }
  // one token's text at d (cased: names, the ordinal's suffix and AM/PM take the line's case)
  function dtToken(op, d, cs) {
    const Y = d.getFullYear(), M = d.getMonth(), D = d.getDate(), wd = d.getDay(), h = d.getHours(), mi = d.getMinutes(), s = d.getSeconds();
    const doy = Math.round((Date.UTC(Y, M, D) - Date.UTC(Y, 0, 1)) / 864e5) + 1;
    const ord = (n) => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th');
    switch (op) {
      case 0x00: return String(Y);
      case 0x01: return p2(Y % 100);
      case 0x02: return dtCase(LMONTHS[M], cs);
      case 0x03: return dtCase(LMONTHS[M].slice(0, 3), cs);
      case 0x04: return p2(M + 1);
      case 0x05: return String(M + 1);
      case 0x06: return String(doy).padStart(3, '0');
      case 0x07: return String(doy);
      case 0x08: return dtCase(ord(D), cs);
      case 0x09: return p2(D);
      case 0x0A: return String(D);
      case 0x0B: return dtCase(LDAYS[wd], cs);
      case 0x0C: return dtCase(LDAYS[wd].slice(0, 3), cs);
      case 0x0D: return dtCase(LDAYS[wd].slice(0, 2), cs);
      case 0x0E: return String(wd);
      case 0x0F: return String(wd || 7);
      case 0x10: return p2(dtIso(d));
      case 0x11: return String(dtIso(d));
      case 0x12: return String(Math.floor(M / 3) + 1);
      case 0x13: return String(D).padStart(2, ' ');
      case 0x14: return p2(Math.floor((doy + 6 - wd) / 7));
      case 0x15: return p2(h);
      case 0x16: return p2(h % 12 || 12);
      case 0x17: return p2(mi);
      case 0x18: return p2(s);
      case 0x19: return dtCase(h < 12 ? 'AM' : 'PM', cs);
      default: return '';
    }
  }
  function dtRun(prog, d, cs) {
    let out = '';
    for (const b of prog) {
      if (b < 0x80) { out += String.fromCharCode(b); continue; }
      const t = dtToken(b & 0x3F, d, cs);
      out += b & 0x40 ? t.replace(/^[0 ]+(?=.)/, '') : t;
    }
    return out;
  }
  /* The fixed sets, as cells: each token a run of cells, each cell one value row (src, digit,
   * vmin, its values' texts). A token outside them makes the format a glyph label. */
  const DT_WD = (cs, n) => Array.from({ length: 7 }, (_, v) => dtCase(n ? LDAYS[(v + 1) % 7].slice(0, n) : LDAYS[(v + 1) % 7], cs));
  const DT_MO = (cs, n) => Array.from({ length: 12 }, (_, v) => dtCase(n ? LMONTHS[v].slice(0, n) : LMONTHS[v], cs));
  const digits = (lo, hi, blank0) => Array.from({ length: hi - lo + 1 }, (_, i) => (blank0 && i + lo === 0 ? blank0 : String(i + lo)));
  const digitsOf = (lo, hi) => digits(lo, hi, null), digits3 = (lo, hi, strip) => digits(lo, hi, strip ? '' : null);
  function dtCells(op, strip, cs, timeDigits) {
    /* the time as digit images (bench prototype 1, docs/specs/clock-bench-prototypes.md): with
     * the flare's timeDigits on, hours, minutes and seconds are fixed sets of digit images too */
    if (timeDigits) switch (op) {
      case 0x15: return [{ src: 'hour24', digit: 'tens', vmin: 0, texts: digits3(0, 2, strip) }, { src: 'hour24', digit: 'units', vmin: 0, texts: digitsOf(0, 9) }];
      case 0x16: return [{ src: 'hour12', digit: 'tens', vmin: 0, texts: digits3(0, 1, strip) }, { src: 'hour12', digit: 'units', vmin: 0, texts: digitsOf(0, 9) }];
      case 0x17: return [{ src: 'minute', digit: 'tens', vmin: 0, texts: digitsOf(0, 5) }, { src: 'minute', digit: 'units', vmin: 0, texts: digitsOf(0, 9) }];
      case 0x18: return [{ src: 'second', digit: 'tens', vmin: 0, texts: digitsOf(0, 5) }, { src: 'second', digit: 'units', vmin: 0, texts: digitsOf(0, 9) }];
      default: break;
    }
    switch (op) {
      case 0x0B: return [{ src: 'weekday', digit: 'whole', vmin: 0, texts: DT_WD(cs, 0) }];
      case 0x0C: return [{ src: 'weekday', digit: 'whole', vmin: 0, texts: DT_WD(cs, 3) }];
      case 0x0D: return [{ src: 'weekday', digit: 'whole', vmin: 0, texts: DT_WD(cs, 2) }];
      case 0x02: return [{ src: 'month', digit: 'whole', vmin: 0, texts: DT_MO(cs, 0) }];
      case 0x03: return [{ src: 'month', digit: 'whole', vmin: 0, texts: DT_MO(cs, 3) }];
      case 0x09: return [{ src: 'date', digit: 'tens', vmin: 0, texts: digits(0, 3, strip ? '' : null) }, { src: 'date', digit: 'units', vmin: 0, texts: digits(0, 9) }];
      case 0x0A: return [{ src: 'date', digit: 'tens', vmin: 0, texts: digits(0, 3, '') }, { src: 'date', digit: 'units', vmin: 0, texts: digits(0, 9) }];
      case 0x13: return [{ src: 'date', digit: 'tens', vmin: 0, texts: digits(0, 3, strip ? '' : ' ') }, { src: 'date', digit: 'units', vmin: 0, texts: digits(0, 9) }];
      case 0x04: return [{ src: 'month', digit: 'tens', vmin: 0, texts: digits(0, 1, strip ? '' : null) }, { src: 'month', digit: 'units', vmin: 0, texts: digits(0, 9) }];
      case 0x05: return [{ src: 'month', digit: 'tens', vmin: 0, texts: digits(0, 1, '') }, { src: 'month', digit: 'units', vmin: 0, texts: digits(0, 9) }];
      default: return null;
    }
  }
  // a cell's value at d: the clock app's comp_value and digit_of (apps/clock/main.c)
  function dtCellValue(c, d) {
    let v = c.src === 'weekday' ? (d.getDay() + 6) % 7 : c.src === 'month' ? d.getMonth() : c.src === 'hour24' ? d.getHours() : c.src === 'hour12' ? d.getHours() % 12
      : c.src === 'minute' ? d.getMinutes() : c.src === 'second' ? d.getSeconds() : d.getDate();
    if (c.digit === 'whole') return v - c.vmin;
    if (c.src === 'month') v += 1;
    if (c.src === 'hour12') v = v || 12;
    return (c.digit === 'units' ? v % 10 : Math.floor(v / 10) % 10) - c.vmin;
  }
  /* A datetext flare's words, planned: its program, and either its parts (literal runs and
   * cells, mode 'fixed') or 'glyph'. Cached on the flare object (the layout's own copy). */
  function dtPlan(f) {
    const cs = f.fcase || 'upper', prog = dtCompile(f.fmt, cs), key = prog.join(',') + '|' + cs + (f.arc ? '|arc' : '') + (f.timeDigits === true ? '|td' : '');
    if (f.__dt && f.__dt.key === key) return f.__dt;
    const parts = [];
    let fixed = true;
    for (const b of prog) {
      if (b < 0x80) { const last = parts[parts.length - 1]; if (last && last.lit != null) last.lit += String.fromCharCode(b); else parts.push({ lit: String.fromCharCode(b) }); continue; }
      const cells = dtCells(b & 0x3F, !!(b & 0x40), cs, f.timeDigits === true);
      if (!cells) { fixed = false; break; }
      // round the dial, a name's images are bent and boxed whole: 7 weekdays or 12 months cost more
      // than the glyphs that write them (a bench of '%A %-d %B': 334 KB of images), so a curved line
      // with a name is a glyph label; its numbers alone stay images
      if (f.arc && cells.some((c) => c.digit === 'whole')) { fixed = false; break; }
      cells.forEach((c) => parts.push({ cell: c }));
    }
    const time = prog.some((b) => b >= 0x80 && [0x15, 0x16, 0x17, 0x18, 0x19].includes(b & 0x3F));
    f.__dt = { key, prog, cs, mode: fixed ? 'fixed' : 'glyph', parts: fixed ? parts : null, time, secs: prog.some((b) => b >= 0x80 && (b & 0x3F) === 0x18) };
    return f.__dt;
  }
  // the words' type, as flareMask sets every word: 2 x the size, never below LEGIBLE_PX
  function dtFont(f) {
    const s = Math.max(+f.size || 16, LEGIBLE_PX / 2), fam = (FONTS[f.font] && FONTS[f.font][1]) || SANS;
    return { s, font: (FW[f.weight] || '700') + ' ' + (s * 2).toFixed(1) + 'px ' + fam, sp: (+f.spacing || 0) * s };
  }
  /* Fixed sets: the line's runs, each with its advance (a cell takes its widest value's), laid
   * along the flare's line (straight, about its point by its alignment, turned by its rotation)
   * or its arc (centred on its place). Answers each run's centre and angle. */
  function dtLayout(f, x) {
    const P = dtPlan(f), { s, font, sp } = dtFont(f);
    x.font = font;
    const runs = [];
    P.parts.forEach((p) => {
      if (p.lit != null) for (const ch of p.lit) runs.push({ ch, adv: x.measureText(ch).width + sp });
      else runs.push({ cell: p.cell, adv: Math.max(...p.cell.texts.map((t) => (t ? x.measureText(t).width : 0))) + sp });
    });
    const tot = runs.reduce((a, r) => a + r.adv, 0) - sp;
    if (f.icon === 'datetext' && f.arc) {
      const { R, a0, low } = arcPlace(f);
      let u = -tot / 2;
      runs.forEach((r) => { const c = u + (r.adv - sp) / 2, da = c / R, an = low ? a0 - da : a0 + da; Object.assign(r, { x: f.hx + Math.sin(an) * R, y: f.hy - Math.cos(an) * R, rot: an + (low ? Math.PI : 0), an, R, low, cx: f.hx, cy: f.hy }); u += r.adv; });
    } else {
      const rot = f.rot || 0, ux = Math.cos(rot), uy = Math.sin(rot), start = f.align === 'start' ? 0 : f.align === 'end' ? -tot : -tot / 2;
      let u = start;
      runs.forEach((r) => { const c = u + (r.adv - sp) / 2; r.x = f.x + ux * c; r.y = f.y + uy * c; r.rot = rot; u += r.adv; });
    }
    return { runs, font, s, sp, tot };
  }
  // one run's text, centred on its point (a word in a cell along an arc letter by letter)
  function dtRunText(x, L, r, txt) {
    if (!txt) return;
    if (r.R) {
      const ws = [...txt].map((c) => x.measureText(c).width + L.sp), w = ws.reduce((a, b) => a + b, 0) - L.sp;
      let u = -w / 2;
      [...txt].forEach((c, i) => { const da = (u + (ws[i] - L.sp) / 2) / r.R, an = r.low ? r.an - da : r.an + da; x.save(); x.translate(r.cx + Math.sin(an) * r.R, r.cy - Math.cos(an) * r.R); x.rotate(an + (r.low ? Math.PI : 0)); x.fillText(c, 0, 0); x.restore(); u += ws[i]; });
      return;
    }
    x.save(); x.translate(r.x, r.y); x.rotate(r.rot); x.fillText(txt, 0, 0); x.restore();
  }
  /* A fixed-set flare's mask (white on clear, the shape finishMask colours): 'all' at d, 'static'
   * (the literal runs alone: what the plate carries), or one cell at one value (a tile). */
  function dtFixedMask(f, d, which) {
    const m = cv(S), x = m.getContext('2d'), L = dtLayout(f, x);
    x.fillStyle = '#fff'; x.textAlign = 'center'; x.textBaseline = 'middle'; x.font = L.font;
    L.runs.forEach((r, i) => {
      if (r.cell) {
        if (which === 'static') return;
        if (which && which.cell != null) { if (which.cell === i) dtRunText(x, L, r, r.cell.texts[which.value]); return; }
        dtRunText(x, L, r, r.cell.texts[dtCellValue(r.cell, d)]);
      } else if (!(which && which.cell != null)) dtRunText(x, L, r, r.ch);
    });
    return { m, runs: L.runs };
  }

  /* ---- glyph labels: a font of the glyphs a format can write, and the orb's composer ----
   * The glyph cells are drawn as the bake ships them (coverage, coloured by the label's colour)
   * and composed exactly as orb_label.c composes them (orb_font_measure's advances, its
   * alignment, its straight-alpha blend; along an arc, orb_label_compose_arc's placement), so
   * the stage shows the pixels the orb will. */
  const FONT_ASCII_N = 95;
  function dtCharset(P) {
    const set = new Set();
    const add = (s) => { for (const ch of s) set.add(ch); };
    for (const b of P.prog) {
      if (b < 0x80) { add(String.fromCharCode(b)); continue; }
      const op = b & 0x3F;
      if ([0x02, 0x03].includes(op)) LMONTHS.forEach((n) => add(dtCase(op === 0x03 ? n.slice(0, 3) : n, P.cs)));
      else if ([0x0B, 0x0C, 0x0D].includes(op)) LDAYS.forEach((n) => add(dtCase(op === 0x0D ? n.slice(0, 2) : op === 0x0C ? n.slice(0, 3) : n, P.cs)));
      else if (op === 0x08) { add('0123456789'); add(dtCase('stndrdth', P.cs)); }
      else if (op === 0x19) add(dtCase('AMP', P.cs));
      else add('0123456789');
    }
    set.delete(' ');
    return [...set].filter((ch) => ch.charCodeAt(0) > 0x20 && ch.charCodeAt(0) < 0x7F).sort();
  }
  /* A word's glow (clock-text ruling 5): a light-coloured shadow all round, no offset, baked
   * into the word's images so the orb does no glow work: blur px (0.5-8) and opacity. */
  const wordGlow = (f) => (f.glow && isHex(f.glow.color) ? { color: f.glow.color, blur: Math.max(0.5, Math.min(8, +f.glow.blur || 3)), op: f.glow.opacity == null ? 0.8 : Math.max(0.05, Math.min(1, +f.glow.opacity)) } : null);
  const haloOf = (g) => (g ? Math.min(16, Math.ceil(g.blur * 1.5) + 1) : 0);
  /* The glyph cells: coverage (coloured on the orb by the label's colour), or with a glow,
   * colour cells (the body in colour over its glow) with the body inset by the halo; the
   * advances orb_font_measure takes (the ink's right edge + 1 + tracking, less the halo twice). */
  function dtGlyphFont(f, colour) {
    const P = dtPlan(f), { s, font, sp } = dtFont(f), G = wordGlow(f), H = haloOf(G);
    const key = 'gf|' + P.key + '|' + font + '|' + sp + (G ? '|' + JSON.stringify(G) + '|' + colour : '');
    if (f.__gf && f.__gf.key === key) return f.__gf;
    const mx = cv(4).getContext('2d'); mx.font = font;
    const chars = dtCharset(P), wMax = Math.max(1, ...chars.map((c) => mx.measureText(c).width));
    const w0 = Math.ceil(wMax) + 3, h0 = Math.ceil(s * 2 * 1.32), base = Math.round(s * 2 * 1.0), w = w0 + 2 * H, h = h0 + 2 * H;
    const cells = new Array(FONT_ASCII_N).fill(null), col = hexRgb(isHex(colour) ? colour : '#ffffff');
    chars.forEach((ch) => {
      const c = cv(w, h), x = c.getContext('2d'); x.font = font; x.textBaseline = 'alphabetic';
      if (!G) {
        x.fillStyle = '#fff'; x.fillText(ch, 1, base);
        const a = x.getImageData(0, 0, w, h).data, cov = new Uint8Array(w * h);
        for (let i = 0; i < cov.length; i++) cov[i] = a[i * 4 + 3];
        cells[ch.charCodeAt(0) - 0x20] = cov;
        return;
      }
      const sil = cv(w, h), sx = sil.getContext('2d'); sx.font = font; sx.textBaseline = 'alphabetic'; sx.fillStyle = G.color; sx.fillText(ch, H + 1, H + base);
      x.save(); x.filter = 'blur(' + G.blur + 'px)'; x.globalAlpha = G.op; x.drawImage(sil, 0, 0); x.restore();
      x.fillStyle = 'rgb(' + col.join(',') + ')'; x.fillText(ch, H + 1, H + base);
      cells[ch.charCodeAt(0) - 0x20] = new Uint8Array(x.getImageData(0, 0, w, h).data);
    });
    const font0 = { w, h, n: FONT_ASCII_N, cells, bpp: G ? 3 : 1, halo: H, space: Math.max(1, Math.round(mx.measureText(' ').width)), track: Math.max(0, Math.round(sp)) };
    const alphaAt = (cell, i) => (font0.bpp === 1 ? cell[i] : cell[i * 4 + 3]);
    font0.adv = cells.map((cell) => {
      if (!cell) return font0.space;
      let right = -1;
      for (let xx = w - 1; xx >= 0 && right < 0; xx--) for (let y = 0; y < h; y++) if (alphaAt(cell, y * w + xx)) { right = xx; break; }
      return Math.max(1, Math.min(255, right < 0 ? font0.space : right + 1 + font0.track - 2 * H));
    });
    f.__gf = Object.assign(font0, { key });
    return f.__gf;
  }
  // orb_glyph_next for the label alphabet: printable ASCII; anything else '?'
  const glyphOf = (F, ch) => { const c = ch.charCodeAt(0); const gi = c >= 0x20 && c < 0x7F ? c - 0x20 : 0x1F; return F.cells[gi] ? gi : F.cells[0x1F] ? 0x1F : -1; };
  function lineWidth(F, txt) { let lw = 0; for (const ch of txt) { const g = glyphOf(F, ch); lw += g < 0 ? F.space : F.adv[g]; } return lw; }
  // straight-alpha "over", one coverage texel in colour c (r,g,b) onto an RGBA plane
  function over(pl, i, a, c) {
    if (!a) return;
    const da = pl[i + 3];
    if (a === 255 || !da) { pl[i] = c[0]; pl[i + 1] = c[1]; pl[i + 2] = c[2]; pl[i + 3] = a; return; }
    const db = Math.floor(da * (255 - a) / 255), oa = a + db;
    for (let k = 0; k < 3; k++) pl[i + k] = Math.floor((c[k] * a + pl[i + k] * db) / oa);
    pl[i + 3] = oa;
  }
  /* orb_label_compose (straight): the plane w x h, the string aligned in the padded box, over
   * `panel` (RGBA w x h) when the label ships one, else a cleared plane (orb_label_panel: a clear
   * panel ships as an empty frame, so the stage and every bake of the editor compose on none). */
  const labelPlane = (w, h, panel) => (panel ? new Uint8ClampedArray(panel) : new Uint8ClampedArray(w * h * 4));
  function labelCompose(F, txt, w, h, pad, halign, valign, rgb, panel) {
    const pl = labelPlane(w, h, panel), x0 = pad, y0 = pad, x1 = w - 1 - pad, y1 = h - 1 - pad;
    const lw = lineWidth(F, txt), H = F.halo || 0, th = F.h - 2 * H;
    const cx0 = Math.max(0, x0 - H), cy0 = Math.max(0, y0 - H), cx1 = Math.min(w - 1, x1 + H), cy1 = Math.min(h - 1, y1 + H);
    let y = valign === 1 ? y0 + Math.floor(((y1 - y0 + 1) - th) / 2) : valign === 2 ? y1 + 1 - th : y0;
    let x = halign === 1 ? x0 + Math.floor(((x1 - x0 + 1) - lw) / 2) : halign === 2 ? x1 + 1 - lw : x0;
    for (const ch of txt) {
      if (x > x1) break;
      const g = glyphOf(F, ch);
      if (g < 0) { x += F.space; continue; }
      const cell = F.cells[g];
      for (let yy = 0; yy < F.h; yy++) { const py = y - H + yy; if (py < cy0 || py > cy1) continue;
        for (let xx = 0; xx < F.w; xx++) { const px = x - H + xx; if (px < cx0 || px > cx1) continue; const si = yy * F.w + xx;
          if (F.bpp === 3) over(pl, (py * w + px) * 4, cell[si * 4 + 3], [cell[si * 4], cell[si * 4 + 1], cell[si * 4 + 2]]); else over(pl, (py * w + px) * 4, cell[si], rgb); } }
      x += F.adv[g];
    }
    return pl;
  }
  /* orb_label_compose_arc: the line centred on angle zero (tenths, clockwise from 12) of the
   * circle of radius |r| about (cx, cy) in the plane, clockwise along the top (r > 0) or
   * anticlockwise along the bottom (r < 0, read upright); each glyph's cell centred on its point
   * of the circle and turned to its tangent, sampled nearest. */
  function labelComposeArc(F, txt, w, h, cx, cy, r, zero10, rgb, panel) {
    const pl = labelPlane(w, h, panel), R = Math.abs(r), low = r < 0, a0 = zero10 * Math.PI / 1800, lw = lineWidth(F, txt);
    let u = -lw / 2;
    for (const ch of txt) {
      const g = glyphOf(F, ch), adv = g < 0 ? F.space : F.adv[g];
      if (g >= 0) {
        const c = u + adv / 2, da = c / R, an = low ? a0 - da : a0 + da, rot = an + (low ? Math.PI : 0);
        const px = cx + Math.sin(an) * R, py = cy - Math.cos(an) * R, cs = Math.cos(rot), sn = Math.sin(rot), hx = (F.halo || 0) + adv / 2, hy = F.h / 2;
        const rad = Math.ceil(Math.hypot(F.w, F.h)) + 1, cov = F.cells[g];
        for (let Y = Math.floor(py - rad); Y <= Math.ceil(py + rad); Y++) { if (Y < 0 || Y >= h) continue;
          for (let X = Math.floor(px - rad); X <= Math.ceil(px + rad); X++) { if (X < 0 || X >= w) continue;
            const dx = X + 0.5 - px, dy = Y + 0.5 - py, lx = Math.floor(cs * dx + sn * dy + hx), ly = Math.floor(-sn * dx + cs * dy + hy);
            if (lx < 0 || ly < 0 || lx >= F.w || ly >= F.h) continue;
            const si = ly * F.w + lx;
            if (F.bpp === 3) over(pl, (Y * w + X) * 4, cov[si * 4 + 3], [cov[si * 4], cov[si * 4 + 1], cov[si * 4 + 2]]); else over(pl, (Y * w + X) * 4, cov[si], rgb); } }
      }
      u += adv;
    }
    return pl;
  }
  const hexRgb = (hex) => { const v = parseInt(String(hex).slice(1), 16); return [(v >> 16) & 255, (v >> 8) & 255, v & 255]; };
  /* A glyph flare's label: its box on the dial, the alignment or arc, and its plane at d. The box
   * holds the widest string the format can write (each token's widest value). */
  function dtWidest(F, P) {
    let w = 0;
    const wd = (list) => Math.max(...list.map((t) => lineWidth(F, t)));
    for (const b of P.prog) {
      if (b < 0x80) { w += lineWidth(F, String.fromCharCode(b)); continue; }
      const op = b & 0x3F, dg = Math.max(...'0123456789'.split('').map((c) => lineWidth(F, c)));
      if ([0x02, 0x03].includes(op)) w += wd(LMONTHS.map((n) => dtCase(op === 0x03 ? n.slice(0, 3) : n, P.cs)));
      else if ([0x0B, 0x0C, 0x0D].includes(op)) w += wd(LDAYS.map((n) => dtCase(op === 0x0D ? n.slice(0, 2) : op === 0x0C ? n.slice(0, 3) : n, P.cs)));
      else if (op === 0x19) w += wd([dtCase('AM', P.cs), dtCase('PM', P.cs)]);
      else if (op === 0x08) w += 2 * dg + wd(['st', 'nd', 'rd', 'th'].map((t) => dtCase(t, P.cs)));
      else w += dg * (op === 0x00 ? 4 : op === 0x06 || op === 0x07 ? 3 : op === 0x0E || op === 0x0F || op === 0x12 ? 1 : 2);
    }
    return Math.ceil(w);
  }
  /* K: the dial's lens (the case's inset x the opening's zoom), through which compose draws the
   * dial: a label is composed at the size and place it lands on the glass, never resampled. */
  function dtLabel(f, K, colour) {
    K = K || 1;
    let lf = f;
    if (K !== 1) {
      const key = K + '|' + f.x + '|' + f.y + '|' + f.hx + '|' + f.hy + '|' + f.size;
      if (!(f.__lk && f.__lk.key === key)) f.__lk = { key, lf: Object.assign({}, f, { size: Math.max(+f.size || 16, LEGIBLE_PX / 2) * K, x: C + (f.x - C) * K, y: C + (f.y - C) * K, hx: C + (f.hx - C) * K, hy: C + (f.hy - C) * K, __gf: null, __dt: null, __lk: null }) };
      lf = f.__lk.lf;
    }
    const P = dtPlan(lf), F = dtGlyphFont(lf, colour), H = F.halo || 0, pad = 1 + H, W = dtWidest(F, P);
    f = lf;
    if (f.arc) {
      const { R, a0, low } = arcPlace(f), half = (W / 2 + 2 + H) / R + 0.02, hh = F.h / 2 + 2;
      let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
      for (let k = 0; k <= 32; k++) { const an = a0 - half + (2 * half * k) / 32; [R - hh, R + hh].forEach((rr) => { const X = f.hx + Math.sin(an) * rr, Y = f.hy - Math.cos(an) * rr; x0 = Math.min(x0, X); y0 = Math.min(y0, Y); x1 = Math.max(x1, X); y1 = Math.max(y1, Y); }); }
      const bx = Math.max(0, Math.floor(x0) - 1), by = Math.max(0, Math.floor(y0) - 1), bw = Math.min(S, Math.ceil(x1) + 2) - bx, bh = Math.min(S, Math.ceil(y1) + 2) - by;
      return { P, F, x: bx, y: by, w: bw, h: bh, pad: 0, arc: { r: low ? -Math.round(R) : Math.round(R), zero: ((Math.round(a0 * 1800 / Math.PI) % 3600) + 3600) % 3600, cx: Math.round(f.hx) - bx, cy: Math.round(f.hy) - by } };
    }
    const w = W + 2 * pad + 2, h = F.h - 2 * H + 2 * pad, al = f.align === 'start' ? 0 : f.align === 'end' ? 2 : 1;
    const x = Math.round(al === 0 ? f.x - pad - 1 : al === 2 ? f.x - w + pad + 1 : f.x - w / 2), y = Math.round(f.y - h / 2);
    return { P, F, x, y, w, h, pad, halign: al, valign: 1, arc: null };
  }
  function dtLabelPlane(f, d, L, colour, K) {
    L = L || dtLabel(f, K, colour);
    const txt = dtRun(L.P.prog, d, L.P.cs), rgb = hexRgb(colour || (isHex(f.color) ? f.color : '#ffffff'));
    const pl = L.arc ? labelComposeArc(L.F, txt, L.w, L.h, L.arc.cx, L.arc.cy, L.arc.r, L.arc.zero, rgb)
      : labelCompose(L.F, txt, L.w, L.h, L.pad, L.halign, L.valign, rgb);
    const c = cv(L.w, L.h);
    if (typeof ImageData !== 'undefined') c.getContext('2d').putImageData(new ImageData(pl, L.w, L.h), 0, 0);
    return { canvas: c, txt, L, rgba: pl };
  }

  function bandPath(bx, f, s) {
    let w = 2 * s * (+f.bgW || 1.6);
    const hh = 2 * s * (+f.bgH || 1), sh = f.bgShape || 'rect', rr0 = f.bgR == null ? null : Math.max(0, +f.bgR || 0);
    if (f.icon === 'arctext' || (f.icon === 'datetext' && f.arc)) {
      const { R, a0 } = arcPlace(f), tot = f.icon === 'arctext' ? arcLength(f, String(f.text == null ? 'BRAND' : f.text)).tot
        : dtPlan(f).mode === 'fixed' ? dtLayout(f, cv(4).getContext('2d')).tot : dtWidest(dtGlyphFont(f), dtPlan(f)), half = (tot / 2 + (w - 2 * s) / 2 + s * 0.5) / R;
      const bh = hh / 2, r = Math.min(rr0 == null ? 0 : rr0, bh - 0.5, half * R), ri = R - bh + r, ro = R + bh - r, h2 = half - r / R;
      const ang = (t) => t - Math.PI / 2;            // clockwise from 12 to canvas angle
      bx.beginPath(); bx.arc(f.hx, f.hy, ro, ang(a0 - h2), ang(a0 + h2)); bx.arc(f.hx, f.hy, Math.max(0.5, ri), ang(a0 + h2), ang(a0 - h2), true); bx.closePath();
      bx.fill();
      if (r > 0) { bx.lineJoin = 'round'; bx.lineWidth = 2 * r; bx.strokeStyle = '#fff'; bx.stroke(); }
      return;
    }
    // date words: the plate fits the line (its widest), with Plate width as the margin either side
    if (f.icon === 'datetext') { const P = dtPlan(f); w = (P.mode === 'fixed' ? dtLayout(f, cv(4).getContext('2d')).tot : dtWidest(dtGlyphFont(f), P)) + 2 * s * Math.max(0, (+f.bgW || 1.6) - 1) + s; }
    const dx = f.align === 'start' ? w / 2 - s : f.align === 'end' ? -(w / 2 - s) : 0;
    bx.translate(f.x + (+f.bgX || 0) * s, f.y + (+f.bgY || 0) * s); bx.rotate(f.rot || 0); bx.beginPath();
    if (rr0 != null && sh !== 'circle') bx.roundRect(dx - w / 2, -hh / 2, w, hh, Math.min(rr0, w / 2, hh / 2));
    else if (sh === 'circle') bx.arc(dx, 0, Math.max(w, hh) / 2, 0, TAU);
    else if (sh === 'pill' || sh === 'rounded') { const rr = sh === 'pill' ? Math.min(w, hh) / 2 : Math.min(w, hh) * 0.18; bx.roundRect(dx - w / 2, -hh / 2, w, hh, rr); }
    else bx.rect(dx - w / 2, -hh / 2, w, hh);
    bx.fill();
  }
  function finishMask(ctx, m, st, o) {
    const t = cv(S), tx = t.getContext('2d'); tx.drawImage(m, 0, 0);
    if (o.fill) { tx.globalCompositeOperation = 'source-in'; tx.fillStyle = o.fill; tx.fillRect(0, 0, S, S); }
    const [ax, ay] = away(1);
    const edge = (dx, dy, col) => { const e = cv(S), ex = e.getContext('2d'); ex.drawImage(m, 0, 0); ex.globalCompositeOperation = 'destination-out'; ex.drawImage(m, dx, dy); ex.globalCompositeOperation = 'source-in'; ex.fillStyle = col; ex.fillRect(0, 0, S, S); tx.globalCompositeOperation = 'source-atop'; tx.drawImage(e, 0, 0); };
    if (st === 'applied') { edge(ax * 1.3, ay * 1.3, 'rgba(255,250,235,.6)'); edge(-ax * 1.3, -ay * 1.3, 'rgba(0,0,0,.5)'); }
    if (st === 'engraved') { edge(ax * 1.1, ay * 1.1, 'rgba(0,0,0,.55)'); edge(-ax, -ay, 'rgba(255,250,235,.22)'); }
    if (st === 'lume') edge(-ax * 0.8, -ay * 0.8, 'rgba(0,0,0,.18)');
    const op = o.op == null ? 1 : +o.op, ht = +o.height || 0;
    if (ht > 0) {
      ctx.save(); ctx.globalAlpha = op;
      [[1, 0.55, 1.2], [2.6, 0.32, 3.2]].forEach(([d, a, b]) => { ctx.save(); ctx.shadowColor = 'rgba(0,0,0,' + Math.min(0.9, a * Math.min(1.6, 0.5 + ht * 0.5)) + ')'; ctx.shadowBlur = b * (0.6 + ht * 0.8); [ctx.shadowOffsetX, ctx.shadowOffsetY] = away(d * ht); ctx.drawImage(t, 0, 0); ctx.restore(); });
      ctx.restore();
    }
    ctx.save(); ctx.globalAlpha = op;
    if (st === 'applied') {
      [[2.2, 3, 0.6], [0.7, 0.8, 0.5]].forEach(([d, b, a]) => { ctx.save(); ctx.shadowColor = 'rgba(0,0,0,' + a + ')'; ctx.shadowBlur = b; [ctx.shadowOffsetX, ctx.shadowOffsetY] = away(d); ctx.drawImage(t, 0, 0); ctx.restore(); });
      ctx.drawImage(t, 0, 0);
    } else if (st === 'lume') {
      ctx.shadowColor = o.glow || LUME_INK; ctx.shadowBlur = 5; ctx.drawImage(t, 0, 0);
      ctx.shadowColor = 'rgba(0,0,0,.45)'; ctx.shadowBlur = 1.5; ctx.shadowOffsetY = 1; ctx.drawImage(t, 0, 0);
    } else if (st === 'engraved') {
      const hl = cv(S), hx = hl.getContext('2d'); hx.drawImage(m, 0, 0); hx.globalCompositeOperation = 'source-in'; hx.fillStyle = 'rgba(255,250,235,.4)'; hx.fillRect(0, 0, S, S);
      const [ox, oy] = away(0.9); ctx.drawImage(hl, ox, oy); ctx.globalAlpha = op * 0.92; ctx.drawImage(t, 0, 0);
    } else { if (ht >= 0) { ctx.shadowColor = 'rgba(0,0,0,.35)'; ctx.shadowBlur = 1.3; ctx.shadowOffsetY = 1; } ctx.globalAlpha = op * 0.92; ctx.drawImage(t, 0, 0); }
    ctx.restore();
    if (ht < 0) {
      // sunk: the dial's edge casts into the recess, the far wall catches light
      const dd = -ht, I = cv(S), ix = I.getContext('2d');
      ix.save(); [ix.shadowOffsetX, ix.shadowOffsetY] = away(1.6 * dd); ix.shadowBlur = 1.2 + dd * 1.6; ix.shadowColor = 'rgba(0,0,0,' + Math.min(0.85, 0.45 + dd * 0.2) + ')';
      const inv = cv(S), vx = inv.getContext('2d'); vx.fillStyle = '#000'; vx.fillRect(0, 0, S, S); vx.globalCompositeOperation = 'destination-out'; vx.drawImage(m, 0, 0);
      ix.drawImage(inv, 0, 0); ix.restore();
      ix.globalCompositeOperation = 'destination-in'; ix.drawImage(m, 0, 0);
      const e = cv(S), ex = e.getContext('2d'); ex.drawImage(m, 0, 0); ex.globalCompositeOperation = 'destination-out'; const [lx, ly] = away(-1.1 * Math.min(2, dd)); ex.drawImage(m, lx, ly); ex.globalCompositeOperation = 'source-in'; ex.fillStyle = 'rgba(255,250,240,.35)'; ex.fillRect(0, 0, S, S);
      ctx.save(); ctx.globalAlpha = op; ctx.drawImage(I, 0, 0); ctx.drawImage(e, 0, 0); ctx.restore();
    }
  }
  function drawFlares(ctx, list, en, pal, date, words, K) {
    const _ = L();
    list.forEach((f) => {
      const m = f.color === 'none' ? null : flareMask(f, date, words), st = f.style || 'print', s = +f.size || 16, ht = f.height == null ? 0 : +f.height;
      const auto = !f.color || f.color === 'auto', own = f.icon === 'image' && auto && IMAGES[f.img];
      const col = !auto ? f.color : st === 'lume' ? LUME_INK : en.ink;
      if (f.bg && f.bg !== 'none' && !(words && typeof words === 'object')) {   // a word's tile: the band is the plate's
        const bm = cv(S), bx = bm.getContext('2d');
        bx.fillStyle = '#fff'; bandPath(bx, f, s);
        finishMask(ctx, bm, st === 'applied' || st === 'engraved' ? st : 'print', { fill: f.bg, op: f.opacity == null ? 1 : +f.opacity, height: ht });
      }
      if (f.color === 'none') return;
      // the words a glyph label writes: the orb's composer's pixels, live; none on the plate
      if (f.icon === 'datetext' && dtPlan(f).mode === 'glyph') {
        if (words) return;
        const k = K || 1, lp = dtLabelPlane(f, date || new Date(), null, isHex(col) ? col : '#ffffff', k);
        ctx.save(); ctx.globalAlpha = f.opacity == null ? 1 : +f.opacity;
        if (k !== 1) { ctx.translate(C, C); ctx.scale(1 / k, 1 / k); ctx.translate(-C, -C); }   // compose's lens lands it back on its pixels
        ctx.drawImage(lp.canvas, lp.L.x, lp.L.y); ctx.restore();
        return;
      }
      // a fixed set's glow: the words' silhouette in the glow's colour, blurred all round, under
      // them -- in the plate and in every value's image alike (clock-text ruling 5)
      const GW = f.icon === 'datetext' ? wordGlow(f) : null;
      if (GW) { const gl = cv(S), gx = gl.getContext('2d'); gx.drawImage(m, 0, 0); gx.globalCompositeOperation = 'source-in'; gx.fillStyle = GW.color; gx.fillRect(0, 0, S, S);
        ctx.save(); ctx.filter = 'blur(' + GW.blur + 'px)'; ctx.globalAlpha = GW.op * (f.opacity == null ? 1 : +f.opacity); ctx.drawImage(gl, 0, 0); ctx.restore(); }
      finishMask(ctx, m, st, { height: f.bg && f.bg !== 'none' ? 0 : ht, fill: own ? null : st === 'applied' && auto ? _.grad(ctx, f.x, f.y, s * 1.2, pal) : col, glow: col, op: f.opacity == null ? 1 : +f.opacity });
    });
  }
  // openwork: keep only a bridge framework of the dial; the movement shows through everything else
  function openwork(ctx, D, lay) {
    const pat = D.openwork, bw = +D.owBar || 20, ri = +D.owRing || 168, hub = +D.owHub || 36, rim = +D.owRim || 10;
    const K = cv(S), k = K.getContext('2d');
    k.fillStyle = '#fff'; k.strokeStyle = '#fff'; k.lineCap = 'butt'; k.lineJoin = 'round';
    k.beginPath(); k.arc(C, C, DR + 4, 0, TAU); k.arc(C, C, ri, 0, TAU, true); k.fill();
    const spokes = { x: [45, 135, 225, 315], xarch: [45, 135, 225, 315], cross: [0, 90, 180, 270], star: [0, 60, 120, 180, 240, 300], ring: [] }[pat] || [];
    if (spokes.length) {
      k.lineWidth = bw * 0.62; k.beginPath(); k.arc(C, C, hub - bw * 0.31, 0, TAU); k.stroke();
      k.lineWidth = bw; spokes.forEach((d) => { const a = rad(d - 90); k.beginPath(); k.moveTo(...P(C, C, hub - 3, a)); k.lineTo(...P(C, C, ri + 3, a)); k.stroke(); });
    }
    const ar = ri * 0.62;
    if (pat === 'xarch') { k.lineWidth = bw * 0.85; k.beginPath(); k.arc(C, C, ar, rad(-90 - 44), rad(-90 + 44)); k.stroke(); }
    k.lineWidth = rim * 2;
    lay.dialHoles.forEach((h) => { k.beginPath(); holePath(h)(k); k.stroke(); });
    lay.subs.forEach((sb) => { if (sb.transparent) return; k.lineWidth = rim + 3; k.beginPath(); k.arc(sb.x, sb.y, sb.r + rim / 2, 0, TAU); k.stroke(); });
    // brushed-in inlay down the middle of each bar
    if (+D.owInlay) {
      const I = cv(S), ix = I.getContext('2d'); ix.strokeStyle = '#fff'; ix.lineCap = 'round'; ix.lineWidth = bw * 0.42;
      spokes.forEach((d) => { const a = rad(d - 90); ix.beginPath(); ix.moveTo(...P(C, C, hub + bw * 0.5, a)); ix.lineTo(...P(C, C, ri - bw * 0.4, a)); ix.stroke(); });
      ix.globalCompositeOperation = 'source-in'; ix.fillStyle = '#0c0c0e'; ix.fillRect(0, 0, S, S); ix.globalCompositeOperation = 'source-atop';
      const R = L().rng(91); for (let i = 0; i < 9000; i++) { ix.fillStyle = 'rgba(255,255,255,' + (R() * R() * 0.55).toFixed(3) + ')'; ix.fillRect(R() * S, R() * S, 1, 1); }
      ix.globalCompositeOperation = 'destination-out'; const [ax, ay] = away(1);
      ctx.save(); ctx.drawImage(I, 0, 0);
      const e = cv(S), ex = e.getContext('2d'); ex.drawImage(I, 0, 0); ex.globalCompositeOperation = 'destination-out'; ex.drawImage(I, -ax * 1.4, -ay * 1.4); ex.globalCompositeOperation = 'source-in'; ex.fillStyle = 'rgba(0,0,0,.7)'; ex.fillRect(0, 0, S, S);
      ctx.drawImage(e, 0, 0); ctx.restore();
    }
    ctx.save(); ctx.globalCompositeOperation = 'destination-in'; ctx.drawImage(K, 0, 0); ctx.restore();
    // chamfered edges catch the light, then the framework casts onto the movement below
    const [ax, ay] = away(1);
    const edge = (dx, dy, col, w) => { const e = cv(S), ex = e.getContext('2d'); ex.drawImage(K, 0, 0); ex.globalCompositeOperation = 'destination-out'; ex.drawImage(K, dx * w, dy * w); ex.globalCompositeOperation = 'source-in'; ex.fillStyle = col; ex.fillRect(0, 0, S, S); ctx.save(); ctx.globalCompositeOperation = 'source-atop'; ctx.drawImage(e, 0, 0); ctx.restore(); };
    edge(ax, ay, 'rgba(255,252,245,.55)', 1.6); edge(-ax, -ay, 'rgba(0,0,0,.6)', 1.8);
    const dp = +D.owDepth || 1, sh = cv(S), sx = sh.getContext('2d');
    [[6, 5, 0.8], [16, 16, 0.5], [30, 30, 0.3]].forEach(([d, b, a]) => { sx.save(); sx.shadowColor = 'rgba(0,0,0,' + a + ')'; sx.shadowBlur = b * dp; sx.shadowOffsetX = ax * d * dp + 2000; sx.shadowOffsetY = ay * d * dp; sx.drawImage(K, -2000, 0); sx.restore(); });
    sx.globalCompositeOperation = 'destination-out'; sx.drawImage(K, 0, 0);
    sx.globalCompositeOperation = 'destination-in'; sx.beginPath(); sx.arc(C, C, DR, 0, TAU); sx.fill();
    ctx.save(); ctx.globalCompositeOperation = 'destination-over'; ctx.drawImage(sh, 0, 0); ctx.restore();
  }
  /* D43 P5d.2: an anticlockwise dial (D.dir 'ccw'). Its chapter print and its perimeter
   * ring are the clockwise print mirrored about the vertical through the centre -- 12 stays
   * at 12, 3 and 9 trade places -- with every glyph flipped back where it is drawn, so the
   * figures read and only their places move. The dial's comps and flares are the author's
   * placements, not the scale's, and are not mirrored. printMain culls its ink against the
   * holes in its own (unmirrored) coordinates, so it is handed the holes mirrored too. */
  const mirH = (holes) => holes.map((h) => Object.assign({}, h, { x: 2 * C - h.x, rot: h.rot ? -h.rot : h.rot }));
  function mirrorPrint(ctxs) {
    const undo = [];
    ctxs.filter(Boolean).forEach((c) => {
      c.save(); c.translate(C, C); c.scale(-1, 1); c.translate(-C, -C);
      const f = c.fillText, st = c.strokeText;
      c.fillText = function (t, x, y, w) { this.save(); this.translate(x, y); this.scale(-1, 1); w == null ? f.call(this, t, 0, 0) : f.call(this, t, 0, 0, w); this.restore(); };
      c.strokeText = function (t, x, y, w) { this.save(); this.translate(x, y); this.scale(-1, 1); w == null ? st.call(this, t, 0, 0) : st.call(this, t, 0, 0, w); this.restore(); };
      undo.push(() => { delete c.fillText; delete c.strokeText; if (c.fillText !== f) c.fillText = f; if (c.strokeText !== st) c.strokeText = st; c.restore(); });
    });
    return () => undo.forEach((u) => u());
  }
  /* One art slot's placement as artInDial takes it, the see-through key and the picture
   * adjustments (clock-yes 21) included. */
  function slotArt(D, p, clipR) {
    return { x: D[p + 'X'], y: D[p + 'Y'], size: D[p + 'Size'], fit: D[p + 'Fit'], zoom: D[p + 'Zoom'], opacity: D[p + 'Opacity'], clipR: clipR,
      rot: +D[p + 'Rot'] ? +D[p + 'Rot'] * Math.PI / 180 : 0, see: { color: D[p + 'Key'], tol: D[p + 'KeyTol'], edge: D[p + 'KeyEdge'] }, adj: D[p + 'Adj'] };
  }
  /* The whole-dial slot: the author's image IS the dial. The surface, the painted surface
   * and markings slots, the chapter print, numerals, applied markers and the perimeter ring
   * are all the dial drawing itself, so none of them is drawn; the wear lies over the art as
   * it lies over a drawn dial's print (owner, 2026-11-05), and what the dial carries on top
   * of any dial -- openwork, flares, the apertures it cuts for its windows and openings, the
   * bars -- still is. Under it is nothing: a see-through colour in the art
   * shows the movement through the dial. A whole-dial image with no bytes in this browser
   * falls back to the dial the design otherwise describes. */
  const wholeDial = (D) => !!(D.wdArt && assetReady(D.wdArt));
  function buildWholeDial(D, lay, en, pal, glow, seal, clipR, kk) {
    const c = cv(S), ctx = c.getContext('2d');
    artInDial(ctx, D.wdArt, slotArt(D, 'wd', clipR));     // the art is never eased in by the opening lens
    if (kk !== 1) { ctx.save(); ctx.translate(C, C); ctx.scale(kk, kk); ctx.translate(-C, -C); }
    weather(ctx, C, C, lay.wearIn || 0, DR, 57, en, wearOf(D), 1.5 * (lay.wearIn ? 1 : 0.75));
    if (D.openwork && D.openwork !== 'none') openwork(ctx, D, lay);
    const thost = {}; lay.subs.forEach((sb) => { if (sb.transparent) thost[sb.id] = 1; });
    drawFlares(ctx, lay.flares.filter((f) => (f.host === 'dial' || thost[f.host]) && f.icon !== 'datetext'), en, pal);
    cutHoles(ctx, cutOf(lay, seal), pal, glow);
    drawBars(ctx, (lay.bars || {}).dial);
    if (kk !== 1) ctx.restore();
    return { canvas: c, en };
  }
  /* No dial at all (owner, 2026-11-06: the dial is a part, and may be removed): no surface, art,
   * wear or holes -- the movement shows whole. What stands on the dial still draws, on a clear
   * sheet: the scales of its hands, its flares, its bars. */
  function buildNoDial(D, lay, en0, pal, kk) {
    // over the bare movement the print defaults to a light ink, as on a dark dial
    const c = cv(S), ctx = c.getContext('2d'), en = Object.assign({}, en0, { ink: '#ece6d6', dark: 1 });
    if (kk !== 1) { ctx.save(); ctx.translate(C, C); ctx.scale(kk, kk); ctx.translate(-C, -C); }
    const scaleTop = drawScales(ctx, 'dial', lay, en, [], pal, kk);
    scaleTop.applied(ctx);
    const thost = {}; lay.subs.forEach((sb) => { if (sb.transparent) thost[sb.id] = 1; });
    drawFlares(ctx, lay.flares.filter((f) => (f.host === 'dial' || thost[f.host]) && f.icon !== 'datetext'), en, pal);
    drawBars(ctx, (lay.bars || {}).dial);
    if (kk !== 1) ctx.restore();
    scaleTop.finish(ctx);
    return { canvas: c, en };
  }
  /* The dial apertures a dial build cuts: every one (seal false), every one but the sealed
   * value apertures (seal true: the dial as it ships), or every one but the sealed apertures
   * named (seal an array of holes: one row's own, sealed as the plate under its tiles is). */
  const cutOf = (lay, seal) => !seal ? lay.dialHoles : lay.dialHoles.filter((h) => !h.seal || (seal !== true && seal.indexOf(h) < 0));
  function buildDial(D, lay, baseEn, pal, glow, seal, clipR, dynK) {
    const _en = surfaceEn(colorEn(baseEn, D.color), D.surface);
    const kk = dynK == null ? 1 : +dynK;
    if (D.noDial) return buildNoDial(D, lay, _en, pal, kk);
    if (wholeDial(D)) return buildWholeDial(D, lay, _en, pal, glow, seal, clipR, kk);
    if (kk !== 1) return buildDialLens(D, lay, _en, pal, glow, seal, clipR, kk);
    const c = cv(S), ctx = c.getContext('2d'), en = _en;
    surface(ctx, { x: C, y: C, r: DR, style: D.surface || 'enamel', tex: D.texture, weave: { ang: D.weaveAngle, sc: D.weaveScale } }, en, 11, false);
    /* Authored art on the dial face: over the surface material, under every mark the
     * dial prints itself. Everything the user can still add by hand -- chapter print,
     * numerals, applied markers, the perimeter ring -- is drawn after it, and openwork
     * and the aperture punches cut through it, so an art dial reads as a printed dial
     * rather than a picture laid on top. Costs nothing per tick: compose() already
     * blends this one canvas, so the art only changes pixels in a layer that exists. */
    artInDial(ctx, D.sfArt, { x: D.sfX, y: D.sfY, size: D.sfSize, fit: D.sfFit, zoom: D.sfZoom, opacity: D.sfOpacity, clipR: clipR,
      rot: +D.sfRot ? +D.sfRot * Math.PI / 180 : 0, finish: { style: D.surface, tex: D.texture, blend: D.sfFinishBlend, color: D.sfFinishColor, keyColor: D.sfFinishKey, keyTol: D.sfFinishKeyTol, seed: 11, weave: { ang: D.weaveAngle, sc: D.weaveScale } },
      see: { color: D.sfKey, tol: D.sfKeyTol, edge: D.sfKeyEdge } });
    artInDial(ctx, D.mkArt, slotArt(D, 'mk', clipR));   // the markings slot: over the painted surface, under the print
    // the scales of the hands aligned to the dial (owner, 2026-11-06: the dial prints none of its own)
    const scaleTop = drawScales(ctx, 'dial', lay, en, lay.dialHoles, pal);
    weather(ctx, C, C, lay.wearIn || 0, DR, 57, en, wearOf(D), 1.5 * (lay.wearIn ? 1 : 0.75));
    scaleTop.applied(ctx); scaleTop.finish(ctx);
    if (D.openwork && D.openwork !== 'none') openwork(ctx, D, lay);
    // flares hosted on a transparent subdial are carried by the dial, which is the
    // only shipped plane left at that spot once the plate is dropped
    const thost = {}; lay.subs.forEach((sb) => { if (sb.transparent) thost[sb.id] = 1; });
    drawFlares(ctx, lay.flares.filter((f) => (f.host === 'dial' || thost[f.host]) && f.icon !== 'datetext'), en, pal);
    // seal: an opaque date/moon disc covers its aperture, so the shipped dial keeps
    // the surface uncut there. Only genuine openings stay punched -- the seal flag
    // (layout) is set on dial-hosted windows/moons and never on an 'opening'.
    cutHoles(ctx, cutOf(lay, seal), pal, glow);
    drawBars(ctx, (lay.bars || {}).dial);
    return { canvas: c, en };
  }
  /* The dial baked through the opening lens -- dynScale under "no case". The engine's own
   * drawing is eased in to fit inside the ring the guide paints, and the author's uploaded
   * art is not: it is painted at exactly the size and place they left it, the one promise
   * of the option. Every other block here is authored against the full dial circle, so each
   * is drawn through one scale about the centre -- the same push/pop the perimeter ring
   * already uses, extended. Erasures (apertures, openwork) run through the same transform,
   * so they cut the art at the same scaled position as everything else and the movement
   * and data discs under a window stay aligned with it. One canvas, one blend per tick. */
  function buildDialLens(D, lay, en, pal, glow, seal, clipR, kk) {
    const c = cv(S), ctx = c.getContext('2d');
    const lens = () => { ctx.save(); ctx.translate(C, C); ctx.scale(kk, kk); ctx.translate(-C, -C); };
    const unlens = () => { ctx.restore(); };
    lens(); surface(ctx, { x: C, y: C, r: DR, style: D.surface || 'enamel', tex: D.texture, weave: { ang: D.weaveAngle, sc: D.weaveScale } }, en, 11, false); unlens();
    artInDial(ctx, D.sfArt, { x: D.sfX, y: D.sfY, size: D.sfSize, fit: D.sfFit, zoom: D.sfZoom, opacity: D.sfOpacity, clipR: clipR,
      rot: +D.sfRot ? +D.sfRot * Math.PI / 180 : 0, finish: { style: D.surface, tex: D.texture, blend: D.sfFinishBlend, color: D.sfFinishColor, keyColor: D.sfFinishKey, keyTol: D.sfFinishKeyTol, seed: 11, weave: { ang: D.weaveAngle, sc: D.weaveScale } },
      see: { color: D.sfKey, tol: D.sfKeyTol, edge: D.sfKeyEdge } });
    artInDial(ctx, D.mkArt, slotArt(D, 'mk', clipR));   // the markings slot: over the painted surface, under the print
    // the hands' scales through the lens, like everything the engine draws on the dial
    lens();
    const scaleTop = drawScales(ctx, 'dial', lay, en, lay.dialHoles, pal, kk);
    weather(ctx, C, C, lay.wearIn || 0, DR, 57, en, wearOf(D), 1.5 * (lay.wearIn ? 1 : 0.75));
    scaleTop.applied(ctx);
    unlens();
    scaleTop.finish(ctx);   // the masks were filled through the lens: composited at identity, or they land scaled twice
    lens();
    if (D.openwork && D.openwork !== 'none') openwork(ctx, D, lay);
    const thost = {}; lay.subs.forEach((sb) => { if (sb.transparent) thost[sb.id] = 1; });
    drawFlares(ctx, lay.flares.filter((f) => (f.host === 'dial' || thost[f.host]) && f.icon !== 'datetext'), en, pal);
    cutHoles(ctx, cutOf(lay, seal), pal, glow);
    drawBars(ctx, (lay.bars || {}).dial);
    unlens();
    return { canvas: c, en };
  }
  // one canvas per subdial, so list order is stacking order (later covers earlier) and each one's openings only cut itself
  function buildSubdials(D, lay, baseEn, pal, glow, SH) {
    const _ = L(), dialFont = 'auto';
    return lay.subs.map((s, i) => {
      const c = cv(S), ctx = c.getContext('2d');
      const en = surfaceEn(colorEn(baseEn, s.color && s.color !== 'match' ? s.color : D.color), s.style);
      const { x, y, r } = s, k = r / 78.5, holes = lay.subHoles[s.id] || [];
      // No plate at all: no shadow stack, no gradient band, no surface, no rim, no
      // weathering, no print. The canvas stays empty and exportKit drops the layer, so
      // the device pays for the art baked into the dial rather than blending a second
      // full plane over it. The caller keeps the record for handSlots, which still
      // mounts the pointer hand on this centre.
      if (s.transparent) return { id: s.id, canvas: c, en, transparent: true };
      // the plate's outline, grown by g: a disc, or (D43 P5d.2) a slider's rounded bar along its track
      const sl = s.slide, R = sl ? Math.max(sl.hl, sl.hh) : r;
      const outline = (cx, g) => {
        if (!sl) { cx.moveTo(x + r + g, y); cx.arc(x, y, r + g, 0, TAU); return; }
        const m = cx.getTransform(); cx.translate(x, y); cx.rotate(sl.ang); cx.roundRect(-sl.hl - g, -sl.hh - g, 2 * (sl.hl + g), 2 * (sl.hh + g), sl.rad + g); cx.setTransform(m);
      };
      const band = (cx) => { cx.beginPath(); outline(cx, 2.5); if (s.open) { cx.moveTo(x + s.open - 2.5, y); cx.arc(x, y, s.open - 2.5, 0, TAU, true); } };
      // the drop is plate relief, never the moving gate. E2: a face with its own drop casts exactly
      // that (one shadow stack, in this canvas only); one without casts the dial's shared one, the
      // static gate (shRelief) and the shared opacity, as schema 3 drew it
      const own = s.dropDist != null || s.dropBlur != null || s.dropOp != null, ht = s.height, dir = SH ? SH.dir : away(1);
      const dm = own ? (s.dropDist == null ? 1 : s.dropDist) : (SH ? SH.dist : 1) * (1 + (ht > 0 ? +s.drop || 0 : 0));
      const bm = own ? (s.dropBlur == null ? 1 : s.dropBlur) : SH ? SH.blur : 1, om = own ? (s.dropOp == null ? 1 : s.dropOp) : SH ? SH.op * (SH.rel == null ? 1 : SH.rel) : 1;
      if (ht > 0) [[2, 3, 4, 0.8], [8, 13, 20, 0.7], [14, 22, 34, 0.5]].forEach(([ox, oy, b, a]) => {
        const d = Math.hypot(ox, oy) * k * ht * dm;
        ctx.save(); ctx.shadowColor = 'rgba(0,0,0,' + Math.min(1, a * om * Math.min(1, 0.4 + ht * 0.6)) + ')'; ctx.shadowBlur = b * k * Math.max(0.3, ht) * bm; ctx.shadowOffsetX = dir[0] * d; ctx.shadowOffsetY = dir[1] * d;
        band(ctx); ctx.fillStyle = '#000'; ctx.fill(); ctx.restore();
      });
      band(ctx); ctx.fillStyle = _.grad(ctx, x, y, R + 3, pal); ctx.fill();
      ctx.save(); ctx.beginPath(); outline(ctx, 0); if (s.open) ctx.arc(x, y, s.open, 0, TAU, true); ctx.clip();
      surface(ctx, Object.assign({}, s, { r: R, tex: s.tex == null ? D.texture : s.tex, weave: { ang: s.wa == null ? D.weaveAngle : s.wa, sc: s.ws == null ? D.weaveScale : s.ws } }), en, 23 + i * 7, true);
      if (ht < 0) {
        const dd = -ht;
        [[3, 4, 0.75], [9, 14, 0.55]].forEach(([o, b, a]) => {
          const d = o * k * dd * dm;
          ctx.save(); ctx.shadowColor = 'rgba(0,0,0,' + Math.min(1, a * om) + ')'; ctx.shadowBlur = b * k * Math.max(0.4, dd) * bm; ctx.shadowOffsetX = dir[0] * d; ctx.shadowOffsetY = dir[1] * d;
          ctx.beginPath(); ctx.rect(-60, -60, S + 120, S + 120); outline(ctx, 0); ctx.fillStyle = '#000'; ctx.fill('evenodd'); ctx.restore();
        });
      }
      // the face's own hairline rim (a plate's edge, not a scale), then the scales of the hands
      // aligned to it (it prints none of its own, owner 2026-11-06)
      // (it follows the plate: a circle inside a round face, a rounded bar inside a slider's)
      if (s.rim) {
        const kr = Math.min(r, 110) / 46, ins = s.open ? 3 : 4 * kr;
        ctx.save(); inkCtx(ctx, en); if (typeof s.rim === 'string') ctx.strokeStyle = s.rim; ctx.lineWidth = 0.7; ctx.beginPath();
        if (sl) outline(ctx, -Math.min(ins, sl.hh * 0.3)); else ctx.arc(x, y, r - ins, 0, TAU);
        ctx.stroke(); ctx.restore();
      }
      { const sct = drawScales(ctx, s.id, lay, en, holes, pal); sct.applied(ctx); sct.finish(ctx); }
      setFace(dialFont); drawFlares(ctx, lay.flares.filter((f) => f.host === s.id && f.icon !== 'datetext'), en, pal);
      weather(ctx, x, y, s.open || 0, R, 63 + i * 17, en, wearOf(D), 0.6);
      ctx.restore();
      ctx.strokeStyle = 'rgba(0,0,0,.5)'; ctx.lineWidth = 0.8; ctx.beginPath(); outline(ctx, 0); ctx.stroke();
      if (ht < 0 && !sl) { ctx.save(); ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.clip(); ctx.strokeStyle = 'rgba(255,250,235,' + Math.min(0.4, 0.22 * -ht) + ')'; ctx.lineWidth = 1.2; ctx.beginPath(); ctx.arc(x - dir[0] * 1.2, y - dir[1] * 1.2, r, 0, TAU); ctx.stroke(); ctx.restore(); }
      if (s.open) { ctx.beginPath(); ctx.arc(x, y, s.open, 0, TAU); ctx.stroke(); }
      cutHoles(ctx, holes, pal, glow);
      drawBars(ctx, (lay.bars || {})[s.id]);
      return { id: s.id, canvas: c, en };
    });
  }

  // ---------- complication discs (drawn under their host, seen through its aperture)
  /* D43 P5d.3: a wheel at an instant. It turns so the figure it stands at sits under its
   * first cutout (the reference), each figure upright when it is there. Jump holds the
   * whole figure and, with an ease, rolls into the next one over that many ms; smooth
   * creeps through the unit. */
  // a wheel's face, darkened toward an edge in proportion to its curvature: 0 is a flat-cut
  // edge, 1 a strongly rounded one (the light falling off over the turn of the edge)
  function wheelEdge(ctx, r0, r1, edge, inner) {
    if (!(edge > 0)) return;
    const wdt = Math.max(0.8, (r1 - r0) * 0.5 * edge), a = 0.5 * edge;
    const g = ctx.createRadialGradient(0, 0, inner ? r0 : r1 - wdt, 0, 0, inner ? r0 + wdt : r1);
    if (inner) { g.addColorStop(0, 'rgba(0,0,0,' + a + ')'); g.addColorStop(1, 'rgba(0,0,0,0)'); }
    else { g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,' + a + ')'); }
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, r1, 0, TAU); if (r0 > 0) ctx.arc(0, 0, r0, TAU, 0, true); ctx.fill();
  }
  const wheelFontOf = (w, fs) => ({ bold: '700 ', regular: '400 ', italic: 'italic 400 ', bolditalic: 'italic 700 ' }[w.style] || '700 ') + fs.toFixed(1) + 'px ' + ((FONTS[w.font] && FONTS[w.font][1]) || SERIF);
  /* D43 P5d.3: a wheel at an instant. It turns so the figure it stands at sits at its
   * reading point; jump holds the whole figure and, with an ease, rolls into the next one
   * over that many ms; smooth creeps through the unit. P5d.3c: a disc or a ring, its
   * figures at the author's radius, size, face and turn; or a barrel, seen side on, its
   * figures foreshortened and shaded over the drum's curve. */
  /* P5d.3n: a wheel's ticks, as figure positions (i, fractional between figures) and the radial
   * spans each draws. Length 0 fits a tick to the gap between its edge and the figures' reach
   * (w.fe), so moving the figures across the band moves where the ticks may run; `room` is that
   * gap at its narrowest, for the panel to warn when the ticks and figures meet. */
  function wheelTicks(w) {
    const n = w.spec.n, ring = w.form === 'ring' ? w.ri : 0, out = w.r - w.tm, inn = ring + w.tm;
    const roomOut = out - (w.lr + w.fe) - 1.5, roomIn = (w.lr - w.fe) - inn - 1.5;
    const len = (room, minor) => (w.tlen > 0 ? w.tlen : Math.max(3, room * 0.8)) * (minor ? 0.55 : 1);
    const spans = (minor) => w.tpos === 'centre' ? [[w.lr - len(w.fe * 2, minor) / 2, w.lr + len(w.fe * 2, minor) / 2]]
      : [].concat(w.tpos !== 'inner' ? [[out, out - len(roomOut, minor)]] : [], ring && (w.tpos === 'inner' || w.tpos === 'both') ? [[inn, inn + len(roomIn, minor)]] : []);
    const res = [];
    for (let i = 0; i < n; i++) {
      const lab = i % w.every === 0;
      if (w.ticks === 'all' || w.ticks === 'major' || w.ticks === 'both') { if (w.ticks !== 'major' || lab) res.push({ i, major: lab, spans: spans(!lab) }); }
      if (w.ticks === 'between' || w.ticks === 'both') res.push({ i: i + 0.5, major: w.ticks === 'between', spans: spans(w.ticks !== 'between') });
    }
    res.room = w.tpos === 'centre' ? Infinity : Math.min(w.tpos !== 'inner' ? roomOut : Infinity, ring && w.tpos !== 'outer' ? roomIn : Infinity);
    return res;
  }
  // its rim lines: [radius, width], the margin measured from the edge to the line's near side
  function wheelRims(w) {
    const ring = w.form === 'ring' ? w.ri : 0, res = [];
    if (w.rpos !== 'inner') { const r = w.r - w.rm - w.rw / 2; res.push([r, w.rw]); if (w.rim === 'double') res.push([r - w.rgap, w.rw * 0.5]); }
    if (ring && w.rpos !== 'outer') { const r = ring + w.rm + w.rw / 2; res.push([r, w.rw]); if (w.rim === 'double') res.push([r + w.rgap, w.rw * 0.5]); }
    return res;
  }
  function drawWheel(ctx, w, date, en, pal, idxAt) {
    const sp = w.spec, n = sp.n;
    let idx = idxAt != null ? idxAt : sp.at(date);
    if (idxAt == null && !w.smooth) {
      // a jump stands on its figure, and with an ease rolls in from the last one over that many ms
      const i0 = sp.held(date), since = sp.since(date);
      if (w.ease > 0 && since < w.ease) { const prev = sp.held(new Date(date.getTime() - since - 1)), q = since / w.ease, d = (((i0 - prev) % n) + n) % n;
        idx = prev + d * q * q * (3 - 2 * q); } else idx = i0;
    }
    const ref = w.read, dark = w.bg ? false : !!en.dark;
    if (sp.moon) {
      // two moons on a sky, half a turn a lunation, read through a moon cutout's humps (the classic moonphase)
      ctx.save(); if (w.fill) { ctx.fillStyle = w.fill; ctx.beginPath(); ctx.arc(w.x, w.y, w.r, 0, TAU); ctx.fill(); }
      else moonDisc(ctx, w.x, w.y, w.r, (w.dir * idx) / 30, pal || {}, w.seed, ref, w.mstyle || 'classic', w.msize, w.mpos);
      ctx.restore(); return;
    }
    const bg = w.bg && w.bg !== 'auto' ? w.bg : dark ? '#1b1916' : '#f2ecdd', ink = w.ink && w.ink !== 'auto' ? w.ink : dark ? '#ecdfbf' : '#18120b';
    ctx.save(); ctx.translate(w.x, w.y);
    if (w.form === 'barrel') {
      // a drum seen side on, its axis across: the figure at the front reads flat, the ones
      // rolling over the top and under the bottom shrink by the cosine and fall into shadow
      const R = w.r, L = w.len; ctx.rotate(w.trot);
      // the shading over the curve: drawn over the flat fill too, so the bake's two fill renders
      // fold it into the still cover above a drum (the orb rolls the figures, the cover shades them)
      const shade = () => {
        const k = 0.25 + 0.6 * w.edge, g = ctx.createLinearGradient(0, -R, 0, R);
        g.addColorStop(0, 'rgba(0,0,0,' + k + ')'); g.addColorStop(0.3, 'rgba(0,0,0,0)'); g.addColorStop(0.5, 'rgba(255,255,255,' + (0.08 * w.edge) + ')');
        g.addColorStop(0.7, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,' + k + ')');
        ctx.fillStyle = g; ctx.fillRect(-L / 2, -R, L, 2 * R);
      };
      if (w.fill) { ctx.fillStyle = w.fill; ctx.fillRect(-L / 2, -R, L, 2 * R); shade(); ctx.restore(); return; }
      ctx.fillStyle = bg; ctx.fillRect(-L / 2, -R, L, 2 * R);
      ctx.font = wheelFontOf(w, w.fs); ctx.fillStyle = ink; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.save(); ctx.beginPath(); ctx.rect(-L / 2, -R, L, 2 * R); ctx.clip();
      for (let i = 0; i < n; i++) {
        let ph = ((i - idx) * TAU) / n; ph = ((ph + Math.PI) % TAU + TAU) % TAU - Math.PI;
        if (Math.abs(ph) >= Math.PI / 2) continue;
        const l = sp.lab(i); if (!l) continue;
        // a figure off the front is a glimpse of the drum rolling, not a reading: the legibility
        // audit (the selftest's context stub) reads _glimpse and holds only the front one to the floor
        ctx.save(); ctx._glimpse = Math.abs(ph) > Math.PI / n; ctx.translate(0, w.dir * R * Math.sin(ph)); ctx.scale(1, Math.max(0.02, Math.cos(ph))); ctx.fillText(l, 0, w.fs * 0.05); ctx._glimpse = false; ctx.restore();
      }
      ctx.restore();
      shade();
      ctx.restore(); return;
    }
    const ring = w.form === 'ring' ? w.ri : 0, rot = ref - (w.dir * idx * TAU) / n;
    const body = (x) => { x.beginPath(); x.arc(0, 0, w.r, 0, TAU); if (ring) x.arc(0, 0, ring, TAU, 0, true); };
    if (w.fill) { ctx.fillStyle = w.fill; body(ctx); ctx.fill('evenodd'); ctx.restore(); return; }
    ctx.fillStyle = bg; body(ctx); ctx.fill('evenodd');
    // the face's finish: a soft radial gradient, or sunray lines turned with the wheel
    if (w.finish === 'gradient') { const g = ctx.createRadialGradient(0, 0, ring, 0, 0, w.r); g.addColorStop(0, 'rgba(255,255,255,.14)'); g.addColorStop(1, 'rgba(0,0,0,.18)'); ctx.fillStyle = g; body(ctx); ctx.fill('evenodd'); }
    if (w.finish === 'sunray') { ctx.save(); body(ctx); ctx.clip('evenodd'); ctx.lineWidth = 0.6; for (let i = 0; i < 180; i++) { const a = rot + (i * TAU) / 180; ctx.strokeStyle = i % 2 ? 'rgba(255,255,255,.07)' : 'rgba(0,0,0,.07)'; ctx.beginPath(); ctx.moveTo(Math.sin(a) * ring, -Math.cos(a) * ring); ctx.lineTo(Math.sin(a) * w.r, -Math.cos(a) * w.r); ctx.stroke(); } ctx.restore(); }
    wheelEdge(ctx, ring, w.r, w.edge, false); if (ring) wheelEdge(ctx, ring, w.r, w.edge, true);
    const acc = w.accent || ink;
    // ticks at the figures (labelled, every one) and/or between them, across the band where the author stands them
    if (w.ticks !== 'none') {
      const tk = wheelTicks(w);
      tk.forEach((t) => {
        const a = rot + (w.dir * t.i * TAU) / n;
        ctx.strokeStyle = t.major ? acc : ink; ctx.globalAlpha = t.major ? 1 : 0.55; ctx.lineWidth = t.major ? w.tw : w.tw * 0.5;
        t.spans.forEach(([ra, rb]) => { ctx.beginPath(); ctx.moveTo(Math.sin(a) * ra, -Math.cos(a) * ra); ctx.lineTo(Math.sin(a) * rb, -Math.cos(a) * rb); ctx.stroke(); });
      });
      ctx.globalAlpha = 1;
    }
    // a rim line (or two) in from an edge, in the accent; a double's second line lies further in
    if (w.rim !== 'none') {
      ctx.strokeStyle = acc;
      wheelRims(w).forEach(([r, lw]) => { ctx.lineWidth = lw; ctx.beginPath(); ctx.arc(0, 0, r, 0, TAU); ctx.stroke(); });
    }
    ctx.font = wheelFontOf(w, w.fs); ctx.fillStyle = ink; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    for (let i = 0; i < n; i++) {
      const a = rot + (w.dir * i * TAU) / n, l = i % w.every === 0 ? sp.lab(i) : ''; if (!l) continue;
      // upright where the wheel reads, or along the ring (tops to the rim or to the centre); then the author's turn
      const turn = (w.fang != null ? a + w.fang : a - ref) + w.trot;
      ctx.save(); ctx.translate(Math.sin(a) * w.lr, -Math.cos(a) * w.lr); ctx.rotate(turn); ctx.fillText(l, 0, w.fs * 0.05); ctx.restore();
    }
    ctx.restore();
  }
  // the bar across two joined cutouts: a strip of frame metal standing on the face
  function drawBars(ctx, bars) {
    (bars || []).forEach((b) => {
      const g = ctx.createLinearGradient(b.x - 2, 0, b.x + 2, 0); g.addColorStop(0, '#6d5524'); g.addColorStop(0.5, '#e7c97e'); g.addColorStop(1, '#6d5524');
      ctx.fillStyle = b.fc && FRAME_PALS[b.fc] ? FRAME_PALS[b.fc].mid || g : g; ctx.fillRect(b.x - 1.6, b.y - b.h / 2, 3.2, b.h);
    });
  }
  function drawComp(ctx, c, date, en, pal, seed, ph) {
    const h = c.hole;
    if (c.type === 'moon') {
      const p = ph == null ? moonShown(date) : ph;
      if (!ROUND_MOON[c.style]) return moonDisc(ctx, h.x, h.y, h.a, p, pal, seed, h.rot, c.style);
      // a rendered moon turns its terminator by its Rotation (the lit limb faces where the author sets it)
      if (!c.rrot) return moonRound(ctx, h.x, h.y, h.r, p, c.style, en, seed, c);
      ctx.save(); ctx.translate(h.x, h.y); ctx.rotate(c.rrot); ctx.translate(-h.x, -h.y); moonRound(ctx, h.x, h.y, h.r, p, c.style, en, seed, c); ctx.restore(); return;
    }
    const v = c.blank ? '' : c.type === 'custom' ? fmtDate(c.fmt, date, c.fcase) : c.type === 'date' ? String(date.getDate()) : c.type === 'day' ? DAYS[date.getDay()] : MONTHS[date.getMonth()];
    const k = c.k || 1, round = h.kind === 'circle';
    /* One measure for the aperture, shared with the kit's textKits crop: a rect states
     * w/h, a circle or an oval carries radii. Reading h.w on a round window yields NaN,
     * and the oval's independent vertical radius is what lets a window be taller than it
     * is wide and still show its whole date. */
    const he = holeExtents(h);
    const w = he[0] + 10 * k, hh = he[1] + 10 * k, dark = c.disc === 'dark' || (c.disc !== 'light' && !!en.dark);
    ctx.save(); ctx.translate(h.x, h.y); ctx.rotate(round ? 0 : (h.rot || 0));
    // A round window clips its disc to the aperture, so the disc, the inner shadow
    // and the glyph all stop at the circle instead of squaring off outside it.
    if (round) { ctx.beginPath(); if (h.ry != null && h.ry !== h.r) ctx.ellipse(0, 0, w / 2, hh / 2, 0, 0, TAU); else ctx.arc(0, 0, w / 2, 0, TAU); ctx.clip(); }
    ctx.fillStyle = c.dc && c.dc !== 'auto' ? c.dc : dark ? '#1b1916' : '#f2ecdd'; ctx.fillRect(-w / 2, -hh / 2, w, hh);
    const g = ctx.createLinearGradient(0, -hh / 2, 0, hh / 2);
    g.addColorStop(0, 'rgba(0,0,0,.22)'); g.addColorStop(0.35, 'rgba(0,0,0,0)'); g.addColorStop(0.65, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.22)');
    ctx.fillStyle = g; ctx.fillRect(-w / 2, -hh / 2, w, hh);
    ctx.fillStyle = c.tc && c.tc !== 'auto' ? c.tc : dark ? '#ecdfbf' : '#18120b'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.font = winFont(c, k);
    if ('letterSpacing' in ctx) ctx.letterSpacing = c.type === 'date' ? '0px' : 1.5 * k + 'px';
    ctx.fillText(v, c.type === 'date' ? 0 : 0.75 * k, k);
    if ('letterSpacing' in ctx) ctx.letterSpacing = '0px';
    ctx.restore();
  }
  const MOON_LOOK = {
    classic: (pal) => ({ sky: ['#2c4486', '#0b1431'], star: '255,226,150', moon: [pal.hi, pal.mid, pal.lo], crater: 'rgba(80,50,15,.22)', stars: 46 }),
    silver: () => ({ sky: ['#24365c', '#070b16'], star: '232,238,248', moon: ['#ffffff', '#c9cfd8', '#6d7582'], crater: 'rgba(40,46,58,.2)', stars: 60 }),
    black: (pal) => ({ sky: ['#232120', '#040404'], star: '255,236,190', moon: [pal.hi, pal.mid, pal.lo], crater: 'rgba(60,40,12,.25)', stars: 24 }),
  };
  // mk: the moons' radius as a fraction of the disc's (0.33 the classic); mr: how far out they ride (0.5)
  function moonDisc(ctx, x, y0, a, p, pal, seed, rot, style, mk, mr) {
    const _ = L(), R = a * 0.98, rng = _.rng(seed * 13 + 5), lk = (MOON_LOOK[style] || MOON_LOOK.classic)(pal);
    ctx.save(); ctx.translate(x, y0); ctx.rotate((rot || 0) + p * Math.PI);
    let g = ctx.createRadialGradient(0, -a * 0.3, a * 0.1, 0, 0, R);
    g.addColorStop(0, lk.sky[0]); g.addColorStop(1, lk.sky[1]);
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, R, 0, TAU); ctx.fill();
    for (let i = 0; i < lk.stars; i++) {
      const an = rng() * TAU, d = Math.sqrt(rng()) * R * 0.97, q = P(0, 0, d, an), sr = 0.5 + Math.pow(rng(), 3) * 1.6;
      ctx.fillStyle = 'rgba(' + lk.star + ',' + (0.55 + rng() * 0.45) + ')';
      ctx.beginPath();
      for (let j = 0; j < 8; j++) { const rr = j % 2 ? sr * 0.35 : sr * 1.4, aa = (j / 8) * TAU; j ? ctx.lineTo(q[0] + Math.cos(aa) * rr, q[1] + Math.sin(aa) * rr) : ctx.moveTo(q[0] + rr, q[1]); }
      ctx.closePath(); ctx.fill();
    }
    const m = a * (mk || 0.33);
    [-Math.PI, 0].forEach((an, j) => {
      const q = P(0, 0, a * (mr || 0.5), an);
      ctx.save(); ctx.shadowColor = 'rgba(0,0,0,.5)'; ctx.shadowBlur = 2; ctx.shadowOffsetY = 1;
      g = ctx.createRadialGradient(q[0] - m * 0.35, q[1] - m * 0.35, m * 0.1, q[0], q[1], m);
      g.addColorStop(0, lk.moon[0]); g.addColorStop(0.6, lk.moon[1]); g.addColorStop(1, lk.moon[2]);
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(q[0], q[1], m, 0, TAU); ctx.fill(); ctx.restore();
      const r2 = _.rng(seed + j * 31);
      for (let i = 0; i < 7; i++) {
        const ca = r2() * TAU, cd = Math.sqrt(r2()) * m * 0.7, cr = m * (0.08 + r2() * 0.16), cq = P(q[0], q[1], cd, ca);
        ctx.fillStyle = lk.crater; ctx.beginPath(); ctx.arc(cq[0], cq[1], cr, 0, TAU); ctx.fill();
      }
    });
    ctx.restore();
  }

  // round moon apertures: the phase is drawn as a real terminator (lit limb + ellipse), not a turning disc
  function moonRound(ctx, x, y, r, p, style, en, seed, c) {
    const ok = (v) => v && v !== 'auto', mc = c && ok(c.mc) ? c.mc : null, mc2 = c && ok(c.mc2) ? c.mc2 : null, mbg = c && ok(c.mbg) ? c.mbg : null;
    const R0 = r + 6, rr = r * (style === 'graphic' ? 0.74 : 0.8), rng = L().rng(seed * 17 + 3);
    const lit = () => {
      const k = Math.cos(p * TAU), rx = Math.max(0.01, rr * Math.abs(k));
      ctx.beginPath();
      if (p < 0.5) { ctx.arc(x, y, rr, -Math.PI / 2, Math.PI / 2, false); ctx.ellipse(x, y, rx, rr, 0, Math.PI / 2, k > 0 ? -Math.PI / 2 : Math.PI * 1.5, k > 0); }
      else { ctx.arc(x, y, rr, Math.PI / 2, Math.PI * 1.5, false); ctx.ellipse(x, y, rx, rr, 0, Math.PI * 1.5, k > 0 ? Math.PI / 2 : Math.PI * 2.5, k > 0); }
      ctx.closePath();
    };
    const disc = (rad) => { ctx.beginPath(); ctx.arc(x, y, rad, 0, TAU); };
    ctx.save();
    if (style === 'graphic') ctx.fillStyle = en.a;
    else { const g = ctx.createRadialGradient(x, y - r * 0.3, r * 0.1, x, y, R0); g.addColorStop(0, style === 'neon' ? '#1c0634' : '#18223e'); g.addColorStop(1, style === 'neon' ? '#05010b' : '#020309'); ctx.fillStyle = g; }
    disc(R0); ctx.fill();
    if (style !== 'graphic') for (let i = 0; i < 34; i++) { const a = rng() * TAU, d = Math.sqrt(rng()) * R0; ctx.fillStyle = 'rgba(255,255,255,' + (0.25 + rng() * 0.65) + ')'; disc(0.35 + rng() * 0.8); ctx.save(); ctx.translate(Math.cos(a) * d, Math.sin(a) * d); ctx.beginPath(); ctx.arc(x, y, 0.35 + rng() * 0.8, 0, TAU); ctx.fill(); ctx.restore(); }
    if (style === 'sphere') {
      ctx.fillStyle = '#1e2128'; disc(rr); ctx.fill(); ctx.fillStyle = 'rgba(120,140,175,.14)'; ctx.fill();
      ctx.save(); lit(); ctx.clip();
      const g = ctx.createRadialGradient(x - rr * 0.25, y - rr * 0.3, rr * 0.1, x, y, rr);
      g.addColorStop(0, '#fbf8ef'); g.addColorStop(0.6, '#d6d1c4'); g.addColorStop(1, '#8c877c');
      ctx.fillStyle = g; ctx.fillRect(x - rr, y - rr, 2 * rr, 2 * rr); ctx.restore();
      ctx.save(); disc(rr); ctx.clip();
      for (let i = 0; i < 7; i++) { const a = rng() * TAU, d = Math.sqrt(rng()) * rr * 0.7, cx = x + Math.cos(a) * d, cy = y + Math.sin(a) * d, sr = rr * (0.18 + rng() * 0.28); const q = ctx.createRadialGradient(cx, cy, 0, cx, cy, sr); q.addColorStop(0, 'rgba(70,72,84,.32)'); q.addColorStop(1, 'rgba(70,72,84,0)'); ctx.fillStyle = q; ctx.fillRect(cx - sr, cy - sr, 2 * sr, 2 * sr); }
      for (let i = 0; i < 26; i++) { const a = rng() * TAU, d = Math.sqrt(rng()) * rr * 0.92, cx = x + Math.cos(a) * d, cy = y + Math.sin(a) * d, cr = 0.6 + Math.pow(rng(), 2) * rr * 0.12; ctx.lineWidth = 0.6; ctx.strokeStyle = 'rgba(0,0,0,.2)'; ctx.beginPath(); ctx.arc(cx + 0.3, cy + 0.3, cr, 0, TAU); ctx.stroke(); ctx.strokeStyle = 'rgba(255,255,255,.18)'; ctx.beginPath(); ctx.arc(cx - 0.3, cy - 0.3, cr, Math.PI, Math.PI * 1.6); ctx.stroke(); }
      const lg = ctx.createRadialGradient(x, y, rr * 0.65, x, y, rr); lg.addColorStop(0, 'rgba(0,0,0,0)'); lg.addColorStop(1, 'rgba(0,0,0,.38)');
      ctx.fillStyle = lg; ctx.fillRect(x - rr, y - rr, 2 * rr, 2 * rr); ctx.restore();
    } else if (style === 'graphic') {
      if (mbg) { ctx.fillStyle = mbg; disc(rr); ctx.fill(); }
      ctx.fillStyle = mc || en.ink; ctx.globalAlpha = 0.9; lit(); ctx.fill(); ctx.globalAlpha = 1;
      ctx.lineWidth = 1.4; ctx.strokeStyle = mc2 || mc || en.ink; disc(rr); ctx.stroke();
    } else {
      const A1 = mc || '#ff2bd6', A2 = mc2 || '#22e6ff';
      ctx.fillStyle = mbg || '#12061f'; disc(rr); ctx.fill();
      ctx.save(); ctx.shadowColor = A1; ctx.shadowBlur = 14; lit();
      const g = ctx.createLinearGradient(x - rr, y - rr, x + rr, y + rr); g.addColorStop(0, A1); g.addColorStop(1, A2);
      ctx.fillStyle = g; ctx.fill(); ctx.restore();
      ctx.save(); ctx.globalAlpha = 0.65; ctx.lineWidth = 1; ctx.strokeStyle = A2; disc(rr + 3); ctx.stroke(); ctx.restore();
    }
    ctx.restore();
  }

  // ---------- lighting, glass, case
  const CASE_METALS = {
    brass: ['#2c1d0b', '#9c7434', '#f0d79a', '#7d5a24', '#120c05'],
    copper: ['#2a1208', '#9a5232', '#f2b48c', '#7a3a1e', '#140704'],
    gunmetal: ['#0e1012', '#4f555c', '#c9ced4', '#3a3f45', '#060708'],
    steel: ['#202326', '#8b9198', '#f4f6f8', '#6c7178', '#0c0d0e'],
    rose: ['#2a1410', '#a8705e', '#f6cbb6', '#8a5444', '#140806'],
    green: ['#021a0c', '#0f6b34', '#5ccf86', '#0c4f26', '#010904'],
  };
  const CASE_STYLES = { polished: 'Polished', stepped: 'Stepped', coin: 'Coin edge', riveted: 'Riveted', insert: 'Enamel insert', mariner: 'Mariner bezel', scallop: 'Diver bezel · scalloped', tachy: 'Tachymetre', none: 'None' };
  /* The radius the case leaves open, in dial px, and the one place it is worked out.
   * A bezel style owns a fixed opening; "none" hands the number to the author, because
   * the metal that would have defined it is already baked into the device and only its
   * inner edge is known. Everything that has to respect the case -- the glass, the
   * vignette, and the ring the author draws against on the stage -- reads this instead of
   * re-deriving it from the style name. It draws nothing itself and it does NOT decide how
   * big the face is: see faceScale, dynScale and artClipR. */
  const CASE_OPEN_DEFAULT = 221.5, CASE_OPEN_MIN = 90, CASE_OPEN_MAX = 233;
  function caseOpenR(o) {
    const st = o && o.caseStyle, v = o && o.caseOpen;
    if (BEZEL[st]) return BEZEL_IN;
    if (st !== 'none') return CASE_OPEN_DEFAULT;
    const r = +v;
    return Math.min(CASE_OPEN_MAX, Math.max(CASE_OPEN_MIN, isFinite(r) && r > 0 ? r : CASE_OPEN_DEFAULT));
  }
  /* How far the whole face is scaled about the centre, and it is NOT a second reading of
   * the opening. The exported layers are baked through this number (see the kit's bake()),
   * so it decides what the device shows, not merely what the composer previews. Under a
   * composer-drawn case that is the point: the metal covers the rim, so the print and the
   * hands are eased in to stay visible under it, and each style owns one fixed opening to
   * do that with. Under "none" the number is the author's, dragged about with a slider --
   * and a slider that resampled the dial would resample the artwork they uploaded along
   * with it, so a graphic positioned against the real dial would leave it the moment the
   * opening moved. There the option draws nothing at all (see buildOuter) and clips nothing
   * (see artClipR); what it still does is hand the drawn content to dynScale below. */
  function faceScale(o) {
    if (o && o.caseStyle === 'none') return 1;
    const r = caseOpenR(o);
    return r < DR ? r / DR : 1;
  }
  /* How far the engine-drawn content is eased in under "no case", and the one number the
   * opening slider still moves. A drawn case shrinks the whole face (author's art included)
   * through faceScale, because the metal covers the rim and the art is clipped to the dial
   * circle anyway. Under "none" the author's own image carries the device's metal, so it is
   * the one thing the opening may not resample: it is blended at authored size (see the
   * split build in buildDial and the bgL pass in compose), while everything the composer
   * draws -- hands, chapter print, complications, subdials, train, glass -- is turned
   * through this scale about the centre and so lands inside the ring the guide paints. */
  function dynScale(o) {
    if (!o || o.caseStyle !== 'none') return 1;
    const r = caseOpenR(o);
    return r < DR ? r / DR : 1;
  }
  /* How far the author's own uploaded art may reach, and it follows the same fork as
   * faceScale for the same reason: both limits exist to keep content under metal that the
   * composer is drawing. Under a bezel style that is true -- the metal covers the rim, so
   * art is clipped to the dial circle and the print is eased in. Under "none" there is no
   * metal of ours at all, and the author's image is the one that carries the device's case.
   * Clipping it there would cut their bezel off at the dial circle and paint a black ring
   * into the gap, which is the opposite of what the option promises. So the clip opens to
   * the panel's half-diagonal and their pixels say where the watch ends. */
  const PANEL_R = Math.ceil(C * Math.SQRT2);
  function artClipR(o) { return o && o.caseStyle === 'none' ? PANEL_R : DR; }
  const GLASS_STYLES = { domed: 'Domed', flat: 'Flat sapphire', box: 'Box acrylic', none: 'No glass' };

  // all glass and case art is authored for light from the upper left, then turned to the outer-light direction
  /* What lies in the glass, the layer the orb already draws over everything (schema 5, v1.9.5;
   * docs/specs/clock-bench-prototypes.md 2 and 3). Both are pixels of the glass plane: a dial with
   * a glass or case pays nothing more per frame; one with neither gains the glass row.
   *  - CRT screen lines, design.crt { strength 0-1, spacing 2-8 px, weight 0.5-3 px }: dark rows
   *    across the dial at y = phase + k * spacing, clipped to a circle of radius `edge` about the
   *    centre (default 233, the whole round glass), under the overlay unless `over`.
   *  - The glass overlay, design.glare { art, mode, opacity, scale, rotate, x, y, edge }: a
   *    picture, Orb Studio's glass photo semantics (theme-forge.ts drawOverlay): cover-fitted to
   *    the 466 px screen times `scale`, turned `rotate` degrees and moved x/y px from the centre,
   *    clipped to `edge`, laid at `opacity`. mode 'light' is Orb Studio's Light only (lightOnly:
   *    each texel's brightest channel becomes its alpha and the colour is pushed to full, so it can
   *    only brighten); 'asis' is the picture with its own alpha; 'luma' is schema 4's light (white,
   *    alpha from luminance x opacity), which the 4 -> 5 step keeps for designs made with it.
   * The 4 -> 5 step writes edge 222, phase and scale so a schema-4 design draws its old pixels. */
  const GLASS_EDGE = C, GLASS_MOVE = 200, GLARE_SCALE = [0.1, 2.5];
  function lightOnly(d) {
    for (let i = 0; i < d.length; i += 4) {
      const m = Math.max(d[i], d[i + 1], d[i + 2]);
      if (m === 0) { d[i + 3] = 0; continue; }
      const k = 255 / m;
      d[i] = Math.min(255, Math.round(d[i] * k)); d[i + 1] = Math.min(255, Math.round(d[i + 1] * k)); d[i + 2] = Math.min(255, Math.round(d[i + 2] * k));
      d[i + 3] = Math.round((d[i + 3] * m) / 255);
    }
  }
  const edgeOf = (v) => (v == null || !isFinite(+v) ? GLASS_EDGE : Math.max(1, Math.min(GLASS_EDGE, +v)));
  function glareLayer(gl) {
    const op = gl.opacity == null ? 0.5 : +gl.opacity;
    // the cover box: S x scale, an exact whole number kept whole so the 4 -> 5 step's 442 is 442
    const sc = gl.scale == null ? 1 : Math.max(GLARE_SCALE[0], Math.min(GLARE_SCALE[1], +gl.scale || 1)), raw = S * sc, cov = Math.abs(raw - Math.round(raw)) < 1e-6 ? Math.round(raw) : raw;
    // a look drawn in code is drawn at the cover box's own size, so it is never resampled up
    const a = GLASS_GEN[gl.gen] ? glassGen(gl.gen, gl.seed, cov) : assetGet(gl.art), w = a.w, h = a.h;
    const k = Math.max(cov / w, cov / h), dw = w * k, dh = h * k, rot = +gl.rotate || 0, gx = +gl.x || 0, gy = +gl.y || 0;
    const t = cv(S), tx = t.getContext('2d'); tx.imageSmoothingQuality = 'high';
    if (!rot && !gx && !gy) tx.drawImage(a.el, C - dw / 2, C - dh / 2, dw, dh);
    else { tx.translate(C + gx, C + gy); tx.rotate(rot * Math.PI / 180); tx.drawImage(a.el, -dw / 2, -dh / 2, dw, dh); tx.setTransform(1, 0, 0, 1, 0, 0); }
    if (gl.mode === 'asis') return { canvas: t, alpha: op };
    let id = null; try { id = tx.getImageData(0, 0, S, S); } catch (e) { id = null; }
    if (!id) return null;
    const d = id.data;
    if (gl.mode === 'luma') { for (let i = 0; i < d.length; i += 4) { const l = (0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2]) / 255; d[i] = d[i + 1] = d[i + 2] = 255; d[i + 3] = Math.round(d[i + 3] * l * op); } tx.putImageData(id, 0, 0); return { canvas: t, alpha: 1 }; }
    lightOnly(d); tx.putImageData(id, 0, 0);
    return { canvas: t, alpha: op };
  }
  /* Glass drawn in code (owner, 2026-11-28: "eliminate all non-generative assets from the app"):
   * design.glare.gen names a look below in place of design.glare.art, and design.glare.seed (a
   * whole number, 1 when absent) makes its random choices, so one design draws the same glass in
   * every bake, editor, site and Orb Manager. The look is drawn as the picture it replaces would be:
   * a 1024-unit square (the stock photos' own frame, centre 512) at the size the cover box lays it,
   * so opacity, scale, rotate, x, y, edge and the blend mean exactly what they mean for the photo.
   *  - room: the default Orb Studio glare. A window and the room behind it reflected in a domed
   *    crystal on black, laid as Light only: the window's panes curving round the upper left rim,
   *    a fainter second window upper right, the dome's soft inner ring, and the crystal's rim.
   *  - cracked / cracked-top: broken glass with its own alpha, laid as it is. An impact, the cracks
   *    radiating from it (some running clean across the dial) with ring cracks between them,
   *    shattered chips at the core, a smaller second impact, a haze that thickens to the rim and
   *    follows the cracks, and rust at the rim. cracked strikes the upper left (the cracked-1
   *    photo), cracked-top above the centre on the right (cracked-2).
   * Drawn once per look, seed and size, and the canvas kept (glassGen; `fresh` draws it anew, for
   * the suite), so a design pays the draw when its face is built, never per frame. */
  const GLASS_GEN = {
    room: { mode: 'light' },
    cracked: { mode: 'asis', hits: [[290, 370, 1], [830, 742, 0.36]] },
    'cracked-top': { mode: 'asis', hits: [[652, 290, 1], [287, 822, 0.38]] },
  };
  const GLASS_SEED_MAX = 999999, GEN_KEEP = 8, genCache = new Map();
  const seedOf = (v) => (v == null || !isFinite(+v) ? 1 : Math.max(1, Math.min(GLASS_SEED_MAX, Math.round(+v))));
  function glassGen(gen, seed, side, fresh) {
    const sd = seedOf(seed), n = Math.max(16, Math.ceil(side)), key = gen + '|' + sd + '|' + n;
    if (!fresh && genCache.has(key)) return genCache.get(key);
    const c = cv(n), x = c.getContext('2d'), u = n / 1024, rnd = L().rng(sd * 7919 + (gen === 'room' ? 11 : gen === 'cracked' ? 23 : 37));
    x.setTransform(u, 0, 0, u, 0, 0);
    if (gen === 'room') genRoom(x, u, rnd); else genCracked(x, u, rnd, GLASS_GEN[gen].hits);
    x.setTransform(1, 0, 0, 1, 0, 0); x.filter = 'none'; x.globalAlpha = 1; x.globalCompositeOperation = 'source-over';
    const rec = { el: c, w: n, h: n };
    genCache.set(key, rec);
    if (genCache.size > GEN_KEEP) genCache.delete(genCache.keys().next().value);
    return rec;
  }
  // a layer the size of the look's canvas, in the same 1024-unit frame, drawn back blurred
  function genLayer(x, u, blur, fn, op) {
    const n = x.canvas.width, t = cv(n), tx = t.getContext('2d');
    tx.setTransform(u, 0, 0, u, 0, 0); fn(tx);
    x.save(); x.setTransform(1, 0, 0, 1, 0, 0);
    if (op) x.globalCompositeOperation = op;
    x.filter = blur > 0 ? 'blur(' + (blur * u).toFixed(2) + 'px)' : 'none';
    x.drawImage(t, 0, 0); x.restore();
  }
  // a band along an arc about (512, 512): radius r, width w, from a0 to a1 degrees, its light
  // rising and falling along the way (env), drawn as short strokes so the ends fade
  function arcBand(x, r, w, a0, a1, col, peak, env) {
    const N = Math.max(8, Math.ceil(Math.abs(a1 - a0) / 2)), da = (a1 - a0) / N;
    x.lineWidth = w; x.lineCap = 'butt'; x.strokeStyle = col;
    for (let i = 0; i < N; i++) {
      const t = (i + 0.5) / N, k = env ? env(t) : Math.pow(Math.sin(Math.PI * t), 0.8);
      x.globalAlpha = Math.max(0, Math.min(1, peak * k));
      x.beginPath(); x.arc(512, 512, r, rad(a0 + i * da), rad(a0 + (i + 1) * da + da * 0.15)); x.stroke();
    }
    x.globalAlpha = 1;
  }
  // a pane of the window: the ring sector r0..r1, a0..a1 degrees, filled
  function pane(x, r0, r1, a0, a1, col, al) {
    x.globalAlpha = al; x.fillStyle = col; x.beginPath();
    x.arc(512, 512, r1, rad(a0), rad(a1)); x.arc(512, 512, r0, rad(a1), rad(a0), true); x.closePath(); x.fill(); x.globalAlpha = 1;
  }
  function genRoom(x, u, rnd) {
    const j = (s) => (rnd() - 0.5) * 2 * s;
    x.fillStyle = '#000'; x.fillRect(0, 0, 1024, 1024);
    // the dome's soft inner ring: the room's dark walls, lit a little left and right
    genLayer(x, u, 34, (t) => {
      arcBand(t, 320, 90, 140 + j(6), 262 + j(6), 'rgb(200,200,205)', 0.12);
      arcBand(t, 330, 90, -60 + j(6), 60 + j(6), 'rgb(200,198,195)', 0.12);
      // the bubble's own inner curve, a C round the right of the dome
      arcBand(t, 352, 34, -70 + j(5), 75 + j(5), 'rgb(210,206,200)', 0.16);
      arcBand(t, 340, 30, 115 + j(5), 165 + j(5), 'rgb(205,200,195)', 0.10);
      arcBand(t, 300, 70, 270 + j(5), 340 + j(5), 'rgb(190,180,170)', 0.09);
    }, 'lighter');
    // the dome's edge: a soft glow inside the rim all round, stronger on the right and the top
    genLayer(x, u, 16, (t) => {
      arcBand(t, 408, 64, 0, 360, 'rgb(200,200,205)', 0.09, () => 1);
      arcBand(t, 428, 28, 0, 360, 'rgb(205,205,210)', 0.09, () => 1);
      arcBand(t, 405, 60, 272 + j(4), 392 + j(4), 'rgb(215,205,195)', 0.13);
    }, 'lighter');
    // the main window, upper left: tall panes round the rim, warm low and cool high, with the
    // frame's bars dark between them and a second row of panes fainter inside
    const W = [[176, 191, 380, 440, 'rgb(232,176,124)', 0.8], [193, 207, 370, 441, 'rgb(240,190,142)', 1], [209, 223, 368, 441, 'rgb(242,214,184)', 0.95], [225, 238, 378, 442, 'rgb(214,224,240)', 0.85], [240, 250, 394, 442, 'rgb(196,206,222)', 0.55], [252, 258, 412, 442, 'rgb(180,186,196)', 0.25]];
    genLayer(x, u, 6.5, (t) => {
      W.forEach((p) => { const s = j(1.5), b = 0.84 + j(0.08); pane(t, p[2] + j(4), p[3], p[0] + s, p[1] + s, p[4], p[5] * b); });
      // the transom: a dark line across the panes
      t.globalCompositeOperation = 'destination-out';
      arcBand(t, 404 + j(4), 6, 172, 262, '#000', 0.7, () => 1);
      // the room's own lines across the window, slanting as the dome bends them
      t.lineCap = 'round'; t.strokeStyle = '#000';
      for (let i = 0; i < 3; i++) {
        const a = rad(186 + i * 22 + j(4)), r0 = 360, r1 = 450, tw = 0.35 + j(0.1);
        t.globalAlpha = 0.55; t.lineWidth = 5 + j(1.5); t.beginPath();
        t.moveTo(512 + Math.cos(a) * r0, 512 + Math.sin(a) * r0); t.lineTo(512 + Math.cos(a + tw * 0.25) * r1, 512 + Math.sin(a + tw * 0.25) * r1); t.stroke();
      }
      t.globalAlpha = 1;
      t.globalCompositeOperation = 'source-over';
      pane(t, 322, 360, 196 + j(2), 214 + j(2), 'rgb(220,180,140)', 0.28);
      pane(t, 326, 362, 216 + j(2), 236 + j(2), 'rgb(200,210,225)', 0.22);
    }, 'lighter');
    // the window's glow round its panes
    genLayer(x, u, 24, (t) => { arcBand(t, 405, 70, 172, 258, 'rgb(230,200,170)', 0.30); }, 'lighter');
    // the second window, upper right: two short warm streaks, and a fainter one further round
    genLayer(x, u, 7, (t) => {
      arcBand(t, 372 + j(5), 20, 294 + j(3), 314 + j(3), 'rgb(236,200,160)', 0.75);
      arcBand(t, 398 + j(5), 16, 298 + j(3), 324 + j(3), 'rgb(230,196,160)', 0.55);
      arcBand(t, 412 + j(4), 18, 326 + j(3), 352 + j(3), 'rgb(220,200,180)', 0.40);
      arcBand(t, 408 + j(4), 22, -10 + j(3), 18 + j(3), 'rgb(205,200,194)', 0.38);
      arcBand(t, 396 + j(4), 16, 18 + j(3), 40 + j(3), 'rgb(200,196,190)', 0.22);
    }, 'lighter');
    // the rim: a thin bright edge all round, brighter where the window lights it
    genLayer(x, u, 1.4, (t) => {
      arcBand(t, 443, 3, 0, 360, 'rgb(165,165,168)', 0.5, () => 1);
      arcBand(t, 443, 4, 180, 285, 'rgb(220,220,225)', 0.45);
    }, 'lighter');
  }
  // one crack: a wandering line from (x0, y0) at angle a, `len` units long or to the glass's edge
  function crackPath(rnd, x0, y0, a, len, wob) {
    // a crack bends gently one way and wavers a little, rather than wandering
    const pts = [[x0, y0]], drift = (rnd() - 0.5) * 0.05; let px = x0, py = y0, d = 0, h = a;
    while (d < len) {
      const st = 16 + rnd() * 24; h += drift + (rnd() - 0.5) * wob;
      // glass breaks jagged: a kink half way along each step
      const kx = px + Math.cos(h) * st * 0.5 - Math.sin(h) * (rnd() - 0.5) * 5, ky = py + Math.sin(h) * st * 0.5 + Math.cos(h) * (rnd() - 0.5) * 5;
      px += Math.cos(h) * st; py += Math.sin(h) * st; d += st;
      pts.push([kx, ky], [px, py]);
      if (Math.hypot(px - 512, py - 512) > 506) break;
    }
    return pts;
  }
  const along = (pts, f) => { const i = Math.min(pts.length - 1, Math.max(0, Math.round(f * (pts.length - 1)))); return pts[i]; };
  function genCracked(x, u, rnd, hits) {
    const lines = [], rings = [], hairs = [], chips = [], spikes = [], web = [];
    hits.forEach(([hx, hy, k], hi) => {
      const n = Math.round(5 + k * 6 + rnd() * 2), a0 = rnd() * TAU, rad0 = [];
      for (let i = 0; i < n; i++) {
        const a = a0 + (i / n) * TAU + (rnd() - 0.5) * (TAU / n) * 0.7;
        // the main impact's cracks run to the rim; the second's die out partway
        const len = hi === 0 ? (rnd() < 0.7 ? 2000 : 140 + rnd() * 260) : 40 + rnd() * 200 * k;
        const p = crackPath(rnd, hx, hy, a, len, 0.1);
        lines.push(p); rad0.push({ a, p });
        // a branch or two off the longer cracks
        if (p.length > 6 && rnd() < 0.6) {
          const at = along(p, 0.2 + rnd() * 0.6), b = crackPath(rnd, at[0], at[1], a + (rnd() < 0.5 ? -1 : 1) * (0.35 + rnd() * 0.5), 60 + rnd() * 200, 0.12);
          b.w0 = 0.7; lines.push(b);
          if (b.length > 6 && rnd() < 0.35) { const at2 = along(b, 0.4 + rnd() * 0.4), c = crackPath(rnd, at2[0], at2[1], a + (rnd() - 0.5) * 1.6, 40 + rnd() * 100, 0.14); c.w0 = 0.5; lines.push(c); }
        }
        // and the burst at the core: short bright spikes between the cracks
        spikes.push([hx, hy, a + (rnd() - 0.5) * 0.25, (30 + rnd() * 70) * k * k + 8]);
        spikes.push([hx, hy, a + Math.PI / n + (rnd() - 0.5) * 0.4, (16 + rnd() * 40) * k * k + 5]);
      }
      // ring cracks between neighbouring cracks, the web round the impact
      const R = hi === 0 ? [18 + rnd() * 6, 38 + rnd() * 10, 72 + rnd() * 20, 130 + rnd() * 30, 220 + rnd() * 40] : [(15 + rnd() * 5) * k * 1.6, (34 + rnd() * 8) * k * 1.6];
      R.forEach((rr, ri) => {
        for (let i = 0; i < rad0.length; i++) {
          // close in the web is dense; further out the rings break off
          if (rnd() > (rr < 50 ? 0.85 : 0.42 - ri * 0.06)) continue;
          const A = rad0[i], B = rad0[(i + 1) % rad0.length];
          // a web strand spans neighbours only: never a gap so wide it would run off round the dial
          if (((B.a - A.a) % TAU + TAU) % TAU > 1.3) continue;
          const pa = pointAt(A.p, rr * (0.9 + rnd() * 0.2)), pb = pointAt(B.p, rr * (0.9 + rnd() * 0.2));
          if (!pa || !pb || Math.hypot(pa[0] - pb[0], pa[1] - pb[1]) > 170) continue;
          const m = [(pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2], bow = 0.04 + rnd() * 0.08;
          // bowed in toward the impact, as a spider-web crack is
          const c1 = [m[0] + (hx - m[0]) * bow + (rnd() - 0.5) * 6, m[1] + (hy - m[1]) * bow + (rnd() - 0.5) * 6];
          const seg = [pa, [(pa[0] + c1[0]) / 2 + (rnd() - 0.5) * 4, (pa[1] + c1[1]) / 2 + (rnd() - 0.5) * 4], c1, [(pb[0] + c1[0]) / 2 + (rnd() - 0.5) * 4, (pb[1] + c1[1]) / 2 + (rnd() - 0.5) * 4], pb];
          (ri >= 3 && rnd() < 0.5 ? hairs : rings).push(seg);
        }
      });
      // the star break: a dense web of short jagged shards round the point of impact, spokes and
      // the rings between them, tighter toward the centre
      const ns = Math.round(30 * k + 4), sp = [];
      for (let i = 0; i < ns; i++) {
        const a = (i / ns) * TAU + (rnd() - 0.5) * (TAU / ns) * 0.8, r1 = (18 + Math.pow(rnd(), 1.6) * 90) * k + 6, q = [[hx + Math.cos(a) * 3, hy + Math.sin(a) * 3]];
        for (let r = 3 + 6 + rnd() * 4; r < r1; r += 6 + rnd() * 6) { const aa = a + (rnd() - 0.5) * 0.25; q.push([hx + Math.cos(aa) * r, hy + Math.sin(aa) * r]); }
        q.push([hx + Math.cos(a) * r1, hy + Math.sin(a) * r1]); web.push(q); sp.push({ a, r1 });
      }
      [8, 15, 23, 33, 45, 60].forEach((rr0) => {
        const rr = rr0 * k + 2;
        for (let i = 0; i < ns; i++) {
          const A = sp[i], B = sp[(i + 1) % ns];
          if (A.r1 < rr || B.r1 < rr * 0.9 || rnd() > 0.9) continue;
          const r2 = rr * (0.9 + rnd() * 0.2), am = (A.a + B.a + (B.a < A.a ? TAU : 0)) / 2;
          web.push([[hx + Math.cos(A.a) * rr, hy + Math.sin(A.a) * rr], [hx + Math.cos(am) * r2 * 0.94, hy + Math.sin(am) * r2 * 0.94], [hx + Math.cos(B.a) * r2, hy + Math.sin(B.a) * r2]]);
        }
      });
      // frosted panes in the star, milky between its spokes
      for (let i = 0; i < ns; i++) {
        if (rnd() > 0.55) continue;
        const A = sp[i], B = sp[(i + 1) % ns], r0 = 4 + rnd() * 6, r1 = Math.min(A.r1, B.r1) * (0.5 + rnd() * 0.45);
        if (r1 <= r0 + 3) continue;
        chips.push({ pane: [[hx + Math.cos(A.a) * r0, hy + Math.sin(A.a) * r0], [hx + Math.cos(A.a) * r1, hy + Math.sin(A.a) * r1], [hx + Math.cos(B.a) * r1, hy + Math.sin(B.a) * r1], [hx + Math.cos(B.a) * r0, hy + Math.sin(B.a) * r0]], lit: rnd() });
      }
      // chipped shards in the web: dark, lit white, gold or frosted, each with its edge
      const nc = Math.round(60 * k * k + 4);
      for (let i = 0; i < nc; i++) {
        const a = rnd() * TAU, d = 4 + Math.pow(rnd(), 1.2) * 62 * k, s = (2 + rnd() * 6 * (1 - d / 100)) * (0.6 + 0.4 * k);
        chips.push({ x: hx + Math.cos(a) * d, y: hy + Math.sin(a) * d, s, a: rnd() * TAU, lit: rnd() });
      }
    });
    // every crack's width wavers along it and its light comes and goes
    lines.concat(rings, web).forEach((p) => { p.wv = p.map(() => 0.55 + rnd() * 0.95); p.lit = p.map(() => rnd()); });
    // small chips and frost flakes along the whole length of the long cracks
    lines.forEach((p) => p.forEach((q, i) => {
      if (!i || rnd() > 0.1) return;
      chips.push({ x: q[0] + (rnd() - 0.5) * 6, y: q[1] + (rnd() - 0.5) * 6, s: 1.5 + rnd() * 3, a: rnd() * TAU, lit: rnd() });
    }));
    // the haze: greyer toward the rim, open in the middle, bitten unevenly
    genLayer(x, u, 18, (t) => {
      const g = t.createRadialGradient(512, 512, 250, 512, 512, 512);
      g.addColorStop(0, 'rgba(170,166,158,0)'); g.addColorStop(0.42, 'rgba(170,166,158,0.04)'); g.addColorStop(0.75, 'rgba(176,172,164,0.12)');
      g.addColorStop(0.93, 'rgba(184,180,170,0.30)'); g.addColorStop(1, 'rgba(184,180,170,0)');
      t.fillStyle = g; t.fillRect(0, 0, 1024, 1024);
      for (let i = 0; i < 26; i++) {           // bright patches in the haze
        const a = rnd() * TAU, d = 300 + rnd() * 170, r = 40 + rnd() * 90;
        const gg = t.createRadialGradient(512 + Math.cos(a) * d, 512 + Math.sin(a) * d, 0, 512 + Math.cos(a) * d, 512 + Math.sin(a) * d, r);
        gg.addColorStop(0, 'rgba(205,202,195,' + (0.05 + rnd() * 0.10).toFixed(3) + ')'); gg.addColorStop(1, 'rgba(205,202,195,0)');
        t.fillStyle = gg; t.fillRect(0, 0, 1024, 1024);
      }
      t.globalCompositeOperation = 'destination-out';
      for (let i = 0; i < 18; i++) {           // and bites out of it
        const a = rnd() * TAU, d = 220 + rnd() * 170, r = 50 + rnd() * 80;
        const gg = t.createRadialGradient(512 + Math.cos(a) * d, 512 + Math.sin(a) * d, 0, 512 + Math.cos(a) * d, 512 + Math.sin(a) * d, r);
        gg.addColorStop(0, 'rgba(0,0,0,0.8)'); gg.addColorStop(1, 'rgba(0,0,0,0)');
        t.fillStyle = gg; t.fillRect(0, 0, 1024, 1024);
      }
    });
    // the haze follows the cracks into the open middle
    genLayer(x, u, 9, (t) => {
      t.lineJoin = 'round'; t.lineCap = 'round'; t.strokeStyle = 'rgba(200,196,188,0.06)'; t.lineWidth = 12;
      lines.forEach((p) => strokePts(t, p));
      hits.forEach(([hx, hy, k]) => { const g = t.createRadialGradient(hx, hy, 0, hx, hy, 60 * k + 20); g.addColorStop(0, 'rgba(235,235,240,0.12)'); g.addColorStop(1, 'rgba(235,235,240,0)'); t.fillStyle = g; t.fillRect(hx - 160, hy - 160, 320, 320); });
    });
    // the rust at the rim, and specks of it
    genLayer(x, u, 1.2, (t) => {
      t.strokeStyle = 'rgba(112,78,46,0.92)'; t.lineWidth = 9; t.beginPath(); t.arc(512, 512, 499, 0, TAU); t.stroke();
      t.strokeStyle = 'rgba(232,222,200,0.55)'; t.lineWidth = 2; t.beginPath(); t.arc(512, 512, 492, 0, TAU); t.stroke();
      t.strokeStyle = 'rgba(232,222,200,0.25)'; t.lineWidth = 1.5; t.beginPath(); t.arc(512, 512, 470, 0, TAU); t.stroke();
      for (let i = 0; i < 140; i++) {
        const a = rnd() * TAU, d = 380 + Math.pow(rnd(), 0.4) * 125, s = 0.8 + rnd() * 2.2;
        t.fillStyle = 'rgba(' + (110 + rnd() * 50 | 0) + ',' + (70 + rnd() * 30 | 0) + ',40,' + (0.5 + rnd() * 0.4).toFixed(2) + ')';
        t.beginPath(); t.arc(512 + Math.cos(a) * d, 512 + Math.sin(a) * d, s, 0, TAU); t.fill();
      }
    });
    // the frosted bloom round each impact, where the glass is crushed milky
    genLayer(x, u, 4, (t) => {
      hits.forEach(([hx, hy, k]) => {
        const r = 64 * k + 8, g = t.createRadialGradient(hx, hy, 0, hx, hy, r), al = k > 0.6 ? 1 : 0.45;
        g.addColorStop(0, 'rgba(228,234,244,' + (0.55 * al).toFixed(2) + ')'); g.addColorStop(0.6, 'rgba(216,224,238,' + (0.28 * al).toFixed(2) + ')'); g.addColorStop(1, 'rgba(216,224,238,0)');
        t.fillStyle = g; t.beginPath(); t.arc(hx, hy, r, 0, TAU); t.fill();
      });
    });
    // frost: milky blue-grey flakes lifted beside the cracks, thick near an impact and thinning out
    const near = (q) => hits.reduce((m, h) => Math.min(m, Math.hypot(q[0] - h[0], q[1] - h[1]) / (h[2] + 0.2)), 1e9);
    genLayer(x, u, 0.3, (t) => {
      lines.concat(rings).forEach((p) => p.forEach((q, i) => {
        const dn = near(q); if (!i || rnd() > 0.12 + 0.8 * Math.exp(-dn / 55)) return;
        const side = rnd() < 0.5 ? -1 : 1, o = 2 + rnd() * 6, s = 2.5 + rnd() * 6 * Math.max(0.3, 1 - dn / 300), a = rnd() * TAU;
        const nx = q[0] + side * o * Math.cos(a), ny = q[1] + side * o * Math.sin(a);
        t.fillStyle = 'rgba(' + (190 + rnd() * 50 | 0) + ',' + (200 + rnd() * 40 | 0) + ',' + (215 + rnd() * 35 | 0) + ',' + (0.35 + rnd() * 0.4).toFixed(2) + ')';
        t.beginPath(); t.moveTo(nx - s, ny); t.lineTo(nx, ny - s * (0.4 + rnd() * 0.6)); t.lineTo(nx + s * (0.5 + rnd() * 0.5), ny + s * 0.2); t.lineTo(nx - s * 0.2, ny + s * (0.4 + rnd() * 0.5)); t.closePath(); t.fill();
      }));
    });
    // the cracks: a dark line, thick where the crack starts and thinning along it (a branch starts
    // thinner), its shadow to the lower right, with the gold and then the bright refracted edge laid
    // along its upper left, so each crack reads as one bright edge on a dark break
    const ink = (t, list, wd, wb, run) => {
      t.lineJoin = 'round'; t.lineCap = 'round';
      // gap: the share of a crack's length its light leaves out, so the edge catches the light in places
      const pass = (col, wk, ox, oy, lo, gap) => {
        t.strokeStyle = col;
        list.forEach((p) => {
          let d = 0; const w0 = p.w0 || 1;
          for (let i = 1; i < p.length; i++) {
            d += Math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]);
            if (gap && p.lit[i] < gap) continue;
            t.lineWidth = Math.max(lo, wk * w0 * Math.max(0.42, 1.35 - d / run) * p.wv[i]);
            t.beginPath(); t.moveTo(p[i - 1][0] + ox, p[i - 1][1] + oy); t.lineTo(p[i][0] + ox, p[i][1] + oy); t.stroke();
          }
        });
      };
      pass('rgba(48,30,16,0.95)', wd, 0.9, 0.9, 1.4);
      pass('rgba(186,146,96,0.45)', wb * 0.8, 0.2, 0.2, 0.7, 0);
      pass('rgba(246,249,253,1)', wb, -0.6, -0.6, 0.8, 0.14);
    };
    genLayer(x, u, 0, (t) => {
      ink(t, lines, 5.4, 3, 260); ink(t, rings, 3.4, 2, 200); ink(t, web, 3, 1.8, 60);
      // the burst: dark tapering spikes round each impact, a gold glint down each
      spikes.forEach(([hx, hy, a, l]) => {
        const w = 2.6 + l * 0.085, c = Math.cos(a), s = Math.sin(a);
        t.fillStyle = 'rgba(30,20,10,0.92)'; t.beginPath(); t.moveTo(hx - s * w, hy + c * w); t.lineTo(hx + c * l, hy + s * l); t.lineTo(hx + s * w, hy - c * w); t.closePath(); t.fill();
        t.fillStyle = 'rgba(240,244,250,0.9)'; t.beginPath(); t.moveTo(hx - s * w * 0.35, hy + c * w * 0.35); t.lineTo(hx + c * l * 0.9, hy + s * l * 0.9); t.lineTo(hx + s * w * 0.2, hy - c * w * 0.2); t.closePath(); t.fill();
      });
    });
    // the hairlines: dotted, as a fine crack catches the light
    genLayer(x, u, 0.4, (t) => {
      t.setLineDash([2.2, 3.4]); t.lineCap = 'round'; t.strokeStyle = 'rgba(248,240,222,0.75)'; t.lineWidth = 1.6; hairs.forEach((p) => strokePts(t, p));
      t.setLineDash([]);
    });
    // the chipped shards: sharp polygons, dark, lit white, gold or frosted, each edged in light or
    // shadow, and the bright point of impact
    genLayer(x, u, 0, (t) => {
      chips.forEach((c) => {
        if (c.pane) {
          t.fillStyle = 'rgba(214,224,238,' + (0.28 + c.lit * 0.3).toFixed(2) + ')'; t.beginPath(); c.pane.forEach((q, i) => (i ? t.lineTo(q[0], q[1]) : t.moveTo(q[0], q[1]))); t.closePath(); t.fill();
          return;
        }
        t.save(); t.translate(c.x, c.y); t.rotate(c.a); t.beginPath();
        t.moveTo(-c.s, -c.s * 0.4); t.lineTo(c.s * 0.7, -c.s * 0.7); t.lineTo(c.s, c.s * 0.5); t.lineTo(-c.s * 0.3, c.s * 0.8); t.closePath();
        const lit = c.lit > 0.6;
        t.fillStyle = c.lit > 0.8 ? 'rgba(246,248,252,0.95)' : lit ? 'rgba(196,208,222,0.85)' : c.lit > 0.45 ? 'rgba(170,130,80,0.85)' : 'rgba(30,22,14,0.92)'; t.fill();
        t.strokeStyle = lit ? 'rgba(30,22,14,0.9)' : 'rgba(255,250,236,0.95)'; t.lineWidth = 1; t.stroke(); t.restore();
      });
      hits.forEach(([hx, hy, k]) => {
        // the crushed glass round the point darkened, so the star stands out of a dark heart
        if (k > 0.6) { const dg = t.createRadialGradient(hx, hy, 0, hx, hy, 34 * k); dg.addColorStop(0, 'rgba(34,24,14,0.55)'); dg.addColorStop(1, 'rgba(34,24,14,0)'); t.fillStyle = dg; t.beginPath(); t.arc(hx, hy, 34 * k, 0, TAU); t.fill(); }
        // a pit of crushed glass, dark, with the bright point at its heart
        t.fillStyle = 'rgba(26,20,14,0.85)'; t.beginPath(); t.arc(hx, hy, 9 * k + 2, 0, TAU); t.fill();
        const g = t.createRadialGradient(hx, hy, 0, hx, hy, 4 * k + 2); g.addColorStop(0, 'rgba(255,255,250,1)'); g.addColorStop(0.5, 'rgba(255,240,200,0.95)'); g.addColorStop(1, 'rgba(255,236,190,0)');
        t.fillStyle = g; t.beginPath(); t.arc(hx, hy, 4 * k + 2, 0, TAU); t.fill();
      });
    });
    // nothing past the glass's rim
    x.save(); x.setTransform(u, 0, 0, u, 0, 0); x.globalCompositeOperation = 'destination-in'; x.beginPath(); x.arc(512, 512, 505, 0, TAU); x.fillStyle = '#000'; x.fill(); x.restore();
  }
  function pointAt(pts, dist) {
    let d = 0;
    for (let i = 1; i < pts.length; i++) {
      const s = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
      if (d + s >= dist) { const f = (dist - d) / s; return [pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * f, pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * f]; }
      d += s;
    }
    return null;
  }
  function strokePts(t, p, ox, oy) {
    const dx = ox || 0, dy = oy || 0; t.beginPath(); t.moveTo(p[0][0] + dx, p[0][1] + dy);
    for (let i = 1; i < p.length; i++) t.lineTo(p[i][0] + dx, p[i][1] + dy);
    t.stroke();
  }
  function crtLines(x, crt) {
    const sp = Math.max(2, Math.min(8, +crt.spacing || 3)), lw = Math.max(0.5, Math.min(3, +crt.weight || 1)), st = Math.max(0, Math.min(1, crt.strength == null ? 0.35 : +crt.strength));
    const e = edgeOf(crt.edge), ph = ((Math.round(+crt.phase || 0) % sp) + sp) % sp, top = C - e - 1;
    x.save(); x.beginPath(); x.arc(C, C, e + (e < GLASS_EDGE ? 1 : 0), 0, TAU); x.clip();
    x.fillStyle = 'rgba(0,0,0,' + st + ')';
    for (let y = top + ((((ph - top) % sp) + sp) % sp); y < C + e + 1; y += sp) x.fillRect(top, y, 2 * e + 2, lw);
    x.restore();
  }
  function glassExtras(g, D) {
    const crt = D.crt, gl = D.glare;
    const drawn = gl && GLASS_GEN[gl.gen];
    if (!crt && !(gl && (gl.art || drawn))) return;
    const x = g.getContext('2d');
    if (crt && !crt.over) crtLines(x, crt);
    if (gl && (drawn || (gl.art && assetReady(gl.art)))) {
      const L = glareLayer(gl), e = edgeOf(gl.edge);
      if (L) { x.save(); x.beginPath(); x.arc(C, C, e + (e < GLASS_EDGE ? 1 : 0), 0, TAU); x.clip(); x.globalAlpha = L.alpha; x.drawImage(L.canvas, 0, 0); x.globalAlpha = 1; x.restore(); }
    }
    if (crt && crt.over) crtLines(x, crt);
  }
  function buildGlass(k, style) {
    const c = cv(S), ctx = c.getContext('2d');
    if (style === 'none') return c;
    ctx.save(); ctx.beginPath(); ctx.arc(C, C, DR + 1, 0, TAU); ctx.clip();
    ctx.globalAlpha = Math.min(1, Math.max(0.15, k));
    let g;
    if (style === 'flat') {
      ctx.fillStyle = 'rgba(140,175,235,.05)'; ctx.fillRect(0, 0, S, S);
      ctx.save(); ctx.translate(C, C); ctx.rotate(-Math.PI / 4); ctx.filter = 'blur(3px)';
      g = ctx.createLinearGradient(0, -150, 0, -70);
      g.addColorStop(0, 'rgba(255,255,255,0)'); g.addColorStop(0.5, 'rgba(235,245,255,.13)'); g.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.fillStyle = g; ctx.fillRect(-260, -150, 520, 80);
      g = ctx.createLinearGradient(0, -52, 0, -40);
      g.addColorStop(0, 'rgba(255,255,255,0)'); g.addColorStop(0.5, 'rgba(235,245,255,.07)'); g.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.fillStyle = g; ctx.fillRect(-260, -52, 520, 12);
      ctx.restore();
      g = ctx.createRadialGradient(C, C, DR - 5, C, C, DR + 1);
      g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.18)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
    } else if (style === 'box') {
      ctx.fillStyle = 'rgba(255,228,165,.045)'; ctx.fillRect(0, 0, S, S);
      g = ctx.createRadialGradient(150, 120, 0, 150, 120, 200);
      g.addColorStop(0, 'rgba(255,248,232,.09)'); g.addColorStop(1, 'rgba(255,248,232,0)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
      // thick acrylic wall: dark refraction band with a bright inner meniscus
      g = ctx.createRadialGradient(C, C, DR - 26, C, C, DR + 1);
      g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(0.55, 'rgba(0,0,0,.12)'); g.addColorStop(0.85, 'rgba(0,0,0,.42)'); g.addColorStop(1, 'rgba(0,0,0,.25)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
      ctx.save(); ctx.filter = 'blur(1px)'; ctx.lineWidth = 2;
      ctx.strokeStyle = 'rgba(255,245,225,.22)'; ctx.beginPath(); ctx.arc(C, C, DR - 22, Math.PI * 1.02, Math.PI * 1.72); ctx.stroke();
      ctx.strokeStyle = 'rgba(255,245,225,.1)'; ctx.beginPath(); ctx.arc(C, C, DR - 22, Math.PI * 0.05, Math.PI * 0.6); ctx.stroke();
      ctx.lineWidth = 5; ctx.strokeStyle = 'rgba(255,250,240,.16)'; ctx.beginPath(); ctx.arc(C, C, DR - 7, Math.PI * 1.12, Math.PI * 1.5); ctx.stroke();
      ctx.restore();
      const R = L().rng(404); ctx.lineCap = 'round';
      for (let i = 0; i < 70; i++) {
        const x = C + (R() - 0.5) * 400, y = C + (R() - 0.5) * 400, an = R() * TAU, len = 4 + Math.pow(R(), 2) * 40;
        ctx.strokeStyle = 'rgba(255,250,240,' + (0.04 + R() * 0.1) + ')'; ctx.lineWidth = 0.4 + R() * 0.4;
        ctx.beginPath(); ctx.moveTo(x, y); ctx.quadraticCurveTo(x + Math.cos(an + 0.3) * len * 0.5, y + Math.sin(an + 0.3) * len * 0.5, x + Math.cos(an) * len, y + Math.sin(an) * len); ctx.stroke();
      }
    } else {
      ctx.fillStyle = 'rgba(160,185,215,.035)'; ctx.fillRect(0, 0, S, S);
      g = ctx.createRadialGradient(140, 110, 0, 140, 110, 230);
      g.addColorStop(0, 'rgba(255,248,236,.12)'); g.addColorStop(0.55, 'rgba(255,248,236,.03)'); g.addColorStop(1, 'rgba(255,248,236,0)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
      ctx.save(); ctx.filter = 'blur(1.5px)'; ctx.beginPath();
      ctx.arc(C, C, 210, Math.PI * 1.06, Math.PI * 1.64); ctx.arc(C + 12, C + 16, 212, Math.PI * 1.64, Math.PI * 1.06, true); ctx.closePath();
      g = ctx.createLinearGradient(30, 300, 330, 20);
      g.addColorStop(0, 'rgba(255,250,240,.02)'); g.addColorStop(0.5, 'rgba(255,250,240,.24)'); g.addColorStop(1, 'rgba(255,250,240,.03)');
      ctx.fillStyle = g; ctx.fill(); ctx.restore();
      g = ctx.createRadialGradient(330, 350, 0, 330, 350, 120);
      g.addColorStop(0, 'rgba(255,240,220,.05)'); g.addColorStop(1, 'rgba(255,240,220,0)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
      g = ctx.createRadialGradient(C, C, DR - 14, C, C, DR + 1);
      g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.3)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
      ctx.strokeStyle = 'rgba(255,242,220,.25)'; ctx.lineWidth = 1; ctx.beginPath(); ctx.arc(C, C, DR - 2.5, Math.PI * 0.08, Math.PI * 0.58); ctx.stroke();
    }
    ctx.restore();
    return spun(c, LIGHT.outer - OUTER0);
  }
  // one turned metal ring: radial profile, brushed sheen, wear, grime in the corners
  let DA = 0;
  function metalRing(ctx, r0, r1, st, seed, dim) {
    const _ = L();
    ctx.save(); ctx.beginPath(); ctx.arc(C, C, r1, 0, TAU); ctx.arc(C, C, r0, 0, TAU, true);
    let g = ctx.createRadialGradient(C, C, r0, C, C, r1);
    [0, 0.3, 0.55, 0.8, 1].forEach((p, i) => g.addColorStop(p, st[i]));
    ctx.fillStyle = g; ctx.fill(); ctx.clip('evenodd');
    _.sheen(ctx, C, C, r1, 0.9 * (dim || 1));
    const R3 = _.rng(seed);
    for (let i = 0; i < (r1 - r0) * 24; i++) {
      const a = R3() * TAU + DA, d = r0 + R3() * (r1 - r0), span = 0.004 + Math.pow(R3(), 2) * 0.06, tilt = (R3() - 0.5) * 3;
      ctx.strokeStyle = R3() < 0.55 ? 'rgba(20,12,4,' + (0.2 + R3() * 0.35) + ')' : 'rgba(255,240,200,' + (0.12 + R3() * 0.3) + ')';
      ctx.lineWidth = 0.4 + R3() * 0.4; const p1 = P(C, C, d, a), p2 = P(C, C, d + tilt, a + span);
      ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke();
    }
    g = ctx.createRadialGradient(C, C, r0, C, C, r1);
    g.addColorStop(0, 'rgba(20,10,2,.75)'); g.addColorStop(0.18, 'rgba(20,10,2,0)'); g.addColorStop(0.85, 'rgba(20,10,2,0)'); g.addColorStop(1, 'rgba(20,10,2,.7)');
    ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
    g = ctx.createLinearGradient(80, 80, 390, 390);
    g.addColorStop(0, 'rgba(255,220,160,.18)'); g.addColorStop(0.55, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,' + (0.35 + (dim ? 0.2 : 0)) + ')');
    ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
    ctx.restore();
  }
  // a bezel insert's colour: the author's hex or black, as a shaded band
  const insertStops = (ink) => (isHex(ink) ? [shade(ink, 0.38), ink, shade(ink, 0.45)] : ['#050506', '#17181c', '#060607']);
  function buildOuter(glow, style, metal, openR, ink) {
    const _ = L(), c = cv(S), ctx = c.getContext('2d'), st = CASE_METALS[metal] || CASE_METALS.brass;
    // No case: this layer draws NOTHING at all, and that is the whole meaning of the
    // option. The device owns its own metal and the author's own image is what carries it,
    // so any paint of ours lands on top of their artwork. The rim shade, the grooves, the
    // speculars and the inner shadow all belong to a case we are not drawing.
    //
    // It used to ship the opaque mask alone -- rect-minus-circle filled with #000 -- to stop
    // our content reaching the hardware. That was still drawing, and it drew a black circle
    // that marched inward with the opening slider while painting the author's own case out.
    // Nothing here clips either: artInDial lets their art reach the panel, and the pieces the
    // engine draws are eased inside this ring by dynScale -- the slider moves them, this layer
    // never paints over them.
    if (style === 'none') return c;
    DA = -(LIGHT.outer - OUTER0);
    let g = ctx.createRadialGradient(150, 120, 0, 150, 120, 260);
    g.addColorStop(0, 'rgba(' + _.tint('255,214,150') + ',' + Math.min(1, 0.13 * glow) + ')'); g.addColorStop(1, 'rgba(255,214,150,0)');
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(C, C, 233, 0, TAU); ctx.fill();
    g = ctx.createRadialGradient(C, C, 120, C, C, 233);
    g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.38)');
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(C, C, 233, 0, TAU); ctx.fill();
    ctx.save(); ctx.shadowColor = 'rgba(0,0,0,.75)'; ctx.shadowBlur = 9; ctx.shadowOffsetY = 2;
    const RI = openR == null ? (BEZEL[style] ? BEZEL_IN : CASE_OPEN_DEFAULT) : openR;
    ctx.beginPath(); ctx.rect(-50, -50, S + 100, S + 100); ctx.arc(C, C, RI, 0, TAU, true); ctx.fillStyle = '#000'; ctx.fill(); ctx.restore();
    ctx.strokeStyle = 'rgba(0,0,0,.6)'; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(C, C, RI - 0.5, 0, TAU); ctx.stroke();
    const spec = [];
    const groove = (r) => { ctx.strokeStyle = 'rgba(0,0,0,.7)'; ctx.lineWidth = 1; ctx.beginPath(); ctx.arc(C, C, r, 0, TAU); ctx.stroke(); ctx.strokeStyle = 'rgba(255,240,205,.25)'; ctx.lineWidth = 0.6; ctx.beginPath(); ctx.arc(C, C, r + 0.9, 0, TAU); ctx.stroke(); };
    if (BEZEL[style]) {
      const i0 = 196, i1 = style === 'mariner' || style === 'scallop' ? 224.5 : 227.5;
      metalRing(ctx, BEZEL_IN, i0, st, 71, 0.8);
      ctx.save(); ctx.beginPath(); ctx.arc(C, C, i1, 0, TAU); ctx.arc(C, C, i0, 0, TAU, true);
      g = ctx.createRadialGradient(C, C, i0, C, C, i1);
      insertStops(ink).forEach((c2, i) => g.addColorStop(i / 2, c2));
      ctx.fillStyle = g; ctx.fill(); ctx.clip('evenodd');
      g = ctx.createLinearGradient(80, 80, 390, 390);
      g.addColorStop(0, 'rgba(255,245,230,.16)'); g.addColorStop(0.5, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.3)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, S, S); ctx.restore();
      metalRing(ctx, i1, 233, st, 77);
      if (style === 'mariner') {
        ctx.save(); ctx.beginPath(); ctx.arc(C, C, 232.4, 0, TAU); ctx.arc(C, C, 226, 0, TAU, true); ctx.clip('evenodd');
        for (let i = 0; i < 120; i++) {
          const a = (i / 120) * TAU + DA, lit = 0.5 + 0.5 * Math.cos(a - OUTER0), p1 = P(C, C, 226, a), p2 = P(C, C, 232.4, a), q1 = P(C, C, 226, a + TAU / 240), q2 = P(C, C, 232.4, a + TAU / 240);
          ctx.lineWidth = 1.8;
          ctx.strokeStyle = 'rgba(255,240,205,' + (0.12 + 0.4 * lit) + ')'; ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke();
          ctx.strokeStyle = 'rgba(0,0,0,' + (0.55 - 0.2 * lit) + ')'; ctx.beginPath(); ctx.moveTo(q1[0], q1[1]); ctx.lineTo(q2[0], q2[1]); ctx.stroke();
        }
        ctx.restore();
      }
      if (style === 'scallop') {
        // twelve scallops cut into the grip, each lobe two flat faces the light picks out
        const NL = 12, lobe = (a) => 228 + 5 * Math.abs(Math.cos((a * NL) / 2));
        ctx.save(); ctx.beginPath(); ctx.arc(C, C, 234, 0, TAU);
        for (let k = 0; k <= 360; k++) { const a = (k / 360) * TAU, q = P(C, C, lobe(a), a); k ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]); }
        ctx.closePath(); ctx.fillStyle = '#060606'; ctx.fill('evenodd'); ctx.restore();
        ctx.save(); ctx.beginPath();
        for (let k = 0; k <= 360; k++) { const a = (k / 360) * TAU, q = P(C, C, lobe(a), a); k ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]); }
        ctx.arc(C, C, i1, 0, TAU, true); ctx.clip('evenodd');
        for (let k = 0; k < NL * 2; k++) {
          const a0 = (k / (NL * 2)) * TAU, a1 = ((k + 1) / (NL * 2)) * TAU, nrm = (a0 + a1) / 2 + (k % 2 ? -0.5 : 0.5), lit = Math.cos(nrm - OUTER0);
          const p0 = P(C, C, i1, a0), p1 = P(C, C, 240, a0), p2 = P(C, C, 240, a1), p3 = P(C, C, i1, a1);
          ctx.fillStyle = lit > 0 ? 'rgba(255,245,225,' + 0.22 * lit + ')' : 'rgba(0,0,0,' + -0.3 * lit + ')';
          ctx.beginPath(); ctx.moveTo(p0[0], p0[1]); ctx.lineTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.lineTo(p3[0], p3[1]); ctx.closePath(); ctx.fill();
        }
        ctx.restore();
      }
      groove(i1); groove(i0 - 0.5);
      spec.push([style === 'scallop' ? 227 : 230, 3, 0.8], [194.8, 1.2, 0.5]);
    } else if (style === 'stepped') {
      metalRing(ctx, 221.5, 226.5, st.map((x, i) => st[Math.min(4, i + 1)]), 71, 0.7);
      metalRing(ctx, 226.5, 233, st, 77);
      groove(226.5);
      spec.push([229.8, 2.8, 0.9], [223.8, 1.2, 0.45]);
    } else if (style === 'insert') {
      ctx.save(); ctx.beginPath(); ctx.arc(C, C, 228.5, 0, TAU); ctx.arc(C, C, 221.5, 0, TAU, true);
      g = ctx.createRadialGradient(C, C, 221.5, C, C, 228.5);
      (isHex(ink) ? insertStops(ink) : ['#060504', '#1b1815', '#070605']).forEach((c2, i) => g.addColorStop(i / 2, c2));
      ctx.fillStyle = g; ctx.fill(); ctx.clip('evenodd');
      ctx.strokeStyle = st[2]; ctx.globalAlpha = 0.85;
      for (let i = 0; i < 60; i++) {
        const a = (i / 60) * TAU - Math.PI / 2 + DA, big = i % 5 === 0, p1 = P(C, C, big ? 222.6 : 224.6, a), p2 = P(C, C, 227.4, a);
        ctx.lineWidth = big ? 1.6 : 0.7; ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke();
      }
      ctx.globalAlpha = 1; ctx.fillStyle = st[2];
      ctx.save(); ctx.translate(C, C); ctx.rotate(DA); ctx.translate(-C, -C);
      ctx.beginPath(); ctx.moveTo(C, 233 - 227.6); ctx.lineTo(C - 3.4, 233 - 222.4); ctx.lineTo(C + 3.4, 233 - 222.4); ctx.closePath(); ctx.fill(); ctx.restore();
      g = ctx.createLinearGradient(80, 80, 390, 390);
      g.addColorStop(0, 'rgba(255,240,220,.14)'); g.addColorStop(0.5, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.3)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
      ctx.restore();
      metalRing(ctx, 228.5, 233, st, 77);
      groove(228.5);
      spec.push([230.8, 1.8, 0.85], [225, 2.5, 0.25]);
    } else {
      metalRing(ctx, 221.5, 233, st, 77);
      if (style === 'coin') {
        ctx.save(); ctx.beginPath(); ctx.arc(C, C, 232.4, 0, TAU); ctx.arc(C, C, 224, 0, TAU, true); ctx.clip('evenodd');
        for (let i = 0; i < 160; i++) {
          const a = (i / 160) * TAU + DA, lit = 0.5 + 0.5 * Math.cos(a - OUTER0), p1 = P(C, C, 224, a), p2 = P(C, C, 232.4, a);
          const q1 = P(C, C, 224, a + TAU / 320), q2 = P(C, C, 232.4, a + TAU / 320);
          ctx.lineWidth = 1.5;
          ctx.strokeStyle = 'rgba(255,240,205,' + (0.12 + 0.4 * lit) + ')'; ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke();
          ctx.strokeStyle = 'rgba(0,0,0,' + (0.55 - 0.2 * lit) + ')'; ctx.beginPath(); ctx.moveTo(q1[0], q1[1]); ctx.lineTo(q2[0], q2[1]); ctx.stroke();
        }
        ctx.restore();
        groove(223.6);
        spec.push([227.2, 4.2, 0.45], [222.6, 1.2, 0.5]);
      } else if (style === 'riveted') {
        groove(223.4); groove(231);
        for (let i = 0; i < 12; i++) {
          const a = (i / 12) * TAU - Math.PI / 2 + Math.PI / 12 + DA, q = P(C, C, 227.3, a), r = 3.1;
          ctx.save(); ctx.shadowColor = 'rgba(0,0,0,.7)'; ctx.shadowBlur = 2.5; ctx.shadowOffsetX = 1.2; ctx.shadowOffsetY = 1.4;
          g = ctx.createRadialGradient(q[0] - r * 0.4, q[1] - r * 0.4, 0.3, q[0], q[1], r);
          g.addColorStop(0, st[2]); g.addColorStop(0.55, st[1]); g.addColorStop(1, st[4]);
          ctx.fillStyle = g; ctx.beginPath(); ctx.arc(q[0], q[1], r, 0, TAU); ctx.fill(); ctx.restore();
          ctx.fillStyle = 'rgba(255,250,235,.7)'; ctx.beginPath(); ctx.arc(q[0] - 1, q[1] - 1, 0.7, 0, TAU); ctx.fill();
        }
        spec.push([227.2, 4.2, 0.6], [222.8, 1.4, 0.5]);
      } else spec.push([227.2, 4.2, 0.9], [222.8, 1.4, 0.6]);
    }
    ctx.save(); ctx.globalCompositeOperation = 'lighter';
    const [s1, s2] = spec;
    _.specular(ctx, s1[0], s1[1], [[0, 0.38, 0.9], [Math.PI, 0.38, 0.9], [Math.PI * 1.28, 0.32, 0.75], [Math.PI * 1.52, 0.1, 0.4], [Math.PI * 0.22, 0.18, 0.3]], '255,228,175', s1[2] * glow, 3, 23);
    _.specular(ctx, s2[0], s2[1], [[0, 0.5, 0.6], [Math.PI, 0.5, 0.6]], '255,200,130', s2[2] * glow, 1.5, 24);
    g = ctx.createRadialGradient(C, C, 230, C, C, 330);
    const t2 = _.tint('255,160,70'); g.addColorStop(0, `rgba(${t2},${Math.min(1, 0.2 * glow)})`); g.addColorStop(1, `rgba(${t2},0)`);
    ctx.fillStyle = g; ctx.beginPath(); ctx.rect(0, 0, S, S); ctx.arc(C, C, 233, 0, TAU, true); ctx.fill('evenodd');
    ctx.restore();
    const out = spun(c, LIGHT.outer - OUTER0);
    if (BEZEL[style]) bezelMarks(out.getContext('2d'), style, st);
    return out;
  }
  // bezel scales are drawn after the light-turn so the numbers stay put
  function bezelMarks(ctx, style, st) {
    const mk = '#efebe0', A = (f) => f * TAU - Math.PI / 2;
    ctx.save(); ctx.fillStyle = ctx.strokeStyle = mk; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    const line = (a, r0, r1, lw) => { const p1 = P(C, C, r0, a), p2 = P(C, C, r1, a); ctx.lineWidth = lw; ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke(); };
    const word = (s, a, r, font) => { ctx.save(); ctx.font = font; ctx.translate(C + Math.cos(a) * r, C + Math.sin(a) * r); ctx.rotate(a + Math.PI / 2); ctx.fillText(s, 0, 0); ctx.restore(); };
    if (style === 'mariner') {
      for (let i = 1; i < 60; i++) {
        const a = A(i / 60);
        if (i % 10 === 0) word(String(i), a, 210, '600 ' + LEGIBLE_PX + 'px ' + SANS0);
        else if (i % 5 === 0) { ctx.save(); ctx.translate(C + Math.cos(a) * 210, C + Math.sin(a) * 210); ctx.rotate(a + Math.PI / 2); ctx.fillRect(-1.8, -8, 3.6, 16); ctx.restore(); }
        else if (i < 15) line(a, 214, 221, 1.2);
      }
      const t1 = P(C, C, 202, A(0)), t2 = P(C, C, 222, A(-0.022)), t3 = P(C, C, 222, A(0.022));
      ctx.beginPath(); ctx.moveTo(t1[0], t1[1]); ctx.lineTo(t2[0], t2[1]); ctx.lineTo(t3[0], t3[1]); ctx.closePath(); ctx.fill();
      ctx.fillStyle = '#e9f5d8'; ctx.strokeStyle = '#2a2a2a'; ctx.lineWidth = 1; ctx.beginPath(); ctx.arc(C, C - 215, 3.2, 0, TAU); ctx.fill(); ctx.stroke();
    } else if (style === 'scallop') {
      // a diver's insert: the first quarter counted minute by minute in bars, the rest in
      // dots with a bar every five and the tens figured; a lume pip in the silver triangle
      const mk2 = '#e6e5e1';
      ctx.fillStyle = ctx.strokeStyle = mk2;
      for (let i = 1; i < 60; i++) {
        const a = A(i / 60);
        if (i % 10 === 0 && i >= 20) word(String(i), a, 210, '700 ' + Math.max(LEGIBLE_PX, 25) + 'px ' + SANS0);
        else if (i % 5 === 0) { ctx.save(); ctx.translate(C, C); ctx.rotate(a + Math.PI / 2); ctx.fillRect(-1.6, -221, 3.2, 17); ctx.restore(); }
        else if (i < 15) { ctx.save(); ctx.translate(C, C); ctx.rotate(a + Math.PI / 2); ctx.fillRect(-1.3, -220.5, 2.6, 10); ctx.restore(); }
        else { const q = P(C, C, 214, a); ctx.beginPath(); ctx.arc(q[0], q[1], 1.7, 0, TAU); ctx.fill(); }
      }
      const t1 = P(C, C, 199, A(0)), t2 = P(C, C, 223.5, A(-0.024)), t3 = P(C, C, 223.5, A(0.024));
      const tg = ctx.createLinearGradient(t2[0], t2[1], t3[0], t3[1]); tg.addColorStop(0, '#f2f2f0'); tg.addColorStop(0.55, '#b9bbbe'); tg.addColorStop(1, '#8a8d92');
      ctx.fillStyle = tg; ctx.beginPath(); ctx.moveTo(t1[0], t1[1]); ctx.lineTo(t2[0], t2[1]); ctx.lineTo(t3[0], t3[1]); ctx.closePath(); ctx.fill();
      ctx.fillStyle = '#d5e88e'; ctx.strokeStyle = '#4c5a2a'; ctx.lineWidth = 0.9; ctx.beginPath(); ctx.arc(C, C - 216, 3.6, 0, TAU); ctx.fill(); ctx.stroke();
    } else {
      const big = [500, 400, 300, 250, 200, 180, 160, 150, 140, 130, 120, 110, 100, 90, 80, 70, 60], minor = [450, 350, 225, 190, 170, 95, 85, 75, 65];
      // legibility: the figures at LEGIBLE_PX, so not all fit -- the round speeds first, each kept only
      // where it clears the ones already set (the marks all stay); the name runs where the 500s leave room
      const tf = '600 ' + LEGIBLE_PX + 'px ' + SANS0, Rw = 212, set = [];
      ctx.font = tf;
      const clear = (a0, a1) => set.every(([b0, b1]) => a1 < b0 || a0 > b1);
      const span = (sw) => (sw / 2 + 2) / (TAU * Rw);
      big.forEach((v) => line(A(60 / v), 197, 203, 1.2)); minor.forEach((v) => line(A(60 / v), 197, 201, 0.8));
      [60, 100, 120, 150, 200, 300, 500, 80, 90, 70, 250, 180, 400, 140, 160, 130, 110].forEach((v) => {
        const f = 60 / v, h = span(ctx.measureText(String(v)).width);
        if (clear(f - h, f + h)) { set.push([f - h, f + h]); word(String(v), A(f), Rw, tf); }
      });
      const name = 'TACHYMETRE', step = (ctx.measureText('M').width * 0.8) / (TAU * Rw), from = 1 - step * name.length - 0.01;
      if (clear(from, 1)) for (let i = 0; i < name.length; i++) word(name[i], A(from + (i + 0.5) * step), Rw, tf);
    }
    ctx.restore();
  }
  function setLights(o) {
    LIGHT.inner = rad((o.innerAngle == null ? 90 : +o.innerAngle) - 90);
    LIGHT.outer = rad((o.outerAngle == null ? 315 : +o.outerAngle) - 90);
    LIGHT.outerK = o.outerLight == null ? 1 : +o.outerLight;
  }
  const caseMetal = (o) => { if (o.caseMetal && o.caseMetal !== 'auto') return o.caseMetal; const f = resolve(o).finish; return f === 'rhodium' ? 'steel' : CASE_METALS[f] ? f : 'brass'; };
  // standalone builders for picker previews
  function caseLayer(o) { const _ = L(); _.configure(o); setLights(o); _.setTemp(o.outerTemp || 2200, o.outerHue, o.outerSat); const c = buildOuter(LIGHT.outerK, o.caseStyle, caseMetal(o), caseOpenR(o), o.design && o.design.bezelInk); _.setTemp(o.temp || 2200, o.hue, o.hueSat); return c; }
  function glassLayer(o) { const _ = L(); _.configure(o); setLights(o); _.setTemp(o.outerTemp || 2200, o.outerHue, o.outerSat); return buildGlass(LIGHT.outerK, o.glassStyle); }

  // ---------- hands: sprites pointing at 12, pivot known — exactly what firmware rotates
  /* D43 P5d.2: an indicator that is not a hand -- a dot, a jewel, a star or a flare --
   * centred `at` px out from the pivot (0 on a slider, where it rides the slot itself).
   * It answers the { c, px, py } every hand sprite answers, so it turns, slides, casts and
   * bakes exactly as a hand does. */
  const MARKERS = { hand: 'Hand', dot: 'Dot', jewel: 'Jewel', star: 'Star', flare: 'Flare' };
  function markerSprite(kind, at, size, fin) {
    const pad = 3, ext = Math.ceil(at + size + pad), c = cv(2 * ext), x = c.getContext('2d');
    x.translate(ext, ext - at);
    if (kind === 'jewel') {
      const g = x.createRadialGradient(-size * 0.3, -size * 0.35, size * 0.1, 0, 0, size);
      g.addColorStop(0, '#ffd2d8'); g.addColorStop(0.35, '#e0213e'); g.addColorStop(1, '#5a0812');
      x.fillStyle = fin.m; x.beginPath(); x.arc(0, 0, size, 0, TAU); x.fill();
      x.fillStyle = g; x.beginPath(); x.arc(0, 0, size * 0.78, 0, TAU); x.fill();
      x.fillStyle = 'rgba(255,255,255,.75)'; x.beginPath(); x.arc(-size * 0.28, -size * 0.3, size * 0.16, 0, TAU); x.fill();
    } else if (kind === 'star' || kind === 'flare') {
      const d = kind === 'star' ? FLARE_SVG.star : FLARE_SVG.triangle, k = (2 * size) / 24;
      // the flare's apex points outward, away from the pivot, like a hand's tip
      x.save(); if (kind === 'flare') x.rotate(Math.PI); x.translate(-size, -size); x.scale(k, k);
      const g = x.createLinearGradient(0, 0, 24, 24); g.addColorStop(0, fin.b); g.addColorStop(0.5, fin.m); g.addColorStop(1, fin.a);
      x.fillStyle = g; x.fill(new Path2D(d)); x.lineWidth = 0.8 / k; x.strokeStyle = fin.edge; x.stroke(new Path2D(d)); x.restore();
    } else {
      const g = x.createRadialGradient(-size * 0.3, -size * 0.3, size * 0.1, 0, 0, size);
      g.addColorStop(0, fin.b); g.addColorStop(0.6, fin.m); g.addColorStop(1, fin.a);
      x.fillStyle = g; x.beginPath(); x.arc(0, 0, size, 0, TAU); x.fill();
      x.lineWidth = 0.8; x.strokeStyle = fin.edge; x.stroke();
    }
    return { c, px: ext, py: ext };
  }
  /* A free colour as a hand finish (owner, 2026-11-21): the colour itself is the body (what a
   * flat hand fills with), its tint and shade the highlight and the low side of the shaded hand's
   * gradient, and a deep shade its edge -- the same four stops every named finish carries. */
  const HAND_OUTLINE_MAX = 12;
  function colorFin(hex) {
    const v = parseInt(hex.slice(1), 16), ch = [(v >> 16) & 255, (v >> 8) & 255, v & 255];
    const mix = (t, k) => '#' + ch.map((q) => Math.round(q + (t - q) * k).toString(16).padStart(2, '0')).join('');
    return { a: mix(0, 0.45), m: hex.toLowerCase(), b: mix(255, 0.55), edge: 'rgba(' + ch.map((q) => Math.round(q * 0.2)).join(',') + ',.85)' };
  }
  function handFin(k) {
    const F = L().FIN;
    return ({
      blued: { a: '#0d1d48', m: '#24499a', b: '#7aa4ec', edge: 'rgba(4,8,22,.85)' },
      gilt: { a: F.brass.lo, m: F.brass.mid, b: F.brass.hi, edge: 'rgba(40,24,6,.8)' },
      black: { a: '#090908', m: '#1c1b19', b: '#5a5650', edge: 'rgba(0,0,0,.6)' },
      steel: { a: '#3a3e44', m: '#8d939b', b: '#f1f3f5', edge: 'rgba(10,12,14,.8)' },
      white: { a: '#b9b6ae', m: '#e8e5dd', b: '#ffffff', edge: 'rgba(18,18,18,.8)' },
      orange: { a: '#8f340b', m: '#de601c', b: '#ffb37c', edge: 'rgba(40,10,0,.8)' },
      red: { a: '#7a0b10', m: '#e8232d', b: '#ff9a9e', edge: 'rgba(30,0,2,.8)' },
      magenta: { a: '#6e0d47', m: '#ff2a9d', b: '#ffb0dc', edge: 'rgba(30,0,16,.8)' },
      yellow: { a: '#8a6a00', m: '#ffd21a', b: '#fff6b8', edge: 'rgba(30,20,0,.8)' },
      lime: { a: '#2d6b06', m: '#7dff4a', b: '#e2ffcf', edge: 'rgba(6,24,0,.8)' },
      mint: { a: '#1e7a5a', m: '#6ff0c0', b: '#ddfff2', edge: 'rgba(0,24,16,.8)' },
      cyan: { a: '#05616e', m: '#19d6ec', b: '#c4f8ff', edge: 'rgba(0,20,26,.8)' },
      violet: { a: '#2a0f73', m: '#8b46ff', b: '#d6c2ff', edge: 'rgba(12,0,34,.8)' },
      royal: { a: '#0a1c86', m: '#1f45e0', b: '#9db2ff', edge: 'rgba(2,6,32,.85)' },
      green: { a: '#064a1a', m: '#12b543', b: '#9ff2b6', edge: 'rgba(0,22,6,.85)' },
    })[k] || { a: '#0d1d48', m: '#24499a', b: '#7aa4ec', edge: 'rgba(4,8,22,.85)' };
  }
  function handParts(style, kind, len, w, tail, sec) {
    const Pp = [], cut = [];
    let span = Math.max(w * 1.6, 3.4), lumeFrom = null, lumeOnly = null, lumeIns = null;
    const poly = (pts) => (x) => { pts.forEach(([a, b], i) => (i ? x.lineTo(a, b) : x.moveTo(a, b))); x.closePath(); };
    const circ = (cx, cy, r) => (x) => { x.moveTo(cx + r, cy); x.arc(cx, cy, r, 0, TAU); };
    const thick = (pts, hwf) => (x) => {
      const Lt = [], Rt = [];
      pts.forEach((p, i) => { const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)], dx = b[0] - a[0], dy = b[1] - a[1], n = Math.hypot(dx, dy) || 1, nx = -dy / n, ny = dx / n, hh = typeof hwf === 'function' ? hwf(i / (pts.length - 1)) : hwf; Lt.push([p[0] + nx * hh, p[1] + ny * hh]); Rt.push([p[0] - nx * hh, p[1] - ny * hh]); });
      Lt.concat(Rt.reverse()).forEach(([a, b], i) => (i ? x.lineTo(a, b) : x.moveTo(a, b))); x.closePath();
    };
    const star = (cx, cy, ro, ri, n) => poly(Array.from({ length: n * 2 }, (_, i) => { const a = (i / (n * 2)) * TAU - Math.PI / 2, r = i % 2 ? ri : ro; return [cx + Math.cos(a) * r, cy + Math.sin(a) * r]; }));
    if (kind === 'second') {
      const cr = Math.max(w * 1.5, 3), cy = tail * 0.62, ss = sec || 'classic';
      const shaft = (y1, w0, w1) => Pp.push(poly([[-w0, tail], [-w1, y1], [w1, y1], [w0, tail]]));
      const cw = () => { Pp.push(circ(0, cy, cr)); if (style === 'breguet' || style === 'spade') cut.push(circ(0, cy, cr * 0.55)); };
      const big = (k) => Math.max(w * k, len * 0.018 * k);
      if (ss === 'lollipop') { const r = Math.max(w * 1.6, len * 0.03); shaft(-len, w * 0.34, w * 0.16); Pp.push(circ(0, -len * 0.8, r)); Pp.push(circ(0, tail * 0.62, r * 0.92)); span = Math.max(span, r + 1.5); }
      else if (ss === 'ring') { const r = big(1.4); shaft(-len, w * 0.3, w * 0.14); Pp.push(circ(0, -len * 0.8, r)); cut.push(circ(0, -len * 0.8, r * 0.6)); cw(); span = Math.max(span, r + 1.5); }
      else if (ss === 'arrowtip') { const a = big(1.15); shaft(-len * 0.88, w * 0.3, w * 0.16); Pp.push(poly([[-a, -len * 0.84], [0, -len], [a, -len * 0.84], [0, -len * 0.88]])); cw(); span = Math.max(span, a + 1.5); }
      else if (ss === 'paddle') { const a = big(0.85); shaft(-len, w * 0.3, w * 0.14); Pp.push(poly([[-a, -len * 0.6], [-a, -len * 0.84], [0, -len * 0.88], [a, -len * 0.84], [a, -len * 0.6]])); cw(); span = Math.max(span, a + 1.5); }
      else if (ss === 'bolt') {
        const z = big(1.1); Pp.push(thick([[0, tail], [0, -len * 0.3], [z, -len * 0.42], [-z, -len * 0.56], [z * 0.5, -len * 0.66], [0, -len * 0.74], [0, -len]], (t) => w * (0.32 - 0.18 * t)));
        Pp.push(poly([[-w * 0.18, -len * 0.98], [0, -len - 0.5], [w * 0.18, -len * 0.98]])); cw(); span = Math.max(span, z + w + 1.5);
      } else if (ss === 'boltarrow') {
        // the lightning bolt part-way out and a broad arrowhead at the tip
        const z = big(1.1), a = big(2.1); Pp.push(thick([[0, tail], [0, -len * 0.36], [z, -len * 0.46], [-z, -len * 0.58], [z * 0.5, -len * 0.67], [0, -len * 0.74], [0, -len * 0.86]], (t) => w * (0.34 - 0.14 * t)));
        Pp.push(poly([[-a, -len * 0.84], [0, -len], [a, -len * 0.84], [0, -len * 0.88]])); cw(); span = Math.max(span, a + w + 1.5);
      } else if (ss === 'crescent') { const R = cr * 1.6; shaft(-len, w * 0.3, w * 0.14); Pp.push(circ(0, tail * 0.55, R)); cut.push(circ(0, tail * 0.55 + R * 0.5, R * 0.85)); span = Math.max(span, R + 1.5); }
      else if (ss === 'star') { const R = cr * 1.9; shaft(-len, w * 0.3, w * 0.14); Pp.push(star(0, tail * 0.55, R, R * 0.45, 5)); span = Math.max(span, R + 1.5); }
      else if (ss === 'station') {
        const r = Math.max(w * 3.2, len * 0.095), yc = -len * 0.73, rw = Math.max(1.2, w * 0.95), tl = len * 0.33;
        Pp.push(poly([[-rw, tl], [-rw, yc], [rw, yc], [rw, tl]])); Pp.push(circ(0, yc, r));
        span = Math.max(span, r + 1.5);
      }
      else if (ss === 'flieger') {
        const r = Math.max(w * 1.8, len * 0.05), rw = Math.max(w * 0.42, len * 0.011);
        Pp.push(poly([[-rw, tail * 0.8], [-rw, -len + rw], [rw, -len + rw], [rw, tail * 0.8]])); Pp.push(circ(0, -len + rw, rw));
        [[-len * 0.85, 1], [0, 0.95], [tail * 0.8, 0.9]].forEach(([y, k]) => Pp.push(circ(0, y, r * k)));
        lumeOnly = [[-len * 0.85, 1], [0, 0.95], [tail * 0.8, 0.9]].map(([y, k]) => circ(0, y, r * k * 0.72));
        span = Math.max(span, r + 1.5);
      }
      else if (ss === 'disc') {
        // a lume disc in a ring two thirds out, and a paddle for the counterweight
        const r = Math.max(w * 2.6, len * 0.052), yc = -len * 0.67, pw = Math.max(w * 0.75, len * 0.016);
        shaft(-len, w * 0.3, w * 0.16); Pp.push(circ(0, yc, r)); Pp.push(poly([[-pw, tail * 0.42], [-pw, tail], [pw, tail], [pw, tail * 0.42]]));
        lumeOnly = [circ(0, yc, r - Math.max(1.2, r * 0.2))];
        span = Math.max(span, r + 1.5);
      }
      else if (ss === 'needle') { shaft(-len, w * 0.22, w * 0.07); Pp.push(circ(0, cy, cr * 1.3)); cut.push(circ(0, cy, cr * 0.6)); span = Math.max(span, cr * 1.3 + 1.5); }
      else { shaft(-len, w * 0.3, w * 0.14); cw(); }
      Pp.push(circ(0, 0, Math.max(w * 1.1, 2.4)));
      return { Pp, cut, span: Math.max(span, cr + 1.5), lumeOnly };
    }
    if (style === 'station') {
      const t2 = kind === 'sub' ? tail : len * 0.24;
      Pp.push(poly([[-w * 0.8, t2], [-w * 0.64, -len], [w * 0.64, -len], [w * 0.8, t2]]));
      span = Math.max(span, w * 0.8 + 1.5);
    } else if (style === 'aviator') {
      if (kind === 'hour') {
        Pp.push(poly([[-w * 0.5, 0], [-w * 0.54, -len * 0.52], [-w * 0.72, -len * 0.7], [-w * 1.55, -len * 0.765], [0, -len], [w * 1.55, -len * 0.765], [w * 0.72, -len * 0.7], [w * 0.54, -len * 0.52], [w * 0.5, 0]]));
        lumeFrom = -len * 0.53; span = Math.max(span, w * 1.55 + 1.5);
      } else {
        Pp.push(poly([[-w * 0.45, 0], [-w * 0.5, -len * 0.1], [-w * 1.75, -len * 0.82], [0, -len], [w * 1.75, -len * 0.82], [w * 0.5, -len * 0.1], [w * 0.45, 0]]));
        lumeFrom = -len * 0.2; span = Math.max(span, w * 1.75 + 1.5);
      }
      const Rr = kind === 'hour' ? Math.max(w * 1.3, len * 0.09) : Math.max(w * 1.5, len * 0.062);
      Pp.push(circ(0, 0, Rr)); cut.push(circ(0, 0, Rr * 0.64)); span = Math.max(span, Rr + 1.5);
    } else if (style === 'cathedral') {
      const y0 = -len * 0.2, y1 = -len * 0.8, L1 = y0 - y1, h2 = w * 1.25;
      Pp.push(poly([[-w * 0.24, tail], [-w * 0.2, y0 + 1], [w * 0.2, y0 + 1], [w * 0.24, tail]]));
      Pp.push(poly([[-w * 0.25, y0], [-h2, y0 - L1 * 0.18], [-h2 * 0.85, y0 - L1 * 0.62], [0, y1], [h2 * 0.85, y0 - L1 * 0.62], [h2, y0 - L1 * 0.18], [w * 0.25, y0]]));
      const dia = (yc, a, b) => poly([[0, yc - b], [a, yc], [0, yc + b], [-a, yc]]);
      cut.push(dia(y0 - L1 * 0.3, h2 * 0.5, L1 * 0.13), dia(y0 - L1 * 0.63, h2 * 0.32, L1 * 0.11), dia(y0 - L1 * 0.07, h2 * 0.22, L1 * 0.04));
      Pp.push(poly([[-w * 0.18, y1 + 2], [0, -len], [w * 0.18, y1 + 2]]));
      span = Math.max(span, h2 + 1.5);
    } else if (style === 'poire') {
      const R = w * 1.25, yc = -len * 0.58, yt = yc - R * 2.6;
      const pear = (k) => (x) => { const r = R * k, t = yc - (yc - yt) * k; x.moveTo(0, t); x.quadraticCurveTo(-r * 0.95, yc - r * 0.95, -r, yc); x.arc(0, yc, r, Math.PI, 0, true); x.quadraticCurveTo(r * 0.95, yc - r * 0.95, 0, t); x.closePath(); };
      Pp.push(poly([[-w * 0.22, tail], [-w * 0.18, yc], [w * 0.18, yc], [w * 0.22, tail]]));
      Pp.push(pear(1)); cut.push((x) => { x.save(); x.translate(0, -R * 0.12); pear(0.58)(x); x.restore(); });
      Pp.push(poly([[-w * 0.16, yt + 2], [0, -len], [w * 0.16, yt + 2]]));
      span = Math.max(span, R + 1.5);
    } else if (style === 'fleur') {
      const yc = -len * 0.72;
      Pp.push(poly([[-w * 0.22, tail], [-w * 0.17, yc], [w * 0.17, yc], [w * 0.22, tail]]));
      Pp.push((x) => { x.moveTo(0, yc + w * 0.4); x.quadraticCurveTo(-w * 1.05, yc - (len + yc) * 0.45, 0, -len); x.quadraticCurveTo(w * 1.05, yc - (len + yc) * 0.45, 0, yc + w * 0.4); x.closePath(); });
      [-1, 1].forEach((sd) => { Pp.push(circ(sd * w * 0.95, yc + w * 0.15, w * 0.58)); cut.push(circ(sd * w * 0.95, yc + w * 0.15, w * 0.24)); });
      Pp.push(poly([[-w * 0.8, yc + w * 0.8], [w * 0.8, yc + w * 0.8], [w * 0.8, yc + w * 1.15], [-w * 0.8, yc + w * 1.15]]));
      span = Math.max(span, w * 1.6 + 1.5);
    } else if (style === 'serpentine') {
      const pts = Array.from({ length: 40 }, (_, i) => { const t = i / 39, y = tail - (tail + len * 0.9) * t; return [Math.sin(t * Math.PI * 4) * w * 0.45 * (1 - t * 0.7) * Math.min(1, t * 4), y]; });
      Pp.push(thick(pts, (t) => w * (0.36 - 0.18 * t)));
      Pp.push(poly([[-w * 0.2, -len * 0.89], [0, -len], [w * 0.2, -len * 0.89]]));
      span = Math.max(span, w * 0.9 + 1.5);
    } else if (style === 'louis') {
      const yc = -len * 0.6;
      Pp.push(poly([[-w * 0.22, tail], [-w * 0.18, yc], [w * 0.18, yc], [w * 0.22, tail]]));
      [-1, 1].forEach((sd) => { Pp.push(circ(sd * w * 0.92, yc, w * 0.62)); cut.push(circ(sd * w * 0.92, yc, w * 0.3)); });
      Pp.push((x) => { x.moveTo(0, yc + w * 0.2); x.bezierCurveTo(-w * 1.25, yc - (len + yc) * 0.25, -w * 0.5, -len * 0.9, 0, -len); x.bezierCurveTo(w * 0.5, -len * 0.9, w * 1.25, yc - (len + yc) * 0.25, 0, yc + w * 0.2); x.closePath(); });
      cut.push((x) => { x.moveTo(0, yc - w * 0.6); x.quadraticCurveTo(-w * 0.4, yc - (len + yc) * 0.35, 0, yc - (len + yc) * 0.62); x.quadraticCurveTo(w * 0.4, yc - (len + yc) * 0.35, 0, yc - w * 0.6); x.closePath(); });
      span = Math.max(span, w * 1.6 + 1.5);
    } else if (style === 'broad') {
      if (kind === 'minute') {
        Pp.push(poly([[-w * 0.42, tail], [-w * 0.42, -len + w * 0.6], [0, -len], [w * 0.42, -len + w * 0.6], [w * 0.42, tail]]));
        cut.push(poly([[-w * 0.17, -len * 0.18], [-w * 0.17, -len + w * 1.4], [w * 0.17, -len + w * 1.4], [w * 0.17, -len * 0.18]]));
      } else {
        const hb = -len * 0.7;
        Pp.push(poly([[-w * 0.3, tail], [-w * 0.72, hb], [-w * 1.4, hb], [0, -len], [w * 1.4, hb], [w * 0.72, hb], [w * 0.3, tail]]));
        cut.push(poly([[-w * 0.12, -len * 0.14], [-w * 0.44, hb + w * 0.2], [w * 0.44, hb + w * 0.2], [w * 0.12, -len * 0.14]]));
      }
    } else if (style === 'baton') Pp.push(poly([[-w / 2, tail], [-w * 0.42, -len + w * 0.35], [0, -len], [w * 0.42, -len + w * 0.35], [w / 2, tail]]));
    else if (style === 'sword') Pp.push(poly([[-w * 0.22, tail], [-w * 0.55, -len * 0.18], [0, -len], [w * 0.55, -len * 0.18], [w * 0.22, tail]]));
    else if (style === 'leaf') Pp.push((x) => { x.moveTo(0, tail); x.quadraticCurveTo(-w * 1.5, -len * 0.42, 0, -len); x.quadraticCurveTo(w * 1.5, -len * 0.42, 0, tail); x.closePath(); });
    else if (style === 'dauphine') Pp.push(poly([[-w * 0.3, tail], [-w * 0.8, -len * 0.14], [0, -len], [w * 0.8, -len * 0.14], [w * 0.3, tail]]));
    else if (style === 'pencil') Pp.push(poly([[-w * 0.36, tail], [-w * 0.36, -len + w * 1.1], [0, -len], [w * 0.36, -len + w * 1.1], [w * 0.36, tail]]));
    else if (style === 'skeleton') {
      Pp.push(poly([[-w / 2, tail], [-w * 0.42, -len + w * 0.35], [0, -len], [w * 0.42, -len + w * 0.35], [w / 2, tail]]));
      cut.push(poly([[-w * 0.2, -len * 0.16], [-w * 0.15, -len + w * 1.3], [w * 0.15, -len + w * 1.3], [w * 0.2, -len * 0.16]]));
    } else if (style === 'framed') {
      /* An open frame: the hand is its outline, the dial shows through, and a lume strip
       * floats in each opening -- the body's slot and the head's window (a hexagon on the
       * hour, an arrowhead on the minute). Each part is a convex outline; the frame is the
       * whole hand with each part's inset cut out, the strip that inset again. */
      const area = (q) => q.reduce((s2, p, i) => { const n = q[(i + 1) % q.length]; return s2 + p[0] * n[1] - n[0] * p[1]; }, 0);
      const inset = (q, d) => {
        const k = area(q) > 0 ? 1 : -1, L2 = q.map((p, i) => { const n = q[(i + 1) % q.length], dx = n[0] - p[0], dy = n[1] - p[1], m = Math.hypot(dx, dy) || 1, nx = (-dy / m) * k, ny = (dx / m) * k; return [p[0] + nx * d, p[1] + ny * d, dx, dy]; });
        return L2.map((a, i) => { const b = L2[(i + L2.length - 1) % L2.length], den = b[2] * a[3] - b[3] * a[2]; if (Math.abs(den) < 1e-9) return [a[0], a[1]]; const u = ((a[0] - b[0]) * a[3] - (a[1] - b[1]) * a[2]) / den; return [b[0] + b[2] * u, b[1] + b[3] * u]; });
      };
      const hr = kind !== 'minute', a = w * (hr ? 0.56 : 0.66), b = w * (hr ? 1.28 : 1.9), y0 = -len * 0.1;
      const yn = -len * (hr ? 0.6 : 0.78), t = Math.max(1.4, w * 0.17), g = Math.max(1.5, w * 0.21);
      const head = hr ? [[-a, yn], [-b, -len * 0.67], [-b, -len * 0.88], [0, -len], [b, -len * 0.88], [b, -len * 0.67], [a, yn]]
        : [[-a, yn], [-b, -len * 0.81], [0, -len], [b, -len * 0.81], [a, yn]];
      const parts = [[[-a, y0], [-a, yn], [a, yn], [a, y0]], head], outer = [[-a, tail * 0.5], [-a, yn]].concat(head.slice(1, -1), [[a, yn], [a, tail * 0.5]]);
      const ring = (q, rev) => (x) => { const o = rev === area(q) > 0 ? q.slice().reverse() : q; o.forEach(([px, py], i) => (i ? x.lineTo(px, py) : x.moveTo(px, py))); x.closePath(); };
      // the holes wind against the outline, so the one nonzero fill leaves them open
      Pp.push((x) => { ring(outer, false)(x); parts.forEach((q) => ring(inset(q, t), true)(x)); });
      lumeOnly = parts.map((q) => ring(inset(q, t + g), false));
      lumeOnly.forEach((p) => Pp.push(p));
      lumeIns = 0.35; span = Math.max(span, b + 1.5);
    } else if (style === 'rails') {
      /* Twin rail: an open trapezoid widening from the arbour, its two long sides lumed
       * with the dial showing between them, and a triangle on its wide end. The hour's
       * triangle holds a lume disc; the minute's is lume to a blue frame. */
      const area = (q) => q.reduce((s2, p, i) => { const n = q[(i + 1) % q.length]; return s2 + p[0] * n[1] - n[0] * p[1]; }, 0);
      const inset = (q, d) => {
        const k = area(q) > 0 ? 1 : -1, L2 = q.map((p, i) => { const n = q[(i + 1) % q.length], dx = n[0] - p[0], dy = n[1] - p[1], m = Math.hypot(dx, dy) || 1, nx = (-dy / m) * k, ny = (dx / m) * k; return [p[0] + nx * d, p[1] + ny * d, dx, dy]; });
        return L2.map((a, i) => { const b = L2[(i + L2.length - 1) % L2.length], den = b[2] * a[3] - b[3] * a[2]; if (Math.abs(den) < 1e-9) return [a[0], a[1]]; const u = ((a[0] - b[0]) * a[3] - (a[1] - b[1]) * a[2]) / den; return [b[0] + b[2] * u, b[1] + b[3] * u]; });
      };
      const ring = (q, rev) => (x) => { const o = rev === area(q) > 0 ? q.slice().reverse() : q; o.forEach(([px, py], i) => (i ? x.lineTo(px, py) : x.moveTo(px, py))); x.closePath(); };
      // sized off the hand's length too: the photo's proportions, so a thin width still opens
      const hr = kind !== 'minute', n = Math.max(w * 0.85, len * (hr ? 0.056 : 0.031)), B = Math.max(w * (hr ? 2.1 : 1.8), len * (hr ? 0.17 : 0.068)), t = Math.max(1.2, n * 0.18), lt = 0.6;
      const y0 = -len * 0.1, yh = -len * (hr ? 0.68 : 0.8);
      const trap = [[-n, y0], [-B, yh], [B, yh], [n, y0]], tri = [[-B, yh], [0, -len], [B, yh]], hole = inset(trap, t);
      // the lume rails run up the opening's two long sides, as wide as its narrow end allows
      const sw = Math.max(1.5, (hole[3][0] - hole[0][0]) / 2 - 0.6);
      const side = (sd) => { const b0 = hole[sd < 0 ? 0 : 3], b1 = hole[sd < 0 ? 1 : 2]; return [b0, b1, [b1[0] - sd * sw, b1[1]], [b0[0] - sd * sw, b0[1]]]; };
      Pp.push(poly([[-n * 0.8, tail * 0.4], [-n, y0 + 0.5], [n, y0 + 0.5], [n * 0.8, tail * 0.4]]));
      // the trapezoid's frame: its outline with the opening wound against it
      Pp.push((x) => { ring(trap, false)(x); ring(hole, true)(x); });
      [-1, 1].forEach((sd) => Pp.push(ring(side(sd), false)));
      Pp.push(ring(tri, false));
      lumeOnly = [-1, 1].map((sd) => ring(inset(side(sd), lt), false));
      if (hr) { const a2 = Math.hypot(B, len + yh), rr = (B * (len + yh)) / (B + a2); lumeOnly.push(circ(0, -len + a2 * rr / B * 1, rr * 0.86)); }
      else lumeOnly.push(ring(inset(tri, t), false));
      lumeIns = 0.35; span = Math.max(span, B + 1.5);
    } else if (style === 'arrow') {
      Pp.push(poly([[-w * 0.18, tail], [-w * 0.14, -len * 0.74], [w * 0.14, -len * 0.74], [w * 0.18, tail]]));
      Pp.push(poly([[-w * 0.9, -len * 0.7], [0, -len], [w * 0.9, -len * 0.7], [0, -len * 0.78]]));
    } else if (style === 'spade') {
      const s = w * 1.15, y0 = -len * 0.58, y1 = -len * 0.86, ym = y1 + (y0 - y1) * 0.35;
      Pp.push(poly([[-w * 0.2, tail], [-w * 0.16, y0 + 2], [w * 0.16, y0 + 2], [w * 0.2, tail]]));
      Pp.push((x) => { x.moveTo(0, y0); x.bezierCurveTo(-s * 1.25, y0 + w * 0.3, -s * 1.1, ym, 0, y1); x.bezierCurveTo(s * 1.1, ym, s * 1.25, y0 + w * 0.3, 0, y0); x.closePath(); });
      Pp.push(poly([[-w * 0.14, y1 + 3], [0, -len], [w * 0.14, y1 + 3]]));
    } else if (style === 'crescent' || style === 'diamond' || style === 'sunburst' || style === 'pierced' || style === 'pennant') {
      // Pointer hand for a printed perimeter scale: a fine needle whose entire character
      // sits at the extreme tip, where it actually indicates. The needle stays narrow so it
      // never hides the numerals it is read against, which is also why w is the needle's
      // real thickness here -- a fraction of it would vanish at e-ink resolution.
      const R = Math.max(len * 0.085, w * 1.9), tip = [], orn = [], nsw = Math.max(w * 0.5, 1.5), cw = Math.max(w * 0.95, 2.2);
      let cy = -len + R, ny = cy;
      if (style === 'crescent') {
        // a moon at the tip whose opening faces OUTWARD, toward the scale it indicates: the
        // second disc is offset along the hand's own axis, so the tick being read sits in
        // the cup between the horns. cy is hung off the horn line rather than the disc
        // centre, because the reach is only real where there is ink to put the tick under.
        const d = R * 0.62, rc = R * 0.88, horn = (rc * rc - R * R - d * d) / (2 * d);
        cy = -len - horn; ny = cy + R * 0.4;
        orn.push(circ(0, cy, R)); tip.push(orn[0]); cut.push(circ(0, cy - d, rc));
      } else if (style === 'diamond') {
        const a = R * 0.78, b = R * 1.3; cy = -len + b;
        orn.push(poly([[0, cy - b], [a, cy], [0, cy + b], [-a, cy]])); tip.push(orn[0]);
        cut.push(poly([[0, cy - b * 0.5], [a * 0.42, cy], [0, cy + b * 0.5], [-a * 0.42, cy]]));
      } else if (style === 'sunburst') {
        const ro = R * 1.08; cy = -len + ro;
        orn.push(star(0, cy, ro, ro * 0.34, 8)); tip.push(orn[0]); orn.push(circ(0, cy, ro * 0.32)); tip.push(orn[1]);
      } else if (style === 'pierced') {
        const rp = R * 0.98; cy = -len + rp;
        orn.push(circ(0, cy, rp)); tip.push(orn[0]); cut.push(circ(0, cy, rp * 0.54));
      } else {
        const a = R * 1.02, b = R * 1.62; cy = -len + b * 0.62;
        orn.push(poly([[0, -len], [-a, -len + b], [0, -len + b * 0.6], [a, -len + b]])); tip.push(orn[0]);
      }
      // needle, and a lozenge counterweight outboard of the arbour so the hand balances.
      // ny is the needle's end: at the disc centre for the solid heads, sunk into the belly
      // for the crescent, whose middle is scooped out by the opening.
      Pp.push(poly([[-nsw, tail * 0.9], [-nsw * 0.55, ny], [nsw * 0.55, ny], [nsw, tail * 0.9]]));
      Pp.push(poly([[0, tail + cw * 0.85], [cw, tail * 0.55], [0, tail * 0.1], [-cw, tail * 0.55]]));
      orn.forEach((p) => Pp.push(p));
      span = Math.max(span, R * 1.15 + 1.5);
      lumeOnly = tip;
    } else {
      const cy = -len * 0.7, Ro = w * 1.3, Ri = w * 0.8;
      Pp.push(poly([[-w * 0.22, tail], [-w * 0.17, cy], [w * 0.17, cy], [w * 0.22, tail]]));
      Pp.push(circ(0, cy, Ro)); cut.push(circ(0, cy, Ri));
      Pp.push(poly([[-w * 0.24, cy - Ro * 0.85], [0, -len], [w * 0.24, cy - Ro * 0.85]]));
    }
    Pp.push(circ(0, 0, w * 0.95));
    return { Pp, cut, span, lumeFrom, lumeOnly, lumeIns };
  }
  /* The hand generator (owner, 2026-11-21; docs/specs/hand-gen-design.md): a drawn hand whose
   * silhouette is the author's numbers rather than one of HAND_STYLES' drawings. `g` is the hand
   * comp's `gen`; every field is optional and an absent one takes the default below. The blade
   * runs from the counterweight's end (y = +tail) through the pivot to the point (y = -len), its
   * half-width linear between the three (or one straight taper end to end), each end closed by
   * a half-ellipse whose depth is `round` of its half-width. A balance weight is a part of its
   * own, `over`: drawn after the hollow is cut, so a frame hand keeps a solid weight. Answers
   * handParts' shape, plus the tail it decided. */
  const GEN_HOLLOW_MAX = 0.9, GEN_WEIGHTS = { round: 'Round', square: 'Square', diamond: 'Diamond' };
  // a generated hand's numbers as a design keeps them: px to a tenth, only the fields that say something
  function canonGen(g) {
    const o = {}, px = (v) => Math.round(+v * 10) / 10, ok = (v) => v != null && v !== '' && isFinite(+v);
    ['tipW', 'tail', 'tailW'].forEach((k) => { if (ok(g[k]) && +g[k] >= 0) o[k] = px(Math.min(480, +g[k])); });
    if (g.straight === true) o.straight = true;
    if (ok(g.round) && +g.round !== 1) o.round = Math.round(Math.max(0, Math.min(1, +g.round)) * 100) / 100;
    if (ok(g.hollow) && +g.hollow > 0) o.hollow = Math.round(Math.min(GEN_HOLLOW_MAX, +g.hollow) * 100) / 100;
    const W = g.weight;
    if (W && typeof W === 'object') {
      const w = { shape: GEN_WEIGHTS[W.shape] ? W.shape : 'round' };
      if (ok(W.r) && +W.r > 0) w.r = px(Math.min(120, +W.r));
      if (ok(W.at)) w.at = px(Math.max(-480, Math.min(480, +W.at)));
      o.weight = w;
    }
    return o;
  }
  function genParts(g, len, w) {
    g = g || {};
    const num = (v, d) => (v != null && v !== '' && isFinite(+v) ? +v : d);
    const tipH = Math.max(0.25, num(g.tipW, 0.4 * w) / 2), tail = Math.max(0, num(g.tail, 0.16 * len));
    const tailH = Math.max(0.25, num(g.tailW, 2 * tipH) / 2), rnd = Math.max(0, Math.min(1, num(g.round, 1)));
    const straight = !!g.straight && tail > 0, hp = straight ? tailH + (tipH - tailH) * tail / (tail + len) : Math.max(0.25, w / 2);
    const blade = (k, inset) => (x) => {
      const a = tipH * k, b = hp * k, t = tailH * k, yT = -len + inset, yB = tail > 0 ? tail - inset : Math.min(0, -inset + b);
      x.moveTo(tail > 0 ? t : b, yB);
      if (!straight) x.lineTo(b, 0);
      x.lineTo(a, yT);
      x.ellipse(0, yT, a, Math.max(0.01, rnd * a), 0, 0, Math.PI, true);
      if (!straight) x.lineTo(-b, 0);
      const e = tail > 0 ? t : b;
      x.lineTo(-e, yB);
      x.ellipse(0, yB, e, Math.max(0.01, rnd * e), 0, Math.PI, 0, true);
      x.closePath();
    };
    const Pp = [blade(1, 0)], cut = [], over = [];
    const hol = Math.max(0, Math.min(GEN_HOLLOW_MAX, num(g.hollow, 0)));
    // hollow h cuts out a copy of the blade at (1 - h) of its width (Orb Studio's meaning, the spec's:
    // 0.4 leaves a frame round a cut-out 60% as wide), its ends pulled in by the frame's width
    if (hol > 0) { const fr = Math.max(0.6, hp * hol); cut.push(blade(1 - hol, 2 * fr)); }
    let span = Math.max(hp, tipH, tailH);
    const W = g.weight;
    if (W && typeof W === 'object') {
      const r = Math.max(0.5, num(W.r, 1.6 * w)), cy = -num(W.at, -tail), sh = GEN_WEIGHTS[W.shape] ? W.shape : 'round';
      over.push(sh === 'round' ? (x) => { x.moveTo(r, cy); x.arc(0, cy, r, 0, TAU); }
        : sh === 'square' ? (x) => { x.rect(-r, cy - r, 2 * r, 2 * r); }
        : (x) => { x.moveTo(0, cy - r); x.lineTo(r, cy); x.lineTo(0, cy + r); x.lineTo(-r, cy); x.closePath(); });
      span = Math.max(span, r);
    }
    let up = len, down = tail;
    if (W && typeof W === 'object') { const r = Math.max(0.5, num(W.r, 1.6 * w)), at = num(W.at, -tail); up = Math.max(up, at + r); down = Math.max(down, -at + r); }
    return { Pp, cut, over, span: span + 1.5, tail, up, down };
  }
  /* deco (owner, 2026-11-21), absent for every hand before it: { outline: { width, color, at } }
   * strokes the drawn hand's edge width px wide, centred on it (as Orb Studio draws its edge), or
   * with at 'out' rings it outside the edge, under the hand; { hollow: true } draws the hand
   * as its outline alone (a line along its edge and its cut-outs), in the outline's colour. The
   * plane grows by what of the outline lies outside the edge (half its width centred, all of it
   * 'out') on every side, and by nothing without one. */
  function handSprite(style, kind, len, w, fin, sec, lume, flat, deco) {
    const G0 = style === 'gen' ? genParts(deco && deco.gen, len, w) : null;
    const tail = G0 ? G0.tail : kind === 'second' ? len * 0.26 : kind === 'sub' ? len * 0.2 : len * 0.16;
    const { Pp, cut, span, lumeFrom, lumeOnly, lumeIns } = G0 || handParts(style, kind, len, w, tail, sec), over = (G0 && G0.over) || [];
    const xt = style === 'station' && kind !== 'sub' ? len * 0.24 - tail : kind === 'second' && sec === 'station' ? len * 0.33 - tail : 0;
    const ow = deco && deco.outline ? Math.max(0, Math.min(HAND_OUTLINE_MAX, +deco.outline.width || 0)) : 0, hollow = !!(deco && deco.hollow);
    const outside = ow > 0 && deco.outline.at === 'out';                 // owner, 2026-11-21: centred unless asked
    const P = Math.ceil(outside ? ow : ow / 2) + (hollow ? 1 : 0);
    const above = G0 ? Math.ceil(Math.max(0, G0.up - len)) : 0, below = G0 ? Math.ceil(Math.max(0, G0.down - tail)) : 0;   // a weight past either end
    const hw = Math.ceil(span + 3) + P, top = 3 + P + above, c = cv(hw * 2, Math.ceil(top + len + tail + Math.max(0, xt) + span + 4) + P + below), x = c.getContext('2d');
    const px = hw, py = top + len;
    x.translate(px, py);
    const out = cv(c.width, c.height), ox = out.getContext('2d');
    x.fillStyle = '#fff'; Pp.forEach((p) => { x.beginPath(); p(x); x.fill(); });
    x.globalCompositeOperation = 'destination-out'; cut.forEach((p) => { x.beginPath(); p(x); x.fill(); });
    if (over.length) { x.globalCompositeOperation = 'source-over'; over.forEach((p) => { x.beginPath(); p(x); x.fill(); }); }
    x.globalCompositeOperation = 'source-atop';
    let g;
    if (flat) { x.fillStyle = fin.m; x.fillRect(-hw, -py, hw * 2, c.height); }
    else {
      g = x.createLinearGradient(-w * 1.4, 0, w * 1.4, 0);
      g.addColorStop(0, fin.m); g.addColorStop(0.47, fin.b); g.addColorStop(0.5, fin.m); g.addColorStop(1, fin.a);
      x.fillStyle = g; x.fillRect(-hw, -py, hw * 2, c.height);
      g = x.createLinearGradient(0, -len, 0, tail);
      g.addColorStop(0, 'rgba(255,255,255,.1)'); g.addColorStop(0.6, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.25)');
      x.fillStyle = g; x.fillRect(-hw, -py, hw * 2, c.height);
    }
    if (lume && lume !== 'none' && lume !== 'auto') {
      const lc = cv(c.width, c.height), lx = lc.getContext('2d'), ins = lumeIns != null ? lumeIns : kind === 'second' ? 0.6 : Math.max(0.7, w * 0.2);
      lx.translate(px, py); lx.fillStyle = '#fff'; Pp.forEach((p) => { lx.beginPath(); p(lx); lx.fill(); });
      lx.globalCompositeOperation = 'destination-out'; lx.lineWidth = ins * 2; lx.lineJoin = 'round'; lx.strokeStyle = '#000'; lx.fillStyle = '#000';
      Pp.forEach((p) => { lx.beginPath(); p(lx); lx.stroke(); });
      cut.forEach((p) => { lx.beginPath(); p(lx); lx.fill(); lx.stroke(); });
      if (!lumeOnly) { lx.beginPath(); lx.arc(0, 0, Math.max(w * 1.5, 3.5), 0, TAU); lx.fill(); }
      if (lumeOnly) { lx.globalCompositeOperation = 'destination-in'; lx.beginPath(); lumeOnly.forEach((p) => p(lx)); lx.fill(); lx.globalCompositeOperation = 'destination-out'; }
      else if (kind === 'second') lx.fillRect(-hw, -len * 0.5, hw * 2, len * 0.5 + tail * 0.3); else lx.fillRect(-hw, lumeFrom != null ? lumeFrom : -len * 0.14, hw * 2, c.height);
      lx.globalCompositeOperation = 'source-in'; lx.fillStyle = lume; lx.fillRect(-hw, -py, hw * 2, c.height);
      if (!flat) { lx.globalCompositeOperation = 'source-atop'; } const lg = flat ? null : lx.createLinearGradient(-w, 0, w, 0); if (lg) { lg.addColorStop(0, 'rgba(255,255,255,.18)'); lg.addColorStop(0.5, 'rgba(255,255,255,0)'); lg.addColorStop(1, 'rgba(0,0,0,.16)'); lx.fillStyle = lg; lx.fillRect(-hw, -py, hw * 2, c.height); }
      x.globalCompositeOperation = 'source-over'; x.setTransform(1, 0, 0, 1, 0, 0); x.drawImage(lc, 0, 0); x.translate(px, py);
    }
    // the outline and the hollow hand: drawn from the same outline paths as the body
    const decorate = () => {
      if (!ow && !hollow) return { c: out, px, py };
      const r = cv(out.width, out.height), rx = r.getContext('2d'), oc = ow && isHex(deco.outline.color) ? deco.outline.color : ow ? '#000000' : fin.m;
      rx.translate(px, py); rx.lineJoin = 'round'; rx.strokeStyle = rx.fillStyle = oc;
      if (hollow) {
        rx.lineWidth = Math.max(1.5, ow);
        Pp.concat(cut, over).forEach((p) => { rx.beginPath(); p(rx); rx.stroke(); });
        return { c: r, px, py };
      }
      if (!outside) {
        // centred (Orb Studio's edge): half over the body, half outside it, along the edge and every cut-out
        rx.setTransform(1, 0, 0, 1, 0, 0); rx.drawImage(out, 0, 0); rx.translate(px, py);
        rx.lineWidth = ow;
        Pp.concat(cut, over).forEach((p) => { rx.beginPath(); p(rx); rx.stroke(); });
        return { c: r, px, py };
      }
      rx.lineWidth = 2 * ow;
      Pp.forEach((p) => { rx.beginPath(); p(rx); rx.fill(); rx.stroke(); });
      rx.globalCompositeOperation = 'destination-out'; cut.forEach((p) => { rx.beginPath(); p(rx); rx.fill(); });
      rx.globalCompositeOperation = 'source-over'; cut.forEach((p) => { rx.beginPath(); p(rx); rx.stroke(); });
      over.forEach((p) => { rx.beginPath(); p(rx); rx.fill(); rx.stroke(); });
      rx.setTransform(1, 0, 0, 1, 0, 0); rx.drawImage(out, 0, 0);
      return { c: r, px, py };
    };
    // dark edge underneath so the hand reads on any dial colour
    if (flat) { ox.drawImage(c, 0, 0); return decorate(); }
    ox.translate(px, py); ox.fillStyle = ox.strokeStyle = fin.edge || '#000'; ox.lineWidth = 1.3; ox.lineJoin = 'round';
    Pp.forEach((p) => { ox.beginPath(); p(ox); ox.fill(); ox.stroke(); });
    ox.globalCompositeOperation = 'destination-out'; ox.lineWidth = 0;
    cut.forEach((p) => { ox.beginPath(); p(ox); ox.save(); ox.clip(); ox.fillRect(-hw, -py, hw * 2, out.height); ox.restore(); });
    ox.globalCompositeOperation = 'source-over'; ox.strokeStyle = fin.edge || '#000'; ox.lineWidth = 1.3;
    cut.forEach((p) => { ox.beginPath(); p(ox); ox.stroke(); });
    over.forEach((p) => { ox.beginPath(); p(ox); ox.fill(); ox.stroke(); });
    ox.setTransform(1, 0, 0, 1, 0, 0); ox.drawImage(c, 0, 0);
    return decorate();
  }
  /* D41's ease, the same curves clock_view.c's ease_pose draws, read from the wall
   * clock instead of from state: how long since this row last stepped (the settle,
   * sin(pi*tau)) and how long since its domain began (a fan's or slide's flyback,
   * smoothstep back from the far end). null when nothing is easing at `t`. */
  function easeOf(kind, m) {
    const ms = Math.max(0, Math.min(1000, +m.ease || 0));
    if (!ms) return () => null;
    const unit = kind === 'hour' ? 3600 : kind === 'minute' ? 60 : 1;
    const n = m.cadence === 'jump' ? 1 : m.cadence === 'step' ? Math.max(1, +m.steps | 0) : 0;
    const settles = n && kind !== 'second', flies = m.path === 'retrograde' || m.path === 'slide-x' || m.path === 'slide-y' || m.path === 'slide';
    return (t) => {
      const h = t.getHours() % 12, mi = t.getMinutes(), s = t.getSeconds() + t.getMilliseconds() / 1000;
      const dom = kind === 'hour' ? h * 3600 + mi * 60 + s : kind === 'minute' ? mi * 60 + s : s;
      if (flies && dom * 1000 < ms) { const tau = (dom * 1000) / ms; return { fly: true, sm: tau * tau * (3 - 2 * tau) }; }
      if (settles) {
        const f = kind === 'hour' ? (mi * 60 + s) / 3600 : s / 60, into = f * n - Math.floor(f * n), since = ((into * unit) / n) * 1000;
        if (since < ms) return { fly: false, bump: Math.sin((Math.PI * since) / ms) };
      }
      return null;
    };
  }
  /* D41's turning disc: the hand IS an annulus printed with its own scale, value 0 at
   * 12 and counting clockwise, so turning it by start - value/domain brings the value
   * under a fixed index at `start`. Labels stand upright at that index. */
  const DISC_BAND = { hour: [104, 142], minute: [146, 182], second: [186, 218] };
  function discSprite(kind, ri, ro, m, fin) {
    const n = kind === 'hour' ? 12 : 60, pad = 2, c = cv(2 * ro + 2 * pad), x = c.getContext('2d'), o = ro + pad;
    const bg = m.discBg || '#0d0d12', ink = m.discInk || '#f2f2f2', acc = m.accent || fin.m || '#ff2d55';
    x.translate(o, o);
    x.beginPath(); x.arc(0, 0, ro, 0, TAU); x.arc(0, 0, ri, TAU, 0, true); x.fillStyle = bg; x.fill();
    x.lineWidth = 1.2; x.strokeStyle = acc; x.beginPath(); x.arc(0, 0, ro - 0.6, 0, TAU); x.stroke(); x.beginPath(); x.arc(0, 0, ri + 0.6, 0, TAU); x.stroke();
    const band = ro - ri, idx = rad(+m.start || 0), fs = legible(Math.max(8, Math.min(26, band * (kind === 'hour' ? 0.5 : 0.36))));
    const pitch = (TAU * (ri + band * 0.52)) / 12, wide = fs * 0.62 * 2 + 3, thinK = [1, 2, 3, 4, 6, 12].find((q) => pitch * q >= wide) || 12;
    for (let i = 0; i < n; i++) {
      const a = (TAU * i) / n, major = kind === 'hour' || i % 5 === 0;
      x.save(); x.rotate(a);
      x.fillStyle = major ? acc : ink; x.globalAlpha = major ? 1 : 0.55;
      x.fillRect(-(major ? 1.1 : 0.6), -ro + 2, major ? 2.2 : 1.2, band * (major ? 0.22 : 0.14));
      x.restore();
      if (!major) continue;
      const lbl = kind === 'hour' ? String(i || 12) : String(i).padStart(2, '0');
      // legibility: figures at LEGIBLE_PX at least, every k-th where twelve would collide
      if (((kind === 'hour' ? i : i / 5) % thinK) !== 0) continue;
      const rr = ri + band * 0.52, px = Math.sin(a) * rr, py = -Math.cos(a) * rr;
      x.save(); x.translate(px, py); x.rotate(a - idx);
      x.fillStyle = ink; x.font = '600 ' + fs.toFixed(1) + 'px ' + SANS; x.textAlign = 'center'; x.textBaseline = 'middle';
      x.fillText(lbl, 0, 0); x.restore();
    }
    return { c, px: o, py: o };
  }
  /* A hand's motion, applied: its turn (and a slide's offset) re-derived through the
   * drive twin, its sprite swapped for a disc on the disc path. A hand with no motion
   * keeps the turn buildHands gave it, so every older design draws as it did. */
  // the unit vector a slide travels along: across, up/down, or a slider face's own angle
  const slideVec = (m) => (m.path === 'slide-x' ? [1, 0] : m.path === 'slide-y' ? [0, 1] : [Math.cos(rad(+m.angle || 0)), Math.sin(rad(+m.angle || 0))]);
  const isSlide = (m) => !!m && (m.path === 'slide-x' || m.path === 'slide-y' || m.path === 'slide');
  function applyMotion(hd, hc, secT, design) {
    const m = hc.motion, dom = DRIVE_DOM[hd.kind];
    if (!motionOn(m) || !dom) return;
    // units come off the hand's own reading before any direction was applied: a fan's or a
    // slider's direction is the sign of its span, never a negated turn
    const vmax = dom[1], raw = hd.rawTurn || hd.turn, explicit = m.cadence && m.cadence !== 'inherit';
    // a GMT hand's zone offset is the hand's own (hc.offset, canonDesign keeps it there); the drive
    // twin reads it as m.off, so an own cadence keeps the zone rather than falling back to local time
    const mz = hd.kind === 'gmt' ? Object.assign({}, m, { off: gmtZone(hc) }) : m;
    const units = explicit ? (t) => driveUnits(hd.kind, mz, t)
      : hd.kind === 'second' ? (t) => secT(t) * 60 : (t) => raw(t) * vmax;
    hd.motion = Object.assign({ path: 'rotate', cadence: 'inherit' }, m);
    const slides = isSlide(m), V = slides ? slideVec(m) : null;
    const ez = easeOf(hd.kind, hd.motion);
    // D41 ease, the dial's own: a settle after each step, a flyback at the domain's start
    const eased = (t) => {
      const u = units(t), p = motionPose(hd.motion, vmax, u), e = ez(t);
      if (!e) return p;
      if (e.fly) {
        if (slides) { const [f0, tr] = slideGeom(hd.motion), o = f0 + tr * (1 - e.sm); return { a: 0, d: [V[0] * o, V[1] * o] }; }
        return { a: rad(+m.start || 0) + rad(m.span != null ? +m.span : 180) * (1 - e.sm) };
      }
      const dir = m.path === 'disc' ? -1 : (m.path === 'retrograde' && (+m.span || 180) < 0) ? -1 : slides && (+m.travel || 1) < 0 ? -1 : 1;
      if (slides) { const k = e.bump * 3 * dir; return { a: 0, d: [p.d[0] + V[0] * k, p.d[1] + V[1] * k] }; }
      return { a: p.a + rad(1.5) * e.bump * dir };
    };
    hd.turn = (t) => eased(t).a / TAU;
    if (slides) {
      hd.slide = (t) => eased(t).d;
      // a hand on a track points across it; a marker has no facing to keep
      hd.capR = 0; hd.rot = m.path === 'slide-y' ? Math.PI / 2 : m.path === 'slide' ? rad(+m.angle || 0) : 0;
    }
    if (m.path === 'disc') {
      const b = DISC_BAND[hd.kind] || DISC_BAND.hour;
      const ri = (m.ri != null ? +m.ri : b[0]) * (hd.sub ? 0.3 : 1), ro = (m.ro != null ? +m.ro : b[1]) * (hd.sub ? 0.3 : 1);
      hd.sp = discSprite(hd.kind, ri, ro, m, hd.fin); hd.capR = 0; hd.art = null; hd.artRot = 0; hd.noShadow = true; hd.disc = { ri, ro };
    }
    void design;
  }
  /* The scale a moving hand reads, printed by the hand itself so the two can never
   * disagree: a retrograde fan gets its arc just inside its tip, a slide gets its
   * track along the tip's line. Static ink, so it joins the dial plane the bake plates. */
  /* The fixed index a disc is read against. It has to sit ABOVE the turning discs, and
   * the crystal is the one plane the device stacks over every hand, so it rides there. */
  function paintDiscIndex(x, hands) {
    const ds = hands.filter((h) => h.disc);
    if (!ds.length) return;
    const byIdx = {};
    ds.forEach((h) => { const k = (+h.motion.start || 0) + '@' + h.x.toFixed(1) + ',' + h.y.toFixed(1); (byIdx[k] = byIdx[k] || []).push(h); });
    Object.values(byIdx).forEach((g) => {
      const h0 = g[0];
      paintIndex(x, { x: h0.x, y: h0.y, a: rad(+h0.motion.start || 0), r0: Math.min(...g.map((h) => h.disc.ri)) - 4, r1: Math.max(...g.map((h) => h.disc.ro)) + 4,
        style: h0.lineOnly ? 'laser' : 'lens', color: h0.motion.accent || '#ff2d55', thick: 2, glow: 1, hw: null });
    });
  }
  /* one index on the crystal: from r0 to r1 out of (x, y) at `a` (radians clockwise from 12). A
   * line; a laser (the line glowing, with a pip at each end); the laser under a smoked lens; the
   * pips alone; or an open frame round the reading. hw is the lens's or frame's half-width. */
  function paintIndex(x, ix) {
    const a = ix.a - Math.PI / 2, ux = Math.cos(a), uy = Math.sin(a), nx = -uy, ny = ux, { r0, r1 } = ix, acc = ix.color;
    const hw = ix.hw != null ? ix.hw : Math.max(10, (r1 - r0) * 0.07), P = (r, s) => [ix.x + ux * r + nx * s, ix.y + uy * r + ny * s];
    x.save();
    // a smoked lens across the bands (not for a plain line index), then the laser line and its two pips
    if (ix.style === 'lens') {
      x.fillStyle = 'rgba(255,255,255,0.07)'; x.strokeStyle = 'rgba(255,255,255,0.35)'; x.lineWidth = 1;
      x.beginPath(); x.moveTo(...P(r0, hw)); x.lineTo(...P(r1, hw)); x.lineTo(...P(r1, -hw)); x.lineTo(...P(r0, -hw)); x.closePath();
      x.fill(); x.stroke();
    }
    if (ix.glow > 0) { x.shadowColor = acc; x.shadowBlur = 8 * ix.glow; }
    x.strokeStyle = acc; x.lineWidth = ix.thick;
    if (ix.style === 'frame') { x.lineJoin = 'round'; x.beginPath(); x.moveTo(...P(r0, hw)); x.lineTo(...P(r1, hw)); x.lineTo(...P(r1, -hw)); x.lineTo(...P(r0, -hw)); x.closePath(); x.stroke(); }
    else if (ix.style !== 'pips') { x.beginPath(); x.moveTo(...P(r0, 0)); x.lineTo(...P(r1, 0)); x.stroke(); }
    if (ix.style === 'laser' || ix.style === 'lens' || ix.style === 'pips') {
      const k = ix.thick / 2;
      x.fillStyle = acc;
      [[r0, -1], [r1, 1]].forEach(([r, sg]) => {
        const bx = ix.x + ux * r, by = ix.y + uy * r;
        x.beginPath(); x.moveTo(bx - ux * 9 * k * sg + nx * 7 * k, by - uy * 9 * k * sg + ny * 7 * k); x.lineTo(bx, by); x.lineTo(bx - ux * 9 * k * sg - nx * 7 * k, by - uy * 9 * k * sg - ny * 7 * k); x.closePath(); x.fill();
      });
    }
    x.restore();
  }
  // every hand the design places, in natural depth order: the order of design.comps. A hand on
  // a sub-dial the layout does not have (removed, or not a sub-dial) is not drawn.
  const handComps = (design) => ((design && design.comps) || []).filter((c) => c.type === 'hand' && HAND_SHOWS[c.shows]);
  function handSlots(lay, design) {
    const subs = {}; lay.subs.forEach((s) => { subs[s.id] = s; });
    return handComps(design).filter((c) => !c.host || c.host === 'dial' || subs[c.host])
      .map((c) => ({ id: c.id, kind: c.shows, sub: !!(c.host && c.host !== 'dial'), host: c.host && c.host !== 'dial' ? c.host : 'dial' }));
  }
  /* D43 P5e (owner amendment 2 and the refinement to it): does anything below this face
   * actually pass under it? A face's ink is the plate it paints plus the rim and the drop it
   * wears: a round face's circle, or a slider's plate about its own centre (the lens scales
   * the whole dial alike, so one radius in layout space answers for every case).
   * A hand's reach is the disc it sweeps about its OWN arbour: the farthest corner of the
   * sprite it ships, plus the length of the track it rides when it slides. A wheel's reach is
   * its VISIBLE disc: what its cutouts show, or the whole disc only when it is exposed -- a
   * wheel whose hidden part lies under the face but whose window does not does not lift it.
   * Only the dial's own wheels are ever below a face: one hosted on this face is covered by
   * it, one on another face is not below this one. Pure: no canvas reads beyond a sprite's own
   * box, so the node suites hold the verdict directly. */
  const faceInk = (s) => ({ x: s.x, y: s.y, r: (s.form === 'slider' && s.slide ? Math.hypot(s.slide.hl, s.slide.hh) : s.r) + 4 });
  const handReach = (h) => {
    const sp = h.sp;
    let r = sp && sp.c ? Math.max(Math.hypot(sp.px, sp.py), Math.hypot(sp.c.width - sp.px, sp.py),
                                  Math.hypot(sp.px, sp.c.height - sp.py), Math.hypot(sp.c.width - sp.px, sp.c.height - sp.py))
      : +h.len || 0;
    if (isSlide(h.motion)) r += Math.abs(slideGeom(h.motion)[1]);
    return r;
  };
  const holeReaches = (hole, ink) => (inside(hole, ink.x, ink.y, 0) ? true
    : holePts(hole).some((p) => Math.hypot(p[0] - ink.x, p[1] - ink.y) < ink.r));
  // the hands' reach, by id: built with the layout, and stashed by buildHands before it asks
  // for the draw order, so liveSeq never has to build a second set of hands
  function handMap(lay, design) {
    if (!lay.__reach && !lay.__hands) buildHands(lay, design, 'breguet', 'blued', null);
    if (lay.__reach) return lay.__reach;
    const m = {}; (lay.__hands || []).forEach((h) => { m[h.id] = h; });
    return m;
  }
  /* { lifts, by }: the ONE verdict liveSeq folds or lifts by. `below` is the list of hand ids
   * lower in the sequence than the face; the dial's wheels are below every face, so they count
   * whatever the order says. `by` names the first layer found lifting it. */
  function faceReach(lay, design, faceId, below) {
    const s = (lay.subs || []).find((q) => String(q.id) === String(faceId));
    if (!s) return { lifts: false, by: null };
    const ink = faceInk(s), hm = handMap(lay, design);
    for (let i = 0; i < (below || []).length; i++) {
      const h = hm[below[i]];
      if (!h || h.host === s.id) continue;                                  // a hand never lifts its own face
      if (Math.hypot(h.x - s.x, h.y - s.y) < handReach(h) + ink.r) return { lifts: true, by: h.id };
    }
    for (let i = 0; i < (lay.wheels || []).length; i++) {
      const w = lay.wheels[i];
      if (w.host && w.host !== 'dial') continue;                            // only the dial's own wheels lie under every face
      const over = w.exposed ? Math.hypot(w.x - s.x, w.y - s.y) < w.r + ink.r
        : (w.holes || []).some((hole) => holeReaches(hole, ink));
      if (over) return { lifts: true, by: w.id };
    }
    return { lifts: false, by: null };
  }
  /* D43 P5d: the draw order, bottom first. A sub-dial's hands ride its face: the group
   * of a face left on the dial sits under the live band, its hands in comps order, and a
   * face the author lifted among the dial's hands carries its own hands with it.
   * design.order names the live band only: the dial's own hands, and 'comp:<id>' for a
   * lifted face. Dial hands it does not name are appended on top, so a dial with no
   * order draws its sub-dial hands first and then the dial's, in comps order. */
  function liveSeq(lay, design) {
    const slots = handSlots(lay, design), subs = {}, own = {};
    lay.subs.forEach((s) => { subs[s.id] = 1; });
    slots.forEach((h) => { if (h.sub) (own[h.host] = own[h.host] || []).push(h.id); });
    const dialHands = slots.filter((h) => !h.sub).map((h) => h.id), live = [], seen = {};
    (design.order || []).forEach((e) => {
      const id = String(e);
      if (dialHands.includes(id) && !seen[id]) { live.push({ kind: 'hand', id }); seen[id] = 1; }
      else if (id.indexOf('comp:') === 0 && subs[id.slice(5)] && !seen[id]) {
        /* D43 P5e: an ordered face keeps the position the author gave it, but it only SHIPS as
         * a still row there when something below it passes under it. With nothing reaching it
         * the entry is a fold: the face stays with the plate wherever the order names it. */
        const sid = id.slice(5), under = live.filter((x) => x.kind === 'hand').map((x) => x.id);
        live.push(faceReach(lay, design, sid, under).lifts ? { kind: 'sub', id: sid } : { kind: 'fold', id: sid });
        seen[sid] = 1;
      }
    });
    dialHands.forEach((id) => { if (!seen[id]) live.push({ kind: 'hand', id }); });
    /* A face the author left on the dial has no HAND below it -- the group of faces on the dial
     * rides under the whole live band -- but the dial's wheels lie under every face, and one
     * whose visible area reaches the ink lifts it. It ships at the bottom of the live band,
     * just over the plate, with its own hands on it (Ruling 2). */
    const reachers = [];
    lay.subs.forEach((s) => {
      if (seen['comp:' + s.id]) return;
      const r = faceReach(lay, design, s.id, []);
      if (r.lifts) reachers.push({ kind: 'sub', id: s.id });
    });
    if (reachers.length) {
      let at = live.findIndex((e) => e.kind === 'hand');
      live.splice(at < 0 ? live.length : at, 0, ...reachers);
    }
    const lifted = {}; live.forEach((e) => { if (e.kind === 'sub') lifted[e.id] = 1; });
    const out = [];
    lay.subs.forEach((s) => { if (!lifted[s.id]) (own[s.id] || []).forEach((id) => out.push({ kind: 'hand', id })); });
    live.forEach((e) => { out.push(e); if (e.kind === 'sub') (own[e.id] || []).forEach((id) => out.push({ kind: 'hand', id })); });
    return out;
  }
  // every drawn hand, bottom first: the live sequence without its faces
  function handOrder(lay, design) { return liveSeq(lay, design).filter((e) => e.kind === 'hand').map((e) => e.id); }
  function buildHands(lay, design, defStyle, defFin, tick) {
    const secT = tickTurn(tick === 'sweep' || !tick ? 0 : +tick);
    const all = {};
    const pickS = (hc, df) => (hc.style && hc.style !== 'auto' ? hc.style : df || defStyle), pickF = (hc) => (hc.finish && hc.finish !== 'auto' ? hc.finish : defFin), pickL = (hc) => (hc.lume && hc.lume !== 'auto' ? hc.lume : design.handLume), pickFlat = (hc) => (hc.shade && hc.shade !== 'auto' ? hc.shade : design.handShade || '3d') === 'flat';
    const baseTurn = (k, hc) => (k === 'second' ? secT : k === 'gmt' ? gmtTurn(gmtZone(hc)) : TURN[k]);
    const subOf = {}; lay.subs.forEach((s) => { subOf[s.id] = s; });
    // Uploaded art replaces the drawn hand wholesale. It still answers { c, px, py },
    // so drawHands, the shadow silhouette and the manifest record need no branch --
    // and the metal hub cap steps aside because the art carries its own. fitTo asks
    // the ink's own tip to land at len, the reach of the drawn hand of this role, so
    // the Length slider reads the same for an upload at any source resolution.
    const artOf = (hc, len, aim) => (hc.art && assetReady(hc.art) ? handSpriteAsset(hc.art, Object.assign({ maxW: 2 * len + 8, maxH: 2 * len + 8, pivotX: hc.pivotX, pivotY: hc.pivotY, zoom: hc.zoom, fitTo: len, rot0: +hc.rot0 || 0 }, aim != null ? { aimRad: aim } : {})) : null);
    const dims = HAND_DIMS;
    // A hand on the dial that reads a calendar scale reaches the ring that feeds it: with
    // a perimeter printed its tip lands on the ticks, without one it stops short of the
    // chapter print. The default tip names the data the hand carries, so the dial reads
    // without a legend -- sun for the 24-hour, diamond for the second-zone GMT, crescent
    // for the day, pennant for the date and the month.
    const CAL_DEF = { hours24: 'sunburst', gmt: 'diamond', day: 'crescent', date: 'pennant', month: 'pennant' };
    // length applies ONLY with no ring printed, where the tip must fall inside the chapter
    // print -- the numerals print at 181..190 depending on the style, so these stop at
    // 161..174 and the heads land at different radii instead of one clump.
    const CAL_DIM = CAL_DIMS;
    /* Owner, 2026-11-05: a hand stands anywhere. Its arbour is its own place (angle and
     * distance about the centre it is aligned to: the dial's, or a sub-dial's, exactly as a
     * wheel is placed), and its zero, direction, path and look are its own. A sub-dial it is
     * aligned to lends that centre, its layer and the default reach of a hand that fits it --
     * nothing else: no tilt, no print direction, no fan or slot, no style (canonDesign moved
     * what older designs inherited onto each hand, once). */
    handSlots(lay, design).forEach((slot) => {
      const k = slot.kind, id = slot.id, hc = handComps(design).find((c) => c.id === id) || {};
      const fin = isHex(hc.color) ? colorFin(hc.color) : handFin(pickF(hc)), g = (lay.G && lay.G[id]) || { x: C, y: C }, s = slot.sub ? subOf[slot.host] : null, num = (v) => v != null && v !== '' && isFinite(+v);
      /* A hand's own px (owner, 2026-11-06): length to the tip, width, the arbour cap. A hand that
       * names none (one just added) takes the figures a hand of its kind was drawn at: a centre
       * hand's share of a 205 px reach, a calendar hand's, or one that fits the face it is on. */
      const sec = k === 'second', cal = !dims[k], small = hc.proportion === 'small' || (!num(hc.length) && !!s && !sec);
      const dl = s ? (s.r - 5) * 0.93 : cal ? 205 * CAL_DIM[k][0] : Math.min(216, 205 * dims[k][0]);
      const dw = s ? (sec ? Math.max(1.8, s.r * 0.026) : Math.max(3, s.r * 0.07)) : cal ? Math.max(1.7, 205 * CAL_DIM[k][1]) : Math.max(sec ? 1.8 : 2.5, 205 * dims[k][1]);
      const len = num(hc.length) ? Math.max(0, +hc.length) : dl, w = num(hc.width) ? Math.max(0.3, +hc.width) : dw;
      const dc = s ? Math.max(2.6, w * 1.2) : cal ? Math.max(2.2, w * 1.1) : sec && (hc.sec || design.secStyle) === 'flieger' ? 2.4 : 205 * 0.034;
      // a calendar hand's tip names its data by default (a small one takes the hand set's style)
      const calTip = cal && !small, style = pickS(hc, calTip ? CAL_DEF[k] : null), marker = MARKERS[style] && style !== 'hand' ? style : null;
      const art = marker ? null : artOf(hc, len), sprite = small ? 'sub' : sec ? 'second' : cal ? 'hour' : k;
      const sp = art || (marker ? markerSprite(marker, len, w, fin) : handSprite(style, sprite, len, w, fin, calTip ? null : hc.sec || design.secStyle, pickL(hc), pickFlat(hc),
        hc.outline || hc.color === 'none' || style === 'gen' ? { outline: hc.outline || null, hollow: hc.color === 'none', gen: style === 'gen' ? hc.gen || {} : null } : undefined));
      const base = baseTurn(k, hc);
      all[id] = { id, kind: k, host: s ? s.id : 'dial', x: g.x, y: g.y, rot: 0, sp, flat: pickFlat(hc), turn: base,
        capR: art || marker ? 0 : num(hc.cap) ? Math.max(0, +hc.cap) : dc, fin, art: art || null, shc: hc.shadow && typeof hc.shadow === 'object' ? hc.shadow : null, trim: !art && !marker && (style === 'gen' || !!hc.outline || hc.color === 'none'), artRot: art ? rad(+hc.rot0 || 0) : 0, len, wpx: w, sub: !!s, marker: marker || undefined,
        scale: hc.scale && hc.scale.style && hc.scale.style !== 'none' ? hc.scale : null };
      // the hand's own direction (else the dial's) and its own zero; its path is its motion's
      const hd = all[id];
      hd.rawTurn = hd.turn;
      const dir = hc.dir === 'cw' || hc.dir === 'ccw' ? hc.dir : design.dir === 'ccw' ? 'ccw' : 'cw';
      hd.dir = dir;
      if (dir === 'ccw') { const raw = hd.rawTurn; hd.turn = (d) => -raw(d); }
      if (hc.start != null && hc.start !== '' && +hc.start) hd.rot = rad(+hc.start);
      const m = hc.motion || {}, onTrack = m.path === 'slide' || m.path === 'slide-x' || m.path === 'slide-y';
      applyMotion(hd, hc, secT, design);
      // a sweep or a slide runs the way its span or travel is signed: that is its direction
      if (m.path === 'retrograde') hd.dir = (m.span != null ? +m.span : 180) < 0 ? 'ccw' : 'cw';
      else if (onTrack) hd.dir = (+m.travel || 1) < 0 ? 'ccw' : 'cw';
    });
    lay.__reach = all;                                        // P5e: faceReach reads the hands off this pass, not a second one
    const list = handOrder(lay, design).filter((id) => all[id]).map((id) => all[id]);
    // each hand sits higher than the one below it, so shadows lengthen up the stack; the cap crowns the top hand of each arbor
    const top = {}, key = (h) => h.x.toFixed(1) + ',' + h.y.toFixed(1);
    list.forEach((h, i) => { top[key(h)] = i; h.h = 2.2 + i * 1.1; });
    list.forEach((h, i) => (h.cap = top[key(h)] === i ? h.capR : 0));
    // Split the caps by seat. The dial's crown rides the crystal (drawCaps) so its light
    // stays fixed and it clears every hand. Every other capped arbour is baked into its
    // own hand plate, which is the only seat the wire carries for a pointer that turns:
    // a disc at the pivot is invariant under the turn, and the rows above still cover it.
    const crown = topCap(list);
    list.forEach((h) => { if (h.cap && h !== crown) capIntoSprite(h); });
    return list;
  }
  const HT = { c: null };
  /* The absolute angle the device turns this hand to: its own data turn, the tilt of
   * the subdial it is mounted on, and the author's facing correction for uploaded art
   * (an image need not have been drawn pointing at 12). ONE function, so the shadow
   * silhouette, the stage hit test, the alignment guide and the kit's
   * zeroRotationDeg can never disagree about where a hand points. */
  // where the arbour stands this instant: its seat, plus a slide's travel (D41)
  const handXY = (hd, date) => { if (!hd.slide || hd.freeze != null) return [hd.x, hd.y]; const d = hd.slide(date); return [hd.x + d[0], hd.y + d[1]]; };
  const handAngle = (hd, date) => (hd.freeze != null ? hd.freeze : hd.turn(date) * TAU) + (hd.rot || 0) + (hd.artRot || 0);
  // the standing offset that ships in the manifest, in degrees, so the firmware adds
  // the same facing the composer preview applies
  const handZeroDeg = (hd) => +((((hd.rot || 0) + (hd.artRot || 0)) * 180) / Math.PI).toFixed(2);
  /* Point-in-sprite test in the hand's own turned frame. The pivot may sit outside
   * the ink, so the box is anchored on the pivot rather than on the canvas corner. */
  function handHit(hd, x, y, date, m) {
    if (!hd || !hd.sp) return false;
    const a = handAngle(hd, date), c = Math.cos(-a), s = Math.sin(-a);
    const [hx, hy] = handXY(hd, date), dx = x - hx, dy = y - hy, lx = dx * c - dy * s, ly = dx * s + dy * c;
    const pad = m == null ? 2.5 : m;
    return lx >= -hd.sp.px - pad && lx <= hd.sp.c.width - hd.sp.px + pad
      && ly >= -hd.sp.py - pad && ly <= hd.sp.c.height - hd.sp.py + pad;
  }
  /* Two shadow gates, because the two kinds cost different things.
   *
   * `op` (shOp) is the STATIC gate: the drop a raised or sunken subdial throws,
   * the aperture inner shade, the chapter relief. All of it lands in the art at
   * bake time, so the glass pays nothing extra per tick.
   *
   * `mv` (shMove) is the MOVING gate: the dark twin that turns with each hand,
   * shipped as its own row (FORMAT 2's shadow record, FORMAT 3's AUX_F_SHADOW
   * twin). It doubles the re-blit bill on every tick whose wedge crosses a
   * sealed plate, which is why "Cast shadows off" must reach this one and only
   * this one. shOp 0 flattens the art as well, and that is the author's other
   * choice, not the same one. */
  // the dial's shadow colour (owner, 2026-11-21: cfg.shColor), as r,g,b for an rgba(); black unset
  const shadowRgb = (hex) => (isHex(hex) ? [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(',') : '0,0,0');
  function shadowCfg(o, Lt) {
    const auto = !(+o.shAngle >= 0), a = auto ? Lt.outer + Math.PI : rad(+o.shAngle - 90);
    return { col: shadowRgb(o.shColor), dir: [Math.cos(a), Math.sin(a)], deg: Math.round((((a * 180) / Math.PI + 90) % 360 + 360) % 360), auto, dist: o.shDist == null ? 1 : +o.shDist, blur: o.shBlur == null ? 1 : +o.shBlur, op: o.shOp == null ? 1 : +o.shOp, rel: o.shRelief == null ? 1 : +o.shRelief, mv: o.shMove == null ? 1 : +o.shMove, kk: Math.min(1.5, Lt.outerK) };
  }
  /* E1 (owner, 2026-11-26): every hand casts its OWN shadow -- its distance, softness, opacity,
   * colour and whether it casts at all (schema 4's hand.shadow). The direction and the outer
   * light's strength (dir, kk) stay the watch's: one light. A hand that names no shadow casts the
   * dial's (a schema-3 design held in memory, or the defaults), and the bake's no-shadow pass
   * (zero) silences every hand alike. */
  function handSh(hd, SH) {
    const o = hd && hd.shc;
    if (!o || SH.zero) return SH;
    return { dir: SH.dir, kk: SH.kk, col: shadowRgb(o.color), dist: o.dist == null ? 1 : +o.dist, blur: o.blur == null ? 1 : +o.blur, op: o.op == null ? 1 : +o.op, mv: o.off === true ? 0 : 1 };
  }
  /* Canvas casts shadows in DEVICE space: shadowOffsetX/Y and shadowBlur ignore the CTM.
   * compose eases the "no case" opening through one scale about the centre and the chapter
   * pull-in pushes another, so every live cast here pre-multiplies its distances by the
   * CTM's own scale -- sqrt|det|, so a translate or a rotate cannot stretch a distance.
   * Without this the hand's cast stays full size (and, offset by the 3000px silhouette
   * stand-in, drifts by OFF*(1-k)) while the hand shrinks: the projection peels off and
   * the hand reads as lifted off the dial the moment the opening slider moves. */
  const devS = (x) => { const m = x.getTransform && x.getTransform(); if (!m) return 1; const s = Math.sqrt(Math.abs(m.a * m.d - m.b * m.c)); return s > 1e-6 ? s : 1; };
  function drawHands(ctx, hands, date, Lt, SH) {
    SH = SH || shadowCfg({}, Lt);
    const [ax, ay] = SH.dir, kk = SH.kk, sk = devS(ctx);
    if (!HT.c) HT.c = cv(S);
    const t = HT.c.getContext('2d');
    hands.forEach((hd) => {
      // The moving gate only: every cast here belongs to a hand, so it turns with
      // the hand and the device repaints it every tick. op 0 already zeroes the
      // alpha; mv 0 skips the passes outright, which is the point of the switch.
      // Each hand's own (E1): its distance, softness, opacity, colour and gate.
      const HS = handSh(hd, SH), dm = HS.dist, bm = HS.blur, om = HS.op, mv = HS.mv == null ? 1 : HS.mv;
      t.setTransform(1, 0, 0, 1, 0, 0); t.clearRect(0, 0, S, S);
      const [hx, hy] = handXY(hd, date);
      t.translate(hx, hy); t.rotate(handAngle(hd, date)); t.drawImage(hd.sp.c, -hd.sp.px, -hd.sp.py);
      const h = hd.h;
      if (mv > 0.01 && !hd.noShadow) [[ax * 1.6 * h * dm, ay * 1.6 * h * dm, 1.4 * h * bm, Math.min(1, 0.5 * kk * om)], [ax * 0.4 * h * dm, (ay * 0.4 * h + 0.3 * h) * dm, 0.6 * h * bm, Math.min(1, 0.35 * om)]].forEach(([ox, oy, b, a]) => {
        ctx.save(); ctx.shadowColor = `rgba(${HS.col || '0,0,0'},${a})`; ctx.shadowBlur = b * sk; ctx.shadowOffsetX = (OFF + ox) * sk; ctx.shadowOffsetY = oy * sk;
        ctx.drawImage(HT.c, -OFF, 0); ctx.restore();
      });
      ctx.drawImage(HT.c, 0, 0);
      // No cap is painted here. Every capped arbour now carries its hub where the wire can
      // carry it: the crown on the crystal (drawCaps), each lower arbour inside its own hand
      // plate (capIntoSprite). A trail at this seat was the preview-only artifact the device
      // could never reproduce, and it would now double-bake a disc the sprite already holds.
    });
  }
  /* The cap's dome, and the screw that sits in it. Split in two because the crystal seat
   * casts a shadow off the dome alone, while the plate seat casts none. Both seats use
   * these, so a hub reads the same whichever plane ends up carrying it. */
  function capDome(ctx, cx, cy, r, f, flat) {
    let g = f.m;
    if (!flat) { g = ctx.createRadialGradient(cx - r * 0.35, cy - r * 0.35, r * 0.1, cx, cy, r); g.addColorStop(0, f.b); g.addColorStop(0.6, f.m); g.addColorStop(1, f.a); }
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cx, cy, r, 0, TAU); ctx.fill();
  }
  function capScrew(ctx, cx, cy, r, flat) {
    if (flat) return;
    ctx.fillStyle = 'rgba(0,0,0,.55)'; ctx.beginPath(); ctx.arc(cx, cy, r * 0.32, 0, TAU); ctx.fill();
  }
  /* A lower arbour's hub belongs in its own hand's plate, so it turns with that hand and
   * the rows above it still cover it. The one license this buys over a drawn-at-the-seat
   * disc is that the device can ship it at all: `hands/NN_id.png` IS hd.sp.c, and the
   * crystal carries only the crown. The disc is centred on Math.round(py) — pivot_x/pivot_y
   * are i16 and placedPlane rounds the offset, so the device turns the plate about that
   * texel and a disc on the same texel is invariant under the turn. Left at the fractional
   * py (56.01, 44.85) it would sit up to half a texel off the origin and wobble as it
   * swept. The radius is clamped to the canvas so a wide hand cannot slice its own hub in
   * half; at the shipped widths the clamp never engages (tightest margin 4.79 px).
   * The highlight rides the hand, so the dome's light does not track the dial's — accepted
   * at these radii, where the whole disc is 5-10 texels. */
  function capIntoSprite(hd) {
    const sp = hd.sp, cx = Math.round(sp.px), cy = Math.round(sp.py);
    const r = Math.min(hd.cap, cx, sp.c.width - cx, sp.c.height - cy);
    if (!(r > 0)) return;
    const x = sp.c.getContext('2d');
    capDome(x, cx, cy, r, hd.fin, hd.flat); capScrew(x, cx, cy, r, hd.flat);
    hd.capSprite = r;
  }
  /* The dial's crown — the topmost row that wears a cap, or null when none does. */
  function topCap(hands) {
    let t = null;
    for (let i = 0; i < hands.length; i++) if (hands[i].cap) t = hands[i];
    return t;
  }
  /* The hub cap belongs to the crystal, not to the hand.
   *
   * It used to ride at the end of drawHands' per-hand loop, which is a seat the wire
   * has no equivalent of: the device gets one plate per pointer (the exported
   * `hands/NN_id.png` is `h.sp.c`, the sprite canvas alone) and nothing else, so a cap
   * drawn after the blit existed only in the preview. Station reported the gap on
   * 30 Oct: the seconds disc is plainly red on screen and absent over the pivot on
   * the glass, with the nearest red texel of the shipped seconds plate 10 px off the
   * arbour. Painting the caps into F.glass at build time closes it for both formats at
   * once — layers/glass.png is FORMAT 2's overlay record and the same canvas the
   * FORMAT 3 GLASS role packs with the case — and it lands on the one layer the device
   * already composites above every hand (clock_view.c's stack, and the preview draws
   * glass above hands at compose's last step), which is exactly where a cap sits.
   *
   * The cost is the other half of the bargain, and it is negative: the cap does not
   * turn, so it leaves the moving pointer row and joins a static plane the dial
   * re-blends once. An uploaded hand opts out at the seat (capR 0 — the art carries
   * its own), and only the top pointer of an arbour is crowned (buildHands).
   *
   * ONLY THE CROWN rides here. buildHands caps the top pointer of EVERY arbour, so a
   * sub-dial carries one too, and the crystal is the one plane the device stacks above
   * all hands: bake a sub-dial hub into it and that 2.6 px disc floats over the main
   * hour and minute hands as they sweep across the sub-dial (Skeleton c2 at 290,290 and
   * Modern c3 at 233,337 both read this way), which inverts the depth the preview shows.
   * A lower arbour therefore goes inside its own hand plate instead — see capIntoSprite —
   * which keeps the rows above it on top AND ships the hub on the wire, so no seat here
   * is preview-only any more. buildHands decides the split. */
  function drawCaps(ctx, hands, SH) {
    const hd = topCap(hands);
    if (!hd) return;
    // the crown is the top hand's own hub, so it casts with that hand's own shadow (E1)
    const HS = handSh(hd, SH), [ax, ay, dm, bm, om] = [SH.dir[0], SH.dir[1], HS.dist, HS.blur, HS.op];
    const mv = HS.mv == null ? 1 : HS.mv;
    const r = hd.cap, f = hd.fin, sk = devS(ctx);
    ctx.save();
    ctx.shadowColor = mv > 0.01 ? 'rgba(0,0,0,' + Math.min(1, 0.55 * om) + ')' : 'rgba(0,0,0,0)';
    ctx.shadowBlur = 3 * bm * sk; ctx.shadowOffsetX = ax * 2.2 * dm * sk; ctx.shadowOffsetY = ay * 2.2 * dm * sk;
    capDome(ctx, hd.x, hd.y, r, f, hd.flat);
    ctx.restore();
    capScrew(ctx, hd.x, hd.y, r, hd.flat);
  }
  function handPreview(ctx, style, fk, n, bg) {
    const fin = handFin(fk), R = n * 0.46;
    ctx.clearRect(0, 0, n, n); ctx.fillStyle = bg; ctx.beginPath(); ctx.arc(n / 2, n / 2, n / 2, 0, TAU); ctx.fill();
    [['hour', 0.6, 0.12, (10 + 9 / 60) / 12], ['minute', 0.9, 0.095, 9 / 60]].forEach(([k, l, wf, turn]) => {
      const sp = handSprite(style, k, R * l, R * wf, fin);
      ctx.save(); ctx.translate(n / 2, n / 2); ctx.rotate(turn * TAU);
      ctx.shadowColor = 'rgba(0,0,0,.5)'; ctx.shadowBlur = 2; ctx.shadowOffsetX = 1; ctx.shadowOffsetY = 1.5;
      ctx.drawImage(sp.c, -sp.px, -sp.py); ctx.restore();
    });
    const g = ctx.createRadialGradient(n / 2 - 1, n / 2 - 1, 0.5, n / 2, n / 2, R * 0.08);
    g.addColorStop(0, fin.b); g.addColorStop(1, fin.a);
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(n / 2, n / 2, R * 0.1, 0, TAU); ctx.fill();
  }

  // ---------- public builders
  // ---------- movements. Wheel counts are multiples of 4 so every wheel lands on an identical pose each loop.
  const BLACK = { hi: '#70747b', mid: '#2c2f34', lo: '#0e0f11', edge: '#050506' };
  const RHOD = { hi: '#eef1f4', mid: '#9aa1a9', lo: '#3c4147', edge: '#141618' };
  // straight bridge with chamfered, pointed ends
  const bar = (x1, y1, x2, y2, w) => {
    const a = Math.atan2(y2 - y1, x2 - x1), nx = (-Math.sin(a) * w) / 2, ny = (Math.cos(a) * w) / 2, ex = Math.cos(a) * w * 0.45, ey = Math.sin(a) * w * 0.45;
    return [[x1 - ex, y1 - ey], [x1 + nx, y1 + ny], [x2 + nx, y2 + ny], [x2 + ex, y2 + ey], [x2 - nx, y2 - ny], [x1 - nx, y1 - ny]];
  };
  const TRAINS = {
    classic: {
      name: 'Classic', blurb: 'Arched bridges on a warm plate', plate: 'classic',
      gears: { front: [{ x: 178, y: 193, N: 56, p: 0.1 }, { parent: 0, ang: -20, N: 42 }, { parent: 0, ang: 120, N: 35 }, { parent: 1, ang: 80, N: 28 }, { parent: 2, ang: 30, N: 42 }], fm: 2.3,
        rear: [{ x: 270, y: 250, N: 56, p: 0.3 }, { parent: 0, ang: 200, N: 35 }, { parent: 0, ang: -70, N: 42 }], rm: 3.15, bal: { x: 206, y: 98, r: 34 } },
      names: ['Centre wheel', 'Third wheel', 'Fourth wheel', 'Escape wheel', 'Intermediate wheel', 'Barrel', 'Rear wheel A', 'Rear wheel B'],
      parts: [{ k: 'bridge', pts: [[330, 30], [323, 105], [395, 160]], w: 20 }, { k: 'screw', x: 323, y: 105, sl: 0.6 }, { k: 'front' },
        { k: 'bridge', pts: [[40, 330], [126, 283]], w: 22 }, { k: 'post', i: 2 }, { k: 'screw', x: 82, y: 307, sl: 2.1 }, { k: 'balance' },
        { k: 'bridge', pts: [[108, 52], [160, 70], [206, 98]], w: 18 }, { k: 'baljewel' }, { k: 'screw', x: 152, y: 67, sl: 1.2 }],
    },
    tourbillon: {
      name: 'Flying tourbillon', blurb: 'Balance in a cage that turns once a minute', plate: 'classic', cage: 48,
      gears: { front: [{ x: 233, y: 160, N: 70, p: 0 }, { parent: 0, ang: 180, N: 42 }, { parent: 0, ang: 0, N: 42 }, { parent: 0, ang: 118, N: 28 }, { parent: 1, ang: 100, N: 35 }], fm: 2.3,
        rear: [{ x: 320, y: 300, N: 56, p: 0.2 }, { parent: 0, ang: -110, N: 35 }], rm: 2.85, bal: { x: 233, y: 340, r: 32 } },
      names: ['Centre wheel', 'Third wheel', 'Crown wheel', 'Fourth wheel', 'Intermediate wheel', 'Rear wheel A', 'Rear wheel B'],
      parts: [{ k: 'front' }, { k: 'bridge', pts: [[50, 190], [140, 112], [233, 160], [326, 112], [416, 190]], w: 22 }, { k: 'screw', x: 140, y: 112, sl: 0.3 }, { k: 'screw', x: 326, y: 112, sl: 2.4 },
        { k: 'post', i: 0 }, { k: 'bridge', pts: [[38, 262], [90, 247]], w: 20 }, { k: 'post', i: 4 }, { k: 'screw', x: 52, y: 258, sl: 1 }, { k: 'cage' }],
    },
    architect: {
      name: 'Architect', blurb: 'Rhodium wheels with lightening holes on a sandblasted plate', plate: 'sandblast', bridgePal: 'rhodium', finish: 'rhodium', spokes: 'holes',
      gears: { front: [{ x: C, y: C, N: 84, p: 0 }, { parent: 0, ang: 30, N: 42 }, { parent: 0, ang: 210, N: 42 }, { parent: 1, ang: -30, N: 28 }, { parent: 2, ang: 150, N: 35 }], fm: 1.85, rear: [], rm: 5, bal: { x: 150, y: 345, r: 32 } },
      names: ['Centre wheel', 'Third wheel', 'Fourth wheel', 'Escape wheel', 'Seconds wheel'],
      parts: [{ k: 'front' }, { k: 'poly', pts: bar(72, 211, 233, 233, 14) }, { k: 'poly', pts: bar(233, 233, 388, 259, 14) },
        { k: 'screw', x: 80, y: 212, r: 4.5 }, { k: 'screw', x: 380, y: 258, r: 4.5 }, { k: 'post', i: 0 }, { k: 'post', i: 1 }, { k: 'post', i: 2 }, { k: 'post', i: 3 }, { k: 'post', i: 4 },
        { k: 'balance' }, { k: 'poly', pts: bar(150, 345, 62, 392, 14) }, { k: 'baljewel' }, { k: 'screw', x: 70, y: 388, r: 4.5 }],
    },
    orbital: {
      name: 'Orbital arrow', blurb: 'Exotic: an arrow-shaped tourbillon carriage that is the seconds hand', plate: 'sandblast', bridgePal: 'rhodium', finish: 'rhodium', spokes: 'thin',
      orbital: { D: 128, tip: 194, tail: 62 },
      gears: { front: [{ x: C, y: C, N: 98, p: 0 }, { parent: 0, ang: 45, N: 28 }, { parent: 0, ang: 135, N: 28 }, { parent: 0, ang: 225, N: 28 }, { parent: 0, ang: 315, N: 28 }], fm: 1.7, rear: [], rm: 5, bal: { x: C, y: C - 128, r: 28 } },
      names: ['Centre wheel', 'Satellite NE', 'Satellite SE', 'Satellite SW', 'Satellite NW'],
      parts: [{ k: 'front' }, { k: 'post', i: 1 }, { k: 'post', i: 2 }, { k: 'post', i: 3 }, { k: 'post', i: 4 }, { k: 'cage' }],
    },
    openworked: {
      name: 'Openworked', blurb: 'Anthracite plate, black angular bridges, fine spokes', plate: 'anthracite', bridgePal: 'black', spokes: 'thin', finish: 'rhodium',
      gears: { front: [{ x: C, y: C, N: 84, p: 0 }, { parent: 0, ang: -45, N: 42 }, { parent: 0, ang: 135, N: 42 }, { parent: 1, ang: -90, N: 28 }, { parent: 2, ang: 90, N: 28 }], fm: 2, rear: [], rm: 5, bal: { x: 128, y: 128, r: 34 } },
      names: ['Centre wheel', 'Third wheel', 'Fourth wheel', 'Escape wheel', 'Seconds wheel'],
      parts: [{ k: 'front' }, { k: 'poly', pts: bar(60, 300, 300, 60, 20) }, { k: 'poly', pts: bar(144, 322, 392, 290, 18) },
        { k: 'screw', x: 66, y: 294 }, { k: 'screw', x: 294, y: 66 }, { k: 'screw', x: 384, y: 291 }, { k: 'post', i: 2 }, { k: 'post', i: 0 },
        { k: 'balance' }, { k: 'poly', pts: bar(40, 190, 128, 128, 18) }, { k: 'baljewel' }, { k: 'screw', x: 50, y: 183 }],
    },
    kite: {
      name: 'Kite carriage', blurb: 'Bold kite-shaped tourbillon bridge orbiting the dial, blued inlay', plate: 'anthracite', bridgePal: 'rhodium', finish: 'rhodium', spokes: 'thin', rear: 'match',
      orbital: { D: 128, tip: 194, tail: 58, shape: 'kite', inlay: 'blued' },
      gears: { front: [{ x: C, y: C, N: 98, p: 0 }, { parent: 0, ang: 45, N: 28 }, { parent: 0, ang: 135, N: 28 }, { parent: 0, ang: 225, N: 28 }, { parent: 0, ang: 315, N: 28 }], fm: 1.7, rear: [], rm: 5, bal: { x: C, y: C - 128, r: 26 } },
      names: ['Centre wheel', 'Satellite NE', 'Satellite SE', 'Satellite SW', 'Satellite NW'],
      parts: [{ k: 'front' }, { k: 'post', i: 1 }, { k: 'post', i: 2 }, { k: 'post', i: 3 }, { k: 'post', i: 4 }, { k: 'cage' }],
    },
    fineclassic: {
      name: 'Fine classic', blurb: 'Delicate · small-module gilt wheels, slim bridges, Geneva stripes', plate: 'stripes', spokes: 'thin', finish: 'brass',
      gears: { front: [{ x: 200, y: 200, N: 49, p: 0.1 }, { parent: 0, ang: -30, N: 35 }, { parent: 1, ang: -100, N: 21 }, { parent: 0, ang: 120, N: 35 }, { parent: 3, ang: 60, N: 21 }, { parent: 2, ang: -20, N: 28 }], fm: 1.55,
        rear: [{ x: 300, y: 290, N: 56, p: 0.2 }, { parent: 0, ang: 200, N: 35 }, { parent: 0, ang: -80, N: 28 }], rm: 1.7, bal: { x: 128, y: 140, r: 28 } },
      names: ['Centre wheel', 'Third wheel', 'Fourth wheel', 'Intermediate wheel', 'Seconds wheel', 'Escape wheel', 'Barrel', 'Ratchet wheel', 'Crown wheel'],
      parts: [{ k: 'front' }, { k: 'post', i: 0 }, { k: 'post', i: 1 }, { k: 'post', i: 3 }, { k: 'post', i: 5 },
        { k: 'poly', pts: bar(250, 372, 372, 300, 9) }, { k: 'screw', x: 258, y: 367, r: 3.4 }, { k: 'screw', x: 364, y: 305, r: 3.4, sl: 1.2 },
        { k: 'balance' }, { k: 'poly', pts: bar(46, 196, 128, 140, 9) }, { k: 'baljewel' }, { k: 'screw', x: 54, y: 191, r: 3.4, sl: 0.4 }],
    },
    finetour: {
      name: 'Fine tourbillon', blurb: 'Delicate · slender cage at 6, fine rhodium wheels on anthracite', plate: 'anthracite', bridgePal: 'rhodium', finish: 'rhodium', spokes: 'thin', rear: 'match', cage: 38,
      gears: { front: [{ x: C, y: C - 20, N: 56, p: 0 }, { parent: 0, ang: -90, N: 35 }, { parent: 1, ang: -30, N: 21 }, { parent: 1, ang: 210, N: 21 }, { parent: 0, ang: 70, N: 28 }], fm: 1.55,
        rear: [{ x: 120, y: 300, N: 49, p: 0.3 }, { parent: 0, ang: -70, N: 28 }], rm: 1.5, bal: { x: C, y: C + 107, r: 22 } },
      names: ['Centre wheel', 'Third wheel', 'Seconds wheel', 'Intermediate wheel', 'Fourth wheel', 'Barrel', 'Ratchet wheel'],
      parts: [{ k: 'front' }, { k: 'poly', pts: bar(150, 140, 316, 140, 8) }, { k: 'screw', x: 156, y: 140, r: 3.2 }, { k: 'screw', x: 310, y: 140, r: 3.2, sl: 1 },
        { k: 'post', i: 0 }, { k: 'post', i: 1 }, { k: 'post', i: 4 }, { k: 'cage' }],
    },
    filigree: {
      name: 'Filigree', blurb: 'Delicate · seven fine copper wheels around the centre, hairline bridges', plate: 'sandblast', bridgePal: 'rhodium', finish: 'copper', spokes: 'thin', rear: 'match',
      gears: { front: [{ x: C, y: C, N: 63, p: 0 }, { parent: 0, ang: 0, N: 42 }, { parent: 1, ang: -90, N: 28 }, { parent: 0, ang: 180, N: 42 }, { parent: 3, ang: 90, N: 28 }, { parent: 0, ang: -90, N: 28 }, { parent: 0, ang: 90, N: 35 }], fm: 1.4,
        rear: [{ x: 130, y: 120, N: 49, p: 0.1 }, { parent: 0, ang: 30, N: 28 }], rm: 1.35, bal: { x: 336, y: 334, r: 26 } },
      names: ['Centre wheel', 'Third wheel', 'Fourth wheel', 'Intermediate wheel', 'Seconds wheel', 'Minute wheel', 'Hour wheel', 'Barrel', 'Ratchet wheel'],
      parts: [{ k: 'front' }, { k: 'post', i: 0 }, { k: 'post', i: 1 }, { k: 'post', i: 3 }, { k: 'post', i: 5 }, { k: 'post', i: 6 },
        { k: 'bridge', pts: [[52, 300], [110, 336], [200, 352]], w: 8 }, { k: 'screw', x: 110, y: 336, r: 3.2, sl: 0.8 },
        { k: 'balance' }, { k: 'poly', pts: bar(336, 334, 414, 254, 8) }, { k: 'baljewel' }, { k: 'screw', x: 406, y: 262, r: 3.2 }],
    },
    skeltour: {
      name: 'Skeleton tourbillon', blurb: 'Fine small-module wheels on a carbon plate, tourbillon at 6', plate: 'carbon', bridgePal: 'rhodium', finish: 'rhodium', spokes: 'thin', cage: 46, rear: 'match',
      gears: { front: [{ x: C, y: C, N: 70, p: 0 }, { parent: 0, ang: -90, N: 42 }, { parent: 1, ang: -35, N: 28 }, { parent: 1, ang: -145, N: 28 }, { parent: 0, ang: 90, N: 28 }, { parent: 0, ang: 150, N: 28 }, { parent: 0, ang: 30, N: 28 }], fm: 1.35,
        rear: [{ x: 128, y: 312, N: 56, p: 0.2 }, { parent: 0, ang: -60, N: 35 }, { parent: 0, ang: 200, N: 28 }], rm: 1.7, bal: { x: C, y: C + 107, r: 27 } },
      names: ['Centre wheel', 'Third wheel', 'Seconds wheel', 'Intermediate wheel', 'Fourth wheel', 'Hour wheel', 'Minute wheel', 'Barrel', 'Ratchet wheel', 'Keyless wheel'],
      parts: [{ k: 'front' }, { k: 'poly', pts: bar(C - 78, 128, C + 78, 128, 9) }, { k: 'screw', x: C - 72, y: 128, r: 3.6 }, { k: 'screw', x: C + 72, y: 128, r: 3.6, sl: 1.1 },
        { k: 'post', i: 0 }, { k: 'post', i: 1 }, { k: 'post', i: 4 }, { k: 'post', i: 5 }, { k: 'post', i: 6 }, { k: 'cage' }],
    },
    noirtour: {
      name: 'Noir tourbillon', blurb: 'Tourbillon at 6: a big screwed balance under a slender three-arm bridge, the fixed wheel round it, a blackened bar beneath',
      plate: 'anthracite', bridgePal: 'black', finish: 'rhodium', spokes: 'thin', rear: 'match', cage: 56, carriage: 'noir',
      gears: { front: [{ x: C, y: C + 107, N: 84, p: 0 }, { parent: 0, ang: -150, N: 28 }, { parent: 0, ang: -30, N: 42 }], fm: 1.5, rear: [], rm: 5, bal: { x: C, y: C + 107, r: 31 } },
      names: ['Fixed wheel', 'Third wheel', 'Intermediate wheel'],
      parts: [{ k: 'front' }, { k: 'poly', pts: bar(C - 96, C + 196, C + 92, C + 30, 18) }, { k: 'screw', x: C - 84, y: C + 186, r: 4 }, { k: 'screw', x: C + 80, y: C + 41, r: 4, sl: 1.3 },
        { k: 'post', i: 1 }, { k: 'post', i: 2 }, { k: 'cage' }],
    },
    inline: {
      name: 'Inline', blurb: 'Vertical train between rails, Geneva stripes', plate: 'stripes', spokes: 'straight',
      gears: { front: [{ x: C, y: 96, N: 56, p: 0 }, { parent: 0, ang: 90, N: 42 }, { parent: 1, ang: 90, N: 56 }, { parent: 2, ang: 90, N: 28 }], fm: 2,
        rear: [{ x: 120, y: 250, N: 42, p: 0.1 }, { parent: 0, ang: -80, N: 35 }], rm: 2.85, bal: { x: 352, y: 292, r: 34 } },
      names: ['Barrel', 'Centre wheel', 'Third wheel', 'Escape wheel', 'Rear wheel A', 'Rear wheel B'],
      parts: [{ k: 'front' }, { k: 'poly', pts: bar(158, 44, 158, 408, 16) }, { k: 'poly', pts: bar(308, 44, 308, 408, 16) },
        { k: 'screw', x: 158, y: 60 }, { k: 'screw', x: 158, y: 392 }, { k: 'screw', x: 308, y: 60 }, { k: 'screw', x: 308, y: 392 },
        { k: 'balance' }, { k: 'poly', pts: bar(308, 292, 408, 252, 16) }, { k: 'baljewel' }, { k: 'screw', x: 394, y: 258 }],
    },
  };
  const TUNE = { orbD: 128, orbTip: 194, cageD: 107 }, TMEMO = {};
  function tune(o) { if (!o) return; TUNE.orbD = +o.orbD || 128; TUNE.orbTip = +o.orbTip || 194; TUNE.cageD = +o.cageD || 107; }
  const trainOf = (id) => {
    const T = TRAINS[id] || TRAINS.classic;
    if (T.orbital) {
      const D = TUNE.orbD, tip = Math.max(D + 50, TUNE.orbTip), k = 'o' + id + D + ',' + tip;
      if (D === T.orbital.D && tip === T.orbital.tip) return T;
      return TMEMO[k] || (TMEMO[k] = Object.assign({}, T, { orbital: Object.assign({}, T.orbital, { D, tip }), gears: Object.assign({}, T.gears, { bal: Object.assign({}, T.gears.bal, { y: C - D }) }) }));
    }
    if (T.cage) {
      const d = TUNE.cageD, k = 'c' + id + d;
      if (d === T.gears.bal.y - C) return T;
      return TMEMO[k] || (TMEMO[k] = Object.assign({}, T, { gears: Object.assign({}, T.gears, { bal: Object.assign({}, T.gears.bal, { y: C + d }) }) }));
    }
    return T;
  };
  // the white balance's channel gains at K kelvin, luma-neutral; null at 6500 (nothing to do)
  function wbGains(K) {
    K = +K || 6500; if (Math.abs(K - 6500) < 1) return null;
    const _ = L(), a = _.kelvin(6500), b = _.kelvin(K); const g = a.map((v, i) => v / b[i]);
    const n = 0.299 * g[0] + 0.587 * g[1] + 0.114 * g[2]; return g.map((v) => v / n);
  }
  // the white balance on RGBA pixels in place, clamped and rounded as a canvas's own bytes are,
  // so a plane the bake reads is balanced exactly as the stage balances what it shows
  function wbData(p, K) {
    const g = wbGains(K); if (!g) return p;
    const q = p instanceof Uint8ClampedArray ? p : new Uint8ClampedArray(p.buffer, p.byteOffset, p.length);
    for (let i = 0; i < q.length; i += 4) { q[i] *= g[0]; q[i + 1] *= g[1]; q[i + 2] *= g[2]; }
    return p;
  }
  function whiteBalance(c, K) {
    if (!wbGains(K)) return c;
    const x = c.getContext('2d'), d = x.getImageData(0, 0, c.width, c.height);
    wbData(d.data, K);
    x.putImageData(d, 0, 0); return c;
  }
  function drawPlate(ctx, style, G, lr, o) {
    const _ = L(), pa = rad(o && o.plateAngle != null ? +o.plateAngle : 0), ps = Math.max(0.3, o && o.plateScale != null ? +o.plateScale : 1);
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, S, S);
    ctx.save(); ctx.beginPath(); ctx.arc(C, C, DR, 0, TAU); ctx.clip();
    const hp = rotAbout(175, 160, lr || 0);
    let g = ctx.createRadialGradient(hp[0], hp[1], 10, C, C, DR);
    if (style === 'anthracite') { g.addColorStop(0, '#3b3e43'); g.addColorStop(1, '#0a0b0c'); }
    else if (style === 'stripes') { g.addColorStop(0, '#6f737a'); g.addColorStop(1, '#1b1d20'); }
    else if (style === 'sandblast') { g.addColorStop(0, '#45484d'); g.addColorStop(1, '#131416'); }
    else if (style === 'carbon' || style === 'forged') { g.addColorStop(0, '#1a1b1e'); g.addColorStop(1, '#060607'); }
    else { g.addColorStop(0, '#3b2816'); g.addColorStop(1, '#0a0604'); }
    ctx.fillStyle = g; ctx.fillRect(0, 0, S, S);
    if (style === 'anthracite') {
      ctx.lineWidth = 0.6;
      for (let r = 3; r < DR; r += 2) { ctx.strokeStyle = r % 4 ? 'rgba(255,255,255,.025)' : 'rgba(0,0,0,.08)'; ctx.beginPath(); ctx.arc(C, C, r, 0, TAU); ctx.stroke(); }
      const R = _.rng(17);
      for (let i = 0; i < 260; i++) { const a = R() * TAU, d = Math.sqrt(R()) * DR, x = C + Math.cos(a) * d, y = C + Math.sin(a) * d; ctx.strokeStyle = 'rgba(255,255,255,.035)'; ctx.beginPath(); ctx.arc(x, y, 6, 0, TAU); ctx.stroke(); }
    } else if (style === 'sandblast') {
      const R = _.rng(23);
      for (let i = 0; i < 26000; i++) { const a = R() * TAU, d = Math.sqrt(R()) * DR; ctx.fillStyle = R() < 0.5 ? 'rgba(0,0,0,' + R() * 0.35 + ')' : 'rgba(255,255,255,' + R() * 0.09 + ')'; ctx.fillRect(C + Math.cos(a) * d, C + Math.sin(a) * d, 1, 1); }
      ctx.strokeStyle = 'rgba(255,255,255,.05)'; ctx.lineWidth = 1;
      for (let r = 40; r < DR; r += 60) { ctx.beginPath(); ctx.arc(C, C, r, 0, TAU); ctx.stroke(); }
    } else if (style === 'carbon' || style === 'forged') {
      carbon(ctx, C, C, DR, style, 5, 1, null, { ang: o && o.plateAngle, sc: ps });
    } else if (style === 'stripes') {
      const sw = 16 * ps, ext = DR + sw * 2;
      ctx.save(); ctx.translate(C, C); ctx.rotate(pa);
      for (let x = -ext; x < ext; x += sw) {
        const sg = ctx.createLinearGradient(x, 0, x + sw, 0);
        sg.addColorStop(0, 'rgba(0,0,0,.28)'); sg.addColorStop(0.45, 'rgba(255,255,255,.12)'); sg.addColorStop(0.55, 'rgba(255,255,255,.12)'); sg.addColorStop(1, 'rgba(0,0,0,.28)');
        ctx.fillStyle = sg; ctx.fillRect(x, -ext, sw + 0.3, ext * 2);
      }
      ctx.restore();
    } else {
      ctx.lineWidth = 1;
      for (let r = 8; r < DR; r += 5) { ctx.strokeStyle = 'rgba(255,210,150,' + (r % 10 ? 0.025 : 0.045) + ')'; ctx.beginPath(); ctx.arc(C, C, r, 0, TAU); ctx.stroke(); }
      const R = _.rng(7);
      for (let i = 0; i < 60; i++) { const a = R() * TAU, d = Math.sqrt(R()) * DR, x = C + Math.cos(a) * d, y = C + Math.sin(a) * d; ctx.strokeStyle = 'rgba(255,200,140,.035)'; ctx.beginPath(); ctx.arc(x, y, 9, 0, TAU); ctx.stroke(); }
    }
    const wl = cv(S), wx = wl.getContext('2d'); wx.globalCompositeOperation = 'lighter';
    _.sideWash(wx, 0.62, 230, '255,135,40', 0.75 * G, DR);
    _.sideWash(wx, 0.3, 120, '255,200,120', 0.4 * G, DR);
    ctx.globalCompositeOperation = 'lighter'; ctx.drawImage(spun(wl, lr || 0), 0, 0);
    ctx.restore();
  }
  // carriage staff jewel. Everything is centred on (x, y) (no offset highlight) so the red ink is point-symmetric;
  // the setting is opaque steel, so anti-aliased edges never pass as red and the bank stays registered frame to frame.
  function staffJewel(ctx, x, y, k) {
    k = k || 1;
    ctx.save(); ctx.shadowColor = 'rgba(0,0,0,.55)'; ctx.shadowBlur = 2.5 * k; ctx.shadowOffsetY = 1.2 * k;
    let g = ctx.createRadialGradient(x, y, 0, x, y, 7.5 * k); g.addColorStop(0, '#e9edf1'); g.addColorStop(0.7, '#9aa1a9'); g.addColorStop(1, '#3c4147');
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, 7.5 * k, 0, TAU); ctx.fill(); ctx.restore();
    ctx.fillStyle = '#26292d'; ctx.beginPath(); ctx.arc(x, y, 5.6 * k, 0, TAU); ctx.fill();
    g = ctx.createRadialGradient(x, y, 0, x, y, 4.6 * k); g.addColorStop(0, '#ff9c9c'); g.addColorStop(0.45, '#e0303c'); g.addColorStop(0.8, '#a8121c'); g.addColorStop(1, '#3a0307');
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, 4.6 * k, 0, TAU); ctx.fill();
  }
  // tourbillon carriage: balance inside a three-arm cage, drawn on its own layer so it can be turned live
  function drawCarriage(ctx, R, pal, gold, t) {
    const _ = L(), x = _.BAL.x, y = _.BAL.y, rot = _.BAL.rot;
    _.drawBalance(ctx, t, pal, gold);
    const frame = (dx, dy) => {
      const X = x + dx, Y = y + dy; ctx.beginPath();
      ctx.moveTo(X + R, Y); ctx.arc(X, Y, R, 0, TAU); ctx.moveTo(X + R - 5, Y); ctx.arc(X, Y, R - 5, 0, TAU, true);
      for (let i = 0; i < 3; i++) {
        const b = rot + (i / 3) * TAU + Math.PI / 6;
        let q = P(X, Y, 9, b - 0.55); ctx.moveTo(q[0], q[1]);
        q = P(X, Y, R - 3, b - 0.1); ctx.lineTo(q[0], q[1]); q = P(X, Y, R - 3, b + 0.1); ctx.lineTo(q[0], q[1]);
        q = P(X, Y, 9, b + 0.55); ctx.lineTo(q[0], q[1]); ctx.closePath();
      }
      ctx.moveTo(X + 11, Y); ctx.arc(X, Y, 11, 0, TAU);
    };
    _.solid(ctx, frame, x, y, R, _.STEEL, { shadows: _.sideShadows(x, 0.7), depth: 3, sheen: 1 });
    for (let i = 0; i < 3; i++) { const q = P(x, y, R - 2.5, rot + (i / 3) * TAU + Math.PI / 6); _.screw(ctx, q[0], q[1], 2.8, rot + i); }
    staffJewel(ctx, x, y);
  }
  /* Noir's carriage: a fine lower ring, the escape wheel and pallet beside the balance, the
   * screwed balance, then a slender three-arm upper bridge -- curved arms out to screwed pads
   * on a thin ring, the ruby on its hub. Everything stays inside R, the cage layer's crop. */
  function drawNoirCarriage(ctx, R, pal, gold, t) {
    const _ = L(), x = _.BAL.x, y = _.BAL.y, rot = _.BAL.rot, ST = _.STEEL, pad = R - 7;
    const ring = (r0, r1) => (dx, dy) => { ctx.beginPath(); ctx.moveTo(x + dx + r1, y + dy); ctx.arc(x + dx, y + dy, r1, 0, TAU); ctx.moveTo(x + dx + r0, y + dy); ctx.arc(x + dx, y + dy, r0, 0, TAU, true); };
    _.solid(ctx, ring(R - 4.5, R - 1.5), x, y, R, ST, { shadows: _.sideShadows(x, 0.5), depth: 2, sheen: 0.6 });
    // the escape wheel (15 club teeth, two teeth a loop so the loop closes) and its pallet, under the balance
    const ea = rot + Math.PI * 0.32, ex = x + Math.cos(ea) * (R - 15), ey = y + Math.sin(ea) * (R - 15), er = 10, sp = t * TAU * 2 / 15;
    const esc = (dx, dy) => {
      ctx.beginPath();
      for (let i = 0; i < 15; i++) {
        const a = sp + (i / 15) * TAU, q0 = P(ex + dx, ey + dy, er - 2.6, a), q1 = P(ex + dx, ey + dy, er + 1.2, a + 0.12), q2 = P(ex + dx, ey + dy, er, a + 0.3), q3 = P(ex + dx, ey + dy, er - 2.6, a + 0.34);
        i ? ctx.lineTo(q0[0], q0[1]) : ctx.moveTo(q0[0], q0[1]); ctx.lineTo(q1[0], q1[1]); ctx.lineTo(q2[0], q2[1]); ctx.lineTo(q3[0], q3[1]);
      }
      ctx.closePath(); ctx.moveTo(ex + dx + 3, ey + dy); ctx.arc(ex + dx, ey + dy, 3, 0, TAU, true);
    };
    _.solid(ctx, esc, ex, ey, er, pal, { shadows: _.sideShadows(ex, 0.6), depth: 2, sheen: 0.8 });
    const pa = Math.atan2(ey - y, ex - x), pv = P(x, y, R - 26, pa + 0.5);
    const fork = (dx, dy) => {
      const arm = (a, l) => { const q = P(pv[0] + dx, pv[1] + dy, l, a); return q; };
      const a0 = pa - 0.15, f1 = arm(a0 + 0.9, 9), f2 = arm(a0 - 0.6, 10), tip = arm(a0 + Math.PI, 11);
      ctx.beginPath(); ctx.moveTo(f1[0], f1[1]); ctx.lineTo(pv[0] + dx, pv[1] + dy); ctx.lineTo(f2[0], f2[1]);
      ctx.moveTo(pv[0] + dx, pv[1] + dy); ctx.lineTo(tip[0], tip[1]);
    };
    ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    fork(0.8, 1.2); ctx.strokeStyle = 'rgba(0,0,0,.5)'; ctx.lineWidth = 3.6; ctx.stroke();
    fork(0, 0); ctx.strokeStyle = ST.hi; ctx.lineWidth = 2.6; ctx.stroke();
    [P(pv[0], pv[1], 9, pa + 0.75), P(pv[0], pv[1], 10, pa - 0.75)].forEach((q) => { ctx.fillStyle = '#c2182a'; ctx.fillRect(q[0] - 1.2, q[1] - 1.2, 2.4, 2.4); });
    ctx.restore();
    _.screw(ctx, pv[0], pv[1], 2, rot);
    _.drawBalance(ctx, t, pal, gold);
    // the upper bridge: three arms that sweep as they reach out, each to a screwed pad on the ring
    const arms = (dx, dy) => {
      ctx.beginPath();
      ctx.moveTo(x + dx + R - 1.5, y + dy); ctx.arc(x + dx, y + dy, R - 1.5, 0, TAU); ctx.moveTo(x + dx + R - 4, y + dy); ctx.arc(x + dx, y + dy, R - 4, 0, TAU, true);
      for (let i = 0; i < 3; i++) {
        const b = rot + (i / 3) * TAU - Math.PI / 2, side = [], back = [];
        for (let j = 0; j <= 12; j++) {
          const u = j / 12, r = 9 + (pad - 9) * u, a = b + 0.42 * Math.sin(u * Math.PI) * (1 - u * 0.4), hw = 4.2 - 2.2 * u;
          const c = P(x + dx, y + dy, r, a), n = a + Math.PI / 2;
          side.push([c[0] + Math.cos(n) * hw, c[1] + Math.sin(n) * hw]); back.push([c[0] - Math.cos(n) * hw, c[1] - Math.sin(n) * hw]);
        }
        side.concat(back.reverse()).forEach((q, j) => (j ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]))); ctx.closePath();
        const q = P(x + dx, y + dy, pad, b + 0.42 * Math.sin(Math.PI) * 0.6); ctx.moveTo(q[0] + 5.5, q[1]); ctx.arc(q[0], q[1], 5.5, 0, TAU);
      }
      ctx.moveTo(x + dx + 12, y + dy); ctx.arc(x + dx, y + dy, 12, 0, TAU);
    };
    _.solid(ctx, arms, x, y, R, RHOD, { shadows: _.sideShadows(x, 0.8), depth: 3, sheen: 1 });
    for (let i = 0; i < 3; i++) { const b = rot + (i / 3) * TAU - Math.PI / 2, q = P(x, y, pad, b); _.screw(ctx, q[0], q[1], 3, rot + i * 0.9); }
    staffJewel(ctx, x, y);
  }
  // kite carriage: slim kite frame with toothed rails and a recessed inlay groove, spine to a ringed balance
  // window, gothic struts in the windows; the balance opening is cut last so nothing ever covers the escapement
  function drawKite(ctx, O, pal, gold, t, bp) {
    const _ = L(), bx = _.BAL.x, by = _.BAL.y, ang = Math.atan2(by - C, bx - C), fx = Math.cos(ang), fy = Math.sin(ang), sx = -fy, sy = fx;
    const W = (u, v, dx, dy) => [C + fx * u + sx * v + (dx || 0), C + fy * u + sy * v + (dy || 0)];
    const D = O.D, tail = O.tail || 58, tip = Math.min(O.tip, 210), room = tip - D;
    // fit the frame into the room the user left between escapement and tip instead of pushing the tip out
    const kf = Math.max(0.55, Math.min(1, room / (_.BAL.r + 4 + 9 + 30)));
    const ri = _.BAL.r + 4, ringO = ri + 9 * kf, rw = 10 * kf, Wd = ringO + rw + 5 * kf, back = -tail - 16;
    const outer = [[back, 0], [D, -Wd], [tip, 0], [D, Wd]], cen = [(back + D * 2 + tip) / 4, 0];
    // inward offset of a convex polygon in (u,v)
    const inset = (P, d) => {
      const lines = P.map((p, i) => { const q = P[(i + 1) % P.length], ex = q[0] - p[0], ey = q[1] - p[1], n = Math.hypot(ex, ey) || 1; let nx = -ey / n, ny = ex / n;
        const mx = (p[0] + q[0]) / 2, my = (p[1] + q[1]) / 2; if ((cen[0] - mx) * nx + (cen[1] - my) * ny < 0) { nx = -nx; ny = -ny; } return [p[0] + nx * d, p[1] + ny * d, ex, ey]; });
      return lines.map((l, i) => { const m = lines[(i + P.length - 1) % P.length], den = m[2] * l[3] - m[3] * l[2]; if (Math.abs(den) < 1e-6) return [l[0], l[1]]; const tt = ((l[0] - m[0]) * l[3] - (l[1] - m[1]) * l[2]) / den; return [m[0] + m[2] * tt, m[1] + m[3] * tt]; });
    };
    // gear-cut perimeter: small square notches walked along each rail
    const notched = (P) => {
      const out = [];
      P.forEach((p, i) => {
        const q = P[(i + 1) % P.length], ex = q[0] - p[0], ey = q[1] - p[1], Lr = Math.hypot(ex, ey), ux = ex / Lr, uy = ey / Lr;
        let nx = -uy, ny = ux; const mx = (p[0] + q[0]) / 2, my = (p[1] + q[1]) / 2; if ((cen[0] - mx) * nx + (cen[1] - my) * ny < 0) { nx = -nx; ny = -ny; }
        out.push(p); const step = 7.5, m0 = 12, n = Math.floor((Lr - 2 * m0) / step), st = (Lr - n * step) / 2, dp = 2.8;
        for (let k = 0; k < n; k++) { const c0 = st + k * step + step / 2, pt = (o, d) => [p[0] + ux * (c0 + o) + nx * d, p[1] + uy * (c0 + o) + ny * d]; out.push(pt(-2.1, 0), pt(-1.5, dp), pt(1.5, dp), pt(2.1, 0)); }
      });
      return out;
    };
    const scr = (P) => P.map(([u, v]) => W(u, v));
    const area = (P) => P.reduce((a, p, i) => { const q = P[(i + 1) % P.length]; return a + p[0] * q[1] - q[0] * p[1]; }, 0);
    const orient = (P, pos) => ((area(P) > 0) === pos ? P : P.slice().reverse());
    const OUT = orient(scr(notched(outer)), true), INN = orient(scr(inset(outer, rw)), false);
    const rectUV = (u0, u1, hw) => orient(scr([[u0, -hw], [u1, -hw], [u1, hw], [u0, hw]]), true);
    const SP1 = rectUV(12, D - ri - 2, 4), SP2 = rectUV(D + ri + 2, tip - 14, 3);
    const um = Math.max(30, (D - ri) * 0.5), hwAt = (u) => (u <= D ? Wd * (u - back) / (D - back) : Wd * (tip - u) / (tip - D)) - rw * 1.1;
    const strut = (sd) => { const u1 = um + 22, v1 = sd * Math.max(4, hwAt(u1) + 2), p0 = [um, 0], ex = u1 - p0[0], ey = v1, n = Math.hypot(ex, ey), nx = (-ey / n) * 2.4, ny = (ex / n) * 2.4;
      return orient(scr([[p0[0] + nx, nx * 0 + ny], [u1 + nx, v1 + ny], [u1 - nx, v1 - ny], [p0[0] - nx, -ny]]), true); };
    const ST = hwAt(um + 22) > 6 ? [strut(-1), strut(1)] : [];
    const roseR = 8.5;
    const path = (dx, dy) => {
      const poly = (P) => { ctx.moveTo(P[0][0] + dx, P[0][1] + dy); for (let i = 1; i < P.length; i++) ctx.lineTo(P[i][0] + dx, P[i][1] + dy); ctx.closePath(); };
      const circ = (u, r, rev) => { const q = W(u, 0, dx, dy); if (rev) { ctx.moveTo(q[0] + r, q[1]); ctx.arc(q[0], q[1], r, 0, TAU, true); } else { ctx.moveTo(q[0] + r, q[1]); ctx.arc(q[0], q[1], r, 0, TAU); } };
      ctx.beginPath();
      poly(OUT); poly(INN); poly(SP1); poly(SP2); ST.forEach(poly);
      circ(D, ringO); circ(D, ri, true);
      circ(0, 15); circ(-tail, 14);
      if (ST.length) { circ(um, roseR); circ(um, roseR - 3, true); }
    };
    _.drawBalance(ctx, t, pal, gold);
    const K = cv(S), kx = K.getContext('2d');
    const real = ctx; ctx = kx;
    _.solid(kx, path, C, C, tip, bp, { shadows: _.sideShadows(C, 1), depth: 3.2, sheen: 1 });
    // recessed groove: dark channel, lit far wall, shaded near wall, blue enamel line seated in it
    const [ax, ay] = away(1), IC = { blued: ['#0b1730', '#2c56a8', '#9cc0ff'], gold: ['#3a2508', '#b88a3a', '#ffe7a8'], black: ['#000', '#1b1c1f', '#6b6f75'] }[O.inlay || 'blued'] || ['#0b1730', '#2c56a8', '#9cc0ff'];
    const GR = scr(inset(outer, rw / 2));
    const grooveShape = (x, dx, dy) => { x.beginPath(); GR.forEach((p, i) => (i ? x.lineTo(p[0] + dx, p[1] + dy) : x.moveTo(p[0] + dx, p[1] + dy))); x.closePath();
      const a0 = W(14, 0), a1 = W(D - ringO + 1, 0); x.moveTo(a0[0] + dx, a0[1] + dy); x.lineTo(a1[0] + dx, a1[1] + dy);
      const rc = W(D, 0); x.moveTo(rc[0] + ri + 4 + dx, rc[1] + dy); x.arc(rc[0] + dx, rc[1] + dy, ri + 4, 0, TAU); };
    kx.save(); kx.lineJoin = 'round'; kx.lineCap = 'round';
    kx.lineWidth = 3.4; kx.strokeStyle = 'rgba(0,0,0,.62)'; grooveShape(kx, 0, 0); kx.stroke();
    kx.lineWidth = 0.9; kx.strokeStyle = 'rgba(255,252,245,.5)'; grooveShape(kx, ax * 1.7, ay * 1.7); kx.stroke();
    kx.lineWidth = 0.9; kx.strokeStyle = 'rgba(0,0,0,.55)'; grooveShape(kx, -ax * 1.6, -ay * 1.6); kx.stroke();
    kx.lineWidth = 1.3; kx.strokeStyle = IC[1]; grooveShape(kx, ax * 0.35, ay * 0.35); kx.stroke();
    kx.lineWidth = 0.45; kx.strokeStyle = IC[2]; kx.globalAlpha = 0.75; grooveShape(kx, -ax * 0.3, -ay * 0.3); kx.stroke();
    kx.restore();
    // counterweight lightening holes, chamfered then cut
    const holes = [0, 1, 2].map((i) => { const a2 = ang + Math.PI + (i - 1) * 1.15; return [W(-tail, 0)[0] + Math.cos(a2) * 7.5, W(-tail, 0)[1] + Math.sin(a2) * 7.5, 3.1]; });
    holes.forEach(([x, y, r]) => { kx.lineWidth = 1.4; kx.strokeStyle = 'rgba(255,250,240,.35)'; kx.beginPath(); kx.arc(x + ax * 0.8, y + ay * 0.8, r + 0.6, 0, TAU); kx.stroke(); });
    kx.save(); kx.globalCompositeOperation = 'destination-out'; holes.forEach(([x, y, r]) => { kx.beginPath(); kx.arc(x, y, r, 0, TAU); kx.fill(); }); kx.restore();
    [-1, 1].forEach((sd) => { const p = W(-tail + 2, sd * 9.5); _.screw(kx, p[0], p[1], 2.4, ang + sd); });
    if (ST.length) { const q = W(um, 0); _.screw(kx, q[0], q[1], 2.2, ang + 0.4); }
    // the escapement window is always open
    const bq = W(D, 0);
    kx.save(); kx.globalCompositeOperation = 'destination-out'; kx.beginPath(); kx.arc(bq[0], bq[1], ri, 0, TAU); kx.fill(); kx.restore();
    ctx = real;
    ctx.drawImage(K, 0, 0);
    ctx.save(); ctx.beginPath(); ctx.arc(bq[0], bq[1], ri, 0, TAU); ctx.clip();
    ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(0,0,0,.45)'; ctx.filter = 'blur(1.5px)'; ctx.beginPath(); ctx.arc(bq[0] - ax * 1.5, bq[1] - ay * 1.5, ri + 1, 0, TAU); ctx.stroke(); ctx.restore();
    _.jewel(ctx, bq[0], bq[1], gold);
    staffJewel(ctx, C, C);
  }
  // orbital carriage: hub at the dial centre, balance cage part-way out, arrow tip beyond; turned live once a minute
  function drawOrbital(ctx, O, pal, gold, t, bp) {
    const _ = L(), bx = _.BAL.x, by = _.BAL.y, ang = Math.atan2(by - C, bx - C), fx = Math.cos(ang), fy = Math.sin(ang), sx = -fy, sy = fx;
    const W = (u, v, dx, dy) => [C + fx * u + sx * v + dx, C + fy * u + sy * v + dy];
    const D = O.D, ri = _.BAL.r + 4, ro = _.BAL.r + 10;
    _.drawBalance(ctx, t, pal, gold);
    const path = (dx, dy) => {
      const rect = (u0, u1, hw) => { const p = [W(u0, -hw, dx, dy), W(u1, -hw, dx, dy), W(u1, hw, dx, dy), W(u0, hw, dx, dy)]; ctx.moveTo(p[0][0], p[0][1]); p.slice(1).forEach((q) => ctx.lineTo(q[0], q[1])); ctx.closePath(); };
      const circ = (u, r, rev) => { const q = W(u, 0, dx, dy); ctx.moveTo(q[0] + r, q[1]); ctx.arc(q[0], q[1], r, 0, TAU, !!rev); };
      ctx.beginPath();
      circ(0, 17); rect(0, D - ri + 1, 6.5);
      circ(D, ro); circ(D, ri, true); rect(D - 2.5, D + 2.5, ro - 1);
      rect(D + ri - 1, O.tip - 20, 4);
      const a = W(O.tip - 22, -14, dx, dy), b = W(O.tip, 0, dx, dy), c = W(O.tip - 22, 14, dx, dy), m = W(O.tip - 16, 0, dx, dy);
      ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.lineTo(c[0], c[1]); ctx.lineTo(m[0], m[1]); ctx.closePath();
      rect(-O.tail, 0, 6.5); circ(-O.tail, 21); circ(-O.tail, 9, true);
    };
    _.solid(ctx, path, C, C, O.tip, bp, { shadows: _.sideShadows(C, 1.2), depth: 4, sheen: 1 });
    const q = W(D, 0, 0, 0), h = W(-O.tail, 0, 0, 0);
    _.jewel(ctx, q[0], q[1], gold); staffJewel(ctx, C, C);
    [-15, 15].forEach((v) => { const p = W(-O.tail, v, 0, 0); _.screw(ctx, p[0], p[1], 3.4, ang); });
    [-1, 1].forEach((sd) => { const p = W(D, sd * (ri + 3), 0, 0); _.screw(ctx, p[0], p[1], 3, ang + 0.6); });
    ctx.fillStyle = 'rgba(0,0,0,.6)'; ctx.beginPath(); ctx.arc(h[0], h[1], 2, 0, TAU); ctx.fill();
  }
  function resolve(o) {
    const T = trainOf(o.train);
    return Object.assign({}, o, { plate: !o.plate || o.plate === 'train' ? T.plate : o.plate, spokes: !o.spokes || o.spokes === 'train' ? T.spokes || 'arched' : o.spokes, finish: !o.finish || o.finish === 'train' ? T.finish || 'brass' : o.finish });
  }
  // Inner light: rendered in "light space" (sources on the horizontal axis), then turned to the chosen axis.
  // The train itself is rotated in data, so lighting stays world-fixed.
  // the inner glow's strength: 0 is no light (the No light mood), only an unset one is 1 (it read
  // `+o.glow || 1`, so a glow of 0 lit the plate's two side washes at full strength)
  const glowOf = (o) => (o.glow == null || o.glow === '' || !isFinite(+o.glow) ? 1 : Math.max(0, +o.glow));
  function movement(o) {
    tune(o);
    const _ = L(), T = trainOf(o.train), lr = rad((o.innerAngle == null ? 90 : +o.innerAngle) - 90), tr = rad(+o.trainAngle || 0);
    _.setTrain(T.gears);
    o = _.configure(Object.assign(resolve(o), { trainRot: tr - lr }));
    const gold = o.finish === 'brass' ? _.FIN.copper : _.FIN.brass, pal = _.FIN[o.finish] || _.FIN.brass, G = glowOf(o), bp = T.bridgePal === 'black' ? BLACK : T.bridgePal === 'rhodium' ? RHOD : _.STEEL;
    const plate = cv(S); drawPlate(plate.getContext('2d'), o.plate && o.plate !== 'train' ? o.plate : T.plate, G, lr, o);
    /* Backdrop slot one, the plate: under the geartrain, so the art reads through an
     * openwork dial and the apertures. Free because the plate is one of the two static
     * base frames -- the art is a one-time store into the bank, not a per-tick blend
     * (docs/history/fps-budget-findings-2026-10-10.md: the live dial pass runs 447 ns/blend).
     * Slot two, the dial face, is in buildDial and costs nothing for the same kind of
     * reason: that canvas is already blended every tick with or without the art. Under
     * "no case" the backdrop is NOT baked here at all — the face carries it as F.bgL and
     * compose() blends it untransformed, so the opening can move without resampling it. */
    if (o.caseStyle !== 'none') artInDial(plate.getContext('2d'), o.bgArt, { x: o.bgX, y: o.bgY, size: o.bgSize, fit: o.bgFit, zoom: o.bgZoom, opacity: o.bgOpacity, clipR: artClipR(o), adj: o.bgAdj,
      rot: +o.bgRot ? +o.bgRot * Math.PI / 180 : 0, finish: { style: o.bgSurface, tex: o.bgTexture, blend: o.bgFinishBlend, color: o.bgFinishColor, keyColor: o.bgFinishKey, keyTol: o.bgFinishKeyTol, seed: 11, weave: { ang: o.bgWeaveAngle, sc: o.bgWeaveScale } } });
    const hz = cv(S); hz.getContext('2d').globalCompositeOperation = 'lighter';
    _.sideWash(hz.getContext('2d'), 0.5, 200, '255,150,60', 0.55 * G, DR);
    const haze = spun(hz, lr);
    const tp = (pts) => pts.map(([x, y]) => rotAbout(x, y, o.trainRot));
    const bw = rotAbout(_.BAL.x, _.BAL.y, lr);
    const cageAt = T.orbital ? [C, C] : T.cage ? bw : null, cageOff = T.orbital ? Math.atan2(bw[0] - C, -(bw[1] - C)) : 0;
    const drawCageArt = (cx, t) => { if (T.orbital) (T.orbital.shape === 'kite' ? drawKite : drawOrbital)(cx, T.orbital, pal, gold, t, bp); else (T.carriage === 'noir' ? drawNoirCarriage : drawCarriage)(cx, T.cage, pal, gold, t); };
    // export path: carriage drawn straight into final kit space (inset scale k about the canvas centre, then a sub-texel shift) so it is never resampled
    function cageFrame(f, X) {
      _.setTrain(T.gears); _.configure(o);
      const c = cv(S), cx = c.getContext('2d');
      cx.translate(X.dx || 0, X.dy || 0); cx.translate(C, C); cx.scale(X.k || 1, X.k || 1); cx.rotate(lr); cx.translate(-C, -C);
      cx.save(); cx.beginPath(); cx.arc(C, C, DR, 0, TAU); cx.clip(); drawCageArt(cx, f / o.frames); cx.restore();
      return c;
    }
    function render(f) {
      _.setTrain(T.gears); _.configure(o);
      const t = f / o.frames, out = cv(S);
      let ctx = out.getContext('2d'), cage = null;
      ctx.save(); ctx.beginPath(); ctx.arc(C, C, DR, 0, TAU); ctx.clip();
      if (_.REAR.length) {
        /* A fresh sheet for every frame (2026-11-22): one canvas kept across renders drew the first
         * frame unlike every later one (Chromium rasters a canvas it has already blurred as a source
         * differently), so a bank's bytes hung on which frame the ticker started the build at and
         * on what was baked before it in the same page. A bake must be the design's alone. */
        const rear = cv(S), rx = rear.getContext('2d');
        const rf = o.rearFinish && o.rearFinish !== 'train' ? o.rearFinish : T.rear || 'brass', rpal = rf === 'match' ? pal : rf === 'brass' ? _.BACK : _.FIN[rf] || _.BACK;
        _.REAR.forEach((gr) => _.drawGear(rx, gr, gr.p + gr.v * t, rpal, true, gold));
        rx.globalCompositeOperation = 'source-atop'; rx.fillStyle = rf === 'brass' ? 'rgba(14,7,2,.14)' : 'rgba(0,0,0,.3)'; rx.fillRect(0, 0, S, S);
        ctx.filter = 'blur(1.1px)'; ctx.drawImage(rear, 0, 0); ctx.filter = 'none';
      }
      T.parts.forEach((p) => {
        if (p.k === 'bridge') _.bridge(ctx, tp(p.pts), p.w, bp);
        else if (p.k === 'poly') {
          const pts = tp(p.pts), cx = pts.reduce((a, q) => a + q[0], 0) / pts.length, cy = pts.reduce((a, q) => a + q[1], 0) / pts.length;
          const rr = Math.max(...pts.map((q) => Math.hypot(q[0] - cx, q[1] - cy)));
          const pf = (dx, dy) => { ctx.beginPath(); pts.forEach(([a, b], i) => (i ? ctx.lineTo(a + dx, b + dy) : ctx.moveTo(a + dx, b + dy))); ctx.closePath(); };
          _.solid(ctx, pf, cx, cy, rr, bp, { shadows: _.sideShadows(cx, 1), depth: 4, sheen: 1 });
        } else if (p.k === 'screw') { const q = rotAbout(p.x, p.y, o.trainRot); _.screw(ctx, q[0], q[1], p.r || 5.5, (p.sl || 0) + o.trainRot); }
        else if (p.k === 'front') _.FRONT.forEach((gr) => _.drawGear(ctx, gr, gr.p + gr.v * t, gr.pal, false, gold));
        else if (p.k === 'post') _.post(ctx, _.FRONT[p.i], gold);
        else if (p.k === 'balance') _.drawBalance(ctx, t, pal, gold);
        else if (p.k === 'baljewel') _.jewel(ctx, _.BAL.x, _.BAL.y, gold);
        else if (p.k === 'cage') { cage = cv(S); const cx = cage.getContext('2d'); cx.save(); cx.beginPath(); cx.arc(C, C, DR, 0, TAU); cx.clip(); drawCageArt(cx, t); cx.restore(); }
      });
      ctx.restore();
      const gt = spun(out, lr);
      if (cage) gt.cage = spun(cage, lr);
      return { gt };
    }
    return { frames: o.frames, plate, haze, render, cageFrame: T.cage || T.orbital ? cageFrame : null, cageAt, cageOff, orbital: !!T.orbital, cageR: T.cage || 0, train: o.train };
  }

  function features(train) {
    const _ = L(), T = trainOf(train); _.setTrain(T.gears);
    return [..._.FRONT0, ..._.REAR0].map((g, i) => ({ id: 'g' + i, name: T.names[i] || 'Wheel ' + (i + 1), x: g.x, y: g.y }))
      .concat([{ id: 'balance', name: T.orbital ? 'Orbital carriage' : T.cage ? 'Tourbillon' : 'Balance wheel', x: _.BAL0.x, y: _.BAL0.y }]);
  }

  // train rotation (degrees, clockwise) that swings a feature into an opening, or to an hour for a centred opening
  function aimAngle(featId, op, hour, train) {
    const f = features(train).find((q) => q.id === featId); if (!f || !op) return 0;
    const bh = op.centred ? ((hour || 12) / 12) * 360 - 90 : (Math.atan2(op.y - C, op.x - C) * 180) / Math.PI;
    const bf = (Math.atan2(f.y - C, f.x - C) * 180) / Math.PI;
    return Math.round((((bh - bf) % 360) + 360) % 360);
  }
  // the first aimed opening sets the train; otherwise an escapement opening's angle does; otherwise the manual angle
  function trainAngle(design, manual, train) {
    L().setTrain(trainOf(train).gears);
    const list = design.comps || [];
    const aim = list.find((c) => c.type === 'opening' && c.show && c.show !== 'free' && c.show !== 'balance');
    if (aim) { const g = geom(design, 0)[aim.id]; return { deg: aimAngle(aim.show, { x: g.x, y: g.y, centred: Math.hypot(g.x - C, g.y - C) < 4 }, aim.hour, train), by: aim.id }; }
    const esc = list.find((c) => c.type === 'opening' && c.show === 'balance');
    if (esc) { const _ = L(), nat = (Math.atan2(_.BAL0.x - C, -(_.BAL0.y - C)) * 180) / Math.PI; return { deg: Math.round((((+esc.angle - nat) % 360) + 360) % 360), by: esc.id }; }
    return { deg: Math.round((((+manual || 0) % 360) + 360) % 360), by: null };
  }

  /* The engine keeps one set of globals -- the train's gears, the palette config, the lights,
   * the colour temperature, the typeface -- that face() and movement() set as they start and
   * that a face's lazily drawn parts (its wheels, discs, windows) read later. Building some
   * other dial's face, movement, case or glass in between (a picker thumbnail) leaves them set
   * for that dial. prime(o) puts them back for the dial `o` describes, exactly as face(o) sets
   * them, without building anything. */
  function prime(o) {
    tune(o);
    const _ = L(); _.setTrain(trainOf(o.train).gears); o = _.configure(resolve(o));
    setFace((o.design && o.design.font) || 'auto'); setLights(o); _.setTemp(o.temp || 2200, o.hue, o.hueSat);
  }
  function face(o) {
    tune(o);
    const _ = L(); _.setTrain(trainOf(o.train).gears); o = _.configure(resolve(o));
    const fontKey = o.design.font || 'auto'; setFace(fontKey);
    const design = o.design, en = colorEn(null, o.design.color), pal = _.FIN[o.finish] || _.FIN.brass, G = glowOf(o);
    setLights(o);
    const lay = layout(design, rad(+o.trainAngle || 0));
    const style = o.hands || 'breguet', hf = o.handFinish || 'blued', SH = shadowCfg(o, LIGHT);
    // the hands first: every scale is a hand's, printed on the plane its hand is aligned to
    lay.__hands = buildHands(lay, design, style, hf, o.tick);
    const F = {
      design, lay, en, pal, style, handFinish: hf,
      subLayers: buildSubdials(design, lay, en, pal, G, SH),
      hands: lay.__hands, inset: faceScale(o), dynK: dynScale(o), caseOpen: caseOpenR(o), handOrder: handOrder(lay, design), liveSeq: liveSeq(lay, design), handSlots: handSlots(lay, design), light: Object.assign({}, LIGHT),
    };
    // Under "no case" the opening pulls the DRAWN dial in through buildDial's lens; under a
    // drawn case everything eases in through compose's inset instead, unsplit.
    const dialK = o.caseStyle === 'none' ? F.dynK : 1;
    const bd = buildDial(design, lay, en, pal, G, false, artClipR(o), dialK); F.dial = bd.canvas; F.dialEn = bd.en;
    // dialSealed: the dial with the date/moon apertures left uncut, so the opaque disc
    // the device composites over them every day seals the geartrain beneath. Shipped as
    // the theme dial and used as the composer occluder -- both must match the bake's
    // opaque static1 cull. Built only when a dial-hosted disc exists; else fall back to
    // the holed dial (no apertures to seal).
    F.dialSealed = lay.dialHoles.some((h) => h.seal) ? buildDial(design, lay, en, pal, G, true, artClipR(o), dialK).canvas : bd.canvas;
    /* The dial with only the named comps' sealed apertures uncut (and without their rims, which
     * cutHoles draws): what the bake's comp pass measures a row's tiles against, so the texels
     * the plate does not carry (the row's own aperture and its frame) ride the row, while every
     * other aperture stays cut, as the rows and wheels under it show it on the orb. */
    const sealedFor = {};
    F.dialSealedFor = (ids) => {
      const want = ids.map(String), hs = lay.comps.filter((c) => want.indexOf(String(c.id)) >= 0 && c.hole && c.hole.seal && lay.dialHoles.indexOf(c.hole) >= 0).map((c) => c.hole);
      if (!hs.length) return bd.canvas;
      const k = want.slice().sort().join(',');
      return sealedFor[k] || (sealedFor[k] = buildDial(design, lay, en, pal, G, hs, artClipR(o), dialK).canvas);
    };
    /* The pictures the design names that this face could not draw, because their bytes were
     * not decoded when it was built: the stage then shows the fallback the design otherwise
     * describes, but a bake of this face would ship that fallback as the theme. The bake reads
     * this list and refuses (clock-logic artLost3), so a missing picture is a sentence, never a
     * plausible-looking wrong dial (Bronze, 2026-11-21). */
    F.artLost = [];
    if (!design.noDial) {
      if (design.wdArt && !assetReady(design.wdArt)) F.artLost.push({ slot: 'wd', id: design.wdArt });
      else if (!design.wdArt) ['sf', 'mk'].forEach((p) => { const id = design[p + 'Art']; if (id && !assetReady(id)) F.artLost.push({ slot: p, id }); });
    }
    const hcs = handComps(design);
    F.hands.forEach((h) => { const hc = hcs.find((c) => c.id === h.id) || {}; if (hc.art && !h.art && !h.marker) F.artLost.push({ slot: 'hand', hand: h.id, id: hc.art }); });
    if (design.glare && design.glare.art && !assetReady(design.glare.art)) F.artLost.push({ slot: 'glare', id: design.glare.art });

    /* The plate-slot backdrop under "no case" is NOT baked into the plate: the base frames
     * are banked once per movement and the opening can move while they are cached, and the
     * one promise of the option is that the author's own image is never resampled. So the
     * face carries it as its own layer and compose() blends it untransformed. */
    F.bgL = null;
    if (o.caseStyle === 'none') { const g = cv(S); if (artInDial(g.getContext('2d'), o.bgArt, { x: o.bgX, y: o.bgY, size: o.bgSize, fit: o.bgFit, zoom: o.bgZoom, opacity: o.bgOpacity, clipR: artClipR(o), adj: o.bgAdj,
      rot: +o.bgRot ? +o.bgRot * Math.PI / 180 : 0, finish: { style: o.bgSurface, tex: o.bgTexture, blend: o.bgFinishBlend, color: o.bgFinishColor, keyColor: o.bgFinishKey, keyTol: o.bgFinishKeyTol, seed: 11, weave: { ang: o.bgWeaveAngle, sc: o.bgWeaveScale } } })) F.bgL = g; }
    const pf = lay.flares.filter((f) => f.host === 'plate' && f.icon !== 'datetext');
    const DF = lay.flares.filter((f) => f.icon === 'datetext' && f.host !== 'plate');
    // a transparent subdial contributes geometry only: its centre and radius still place
    // the flare, but the ink and its colour are the dial's, because the dial is the plane
    // the art actually prints on
    const hostEn = (id, alt) => { const l = id ? F.subLayers.find((q) => q.id === id) : null; return !l || l.transparent ? F.dialEn : (l.en || alt || F.dialEn); };
    // D3: a window's line is inked as drawComp inks its disc: its own text colour, else light on a dark disc
    lay.flares.forEach((f) => { if (f.winText) f.color = f.winTc && f.winTc !== 'auto' ? f.winTc : (f.winDisc === 'dark' || (f.winDisc !== 'light' && !!hostEn(f.host).dark)) ? '#ecdfbf' : '#18120b'; });
    const dfHost = (f) => (f.host === 'dial' ? { x: C, y: C, r: DR, en: F.dialEn } : (() => { const s = lay.subs.find((q) => q.id === f.host); return s ? { x: s.x, y: s.y, r: s.r, en: hostEn(f.host, en) } : { x: C, y: C, r: DR, en: F.dialEn }; })());
    const paintDF = (x, f, date, noClip, words) => { const h = dfHost(f); setFace(design.font || 'auto'); x.save(); x.beginPath(); if (noClip) x.rect(0, 0, S, S); else x.arc(h.x, h.y, h.r, 0, TAU); x.clip(); drawFlares(x, [f], h.en, pal, date, words, (F.inset || 1) * (F.dynK || 1)); x.restore(); setFace(fontKey); };
    // the bake's reads of the words (clock-logic textPass3): one fixed-set cell at one value, on
    // clear, in dial space (no band: the band is plate); and the colour a word is printed in
    F.wordTile = (f, which) => { const c = cv(S); paintDF(c.getContext('2d'), f, new Date(2026, 0, 1), false, which); return c; };
    F.wordColour = (f) => { const auto = !f.color || f.color === 'auto', st = f.style || 'print'; return !auto ? f.color : st === 'lume' ? LUME_INK : dfHost(f).en.ink; };
    let dk = null, dv = null;
    // words 'static': what the plate carries (the band and a fixed set's literals); the words the
    // clock writes are rows. A format with the time keys its cache by the second it shows.
    const dfTime = DF.some((f) => dtPlan(f).time);
    F.dateFlares = (date, words) => {
      if (!DF.length) return null;
      const key = (words || '') + '|' + date.toDateString() + (dfTime && words !== 'static' ? '|' + date.getHours() + ':' + date.getMinutes() + ':' + date.getSeconds() : ''); if (key === dk) return dv;
      const out = { dial: cv(S), subs: {} };
      DF.forEach((f) => { const t = f.host === 'dial' ? out.dial : out.subs[f.host] || (out.subs[f.host] = cv(S)); paintDF(t.getContext('2d'), f, date, false, words); });
      dk = key; dv = out; return out;
    };
    F.dateFlareSprites = () => {
      const res = [], y0 = new Date().getFullYear();
      DF.forEach((f) => {
        const seen = new Map(), idx = {};
        for (let t = new Date(y0, 0, 1); t.getFullYear() <= y0 + 1; t.setDate(t.getDate() + 1)) {
          const sv = fmtDate(f.fmt == null ? 'ddd DD MMM' : f.fmt, t, f.fcase);
          if (!seen.has(sv)) seen.set(sv, [String(seen.size + 1).padStart(4, '0'), new Date(t.getTime())]);
          idx[t.getFullYear() + '-' + String(t.getMonth() + 1).padStart(2, '0') + '-' + String(t.getDate()).padStart(2, '0')] = seen.get(sv)[0];
        }
        const texts = Object.fromEntries([...seen].map(([sv, [n]]) => [n, sv]));
        const fulls = [...seen.values()].map(([n, d]) => { const c = cv(S); paintDF(c.getContext('2d'), f, d); return [n, c]; });
        let b = [S, S, -1, -1];
        fulls.forEach(([, c]) => { const d = c.getContext('2d').getImageData(0, 0, S, S).data; for (let i = 3; i < d.length; i += 4) if (d[i]) { const p = (i - 3) / 4, x = p % S, y = (p / S) | 0; if (x < b[0]) b[0] = x; if (y < b[1]) b[1] = y; if (x > b[2]) b[2] = x; if (y > b[3]) b[3] = y; } });
        if (b[2] < 0) return;
        const bw = b[2] - b[0] + 1, bh = b[3] - b[1] + 1;
        fulls.forEach(([n, c]) => { const sp = cv(bw, bh); sp.getContext('2d').drawImage(c, -b[0], -b[1]); res.push({ id: f.id, type: 'flare-date', host: f.host, value: n, x: b[0], y: b[1], w: bw, h: bh, canvas: sp, format: f.fmt == null ? 'ddd DD MMM' : f.fmt, fcase: f.fcase || 'upper', index: idx, texts }); });
      });
      return res;
    };
    if (pf.length) { F.plateFlares = cv(S); const px = F.plateFlares.getContext('2d'); px.save(); px.beginPath(); px.arc(C, C, DR, 0, TAU); px.clip(); drawFlares(px, pf, { ink: '#e6dfcf', dark: 1 }, pal); px.restore(); }
    const OK = LIGHT.outerK;
    _.setTemp(o.outerTemp || o.temp || 2200, o.outerHue, o.outerSat);
    F.glass = buildGlass(OK, o.glassStyle); F.outer = buildOuter(OK, o.caseStyle, caseMetal(o), caseOpenR(o), design.bezelInk);
    glassExtras(F.glass, design);
    // The dial's crown cap is baked into the crystal here rather than trailed after its
    // hand at draw time — see drawCaps. One paint, on the one plane every export path and
    // the device already stack above the hands. Lower arbours' caps stay in the hand stack.
    drawCaps(F.glass.getContext('2d'), F.hands, SH);
    lay.dialHoles.concat(...Object.values(lay.subHoles)).forEach((h) => { if (h.lens && !h.hidden) drawLens(F.glass.getContext('2d'), h); });
    paintDiscIndex(F.glass.getContext('2d'), F.hands);
    // P5d.3n: the indexes, on the crystal over the turning rings (as a disc hand's always was)
    lay.indexes.forEach((ix) => paintIndex(F.glass.getContext('2d'), ix));
    _.setTemp(o.temp || 2200, o.hue, o.hueSat);
    const hostOf = (c) => (c.host === 'dial' ? { x: C, y: C, r: DR } : lay.subs.find((s) => s.id === c.host));
    const enOf = (c) => (c.host === 'dial' ? F.dialEn : (F.subLayers.find((q) => q.id === c.host) || {}).en || en);
    const paint = (ctx, c, date, i) => { setFace(fontKey); const h = hostOf(c); ctx.save(); ctx.beginPath(); ctx.arc(h.x, h.y, h.r, 0, TAU); ctx.clip(); drawComp(ctx, c, date, enOf(c), pal, i + 1); ctx.restore(); };
    let ck = null, cvals = null;
    // a wheel that reads the time of day re-draws with it; one that is smooth or eases, every frame
    const wheelTick = lay.wheels.some((w) => w.smooth || w.ease) ? 1 : lay.wheels.some((w) => w.spec.unit < 86400000) ? 1000 : 0;
    /* view (the stage's eye, D43 P5d.3d): { except: { id: 1 } } parts switched off one by one, and
     * { whole: { dial | <sub id>: 1 } } faces switched off, whose wheels then show whole -- the
     * disc itself, not the patch its cutouts frame. The bake never passes one. */
    // a rendered moon's tile turns at the moon's day, not at midnight: the cache keys on it too
    const moonLive = lay.comps.some((c) => c.type === 'moon');
    F.comps = (date, only, view) => {
      const ex = (view && view.except) || {}, wh = (view && view.whole) || {};
      const key = (only ? 'only[' + (only.join(',') || '-') + ']' : '*') + '|' + date.toDateString() + (moonLive ? '|m' + moonShown(date) : '') + (wheelTick ? '|' + Math.floor(date.getTime() / wheelTick) : '') + '|' + (F.wheelFill || '') + (F.wheelFill && F.wheelFillIds ? '[' + Object.keys(F.wheelFillIds).join(',') + ']' : '') + '|' + (view ? JSON.stringify(view) : '');
      if (key === ck) return cvals;
      const a = cv(S), subs = {};
      /* P5d.3h: everything under a face is drawn in the stack's own order (design.comps, bottom
       * first, as Layers lists it and the bake's table rows run): a rendered moon above a date
       * ring stays above it when the dial is hidden. The turning wheels' stack goes first, under
       * all of it, as its rows and cover lie under every plate on the device. */
      const ord = {}; (design.comps || []).forEach((c, i) => { ord[c.id] = i; });
      const items = [];
      lay.comps.forEach((c, i) => { if ((only && only.indexOf(c.id) < 0) || ex[c.id]) return; items.push({ host: c.host, at: ord[c.id] == null ? i : ord[c.id], draw: (t) => paint(t, c, date, i) }); });
      /* D43 P5d.3: the wheels, under their faces, drawn the way the dial draws them. A wheel that
       * snaps ships as its own plates at its own cutouts, so it is seen through those alone; the
       * wheels that turn ship as one stack under one cover, so they are seen through the union of
       * theirs (largest first: a big date's units disc rides on its tens ring), plus the whole disc
       * of one whose overhang is shown. A cutout switched off on the stage drops out of the view;
       * a face switched off shows its wheels whole. */
      const wheelsOf = {};
      lay.wheels.forEach((w) => { if ((!only || only.indexOf(w.id) >= 0) && !ex[w.id]) (wheelsOf[w.host] = wheelsOf[w.host] || []).push(w); });
      const turns = (w) => w.smooth || w.ease > 0 || w.spec.unit === 864e5 * 365 || w.exposed;   // orbtheme-baker.js wheelTurns3: smooth, eased, a year, or exposed
      const tops = {};
      const stack = (host, ws, bare) => (t) => {
        const en1 = host === 'dial' ? F.dialEn : (F.subLayers.find((q) => q.id === host) || {}).en || en;
        const st = cv(S), sx = st.getContext('2d');
        setFace(fontKey);
        ws.forEach((w) => { w.fill = F.wheelFill && (!F.wheelFillIds || F.wheelFillIds[w.id]) ? F.wheelFill : null; drawWheel(sx, w, date, en1, pal); w.fill = null; });
        // seen through its cutouts as an antialiased mask (a path clip is hard-edged, and its
        // stair-step showed through the dial's own soft hole edge), widened a hair so the dial's
        // edge, not the mask's, is the one the eye reads
        const mk = cv(S), mx = mk.getContext('2d'); mx.fillStyle = mx.strokeStyle = '#000'; mx.lineWidth = 2;
        ws.forEach((w) => { w.holes.forEach((q, j) => { if (w.cut[j] && ex[w.cut[j].id]) return; mx.beginPath(); holePath(q)(mx); mx.fill(); mx.stroke(); }); if (w.overhang) { mx.beginPath(); mx.arc(w.x, w.y, w.r, 0, TAU); mx.fill(); } });
        if (!wh[host] && !bare) { sx.globalCompositeOperation = 'destination-in'; sx.drawImage(mk, 0, 0); sx.globalCompositeOperation = 'source-over'; }
        t.drawImage(st, 0, 0);
      };
      Object.keys(wheelsOf).forEach((host) => {
        // an exposed wheel is seen whole, on top of its face (a ring the time is read off at an index)
        wheelsOf[host].filter((w) => w.exposed).forEach((w) => items.push({ host, at: ord[w.id] == null ? 0 : ord[w.id], top: true, draw: stack(host, [w], true) }));
        const all = wheelsOf[host].filter((w) => !w.exposed).sort((p, q) => q.r - p.r), tw = all.filter(turns);
        if (tw.length) items.push({ host, at: -1, draw: stack(host, tw) });
        all.filter((w) => !turns(w)).forEach((w) => items.push({ host, at: ord[w.id] == null ? 0 : ord[w.id], draw: stack(host, [w]) }));
      });
      items.sort((p, q) => p.at - q.at).forEach((it) => it.draw((it.top ? tops[it.host] || (tops[it.host] = cv(S)) : it.host === 'dial' ? a : subs[it.host] || (subs[it.host] = cv(S))).getContext('2d')));
      ck = key; cvals = { dial: a, subs, tops };
      return cvals;
    };
    /* The bake's two hooks on the wheels (D43 P5d.3). wheelFill: draw every wheel as one flat
     * colour instead of its art -- two renders in two colours say, per texel, how much of the
     * face covers the discs, which is the cover row. wheelDisc: one wheel's whole disc,
     * unclipped, standing at figure `idx` -- the row's art at P0. */
    // wheelFillIds ({ id: 1 }), when set, limits the fill to those wheels (Panel view's map of the
    // texels an undithered turning wheel shows through); the others draw as themselves
    F.wheelFill = null; F.wheelFillIds = null;
    F.wheelDisc = (ctx, id, idx) => {
      const w = lay.wheels.find((q) => String(q.id) === String(id)); if (!w) return null;
      setFace(fontKey); drawWheel(ctx, w, null, w.host === 'dial' ? F.dialEn : (F.subLayers.find((q) => q.id === w.host) || {}).en || en, pal, idx);
      return w;
    };
    /* D43: a drum's art, the barrel's figures laid flat on one strip a whole turn tall (2 pi r
     * at scale k), slot s holding figure (dir * s + foff) mod n centred on row s * pitch and
     * wrapping at the ends. The orb shows strip row phase + (h / 2 pi) asin(y / r) on each
     * line of the window, which is the barrel drawWheel draws: same figures, same squash. */
    F.wheelStrip = (id, k, foff) => {
      const w = lay.wheels.find((q) => String(q.id) === String(id)); if (!w || w.form !== 'barrel') return null;
      const sp = w.spec, n = sp.n, R = Math.max(2, Math.round(w.r * k)), W = Math.max(1, Math.round(w.len * k)), H = Math.round(TAU * R), pitch = H / n;
      const dark = w.bg ? false : !!(w.host === 'dial' ? F.dialEn : (F.subLayers.find((q) => q.id === w.host) || {}).en || en).dark;
      const bg = w.bg && w.bg !== 'auto' ? w.bg : dark ? '#1b1916' : '#f2ecdd', ink = w.ink && w.ink !== 'auto' ? w.ink : dark ? '#ecdfbf' : '#18120b';
      const c = cv(W, H), x = c.getContext('2d');
      setFace(fontKey);
      x.fillStyle = bg; x.fillRect(0, 0, W, H);
      x.font = wheelFontOf(w, w.fs * k); x.fillStyle = ink; x.textAlign = 'center'; x.textBaseline = 'middle';
      for (let s2 = 0; s2 < n; s2++) {
        const l = sp.lab((((w.dir * s2 + (foff | 0)) % n) + n) % n); if (!l) continue;
        for (const dy of [-H, 0, H]) x.fillText(l, W / 2, s2 * pitch + dy + w.fs * k * 0.05);
      }
      return { canvas: c, w: W, h: H, r: R };
    };
    F.shadow = SH;
    // noSh renders the hands with every cast shadow alpha-zeroed and nothing else
    // changed: the bake's pointer diff needs the ink alone, because the twin row —
    // not the hand plate — carries the shadow (§25.2, and orb_clock3.c's AUX_F_SHADOW).
    F.drawHands = (ctx, date, only, noH, noSh) => { let hs = only ? F.hands.filter((h) => only.indexOf(h.id) >= 0) : F.hands; if (noH) hs = hs.filter((h) => noH.indexOf(h.id) < 0); drawHands(ctx, hs, date, F.light, noSh ? { dir: [0, 0], kk: 0, dist: 0, blur: 0, op: 0, mv: 0, zero: true } : SH); };
    // The twin's own strength. The moving gate reads through it, so a bake asked
    // for no moving shadows ships no twin row at all: the FORMAT 2 kit export, the
    // FORMAT 3 aux twin and the in-browser bake all gate on this alpha alone.
    F.handShadow = (hd) => { const HS = handSh(hd, SH); return { color: 'rgb(' + (HS.col || '0,0,0') + ')', dx: SH.dir[0] * 1.6 * hd.h * HS.dist, dy: SH.dir[1] * 1.6 * hd.h * HS.dist, blur: 1.4 * hd.h * HS.blur, alpha: (HS.mv == null ? 1 : HS.mv) > 0.01 ? Math.min(1, 0.5 * SH.kk * HS.op) : 0 }; };
    F.hit = (x, y) => { for (let i = lay.hits.length - 1; i >= 0; i--) { const h = lay.hits[i]; if (Math.hypot(x - h.x, y - h.y) <= h.r) return h.id; } return null; };
    /* What sits under this pixel, top of the stack first -- the drawing order read
     * backwards: the hand sprites are the last thing before the glass, so a hand is
     * tested before the complication it turns across, then the dial disc. F.hit alone
     * answered only about complications, so clicking the face or a hand read as
     * "nothing" and deselected whatever the author had picked.
     * Returns plain { kind, id } targets -- never the record itself, whose canvas would
     * ride into React state and break anything that serialises a selection. */
    F.pickAll = (x, y, date) => {
      const out = [];
      const hs = F.hands || [];
      for (let i = hs.length - 1; i >= 0; i--) { const hd = hs[i]; if (handHit(hd, x, y, date)) out.push({ kind: 'hand', id: hd.id }); }
      for (let i = lay.hits.length - 1; i >= 0; i--) { const h = lay.hits[i]; if (Math.hypot(x - h.x, y - h.y) <= h.r) out.push({ kind: 'comp', id: h.id, of: h.of }); }
      /* A wheel is seen only through its cutouts, so a click on a cutout is a click on the wheel
       * that shows there: the wheel comes first (a drag moves it, its cutouts with it), its
       * cutout next on the same spot's second click (owner, 2026-11-06). */
      for (let i = 0; i < out.length; i++) {
        const w = out[i].of; if (!w) continue;
        const j = out.findIndex((q) => q.kind === 'comp' && q.id === w);
        if (j >= 0 && j < i) continue;
        if (j > i) out.splice(j, 1);
        out.splice(i, 0, { kind: 'comp', id: w }); i++;
      }
      out.forEach((q) => { delete q.of; });
      // The dial target means "the art under the cursor": under "no case" the uploaded
      // image keeps its authored reach while the drawn face eases inward, so its pixels
      // stay clickable out to the panel edge, not just inside the shrunk dial circle.
      const r = Math.hypot(x - C, y - C);
      const artLive = o.caseStyle === 'none' && (assetReady(design.sfArt) || assetReady(design.mkArt) || assetReady(design.wdArt) || assetReady(o.bgArt));
      if (!design.noDial && (r <= DR || (artLive && r * (F.dynK || 1) <= PANEL_R))) out.push({ kind: 'dial', id: 'dial' });
      return out;
    };
    F.pick = (x, y, date) => F.pickAll(x, y, date)[0] || null;
    // the selection outline: a part's own extent (o) where its grab circle is smaller than it
    F.outline = (id) => { const h = lay.hits.find((q) => q.id === id); return !h ? null : h.o != null ? Object.assign({}, h, { r: h.o }) : h; };
    // text kits for custom-format windows and date flares: end caps + a 1px tileable slice of the frame/plate,
    // and every glyph the format can produce, so firmware can assemble any string. Rendered unrotated at kit scale k.
    F.textKits = (k) => {
      k = k || 1;
      const kits = [], y0 = new Date().getFullYear(), Mk = (v) => C + (v - C) * k;
      const charset = (fmt, fcase) => { const set = new Set('0123456789'); for (let t = new Date(y0, 0, 1); t.getFullYear() <= y0 + 1; t.setDate(t.getDate() + 1)) for (const ch of fmtDate(fmt, t, fcase)) set.add(ch); return [...set].sort(); };
      const local = (src, cx, cy, rot, W, H) => { const c = cv(W, H), x = c.getContext('2d'); x.translate(W / 2, H / 2); x.scale(k, k); x.rotate(-(rot || 0)); x.translate(-cx, -cy); x.drawImage(src, 0, 0); return c; };
      const crop = (src, x, y, w, h) => { const c = cv(Math.max(1, w), Math.max(1, h)); c.getContext('2d').drawImage(src, -x, -y); return c; };
      const tileOf = (slice, w) => { const c = cv(Math.max(1, w), slice.height), x = c.getContext('2d'); for (let i = 0; i < w; i++) x.drawImage(slice, i, 0); return c; };
      const iso = (t) => t.getFullYear() + '-' + String(t.getMonth() + 1).padStart(2, '0') + '-' + String(t.getDate()).padStart(2, '0');
      lay.comps.forEach((c, i) => {
        // The built-in day-of-month window rides the same rail as the custom windows:
        // its 31 whole-value PNGs were one 40x32 disc re-inked 31 times (only ~4.5k of
        // the 40k pixels in the set ever differ), while ten digit tiles plus the plate
        // cover every date the field can hold. Weekday and month stay whole-value --
        // SUN..SAT needs 14 letters and JAN..DEC needs ~19, both more files than the
        // 7 / 12 whole-word sprites they replace.
        const isDate = c.type === 'date';
        if (!isDate && c.type !== 'custom') return;
        const h = c.hole, kk = c.k || 1, m = 4;
        /* The crop box is the hole's OWN extents. A rect states w/h; a round window -- a
         * cyclops under a domed crystal, an opening punched through an enamel dial for one
         * numeral -- carries radii instead, and reading h.w off it produced NaN, then a
         * zero-size canvas, then a drawImage throw that killed the whole kit export. The
         * circle's bounding box is the right box: the device assembles a strip and the
         * dial's own hole path clips what the strip's corners show. */
        const he = holeExtents(h), hw = he[0], hh = he[1];
        // A window's shade depends on where a pixel sits in the WINDOW, never on the string: the
        // host layer (the dial, or the host subdial) carries the frame ring, its drop shadow and
        // the aperture's inner shade, and the engine composes disc+ink FIRST and that host layer
        // SECOND, so the ink sits UNDER the shade. Measured on the modern preset's date field the
        // shade runs α 186 in the middle of a strip to 207 at either edge — a moving digit cannot
        // carry that on its own tile. So it ships once per window as shade.png, full window rect,
        // and the assembler lays it on LAST. Three pieces follow from that ordering:
        //   caps / slice  = the engine crop, shade included (nothing will be drawn over them)
        //   glyph band    = the same crop with the host subtracted INSIDE the hole path, so the
        //                   ink on a tile sits under exactly one shade instead of two
        //   shade.png     = the host clipped to the hole path — the ring band straddles that edge
        //                   and travels with the shade, which is why it is clipped to the path and
        //                   not to the axis-aligned box.
        const hp = holePath(h);
        /* Under "no case" the shipped dial carries the printed ring already eased in by
         * dynScale (buildDial's lens), while this pass crops and reports in authored space.
         * Sample the dial host back through the inverse lens so the caps and the shade are
         * cut from the frame ring that is really there, not from where it would be without
         * the opening. A subdial host is a raw unscaled canvas and passes straight through. */
        const pre = (o.caseStyle === 'none' ? F.dynK : 1) || 1;
        const put = (x, L, inv) => { if (inv && pre !== 1) { x.save(); x.translate(C, C); x.scale(1 / pre, 1 / pre); x.translate(-C, -C); x.drawImage(L, 0, 0); x.restore(); } else x.drawImage(L, 0, 0); };
        // The host plane that actually carries the frame ring at that spot. A
        // transparent subdial lays no plate, so the dial is the layer under the aperture
        // and the shade has to be sampled from it -- sampling the empty sub canvas would
        // ship a window with no frame and no inner shade at all.
        const hostSub = c.host === 'dial' ? null : (F.subLayers.find((q) => q.id === c.host) || null);
        const hostL = hostSub && !hostSub.transparent ? hostSub.canvas : F.dial;
        const hostCut = (keepInside) => {
          if (!hostL) return cv(1);
          const o = cv(S), x = o.getContext('2d');
          put(x, hostL, hostL === F.dial);
          x.globalCompositeOperation = keepInside ? 'destination-in' : 'destination-out';
          x.beginPath(); hp(x); x.fillStyle = '#000'; x.fill();
          return o;
        };
        // band plate: the disc with the host's OUTSIDE-the-path art (ring, drop shadow) laid in,
        // and nothing from inside the path — anything the band leaves transparent here is filled
        // by the strip underneath it, which was cut from the full engine crop.
        const paintPlate = (ctx) => {
          if (c.host !== 'dial') put(ctx, F.dial, true);
          paint(ctx, Object.assign({}, c, { fmt: '', blank: true }), new Date(), i);
          ctx.drawImage(hostCut(false), 0, 0);
        };
        const full = cv(S), fx = full.getContext('2d');
        if (c.host === 'dial') { paint(fx, Object.assign({}, c, { fmt: '', blank: true }), new Date(), i); put(fx, F.dial, true); }
        else { put(fx, F.dial, true); paint(fx, Object.assign({}, c, { fmt: '', blank: true }), new Date(), i); if (hostL) fx.drawImage(hostL, 0, 0); }
        const bandOnly = cv(S), bx0 = bandOnly.getContext('2d');
        paintPlate(bx0);
        const Wc = Math.ceil((hw + 2 * m) * k), Hc = Math.ceil((hh + 2 * m) * k), lc = local(full, h.x, h.y, h.rot, Wc, Hc);
        // The end cap is the strip's own end: half the aperture's WIDTH. A rect states it as
        // h.rad; a circle or an oval carries it as the horizontal radius, which is hw/2.
        // Taking the larger radius instead would strike a wide oval's caps twice as deep
        // as the ring it ends with.
        const cr = h.kind === 'circle' ? hw / 2 : (h.rad || 2.5);
        const e = Math.ceil((Math.max(cr, 3) + m + 2) * k), mid = Math.floor(Wc / 2), slice = crop(lc, mid, 0, 1, Hc);
        const band = crop(local(bandOnly, h.x, h.y, h.rot, Wc, Hc), mid, 0, 1, Hc);
        const shadeArt = { canvas: local(hostCut(true), h.x, h.y, h.rot, Wc, Hc), w: Wc, h: Hc };
        const en0 = enOf(c), dark = c.disc === 'dark' || (c.disc !== 'light' && !!en0.dark), ink = c.tc && c.tc !== 'auto' ? c.tc : dark ? '#ecdfbf' : '#18120b';
        setFace(fontKey);
        // the date field prints with no tracking and no 0.75k nudge (drawComp), so the
        // tiles have to be cut on those same metrics or the assembled run sits wrong
        const font = winFont(c, kk * k), ls = isDate ? 0 : 1.5 * kk * k, mx = cv(4).getContext('2d'); mx.font = font;
        const glyphs = (isDate ? '0123456789'.split('') : charset(c.fmt, c.fcase)).map((ch) => {
          const wNo = mx.measureText(ch).width, w = Math.max(1, Math.round(wNo + ls)), t = tileOf(band, w), tx = t.getContext('2d');
          tx.font = font; tx.fillStyle = ink; tx.textAlign = 'left'; tx.textBaseline = 'middle'; tx.fillText(ch, Math.round(ls / 2), Hc / 2 + kk * k);
          return { ch, canvas: t, w, h: Hc, adv: w, ox: 0 };
        });
        const idx = {};
        if (isDate) for (let d = 1; d <= 31; d++) idx[String(d).padStart(2, '0')] = String(d);   // padded key, unpadded ink: what to draw on the 5th is '5', not '05'
        else for (let t = new Date(y0, 0, 1); t.getFullYear() <= y0 + 1; t.setDate(t.getDate() + 1)) idx[iso(t)] = fmtDate(c.fmt, t, c.fcase);
        const advOf = {}; glyphs.forEach((g) => { advOf[g.ch] = g.adv; });
        const widestOf = (str) => [...str].reduce((a, ch) => a + (advOf[ch] || 0), 0);
        const widest = Math.max(0, ...Object.values(idx).map(widestOf));
        // The date field is authored, not fitted: the strip is exactly the plate the dial was
        // cut for, so the caps land on the frame ring they were cropped from. padX is the
        // clearance that is left over once the widest run is centred — the run is drawn LAST
        // and may legally overlap the cap zone, because that zone is flat disc there. It only
        // grows past the plate if the digits no longer fit the aperture at all.
        const runW = widest, spill = Math.max(0, runW - Math.floor(hw * k));
        const padX = isDate ? Math.max(0, Math.floor((Wc - runW) / 2)) : Math.round((4 + m) * k);
        const fitWidth = isDate ? (spill ? e * 2 + runW + 2 * Math.ceil(k) : Wc) : Math.max(Wc, e * 2 + 2 * padX + widest);
        if (isDate && spill) console.warn(c.id + ': the widest day needs ' + runW + 'px and the aperture is ' + hw + 'px — the run spills the frame');
        kits.push({ id: c.id, kind: isDate ? 'date' : 'window', host: c.host, centre: [+Mk(h.x).toFixed(2), +Mk(h.y).toFixed(2)], rotDeg: +((h.rot || 0) * 180 / Math.PI).toFixed(2), height: Hc,
          capL: { canvas: crop(lc, 0, 0, e, Hc), w: e, h: Hc }, capR: { canvas: crop(lc, Wc - e, 0, e, Hc), w: e, h: Hc }, slice: { canvas: slice, w: 1, h: Hc },
          shade: shadeArt,
          glyphs, padX, fitWidth, widest, format: isDate ? 'D' : c.fmt, fcase: c.fcase || 'upper', byDate: idx, opaque: true });
      });
      DF.forEach((f) => {
        const sz = (+f.size || 16), plate = f.bg && f.bg !== 'none', s2 = sz * (plate ? +f.fgScale || 1 : 1), pad = 6;
        const ph = plate ? 2 * sz * (+f.bgH || 1) : 0, pw = plate ? 2 * sz * (+f.bgW || 1.6) : 0, shp = f.bgShape || 'rect';
        const fam = (FONTS[f.font] && FONTS[f.font][1]) || SANS, font = (FW[f.weight] || '700') + ' ' + (s2 * 2 * k).toFixed(1) + 'px ' + fam, ls = (+f.spacing || 0) * s2 * k;
        const mx = cv(4).getContext('2d'); mx.font = font;
        const Hc = Math.ceil((plate ? ph : s2 * 2.8) * k + 2 * pad * k), base = Object.assign({}, f, { x: C, y: C, rot: 0, bgX: 0, bgY: 0 });
        const render = (ff) => { const full = cv(S); paintDF(full.getContext('2d'), ff, new Date(), true); return full; };
        let capL = null, capR = null, slice = null, Wc = 0, e = 0;
        if (plate) {
          Wc = Math.ceil((pw + 2 * pad) * k);
          const pl = local(render(Object.assign({}, base, { color: 'none' })), C, C, 0, Wc, Hc);
          const r = shp === 'pill' || shp === 'circle' ? ph / 2 : shp === 'rounded' ? Math.min(pw, ph) * 0.18 : 0;
          e = Math.ceil((r + pad + 2) * k);
          slice = crop(pl, Math.floor(Wc / 2), 0, 1, Hc); capL = { canvas: crop(pl, 0, 0, e, Hc), w: e, h: Hc }; capR = { canvas: crop(pl, Wc - e, 0, e, Hc), w: e, h: Hc };
        }
        const glyphs = charset(f.fmt == null ? 'ddd DD MMM' : f.fmt, f.fcase).map((ch) => {
          const wNo = mx.measureText(ch).width, adv = Math.max(1, Math.round(wNo + ls));
          const g = render(Object.assign({}, base, { icon: 'text', text: ch, spacing: 0, bg: 'none', height: plate ? 0 : f.height }));
          if (plate) {
            const w = adv, t = tileOf(slice, w), lg = local(g, C, C, 0, w, Hc), tx = t.getContext('2d'); tx.drawImage(lg, 0, 0);
            return { ch, canvas: t, w, h: Hc, adv, ox: 0 };
          }
          const ox = Math.ceil(pad * k), w = adv + 2 * ox;
          return { ch, canvas: local(g, C, C, 0, w, Hc), w, h: Hc, adv, ox };
        });
        const idx = {}; for (let t = new Date(y0, 0, 1); t.getFullYear() <= y0 + 1; t.setDate(t.getDate() + 1)) idx[iso(t)] = fmtDate(f.fmt == null ? 'ddd DD MMM' : f.fmt, t, f.fcase);
        const advOf = {}; glyphs.forEach((g) => { advOf[g.ch] = g.adv; });
        const widestOf = (str) => [...str].reduce((a, ch) => a + (advOf[ch] || 0), 0);
        const widest = Math.max(0, ...Object.values(idx).map(widestOf));
        // padX is the inner padding the assembler keeps between a cap and the run. Reading it
        // off today's string made the manifest shift whenever the export day changed. Derive it
        // from the widest string the format can produce: the authored plate survives whenever the
        // run fits inside it, and the strip only grows past the plate (by tiling the slice) when
        // it does not -- so a long date never overruns the caps it is drawn between.
        const padX = plate ? Math.max(Math.ceil(2 * k), Math.floor((Wc - e * 2 - widest) / 2)) : 0;
        const fitWidth = plate ? Math.max(Wc, e * 2 + widest + 2 * padX) : widest;
        kits.push({ id: f.id, kind: 'flare', host: f.host, centre: [+Mk(f.x).toFixed(2), +Mk(f.y).toFixed(2)], rotDeg: +((f.rot || 0) * 180 / Math.PI).toFixed(2), height: Hc,
          capL, capR, slice: slice ? { canvas: slice, w: 1, h: Hc } : null, glyphs, padX, fitWidth, widest,
          format: f.fmt == null ? 'ddd DD MMM' : f.fmt, fcase: f.fcase || 'upper', byDate: idx, opaque: !!plate });
      });
      setFace(fontKey);
      return kits;
    };
    F.compHoles = (ids) => lay.comps.filter((c) => ids.indexOf(c.id) >= 0).map((c) => c.hole);
    F.compSprites = () => {
      const out = [];
      lay.comps.forEach((c, i) => {
        // 'custom' ships its letters through textKits(); so does the day-of-month field
        // now (see textKits), so neither needs a whole-value sprite here.
        if (c.type === 'custom' || c.type === 'date') return;
        const vals = c.type === 'date' ? Array.from({ length: 31 }, (_, k) => [String(k + 1).padStart(2, '0'), new Date(2026, 0, k + 1)])
          : c.type === 'day' ? DAYS.map((d, k) => [d, new Date(2026, 1, 1 + k)])
          : c.type === 'month' ? MONTHS.map((m, k) => [m, new Date(2026, k, 1)])
          : c.type === 'custom' ? (() => { const y0 = new Date().getFullYear(), seen = new Map(), idx = {}; for (let t = new Date(y0, 0, 1); t.getFullYear() <= y0 + 1; t.setDate(t.getDate() + 1)) { const sv = fmtDate(c.fmt, t, c.fcase); if (!seen.has(sv)) seen.set(sv, [String(seen.size + 1).padStart(4, '0'), new Date(t.getTime())]); idx[t.getFullYear() + '-' + String(t.getMonth() + 1).padStart(2, '0') + '-' + String(t.getDate()).padStart(2, '0')] = seen.get(sv)[0]; } c.index = idx; c.texts = Object.fromEntries([...seen].map(([sv, [n]]) => [n, sv])); return [...seen.values()]; })() : null;
        const b = holeBox(c.hole), pad = c.type === 'moon' ? 0 : 5 * (c.k || 1);
        const bx = Math.floor(b[0] - pad), by = Math.floor(b[1] - pad), bw = Math.ceil(b[2] + pad) - bx, bh = Math.ceil(b[3] + pad + (c.type === 'moon' && c.hole.kind === 'moon' && !c.hole.rot ? 2 : 0)) - by;
        const list = vals || Array.from({ length: 30 }, (_, k) => [String(k).padStart(2, '0'), k / 30]);
        list.forEach(([name, v]) => {
          const full = cv(S), fx = full.getContext('2d');
          if (c.type === 'moon') { setFace(fontKey); const h = hostOf(c); fx.save(); fx.beginPath(); fx.arc(h.x, h.y, h.r, 0, TAU); fx.clip(); drawComp(fx, c, null, enOf(c), pal, i + 1, v); fx.restore(); }
          else paint(fx, c, v, i);
          const sp = cv(bw, bh); sp.getContext('2d').drawImage(full, -bx, -by);
          out.push({ id: c.id, type: c.type, host: c.host, value: name, ...(c.type === 'custom' ? { format: c.fmt, fcase: c.fcase || 'upper', index: c.index, texts: c.texts } : {}), x: bx, y: by, w: bw, h: bh, canvas: sp });
        });
      });
      return out;
    };
    return F;
  }

  // base = movement() result (static plate, inner-light haze, optional live tourbillon); gt = one geartrain frame
  /* §31's comp-table punch: clear the apertures of the given holes to alpha 0 so a
   * host tile lets the row beneath it show through, with no shadow and no rim —
   * the rim art of the host is its own row's job, already baked around the hole. */
  function punchHoles(ctx, holes) {
    ctx.save(); ctx.globalCompositeOperation = 'destination-out'; ctx.fillStyle = '#000';
    holes.forEach((h) => { ctx.beginPath(); holePath(h)(ctx); ctx.fill(); });
    ctx.restore();
  }
  function drawCage(ctx, base, gt, date) {
    if (!gt || !gt.cage || !base || !base.cageAt) return;
    const [x, y] = base.cageAt;
    ctx.save(); ctx.translate(x, y); ctx.rotate(TURN.second(date) * TAU - (base.cageOff || 0)); ctx.translate(-x, -y); ctx.drawImage(gt.cage, 0, 0); ctx.restore();
  }
  function compose(out, base, gt, F, date, hidden, compOnly, noHands, noSh) {
    hidden = hidden || {};
    out.setTransform(1, 0, 0, 1, 0, 0); out.globalCompositeOperation = 'source-over'; out.globalAlpha = 1; out.filter = 'none';
    out.fillStyle = '#000'; out.fillRect(0, 0, S, S);
    const k = F.inset || 1;
    let ctx = out;
    if (k < 1) { if (!F._in) F._in = cv(S); ctx = F._in.getContext('2d'); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, S, S); ctx.fillStyle = '#000'; ctx.fillRect(0, 0, S, S); }
    /* The opening under "no case": everything the engine RENDERS is eased in to fit inside
     * the ring the guide paints, and the author's own images are not. The dial arrives
     * already baked through this scale (buildDial's lens) so it blends as it stands, and
     * the plate-slot backdrop rides F.bgL untransformed -- the two pieces that must never
     * be resampled by the slider. A drawn case never reaches this: it eases the whole face
     * (art included) through the inset pass above instead, exactly as always. */
    const dk = F.dynK || 1;
    const dz = (fn) => { if (dk === 1) return fn(); ctx.save(); ctx.translate(C, C); ctx.scale(dk, dk); ctx.translate(-C, -C); fn(); ctx.restore(); };
    if (!hidden.movement && base) dz(() => ctx.drawImage(base.plate, 0, 0));
    if (!hidden.movement && F.bgL) ctx.drawImage(F.bgL, 0, 0);
    if (!hidden.movement && F.plateFlares) dz(() => ctx.drawImage(F.plateFlares, 0, 0));
    // hidden.cage drops ONLY the carriage: the train still rides, the plate the bake
    // ships never carries a frozen arrow. FORMAT 2 strips it the same way (exportKit's
    // noCage copy); FORMAT 3 needs the flag because its walk composes the plate for real.
    if (!hidden.geartrain && gt) dz(() => { ctx.drawImage(gt, 0, 0); if (!hidden.cage) drawCage(ctx, base, gt, date); });
    if (base && !(hidden.movement && hidden.geartrain)) dz(() => { ctx.globalCompositeOperation = 'lighter'; ctx.drawImage(base.haze, 0, 0); ctx.globalCompositeOperation = 'source-over'; });
    /* v1.9.5 (owner): hidden.seeTrain (0..1) is the editor stage's see-through while the
     * geartrain or the clock insides is selected: everything that sits above the plate (the
     * discs, the dial, the sub-dials and what they frame, the hands) is drawn on a layer of its
     * own and laid over the train at that opacity, so the train shows through. The glass and the
     * case keep their full strength. Only the editor's stage asks for it: a bake, the Panel view
     * and every thumbnail compose without it, so the design and the shipped look never change. */
    const st = +hidden.seeTrain > 0 && +hidden.seeTrain < 1 ? +hidden.seeTrain : 0, under = st ? ctx : null;
    if (st) { if (!F._see) F._see = cv(S); ctx = F._see.getContext('2d'); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1; ctx.clearRect(0, 0, S, S); }
    // the stage's eye, part by part (hidden.ids), and a hidden face shows its wheels whole
    const ids = hidden.ids || {};
    if (Object.keys(ids).length) noHands = (noHands || []).concat(Object.keys(ids));
    const whole = {}; if (hidden.dial) whole.dial = 1; F.subLayers.forEach((sl) => { if (hidden.subdials || ids[sl.id]) whole[sl.id] = 1; });
    const view = Object.keys(ids).length || Object.keys(whole).length ? { except: ids, whole } : null;
    const cp = F.comps(date, compOnly, view), df = F.dateFlares ? F.dateFlares(date, hidden.liveWords ? 'static' : undefined) : null;
    if (!hidden.complications) dz(() => ctx.drawImage(cp.dial, 0, 0));
    // hidden.sealed: the dial as it ships under its value rows -- its date, moon and wheel
    // apertures uncut, because the device always composites a value over them. The bake's
    // plate walk asks for it, or the train turning behind a sealed aperture reads as plate motion.
    if (!hidden.dial) { ctx.drawImage(Array.isArray(hidden.sealed) && F.dialSealedFor ? F.dialSealedFor(hidden.sealed) : hidden.sealed && F.dialSealed ? F.dialSealed : F.dial, 0, 0); if (df) dz(() => ctx.drawImage(df.dial, 0, 0)); }
    if (!hidden.complications && cp.tops && cp.tops.dial) dz(() => ctx.drawImage(cp.tops.dial, 0, 0));   // exposed wheels ride over the dial
    const lifted = {}; (F.liveSeq || []).forEach((e) => { if (e.kind === 'sub') lifted[e.id] = 1; });
    const subBlock = (sl) => {
      if (!hidden.complications && cp.subs[sl.id]) dz(() => ctx.drawImage(cp.subs[sl.id], 0, 0));
      if (!hidden.subdials && !ids[sl.id]) { dz(() => ctx.drawImage(sl.canvas, 0, 0)); if (df && df.subs[sl.id]) dz(() => ctx.drawImage(df.subs[sl.id], 0, 0)); }
      if (!hidden.complications && cp.tops && cp.tops[sl.id]) dz(() => ctx.drawImage(cp.tops[sl.id], 0, 0));
    };
    F.subLayers.forEach((sl) => { if (!lifted[sl.id]) subBlock(sl); });
    /* D43 P4b: the live band in stack order. With nothing lifted this is one drawHands
     * call, as it always was; a lifted sub-dial face (with what it prints and frames)
     * paints between the hand segments it was dropped among. The plate bake holds the
     * hands back (hidden.hands), so it holds the lifted faces back with them: they ship
     * as still rows at their own depth instead. */
    if (!hidden.hands) {
      const seq = F.liveSeq || [], subOf = {}; F.subLayers.forEach((sl) => { subOf[sl.id] = sl; });
      if (!seq.some((e) => e.kind === 'sub')) dz(() => F.drawHands(ctx, date, compOnly, noHands, noSh));
      else {
        let seg = [];
        const flush = () => { if (!seg.length) return; const ids = compOnly ? seg.filter((id) => compOnly.indexOf(id) >= 0) : seg; if (ids.length) dz(() => F.drawHands(ctx, date, ids, noHands, noSh)); seg = []; };
        // A bake render (compOnly given) never draws a lifted face: the face ships as its
        // own still row. The discs it frames still draw, filtered like every comp, so a
        // window's value tiles keep their art and its plate stays the disc alone.
        const liftBlock = (sl) => {
          if (!compOnly) return subBlock(sl);
          if (!hidden.complications && cp.subs[sl.id]) dz(() => ctx.drawImage(cp.subs[sl.id], 0, 0));
        };
        // a fold entry is plate-baked: the subBlock walk above already drew it, so the live
        // band walks past it entirely -- no flush, the hand segments either side stay one call
        seq.forEach((e) => { if (e.kind === 'hand') seg.push(e.id); else if (e.kind === 'sub') { flush(); if (subOf[e.id]) liftBlock(subOf[e.id]); } });
        flush();
      }
    }
    if (st) { under.save(); under.setTransform(1, 0, 0, 1, 0, 0); under.globalCompositeOperation = 'source-over'; under.globalAlpha = st; under.drawImage(F._see, 0, 0); under.globalAlpha = 1; under.restore(); ctx = under; }
    if (!hidden.glass) dz(() => ctx.drawImage(F.glass, 0, 0));
    if (k < 1) { out.save(); out.translate(C, C); out.scale(k, k); out.translate(-C, -C); out.drawImage(F._in, 0, 0); out.restore(); }
    if (!hidden.outer) out.drawImage(F.outer, 0, 0);
  }
  /* D43 §5.2: the stage split the way the device stacks it, for the Panel view. `under`
   * is compose() with the hands, glass and case held back (opaque: what the plate row
   * and the folds carry); `hands` is the hands and their shadows alone on transparency
   * (the live rows); `top` is the glass and the case alone on transparency (the crystal
   * overlay). Every transform compose() applies — the zoom (dynK) and the case inset —
   * is applied the same way, so the three layers stack back to the design pixels. */
  // compose()'s lens onto a layer: the opening's zoom (dynK) inside the case inset (k), both
  // about the centre, exactly as compose() draws through them
  function lensDraw(dst, F, fn) {
    const k = F.inset || 1, dk = F.dynK || 1, o = dst.getContext('2d');
    let ctx = o, tmp = null;
    if (k < 1) { tmp = cv(S); ctx = tmp.getContext('2d'); }
    if (dk === 1) fn(ctx); else { ctx.save(); ctx.translate(C, C); ctx.scale(dk, dk); ctx.translate(-C, -C); fn(ctx); ctx.restore(); }
    if (tmp) { o.save(); o.translate(C, C); o.scale(k, k); o.translate(-C, -C); o.drawImage(tmp, 0, 0); o.restore(); }
  }
  /* The crystal as the device stacks it, alone on transparency: the glass through the lens,
   * the case over it, in compose()'s order. One function for the Panel view's top layer and
   * the bake's overlay row, so the orb's crystal is the one the editor draws (the bake once
   * folded them the other way round, case under glass, and the glass's reflections came out a
   * step darker wherever both are partial). */
  function topLayer(F, hidden) {
    hidden = hidden || {};
    const top = cv(S);
    if (!hidden.glass) lensDraw(top, F, (ctx) => ctx.drawImage(F.glass, 0, 0));
    if (!hidden.outer) top.getContext('2d').drawImage(F.outer, 0, 0);
    return top;
  }
  function composeLayers(base, gt, F, date, hidden, compOnly) {
    hidden = hidden || {};
    const under = cv(S), hands = cv(S), top = topLayer(F, hidden);
    compose(under.getContext('2d'), base, gt, F, date, Object.assign({}, hidden, { hands: 1, glass: 1, outer: 1 }));
    const inset = (dst, fn) => lensDraw(dst, F, fn);
    if (!hidden.hands) inset(hands, (ctx) => F.drawHands(ctx, date));
    /* D43 P4b: the live band as the device stacks it, bottom first — runs of hands
     * (sprites, shipped truncated) and lifted sub-dial faces (still rows, shipped
     * dithered like any still plane). `hands` stays the whole set for callers that
     * want one layer; `live` is the ordered list Panel view blends. */
    const live = [], seq = hidden.hands ? [] : (F.liveSeq || []), subOf = {};
    F.subLayers.forEach((sl) => { subOf[sl.id] = sl; });
    // compOnly: the bake asks for a lifted face with only its static discs; its live
    // windows ship as their own value rows (D43 P4b)
    const cp = F.comps(date, compOnly), df = compOnly ? null : (F.dateFlares ? F.dateFlares(date) : null);
    let run = [];
    const flush = () => { if (!run.length) return; const ids = run; const c = cv(S); inset(c, (ctx) => F.drawHands(ctx, date, ids)); live.push({ canvas: c, still: false }); run = []; };
    seq.forEach((e) => {
      if (e.kind === 'hand') { run.push(e.id); return; }
      if (e.kind === 'fold') return;                                        // P5e: plate-baked, no live row
      flush();
      const sl = subOf[e.id]; if (!sl) return;
      const c = cv(S);
      inset(c, (ctx) => {
        if (!hidden.complications && cp.subs[sl.id]) ctx.drawImage(cp.subs[sl.id], 0, 0);
        if (!hidden.subdials) { ctx.drawImage(sl.canvas, 0, 0); if (df && df.subs[sl.id]) ctx.drawImage(df.subs[sl.id], 0, 0); }
      });
      live.push({ canvas: c, still: true, id: e.id });
    });
    flush();
    return { under, hands, top, live };
  }
  /* What fits a hand to a face, as the hand's own values (a copy, never a link): a slider's
   * track as its slide path and the slot's place as its own, a round face's tilt as its zero.
   * The editor applies it when a hand is added on a face, and on Fit to the face. */
  function faceFit(h, S) {
    const tilt = +S.rot || 0, num = (v) => v != null && v !== '' && isFinite(+v), out = {};
    const sg = h.dir === 'ccw' ? -1 : 1, m0 = h.motion || {}, cad = {};
    ['cadence', 'steps', 'ease', 'p'].forEach((q) => { if (m0[q] != null) cad[q] = m0[q]; });
    if (S.form === 'slider') {
      const r = Math.max(10, +S.size || 50), len = Math.max(40, Math.min(400, S.slideLen == null ? Math.round(r * 2) : +S.slideLen));
      const ang = S.slideAngle == null ? 0 : +S.slideAngle, a = rad(ang), hh = Math.max(14, r * 0.5), off = -hh * 0.32;
      const sw = Math.max(5, Math.min(hh * 0.8, S.slotW == null ? r * 0.16 : +S.slotW)), dx = -Math.sin(a) * off, dy = Math.cos(a) * off;
      Object.assign(out, { motion: Object.assign(cad, { path: 'slide', angle: ang, from: -sg * len / 2, travel: sg * len }), markR: Math.max(3, sw * 0.42),
        // the slot's own place on its plate, as the hand's place about the face's centre
        dist: Math.round(Math.hypot(dx, dy) * 100) / 100, angle: Math.round(((Math.atan2(dx, -dy) * 180) / Math.PI - tilt) * 100) / 100,
        start: null, span: null, dir: null });
    } else {
      const m = Object.assign({}, m0); if (m.path && m.path !== 'rotate' && m.path !== 'disc' && m.path !== 'retrograde') delete m.path;
      Object.assign(out, { start: m.path === 'retrograde' ? null : tilt || null, angle: null, dist: null, motion: Object.keys(m).length ? m : null });
    }
    return out;
  }
  /* A hand's scale (drawScales): a look, and the fields that look reads, each off its default.
   * From the tip is no field (gap only); a radius set outright is at 'fixed'. */
  function canonScale(c) {
    const sc = c.scale;
    if (!sc || typeof sc !== 'object' || !SCALE_STYLES[sc.style] || sc.style === 'none') { delete c.scale; return; }
    const fam = scaleFamily(sc.style), out = { style: sc.style }, okc = (v) => typeof v === 'string' && v && v !== 'auto', font = (v) => (v && v !== 'auto' && FONTS[v] ? v : null);
    const one = (v) => (numOk(v) && +v > 0 && Math.abs(+v - 1) > 1e-9 ? +v : null);
    if (sc.at === 'fixed' && +sc.radius > 0) { out.at = 'fixed'; out.radius = +sc.radius; } else if (numOk(sc.gap)) out.gap = +sc.gap;
    const o = { font: font(sc.font), color: okc(sc.color) ? sc.color : null, size: one(sc.size),
      orient: sc.orient === 'radial' || sc.orient === 'upright' ? (sc.orient === (sc.style === 'roman' ? 'radial' : 'upright') ? null : sc.orient) : null };
    if (fam === 'chapter') Object.assign(o, { figures: DENSITY[sc.figures] && sc.figures !== 'all' ? sc.figures : null, size12: one(sc.size12), sizeQ: one(sc.sizeQ),
      font12: font(sc.font12), fontQ: font(sc.fontQ), color12: okc(sc.color12) ? sc.color12 : null, colorQ: okc(sc.colorQ) ? sc.colorQ : null,
      finish: sc.style !== 'batons' && ['applied', 'lume', 'engraved'].includes(sc.finish) ? sc.finish : null, rim: (sc.style === 'plots' || sc.style === 'framed') && isHex(sc.rim) ? sc.rim : null });
    if (fam === 'face' && (sc.weight === 'regular' || sc.weight === 'italic')) o.weight = sc.weight;
    if (fam === 'ring' && sc.between === true) o.between = true;
    Object.keys(o).forEach((k) => { if (o[k] != null) out[k] = o[k]; });
    // clock-yes 20 (a glow behind the print): the shape a word's glow takes — a
    // colour, a softness, a strength. No colour, no glow; the defaults (softness
    // 3 px, strength 0.8) stay off the record, so a plain glow round a print reads
    // as little changed as one can be.
    const gl = sc.glow;
    if (gl && typeof gl === 'object' && typeof gl.color === 'string' && gl.color.charAt(0) === '#') {
      out.glow = { color: gl.color };
      const bl = numOk(gl.blur) ? Math.min(8, Math.max(0.5, Math.round(+gl.blur * 2) / 2)) : 3;
      if (bl !== 3) out.glow.blur = bl;
      const op = numOk(gl.opacity) ? Math.min(1, Math.max(0.05, Math.round(+gl.opacity * 100) / 100)) : 0.8;
      if (op !== 0.8) out.glow.opacity = op;
    }
    c.scale = out;
  }
  const num01 = (v, lo, hi, dflt, q) => { const n = v == null || v === '' || !isFinite(+v) ? dflt : +v; return Math.round(Math.max(lo, Math.min(hi, n)) * q) / q; };
  function canonCrt(c0) {
    const c = { strength: num01(c0.strength, 0, 1, 0.35, 100), spacing: Math.max(2, Math.min(8, Math.round(isFinite(+c0.spacing) && +c0.spacing ? +c0.spacing : 3))), weight: num01(+c0.weight || 1, 0.5, 3, 1, 10) };
    const ph = Math.round(isFinite(+c0.phase) ? +c0.phase : 0), p = ((ph % c.spacing) + c.spacing) % c.spacing;
    if (p) c.phase = p;
    const e = c0.edge == null || !isFinite(+c0.edge) ? GLASS_EDGE : Math.round(Math.max(1, Math.min(GLASS_EDGE, +c0.edge)));
    if (e !== GLASS_EDGE) c.edge = e;
    if (c0.over === true) c.over = true;
    return c;
  }
  function canonGlare(g0) {
    // a look drawn in code takes the place of a picture: its name and seed, and its own blend by default
    const look = typeof g0.gen === 'string' && Object.prototype.hasOwnProperty.call(GLASS_GEN, g0.gen) ? g0.gen : null;
    const g = look ? { gen: look } : { art: g0.art };
    if (look && seedOf(g0.seed) !== 1) g.seed = seedOf(g0.seed);
    g.mode = g0.mode === 'asis' || g0.mode === 'luma' || g0.mode === 'light' ? g0.mode : look ? GLASS_GEN[look].mode : 'light';
    if (g0.opacity != null) g.opacity = num01(g0.opacity, 0.05, 1, 0.5, 100);
    const sc = g0.scale == null || !isFinite(+g0.scale) ? 1 : Math.max(GLARE_SCALE[0], Math.min(GLARE_SCALE[1], +g0.scale));
    if (sc !== 1) g.scale = Math.abs(sc * S - Math.round(sc * S)) < 1e-6 ? sc : Math.round(sc * 1e4) / 1e4;
    const r = isFinite(+g0.rotate) ? ((Math.round(+g0.rotate) % 360) + 360) % 360 : 0;
    if (r) g.rotate = r;
    ['x', 'y'].forEach((k) => { const v = isFinite(+g0[k]) ? Math.round(Math.max(-GLASS_MOVE, Math.min(GLASS_MOVE, +g0[k]))) : 0; if (v) g[k] = v; });
    const e = g0.edge == null || !isFinite(+g0.edge) ? GLASS_EDGE : Math.round(Math.max(1, Math.min(GLASS_EDGE, +g0.edge)));
    if (e !== GLASS_EDGE) g.edge = e;
    return g;
  }
  function canonDesign(d) {
    if (!d.surface || d.surface === 'enamel') { delete d.surface; delete d.texture; }
    if (d.texture != null && +d.texture === 1) delete d.texture;
    if ((!DIAL_COLORS[d.color] && !isHex(d.color)) || d.color === 'cream') delete d.color;
    ['aging', 'stains', 'dust'].forEach((k) => { if (d[k] != null && +d[k] === 1) delete d[k]; });
    // the dial is a sheet (owner, 2026-11-06): no print, figures, ring or typeface of its own -- its hands' scales print
    ['print', 'numerals', 'numOrient', 'numColor', 'numScale', 'n12Scale', 'nQScale', 'n12Font', 'nQFont', 'n12Color', 'nQColor', 'numStyle', 'plotRim', 'font',
      'perim', 'perimShrink', 'perimColor', 'perimFont', 'perimOrient', 'perimSize', 'perimPos', 'perimRot', 'hv'].forEach((k) => delete d[k]);
    if (!isHex(d.bezelInk)) delete d.bezelInk;
    if (!isHex(d.overlay)) delete d.overlay;
    if (!d.openwork || d.openwork === 'none') ['openwork', 'owBar', 'owRing', 'owHub', 'owRim', 'owInlay', 'owDepth'].forEach((k) => delete d[k]);
    if (!d.secStyle || d.secStyle === 'classic') delete d.secStyle;
    if (d.noDial !== true) delete d.noDial;   // the dial removed (a part like any other); kept only when true
    if (d.dir !== 'ccw') delete d.dir;   // the dial's direction: clockwise is no field at all
    // what lies in the glass (schema 5; glassExtras): CRT lines and the glass overlay, every number
    // held to its control's range and every default left out, so an untouched part writes nothing
    if (d.crt && typeof d.crt === 'object') { const c0 = d.crt, c = canonCrt(c0); d.crt = c; } else delete d.crt;
    if (d.glare && typeof d.glare === 'object' && ((typeof d.glare.art === 'string' && d.glare.art) || Object.prototype.hasOwnProperty.call(GLASS_GEN, d.glare.gen))) d.glare = canonGlare(d.glare); else delete d.glare;
    /* Uploaded art is REFERENCED here, never embedded: a design carries the asset id
     * (and the placed geometry), the bytes live in the browser's asset store, and the
     * design document (in a theme or a design file) carries them. Every default is
     * deleted on purpose, so an untouched watch serialises to the same design. */
    const blank = (v) => v == null || v === '';
    const stripArt = (p, defSize) => {
      const keys = [p + 'Art', p + 'Fit', p + 'X', p + 'Y', p + 'Size', p + 'Zoom', p + 'Opacity', p + 'Rot', p + 'FinishBlend', p + 'FinishColor', p + 'FinishKey', p + 'FinishKeyTol', p + 'Key', p + 'KeyTol', p + 'KeyEdge', p + 'Adj'];
      if (blank(d[p + 'Art'])) { keys.forEach((k) => delete d[k]); return; }
      if (!d[p + 'Fit'] || d[p + 'Fit'] === 'cover') delete d[p + 'Fit'];
      [p + 'X', p + 'Y'].forEach((k) => { if (+d[k] === 0 || blank(d[k])) delete d[k]; });
      // Zoom was a second scale on top of Size (the engine draws Size x Zoom), so a design that
      // carries one folds it into Size and the field goes (owner, 2026-11-05): one slider
      if (!blank(d[p + 'Zoom']) && +d[p + 'Zoom'] > 0 && +d[p + 'Zoom'] !== 1) d[p + 'Size'] = Math.round((blank(d[p + 'Size']) ? defSize : +d[p + 'Size']) * +d[p + 'Zoom']);
      delete d[p + 'Zoom'];
      if (blank(d[p + 'Size']) || +d[p + 'Size'] === defSize) delete d[p + 'Size'];
      if (blank(d[p + 'Opacity']) || +d[p + 'Opacity'] === 1) delete d[p + 'Opacity'];
      if (blank(d[p + 'Rot']) || +d[p + 'Rot'] === 0) delete d[p + 'Rot'];       // 0° is the identity, same rule as the zoom
      if (FINISH_BLENDS.indexOf(d[p + 'FinishBlend']) < 0) delete d[p + 'FinishBlend'];
      if (!d[p + 'FinishBlend'] || !isHex(d[p + 'FinishColor'])) delete d[p + 'FinishColor'];
      // the colour key gates the blend, so it is meaningless without the blend above it,
      // and its tolerance is meaningless without the key -- each goes with its parent.
      // A tolerance of 0 is a real authored choice (match the colour exactly) and stays;
      // an absent one is not a choice, and means the engine default.
      if (!d[p + 'FinishBlend'] || !isHex(d[p + 'FinishKey'])) delete d[p + 'FinishKey'];
      const tol = d[p + 'FinishKeyTol'];
      if (!d[p + 'FinishKey'] || tol === '' || tol == null || !(+tol >= 0) || +tol > 128) delete d[p + 'FinishKeyTol'];
      else d[p + 'FinishKeyTol'] = Math.round(+tol);
      // the see-through colour, and its clear and solid distances, each only under its
      // parent; an absent number means the engine default (SEE_TOL_DEF, SEE_EDGE_DEF)
      if (!isHex(d[p + 'Key'])) delete d[p + 'Key'];
      [p + 'KeyTol', p + 'KeyEdge'].forEach((k) => {
        const v = d[k];
        if (!d[p + 'Key'] || v === '' || v == null || !(+v >= 0) || +v > 255) delete d[k];
        else d[k] = Math.round(+v);
      });
      /* clock-yes 21 (Y3): the picture adjustments. Clamped here; a colour that is not a hex
       * drops its adjustment, not the record; and every default (darken 0, blur 0, full
       * strength, angle 0) stays off the record, so a picture nobody touched canonicalises
       * to no Adj field at all -- as little changed as a default can be. */
      const A = d[p + 'Adj'];
      delete d[p + 'Adj'];
      if (A && typeof A === 'object') {
        const q = {}, r2 = (v) => Math.round(v * 100) / 100;
        const dk = numOk(A.darken) && +A.darken > 0 ? Math.min(1, r2(+A.darken)) : 0;
        if (dk > 0) q.darken = dk;
        const bl = numOk(A.blur) && +A.blur > 0 ? Math.min(8, Math.round(+A.blur * 2) / 2) : 0;
        if (bl > 0) q.blur = bl;
        const tn = A.tint;
        if (tn && typeof tn === 'object' && isHex(tn.color)) {
          const am = numOk(tn.amount) ? Math.max(0, Math.min(1, r2(+tn.amount))) : 1;
          if (am > 0) q.tint = am < 1 ? { color: tn.color, amount: am } : { color: tn.color };
        }
        const gr = A.grad;
        if (gr && typeof gr === 'object' && isHex(gr.from)) {
          q.grad = { from: gr.from };
          if (isHex(gr.to)) {
            q.grad.to = gr.to;
            const am = numOk(gr.amount) ? Math.max(0, Math.min(1, r2(gr.amount))) : 1;
            const an = numOk(gr.angle) ? Math.round((((+gr.angle % 360) + 360) % 360)) : 0;
            if (an) q.grad.angle = an; if (am < 1) q.grad.amount = am;
          }
        }
        if (Object.keys(q).length) d[p + 'Adj'] = q;
      }
    };
    stripArt('bg', 442);
    stripArt('sf', 442);
    stripArt('mk', 442);    // markings: over the painted surface, under the print
    stripArt('wd', 442);    // the whole dial: replaces everything the dial draws itself
    if (!d.handLume || d.handLume === 'none' || d.handLume === 'auto') delete d.handLume;
    if (!d.handShade || d.handShade === '3d') delete d.handShade;
    if (d.surface !== 'carbon') delete d.weaveAngle; else if (d.weaveAngle != null && +d.weaveAngle === 0) delete d.weaveAngle;
    if (d.surface !== 'carbon' && d.surface !== 'forged') delete d.weaveScale; else if (d.weaveScale != null && +d.weaveScale === 1) delete d.weaveScale;
    // P5d.3i: a moon wheel's cutouts are moon cutouts, however they were added (a wheel switched to
    // the moon after its cutout came with it kept a window's shape, and canon then dropped its Aperture)
    if (d.comps) { const moons = {}; d.comps.forEach((c) => { if (c.type === 'wheel' && c.shows === 'moon') moons[c.id] = 1; });
      d.comps.forEach((c) => { if (c.type === 'cutout' && moons[c.host]) c.shape = 'moon'; else if (c.type === 'cutout' && c.shape === 'moon') delete c.shape; }); }
    (d.comps || []).forEach((c) => {
      if (c.type === 'hand') {
        // a hand stands where it is placed: angle and distance about the centre it is aligned to
        ['rot', 'size', 'on'].forEach((k) => delete c[k]);
        ['angle', 'dist'].forEach((k) => { if (!isFinite(+c[k]) || !+c[k]) delete c[k]; else c[k] = Math.round(+c[k] * 100) / 100; });
        if (!c.host) c.host = 'dial';
        if (c.style === 'auto') delete c.style;
        if (c.finish === 'auto') delete c.finish;
        delete c.len; delete c.wid;   // a hand's length and width are px (length, width)
        if (c.shows !== 'gmt' || !Math.round(+c.offset || 0)) delete c.offset; else c.offset = Math.round(+c.offset);
        // the hand's own direction (unset: the dial's) and zero
        if (c.dir !== 'cw' && c.dir !== 'ccw') delete c.dir;
        if (c.motion && (c.motion.path === 'slide-x' || c.motion.path === 'slide-y')) c.motion = Object.assign({}, c.motion, { path: 'slide', angle: c.motion.path === 'slide-y' ? 90 : 0 });
        ['start', 'span'].forEach((k) => { if (c[k] == null || c[k] === '' || !isFinite(+c[k])) delete c[k]; else c[k] = +c[k]; });
        delete c.marker;   // an indicator is a hand style (owner, 2026-11-06)
        canonScale(c);
        ['length', 'width', 'cap'].forEach((k) => { if (!numOk(c[k]) || +c[k] < 0) delete c[k]; else c[k] = +c[k]; });
        if (c.proportion !== 'small') delete c.proportion;
        // a drawn hand's own colour (a hex, or 'none': hollow, its outline alone) and outline
        // (owner, 2026-11-21: Orb Studio's hands); absent, the finish and no outline as before
        if (!isHex(c.color) && c.color !== 'none') delete c.color;
        if (c.style !== 'gen' || !c.gen || typeof c.gen !== 'object') delete c.gen; else c.gen = canonGen(c.gen);
        // E1 (schema 4): the hand's own shadow -- distance, softness, opacity, colour, and off
        if (c.shadow && typeof c.shadow === 'object') {
          const o = c.shadow, n = {};
          ['dist', 'blur', 'op'].forEach((q) => { if (numOk(o[q])) n[q] = Math.max(0, +o[q]); });
          if (isHex(o.color)) n.color = o.color;
          if (o.off === true) n.off = true;
          c.shadow = n;
        } else delete c.shadow;
        if (c.shade !== 'flat' && c.shade !== '3d') delete c.shade;
        if (c.sec === 'auto' || c.sec === '') delete c.sec;
        if (c.lume === 'auto' || c.lume === '') delete c.lume;
        if (!c.outline || typeof c.outline !== 'object' || !numOk(c.outline.width) || +c.outline.width <= 0) delete c.outline;
        else c.outline = Object.assign({ width: Math.min(HAND_OUTLINE_MAX, Math.round(+c.outline.width * 10) / 10), color: isHex(c.outline.color) ? c.outline.color : '#000000' },
          c.outline.at === 'out' ? { at: 'out' } : {});   // centred is no field (owner, 2026-11-21: as Orb Studio draws its edge)
        // an art-backed hand keeps its reference plus the authored pivot, in source
        // pixels, so a re-render can rebuild the sprite without the file. The pivot is
        // allowed outside the ink (an arbour hidden under a subdial is a real case), so
        // it is kept on its own terms rather than as an all-or-nothing pair -- only
        // (0,0), which no author means and which the centroid fallback serves better,
        // counts as unset. rot0 is the facing correction for art that was not drawn
        // pointing at 12; with no art there is nothing to correct.
        if (blank(c.art)) ['art', 'pivotX', 'pivotY', 'rot0', 'zoom'].forEach((q) => delete c[q]);
        else {
          if (+c.pivotX === 0 && +c.pivotY === 0) { delete c.pivotX; delete c.pivotY; }
          if (blank(c.rot0) || +c.rot0 === 0) delete c.rot0;
          if (blank(c.zoom) || +c.zoom === 1) delete c.zoom;
        }
        return;
      }
      if (c.type === 'wheel') {
        if (!WHEEL_SHOWS[c.shows]) c.shows = 'date';
        if (!WHEEL_DIGITS[c.digit] || c.digit === 'whole' || c.shows === 'moon' || c.shows === 'day') delete c.digit;
        if (c.shows === 'year' && !c.digit) c.digit = 'units';
        if (c.digit === 'hundreds' || c.digit === 'thousands') { if (c.shows !== 'year') delete c.digit; }
        if (c.shows !== 'moon' || !MOON_LOOK[c.mstyle] || c.mstyle === 'classic') delete c.mstyle;
        if (c.shows === 'second') delete c.ease;      // a settle every second: the dial refuses it
        if (c.dir !== 'ccw') delete c.dir;
        if (c.cadence !== 'smooth') delete c.cadence;
        if (!(+c.ease > 0) || c.cadence === 'smooth') delete c.ease;
        if (c.overhang !== 'shown' || !c.host || c.host === 'dial') delete c.overhang;
        if (c.digit !== 'tens' || !c.blank0) delete c.blank0;
        ['wbg', 'wink', 'wfont'].forEach((k) => { if (!c[k] || c[k] === 'auto' || c[k] === 'dial') delete c[k]; });
        if (c.shows === 'moon') ['fpx', 'form', 'face', 'trot', 'fstyle', 'trad', 'inner', 'len'].forEach((k) => delete c[k]);
        else ['msize', 'mpos'].forEach((k) => delete c[k]);
        if (c.msize != null && Math.abs(+c.msize - 0.33) < 1e-9) delete c.msize;
        if (c.mpos != null && Math.abs(+c.mpos - 0.5) < 1e-9) delete c.mpos;
        if (!WHEEL_FORMS[c.form] || c.form === 'disc') delete c.form;
        if (c.form !== 'ring') delete c.inner;
        if (c.form !== 'barrel') delete c.len; else ['trad', 'face', 'read'].forEach((k) => delete c[k]);
        // P5d.3g: one angle to the ring; a turn on a ring-following face folds into it
        if (c.face === 'ring') { c.fang = (+c.fang || 0) + (+c.trot || 0); delete c.trot; }
        if (c.face === 'ring') c.fang = normDeg(c.fang); else delete c.fang;
        if (c.face === 'ring' && !c.fang) delete c.fang;
        if (!WHEEL_FACES[c.face] || c.face === 'up') delete c.face;
        if (!WHEEL_STYLES[c.fstyle] || c.fstyle === 'bold') delete c.fstyle;
        if (!(+c.trot)) delete c.trot;
        if (c.edge == null || Math.abs(+c.edge - 0.15) < 1e-9) delete c.edge;
        if (c.exposed !== true || c.shows === 'moon') delete c.exposed;
        if (!WHEEL_TICKS[c.ticks] || c.ticks === 'none') delete c.ticks;
        if (!WHEEL_RIMS[c.rim] || c.rim === 'none') delete c.rim;
        // the markers' placement: kept only with the marker it places, and only off its default
        const ringF = c.form === 'ring';
        if (!c.ticks || !TICK_POS[c.tpos] || c.tpos === 'outer' || (!ringF && c.tpos !== 'centre')) delete c.tpos;
        if (!c.rim || !RIM_POS[c.rpos] || (ringF ? c.rpos === 'both' : true)) delete c.rpos;
        const numK = (k, on, def) => { if (!on || c[k] == null || !isFinite(+c[k]) || Math.abs(+c[k] - def) < 1e-9) delete c[k]; else c[k] = +c[k]; };
        numK('tlen', c.ticks, 0); numK('tw', c.ticks, 1.6); numK('tm', c.ticks, 1.5);
        numK('rw', c.rim, 1.2); numK('rm', c.rim, 0.2); numK('rgap', c.rim === 'double', 3);
        // P2: the author's dither for a turning wheel's row; auto is no field
        if (c.dither !== 'on' && c.dither !== 'off') delete c.dither;
        if (!WHEEL_FINISHES[c.wfinish] || c.wfinish === 'flat') delete c.wfinish;
        if (!(+c.every > 1)) delete c.every; else c.every = +c.every | 0;
        if (!c.accent || c.accent === 'auto') delete c.accent;
        ['fpx', 'trad', 'inner', 'len', 'read'].forEach((k) => { if (c[k] == null || !isFinite(+c[k])) delete c[k]; });
        return;
      }
      if (c.type === 'index') {
        ['angle', 'dist', 'size', 'rot'].forEach((k) => delete c[k]);
        if (!INDEX_STYLES[c.istyle]) c.istyle = 'laser';
        if (!INDEX_SPANS[c.span] || c.span === 'all') delete c.span;
        if (!c.color || c.color === 'auto') delete c.color;
        const numK = (k, def) => { if (c[k] == null || !isFinite(+c[k]) || (def != null && Math.abs(+c[k] - def) < 1e-9)) delete c[k]; else c[k] = +c[k]; };
        numK('thick', 2); numK('over', 4); numK('iw', null); numK('glow', c.istyle === 'line' || c.istyle === 'frame' ? 0 : 1);
        if (c.istyle !== 'lens' && c.istyle !== 'frame') delete c.iw;
        return;
      }
      if (c.type === 'cutout') {
        ['angle', 'dist', 'size'].forEach((k) => delete c[k]);
        ['dx', 'dy', 'rot'].forEach((k) => { if (!(+c[k])) delete c[k]; });
        if (!CUT_LIES[c.lie] || c.lie === 'auto') delete c.lie;
        // P5d.3h: a moon cutout keeps only its aperture share and its frame; the moon wheel places it
        if (c.shape === 'moon') ['dx', 'dy', 'rot', 'lie', 'at', 'w', 'h', 'join', 'bar', 'span'].forEach((k) => delete c[k]);
        if (c.shape === 'arc') delete c.w;   // an arc's width is its sweep
        delete c.ap;   // P5d.3j: a moon aperture is the disc, always
        if (!c.shape || c.shape === 'window') delete c.shape;
        if (!c.style || c.style === 'frame') delete c.style;
        if (c.shape !== 'arc') delete c.span;
        if (!c.join) { delete c.join; delete c.bar; } else if (c.bar !== false) delete c.bar;
        ['w', 'h'].forEach((k) => { if (!(+c[k] > 0)) delete c[k]; });
        if (!c.frameColor || c.frameColor === 'gilt') delete c.frameColor;
        if (!LENS_MAG[c.lens]) delete c.lens;
        return;
      }
      if (c.type === 'opening' && (!c.shape || c.shape === 'circle')) { c.rot = 0; delete c.shape; }
      if (c.type === 'moon') ['moonColor', 'moonColor2', 'moonBg'].forEach((k) => { if (!c[k] || c[k] === 'auto' || !['graphic', 'neon'].includes(c.style)) delete c[k]; });
      if (c.type === 'subdial') {
        // a face prints nothing of its own (owner, 2026-11-06): the hands aligned to it print their scales
        ['scale', 'tfont', 'torient', 'tdir', 'tweight', 'tsize', 'tstyle', 'tcolor', 'fanStart', 'fanSpan'].forEach((k) => delete c[k]);
        if (c.rim !== 1 && !isHex(c.rim)) delete c.rim;
        if (c.color === 'match') delete c.color;
        delete c.carrier;   // a sub-dial's hands are always pointer rows (D43 P5e)
        delete c.hstyle; delete c.hfinish;   // a face lends its hands its centre and its layer, never a look (owner, 2026-11-05)
        // a face's form and its own geometry; a round face carries none of the slider's
        if (c.form !== 'slider') delete c.form;
        if (c.form !== 'slider') ['slideLen', 'slideAngle', 'slotW', 'slotStyle', 'slotFloor'].forEach((k) => delete c[k]);
        else { if (!c.slotStyle || c.slotStyle === 'bevel') delete c.slotStyle; if (c.slotFloor !== 'movement') delete c.slotFloor; }
        if (c.height != null && +c.height === 1) delete c.height;
        // E2 (schema 4): the face's own drop, kept as the numbers it was given
        ['dropDist', 'dropBlur', 'dropOp'].forEach((q) => { if (!numOk(c[q])) delete c[q]; else c[q] = Math.max(0, +c[q]); });
        if (c.style !== 'carbon') delete c.weaveAngle; if (c.style !== 'carbon' && c.style !== 'forged') delete c.weaveScale;
        if (c.tex != null && (c.style === 'enamel' || !c.style)) delete c.tex;
        if (!(+c.open > 0)) c.open = 0;
      }
      if (c.type === 'flare') { if (c.opacity != null && +c.opacity === 1) delete c.opacity; if (!c.bg || c.bg === 'none') ['bg', 'bgShape', 'bgW', 'bgH', 'bgX', 'bgY', 'fgScale', 'bgR'].forEach((k) => delete c[k]); if (c.icon === 'arctext') ['bgShape', 'bgX', 'bgY', 'fgScale'].forEach((k) => delete c[k]); if (c.bgR != null && !(isFinite(+c.bgR) && +c.bgR >= 0)) delete c.bgR; else if (c.bgR != null) c.bgR = Math.min(40, Math.round(+c.bgR * 10) / 10); if (!['start', 'end'].includes(c.align) || !['text', 'datetext'].includes(c.icon)) delete c.align; if (c.icon !== 'datetext' || c.arc !== true) delete c.arc; if (c.arc) delete c.align; if (c.icon !== 'datetext' || c.timeDigits !== true) delete c.timeDigits; if (c.icon !== 'datetext' || !c.glow || typeof c.glow !== 'object' || !isHex(c.glow.color)) delete c.glow; else c.glow = Object.assign({ color: c.glow.color, blur: Math.round(Math.max(0.5, Math.min(8, +c.glow.blur || 3)) * 10) / 10 }, c.glow.opacity != null && +c.glow.opacity !== 0.8 ? { opacity: Math.round(Math.max(0.05, Math.min(1, +c.glow.opacity)) * 100) / 100 } : {}); if (c.fgScale != null && +c.fgScale === 1) delete c.fgScale; if (!c.color) c.color = 'auto'; if (!['text', 'arctext', 'datetext'].includes(c.icon)) { delete c.font; delete c.weight; delete c.spacing; } if (!['text', 'arctext'].includes(c.icon)) delete c.text; if (c.icon !== 'datetext') { delete c.fmt; delete c.fcase; } else if (c.fcase === 'upper') delete c.fcase; if (c.height != null && +c.height === 0) delete c.height; if (c.icon !== 'image') delete c.img; if (c.icon === 'arctext') c.rot = 0; }
      if (c.type === 'window' && c.shows !== 'custom') { delete c.fmt; delete c.fcase; delete c.fit; }
      if (c.type === 'window' && (c.shows !== 'custom' || c.timeDigits !== true)) delete c.timeDigits;
      if (c.type === 'window' && c.fcase === 'upper') delete c.fcase; if (c.type === 'window') delete c.fit;
      if (c.type === 'window') ['discColor', 'textColor', 'wfont'].forEach((k) => { if (!c[k] || c[k] === 'auto' || c[k] === 'dial') delete c[k]; });
      if (c.type === 'window') ['ww', 'wh'].forEach((k) => { if (c[k] != null && +c[k] === 1) delete c[k]; });
      // rect is the identity for a window, so a design that never asks for a round
      // aperture keeps the Design ID it had before the shape was authorable
      if (c.type === 'window') { if (!c.wshape || c.wshape === 'rect') delete c.wshape; } else delete c.wshape;
      // gilt is the movement's own metal: a design that never picked a frame colour
      // serialises exactly as it did before the choice existed, and a frame colour on
      // a comp that draws no raised frame (another style, a moon, a subdial) is noise
      {
        const framed = (c.type === 'window' && (!c.style || c.style === 'frame')) || (c.type === 'opening' && (c.style === 'frame' || c.style === 'lip'));
        if (!framed || !c.frameColor || c.frameColor === 'gilt' || !FRAME_PALS[c.frameColor]) delete c.frameColor;
      }
    });
    return d;
  }

  /* The colour the OS draws its overlays in over this look (§64.9): the owner's, else the first
   * exposed wheel comp's accent (the engine reads a wheel's accent the same way, and falls back to
   * #ff2d55 at :1498), else the lume colour, else that same engine constant. A rule, not a table:
   * a new preset needs no edit here, and one whose art is not an accent is themed the dial's red. */
  function overlayOf(d) {
    if (d && isHex(d.overlay)) return d.overlay;
    const comps = (d && d.comps) || [];
    for (let i = 0; i < comps.length; i++) {
      const c = comps[i];
      if (c && c.type === 'wheel' && c.exposed === true && c.shows !== 'moon' && isHex(c.accent)) return c.accent;
    }
    if (d && isHex(d.handLume)) return d.handLume;
    // schema 4 (E1): the lume is each hand's own, so the first lumed hand's
    for (let i = 0; i < comps.length; i++) { const c = comps[i]; if (c && c.type === 'hand' && isHex(c.lume)) return c.lume; }
    return '#ff2d55';
  }
  function overlayWord(d) { return (0x01000000 | (parseInt(overlayOf(d).slice(1), 16) & 0xFFFFFF)) >>> 0; }

  /* The bank depth and the teeth-per-loop constant live in dial-renderer.js; the
   * composer's copy and the packer both read them back through here so no
   * second copy of the number exists to drift. */
  window.WatchEngine = { SIZE: S, DIAL_R: DR, PRESETS, SCRATCH, template,
    TEETH_PER_LOOP: window.DialRenderer.TEETH_PER_LOOP,
    bankFrames: (f) => window.DialRenderer.bankFrames(f), gearTempo: (g) => (Math.abs(g - 7.5) < 0.01 ? 8 : Math.round(g)), LENSES, DIAL_COLORS, COLOR_GROUPS, PLATES, BEZEL, canonDesign, overlayOf, overlayWord, faceFit, SCALE_STYLES, SCALE_GAP, TRACK_OF, FIGURES, scaleFamily, scaleRadius, CAL_DIMS, HAND_DIMS, caseMetalOf: (o) => caseMetal(o), TYPEFACES, OPENWORK, SEC_STYLES, NEW_COMP, TRAINS, dt: { compile: dtCompile, run: dtRun, plan: dtPlan, label: dtLabel, labelPlane: dtLabelPlane, glyphFont: dtGlyphFont, fixedMask: dtFixedMask, cellValue: dtCellValue, compose: labelCompose, composeArc: labelComposeArc, widest: dtWidest }, HAND_STYLES, HAND_FINISHES, GEN_WEIGHTS, GEN_HOLLOW_MAX, HAND_OUTLINE_MAX, genParts, COMP_TYPES, COMP_STYLES, FRAME_COLORS, SHOWS, NUMERALS, SURFACES, COLOR_NAMES, SHAPES, SIZE_RANGE, TURN, CASE_STYLES, CASE_METALS, GLASS_STYLES, HAND_SHOWS, MARKERS, WHEEL_SHOWS, WHEEL_DIGITS, WHEEL_SRC, wheelSpec, CUT_LIES, WHEEL_TICKS, TICK_POS, wheelTicks, WHEEL_RIMS, RIM_POS, wheelRims, WHEEL_FINISHES, INDEX_STYLES, INDEX_SPANS, FACE_SNAPS, normDeg, prime, _holePts: holePts, WHEEL_FORMS, WHEEL_FACES, WHEEL_STYLES, LEGIBLE, LEGIBLE_PX, legible, PANEL, MM_PER_PX, pxMm, REAL_CSS, REAL_Z, RULER_MM, realCss, rulerPx, screenInch, handParts, caseLayer, glassLayer, movement, face, compose, composeLayers, topLayer, liveSeq, faceReach, punchHoles, drawCage, handPreview, moonPhase, moonTile, moonShown, cycleDate, previewDate, PREVIEW_MOON, isHex, LUME_INK, fmtDate, features, aimAngle, trainAngle, tune, wb: whiteBalance, wbData, FONT_NAME, FONTS, FLARE_ICONS, IMAGES, GLASS_GEN, glassGen,
    // uploaded art: the registry the composer persists, and the two draw helpers
    // (drawAsset for a placed backdrop, handSpriteAsset for a sprite-backed hand)
    ownFontAdd, ownFontRestore, ownFontsReady, ownFontsOf, ownFontDump, ownFontGet, ownFontClear, isOwnFont, fontSniff, fontNameClean, OWN_FONT_MAX_BYTES, OWN_FONTS_MAX,
    assetFromFile, assetFromUrl, assetGet, assetReady, assetKnown, assetFits, assetBytes, assetDump, assetRestore, assetDrop, assetClear,
    drawAsset, artInDial, finishOver, finishTex, keyMask, KEY_TOL_DEF, seeThrough, adjOf, adjPicture, gradWash, artSnap, SEE_TOL_DEF, SEE_EDGE_DEF, FINISH_BLENDS, handSpriteAsset, artBox, caseOpenR, faceScale, dynScale, artClipR, PANEL_R, CASE_OPEN_MIN, CASE_OPEN_MAX, handHit, handAngle, handXY, handZeroDeg, gmtZone, onArc: dayArc, MOTION_PATHS, CADENCES, DRIVE_DOM, motionOn, driveUnits, motionPose, slideGeom, easeOf, inkCentroidOf, sha256Of, assetBytesOf: bytesOf, ASSETS, INVISIBLE_ALPHA, MAX_ASSET_BYTES, ASSET_TOTAL_BYTES };
})();
