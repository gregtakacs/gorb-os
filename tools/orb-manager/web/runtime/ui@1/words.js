/* ui@1/words.js — the words lookup every editor and Orb Manager's own page share
 * (clock-bench-phase1-design §4.2, P1-1). No React, no other runtime file: it loads before
 * theme@1 and studio@1 (host@1/page.html), so their tables and their first sentences can be
 * words too. It defines OrbStudio.words (the editors' name for it), OrbStudio.refusal,
 * OrbStudio.labelOf and OrbStudio.tagShown. The words themselves are data files, one per app
 * and language: studio@1/words.en.js is the kit's. */
(function (root) {
  'use strict';
  var S = root.OrbStudio = root.OrbStudio || {};
  // the host's sentence (orb-os-net design §6.3): the hub's, or the site's under a web host
  var hostText = function (hub, web) {
    var T = root.OrbTheme;
    return T && typeof T.hostText === 'function' ? T.hostText(hub, web) : hub;
  };

  /* ---- words (clock-bench-phase1-design §4.2): every sentence an editor shows is a keyed entry
   * of a data file, `(window.OrbData = …)["words:<app>@<locale>"] = {…}`, one file per language,
   * English the default. OrbStudio.words(app, locale) answers W:
   *   W(key, vars)        the text, its {placeholders} filled from vars (one missing is nothing)
   *   W.hint(key, vars)   the entry's hint ('' without one)
   *   W.label(key, o)     {key, text, hint, tag}: what fieldKit's builders take (o.tag: the
   *                       engine's own name, drawn grey beside the label when it differs)
   *   W.has(key)          whether any file of the lookup's chain holds the key
   *   W.error(e)          a refusal {code, vars} in words; one without a code as its message
   *                       inside the kit's "Something went wrong: {why}"
   *   W.why(e)            a refusal's own sentence: its words by code, else its message
   *   W.family(p, table)  declares the keys `p.<k>` for every key of an engine table
   * A key no file holds answers ‹key›, never throws and never falls back to a hidden copy, and
   * is counted (OrbStudio.words.missing()). A key the locale's file lacks falls back to `en`,
   * counted (OrbStudio.words.fallbacks()). An app's file may override a kit key for that app
   * (OrbStudio.words.app names the app the kit is drawing for). Plurals are entries with
   * {one, other, …}, picked by Intl.PluralRules on vars.n. */
  var WORDS_LOCALE = 'en';
  var wordsMissing = {}, wordsFallback = {}, wordsFamilies = {};
  // the sentences the lookup has answered, by their text, so code that is handed a status line
  // can ask which entry said it (OrbStudio.words.keyOf) instead of reading its words
  var wordsSaid = new Map(), WORDS_SAID_MAX = 2000;
  var wordsRemember = function (text, key) {
    if (wordsSaid.has(text)) wordsSaid.delete(text);
    wordsSaid.set(text, key);
    if (wordsSaid.size > WORDS_SAID_MAX) wordsSaid.delete(wordsSaid.keys().next().value);
  };
  var wordsFile = function (app, locale) {
    var D = root.OrbData;
    var f = D && D['words:' + app + '@' + locale];
    return f && typeof f === 'object' ? f : null;
  };
  var wordsPlural = function (locale, n) {
    try { return new Intl.PluralRules(locale).select(+n); } catch (e) { return +n === 1 ? 'one' : 'other'; }
  };
  /* {site}, the Orb Studio site's name, when a call passes none (v1.9.5): the name a web host gives
   * (GorbHost.site, the site's ORB_SITE_NAME, checked by OrbTheme.hostInfo), else the kit's own
   * word for it, kit.site-name ("Orb Studio"): Orb Manager, standalone, names no site. So no word
   * spells a domain, and a site that moves is an .env change. Read at each fill, never cached. */
  var wordsSite = function (loc) {
    var T = root.OrbTheme, hi = null;
    try { hi = T && typeof T.hostInfo === 'function' ? T.hostInfo() : null; } catch (e) { hi = null; }
    if (hi && typeof hi.site === 'string' && hi.site) return hi.site;
    var e = wordsEntry(['kit'], loc || WORDS_LOCALE, 'kit.site-name');
    return e && typeof e.text === 'string' ? e.text : '';
  };
  /* a placeholder the call did not pass is nothing ({site} excepted: the site's name above); one it
   * passed reads as the value would in a concatenation (a refusal's words and its English message
   * read the same, undefined included) */
  var wordsFill = function (s, vars, loc) {
    return String(s).replace(/\{([a-z]+)\}/g, function (m, k) {
      if (vars && Object.prototype.hasOwnProperty.call(vars, k)) return String(vars[k]);
      return k === 'site' ? wordsSite(loc) : '';
    });
  };
  // the entry for a key: the app's own file, then the kit's, in the locale, then in en
  var wordsEntry = function (apps, locale, key) {
    var locs = locale === 'en' ? ['en'] : [locale, 'en'];
    for (var l = 0; l < locs.length; l++) {
      for (var a = 0; a < apps.length; a++) {
        var f = wordsFile(apps[a], locs[l]);
        if (f && Object.prototype.hasOwnProperty.call(f, key) && f[key] && typeof f[key] === 'object') {
          if (l > 0) wordsFallback[locale + ':' + key] = (wordsFallback[locale + ':' + key] || 0) + 1;
          return f[key];
        }
      }
    }
    return null;
  };
  var wordsPick = function (v, locale, vars) {
    if (v && typeof v === 'object') {
      var n = vars && vars.n != null ? vars.n : 0, form = wordsPlural(locale, n);
      v = v[form] != null ? v[form] : v.other != null ? v.other : '';
    }
    return wordsFill(v == null ? '' : v, vars, locale);
  };
  S.words = function (app, locale) {
    var loc = locale || WORDS_LOCALE;
    var chain = function () {
      var a = [];
      if (app && app !== 'kit') a.push(app);
      else if (S.words.app && S.words.app !== 'kit') a.push(S.words.app);   // the app the kit draws for
      a.push('kit');
      return a;
    };
    var entry = function (key) { return wordsEntry(chain(), loc, key); };
    var W = function (key, vars) {
      var e = entry(key);
      if (!e) { wordsMissing[key] = (wordsMissing[key] || 0) + 1; return '‹' + key + '›'; }
      var text = wordsPick(e.text, loc, vars);
      if (e.web != null) text = hostText(text, wordsPick(e.web, loc, vars));
      wordsRemember(text, key);
      return text;
    };
    W.has = function (key) { return !!entry(key); };
    W.hint = function (key, vars) { var e = entry(key); return e && e.hint != null ? wordsPick(e.hint, loc, vars) : ''; };
    W.label = function (key, o) {
      o = o || {};
      return { key: key, text: W(key, o.vars), hint: W.hint(key, o.vars), tag: o.tag == null ? '' : String(o.tag) };
    };
    W.why = function (e) {
      if (e && e.code && entry(e.code)) return W(e.code, e.vars || {});
      return String(e && e.message != null ? e.message : e == null ? '' : e);
    };
    W.error = function (e) {
      if (e && e.code && entry(e.code)) return W(e.code, e.vars || {});
      return W('kit.error.unknown', { why: String(e && e.message != null ? e.message : e == null ? '' : e) });
    };
    /* the text as a list of children: a placeholder whose value is a node (a React element) is
     * that node in place, so a sentence with a styled name in it stays one entry */
    W.rich = function (key, vars) {
      var flatVars = {}, nodes = {};
      Object.keys(vars || {}).forEach(function (k) { var v = vars[k]; if (v != null && typeof v === 'object') nodes[k] = v; else flatVars[k] = v; });
      var e = entry(key);
      if (!e) return [W(key, vars)];
      var raw = e.web != null ? hostText(e.text, e.web) : e.text;
      if (raw && typeof raw === 'object') { var f = wordsPlural(loc, flatVars.n != null ? flatVars.n : 0); raw = raw[f] != null ? raw[f] : raw.other; }
      var out = [], at = 0, re = /\{([a-z]+)\}/g, m;
      raw = String(raw == null ? '' : raw);
      while ((m = re.exec(raw))) {
        if (!nodes[m[1]]) continue;
        out.push(wordsFill(raw.slice(at, m.index), flatVars, loc), nodes[m[1]]);
        at = m.index + m[0].length;
      }
      out.push(wordsFill(raw.slice(at), flatVars, loc));
      return out.filter(function (x) { return x !== ''; });
    };
    W.family = function (prefix, table) {
      var keys = Object.keys(table || {}).map(function (k) { return prefix + '.' + k; });
      wordsFamilies[prefix] = keys;
      return keys;
    };
    W.locale = loc;
    return W;
  };
  S.words.app = '';
  S.words.missing = function () { return Object.keys(wordsMissing).sort(); };
  S.words.fallbacks = function () { return Object.keys(wordsFallback).length; };
  S.words.families = function () { return Object.assign({}, wordsFamilies); };
  S.words.reset = function () { wordsMissing = {}; wordsFallback = {}; };
  // the key of the entry that last answered this exact text ('' for text no entry answered)
  S.words.keyOf = function (text) { return wordsSaid.get(String(text == null ? '' : text)) || ''; };
  /* a refusal with a code (§4.2): an Error whose message is today's English, so a caller that
   * prints only `message` still reads, and whose code and vars the page renders in words */
  S.refusal = function (code, vars, message) {
    var e = new Error(message != null ? message : code);
    e.code = code; e.vars = vars || {};
    return e;
  };
  /* a label for fieldKit: a string as today, or a label object {key, text, hint, tag} */
  var labelOf = function (l) {
    if (l && typeof l === 'object' && !Array.isArray(l)) return { key: l.key || '', text: l.text == null ? '' : String(l.text), hint: l.hint || '', tag: l.tag || '' };
    return { key: '', text: l == null ? '' : l, hint: '', tag: '' };
  };
  S.labelOf = labelOf;
  // the engine's name beside a plain one, unless they are the same (case-insensitive)
  var tagShown = function (tag, text) {
    return !!tag && String(tag).toLowerCase() !== String(text == null ? '' : text).toLowerCase() ? String(tag) : '';
  };
  S.tagShown = tagShown;
})(typeof window !== 'undefined' ? window : globalThis);
