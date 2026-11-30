/* ui@1/theme.js — the dark-mode switch every page that wears ui@1/tokens.css shares (Clock Bench
 * phase 1, §3.5): Orb Manager's own page and every app's editor. Plain script, no React, loaded
 * in <head> before the first paint so a dark page never flashes light.
 *
 * System unless chosen (owner 2026-11-30: the computer's light or dark, followed live). The choice is data-theme="dark" on the page root, and it is remembered per
 * browser under orb.ui.theme, guarded like the palette key: a browser with no storage (or one
 * that throws) follows the computer and still switches for the visit. The hub and its editors live on
 * different origins (editororigin.go), so one origin's storage never reaches the other; the hub
 * hands its choice to the editor it opens in the editor's address (?ui=dark) and, to an editor
 * already framed, in a {type: 'theme.ui', theme} message; the editor's own switch tells its parent
 * the same way, so the two read as one switch. A message is only ever 'light' or 'dark': nothing
 * else in it is read.
 *
 *   OrbUI.theme.get()            'light' | 'dark'
 *   OrbUI.theme.set(t, quiet)    apply, remember, and (unless quiet) tell the parent frame
 *   OrbUI.theme.toggle()
 *   OrbUI.theme.label()          the switch's words (studio.dark-mode in light, studio.light-mode in dark)
 *   OrbUI.theme.on(fn)           fn(theme) after every change; returns the unsubscribe
 */
(function (root) {
  'use strict';
  var KEY = 'orb.ui.theme';
  var doc = root.document;
  var ok = function (t) { return t === 'dark' || t === 'light'; };
  var subs = [];
  var stored = function () { try { var v = root.localStorage.getItem(KEY); return ok(v) ? v : null; } catch (e) { return null; } };
  var asked = function () {
    try { var v = new URLSearchParams(root.location.search).get('ui'); return ok(v) ? v : null; } catch (e) { return null; }
  };
  // System until chosen (owner 2026-11-30, wifi-move-design W5): with no choice stored or asked
  // for, the page follows the computer's light or dark setting, live; the switch stores a choice.
  var mq = null;
  try { mq = root.matchMedia ? root.matchMedia('(prefers-color-scheme: dark)') : null; } catch (e) { mq = null; }
  var system = function () { return mq && mq.matches ? 'dark' : 'light'; };
  var following = !asked() && !stored();
  var cur = asked() || stored() || system();

  function apply(t) {
    var el = doc && doc.documentElement;
    if (!el) return;
    if (t === 'dark') el.setAttribute('data-theme', 'dark'); else el.removeAttribute('data-theme');
  }
  function framed() { try { return root.parent && root.parent !== root; } catch (e) { return false; } }

  var T = {
    KEY: KEY,
    get: function () { return cur; },
    // the kit's words (ui@1/words.js and studio@1/words.en.js, loaded by the time a switch is drawn)
    label: function () {
      var k = cur === 'dark' ? 'studio.light-mode' : 'studio.dark-mode', S = root.OrbStudio;
      return S && S.words ? S.words('kit')(k) : '\u2039' + k + '\u203a';
    },
    set: function (t, quiet) {
      if (!ok(t)) return cur;
      following = false;
      var changed = t !== cur;
      cur = t;
      apply(t);
      try { root.localStorage.setItem(KEY, t); } catch (e) { /* this visit only */ }
      // '*': the parent is the hub on another origin; it checks the source and origin itself
      if (!quiet && framed()) { try { root.parent.postMessage({ type: 'theme.ui', theme: t }, '*'); } catch (e) { /* not framed */ } }
      if (changed) subs.slice().forEach(function (fn) { try { fn(t); } catch (e) { /* a listener's own fault */ } });
      return cur;
    },
    toggle: function () { return T.set(cur === 'dark' ? 'light' : 'dark'); },
    on: function (fn) { subs.push(fn); return function () { subs = subs.filter(function (f) { return f !== fn; }); }; },
  };

  apply(cur);
  // following the computer: a change of its setting moves the page, and nothing is stored
  if (following && mq) {
    var onSys = function () {
      if (!following) return;
      var t = system(), changed = t !== cur;
      cur = t;
      apply(t);
      if (changed) subs.slice().forEach(function (fn) { try { fn(t); } catch (e) { /* a listener's own fault */ } });
    };
    if (mq.addEventListener) mq.addEventListener('change', onSys); else if (mq.addListener) mq.addListener(onSys);
  }
  // a choice the address carried is this browser's choice from now on for this origin
  if (asked()) { try { root.localStorage.setItem(KEY, cur); } catch (e) { /* this visit only */ } }
  // the parent's choice reaches an editor already open; only the parent window is listened to
  if (root.addEventListener) root.addEventListener('message', function (ev) {
    var m = ev && ev.data;
    if (!m || typeof m !== 'object' || m.type !== 'theme.ui' || !ok(m.theme)) return;
    if (!framed() || ev.source !== root.parent) return;
    T.set(m.theme, true);
  });
  root.OrbUI = root.OrbUI || {};
  root.OrbUI.theme = T;
})(typeof window !== 'undefined' ? window : globalThis);
