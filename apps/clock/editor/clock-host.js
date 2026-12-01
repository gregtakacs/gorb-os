/* clock-host.js — the clock's part of its theme editor on Orb Manager's page (host@1;
 * theme-editor-kit-plan §8.12, E7 Stage 2).
 *
 * The clock is a stateful app: its logic class (the Watch Composer's, `clock-logic.js`) keeps
 * the watch, and this module runs it under a stand-in for the dc runtime's DCLogic, then
 * registers with OrbHost:
 *   - the host's design is a snapshot of the watch (`snap`): the class pushes it whenever it
 *     changes the watch itself, and adopts one whenever the host changes it (a template, an
 *     opened design, Undo, Reset);
 *   - its files keep the clock's own shape (toDoc / fromDoc: the class's designContent);
 *   - its panes are the composer's: the layers with their mechanical switch, the inspector,
 *     the stage canvas and its diagnostics, and the toolbar's play, time, render and guide.
 * What the host owns for every app it owns here too: the start, the library, import, the
 * Render step, Send, Export, history and the live size. The class's own session boot, its
 * undo stacks, start sheet, Render panel and live size are not used. */
(function (root) {
  'use strict';
  var R = root.React, h = R.createElement, S = root.OrbStudio;
  var E = function () { return root.WatchEngine; };
  // the clock's words (clock-words.en.js, §4.2) and its refusals as codes, their message the English
  var CW = S && S.words ? S.words('clock') : function (k) { return '\u2039' + k + '\u203a'; };
  var clockRefusal = function (code, vars, message) { return S && S.refusal ? S.refusal(code, vars, message) : Object.assign(new Error(message), { code: code, vars: vars || {} }); };
  var cx = function () { return Array.prototype.filter.call(arguments, Boolean).join(' '); };
  var list = function (a) { return Array.isArray(a) ? a : []; };

  /* ---- the clock's own styles: the layers list, the inspector's rows (from the composer) ---- */
  var CSS = [
    '.wc-warn{color:var(--warn)}',
    '.wc-switch{display:inline-flex;align-items:center;gap:7px;min-width:0;background:none;border:0;padding:0;color:var(--mut)}',
    // CE3 (v1.9.2-ED): the switch's own label is a flex child that shrinks instead of pushing the
    // dot out of the row; v1916-editors (owner rule: nothing cut) it wraps rather than truncating
    '.wc-switch>span{min-width:0;white-space:normal;overflow-wrap:break-word;text-align:left}',
    '.wc-switch i{width:26px;height:14px;border-radius:var(--r-pill);background:var(--line-2);position:relative;flex:none}',
    '.wc-switch i::after{content:"";position:absolute;left:2px;top:2px;width:10px;height:10px;border-radius:50%;background:var(--card);box-shadow:0 0 0 1px var(--line-2);transition:left .12s}',
    '.wc-switch.on{color:var(--fg)}.wc-switch.on i{background:var(--prim)}.wc-switch.on i::after{left:14px;background:var(--prim-fg);box-shadow:none}',
    '.wc-ihead{padding:10px 14px 8px;border-bottom:1px solid var(--line);display:flex;flex-direction:column;gap:6px}',
    '.wc-ititle{display:flex;justify-content:space-between;align-items:center;gap:8px;font:600 17px/1.25 var(--display);letter-spacing:-.01em;min-width:0}',
    '.wc-ititle>span:first-child{min-width:0;white-space:normal;overflow-wrap:break-word}',
    '.wc-iacts{display:flex;gap:4px;flex:none}.wc-sm{padding:3px 8px;font-size:12px}.wc-subs{align-self:flex-start}',
    '.wc-ibody{flex:1;overflow-y:auto;min-height:0;padding:4px 14px 16px;display:flex;flex-direction:column;gap:8px}',
    '.wc-ifoot{padding:10px 14px;border-top:1px solid var(--line);display:flex;gap:8px}.wc-ifoot>button{flex:1}',
    '.wc-sec{font-size:11px;font-weight:600;letter-spacing:.14em;text-transform:uppercase;color:var(--mut);padding:10px 0 2px;border-top:1px solid var(--line);margin-top:4px}',
    '.wc-sec.first{border-top:0;margin-top:0}.wc-hint{font-size:12px;color:var(--mut)}',
    '.wc-addcards{padding:2px 4px 8px}',
    '.wc-cards{display:grid;grid-template-columns:1fr;gap:6px}.wc-card{text-align:left;white-space:normal;padding:8px 10px;border-radius:var(--r)}',
    '.wc-card b{display:block;font-weight:600}.wc-card span{display:block;color:inherit;opacity:.75;font-size:11px;margin-top:2px}',
    '.wc-tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(64px,1fr));gap:6px}',
    // v1.9.8: the Glass picker: crystal and photo tiles in one grid, each choice ringed and ticked
    '.wc-gp-cap{font-size:11px;color:var(--mut);margin:8px 0 4px;text-transform:uppercase;letter-spacing:.04em}',
    '.wc-gp-row{display:grid;grid-template-columns:repeat(auto-fill,minmax(68px,1fr));gap:6px}',
    '.wc-gp-tile{position:relative;display:flex;flex-direction:column;align-items:center;gap:4px;padding:5px 4px 6px;background:var(--raise);border:1px solid var(--line-2);border-radius:10px;color:var(--fg);cursor:pointer;min-width:0}',
    '.wc-gp-tile canvas{display:block;width:100%;max-width:96px;height:auto;aspect-ratio:1;border-radius:50%}',
    '.wc-gp-tile.on{border-color:var(--prim);box-shadow:0 0 0 2px var(--prim) inset}',
    '.wc-gp-tile:focus-visible{outline:2px solid var(--prim);outline-offset:2px}',
    '.wc-gp-check{position:absolute;top:4px;right:4px;width:18px;height:18px;border-radius:50%;background:var(--prim);color:var(--prim-fg);font-size:12px;line-height:18px;text-align:center}',
    '.wc-gp-name{font-size:11px;line-height:1.2;text-align:center;overflow-wrap:anywhere}',
    '.wc-gp-plus{display:flex;align-items:center;justify-content:center;width:100%;max-width:96px;aspect-ratio:1;border-radius:50%;border:1px dashed var(--line-2);font-size:26px;color:var(--mut)}',
    '.wc-gp-own{font-size:11px;margin-top:4px}',
    // v1.9.8: the frame inspector's close, top right of the strip
    '.wc-diag{padding-right:32px}',
    '.wc-diag-x{position:absolute;top:2px;right:2px;width:24px;height:24px;padding:0;line-height:22px;font-size:16px}',
    // E4: a tile's name wraps under its picture rather than running into the next tile
    '.wc-tile{display:flex;flex-direction:column;align-items:center;gap:4px;padding:6px 4px;border-radius:var(--r);border:1px solid;cursor:pointer;font-size:11px;line-height:1.25;min-width:0;text-align:center;white-space:normal;overflow-wrap:break-word}',
    '.wc-grid2{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:6px}',
    '.wc-right{display:flex;flex-direction:column;min-height:0;height:100%}',
    // For the whole watch (change 7): rows like the layers', under the list
    '.st-foot:has(.wc-foot){display:block;padding:0}',
    '.wc-foot{display:flex;flex-direction:column}',
    '.wc-whole{display:flex;flex-direction:column;gap:2px;padding:10px 8px 8px;border-bottom:1px solid var(--line)}',
    '.wc-whole>.ui-label{padding:0 4px 4px}',
    '.wc-wrow{display:flex;align-items:center;gap:8px;width:100%;padding:5px 6px;border:1px solid transparent;border-radius:var(--r);background:none;color:var(--fg);text-align:left;cursor:pointer}',
    '.wc-wrow:hover{background:var(--hover)}.wc-wrow.on{background:var(--sel);box-shadow:inset 3px 0 0 var(--accent)}',
    '.wc-wnm{display:flex;flex-direction:column;min-width:0}.wc-wnm>b{font-weight:500}',
    '.wc-wnm>small{font-size:11px;color:var(--mut);white-space:normal;overflow-wrap:break-word}',
    '.wc-mech{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:4px 8px;padding:8px 12px}',
    // the switch keeps its words on one line where they fit; its note wraps under it instead
    '.wc-mech>.wc-switch{flex:0 1 auto;max-width:100%;flex-wrap:wrap;row-gap:2px}.wc-mech>.wc-switch>span{flex:0 1 auto;min-width:min-content}',
    '.wc-mech>.wc-switch>small{white-space:normal;overflow-wrap:break-word;min-width:0;text-align:left}',
    '.wc-mech>.wc-warn{flex:1 1 7em;min-width:0;text-align:right;overflow-wrap:break-word}',
  ].join('\n');
  if (typeof document !== 'undefined' && document.head && !document.getElementById('wc-css')) {
    var st = document.createElement('style'); st.id = 'wc-css'; st.textContent = CSS; document.head.appendChild(st);
  }

  /* ---- the dc runtime's DCLogic, as the class expects it: setState merges at once (as the
   * clock's suites' stub does), the panes draw again, and componentDidUpdate runs after ---- */
  var subs = [], ver = 0, scheduled = false;
  function notify() {
    ver++;
    if (scheduled) return;
    scheduled = true;
    Promise.resolve().then(function () { scheduled = false; subs.slice().forEach(function (f) { f(ver); }); });
  }
  function DCLogic(props) { this.props = props || {}; this.state = {}; }
  DCLogic.prototype.setState = function (p, cb) {
    Object.assign(this.state, typeof p === 'function' ? p(this.state) : p);
    notify();
    if (cb) Promise.resolve().then(cb);
  };
  DCLogic.prototype.forceUpdate = function () { notify(); };
  DCLogic.prototype.componentDidMount = function () {};
  DCLogic.prototype.componentDidUpdate = function () {};
  DCLogic.prototype.componentWillUnmount = function () {};
  DCLogic.prototype.renderVals = function () { return {}; };

  /* the class, hosted: the history, the library and the start are the host's; the class keeps the watch */
  var Base = root.ClockLogic(DCLogic);
  class Hosted extends Base {
    // a re-timed bake waits for the rebuilt movement 30 s, not the class's 2 minutes (a class
    // field is the instance's own, so it is set here rather than shadowed by an accessor)
    constructor(props) { super(props); this.REBAKE_SETTLE_MS = 30000; }
  }

  // lastKey: the watch the class holds; handedKey: the host's form of the one it was last handed
  // (a template's fields, before the class fills in its defaults): either is "already have it"
  var ctl = null, host = null, lastKey = null, handedKey = null, vals = null, valsVer = -1;
  // the class's values, once per change: four panes read them each draw
  function V() { if (valsVer !== ver || !vals) { vals = ctl.renderVals(); valsVer = ver; } return vals; }

  /* ---- the snapshot the host keeps: the watch, as the class's designContent holds it, with
   * the theme's name; uploads stay in the class (they are its art and sounds, not history) */
  function snap() {
    var s = ctl.state;
    var snd = ctl.sndDesign ? ctl.sndDesign() : null;
    return { name: ctl.themeName(), dial: s.dial, design: ctl.design(), cfg: ctl.cfg(), seeds: s.seeds,
      caseStyle: s.caseStyle, caseMetal: s.caseMetal, glassStyle: s.glassStyle, train: s.train, caseOpen: s.caseOpen, themeName: s.themeName,
      scratch: !!s.scratch, sounds: snd ? sndSnap(snd) : null, base: s.scratch ? 'blank' : s.dial };
  }
  // the sound design without its PCM; the file's ref only while the class still holds those very
  // uploads, and a fingerprint of them, so a new upload is a change the host sees (its live size,
  // its history, its unsent changes) even when the voice was already "upload"
  var upSig = function (up) {
    return Object.keys(up || {}).sort().map(function (k) { var u = up[k] || {}; return k + ':' + (u.name || '') + ':' + (u.pcm ? u.pcm.length : 0); }).join(',');
  };
  function sndSnap(snd) {
    var o = Object.assign({}, snd, { up: {}, upSig: upSig(snd.up) });
    delete o.upRef;
    Object.keys(ups).forEach(function (r) { if (ups[r] === snd.up) o.upRef = r; });
    return o;
  }
  // a snapshot's identity in one field order, whoever built it (the host stamps base, a
  // template builds its fields in its own order): the same watch is the same key
  var FIELDS = ['dial', 'design', 'cfg', 'seeds', 'caseStyle', 'caseMetal', 'glassStyle', 'train', 'caseOpen', 'themeName', 'scratch', 'sounds'];
  var keyOf = function (d) {
    try { return JSON.stringify(FIELDS.map(function (k) { return d[k] === undefined ? null : d[k]; })); } catch (e) { return String(Math.random()); }
  };
  // the theme's name is the host's (its top bar): the class bakes and files under themeName,
  // so the host's name is the class's typed one
  var nameOf = function (d) { return typeof d.name === 'string' && d.name.trim() ? d.name.trim() : d.themeName || ''; };
  // a file's sound uploads (PCM) stay out of the snapshots, as the class's own do: the file's
  // ride under a ref (sounds.upRef) the snapshot carries, so an opened design, and Undo back
  // to it, keeps them
  var ups = {}, upN = 0;
  // a file's sound uploads back into what the class holds: the clock's own reader, the ONE place
  // that decides what a stored sound is — its §3.1 file verbatim with the samples it decodes to
  // beside them, a pre-L0 design's samples encoded once into a file of their own, and bytes that do
  // not read keeping their name with no sound (clock-logic.js's soundEntry). Every form a file can
  // carry samples in — the Int16Array an editor holds, a plain array, the {"0": v, …} object
  // JSON.stringify makes of a typed array (read that as an object and every sample was silence:
  // Gold, 2026-11-08) — is the baker's soundPcm's business, not this file's.
  var upsOf = function (up) { return Base.soundEntries(up); };
  // the class's state from a snapshot (the watch only: selection and view are the class's)
  function stateOf(d) {
    var Ee = E();
    var o = { dial: d.dial, designs: Object.assign({}, ctl.state.designs), themeName: nameOf(d), scratch: !!d.scratch };
    o.designs[d.dial] = Ee.canonDesign(JSON.parse(JSON.stringify(d.design)));
    ['cfg', 'seeds', 'caseStyle', 'caseMetal', 'glassStyle', 'train', 'caseOpen'].forEach(function (k) { if (d[k] != null) o[k] = d[k]; });
    if (d.sounds) {
      // a snapshot's uploads come ONLY from that snapshot: its uploads, held under a ref the
      // snapshot names (an opened design, and Undo back to it — Gold, 2026-11-08); or, for a
      // snapshot that carries the fingerprint of the uploads it was made over, the very uploads the
      // class still holds whose signature equals it (Undo/Redo within one design, the case the old
      // `|| held` was written for). Anything else is no uploads: the uploads the class holds for
      // this dial may belong to the PREVIOUS document, and a new design never wears them (the
      // "dead chime": v1.9.11, the 2026-11-28 beta import carried someone else's chime into 340
      // designs, 3 across accounts).
      var held = ((ctl.state.sounds || {})[d.dial] || {}).up || {}, up = {};
      if (d.sounds.upRef && ups[d.sounds.upRef]) up = ups[d.sounds.upRef];
      else if (d.sounds.upSig && upSig(held) === d.sounds.upSig) up = held;
      o.sounds = Object.assign({}, ctl.state.sounds); o.sounds[d.dial] = Object.assign({}, d.sounds, { up: up });
      // the ref and the fingerprint are the snapshot's, never the class's: its files and bakes carry neither
      delete o.sounds[d.dial].upRef; delete o.sounds[d.dial].upSig;
    } else {
      // a template, From scratch and Start over carry no sound design: nothing rides in, and the
      // dial's stale uploads (a previous document's) go, so the class falls back to its own preset
      o.sounds = Object.assign({}, ctl.state.sounds); delete o.sounds[d.dial];
    }
    return o;
  }
  // a template, as designed (the clock's pick after From scratch: no author's light rides over)
  function templateSnap(id) {
    // E1/E2: the template through the 3 → 4 step, as the class reads it (its preset())
    var P = E().template(id), D4 = Base.migrateHandsOwn({ dial: id, design: P.design, cfg: {}, hands: P.hands, handFinish: P.handFinish }).design;
    return { name: P.name, dial: id, design: E().canonDesign(D4), cfg: Object.assign({}, P.cfg || {}),
      seeds: { spokes: 1, pinion: 1, center: 1, finish: 1, etching: 1 }, caseStyle: P.caseStyle || 'polished',
      caseMetal: P.caseMetal || 'auto', glassStyle: P.glassStyle || 'domed', train: P.train || 'classic', caseOpen: 221.5, themeName: '', scratch: false, sounds: null };
  }
  function scratchSnap() {
    var P = E().SCRATCH;
    return { name: 'Untitled', dial: 'scratch', design: E().canonDesign(JSON.parse(JSON.stringify(P.design || { comps: [], noDial: true }))), cfg: Object.assign({}, P.cfg),
      seeds: { spokes: 1, pinion: 1, center: 1, finish: 1, etching: 1 }, caseStyle: P.caseStyle, caseMetal: P.caseMetal,
      glassStyle: P.glassStyle, train: P.train, caseOpen: 221.5, themeName: '', scratch: true, sounds: null };
  }
  // the watch a snapshot draws, small: the class's thumbnail walk on the snapshot's state
  function pictureOf(d, px) {
    var st0 = ctl.state, Ee = E();
    try {
      ctl.state = Object.assign({}, st0, stateOf(d));
      var o = ctl.opts(), hd = ctl.handDef(), when = new Date(); when.setHours(10, 9, 36, 0);
      var mv = Ee.movement(o), gt = mv.render(0).gt, fc = Ee.face(Object.assign({}, o, { design: ctl.design(), hands: hd.style, handFinish: hd.finish }));
      var sc = document.createElement('canvas'); sc.width = sc.height = 466;
      Ee.compose(sc.getContext('2d'), mv, gt, fc, when, {});
      var c = document.createElement('canvas'); c.width = c.height = px; c.getContext('2d').drawImage(sc, 0, 0, px, px);
      return c;
    } finally { ctl.state = st0; ctl.primeStage(); }
  }

  /* ---- the controller: made once, when the host first draws a pane ---- */
  function ensure(c) {
    if (ctl) return ctl;
    host = c;
    ctl = new Hosted({});
    ctl.hostSay = hostSay;   // E3: what the class tells the author lands on the host's status line
    // the composer's mount, less what the host owns (the session's boot and the Edit door, the
    // calibration, the history's keys)
    ctl.__mount = (async function () {
      while (!root.WatchEngine || !root.DialRenderer || !root.DialRenderer._) await new Promise(function (r) { setTimeout(r, 50); });
      var fams = ['700 31px "Cormorant Garamond"', 'italic 600 30px "Cormorant Garamond"', '600 40px "IBM Plex Sans"', '500 21px "IBM Plex Sans"', 'italic 600 30px "IBM Plex Sans"'];
      try { await Promise.race([Promise.all(fams.map(function (f) { return document.fonts.load(f); })), new Promise(function (r) { setTimeout(r, 4000); })]); } catch (e) { /* fallback faces */ }
      /* The engine calls __assetDirty when a picture's bytes finish decoding. The class binds it
       * in its componentDidMount, which the hosted editor never runs (DCLogic's is a no-op), so
       * hosted it was never bound: a face built while a picture was still decoding -- the whole
       * dial, a picture hand -- was kept for good, its faceKey blind to the bytes arriving, and
       * the bake shipped the design's fallback look (Bronze, 2026-11-21: a cream face and blue
       * Dauphine hands for Brass and Steam). Bound here, as the class binds it. */
      root.__assetDirty = function () { if (ctl.ready) ctl.artDirty(); };
      ctl.ready = true;
      if (pending) { var p = pending; pending = null; adopt(p); }
      ctl.buildMovement(); ctl.startTimer(); notify();
      // The dc page ran componentDidUpdate after every render, and the ticker rendered every
      // frame; hosted, the panes draw only when the class's state changes, and a re-time or a
      // plan learned in a bake changes the movement's key without any. Then nothing rebuilt it:
      // the bank sat half-built (8 of 15 frames), the balance stopped and the readout said 4 fps
      // for Broad arrow's 15 (Gold, 2026-11-08). So the controller keeps the class's own loop.
      // Escape deselects (or cancels setting a guide from the art), as on the composer's own
      // page, which bound it in a mount the hosted editor does not run; Ctrl+Z is the host's now,
      // so only Escape is handed to the class (its own undo is the history the host replaced)
      if (typeof root.addEventListener === 'function')
        root.addEventListener('keydown', function (e) { if (e && e.key === 'Escape' && ctl.ready) ctl.onKey(e); });
      ctl.__pump = setInterval(function () {
        if (!ctl.ready) return;
        try { ctl.componentDidUpdate(); } catch (e) { /* the class says so on its status line */ }
        pushIfChanged();
      }, 100);
    })();
    return ctl;
  }
  var pending = null;
  // the host's design into the class (a template, an opened design, Undo, Reset, the first)
  function adopt(d) {
    if (!ctl || !ctl.ready) { pending = d; return; }
    var k = keyOf(d);
    if (k === lastKey || k === handedKey) {
      // the same watch, perhaps renamed: the name alone, with no rebuild and nothing pushed back
      if (nameOf(d) !== (ctl.state.themeName || '')) { ctl.setState({ themeName: nameOf(d) }); lastKey = keyOf(snap()); }
      return;
    }
    ctl.setState(Object.assign(stateOf(d), { sel: null, selKind: null }));
    ctl.faces = {}; if (ctl.buildMovement) ctl.buildMovement();
    lastKey = keyOf(snap()); handedKey = k;
  }
  // after each draw: what the class changed itself goes to the host
  function pushIfChanged() {
    if (!ctl || !ctl.ready || !host) return;
    var d = snap(), k = keyOf(d);
    if (k === lastKey) return;
    lastKey = k; handedKey = null;
    host.push(d);
  }

  /* a pane: draws again on every change of the class, and runs its componentDidUpdate once */
  function useCtl(c) {
    ensure(c); host = c;
    var t = R.useState(0), set = t[1];
    R.useEffect(function () { var f = function () { set(function (n) { return n + 1; }); }; subs.push(f); return function () { subs.splice(subs.indexOf(f), 1); }; }, []);
    return V();
  }
  var didVer = -1;
  function afterDraw() {
    if (!ctl || !ctl.ready || didVer === ver) return;
    didVer = ver;
    try { ctl.componentDidUpdate(); } catch (e) { /* the class says so on its status line */ }
    pushIfChanged();
  }

  /* the step: the host's bar and the class's own walk agree. The host's step is handed to the
   * class; a step the class takes itself (a part picked on the dial) is handed to the host */
  function useStep(c, Rv) {
    R.useEffect(function () {
      if (!ctl || !ctl.ready || c.step === 'start' || c.step === 'render') return;
      var at = ctl.stepNow()[0];
      if (at !== c.step && ctl.__hostStep !== c.step) { ctl.__hostStep = c.step; ctl.goStep(c.step); }
      else if (at !== c.step && ctl.__hostStep === c.step) { ctl.__hostStep = at; c.goStep(at); }
    });
  }

  /* ---- the panes ---- */
  /* N1 (v1.9.4): Render has no Go to menu to leave it by. The Right pane (and its step sync) is
   * not drawn while Render is open, so the list carries the way out: a pick in it (the host counts
   * them, c.leftPick) takes the host to the step the class is on after that pick. */
  function useLeaveRender(c) {
    R.useEffect(function () {
      if (!ctl || !ctl.ready || c.step !== 'render' || !c.leftPick || c.leftPick === ctl.__leftPick) return;
      ctl.__leftPick = c.leftPick; var to = ctl.stepNow()[0]; ctl.__hostStep = to; c.goStep(to);
    });
  }
  // the opened catalogue brings itself into the list's view, under its button
  function addSeen(el) { var b = el && el.parentNode && el.parentNode.previousSibling; if (b && b.scrollIntoView) b.scrollIntoView({ block: 'start' }); }
  function Left(c) {
    var Rv = useCtl(c); R.useEffect(afterDraw); useLeaveRender(c);
    var L = ctl.studioVals(Rv).studioLayers || {};
    // N2 (owner, 2026-11-26): parts are added from the left: Add a part opens the catalogue here,
    // directly under its button; picking one adds it and selects it, and the right shows it
    if (L.add) L = Object.assign({}, L, { add: Object.assign({}, L.add, { body: h('div', { className: 'wc-cards wc-addcards', ref: addSeen }, list(Rv.catOpts).map(function (a, i) {
      var card = h('button', { key: i, className: 'wc-card', onClick: a.go, title: a.tip, style: { opacity: a.op, cursor: a.cursor } }, h('b', null, a.label, a.tag ? h('small', { className: 'st-etag' }, a.tag) : null), h('span', null, a.blurb));
      // the Watchmaker parts, after the everyday ones, under their own head
      return a.group ? h(R.Fragment, { key: i }, h('div', { className: 'wc-sec' }, a.group), card) : card;
    })) }) });
    // change 7 (clock-bench-phase1 §5.2): under the list, For the whole watch, the settings that
    // are no layer; then the Mechanical switch
    // K2 (v1.9.4): the host's Start over… door at the head of the list, as every app's has; N1:
    // and its Render row at the foot, now that no Go to menu reaches the Render pane
    // v1916-editors: the kit's wrapping list (owner rule: nothing cut at any width from 800 px)
    return h(S.Layers, Object.assign({}, L, { start: c.startOver || null, render: c.render || null, wrap: true }),
      h('div', { className: 'wc-foot' },
        list(Rv.wholeOpts).length ? h('section', { className: 'wc-whole', 'aria-label': CW('clock.whole-watch') },
          h('div', { className: 'ui-label' }, CW('clock.whole-watch')),
          list(Rv.wholeOpts).map(function (w) {
            return h('button', { key: w.tab, type: 'button', className: cx('wc-wrow', w.on ? 'on' : ''), 'aria-pressed': w.on ? 'true' : 'false', onClick: w.pick, title: w.note },
              h('span', { className: 'st-ic', 'aria-hidden': 'true' }, w.icon), h('span', { className: 'wc-wnm' }, h('b', null, w.label), h('small', null, w.note)));
          })) : null,
        h('div', { className: 'wc-mech' },
          h('button', { className: cx('wc-switch', Rv.mechCls), onClick: Rv.toggleMech, title: CW('clock.mechanical-warn-when-the-stack-could') },
            h('i', null), h('span', null, CW('clock.mechanical')), Rv.mechTag ? h('small', { className: 'st-etag' }, Rv.mechTag) : null),
          h('span', { className: 'wc-warn' }, Rv.warnCount))));
  }
  function Stage(c) {
    var Rv = useCtl(c); R.useEffect(afterDraw);
    return h('canvas', { ref: ctl.mainRef, width: 466, height: 466, onPointerDown: Rv.onDown, onPointerMove: Rv.onMove, onPointerUp: Rv.onUp, onPointerCancel: Rv.onUp,
      style: { width: c.size + 'px', height: c.size + 'px', cursor: Rv.cursor } });
  }
  function Overlay(c) {
    var Rv = useCtl(c);
    if (!Rv.diagOpen) return null;
    // v1.9.8: the strip closes by its x, by Escape while focus is in it, or by the toggle (⌗)
    return h('div', { className: 'st-diag wc-diag', role: 'region', 'aria-label': CW('clock.diagnostics'),
        onKeyDown: function (e) { if (e && e.key === 'Escape' && Rv.closeDiag) { if (e.stopPropagation) e.stopPropagation(); Rv.closeDiag(); } } },
      h('button', { type: 'button', className: 'ui-ghost wc-diag-x', onClick: Rv.closeDiag, 'aria-label': Rv.closeDiagLabel, title: Rv.closeDiagLabel }, '\u00d7'),
      h('div', { className: 'ui-mono ui-mut' }, Rv.metaLabel),
      h('div', { style: { display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap', justifyContent: 'center' } },
        h('span', { className: 'ui-mono', style: { minWidth: '110px' } }, Rv.frameLabel),
        h('button', { onClick: Rv.prev, title: CW('clock.previous-bank-frame') }, '←'),
        h('button', { onClick: Rv.next, title: CW('clock.next-bank-frame') }, '→'),
        h('button', { onClick: Rv.toggleSlow, title: CW('clock.play-at-a-fifth-of-the-pace') }, Rv.slowLabel)),
      h('div', { className: 'ui-mono ui-mut', style: { fontSize: '11px', textAlign: 'center' } }, Rv.seamText));
  }
  function Tool(c) {
    var Rv = useCtl(c), T = ctl.studioVals(Rv).studioTool || {}, g = Rv.g || {};
    // the preview's controls are the kit's (v1916-editors K1): one page, so no page switcher
    return h(R.Fragment, null,
      h(S.PreviewControls, { play: T.play || null, time: T.time || null, render: T.render || null, renderLabel: CW('clock.render'),
        wipe: T.wipe ? { value: T.wipe.value, on: T.wipe.on, title: CW('clock.where-the-split-sits') } : null }),
      h('button', { className: cx('ui-ghost', g.cls), onClick: Rv.pickGuide, title: CW('clock.label-the-alignment-guide-auto-shows', { label: g.label || CW('clock.guide') }) }, '⌖'),
      h('button', { className: cx('ui-ghost', Rv.diagCls), onClick: Rv.toggleDiag, 'aria-pressed': Rv.diagOpen ? 'true' : 'false',
        'aria-label': Rv.diagLabel, title: CW('clock.diagnostics-frame-stepping-the-seam') }, '⌗'));
  }
  function tiles(opts, sz) {
    return h('div', { className: 'wc-tiles' }, list(opts).map(function (t, i) {
      return h('div', { key: i, className: 'wc-tile', onClick: t.pick, title: t.label || t.name || undefined, style: { borderColor: t.bd, background: t.bg, color: t.fg } },
        h('canvas', { ref: t.ref, width: sz, height: sz, style: { display: 'block', width: '100%', height: 'auto', borderRadius: '50%' } }), t.label || t.name || '');
    }));
  }
  /* v1.9.8 (owner 2026-11-28): one Glass picker. Two radio groups in one grid: the crystal, then
   * what lies in the glass (No photo, the stock, Your own picture last), every tile the real
   * result, the crystal and the photo each marked (a ring and a check). Arrow keys move the choice
   * inside a group; Your own picture is chosen with Enter, Space or a click, which opens this
   * computer's file chooser or Your library, as the host offers. */
  function GlassPick(p) {
    var gp = p.gp || {}, libS = R.useState(false), fileRef = R.useRef ? R.useRef(null) : { current: null };
    var files = S && S.hostFiles ? S.hostFiles() : true, lib = S && S.hostLibrary ? S.hostLibrary() : false;
    var ownOf = function (o) {
      if (files && fileRef.current && typeof fileRef.current.click === 'function') fileRef.current.click();
      else if (lib) libS[1](true);
    };
    var choose = function (o) { if (o.own) ownOf(o); else if (o.pick) o.pick(); };
    var group = function (g, gi) {
      var opts = list(g && g.opts), cur = 0;
      opts.forEach(function (o, i) { if (o.on) cur = i; });
      var keys = function (e) {
        var k = e && e.key, step = k === 'ArrowRight' || k === 'ArrowDown' ? 1 : k === 'ArrowLeft' || k === 'ArrowUp' ? -1 : 0;
        var go = k === 'Home' ? 0 : k === 'End' ? opts.length - 1 : step ? (cur + step + opts.length) % opts.length : -1;
        if (go < 0 || !opts.length) return;
        if (e.preventDefault) e.preventDefault();
        var t = opts[go], btn = e.currentTarget && e.currentTarget.querySelectorAll ? e.currentTarget.querySelectorAll('[role="radio"]')[go] : null;
        if (btn && btn.focus) btn.focus();
        if (!t.own && t.pick) t.pick();          // a crystal or a photo follows the focus; your own waits for a press
      };
      return h(R.Fragment, { key: 'g' + gi },
        h('div', { className: 'wc-gp-cap', id: 'wc-gp-' + gi }, g.label),
        h('div', { className: 'wc-gp-row', role: 'radiogroup', 'aria-labelledby': 'wc-gp-' + gi, onKeyDown: keys },
          opts.map(function (o, i) {
            return h('button', { key: o.key, type: 'button', role: 'radio', 'aria-checked': o.on ? 'true' : 'false', tabIndex: i === cur ? 0 : -1,
                className: cx('wc-gp-tile', o.on && 'on', o.own && !o.has && 'add'), title: o.own ? (o.name ? o.label + ': ' + o.name : o.tip || o.label) : o.label,
                onClick: function () { choose(o); } },
              o.own && !o.has ? h('span', { className: 'wc-gp-plus', 'aria-hidden': 'true' }, '+')
                : h('canvas', { ref: o.ref, width: 96, height: 96, 'aria-hidden': 'true' }),
              o.on ? h('span', { className: 'wc-gp-check', 'aria-hidden': 'true' }, '\u2713') : null,
              h('span', { className: 'wc-gp-name' }, o.label));
          })));
    };
    var ownT = list(gp.photo && gp.photo.opts).filter(function (o) { return o.own; })[0];
    return h('div', { className: 'wc-gp', role: 'group', 'aria-label': gp.label },
      h('div', { className: 'wc-sec first' }, gp.label),
      group(gp.crystal, 0), group(gp.photo, 1),
      ownT && ownT.name ? h('div', { className: 'wc-gp-own ui-mut' }, ownT.name) : null,
      ownT && files ? h('input', { ref: fileRef, type: 'file', accept: ownT.accept, onChange: ownT.onFile, hidden: true, tabIndex: -1, 'aria-hidden': 'true' }) : null,
      ownT && lib && libS[0] ? h(S.LibraryPicker, { open: true, kind: ownT.kind, accept: ownT.accept,
        onPick: function (pk) { libS[1](false); ownT.lib(pk); }, onClose: function () { libS[1](false); } }) : null);
  }
  function Right(c) {
    // the host's palette (Your colours), read by the class's colour rows (its fieldKit)
    if (ctl) ctl.palette = c.palette || null;
    var Rv = useCtl(c); R.useEffect(afterDraw); useStep(c, Rv);
    var F = ctl.studioVals(Rv).studioFields || { fields: [] };
    return h('div', { className: 'wc-right' },
      h('div', { className: 'wc-ihead' },
        h('div', { className: 'ui-label' }, Rv.inspKind),
        h('div', { className: 'wc-ititle' }, h('span', null, Rv.inspTitle),
          h('span', { className: 'wc-iacts' },
            Rv.hasTabReset ? h('button', { className: 'ui-ghost wc-sm', onClick: Rv.tabReset, title: Rv.tabResetLabel }, CW('clock.reset')) : null,
            Rv.hasSelAny ? h('button', { className: 'ui-ghost wc-sm', onClick: Rv.clearSel, title: Rv.clearLabel, style: { opacity: Rv.clearOp } }, '✕') : null)),
        // nav 'list': the list and For the whole watch reach every pane, so no sub-tabs
        Rv.hasSubs && app.nav !== 'list' ? h('div', { className: 'ui-seg wc-subs' }, list(Rv.subOpts).map(function (t, i) { return h('button', { key: i, className: t.cls, onClick: t.pick }, t.label); })) : null),
      h('div', { className: 'wc-ibody', ref: ctl.paneRef },
        Rv.isMove ? h('div', { className: 'wc-cards', style: { paddingTop: '6px' } }, list(Rv.trainOpts).map(function (t, i) {
          return h('button', { key: i, className: 'wc-card', onClick: t.pick, title: t.blurb, style: { background: t.bg, borderColor: t.bd, color: t.fg } }, h('b', null, t.name), h('span', null, t.short));
        })) : null,
        // E5: Case and Glass are panes of their own, each with its own tiles
        Rv.isCase ? h(R.Fragment, null, h('div', { className: 'wc-sec first' }, CW('clock.case')), tiles(Rv.caseOpts, 112)) : null,
        Rv.isGlass ? (Rv.glassPick ? h(GlassPick, { gp: Rv.glassPick }) : h(R.Fragment, null, h('div', { className: 'wc-sec first' }, CW('layer.glass')), tiles(Rv.glassOpts, 112))) : null,
        h(S.Fields, F)),
      Rv.hasDel ? h('div', { className: 'wc-ifoot' }, h('button', { className: 'ui-danger', onClick: Rv.delSel }, CW('clock.remove-dellabel', { dellabel: Rv.delLabel }))) : null);
  }

  /* ---- Your colours (clock-yes-items-design §5): every colour row the clock offers has an
   * address over the host's snapshot, read and written here, so a slot's change reaches a field
   * whose pane is closed. comp:<id>/<field> (a part's or a hand's own colour; outline, glow and
   * scale/<field> inside it; a hand's lume and shadow, E1), dial/<field> (the design's). An address
   * whose part is gone answers undefined, and its link is dropped. ---- */
  var ART = ['wd', 'sf', 'mk', 'bg'];
  var COMP_F = /^comp:([A-Za-z0-9_-]{1,32})\/(color|outline|lume|shadow|glow|wbg|wink|accent|moonColor|moonColor2|moonBg|bg|discColor|textColor|scale\/(?:color|rim|color12|colorQ|glow))$/;
  var DIAL_F = /^dial\/(color|overlay|bezelInk|(?:wd|sf|mk|bg)(?:Key|FinishColor|FinishKey))$/;
  // a picture's adjustments (Y3): its colourise colour and its wash's two ends, inside <p>Adj
  var ADJ_F = /^dial\/(wd|sf|mk|bg)Adj(Tint|From|To)$/;
  var str = function (v) { return v == null ? '' : String(v); };
  function colourAt(d, addr) {
    var de = d && d.design, m = COMP_F.exec(String(addr || ''));
    if (m) {
      var c = de && list(de.comps).filter(function (q) { return String(q.id) === m[1]; })[0];
      if (!c) return undefined;
      if (m[2] === 'outline') return c.outline ? str(c.outline.color) : undefined;
      if (m[2] === 'shadow') return c.type === 'hand' ? str((c.shadow || {}).color) : undefined;
      if (m[2] === 'lume') return c.type === 'hand' ? str(c.lume || 'none') : undefined;
      if (m[2] === 'glow') return c.glow ? str(c.glow.color) : 'none';
      if (m[2] === 'scale/glow') return c.scale ? (c.scale.glow ? str(c.scale.glow.color) : 'none') : undefined;
      if (m[2].indexOf('scale/') === 0) return c.scale ? str(c.scale[m[2].slice(6)]) : undefined;
      return str(c[m[2]]);
    }
    m = ADJ_F.exec(String(addr || ''));
    if (m) {
      if (!de) return undefined;
      var ad = de[m[1] + 'Adj'] || {};
      if (m[2] === 'Tint') return ad.tint ? str(ad.tint.color) : 'none';
      if (m[2] === 'From') return ad.grad ? str(ad.grad.from) : 'none';
      return ad.grad && ad.grad.from ? str(ad.grad.to || 'none') : undefined;   // the wash's far end, once it has a near one
    }
    m = DIAL_F.exec(String(addr || ''));
    if (m) return !de ? undefined : m[1] === 'overlay' ? E().overlayOf(de) : str(de[m[1]]);
    return undefined;
  }
  function setColour(d, addr, hex) {
    if (colourAt(d, addr) === undefined || !/^#[0-9a-f]{6}$/i.test(String(hex || ''))) return d;
    var n = JSON.parse(JSON.stringify(d)), m = COMP_F.exec(addr);
    if (m) {
      var c = n.design.comps.filter(function (q) { return String(q.id) === m[1]; })[0];
      if (m[2] === 'outline') c.outline = Object.assign({}, c.outline, { color: hex });
      else if (m[2] === 'shadow') c.shadow = Object.assign({ dist: 1, blur: 1, op: 1 }, c.shadow, { color: hex });
      else if (m[2] === 'glow') c.glow = Object.assign({ color: hex, blur: 3 }, c.glow || {}, { color: hex });
      else if (m[2] === 'scale/glow') c.scale.glow = Object.assign({ color: hex, blur: 3, opacity: 0.8 }, c.scale.glow || {}, { color: hex });
      else if (m[2].indexOf('scale/') === 0) c.scale[m[2].slice(6)] = hex;
      else c[m[2]] = hex;
      return n;
    }
    m = ADJ_F.exec(addr);
    if (m) {
      var ad = Object.assign({}, n.design[m[1] + 'Adj']);
      if (m[2] === 'Tint') ad.tint = Object.assign({}, ad.tint, { color: hex });
      else ad.grad = Object.assign({}, ad.grad, m[2] === 'From' ? { from: hex } : { to: hex });
      n.design[m[1] + 'Adj'] = ad;
      return n;
    }
    m = DIAL_F.exec(addr);
    if (m) n.design[m[1]] = hex;
    return n;
  }
  /* the six roles (owner, 2026-11-22; Zion may rename them in the words), over every colour
   * address but the pictures' see-through and key colours: those say which pixels of a picture go
   * clear, not how anything is coloured, so recolouring never touches them */
  var ROLE_NAMES = function () {
    return [['dial', CW('clock.role-dial')], ['print', CW('clock.role-print')], ['hands', CW('clock.role-hands')],
      ['accent', CW('clock.role-accent')], ['lume', CW('clock.role-lume')], ['case', CW('clock.role-case')]];
  };
  var SCALE_F = [['color', 'print', 'clock.colour'], ['rim', 'print', 'clock.plot-rim'], ['color12', 'print', 'clock.12-colour'], ['colorQ', 'print', 'clock.quarters-colour']];
  function colourRoles(d) {
    var de = (d && d.design) || {}, comps = list(de.comps), out = [];
    var name = function (c) { try { return root.OrbStack && root.OrbStack.partName ? root.OrbStack.partName(c, comps, E()) : String(c.name || c.type); } catch (e) { return String(c.name || c.type); } };
    var add = function (addr, role, label) { out.push({ addr: addr, role: role, label: label }); };
    comps.forEach(function (c) {
      var at = 'comp:' + c.id + '/', nm = name(c), lab = function (k) { return CW('clock.part-field', { part: nm, field: CW(k) }); };
      if (c.type === 'hand') {
        add(at + 'color', c.shows === 'second' ? 'accent' : 'hands', lab('clock.colour'));
        if (c.outline) add(at + 'outline', 'hands', lab('clock.outline-colour'));
        // E1: the hand's own lume and shadow colour (the lume once it has one)
        if (/^#[0-9a-f]{6}$/i.test(String(c.lume || ''))) add(at + 'lume', 'lume', lab('clock.lume'));
        if (!(c.shadow && c.shadow.off)) add(at + 'shadow', 'hands', lab('clock.shadow-tint'));
        if (c.scale && c.scale.style && c.scale.style !== 'none') SCALE_F.forEach(function (f) {
          var plots = /^(plots|framed|noir)$/.test(c.scale.style);
          if (f[0] === 'rim' && !plots) return;
          add(at + 'scale/' + f[0], f[0] === 'color' && plots ? 'lume' : f[1], CW('clock.part-field', { part: nm, field: CW('clock.scale') + ' · ' + CW(f[2]) }));
        });
        if (c.scale && c.scale.glow) add(at + 'scale/glow', 'lume', CW('clock.part-field', { part: nm, field: CW('clock.scale') + ' · ' + CW('clock.glow-colour') }));
        return;
      }
      if (c.type === 'index') add(at + 'color', 'accent', lab('clock.colour'));
      else if (c.type === 'subdial') add(at + 'color', 'dial', lab('clock.colour'));
      else if (c.type === 'wheel') { add(at + 'wbg', 'dial', lab('clock.disc-colour')); add(at + 'wink', 'print', lab('clock.figures')); add(at + 'accent', 'accent', lab('clock.accent')); }
      else if (c.type === 'moon') { var neon = c.style === 'neon'; add(at + 'moonColor', neon ? 'lume' : 'print', lab(neon ? 'clock.glow-colour' : 'clock.moon-colour')); add(at + 'moonColor2', neon ? 'lume' : 'print', lab(neon ? 'clock.fade-colour' : 'clock.ring-colour')); add(at + 'moonBg', 'dial', lab('clock.background')); }
      else if (c.type === 'window') { add(at + 'discColor', 'dial', lab('clock.background')); add(at + 'textColor', 'print', lab('clock.text-colour')); add(at + 'glow', 'lume', lab('clock.glow')); }
      else if (c.type === 'flare') { add(at + 'color', 'print', lab('clock.colour')); add(at + 'bg', 'accent', lab(c.icon === 'arctext' ? 'clock.band' : 'clock.background')); if (c.icon === 'datetext') add(at + 'glow', 'lume', lab('clock.glow')); }
    });
    var dl = CW('layer.dial');
    add('dial/color', 'dial', CW('clock.part-field', { part: dl, field: CW('clock.colour') }));
    ART.forEach(function (p) { if (de[p + 'FinishBlend'] && de[p + 'FinishBlend'] !== 'off') add('dial/' + p + 'FinishColor', 'dial', CW('clock.part-field', { part: dl, field: CW('clock.blend-colour') })); });
    // a picture's colourise and wash colours, once set (Y3): they colour the picture, so the dial's
    ART.forEach(function (p) {
      var ad = de[p + 'Adj'] || {};
      if (ad.tint && ad.tint.color) add('dial/' + p + 'AdjTint', 'dial', CW('clock.part-field', { part: dl, field: CW('clock.colourise') }));
      if (ad.grad && ad.grad.from) add('dial/' + p + 'AdjFrom', 'dial', CW('clock.part-field', { part: dl, field: CW('clock.gradient-from') }));
      if (ad.grad && ad.grad.from && ad.grad.to) add('dial/' + p + 'AdjTo', 'dial', CW('clock.part-field', { part: dl, field: CW('clock.gradient-to') }));
    });
    add('dial/overlay', 'accent', CW('clock.the-os-s-overlay'));
    if (de.bezelInk != null || (d && E().BEZEL && E().BEZEL[d.caseStyle]) || (d && d.caseStyle === 'insert')) add('dial/bezelInk', 'case', CW('clock.insert-colour'));
    return out;
  }
  // the seed (§5): the dial colour, the print colour, the hand colour, the accent, the lume
  function paletteSeed(d) {
    var Ee = E(), de = (d && d.design) || {}, hex = function (v) { return /^#[0-9a-f]{6}$/i.test(String(v || '')) ? String(v) : null; };
    // a colour the design does not set is seeded from the engine's own dial colours (its data)
    var DC = Ee.DIAL_COLORS, dc = function (k) { return DC[k][0]; };
    var dial = hex(de.color) || (DC[de.color] ? dc(de.color) : dc('cream'));
    var hands = list(de.comps).filter(function (c) { return c.type === 'hand'; });
    var print = null, hand = null;
    hands.forEach(function (c) { if (!print && c.scale) print = hex(c.scale.color); if (!hand && c.shows !== 'second') hand = hex(c.color); });
    return [{ name: CW('clock.role-dial'), hex: dial, role: 'dial' }, { name: CW('clock.role-print'), hex: print || dc('black'), role: 'print' },
      { name: CW('clock.role-hands'), hex: hand || dc('charcoal'), role: 'hands' }, { name: CW('clock.role-accent'), hex: Ee.overlayOf(de), role: 'accent' },
      { name: CW('clock.role-lume'), hex: hands.map(function (c) { return hex(c.lume); }).filter(Boolean)[0] || dc('mint'), role: 'lume' }];
  }

  /* The Panel layers of the watch the class holds, at a posed time and a gear step, as the
   * class's own drawPanel builds them: forced to Panel, nothing hidden, and the bake's face
   * rather than the stage's eye (D43 P5d.3d), so parts the author switched off for a look still
   * wear their pixels. The strip recorder (theme@1/motion) draws each frame through these. */
  function panelLayers(date, gearStep) {
    var Ee = E(), bk = root.GorbBake;
    if (!Ee || !Ee.composeLayers || !bk || !bk.panelPlate || !ctl || !ctl.base) return null;
    var fc = ctl.face();
    if (!fc) return null;
    var n = (ctl.gt || []).length, gt = n ? ctl.gt[Math.abs(gearStep | 0) % n] : null;
    if (!gt) gt = (ctl.gt || []).filter(Boolean)[0];
    if (!gt) return null;
    var L = Ee.composeLayers(ctl.base, gt, fc, date, {});
    /* balanced on the pixels read, as the bake balances them (wbPix); the live band bottom
     * first, hand runs as truncated sprites, lifted faces as still rows (D43 P4b) */
    var px = function (cv) { return ctl.wbPix(cv.getContext('2d').getImageData(0, 0, 466, 466).data); };
    return {
      under: px(L.under), keep: ctl.plainWheelMask(fc, date),
      live: (L.live && L.live.length ? L.live : [{ canvas: L.hands, still: false }]).map(function (l) { return { px: px(l.canvas), still: !!l.still }; }),
      top: px(L.top),
    };
  }

  /* ---- what the host asks of the clock ---- */
  var presets = function () { return root.WatchEngine ? Object.keys(root.WatchEngine.PRESETS) : []; };
  // the host's status line (setup's say): the class's own status is not drawn by the hosted page
  var hostSay = null;
  var app = {
    setup: function (o) { hostSay = o && typeof o.say === 'function' ? o.say : null; if (ctl) ctl.hostSay = hostSay; },
    slug: 'clock', title: CW('clock.clock'), schema: 6,
    // the very functions the class's own session walks (clock-logic.js): the hub's editor and an
    // .orbdesign opened in the clock agree on what each step means (L0's sound files; hand-gen's
    // identity step, schema 3 holding the hands' own colour, outline and shape; v1.9.4's step,
    // schema 4: every hand its own look and shadow, every sub-dial its own drop; v1.9.5's step,
    // schema 5: the glass overlay and CRT lines as Orb Studio drew them; v1.9.9's step, schema 6:
    // the stock glass photos become the looks drawn in code)
    migrate: { 1: Base.migrateSoundFiles, 2: Base.migrateHandGen, 3: Base.migrateHandsOwn, 4: Base.migrateGlassOverlay, 5: Base.migrateGlassDrawn },
    check: function (d) { return d && d.design && Array.isArray(d.design.comps) && root.WatchEngine && (d.scratch || root.WatchEngine.template(d.dial)) ? null : CW('clock.that-design-has-no-watch-in-it'); },
    blank: { note: CW('clock.nothing-yet-no-dial-hands-case-or'), make: scratchSnap },
    // the template table (spec §4.4): names, notes and the recommended start, Zion's words
    // per locale. A preset with no entry falls back to the engine's own name and blurb.
    get templates() {
      var tab = ((root.OrbData || {})['templates:clock@en'] || {}).names || {};
      return presets().map(function (id) {
        var P = root.WatchEngine.template(id), w = tab[id] || {}, unt = w.untitled;
        return { key: id, name: w.name || P.name,
          note: w.note || String(P.blurb || '').split(/ · |[.;:—]/).slice(0, 2).join(' · ').trim(),
          make: function () { var d = templateSnap(id); if (unt) d.name = unt; return d; } };
      });
    },
    // the start sheet's recommended card (spec §3.2): the plain clock
    get recommend() { return ((root.OrbData || {})['templates:clock@en'] || {}).recommend || undefined; },
    start: 'plain',
    picture: async function (d, px) { if (!ctl || !ctl.ready) await new Promise(function (r) { setTimeout(r, 300); }); return pictureOf(d, px); },
    steps: [['movement', CW('clock.movement')], ['dial', CW('layer.dial')], ['parts', CW('clock.parts')], ['finish', CW('clock.finish')]],
    // a design just chosen or opened lands on its Dial, the watch as it looks (host@1 land, v1.9.7);
    // one with no dial (Start with an empty case) on its Movement, which is all it has
    land: function (d) { return d && d.design && d.design.noDial ? 'movement' : 'dial'; },
    // change 7: the layer list, Add a part and For the whole watch reach every pane; the steps are a Go to menu
    nav: 'list',
    adopt: adopt,
    // the clock's files: designContent's own shape, both ways
    toDoc: async function (d, withArt) {
      var doc = await ctl.designContent(withArt);
      if (doc.sounds) { doc.sounds = Object.assign({}, doc.sounds); delete doc.sounds.upRef; delete doc.sounds.upSig; }
      return doc;
    },
    fromDoc: function (doc) {
      if (!doc || !doc.design || !Array.isArray(doc.design.comps)) return null;
      var Ee = root.WatchEngine, T0 = Ee && Ee.template(doc.dial);
      if (Ee && doc.assets) Ee.assetRestore(doc.assets);
      // v1.9.5: the author's own fonts, before the design is read (its serializer keeps only faces it knows)
      if (Ee && doc.fonts && Ee.ownFontRestore) Ee.ownFontRestore(doc.fonts);
      var up = doc.sounds && doc.sounds.up && upsOf(doc.sounds.up), ref = null;
      if (up && Object.keys(up).length) { ref = 'up' + (++upN); ups[ref] = up; }
      return { name: doc.themeName || (T0 ? T0.name : 'Untitled'), dial: doc.dial, design: doc.design, cfg: doc.cfg || {}, seeds: doc.seeds,
        caseStyle: doc.caseStyle, caseMetal: doc.caseMetal, glassStyle: doc.glassStyle, train: doc.train, caseOpen: doc.caseOpen, themeName: doc.themeName || '',
        scratch: doc.dial === 'scratch', sounds: doc.sounds ? Object.assign({}, doc.sounds, { up: {}, upSig: upSig(up) }, ref ? { upRef: ref } : {}) : null, base: doc.dial };
    },
    // the bake: the composer's own walk on the watch the host holds (adopted first)
    bake: async function (d, o) {
      // Rebake all bakes at boot, before any pane has drawn and made the controller
      if (!ctl) ensure(host);
      await ctl.__mount;
      // The class rebuilds its movement only from componentDidUpdate, which the hosted editor runs
      // when a pane draws; a bake must not wait on the page drawing (play paused, nothing changing:
      // Gold 2026-11-08, a re-timed bank stuck at 8 of 15 frames). So the bake drives it itself, as
      // the shelf's driver page does (bank3-drive.html), from the hand-over to the bytes.
      var pump = setInterval(function () { try { ctl.componentDidUpdate(); } catch (e) { /* the bake says */ } }, 40);
      try {
        // the watch the host holds; a hand-over that rebuilds the movement is waited out
        var was = lastKey + '|' + handedKey; adopt(d);
        if (lastKey + '|' + handedKey !== was) await new Promise(function (r) { setTimeout(r, 300); });
        // a picture the design names that is still decoding (an opened design's art is decoded
        // after it is applied, and a 1024 px hand is re-encoded once more) is waited for: its
        // arrival rebuilds the face through __assetDirty. One that never decodes stays lost, and
        // the bake refuses it by name (artLost3)
        var Ee = E(), ta = Date.now();
        while (Date.now() - ta < root.ClockHost.ART_WAIT_MS) {
          var fa = ctl.face(), lost = (fa && fa.artLost) || [];
          if (!lost.some(function (l) { var a = Ee.assetGet(l.id); return a && !a.missing && !a.el; })) break;
          await new Promise(function (r) { setTimeout(r, 100); });
        }
        // the movement must be drawn before it is baked; it draws only while the window is
        // visible, so a wait is said, and one with no new frame in STALL_MS gives up in words
        var say = (o && o.say) || function () {}, t0 = Date.now(), moved = t0, seen = -1, told = '';
        while (!ctl.settled3() || ctl.rendering) {
          var n = (ctl.gt || []).filter(Boolean).length, of = ctl.B || 0;
          if (n !== seen) { seen = n; moved = Date.now(); }
          if (Date.now() - t0 > root.ClockHost.SAY_AFTER_MS) {
            var line = CW('clock.waiting-for-the-movement-to-finish', { n: n, of: of });
            if (line !== told) { told = line; say(line); }
          }
          if (Date.now() - moved > root.ClockHost.STALL_MS)
            throw clockRefusal('clock.the-movement-stopped-drawing-at-n-of', { n: n, of: of }, 'the movement stopped drawing at ' + n + ' of ' + of + ' frames \u2014 if this window is hidden or minimised, bring it to the front and press again');
          await new Promise(function (r) { setTimeout(r, 250); });
        }
        ctl._quietBake = true; ctl._quietLast = ''; ctl._bakedBytes = null;
        try { await ctl._export3Body({ send: 'bytes' }); } finally { ctl._quietBake = false; }
        var bytes = ctl._bakedBytes; ctl._bakedBytes = null;
        // the class's own refusal line, already in words, carried as the refusal's sentence
        if (!bytes) { var said = String(ctl._quietLast || CW('clock.the-bake-did-not-finish')).replace(/^Not baked: /, ''); throw clockRefusal('clock.bake-refused', { why: said }, said); }
        return { bytes: bytes };
      } finally { clearInterval(pump); }
    },
    /* C-1 (motion-design.md §5): the motion strips of the watch the host holds, recorded off the
     * same settled movement the bake was made from. It never throws and never rejects: null is
     * both "nothing recorded" and the answer an editor with no recorder always gives, and the
     * save, the bake and the still picture go on exactly as they did without it. */
    motion: async function () {
      var recorder = root.OrbTheme && root.OrbTheme.stripRecorder;
      try {
        // Rebake all records at boot, before any pane has drawn and made the controller (as bake does)
        if (!ctl) ensure(host);
        if (typeof recorder !== 'function') return null;   // an older release: no recorder loaded
        await ctl.__mount;
        // the bake's own settle pump: the class rebuilds its movement only from
        // componentDidUpdate, which the hosted editor runs when a pane draws, and a recording
        // must not wait on the page drawing (the same reason the bake drives it itself)
        var pump = setInterval(function () { try { ctl.componentDidUpdate(); } catch (e) { /* the recorder says nothing */ } }, 40);
        try {
          var moved = Date.now(), seen = -1;
          while (!ctl.settled3() || ctl.rendering) {
            var n = (ctl.gt || []).filter(Boolean).length;
            if (n !== seen) { seen = n; moved = Date.now(); }
            // the bake's patience and no more: a movement that stops drawing has nothing to
            // record, and the bake that follows it has the words for why it stopped
            if (Date.now() - moved > root.ClockHost.STALL_MS) return null;
            await new Promise(function (r) { setTimeout(r, 250); });
          }
          return await recorder({ rates: function () { return ctl._ratePair(); }, layersFor: panelLayers });
        } finally { clearInterval(pump); }
      } catch (e) { return null; }
    },
    // the fit: the clock's own rows and its pace model (_devPace), not the host's sampling
    // Your colours (§5): the addresses' reads and writes, the six roles, the seed
    colourAt: colourAt, setColour: setColour, colourRoles: colourRoles, get colourRoleNames() { return ROLE_NAMES(); }, paletteSeed: paletteSeed,
    fit: function () {
      if (!ctl || !ctl.ready) return { rows: 0, cap: 0 };
      // the composer's own verdict's inputs (its Render badge): the rows against the dial's cap,
      // the rate the design asks, and _devPace's estimate of what the glass holds
      var inp = ctl.stackInput(), rc = inp && root.OrbStack ? root.OrbStack.rowCount(inp) : { rows: 0, cap: 24 };
      var b = ctl.budget ? ctl.budget() : null, want = b ? (b.dev && b.dev.need) || b.fps : 0, pace = b && b.dev && b.dev.pace ? b.dev.pace : want;
      // CE7b (v1.9.2-ED): the refusal sentence rides back on this same object — the baker's
      // words, composed once through clock.not-baked-sentence's {sentence} at the refusal —
      // so the fit panel's row needs no new global and the Send button never moves.
      var why = root.OrbStudio && root.OrbStudio.fitReason ? root.OrbStudio.fitReason() : null;
      // v1.9.5 (owner, Honest readout): the plan's gear rate rides beside the hands' rate; the host
      // names it only where it differs from the hands' (Timing's "15 fps · gears 5")
      var gears = b && b.dev && b.dev.planned && b.dev.gears ? b.dev.gears : 0;
      return { rows: rc.rows, cap: rc.cap, want: want, pace: pace, gears: gears, why: why || null };
    },
    panes: {
      left: function (c) { return h(Left, c); },
      right: function (c) { return h(Right, c); },
      stage: function (c) { return h(Stage, c); },
      tool: function (c) { return h(Tool, c); },
      overlay: function (c) { return h(Overlay, c); },
    },
  };
  root.ClockHost = { STALL_MS: 15000, SAY_AFTER_MS: 2000, ART_WAIT_MS: 10000, app: app, snap: function () { return ctl && snap(); }, ctl: function () { return ctl; }, templateSnap: templateSnap, scratchSnap: scratchSnap };
  if (root.OrbHost) root.OrbHost.register(app);
})(typeof window !== 'undefined' ? window : globalThis);
