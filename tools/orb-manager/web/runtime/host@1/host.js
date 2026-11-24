/* host@1 — the theme editor page Orb Manager owns (theme-editor-kit-plan §8, E1, E3).
 *
 * The hub serves this page for an app whose editor.json says "host": 1, and loads the app's
 * module after it. The module registers what only the app knows; everything else is here,
 * the same for every app: the start step (four ways, one at a time: new, a template, the
 * library, import), the Render step (save to library, send to orb, export), the stage with its frame
 * clock, its render modes and its view controls, Start over… (the start screen over the design,
 * spec §3.3), the fit, history and the send. An
 * app cannot replace any of it.
 *
 *   OrbHost.register({
 *     slug, title,                   // 'radar', 'Radar': the library, the crumb, the start's title
 *     schema, migrate,               // the design schema, and its steps {n: fn} (optional)
 *     check(d), complete(d),         // why a design is not this app's (or null); fill its gaps (optional)
 *     blank: {note, make()},         // Start fresh
 *     templates: [{key, name, note, make()}],
 *     start,                         // optional: the template the editor opens on (else the first)
 *     startNote,                     // optional: a line for the start step's pane
 *     picture(d, px),                // async: the design drawn small, for tiles and the library
 *     pictureKey(),                  // optional: what the pictures are drawn over now; a new key
 *                                    // draws the start's tiles again (Radar's, once home's map comes)
 *     steps: [[key, label]],         // the editing steps, between Start and Render
 *     nav,                           // optional: 'list' when the app's own list reaches every pane
 *                                    // (clock-bench-phase1 §5.2): the steps become a Go to menu
 *                                    // and the fit's panel opens Render; else the step tabs
 *     parts: [{id, label, icon, note(d), also: [step]}],   // the left pane, bottom to top; picking
 *                                    // one opens its step (also: other steps it stays lit for)
 *     eyes,                          // false: the parts cannot be hidden in the preview
 *     fields(step, c),               // the right pane's fields; c: {d, K, upd(path, v), set(fn), base,
 *                                    // say, getIn, view, env, ui, setUi}
 *     views: [{key, label, tip, kind, options, init, show(d, env), active(view), idle}],
 *                                    // what the preview shows, on the stage's upper row, each
 *                                    // under its caption (label): kind 'seg' (default), 'select',
 *                                    // or 'place' (home and the orb's set places, the host's own
 *                                    // list; home: false leaves home out, and none set, no control); options [[value, label, tip]] or a function (d, env,
 *                                    // {places, unit}) of them; show: when the control is there; active: when it
 *                                    // acts (idle: its tip when not). ?<key>= in the address
 *                                    // leads, then init, then the first option
 *     ui,                            // optional: the app's own preview state (a selection), outside history
 *     play: {fps(d), want(d), on(view, d), what},   // optional: a frame clock at fps, running while
 *                                    // on(view, d); want: the rate the orb is asked for (else fps);
 *                                    // what: 'the weather', for the button's tip
 *     paceBy: [viewKey | {key, with, label}],   // optional: the views whose options change what
 *                                    // moves; Render lists the estimated frame rate of each option,
 *                                    // the other views as on the glass but for `with` ({show: 'now'})
 *     layers: true,                  // optional: draw splits into 'under' and 'live', so the host
 *                                    // offers Panel and Split (the orb's blend) beside Design
 *     setup(c),                      // optional, once: c {say, orb, env(patch)} loads what draw needs
 *     draw(x, d, c),                 // one frame on the 466 px canvas; c {view, env, hidden, memo,
 *                                    // ui, step, t, dt, layer ('all'|'under'|'live'), part, redraw, say,
 *                                    // home, unit, places, place}
 *     pointer: {down(pt, c), move(pt, c), up(c), cursor(c)},   // optional: the glass's pointer, in glass px
 *     toDoc(d, withArt), fromDoc(doc),   // optional (§8.12): an app whose design files have a shape of
 *                                    // their own (the clock's): the document's own fields from a
 *                                    // design (async), and a design from a document (null: none in it)
 *     panes: {left(c), right(c), stage(c), tool(c), overlay(c)},   // optional (§8.12): the app's own React for a
 *                                    // slot, in place of the parts list, the fields, the canvas (then
 *                                    // draw is optional), or after the lower toolbar's controls;
 *                                    // c {d, step, goStep, view, env, ui, setUi, say, push, set, chosen, size};
 *                                    // overlay: over the stage, off the start (the clock's diagnostics)
 *     adopt(d),                      // optional (§8.12): a stateful app's design, handed to it when the
 *                                    // host changes it (a template, an opened design, Undo, Reset, the
 *                                    // first); what the app changes itself it hands back with c.push
 *     bake(d, {design}),             // async: {bytes}, the design baked to an .orbtheme (a throw says why not)
 *     fit(d, view),                  // {rows, cap, want, pace}: OrbTheme.fit's question
 *   })
 *
 * The places are the OS's (home and three more, set on the Orb tab): the host reads them
 * from the orb once, for every app, as {key, name, lat, lon, os, zone, offset_min} with home
 * named Home as the apps name it, offset_min its zone's offset now (null when the orb does
 * not say); c.home is home's, c.place the place view's choice (else home), c.unit the
 * orb's distance unit. An app reads its maps for them with maps@1.
 *
 * A design is the app's object, and it carries its theme's `name`; the host stamps `base`,
 * the start it came from. c.part(name, key, make, {fresh}) keeps a drawn part until its key
 * changes: make() may answer a promise, and the frame is drawn again when it lands; until
 * then the last one stands, or nothing with fresh (for a part others are keyed on). Plain
 * React.createElement, no JSX. */
(function (root) {
  'use strict';
  var R = root.React, h = R.createElement, S = root.OrbStudio, T = root.OrbTheme;
  var H = root.OrbHost = root.OrbHost || {};
  // the kit's words (§4.2); the app being edited may override a kit key for itself
  var W = S.words('kit');
  var refusal = S.refusal;
  var G = 466;
  // the longest any app's bake may hold the bake queue (the clock's own waits give up sooner)
  H.BAKE_CAP_MS = 120000;

  var list = function (a) { return Array.isArray(a) ? a : []; };
  var clone = function (o) { return JSON.parse(JSON.stringify(o)); };
  // the host's sentence (§6.3): with a web host the site's wording, otherwise the hub's; with
  // no theme@1 loaded a studio-only host keeps the hub's rather than break
  var word = function (hub, web) { return T && T.hostText ? T.hostText(hub, web) : hub; };
  var getIn = function (o, path) { return path.split('.').reduce(function (x, k) { return x == null ? x : x[k]; }, o); };
  var setIn = function (d, path, v) {
    var n = clone(d), o = n, ks = path.split('.');
    for (var i = 0; i < ks.length - 1; i++) { if (o[ks[i]] == null) o[ks[i]] = {}; o = o[ks[i]]; }
    o[ks[ks.length - 1]] = v;
    return n;
  };
  var err = function (e) { return e && e.message ? e.message : String(e); };
  // a design's identity for the kept bake
  var keyOf = function (d) { try { return JSON.stringify(d); } catch (e) { return null; } };
  H.SIZE_PAUSE_MS = 1200;
  H.PACE_BASE = 60; H.PACE_MS = 500; H.PACE_WARM_MS = 1000;
  /* a view's measured rate, said: '~12 of 20 fps', 'still', 'measuring…' */
  H.paceWords = function (p) {
    if (!p || p.pending) return W('host.measuring');
    if (p.still) return W('host.still-nothing-moves');
    if (p.why) return W('host.not-measured-why', { why: p.why });
    return W('host.est-of-want-fps', { est: p.est, want: p.want });
  };
  // the live size, said (studio@1's, one wording for every editor)
  H.sizeWords = function (z, max) { return S.sizeWords(z, max); };
  function q(name) { try { return new URLSearchParams(root.location.search).get(name); } catch (e) { return null; } }
  H.getIn = getIn; H.setIn = setIn;

  var tmpl = function (A, k) { return list(A.templates).filter(function (x) { return x.key === k; })[0] || null; };
  // a start made into a design: the host stamps the start's key as its base
  function made(A, key) {
    var t = key === 'blank' ? null : tmpl(A, key);
    var d = (t || A.blank).make(); d.base = t ? key : 'blank';
    return d;
  }
  // what a colour row offers back as its preset, and what Reset returns to: the design's start
  function baseOf(A, d) { return made(A, tmpl(A, d.base) ? d.base : 'blank'); }
  /* The start sheet's gallery (spec §3.2.4, for an app registered with `recommend`): every current
   * preset but the recommended one, shuffled, first START_GALLERY shown (the prototype's grid holds
   * about six to a row). The shuffle is the host's, on Math.random, and is not stored: a fresh
   * handful each time the sheet opens, and a suite can seed it. */
  var START_GALLERY = 6;
  H.START_GALLERY = START_GALLERY;
  function galleryOf(A) {
    var ts = list(A.templates).filter(function (t) { return t.key !== A.recommend; });
    for (var i = ts.length - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)), x = ts[i]; ts[i] = ts[j]; ts[j] = x; }
    return ts.slice(0, START_GALLERY);
  }
  // a view's options, fixed or of the design and what setup loaded
  var optsOf = function (w, d, env, geo) {
    if (w.kind === 'place') {
      var ps = geo && geo.places && geo.places.length ? geo.places : w.home === false ? [] : [{ key: 'home', name: W('host.home') }];
      if (w.home === false) ps = ps.filter(function (p) { return p.key !== 'home'; });
      return ps.map(function (p) { return [p.key, p.name, (p.os ? W('host.place-os-name', { os: p.os, name: p.name }) : W('host.home'))]; });
    }
    return typeof w.options === 'function' ? list(w.options(d, env || {}, geo || {})) : list(w.options);
  };
  /* the OS's places for an orb: home (named Home) and its set places, and its distance unit */
  H.places = async function (ip) {
    var get = async function (path) { var r = await fetch('/orb/' + ip + '/api/v1/' + path); if (!r.ok) throw refusal('host.path-answered-status', { path: path, status: r.status }, path + ' answered ' + r.status); return r.json(); };
    var out = { places: [], unit: 'km' };
    var hm = await get('home');
    // each with its zone and its offset now (minutes east of UTC): home's the orb's own, a
    // place's its own zone's (OS v1.2.38; older firmware answers none, and the offset is null)
    var zoneOf = function (zone, off) { return { zone: zone || '', offset_min: typeof off === 'number' ? off : null }; };
    if (hm && hm.home && hm.home.set) out.places.push(Object.assign({ key: 'home', name: W('host.home'), lat: +hm.home.lat, lon: +hm.home.lon, os: 0, place: hm.home.place || '' },
      zoneOf(hm.home.zone || hm.zone_label, hm.tz_offset)));
    try {
      var pl = await get('places');
      list(pl && pl.places).forEach(function (p) {
        if (p && p.set) out.places.push(Object.assign({ key: 'p' + (p.i + 1), name: p.name || W('host.place-i', { i: p.i + 1 }), lat: +p.lat, lon: +p.lon, os: p.i + 1 }, zoneOf(p.zone, p.tz_offset)));
      });
    } catch (e) { /* home alone */ }
    try { var un = await get('units'); if (un && /^(km|mi|nm)$/.test(un.dist)) out.unit = un.dist; } catch (e) { /* km */ }
    return out;
  };
  // the views' first options (or the address's): what the stage shows until a control is pressed
  H.viewInit = function (A, d) {
    var v = {};
    list(A.views).forEach(function (w) {
      var o = optsOf(w, d, {}), at = q(w.key), hit = o.filter(function (x) { return String(x[0]) === at; })[0];
      // a place named in the address is kept as given: the places are read after this
      v[w.key] = hit ? hit[0] : w.kind === 'place' && /^(home|p[1-3])$/.test(at || '') ? at : w.init != null ? w.init : o.length ? o[0][0] : null;
    });
    return v;
  };

  function Editor(p) {
    var A = p.app;
    var u = function (v) { return R.useState(v); };
    var STEPS = [['start', W('host.start')]].concat(list(A.steps)).concat([['render', W('host.render')]]);
    var first = list(A.steps).length ? A.steps[0][0] : 'render';
    var dS = u(function () {
      var k = q('preset');
      return made(A, k === 'blank' || tmpl(A, k) ? k : A.start && tmpl(A, A.start) ? A.start : (list(A.templates)[0] || { key: 'blank' }).key);
    }), d = dS[0], setD = dS[1];
    var stepS = u(function () { var s = q('step'); return STEPS.some(function (x) { return x[0] === s; }) ? s : 'start'; }), step = stepS[0], setStep = stepS[1];
    // the start's panel: '' the four ways, 'template' or 'library' (?start= opens one)
    var spS = u(function () { var v = q('start'); return v === 'template' || v === 'library' ? v : ''; }), startPick = spS[0], setStartPick = spS[1];
    // whether a design has been chosen: until then the start is all there is (no steps, name,
    // layers, readouts or Send, nothing baked or measured). New, a template's Continue, a
    // library entry, an import, or an address naming a design or a step chooses one.
    var chS = u(function () { var st = q('step'); return !!(q('preset') || (st && st !== 'start')); }), chosen = chS[0], setChosen = chS[1];
    var stS = u(''), status = stS[0], setStatus = stS[1];
    var viewS = u(function () { return H.viewInit(A, d); }), view = viewS[0], setView = viewS[1];
    var hidS = u({}), hidden = hidS[0], setHidden = hidS[1];
    var envS = u({}), env = envS[0], setEnv = envS[1];
    var geoS = u({ places: [], unit: 'km', read: false }), geo = geoS[0], setGeo = geoS[1];
    var uiS = u(function () { return Object.assign({}, A.ui || {}); }), ui = uiS[0], setUiS = uiS[1];
    var playS = u(true), playing = playS[0], setPlaying = playS[1];
    var rendS = u(function () { var r = q('render'); return A.layers && T.RENDERS.some(function (x) { return x[0] === r; }) ? r : 'design'; }), rend = rendS[0], setRend = rendS[1];
    var wipeS = u(233), wipe = wipeS[0], setWipe = wipeS[1];
    // Start over… (§3.3): the step the sheet was opened from, or null when the sheet is the start's
    var overS = u(null), overAt = overS[0], setOverAt = overS[1];
    var sendS = u(null), sending = sendS[0], setSending = sendS[1];
    var dupS = u(null), dup = dupS[0], setDup = dupS[1];
    var askS = u(null), ask = askS[0], setAsk = askS[1];
    var tickS = u(0), setTick = tickS[1];
    var sizeS = u({ state: 'waiting' }), size = sizeS[0], setSize = sizeS[1];
    var paceS = u(0), setPaceTick = paceS[1], paces = R.useRef({}).current, paceRun = R.useRef({ chain: Promise.resolve() }).current;
    var baked = R.useRef({ key: null, r: null, ms: 0, chain: Promise.resolve() }).current;
    var delS = u(null), mineDel = delS[0], setMineDel = delS[1];
    var drafts = R.useRef({}).current, memo = R.useRef({}).current, thumbs = R.useRef({}).current, parts = R.useRef({}).current;
    var clock = R.useRef({ t: 0, dt: 0 }).current;
    var canvasRef = R.useRef(null), stateRef = R.useRef({}), live = R.useRef({});
    // a prompt or an acknowledgement fades (S.noteKind); an error and work in progress stay until
    // the next note. The send dialog shows the same line as its verdict, so a note does not fade
    // under an open dialog: the timer waits for it to close.
    var fadeT = R.useRef(0);
    var say = R.useCallback(function (s) {
      setStatus(s); clearTimeout(fadeT.current);
      if (!s || S.noteKind(s) !== 'note') return;
      var fade = function () {
        if (stateRef.current.sending) { fadeT.current = setTimeout(fade, S.NOTE_MS); return; }
        setStatus(function (cur) { return cur === s ? '' : cur; });
      };
      fadeT.current = setTimeout(fade, S.NOTE_MS);
    }, []);
    R.useEffect(function () { return function () { clearTimeout(fadeT.current); }; }, []);
    var redraw = R.useCallback(function () { setTick(function (n) { return n + 1; }); }, []);
    var setUi = R.useCallback(function (x) { setUiS(function (o) { return Object.assign({}, o, typeof x === 'function' ? x(o) : x); }); }, []);
    stateRef.current = { d: d, status: status, sending: sending };
    live.current = { d: d, view: view, env: env, geo: geo, hidden: hidden, ui: ui, step: step, rend: rend, wipe: wipe };

    var scrRef = R.useRef(null);
    var vw = R.useMemo(function () {
      return S.viewer({ get: function () { return scrRef.current; }, set: function (x) { setScr(function (o) { return Object.assign({}, o, x); }); }, say: say });
    }, []);
    var scrS = u(function () { var v = q('view'); return vw.init(T.VIEWS.some(function (x) { return x[0] === v; }) ? v : 'fit'); }), setScr = scrS[1];
    scrRef.current = scrS[0];

    // home, the unit, the places, and the place view's choice (else home)
    var geoOf = function (g, v) {
      var pv = list(A.views).filter(function (w) { return w.kind === 'place'; })[0];
      var home = g.places.filter(function (p) { return p.key === 'home'; })[0] || null;
      // the control's choice; one the orb does not have is the control's first, as it shows
      var cand = pv ? g.places.filter(function (p) { return pv.home !== false || p.key !== 'home'; }) : [];
      var place = pv ? cand.filter(function (p) { return p.key === v[pv.key]; })[0] || cand[0] || (pv.home === false ? null : home) : home;
      return { home: home, unit: g.unit, places: g.places, place: place, placesRead: g.read };
    };
    var complete = function (x) { return A.complete ? A.complete(x) : x; };
    // the session's config: named so the migration runner's seam (below) can hand over both the
    // session api and the host side (ready/schema/bake) that Orb Manager's own session answers
    var CFG = {
      slug: A.slug, keys: function () { return ['d']; }, state: function () { return stateRef.current; },
      set: redraw, ready: function () { return true; }, say: say,
      restore: function (snap, text) { setD(snap.d); say(text); },
      schema: function () { return A.schema; }, migrate: function () { return A.migrate || {}; },
      // an app whose files have a shape of their own converts both ways (toDoc, fromDoc)
      content: async function (withArt) { return A.toDoc ? A.toDoc(stateRef.current.d, withArt) : { design: stateRef.current.d }; },
      apply: function (doc) {
        var dd = A.fromDoc ? A.fromDoc(doc) : doc.design;
        var why = !dd ? W('host.that-design-carries-no-theme') : A.check(dd);
        if (!why) {
          var nd = complete(dd);
          // Rebake all bakes straight after an open, before React draws again: the ref the bake
          // reads must hold the opened design now, not the one before it
          stateRef.current = Object.assign({}, stateRef.current, { d: nd });
          setD(nd); setChosen(true); setStep(function (s) { return s === 'start' ? first : s; });
        }
        return why;
      },
      // "Open them as a new design" (P1-8c): the copy's name, as the top bar's name field takes it
      rename: function (n) { setD(function (o) { return Object.assign({}, o, { name: n }); }); },
      // a failed bake throws its own reason, so Rebake all names it rather than a stale status line
      bake: async function () { var r = await bakeNow(); if (!r) throw new Error(bakeWhy || W('host.the-bake-did-not-finish')); return r.bytes; },
    };
    var ses = R.useMemo(function () { return T.session(CFG); }, []);
    // the migration seam (design §6.5 point 4): check-migrations injects window.GorbRunner before
    // this mounts and only that runner defines it, so in normal hub and web use this does nothing.
    R.useEffect(function () {
      if (typeof root.GorbRunner === 'function') root.GorbRunner(ses, CFG);
    }, []);
    var sender = R.useMemo(function () {
      // a send that ends may have kept the theme, folding the draft: the journal follows the entry
      return T.sender({ say: say, ask: function (x) { setDup(x); }, sending: function (x) { setSending(x); if (!x && ses.reanchor) ses.reanchor(); } });
    }, []);
    // Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y (⌘ on a Mac): the design's undo and redo, every app's, as
    // the clock's own page had them; a text box keeps its own (owner review, 2026-11-09)
    R.useEffect(function () {
      if (!chosen || typeof root.addEventListener !== 'function') return;
      var on = function (e) {
        if (!(e.ctrlKey || e.metaKey) || e.altKey || !/^[zy]$/i.test(e.key || '')) return;
        var t = e.target || {}, tag = String(t.tagName || '').toLowerCase(), ty = String(t.type || '').toLowerCase();
        if (tag === 'textarea' || t.isContentEditable || (tag === 'input' && !/^(range|checkbox|radio|color|button)$/.test(ty))) return;
        if (e.preventDefault) e.preventDefault();
        if (/y/i.test(e.key) || e.shiftKey) ses.redo(); else ses.undo();
      };
      root.addEventListener('keydown', on);
      return function () { root.removeEventListener('keydown', on); };
    }, [chosen]);
    /* a stateful app (§8.12): the design it changes itself it pushes here (c.push); one the
     * host changes (a template, an opened design, Undo, Reset) it is handed (A.adopt), the
     * first one included */
    var fromApp = R.useRef(false);
    var push = R.useCallback(function (nd) { fromApp.current = true; setD(nd); }, []);
    R.useEffect(function () {
      if (fromApp.current) { fromApp.current = false; return; }
      if (A.adopt) A.adopt(d);
    }, [d]);
    // history after the app was handed the design: the journal reads the app's own document
    R.useEffect(function () { ses.track(); }, [d]);
    R.useEffect(function () { ses.boot().catch(function () {}).then(function () { return ses.openTheme(); }).catch(function () {}); }, []);
    R.useEffect(function () {
      var o = ses.hubOrb(); if (!o) return;
      // a site's editor (GorbHost web) has no orb behind it: no home or places to read
      if (!o.ip) { setGeo({ places: [], unit: 'km', read: true }); return; }
      H.places(o.ip).then(function (g) { setGeo(Object.assign({ read: true }, g)); },
        function (e) { setGeo({ places: [], unit: 'km', read: true }); say(W('host.the-orb-s-home-and-places-could-not', { why: err(e) })); });
    }, []);
    R.useEffect(function () {
      if (A.setup) A.setup({ say: say, orb: ses.hubOrb(), env: function (x) { setEnv(function (o) { return Object.assign({}, o, x); }); } });
    }, []);

    /* ---- the stage: the app draws a frame; the host keeps its parts, its clock and the blend ---- */
    // a drawn part, kept until its key changes; a promise draws the frame again when it lands
    var part = function (name, key, make, o) {
      var e = parts[name];
      if (e && e.key === key) return e.value;
      // fresh: nothing until this key's own lands (a part another part is keyed by)
      e = parts[name] = { key: key, value: e && !(o && o.fresh) ? e.value : null };
      var v;
      try { v = make(); } catch (x) { say(W('host.the-preview-could-not-draw-why', { why: err(x) })); return e.value; }
      if (v && typeof v.then === 'function') {
        v.then(function (r) { if (parts[name] === e) { e.value = r; redraw(); } }, function (x) { say(W('host.the-preview-could-not-draw-why', { why: err(x) })); });
        return e.value;               // the last one stands until the new one lands
      }
      e.value = v;
      return v;
    };
    var ctxOf = function (L, layer) {
      return Object.assign({ view: L.view, env: L.env, hidden: L.hidden, ui: L.ui, step: L.step, memo: memo, part: part, t: clock.t, dt: clock.dt,
        layer: layer, redraw: redraw, say: say, setUi: setUi }, geoOf(L.geo, L.view));
    };
    function drawNow() {
      var c = canvasRef.current; if (!c) return;
      var L = live.current, x = c.getContext('2d');
      try {
        if (!A.draw) return;                 // an app with its own stage draws it itself
        A.draw(x, L.d, ctxOf(L, 'all'));
        if (!A.layers || L.rend === 'design') return;
        // Panel and Split: the still layers as the bake stores them, the moving ones blended
        // over them the way the orb blends them (theme@1/preview's panel mirror)
        var off = function (layer) {
          var oc = document.createElement('canvas'); oc.width = oc.height = G;
          var ox = oc.getContext('2d'); A.draw(ox, L.d, ctxOf(L, layer));
          return ox.getImageData(0, 0, G, G).data;
        };
        T.panel(x, { under: off('under'), live: [{ px: off('live'), still: false }] }, { mode: L.rend, wipe: L.wipe });
      } catch (e) { say(W('host.the-preview-could-not-be-drawn-why', { why: err(e) })); }
    }
    R.useEffect(function () { drawNow(); });
    var playOn = !!(chosen && A.play && (!A.play.on || A.play.on(view, d)));
    var fps = A.play ? Math.max(1, +(typeof A.play.fps === 'function' ? A.play.fps(d) : A.play.fps) || 30) : 0;
    R.useEffect(function () {
      if (!playOn || !playing) { clock.dt = 0; return; }
      // dt is a tick's alone: a frame drawn for any other reason moves nothing
      var tk = T.ticker(fps, false, function () { clock.dt = 1000 / fps; clock.t += clock.dt; drawNow(); clock.dt = 0; });
      return function () { tk.stop(); clock.dt = 0; };
    }, [playOn, playing, fps]);

    // the glass's pointer, in glass px
    var ptOf = function (e) { var c = canvasRef.current, b = c.getBoundingClientRect(); return [(e.clientX - b.left) * G / b.width, (e.clientY - b.top) * G / b.height]; };
    var pc = function () { var L = live.current; return { d: L.d, view: L.view, env: L.env, ui: L.ui, step: L.step, set: setD, setUi: setUi, say: say }; };
    var P = A.pointer || null;
    var onDown = P && P.down ? function (e) {
      if (P.down(ptOf(e), pc())) { try { e.currentTarget.setPointerCapture(e.pointerId); } catch (x) { /* headless */ } }
    } : undefined;
    var onMove = P && P.move ? function (e) { P.move(ptOf(e), pc()); } : undefined;
    var onUp = P && P.up ? function () { P.up(pc()); } : undefined;

    var upd = function (path, v) { setD(function (old) { return setIn(old, path, v); }); };
    // what an app's own panes are given (A.panes, §8.12)
    var paneCtx = function () { return Object.assign({ d: d, step: step, goStep: setStep, view: view, env: env, ui: ui, setUi: setUi, say: say, push: push, set: setD, chosen: chosen }, geoOf(geo, view)); };
    var PN = A.panes || {};
    var base = R.useMemo(function () { return baseOf(A, d); }, [d.base]);

    /* ---- the bake, the send, the export ---- */
    // one bake at a time, and the kept one for the design it was made from: Send and Export
    // reuse the live readout's bake when nothing has changed since
    // A press's bake hands the app `say`, so a wait it knows about is said rather than left on
    // "Baking…" (the live size's bake stays quiet); and no app bake holds the queue past
    // BAKE_CAP_MS: it fails in those words and the next bake runs (an Export once sat behind
    // a bake that never answered, 2026-11-08)
    function bakeOf(dd, sayIt) {
      var k = keyOf(dd);
      var run = function () {
        if (baked.key === k && baked.r) return baked.r;
        return (async function () {
          var doc = new TextEncoder().encode(JSON.stringify(A.toDoc ? await ses.doc(true) : Object.assign(await ses.doc(true), { design: dd })));
          var cap, t0 = Date.now(), r = await Promise.race([A.bake(dd, { design: doc, say: sayIt || function () {} }),
            new Promise(function (res, rej) { cap = setTimeout(function () { rej(refusal('host.the-title-bake-did-not-answer-in', { title: A.title || A.slug, bakecapms: Math.round(H.BAKE_CAP_MS / 1000) }, 'the ' + (A.title || A.slug) + ' bake did not answer in ' + Math.round(H.BAKE_CAP_MS / 1000) + ' s')); }, H.BAKE_CAP_MS); })])
            .finally(function () { clearTimeout(cap); });
          baked.ms = Date.now() - t0; baked.key = k; baked.r = r;
          return r;
        })();
      };
      var p = baked.chain.then(run, run);
      baked.chain = p.catch(function () {});
      return p;
    }
    var bakeWhy = '';
    async function bakeNow() {
      var dd = stateRef.current.d; bakeWhy = '';
      // a design opened under a shared name (a site's ?shared= link) bakes under that name,
      // `<name> by @<handle>`, whatever the app calls it; the design itself is not renamed
      var bn = ses.bakeName ? ses.bakeName(dd.name) : dd.name;
      if (bn !== dd.name) dd = Object.assign({}, dd, { name: bn });
      try {
        if (!(baked.key === keyOf(dd) && baked.r)) say(W('host.baking-name', { name: dd.name }));
        var r = await bakeOf(dd, say);
        say(W('host.baked-name-bytes-kb', { name: dd.name, bytes: Math.round(r.bytes.length / 1024) }));
        return r;
      } catch (e) { bakeWhy = err(e); say(W('host.not-baked-bakewhy', { bakewhy: bakeWhy })); return null; }
    }
    /* ---- the live size (E5): the design baked again a pause after the last edit. The pause
     * is twice the last bake (at least 1.2 s, at most 6 s), so a slow design is not baked at
     * every breath; an edit while it waits or bakes starts the wait again ---- */
    R.useEffect(function () {
      if (!ses.hubOrb() || !chosen) return;
      var k = keyOf(d);
      if (baked.key === k && baked.r) { setSize({ state: 'done', key: k, bytes: baked.r.bytes.length, ms: baked.ms }); return; }
      setSize(function (o) { return o.state === 'waiting' ? o : Object.assign({}, o, { state: 'waiting' }); });
      var id = setTimeout(function () {
        if (keyOf(stateRef.current.d) !== k) return;
        setSize(function (o) { return Object.assign({}, o, { state: 'baking' }); });
        bakeOf(stateRef.current.d).then(function (r) {
          if (keyOf(stateRef.current.d) === k) setSize({ state: 'done', key: k, bytes: r.bytes.length, ms: baked.ms });
        }, function (e) {
          if (keyOf(stateRef.current.d) === k) setSize({ state: 'error', key: k, why: err(e) });
        });
      }, Math.min(6000, Math.max(H.SIZE_PAUSE_MS, 2 * baked.ms)));
      return function () { clearTimeout(id); };
    }, [d, chosen]);

    /* ---- the frame rate (E6): what a view holds on the orb, from what its preview draws.
     * Half a second of the view is drawn at 60 fps on a canvas of its own, from a fresh memo
     * (the live preview's state is never touched) after a second's warm-up, and priced by
     * OrbTheme.pace. A view where the app does not play is still. Measured once per design
     * and view, after the size settles, one at a time. ---- */
    var wantOf = function (dd) {
      var w = A.play && A.play.want != null ? A.play.want : A.play && A.play.fps;
      return +(typeof w === 'function' ? w(dd) : w) || 0;
    };
    async function sampleView(dd, v) {
      var base = H.PACE_BASE, n = Math.round(base * H.PACE_MS / 1000) + 1, warm = Math.round(base * H.PACE_WARM_MS / 1000);
      var oc = document.createElement('canvas'); oc.width = oc.height = G;
      var ox = oc.getContext('2d', { willReadFrequently: true });
      var m = {}, t = 0, dt = 1000 / base, frames = [], L = live.current, noop = function () {};
      for (var k = 0; k < warm + n; k++) {
        A.draw(ox, dd, Object.assign({ view: v, env: L.env, hidden: {}, ui: L.ui, step: 'render', memo: m, part: part, t: t, dt: k ? dt : 0,
          layer: 'all', redraw: noop, say: noop, setUi: noop }, geoOf(L.geo, v)));
        if (k >= warm) frames.push(ox.getImageData(0, 0, G, G).data);
        t += dt;
        if (k % 6 === 5) await new Promise(function (r) { setTimeout(r, 0); });
      }
      return frames;
    }
    var paceKey = function (k, v) { return k + '|' + JSON.stringify(v); };
    // the Render table: each paceBy view's options, each a view to measure ([label, view])
    var paceRows = function (dd) {
      var by = list(A.paceBy).map(function (x) { return typeof x === 'string' ? { key: x } : x; });
      if (!by.length) return [{ label: null, rows: [[W('host.this-view'), view]] }];
      return by.map(function (b) {
        var w = list(A.views).filter(function (x) { return x.key === b.key; })[0];
        if (!w) return { label: b.key, rows: [] };
        return { label: b.label || w.label || b.key, rows: optsOf(w, dd, env, geo).map(function (o) {
          var v = Object.assign({}, view, b.with || {}); v[b.key] = o[0]; return [o[1], v]; }) };
      });
    };
    function paceOf(dd, k, v) {
      var pk = paceKey(k, v);
      if (paces[pk]) return paces[pk];
      var run = async function () {
        if (paces[pk] && paces[pk].done) return paces[pk];
        if (keyOf(stateRef.current.d) !== k) return null;          // overtaken by an edit
        var r;
        // an app with a pace model of its own (the clock's _devPace) and no frame clock of the
        // host's says its rate itself
        var own = !A.play ? A.fit(dd, v) : null;
        if (own && typeof own.pace === 'number' && own.want) r = { est: own.pace, want: own.want };
        else if (!A.play || (A.play.on && !A.play.on(v, dd))) r = { still: true };
        else { try { r = T.pace(await sampleView(dd, v), { base: H.PACE_BASE, want: wantOf(dd) }); } catch (e) { r = { why: err(e) }; } }
        paces[pk] = Object.assign({ done: true }, r);
        setPaceTick(function (n) { return n + 1; });
        return paces[pk];
      };
      var p = paceRun.chain.then(run, run);
      paceRun.chain = p.catch(function () {});
      paces[pk] = { pending: true };
      return paces[pk];
    }
    // the view on the glass, once the size settles; and on Render, every option of each paceBy view
    R.useEffect(function () {
      if (!ses.hubOrb() || size.state !== 'done' || size.key !== keyOf(d)) return;
      var dd = stateRef.current.d, k = size.key;
      paceOf(dd, k, view);
      if (step !== 'render') return;
      paceRows(dd).forEach(function (g) { g.rows.forEach(function (r) { paceOf(dd, k, r[1]); }); });
    }, [size.state, size.key, JSON.stringify(view), step]);
    async function stemOf(nm) {
      try {
        var dg = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(A.slug + '/' + nm)));
        return root.GorbBake.cardStem(A.slug, nm, dg);
      } catch (e) { return null; }
    }
    async function thumbOf(dd) {
      try {
        var im = await A.picture(dd, 192), c = document.createElement('canvas'); c.width = c.height = 96;
        var x = c.getContext('2d'); x.fillStyle = '#000'; x.fillRect(0, 0, 96, 96); x.drawImage(im, 0, 0, 96, 96);
        return c.toDataURL('image/jpeg', 0.82);
      } catch (e) { return null; }
    }
    function send() {
      var nm = d.name;
      sender.send(nm, async function () {
        // the library keeps it first: a send the orb refuses still leaves the design on the hub
        await ses.saveDraft({ name: nm, doc: await ses.doc(true), thumb: await thumbOf(stateRef.current.d) }, true);
        var r = await bakeNow(); if (!r || sender.cancelled()) return;
        await sender.post(r.bytes, { name: nm, stem: await stemOf(nm), summary: W('host.bytes-kb', { bytes: Math.round(r.bytes.length / 1024) }) });
        ses.libraryRefresh();
      });
    }
    async function exportTheme() {
      var r = await bakeNow(); if (!r) return;
      var nm = ((await stemOf(d.name)) || A.slug + '-theme') + '.orbtheme';
      var w = await T.saveFile(new Blob([r.bytes], { type: 'application/octet-stream' }), nm);
      say((w === 'saved' ? W('host.exported-name-as-nm', { name: d.name, nm: nm }) : (w === 'downloaded' ? W('host.exported-name-as-nm-your-browser', { name: d.name, nm: nm }) : W('host.not-exported'))));
    }
    async function saveLib() { await ses.saveDraft({ name: d.name, doc: await ses.doc(true), thumb: await thumbOf(d) }); }
    // import: into the library first, then open; a name already there asks before it is replaced.
    // Importing switches documents, so the design being left goes to the journal first (§3.3).
    function importFile(fl) {
      (async function () {
        if (chosen && !(await leaveKept())) return;
      ses.importFile(fl, {
        nameOf: function (doc) { var dd = A.fromDoc ? A.fromDoc(doc) : doc && doc.design; return dd && typeof dd.name === 'string' ? dd.name : ''; },
        thumb: function (doc) { return thumbOf(complete(A.fromDoc ? A.fromDoc(doc) : doc.design)); },
        confirm: function (nm) {
          return new Promise(function (res) {
            var done = function (v) { setAsk(null); res(v); };
            setAsk({ title: W('host.nm-is-already-in-the-library', { nm: nm }), yes: W('host.replace-it'),
              body: W('host.importing-replaces-the-library-s-nm', { nm: nm }),
              on: function () { done(true); }, cancel: function () { done(false); } });
          });
        },
      });
      })();
    }
    /* Start over… (spec §3.3): the top bar's one button opens the start screen over the design
     * on the screen, which changes nothing until a choice is made. Every choice that starts a
     * design writes the journal of the one being left first and waits for it; only when the
     * write does not land does the owner hear about it, and can go on anyway. */
    async function leaveKept() {
      if (!ses.journalUnkept || !ses.journalUnkept()) return true;   // nothing the hub does not already hold
      if (await ses.journalKeep()) return true;
      for (;;) {
        var v = await ses.offer({ title: W('host.your-changes-to-name-are-not-kept', { name: d.name }), body: '',
          buttons: [{ label: W('host.try-again'), value: 'try' }, { label: W('host.open-without-keeping-them'), value: 'open' }, { label: W('studio.cancel'), value: 'cancel' }] });
        if (v === 'try') { if (await ses.journalKeep()) return true; continue; }
        return v === 'open';
      }
    }
    // Start over… (§3.3): the bar's one button, and the start step itself once a design is being
    // edited (the two are the same door), opens the start screen over that design.
    function toStep(id) { if (id === 'start' && chosen && step !== 'start') setOverAt(step); setStep(id); }
    function openStartOver() { toStep('start'); setStartPick(''); }

    if (!ses.hubOrb()) return h('div', { className: 'st-sheet' }, h('div', { className: 'st-sheet-in' },
      h('h2', null, W('host.title-theme-editor', { title: A.title })), h('div', { className: 'ui-mut' }, W('host.open-this-editor-from-orb-manager'))));

    var paceNow = size.state === 'done' && size.key === keyOf(d) ? paces[paceKey(size.key, view)] : null;
    var verdict = T.fit(Object.assign({}, A.fit(d, view), paceNow && paceNow.done && paceNow.est ? { pace: paceNow.est, want: paceNow.want } : {}));
    var vw0 = S.verdictWords(verdict), sz = H.sizeWords(size, root.GorbBake && root.GorbBake.THEME_UPLOAD_MAX), fit = S.fitProps(verdict, W('host.fit-tip', { note: vw0.note, size: sz.line }));
    // the fit's click shows its three readings: the moving layers, the frame rate, the size
    fit = Object.assign({}, fit, { text: W('host.fit-and-size', { fit: fit.text, size: sz.short }),
      panel: [{ label: W('host.live-rows'), text: W('fit.note', { rows: verdict.rows, cap: verdict.cap }) },
        { label: W('host.frame-rate'), text: size.state === 'done' ? H.paceWords(paceNow) : W('host.when-the-size-is-measured') },
        { label: W('host.size'), text: sz.line }] }, sz.over ? { dot: 'var(--danger)' } : {});

    /* ---- the right pane: the step's fields, the start's hint, or Render ---- */
    var K = S.fieldKit({ drafts: drafts, refresh: redraw, scope: function () { return step; } });
    var right;
    if (step === 'render') right = h('div', { className: 'hs-list' },
      h(S.RenderPanel, {
        // the live size and each paceBy view's rate lead the Render step, in every app
        blocks: [
          { title: W('host.size'), body: h('span', null, sz.line), over: sz.over, tip: W('host.the-theme-baked-again-a-moment-after') },
          { title: W('host.frame-rate'), tip: W('host.what-each-view-holds-on-the-orb'),
            body: paceRows(d).map(function (g, gi) {
              return h('div', { key: gi, className: 'hs-pace' }, g.label ? h('span', { className: 'ui-mut' }, g.label) : null,
                g.rows.map(function (r, i) {
                  var pz = size.state === 'done' && size.key === keyOf(d) ? paces[paceKey(size.key, r[1])] : null;
                  return h('span', { key: i }, h('i', null, r[0]), ' ', size.state === 'done' ? H.paceWords(pz) : W('host.when-the-size-is-measured'));
                }));
            }) },
        ],
        badge: S.badgeProps(verdict, vw0.note),
        save: { on: saveLib, note: W('host.keep-name-in-the-library', { name: d.name }), tip: W('host.keep-this-design-in-the-hub-library') },
        send: { on: send, note: W('host.save-name-bake-it-and-store-it-on', { name: d.name }), tip: W('host.save-it-to-the-hub-library-bake-it') },
        downloads: [
          { label: W('host.export-orbtheme'), note: W('host.bake-it-and-save-the-file-where-you'), on: exportTheme, title: W('host.the-same-orbtheme-send-to-orb-bakes') },
        ],
      }));
    else if (step === 'start') right = h('div', { className: 'hs-list' }, h('div', { className: 'ui-mut' },
      (A.startNote ? W('host.start-new-from-one-of-the-app-s', { map: list(A.steps).map(function (s) { return s[1]; }).join(', '), startnote: A.startNote }) : W('host.start-new-from-one-of-the-app-s-2', { map: list(A.steps).map(function (s) { return s[1]; }).join(', ') }))));
    else {
      var fields = [];
      if (PN.right) right = PN.right(paneCtx());
      else try { fields = A.fields(step, Object.assign({ d: d, K: K, upd: upd, set: setD, base: base, say: say, getIn: getIn, view: view, env: env, ui: ui, setUi: setUi }, geoOf(geo, view))) || []; }
      catch (e) { fields = [K.Nt('', W('host.this-step-could-not-be-drawn-why', { why: err(e) }))]; }
      if (!PN.right) right = h('div', { className: 'hs-list' }, h(S.Fields, { fields: fields }));
    }

    /* ---- the left pane: the app's parts ---- */
    var items = list(A.parts).map(function (x) { return { id: x.id, band: 'parts', label: x.label, movable: false }; });
    var partOf = function (id) { return list(A.parts).filter(function (x) { return x.id === id; })[0] || {}; };
    var lit = (list(A.parts).filter(function (x) { return x.id === step || list(x.also).indexOf(step) >= 0; })[0] || {}).id || step;
    var eyes = A.eyes !== false;
    var left = items.length ? h(S.Layers, { title: W('host.parts'), rows: S.layerRows(items, {
      sel: lit, heads: { parts: W('host.bottom-to-top') },
      icon: function (it) { return partOf(it.id).icon || ''; },
      note: function (it) { var n = partOf(it.id).note; try { return n ? n(d) : ''; } catch (e) { return ''; } },
      hidden: function (it) { return eyes && !!hidden[it.id]; }, move: function () { return { ok: false, reason: W('host.these-parts-keep-their-order') }; },
      onMove: function () {}, pick: function (it) { if (STEPS.some(function (s) { return s[0] === it.id; })) setStep(it.id); },
      eyeTip: function (it) { return (!eyes ? '' : (hidden[it.id] ? W('host.show-it-in-the-preview') : W('host.hide-it-in-the-preview-the-bake'))); },
      toggleEye: function (it) { if (!eyes) return; var n = Object.assign({}, hidden); n[it.id] = !n[it.id]; setHidden(n); },
      drag: { start: function () {}, over: function () {}, drop: function () {}, end: function () {} },
    }) }) : null;

    /* ---- the start sheet: Start fresh, the templates, the library, import ---- */
    var drawThumb = function (k, c) {
      if (!c) return;
      var paint = function (im) { var x = c.getContext('2d'); x.clearRect(0, 0, c.width, c.height); x.drawImage(im, 0, 0, c.width, c.height); };
      var tk = k + '|' + (A.pictureKey ? A.pictureKey() : '');
      if (thumbs[tk] && thumbs[tk].im) { paint(thumbs[tk].im); return; }
      if (!thumbs[tk]) thumbs[tk] = { p: A.picture(made(A, k), 192).then(function (im) { thumbs[tk].im = im; return im; }) };
      thumbs[tk].p.then(paint, function () { /* the tile stays dark */ });
    };
    // a fresh start replaces the app's unsaved new design: asked first when it holds steps (§3.6).
    // Opened over a design (Start over…, §3.3) it writes that design's journal first and waits,
    // and the status line names the design being left as it is left.
    var fresh = function (go) {
      var over = overAt;
      (async function () {
        if (over && !(await leaveKept())) return;
        var J = ses.journal && ses.journal(), leftName = over && J && !J.dead ? (J.name || '') : '';
        // Asked over a design (Start over…) it is asked whatever the boot read said: the write that
        // has just landed may itself be steps to ask about, and beforeFresh reads the slot again.
        if (ses.freshNeedsAsk() || over) {
          var yes = await ses.beforeFresh({ save: async function () { return ses.saveDraft({ name: d.name, doc: await ses.doc(true), thumb: await thumbOf(d) }); } });
          if (!yes) return;
        }
        go(over, leftName);
      })();
    };
    // the line a start says: the sheet's own, or Start over…'s (§3.3), which tells the owner the
    // design they left is safe (and, when it is an unsaved one, only that a new one was started)
    function started(over, leftName, what) {
      if (!over) return what === null ? W('host.a-new-blank-design') : W('host.starting-from-what-continue-when-you', { what: what });
      return leftName ? W('host.started-a-new-app-from-what-name', { app: A.title.toLowerCase(), what: what, name: leftName })
        : W('host.started-a-new-app-from-what', { app: A.title.toLowerCase(), what: what });
    }
    var keepClose = function () { setStep(overAt || first); setOverAt(null); setChosen(true); };
    var pick = function (k, what) { fresh(function (over, leftName) { setD(made(A, k)); ses.restart({ from: 'template:' + k }); say(started(over, leftName, what)); if (over) { setOverAt(null); setChosen(true); setStep(first); } }); };
    // What the bar's button and the Start screen it opens speak with: the button is the app's own
    // “Start over…”, and the screen carries the quiet way back to the design on the screen (spec §3.3).
    var startOver = {
      on: openStartOver, title: W('host.start-over'), note: W('host.open-the-start-screen-again'),
      keep: { on: keepClose, label: W('host.sheet-keep') }
    };
    // the start (§8.10): four ways, one at a time; New goes straight to editing. An app that
    // registers a `recommend` gets the prototype's sheet instead (§3.2): three cards, a gallery
    // of six presets drawn at random, and the experts line.
    var recT = A.recommend ? tmpl(A, A.recommend) : null;
    var sheet = step === 'start' ? h(S.StartFlow, {
      title: W('host.start-a-title-theme', { title: A.title.toLowerCase() }),
      pick: startPick, setPick: setStartPick,
      sheet: recT ? {
        eyebrow: W('host.sheet-eyebrow', { title: A.title.toLowerCase() }),
        heading: W('host.sheet-heading'),
        line: W('host.sheet-line', { title: A.title.toLowerCase() }),
        reco: { key: recT.key, name: recT.name, tag: W('host.sheet-recommended'), note: recT.note,
          tip: W('host.start-from-name-note', { name: recT.name, note: recT.note }),
          draw: function (c) { drawThumb(recT.key, c); },
          on: function () { fresh(function (over, leftName) { setD(made(A, recT.key)); ses.restart({ from: 'template:' + recT.key }); say(started(over, leftName, recT.name)); setOverAt(null); setChosen(true); setStep(first); }); } },
        myDesigns: { title: W('host.sheet-my-designs'), note: W('host.sheet-my-designs-note', { title: A.title.toLowerCase() }), on: function () { setStartPick('library'); } },
        openFile: { title: W('host.sheet-open-file'), note: W('host.sheet-open-file-note') },
        galleryLine: W('host.sheet-gallery', { title: A.title.toLowerCase() }),
        gallery: galleryOf(A).map(function (t) {
          // one press starts from that template, straight to editing (the sheet has no Continue)
          return { key: t.key, name: t.name, short: t.note, tip: W('host.start-from-name-note', { name: t.name, note: t.note }),
            draw: function (c) { drawThumb(t.key, c); },
            on: function () { fresh(function (over, leftName) { setD(made(A, t.key)); ses.restart({ from: 'template:' + t.key }); say(started(over, leftName, t.name)); setOverAt(null); setChosen(true); setStep(first); }); } };
        }),
        experts: { lead: W('host.sheet-experts'), label: W('host.sheet-empty-case'), note: A.blank.note || '',
          on: function () { fresh(function (over, leftName) { setD(made(A, 'blank')); ses.restart({ from: 'blank' }); say(started(over, leftName, over ? W('host.blank') : null)); setOverAt(null); setChosen(true); setStep(first); }); } },
        keep: overAt ? { label: W('host.sheet-keep'), on: keepClose } : null
      } : null,
      keep: recT || !chosen || !overAt ? null : { label: W('host.sheet-keep'), on: keepClose },
      fresh: { note: A.blank.note || W('host.a-blank-design-every-part-present'),
        on: function () { fresh(function (over, leftName) { setD(made(A, 'blank')); ses.restart({ from: 'blank' }); say(started(over, leftName, over ? W('host.blank') : null)); setOverAt(null); setChosen(true); setStep(first); }); } },
      tiles: list(A.templates).map(function (t) {
        return { key: t.key, name: t.name, short: t.note, tip: W('host.start-from-name-note', { name: t.name, note: t.note }),
          cls: d.base === t.key ? 'on' : '', draw: function (c) { drawThumb(t.key, c); }, on: function () { pick(t.key, t.name); } };
      }),
      library: {
        rows: S.libraryRows(ses.library(), { version: ses.version(), armed: mineDel, arm: setMineDel,
          meta: function (m) {
            var t = m.design && tmpl(A, m.design.base), jl = m.journal && m.journal.steps ? W('host.unsaved-changes-waiting', { n: m.journal.steps }) + ' · ' : '';
            return (t ? t.name + ' · ' : '') + jl;
          },
          open: function (nm) { (async function () {            // opened over a design (Start over…): the screen steps aside as a pick's does
            if (chosen && !(await leaveKept())) return;
            if (await ses.openEntry(nm)) { if (overAt) { setOverAt(null); setChosen(true); setStep(first); } }
          })(); }, forget: function (nm, what) { ses.forgetEntry(nm, what); } }),
        empty: W('host.nothing-saved-yet-this-list-holds') },
      importFile: { accept: '.orbtheme,.orbdesign,.json', on: function (e) { var fl = e.target.files[0]; e.target.value = ''; if (fl) importFile(fl); } },
      foot: (ses.unsavedSlot && ses.unsavedSlot() ? [{ label: ses.carryLabel((function (f) { var t = /^template:/.test(f || '') && tmpl(A, f.slice(9)); return t ? t.name : ''; })(ses.unsavedSlot().from)), carry: true,
        on: function () { ses.carryOn(false).then(function (okd) { if (okd) { setChosen(true); setStep(first); } }); } }] : [])
        .concat([{ label: W('host.continue-with-name', { name: d.name }), primary: true, on: function () { setChosen(true); setStep(first); } }]),
    }) : null;

    /* ---- the stage's controls: the app's views, as it declares them ---- */
    var g = vw.glass(), tool = vw.tool();
    var pickView = function (k, v) { setView(function (o) { var n = Object.assign({}, o); n[k] = v; return n; }); };
    var viewCtl = list(A.views).map(function (w) {
      if (w.show && !w.show(d, env)) return null;
      var opts = optsOf(w, d, env, geo), on = !w.active || w.active(view);
      if (!opts.length) return null;
      var cur = opts.some(function (o) { return o[0] === view[w.key]; }) ? view[w.key] : opts.length ? opts[0][0] : null;
      var tip = on ? (w.tip || w.label || '') : (w.idle || '');
      var ctl = w.kind === 'select' || (w.kind === 'place' && opts.length > 4)
        ? h('select', { value: String(cur), disabled: !on, style: { width: '12em', flex: '0 0 auto', opacity: on ? 1 : 0.45 }, title: tip,
            onChange: function (e) { var o = opts.filter(function (x) { return String(x[0]) === e.target.value; })[0]; if (o) pickView(w.key, o[0]); } },
            opts.map(function (o) { return h('option', { key: String(o[0]), value: String(o[0]) }, o[1]); }))
        : h('span', { title: on ? '' : tip, style: { opacity: on ? 1 : 0.45, pointerEvents: on ? 'auto' : 'none' } }, h(S.Seg, { opts: opts.map(function (o) {
            return { label: o[1], tip: o[2] || tip, cls: cur === o[0] ? 'on' : '', pick: function () { pickView(w.key, o[0]); } };
          }) }));
      return h('span', { key: w.key, className: 'hs-view' }, w.label ? h('span', { className: 'ui-mut st-lab' }, w.label) : null, ctl);
    });
    var what = (A.play && A.play.what) || W('host.the-preview');
    var cursor = P && P.cursor ? P.cursor(pc()) : undefined;

    return h(S.Frame, null,
      h(S.TopBar, {
        back: function () { try { root.parent.postMessage({ type: 'theme.close' }, '*'); } catch (e) { /* not framed */ } },
        backTip: W('host.back-to-the-themes-page'), crumb: A.title,
        name: chosen ? { value: d.name, placeholder: W('host.theme-name'), title: W('host.the-theme-s-name-on-the-orb'), onChange: function (e) { upd('name', e.target.value); } } : null,
        // nav 'list' (clock-bench-phase1 §5.2): the app's list does the navigating, so the steps
        // are a compact Go to menu; without it, the step tabs
        steps: chosen && A.nav !== 'list' ? STEPS.map(function (s) { return { label: s[1], cls: s[0] === step ? 'on' : '', pick: function () { if (s[0] === 'start') setStartPick(''); toStep(s[0]); } }; }) : [],
        goTo: chosen && A.nav === 'list' ? { label: W('host.go-to'), tip: W('host.go-to-tip'), value: step,
          opts: STEPS.map(function (s) { return { v: s[0], label: s[1] }; }),
          pick: function (v) { if (v === 'start') setStartPick(''); if (STEPS.some(function (s) { return s[0] === v; })) toStep(v); } } : null,
        undo: chosen ? { on: function () { ses.undo(); }, tip: W('host.undo'), op: ses.undoStack.length ? 1 : 0.35 } : null,
        redo: chosen ? { on: function () { ses.redo(); }, tip: W('host.redo'), op: ses.redoStack.length ? 1 : 0.35 } : null,
        extra: chosen && step !== 'start' ? [{ label: startOver.title, title: startOver.note, on: startOver.on }] : [],
        saved: chosen && ses.journalStatus ? ses.journalStatus() : null,
        fit: chosen ? (A.nav === 'list' ? Object.assign({}, fit, { go: { label: W('host.open-render'), tip: W('host.open-render-tip'), on: function () { setStep('render'); } } }) : fit) : null, primary: chosen ? { label: W('host.send-to-orb'), on: send, title: W('host.bake-and-send-this-theme') } : null,
      }),
      h(S.Pane, { side: 'left' }, chosen ? (PN.left ? PN.left(paneCtx()) : left) : null),
      h(S.Stage, null,
        h(S.Glass, Object.assign({ status: status, onDismiss: function () { say(''); } }, g),
          PN.stage ? PN.stage(Object.assign(paneCtx(), { size: g.size })) :
          h('canvas', { ref: canvasRef, width: G, height: G, onPointerDown: onDown, onPointerMove: onMove, onPointerUp: onUp, onPointerCancel: onUp,
            style: { width: g.size + 'px', height: g.size + 'px', cursor: cursor, touchAction: P ? 'none' : undefined } })),
        sheet,
        PN.overlay && step !== 'start' ? PN.overlay(paneCtx()) : null,
        h(S.ScreenPanel, vw.panel()),
        // the upper row is what the preview shows: the frame clock and the app's views; it is
        // always there once an app plays, so the controls never move under the pointer
        A.play || viewCtl.some(Boolean) ? h(S.Toolbar, {
          play: A.play ? { icon: playing && playOn ? '❚❚' : '▶', label: playOn ? (playing ? W('host.pause-what', { what: what }) : W('host.play-what', { what: what })) : (A.play.idle || W('host.what-does-not-move-in-this-view', { what: what })),
            on: function () { if (playOn) setPlaying(!playing); } } : null,
        }, viewCtl) : null,
        // the lower is how it is shown: the view of the glass, the render, this screen
        h(S.Toolbar, {
          view: tool.view, zoom: tool.zoom, screen: vw.toolScreen(),
          render: A.layers ? T.RENDERS.map(function (r) { return { label: r[1], tip: r[2], cls: r[0] === rend ? 'on' : '', pick: function () { setRend(r[0]); } }; }) : null,
          wipe: A.layers && rend === 'compare' ? { value: wipe, on: function (e) { setWipe(+e.target.value); } } : null,
        }, PN.tool ? PN.tool(paneCtx()) : null)),
      h(S.Pane, { side: 'right' }, right),
      h(S.OpeningModal, { line: ses.opening }),
      h(S.SendModal, S.sendProps(sending, status, function () { sender.cancel(); })),
      h(S.DupModal, S.dupProps(dup, function () { sender.replace(); }, function () { sender.dismiss(); })),
      h(S.Confirm, Object.assign({ open: !!ask }, ask || {})));
  }

  H.Editor = Editor;
  // the app's module calls this once; the page mounts the editor on it
  H.register = function (app) {
    H.app = app;
    S.words.app = app && app.slug || '';
    var el = typeof document !== 'undefined' && document.getElementById('root');
    if (el && !H.mounted) { H.mounted = true; root.ReactDOM.createRoot(el).render(h(Editor, { app: app })); }
  };
})(typeof window !== 'undefined' ? window : globalThis);
