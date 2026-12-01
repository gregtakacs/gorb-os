/* clock-logic.js — the clock editor's logic class (the Watch Composer's; theme-editor-kit-plan
 * §8.12, E7 Stage 2).
 *
 * A factory: ClockLogic(DCLogic) answers `class Component extends DCLogic`, the class the
 * Watch Composer's dc document carried until 2026-11-08. On Orb Manager's page it runs under
 * clock-host.js's stand-in for the dc runtime's DCLogic; the clock's suites hand it their stub.
 * The class keeps the watch (designs, the movement, the stage, the inspector's values); what
 * the host owns for every app (the start, the library, history, the Render step, Send, the
 * live size) is the host's, and clock-host.js sets the class's own copies aside. */
window.ClockLogic = function (DCLogic) {
/* the clock's words (clock-words.en.js, clock-bench-phase1-design §4.2): CW(key, vars) the text,
 * CW.label(key, {vars, tag}) a field's label object; the kit's lookup is ui@1/words.js */
const CW = window.OrbStudio && window.OrbStudio.words ? window.OrbStudio.words('clock')
  : Object.assign((k) => '\u2039' + k + '\u203a', { label: (k) => ({ key: k, text: '\u2039' + k + '\u203a', hint: '', tag: '' }), has: () => false });
// the families (§4.2): every member of these engine tables needs its words, and the walk checks it
if (CW.family && window.WatchEngine) {
  CW.family('comp', window.WatchEngine.COMP_TYPES); CW.family('cadence', window.WatchEngine.CADENCES); CW.family('path', window.WatchEngine.MOTION_PATHS);
}
if (CW.family && window.OrbStack && window.OrbStack.FAMILIES) Object.keys(window.OrbStack.FAMILIES).forEach((f) => CW.family(f, window.OrbStack.FAMILIES[f]));
/* The engines' option tables the editor shows (typefaces, styles, finishes, colours, the cases
 * and glasses, the voices): an option's name is the words entry clock.opt.<table>.<option>, each
 * table declared as a family so the walk finds every member. optName(table, k) is that name for a
 * table the editor knows, else the engine's own (fallback) */
const OPT_TABLES = [['typeface', 'TYPEFACES'], ['sec-style', 'SEC_STYLES'], ['hand-finish', 'HAND_FINISHES'],
  ['wheel-tick', 'WHEEL_TICKS'], ['wheel-style', 'WHEEL_STYLES'], ['wheel-show', 'WHEEL_SHOWS'], ['wheel-rim', 'WHEEL_RIMS'],
  ['wheel-form', 'WHEEL_FORMS'], ['wheel-finish', 'WHEEL_FINISHES'], ['tick-pos', 'TICK_POS'], ['surface', 'SURFACES'],
  ['shape', 'SHAPES'], ['scale-style', 'SCALE_STYLES'], ['rim-pos', 'RIM_POS'], ['plate', 'PLATES'], ['openwork', 'OPENWORK'],
  ['lens', 'LENSES'], ['index-style', 'INDEX_STYLES'], ['index-span', 'INDEX_SPANS'], ['hand-style', 'HAND_STYLES'],
  ['frame-colour', 'FRAME_COLORS'], ['flare-icon', 'FLARE_ICONS'], ['figure', 'FIGURES'], ['cut-lie', 'CUT_LIES'],
  ['colour', 'COLOR_NAMES'], ['case', 'CASE_STYLES'], ['glass', 'GLASS_STYLES'], ['gen-weight', 'GEN_WEIGHTS'], ['hand-show', 'HAND_SHOWS']];
const optSlug = (k) => String(k).replace(/([A-Z])/g, '-$1').toLowerCase().replace(/[^a-z0-9-]/g, '-');
let optFams = null;
const optFamOf = (table) => {
  if (!optFams) {
    optFams = new Map();
    const reg = (fam, t) => {
      if (!t || typeof t !== 'object') return;
      optFams.set(t, fam);
      if (CW.family) CW.family('clock.opt.' + fam, Object.keys(t).reduce((o, k) => { o[optSlug(k)] = 1; return o; }, {}));
    };
    OPT_TABLES.forEach(([fam, name]) => reg(fam, window.WatchEngine && window.WatchEngine[name]));
    reg('voice', window.SoundEngine && window.SoundEngine.VOICES);
  }
  return optFams.get(table) || '';
};
const optName = (table, k, fallback) => {
  // the author's own font (v1.9.5): its menu name is the file's, cleaned by the engine, never a word
  if (window.WatchEngine && window.WatchEngine.isOwnFont && window.WatchEngine.isOwnFont(k) && table && Object.prototype.hasOwnProperty.call(table, k)) return table[k];
  const fam = table ? optFamOf(table) : '';
  if (fam && table && Object.prototype.hasOwnProperty.call(table, k)) return CW('clock.opt.' + fam + '.' + optSlug(k));
  if (fallback != null) return fallback;
  const v = table ? table[k] : undefined;
  return v && typeof v === 'object' ? v.label : v;
};
// a refusal (§4.2): its code and vars render in words, its message stays the English sentence
const clockRefusal = (code, vars, message) => (window.OrbStudio && window.OrbStudio.refusal ? window.OrbStudio.refusal(code, vars, message)
  : Object.assign(new Error(message), { code, vars: vars || {} }));
/* The stock glass photos the clock shipped until schema 6 (stock@1, v1.9.5 to v1.9.8), by the
 * sha-256 of their bytes, and the look drawn in code that took each one's place (owner 2026-11-28:
 * "eliminate all non-generative assets from the app"). The 5 -> 6 step reads this; the photos
 * themselves are gone. */
const GLASS_PHOTO_LOOK = {
  '70420dec7c552cb01d21476e07dcd83324818b80d1338d4b4912a7190c58ded4': 'room',          // glare
  'c71123dbf6771ab7e5699bac7189107f35bd8f3aeb4d8a011b2b600ea1b9e544': 'cracked',       // cracked-1
  'b2efe1283c653b2e4e4b5bd26fa8ea282f4c067319e69aefe84b4bd1a1573e7c': 'cracked-top',   // cracked-2
};
// SHA-256 of bytes, synchronous: a migration step is pure and returns at once, and Web Crypto
// answers only a promise (and nothing at all on file://)
const sha256Hex = (u8) => {
  const K = [0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2];
  const H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
  const n = u8.length, L = ((n + 9 + 63) >> 6) << 6, m = new Uint8Array(L);
  m.set(u8); m[n] = 0x80;
  const dv = new DataView(m.buffer); dv.setUint32(L - 8, Math.floor(n / 0x20000000)); dv.setUint32(L - 4, (n << 3) >>> 0);
  const W = new Uint32Array(64), ro = (x, r) => (x >>> r) | (x << (32 - r));
  for (let o = 0; o < L; o += 64) {
    for (let i = 0; i < 16; i++) W[i] = dv.getUint32(o + i * 4);
    for (let i = 16; i < 64; i++) W[i] = (W[i - 16] + (ro(W[i - 15], 7) ^ ro(W[i - 15], 18) ^ (W[i - 15] >>> 3)) + W[i - 7] + (ro(W[i - 2], 17) ^ ro(W[i - 2], 19) ^ (W[i - 2] >>> 10))) >>> 0;
    let [a, b, c, d, e, f, g, h] = H;
    for (let i = 0; i < 64; i++) {
      const t1 = (h + (ro(e, 6) ^ ro(e, 11) ^ ro(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + W[i]) >>> 0, t2 = ((ro(a, 2) ^ ro(a, 13) ^ ro(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0; H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0; H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0; H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
  }
  return H.map((x) => x.toString(16).padStart(8, '0')).join('');
};
class Component extends DCLogic {
  DEF = { tick: 'sweep', favour: 'sweep', plan: '', shSmooth: 0, balance: '1', plate: 'train', spokes: 'train', etching: 'none', pinion: 'on', center: 'jewel', finish: 'train', glow: 1, temp: 2200, innerAngle: 90, outerLight: 1, outerAngle: 315, outerTemp: 2200, trainAngle: 0, plateAngle: 0, plateScale: 1, hue: 30, hueSat: 0, outerHue: 210, outerSat: 0, wb: 6500, orbD: 128, orbTip: 194, cageD: 107, rearFinish: 'train', shAngle: -1 };
  state = { frame: 0, playing: true, slow: false, seam: CW('clock.rendering'), status: '', seeds: { spokes: 1, pinion: 1, center: 1, finish: 1, etching: 1 }, dial: 'skeleton', designs: {}, sel: null, selKind: null, themeName: '', artSlot: null, pickKey: null, guide: 'auto', hidden: {}, timeMode: 'live', caseStyle: 'polished', caseMetal: 'auto', caseOpen: 221.5, glassStyle: 'domed', train: 'classic', tab: 'start', cfg: {}, addOpen: false, sounds: {}, sndSim: true, sndCut: true, sndMsg: '', render: 'design', wipe: 233, step: 'start', diag: false, more: {} };
  KEYS = Object.keys(this.DEF);
  RND = ['spokes', 'pinion', 'center', 'finish', 'etching'];
  TABS = [['dial', CW('layer.dial')], ['comps', CW('clock.complications')], ['timing', CW('clock.timing')], ['move', CW('layer.geartrain')], ['insides', CW('layer.movement')], ['light', CW('clock.light')], ['case', CW('clock.case')], ['outer', CW('clock.outer-shine')], ['glass', CW('layer.glass')], ['sound', CW('clock.sound')], ['export', CW('clock.export')]];
  LAYERS = [
    ['outer', '6', CW('layer.case'), CW('clock.bezel-vignette-halo')],
    ['glass', '5', CW('layer.glass'), CW('clock.reflections-follow-the-outer-light')],
    ['hands', 'H', CW('clock.hands'), CW('clock.placed-and-sized-by-the-layout')],
    ['subdials', '4', CW('clock.raised-dials'), CW('clock.one-layer-each-in-list-order')],
    ['dial', '3', CW('layer.dial'), CW('clock.cut-through-by-openings')],
    ['complications', 'C', CW('clock.discs'), CW('clock.date-day-month-moon-under-their-host')],
    ['geartrain', '2', CW('layer.geartrain'), CW('clock.every-moving-part-inner-light')],
    ['movement', '1', CW('layer.movement'), CW('clock.static-plate-inner-light')],
  ];
  base = null; gt = []; faces = {}; budgetStats = null; _artKey = null; _ftier = 15; _ftierKey = null; _ftierOcc = null; _rpDiag = null; _occCover = -1; _bk = null; _bp = 0; _Lk = null; _L = null; _mbc = null; _occ = null; _occKey = null; _bi = null; _biKey = null; _hbFps = 0; _poseMs = null; _drawnMs = null; _drawnFrame = -1; _rmTimer = 0; _rmAt = 0; _shLast = 0; _opLast = 0; _liveKey = null; _livePending = null; _liveTimer = 0; _liveBusy = false; _plan4 = null;
  dialEls = {}; styleEls = {}; layerEls = {}; caseEls = {}; glassEls = {}; glassTileEls = {}; gpEls = {}; artEls = {}; cbs = {};
  mainRef = React.createRef();
  paneRef = React.createRef();
  cfg() {
    const c = { ...this.DEF, ...this.state.cfg }, E = window.WatchEngine, T = E && E.TRAINS[this.state.train];
    if (T) { if (c.plate === T.plate) c.plate = 'train'; if (c.spokes === (T.spokes || 'arched')) c.spokes = 'train'; if (c.finish === (T.finish || 'brass')) c.finish = 'train'; }
    return c;
  }
  setCfg(k, v) {
    this.setState((st) => ({ cfg: { ...st.cfg, [k]: v }, ...(this.RND.includes(k) && v === 'random' ? { seeds: { ...st.seeds, [k]: Math.floor(Math.random() * 1e6) } } : {}) }));
  }
  _bG = 0;
  /* The budget is reached through this very getter, and the movement key it
   * builds goes through opts(). If that key ever reads the tempo again the two
   * calls fold into each other and the page dies on "maximum call stack" before
   * anything renders. Fail loudly and name the culprit instead. */
  get F() {
    if (this._bG) throw clockRefusal('clock.rows-budget-read-this-f-the-key-it', {  }, 'rows budget read this.F: the key it builds must not depend on the export frame count -- call opts(id, 1) / mvKey(1), which leave frames out');
    return this.budget().fps;
  }
  /* The bank: how many PNGs one authored loop is chopped into — a loop length
   * in seconds counted out at the delivered tempo (BANKS in dial-renderer.js):
   * two seconds at 4/8 fps, one second at 12/15. The device advances exactly one
   * bank frame per tick, so the glass plays the loop in exactly that many
   * seconds, and the preview — ticking at the same delivered rate, _hbFps —
   * shows frame-for-frame what the device ships. A rim step past half a tooth
   * reads as running backwards; the index tooth and markPeriod own that risk,
   * not the bank depth. COUNT frames with this; PACE them with F. budgetStats.f
   * stays F: the row price is per tick, and the ladder compares per-tick prices. */
  get B() { return window.DialRenderer.bankFrames(this.F); }
  /* Device rows budget (docs/history/rows-capacity-2026-10-10.md, batch-6 numbers
   * under CLOCK_L4_MARK_STATIC_BOXES=0 -- now the shipped marking): the tick
   * that flushes the whole clock must fit 1000/fps minus ~17 ms of idle+TE,
   * and flush grows ~0.2 ms per DMA'd background row. buildMovement() measures
   * the widest per-tick union of rows the bg delta bank pushes -- consecutive
   * BASE frames culled to the texels that can reach the glass (rowPrice()).
   * Caps below are the largest holding band at each target from the decision
   * table; a visible moving second hand owns ~130 rows of its swept box on
   * every tick it moves, so it eats the same budget as that many background rows.
   * rowPrice() is an UPPER bound (it cannot see the bake's --matte fold), so a
   * fully closed dial still prices a ~48-row geartrain sliver it never DMA's.
   * A binary 15-fps cap of 0 would strand such a dial on the 12 tier -- the
   * needle's 15 cap is the measured sweeping-needle frontier instead: the tick
   * held 15.5 fps on a static bg (54.5 ms) and missed at a 96-row band (72.8 ms,
   * 13.1 fps), so ~64 rows is the largest band a needle still sweeps at 15 fps
   * (docs/history/rows-capacity-2026-10-10.md). It clears a closed dial's sliver while an
   * open skeleton (300 rows) and a busy needle band (96) still fall to 4 and 12.
   *
   * Three things keep this from fighting the renderer. (1) A measurement is
   * valid while the MOVEMENT signature is unchanged (budgetStats.mv), not while
   * a full key matches: the rows depend on the dial too (it hides most of the
   * train), and an art key that moved a frame before the new number was priced
   * is exactly the window where the cap snaps back to want and the train
   * re-renders -- the flicker and the walking numbers. A dial edit therefore
   * keeps quoting the last priced rows until remeasureRows lands. (2) The tier
   * ladder only ever compares rows measured at the delivered tempo, and _ftier
   * makes the choice monotone downward for a given art key, so buildMovement
   * settles after at most one or two extra passes. (3) Each pass is capped by
   * _bp in componentDidUpdate. forceWant pins the target tier without the
   * monotone clamp -- the emulator uses it to price a chosen tier directly. */
  budget(forceWant) {
    this._bG = 1;
    let b;
    try { b = this._budget(forceWant); } finally { this._bG = 0; }
    b.dev = this._devPace(b);
    /* §49.15: a priced plan IS the device's rate. estimate4 prices every frame from the bytes
     * the orb gets -- a sweep across the plates included -- and its frontier held 60 s on the
     * glass for every preset, so the crossed-plate model below (fitted to two panel points in
     * October, before ink spans) must not bill the same crossings again. b.fps stays the bank's
     * own tempo (the gears, which the preview steps through); the rate quoted is the hands'. */
    const q = b.plan || b.quote;
    /* v1.9.8 (owner 2026-11-28, the orb's own log): the plan over-promises a sweep across plates.
     * "Modern" baked beat sweep 12/s and the orb logged RUNG 12->8 fps (measured floor 9): the
     * plan's frame price (EST4, fitted on dials whose wedge crossed no plate) does not see the
     * re-composite the commit pays on every beat the wedge overlaps a plate (orb_gfx.c restores
     * the marked rows and re-blits every layer over them; orb_sched.c's floor is that cost
     * measured). Where the wedge crosses a plate that MOVES (covMoving: a running sub-seconds, a
     * turning wheel; a still plate restores from the plate and the plan holds, Calendar's 15/5),
     * the glass holds the lower of the plan's rate and the model priced AT that rate over those
     * plates (Modern's running seconds at 12: under 9.8), and,
     * the orb's scheduler running only its ladder's rungs below its ceiling (orb_sched.c
     * RUNG_LADDER 12, 8, 4, 2, 1), what it says is the rung the orb would step down to (9 -> 8).
     * A dial whose wedge crosses nothing keeps the plan's rate: Speedster (cov 0) flushes
     * 45-53 ms a frame with its 9 moving rows, inside 15 fps's 66.7 ms less the ~17 ms of idle
     * and TE the budget above holds back, so its 15 stands. */
    let qPace = q ? q.fps : 0;
    if (q && b.dev.covMoving > 0) {
      const at = this._devPace(Object.assign({}, b, { fps: q.fps }));
      if (at.paceMoving < q.fps) qPace = [12, 8, 4, 2, 1].find((r) => r <= at.paceMoving) || 1;
    }
    if (q) Object.assign(b.dev, { model: b.dev.pace, pace: qPace, need: q.fps, gears: WatchEngine.gearTempo(q.gears), prepaint: !!q.prepaint, planned: true, steps: qPace < q.fps,
      why: (q.gears ? (q.prepaint ? CW('clock.the-plan-priced-for-this-dial-hands', { fps: q.fps, geartempo: WatchEngine.gearTempo(q.gears) }) : CW('clock.the-plan-priced-for-this-dial-hands-2', { fps: q.fps, geartempo: WatchEngine.gearTempo(q.gears) })) : (q.prepaint ? CW('clock.the-plan-priced-for-this-dial-hands-3', { fps: q.fps }) : CW('clock.the-plan-priced-for-this-dial-hands-4', { fps: q.fps }))) });
    if (q && qPace < q.fps) b.dev.why = CW('clock.plan-steps-down-across-plates', { fps: q.fps, pace: qPace, cov: Math.round(b.dev.covMoving * 100) });
    return b;
  }
  /* The tempo the preview must play at and the tempo the readout quotes: the
   * tier for every carrier the device can drive at tier, the device pace
   * where _devPace sees a sweep the panel cannot sustain. One getter so the
   * timer, the restart check, and any future seat all read the same number. */
  // (the preview's timer and an export's fallback tick rate keep the model's number: only the labels quote the plan)
  /* The pair the preview runs at and the readout quotes (design/preview-rates §2): hands exactly
   * what devFps() says, gears the plan's split rate when one landed, else the same number. One
   * function for the timer, the restart check and the slow chip. The clamp is hostile-safe: a 0,
   * NaN, Infinity or fractional split term lands inside [1, b.fps] instead of poisoning the clock. */
  _ratePair() {
    const b = this.budget(), d = b.dev, lim = (v) => {
      const n = Math.round(+v); return Number.isFinite(n) ? Math.max(1, Math.min(b.fps, n)) : Math.max(1, b.fps); };
    const hands = lim(Math.min(b.fps, d.model != null ? d.model : d.pace));
    return { hands, gears: d.gears != null ? lim(d.gears) : hands };
  }
  devFps() { return this._ratePair().hands; }
  /* The rate the glass will actually hold, as distinct from the tier the bank
   * can pay. The CAPS ladder prices the delta-bank push only: rowPrice()
   * measures the PLATE's own motion with hands hidden (baseImgs), and the
   * needle cap simply books a sweep over plain plate at ~130 swept-box rows
   * per tick. Nothing in the ladder prices a sweep ACROSS opaque plates: on every
   * dial the device can restore (still plate, sprite, delta bank — the unified
   * commit path), the commit restores marked rows from the plate and re-blits every
   * layer over them in z-order (orb_gfx.c), so each tick whose wedge overlaps a subdial
   * re-composites that plate, twice while a cast-shadow twin rides with it.
   * The tax lands whether or not a bank also pushes: the hands are never in
   * the bank, so rows>0 proves nothing about it. Price it by the ARC the wedge
   * sweeps across live plates, not the plate count: the sweep pays only on the
   * fraction of beats whose wedge overlaps a plate, so a small date window costs
   * a fraction of what four sealed subdials cost. Panel-calibrated anchors set
   * the slope: a bare sweep ring holds the full tier (aviator, cov 0.00, 15
   * sustained, 07d3411); the same hand across four gilt-twin subdials clamps to
   * the scheduler floor (perpetual, cov 0.32, 4 at tier 15, 07d3411). The slopes
   * K_TWIN 2.31 / K_PLAIN 1.16 re-fit those two panel points and are restated at
   * the term below so the next author re-fits data, not lore. Snap the raw product
   * to the tier ladder, never under the floor of 4, never above the tier b.fps, and
   * bound a banked carrier to one step below its own bank rate (7649661). A ticked
   * hand holds between beats and pays only on the beat. The centre seconds hand is
   * required: a subdial's own small seconds ticks inside its window row, not across
   * the dial. A caged dial is priced here like any other; the bake's own estimate
   * (GorbBake.estimate3, from the baked bytes) prices its chord-marked carriage. */
  _devPace(b) {
    const out = { pace: b.fps, cross: 0, cov: 0, why: '' };
    if (!b.measured) return out;
    const c = this.cfg(), D = this.design();
    // the sweep this prices is the dial's centre seconds hand (D43 P5c: the first one on the dial)
    const hc = this.centreHand('second', D);
    if (!hc) return out;
    /* A tick repaints the second hand's wedge exactly as a sweep frame does, so it is priced the
     * same way; what it needs is its own rate (12 ticks a second need 12 repaints a second), not
     * the tier's. It had returned before the pricing, so 12/s read green on a dial a 12 fps
     * sweep cannot hold (Modern: 9). */
    const tickN = c.tick && c.tick !== 'sweep' ? Math.max(1, +c.tick | 0) : 0;
    out.need = tickN ? Math.min(b.fps, tickN) : b.fps;
    // the seconds hand's own reach, in px (owner, 2026-11-06: a hand's length is its own)
    // (read off the design, never face(): budget -> face -> opts -> the bank -> budget recurses)
    const tip = +hc.length > 0 ? +hc.length : Math.min(216, 205 * 0.98);
    // A plate's own half-width, and the smaller floor for an aperture: a window shows a
    // few pixels of disc behind the hand, so it must not be prized as a full 36px disc.
    const half = (x) => x.size != null
      ? Math.max(+x.size / 2, x.type === 'window' ? 6 : 18)
      : 28;
    // A comp opened past half (open > 0.5) is a cut into the dial, not an opaque plate,
    // so the wedge costs nothing crossing it.
    const hit = (x) => x.host === 'dial' && (x.type === 'subdial' || x.type === 'moon' || x.type === 'window')
      && !(+x.open > 0.5)
      && (+x.dist || 0) + half(x) > 18 && (+x.dist || 0) - half(x) <= tip;
    const crossed = (D.comps || []).filter(hit);
    /* D43 P5d.3: a wheel that turns as a row re-samples its disc under every tick that
     * crosses its band, and a band round a centre the sweep circles (a date ring under the
     * dial) is crossed on every one. A wheel that snaps is a window's plate and priced as one. */
    const G3 = window.GorbBake, byId3 = {}; (D.comps || []).forEach((x) => { byId3[x.id] = x; });
    // the design's own polar placements, host on host (the layout without building a face)
    const at3 = (x) => { const h = x.host && x.host !== 'dial' && byId3[x.host] ? at3(byId3[x.host]) : [233, 233], a = ((+x.angle || 0) * Math.PI) / 180, d = +x.dist || 0;
      return x.type === 'cutout' || x.type === 'hand' ? h : [h[0] + Math.sin(a) * d, h[1] - Math.cos(a) * d]; };
    (D.comps || []).forEach((x) => {
      if (x.type !== 'wheel' || !G3 || !G3.wheelTurns3) return;
      const p = at3(x), r = Math.max(14, +x.size || 40);
      if (!G3.wheelTurns3(x)) {
        // a snapping wheel ships a window's plates at each cutout, and is priced as that window was
        // the author's figure size (never below the legible floor) at the author's radius, or the layout's default reach
        const LP = window.WatchEngine.LEGIBLE_PX, fs = Math.max(LP, +x.fpx || LP), lr = x.trad != null ? +x.trad : r - fs * 0.85;
        (D.comps || []).filter((k) => k.type === 'cutout' && k.host === x.id).forEach((k) => {
          const a = ((+k.at || 0) * Math.PI) / 180, cx = p[0] + Math.sin(a) * lr - 233, cy = p[1] - Math.cos(a) * lr - 233, dk = Math.hypot(cx, cy);
          if (dk + 6 > 18 && dk - 6 <= tip) crossed.push({ angle: (Math.atan2(cx, -cy) * 180) / Math.PI, dist: dk, size: 1, type: 'window' });
        });
        return;
      }
      // one that turns re-samples its disc under every tick that crosses it, and a disc round a
      // centre the sweep circles (a date ring under the dial) is crossed on every one
      const dc = Math.hypot(p[0] - 233, p[1] - 233);
      if (dc - r > tip || dc + r < 18) return;
      crossed.push(dc <= r ? { full: true, moving: true } : { angle: (Math.atan2(p[0] - 233, 233 - p[1]) * 180) / Math.PI, dist: dc, size: r * 2, moving: true });
    });
    const n = crossed.length;
    if (!n) { out.why = CW('clock.still-dial-sweeps-clear-of-every'); return out; }
    out.cross = n;
    /* One [angle-w, angle+w] interval per crossed plate, merged on the circle so two
     * plates sharing a bearing cost the sweep once, then /360 for the fraction of beats
     * on which a tick actually re-blits a plate (the duty cycle). The comp's own angle is
     * its bearing; asin only sets the interval WIDTH from the plate's half at its radius. */
    const covOf = (list) => {
      const iv = [];
      for (const x of list) {
        if (x.full) { iv.push([0, 360]); continue; }
        const w = (Math.asin(Math.min(1, half(x) / Math.max(1, +x.dist || 1))) * 180) / Math.PI;
        const a = +x.angle || 0, lo = (((a - w) % 360) + 360) % 360, hi = lo + 2 * w;
        if (hi <= 360) iv.push([lo, hi]); else iv.push([lo, 360], [0, hi - 360]);
      }
      iv.sort((p, q) => p[0] - q[0]);
      let deg = 0, cur = null;
      for (const [s0, e0] of iv) {
        if (cur && s0 <= cur[1]) { if (e0 > cur[1]) cur[1] = e0; }
        else { if (cur) deg += cur[1] - cur[0]; cur = [s0, e0]; }
      }
      if (cur) deg += cur[1] - cur[0];
      return Math.min(1, deg / 360);
    };
    const cov = out.cov = covOf(crossed);
    /* v1.9.8: the crossed plates that move under the sweep -- a sub-dial running its own seconds,
     * a wheel that turns as a row: the orb cannot restore those rows from the still plate, so the
     * wedge re-composites them on every beat it overlaps, whatever the plan priced (Modern's running
     * seconds: 12 asked, 8 held). A still plate (Calendar's) restores from the plate and holds the
     * plan (15/5 held on the glass). budget() reads this beside a priced plan. */
    const runs = (x) => x.moving || (x.type === 'subdial' && (D.comps || []).some((k) => k.host === x.id && k.type === 'hand' && k.shows === 'second'));
    out.covMoving = covOf(crossed.filter(runs));
    /* D43 P4b: a sub-dial face lifted among the hands is a still row ABOVE the sweep, so
     * on every beat the wedge crosses it the device paints the face again on top — one
     * more plate-sized blit on exactly those beats. Priced as one plain crossed-plate
     * bill (K_PLAIN) on the lifted faces' own coverage. ESTIMATED, not fitted to a panel
     * measurement yet: the bake's own estimate for perpetual with its moon face lifted
     * put the flush at ~122 ms against ~94 ms. */
    // read off design.order, never this.face(): the face's key reads the export frame
    // count, which reads this budget — the recursion the get F() guard names
    const liftedIds = {}; (D.order || []).forEach((e) => { if (String(e).indexOf('comp:') === 0) liftedIds[String(e).slice(5)] = 1; });
    /* its drop shadow (plate relief) is part of that still row, so the face repaints with its halo:
     * priced as the face grown by the reach of the drop it actually casts (ESTIMATED: the drop's
     * offset and blur at its scale, not a panel measurement). E2: each face's own drop, so a face
     * whose drop is off, or that sits flush, prices none. */
    const covLift = out.covLift = covOf(crossed.filter((x) => liftedIds[x.id]).map((x) => { const h = this.dropHalo(x); return h && x.size != null ? { ...x, size: +x.size + 2 * h } : x; }));
    out.liftCov = {}; crossed.forEach((x) => { if (liftedIds[x.id]) out.liftCov[x.id] = covOf([x]); });
    /* Only the MOVING gate doubles the re-blit bill: each twin is a second plate under
     * the wedge. Plate relief is art already in the statics, so shOp changes the look and
     * not the pace. Both slopes below re-fit the two panel anchors measured in 07d3411
     * (aviator's bare ring, cov 0, holds the tier; perpetual, cov 0.32 across four
     * gilt-twin subdials, clamps to the scheduler floor 4): K_TWIN when the twins ride
     * with the sweep, K_PLAIN (half the crossed-plate bill) when they do not. The gate is
     * the MOVING TWIN, not the plate's own animation: a 2026-10-24 live pair (modern
     * banked-seconds cov 0.10 measured 10 vs neon static-moon cov 0.11 measured 12, both
     * shOn) shows a static crossed plate under a moving twin still pays the doubled bill —
     * perpetual's static calendar subdials clamp to 4 for the same reason — so K was NOT
     * narrowed to moving plates. Charge K_TWIN whenever shOn, K_PLAIN only when it is off. */
    // E1: the twin priced is the swept hand's OWN shadow (each hand casts its own)
    const shOn = this.handCasts(hc);
    const K_TWIN = 2.31, K_PLAIN = 1.16;
    /* The crossed-plate re-blit is a full per-tick cost, not a marginal add-on to a bank
     * push. A banked subdial the seconds wedge crosses re-composites its whole plate on
     * every crossing tick, whether or not it also animates, so the tax runs to the
     * scheduler floor 4 for a banked dial exactly as for an open one: the shipped
     * perpetual's four gilt subdials sustain 4 at tier 15 (07d3411) — three steps below
     * its bank, not one. rowPrice measures the plate's own motion with the hands hidden,
     * so measured rows prove nothing about the seconds wedge (7649661). A prior
     * one-step bank grace read that banked perpetual as 12; it is removed. */
    /* The device pace is a measured millisecond rate, not a rung. The firmware advances
     * the bank on its own flush clock (orb_net.c / orb_theme.c), decoupled from the frame
     * count, so a sweep can sustain an off-rung integer and the estimate should say so:
     * round raw to the nearest whole fps, clamped to the scheduler floor 4 and the tier
     * ceiling, instead of snapping it DOWN the [15,12,8,4] ladder. The old snap pulled a
     * raw of 11 down to 8 and under-sold the glass. The two live 2026-10-24 anchors this
     * replaces: modern (banked running-seconds subdial + window, cov 0.10) measured a
     * median 10 and neon (static moon, cov 0.11) a median 12 — near-identical coverage,
     * both under moving shadows. Floor-snapping called both 8; rounded both land 11. */
    const est = (raw) => Math.max(4, Math.min(b.fps, Math.round(raw)));
    const K_LIFT = 1.16;
    out.pace = est(b.fps * (1 - (shOn ? K_TWIN : K_PLAIN) * cov - K_LIFT * covLift));
    out.paceMoving = est(b.fps * (1 - (shOn ? K_TWIN : K_PLAIN) * out.covMoving));
    const plain = est(b.fps * (1 - K_PLAIN * cov - K_LIFT * covLift));
    if (out.pace < out.need) out.why = (tickN ? (n > 1 ? (covLift > 0 ? CW('clock.tickn-ticks-a-second-cross-n-plates', { tickn: tickN, n: n, cov: Math.round(cov * 100), pace: out.pace, covlift: Math.round(covLift * 100) }) : CW('clock.tickn-ticks-a-second-cross-n-plates-2', { tickn: tickN, n: n, cov: Math.round(cov * 100), pace: out.pace })) : (covLift > 0 ? CW('clock.tickn-ticks-a-second-cross-n-plate', { tickn: tickN, n: n, cov: Math.round(cov * 100), pace: out.pace, covlift: Math.round(covLift * 100) }) : CW('clock.tickn-ticks-a-second-cross-n-plate-2', { tickn: tickN, n: n, cov: Math.round(cov * 100), pace: out.pace }))) : (n > 1 ? (covLift > 0 ? CW('clock.sweep-crosses-n-plates-on-cov-of', { n: n, cov: Math.round(cov * 100), pace: out.pace, covlift: Math.round(covLift * 100) }) : CW('clock.sweep-crosses-n-plates-on-cov-of-2', { n: n, cov: Math.round(cov * 100), pace: out.pace })) : (covLift > 0 ? CW('clock.sweep-crosses-n-plate-on-cov-of', { n: n, cov: Math.round(cov * 100), pace: out.pace, covlift: Math.round(covLift * 100) }) : CW('clock.sweep-crosses-n-plate-on-cov-of-2', { n: n, cov: Math.round(cov * 100), pace: out.pace })))) + (shOn && plain > out.pace ? ' ' + CW('clock.cast-shadows-off-predicts-plain-fps', { plain: plain }) : '');
    return out;
  }
  /* E1 (owner, 2026-11-26): a hand casts its OWN shadow twin -- the moving shadow, the one that
   * costs pace: the bake's alpha gate skips a hand whose shadow is off (or at no opacity), so it
   * ships no twin row and the device re-blits no second plate under it. A hand that names no
   * shadow casts the default one. */
  handCasts(hc) {
    const o = hc && hc.shadow;
    if (!o || typeof o !== 'object') return true;
    return o.off !== true && (o.op == null ? 1 : +o.op) > 0.01;
  }
  /* E2: the reach of the drop a sub-dial face actually casts, px (0 = none): flush or with its drop
   * off it casts nothing; raised or sunk, its own distance and softness (a face naming none casts
   * the default, stretched by a schema-3 `drop` held in memory). The pace model's halo. */
  dropHalo(x) {
    const ht = !x || x.height == null ? 1 : +x.height;
    if (!x || x.type !== 'subdial' || !ht) return 0;
    const own = x.dropDist != null || x.dropBlur != null || x.dropOp != null;
    if (!((own && x.dropOp != null ? +x.dropOp : 1) > 0.01)) return 0;
    const dist = own ? (x.dropDist == null ? 1 : +x.dropDist) : 1 + (ht > 0 ? Math.max(-1, Math.min(3, +x.drop || 0)) : 0);
    return 14 * dist + 10 * (own && x.dropBlur != null ? +x.dropBlur : 1);
  }
  _budget(forceWant) {
    const T = window.WatchEngine && WatchEngine.TRAINS[this.state.train];
    const car = !!(T && (T.cage || T.orbital));
    const c = this.cfg(), D = this.design();
    const needle = (D.comps || []).some((x) => x.type === 'hand' && x.shows === 'second');
    /* The gear tempo the seconds hand asks (owner, 2026-11-05): a sweep keeps the gears at
     * 4 so the sweep gets the frame budget (4 lands on a 12 or 20 fps grid); 8 ticks a second
     * asks 8 (7.5 on the glass); 1, 2, 4 or 12 a second ask 12, which every one of those beats
     * divides. The ladder below still falls to what the measured rows allow. */
    const want = forceWant || (c.tick === 'sweep' ? 4 : +c.tick === 8 ? 8 : 12);
    /* CAPS are rows-per-TICK, measured on the panel with a 1:1 bank (one frame
   * per tick), which is the largest step any tier can be asked to make. The
   * bank is now deeper than the tempo below 15 fps, so each tick turns a
   * SMALLER fraction of a tooth and changes fewer rows than the figure the cap
   * was struck against. A cap measured at the bigger step therefore still
   * bounds the smaller one; deepening a bank can only buy rows back, never
   * spend rows the cap does not already allow. CAPS price the bank push ONLY:
   * a sealed carrier that sweeps pays a live re-composite this ladder cannot
   * see, and _devPace quotes that separately. */
  const CAPS = needle ? { 15: 64, 12: 96, 8: 240 } : { 15: 96, 12: 160, 8: 304 };
  /* The carriage bank is a fixed frame count on the device (bake_clock.py holds
   * CLK_TOURB_MAX=16) and the plate keyframe bank caps at CLK_BG_MAX=16
   * (orb_clock3.c refuses more), so no tier may ship a bank deeper than 16
   * frames. BANKS (dial-renderer.js) authors every tier at or under that cap
   * today: one second of motion at 12/15, two at 4/8 -- so the 12 fps tier
   * holds a 12-frame bank and SHIPS at 12 whenever the rows earn it. The skip
   * below stays as the guard that forbids a future tier from re-opening the
   * 23 Oct hole, where the 12 tier priced a 24-frame bank the slot cannot hold,
   * splitPolicy3 thinned it by stride 2, and the readout promised 12 while the
   * glass played 6. The carriage's ROWS stay priced by baseImgs()/rowPrice()
   * like every other mover: an exposed carriage still costs rows (and falls to
   * 4 fps) while one sealed behind an opaque dial costs none and earns the full
   * 15 fps a closed dial gets. */
  const MAXBANK = car ? 16 : 20;   // CLK_TOURB_MAX for a carriage, CLK_BG_MAX (20, §49.15) for a plate bank
    const mvk = this.mvKey(1), ak = this.artKey(mvk);
    const s = this.budgetStats && this.budgetStats.mv === mvk ? this.budgetStats : null;
    /* §49.15: once this art has been baked, its bytes priced every plan on the 60 Hz grid
     * (GorbBake.estimate4: fps x cutout area against the frame time, the slot and the bank
     * cap), and the plan the Favour picks names the gear tempo. That price is of the shipped
     * bytes, so it outranks the row caps below; the rows still answer before the first bake. */
    const P4 = this._plan4, pk = P4 && P4.ak === ak && P4.tick === c.tick && P4.shs === (+c.shSmooth === 1 ? 1 : 0) && window.GorbBake && GorbBake.pickPlan4
      ? this.planOf4(P4, c) : null;
    if (pk && pk.gears && !forceWant) {
      const fps = WatchEngine.gearTempo(pk.gears);
      this._hbFps = fps;
      return { fps, want: fps, car, needle, rows: s ? s.rows : 0, cap: CAPS[want], measured: !!s, measuredAt: s ? s.f : 0, why: '', plan: pk, plans: P4.est.plans };
    }
    /* Three cases. (1) Nothing measured for this movement: quote the wanted rate
     * so the build renders and measures something -- the _bp seatbelt bounds it.
     * (2) Measured, and it is THIS art that was priced: compute the tier.
     * (3) Measured for this movement but priced through the dial before the last
     * edit -- the rows in hand describe a dial the user no longer has. Quote the
     * rate already delivered and let remeasureRows, in this very commit, bring
     * the honest number. Pricing case 3 is the bug: the stale rows run through
     * the monotone _ftier clamp keyed on the NEW art key, so closing an openwork
     * dial hands the clamp the open dial's cap (420 rows -> 4 fps) as the new
     * key's ceiling and it never claws back up. The readout and the frames
     * on screen would then belong to different tempos. */
    // a sweep's rate is its plan's; until the live price lands, the rate below is a placeholder
    // A dial with no movement on show prices a plan with no gears: that is a price landed too,
    // so it is no longer "Pricing..." (Orbit, Aviator and the rest sat on it for good). The
    // labels quote it (b.quote), but no plan rides the budget: the bake reads b.plan for its tick rate
    const held = pk && !forceWant ? { priced: true, quote: pk } : null;
    const pricing = !held && !forceWant && c.tick === 'sweep' && !!(window.GorbBake && GorbBake.pickPlan4) && this._liveNone !== ak + '|' + c.tick;
    if (s && s.ak !== ak) return { fps: this._hbFps || want, want, car, needle, rows: s.rows, cap: CAPS[want], measured: false, measuredAt: s.f, why: '', pricing, ...held };
    if (!s) return { fps: want, want, car, needle, rows: 0, cap: CAPS[want], measured: false, measuredAt: 0, why: '', pricing, ...held };
    const r = s.rows;
    let fps = 4;
    for (const t of [15, 12, 8]) { if (t > want) continue; if ((car || r > 0) && WatchEngine.bankFrames(t) > MAXBANK) continue; if (r <= CAPS[t]) { fps = t; break; } }
    if (!forceWant) {
      const fk = ak + '|' + want;
      if (this._ftierKey !== fk) { this._ftierKey = fk; this._ftier = 15; this._ftierOcc = null; }
      /* The pin stops the tiers flicking between two prices of ONE measurement, so
       * it may only hold against the measurement that set it -- identified by the
       * occluder mask the number was taken against, which is the one input that can
       * silently land late (dial canvas still building, an upload arriving). Without
       * the release a single bad first price pins a 0-row closed dial at 8 fps for
       * the whole session, because min(15, 8) is 8 forever. Rows cannot be the
       * trigger: a lower count is often just fewer frames to differ over, and a
       * lower tempo is no new information about the art at all. */
      if (this._ftierOcc != null && s.occ !== this._ftierOcc) this._ftier = 15;
      fps = Math.min(fps, this._ftier); this._ftier = fps;
      this._ftierOcc = s.occ;                                   // the mask this measurement used
      this._hbFps = fps;                                         // the rate the frames on screen were rendered at
    }
    return { fps, want, car, needle, rows: r, cap: CAPS[want], measured: true, measuredAt: s.f, why: '', pricing, ...held };
  }
  /* A template, as schema 4 reads it (E1/E2): its design through the one 3 → 4 step, so every
   * hand carries its own look and shadow and every sub-dial its own drop, exactly as the template
   * drew with its hand set. Memoised per template: the tables never change while the page lives. */
  preset(id) {
    id = id || this.state.dial;
    const T = window.WatchEngine.template(id);
    if (!T) return T;
    const m = this._pre || (this._pre = {});
    if (!m[id] || m[id].src !== T) {
      const doc = Component.migrateHandsOwn({ dial: id, design: T.design, cfg: {}, hands: T.hands, handFinish: T.handFinish });
      m[id] = { src: T, val: Object.assign({}, T, { design: doc.design }) };
    }
    return m[id].val;
  }
  design(id) { id = id || this.state.dial; return WatchEngine.canonDesign(JSON.parse(JSON.stringify(this.state.designs[id] || this.preset(id).design))); }
  train(id) { WatchEngine.tune(this.cfg()); return WatchEngine.trainAngle(this.design(id), this.cfg().trainAngle, this.state.train); }
  /* noframes MUST be resolved here rather than by deleting o.frames afterwards:
   * `frames: this.B` is the getter for the budget (through this.F), and budget()
   * calls mvKey(1). Building the full opts() and then dropping the field
   * evaluates that getter, so budget -> mvKey -> opts -> F -> budget recursed
   * until the stack died. The ternary below is what breaks the cycle -- with
   * noframes set, neither this.B nor this.F is ever read. Every other consumer
   * still sees the real tempo and the real bank. */
  opts(id, noframes) {
    const c = this.cfg(), s = this.state, dsg = s.designs[id || s.dial] || {};
    // the backdrop travels with the dial, but it is drawn at the plate slot, so it has to
    // reach movement() through the movement options -- and mvKey() must see it, because
    // swapping the art swaps the base frames the whole budget is priced against
    const bg = {}; ['bgArt', 'bgFit', 'bgZoom', 'bgX', 'bgY', 'bgSize', 'bgOpacity', 'bgRot', 'bgAdj', 'bgFinishBlend', 'bgFinishColor', 'bgFinishKey', 'bgFinishKeyTol'].forEach((k) => { if (dsg[k] != null && dsg[k] !== '') bg[k] = dsg[k]; });
    // the finish blended onto the plate-slot art is the DIAL's, so the surface that owns
    // the texture has to travel with it: changing Surface re-bakes these base frames
    if (bg.bgFinishBlend && bg.bgFinishBlend !== 'off') { bg.bgSurface = dsg.surface || 'enamel'; if (dsg.texture != null) bg.bgTexture = dsg.texture; if (dsg.weaveAngle != null) bg.bgWeaveAngle = dsg.weaveAngle; if (dsg.weaveScale != null) bg.bgWeaveScale = dsg.weaveScale; }
    return Object.assign({ finish: c.finish, plate: c.plate, tick: c.tick, glow: +c.glow, beats: +c.balance, spokes: c.spokes, etching: c.etching, pinion: c.pinion, center: c.center, temp: +c.temp, innerAngle: +c.innerAngle, outerLight: +c.outerLight, outerAngle: +c.outerAngle, outerTemp: +c.outerTemp, hue: +c.hue, hueSat: +c.hueSat, outerHue: +c.outerHue, outerSat: +c.outerSat, plateAngle: +c.plateAngle, plateScale: +c.plateScale, orbD: +c.orbD, orbTip: +c.orbTip, cageD: +c.cageD, rearFinish: c.rearFinish, shAngle: +c.shAngle, trainAngle: this.ready ? this.train(id).deg : 0, caseStyle: s.caseStyle, caseMetal: s.caseMetal, caseOpen: +s.caseOpen, glassStyle: s.glassStyle, train: s.train, seeds: s.seeds, frames: noframes ? 0 : this.B, tempo: noframes ? 0 : this.F }, bg);
  }
  mvKey(noframes) { const o = this.opts(null, noframes); ['tick', 'outerLight', 'outerAngle', 'outerTemp', 'outerHue', 'outerSat', 'shAngle', 'caseStyle', 'caseMetal', 'caseOpen', 'glassStyle'].forEach((k) => delete o[k]); // under "no case" the plate-slot backdrop is built by the FACE, not baked into these frames -- the opening must be able to move without resampling it -- so the bank depends on which side of that option it was priced for
    o.noCase = this.state.caseStyle === 'none' ? 1 : 0; if (noframes) delete o.frames; return JSON.stringify(o); }
  artKey(mvk) { return (mvk || this.mvKey(1)) + '|' + this.state.dial + '|' + JSON.stringify(this.design()); }   // priced-art signature: the movement art, the tempo-independent part, plus the dial that hides it
  // the engine's fallback for a hand that names no style or finish (none does after schema 4): the template's
  handDef(id) { const p = this.preset(id) || {}; return { style: p.hands, finish: p.handFinish }; }
  faceKey(id) { return JSON.stringify([this.opts(id), id, this.handDef(id), this.design(id)]); }
  face(id) {
    if (!this.ready) return null;
    id = id || this.state.dial;
    const k = this.faceKey(id);
    if (!this.faces[k]) {
      const keys = Object.keys(this.faces); if (keys.length > 12) delete this.faces[keys[0]];
      const hd = this.handDef(id);
      this.faces[k] = WatchEngine.face({ ...this.opts(id), design: this.design(id), hands: hd.style, handFinish: hd.finish });
    }
    return this.faces[k];
  }
  /* The stage's eye, made real (D43 P5d.3d). A part switched off one by one is drawn as if it
   * were not there, which for what is painted into a face at build time means a face built
   * without it: a hidden flare leaves its face printed without it; a hidden cutout or opening closes, its
   * hole never punched; a hidden hand takes its arbour cap with it (the crown cap is painted
   * into the crystal for the hand on top, so the next hand down wears it); a hidden wheel's
   * cutouts stay open onto what lies under them, with no shadow falling into the empty hole.
   * The stage alone draws this face: the Layers list, the bake and every export read face(). */
  viewDesign(id) {
    const d = this.design(id), ids = (this.state.hidden && this.state.hidden.ids) || {};
    if (!d || !Object.keys(ids).length) return d;
    const gone = (c) => ids[c.id] && (c.type === 'flare' || c.type === 'cutout' || c.type === 'opening' || c.type === 'hand');
    const bare = {}; (d.comps || []).forEach((c) => { if (ids[c.id] && c.type === 'wheel') bare[c.id] = 1; });
    if (!(d.comps || []).some((c) => gone(c) || bare[c.id])) return d;
    return { ...d, comps: (d.comps || []).filter((c) => !gone(c)).map((c) => (c.type === 'cutout' && bare[c.host] ? { ...c, viewBare: true } : c)) };
  }
  viewFace(id) {
    if (!this.ready) return null;
    id = id || this.state.dial;
    const vd = this.viewDesign(id);
    if (vd === this.design(id)) return this.face(id);
    const k = 'view|' + JSON.stringify([this.opts(id), id, this.handDef(id), vd]);
    if (!this.faces[k]) {
      const keys = Object.keys(this.faces); if (keys.length > 12) delete this.faces[keys[0]];
      const hd = this.handDef(id);
      this.faces[k] = WatchEngine.face({ ...this.opts(id), design: vd, hands: hd.style, handFinish: hd.finish });
    }
    return this.faces[k];
  }
  // the preview's time (theme@1/preview): live, the 10:09 pose, or the clock's own date cycle
  now() { return window.OrbTheme.previewTime(this.state.timeMode, { cycle: (d) => WatchEngine.cycleDate(d, Math.floor(performance.now() / 450)) }); }
  /* E6 (owner ruling 2026-11-26): Pause pauses the whole watch, not only the gears. The stage
   * (and what a click on it picks) reads the time the watch showed when it was paused, so the
   * hands, the cage and the dates hold with the bank frame; Play goes back to live time. A bake
   * never reads this: it bakes the watch, not the preview's moment (now()). */
  stageNow() {
    const mode = this.state.timeMode;
    if (this.state.playing) { this._pausedAt = null; return this.now(); }
    if (!this._pausedAt || this._pausedAt.mode !== mode) this._pausedAt = { mode, t: this.now().getTime() };
    return new Date(this._pausedAt.t);
  }
  /* design/preview-rates §3: preview motion is quantized to the rate the readout quotes, so N fps
   * reads as N discrete steps a second and not a glide to them. The bake and export keep calling
   * compose with their own dates; only the stage reads this pose. */
  quantize(d) { const h = this._ratePair().hands; return Math.floor(d.getTime() * h / 1000) * 1000 / h; }
  poseNow() { return new Date(this._poseMs != null ? this._poseMs : this._poseMs = this.quantize(this.stageNow())); }
  scr() { if (!this._scr) { this._scr = document.createElement('canvas'); this._scr.width = this._scr.height = 466; } return this._scr; }
  cb(group, id, draw) {
    const k = group + ':' + id;
    if (!this.cbs[k]) this.cbs[k] = (el) => { this[group][id] = el; if (el) draw(id); };
    return this.cbs[k];
  }
  upd(fn) { this.setState((st) => { const id = st.dial, d = JSON.parse(JSON.stringify(st.designs[id] || this.preset(id).design)); fn(d, st); return { designs: { ...st.designs, [id]: WatchEngine.canonDesign(d) } }; }); }
  setComp(cid, patch) {
    this.upd((d) => {
      const c = d.comps.find((q) => q.id === cid); if (!c) return;
      // a null clears the field (a name back to its default, a hand back onto its centre)
      Object.keys(patch).forEach((k) => { if (patch[k] === null) delete c[k]; else c[k] = patch[k]; });
    });
  }
  /* P1-7 (§3.3): what one part kind starts as, given only the face it stands on and the design it
   * is added to. `addComp` puts these on a new part; `resetPart` puts a part the design's template
   * does not have back to them — which is why they are a value of their own rather than lines
   * inside addComp. Pure: it reads the design and answers fields; it changes nothing, names nothing
   * and gives out no id. `angle`, `dist` and `at` are where a part stands rather than what it is,
   * so they stay out: addComp works out the landing and a reset keeps the part's own place. */
  compDefault(type, host, design) {
    const E = WatchEngine, comps = (design && design.comps) || [];
    const h0 = comps.find((c) => c.id === host), face = h0 && h0.type === 'subdial' ? h0 : null;
    const W0 = E.NEW_COMP[type] || {}, out = {};
    Object.keys(W0).forEach((k) => { if (k !== 'angle' && k !== 'dist' && k !== 'at') out[k] = JSON.parse(JSON.stringify(W0[k])); });
    if (type === 'hand') {
      // on the dial, the first of hour, minute and seconds that face lacks; on a sub-dial, seconds
      const onFace = comps.filter((c) => c.type === 'hand' && c.host === (host || 'dial')).map((c) => c.shows);
      out.shows = face ? 'second' : (['hour', 'minute', 'second'].find((k) => onFace.indexOf(k) < 0) || 'hour');
      if (face) {
        // a hand added on a face starts fitted to it (its arc, its track, its zero): a copy the
        // hand then owns, so moving it off later changes nothing on the face
        const f = E.faceFit({ type: 'hand', host: face.id, shows: 'second' }, face);
        Object.keys(f).forEach((k) => { if (f[k] != null && k !== 'markR') out[k] = f[k]; });
        // the face prints no scale (owner, 2026-11-06): the new hand prints one, just past its
        // tip, and on a slider rides the slot as a dot with its track printed beside it
        out.scale = { style: 'classic' };
        if (face.form === 'slider') Object.assign(out, { style: 'dot', length: 0, width: f.markR || 4.5 }, { scale: { style: 'classic', gap: Math.max(10, +face.size || 50) } });
      }
    } else if (face) {
      // on a sub-dial a part is sized to that face: a wheel is a radius in px, so it fills the
      // face with its ring in the dial-sized default's proportions
      const wr = Math.max(14, Math.round((+face.size || 50) * 0.94));
      out.size = type === 'moon' || type === 'opening' ? Math.round(face.size * 0.5) : type === 'flare' ? Math.round(face.size * 0.22)
        : type === 'wheel' ? wr : 1;
      if (type === 'wheel' && W0.inner) out.inner = Math.round((wr * W0.inner) / (W0.size || 192));
    }
    return out;
  }
  /* D43 P5c: every part, a hand included, comes in through here. A part lands on the
   * selected sub-dial when one is selected (a hand on a selected hand's sub-dial too),
   * else on the dial. A new sub-dial brings a seconds hand that prints its scale, and a new
   * hand on the dial shows the first of hour, minute and seconds the dial lacks. */
  addComp(type) {
    const E = WatchEngine, d0 = this.design(), st = this.state;
    // the new part is decided from the design as it stands, so the selection can follow it
    // in the same pass rather than on a timer
    const n = 1 + Math.max(0, ...d0.comps.map((c) => +String(c.id).replace(/\D/g, '') || 0));
    const sel0 = d0.comps.find((c) => c.id === st.sel), sel = sel0 && sel0.type === 'hand' && sel0.host !== 'dial' ? d0.comps.find((c) => c.id === sel0.host) : sel0;
    const host = sel && sel.type === 'subdial' && type !== 'subdial' ? sel.id : 'dial';
    const add = [];
    if (type === 'cutout') {
      // a cutout belongs to a wheel: the selected one, or the wheel of the selected cutout
      const w = sel0 && sel0.type === 'wheel' ? sel0 : sel0 && sel0.type === 'cutout' ? d0.comps.find((c) => c.id === sel0.host) : null;
      if (!w) { this.setState({ status: CW('clock.a-cutout-is-read-off-a-wheel-select') }); return; }
      // the first stands where the wheel reads; another goes a quarter round from the ones there
      const used = d0.comps.filter((c) => c.type === 'cutout' && c.host === w.id).map((c) => (c.at != null ? +c.at : w.read != null ? +w.read : 90));
      const r0 = w.read != null ? +w.read : 90;
      add.push({ id: 'c' + n, type: 'cutout', host: w.id, at: [r0, r0 + 90, r0 + 180, r0 + 270].map((a) => a % 360).find((a) => used.indexOf(a) < 0) ?? (r0 + 45) % 360 });
      this.upd((d) => { d.comps.push(...JSON.parse(JSON.stringify(add))); });
      this.setState({ sel: add[0].id, selKind: 'comp', step: 'parts', tab: 'comps' });
      return;
    }
    if (type === 'index') {
      // P5d.3n: an index reads a wheel: the selected one, or the wheel of the selected cutout or index
      const w = sel0 && sel0.type === 'wheel' ? sel0 : sel0 && (sel0.type === 'cutout' || sel0.type === 'index') ? d0.comps.find((c) => c.id === sel0.host) : null;
      if (!w || w.shows === 'moon' || w.form === 'barrel') { this.setState({ status: CW('clock.an-index-marks-where-a-wheel-reads') }); return; }
      add.push(Object.assign({ id: 'c' + n, type: 'index', host: w.id }, this.compDefault('index', w.id, d0)));
      this.upd((d) => { d.comps.push(...JSON.parse(JSON.stringify(add))); });
      this.setState({ sel: add[0].id, selKind: 'comp', step: 'parts', tab: 'comps' });
      return;
    }
    if (type === 'hand') {
      // E1: a new hand starts with a look of its own, copied from the hand lookSource names
      const h0 = Object.assign({ id: 'h' + n, type: 'hand', host }, this.compDefault('hand', host, d0));
      add.push(Object.assign(h0, this.newHandLook(host, h0.angle, h0.dist).look, h0.style ? { style: h0.style } : {}));
    } else {
      const W0 = E.NEW_COMP[type] || {};
      // where it lands: on the dial at the kind's standing place, on a sub-dial at that face's centre
      add.push(Object.assign({ id: 'c' + n, type, host },
        W0.angle !== undefined ? { angle: W0.angle } : {},
        W0.dist !== undefined ? { dist: host === 'dial' ? W0.dist : 0 } : (host !== 'dial' ? { dist: 0 } : {}),
        this.compDefault(type, host, d0)));
      // a new face comes with a small seconds hand that prints its scale (the face prints none)
      // (E1: its look copied as any new hand's is; it stands where the face will, at its angle and distance)
      if (type === 'subdial') add.push(Object.assign({ id: 'h' + (n + 1), type: 'hand', host: 'c' + n, shows: 'second', scale: { style: 'classic' } }, this.newHandLook('dial', add[0].angle, add[0].dist).look));
      // a new wheel comes with the cutout it is read through
      if (type === 'wheel') add.push({ id: 'c' + (n + 1), type: 'cutout', host: 'c' + n, at: 90 });   // at the ring's reading point
    }
    this.upd((d) => { d.comps.push(...JSON.parse(JSON.stringify(add))); });
    this.setState(type === 'hand' ? { sel: add[0].id, selKind: 'hand', step: 'parts', tab: 'hands', lookFrom: null } : { sel: add[0].id, selKind: 'comp', step: 'parts', tab: 'comps', lookFrom: null });
  }
  // A removed part takes its own hands with it (a sub-dial's pointer has no arbour left);
  // anything else it hosted falls back onto the dial.
  delComp(cid) {
    this.upd((d) => {
      d.comps = d.comps.filter((c) => c.id !== cid && !((c.type === 'hand' || c.type === 'index') && c.host === cid));
      d.comps.forEach((c) => { if (c.host === cid) c.host = 'dial'; });
      if (d.order) d.order = d.order.filter((e) => d.comps.some((c) => c.id === e) || String(e).indexOf('comp:') === 0 && d.comps.some((c) => 'comp:' + c.id === e));
    });
    if (this.state.sel === cid) this.setState({ sel: null, selKind: null });
  }
  moveComp(cid, dir) { this.upd((d) => { const i = d.comps.findIndex((c) => c.id === cid), j = i + dir; if (i < 0 || j < 0 || j >= d.comps.length) return; const t = d.comps[i]; d.comps[i] = d.comps[j]; d.comps[j] = t; }); }
  // a hand's own up/down arrows are the stack's: up one (dir 1) is a step toward the glass
  moveHand(hid, dir) { this.stackMove('hand:' + hid, dir > 0 ? -1 : 1); }

  // D43 P5c: a hand is a comp of type 'hand'. handComp reads it; setHand patches it, and a
  // null in the patch clears that field back to the default.
  // the first hand on the dial's own arbour showing `shows`: the one the baker seats in its slot
  centreHand(shows, d) { return (((d || this.design()) || {}).comps || []).find((c) => c.type === 'hand' && (c.host || 'dial') === 'dial' && c.shows === shows) || null; }
  handComp(hid, d) { return (((d || this.design()) || {}).comps || []).find((c) => c.type === 'hand' && String(c.id) === String(hid)) || null; }
  setHand(hid, patch) {
    this.upd((d) => {
      const c = d.comps.find((q) => q.type === 'hand' && String(q.id) === String(hid)); if (!c) return;
      Object.keys(patch).forEach((k) => { if (patch[k] == null) delete c[k]; else c[k] = patch[k]; });
    });
  }
  /* E1 (owner, 2026-11-26): every hand is just a hand. Its LOOK is these fields, every one its own:
   * what "Copy this look to…" copies and what a new hand starts with -- never its length, width,
   * cap, place, pivot, picture or motion. */
  static HAND_LOOK = ['style', 'sec', 'finish', 'color', 'outline', 'gen', 'lume', 'shade', 'shadow'];
  // a hand's look as it draws: its own values, read as the engine reads one it does not name
  lookOf(hc) {
    const d = this.handDef(), o = (hc && hc.shadow) || {};
    return { style: (hc && hc.style) || d.style || 'breguet', finish: (hc && hc.finish) || d.finish || 'blued', sec: (hc && hc.sec) || 'classic',
      lume: (hc && hc.lume) || 'none', shade: (hc && hc.shade) || '3d',
      shadow: { dist: o.dist == null ? 1 : +o.dist, blur: o.blur == null ? 1 : +o.blur, op: o.op == null ? 1 : +o.op, color: o.color || null, off: o.off === true } };
  }
  /* src's look onto dst, in place: each look field src names is copied, one it does not name is
   * cleared. A seconds hand's own seconds shape passes only to another seconds hand (a minute hand
   * has none to give, and keeps none). Pure on its two arguments; answers dst. */
  static lookOnto(src, dst) {
    const both = src.shows === 'second' && dst.shows === 'second';
    Component.HAND_LOOK.forEach((k) => {
      if (k === 'sec' && !both) return;
      if (src[k] === undefined) delete dst[k]; else dst[k] = JSON.parse(JSON.stringify(src[k]));
    });
    return dst;
  }
  // "Copy this look to…": the look of hand `from` onto each of `to`; every hand stays its own after
  copyLook(from, to) {
    const want = {}; (to || []).forEach((id) => { if (String(id) !== String(from)) want[String(id)] = 1; });
    const src = this.handComp(from), n = Object.keys(want).filter((id) => this.handComp(id)).length;
    if (!src || !n) return 0;
    this.upd((d) => {
      const s0 = d.comps.find((q) => q.type === 'hand' && String(q.id) === String(from));
      d.comps.forEach((c) => { if (c.type === 'hand' && want[String(c.id)]) Component.lookOnto(s0, c); });
    });
    const name = this.partLabel3(src, this.design().comps);
    this.setState({ copyTo: null }); this.tell(n === 1 ? CW('clock.copied-look-one', { hand: name }) : CW('clock.copied-look-n', { hand: name, n: n }));
    return n;
  }
  /* Which hand a new hand takes its look from (owner, 2026-11-26): the hand being edited; with none,
   * the hand whose pivot is nearest the new one's; among several on that pivot, the nearest in the
   * layer order; between the one just above and the one just below, the one BELOW. Pure on its
   * arguments: `hands` [{id, x, y, z}] (z = layer index, bottom 0), `at` {x, y, z}, `editing` an id
   * or null. Answers an id, or null when there is no hand at all. */
  static lookSource(hands, at, editing) {
    if (editing != null && hands.some((h) => String(h.id) === String(editing))) return editing;
    let best = null;
    hands.forEach((h) => {
      const d = Math.hypot(h.x - at.x, h.y - at.y), dz = Math.abs(h.z - at.z), below = h.z < at.z ? 0 : 1;
      const k = [Math.round(d * 2) / 2, dz, below];   // half a pixel is "the same pivot"
      if (!best || k[0] < best.k[0] || (k[0] === best.k[0] && (k[1] < best.k[1] || (k[1] === best.k[1] && k[2] < best.k[2])))) best = { id: h.id, k };
    });
    return best ? best.id : null;
  }
  /* The look a hand about to be added starts with: lookSource over the hands the stage draws, the
   * new hand standing at its arbour on `host` and, like every added hand, on top of its arbour's
   * group (the engine stacks a new id last). With no hand on the watch: the template's style and
   * finish, and the default shadow. `except` (a reset hand's own id) leaves that hand, and the
   * selection, out. */
  newHandLook(host, angle, dist, except) {
    const fc = this.face(), st = this.state, order = (fc && fc.handOrder) || [], G = (fc && fc.lay && fc.lay.G) || {};
    const hostG = host && host !== 'dial' ? G[host] : null, cx = hostG ? hostG.x : 233, cy = hostG ? hostG.y : 233, rot = hostG ? hostG.rot : 0;
    const a = ((+angle || 0) * Math.PI) / 180 + rot, x = cx + Math.sin(a) * (+dist || 0), y = cy - Math.cos(a) * (+dist || 0);
    const D = this.design(), hands = order.map((id, z) => ({ id, x: G[id] ? G[id].x : 233, y: G[id] ? G[id].y : 233, z, host: ((this.handComp(id, D) || {}).host) || 'dial' }))
      .filter((h) => except == null || String(h.id) !== String(except));
    const group = hands.filter((h) => h.host === (host || 'dial')), z = group.length ? Math.max(...group.map((h) => h.z)) + 0.5 : order.length;
    // the hand being edited: the one selected, or the one whose pane Add a part was opened from
    const editing = except != null ? null : st.selKind === 'hand' ? st.sel : st.sel == null && st.lookFrom != null ? st.lookFrom : null, src = Component.lookSource(hands, { x, y, z }, editing);
    const out = {};
    if (src != null) { const hc = this.handComp(src, D); if (hc) Component.HAND_LOOK.forEach((k) => { if (hc[k] !== undefined) out[k] = JSON.parse(JSON.stringify(hc[k])); }); }
    else { const d = this.handDef(); out.style = d.style || 'breguet'; out.finish = d.finish || 'blued'; out.shade = '3d'; out.shadow = { dist: 1, blur: 1, op: 1 }; }
    return { look: out, from: src };
  }
  // a line for the author: the class's status, and the host's status line where a host draws one (E3)
  tell(t) { this.setState({ status: t }); if (typeof this.hostSay === 'function') { try { this.hostSay(t); } catch (e) { /* the class's own line stands */ } } }
  // a hand's own shadow, one field at a time (null clears that field)
  setHandShadow(id, patch) {
    const hc = this.handComp(id) || {}, o = Object.assign({ dist: 1, blur: 1, op: 1 }, hc.shadow || {}, patch);
    Object.keys(o).forEach((k) => { if (o[k] == null) delete o[k]; });
    this.setHand(id, { shadow: o });
  }
  /* The seconds hand that carries the dial's beat (cfg.tick, which the bake, the sound and the
   * pace all read): the dial's centre seconds hand, else the first seconds hand on the watch. Its
   * own Motion sets the beat; every other hand's Motion is the hand's own cadence. */
  beatHand(D) {
    const comps = ((D || this.design()) || {}).comps || [];
    return this.centreHand('second', D) || comps.find((c) => c.type === 'hand' && c.shows === 'second') || null;
  }
  // a seconds hand's motion as one chip value: 'sweep', the ticks a second ('1', '2', …) or 'stop'
  secMotionOf(hc) {
    const m = (hc && hc.motion) || {}, cd = m.cadence || 'inherit';
    if (cd === 'inherit') { const t = this.cfg().tick; return !t || t === 'sweep' ? 'sweep' : String(Math.max(1, +t | 0)); }
    return cd === 'sweep' ? 'sweep' : cd === 'jump' ? '1' : cd === 'step' ? String(Math.max(1, +m.steps | 0)) : cd === 'stop-to-go' ? 'stop' : 'sweep';
  }
  /* E1: one seconds hand's motion. The beat hand's writes the dial's beat (and follows it again);
   * any other hand's writes its own cadence. Before the beat moves, every other seconds hand that
   * followed it is pinned to what it shows, so changing one hand never moves another. */
  setSecMotion(id, v) {
    const D = this.design(), hc = this.handComp(id, D); if (!hc) return;
    const beat = this.beatHand(D), own = (x) => (x === 'sweep' ? { cadence: 'sweep' } : x === 'stop' ? { cadence: 'stop-to-go' }
      : x === '1' ? { cadence: 'jump' } : { cadence: 'step', steps: Math.max(1, +x | 0) });
    const put = (c, x) => { const m = Object.assign({}, c.motion || {}); delete m.steps; Object.assign(m, own(x)); c.motion = m; };
    if (beat && String(beat.id) === String(id) && v !== 'stop') {
      const now = this.secMotionOf(beat);
      this.upd((d) => {
        d.comps.forEach((c) => { if (c.type === 'hand' && c.shows === 'second' && String(c.id) !== String(id) && (!c.motion || !c.motion.cadence || c.motion.cadence === 'inherit')) put(c, now); });
        const me = d.comps.find((q) => String(q.id) === String(id));
        if (me && me.motion) { const m = Object.assign({}, me.motion); delete m.cadence; delete m.steps; if (Object.keys(m).length) me.motion = m; else delete me.motion; }
      });
      this.setCfg('tick', v);
      return;
    }
    this.upd((d) => { const c = d.comps.find((q) => q.type === 'hand' && String(q.id) === String(id)); if (c) put(c, v); });
  }
  // a hand other than a seconds hand: Sweep (moves all the time) or Jump (once a unit: a minute hand
  // once a minute, an hour hand once an hour, a sub-dial hand once its own unit)
  setStepMotion(id, v) {
    const hc = this.handComp(id) || {}, m = Object.assign({}, hc.motion || {}), path = m.path || 'rotate';
    delete m.steps;
    if (v === 'jump') m.cadence = 'jump';
    else if (path === 'rotate') { delete m.cadence; delete m.ease; } else m.cadence = 'sweep';
    this.setHand(id, { motion: Object.keys(m).length ? m : null });
  }
  /* D43 P4: the stack. stack.js builds it from the face the stage draws and moves a
   * layer under the rules; what it answers is the new value of design.order (the hands)
   * or design.comps (sub-dials and discs) — the same fields the old ↑/↓ buttons wrote —
   * so a preset's stack bakes exactly the preset. A refusal lands in the status line
   * with the rule it broke. */
  stackInput() {
    const fc = this.face(), d = this.design() || {}, c = this.cfg();
    if (!fc) return null;
    /* D43 P5e: a face the live band carries as a fold is still a row of the stack — it just
     * ships with the plate — so it keys as 'comp:<id>' like a lifted one. `folded` names them,
     * and `liftedBy` says what passes under each face the band carries at all. */
    const seq = fc.liveSeq || [], folded = [], liftedBy = {}, below = [];
    seq.forEach((e) => {
      if (e.kind === 'hand') { below.push(e.id); return; }
      if (e.kind !== 'sub' && e.kind !== 'fold') return;
      const r = window.WatchEngine.faceReach(fc.lay, fc.design, e.id, below.slice());
      liftedBy[e.id] = r.by;
      if (e.kind === 'fold') folded.push(e.id);
    });
    return { comps: d.comps || [], order: seq.map((e) => (e.kind === 'sub' || e.kind === 'fold' ? 'comp:' + e.id : e.id)),
             folded, liftedBy, E: window.WatchEngine,
             hands: (fc.hands || []).map((h) => ({ id: h.id, kind: h.kind, sub: !!h.sub, host: h.host, x: h.x, y: h.y, len: h.len })),
             // E1: each hand's own twin, by id (stack.js counts a twin row per casting hand)
             shadows: (d.comps || []).filter((q) => q.type === 'hand').reduce((m, q) => { m[q.id] = this.handCasts(q); return m; }, {}), carriage: !!(this.base && this.base.cageAt),
             // v1.9.5: the turning wheels' footprints, for the mechanical check's collisions
             wheels: window.OrbStack && window.OrbStack.wheelsOf ? window.OrbStack.wheelsOf(fc.lay, d.comps || []) : [] };
  }
  stackApply(r) {
    if (!r || !r.ok) { this.setState({ status: (r && r.reason) || CW('clock.that-layer-does-not-move') }); return false; }
    if (!r.order && !r.comps) return true;
    // r.comps is the new comps order; a hand the drop re-hosted carries its new host with it
    // a hand the drop re-hosted carries its new host; a disc or a cutout carries its new host and,
    // for a disc, the place place() recomputed about its new face (P5d.3k: these were dropped)
    this.upd((d) => { if (r.order) d.order = r.order; if (r.comps) d.comps = r.comps.map((q) => { const c = d.comps.find((x) => x.id === q.id) || q;
      if (q.type === 'cutout') return Object.assign(c, { host: q.host });
      // a hand re-aligned by a drop keeps its place on the dial, recomputed about its new centre
      if (q.type === 'hand') { Object.assign(c, { host: q.host }); ['angle', 'dist'].forEach((k) => { if (+q[k]) c[k] = q[k]; else delete c[k]; }); return c; }
      if (q.type === 'wheel' || q.type === 'window' || q.type === 'moon') return Object.assign(c, { host: q.host, angle: q.angle, dist: q.dist });
      return c; }); });
    if (r.partial) this.setState({ status: CW('clock.moved-as-far-as-the-rules-allow', { partial: r.partial }) });
    return true;
  }
  stackMove(id, dir) { const inp = this.stackInput(); if (inp && window.OrbStack) this.stackApply(window.OrbStack.move(inp, id, dir)); }
  /* D43 P5d: the drag. Every row the drag passes over asks OrbStack.place where the
   * layer would land (above or below that row, by which half the pointer is on); the
   * panel opens a gap there when the answer is ok and shows the rule when it is not.
   * Releasing applies exactly what the gap showed. */
  stackHover(e, it) {
    const from = this._dragRow; if (!from) return;
    if (e && e.preventDefault) e.preventDefault();
    if (from === it.id) { if (this.state.dropAt) this.setState({ dropAt: null }); return; }
    let where = 'above';
    try { const r = e.currentTarget.getBoundingClientRect(); where = e.clientY > r.top + r.height / 2 ? 'below' : 'above'; } catch (err) { where = (e && e.where) || 'above'; }
    const cur = this.state.dropAt;
    if (cur && cur.target === it.id && cur.where === where) return;
    const inp = this.stackInput(), res = inp && window.OrbStack ? window.OrbStack.place(inp, from, it.id, where) : { ok: false, reason: '' };
    this.setState({ dropAt: { target: it.id, where, ok: !!res.ok && !res.same, same: !!res.same, reason: res.reason || '' } });
  }
  stackDrop(target) {
    const from = this._dragRow, at = this.state.dropAt; this._dragRow = null;
    this.setState({ dropAt: null, dragging: null });
    const inp = this.stackInput(); if (!inp || !from || from === target || !window.OrbStack) return;
    if (at && at.ok) this.stackApply(window.OrbStack.place(inp, from, at.target, at.where));
    else if (at && !at.ok && at.reason) this.setState({ status: at.reason });
    else this.stackApply(window.OrbStack.moveTo(inp, from, target));
  }
  stackDragEnd() { this._dragRow = null; if (this.state.dropAt || this.state.dragging) this.setState({ dropAt: null, dragging: null }); }
  /* N3 (owner, 2026-11-26): the right pane always shows the selected element's properties, in its
   * three depths. Parts with nothing selected (a part removed, Escape, a click beside the dial, a
   * catalogue that has moved to the left) would leave it a page of its own, so nothing selected
   * there is the Dial selected: the element every watch has, with its Layers row marked. A watch
   * with its dial taken off shows its movement (the Geartrain), which every watch keeps. A pane
   * that IS a layer's (the dial, the geartrain, the clock insides) selects that layer, so its row
   * is marked whichever way the pane was reached; the panes For the whole watch and the crystal's
   * are marked in their own lists and select no part. */
  selectSomething() {
    const s = this.state;
    if (s.sel != null) return false;
    if (s.step === 'parts') {
      const d = this.design() || {};
      this.setState(d.noDial ? { sel: 'geartrain', selKind: 'move', step: 'movement', tab: 'move' } : { sel: 'dial', selKind: 'dial', step: 'dial', tab: this.selTab.dial });
      return true;
    }
    const own = { move: ['geartrain', 'move'], insides: ['movement', 'move'], dial: ['dial', 'dial'] }[s.tab];
    if (!own || (s.tab === 'dial' && (this.design() || {}).noDial)) return false;
    this.setState({ sel: own[0], selKind: own[1] });
    return true;
  }
  stackPick(it) {
    // E5: the crystal's three rows (Case, Outer shine, Glass) have no selection of their own:
    // each opens its own pane on the Finish step
    const crystalTab = { outer: 'case', shine: 'outer', glass: 'glass' }[it.id];
    if (crystalTab) {
      this._scrollTo = '#';
      return this.setState({ sel: null, selKind: null, step: 'finish', tab: crystalTab });
    }
    if (!it.sel) return;
    this._scrollTo = this.scrollTargetFor(it.sel);
    if (it.sel.kind === 'dial') return this.setState({ sel: 'dial', selKind: 'dial', step: 'dial', tab: this.selTab.dial });
    this.setState({ sel: it.sel.id, selKind: it.sel.kind, step: this.selStep[it.sel.kind], tab: it.sel.kind === 'move' && it.sel.id === 'movement' ? 'insides' : this.selTab[it.sel.kind] });
  }
  /* Facing stepper. Reads the design as it is NOW rather than the value the row was
   * rendered with -- a control that reports its own snapshot sticks after one click, so
   * reaching 90 degrees by 15-degree steps would need nine presses and land nowhere.
   * The angle wraps to [0,360), where -15 and 345 are the same facing but only one of
   * them is what an author expects to read back in the field. */
  stepFacing(hid, d) { const hc = this.handComp(hid) || {}; const v = +hc.rot0 || 0; this.setHand(hid, { rot0: ((v + d) % 360 + 360) % 360 }); }
  /* The toolbar's render choices (D43 §5.1: what the pixels are, independent of how big they
   * are drawn). The stage's view, zoom, true size and screen calibration are the host's
   * (theme@1/preview through Orb Manager's host); E7 retired the clock's copies. */
  viewVals() {
    const sel = (b) => ({ cls: b ? 'on' : '', bg: b ? 'var(--prim)' : 'var(--raise)', bd: b ? 'var(--prim)' : 'var(--line-2)', fg: b ? 'var(--prim-fg)' : 'var(--fg)' });
    return {
      renderOpts: window.OrbTheme.RENDERS.map(([id, label, tip]) => ({ label, tip, pick: () => this.setState({ render: id }), ...sel((this.state.render || 'design') === id) })),
      isCompare: this.state.render === 'compare', wipeVal: this.state.wipe,
      setWipe: (e) => this.setState({ wipe: Math.max(0, Math.min(466, +e.target.value || 0)) }),
    };
  }

  /* ------------------------------ the design document --------------------------------
   * The OS's session (theme@1/session) wraps the clock's design in its envelope (format,
   * schema, app, release), walks an older schema forward, and opens a design file through
   * applyDesignContent. Undo and redo, the hub library, Save, Open and Rebake all are the
   * host's (Orb Manager's host@1, its own session); E7 retired the clock's own copies. */
  get session() {
    if (!this._session) {
      this._session = window.OrbTheme.session({
        slug: 'clock',
        set: (p) => this.setState(p),
        ready: () => !!this.ready,
        say: (s) => this.setState({ status: s }),
        schema: () => this.DESIGN_SCHEMA,
        migrate: () => this.DESIGN_MIGRATE,
        content: (withArt) => this.designContent(withArt),
        apply: (o, from) => this.applyDesignContent(o, from),
      });
    }
    return this._session;
  }
  // a re-timed bake waits this long for the rebuilt movement (the hosted editor shortens it)
  REBAKE_SETTLE_MS = 120000;
  /* ------------------------------ uploaded art ------------------------------------
   * The bytes live in the engine registry for this session only; the design carries
   * REFERENCES to them, and a library draft and the theme carry the art itself.
   * The browser keeps no copy (removed 2026-11-04): a reload before any of those loses the
   * upload, by the owner's ruling. */
  /* Every asset this design points at, and what for: the manifest and the missing-art
   * warning are built from this one walk, so they cannot disagree about what is used. */
  /* usedBy is design content: kitAssets writes it into the design's manifest, so it stays as
   * written and never comes from the words (a translation must not change a design's bytes) */
  artRefs(D) {
    const d = D || (this.ready ? this.design() : { comps: [], hands: {} }), out = [];
    if (d.bgArt) out.push({ id: d.bgArt, usedBy: 'plate backdrop', slot: 'bg' });
    if (d.sfArt) out.push({ id: d.sfArt, usedBy: 'painted surface', slot: 'sf' });
    if (d.mkArt) out.push({ id: d.mkArt, usedBy: 'dial markings', slot: 'mk' });
    if (d.wdArt) out.push({ id: d.wdArt, usedBy: 'whole dial', slot: 'wd' });
    if (d.glare && d.glare.art) out.push({ id: d.glare.art, usedBy: 'glare in the glass', slot: 'glare' });
    (d.comps || []).forEach((h) => { if (h.type === 'hand' && h.art) out.push({ id: h.art, usedBy: 'hand ' + h.id, slot: 'hand:' + h.id }); });
    (d.comps || []).forEach((c) => { if (c.icon === 'image' && c.img) out.push({ id: c.img, usedBy: c.type + ' #' + c.id, slot: 'comp:' + c.id }); });
    return out;
  }
  /* One line, stating what is held, what is missing, and that it lasts this session only.
   * Naming the count and the byte figure is the point. */
  artNote(refs) {
    const E = window.WatchEngine, list = refs || this.artRefs();
    if (!list.length) return '';
    // count distinct ASSETS, not slots: one image can fill the plate and the dial face
    // at once, and "3 assets" when two slots share one file would misreport the store
    const ids = Array.from(new Set(list.map((r) => r.id)));
    const missing = ids.filter((id) => !E.assetKnown(id))
      .map((id) => ({ id, usedBy: list.filter((r) => r.id === id).map((r) => r.usedBy).join(' + ') }));
    const kb = Math.round(E.assetBytes() / 1024);
    const held = ids.length - missing.length;
    const base = (ids.length === 1 ? CW('clock.held-ids-art-asset-held-kb-kb-this', { held: held, ids: ids.length, kb: kb }) : CW('clock.held-ids-art-assets-held-kb-kb-this', { held: held, ids: ids.length, kb: kb }));
    if (!missing.length) return base;
    return CW('clock.base-missing-map-open-the-library', { base: base, map: missing.map((m) => m.usedBy + ' (' + m.id + ')').join(', ') });
  }
  /* An upload decodes off the main thread, so the render that asked for it is already
   * drawn without it. Drop the two caches that hold those pixels and let the normal
   * build path redraw: rebuilding the movement also re-prices the fps budget, whose
   * occlusion mask the new art changes. */
  artDirty() { this.faces = {}; this.base = null; this.gt = []; this.buildMovement(); this.forceUpdate(); }
  /* The one upload path for every slot: gate the file, register it, and
   * write the reference into the design. The status line carries the measured reason
   * when the engine refuses it. */
  /* Snap an art slot so its visible paint (after its see-through colour) spans the dial,
   * centred: E.artSnap does the measuring, this lands Size and the offsets in one edit. */
  snapArt(p) {
    const E = window.WatchEngine, D = this.design() || {};
    const r = D[p + 'Art'] && E.artSnap(D[p + 'Art'], D[p + 'Fit'] || 'cover', { color: D[p + 'Key'], tol: D[p + 'KeyTol'], edge: D[p + 'KeyEdge'] }, D[p + 'Rot']);
    if (!r) { this.setState({ status: CW('clock.nothing-to-snap-the-image-has-no') }); return; }
    this.upd((d) => { d[p + 'Size'] = r.size; d[p + 'X'] = r.x; d[p + 'Y'] = r.y; });
    this.setState({ status: (r.x || r.y ? CW('clock.snapped-the-visible-paint-now-spans', { size: r.size, x: r.x, y: r.y }) : CW('clock.snapped-the-visible-paint-now-spans-2', { size: r.size })) });
  }
  /* The see-through colour picked off the dial: the slot's OWN image at the clicked point,
   * drawn alone and unkeyed where the dial draws it, so the colour is the art's and not the
   * finish, the print or the wear laid over it on the stage. */
  pickSeeColour(p, x, y) {
    const E = window.WatchEngine, D = this.design() || {}, id = D[p + 'Art'];
    this.setState({ pickKey: null });
    if (!id || !E.assetReady(id)) return;
    const c = document.createElement('canvas'); c.width = c.height = 466;
    const cx = c.getContext('2d');
    E.artInDial(cx, id, { x: D[p + 'X'], y: D[p + 'Y'], size: D[p + 'Size'], fit: D[p + 'Fit'], clipR: 0, rot: +D[p + 'Rot'] ? +D[p + 'Rot'] * Math.PI / 180 : 0 });
    let px = null; try { px = cx.getImageData(Math.max(0, Math.min(465, Math.round(x))), Math.max(0, Math.min(465, Math.round(y))), 1, 1).data; } catch (e) { px = null; }
    if (!px || px[3] < 8) { this.setState({ status: CW('clock.nothing-of-that-image-under-that') }); return; }
    const hex = '#' + [px[0], px[1], px[2]].map((v) => v.toString(16).padStart(2, '0')).join('');
    this.upd((d) => { d[p + 'Key'] = hex; });
    this.setState({ status: CW('clock.see-through-colour-hex-picked-off', { hex: hex }) });
  }
  /* ---- the glass overlay (owner, 2026-11-27, v1.9.5; drawn in code since schema 6) ----
   * "Implement the glass overlay": the Glass pane's main choice is what lies in the glass -- None,
   * one of the looks drawn in code (watch-engine.js GLASS_GEN: the room's reflection and the two
   * cracked glasses that replaced Orb Studio's glass photos, owner 2026-11-28: "eliminate all
   * non-generative assets from the app"), or your own picture, taken the way every other picture
   * is (a file under Orb Manager, Your library... on the site). What it draws is design.glare
   * (watch-engine.js glassExtras): placed, turned and laid as light or as it is; its numbers, and
   * a look's Pattern, are in Fine-tune. Baked into the glass plane the orb draws over everything,
   * so the readout says what that costs. */
  // a look's name, in the words
  glassLookName(gen) {
    const named = { room: CW('clock.glass-look-room'), cracked: CW('clock.glass-look-cracked'), 'cracked-top': CW('clock.glass-look-cracked-top') };
    return Object.prototype.hasOwnProperty.call(named, gen) ? named[gen] : String(gen);
  }
  // the glare the design wears, a picture or a look, or null
  glareOf(D) {
    const gl = D && D.glare;
    return gl && (gl.art || (gl.gen && window.WatchEngine.GLASS_GEN[gl.gen])) ? gl : null;
  }
  // which photo tile the design wears: 'none', 'gen:<look>' or 'own'
  glassWearing(gl) { return !gl ? 'none' : gl.gen && window.WatchEngine.GLASS_GEN[gl.gen] ? 'gen:' + gl.gen : 'own'; }
  /* Whether a picture has no transparency of its own: Orb Studio's hint is the rule a fresh pick
   * starts from -- a photo of light on black is taken as light, a picture with alpha as it is. */
  artOpaque(el) {
    try {
      const c = document.createElement('canvas'); c.width = c.height = 64;
      const x = c.getContext('2d'); x.drawImage(el, 0, 0, 64, 64);
      const d = x.getImageData(0, 0, 64, 64).data;
      for (let i = 3; i < d.length; i += 4) if (d[i] < 250) return false;
      return true;
    } catch (e) { return true; }
  }
  // the overlay as a whole: a new pick starts at its own defaults, placed at the centre
  setGlare(g) { this.upd((d) => { d.glare = g || undefined; }); }
  putGlare(p) { this.upd((d) => { if (d.glare) d.glare = Object.assign({}, d.glare, p); }); }
  // a look starts where Orb Studio started its photo: strength 0.74, size 1.14, the look's own blend
  pickGlassLook(gen) {
    const L = window.WatchEngine.GLASS_GEN[gen];
    if (!L) return;
    this.setGlare({ gen, mode: L.mode, opacity: 0.74, scale: 1.14 });
    this.setState({ status: CW('clock.the-glass-now-wears-name', { name: this.glassLookName(gen) }) });
  }
  pickGlassOwn(id) {
    const a = window.WatchEngine.assetGet(id);
    this.setGlare({ art: id, mode: a && a.el && !this.artOpaque(a.el) ? 'asis' : 'light', opacity: 0.74, scale: 1 });
  }
  // a new pattern of the look the design wears, never the one it has
  shuffleGlass() {
    const gl = this.glareOf(this.design());
    if (!gl || !gl.gen) return;
    const was = gl.seed == null ? 1 : +gl.seed;
    let n = was;
    while (n === was) n = 1 + Math.floor(Math.random() * this.GLASS_PATTERNS);
    this.putGlare({ seed: n });
  }
  GLASS_PATTERNS = 999;
  /* ---- v1.9.8 (owner 2026-11-28): one Glass picker ----
   * The Glass pane had two pickers: the crystal (Domed, Flat sapphire, Box acrylic, No glass) and a
   * Glass overlay row whose tiles showed the plain clock, so they read as a second, unrelated choice.
   * Now one picker: the crystal tiles, then the glass tiles (None, the looks, Your own picture last),
   * each tile the real result at 10:09:36 -- a crystal tile with what the design wears laid in it,
   * a glass tile under the crystal the design has -- so picking a look keeps the crystal. The
   * crystal and the glass are each marked. */
  // what a glass tile lays in the glass: the design's own numbers for what it wears, a look's
  // defaults otherwise; null for None or a picture that is not here
  glassPhotoOf(key) {
    const E = window.WatchEngine, gl = this.glareOf(this.design());
    if (key === 'none') return null;
    const place = (g) => ({ mode: g.mode, opacity: g.opacity == null ? 0.5 : +g.opacity, scale: g.scale == null ? 1 : +g.scale, rotate: +g.rotate || 0, x: +g.x || 0, y: +g.y || 0 });
    if (gl && key === this.glassWearing(gl)) {
      if (gl.gen) return Object.assign({ gen: gl.gen, seed: gl.seed }, place(gl));
      const a = E.assetGet(gl.art);
      return a && a.el ? Object.assign({ el: a.el }, place(gl)) : null;
    }
    const gen = key.startsWith('gen:') ? key.slice(4) : '';
    return E.GLASS_GEN[gen] ? { gen, seed: 1, mode: E.GLASS_GEN[gen].mode, opacity: 0.74, scale: 1.14, rotate: 0, x: 0, y: 0 } : null;
  }
  // what lies in the glass laid as the engine lays design.glare (glareLayer): the cover box at its
  // scale, turned and moved, Light only or as it is, at its strength, inside the round glass
  layGlassPhoto(x, ph) {
    const S = 466, C = 233, cov = S * Math.max(0.1, Math.min(2.5, ph.scale || 1));
    const el = ph.gen ? window.WatchEngine.glassGen(ph.gen, ph.seed, cov).el : ph.el, w = el.naturalWidth || el.width || 1, h = el.naturalHeight || el.height || 1;
    const k = Math.max(cov / w, cov / h), dw = w * k, dh = h * k;
    const t = document.createElement('canvas'); t.width = t.height = S;
    const tx = t.getContext('2d');
    tx.translate(C + (ph.x || 0), C + (ph.y || 0)); tx.rotate(((ph.rotate || 0) * Math.PI) / 180); tx.drawImage(el, -dw / 2, -dh / 2, dw, dh); tx.setTransform(1, 0, 0, 1, 0, 0);
    if (ph.mode !== 'asis') {
      try {
        const id = tx.getImageData(0, 0, S, S), d = id.data;
        for (let i = 0; i < d.length; i += 4) { const m = Math.max(d[i], d[i + 1], d[i + 2]); if (!m) { d[i + 3] = 0; continue; } const q = 255 / m; d[i] = Math.min(255, Math.round(d[i] * q)); d[i + 1] = Math.min(255, Math.round(d[i + 1] * q)); d[i + 2] = Math.min(255, Math.round(d[i + 2] * q)); d[i + 3] = Math.round((d[i + 3] * m) / 255); }
        tx.putImageData(id, 0, 0);
      } catch (e) { /* the picture as it is */ }
    }
    x.save(); x.beginPath(); x.arc(C, C, 221, 0, Math.PI * 2); x.clip();
    x.globalAlpha = ph.opacity == null ? 0.74 : ph.opacity; x.drawImage(t, 0, 0); x.restore();
  }
  // one tile: 'c:<crystal>' wears the design's glass, 'p:<glass>' sits under the design's crystal
  drawGlassPick(key) {
    const el = this.gpEls[key], fc = this.face(); if (!el || !fc || !this.gt || !this.gt[0]) return;
    const E = window.WatchEngine, s = this.state, gl = this.glareOf(this.design());
    const crystal = key.startsWith('c:') ? key.slice(2) : s.glassStyle || 'domed';
    const photo = key.startsWith('p:') ? key.slice(2) : this.glassWearing(gl);
    const sc = this.scr(), x = sc.getContext('2d'), d = new Date(); d.setHours(10, 9, 36, 0);
    E.compose(x, this.base, this.gt[0], fc, d, { glass: 1, outer: 1 });
    x.drawImage(E.glassLayer({ ...this.opts(), glassStyle: crystal }), 0, 0);
    const ph = this.glassPhotoOf(photo);
    if (ph) this.layGlassPhoto(x, ph);
    x.drawImage(fc.outer, 0, 0);
    const out = el.getContext('2d'); out.clearRect(0, 0, el.width, el.height);
    out.save(); out.beginPath(); out.arc(el.width / 2, el.height / 2, el.width / 2, 0, Math.PI * 2); out.clip();
    out.drawImage(sc, 0, 0, 466, 466, 0, 0, el.width, el.height); out.restore();
    this.primeStage();   // glassLayer set the engine's lights for that crystal
  }
  // every tile again, one per tick, when the watch, the crystal or the glass moved
  glassPickThumbs() {
    const tok = (this._gpTok = (this._gpTok || 0) + 1), keys = Object.keys(this.gpEls).filter((k) => this.gpEls[k]);
    const run = (i) => { if (i >= keys.length || tok !== this._gpTok) return; setTimeout(() => { if (tok !== this._gpTok) return; this.drawGlassPick(keys[i]); run(i + 1); }, 20); };
    run(0);
  }
  // the picker's two groups, as the host draws them
  glassPickVals(optName) {
    const E = window.WatchEngine, s = this.state, gl = this.glareOf(this.design());
    const wearing = this.glassWearing(gl), own = wearing === 'own' ? E.assetGet(gl.art) : null;
    const tile = (key, label, on, pick, extra) => Object.assign({ key, label, on, pick, ref: this.cb('gpEls', key, (k) => this.drawGlassPick(k)) }, extra || {});
    const crystal = Object.entries(E.GLASS_STYLES).map(([id, label]) => tile('c:' + id, optName(E.GLASS_STYLES, id, label), id === (s.glassStyle || 'domed'), () => this.setState({ glassStyle: id })));
    const photo = [tile('p:none', CW('clock.no-photo'), wearing === 'none', () => this.setGlare(null))]
      .concat(Object.keys(E.GLASS_GEN).map((g) => tile('p:gen:' + g, this.glassLookName(g), wearing === 'gen:' + g, () => this.pickGlassLook(g))));
    // Your own picture, last: a file (where the host takes one) or Your library (where it offers it);
    // while the design wears one it is drawn and marked, and choosing again replaces it
    photo.push(tile('p:own', CW('clock.your-own-overlay'), wearing === 'own', null, {
      own: true, has: wearing === 'own', tip: CW.hint('clock.your-own-overlay'),
      name: wearing === 'own' ? (E.assetReady(gl.art) ? (own && own.name) || CW('clock.your-picture') : CW('clock.missing-pick-it-again')) : '',
      accept: 'image/png,image/svg+xml', kind: 'picture',
      onFile: (e) => { const file = e && e.target && e.target.files && e.target.files[0]; if (e && e.target) e.target.value = ''; if (file) this.pickArt(file, CW('clock.the-glass-overlay'), (id) => this.pickGlassOwn(id)); },
      lib: (pk) => this.pickLibraryArt(pk, CW('clock.the-glass-overlay'), (id) => this.pickGlassOwn(id)) }));
    return { label: CW('layer.glass'), crystal: { label: CW('clock.glass-crystal'), opts: crystal }, photo: { label: CW('clock.glass-overlay-head'), opts: photo } };
  }
  /* The Glass pane's rows below the picker: the glass's numbers (Fine-tune), the CRT lines, and
   * what both cost on the orb. */
  glassFields(K) {
    const { H, Rg, Ch, mk, Rd } = K, E = window.WatchEngine, s = this.state, G = window.GorbBake;
    const D3 = this.design() || {}, crt = D3.crt || null, gl = this.glareOf(D3);
    const putC = (p) => this.upd((d) => { d.crt = p === null ? undefined : Object.assign({ strength: 0.35, spacing: 3, weight: 1 }, d.crt || {}, p); });
    // v1.9.8: the choice is the picker's (glassPickVals); the glass's numbers head under its name
    const out = gl ? [H(CW.label('clock.glass-overlay-head'), 'case-glare')] : [];
    if (gl) {
      const op = gl.opacity == null ? 0.5 : +gl.opacity, sc = gl.scale == null ? 1 : +gl.scale;
      // a look's pattern: the seed its random choices come from, the same number the same glass
      if (gl.gen) {
        const seed = gl.seed == null ? 1 : +gl.seed;
        out.push(Rg(CW.label('clock.glass-pattern'), Math.min(seed, this.GLASS_PATTERNS), 1, this.GLASS_PATTERNS, 1, (v) => this.putGlare({ seed: +v }), CW('clock.glass-pattern-n', { n: seed })),
          mk({ label: ' ', isChips: true, opts: [{ label: CW('clock.glass-shuffle'), bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--fg)', pick: () => this.shuffleGlass() }] }));
      }
      const modes = [{ v: 'light', label: CW('clock.light-only') }, { v: 'asis', label: CW('clock.as-it-is') }].concat(gl.mode === 'luma' ? [{ v: 'luma', label: CW('clock.white-light') }] : []);
      out.push(Ch(CW.label('clock.overlay-blend'), gl.mode, modes, (v) => this.putGlare({ mode: v })),
        Rg(CW.label('clock.overlay-strength'), op, 0.05, 1, 0.01, (v) => this.putGlare({ opacity: +v }), Math.round(op * 100) + '%'),
        Rg(CW.label('clock.overlay-size'), Math.round(sc * 100) / 100, 0.1, 2.5, 0.01, (v) => this.putGlare({ scale: +v }), CW('clock.overlay-size-x', { x: (Math.round(sc * 100) / 100).toFixed(2) })),
        Rg(CW.label('clock.overlay-rotate'), +gl.rotate || 0, 0, 359, 1, (v) => this.putGlare({ rotate: +v }), CW('clock.deg-value', { value: +gl.rotate || 0 })),
        Rg(CW.label('clock.overlay-across'), +gl.x || 0, -200, 200, 1, (v) => this.putGlare({ x: +v }), CW('clock.px-value', { value: +gl.x || 0 })),
        Rg(CW.label('clock.overlay-up'), -(+gl.y || 0), -200, 200, 1, (v) => this.putGlare({ y: -v }), CW('clock.px-value', { value: -(+gl.y || 0) })),
        mk({ label: ' ', isChips: true, opts: [{ label: CW('clock.remove-the-overlay'), bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--fg)', pick: () => this.setGlare(null) }] }));
    }
    // the CRT lines, drawn in the same glass under the overlay
    out.push(H(CW.label('clock.screen-lines-head')), Ch(CW.label('clock.screen-lines'), crt ? 'on' : 'off', [{ v: 'off', label: CW('clock.off') }, { v: 'on', label: CW('clock.crt-lines') }], (v) => putC(v === 'on' ? {} : null)));
    if (crt) out.push(Rg(CW.label('clock.line-strength'), +crt.strength, 0, 1, 0.05, (v) => putC({ strength: +v }), Math.round(+crt.strength * 100) + '%'),
      Rg(CW.label('clock.line-spacing'), +crt.spacing, 2, 8, 1, (v) => putC({ spacing: +v }), CW('clock.spacing-px', { spacing: crt.spacing })), Rg(CW.label('clock.line-weight'), +crt.weight, 0.5, 3, 0.5, (v) => putC({ weight: +v }), CW('clock.weight-px', { weight: crt.weight })));
    // what it costs on the orb, honestly: the glass row, and a picture's bytes in the theme (a look
    // drawn in code carries none)
    if (crt || gl) {
      const plane = G && G.discPx ? G.discPx(466) * 3 : 515604, adds = s.glassStyle === 'none' && s.caseStyle === 'none';
      const a = gl && gl.art ? E.assetGet(gl.art) : null;
      // the design carries the picture as its data URL text, so that is what the theme file grows by
      const kb = a && a.dataUrl ? Math.round(String(a.dataUrl).length / 1024) : 0;
      const row = adds ? CW('clock.glass-cost-adds-the-row', { b: plane.toLocaleString('en-US') }) : CW('clock.glass-cost-in-the-row', { b: plane.toLocaleString('en-US') });
      out.push(Rd(CW.label('clock.on-the-orb'), gl && gl.art ? CW('clock.glass-cost-and-picture', { row, kb }) : row, CW('clock.glass-cost-why')));
    }
    return out;
  }
  pickArt(file, slot, apply) {
    const E = window.WatchEngine;
    if (!file) return;
    E.assetFromFile(file).then((a) => {
      if (!a || a.error) { this.setState({ status: a && a.error ? a.error : CW('clock.that-file-was-not-usable') }); return; }
      apply(a.id);
      this.setState({ status: CW('clock.name-slot-kind-value-kb-this-session', { name: a.name, slot: slot, kind: a.kind, value: (a.dataUrl.length / 1024).toFixed(0) }) });
    });
  }
  /* L1 (§4.4): a picture taken from the owner's library, held to the same place an upload lands.
   * The bytes go through WatchEngine.assetFromUrl (which keeps them verbatim) and then this is
   * pickArt's tail exactly — apply the id, say the line — so a pick and a file read the same. */
  pickLibraryArt(pick, slot, apply) {
    const E = window.WatchEngine;
    if (!pick || pick.ok === false || !pick.url) { this.setState({ status: (pick && pick.message) || CW('clock.that-library-picture-was-not-usable') }); return; }
    E.assetFromUrl(pick).then((a) => {
      if (!a || a.error) { this.setState({ status: a && a.error ? a.error : CW('clock.that-library-picture-was-not-usable') }); return; }
      apply(a.id);
      this.setState({ status: CW('clock.name-slot-kind-value-kb-this-session', { name: a.name, slot: slot, kind: a.kind, value: (a.dataUrl.length / 1024).toFixed(0) }) });
    });
  }
  /* v1.9.5: the author's own font, from this computer (a file row, where the host lets the editor take
   * one: Orb Manager) or from their library (the site's Assets page, through "Your library…"). The
   * engine checks the bytes and loads them through FontFace; this holds the design to OWN_FONTS_MAX
   * of them and then puts the new key where the row's typeface goes. */
  FONT_ACCEPT = '.woff2,.woff,.ttf,.otf,font/woff2,font/woff,font/ttf,font/otf';
  async addOwnFont(src, apply) {
    const E = window.WatchEngine;
    if (!src) return;
    const r = await E.ownFontAdd(Object.assign({ used: E.ownFontsOf(this.design()) }, src));
    // tell(): the hosted editor shows the class's line on the host's status line (E3)
    if (!r || r.error) { this.tell((r && r.error) || CW('clock.own-font-unreadable', { name: '?' })); return; }
    apply(r.key);
    this.faces = {}; this._fk = null; this._tk = null;
    this.tell(CW('clock.own-font-added', { name: r.name }));
  }
  // the row under a Typeface menu that adds one: a file where the host takes files, "Your library…" where it offers it
  ownFontRow(Fi, apply) {
    return Fi(CW.label('clock.own-font-row'), (e) => { const f = e && e.target && e.target.files && e.target.files[0]; if (e && e.target) e.target.value = ''; if (f) this.addOwnFont({ file: f }, apply); },
      '', this.FONT_ACCEPT, (pk) => this.addOwnFont(pk && pk.ok !== false && pk.url ? { dataUrl: pk.url, name: pk.name } : null, apply));
  }
  resetTab(tab) {
    const drop = (keys) => this.setState((st) => { const c = { ...st.cfg }; keys.forEach((k) => delete c[k]); return { cfg: c }; });
    const P = this.preset(), say = (t) => this.setState({ status: CW('clock.t-reset', { t: t }) });
    if (tab === 'dial') { this.upd((d) => { const keep = { comps: d.comps, order: d.order }; Object.keys(d).forEach((k) => delete d[k]); Object.assign(d, JSON.parse(JSON.stringify(P.design)), keep); }); say(CW('layer.dial')); }
    // E1: the hands' motion is each hand's own (its Reset), the beat with the beat hand's
    if (tab === 'timing') { drop(['favour', 'plan', 'balance']); say(CW('clock.timing')); }
    if (tab === 'move') { drop(['rearFinish', 'spokes', 'etching', 'pinion', 'center', 'finish', 'trainAngle', 'orbD', 'orbTip', 'cageD']); this.setState({ train: P.train || 'classic' }); say(CW('layer.geartrain')); }
    if (tab === 'insides') { drop(['plateAngle', 'plateScale', 'plate']); say(CW('layer.movement')); }
    if (tab === 'light') { drop(['glow', 'temp', 'innerAngle', 'hue', 'hueSat', 'wb']); say(CW('clock.light')); }
    if (tab === 'outer') { drop(['outerLight', 'outerAngle', 'outerTemp', 'outerHue', 'outerSat']); say(CW('clock.outer-shine')); }
    if (tab === 'sound') { this.sndStop(); this.setState((st) => { const o = { ...st.sounds }; delete o[st.dial]; return { sounds: o, sndMsg: '' }; }); say(CW('clock.sound')); }
    if (tab === 'case') { this.setState({ caseStyle: P.caseStyle || 'polished', caseMetal: P.caseMetal || 'auto' }); say(CW('clock.case')); }
    if (tab === 'glass') { this.setState({ glassStyle: P.glassStyle || 'domed' }); say(CW('layer.glass')); }
  }
  /* P1-7 (§3.3): one part, back the way the design's template had it — the whole reset now works
   * part by part rather than tab by tab, and no press arms a second one: a part reset is small and
   * Undo brings back what it changed.
   *  - a part the template has too (same id, same type): the template's own copy;
   *  - a part it does not have, added by the author, or any part at all when the template is the
   *    empty case: the defaults it came in with (compDefault), keeping its id, its place, its name
   *    and what it shows;
   *  - a sub-dial is its face only: the hands and windows on it are parts of their own and each
   *    takes its own Reset;
   *  - the dial, the geartrain and the movement keep their category's reset (resetTab), which is
   *    what those rows are: the dial keeps its parts and their depth. */
  resetPart(cid) {
    const P = this.preset(), T = (P && P.design && P.design.comps) || [];
    const c0 = (this.design().comps || []).find((c) => c.id === cid);
    if (!c0) return;
    this.upd((d) => {
      const i = d.comps.findIndex((c) => c.id === cid), c = d.comps[i];
      if (i < 0 || !c) return;
      const t = T.find((q) => q.id === c.id && q.type === c.type);
      // the template's copy goes back as it stands; an added part is rebuilt the way it was added
      // (identity, then place, then the kind's own fields with the part's kept shows in its place,
      // then the author's name) so the bytes come back as addComp wrote them
      const back = t ? JSON.parse(JSON.stringify(t)) : (() => {
        const def = this.compDefault(c.type, c.host, d);
        const o = { id: c.id, type: c.type };
        if (c.host !== undefined) o.host = c.host;
        ['angle', 'dist', 'at'].forEach((k) => { if (c[k] !== undefined) o[k] = c[k]; });
        Object.keys(def).forEach((k) => { o[k] = k === 'shows' && c.shows !== undefined ? c.shows : def[k]; });
        if (c.shows !== undefined && !('shows' in def)) o.shows = c.shows;
        if (c.name !== undefined) o.name = c.name;
        // E1: an added hand comes back with the look a hand added there now would start with
        if (c.type === 'hand') Object.assign(o, this.newHandLook(c.host, c.angle, c.dist, c.id).look, o.style ? { style: o.style } : {});
        return o;
      })();
      d.comps.splice(i, 1, back);
    });
    this.setState({ status: CW('clock.t-reset', { t: this.partLabel3(c0, this.design().comps) }) });
  }
  // a part's name for a line about it: the Layers panel's, with the kind's word as the fallback
  partLabel3(c, comps) {
    const E = WatchEngine;
    return !c ? '' : (window.OrbStack ? window.OrbStack.partName(c, comps || [], E) : (E.COMP_TYPES && E.COMP_TYPES[c.type]) || c.type);
  }
  // the part the inspector is looking at, as a row of the Layers panel: the dial, the geartrain,
  // the movement, or one part. Nothing selected — nothing to reset (the list is the way to a part).
  canResetSelection() { const s = this.state; return !!(this.ready && s.selKind && s.sel != null); }
  resetSelection() {
    const s = this.state;
    if (!this.canResetSelection()) return;
    if (s.selKind === 'dial') return this.resetTab('dial');
    if (s.selKind === 'move') return this.resetTab(s.sel === 'movement' ? 'insides' : 'move');
    this.resetPart(s.sel);
  }
  // the tip on that Reset button, which says where the part goes back to: the template's copy when
  // the template has this part (the dial and the movement rows always do), its own beginning when
  // the author added it — which is every part when the template is the empty case
  partResetTip() {
    const s = this.state, P = this.preset(), name = (P && P.name) || '';
    if (!this.canResetSelection()) return '';
    if (s.selKind === 'dial' || s.selKind === 'move')
      return CW('clock.t-put-it-back', { part: s.selKind === 'dial' ? CW('layer.dial') : s.sel === 'movement' ? CW('layer.movement') : CW('layer.geartrain'), template: name });
    const c = (this.design().comps || []).find((q) => q.id === s.sel);
    if (!c) return '';
    const has = !!((P && P.design && P.design.comps) || []).find((q) => q.id === c.id && q.type === c.type);
    return has ? CW('clock.t-put-it-back', { part: this.partLabel3(c, this.design().comps), template: name })
      : CW('clock.t-put-it-back-added', { part: this.partLabel3(c, this.design().comps) });
  }
  roll(k) { this.setState((s) => ({ seeds: { ...s.seeds, [k]: Math.floor(Math.random() * 1e6) } })); }

  /* ---- D39: the Sound tab (docs/history/sound-plan.md §7) ------------------------------------
   * A dial's sound design is { tick, pattern, slots: {slot: catalog id}, up: {slot:
   * {name, pcm}}, seed }. tick is a SoundEngine voice, 'upload' or null; a slot holds a
   * catalog id or 'upload'. The default is the preset's §7.2 mapping. Nothing here
   * persists an upload past the page (§7 "re-editing"): the installed theme is the copy.
   * The tick loop's beat is derived, never picked: a stepping seconds hand's rate, or
   * the balance's beat under a sweep (§4.2). */
  _snd = {};
  sndDesign() {
    const SE = window.SoundEngine, mine = this.state.sounds[this.state.dial];
    if (mine) return mine;
    const P = (SE && SE.PRESETS[this.state.dial]) || { tick: null, pattern: 'none', slots: {} };
    return { tick: P.tick, pattern: P.pattern, slots: { ...P.slots }, up: {}, seed: 1 };
  }
  sndUpd(fn) {
    this.setState((st) => {
      const d = JSON.parse(JSON.stringify({ ...this.sndDesign(), up: {} }));
      d.up = { ...(this.sndDesign().up || {}) };
      fn(d);
      return { sounds: { ...st.sounds, [st.dial]: d } };
    });
  }
  sndRate() {
    const c = this.cfg();
    if (c.tick && c.tick !== 'sweep') return { sweep: false, rate: Math.max(1, +c.tick | 0) };
    return { sweep: true, rate: Math.max(1, +c.balance | 0) };
  }
  /* The PCM a slot will bake, rendered once per (source, rate, seed) and cached. */
  sndPcm(slot) {
    const SE = window.SoundEngine, d = this.sndDesign();
    if (!SE) return null;
    if (slot === 'tick_loop') {
      if (!d.tick) return null;
      const r = this.sndRate().rate;
      if (d.tick === 'upload') {
        const u = d.up.tick_loop;
        if (!u || !u.pcm) return null;                           // gone, or bytes that would not read
        if (u.loop) return u.pcm;                           // a recorded loop, checked at upload
        const key = 'upl|' + u.name + '|' + r + '|' + d.seed;
        return this._snd[key] || (this._snd[key] = SE.loopFromTick(u.pcm, r, d.seed));
      }
      const rates = SE.voiceRates(d.tick);
      if (d.tick !== 'geiger' && rates.indexOf(r) < 0) return null;
      const key = 'loop|' + d.tick + '|' + r + '|' + d.seed;
      return this._snd[key] || (this._snd[key] = SE.renderLoop(d.tick, r, d.seed));
    }
    const id = d.slots[slot];
    if (!id) return null;
    if (id === 'upload') return d.up[slot] ? d.up[slot].pcm : null;
    const key = 'one|' + id + '|' + d.seed;
    return this._snd[key] || (this._snd[key] = SE.renderSound(id, d.seed));
  }
  /* What the bake carries: every filled slot, the pattern, and the loop's beat. An owner's sound
   * goes over as it is stored — §3.1's `coded` pair read out of the entry's own file, with the
   * decoded samples beside it — so the plane bytes are the file's bytes and the bake encodes
   * nothing again (l0-design §3.1). A loop derived from those samples has no file of its own: the
   * baker encodes it as it always did. The pair is read once per held entry and kept with it. */
  sndBake() {
    const G = window.GorbBake, d = this.sndDesign(), out = [];
    if (!G || !G.SOUND_SLOTS || !window.SoundEngine) return {};   // a hub's baker older than D39 bakes no sound
    const rr = this.sndRate();
    const codedOf = (u) => {
      if (!u || typeof u.wav !== 'string') return null;
      this._sndC = this._sndC || new WeakMap();
      if (this._sndC.has(u)) return this._sndC.get(u);
      const rd = G.soundRead ? G.soundRead(u.wav) : null;
      const cd = rd ? { enc: rd.enc, body: rd.body } : null;
      this._sndC.set(u, cd);
      return cd;
    };
    G.SOUND_SLOTS.forEach((slot) => {
      const pcm = this.sndPcm(slot);
      if (!pcm) return;
      const o = { slot, pcm };
      if (slot === 'tick_loop') {
        const u = d.tick === 'upload' ? d.up.tick_loop : null;
        o.beat_chz = (u && u.loop ? u.rate : rr.rate) * 100;
        o.first_beat = u && u.loop ? u.first : 0;
      }
      const held = this.sndStoredEntry(slot), cd = held && codedOf(held);
      if (cd) o.coded = cd;
      out.push(o);
    });
    return out.length ? { sounds: out, soundPattern: d.pattern || 'none' } : {};
  }
  /* The upload whose stored file IS the clip this slot bakes — a recorded loop, or a slot's own
   * file — or null when the clip is a built-in voice or a loop the editor derived from the owner's
   * tick, which the bake encodes as it always did. What the bake carries as `coded`, and what the
   * pane quotes as the clip's cost, are the same file (l0-hub-3-clock). */
  sndStoredEntry(slot) {
    const d = this.sndDesign();
    if (slot === 'tick_loop') return d.tick === 'upload' && d.up.tick_loop && d.up.tick_loop.loop ? d.up.tick_loop : null;
    return d.slots[slot] === 'upload' ? (d.up[slot] || null) : null;
  }
  /* §59 (owner, 2026-11-07): every sound takes the owner's own file, and every one can go back
   * to the built-in. Back means the preset's own choice for that sound, or the first built-in
   * that fits it when the preset leaves it silent; the uploaded bytes leave the design, so the
   * next Send carries none of them. */
  SND_LONG_S = 10;
  SND_WARN_B = 512 * 1024;           // sounds this large: say so
  SND_EXCESS_B = 2 * 1024 * 1024;    // and this large: say the art may not fit beside them
  sndBuiltin(slot) {
    const SE = window.SoundEngine, P = (SE && SE.PRESETS[this.state.dial]) || { tick: null, slots: {} };
    if (slot === 'tick_loop') {
      if (P.tick) return P.tick;
      const rr = this.sndRate();
      return Object.keys(SE.VOICES).find((v) => (rr.sweep && v === 'geiger') || SE.VOICES[v].rates.indexOf(rr.rate) >= 0) || null;
    }
    return (P.slots && P.slots[slot]) || (SE.fits(slot)[0] || null);
  }
  sndUnupload(slot) {
    this.sndStop();
    this.sndUpd((d) => {
      delete d.up[slot];
      if (slot === 'tick_loop') { if (d.tick === 'upload') d.tick = this.sndBuiltin(slot); }
      else if (d.slots[slot] === 'upload') { const b = this.sndBuiltin(slot); if (b) d.slots[slot] = b; else delete d.slots[slot]; }
    });
    this.setState({ sndMsg: CW('clock.replace-is-back-to-its-built-in', { replace: slot.replace(/_/g, ' ') }) });
  }
  sndUnuploadAll() {
    const ups = Object.keys(this.sndDesign().up || {});
    if (!ups.length) return;
    ups.forEach((slot) => this.sndUnupload(slot));
    this.setState({ sndMsg: (ups.length > 1 ? CW('clock.your-ups-sounds-are-gone-from-this', { ups: ups.length }) : CW('clock.your-ups-sound-is-gone-from-this', { ups: ups.length })) });
  }
  /* The bytes a clip costs in the bake: an owner's own file, its body as it stands; anything else,
   * ADPCM where it holds, else PCM16. Cached per clip. */
  sndBaked(pcm, wav) {
    const G = window.GorbBake;
    if (!pcm) return 0;
    this._sndB = this._sndB || new WeakMap();
    let b = this._sndB.get(pcm);
    if (b === undefined) {
      const rd = wav && G && G.soundRead ? G.soundRead(wav) : null;
      if (rd) b = rd.body.length;
      else if (!G || !G.soundEncode) b = pcm.length * 2;
      else b = G.soundEncode(pcm).bytes.length;
      this._sndB.set(pcm, b);
    }
    return b;
  }
  /* §3.1's file for a clip just taken from the owner: encoded ONCE, and the answer carries the URL
   * the design holds from now on, the samples that file decodes to (what the orb will play, and all
   * the editor plays and derives from now on), and the bytes the theme pays for. Without the
   * baker's writer there is no file to hold, and the design keeps the samples as they came. */
  sndTake(pcm) {
    const G = window.GorbBake;
    if (!G || !G.soundFile) return { wav: null, pcm: pcm, bytes: pcm.length * 2, file: pcm.length * 2 + 44 };
    const f = G.soundFile(pcm), rd = G.soundRead ? G.soundRead(f.bytes) : null;
    return { wav: f.url, pcm: rd ? rd.pcm : pcm, bytes: f.body.length, file: f.bytes.length };
  }
  /* L0 §2's other bound, at the upload door (owner, 2026-11-23): at 60 s a clip the ADPCM floor
   * sends to PCM16 can be a file over 1 MB (PCM16 past 23.8 s is), which the site would refuse at
   * the save; the door refuses it here first with its size, and the slot keeps what it had. */
  sndTooBig(file, name) {
    const GB = window.GorbBake;
    if (!GB || !GB.SOUND_MAX_BYTES || !(file.file > GB.SOUND_MAX_BYTES)) return false;
    this.setState({ sndMsg: CW('clock.name-is-value-mb-once-converted-a', { name: name, value: (Math.ceil(file.file * 10 / 1048576) / 10).toFixed(1) }) });
    return true;
  }
  sndCtx() {
    if (!this._actx) this._actx = new (window.AudioContext || window.webkitAudioContext)();
    return this._actx;
  }
  sndStop() {
    if (this._src) { try { this._src.stop(); } catch (e) { /* already ended */ } this._src = null; }
  }
  /* Play through WebAudio, sample-exact, so a loop's seam is heard exactly as the orb
   * will play it; the "orb speaker" toggle runs the same 350 Hz floor the board has. */
  sndPlay(slot) {
    const pcm = this.sndPcm(slot);
    this.sndStop();
    if (!pcm) { this.setState({ sndMsg: CW('clock.nothing-in-replace-to-play', { replace: slot.replace('_', ' ') }) }); return; }
    this.sndPlayPcm(pcm, slot === 'tick_loop', slot.replace(/_/g, ' '));
  }
  /* The clock's own play of a set of samples — the tail of sndPlay, split out (L1 §4.4) so
   * the studio kit's library row can preview the file a pick names through the same speakers
   * and the same orb-speaker floor. Samples arrive Int16 (a slot's clip, as sndPcm makes it)
   * or Float32 (the kit's own decode of a picked file): the type says the scale. */
  sndPlayPcm(pcm, loop, label) {
    this.sndStop();
    if (!pcm || !pcm.length) { this.setState({ sndMsg: CW('clock.nothing-to-play') }); return; }
    const ctx = this.sndCtx(), SR = window.SoundEngine.SR;
    const scale = pcm instanceof Float32Array || pcm instanceof Float64Array ? 1 : 1 / 32768;
    const buf = ctx.createBuffer(1, pcm.length, SR), ch = buf.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] * scale;
    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.loop = loop === true;
    let node = src;
    if (this.state.sndSim) {
      for (let k = 0; k < 2; k++) {
        const hp = ctx.createBiquadFilter();
        hp.type = 'highpass'; hp.frequency.value = window.SoundEngine.HP; hp.Q.value = Math.SQRT1_2;
        node.connect(hp); node = hp;
      }
    }
    node.connect(ctx.destination);
    if (ctx.state === 'suspended') ctx.resume();
    src.start();
    this._src = src;
    this.setState({ sndMsg: (src.loop ? CW('clock.playing-label-looping-stop-to-end', { label: label || 'sound' }) : CW('clock.playing-label', { label: label || 'sound' })) });
  }
  /* An owner's file for the chosen slot: any rate or channel count the browser decodes,
   * resampled to 22,050 Hz mono, trimmed, normalized to -1 dBFS and, unless the owner
   * turned it off, cut below 350 Hz. A tick shorter than half a second is one tick and
   * becomes a varied loop at the hand's rate; a longer one is a recorded loop, which is
   * trimmed to whole seconds, crossfaded at its seam, and refused if it does not beat at
   * the rate the hand steps (§7 "uploaded ticks"). L1 §4.4: everything after the decode
   * lives in sndAdopt, which a library pick walks through too, so the rules exist once. */
  async sndUpload(e, slotArg) {
    const f = e && e.target && e.target.files && e.target.files[0];
    if (!f) return;
    const slot = slotArg || 'tick_loop', SR = window.SoundEngine.SR;
    try {
      const raw = await f.arrayBuffer();
      /* The owner's rulings of 2026-11-23: an empty file is no sound, and an MPEG-4 audio file
       * (m4a) is refused by its bytes — `ftyp` at byte 4, whatever the name or type says
       * (GorbBake.soundIsMp4) — before anything is decoded. MP3, WAV and the rest still go in. */
      const GB = window.GorbBake;
      if (!raw || !raw.byteLength) { this.setState({ sndMsg: CW('clock.not-used-that-sound-can-t-be-read') }); return; }
      if (GB && GB.soundIsMp4 && GB.soundIsMp4(new Uint8Array(raw))) {
        this.setState({ sndMsg: CW('clock.name-is-an-mp4-audio-file-m4a', { name: f.name }) });
        return;
      }
      const dec = await this.sndCtx().decodeAudioData(raw.slice(0));
      const n = Math.max(1, Math.ceil(dec.duration * SR));
      const off = new OfflineAudioContext(1, n, SR), src = off.createBufferSource();
      src.buffer = dec; src.connect(off.destination); src.start();
      const ren = await off.startRendering(), x = Float64Array.from(ren.getChannelData(0));
      this.sndAdopt(x, slot, f.name);
    } catch (err) {
      this.setState({ sndMsg: CW('clock.not-used-message', { message: err && err.message ? err.message : String(err) }) });
    }
  }
  /* The shared post-decode path (L1 §4.4): normalised Float64 samples at the voice rate in, a
   * slot entry and a status line out — the SOUND_MAX refusal, the tick's derived loop and the
   * chime's finish all exactly as they sat under sndUpload. A library tick walks through here
   * too (sndLibrary): the loop a tick needs is DERIVED from the sound (L0 §3.1), so it lands
   * as a new file for a pick as it does for an upload, and the loop rules live in one copy.
   * The tick-or-chime branch now measures the samples in hand rather than the decoder's
   * declared duration — the same number to within the one sample the resample rounds to. */
  sndAdopt(x, slot, name) {
    const SE = window.SoundEngine, SR = SE.SR, GB = window.GorbBake;
    /* L0 §2's bound, which the OS sets for every owner's sound: the resampled file is what would
     * be taken, so a recording over it is refused here rather than trimmed into the theme. */
    if (GB && GB.SOUND_MAX_SAMPLES && x.length > GB.SOUND_MAX_SAMPLES) {
      this.setState({ sndMsg: CW('clock.name-is-value-s-a-sound-can-be-at', { name: name, value: (x.length / SR).toFixed(1), valuex: GB.SOUND_MAX_S.toFixed(1) }) });
      return;
    }
    let pcm, kb = 0;
    if (slot === 'tick_loop' && x.length / SR >= 0.5) {
      const secs = Math.min(SE.LOOP_S, Math.floor(x.length / SR));
      if (secs < 1) throw clockRefusal('clock.a-recorded-loop-needs-at-least-one', {  }, 'a recorded loop needs at least one whole second');
      /* The head blends with what followed the cut in the recording, so the wrap
       * from the loop's last sample to its first is the recording's own join. */
      const L = secs * SR, lp = x.slice(0, L), xf = Math.round(0.01 * SR);
      for (let i = 0; i < xf; i++) {
        const t = i / xf, after = L + i < x.length ? x[L + i] : lp[L - xf + i];
        lp[i] = lp[i] * t + after * (1 - t);
      }
      const rate = this.sndBeatOf(lp, SR), want = this.sndRate();
      if (!want.sweep && rate !== want.rate)
        throw clockRefusal('clock.the-recording-beats-rate-times-a', { rate: rate, ratex: want.rate }, 'the recording beats ' + rate + ' times a second and the seconds hand steps ' + want.rate + ', so the sound would walk off the hand');
      let first = 0, pk = 0;
      for (const v of lp) pk = Math.max(pk, Math.abs(v));
      while (first < lp.length && Math.abs(lp[first]) < pk * 0.3) first++;
      first = first % Math.round(SR / rate);
      pcm = SE.finishLoop(lp);                          // a loop always takes the circular floor
      const file = this.sndTake(pcm); pcm = file.pcm;
      if (this.sndTooBig(file, name)) return;
      this.sndUpd((d) => { d.tick = 'upload'; d.up.tick_loop = Object.assign({ name, pcm, loop: true, rate, first }, file.wav ? { wav: file.wav } : {}); });
      kb = file.bytes;
    } else {
      pcm = this.state.sndCut ? SE.finish(x) : SE.finish(x, { raw: true });
      const file = this.sndTake(pcm); pcm = file.pcm;
      if (this.sndTooBig(file, name)) return;
      this.sndUpd((d) => {
        d.up[slot] = Object.assign({ name, pcm, loop: false }, file.wav ? { wav: file.wav } : {});
        if (slot === 'tick_loop') d.tick = 'upload'; else d.slots[slot] = 'upload';
      });
      kb = file.bytes;
    }
    const secs = pcm.length / SR;
    this.setState({ sndMsg: CW('clock.name-replace-value-s-valuex-kb-in', { name: name, replace: slot.replace(/_/g, ' '), value: secs.toFixed(2), valuex: (kb / 1024).toFixed(0) }) });
  }
  /* L1 (§4.4): a sound the owner's library holds, landed where the same file's upload would. A
   * CHIME keeps the library's file verbatim: the url is the encoding theme@1 names it by on the
   * next save, so it goes in untouched — no SE.finish, no sndTake, nothing re-encoded. A TICK
   * is the exception by rule, not by taste: its loop is a construction from these samples, so
   * it takes the shared post-decode path an upload takes and lands as the derived new file.
   * The status line carries the same measured shape as the upload's. */
  sndLibrary(pk, slot) {
    const GB = window.GorbBake, SE = window.SoundEngine;
    const rd = pk && pk.url && GB ? GB.soundRead(pk.url) : null;
    if (!rd || !rd.pcm || !rd.pcm.length) { this.setState({ sndMsg: CW('clock.not-used-that-sound-can-t-be-read') }); return; }
    if (slot === 'tick_loop') {
      try { this.sndAdopt(Float64Array.from(rd.pcm, (v) => v / 32768), slot, pk.name || 'library sound'); }
      catch (err) { this.setState({ sndMsg: CW('clock.not-used-message', { message: err && err.message ? err.message : String(err) }) }); }
      return;
    }
    const name = pk.name || 'library sound';
    this.sndUpd((d) => {
      d.up[slot] = { name, wav: pk.url, pcm: rd.pcm, loop: false };
      d.slots[slot] = 'upload';
    });
    let kb = 0; try { kb = window.WatchEngine.assetBytesOf(pk.url).length; } catch (e) { kb = Math.round(String(pk.url).length * 0.75); }
    const secs = rd.pcm.length / SE.SR;
    this.setState({ sndMsg: CW('clock.name-replace-value-s-valuex-kb-in', { name: name, replace: slot.replace(/_/g, ' '), value: secs.toFixed(2), valuex: (kb / 1024).toFixed(0) }) });
  }
  /* The beat of a recorded loop: the candidate rate whose period the onset envelope
   * repeats at most strongly. */
  sndBeatOf(x, SR) {
    const hop = 64, env = [];
    for (let i = 0; i + hop <= x.length; i += hop) { let s = 0; for (let j = i; j < i + hop; j++) s += x[j] * x[j]; env.push(Math.sqrt(s / hop)); }
    let best = 1, bestS = -Infinity;
    for (const r of window.SoundEngine.RATES) {
      const lag = Math.round(SR / r / hop);
      let s = 0, n = 0;
      for (let i = 0; i + lag < env.length; i++) { s += env[i] * env[i + lag]; n++; }
      s /= Math.max(1, n);
      if (s > bestS * 1.05) { bestS = s; best = r; }     // the slowest rate that explains it wins ties
    }
    return best;
  }

  async componentDidMount() {
    const p = {}; this.KEYS.forEach((k) => { if (this.props && this.props[k] != null) p[k] = this.props[k]; });
    if (Object.keys(p).length) this.setState({ cfg: p });
    window.__assetDirty = () => { if (this.ready) this.artDirty(); };
    // Escape on the stage deselects. Bound on the window rather than the canvas because
    // a canvas takes no focus: the key has to arrive whether the cursor is on the watch
    // or on the pane, and onKey ignores it while a field has it.
    this._onKey = (e) => { this.onKey(e); };
    window.addEventListener('keydown', this._onKey);
    // A hidden or occluded window freezes the task queue the movement render
    // loop yields through (MessageChannel), and the status line freezes at
    // "Rendering 1 / N" while `rendering` stays true forever — the hub window
    // bench note of 10/21. Say so on the way out; the loop resumes itself the
    // moment the window is visible again.
    this._vis = () => { if (document.hidden && this.rendering) this.setState({ status: CW('clock.movement-render-paused-this-window') }); };
    document.addEventListener('visibilitychange', this._vis);
    while (!window.WatchEngine || !window.DialRenderer || !window.DialRenderer._) await new Promise((r) => setTimeout(r, 50));
    // the art store this browser kept before 2026-11-04: dropped, so its megabytes stop eating the autosave's room
    try { window.localStorage.removeItem('wc.assets'); } catch (e) { /* no storage: nothing to drop */ }
    const fams = [CW('clock.700-31px-cormorant-garamond'), 'italic 600 30px "Cormorant Garamond"', CW('clock.600-40px-ibm-plex-sans'), CW('clock.500-21px-ibm-plex-sans'), 'italic 600 30px "IBM Plex Sans"', '700 31px "Jost"', '500 21px "Jost"', 'italic 600 30px "Jost"', CW('clock.700-31px-barlow-condensed'), CW('clock.500-21px-barlow-condensed'), 'italic 600 30px "Barlow Condensed"', CW('clock.700-31px-bodoni-moda'), CW('clock.500-21px-bodoni-moda'), 'italic 600 30px "Bodoni Moda"'];
    try { await Promise.race([Promise.all(fams.map((f) => document.fonts.load(f))), new Promise((r) => setTimeout(r, 4000))]); } catch (e) {}
    this.ready = true;
    // Under a hub, learn the loaded orb once so the Send note names it before the
    // first press. Guarded and swallowed: off-hub there is no hub to ask, and a
    // headless run has no fetch — either way the button's press-time read still works.
    this.buildMovement(); this.startTimer(); this.forceUpdate();
  }
  componentWillUnmount() { if (this._tick) this._tick.stop(); if (this._rmTimer) clearTimeout(this._rmTimer); if (this._onKey) window.removeEventListener('keydown', this._onKey); if (this._vis) document.removeEventListener('visibilitychange', this._vis); this.buildId = -1; }
  ensureFont(k) {
    this._fl = this._fl || {}; if (!k || this._fl[k]) return; this._fl[k] = 1;
    const n = WatchEngine.FONT_NAME(k); if (!n) return;
    Promise.race([Promise.all(['700 31px', '500 21px', 'italic 600 30px', '600 40px'].map((f) => document.fonts.load(f + ' "' + n + '"'))), new Promise((r) => setTimeout(r, 5000))])
      .catch(() => {}).then(() => { this.faces = {}; this._fk = null; this._tk = null; this.forceUpdate(); });
  }
  componentDidUpdate() {
    // A selection armed a scroll target in onDown; the rows it names only exist once
    // this commit has bound them, so this is the first place the jump can be honoured.
    if (this._scrollTo) { const a = this._scrollTo; this._scrollTo = null; this.scrollToAnchor(a); }
    if (!this.ready) return;
    this.selectSomething();
    const D0 = this.design(); D0.comps.flatMap((c) => [c.font, c.wfont, ...(c.scale ? [c.scale.font, c.scale.font12, c.scale.fontQ] : [])]).forEach((k) => this.ensureFont(k));
    if (this._mk !== this.mvKey() || (!this.rendering && this.gt.length && this.gt.length !== this.B)) {
      /* The second clause is the self-heal for a superseded build: buildMovement
       * stamps _mk at its start, so a discarded build can leave the key matching
       * while the frames on screen still belong to the old bank. Without this the
       * mismatch hides from both branches and the timer's length guard strands
       * the movement. */
      this.buildGate();
    } else if (this._artKey !== this.artKey()) {
      /* Dial-only change: the base frames still describe the train exactly, and
       * only what the dial hides has moved. Re-price the rows against the cached
       * frames -- remeasureRows advances _artKey itself. Re-rendering the train
       * for a skeleton slider is what flickered. If the cache no longer matches
       * the tempo the frames must be re-rendered, and the key is only allowed to
       * move once the new number is priced: advancing it early would strand the
       * cap on a stale row count, because budget() holds the tempo for an art key
       * it has never priced rather than trust the pairing. */
      const st = this.remeasureSoon();
      if (st === 'stale') this.buildGate();                       // frames must be re-rendered
      /* Closing the dial can buy the tempo back, and the matching bank has to
       * re-render in this SAME commit -- leaving it shows one rate while the
       * frames on screen belong to another. A 'pending' trailing price re-checks
       * this on landing, in its own commit. */
      else if (st === 'priced' && this._mk !== this.mvKey()) this.buildGate();
    }
    this.liveSoon();   // §49.15: the plans, priced live once the dial settles
    /* The escapement cannot beat 4 times a second at a tempo that paints fewer
     * than 12 frames a second -- it just aliases. The chips hide the option, and
     * this drops a selection made while the dial was tighter. Reading this.F here
     * is safe (not inside a budget build) and the write is monotone -- balance
     * only falls to 2, so the precondition cannot return and re-fire. */
    if (this._mk === this.mvKey() && +this.cfg().balance > 2 && this.F < 12) this.setCfg('balance', '2');
    /* design/preview-rates §4: restart whenever either rate of the pair moves, so a re-price
     * or a split landing mid-drag retargets the clocks on that same commit. _poseMs and the
     * frame survive the restart; only the accumulators re-zero, so motion jumps to nothing. */
    const tp = this._ratePair();
    if (this._lastSlow !== this.state.slow || this._lastF !== tp.hands || this._lastG !== tp.gears) this.startTimer();
    const fk = this.faceKey(this.state.dial) + this.state.timeMode;
    if (fk !== this._fk) { this._fk = fk; this._poseMs = null; this.drawLayers(); this.drawHandOpts(); this.drawArtThumbs(); }
    const ck = JSON.stringify([this.opts(), this.state.dial, !!this.gt[0]]);
    if (ck !== this._ck && this.gt[0] && !this.drag) { this._ck = ck; this.caseThumbs(); }
    // v1.9.8: the Glass picker's tiles follow the watch, the crystal, the photo and the stock
    const gk = this.state.tab === 'glass' ? JSON.stringify([this.opts(), this.design(), !!this.gt[0], this._fk]) : '';
    if (gk && gk !== this._gk && this.gt[0] && !this.drag) { this._gk = gk; this.glassPickThumbs(); }
    const tk = JSON.stringify([this.opts(), this.state.designs, !!this.gt[0]]);
    if (tk !== this._tk && this.gt[0] && !this.drag) { this._tk = tk; this.dialThumbs(); }
    if (this._tab !== this.state.tab + '|' + this.state.sel) { this._tab = this.state.tab + '|' + this.state.sel; this.drawHandOpts(); this.drawArtThumbs(); }
    this.drawMain();
  }
  startTimer() {
    if (this._tick) this._tick.stop();
    const p = this._ratePair(), master = Math.max(p.hands, p.gears);
    this._lastSlow = this.state.slow; this._lastF = p.hands; this._lastG = p.gears;
    this._hAcc = 0; this._gAcc = 0;   // Bresenham phase: zeroed on (re)start only
    /* Pace the preview at what the glass will hold, not at the tier the bank
     * can pay: a sweep over live sealed plates ships still and re-composites
     * its hands at the device pace, and a preview that floats at 15 sells a
     * motion the orb never shows. Banked and clear dials keep the tier. The
     * frame clock is the OS's (theme@1/preview). design/preview-rates §3: one
     * ticker at max(hands, gears), and integer beat accumulators say which
     * pose moved on each beat — two clocks, one canvas, one draw per beat.
     * gears === hands reduces to today's single clock, beat for beat. */
    this._tick = window.OrbTheme.ticker(master, this.state.slow, () => {
      let hStep = false, gStep = false;
      this._hAcc += p.hands; if (this._hAcc >= master) { this._hAcc -= master; hStep = true; }
      this._gAcc += p.gears; if (this._gAcc >= master) { this._gAcc -= master; gStep = true; }
      if (hStep) this._poseMs = this.quantize(this.stageNow());   // E6 freeze respected: stageNow is frozen when paused
      /* The review's Q1 (2026-11-29, binding): paused, the train still turns at its own
       * rate, as on the orb — a bake in progress and a dial with no bank on show hold the
       * gate today already keeps. The one stillness that stops the bank is the paused
       * PHOTOGRAPH (§4: a still pose stops repainting). The frame advance rides
       * componentDidUpdate's drawMain; a beat that moved no pose and no frame draws nothing. */
      if (gStep && !this.rendering && this.gt.length === this.B && (this.state.playing || this.state.timeMode !== 'pose')) {
        this.setState((s) => ({ frame: (s.frame + 1) % this.B }));
      } else if (this._drawnMs == null || this.poseNow().getTime() !== this._drawnMs || this._drawnFrame !== this.state.frame) this.drawMain();
    });
  }
  /* Alpha of the layers that sit ABOVE the bg delta bank and never change during
   * a tick: the dial (SEALED over the date/moon apertures), the glass, the outer
   * ring. Those are the only layers that may excuse a row cull (bake_clock.py's
   * --bg-occlude). The dial is the fc.dialSealed canvas, not fc.dial: a dial-hosted
   * window or moon is an opaque data disc composited over its own aperture every
   * day, so the geartrain under it never reaches the panel and must not be priced
   * -- and the shipped layer, so the bake's opaque static1, seals it the same way.
   * A genuine skeleton opening keeps its hole (seal is never set on an 'opening'),
   * so an exposed train is still charged. The complication VALUE and the subdial
   * scales change when the date rolls and the hands are movers that lift off a
   * texel later, so they are not occluders. A design drawn through the inset lens
   * (fc.inset < 1) composites its statics through a scaled sub-canvas that flat()
   * does not reproduce, so the cull is skipped there rather than applied in the
   * wrong space: an all-zero alpha mask culls nothing and the row count falls back
   * to the old honest number. */
  occlMask() {
    const fc = this.face(), k = (fc && (fc.inset || 1) * (fc.dynK || 1)) || 1;
    /* The '|noface' tail matters: a mask built while the face is still missing is
     * all zeros, and caching it under the dial's own key would keep culling nothing
     * for the rest of the session after the dial finally arrives -- the row count
     * would then charge for a train the closed dial plainly hides. */
    const ck = this.faceKey(this.state.dial) + '|i' + k + (fc ? '' : '|noface');
    if (this._occKey === ck) return this._occ;
    const N = 466 * 466, occ = new Uint8Array(N);   // 1 = a single layer covers alone
    if (fc && k === 1) {
      const c = document.createElement('canvas'); c.width = c.height = 466;
      const g = c.getContext('2d');
      // Compositing the three and testing the RESULT's alpha would be wrong: 200
      // over 200 over 200 lands on 255, yet the panel still blends through every
      // one of those texels, so the row is not free. bg_occluder demands one layer
      // cover the texel BY ITSELF, so each layer is read back on its own and the
      // verdicts are OR'd. fc.dialSealed (not fc.dial) seals the date/moon apertures.
      [fc.dialSealed, fc.glass, fc.outer].forEach((L) => {
        if (!L) return;
        g.setTransform(1, 0, 0, 1, 0, 0); g.globalCompositeOperation = 'source-over';
        g.clearRect(0, 0, 466, 466); g.drawImage(L, 0, 0);
        const d = g.getImageData(0, 0, 466, 466).data;
        for (let t = 0, p = 3; t < N; t++, p += 4) if (d[p] >= 255) occ[t] = 1;
      });
    }
    let ncov = 0; for (let t = 0; t < N; t++) ncov += occ[t];
    this._occ = occ; this._occKey = ck; this._occCover = ncov;
    return this._occ;
  }
  /* The build gate, shared by both triggers in componentDidUpdate. budget()
   * lowering the export fps is the one mvKey field the build itself can move:
   * rows grow as the tempo drops, so the tier only ever walks down (_ftier) and
   * settles within a pass or two. This counter is the seatbelt that keeps a
   * pathological dial from rebuilding the movement forever.
   * The window opens per WANTED rate, not per art: tick is absent from artKey,
   * so a 4/s -> sweep -> 4/s round trip asks three or four legitimate rebuilds of
   * one unchanged art signature -- counted against a per-art budget of three, the
   * last flip never builds, gt.length no longer equals the bank B, and the frame
   * timer's guard freezes the movement on screen forever. A baked plan (§49.15) is a wanted
   * rate too: its re-time is one more legitimate rebuild, and it opens its own window. */
  buildGate() {
    const pl = this.budget().plan;
    const ak = this.artKey() + '|' + this.cfg().tick + (pl && window.GorbBake ? '|' + GorbBake.planKey4(pl) : '');
    if (ak !== this._bk) { this._bk = ak; this._bp = 0; }
    if (this._bp < 5) { this._bp++; this.buildMovement(); }
  }
  async buildMovement() {
    const id = (this.buildId = (this.buildId || 0) + 1);
    /* E6: a build is in flight from here, though it stamps the key now and only says
     * `rendering` after its first wait: settled3() reads this, so a bake never takes the
     * old frames for the new movement in that window (a playing watch slows the build, and
     * the bake then refused "rebuilt itself mid-bake" where a paused one got through) */
    this._bmPending = id;
    this._mk = this.mvKey(); this._artKey = this.artKey();
    await new Promise((r) => setTimeout(r, 30));
    if (id !== this.buildId) return;
    const F = this.F, B = this.B, M = WatchEngine.movement(this.opts());
    /* Snapshot the movement signature the instant the art is built: the render
     * loop below awaits between frames, and a slider move in that window would
     * otherwise key these frames under a signature they were not rendered for.
     * Keyed to the art actually measured, stale stats simply fail the mvKey()
     * check in componentDidUpdate and the movement rebuilds -- self-correcting. */
    const mvk = this.mvKey(1);
    const start = Math.min(this.state.frame, B - 1), order = Array.from({ length: B }, (_, i) => (start + i) % B);
    const ng = new Array(B);
    this.base = M; this.rendering = true;
    this.setState({ seam: CW('clock.rendering-movement'), status: CW('clock.rendering-1-b', { b: B }), frame: start });
    for (let k = 0; k < B; k++) {
      if (id !== this.buildId) return;
      const f = order[k], r = M.render(f);
      ng[f] = r.gt; this.gt[f] = r.gt;
      if (k === 0) { this.gt.length = B; this.drawMain(); this.drawLayers(); }
      if (k % 2 === 1 || k === B - 1) this.setState({ status: CW('clock.rendering-k-b', { k: k + 1, b: B }) });
      await new Promise((r) => { const ch = new MessageChannel(); ch.port1.onmessage = () => r(); ch.port2.postMessage(0); });
    }
    if (id !== this.buildId) return;
    this.gt = ng; this.rendering = false; if (this._bmPending === id) this._bmPending = 0;
    const end = M.render(B), a = this.scr(), b = document.createElement('canvas'); b.width = b.height = 466;
    const flat = (c, m, g, noCage) => { const x = c.getContext('2d'); x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, 466, 466); x.drawImage(m, 0, 0); x.drawImage(g, 0, 0); if (g.cage && !noCage) x.drawImage(g.cage, 0, 0); return x.getImageData(0, 0, 466, 466).data; };
    const da = flat(a, M.plate, ng[0]), db = flat(b, M.plate, end.gt);
    let max = 0, n = 0;
    for (let i = 0; i < da.length; i += 4) { const d = Math.max(Math.abs(da[i] - db[i]), Math.abs(da[i + 1] - db[i + 1]), Math.abs(da[i + 2] - db[i + 2])); if (d > max) max = d; if (d > 2) n++; }
    const seam = (n === 0 ? CW('clock.seam-check-frame-b-vs-1-identical', { b: B + 1 }) : (n < 50 ? CW('clock.seam-check-seamless-n-px-rounding', { n: n }) : CW('clock.seam-check-n-px-differ-max-max', { n: n, max: max })));
    /* Device budget: rows that change between consecutive BASE frames. For a
     * carriage kit baseImgs() also composites the cage through a full minute
     * orbit (flatCar), so the carriage's swept rows enter this price and the
     * occluder cull drops whatever the dial seals -- an exposed carriage costs
     * rows, a sealed one costs none. The bg delta bank pushes exactly these
     * rows every tick, so the worst consecutive pair is the tick the flush fits. */
    let bgRows = 0;
    /* Read the dial and the occluder off the SAME commit as the price, and key
     * the number on the movement signature the frames were rendered for (mvk). */
    const occ = this.occlMask(), ak = this.artKey(), occk = this._occKey;
    try { bgRows = this.rowPrice(this.baseImgs(flat, M, ng, B, mvk), occ); }
    catch (e) { bgRows = -1; }
    if (bgRows >= 0) { this._artKey = ak; this.budgetStats = { mv: mvk, ak: ak, f: F, rows: bgRows, diag: this._rpDiag, occ: occk }; }
    else this.budgetStats = null;
    this._tk = null; this._ck = null;
    this.setState({ seam, status: '' });
    this.drawLayers();
  }
  /* The flattened base frames (plate + geartrain, no cage) the row diff runs
   * on, kept between builds. They depend on the movement art and the tempo only
   * -- the dial never touches them -- so a skeleton-slider move re-prices the
   * rows against these instead of re-rendering every frame, which is what the
   * flicker was. The caller passes the signature its frames were rendered for
   * (mvKey(1): the movement minus the export frame count, since a cap change
   * alone must not throw the cache away), never a live mvKey(). */
  isCarriage(ng) { const g = ng || this.gt; return !!(this.base && this.base.cageAt && g && g[0] && g[0].cage); }
  biKey(mvk, B, ng) { return mvk + '|' + B + (this.isCarriage(ng) ? '|car' : ''); }
  baseImgs(flat, M, ng, B, mvk) {
    /* Carriage kits price the carriage too: flatten the cage through a FULL
     * minute orbit, so the union of consecutive frames marks every device row
     * the carriage ever sweeps. The occluder cull in rowPrice() then drops the
     * rows the dial, glass and bezel cover -- an exposed carriage costs rows,
     * one opened ring at a time, and one sealed behind an opaque dial costs
     * none. Rotating the whole way round (not one tick's step) is deliberate:
     * it makes the bound independent of where in the minute the tick lands, and
     * rowPrice wants an upper bound that never underestimates. */
    const car = this.isCarriage(ng);
    const k = this.biKey(mvk, B, ng);
    if (this._bi && this._biKey === k && this._bi.length === B) return this._bi;
    const imgs = [];
    for (let f = 0; f < B; f++) { const cv = document.createElement('canvas'); cv.width = cv.height = 466; imgs.push(car ? this.flatCar(cv, M.plate, ng[f], (f / B) * Math.PI * 2) : flat(cv, M.plate, ng[f], true)); }
    this._bi = imgs; this._biKey = k;
    return imgs;
  }
  /* Plate + geartrain + the cage bitmap rotated th about the carriage staff.
   * Same composite drawCage() does on the panel, minus the live seconds angle:
   * the sweep across frames f=0..B-1 IS the orbit for pricing purposes. */
  flatCar(c, m, g, th) {
    const x = c.getContext('2d'); x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, 466, 466);
    x.drawImage(m, 0, 0); x.drawImage(g, 0, 0);
    if (g.cage && this.base.cageAt) { const a = this.base.cageAt; x.save(); x.translate(a[0], a[1]); x.rotate(th); x.translate(-a[0], -a[1]); x.drawImage(g.cage, 0, 0); x.restore(); }
    return x.getImageData(0, 0, 466, 466).data;
  }
  /* Widest per-tick DMA'd row count over the bank, as the packer counts it.
   * A texel the layers in occlMask() cover at alpha 255 is dropped: the commit
   * hook paints that layer back over any row it rebuilds, so the pixel can never
   * reach the panel and the row must not be paid for (bake_clock.py's
   * --bg-occlude applies the identical cull at bake time, which is the gate).
   * Rows are then taken off the 16 px tile grid _pack_mask uses, and a frame
   * whose tiles cover >0.62 of the page is the packer's full-page collapse.
   * This is an UPPER bound on what the bank pushes: the composer cannot know
   * which statics the bake folds into the bank with --matte auto, and a folded
   * static paints the same pixels in every frame, so those rows never differ and
   * disappear from the bank anyway (measured on the synthetic closed dial: 432
   * uncullled, 64 here, fewer still once the dial folds). A bound that is never
   * underestimates is the only kind that cannot choose an fps the flush misses. */
  rowPrice(imgs, occ) {
    const n = imgs.length;                            // the BANK, not the tempo
    let worst = 0;
    /* Where the worst tick's rows sit, kept for the Movement readout. A solid dial
     * priced at a handful of rows is the signature of a sliver -- a tile row or two
     * surviving the cull -- and the bands name them instead of leaving it to guess. */
    this._rpDiag = { rows: 0, texels: 0, bands: [], rmin: 0, rmax: 0, cover: this._occCover };
    for (let f = 0; f < n; f++) {
      const p = imgs[f], q = imgs[(f + 1) % n], tm = new Uint8Array(30 * 30);
      let ch = 0, rmin = 999, rmax = 0;
      for (let y = 0; y < 466; y++) {
        const o = y * 466 * 4, ro = y * 466;
        for (let x = 0; x < 466; x++) {
          const i = o + x * 4;
          if (occ[ro + x]) continue;        // one static covers it alone at a=255
          if (Math.abs(p[i] - q[i]) > 2 || Math.abs(p[i + 1] - q[i + 1]) > 2 || Math.abs(p[i + 2] - q[i + 2]) > 2) { const t = (y >> 4) * 30 + (x >> 4); if (!tm[t]) { tm[t] = 1; ch++; const rr = Math.hypot(x - 233, y - 233); if (rr < rmin) rmin = rr; if (rr > rmax) rmax = rr; } }
        }
      }
      let nt = 0; for (let k = 0; k < tm.length; k++) nt += tm[k];
      let c, bands = null;
      if (nt / tm.length > 0.62) c = 466;
      else { c = 0; for (let ty = 0; ty < 30; ty++) { let a = 0; for (let tx = 0; tx < 30; tx++) a |= tm[ty * 30 + tx]; if (a) { c += Math.min(16, 466 - ty * 16); (bands || (bands = [])).push(ty); } } }
      if (c > worst) { worst = c; this._rpDiag = { rows: c, texels: ch, bands: bands || [], rmin: ch ? Math.round(rmin) : 0, rmax: ch ? Math.round(rmax) : 0, cover: this._occCover }; }
    }
    return worst;
  }
  /* Throttled front door to remeasureRows. A skeleton slider fires one React
   * commit per mousemove, and a price costs one getImageData plus a diff of
   * every exported frame -- running that inline would make the exact control
   * that flickered feel laggy. The wait is safe only because budget() quotes the
   * delivered tempo for an art key it has not priced: the number on screen stays
   * truthful while the trailing price is in flight, and it corrects itself when
   * the pointer settles. 'stale' means the cache does not describe the tempo, so
   * the frames themselves have to be re-rendered -- never deferred. */
  remeasureSoon() {
    if (this._rmTimer) return 'pending';
    const now = performance.now();
    if (now - (this._rmAt || 0) < 120) {
      this._rmTimer = setTimeout(() => {
        this._rmTimer = 0; this._rmAt = performance.now();
        if (!this.remeasureRows()) { this.buildGate(); return; }
        // The tempo may have just been earned back: the bank has to follow in this
        // same pass, or the readout quotes a rate the frame bank does not hold.
        if (this._mk !== this.mvKey()) this.buildGate();
        this.forceUpdate();                      // republish the readout with the new rows
      }, 120 - (now - (this._rmAt || 0)));
      return 'pending';
    }
    this._rmAt = now;
    return this.remeasureRows() ? 'priced' : 'stale';
  }
  /* Re-price the rows after a dial-only change: the cached frames still describe
   * the art, only the occlusion moved. Cheap enough to run from componentDidUpdate
   * -- one getImageData + a diff, no gear re-render. Advances _artKey itself, so
   * the caller never has to guess whether the number it is quoting is the current
   * one. Returns false when the cache does not describe the tempo being priced,
   * which means the frames themselves must be re-rendered. */
  remeasureRows() {
    const F = this.F, B = this.B;
    if (!this._bi || this._bi.length !== B || this._biKey !== this.biKey(this.mvKey(1), B)) return false;
    const occ = this.occlMask(), ak = this.artKey(), occk = this._occKey;
    try {
      const r = this.rowPrice(this._bi, occ);
      this.budgetStats = { mv: this.mvKey(1), ak: ak, f: F, rows: r, diag: this._rpDiag, occ: occk };
      this._artKey = ak;
      return true;
    } catch (e) { return false; }
  }
  /* v1.9.5 (owner): "when the geartrain is selected the dial and wheel layers fade to a 50% or
   * less opacity so we can see through it to see the gear train selection behind them". While the
   * geartrain, or the clock insides (the same plate under it), is the selection, the stage draws
   * every part above the plate at SEE_TRAIN; the design, the bake, the Panel view and undo never
   * see it, and the next selection draws at full strength again. The Panel and Compare views show
   * the baked look, so they are left as they are. */
  SEE_TRAIN = 0.45;
  seeTrain() {
    const s = this.state;
    if (s.selKind !== 'move' || (s.sel !== 'geartrain' && s.sel !== 'movement')) return 0;
    if (s.render === 'panel' || s.render === 'compare') return 0;
    return this.SEE_TRAIN;
  }
  drawMain() {
    /* design/preview-rates §3: the stage poses at the quantized preview time; §4's stillness
     * keys on the pair this call pictures, so a beat that moved neither pose nor frame can
     * skip the repaint. Bake and export compose with their own dates and never read this. */
    const d = this.poseNow(), f = this.state.frame;
    this._drawnMs = d.getTime(); this._drawnFrame = f;
    const c = this.mainRef.current, fc = this.viewFace(); if (!c || !fc) return;
    const gt = this.gt[f] || this.gt.find(Boolean), x = c.getContext('2d');
    const see = this.seeTrain();
    WatchEngine.compose(x, this.base, gt, fc, d, see ? { ...this.state.hidden, seeTrain: see } : this.state.hidden);
    if (+this.cfg().wb !== 6500) WatchEngine.wb(c, +this.cfg().wb);
    if (this.state.render === 'panel' || this.state.render === 'compare') this.drawPanel(c, x, gt, fc, d);
    const o = this.state.sel && this.state.tab === 'comps' && fc.outline(this.state.sel), k = ((fc.inset || 1) * (fc.dynK || 1));
    if (o) {
      x.save(); x.setLineDash([5, 4]); x.lineWidth = 1.5; x.strokeStyle = 'rgba(88,166,255,.95)'; x.shadowColor = 'rgba(0,0,0,.8)'; x.shadowBlur = 3;
      x.beginPath(); x.arc(233 + (o.x - 233) * k, 233 + (o.y - 233) * k, (o.r + 3) * k, 0, Math.PI * 2); x.stroke(); x.restore();
    }
    if (this.guideOn()) this.drawGuide(x, fc, d, k);
    if (this.drag && this.drag.kind === 'comp') this.drawSnap(x, fc, k);
    const s = d.getSeconds();
    if (s !== this._sec) { this._sec = s; this.drawLayer('hands'); if (this.base && this.base.cageAt) this.drawLayer('geartrain'); }
  }
  /* The stack panel's rows (D43 P4). Arrows are pre-checked against the rules, so a dim
   * arrow already says, on hover, which rule keeps that layer where it is. */
  stackVals() {
    const S = window.OrbStack, inp = this.stackInput(), s = this.state, d = this.design() || {};
    const off = { stackRows: [], stackWarns: [], stackCap: '', stackCapShort: '', mechCls: '', warnCount: '', stackCapFg: 'var(--mut)', mech: { bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--mut)' }, toggleMech: () => this.upd((dd) => { if (dd.mechanical) delete dd.mechanical; else dd.mechanical = 1; }) };
    if (!S || !inp) return off;
    const items = S.build(inp), warns = d.mechanical ? S.warnings(inp) : [], rc = S.rowCount(inp);
    let liftCov = null;   // null: the pace model could not price this design, so say nothing
    if (items.some((x) => x.lifted)) { try { const b = this.budget(); liftCov = (b && b.dev && b.dev.liftCov) || null; } catch (e) { liftCov = null; } }
    const warnOf = {}; warns.forEach((w) => { warnOf[w.id] = (warnOf[w.id] ? warnOf[w.id] + ' · ' : '') + w.text; });
    const HEAD = { crystal: CW('clock.crystal-pinned-on-top'), rows: CW('clock.layers'), plate: CW('clock.plate-pinned-at-the-bottom') };
    const selId = s.selKind === 'hand' ? 'hand:' + s.sel : s.selKind === 'comp' ? 'comp:' + s.sel : s.selKind === 'dial' ? 'dial' : s.selKind === 'move' ? s.sel : null;
    /* The rows are laid out by the OS's layers panel (studio@1 layerRows, theme-editor-kit-plan
     * K7): bands, the indent under a host, the selection, the arrows, the eye, the tooltip. What
     * each layer is stays the clock's: its icon and note, which eye it has (a hand, a sub-dial
     * face, a disc, a cutout, an opening and a flare switch off on their own, hidden.ids; the
     * crystal, the dial, the train and the movement stay the switches they always were, D43
     * P5d.3d; an opening is cut through the dial, so its eye closes that hole, never the dial's
     * switch), and how it may move (stack.js's rules). */
    const ICON = { case: '◎', shine: '✧', glass: '◌', dial: '◯', subdial: '◷', disc: '◐', flare: 'A', opening: '◇', comp: '▭', hand: '╱', pointer: '╱', geartrain: '⚙', movement: '▦' };
    const own = (it) => it.ref != null && (it.kind === 'hand' || it.kind === 'pointer' || it.kind === 'subdial' || it.kind === 'disc' || it.kind === 'cutout' || it.kind === 'opening' || it.kind === 'flare');
    const ids0 = s.hidden.ids || {};
    const rows = window.OrbStudio.layerRows(items, {
      sel: selId, dragging: s.dragging, heads: HEAD,
      icon: (it) => ICON[it.kind] || '•',
      tag: (it) => ((it.lifted ? CW('clock.above-the-hands') : '')),
      // the engine's own name, grey, once the comp family's word for it differs (§3.4)
      etag: (it) => { const T = window.WatchEngine && window.WatchEngine.COMP_TYPES; return T && T[it.kind] && CW('comp.' + it.kind) !== T[it.kind] ? T[it.kind] : ''; },
      warn: (it) => warnOf[it.id] || '',
      note: (it) => (it.kind === 'hand' || it.kind === 'pointer' ? (it.shadow ? (it.lifted && liftCov ? CW('clock.badge-casts-a-shadow-value-valuex', { badge: it.badge, value: liftCov[it.ref] ? ' · ' + CW('clock.repainted-on-liftcov-of-sweep-ticks', { liftcov: Math.round(liftCov[it.ref] * 100) }) : ' · ' + CW('clock.clear-of-the-sweep'), valuex: warnOf[it.id] ? ' · ' + warnOf[it.id] : '' }) : CW('clock.badge-casts-a-shadow-value', { badge: it.badge, value: warnOf[it.id] ? ' · ' + warnOf[it.id] : '' })) : (it.lifted && liftCov ? CW('clock.badge-value-valuex', { badge: it.badge, value: liftCov[it.ref] ? ' · ' + CW('clock.repainted-on-liftcov-of-sweep-ticks', { liftcov: Math.round(liftCov[it.ref] * 100) }) : ' · ' + CW('clock.clear-of-the-sweep'), valuex: warnOf[it.id] ? ' · ' + warnOf[it.id] : '' }) : CW('clock.badge-value', { badge: it.badge, value: warnOf[it.id] ? ' · ' + warnOf[it.id] : '' }))) : (it.lifted && liftCov ? (liftCov[it.ref] ? CW('clock.badge-repainted-on-liftcov-of-sweep', { badge: it.badge, liftcov: Math.round(liftCov[it.ref] * 100), value: warnOf[it.id] ? ' · ' + warnOf[it.id] : '' }) : CW('clock.badge-clear-of-the-sweep-value', { badge: it.badge, value: warnOf[it.id] ? ' · ' + warnOf[it.id] : '' })) : (warnOf[it.id] ? CW('clock.badge-warnof', { badge: it.badge, warnof: warnOf[it.id] }) : CW('clock.badge', { badge: it.badge })))),
      hidden: (it) => (own(it) ? !!ids0[it.ref] || !!s.hidden[it.hide] : !!s.hidden[it.hide]),
      move: (id, dir) => S.move(inp, id, dir),
      onMove: (id, dir) => this.stackMove(id, dir),
      pick: (it) => this.stackPick(it),
      eyeTip: (it) => ((own(it) ? (it.kind === 'subdial' ? CW('clock.show-or-hide-label-on-the-stage-its', { label: it.label }) : (it.kind === 'cutout' || it.kind === 'opening' ? CW('clock.show-or-hide-label-on-the-stage-the', { label: it.label }) : (it.kind === 'disc' ? CW('clock.show-or-hide-label-on-the-stage-disc', { label: it.label }) : it.kind === 'hand' || it.kind === 'pointer' ? CW('clock.show-or-hide-label-on-the-stage-hand', { label: it.label }) : CW('clock.show-or-hide-label-on-the-stage', { label: it.label })))) : CW('clock.show-or-hide-value-on-the-stage-a', { value: { hands: CW('clock.every-hand'), subdials: CW('clock.every-sub-dial'), complications: CW('clock.every-disc'), dial: CW('clock.the-dial-the-wheels-under-it-then'), geartrain: CW('clock.the-geartrain'), movement: CW('clock.the-movement-2'), glass: CW('clock.the-glass'), outer: it.id === 'shine' ? CW('clock.the-case-and-its-outer-shine') : CW('clock.the-case') }[it.hide] || CW('clock.this-layer') }))),
      toggleEye: (it) => this.setState((st) => {
        if (!own(it)) return { hidden: { ...st.hidden, [it.hide]: !st.hidden[it.hide] } };
        const ids = { ...(st.hidden.ids || {}) }; if (ids[it.ref]) delete ids[it.ref]; else ids[it.ref] = 1;
        return { hidden: { ...st.hidden, ids } };
      }),
      drag: {
        start: (it, e) => { this._dragRow = it.id; try { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', it.id); } catch (err) { /* headless */ } this.setState({ dragging: it.id }); },
        over: (e, it) => this.stackHover(e, it),
        drop: (it) => this.stackDrop(it.id),
        end: () => this.stackDragEnd(),
      },
    });
    // D43 P5d: the drop gap -- where the dragged layer lands, or the rule that refuses it
    const at = s.dropAt;
    if (at && !at.same && this._dragRow) {
      const ti = items.findIndex((x) => x.id === at.target), di = items.findIndex((x) => x.id === this._dragRow);
      if (ti >= 0 && di >= 0) {
        const tgt = items[ti], dk = items[di].kind;
        // a face dropped below a face lands under that face's whole group; a hand dropped
        // below a face goes into it, at the top of its hands
        let ri = rows.findIndex((r) => r.isRow && r.id === at.target);
        if (at.where === 'below' && tgt.kind === 'subdial' && dk !== 'hand' && dk !== 'pointer')
          while (ri + 1 < rows.length && rows[ri + 1].isRow && rows[ri + 1].parent === at.target) ri++;
        const into = at.where === 'below' && tgt.kind === 'subdial' && (dk === 'hand' || dk === 'pointer');
        const gap = window.OrbStudio.layerGap({ ok: at.ok, indent: (tgt.parent || into) ? 14 : 0,
          label: (at.ok ? (into || tgt.kind === 'pointer' ? CW('clock.drop-here-on-label', { label: into ? tgt.label : (items.find((x) => x.id === tgt.parent) || {}).label || CW('clock.this-face') }) : CW('clock.drop-here')) : CW('clock.reason', { reason: at.reason })),
          drop: () => this.stackDrop(at.target) });
        if (ri >= 0) rows.splice(at.where === 'below' ? ri + 1 : ri, 0, gap);
      }
    }
    return { stackRows: rows, stackWarns: warns, stackCap: CW('clock.rows-of-cap-live-rows', { rows: rc.rows, cap: rc.cap }), stackCapFg: rc.over ? 'var(--danger)' : 'var(--mut)', mechTag: CW('clock.mechanical-note'),
      stackCapShort: rc.rows + ' / ' + rc.cap, stackMoving: CW('clock.rows-of-cap-moving', { rows: rc.rows, cap: rc.cap }), mechCls: d.mechanical ? 'on' : '', warnCount: (warns.length ? (warns.length === 1 ? CW('clock.warns-warning', { warns: warns.length }) : CW('clock.warns-warnings', { warns: warns.length })) : ''),
      mech: d.mechanical ? { bg: 'var(--prim)', bd: 'var(--prim)', fg: 'var(--prim-fg)' } : off.mech, toggleMech: off.toggleMech };
  }
  /* D43 §5.2: the Panel view. The stage is split the way the device stacks it (the plate
   * under the hands, the hands, the glass and case over them) and handed to the OS's panel
   * (theme@1/preview), which takes each layer to RGB565 the way the bake stores it and
   * blends them with the device's own mix_16_16. In Split the design pixels already on the
   * canvas keep the right of the wipe. */
  drawPanel(c, x, gt, fc, d) {
    const E = window.WatchEngine;
    if (!E || !E.composeLayers || !window.GorbBake || !window.GorbBake.panelPlate) return;
    const L = E.composeLayers(this.base, gt, fc, d, this.state.hidden);
    // balanced on the pixels read, as the bake balances them (wbPix): a canvas round trip
    // would premultiply a translucent layer and shift its colour by a step
    const px = (cv) => this.wbPix(cv.getContext('2d').getImageData(0, 0, 466, 466).data);
    // the live band bottom first: hand runs as truncated sprites, lifted sub-dial faces as
    // still rows (dithered, as the bake ships them) — D43 P4b; a turning wheel the bake
    // leaves undithered shows truncated through its cutouts (P2)
    window.OrbTheme.panel(x, {
      under: px(L.under), keep: this.plainWheelMask(fc, d),
      live: (L.live && L.live.length ? L.live : [{ canvas: L.hands, still: false }]).map((l) => ({ px: px(l.canvas), still: !!l.still })),
      top: px(L.top),
    }, { mode: this.state.render, wipe: this.state.wipe });
  }
  /* P2: the panel texels an undithered turning wheel shows through (its cutouts, or the whole
   * ring when exposed), as 1/0 per texel: those wheels flat-filled black then white, everything
   * else as itself, and the difference. Where they show depends only on the design, so the map
   * is kept until the design changes. */
  plainWheelMask(fc, d) {
    const G = window.GorbBake, D = this.design();
    if (!G || !G.wheelPlan3 || !fc || !('wheelFill' in fc)) return null;
    const ids = {}; G.wheelPlan3(D.comps || []).rows.forEach((r) => { if (!r.dither) ids[r.id] = 1; });
    if (!Object.keys(ids).length) return null;
    const key = JSON.stringify(D) + '|' + (fc.inset || 1) + '|' + (fc.dynK || 1);
    if (this._pwm && this._pwm.key === key) return this._pwm.mask;
    const hid = { hands: 1, glass: 1, outer: 1, cage: 1 }, pixOf = (c) => c.getContext('2d').getImageData(0, 0, 466, 466).data;
    let A, B;
    try { fc.wheelFillIds = ids; fc.wheelFill = '#000'; A = pixOf(this.frameCanvas(0, hid, d)); fc.wheelFill = '#fff'; B = pixOf(this.frameCanvas(0, hid, d)); }
    finally { fc.wheelFill = null; fc.wheelFillIds = null; }
    const mask = new Uint8Array(466 * 466);
    for (let p = 0; p < mask.length; p++) mask[p] = B[p * 4] - A[p * 4] > 127 ? 1 : 0;
    this._pwm = { key, mask };
    return mask;
  }
  guideOn() {
    const s = this.state;
    if (s.guide === 'off') return false;
    if (s.guide === 'on') return true;
    if (s.tab === 'case' && s.caseStyle === 'none') return true;   // the opening's gold ring is how the author sets where the glass ends
    return !!this.drag || s.selKind === 'dial' || s.selKind === 'hand';
  }
  /* Two ways out of the overlay, because they answer two different questions. Clearing
   * the selection is the one that matters: with the dial selected, EVERY pixel inside
   * the dial belongs to it, so "click somewhere empty" cannot deselect it -- there is no
   * empty pixel to click. Escape does it, and the button under the stage says so. The
   * guide toggle is the other half: it hides the overlay while the selection is kept,
   * for the author who wants to place by eye first and check the numbers after. */
  clearSel() { this.drag = null; this._clickAt = null; this._pend = this._pendArt = this._pendHand = null; this.setState({ sel: null, selKind: null, lookFrom: null }); }
  onKey(e) {
    // Ctrl+Z and Ctrl+Shift+Z are the host's (its history); the clock keeps Escape
    if (!e || e.key !== 'Escape') return false;
    const t = e.target || {}, tag = String(t.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'select' || tag === 'textarea') return false;   // Escape in a field is the field's business
    const s = this.state;
    if (s.calib) { this.setState({ calib: null, status: CW('clock.set-from-the-art-cancelled') }); return true; }
    if (!this.drag && s.sel == null && s.selKind == null && s.guide === 'auto') return false;
    this.drag = null; this._clickAt = null; this.setState({ sel: null, selKind: null, guide: 'auto' });
    return true;
  }
  cycleGuide() { this.setState({ guide: this.state.guide === 'auto' ? 'on' : this.state.guide === 'on' ? 'off' : 'auto' }); }
  /* The alignment overlay. It is on while it is answering the question being asked:
   * during a drag, while the dial art or a hand is selected (the two things positioned
   * by eye), and whenever the author pins it on. Otherwise a look at the watch stays a
   * look at the watch. Everything it draws comes out of the engine's own geometry --
   * fc.caseOpen, artBox, handAngle -- so the guide and the pixels cannot disagree.
   *
   * Two things are drawn here and they must never be confused, so they never share a
   * colour. The REFERENCE (the opening, the 15-degree spokes, the range rings, the
   * complication centres, the hub cross) is pinned to the WATCH: it is the fixed thing
   * an off-centre graphic gets walked onto, so it cannot be allowed to ride along with
   * the thing being moved. The PLACED ITEM (art frame, art centre, hand ghost) is drawn
   * in blue and does move, because it is the thing under the cursor. */
  drawGuide(x, fc, d, k) {
    const E = window.WatchEngine, D = this.design() || {}, TAU = Math.PI * 2;
    const px = (v) => 233 + (v - 233) * k;                       // dial space -> composited screen space
    const OP = fc.caseOpen == null ? 221.5 : fc.caseOpen;        // where the device's metal starts
    x.save(); x.shadowColor = 'rgba(0,0,0,.85)'; x.shadowBlur = 3;
    // The mask cuts here in panel space, so the ring is drawn there and not through the
    // face's own scale: asking the author to line art up to a ring the metal is not on
    // would be a guide that lies.
    x.lineWidth = 1; x.strokeStyle = 'rgba(88,166,255,.55)';
    x.beginPath(); x.arc(233, 233, OP, 0, TAU); x.stroke();
    x.setLineDash([3, 5]); x.lineWidth = 1; x.strokeStyle = 'rgba(88,166,255,.3)';
    for (let i = 0; i < 24; i++) {                               // 15 degree spokes, out of the hub: the dial's own grid, and the axis an off-centre print is set by
      const a = (i / 24) * TAU;
      x.beginPath(); x.moveTo(233, 233); x.lineTo(233 + Math.sin(a) * 216, 233 - Math.cos(a) * 216); x.stroke();
    }
    [0.25, 0.5, 0.75].forEach((f) => {                           // range rings, so radius is as readable as angle
      x.beginPath(); x.arc(233, 233, OP * f, 0, TAU); x.stroke();
    });
    if (this.state.selKind === 'dial' && fc.lay && fc.lay.G) {   // the centres the graphic is usually being aimed at
      Object.keys(fc.lay.G).forEach((id) => {
        const g = fc.lay.G[id]; if (!g || g.x == null) return;
        const gx = px(g.x), gy = px(g.y);
        x.beginPath(); x.moveTo(gx - 7, gy); x.lineTo(gx + 7, gy); x.moveTo(gx, gy - 7); x.lineTo(gx, gy + 7); x.stroke();
        x.beginPath(); x.arc(gx, gy, 3, 0, TAU); x.stroke();
      });
    }
    x.setLineDash([]); x.lineWidth = 1.5; x.strokeStyle = 'rgba(88,166,255,.95)';
    x.beginPath(); x.moveTo(220, 233); x.lineTo(246, 233); x.moveTo(233, 220); x.lineTo(233, 246); x.stroke();
    x.beginPath(); x.arc(233, 233, 3.5, 0, TAU); x.stroke();     // THE hub: fixed, and not the art's centre
    const slot = (this.state.selKind === 'dial' && ((this.drag && this.drag.kind === 'dial' && this.drag.slot) || this.artSlot())) || null;
    if (slot && D[slot + 'Art'] && E.artBox) {
      // The uploaded image is never eased in by the opening (see the engine's dynScale):
      // the aim box is drawn at the art's own scale, which is the case inset, not the
      // composited scale this overlay otherwise maps with.
      const kA = (fc.inset == null ? k : fc.inset) || 1;
      const pxa = (v) => 233 + (v - 233) * kA;
      const b = E.artBox(D[slot + 'Art'], { x: 233 + (+D[slot + 'X'] || 0), y: 233 + (+D[slot + 'Y'] || 0), w: D[slot + 'Size'] == null ? 442 : +D[slot + 'Size'], h: D[slot + 'Size'] == null ? 442 : +D[slot + 'Size'], fit: D[slot + 'Fit'] || 'cover', zoom: D[slot + 'Zoom'] == null ? 1 : +D[slot + 'Zoom'] });
      // The engine spins the art about its own centre (drawAsset's rot); the frame owes
      // the author the same turn about the same point, or the guide would lie about the crop.
      const rotA = (Math.round(+D[slot + 'Rot'] || 0) * Math.PI) / 180;
      const ox = pxa(233 + (+D[slot + 'X'] || 0)), oy = pxa(233 + (+D[slot + 'Y'] || 0));
      x.save();
      if (rotA) { x.translate(ox, oy); x.rotate(rotA); x.translate(-ox, -oy); }
      x.setLineDash([]); x.lineWidth = 1.25; x.strokeStyle = 'rgba(122,214,255,.9)';
      const L = pxa(b.x - b.w / 2), T = pxa(b.y - b.h / 2), W = b.w * kA, H = b.h * kA;
      x.strokeRect(L, T, W, H);
      x.lineWidth = 2.5; x.strokeStyle = 'rgba(122,214,255,1)';   // corner ticks: the box reads even over busy art
      [[0, 0, 1, 1], [W, 0, -1, 1], [0, H, 1, -1], [W, H, -1, -1]].forEach((q) => { x.beginPath(); x.moveTo(L + q[0], T + q[1]); x.lineTo(L + q[0] + 9 * q[2], T + q[1]); x.moveTo(L + q[0], T + q[1]); x.lineTo(L + q[0], T + q[1] + 9 * q[3]); x.stroke(); });
      x.setLineDash([3, 4]); x.lineWidth = 1; x.strokeStyle = 'rgba(122,214,255,.55)';
      x.beginPath(); x.moveTo(ox - 30, oy); x.lineTo(ox + 30, oy); x.moveTo(ox, oy - 30); x.lineTo(ox, oy + 30); x.stroke();
      x.beginPath(); x.arc(ox, oy, 3, 0, TAU); x.stroke();         // the art's own centre, which is NOT the hub
      x.restore();
    }
    if (this.state.selKind === 'hand') this.drawHandGhost(x, fc, d, k, px);
    x.restore();
  }
  /* The virtual hand: where the selected hand is, and where the arbour it turns about
   * sits. The dashed box is the sprite after its own turn AND the author's facing
   * correction; the cross is the pivot the device puts on the centre; the ring is how
   * far the ink sweeps, which is the box the device must dirty every tick; the ray is
   * the line the CLOCK says this hand indicates -- the data angle plus the tilt of the
   * subdial it rides on, and never the facing. That is deliberate: Facing is the author
   * swinging the picture under a standing sightline, so an art drawn across the movement
   * shows its tip on the ray exactly when the facing is right, and which slice of the
   * art lands on the ray is the slice that truly indicates. If the ray rode with the
   * facing too it would say "still perfect" at every wrong angle. */
  drawHandGhost(x, fc, d, k, px) {
    const E = window.WatchEngine, dr = this.drag;
    const hd = (fc.hands || []).find((q) => q.id === this.state.sel);
    if (!hd || !hd.sp) return;
    const ang = dr && dr.kind === 'hand' && dr.id === hd.id ? dr.ang : (E.handAngle ? E.handAngle(hd, d) : hd.turn(d) * Math.PI * 2);
    const sp = hd.sp, w = sp.c.width, h = sp.c.height;
    let reach = 0;
    [[-sp.px, -sp.py], [w - sp.px, -sp.py], [-sp.px, h - sp.py], [w - sp.px, h - sp.py]].forEach((q) => { reach = Math.max(reach, Math.hypot(q[0], q[1])); });
    x.save(); x.translate(px(hd.x), px(hd.y));
    x.setLineDash([3, 5]); x.lineWidth = 1; x.strokeStyle = 'rgba(88,166,255,.4)';
    x.beginPath(); x.arc(0, 0, reach * k, 0, Math.PI * 2); x.stroke();          // the sweep envelope
    x.rotate(ang); x.scale(k, k);
    x.setLineDash([4, 3]); x.lineWidth = 1.25 / k; x.strokeStyle = 'rgba(122,214,255,.95)';
    x.strokeRect(-sp.px, -sp.py, w, h);                                          // the sprite, turned
    x.save(); x.rotate(-(hd.artRot || 0));                                       // off the facing, back onto the time
    x.strokeStyle = 'rgba(88,166,255,.8)'; x.lineWidth = 1 / k;
    x.beginPath(); x.moveTo(0, 0); x.lineTo(0, -(reach - 6)); x.stroke();        // where it should read
    x.restore();
    x.strokeStyle = '#58a6ff'; x.lineWidth = 1.6 / k; x.setLineDash([]);         // the arbour itself
    x.beginPath(); x.moveTo(-7 / k, 0); x.lineTo(7 / k, 0); x.moveTo(0, -7 / k); x.lineTo(0, 7 / k); x.stroke();
    x.beginPath(); x.arc(0, 0, 3 / k, 0, Math.PI * 2); x.stroke();
    x.restore();
  }
  /* Screen -> dial space. Complications and hands are drawn through the composited scale
   * (inset x dynK), so clicks map back through it; the two art slots are not -- under "no
   * case" the opening moves every other pixel and leaves the author's image exactly where
   * they put it -- so art pans map back through the art's own scale (the case inset). */
  ptK(e, k) { const r = e.currentTarget.getBoundingClientRect(); const x = ((e.clientX - r.left) / r.width) * 466, y = ((e.clientY - r.top) / r.height) * 466; return [233 + (x - 233) / k, 233 + (y - 233) / k]; }
  pt(e) { const fc = this.face(); return this.ptK(e, ((fc && fc.inset) || 1) * ((fc && fc.dynK) || 1)); }
  ptArt(e) { const fc = this.face(); return this.ptK(e, (fc && fc.inset) || 1); }
  /* The art slot a drag on the dial pans: only the one the author switched on with its
   * "Drag the dial to pan this image" chip. Falling back to any slot that held art made
   * every click on an art dial a pan and every selection a jump to the art controls, so
   * the dial's other tools read as gone (owner, 2026-11-05). */
  artSlot() {
    const D = this.design() || {}, s = this.state.artSlot;
    return s && D[s + 'Art'] ? s : null;
  }
  /* Selecting is not only a highlight: the Editing Pane jumps to the pane that can
   * change what was grabbed, because a selected hand under the Dial tab is a tool that
   * cannot touch the thing under the cursor. Switching the tab is the half that was
   * missing: the Hands tab opens at its Default-style grid and the selected hand's own
   * row -- pivot fields, facing, sprite -- sits well below the fold, so the pane the
   * author arrived at still showed none of it. Each place that can be jumped to carries
   * a data-a anchor, and the target is decided here rather than in the DOM so the pair
   * can be checked against the anchors renderVals actually emits. */
  selTab = { comp: 'comps', dial: 'dial', hand: 'hands', move: 'move' };
  selStep = { comp: 'parts', dial: 'dial', hand: 'parts', move: 'movement' };
  scrollTargetFor(t) {
    if (!t) return null;
    const D = this.design() || {};
    if (t.kind === 'hand' || t.kind === 'comp') return t.id ? t.kind + '-' + t.id : null;
    // the plate backdrop's controls live on the Movement tab, so only the dial's own slot is a dial target
    if (t.kind === 'dial') { const p = this.artSlot(); return p && p !== 'bg' ? 'art-' + p : '#'; }
    // the geartrain opens at the top of the Movement tab, the clock insides at its Backdrop
    if (t.kind === 'move') return t.id === 'movement' ? 'move-backdrop' : '#';
    return null;
  }
  scrollTarget() { const s = this.state; return s.selKind ? this.scrollTargetFor({ kind: s.selKind, id: s.sel }) : null; }
  /* '#' means the top of the pane. The retry loop is not decoration: Declarative
   * Components rebinds the field list after this component's own commit, so the row can
   * legitimately not exist yet in the frame the selection landed. */
  scrollToAnchor(a, tries) {
    const pane = this.paneRef && this.paneRef.current;
    if (!pane || !a || typeof pane.querySelector !== 'function') return false;
    if (a === '#') { pane.scrollTop = 0; return true; }
    const el = pane.querySelector('[data-a="' + a.replace(/["\\]/g, '') + '"]');
    if (!el) { if ((tries || 0) < 8) setTimeout(() => this.scrollToAnchor(a, (tries || 0) + 1), 16); return false; }
    const pr = pane.getBoundingClientRect(), er = el.getBoundingClientRect();
    if (er.top - pr.top < 12 || er.bottom - pr.bottom > -24) { pane.scrollTop += (er.top - pr.top) - 12; return true; }
    return true;
  }
  /* D43 P5d.2, Set from the art: two clicks on the stage give a face or a hand its geometry
   * when the editor cannot read the scale (an uploaded dial, a print it does not draw).
   *   round: the zero mark, then a later mark -> where zero sits, and which way it runs;
   *   fan:   the lowest value, then the highest, going the way the face runs -> start, sweep;
   *   slider: the track's start, then its end -> length, angle, and the plate moved onto it.
   * A face takes the result as its own fields; a hand takes it as its overrides. */
  startCalib(target) {
    const first = (target.form === 'slider' ? CW('clock.where-the-track-starts-its-lowest') : (target.form === 'fan' ? CW('clock.where-the-scale-reads-its-lowest') : CW('clock.where-the-scale-reads-zero')));
    this.setState({ calib: Object.assign({ pts: [] }, target), status: CW('clock.set-from-the-art-click-first-esc', { first: first }) });
  }
  calibPoint(x, y) {
    const c = this.state.calib; if (!c) return;
    const pts = c.pts.concat([[x, y]]);
    if (pts.length < 2) {
      this.setState({ calib: Object.assign({}, c, { pts }), status: (c.form === 'slider' ? CW('clock.set-from-the-art-now-click-where-the') : (c.form === 'fan' ? CW('clock.set-from-the-art-now-click-where-it') : CW('clock.set-from-the-art-now-click-a-later'))) });
      return;
    }
    const fc = this.face(), D = this.design(), E = WatchEngine;
    // a face is read about its own centre and tilt; a hand about its own arbour (owner, 2026-11-05)
    const hand = c.kind === 'hand' ? this.handComp(c.id) : null, faceId = c.kind === 'face' ? c.id : null;
    const sG = faceId && fc ? fc.lay.subs.find((q) => q.id === faceId) : null, hd = hand && fc ? (fc.hands || []).find((h) => h.id === c.id) : null;
    const px = sG ? sG.x : hd ? hd.x : 233, py = sG ? sG.y : hd ? hd.y : 233, rot = sG ? ((sG.rot || 0) * 180) / Math.PI : 0;
    const ang = (q) => ((Math.atan2(q[0] - px, -(q[1] - py)) * 180) / Math.PI + 360) % 360;
    const [A, B] = pts, aA = ang(A), aB = ang(B), norm = (v) => Math.round(((v % 360) + 360) % 360);
    let patch = null, said = '';
    if (c.form === 'slider' && c.kind === 'face') {
      const sl = sG && sG.slide, L = Math.max(40, Math.round(Math.hypot(B[0] - A[0], B[1] - A[1])));
      const th = Math.atan2(B[1] - A[1], B[0] - A[0]), hh = sl ? sl.hh : 20, off = -hh * 0.32;
      // the slot sits `off` across the plate from its centre: put the plate where the clicked line is the slot
      const mx = (A[0] + B[0]) / 2 + Math.sin(th) * off, my = (A[1] + B[1]) / 2 - Math.cos(th) * off;
      const host = (D.comps.find((q) => q.id === faceId) || {}).host, hostG = host && host !== 'dial' ? fc.lay.subs.find((q) => q.id === host) : null;
      const hx = hostG ? hostG.x : 233, hy = hostG ? hostG.y : 233;
      patch = { slideLen: L, slideAngle: norm((th * 180) / Math.PI), angle: norm((Math.atan2(mx - hx, -(my - hy)) * 180) / Math.PI), dist: Math.round(Math.hypot(mx - hx, my - hy)) };
      said = CW('clock.l-px-at-slideangle', { l: L, slideangle: patch.slideAngle });
    } else if (c.form === 'fan') {
      const m = (hand && hand.motion) || {};
      const dirSign = (+m.span || 180) < 0 ? -1 : 1;
      const sweep = Math.max(20, Math.min(330, norm(dirSign * (aB - aA))));
      const start = norm(aA - rot);
      patch = { motion: Object.assign({}, m, { path: 'retrograde', start, span: dirSign * sweep }) };
      said = CW('clock.from-start-over-sweep', { start: start, sweep: sweep });
    } else {
      const delta = ((aB - aA + 540) % 360) - 180, dir = delta < 0 ? 'ccw' : 'cw';
      if (c.kind === 'face') { patch = { rot: norm(aA) }; said = CW('clock.tilted-to-norm', { norm: norm(aA) }); }
      else { patch = { start: norm(aA - rot), dir }; said = (dir === 'cw' ? CW('clock.zero-at-norm-clockwise', { norm: norm(aA - rot) }) : CW('clock.zero-at-norm-anticlockwise', { norm: norm(aA - rot) })); }
    }
    if (c.kind === 'face') this.setComp(c.id, patch); else this.setHand(c.id, patch);
    this.setState({ calib: null, status: CW('clock.set-from-the-art-said', { said: said }) });
    void E;
  }
  onDown(e) {
    const fc = this.face(); if (!fc) return;
    const d = this.poseNow(), [x, y] = this.pt(e);   // a click maps to the pose on the canvas (preview-rates §3)
    if (this.state.calib) { this.calibPoint(x, y); return; }
    if (this.state.pickKey) { const [ax, ay] = this.ptArt(e); this.pickSeeColour(this.state.pickKey, ax, ay); return; }
    /* Where several things overlap, a second click on the same spot steps down the
     * stack -- the layer picker every design tool has. Without it a 12 o'clock date
     * window is unreachable for the whole life of the seconds hand that sweeps it,
     * because that hand is drawn over it and so always wins the pixel.
     * A complication already picked on the Complications tab wins that pixel outright
     * on a fresh click: the author selected it on purpose, reached for it on the dial,
     * and means to drag IT, not the hand someone else drew on top of it. The same-spot
     * cycle still runs from wherever the pick landed, so nothing below stays hidden. */
    const stack = fc.pickAll ? fc.pickAll(x, y, d) : (function () { const id = fc.hit(x, y); return id ? [{ kind: 'comp', id }] : []; })();
    const last = this._clickAt;
    let i = 0;
    if (stack.length > 1 && last && Math.hypot(last.x - x, last.y - y) < 4) {
      const at = stack.findIndex((q) => q.kind === last.kind && q.id === last.id);
      if (at >= 0) i = (at + 1) % stack.length;
    } else if (stack.length > 1 && this.state.selKind === 'comp' && this.state.sel != null) {
      const at = stack.findIndex((q) => q.kind === 'comp' && String(q.id) === String(this.state.sel));
      if (at > 0) i = at;
    }
    const t = stack[i] || null;
    this._clickAt = t ? { x, y, kind: t.kind, id: t.id } : null;
    this._scrollTo = this.scrollTargetFor(t);
    const grab = () => { try { e.currentTarget.setPointerCapture(e.pointerId); } catch (err) {} };
    this.drag = null; this._snap = null;
    if (!t) return this.setState({ sel: null, selKind: null });
    const jump = { sel: t.id, selKind: t.kind, step: this.selStep[t.kind], tab: this.selTab[t.kind] };
    if (t.kind === 'hand') {
      const hd = (fc.hands || []).find((q) => q.id === t.id);
      // owner, 2026-11-05: a hand moves where it is dragged, like any part (its angle and
      // distance about the centre it is aligned to); its pivot snaps (E3, snapAt). Alt places it
      // freely (owner, 2026-11-26), so Shift+Alt-drag on an image-backed hand moves the arbour
      // within the picture instead; its pane's thumbnail does the same.
      const g = fc.lay.G[t.id];
      if (hd && !(hd.art && e.altKey && e.shiftKey) && g) { this.drag = { kind: 'comp', id: t.id, ox: x - g.x, oy: y - g.y }; this._snap = null; grab(); return this.setState(jump); }
      if (hd && hd.art) {
        const hc = this.handComp(hd.id) || {}, turn = hd.turn(d) * Math.PI * 2, sc = hd.sp.scale || 1;
        const given = hc.pivotX != null && hc.pivotY != null;
        this.drag = { kind: 'hand', id: hd.id, px: x, py: y, turn, ang: turn + (hd.rot || 0) + (hd.artRot || 0), k: sc, sx: given ? +hc.pivotX : hd.sp.px / sc, sy: given ? +hc.pivotY : hd.sp.py / sc };
      }
      grab(); return this.setState(jump);
    }
    if (t.kind === 'dial') {
      const p = this.artSlot();
      if (p) { const D = this.design() || {}; const [ax, ay] = this.ptArt(e); this.drag = { kind: 'dial', slot: p, px: ax, py: ay, sx: +D[p + 'X'] || 0, sy: +D[p + 'Y'] || 0 }; }
      grab(); return this.setState(jump);
    }
    const g = fc.lay.G[t.id];
    // E3: a sub-dial carries every hand pivoted at its centre (its own hands ride it already)
    if (g) this.drag = { kind: 'comp', id: t.id, ox: x - g.x, oy: y - g.y, carry: this.carriedBy(t.id, fc) };
    this._snap = null;
    grab(); this.setState(jump);
  }
  onMove(e) {
    const dr = this.drag; if (!dr) return;
    const fc = this.face(); if (!fc) return;
    const [x, y] = dr.kind === 'dial' ? this.ptArt(e) : this.pt(e);
    if (dr.kind === 'dial') {
      this._pendArt = { p: dr.slot, x: Math.round(dr.sx + (x - dr.px)), y: Math.round(dr.sy + (y - dr.py)) };
    } else if (dr.kind === 'hand') {
      /* p' = p - R(-θ)Δ / k. Grab the picture and the point of it that has to sit on
       * the arbour moves the other way; the hand's own turn is undone first, or
       * dragging a hand that reads at 6 would slide its pivot along the wrong axis.
       * The draw holds that angle for the drag (see drawLayer), so the geometry under
       * the cursor cannot rotate out from under it while the seconds sweep. */
      const dx = x - dr.px, dy = y - dr.py, c = Math.cos(-dr.ang), s = Math.sin(-dr.ang);
      this._pendHand = { id: dr.id, pivotX: +((dr.sx - (dx * c - dy * s) / dr.k).toFixed(1)), pivotY: +((dr.sy - (dx * s + dy * c) / dr.k).toFixed(1)) };
    } else {
      const g = fc.lay.G[dr.id]; if (!g) return;
      const c = this.design().comps.find((q) => q.id === dr.id);
      if (c && c.type === 'index') return;   // an index stands where its wheel reads: it moves with the wheel's Reads at
      /* E3 (owner, 2026-11-26): a hand's pivot snaps to the dial's centre, a sub-dial's centre or
       * another hand's pivot; a sub-dial's centre snaps to a hand's pivot or the dial's centre. Alt
       * places it freely. A snapped place is exact (no half-pixel rounding), so the pivots meet. */
      const nx = x - dr.ox, ny = y - dr.oy, snap = c && !e.altKey ? this.snapAt(c, nx, ny, fc, dr.carry) : null;
      const wasSnap = this._snap, wasFree = this._snapFree;
      this._snap = snap; this._snapFree = !!(c && e.altKey && (c.type === 'hand' || c.type === 'subdial'));
      if (snap && (!wasSnap || wasSnap.key !== snap.key)) this._snapSay = snap;
      else if (this._snapFree && !wasFree) this._snapSay = { say: CW('clock.snap-free') };
      const at = Component.polarAbout(snap ? snap.x : nx, snap ? snap.y : ny, g, !snap);
      this._pend = c && c.type === 'opening' && c.show === 'balance' ? { angle: at.angle } : { angle: at.angle, dist: at.dist };
      if (c && c.type === 'subdial' && dr.carry && dr.carry.length) this._pendCarry = { x: snap ? snap.x : g.hx + Math.sin(at.angle * Math.PI / 180 + g.hrot) * at.dist, y: snap ? snap.y : g.hy - Math.cos(at.angle * Math.PI / 180 + g.hrot) * at.dist };
    }
    if (!this._raf) this._raf = requestAnimationFrame(() => { this._raf = null; this.flushDrag(); });
  }
  flushDrag() {
    const dr = this.drag; if (!dr) return;
    if (this._pend) {
      const p = this._pend, carry = this._pendCarry, fc = carry ? this.face() : null; this._pend = null; this._pendCarry = null;
      // E3: the sub-dial and every hand pivoted at its centre move in one change (one Undo)
      if (carry && fc && dr.carry) this.upd((d) => {
        const c = d.comps.find((q) => q.id === dr.id); if (c) Object.keys(p).forEach((k) => { if (p[k] === null) delete c[k]; else c[k] = p[k]; });
        dr.carry.forEach((hid) => { const h = d.comps.find((q) => q.type === 'hand' && String(q.id) === String(hid)), hg = h && fc.lay.G[h.id]; if (!hg) return; const at = Component.polarAbout(carry.x, carry.y, hg, false); h.angle = at.angle; h.dist = at.dist; });
      });
      else this.setComp(dr.id, p);
    }
    if (this._snapSay) { const t = this._snapSay; this._snapSay = null; this.tell(t.say); }
    if (this._pendArt) { const a = this._pendArt; this._pendArt = null; this.upd((d) => { d[a.p + 'X'] = a.x; d[a.p + 'Y'] = a.y; }); }
    if (this._pendHand) { const p = this._pendHand; this._pendHand = null; this.setHand(p.id, { pivotX: p.pivotX, pivotY: p.pivotY }); }
  }
  onUp() { if (this.drag) { this.flushDrag(); this.drag = null; this._snap = null; this._snapFree = false; this._tk = null; this._ck = null; this.forceUpdate(); } }
  /* E3: the magnet, on the stage while a hand or a sub-dial is dragged: a small ring on every
   * place it can snap to, and on the one it has taken a filled pivot inside the magnet's reach,
   * dashed. Alt (free placement) shows none. */
  drawSnap(x, fc, k) {
    const dr = this.drag, D = this.design(), c = dr && (D.comps || []).find((q) => q.id === dr.id);
    if (!c || (c.type !== 'hand' && c.type !== 'subdial') || this._snapFree || !fc.lay) return;
    const T = Component.snapTargets(c, fc.lay.G, fc.lay.subs || [], (fc.hands || []).map((h) => h.id), dr.carry), P = (v) => 233 + (v - 233) * k, sn = this._snap;
    x.save(); x.shadowColor = 'rgba(0,0,0,.85)'; x.shadowBlur = 3;
    T.forEach((t) => { x.lineWidth = 1.5; x.strokeStyle = 'rgba(255,176,32,.9)'; x.beginPath(); x.arc(P(t.x), P(t.y), 4, 0, Math.PI * 2); x.stroke(); });
    if (sn) {
      x.setLineDash([4, 3]); x.lineWidth = 1.5; x.strokeStyle = 'rgba(255,176,32,1)'; x.beginPath(); x.arc(P(sn.x), P(sn.y), Component.SNAP_R * k, 0, Math.PI * 2); x.stroke();
      x.setLineDash([]); x.fillStyle = '#ffb020'; x.beginPath(); x.arc(P(sn.x), P(sn.y), 4.5, 0, Math.PI * 2); x.fill();
      x.lineWidth = 2; x.strokeStyle = '#ffb020'; x.beginPath(); x.moveTo(P(sn.x) - 10, P(sn.y)); x.lineTo(P(sn.x) + 10, P(sn.y)); x.moveTo(P(sn.x), P(sn.y) - 10); x.lineTo(P(sn.x), P(sn.y) + 10); x.stroke();
    }
    x.restore();
  }
  /* E3 (owner, 2026-11-26): pivots snap, not hours (the CE6 hour magnet is gone). SNAP_R is the
   * magnet's reach in dial pixels: wide enough to feel in use, and the stage shows every target
   * and rings the one taken (drawSnap). */
  static SNAP_R = 14;
  /* (x, y) as a part's own angle and distance about its host's centre (g: its geom record).
   * `round` keeps a free drag's half-pixel and whole-degree steps; a snapped place is exact
   * to the hundredth, as canonDesign keeps it. */
  static polarAbout(x, y, g, round) {
    const dx = x - g.hx, dy = y - g.hy, d = Math.hypot(dx, dy);
    if (d < 0.005) return { angle: 0, dist: 0 };
    const a = ((((Math.atan2(dx, -dy) - g.hrot) * 180) / Math.PI) % 360 + 360) % 360;
    return round ? { angle: Math.round(a) % 360, dist: Math.round(d * 2) / 2 } : { angle: Math.round(a * 100) / 100, dist: Math.round(d * 100) / 100 };
  }
  /* What a drag can snap to, and where (dial px): for a HAND the dial's centre, every sub-dial's
   * centre and every other hand's pivot; for a SUB-DIAL the dial's centre and the pivot of every
   * hand it does not carry -- never another sub-dial's centre (nor a hand standing on one). Pure on
   * its arguments: the moving part `c`, the hands' and faces' places (`G`, `subs`), the hand ids,
   * the carried ids. Answers [{x, y, kind, id}]. */
  static snapTargets(c, G, subs, handIds, carry) {
    const out = [{ x: 233, y: 233, kind: 'dial', id: 'dial' }], skip = {};
    (carry || []).forEach((id) => { skip[String(id)] = 1; });
    const onOtherSub = (p) => subs.some((s) => String(s.id) !== String(c.id) && Math.hypot(s.x - p.x, s.y - p.y) <= 0.5);
    if (c.type === 'hand') subs.forEach((s) => out.push({ x: s.x, y: s.y, kind: 'sub', id: s.id }));
    handIds.forEach((id) => {
      if (String(id) === String(c.id) || skip[String(id)] || !G[id]) return;
      const p = { x: G[id].x, y: G[id].y };
      if (c.type === 'subdial' && (onOtherSub(p) || String(G[id].host) === String(c.id))) return;
      out.push({ x: p.x, y: p.y, kind: 'pivot', id });
    });
    return out;
  }
  // the nearest target within SNAP_R of (x, y), or null
  static snapPick(targets, x, y, r) {
    let best = null;
    targets.forEach((t) => { const d = Math.hypot(t.x - x, t.y - y); if (d <= (r == null ? Component.SNAP_R : r) && (!best || d < best.d)) best = Object.assign({ d }, t); });
    return best;
  }
  // the snap a drag of part `c` takes at (x, y), with the words the status line says, or null
  snapAt(c, x, y, fc, carry) {
    if (!c || (c.type !== 'hand' && c.type !== 'subdial') || !fc || !fc.lay) return null;
    const D = this.design(), comps = D.comps || [], handIds = (fc.hands || []).map((h) => h.id);
    const t = Component.snapPick(Component.snapTargets(c, fc.lay.G, fc.lay.subs || [], handIds, carry), x, y);
    if (!t) return null;
    const who = (id) => this.partLabel3(comps.find((q) => String(q.id) === String(id)), comps);
    const say = c.type === 'hand' ? (t.kind === 'dial' ? CW('clock.snap-dial-centre') : t.kind === 'sub' ? CW('clock.snap-sub-centre', { name: who(t.id) }) : CW('clock.snap-pivot', { name: who(t.id) }))
      : (t.kind === 'dial' ? CW('clock.snap-sub-to-dial') : CW('clock.snap-sub-to-pivot', { name: who(t.id) }));
    return Object.assign(t, { key: t.kind + ':' + t.id, say });
  }
  // E3: the hands a sub-dial carries when it moves -- every hand pivoted at its centre that is not
  // its own (a hand hosted on it rides it already, as do its own dial parts)
  carriedBy(id, fc) {
    const D = this.design(), c = (D.comps || []).find((q) => q.id === id);
    if (!c || c.type !== 'subdial' || !fc || !fc.lay || !fc.lay.G[id]) return [];
    const g = fc.lay.G[id];
    return (D.comps || []).filter((h) => h.type === 'hand' && String(h.host) !== String(id) && fc.lay.G[h.id] && Math.hypot(fc.lay.G[h.id].x - g.x, fc.lay.G[h.id].y - g.y) <= 0.5).map((h) => h.id);
  }
  /* A click on the black around the watch, not on the watch, is the author putting the
   * pen down: whatever was picked on the tabs or the stage is dropped. The canvas' own
   * pointerdown bubbles through this handler too, so only a click whose target is the
   * surround itself counts; an empty pixel INSIDE the canvas already deselects. */
  stageDown(e) {
    if (!e || e.target !== e.currentTarget) return;
    if (this.state.sel == null && this.state.selKind == null && !this.drag) return;
    this.clearSel();
  }
  drawLayers() { this.LAYERS.forEach(([id]) => this.drawLayer(id)); }
  drawLayer(id) {
    const el = this.layerEls[id], fc = this.face(); if (!el || !fc) return;
    const x = el.getContext('2d'), sc = this.scr(), s = sc.getContext('2d'), d = this.stageNow();
    s.setTransform(1, 0, 0, 1, 0, 0); s.globalCompositeOperation = 'source-over'; s.clearRect(0, 0, 466, 466);
    if (id === 'movement' && this.base) { s.drawImage(this.base.plate, 0, 0); if (fc.bgL) s.drawImage(fc.bgL, 0, 0); if (fc.plateFlares) s.drawImage(fc.plateFlares, 0, 0); }
    if (id === 'geartrain' && this.gt[0]) { s.drawImage(this.gt[0], 0, 0); WatchEngine.drawCage(s, this.base, this.gt[0], d); }
    if (id === 'complications') { const cp = fc.comps(d); s.drawImage(cp.dial, 0, 0); Object.values(cp.subs).forEach((c) => s.drawImage(c, 0, 0)); }
    if (id === 'dial') s.drawImage(fc.dial, 0, 0);
    if (id === 'subdials') fc.subLayers.forEach((l) => s.drawImage(l.canvas, 0, 0));
    // While a pivot drag is under way the dragged hand holds its angle: the drag maps
    // the cursor into the sprite's own frame, and a seconds hand sweeping underneath
    // would rotate that frame out from under the pointer mid-stroke. Set and cleared
    // around the one call, so a face in the cache is never left holding it.
    if (id === 'hands') {
      const dr = this.drag, on = dr && dr.kind === 'hand' ? (fc.hands || []).filter((h) => h.id === dr.id) : [];
      on.forEach((h) => { h.freeze = dr.turn; });
      fc.drawHands(s, d);
      on.forEach((h) => { delete h.freeze; });
    }
    if (id === 'glass') { s.fillStyle = '#2a2622'; s.beginPath(); s.arc(233, 233, 221, 0, Math.PI * 2); s.fill(); s.drawImage(fc.glass, 0, 0); }
    if (id === 'outer') {
      s.drawImage(fc.outer, 0, 0);
      // Under "no case" this layer is legitimately empty, and a bare blank square in the
      // isolate reads as a broken render. Say what the empty means: here is the rim the
      // device owns, and there is no pixel of ours on it.
      if (this.state.caseStyle === 'none') {
        s.setLineDash([5, 4]); s.lineWidth = 1.5; s.strokeStyle = 'rgba(88,166,255,.85)';
        s.beginPath(); s.arc(233, 233, fc.caseOpen == null ? 221.5 : fc.caseOpen, 0, Math.PI * 2); s.stroke();
        s.setLineDash([]);
        s.font = CW('clock.600-13px-ibm-plex-mono-ui-monospace'); s.fillStyle = 'rgba(88,166,255,.9)';
        s.fillText(CW('clock.no-case-drawn'), 178, 30);
      }
    }
    x.clearRect(0, 0, el.width, el.height); x.drawImage(sc, 0, 0, el.width, el.height);
  }
  /* A preset's card shows that watch as picking it would: its own config, train, case, metal and
   * hands (and the author's edits to its design), never the selected watch's. Each card had been
   * composed through the SELECTED dial's movement and options, so picking Open tourbillon gave
   * every card its tachymetre case and skeleton train. Built once per (options, design), cached;
   * the engine's globals are primed back to the stage after, so a card never leaks into it. */
  thumbOpts(id) {
    const P = WatchEngine.template(id), st0 = this.state;
    try {
      this.state = { ...st0, dial: id, cfg: { ...(P.cfg || {}) }, train: P.train || 'classic', caseStyle: P.caseStyle || 'polished', caseMetal: P.caseMetal || 'auto', glassStyle: P.glassStyle || 'domed' };
      return { o: this.opts(id), hd: this.handDef(id) };
    } finally { this.state = st0; }
  }
  primeStage() { if (this.ready) WatchEngine.prime({ ...this.opts(), design: this.design() }); }
  drawDialThumb(id) {
    const el = this.dialEls[id]; if (!el || !this.ready) return;
    const E = WatchEngine, t = this.thumbOpts(id), design = this.design(id), key = JSON.stringify(t.o) + '|' + JSON.stringify(design) + '|' + t.hd.style + '|' + t.hd.finish;
    const cache = this._thumbC || (this._thumbC = new Map());
    let c = cache.get(key);
    if (!c) {
      const d = new Date(); d.setHours(10, 9, 36, 0);
      const mv = E.movement(t.o), gt = mv.render(0).gt, fc = E.face({ ...t.o, design, hands: t.hd.style, handFinish: t.hd.finish });
      const sc = document.createElement('canvas'); sc.width = sc.height = 466;
      E.compose(sc.getContext('2d'), mv, gt, fc, d, {});
      c = document.createElement('canvas'); c.width = el.width; c.height = el.height; c.getContext('2d').drawImage(sc, 0, 0, el.width, el.height);
      cache.set(key, c); if (cache.size > 40) cache.delete(cache.keys().next().value);
      this.primeStage();
    }
    const x = el.getContext('2d'); x.clearRect(0, 0, el.width, el.height); x.drawImage(c, 0, 0);
  }
  dialThumbs() {
    const tok = this._tk, ids = Object.keys(WatchEngine.PRESETS);
    const run = (i) => { if (i >= ids.length || tok !== this._tk) return; setTimeout(() => { if (tok !== this._tk) return; this.drawDialThumb(ids[i]); run(i + 1); }, 40); };
    run(0);
  }
  caseThumbs() {
    const tok = this._ck, E = WatchEngine, jobs = [...Object.keys(E.CASE_STYLES).map((k) => ['case', k]), ...Object.keys(E.GLASS_STYLES).map((k) => ['glass', k])];
    const run = (i) => { if (i >= jobs.length || tok !== this._ck) return; setTimeout(() => { if (tok !== this._ck) return; this.drawCaseThumb(...jobs[i]); run(i + 1); }, 30); };
    run(0);
  }
  /* E4 (owner ruling 2026-11-26, CE5 option B switched on): the slice of the 466 px render a
   * case tile shows. The tile is one crop of the stage the composer has already drawn, so what a
   * style looks like is decided here rather than by new art. The crop sits on the case
   * perimeter at half past one, centred 224 px out where the case band runs corner to corner
   * through the round tile, 64 px square: about twice the magnification of v1.9.3's 130 px
   * slice of the top arc, where stepped, coin edge, riveted and enamel insert were all one band
   * of metal. Here stepped shows its two ledges, coin edge its reeding, riveted a rivet, the
   * insert its enamel ring and ticks, and the three bezels their own graduations.
   * _selftest/case_distinguishability.py holds every pair of tiles apart by a measured margin. */
  CASE_THUMB_CROP = { sx: 359, sy: 43, sw: 64, sh: 64 };
  /* A tile at a named crop (the measurement compares against v1.9.3's); no crop is the one in use. */
  drawCaseThumb(kind, id, crop) {
    const el = (kind === 'case' ? this.caseEls : this.glassEls)[id], fc = this.face(); if (!el || !fc || !this.gt[0]) return;
    const E = WatchEngine, sc = this.scr(), x = sc.getContext('2d'), d = new Date(), o = { ...this.opts() }; d.setHours(10, 9, 36, 0);
    E.compose(x, this.base, this.gt[0], fc, d, { glass: 1, outer: 1 });
    const out = el.getContext('2d'); out.clearRect(0, 0, 112, 112);
    if (kind === 'case') {
      // "No case" composites the dial and marks where the device's own metal takes
      // over. Rendered honestly it would be an empty chip, which reads as a broken
      // thumbnail rather than as the one option that draws nothing.
      if (id === 'none') {
        const r = E.caseOpenR ? E.caseOpenR(o) : 221.5;
        out.drawImage(sc, 0, 0, 466, 466, 0, 0, 112, 112);
        out.setLineDash([4, 3]); out.lineWidth = 1.5; out.strokeStyle = 'rgba(88,166,255,.85)';
        out.beginPath(); out.arc(56, 56, (r / 233) * 56, 0, Math.PI * 2); out.stroke(); out.setLineDash([]);
        return;
      }
      const cr = crop || this.CASE_THUMB_CROP;
      x.drawImage(E.caseLayer({ ...o, caseStyle: id }), 0, 0); out.drawImage(sc, cr.sx, cr.sy, cr.sw, cr.sh, 0, 0, 112, 112);
    }
    else { x.drawImage(E.glassLayer({ ...o, glassStyle: id }), 0, 0); x.drawImage(fc.outer, 0, 0); out.drawImage(sc, 0, 0, 466, 466, 0, 0, 112, 112); }
    this.primeStage();   // caseLayer/glassLayer set the engine's lights for that option
  }
  drawHandOpts() { if (!this.ready) return; Object.keys(WatchEngine.HAND_STYLES).forEach((id) => this.drawStyleOpt(id)); }
  // a hand pane's style tile (P2-2), in the finish of the hand the pane is for (E1: its own)
  drawStyleOpt(id) {
    const el = this.styleEls[id], fc = this.face(); if (!el || !fc) return;
    const hc = this.state.selKind === 'hand' ? this.handComp(this.state.sel) : null;
    WatchEngine.handPreview(el.getContext('2d'), id, (hc && hc.finish) || fc.handFinish, el.width, fc.dialEn ? fc.dialEn.a : fc.en.a);
  }
  /* The art-backed hand's own thumbnail: the exact canvas the kit will ship, on a checker
   * so "transparent" is visible rather than assumed, with a cross marking the pivot --
   * the point the device rotates about, sampled with antialiasing off. Click or drag to
   * author it; the click position is divided back to SOURCE pixels, which is what the
   * design stores, so resizing the art later keeps the pivot on the same ink. */
  drawArtThumb(id) {
    const el = this.artEls[id]; if (!el) return;
    const W = el.width, x = el.getContext('2d');
    x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, W, W);
    for (let j = 0; j < W; j += 8) for (let i = 0; i < W; i += 8) { x.fillStyle = ((i / 8 + j / 8) % 2) ? '#1b1916' : '#231f1a'; x.fillRect(i, j, 8, 8); }
    const fc = this.face(), hd = fc && fc.hands.find((q) => q.id === id), sp = hd && hd.sp;
    if (!sp) { x.fillStyle = '#8d8472'; x.font = CW('clock.500-9px-ibm-plex-sans-sans-serif'); x.fillText(CW('clock.no-hand'), 4, 12); return; }
    const k = Math.min(W / sp.c.width, W / sp.c.height) * 0.94, ox = (W - sp.c.width * k) / 2, oy = (W - sp.c.height * k) / 2;
    x.imageSmoothingEnabled = false;                                      // the device rotates nearest-neighbour; preview it that way
    x.drawImage(sp.c, ox, oy, sp.c.width * k, sp.c.height * k);
    /* The plane is drawn upright and unrotated on purpose: this is the authoring space,
     * where the pivot is placed on the hub by eye and a click maps straight to a pixel of
     * the image. Where the padding ring is, the arbour sits outside the ink -- the faint
     * frame is the ink itself, so the gap between the two is visible instead of being a
     * number that has to be read off in the panel. */
    if (hd.art && sp.ink) {
      x.strokeStyle = 'rgba(122,214,255,.5)'; x.lineWidth = 1;
      x.strokeRect(ox + sp.ink[0] * k, oy + sp.ink[1] * k, (sp.ink[2] - sp.ink[0]) * k, (sp.ink[3] - sp.ink[1]) * k);
    }
    x.strokeStyle = '#58a6ff'; x.lineWidth = 1; x.beginPath();
    x.moveTo(ox + sp.px * k - 6, oy + sp.py * k); x.lineTo(ox + sp.px * k + 6, oy + sp.py * k);
    x.moveTo(ox + sp.px * k, oy + sp.py * k - 6); x.lineTo(ox + sp.px * k, oy + sp.py * k + 6); x.stroke();
    /* Which way the device will make this hand read, measured from the arbour: the art
     * has to lie along it. If the ink runs off in another direction, Facing is wrong by
     * the angle between the two. Drawn in the thumb because that is where the facing is
     * typed; the stage's virtual hand is the same ray at full size. */
    if (hd.art) {
      let reach = 0;
      [[0, 0], [sp.c.width, 0], [0, sp.c.height], [sp.c.width, sp.c.height]].forEach((q) => { reach = Math.max(reach, Math.hypot(q[0] - sp.px, q[1] - sp.py)); });
      const a = ((hd.rot0 || 0) - 90) * Math.PI / 180;                    // 0 deg facing means the art points up
      x.strokeStyle = 'rgba(88,166,255,.85)'; x.setLineDash([3, 3]); x.lineWidth = 1.25; x.beginPath();
      x.moveTo(ox + sp.px * k, oy + sp.py * k);
      x.lineTo(ox + sp.px * k + Math.cos(a) * reach * k, oy + sp.py * k + Math.sin(a) * reach * k);
      x.stroke(); x.setLineDash([]);
    }
    el._m = { k, ox, oy, s: (hd.art && hd.art.scale) || 1 };
  }
  drawArtThumbs() { if (!this.ready) return; Object.keys(this.artEls).forEach((id) => this.drawArtThumb(id)); }
  artThumbSet(e, id) {
    const el = this.artEls[id], m = el && el._m; if (!m) return;
    const r = el.getBoundingClientRect();
    const sx = (e.clientX - r.left) * (el.width / r.width), sy = (e.clientY - r.top) * (el.height / r.height);
    // No clamp to the image: the point that must sit on the arbour can legitimately be
    // outside the ink, and the engine grows the plane to hold it.
    this.setHand(id, { pivotX: +((sx - m.ox) / m.k / m.s).toFixed(1), pivotY: +((sy - m.oy) / m.k / m.s).toFixed(1) });
  }
  /* The card stem for a name, from whichever sha256 this context has. The browser's
     own crypto.subtle answers first — it needs no server. Subtle is defined only in
     secure contexts, so a hub page opened over a LAN IP (plain http on any address
     that is not localhost) has none, and the old fallback named the download for the
     raw title: a stem the orb counts
     and hides, because /sd/themes belongs to the app whose prefix leads the name. The
     hub answers that question instead — /api/theme/stem is the same pair-hash the
     firmware itself files by — so every download served by a hub lands named the way
     the card files it. A file:// open with no hub keeps the title fallback and says
     so in the status line: a wrong-looking filename still beats a wrong filename. */
  async cardStemFor(G, nm) {
    let id = null;
    try {
      if (window.crypto && window.crypto.subtle)
        id = G.themeIdFromDigest(new Uint8Array(
          await window.crypto.subtle.digest('SHA-256', new TextEncoder().encode('clock/' + nm))));
    } catch (e) { id = null; }
    if (id) return G.cardStem('clock', nm, id);
    if (location.protocol === 'http:' || location.protocol === 'https:') {
      try {
        const r = await fetch('/api/theme/stem?name=' + encodeURIComponent(nm));
        if (r.ok) {
          const j = await r.json();
          if (j && j.ok && j.data && typeof j.data.stem === 'string' && j.data.stem) return j.data.stem;
        }
      } catch (e) { /* no hub, no answer: the caller's fallback and its warning */ }
    }
    return null;
  }
  download(blob, name) { window.OrbTheme.download(blob, name); }
  busy() { if (!this.gt.length || this.rendering) { this.setState({ status: CW('clock.still-rendering-try-again-in-a') }); return true; } return false; }
  frameCanvas(f, hidden, date, compOnly, noHands, noSh) { const c = document.createElement('canvas'); c.width = c.height = 466; WatchEngine.compose(c.getContext('2d'), this.base, this.gt[f], this.face(), date || this.now(), hidden, compOnly, noHands, noSh); return c; }
  // The kit zip's preview.png is the theme's ID photo, so it never inherits the transport:
  // hands at 10:09:36 and the moon at PREVIEW_MOON whatever mode the preview is playing in.
  previewCanvas() { const f = Math.min(this.state.frame, Math.max(0, this.gt.length - 1)); return this.frameCanvas(f, {}, WatchEngine.previewDate()); }
  /* The plane the bake ships as the theme's `preview` row: the dial composed at
   * the design pose (10:09:36, moon 0.34 — previewDate's own ruling) on KEYFRAME
   * 0, never the live transport, so re-baking an untouched dial reproduces these
   * bytes exactly and the content serial stays the quiet no-op it promises.
   * Full panel, matted on black, at the glass's own 466x466 (§60, owner 2026-11-07:
   * the halved preview read soft; the baker deflates it and the orb inflates it). The
   * matte is the exact divide — the baker quantizes to 565 steps right after this, and
   * an off-by-one here would be the one visible kind. */
  /* The dial's white balance on pixels the bake reads. The stage and the Panel view balance
   * every layer they show (drawPanel); the bake once balanced only the carriage, so a Night
   * dial (wb 6000) shipped its plate, hands and crystal unbalanced. 6500 changes nothing. */
  wbPix(px) { return WatchEngine.wbData(px, +((this.cfg && this.cfg().wb) || 6500)); }
  previewPlane3() {
    const P = 466, c = this.frameCanvas(0, {}, WatchEngine.previewDate());
    const src = this.wbPix(c.getContext('2d').getImageData(0, 0, 466, 466).data);
    const out = new Uint8Array(P * P * 4);
    for (let y = 0; y < P; y++) {
      for (let x = 0; x < P; x++) {
        const si = (y * 466 + x) * 4, di = (y * P + x) * 4;
        const a = src[si + 3];
        out[di] = Math.round(src[si] * a / 255);
        out[di + 1] = Math.round(src[si + 1] * a / 255);
        out[di + 2] = Math.round(src[si + 2] * a / 255);
        out[di + 3] = 255;
      }
    }
    return { rgba: out, w: P, h: P };
  }
  // mirror of kit_check.py: red staff jewel (alpha>=60, R>100, R-max(G,B)>40), 8-connected, blob nearest the centre
  kitCheck(bank, T) {
    const W = 466, out = [], lines = [], fails = []; let ink = [W, W, -1, -1];
    bank.forEach((c, fi) => {
      const d = c.getContext('2d').getImageData(0, 0, W, W).data, red = new Uint8Array(W * W);
      for (let i = 0; i < W * W; i++) { const a = d[i * 4 + 3]; if (a > 0) { const x = i % W, y = (i / W) | 0; if (x < ink[0]) ink[0] = x; if (y < ink[1]) ink[1] = y; if (x > ink[2]) ink[2] = x; if (y > ink[3]) ink[3] = y; }
        if (a >= 60) { const r = d[i * 4], g = d[i * 4 + 1], b = d[i * 4 + 2]; if (r > 100 && r - Math.max(g, b) > 40) red[i] = 1; } }
      const seen = new Uint8Array(W * W); let best = null;
      for (let i = 0; i < W * W; i++) {
        if (!red[i] || seen[i]) continue;
        const st = [i]; seen[i] = 1; let x0 = W, y0 = W, x1 = -1, y1 = -1, sw = 0, sx = 0, sy = 0, n = 0;
        while (st.length) { const j = st.pop(), x = j % W, y = (j / W) | 0, a = d[j * 4 + 3]; n++; sw += a; sx += x * a; sy += y * a; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
          for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) { const qx = x + dx, qy = y + dy; if (qx < 0 || qy < 0 || qx >= W || qy >= W) continue; const q = qy * W + qx; if (red[q] && !seen[q]) { seen[q] = 1; st.push(q); } } }
        const cx = sx / sw, cy = sy / sw, dd = (cx - T[0]) ** 2 + (cy - T[1]) ** 2;
        if (!best || dd < best.dd) best = { bbox: [x0, y0, x1, y1], c: [cx, cy], n, dd };
      }
      if (!best) { fails.push('frame_' + (fi + 1) + ' has no red ink'); return; }
      out.push(best);
      const bw = best.bbox[2] - best.bbox[0] + 1, bh = best.bbox[3] - best.bbox[1] + 1;
      lines.push('  frame_' + String(fi + 1).padStart(2, '0') + '  hub bbox x' + best.bbox[0] + '..' + best.bbox[2] + ' y' + best.bbox[1] + '..' + best.bbox[3] + ' (' + bw + 'x' + bh + ')  centroid (' + best.c[0].toFixed(4) + ', ' + best.c[1].toFixed(4) + ')  ' + best.n + ' px');
      if (fi === 0) {
        if (bw % 2 === 0 || bh % 2 === 0) fails.push('staff jewel bbox is ' + bw + 'x' + bh + ': must be odd x odd');
        if (Math.abs(best.c[0] - T[0]) > 0.25 || Math.abs(best.c[1] - T[1]) > 0.25) fails.push('centroid off the declared centre by (' + (best.c[0] - T[0]).toFixed(3) + ', ' + (best.c[1] - T[1]).toFixed(3) + ')');
      }
    });
    const sp = out.length ? [0, 1].map((k) => Math.max(...out.map((o) => o.c[k])) - Math.min(...out.map((o) => o.c[k]))) : [0, 0];
    if (new Set(out.map((o) => o.bbox.join())).size > 1 || sp[0] > 0.01 || sp[1] > 0.01) fails.push('bank not registered: spread (' + sp[0].toFixed(4) + ', ' + sp[1].toFixed(4) + ')');
    const b0 = out[0] || { bbox: [0, 0, 0, 0], c: [0, 0] }, pass = !fails.length;
    const report = ['kit_check (in-browser mirror of kit_check.py)', 'canvas         : 466x466', 'declared centre: [' + T.join(', ') + ']   frames=' + bank.length, '', ...lines, '', CW('clock.frame-to-frame-registration-spread', { value: sp[0].toFixed(4), valuex: sp[1].toFixed(4) }), '', (pass ? CW('clock.result-pass-centroid-on-the-declared') : CW('clock.result-fail')), ...fails.map((f) => '  - ' + f)].join('\n');
    return { pass, report, bbox: b0.bbox, centroid: [+b0.c[0].toFixed(4), +b0.c[1].toFixed(4)], size: ink[2] < 0 ? [0, 0] : [ink[2] - ink[0] + 1, ink[3] - ink[1] + 1] };
  }
  /* A transparent subdial lays no plate, so the layout hands whatever was hosted on it to
   * the dial -- the same re-route its holes and flares already take. The kit's draw order
   * has to say where the sprite actually lands: prep_watch_kit decides which live layer
   * covers each complication tile from this order, and a tile recorded under a layer that
   * never ships is a tile the device paints over. */
  compHost(fc, c) {
    const id = c.host;
    if (!id || id === 'dial') return 'dial';
    const l = fc && fc.subLayers && fc.subLayers.find((q) => q.id === id);
    return l && l.transparent ? 'dial' : id;
  }
  /* manifest.assets[] plus the sources/ payloads, from the one walk the UI also uses to
   * warn about missing art. `placed` records how the design used it, so the zip can be
   * re-baked or audited without the composer; sha256 is the browser's own digest when it
   * has one, and the recorded reason when it does not (file:// has no SubtleCrypto). */
  async kitAssets(D) {
    // every string here is written into the design's manifest: design content, not words
    const E = window.WatchEngine, by = {};
    this.artRefs(D).forEach((r) => { (by[r.id] = by[r.id] || []).push(r.usedBy); });
    const out = [];
    for (const id of Object.keys(by)) {
      const a = E.assetGet(id);
      if (!a) { out.push({ id, usedBy: by[id], missing: true, note: 'no bytes in this browser; open the library entry or theme that carries them' }); continue; }
      // an asset can fill both backdrop slots at once; price it in each and report the
      // worst verdict, so sharing one image between plate and dial cannot hide an upscale
      const cands = [];
      ['bg', 'sf', 'mk', 'wd'].forEach((p) => { if (D && id === D[p + 'Art']) { const s = D[p + 'Size'] == null ? 442 : +D[p + 'Size']; cands.push({ box: [s, s], fit: E.assetFits(id, s, s, D[p + 'Fit'] || 'cover') }); } });
      if (!cands.length) cands.push({ box: [a.w, a.h], fit: E.assetFits(id, a.w, a.h, 'contain') });
      const pick = cands.filter((q) => !q.fit.ok)[0] || cands[0];
      const box = pick.box, fit = pick.fit;
      const hex = await E.sha256Of(E.assetBytesOf(a.dataUrl));
      const rec = { id, name: a.name, mime: a.mime, kind: a.kind, usedBy: by[id], sha256: hex || null,
        sha256Note: hex ? 'Web Crypto SHA-256 over the stored bytes' : 'this browser gave no SubtleCrypto (file:// is not a secure context); sha32 is an FNV-1a identity, not a security claim',
        sha32: a.sha, naturalSize: [a.w, a.h], drawnSize: [Math.round(box[0]), Math.round(box[1])], placed: true, bytes: Math.round(a.dataUrl.length * 3 / 4),
        resampled: fit.vector ? 'vector: rasterized at draw size' : (fit.upscale ? 'UPSAMPLED — see warning' : 'downsampled or 1:1'),
        ...(fit.ok ? {} : { warning: fit.why }) };
      rec.dataUrl = a.dataUrl;   // the design carries the bytes inline
      out.push(rec);
    }
    return out;
  }
  /* FORMAT 2 made the name the whole identity the owner sees: the card prints it in the
   * theme picker and files the upload under sha256(name)[:12]. Until someone types over
   * the field, the dial's own preset title stands in, so a first bake is never blank and
   * never a path the card would have to rescue -- there is nothing left to rescue. A new
   * source (a preset pick, From scratch, a reopened theme) clears what was typed, so an
   * autosaved name from another session never rides onto it. */
  themeName() {
    const typed = this.state.themeName;
    if (typeof typed === 'string' && typed.trim()) return typed.trim();
    // render() calls this on every export-pane paint, and preset() dereferences the
    // engine's table: a missing preset must fall back to the dial key, not blank the pane.
    let P = null;
    try { P = this.preset(); } catch (e) { P = null; }
    return (P && P.name) || this.state.dial || 'watch';
  }
  /* §31's export: the FORMAT 3 clock bake, chosen by measurement. Compose the
   * plate at every frame of the loop (hands and glass hidden — they enter as
   * their own rows), diff consecutive frames, and hand the union to the one
   * policy the sweep test shares (GorbBake.splitPolicy3): still under the
   * shimmer band, carriage bank for a local caged motion, plate keyframe bank
   * (thinned to what the slot holds) for whole-panel motion, and an honest
   * refusal with the byte it tripped on when neither fits. The comp table
   * plans and renders first (compPass3), and its tiles bill against the bank
   * inside the same policy. */
  /* One settle predicate, asked twice per bake: on press, and again right
   * before the motion walk with the comp/aux awaits behind it. buildMovement
   * sets gt.length to B the moment frame 0 lands and fills the rest across
   * awaited ticks — the race line 901 already dodges for the preview. A bake
   * that walked holed or rebuilt frames measured the train as zero motion and
   * shipped a silent still. Rendering in flight, a short table, a hole in it,
   * or frames keyed to an older movement signature is not settled. */
  settled3() {
    const M = this.base, gt = this.gt, B = gt.length, fps = this.F, fc = this.face();
    if (!M || !fc || B < 1 || B !== this.B || this.rendering || this._bmPending || gt.some((g) => !g)
        || this._mk !== this.mvKey()) return null;
    return { M, gt, B, fps, fc };
  }
  /* A picture the design names that the face could not draw (WatchEngine face().artLost: its
   * bytes were not decoded when the face was built) is refused in words. The stage may show the
   * design's fallback for it, but a bake would ship that fallback as the theme: a cream face and
   * plain hands that look plausible and are not the design (Bronze, 2026-11-21). */
  artLost3(fc) {
    const lost = (fc && fc.artLost) || [];
    if (!lost.length) return null;
    const what = { wd: CW('clock.the-dial-picture'), sf: CW('clock.the-dial-surface-picture'), mk: CW('clock.the-dial-markings-picture'), glare: CW('clock.the-glare-picture') };
    const one = (l) => ((l.slot === 'hand' ? CW('clock.the-picture-of-hand-hand-id', { hand: l.hand, id: l.id }) : CW('clock.what-id', { what: what[l.slot], id: l.id })));
    return (lost.length > 1 ? (lost.length > 1 ? CW('clock.map-did-not-reach-the-bake-their', { map: lost.map(one).join(', ') }) : CW('clock.map-did-not-reach-the-bake-their-2', { map: lost.map(one).join(', ') })) : (lost.length > 1 ? CW('clock.map-did-not-reach-the-bake-its-image', { map: lost.map(one).join(', ') }) : CW('clock.map-did-not-reach-the-bake-its-image-2', { map: lost.map(one).join(', ') })));
  }
  /* §49.15: the sweep's beat a banked dial ships — its plan's hand grid (7.5 names 8), once a
   * bake has priced the plans. A carriage keeps Oct 23's rule: its own beat binds the sweep. */
  sweepBeat3(pol) {
    if (this.cfg().tick !== 'sweep' || (pol && pol.carriage)) return 0;
    const b = this.budget();
    /* A gearless dial's priced plan rides the budget as b.quote, not b.plan (b.plan would move
     * b.fps to a gear tempo it has none of), but it is the same estimate4 price of the shipped
     * bytes and the rate the Timing row and "Fits" quote. Reading b.plan alone shipped the
     * crossed-plate model's floor instead: Speedster read "Fits · 15 fps" and baked a 4 fps
     * sweep (Bronze, 2026-11-28: gearless dials at 250 ms frames). */
    const q = b.plan || b.quote;
    return q && q.fps ? WatchEngine.gearTempo(q.fps) : 0;
  }
  /* An error thrown anywhere inside the bake must surface on the status line.
   * The hub window has no console, and before this a throw past t3bake's own
   * try left the status frozen mid-sentence with no explanation at all. */
  async exportTheme3(opts) {
    this._bakeBusy = (this._bakeBusy || 0) + 1;
    try { await this._export3Body(opts || {}); }
    catch (e) { this.setState({ status: CW('clock.not-baked-bake-threw-message', { message: e && e.message ? e.message : String(e) }) }); }
    finally { this._bakeBusy--; }
  }
  /* A quiet bake (the host's, clock-host.js: its live size and its Send) runs the walk Send and
   * Export run; while it runs, a status-only update is the bake's own account, kept, not shown. */
  setState(p, cb) {
    if (this._quietBake && p && typeof p === 'object' && Object.keys(p).length === 1 && 'status' in p) { this._quietLast = p.status; return; }
    return super.setState(p, cb);
  }
  async _export3Body(opts) {
    opts = opts || {};
    const G = window.GorbBake;
    if (!G || !G.bakeClock3) { this.setState({ status: CW('clock.the-theme-baker-orbtheme-baker-js') }); return; }
    // v1.9.5: the author's own fonts are drawn from their bytes (FontFace), so a bake waits until each has
    // loaded and the face is rebuilt with it, and refuses, by name, one this browser could not load
    {
      const E0 = window.WatchEngine;
      await E0.ownFontsReady();
      const bad = E0.ownFontsOf(this.design()).filter((k) => { const a = E0.ownFontGet(k); return !a || !a.ready; });
      if (bad.length) { this.setState({ status: CW('clock.not-baked-refuse', { refuse: CW('clock.own-font-not-loaded', { name: bad.map((k) => (E0.ownFontGet(k) || { name: k }).name).join(', ') }) }) }); return; }
    }
    const D = this.design();
    // §31's comp table: the baker's own plan says which comps become window rows
    // and which the element row cannot carry. The button note quotes this same
    // function, so neither can promise what the other refuses.
    const plan = G.compPlan3(D.comps);
    // D34: and which subdial hands the dial TURNS instead of plating — the pointer
    // table, planned beside the comp table so one refusal list stays honest.
    const pp = this.pointerRows3(D, plan);
    const wp = G.wheelPlan3(D.comps);
    // D43 P5e ruling 3/4: a wheel hosted on a lifted face plans exactly as one hosted on the
    // dial — the refusal that used to stand here went with the plate-per-value sub-dial.
    // wheelFaces3 names each such wheel's lifted face on its row; wheelPass3 rides it under the
    // face with no cover, t3bake passes it through and depthOrder3 places it just under the face.
    this.wheelFaces3(wp, this.face().liveSeq);
    // D43 P5e: the plates-driven sub-dial this hint described is gone — a sub-dial is a face,
    // its hands pointer rows — so a budget refusal no longer wants a lever toward pointer drive.
    const nm = String(this.themeName() || 'watch').replace(/\u0000/g, '').trim();
    if (!G.nameOk(nm)) {
      this.setState({ status: CW('clock.not-baked-nm-is-not-a-theme-name-the', { nm: nm, namemax: G.NAME_MAX - 1, namebytes: G.nameBytes(nm) }) });
      return;
    }
    if (plan.refuses.length || pp.refuses.length || wp.refuses.length) {
      this.setState({ status: CW('clock.not-baked-refuses-the-orbtheme-note', { refuses: plan.refuses[0] || pp.refuses[0] || wp.refuses[0] }) });
      return;
    }
    const s0 = this.settled3();
    if (!s0) {
      this.setState({ status: CW('clock.not-baked-the-movement-has-not') });
      return;
    }
    // The comp and aux passes below call face().compHoles — added to the engine
    // with the D34 rows. A browser-cached engine from before it (no cache-buster
    // on the script tags) is the only way this page can meet an engine that young
    // at odds; say what to do about it instead of a bare TypeError.
    if (typeof this.face().compHoles !== 'function') {
      this.setState({ status: CW('clock.not-baked-the-loaded-watch-engine-js', { hosttext: this.hostText(CW('clock.or-restart-orb-manager-if-this-is'), '') }) });
      return;
    }
    let M = s0.M, gt = s0.gt, B = s0.B, fps = s0.fps, fc = s0.fc;
    const lost0 = this.artLost3(fc);
    if (lost0) { this.setState({ status: CW('clock.not-baked-lost', { lost: lost0 }) }); return; }
    // Every comp the plan can plate: static art (custom windows, openings, engravings)
    // rides the plate frames; a planned row's own plates must not.
    const liveIds = plan.rows.map((r) => r.id);
    const onlyBase = (D.comps || []).filter((c) => liveIds.indexOf(String(c.id)) < 0 && c.type !== 'opening' && c.type !== 'hand'
      && c.type !== 'wheel' && c.type !== 'cutout' && !(c.type === 'flare' && c.icon === 'datetext')).map((c) => String(c.id));
    let compRows = [], compB = 0;
    if (plan.rows.length) {
      this.setState({ status: (plan.rows.length > 1 ? CW('clock.drawing-rows-baked-parts-reduce', { rows: plan.rows.length, reduce: plan.rows.reduce((s, r) => s + r.count, 0) }) : CW('clock.drawing-rows-baked-part-reduce', { rows: plan.rows.length, reduce: plan.rows.reduce((s, r) => s + r.count, 0) })) });
      await new Promise((r) => setTimeout(r, 30));
      const cp = await this.compPass3(plan, onlyBase, pp.rows.map((r) => r.id));
      if (cp.refuse) { this.setState({ status: CW('clock.not-baked-refuse', { refuse: cp.refuse }) }); return; }
      compRows = cp.rows; compB = cp.compB;
    }
    let auxRows = [], auxB = 0;
    if (pp.rows.length) {
      this.setState({ status: (pp.rows.length > 1 ? CW('clock.drawing-rows-turning-hands', { rows: pp.rows.length }) : CW('clock.drawing-rows-turning-hand', { rows: pp.rows.length })) });
      await new Promise((r) => setTimeout(r, 30));
      const ap = await this.auxPass3(pp, onlyBase);
      if (ap.refuse) { this.setState({ status: CW('clock.not-baked-refuse', { refuse: ap.refuse }) }); return; }
      auxRows = ap.rows; auxB = ap.auxB;
    }
    let wheelRows = [], cover = null;
    if (wp.rows.length) {
      this.setState({ status: (wp.rows.length > 1 ? CW('clock.rendering-the-wheels-rows-discs-and', { rows: wp.rows.length }) : CW('clock.rendering-the-wheels-rows-disc-and', { rows: wp.rows.length })) });
      await new Promise((r) => setTimeout(r, 30));
      const wr = this.wheelPass3(wp, onlyBase);
      if (wr.refuse) { this.setState({ status: CW('clock.not-baked-refuse', { refuse: wr.refuse }) }); return; }
      wheelRows = wr.rows; cover = wr.cover;
    }
    this.setState({ status: (compRows.length ? CW('clock.measuring-plate-motion-across-the-b', { b: B }) : CW('clock.measuring-plate-motion-across-the-b-2', { b: B })) });
    await new Promise((r) => setTimeout(r, 30));      // paint the status before the walk
    // The comp and pointer passes awaited for seconds above, and a font settling
    // or an edit in that window re-keys the movement: componentDidUpdate rebuilds
    // it, gt shrinks to holes, and frameCanvas hands the walk blank canvases —
    // the silent-still bake, measured twice on the bench. Nothing walks until the
    // loop is settled again, on the same predicate, with the fresh frames.
    let s1 = this.settled3();
    if (!s1) {
      /* E6: a rebuild met mid-bake (the bake's own re-time, a late font, an edit) is waited
       * out, and the walk starts over once on the settled movement, so a bake goes through
       * whether the watch plays or not; only a movement that never settles refuses. */
      for (const t0 = Date.now(); !(s1 = this.settled3()) && Date.now() - t0 < this.REBAKE_SETTLE_MS;) await new Promise((rs) => setTimeout(rs, 100));
      if (s1 && !opts._resettled) return this._export3Body(Object.assign({}, opts, { _resettled: 1 }));
      this.setState({ status: CW('clock.not-baked-the-movement-rebuilt') });
      return;
    }
    M = s1.M; gt = s1.gt; B = s1.B; fps = s1.fps; fc = s1.fc;
    const lost1 = this.artLost3(fc);
    if (lost1) { this.setState({ status: CW('clock.not-baked-lost', { lost: lost1 }) }); return; }
    /* The plate is measured WITHOUT the carriage (hidden.cage): its orbit is not the
     * plate's motion, and pricing the plate off a swept circle refused the carriage
     * carrier on every orbital dial — then shipped the carriage frozen into the bank.
     * The carriage's own box is measured off the cage planes and priced separately. */
    const m3 = { frames: B, fps, unionPx: 0, bboxW: 0, bboxH: 0, otherB: 0, hasCage: !!M.cageAt, orbital: !!M.orbital };
    // the plate ships under its value rows and wheels, so it is walked with the sealed dial (D43 P5d.3)
    const rowsOff = compRows.length || wheelRows.length;
    const pxs = this.measureFrames3((f) => this.frameCanvas(f, { hands: 1, glass: 1, outer: 1, cage: 1, liveWords: 1, sealed: rowsOff ? 1 : 0 }, null, rowsOff ? onlyBase : undefined), m3);
    if (m3.hasCage) {
      const cb = this.measureCarriage3(gt, m3.frames);
      if (cb) { m3.carriageW = cb[0]; m3.carriageH = cb[1]; }
    }
    // measureFrames3 settles unionPx/bboxW/bboxH onto m; reading m3.un read undefined for
    // every animated dial — the walk's answer dropped on the floor, t3bake's tripwire
    // reporting it as "union 0 px", and every moving plate bake refused as stale.
    const un = m3.unionPx, bw = m3.bboxW, bh = m3.bboxH;
    // the cover is still: a texel of it over a moving plate holds that motion frozen. Said, not refused
    let frozen = 0;
    if (cover && pxs && pxs.length > 1) {
      for (let yy = 0; yy < cover.h; yy++) for (let xx = 0; xx < cover.w; xx++) {
        if (!cover.rgba[(yy * cover.w + xx) * 4 + 3]) continue;
        const pi = ((cover.y + yy) * 466 + cover.x + xx) * 4, p0 = pxs[0];
        if (pxs.some((pf) => pf[pi] !== p0[pi] || pf[pi + 1] !== p0[pi + 1] || pf[pi + 2] !== p0[pi + 2])) frozen++;
      }
    }
    this._wheelFrozen = frozen;
    this._t3 = { pxs, un, bw, bh, compRows, compB, auxRows, auxB, onlyBase, wheelRows, cover,
                 orbital: !!m3.orbital, carW: m3.carriageW | 0, carH: m3.carriageH | 0 };
    await this.t3bake(nm, fc, M, gt, B, fps, opts.send, !!opts._retimed);
  }
  /* §31's motion walk, apart from the export so the sweep page runs the same
   * code: compose the plate at every frame (white-balanced, as the bake reads it),
   * and let the OS diff them (theme@1/measure: OrbTheme.motion), settling unionPx,
   * bboxW, bboxH and the moved count onto m in place. Returns the frame pixels: the
   * bake needs frame 0 whatever the split decides, and every keyframe is one of them. */
  measureFrames3(plateAt, m) {
    const pixOf = (c) => this.wbPix(new Uint8Array(c.getContext('2d').getImageData(0, 0, 466, 466).data.slice().buffer));
    const pxs = [];
    for (let f = 0; f < m.frames; f++) pxs.push(pixOf(plateAt(f)));   // plateAt hands back a canvas
    const r = window.OrbTheme.motion(pxs);
    m.unionPx = r.unionPx; m.movedPx = r.movedPx; m.bboxW = r.bboxW; m.bboxH = r.bboxH;
    return pxs;
  }
  /* The carriage bank in DEVICE space — the kit's transform, and the only version of
   * these planes that may be priced or baked. carriagePlanes3 draws every carriage frame
   * through cageFrame(f, {k, dx, dy}): scaled by the opening (inset x dynK) about the
   * canvas centre, then nudged so the staff axis lands on a texel centre. gt[f].cage is
   * the raw ENGINE-space canvas — the carriage at full 466 scale. Shipping it against a
   * plate that WAS inset-scaled drew the cage 1/K over the geartrain it is meant to sit
   * inside, and unioned a box larger than the art; on an orbital arrow (inset 1, dynK
   * under 1) it billed 259x352 for the kit's 190x335, and the surplus is what thinned
   * the plate bank to half its tempo. One method answers the planes for both the price
   * and the bake, so the two cannot draw the row two ways again. The staff comes back as
   * T — the same texel centre the kit puts in manifest.centre and manifest.pivot. */
  carriagePlanes3(fc, B) {
    const E = window.WatchEngine, M = this.base;
    if (!M || !M.cageFrame || !M.cageAt || !fc || !(B > 0)) return null;
    const K = (fc.inset || 1) * (fc.dynK || 1), Mp = (v) => 233 + (v - 233) * K;
    const want = M.cageAt.map(Mp), T = want.map((v) => Math.round(v));
    const out = [];
    for (let f = 0; f < B; f++) {
      // unbalanced here: t3bake's reader balances every plane it ships, the carriage's too
      const c = M.cageFrame(f, { k: K, dx: T[0] + 0.5 - want[0], dy: T[1] + 0.5 - want[1] });
      if (!c) return null;
      out.push(c);
    }
    return { planes: out, pivot: T, k: K };
  }
  /* The carriage's OWN extent — the rect the row actually ships, asked of the baker rather
   * than estimated here. bakeTourbillon crops to carriageRect3: the cycle-wide union at
   * alpha > 0, padded by 2, clamped to the panel. This measure used to threshold ink at
   * alpha >= 8 and add no pad, so it billed a tight box while the bake shipped a wider
   * one — on an orbital arrow whose faint rim texels run to the canvas edge, the gap is a
   * 402x359 price against a 466x466 row, and the bake blew the slot by 2.9 MB. One
   * function deciding the rect is the only thing that keeps the two from drifting again.
   * It now asks for the device-space planes above rather than the raw cage, because a box
   * measured on art at the wrong scale prices art the bake does not ship. Answering null
   * says the cage planes carry no ink, which is the bake's own refusal to make, not this
   * measure's. */
  measureCarriage3(gt, frames) {
    const G = window.GorbBake;
    if (!G || !G.carriageRect3) return null;
    const cp = this.carriagePlanes3(this.face(), frames);
    if (!cp) return null;
    const planes = cp.planes.map((c) => ({ w: c.width, h: c.height,
      rgba: c.getContext('2d').getImageData(0, 0, c.width, c.height).data }));
    const r = G.carriageRect3(planes, { pivot: cp.pivot });
    return r ? [r[2] - r[0], r[3] - r[1]] : null;
  }
  /* §32.6: the content-aware bake serial. The serial is BOTH the device's idempotency
   * key (§5 duplicate policy: same name+geom+art+serial is a quiet re-store, same name
   * different bytes is the 409) and the hub's ?precheck=1 duplicate witness, and until
   * now it hashed only name:B:fps:carrier:carriage-flag — blind to the backdrop plate,
   * so a texture-only re-pick shipped a SAME serial and the serial-only precheck waved
   * the bytes through to the device's late geom/art refusal. The old cut was documented
   * at theme.go ("Same serial with different payload CRCs ... still reaches the
   * device's late 409"); this closes it at the source. A plate bank is the dominant
   * term in the bake and the one the author edits, so it folds every shipped plane's
   * own CRC: the plate (still or each keyframe, and a delta plate's per-frame sprites
   * via the bank), hands, shadows, the carriage frames, the comp tiles, and the pointer
   * plates. bakeClock3 is deterministic over these inputs, so re-baking an untouched
   * dial reproduces this serial exactly and the send stays a no-op; any pixel that
   * moves moves it. Geometry that carries no pixels (pivot/x/y) rides in the seed so a
   * reseat alone is not silently identical. The cadence words count too: the
   * shipped scalars (the Motion dropdown's second_sweep/tick_rate above all) and
   * the plate/carriage fps fold in at the tail, so re-picking a beat moves the
   * witness and the hub's precheck re-sends instead of calling it exact. */
  /* D41: a hand's motion as the row columns the dial reads (orb_clock3.c's v5 drive).
   * INHERIT on a path of its own is made explicit -- the seconds keep the Motion
   * dropdown's beat, hour and minute sweep -- because a hand that names its own source
   * must say when it moves. A retrograde fan's zero is written so the dial's clamp
   * (absolute, at the span) can never catch it: a clockwise fan starting past 12
   * carries its start as a negative angle. A disc turns the other way by a whole turn;
   * a slide's zero is where its travel starts and its span how far it goes. */
  /* The Hands tab's Motion block for one hand (D41). Only hour, minute and seconds
   * hands move by a time value the drive twin reads; the rest show no block. */
  setMotion(id, patch) { const hc = this.handComp(id) || {}; this.setHand(id, { motion: { ...(hc.motion || {}), ...patch } }); }
  /* A hand's inspector, in the kit's own rows like every other part (owner, 2026-11-05: one
   * kind of element, one kind of pane). r is the hand's view model (renderVals0's handRows):
   * its handlers take an event, so each kit row hands them one. Sections: what it shows, where
   * it stands, how it moves, how it looks, and its artwork. */
  /* The hand generator's Shape fold (hand-gen, docs/specs/hand-gen-design.md): the numbers a
   * Generated hand is drawn from, each shown at the value the engine draws when it is unset. */
  setGen(id, patch) {
    const hc = this.handComp(id) || {}, g = Object.assign({}, hc.gen || {}, patch);
    Object.keys(g).forEach((k) => { if (g[k] == null || g[k] === '') delete g[k]; });
    this.setHand(id, { gen: g });
  }
  genFields(hc, K, len, w) {
    const { H, Rg, Sl, Ch, Nt } = K, E = WatchEngine, g = hc.gen || {}, id = hc.id, put = (k) => (v) => this.setGen(id, { [k]: +v });
    const n = (v, d) => (v != null && v !== '' && isFinite(+v) ? +v : d), tipW = n(g.tipW, 0.4 * w), tail = n(g.tail, 0.16 * len), W = g.weight || null;
    const F = [H(CW.label('clock.shape')),
      Rg(CW.label('clock.tip-width'), +tipW.toFixed(1), 0.5, 30, 0.5, put('tipW'), tipW.toFixed(1) + 'px'),
      Rg(CW.label('clock.tail'), +tail.toFixed(1), 0, 160, 1, put('tail'), tail ? tail.toFixed(0) + 'px' : 'none'),
      Rg(CW.label('clock.tail-end-width'), +n(g.tailW, tipW).toFixed(1), 0.5, 30, 0.5, put('tailW'), n(g.tailW, tipW).toFixed(1) + 'px'),
      Ch(CW.label('clock.taper'), g.straight ? 'straight' : 'pivot', [{ v: 'pivot', label: CW('clock.widest-at-the-pivot') }, { v: 'straight', label: CW('clock.one-straight-taper') }], (v) => this.setGen(id, { straight: v === 'straight' ? true : null })),
      Rg(CW.label('clock.round-ends'), n(g.round, 1), 0, 1, 0.05, put('round'), Math.round(n(g.round, 1) * 100) + '%'),
      Rg(CW.label('clock.hollow'), n(g.hollow, 0), 0, E.GEN_HOLLOW_MAX, 0.05, (v) => this.setGen(id, { hollow: +v > 0 ? +v : null }), n(g.hollow, 0) ? Math.round(n(g.hollow, 0) * 100) + '%' : 'solid'),
      Sl(CW.label('clock.weight'), W ? W.shape || 'round' : 'none', [{ v: 'none', label: CW('clock.none') }, ...Object.entries(E.GEN_WEIGHTS).map(([v, label]) => ({ v, label: optName(E.GEN_WEIGHTS, v, label) }))],
        (v) => this.setGen(id, { weight: v === 'none' ? null : Object.assign({}, ((this.handComp(id) || {}).gen || {}).weight || {}, { shape: v }) }))];
    if (W) {
      const r = n(W.r, 1.6 * w), at = n(W.at, -tail), wNow = () => ((this.handComp(id) || {}).gen || {}).weight || {}, wput = (k) => (v) => this.setGen(id, { weight: Object.assign({}, wNow(), { [k]: +v }) });
      F.push(Rg(CW.label('clock.weight-size'), +r.toFixed(1), 0.5, 40, 0.5, wput('r'), r.toFixed(1) + 'px'),
        Rg(CW.label('clock.weight-at'), +at.toFixed(0), -160, 240, 1, wput('at'), (at > 0 ? CW('clock.value-px-toward-the-tip', { value: at.toFixed(0) }) : (at < 0 ? CW('clock.value-px-along-the-tail', { value: (-at).toFixed(0) }) : CW('clock.on-the-pivot')))));
    }
    F.push(Nt('', CW('clock.drawn-in-the-editor-into-the-same')));
    return F;
  }
  handFields(r, K, hc) {
    const { H, Rg, Sl, Ch, Nt, Tx, Fi, Cv, Co, mk } = K, E = WatchEngine, ev = (f) => (v) => f({ target: { value: v } });
    const opts = (list) => (list || []).map((o) => ({ v: o.v, label: o.label })), selOf = (list, d) => ((list || []).find((o) => o.sel) || { v: d }).v;
    const F = [];
    F.push(this.nameField(hc, r.defaultName, Tx));
    F.push(H(CW.label('clock.reading')), Sl(CW.label('clock.shows'), selOf(r.showsOpts), opts(r.showsOpts), ev(r.onShows)));
    if (r.isGmt) F.push(r.offsetArc ? Nt(CW.label('clock.zone-offset'), CW('clock.zone-offset-needs-a-full-turn'))
      : Rg(CW.label('clock.zone-offset'), r.offset, -12, 14, 1, (v) => r.onOffset({ target: { value: v } }), r.offsetText));
    if (r.showsNote) F.push(Nt('', r.showsNote));
    F.push(H(CW.label('clock.placement')), Sl(CW.label('clock.aligned-to'), selOf(r.hostOpts, 'dial'), opts(r.hostOpts), ev(r.onHost)),
      Nt('', CW('clock.the-centre-this-hand-stands-about')),
      Rg(CW.label('clock.angle'), r.posAngle, 0, 359, 1, r.onAngle, r.posAngle + '\u00b0'), Rg(CW.label('clock.distance'), r.posDist, 0, 220, 0.5, r.onDist, r.posDist + 'px'));
    if (r.canFit) F.push(mk({ key: 'clock.fit', label: CW('clock.fit'), isChips: true, opts: [{ label: r.fitLabel, bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--fg)', pick: r.onFit }] }),
      Nt('', CW('clock.copies-the-face-s-arc-track-or-zero')));
    if (r.canMove) {
      // the plain name is Zion's, the grey tag the engine's own (§3.4): a rewording cannot move it
      F.push(H(CW.label('clock.motion')), Sl(CW.label('clock.path', { tag: E.MOTION_PATHS[selOf(r.pathOpts, 'rotate')] || '' }), selOf(r.pathOpts, 'rotate'), opts(r.pathOpts), ev(r.onPath)));
      if (!r.isRetro && !r.isSlide) F.push(Sl(CW.label('clock.direction'), selOf(r.dirOpts, 'auto'), opts(r.dirOpts), ev(r.onDir)));
      if (r.showStart) F.push(Rg((r.isDisc ? CW.label('clock.index-at') : CW.label('clock.zero')), r.startVal, -180, 359, 1, (v) => r.onStart({ target: { value: v } }), r.startVal + '\u00b0'));
      if (r.isRetro) F.push(Rg(CW.label('clock.start'), r.aVal, 0, 359, 1, (v) => r.onA({ target: { value: v } }), r.aVal + '\u00b0'), Rg(CW.label('clock.sweep'), r.bVal, -330, 330, 1, (v) => r.onB({ target: { value: v } }), (r.bVal < 0 ? CW('clock.value-anticlockwise', { value: -r.bVal }) : CW('clock.bval', { bval: r.bVal }))));
      if (r.isSlide) F.push(Rg(CW.label('clock.track-angle'), r.trackAngle, 0, 359, 1, (v) => r.onTrackAngle({ target: { value: v } }), r.trackAngle + '\u00b0'),
        Rg(CW.label('clock.from'), r.aVal, -220, 220, 1, (v) => r.onA({ target: { value: v } }), r.aVal + 'px'), Rg(CW.label('clock.travel'), r.bVal, -440, 440, 1, (v) => r.onB({ target: { value: v } }), (r.bVal < 0 ? CW('clock.value-px-back', { value: -r.bVal }) : CW('clock.bval-px', { bval: r.bVal }))));
      /* E1 (owner, 2026-11-26): how it moves, on the hand. A seconds hand keeps its choices (a
       * sweep, the ticks a second, stop-to-go); any other hand sweeps or jumps once a unit. */
      // the grey tag is the engine's own cadence name (§3.4), so a rewording cannot move it
      F.push(Ch(CW.label('clock.moves', { tag: r.moveTag || '' }), r.moveVal, r.moveOpts, r.onMove));
      if (r.moveNote) F.push(Nt('', r.moveNote));
      if (!r.stepsOff) F.push(Rg(CW.label('clock.steps'), r.steps, 1, 8, 1, (v) => r.onSteps({ target: { value: v } }), CW('clock.steps-a-unit', { steps: r.steps })));
      if (!r.easeOff) F.push(Rg((r.isRetro || r.isSlide ? CW.label('clock.flyback') : CW.label('clock.settle')), r.ease, 0, 1000, 10, (v) => r.onEase({ target: { value: v } }), (r.ease ? CW('clock.ease-ms', { ease: r.ease }) : CW('clock.none-2'))), Nt('', r.easeTip));
      if (r.showCalib) F.push(mk({ key: 'clock.calibrate', label: CW('clock.calibrate'), isChips: true, opts: [{ label: r.calibLabel, bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--fg)', pick: r.onCalib }] }),
        Nt('', CW('clock.set-from-the-art-click-where-the')));
    }
    F.push(...this.scaleFields(hc, K));
    // E1 (owner, 2026-11-26): the hand's whole look is its own -- no hand set behind it. A seconds
    // hand's style IS its seconds shape (the seconds list): no separate seconds style
    F.push(H(CW.label('clock.look')));
    if (r.isSec) F.push(Sl(CW.label('clock.style'), selOf(r.secOpts), opts(r.secOpts), ev(r.onSec)));
    // Look as pictures (clock-bench-phase1 §5.1, P2-2): each hand style its own thumbnail, in this
    // hand's own finish; a marker or a generated hand has none and shows as a letter
    else F.push(Sl(CW.label('clock.style'), selOf(r.styleOpts), opts(r.styleOpts).map((o) => (E.HAND_STYLES[o.v] ? Object.assign(o, { draw: this.cb('styleEls', o.v, (i) => this.drawStyleOpt(i)) }) : o)), ev(r.onStyle)));
    // owner, 2026-11-06: px, the same wherever the hand is aligned; an indicator's length is how
    // far out from the arbour it sits, its width its size
    F.push(Rg((r.isMarker ? CW.label('clock.distance') : CW.label('clock.length')), r.lenPx, 0, 240, 0.5, r.onLenPx, r.lenPx + 'px'),
      Nt('', (r.isMarker ? CW('clock.how-far-from-the-arbour-the') : CW('clock.arbour-to-tip-an-uploaded-picture-is'))));
    if (r.showWid) F.push(Rg((r.isMarker ? CW.label('clock.size') : CW.label('clock.width')), r.widPx, 0.3, r.isMarker ? 30 : 24, 0.1, r.onWidPx, r.widPx + 'px'));
    if (!r.isMarker && !r.hasArt) F.push(Rg(CW.label('clock.cap'), r.capPx, 0, 16, 0.1, r.onCapPx, r.capPx ? r.capPx + 'px' : 'none'));
    if (hc && hc.style === 'gen' && !r.hasArt) F.push(...this.genFields(hc, K, +r.lenPx || 100, +r.widPx || 6));
    F.push(Sl(CW.label('clock.finish'), selOf(r.finOpts), opts(r.finOpts), ev(r.onFinish)), Sl(CW.label('clock.shading'), selOf(r.shadeOpts), opts(r.shadeOpts), ev(r.onShade)),
      Sl(CW.label('clock.lume'), selOf(r.lumeOpts), opts(r.lumeOpts), ev(r.onLume)));
    /* owner, 2026-11-21: a drawn hand in any colour, with an outline, or as its outline alone
     * (Colour: None) -- Orb Studio's hands. A picture hand is its picture: neither applies. */
    if (!r.hasArt && Co && hc) {
      const ol = hc.outline || null, ow = ol ? +ol.width || 0 : 0;
      F.push(Co(CW.label('clock.colour'), hc.color, (v) => this.setHand(hc.id, { color: E.isHex(v) || v === 'none' ? v : null }), CW('clock.finish'), undefined, { none: true, addr: 'comp:' + hc.id + '/color' }),
        Rg(CW.label('clock.outline'), ow, 0, 12, 0.5, (v) => this.setHand(hc.id, { outline: +v > 0 ? Object.assign({}, ol || {}, { width: +v, color: (ol && ol.color) || '#000000' }) : null }), ow ? ow + 'px' : 'none'));
      if (ow) F.push(Co(CW.label('clock.outline-colour'), ol.color, (v) => this.setHand(hc.id, { outline: Object.assign({}, ol, { color: E.isHex(v) ? v : '#000000' }) }), CW('clock.black'), null, { addr: 'comp:' + hc.id + '/outline' }),
        Ch(CW.label('clock.outline-sits'), ol.at === 'out' ? 'out' : 'mid', [{ v: 'mid', label: CW('clock.on-the-edge') }, { v: 'out', label: CW('clock.outside-it') }], (v) => this.setHand(hc.id, { outline: Object.assign({}, ol, { at: v === 'out' ? 'out' : undefined }) })));
      if (hc.color === 'none') F.push(Nt('', CW('clock.colour-none-draws-the-hand-as-its')));
    }
    if (hc && hc.id != null) F.push(...this.shadowFields(hc, K, r), ...this.copyFields(hc, K));
    F.push(H(CW.label('clock.artwork')), Fi(CW.label('clock.picture'), r.onArtFile, r.artLabel, 'image/png,image/svg+xml', r.onArtLib), Nt('', r.artNote));
    if (r.hasArt) {
      F.push(Cv(CW.label('clock.pivot'), r.artRef, 112, 96, r.onArtDown, r.onArtMove, CW('clock.click-or-drag-to-set-the-pivot-the')),
        Rg(CW.label('clock.facing'), r.rot0, 0, 359, 1, (v) => r.onRot0({ target: { value: v } }), r.rot0 + '\u00b0'),
        Rg(CW.label('clock.zoom'), r.zoom, 0.05, 4, 0.05, (v) => r.onZoom({ target: { value: v } }), r.zoom.toFixed(2) + '\u00d7'),
        mk({ label: ' ', isChips: true, opts: [['\u221215\u00b0', r.onFacingDown], ['+15\u00b0', r.onFacingUp], [CW('clock.facing-to-12'), r.onFacingReset], [CW('clock.pivot-on-the-hub-ink'), r.onPivotHub], [CW('clock.pivot-at-the-centre'), r.onPivotCentre], [CW('clock.back-to-the-drawn-hand'), r.onArtClear]]
          .map(([label, pick]) => ({ label, bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--fg)', pick })) }));
    }
    return F;
  }
  /* E1 (owner, 2026-11-26): the hand's OWN shadow -- whether it casts one, its distance, softness,
   * opacity and colour. Its direction is the watch's one light (Light). A seconds hand also
   * carries the bake's seconds-shadow smoothing (§49.15: the dearest smoothing on the dial, so
   * the author's choice; one flag the bake reads for every seconds hand). */
  shadowFields(hc, K, r) {
    const { H, Rg, Ch, Nt, Co } = K, E = WatchEngine, id = hc.id, sh = this.lookOf(hc).shadow, put = (k) => (v) => this.setHandShadow(id, { [k]: +v });
    const F = [H(CW.label('clock.shadow')),
      Ch(CW.label('clock.casts-a-shadow'), sh.off ? 'off' : 'on', [{ v: 'off', label: CW('clock.off') }, { v: 'on', label: CW('clock.on') }], (v) => this.setHandShadow(id, { off: v === 'off' ? true : null }))];
    if (!sh.off) {
      F.push(Rg(CW.label('clock.shadow-distance'), sh.dist, 0, 3, 0.05, put('dist'), sh.dist.toFixed(2) + '×'),
        Rg(CW.label('clock.shadow-softness'), sh.blur, 0, 3, 0.05, put('blur'), sh.blur.toFixed(2) + '×'),
        Rg(CW.label('clock.shadow-opacity'), sh.op, 0, 2, 0.05, put('op'), Math.round(sh.op * 100) + '%'));
      if (Co) F.push(Co(CW.label('clock.shadow-tint'), sh.color, (v) => this.setHandShadow(id, { color: E.isHex(v) ? v : null }), CW('clock.black'), null, { addr: 'comp:' + id + '/shadow' }));
      if (r && r.isSec) F.push(Ch(CW.label('clock.smooth-seconds-shadow'), +this.cfg().shSmooth === 1 ? 'on' : 'off', [{ v: 'off', label: CW('clock.off') }, { v: 'on', label: CW('clock.on') }], (v) => this.setCfg('shSmooth', v === 'on' ? 1 : 0)));
    }
    F.push(Nt('', CW('clock.hand-shadow-note')));
    return F;
  }
  /* E1: "Copy this look to…" -- a box per other hand and one for all of them; Copy writes this
   * hand's look (style, finish, colour, outline, shading, lume, shadow) onto each ticked hand,
   * and every hand stays its own after (no link is kept). */
  copyFields(hc, K) {
    const { H, Nt, mk } = K, id = String(hc.id), D = this.design(), comps = D.comps || [];
    const others = comps.filter((c) => c.type === 'hand' && String(c.id) !== id);
    if (!others.length) return [];
    const ct = this.state.copyTo && this.state.copyTo.src === id ? this.state.copyTo.ids : {}, n = others.filter((c) => ct[String(c.id)]).length, all = n === others.length;
    const box = (on, label, pick) => ({ label: (on ? '☑ ' : '☐ ') + label, bg: on ? 'var(--prim)' : 'var(--raise)', bd: on ? 'var(--prim)' : 'var(--line-2)', fg: on ? 'var(--prim-fg)' : 'var(--fg)', pick });
    const set = (ids) => this.setState({ copyTo: { src: id, ids } });
    const flip = (hid) => () => { const o = { ...ct }; if (o[hid]) delete o[hid]; else o[hid] = 1; set(o); };
    const boxes = [box(all, CW('clock.all-hands'), () => set(all ? {} : others.reduce((o, c) => { o[String(c.id)] = 1; return o; }, {})))]
      .concat(others.map((c) => box(!!ct[String(c.id)], this.partLabel3(c, comps), flip(String(c.id)))));
    // one row: a box per hand, then Copy (an action chip, lit once a box is ticked)
    const go = { label: n ? CW('clock.copy-look-to-n', { n: n }) : CW('clock.copy-look-pick'), bg: n ? 'var(--accent)' : 'var(--raise)', bd: n ? 'var(--accent)' : 'var(--line-2)', fg: n ? 'var(--prim-fg)' : 'var(--mut)',
      pick: () => (n ? this.copyLook(id, Object.keys(ct)) : this.setState({ status: CW('clock.copy-look-pick') })) };
    return [H(CW.label('clock.copy-this-look-to')), mk({ key: 'clock.copy-look-hands', label: CW('clock.copy-look-hands'), isChips: true, opts: boxes.concat([go]) }),
      Nt('', CW('clock.copy-look-note'))];
  }
  /* The accordion: every section head of a part's pane folds; the one open is the one last
   * opened for that kind of part (the first, until one is). Rows above the first head (its
   * Name) always show. */
  foldSections(fields, kind) {
    const heads = fields.filter((f) => f && f.isHead && f.label);
    if (heads.length < 2) return fields;
    const want = (this.state.secOpen || {})[kind], open = want === '' ? '' : heads.some((h) => h.label === want) ? want : heads[0].label;
    return fields.map((f) => (f && f.isHead && f.label ? Object.assign({}, f, { fold: { open: f.label === open,
      toggle: () => this.setState((st) => ({ secOpen: { ...(st.secOpen || {}), [kind]: f.label === open ? '' : f.label } })) } }) : f));
  }
  /* A hand's scale (owner, 2026-11-06): the scale it reads, drawn by the hand. One list of looks
   * -- the chapter prints, the sub-dial displays and the calendar ring that were the dial's and
   * the faces' -- each drawn for the hand's own units (twelve hours, sixty minutes or seconds, the
   * date, day, month, 24 hours) along the hand's own path (a turn, an arc, a track) from its zero
   * in its direction. Its size is set from the hand's tip (a gap) or as a radius outright. */
  setScale(id, patch) {
    const hc = this.handComp(id) || {}, sc = Object.assign({}, hc.scale || {}, patch);
    Object.keys(sc).forEach((k) => { if (sc[k] == null || sc[k] === '') delete sc[k]; });
    this.setHand(id, { scale: sc.style && sc.style !== 'none' ? sc : null });
  }
  scaleFields(hc, K) {
    const E = WatchEngine, { H, Rg, Sl, Ch, Nt, Co, Fi } = K, id = hc.id, sc = hc.scale || {}, st = sc.style || 'none', put = (k) => (v) => this.setScale(id, { [k]: v });
    const opt = (o) => Object.entries(o).map(([v, label]) => ({ v, label: optName(o, v, label) })), fam = E.scaleFamily(st), m = hc.motion || {};
    const track = m.path === 'retrograde' || m.path === 'slide';
    // a new look keeps the size, typeface, colour and figure size; the fields only one family reads go
    const pick = (v) => {
      if (v === 'none') return this.setHand(id, { scale: null });
      const keep = {}; ['at', 'radius', 'gap', 'font', 'color', 'size', 'orient', 'glow'].forEach((q) => { if (sc[q] != null) keep[q] = sc[q]; });
      if (E.scaleFamily(v) === fam) Object.assign(keep, sc);
      else if (keep.at !== 'fixed') delete keep.gap;   // from the tip: the new look's own gap
      if (keep.orient && E.scaleFamily(v) !== fam) delete keep.orient;
      this.setHand(id, { scale: Object.assign(keep, { style: v }) });
    };
    const F = [H(CW.label('clock.scale')), Sl(CW.label('clock.look'), st, opt(E.SCALE_STYLES), pick),
      Nt('', (track ? (m.path === 'slide' ? CW('clock.printed-by-this-hand-in-its-units') : CW('clock.printed-by-this-hand-in-its-units-2')) : CW('clock.printed-by-this-hand-in-its-units-3')))];
    if (st === 'none' || !fam) return F;
    const hd = ((this.face() || {}).hands || []).find((h) => h.id === id), len = hd ? +hd.len || 0 : +hc.length || 0;
    const R = Math.round(E.scaleRadius(sc, { len }) * 10) / 10, fixed = sc.at === 'fixed', gap = sc.gap != null ? +sc.gap : E.SCALE_GAP[fam];
    F.push(Ch(CW.label('clock.size-from'), fixed ? 'fixed' : 'tip', [{ v: 'tip', label: CW('clock.the-hand-s-tip') }, { v: 'fixed', label: CW('clock.a-set-radius') }],
      (v) => this.setScale(id, v === 'fixed' ? { at: 'fixed', radius: R, gap: null } : { at: null, radius: null, gap: Math.round((R - len) * 10) / 10 })));
    if (fixed) F.push(Rg(CW.label('clock.radius'), R, 8, 240, 0.5, put('radius'), CW('clock.r-px', { r: R })));
    else F.push(Rg(CW.label('clock.gap'), gap, -60, 160, 0.5, put('gap'), (gap > 0 ? CW('clock.gap-px-r-px', { gap: gap, r: R }) : CW('clock.gap-px-r-px-2', { gap: gap, r: R }))));
    F.push(Nt('', (fixed ? CW('clock.the-scale-stands-at-this-radius') : CW('clock.the-scale-stands-this-far-past-the'))));
    const faces = [{ v: '', label: CW('clock.the-look-s-own') }].concat(opt(E.TYPEFACES)), sz = (q) => (sc[q] == null ? 1 : +sc[q]);
    const figs = fam !== 'chapter' || !['batons', 'sticks', 'station', 'plots', 'framed', 'noir'].includes(st), ticksOnly = st === 'ticks';   // Fine ticks alone prints no figures
    if (fam === 'chapter') {
      F.push(Sl(CW.label('clock.figures'), sc.figures || 'all', opt(E.FIGURES), put('figures')));
      if (figs && sc.figures !== 'none') F.push(Ch(CW.label('clock.orientation'), sc.orient || (st === 'roman' ? 'radial' : 'upright'), [{ v: 'upright', label: CW('clock.upright') }, { v: 'radial', label: CW('clock.radial') }], put('orient')),
        Sl(CW.label('clock.typeface'), sc.font || '', faces, put('font')), this.ownFontRow(Fi, put('font')));
      if (sc.figures !== 'none') {
        const plots = st === 'plots' || st === 'framed' || st === 'noir';
        if (st !== 'batons') F.push(Co((plots ? CW.label('clock.plot-colour') : CW.label('clock.scale-colour')), sc.color, put('color'), (plots ? CW('clock.lume') : CW('clock.ink')), null, { addr: 'comp:' + id + '/scale/color' }));
        if (plots) F.push(Co(CW.label('clock.plot-rim'), sc.rim, put('rim'), CW('clock.silver'), null, { addr: 'comp:' + id + '/scale/rim' }));
        F.push(Rg((plots ? CW.label('clock.plot-size') : (figs ? CW.label('clock.figure-size') : CW.label('clock.marker-size'))), sz('size'), 0.5, 2, 0.05, put('size'), sz('size').toFixed(2) + '×'));
        if (st !== 'batons') F.push(Sl(CW.label('clock.finish'), sc.finish || 'print', opt(E.COMP_STYLES.flare), put('finish')));
        const sm = [{ v: '', label: CW('clock.same') }].concat(opt(E.TYPEFACES));
        if (figs) F.push(Sl(CW.label('clock.12-typeface'), sc.font12 || '', sm, put('font12')), Sl(CW.label('clock.quarters-typeface'), sc.fontQ || '', sm, put('fontQ')));
        if (st !== 'batons') F.push(Co(CW.label('clock.12-colour'), sc.color12, put('color12'), CW('clock.same'), null, { addr: 'comp:' + id + '/scale/color12' }), Co(CW.label('clock.quarters-colour'), sc.colorQ, put('colorQ'), CW('clock.same'), null, { addr: 'comp:' + id + '/scale/colorQ' }));
        F.push(Rg(CW.label('clock.12-size'), sz('size12'), 0.5, 2, 0.05, put('size12'), sz('size12').toFixed(2) + '×'), Rg(CW.label('clock.quarters-size'), sz('sizeQ'), 0.5, 2, 0.05, put('sizeQ'), sz('sizeQ').toFixed(2) + '×'));
      }
    } else if (fam === 'face') {
      if (!ticksOnly) F.push(Sl(CW.label('clock.typeface'), sc.font || '', faces, put('font')), this.ownFontRow(Fi, put('font')), Ch(CW.label('clock.weight'), sc.weight || 'bold', [{ v: 'bold', label: CW('clock.bold') }, { v: 'regular', label: CW('clock.regular') }, { v: 'italic', label: CW('clock.italic') }], (v) => this.setScale(id, { weight: v === 'bold' ? null : v })),
        Ch(CW.label('clock.orientation'), sc.orient || 'upright', [{ v: 'upright', label: CW('clock.upright') }, { v: 'radial', label: CW('clock.radial') }], put('orient')),
        Rg(CW.label('clock.figure-size'), sz('size'), 0.6, 1.6, 0.05, put('size'), Math.round(sz('size') * 100) + '%'));
      F.push(Co(CW.label('clock.scale-colour'), sc.color, put('color'), CW('clock.ink'), null, { addr: 'comp:' + id + '/scale/color' }));
    } else {
      F.push(Co(CW.label('clock.scale-colour'), sc.color, put('color'), CW('clock.ink'), null, { addr: 'comp:' + id + '/scale/color' }), Sl(CW.label('clock.typeface'), sc.font || '', faces, put('font')), this.ownFontRow(Fi, put('font')),
        Ch(CW.label('clock.orientation'), sc.orient || 'upright', [{ v: 'upright', label: CW('clock.upright') }, { v: 'radial', label: CW('clock.radial') }], put('orient')),
        Rg(CW.label('clock.label-size'), sz('size'), 0.6, 2.6, 0.05, put('size'), sz('size').toFixed(2) + '×'),
        Ch(CW.label('clock.labels'), sc.between ? 'between' : 'ontick', [{ v: 'ontick', label: CW('clock.on-the-lines') }, { v: 'between', label: CW('clock.between-the-lines') }], (v) => this.setScale(id, { between: v === 'between' ? true : null })));
    }
    if (track && fam !== 'face') F.push(Nt('', CW('clock.along-an-arc-or-a-track-this-look', { scalestyles: E.SCALE_STYLES[E.TRACK_OF[st]] || CW('clock.classic') })));
    // clock-yes 20 (Y2): a glow behind the print -- colour, softness, strength, at the
    // section's foot (Fine-tune depth; the plumbing that folds tiers is P2-1, unlanded).
    // A new glow starts on the print's own colour, or the engine's lume ink when the print
    // takes the dial's ink; blur and strength read the engine's own defaults (canonScale).
    {
      const gw = sc.glow || null;
      const putG = (patch) => this.setScale(id, { glow: patch === null ? null : Object.assign({ color: E.isHex(sc.color) ? sc.color : E.LUME_INK, blur: 3, opacity: 0.8 }, gw || {}, patch) });
      F.push(Co(CW.label('clock.glow-colour'), gw ? gw.color : 'none', (v) => putG(/^#[0-9a-f]{6}$/i.test(v) ? { color: v } : null), CW('clock.none'), null, { none: true, noAuto: true, addr: 'comp:' + id + '/scale/glow' }));
      if (gw) F.push(Rg(CW.label('clock.glow-softness'), +gw.blur || 3, 0.5, 8, 0.5, (v) => putG({ blur: +v }), CW('clock.value-px', { value: +gw.blur || 3 })),
        Rg(CW.label('clock.glow-strength'), gw.opacity == null ? 0.8 : +gw.opacity, 0.05, 1, 0.05, (v) => putG({ opacity: +v }), Math.round((gw.opacity == null ? 0.8 : +gw.opacity) * 100) + '%'),
        Nt('', CW('clock.a-soft-light-behind-the-print')));
    }
    return F;
  }
  /* A part's Name row: it shows the name the part goes by; typing sets it, and clearing it
   * (or typing the default back) returns the part to its default name. */
  nameField(c, dflt, Tx) {
    const f = Tx(CW.label('clock.name'), c.name || dflt, (v) => { const t = String(v || '').trim(); this.setComp(c.id, { name: t && t !== dflt ? t : null }); });
    return Object.assign(f, { tip: CW('clock.what-this-part-is-called-in-layers', { dflt: dflt }) });
  }
  motionProps(id, hc, kind, ready, mark) {
    const E = WatchEngine;
    if (!ready || !kind || !E.MOTION_PATHS) return { canMove: false };
    // owner, 2026-11-05: every path is every hand's, wherever it stands; a face only draws
    const m = hc.motion || {}, path = m.path || 'rotate', cad = m.cadence || 'inherit';
    const paths = Object.keys(E.MOTION_PATHS).map((v) => ({ v, label: CW('path.' + v) }));
    const retro = path === 'retrograde', slide = path === 'slide', disc = path === 'disc';
    const g = slide ? E.slideGeom(m) : null;
    const note = (E.MOTION_PATHS[path] || path).split(' \u00b7 ')[0] + ' \u00b7 ' + (cad === 'inherit' ? ((kind === 'second' ? CW('clock.the-dial-s-beat-2') : CW('clock.sweep-2'))) : (E.CADENCES[cad] || cad).toLowerCase()) + (cad === 'step' ? ' ' + (+m.steps || 1) + '/unit' : '');
    const num = (f) => (e) => { const v = e.target.value === '' ? null : +e.target.value; this.setMotion(id, { [f]: v }); };
    /* E1 (owner, 2026-11-26): Moves, the hand's own. A seconds hand: a sweep, the ticks a second
     * the dial can beat (8 and 12 where its rate holds them), or stop-to-go; the beat hand's choice
     * is the dial's beat. Any other hand: Sweep or Jump (a legacy Step stays offered where set). */
    const sec = kind === 'second', D = this.design(), beat = sec ? this.beatHand(D) : null, fps = this.budget().fps;
    const moveOpts = sec ? [{ v: 'sweep', label: CW('clock.sweep') }, { v: '1', label: CW('clock.1-tick-s') }, { v: '2', label: '2 / s' }, { v: '4', label: '4 / s' }]
      .concat(fps >= 8 ? [{ v: '8', label: '8 / s' }] : [], fps >= 12 ? [{ v: '12', label: '12 / s' }] : [], [{ v: 'stop', label: CW('cadence.stop-to-go') }])
      : [{ v: 'sweep', label: CW('clock.sweep') }, { v: 'jump', label: CW('cadence.jump') }].concat(cad === 'step' ? [{ v: 'step', label: CW('cadence.step') }] : []);
    const moveVal = sec ? this.secMotionOf(hc) : cad === 'jump' ? 'jump' : cad === 'step' ? 'step' : 'sweep';
    if (sec && !moveOpts.some((o) => o.v === moveVal)) moveOpts.splice(moveOpts.length - 1, 0, { v: moveVal, label: moveVal + ' / s' });
    const isBeat = !!(beat && String(beat.id) === String(id));
    const secs = sec ? (D.comps || []).filter((c) => c.type === 'hand' && c.shows === 'second') : [];
    const rates = secs.map((c) => this.secMotionOf(c)).filter((v) => /^[2-9]|^1[0-9]/.test(v));
    const moveNote = sec ? [isBeat ? CW('clock.moves-beat-note') : '', new Set(rates).size > 1 ? CW('clock.two-seconds-hands-step-at-different') : ''].filter(Boolean).join(' ')
      : (cad === 'jump' ? CW('clock.moves-jump-note') : '');
    return {
      canMove: true, motionNote: note, path, isRetro: retro, isSlide: slide, isDisc: disc,
      moveOpts, moveVal, moveNote, moveTag: cad !== 'inherit' ? E.CADENCES[cad] || '' : '', onMove: (v) => (sec ? this.setSecMotion(id, v) : this.setStepMotion(id, v)),
      pathOpts: mark(paths, path),
      // a new path starts from where the hand reads: a fan from 12 over half a turn, a track 150 px
      onPath: (e) => { const v = e.target.value; this.setMotion(id, v === 'retrograde' ? { path: v, start: m.start != null ? m.start : 270, span: m.span != null ? m.span : 180 }
        : v === 'slide' ? { path: v, angle: +m.angle || 0, travel: m.travel != null ? m.travel : 150, from: m.from != null ? m.from : null } : { path: v }); },
      showMotionNums: retro || slide || disc || cad === 'step' || cad === 'jump',
      aLabel: (slide ? CW('clock.from') : CW('clock.start')), aVal: slide ? Math.round(g[0]) : (+m.start || 0),
      aTip: (slide ? CW('clock.where-the-travel-starts-px-from-the') : (retro ? CW('clock.where-the-sweep-starts-degrees') : (disc ? CW('clock.the-fixed-index-the-disc-is-read') : CW('clock.only-a-sweep-a-disc-or-a-slide')))),
      onA: num(slide ? 'from' : 'start'),
      bLabel: (slide ? CW('clock.travel') : CW('cadence.sweep')), bVal: slide ? Math.round(g[1]) : retro ? (m.span != null ? +m.span : 180) : 0, bOff: !(retro || slide),
      bTip: (slide ? CW('clock.how-far-the-slide-travels-across-the') : CW('clock.how-far-it-sweeps-across-the-whole')),
      onB: num(slide ? 'travel' : 'span'),
      trackAngle: +m.angle || 0, onTrackAngle: num('angle'),
      steps: +m.steps || 1, stepsOff: sec || cad !== 'step', onSteps: (e) => this.setMotion(id, { steps: Math.max(1, Math.min(8, +e.target.value | 0)) }),
      // D41 ease: a settle needs a jump or a step slower than the second; a flyback a sweep or a slide
      easeOff: !(((cad === 'jump' || cad === 'step') && kind !== 'second') || retro || slide),
      ease: +m.ease || 0,
      easeTip: (retro || slide ? CW('clock.flyback-how-long-the-hand-takes-to') : CW('clock.settle-the-small-overshoot-after')),
      onEase: (e) => this.setMotion(id, { ease: Math.max(0, Math.min(1000, +e.target.value | 0)) }),
    };
  }
  driveCols3(kind, m) {
    const E = WatchEngine, dom = E.DRIVE_DOM && E.DRIVE_DOM[kind];
    if (!dom || !E.motionOn(m)) return null;
    const path = m.path || 'rotate', vmax = dom[1], CAD = { inherit: 0, sweep: 1, step: 2, jump: 3, 'stop-to-go': 4 };
    let cad = m.cadence || 'inherit', carg = 0;
    if (cad === 'inherit' && path !== 'rotate') {
      const t = this.cfg().tick;
      if (kind === 'second' && t && t !== 'sweep') { cad = 'step'; carg = Math.max(1, +t | 0); } else cad = 'sweep';
    } else if (cad === 'step') carg = Math.max(1, +m.steps | 0);
    else if (cad === 'stop-to-go') carg = Math.round(+m.p || 585);
    const v0 = dom[2] || 0;
    const out = { src: dom[0], vmin: v0, vmax: v0 + vmax, cadence: CAD[cad], cad_arg: carg, path,
                  ease: Math.max(0, Math.min(1000, Math.round(+m.ease || 0))) };
    const st = Math.round((((+m.start || 0) % 360) + 360) % 360 * 10);
    if (path === 'retrograde') {
      const sp = Math.round((m.span != null ? +m.span : 180) * 10);
      Object.assign(out, { motion: 'retrograde', span: sp, zero: sp >= 0 ? (st > 0 ? st - 3600 : 0) : st });
    } else if (path === 'disc') Object.assign(out, { motion: 'rotate', span: -3600, zero: st });
    else if (path === 'slide-x' || path === 'slide-y') { const g = E.slideGeom(m); Object.assign(out, { motion: path, span: Math.round(g[1]), zero: Math.round(g[0]) }); }
    // a slider face's track (D43 P5d.2): any angle, split into the row's dx/dy by the baker
    else if (path === 'slide') { const g = E.slideGeom(m); Object.assign(out, { motion: 'slide-x', angle: +m.angle || 0, span: Math.round(g[1]), zero: Math.round(g[0]) }); }
    else Object.assign(out, { motion: 'rotate', span: 3600, zero: 0 });
    return out;
  }
  /* D43 P5c: where each hand ships. The first hour, minute and seconds hand on the dial's
   * own arbour keep the baker's hand slots (0, 1, 2), unless it slides -- the dial turns hand
   * layers and slides only pointers. */
  handSeats3(D) {
    const seat = {};
    ['hour', 'minute', 'second'].forEach((k, i) => {
      // a hand the author reversed, re-zeroed, moved off the centre or set sliding (D43 P5d.2)
      // rides the pointer table, whose rows carry a signed span, their own pivot and a lifted
      // rest pose; the slots keep the plain clockwise turn about the dial's centre
      const h = (D.comps || []).find((c) => c.type === 'hand' && (c.host || 'dial') === 'dial' && c.shows === k && !(+c.dist)
        && !(c.motion && (c.motion.path === 'slide' || c.motion.path === 'slide-x' || c.motion.path === 'slide-y'))
        && (c.dir || (D.dir === 'ccw' ? 'ccw' : 'cw')) !== 'ccw' && !(+c.start));
      if (h) seat[h.id] = i;
    });
    return seat;
  }
  /* v1.9.5 D4: the pointer rows a design ships (pointerRows3's count: every drawn hand without one
   * of the centre's three slots), and the count once a part of `type` is added on `host` the way
   * addComp adds it: a hand that cannot take a free slot is one more, and a sub-dial comes with its
   * own small seconds hand, always a pointer. The Add a part card refuses before the cap is passed. */
  pointerCount3(D) {
    const seat = this.handSeats3(D), drawn = {}; (((this.face() || {}).hands) || []).forEach((h) => { drawn[h.id] = 1; });
    return (D.comps || []).filter((c) => c.type === 'hand' && seat[c.id] === undefined && (drawn[c.id] || c.id === '\u0000new')).length;
  }
  pointersAfter3(type, host, D) {
    if (type === 'subdial') return this.pointerCount3(D) + 1;
    if (type !== 'hand') return this.pointerCount3(D);
    const h0 = Object.assign({ id: '\u0000new', type: 'hand', host }, this.compDefault('hand', host, D));
    return this.pointerCount3(Object.assign({}, D, { comps: (D.comps || []).concat([h0]) }));
  }
  // a pointer row's source and value range: the dial poses it at zero + span x (units - vmin) /
  // (vmax - vmin), so a date hand runs 1..32 to land each day where the preview draws it
  POINTER3 = { hour: ['hour12', 0, 12], minute: ['minute', 0, 60], second: ['second', 0, 60], hours24: ['hour24', 0, 24], gmt: ['hour24', 0, 24], day: ['weekday', 0, 7], date: ['date', 1, 32], month: ['month', 0, 12] };
  /* D43 P5e ruling 1: every hand without a slot is its own pointer row, wherever it stands —
   * a second seconds hand, a 24-hour or GMT hand, and every hand on any sub-dial (even the
   * first): a sub-dial is a face, never a value row, so nothing is left on a plate for it.
   * One plate lifted at its rest pose, turned by the dial from its own source about its own
   * authored pivot (the engine's laid-out arbour for that hand, amendment 1). D41: a hand with
   * motion takes its drive columns, lifted frozen (freeze) so the plate is the art at zero and
   * the dial does all the moving; a bare date or day hand jumps at the boundary, cadence 3, so
   * the row moves the way the preview's TURN.date draws it; a month hand keeps the sweep, the
   * dial's month fraction being TURN.month's creep through the month. */
  pointerRows3(D, plan) {
    const E = WatchEngine, seat = this.handSeats3(D), byId = {}, rows = [], refuses = [];
    (D.comps || []).forEach((c) => { byId[c.id] = c; });
    const drawn = {}; (((this.face() || {}).hands) || []).forEach((h) => { drawn[h.id] = h; });
    (D.comps || []).forEach((c) => {
      if (c.type !== 'hand' || seat[c.id] !== undefined || !drawn[c.id]) return;
      const host = c.host && c.host !== 'dial' ? byId[c.host] : null;
      const p = this.POINTER3[c.shows];
      if (!p) { refuses.push(CW('clock.the-hand-id-shows-shows-no-source-on', { id: c.id, shows: c.shows })); return; }
      // the direction is the engine's resolution (the hand's own, else the dial's), its
      // motion is its own, and its pivot is the arbour the engine laid it out about
      const hd = drawn[c.id];
      const r = { id: c.id, type: 'hand', host: host ? host.id : 'dial', src: p[0], vmin: p[1], vmax: p[2], span: hd.dir === 'ccw' ? -3600 : 3600, zero: 0, motion: 'rotate', pivot: { x: hd.x, y: hd.y } };
      const dc = this.driveCols3(c.shows, hd.motion || c.motion);
      if (dc) Object.assign(r, dc, { freeze: true });
      /* A GMT hand with a motion of its own is lifted at its rest pose, so its zone offset is not in
       * its plane (a still one's is: it is lifted at hour 0 of its own zone). A whole turn wraps
       * t = (h - vmin) / 24, so the domain moved back by the offset, vmin = -offset mod 24, reads
       * (h + offset) / 24 round the turn on every orb. An arc clamps, so no domain carries a zone
       * across midnight; an arc takes no zone, in the editor too (gmtZone; owner, 2026-11-28). */
      const zone = WatchEngine.gmtZone(c);
      if (dc && c.shows === 'gmt' && zone && Math.abs(r.span) === 3600) { r.vmin = ((-zone % 24) + 24) % 24; r.vmax = r.vmin + 24; }
      if (!dc && (c.shows === 'date' || c.shows === 'day')) { r.cadence = 3; r.cad_arg = 0; }   // a month hand sweeps: the dial's month fraction is the preview's day-by-day creep
      rows.push(r);
    });
    const cap = window.GorbBake && window.GorbBake.caps ? window.GorbBake.caps.aux : 0;
    if (cap && rows.length > cap) refuses.push(CW('clock.rows-pointers-exceed-the-dial-s-cap', { rows: rows.length, cap: cap }));
    return { rows, refuses };
  }
  serialContent3(G, nm, B, fps, pol, opts) {
    const te = new TextEncoder();
    const parts = [te.encode(nm + ':' + B + ':' + fps + ':' + pol.carrier + (pol.carriage ? '+carriage' : ''))];
    const crc = (u8) => { if (u8 && u8.length) parts.push(new Uint8Array((G.crc32(u8) >>> 0).toString(16).padStart(8, '0').split(''))); };
    const pos = (o, tag) => parts.push(te.encode(tag + ':' + (o.x | 0) + ',' + (o.y | 0) + ',' + (o.w | 0) + ',' + (o.h | 0) + ':' + (o.pivot_x | 0) + ',' + (o.pivot_y | 0)));
    const pl = opts.plate;
    if (pl) {
      if (pl.frames) for (const fr of pl.frames) crc(fr.rgba);
      else crc(pl.rgba);
      pos(pl, 'plate');
    }
    for (const h of (opts.hands || [])) { crc(h.rgba); pos(h, 'hand' + h.slot + (h.id ? ':' + h.id : '')); }   // the id seats the hand's depth
    for (const s of (opts.shadows || [])) { crc(s.rgba); pos(s, 'sh' + s.slot); }
    if (opts.carriage) {
      const c = opts.carriage;
      for (const fr of (c.frames || [])) crc(fr.rgba);
      pos(c, 'car');
    }
    for (const cp of (opts.comps || [])) for (const s of (cp.sprites || [])) crc(s.rgba);
    for (const a of (opts.aux || [])) { if (a.plane) crc(a.plane.rgba); if (a.shadow) crc(a.shadow.rgba); pos(a, 'aux' + (a.slot | 0)); }
    for (const p of (opts.plates || [])) crc(p.rgba);
    for (const w of (opts.wheels || [])) { crc(w.rgba); pos(w, 'wheel:' + w.id + ':' + w.src + ':' + w.digit + ':' + w.cadence + ':' + w.span + ':' + w.zero + ':' + (w.ease | 0)); }
    if (opts.cover) { crc(opts.cover.rgba); pos(opts.cover, 'cover'); }
    if (opts.preview) crc((opts.preview.plane || opts.preview).rgba);   // the picker's ID photo moves the witness too
    if (opts.design) { parts.push(te.encode('|design:')); crc(opts.design); }   // P7: a design-only change is a new theme to the card
    parts.push(te.encode('|sc:' + JSON.stringify(opts.scalars || null) +
      '|pf:' + (opts.plate && opts.plate.fps ? opts.plate.fps : 0) +
      '|cf:' + (opts.carriage && opts.carriage.fps ? opts.carriage.fps : 0) +
      '|dp:' + (opts.depthOrder ? opts.depthOrder.join(',') : '') +
      '|ss:' + (opts.secShadowSmooth ? 1 : 0)));   // the switch moves only row flags, so it is named here
    let len = 0; for (const p of parts) len += p.length;
    const buf = new Uint8Array(len); let at = 0; for (const p of parts) { buf.set(p, at); at += p.length; }
    return G.crc32(buf) >>> 0;
  }
  /* The dial's words as rows (docs/specs/clock-text-design.md §4-5). A fixed set (weekday and
   * month names, the day and the month as numbers) bakes each cell as one frame per value, cut to
   * the box all its values share, at the place and through the lens compose draws them; the clock
   * picks the frame when the value changes. Any other format bakes the glyphs it can write (a
   * coverage font in the word's colour) and a label the clock writes its string into. */
  textPass3(fc, pixOf) {
    const E = WatchEngine, W = 466, C = 233;
    const flares = ((fc.lay && fc.lay.flares) || []).filter((f) => f.icon === 'datetext' && f.host !== 'plate' && f.color !== 'none');
    if (!flares.length) return null;
    const K = (fc.inset || 1) * (fc.dynK || 1);
    const lensed = (src) => { if (K === 1) return src; const c = document.createElement('canvas'); c.width = c.height = W; const x = c.getContext('2d'); x.imageSmoothingQuality = 'high'; x.translate(C, C); x.scale(K, K); x.translate(-C, -C); x.drawImage(src, 0, 0); return c; };
    const out = { fonts: [], picks: [], labels: [] };
    for (const f of flares) {
      const P = E.dt.plan(f);
      if (P.mode === 'fixed') {
        const runs = E.dt.fixedMask(f, new Date(2026, 0, 1), 'static').runs;
        for (let ri = 0; ri < runs.length; ri++) {
          const cell = runs[ri].cell; if (!cell) continue;
          const reads = cell.texts.map((_, v) => pixOf(lensed(fc.wordTile(f, { cell: ri, value: v }))));
          let x0 = W, y0 = W, x1 = -1, y1 = -1;
          reads.forEach((px) => { for (let p = 0; p < W * W; p++) if (px[p * 4 + 3]) { const x = p % W, y = (p / W) | 0; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; } });
          if (x1 < 0) continue;                                 // a cell that never draws anything (all blank)
          const w = x1 - x0 + 1, h = y1 - y0 + 1;
          const planes = reads.map((px) => { const o = new Uint8Array(w * h * 4); for (let y = 0; y < h; y++) o.set(px.subarray(((y0 + y) * W + x0) * 4, ((y0 + y) * W + x0 + w) * 4), y * w * 4); return { rgba: o, w, h }; });
          out.picks.push({ x: x0, y: y0, w, h, planes, src: cell.src, digit: cell.digit, vmin: cell.vmin });
        }
      } else {
        if (out.fonts.length >= 15) return { refuse: CW('clock.the-dial-s-words-need-more-than-15') };
        const col = fc.wordColour(f), L = E.dt.label(f, K, col), F = L.F, fi = out.fonts.length;
        // a glowing font's cells carry their colours (balanced like every plane); a plain one is coverage
        const planes = F.cells.map((cell) => { if (!cell) return null; if (F.bpp === 3) return { rgba: this.wbPix(new Uint8Array(cell)), w: F.w, h: F.h };
          const o = new Uint8Array(F.w * F.h * 4); for (let i = 0; i < cell.length; i++) { o[i * 4] = o[i * 4 + 1] = o[i * 4 + 2] = 255; o[i * 4 + 3] = cell[i]; } return { rgba: o, w: F.w, h: F.h }; });
        const c6 = /^#[0-9a-f]{6}$/i.test(col) ? col : '#ffffff', wb = this.wbPix(new Uint8Array([parseInt(c6.slice(1, 3), 16), parseInt(c6.slice(3, 5), 16), parseInt(c6.slice(5, 7), 16), 255]));   // balanced as every plane is
        out.fonts.push({ w: F.w, h: F.h, space: F.space, track: F.track, colour: '#' + [wb[0], wb[1], wb[2]].map((v) => v.toString(16).padStart(2, '0')).join(''), planes, halo: F.halo | 0, colourCells: F.bpp === 3 });
        if (L.x < 0 || L.y < 0 || L.x + L.w > W || L.y + L.h > W) return { refuse: CW('clock.the-words-id-run-off-the-glass-their', { id: f.id, w: L.w, x: L.x }) };
        // no panel: a band is plate paint (clock-text §3), so the label ships none and the orb
        // composes it onto a cleared plane (the baker's label: an empty frame, not w*h*3 clear bytes)
        out.labels.push({ x: L.x, y: L.y, w: L.w, h: L.h, panel: null, font: fi, pad: L.pad, halign: L.halign | 0, valign: L.valign | 0,
          arc: L.arc, prog: P.prog, cs: P.cs === 'asis' ? 1 : P.cs === 'lower' ? 2 : 0 });
      }
    }
    return out.picks.length || out.labels.length ? out : null;
  }
  /* A picture hand's plane, trimmed to what it shows. handSpriteAsset draws the whole upload at
   * the scale its tip needs (a 1024 px square, mostly transparent round a hand in the middle,
   * lands as a 300-400 px square), and every texel of a row is theme data the orb holds in
   * PSRAM at 3 bytes. So the row ships only the visible texels (alpha > 0) at the size the hand
   * is drawn, with a 1 px margin, and the pivot carried into the cropped plane -- the device
   * turns a row about its own pivot column wherever it sits in the plane (orb_clock3.c
   * fill_sprite), so the crop moves nothing on the glass. The pivot is kept inside the plane
   * (the row door refuses one outside it), so a hand whose arbour lies off its ink keeps the
   * strip between them. The design and the stage keep the whole picture. */
  trimArt3(c, px, py) {
    const w = c.width, h = c.height, d = c.getContext('2d').getImageData(0, 0, w, h).data;
    let x0 = w, y0 = h, x1 = -1, y1 = -1;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      if (!d[(y * w + x) * 4 + 3]) continue;
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
    }
    if (x1 < 0) return { c, w, h, px, py };            // no ink at all: the row's own refusal, not this trim's
    const M = 1;
    x0 = Math.max(0, Math.min(x0 - M, px)); y0 = Math.max(0, Math.min(y0 - M, py));
    x1 = Math.min(w - 1, Math.max(x1 + M, px)); y1 = Math.min(h - 1, Math.max(y1 + M, py));
    const tw = x1 - x0 + 1, th = y1 - y0 + 1;
    if (tw === w && th === h) return { c, w, h, px, py };
    const t = document.createElement('canvas'); t.width = tw; t.height = th;
    t.getContext('2d').drawImage(c, -x0, -y0);      // a straight copy of the stored texels
    return { c: t, w: tw, h: th, px: px - x0, py: py - y0 };
  }
  /* The seated hands and their cast shadows as bake rows (sprite, pivot, place, drive), through
   * the face's lens. One builder for the export (t3bake) and the live plan price (livePlan4), so
   * the price is of the rows the bake ships. */
  handRows3(fc, pixOf) {
    const ROLE = this.handSeats3(this.design());
    const hands = [], shadows = [];
    let oth = 0, sdx = 0, sdy = 0;
    const Dm = this.design();
    /* The opening's lens: composeLayers draws every hand through inset x dynK about the centre
     * (a narrowed case opening shrinks the whole face), so a seated hand ships through it too,
     * sprite, pivot, place and shadow. At 1 the row is the sprite as it stands. */
    const K = (fc.inset || 1) * (fc.dynK || 1), lens = (v) => 233 + (v - 233) * K;
    for (const h of (fc.hands || [])) {
      if (ROLE[h.id] === undefined || !h.sp) continue;
      const mo = (this.handComp(h.id, Dm) || {}).motion;
      if (mo && (mo.path === 'slide-x' || mo.path === 'slide-y')) continue;   // a slide rides the pointer table
      let w = Math.max(1, Math.round(h.sp.c.width * K)), hh = Math.max(1, Math.round(h.sp.c.height * K)), px = Math.round(h.sp.px * K), py = Math.round(h.sp.py * K);
      let c = document.createElement('canvas'); c.width = w; c.height = hh;
      if (K === 1) c.getContext('2d').drawImage(h.sp.c, 0, 0);
      else { const cx = c.getContext('2d'); cx.imageSmoothingQuality = 'high'; cx.drawImage(h.sp.c, 0, 0, w, hh); }
      // a picture hand, and a drawn hand the generator or an outline drew (hand-gen step 3), ship
      // trimmed; today's drawn hands keep their planes, so their bakes keep their bytes
      if (h.art || h.trim) { const t = this.trimArt3(c, px, py); c = t.c; w = t.w; hh = t.h; px = t.px; py = t.py; }
      oth += w * hh * 3;
      /* The id is the hand's name in depthOrder: without it the baker could not find a slot
       * hand in the author's stack, and Skeleton's hour rode its seconds pointer's rung. */
      const hrow = { id: h.id, slot: ROLE[h.id], rgba: pixOf(c), w, h: hh, x: Math.round(lens(h.x)) - px, y: Math.round(lens(h.y)) - py, pivot_x: px, pivot_y: py };
      /* D41: the hand's own drive. A rotation that only changes its cadence keeps the
       * slot's mapping (no source named); a fan or a disc names its source and path. The
       * standing turn rides every path: an uploaded hand's facing (artRot), which the
       * editor adds to the time angle (E.handZeroDeg) and the sprite does not carry. */
      const dc = this.driveCols3(h.kind, mo), z10 = Math.round(window.WatchEngine.handZeroDeg(h) * 10);
      if (dc) {
        hrow.drive = dc.path === 'rotate' ? { cadence: dc.cadence, cad_arg: dc.cad_arg, ease: dc.ease, zero: z10 }
          : { src: dc.src, motion: dc.motion, span: dc.span, zero: (dc.zero | 0) + z10, vmin: dc.vmin, vmax: dc.vmax, cadence: dc.cadence, cad_arg: dc.cad_arg, ease: dc.ease };
      } else if (z10) hrow.drive = { zero: z10 };
      hands.push(hrow);
      if (h.noShadow) continue;   // a disc casts nothing the device could turn with it
      /* Every seated hand casts, shadowed and unshadowed bakes being two looks
       * the author should never have to leave for a FORMAT 2 kit. The mask is
       * the same padded black blur the kit export ships (pad, blur/2, alpha),
       * and the row reads by orb_clock3.c's §25.2 projection: the device crops
       * the pivot from the hand (crop = hand centre - this x), so the light
       * offset rides the PIVOT COLUMN — centre = x + column lands the shadow's
       * centre on hand centre + (dx,dy), screen-fixed while it turns with the
       * hand, exactly what the FORMAT 2 .h record carries. */
      const sh = fc.handShadow(h), bl = sh.blur * K, pd = Math.ceil(bl * 1.5 + 2);
      const dx = Math.round(sh.dx * K), dy = Math.round(sh.dy * K);
      if (sh.alpha > 0.01) {
        const sil = document.createElement('canvas'); sil.width = w; sil.height = hh;
        const sx = sil.getContext('2d'); sx.drawImage(c, 0, 0);
        sx.globalCompositeOperation = 'source-in'; sx.fillStyle = sh.color || '#000'; sx.fillRect(0, 0, w, hh);
        const mc = document.createElement('canvas'); mc.width = w + 2 * pd; mc.height = hh + 2 * pd;
        const mx = mc.getContext('2d'); mx.globalAlpha = sh.alpha;
        if (bl > 0.1) mx.filter = 'blur(' + (bl / 2).toFixed(2) + 'px)';
        mx.drawImage(sil, pd, pd);
        shadows.push({ slot: ROLE[h.id], rgba: pixOf(mc), w: mc.width, h: mc.height,
                       x: Math.round(lens(h.x)) - px - pd, y: Math.round(lens(h.y)) - py - pd,
                       pivot_x: px + pd + dx, pivot_y: py + pd + dy });
        oth += mc.width * mc.height * 3;
        if (ROLE[h.id] === 0) { sdx = dx; sdy = dy; }   // theme-wide light = the hour hand's
      }
    }
    return { hands, shadows, oth, sdx, sdy };
  }
  /* §49.15: the plans priced live, without baking the bank. The bank is priced the way the bake
   * would see it: the plate walked frame by frame exactly as the export's motion walk composes it
   * (frameCanvas, the same layers hidden), each frame's changed box taken at the encoder's own
   * floor (DELTA_TOL, summed |dRGBA|) — and the rows that move go through the baker as the export
   * builds them (handRows3, the pointer pass, the carriage) on a blank plate, a fraction of a
   * second. estimate4 reads that section with the measured bank in place of a baked one. The walk
   * yields between frames so the editor stays live, and gives up (null) when the dial changes
   * under it. Comps and wheels are left out: still or slow rows, whose bytes the bake still checks. */
  async livePlan4(key) {
    const G = window.GorbBake;
    if (!G || !G.estimate4 || !G.bakeClock3) return null;
    const st = this.settled3();
    if (!st) return null;
    const c = this.cfg(), D = this.design(), fc = st.fc, M = st.M, B = st.B;
    const stale = () => this.live4Key() !== key || !this.settled3();
    const pixOf = (cv) => this.wbPix(new Uint8Array(cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data.slice().buffer));
    const yieldNow = () => new Promise((r) => setTimeout(r, 0));
    try {
      const plan = G.compPlan3(D.comps), pp = this.pointerRows3(D, plan), wp = G.wheelPlan3(D.comps);
      this.wheelFaces3(wp, fc.liveSeq);
      const liveIds = plan.rows.map((r) => r.id);
      const onlyBase = (D.comps || []).filter((x) => liveIds.indexOf(String(x.id)) < 0 && x.type !== 'opening' && x.type !== 'hand'
        && x.type !== 'wheel' && x.type !== 'cutout' && !(x.type === 'flare' && x.icon === 'datetext')).map((x) => String(x.id));
      const rowsOff = plan.rows.length || wp.rows.length;
      // the bank: frames as the walk composes them, each diffed as the encoder diffs it — against
      // the picture the deltas so far rebuild (rowDelta's running canvas), at its floor, so a slow
      // drift under the floor in any one step still lands once it has added up
      const T = G.DELTA_TOL || 16, rects = [], walked = [];
      let canvas = null, first = null;
      for (let f = 0; f <= B; f++) {
        const cur = f < B ? pixOf(this.frameCanvas(f, { hands: 1, glass: 1, outer: 1, cage: 1, liveWords: 1, sealed: rowsOff ? 1 : 0 }, null, rowsOff ? onlyBase : undefined)) : first;
        if (f < B) walked.push(cur);
        if (!first) { first = cur; canvas = cur.slice(); }
        else {
          let x0 = 466, y0 = 466, x1 = -1, y1 = -1;
          for (let p = 0, i = 0; p < 466 * 466; p++, i += 4) {
            if (Math.abs(cur[i] - canvas[i]) + Math.abs(cur[i + 1] - canvas[i + 1]) + Math.abs(cur[i + 2] - canvas[i + 2]) + Math.abs(cur[i + 3] - canvas[i + 3]) <= T) continue;
            const x = p % 466, y = (p / 466) | 0;
            if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
          }
          if (x1 < 0) rects.push({ w: 0, h: 0, diffx: 0, diffy: 0 });
          else {
            rects.push({ w: x1 - x0 + 1, h: y1 - y0 + 1, diffx: x0, diffy: y0 });
            for (let y = y0; y <= y1; y++) { const o = (y * 466 + x0) * 4; canvas.set(cur.subarray(o, o + (x1 - x0 + 1) * 4), o); }
          }
        }
        await yieldNow();
        if (stale()) return null;
      }
      const hr = this.handRows3(fc, pixOf);
      let auxRows = [];
      if (pp.rows.length) { const ap = await this.auxPass3(pp, onlyBase); if (ap.refuse) return null; auxRows = ap.rows; }
      // the wheels, as the bake renders them: a dial read only by its rings (Orbit, Rink) has no
      // hand to price, and was never priced live at all
      let wheelRows = [], cover = null;
      if (wp.rows.length) { const wr = this.wheelPass3(wp, onlyBase); if (wr.refuse) return null; wheelRows = wr.rows; cover = wr.cover; }
      if (stale()) return null;
      if (!hr.hands.length && !auxRows.length && !wheelRows.length) return { none: true };   // nothing moves: nothing to price
      const blank = new Uint8Array(466 * 466 * 4);
      for (let i = 3; i < blank.length; i += 4) blank[i] = 255;
      const opts = { name: 'live', serial: 0, bakedMs: 0, overlay: WatchEngine.overlayWord(D), plate: { rgba: blank, w: 466, h: 466 }, hands: hr.hands,
                     order: hr.hands.map((h) => h.slot), secShadowSmooth: +c.shSmooth === 1 };
      if (hr.shadows.length) { opts.shadows = hr.shadows; opts.scalars = { shadow_on: 1, shadow_dx: hr.sdx, shadow_dy: hr.sdy }; }
      if (auxRows.length) opts.aux = auxRows;
      if (wheelRows.length) { opts.wheels = wheelRows; if (cover) opts.cover = cover; }
      if (c.tick && c.tick !== 'sweep') opts.scalars = Object.assign(opts.scalars || {}, { second_sweep: 0, tick_rate: Math.max(1, Math.min(255, +c.tick | 0)) });
      if (M.cageAt) {
        const cp = this.carriagePlanes3(fc, B);
        if (cp && cp.planes.length > 1) {
          const cf = cp.planes.map((im) => { const cv = document.createElement('canvas'); cv.width = im.width; cv.height = im.height; cv.getContext('2d').drawImage(im, 0, 0); return { rgba: pixOf(cv), w: im.width, h: im.height }; });
          if (cf.every((q) => q.w === cf[0].w && q.h === cf[0].h))
            opts.carriage = { x: 0, y: 0, w: cf[0].w, h: cf[0].h, pivot_x: cp.pivot[0], pivot_y: cp.pivot[1],
                              degrees: G.carriageStart3(M.cageOff), fps: st.fps, frames: cf };
        }
      }
      const r = G.bakeClock3(opts);
      // the bake's own split (splitPolicy3): a plate whose motion is under the shimmer band ships
      // still, with no gears to price (Orbit's few px of balance read as a 4 fps movement)
      const still = !opts.carriage && !(window.OrbTheme.motion(walked).unionPx > (466 * 466) / 1000);
      return G.estimate4(G.verifyBundle3(r.bytes).sections[0], { bank: !still && rects.some((q) => q.w) ? rects : null, bankFps: st.fps, favour: c.favour || 'sweep' });
    } catch (e) { this._plan4Err = (e && e.stack) || String(e); return null; }
  }
  /* The plan a priced record names: once live has verified its plans (each on a bank at its own
   * tempo), the exact Plan or the Favour's best among them, so a Favour change lands at once;
   * while it is still exploring a tempo, or for a bake's own record, the estimate's pick. */
  planOf4(P4, c) {
    const G4 = window.GorbBake;
    if (P4.live && !P4.explore) return (c.plan && P4.est.plans.find((x) => G4.planKey4(x) === c.plan)) || G4.bestPlan4(P4.est.plans, c.favour || 'sweep');
    return G4.pickPlan4(P4.est, c.favour || 'sweep', c.plan || P4.key || '');
  }
  /* What the live price depends on: the priced art, the tempo and depth its bank was drawn at
   * (the plan it picks redraws the bank: Regulator's balance throws its widest rects at 5 fps,
   * not at 4), the seconds hand's mode and the shadow switch. */
  live4Key() {
    const c = this.cfg();
    // the Favour and the Plan are in it too: a new one may want a tempo not yet priced
    // v1.9.5: and whether the Timing pane is open, where the one-rate plan is priced at its own tempo
    return this.artKey(this.mvKey(1)) + '|' + this.F + '@' + this.B + '|' + c.tick + '|' + (+c.shSmooth === 1 ? 1 : 0) + '|' + (c.favour || 'sweep') + '|' + (c.plan || '') + (this.state.tab === 'timing' ? '|T' : '');
  }
  /* Re-price once the dial settles after an edit: a quarter second of quiet first, so a slider
   * drag prices once at the end, not on every step. One walk at a time. */
  /* A price that could not run now asks again by itself: the editor re-renders only on an edit
   * or a playing frame, so a request dropped while the dial was still building, or while the
   * last dial's walk was running, used to wait for the author's next edit -- a fresh Diver read
   * the 4 fps fallback until its beat was touched, then 15. */
  liveAgain(ms) { if (!this._liveRetry) this._liveRetry = setTimeout(() => { this._liveRetry = 0; this.liveSoon(); }, ms || 300); }
  liveSoon() {
    if (!this.settled3()) { if (this.live4Key() !== this._liveKey) this.liveAgain(); return; }
    const k = this.live4Key();
    if (k === this._liveKey || k === this._livePending) return;
    if (this._liveTimer) clearTimeout(this._liveTimer);
    this._livePending = k;
    this._liveTimer = setTimeout(async () => {
      this._liveTimer = 0;
      if (this._liveBusy) { this._livePending = null; this._liveQueued = true; return; }   // run when the walk in hand ends
      this._liveBusy = true;
      let e = null;
      try { e = await this.livePlan4(k); } finally { this._liveBusy = false; this._livePending = null; }
      if (this._liveQueued) { this._liveQueued = false; this.liveAgain(0); }
      if (this.live4Key() !== k) { this.liveAgain(); return; }   // the dial moved on: price it again
      this._liveKey = k;
      // a still dial: priced, at nothing. Keyed off the art and the tick, never live4Key(): that
      // reads this.F, and budget() reading it recurses (the F getter's own guard throws)
      if (e && e.none) { this._liveNone = this.artKey(this.mvKey(1)) + '|' + this.cfg().tick; this.forceUpdate && this.forceUpdate(); return; }
      if (!e) return;
      const c = this.cfg(), G4 = window.GorbBake, ak = this.artKey(this.mvKey(1)), shs = +c.shSmooth === 1 ? 1 : 0;
      /* A plan's gears redraw the bank, and the bank's rects are its price: a plan is only
       * verified by an estimate priced on a bank drawn at its own tempo (§49.15: Sector at 8 fps
       * fits only 15/15, at 15 fps only 7.5/15 — chasing each estimate's own pick flips forever).
       * Every tempo this design has been priced at is kept; a pick at a tempo not yet priced is
       * explored, and once none is left the favour chooses among the verified plans. */
      const sk = ak + '|' + c.tick + '|' + shs;
      if (!this._liveBy || this._liveBy.key !== sk) this._liveBy = { key: sk, at: {} };
      const at = this._liveBy.at, T = WatchEngine.gearTempo, K = G4.planKey4;
      at[this.F] = e;
      // every plan that fits on any bank priced so far; verified where it was priced at its own tempo
      const fitsAt = (t, x) => at[t] && at[t].policy.some((y) => y.ok && y.fps === x.fps && y.gears === x.gears);
      const seen = {}, cand = [];
      Object.keys(at).forEach((t) => at[t].policy.forEach((x) => { if (x.ok && !seen[K(x)]) { seen[K(x)] = 1; cand.push(x); } }));
      const verified = cand.filter((x) => !x.gears || fitsAt(T(x.gears), x));
      let est = e, key = '', explore = false;
      for (let left = c.plan ? cand.filter((x) => K(x) === c.plan).concat(cand) : cand.slice(); left.length; ) {
        const best = c.plan && K(left[0]) === c.plan ? left[0] : G4.bestPlan4(left, c.favour || 'sweep');
        const tt = best.gears ? T(best.gears) : this.F;
        if (!at[tt]) { key = K(best); explore = true; break; }                          // price its own tempo next
        if (!best.gears || fitsAt(tt, best)) { key = K(best); break; }                  // verified
        left = left.filter((x) => K(x) !== K(best));                                    // fails at its own tempo
      }
      /* v1.9.5 (owner): the whole watch at one rate (gears on every frame of the hands' grid) is
       * offered whenever it fits. The frontier below drops it whenever the same gears fit under
       * faster hands (5/5 under 5/15), and a one-rate plan at a faster tempo (12/12) was never
       * priced at its own tempo, because the favour's pick stopped the search. The fastest one-rate
       * candidate is verified at its own tempo: explored while the Timing pane is open or while the
       * author favours it, one tempo at a time, the slower ones kept as they verify. */
      const evenC = cand.filter((x) => G4.isEven4 && G4.isEven4(x)).sort((p, q) => q.fps - p.fps);
      let even = null;
      for (const x of evenC) {
        const tt = T(x.gears);
        if (!at[tt]) { if (!explore && (this.state.tab === 'timing' || c.favour === 'even')) { key = K(x); explore = true; } else continue; break; }
        if (fitsAt(tt, x)) { even = x; break; }
      }
      if (!explore) {
        const vf = verified.filter((x) => !verified.some((y) => y !== x && y.fps >= x.fps && y.gears >= x.gears && (y.fps > x.fps || y.gears > x.gears)));
        if (even && !vf.some((x) => K(x) === K(even))) vf.push(even);
        const chosen = vf.find((x) => K(x) === key) || verified.find((x) => K(x) === key);
        est = Object.assign({}, chosen && chosen.gears ? at[T(chosen.gears)] : e, { plans: vf.sort((p, q) => q.fps - p.fps || q.gears - p.gears), even });
      }
      (this._liveHist = this._liveHist || []).push(this.F + ':' + key);
      if (this._liveDebug) console.log('LIVE ' + this._liveHist.slice(-1)[0] + ' plans ' + e.plans.map(G4.planKey4).join(' ') + ' B ' + this.B);
      this._plan4 = { ak, tick: c.tick, shs, est, key, explore, live: true };
      this.forceUpdate();
    }, 250);
  }
  /* D43 P5e ruling 3: the stack's live band, bottom first. Walk the engine's liveSeq: a hand
   * pushes its id; a folded face pushes nothing (it rides the plate); a lifted face pushes, in
   * order, the rows of every wheel hosted under it ('wheel:<id>'), the live windows it frames
   * ('bank:<id>'), then its own still row ('comp:<id>') — so a hosted wheel's rows sit just under
   * the face and above whatever passes beneath. With nothing lifted the answer is the hand ids in
   * sequence, which is fc.handOrder exactly, so dials with no lifted face keep their depth list
   * and their bytes. An empty sequence answers null: no depthOrder on the wire. */
  depthOrder3(seq, compRows, wheelRows) {
    seq = seq || []; compRows = compRows || []; wheelRows = wheelRows || [];
    if (!seq.length) return null;
    if (!seq.some((e) => e.kind === 'sub')) return seq.filter((e) => e.kind === 'hand').map((e) => e.id);
    const dep = [];
    seq.forEach((e) => {
      if (e.kind === 'hand') { dep.push(e.id); return; }
      if (e.kind !== 'sub') return;                                         // a fold rides the plate: no row of its own
      wheelRows.forEach((r) => { if (String(r.face || r.host) === String(e.id)) dep.push('wheel:' + r.id); });
      compRows.forEach((r) => { if (String(r.host) === String(e.id)) dep.push('bank:' + r.id); });
      dep.push('comp:' + e.id);
    });
    return dep;
  }
  /* The split's other half: decide carriers off the measurement, assemble the
   * planes the bake wants, and download under the id the card will file it by.
   * A second method only because the first one holds the walk's ~8 MB of
   * frame pixels in its locals and the bake should not also hold its stack. */
  // send: 'bytes' for a quiet bake (the host's), none for Export; retimed: this is the one re-time's pass
  async t3bake(nm, fc, M, gt, B, fps, send, retimed) {
    const G = window.GorbBake;
    const { pxs, un, bw, bh, compRows, compB, auxRows, auxB, orbital, carW, carH, onlyBase, wheelRows, cover } = this._t3; this._t3 = null;
    const pixOf = (c) => this.wbPix(new Uint8Array(c.getContext('2d').getImageData(0, 0, c.width, c.height).data.slice().buffer));
    const ROLE = this.handSeats3(this.design()), Dm = this.design();
    const hr3 = this.handRows3(fc, pixOf), hands = hr3.hands, shadows = hr3.shadows;
    let oth = hr3.oth;
    const sdx = hr3.sdx, sdy = hr3.sdy;
    // D43 P5d.2: a dial whose every hand rides a fan, a slider or a sub-dial ships them all as
    // pointer rows; it is only a dial with no hand at all that has nothing to show the time
    // (an exposed ring read at its index tells the time without a hand: Orbit)
    // v1.9.5 (orchestrator ruling): a digital watch tells the time with a live line instead -- a shown
    // words line or Date window naming the hour and the minute (Component.timeLines) -- so only a dial
    // with neither a hand nor such a line is refused, and its words say both ways to fix it
    { const no = Component.noTimeRefusal(Dm, hands.length + auxRows.length + ((wheelRows && wheelRows.length) || 0)); if (no) { this.setState({ status: no }); return; } }
    /* The crystal comes home as a row. The FORMAT 3 element table never carried
     * the case or the glass, so every baked dial lost the bezel ring and the
     * reflections the preview draws above the hands. One masked plate, the engine's
     * topLayer: the glass through the face's lens, the case over it, the order the
     * editor draws and the Panel view shows. The dial's GLASS role paints it over
     * every live row. Both layers empty ships no plane. Its bytes join the policy
     * price so a dial at the cap hears the truth BEFORE the bake, not at pack. */
    let glassP = null, glassB = 0;
    if (fc.outer || fc.glass) {
      const gp = pixOf(window.WatchEngine.topLayer(fc));
      // every texel asked (v1.9.5): a glass that is only a small overlay or fine lines is still a glass
      for (let p = 3; p < gp.length; p += 4) if (gp[p] > 2) { glassB = 466 * 466 * 3; break; }
      if (glassB) glassP = { x: 0, y: 0, w: 466, h: 466, rgba: gp };
    }
    /* D43 P4b, P5e: every sub-dial face LIFTED among the hands ships as a still row at its
     * stack depth. Rendered through composeLayers with only the static discs (a live window
     * stays its own value row, placed just under the face), cropped to its ink. A folded
     * face is plate-baked and gets no still row: the ids here are exactly the seq's 'sub'
     * entries, so no stray still can ride the depth band without a place in it. */
    const stills = [], E3 = window.WatchEngine;
    const seq3 = fc.liveSeq || [];
    const lift3 = {}; seq3.forEach((e) => { if (e.kind === 'sub') lift3[String(e.id)] = 1; });
    if (seq3.some((e) => e.kind === 'sub')) {
      const L3 = E3.composeLayers(M, gt[0], fc, this.now(), { glass: 1, outer: 1 }, onlyBase);
      for (const l of (L3.live || [])) {
        if (!l.still || !lift3[String(l.id)]) continue;
        const rgba = pixOf(l.canvas), cr = G.cropLayer(rgba, 466, 466, 1);
        if (!cr) continue;
        stills.push({ id: l.id, rgba: cr.rgba, w: cr.w, h: cr.h, x: cr.offx, y: cr.offy });
        oth += cr.w * cr.h * 3;
      }
    }
    const m3p = { frames: B, fps, unionPx: un, bboxW: bw, bboxH: bh, otherB: oth + glassB, compB: compB || 0, auxB: auxB || 0,
                  hasCage: !!M.cageAt, orbital, carriageW: carW, carriageH: carH };
    let pol = G.splitPolicy3(m3p);
    if (pol.carrier === 'refuse') {
      // CE7b (v1.9.2-ED): the toast dismisses and the next status buries it; the same
      // sentence goes to the fit panel beside the red dot, where the owner is looking.
      const why = CW('clock.not-baked-sentence', { sentence: pol.sentence });
      if (window.OrbStudio && window.OrbStudio.fitReason) window.OrbStudio.fitReason(why);
      this.setState({ status: why }); return;
    }
    // a bake that went through retires the row: the dot's colour and this line agree
    if (window.OrbStudio && window.OrbStudio.fitReason) window.OrbStudio.fitReason(null);
    /* A bank the byte budget thinned re-prices the readout to the tempo that
     * actually ships, so the chip never outlives the receipt it just printed. */
    if (pol.decim > 1) this._hbFps = pol.fps;
    /* The blank-plate tripwire. D34 shipped a frozen dial because the walk read
     * blank canvases: blank diffed against blank measures no motion, so the
     * bake called the plate still and baked nothing into it. The rebuild race
     * that blanks the canvases is closed at the source by the settled3() gates
     * before and after the walk, so what is left to watch for at bake time has
     * a direct, deterministic test: a real plate paints the opaque base disc,
     * and any dial the compositor can draw carries far more full-alpha
     * coverage than the floor below, while a blank canvas carries none. This
     * reads the exact plane about to ship, so no timing can move the verdict.
     * (The check this replaces compared the walk against budgetStats rows:
     * that price charges the animated geartrain even where the shipped dial
     * hides it, so a closed calendar dial whose plate genuinely holds still
     * refused forever behind a message telling the operator to wait. 2026-10-24.) */
    {
      let ink = 0;
      const p0 = pxs[0];
      for (let i = 3; i < p0.length; i += 40) if (p0[i] === 255) ink++;
      if (ink < 1000) {
        this.setState({ status: CW('clock.not-baked-the-walked-plate-came-back') });
        return;
      }
    }
    const plate = { rgba: pxs[0], w: 466, h: 466 };
    if (pol.carrier === 'bank') {
      plate.frames = [];
      for (let k = 0; k < pol.keyframes; k++) plate.frames.push({ rgba: pxs[k * pol.decim], w: 466, h: 466 });
      plate.fps = pol.fps;
    }
    // The serial is the device's idempotency key AND the hub precheck's duplicate
    // witness, so it MUST move when the shipped pixels move. Until §32.6 it hashed
    // only name:B:fps:carrier:carriage-flag — a value blind to the backdrop plate, so
    // re-picking a texture (sandblasted to geneva strips) kept the SAME serial, the
    // hub's ?precheck=1 leg read it as "the exact theme, a no-op", let the bytes cross
    // the room, and the device's geom/art-CRC check refused late with the 409 the
    // operator called an unanswered question. The serial now folds a CRC of every plane
    // actually shipped, computed here (deterministic, so an unchanged dial re-bakes to
    // the same serial and stays a quiet no-op). Set below, once the carriage planes are
    // on opts; see serialContent3.
    const opts = { name: nm, serial: 0, overlay: WatchEngine.overlayWord(Dm),
                   // clock_view draws order[i] VERBATIM as the hand-slot id (no +1:
                   // that was FORMAT 2's show-table dialect; bake_clock.py writes raw ids too).
                   bakedMs: Date.now(), bakedS: Math.floor(Date.now() / 1000), plate, hands, order: hands.map((h) => h.slot),
                   // §49.15: the seconds hand always smooths; its turning shadow only on the switch
                   secShadowSmooth: +this.cfg().shSmooth === 1 };
    if (shadows.length) { opts.shadows = shadows; opts.scalars = Object.assign(opts.scalars || {}, { shadow_on: 1, shadow_dx: sdx, shadow_dy: sdy }); }
    // The Motion dropdown's verdict, worn on the wire.
    // A TICK names both scalars — second_sweep 0 and its own beat — so the dial
    // steps at the rate the operator picked instead of the sweep bakeClock3 would
    // otherwise default to; the GIF subdivision keeps the plate animating at full
    // tempo around the stepping hand (the strobe that buys is the documented cost).
    // A SWEEP on a dial that carries no tempo of its own — no plate bank, no
    // carriage — now names its beat too: the tempo THIS pane sampled it at. It used
    // to name nothing and let bakeClock3's floor answer, and a still dial has no
    // bank fps to borrow, so the floor shipped 1 Hz: the Station report of Oct 30,
    // a hand drawn sweeping at 15 in the pane and deadbeat on the watch. Naming the
    // tier here (not in the baker) is the honest seat, because this is the number
    // the preview ticked at. A dial that DOES carry a tempo keeps Oct 23's rule
    // untouched — bakeClock3 samples the sweep at the fastest tempo on the wire,
    // which is the carriage's own beat on an orbital dial and must not be out-named
    // by a fluid ask. Every one of these words folds into serialContent3's scalar
    // term, so re-picking the beat moves the witness and the send is no longer a
    // silent no-op (the bugfix-batch §37 finding).
    const _mo = this.cfg().tick;
    /* D41: a seconds hand that names its own cadence names the tempo too -- the dial
     * refuses a seconds row whose rhythm disagrees with the scheduler's. */
    const _sd = this.driveCols3('second', (Object.keys(ROLE).filter((id) => ROLE[id] === 2).map((id) => this.handComp(id, Dm))[0] || {}).motion);
    if (_sd && _sd.cadence) {
      opts.scalars = Object.assign(opts.scalars || {}, _sd.cadence === 1 || _sd.cadence === 4
        ? { second_sweep: 1, tick_rate: Math.max(2, Math.min(255, (this.sweepBeat3(pol) || this.devFps()) | 0)) }
        : { second_sweep: 0, tick_rate: _sd.cadence === 2 ? _sd.cad_arg : 1 });
    } else if (_mo && _mo !== 'sweep')
      opts.scalars = Object.assign(opts.scalars || {}, { second_sweep: 0, tick_rate: Math.max(1, Math.min(255, +_mo | 0)) });
    else if (pol.carrier === 'still' && !pol.carriage)
      opts.scalars = Object.assign(opts.scalars || {}, { second_sweep: 1, tick_rate: Math.max(1, Math.min(255, (this.sweepBeat3(pol) || this.devFps()) | 0)) });
    else if (this.sweepBeat3(pol))
      opts.scalars = Object.assign(opts.scalars || {}, { second_sweep: 1, tick_rate: Math.round(this.sweepBeat3(pol)) });
    const cpol = pol.carriage;
    if (cpol) {
      /* The planes come from carriagePlanes3 — the kit's own device-space draw, the
       * one this bake prices and ships. Until now this fed the
       * bake gt[k].cage, the carriage at raw engine scale, against a plate that had
       * already been inset-scaled: the row drew 1/K oversized across the geartrain it
       * sits inside, and its box was priced off art nobody ships. The staff is the
       * texel centre T, not the engine's fractional cageAt, so the dial turns the row
       * about the point the art was seated on. The start angle is NEGATED: the engine
       * previews with rotate(seconds*TAU - cageOff) and the kit publishes
       * zeroRotationDeg = -cageOff, while slot 5 ADDS this figure to the seconds angle
       * (clock_view.c's c_a = a + s_car_start_10), so the sign the preview drew with is
       * the sign the wire must not carry. It is folded into 0..35999 hundredths because
       * the C side takes it through a % that keeps a negative operand negative. */
      const cp = this.carriagePlanes3(fc, B);
      if (!cp) { this.setState({ status: CW('clock.not-baked-the-motion-split-chose-the-2') }); return; }
      const cf = [];
      let cw = 0, chh = 0, same = true;
      for (let k = 0; k < cpol.keyframes; k++) {
        const im = cp.planes[Math.min(k * cpol.decim, B - 1)];
        const w = im.width, hh = im.height;
        if (!cw) { cw = w; chh = hh; } else if (w !== cw || hh !== chh) same = false;
        const c = document.createElement('canvas'); c.width = w; c.height = hh;
        c.getContext('2d').drawImage(im, 0, 0);
        cf.push({ rgba: pixOf(c), w, h: hh });
      }
      if (!same || cf.length < 2) { this.setState({ status: CW('clock.not-baked-the-motion-split-chose-the') }); return; }
      opts.carriage = { x: 0, y: 0, w: cw, h: chh, pivot_x: cp.pivot[0], pivot_y: cp.pivot[1],
                        degrees: window.GorbBake.carriageStart3(M.cageOff),
                        fps: cpol.fps, frames: cf };
    }
    if (compRows.length) opts.comps = compRows;
    if (auxRows.length) opts.aux = auxRows;
    if (wheelRows && wheelRows.length) {
      // D43 P5e ruling 3: wheelFaces3 already named each lifted face on its row before the pass;
      // the rows travel to the baker unchanged. A disc under a face needs no cover: the face it
      // rides under is what hides it, and wheelPass3 dropped the cover when every disc rode one.
      opts.wheels = wheelRows;
      if (cover) opts.cover = cover;
    }
    if (glassP) opts.plates = [glassP];
    /* The ONE depth list: the author's hand order, bottom to top — the same list the
     * preview draws by and the layer kit ships. The baker turns it into the element
     * order column, so the rung the author set in the studio is the rung the L4
     * compositor sorts by and the glass shows. */
    /* The stack's live band, bottom first (D43 P4b, P5e): the hands, each lifted face as
     * 'comp:<id>' with the wheel rows hosted under it and the live windows it frames
     * ('bank:<id>') just under it. With nothing lifted this is handOrder exactly, so those
     * bakes do not change. */
    {
      const dep3 = this.depthOrder3(seq3, compRows, wheelRows);
      if (dep3) opts.depthOrder = dep3;
    }
    if (stills.length) opts.stills = stills;

    /* The preview rides every bake. The glass picker, the orb's own /themes page,
     * and the hub's Theme card all paint this plane, and a theme without one reads
     * as an unfinished export rather than a smaller theme. Keyframe 0 at the
     * design pose, so this line cannot drift the serial the next fold computes. */
    /* The dial's words (docs/specs/clock-text-design.md): the plate walked above carries their
     * bands and a fixed set's literals (hidden.liveWords); what changes is rows the clock drives. */
    {
      const ct = this.textPass3(fc, pixOf);
      if (ct && ct.refuse) { this.setState({ status: CW('clock.not-baked-refuse', { refuse: ct.refuse }) }); return; }
      if (ct) opts.clockText = ct;
    }
    opts.preview = { plane: this.previewPlane3(), x: 0, y: 0 };
    /* D39: the Sound tab's slots ride the same bake, at the head of the bank. */
    Object.assign(opts, this.sndBake());
    // The content-aware serial, now every shipped plane is on opts. It folds the
    // baked art's own CRC (geom + art) so any pixel change — the plate texture
    // above all — moves it, and the hub's ?precheck=1 leg answers the duplicate
    // question honestly BEFORE bytes cross the room. bakeClock3 is deterministic,
    // so an unchanged dial re-bakes to the same serial and stays a no-op on the card.
    // D43 P7: every theme carries its whole design, art included, so it can always be opened again
    opts.design = new TextEncoder().encode(JSON.stringify(await this.designDoc(true)));
    opts.serial = this.serialContent3(G, nm, B, fps, pol, opts);
    this.setState({ status: (pol.carriage ? (compRows.length ? (auxRows.length ? CW('clock.baking-nm-as-a-format-3-carrier-with', { nm: nm, carrier: pol.carrier, keyframes: pol.carriage.keyframes, fps: pol.carriage.fps, comprows: compRows.length, auxrows: auxRows.length, value: auxRows.length > 1 ? 's' : '' }) : CW('clock.baking-nm-as-a-format-3-carrier-with-2', { nm: nm, carrier: pol.carrier, keyframes: pol.carriage.keyframes, fps: pol.carriage.fps, comprows: compRows.length })) : (auxRows.length ? CW('clock.baking-nm-as-a-format-3-carrier-with-3', { nm: nm, carrier: pol.carrier, keyframes: pol.carriage.keyframes, fps: pol.carriage.fps, auxrows: auxRows.length, value: auxRows.length > 1 ? 's' : '' }) : CW('clock.baking-nm-as-a-format-3-carrier-with-4', { nm: nm, carrier: pol.carrier, keyframes: pol.carriage.keyframes, fps: pol.carriage.fps }))) : (compRows.length ? (auxRows.length ? CW('clock.baking-nm-as-a-format-3-carrier-with-5', { nm: nm, carrier: pol.carrier, comprows: compRows.length, auxrows: auxRows.length, value: auxRows.length > 1 ? 's' : '' }) : CW('clock.baking-nm-as-a-format-3-carrier-with-6', { nm: nm, carrier: pol.carrier, comprows: compRows.length })) : (auxRows.length ? CW('clock.baking-nm-as-a-format-3-carrier-and', { nm: nm, carrier: pol.carrier, auxrows: auxRows.length, value: auxRows.length > 1 ? 's' : '' }) : CW('clock.baking-nm-as-a-format-3-carrier', { nm: nm, carrier: pol.carrier })))) });
    try {
      // a dial whose design and art would pass what an orb accepts is refused by the writer, in its words
      const r = G.bakeClock3(opts);
      const designNote = CW('clock.design-value-kb', { value: Math.max(1, Math.round(opts.design.length / 1024)) });
      /* The commit's price is a fact of the bytes, so it is asked of the bake, and the
       * policy is asked again with it: the same pure answer, now carrying est_fps and
       * the rung, so the sentence names the rate before the file leaves the room. */
      if (r.est) { pol = G.splitPolicy3(Object.assign({}, m3p, { est: r.est })); this._est3 = r.est; }
      /* §49.15: the bytes price every plan on the 60 Hz grid. The Favour (or an exact plan)
       * picks one; when its gear tempo is not the one this bake drew, the bank is redrawn at
       * it and baked once more. The art key does not read the tempo, so the plan holds
       * across the redraw and the second bake ships as it stands. */
      if (G.estimate4) {
        const c4 = this.cfg();
        let e4 = null;
        try { e4 = G.estimate4(G.verifyBundle3(r.bytes).sections[0], { favour: c4.favour || 'sweep' }); this._plan4Err = null; } catch (e) { e4 = null; this._plan4Err = (e && e.stack) || String(e); }
        const ak4 = this.artKey(this.mvKey(1)), shs4 = +c4.shSmooth === 1 ? 1 : 0, L4 = this._plan4;
        /* a settled live plan for this design (each plan priced at its own tempo) is the answer:
         * the bake ships it as drawn and does not re-time to the one estimate its bytes give */
        if (e4 && L4 && L4.live && !L4.explore && L4.ak === ak4 && L4.tick === c4.tick && L4.shs === shs4) {
          this._plan4Shipped = this.planOf4(L4, c4);
        } else if (e4) {
          this._plan4 = { ak: ak4, tick: c4.tick, shs: shs4, est: e4 };
          const pk = G.pickPlan4(e4, c4.favour || 'sweep', c4.plan || '');
          const want4 = pk && pk.gears ? WatchEngine.gearTempo(pk.gears) : 0;
          /* a sweep names the plan's hand grid as its beat (tick_rate), so a plan the first bake
           * learned also re-bakes when the beat it shipped is not the plan's */
          const beat4 = opts.scalars && opts.scalars.second_sweep ? opts.scalars.tick_rate : 0;
          const wantBeat = pk && this.sweepBeat3(pol) ? pk.fps : 0;
          /* a gearless dial (want4 0) re-bakes too when its beat is not the plan's: its first
           * bake has no plan yet and ships the crossed-plate model's beat (Speedster: 4) */
          if (((want4 && want4 !== fps) || (wantBeat && Math.round(wantBeat) !== beat4)) && !retimed) {
            this.setState({ status: want4 ? CW('clock.re-timing-the-gears-to-gears-fps-for', { gears: pk.gears, fps: pk.fps, plankey: G.planKey4(pk) })
              : CW('clock.re-timing-the-hands-to-fps', { fps: pk.fps, plankey: G.planKey4(pk) }) });
            for (const t0 = Date.now(); Date.now() - t0 < 1500 && this.settled3();) await new Promise((rs) => setTimeout(rs, 100));
            for (const t0 = Date.now(); !this.settled3() && Date.now() - t0 < this.REBAKE_SETTLE_MS;) await new Promise((rs) => setTimeout(rs, 250));
            // the press's own ask, not the baker's options: a re-timed Send still sends, a quiet
            // bake still hands back bytes (before 2026-11-08 every re-time fell through to Export)
            return this._export3Body({ send: send, _retimed: 1 });
          }
          this._plan4Shipped = pk;
        }
      }
      const stem0 = await this.cardStemFor(G, nm);
      const stem = (stem0 || nm.replace(/[^\w.-]+/g, '-').slice(0, G.NAME_MAX - 1));
      const bytes = r.bytes;
      // the readings, each its own words, joined as the meter has always read
      const meter = [CW('clock.meter-art', { size: r.meter.artSize, cap: r.meter.artCap, pct: r.meter.artPct }), designNote || '',
        r.meter.layers > r.meter.layerCap ? CW('clock.meter-layers', { layers: r.meter.layers, cap: r.meter.layerCap }) : '',
        this._wheelFrozen ? CW('clock.meter-cover', { px: this._wheelFrozen }) : ''].filter(Boolean).join(' \u00b7 ');
      if (send === 'bytes') { this._bakedBytes = bytes; this.setState({ status: CW('clock.baked-nm-sentence-meter', { nm: nm, sentence: pol.sentence, meter: meter }) }); return; }
      const how = await this.saveFile(new Blob([bytes], { type: 'application/octet-stream' }), stem + '.orbtheme');
      if (how === 'cancelled') { this.setState({ status: CW('clock.not-exported') }); return; }
      this.setState({ status: (how === 'saved' ? CW('clock.exported-stem-orbtheme-sentence', { stem: stem, sentence: pol.sentence, meter: meter }) : CW('clock.downloaded-stem-orbtheme-sentence', { stem: stem, sentence: pol.sentence, meter: meter })) });
    } catch (e) {
      const msg3 = (e && e.message ? e.message : String(e));
      this.setState({ status: CW('clock.not-baked-msg', { msg: msg3 }) });
    }
  }
  /* §31's comp-table pass: render every domain value of every planned row as one
   * RGBA plate, cropped to the footprint it actually changed against the plate it
   * will be blitted on — the box is measured from the dial's own pixels, the same
   * discipline that picks the bank's keyframe bounds. A host row is punched at its
   * hosted rows' apertures so the record below shows through: the runtime paints
   * its bottom bucket in record order, and compPlan3 already ordered hosted before
   * host. The centre hands never enter a tile: compose's compOnly filter narrows
   * the hand pass to the row's own pointers, which is also what lets a hosted
   * tile stand on the subdial's static plate with no frozen hand in it. A texel
   * the value did not change enters transparent — see diff-alpha below. */
  async compPass3(plan, onlyBase, ptrIds) {
    const PANEL = 466 * 466, W = 466;
    const pixOf = (c) => this.wbPix(new Uint8Array(c.getContext('2d').getImageData(0, 0, 466, 466).data.slice().buffer));
    const DATE3 = {
      date: (v) => new Date(2026, 0, v + 1),          // frame 0 is day 1: the window's value_min is 1 (D32 ruling B)
      weekday: (v) => new Date(2026, 0, 5 + v),        // 2026-01-05 is a Monday: frame 0, Monday first
      month: (v) => new Date(2026, v, 15),
      moon_age: (v) => { const d = new Date(2026, 6, 15); d.__moon = v / 30; d.toDateString = () => 'moon-' + v; return d; },
      second: (v) => new Date(2026, 0, 1, 0, 0, v),
      minute: (v) => new Date(2026, 0, 1, 0, v, 0),
      hour12: (v) => new Date(2026, 0, 1, v, 0, 0),
      hour24: (v) => new Date(2026, 0, 1, v, 0, 0)
    };
    /* Each row's base is drawn with that row's own sealed aperture uncut, as the plate under its
     * tiles ships it (the plate walk's sealed dial), and every other aperture cut, as the rows and
     * wheels under it show it on the orb. Measured against the holed dial, an aperture's frame
     * (a moon's or a window's gilt rim, drawn by cutHoles around the hole and absent from the
     * sealed plate) matched the tile texel for texel, entered transparent, and the orb showed the
     * bare plate there: Luna's gold rim baked dark (2026-11-28). Against the whole sealed dial
     * instead, every wheel seen through its cutout would differ and be frozen into the tile. */
    const baseOf = (r) => pixOf(this.frameCanvas(0, { hands: 1, glass: 1, outer: 1, liveWords: 1, sealed: [r.id] }, null, onlyBase));
    const kids = {};
    plan.rows.forEach((r) => { if (r.hosted) (kids[r.hosted] = kids[r.hosted] || []).push(r.id); });
    // D43 P5e: no hand rides a comp tile any more — every hand is its own pointer row
    // (pointerRows3), so no row carries one. A hosted row still rides its host's tile, and
    // compHoles still punches the apertures of rows this tile hosts.
    const scratch = document.createElement('canvas'); scratch.width = scratch.height = W;
    const sx = scratch.getContext('2d');
    const out = []; let compB = 0;
    for (let ri = 0; ri < plan.rows.length; ri++) {
      const r = plan.rows[ri], base = baseOf(r);
      const only = onlyBase.concat(r.hosted ? [r.id] : [r.id].concat(kids[r.id] || []));
      let bx = W, by = W, bx2 = -1, by2 = -1;
      const rends = [];
      for (let v = 0; v < r.count; v++) {
        const px = pixOf(this.frameCanvas(0, { glass: 1, outer: 1, liveWords: 1 }, DATE3[r.src](v), only, ptrIds || []));
        rends.push(px);
        for (let p = 0, i = 0; p < PANEL; p++, i += 4) {
          if (px[i] !== base[i] || px[i + 1] !== base[i + 1] || px[i + 2] !== base[i + 2]) {
            const x = p % W, y = (p / W) | 0;
            if (x < bx) bx = x; if (x > bx2) bx2 = x;
            if (y < by) by = y; if (y > by2) by2 = y;
          }
        }
        await new Promise((res) => setTimeout(res));   // yield the tab between renders
      }
      if (bx2 < 0) return { refuse: CW('clock.the-complication-id-renders-nothing', { id: r.id, count: r.count }) };
      const w = bx2 - bx + 1, h = by2 - by + 1;
      const holes = kids[r.id] ? this.face().compHoles(kids[r.id]) : [];
      // Diff-alpha: a texel this value did not change against the plate underneath
      // enters transparent, so the bank keeps painting through the tile and an
      // open-centre subdial stays open over a moving train. The stride is raw
      // RGB565A8 — this is correctness, not compression.
      const planes = rends.map((px) => {
        const o = new Uint8Array(w * h * 4);
        for (let y = 0; y < h; y++) {
          let so = (((by + y) * W) + bx) * 4, ro = y * w * 4;
          for (let x = 0; x < w; x++, so += 4, ro += 4) {
            const live = px[so] !== base[so] || px[so + 1] !== base[so + 1] || px[so + 2] !== base[so + 2];
            if (live) { o[ro] = px[so]; o[ro + 1] = px[so + 1]; o[ro + 2] = px[so + 2]; o[ro + 3] = px[so + 3]; }
            else { o[ro] = base[so]; o[ro + 1] = base[so + 1]; o[ro + 2] = base[so + 2]; }
          }
        }
        if (!holes.length) return { rgba: o, w, h };
        scratch.width = w; scratch.height = h;
        sx.putImageData(new ImageData(new Uint8ClampedArray(o.buffer, 0, o.length), w, h), 0, 0);
        sx.save(); sx.translate(-bx, -by); WatchEngine.punchHoles(sx, holes); sx.restore();
        return { rgba: sx.getImageData(0, 0, w, h).data, w, h };
      });
      compB += w * h * 3 * r.count;
      out.push({ slot: ri, id: r.id, host: r.host || 'dial', src: r.src, x: bx, y: by, w, h, planes });   // the design's host: a lifted face is not a plan row
    }
    return { rows: out, compB };
  }
  /* D34's pointer table, rendered. A pointer row costs ONE masked plate: the dial is
   * drawn twice at the zero pose — hand shown (cast shadow off) and hand hidden — and
   * the diff of the two renders is the hand's ink; the box around that diff is the
   * plate. The pointer's drop shadow is NOT in that plate: it goes down as §25.2's
   * twin, a second aux row whose pixel is the blurred black silhouette of the same
   * pose and whose pivot column seats its rotation centre on hand centre + light, so
   * the offset stays fixed in screen space while the pointer turns. An opaque shadow
   * baked into the hand plate is the artifact the twin exists to kill: it carries the
   * plate that sat under the bake pose and smears it along the sweep, worst at the tip.
   * The pivot is the hand's authored arbour (pointerRows3's `pivot`, the engine's layout
   * for it), the very point its hand turns about, and the box grows to include it:
   * orb_clock3.c refuses a rotation whose pivot lies outside its own plate, and a hand with
   * barely a tail could otherwise crop it off. D43 P5e: no aperture is punched here — a
   * pointer rides above its face and everything that face hosts, and a punch at the rest
   * pose would turn with the hand; the twin is built from the same unpunched plane. */
  /* D43 P5e ruling 3: a wheel hosted on a LIFTED sub-dial face is that face's wheel. Name the
   * face on its row so the band, the cover and the baker's depth all read it. Pure: it reads
   * only the planned rows and the sequence's own 'sub' entries — a fold (the face rides the
   * plate), the dial and a wheel hosted on nothing leave the row without a face field. Rows
   * that already name a face keep it; a host that is not a lifted face never gains one. */
  wheelFaces3(wp, seq) {
    const sub = {}; (seq || []).forEach((e) => { if (e.kind === 'sub') sub[String(e.id)] = 1; });
    (((wp || {}).rows) || []).forEach((r) => { if (r.host && String(r.host) !== 'dial' && sub[String(r.host)]) r.face = String(r.host); });
    return wp;
  }
  /* D43 P5d.3: the wheels' rows. The cover first, read off two renders of the base with every
   * wheel filled black and then white: where the two agree the face covers the discs (its
   * own texel, opaque), where they differ by the whole step a cutout shows them (clear), and
   * between, an antialiased edge, the exact coverage -- black's render is the face's
   * premultiplied colour. Each disc is then lifted unclipped at figure 0 through the dial's
   * lens (the pointer pass's inset x dynK about the centre), largest first as the engine
   * stacks them, and kept only across the BAND its cutouts ever read: the radii at which a
   * cutout shows it. A date ring is most of the dial across, and a whole disc under one
   * cover would freeze every moving texel it lies over; a band freezes only what crosses
   * it, and the cover spans only the bands. */
  wheelPass3(wp, onlyBase) {
    const W = 466, C = 233, F = this.face(), kP = (F.inset || 1) * (F.dynK || 1);
    const pixOf = (c) => this.wbPix(c.getContext('2d').getImageData(0, 0, W, W).data);
    const byId = {}; (F.lay.wheels || []).forEach((w) => { byId[String(w.id)] = w; });
    // D43 P5e ruling 3: the lifted face each faced row rides under, for the clip that keeps the
    // disc inside its face's plate. Slider faces give the half-extents of their bar.
    const faceById = {}; (F.lay.subs || []).forEach((s) => { faceById[String(s.id)] = s; });
    const miss = wp.rows.find((r) => !byId[String(r.id)]);
    if (miss) return { refuse: CW('clock.the-wheel-id-has-no-place-on-this', { id: miss.id }) };
    const ids = onlyBase.concat(wp.rows.map((r) => String(r.id))), hid = { hands: 1, glass: 1, outer: 1, cage: 1 }, now = this.now();
    let A, B;
    try { F.wheelFill = '#000'; A = pixOf(this.frameCanvas(0, hid, now, ids)); F.wheelFill = '#fff'; B = pixOf(this.frameCanvas(0, hid, now, ids)); }
    finally { F.wheelFill = null; }
    const seen = new Uint8Array(W * W);
    for (let p = 0; p < W * W; p++) seen[p] = Math.max(B[p * 4] - A[p * 4], B[p * 4 + 1] - A[p * 4 + 1], B[p * 4 + 2] - A[p * 4 + 2], 0);
    const order = wp.rows.slice().sort((a, b) => byId[String(b.id)].r - byId[String(a.id)].r);
    const rows = [], bands = [];
    for (const r of order) {
      const w = byId[String(r.id)], gx0 = C + (w.x - C) * kP, gy0 = C + (w.y - C) * kP, R = w.r * kP;
      /* D43 P5e ruling 3: a faced row rides just under its lifted face — no cover band for it. */
      const fc = r.face ? faceById[String(r.face)] : null;
      if (r.face && !fc) return { refuse: CW('clock.the-wheel-id-is-seated-under-the', { id: r.id, face: r.face }) };
      if (r.drum) {
        /* D43: a drum ships its strip; its window (strip wide, 2r tall) is centred where the
         * barrel stands, the pivot on the window's centre, and the cover over it carries its
         * shading (drawWheel's fill path draws it). A faced drum keeps the strip path but adds no
         * band: like a faced disc, the opaque face above is what hides it. */
        const st = F.wheelStrip(r.id, kP, r.foff);
        if (!st) return { refuse: CW('clock.the-drum-id-has-no-strip-to-roll', { id: r.id }) };
        const sx = st.canvas.getContext('2d').getImageData(0, 0, st.w, st.h).data;
        const x0 = Math.round(gx0 - st.w / 2), y0 = Math.round(gy0) - st.r;
        rows.push(Object.assign({}, r, { x: x0, y: y0, w: st.w, h: st.h, pivot_x: Math.floor(st.w / 2), pivot_y: st.r, radius: st.r, rgba: new Uint8Array(sx.buffer.slice(0)) }));
        if (!fc) bands.push({ x: gx0, y: gy0, r0: 0, r1: Math.hypot(st.w / 2, st.r) + 2 });
        continue;
      }
      /* The faced disc: the whole disc, clipped to that face's plate, with no cutout measurement
       * and no band — a face is opaque relief, so it needs no cover over the wheel beneath it;
       * the disc simply travels under the face's row. Every other row keeps the old cutout band
       * read off the two fills. */
      let r0 = Infinity, r1 = -1, fx = 0, fy = 0, fr = 0;
      if (fc) {
        r0 = 0; r1 = R + 1;
        const sl = fc.slide;
        fx = C + (fc.x - C) * kP; fy = C + (fc.y - C) * kP;
        fr = (sl ? Math.hypot(sl.hl, sl.hh) : fc.r) * kP + 1;
      } else {
        // the band: every radius at which some cutout shows a wheel, inside this disc
        for (let y = Math.max(0, Math.floor(gy0 - R)); y <= Math.min(W - 1, Math.ceil(gy0 + R)); y++)
          for (let x = Math.max(0, Math.floor(gx0 - R)); x <= Math.min(W - 1, Math.ceil(gx0 + R)); x++) {
            if (!seen[y * W + x]) continue;
            const d = Math.hypot(x + 0.5 - gx0, y + 0.5 - gy0); if (d > R + 1) continue;
            if (d < r0) r0 = d; if (d > r1) r1 = d;
          }
        if (r1 < 0) return { refuse: CW('clock.the-wheel-id-is-read-through-no', { id: r.id }) };
        r0 = Math.max(0, r0 - 2); r1 = Math.min(R + 1, r1 + 2);
      }
      const c = document.createElement('canvas'); c.width = c.height = W;
      const x = c.getContext('2d'); x.translate(C, C); x.scale(kP, kP); x.translate(-C, -C);
      F.wheelDisc(x, r.id, 0);
      const px = pixOf(c), gx = Math.round(gx0), gy = Math.round(gy0);
      const bx = Math.max(0, Math.floor(gx0 - r1)), by = Math.max(0, Math.floor(gy0 - r1)), bx2 = Math.min(W - 1, Math.ceil(gx0 + r1)), by2 = Math.min(W - 1, Math.ceil(gy0 + r1));
      const ww = Math.max(bx2, gx) - Math.min(bx, gx) + 1, hh = Math.max(by2, gy) - Math.min(by, gy) + 1, ox = Math.min(bx, gx), oy = Math.min(by, gy), rgba = new Uint8Array(ww * hh * 4);
      for (let yy = 0; yy < hh; yy++) for (let xx = 0; xx < ww; xx++) {
        const X = ox + xx, Y = oy + yy; if (X >= W || Y >= W) continue;
        if (fc) { if (Math.hypot(X + 0.5 - fx, Y + 0.5 - fy) > fr) continue; }
        else { const d = Math.hypot(X + 0.5 - gx0, Y + 0.5 - gy0); if (d < r0 || d > r1) continue; }
        const si = (Y * W + X) * 4, di = (yy * ww + xx) * 4; rgba[di] = px[si]; rgba[di + 1] = px[si + 1]; rgba[di + 2] = px[si + 2]; rgba[di + 3] = px[si + 3];
      }
      rows.push(Object.assign({}, r, { x: ox, y: oy, w: ww, h: hh, pivot_x: gx - ox, pivot_y: gy - oy, rgba }));
      // a faced disc adds no band: it rides under an opaque face, and the cover spans only what a
      // cutout shows. Only uncovered rows widen the cover.
      if (!fc) bands.push({ x: gx0, y: gy0, r0, r1 });
    }
    // D43 P5e ruling 3: a cover ships only over what a cutout shows. A ring seen whole and a disc
    // riding under its opaque face both need none, so when every row is one of those — or when the
    // only rows were faced and no band was ever pushed — there is nothing left to cover.
    if (wp.rows.every((r) => r.exposed || r.face) || !bands.length) return { rows, cover: null };
    let x0 = W, y0 = W, x1 = -1, y1 = -1;
    bands.forEach((d) => { x0 = Math.min(x0, Math.floor(d.x - d.r1)); y0 = Math.min(y0, Math.floor(d.y - d.r1)); x1 = Math.max(x1, Math.ceil(d.x + d.r1)); y1 = Math.max(y1, Math.ceil(d.y + d.r1)); });
    x0 = Math.max(0, x0); y0 = Math.max(0, y0); x1 = Math.min(W - 1, x1); y1 = Math.min(W - 1, y1);
    const cw = x1 - x0 + 1, ch = y1 - y0 + 1, rgba = new Uint8Array(cw * ch * 4);
    for (let yy = 0; yy < ch; yy++) for (let xx = 0; xx < cw; xx++) {
      const X = x0 + xx + 0.5, Y = y0 + yy + 0.5;
      if (!bands.some((d) => { const q = Math.hypot(X - d.x, Y - d.y); return q >= d.r0 - 1 && q <= d.r1 + 1; })) continue;
      const si = ((y0 + yy) * W + x0 + xx) * 4, di = (yy * cw + xx) * 4, a = 255 - seen[(y0 + yy) * W + x0 + xx];
      if (a <= 0) continue;
      rgba[di] = Math.min(255, Math.round((A[si] * 255) / a)); rgba[di + 1] = Math.min(255, Math.round((A[si + 1] * 255) / a)); rgba[di + 2] = Math.min(255, Math.round((A[si + 2] * 255) / a)); rgba[di + 3] = a;
    }
    return { rows, cover: { x: x0, y: y0, w: cw, h: ch, rgba } };
  }
  async auxPass3(pp, onlyBase) {
    const W = 466, PANEL = W * W;
    const pixOf = (c) => this.wbPix(new Uint8Array(c.getContext('2d').getImageData(0, 0, W, W).data.slice().buffer));
    const scratch = document.createElement('canvas'); scratch.width = scratch.height = W;
    const sx = scratch.getContext('2d');
    const out = []; let auxB = 0;
    for (let ri = 0; ri < pp.rows.length; ri++) {
      const r = pp.rows[ri];
      // the instant each source reads its vmin: 2026-01-01 is the 1st of January, and the 4th
      // is a Sunday (weekday 0)
      const pose = r.src === 'second' ? new Date(2026, 0, 1, 0, 0, r.vmin)
        : r.src === 'minute' ? new Date(2026, 0, 1, 0, r.vmin, 0)
        : (r.src === 'hour12' || r.src === 'hour24') ? new Date(2026, 0, 1, r.vmin, 0, 0)
        : r.src === 'weekday' ? new Date(2026, 0, 4, 0, 0, 0)
        : (r.src === 'date' || r.src === 'month') ? new Date(2026, 0, 1, 0, 0, 0) : null;
      if (!pose) return { refuse: CW('clock.the-pointer-id-reads-source-src-the', { id: r.id, src: r.src }) };
      // D41: a motion row is lifted at its rest pose -- no turn, no slide -- so the
      // plate is the art at zero and the dial alone applies the drive
      const fz = r.freeze ? (this.face().hands || []).find((h) => String(h.id) === String(r.id)) : null;
      if (fz) fz.freeze = 0;
      /* A hand that turns is lifted from the engine's own sprite, the plane the centre hands
       * ship (handRows3): its true coverage, its arbour cap baked in (capIntoSprite), drawn at
       * zero with its standing turn on the row's zero. The diff of two dial renders below made
       * every texel the hand touched opaque and froze the face's colour into its soft edge,
       * so the dial turned a hard, face-fringed plate and smoothing had nothing to blend
       * (owner 2026-11-10: a sub-dial hand that should be smooth was not). The diff stays for
       * a slide and for a hand the engine drew no sprite for. */
      const hdS = r.type === 'hand' ? ((this.face() || {}).hands || []).find((h) => String(h.id) === String(r.id)) : null;
      const slideS = r.motion === 'slide-x' || r.motion === 'slide-y';
      let bx, by, w, h, gx, gy, o, zeroS = 0;
      if (hdS && hdS.sp && hdS.sp.c && !slideS) {
        const K = (this.face().inset || 1) * (this.face().dynK || 1), lens = (v) => 233 + (v - 233) * K;
        w = Math.max(1, Math.round(hdS.sp.c.width * K)); h = Math.max(1, Math.round(hdS.sp.c.height * K));
        const px = Math.round(hdS.sp.px * K), py = Math.round(hdS.sp.py * K);
        const c = document.createElement('canvas'); c.width = w; c.height = h;
        const cx = c.getContext('2d');
        if (K === 1) cx.drawImage(hdS.sp.c, 0, 0); else { cx.imageSmoothingQuality = 'high'; cx.drawImage(hdS.sp.c, 0, 0, w, h); }
        o = this.wbPix(new Uint8Array(cx.getImageData(0, 0, w, h).data.slice().buffer));
        const pv = r.pivot ? r.pivot : { x: hdS.x, y: hdS.y };
        gx = Math.round(lens(pv.x)); gy = Math.round(lens(pv.y));
        bx = gx - px; by = gy - py;
        zeroS = Math.round(window.WatchEngine.handZeroDeg(hdS) * 10);
      } else {
      let hand, bare;
      try {
        hand = pixOf(this.frameCanvas(0, { glass: 1, outer: 1, liveWords: 1 }, pose, [String(r.id)], null, 1));   // no cast shadow: the twin carries it
        bare = pixOf(this.frameCanvas(0, { hands: 1, glass: 1, outer: 1, liveWords: 1 }, pose, [String(r.id)]));
      } finally { if (fz) delete fz.freeze; }
      bx = W; by = W; let bx2 = -1, by2 = -1;
      for (let p = 0, i = 0; p < PANEL; p++, i += 4) {
        if (hand[i] !== bare[i] || hand[i + 1] !== bare[i + 1] || hand[i + 2] !== bare[i + 2]) {
          const x = p % W, y = (p / W) | 0;
          if (x < bx) bx = x; if (x > bx2) bx2 = x;
          if (y < by) by = y; if (y > by2) by2 = y;
        }
      }
      if (bx2 < 0) return { refuse: CW('clock.the-pointer-id-draws-no-hand-that', { id: r.id }) };
      // the arbour the hand turns about: its authored pivot as pointerRows3 laid it (P5e
      // amendment 1), else its own place, wherever it stands (owner, 2026-11-05)
      const hd3 = r.type === 'hand' ? ((this.face() || {}).hands || []).find((h) => h.id === r.id) : null;
      const g = r.pivot ? { x: r.pivot.x, y: r.pivot.y } : hd3 ? { x: hd3.x, y: hd3.y } : !r.host || r.host === 'dial' ? { x: 233, y: 233 } : this.face().outline(r.host);
      if (!g) return { refuse: CW('clock.the-pointer-id-has-no-layout-centre', { id: r.id }) };
      /* Layout space is not device space. frameCanvas composes through the face's
       * own lenses -- the case inset and the no-case ease (dynK) -- so the ink this
       * diff lands on the panel sits at centre*scale about the middle, while
       * outline() answers the unscaled layout figure. Taking gx raw put the pivot
       * column of every pointer on an eased face a few pixels off its true arbour:
       * the needle swung about empty air beside its own dial, worst on the
       * openwork tourbillon's seconds subdial at the biggest opening. drawMain's
       * selection ring already maps by inset*dynK; the bake now maps by it too,
       * so the studio's dashed ring and the shipped pivot row cannot disagree. */
      const kP = (this.face().inset || 1) * (this.face().dynK || 1);
      gx = Math.round(233 + (g.x - 233) * kP); gy = Math.round(233 + (g.y - 233) * kP);
      const slides = r.motion === 'slide-x' || r.motion === 'slide-y';   // a slide has no pivot to keep in its box
      if (!slides) {
        if (gx < bx) bx = gx; if (gx > bx2) bx2 = gx;
        if (gy < by) by = gy; if (gy > by2) by2 = gy;
      }
      w = bx2 - bx + 1; h = by2 - by + 1;
      // Diff-alpha, the comp pass's own rule: a texel the hand does not change enters
      // transparent, so the pointer paints over the dial it rides and not as a card of it.
      o = new Uint8Array(w * h * 4);
      for (let y = 0; y < h; y++) {
        let so = (((by + y) * W) + bx) * 4, ro = y * w * 4;
        for (let x = 0; x < w; x++, so += 4, ro += 4) {
          const live = hand[so] !== bare[so] || hand[so + 1] !== bare[so + 1] || hand[so + 2] !== bare[so + 2];
          if (live) { o[ro] = hand[so]; o[ro + 1] = hand[so + 1]; o[ro + 2] = hand[so + 2]; o[ro + 3] = hand[so + 3]; }
          else { o[ro] = bare[so]; o[ro + 1] = bare[so + 1]; o[ro + 2] = bare[so + 2]; }
        }
      }
      // D43 P5e: no aperture punch on the pointer plane. A pointer rides above its face and
      // everything the face hosts, and a punch struck at the rest pose would turn with the
      // hand and gouge the dial it sweeps over.
      }
      const rgba = o;
      auxB += w * h * 3;
      const row = { slot: ri, id: String(r.id), src: r.src, motion: r.motion, angle: r.angle, span: r.span, zero: (r.zero | 0) + zeroS, vmin: r.vmin, vmax: r.vmax,
                    cadence: r.cadence | 0, cad_arg: r.cad_arg | 0, ease: r.ease | 0,
                    x: bx, y: by, w, h, pivot_x: gx - bx, pivot_y: gy - by, plane: { rgba: rgba, w: w, h: h } };
      /* The pointer's own cast shadow, down the §25.2 twin the centred hands take:
       * the plate carries ink only, and the shadow is a second row — a padded black
       * blur of the same pose-0 silhouette — whose pivot column lands its rotation
       * centre on hand centre + light, so the offset stays screen-fixed while the
       * pointer turns. The baker (orbtheme-baker.js) writes it as the next slot with
       * the row flag orb_clock3.c's AUX_F_SHADOW names; an opaque shadow baked into
       * the hand plate is the artifact this row exists to kill: it carries the plate
       * that sat under the bake pose and smears it along as the pointer sweeps. */
      const hd = (this.face().hands || []).find((h) => String(h.id) === String(r.id));
      if (hd) {
        const sh = this.face().handShadow(hd), bl = sh.blur, pd = Math.ceil(bl * 1.5 + 2);
        const dx = Math.round(sh.dx), dy = Math.round(sh.dy);
        if (sh.alpha > 0.01) {
          const sil = document.createElement('canvas'); sil.width = w; sil.height = h;
          const ix = sil.getContext('2d');
          ix.putImageData(new ImageData(new Uint8ClampedArray(o.buffer, 0, o.length), w, h), 0, 0);
          ix.globalCompositeOperation = 'source-in'; ix.fillStyle = sh.color || '#000'; ix.fillRect(0, 0, w, h);
          const tw = w + 2 * pd, th = h + 2 * pd, tx0 = bx - pd + dx, ty0 = by - pd + dy;
          const tc = document.createElement('canvas'); tc.width = tw; tc.height = th;
          const txc = tc.getContext('2d'); txc.globalAlpha = sh.alpha;
          if (bl > 0.1) txc.filter = 'blur(' + (bl / 2).toFixed(2) + 'px)';
          txc.drawImage(sil, pd, pd);
          scratch.width = tw; scratch.height = th;
          sx.setTransform(1, 0, 0, 1, 0, 0); sx.clearRect(0, 0, tw, th); sx.drawImage(tc, 0, 0);
          const simg = sx.getImageData(0, 0, tw, th);
          row.shadow = { rgba: new Uint8Array(simg.data.buffer), w: tw, h: th,
                         x: tx0, y: ty0, pivot_x: gx - bx + pd, pivot_y: gy - by + pd };
          auxB += tw * th * 3;
        }
      }
      out.push(row);
      await new Promise((res) => setTimeout(res));   // yield the tab between renders
    }
    return { rows: out, auxB: auxB };
  }
  /* ------------------------------ the design in the theme (D43 P7, §8) ---------------
   * Every theme this editor bakes carries its design after the banks, so it can be opened
   * again from the card or the shelf. The document is the whole watch, as P6's snapshot and
   * a design file hold it, stamped with the app and its version (the region build writes
   * window.__ORB_APP) and a schema this editor reads. Art rides along unless the author
   * leaves it out or the file would pass the orb's upload cap, when it goes without and
   * says so. The OS keeps the bytes and never reads them. */
  /* Compatibility (owner ruling, 2026-11-02, option b): a breaking change to the design
   * document bumps DESIGN_SCHEMA and adds ONE pure step here, DESIGN_MIGRATE[n](doc) -> the
   * same watch as schema n+1, so every theme ever baked stays editable. Steps are never
   * edited once shipped and never removed; a non-breaking change (a new field whose absence
   * means the old behaviour, a new value, a new part) needs no step. The session (theme@1)
   * walks them and refuses what it cannot.
   * L0 step 3 (l0-hub-3-clock) is the first such change: an uploaded sound stops being a list
   * of samples in the design and becomes the owner's own file, §3.1's WAV data URL, so the
   * site's file, a download and the voice bank are one sound with no second encode. */
  /* hand-gen (owner, 2026-11-21; docs/specs/hand-gen-design.md): schema 3 holds a drawn hand's
   * own colour, outline and generated shape. A schema-2 design means the same watch unchanged,
   * so its step is the identity; the schema moves so that an older editor refuses a design that
   * carries them instead of drawing its template hands in their place.
   * Schema 3 is OPEN (greg, 2026-11-22): this round's additions (hand generator, band, text) all
   * land in it, no schema-3 fixture is saved and this step is not frozen until the round is in
   * (docs/specs/hand-gen-design.md, "Schema 3 stays open"); nothing of schema 3 is released.
   * Schema 3 is closed by v1.9.4 (its fixture is _fixtures/schema-3.orbdesign). */
  /* E1/E2 (owner, 2026-11-26): schema 4. Every hand is just a hand -- no hand set -- and a raised
   * sub-dial's drop is its own; see migrateHandsOwn. */
  /* Glass overlay (owner, 2026-11-27, v1.9.5): schema 5. What lies in the glass follows Orb Studio's
   * own overlay (a picture placed, turned and laid as light or as it is, lines from the top of the
   * screen to its edge); see migrateGlassOverlay. Kept a step of its own so the round's other
   * schema change can be numbered beside it at the merge. */
  DESIGN_SCHEMA = 6;
  DESIGN_MIGRATE = { 1: Component.migrateSoundFiles, 2: Component.migrateHandGen, 3: Component.migrateHandsOwn, 4: Component.migrateGlassOverlay, 5: Component.migrateGlassDrawn };
  static migrateHandGen(doc) { return JSON.parse(JSON.stringify(doc)); }
  /* The parts that tell the time as words (v1.9.5, the old Orb Studio's digital themes): a "Logo or
   * words" Date (custom format) line or a custom Date window whose format names the hour (%H %I,
   * dashed or not) and the minute (%M, dashed or not), shown on a face (not the movement plate), in a
   * colour that draws (not None, not fully faded). Their ids. */
  // the bake's one refusal for a dial that tells no time: no turning row (hand, pointer, wheel) and no time line
  static noTimeRefusal(D, turning) { return turning > 0 || Component.timeLines(D).length ? null : CW('clock.not-baked-this-dial-tells-no-time'); }
  static timeLines(D) {
    const dt = window.WatchEngine && window.WatchEngine.dt, out = [];
    if (!dt || !D || !Array.isArray(D.comps)) return out;
    D.comps.forEach((c) => {
      if (!c) return;
      const words = c.type === 'flare' && c.icon === 'datetext', win = c.type === 'window' && c.shows === 'custom';
      if (!words && !win) return;
      if (c.host === 'plate' || (words && c.color === 'none') || (c.opacity != null && !(+c.opacity > 0))) return;
      const ops = dt.compile(c.fmt == null ? undefined : c.fmt, 'upper').filter((b) => b >= 0x80).map((b) => b & 0x3F);
      if ((ops.indexOf(0x15) >= 0 || ops.indexOf(0x16) >= 0) && ops.indexOf(0x17) >= 0) out.push(String(c.id));
    });
    return out;
  }
  /* The ONE 3 → 4 step (FROZEN with v1.9.4: never edit it, add a 4 → 5 step instead). Schema 3
   * drew a hand from a set: the design's hand style and finish (`hands`, `handFinish`; 'auto' =
   * the template's), the dial's seconds style, lume and shading (`design.secStyle`, `handLume`,
   * `handShade`) and one shared shadow (`cfg.shDist/shBlur/shOp/shColor`, gated by `shMove` for
   * the hands and `shRelief` for a sub-dial's drop, which `drop` stretched). Schema 4 has none of
   * those: each hand carries the values it drew with (style, finish, seconds style, lume,
   * shading, and its own `shadow` {dist, blur, op, color, off}), and each sub-dial its own drop
   * {dropDist, dropBlur, dropOp}, so the watch draws the same pixels. A hand's motion is kept as
   * it was (a seconds hand that follows the dial's beat still does: `cfg.tick` stays the beat);
   * the shadow's direction (`cfg.shAngle`) stays watch-wide. Pure, like every step: the document
   * it is handed is never touched, and nothing it reads is outside that document -- the
   * templates' hand styles are copied below as they were at schema 3. */
  static migrateHandsOwn(doc) {
    const d = JSON.parse(JSON.stringify(doc)), D = d.design;
    if (!D || !Array.isArray(D.comps)) return d;
    const PRE = { plain: ['baton', 'blued'], skeleton: ['breguet', 'blued'], calendar: ['leaf', 'gilt'], modern: ['dauphine', 'steel'], sector: ['pencil', 'black'],
      diver: ['broad', 'steel'], wave: ['rails', 'royal'], orbital: ['skeleton', 'steel'], aviator: ['aviator', 'black'], opentour: ['baton', 'steel'],
      kitetour: ['dauphine', 'steel'], station: ['station', 'black'], sectional: ['pencil', 'royal'], luna: ['dauphine', 'gilt'], neon: ['arrow', 'cyan'],
      phase: ['pencil', 'black'], regulator: ['spade', 'blued'], noir: ['framed', 'steel'], flux: ['pencil', 'steel'], orbit: ['baton', 'magenta'],
      rink: ['baton', 'silver'], speedster: ['baton', 'red'], perpetual: ['baton', 'gilt'] };
    const own = (v) => v != null && v !== '' && v !== 'auto';
    const pre = Object.prototype.hasOwnProperty.call(PRE, d.dial) ? PRE[d.dial] : ['breguet', 'blued'];
    const style0 = own(d.hands) ? d.hands : pre[0], fin0 = own(d.handFinish) ? d.handFinish : pre[1];
    const c = d.cfg && typeof d.cfg === 'object' ? d.cfg : {}, num = (v, x) => (v == null ? x : +v);   // shadowCfg's own reading
    const hex = (v) => typeof v === 'string' && /^#[0-9a-f]{6}$/i.test(v);
    const sh = { dist: num(c.shDist, 1), blur: num(c.shBlur, 1), op: num(c.shOp, 1) };
    if (hex(c.shColor)) sh.color = c.shColor;
    if (!(num(c.shMove, 1) > 0.01)) sh.off = true;
    const rel = num(c.shRelief, 1);
    const lume0 = D.handLume && D.handLume !== 'none' && D.handLume !== 'auto' ? D.handLume : undefined, shade0 = D.handShade || '3d', sec0 = D.secStyle || 'classic';
    const subs = {}; D.comps.forEach((q) => { if (q && q.type === 'subdial') subs[q.id] = q; });
    const CAL_DEF = { hours24: 'sunburst', gmt: 'diamond', day: 'crescent', date: 'pennant', month: 'pennant' }, CENTRE = { hour: 1, minute: 1, second: 1 };
    const isNum = (v) => v != null && v !== '' && isFinite(+v);
    D.comps.forEach((h) => {
      if (!h || h.type !== 'hand') return;
      const k = h.shows, onFace = !!(h.host && h.host !== 'dial' && subs[h.host]), secK = k === 'second';
      // the engine's calendar tip: a calendar hand not drawn small names its data by its tip
      const small = h.proportion === 'small' || (!isNum(h.length) && onFace && !secK), calTip = !CENTRE[k] && !small;
      h.style = own(h.style) ? h.style : ((calTip ? CAL_DEF[k] : null) || style0);
      h.finish = own(h.finish) ? h.finish : fin0;
      if (secK) h.sec = h.sec || sec0;
      const lume = own(h.lume) ? h.lume : lume0;
      if (lume) h.lume = lume; else delete h.lume;
      h.shade = own(h.shade) ? h.shade : shade0;
      h.shadow = Object.assign({}, sh);
    });
    Object.keys(subs).forEach((id) => {
      const s = subs[id], ht = s.height == null ? 1 : +s.height, drop = Math.max(-1, Math.min(3, +s.drop || 0));
      s.dropDist = sh.dist * (1 + (ht > 0 ? drop : 0)); s.dropBlur = sh.blur; s.dropOp = sh.op * rel;
      delete s.drop;
    });
    // the OS overlay fell back to the dial's lume; it now falls back to the first lumed hand's
    if (!hex(D.overlay) && hex(D.handLume) && !D.comps.some((q) => q && q.type === 'wheel' && q.exposed === true && q.shows !== 'moon' && hex(q.accent))) {
      const first = D.comps.find((q) => q && q.type === 'hand' && hex(q.lume));
      if (!first || first.lume !== D.handLume) D.overlay = D.handLume;
    }
    delete D.secStyle; delete D.handLume; delete D.handShade;
    delete d.hands; delete d.handFinish;
    if (d.cfg && typeof d.cfg === 'object') ['shDist', 'shBlur', 'shOp', 'shColor', 'shMove', 'shRelief'].forEach((q) => delete d.cfg[q]);
    return d;
  }
  /* The ONE 4 → 5 step (glass overlay, v1.9.5). Schema 4 drew what lies in the glass inside the
   * drawn dial's 221 px radius: `glare` cover-fitted to 442 px at the centre, its 'light' white with
   * the picture's luminance x opacity for alpha; CRT lines from y = 11 (the dial's top) every
   * spacing, the glare under the lines. Schema 5 draws Orb Studio's overlay: the picture covers the
   * 466 px screen x `scale`, placed by `rotate`, `x`, `y`, clipped at `edge` (233), 'light' is Orb
   * Studio's Light only; the lines run from the top of the screen, under the picture. So a schema-4
   * design is handed the numbers that draw its old pixels: `luma` for its light, scale 442/466,
   * edge 221 on both, the lines' phase (11 mod spacing) and `over` when it carries both. A glare or
   * crt that already carries schema 5's own placement (`scale`, `edge`: what a converter writes into
   * an older document) is left as it is: no schema-4 editor ever wrote either. Pure: the document it
   * is handed is never touched. */
  static migrateGlassOverlay(doc) {
    const d = JSON.parse(JSON.stringify(doc)), D = d.design;
    if (!D || typeof D !== 'object') return d;
    const g = D.glare && typeof D.glare === 'object' ? D.glare : null, c = D.crt && typeof D.crt === 'object' ? D.crt : null;
    const v4g = !!(g && g.scale == null && g.edge == null), v4c = !!(c && c.edge == null && c.phase == null);
    if (v4g) { g.mode = g.mode === 'asis' ? 'asis' : 'luma'; g.scale = 442 / 466; g.edge = 221; }
    if (v4c) { const sp = Math.max(2, Math.min(8, Math.round(+c.spacing || 3))); c.edge = 221; c.phase = 11 % sp; if (g && g.art && v4g) c.over = true; }
    return d;
  }
  /* The ONE 5 -> 6 step (the glass drawn in code). A design whose glare wears one of the stock
   * photos the clock shipped (GLASS_PHOTO_LOOK, by the sha-256 of the picture's bytes) wears the
   * look drawn in code that replaced it: `art` becomes `gen` (glare -> room, cracked-1 -> cracked,
   * cracked-2 -> cracked-top), seed 1, and every other number (mode, opacity, scale, rotate, x, y,
   * edge) is kept, since a look is laid exactly as its photo was. The photo then leaves the
   * document's assets unless something else still names it. The picture is known by its bytes
   * when the document carries them (a data: URL hashed here), by an `orb-asset:<sha256>` ref (the
   * site's), by the sha256 the asset record states, and with no record at all by the id the
   * editor gave a stock pick (its name and the first eight of the sha-256). Any other picture,
   * your own, is left as it is. Pure: the document it is handed is never touched; idempotent. */
  static sha256Hex(u8) { return sha256Hex(u8); }
  static get GLASS_PHOTO_LOOK() { return Object.assign({}, GLASS_PHOTO_LOOK); }
  static migrateGlassDrawn(doc) {
    const d = JSON.parse(JSON.stringify(doc)), D = d.design;
    const g = D && typeof D === 'object' && D.glare && typeof D.glare === 'object' ? D.glare : null;
    if (!g || typeof g.art !== 'string' || !g.art || g.gen) return d;
    const assets = Array.isArray(d.assets) ? d.assets : [], rec = assets.find((a) => a && a.id === g.art) || null;
    const SHA = /^[0-9a-f]{64}$/;
    let sha = '';
    if (rec && typeof rec.dataUrl === 'string' && /^data:[^,]*;base64,/.test(rec.dataUrl)) {
      try { const b = atob(rec.dataUrl.slice(rec.dataUrl.indexOf(',') + 1)), u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); sha = sha256Hex(u); } catch (e) { sha = ''; }
    } else if (rec && typeof rec.dataUrl === 'string' && /^orb-asset:[0-9a-f]{64}$/.test(rec.dataUrl)) sha = rec.dataUrl.slice(10);
    else if (rec && SHA.test(String(rec.sha256))) sha = rec.sha256;
    else if (!rec) sha = Object.keys(GLASS_PHOTO_LOOK).find((h) => g.art.endsWith('-' + h.slice(0, 8))) || '';
    const look = Object.prototype.hasOwnProperty.call(GLASS_PHOTO_LOOK, sha) ? GLASS_PHOTO_LOOK[sha] : null;
    if (!look) return d;
    const art = g.art;
    delete g.art; delete g.seed;
    D.glare = Object.assign({ gen: look }, g);
    // the photo leaves with its last user: nothing else in the design may still name it
    if (rec && JSON.stringify(D).indexOf(JSON.stringify(art)) < 0) d.assets = assets.filter((a) => a !== rec);
    return d;
  }
  /* The ONE 1 → 2 step, shared by the class's session and the hub's host (clock-host.js
   * registers this very function as its app.migrate): every upload entry becomes what soundWrite
   * writes — its samples encoded ONCE into the entry's own file, and no inline pcm left behind.
   * Pure: the document it is handed is never touched (a plain deep copy is answered), it reads no
   * DOM, no clock and no state, and a design with no uploads comes back a copy of itself. */
  static migrateSoundFiles(doc) {
    const d = JSON.parse(JSON.stringify(doc)), up = d.sounds && d.sounds.up;
    if (up && typeof up === 'object') Object.keys(up).forEach((k) => { up[k] = Component.soundWrite(up[k] || {}); });
    return d;
  }
  /* One uploaded sound as the running editor holds it — {name, loop, rate, first, …} plus the
   * owner's file as `wav` and, while the page lives, the samples that file decodes to as
   * `pcm`. Three cases, never an exception:
   *   wav that soundRead accepts → the entry's own bytes stand, verbatim, with its samples;
   *   only pcm (schema 1, a hand-written file) → the samples are encoded ONCE into wav, and
   *     what the file decodes to is then the sound every later read sees;
   *   bytes that do not read (not a WAV, an encoding the orb cannot play, nothing playable in
   *     them) → the name is kept, `pcm: null`, and no wav is claimed: the slot owns no sound
   *     and bakes none, and the pane still says whose file it was. */
  static soundEntry(u) {
    const G = window.GorbBake, out = Object.assign({}, u);
    delete out.pcm; delete out.wav;
    const rd = G && G.soundRead && typeof u.wav === 'string' ? G.soundRead(u.wav) : null;
    if (rd) { out.wav = u.wav; out.pcm = rd.pcm; return out; }
    if (out.wav) delete out.wav;                                  // unreadable bytes: the name, not the file
    const pcm = G && G.soundPcm ? G.soundPcm(u.pcm)
      : u.pcm instanceof Int16Array ? u.pcm : Array.isArray(u.pcm) ? Int16Array.from(u.pcm) : null;
    if (!pcm || pcm.length < 2) { out.pcm = null; return out; }   // the baker refuses fewer than two samples
    out.pcm = pcm;
    if (G && G.soundFileUrl) { try { out.wav = G.soundFileUrl(pcm); } catch (e) { /* no file for these samples */ } }
    return out;
  }
  /* A design's whole `up` map, read into the form the running editor holds: every entry through
   * soundEntry, so opening is the one place a file's bytes become the sound the pane, the listen
   * button and the bake all read. Used by the class (applyDesignContent) and the hub's host
   * (clock-host.js's upsOf), which keeps a shared copy of the same function. */
  static soundEntries(up) {
    const o = {};
    Object.keys(up || {}).forEach((k) => { o[k] = Component.soundEntry(up[k] || {}); });
    return o;
  }
  /* One uploaded sound as a design file holds it: the entry's fields and its file, and never a
   * copy of the samples. A wav that is there is written exactly as it stands — the bytes the
   * owner's file arrived with are the bytes the next theme bakes from, so re-saving a design
   * must not encode them again. Only an entry that holds samples and no file (schema 1, or a
   * hand-written document) is encoded, once, through soundEntry. */
  static soundWrite(u) {
    const o = Object.assign({}, u);
    delete o.pcm;
    if (typeof o.wav === 'string') return o;
    delete o.wav;
    const r = Component.soundEntry(u);
    if (typeof r.wav === 'string') o.wav = r.wav;
    return o;
  }
  /* The whole `up` map of a design file: every sound the owner brought, in §3.1's form. */
  static soundUp(up) {
    const o = {};
    Object.keys(up || {}).forEach((k) => { o[k] = Component.soundWrite(up[k] || {}); });
    return o;
  }
  migrateDesign(o) { return this.session.migrate(o); }
  appVersion() { return this.session.version(); }
  designDoc(withArt) { return this.session.doc(withArt); }
  // the watch's part of the document; the session puts the envelope round it
  async designContent(withArt) {
    const D = this.design(), s = this.state, E = window.WatchEngine;
    const assets = withArt ? (await this.kitAssets(D)).filter((a) => !a.missing) : [];
    const snd = this.sndDesign();
    return { dial: s.dial, design: D, cfg: this.cfg(), seeds: s.seeds, caseStyle: s.caseStyle, caseMetal: s.caseMetal,
      glassStyle: s.glassStyle, train: s.train, caseOpen: s.caseOpen, themeName: s.themeName,
      sounds: withArt ? Object.assign({}, snd, { up: Component.soundUp(snd.up) }) : Object.assign({}, snd, { up: {} }), art: withArt, assets,
      // v1.9.5: the author's own fonts the design names travel as its pictures do (with the art), and
      // only when there are any, so a design that never took one keeps its bytes
      ...(withArt && E.ownFontsOf(D).length ? { fonts: E.ownFontDump(E.ownFontsOf(D)) } : {}) };
  }
  // Open a file: a baked .orbtheme (its design is read out of it) or a design file
  openFile(file) { return this.session.openFile(file); }
  /* Export: the browser's Save dialog where it has one (the app window's does), else the
   * download; 'saved', 'downloaded' or 'cancelled' */
  async saveFile(blob, name) {
    if (typeof window.showSaveFilePicker === 'function' && window.OrbTheme && window.OrbTheme.saveFile) return window.OrbTheme.saveFile(blob, name);
    this.download(blob, name);
    return 'downloaded';
  }
  // a design back into the editor: the session's envelope refusals, then the watch's own
  applyDesignDoc(o, from) { return this.session.apply(o, from); }
  applyDesignContent(o, from) {
    const E = window.WatchEngine;
    if (!o.design || !Array.isArray(o.design.comps) || !E.template(o.dial)) return CW('clock.that-design-has-no-watch-in-it');
    const r = E.assetRestore(o.assets || []);
    const fr = E.ownFontRestore(o.fonts || []), fmiss = E.ownFontsOf(o.design).filter((k) => !E.ownFontGet(k));
    const refs = this.artRefs(o.design), miss = refs.filter((x) => !E.assetKnown(x.id));
    this.setState((st) => ({
      dial: o.dial, designs: { ...st.designs, [o.dial]: E.canonDesign(JSON.parse(JSON.stringify(o.design))) },
      ...(o.cfg ? { cfg: o.cfg } : {}), ...(o.seeds ? { seeds: o.seeds } : {}), ...(o.train ? { train: o.train } : {}),
      ...(o.caseStyle ? { caseStyle: o.caseStyle } : {}), ...(o.caseMetal ? { caseMetal: o.caseMetal } : {}), ...(o.glassStyle ? { glassStyle: o.glassStyle } : {}),
      ...(o.caseOpen ? { caseOpen: o.caseOpen } : {}),
      ...(o.sounds ? { sounds: { ...st.sounds, [o.dial]: Object.assign({}, o.sounds, { up: Component.soundEntries(o.sounds.up) }) } } : {}), themeName: o.themeName || '',
      sel: null, selKind: null, step: 'parts', tab: 'comps',
      status: (o.art === false ? (refs.length ? (from ? CW('clock.reopened-themename-from-from-it-was', { themename: o.themeName || E.template(o.dial).name, from: from, n: refs.length }) : CW('clock.reopened-themename-it-was-saved', { themename: o.themeName || E.template(o.dial).name, n: refs.length })) : (from ? CW('clock.reopened-themename-from-from-it-was-2', { themename: o.themeName || E.template(o.dial).name, from: from }) : CW('clock.reopened-themename-it-was-saved-2', { themename: o.themeName || E.template(o.dial).name }))) : (r.added ? ((miss.length && o.art !== false ? miss.length : 0) ? (from ? CW('clock.reopened-themename-from-from-with-missing', { themename: o.themeName || E.template(o.dial).name, from: from, n: r.added, miss: (miss.length && o.art !== false ? miss.length : 0) }) : CW('clock.reopened-themename-with-added-art-missing', { themename: o.themeName || E.template(o.dial).name, n: r.added, miss: (miss.length && o.art !== false ? miss.length : 0) })) : (from ? CW('clock.reopened-themename-from-from-with', { themename: o.themeName || E.template(o.dial).name, from: from, n: r.added }) : CW('clock.reopened-themename-with-added-art', { themename: o.themeName || E.template(o.dial).name, n: r.added }))) : ((miss.length && o.art !== false ? miss.length : 0) ? (from ? CW('clock.reopened-themename-from-from-missing', { themename: o.themeName || E.template(o.dial).name, from: from, miss: (miss.length && o.art !== false ? miss.length : 0) }) : CW('clock.reopened-themename-missing-send', { themename: o.themeName || E.template(o.dial).name, miss: (miss.length && o.art !== false ? miss.length : 0) })) : (from ? CW('clock.reopened-themename-from-from-send', { themename: o.themeName || E.template(o.dial).name, from: from }) : CW('clock.reopened-themename-send', { themename: o.themeName || E.template(o.dial).name }))))),
    }));
    // a font record the editor would not take, or a font the design names with no bytes here: said, and drawn in the default face
    if (fr.refused || fmiss.length) this.setState((st) => ({ status: (st.status ? st.status + ' ' : '') + CW('clock.own-fonts-not-opened', { n: Math.max(fr.refused, fmiss.length) }) }));
    this.faces = {}; if (this.buildMovement) this.buildMovement();
    return null;
  }
  // ?theme=<card stem> (the hub's Edit door): the design comes through the hub, off the shelf copy or the card
  /* D43 P5: the build flow. Steps over the existing views: each step shows one or more
   * of the tabs every field builder already answers to, so nothing a tab offered is
   * lost — the steps choose, order and explain. A selection that lands on a tab the
   * current step does not show moves to the step that does (stepNow). P5b (§4.2) folded
   * Arrange into the layers panel, which every step shows. */
  STEPS = [
    ['start', CW('clock.start'), ['start'], CW('clock.pick-a-finished-watch-to-change-or')],
    // owner, 2026-11-06: two sub-tabs rather than one long scroll -- the train, and the plate behind it
    ['movement', CW('clock.movement'), ['move', 'insides'], CW('clock.the-movement-is-the-back-of-the')],
    ['dial', CW('layer.dial'), ['dial', 'timing'], CW('clock.the-dial-s-style-its-print-numerals')],
    // D43 P5c: one view. Nothing selected shows the catalogue (a hand is one of its entries);
    // a selected part, a hand included, shows its own panel alone.
    ['parts', CW('clock.parts'), ['comps', 'hands'], CW('clock.add-what-the-dial-shows-hands-sub')],
    ['finish', CW('clock.finish'), ['light', 'case', 'outer', 'glass', 'sound'], CW('clock.light-case-and-glass-and-the-sounds')],
    ['render', CW('clock.render'), ['export'], CW('clock.check-it-fits-the-orb-then-send-it')],
  ];
  SUBLABEL = { comps: CW('clock.parts'), hands: CW('clock.hand'), timing: CW('clock.timing'), dial: CW('layer.dial'), light: CW('clock.light'), case: CW('clock.case'), outer: CW('clock.outer-shine'), glass: CW('layer.glass'), sound: CW('clock.sound'), move: CW('layer.geartrain'), insides: CW('layer.movement'), export: CW('clock.export') };
  MOODS = [
    ['as', CW('clock.as-designed'), {}],
    ['lamp', CW('clock.warm-lamp'), { glow: 1.2, temp: 2200, hue: 30, hueSat: 0, outerLight: 0.8, outerTemp: 2700, outerHue: 210, outerSat: 0, wb: 6500 }],
    ['day', CW('clock.daylight'), { glow: 0.6, temp: 4500, hue: 30, hueSat: 0, outerLight: 1.2, outerTemp: 5600, outerHue: 210, outerSat: 0, wb: 6500 }],
    ['studio', CW('clock.studio'), { glow: 0.9, temp: 3200, hue: 30, hueSat: 0, outerLight: 1, outerTemp: 4500, outerHue: 210, outerSat: 0, wb: 6500 }],
    ['night', CW('clock.night'), { glow: 1.4, temp: 1900, hue: 30, hueSat: 0, outerLight: 0.5, outerTemp: 7000, outerHue: 210, outerSat: 0, wb: 6000 }],
    ['none', CW('clock.no-light'), { glow: 0, outerLight: 0 }],
  ];
  stepNow() {
    const s = this.state, tab = s.tab, at = this.STEPS.find((x) => x[0] === s.step);
    if (at && at[2].includes(tab)) return at;
    return this.STEPS.find((x) => x[0] !== 'start' && x[2].includes(tab)) || this.STEPS[2];
  }
  /* The inspector's pane, as the depth table names it (clock-bench-phase1 §4.3): a selected hand
   * or part by its kind, else the tab's own pane; '' for the parts catalogue and the gallery. */
  PANE_OF_TAB = { dial: 'dial', timing: 'timing', move: 'geartrain', insides: 'movement', light: 'light', case: 'case', outer: 'outer', glass: 'glass', sound: 'sound' };
  paneOf() {
    const s = this.state, step = this.stepNow()[0];
    if (s.selKind === 'hand' && s.sel != null && step === 'parts') return 'hand';
    if (s.tab === 'comps') {
      const c = s.selKind !== 'dial' && s.selKind !== 'move' && ((this.design() || {}).comps || []).find((q) => q.id === s.sel && q.type !== 'hand');
      return c ? c.type : '';
    }
    return step === 'parts' || step === 'start' || step === 'render' ? '' : this.PANE_OF_TAB[s.tab] || '';
  }
  depthOf(pane) {
    const T = pane && window.OrbStudio && window.OrbStudio.depthTable ? window.OrbStudio.depthTable('clock') : null;
    return T && T[pane] && typeof T[pane] === 'object' ? T[pane] : null;
  }
  goStep(id) { const st = this.STEPS.find((x) => x[0] === id); if (st) this.setState({ step: id, tab: st[2][0] }); }
  setDial(on) {
    this.upd((d) => { if (on) delete d.noDial; else d.noDial = true; });
    this.setState(on ? { status: CW('clock.the-dial-is-back'), sel: 'dial', selKind: 'dial', step: 'dial', tab: 'dial' }
      : { status: CW('clock.the-dial-is-removed-the-movement'), sel: null, selKind: null });
  }
  /* From scratch (owner, 2026-11-06): nothing at all -- no dial, no parts, no case, no glass, no
   * light -- so the author builds every piece. It owns every setting a template pick sets, so
   * nothing rides over from the last template looked at (Wave's diver bezel did, in black). */
  fromScratch() {
    const P = window.WatchEngine.SCRATCH;
    // its own slot ('scratch', template()): a fresh start drops what was built there before (Ctrl+Z
    // brings it back) and never touches a gallery watch's edits
    this.setState((st) => { const designs = { ...st.designs }; delete designs.scratch; return { dial: 'scratch', designs, sel: null, selKind: null, themeName: '', step: 'movement', tab: 'move',
      cfg: { ...P.cfg }, train: P.train, caseStyle: P.caseStyle, caseMetal: P.caseMetal, glassStyle: P.glassStyle, scratch: true,
      hidden: { ...st.hidden, ids: {} },
      status: CW('clock.nothing-yet-no-dial-no-parts-no-case') }; });
  }
  setMood(vals) {
    const def = this.DEF;
    ['glow', 'temp', 'hue', 'hueSat', 'outerLight', 'outerTemp', 'outerHue', 'outerSat', 'wb'].forEach((k) => this.setCfg(k, vals[k] !== undefined ? vals[k] : def[k]));
  }
  /* Fold a run of rows: the first `keep` show, the rest behind one More chip. */
  foldRows(rows, key, keep) {
    const open = !!(this.state.more || {})[key];
    return window.OrbStudio.fieldKit().fold(rows, keep, open, () => this.setState((st) => ({ more: { ...(st.more || {}), [key]: !open } })));
  }

  renderVals() {
    const v = this.renderVals0(), s = this.state, E = window.WatchEngine, st = this.stepNow(), step = st[0];
    const tabs = st[2], ready = !!(this.ready && E), d = ready ? (this.design() || {}) : {};
    const head = (f) => f && f.isHead;
    const out = {
      stepOpts: this.STEPS.map(([id, label, , tip], i) => ({ num: i + 1, label, tip, cls: id === step ? 'on' : '', bg: id === step ? 'var(--prim)' : 'transparent', fg: id === step ? 'var(--prim-fg)' : 'var(--mut)', pick: () => this.goStep(id) })),
      hasSubs: tabs.length > 1 && step !== 'parts',
      subOpts: tabs.map((t) => ({ label: this.SUBLABEL[t] || t, cls: s.tab === t ? 'on' : '', bg: s.tab === t ? 'var(--prim)' : 'transparent', bd: s.tab === t ? 'var(--prim)' : 'var(--line-2)', fg: s.tab === t ? 'var(--prim-fg)' : 'var(--mut)', pick: () => this.setState({ step, tab: t }) })),
      isStart: step === 'start',
      hasTabReset: step === 'start' ? false : v.hasTabReset,   // P1-7: the inspector's Reset is one part's, and the start step selects nothing
      isComps: step === 'parts' && (v.isComps || (v.isHands && !(s.selKind === 'hand' && s.sel != null))), isHands: v.isHands && step === 'parts' && s.selKind === 'hand' && s.sel != null,
      diagOpen: !!s.diag, diagLabel: (s.diag ? CW('clock.hide-diagnostics') : CW('clock.diagnostics')), toggleDiag: () => this.setState((x) => (x.diag ? { diag: false, playing: true, slow: false } : { diag: true })), diagCls: s.diag ? 'on' : '',
      // v1.9.8 (owner 2026-11-28): the frame inspector closes (its x, Escape, or the toggle that
      // opened it), and closing puts the stage back to normal playback: stepping paused it
      closeDiag: () => this.setState({ diag: false, playing: true, slow: false }), closeDiagLabel: CW('clock.close-the-frame-inspector'),
      // D43 §4.2: the studio's chrome
      playIcon: s.playing ? '\u275a\u275a' : '\u25b6',
      // N2: Add a part opens and closes the catalogue under it, in the left pane; the selection
      // and the right pane stay where they are (a part added on a selected sub-dial goes on it)
      addLabel: CW('clock.add-a-part'), addOpen: !!s.addOpen, toggleAdd: () => this.setState((st) => ({ addOpen: !st.addOpen })),
      fitShort: '', fitDot: 'var(--dim)',
      fromScratch: () => this.fromScratch(),
    };
    const short = (t, n) => String(t || '').split(/ · |[.;:\u2014]/).slice(0, n).join(' · ').trim();
    out.dials = (v.dials || []).map((d) => Object.assign({}, d, { short: short(d.blurb, 2) }));
    out.trainOpts = (v.trainOpts || []).map((t) => Object.assign({}, t, { short: short(t.blurb, 1) }));
    out.timeOpts = (v.timeOpts || []).map((c, i) => Object.assign({}, c, { label: [CW('clock.live'), '10:09', CW('clock.dates')][i] || c.label, tip: [CW('clock.the-time-now'), CW('clock.the-classic-10-09-pose'), CW('clock.step-through-dates-to-check-every')][i] || '' }));
    // Start shows the gallery alone; the dial's own fields belong to the Dial step
    let fields = v.fields;   // the Start view has no builder of its own: the gallery is its whole pane
    // the pane's three depths (clock-bench-phase1 §4.3): its entry in clock-depth.js; a pane with
    // one has no More chips and no accordion of its own, the depths fold it instead
    const pane = ready ? this.paneOf() : '', depth = this.depthOf(pane);
    // Parts: the add catalogue, with what the dial can and cannot take, and why
    if (ready) {
      const inp = this.stackInput(), rc = inp && window.OrbStack ? window.OrbStack.rowCount(inp) : { rows: 0, cap: 24 };
      // v1.9.5 D4: the dial's pointer slots (the bake's CLK_AUX_MAX), refused on the card before they run out
      const ptrCap = window.GorbBake && window.GorbBake.caps ? window.GorbBake.caps.aux : 0;
      const sel0 = (d.comps || []).find((c) => c.id === s.sel), sel = sel0 && sel0.type === 'hand' && sel0.host !== 'dial' ? (d.comps || []).find((c) => c.id === sel0.host) : sel0, onSub = sel && sel.type === 'subdial';
      const BLURB = { wheel: CW('clock.a-printed-disc-under-the-dial-or-a'), cutout: CW('clock.another-window-onto-the-selected'), index: CW('clock.a-reading-line-on-the-glass-at-the'), hand: CW('clock.a-pointer-on-the-dial-or-a-sub-dial'), subdial: CW('clock.a-small-dial-of-its-own-seconds'), window: CW('clock.a-line-of-text-redrawn-for-each'),
        moon: CW('clock.the-moon-redrawn-for-each-phase-a'), flare: CW('clock.printed-or-applied-text-a-logo-or-a'), opening: CW('clock.a-cut-through-the-dial-that-shows') };
      const LIVE = { window: 1, moon: 1, hand: 1, wheel: 1 };
      // change 7 (clock-bench-phase1 §5.2): the everyday parts first, then the Watchmaker group (the
      // parts the prototype tucks away: turning wheels, cut-outs, reading lines, openings); none removed
      const WM = { wheel: 1, cutout: 1, index: 1, opening: 1 }, kinds = [['hand', '']].concat(Object.entries(E.COMP_TYPES));
      const OWN = { hand: 'clock.hand' };   // the catalogue's first row is a hand, which the engine's table does not name: no grey tag
      out.catOpts = (d.noDial ? [{ label: CW('clock.dial-2'), blurb: CW('clock.the-dial-itself-its-surface-colour'), tip: CW('clock.put-the-dial-back'), op: 1, cursor: 'pointer', go: () => this.setDial(true) }] : []).concat(kinds.filter(([t]) => !WM[t]).concat(kinds.filter(([t]) => WM[t])).map(([t, engine], i, all) => {
        const why = (LIVE[t] && rc.rows + 1 > rc.cap ? CW('clock.r6-one-more-live-row-would-pass-the', { cap: rc.cap, next: rc.rows + 1 })
          : (t === 'hand' || t === 'subdial') && ptrCap && this.pointersAfter3(t, t !== 'subdial' && onSub ? sel.id : 'dial', d) > ptrCap
            ? (t === 'hand' ? CW('clock.pointer-slots-full-hand', { cap: ptrCap }) : CW('clock.pointer-slots-full-subdial', { cap: ptrCap })) : '');
        // the card is the owner's word, the grey tag the engine's own (§3.4); a row R6 refuses says so in the tag
        const own = OWN[t] ? CW(OWN[t]) : CW('comp.' + t);
        const name = (onSub && t !== 'subdial' && t !== 'opening' ? CW('clock.label-on-this-sub-dial', { label: own }) : CW('clock.label', { label: own }));
        // the card's grey tag: the engine's own name, and where the cap refuses a word that says so
        // (v1.9.5 D1: never the bare rule id)
        const tg = [OrbStudio.tagShown(engine, own), why ? CW('clock.cap-full-tag') : ''].filter(Boolean).join(' \u00b7 ');
        const from = t === 'hand' && !why ? this.newHandLook(onSub ? sel.id : 'dial', 0, 0).from : null, fromHc = from != null ? (d.comps || []).find((q) => String(q.id) === String(from)) : null;
        const blurb = why || (fromHc ? (BLURB[t] || '') + ' \u00b7 ' + CW('clock.hand-look-from', { hand: this.partLabel3(fromHc, d.comps) }) : BLURB[t] || '');
        return { label: name, tag: tg, blurb, tip: blurb,
          wm: !!WM[t], group: WM[t] && !(i && WM[all[i - 1][0]]) ? CW('clock.watchmaker-parts') : '',
          op: why ? 0.45 : 1, cursor: why ? 'not-allowed' : 'pointer', go: why ? () => this.setState({ status: why }) : () => { this.setState({ addOpen: false }); this.addComp(t); } };
      }));
      // change 7: For the whole watch, under the list: the settings that are no layer, each opening
      // its own pane (the tab's), with no step tab pressed. Case, Outer shine and Glass are not here:
      // they are the Crystal's three rows at the top of the layer list (E5), and listing them twice
      // was the duplicate greg found on v1.9.5 (v1.9.7).
      out.wholeOpts = [['timing', 'dial', CW('clock.timing'), CW('clock.whole-timing-note'), '◔'],
        ['light', 'finish', CW('clock.light'), CW('clock.whole-light-note'), '☼'],
        ['sound', 'finish', CW('clock.sound'), CW('clock.whole-sound-note'), '♪']].map(([tab, stp, label, note, icon]) => ({ tab, label, note, icon,
        on: s.tab === tab && step === stp && !(s.selKind === 'hand' && s.sel != null && step === 'parts'),
        pick: () => { this._scrollTo = '#'; this.setState({ sel: null, selKind: null, step: stp, tab }); } }));
      // Render: does it fit the orb (the verdict is the OS's, theme@1/measure; the pace is
      // the clock's own device-pace model, _devPace, which prices a seconds sweep across plates)
      const b = this.budget ? this.budget() : null, want = b ? (b.dev && b.dev.need) || b.fps : 0, pace = b && b.dev && b.dev.pace ? b.dev.pace : want;
      const V = window.OrbTheme.fit({ rows: rc.rows, cap: rc.cap, want, pace });
      // the verdict said from its numbers in the kit's words (studio@1's verdictWords), not measure.js's English
      const VW = window.OrbStudio && window.OrbStudio.verdictWords ? window.OrbStudio.verdictWords(V) : V;
      out.badgeText = VW.text;
      out.badgeNote = VW.note;
      out.badgeTip = CW('clock.the-device-pace-model-s-estimate-for');
      // a sweep's plans still being priced: the rate in hand is a placeholder, not the answer
      out.fitShort = b && b.pricing ? CW('clock.pricing') : VW.short;
      out.fitDot = V.color;
      out.badgeFg = V.color; out.badgeBd = V.border; out.badgeBg = V.background;
    }
    // Finish · Light: moods first, the sliders behind More
    if (ready && s.tab === 'light' && fields.length) {
      const c = this.cfg(), keys = ['glow', 'temp', 'hue', 'hueSat', 'outerLight', 'outerTemp', 'outerHue', 'outerSat', 'wb'];
      const isMood = (vals) => keys.every((k) => +c[k] === +(vals[k] !== undefined ? vals[k] : this.DEF[k]));
      const proto = fields.find((f) => f.isRow) || {};
      const moodRow = Object.assign({}, proto, { key: 'clock.mood', tag: '', label: CW('clock.mood'), valText: '', isRange: false, isSelect: false, isSwatch: false, isColor: false, isText: false, isFile: false, isNote: false, hasLink: false, isChips: true,
        opts: this.MOODS.map(([id, label, vals]) => ({ label, bg: isMood(vals) ? 'var(--prim)' : 'var(--raise)', bd: isMood(vals) ? 'var(--prim)' : 'var(--line-2)', fg: isMood(vals) ? 'var(--prim-fg)' : 'var(--fg)', pick: () => this.setMood(vals) })) });
      const moodHead = Object.assign({}, fields.find(head) || proto, { key: 'clock.lighting', tag: '', label: CW('clock.lighting'), isHead: true, isRow: false });
      fields = [moodHead, moodRow].concat(depth ? fields : this.foldRows(fields, 'light', 0));
    }
    // Parts / Arrange: a complication's fields grouped by part — Placement, Shape, Paint
    if (ready && s.tab === 'comps' && fields.length && (d.comps || []).some((c) => c.id === s.sel)) {
      // the Name stands above every section
      const nameRow = fields.find((f) => f && f.isText && f.label === 'Name');
      if (nameRow) fields = fields.filter((f) => f !== nameRow);
      const PLACE = /^(Host|Angle|Distance|Rotation|Radius|Width|Height|Size|Place it|Offset|Position)\b/;
      const PAINT = /(colou?r|Texture|Vivid|Custom|Shading|Lume|Finish)/i;
      const proto = fields.find((f) => f.isRow) || {};
      const H = (label) => Object.assign({}, proto, label && typeof label === 'object' ? { label: label.text, key: label.key, tag: label.tag || '' } : { label }, { isHead: true, isRow: false });
      // D43 P5d.2: a face's form and the geometry its hands ride stand in a group of their own, unfolded
      const FORM = /^(Form|Direction|Track angle|Track length|Slot frame|Slot width|Slot shows|Start|Sweep)$/;
      const isForm = (f) => FORM.test(f.label) || (f.isChips && (f.opts || []).some((o) => /Set from the art|Click on the dial/.test(o.label))) || (f.isNote && /^Set from the art/.test(f.note || ''));
      const selC = (d.comps || []).find((c) => c.id === s.sel);
      if (selC && (selC.type === 'wheel' || selC.type === 'cutout' || selC.type === 'index')) {
        // D43 P5d.3c: a wheel and a cutout lay out their own sections (Form, Figures, Motion), unfolded,
        // under the placement every part shares
        const pl = fields.filter((f) => !f.isHead && /^(Host|Angle|Distance)$/.test(f.label)), rest = fields.filter((f) => pl.indexOf(f) < 0);
        fields = (pl.length ? [H(CW.label('clock.placement'))].concat(pl) : []).concat(rest[0] && rest[0].isHead ? [] : [H((selC.type === 'wheel' ? CW.label('clock.wheel') : (selC.type === 'index' ? CW.label('clock.index') : CW.label('clock.cutout'))))]).concat(rest);
      } else {
      const form = [], place = [], shape = [], paint = [];
      fields.forEach((f) => { if (f.isHead) shape.push(f); else if (isForm(f)) form.push(f); else if (PLACE.test(f.label)) place.push(f); else if (PAINT.test(f.label)) paint.push(f); else shape.push(f); });
      fields = [].concat(form.length ? [H(CW.label('clock.form'))].concat(form) : [],
                         place.length ? [H(CW.label('clock.placement'))].concat(place) : [],
                         shape.length ? [H(CW.label('clock.shape'))].concat(shape) : [],
                         paint.length ? [H(CW.label('clock.paint'))].concat(paint) : []);
      }
      if (nameRow) fields = [nameRow].concat(fields);
    }
    // Hands: each panel reads Shape, Paint, Motion; the artwork upload folds behind its own toggle
    if (Array.isArray(v.handRows)) out.handRows = v.handRows.map((h) => {
      const key = 'art:' + h.anchor, open = !!(s.more || {})[key] || !!h.hasArt;
      return Object.assign({}, h, { artOpen: open, artToggleLabel: (open ? CW('clock.hide-artwork') : CW('clock.artwork-use-your-own-png-or-svg')),
        toggleArt: () => this.setState((x) => ({ more: { ...(x.more || {}), [key]: !open } })) });
    });
    // D43 §4.2: the inspector names what it shows — the selection, or the step's view
    const selComp = s.selKind !== 'hand' && s.selKind !== 'dial' && s.selKind !== 'move' ? (d.comps || []).find((c) => c.id === s.sel && c.type !== 'hand') : null;
    const selHand = s.selKind === 'hand' && s.sel != null ? (out.handRows || []).find((h) => h.anchor === 'hand-' + s.sel) : null;
    out.handRows = selHand && step === 'parts' ? [selHand] : [];
    if (v.isHands && step === 'parts') fields = selHand && this._K ? this.handFields(selHand, this._K, this.handComp(s.sel) || {}) : [];
    // owner, 2026-11-05: a part's sections fold, all but the one last used (an accordion per
    // kind of part, so a sub-dial opens where the last sub-dial was left)
    if (!depth && ((selHand && step === 'parts') || (selComp && s.tab === 'comps'))) fields = this.foldSections(fields, selHand ? 'hand' : selComp.type);
    out.hasSelAny = s.sel != null || s.selKind != null;
    if (s.selKind === 'comp' && selComp) { out.inspKind = (E.COMP_TYPES && E.COMP_TYPES[selComp.type] ? CW('comp.' + selComp.type) : '') || CW('clock.complication'); out.inspTitle = v.selTitle || out.inspKind; }
    else if (selHand) { out.inspKind = CW('clock.hand'); out.inspTitle = selHand.label; }
    else if (s.selKind === 'dial') { out.inspKind = CW('clock.dial'); out.inspTitle = out.dialName || CW('clock.dial'); }
    else if (s.selKind === 'move' && (s.tab === 'move' || s.tab === 'insides')) { out.inspKind = CW('clock.movement'); out.inspTitle = (s.sel === 'movement' ? CW('clock.clock-insides') : CW('clock.geartrain')); }
    else { out.inspKind = st[1]; out.inspTitle = step === 'start' ? CW('clock.start-a-theme') : step === 'render' ? CW('clock.render') : (this.SUBLABEL[s.tab] || st[1]); }
    // owner, 2026-11-06: the dial is a part too, and may go (the movement then shows whole)
    const selDial = s.selKind === 'dial' && ready && !d.noDial;
    out.hasDel = !!((s.selKind === 'comp' && selComp) || selHand || selDial);
    out.delLabel = selComp ? ((E.COMP_TYPES && E.COMP_TYPES[selComp.type] ? CW('comp.' + selComp.type) : '') || CW('clock.part')).toLowerCase() : (selHand ? CW('clock.hand-2') : (selDial ? CW('clock.the-dial') : ''));
    out.delSel = () => { if (selComp) this.delComp(selComp.id); else if (selHand) this.delComp(s.sel); else if (selDial) this.setDial(false); };
    out.fields = fields.map((f) => (f && f.isRow ? Object.assign({}, f, { rowCls: f.isRange ? '' : 'wide' }) : f));
    const more = s.more || {}, dk = (w) => 'depth:' + pane + ':' + w;
    out.pane = pane; out.depth = depth;
    out.depthFold = { fine: !!more[dk('fine')], wm: !!more[dk('wm')], toggle: (w) => this.setState((st) => ({ more: { ...(st.more || {}), [dk(w)]: !(st.more || {})[dk(w)] } })) };
    const R = Object.assign(v, out);
    return Object.assign(R, this.studioVals(R));
  }
  /* theme-editor-kit-plan K6: the shell's parts (studio@1) are the OS's; what the clock hands
   * them is these props, made from the values above, so every value the page showed before is
   * still the clock's and only the markup that shows it moved. */
  /* The shell parts the hosted panes draw (clock-host.js): the layers, the toolbar and the
   * inspector's rows. E7 2d moved the rest of the chrome to Orb Manager's host: its top bar,
    * start, Render step, send and duplicate dialogs, confirm, calibration and stage glass. */
  /* design §6.3: a web host's words, for the two notes this class still owns. theme@1 says
   * which host served the page; with no theme@1 loaded (a bare editor page, the node suites)
   * the hub's sentence is the one that has always been true here. The send, library and
   * Render chrome the old composer worded are the host's now, so only these take it. */
  hostText(hub, web) {
    const T = window.OrbTheme;
    return T && typeof T.hostText === 'function' ? T.hostText(hub, web) : hub;
  }
  studioVals(R) {
    const T = window.OrbStudio, O = window.OrbTheme;
    if (!T || !O) return {};
    return {
      studioTool: { play: { icon: R.playIcon, label: R.playLabel, on: R.toggle }, time: R.timeOpts,
        render: R.renderOpts, wipe: R.isCompare ? { value: R.wipeVal, on: R.setWipe } : null },
      studioLayers: { title: CW('clock.layers'), rows: R.stackRows, warnings: R.stackWarns,
        cap: { text: R.stackMoving || R.stackCapShort, color: R.stackCapFg, tip: CW('clock.r6-the-live-rows-the-bake-ships') },
        add: { label: R.addLabel, on: R.toggleAdd, open: !!R.addOpen, tip: CW('clock.open-the-parts-catalogue-on-the') } },
      studioFields: { fields: R.fields, depth: R.depth || null, fold: R.depthFold },
    };
  }
  renderVals0() {
    /* HB.fps is the BANK rate: the sampler's own tempo, and what a banked
     * carrier ships as tick_rate. HB.dev.pace is what the glass will hold --
     * the scheduler can floor below the bank, and a still carrier's ticks pay
     * the hand re-composite the row ladder can't price. Every label that
     * reads as "the rate you'll SEE" takes the pace; the bank rate rides as
     * the appendix, because the frame stepper really does cycle bank samples. */
    const s = this.state, HB = this.budget(), F = HB.fps, DEV = HB.dev.pace, B = this.B, pad = (n) => String(n).padStart(2, '0'), c0 = this.cfg();
    // the rate a label quotes: a plan's hands and gears, else the pace against the bank's tempo
    const rateTxt = (HB.dev.planned ? (HB.dev.gears && HB.dev.gears !== DEV ? CW('clock.dev-fps-gears-gears', { dev: DEV, gears: HB.dev.gears }) : CW('clock.dev-fps', { dev: DEV })) : (DEV < F ? CW('clock.dev-fps-bank-f', { dev: DEV, f: F }) : CW('clock.f-fps', { f: F })));
    const PRC = (HB.pricing ? CW('clock.pricing-2') : '');   // until the live plans land, the rate is a placeholder
    const stop = (fn) => () => this.setState((st) => ({ playing: false, frame: fn(st.frame) }));
    const E = window.WatchEngine, ready = !!(this.ready && E);
    const PR = ready ? this.preset() : null, D = ready ? this.design() : { comps: [], centre: {} };
    const on = (b) => ({ cls: b ? 'on' : '', bg: b ? 'var(--prim)' : 'var(--raise)', bd: b ? 'var(--prim)' : 'var(--line-2)', fg: b ? 'var(--prim-fg)' : 'var(--fg)' });
    const fc = ready ? this.face() : null, tr = ready ? this.train() : { deg: 0, by: null };
    const cap = (t) => t[0].toUpperCase() + t.slice(1);
    const subs = D.comps.filter((c) => c.type === 'subdial');
    // a part's number: its place among the parts, hands left out, as the Parts list counts them
    const num = (cid) => D.comps.filter((c) => c.type !== 'hand').findIndex((c) => c.id === cid) + 1;
    const compTitle = (c) => !ready ? '' : c.type === 'wheel' || c.type === 'cutout' || c.type === 'index' ? (window.OrbStack ? window.OrbStack.compTitle(c, E) : c.type) : (c.type === 'subdial' ? (c.form === 'slider' ? CW('clock.subdial-slider') : CW('clock.subdial')) : (c.type === 'window' ? CW('clock.shows-window', { shows: E.SHOWS[c.shows] }) : (c.type === 'moon' ? CW('clock.moon-phase') : (c.type === 'flare' ? CW('clock.flare-icon', { icon: E.FLARE_ICONS[c.icon] || '' }) : c.show === 'balance' ? CW('clock.escapement-opening') : CW('clock.opening')))));
    // a part's name: the author's own, else a default unique on the dial (stack.js partName)
    const partName = (c) => (!c ? '' : window.OrbStack ? window.OrbStack.partName(c, D.comps, E) : compTitle(c));
    const nameOf = (cid) => partName(D.comps.find((c) => c.id === cid));
    const hostName = (h) => (!h || h === 'dial' ? 'dial' : h === 'plate' ? CW('clock.movement-plate') : nameOf(h));
    // the selected complication: a hand is a comp too (D43 P5c), but it has its own panel
    const sel = s.selKind !== 'hand' && s.selKind !== 'dial' && s.selKind !== 'move' ? D.comps.find((c) => c.id === s.sel && c.type !== 'hand') : null;
    const feats = ready ? E.features(s.train) : [];
    const opt = (obj) => Object.entries(obj).map(([v, label]) => ({ v, label: optName(obj, v, label) }));
    /* The inspector's field builders are the OS's (studio@1 fieldKit, theme-editor-kit-plan K7).
     * The clock says where a half-typed colour is kept (per selection), how to redraw, and which
     * choice of a select means "follow the source": the options marked k: 'match' follow the
     * dial, "Default…" the hand defaults. Its swatches are its own dial colours. */
    this._drafts = this._drafts || {};
    const K = window.OrbStudio.fieldKit({ drafts: this._drafts, refresh: () => this.forceUpdate(), scope: () => s.sel || 'dial', palette: this.palette || null,
      inherit: [{ k: ['match'], src: CW('clock.the-dial') }, { k: ['default'], src: CW('clock.the-defaults') }] });
    const { mark, mk, linkOf, H, Rg, Sl, Ch, Nt, Co, Tx, Fi } = K;
    this._K = K;
    const isHexColor = (v) => /^#[0-9a-f]{6}$/i.test(String(v || ''));
    const Sw = (label, value, keys, onv, extra) => K.Sw(label, value,
      keys.map((k) => ({ k, label: optName(E.COLOR_NAMES, k), bg: 'linear-gradient(135deg,' + E.DIAL_COLORS[k][0] + ',' + E.DIAL_COLORS[k][1] + ')' })), onv,
      extra, (o) => (o.k === 'match' ? 'match' : o.label));
    const T = ready ? E.TRAINS[s.train] : null;

    const selFields = [];
    if (sel && ready) {
      const set = (k, n) => (v) => this.setComp(sel.id, { [k]: n ? +v : v });
      const R = (label, k, min, max, step, fmt, dflt) => { const v = sel[k] == null ? (dflt ?? 0) : +sel[k]; selFields.push(Rg(label, v, min, max, step, set(k, true), fmt ? fmt(v) : String(v))); };
      const Sx = (label, k, opts, n) => selFields.push(Sl(label, String(sel[k] ?? ''), opts, set(k, n)));
      const Cx = (label, k, opts, dflt) => selFields.push(Ch(label, sel[k] ?? dflt, opts, set(k)));
      const follow = sel.type === 'opening' && sel.show === 'balance', isIx = sel.type === 'index', cut = sel.type === 'cutout' || isIx;
      // owner, 2026-11-05: every part has a name, the default until the author types one
      selFields.push(this.nameField(sel, partName(Object.assign({}, sel, { name: '' })), Tx));
      /* P5d.3n: an index, on the glass where its wheel reads: across that wheel or every ring sharing it */
      if (isIx) {
        const wheels = D.comps.filter((c) => c.type === 'wheel' && c.shows !== 'moon' && c.form !== 'barrel'), hw = D.comps.find((c) => c.id === sel.host) || {};
        const li = ((fc && fc.lay && fc.lay.indexes) || []).find((q) => String(q.id) === String(sel.id));
        Sx(CW.label('clock.wheel'), 'host', wheels.map((c) => ({ v: c.id, label: partName(c) })));
        Cx(CW.label('clock.style'), 'istyle', opt(E.INDEX_STYLES), 'laser');
        Cx(CW.label('clock.spans'), 'span', opt(E.INDEX_SPANS), 'all');
        selFields.push(Co(CW.label('clock.colour'), sel.color, set('color'), CW('clock.wheel-accent'), null, { addr: 'comp:' + sel.id + '/color' }));
        R(CW.label('clock.thickness'), 'thick', 0.5, 6, 0.1, (v) => CW('clock.v-px', { v: v }), 2);
        const st = sel.istyle || 'laser';
        R(CW.label('clock.glow'), 'glow', 0, 1, 0.05, (v) => (v ? Math.round(v * 100) + '%' : 'none'), st === 'line' || st === 'frame' ? 0 : 1);
        if (st === 'lens' || st === 'frame') R(CW.label('clock.width'), 'iw', 2, 40, 0.5, (v) => CW('clock.v-px-across', { v: v * 2 }), li ? Math.round(Math.max(10, (li.r1 - li.r0) * 0.07) * 2) / 2 : 10);
        R(CW.label('clock.overrun'), 'over', 0, 30, 0.5, (v) => CW('clock.v-px-past-the-rings', { v: v }), 4);
        selFields.push(Nt('', CW('clock.stands-where-partname-reads-value', { partname: partName(hw) || CW('clock.its-wheel'), value: hw.read != null ? +hw.read : 90 })));
      } else if (cut) {
        const wheels = D.comps.filter((c) => c.type === 'wheel'), mates = D.comps.filter((c) => c.type === 'cutout' && c.id !== sel.id);
        Sx(CW.label('clock.wheel'), 'host', wheels.map((c) => ({ v: c.id, label: partName(c) })));
        const hw = D.comps.find((c) => c.id === sel.host) || {};
        /* P5d.3h: a moon wheel's cutout is locked to its disc -- the wheel's size, its moons and its
         * Opening faces place and turn it -- so it offers only how wide it opens and its frame */
        if (hw.shows === 'moon') {
          Sx(CW.label('clock.frame'), 'style', opt(E.COMP_STYLES.cutout));
          selFields.push(Nt('', CW('clock.locked-to-its-moon-disc-its-opening')));
        } else {
        if (hw.form !== 'barrel') R(CW.label('clock.along-the-figures-at'), 'at', 0, 359, 1, (v) => v + '\u00b0', hw.read != null ? +hw.read : 90);
        R(CW.label('clock.move-across'), 'dx', -120, 120, 0.5, (v) => CW('clock.v-px', { v: v }), 0);
        R(CW.label('clock.move-down'), 'dy', -120, 120, 0.5, (v) => CW('clock.v-px', { v: v }), 0);
        if (hw.form !== 'barrel') Cx(CW.label('clock.lies'), 'lie', opt(E.CUT_LIES), 'auto');
        R(CW.label('clock.turn'), 'rot', -180, 180, 1, (v) => ((v ? CW('clock.v-more', { v: v }) : CW('clock.none-more'))), 0);
        // P5d.3e: a cutout the wheel does not back all the way round opens onto the movement
        const lw = ((fc && fc.lay && fc.lay.wheels) || []).find((q) => String(q.id) === String(sel.host));
        const lh = lw ? lw.holes[lw.cut.findIndex((q) => String(q.id) === String(sel.id))] : null;
        // always a row, so a warning arriving mid-drag never moves the slider out from under the pointer
        if (lh) selFields.push(Nt('', (lh.uncovered ? (lw.form === 'ring' ? CW('clock.this-cutout-runs-past-its-ring-s') : CW('clock.this-cutout-runs-past-its-disc-the')) : CW('clock.backed-by-its-wheel-all-the-way'))));
        const aligned = (sel.at == null || +sel.at === (hw.read != null ? +hw.read : 90)) && !(+sel.dx) && !(+sel.dy) && !(+sel.rot) && (!sel.lie || sel.lie === 'auto');
        selFields.push(Ch(CW.label('clock.align'), aligned ? 'on' : '', [{ v: 'on', label: (aligned ? CW('clock.on-the-figures') : CW('clock.align-to-the-figures')) }], () => this.setComp(sel.id, { at: hw.read != null ? +hw.read : 90, dx: 0, dy: 0, rot: 0, lie: 'auto' })));
        // the moon shape is a moon wheel's, given automatically; a window, round, arc or slot here
        Cx(CW.label('clock.shape'), 'shape', [{ v: 'window', label: CW('clock.window') }, { v: 'round', label: CW('clock.round') }, { v: 'arc', label: CW('clock.arc') }, { v: 'slot', label: CW('clock.slot') }], 'window');
        if (sel.shape === 'arc') R(CW.label('clock.arc'), 'span', 6, 180, 1, (v) => v + '\u00b0', 36);
        else R(CW.label('clock.width'), 'w', 0, 120, 0.5, (v) => (v ? v + 'px' : 'auto'), 0);   // an arc's width is its sweep
        R(CW.label('clock.height'), 'h', 0, 80, 0.5, (v) => (v ? v + 'px' : 'auto'), 0);
        Sx(CW.label('clock.frame'), 'style', opt(E.COMP_STYLES.cutout));
        if (!sel.shape || sel.shape === 'window' || sel.shape === 'round') Cx(CW.label('clock.magnifier'), 'lens', opt(E.LENSES), 'none');
        selFields.push(Sl(CW.label('clock.join-with'), sel.join || '', [{ v: '', label: CW('clock.nothing-its-own-frame') }].concat(mates.map((c) => ({ v: c.id, label: CW('clock.partname-on-nameof', { partname: partName(c), nameof: nameOf(c.host) }) }))), (v) => this.setComp(sel.id, { join: v || undefined })));
        if (sel.join) Cx(CW.label('clock.centre-bar'), 'bar', [{ v: true, label: CW('clock.bar-between') }, { v: false, label: CW('clock.no-bar') }], true);
        }
      }
      if (sel.type !== 'subdial' && !follow && !cut) Sx(CW.label('clock.host'), 'host', [{ v: 'dial', label: CW('clock.main-dial') }, ...(sel.type === 'flare' ? [{ v: 'plate', label: CW('clock.movement-plate-seen-through-openings') }] : []), ...subs.map((q) => ({ v: q.id, label: partName(q) }))]);
      if (follow && tr.by && tr.by !== sel.id) selFields.push(K.Rd(CW.label('clock.angle'), CW('clock.riding-on-the-balance-the-train-is', { nameof: nameOf(tr.by) })));
      else if (!cut) R((follow ? CW.label('clock.angle-train') : CW.label('clock.angle')), 'angle', 0, 359, 1, (v) => v + '°');
      if (!follow && !cut) R(CW.label('clock.distance'), 'dist', 0, 220, 0.5, (v) => v + 'px');
      if (sel.type === 'opening') Sx(CW.label('clock.shape'), 'shape', opt(E.SHAPES));
      if (sel.type === 'flare') {
        selFields.push(Sl(CW.label('clock.kind'), String(sel.icon ?? ''), opt(E.FLARE_ICONS), (v) => this.setComp(sel.id, v === 'datetext' && sel.icon !== 'datetext' ? { icon: v, size: Math.min(+sel.size || 16, 8) } : { icon: v })));
        if (sel.icon === 'datetext') {
          const fmt = sel.fmt == null ? 'ddd DD MMM' : String(sel.fmt);
          selFields.push(Tx(CW.label('clock.format'), fmt, set('fmt')));
          // Z1-F1: a time the format names can be a fixed set of digit images rather than one glyph
          // label the orb writes (bench prototype 1). Offered only to a straight line whose format
          // holds a time token: round the dial the words are drawn one glyph at a time, and the
          // `undefined` form writes the flag off, so a design that never asked for it keeps its bytes.
          if (/%-?[HIMS]/.test(fmt) && !sel.arc)
            selFields.push(Ch(CW.label('clock.time-as-digits'), sel.timeDigits === true ? 'digits' : 'words',
              [{ v: 'words', label: CW('clock.as-words') }, { v: 'digits', label: CW('clock.as-digits') }],
              (v) => this.setComp(sel.id, { timeDigits: v === 'digits' ? true : undefined })));
          Cx(CW.label('clock.case'), 'fcase', [{ v: 'upper', label: CW('clock.upper') }, { v: 'asis', label: CW('clock.as-written') }, { v: 'lower', label: 'lower' }], 'upper');
          // clock-text: along a line or round the dial, and how the orb gets the words
          selFields.push(Ch(CW.label('clock.line'), sel.arc ? 'arc' : 'straight', [{ v: 'straight', label: CW('clock.straight') }, { v: 'arc', label: CW('clock.round-the-dial') }], (v) => this.setComp(sel.id, { arc: v === 'arc' ? true : undefined })));
          // a glow baked into the words' images (clock-text ruling 5): colour, softness, strength
          {
            const gw = sel.glow || null, putG = (patch) => this.setComp(sel.id, { glow: patch === null ? undefined : Object.assign({ color: (gw && gw.color) || '#fff6c8', blur: (gw && gw.blur) || 3 }, gw || {}, patch) });
            selFields.push(Co(CW.label('clock.glow'), gw ? gw.color : 'none', (v) => putG(/^#[0-9a-f]{6}$/i.test(v) ? { color: v } : null), CW('clock.none'), null, { none: true, noAuto: true, addr: 'comp:' + sel.id + '/glow' }));
            if (gw) selFields.push(Rg(CW.label('clock.glow-softness'), +gw.blur || 3, 0.5, 8, 0.5, (v) => putG({ blur: +v }), CW('clock.value-px', { value: +gw.blur || 3 })),
              Rg(CW.label('clock.glow-strength'), gw.opacity == null ? 0.8 : +gw.opacity, 0.05, 1, 0.05, (v) => putG({ opacity: +v }), Math.round((gw.opacity == null ? 0.8 : +gw.opacity) * 100) + '%'),
              Nt('', CW('clock.baked-into-the-words-images-the-orb')));
          }
          {
            const P = E.dt.plan(Object.assign({}, sel));
            const n = P.mode === 'fixed' ? P.parts.filter((p) => p.cell).reduce((a, p) => a + p.cell.texts.length, 0) : 0;
            // the same count for a baked time as for the day's numbers, and the same sentence with
            // its own cadence: a baked time changes with its seconds or its minutes, not its day
            const cadence = P.secs ? 'clock.baked-as-n-small-images-one-per-3' : P.time ? 'clock.baked-as-n-small-images-one-per-2' : 'clock.baked-as-n-small-images-one-per';
            selFields.push(Nt('', (P.mode === 'fixed' ? CW(cadence, { n: n }) : (P.secs ? CW('clock.written-by-the-orb-from-its-own') : (P.time ? CW('clock.written-by-the-orb-from-its-own-2') : CW('clock.written-by-the-orb-from-its-own-3'))))));
          }
          selFields.push(K.Rd(CW.label('clock.preview'), E.fmtDate(sel.fmt == null ? 'ddd DD MMM' : sel.fmt, this.now(), sel.fcase) || '—'), Nt(CW.label('clock.tokens'), CW('clock.yyyy-yy-mmmm-mmm-mm-m-dd-d-do-dddd')),
            Nt(CW.label('clock.time-tokens'), CW('clock.time-tokens-help')));
        }
        if (sel.icon === 'text' || sel.icon === 'arctext' || sel.icon === 'datetext') {
          if (sel.icon !== 'datetext') selFields.push(Tx(CW.label('clock.text'), sel.text, set('text')));
          selFields.push(Sl(CW.label('clock.typeface'), sel.font || 'dial', [{ v: 'dial', k: 'default', label: CW('clock.default') }, ...opt(E.TYPEFACES)], (v) => this.setComp(sel.id, { font: v === 'dial' ? undefined : v })),
            this.ownFontRow(Fi, (k) => this.setComp(sel.id, { font: k })));
          Cx(CW.label('clock.weight'), 'weight', [{ v: 'bold', label: CW('clock.bold') }, { v: 'regular', label: CW('clock.regular') }, { v: 'italic', label: CW('clock.italic') }], 'bold');
          R(CW.label('clock.letter-spacing'), 'spacing', 0, 1, 0.02, (v) => v.toFixed(2), 0);
        }
        if (sel.icon === 'image') {
          selFields.push(Fi(CW.label('clock.image'), (e) => {
            const file = e.target.files && e.target.files[0]; if (!file) return;
            this.pickArt(file, CW('clock.partname-art', { partname: partName(sel) }), (id) => this.setComp(sel.id, { img: id }));
          }, sel.img && E.assetReady(sel.img) ? 'loaded' : sel.img ? 'missing' : '', 'image/png,image/svg+xml',
            (pk) => this.pickLibraryArt(pk, CW('clock.partname-art', { partname: partName(sel) }), (id) => this.setComp(sel.id, { img: id }))));
          const fa = sel.img && E.assetGet(sel.img);
          // the old wording promised the upload was gone at reload; it persists now, so
          // the line states what actually governs: the asset store, and the bundle
          selFields.push(Nt('', (fa ? CW('clock.name-kind-w-h-source-dataurls-kb', { name: fa.name, kind: fa.kind, w: fa.w, h: fa.h, dataurls: Math.round(fa.dataUrl.length / 1024) }) : (sel.img ? CW('clock.that-reference-has-no-bytes-in-this') : CW('clock.png-or-svg-colour-auto-keeps-the')))));
          if (fa) selFields.push(mk({ label: ' ', isRow: true, isChips: true, opts: [{ v: 'x', label: CW('clock.remove-image'), bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--fg)', pick: () => this.setComp(sel.id, { img: undefined }) }] }));
        }
      }
      if (!cut && sel.type !== 'wheel' && (sel.type !== 'opening' && !(sel.type === 'flare' && sel.icon === 'arctext') || (sel.shape && sel.shape !== 'circle'))) R(CW.label('clock.rotation'), 'rot', -180, 180, 1, (v) => v + '°');
      const sr = E.SIZE_RANGE[sel.type];
      if (!cut && sel.type !== 'wheel') R((sel.type === 'window' ? CW.label('clock.text-size') : (sel.type === 'flare' ? (sel.bg && sel.bg !== 'none' ? CW.label('clock.overall-size') : CW.label('clock.size')) : CW.label('clock.radius'))), 'size', sr[0], sr[1], sr[2], (v) => (sel.type === 'window' ? v.toFixed(2) + '×' : v + 'px'));
      if (sel.type === 'window') { R(CW.label('clock.width'), 'ww', 0.5, 3, 0.05, (v) => v.toFixed(2) + '×', 1); R(CW.label('clock.height'), 'wh', 0.5, 3, 0.05, (v) => v.toFixed(2) + '×', 1);
        if (sel.wshape === 'circle') selFields.push(Nt('', CW('clock.at-equal-width-and-height-the-round'))); }
      // a rendered moon offers the moons that are drawn per phase; the turning disc is the moon wheel's
      if (!cut && sel.type !== 'wheel') Sx(CW.label('clock.style'), 'style', sel.type === 'moon' ? opt(E.COMP_STYLES.moon).filter((o) => ['sphere', 'graphic', 'neon'].includes(o.v)) : opt(E.COMP_STYLES[sel.type]));
      /* D43 P5d.3: a wheel -- what it shows (or one digit of it), how it turns, how it looks */
      if (sel.type === 'wheel') {
        const sh = sel.shows || 'date', moon = sh === 'moon', numeric = ['date', 'month', 'hour', 'hours24', 'minute', 'second', 'year'].includes(sh);
        const fw = ((fc && fc.lay && fc.lay.wheels) || []).find((q) => String(q.id) === String(sel.id));
        const mmOf = (px) => CW('clock.value-mm', { value: E.pxMm(px).toFixed(1) });
        /* P2 (D43 §5.3, ruling 3): a turning wheel ships as a row, undithered unless it asks; auto
         * asks for a gradient face (gradient or sunray finish, the moon). A snapping wheel ships
         * still plates, dithered like the dial, so it has nothing to choose. */
        const ditherRow = () => {
          const G = window.GorbBake; if (!G || !G.wheelTurns3) return;
          if (!G.wheelTurns3(sel)) { selFields.push(Nt(CW.label('clock.dither'), CW('clock.snaps-between-figures-so-it-ships'))); return; }
          const auto = G.wheelDither3(Object.assign({}, sel, { dither: 'auto' }));
          Cx(CW.label('clock.dither'), 'dither', [{ v: 'auto', label: (auto ? CW('clock.auto-on') : CW('clock.auto-off')) }, { v: 'on', label: CW('clock.on') }, { v: 'off', label: CW('clock.off') }], 'auto');
          selFields.push(Nt('', CW('clock.it-turns-as-a-row-dithered-its')));
        };
        Sx(CW.label('clock.shows'), 'shows', opt(E.WHEEL_SHOWS));
        // a year reads by digit (its four rings); the other numbers whole, or their tens or units
        if (numeric) Cx(CW.label('clock.digit'), 'digit', (sh === 'year' ? [] : [{ v: 'whole', label: CW('clock.whole') }]).concat(sh === 'year' ? [{ v: 'thousands', label: CW('clock.thousands') }, { v: 'hundreds', label: CW('clock.hundreds') }] : [])
          .concat([{ v: 'tens', label: CW('clock.tens') }, { v: 'units', label: CW('clock.units') }]), sh === 'year' ? 'units' : 'whole');
        if (sel.digit === 'tens') Cx(CW.label('clock.zero'), 'blank0', [{ v: false, label: CW('clock.print-0') }, { v: true, label: CW('clock.leave-blank') }], false);
        if (!moon) {
          selFields.push(Object.assign(Nt('', ''), { key: 'clock.form', label: CW('clock.form'), isHead: true, isNote: false, isRow: false }));
          Cx(CW.label('clock.form'), 'form', opt(E.WHEEL_FORMS), 'disc');
          const form = sel.form || 'disc', r = fw ? fw.r : +sel.size || 40;
          R((form === 'barrel' ? CW.label('clock.drum-radius') : CW.label('clock.outer-diameter')), 'size', 10, 230, 0.5, (v) => ((form === 'barrel' ? CW('clock.v-px-mmof', { v: v, mmof: mmOf(v) }) : CW('clock.value-px-mmof', { value: 2 * v, mmof: mmOf(2 * v) }))), 40);
          if (form === 'ring') R(CW.label('clock.inner-diameter'), 'inner', 4, Math.max(8, r - 4), 0.5, (v) => CW('clock.value-px-mmof', { value: 2 * v, mmof: mmOf(2 * v) }), fw ? fw.ri : r * 0.62);
          if (form === 'barrel') R(CW.label('clock.drum-length'), 'len', 8, 200, 0.5, (v) => CW('clock.v-px-mmof', { v: v, mmof: mmOf(v) }), fw ? fw.len : 40);
          else {
            R(CW.label('clock.figures-at-radius'), 'trad', fw ? Math.ceil(fw.ri + 1) : 2, Math.max(4, Math.floor(r - 1)), 0.5, (v) => CW('clock.v-px', { v: v }), fw ? Math.round(fw.lr * 2) / 2 : r * 0.7);
            R(CW.label('clock.reads-at'), 'read', 0, 359, 1, (v) => CW('clock.v-where-the-value-stands-and-the', { v: v }), 90);
          }
          R(CW.label('clock.edge-curvature'), 'edge', 0, 1, 0.05, (v) => ((v ? CW('clock.v', { v: Math.round(v * 100) }) : CW('clock.flat-cut'))), 0.15);
          selFields.push(Object.assign(Nt('', ''), { key: 'clock.figures', label: CW('clock.figures'), isHead: true, isNote: false, isRow: false }));
          R(CW.label('clock.figure-size'), 'fpx', E.LEGIBLE_PX, 72, 0.5, (v) => CW('clock.v-px-value-mm-tall', { v: v, value: E.pxMm(v * E.LEGIBLE.capEm).toFixed(2) }), fw ? fw.fs : E.LEGIBLE_PX);
          selFields.push(Sl(CW.label('clock.typeface'), sel.wfont || 'dial', [{ v: 'dial', k: 'default', label: CW('clock.default') }, ...opt(E.TYPEFACES)], set('wfont')),
            this.ownFontRow(Fi, (k) => this.setComp(sel.id, { wfont: k })));
          Cx(CW.label('clock.style'), 'fstyle', opt(E.WHEEL_STYLES), 'bold');
          if (form !== 'barrel') {
            /* P5d.3g: one angle to the ring, any value, snapping (within 4 deg) to level where the wheel
             * reads, tops out, the two tangents and tops in; the chips jump straight to each. Its cutouts
             * lie with the figures unless told otherwise. */
            const rd = sel.read != null ? +sel.read : 90, lvl = E.normDeg(-rd), level = sel.face !== 'ring' && sel.face !== 'out' && sel.face !== 'in';
            const cur = level ? lvl : E.normDeg(sel.face === 'in' ? 180 : sel.face === 'out' ? 0 : +sel.fang || 0);
            const snaps = [[CW('clock.level'), lvl, true]].concat(E.FACE_SNAPS.map(([l, v]) => [l, v, false]));
            const put = (v, isLevel) => this.setComp(sel.id, isLevel ? { face: 'up', fang: undefined, trot: undefined } : { face: 'ring', fang: E.normDeg(v), trot: undefined });
            const named = (v) => { const hit = snaps.find(([, sv]) => Math.abs(E.normDeg(v - sv)) < 0.5); return hit ? hit[0] : ''; };
            selFields.push(Rg(CW.label('clock.figures-face'), cur, -180, 180, 1, (raw) => {
              const v = +raw, near = snaps.find(([, sv]) => Math.abs(E.normDeg(v - sv)) <= 4);
              if (near) put(near[1], near[2]); else put(v, false);
            }, ((level ? CW('clock.level-where-it-reads') : CW('clock.named-to-the-ring', { named: named(cur) || cur + '\u00b0' })))));
            selFields.push(Ch(CW.label('clock.snap-to'), level ? CW('clock.level') : named(cur), snaps.map(([l]) => ({ v: l, label: l })), (l) => { const sn = snaps.find(([x]) => x === l); put(sn[1], sn[2]); }));
          } else R(CW.label('clock.drum-turn'), 'trot', -180, 180, 1, (v) => v + '\u00b0', 0);
          selFields.push(Co(CW.label('clock.disc-colour'), sel.wbg, set('wbg'), CW('clock.auto'), null, { addr: 'comp:' + sel.id + '/wbg' }), Co(CW.label('clock.figures'), sel.wink, set('wink'), CW('clock.auto'), null, { addr: 'comp:' + sel.id + '/wink' }));
          selFields.push(Object.assign(Nt('', ''), { key: 'clock.look', label: CW('clock.look'), isHead: true, isNote: false, isRow: false }));
          Cx(CW.label('clock.seen'), 'exposed', [{ v: false, label: CW('clock.through-its-cutouts') }, { v: true, label: CW('clock.whole-over-its-face') }], false);
          // P5d.3n: the index it is read at is a part of its own, on the glass
          if (form !== 'barrel') {
            const ixs = D.comps.filter((c) => c.type === 'index' && c.host === sel.id);
            const across = ((fc && fc.lay && fc.lay.indexes) || []).filter((q) => q.wheel !== sel.id && fw && q.x === fw.x && q.y === fw.y && Math.abs(q.a - fw.read) < 0.01);
            selFields.push(Ch(CW.label('clock.index'), '', (ixs.length ? ixs.map((c) => ({ v: c.id, label: CW('clock.select-partname', { partname: partName(c) }) })) : []).concat(ixs.length ? [] : [{ v: '+', label: CW('clock.add-an-index-on-the-glass') }]),
              (v) => (v === '+' ? this.addComp('index') : this.setState({ sel: v, selKind: 'comp' }))));
            if (!ixs.length && across.length) selFields.push(Nt('', CW('clock.already-crossed-by-partname-the', { partname: partName(across[0]) })));
          }
          Cx(CW.label('clock.finish'), 'wfinish', opt(E.WHEEL_FINISHES), 'flat');
          ditherRow();
          R(CW.label('clock.label-every'), 'every', 1, 12, 1, (v) => ((+v > 1 ? CW('clock.every-v-figures', { v: v }) : CW('clock.every-figure'))), 1);
          selFields.push(Co(CW.label('clock.accent'), sel.accent, set('accent'), CW('clock.figures'), null, { addr: 'comp:' + sel.id + '/accent' }));
          /* P5d.3n: the markers. Ticks at the figures and/or between them, from an edge (or both) or
           * centred on the figures, their length fitted to the room left by the figures unless set;
           * rim lines on either edge, in from it by a margin. */
          if (form !== 'barrel') {
            selFields.push(Object.assign(Nt('', ''), { key: 'clock.markers', label: CW('clock.markers'), isHead: true, isNote: false, isRow: false }));
            Cx(CW.label('clock.ticks'), 'ticks', opt(E.WHEEL_TICKS), 'none');
            if (sel.ticks && sel.ticks !== 'none') {
              Cx(CW.label('clock.ticks-stand'), 'tpos', opt(E.TICK_POS).filter((o) => form === 'ring' || o.v === 'outer' || o.v === 'centre'), 'outer');
              R(CW.label('clock.tick-length'), 'tlen', 0, 40, 0.5, (v) => ((+v ? CW('clock.v-px', { v: v }) : CW('clock.fits-to-the-figures'))), 0);
              R(CW.label('clock.tick-thickness'), 'tw', 0.3, 6, 0.1, (v) => CW('clock.v-px-between-ticks-half', { v: v }), 1.6);
              if (sel.tpos !== 'centre') R(CW.label('clock.tick-margin'), 'tm', 0, 20, 0.5, (v) => CW('clock.v-px-in-from-the-edge', { v: v }), 1.5);
              const tk = fw && E.wheelTicks ? E.wheelTicks(fw) : null;
              if (tk) selFields.push(Nt('', (sel.tpos === 'centre' ? CW('clock.centred-on-the-figures-radius-at-the') : (tk.room < 3 ? CW('clock.no-room-between-the-edge-and-the', { value: Math.max(0, tk.room).toFixed(1) }) : (+sel.tlen > tk.room ? CW('clock.ticks-tlen-px-long-run-into-the', { tlen: sel.tlen, value: tk.room.toFixed(1) }) : (+sel.tlen ? CW('clock.room-for-ticks', { value: tk.room.toFixed(1) }) : CW('clock.room-for-ticks-auto', { value: tk.room.toFixed(1) })))))));
            }
            Cx(CW.label('clock.rim'), 'rim', opt(E.WHEEL_RIMS), 'none');
            if (sel.rim && sel.rim !== 'none') {
              if (form === 'ring') Cx(CW.label('clock.rim-on'), 'rpos', opt(E.RIM_POS), 'both');
              R(CW.label('clock.rim-thickness'), 'rw', 0.3, 6, 0.1, (v) => CW('clock.v-px', { v: v }), 1.2);
              R(CW.label('clock.rim-margin'), 'rm', 0, 20, 0.5, (v) => CW('clock.v-px-in-from-the-edge', { v: v }), 0.2);
              if (sel.rim === 'double') R(CW.label('clock.line-spacing'), 'rgap', 1, 12, 0.5, (v) => CW('clock.v-px', { v: v }), 3);
            }
          }
          // the figures must not run into each other round the ring
          if (fw && form !== 'barrel') {
            const pitch = (2 * Math.PI * fw.lr) / fw.spec.n, wide = fw.fs * (0.62 * fw.longest + 0.1);
            selFields.push(Nt('', (pitch >= wide ? CW('clock.figures-clear-each-other-value-px', { value: pitch.toFixed(1) }) : CW('clock.the-figures-overlap-n-of-them-round', { n: fw.spec.n, lr: Math.round(fw.lr), value: pitch.toFixed(1), wide: Math.round(wide) }))));
          }
        } else {
          ditherRow();
          // the moon disc: its size, its moons' size and how far out they ride, its sky
          R(CW.label('clock.outer-diameter'), 'size', 10, 230, 0.5, (v) => CW('clock.value-px-mmof', { value: 2 * v, mmof: mmOf(2 * v) }), 32);
          R(CW.label('clock.moon-size'), 'msize', 0.12, 0.48, 0.01, (v) => CW('clock.v-of-the-disc', { v: Math.round(v * 200) }), 0.33);
          R(CW.label('clock.moons-at'), 'mpos', 0.2, 0.8, 0.01, (v) => CW('clock.v-out', { v: Math.round(v * 100) }), 0.5);
          R(CW.label('clock.opening-faces'), 'read', 0, 359, 1, (v) => CW('clock.v-its-cutout-turns-with-it', { v: v }), 0);
          selFields.push(Sl(CW.label('clock.sky'), sel.mstyle || 'classic', [{ v: 'classic', label: CW('clock.navy-gold') }, { v: 'silver', label: CW('clock.silver-night') }, { v: 'black', label: CW('clock.black-sky') }], set('mstyle')));
        }
        selFields.push(Object.assign(Nt('', ''), { key: 'clock.motion', label: CW('clock.motion'), isHead: true, isNote: false, isRow: false }));
        Cx(CW.label('clock.direction'), 'dir', [{ v: 'cw', label: CW('clock.clockwise') }, { v: 'ccw', label: CW('clock.anticlockwise') }], 'cw');
        Cx(CW.label('clock.motion'), 'cadence', [{ v: 'jump', label: CW('clock.jumps') }, { v: 'smooth', label: CW('clock.smooth') }], 'jump');
        if (sel.cadence !== 'smooth' && sh !== 'second') R(CW.label('clock.ease'), 'ease', 0, 1000, 10, (v) => ((v ? CW('clock.v-ms', { v: v }) : CW('clock.snaps'))), 0);
        if (sel.host && sel.host !== 'dial') Cx(CW.label('clock.overhang'), 'overhang', [{ v: 'hidden', label: CW('clock.hidden-inside-its-face') }, { v: 'shown', label: CW('clock.shown-lies-on-the-dial') }], 'hidden');
        const nc = D.comps.filter((c) => c.type === 'cutout' && c.host === sel.id).length;
        // three sentences, each whole: who reads the wheel, how it ships, and the moon's cutout
        const turns = !!(window.GorbBake && window.GorbBake.wheelTurns3 && window.GorbBake.wheelTurns3(sel));
        selFields.push(Nt('', [nc ? CW('clock.wheel-read-by', { n: nc }) : CW('clock.wheel-read-by-none'),
          sel.form === 'barrel' && turns ? CW('clock.wheel-ships-as-a-drum') : turns ? CW('clock.wheel-turns-as-a-row') : CW('clock.wheel-snaps'),
          moon ? CW('clock.wheel-give-it-a-moon-cutout') : ''].filter(Boolean).join(' ')));
      }
      // The raised ring only exists when the style draws it: the choice appears with the
      // style that uses it, and Gilt is the movement's own metal -- nothing was decided
      // until a different one is picked, so the design of an untouched dial is unchanged.
      if ((sel.type === 'window' && (!sel.style || sel.style === 'frame')) || (sel.type === 'opening' && (sel.style === 'frame' || sel.style === 'lip')))
        Cx(CW.label('clock.frame-colour'), 'frameColor', opt(E.FRAME_COLORS), 'gilt');
      if (sel.type === 'moon' && (sel.style === 'graphic' || sel.style === 'neon')) {
        const neon = sel.style === 'neon';
        selFields.push(Co((neon ? CW.label('clock.glow-colour') : CW.label('clock.moon-colour')), sel.moonColor, set('moonColor'), (neon ? CW('clock.magenta') : CW('clock.dial-ink')), null, { addr: 'comp:' + sel.id + '/moonColor' }));
        selFields.push(Co((neon ? CW.label('clock.fade-colour') : CW.label('clock.ring-colour')), sel.moonColor2, set('moonColor2'), (neon ? CW('clock.cyan') : CW('clock.same')), null, { addr: 'comp:' + sel.id + '/moonColor2' }));
        selFields.push(Co(CW.label('clock.background'), sel.moonBg, set('moonBg'), (neon ? CW('clock.night') : CW('clock.dial')), null, { addr: 'comp:' + sel.id + '/moonBg' }));
      }
      if (sel.type === 'flare') {
        selFields.push(Co((sel.icon === 'arctext' ? CW.label('clock.colour') : CW.label('clock.foreground')), sel.color, set('color'), (sel.style === 'applied' ? CW('clock.metal') : CW('clock.dial-ink')), null, { none: true, addr: 'comp:' + sel.id + '/color' }));
        // words on a band (owner, 2026-11-21): straight words and icons keep their plate; curved
        // words take a band bent along their arc. Corners in px, and a straight line's alignment
        const arc = sel.icon === 'arctext', words = sel.icon === 'text' || sel.icon === 'datetext';
        selFields.push(Co((arc ? CW.label('clock.band') : CW.label('clock.background')), sel.bg || 'none', (v) => this.setComp(sel.id, { bg: v }), CW('clock.none'), null, { none: true, noAuto: true, addr: 'comp:' + sel.id + '/bg' }));
        if (!sel.bg || sel.bg === 'none') selFields.push(Nt('', (arc ? CW('clock.pick-a-colour-to-lay-a-band-behind') : CW('clock.pick-a-background-colour-to-add-a'))));
        else {
          if (!arc && sel.color !== 'none') R(CW.label('clock.icon-size'), 'fgScale', 0.2, 2, 0.02, (v) => Math.round(v * 100) + '%', 1);
          if (!arc) Cx(CW.label('clock.plate'), 'bgShape', [{ v: 'rect', label: CW('clock.square') }, { v: 'rounded', label: CW('clock.rounded') }, { v: 'pill', label: CW('clock.pill') }, { v: 'circle', label: CW('clock.circle') }], 'rect');
          R((arc ? CW.label('clock.band-margin') : CW.label('clock.plate-width')), 'bgW', 0.6, 8, 0.05, (v) => v.toFixed(2) + '×', 1.6);
          R((arc ? CW.label('clock.band-height') : CW.label('clock.plate-height')), 'bgH', 0.4, 4, 0.05, (v) => v.toFixed(2) + '×', 1);
          if (sel.bgShape !== 'circle' || arc) R(CW.label('clock.corners'), 'bgR', 0, 40, 0.5, (v) => (v ? v + 'px' : 'square'), 0);
          if (!arc) { R(CW.label('clock.plate-offset-2'), 'bgX', -6, 6, 0.05, (v) => v.toFixed(2), 0); R(CW.label('clock.plate-offset'), 'bgY', -4, 4, 0.05, (v) => v.toFixed(2), 0); }
        }
        if (words) Cx(CW.label('clock.align'), 'align', [{ v: 'start', label: CW('clock.start') }, { v: 'centre', label: CW('clock.centre') }, { v: 'end', label: CW('clock.end') }], 'centre');
        R(CW.label('clock.height'), 'height', -2, 3, 0.05, (v) => ((v < 0 ? CW('clock.sunk-value', { value: (-v).toFixed(2) }) : (v === 0 ? CW('clock.flush') : CW('clock.raised-value', { value: v.toFixed(2) })))), 0);
        R(CW.label('clock.opacity'), 'opacity', 0.1, 1, 0.05, (v) => Math.round(v * 100) + '%', 1);
      }
      if (sel.type === 'subdial') {
        /* owner, 2026-11-06: a sub-dial is a face -- a plate, its texture, its colour, and a slot if
         * it is a slider -- and prints no scale: the hand aligned to it prints its own (its Scale) */
        const form = sel.form === 'slider' ? 'slider' : 'round', subG = fc && fc.lay && fc.lay.subs.find((q) => q.id === sel.id);
        selFields.push(Ch(CW.label('clock.form'), form, [{ v: 'round', label: CW('clock.round') }, { v: 'slider', label: CW('clock.slider-a-slot') }], (v) => this.setComp(sel.id, { form: v === 'round' ? null : v })));
        if (form === 'slider') {
          const ang = sel.slideAngle == null ? 0 : +sel.slideAngle;
          selFields.push(Ch(CW.label('clock.direction'), [0, 180, 90, 270].includes(ang) ? String(ang) : '', [{ v: '0', label: CW('clock.left-right') }, { v: '180', label: CW('clock.right-left') }, { v: '90', label: CW('clock.top-bottom') }, { v: '270', label: CW('clock.bottom-top') }], (v) => this.setComp(sel.id, { slideAngle: +v })));
          R(CW.label('clock.track-angle'), 'slideAngle', 0, 359, 1, (v) => v + '\u00b0', 0);
          R(CW.label('clock.track-length'), 'slideLen', 40, 400, 1, (v) => v + 'px', subG && subG.slide ? subG.slide.len : Math.round((+sel.size || 52) * 2));
          Cx(CW.label('clock.slot-frame'), 'slotStyle', [{ v: 'bevel', label: CW('clock.bevelled') }, { v: 'frame', label: CW('clock.framed') }, { v: 'lip', label: CW('clock.lit-lip') }, { v: 'plain', label: CW('clock.plain-cut') }], 'bevel');
          R(CW.label('clock.slot-width'), 'slotW', 5, 30, 0.5, (v) => (+v).toFixed(1) + 'px', subG && subG.slide ? +subG.slide.sw.toFixed(1) : 8);
          Cx(CW.label('clock.slot-shows'), 'slotFloor', [{ v: 'dial', label: CW('clock.the-dial-below') }, { v: 'movement', label: CW('clock.the-movement') }], 'dial');
        }
        selFields.push(Ch(CW.label('clock.rim'), sel.rim ? 'on' : 'off', [{ v: 'off', label: CW('clock.none') }, { v: 'on', label: CW('clock.hairline') }], (v) => this.setComp(sel.id, { rim: v === 'on' ? 1 : null })));
        // D34: a pointer-capable subdial defaults to the pointer — a bare hand needs
        // no per-tick bank. Plates stays selectable, and a HOSTED subdial defaults to
        // plates: the punch belongs to the host tile and a pointer row carries none.
        // The chip shows the baker's own predicate, so the default is never display-only.
        if (form === 'round') R(CW.label('clock.open-centre'), 'open', 0, 0.8, 0.05, (v) => (v ? Math.round(v * 100) + '%' : 'closed'));
        R(CW.label('clock.height'), 'height', -1.5, 2, 0.05, (v) => ((v < 0 ? CW('clock.sunk-value', { value: (-v).toFixed(2) }) : (v === 0 ? CW('clock.flush') : CW('clock.raised-value', { value: v.toFixed(2) })))), 1);
        /* E2 (owner, 2026-11-26): a raised (or sunk) face's drop is its OWN -- an absolute distance no
         * other slider scales, its softness and opacity; its direction is the watch's one light.
         * Exactly one shadow: the face's own canvas casts it, and nothing else draws one for it. */
        const ht = sel.height == null ? 1 : +sel.height;
        if (ht) {
          const own = sel.dropDist != null || sel.dropBlur != null || sel.dropOp != null, k = (subG ? subG.r : +sel.size || 50) / 78.5;
          const dd = own ? (sel.dropDist == null ? 1 : +sel.dropDist) : 1 + (ht > 0 ? Math.max(-1, Math.min(3, +sel.drop || 0)) : 0);
          const db = own && sel.dropBlur != null ? +sel.dropBlur : 1, dop = own && sel.dropOp != null ? +sel.dropOp : 1, on = dop > 0.01;
          // the first edit writes all three, so the face holds its whole drop from then on
          const putD = (f) => (v) => this.setComp(sel.id, Object.assign({ dropDist: dd, dropBlur: db, dropOp: dop }, { [f]: +v }));
          selFields.push(Ch(CW.label('clock.drop-shadow'), on ? 'on' : 'off', [{ v: 'off', label: CW('clock.off') }, { v: 'on', label: CW('clock.on') }], (v) => putD('dropOp')(v === 'on' ? (this._dropOp && this._dropOp[sel.id] > 0.01 ? this._dropOp[sel.id] : 1) : ((this._dropOp = this._dropOp || {})[sel.id] = dop, 0))));
          if (on) selFields.push(Rg(CW.label('clock.drop-distance'), dd, 0, 6, 0.05, putD('dropDist'), CW('clock.drop-px', { px: Math.round(Math.hypot(8, 13) * k * Math.abs(ht) * dd) })),
            Rg(CW.label('clock.drop-softness'), db, 0, 3, 0.05, putD('dropBlur'), db.toFixed(2) + '\u00d7'),
            Rg(CW.label('clock.drop-opacity'), dop, 0, 2, 0.05, putD('dropOp'), Math.round(dop * 100) + '%'));
          selFields.push(Nt('', CW('clock.drop-note')));
        }
        if (sel.style === 'carbon') R(CW.label('clock.weave-angle'), 'weaveAngle', 0, 90, 1, (v) => v + '°', +D.weaveAngle || 0);
        if (sel.style === 'carbon' || sel.style === 'forged') R((sel.style === 'carbon' ? CW.label('clock.weave-size') : CW.label('clock.flake-size')), 'weaveScale', 0.4, 3, 0.05, (v) => v.toFixed(2) + '×', D.weaveScale == null ? 1 : +D.weaveScale);
        if (sel.style && sel.style !== 'enamel') R(CW.label('clock.texture'), 'tex', 0, 2.5, 0.05, (v) => v.toFixed(2) + '×', D.texture == null ? 1 : +D.texture);
        const cv = sel.color || 'match', setC = set('color');
        selFields.push(Sw(CW.label('clock.colour'), cv, E.COLOR_GROUPS.classic, setC, [{ k: 'match', label: CW('clock.match-dial'), text: '=', bg: 'var(--raise)', bd: cv === 'match' ? 'var(--fg)' : 'var(--line-2)', pick: () => setC('match') }]));
        selFields.push(Sw(CW.label('clock.vivid'), cv, E.COLOR_GROUPS.vivid, setC));
        selFields.push(Co(CW.label('clock.custom'), E.isHex(cv) ? cv : null, (v) => setC(v === 'auto' ? 'match' : v), CW('clock.preset'), null, { addr: 'comp:' + sel.id + '/color' }));
      }
      if (sel.type === 'window') {
        // D43 P5d.3d: a rendered display of text -- the date, day and month read on wheels now
        {
          const wfmt = sel.fmt == null ? 'ddd DD MMM' : String(sel.fmt);
          selFields.push(Tx(CW.label('clock.format'), wfmt, set('fmt')));
          // D3 (v1.9.5): a window that names the time is written live, and its time can be digit images
          // (the words' Z1-F1 choice); `undefined` writes the flag off, so a date-only window keeps its bytes
          if (/%-?[HIMS]/.test(wfmt))
            selFields.push(Ch(CW.label('clock.time-as-digits'), sel.timeDigits === true ? 'digits' : 'words',
              [{ v: 'words', label: CW('clock.as-words') }, { v: 'digits', label: CW('clock.as-digits') }],
              (v) => this.setComp(sel.id, { timeDigits: v === 'digits' ? true : undefined })));
          Cx(CW.label('clock.case'), 'fcase', [{ v: 'upper', label: CW('clock.upper') }, { v: 'asis', label: CW('clock.as-written') }, { v: 'lower', label: 'lower' }], 'upper');
          // clock-text: along a line or round the dial, and how the orb gets the words
          selFields.push(Ch(CW.label('clock.line'), sel.arc ? 'arc' : 'straight', [{ v: 'straight', label: CW('clock.straight') }, { v: 'arc', label: CW('clock.round-the-dial') }], (v) => this.setComp(sel.id, { arc: v === 'arc' ? true : undefined })));
          // a glow baked into the words' images (clock-text ruling 5): colour, softness, strength
          {
            const gw = sel.glow || null, putG = (patch) => this.setComp(sel.id, { glow: patch === null ? undefined : Object.assign({ color: (gw && gw.color) || '#fff6c8', blur: (gw && gw.blur) || 3 }, gw || {}, patch) });
            selFields.push(Co(CW.label('clock.glow'), gw ? gw.color : 'none', (v) => putG(/^#[0-9a-f]{6}$/i.test(v) ? { color: v } : null), CW('clock.none'), null, { none: true, noAuto: true, addr: 'comp:' + sel.id + '/glow' }));
            if (gw) selFields.push(Rg(CW.label('clock.glow-softness'), +gw.blur || 3, 0.5, 8, 0.5, (v) => putG({ blur: +v }), CW('clock.value-px', { value: +gw.blur || 3 })),
              Rg(CW.label('clock.glow-strength'), gw.opacity == null ? 0.8 : +gw.opacity, 0.05, 1, 0.05, (v) => putG({ opacity: +v }), Math.round((gw.opacity == null ? 0.8 : +gw.opacity) * 100) + '%'),
              Nt('', CW('clock.baked-into-the-words-images-the-orb')));
          }
          {
            const P = E.dt.plan({ fmt: wfmt, fcase: sel.fcase, timeDigits: sel.timeDigits === true });
            const n = P.mode === 'fixed' ? P.parts.filter((p) => p.cell).reduce((a, p) => a + p.cell.texts.length, 0) : 0;
            // a window that names the time: its digits or its line as the words rows the orb drives, at their
            // cadence; a date-only window is plate paint, as it always was
            const cadence = P.secs ? 'clock.baked-as-n-small-images-one-per-3' : P.time ? 'clock.baked-as-n-small-images-one-per-2' : 'clock.baked-as-n-small-images-one-per';
            selFields.push(Nt('', (P.time ? (P.mode === 'fixed' ? CW(cadence, { n: n }) + ' ' + CW('clock.window-time-rows', { rows: P.parts.filter((p) => p.cell).length }) : (P.secs ? CW('clock.written-by-the-orb-from-its-own') : CW('clock.written-by-the-orb-from-its-own-2')) + ' ' + CW('clock.window-time-rows', { rows: 1 }))
              : (P.mode === 'fixed' ? CW('clock.baked-as-n-small-images-one-per', { n: n }) : CW('clock.written-by-the-orb-from-its-own-3')))));
          }
          selFields.push(K.Rd(CW.label('clock.preview'), E.fmtDate(wfmt, this.now(), sel.fcase) || '—'));
          selFields.push(Nt(CW.label('clock.tokens'), CW('clock.yyyy-yy-mmmm-mmm-mm-m-dd-d-do-dddd')), Nt(CW.label('clock.time-tokens'), CW('clock.time-tokens-help')));
        }
        /* The aperture is the author's, not a consequence of the data: a cyclops over a
         * domed crystal and a single numeral punched through an enamel dial are both
         * round windows. Round takes the LONGER side as its diameter, so flipping a
         * square window to round keeps the glyph it already framed instead of cropping
         * it to the short axis. */
        Sx(CW.label('clock.aperture'), 'wshape', [{ v: 'rect', label: CW('clock.square-aperture') }, { v: 'circle', label: CW('clock.round-aperture') }]);
        Sx(CW.label('clock.disc'), 'disc', [{ v: 'auto', k: 'match', label: CW('clock.match-dial') }, { v: 'light', label: CW('clock.light') }, { v: 'dark', label: CW('clock.dark') }]);
        selFields.push(Co(CW.label('clock.background'), sel.discColor, set('discColor'), CW('clock.disc'), null, { addr: 'comp:' + sel.id + '/discColor' }), Co(CW.label('clock.text-colour'), sel.textColor, set('textColor'), CW('clock.auto'), null, { addr: 'comp:' + sel.id + '/textColor' }));
        selFields.push(Sl(CW.label('clock.typeface'), sel.wfont || 'dial', [{ v: 'dial', k: 'default', label: CW('clock.default') }, ...opt(E.TYPEFACES)], set('wfont')),
          this.ownFontRow(Fi, (k) => this.setComp(sel.id, { wfont: k })));
      }
      if (sel.type === 'opening') {
        Sx(CW.label('clock.through-it'), 'show', [{ v: 'free', label: CW('clock.whatever-is-there') }, { v: 'balance', label: CW('clock.follow-the-balance-escapement') }, ...feats.filter((f) => f.id !== 'balance').map((f) => ({ v: f.id, label: CW('clock.aim-train-at-name', { name: f.name.toLowerCase() }) }))]);
        const g = fc && fc.lay.G[sel.id];
        if (sel.show !== 'free' && sel.show !== 'balance' && g && Math.hypot(g.x - 233, g.y - 233) < 4) Sx(CW.label('clock.place-it'), 'hour', Array.from({ length: 12 }, (_, k) => ({ v: String(k + 1), label: CW('clock.at-k-o-clock', { k: k + 1 }) })), true);
        if (sel.show !== 'free' && sel.show !== 'balance' && tr.by && tr.by !== sel.id) selFields.push(Nt(CW.label('clock.note'), CW('clock.only-the-first-aimed-opening-nameof', { nameof: nameOf(tr.by) })));
      }
    }

    const fields = [];
    const cf = (k) => (v) => this.setCfg(k, v);
    if (ready && s.tab === 'comps') fields.push(...selFields);
    /* The two art slots' control sets (bg on the Movement tab, at the plate slot it
     * paints; sf on the Dial tab). Defined once so both tabs build the same rows. */
    const artBlock = (p, title, blurb, price) => {
      const surf = D.surface || 'enamel', ud = (k) => (v) => this.upd((d) => { d[k] = v; });
      const id = D[p + 'Art'] || null, a = id && E.assetGet(id);
      const box = D[p + 'Size'] == null ? 442 : +D[p + 'Size'];
      const rot = Math.round(+D[p + 'Rot'] || 0);
      const bm = D[p + 'FinishBlend'] || 'off';
      const fits = id ? E.assetFits(id, box, box, D[p + 'Fit'] || 'cover', 1) : null;
      const drop = () => { this.upd((d) => { [p + 'Art', p + 'Fit', p + 'Zoom', p + 'X', p + 'Y', p + 'Size', p + 'Opacity', p + 'Rot', p + 'Adj', p + 'FinishBlend', p + 'FinishColor', p + 'FinishKey', p + 'FinishKeyTol', p + 'Key', p + 'KeyTol', p + 'KeyEdge'].forEach((k) => delete d[k]); }); if (this.state.artSlot === p || this.state.pickKey === p) this.setState({ artSlot: null, pickKey: null }); };
      const out = [H(title, 'art-' + p),
        Fi(CW.label('clock.image'), (e) => {
          const file = e.target.files && e.target.files[0]; if (!file) return;
          // an image whose paint sits inside transparent margins (an SVG on a bigger canvas)
          // snaps to the dial as it lands; a full-bleed picture keeps the cover fit
          this.pickArt(file, String(title && title.text != null ? title.text : title).split(' · ')[0].toLowerCase(), (aid) => this.upd((d) => {
            d[p + 'Art'] = aid;
            const r = E.artSnap(aid, d[p + 'Fit'] || 'cover', null, d[p + 'Rot']);
            if (r && r.margin) { d[p + 'Size'] = r.size; d[p + 'X'] = r.x; d[p + 'Y'] = r.y; }
          }));
        }, id ? (E.assetReady(id) ? 'loaded' : 'missing') : CW('clock.none-yet'), 'image/png,image/svg+xml',
          (pk) => this.pickLibraryArt(pk, String(title && title.text != null ? title.text : title).split(' · ')[0].toLowerCase(), (aid) => this.upd((d) => {
            d[p + 'Art'] = aid;
            const r = E.artSnap(aid, d[p + 'Fit'] || 'cover', null, d[p + 'Rot']);
            if (r && r.margin) { d[p + 'Size'] = r.size; d[p + 'X'] = r.x; d[p + 'Y'] = r.y; }
          })))];
      if (!id) { out.push(Nt('', blurb)); return out; }
      out.push(Sl(CW.label('clock.fit'), D[p + 'Fit'] || 'cover', [{ v: 'cover', label: CW('clock.cover-fill-the-dial-crop-the') }, { v: 'contain', label: CW('clock.contain-whole-image-inside-the-dial') }, { v: 'stretch', label: CW('clock.stretch-ignore-the-aspect') }], ud(p + 'Fit')),
        Rg(CW.label('clock.offset-x'), +D[p + 'X'] || 0, -220, 220, 1, ud(p + 'X'), (+D[p + 'X'] || 0) + 'px'),
        Rg(CW.label('clock.offset-y'), +D[p + 'Y'] || 0, -220, 220, 1, ud(p + 'Y'), (+D[p + 'Y'] || 0) + 'px'),
        // one scale: the box the Fit works in. A separate Zoom multiplied into the same box and
        // did nothing Size could not (owner, 2026-11-05); canonDesign folds an old one in here
        Rg(CW.label('clock.size'), box, 60, 1880, 1, ud(p + 'Size'), box + 'px'),
        // Rotation turns the picture about its own centre, the same point the pan
        // offsets carry: aim an artwork that was scanned crooked without touching
        // Size or Offset, and the guide's dashed frame turns with it.
        Rg(CW.label('clock.rotate'), rot, 0, 359, 1, ud(p + 'Rot'), rot + '\u00b0'),
        Rg(CW.label('clock.opacity'), D[p + 'Opacity'] == null ? 1 : +D[p + 'Opacity'], 0, 1, 0.01, ud(p + 'Opacity'), Math.round((D[p + 'Opacity'] == null ? 1 : +D[p + 'Opacity']) * 100) + '%'));
      if (rot) out.push(Nt('', CW('clock.a-rotated-cover-image-can-bring-its')));
      /* The see-through colour: the art's pixels near it go clear, so a markings image on a
       * white sheet lets the dial show through, or a whole dial opens onto the movement. Two
       * absolute distances from the colour, neither moving the other: Clear within is the
       * background, Solid beyond is ink, and between them the engine reads an antialiased
       * mix -- part-clear, with the key colour taken back out of it (E.seeThrough). */
      if (p !== 'bg') {
        const kt = D[p + 'KeyTol'] == null ? E.SEE_TOL_DEF : +D[p + 'KeyTol'], ke = D[p + 'KeyEdge'] == null ? E.SEE_EDGE_DEF : +D[p + 'KeyEdge'];
        const picking = this.state.pickKey === p;
        out.push(Co(CW.label('clock.see-through-colour'), D[p + 'Key'], (v) => this.upd((d) => { d[p + 'Key'] = /^#[0-9a-f]{6}$/i.test(v) ? v : 'none'; }), null, p + 'see', { none: true, noAuto: true, addr: 'dial/' + p + 'Key' }),
          mk({ label: ' ', isRow: true, isChips: true, opts: [{ v: 'pick', label: (picking ? CW('clock.click-the-image-on-the-dial-press-to') : CW('clock.pick-from-the-dial')), bg: 'var(--raise)', bd: picking ? 'var(--accent)' : 'var(--line-2)', fg: 'var(--fg)', pick: () => this.setState({ pickKey: picking ? null : p }) }] }),
          Nt('', (isHexColor(D[p + 'Key']) ? (p === 'wd' ? CW('clock.within-kt-of-d-is-clear-from-ke-out', { kt: kt, d: D[p + 'Key'], ke: ke }) : (p === 'mk' ? CW('clock.within-kt-of-d-is-clear-from-ke-out-2', { kt: kt, d: D[p + 'Key'], ke: ke }) : CW('clock.within-kt-of-d-is-clear-from-ke-out-3', { kt: kt, d: D[p + 'Key'], ke: ke }))) : CW('clock.optional-pick-the-colour-of-the'))));
        if (isHexColor(D[p + 'Key'])) out.push(Rg(CW.label('clock.clear-within', { tag: 'Clear within' }), kt, 0, 255, 1, ud(p + 'KeyTol'), kt + ' / 255'), Rg(CW.label('clock.solid-beyond', { tag: 'Solid beyond' }), ke, 0, 255, 1, ud(p + 'KeyEdge'), (ke <= kt ? CW('clock.ke-255-hard-edge', { ke: ke }) : CW('clock.ke-255', { ke: ke }))));
      }
      /* The surface finish the dial would wear with no art (Surface, under Colour) is
       * drawn UNDER the picture, so an opaque image buries it. This lays the texture
       * back over the art in one composite pass, tinted to the author's target colour:
       * multiply presses it in, screen brushes it on, overlay runs both. enamel has no
       * texture at all, so the control appears for the six finishes that have one --
       * the four engine-turned ones and both carbons, whose weave/flake relief and
       * sheen are replayed as the mask instead of their own greyscale. */
      if ((p === 'sf' || p === 'bg') && ['guilloche', 'azure', 'metal', 'matte', 'carbon', 'forged'].indexOf(surf) >= 0) {
        out.push(Ch(CW.label('clock.finish-blend'), bm, [{ v: 'off', label: CW('clock.off-art-lies-flat') }, { v: 'multiply', label: CW('clock.multiply-texture-pressed-in') }, { v: 'screen', label: CW('clock.screen-texture-brushed-on') }, { v: 'overlay', label: CW('clock.overlay-both') }], ud(p + 'FinishBlend')));
        // the number the engine itself falls back to, read off the engine, so the
        // slider label and the render cannot drift apart
        const tv = D[p + 'FinishKeyTol'] == null ? E.KEY_TOL_DEF : +D[p + 'FinishKeyTol'];
        if (bm !== 'off') out.push(Co(CW.label('clock.blend-colour'), D[p + 'FinishColor'], (v) => this.upd((d) => { d[p + 'FinishColor'] = v; }), (bm === 'screen' ? CW('clock.warm-white') : CW('clock.umber')), p, { addr: 'dial/' + p + 'FinishColor' }),
          Nt('', CW('clock.the-dial-s-surfaces-texture-lands-on', { surfaces: optName(E.SURFACES, surf) || surf, bm: bm })),
          /* A colour key narrows that pass to the part of the picture already wearing the
           * colour you point at: key a two-tone art to its red and only the red takes the
           * weave, while the other tone keeps the flat print. It is a gate ON TOP of the
           * blend -- leaving it on None keeps the whole-image blend exactly as it was.
           * Tolerance is the per-channel window the key matches inside; 0 asks for the
           * colour itself and nothing else, 128 lets most of the picture in. */
          Co(CW.label('clock.key-colour'), D[p + 'FinishKey'], (v) => this.upd((d) => { d[p + 'FinishKey'] = /^#[0-9a-f]{6}$/i.test(v) ? v : 'none'; }), null, p, { none: true, noAuto: true, addr: 'dial/' + p + 'FinishKey' }),
          Nt('', (isHexColor(D[p + 'FinishKey']) ? CW('clock.only-the-pixels-already-within-tv-of', { tv: tv, d: D[p + 'FinishKey'], surfaces: optName(E.SURFACES, surf) || surf }) : CW('clock.optional-pick-a-colour-off-the-art'))));
        if (isHexColor(D[p + 'FinishKey'])) out.push(Rg(CW.label('clock.key-tolerance', { tag: 'Key tolerance' }), tv, 0, 128, 1, ud(p + 'FinishKeyTol'), tv + ' / 128'));
      }
      /* clock-yes 21 (Y3): the picture adjustments -- darken, blur, colourise and a
       * two-colour wash, run on the picture before it is baked into the plate, at this
       * section's foot (Fine-tune depth; the plumbing that folds tiers is P2-1, unlanded).
       * The engine reads every default itself (adjOf, canonDesign): a slot nobody adjusted
       * carries no Adj field at all. */
      {
        const ad = D[p + 'Adj'] || {}, tn0 = ad.tint && isHexColor(ad.tint.color) ? ad.tint : null;
        const gr0 = ad.grad && isHexColor(ad.grad.from) && isHexColor(ad.grad.to) ? ad.grad : null;
        const putA = (patch) => this.upd((d) => {
          const q = Object.assign({}, d[p + 'Adj'] || {}, patch);
          Object.keys(q).forEach((k) => { if (q[k] == null || q[k] === 0) delete q[k]; });
          if (q.tint && !q.tint.color) delete q.tint;
          if (q.grad && !isHexColor(q.grad.from)) delete q.grad;
          if (q.darken || q.blur || q.tint || q.grad) d[p + 'Adj'] = q; else delete d[p + 'Adj'];
        });
        const hexv = (v) => (/^#[0-9a-f]{6}$/i.test(v) ? v : null);
        out.push(Rg(CW.label('clock.darken'), +ad.darken || 0, 0, 1, 0.05, (v) => putA({ darken: +v }), Math.round((+ad.darken || 0) * 100) + '%'),
          Rg(CW.label('clock.blur'), +ad.blur || 0, 0, 8, 0.5, (v) => putA({ blur: +v }), CW('clock.value-px', { value: +ad.blur || 0 })),
          Co(CW.label('clock.colourise'), tn0 ? tn0.color : 'none', (v) => putA({ tint: hexv(v) ? { color: hexv(v) } : null }), CW('clock.none'), 'adj-tint', { none: true, noAuto: true, addr: 'dial/' + p + 'AdjTint' }));
        if (tn0) out.push(Rg(CW.label('clock.colourise-strength'), tn0.amount == null ? 1 : +tn0.amount, 0, 1, 0.05, (v) => putA({ tint: Object.assign({}, tn0, { amount: +v }) }), Math.round((tn0.amount == null ? 1 : +tn0.amount) * 100) + '%'));
        out.push(Co(CW.label('clock.gradient-from'), ad.grad && ad.grad.from ? ad.grad.from : 'none', (v) => putA({ grad: hexv(v) ? Object.assign({}, ad.grad, { from: hexv(v) }) : null }), CW('clock.none'), 'adj-from', { none: true, noAuto: true, addr: 'dial/' + p + 'AdjFrom' }));
        if (ad.grad && ad.grad.from) out.push(Co(CW.label('clock.gradient-to'), isHexColor(ad.grad.to) ? ad.grad.to : 'none', (v) => putA({ grad: hexv(v) ? Object.assign({}, ad.grad, { to: hexv(v) }) : null }), CW('clock.none'), 'adj-to', { none: true, noAuto: true, addr: 'dial/' + p + 'AdjTo' }));
        if (gr0) out.push(Rg(CW.label('clock.angle'), Math.round(+gr0.angle || 0), 0, 359, 1, (v) => putA({ grad: Object.assign({}, gr0, { angle: Math.round(+v) }) }), Math.round(+gr0.angle || 0) + '\u00b0'),
          Rg(CW.label('clock.gradient-strength'), gr0.amount == null ? 1 : +gr0.amount, 0, 1, 0.05, (v) => putA({ grad: Object.assign({}, gr0, { amount: +v }) }), Math.round((gr0.amount == null ? 1 : +gr0.amount) * 100) + '%'));
        out.push(Nt('', CW('clock.adjustments-run-on-the-picture-before')));
      }
      const line = !E.assetReady(id) ? CW('clock.no-bytes-for-id-in-this-browser-open', { id: id })
        : fits && fits.ok ? price : fits.why;
      out.push(Nt('', a ? CW('clock.name-kind-w-h-source-into-a-box-box', { name: a.name, kind: a.kind, w: a.w, h: a.h, box: box, dataurls: Math.round(a.dataUrl.length / 1024), line: line }) : line),
        mk({ label: ' ', isRow: true, isChips: true, opts: [{ v: 'snap', label: CW('clock.snap-to-dial'), bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--fg)', pick: () => this.snapArt(p) }, { v: 'drag', label: ((this.state.artSlot === p ? CW('clock.dragging-the-dial-pans-this-image') : CW('clock.drag-the-dial-to-pan-this-image'))), bg: 'var(--raise)', bd: this.state.artSlot === p ? 'var(--accent)' : 'var(--line-2)', fg: 'var(--fg)', pick: () => this.setState(this.state.artSlot === p ? { artSlot: null } : { artSlot: p, guide: 'on' }) }, { v: 'x', label: CW('clock.remove-this-image'), bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--fg)', pick: drop }] }));
      return out;
    };
    if (ready && s.tab === 'dial' && D.noDial) {
      fields.push(H(CW.label('clock.dial')), K.Rd(CW.label('clock.dial'), 'removed', CW('clock.the-movement-shows-whole-what-stands')),
        Ch('', 'off', [{ v: 'off', label: CW('clock.no-dial') }, { v: 'on', label: CW('clock.put-the-dial-back') }], (v) => { if (v === 'on') this.setDial(true); }));
    } else if (ready && s.tab === 'dial') {
      const ud = (k) => (v) => this.upd((d) => { d[k] = v; });
      const col = D.color || 'cream', surf = D.surface || 'enamel';
      // the whole-dial slot draws the face itself, so say so above the controls it overrides
      if (D.wdArt && E.assetReady(D.wdArt)) fields.push(Nt('', CW('clock.a-whole-dial-image-is-on-whole-dial')));
      fields.push(H(CW.label('clock.face')),
        // D43 P5d.2: the dial's own direction -- its chapter and ring print mirrored, its hands following
        Ch(CW.label('clock.direction'), D.dir === 'ccw' ? 'ccw' : 'cw', [{ v: 'cw', label: CW('clock.clockwise') }, { v: 'ccw', label: CW('clock.anticlockwise') }], (v) => this.upd((d) => { if (v === 'ccw') d.dir = 'ccw'; else delete d.dir; })),
        Nt('', CW('clock.the-way-a-hand-runs-unless-it-is-set')));
      // owner, 2026-11-06: the dial prints no scale; each hand prints its own (its pane, Scale)
      const printers = D.comps.filter((c) => c.type === 'hand' && c.scale && c.scale.style);
      fields.push(K.Rd(CW.label('clock.scales'), (printers.length ? CW('clock.printers-printed-by-hands', { printers: printers.length }) : CW('clock.none-2')),
        CW('clock.a-scale-is-drawn-by-the-hand-that')));
      const ow = D.openwork || 'none', ov = (k, d) => (D[k] == null ? d : +D[k]);
      fields.push(H(CW.label('clock.openwork')), Sl(CW.label('clock.skeleton'), ow, opt(E.OPENWORK), ud('openwork')));
      if (ow !== 'none') fields.push(
        Rg(CW.label('clock.bar-width'), ov('owBar', 20), 8, 40, 1, ud('owBar'), ov('owBar', 20) + 'px'),
        Rg(CW.label('clock.chapter-ring'), ov('owRing', 168), 120, 205, 1, ud('owRing'), CW('clock.from-ov-px', { ov: ov('owRing', 168) })),
        ...(ow !== 'ring' ? [Rg(CW.label('clock.hub'), ov('owHub', 36), 18, 80, 1, ud('owHub'), ov('owHub', 36) + 'px')] : []),
        Rg(CW.label('clock.rim-around-openings'), ov('owRim', 10), 3, 24, 1, ud('owRim'), ov('owRim', 10) + 'px'),
        Rg(CW.label('clock.depth'), ov('owDepth', 1), 0, 2.5, 0.05, ud('owDepth'), ov('owDepth', 1).toFixed(2) + '×'),
        ...(ow !== 'ring' ? [Ch(CW.label('clock.inlay'), +D.owInlay ? 'on' : 'off', [{ v: 'off', label: CW('clock.plain-bars') }, { v: 'on', label: CW('clock.sparkle-inlay') }], (v) => this.upd((d) => { d.owInlay = v === 'on' ? 1 : 0; }))] : []),
        Nt('', CW('clock.openings-and-subdials-get-a-rim-of')));
      fields.push(H(CW.label('clock.colour')), Sw(CW.label('clock.classic'), col, E.COLOR_GROUPS.classic, ud('color')), Sw(CW.label('clock.vivid'), col, E.COLOR_GROUPS.vivid, ud('color')),
        Co(CW.label('clock.custom'), E.isHex(col) ? col : null, (v) => ud('color')(v === 'auto' ? 'cream' : v), CW('clock.preset'), 'dial', { addr: 'dial/color' }),
        H(CW.label('clock.surface')), Sl(CW.label('clock.finish'), surf, opt(E.SURFACES), ud('surface')));
      if (surf === 'carbon') fields.push(Rg(CW.label('clock.weave-angle'), +D.weaveAngle || 0, 0, 90, 1, ud('weaveAngle'), (+D.weaveAngle || 0) + '°'));
      if (surf === 'carbon' || surf === 'forged') { const wsv = D.weaveScale == null ? 1 : +D.weaveScale; fields.push(Rg((surf === 'carbon' ? CW.label('clock.weave-size') : CW.label('clock.flake-size')), wsv, 0.4, 3, 0.05, ud('weaveScale'), wsv.toFixed(2) + '×')); }
      if (surf !== 'enamel') fields.push(Rg(CW.label('clock.texture'), D.texture == null ? 1 : +D.texture, 0, 2.5, 0.05, ud('texture'), (D.texture == null ? 1 : +D.texture).toFixed(2) + '×'));
      // the colour the OS draws its own overlays in over this watch (§64.9): its accent by default
      { const oq = Object.assign({}, D); delete oq.overlay; const oacc = E.overlayOf(oq);
        fields.push(H(CW.label('clock.the-os-s-overlay')),
          Co(CW.label('clock.colour'), E.overlayOf(D), ud('overlay'), null, 'dial', { noAuto: true, preset: oacc, addr: 'dial/overlay' }),
          Nt('', CW('clock.the-colour-the-orb-s-own-overlays')));
      }
      /* Two backdrop slots, one control set each.
       *   bg -- painted at the plate slot, under the geartrain, so it reads through an
       *        openwork dial and every aperture.
       *   sf -- painted on the dial face itself, over the surface material and UNDER the
       *        chapter print, so numerals, applied markers and the perimeter ring still
       *        land on top of it and openwork/apertures still cut it out.
       * Neither costs anything per tick. Each is baked into a canvas the device already
       * blends anyway -- the plate into the static base frames at 76 ns/px, the dial as
       * the one static1 layer compose() draws every frame -- so the art changes pixels
       * in an existing layer instead of adding a live plane (217,156 blends at the
       * measured 447 ns would be 97 ms of a 125 ms tick). */
      /* Three dial slots, bottom to top, each with its own image (owner, 2026-11-05):
       *   sf -- Painted surface: the dial's material, over the surface and under everything,
       *         with the surface finish blendable back over it (a shiny disc from a picture).
       *   mk -- Markings: a print over the painted surface and under the dial's own print,
       *         usually on a sheet whose colour goes see-through.
       *   wd -- Whole dial: the finished face. The dial draws nothing of its own under it.
       * All three bake into the one dial sprite the device already blends every tick. */
      const free = CW('clock.baked-into-the-dial-sprite-that');
      fields.push.apply(fields, artBlock('sf', CW.label('clock.painted-surface-the-dial-s-material'),
        CW('clock.no-painted-surface-the-procedural'),
        free));
      fields.push.apply(fields, artBlock('mk', CW.label('clock.markings-printed-over-the-surface'),
        CW('clock.no-markings-image-a-png-or-svg-of'),
        free));
      fields.push.apply(fields, artBlock('wd', CW.label('clock.whole-dial-the-finished-face'),
        CW.hint('clock.no-whole-dial-image-a-finished-dial'),
        free));
      const W = { aging: D.aging == null ? 1 : +D.aging, stains: D.stains == null ? 1 : +D.stains, dust: D.dust == null ? 1 : +D.dust };
      const wp = { New: [0, 0, 0], Light: [0.3, 0.15, 0.4], Vintage: [1, 1, 1], Relic: [1.5, 1.5, 1.5] };
      const cur = Object.keys(wp).find((k) => wp[k][0] === W.aging && wp[k][1] === W.stains && wp[k][2] === W.dust) || '';
      fields.push(H(CW.label('clock.wear-dial-and-subdials')),
        Ch(CW.label('clock.quick-set'), cur, Object.keys(wp).map((k) => ({ v: k, label: k })), (k) => this.upd((d) => { [d.aging, d.stains, d.dust] = wp[k]; })),
        Rg(CW.label('clock.ageing'), W.aging, 0, 1.5, 0.05, ud('aging'), Math.round(W.aging * 100) + '%'),
        Rg(CW.label('clock.stains'), W.stains, 0, 1.5, 0.05, ud('stains'), Math.round(W.stains * 100) + '%'),
        Rg(CW.label('clock.dust-scratches'), W.dust, 0, 1.5, 0.05, ud('dust'), Math.round(W.dust * 100) + '%'));
    }
    if (ready && s.tab === 'timing') {
      const HB = this.budget();
      /* The readout appends the pace the device itself will hold when it differs from the tier:
       * a sealed carrier has no bank to push, so its ticks pay a live re-composite the row ladder
       * cannot price, and the cast-shadow twin doubles that bill -- see _devPace. */
      /* The cadence this bake will CARRY, in the same words the boot line prints.
       * A tick choice is the rung picked; a sweep is the rate the preview is
       * sampling at (devFps — the tier where nothing else binds it, the device
       * pace where _devPace sees a sweep the panel cannot hold). A still dial now
       * ships this figure instead of bakeClock3's 1 Hz floor, which is the fix for
       * the Station report: the Motion row read 'Sweep', the glass beat once a
       * second, and the only way to find out was the log. */
      const beat = (c0.tick === 'sweep' ? CW('clock.value-bps-sweep', { value: Math.min(255, Math.max(1, (HB.dev.planned ? HB.dev.pace : Math.min(HB.fps, HB.dev.pace)) | 0)) }) : (HB.dev.pace && HB.dev.need && HB.dev.pace < HB.dev.need ? CW('clock.value-ticks-s-the-device-holds-pace', { value: Math.max(1, +c0.tick | 0), pace: HB.dev.pace }) : CW('clock.value-ticks-s', { value: Math.max(1, +c0.tick | 0) })));
      if (s.tab === 'timing') fields.push(H(CW.label('clock.on-the-orb')), K.Rd(CW.label('clock.frame-rate'), (HB.pricing ? CW('clock.pricing-the-plans') : (HB.dev.planned ? (HB.dev.prepaint ? CW('clock.ratetxt-pre-painted-ships-beat', { ratetxt: rateTxt, beat: beat }) : CW('clock.ratetxt-ships-beat', { ratetxt: rateTxt, beat: beat })) : (DEV < F ? CW('clock.f-fps-the-orb-holds-dev-ships-beat', { f: F, dev: DEV, beat: beat }) : CW('clock.f-fps-ships-beat', { f: F, beat: beat })))),
          HB.dev.why || CW('clock.available-frame-rates-depend-on-how')),
        ...(this._est3 ? [K.Rd(CW.label('clock.last-send'), CW('clock.about-estfps-fps-on-the-orb', { estfps: this._est3.est_fps }), CW('clock.what-the-last-bake-s-own-bytes-price'))] : []),
        /* §49.15: the plans the last bake's bytes can hold (gears on hands, none beaten on both),
         * and the Favour that picks one. A ticking hand moves on its beats whatever the grid,
         * so there the fastest gears are the one plan and nothing is offered. */
        ...(() => {
          const P = HB.plans, G4 = window.GorbBake, nm = (x) => (x.gears ? (x.prepaint ? CW('clock.gears-fps-gears-fps-fps-hands-pre', { gears: x.gears, fps: x.fps }) : CW('clock.gears-fps-gears-fps-fps-hands', { gears: x.gears, fps: x.fps })) : (x.prepaint ? CW('clock.fps-fps-hands-pre-painted', { fps: x.fps }) : CW('clock.fps-fps-hands', { fps: x.fps })));
          if (c0.tick !== 'sweep' || !G4 || !G4.planKey4) return [];
          if (!P) return [K.Rd(CW.label('clock.plan'), CW('clock.pricing-every-gears-and-sweep-plan'))];
          /* v1.9.5 (owner): the author's choice between the whole watch at one rate and faster hands
           * over slower gears, whenever both fit, each named by its rates. The default favours the
           * hands as before; the favour and the exact plan then choose among the split plans. */
          const isEven = (x) => !!(G4.isEven4 && G4.isEven4(x)), split = P.filter((x) => !isEven(x));
          const even = (this._plan4 && this._plan4.est && this._plan4.est.even) || P.find(isEven) || null;
          const fav = c0.favour === 'even' ? 'even' : (c0.favour || 'sweep'), favSplit = fav === 'even' ? 'sweep' : fav;
          const splitPick = split.length ? G4.bestPlan4(split, favSplit) : null;
          const out = [];
          if (even && splitPick && G4.planKey4(even) !== G4.planKey4(splitPick)) {
            out.push(Ch(CW.label('clock.pace'), fav === 'even' ? 'even' : 'split', [
              { v: 'even', label: CW('clock.pace-one-rate', { fps: even.fps }) },
              { v: 'split', label: CW('clock.pace-split', { fps: splitPick.fps, gears: splitPick.gears }) }],
              (v) => { this.setCfg('plan', ''); this.setCfg('favour', v === 'even' ? 'even' : favSplit); }));
          }
          if (fav !== 'even' && split.length >= 2) {
            const auto = this.planOf4(this._plan4, Object.assign({}, c0, { plan: '' }));
            out.push(Ch(CW.label('clock.favour'), fav, [{ v: 'sweep', label: CW('clock.smooth-sweep') }, { v: 'balanced', label: CW('clock.balanced') }, { v: 'gears', label: CW('clock.smooth-gears') }], cf('favour')),
              Sl(CW.label('clock.plan'), c0.plan && split.some((x) => G4.planKey4(x) === c0.plan) ? c0.plan : '', [{ v: '', label: CW('clock.by-favour-nm', { nm: nm(auto || split[0]) }) }].concat(split.map((x) => ({ v: G4.planKey4(x), label: nm(x) }))), cf('plan')));
          }
          if (out.length) return out.concat([Nt('', CW('clock.every-plan-here-fits-the-orb-smooth'))]);
          return [K.Rd(CW.label('clock.plan'), CW('clock.nm-the-only-plan-this-dial-fits-so', { nm: nm(P[0] || HB.plan) }))];
        })(),
        /* E1 (owner, 2026-11-26): the seconds hands' motion (the dial's beat included) moved onto
         * each hand's own pane; Timing keeps what is the watch's: the rate, the plan, the balance. */
        Nt('', CW('clock.timing-motion-on-hands')),
        H(CW.label('clock.balance')), Ch(CW.label('clock.balance-beats'), String(HB.fps < 12 && +c0.balance > 2 ? 2 : c0.balance), [{ v: '1', label: '1 / s' }, { v: '2', label: '2 / s' }].concat(HB.fps >= 12 ? [{ v: '4', label: '4 / s' }] : []), cf('balance')));
    }
    if (ready && s.tab === 'move') {
      const fins = [{ v: 'train', label: CW('clock.movement-default-finish', { finish: T.finish || 'brass' }) }, { v: 'brass', label: CW('clock.brass') }, { v: 'copper', label: CW('clock.copper') }, { v: 'gunmetal', label: CW('clock.gunmetal') }, { v: 'rhodium', label: CW('clock.rhodium') }, { v: 'random', label: CW('clock.random-per-wheel') }];
      const spk = [{ v: 'train', label: CW('clock.movement-default-spokes', { spokes: T.spokes || 'arched' }) }, { v: 'arched', label: CW('clock.arched') }, { v: 'straight', label: CW('clock.straight') }, { v: 'tapered', label: CW('clock.tapered') }, { v: 'closed', label: CW('clock.closed-web') }, { v: 'holes', label: CW('clock.lightening-holes') }, { v: 'thin', label: CW('clock.fine-spokes') }, { v: 'random', label: CW('clock.random-per-wheel') }];
      fields.push(H(CW.label('clock.wheels'), 'move-geartrain'),
        Sl(CW.label('clock.metal'), c0.finish, fins, cf('finish')),
        ...(T.gears.rear && T.gears.rear.length ? [Sl(CW.label('clock.rear-wheels'), c0.rearFinish || 'train', [{ v: 'train', label: (T.rear === 'match' ? CW('clock.movement-default-match-wheels') : CW('clock.movement-default-antique-brass')) }, { v: 'brass', label: CW('clock.antique-brass') }, { v: 'match', label: CW('clock.match-wheels-darkened') }, { v: 'gunmetal', label: CW('clock.gunmetal') }, { v: 'rhodium', label: CW('clock.rhodium') }, { v: 'copper', label: CW('clock.copper') }], cf('rearFinish'))] : []),
        Sl(CW.label('clock.spokes'), c0.spokes, spk, cf('spokes')),
        Ch(CW.label('clock.etching'), c0.etching, [{ v: 'none', label: CW('clock.none') }, { v: 'rings', label: CW('clock.rings') }, { v: 'perlage', label: CW('clock.perlage') }, { v: 'random', label: CW('clock.random') }], cf('etching')),
        Ch(CW.label('clock.pinions'), c0.pinion, [{ v: 'on', label: CW('clock.on') }, { v: 'off', label: CW('clock.off') }, { v: 'random', label: CW('clock.random') }], cf('pinion')),
        Ch(CW.label('clock.wheel-centres'), c0.center, [{ v: 'jewel', label: CW('clock.jewels') }, { v: 'screw', label: CW('clock.screws') }, { v: 'random', label: CW('clock.random') }], cf('center')));
      const rr = this.RND.filter((k) => c0[k] === 'random');
      if (rr.length) fields.push(Ch(CW.label('clock.re-roll'), '', rr.map((k) => ({ v: k, label: '⟳ ' + ({ spokes: CW('clock.spokes'), pinion: CW('clock.pinions'), center: CW('clock.centres'), finish: CW('clock.metal'), etching: CW('clock.etching') })[k] })), (k) => this.roll(k)));
      if (T.orbital) fields.push(H(CW.label('clock.orbital-carriage')),
        Rg(CW.label('clock.escapement'), +c0.orbD, 70, T.orbital.shape === 'kite' ? 150 : 160, 1, cf('orbD'), c0.orbD + 'px'),
        Rg(CW.label('clock.arrow-tip'), Math.max(+c0.orbD + 50, +c0.orbTip), 120, 212, 1, cf('orbTip'), Math.max(+c0.orbD + 50, +c0.orbTip) + 'px'),
        Nt('', CW('clock.distances-from-the-centre-pull-them')));
      if (T.cage) fields.push(H(CW.label('clock.tourbillon')), Rg(CW.label('clock.cage-distance'), +c0.cageD, 50, 150, 1, cf('cageD'), c0.cageD + 'px'), Nt('', CW('clock.distance-from-the-centre-escapement')));
      fields.push(H(CW.label('clock.placement')));
      if (tr.by) fields.push(K.Rd(CW.label('clock.train-angle'), CW('clock.deg-set-by-nameof-move-that-opening', { deg: tr.deg, nameof: nameOf(tr.by) })));
      else fields.push(Rg(CW.label('clock.train-angle'), +c0.trainAngle || 0, 0, 359, 1, cf('trainAngle'), (+c0.trainAngle || 0) + '°'));
      // the loop's rate and the balance's beat are the dial's timing: Dial \u203a Timing (owner, 2026-11-05)
    }
    if (ready && s.tab === 'insides') {
      fields.push(H(CW.label('clock.backdrop'), 'move-backdrop'), Sl(CW.label('clock.plate'), c0.plate, [{ v: 'train', label: CW('clock.movement-default-plates', { plates: E.PLATES[T.plate] }) }, ...opt(E.PLATES).filter((o) => o.v !== 'train')], cf('plate')),
        ...(() => { const pl = c0.plate === 'train' ? T.plate : c0.plate; return pl === 'stripes' ? [Rg(CW.label('clock.stripe-angle'), +c0.plateAngle, 0, 179, 1, cf('plateAngle'), c0.plateAngle + '°'), Rg(CW.label('clock.stripe-width'), +c0.plateScale, 0.4, 3, 0.05, cf('plateScale'), (+c0.plateScale).toFixed(2) + '×')]
          : pl === 'carbon' ? [Rg(CW.label('clock.weave-angle'), +c0.plateAngle % 90, 0, 90, 1, cf('plateAngle'), (+c0.plateAngle % 90) + '°'), Rg(CW.label('clock.weave-size'), +c0.plateScale, 0.4, 3, 0.05, cf('plateScale'), (+c0.plateScale).toFixed(2) + '×')]
          : pl === 'forged' ? [Rg(CW.label('clock.flake-size'), +c0.plateScale, 0.4, 3, 0.05, cf('plateScale'), (+c0.plateScale).toFixed(2) + '×')] : []; })());
      fields.push.apply(fields, artBlock('bg', CW.label('clock.background-art-behind-the-geartrain'),
        CW('clock.no-backdrop-the-procedural-plate-is'),
        CW('clock.baked-into-the-base-frames-with-the')));
    }
    if (ready && s.tab === 'light') {
      fields.push(H(CW.label('clock.inner-glow-sources-under-the-dial')),
        Rg(CW.label('clock.strength'), +c0.glow, 0, 2, 0.05, cf('glow'), (+c0.glow).toFixed(2)),
        Rg(CW.label('clock.temperature'), +c0.temp, 1500, 6500, 100, cf('temp'), CW('clock.temp-k', { temp: c0.temp })),
        Rg(CW.label('clock.hue'), +c0.hue, 0, 359, 1, cf('hue'), c0.hue + '°'),
        Rg(CW.label('clock.colour-tint'), +c0.hueSat, 0, 1, 0.02, cf('hueSat'), +c0.hueSat ? Math.round(c0.hueSat * 100) + '%' : 'off'),
        Rg(CW.label('clock.axis'), +c0.innerAngle, 0, 179, 1, cf('innerAngle'), c0.innerAngle + '°'),
        H(CW.label('clock.camera')),
        Rg(CW.label('clock.white-balance'), +c0.wb, 2500, 10000, 100, cf('wb'), (+c0.wb === 6500 ? CW('clock.neutral') : CW('clock.wb-k', { wb: c0.wb }))),
        Nt('', CW('clock.lower-cooler-picture-higher-warmer')));
    }
    // E5: Outer shine, its own pane and its own Layers row: the room light on the glass and case
    if (ready && s.tab === 'outer') {
      fields.push(H(CW.label('clock.outer-shine-room-light-on-glass-case')),
        Rg(CW.label('clock.strength'), +c0.outerLight, 0, 2, 0.05, cf('outerLight'), (+c0.outerLight).toFixed(2)),
        Rg(CW.label('clock.temperature'), +c0.outerTemp, 1500, 6500, 100, cf('outerTemp'), CW('clock.outertemp-k', { outertemp: c0.outerTemp })),
        Rg(CW.label('clock.hue'), +c0.outerHue, 0, 359, 1, cf('outerHue'), c0.outerHue + '°'),
        Rg(CW.label('clock.colour-tint'), +c0.outerSat, 0, 1, 0.02, cf('outerSat'), +c0.outerSat ? Math.round(c0.outerSat * 100) + '%' : 'off'),
        Rg(CW.label('clock.from'), +c0.outerAngle, 0, 359, 1, cf('outerAngle'), c0.outerAngle + '°'));
    }
    /* E1 (owner, 2026-11-26): the shadows' one direction -- every hand's twin and every sub-dial's
     * drop -- is the watch's light, so it lives here; each hand and face owns its own distance,
     * softness, opacity and colour. */
    if (ready && s.tab === 'light') {
      const fcl = this.face();
      fields.push(H(CW.label('clock.shadow-direction-head')),
        Ch(CW.label('clock.shadow-direction'), +c0.shAngle >= 0 ? 'fixed' : 'auto', [{ v: 'auto', label: CW('clock.follow-outer-light') }, { v: 'fixed', label: CW('clock.set-angle') }], (v) => this.setCfg('shAngle', v === 'auto' ? -1 : fcl ? fcl.shadow.deg : 135)),
        ...(+c0.shAngle >= 0 ? [Rg(CW.label('clock.shadow-angle'), +c0.shAngle, 0, 359, 1, cf('shAngle'), c0.shAngle + '\u00b0')] : [K.Rd(CW.label('clock.shadow-angle'), CW('clock.shadow-angle-auto', { deg: fcl ? fcl.shadow.deg : 0 }))]),
        Nt('', CW('clock.shadow-direction-note')));
    }
    if (ready && s.tab === 'sound' && !(window.GorbBake && window.GorbBake.SOUND_SLOTS && window.SoundEngine)) {
      fields.push(H(CW.label('clock.sound')), Nt('', window.SoundEngine
        ? CW('clock.this-hub-s-theme-baker-predates')
        : CW('clock.the-sound-generator-did-not-load')));
    }
    if (ready && s.tab === 'sound' && window.SoundEngine && window.GorbBake && window.GorbBake.SOUND_SLOTS) {
      const SE = window.SoundEngine, G = window.GorbBake, sd = this.sndDesign(), rr = this.sndRate();
      const nice = (x) => x.replace(/_/g, ' ');
      const catLabel = (id) => SE.CATALOG[id].group + ' · ' + SE.CATALOG[id].label;
      const slotOpts = (slot) => [{ v: '', label: CW('clock.silent') }]
        .concat(SE.fits(slot).map((id) => ({ v: id, label: catLabel(id) })))
        .concat(sd.up[slot] ? [{ v: 'upload', label: CW('clock.yours-name', { name: sd.up[slot].name }) }] : []);
      const setSlot = (slot) => (v) => this.sndUpd((d) => { if (v) d.slots[slot] = v; else delete d.slots[slot]; });
      /* §59: every sound row carries its own file and its own way back. */
      const own = (slot) => {
        const u = sd.up[slot], secs = u && u.pcm ? u.pcm.length / SE.SR : 0;
        const ch = [{ v: 'p', label: '▶ ' + nice(slot) }, { v: 's', label: '■' }].concat(u ? [{ v: 'b', label: CW('clock.back-to-built-in') }] : []);
        return [Ch('', '', ch, (v) => (v === 'p' ? this.sndPlay(slot) : v === 'b' ? this.sndUnupload(slot) : this.sndStop())),
          Fi(CW.label('clock.your-own'), (e) => this.sndUpload(e, slot), (u ? (secs > this.SND_LONG_S ? CW('clock.name-value-s-long', { name: u.name, value: secs.toFixed(1) }) : CW('clock.name-value-s', { name: u.name, value: secs.toFixed(1) })) : ''), 'audio/*',
            { pick: (pk) => this.sndLibrary(pk, slot), play: (pcm) => this.sndPlayPcm(pcm, false, CW('clock.picked-sound')) })];
      };
      const voices = Object.keys(SE.VOICES).filter((v) => {
        const r = SE.VOICES[v].rates;
        return (rr.sweep && v === 'geiger') || r.indexOf(rr.rate) >= 0;
      });
      fields.push(H(CW.label('clock.tick')),
        Sl(CW.label('clock.voice'), sd.tick || '', [{ v: '', label: CW('clock.silent') }].concat(voices.map((v) => ({ v, label: optName(SE.VOICES, v) })))
          .concat(sd.up.tick_loop ? [{ v: 'upload', label: CW('clock.yours-name', { name: sd.up.tick_loop.name }) }] : []),
          (v) => this.sndUpd((d) => { d.tick = v || null; })),
        K.Rd(CW.label('clock.beat'), (rr.sweep ? (rr.rate > 1 ? (rr.sweep ? CW('clock.the-seconds-hand-sweeps-so-the-loop', { rate: rr.rate }) : CW('clock.the-seconds-hand-sweeps-so-the-loop-2', { rate: rr.rate })) : (rr.sweep ? CW('clock.the-seconds-hand-sweeps-so-the-loop-3', { rate: rr.rate }) : CW('clock.the-seconds-hand-sweeps-so-the-loop-4', { rate: rr.rate }))) : (rr.rate > 1 ? (rr.sweep ? CW('clock.the-seconds-hand-steps-rate-times-a', { rate: rr.rate }) : CW('clock.the-seconds-hand-steps-rate-times-a-2', { rate: rr.rate })) : (rr.sweep ? CW('clock.the-seconds-hand-steps-rate-time-a', { rate: rr.rate }) : CW('clock.the-seconds-hand-steps-rate-time-a-2', { rate: rr.rate }))))),
        ...own('tick_loop'),
        Nt('', CW('clock.a-file-under-half-a-second-is-one')));
      fields.push(H(CW.label('clock.quarters-hour')));
      ['chime_q1', 'chime_half', 'chime_q3', 'chime_hour'].forEach((slot) => {
        fields.push(Sl({ chime_q1: CW.label('clock.chime-q1'), chime_half: CW.label('clock.chime-half'), chime_q3: CW.label('clock.chime-q3'), chime_hour: CW.label('clock.chime-hour') }[slot], sd.slots[slot] || '', slotOpts(slot), setSlot(slot)), ...own(slot));
      });
      fields.push(H(CW.label('clock.hour-pattern')),
        Ch(CW.label('clock.pattern'), sd.pattern, [['count', CW('clock.count-the-hour')], ['ships_bells', CW('clock.ship-s-bells')], ['morse', CW('clock.morse')], ['repeater', CW('clock.repeater')], ['none', CW('clock.none')]]
          .map(([v, label]) => ({ v, label })), (v) => this.sndUpd((d) => { d.pattern = v; })));
      const need = { count: ['strike_hour'], ships_bells: ['strike_hour'], morse: ['morse_dit', 'morse_dah'],
                     repeater: ['strike_hour', 'strike_qtr', 'strike_min'], none: [] }[sd.pattern] || [];
      need.forEach((slot) => fields.push(Sl(CW.label('clock.slot-' + slot.replace(/_/g, '-')), sd.slots[slot] || '', slotOpts(slot), setSlot(slot)), ...own(slot)));
      if (sd.pattern === 'ships_bells') fields.push(Nt('', CW('clock.every-half-hour-1-to-8-strokes-in')));
      if (sd.pattern === 'repeater') fields.push(Nt('', CW('clock.at-the-hour-a-repeater-strikes-the')));
      const miss = need.filter((slot) => !sd.slots[slot]);
      if (miss.length) fields.push(Nt('', CW('clock.the-pattern-needs-map-the-bake', { map: miss.map(nice).join(' and ') })));
      fields.push(H(CW.label('clock.jumps')));
      ['jump_minute', 'jump_hour', 'jump_date'].forEach((slot) => {
        fields.push(Sl({ jump_minute: CW.label('clock.each-minute'), jump_hour: CW.label('clock.each-hour'), jump_date: CW.label('clock.at-midnight') }[slot], sd.slots[slot] || '', slotOpts(slot), setSlot(slot)), ...own(slot));
      });
      let total = 0, mine = 0;
      const rows = G.SOUND_SLOTS.map((slot) => {
        const p = this.sndPcm(slot);
        if (!p) return null;
        const h2 = this.sndStoredEntry(slot);
        const b = this.sndBaked(p, h2 && h2.wav);
        total += b;
        if ((slot === 'tick_loop' ? sd.tick : sd.slots[slot]) === 'upload') mine += b;
        return CW('clock.nice-value-kb', { nice: nice(slot), value: (b / 1024).toFixed(0) });
      }).filter(Boolean);
      const ups = Object.keys(sd.up || {});
      fields.push(H(CW.label('clock.listen-budget')),
        Ch(CW.label('clock.speaker'), s.sndSim ? 'orb' : 'full', [{ v: 'orb', label: CW('clock.orb-speaker') }, { v: 'full', label: CW('clock.full-range') }], (v) => this.setState({ sndSim: v === 'orb' })),
        Ch(CW.label('clock.your-files'), s.sndCut ? 'on' : 'off', [{ v: 'on', label: CW('clock.cut-below-350-hz') }, { v: 'off', label: CW('clock.keep-the-lows') }], (v) => this.setState({ sndCut: v === 'on' })),
        Ch(CW.label('clock.variation'), '', [{ v: 'r', label: CW('clock.re-roll-the-generated-sounds') }], () => this.sndUpd((d) => { d.seed = 1 + Math.floor(Math.random() * 1e6); })),
        K.Rd(CW.label('clock.bytes'), (rows.length ? CW('clock.rows-value-mb-in-the-theme-of-the', { rows: rows.join(' · '), value: (total / 1024 / 1024).toFixed(2), valuex: (G.ART_CAP / 1024 / 1024).toFixed(1) }) : CW('clock.no-sounds-value-mb-in-the-theme-of', { value: (total / 1024 / 1024).toFixed(2), valuex: (G.ART_CAP / 1024 / 1024).toFixed(1) })), CW('clock.what-the-bake-stores-compressed')));
      if (total >= this.SND_EXCESS_B)
        fields.push(Nt('', (mine ? CW('clock.excessive-value-mb-of-sound-valuex', { value: (total / 1024 / 1024).toFixed(1), valuex: (mine / 1024 / 1024).toFixed(1) }) : CW('clock.excessive-value-mb-of-sound-the-art', { value: (total / 1024 / 1024).toFixed(1) }))));
      else if (total >= this.SND_WARN_B)
        fields.push(Nt('', (mine ? CW('clock.getting-large-value-kb-of-sound', { value: (total / 1024).toFixed(0), valuex: (mine / 1024).toFixed(0) }) : CW('clock.getting-large-value-kb-of-sound-it', { value: (total / 1024).toFixed(0) }))));
      if (ups.length)
        fields.push(Ch(CW.label('clock.your-sounds'), '', [{ v: 'x', label: (ups.length > 1 ? CW('clock.remove-all-ups-of-your-own-sounds', { ups: ups.length }) : CW('clock.remove-all-ups-of-your-own-sound', { ups: ups.length })) }], () => this.sndUnuploadAll()));
      if (s.sndMsg) fields.push(Nt('', s.sndMsg));
    }
    if (ready && s.tab === 'case') {
      fields.push(H(CW.label('clock.case-metal')), Ch(CW.label('clock.metal'), s.caseMetal, ['auto', 'brass', 'copper', 'gunmetal', 'steel', 'rose', 'green'].map((id) => ({ v: id, label: id === 'auto' ? CW('clock.match-movement') : cap(id) })), (v) => this.setState({ caseMetal: v })));
      // every bezel and the enamel insert take an insert colour; black unless the design says
      if (E.BEZEL[s.caseStyle] || s.caseStyle === 'insert') { const D2 = this.design() || {}; fields.push(H(CW.label('clock.bezel-insert')), Co(CW.label('clock.insert-colour'), D2.bezelInk, (v) => this.upd((d) => { d.bezelInk = v; }), CW('clock.black'), null, { addr: 'dial/bezelInk' })); }
      /* The opening is only authorable under "no case": every other style owns its own rim
       * geometry, and a slider that changed nothing (or fought the bezel) would be a lie.
       * Under "none" it is a measurement the author declares about the hardware, and it
       * draws nothing -- it is where the guide's ring sits, so the art can be aimed at it. */
      if (s.caseStyle === 'none') {
        const r = E.caseOpenR ? E.caseOpenR({ caseStyle: 'none', caseOpen: s.caseOpen }) : +s.caseOpen;
        const mm = (v) => (v * (E.MM_PER_PX || 0.0954)).toFixed(2);
        fields.push(H(CW.label('clock.case-opening')),
          Rg(CW.label('clock.opening-radius'), r, E.CASE_OPEN_MIN || 90, E.CASE_OPEN_MAX || 233, 0.5, (v) => this.setState({ caseOpen: +v }), CW('clock.mm-mm', { mm: mm(r) })),
          Nt('', (r < 221 ? CW.hint('clock.draws-no-metal-and-clips-nothing', { value: r.toFixed(1), mm: mm(r) }) : CW.hint('clock.draws-no-metal-and-clips-nothing-2', { value: r.toFixed(1), mm: mm(r) }))));
      }
    }
    // E5: Glass, its own pane and its own Layers row: the crystal (the host's tiles) and what is in it
    if (ready && s.tab === 'glass') {
      fields.push(...this.glassFields(K));
    }

    const slots = fc ? fc.handOrder.slice().reverse() : [];
    // D43 P5c: a hand is named by what it shows and where it turns
    const handLabel = (id) => partName(this.handComp(id, D) || { type: 'hand' });
    const subHosts = D.comps.filter((c) => c.type === 'subdial');
    return {
      metaLabel: (s.designs[s.dial] ? (T ? CW('clock.466-466-ratetxt-prc-b-frame-bank', { ratetxt: rateTxt, prc: PRC, b: B, name: PR ? PR.name : '', namex: T.name }) : CW('clock.466-466-ratetxt-prc-b-frame-bank-2', { ratetxt: rateTxt, prc: PRC, b: B, name: PR ? PR.name : '' })) : (T ? CW('clock.466-466-ratetxt-prc-b-frame-bank-3', { ratetxt: rateTxt, prc: PRC, b: B, name: PR ? PR.name : '', namex: T.name }) : CW('clock.466-466-ratetxt-prc-b-frame-bank-4', { ratetxt: rateTxt, prc: PRC, b: B, name: PR ? PR.name : '' }))),
      ...this.viewVals(),
      mainRef: this.mainRef, paneRef: this.paneRef, cursor: this.state.pickKey ? 'crosshair' : this.drag ? 'grabbing' : 'pointer',
      onDown: (e) => this.onDown(e), onMove: (e) => this.onMove(e), onUp: () => this.onUp(), stageDown: (e) => this.stageDown(e),
      /* The two ways out of selection noise: a button because Escape is invisible, and a
       * guide toggle because "off means off" has to be the author's, not the component's
       * guess at when the overlay is answering a question. */
      clearSel: () => this.clearSel(), clearLabel: (s.sel != null ? (s.selKind === 'hand' ? CW('clock.deselect-hand-esc') : (s.selKind === 'dial' ? CW('clock.deselect-dial-esc') : CW('clock.deselect-item-esc'))) : CW('clock.deselect-esc')),
      clearOp: s.sel != null || s.selKind != null ? 1 : 0.45,
      pickGuide: () => this.cycleGuide(),
      g: (() => { const lab = CW('clock.guide-guide', { guide: s.guide }), lit = s.guide !== 'off'; return { label: lab, cls: lit ? 'on' : '', bg: lit ? 'var(--prim)' : 'var(--raise)', bd: lit ? 'var(--prim)' : 'var(--line-2)', fg: lit ? 'var(--prim-fg)' : 'var(--mut)' }; })(),
      frameLabel: CW('clock.frame-pad-b-ratetxt-prc', { pad: pad(s.frame + 1), b: B, ratetxt: rateTxt, prc: PRC }),
      playLabel: (s.playing ? CW('clock.pause') : CW('clock.play')),
      // preview-rates §4 / review Q3: a split plan's slow chip quotes both rates, each a
      // fifth the way the ticker's own slow flag fifths them — the readout's existing key,
      // no new words. Without a split the chip says what it always said.
      slowLabel: s.slow ? (HB.dev.gears != null && HB.dev.gears !== DEV
        ? CW('clock.dev-fps-gears-gears', { dev: Math.max(1, Math.round(DEV / 5)), gears: Math.max(1, Math.round(HB.dev.gears / 5)) })
        : CW('clock.value-fps', { value: Math.max(1, Math.round(DEV / 5)) })) : rateTxt,
      // step the BANK: the frames on the glass are the bank's, while F only
      // paces them, so wrapping here by F would strand half of a deep bank
      prev: stop((f) => (f + B - 1) % B), next: stop((f) => (f + 1) % B),
      toggle: () => this.setState((st) => ({ playing: !st.playing })),
      toggleSlow: () => this.setState((st) => ({ slow: !st.slow })),
      timeOpts: [['live', CW('clock.live')], ['pose', '10:09'], ['cycle', CW('clock.cycle-dates')]].map(([id, label]) => ({ ...on(s.timeMode === id), label, pick: () => this.setState({ timeMode: id }) })),
      seamText: s.seam, status: s.status,
      isDial: s.tab === 'dial', isComps: s.tab === 'comps', isHands: s.tab === 'hands', isMove: s.tab === 'move', isCase: s.tab === 'case', isGlass: s.tab === 'glass', isExport: s.tab === 'export',
      fields, noSel: !sel,
      selTitle: sel ? partName(sel) : '',
      dials: (ready ? Object.keys(E.PRESETS) : []).map((id) => ({
        ...on(id === s.dial), ref: this.cb('dialEls', id, (i) => this.drawDialThumb(i)), id,
        // the start flow's tile hands its own canvas (§8.10)
        draw: (cv) => { if (this.dialEls[id] !== cv) { this.dialEls[id] = cv; this.drawDialThumb(id); } },
        name: (s.designs[id] ? CW('clock.name-edited', { name: E.template(id).name }) : CW('clock.name-2', { name: E.template(id).name })), blurb: E.template(id).blurb,
        // a template comes as designed after From scratch (whose no case, glass or light is no choice
        // of the author's to keep); otherwise the author's own case and light ride over
        pick: () => this.setState((st) => (st.scratch ? { dial: id, sel: null, themeName: '', scratch: false, cfg: { ...(E.template(id).cfg || {}) }, train: E.template(id).train || 'classic',
          caseStyle: E.template(id).caseStyle || 'polished', caseMetal: E.template(id).caseMetal || 'auto', glassStyle: E.template(id).glassStyle || 'domed' } : { dial: id, sel: null, themeName: '', cfg: E.template(id).cfg ? { ...st.cfg, ...E.template(id).cfg } : E.template(st.dial).cfg ? Object.fromEntries(Object.entries(st.cfg).filter(([k]) => !(k in E.template(st.dial).cfg))) : st.cfg, train: E.template(id).train || (E.template(st.dial).train ? 'classic' : st.train), caseMetal: E.template(id).caseMetal || (E.template(st.dial).caseMetal ? 'auto' : st.caseMetal), caseStyle: E.template(id).caseStyle || (E.template(st.dial).caseStyle ? 'polished' : st.caseStyle) })),
      })),
      // P1-7 (§3.3): the whole-design reset is gone from the clock — Start over… in the top bar
      // opens a new clock and leaves this one where it was, and what the inspector offers is one
      // part at a time (`tabReset` below). `isEdited` stays: it is what the duplicate and Send
      // panes say an unsaved set of changes is.
      isEdited: !!(s.designs && s.designs[s.dial]),
      tabReset: () => this.resetSelection(), hasTabReset: this.canResetSelection(), tabResetLabel: this.partResetTip(),
      trainOpts: ready ? Object.entries(E.TRAINS).map(([id, t]) => ({ ...on(id === s.train), name: t.name, blurb: t.blurb, pick: () => this.setState({ train: id }) })) : [],
      compRows: D.comps.filter((c) => c.type !== 'hand').map((c, i) => ({
        ...on(c.id === s.sel), num: String(i + 1), title: compTitle(c), anchor: 'comp-' + c.id,
        meta: (c.type === 'index' ? CW('clock.on-the-glass-reads-num', { num: num(c.host) }) : (c.type === 'cutout' ? (c.at != null ? CW('clock.onto-num-at-at', { num: num(c.host), at: c.at }) : CW('clock.onto-num', { num: num(c.host) })) : (c.type === 'opening' && c.show === 'balance' ? CW('clock.on-hostname-follows-balance', { hostname: hostName(c.host), compstyles: ready ? (E.COMP_STYLES[c.type] || {})[c.style] || c.style || '' : '' }) : CW('clock.on-hostname-angle-dist-px-compstyles', { hostname: hostName(c.host), angle: Math.round(c.angle), dist: c.dist, compstyles: ready ? (E.COMP_STYLES[c.type] || {})[c.style] || c.style || '' : '' })))),
        pick: () => this.setState({ sel: c.id, selKind: 'comp' }),
        up: (e) => { e.stopPropagation(); this.moveComp(c.id, -1); },
        down: (e) => { e.stopPropagation(); this.moveComp(c.id, 1); },
        del: (e) => { e.stopPropagation(); this.delComp(c.id); },
      })),
      handRows: slots.map((id, i) => {
        const hc = this.handComp(id, D) || {}, isC = (hc.host || 'dial') === 'dial', k = hc.shows, hostFace = isC ? null : D.comps.find((c) => c.id === hc.host);
        // what the engine draws this hand at, in px (a hand just added names none of its own yet)
        const hdq = fc && (fc.hands || []).find((q) => q.id === id) || {}, r1 = (v) => Math.round(v * 10) / 10, off = Math.round(+hc.offset || 0);
        const lenPx = r1(hdq.len != null ? hdq.len : +hc.length || 0), widPx = r1(hdq.wpx != null ? hdq.wpx : +hc.width || 0), capPx = r1(hdq.capR != null ? hdq.capR : +hc.cap || 0);
        const isMarker = !!(E.MARKERS[hc.style] && hc.style !== 'hand'), markerOpts = Object.entries(E.MARKERS).filter(([v]) => v !== 'hand').map(([v, label]) => ({ v, label: CW('clock.indicator-label', { label: label }) }));
        const ringNote = '';
        // A seconds hand takes its shape from the seconds list, not the hand-style list:
        // handParts() ignores `style` once kind is 'second' (only breguet/spade cut a hollow
        // counterweight with it), so a style select on those rows was a dead control. The
        // seconds list takes that slot; isSec/notSec keep the two mutually exclusive.
        const secHand = k === 'second', look = this.lookOf(hc);
        return {
          label: handLabel(id), defaultName: partName(Object.assign({}, hc, { name: '' })), meta: CW('clock.z-slots', { slots: slots.length - i }), op: 1, anchor: 'hand-' + id,
          showsOpts: mark(Object.entries(E.HAND_SHOWS).map(([v, label]) => ({ v, label: optName(E.HAND_SHOWS, v, label) })), k),
          onShows: (e) => this.setHand(id, { shows: e.target.value }),
          // owner, 2026-11-05: aligned to a centre (the dial's or a sub-dial's) for its arbour
          // and its layer, and placed about it like a wheel; aligning snaps it onto that centre
          hostOpts: mark([{ v: 'dial', label: CW('clock.the-dial-s-centre') }].concat(subHosts.map((c) => ({ v: c.id, label: partName(c) }))), hc.host || 'dial'),
          onHost: (e) => this.setHand(id, { host: e.target.value, angle: null, dist: null }),
          posAngle: +hc.angle || 0, posDist: +hc.dist || 0,
          onAngle: (v) => this.setHand(id, { angle: +v || null }), onDist: (v) => this.setHand(id, { dist: +v || null }),
          canFit: !!hostFace && (hostFace.form === 'slider' || !!+hostFace.rot),
          fitLabel: (hostFace ? (hostFace.form === 'slider' ? CW('clock.fit-to-its-track') : CW('clock.fit-to-its-zero')) : ''),
          onFit: () => { if (hostFace) this.setHand(id, E.faceFit(hc, hostFace)); },
          isGmt: k === 'gmt', offsetArc: k === 'gmt' && WatchEngine.onArc(hc.motion), offset: off, offsetText: (off === 0 ? CW('clock.local') : (off > 0 ? CW('clock.off-h', { off: off }) : CW('clock.off-h-2', { off: off }))),
          // the hand's own direction (else the dial's) and zero, and a calibration about its own arbour
          ...(() => {
            const path = (hc.motion && hc.motion.path) || 'rotate', dialDir = D.dir === 'ccw' ? 'ccw' : 'cw';
            const dirW = { cw: 'clockwise', ccw: 'anticlockwise' }, slides = path === 'slide', cal = this.state.calib && this.state.calib.id === id;
            const numOr = (f) => (e) => this.setHand(id, { [f]: e.target.value === '' ? null : +e.target.value });
            return {
              dirOpts: mark([{ v: 'auto', label: CW('clock.follow-the-dial-dirw', { dirw: dirW[dialDir] }) }, { v: 'cw', label: CW('clock.clockwise') }, { v: 'ccw', label: CW('clock.anticlockwise') }], hc.dir || 'auto'),
              onDir: (e) => this.setHand(id, { dir: e.target.value === 'auto' ? null : e.target.value }),
              // a turning hand's zero: degrees clockwise from 12 (a sweep and a slide place their own start)
              showStart: path === 'rotate' || path === 'disc', startVal: hc.start == null ? 0 : +hc.start, startUnit: '\u00b0',
              startTip: CW('clock.turns-this-hand-s-zero-degrees'),
              onStart: numOr('start'),
              showCalib: !slides, calibLabel: (cal ? CW('clock.click-on-the-dial-esc-cancels') : CW('clock.set-from-the-art')),
              onCalib: () => this.startCalib({ kind: 'hand', id, form: path === 'retrograde' ? 'fan' : 'round' }),
            };
          })(),
          onOffset: (e) => this.setHand(id, { offset: +e.target.value || null }),
          showsNote: ringNote,
          // E1 (owner, 2026-11-26): every value is the hand's own -- no hand set, no 'auto'
          styleOpts: mark([...(ready ? opt(E.HAND_STYLES) : []), ...markerOpts], look.style),
          finOpts: mark(ready ? opt(E.HAND_FINISHES) : [], look.finish),
          onStyle: (e) => this.setHand(id, { style: e.target.value }),
          onFinish: (e) => this.setHand(id, { finish: e.target.value }),
          lenPx, widPx, capPx, isMarker,
          onLenPx: (v) => this.setHand(id, { length: +v }), onWidPx: (v) => this.setHand(id, { width: +v }), onCapPx: (v) => this.setHand(id, { cap: +v }),
          isSec: secHand,
          notSec: !secHand,
          // a seconds hand's shapes are the seconds list's; an indicator is a style, so it rides here too
          secOpts: mark([...(ready ? opt(E.SEC_STYLES) : []), { v: 'gen', label: CW('clock.generated') }, ...markerOpts], isMarker || hc.style === 'gen' ? hc.style : look.sec),
          // a seconds hand drawn from numbers is the Generated style, as on any hand (hand-gen)
          onSec: (e) => { const v = e.target.value; if (v === 'gen' || (E.MARKERS[v] && v !== 'hand')) this.setHand(id, { style: v }); else this.setHand(id, { sec: v, style: isMarker || hc.style === 'gen' ? this.handDef().style || 'baton' : hc.style }); },
          ...this.motionProps(id, hc, E.DRIVE_DOM && E.DRIVE_DOM[k] ? k : null, ready, mark),
          lumeOpts: mark(((L) => (E.isHex(look.lume) && !L.some((o) => o.v === look.lume.toLowerCase()) ? [{ v: look.lume, label: CW('clock.lume-own', { hex: look.lume }) }] : []).concat(L))([{ v: 'none', label: CW('clock.no-lume') }, { v: '#cfe8b0', label: CW('clock.lume-green') }, { v: '#e8d6a0', label: CW('clock.lume-old-radium') }, { v: '#9fd8ff', label: CW('clock.lume-blue') }, { v: '#f4f1e6', label: CW('clock.lume-white') }, { v: '#ff9a3c', label: CW('clock.lume-orange') }, { v: '#ff7bd5', label: CW('clock.lume-pink') }]), look.lume),
          onLume: (e) => this.setHand(id, { lume: e.target.value }),
          shadeOpts: mark([{ v: '3d', label: '3D' }, { v: 'flat', label: CW('clock.flat') }], look.shade),
          onShade: (e) => this.setHand(id, { shade: e.target.value }),
          up: () => this.moveHand(id, 1), down: () => this.moveHand(id, -1),
          /* Art-backed hand. The record the engine hands back answers { c, px, py }, the
           * same three fields the procedural sprite fills, so the shadow silhouette, the
           * kit's hand PNG, its _shadow mask and the manifest pivot/centre/size all take
           * the art path untouched. (px,py) is authored in SOURCE pixels and the engine
           * scales it with the sprite, so a resize never moves the pivot off the hub. */
          hasArt: !!hc.art, artLabel: (hc.art && E.assetGet(hc.art)) ? E.assetGet(hc.art).name : (hc.art ? CW('clock.no-bytes-for-this-reference') : CW('clock.procedural')),
          // the Width slider shapes the DRAWN silhouette (handParts' stroke); a sprite
          // row has no stroke to widen, so the slider leaves the row instead of lying
          showWid: !hc.art, hideWid: !!hc.art,
          rot0: hc.rot0 == null ? 0 : Math.round(+hc.rot0), zoom: hc.zoom == null ? 1 : +hc.zoom,
          onRot0: (e) => this.setHand(id, { rot0: +e.target.value || 0 }),
          onZoom: (e) => this.setHand(id, { zoom: Math.min(8, Math.max(0.05, +e.target.value || 1)) }),
          // stepped off the live design, not the value this row was rendered with: a
          // stepper that reads its own snapshot sticks on the second click
          onFacingUp: () => this.stepFacing(id, 15),
          onFacingDown: () => this.stepFacing(id, -15),
          onFacingReset: () => this.setHand(id, { rot0: null }),
          artNote: (() => {
            if (!hc.art) return CW('clock.png-or-svg-pointing-any-way-set');
            // (an uploaded hand's arbour moves with Alt-drag on the dial, or on the thumbnail)
            const a = E.assetGet(hc.art); if (!a) return CW('clock.that-reference-has-no-bytes-in-this');
            // The engine length-fits the sprite: it measures the ink's reach from the
            // arbour and scales that -- in either direction -- so the upload's own
            // resolution never decides how long the hand is. k is that fit times the
            // author's zoom; it is read off the sprite the engine actually built, so
            // this row reports the pixels that ship instead of re-deriving a box.
            const hd = fc && (fc.hands || []).find((q) => q.id === id);
            const z = hc.zoom == null ? 1 : Math.min(8, Math.max(0.05, +hc.zoom || 1));
            const box = Math.round(2 * (lenPx || 90)) + 8;   // the plane the art is fitted into: twice the hand's px reach
            const k = hd && hd.sp && hd.sp.art && isFinite(+hd.sp.scale) ? +hd.sp.scale : Math.min(1, box / (a.w || 1), box / (a.h || 1)) * z;
            // The arbour can be off the visible ink in two ways worth telling apart: it
            // falls outside the artwork, or it merely crowds the plane edge and forced a
            // pad. Both sp.px/py and sp.ink are in plane px already, so the comparison is
            // direct -- it is only the *field* that shows the authored source number.
            const ib = hd && hd.sp && hd.sp.ink;
            const outsideInk = !!(ib && (hd.sp.px < ib[0] || hd.sp.px > ib[2] || hd.sp.py < ib[1] || hd.sp.py > ib[3]));
            const piv = (hc.pivotX == null ? CW('clock.hub-ink-auto') : (outsideInk ? CW('clock.value-valuex-off-the-artwork-the', { value: +hc.pivotX, valuex: +hc.pivotY }) : (hd && hd.sp && hd.sp.padded ? CW('clock.value-valuex-near-the-plane-edge', { value: +hc.pivotX, valuex: +hc.pivotY }) : CW('clock.value-valuex', { value: +hc.pivotX, valuex: +hc.pivotY }))));
            return (k < 0.985 ? (+(hc.rot0 || 0) ? CW('clock.name-kind-w-h-dataurls-kb-length', { name: a.name, kind: a.kind, w: a.w, h: a.h, dataurls: Math.round(a.dataUrl.length / 1024), wx: Math.round(a.w * k), hx: Math.round(a.h * k), piv: piv, value: +(hc.rot0 || 0) }) : CW('clock.name-kind-w-h-dataurls-kb-length-2', { name: a.name, kind: a.kind, w: a.w, h: a.h, dataurls: Math.round(a.dataUrl.length / 1024), wx: Math.round(a.w * k), hx: Math.round(a.h * k), piv: piv, value: +(hc.rot0 || 0) })) : (k > 1.015 ? (+(hc.rot0 || 0) ? CW('clock.name-kind-w-h-dataurls-kb-length-3', { name: a.name, kind: a.kind, w: a.w, h: a.h, dataurls: Math.round(a.dataUrl.length / 1024), wx: Math.round(a.w * k), hx: Math.round(a.h * k), piv: piv, value: +(hc.rot0 || 0) }) : CW('clock.name-kind-w-h-dataurls-kb-length-4', { name: a.name, kind: a.kind, w: a.w, h: a.h, dataurls: Math.round(a.dataUrl.length / 1024), wx: Math.round(a.w * k), hx: Math.round(a.h * k), piv: piv, value: +(hc.rot0 || 0) })) : (+(hc.rot0 || 0) ? CW('clock.name-kind-w-h-dataurls-kb-length-5', { name: a.name, kind: a.kind, w: a.w, h: a.h, dataurls: Math.round(a.dataUrl.length / 1024), wx: Math.round(a.w * k), hx: Math.round(a.h * k), piv: piv, value: +(hc.rot0 || 0) }) : CW('clock.name-kind-w-h-dataurls-kb-length-6', { name: a.name, kind: a.kind, w: a.w, h: a.h, dataurls: Math.round(a.dataUrl.length / 1024), wx: Math.round(a.w * k), hx: Math.round(a.h * k), piv: piv, value: +(hc.rot0 || 0) }))));
          })(),
          artRef: this.cb('artEls', id, (i) => this.drawArtThumb(i)),
          onArtFile: (e) => { const file = e.target.files && e.target.files[0]; if (!file) return; this.pickArt(file, CW('clock.handlabel-sprite', { handlabel: handLabel(id) }), (aid) => this.setHand(id, { art: aid, pivotX: null, pivotY: null, rot0: null, zoom: null })); },
          onArtLib: (pk) => this.pickLibraryArt(pk, CW('clock.handlabel-sprite', { handlabel: handLabel(id) }), (aid) => this.setHand(id, { art: aid, pivotX: null, pivotY: null, rot0: null, zoom: null })),
          onArtClear: () => this.setHand(id, { art: null, pivotX: null, pivotY: null, rot0: null, zoom: null }),
          // No lower clamp and no upper clamp: an arbour legitimately sits outside the
          // visible ink (a hand whose hub hides under a subdial, or one whose image
          // carries only the counterpoise), and the engine grows the plane to hold it.
          onPivotX: (e) => this.setHand(id, { pivotX: e.target.value === '' ? null : +e.target.value }),
          onPivotY: (e) => this.setHand(id, { pivotY: e.target.value === '' ? null : +e.target.value }),
          pivotX: hc.pivotX == null ? '' : +hc.pivotX, pivotY: hc.pivotY == null ? '' : +hc.pivotY,
          // "hub ink" is the bake-side rule made one click: bake_clock.py:snap_pivot_to_hub
          // moves the plane so its hub ink lands on the rotation centre, and clearing the
          // authored pivot lets handSpriteAsset take the ink centroid itself.
          onPivotHub: () => this.setHand(id, { pivotX: null, pivotY: null }),
          onArtDown: (e) => { this._artDrag = id; this.artThumbSet(e, id); },
          onArtMove: (e) => { if (this._artDrag === id && (e.buttons & 1)) this.artThumbSet(e, id); },
          artSize: (E.assetGet(hc.art) || {}).w || 0,
          onPivotCentre: () => { const a = E.assetGet(hc.art); if (a) this.setHand(id, { pivotX: Math.round(a.w / 2), pivotY: Math.round(a.h / 2) }); },
        };
      }),
      caseOpts: ready ? Object.entries(E.CASE_STYLES).map(([id, label]) => ({ ...on(id === s.caseStyle), label: optName(E.CASE_STYLES, id, label), ref: this.cb('caseEls', id, (i) => this.drawCaseThumb('case', i)), pick: () => this.setState({ caseStyle: id }) })) : [],
      glassOpts: ready ? Object.entries(E.GLASS_STYLES).map(([id, label]) => ({ ...on(id === s.glassStyle), label: optName(E.GLASS_STYLES, id, label), ref: this.cb('glassEls', id, (i) => this.drawCaseThumb('glass', i)), pick: () => this.setState({ glassStyle: id }) })) : [],
      glassPick: ready && s.tab === 'glass' ? this.glassPickVals(optName) : null,
      ...this.stackVals(),
      layers: this.LAYERS.map(([id, n, name, note]) => ({
        ref: this.cb('layerEls', id, (i) => this.drawLayer(i)), num: n, name, note,
        eye: s.hidden[id] ? 'hidden' : 'shown', eyeFg: s.hidden[id] ? 'var(--dim)' : 'var(--accent-ink)', op: s.hidden[id] ? 0.45 : 1,
        toggle: () => this.setState((st) => ({ hidden: { ...st.hidden, [id]: !st.hidden[id] } })),
      })),
      // §31: the FORMAT 3 bake, measured and split in the click path itself; the device
      // theme, with its design inside (D43 P7) so it can be opened again
      exportTheme: () => this.exportTheme3(),
      // E7 2d: Send, the duplicate question, the name and Render's notes are the host's (clock-host.js)
      openFile: (e) => { const f = e.target.files && e.target.files[0]; if (f) this.openFile(f); e.target.value = ''; },
    };
  }
}
return Component;
};
