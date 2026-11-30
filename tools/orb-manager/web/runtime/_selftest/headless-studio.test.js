#!/usr/bin/env node
// studio@1 (theme-editor-kit-plan K6): the editor shell, with no app around it. Each component
// is rendered through a recording stand-in for React (createElement builds a plain tree, and
// function components are expanded), so the suite reads what a component draws for its props;
// the builders are held to the theme@1 services' own answers.
//
//   node headless-studio.test.js
'use strict';
const path = require('path');
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };

global.window = globalThis;
const FRAG = Symbol('fragment');
// hooks: a ref is a box; a layout effect is kept so a check can run it after attaching a node
const effects = [];
global.React = { Fragment: FRAG, createElement: (type, props, ...kids) => ({ type, props: props || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false) }),
  useRef: (v) => ({ current: v }), useLayoutEffect: (fn) => effects.push(fn), useEffect: () => {},
  // a state is what the next check sets: STATE.next, else the initial value
  useState: (v) => [STATE.next !== undefined ? STATE.next : v, (x) => { STATE.set = x; }] };
const STATE = { next: undefined, set: undefined };
global.GorbBake = require(path.join(__dirname, '..', 'baker@1', 'orbtheme-baker.js'));
// the words lookup and the kit's words, loaded first as host@1/page.html loads them
require(require('path').join(__dirname, '..', 'ui@1', 'words.js'));
require(require('path').join(__dirname, '..', 'studio@1', 'words.en.js'));
require(path.join(__dirname, '..', 'theme@1', 'preview.js'));
require(path.join(__dirname, '..', 'theme@1', 'measure.js'));
require(path.join(__dirname, '..', 'studio@1', 'studio.js'));
const S = OrbStudio, T = OrbTheme;
// expand function components, so the tree is DOM-shaped
const expand = (n) => {
  if (n == null || typeof n !== 'object') return n;
  if (typeof n.type === 'function') return expand(n.type(Object.assign({}, n.props, n.kids.length ? { children: n.kids.length === 1 ? n.kids[0] : n.kids } : {})));
  return { type: n.type, props: n.props, kids: n.kids.map(expand).filter((k) => k !== null && k !== undefined) };
};
const render = (C, p) => expand(C(p || {}));
const all = (n, f, out) => { out = out || []; if (n && typeof n === 'object') { if (f(n)) out.push(n); (n.kids || []).forEach((k) => all(k, f, out)); } return out; };
const text = (n) => (n == null ? '' : typeof n !== 'object' ? String(n) : (n.kids || []).map(text).join(''));
const by = (n, tag, cls) => all(n, (x) => x.type === tag && (!cls || String(x.props.className || '').split(' ').includes(cls)));
// a fresh handler per use, so a check that finds a button by its handler finds that one
const mkfn = () => () => {};
Object.defineProperty(global, 'fn', { get: mkfn });

// ---- the frame and the top bar
{
  const f = render(S.Frame, { children: 'x' });
  ok(f.type === 'div' && f.props.className === 'st', 'the frame is one grid');
  const back = fn, undo = fn, send = fn, name = fn;
  const t = render(S.TopBar, { back, crumb: 'Radar', name: { value: 'Scope', placeholder: 'Untitled', title: 'Name', onChange: name },
    steps: [{ label: 'Start', cls: '', pick: fn }, { label: 'Planes', cls: 'on', pick: fn }],
    undo: { on: undo, tip: 'Undo', op: 1 }, redo: { on: fn, tip: 'Nothing to redo', op: 0.4 },
    extra: [{ label: 'Reset Scope', on: fn }], fit: { dot: '#3fb950', text: 'Fits · 15 fps', tip: 't' }, primary: { label: 'Send to orb', on: send } });
  ok(t.type === 'header' && t.props.className === 'st-top', 'the top bar is one header');
  const btns = by(t, 'button');
  ok(btns[0].props.onClick === back && text(btns[0]) === '←', 'it has the way back first');
  ok(by(t, 'input', 'st-name')[0].props.value === 'Scope' && by(t, 'input', 'st-name')[0].props.onChange === name, 'then the name field');
  ok(by(t, 'nav', 'st-steps')[0].kids.map(text).join() === 'Start,Planes' && by(t, 'nav', 'st-steps')[0].kids[1].props.className === 'on', 'then the steps, the current one marked');
  ok(btns.some((b) => b.props.onClick === undo && b.props.style.opacity === 1) && btns.some((b) => text(b) === 'Reset Scope'), 'undo, redo and the app’s own buttons');
  ok(text(by(t, 'div', 'st-fit')[0]) === 'Fits · 15 fps' && btns[btns.length - 1].props.onClick === send && text(btns[btns.length - 1]) === 'Send to orb', 'the fit dot, and the primary action last');
  const bare = render(S.TopBar, { crumb: 'Radar' });
  ok(!by(bare, 'button').length && !by(bare, 'input').length, 'a bare top bar draws only its crumb and steps');
  // the bar's room (v1.9.16, owner): crowded, it takes rows, never hides a control. A level is the
  // bar's own state (STATE.next stands in for the measure that climbed to it)
  const full = { back, crumb: 'Weather', name: { value: 'Sectional', placeholder: 'Untitled', onChange: name },
    steps: [{ label: 'Start', pick: fn }, { label: 'Ground', cls: 'on', pick: fn }], undo: { on: undo, tip: 'Undo', op: 1 }, redo: { on: fn, tip: 'Redo', op: 1 },
    extra: [{ label: 'Start over…', on: fn }], fit: { dot: '#3fb950', text: 'Fits', tip: 't' }, secondary: { label: 'Download', on: fn },
    primary: { label: 'Send', on: send }, versions: { label: 'Versions', on: fn }, save: { label: 'Save', on: fn, menu: [] } };
  const words = (n) => by(n, 'button').map(text).filter(Boolean).sort().join();
  const at = (lv) => { STATE.next = lv; const r = render(S.TopBar, full); STATE.next = undefined; return r; };
  const kids = (n) => n.kids.map((k) => (k.type === 'nav' ? 'tabs' : String(k.props.className || k.type).split(' ')[0]));
  ok(kids(at(1)).indexOf('tabs') === kids(at(1)).length - 1 && /\bst-top-rows\b/.test(at(1).props.className), 'level 1: the tabs move to their own row, last in the bar', kids(at(1)).join());
  ok(kids(at(2)).join() === 'st-crumb,st-acts,tabs,st-quiet', 'level 2: the name and the acts, then the tabs, then the quiet buttons', kids(at(2)).join());
  const acts = by(at(2), 'div', 'st-acts')[0], quiet = by(at(2), 'div', 'st-quiet')[0];
  ok(['Download', 'Send', 'Save'].every((w) => words(acts).includes(w)) && ['Start over…', 'Versions'].every((w) => words(quiet).includes(w)),
    'Save, Send and Download stay with the name; the extras and Versions go under the tabs', words(acts) + ' / ' + words(quiet));
  ok([0, 1, 2, 3].every((lv) => words(at(lv)) === words(at(0))), 'every level draws every control: nothing is hidden or put in a menu');
  ok(/\bst-top-wrap\b/.test(at(3).props.className) && !/\bst-top-wrap\b/.test(at(2).props.className), 'level 3, the last, lets the rows wrap');
  ok(at(true).props.className === 'st-top', 'a state that is not a level is level 0');
  // S.topCrowded reads rects: two pieces that meet, a piece out of the bar, a word cut short
  const el = (cls, l, r, kidz, more) => Object.assign({ className: cls, tagName: 'DIV', scrollWidth: r - l, clientWidth: r - l, children: kidz || [],
    getBoundingClientRect: () => ({ left: l, right: r, top: 0, bottom: 30, width: r - l, height: 30 }), querySelector: () => null }, more || {});
  const barOf = (kidz) => el('st-top', 0, 1000, kidz);
  ok(S.topCrowded(barOf([el('st-crumb', 0, 300, [el('', 0, 100), el('', 110, 300)]), el('', 320, 400)])) === false, 'apart, the bar is not crowded');
  ok(S.topCrowded(barOf([el('st-crumb', 0, 300, [el('', 0, 100), el('', 110, 300)]), el('', 290, 400)])) === true, 'a button over the crumb is crowded');
  ok(S.topCrowded(barOf([el('st-crumb', 0, 300, [el('', 0, 100), el('', 110, 360)]), el('', 380, 400)])) === true, 'a crumb piece spilling out of the crumb is crowded');
  ok(S.topCrowded(barOf([el('', 0, 100), el('', 900, 1010)])) === true, 'a piece past the bar’s edge is crowded');
  ok(S.topCrowded(barOf([el('', 0, 100, [], { scrollWidth: 140 })])) === true, 'a word cut short is crowded');
  ok(S.topCrowded(barOf([Object.assign(el('st-steps', 0, 1000, [el('', -40, 100), el('', 100, 1040)]), { tagName: 'NAV' })])) === true, 'tabs spilling past their row are crowded');
  ok(S.topCrowded(null) === false, 'no bar, nothing to measure');
  // N1 (v1.9.4, owner): the bar has no Go to menu: a goTo prop draws nothing (the list on the left
  // reaches every step, and its last row is Render)
  const gt = render(S.TopBar, { crumb: 'Clock', goTo: { label: 'Go to', tip: 'Jump', value: 'dial', opts: [{ v: 'dial', label: 'Dial' }], pick: () => {} } });
  ok(!by(gt, 'select').length && !/Go to/.test(text(gt)), 'no Go to menu in the top bar, whatever it is handed');
  const rpress = []; const LR = (active) => render(S.Layers, { rows: [], render: { label: 'Render', note: 'Save, size, frame rate and export', title: 't', active, on: () => rpress.push(1) } });
  const lr = by(LR(false), 'button', 'st-lrender')[0];
  ok(lr && text(lr) === 'RenderSave, size, frame rate and export' && lr.props['aria-pressed'] === 'false', 'the Layers list ends with the Render row', lr && text(lr));
  lr.props.onClick();
  ok(rpress.length === 1 && /\bon\b/.test(by(LR(true), 'button', 'st-lrender')[0].props.className), 'it opens Render, and is marked while Render is open');
  ok(!by(render(S.Layers, { rows: [] }), 'button', 'st-lrender').length, 'no render prop, no row');
  const er = S.layerRows([{ id: 'a', band: 'b', label: 'A' }, { id: 'f', band: 'b', label: 'F', parent: 'a', noEye: true }], { move: () => ({ ok: false }), pick: () => {}, hidden: () => false, toggleEye: () => rpress.push('eye') });
  ok(er[1].eyeVis === 'visible' && er[2].eyeVis === 'hidden', 'a row with nothing to hide hides its eye');
  er[2].eyeToggle({ stopPropagation() {} });
  ok(rpress.indexOf('eye') < 0, 'and its eye does nothing');
  let rendered = 0;
  STATE.next = true;
  const fp = render(S.FitButton, { fit: { dot: 'x', text: 'Fits', panel: [{ label: 'Rows', text: '3 of 24' }], go: { label: 'Open Render', tip: 't', on: () => rendered++ } } });
  STATE.next = undefined;
  const goB = by(fp, 'button', 'st-fit-go')[0];
  ok(goB && text(goB) === 'Open Render', 'the fit\u2019s panel offers Render', goB && text(goB));
  STATE.set = undefined; goB.props.onClick();
  ok(rendered === 1 && STATE.set === false, 'pressing it opens Render and closes the panel');
  STATE.next = true;
  ok(!by(render(S.FitButton, { fit: { dot: 'x', text: 'Fits', panel: [{ label: 'Rows', text: '3' }] } }), 'button', 'st-fit-go').length, 'without it the panel is the readings alone');
  STATE.next = undefined;
}

// ---- panes, stage, glass, toolbar
{
  ok(render(S.Pane, { side: 'left' }).props.className === 'st-side st-left' && render(S.Pane, { side: 'right' }).type === 'aside' && render(S.Pane, { side: 'right' }).props.className === 'st-side st-right', 'a pane on either side');
  ok(render(S.Stage, {}).type === 'main' && render(S.Stage, {}).props.className === 'st-stage', 'the stage');
  const ref = { current: null }, down = fn;
  const g = render(S.Glass, { size: 300, round: '50%', scrollRef: ref, onPointerDown: down, zoomTag: 'Fit · 1.00×', status: 'Reopened', children: { type: 'canvas', props: {}, kids: [] } });
  const sc = by(g, 'div', 'st-scroll')[0], gl = by(g, 'div', 'st-glass')[0];
  ok(typeof sc.props.ref === 'function' && sc.props.onPointerDown === down && gl.props.style.width === '300px' && gl.props.style.borderRadius === '50%', 'the glass is sized and round in a scroll it measures');
  ok(by(gl, 'canvas').length === 1, 'and holds the app’s canvas');
  ok(text(by(g, 'div', 'st-ztag')[0]) === 'Fit · 1.00×' && text(by(g, 'div', 'st-toast')[0]) === 'Reopened', 'the zoom tag and the status over it');
  ok(!by(render(S.Glass, { size: 300 }), 'div', 'st-toast').length, 'no status, no toast');
  // Fit: the glass measures its own scroll after a render and reports the size Fit draws at
  ok(sc.props.ref.length === 1, 'the scroll takes a ref callback the glass measures with');
  const fits = [];
  effects.length = 0;
  const g2 = render(S.Glass, { size: 466, scrollRef: ref, onFit: (px) => fits.push(px) });
  by(g2, 'div', 'st-scroll')[0].props.ref({ getBoundingClientRect: () => ({ width: 596, height: 580 }) });
  effects.forEach((e) => e());
  ok(fits.join() === '540' && ref.current && ref.current.getBoundingClientRect().width === 596, 'Fit is the pane’s smaller side less the ring’s margin, and the app’s ref holds the scroll', fits.join());
  effects.forEach((e) => e());
  ok(fits.length === 1, 'an unchanged pane reports nothing');
  ok(S.fitOf(150, 150) === 160 && S.fitOf(1240, 1032) === 992, 'never under 160');
  const play = fn, wipe = fn;
  const tb = render(S.Toolbar, { play: { icon: '▶', label: 'Play', on: play }, time: [{ label: 'Live', cls: 'on' }], view: T.VIEWS.map(([id, label]) => ({ label })), zoom: null,
    render: T.RENDERS.map(([id, label]) => ({ label })), wipe: { value: 200, on: wipe }, children: { type: 'button', props: { className: 'mine' }, kids: ['⚙'] } });
  ok(by(tb, 'button', 'st-play')[0].props.onClick === play && by(tb, 'div', 'ui-seg').length === 3, 'play, then the time, view and render choices');
  ok(by(tb, 'input')[0].props.value === 200 && by(tb, 'input')[0].props.onChange === wipe, 'the split’s wipe while splitting');
  ok(by(tb, 'button', 'mine').length === 1, 'and the app’s own tools after them');
  ok(by(render(S.Toolbar, { view: [{ label: 'Fit' }], zoom: T.ZOOMS.map((z) => ({ label: z + '×' })) }), 'div', 'ui-seg').length === 2, 'the zoom stops only while magnifying');
}

// ---- true size's instruments, from the screen's own answers
{
  const V = T.view({ view: 'true', cal: 1.25, calibrated: true });
  const solve = fn, card = fn;
  const p = S.calProps(V, { min: 0.5, max: 3, step: 0.005, value: 1.25, onChange: fn, up: fn, down: fn, solve, reset: fn, solveCard: card });
  ok(p.show && p.ruler.px === V.rulerPx && p.ruler.ticks.length === 41 && p.cal.text === V.calText && p.card.w === V.card.w && p.card.solve === card, 'the instruments carry the view’s ruler and the card at this calibration');
  const c = render(S.Calibrate, p);
  ok(by(c, 'div', 'st-ruler')[0].props.style.width === V.rulerPx + 'px' && by(c, 'div', 'st-tick').length === 41 && by(c, 'div', 'st-tlab').length === 5, 'the ruler: forty-one ticks, five labels');
  ok(by(c, 'div', 'st-card')[0].props.style.width === V.card.w + 'px' && by(c, 'input').filter((i) => i.props.onChange === card).length === 1, 'the bank card outline and its reading');
  ok(by(c, 'input').filter((i) => i.props.onChange === solve).length === 1 && /True size: /.test(text(c)), 'the ruler’s reading, and the caption');
  const fit = render(S.Calibrate, S.calProps(T.view({ view: 'fit', cal: 1 }), {}));
  ok(!by(fit, 'div', 'st-ruler').length && /Fitted to the stage/.test(text(fit)), 'outside True size only the caption shows');
  ok(!by(render(S.Calibrate, S.calProps(V, { solve })), 'div', 'st-card').length, 'and with no card handler, no card');
}

// ---- status notes (owner, 2026-11-09): prompts fade, work in progress stays, errors keep a ×
{
  const K = S.noteKind;
  ok(['Starting from Skeleton: Continue when you are ready', 'Redone', 'Opened “Sea” from the library', 'Exported “Sea” as x.orbtheme', 'Not exported'].every((t) => K(t) === 'note'),
     'a prompt or an acknowledgement is a note that fades');
  ok(['Baking “Sea”…', 'Waiting for the movement to finish drawing (8 of 15 frames) — keep this window in front', 'Sending "Sea" to 1.2.3.4 — 40% of 3 B to the hub'].every((t) => K(t) === 'busy'),
     'work in progress stays while it runs');
  ok(['Not baked: the movement stopped drawing at 8 of 15 frames', 'Not sent: HTTP 500', 'Could not reopen that theme: gone', 'Send failed: reset', 'Not baked: the Tint bake did not answer in 120 s'].every((t) => K(t) === 'error'),
     'an error is an error');
  let gone = 0;
  const err = render(S.Glass, { size: 466, status: 'Not baked: no hand at all', onDismiss: () => { gone++; } });
  const x = by(err, 'button', 'st-x')[0];
  ok(by(err, 'div', 'st-err').length === 1 && x && (x.props.onClick(), gone === 1), 'an error carries a × that dismisses it');
  const nt = render(S.Glass, { size: 466, status: 'Redone' });
  ok(by(nt, 'div', 'st-fade').length === 1 && !by(nt, 'button', 'st-x').length, 'a note fades and has nothing to press');
}

// ---- the send and the duplicate question, from the sender's own state
{
  ok(render(S.SendModal, S.sendProps(null, '', fn)) === null, 'no send, no modal');
  const cancel = fn;
  const a = S.sendProps({ canCancel: true, cancelling: false }, 'Sending "Scope" — 40%', cancel);
  ok(a.open && a.line === 'Sending "Scope" — 40%' && /Cancel stops it cleanly/.test(a.hint) && !a.noCancel && a.cancelLabel === 'Cancel' && a.onCancel === cancel, 'while the bytes are the page’s, Cancel is live');
  const b = S.sendProps({ canCancel: false, cancelling: false }, '', cancel);
  ok(b.noCancel && b.line === 'Building the theme…' && /cannot be stopped part way/.test(b.hint), 'once the orb holds the job, it waits');
  const c = S.sendProps({ canCancel: false, cancelling: true }, 'x', cancel);
  ok(c.cancelLabel === 'Cancelling…' && /stops before anything reaches the orb/.test(c.hint), 'a cancel in flight says so');
  const m = render(S.SendModal, a);
  ok(by(m, 'div', 'st-modal').length === 1 && /Sending to the orb/.test(text(m)) && by(m, 'button')[0].props.onClick === cancel && !by(m, 'button')[0].props.disabled, 'the modal draws the line, the hint and Cancel');
  ok(by(render(S.SendModal, b), 'button')[0].props.disabled === true && b.cancelLabel === 'Waiting for the orb…', 'and, when it cannot stop, its button waits for the orb instead of offering a Cancel it cannot keep', b.cancelLabel);
  // owner, 2026-11-08: the verdict stays up, and a button closes it
  const v = S.sendProps({ done: true, outcome: 'ok' }, 'Sent to 192.0.2.7 as "Scope"', cancel), vm = render(S.SendModal, v);
  ok(v.open && /Sent to the orb/.test(text(vm)) && /as "Scope"/.test(text(vm)) && by(vm, 'button')[0].props.onClick === cancel && !by(vm, 'button')[0].props.disabled && text(by(vm, 'button')[0]) === 'Done',
     'a sent theme ends on its verdict with Done', text(vm));
  const vf = S.sendProps({ done: true, outcome: 'fail' }, 'Not sent: HTTP 500', cancel), vw = S.sendProps({ done: true, outcome: 'warn' }, 'x', cancel);
  ok(vf.title === 'Not sent' && vf.cancelLabel === 'Close' && !vf.noCancel && vw.cancelLabel === 'Done' && /check the orb/.test(vw.title), 'a failure ends on Close, an unwitnessed store on a check', vf.title + ' / ' + vw.title);
  ok(render(S.DupModal, S.dupProps(null, fn, fn)) === null, 'no question, no modal');
  const rep = fn, dis = fn, d = render(S.DupModal, S.dupProps({ nm: 'Scope', stem: 'radar-scope-000000000000', note: 'a different build' }, rep, dis));
  ok(/already on the card/.test(text(d)) && /radar-scope-000000000000/.test(text(d)) && /a different build/.test(text(d)), 'the duplicate names the theme, its card stem and the hub’s note');
  ok(by(d, 'button').map((x) => x.props.onClick === rep ? 'R' : x.props.onClick === dis ? 'C' : '?').join('') === 'CR' && by(d, 'div', 'st-modal')[0].props.onClick === dis, 'Cancel and Replace, and a click outside cancels');
}

// ---- the Render panel and the fit, from the verdict
{
  const V = T.fit({ rows: 3, cap: 24, want: 15, est: { est_fps: 9 } });
  ok(S.fitProps(V, 'tip').text === V.short && S.fitProps(V).dot === V.color, 'the top bar’s dot is the verdict');
  const send = fn, dl = fn;
  const r = render(S.RenderPanel, { badge: S.badgeProps(V, 'tip'), send: { note: 'pushes to 192.0.2.7', on: send }, downloads: [{ label: 'Download .orbtheme', note: 'FORMAT 3', on: dl }], note: '1/1 art asset held' });
  const vw = S.verdictWords(V);   // §3.4: the badge says the verdict in the kit’s own words, not measure.js’s English
  // v1.9.5 (owner, Honest readout): gears that step at another rate than the hands are named beside it
  {
    const V15 = T.fit({ rows: 3, cap: 24, want: 15, pace: 15 });
    ok(S.verdictWords(V15).short === 'Fits · 15 fps', 'one rate: the readout as before', S.verdictWords(V15).short);
    ok(S.verdictWords(Object.assign({}, V15, { gears: 5 })).short === 'Fits · 15 fps · gears 5', 'gears at 5 under 15 fps hands: both named', S.verdictWords(Object.assign({}, V15, { gears: 5 })).short);
    const Vs = T.fit({ rows: 3, cap: 24, want: 15, pace: 9 });
    ok(S.verdictWords(Object.assign({}, Vs, { gears: 4 })).short === 'Fits, slower · 9 fps · gears 4' && /the gears 4/.test(S.verdictWords(Object.assign({}, Vs, { gears: 4 })).note), 'and slower, and in the badge’s note', S.verdictWords(Object.assign({}, Vs, { gears: 4 })).note);
    ok(!/\u2014/.test(S.verdictWords(Object.assign({}, V15, { gears: 5 })).short), 'no em dash in the readout');
  }
  ok(text(by(r, 'div', 'st-badge')[0]).includes(vw.text) && text(by(r, 'div', 'st-badge')[0]).includes(vw.note) && by(r, 'div', 'st-badge')[0].props.style.borderColor === V.border, 'the badge is the verdict');
  const big = by(r, 'button', 'st-big');
  ok(big.length === 2 && big[0].props.onClick === send && /Send to orb/.test(text(big[0])) && big[1].props.onClick === dl, 'Send first, then the downloads');
  ok(/1\/1 art asset held/.test(text(r)), 'and the app’s warning line');
  ok(by(render(S.RenderPanel, { downloads: [] }), 'button').length === 0, 'off a hub there is no Send');
  const sv = fn, rs = by(render(S.RenderPanel, { send: { note: 'x', on: send }, save: { note: 'keep it', on: sv }, downloads: [] }), 'button', 'st-big');
  // §8.1 ruling 6: Save to library, Send to orb, then the export
  ok(rs.length === 2 && rs[0].props.onClick === sv && /Save to library/.test(text(rs[0])) && rs[1].props.onClick === send, 'Save to library sits above Send');
}

// ---- K7: the field kit, the fields, the layers panel
{
  const drafts = {}; let redraws = 0, got = null;
  const K = S.fieldKit({ drafts, refresh: () => redraws++, scope: () => 'arm', inherit: [{ re: /^Same as scope/, src: 'the scope' }, { re: /^Default\b/, src: 'the defaults' }] });
  const set = (v) => { got = v; };
  const r = K.Rg('Trail', 0.5, -10, 10, 0.1, set, '0.5');
  ok(r.isRange && r.isRow && !r.isHead && r.min === -10 && r.valText === '0.5', 'a slider row');
  r.on({ target: { value: '0.2' } }); ok(got === 0, 'it snaps to 0 within 1.5% of its span', got);
  r.on({ target: { value: '3.05' } }); ok(got === 3, 'and to a whole number within 0.6% on a fine one', got);
  r.onNum({ target: { value: '99' } }); ok(got === 10, 'a typed value is clamped to the range', got);
  r.onNum({ target: { value: '' } }); ok(got === 10, 'and an empty box changes nothing');
  const sl = K.Sl('Ring colour', 'inherit', [{ v: 'inherit', label: 'Same as scope' }, { v: 'red', label: 'Red' }], set);
  ok(sl.isSelect && sl.opts[0].sel && sl.hasLink && /the scope/.test(sl.linkText) && sl.linkCursor === 'default', 'a select that follows its source says so');
  const sl2 = K.Sl('Ring colour', 'red', [{ v: 'inherit', label: 'Same as scope' }, { v: 'red', label: 'Red' }], set);
  ok(sl2.linkText === '↺ re-link' && (sl2.relink(), got === 'inherit'), 'set here, one click re-links it', got);
  ok(!K.Sl('Band', 'a', [{ v: 'a', label: 'Match movement' }], set).hasLink, 'a choice no inherit rule names is a plain choice');
  const dflt = K.Sl('Length', 'def', [{ v: 'def', label: 'Default (the arm’s)' }, { v: 'long', label: 'Long' }], set);
  ok(dflt.hasLink && /the defaults/.test(dflt.linkText), 'a later rule applies when the first names no option', dflt.linkText);
  const swIn = K.Sw('Band', 'inherit', [{ k: 'b1', label: 'Green', bg: '#0f0' }], set, [{ label: 'Same as scope', text: '=' }], () => 'inherit');
  ok(swIn.hasLink && /the scope/.test(swIn.linkText), 'an extra option stands for the value vOf names, so following reads as linked', swIn.linkText);
  const ch = K.Ch('Arm', 'wedge', [{ v: 'wedge', label: 'Wedge' }, { v: 'needle', label: 'Needle' }], set);
  ok(ch.isChips && ch.opts[0].cls === 'on' && ch.opts[1].cls === '' && (ch.opts[1].pick(), got === 'needle'), 'chips mark the choice and pick');
  const sw = K.Sw('Band', 'b2', [{ k: 'b1', label: 'Green', bg: '#0f0' }, { k: 'b2', label: 'Amber', bg: '#fa0' }], set, [{ label: 'Same as scope', text: '=', bg: '#1c2330', bd: '#2b3540', pick: () => set('inherit') }], (o) => 'inherit');
  ok(sw.isSwatch && sw.valText === 'Amber' && sw.opts.length === 3 && sw.opts[2].bd === 'var(--fg)' && sw.hasLink && !('v' in sw.opts[0]), 'swatches name the chosen one; an extra option stays as given', JSON.stringify(sw.opts[0]));
  const co = K.Co('Ink', '#112233', set);
  S.setPalette('classic');
  ok(co.isColor && co.value === '#112233' && co.hexTitle === 'rgb 17, 34, 51' && co.opts.length === 1 + S.PALETTES.classic.length && !co.picker && !co.pre, 'a colour: Auto and the classic palette, no picker, no preset named');
  ok(S.PALETTES.classic.slice(0, S.INKS.length).every((c, i) => c[0] === S.INKS[i][0]), 'the classic palette starts with the inks');
  co.onHex({ target: { value: '#12' } });
  ok(drafts['arm:Ink'] === '#12' && redraws === 1 && K.Co('Ink', '#112233', set).hexText === '#12', 'a half-typed hex is kept as a draft under its scope and redrawn');
  co.onHex({ target: { value: '10, 20, 30' } });
  ok(got === '#0a141e' && !('arm:Ink' in drafts), 'r, g, b is read as a colour and clears the draft', got);
  ok(S.parseColor('#abc') === '#aabbcc' && S.parseColor('rgb(300,0,0)') === null && S.parseColor('nope') === null, 'colour parsing');
  ok(K.Co('Ink', 'none', set, 'Auto', 'x', { none: true }).valText === 'None' && K.Co('Ink', '', set, 'Auto', 'x', { noAuto: true }).opts.length === S.PALETTES.classic.length, 'None and no-Auto');
  // §12.5: the preset's colour first, and the palette chosen once for every row
  const pc = K.Co('Ink', '#112233', set, '', 'x', { noAuto: true, preset: '#3DFF8E' });
  ok(pc.pre && pc.pre.bg === '#3DFF8E' && pc.pre.text === 'P' && (pc.pre.pick(), got === '#3DFF8E'), 'the preset’s colour is offered first, and picks it');
  ok(K.Co('Ink', '#3dff8e', set, '', 'x', { preset: '#3DFF8E' }).pre.bd === 'var(--fg)', 'the preset swatch is marked while the colour is the preset’s, in any case');
  const tabs = pc.palTabs.map((t) => t.label).join();
  pc.palTabs[1].pick();
  const vv = K.Co('Ink', '#112233', set, '', 'x', { noAuto: true });
  ok(tabs === 'Classic,Vivid,Any' && S.palette === 'vivid' && vv.opts.length === S.PALETTES.vivid.length && vv.palTabs[1].on && redraws > 1, 'Vivid shows the vivid palette on every row after', tabs);
  S.setPalette('any');
  const va = K.Co('Ink', '#112233', set, '', 'x', { noAuto: true });
  ok(va.picker && va.opts.length === 0, 'Any is the system picker, no swatches');
  S.setPalette('classic');
  const rows = [1, 2, 3, 4, 5, 6, 7].map((i) => K.Nt('n' + i, 'x'));
  let opened = 0;
  const f5 = K.fold(rows, 5, false, () => opened++);
  ok(f5.length === 6 && /More \(2\)/.test(f5[5].opts[0].label) && (f5[5].opts[0].pick(), opened === 1), 'a long run folds to its first rows and a More chip');
  ok(K.fold(rows, 5, true, () => {}).length === 8 && K.fold(rows.slice(0, 3), 5, false, () => {}).length === 3, 'open shows all with Less; a short run is not folded');
  // the component
  const F = render(S.Fields, { fields: [K.H('Arm'), r, sl, co, K.Tx('Name', 'Scope', set), K.Fi('Image', set), K.Nt('', 'a note')] });
  ok(by(F, 'div', 'st-sec').length === 1 && by(F, 'div', 'st-row').length === 5, 'one head, five rows: the note is no row of its own');
  const rowsF = by(F, 'div', 'st-row');
  ok(rowsF[0].props.className === 'st-row rng' && rowsF.slice(1).every((x) => x.props.className === 'st-row wide'), 'a slider row gives the value column to the slider; every other row is wide');
  // a slider's reading: the number (in px, a multiple or a percentage) is the box's; words sit under it
  const slv = (vt, v) => { const X = render(S.Fields, { fields: [K.Rg('Size', v, 0, 400, 1, set, vt)] }); return { u: by(X, 'span', 'st-u').map(text), c: by(X, 'div', 'st-cname').map(text).join('') }; };
  const s1 = slv('120px', 120), s2 = slv('80%', 0.8), s3 = slv('4 px past the rings', 4), s4 = slv('closed', 0);
  ok(!s1.c && !s2.c, 'a slider reading only its number (in px, or as a percentage) is not repeated', JSON.stringify([s1, s2]));
  ok(s3.c === '4 px past the rings' && s4.c === 'closed', 'words sit under the slider, short or long', JSON.stringify([s3, s4]));
  ok(!s1.u.length && !s3.u.length && !s4.u.length, 'and nothing rides beside the number box, so every slider in a pane is one width');
  // a section folds: a closed head hides its rows until the next head, and says so with its arrow
  let shutClicks = 0;
  const FF = render(S.Fields, { fields: [K.Tx('Name', 'x', set), K.H('Shut', null, { open: false, toggle: () => shutClicks++ }), K.Rg('Hidden', 1, 0, 2, 1, set, '1'),
    K.H('Open', null, { open: true, toggle: () => {} }), K.Rg('Shown', 1, 0, 2, 1, set, '1')] });
  const secs = by(FF, 'div', 'st-sec'), rowsFF = by(FF, 'div', 'st-row');
  ok(secs.length === 2 && rowsFF.length === 2 && text(secs[0]).indexOf('▸') === 0 && text(secs[1]).indexOf('▾') === 0, 'a closed section hides its rows; the Name above every section always shows', rowsFF.length);
  secs[0].props.onClick(); ok(shutClicks === 1, 'clicking a section head toggles it');
  // a reading prints its value on the row, its why on the hover
  const RR = render(S.Fields, { fields: [K.Rd('Frame rate', '12 fps', 'why')] });
  ok(text(by(RR, 'div', 'st-cname')[0]) === '12 fps' && by(RR, 'label')[0].props.title === 'why', 'a reading prints its value, its why rides the hover');
  // a canvas row hands its ref to the app, which draws into it
  const ref = () => {}, CC = render(S.Fields, { fields: [K.Cv('Pivot', ref, 112, 96, set, set)] });
  ok(by(CC, 'canvas').length === 1 && by(CC, 'canvas')[0].props.ref === ref && by(CC, 'canvas')[0].props.width === 112, 'a canvas row carries the app\u2019s ref and its pixel size');
  ok(by(rowsF[0], 'input').length === 2 && by(rowsF[1], 'select')[0].props.value === 'inherit' && by(rowsF[1], 'span').some((x) => /the scope/.test(text(x))), 'a slider with its number box; a select with its link');
  ok(by(rowsF[2], 'button', 'st-sw').length === 1 && by(rowsF[2], 'button', 'st-sw-cur').length === 1 && by(rowsF[2], 'input').length === 1 && !by(rowsF[2], 'div', 'st-pal-box').length,
    'a colour row, shut: the colour itself and its hex box');
  STATE.next = true;
  const openRow = by(render(S.Fields, { fields: [co] }), 'div', 'st-row')[0];
  STATE.next = undefined;
  ok(by(openRow, 'div', 'st-pal-box').length === 1 && by(openRow, 'button', 'st-sw').length === 1 + co.opts.length && by(openRow, 'div', 'st-pal')[0].kids.length === 3,
    'open: the palette tabs and the palette’s swatches under it');
  // Y5 (clock-yes-items-design §5): Your colours in the picker. Off (or no palette): today's
  // picker, nothing of it drawn. On: None and Auto first, then Your colours with Edit your
  // colours…, then the palette tabs; a pick writes the hex and links; any other edit unlinks
  {
    const calls = [], P = (on, linked) => ({ on, slots: [{ name: 'Paper', hex: '#f3efe6' }, { name: 'Ink', hex: '#101820' }],
      linked: (a) => (a === 'h1' && linked != null ? linked : -1), link: (a, i) => calls.push(['link', a, i]), unlink: (a) => calls.push(['unlink', a]), edit: () => calls.push(['edit']) });
    const got = [];
    const row = (pal, X, open) => {
      const KK = S.fieldKit({ palette: pal }), f = KK.Co('Hand', '#123456', (v) => got.push(v), 'Auto', 'x', Object.assign({ addr: 'h1' }, X || {}));
      STATE.next = open ? true : undefined; const r = by(render(S.Fields, { fields: [f] }), 'div', 'st-row')[0]; STATE.next = undefined;
      return { f, r };
    };
    const off = row(P(false), { none: true }, true), none = row(null, { none: true }, true);
    ok(!off.f.yours && !by(off.r, 'div', 'st-yours').length && !none.f.yours && by(off.r, 'button', 'st-sw').length === by(none.r, 'button', 'st-sw').length,
      'Your colours off, or no palette: the picker is today’s');
    const on = row(P(true), { none: true }, true);
    const box = by(on.r, 'div', 'st-pal-box')[0], parts = box.kids.map((k) => (k.props.className || '').split(' ')[0] || k.type);
    ok(on.f.yours && parts[0] === 'ui-chips' && by(box.kids[0], 'button', 'st-sw').length === 2 && parts[1] === 'st-yours' && parts[2] === 'st-pal',
      'on: None and Auto first, then Your colours, then the palette’s tabs', parts.join(','));
    ok(/Your colours/.test(text(box.kids[1])) && by(box.kids[1], 'button', 'st-sw-yours').length === 2 && by(box.kids[1], 'button').some((b) => text(b) === 'Edit your colours…'),
      'Your colours: its slots and Edit your colours…');
    ok(!!row(P(true), {}, true).f.yours && !S.fieldKit({ palette: P(true) }).Co('No address', '#123456', () => {}, 'Auto').yours, 'a row with no address offers no slot to follow');
    on.f.yours.slots[1].pick();
    ok(got.pop() === '#101820' && JSON.stringify(calls.pop()) === JSON.stringify(['link', 'h1', 1]), 'a pick writes the slot’s hex and links the field');
    const ln = row(P(true, 0), { none: true }, false);
    ok(text(by(ln.r, 'div', 'st-follows')[0]) === 'Follows Paper', 'a linked field says what it follows', text(ln.r));
    calls.length = 0;
    ln.f.opts[0].pick(); ln.f.onHex({ target: { value: '#00ff00' } }); ln.f.on({ target: { value: '#0000ff' } }); ln.f.opts[2].pick();
    ok(calls.filter((c) => c[0] === 'unlink').length === 4 && got.slice(-4).join() === 'none,#00ff00,#0000ff,' + ln.f.opts[2].bg, 'None, a typed hex, the system picker and a swatch each unlink it', JSON.stringify(calls));
    by(by(on.r, 'div', 'st-yours')[0], 'button').filter((b) => text(b) === 'Edit your colours…')[0].props.onClick();
    ok(JSON.stringify(calls.pop()) === JSON.stringify(['edit']), 'Edit your colours… opens the sheet');
  }
  const lab5 = by(rowsF[4], 'label')[0];
  ok(lab5.props.title === 'a note' && by(rowsF[4], 'span', 'st-tip').length === 1 && !/a note/.test(text(F)), 'a note is the hover text of the row above it, marked, and not printed');
  const G2 = render(S.Fields, { fields: [K.H('Arm'), K.Nt('', 'about arms'), K.Nt('Rule', 'a labelled note')] });
  ok(by(G2, 'div', 'st-sec')[0].props.title === 'about arms' && by(G2, 'div', 'st-row').length === 1 && by(by(G2, 'div', 'st-row')[0], 'span', 'st-tip')[0].props.title === 'a labelled note',
    'under a head it is the head’s; a labelled note keeps a row with only its mark');
  // ---- three depths (clock-bench-phase1 §4.3, §5.1, P2-1): Look open, Fine-tune folded, Watchmaker a drawer
  const L = (key, t) => ({ key, text: t, hint: '', tag: '' });
  const dfs = [K.Tx(L('t.name', 'Name'), 'x', set), K.H(L('t.shape', 'Shape'), null, { open: false, toggle: () => {} }), K.Sl(L('t.style', 'Style'), 'a', [{ v: 'a', label: 'A' }], set),
    K.mk({ label: ' ', isChips: true, opts: [{ label: 'Play', pick: set }] }), K.Rg(L('t.width', 'Width'), 1, 0, 2, 1, set, '1'), K.Nt('', 'about width'),
    K.H(L('t.paint', 'Paint')), K.Co(L('t.colour', 'Colour'), '#112233', set, '', 'x'), K.Rg(L('t.glow', 'Glow'), 1, 0, 2, 1, set, '1'), K.Rg(L('t.wear', 'Wear'), 1, 0, 2, 1, set, '1')];
  const plain = render(S.Fields, { fields: dfs });
  ok(!by(plain, 'button', 'st-dhead').length && by(plain, 'div', 'st-sec').length === 2 && by(plain, 'div', 'st-row').length === 4,
    'an app that passes no depth draws as today: its own section folds, no depth heads', by(plain, 'div', 'st-row').length);
  const dep = { look: ['t.style', 't.colour'], fine: ['t.width', 't.colour', 't.nothing'] };
  const g = S.depthGroups(dfs, dep), keysOf = (a) => a.map((f) => (f.isHead ? '#' : '') + (f.key || '·')).join(',');
  ok(keysOf(g.look) === '#t.shape,t.style,·,#t.paint,t.colour' && keysOf(g.fine) === '#t.shape,t.width,·' && keysOf(g.wm) === 't.name,#t.paint,t.glow,t.wear',
    'a table puts each row in its depth, under the head it stood under; a row with no key stays with the row before it; a key in two depths takes the shallower; the rest is Watchmaker',
    keysOf(g.look) + ' / ' + keysOf(g.fine) + ' / ' + keysOf(g.wm));
  ok(g.look.concat(g.fine, g.wm).filter((f) => f.isRow).length === dfs.filter((f) => f.isRow).length, 'no row is lost and none is drawn twice');
  ok(S.depthGroups([K.mk({ label: ' ', isChips: true, opts: [] }), K.Rg(L('t.width', 'Width'), 1, 0, 2, 1, set, '1')], dep).fine.length === 2 && S.depthGroups([K.Nt('lonely', 'x')], dep).wm.length === 1,
    'a row with no key first in its section goes with the next keyed row; alone, to Watchmaker');
  ok(g.look.concat(g.fine).filter((f) => f.isHead).every((f) => f.fold === null), 'a section head inside a depth stands open (the depths fold now)');
  const toggled = [];
  const shut2 = render(S.Fields, { fields: dfs, depth: dep, fold: { fine: false, wm: false, toggle: (w) => toggled.push(w) } });
  const dh = by(shut2, 'button', 'st-dhead');
  ok(dh.length === 2 && text(dh[0]).indexOf('Fine-tune') === 0 && /^Fine-tune1 control/.test(text(dh[0])) && text(dh[1]).indexOf('Watchmaker') === 0 && /3 controls/.test(text(dh[1])) && dh.every((b) => b.props['aria-expanded'] === 'false'),
    'Fine-tune and the Watchmaker drawer: each a head with its count, closed', dh.map(text).join(' | '));
  ok(by(shut2, 'div', 'st-row').length === 3 && by(shut2, 'select').length === 1, 'closed, only Look’s rows are drawn', by(shut2, 'div', 'st-row').length);
  dh[0].props.onClick(); dh[1].props.onClick();
  ok(toggled.join() === 'fine,wm', 'each head asks the app to open it (the fold is the app’s view state)', toggled.join());
  // v1.9.5 (owner): a depth counts only what the author can set: a reading (Rd) and a note are not controls
  {
    const rdOnly = render(S.Fields, { fields: [K.Rg(L('t.style', 'Style'), 1, 0, 2, 1, set, '1'), K.Rd(L('t.last', 'Last send'), 'about 5 fps on the orb')], depth: { look: ['t.style'] }, fold: { fine: false, wm: false, toggle: () => {} } });
    const h1 = by(rdOnly, 'button', 'st-dhead');
    ok(h1.length === 1 && /^Watchmaker/.test(text(h1[0])) && !/control/.test(text(h1[0])) && text(h1[0]).includes(S.words('studio')('studio.depth-count-none')),
      'a depth holding one reading says it holds readings, never “1 control”', h1.map(text).join(' | '));
    const mixed = render(S.Fields, { fields: [K.Rg(L('t.style', 'Style'), 1, 0, 2, 1, set, '1'), K.Rd(L('t.last', 'Last send'), 'x'), K.Nt('', 'a note'), K.Ch(L('t.pace', 'Pace'), 'a', [{ v: 'a', label: 'A' }, { v: 'b', label: 'B' }], set)], depth: { look: ['t.style'] }, fold: { fine: false, wm: false, toggle: () => {} } });
    ok(/1 control$/.test(text(by(mixed, 'button', 'st-dhead')[0]).replace(/[▸▾]/g, '')), 'beside a reading and a note, the one choice is counted as one control', text(by(mixed, 'button', 'st-dhead')[0]));
    ok(S.isControl(K.Rg(L('t.a', 'A'), 1, 0, 2, 1, set, '1')) && !S.isControl(K.Rd(L('t.b', 'B'), 'x')) && !S.isControl(K.Nt('', 'n')) && !S.isControl(K.H(L('t.c', 'C'))), 'isControl: a slider is one; a reading, a note, a head are not');
  }
  const open2 = render(S.Fields, { fields: dfs, depth: dep, fold: { fine: true, wm: true, toggle: () => {} } });
  ok(by(open2, 'div', 'st-row').length === 7 && by(open2, 'section', 'st-drawer')[0].props.className.indexOf('open') >= 0 && by(open2, 'button', 'st-dhead').every((b) => b.props['aria-expanded'] === 'true'),
    'opened, every row is there, one press away at most', by(open2, 'div', 'st-row').length);
  ok(!by(render(S.Fields, { fields: [K.Rg(L('t.width', 'Width'), 1, 0, 2, 1, set, '1')], depth: { look: ['t.width'] } }), 'button', 'st-dhead').length, 'an empty depth draws no head');
  ok(S.depthTable('nope') === null && (window.OrbData['depth:demo'] = { hand: { look: ['a.b'] } }, S.depthTable('demo').hand.look[0] === 'a.b'), 'the app’s table is read from its depth file, none when it has none');
  delete window.OrbData['depth:demo'];
  // ---- Look as pictures (P2-2): a choice whose options carry a picture is a grid of tiles
  const picked = [], paint = () => {};
  const tl = K.Sl(L('t.style', 'Style'), 'b', [{ v: 'a', label: 'Arrow', draw: paint }, { v: 'b', label: 'Baton', draw: paint }, { v: 'm', label: 'Marker' }], (v) => picked.push(v));
  ok(tl.pics === true && K.Sl('Plain', 'a', [{ v: 'a', label: 'A' }], set).pics === false && K.Ch('Four', 'a', [1, 2, 3, 4].map((n) => ({ v: 'o' + n, label: 'O' + n, draw: paint })), set).pics === true,
    'a choice with pictures is marked for tiles (a select or a long choice); one without stays a select');
  const TR = by(render(S.Fields, { fields: [tl] }), 'div', 'st-row')[0], tb = by(TR, 'button', 'st-tile');
  ok(!by(TR, 'select').length && tb.length === 3 && TR.props.className.indexOf('st-tilerow') >= 0, 'drawn as tiles, one per option, on a row of their own width', tb.length);
  ok(by(tb[0], 'canvas')[0].props.ref === paint && !by(tb[2], 'canvas').length && text(by(tb[2], 'span', 'st-tile-x')[0]) === 'M' && text(tb[1]).indexOf('Baton') >= 0,
    'each tile paints through the option\u2019s own ref; one with no picture shows its first letter; every tile names itself');
  ok(tb[1].props['aria-pressed'] === 'true' && tb[1].props.className.indexOf('on') >= 0 && tb[0].props['aria-pressed'] === 'false' && tb.every((b) => b.props.type === 'button'), 'the chosen tile is pressed (and says so to a screen reader)');
  tb[2].props.onClick(); tb[0].props.onClick();
  ok(picked.join() === 'm,a', 'pressing a tile chooses its option', picked.join());
  const chT = by(render(S.Fields, { fields: [K.Ch('Four', 'zz', [1, 2, 3, 4].map((n) => ({ v: 'o' + n, label: 'O' + n, draw: paint })), set)] }), 'button', 'st-tile');
  ok(chT.length === 4, 'a long choice\u2019s "nothing chosen" entry is no tile', chT.length);
}
{
  // §12.5: the screen, one controller for every editor: the app's state, the OS's meaning
  let st = { view: 'fit', zoom: 2, fitPx: 400, cal: 1, open: false }; const said = [];
  const V = S.viewer({ get: () => st, set: (p) => { st = Object.assign({}, st, p); }, say: (t) => said.push(t) });
  ok(V.init().view === 'fit' && V.init('true').view === 'true', 'an editor opens on the view it names');
  V.setView('zoom'); ok(st.view === 'zoom' && st.zoom === 2, 'Magnify keeps a zoom');
  V.setZoom(9); ok(st.zoom === 4, 'a zoom past 4 is 4');
  V.setView('true'); ok(V.glass().size === T.screen.realCss(1) && /True size/.test(V.glass().zoomTag), 'True size draws the panel’s real width');
  V.solveRuler('20'); ok(st.cal === T.screen.fromRuler(1, 20) && V.calibrated() && /Ruler matched at 20 mm/.test(said.pop()), 'a ruler reading solves the calibration and says so');
  V.solveCard('900'); ok(/between 20 and 400/.test(said.pop()) && st.cal === T.screen.fromRuler(1, 20), 'an impossible card reading is refused, the calibration kept');
  V.onFit(401); ok(st.fitPx === 400, 'Fit ignores a 1 px wobble'); V.onFit(420); ok(st.fitPx === 420, 'and follows a real resize');
  const tb = V.toolScreen(); tb.on(); ok(st.open === true && V.panel().open && V.panel().cal.show, 'the ⚙ opens the screen panel, its instruments shown in True size');
  const tl = V.tool(); ok(tl.view.length === T.VIEWS.length && tl.view.filter((v) => v.cls === 'on').length === 1 && tl.zoom === null, 'the view options, one marked; zoom only while magnifying');
  const sp = render(S.ScreenPanel, V.panel());
  ok(sp.props.className === 'st-diag' && by(sp, 'div', 'st-cal').length === 1 && by(sp, 'div', 'st-card').length === 1, 'the screen panel holds the ruler and the bank card');
  ok(render(S.ScreenPanel, { open: false }) === null, 'a shut panel draws nothing');
  const tool = render(S.Toolbar, { screen: { open: true, on: fn } });
  ok(by(tool, 'button').some((b) => text(b) === '⚙' && /\bon\b/.test(b.props.className)), 'the toolbar carries the screen button');
}
{
  // §12.5: the start sheet and the library's rows
  const picked = [], forgot = [];
  let armed = null;
  const rows = S.libraryRows([{ name: 'Night', state: 'changed', at: 0 }, { name: 'Day', state: 'draft', at: 0, theme: { stale: 'old rows' } }],
    { version: '1.2.0', armed: 'Day', arm: (n) => { armed = n; }, open: (n) => picked.push(n), forget: (n, w) => forgot.push(n + ':' + w), meta: () => 'Brass · ' });
  ok(rows[0].tag === 'theme · unsent changes' && rows[0].changed && rows[1].tag === 'theme · needs a rebake' && /^Brass · /.test(rows[0].meta), 'each entry says what it is');
  rows[0].load(); rows[0].discard(); rows[0].del(); rows[1].del();
  ok(picked.join() === 'Night' && forgot.join() === 'Night:draft,Day:all' && armed === null && rows[1].delLabel === 'Press again', 'Open, Discard changes, and Delete asked twice');
  // v1.9.7: a row's picture is the saved file's thumbnail, else the site's picture of the design (one
  // exact same-origin shape), else none; nothing else in those fields becomes an image source
  {
    const DATA = 'data:image/png;base64,iVBORw0KGgo=', PV = '/studio-api/library/preview?design=m2wU3bvRP1FcPd8QWuLRQg&v=0123456789abcdef';
    const pic = (m) => S.libraryRows([Object.assign({ name: 'X', state: 'draft', at: 0 }, m)], { version: '1.2.0', open() {}, forget() {}, arm() {} })[0].thumb;
    ok(pic({ thumb: DATA, preview: PV }) === DATA, 'the saved thumbnail first');
    ok(pic({ preview: PV }) === PV, 'else the site’s picture of the design');
    const bad = ['https://evil.com/x.png', '//evil.com/x', '/studio-api/library/preview?design=x&v=0123456789abcdef', PV + '&x=1', 'javascript:alert(1)', PV.replace('/studio-api', '/api'), 7, null]
      .filter((p) => pic({ preview: p }) !== null);
    ok(!bad.length && pic({}) === null, 'any other value is no picture', JSON.stringify(bad));
  }
  // the start (§8.10): four ways, each saying what it holds; one panel at a time
  let picked2 = null, freshed = 0;
  const imp = fn, go = fn, base = { title: 'Start a tint theme', setPick: (p) => { picked2 = p; }, fresh: { note: 'Plain greys', on: () => { freshed++; } },
    tiles: [{ key: 'a', name: 'Alpha', short: 's', cls: 'on', on: fn }, { key: 'b', name: 'Beta', on: fn }],
    library: { rows, empty: 'Nothing saved yet.' }, importFile: { accept: '.orbtheme', on: imp }, foot: [{ label: 'Continue with Alpha', primary: true, on: go }] };
  const four = render(S.StartFlow, base), ways = by(four, 'button', 'st-choice');
  ok(ways.map((b) => text(by(b, 'b')[0])).join('|') === 'New|From a template|From my library|Import a file', 'four ways to start, in the owner’s order', ways.map((b) => text(by(b, 'b')[0])).join('|'));
  ok(/2 looks to start from/.test(text(ways[1])) && /2 saved designs/.test(text(ways[2])) && /\.orbtheme/.test(text(ways[3])), 'each says what it holds', ways.map(text).join(' / '));
  ok(!by(four, 'div', 'st-gc').length && !by(four, 'div', 'st-lib-row').length && !by(four, 'div', 'st-sheet-foot').length, 'no previews, no library rows and no Continue under the four');
  ways[0].props.onClick(); ways[1].props.onClick();
  ok(freshed === 1 && picked2 === 'template', 'New starts at once; a template opens its panel');
  ways[2].props.onClick(); ok(picked2 === 'library', 'the library opens its panel');
  const file = by(four, 'input').filter((i) => i.props.type === 'file');
  ok(file.length === 1 && file[0].props.onChange === imp && file[0].props.accept === '.orbtheme', 'Import is the one file input');
  const tpl = render(S.StartFlow, Object.assign({}, base, { pick: 'template' }));
  ok(by(tpl, 'h2').map(text).join() === 'From a template' && by(tpl, 'div', 'st-gc').length === 2 && by(tpl, 'canvas').length === 2 && !by(tpl, 'div', 'st-lib-row').length,
     'the template panel: the looks as pictures, nothing else');
  ok(by(tpl, 'button').some((b) => b.props.onClick === go && text(b) === 'Continue with Alpha' && b.props.className === 'ui-primary'), 'and Continue');
  const backB = by(tpl, 'button', 'st-back')[0]; backB.props.onClick();
  ok(picked2 === '' && /All ways to start/.test(text(backB)), 'a way back to the four');
  const lib = render(S.StartFlow, Object.assign({}, base, { pick: 'library' }));
  ok(by(lib, 'h2').map(text).join() === 'From my library' && by(lib, 'div', 'st-lib-row').length === 2 && !by(lib, 'div', 'st-gc').length && !by(lib, 'div', 'st-sheet-foot').length,
     'the library panel: your designs, nothing else');
  const none = render(S.StartFlow, Object.assign({}, base, { pick: 'library', library: { rows: [], empty: 'Nothing saved yet.' } }));
  ok(by(none, 'div', 'st-lib-empty').length === 1 && /Nothing saved yet/.test(text(render(S.StartFlow, Object.assign({}, base, { library: { rows: [] } })))), 'an empty library says so, on its card and in its panel');
  ok(!('StartSheet' in S), 'one way to start: the old sheet is gone');
}
{
  // layerRows: bands, depth, selection, arrows, eye, tooltip; a made-up radar stack
  const items = [{ id: 'glass', band: 'top', label: 'Glass', movable: false }, { id: 'arm', band: 'live', label: 'Arm', movable: true },
    { id: 'jet', band: 'live', label: 'Jet', parent: 'arm', movable: true }, { id: 'tag', band: 'live', label: 'Tag', parent: 'jet', movable: false }, { id: 'plate', band: 'base', label: 'Scope', movable: false }];
  const moved = [], picked = [], eyes = [];
  const rows = S.layerRows(items, { sel: 'jet', heads: { top: 'On top', live: 'Moving', base: 'Plate' }, icon: (it) => it.id[0], note: (it) => (it.id === 'arm' ? 'turns' : ''), tag: () => '',
    warn: (it) => (it.id === 'tag' ? 'too small' : ''), hidden: (it) => it.id === 'glass', move: (id, d) => ({ ok: !(id === 'arm' && d < 0), reason: 'R2: the arm stays under the glass' }),
    onMove: (id, d) => moved.push(id + d), pick: (it) => picked.push(it.id), eyeTip: (it) => 'eye ' + it.id, toggleEye: (it) => eyes.push(it.id),
    dragging: 'tag', drag: { start: () => {}, over: () => {}, drop: () => {}, end: () => {} } });
  ok(rows.filter((x) => x.isHead).map((x) => x.label).join() === 'On top,Moving,Plate' && rows.length === 8, 'a head per band', rows.filter((x) => x.isHead).map((x) => x.label).join());
  const R = (id) => rows.find((x) => x.id === id);
  ok(R('arm').indent === 0 && R('jet').indent === 14 && R('tag').indent === 28 && R('tag').pad === 38, 'a row indents by its depth under its parent');
  ok(R('jet').cls === 'on child' && R('jet').bg === 'var(--sel)' && R('tag').cls === ' child dragging', 'the selection and the dragged row are marked');
  ok(R('glass').op === 0.45 && R('glass').eye === 'hidden' && R('glass').eyeIcon === '○' && R('arm').eye === 'shown', 'a hidden layer is dimmed and its eye closed');
  ok(R('arm').upOp === 0.35 && R('arm').upTip === 'R2: the arm stays under the glass' && R('arm').downTip === 'Down one' && R('glass').arrows === 'hidden', 'arrows say why they cannot move');
  ok(R('tag').warn === ' ⚠' && R('arm').title === 'Arm · turns · Drag onto another layer, or use the arrows' && R('glass').title === 'Glass · R2: the arm stays under the glass', 'warnings flag the row; the explanation is the tooltip', R('glass').title);
  const ev = { stopPropagation() { }, preventDefault() { } };
  R('arm').down(ev); R('jet').pick(); R('glass').eyeToggle(ev);
  ok(moved.join() === 'arm1' && picked.join() === 'jet' && eyes.join() === 'glass', 'the arrows, the pick and the eye call the app');
  const gap = S.layerGap({ ok: false, indent: 14, label: '⊘ R1', drop: () => picked.push('gap') });
  ok(gap.isGap && gap.cls === 'no' && (gap.drop(ev), picked.includes('gap')), 'a refused drop gap');
  const L = render(S.Layers, { title: 'Layers', cap: { text: '3 / 32', color: '#8b98a5', tip: 'live rows' }, rows: rows.concat([gap]), warnings: [{ text: 'R8: no' }], add: { label: '+ Add', on: () => {} }, children: { type: 'button', props: { className: 'mine' }, kids: ['Switch'] } });
  ok(by(L, 'div', 'st-lr').length === 5 && by(L, 'div', 'st-band').length === 3 && by(L, 'div', 'st-gap').length === 1 && by(L, 'div', 'st-warnrow').length === 1, 'the panel: rows, bands, the gap, the warnings');
  ok(by(L, 'button', 'st-add').length === 1 && by(by(L, 'div', 'st-foot')[0], 'button', 'mine').length === 1 && /3 \/ 32/.test(text(L)), 'the add button, the app’s footer and the cap');
  ok(by(by(L, 'div', 'st-lr')[1], 'button').length === 3, 'each row: up, down and the eye');
}

{
  // ---- the host's words (orb-os-net design §6.3): the same shell, the site's sentences.
  // theme@1's session.js is what answers which host this is, so load it here.
  global.location = global.location || { origin: 'http://site', search: '', pathname: '/studio/tint/' };
  global.addEventListener = global.addEventListener || function () {};
  global.removeEventListener = global.removeEventListener || function () {};
  global.localStorage = global.localStorage || { getItem: () => null, setItem: () => {}, removeItem: () => {} };
  require(path.join(__dirname, '..', 'theme@1', 'session.js'));
  const WEB = { kind: 'web', api: '/studio-api', send: false, publish: true, inbox: true };
  // the start flow's empty-library line, host-worded the way host@1's host.js now passes it
  const EMB = 'Nothing in the library yet. Save to library on the Render step keeps a design on the hub as a draft; Send to orb bakes it into a theme under the same name.';
  const EWB = 'Nothing in the library yet. Save to library on the Render step keeps a design in your library as a draft; Download .orbtheme bakes it into a theme under the same name.';
  const shell = (host) => {
    global.GorbHost = host;
    const on = fn;
    const rp = render(S.RenderPanel, { send: { note: '', tip: 't', on: on }, save: { note: 'keep it', tip: 'st', on: fn }, downloads: [] });
    const big = by(rp, 'button', 'st-big');
    const rows = S.libraryRows([{ name: 'Night', state: 'changed', at: 0 }, { name: 'Day', state: 'draft', at: 0, theme: { stale: 'old rows' } },
      { name: 'Old', state: 'theme', at: 0, theme: {} }], { version: '1.2.0', armed: null, arm: fn, open: fn, forget: fn, meta: () => '' });
    const sheet = render(S.StartFlow, { pick: 'library', library: { rows: [], empty: (OrbTheme.hostText ? OrbTheme.hostText(EMB, EWB) : EMB) } });
    const out = {
      send: text(big[1]),
      save: text(big[0]),
      sendHint: S.sendProps({ canCancel: true, cancelling: false }, 'x', on).hint,
      modalTitle: text(by(render(S.SendModal, S.sendProps({ canCancel: true, cancelling: false }, 'x', on)), 'div', 'st-mtitle')[0]),
      openHint: text(by(render(S.OpeningModal, { line: 'Opening…' }), 'div', 'st-hint')[0]),
      empty: text(by(sheet, 'div', 'st-lib-empty')[0]),
      tips: rows.map((r) => r.tagTip).join(' | '),
      delTip: rows[0].delTip,
    };
    delete global.GorbHost;
    return out;
  };
  const none = shell(undefined), hubbed = shell({ kind: 'hub' }), webbed = shell(WEB);
  const HUB = {
    send: 'Send to orb', save: 'Save to librarykeep it',
    sendHint: 'Nothing has reached the orb yet, so Cancel stops it cleanly.',
    modalTitle: 'Sending to the orb',
    openHint: 'A theme’s design comes with its art, and from an orb’s card that can take a while. The editor opens on the theme when it arrives.',
    empty: 'Nothing in the library yet. Save to library on the Render step keeps a design on the hub as a draft; Send to orb bakes it into a theme under the same name.',
    tips: 'A baked theme with changes saved beside it: Open shows the changes, Send to orb bakes them in'
      + ' | An orb on the current firmware would refuse this bake (old rows). Rebake all on the Themes tab rebakes it from its design.'
      + ' | Baked: on the hub shelf, ready to install',
    delTip: 'Take it out of the hub’s library, baked theme and all (asks twice). No orb is touched.',
  };
  ok(JSON.stringify(none) === JSON.stringify(hubbed), 'no GorbHost and kind "hub" draw the shell with the same words');
  ok(JSON.stringify(hubbed) === JSON.stringify(HUB), 'and they are today’s strings, byte for byte', JSON.stringify(hubbed));
  ok(!/hub|Send to orb|Themes tab/i.test(JSON.stringify(webbed)), 'under a web host no word of the shell names the hub, a send or the Themes tab',
    JSON.stringify(webbed).slice(0, 400));
  ok(webbed.send === 'Download .orbtheme' && webbed.modalTitle === 'Baking the theme'
    && webbed.sendHint === 'The .orbtheme downloads when the bake is done.'
    && /Download \.orbtheme bakes them in/.test(webbed.tips) && /in your library, ready to download/.test(webbed.tips),
    'the web shell says download, bake and your library', JSON.stringify(webbed).slice(0, 200));
  const keepInfo = OrbTheme.hostInfo, keepText = OrbTheme.hostText;
  delete OrbTheme.hostText; delete OrbTheme.hostInfo;      // an editor page with no theme@1
  const noTheme = shell(WEB);
  OrbTheme.hostInfo = keepInfo; OrbTheme.hostText = keepText;
  ok(JSON.stringify(noTheme) === JSON.stringify(HUB), 'with theme@1 not loaded the shell keeps the hub’s words rather than break', JSON.stringify(noTheme).slice(0, 200));
}

// ---- fu2-1: the SVG rules' byte half, which node can check without a parser. The rules
// themselves are checked against the shared vector file in a real browser, where the parse
// happens (_selftest/svg-vectors.js, which make check-editor also runs): node has no
// DOMParser, and a stand-in parser there would test the stand-in and not the studio.
{
  const size = (kb) => 'an SVG in it is ' + kb + " KB, and a design's SVGs can be at most 256 KB";
  const open = '<svg xmlns="http://www.w3.org/2000/svg">', close = '</svg>';
  const pad = (n) => { let t = open; while (t.length < n - close.length) t += ' '; return t + close; };
  ok(S.SVG_MAX_BYTES === 262144, 'checkSvg: the ceiling is 256 KB');
  const over = S.checkSvg(pad(262145));
  ok(over && over.ok === false && over.rule === 'svg_too_big' && over.message === size(257),
    'checkSvg: one byte over is refused as 257 KB, with its rule id', JSON.stringify(over));
  const big = S.checkSvg(pad(3 * 1024 * 1024));
  ok(big.rule === 'svg_too_big' && big.message === size(3072), 'checkSvg: a 3 MB SVG is refused by its weight', big.message);
  const heavy = open + '<rect onload="x"/>' + ' '.repeat(262144) + close;
  ok(heavy.length === 262208 && S.checkSvg(heavy).rule === 'svg_too_big',
    'checkSvg: weight is asked before handlers', JSON.stringify(S.checkSvg(heavy)) + ' at ' + heavy.length + ' B');
  const bytes = S.checkSvg(new TextEncoder().encode(pad(262145)));
  ok(bytes.rule === 'svg_too_big' && bytes.message === size(257),
    'checkSvg: the weight is the bytes, not the UTF-16 length', JSON.stringify(bytes));
  ok(S.checkSvg(new TextEncoder().encode(pad(262145)).buffer).rule === 'svg_too_big',
    'checkSvg: an ArrayBuffer is read the same way as a Uint8Array');
  const accent = new TextEncoder().encode(open + '<!-- ü -->' + ' '.repeat(262145 - open.length - close.length - 10) + close);
  ok(accent.length === 262146 && S.checkSvg(accent).message === size(257),
    'checkSvg: a non-ASCII character costs the bytes it costs, so the ceiling is on the bytes',
    accent.length + ' bytes, ' + (262146 - 64) + ' characters');
  let threw = '';
  try { S.checkSvg(open + '<rect width="2" height="2"/>' + close); } catch (e) { threw = String((e && e.message) || e); }
  ok(/parser/.test(threw), 'checkSvg: asked to parse where no parser is, it says so instead of saying yes', threw || 'no error at all');
}

// ---- the look through tokens (Clock Bench phase 1, §3.5, P1-9): the dark-mode switch and the literal-colour lint
{
  const fs = require('fs'), vm = require('vm');
  const THEME_JS = fs.readFileSync(path.join(__dirname, '..', 'ui@1', 'theme.js'), 'utf8');
  // the switch's words are the kit's: the lookup and the kit's words file load beside it, as on a page
  const WORDS_JS = ['ui@1/words.js', 'studio@1/words.en.js'].map((f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8')).join('\n');
  // one page: a window with an address, a root element, storage (or storage that throws) and a parent
  const page = (o) => {
    o = o || {};
    const attrs = {}, store = o.store || {}, posted = [], listeners = [];
    const storage = o.noStorage ? { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); } }
      : { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };
    const parent = { postMessage: (m, to) => posted.push([m, to]) };
    const win = { document: { documentElement: { setAttribute: (k, v) => { attrs[k] = v; }, removeAttribute: (k) => { delete attrs[k]; } } },
      localStorage: storage, location: { search: o.search || '' }, URLSearchParams,
      addEventListener: (t, f) => { if (t === 'message') listeners.push(f); } };
    // the computer's setting: o.dark undefined = a browser with no matchMedia (as before)
    const mql = [], mq = { matches: !!o.dark, addEventListener: (t, f) => { if (t === 'change') mql.push(f); } };
    if (o.dark !== undefined) win.matchMedia = () => mq;
    win.parent = o.framed ? parent : win;
    vm.runInNewContext(WORDS_JS + '\n' + THEME_JS, { window: win, globalThis: win, URLSearchParams, Intl });
    return { win, T: win.OrbUI.theme, attrs, store, posted, parent, send: (ev) => listeners.forEach((f) => f(ev)),
      sys: (d) => { mq.matches = d; mql.forEach((f) => f({ matches: d })); } };
  };
  // W5 (owner 2026-11-30): System until chosen
  const sd = page({ dark: true });
  ok(sd.T.get() === 'dark' && sd.attrs['data-theme'] === 'dark' && !('orb.ui.theme' in sd.store),
    'theme.js: with nothing chosen it opens as the computer is (dark here) and stores nothing');
  let sdSeen = [];
  sd.T.on((t) => sdSeen.push(t));
  sd.sys(false);
  ok(sd.T.get() === 'light' && !('data-theme' in sd.attrs) && sdSeen.join() === 'light' && !('orb.ui.theme' in sd.store),
    'theme.js: following the computer, a change of its setting moves the page and stores nothing');
  sd.T.toggle();
  sd.sys(false); sd.sys(true);
  ok(sd.T.get() === 'dark' && sd.store['orb.ui.theme'] === 'dark' && sdSeen.join() === 'light,dark',
    'theme.js: once the switch is used, the choice holds and the computer no longer moves it');
  const sk = page({ dark: true, store: { 'orb.ui.theme': 'light' } });
  sk.sys(true);
  ok(sk.T.get() === 'light', 'theme.js: a remembered choice wins over the computer');
  ok(page({ dark: false }).T.get() === 'light', 'theme.js: a light computer opens light');
  const a = page();
  ok(a.T.get() === 'light' && !('data-theme' in a.attrs) && a.T.label() === 'Dark mode', 'theme.js: with no matchMedia and nothing chosen it shows light, and the switch offers Dark mode');
  a.T.toggle();
  ok(a.T.get() === 'dark' && a.attrs['data-theme'] === 'dark' && a.store['orb.ui.theme'] === 'dark' && a.T.label() === 'Light mode' && !a.posted.length,
    'theme.js: the switch sets data-theme on the root and remembers it per browser; a top-level page posts nothing');
  ok(page({ store: { 'orb.ui.theme': 'dark' } }).attrs['data-theme'] === 'dark', 'theme.js: a remembered dark opens dark');
  const bare = page({ noStorage: true });
  ok(bare.T.get() === 'light' && bare.T.toggle() === 'dark' && bare.attrs['data-theme'] === 'dark',
    'theme.js: a browser without storage shows light and still switches for the visit');
  const q = page({ search: '?app=clock&ui=dark', store: { 'orb.ui.theme': 'light' } });
  ok(q.T.get() === 'dark' && q.attrs['data-theme'] === 'dark' && q.store['orb.ui.theme'] === 'dark', 'theme.js: the hub’s ?ui=dark wins over this origin’s own memory, and becomes it');
  ok(page({ search: '?ui=dark', noStorage: true }).T.get() === 'dark', 'theme.js: with no storage the hub’s choice still reaches the editor by its address');
  ok(page({ search: '?ui=purple' }).T.get() === 'light', 'theme.js: an address naming no theme is ignored');
  const f = page({ framed: true });
  let seen = [];
  f.T.on((t) => seen.push(t));
  f.T.toggle();
  ok(f.posted.length === 1 && f.posted[0][0].type === 'theme.ui' && f.posted[0][0].theme === 'dark' && seen.join() === 'dark',
    'theme.js: an editor’s switch tells the hub (its parent) in a theme.ui message', JSON.stringify(f.posted));
  f.send({ source: f.parent, data: { type: 'theme.ui', theme: 'light' } });
  ok(f.T.get() === 'light' && f.posted.length === 1 && seen.join() === 'dark,light', 'theme.js: the parent’s choice is taken, quietly (no echo back)');
  f.send({ source: {}, data: { type: 'theme.ui', theme: 'dark' } });
  f.send({ source: f.parent, data: { type: 'theme.ui', theme: '<b>' } });
  f.send({ source: f.parent, data: 'theme.ui dark' });
  ok(f.T.get() === 'light' && !('data-theme' in f.attrs), 'theme.js: a message from any other window, or naming no theme, changes nothing');
  ok(f.T.set('sepia') === 'light', 'theme.js: set takes only light or dark');

  // the top bar's switch: drawn only on a page that loaded theme.js, its words the theme's opposite
  global.OrbUI = { theme: { get: () => 'light', on: () => () => {}, toggle: fn } };
  let sw = by(render(S.TopBar, { crumb: 'Clock', primary: { label: 'Send to orb', on: fn } }), 'button', 'st-theme');
  ok(sw.length === 1 && text(sw[0]) === 'Dark mode' && sw[0].props['aria-pressed'] === 'false', 'the top bar carries the Dark mode switch');
  const tog = fn;
  global.OrbUI = { theme: { get: () => 'dark', on: () => () => {}, toggle: tog } };
  sw = by(render(S.TopBar, { crumb: 'Clock' }), 'button', 'st-theme');
  ok(text(sw[0]) === 'Light mode' && sw[0].props['aria-pressed'] === 'true', 'and reads Light mode in dark');
  delete global.OrbUI;

  // the literal-colour lint: the kit's and the clock's UI code names colours only through the
  // tokens. Allowed, each for its reason: the design palettes and design defaults (a design's own
  // colours), the glass's black (the orb is black whatever the page), and what is drawn on a
  // canvas (the stage's guides over the glass, the hand thumbnails), which no stylesheet reaches.
  const REPO = path.join(__dirname, '..', '..', '..', '..', '..');
  const RT = path.join(__dirname, '..');
  const CANVAS = /\b(fillStyle|strokeStyle|shadowColor|wheelFill)\s*=/;
  const LINT = [
    [path.join(RT, 'studio@1', 'studio.css'), [/\bbackground:#000[;}]/]],
    [path.join(RT, 'studio@1', 'studio.js'), [/^\s*S\.INKS = /, /^\s*(classic|vivid): /, /^\s*\['#00e5a0', (?:'Mint'|W\('studio\.mint'\))\]/, /isColor: true, value: hex \|\| '#ffffff'/]],
    [path.join(RT, 'host@1', 'host.js'), [CANVAS]],
    [path.join(REPO, 'apps', 'clock', 'editor', 'clock-host.js'), []],
    [path.join(REPO, 'apps', 'clock', 'editor', 'clock-logic.js'), [CANVAS, /color: \((ol|gw) && (ol|gw)\.color\) \|\| '#/, /color: E\.isHex\(v\) \? v : '#000000'/,
      /const c6 = /, /lumeOpts: mark\(/]],
  ];
  const COLOUR = /#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{1,5})?\b|\brgba?\(|\bhsla?\(/;
  const bad = [];
  for (const [file, allow] of LINT) {
    fs.readFileSync(file, 'utf8').split('\n').forEach((line, i) => {
      const code = line.replace(/^\s*(\/\/|\/?\*).*$/, '').replace(/\/\*.*?\*\//g, '');
      if (COLOUR.test(code) && !allow.some((r) => r.test(code))) bad.push(path.basename(file) + ':' + (i + 1) + ' ' + code.trim().slice(0, 90));
    });
  }
  ok(!bad.length, 'no literal colour in studio.css, studio.js, host.js, clock-host.js or clock-logic.js outside the allowlist', bad.slice(0, 8).join(' | '));
  // the lint itself: a literal slipped back into a style object is caught
  const probe = "    const on = (b) => ({ bg: b ? '#1f3a5f' : 'var(--raise)' });";
  ok(COLOUR.test(probe) && !LINT[4][1].some((r) => r.test(probe)), 'the colour lint catches a hex literal back in a style object');
}

// ---- K3 (v1.9.4): the top bar's Send panel, and the hub's Download beside its Send
{
  const sec = fn, pri = fn;
  const t = render(S.TopBar, { crumb: 'Clock', secondary: { label: 'Download', title: 'd', on: sec }, primary: { label: 'Send', on: pri, popup: true, open: false } });
  const bs = by(t, 'button');
  ok(text(bs[bs.length - 2]) === 'Download' && bs[bs.length - 2].props.onClick === sec && text(bs[bs.length - 1]) === 'Send' && bs[bs.length - 1].props.onClick === pri,
    'the secondary sits just before the primary, which stays last', bs.map(text).join('|'));
  ok(bs[bs.length - 1].props['aria-haspopup'] === 'dialog' && bs[bs.length - 1].props['aria-expanded'] === 'false', 'a primary that opens the panel says so');
  ok(!by(render(S.TopBar, { crumb: 'Clock', primary: { label: 'Send', on: pri } }), 'button', 'st-alt').length, 'no secondary, no button');

  // the save flow (editor-save §2.1, §2.4): the chip, Save with its menu after Send, the lock mark and banner
  {
    const sv = fn, menuOn = [];
    let open = false;
    const bar = (o) => render(S.TopBar, Object.assign({ crumb: 'Clock', name: { value: 'Scope', placeholder: 'Theme name', onChange: fn },
      primary: { label: 'Send', on: pri }, versions: { label: 'Versions', tip: 'v', on: fn },
      state: { kind: 'draft', strong: 'Draft, not saved yet', rest: 'kept safe 2 s ago', tip: 't' },
      save: { label: 'Save', on: sv, off: false, more: 'More ways to save', open, setOpen: (x) => { open = x; },
        menu: [{ label: 'Save as new design…', note: 'A new private design; this one isn’t touched', on: () => menuOn.push('new') }, { label: 'Discard unsaved changes', note: 'n', on: () => menuOn.push('d'), off: true }] } }, o || {}));
    let tb = bar();
    const names = by(tb, 'button').map(text);
    ok(names.slice(-4).join('|') === 'Send|Versions|Save|\u25be', 'Send, then Versions, then Save and its arrow, last', names.join('|'));
    ok(by(tb, 'button', 'st-main').length === 1 && !by(tb, 'button', 'st-main')[0].props.className.includes('ui-primary') && by(tb, 'button', 'st-save')[0].props.className.includes('ui-primary'), 'Save is the bar’s one primary; Send sits beside it');
    ok(text(by(tb, 'span', 'st-state')[0]) === 'Draft, not saved yet · kept safe 2 s ago' && by(tb, 'span', 'st-state-draft').length === 1, 'the chip: a draft and where it is kept', text(by(tb, 'span', 'st-state')[0]));
    ok(by(tb, 'span', 'st-state')[0].props.role === 'status', 'the chip is a status for a screen reader');
    ok(!by(tb, 'div', 'st-smenu').length && by(tb, 'button', 'st-caret')[0].props['aria-expanded'] === 'false' && by(tb, 'button', 'st-caret')[0].props['aria-label'] === 'More ways to save', 'the menu shut, its arrow labelled');
    by(tb, 'button', 'st-caret')[0].props.onClick();
    tb = bar();
    const mi = by(by(tb, 'div', 'st-smenu')[0], 'button');
    ok(open && mi.length === 2 && text(mi[0]) === 'Save as new design…A new private design; this one isn’t touched' && mi[1].props.disabled, 'the arrow opens the menu: Save as new design…, and Discard off when told', mi.map(text).join('|'));
    mi[0].props.onClick();
    ok(menuOn.join() === 'new' && open === false, 'a pick runs its act and shuts the menu');
    tb = bar({ state: { kind: 'saved', strong: 'Saved', rest: 'version 4' }, save: { label: 'Save', on: sv, off: true, menu: [] } });
    ok(text(by(tb, 'span', 'st-state')[0]) === 'Saved · version 4' && by(tb, 'span', 'st-state-saved').length === 1 && by(tb, 'button', 'st-save')[0].props.disabled && !by(tb, 'button', 'st-caret').length,
      'saved: the chip says the version, Save is off, no menu given no arrow');
    tb = bar({ lock: { label: 'Locked', tip: 'l' } });
    ok(text(by(tb, 'span', 'st-lockchip')[0]) === 'Locked', 'a locked design is marked beside its name');
    ok(!by(render(S.TopBar, { crumb: 'Clock', primary: { label: 'Send', on: pri } }), 'button', 'st-save').length && by(render(S.TopBar, { crumb: 'Clock', primary: { label: 'Send', on: pri } }), 'button', 'ui-primary').length === 1,
      'an editor that passes no save keeps Send as its primary');
    const acts2 = [];
    const lb = render(S.LockBanner, { title: 'Scope is shared and locked.', body: '14 people saved it and it is on 9 orbs.', copy: { label: 'Edit a copy', on: () => acts2.push('copy') },
      unlock: { label: 'Unlock and edit…', on: () => acts2.push('unlock') }, close: { label: 'Close', on: () => acts2.push('close') } });
    ok(text(lb).indexOf('Scope is shared and locked. 14 people saved it and it is on 9 orbs.') === 0 && by(lb, 'button').length === 3 && by(lb, 'button', 'st-lockx')[0].props['aria-label'] === 'Close', 'the banner: its words, Edit a copy, Unlock and edit…, and a labelled close');
    by(lb, 'button').forEach((b) => b.props.onClick());
    ok(acts2.join() === 'copy,unlock,close', 'each button runs its act');
  }
  ok(S.SendPanel({ open: false }) === null, 'a shut panel draws nothing');
  const acts = { toggle: [], end: [], send: 0, dl: 0, close: 0 };
  const P = (o) => render(S.SendPanel, Object.assign({ open: true, toggle: (id) => acts.toggle.push(id), end: (id) => acts.end.push(id),
    onSend: () => acts.send++, onDownload: () => acts.dl++, onClose: () => acts.close++ }, o));
  const one = P({ orbs: [{ id: 'o1', name: 'Bronze', inSession: false, picked: false, delivery: null, step: null }] });
  const btn = (n, l) => by(n, 'button').filter((b) => text(b) === l)[0];
  ok(!by(one, 'input').length && /Bronze/.test(text(one)) && /Not in Studio Mode/.test(text(one)), 'one orb: that orb alone, no checkbox, its Studio Mode said', text(one));
  ok(!btn(one, 'Send').props.disabled && !btn(one, 'Download').props.disabled, 'Send and Download both on, with nothing to tick');
  btn(one, 'Send').props.onClick(); btn(one, 'Download').props.onClick();
  ok(acts.send === 1 && acts.dl === 1, 'Send sends, Download downloads');
  ok(by(one, 'div', 'st-sp-scrim').length === 1 && (by(one, 'div', 'st-sp-scrim')[0].props.onClick(), acts.close === 1), 'a click beside the panel closes it');
  const two = P({ orbs: [{ id: 'o1', name: 'Bronze', inSession: false, picked: true }, { id: 'o2', name: '', inSession: true, picked: false,
    delivery: { state: 'installed', words: 'Installed on Kitchen' }, step: { x: 2, n: 5 } }] });
  const boxes = by(two, 'input');
  ok(boxes.length === 2 && boxes[0].props.checked === true && boxes[1].props.checked === false, 'two orbs: a checkbox each, as ticked');
  boxes[1].props.onChange();
  ok(acts.toggle.join() === 'o2', 'a tick names its orb');
  ok(/Unnamed orb/.test(text(two)) && /Updating: step 2 of 5/.test(text(two)) && /Installed on Kitchen/.test(text(two)), 'an unnamed orb, an update and the newest send are said', text(two));
  ok(btn(two, 'End session') && (btn(two, 'End session').props.onClick(), acts.end.join() === 'o2'), 'End session only on the orb in Studio Mode, and it names it');
  ok(by(two, 'button').filter((b) => text(b) === 'End session').length === 1, 'and only there');
  const none = P({ orbs: [{ id: 'o1', name: 'A', picked: false }, { id: 'o2', name: 'B', picked: false }] });
  ok(btn(none, 'Send').props.disabled === true && /Tick at least one orb/.test(text(none)), 'nothing ticked: Send is off and says why');
  ok(btn(P({ orbs: [{ id: 'o1', name: 'A', picked: true }], busy: true }), 'Send').props.disabled === true, 'busy: Send is off');
  const err = P({ orbs: [], error: 'The site did not answer.' });
  ok(/The site did not answer/.test(text(err)) && btn(err, 'Send').props.disabled === true && !btn(err, 'Download').props.disabled, 'an error is said; Download is still there');
  ok(/Reading your orbs/.test(text(P({ orbs: [], loading: true }))) && /no orb on your account/.test(text(P({ orbs: [] }))), 'reading, and an account with no orb now');
}

// ---- E7 (v1.9.4): the reason never takes the frame rate's place
{
  const over = S.verdictWords(T.fit({ rows: 30, cap: 24, want: 15, pace: 12 }));
  ok(over.short === 'Over · 30 / 24 layers · 12 fps', 'over the layer cap the readout keeps the rate', over.short);
  ok(S.verdictWords(T.fit({ rows: 30, cap: 24 })).short === 'Over · 30 / 24 layers', 'and says none when none is known');
  ok(S.verdictWords(T.fit({ rows: 3, cap: 24, want: 15, pace: 15 })).short === 'Fits · 15 fps', 'fitting is unchanged');
  // the panel's reason row is added above the rows it is given, never in place of one
  S.fitReason('the moving parts need 9,100 KB');
  const fb = render(S.FitButton, { fit: { dot: 'var(--danger)', text: 'Fits · 4 fps · not baked', panel: [{ label: 'Frame rate', text: 'about 4 of 4 frames a second' }] } });
  STATE.next = true;
  const opened = render(S.FitButton, { fit: { dot: 'var(--danger)', text: 'Fits · 4 fps · not baked', panel: [{ label: 'Frame rate', text: 'about 4 of 4 frames a second' }] } });
  STATE.next = undefined;
  S.fitReason(null);
  ok(/4 fps/.test(text(fb)), 'the readout keeps the fps beside the red dot', text(fb));
  ok(/Why it is red/.test(text(opened)) && /the moving parts need/.test(text(opened)) && /about 4 of 4 frames a second/.test(text(opened)), 'the open panel shows the reason and the rate together', text(opened));
}

// ---- the preview every editor shares (v1916-editors K1, K5): one component in the clock's order
{
  const play = fn, wipe = fn;
  const two = render(S.PreviewControls, { play: { icon: '▶', label: 'Play', on: play }, pages: { label: 'Page', opts: [{ label: 'List', cls: 'on' }, { label: 'Story' }] },
    time: [{ label: 'Live', cls: 'on' }], render: T.RENDERS.map(([id, label]) => ({ label })), wipe: { value: 100, on: wipe } });
  const flat = all(two, (x) => x.type === 'button' || x.type === 'input' || (x.type === 'span' && /st-lab/.test(x.props.className || '')))
    .map((x) => x.props.className === 'st-play' ? 'play' : x.type === 'input' ? 'wipe' : text(x));
  ok(flat.join() === 'play,Page,List,Story,Live,Render,Design,Panel,Split,wipe', 'play, the page, the time, Render, the split: the clock\u2019s order', flat.join());
  const pg = by(two, 'div', 'st-pages')[0];
  ok(pg && pg.props.role === 'group' && pg.props['aria-label'] === 'Page' && by(pg, 'button')[0].props['aria-pressed'] === 'true', 'the page switcher is a named group that says which page is on');
  ok(by(two, 'input')[0].props.onChange === wipe && /Panel on the left/.test(by(two, 'input')[0].props.title), 'the wipe keeps the kit\u2019s words unless the app names its own');
  const one = render(S.PreviewControls, { pages: { opts: [{ label: 'Dial' }] }, render: [{ label: 'Design' }], renderLabel: 'Rendered' });
  ok(!by(one, 'div', 'st-pages').length && /Rendered/.test(text(one)), 'one page: no switcher; an app may caption Render in its own words');
  const head = render(S.PaneHead, { kicker: 'Part', title: 'A long part name that wraps' });
  ok(head.props.className === 'st-phead' && text(head) === 'PartA long part name that wraps', 'the pane head: its caption and the part');
  ok(render(S.PaneHead, { kicker: 'Part' }) === null, 'and nothing with no part');
}

console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
process.exit(fails ? 1 : 0);
