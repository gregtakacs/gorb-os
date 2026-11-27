#!/usr/bin/env node
'use strict';
// Y5 (clock-yes-items-design §5, Y4a and Y4b): the clock's colour rows for Your colours. Every
// colour row the inspector offers has an address; clock-host.js reads and writes each one over
// the host's snapshot, so a slot's change reaches a hand whose pane is closed; a deleted part's
// link is dropped and comes back with Undo; every address but the pictures' see-through and key
// colours has one of the six roles; and recolouring Sectional with the five seeded colours changes
// exactly the fields its list ticks, the list matching a field-by-field diff of the two designs.
require('./headless-stub.js');
const fs = require('fs');
const path = require('path');
const E = global.WatchEngine;
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };

global.React = window.React = {
  createElement: (type, props, ...kids) => ({ type, props: props || {}, kids }),
  createRef: () => ({ current: null }), useState: (v) => [v, () => {}], useEffect: (f) => { f(); },
  useRef: (v) => ({ current: v }), useMemo: (f) => f(), useCallback: (f) => f, useLayoutEffect() {}, Fragment: 'frag',
};
const RP = require('./runtime-paths.js');
require(RP.WORDS);
require(RP.KIT_WORDS);
require(RP.STUDIO);
require(path.join(RP.RUNTIME, 'host@1', 'host.js'));
const HOST = window.OrbHost;
let app = null;
HOST.register = (a) => { app = a; };
window.__keys = []; window.addEventListener = (t, f) => { if (t === 'keydown') window.__keys.push(f); };
require('../clock-logic.js');
require('../clock-host.js');

const ROLES = ['dial', 'print', 'hands', 'accent', 'lume', 'case'];
const HEX = /^#[0-9a-f]{6}$/i;

(async () => {
  // ---- every colour row has an address: each Co( call in the inspector names one
  {
    const src = fs.readFileSync(path.join(__dirname, '..', 'clock-logic.js'), 'utf8');
    const calls = [];
    for (let i = src.indexOf('Co('); i >= 0; i = src.indexOf('Co(', i + 3)) {
      if (/[A-Za-z_$]/.test(src[i - 1]) && src[i - 1] !== '.') continue;   // another name ending in Co
      let depth = 0, j = i + 2;
      for (; j < src.length; j++) { if (src[j] === '(') depth++; else if (src[j] === ')') { depth--; if (!depth) break; } }
      calls.push(src.slice(i, j + 1));
    }
    const bare = calls.filter((c) => !/addr: /.test(c));
    ok(calls.length >= 27 && !bare.length, 'every colour row the clock offers names its address (' + calls.length + ' rows)', bare.map((c) => c.slice(0, 60)).join(' | '));
    ok(/fieldKit\(\{[^}]*palette: this\.palette/.test(src), 'and the class hands its rows the host’s palette');
  }

  // a controller, as the first pane makes it
  const c = { d: null, step: 'movement', goStep() {}, size: 466, push() {}, say() {}, ui: {}, setUi() {}, palette: null };
  const el = app.panes.left(c); el.type(el.props);
  const ctl = window.ClockHost.ctl();
  await ctl.__mount;

  // ---- the addresses: one design holding every kind of part that has a colour row
  const d0 = window.ClockHost.templateSnap('sectional');
  const hands = d0.design.comps.filter((q) => q.type === 'hand');
  const hour = hands.find((h) => h.shows === 'hour'), sec = hands.find((h) => h.shows === 'second');
  {
    const d = JSON.parse(JSON.stringify(d0));
    hour.outline = { width: 2, color: '#101010' };
    Object.assign(d.design.comps.find((q) => q.id === hour.id), { lume: '#cfe8b0', shadow: { dist: 1, blur: 1, op: 1, color: '#203040' }, outline: { width: 2, color: '#101010' }, scale: { style: 'plots', color: '#e0e0e0', rim: '#c0c0c0', color12: '#ff0000', colorQ: '#00ff00', glow: { color: '#fff6c8', blur: 3, opacity: 0.8 } } });
    d.design.comps.push({ id: 'x1', type: 'index', host: 'dial' }, { id: 'x2', type: 'subdial', host: 'dial', angle: 90, dist: 80, size: 40, color: '#334455' },
      { id: 'x3', type: 'wheel', host: 'dial', wbg: '#111111', wink: '#eeeeee', accent: '#ff8800' }, { id: 'x4', type: 'moon', host: 'dial', style: 'graphic', moonColor: '#dddddd', moonColor2: '#aaaaaa', moonBg: '#000022' },
      { id: 'x5', type: 'window', host: 'dial', discColor: '#ffffff', textColor: '#000000' }, { id: 'x6', type: 'flare', host: 'dial', icon: 'datetext', color: '#ffffff', bg: '#203050', glow: { color: '#fff6c8', blur: 3 } });
    Object.assign(d.design, { sfFinishBlend: 'multiply', sfFinishColor: '#806040', bezelInk: '#101010', wdAdj: { darken: 0.2, tint: { color: '#102030' }, grad: { from: '#000000', to: '#ffffff' } } });   // Y2's glow, Y3's adjustments
    const roles = app.colourRoles(d);
    const fields = new Set(roles.map((r) => r.addr.replace(/^comp:[^/]+\//, '').replace(/^dial\/(wd|sf|mk|bg)/, 'dial/')));
    const want = ['color', 'outline', 'scale/color', 'scale/rim', 'scale/color12', 'scale/colorQ', 'wbg', 'wink', 'accent', 'moonColor', 'moonColor2', 'moonBg', 'discColor', 'textColor', 'bg', 'glow',
      'dial/color', 'dial/overlay', 'dial/bezelInk', 'dial/FinishColor', 'lume', 'shadow', 'scale/glow', 'dial/AdjTint', 'dial/AdjFrom', 'dial/AdjTo'];
    ok(want.every((w) => fields.has(w)), 'every colour address the rows name has a role but the pictures’ see-through and key colours', want.filter((w) => !fields.has(w)).join(','));
    ok(roles.every((r) => ROLES.includes(r.role) && r.label && !/Key$/.test(r.addr)), 'each of the six roles, with a label, and never a see-through or key colour', roles.filter((r) => !ROLES.includes(r.role)).map((r) => r.addr).join(','));
    const unresolved = roles.filter((r) => app.colourAt(d, r.addr) === undefined);
    ok(!unresolved.length, 'every address resolves on a design that has its part', unresolved.map((r) => r.addr).join(','));
    // each one written and read back through the clock's own setter, every other field untouched
    const wrong = [];
    roles.forEach((r) => {
      const n = app.setColour(d, r.addr, '#abcdef');
      if (String(app.colourAt(n, r.addr)).toLowerCase() !== '#abcdef') wrong.push(r.addr + ' not written');
      roles.forEach((q) => { if (q.addr !== r.addr && app.colourAt(n, q.addr) !== app.colourAt(d, q.addr) && !(r.addr === 'dial/overlay' || q.addr === 'dial/overlay')) wrong.push(r.addr + ' moved ' + q.addr); });
    });
    ok(!wrong.length, 'setColour writes its one field and no other', wrong.slice(0, 5).join(', '));
    ok(app.colourAt(d, 'comp:nobody/color') === undefined && app.colourAt(d, 'dial/../x') === undefined && app.setColour(d, 'comp:nobody/color', '#123456') === d && app.setColour(d, 'dial/color', 'red') === d,
      'an address that resolves to nothing reads undefined and writes nothing; a colour that is not a hex is not written');
  }

  // ---- a slot's change reaches a hand whose pane was never opened
  {
    const addr = 'comp:' + hour.id + '/color';
    const pal = { on: true, slots: [{ name: 'Hands', hex: '#112233', role: 'hands' }], links: {} };
    const d1 = app.setColour(d0, addr, '#112233'); pal.links[addr] = 0;
    const r = HOST.palSetSlot(app, d1, pal, 0, { hex: '#445566' });
    ok(app.colourAt(r.d, addr) === '#445566' && r.pal.slots[0].hex === '#445566', 'a slot change writes the hand that follows it', app.colourAt(r.d, addr));
    app.adopt(r.d);
    ok(ctl.state.sel == null && ctl.handComp(hour.id).color === '#445566', 'and the class holds it, its pane never opened', ctl.handComp(hour.id).color);
    ok(HOST.palReconcile(r.pal, app, r.d) === r.pal, 'the link stands: the field holds its slot’s colour');
    // the hand deleted: the link goes; Undo (the earlier snapshot, palette with it) brings both back
    const gone = JSON.parse(JSON.stringify(r.d)); gone.design.comps = gone.design.comps.filter((q) => q.id !== hour.id);
    const after = HOST.palReconcile(r.pal, app, gone);
    ok(!(addr in after.links), 'a deleted part’s link is dropped');
    ok(HOST.palReconcile(r.pal, app, r.d).links[addr] === 0 && app.colourAt(r.d, addr) === '#445566', 'and Undo’s snapshot holds the part and its link together');
    // a Reset of the part (its colour put back): unlinked by the same rule
    const reset = app.setColour(r.d, addr, '#000000');
    ok(!(addr in HOST.palReconcile(r.pal, app, reset).links), 'a part put back to another colour is unlinked');
  }

  // ---- the seed, and Recolour on Sectional with the five seeded colours
  {
    const pal = HOST.palSwitch(app, d0, HOST.palBlank(), true);
    ok(pal.on && pal.slots.length === 5 && pal.slots.every((x) => HEX.test(x.hex) && ROLES.includes(x.role)) && !Object.keys(pal.links).length,
      'switched on: five colours seeded from the design, each with the role it came from, nothing linked', JSON.stringify(pal.slots));
    ok(pal.slots[3].hex === E.overlayOf(d0.design), 'the accent is the design’s overlay colour', pal.slots[3].hex);
    // give the slots colours of their own, then plan and apply
    const mine = Object.assign({}, pal, { slots: pal.slots.map((x, i) => Object.assign({}, x, { hex: ['#f0e8d8', '#202830', '#c0a040', '#e04020', '#a0f0c0'][i] })) });
    const plan = HOST.recolourPlan(app, d0, mine);
    ok(plan.length >= 3 && plan.every((g) => ROLES.includes(g.role)), 'the list is grouped by the roles the slots name', plan.map((g) => g.role + ':' + g.rows.length).join(' '));
    const res = HOST.recolourApply(app, d0, mine, plan);
    const all = app.colourRoles(d0), changed = all.filter((r) => app.colourAt(d0, r.addr) !== app.colourAt(res.d, r.addr)).map((r) => r.addr).sort();
    const ticked = [].concat(...plan.map((g) => g.rows.filter((r) => r.tick).map((r) => r.addr))).sort();
    ok(JSON.stringify(changed) === JSON.stringify(ticked), 'recolouring changes exactly the ticked fields', 'changed ' + changed.length + ', ticked ' + ticked.length);
    const rowsOk = [].concat(...plan.map((g) => g.rows)).every((r) => app.colourAt(d0, r.addr) === r.from && (r.tick ? app.colourAt(res.d, r.addr) === r.to : app.colourAt(res.d, r.addr) === r.from));
    ok(rowsOk, 'and the list’s now and new colours are the two designs’, field by field');
    ok(ticked.every((a) => a in res.pal.links), 'each changed field follows its slot after');
    const keys = Object.keys(d0.design).filter((k) => /Key$/.test(k));
    ok(keys.every((k) => d0.design[k] === res.d.design[k]), 'no see-through or key colour is touched', keys.join(','));
    // a field set apart from its role starts unticked
    const odd = app.setColour(d0, 'comp:' + sec.id + '/color', '#00ffff');
    const hp = HOST.recolourPlan(app, app.setColour(odd, 'comp:' + hour.id + '/color', '#00ffff'), Object.assign({}, mine, { slots: mine.slots.map((x) => (x.role === 'accent' ? Object.assign({}, x, { role: '' }) : x)) }));
    const hg = hp.find((g) => g.role === 'hands');
    ok(hg && hg.rows.some((r) => r.why === 'own' && !r.tick) && hg.rows.some((r) => r.tick), 'a hand set apart from the others is listed as set on its own, unticked', hg && hg.rows.map((r) => r.label + ':' + r.why + ':' + r.tick).join(' | '));
  }

  console.log(fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'all green (' + checked + ' checks)');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw: ' + (e && e.stack || e)); process.exit(1); });
