#!/usr/bin/env node
// D43 P5: the build flow, walked through the real component — from scratch and from a
// preset, Start to Render — and the promise that the steps removed nothing: every field
// every old tab offered is still reachable from a step (with every More fold opened), and
// every binding the pre-P5 template used is still bound, or retired with its replacement
// named. P5b (§4.2) re-laid it as the studio: layers on every step, the inspector.
'use strict';
const fs = require('fs');
const path = require('path');
require('./headless-stub.js');
const E = global.WatchEngine;
global.React = { createRef: () => ({ current: null }) };
require('../clock-logic.js');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };
const DCLogic = function () { };
DCLogic.prototype.setState = function (p) { Object.assign(this.state, typeof p === 'function' ? p(this.state) : p); };
const Comp = global.ClockLogic(DCLogic);
const mount = (dial) => {
  const it = new Comp({});
  it.ready = true; it.rendering = false; it.budget = () => ({ fps: 8, dev: { pace: 8, cross: 0, cov: 0, why: '' } });
  it.state.dial = dial; it.state.playing = false; it.state.hidden = {};
  it.state.designs = { [dial]: E.canonDesign(JSON.parse(JSON.stringify(E.PRESETS[dial].design))) };
  return it;
};
const labels = (v) => (v.fields || []).filter((f) => f.isRow && f.label).map((f) => f.label);
const stepOf = (it) => it.stepNow()[0];

// ---- from scratch, Start to Render -----------------------------------------
{
  const it = mount('skeleton'), V = () => it.renderVals();
  ok(stepOf(it) === 'start' && V().isStart && V().fields.length === 0, 'the composer opens on Start: the gallery, no fields');
  ok(V().stepOpts.map((t) => t.label).join(' | ') === 'Start | Movement | Dial | Parts | Finish | Render', 'six steps, in build order', V().stepOpts.map((t) => t.label).join(' | '));
  ok(V().stepOpts.filter((t) => t.cls === 'on').length === 1 && V().stepOpts[0].cls === 'on', 'one step is marked, the one shown');
  ok(V().stackRows.some((r) => r.isRow), 'the layers panel is there from Start');
  const skel0 = JSON.stringify(it.state.designs.skeleton || null);
  V().fromScratch();
  const nonHand = () => (it.design().comps || []).filter((c) => c.type !== 'hand');
  const handsOn = (host) => (it.design().comps || []).filter((c) => c.type === 'hand' && (c.host || 'dial') === host);
  // owner, 2026-11-06: from scratch is nothing at all -- no dial, no parts, no case, no glass;
  // owner, 2026-11-07: and its light is As designed, the defaults, not No light
  ok(stepOf(it) === 'movement' && (it.design().comps || []).length === 0 && it.design().noDial === true, 'Build from scratch: no dial and no parts, on to the movement', JSON.stringify(it.design()));
  ok(it.state.caseStyle === 'none' && it.state.glassStyle === 'none' && +it.cfg().glow === +it.DEF.glow && +it.cfg().outerLight === +it.DEF.outerLight && +it.cfg().temp === +it.DEF.temp,
     'and no case, no glass, and the light As designed', JSON.stringify([it.state.caseStyle, it.state.glassStyle, it.cfg().glow, it.cfg().outerLight]));
  ok(it.state.dial === 'scratch' && JSON.stringify(it.state.designs.skeleton || null) === skel0 && it.themeName() === 'Untitled' && !V().dials.some((x) => x.cls === 'on'),
     'it is its own watch, Untitled: Skeleton\u2019s design is left as it was, and no gallery watch is the one open', JSON.stringify([it.state.dial, it.themeName()]));
  ok(V().isMove, 'the Movement step shows the movement cards');
  ok(V().hasSubs && V().subOpts.map((t) => t.label).join() === 'Geartrain,Clock insides', 'Movement has two sub-tabs: the train and the plate behind it', V().subOpts.map((t) => t.label).join());
  V().subOpts[1].pick();
  ok(labels(V()).includes('Plate') && !labels(V()).includes('Metal') && !V().isMove, 'Clock insides holds the plate and its art; the train\u2019s rows and cards stay on Geartrain', labels(V()).slice(0, 4).join(','));
  V().subOpts[0].pick();
  V().stepOpts[2].pick();
  ok(stepOf(it) === 'dial' && labels(V()).includes('Dial') && labels(V()).length < 5, 'the Dial step says there is no dial and offers it back', labels(V()).join(','));
  V().fields.find((f) => f.isChips && (f.opts || []).some((o) => /Put the dial back/.test(o.label))).opts.find((o) => /back/.test(o.label)).pick();
  ok(!it.design().noDial && stepOf(it) === 'dial' && labels(V()).length > 5, 'putting it back opens the dial\u2019s own fields', labels(V()).slice(0, 4).join(','));
  ['hand', 'hand', 'hand'].forEach((t) => { it.setState({ sel: null, selKind: null }); it.addComp(t); });
  ok(handsOn('dial').map((h) => h.shows).join() === 'hour,minute,second', 'three hands added from the catalogue read hour, minute, seconds', handsOn('dial').map((h) => h.shows).join());
  it.setState({ sel: 'dial', selKind: 'dial', step: 'dial', tab: 'dial' });
  ok(V().hasDel && /dial/.test(V().delLabel), 'the dial is a part that can be removed', V().delLabel);
  V().delSel();
  ok(it.design().noDial === true && V().catOpts[0].label === '+ Dial', 'Remove takes it off, and the catalogue offers it back first', V().catOpts[0] && V().catOpts[0].label);
  V().catOpts[0].go();
  ok(!it.design().noDial, 'and + Dial puts it back');
  it.setState({ step: 'dial', tab: 'dial', sel: null, selKind: null });
  V().stepOpts[3].pick();
  const v4 = V();
  // D43 P5c: Parts is one view -- the catalogue, or the selected part's panel -- with no sub-tabs
  ok(stepOf(it) === 'parts' && v4.isComps && !v4.hasSubs && v4.noSel, 'Parts with nothing selected: one view with no sub-tabs');
  // N3 (owner, 2026-11-26): the right always shows the selected element; nothing selected on Parts
  // is the Dial selected, its Layers row marked, never a page of its own
  it.componentDidUpdate();
  ok(it.state.sel === 'dial' && it.state.selKind === 'dial' && V().pane === 'dial' && V().stackRows.some((r) => r.isRow && r.id === 'dial' && /\bon\b/.test(r.cls)),
    'N3: nothing selected on Parts shows the Dial\u2019s properties on the right, its row marked', JSON.stringify([it.state.sel, it.state.step, V().pane]));
  ok(v4.catOpts.length === Object.keys(E.COMP_TYPES).length + 1 && v4.catOpts.every((c) => c.blurb) && /Hand/.test(v4.catOpts[0].label), 'the catalogue offers every kind of part, a hand first among them, each with a line on what it is', v4.catOpts.map((c) => c.label).join());
  v4.catOpts.find((c) => /Small dial/.test(c.label)).go();
  const sd = nonHand().find((c) => c.type === 'subdial');
  // owner, 2026-11-06: the face prints no scale; the small seconds hand it brings prints its own
  ok(!!sd && !('scale' in sd) && handsOn(sd.id).length === 1 && handsOn(sd.id)[0].shows === 'second' && handsOn(sd.id)[0].scale && handsOn(sd.id)[0].scale.style === 'classic',
     'a new sub-dial is a face that prints nothing, with a seconds hand that prints the scale', JSON.stringify(handsOn(sd && sd.id)));
  it.setState({ sel: null, selKind: null });
  V().catOpts.find((c) => /Rendered display · text/.test(c.tag)).go();
  ok(nonHand().length === 2, 'adding from the catalogue adds to the design', nonHand().map((c) => c.type).join());
  // the selected complication's fields are grouped by part
  it.setState({ tab: 'comps', sel: sd.id, selKind: 'comp' });
  const heads = V().fields.filter((f) => f.isHead).map((f) => f.label);
  ok(heads[0] === 'Form' && heads[1] === 'Placement' && heads.includes('Shape'), 'a sub-dial\u2019s fields are grouped: its Form first, then Placement, Shape, Paint', heads.join(','));
  // the inspector names the selection, and Remove takes it off the dial
  ok(/Small dial/i.test(V().inspKind), 'the inspector names the kind of the selected part', V().inspKind + ' / ' + V().inspTitle);
  ok(V().hasDel && /small dial/i.test(V().delLabel), 'and offers to remove it', V().delLabel);
  const n0 = nonHand().length; V().delSel();
  ok(nonHand().length === n0 - 1 && !V().hasDel && handsOn(sd.id).length === 0, 'Remove takes the part off the dial, and its own hand with it', n0 + ' -> ' + nonHand().length);
  // N2 (owner, 2026-11-26): the layers panel's Add opens the catalogue in the LEFT pane, under the
  // button; the right keeps the selected element's properties until a pick selects the new part
  V().stepOpts[2].pick(); const hsel = handsOn('dial')[0].id; it.setState({ sel: hsel, selKind: 'hand' });
  const st0 = stepOf(it);
  V().toggleAdd();
  ok(V().addOpen && V().studioLayers.add.open && V().catOpts.length > 3 && stepOf(it) === st0 && it.state.sel === hsel,
    'N2: Add opens the catalogue under it on the left, and the right keeps the selected hand', JSON.stringify([V().addOpen, st0, stepOf(it), it.state.sel]));
  V().toggleAdd();
  ok(!V().addOpen && !V().studioLayers.add.open, 'N2: and Add again closes it');
  V().toggleAdd();
  V().catOpts.find((c) => /Logo or words/.test(c.label)).go();
  ok(nonHand().some((c) => c.type === 'flare') && it.state.selKind === 'comp' && V().pane === 'flare' && !V().addOpen, 'picking from it adds the part, selects it, shows it on the right and closes the list', V().pane);
  // a hand is a part like the rest: added from the catalogue, it opens its own panel
  it.setState({ sel: null, selKind: null });
  const nh0 = handsOn('dial').length;
  V().catOpts.find((c) => /^\+ Hand/.test(c.label)).go();
  const added = handsOn('dial')[nh0];
  ok(!!added && it.state.sel === added.id && it.state.selKind === 'hand' && stepOf(it) === 'parts', 'adding a hand places it on the dial and selects it', JSON.stringify(added));
  const hp = V();
  ok(hp.isHands && hp.handRows.length === 1 && hp.handRows[0].showsOpts.length === Object.keys(E.HAND_SHOWS).length && hp.inspKind === 'Hand', 'its panel alone, opening on what it shows', hp.handRows.map((h) => h.label).join());
  hp.handRows[0].onShows({ target: { value: 'hours24' } });
  ok(handsOn('dial')[nh0].shows === 'hours24' && it.face().hands.some((h) => h.id === added.id && h.kind === 'hours24'), 'choosing what it shows changes the hand on the dial');
  ok(V().hasDel && V().delLabel === 'hand', 'and the inspector offers to remove it like any part');
  // every hand is arbitrary: ten on the dial is a legal design, priced against R6
  for (let k = handsOn('dial').length; k < 10; k++) { it.setState({ sel: null, selKind: null }); V().catOpts.find((c) => /^\+ Hand/.test(c.label)).go(); }
  ok(handsOn('dial').length === 10 && it.face().hands.filter((h) => !h.sub).length === 10, 'ten hands on the main dial draw', handsOn('dial').length + ' / ' + it.face().hands.length);
  ok(/^\d+ of 24 moving layers$/.test(V().stackCap) && V().stackRows.filter((r) => r.isRow && /hand/i.test(r.label) && r.arrows === 'visible').length >= 10, 'each is a layer with its own arrows, counted against the 24 live rows', V().stackCap);
  V().stepOpts[4].pick();
  let v6 = V();
  ok(stepOf(it) === 'finish' && v6.subOpts.map((t) => t.label).join() === 'Light,Case,Outer shine,Glass,Sound', 'Finish holds light, case, outer shine, glass and sound', v6.subOpts.map((t) => t.label).join());
  const mood = v6.fields.find((f) => f.label === 'Mood');
  ok(mood && mood.opts.length === 6 && /As designed/.test(mood.opts[0].label) && mood.opts.some((o) => o.label === 'No light'), 'Light opens on its moods, No light among them', mood && mood.opts.map((o) => o.label).join());
  mood.opts.find((o) => o.label === 'No light').pick();
  ok(+it.cfg().glow === 0 && +it.cfg().outerLight === 0, 'No light turns the inner glow and the outer shine off');
  // change 6 (clock-bench-phase1 §5.1): with the depth table the sliders sit behind the depths
  // (the mood is Look); without one, under More as before
  ok(v6.depth && v6.depth.look.includes('clock.mood') && !v6.fields.some((f) => f.isChips && f.opts && /More \(\d+\)/.test(f.opts[0].label)) && v6.fields.some((f) => f.isRange),
    'and the sliders wait behind the depths: Mood in Look, no More chip of its own');
  { const T = window.OrbData['depth:clock']; delete window.OrbData['depth:clock'];
    ok(!V().depth && V().fields.some((f) => f.isChips && f.opts && /More \(\d+\)/.test(f.opts[0].label)), 'an editor with no depth table: the sliders wait under More');
    window.OrbData['depth:clock'] = T; }
  mood.opts.find((o) => o.label === 'Night').pick();
  ok(+it.cfg().glow === 1.4 && +it.cfg().outerTemp === 7000, 'a mood sets the light', it.cfg().glow + '/' + it.cfg().outerTemp);
  ok(V().fields.find((f) => f.label === 'Mood').opts.find((o) => o.label === 'Night').bd === 'var(--prim)', 'and is marked as the mood in use');
  V().stepOpts[5].pick();
  const v7 = V();
  ok(stepOf(it) === 'render' && v7.isExport, 'Render shows the export');
  ok(/Fits on your Orb/.test(v7.badgeText) && /moving layers/.test(v7.badgeNote), 'the badge says whether it fits, with the pace and the rows', v7.badgeText + ' · ' + v7.badgeNote);
  ok(/^Fits/.test(v7.fitShort) && v7.fitDot === 'var(--good)', 'the top bar carries the same verdict in two words', v7.fitShort);
  // D43 P7: two files and nothing else, the baked theme and the design it carries
  ok(typeof v7.exportTheme === 'function'
    && !['exportDesign', 'designFileNote', 'exportKit', 'exportFrames', 'exportBundle', 'designId', 'toggleMoreExport', 'designShipOpts'].some((k) => k in v7), 'Render offers the .orbtheme and nothing else (K10: the theme is the one file that leaves the hub)');
  ok(!V().diagOpen && /Diagnostics/.test(V().diagLabel), 'the diagnostics drawer is closed by default');
  V().toggleDiag();
  ok(V().diagOpen, 'and opens on a press');
}

// ---- the hand panels: Shape, Paint, Motion, artwork folded --------------------
{
  const it = mount('skeleton'), V = () => it.renderVals();
  const ids = it.design().comps.filter((c) => c.type === 'hand').map((c) => c.id);
  const pan = (id) => { it.setState({ sel: id, selKind: 'hand', step: 'parts', tab: 'hands' }); return V().handRows; };
  ok(ids.length > 0 && ids.every((id) => { const r = pan(id); return r.length === 1 && r[0].anchor === 'hand-' + id && r[0].artOpen === false && /Artwork/.test(r[0].artToggleLabel); }), 'every hand\u2019s panel stands alone, its artwork upload folded', ids.length + ' hands');
  pan(ids[0])[0].toggleArt();
  ok(pan(ids[0])[0].artOpen === true && ids.slice(1).every((id) => !pan(id)[0].artOpen), 'opening one hand\u2019s artwork opens that hand\u2019s only');
  // owner, 2026-11-05: a hand's pane is the kit's rows, like every part's: its Name, then what it
  // shows, where it stands, how it moves, how it looks, and its artwork, each section folding
  const heads = () => V().fields.filter((f) => f.isHead).map((f) => f.label).join();
  ok(!V().handGrid && V().inspKind === 'Hand' && V().fields[0].label === 'Name' && heads() === 'Reading,Placement,Motion,Scale,Look,Shadow,Copy this look to\u2026,Artwork', 'a selected hand shows its own pane in the kit\u2019s rows: Name, Reading, Placement, Motion, Scale, Look, Shadow, Copy this look to\u2026, Artwork', heads());
  // change 6: the depths fold a hand's pane (its entry in clock-depth.js), so its sections do not
  ok(V().pane === 'hand' && V().depth && V().fields.filter((f) => f.isHead).every((f) => !f.fold), 'with the depth table its sections stand open: the depths do the folding');
  ok(!V().depthFold.fine && !V().depthFold.wm, 'Fine-tune and Watchmaker start closed');
  V().depthFold.toggle('fine');
  ok(V().depthFold.fine && !V().depthFold.wm, 'opening Fine-tune opens it alone');
  it.setState({ sel: ids[1] || ids[0] });
  ok(V().depthFold.fine, 'and the next hand opens where the last was left (the fold is the pane\u2019s)');
  V().depthFold.toggle('fine'); it.setState({ sel: ids[0] });
  // with no depth table: the accordion, one section open at a time (owner, 2026-11-05)
  { const T = window.OrbData['depth:clock']; delete window.OrbData['depth:clock'];
  ok(V().fields.filter((f) => f.isHead).every((f) => f.fold) && V().fields.filter((f) => f.isHead && f.fold.open).length === 1, 'an editor with no depth table: its sections fold, one open at a time');
  const look = V().fields.find((f) => f.isHead && f.label === 'Look'); look.fold.toggle();
  ok(V().fields.find((f) => f.isHead && f.label === 'Look').fold.open && !V().fields.find((f) => f.isHead && f.label === 'Reading').fold.open, 'opening Look closes the others');
  it.setState({ sel: ids[1] || ids[0] });
  ok(V().fields.find((f) => f.isHead && f.label === 'Look').fold.open, 'and the next hand opens where the last was left');
  window.OrbData['depth:clock'] = T; }
  // E1 (owner, 2026-11-26): every hand is just a hand -- there is no Hand set view on the Dial step
  it.setState({ sel: null, selKind: null, step: 'dial', tab: 'dial' });
  ok(V().handGrid === undefined && V().handOpts === undefined && V().resetHands === undefined && !it.TABS.some(([t]) => t === 'hands'), 'there is no Hand set: no default-style grid, no shared settings, no tab');
  ok(V().subOpts.map((t) => t.label).join() === 'Dial,Timing', 'the Dial step offers Dial and Timing', V().subOpts.map((t) => t.label).join());
  it.setState({ sel: null, selKind: null });
  // E7 Stage 2: the panes are clock-host.js's React
  const panes = fs.readFileSync(path.join(__dirname, '..', 'clock-host.js'), 'utf8');
  ok(panes.indexOf('handRows') < 0 && panes.indexOf('wc-row') < 0, 'no hand-written hand pane is left: one kind of element, one kind of pane');
}

// ---- change 7 (clock-bench-phase1 §5.2, P2-3): the list navigates. Every pane is reached from the
// layer list, Add a part or For the whole watch alone: no step tab and no sub-tab is pressed
{
  const it = mount('skeleton'), V = () => it.renderVals();
  it.setState({ step: 'start', tab: 'start', sel: null, selKind: null });
  const reached = new Set(), seen = () => { const v = V(); if (v.addOpen) reached.add('catalogue'); else reached.add(v.pane || '?'); return v; };
  for (const r of V().stackRows.filter((x) => x.isRow)) { r.pick(); seen(); }
  const whole = V().wholeOpts;
  ok(whole.map((w) => w.label).join() === 'Timing,Light,Sound', 'For the whole watch: Timing, Light and Sound (E1: no Hand set; v1.9.7: Case, Outer shine and Glass only in the Crystal rows)', whole.map((w) => w.label).join());
  // v1.9.7: nothing is listed twice: no For the whole watch entry opens a pane a layer row already opens
  {
    const rowTabs = new Set(), sv = { sel: it.state.sel, selKind: it.state.selKind, step: it.state.step, tab: it.state.tab };
    for (const r of V().stackRows.filter((x) => x.isRow)) { r.pick(); rowTabs.add(it.state.tab); }
    it.setState(sv);
    const twice = whole.filter((w) => rowTabs.has(w.tab)).map((w) => w.label);
    ok(twice.length === 0 && ['case', 'outer', 'glass'].every((t) => rowTabs.has(t)), 'the Crystal rows open Case, Outer shine and Glass, and For the whole watch repeats none of them', twice.join() || [...rowTabs].join());
  }
  ok(whole.every((w) => w.note && w.icon), 'each with a line on what it holds');
  for (const w of whole) {
    w.pick(); const v = seen();
    ok(v.pane === it.PANE_OF_TAB[w.tab] && v.wholeOpts.filter((x) => x.on).map((x) => x.tab).join() === w.tab && it.state.sel == null,
      'For the whole watch \u203a ' + w.label + ' opens its own pane (' + v.pane + '), marked, nothing selected', v.pane);
  }
  V().toggleAdd(); const cat = seen().catOpts;
  const firstWm = cat.findIndex((c) => c.wm);
  ok(firstWm > 0 && cat.slice(firstWm).every((c) => c.wm) && cat.filter((c) => c.group).length === 1 && cat[firstWm].group === 'Watchmaker parts' && cat.filter((c) => c.wm).length === 4,
    'Add a part: the everyday parts first, then the Watchmaker group (wheel, cutout, index, opening), nothing removed', cat.map((c) => (c.group ? '[' + c.group + '] ' : '') + c.label).join(', '));
  for (const label of cat.map((c) => c.label)) {
    it.setState({ sel: null, selKind: null, step: 'parts', tab: 'comps' });
    // a part that needs something selected first (a cutout, an index) adds nothing here: below
    const c = V().catOpts.find((x) => x.label === label); if (c) { c.go(); if (it.state.sel != null) seen(); }
  }
  // a cutout and an index are read off a wheel: Add a part with the wheel selected
  const wh = it.design().comps.find((c) => c.type === 'wheel');
  for (const kind of [/Cutout/, /Index/]) { it.setState({ sel: wh.id, selKind: 'comp', step: 'parts', tab: 'comps' }); V().catOpts.find((x) => kind.test(x.label) || kind.test(x.tag || '')).go(); seen(); }   // the card's grey tag is the engine's name (P1-5)
  const want = ['dial', 'timing', 'geartrain', 'movement', 'light', 'case', 'outer', 'glass', 'sound', 'hand', 'catalogue'].concat(Object.keys(E.COMP_TYPES));
  ok(want.every((p) => reached.has(p)) && !reached.has('?'), 'every pane is reachable from the list, Add a part or For the whole watch alone (' + reached.size + ')', want.filter((p) => !reached.has(p)).join(',') + ' | ' + [...reached].join(','));
  ok(/^\d+ of 24 moving$/.test(V().stackMoving) && V().studioLayers.cap.text === V().stackMoving && /shadow/.test(V().studioLayers.cap.tip), 'the moving counter tops the list, "{rows} of {cap} moving", the shadow note in its tip', V().stackMoving);
}

// ---- from a preset ------------------------------------------------------------
{
  const it = mount('skeleton'), V = () => it.renderVals();
  const card = V().dials.find((d) => /Perpetual/.test(d.name));
  card.pick();
  ok(it.state.dial === 'perpetual', 'picking a preset on Start loads it');
  V().stepOpts[2].pick();
  ok(V().stackRows.filter((r) => r.isRow && /^Sub-dial/.test(r.label)).length === 4, 'the layers panel shows the preset’s four sub-dials on any step');
  // a part picked while on the Dial step opens where its fields live
  it.setState({ sel: 'c1', selKind: 'comp', tab: 'comps' });
  ok(stepOf(it) === 'parts' && V().fields.some((f) => f.isHead && f.label === 'Placement'), 'selecting a complication shows its placement on Parts');
  // a selection that needs another step moves there
  it.setState({ tab: 'light' });
  ok(stepOf(it) === 'finish', 'a view the step does not show moves to the step that does');
}

// ---- nothing removed ----------------------------------------------------------
{
  const it = mount('calendar');
  const OLD = it.TABS.map((t) => t[0]);
  const ALL = { light: 1, place: 1, shape: 1, paint: 1 };
  const missing = [];
  const compare = (what) => {
    const old = labels(it.renderVals0());
    it.state.more = ALL;
    const st = it.STEPS.find((x) => x[0] !== 'start' && x[2].includes(it.state.tab));
    it.state.step = st[0];
    const now = labels(it.renderVals());
    old.forEach((l) => { if (!now.includes(l)) missing.push(what + ': ' + l); });
    it.state.more = {};
  };
  OLD.forEach((tab) => { it.state.tab = tab; it.state.sel = null; it.state.selKind = null; compare(tab); });
  // every complication type's own fields
  it.design().comps.forEach((c) => { it.state.tab = 'comps'; it.state.sel = c.id; it.state.selKind = 'comp'; compare('comps/' + c.type); });
  ok(missing.length === 0, 'every field every old tab offered is reachable from a step', missing.slice(0, 6).join(' | '));
  ok(OLD.every((t) => it.STEPS.some((x) => x[2].includes(t))), 'every old tab belongs to a step');

  // every binding the pre-P5 template used is still bound (two renamed on purpose)
  const PRE = 'addOpts artNote bundleNote calDown calMax calMin calStep calText calUp calVal caseOpts clearLabel clearOp clearSel compRows copyId cursor dateKitNote designId dials dupCancel dupNm dupNote dupOpen dupReplace dupStem dupStop exportBundle exportFrames exportKit exportTheme fields frameLabel glassOpts handOpts handRows hasSelHead hasTabReset hasZoom idInput isCase isCompare isComps isDial isExport isHands isHub isMove kitNote loadBundle loadDesign mainRef mech metaLabel next noSel onDown onIdInput onMove onUp paneRef pickGuide playLabel prev renderOpts resetCal resetHands rulerPx rulerTicks seamText selTitle selectAll sendNote sendToOrb setCal setWipe showRuler slowLabel solve stackCap stackCapFg stackRows stackWarns stageCv stageDown stageFlow stageRing stageRing2 stageRound stageWin status tabReset tabResetLabel tabs themeNameIn themeNameLen themeNamePh themeNameVal themeNote timeOpts toggle toggleMech toggleSlow trainOpts viewOpts viewText wipeVal zipNote zoomOpts'.split(' ');
  // D43 P7 retired the layer kit, the flattened frames, the .wckit and the Design ID: the
  // .orbtheme is the one file the editor writes (K10 retired the design-file download too)
  const RETIRED = new Set(['bundleNote', 'copyId', 'dateKitNote', 'designId', 'exportBundle', 'exportFrames', 'exportKit', 'idInput', 'kitNote', 'loadBundle', 'loadDesign', 'onIdInput', 'selectAll', 'zipNote',
    // N2/N3 (owner, 2026-11-26): the catalogue is the left pane's, under Add a part (addOpen), and
    // the right always shows a selected element, so the right's "Parts, nothing selected" view went
    'isComps', 'noSel',
    // E1 (owner, 2026-11-26): the hand set's style grid and its reset went with the hand set
    'handOpts', 'resetHands']);
  const RENAMED = { tabs: 'stepOpts', isDial: 'isStart',
    // P5b (§4.2): the layers panel arranges and the inspector removes, so the old
    // complication list (and its hidden add row) went; the stage box became the pane
    compRows: 'stackRows', addOpts: 'catOpts', hasSelHead: 'inspKind', selTitle: 'inspTitle',
    stageWin: 'stageCv', stageFlow: 'stageRef', stageRing: 'stageRound', stageRing2: 'stageRound',
    mech: 'mechCls', stackCap: 'stackCapShort', themeNameLen: 'themeNameTip',
    // owner, 2026-11-05: a hand's pane is the kit's rows, so it rides the inspector's fields
    handRows: 'studioFields', isHands: 'studioFields' };
  // E7 Stage 2: what the panes read (clock-host.js's Rv.<name>) is the template's bindings now
  const panes = fs.readFileSync(path.join(__dirname, '..', 'clock-host.js'), 'utf8');
  const html = fs.readFileSync(path.join(__dirname, '..', 'clock-logic.js'), 'utf8');
  const bound = new Set((panes.match(/\bRv\.([A-Za-z_][A-Za-z0-9_]*)/g) || []).map((m) => m.slice(3)));
  // the panes also take the shell's parts (ctl.studioVals(Rv).studio<Part>) and the canvases' refs (ctl.<ref>)
  (panes.match(/\)\.studio[A-Z][A-Za-z0-9_]*|\bctl\.[a-z][A-Za-z0-9_]*Ref\b/g) || []).forEach((m) => bound.add(m.replace(/^\)\.|^ctl\./, '')));
  // E7: the chrome is Orb Manager's host now, drawn from the clock's own answers (the app
  // object in clock-host.js) rather than from the class's values: the steps and Render (isStart,
  // stepOpts, isExport, Send, Export and their notes) and the start step's designs (dials,
  // fromScratch), the name, the duplicate question, the calibration, the true-size caption and
  // ruler, and the stage's glass and status line. Those bindings are the host's, not lost.
  // P1-7: `resetDesign` left that list with the whole-design reset it named.
  const HOSTED = new Set(['isStart', 'stepOpts', 'isExport', 'artNote', 'exportTheme', 'isHub', 'sendNote', 'sendToOrb', 'themeNote',
    'dials', 'themeNameIn', 'themeNameLen', 'themeNamePh', 'themeNameVal',
    'dupOpen', 'dupNm', 'dupNote', 'dupStem', 'dupStop', 'dupCancel', 'dupReplace',
    'calDown', 'calMax', 'calMin', 'calStep', 'calUp', 'calVal', 'resetCal', 'setCal', 'solve', 'viewText', 'showRuler', 'rulerPx', 'rulerTicks', 'calText',
    'stageCv', 'stageDown', 'stageFlow', 'stageRing', 'stageRing2', 'stageRound', 'stageWin', 'status', 'hasZoom', 'viewOpts', 'zoomOpts']);
  // K6: a value the clock hands the shell's parts through studioVals (R.<name>) is bound
  const sv = html.slice(html.indexOf('  studioVals(R) {'), html.indexOf('\n  }\n', html.indexOf('  studioVals(R) {')));
  (sv.match(/\bR\.([A-Za-z_][A-Za-z0-9_]*)/g) || []).forEach((m) => bound.add(m.slice(2)));
  const lost = PRE.filter((k) => !RETIRED.has(k) && !HOSTED.has(k) && !HOSTED.has(RENAMED[k] || k) && !bound.has(RENAMED[k] || k));
  ok(lost.length === 0, 'every binding of the pre-P5 template is still in the page', lost.join(','));
  const v = it.renderVals();
  const unbound = [...bound].filter((k) => !['a', 'c', 'd', 'f', 'g', 'h', 'o', 'r', 't', 'w', 'true', 'false'].includes(k) && v[k] === undefined);
  ok(unbound.length === 0, 'every binding in the page has a value', unbound.join(','));
}

// ---- P5b: the studio's stage and chrome --------------------------------------
{
  const it = mount('skeleton'), V = () => it.renderVals();
  // the stage's view, zoom and true size are the host's (theme@1/preview, in the runtime's suites)
  // a colour's name sits under its swatches, never in a column its length resizes
  it.setState({ step: 'dial', tab: 'dial', sel: null, selKind: null });
  const rowsD = V().fields.filter((f) => f.isRow);
  ok(rowsD.some((f) => f.isColor || f.isSwatch) && rowsD.every((f) => (f.rowCls === 'wide') === !f.isRange), 'only sliders keep the value column; every other row reads its value underneath',
     rowsD.filter((f) => (f.rowCls === 'wide') === !!f.isRange).map((f) => f.label).join());
  // a re-timed bake re-enters with the press's own ask (Gold, 2026-11-08: it passed the baker's
  // options, so every re-time fell through to Export: a Send downloaded, a quiet bake opened Save)
  {
    const src = fs.readFileSync(path.join(__dirname, '..', 'clock-logic.js'), 'utf8');
    ok(/return this\._export3Body\(\{ send: send, _retimed: 1 \}\)/.test(src) && /this\.t3bake\(nm, fc, M, gt, B, fps, opts\.send, !!opts\._retimed\)/.test(src) && !/Object\.assign\(\{\}, opts, \{ _retimed: 1 \}\)/.test(src),
       'a re-timed bake keeps the press\u2019s ask: Send still sends, a quiet bake still hands back bytes');
  }
  // K6's parity of the shell's send modal with the clock's own send lines retired with E7: the
  // hosted editor's dialog is the host's, drawn from its own sender (theme@1/send.js and its
  // suite), and the class's send lines are no longer drawn anywhere
  it.setState({ sending: null, status: '' });
  // the three parts the hosted panes draw carry the clock's own values; its top bar, start,
  // Render and live size retired with E7 2d (the host's own, in the runtime's host suite)
  { const R = V(); ok(!('view' in R.studioTool) && R.studioTool.render === R.renderOpts && R.studioLayers.rows === R.stackRows && R.studioFields.fields === R.fields
      && !R.studioTop && !R.studioStart && !R.studioRender && !R.studioSend, 'the toolbar, the layers and the inspector carry the clock\u2019s own values, and nothing else is built', Object.keys(R).filter((k) => /^studio/.test(k)).join()); }
  // the quiet bake: a status-only update while it runs is kept, not shown; anything else goes through
  { it.setState({ status: 'before' });
    it._quietBake = true; it.setState({ status: 'Drawing 3 baked parts…' }); it.setState({ status: 'x', sel: null }); it._quietBake = false;
    ok(it._quietLast === 'Drawing 3 baked parts…' && it.state.status === 'x', 'the quiet bake keeps its status lines and lets every other update through', it.state.status);
    it.setState({ status: '' }); }
  // K6, E7 Stage 2: the one title bar is the shell's TopBar, drawn by the host; the clock's panes draw none
  const studioJs = fs.readFileSync(require('./runtime-paths.js').STUDIO, 'utf8');
  const panes2 = fs.readFileSync(path.join(__dirname, '..', 'clock-host.js'), 'utf8');
  ok(!/h\('header'/.test(panes2) && (studioJs.match(/h\('header'/g) || []).length === 1, 'one title bar: the studio\u2019s own, no second heading');
  ok(!/#c9a25a|#f0d79a|#2a2316/.test(panes2), 'no gold left in the clock\u2019s panes');
}

// ---- a sub-dial prints nothing; the hand aligned to it prints in its own units ---------
{
  const it = mount('modern'), D = () => it.design();
  const sub = D().comps.find((c) => c.type === 'subdial'), hid = D().comps.find((c) => c.type === 'hand' && c.host === sub.id).id, hc = () => D().comps.find((c) => c.id === hid);
  const style0 = (hc().scale || {}).style;
  it.setComp(sub.id, { scale: 'date', tstyle: 'bold' });
  ok(!('scale' in D().comps.find((c) => c.id === sub.id)) && hc().shows === 'second', 'a face keeps no scale of its own, and its hand reads what it read', JSON.stringify(D().comps.find((c) => c.id === sub.id)));
  it.setHand(hid, { shows: 'date' });
  const hd = (it.face().hands || []).find((h) => h.id === hid);
  ok(!!style0 && hc().scale && hc().scale.style === style0 && hd && hd.kind === 'date' && hd.scale && hd.scale.style === style0,
     'the hand set to the date keeps its look, and its scale now counts the date', JSON.stringify(hc().scale));
}

// ---- the live price asks again by itself (a fresh Diver read 4 fps until its beat was touched) ----
(async () => {
  const it = mount('diver'), wait = (ms) => new Promise((r) => setTimeout(r, ms));
  it.settled3 = () => true;
  const walked = [];
  it.livePlan4 = (k) => { walked.push(k); return new Promise((r) => setTimeout(() => r(null), 400)); };
  it.liveSoon(); await wait(300);
  ok(walked.length === 1 && it._liveBusy, 'a price is walking');
  it.setCfg('tick', '1'); it.liveSoon();                       // the author moves on mid-walk
  await wait(2000);                                            // no update from the editor in between
  ok(walked.length >= 2 && walked[walked.length - 1] === it.live4Key(), 'a request made while a walk ran is priced when it ends, without another edit', walked.length);
  const n0 = walked.length;
  it.settled3 = () => false; it.setCfg('tick', 'sweep'); it.liveSoon(); await wait(500);
  ok(walked.length === n0, 'nothing is priced while the dial is still building');
  it.settled3 = () => true; await wait(2000);
  ok(walked.length > n0 && walked[walked.length - 1] === it.live4Key(), 'and the request is priced once it settles, without another edit', walked.length - n0);
  // ---- the crystal's rows open where they are set; a template after From scratch comes as designed ----
  {
    const it = mount('wave'), V = () => it.renderVals();
    const row = (id) => V().stackRows.find((r) => r.isRow && r.id === id);
    // E5 (owner ruling 2026-11-26): Case, Outer shine and Glass are three rows, each its own pane
    const crystal = V().stackRows.filter((r) => r.isRow).slice(0, 3);
    ok(crystal.map((r) => r.id + ':' + r.label).join() === 'outer:Case,shine:Outer shine,glass:Glass', 'E5: the crystal band lists Case, Outer shine and Glass as three rows', crystal.map((r) => r.id + ':' + r.label).join());
    const opened = {};
    for (const [id, tab, pane] of [['outer', 'case', 'case'], ['shine', 'outer', 'outer'], ['glass', 'glass', 'glass']]) {
      it.setState({ step: 'parts', tab: 'comps', sel: null, selKind: null }); row(id).pick();
      const v = V(); opened[id] = v;
      ok(it.state.step === 'finish' && it.state.tab === tab && v.pane === pane && it.state.sel == null && it._scrollTo === '#',
        'E5: the ' + row(id).label + ' row opens its own pane (' + pane + ')', JSON.stringify([it.state.step, it.state.tab, v.pane, it._scrollTo]));
    }
    ok(opened.outer.isCase && !opened.outer.isGlass && !opened.glass.isCase && opened.glass.isGlass && !opened.shine.isCase && !opened.shine.isGlass,
      'E5: the case tiles show on Case alone and the glass tiles on Glass alone');
    it.setState({ step: 'start', tab: 'start' });
    V().dials.find((x) => /Wave/.test(x.name)).pick();
    const waveCase = it.state.caseStyle;
    V().fromScratch();
    ok(it.state.caseStyle === 'none' && !it.design().bezelInk, 'From scratch leaves no case behind from the template before it (Wave\u2019s bezel came in black)', it.state.caseStyle + ' after ' + waveCase);
    V().dials.find((x) => /Triple calendar/.test(x.name)).pick();
    ok(it.state.caseStyle === 'polished' && it.state.glassStyle === 'domed' && +it.cfg().glow > 0 && +it.cfg().outerLight > 0, 'and the next template comes with its own case, glass and light', JSON.stringify([it.state.caseStyle, it.state.glassStyle, it.cfg().glow, it.cfg().outerLight]));
  }
  // hand-gen (owner, 2026-11-21): a Generated hand's Shape fold reaches every number, each row sets it
  {
    const it = mount('modern'), h = it.design().comps.find((c) => c.type === 'hand' && c.shows === 'hour');
    it.setHand(h.id, { style: 'gen' });
    // a stand-in kit: each row keeps its label's key (the clock's labels are words, clock-words.en.js)
    const kk = (l) => (l && typeof l === 'object' ? l.key : l);
    const rows = [], K = { H: (l) => rows.push({ head: kk(l) }), Nt: () => ({}), Rg: (l, v, a, b, st, on) => ({ l: kk(l), v, on }), Sl: (l, v, o, on) => ({ l: kk(l), v, on }), Ch: (l, v, o, on) => ({ l: kk(l), v, on }) };
    const F = it.genFields(it.handComp(h.id), K, 120, 8).filter((f) => f && f.l), by = (l) => F.find((f) => f.l === l);
    ok(['clock.tip-width', 'clock.tail', 'clock.tail-end-width', 'clock.taper', 'clock.round-ends', 'clock.hollow', 'clock.weight'].every((l) => by(l)), 'the Shape fold offers every number of a generated hand', F.map((f) => f.l).join(','));
    by('clock.tail').on(40); by('clock.taper').on('straight'); by('clock.hollow').on(0.5); by('clock.weight').on('diamond');
    const F2 = it.genFields(it.handComp(h.id), K, 120, 8).filter((f) => f && f.l), by2 = (l) => F2.find((f) => f.l === l);
    by2('clock.weight-at').on(90); by2('clock.weight-size').on(7);
    const g = it.handComp(h.id).gen;
    ok(g.tail === 40 && g.straight === true && g.hollow === 0.5 && g.weight.shape === 'diamond' && g.weight.at === 90 && g.weight.r === 7,
      'and each row sets its number on the hand', JSON.stringify(g));
    by2('clock.weight').on('none'); by2('clock.hollow').on(0); by2('clock.taper').on('pivot');
    const g2 = it.handComp(h.id).gen;
    ok(!('weight' in g2) && !('hollow' in g2) && !('straight' in g2) && g2.tail === 40, 'and taking one back leaves no field behind', JSON.stringify(g2));
    ok(E.canonDesign(JSON.parse(JSON.stringify(it.design()))).comps.find((c) => c.id === h.id).gen.tail === 40, 'what the pane wrote survives canon');
  }
  // ---- CE3 (v1.9.2-ED): the mechanical row truncates beside the dot instead of pushing it out ----
{
  const host = fs.readFileSync(path.join(__dirname, '..', 'clock-host.js'), 'utf8');
  const sw = (host.match(/'\.wc-switch\{([^']*)'/) || [])[1] || '';
  ok(/min-width:0/.test(sw), 'CE3: .wc-switch carries min-width:0, so the row can shrink the label and never the dot', sw.slice(0, 90));
  const sp = (host.match(/'\.wc-switch>span\{([^']*)'/) || [])[1] || '';
  // v1916-editors (owner rule 2026-11-30: nothing may be cut at any width from 800 px): the label
  // wraps beside the dot instead of being cut with an ellipsis
  ok(/min-width:0/.test(sp) && /white-space:normal/.test(sp) && !/text-overflow:ellipsis/.test(sp) && !/overflow:hidden/.test(sp),
     'CE3: the label span wraps (normal white-space, no ellipsis), so the dot stays and no word is cut', sp);
  ok(/h\('span', null, CW\('clock\.mechanical'\)\)/.test(host),
     'CE3: the mech row wraps its words in a span, so the truncation lands on the label and the tooltip keeps the sentence');
  ok(/title: CW\('clock\.mechanical-warn-when-the-stack-could'\)/.test(host),
     'CE3: the row\u2019s tooltip is still the tip key that holds the moved sentence');
  // word-length budget: the row shows this label whole beside the dot at the panel's narrowest,
  // so no label the mech row draws may be a sentence any more
  const WD = global.OrbData['words:clock@en'];
  const mech = WD['clock.mechanical'];
  ok(mech && mech.text.length <= 24, 'CE3: clock.mechanical is a row label now, not a sentence (budget 24)', mech && mech.text + ' [' + mech.text.length + ']');
  ok(mech.text === 'Mechanical check', 'CE3: the label is exactly the noun the spec names', mech.text);
  const tipk = WD['clock.mechanical-warn-when-the-stack-could'];
  ok(tipk.text === "Warn me about watches that couldn’t really be built", 'CE3: the old sentence is the tooltip verbatim', tipk.text);
}
console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})();
