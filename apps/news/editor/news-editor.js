/* news-editor.js — the news app's part of its theme editor (docs/news-app.md §7; the flights
 * editor's pattern, theme-editor-kit-plan §8).
 *
 * Orb Manager owns the page (host@1): the start step, the library, import, the Render step, the
 * stage, history, the fit and the send. What is the news app's is here, registered with OrbHost:
 * the design and its fields, the parts list, and the preview: the glass as the orb shows the
 * selected look, drawn with the theme's own glyphs and laid out by the app's own layout (news-
 * layout.js), over the bundled stories (the words file's news.sample.*), at true size, on the
 * list (3, 5 or 10 on the glass), a story's card, or a message. Every word is the words file's. */
(function (root) {
  'use strict';
  var B = root.NewsBake, Lay = root.NewsLayout;
  var G = 466, ROW_CAP = 64;
  var NW = function (key, vars) { var S = root.OrbStudio; return S && typeof S.words === 'function' ? S.words('news')(key, vars) : key; };
  var NL = function (key) { var S = root.OrbStudio; return S && typeof S.words === 'function' ? S.words('news').label(key) : key; };
  var clone = function (o) { return JSON.parse(JSON.stringify(o)); };
  var FONT_ACCEPT = '.woff2,.woff,.ttf,.otf,font/woff2,font/woff,font/ttf,font/otf';

  // a design's identity for the preview's parts, without hashing a picture's or a font's whole bytes every frame
  function keyOf(d) {
    return JSON.stringify(d, function (k, v) { return typeof v === 'string' && v.length > 256 ? v.length + ':' + v.slice(-64) : v; });
  }
  // a picture read from a file, at most 1024 px on its longer side (the kit's fitter, as every editor's)
  function readPicture(f) {
    var S = root.OrbStudio;
    if (S && typeof S.fitPicture === 'function') return S.fitPicture(f, { max: B.PICTURE_MAX }).then(function (r) { return r.dataUrl; });
    return Promise.reject(new Error(NW('news.bake.picture-unreadable')));
  }

  /* ---- the fields ---- */
  // the steps, as main.c's blocks group them, and the part of the design each edits
  var STEPS = [['plate', 'news.step.plate'], ['masthead', 'news.step.masthead'], ['headlines', 'news.step.headlines'],
    ['sources', 'news.step.sources'], ['card', 'news.step.card'], ['footer', 'news.step.footer']];
  var PART_OF = { plate: 'plate', masthead: 'masthead', headlines: 'head', sources: 'meta', card: 'card', footer: 'footer' };
  var PREFIX = { masthead: 'news.mast', headlines: 'news.head', sources: 'news.meta', card: 'news.card', footer: 'news.foot' };
  var SIZE_OF = { masthead: 'title', headlines: 'head', sources: 'meta', card: 'card', footer: 'foot' };

  function faceOpts(d) {
    var own = (d.fonts || []).filter(function (r) { return r && B.isOwn(r.id); }).map(function (r) { return { v: r.id, label: NW('news.own.label', { name: B.nameClean(r.name) }) }; });
    return B.FACES.map(function (f) { return { v: f, label: f }; }).concat(own);
  }
  function fields(step, c) {
    var d = c.d, K = c.K, upd = c.upd, setD = c.set, base = c.base || {}, say = c.say, getIn = c.getIn;
    var opt = function (pairs) { return pairs.map(function (p) { return { v: p[0], label: p[1] }; }); };
    var C = function (key, path) {
      var v = getIn(d, path);
      return K.Co(NL(key), v, function (nv) { upd(path, nv); }, '', path, { noAuto: true, preset: getIn(base, path), addr: path });
    };
    var px = function (key, path, range) { var v = +getIn(d, path); return K.Rg(NL(key), v, range[0], range[1], 1, function (nv) { upd(path, Math.round(nv)); }, NW('news.px', { n: v })); };
    var onOff = function (key, path) { return K.Ch(NL(key), getIn(d, path) ? 'on' : 'off', opt([['on', NW('news.on')], ['off', NW('news.off')]]), function (v) { upd(path, v === 'on'); }); };
    var out = [];
    if (step === 'plate') {
      var P = d.plate;
      out.push(K.Ch(NL('news.plate.kind'), P.kind, opt([['gradient', NW('news.plate.kind.gradient')], ['flat', NW('news.plate.kind.flat')], ['picture', NW('news.plate.kind.picture')]]), function (v) { upd('plate.kind', v); }));
      if (P.kind === 'gradient') { out.push(C('news.plate.centre', 'plate.centre')); out.push(C('news.plate.rim', 'plate.rim')); }
      if (P.kind === 'flat') out.push(C('news.plate.colour', 'plate.centre'));
      if (P.kind === 'picture') {
        out.push(K.Fi(NL('news.plate.picture'), function (e) {
          var f = e.target.files && e.target.files[0]; if (!f) return;
          readPicture(f).then(function (v) { upd('plate.picture', v); }, function (er) { say(er && er.message ? er.message : String(er)); });
        }, P.picture ? NW('news.plate.picture-set') : NW('news.plate.picture-none'), null, function (pk) { if (pk && pk.url) upd('plate.picture', pk.url); }));
        out.push(C('news.plate.under', 'plate.centre'));
      }
      out.push(onOff('news.plate.rings', 'plate.rings'));
      if (P.rings) out.push(C('news.plate.ring', 'plate.ring'));
      readings(out, c);
      return out;
    }
    var part = PART_OF[step], pre = PREFIX[step];
    if (!part) return out;
    var o = d[part];
    if (step === 'masthead') {
      out.push(K.Tx(NL('news.mast.text'), o.text, function (v) { upd('masthead.text', String(v).replace(/[^\x20-\x7E]/g, '').slice(0, B.MAST_MAX)); }));
      var cut = mastCut(c);
      if (cut) out.push(K.Nt('', NW('news.mast.cut', { text: cut })));
    }
    out.push(K.Sl(NL(pre + '.face'), B.faceKnown(o.face) ? o.face : B.DEFAULT_FACE, faceOpts(d), function (v) { upd(part + '.face', v); }));
    out.push(K.Fi(NL('news.own.font'), function (e) {
      var f = e.target.files && e.target.files[0]; if (f) addOwn(c, part, { file: f });
    }, '', FONT_ACCEPT, function (pk) { if (pk && pk.url) addOwn(c, part, { dataUrl: pk.url, name: pk.name }); }));
    out.push(K.Ch(NL(pre + '.bold'), o.bold ? 'bold' : 'regular', opt([['regular', NW('news.weight.regular')], ['bold', NW('news.weight.bold')]]), function (v) { upd(part + '.bold', v === 'bold'); }));
    out.push(px(pre + '.size', part + '.px', B.SIZES[SIZE_OF[step]]));
    if (step === 'masthead') {
      out.push(C('news.mast.top', 'masthead.top'));
      out.push(C('news.mast.foot', 'masthead.foot'));
      out.push(K.Ch(NL('news.mast.rule'), o.rule, opt([['short', NW('news.mast.rule.short')], ['double', NW('news.mast.rule.double')], ['none', NW('news.mast.rule.none')]]), function (v) { upd('masthead.rule', v); }));
      if (o.rule !== 'none') out.push(C('news.mast.rule-colour', 'masthead.ruleColour'));
    }
    if (step === 'headlines') {
      out.push(px('news.head.small', 'head.small', B.SIZES.small));
      out.push(C('news.head.ink', 'head.ink'));
      out.push(C('news.head.accent', 'head.accent'));
    }
    if (step === 'sources') { out.push(C('news.meta.colour', 'meta.colour')); out.push(C('news.meta.warning', 'meta.warning')); }
    if (step === 'card') {
      out.push(C('news.card.ink', 'card.ink'));
      out.push(onOff('news.card.rule', 'card.rule'));
      if (o.rule) out.push(C('news.card.rule-colour', 'card.ruleColour'));
      var fp = B.fontPlan(B.complete(d));
      if (fp.own) out.push(K.Nt('', NW('news.card.own-note')));
    }
    if (step === 'footer') { out.push(C('news.foot.colour', 'footer.colour')); out.push(C('news.foot.warning', 'footer.warning')); }
    var bt = c.ui && c.ui.built && c.ui.built.key === keyOf(d) ? c.ui.built.b : null;
    if (bt && (step === 'headlines' || step === 'sources')) B.listFit(bt.fc).forEach(function (t) { out.push(K.Nt('', NW('news.bake.list-too-tall', t))); });
    readings(out, c);
    return out;
  }
  // what the theme costs the orb while the app shows, once the design is built
  function readings(out, c) {
    var bt = c.ui && c.ui.built && c.ui.built.key === keyOf(c.d) ? c.ui.built.b : null;
    if (!bt) return;
    out.push(c.K.Rd(NL('news.read.memory'), NW('news.read.kb', { kb: Math.round(B.psramOf(bt) / 1024) })));
    out.push(c.K.Rd(NL('news.read.fonts'), NW('news.read.fonts-n', { n: bt.fonts.length })));
  }
  // the masthead as the orb will show it, when it does not fit its box; else ''
  function mastCut(c) {
    var bt = c.ui && c.ui.built && c.ui.built.key === keyOf(c.d) ? c.ui.built.b : null;
    if (!bt) return '';
    var f = bt.fc.f[Lay.F.TITLE], t = bt.d.masthead.text;
    var r = Lay.ntWrap(f, t, [Math.min(Lay.TITLE_W, Lay.lineW(Lay.Y.TITLE_Y, f.lh))], 1, 224);
    return r.text !== t ? r.text : '';
  }
  function addOwn(c, part, src) {
    B.ownAdd(src, c.d.fonts || []).then(function (r) {
      if (r.error) { c.say(NW(r.error, r.vars)); return; }
      c.set(function (o) {
        var n = clone(o);
        n.fonts = (n.fonts || []).filter(function (x) { return x && x.id !== r.key; }).concat([r.rec]);
        n[part].face = r.key;
        return n;
      });
      c.say(NW('news.own.added', { name: r.name }));
    });
  }

  /* ---- the preview ---- */
  var PER = [[0, 'news.view.three', 3], [1, 'news.view.five', 5], [2, 'news.view.ten', 10]];
  // what a part's eye hides on the stage: its labels by slot, and its rows
  var HIDES = { plate: { plate: true }, masthead: { slots: [20], mast: true }, headlines: { slots: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 22, 26], mark: true },
    sources: { slots: [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 23, 27] }, card: { slots: [24, 31, 32, 33, 34], rule: true }, footer: { slots: [21, 25] } };
  function viewOf(v) {
    var shows = v && v.shows || 'list', story = +((v && v.story) || 0);
    if (shows === 'card') return { kind: 'card', sel: story };
    if (shows === 'message') return { kind: 'message', l1: NW('news.orb.offline'), l2: NW('news.orb.offline-2'), tone2: Lay.T.WARNING };
    var trouble = v && v.foot === 'trouble';
    return { kind: 'list', ladder: +((v && v.per) || 0), sel: story,
      foot: trouble ? NW('news.orb.feeds-failing', { t: '10:42', n: 2 }) : NW('news.orb.updated', { t: '10:42' }), footTone: trouble ? Lay.T.WARNING : Lay.T.QUIET };
  }
  // the glass drawn: the plate, then the rows and labels main.c poses for the screen
  function frame(b, v, hidden) {
    var list = B.samples(v && v.stories), h = {}, slots = {};
    Object.keys(hidden || {}).forEach(function (k) { if (hidden[k] && HIDES[k]) { Object.assign(h, HIDES[k]); (HIDES[k].slots || []).forEach(function (s) { slots[s] = true; }); } });
    var s = B.screenOf(b, viewOf(v), list), plan = Lay.stagePlan(s, b.fc, b.lab, B.PAD);
    var rgba = h.plate ? new Uint8Array(G * G * 4) : new Uint8Array(b.plate);
    var over = function (p, at) {
      if (!p || !at) return;
      var x0 = at[0] - (p.w >> 1), y0 = at[1] - (p.h >> 1);
      for (var y = 0; y < p.h; y++) for (var x = 0; x < p.w; x++) {
        var gx = x0 + x, gy = y0 + y, i = (y * p.w + x) * 4, a = p.rgba[i + 3] / 255;
        if (!a || gx < 0 || gy < 0 || gx >= G || gy >= G) continue;
        var o = (gy * G + gx) * 4;
        for (var k = 0; k < 3; k++) rgba[o + k] = Math.round(p.rgba[i + k] * a + rgba[o + k] * (1 - a));
        rgba[o + 3] = 255;
      }
    };
    if (!h.mast) over(b.mast, plan.extras.mast);
    if (!h.rule) over(b.rule, plan.extras.rule);
    if (!h.mark) over(b.dot, plan.extras.mark);
    plan.labels.forEach(function (it) {
      if (it.body ? slots[24] : slots[it.slot]) return;
      var box = b.lab[it.slot];
      if (!box) return;
      var t = box.tones[it.tone & 3], f = b.fonts[t === B.NONE ? box.tones[0] : t];
      Lay.compose(rgba, G, G, box.x, it.y, box.w, box.h, B.PAD, f, it.text);
    });
    for (var i = 3; i < rgba.length; i += 4) if (!h.plate) rgba[i] = 255;
    return rgba;
  }
  function draw(x, d, c) {
    var k = keyOf(d), b = c.part('built', k, function () { return B.built(B.complete(d)); });
    if (!b) return;
    if (!(c.ui && c.ui.built && c.ui.built.key === k) && c.setUi) c.setUi(function (u) { return Object.assign({}, u, { built: { key: k, b: b } }); });
    var vk = k + '|' + JSON.stringify(c.view || {}) + '|' + JSON.stringify(c.hidden || {}), m = c.memo;
    // drawn again for a new view or a new build (while a build is pending the last one stands, so
    // the key alone would keep the old picture once the new build lands)
    if (m.newsKey !== vk || m.newsB !== b || !m.newsImg) {
      var px = frame(b, c.view, c.hidden), im = x.createImageData(G, G);
      im.data.set(px);
      m.newsImg = im; m.newsKey = vk; m.newsB = b;
    }
    x.putImageData(m.newsImg, 0, 0);
  }
  // the design drawn small, for the start's tiles and the library: the list on the glass
  async function picture(d, size) {
    var b = await B.built(B.complete(d)), px = frame(b, { shows: 'list' }, {});
    var c = document.createElement('canvas'); c.width = c.height = G;
    var x = c.getContext('2d'), im = x.createImageData(G, G);
    im.data.set(px); x.putImageData(im, 0, 0);
    if (!size || size === G) return c;
    var o = document.createElement('canvas'); o.width = o.height = size;
    o.getContext('2d').drawImage(c, 0, 0, size, size);
    return o;
  }

  var app = {
    slug: 'news', title: NW('news.app-title'), schema: B.SCHEMA,
    check: function (x) { var why = B.checkDesign(x); return why ? NW(why) : null; },
    complete: B.complete,
    blank: { note: NW('news.blank-note'), make: function () { return B.preset('blank'); } },
    get templates() {
      var tab = ((root.OrbData || {})['templates:news@en'] || {}).names || {};
      return B.STARTS.map(function (k) {
        var w = tab[k] || {};
        return { key: k, name: w.name || B.PRESETS[k].name, note: w.note || '', make: function () { return B.preset(k); } };
      });
    },
    get recommend() { return ((root.OrbData || {})['templates:news@en'] || {}).recommend || undefined; },
    start: 'scope',
    depth: function (step) { var T = (root.OrbData || {})['depth:news']; return (T && T[step]) || null; },
    depthTitles: { look: NW('news.depth.look'), fine: NW('news.depth.fine'), wm: NW('news.depth.wm'),
      fineTip: NW('news.depth.fine-tip'), wmTip: NW('news.depth.wm-tip') },
    picture: picture,
    steps: STEPS.map(function (s) { return [s[0], NW(s[1])]; }),
    // the steps are a Go to menu and the parts list reaches every one (the clock's and flights' choice)
    nav: 'list',
    parts: [
      { id: 'plate', label: NW('news.step.plate'), icon: '◎', note: function (d) { return NW('news.part.' + (d.plate && d.plate.kind || 'gradient')); } },
      { id: 'masthead', label: NW('news.step.masthead'), icon: 'N', note: function (d) { return d.masthead ? d.masthead.text : ''; } },
      { id: 'headlines', label: NW('news.step.headlines'), icon: 'H', note: function (d) { return partNote(d.head); } },
      { id: 'sources', label: NW('news.step.sources'), icon: 's', note: function (d) { return partNote(d.meta); } },
      { id: 'card', label: NW('news.step.card'), icon: '▤', note: function (d) { return partNote(d.card); } },
      { id: 'footer', label: NW('news.step.footer'), icon: '_', note: function (d) { return partNote(d.footer); } },
    ],
    fields: fields,
    views: [
      { key: 'shows', label: NW('news.view.shows'), tip: NW('news.view.shows-tip'), init: 'list',
        options: [['list', NW('news.view.list'), NW('news.view.list-tip')], ['card', NW('news.view.card'), NW('news.view.card-tip')], ['message', NW('news.view.message'), NW('news.view.message-tip')]] },
      { key: 'per', label: NW('news.view.per'), tip: NW('news.view.per-tip'), init: 0,
        show: function () { return true; }, active: function (v) { return !v || !v.shows || v.shows === 'list'; },
        options: PER.map(function (p) { return [p[0], NW(p[1]), NW('news.view.per-n', { n: p[2] })]; }) },
      { key: 'story', label: NW('news.view.story'), tip: NW('news.view.story-tip'), kind: 'select', init: 0,
        active: function (v) { return !v || v.shows !== 'message'; },
        options: function () { return B.samples().slice(0, 8).map(function (s, i) { return [i, NW('news.view.story-n', { n: i + 1 }), s.title]; }); } },
      { key: 'foot', label: NW('news.view.foot'), tip: NW('news.view.foot-tip'), init: 'ok',
        active: function (v) { return !v || !v.shows || v.shows === 'list'; },
        options: [['ok', NW('news.view.foot-ok'), NW('news.view.foot-ok-tip')], ['trouble', NW('news.view.foot-trouble'), NW('news.view.foot-trouble-tip')]] },
    ],
    // the news pages (v1916-editors K3): the list, one opened story's card, the message; the kit
    // draws them as the preview's Page switcher, and In turn plays them as a slide show
    pages: { key: 'shows' },
    /* the motion its designs record (motion-preview-design.md): the list, the knob stepping down
     * it, then the third story opened, every story and outlet made up (news.scene.*) */
    scene: function () {
      var at = function (shows, story, hold) { return { page: shows, hold: hold, view: { stories: 'scene', story: story } }; };
      return [at('list', 0, 1800), at('list', 1, 700), at('list', 2, 900), at('card', 2, 3600)];
    },
    draw: draw,
    bake: function (d, o) { return B.bake(d, o); },
    // nothing on a news theme moves but the words the app writes: rows against the stage's cap
    fit: function (d) {
      var fp = B.fontPlan(B.complete(d)), x = B.complete(d);
      return { rows: 1 + fp.fonts.length + 28 + (fp.own ? 4 : 0) + 1 + (x.card.rule ? 1 : 0) + (x.masthead.rule !== 'none' ? 1 : 0) + 1, cap: ROW_CAP };
    },
  };
  function partNote(o) { return o ? NW('news.part.size', { face: B.isOwn(o.face) ? ((B.OWN[o.face] || {}).name || o.face) : o.face, n: o.px }) : ''; }

  root.NewsEditor = { app: app, fields: fields, frame: frame, viewOf: viewOf, keyOf: keyOf, STEPS: STEPS };
  if (root.OrbHost) root.OrbHost.register(app);
})(typeof window !== 'undefined' ? window : globalThis);
