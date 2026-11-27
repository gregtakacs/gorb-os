/* stack.js — the composer's layer stack (D43 §2, §3), as data.
 *
 * A watch is one stack between a pinned crystal (the glass, the case) and a pinned
 * plate (the movement, the geartrain). Between them every visible layer of the design
 * has one place: the hands and the sub-dial pointers, each sub-dial face with the
 * discs it frames, the dial with what is printed on it and cut through it, and the
 * discs the dial frames. This file builds that list from a design and moves a layer
 * through it under the stacking rules; it never draws and never touches a canvas, so
 * the node suites hold every rule directly (_selftest/headless-stack.test.js).
 *
 * The stack is a VIEW of the design's own fields, not a second copy of them: depth among
 * the hands is design.order (bottom to top, the order WatchEngine draws and the bake
 * ships as depthOrder), and depth among sub-dials, and among the discs one host frames,
 * is their order in design.comps. move() answers with the new values of those fields,
 * so a preset's stack bakes exactly what the preset baked before the stack existed.
 *
 * Rules (D43 §3). R1-R7 refuse a move, by name; R8 only warns, and only when the design
 * carries the Mechanical switch (ruling 1):
 *   R1  nothing above the crystal or below the plate
 *   R2  a shadow is its hand's, never a layer of its own
 *   R3  a child stays above its host's face (a sub-dial pointer over its sub-dial, a
 *       sub-dial over the dial)
 *   R4  a disc stays below the face that frames it
 *   R5  only still layers fold into the plate, and a face folds unless something below it
 *       passes under it (P5e): liveSeq says which, and a folded face's row badges why it stayed.
 *   R6  at most 24 live rows (rowCount)
 *   R7  the dial is the face the rest is placed against; it does not move
 *   R8  coaxial order and arbors swept through: warnings
 *
 * D43 P4b: a sub-dial face may be LIFTED among the hands. It then ships as a live still
 * row at its depth instead of folding into the plate (R5's promotion), and the hands
 * below it pass under it. design.order carries the live band: the dial's own hand ids
 * and 'comp:<id>' for a lifted face, bottom first; the engine's liveSeq reads the same.
 *
 * D43 P5d: a face is a group. A sub-dial's hands are its children, like its windows:
 * they turn above its face and travel with it, lifted or not, and their order among
 * themselves is their order in design.comps. place() is the drag: it puts a layer above
 * or below any other and answers the design fields that says, or the rule that refuses
 * it -- a hand dropped into another face's group is re-hosted there. */
(function (root) {
  'use strict';

  var ROW_CAP = 24;
  // Turns per day, for coaxial order: a slower hand belongs lower on a shared arbor.
  var SPEED = { second: 1440, minute: 24, hour: 2, hours24: 1, gmt: 1, day: 1 / 7, date: 1 / 30.4, month: 1 / 365 };
  /* the clock's words (clock-words.en.js, loaded before this file): a hand's name by what it
   * shows (the `hand` family) and the fixed layers' by their kind (the `layer` family) */
  var CW = function (k, v) { var S = root.OrbStudio; return S && S.words ? S.words('clock')(k, v) : '\u2039' + k + '\u203a'; };
  var HAND_SHOWS = { hour: 1, minute: 1, second: 1, hours24: 1, gmt: 1, day: 1, date: 1, month: 1 };
  var LAYER_KINDS = { case: 1, glass: 1, dial: 1, geartrain: 1, carriage: 1, movement: 1 };
  var handName = function (shows) { return HAND_SHOWS[shows] ? CW('hand.' + shows) : ''; };

  /* the families the walk holds the words file to (§4.2): every hand a part can show, every fixed
   * layer kind */
  var FAMILIES = { hand: HAND_SHOWS, layer: LAYER_KINDS };

  function compTitle(c, E) {
    if (c.type === 'wheel') return (c.digit === 'tens' ? CW('clock.e-tens-wheel', { e: (E && E.WHEEL_SHOWS && E.WHEEL_SHOWS[c.shows]) || CW('clock.date') }) : (c.digit === 'units' ? CW('clock.e-units-wheel', { e: (E && E.WHEEL_SHOWS && E.WHEEL_SHOWS[c.shows]) || CW('clock.date') }) : CW('clock.e-wheel', { e: (E && E.WHEEL_SHOWS && E.WHEEL_SHOWS[c.shows]) || CW('clock.date') })));
    if (c.type === 'cutout') return (c.shape && c.shape !== 'window' ? CW('clock.cutout-shape', { shape: c.shape }) : CW('clock.cutout'));
    if (c.type === 'index') return CW('clock.index-e', { e: (E && E.INDEX_STYLES && E.INDEX_STYLES[c.istyle]) || CW('clock.laser') });
    if (c.type === 'subdial') return CW('clock.sub-dial');
    if (c.type === 'window') return CW('clock.e-window', { e: (E && E.SHOWS && E.SHOWS[c.shows]) || CW('clock.date') });
    if (c.type === 'moon') return CW('clock.moon-phase');
    if (c.type === 'flare') return (E && E.FLARE_ICONS && E.FLARE_ICONS[c.icon] ? CW('clock.flare-flareicons', { flareicons: E.FLARE_ICONS[c.icon] }) : CW('clock.flare'));
    if (c.show === 'balance') return CW('clock.escapement-opening');
    return CW('clock.opening');
  }

  /* A part's name: the author's own (owner, 2026-11-05: every part has one, editable), else a
   * default that reads what it is and is unique on the dial -- a second seconds sub-dial is
   * "Sub-dial · Seconds 2". Every list and every picker names a part by this one function. */
  function partName(c, comps, E) {
    if (!c) return '';
    if (c.name && String(c.name).trim()) return String(c.name).trim();
    var base = function (x) { return x.type === 'hand' ? (handName(x.shows) || CW('clock.hand')) : compTitle(x, E); };
    // counted in design order, the dial's own hands before the hands aligned to a face: the
    // centre seconds hand is "Seconds hand", a sub-dial's is "Seconds hand 2"
    var rank = function (x) { return x.type === 'hand' && x.host && x.host !== 'dial' ? 1 : 0; };
    var list = (comps || []).map(function (x, i) { return { x: x, k: rank(x) * 1e6 + i }; }).sort(function (p, q) { return p.k - q.k; });
    var b = base(c), n = 0, seen = false;
    list.forEach(function (e) {
      var x = e.x;
      if (seen) return;
      if (x === c || (x.id === c.id && x.type === c.type)) { seen = true; return; }
      if (!(x.name && String(x.name).trim()) && base(x) === b) n++;
    });
    return n ? b + ' ' + (n + 1) : b;
  }

  /* input: {
   *   comps:   design.comps (in order),
   *   hands:   [{ id, kind, sub, host, x, y, len }] the hands drawn, bottom first (WatchEngine's F.hands),
 *   order:   the full live band, bottom first: WatchEngine's handOrder with any lifted
 *            sub-dial as 'comp:<id>' in its place (design.order). It can name hands that
 *            are not drawn (a seconds hand the carriage replaces, a hand switched off),
 *            and a move keeps those in their slots so the bake's depth numbers do not shift,
   *   shadows: whether hands cast shadow twins,
   *   carriage: whether the movement has an animated carriage row,
   *   E:       WatchEngine, for names (optional)
   * } */
  function build(input) {
    var comps = input.comps || [], hands = input.hands || [], E = input.E;
    var byId = {};
    comps.forEach(function (c) { byId[c.id] = c; });
    var subs = comps.filter(function (c) { return c.type === 'subdial'; });
    // D43 P5d.3: a wheel is a disc under its face; its cutouts are its children
    var isDisc = function (c) { return c.type === 'window' || c.type === 'moon' || c.type === 'wheel'; };
    var cutoutsOf = function (w, hostKey) {
      comps.forEach(function (c) {
        if (c.type === 'cutout' && c.host === w.id)
          push({ id: 'comp:' + c.id, ref: c.id, kind: 'cutout', band: 'rows', label: partName(c, comps, E), parent: 'comp:' + w.id, host: hostKey,
                 hide: 'complications', sel: { kind: 'comp', id: c.id }, badge: (hostKey === 'dial' ? CW('clock.cut-through-the-dial') : CW('clock.cut-through-its-face')), movable: true, group: 'cuts:' + w.id });
      });
    };
    var hostOf = function (c) { return c.host && c.host !== 'dial' && byId[c.host] ? c.host : (c.host === 'plate' ? 'plate' : 'dial'); };
    var items = [];
    var push = function (it) { items.push(it); return it; };

    push({ id: 'outer', kind: 'case', label: CW('layer.case'), band: 'crystal', hide: 'outer', badge: CW('clock.crystal-overlay'), movable: false });
    // E5: the outer shine is the room light on the case and glass, drawn into the case's own
    // layer, so its row shares the case's eye; it is a row so it opens its own pane
    push({ id: 'shine', kind: 'shine', label: CW('clock.outer-shine'), band: 'crystal', hide: 'outer', badge: CW('clock.crystal-overlay'), movable: false });
    push({ id: 'glass', kind: 'glass', label: CW('layer.glass'), band: 'crystal', hide: 'glass', badge: CW('clock.crystal-overlay'), movable: false });
    // P5d.3n: an index is painted on the crystal, over the wheel it reads
    comps.forEach(function (c) {
      if (c.type !== 'index' || !byId[c.host]) return;
      push({ id: 'comp:' + c.id, ref: c.id, kind: 'index', band: 'crystal', label: CW('clock.partname-reads-partnamex', { partname: partName(c, comps, E), partnamex: partName(byId[c.host], comps, E).toLowerCase() }), parent: 'glass',
             hide: 'glass', sel: { kind: 'comp', id: c.id }, badge: CW('clock.on-the-glass'), movable: false });
    });

    var order = liveKeys(input);
    var drawnHand = {}; hands.forEach(function (h) { drawnHand[h.id] = h; });
    // D43 P5e: 'comp:<id>' in the band is a face the engine carries there, lifted or folded.
    // `lifted` below still describes POSITION (as before); input.folded says which of them ship
    // with the plate, and that is only ever visible in the badge the row carries.
    var foldIn = {}; (input.folded || []).forEach(function (id) { foldIn[id] = 1; });
    var lifted = {};
    order.forEach(function (e) { if (e.indexOf('comp:') === 0 && byId[e.slice(5)] && byId[e.slice(5)].type === 'subdial') lifted[e.slice(5)] = 1; });
    var subBlock = function (sb, live) {
      var fold = !!foldIn[sb.id];
      push({ id: 'comp:' + sb.id, ref: sb.id, kind: 'subdial', group: live ? 'live' : 'subdials', band: 'rows', label: partName(sb, comps, E),
             host: 'dial', hide: 'subdials', sel: { kind: 'comp', id: sb.id }, lifted: !!live,
             badge: (fold ? CW('clock.baked-in-nothing-passes-under-it') : (live ? CW('clock.above-the-hands-drawn-once') : (sb.transparent ? CW('clock.baked-in-open') : CW('clock.baked-in')))), movable: true });
      // its hands, top first: they turn above its face and ride it wherever it goes
      for (var q = hands.length - 1; q >= 0; q--) {
        var ph = hands[q];
        if (!ph.sub || ph.host !== sb.id) continue;
        push({ id: 'hand:' + ph.id, ref: ph.id, kind: 'pointer', group: 'ptr:' + sb.id, band: 'rows', label: partName(byId[ph.id] || { type: 'hand', shows: ph.kind }, comps, E),
               parent: 'comp:' + sb.id, handKind: ph.kind, host: 'comp:' + sb.id, shadow: casts(input, ph.id),
               hide: 'hands', sel: { kind: 'hand', id: ph.id }, badge: 'live', movable: true, pivot: [ph.x, ph.y], reach: ph.len });
      }
      comps.forEach(function (c) {
        if (c.type === 'flare' && hostOf(c) === sb.id)
          push({ id: 'comp:' + c.id, ref: c.id, kind: 'flare', band: 'rows', label: partName(c, comps, E), parent: 'comp:' + sb.id,
                 host: 'comp:' + sb.id, hide: 'subdials', sel: { kind: 'comp', id: c.id }, badge: CW('clock.printed-on-it'), movable: false });
      });
      comps.forEach(function (c) {
        if (isDisc(c) && hostOf(c) === sb.id)
          push({ id: 'comp:' + c.id, ref: c.id, kind: 'disc', group: 'discs:' + sb.id, band: 'rows', label: partName(c, comps, E),
                 parent: 'comp:' + sb.id, host: 'comp:' + sb.id, hide: 'complications', sel: { kind: 'comp', id: c.id },
                 badge: CW('clock.live-value-plate'), movable: true });
        if (c.type === 'wheel' && hostOf(c) === sb.id) cutoutsOf(c, 'comp:' + sb.id);
      });
    };
    // the live band, top of the stack first (the engine draws it bottom first): the
    // hands and any sub-dial face lifted among them
    for (var i = order.length - 1; i >= 0; i--) {
      var e = order[i];
      if (e.indexOf('comp:') === 0) { if (lifted[e.slice(5)]) subBlock(byId[e.slice(5)], true); continue; }
      var h = drawnHand[e]; if (!h || h.sub) continue;
      push({ id: 'hand:' + h.id, ref: h.id, kind: 'hand', group: 'live', band: 'rows', label: partName(byId[h.id] || { type: 'hand', shows: h.kind }, comps, E),
             handKind: h.kind, host: 'dial', shadow: casts(input, h.id),
             hide: 'hands', sel: { kind: 'hand', id: h.id }, badge: 'live', movable: true,
             pivot: [h.x, h.y], reach: h.len });
    }
    // the sub-dial faces still on the dial, top first, each with what it prints and frames
    for (var s2 = subs.length - 1; s2 >= 0; s2--) if (!lifted[subs[s2].id]) subBlock(subs[s2], false);
    // the dial: what is printed on it and cut through it rides it
    push({ id: 'dial', kind: 'dial', band: 'rows', label: CW('layer.dial'), hide: 'dial', sel: { kind: 'dial', id: 'dial' },
           badge: CW('clock.baked-in'), movable: false });
    comps.forEach(function (c) {
      if (c.type === 'flare' && hostOf(c) === 'dial')
        push({ id: 'comp:' + c.id, ref: c.id, kind: 'flare', band: 'rows', label: partName(c, comps, E), parent: 'dial', host: 'dial',
               hide: 'dial', sel: { kind: 'comp', id: c.id }, badge: CW('clock.printed-on-it'), movable: false });
      if (c.type === 'opening')
        push({ id: 'comp:' + c.id, ref: c.id, kind: 'opening', band: 'rows', label: partName(c, comps, E), parent: 'dial', host: 'dial',
               hide: 'dial', sel: { kind: 'comp', id: c.id }, badge: CW('clock.cut-through-it'), movable: false });
    });
    // the discs the dial frames, top first
    var dDiscs = comps.filter(function (c) { return isDisc(c) && hostOf(c) === 'dial'; });
    for (var k = dDiscs.length - 1; k >= 0; k--) {
      var dc = dDiscs[k];
      push({ id: 'comp:' + dc.id, ref: dc.id, kind: 'disc', group: 'discs:dial', band: 'rows', label: partName(dc, comps, E), parent: 'dial',
             host: 'dial', hide: 'complications', sel: { kind: 'comp', id: dc.id }, badge: CW('clock.live-value-plate'), movable: true });
      if (dc.type === 'wheel') cutoutsOf(dc, 'dial');
    }
    push({ id: 'geartrain', kind: 'geartrain', band: 'plate', label: input.carriage ? CW('layer.carriage') : CW('layer.geartrain'),
           hide: 'geartrain', sel: { kind: 'move', id: 'geartrain' }, badge: (input.carriage ? CW('clock.plate-bank-carriage-live') : CW('clock.plate-bank')), movable: false });
    push({ id: 'movement', kind: 'movement', band: 'plate', label: CW('layer.movement'), hide: 'movement', sel: { kind: 'move', id: 'movement' }, badge: 'plate', movable: false });
    comps.forEach(function (c) {
      if (c.type === 'flare' && hostOf(c) === 'plate')
        push({ id: 'comp:' + c.id, ref: c.id, kind: 'flare', band: 'plate', label: partName(c, comps, E), parent: 'movement', host: 'movement',
               hide: 'movement', sel: { kind: 'comp', id: c.id }, badge: CW('clock.printed-on-the-plate'), movable: false });
    });
    return items;
  }

  var find = function (items, id) { for (var i = 0; i < items.length; i++) if (items[i].id === id) return i; return -1; };

  // a refusal: its sentence, and its code (the words key) and vars, which a caller and a suite
  // read instead of the sentence (a rewording or a translation changes only the sentence)
  function why(key, vars) { return { reason: CW(key, vars), code: key, vars: vars || {} }; }

  /* Why the move of `it` across `nb` (the layer it would pass, toward `dir`: -1 up,
   * +1 down) is refused, or null if the two share a group and may trade places. */
  function refusal(it, nb, dir) {
    if (!it.movable) {
      if (it.kind === 'dial') return why('clock.r7-the-dial-is-the-face-every-other');
      if (it.kind === 'flare' || it.kind === 'opening') return (it.parent === 'dial' ? why('clock.r3-label-is-part-of-the-dial-move', { label: it.label }) : why('clock.r3-label-is-part-of-its-host-move', { label: it.label }));
      return why('clock.r1-the-crystal-and-the-plate-are');
    }
    if (!nb) return (dir < 0 ? why('clock.r1-nothing-goes-above-the-glass-and') : why('clock.r1-nothing-goes-below-the-movement'));
    if (nb.band === 'crystal') return why('clock.r1-nothing-goes-above-the-glass-and');
    if (nb.band === 'plate') return why('clock.r1-nothing-goes-below-the-movement');
    if (nb.group && nb.group === it.group) return null;
    // leaving its group: name the rule the neighbour stands for
    // the live band and the sub-dial faces trade through lifting (move() handles it)
    if (it.group === 'live' && dir > 0 && nb.kind === 'subdial') return null;
    if (it.group === 'subdials' && dir < 0 && nb.group === 'live') return null;
    if (it.kind === 'subdial' && it.lifted && dir > 0) return null;
    if (it.kind === 'pointer') return why('clock.r3-a-hand-aligned-to-a-sub-dial-sits');
    if (it.kind === 'hand' && dir > 0) return why('clock.r3-a-hand-turns-above-the-dial-so-it');
    if (it.kind === 'subdial' && dir > 0) return why('clock.r3-a-sub-dial-sits-on-the-dial-so-it');
    if (it.kind === 'cutout') return why('clock.r4-a-cutout-reveals-its-wheel-drag');
    if (it.kind === 'disc' && dir < 0) return (it.host === 'dial' ? why('clock.r4-a-disc-stays-under-the-face-that') : why('clock.r4-a-disc-stays-under-the-face-that-2'));
    if (it.kind === 'disc' && dir > 0) return why('clock.r4-a-disc-stays-with-the-face-that');
    return why('clock.r3-label-stays-with-its-host', { label: it.label });
  }

  /* One step of `id` up (dir -1) or down (+1). Returns { ok, reason } or
   * { ok: true, order?: design.order, comps?: design.comps } — the new field values. */
  function move(input, id, dir) {
    var items = build(input), i = find(items, id);
    if (i < 0) return Object.assign({ ok: false }, why('clock.no-layer-id', { id: id }));
    var it = items[i];
    if (it.kind === 'shadow') return Object.assign({ ok: false }, why('clock.r2-a-shadow-is-its-hand-s-move-the'));
    // the neighbour it would pass: a child layer outside the mover's own group (what is
    // printed on a sub-dial, the discs it frames — the mover's own or a neighbour's)
    // travels with its host, so the move passes over it to the next layer that counts
    var j = i + dir;
    while (j >= 0 && j < items.length && items[j].parent && items[j].group !== it.group) j += dir;
    var nb = items[j] || null, no = refusal(it, nb, dir);
    if (no) return Object.assign({ ok: false }, no);
    var full = liveKeys(input);
    var key = function (x) { return x.kind === 'subdial' ? 'comp:' + x.ref : x.ref; };
    if (it.group === 'live' && nb.group === 'live') {
      var a = full.indexOf(key(it)), b = full.indexOf(key(nb));
      if (a < 0 || b < 0) return Object.assign({ ok: false }, why('clock.a-layer-missing-from-the-order'));
      full[a] = key(nb); full[b] = key(it);            // the two trade slots
      return { ok: true, order: full };
    }
    if (it.group === 'live' && it.kind === 'subdial' && dir > 0) {
      // a lifted face stepping below the live band settles back on the dial
      return { ok: true, order: full.filter(function (x) { return x !== key(it); }) };
    }
    if (it.group === 'live' && dir > 0 && nb.kind === 'subdial') {
      // the lowest hand steps under a face: the face is lifted just above it
      full.splice(full.indexOf(key(it)) + 1, 0, 'comp:' + nb.ref);
      return { ok: true, order: full, lift: nb.ref };
    }
    if (it.group === 'subdials' && dir < 0 && nb.group === 'live') {
      // the top face on the dial steps up among the hands: lifted just above the lowest
      full.splice(full.indexOf(key(nb)) + 1, 0, 'comp:' + it.ref);
      return { ok: true, order: full, lift: it.ref };
    }
    // sub-dials and discs: trade the two comps' places in design.comps
    var comps = (input.comps || []).slice();
    var ca = -1, cb = -1;
    comps.forEach(function (c, n) { if (c.id === it.ref) ca = n; if (c.id === nb.ref) cb = n; });
    if (ca < 0 || cb < 0) return Object.assign({ ok: false }, why('clock.no-comp-to-trade-with'));
    var tc = comps[ca]; comps[ca] = comps[cb]; comps[cb] = tc;
    return { ok: true, comps: comps };
  }

  /* The live band, bottom first: the dial's own hands and 'comp:<id>' for each lifted
   * face. A sub-dial's hands are not in it: they ride their face. */
  function liveKeys(input) {
    var sub = {}; (input.hands || []).forEach(function (h) { if (h.sub) sub[h.id] = 1; });
    var subs = {}; (input.comps || []).forEach(function (c) { if (c.type === 'subdial') subs[c.id] = 1; });
    var out = [], seen = {};
    (input.order || (input.hands || []).map(function (h) { return h.id; })).forEach(function (e) {
      e = String(e);
      if (seen[e]) return;
      if (e.indexOf('comp:') === 0 ? subs[e.slice(5)] : !sub[e]) { out.push(e); seen[e] = 1; }
    });
    (input.hands || []).forEach(function (h) { if (!h.sub && !seen[h.id]) { out.push(h.id); seen[h.id] = 1; } });
    return out;
  }

  /* D43 P5d: the drag. Put `id` directly above or below `targetId` as the panel shows
   * them (top first), and answer the design fields that say so -- { ok, order, comps } --
   * or { ok: false, reason } naming the rule. The panel asks this for every row the
   * drag passes over, and opens a gap only where it answers ok.
   *   a hand: anywhere above the dial. Into a sub-dial's group it is re-hosted there; onto
   *     the dial's own band it turns on the dial. Dropped below a face left on the dial,
   *     every face displayed above the drop is lifted over it (P4b's lift, generalized).
   *   a sub-dial: among the hands (lifted there) or among the faces on the dial.
   *   a disc: among the discs its own face frames (R4).
   * The crystal and the plate are pinned (R1), and nothing turns under the dial (R3). */
  function place(input, id, targetId, where) {
    var items = build(input), i = find(items, id), t = find(items, targetId);
    if (i < 0 || t < 0) return Object.assign({ ok: false }, why('clock.no-such-layer'));
    if (i === t) return { ok: true, same: true };
    var it = items[i], tg = items[t], above = where !== 'below';
    if (!it.movable) return Object.assign({ ok: false }, refusal(it, null, 1));
    if (tg.band === 'crystal' && !(tg.id === 'glass' && !above)) return Object.assign({ ok: false }, why('clock.r1-nothing-goes-above-the-glass-and'));
    if (tg.band === 'crystal') { tg = items[t + 1]; above = true; }        // just under the glass is the top of the stack
    if (tg.band === 'plate') return Object.assign({ ok: false }, why('clock.r1-nothing-goes-below-the-movement'));
    var live = liveKeys(input), comps = (input.comps || []).map(function (c) { return Object.assign({}, c); });
    var byId = {}; comps.forEach(function (c) { byId[c.id] = c; });
    var faceOf = function (x) { return x.kind === 'subdial' ? x.ref : (x.parent && x.parent.indexOf('comp:') === 0 ? x.parent.slice(5) : null); };
    var lifted = function (sid) { return live.indexOf('comp:' + sid) >= 0; };
    var onDial = function (x) { return x.kind === 'dial' || x.parent === 'dial' || x.group === 'discs:dial'; };
    var face = faceOf(tg), tLive = tg.group === 'live' || (face && lifted(face));
    var keyOf = function (x) { return x.kind === 'subdial' ? 'comp:' + x.ref : x.ref; };
    // the unlifted faces displayed above a target on the dial side, top first
    var facesAbove = function (stop) { var out = []; for (var k = 0; k < stop; k++) if (items[k].kind === 'subdial' && !lifted(items[k].ref)) out.push(items[k].ref); return out; };
    var moveComp = function (cid, refId, after) {
      var c = comps.filter(function (x) { return x.id === cid; })[0];
      comps = comps.filter(function (x) { return x.id !== cid; });
      var at = -1; comps.forEach(function (x, n) { if (x.id === refId) at = n; });
      comps.splice(at < 0 ? comps.length : at + (after ? 1 : 0), 0, c);
    };
    var tIdx = function (x) { return x ? live.indexOf(keyOf(x)) : -1; };
    // re-hosted where it already stands on the dial: its polar place recomputed about the new
    // centre, the face's tilt taken out as geom() puts it in (a sub-dial sits on the dial)
    var rehost = function (c, dest) {
      var from = c.host && c.host !== 'dial' ? c.host : 'dial';
      if (dest === from) return;
      var at = function (h) { if (h === 'dial' || !byId[h]) return [233, 233, 0]; var q = byId[h], a = (+q.angle || 0) * Math.PI / 180, d = +q.dist || 0; return [233 + Math.sin(a) * d, 233 - Math.cos(a) * d, (+q.rot || 0) * Math.PI / 180]; };
      var c0 = at(from), a0 = (+c.angle || 0) * Math.PI / 180 + c0[2], d0 = +c.dist || 0, px = c0[0] + Math.sin(a0) * d0, py = c0[1] - Math.cos(a0) * d0, c1 = at(dest);
      var dx = px - c1[0], dy = py - c1[1], dd = Math.sqrt(dx * dx + dy * dy);
      c.host = dest; c.dist = Math.round(dd * 2) / 2; c.angle = dd < 0.5 ? 0 : Math.round((((Math.atan2(dx, -dy) - c1[2]) * 180 / Math.PI) % 360 + 360) % 360);
    };

    if (it.kind === 'hand' || it.kind === 'pointer') {
      var hid = it.ref, hc = byId[hid];
      if (!hc) return Object.assign({ ok: false }, why('clock.no-hand-hid', { hid: hid }));
      live = live.filter(function (e) { return e !== hid; });
      // into a face's group: the hand is aligned to that sub-dial (its layer and its centre),
      // staying where it stands on the dial (owner, 2026-11-05: a face never bounds a hand)
      var into = face && (tg.kind === 'pointer' || tg.kind === 'flare' || (tg.kind === 'subdial' && !above)) ? face : null;
      if (into) {
        if (byId[into].type !== 'subdial') return Object.assign({ ok: false }, why('clock.r3-a-hand-aligns-to-the-dial-or-to-a'));
        rehost(hc, into);
        // display is top first and design.comps bottom first: above a sibling is after it
        var sibs = comps.filter(function (x) { return x.type === 'hand' && x.host === into && x.id !== hid; });
        if (tg.kind === 'pointer') moveComp(hid, tg.ref, above);
        else if (sibs.length) moveComp(hid, sibs[sibs.length - 1].id, true);
        return { ok: true, order: live, comps: comps, host: into };
      }
      if (tg.kind === 'disc' || (onDial(tg) && !(tg.kind === 'dial' && above)))
        return Object.assign({ ok: false }, why(onDial(tg) ? 'clock.r3-a-hand-turns-above-the-dial-never' : 'clock.r3-a-hand-turns-above-its-face-never'));
      rehost(hc, 'dial');
      if (tLive) {
        var anchor = tg.kind === 'subdial' || tg.kind === 'hand' ? tg : items[find(items, 'comp:' + face)];
        var n = live.indexOf(keyOf(anchor));
        live.splice(above ? n + 1 : n, 0, hid);
        return { ok: true, order: live, comps: comps, host: 'dial' };
      }
      // below every lifted layer, on the dial side: the hand goes to the bottom of the live
      // band, and the faces displayed above the drop point are lifted over it
      var up = facesAbove(tg.kind === 'subdial' && above ? t : (tg.kind === 'dial' ? t : t)).reverse();
      live = [hid].concat(up.map(function (sid) { return 'comp:' + sid; })).concat(live);
      return { ok: true, order: live, comps: comps, host: 'dial', lift: up[0] };
    }
    if (it.kind === 'subdial') {
      var sid = it.ref;
      if (face === sid) return { ok: true, same: true };
      live = live.filter(function (e) { return e !== 'comp:' + sid; });
      if (tLive) {
        var anc = tg.kind === 'hand' ? tg : items[find(items, 'comp:' + face)];
        var m = live.indexOf(keyOf(anc));
        live.splice(above ? m + 1 : m, 0, 'comp:' + sid);
        return { ok: true, order: live, lift: sid };
      }
      if (face) { moveComp(sid, face, tg.kind === 'subdial' && above); return { ok: true, order: live, comps: comps }; }
      if (tg.kind === 'dial' && above) {
        var subsOnDial = comps.filter(function (x) { return x.type === 'subdial' && !lifted(x.id) && x.id !== sid; });
        if (subsOnDial.length) moveComp(sid, subsOnDial[0].id, false);
        return { ok: true, order: live, comps: comps };
      }
      return Object.assign({ ok: false }, why('clock.r3-a-sub-dial-sits-on-the-dial-so-it'));
    }
    if (it.kind === 'disc') {
      // the face it lands under: the one whose discs, cutouts or prints it is dropped among, or
      // a face dropped on from below (into it); a disc stays under a face, never among the hands
      var hostKey = function (x) { return x.host === 'dial' || !x.host ? 'dial' : x.host.slice(5); };
      var dest = tg.kind === 'disc' || tg.kind === 'cutout' ? hostKey(tg)
        : tg.kind === 'subdial' && !above && !lifted(tg.ref) ? tg.ref
        : tg.kind === 'dial' && !above ? 'dial'
        : (tg.kind === 'flare' || tg.kind === 'opening' || tg.kind === 'pointer') ? (tg.parent === 'dial' ? 'dial' : faceOf(tg)) : null;
      if (!dest) return Object.assign({ ok: false }, why('clock.r4-a-disc-turns-under-a-face-drop-it'));
      var dc = byId[it.ref], from = dc.host && dc.host !== 'dial' ? dc.host : 'dial';
      if (dest !== from) {
        if (dest !== 'dial' && lifted(dest)) return Object.assign({ ok: false }, why('clock.r4-that-face-is-lifted-among-the'));
        rehost(dc, dest);
      }
      if (tg.kind === 'disc') moveComp(it.ref, tg.ref, above);
      else if (tg.kind === 'cutout') moveComp(it.ref, byId[tg.ref].host, true);
      return { ok: true, comps: comps, host: dest };
    }
    if (it.kind === 'cutout') {
      // a cutout reveals the wheel it is dropped on (or the wheel of the cutout it lands beside)
      var wid = tg.kind === 'disc' && byId[tg.ref] && byId[tg.ref].type === 'wheel' ? tg.ref : tg.kind === 'cutout' ? byId[tg.ref].host : null;
      if (!wid) return Object.assign({ ok: false }, why('clock.r4-a-cutout-reveals-a-wheel-drop-it'));
      byId[it.ref].host = wid;
      if (tg.kind === 'cutout') moveComp(it.ref, tg.ref, !above);
      return { ok: true, comps: comps, host: wid };
    }
    return Object.assign({ ok: false }, refusal(it, null, 1));
  }
  // the old drop: onto a row, landing where the row is (above it when moving up)
  function moveTo(input, id, targetId) {
    var items = build(input), from = find(items, id), to = find(items, targetId);
    if (from < 0 || to < 0) return Object.assign({ ok: false }, why('clock.no-such-layer'));
    return place(input, id, targetId, to < from ? 'above' : 'below');
  }

  /* v1.9.5 (owner): the turning wheels as the mechanical check reads them, from the engine's
   * laid-out wheels (fc.lay.wheels) and the design's cutouts. Each is its footprint in its plane:
   * a disc or a ring is the annulus ri..r about its arbour; a barrel (a drum seen side on) is the
   * L x 2r rectangle about its centre, turned by trot. `plane` is the face it turns under (the dial,
   * or a sub-dial): wheels under different faces stand at different heights and never meet. `reads`
   * are the points its cutouts read it at; `z` is its depth among its plane's discs (design.comps
   * order, later above). */
  function wheelsOf(lay, comps) {
    var order = {}; (comps || []).forEach(function (c, i) { order[c.id] = i; });
    return ((lay && lay.wheels) || []).map(function (w) {
      var reads = (comps || []).filter(function (c) { return c.type === 'cutout' && c.host === w.id; }).map(function (c) {
        var at = c.at != null ? +c.at * Math.PI / 180 : w.read;
        return w.form === 'barrel' ? { x: w.x + (+c.dx || 0), y: w.y + (+c.dy || 0) }
          : { x: w.x + Math.sin(at) * w.lr + (+c.dx || 0), y: w.y - Math.cos(at) * w.lr + (+c.dy || 0) };
      });
      return { id: w.id, plane: w.host || 'dial', x: w.x, y: w.y, r: w.r, ri: w.ri || 0, form: w.form, len: w.len || 0, trot: w.trot || 0, reads: reads, z: order[w.id] || 0 };
    });
  }
  var CLEAR = 0.5;   // px two footprints may share before they are said to collide (touching is not)
  // the distances from (px, py) that a footprint covers, as [lo, hi] (a footprint is connected)
  function reach(w, px, py) {
    var d = Math.hypot(w.x - px, w.y - py);
    if (w.form !== 'barrel') return [d <= w.r ? 0 : d - w.r, d + w.r];
    var c = Math.cos(-w.trot), sn = Math.sin(-w.trot), dx = px - w.x, dy = py - w.y, lx = dx * c - dy * sn, ly = dx * sn + dy * c;
    var hx = w.len / 2, hy = w.r, ex = Math.max(0, Math.abs(lx) - hx), ey = Math.max(0, Math.abs(ly) - hy);
    return [Math.hypot(ex, ey), Math.hypot(Math.abs(lx) + hx, Math.abs(ly) + hy)];
  }
  // does a ring/disc (annulus ri..r about its arbour) meet the footprint b?
  function annulusMeets(a, b) {
    var lo, hi;
    if (b.form === 'barrel') { var rr = reach(b, a.x, a.y); lo = rr[0]; hi = rr[1]; }
    else {
      var d = Math.hypot(a.x - b.x, a.y - b.y);
      hi = d + b.r; lo = d <= b.ri ? b.ri - d : d <= b.r ? 0 : d - b.r;
    }
    return lo < a.r - CLEAR && hi > a.ri + CLEAR;
  }
  // two rectangles (barrels) by their separating axes
  function rectsMeet(a, b) {
    var corners = function (w) { var c = Math.cos(w.trot), s = Math.sin(w.trot), hx = w.len / 2, hy = w.r;
      return [[-hx, -hy], [hx, -hy], [hx, hy], [-hx, hy]].map(function (p) { return [w.x + p[0] * c - p[1] * s, w.y + p[0] * s + p[1] * c]; }); };
    var A = corners(a), B = corners(b), axes = [a.trot, a.trot + Math.PI / 2, b.trot, b.trot + Math.PI / 2];
    return axes.every(function (t) {
      var ax = Math.cos(t), ay = Math.sin(t), pa = A.map(function (p) { return p[0] * ax + p[1] * ay; }), pb = B.map(function (p) { return p[0] * ax + p[1] * ay; });
      return Math.min(Math.max.apply(null, pa), Math.max.apply(null, pb)) - Math.max(Math.min.apply(null, pa), Math.min.apply(null, pb)) > CLEAR;
    });
  }
  function footMeets(a, b) {
    if (a.form !== 'barrel') return annulusMeets(a, b);
    if (b.form !== 'barrel') return annulusMeets(b, a);
    return rectsMeet(a, b);
  }
  // is the point inside the footprint?
  function covers(w, p) { var r = reach(w, p.x, p.y); return w.form === 'barrel' ? r[0] === 0 : r[0] === 0 && Math.hypot(p.x - w.x, p.y - w.y) >= w.ri - CLEAR; }
  /* The collision rule. Two turning wheels in one plane (under the same face) collide when their
   * footprints overlap by more than CLEAR. The one exception is a stacked arbour: two wheels on one
   * arbour (centres within 1 px) stand at two heights, so they pass, provided the upper one leaves
   * every point the lower one is read at uncovered (else the lower could never be seen there). */
  function wheelClashes(wheels) {
    var out = [];
    for (var i = 0; i < wheels.length; i++) for (var j = i + 1; j < wheels.length; j++) {
      var a = wheels[i], b = wheels[j];
      if (a.plane !== b.plane || !footMeets(a, b)) continue;
      var lo = a.z <= b.z ? a : b, hi = lo === a ? b : a;
      if (Math.hypot(a.x - b.x, a.y - b.y) < 1 && !lo.reads.some(function (p) { return covers(hi, p); })) continue;
      out.push([lo.id, hi.id]);
    }
    return out;
  }

  /* R8: the mechanical warnings, only for a design with the Mechanical switch on. A
   * warning never blocks a move or a bake (D43 ruling 1). v1.9.5: and two turning wheels that
   * would collide (wheelClashes). */
  function warnings(input) {
    var hands = input.hands || [], out = [];
    var byId = {}; (input.comps || []).forEach(function (c) { byId[c.id] = c; });
    wheelClashes(input.wheels || []).forEach(function (p) {
      out.push({ rule: 'R8', id: 'comp:' + p[1], text: CW('clock.wheels-collide', { a: partName(byId[p[0]] || { id: p[0], type: 'wheel' }, input.comps || [], input.E), b: partName(byId[p[1]] || { id: p[1], type: 'wheel' }, input.comps || [], input.E) }) });
    });
    for (var lo = 0; lo < hands.length; lo++) {
      for (var hi = lo + 1; hi < hands.length; hi++) {
        var a = hands[lo], b = hands[hi];          // a is drawn below b
        var same = Math.abs(a.x - b.x) < 1 && Math.abs(a.y - b.y) < 1;
        if (same && (SPEED[a.kind] || 0) > (SPEED[b.kind] || 0))
          out.push({ rule: 'R8', id: 'hand:' + b.id, text: CW('clock.coaxial-order-the-handname-sits', { handname: (handName(b.kind) || b.kind).toLowerCase(), handnamex: (handName(a.kind) || a.kind).toLowerCase() }) });
        if (!same && a.len && Math.hypot(a.x - b.x, a.y - b.y) < a.len)
          out.push({ rule: 'R8', id: 'hand:' + a.id, text: CW('clock.through-an-arbor-the-handname-sweeps', { handname: (handName(a.kind) || a.kind).toLowerCase(), handnamex: (handName(b.kind) || b.kind).toLowerCase() }) });
      }
    }
    return out;
  }

  /* R6: the live rows the bake will ship — hands with their shadow twins, the discs'
   * value rows, the carriage, the time's words rows — against the dial's cap. */
  // E1 (owner, 2026-11-26): a hand casts its own twin; `shadows` is that per hand ({id: bool}), or one
  // flag for every hand from an older caller
  function casts(input, id) { var s = input.shadows; return s && typeof s === 'object' ? !!s[id] : !!s; }
  /* D3 (v1.9.5): a custom window that names the time ships its words as the clock's own rows --
   * one per digit with Time as digits, one line the orb writes otherwise -- and its frame and disc
   * as plate paint; every other disc is the one value row it always was */
  function windowRows(c) {
    var E = root.WatchEngine, dt = E && E.dt;
    if (c.type !== 'window' || c.shows !== 'custom' || !dt || typeof dt.plan !== 'function') return 1;
    var P = dt.plan({ fmt: c.fmt, fcase: c.fcase, timeDigits: c.timeDigits === true });   // no format: the engine's own default
    if (!P.time) return 1;
    return P.mode === 'fixed' ? P.parts.filter(function (p) { return p.cell; }).length : 1;
  }
  /* E7's honest count (v1.9.5): a "Logo or words" Date (custom format) line whose format names the
   * time changes on the orb, so it ships as the clock's words rows the way a time window does (one
   * line as words, one row per digit as digits); a date-only line keeps its count (none), and so do
   * a line on the plate or one drawn in no colour, which the bake does not ship as words */
  function wordRows(c) {
    var E = root.WatchEngine, dt = E && E.dt;
    if (c.type !== 'flare' || c.icon !== 'datetext' || c.host === 'plate' || c.color === 'none' || !dt || typeof dt.plan !== 'function') return 0;
    var P = dt.plan({ fmt: c.fmt, fcase: c.fcase, arc: c.arc === true, timeDigits: c.timeDigits === true });
    if (!P.time) return 0;
    return P.mode === 'fixed' ? P.parts.filter(function (p) { return p.cell; }).length : 1;
  }
  function rowCount(input) {
    var n = 0;
    (input.hands || []).forEach(function (h) { n += casts(input, h.id) ? 2 : 1; });
    (input.comps || []).forEach(function (c) { if (c.type === 'window' || c.type === 'moon' || c.type === 'wheel') n += windowRows(c); else n += wordRows(c); });
    if (input.carriage) n += 1;
    // a lifted sub-dial face ships as one still row (D43 P4b); a folded one ships with the
    // plate and costs nothing (D43 P5e)
    var foldIn = {}; (input.folded || []).forEach(function (id) { foldIn[id] = 1; });
    liveKeys(input).forEach(function (e) { if (e.indexOf('comp:') === 0 && !foldIn[e.slice(5)]) n += 1; });
    return { rows: n, cap: ROW_CAP, over: n > ROW_CAP };
  }

  var api = { FAMILIES: FAMILIES, compTitle: compTitle, partName: partName, build: build, move: move, moveTo: moveTo, place: place, liveKeys: liveKeys, warnings: warnings, wheelsOf: wheelsOf, wheelClashes: wheelClashes, rowCount: rowCount, ROW_CAP: ROW_CAP };
  root.OrbStack = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
