/* studio@1 — the editor shell every app's theme editor can stand in (theme-editor-kit-plan
 * K6; owner ruling §0.1.1: the shell takes as much as it can).
 *
 * React components on window.OrbStudio, placed from an app's dc template with x-import:
 *
 *   <x-import component-from-global-scope="OrbStudio.Frame">
 *     <x-import component-from-global-scope="OrbStudio.TopBar" dc-props="{{ studioTop }}"></x-import>
 *     <x-import component-from-global-scope="OrbStudio.Pane" side="left"> …the app's list… </x-import>
 *     <x-import component-from-global-scope="OrbStudio.Stage">
 *       <x-import component-from-global-scope="OrbStudio.Glass" dc-props="{{ studioGlass }}"><canvas …></x-import>
 *       <x-import component-from-global-scope="OrbStudio.Toolbar" dc-props="{{ studioTool }}"> …extra buttons… </x-import>
 *     </x-import>
 *     <x-import component-from-global-scope="OrbStudio.Pane" side="right"> …the inspector… </x-import>
 *     <x-import component-from-global-scope="OrbStudio.SendModal" dc-props="{{ studioSend }}"></x-import>
 *   </x-import>
 *
 * The shell owns the frame, the top bar (back, crumb, name, steps, undo and redo, the fit
 * dot, the primary action), the stage (the scrolling glass, its zoom tag, the status
 * toast, the toolbar of time, view, zoom and render), the calibration panel (a ruler and a
 * bank card), the send and duplicate modals, and the Render panel (the fit badge, Send and
 * the downloads). Builders below turn the theme@1 services' answers into these props, so an
 * app passes data and never markup. Its layout classes are studio.css's (st-*), in ui@1's
 * tokens. Plain React.createElement: no JSX, no Babel.
 */
(function (root) {
  'use strict';
  var S = root.OrbStudio = root.OrbStudio || {};
  var h = function () { return root.React.createElement.apply(root.React, arguments); };
  var cx = function () { return Array.prototype.filter.call(arguments, Boolean).join(' '); };
  var list = function (a) { return Array.isArray(a) ? a : []; };
  /* the host's words (orb-os-net design §6.3): the hub's sentence and the site's. The shell
   * keeps working with no theme@1 loaded — radar loads neither, and an editor might load
   * studio alone — so with no OrbTheme.hostText it is the hub's sentence, as today. */
  var hostText = function (hub, web) {
    var T = root.OrbTheme;
    return T && typeof T.hostText === 'function' ? T.hostText(hub, web) : hub;
  };
  // the send flag: an editor's Send to orb is a download when a host says it cannot send
  var sendOff = function () {
    var T = root.OrbTheme;
    return !!(T && typeof T.hostInfo === 'function' && T.hostInfo().send === false);
  };
  /* the host's two file flags (l1-design §4.1), read through theme@1's hostInfo like every other
   * host flag: `files` is whether this editor may take a file from this computer at all, and
   * `library` is whether the owner's own assets are offered beside it. With no theme@1 loaded —
   * or a host that names neither — the editor is Orb Manager's, taking its own files and knowing
   * no library, which is today's row exactly. */
  var hostFlag = function (name, dflt) {
    var T = root.OrbTheme, i = null;
    if (!T || typeof T.hostInfo !== 'function') return dflt;
    try { i = T.hostInfo(); } catch (e) { i = null; }
    return i && typeof i[name] === 'boolean' ? i[name] : dflt;
  };
  var hostFiles = function () { return hostFlag('files', true); };
  var hostLibrary = function () { return hostFlag('library', false); };
  // v1.9.8: an app's own picker (the clock's Glass picker) asks the same two flags a file row does
  S.hostFiles = hostFiles; S.hostLibrary = hostLibrary;

  /* the words (ui@1/words.js, loaded first): a field's label may be a label object, and the
   * engine's own name rides beside a plain one as a grey tag */
  var labelOf = S.labelOf || function (l) { return { key: '', text: l == null ? '' : l, hint: '', tag: '' }; };
  var tagShown = S.tagShown || function () { return ''; };
  // a refusal (code, vars, its English message): the site's asset page loads studio.js alone
  var refusal = S.refusal || function (code, vars, message) { var e = new Error(message); e.code = code; e.vars = vars || {}; return e; };
  // the kit's own sentences (studio@1/words.en.js); a page without the lookup shows the keys
  var W = S.words ? S.words('kit') : Object.assign(function (k) { return '\u2039' + k + '\u203a'; }, { rich: function (k) { return ['\u2039' + k + '\u203a']; } });

  // a segmented control: [{label, tip, cls, pick}]
  function Seg(p) {
    return h('div', { className: 'ui-seg' }, list(p.opts).map(function (o, i) {
      return h('button', { key: i, className: o.cls || '', onClick: o.pick, title: o.tip || o.title || '' }, o.label);
    }));
  }
  S.Seg = Seg;

  S.Frame = function (p) { return h('div', { className: 'st' }, p.children); };

  /* the dark-mode switch (ui@1/theme.js): "Dark mode" in light, "Light mode" in dark, in every
   * editor's top bar; nothing when the page loaded no theme.js (a suite, an old runtime) */
  S.ThemeSwitch = function () {
    var T = root.OrbUI && root.OrbUI.theme, R = root.React;
    if (!T) return null;   // constant for the page's life, so the hooks below always run or never do
    var st = R.useState(T.get());
    R.useEffect(function () { return T.on(function (t) { st[1](t); }); }, []);
    return h('button', { className: 'ui-ghost st-sm st-theme', type: 'button', 'aria-pressed': st[0] === 'dark' ? 'true' : 'false',
      title: W('studio.switch-between-light-and-dark'), onClick: function () { T.toggle(); } }, st[0] === 'dark' ? W('studio.light-mode') : W('studio.dark-mode'));
  };

  /* back: fn or null · crumb · name: {value, placeholder, title, onChange} · steps: [{label, tip,
   * cls, pick}] · undo / redo: {on, tip, op} · extra: [{label, title, on}] · saved: {text, tip, warn, on}
   * (the journal's slot) · fit: {dot, text, tip}
   * · secondary: {label, title, on} · primary: {label, title, on, popup, open} */
  /* the fit (§3.4): a button whose click shows its readings ({label, text} each: the moving
   * layers, the frame rate, the size); a fit with no readings is the dot and its words alone */
  /* CE7b (v1.9.2-ED): the app's last refusal sentence, kept here because the app surface has
   * no other road to the top bar — the host owns that row of pixels. S.fitReason(txt) sets it
   * and reads it; S.fitReason(null) clears it, which is what a bake that went through does. */
  var fitWhy = null;
  S.fitReason = function (txt) { if (!arguments.length) return fitWhy; fitWhy = txt == null ? null : String(txt); return fitWhy; };
  function FitButton(p) {
    var fit = p.fit, openS = root.React.useState(false), open = openS[0], rows = list(fit.panel);
    // CE7b (v1.9.2-ED): a refusal the app reported rides as the panel's first row, so the
    // reason is read where the dot turned red and not only in the toast that ate it.
    if (fitWhy) rows = [{ label: W('studio.why-the-dot-is-red'), text: fitWhy }].concat(rows);
    var dot = h('span', { className: 'st-dot', style: { background: fit.dot } });
    if (!rows.length) return h('div', { className: 'st-fit', title: fit.tip || '' }, dot, fit.text);
    return h('div', { className: 'st-fitw' },
      h('button', { className: cx('st-fit', open ? 'on' : ''), title: fit.tip || '', onClick: function () { openS[1](!open); } }, dot, fit.text),
      open ? h('div', { className: 'st-fit-panel' }, rows.map(function (r, i) {
        return h('div', { key: i, className: 'st-fit-row' }, h('span', { className: 'ui-mut' }, r.label), h('span', null, r.text));
      }), fit.go ? h('button', { key: 'go', className: 'ui-ghost st-sm st-fit-go', title: fit.go.tip || '', onClick: function () { openS[1](false); fit.go.on(); } }, fit.go.label) : null) : null);
  }
  S.FitButton = FitButton;
  /* the save flow (docs/specs/editor-save-design.md §2.1): one Save with an arrow menu.
   * p: {label, title, more, on, off, menu: [{label, note, on, off}], open?, setOpen?} (open and setOpen:
   * the menu held by the caller, as host@1 holds it; else the menu's own) */
  function SaveSplit(p) {
    var R = root.React, openS = R.useState(false), box = R.useRef(null);
    var open = typeof p.setOpen === 'function' ? !!p.open : openS[0], setOpen = typeof p.setOpen === 'function' ? p.setOpen : openS[1];
    R.useEffect(function () {
      if (!open || typeof root.addEventListener !== 'function') return;
      var off = function (e) { if (box.current && e && e.target && typeof box.current.contains === 'function' && !box.current.contains(e.target)) setOpen(false); };
      var esc = function (e) { if (e && e.key === 'Escape') setOpen(false); };
      root.addEventListener('mousedown', off); root.addEventListener('keydown', esc);
      return function () { root.removeEventListener('mousedown', off); root.removeEventListener('keydown', esc); };
    }, [open]);
    var menu = list(p.menu);
    return h('div', { className: 'st-split', ref: box },
      h('button', { className: cx('ui-primary st-save', menu.length ? '' : 'st-alone'), onClick: p.on, disabled: !!p.off, title: p.title || '' }, p.label),
      menu.length ? h('button', { className: 'ui-primary st-caret', 'aria-label': p.more || '', title: p.more || '', 'aria-haspopup': 'menu', 'aria-expanded': open ? 'true' : 'false',
        onClick: function () { setOpen(!open); } }, '▾') : null,
      open ? h('div', { className: 'st-smenu', role: 'menu' }, menu.map(function (m, i) {
        return h('button', { key: i, role: 'menuitem', disabled: !!m.off, onClick: function () { setOpen(false); m.on(); } },
          h('span', null, m.label), m.note ? h('small', null, m.note) : null);
      })) : null);
  }
  S.SaveSplit = SaveSplit;
  /* the chip (§2.1): {kind: 'saved'|'draft', strong, rest, warn, tip} */
  S.SaveState = function (p) {
    return h('span', { className: cx('st-state', p.kind === 'saved' ? 'st-state-saved' : 'st-state-draft', p.warn ? 'st-state-warn' : ''), title: p.tip || '', role: 'status', 'aria-live': 'polite' },
      h('span', { className: 'st-state-dot', 'aria-hidden': 'true' }),
      h('span', { className: 'st-state-txt' }, h('b', null, p.strong), p.rest ? ' · ' : null, p.rest ? h('span', null, p.rest) : null));
  };
  /* a locked design's banner (§2.4): {title, body, copy: {label, on}, unlock: {label, on}, close: {label, on}} */
  S.LockBanner = function (p) {
    return h('div', { className: 'st-lockbar', role: 'region', 'aria-label': p.title },
      h('p', null, h('b', null, p.title), ' ', p.body),
      p.copy ? h('button', { className: 'ui-primary st-sm', onClick: p.copy.on }, p.copy.label) : null,
      p.unlock ? h('button', { className: 'st-sm', onClick: p.unlock.on }, p.unlock.label) : null,
      p.close ? h('button', { className: 'ui-ghost st-lockx', onClick: p.close.on, 'aria-label': p.close.label, title: p.close.label }, '×') : null);
  };
  /* The bar's room (v1.9.16, owner: "this gets too crowded when orb manager is windowed"). The
   * bar was one row whose crumb could shrink to nothing, so in a narrower window the name and the
   * Draft chip were painted over the step tabs and Save was pushed past the window's right edge.
   * Owner rule (2026-11-30): nothing in the bar is ever hidden or out of view, no menu, no cut
   * words, no sideways scroll; the bar takes more rows instead. So it steps down a ladder until
   * nothing touches, measured after every render and every window resize, before the frame is
   * painted:
   *   0  one row, as before
   *   1  the step tabs on a row of their own under it
   *   2  the first row keeps the name and the acts (undo, redo, the journal's word, the fit,
   *      Download, Send, Save); the quiet buttons (the app's extras, Versions, Dark mode) take a
   *      third row under the tabs
   *   3  and every row may wrap, the name and its chip on a row of their own: the last step
   * The DOM follows the rows, so Tab walks the bar in the order it reads. S.topCrowded(header)
   * is the test the ladder climbs by. */
  S.TOP_LAST = 3;
  var seen = function (el) {
    var r = el && typeof el.getBoundingClientRect === 'function' ? el.getBoundingClientRect() : null;
    return r && r.width > 0 && r.height > 0 ? r : null;
  };
  var meets = function (a, b) { return a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5; };
  // crowded: something past the bar's edge, two of its pieces touching, a piece out of its group,
  // words cut short (a chip's ellipsis, a button narrower than its words; an input scrolls), or,
  // below the last step, a row that had to wrap
  S.topCrowded = function (el) {
    var box = seen(el), i, j;
    if (!box || !el.children) return false;
    if (el.scrollWidth > el.clientWidth + 1) return true;
    var last = /\bst-top-wrap\b/.test(el.className), items = [], first = null;
    for (i = 0; i < el.children.length; i++) {
      var g = el.children[i], gr = seen(g);
      if (!gr) continue;
      // the first row is one line: the name and every button but the tabs and the quiet row
      if (!last && g.tagName !== 'NAV' && !/\bst-quiet\b/.test(g.className)) {
        if (first === null) first = gr; else if (gr.top >= first.bottom - 2) return true;
      }
      if (g.tagName === 'NAV') {
        // the tabs are centred: a row of them wider than the bar would spill off both ends
        for (j = 0; j < g.children.length; j++) { var tr = seen(g.children[j]); if (tr && (tr.left < gr.left - 1 || tr.right > gr.right + 1)) return true; }
      }
      if (g.tagName === 'NAV' || !/\bst-(crumb|acts|quiet)\b/.test(g.className)) { items.push({ el: g, r: gr }); continue; }
      // a group (the crumb, the acts, the quiet row): its pieces stay inside it, on one line
      var top = null;
      for (j = 0; j < g.children.length; j++) {
        var k = g.children[j], kr = seen(k);
        if (!kr) continue;
        if (kr.left < gr.left - 1 || kr.right > gr.right + 1) return true;
        if (!last) { if (top === null) top = kr; else if (kr.top >= top.bottom - 2) return true; }
        items.push({ el: k, r: kr });
      }
    }
    for (i = 0; i < items.length; i++) {
      var a = items[i];
      if (a.r.left < box.left - 1 || a.r.right > box.right + 1) return true;
      if (a.el.tagName !== 'INPUT' && a.el.tagName !== 'NAV' && a.el.scrollWidth > a.el.clientWidth + 1) return true;
      var tx = a.el.querySelector && a.el.querySelector('.st-state-txt');
      if (tx && tx.scrollWidth > tx.clientWidth + 1) return true;
      for (j = i + 1; j < items.length; j++) if (meets(a.r, items[j].r)) return true;
    }
    return false;
  };
  S.TopBar = function (p) {
    var R = root.React, bar = R.useRef(null), lvS = R.useState(0), tickS = R.useState(0);
    var lv = typeof lvS[0] === 'number' ? lvS[0] : 0;
    R.useLayoutEffect(function () {
      if (lv < S.TOP_LAST && S.topCrowded(bar.current)) lvS[1](lv + 1);
    });
    R.useEffect(function () {
      if (typeof root.addEventListener !== 'function') return undefined;
      // a new window width climbs the ladder again from one row; flushSync keeps the whole climb
      // inside the frame the resize paints, so no frame shows the bar crowded
      var wide = root.innerWidth, live = true;
      var again = function () { if (live) { lvS[1](0); tickS[1](function (n) { return n + 1; }); } };
      var onSize = function () {
        if (root.innerWidth === wide) return;
        wide = root.innerWidth;
        if (root.ReactDOM && typeof root.ReactDOM.flushSync === 'function') root.ReactDOM.flushSync(again); else again();
      };
      root.addEventListener('resize', onSize);
      // the web fonts landing after the first paint widen the words: measure once more then
      var fonts = root.document && root.document.fonts;
      if (fonts && fonts.ready && typeof fonts.ready.then === 'function') fonts.ready.then(again, function () {});
      return function () { live = false; root.removeEventListener('resize', onSize); };
    }, []);
    return topBarAt(p, lv, bar);
  };
  function topBarAt(p, lv, bar) {
    var nm = p.name || null, fit = p.fit || null, pr = p.primary || null, sv = p.save || null;
    var crumb = h('div', { key: 'crumb', className: 'st-crumb' },
      p.back ? h('button', { className: 'ui-ghost', onClick: p.back, title: p.backTip || W('studio.back') }, '←') : null,
      h('span', { className: 'ui-mut' }, p.crumb || ''), nm ? h('span', { className: 'ui-mut' }, '/') : null,
      nm ? h('input', { className: 'st-name', type: 'text', value: nm.value, placeholder: nm.placeholder, title: nm.title, onChange: nm.onChange, 'aria-label': nm.label || nm.placeholder }) : null,
      p.lock ? h('span', { className: 'st-lockchip', title: p.lock.tip || '' }, p.lock.label) : null,
      p.state ? h(S.SaveState, p.state) : null);
    // N1 (v1.9.4, owner): no Go to menu of the steps any more: parts are added in the left pane
    // and edited in the right one. An app with no list of its own keeps its step tabs here.
    var steps = list(p.steps), tabs = h('nav', { key: 'steps', className: 'st-steps' }, steps.map(function (t, i) {
      return h('button', { key: i, className: t.cls || '', onClick: t.pick, title: t.tip || '' }, t.label);
    }));
    var undo = p.undo ? h('button', { key: 'undo', className: 'ui-ghost st-sm', onClick: p.undo.on, title: p.undo.tip, style: { opacity: p.undo.op } }, '↶') : null;
    var redo = p.redo ? h('button', { key: 'redo', className: 'ui-ghost st-sm', onClick: p.redo.on, title: p.redo.tip, style: { opacity: p.redo.op } }, '↷') : null;
    var extra = list(p.extra).map(function (x, i) { return h('button', { key: 'x' + i, className: 'ui-ghost st-sm', onClick: x.on, title: x.title || '' }, x.label); });
    // the journal's word on unsaved work (clock-bench-phase1 §3.6): pressing a failing one retries
    var saved = p.saved ? h('button', { key: 'saved', className: 'ui-ghost st-sm st-saved', onClick: p.saved.on || undefined, title: p.saved.tip ? W('studio.saved-tip', { text: p.saved.text, tip: p.saved.tip }) : p.saved.text, 'aria-live': 'polite',
      style: { color: p.saved.warn ? 'var(--warn)' : 'var(--mut)', maxWidth: '24em', overflow: 'hidden', textOverflow: 'ellipsis' } }, p.saved.text) : null;
    var fitB = fit ? h(FitButton, { key: 'fit', fit: fit }) : null, theme = h(S.ThemeSwitch, { key: 'theme' });
    // K3 (v1.9.4): the main act's secondary (the hub's Download beside its Send)
    var second = p.secondary ? h('button', { key: 'second', className: 'ui-ghost st-alt', onClick: p.secondary.on, title: p.secondary.title || '' }, p.secondary.label) : null;
    // with a Save in the bar (the save flow), Save is the bar's one primary and Send sits beside it
    var main = pr ? h('button', { key: 'main', className: sv ? 'st-main' : 'ui-primary', onClick: pr.on, title: pr.title || '', 'aria-haspopup': pr.popup ? 'dialog' : undefined, 'aria-expanded': pr.popup ? (pr.open ? 'true' : 'false') : undefined }, pr.label) : null;
    var vers = p.versions ? h('button', { key: 'vers', className: 'st-vbtn', onClick: p.versions.on, title: p.versions.tip || '', 'aria-haspopup': 'dialog' }, p.versions.label) : null;
    var save = sv ? h(SaveSplit, Object.assign({ key: 'save' }, sv)) : null;
    // levels 0 and 1: the bar as it always read, the tabs after the crumb or on their own row;
    // levels 2 and 3: the name and the acts, the tabs, the quiet buttons
    var kids = lv < 2 ? [crumb].concat(lv ? [] : [tabs], [undo, redo], extra, [saved, fitB, theme, second, main, vers, save], lv && steps.length ? [tabs] : [])
      : [crumb, h('div', { key: 'acts', className: 'st-acts' }, undo, redo, saved, fitB, second, main, save),
        steps.length ? tabs : null, h('div', { key: 'quiet', className: 'st-quiet' }, extra.concat([vers, theme]))];
    var cls = ['st-top', 'st-top st-top-rows', 'st-top st-top-rows st-top-split', 'st-top st-top-rows st-top-split st-top-wrap'][Math.min(lv, S.TOP_LAST)];
    return h('header', { className: cls, ref: bar }, kids);
  }

  S.Pane = function (p) { return h('aside', { className: cx('st-side', p.side === 'right' ? 'st-right' : 'st-left'), onClickCapture: p.onClickCapture }, p.children); };
  S.Stage = function (p) { return h('main', { className: 'st-stage' }, p.children); };

  /* the round glass the app's canvas sits in: size (css px), round (border-radius), scrollRef
   * (a ref the app centres a magnified scroll with), onPointerDown; then the zoom tag and the
   * status toast over it. onFit(px): the size Fit should draw at, the pane's smaller side less
   * a margin for the case ring (never under 160), reported when it moves by 2 px or more. The
   * glass measures itself after every render: one rect read, so a stylesheet that lands after
   * the first paint, or a window whose resize events are throttled, still fits. */
  S.FIT_MARGIN = 40; S.FIT_MIN = 160;
  S.fitOf = function (w, h) { return Math.max(S.FIT_MIN, Math.floor(Math.min(w, h) - S.FIT_MARGIN)); };
  S.Glass = function (p) {
    var R = root.React, own = R.useRef(null), last = R.useRef(0);
    R.useLayoutEffect(function () {
      var el = own.current;
      if (!el || !p.onFit || typeof el.getBoundingClientRect !== 'function') return;
      var r = el.getBoundingClientRect(), px = S.fitOf(r.width, r.height);
      if (r.width > 0 && Math.abs(px - last.current) >= 2) { last.current = px; p.onFit(px); }
    });
    // a view that changed size opens centred: a magnified face scrolls from its middle
    var sized = R.useRef('');
    R.useLayoutEffect(function () {
      var el = own.current, key = p.size + ':' + (p.zoomTag || '');
      if (!el || key === sized.current || typeof el.scrollTo !== 'function') return;
      sized.current = key;
      var cx = (el.scrollWidth - el.clientWidth) / 2, cy = (el.scrollHeight - el.clientHeight) / 2;
      if (cx > 0 || cy > 0) el.scrollTo(cx, cy);
    });
    var setRef = function (el) { own.current = el; if (p.scrollRef) p.scrollRef.current = el; };
    return h(root.React.Fragment, null,
      h('div', { className: 'st-scroll', ref: setRef, onPointerDown: p.onPointerDown },
        h('div', { className: 'st-glass', style: { width: p.size + 'px', height: p.size + 'px', borderRadius: p.round || '50%' } }, p.children)),
      p.zoomTag ? h('div', { className: 'st-ztag' }, p.zoomTag) : null,
      p.status ? (S.noteKind(p.status) === 'error'
        ? h('div', { className: 'st-toast st-err', title: p.status }, h('span', null, p.status),
            p.onDismiss ? h('button', { className: 'st-x', onClick: p.onDismiss, title: W('studio.dismiss') }, '\u00d7') : null)
        : p.act ? h('div', { key: p.status, className: 'st-toast st-acted', title: p.status, role: 'status' }, h('span', null, p.status),
            h('button', { type: 'button', className: 'st-act', onClick: p.act.on }, p.act.label))       // v1.9.8: Undo replace
        : h('div', { key: p.status, className: cx('st-toast', S.noteKind(p.status) === 'note' && 'st-fade'), title: p.status }, p.status)) : null);
  };
  /* A status note's kind (owner, 2026-11-09): an error stays until dismissed (its ×) or a new
   * note replaces it; work in progress stays while it runs; anything else (a prompt, an
   * acknowledgement) fades after S.NOTE_MS. A line the words said is classified by the entry
   * that said it (OrbStudio.words.keyOf and the kit's and the clock's keys below), so a rewording
   * or a translation keeps its kind; only a line no entry said (an app not yet in words, a
   * server's own sentence) is still read off the English every service used to write. */
  S.NOTE_MS = 4000;
  var NOTE_KIND = {};
  [['error', [
    'host.not-baked-bakewhy', 'host.the-title-bake-did-not-answer-in', 'studio.not-baked',
    'session.version-not-kept-why', 'session.could-not-open-label-why', 'session.version-not-changed-why',
    'studio.not-baked-why', 'studio.not-sent', 'session.could-not-open-that-design-why',
    'session.could-not-reopen-that-theme-why', 'session.could-not-open-that-design-whyw',
    'session.could-not-open-nm-why', 'session.could-not-open-that-design-that-is',
    'session.could-not-reopen-that-theme-w', 'session.could-not-fetch-an-image-of-this',
    'session.could-not-open-that-design-message', 'session.could-not-reopen-that-theme-message',
    'session.could-not-open-that-design-we', 'session.could-not-open-that-design-se',
    'send.not-sent-why', 'send.send-failed-message', 'send.the-orb-refused-the-upload-note',
    'send.the-orb-refused-the-upload', 'send.the-store-refused-storenote',
    'send.not-sent-this-page-cannot-send-to-an', 'send.the-staged-copy-was-refused-j',
    'send.not-sent-this-hub-is-not-talking-to', 'send.nothing-sent-the-hub-could-not-get-a',
    'send.nothing-sent-the-hub-could-not-get-a-2', 'baker.where-flags-unknown-flag-bits-0x',
    'baker.the-baked-delta-bank-does-not', 'baker.where-parent-0-is-the-plate-s-own',
    'baker.the-baked-delta-bank-does-not-2', 'clock.not-baked-msg', 'clock.not-baked-lost',
    'clock.not-baked-refuse', 'clock.not-baked-sentence',
    'clock.not-baked-this-dial-has-no-hand-at', 'clock.not-baked-bake-threw-message',
    'clock.not-baked-the-movement-rebuilt', 'clock.not-baked-the-movement-has-not',
    'clock.not-baked-refuses-the-orbtheme-note', 'clock.not-baked-the-motion-split-chose-the',
    'clock.not-baked-nm-is-not-a-theme-name-the', 'clock.not-baked-the-motion-split-chose-the-2',
    'clock.not-baked-the-loaded-watch-engine-js', 'clock.not-baked-the-walked-plate-came-back',
    'clock.seam-check-n-px-differ-max-max', 'clock.the-movement-stopped-drawing-at-n-of',
    'session.not-saved-name-was-saved-elsewhere', 'session.journal.could-not-restore',
    'session.journal.could-not-restore-first', 'session.journal.could-not-undo']], ['busy', [
    'session.journal.keeping', 'session.journal.undo-restored',
    'host.measuring', 'host.baking-name', 'studio.your-library-2', 'studio.building-the-theme',
    'studio.opening-your-library', 'studio.baking-it-to-measure-its-size',
    'studio.measuring-its-size-when-you-pause', 'studio.cancelling', 'studio.waiting-for-the-orb',
    'studio.bytes-of-the-max-an-orb-takes-bytesx', 'studio.bytes-of-the-max-an-orb-takes-bytesx-2',
    'session.opening-the-design', 'session.rebaking-tag', 'session.opening-the-shared-design',
    'session.baking-want-for-download', 'session.opening-nm-from-the-library',
    'session.opening-get-from-the-library', 'session.not-saved-why-reopening-your-design',
    'session.opening-name', 'session.opening-the-file', 'session.importing-name',
    'session.importing-the-file', 'session.opening-the-theme-s-design-from-the',
    'session.opening-the-theme-s-design-from-the-2', 'send.asking-ip-whether-nm-is-already-on',
    'send.sending-nm-to-ip-replacing-0', 'send.sending-nm-to-ip-0',
    'send.sending-nm-to-ip-sent-of-total-b-to', 'send.sending-nm-the-hub-is-dialing-the',
    'clock.pricing', 'clock.add-a-part', 'clock.v-out', 'clock.v-of-the-disc', 'clock.pricing-2',
    'clock.v', 'clock.pricing-the-plans', 'clock.room-for-ticks-auto', 'clock.rendering',
    'clock.rendering-movement', 'clock.rendering-1-b', 'clock.rendering-k-b',
    'clock.drawing-rows-turning-hands', 'clock.drawing-rows-turning-hand',
    'clock.rendering-the-wheels-rows-discs-and', 'clock.rendering-the-wheels-rows-disc-and',
    'clock.re-timing-the-gears-to-gears-fps-for', 'clock.png-or-svg-pointing-any-way-set',
    'clock.measuring-plate-motion-across-the-b', 'clock.measuring-plate-motion-across-the-b-2',
    'clock.drawing-rows-baked-parts-reduce', 'clock.drawing-rows-baked-part-reduce',
    'clock.badge-repainted-on-liftcov-of-sweep', 'clock.baking-nm-as-a-format-3-carrier-with',
    'clock.baking-nm-as-a-format-3-carrier-with-2', 'clock.baking-nm-as-a-format-3-carrier-with-3',
    'clock.baking-nm-as-a-format-3-carrier-with-4', 'clock.baking-nm-as-a-format-3-carrier-with-5',
    'clock.baking-nm-as-a-format-3-carrier-with-6', 'clock.baking-nm-as-a-format-3-carrier-and',
    'clock.baking-nm-as-a-format-3-carrier', 'clock.tickn-ticks-a-second-cross-n-plates',
    'clock.tickn-ticks-a-second-cross-n-plates-2', 'clock.tickn-ticks-a-second-cross-n-plate',
    'clock.tickn-ticks-a-second-cross-n-plate-2', 'clock.sweep-crosses-n-plates-on-cov-of',
    'clock.sweep-crosses-n-plates-on-cov-of-2', 'clock.sweep-crosses-n-plate-on-cov-of',
    'clock.sweep-crosses-n-plate-on-cov-of-2', 'clock.waiting-for-the-movement-to-finish',
    'clock.meter-art']]].forEach(function (g) { g[1].forEach(function (k) { NOTE_KIND[k] = g[0]; }); });
  S.NOTE_KINDS = NOTE_KIND;
  S.noteKind = function (t) {
    t = String(t || '');
    var key = S.words.keyOf(t);
    if (key) return NOTE_KIND[key] || 'note';
    if (/^(Not baked|Not sent|Nothing sent|Could not|Couldn\u2019t|Send failed|Import failed)|refused|did not answer|stopped drawing|\u2717/i.test(t)) return 'error';
    if (/(\u2026|\.\.\.)\s*$|^Waiting for|\d+%/.test(t)) return 'busy';
    return 'note';
  };

  /* play: {icon, label, on} · time / view / zoom / render: segmented options (zoom only while
   * magnifying) · wipe: {value, on} while splitting · screen: {open, on} (the screen panel's
   * button, S.viewer's toolScreen) · children: the app's own tool buttons */
  S.Toolbar = function (p) {
    return h('div', { className: 'st-tool' },
      p.play ? h('button', { className: 'st-play', onClick: p.play.on, title: p.play.label }, p.play.icon) : null,
      p.time ? h(Seg, { opts: p.time }) : null,
      p.view ? h('span', { className: 'ui-mut st-lab' }, W('studio.view')) : null,
      p.view ? h(Seg, { opts: p.view }) : null,
      p.zoom ? h(Seg, { opts: p.zoom }) : null,
      p.render ? h('span', { className: 'ui-mut st-lab' }, W('host.render')) : null,
      p.render ? h(Seg, { opts: p.render }) : null,
      p.wipe ? h('input', { type: 'range', min: 0, max: 466, step: 1, value: p.wipe.value, onChange: p.wipe.on, title: W('studio.where-the-split-sits-panel-on-the'), style: { width: '120px' } }) : null,
      p.children,
      p.screen ? h('button', { className: cx('ui-ghost', p.screen.open ? 'on' : ''), onClick: p.screen.on, title: W('studio.this-screen-the-true-size-ruler-and') }, '⚙') : null);
  };
  /* The preview's own controls (v1916-editors K1, §73): the same for every editor, in the clock's
   * order. play {icon, label, on}: the frame clock · pages {label, opts}: which page is on the
   * glass, drawn only with two pages or more (an editor of one page, the clock, has no switcher)
   * · time: an app's own time segment (the clock's Live / 10:09 / Dates) · render: Design / Panel /
   * Split, under renderLabel (the clock passes its own words, so its row reads as it always did)
   * · wipe {value, on, title}: where the split sits. A fragment, so it rides in any tool row. */
  S.PreviewControls = function (p) {
    var pg = p.pages && list(p.pages.opts).length > 1 ? p.pages : null;
    return h(root.React.Fragment, null,
      p.play ? h('button', { className: 'st-play', onClick: p.play.on, title: p.play.label }, p.play.icon) : null,
      pg ? h('span', { className: 'ui-mut st-lab' }, pg.label || W('studio.page')) : null,
      pg ? h('div', { className: 'ui-seg st-pages', role: 'group', 'aria-label': pg.label || W('studio.page') }, pg.opts.map(function (o, i) {
        return h('button', { key: i, className: o.cls || '', onClick: o.pick, title: o.tip || '', 'aria-pressed': /\bon\b/.test(o.cls || '') ? 'true' : 'false' }, o.label);
      })) : null,
      p.time ? h(Seg, { opts: p.time }) : null,
      p.render ? h('span', { className: 'ui-mut st-lab' }, p.renderLabel || W('host.render')) : null,
      p.render ? h(Seg, { opts: p.render }) : null,
      p.wipe ? h('input', { type: 'range', min: 0, max: 466, step: 1, value: p.wipe.value, onChange: p.wipe.on, title: p.wipe.title || W('studio.where-the-split-sits-panel-on-the'), style: { width: '120px' } }) : null);
  };
  /* The head over a pane's settings (K5): a caption and the part's name, as the clock's inspector
   * opens. It wraps a long name rather than cutting it (owner rule: nothing hidden). */
  S.PaneHead = function (p) {
    if (!p.title) return null;
    return h('div', { className: 'st-phead' },
      p.kicker ? h('div', { className: 'ui-label' }, p.kicker) : null,
      h('div', { className: 'st-phead-t', role: 'heading', 'aria-level': 2 }, p.title));
  };

  /* True size's two instruments (OrbTheme.screen): the ruler, its factor and what a real ruler
   * reads against it; the bank card outline and how wide it really measures. text: the view's
   * caption. show: false hides the instruments (they belong to True size only). */
  S.Calibrate = function (p) {
    var r = p.ruler || {}, c = p.cal || {}, card = p.card || null;
    return h('div', { className: 'st-cal' },
      p.text ? h('div', { className: 'ui-mono ui-mut st-cap' }, p.text) : null,
      p.show ? h(root.React.Fragment, null,
        h('div', { className: 'st-ruler', style: { width: r.px + 'px' } },
          list(r.ticks).map(function (t, i) { return h('div', { key: 't' + i, className: 'st-tick', style: { left: t.left + '%', opacity: t.op, height: t.h + 'px' } }); }),
          list(r.ticks).map(function (t, i) { return t.lab ? h('div', { key: 'l' + i, className: 'st-tlab', style: { left: t.left + '%' } }, t.lab) : null; })),
        h('div', { className: 'st-row' },
          h('span', { className: 'ui-mut', title: W('studio.hold-a-real-ruler-against-the-bar') }, W('studio.screen-ruler')),
          h('button', { onClick: c.down, title: W('studio.nudge-the-calibration-down') }, '−'),
          h('input', { type: 'range', min: c.min, max: c.max, step: c.step, value: c.value, onChange: c.onChange, style: { width: '150px' } }),
          h('button', { onClick: c.up, title: W('studio.nudge-the-calibration-up') }, '+'),
          h('span', { className: 'ui-mono' }, c.text)),
        h('div', { className: 'st-row' },
          h('span', { className: 'ui-mut' }, W('studio.it-measures')),
          h('input', { type: 'text', onChange: c.solve, placeholder: 'mm', title: W('studio.read-the-bar-against-a-real-ruler'), style: { width: '56px', textAlign: 'right' } }),
          h('span', { className: 'ui-mut' }, 'mm'),
          h('button', { onClick: c.reset, title: W('studio.back-to-the-96-px-in-standard') }, W('studio.reset'))),
        card ? h('div', { className: 'st-card', title: W('studio.hold-a-bank-card-over-the-outline-if'), style: { width: card.w + 'px', height: card.h + 'px', borderRadius: card.r + 'px' } }, W('studio.bank-card')) : null,
        card ? h('div', { className: 'st-row' },
          h('span', { className: 'ui-mut' }, W('studio.or-the-card-outline-measures')),
          h('input', { type: 'text', onChange: card.solve, placeholder: 'mm', title: W('studio.measure-the-outline-above-with-a'), style: { width: '56px', textAlign: 'right' } }),
          h('span', { className: 'ui-mut' }, W('studio.mm-wide-a-card-is-85-6'))) : null) : null,
      p.children);
  };

  /* ---- the screen (owner, §12.5: set once for every app, the clock's way). One controller
   * over theme@1's screen and view: the view and zoom, Fit's measured size, the true-size
   * calibration (one per browser, shared by every app's editor) and whether this page set or
   * read one, the two instruments' readings and what they say. The app keeps the numbers in
   * its own state, under its own names, and hands the controller a getter and a setter:
   *   host.get() -> {view, zoom, fitPx, cal, open}   host.set(patch)   host.say(text)
   * Its answers are the shell's props: glass(), tool() (view and zoom), toolScreen() (the ⚙
   * button) and panel() (ScreenPanel's). init() is the state an editor opens with. */
  S.viewer = function (host) {
    var T = root.OrbTheme, scr = T.screen, loaded = scr.load(), calSet = loaded.set, scrollRef = { current: null };
    var say = function (t) { if (host.say) host.say(t); };
    var api = {
      scrollRef: scrollRef,
      init: function (view) { return { view: view || 'fit', zoom: 2, fitPx: 466, cal: loaded.cal, open: false }; },
      cal: function () { var c = +host.get().cal; return c >= scr.MIN && c <= scr.MAX ? c : 1; },
      calibrated: function () { return calSet; },
      setCal: function (v) { calSet = true; host.set({ cal: scr.save(v) }); },
      view: function () { var g = host.get(); return T.view({ view: g.view, zoom: g.zoom, fitPx: g.fitPx, cal: api.cal(), calibrated: calSet }); },
      setView: function (v) { var g = host.get(); host.set(v === 'zoom' && !(+g.zoom >= 1) ? { view: v, zoom: 2 } : { view: v }); },
      setZoom: function (z) { host.set({ view: 'zoom', zoom: Math.min(4, Math.max(1, +z || 1)) }); },
      // what a real ruler measures against the on-screen bar solves the factor outright
      solveRuler: function (mm) {
        if (mm == null || String(mm).trim() === '') return;
        var c = scr.fromRuler(api.cal(), mm);
        if (c == null) { say(W('studio.type-what-the-ruler-really-measures')); return; }
        api.setCal(c); say(W('studio.ruler-matched-at-value-mm-true-size', { value: +mm, panelmm: scr.PANEL_MM }));
      },
      solveCard: function (mm) {
        if (mm == null || String(mm).trim() === '') return;
        var c = scr.fromCard(api.cal(), mm);
        if (c == null) { say(W('studio.type-how-wide-the-card-outline')); return; }
        api.setCal(c); say(W('studio.card-matched-at-value-mm-true-size', { value: +mm, panelmm: scr.PANEL_MM }));
      },
      reset: function () { api.setCal(1); say(W('studio.screen-calibration-reset-to-the-96')); },
      onFit: function (px) { if (Math.abs(px - (+host.get().fitPx || 0)) >= 2) host.set({ fitPx: px }); },
      glass: function () { var V = api.view(); return { size: V.css, scrollRef: scrollRef, zoomTag: V.tag, onFit: api.onFit }; },
      tool: function () {
        var g = host.get(), V = api.view();
        return { view: T.VIEWS.map(function (v) { return { label: v[1], tip: v[2], cls: v[0] === g.view ? 'on' : '', pick: function () { api.setView(v[0]); } }; }),
          zoom: g.view === 'zoom' ? T.ZOOMS.map(function (z) { return { label: z + '×', cls: z === V.k ? 'on' : '', pick: function () { api.setZoom(z); } }; }) : null };
      },
      toolScreen: function () { var g = host.get(); return { open: !!g.open, on: function () { host.set({ open: !host.get().open }); } }; },
      calProps: function () {
        var c = api.cal(), st = scr.step(c);
        return S.calProps(api.view(), { min: scr.MIN, max: scr.MAX, step: st, value: c,
          onChange: function (e) { api.setCal(+e.target.value); }, up: function () { api.setCal(c + st); }, down: function () { api.setCal(c - st); },
          solve: function (e) { api.solveRuler(e.target.value); }, solveCard: function (e) { api.solveCard(e.target.value); }, reset: api.reset });
      },
      panel: function () { var g = host.get(); return { open: !!g.open, cal: api.calProps(), close: function () { host.set({ open: false }); } }; },
    };
    return api;
  };
  /* the screen panel over the stage: the view's caption, and in True size the ruler and the
   * bank card. children: an app's own diagnostics under them (the clock's frame stepping) */
  S.ScreenPanel = function (p) {
    if (!p.open) return null;
    return h('div', { className: 'st-diag' },
      h('div', { className: 'st-diag-h' }, h('span', { className: 'ui-label' }, W('studio.this-screen')),
        p.close ? h('button', { className: 'ui-ghost st-sm', onClick: p.close, title: W('studio.close') }, '✕') : null),
      h(S.Calibrate, p.cal || {}),
      p.cal && !p.cal.show ? h('div', { className: 'ui-mut st-cap' }, W('studio.pick-true-size-to-calibrate-the')) : null,
      p.children);
  };

  /* ---- the start (owner, §12.5; theme-editor-kit-plan §8.10): every app's editor opens on
   * four ways to start, each saying what it holds, and goes one way at a time, so a
   * library or an import is never below a gallery of previews. New starts at once; Import
   * picks a file at once; a template and the library each open their own panel, with the
   * way back to the four.
   *   title · pick: '' | 'template' | 'library' · setPick(p)
   *   · fresh: {note, on}: New
   *   · tiles: [{key, name, short, tip, on, cls, draw(canvas)}]: the templates
   *   · library: {rows (libraryRows), empty}
   *   · importFile: {accept, on}
   *   · foot: [{label, on, primary, tip}]: the template panel's (Continue with …) */
  function Tile(p) {
    var R = root.React, ref = R.useRef(null), t = p.t;
    R.useEffect(function () { if (ref.current && t.draw) t.draw(ref.current); });
    return h('div', { className: cx('st-gc', t.cls), onClick: t.on, title: t.tip || '' },
      h('canvas', { ref: ref, width: 192, height: 192 }), h('b', null, t.name), h('span', null, t.short || ''));
  }
  // the recommended card's own thumbnail (the sheet mode's): the same picture, framed by the card
  function StartThumb(p) {
    var R = root.React, ref = R.useRef(null);
    R.useEffect(function () { if (ref.current && p.draw) p.draw(ref.current); });
    return h('canvas', { ref: ref, width: 192, height: 192, className: 'st-start-img' });
  }
  /* the start's sheet mode (clock-bench-phase1-design §3.2, for an app registered with a
   * `recommend`): eyebrow, heading and a line; three cards (Recommended · From my designs ·
   * Open a file); a gallery of six presets the host drew at random; and the experts line, whose
   * quiet button is the empty case and whose right-hand button, Keep what I have, closes the
   * sheet (not drawn on the very first start, before any design was chosen).
   *   · sheet: {eyebrow, heading, line, reco: {key,name,tag,note,tip,draw,on},
   *       myDesigns: {title,note,on}, openFile: {title,note}, galleryLine, gallery: [tiles],
   *       experts: {lead,label,note,on}, keep: {label,on} | null} */
  // · keep: {label,on} | null — the same quiet line on the four-ways sheet, for Start over… (§3.3)
  S.StartFlow = function (p) {
    var fileRef = root.React.useRef(null), L = p.library || {}, I = p.importFile || {};
    var tiles = list(p.tiles), rows = list(L.rows), pick = p.pick || '';
    var SH = p.sheet || null;
    var back = h('button', { className: 'ui-ghost st-sm st-back', onClick: function () { p.setPick(''); }, title: W('studio.back-to-the-four-ways-to-start') }, W('studio.all-ways-to-start'));
    var file = h('input', { ref: fileRef, type: 'file', accept: I.accept || '.orbtheme,.orbdesign', style: { display: 'none' }, onChange: I.on });
    var choice = function (key, icon, title, note, on, tip) {
      return h('button', { key: key, className: 'st-choice', onClick: on, title: tip || '' },
        h('span', { className: 'st-choice-i' }, icon), h('b', null, title), h('span', null, note));
    };
    var body;
    if (pick === 'template') {
      body = h(root.React.Fragment, null, back, h('h2', null, W('studio.from-a-template')),
        h('div', { className: 'ui-mut st-cap' }, W('studio.pick-a-look-then-continue-everything')),
        h('div', { className: 'st-gal' }, tiles.map(function (t) { return h(Tile, { key: t.key, t: t }); })));
    } else if (pick === 'library') {
      body = h(root.React.Fragment, null, back, h('h2', null, W('studio.from-my-library')),
        rows.length ? h('div', { className: 'ui-mut st-cap' }, W('studio.your-drafts-and-themes-on-this-hub-2')) : null,
        rows.length ? null : h('div', { className: 'ui-mut st-lib-empty' }, L.empty || W('studio.nothing-saved-yet-2')),
        rows.map(function (r) {
          return h('div', { key: r.name, className: 'st-lib-row' },
            r.thumb ? h('img', { className: 'st-lib-pv', src: r.thumb, alt: '' }) : null,
            h('b', null, r.name), h('span', { className: 'ui-mut', title: r.tagTip }, r.tag), h('span', { className: 'ui-mut ui-mono' }, r.meta),
            h('button', { className: 'ui-ghost st-sm', onClick: r.load, title: r.loadTip }, W('studio.open')),
            r.changed ? h('button', { className: 'ui-ghost st-sm', onClick: r.discard, title: W('studio.drop-the-unsent-changes-and-keep-the') }, W('studio.discard-changes')) : null,
            h('button', { className: 'ui-ghost st-sm', onClick: r.del, title: r.delTip }, r.delLabel));
        }));
    } else if (SH) {
      var card = function (key, on, tag, title, note, thumb) {
        return h('button', { key: key, className: cx('st-start', tag && 'st-start-reco'), onClick: on, title: note },
          thumb || null,
          tag ? h('small', { className: 'st-start-tag' }, tag) : null,
          h('b', null, title), h('span', null, note));
      };
      body = h(root.React.Fragment, null,
        h('div', { className: 'st-sheet-eyebrow' }, SH.eyebrow),
        h('h2', null, SH.heading),
        h('div', { className: 'ui-mut st-cap' }, SH.line),
        h('div', { className: 'st-starts' },
          card('reco', SH.reco.on, SH.reco.tag, SH.reco.name, SH.reco.note, h(StartThumb, { draw: SH.reco.draw })),
          card('library', SH.myDesigns.on, null, SH.myDesigns.title, SH.myDesigns.note),
          card('import', function () { if (fileRef.current) fileRef.current.click(); }, null, SH.openFile.title, SH.openFile.note)),
        h('div', { className: 'st-sheet-line' }, SH.galleryLine),
        h('div', { className: 'st-gal st-tpls' }, list(SH.gallery).map(function (t) { return h(Tile, { key: t.key, t: t }); })),
        h('div', { className: 'st-expert' },
          h('span', { className: 'ui-mut' }, SH.experts.lead + ' '),
          h('button', { className: 'ui-ghost st-expert-case', onClick: SH.experts.on, title: SH.experts.note },
            h('b', null, SH.experts.label), SH.experts.note ? ' ' + SH.experts.note : ''),
          SH.keep ? h('button', { className: 'ui-ghost', onClick: SH.keep.on, title: SH.keep.label }, SH.keep.label) : null));
    } else {
      var fr = p.fresh || {};
      body = h(root.React.Fragment, null, h('h2', null, p.title || W('studio.start-a-theme')),
        h('div', { className: 'ui-mut st-cap' }, W('studio.how-do-you-want-to-start')),
        h('div', { className: 'st-choices' },
          choice('new', '＋', W('studio.new'), fr.note || W('studio.a-blank-design-every-part-present'), fr.on, W('studio.start-from-a-blank-design-and-go')),
          choice('template', '◐', W('studio.from-a-template'), tiles.length ? W('studio.looks-to-start-from', { n: tiles.length }) : W('studio.none-for-this-app'), function () { p.setPick('template'); }, W('studio.see-the-app-s-looks-and-pick-one-to')),
          choice('library', '▤', W('studio.from-my-library'), rows.length ? W('studio.saved-designs', { n: rows.length }) : W('studio.nothing-saved-yet'), function () { p.setPick('library'); }, W('studio.your-drafts-and-themes-on-this-hub')),
          choice('import', '⇪', W('studio.import-a-file'), W('studio.an-orbtheme-or-a-design-file-it-goes'), function () { if (fileRef.current) fileRef.current.click(); }, W('studio.add-a-theme-orbtheme-or-a-design'))),
        // Start over… (spec §3.3): the quiet way back to what is on the screen, for an app without the sheet
        p.keep ? h('div', { className: 'st-expert' },
          h('button', { className: 'ui-ghost st-expert-case', onClick: p.keep.on, title: p.keep.label }, p.keep.label)) : null);
    }
    return h('div', { className: 'st-sheet' },
      h('div', { className: 'st-sheet-in' }, body, file),
      (pick === 'template' || (SH && list(p.foot).some(function (f) { return f.carry; }))) && list(p.foot).length ? h('div', { className: 'st-sheet-foot' }, (SH ? list(p.foot).filter(function (f) { return f.carry; }) : list(p.foot)).map(function (f, i) {
        return h('button', { key: i, className: f.primary ? 'ui-primary' : 'ui-ghost', onClick: f.on, title: f.tip || '' }, f.label);
      })) : null);
  };
  /* the library's rows for StartFlow, from a session: o.version (the editor's), o.meta(entry),
   * o.open(name), o.forget(name, what), o.armed (the name whose Delete was pressed once), o.arm(name),
   * o.armNote(name): optional, the versions the armed entry keeps (they are forgotten with it) */
  S.libraryRows = function (lib, o) {
    return list(lib).map(function (m) {
      var th = m.theme || {}, armed = o.armed === m.name, v = o.version || 'dev';
      var older = th.made_with && v !== 'dev' && th.made_with.split('+')[0] !== v.split('+')[0] ? th.made_with : '';
      var tag = th.stale ? W('studio.theme-needs-a-rebake') : m.state === 'changed' ? W('studio.theme-unsent-changes') : m.state === 'theme' ? 'theme' : 'draft';
      // the saved file's own thumbnail; else (v1.9.7) the site's picture of the design, which a design
      // saved before thumbnails or moved from Orb Studio has: same origin, one shape only
      var tb = typeof m.thumb === 'string' && /^data:image\/(jpeg|png);base64,/.test(m.thumb) ? m.thumb
        : typeof m.preview === 'string' && /^\/studio-api\/library\/preview\?design=[A-Za-z0-9_-]{22}&v=[0-9a-f]{16}$/.test(m.preview) ? m.preview : null;
      return { name: m.name, thumb: tb, tag: (older ? W('studio.tag-made-with-older', { tag: tag, older: older }) : W('studio.tag', { tag: tag })),
        tagTip: th.stale ? W('studio.an-orb-on-the-current-firmware-would', { stale: th.stale })
          : m.state === 'draft' ? W('studio.saved-never-baked-send-to-orb-makes')
          : m.state === 'changed' ? W('studio.a-baked-theme-with-changes-saved')
          : W('studio.baked-on-the-hub-shelf-ready-to'),
        meta: (o.meta ? o.meta(m) : '') + new Date(+m.at || 0).toLocaleDateString(),
        load: function () { o.open(m.name); }, loadTip: (m.state === 'changed' ? W('studio.open-it-with-its-unsent-changes') : W('studio.open-it-in-the-editor')),
        changed: m.state === 'changed', discard: function () { o.forget(m.name, 'draft'); },
        // Y1b: an entry with versions says, on the second press, that they go with it
        delLabel: (armed ? (o.armNote && o.armNote(m.name) > 0 ? W('studio.press-again-n-versions-go-too', { n: o.armNote(m.name) }) : W('studio.press-again')) : W('studio.delete')), delTip: W('studio.take-it-out-of-the-hub-s-library'),
        del: function () { if (armed) { o.arm(null); o.forget(m.name, 'all'); } else o.arm(m.name); } };
    });
  };

  /* line: the session's opening line (session.opening), null when nothing is on its way in.
   * Covers the whole editor, the start sheet's presets first, until the open lands or fails. */
  S.OpeningModal = function (p) {
    if (!p.line) return null;
    return h('div', { className: 'st-modal', style: { zIndex: 70, cursor: 'progress' } },
      h('div', null,
        h('div', { className: 'st-mtitle' }, W('studio.opening-a-design')),
        h('div', { className: 'st-mbody' }, p.line),
        h('div', { className: 'st-hint' }, W('studio.a-theme-s-design-comes-with-its-art'))));
  };
  // open, line, hint, noCancel, cancelLabel, onCancel
  S.SendModal = function (p) {
    if (!p.open) return null;
    return h('div', { className: 'st-modal', style: { zIndex: 60 } },
      h('div', null,
        h('div', { className: 'st-mtitle' }, p.title || W('studio.sending-to-the-orb')),
        h('div', { className: 'st-mbody' }, p.line),
        p.hint ? h('div', { className: 'st-hint' }, p.hint) : null,
        h('div', { className: 'st-mfoot' }, h('button', { className: p.primary ? 'primary' : '', onClick: p.onCancel, disabled: !!p.noCancel }, p.cancelLabel || W('studio.cancel')))));
  };
  /* K3 (v1.9.4): the top bar's Send, on a host that sends to the owner's orbs (the site's studio).
   * It lists the orbs: with one, that orb alone (nothing to pick); with more, a checkbox each.
   * Each row says the orb's Studio Mode (where that state lives now that the site's floating chip
   * is gone), an update in progress, the newest send's state on it, and offers End session while
   * one runs. Send is the panel's primary act, Download the secondary one. Pure props:
   *   open, loading, error, orbs: [{id, name, inSession, picked, delivery: {state, words}, step: {x, n}}],
   *   toggle(id), end(id), busy, onSend, onDownload, onClose, note (why Send is off, or '') */
  S.SendPanel = function (p) {
    if (!p.open) return null;
    var orbs = list(p.orbs), multi = orbs.length > 1;
    var picked = orbs.filter(function (o) { return o.picked; }).length;
    var canSend = !p.busy && !p.loading && orbs.length > 0 && (!multi || picked > 0);
    var row = function (o) {
      var state = o.step ? W('send.panel.updating', { x: o.step.x, n: o.step.n })
        : o.inSession ? W('send.panel.in-studio-mode') : W('send.panel.not-in-studio-mode');
      var nm = o.name || W('send.panel.unnamed-orb');
      return h('div', { key: o.id, className: 'st-sp-row' },
        multi ? h('input', { type: 'checkbox', id: 'st-sp-' + o.id, checked: !!o.picked, disabled: !!p.busy, onChange: function () { p.toggle(o.id); } }) : h('span', { className: 'st-sp-one', 'aria-hidden': 'true' }),
        h('label', { className: 'st-sp-nm', htmlFor: multi ? 'st-sp-' + o.id : undefined }, nm),
        o.inSession ? h('button', { type: 'button', className: 'ui-ghost st-sm st-sp-end', disabled: !!p.busy, title: W('send.panel.end-session-on', { name: nm }), onClick: function () { p.end(o.id); } }, W('send.panel.end-session')) : h('span'),
        h('span', { className: cx('st-sp-st', o.inSession || o.step ? 'on' : '') }, h('i', { className: 'st-sp-dot', 'aria-hidden': 'true' }), state),
        o.delivery && o.delivery.words ? h('span', { className: cx('st-sp-dl', o.delivery.state) }, o.delivery.words) : null);
    };
    return h(root.React.Fragment, null,
      h('div', { className: 'st-sp-scrim', onClick: p.onClose }),
      h('div', { className: 'st-sp', role: 'dialog', 'aria-label': W('send.panel.title'),
        onKeyDown: function (e) { if (e.key === 'Escape') p.onClose(); } },
        h('div', { className: 'st-sp-head' }, h('span', null, multi ? W('send.panel.title-many') : W('send.panel.title')),
          h('button', { type: 'button', className: 'st-x', title: W('send.panel.close'), 'aria-label': W('send.panel.close'), onClick: p.onClose }, '\u00d7')),
        h('div', { className: 'st-sp-list' },
          p.loading && !orbs.length ? h('div', { className: 'st-sp-msg ui-mut' }, W('send.panel.reading-your-orbs')) : null,
          !p.loading && !orbs.length && !p.error ? h('div', { className: 'st-sp-msg ui-mut' }, W('send.panel.no-orbs')) : null,
          orbs.map(row)),
        p.error ? h('div', { className: 'st-sp-err', role: 'alert' }, p.error) : null,
        h('div', { className: 'st-sp-foot ui-mut' }, (p.note || (multi && !picked ? W('send.panel.pick-one') : W('send.panel.foot')))),
        h('div', { className: 'st-sp-acts' },
          h('button', { type: 'button', className: 'ui-ghost', onClick: p.onDownload, disabled: !!p.busy, title: W('send.panel.download-tip') }, W('send.panel.download')),
          h('button', { type: 'button', className: 'ui-primary', onClick: p.onSend, disabled: !canSend,
            title: multi ? W('send.panel.send-tip-many', { n: picked }) : W('send.panel.send-tip') }, W('send.panel.send')))));
  };
  /* the live size (theme-editor-kit-plan §8.8), said for every editor: a short form for the top
   * bar and a line for Render. z: {state 'waiting'|'baking'|'done'|'error', bytes, ms, why} */
  S.sizeWords = function (z, max) {
    var kb = function (n) { return W('studio.value-kb', { value: Math.round(n / 1024).toLocaleString('en-US') }); };
    if (z.state === 'error') return { short: W('studio.not-baked'), line: W('studio.not-baked-why', { why: z.why }), over: true };
    if (z.state !== 'done') return { short: '…', line: (z.state === 'baking' ? W('studio.baking-it-to-measure-its-size') : W('studio.measuring-its-size-when-you-pause')), over: false };
    var over = max && z.bytes > max;
    return { short: kb(z.bytes), over: !!over,
      line: (over ? W('studio.bytes-of-the-max-an-orb-takes-bytesx', { bytes: kb(z.bytes), max: kb(max), bytesx: Math.round(z.bytes / max * 100), value: (z.ms / 1000).toFixed(1) }) : W('studio.bytes-of-the-max-an-orb-takes-bytesx-2', { bytes: kb(z.bytes), max: kb(max), bytesx: Math.round(z.bytes / max * 100), value: (z.ms / 1000).toFixed(1) })) };
  };
  // open, title, body, yes, on, cancel: a question with two answers (the import's replace)
  S.Confirm = function (p) {
    if (!p.open) return null;
    return h('div', { className: 'st-modal', onClick: p.cancel },
      h('div', { onClick: function (e) { e.stopPropagation(); } },
        h('div', { className: 'st-mtitle' }, p.title),
        h('div', { className: 'st-mbody' }, p.body),
        h('div', { className: 'st-mfoot' },
          h('button', { onClick: p.cancel }, W('studio.cancel')),
          h('button', { className: 'ui-primary', onClick: p.on }, p.yes))));
  };
  // open, name, stem, note, onReplace, onCancel: the bake is held; Replace ships these bytes
  S.DupModal = function (p) {
    if (!p.open) return null;
    return h('div', { className: 'st-modal', onClick: p.onCancel },
      h('div', { onClick: function (e) { e.stopPropagation(); } },
        h('div', { className: 'st-mtitle' }, W('studio.that-name-is-already-on-the-card')),
        h('div', { className: 'st-mbody' }, W.rich('studio.a-different-theme-already-lives-under', { name: h('span', { className: 'ui-mono', style: { color: 'var(--fg)' } }, p.name),
          stem: h('span', { className: 'ui-mono' }, ' (' + (p.stem || '') + ')'), note: p.note || '' })),
        h('div', { className: 'st-hint' }, W('studio.replace-overwrites-that-theme-with')),
        h('div', { className: 'st-mfoot' },
          h('button', { onClick: p.onCancel }, W('studio.cancel')),
          h('button', { className: 'ui-primary', onClick: p.onReplace }, W('studio.replace-on-the-card')))));
  };

  /* ---- your library (l1-design §4.3, ruling 42): the modal a file row's "Your library…" button
   * opens, and the only way an editor on the site takes a picture or a sound. It lists what
   * OrbTheme.library.list() answers, kept to this row's kind and to the types this row accepts,
   * and picking one hands the row those bytes exactly as the library holds them: nothing drawn
   * smaller, nothing re-encoded, nothing stored again (§4.4). A picture's thumbnail is that same
   * fetch, so what the row shows is what picking it gives.
   * p: { open, kind: 'picture'|'sound'|'font', accept, onPick(pick), onClose(), play(pcm, name) }
   * The three words a row prints, as one place so every picker prints them alike: */
  var libSize = function (a) {
    var n = Number(a && a.size);
    if (!isFinite(n) || n < 0) return '';
    if (n < 1024) return W('studio.1-kb');
    if (n < 1048576) return W('studio.n-kb', { n: Math.round(n / 1024) });
    return W('studio.value-mb', { value: (n / 1048576).toFixed(1) });
  };
  var libDim = function (a) {
    if (!a) return '';
    if (a.kind === 'sound') return (typeof a.seconds === 'number' && isFinite(a.seconds) ? W('studio.value-s', { value: (Math.round(a.seconds * 10) / 10).toFixed(1) }) : '');
    var w = Number(a.width), h = Number(a.height);
    return w > 0 && h > 0 ? Math.round(w) + ' × ' + Math.round(h) : '';
  };
  var libUses = function (a) {
    var ds = list(a && a.designs), names = [];
    ds.forEach(function (d) { if (d && typeof d.name === 'string' && d.name && names.length < 3) names.push(d.name); });
    if (!names.length) return '';
    var more = ds.length - names.length;
    return (more > 0 ? W('studio.in-names-more', { names: names.join(', '), more: more }) : W('studio.in-names', { names: names.join(', ') }));
  };
  S.LibraryPicker = function (p) {
    var R = root.React;
    var stS = R.useState(null), st = stS[0];              // null while opening, else {assets} or {error}
    var thS = R.useState({}), thumbs = thS[0];            // sha256 → the data URL its thumbnail draws
    var msgS = R.useState(''), msg = msgS[0];             // why the last press did not land
    var asked = R.useRef({}), busy = R.useRef(false), listed = R.useRef(false), closer = R.useRef(null);
    p = p || {};
    if (!p.open) return null;
    var LB = root.OrbTheme && root.OrbTheme.library;
    var unreached = W('studio.your-library-could-not-be-reached');
    var kind = p.kind === 'sound' ? 'sound' : p.kind === 'font' ? 'font' : 'picture';
    var want = String(p.accept || '').split(',').map(function (s) { return s.trim().toLowerCase(); }).filter(Boolean);

    /* the listing, once per opening. The kit answers {ok:false, message} for every failure, so
     * the body shows a sentence the host or the kit wrote and never a stack. */
    R.useEffect(function () {
      if (listed.current) return;
      listed.current = true;
      var go = LB && typeof LB.list === 'function' ? LB.list() : null;
      var said = function (r) {
        stS[1](r && r.ok ? { assets: list(r.assets) } : { error: (r && typeof r.message === 'string' && r.message) || unreached });
      };
      if (go && typeof go.then === 'function') go.then(said, function () { said({ ok: false, message: unreached }); });
      else said({ ok: false, message: unreached });
    }, []);
    // Escape closes, the same way Cancel does, whoever has the focus
    R.useEffect(function () { closer.current = p.onClose || null; });
    R.useEffect(function () {
      if (typeof root.addEventListener !== 'function') return undefined;
      var key = function (e) { if (e && e.key === 'Escape' && closer.current) closer.current(); };
      root.addEventListener('keydown', key);
      return function () { if (typeof root.removeEventListener === 'function') root.removeEventListener('keydown', key); };
    }, []);

    var shown = st && st.assets ? st.assets.filter(function (a) {
      if (!a || a.kind !== kind) return false;
      if (!want.length) return true;
      var t = String(a.mediaType || '').toLowerCase();
      return want.some(function (w) { return w.slice(-2) === '/*' ? t.indexOf(w.slice(0, -1)) === 0 : t === w; });
    }) : null;

    /* a picture's thumbnail: fetched once per asset, because it IS the pick — the same bytes, the
     * same hash check, the same URL the row would store. Until it lands the box stays empty. */
    R.useEffect(function () {
      if (!LB || typeof LB.pick !== 'function') return undefined;
      list(shown).forEach(function (a) {
        if (!a || a.kind !== 'picture' || asked.current[a.sha256]) return;
        asked.current[a.sha256] = true;
        LB.pick(a).then(function (r) {
          if (!r || !r.ok) return;
          thS[1](function (cur) { var n = Object.assign({}, cur); n[a.sha256] = r.url; return n; });
        }, function () { /* no thumbnail: the row still says its name */ });
      });
      return undefined;
    });

    /* one press at a time: a second press while bytes are on their way is the same file asked
     * for twice, and a row is picked once. A failure leaves the modal open with its sentence. */
    var take = function (a) {
      if (busy.current) return;
      if (!LB || typeof LB.pick !== 'function') { msgS[1](unreached); return; }
      busy.current = true;
      LB.pick(a).then(function (r) {
        busy.current = false;
        if (r && r.ok) { if (p.onPick) p.onPick(r); if (p.onClose) p.onClose(); return; }
        msgS[1]((r && typeof r.message === 'string' && r.message) || unreached);
      }, function () { busy.current = false; msgS[1](unreached); });
    };
    // hearing a sound is the same fetch, read back through the baker and played by the app
    var hear = function (a) {
      if (busy.current || !p.play) return;
      var G = root.GorbBake;
      if (!LB || typeof LB.pick !== 'function' || !G || typeof G.soundRead !== 'function') { msgS[1](unreached); return; }
      busy.current = true;
      LB.pick(a).then(function (r) {
        busy.current = false;
        if (!r || !r.ok) { msgS[1]((r && typeof r.message === 'string' && r.message) || unreached); return; }
        var rd = null;
        try { rd = G.soundRead(r.url); } catch (e) { rd = null; }
        if (!rd || !rd.pcm || !rd.pcm.length) { msgS[1](W('studio.that-sound-is-not-one-the-orb-can')); return; }
        p.play(rd.pcm, r.name);
      }, function () { busy.current = false; msgS[1](unreached); });
    };
    var row = function (a, i) {
      var face = a.kind === 'sound'
        ? (p.play ? h('button', { className: 'ui-ghost st-sm st-lib-play', title: W('studio.play-it-here-first'),
            onClick: function (e) { if (e && e.stopPropagation) e.stopPropagation(); hear(a); } }, W('studio.play-2'))
          : h('span', { className: 'st-lib-th' }))
        : (thumbs[a.sha256] ? h('img', { className: 'st-lib-th', src: thumbs[a.sha256], alt: '' }) : h('span', { className: 'st-lib-th' }));
      return h('div', { key: String(a.sha256 || i), className: 'st-lib-a', role: 'button', tabIndex: 0,
        title: W('studio.use-it-as-it-is'), onClick: function () { take(a); },
        onKeyDown: function (e) { if (e && e.key === 'Enter') take(a); } },
        face, h('b', { className: 'st-lib-nm' }, String(a.name || '')),
        h('span', { className: 'st-lib-sz ui-mono' }, libSize(a)),
        h('span', { className: 'st-lib-dim ui-mono' }, libDim(a)),
        h('span', { className: 'st-lib-use' }, libUses(a)));
    };
    return h('div', { className: 'st-modal', style: { zIndex: 65 }, onClick: p.onClose },
      h('div', { className: 'st-lib', onClick: function (e) { if (e && e.stopPropagation) e.stopPropagation(); } },
        h('div', { className: 'st-mtitle' }, W('studio.your-library')),
        !st ? h('div', { className: 'st-mbody' }, W('studio.opening-your-library'))
          : st.error ? h('div', { className: 'st-mbody' }, st.error)
            : !shown.length ? h('div', { className: 'st-mbody' }, (kind === 'sound' ? W('studio.no-sounds-in-your-library-yet') : kind === 'font' ? W('studio.no-fonts-in-your-library-yet') : W('studio.no-pictures-in-your-library-yet')))
              : h('div', { className: 'st-mbody st-lib-list' }, shown.map(row)),
        st && !st.error && !shown.length ? h('div', { className: 'st-hint' }, W('studio.add-them-on-orb-studio-net-under')) : null,
        msg ? h('div', { className: 'st-hint st-warn' }, msg) : null,
        h('div', { className: 'st-mfoot' }, h('button', { onClick: p.onClose }, W('studio.cancel')))));
  };

  /* blocks: [{title, body, tip, over}] first, each a titled box (the live size, the frame rate)
   * · badge: the OrbTheme.fit verdict {text, note, tip, color, border, background} · send: {note,
   * tip, on} under a hub · save: {note, tip, on} under a hub, the one place a design is saved · copy: {note,
   * tip, on} Save as a copy beside it (v1.9.7)
   * to the library · downloads: [{label, note, title, on}] · note: a warning line */
  S.RenderPanel = function (p) {
    var b = p.badge || null;
    return h(root.React.Fragment, null,
      list(p.blocks).map(function (k, i) {
        return h('div', { key: 'b' + i, className: cx('hs-size', k.over ? 'hs-over' : ''), title: k.tip || '' }, h('b', null, k.title), k.body);
      }),
      b ? h('div', { className: 'st-badge', title: b.tip || '', style: { borderColor: b.border, background: b.background } }, h('b', { style: { color: b.color } }, b.text), h('span', null, b.note)) : null,
      p.save ? h('button', { className: 'st-big', onClick: p.save.on, title: p.save.tip || '' }, h('b', null, W('studio.save-to-library')), h('span', null, p.save.note)) : null,
      // v1.9.7: Save as a copy, its own act beside Save (a second design under a name it asks for)
      p.copy ? h('button', { className: 'st-big', onClick: p.copy.on, title: p.copy.tip || '' }, h('b', null, W('host.save-as-copy')), h('span', null, p.copy.note)) : null,
      p.send ? h('button', { className: 'st-big ui-primary', onClick: p.send.on, title: p.send.tip || '' }, h('b', null, (sendOff() ? W('studio.download-orbtheme') : W('studio.send-to-orb'))), h('span', null, p.send.note)) : null,
      list(p.downloads).map(function (d, i) { return h('button', { key: i, className: 'st-big', onClick: d.on, title: d.title || '' }, h('b', null, d.label), h('span', null, d.note)); }),
      p.note ? h('div', { className: 'st-hint ui-mono st-warn' }, p.note) : null);
  };

  /* ---- the inspector's fields (K7): a kit of row builders and the component that draws them.
   * A field is one plain object; the kit's builders are the clock editor's own, moved, with
   * the two things that were the clock's made options: where a colour's typed draft is kept
   * (scope), and which choice of a select means "follow the source" (inherit). */
  S.INKS = [['#f6f3ec', W('studio.white')], ['#1a140c', W('studio.black')], ['#c9a25a', W('studio.gold')], ['#d7dbe0', W('studio.silver')], ['#cfe8b0', W('studio.lume-green')], ['#9fd8ff', W('studio.lume-blue')], ['#c8322a', W('studio.red')], ['#ff7a1a', W('studio.orange')], ['#2b59c3', W('studio.blue')], ['#ff2bd6', W('studio.magenta')], ['#22e6ff', W('studio.cyan')], ['#b6ff2e', W('studio.acid')]];
  /* the colour picker's palettes (owner, §12.5: one picker, served by the hub, the same in
   * every editor). Classic: the inks and period colours a dial or chart is printed in; Vivid:
   * the saturated ones an OLED shows off; Any: the system picker. Which one shows is one
   * choice per browser, made on any colour row, kept for every row and every app. */
  S.PALETTES = {
    classic: S.INKS.concat([['#1d2b4a', W('studio.navy')], ['#5b6b3a', W('studio.olive')], ['#6e1f2b', W('studio.burgundy')], ['#efe6cf', W('studio.cream')], ['#5d6b78', W('studio.slate')], ['#a0703c', W('studio.bronze')]]),
    vivid: [['#ffffff', W('studio.white')], ['#ff2d2d', W('studio.red')], ['#ff8a00', W('studio.orange')], ['#ffd400', W('studio.yellow')], ['#b6ff2e', W('studio.lime')], ['#39ff14', W('studio.phosphor')],
      ['#00e5a0', W('studio.mint')], ['#22e6ff', W('studio.cyan')], ['#2f7bff', W('studio.blue')], ['#7a3cff', W('studio.violet')], ['#ff2bd6', W('studio.magenta')], ['#ff4f8b', W('studio.pink')]],
  };
  S.PALETTE_TABS = [['classic', W('studio.classic')], ['vivid', W('studio.vivid')], ['any', W('studio.any')]];
  S.PALETTE_KEY = 'orb.colour.palette';
  S.palette = (function () { try { var v = root.localStorage.getItem(S.PALETTE_KEY); return v === 'vivid' || v === 'any' ? v : 'classic'; } catch (e) { return 'classic'; } })();
  S.setPalette = function (v) { S.palette = v; try { root.localStorage.setItem(S.PALETTE_KEY, v); } catch (e) { /* this page only */ } };
  // a typed colour: #rrggbb, #rgb, or r, g, b; null when it is none of them
  S.parseColor = function (t) {
    t = String(t || '').trim().toLowerCase(); var m;
    if ((m = t.match(/^#?([0-9a-f]{6})$/))) return '#' + m[1];
    if ((m = t.match(/^#?([0-9a-f])([0-9a-f])([0-9a-f])$/))) return '#' + m[1] + m[1] + m[2] + m[2] + m[3] + m[3];
    if ((m = t.match(/^(?:rgb\s*\()?\s*(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})\s*\)?$/))) { var v = [m[1], m[2], m[3]].map(Number); if (v.every(function (x) { return x <= 255; })) return '#' + v.map(function (x) { return x.toString(16).padStart(2, '0'); }).join(''); }
    return null;
  };
  /* ---- picked pictures (ruling 35, amended by S3b): the one helper an editor calls before it
   * stores a file a user chose. The shelf keeps art as PNG, JPEG, GIF, WebP or SVG at most
   * 1024 × 1024, so a raster bigger than that is scaled down to fit here — aspect kept — and
   * an SVG is kept as the text it arrived as, never rasterised: a vector loses nothing by
   * fitting, and the device and the preview draw it at any size. A picture already inside the
   * bounds, of a type the caller is happy with, comes back byte for byte: nothing is re-encoded.
   * opts: { max = 1024, type, quality = 0.9 }; max is clamped to at most 1024 whatever is
   * passed, type 'image/png' or 'image/jpeg' forces the output of a raster (an SVG is never
   * forced to anything).
   * → Promise<{ dataUrl, type, width, height, scaled }> */
  S.FIT_MAX = 1024;
  /* fu2-1 (ruling 35, as docs/specs/fu2-svg-rules.md amends it): the SVG rules, read off a
   * parse rather than off the text. An SVG a design may hold is at most 256 KB of valid
   * UTF-8, parses as XML with nothing an HTML parser could pull back out of it, is one <svg>
   * in the SVG namespace, holds only elements the allow-list names, carries no event
   * handler, and reaches nothing outside itself but a #fragment of its own file or an
   * embedded PNG, JPEG, GIF or WebP. The rules, their order and their ids are the rules
   * file's; the sentences are the hub's (tools/orb-manager/sitelimits.go) word for word, so
   * the editor refuses a picked file before the hub refuses the same one after an import.
   * → null when the input may be kept; {ok:false, rule, message} when it may not. The input
   * is a file's bytes — a Uint8Array or an ArrayBuffer — or a string; rule 2 is about the
   * bytes, so pass the bytes whenever there are any. */
  S.SVG_MAX_BYTES = 262144;
  var svgRefusalSize = function (kb) { return 'an SVG in it is ' + kb + " KB, and a design's SVGs can be at most 256 KB"; };
  // ruling 35's rules, the hub's (sitelimits.go) and the site's (svg-art.ts) included
  var svgHolds = function (what) { return 'an SVG in it holds ' + what + ", which a design's SVGs can't (no scripts, external links or entities)"; };
  var SVG_REFUSAL_NOT_TEXT = "an SVG in it can't be read as text";
  var SVG_REFUSAL_NOT_SVG = "an image in it says it is an SVG but isn't one";
  var SVG_RULE_SENTENCE = {
    svg_not_well_formed: svgHolds('XML that does not parse'),
    svg_markup: svgHolds('a DOCTYPE, a CDATA section, a processing instruction or a comment a design\'s SVGs can\'t hold'),
    svg_element: svgHolds('an element a design\'s SVGs can\'t hold'),
    svg_foreign_element: svgHolds('an element from another namespace'),
    svg_event_attr: svgHolds('an event handler'),
    svg_link: svgHolds('an outside link'),
    svg_css: svgHolds('CSS that can reach outside the file')
  };
  // svgSvgMessage is the hub's sentence for one rule id, and the size rule's needs the weight
  var svgMessage = function (rule, kb) {
    if (rule === 'svg_too_big') return svgRefusalSize(kb);
    if (rule === 'svg_not_utf8') return SVG_REFUSAL_NOT_TEXT;
    if (rule === 'svg_root') return SVG_REFUSAL_NOT_SVG;
    return SVG_RULE_SENTENCE[rule] || '';
  };
  /* a refusal as a code too (§4.2): its message stays the hub's English sentence, which the
   * site reads with studio.js alone (no words file), and code/vars render it through the words */
  var svgRefuse = function (rule, kb) {
    return { ok: false, rule: rule, message: svgMessage(rule, kb), code: 'studio.' + rule.replace(/_/g, '-'), vars: rule === 'svg_too_big' ? { kb: kb } : {} };
  };

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var SVG_XLINK_NS = 'http://www.w3.org/1999/xlink';
  var SVG_XML_NS = 'http://www.w3.org/XML/1998/namespace';
  var SVG_XMLNS_NS = 'http://www.w3.org/2000/xmlns/';
  // rule 6: everything an editor can bake, and nothing that can fetch, animate, script or style
  var SVG_ALLOWED = Object.create(null);
  ('svg g defs symbol use path rect circle ellipse line polyline polygon text tspan textPath ' +
    'title desc metadata linearGradient radialGradient stop pattern clipPath mask marker image ' +
    'filter feBlend feColorMatrix feComponentTransfer feComposite feDiffuseLighting ' +
    'feDisplacementMap feDistantLight feDropShadow feFlood feFuncA feFuncB feFuncG feFuncR ' +
    'feGaussianBlur feMerge feMergeNode feMorphology feOffset fePointLight feSpecularLighting ' +
    'feSpotLight feTile feTurbulence switch view').split(' ').forEach(function (n) { SVG_ALLOWED[n] = true; });
  // rule 7: an editor's own namespace may wrap a save's settings, but not a real element name,
  // because an HTML parser inlining the file would ignore the prefix and see the element
  var SVG_EDITOR_NS = Object.assign(Object.create(null), {
    'http://www.inkscape.org/namespaces/inkscape': true,
    'http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd': true
  });
  var SVG_META_NS = Object.assign(Object.create(null), {
    'http://www.w3.org/1999/02/22-rdf-syntax-ns#': true,
    'http://creativecommons.org/ns#': true,
    'http://web.resource.org/cc/': true,
    'http://purl.org/dc/elements/1.1/': true
  });
  var SVG_FORBIDDEN_NAMES = Object.create(null);
  (('a abbr address animate animateColor animateMotion animateTransform area article aside audio ' +
    'b base basefont bdi bdo big blockquote body br button canvas caption center cite code col ' +
    'colgroup data datalist dd del details dfn dialog dir div dl dt em embed fieldset figcaption ' +
    'figure font footer form frame frameset h1 h2 h3 h4 h5 h6 head header hgroup hr html i iframe ' +
    'img input ins kbd label legend li link main map mark menu meta meter nav noframes noscript ' +
    'object ol optgroup option output p param picture pre progress q rp rt ruby s samp script ' +
    'section select small source span strike strong style sub summary sup table tbody td template ' +
    'textarea tfoot th thead time title tr u ul var video wbr ' +
    'svg g defs symbol use path rect circle ellipse line polyline polygon text tspan textPath ' +
    'foreignObject marker clipPath mask filter pattern image switch style cursor handler listener ' +
    'font-face font-face-uri discard mpath tref altGlyph altGlyphDef altGlyphItem').split(' ')
    ).forEach(function (n) { SVG_FORBIDDEN_NAMES[n.toLowerCase()] = true; });
  // rule 9's extra half: names a renderer reads as a reference the way it reads href, and the
  // substrings no value of any attribute may hold. The style attribute is rule 10's, not this.
  var SVG_LINK_ATTR = Object.assign(Object.create(null), { src: 1, background: 1, poster: 1, action: 1, formaction: 1, dynsrc: 1, lowsrc: 1 });
  var SVG_VALUE_OUTSIDE = ['javascript:', 'data:', 'image-set('];
  // rule 10: an escape, a comment opening, an at-rule or a tag opening hides a reference from
  // the plain url( scan, and these two are CSS's own ways of naming a picture
  var SVG_STYLE_BAD = ['\\', '/*', '@', '<', 'image-set', 'expression'];
  var svgFragRe = /^#[\p{L}_:][\p{L}\p{N}\-._:]*$/u;
  var svgDataURLRe = /^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$/;
  var svgURLRe = /url\(\s*['"]?([^'")]*)/gi;
  var svgViewBoxRe = /viewBox\s*=\s*["']\s*[-\d.eE+]+[\s,]+[-\d.eE+]+[\s,]+([-\d.eE+]+)[\s,]+([-\d.eE+])/i;

  function svgFragment(t) { return svgFragRe.test(t); }
  // the hub trims exactly these four (strings.Trim(value, " \t\r\n")), not String#trim's set
  function svgTrim(t) { return String(t).replace(/^[ \t\r\n]+|[ \t\r\n]+$/g, ''); }
  function svgRefOK(t) {
    t = svgTrim(t);
    return svgFragment(t) || svgDataURLRe.test(t.toLowerCase());
  }
  // every url( in the value counts: a filter list names several, and each is fetched
  function svgURLOutside(value) {
    svgURLRe.lastIndex = 0;
    var m;
    while ((m = svgURLRe.exec(String(value)))) {
      if (!svgFragment(String(m[1]).replace(/^\s+|\s+$/g, ''))) return true;
      if (m[0].length === 0) svgURLRe.lastIndex++;
    }
    return false;
  }
  function svgStyleOK(value) {
    var lower = String(value).toLowerCase(), i;
    for (i = 0; i < SVG_STYLE_BAD.length; i++) if (lower.indexOf(SVG_STYLE_BAD[i]) >= 0) return false;
    return !svgURLOutside(value);
  }
  function svgOutsideValue(value) {
    var lower = String(value).toLowerCase(), i;
    for (i = 0; i < SVG_VALUE_OUTSIDE.length; i++) if (lower.indexOf(SVG_VALUE_OUTSIDE[i]) >= 0) return true;
    return false;
  }

  // ---- rules 3 and 4: the walk of the raw text, the hub's svgScanMarkup point for point.
  // Nothing else settles them the same way in a browser and in Go: a CDATA section is text to
  // a DOM, a bogus declaration is a DOCTYPE to encoding/xml, and a parsererror says nothing at
  // all about which construct it was. "" is markup a design may hold.
  function svgDeclEnd(t) {
    var end = t.indexOf('>');
    if (end < 0) return -1;
    var sub = t.indexOf('[', 2);
    if (sub >= 0 && sub < end) {
      var closer = t.indexOf(']>');
      if (closer < 0) return -1;
      end = closer + 1;
    }
    return end + 1;
  }
  function svgPIName(inst) {
    var i = inst.search(/[ \t\r\n]/);
    return i < 0 ? inst : inst.slice(0, i);
  }
  function svgSpace(c) { return c === ' ' || c === '\t' || c === '\n' || c === '\r'; }
  function svgBreak(c) { return c === '<' || c === '>' || c === '/' || svgSpace(c); }
  // svgScanTag walks one start tag from its "<" past its ">", honouring quotes so that neither
  // a ">" nor a "<!" inside a value ends the tag early, and answers null for whatever a strict
  // parser stops at: no name, an attribute with no value, an unquoted value, two attributes
  // with one name, a value holding a literal "<", a tag that never closes.
  function svgScanTag(t) {
    var i = 1, n = t.length, seen = {}, name, q, e;
    while (i < n && !svgBreak(t.charAt(i))) i++;
    if (i === 1) return null;
    for (;;) {
      while (i < n && svgSpace(t.charAt(i))) i++;
      if (i >= n) return null;
      if (t.charAt(i) === '>') return i + 1;
      if (t.charAt(i) === '/') {
        if (t.charAt(i + 1) !== '>') return null;
        return i + 2;
      }
      name = i;
      while (name < n && !svgBreak(t.charAt(name)) && t.charAt(name) !== '=') name++;
      if (name === i) return null;
      var attrName = t.slice(i, name).toLowerCase();
      i = name;
      while (i < n && svgSpace(t.charAt(i))) i++;
      if (i >= n || t.charAt(i) !== '=') return null;
      i++;
      while (i < n && svgSpace(t.charAt(i))) i++;
      if (i >= n) return null;
      q = t.charAt(i);
      if (q !== '"' && q !== "'") return null;             // an unquoted value is not XML
      e = t.indexOf(q, i + 1);
      if (e < 0) return null;
      if (t.slice(i + 1, e).indexOf('<') >= 0) return null; // a literal < has to be &lt;
      if (seen[attrName]) return null;                       // one attribute, twice
      seen[attrName] = true;
      i = e + 1;
      if (i < n && !svgSpace(t.charAt(i)) && t.charAt(i) !== '>' && t.charAt(i) !== '/') return null;
    }
  }

  function svgScanMarkup(text) {
    var markup = '', i = text.charAt(0) === '\ufeff' ? 1 : 0, n = text.length, end, body;
    while (i < n) {
      var lt = text.indexOf('<', i);
      if (lt < 0) break;
      i = lt;
      body = text.slice(i);
      if (body.indexOf('<!--') === 0) {
        end = text.indexOf('-->', i + 4);
        if (end < 0 || text.slice(i + 4, end).indexOf('--') >= 0) return 'svg_not_well_formed';
        if (/[<>]/.test(text.slice(i + 4, end))) markup = 'svg_markup';
        i = end + 3;
      } else if (body.indexOf('<![CDATA[') === 0) {
        end = text.indexOf(']]>', i + 9);
        if (end < 0) return 'svg_not_well_formed';
        markup = 'svg_markup';
        i = end + 3;
      } else if (body.indexOf('<!DOCTYPE') === 0) {
        end = svgDeclEnd(body);
        if (end < 0) return 'svg_not_well_formed';
        markup = 'svg_markup';
        i += end;
      } else if (body.indexOf('<!') === 0) {
        return 'svg_not_well_formed';                        // no other <! is a declaration
      } else if (body.indexOf('<?') === 0) {
        end = text.indexOf('?>', i + 2);
        if (end < 0) return 'svg_not_well_formed';
        if (svgPIName(text.slice(i + 2, end)) !== 'xml' || i > (text.charAt(0) === '\ufeff' ? 1 : 0)) markup = 'svg_markup';
        i = end + 2;
      } else if (body.indexOf('</') === 0) {
        end = text.indexOf('>', i);
        if (end < 0) return 'svg_not_well_formed';
        i = end + 1;
      } else {
        end = svgScanTag(body);
        if (end === null) return 'svg_not_well_formed';
        i += end;
      }
    }
    return markup;
  }

  // ---- rules 5 to 10, off the parse. The document already answered rules 3 and 4: a
  // parsererror, or a DOM that cannot be the tree the text describes, is rule 3, and every
  // construct rule 4 names was refused before the text was handed to the parser.
  function svgWalk(doc) {
    var found = { svg_element: false, svg_foreign_element: false, svg_event_attr: false, svg_link: false, svg_css: false };
    var root = doc.documentElement;
    if (!root || root.nodeType !== 1 || root.namespaceURI !== SVG_NS || root.localName !== 'svg') return 'svg_root';
    var stack = [[root, false]];
    while (stack.length) {
      var at = stack.shift(), el = at[0], inMeta = at[1], i, a, name, space, value, u;
      for (i = 0; i < el.childNodes.length; i++) {
        var kid = el.childNodes.item(i);
        if (kid.nodeType === 1) stack.push([kid, inMeta || (el.namespaceURI === SVG_NS && el.localName === 'metadata')]);
      }
      // the hub's encoding/xml hands back an undeclared prefix where a namespace URI belongs,
      // so it reads any namespace with no ":" in it as undeclared: rule 3, the same here
      if (el.namespaceURI && el.namespaceURI.indexOf(':') < 0) return 'svg_not_well_formed';
      if (el.namespaceURI === SVG_NS) {
        if (!SVG_ALLOWED[el.localName]) found.svg_element = true;
      } else if (SVG_EDITOR_NS[el.namespaceURI] || (inMeta && SVG_META_NS[el.namespaceURI])) {
        if (SVG_FORBIDDEN_NAMES[String(el.localName).toLowerCase()]) found.svg_foreign_element = true;
      } else {
        found.svg_foreign_element = true;
      }
      for (i = 0; i < el.attributes.length; i++) {
        a = el.attributes.item(i);
        name = String(a.localName || a.name).toLowerCase();
        space = a.namespaceURI || '';
        value = String(a.value);
        if (name.indexOf('on') === 0) { found.svg_event_attr = true; continue; }   // rule 8 asks first
        if (space && space.indexOf(':') < 0) return 'svg_not_well_formed';
        if (a.prefix && space === null) return 'svg_not_well_formed';
        if (a.prefix === 'xmlns' || name === 'xmlns' || space === SVG_XMLNS_NS) continue;
        if (name === 'base' && space === SVG_XML_NS) { found.svg_link = true; continue; }
        if (name === 'href' && (space === '' || space === SVG_XLINK_NS)) {
          if (!svgRefOK(value)) found.svg_link = true;
          continue;
        }
        if (name === 'style' && space === '') {
          if (!svgStyleOK(value)) found.svg_css = true;
          continue;
        }
        // presentation attributes are parsed as CSS: an escape or a comment opening is rule 10
        if (value.indexOf('\\') >= 0 || value.indexOf('/*') >= 0) found.svg_css = true;
        if (SVG_LINK_ATTR[name] || svgOutsideValue(value)) { found.svg_link = true; continue; }
        if (svgURLOutside(value)) found.svg_link = true;
      }
    }
    var rule = '';
    ['svg_element', 'svg_foreign_element', 'svg_event_attr', 'svg_link', 'svg_css'].forEach(function (r) {
      if (!rule && found[r]) rule = r;
    });
    return rule;
  }
  // svgBytes is the input as bytes: the file's own, or the string encoded, so that rule 1 and
  // rule 2 are always weighed on the same thing the hub weighs.
  function svgBytes(input) {
    if (input == null) return new Uint8Array(0);
    if (input instanceof Uint8Array) return input;
    if (input instanceof ArrayBuffer) return new Uint8Array(input);
    if (input.buffer instanceof ArrayBuffer) return new Uint8Array(input.buffer, input.byteOffset || 0, input.byteLength);
    return new TextEncoder().encode(String(input));
  }
  // svgText is rule 2's answer and the text to parse: null when the bytes are not UTF-8 at
  // all, or hold a NUL, which no XML document holds.
  function svgText(bytes) {
    var text;
    try {
      text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    } catch (e) {
      return null;
    }
    for (var i = 0; i < bytes.length; i++) if (bytes[i] === 0) return null;
    return text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;   // a leading BOM is allowed
  }

  S.checkSvg = function (input) {
    var bytes = svgBytes(input);
    if (bytes.length > S.SVG_MAX_BYTES) return svgRefuse('svg_too_big', Math.ceil(bytes.length / 1024));
    var text = svgText(bytes);
    if (text === null) return svgRefuse('svg_not_utf8');
    var rule = svgScanMarkup(text);
    if (!rule) {
      // node runs the studio's selftests without an XML parser of its own; a checker that
      // could not parse would have to say "kept", and a file it never looked at is no reason
      // to say that. The browser suites are where rules 3 to 10 are settled.
      if (typeof DOMParser === 'undefined') throw new Error('this host has no XML parser: checkSvg needs a browser');
      var doc = new DOMParser().parseFromString(text, 'application/xml');
      rule = (doc.getElementsByTagName('parsererror').length || !doc.documentElement)
        ? 'svg_not_well_formed' : svgWalk(doc);
    }
    return rule ? svgRefuse(rule) : null;
  };
  S.fitPicture = function (file, opts) {
    opts = opts || {};
    var max = Math.min(S.FIT_MAX, Math.max(1, +opts.max > 0 ? +opts.max : S.FIT_MAX));
    var want = opts.type ? String(opts.type).toLowerCase() : '';
    var quality = opts.quality == null ? 0.9 : +opts.quality;
    var src = String((file && file.type) || '').toLowerCase();
    return new Promise(function (ok, bad) {
      var noPicture = function () {
        /* l1-hub 5, contract 3: a format refusal names the formats, and the dimension bound the
         * fit works to, in the sentence that refuses the file. */
        bad(refusal('studio.not-a-picture', { max: S.FIT_MAX }, 'That file is not a picture this browser can read: a picture must be '
          + 'PNG, JPEG, GIF, WebP or SVG that this browser can decode, at most '
          + S.FIT_MAX + ' \u00d7 ' + S.FIT_MAX + ' px (a bigger raster is scaled to fit)'));
      };
      if (!file || typeof FileReader === 'undefined' || !root.document) { noPicture(); return; }
      // fu2-2 (ruling 35, as amended): under 10 bytes no raster can state a size, so a
      // file that short is refused here, before it is read — a truncated download
      // cannot reach the canvas. The hub's artRefusal says the same of its bytes.
      if (!(Number(file.size) >= 10)) { noPicture(); return; }
      var rd = new FileReader();
      rd.onerror = noPicture;
      rd.onload = function () {
        var url = String(rd.result);
        var svg = src === 'image/svg+xml' || /^data:image\/svg/i.test(url);
        var im = new Image();
        im.onerror = noPicture;
        im.onload = function () {
          var w = im.naturalWidth || im.width || 0, h = im.naturalHeight || im.height || 0;
          if (svg) {
            // fu2-1: an SVG is kept as the bytes it came in, so the check is on the bytes —
            // rule 2 is about them — and no canvas is opened. A file the rules refuse is
            // refused here, before its bytes ever reach a design, with the hub's own sentence.
            var rd2 = new FileReader();
            rd2.onerror = noPicture;
            rd2.onload = function () {
              var refusal = S.checkSvg(new Uint8Array(rd2.result));
              if (refusal) { bad(new Error(refusal.message)); return; }
              if (!(w > 0 && h > 0)) {
                // a viewBox-only SVG has no intrinsic size: the box it names is its size, and
                // a file naming no box takes the box it was asked to fit
                var vb = svgViewBoxRe.exec(svgText(new Uint8Array(rd2.result)));
                if (vb) { w = Math.round(+vb[1]) || 0; h = Math.round(+vb[2]) || 0; }
                if (!(w > 0 && h > 0)) { w = max; h = max; }
              }
              ok({ dataUrl: url, type: 'image/svg+xml', width: w, height: h, scaled: false });
            };
            rd2.readAsArrayBuffer(file);
            return;
          }
          if (!(w > 0 && h > 0)) { noPicture(); return; }
          var kept = ['image/png', 'image/jpeg', 'image/gif', 'image/webp'];
          if (kept.indexOf(src) >= 0 && w <= max && h <= max && (!want || want === src)) {
            ok({ dataUrl: url, type: src, width: w, height: h, scaled: false }); return;
          }
          // a raster is only ever scaled down
          var long = Math.max(w, h);
          var k = Math.min(1, max / long);
          if (!isFinite(k) || k <= 0) k = 1;
          var cw = Math.max(1, Math.round(w * k)), ch = Math.max(1, Math.round(h * k));
          var out = want || (src === 'image/jpeg' ? 'image/jpeg' : 'image/png');
          var c = root.document.createElement('canvas');
          c.width = cw; c.height = ch;
          try {
            c.getContext('2d').drawImage(im, 0, 0, cw, ch);
            ok({ dataUrl: c.toDataURL(out, out === 'image/jpeg' ? quality : undefined), type: out, width: cw, height: ch, scaled: true });
          } catch (e) { noPicture(); }   // a source that taints or will not paint is not a picture
        };
        im.src = url;
      };
      rd.readAsDataURL(file);
    });
  };

  /* ---- picked sounds (L1, ruling 42, as l1-design §3.2 and §4.3 write it): the one helper a page
   * calls with a sound its owner chose, the way fitPicture is the one for a picture. The orb plays
   * exactly one kind of file — 22,050 Hz mono, encoded once by the baker — so a WAV that already is
   * that file comes back byte for byte: re-encoding a sound the orb can already play only loses
   * something. Anything else the browser can decode becomes that file, downmixed to mono and
   * resampled by an OfflineAudioContext and written by GorbBake.soundFile — one encoder, the same
   * one a design's chime goes through. Nothing here refuses a length or a weight: the site's shared
   * check judges those, in its own sentences (l1-design §3.2), and a page that guessed first would
   * only disagree with it. The editors' own upload paths do their own work still: this is the
   * helper for a file that is on its way to the library rather than into one design.
   * → Promise<{ dataUrl, seconds, samples, converted }> */
  var b64of = function (bytes) {              // chunked: a megabyte in one apply is a stack overflow
    var s = '', CH = 32768;
    for (var i = 0; i < bytes.length; i += CH) s += String.fromCharCode.apply(null, bytes.subarray(i, i + CH));
    return btoa(s);
  };
  S.fitSound = async function (file) {
    var G = root.GorbBake, SR = (G && G.SOUND_RATE) || 22050;
    /* Every refusal here names what a sound has to be (l1-hub 5, contract 3): the formats a
     * browser can decode, the one rate the orb plays, and the length the owner set on 2026-11-17.
     * The bound is read off the baker, whose SOUND_MAX_S is the one place it is written. */
    var MAX_S = ((G && G.SOUND_MAX_S) || 60).toFixed(1);
    var MUST = 'a sound must be audio the browser can decode (WAV, MP3, OGG \u2026), at most '
      + MAX_S + ' s once converted';
    var noSound = function () {
      return refusal('studio.not-a-sound', { max: MAX_S }, 'That file is not a sound this browser can read: ' + MUST);
    };
    if (!file || typeof FileReader === 'undefined' || !G || !G.soundRead || !G.soundFile) throw noSound();
    var bytes = await new Promise(function (ok, bad) {
      var rd = new FileReader();
      rd.onerror = function () { bad(noSound()); };
      rd.onload = function () { ok(new Uint8Array(rd.result)); };
      rd.readAsArrayBuffer(file);
    });
    if (!bytes || bytes.length < 12) throw noSound();   // no header in it: no orb can play it
    // the owner's ruling of 2026-11-23: an MPEG-4 audio file (m4a) is not taken, judged by its
    // bytes alone — `ftyp` at byte 4 — whatever the file's name or type says
    if (G.soundIsMp4 && G.soundIsMp4(bytes)) throw refusal('studio.not-m4a', {}, 'That file is an MPEG-4 audio file (m4a), which is not taken: use a WAV or an MP3');
    var asIs = 'data:audio/wav;base64,' + b64of(bytes), rd = null;
    try { rd = G.soundRead(asIs); } catch (e) { rd = null; }
    if (rd && rd.pcm && rd.pcm.length)
      return { dataUrl: asIs, seconds: rd.pcm.length / SR, samples: rd.pcm.length, converted: false };
    var OC = root.OfflineAudioContext;
    if (!OC) throw noSound();
    // decoding runs on an OfflineAudioContext too: one that cannot open is a browser that
    // cannot read the file either, and the one-file rule keeps the sentence. Offline means no
    // sound device is ever asked for, which is also what a headless check needs.
    var da = null, dec = null;
    try { da = new OC(1, 1, SR); } catch (e) { da = null; }
    if (!da) throw noSound();
    try {
      // decodeAudioData takes the buffer away, so it gets a copy of these bytes
      dec = await da.decodeAudioData(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
    } catch (e) { dec = null; }
    try { await da.close(); } catch (e) { /* the decode ended it */ }   // one context in, one context out
    if (!dec || !dec.length || !(dec.duration > 0)) throw noSound();
    var n = Math.max(1, Math.ceil(dec.duration * SR)), off = new OC(1, n, SR), ren = null;
    try {
      var src = off.createBufferSource();
      src.buffer = dec; src.connect(off.destination); src.start();
      ren = await off.startRendering();
    } catch (e) { ren = null; }
    try { if (off.close) await off.close(); } catch (e) { /* rendering ended it */ }
    if (!ren || !ren.length) throw noSound();
    var ch = ren.getChannelData(0), pcm = new Int16Array(ren.length);
    for (var i = 0; i < ren.length; i++) {
      var v = ch[i];
      v = v !== v ? 0 : v < -1 ? -1 : v > 1 ? 1 : v;   // the clamp, then the scale the baker expects
      pcm[i] = Math.round(v * 32767);
    }
    if (pcm.length < 2) throw noSound();
    var w = null;
    try { w = G.soundFile(pcm); } catch (e) { w = null; }
    if (!w || !w.url) throw noSound();
    return { dataUrl: w.url, seconds: pcm.length / SR, samples: pcm.length, converted: true };
  };

  /* o: drafts (an object the app keeps, so a half-typed hex survives a render), refresh() (redraw
   * after a draft changes), scope() (the draft key's prefix, e.g. the selected part), inherit:
   * [{v, src}] (a select's option whose value or k is one of v is "follow src"; first rule first;
   * {re, src} matches the option's label instead, for an app not yet in words) */
  S.fieldKit = function (o) {
    o = o || {};
    var drafts = o.drafts || {}, refresh = o.refresh || function () {}, scopeOf = o.scope || function () { return ''; };
    // Your colours (clock-yes-items-design §5): the host's palette, {on, slots, linked(addr),
    // link(addr, i), unlink(addr), edit()}; off (or none) draws today's picker
    var P = o.palette && o.palette.on ? o.palette : null;
    var inherit = o.inherit || [{ re: /^Default\b/, src: 'the defaults' }];
    var on = function (b) { return { cls: b ? 'on' : '', bg: b ? 'var(--prim)' : 'var(--raise)', bd: b ? 'var(--prim)' : 'var(--line-2)', fg: b ? 'var(--prim-fg)' : 'var(--fg)' }; };
    var mark = function (list, v) { return list.map(function (x) { return Object.assign({}, x, { sel: String(x.v) === String(v) }); }); };
    /* a builder's label is a string (as every app passed until words) or a label object from
     * W.label: the field then carries its key, the text, the hint as its tip, the engine tag */
    var mk = function (f) {
      var L = labelOf(f.label), lab = f.label && typeof f.label === 'object' ? { key: L.key, label: L.text, tag: L.tag } : {};
      if (L.key && L.hint && f.tip == null) lab.tip = L.hint;
      return Object.assign({ label: '', key: '', tag: '', isHead: false, isRow: true, isRange: false, isSelect: false, isChips: false, isNote: false, isColor: false, isText: false, isFile: false, min: 0, max: 1, step: 1, value: '', on: null, opts: [], valText: '', note: '', anchor: null,
        hasLink: false, linkText: '', linkTip: '', linkFg: '', linkCursor: 'default', relink: null }, f, lab);
    };
    /* D43 §2.3: a property that can follow a source says which it is doing. Linked: it follows,
     * and changing it here unlinks it. Overridden: one click re-links it. */
    var linkOf = function (opts, value, onv) {
      var inh = null, src = '';
      /* a rule names the option it follows by value ({v: [...]}, matched against the option's v
       * or k), so rewording an option never breaks a link; a rule with only `re` (the apps that
       * have not had their words pass) still matches the label text */
      var hit = function (rule, x) {
        if (rule.k != null) return x.k != null && [].concat(rule.k).map(String).indexOf(String(x.k)) >= 0;   // the option's key alone
        if (rule.v != null) {
          var vs = [].concat(rule.v).map(String);
          return (x.v != null && vs.indexOf(String(x.v)) >= 0) || (x.k != null && vs.indexOf(String(x.k)) >= 0);
        }
        return !!rule.re && rule.re.test(String(labelOf(x.label).text || ''));
      };
      for (var i = 0; i < inherit.length && !inh; i++) {
        inh = opts.find(function (x) { return hit(inherit[i], x); }) || null;
        if (inh) src = inherit[i].src;
      }
      if (!inh) return {};
      var linked = String(value) === String(inh.v);
      return { hasLink: true, linkText: (linked ? W('studio.src', { src: src }) : W('studio.re-link')), linkFg: linked ? 'var(--mut)' : 'var(--accent-ink)', linkCursor: linked ? 'default' : 'pointer',
        linkTip: (linked ? W('studio.follows-src-choose-another-value-to', { src: src }) : W('studio.set-here-not-from-src-click-to', { src: src })),
        relink: linked ? function () {} : function () { onv(inh.v); } };
    };
    // anchor: the pane's scroll destination for a selection
    // fold: {open, toggle} makes the section collapsible; a closed one hides its rows
    var H = function (label, anchor, fold) { return mk({ label: label, isHead: true, isRow: false, anchor: anchor, fold: fold || null }); };
    // a slider snaps to 0 within 1.5% of its span and, on a fine one, to a whole number within 0.6%
    var snapV = function (v, min, max, step) {
      var sp = Math.abs(max - min) || 1;
      if (min <= 0 && max >= 0 && Math.abs(v) <= sp * 0.015) return 0;
      if (step < 1 && sp > 2 && Math.abs(v - Math.round(v)) <= sp * 0.006) return Math.round(v);
      return v;
    };
    var Rg = function (label, value, min, max, step, onv, valText) {
      return mk({ label: label, isRange: true, min: min, max: max, step: step, value: value, valText: valText,
        on: function (e) { onv(snapV(+e.target.value, min, max, step)); },
        onNum: function (e) { var v = e.target.value; if (v === '' || !isFinite(+v)) return; onv(Math.max(min, Math.min(max, +v))); } });
    };
    /* a choice whose options carry pictures (draw: a ref callback that paints the option's
     * thumbnail canvas) is drawn as tiles, the prototype's Look (clock-bench-phase1 §5.1) */
    var pics = function (opts) { return opts.some(function (x) { return x && typeof x.draw === 'function'; }); };
    var Sl = function (label, value, opts, onv) { return mk(Object.assign({ label: label, isSelect: true, pics: pics(opts), value: value, opts: mark(opts, value), on: function (e) { onv(e.target.value); } }, linkOf(opts, value, onv))); };
    // a choice: pills for up to three, a dropdown past that (four pills wrap into a ragged row)
    var Ch = function (label, value, opts, onv) {
      // each option keeps its pick, as a pill's has, so code that drives the panel reads it alike
      var picks = opts.map(function (x) { return Object.assign({}, x, { pick: function () { onv(x.v); } }); });
      if (opts.length > 3) return mk({ label: label, isSelect: true, pics: pics(opts), value: value == null ? '' : value,
        opts: mark(String(value) === '' || !opts.some(function (x) { return String(x.v) === String(value); }) ? [{ v: '', label: '—' }].concat(picks) : picks, value),
        on: function (e) { if (e.target.value !== '') onv(e.target.value); } });
      return mk({ label: label, isChips: true, opts: opts.map(function (x) { return Object.assign({}, on(String(x.v) === String(value)), { label: x.label, pick: function () { onv(x.v); } }); }) });
    };
    var Nt = function (label, note) { return mk({ label: label, isNote: true, note: note }); };
    // swatches: [{k, label, bg}]; extra: leading options; vOf(option): the value an extra option
    // stands for, which the inherit link reads (default: its v, else its label)
    var Sw = function (label, value, swatches, onv, extra, vOf) {
      var named = swatches.find(function (w) { return w.k === value; });
      return mk(Object.assign({ label: label, isSwatch: true, valText: named ? named.label : '',
        opts: (extra || []).concat(swatches.map(function (w) { return { label: w.label, text: '', bg: w.bg, bd: w.k === value ? 'var(--fg)' : 'var(--line-2)', pick: function () { onv(w.k); } }; })) },
        linkOf((extra || []).map(function (x) { return { v: vOf ? vOf(x) : x.v != null ? x.v : x.label, k: x.k, label: x.label }; }), value, onv)));
    };
    var hexRGB = function (v) { var n = parseInt(v.slice(1), 16); return (n >> 16) + ', ' + ((n >> 8) & 255) + ', ' + (n & 255); };
    /* a colour: the preset's own, a palette (Classic, Vivid, or Any's picker), and a hex box
     * that keeps a half-typed draft per (scope, label). X: {none: offer None, noAuto: no Auto,
     * preset: the value the design's preset gives this colour, offered first, addr: the field's
     * address (§5), which Your colours links by: picking a slot writes its hex and links the
     * field; any other edit here unlinks it} */
    var Co = function (label, value, onvRaw, autoText, scope, X) {
      X = X || {};
      var addr = typeof X.addr === 'string' && X.addr ? X.addr : '', li = P && addr ? P.linked(addr) : -1;
      var onv = function (v) { if (li >= 0) P.unlink(addr); onvRaw(v); };
      var key = (scope || scopeOf()) + ':' + (labelOf(label).key || labelOf(label).text), hex = value && /^#[0-9a-f]{6}$/i.test(value) ? value : null, dr = drafts[key];
      var pal = S.palette, ink = pal === 'any' ? [] : S.PALETTES[pal] || S.INKS, pre = X.preset && /^#[0-9a-f]{6}$/i.test(X.preset) ? X.preset : null;
      var same = function (a, b) { return !!a && !!b && String(a).toLowerCase() === String(b).toLowerCase(); };
      return mk({ label: label, isColor: true, value: hex || '#ffffff', on: function (e) { delete drafts[key]; onv(e.target.value); },
        picker: pal === 'any',
        palTabs: S.PALETTE_TABS.map(function (t) { return { label: t[1], on: t[0] === pal, pick: function () { S.setPalette(t[0]); refresh(); } }; }),
        hexText: dr != null ? dr : hex || '', hexTitle: (hex ? W('studio.rgb-hexrgb', { hexrgb: hexRGB(hex) }) : W('studio.type-a-hex-code-or-r-g-b')),
        onHex: function (e) { var v = e.target.value, p = S.parseColor(v); if (p) { delete drafts[key]; onv(p); } else { drafts[key] = v; refresh(); } },
        onHexBlur: function () { if (drafts[key] != null) { delete drafts[key]; refresh(); } },
        valText: value === 'none' ? W('studio.none') : !value || value === 'auto' ? (X.noAuto ? W('studio.none') : autoText || W('studio.auto')) : value,
        pre: pre ? { label: W('studio.back-to-the-preset-s-pre', { pre: pre }), text: 'P', cls: 'st-sw-pre', bg: pre, bd: same(pre, value) ? 'var(--fg)' : 'var(--line-2)', pick: function () { delete drafts[key]; onv(pre); } } : null,
        cur: { label: W('studio.choose-a-colour'), text: value === 'none' ? '∅' : !hex ? 'A' : '', cls: 'st-sw-cur', bg: hex || 'var(--raise)', bd: 'var(--mut)' },
        opts: [].concat(X.none ? [{ label: W('studio.none'), text: '∅', bg: 'var(--raise)', bd: value === 'none' ? 'var(--fg)' : 'var(--line-2)', pick: function () { onv('none'); } }] : [])
          .concat(X.noAuto ? [] : [{ label: autoText || W('studio.auto'), text: 'A', bg: 'var(--raise)', bd: !value || value === 'auto' ? 'var(--fg)' : 'var(--line-2)', pick: function () { onv('auto'); } }])
          .concat(ink.map(function (c) { return { label: c[1], text: '', bg: c[0], bd: same(c[0], value) ? 'var(--fg)' : 'var(--line-2)', pick: function () { onv(c[0]); } }; })),
        addr: addr, lead: (X.none ? 1 : 0) + (X.noAuto ? 0 : 1),
        yours: P && addr ? { edit: P.edit, follows: li >= 0 && P.slots[li] ? (P.slots[li].name || P.slots[li].hex) : '',
          slots: P.slots.map(function (x, i) {
            return { label: (i === li ? W('studio.name-this-follows-it', { name: x.name || x.hex }) : W('studio.name-pick-to-follow-it', { name: x.name || x.hex })), text: i === li ? '•' : '', cls: 'st-sw-yours', bg: x.hex,
              bd: i === li ? 'var(--fg)' : 'var(--line-2)', pick: function () { delete drafts[key]; onvRaw(x.hex); P.link(addr, i); } };
          }) } : null });
    };
    // a sample: `text` as it will read, style {color, background, fontFamily, fontSize, border}
    var Sa = function (label, text, style, note) { return mk({ label: label, isSample: true, value: text, style: style || {}, valText: note || '' }); };
    var Tx = function (label, value, onv) { return mk({ label: label, isText: true, value: value == null ? '' : String(value), on: function (e) { onv(e.target.value); } }); };
    /* a picked file (l1-design §4.3): the row every editor's picture and sound picker stands on.
     * `lib` is how the owner's own library reaches it — a function (pick) or { pick: fn, play: fn }
     * — and `kind` is what the row holds, read off the accept list, so the picker can offer only
     * the assets this slot can hold. FieldRow draws the file input only when the host lets an
     * editor take a file and the library button only when the host offers the library and `lib`
     * is given: under the site a row with a library is a button, and a row with neither says its
     * value and offers nothing. */
    var Fi = function (label, onv, valText, accept, lib) {
      var ac = accept || 'image/png,image/svg+xml,image/jpeg,image/webp';
      return mk({ label: label, isFile: true, on: onv, valText: valText || '', accept: ac, lib: lib || null,
        kind: String(ac).indexOf('audio/') >= 0 ? 'sound' : String(ac).indexOf('font/') >= 0 ? 'font' : 'picture' });
    };
    // a canvas the app draws into (a ref callback): a thumbnail to click or drag on
    var Cv = function (label, ref, size, css, onDown, onMove, tip) { return mk({ label: label, isCanvas: true, ref: ref, w: size, h: size, css: css || size, onDown: onDown, onMove: onMove, tip: tip || '' }); };
    // a reading: a value the author watches (a rate, a fit, a cost), always printed; its why rides as the hover
    // isRead (v1.9.5): a reading, not a control: a depth's count leaves it out
    var Rd = function (label, value, why) { return mk({ label: label, valText: value == null ? '' : String(value), tip: why || '', isRead: true }); };
    // a run of rows folded to its first `keep`, with a More / Less chip; open and toggle are the app's
    var fold = function (rows, keep, open, toggle) {
      if (rows.length <= keep) return rows;
      var hid = rows.length - keep;
      var chip = Object.assign({}, rows[0], { key: '', tag: '', label: '', valText: '', isHead: false, isRow: true, anchor: null, isRange: false, isSelect: false, isSwatch: false, isColor: false, isText: false, isFile: false, isNote: false, hasLink: false, isChips: true,
        opts: [{ label: (open ? W('studio.less') : W('studio.more-hid', { hid: hid })), bg: 'var(--raise)', bd: 'var(--line-2)', fg: 'var(--mut)', pick: toggle }] });
      return (open ? rows : rows.slice(0, keep)).concat([chip]);
    };
    return { on: on, mark: mark, mk: mk, linkOf: linkOf, H: H, snapV: snapV, Rg: Rg, Sl: Sl, Ch: Ch, Nt: Nt, Sw: Sw, Co: Co, Sa: Sa, Tx: Tx, Fi: Fi, Cv: Cv, Rd: Rd, fold: fold };
  };

  // one field row: its label (with the inherit link), its control, and its value
  function FieldRow(p) {
    var openS = root.React.useState(false), open = openS[0];
    var libS = root.React.useState(false), libOpen = libS[0];        // this row's own library picker
    var lib = p.f && p.f.isFile && p.f.lib ? (typeof p.f.lib === 'function' ? { pick: p.f.lib } : p.f.lib) : null;
    var showLib = !!(lib && hostLibrary());
    var f = p.f, sw = function (x, i) { return h('button', { key: i, className: cx('st-sw', x.cls), onClick: x.pick, title: x.label, style: { background: x.bg, borderColor: x.bd } }, x.text); };
    /* a slider's reading: the number box already says the number (in px, degrees, a multiple
     * or a percentage of it), so only words ride, under the slider; nothing repeats it in a
     * column of its own, and every slider in a pane is the same width */
    var said = String(f.valText == null ? '' : f.valText), bare = said.replace(/\s*(px|°|×|x)$/, '');
    var pct = /^-?[\d.]+\s*%$/.test(said) && Math.abs(parseFloat(said) / 100 - +f.value) < 0.006;
    var echo = f.isRange && (said === '' || pct || (isFinite(+bare) && Math.abs(+bare - +f.value) < 1e-9));
    var capUnder = f.isRange && !echo ? said : '';
    var ctl =
      f.isRange ? h('div', { className: 'st-rng' }, h('input', { type: 'range', min: f.min, max: f.max, step: f.step, value: f.value, onChange: f.on }),
        h('input', { className: 'st-num', type: 'number', min: f.min, max: f.max, step: f.step, value: f.value, onChange: f.onNum, title: (said ? W('studio.said-type-an-exact-value', { said: said }) : W('studio.type-an-exact-value')) }))
      : f.isSelect && f.pics ? h('div', { className: 'st-tiles', role: 'group', 'aria-label': f.label }, list(f.opts).filter(function (x) { return x.v !== ''; }).map(function (x, i) {
          // a tile per option: its picture (or its first letter, for one with none) and its name
          return h('button', { key: String(x.v) + i, type: 'button', className: cx('st-tile', x.sel ? 'on' : ''), 'aria-pressed': x.sel ? 'true' : 'false', title: x.label,
            onClick: function () { f.on({ target: { value: String(x.v) } }); } },
            x.draw ? h('canvas', { ref: x.draw, width: 96, height: 96, 'aria-hidden': 'true' }) : h('span', { className: 'st-tile-x', 'aria-hidden': 'true' }, String(x.label || '').charAt(0)),
            h('span', null, x.label));
        }))
      : f.isSelect ? h('select', { onChange: f.on, value: String(f.value) }, list(f.opts).map(function (x, i) { return h('option', { key: i, value: x.v }, x.label); }))
      : f.isChips ? h('div', { className: 'ui-chips st-pills' }, list(f.opts).map(function (x, i) { return h('button', { key: i, onClick: x.pick, style: { background: x.bg, borderColor: x.bd, color: x.fg } }, x.label); }))
      : f.isSwatch ? h('div', { className: 'ui-chips' }, list(f.opts).map(sw))
      : f.isColor && f.cur ? h('div', null,
          // the hub's one colour picker (§12.5): the preset's colour, this one (it opens the
          // palette), the hex; under it the palette: Classic, Vivid or Any's system picker
          h('div', { className: 'ui-chips', style: { alignItems: 'center', flexWrap: 'nowrap' } },
            f.pre ? sw(f.pre, 'pre') : null,
            h('button', { className: cx('st-sw', f.cur.cls, open ? 'on' : ''), onClick: function () { openS[1](!open); }, title: open ? W('studio.close-the-palette') : f.cur.label, style: { background: f.cur.bg, borderColor: f.cur.bd } }, f.cur.text),
            h('input', { type: 'text', value: f.hexText, onChange: f.onHex, onBlur: f.onHexBlur, placeholder: '#rrggbb', title: f.hexTitle, style: { flex: '1 1 80px', fontFamily: 'var(--mono)' } }),
            h('button', { className: 'ui-ghost st-pal-tog', onClick: function () { openS[1](!open); }, title: (open ? W('studio.close-the-palette') : W('studio.open-the-palette')) }, open ? '▴' : '▾')),
          open ? h('div', { className: 'st-pal-box' },
            // Your colours on (§5): None and Auto stay first, then Your colours, then the palette
            f.yours && f.lead ? h('div', { className: 'ui-chips', style: { alignItems: 'center' } }, list(f.opts).slice(0, f.lead).map(sw)) : null,
            f.yours ? h('div', { className: 'st-yours' }, h('span', { className: 'ui-label' }, W('studio.your-colours')),
              h('div', { className: 'ui-chips', style: { alignItems: 'center' } }, list(f.yours.slots).map(sw),
                h('button', { className: 'ui-ghost st-sm', onClick: f.yours.edit }, W('studio.edit-your-colours')))) : null,
            h('div', { className: 'st-pal' }, list(f.palTabs).map(function (t, i) {
              return h('button', { key: i, className: t.on ? 'on' : '', onClick: t.pick, title: W('studio.show-the-label-colours-here-and-on', { label: t.label.toLowerCase() }) }, t.label);
            })),
            h('div', { className: 'ui-chips', style: { alignItems: 'center' } }, list(f.opts).slice(f.yours ? f.lead : 0).map(sw),
              f.picker ? h('input', { type: 'color', value: f.value, onChange: f.on, title: W('studio.any-colour') }) : null)) : null,
          f.yours && f.yours.follows ? h('div', { className: 'st-follows' }, W('studio.follows-name', { name: f.yours.follows })) : null)
      : f.isColor ? h('div', { className: 'ui-chips', style: { alignItems: 'center' } }, list(f.opts).map(sw),
          h('input', { type: 'color', value: f.value, onChange: f.on, title: W('studio.custom-colour') }),
          h('input', { type: 'text', value: f.hexText, onChange: f.onHex, onBlur: f.onHexBlur, placeholder: '#rrggbb', title: f.hexTitle, style: { flex: '1 1 80px', fontFamily: 'var(--mono)' } }))
      : f.isSample ? h('div', { className: 'st-sample', style: f.style }, f.value)
      : f.isText ? h('input', { type: 'text', value: f.value, onChange: f.on })
      : f.isFile ? (function () {
          /* a file row (l1-design §4.3): the computer's picker only where the host lets an editor
           * take a file, and "Your library…" wherever the host offers the library and the row can
           * hold a pick. Under the site a row with a library is the button alone; a row with
           * neither prints its value and offers nothing to press. */
          var kids = [];
          if (hostFiles()) kids.push(h('input', { type: 'file', accept: f.accept, onChange: f.on }));
          if (showLib) kids.push(h('button', { className: 'ui-ghost st-sm', onClick: function () { libS[1](true); },
            title: (f.kind === 'sound' ? W('studio.pick-a-sound-from-your-orb-studio') : f.kind === 'font' ? W('studio.pick-a-font-from-your-orb-studio') : W('studio.pick-a-picture-from-your-orb-studio')) }, W('studio.your-library-2')));
          return kids.length ? h.apply(null, [root.React.Fragment, null].concat(kids)) : null;
        })()
      : f.isCanvas ? h('canvas', { ref: f.ref, width: f.w, height: f.h, onMouseDown: f.onDown, onMouseMove: f.onMove, title: f.tip, className: 'st-cv', style: { width: f.css + 'px', height: f.css + 'px' } })
      : f.isNote ? h('span', { className: 'st-tip', title: f.note }, 'ⓘ') : null;
    return h('div', { className: cx('st-row', f.rowCls, f.isSelect && f.pics ? 'st-tilerow' : ''), 'data-a': f.anchor },
      h('label', { title: f.tip || f.label }, f.label, tagShown(f.tag, f.label) ? h('small', { className: 'st-etag' }, tagShown(f.tag, f.label)) : null,
        f.tip ? h('span', { className: 'st-tip' }, 'ⓘ') : null,
        f.hasLink ? h('span', { onClick: f.relink, title: f.linkTip, style: { color: f.linkFg, cursor: f.linkCursor } }, f.linkText) : null),
      h('div', { style: { minWidth: 0 } }, ctl, h('div', { className: 'st-cname' }, f.isRange ? capUnder : f.isColor && f.valText === f.hexText ? '' : f.valText)),
      h('div', { className: 'st-val', title: f.valText }, f.valText),
      // the row's own picker: one at a time, however often the button is pressed
      f.isFile && showLib && libOpen ? h(S.LibraryPicker, { open: true, kind: f.kind, accept: f.accept, play: lib && lib.play,
        onPick: function (pk) { if (lib && lib.pick) lib.pick(pk); }, onClose: function () { libS[1](false); } }) : null);
  }
  // fields: the kit's rows; a slider keeps the value column, every other row reads its value under it.
  // A note is not printed (owner, 2026-11-04: the explanations were clutter): it becomes the
  // hover text of the row or section above it, marked ⓘ; a note with a label of its own, or
  // with nothing above it, is a row holding only the ⓘ.
  S.Fields = function (p) {
    var out = [];
    list(p.fields).forEach(function (f) {
      var prev = out[out.length - 1];
      if (f.isNote && !f.label && prev && !prev.isNote) {
        out[out.length - 1] = Object.assign({}, prev, { tip: (prev.tip ? prev.tip + '\n\n' : '') + f.note });
        return;
      }
      out.push(f);
    });
    var shut = false;
    var draw = function (pre) {
      return function (f, i) {
        if (f.isHead) shut = !!(f.fold && !f.fold.open);
        if (f.isHead) return h('div', { key: pre + i, className: cx('st-sec', f.fold ? 'st-fold' : '', f.fold && !f.fold.open ? 'shut' : ''), 'data-a': f.anchor, title: f.tip || '',
          onClick: f.fold ? f.fold.toggle : undefined }, f.fold ? h('i', null, f.fold.open ? '▾' : '▸') : null, f.label,
          tagShown(f.tag, f.label) ? h('small', { className: 'st-etag' }, tagShown(f.tag, f.label)) : null, f.tip ? h('span', { className: 'st-tip' }, 'ⓘ') : null);
        if (shut) return null;
        if (!f.isRow) return null;
        return h(FieldRow, { key: pre + i, f: Object.assign({}, f, { rowCls: f.isRange ? 'rng' : f.rowCls != null ? f.rowCls : 'wide' }) });
      };
    };
    if (!p.depth) return h('div', { className: 'st-fields' }, out.map(draw('')));
    /* three depths (clock-bench-phase1 §4.3, §5.1): Look open, Fine-tune folded until opened,
     * Watchmaker a closed drawer; fold {fine, wm, toggle(which)} is the app's view state.
     * depthTitles {fine, wm, fineTip, wmTip} (v192-ed FE1): an app may name the two deep groups
     * its own way; with none given the kit's words answer, so the clock reads as ever. The
     * shallowest group is drawn with no header (below), so an app's `look` title is words the kit
     * does not read yet — it rides in the app's own table for the day a header wants it. */
    var g = S.depthGroups(out, p.depth), fold = p.fold || {}, dt = p.depthTitles || {};
    /* v1.9.5 (owner): a depth counts the controls the author can set. A reading (Rd: "Last send:
     * about 5 fps") or a note is not one; a depth of readings alone says so instead of "1 control". */
    var depthCount = function (rows) {
      var n = rows.filter(S.isControl).length;
      return n ? W('studio.depth-count', { n: n }) : W('studio.depth-count-none');
    };
    var group = function (which, title, tip, cls) {
      var rows = g[which], open = !!fold[which];
      if (!rows.length) return null;
      return h('section', { key: which, className: cx('st-depth', cls, open ? 'open' : '') },
        h('button', { className: 'st-dhead', 'aria-expanded': open ? 'true' : 'false', title: tip,
          onClick: function () { if (fold.toggle) fold.toggle(which); } },
          h('span', null, title), h('small', null, depthCount(rows)), h('i', { 'aria-hidden': 'true' }, open ? '▾' : '▸')),
        open ? h('div', { className: 'st-fields' }, rows.map(draw(which))) : null);
    };
    return h('div', { className: 'st-fields st-depths' },
      g.look.map(draw('look')),
      group('fine', dt.fine || W('studio.depth-fine'), dt.fineTip || W('studio.depth-fine-tip'), 'st-dfine'),
      group('wm', dt.wm || W('studio.depth-watchmaker'), dt.wmTip || W('studio.depth-watchmaker-tip'), 'st-drawer'));
  };
  /* A pane's depth entry {look: [keys], fine: [keys]} sorts its rows into {look, fine, wm}. A row
   * whose key is listed takes that depth (a key in both, the shallower); a row with no key (a play
   * chip, a button row) stands with the row before it in its section, else the next; every other
   * row is Watchmaker, so no row is ever lost. A group keeps the code's order, each row under the
   * section head it stood under (drawn open: the depths do the folding now). */
  S.depthGroups = function (fields, depth) {
    var tag = {};
    ['look', 'fine'].forEach(function (t) { list(depth && depth[t]).forEach(function (k) { if (typeof k === 'string' && !(k in tag)) tag[k] = t; }); });
    var rows = [], head = null;
    list(fields).forEach(function (f) {
      if (!f) return;
      if (f.isHead) { head = f; return; }
      rows.push({ f: f, head: head, t: f.key ? (tag[f.key] || 'wm') : null });
    });
    rows.forEach(function (r, i) {
      if (r.t) return;
      for (var j = i - 1; j >= 0 && rows[j].head === r.head; j--) if (rows[j].t) { r.t = rows[j].t; return; }
      for (var k = i + 1; k < rows.length && rows[k].head === r.head; k++) if (rows[k].f.key) { r.t = tag[rows[k].f.key] || 'wm'; return; }
      r.t = 'wm';
    });
    var g = { look: [], fine: [], wm: [] }, last = { look: null, fine: null, wm: null };
    rows.forEach(function (r) {
      if (r.head && last[r.t] !== r.head) { last[r.t] = r.head; g[r.t].push(Object.assign({}, r.head, { fold: null })); }
      g[r.t].push(r.f);
    });
    return g;
  };
  // the app's depth table (clock-bench-phase1 §4.3): `depth:<app>`, one entry per pane; null: none
  S.depthTable = function (app) {
    var D = root.OrbData || {}, t = D['depth:' + app];
    return t && typeof t === 'object' ? t : null;
  };

  /* ---- the layers panel (K7). The app decides what each layer is and how it may move; the
   * shell lays the rows out: a band head per band, a row indented by its depth under its
   * parent, the selection, the arrows, the eye, the row's explanation as its tooltip.
   * items: [{id, parent, band, label, movable}] in display order. o:
   *   sel (the selected row id), heads ({band: label}), dragging (the dragged row id),
   *   icon(it), note(it), tag(it), etag(it), warn(it), num(it) -> text (etag: the engine's own
   *   name for the row's kind, drawn grey when it differs from the label; num: the part's '#n', as the
   *   inspector's pickers name it, printed before the label), hidden(it) -> bool,
   *   move(id, dir) -> {ok, reason}, onMove(id, dir), pick(it), eyeTip(it), toggleEye(it),
   *   drag: {start(it, e), over(e, it), drop(it, e), end()} */
  S.layerRows = function (items, o) {
    o = o || {};
    var rows = [], band = null, byRow = {}, call = function (f, it, d) { return f ? f(it) : d; };
    items.forEach(function (x) { byRow[x.id] = x; });
    var depthOf = function (x) { var n = 0; for (var p = x.parent; p && byRow[p] && n < 6; p = byRow[p].parent) n++; return n; };
    var none = { ok: false, reason: '' };
    items.forEach(function (it) {
      if (it.band !== band) { band = it.band; rows.push({ isHead: true, isRow: false, label: (o.heads || {})[band] }); }
      var up = it.movable ? o.move(it.id, -1) : none, dn = it.movable ? o.move(it.id, 1) : none;
      var hidden = !!call(o.hidden, it, false), on = o.sel === it.id, warn = call(o.warn, it, ''), depth = depthOf(it);
      rows.push({ id: it.id, parent: it.parent || null, isHead: false, isRow: true, label: it.label, num: call(o.num, it, ''), warn: warn ? ' ⚠' : '', icon: call(o.icon, it, '•'),
        cls: (on ? 'on' : '') + (it.parent ? ' child' : '') + (o.dragging === it.id ? ' dragging' : ''), indent: 14 * depth, tag: call(o.tag, it, ''), etag: tagShown(call(o.etag, it, ''), it.label),
        note: call(o.note, it, ''),
        tip: it.movable ? W('studio.drag-onto-another-layer-or-use-the') : (o.move(it.id, 1).reason || ''),
        pad: 6 + 16 * depth, weight: 400, op: hidden ? 0.45 : 1, bg: on ? 'var(--sel)' : 'transparent', edge: on ? 'var(--accent)' : 'transparent',
        arrows: it.movable ? 'visible' : 'hidden',
        upOp: up.ok ? 1 : 0.35, downOp: dn.ok ? 1 : 0.35, upTip: up.ok ? W('studio.up-one') : up.reason, downTip: dn.ok ? W('studio.down-one') : dn.reason,
        up: function (e) { e.stopPropagation(); o.onMove(it.id, -1); }, down: function (e) { e.stopPropagation(); o.onMove(it.id, 1); },
        drag: it.movable ? 'true' : 'false',
        dragStart: function (e) { o.drag.start(it, e); },
        dragOver: function (e) { o.drag.over(e, it); },
        drop: function (e) { e.preventDefault(); o.drag.drop(it, e); },
        dragEnd: function () { o.drag.end(); },
        pick: function () { o.pick(it); },
        eye: hidden ? 'hidden' : 'shown', eyeIcon: hidden ? '○' : '◉', eyeFg: hidden ? 'var(--dim)' : 'var(--mut)',
        eyeTip: call(o.eyeTip, it, ''),
        // N1: a row that is a pane of its part (its `also`) and no layer has nothing to hide
        eyeVis: it.noEye ? 'hidden' : 'visible',
        eyeToggle: function (e) { e.stopPropagation(); if (!it.noEye) o.toggleEye(it); } });
    });
    // the row's explanation (its note, what it costs, why it cannot move) is its tooltip
    rows.forEach(function (r) { if (r.isRow) r.title = [r.label, r.note, r.tip].filter(Boolean).join(' · '); });
    return rows;
  };
  // a drop gap the app places among the rows: {label, ok, indent, drop}
  S.layerGap = function (g) {
    return { isGap: true, isRow: false, isHead: false, cls: g.ok ? '' : 'no', indent: g.indent || 0, label: g.label,
      dragOver: function (e) { if (e && e.preventDefault) e.preventDefault(); }, drop: function (e) { if (e && e.preventDefault) e.preventDefault(); g.drop(); } };
  };
  /* title, cap: {text, color, tip}, start: {label, title, on} (the head row's one control, at the
   * top of the list), rows (layerRows, with any gap), warnings: [{text}], add:
   * {label, tip, on, open, body} (open: body, the app's list, drawn directly under the button),
   * render: {label, note, title, on, active} (the Render pane's row, last),
   * children: the footer (the app's switches) */
  S.Layers = function (p) {
    var cap = p.cap || {};
    return h(root.React.Fragment, null,
      // wrap (v1916-editors): names and the head row's button wrap instead of cutting (owner rule:
      // nothing hidden); the clock's list keeps its one-line rows until it adopts it
      h('div', { className: cx('st-ph', p.wrap ? 'st-wrap' : '') }, h('span', { className: 'ui-label' }, p.title || W('studio.layers')),
        // §ED1: the optional control beside the title, and the cap keeps its place at the right
        // (.st-ph>button takes the free space). The clock's parts list and the kit's own layers
        // pane both come through here, so it is the spine: every app's list has this one head row.
        p.start ? h('button', { className: 'ui-ghost st-sm', onClick: p.start.on, title: p.start.title || '' }, p.start.label) : null,
        cap.text ? h('span', { className: 'ui-mono', style: { fontSize: '11px', color: cap.color }, title: cap.tip || '' }, cap.text) : null),
      h('div', { className: cx('st-list', p.wrap ? 'st-wrap' : '') },
        list(p.rows).map(function (r, i) {
          if (r.isHead) return h('div', { key: i, className: 'st-band' }, r.label);
          if (r.isGap) return h('div', { key: i, className: cx('st-gap', r.cls), onDragOver: r.dragOver, onDrop: r.drop, style: { marginLeft: r.indent + 'px' } }, r.label);
          if (!r.isRow) return null;
          return h('div', { key: r.id || i, className: cx('st-lr', r.cls), draggable: r.drag, onDragStart: r.dragStart, onDragOver: r.dragOver, onDrop: r.drop, onDragEnd: r.dragEnd, onClick: r.pick, title: r.title, style: { marginLeft: r.indent + 'px', opacity: r.op } },
            h('span', { className: 'st-ic' }, r.icon),
            h('span', { className: 'st-nm', style: { fontWeight: r.weight } }, r.num ? h('b', { className: 'st-lnum' }, r.num) : null, r.label, r.etag ? h('small', { className: 'st-etag' }, r.etag) : null, h('span', { className: 'st-warn' }, r.warn), h('small', null, r.tag)),
            h('span', { className: 'st-acts' },
              // a wrapping list gives a row that cannot move its arrows' room back, for its name
              p.wrap && r.arrows === 'hidden' ? null : h('button', { className: 'st-mini', onClick: r.up, title: r.upTip, style: { opacity: r.upOp, visibility: r.arrows } }, '↑'),
              p.wrap && r.arrows === 'hidden' ? null : h('button', { className: 'st-mini', onClick: r.down, title: r.downTip, style: { opacity: r.downOp, visibility: r.arrows } }, '↓'),
              h('button', { className: 'st-eye', onClick: r.eyeToggle, title: r.eyeTip, style: { color: r.eyeFg, visibility: r.eyeVis } }, r.eyeIcon)));
        }),
        list(p.warnings).map(function (w, i) { return h('div', { key: 'w' + i, className: 'st-warnrow' }, '⚠ ' + w.text); }),
        p.add ? h('button', { className: 'st-add', onClick: p.add.on, title: p.add.tip || '', 'aria-expanded': p.add.open ? 'true' : 'false' }, p.add.label) : null,
        // N2 (owner, 2026-11-26): what the Add button opens, in the list directly under it
        p.add && p.add.open && p.add.body ? h('div', { className: 'st-addlist' }, p.add.body) : null,
        // N1 (v1.9.4): the way into the Render pane (save, size, each view's frame rate, export) now
        // that no Go to menu lists it: the last row of every app's list, the kit's and the clock's
        p.render ? h('button', { type: 'button', className: cx('st-lrender', p.render.active ? 'on' : ''), onClick: p.render.on, title: p.render.title || '',
          'aria-pressed': p.render.active ? 'true' : 'false' }, h('b', null, p.render.label), h('small', null, p.render.note)) : null),
      p.children ? h('div', { className: 'st-foot' }, p.children) : null);
  };

  /* ---- builders: the services' answers as the components' props ---- */
  // a sender's state (OrbTheme.sender's `sending`) and the status line as SendModal's props
  S.sendProps = function (sending, status, onCancel) {
    // the verdict: the send is over, the line says how, and one button closes it
    if (sending && sending.done) {
      var o = sending.outcome;
      return { open: true, line: status || '', title: (o === 'ok' ? W('studio.sent-to-the-orb') : (o === 'warn' ? W('studio.sent-check-the-orb') : W('studio.not-sent'))),
        hint: '', noCancel: false, cancelLabel: (o === 'fail' ? W('studio.close') : W('studio.done')), primary: o !== 'fail', onCancel: onCancel };
    }
    var off = sendOff();
    return { open: !!sending, line: status || W('studio.building-the-theme'),
      hint: (!sending ? '' : (off ? W('studio.the-orbtheme-downloads-when-the-bake') : (sending.cancelling ? W('studio.cancelling-the-send-stops-before') : (sending.canCancel ? W('studio.nothing-has-reached-the-orb-yet')
        : W('studio.the-orb-is-storing-it-and-rebooting'))))),
      noCancel: !(sending && sending.canCancel),
      // past the commit the button is a promise of the verdict, not a Cancel it cannot keep
      cancelLabel: (!sending ? W('studio.cancel') : (sending.cancelling ? W('studio.cancelling') : (sending.canCancel ? W('studio.cancel') : W('studio.waiting-for-the-orb')))), onCancel: onCancel };
  };
  // the sender's duplicate question as DupModal's props
  S.dupProps = function (dup, onReplace, onCancel) {
    return { open: !!dup, name: dup ? dup.nm : '', stem: dup ? dup.stem : '', note: dup ? dup.note : '', onReplace: onReplace, onCancel: onCancel };
  };
  // an OrbTheme.fit verdict as the top bar's dot and the Render panel's badge
  /* a verdict in words (§3.4): theme@1/measure.js keeps its English for any other caller, and the
   * editors say the verdict from its numbers */
  S.verdictWords = function (V) {
    V = V || {};
    if (V.rows == null) return { text: V.text, note: V.note, short: V.short };
    var n = { rows: V.rows, cap: V.cap, pace: V.pace, want: V.want, gears: V.gears };
    // v1.9.5: gears that step at another rate than the hands are named beside the rate
    var g = V.known && V.gears ? '-gears' : '';
    return {
      text: !V.fits ? W('fit.over') : V.full ? W('fit.full') : V.near ? W('fit.near') : W('fit.slow'),
      note: V.known ? W('fit.note-paced' + g, n) : W('fit.note', n),
      // E7 (v1.9.4): the reason never takes the frame rate's place: over the cap the rate stays
      short: !V.fits ? (V.known ? W('fit.short-over-paced' + g, n) : W('fit.short-over', n)) : V.full ? (V.known ? W('fit.short-full-paced' + g, n) : W('fit.short-full')) : (V.known ? W('fit.short-slow-paced' + g, n) : W('fit.short-slow')),
    };
  };
  // v1.9.5: a field the author can set (a reading, a note or a heading is not)
  S.isControl = function (f) { return !!(f && f.isRow && !f.isNote && !f.isRead && !f.isHead); };
  S.fitProps = function (V, tip) { return { dot: V.color, text: S.verdictWords(V).short, tip: tip || '' }; };
  S.badgeProps = function (V, tip) { var w = S.verdictWords(V); return { text: w.text, note: w.note, tip: tip || '', color: V.color, border: V.border, background: V.background }; };
  /* pomodoro-editor §64.8: the kit's sound pane, offered to any app's editor the way the
   * colour picker is. Per slot it builds the field rows: a heading, a pick of the app's own
   * generated recipes (plus `Yours · <file>` once an upload lands, plus `Silent` only where
   * the slot allows it), a row of Play / Stop chips, an upload row, and a readout of seconds,
   * samples and the ADPCM bytes the samples will take in the theme. The generation is the
   * baker's (`GorbBake.synth`), the decoding lives here with the browser, and playback is the
   * app's (`o.play` / `o.stop`) so the kit itself never opens an AudioContext. Kit is the
   * object from S.fieldKit(…); o: {recipes, slots, get, set, uploads, upload, library, play, stop}.
   * An upload over 4.0 s is refused (the app's `o.upload` says so, naming the seconds), and a
   * pcm already pinned to full scale is called out — a warning row, never a refusal. */
  S.Sound = function (Kit, o) {
    o = o || {};
    var G = root.GorbBake, SR = (G && G.SOUND_RATE) || 22050;
    var recipes = list(o.recipes), slots = list(o.slots), uploads = o.uploads || {};
    var play = o.play || function () {}, stop = o.stop || function () {};
    var bytesOf = function (pcm) {
      if (!G || !pcm || pcm.length < 2) return null;
      try { return G.soundBytes(G.soundEncode(pcm).enc, pcm.length); } catch (e) { return null; }
    };
    var peakPinned = function (pcm) {
      if (!pcm) return false;
      for (var i = 0; i < pcm.length; i++) if (pcm[i] >= 32767 || pcm[i] <= -32768) return true;
      return false;
    };
    var rows = [];
    slots.forEach(function (sl) {
      var key = sl.key, sel = (o.get ? o.get(key) : null) || {}, up = uploads[key];
      rows.push(Kit.H(sl.label, 'sound:' + key));
      // the pick: the app's generated recipes, this owner's upload, and silence where allowed
      var opts = recipes.map(function (r) { return { v: 'rec:' + r.name, label: r.label || r.name }; });
      if (up) opts.push({ v: 'upload', label: W('studio.yours-name', { name: up.name }) });
      if (sl.silent) opts.unshift({ v: 'silent', label: W('studio.silent') });
      var cur = sel.upload ? 'upload' : sel.rec ? 'rec:' + sel.rec : 'silent';
      var setSel = function (v) {
        if (!o.set) return;
        o.set(key, v === 'silent' ? null : v === 'upload' ? { upload: true } : { rec: String(v).slice(4) });
      };
      rows.push(Kit.Sl(W('studio.chime'), opts.some(function (x) { return x.v === cur; }) ? cur : (opts[0] && opts[0].v) || 'silent', opts, setSel));
      // what is chosen for this slot, rendered to a pcm: the upload as it is, a recipe through the baker
      var recipeOf = function (nm) { return recipes.filter(function (r) { return r.name === nm; })[0] || null; };
      var pcm = null, nm = '';
      if (sel.upload && up) { pcm = up.pcm; nm = up.name; }
      else if (sel.rec) {
        var rr = recipeOf(sel.rec); nm = (rr && (rr.label || rr.name)) || sel.rec;
        if (rr && G && G.synth) { try { pcm = G.synth(rr, { variant: sel.variant }); } catch (e) { pcm = null; } }
      }
      rows.push(Kit.Ch(W('studio.play'), '', [{ v: 'play', label: W('studio.play-2') }, { v: 'stop', label: W('studio.stop') }], function (v) {
        if (v === 'stop') stop();
        else if (v === 'play' && pcm) play(pcm, nm);
      }));
      // the owner's own upload, and (L1, l1-design §4.3) the same file from their library: the
      // pick arrives as the library holds it, so o.library is the only thing that knows where in
      // the design it belongs. With no o.library the row is today's upload row and nothing more.
      rows.push(Kit.Fi(W('studio.your-own'), function (e) {
        if (o.upload && e && e.target && e.target.files && e.target.files[0]) o.upload(key, e.target.files[0]);
      }, (up ? W('studio.name-value-s', { name: up.name, value: (up.pcm.length / SR).toFixed(1) }) : ''), 'audio/*',
        typeof o.library === 'function' ? { pick: function (pk) { o.library(key, pk); }, play: o.play } : null));
      // the readout: seconds, samples, and the ADPCM bytes the theme will pay for them
      var rd = W('studio.none');
      if (pcm) {
        var secs = pcm.length / SR, by = bytesOf(pcm);
        rd = (by == null ? W('studio.value-s-pcms-samples', { value: secs.toFixed(1), pcms: pcm.length }) : W('studio.value-s-pcms-samples-by-b-in-the', { value: secs.toFixed(1), pcms: pcm.length, by: by }));
      }
      rows.push(Kit.Rd(W('studio.in-the-theme'), rd, (pcm ? W('studio.the-length-this-chime-takes-once') : W('studio.nothing-chosen-for-this-slot-yet'))));
      // an upload already at full scale cannot be lifted, only held: a call-out, never a block
      if (up && peakPinned(up.pcm)) rows.push(Kit.Nt(W('studio.headroom'), W('studio.this-recording-reaches-full-scale')));
    });
    return rows;
  };
  // an OrbTheme.view answer, the calibration and its handlers as Calibrate's props
  S.calProps = function (V, c) {
    return { text: V.text, show: V.showRuler, ruler: { px: V.rulerPx, ticks: V.rulerTicks },
      cal: { min: c.min, max: c.max, step: c.step, value: c.value, text: V.calText, onChange: c.onChange, up: c.up, down: c.down, solve: c.solve, reset: c.reset },
      card: c.solveCard ? { w: V.card.w, h: V.card.h, r: V.card.r, solve: c.solveCard } : null };
  };
})(typeof window !== 'undefined' ? window : globalThis);
