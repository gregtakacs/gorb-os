// A preload (node --require) that records every piece of text an editor's code hands to the page
// while a suite runs (clock-bench-phase1-design P1-2, P1-3: the words move into files and the
// text drawn must not change). It records, without changing anything a suite sees:
//   - what React.createElement is given: string children and the title, placeholder,
//     aria-label, alt and label props;
//   - what the studio kit's field builders answer (fieldKit's Rg, Sl, …: label, tip, note,
//     options, the link's words), walked a few levels deep;
//   - the strings of every setState patch (status lines, notes);
//   - what a clock component's renderVals answers (the rows and readouts the template reads).
// At exit it appends the sorted set to $TEXT_CAPTURE_OUT, one JSON array per process.
'use strict';
const fs = require('fs');
const OUT = process.env.TEXT_CAPTURE_OUT;
const seen = new Set();
const keep = (s) => {
  if (typeof s !== 'string') return;
  s = s.trim();
  if (s.length < 2 || s.length > 600 || !/\p{L}/u.test(s)) return;
  if (/^data:|^blob:|^#[0-9a-f]{3,8}$|^(rgba?|hsla?|var)\(/i.test(s)) return;
  seen.add(s);
};
const SKIP = new Set(['design', 'designs', 'doc', 'snapshot', 'src', 'dataUrl', 'url', 'href', 'style', 'className', 'cls', 'key', 'ref']);
const walk = (v, depth, stack) => {
  if (v == null) return;
  if (typeof v === 'string') { keep(v); return; }
  if (typeof v !== 'object' || depth <= 0 || stack.has(v)) return;
  if (ArrayBuffer.isView(v) || v instanceof ArrayBuffer) return;
  stack.add(v);
  try {
    if (Array.isArray(v)) { for (let i = 0; i < Math.min(v.length, 400); i++) walk(v[i], depth - 1, stack); }
    else {
      const ks = Object.keys(v);
      for (let i = 0; i < Math.min(ks.length, 400); i++) {
        if (SKIP.has(ks[i])) continue;
        let x;
        try { x = v[ks[i]]; } catch (e) { continue; }
        if (typeof x !== 'function') walk(x, depth - 1, stack);
      }
    }
  } finally { stack.delete(v); }
};
const PROPS = ['title', 'placeholder', 'aria-label', 'alt', 'label'];
const wrapReact = (R) => {
  if (!R || typeof R !== 'object' || R.__captured) return R;
  let ce = R.createElement;
  const wrap = (f) => (typeof f !== 'function' || f.__captured ? f : Object.assign(function (type, props) {
    for (let i = 2; i < arguments.length; i++) {
      const k = arguments[i];
      if (typeof k === 'string' || typeof k === 'number') keep(String(k));
      else if (Array.isArray(k)) k.flat(Infinity).forEach((x) => { if (typeof x === 'string') keep(x); });
    }
    if (props && typeof props === 'object') PROPS.forEach((p) => { if (typeof props[p] === 'string') keep(props[p]); });
    return f.apply(this, arguments);
  }, { __captured: true }));
  try {
    Object.defineProperty(R, 'createElement', { configurable: true, enumerable: true, get: () => ce, set: (f) => { ce = wrap(f); } });
    ce = wrap(ce);
    Object.defineProperty(R, '__captured', { value: true });
  } catch (e) { /* a frozen stand-in: leave it */ }
  return R;
};
let react = globalThis.React;
Object.defineProperty(globalThis, 'React', { configurable: true, enumerable: true, get: () => react, set: (v) => { react = wrapReact(v); } });
if (react) react = wrapReact(react);

// the studio kit: wrap fieldKit's builders once OrbStudio.fieldKit exists
const wrapKit = (S) => {
  if (!S || typeof S !== 'object' || S.__captured) return S;
  let fk = S.fieldKit;
  const wrapFk = (f) => (typeof f !== 'function' || f.__captured ? f : Object.assign(function () {
    const K = f.apply(this, arguments);
    if (K && typeof K === 'object') for (const n of Object.keys(K)) {
      if (typeof K[n] !== 'function' || n === 'on' || n === 'mark') continue;
      const b = K[n];
      K[n] = function () { const r = b.apply(this, arguments); walk(r, 4, new Set()); return r; };
    }
    return K;
  }, { __captured: true }));
  try {
    Object.defineProperty(S, 'fieldKit', { configurable: true, enumerable: true, get: () => fk, set: (f) => { fk = wrapFk(f); } });
    fk = wrapFk(fk);
    Object.defineProperty(S, '__captured', { value: true });
  } catch (e) { /* leave it */ }
  return S;
};
let studio = globalThis.OrbStudio;
Object.defineProperty(globalThis, 'OrbStudio', { configurable: true, enumerable: true, get: () => studio, set: (v) => { studio = wrapKit(v); } });
if (studio) studio = wrapKit(studio);

// the clock's component factory: its renderVals and its setState
let factory = globalThis.ClockLogic;
const wrapFactory = (F) => (typeof F !== 'function' || F.__captured ? F : Object.assign(function (Base) {
  const C = F.apply(this, arguments);
  if (C && C.prototype && typeof C.prototype.renderVals === 'function' && !C.prototype.renderVals.__captured) {
    const rv = C.prototype.renderVals;
    C.prototype.renderVals = Object.assign(function () { const r = rv.apply(this, arguments); walk(r, 5, new Set()); return r; }, { __captured: true });
  }
  if (C && C.prototype) {
    const ss = C.prototype.setState;
    if (typeof ss === 'function' && !ss.__captured) {
      C.prototype.setState = Object.assign(function (p) {
        if (p && typeof p === 'object') walk(p, 2, new Set());
        return ss.apply(this, arguments);
      }, { __captured: true });
    }
  }
  return C;
}, { __captured: true }));
Object.defineProperty(globalThis, 'ClockLogic', { configurable: true, enumerable: true, get: () => factory, set: (v) => { factory = wrapFactory(v); } });

process.on('exit', () => {
  if (!OUT) return;
  try { fs.appendFileSync(OUT, JSON.stringify([...seen].sort()) + '\n'); } catch (e) { /* nothing to report to */ }
});
