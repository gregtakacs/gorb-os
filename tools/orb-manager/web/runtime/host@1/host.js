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
 *     scene(d),                      // optional: the motion the editor records beside a bake, as
 *                                    // steps [{page, t, hold, view}] (H.sceneFor): what each frame
 *                                    // shows (`view`, over the views' first options), at what time
 *                                    // (t, ms of the frame clock) and how long it is held (ms)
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
  H.SEND_PANEL_POLL_MS = 3000;
  H.PACE_BASE = 60; H.PACE_MS = 500; H.PACE_WARM_MS = 1000;
  /* a view's measured rate, said: '~12 of 20 fps', 'still', 'measuring…' */
  H.paceWords = function (p) {
    if (!p || p.pending) return W('host.measuring');
    if (p.still) return W('host.still-nothing-moves');
    if (p.why) return W('host.not-measured-why', { why: p.why });
    // v1.9.5: an app whose gears step slower than its hands says both
    return p.gears ? W('host.est-of-want-fps-gears', { est: p.est, want: p.want, gears: p.gears }) : W('host.est-of-want-fps', { est: p.est, want: p.want });
  };
  /* v1.9.5: the gear rate an app's fit names ({gears}), when it differs from the hands' rate; else 0.
   * An app that names none keeps the readout it has. */
  function gearsOf(f, pace) {
    var g = f && +f.gears, p = pace != null ? +pace : f && +f.pace;
    return g > 0 && isFinite(g) && Math.abs(g - p) > 1e-6 ? g : 0;
  }
  H.gearsOf = gearsOf;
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
   * about six to a row). The shuffle is the host's, on Math.random (a suite can seed it).
   * v1.9.5 (owner): ONE shuffle per editor load. It had run inside the render, so every render of
   * the sheet dealt a new handful: Start over showed the sheet and then shuffled it again as it
   * re-rendered. The handful is kept by the app's slug for the page's life (a reload is a new
   * load); the templates it names are read fresh, so a renamed one shows its new name. */
  var START_GALLERY = 6, galleryMemo = {};
  H.START_GALLERY = START_GALLERY;
  H.shuffleGallery = function (A) {
    var ts = list(A.templates).filter(function (t) { return t.key !== A.recommend; });
    for (var i = ts.length - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)), x = ts[i]; ts[i] = ts[j]; ts[j] = x; }
    return ts.slice(0, START_GALLERY);
  };
  function galleryOf(A) {
    var k = (A && A.slug) || '', keys = galleryMemo[k];
    var ts = keys ? keys.map(function (key) { return tmpl(A, key); }).filter(Boolean) : null;
    // a template gone since the shuffle (none in a page's life today) deals the handful again
    if (!ts || ts.length !== keys.length) { ts = H.shuffleGallery(A); galleryMemo[k] = ts.map(function (t) { return t.key; }); }
    return ts;
  }
  H.galleryOf = galleryOf;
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

  /* ---- the preview every editor shares (v1916-editors-design §2, app-platform-plan §73) ----
   * Pages (K3): an app names the view that is its page, pages: {key, hold}; that view's options
   * are its pages. The kit draws it as the Page switcher beside play and Render, not on the
   * scenario row. An app with no pages, or one, is an app of one page (the clock): no switcher.
   * H.previewOf(A, d) is the plan the stage draws from, and what a test reads:
   *   {pageKey, pages: [[value, label, tip]], turn (two pages or more: In turn is offered),
   *    render (Design / Panel / Split: every app that draws on the host's canvas), play} */
  H.HOLD_MS = 3000;
  H.previewOf = function (A, d, env, geo) {
    var pk = A && A.pages && typeof A.pages.key === 'string' ? A.pages.key : null;
    var w = pk ? list(A.views).filter(function (x) { return x.key === pk; })[0] : null;
    var pages = w ? optsOf(w, d, env || {}, geo) : [];
    var own = A && A.panes && A.panes.stage;
    return { pageKey: w ? pk : null, pages: pages, turn: pages.length > 1, play: !!(A && A.play),
      render: !!(A && A.draw && !own) };
  };
  // how long In turn (and a recorded scene) holds a page: pages.hold, a number or {page: ms}
  H.holdOf = function (A, page) {
    var hd = A && A.pages ? A.pages.hold : null;
    var ms = typeof hd === 'number' ? hd : hd && typeof hd === 'object' ? hd[page] : null;
    return +ms >= 250 ? +ms : H.HOLD_MS;
  };
  /* The scene (K4): In turn as steps, [{page, t, hold}], every page once from t = 0 with the
   * frame clock running across them. The recorder reads a scene through OrbHost.scene (below),
   * never through an app: an app of one page is a scene of one step. */
  H.sceneOf = function (A, d) {
    var P = H.previewOf(A, d), t = 0;
    if (!P.pageKey || !P.pages.length) return [{ page: null, t: 0, hold: H.HOLD_MS }];
    return P.pages.map(function (o) { var s = { page: o[0], t: t, hold: H.holdOf(A, o[0]) }; t += s.hold; return s; });
  };
  /* The recorded scene (motion-preview-design.md, "Every app records its motion"): the steps an
   * app scripts with scene(d), each [{page, t, hold, view}], made safe. A step's page is a value
   * of the page view (or null), its view the scene's own view keys over the views' first options
   * (a made-up story, a time, a cursor), its hold the ms the strip holds the frame, 40 to 5000 as
   * the recorder's holds are, and its t the frame clock, by default the holds before it (the
   * scene in real time). An app that scripts none records nothing: [] (its pages in turn are
   * In turn's, H.sceneOf). At most 48 steps, the strip's own cap. */
  H.SCENE_MAX = 48; H.SCENE_HOLD = [40, 5000];
  H.sceneFor = function (A, d) {
    var raw = null;
    try { raw = A && typeof A.scene === 'function' ? A.scene(d) : null; } catch (e) { raw = null; }
    if (!Array.isArray(raw) || raw.length > H.SCENE_MAX) return [];
    var t = 0, out = [];
    for (var i = 0; i < raw.length; i++) {
      var st = raw[i] || {}, hold = Math.round(+st.hold);
      if (!(hold >= H.SCENE_HOLD[0] && hold <= H.SCENE_HOLD[1])) return [];
      var at = st.t == null ? t : +st.t;
      if (!isFinite(at) || at < 0) return [];
      out.push({ page: st.page == null ? null : st.page, t: at, hold: hold,
        view: st.view && typeof st.view === 'object' ? Object.assign({}, st.view) : {} });
      t += hold;
    }
    return out;
  };
  /* The layers Panel blends (K2), off a frame already drawn on x: a layered app's still layers as
   * the bake stores them under its moving ones; an app without layers, the whole frame as a still.
   * drawerOf(layer) answers a function drawing that layer on a context. */
  H.layersOf = function (A, x, drawerOf) {
    var off = function (layer) {
      var oc = document.createElement('canvas'); oc.width = oc.height = G;
      var ox = oc.getContext('2d'); drawerOf(layer)(ox);
      return ox.getImageData(0, 0, G, G).data;
    };
    if (A.layers) return { under: off('under'), live: [{ px: off('live'), still: false }] };
    return { under: x.getImageData(0, 0, G, G).data, live: [] };
  };
  // Panel and Split over a frame already drawn on x, the way the orb blends its layers
  H.panelOver = function (A, x, drawerOf, o) { return T.panel(x, H.layersOf(A, x, drawerOf), o); };

  /* ---- Your colours (clock-yes-items-design §5, item 24): up to five named colours a design may
   * carry, off by default. Every colour field still holds a plain hex: a field picked from a slot
   * is linked to it, and a slot's change writes its new hex into every linked field, editor-side,
   * through the app's own colourAt / setColour (A.colourAt(d, addr), A.setColour(d, addr, hex);
   * a host-drawn app's addresses are the paths it hands c.upd, read and written here). The palette
   * is the envelope's, kept beside the app's design in the history (keys d and pal), never inside
   * it. Recolour the design is a deliberate act in the sheet alone (H.recolourPlan). ---- */
  H.PAL_MAX = 5;
  var HEXRE = /^#[0-9a-f]{6}$/i;
  var sameHex = function (a, b) { return typeof a === 'string' && typeof b === 'string' && a.toLowerCase() === b.toLowerCase(); };
  H.palBlank = function () { return { on: false, slots: [], links: {} }; };
  // a field's colour through the app (undefined: the address resolves to nothing, a part deleted)
  H.colourAt = function (A, d, addr) {
    if (A.colourAt) return A.colourAt(d, addr);
    var v = getIn(d, addr);
    return typeof v === 'string' ? v : v == null ? (addr.indexOf('.') > 0 && getIn(d, addr.slice(0, addr.lastIndexOf('.'))) != null ? '' : undefined) : undefined;
  };
  H.setColour = function (A, d, addr, hex) { return A.setColour ? A.setColour(d, addr, hex) : setIn(d, addr, hex); };
  /* a palette as the document may hold it, made safe: the first five slots with a hex (a name of
   * at most 24 characters, a role the app knows or none), links to a slot that is there and to an
   * address that still resolves; off, it holds no links */
  H.palCanon = function (p, A, d, roles) {
    var out = H.palBlank();
    if (!p || typeof p !== 'object' || Array.isArray(p)) return out;
    var keep = [], map = {};
    list(p.slots).slice(0, H.PAL_MAX).forEach(function (x, i) {
      if (!x || typeof x !== 'object' || !HEXRE.test(String(x.hex || ''))) return;
      map[i] = keep.length;
      keep.push({ name: typeof x.name === 'string' ? x.name.slice(0, 24) : '', hex: x.hex.toLowerCase(), role: typeof x.role === 'string' && (!roles || roles.indexOf(x.role) >= 0) ? x.role : '' });
    });
    out.slots = keep; out.on = p.on === true;
    if (out.on && p.links && typeof p.links === 'object' && !Array.isArray(p.links)) Object.keys(p.links).forEach(function (a) {
      var i = p.links[a];
      if (typeof i !== 'number' || !(i in map) || a.length > 200) return;
      if (d && H.colourAt(A, d, a) === undefined) return;
      out.links[a] = map[i];
    });
    return out;
  };
  // what the envelope carries: nothing while the feature was never used
  H.palOut = function (p) { return p && (p.on || p.slots.length) ? { on: !!p.on, slots: p.slots.map(function (x) { return { name: x.name, hex: x.hex, role: x.role || '' }; }), links: p.on ? Object.assign({}, p.links) : {} } : null; };
  // the links whose field no longer holds its slot's colour (edited another way, a Reset, a part
  // deleted): dropped. Answers the same object when nothing changed
  H.palReconcile = function (p, A, d) {
    if (!p || !p.on) return p;
    var n = null;
    Object.keys(p.links).forEach(function (a) {
      var sl = p.slots[p.links[a]], v = H.colourAt(A, d, a);
      if (sl && v !== undefined && sameHex(v, sl.hex)) return;
      n = n || Object.assign({}, p.links); delete n[a];
    });
    return n ? Object.assign({}, p, { links: n }) : p;
  };
  // a slot's new colour: the slot, and every field linked to it, in one design
  H.palSetSlot = function (A, d, p, i, patch) {
    var slots = p.slots.map(function (x, j) { return j === i ? Object.assign({}, x, patch) : x; }), nd = d;
    if (patch.hex && HEXRE.test(patch.hex)) Object.keys(p.links).forEach(function (a) { if (p.links[a] === i) nd = H.setColour(A, nd, a, patch.hex.toLowerCase()); });
    return { d: nd, pal: Object.assign({}, p, { slots: slots }) };
  };
  // a slot taken away: its links go, the later slots' move down one; the fields keep their hexes
  H.palDropSlot = function (p, i) {
    var links = {};
    Object.keys(p.links).forEach(function (a) { var j = p.links[a]; if (j !== i) links[a] = j > i ? j - 1 : j; });
    return Object.assign({}, p, { slots: p.slots.filter(function (x, j) { return j !== i; }), links: links });
  };
  // switching on seeds the slots once (A.paletteSeed) and links nothing; off drops every link
  H.palSwitch = function (A, d, p, on) {
    if (!on) return Object.assign({}, p, { on: false, links: {} });
    var slots = p.slots.length ? p.slots : list(A.paletteSeed ? A.paletteSeed(d) : []).filter(function (x) { return x && HEXRE.test(String(x.hex || '')); }).slice(0, H.PAL_MAX)
      .map(function (x) { return { name: String(x.name || '').slice(0, 24), hex: x.hex.toLowerCase(), role: x.role || '' }; });
    return { on: true, slots: slots, links: {} };
  };
  /* Recolour (§5): every field of a role a slot names, grouped by role, with its colour now and the
   * slot's; ticked at first unless it is "set on its own" (a hex apart from its role's most common
   * one) or already following that slot or already that colour. A field set to None is left out:
   * nothing is drawn there to colour. Answers [{role, label, slot, rows: [{addr, label, from, to,
   * tick, why}]}] */
  H.recolourPlan = function (A, d, p) {
    if (!A.colourRoles) return [];
    var roles = list(A.colourRoles(d)), names = {};
    list(A.colourRoleNames).forEach(function (r) { names[r[0]] = r[1]; });
    var groups = [];
    p.slots.forEach(function (sl, si) {
      if (!sl.role || groups.some(function (g) { return g.role === sl.role; })) return;   // the first slot naming a role colours it
      var rows = [], count = {};
      roles.filter(function (r) { return r.role === sl.role; }).forEach(function (r) {
        var v = H.colourAt(A, d, r.addr);
        if (v === undefined || v === 'none') return;
        if (HEXRE.test(v)) count[v.toLowerCase()] = (count[v.toLowerCase()] || 0) + 1;
        rows.push({ addr: r.addr, label: r.label, from: v });
      });
      var mode = null; Object.keys(count).forEach(function (k) { if (mode == null || count[k] > count[mode]) mode = k; });
      rows.forEach(function (r) {
        r.to = sl.hex;
        r.why = p.links[r.addr] === si ? 'following' : sameHex(r.from, sl.hex) ? 'same' : HEXRE.test(r.from) && mode && !sameHex(r.from, mode) ? 'own' : '';
        r.tick = r.why === '';
      });
      if (rows.length) groups.push({ role: sl.role, label: names[sl.role] || sl.role, slot: si, rows: rows });
    });
    return groups;
  };
  // the ticked rows applied: one design and the palette with each changed field linked
  H.recolourApply = function (A, d, p, groups) {
    var nd = d, links = Object.assign({}, p.links);
    groups.forEach(function (g) { g.rows.forEach(function (r) { if (!r.tick) return; nd = H.setColour(A, nd, r.addr, r.to); links[r.addr] = g.slot; }); });
    return { d: nd, pal: Object.assign({}, p, { links: links }) };
  };

  // a picture of a design on a canvas, for the recolour's before and after
  function Pic(p) {
    var ref = R.useRef(null), A = p.A;
    R.useEffect(function () {
      var c = ref.current, live = true;
      if (!c || !A.picture) return undefined;
      Promise.resolve(A.picture(p.d, 192)).then(function (im) {
        if (!live || !im || !c.getContext) return;
        var x = c.getContext('2d'); x.clearRect(0, 0, c.width, c.height); x.drawImage(im, 0, 0, c.width, c.height);
      }, function () { /* the picture stays dark */ });
      return function () { live = false; };
    }, [p.k]);
    return h('figure', { className: 'hs-pic' }, h('canvas', { ref: ref, width: 192, height: 192, 'aria-label': p.label }), h('figcaption', null, p.label));
  }

  /* the sheet: the switch, the slots (name, colour, role), and Recolour with its preview */
  function YourColours(p) {
    // the plan under review is the editor's state (p.plan, p.setPlan): a redraw keeps it
    var A = p.A, pal = p.pal, plan = p.plan, setPlan = p.setPlan;
    var roles = list(A.colourRoleNames);
    var sw = function (hex, t) { return h('i', { className: 'hs-csw', style: { background: HEXRE.test(hex || '') ? hex : 'var(--raise)' }, title: t || hex || '' }, HEXRE.test(hex || '') ? '' : 'A'); };
    if (plan) {
      var n = 0; plan.forEach(function (g) { g.rows.forEach(function (r) { if (r.tick) n++; }); });
      var after = H.recolourApply(A, p.d, pal, plan).d;
      var tick = function (gi, ri) { setPlan(plan.map(function (g, i) { return i !== gi ? g : Object.assign({}, g, { rows: g.rows.map(function (r, j) { return (ri == null ? r.why !== 'following' && r.why !== 'same' : j === ri) ? Object.assign({}, r, { tick: ri == null ? !g.rows.some(function (x) { return x.tick; }) : !r.tick }) : r; }) }); })); };
      return h('div', { className: 'st-modal', onClick: function () { setPlan(null); } },
        h('div', { className: 'hs-rec', role: 'dialog', 'aria-modal': 'true', 'aria-label': W('host.recolour-the-design'), onClick: function (e) { e.stopPropagation(); } },
          h('div', { className: 'st-mtitle' }, W('host.recolour-the-design')),
          h('p', { className: 'hs-vwhy' }, W('host.recolour-why')),
          h('div', { className: 'hs-pics' }, h(Pic, { A: A, d: p.d, k: keyOf(p.d), label: W('host.now') }), h(Pic, { A: A, d: after, k: keyOf(after), label: W('host.recoloured') })),
          plan.length ? h('div', { className: 'hs-rgroups' }, plan.map(function (g, gi) {
            var on = g.rows.some(function (r) { return r.tick; });
            return h('fieldset', { key: g.role, className: 'hs-rgroup' },
              h('legend', null, h('label', null, h('input', { type: 'checkbox', checked: on, onChange: function () { tick(gi, null); } }), ' ', g.label, ' ', sw(pal.slots[g.slot].hex, pal.slots[g.slot].name))),
              g.rows.map(function (r, ri) {
                return h('label', { key: r.addr, className: 'hs-rrow' + (r.tick ? ' on' : '') },
                  h('input', { type: 'checkbox', checked: !!r.tick, disabled: r.why === 'following' || r.why === 'same', onChange: function () { tick(gi, ri); } }),
                  h('span', { className: 'hs-rlabel' }, r.label),
                  sw(r.from), h('span', { 'aria-hidden': 'true' }, '→'), sw(r.to),
                  r.why ? h('small', { className: 'ui-mut' }, r.why === 'own' ? W('host.set-on-its-own') : r.why === 'following' ? W('host.already-following') : W('host.already-this-colour')) : null);
              }));
          })) : h('p', { className: 'hs-vwhy' }, W('host.nothing-to-recolour')),
          h('div', { className: 'st-mfoot' },
            h('button', { onClick: function () { setPlan(null); } }, W('studio.cancel')),
            h('button', { className: 'ui-primary', disabled: !n, onClick: function () { var r = plan; setPlan(null); p.recolour(r); } }, W('host.recolour-n-colours', { n: n })))));
    }
    var canRec = !!A.colourRoles && pal.on && pal.slots.some(function (x) { return x.role; });
    return h('div', { className: 'st-modal', onClick: p.close },
      h('div', { className: 'hs-pal', role: 'dialog', 'aria-modal': 'true', 'aria-label': W('host.your-colours'), onClick: function (e) { e.stopPropagation(); } },
        h('div', { className: 'st-mtitle' }, W('host.your-colours')),
        h('p', { className: 'hs-vwhy' }, W('host.your-colours-why')),
        h('label', { className: 'hs-palon' }, h('input', { type: 'checkbox', checked: pal.on, onChange: function (e) { p.setOn(e.target.checked); } }), ' ', W('host.use-your-colours-in-every-picker')),
        pal.on ? h('div', { className: 'hs-slots' }, pal.slots.map(function (x, i) {
          return h('div', { key: i, className: 'hs-slot' },
            h('input', { type: 'color', value: x.hex, onChange: function (e) { p.setSlot(i, { hex: e.target.value }); }, 'aria-label': W('host.colour-of-name', { name: x.name || W('host.colour-n', { n: i + 1 }) }) }),
            h('input', { type: 'text', value: x.name, maxLength: 24, placeholder: W('host.colour-n', { n: i + 1 }), 'aria-label': W('host.name-of-colour-n', { n: i + 1 }), onChange: function (e) { p.setSlot(i, { name: e.target.value }); } }),
            roles.length ? h('select', { value: x.role || '', 'aria-label': W('host.what-colour-n-colours', { n: i + 1 }), onChange: function (e) { p.setSlot(i, { role: e.target.value }); } },
              [h('option', { key: '', value: '' }, W('host.no-role'))].concat(roles.map(function (r) { return h('option', { key: r[0], value: r[0] }, r[1]); }))) : null,
            h('button', { className: 'ui-ghost st-sm', onClick: function () { p.dropSlot(i); }, title: W('host.remove-name', { name: x.name || W('host.colour-n', { n: i + 1 }) }), 'aria-label': W('host.remove-name', { name: x.name || W('host.colour-n', { n: i + 1 }) }) }, '×'));
        }), pal.slots.length < H.PAL_MAX ? h('button', { className: 'st-sm', onClick: p.addSlot }, W('host.add-a-colour')) : h('p', { className: 'hs-vwhy' }, W('host.five-at-most'))) : null,
        pal.on ? h('div', { className: 'hs-recgo' },
          h('button', { disabled: !canRec, onClick: function () { setPlan(H.recolourPlan(A, p.d, pal)); }, title: canRec ? W('host.recolour-tip') : A.colourRoles ? W('host.name-what-a-colour-colours') : W('host.this-editor-names-no-colour-roles') }, W('host.recolour-the-design-with-your-colours')),
          h('p', { className: 'hs-vwhy' }, A.colourRoles ? W('host.recolour-is-never-run-by-itself') : W('host.this-editor-names-no-colour-roles'))) : null,
        h('div', { className: 'st-mfoot' }, h('button', { className: 'ui-primary', onClick: p.close }, W('host.done')))));
  }
  H.YourColours = YourColours;

  /* ---- Versions (docs/specs/editor-save-design.md §2.3; clock-yes-items-design §2): the top bar's
   * Versions button opens this dialog over the editor. One row per version, newest first: its name
   * (its label, else "Version N"), a pin mark, when, and the current one marked; Rename (inline),
   * Pin / Unpin, and Use as draft on every row but the current one. History is never rewritten from
   * here: no Save over, no Delete (their doors stay for released editors). At most cap - 1 pins
   * (owner, 2026-11-28): one place is always kept for the next save. ---- */
  H.agoWords = function (at, now) {
    var s = Math.max(0, Math.round(((now || Date.now()) - (+at || 0)) / 1000));
    if (s < 60) return W('host.just-now');
    if (s < 3600) return W('host.n-min-ago', { n: Math.round(s / 60) });
    if (s < 86400) return W('host.n-h-ago', { n: Math.round(s / 3600) });
    return new Date(+at || 0).toLocaleDateString();
  };
  // the chip's age: seconds under a minute, then the words above
  H.keptAgo = function (at, now) {
    var s = Math.max(0, Math.round(((now || Date.now()) - (+at || 0)) / 1000));
    return s < 60 ? W('host.ago-s', { n: s }) : H.agoWords(at, now);
  };
  // a row's name: its label, or its number
  H.versionName = function (v) { return v.label || W('host.version-n', { n: v.n }); };
  function VersionsDialog(p) {
    var ses = p.ses, u = function (v) { return R.useState(v); };
    var stS = u({ state: 'reading', vs: null, why: '' }), st = stS[0], setSt = stS[1];
    var renS = u(null), ren = renS[0], setRen = renS[1];                 // {n, label} while renaming
    var busyS = u(false), busy = busyS[0], setBusy = busyS[1];
    var nm = p.name;
    var read = R.useCallback(function () {
      if (!ses.versionsHere() || !nm) { setSt({ state: 'done', vs: { versions: [], cap: 10 }, why: '' }); return; }
      ses.versions(nm).then(function (vs) { setSt({ state: 'done', vs: vs, why: '' }); },
        function (e) { setSt({ state: 'error', vs: null, why: err(e) }); });
    }, [nm]);
    R.useEffect(function () { read(); }, [nm, p.rev, read]);
    // Escape closes the dialog (a rename's own Escape only leaves the rename)
    R.useEffect(function () {
      if (typeof root.addEventListener !== 'function') return;
      var on = function (e) { if (e && e.key === 'Escape' && !ren) p.close(); };
      root.addEventListener('keydown', on);
      return function () { root.removeEventListener('keydown', on); };
    }, [ren]);
    var act = function (f) { return function () { if (busy) return; setBusy(true); Promise.resolve(f()).then(function () { setBusy(false); read(); }, function () { setBusy(false); read(); }); }; };
    var vs = st.vs, rows = vs ? vs.versions : [], cap = vs ? vs.cap : 10, pinCap = ses.pinCap ? ses.pinCap(vs) : cap - 1;
    var pins = rows.filter(function (v) { return v.pinned; }).length, full = pins >= pinCap, all = pins >= cap;
    var keepRen = function (v) { var l = ren.label; setRen(null); return ses.labelVersion(nm, v, { label: l }); };
    var body = [];
    if (!ses.versionsHere()) body.push(h('p', { key: 'here', className: 'st-mbody' }, ses.hubOrb() ? W('host.versions-are-kept-on-orb-studio') : W('host.versions-need-the-hub')));
    else if (st.state === 'reading') body.push(h('p', { key: 'r', className: 'st-mbody' }, W('host.reading-the-versions')));
    else if (st.state === 'error') body.push(h('p', { key: 'e', className: 'st-mbody st-warn' }, W('host.the-versions-could-not-be-read-why', { why: st.why }), ' ',
      h('button', { className: 'st-sm', onClick: read }, W('host.try-again'))));
    else if (!rows.length) body.push(h('p', { key: 'none', className: 'st-mbody' }, W('host.no-versions-yet')));
    else {
      body.push(h('ul', { key: 'list', className: 'st-vlist' }, rows.map(function (v, i) {
        var name = H.versionName(v), cur = v.current === true || (v.current === undefined && i === 0);
        var renaming = ren && ren.n === v.n;
        var pinOff = busy || !!v.missing || (!v.pinned && (full || v.version === false));
        return h('li', { key: v.n, className: cur ? 'st-vcur' : '' },
          h('span', { className: 'st-vname' },
            v.pinned ? h('span', { className: 'st-vpin', title: W('host.pinned'), 'aria-label': W('host.pinned') }, '●') : null,
            h('b', null, name), cur ? h('span', { className: 'ui-mut' }, W('host.version-current')) : null,
            h('span', { className: 'st-vwhen' }, v.missing ? W('host.file-missing') : H.agoWords(v.at))),
          h('span', { className: 'st-vacts' },
            h('button', { className: 'st-sm', disabled: busy || !!v.missing, onClick: function () { setRen({ n: v.n, label: v.label || '' }); } }, W('host.rename')),
            h('button', { className: 'st-sm', disabled: v.pinned ? busy : pinOff, 'aria-pressed': v.pinned ? 'true' : 'false', title: !v.pinned && full ? W('host.pins-full') : '',
              onClick: act(function () { return ses.labelVersion(nm, v, { pinned: !v.pinned }); }) }, v.pinned ? W('host.unpin') : W('host.pin')),
            cur ? null : h('button', { className: 'st-sm', disabled: busy || !!v.missing, title: W('host.use-as-draft-tip'),
              onClick: act(function () { return p.useVersion(v).then(function (ok) { if (ok) p.close(); }); }) }, W('host.use-as-draft'))),
          renaming ? h('span', { className: 'st-vren' },
            h('input', { type: 'text', value: ren.label, maxLength: 60, 'aria-label': W('host.new-name-for-name', { name: name }), autoFocus: true,
              onChange: function (e) { setRen({ n: v.n, label: e.target.value }); },
              onKeyDown: function (e) { if (e.key === 'Enter') act(function () { return keepRen(v); })(); else if (e.key === 'Escape') { if (e.stopPropagation) e.stopPropagation(); setRen(null); } } }),
            h('button', { className: 'ui-primary st-sm', disabled: busy, onClick: act(function () { return keepRen(v); }) }, W('host.save')),
            h('button', { className: 'st-sm', onClick: function () { setRen(null); } }, W('studio.cancel'))) : null);
      })));
      body.push(h('p', { key: 'pins', className: 'st-vline' }, W('host.pins-used', { n: Math.min(pins, pinCap), cap: pinCap })));
      if (all) body.push(h('p', { key: 'all', className: 'st-vline st-warn' }, W('host.pins-all')));
      else if (full) body.push(h('p', { key: 'full', className: 'st-vline st-warn' }, W('host.pins-full')));
    }
    return h('div', { className: 'st-modal st-vers', role: 'dialog', 'aria-modal': 'true', 'aria-label': W('host.versions-of', { name: nm || '' }), onClick: p.close },
      h('div', { onClick: function (e) { e.stopPropagation(); } },
        h('div', { className: 'st-mtitle' }, W('host.versions-of', { name: nm || '' })),
        body,
        h('p', { className: 'st-hint' }, W('host.versions-foot')),
        h('div', { className: 'st-mfoot' }, h('button', { className: 'ui-primary', onClick: p.close, autoFocus: !ren }, W('studio.close')))));
  }
  H.VersionsDialog = VersionsDialog;

  function Editor(p) {
    var A = p.app;
    var u = function (v) { return R.useState(v); };
    var STEPS = [['start', W('host.start')]].concat(list(A.steps)).concat([['render', W('host.render')]]);
    var first = list(A.steps).length ? A.steps[0][0] : 'render';
    /* where a design that has just been chosen or opened lands: the app's land(doc) when it names one
     * of its steps, else the first step. The clock lands on its Dial (the watch as it looks, nothing
     * faded), not on Movement, its first step in build order (v1.9.7, owner 2026-11-27). */
    var landOn = function (doc) {
      var l = null;
      try { l = typeof A.land === 'function' ? A.land(doc) : A.land; } catch (e) { l = null; }
      return typeof l === 'string' && list(A.steps).some(function (x) { return x[0] === l; }) ? l : first;
    };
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
    // where the editor was opened from (§ED1): one opaque token, whatever the launcher's own
    // router understands — for Orb Manager its view ids. Read once here, with the rest of the
    // address state, and never asked of the URL again: the arrow's message and its tooltip both
    // speak from this line. A token of no shape is no token; no token is today's behaviour.
    // K1 (v1.9.4): a web host names the place itself (GorbHost.from, beside its back address),
    // and its word wins over anything in the address.
    var fromS = u(function () {
      var hi = T.hostInfo ? T.hostInfo() : {};
      if (hi.kind === 'web' && hi.from) return hi.from;
      var f = q('from'); return typeof f === 'string' && /^[a-z][a-z0-9-]{0,23}$/.test(f) ? f : '';
    }), from = fromS[0];
    // K3 (v1.9.4): the top bar's main act. A web host with Send (the site, an orb on the account)
    // opens the Send panel; a web host without one downloads; the hub sends as it always has,
    // with Download beside it. The panel's state: null when shut, else {loading, error, orbs,
    // picked: {id: ticked}, busy}; while it is open the orbs are read again every few seconds, so
    // a Studio Mode turned on at the orb shows up without a press.
    var hiNow = T.hostInfo ? T.hostInfo() : { kind: 'hub', send: true };
    var sendWay = hiNow.kind === 'web' ? (hiNow.send && T.orbs ? 'panel' : 'download') : 'hub';
    var spS = u(null), sp = spS[0], setSp = spS[1];
    // N1 (v1.9.4): picks in the left pane while Render is open, counted, so an app that draws its
    // own list (the clock) can leave Render for the part just picked: paneCtx.leftPick
    var lpS = u(0), leftPick = lpS[0], setLeftPick = lpS[1];
    var spLoad = function () {
      return T.orbs.list().then(function (a) {
        setSp(function (o) {
          if (!o) return o;
          if (!a.ok) return Object.assign({}, o, { loading: false, error: a.message });
          var picked = o.picked;
          if (!picked) { picked = {}; a.orbs.forEach(function (x) { picked[x.id] = x.chosen; }); }
          return Object.assign({}, o, { loading: false, error: '', orbs: a.orbs, picked: picked });
        });
      });
    };
    R.useEffect(function () {
      if (!sp) return undefined;
      var t = setInterval(spLoad, H.SEND_PANEL_POLL_MS);
      return function () { clearInterval(t); };
    }, [!!sp]);
    var stS = u(''), status = stS[0], setStatus = stS[1];
    var actS = u(null), act = actS[0], setAct = actS[1];   // v1.9.8: a status line's one button (Undo replace)
    var viewS = u(function () { return H.viewInit(A, d); }), view = viewS[0], setView = viewS[1];
    var hidS = u({}), hidden = hidS[0], setHidden = hidS[1];
    var envS = u({}), env = envS[0], setEnv = envS[1];
    var geoS = u({ places: [], unit: 'km', read: false }), geo = geoS[0], setGeo = geoS[1];
    var uiS = u(function () { return Object.assign({}, A.ui || {}); }), ui = uiS[0], setUiS = uiS[1];
    var playS = u(true), playing = playS[0], setPlaying = playS[1];
    // the preview's plan (H.previewOf): Render for every app on the host's canvas, layered or not
    var PV0 = H.previewOf(A);
    var rendS = u(function () { var r = q('render'); return PV0.render && T.RENDERS.some(function (x) { return x[0] === r; }) ? r : 'design'; }), rend = rendS[0], setRend = rendS[1];
    // In turn (K3): the pages one after another while the preview plays; off until it is chosen
    var turnS = u(false), turn = turnS[0], setTurn = turnS[1];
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
    var delNS = u({}), delN = delNS[0], setDelN = delNS[1];      // the armed entry's version count
    var vtS = u(0), vtick = vtS[0], setVTick = vtS[1];            // versions may have changed
    // the save flow (editor-save §2): the Versions dialog, and whether a locked design's banner was closed
    var vdS = u(false), versOpen = vdS[0], setVersOpen = vdS[1];
    var lbS = u(''), lockShut = lbS[0], setLockShut = lbS[1];     // the design id whose banner was closed
    var smS = u(false), saveMenu = smS[0], setSaveMenu = smS[1];  // Save's arrow menu
    // Your colours (§5): the envelope's palette, kept beside the design in the history; the sheet
    var palS = u(H.palBlank), pal = palS[0], setPal = palS[1];
    var sheetS = u(false), palSheet = sheetS[0], setPalSheet = sheetS[1];
    var planS = u(null), palPlan = planS[0], setPalPlan = planS[1];       // Recolour's list under review
    // the two deep folds of a component-less app's pane (v192-ed FE1): the host's view state,
    // read by S.Fields as fold {fine, wm, toggle}; unused by an app that owns no depth table
    var depthFoldS = u({});
    var depthFold = { fine: !!depthFoldS[0].fine, wm: !!depthFoldS[0].wm,
      // from the state as it is now, so two folds opened before a render both stay open
      toggle: function (which) { depthFoldS[1](function (o) { var n = Object.assign({}, o); n[which] = !n[which]; return n; }); } };
    var drafts = R.useRef({}).current, memo = R.useRef({}).current, thumbs = R.useRef({}).current, parts = R.useRef({}).current;
    var clock = R.useRef({ t: 0, dt: 0 }).current, inFlight = R.useRef([]).current;
    var canvasRef = R.useRef(null), stateRef = R.useRef({}), live = R.useRef({}), motionRef = R.useRef(null);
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
    // v1.9.8: a line with a button (Undo replace): it stays twelve seconds, and the button goes with it
    var UNDO_MS = 12000;
    var sayAct = function (text, label, on) {
      setAct({ text: text, label: label, on: on }); setStatus(text); clearTimeout(fadeT.current);
      fadeT.current = setTimeout(function () { setStatus(function (cur) { return cur === text ? '' : cur; }); setAct(null); }, UNDO_MS);
    };
    var redraw = R.useCallback(function () { setTick(function (n) { return n + 1; }); }, []);
    var setUi = R.useCallback(function (x) { setUiS(function (o) { return Object.assign({}, o, typeof x === 'function' ? x(o) : x); }); }, []);
    stateRef.current = { d: d, pal: pal, status: status, sending: sending };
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
      slug: A.slug, keys: function () { return ['d', 'pal']; }, state: function () { return stateRef.current; },
      set: redraw, ready: function () { return true; }, say: say,
      restore: function (snap, text) { setD(snap.d); setPal(snap.pal || H.palBlank()); say(text); },
      // the envelope's palette (§5): what the session writes beside format and schema, none while unused
      palette: function () { return H.palOut(stateRef.current.pal); },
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
          // a design opened carries its palette, or none: a template or a file without one is off
          var np = H.palCanon(doc.palette, A, nd, list(A.colourRoleNames).map(function (r) { return r[0]; }));
          stateRef.current = Object.assign({}, stateRef.current, { pal: np });
          setD(nd); setPal(np); setChosen(true); setStep(function (s) { return s === 'start' ? landOn(nd) : s; });
        }
        return why;
      },
      // "Open them as a new design" (P1-8c): the copy's name, as the top bar's name field takes it
      rename: function (n) { setD(function (o) { return Object.assign({}, o, { name: n }); }); },
      // v1.9.7: a save under a name chosen in a sheet (a clash's free name, a copy's): the design on
      // screen takes it as the name field would, and the entry is built again once the app holds it,
      // so the file says the name it is saved under. Null when the app never takes it.
      renameTo: async function (n) {
        setD(function (o) { return Object.assign({}, o, { name: n }); });
        for (var i = 0; i < 50; i++) {
          await new Promise(function (r) { setTimeout(r, 20); });
          var dd = stateRef.current.d;
          if (!dd || dd.name !== n) continue;
          var doc = await ses.doc(true), held = A.fromDoc ? A.fromDoc(doc) : doc && doc.design;
          if (held && held.name === n) return { name: n, doc: doc, thumb: await thumbOf(dd) };
        }
        return null;
      },
      // a failed bake throws its own reason, so Rebake all names it rather than a stale status line
      bake: async function () { var r = await bakeNow(); if (!r) throw new Error(bakeWhy || W('host.the-bake-did-not-finish')); return r.bytes; },
      // C-1 (motion-design.md §5): the app's recorder, relayed the way bake is and left off
      // altogether for an app that has none — an editor release without it never posts. Unlike
      // a bake, it is never a failure: what it does not record, it answers null for.
      motion: typeof A.motion === 'function' ? async function () { try { return await A.motion(); } catch (e) { return null; } }
        // an app that scripts its scene has it recorded by the kit (recordScene, by the stage)
        : typeof A.scene === 'function' ? async function () { try { return motionRef.current ? await motionRef.current() : null; } catch (e) { return null; } } : null,
    };
    var ses = R.useMemo(function () { return T.session(CFG); }, []);
    // the migration seam (design §6.5 point 4): check-migrations injects window.GorbRunner before
    // this mounts and only that runner defines it, so in normal hub and web use this does nothing.
    R.useEffect(function () {
      if (typeof root.GorbRunner === 'function') root.GorbRunner(ses, CFG);
    }, []);
    var sender = R.useMemo(function () {
      // a send that ends may have kept the theme, folding the draft: the journal follows the entry
      return T.sender({ say: say, ask: function (x) { setDup(x); }, sending: function (x) { setSending(x); if (!x && ses.reanchor) ses.reanchor(); if (!x) setVTick(function (n) { return n + 1; }); } });
    }, []);
    // Ctrl+S / Cmd+S (editor-save §2.1, D10): the bar's Save, anywhere on the page, a text box too;
    // the browser's own Save page never opens over the editor. Registered before the undo keys
    var saveKey = R.useRef(null);
    R.useEffect(function () {
      if (!chosen || typeof root.addEventListener !== 'function') return;
      var on = function (e) {
        if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || String(e.key || '').toLowerCase() !== 's') return;
        if (e.preventDefault) e.preventDefault();
        if (saveKey.current) saveKey.current();
      };
      root.addEventListener('keydown', on);
      return function () { root.removeEventListener('keydown', on); };
    }, [chosen]);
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
    // the chip's "kept safe Ns ago" moves on while a draft stands
    var keptNow = chosen && ses.saveState ? ses.saveState().keptAt : null;
    R.useEffect(function () {
      if (!keptNow) return;
      var t = setInterval(redraw, 1000);
      return function () { clearInterval(t); };
    }, [keptNow]);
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
    R.useEffect(function () { ses.track(); }, [d, pal]);
    // a linked field that no longer holds its slot's colour (edited another way, a part's Reset,
    // a part deleted) is no longer linked; the change rides in the same history step
    R.useEffect(function () { var n = H.palReconcile(pal, A, d); if (n !== pal) setPal(n); }, [d]);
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
        // a scene (OrbHost.scene) waits for the parts in flight before it keeps a frame
        var w8 = v.then(function (r) { if (parts[name] === e) { e.value = r; redraw(); } }, function (x) { say(W('host.the-preview-could-not-draw-why', { why: err(x) })); });
        inFlight.push(w8); w8.then(function () { var i = inFlight.indexOf(w8); if (i >= 0) inFlight.splice(i, 1); });
        return e.value;               // the last one stands until the new one lands
      }
      e.value = v;
      return v;
    };
    var ctxOf = function (L, layer) {
      return Object.assign({ view: L.view, env: L.env, hidden: L.hidden, ui: L.ui, step: L.step, memo: L.memo || memo, part: part, t: clock.t, dt: clock.dt,
        layer: layer, redraw: redraw, say: say, setUi: setUi }, geoOf(L.geo, L.view));
    };
    function drawNow() {
      var c = canvasRef.current; if (!c) return;
      var L = live.current, x = c.getContext('2d');
      try {
        if (!A.draw) return;                 // an app with its own stage draws it itself
        A.draw(x, L.d, ctxOf(L, 'all'));
        if (L.rend === 'design') return;
        H.panelOver(A, x, function (layer) { var c2 = ctxOf(L, layer); return function (ox) { A.draw(ox, L.d, c2); }; }, { mode: L.rend, wipe: L.wipe });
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
    /* In turn (K3): while it is chosen and the preview plays, each page holds for its hold and
     * the next one follows, the frame clock running as on any page that moves. Pause keeps the
     * page on the glass. */
    var PV = H.previewOf(A, d, env, geo), pageNow = PV.pageKey ? view[PV.pageKey] : null;
    var turnOn = !!(chosen && turn && playing && PV.turn);
    R.useEffect(function () {
      if (!turnOn) return undefined;
      var id = setTimeout(function () {
        var ps = PV.pages, i = -1;
        ps.forEach(function (o, j) { if (o[0] === pageNow) i = j; });
        var nx = ps[(i + 1) % ps.length][0];
        setView(function (o) { var n = Object.assign({}, o); n[PV.pageKey] = nx; return n; });
      }, H.holdOf(A, pageNow));
      return function () { clearTimeout(id); };
    }, [turnOn, pageNow]);
    /* The scene (K4): OrbHost.scene(steps, {render, record}) draws each step [{page, t, hold, view}]
     * with the app's own draw at that page and that time, through Panel unless render says
     * 'design', waits for the parts the app draws asynchronously, and answers [{page, t, hold, px}]
     * (466 x 466 RGBA); render 'layers' answers each frame's Panel layers beside it, unblended, for
     * the strip recorder to blend. A recorder reads frames through it, never through an app
     * (H.sceneOf: In turn). With `record` the scene is the one a strip keeps, not the glass the
     * author is looking at: the views' first options under each step's own view, nothing hidden,
     * no step's pick drawn, none of the orb's places and none awaited (a strip is public: its
     * places are made up), a memo of its own from the first step, and the frame clock's dt the
     * time since the step before (an app that steps its life by dt, weather's rain, moves as it
     * would have). */
    H.scene = !PV.render ? null : function (steps, o) {
      var rd = o && (o.render === 'design' || o.render === 'layers') ? o.render : 'panel', pk = PV.pageKey, rec = !!(o && o.record);
      return (async function () {
        var out = [], memo1 = {}, prevT = null;
        for (var si = 0; si < list(steps).length; si++) {
          var st = steps[si] || {}, L0 = live.current, v = Object.assign({}, rec ? H.viewInit(A, L0.d) : L0.view, rec && st.view ? st.view : {});
          if (pk && st.page != null) v[pk] = st.page;
          var L = Object.assign({}, L0, { view: v }, rec ? { hidden: {}, step: null, memo: memo1,
            geo: { places: [], unit: (L0.geo && L0.geo.unit) || 'km', read: false } } : {});
          var oc = document.createElement('canvas');
          oc.width = oc.height = G;
          var x = oc.getContext('2d'), dt = rec && prevT !== null ? Math.max(0, (+st.t || 0) - prevT) : 0;
          var lay = null, drawerOf = function (layer) { var c2 = ctxOf(L, layer); return function (ox) { A.draw(ox, L.d, c2); }; };
          var once = function () {
            var keep = { t: clock.t, dt: clock.dt };
            clock.t = +st.t || 0; clock.dt = dt; dt = 0;          // a step's dt is drawn once
            try {
              x.clearRect(0, 0, G, G); A.draw(x, L.d, ctxOf(L, 'all'));
              if (rd === 'panel') H.panelOver(A, x, drawerOf, { mode: 'panel' });
              else if (rd === 'layers') lay = H.layersOf(A, x, drawerOf);   // at the step's own time
            } finally { clock.t = keep.t; clock.dt = keep.dt; }
          };
          once();
          // the faces a frame asked for, before the frame is kept (a word drawn in a fallback face is a wrong frame)
          if (rec && root.document && document.fonts && document.fonts.status !== 'loaded') { await document.fonts.ready; once(); }
          for (var k = 0; k < 20 && inFlight.length; k++) { await Promise.all(inFlight.slice()); once(); }
          var fr = { page: st.page == null ? null : st.page, t: +st.t || 0, hold: +st.hold || H.HOLD_MS, px: x.getImageData(0, 0, G, G).data };
          if (rd === 'layers') fr.layers = lay;
          out.push(fr);
          prevT = +st.t || 0;
        }
        return out;
      })();
    };
    /* The motion strip of an app that scripts its scene (A.scene): the scene recorded frame by
     * frame through theme@1's strip recorder, each frame held for its step's hold, so every app's
     * motion is recorded the same way and no app draws a strip of its own. Null when there is
     * nothing to record (no scene, no recorder, no canvas to draw on): the bake goes on without it. */
    var recordScene = async function () {
      var steps = H.sceneFor(A, live.current.d);
      if (steps.length < 2 || typeof H.scene !== 'function' || !T || typeof T.stripRecorder !== 'function') return null;
      /* a timer ticking while the strips encode off the page's thread: a headless run's virtual
       * clock (the migration runner's) jumps to the end of its budget when nothing is due, before
       * the encoder answers (the clock's recorder has its settle pump for the same reason). The
       * finest tick spends the least of that budget per real second of encoding (measured,
       * 30 frames: 4 ms spent 1.0 M virtual ms, 40 ms ten times that) */
      var awake = setInterval(function () {}, 4);
      try {
        var fr = await H.scene(steps, { render: 'layers', record: true });
        if (!fr || fr.length !== steps.length) return null;
        return await T.stripRecorder({ holds: steps.map(function (s) { return s.hold; }),
          layersFor: function (date, i) { return fr[i] ? fr[i].layers : null; } });
      } finally { clearInterval(awake); }
    };
    motionRef.current = typeof A.scene === 'function' ? recordScene : null;
    R.useEffect(function () { return function () { H.scene = null; }; }, []);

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
    /* the palette as every colour row sees it (S.fieldKit's palette): off draws today's picker */
    var palApi = {
      on: pal.on, slots: pal.slots,
      linked: function (addr) { return addr && Object.prototype.hasOwnProperty.call(pal.links, addr) ? pal.links[addr] : -1; },
      link: function (addr, i) { if (addr) setPal(function (o) { var l = Object.assign({}, o.links); l[addr] = i; return Object.assign({}, o, { links: l }); }); },
      unlink: function (addr) { setPal(function (o) { if (!Object.prototype.hasOwnProperty.call(o.links, addr)) return o; var l = Object.assign({}, o.links); delete l[addr]; return Object.assign({}, o, { links: l }); }); },
      edit: function () { setPalSheet(true); },
    };
    // K2 (v1.9.4): an app that draws its own left pane gets the parts list's head-row door too
    // (S.Layers' `start`), under the same rule as the kit's own pane: only over a design being
    // edited. The same words and the same handler as the bar's Start over… (§3.3, §ED1).
    var paneStart = function () { return chosen && step !== 'start' ? { label: W('host.start-over'), title: W('host.open-the-start-screen-again'), on: openStartOver } : null; };
    // N1 (v1.9.4): the Render pane's row for any left list, the kit's or an app's own
    var renderDoor = function () { return chosen ? { label: W('host.render'), note: W('host.render-row-note'), title: W('host.open-render-tip'), active: step === 'render', on: function () { setStep('render'); } } : null; };
    var paneCtx = function () { return Object.assign({ d: d, step: step, goStep: setStep, view: view, env: env, ui: ui, setUi: setUi, say: say, push: push, set: setD, chosen: chosen, palette: palApi, startOver: paneStart(), render: renderDoor(), leftPick: leftPick }, geoOf(geo, view)); };
    // the sheet's acts: each one history step (the design and the palette change together)
    var palDo = function (r) { setD(r.d); setPal(r.pal); };
    var palSheetProps = {
      A: A, d: d, pal: pal, plan: palPlan, setPlan: setPalPlan, close: function () { setPalSheet(false); setPalPlan(null); },
      setOn: function (on) { setPal(H.palSwitch(A, stateRef.current.d, pal, on)); say(on ? W('host.your-colours-are-on') : W('host.your-colours-are-off')); },
      setSlot: function (i, patch) { palDo(H.palSetSlot(A, stateRef.current.d, pal, i, patch)); },
      dropSlot: function (i) { setPal(H.palDropSlot(pal, i)); },
      addSlot: function () { if (pal.slots.length < H.PAL_MAX) setPal(Object.assign({}, pal, { slots: pal.slots.concat([{ name: '', hex: pal.slots.length ? pal.slots[pal.slots.length - 1].hex : S.INKS[0][0], role: '' }]) })); },
      recolour: function (plan) {
        var r = H.recolourApply(A, stateRef.current.d, pal, plan), n = 0;
        plan.forEach(function (g) { g.rows.forEach(function (x) { if (x.tick) n++; }); });
        ses.snapAt = 0;                 // one undo step of its own, and so one journal step
        palDo(r); setPalSheet(false);
        say(W('host.recoloured-n-colours', { n: n }));
      },
    };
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
        if (own && typeof own.pace === 'number' && own.want) r = Object.assign({ est: own.pace, want: own.want }, gearsOf(own) ? { gears: gearsOf(own) } : {});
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
      // the design now (stateRef): Send this version opens a version and sends it in one press
      var nm = stateRef.current.d.name;
      sender.send(nm, async function () {
        // the library keeps it first: a send the orb refuses still leaves the design on the hub
        var kept = await ses.saveDraft({ name: nm, doc: await ses.doc(true), thumb: await thumbOf(stateRef.current.d) }, true);
        // v1.9.7: a name another design holds stops the send before anything is baked or kept
        if (!kept && ses.saveRefused === 'name-held') return;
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
    // K3: the Send panel's acts. Send names the ticked orbs as this tab's target first (the site
    // keeps it on the studio session, so the panel opens with it next time), then runs the one send
    // every host has; one orb is the target by itself. Download is the Render step's export.
    function openSendPanel() { setSp({ loading: true, error: '', orbs: [], picked: null, busy: false }); spLoad(); }
    function spToggle(id) { setSp(function (o) { if (!o) return o; var p = Object.assign({}, o.picked); p[id] = !p[id]; return Object.assign({}, o, { picked: p }); }); }
    async function spSend() {
      var o = sp; if (!o || o.busy) return;
      var ids = o.orbs.length === 1 ? [o.orbs[0].id] : o.orbs.filter(function (x) { return o.picked && o.picked[x.id]; }).map(function (x) { return x.id; });
      if (!ids.length) return;
      setSp(Object.assign({}, o, { busy: true, error: '' }));
      var a = await T.orbs.target(ids, o.orbs.length);
      if (!a.ok) { setSp(function (c) { return c && Object.assign({}, c, { busy: false, error: a.message }); }); return; }
      setSp(null);
      send();
    }
    function spDownload() { setSp(null); exportTheme(); }
    async function spEnd(id) {
      setSp(function (c) { return c && Object.assign({}, c, { busy: true }); });
      var a = await T.orbs.end(id);
      setSp(function (c) { return c && Object.assign({}, c, { busy: false, error: a.ok ? '' : a.message }); });
      spLoad();
    }
    // with no orb to send to, the main act is the plain download (greg, 2026-11-26): no send dialog
    var mainAct = sendWay === 'panel' ? function () { if (sp) setSp(null); else openSendPanel(); } : sendWay === 'download' ? exportTheme : send;
    // the save flow (editor-save §2.1): the design on screen as the entry a save posts
    var entryNow = async function () { var dd = stateRef.current.d; return { name: dd.name, doc: await ses.doc(true), thumb: await thumbOf(dd) }; };
    var saving = R.useRef(false);
    async function saveNow() {
      if (saving.current) return;
      saving.current = true;
      try { await ses.saveNow(await entryNow()); } finally { saving.current = false; setVTick(function (n) { return n + 1; }); }
    }
    async function saveAsNew() { await ses.saveAsNew(await entryNow(), { prompt: true }); setVTick(function (n) { return n + 1; }); }
    async function editCopy() {
      var L = ses.lock; if (!L) return;
      await ses.saveAsNew(await entryNow(), { name: ses.copyName(L.name) }); setVTick(function (n) { return n + 1; });
    }
    function askUnlock() {
      var L = ses.lock; if (!L) return;
      var reach = { people: W('host.n-people', { n: L.saves }), orbs: W('host.n-orbs', { n: L.orbs }) };
      setAsk({ title: W('host.unlock-title', { name: L.name }), yes: W('host.unlock-yes'),
        body: h('span', null, W('host.unlock-body', reach), h('br'), h('br'), W('host.unlock-relock')),
        on: function () { setAsk(null); ses.unlock(); }, cancel: function () { setAsk(null); } });
    }
    function discardNow() { ses.discard().then(function () { setVTick(function (n) { return n + 1; }); }); }
    // the library name the design is saved under (its versions are that entry's), else the field's
    var savedNm = function () { return (ses.savedName && ses.savedName()) || stateRef.current.d.name; };
    // Y1b: the Versions panel's three acts that need the editor: an explicit save kept as a named
    // version, a version opened as one undo step, and a version opened then sent
    var useVersion = function (v) { return ses.useVersion(savedNm(), v); };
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
    var fitAsk = A.fit(d, view);
    var verdict = T.fit(Object.assign({}, fitAsk, paceNow && paceNow.done && paceNow.est ? { pace: paceNow.est, want: paceNow.want } : {}));
    // v1.9.5 (owner, "Honest readout"): an app whose gears step at another rate than its hands
    // (the clock's plan: 15 fps hands, gears 5) says both, here and in the panel's Frame rate row
    var gearsNow = verdict.known ? gearsOf(fitAsk, verdict.pace) : 0;
    if (gearsNow) verdict.gears = gearsNow;
    var vw0 = S.verdictWords(verdict), sz = H.sizeWords(size, root.GorbBake && root.GorbBake.THEME_UPLOAD_MAX), fit = S.fitProps(verdict, W('host.fit-tip', { note: vw0.note, size: sz.line }));
    // the fit's click shows its three readings: the moving layers, the frame rate, the size
    // N1/E7 (v1.9.4): the readout's first word is honest about a red dot: a refused bake says Not
    // baked and a bake an orb would refuse says Too big (over the layer cap it already says Over),
    // and the frame rate stays beside it either way
    var fitText = !verdict.fits ? W('host.fit-and-size', { fit: fit.text, size: sz.short })
      : size.state === 'error' ? (verdict.known ? (gearsNow ? W('host.fit-refused-paced-gears', { pace: verdict.pace, gears: gearsNow }) : W('host.fit-refused-paced', { pace: verdict.pace })) : W('host.fit-refused'))
      : sz.over ? (verdict.known ? (gearsNow ? W('host.fit-too-big-paced-gears', { pace: verdict.pace, gears: gearsNow, size: sz.short }) : W('host.fit-too-big-paced', { pace: verdict.pace, size: sz.short })) : W('host.fit-too-big', { size: sz.short }))
      : W('host.fit-and-size', { fit: fit.text, size: sz.short });
    fit = Object.assign({}, fit, { text: fitText,
      panel: [{ label: W('host.live-rows'), text: W('fit.note', { rows: verdict.rows, cap: verdict.cap }) },
        // E7 (v1.9.4): the rate stays when the bake is refused or not yet measured: the app's own
        // pace model answers it then, so the red dot's reason (the row above) never stands in for it
        { label: W('host.frame-rate'), text: size.state === 'done' ? H.paceWords(paceNow)
          : verdict.known ? H.paceWords({ est: verdict.pace, want: verdict.want, gears: gearsNow }) : W('host.when-the-size-is-measured') },
        { label: W('host.size'), text: sz.line }] }, sz.over ? { dot: 'var(--danger)' } : {});

    /* ---- the right pane: the step's fields, the start's hint, or Render ---- */
    var K = S.fieldKit({ drafts: drafts, refresh: redraw, scope: function () { return step; }, palette: palApi });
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
        send: { on: mainAct, note: W('host.save-name-bake-it-and-store-it-on', { name: d.name }), tip: W('host.save-it-to-the-hub-library-bake-it') },
        downloads: [
          { label: W('host.export-orbtheme'), note: W('host.bake-it-and-save-the-file-where-you'), on: exportTheme, title: W('host.the-same-orbtheme-send-to-orb-bakes') },
        ],
      }));
    else if (step === 'start') right = h('div', { className: 'hs-list' }, h('div', { className: 'ui-mut' },
      // v1.9.5 D2: what the editor is now (N1: no steps to go to, the list and three depths), not a list of steps
      (A.startNote ? W('host.start-new-from-one-of-the-app-s', { startnote: A.startNote }) : W('host.start-new-from-one-of-the-app-s-2'))));
    else {
      var fields = [];
      if (PN.right) right = PN.right(paneCtx());
      else try { fields = A.fields(step, Object.assign({ d: d, K: K, upd: upd, set: setD, base: base, say: say, getIn: getIn, view: view, env: env, ui: ui, setUi: setUi }, geoOf(geo, view))) || []; }
      catch (e) { fields = [K.Nt('', W('host.this-step-could-not-be-drawn-why', { why: err(e) }))]; }
      // FE1 (v192-ed): an app that declares `depth(step)` gets its pane folded into the three
      // depths with its own titles; with none, today's flat list (host.js's own line for the clock
      // never lands here — it owns PN.right).
      // K5 (v1916-editors): the pane says what it edits, as the clock's inspector opens
      var stepName = (STEPS.filter(function (x) { return x[0] === step; })[0] || [0, ''])[1];
      if (!PN.right) right = h('div', { className: 'hs-list' }, h(S.PaneHead, { kicker: W('host.part'), title: stepName }), h(S.Fields, { fields: fields,
        depth: A.depth ? A.depth(step) : null, depthTitles: A.depthTitles || null, fold: depthFold }));
    }

    // What the bar's button and the Start screen it opens speak with: the button is the app's own
    // “Start over…”, and the screen carries the quiet way back to the design on the screen (spec §3.3).
    // The bar's overflow item and the parts list's head row are the same door (§ED1): both are
    // wired to these two lines, so neither one holds its own copy of the reset.
    var keepClose = function () { setStep(overAt || landOn(stateRef.current.d)); setOverAt(null); setChosen(true); };
    var startOver = {
      on: openStartOver, title: W('host.start-over'), note: W('host.open-the-start-screen-again'),
      keep: { on: keepClose, label: W('host.sheet-keep') }
    };

    /* ---- the left pane: the app's parts ---- */
    // N1 (v1.9.4, owner): the Go to menu is gone, so the list reaches every step itself. A step a
    // part only names in its `also` (flights' Frames under Words) is a row of its own under that
    // part, with nothing to hide; the Render pane is the list's last row (renderDoor, also handed
    // to an app's own left pane).
    var stepIds = STEPS.map(function (s) { return s[0]; }), partIds = list(A.parts).map(function (x) { return x.id; });
    var items = [];
    list(A.parts).forEach(function (x) {
      items.push({ id: x.id, band: 'parts', label: x.label, movable: false });
      list(x.also).forEach(function (a) {
        if (partIds.indexOf(a) >= 0 || stepIds.indexOf(a) < 0 || items.some(function (i) { return i.id === a; })) return;
        items.push({ id: a, band: 'parts', label: STEPS.filter(function (s) { return s[0] === a; })[0][1], movable: false, parent: x.id, noEye: true });
      });
    });
    var partOf = function (id) { return list(A.parts).filter(function (x) { return x.id === id; })[0] || {}; };
    var lit = items.some(function (i) { return i.id === step; }) ? step : (list(A.parts).filter(function (x) { return list(x.also).indexOf(step) >= 0; })[0] || {}).id || step;
    var eyes = A.eyes !== false;
    var left = items.length ? h(S.Layers, { title: W('host.parts'), wrap: true,
      // §ED1: Start again on the spine, at the head of the parts list — one door with the bar's
      // overflow item (§3.3), so the same words and the same handler, no second copy of the
      // reset, and the same rule about when it is there: only over a design being edited.
      start: chosen && step !== 'start' ? { label: startOver.title, title: startOver.note, on: startOver.on } : null,
      rows: S.layerRows(items, {
      sel: lit, heads: { parts: W('host.bottom-to-top') },
      icon: function (it) { return partOf(it.id).icon || ''; },
      note: function (it) { var n = partOf(it.id).note; try { return n ? n(d) : ''; } catch (e) { return ''; } },
      hidden: function (it) { return eyes && !it.noEye && !!hidden[it.id]; }, move: function () { return { ok: false, reason: W('host.these-parts-keep-their-order') }; },
      onMove: function () {}, pick: function (it) { if (STEPS.some(function (s) { return s[0] === it.id; })) setStep(it.id); },
      eyeTip: function (it) { return (!eyes || it.noEye ? '' : (hidden[it.id] ? W('host.show-it-in-the-preview') : W('host.hide-it-in-the-preview-the-bake'))); },
      toggleEye: function (it) { if (!eyes) return; var n = Object.assign({}, hidden); n[it.id] = !n[it.id]; setHidden(n); },
      drag: { start: function () {}, over: function () {}, drop: function () {}, end: function () {} },
    }), render: renderDoor() }) : null;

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
          var yes = await ses.beforeFresh({ save: async function () { return ses.saveNow({ name: d.name, doc: await ses.doc(true), thumb: await thumbOf(d) }); } });
          if (!yes) return;
        }
        go(over, leftName);
        // v1.9.8: a replace the store kept says so, with its Undo
        var rp = ses.takeReplaced ? ses.takeReplaced() : null;
        if (rp) sayAct(rp.text, rp.undo, bringBack);
      })();
    };
    // v1.9.8: Undo replace, and the start screen's Bring back: the replaced design on screen again
    var bringBack = function () {
      setAct(null); say('');
      ses.bringBack().then(function (okd) { if (okd) { setOverAt(null); setChosen(true); setStep(landOn(stateRef.current.d)); } });
    };
    // the line a start says: the sheet's own, or Start over…'s (§3.3), which tells the owner the
    // design they left is safe (and, when it is an unsaved one, only that a new one was started)
    function started(over, leftName, what) {
      if (!over) return what === null ? W('host.a-new-blank-design') : W('host.starting-from-what-continue-when-you', { what: what });
      return leftName ? W('host.started-a-new-app-from-what-name', { app: A.title.toLowerCase(), what: what, name: leftName })
        : W('host.started-a-new-app-from-what', { app: A.title.toLowerCase(), what: what });
    }
    var pick = function (k, what) { fresh(function (over, leftName) { setD(made(A, k)); ses.restart({ from: 'template:' + k }); say(started(over, leftName, what)); if (over) { setOverAt(null); setChosen(true); setStep(landOn(made(A, k))); } }); };
    // the start (§8.10): the sheet for an app that registers a `recommend` (§3.2) — three cards,
    // a gallery of the app's presets, the experts line — and the plain four ways for one that
    // does not. New and the sheet's empty-case row go straight to editing.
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
          on: function () { fresh(function (over, leftName) { setD(made(A, recT.key)); ses.restart({ from: 'template:' + recT.key }); say(started(over, leftName, recT.name)); setOverAt(null); setChosen(true); setStep(landOn(made(A, recT.key))); }); } },
        myDesigns: { title: W('host.sheet-my-designs'), note: W('host.sheet-my-designs-note', { title: A.title.toLowerCase() }), on: function () { setStartPick('library'); } },
        openFile: { title: W('host.sheet-open-file'), note: W('host.sheet-open-file-note') },
        galleryLine: W('host.sheet-gallery', { title: A.title.toLowerCase() }),
        gallery: galleryOf(A).map(function (t) {
          // one press starts from that template, straight to editing (the sheet has no Continue)
          return { key: t.key, name: t.name, short: t.note, tip: W('host.start-from-name-note', { name: t.name, note: t.note }),
            draw: function (c) { drawThumb(t.key, c); },
            on: function () { fresh(function (over, leftName) { setD(made(A, t.key)); ses.restart({ from: 'template:' + t.key }); say(started(over, leftName, t.name)); setOverAt(null); setChosen(true); setStep(landOn(made(A, t.key))); }); } };
        }),
        experts: { lead: W('host.sheet-experts'), label: W('host.sheet-empty-case'), note: A.blank.note || '',
          on: function () { fresh(function (over, leftName) { setD(made(A, 'blank')); ses.restart({ from: 'blank' }); say(started(over, leftName, over ? W('host.blank') : null)); setOverAt(null); setChosen(true); setStep(landOn(made(A, 'blank'))); }); } },
        keep: overAt ? { label: W('host.sheet-keep'), on: keepClose } : null
      } : null,
      keep: recT || !chosen || !overAt ? null : { label: W('host.sheet-keep'), on: keepClose },
      fresh: { note: A.blank.note || W('host.a-blank-design-every-part-present'),
        on: function () { fresh(function (over, leftName) { setD(made(A, 'blank')); ses.restart({ from: 'blank' }); say(started(over, leftName, over ? W('host.blank') : null)); setOverAt(null); setChosen(true); setStep(landOn(made(A, 'blank'))); }); } },
      tiles: list(A.templates).map(function (t) {
        return { key: t.key, name: t.name, short: t.note, tip: W('host.start-from-name-note', { name: t.name, note: t.note }),
          cls: d.base === t.key ? 'on' : '', draw: function (c) { drawThumb(t.key, c); }, on: function () { pick(t.key, t.name); } };
      }),
      library: {
        rows: S.libraryRows(ses.library(), { version: ses.version(), armed: mineDel,
          arm: function (nm) {
            setMineDel(nm);
            if (nm && ses.versionsHere()) ses.versions(nm).then(function (vs) { setDelN(function (o) { var n = Object.assign({}, o); n[nm] = vs.versions.length; return n; }); }, function () {});
          },
          armNote: function (nm) { return delN[nm] || 0; },
          meta: function (m) {
            var t = m.design && tmpl(A, m.design.base), jl = m.journal && m.journal.steps ? W('host.unsaved-changes-waiting', { n: m.journal.steps }) + ' · ' : '';
            return (t ? t.name + ' · ' : '') + jl;
          },
          open: function (nm) { (async function () {            // opened over a design (Start over…): the screen steps aside as a pick's does
            if (chosen && !(await leaveKept())) return;
            if (await ses.openEntry(nm)) { if (overAt) { setOverAt(null); setChosen(true); setStep(landOn(stateRef.current.d)); } }
          })(); }, forget: function (nm, what) { ses.forgetEntry(nm, what); } }),
        empty: W('host.nothing-saved-yet-this-list-holds') },
      importFile: { accept: '.orbtheme,.orbdesign,.json', on: function (e) { var fl = e.target.files[0]; e.target.value = ''; if (fl) importFile(fl); } },
      foot: (ses.previousSlot && ses.previousSlot() ? [{ label: ses.previousLabel((function (f) { var t = /^template:/.test(f || '') && tmpl(A, f.slice(9)); return t ? t.name : ''; })(ses.previousSlot().from)),
        carry: true, previous: true, on: bringBack }] : []).concat(ses.unsavedSlot && ses.unsavedSlot() ? [{ label: ses.carryLabel((function (f) { var t = /^template:/.test(f || '') && tmpl(A, f.slice(9)); return t ? t.name : ''; })(ses.unsavedSlot().from)), carry: true,
        on: function () { ses.carryOn(false).then(function (okd) { if (okd) { setChosen(true); setStep(landOn(stateRef.current.d)); } }); } }] : [])
        .concat([{ label: W('host.continue-with-name', { name: d.name }), primary: true, on: function () { setChosen(true); setStep(landOn(stateRef.current.d)); } }]),
    }) : null;

    /* ---- the stage's controls: the app's views, as it declares them ---- */
    var g = vw.glass(), tool = vw.tool();
    var pickView = function (k, v) { setView(function (o) { var n = Object.assign({}, o); n[k] = v; return n; }); };
    var viewCtl = list(A.views).map(function (w) {
      if (w.show && !w.show(d, env)) return null;
      if (w.key === PV.pageKey) return null;           // the page is the preview row's (K3)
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
    /* play (K1): the frame clock of an app that moves, and In turn's slide show of the pages; an
     * app that neither moves nor has pages has no button. With nothing to play now, the button
     * says why (the app's idle line, or that this page does not move). */
    var canPlay = playOn || turnOn || (chosen && turn && PV.turn);
    var playBtn = A.play || PV.turn ? { icon: playing && (playOn || turnOn) ? '\u275a\u275a' : '\u25b6',
      label: canPlay ? (playing ? W('host.pause-what', { what: what }) : W('host.play-what', { what: what }))
        : (A.play && A.play.idle) || (PV.turn && !A.play ? W('host.page-still-pick-in-turn') : W('host.what-does-not-move-in-this-view', { what: what })),
      on: function () { if (canPlay) setPlaying(!playing); } } : null;
    var cursor = P && P.cursor ? P.cursor(pc()) : undefined;

    /* the save flow's top bar (editor-save §2.1): the chip, Save and its menu, Versions; a locked
     * design's mark and banner (§2.4) */
    var svs = chosen && ses.saveState ? ses.saveState() : null;
    var locked = !!(ses.lock && ses.lock.locked);
    var stateChip = svs ? (svs.dirty
      ? { kind: 'draft', strong: svs.from ? W('host.state-from', { n: svs.from }) : W('host.state-draft'), warn: !!svs.warn,
          rest: svs.from ? '' : svs.warn ? svs.warn : svs.keptAt ? W('host.state-kept', { ago: H.keptAgo(svs.keptAt) }) : '' }
      : { kind: 'saved', strong: W('host.state-saved'), rest: svs.version ? W('host.state-version', { n: svs.version }) : '' }) : null;
    // the chip's whole line in its tooltip (a narrow bar cuts its second half), then what Save means
    if (stateChip) stateChip.tip = stateChip.strong + (stateChip.rest ? ' \u00b7 ' + stateChip.rest : '') + '. ' + W('host.save-tip');
    var saveBar = svs ? {
      label: locked ? W('host.save-as-new') : W('host.save'), on: locked ? saveAsNew : saveNow, off: !locked && !svs.dirty,
      title: locked ? W('host.locked-tip') : svs.dirty ? W('host.save-tip') : W('host.save-nothing-tip'), more: W('host.more-ways-to-save'),
      open: saveMenu, setOpen: setSaveMenu,
      menu: [{ label: W('host.save-as-new'), note: W('host.save-as-new-note'), on: saveAsNew },
        { label: W('host.discard'), note: W('host.discard-note'), on: discardNow, off: !svs.dirty || !svs.saved }] } : null;
    saveKey.current = saveBar ? function () { if (!saveBar.off) saveBar.on(); } : null;
    var lockBar = chosen && locked && lockShut !== ses.lock.design ? h(S.LockBanner, {
      title: W('host.lock-banner-title', { name: ses.lock.name }),
      body: W('host.lock-banner-reach', { people: W('host.n-people', { n: ses.lock.saves }), orbs: W('host.n-orbs', { n: ses.lock.orbs }) }),
      copy: { label: W('host.edit-a-copy'), on: editCopy }, unlock: { label: W('host.unlock-and-edit-dots'), on: askUnlock },
      close: { label: W('host.close-banner'), on: function () { setLockShut(ses.lock.design); } } }) : null;
    return h(S.Frame, null,
      h(S.TopBar, {
        // §ED1: the arrow goes where the owner came in from and says so. A token this kit has
        // words for names that place; anything else — no token at all, or one the launcher
        // invented for its own routes — keeps the line the arrow has always carried, so it is
        // never left with no tooltip. What the click does with no token is unchanged.
        // K1 (v1.9.4): the site serves the editor as the top window (frame-ancestors 'none'), so
        // a message to the parent reaches nobody there: unframed on a web host with a back
        // address, the arrow goes to that page. Framed (the hub) it asks the launcher as before.
        back: function () {
          var hi = T.hostInfo ? T.hostInfo() : {};
          if (root.parent === root && hi.kind === 'web' && hi.back) { root.location.assign(hi.back); return; }
          try { root.parent.postMessage({ type: 'theme.close', from: from || null }, '*'); } catch (e) { /* not framed */ }
        },
        backTip: from && W.has('host.back.' + from) ? W('host.back.' + from) : W('host.back-to-the-themes-page'), crumb: A.title,
        name: chosen ? { value: d.name, placeholder: W('host.theme-name'), title: W('host.the-theme-s-name-on-the-orb'), onChange: function (e) { upd('name', e.target.value); } } : null,
        // nav 'list' (clock-bench-phase1 §5.2): the app's list does the navigating, so there are no
        // step tabs; N1 (v1.9.4, owner) took away the Go to menu that stood in for them. Without
        // a list of its own, an app keeps the step tabs
        steps: chosen && A.nav !== 'list' ? STEPS.map(function (s) { return { label: s[1], cls: s[0] === step ? 'on' : '', pick: function () { if (s[0] === 'start') setStartPick(''); toStep(s[0]); } }; }) : [],
        undo: chosen ? { on: function () { ses.undo(); }, tip: W('host.undo'), op: ses.undoStack.length ? 1 : 0.35 } : null,
        redo: chosen ? { on: function () { ses.redo(); }, tip: W('host.redo'), op: ses.redoStack.length ? 1 : 0.35 } : null,
        extra: chosen && step !== 'start' ? [{ label: startOver.title, title: startOver.note, on: startOver.on },
          { label: W('host.your-colours-button'), title: W('host.your-colours-tip'), on: function () { setPalSheet(true); } }] : [],
        state: stateChip, lock: chosen && locked ? { label: W('host.locked'), tip: W('host.locked-tip') } : null,
        versions: chosen && step !== 'start' ? { label: W('host.versions'), tip: W('host.versions-tip'), on: function () { setVersOpen(true); } } : null,
        save: saveBar,
        // the readout's panel opens Render too, for every app (N1: it was the list apps' alone)
        fit: chosen ? (step !== 'render' ? Object.assign({}, fit, { go: { label: W('host.open-render'), tip: W('host.open-render-tip'), on: function () { setStep('render'); } } }) : fit) : null,
        primary: !chosen ? null : sendWay === 'panel' ? { label: W('host.send'), title: W('host.send-panel-tip'), on: mainAct, popup: true, open: !!sp }
          : sendWay === 'download' ? { label: W('host.download'), title: W('host.download-tip'), on: mainAct }
          : { label: W('host.send'), title: W('host.bake-and-send-this-theme'), on: send },
        secondary: chosen && sendWay === 'hub' ? { label: W('host.download'), title: W('host.download-tip'), on: exportTheme } : null,
      }),
      h(S.Pane, { side: 'left', onClickCapture: function (e) {
        // N1: a pick in the list while Render is open is a way out of it (not the Render row, an
        // eye, or the head row's Start over…); the kit's own rows set their step themselves
        var t = e && e.target;
        if (step === 'render' && !(t && typeof t.closest === 'function' && t.closest('.st-lrender, .st-eye, .st-ph'))) setLeftPick(function (n) { return n + 1; });
      } }, chosen ? (PN.left ? PN.left(paneCtx()) : left) : null),
      h(S.Stage, null,
        lockBar,
        h(S.Glass, Object.assign({ status: status, act: act && act.text === status ? act : null, onDismiss: function () { say(''); } }, g),
          PN.stage ? PN.stage(Object.assign(paneCtx(), { size: g.size })) :
          h('canvas', { ref: canvasRef, width: G, height: G, onPointerDown: onDown, onPointerMove: onMove, onPointerUp: onUp, onPointerCancel: onUp,
            style: { width: g.size + 'px', height: g.size + 'px', cursor: cursor, touchAction: P ? 'none' : undefined } })),
        sheet,
        PN.overlay && step !== 'start' ? PN.overlay(paneCtx()) : null,
        h(S.ScreenPanel, vw.panel()),
        // the upper row is what the preview shows: the frame clock and the app's views; it is
        // always there once an app plays, so the controls never move under the pointer
        // (v1916-editors) the upper row is the scenario the preview is set up for: the app's own
        // views but its page; the lower is the preview every editor shares, in the clock's order:
        // the view of the glass, play, the page, Render, the split, the app's tools, this screen
        viewCtl.some(Boolean) ? h(S.Toolbar, null, viewCtl) : null,
        h(S.Toolbar, { view: tool.view, zoom: tool.zoom, screen: vw.toolScreen() },
          h(S.PreviewControls, {
            play: playBtn,
            pages: PV.pageKey && PV.turn ? { label: W('studio.page'), opts: PV.pages.map(function (o) {
              return { label: o[1], tip: o[2] || W('host.page-tip', { page: o[1] }), cls: !turn && pageNow === o[0] ? 'on' : '', pick: function () { setTurn(false); pickView(PV.pageKey, o[0]); } };
            }).concat([{ label: W('host.page-in-turn'), tip: W('host.page-in-turn-tip'), cls: turn ? 'on' : '', pick: function () { setTurn(true); setPlaying(true); } }]) } : null,
            render: PV.render ? T.RENDERS.map(function (r) { return { label: r[1], tip: r[2], cls: r[0] === rend ? 'on' : '', pick: function () { setRend(r[0]); } }; }) : null,
            wipe: PV.render && rend === 'compare' ? { value: wipe, on: function (e) { setWipe(+e.target.value); } } : null,
          }),
          PN.tool ? PN.tool(paneCtx()) : null)),
      h(S.Pane, { side: 'right' }, right),
      h(S.OpeningModal, { line: ses.opening }),
      chosen && sp ? h(S.SendPanel, { open: true, loading: sp.loading, error: sp.error, busy: sp.busy,
        orbs: sp.orbs.map(function (o) { return Object.assign({}, o, { picked: !!(sp.picked && sp.picked[o.id]) }); }),
        toggle: spToggle, end: spEnd, onSend: spSend, onDownload: spDownload, onClose: function () { setSp(null); } }) : null,
      h(S.SendModal, S.sendProps(sending, status, function () { sender.cancel(); })),
      h(S.DupModal, S.dupProps(dup, function () { sender.replace(); }, function () { sender.dismiss(); })),
      h(S.Confirm, Object.assign({ open: !!ask }, ask || {})),
      chosen && versOpen ? h(VersionsDialog, { ses: ses, name: savedNm(), rev: ses.versionsRev + ':' + vtick, useVersion: useVersion, close: function () { setVersOpen(false); } }) : null,
      palSheet && chosen ? h(YourColours, palSheetProps) : null);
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
