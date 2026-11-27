/* theme@1/send — send a baked theme to the orb through the hub (theme-editor-kit-plan K1).
 *
 * Any app's editor calls this with the bytes GorbBake built; it owns everything between
 * the press and the verdict, so no app carries it:
 *   - finding the orb (the hub names it with ?orb=, else /api/orb/known);
 *   - the identity precheck (§32.7: the header and geometry region, never the bake);
 *   - the duplicate question, holding the refused bake for Replace, and the commit token
 *     that lets a Replace file the copy the orb already kept (§32.6, §32.9);
 *   - the upload with live progress (XHR), the hub's witness of the legs the page cannot
 *     see (/api/theme/upload-status), and the store verdict;
 *   - one modal act (owner ruling, 2026-11-03): from the press to the verdict the editor
 *     tells the hub it is busy, guards the window, and allows a cancel only while the bytes
 *     are still the page's; the verdict then stays up with a button that closes it (owner,
 *     2026-11-08: no close until it is done, and done is unmistakable), unless the send was
 *     cancelled or stopped at the duplicate question, which takes the screen.
 *
 * Plain JS, no React: the editor gives callbacks and draws the state its own way.
 *
 *   const s = OrbTheme.sender({
 *     say(text),            // the status line
 *     ask(dup),             // the duplicate question {nm, stem, note, pre}, or null to close it
 *     sending(state),       // {canCancel, cancelling} while a send runs; {done, outcome: 'ok'|'warn'|'fail'}
 *                           // once it ends (the dialog stays with its verdict until cancel()); null to close
 *     orb(ip),              // optional: the orb address once found (for a label)
 *     orbIp(),              // optional: where to send; default s.findOrb()
 *     download(blob, name), // optional: how a web host (send: false) saves the bake; default OrbTheme.download
 *   });
 *   s.send(name, bake)      // a press: Replace the held bake for this name, else run bake()
 *   s.post(bytes, {name, stem, summary}, overwrite)   // what bake() calls with its bytes
 *   s.replace() · s.dismiss() · s.cancel() · s.cancelled() · s.findOrb(fresh) · s.held · s.active
 */
(function (root) {
  'use strict';
  var OrbTheme = root.OrbTheme = root.OrbTheme || {};
  /* the kit's words (clock-bench-phase1-design §4.2), from ui@1/words.js, which loads first; a
   * refusal is an Error with a code and its vars, its message the English sentence */
  var W = function (key, vars) { var S = root.OrbStudio; return S && S.words ? S.words('kit')(key, vars) : '\u2039' + key + '\u203a'; };
  var refusal = function (code, vars, message) { var e = new Error(message); e.code = code; e.vars = vars || {}; return e; };

  // GorbHost: the page sets window.GorbHost before the editor loads; with no GorbHost, or
  // kind "hub", nothing changes (the Orb Manager default). Under kind "web" the hub's paths
  // sit under another base and Send to orb becomes a download; editors read the flags (send,
  // publish, inbox, assets, designIds, files, library) through OrbTheme.hostInfo() and never
  // kind (orb-os-net design §6.3). L1 (l1-design §4.1) adds the last two: `files` is whether a
  // picker may take a file from this computer (the site's studio says no), `library` is whether
  // "Your library" is offered — so an online editor browses the owner's assets and takes no file.
  // ---- GorbHost: keep this block byte-identical in theme@1/send.js and theme@1/session.js
  OrbTheme.hostInfo = OrbTheme.hostInfo || function () {
    var raw = root.GorbHost;
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) raw = {};
    var kind = raw.kind === 'web' ? 'web' : 'hub';
    var api = typeof raw.api === 'string' &&
      /^\/[A-Za-z0-9_~-][A-Za-z0-9._~-]*(?:\/[A-Za-z0-9_~-][A-Za-z0-9._~-]*)*$/.test(raw.api) &&
      !raw.api.split('/').some(function (s) { return s === '.' || s === '..'; })
      ? raw.api : (kind === 'web' ? '/studio-api' : '/api');
    var send = typeof raw.send === 'boolean' ? raw.send : kind === 'hub';
    var files = typeof raw.files === 'boolean' ? raw.files : kind === 'hub';
    // K1 (v1.9.4): where the editor's back arrow goes on a web host that is the top window: the
    // site's absolute page address and the words' token naming it, both checked again here; a
    // value of no shape is none (the arrow then keeps the framed hub's message)
    var back = kind === 'web' && typeof raw.back === 'string' && raw.back.length <= 512 &&
      /^https?:\/\/[A-Za-z0-9.-]+(?::\d{1,5})?\/[A-Za-z0-9._~\/-]*(?:\?[A-Za-z0-9._~=&-]{1,200})?$/.test(raw.back) ? raw.back : '';
    var from = kind === 'web' && typeof raw.from === 'string' && /^[a-z][a-z0-9-]{0,23}$/.test(raw.from) ? raw.from : '';
    // v1.9.5: the name the site calls itself (orb-os-net siteName(), ORB_SITE_NAME), which the words
    // say as {site}: at most 64 characters, none of them a control, bidi or angle-bracket one, the
    // site's own rule checked again here; a hub never has one (Orb Manager names no site)
    var siteRaw = kind === 'web' && typeof raw.site === 'string' ? raw.site.trim() : '';
    var site = siteRaw.length <= 64 && !/[\u0000-\u001f\u007f<>\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(siteRaw) ? siteRaw : '';
    return Object.freeze({ kind: kind, api: api, send: send, publish: raw.publish === true, inbox: raw.inbox === true, assets: raw.assets === true, designIds: raw.designIds === true, files: files, library: raw.library === true, journal: typeof raw.journal === 'boolean' ? raw.journal : kind === 'hub', versions: typeof raw.versions === 'boolean' ? raw.versions : kind === 'hub', back: back, from: from, site: site });
  };
  // a hub path, its leading api segment removed, at this host's base
  OrbTheme.hostUrl = OrbTheme.hostUrl || function (p) { return OrbTheme.hostInfo().api + p; };
  // ---- end GorbHost

  /* K3 (v1.9.4): the owner's orbs, for a web host with Send (the site's studio): which of them a
   * Send reaches, each one's Studio Mode, and the newest send's state on it. The doors are the
   * site's own (orb-os-net o3-delivery §2.4): GET /orbs, POST /orbs/target {all: true} |
   * {orbIds}, POST /orbs/end {orbId}. Each answers {ok: true, data} or {ok: false, message}
   * and never throws, so the panel can print the site's own sentence.
   *
   *   OrbTheme.orbs.list()          // → {ok, orbs: [{id, name, inSession, chosen, delivery, step}], all}
   *   OrbTheme.orbs.target(ids, n)  // the ids a Send reaches (every orb when all n are named)
   *   OrbTheme.orbs.end(id)         // ask that orb's Studio Mode session to end */
  OrbTheme.orbs = OrbTheme.orbs || (function () {
    var call = async function (path, body) {
      try {
        var r = await fetch(OrbTheme.hostUrl(path), body === undefined ? { cache: 'no-store', credentials: 'same-origin' }
          : { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        var j = null; try { j = await r.json(); } catch (e) { j = null; }
        if (j && j.ok === true) return { ok: true, data: j.data || {} };
        return { ok: false, message: (j && typeof j.error === 'string' && j.error) || W('send.panel.site-did-not-answer') };
      } catch (e) { return { ok: false, message: W('send.panel.site-did-not-answer') }; }
    };
    var shape = function (a) {
      if (!a.ok) return a;
      var d = a.data, orbs = Array.isArray(d.orbs) ? d.orbs : [];
      return { ok: true, all: d.all === true, orbs: orbs.filter(function (o) { return o && typeof o.id === 'string'; }).map(function (o) {
        var dl = o.delivery && typeof o.delivery === 'object' && typeof o.delivery.words === 'string' ? { state: String(o.delivery.state || ''), words: o.delivery.words } : null;
        var st = o.step && typeof o.step === 'object' && isFinite(o.step.x) && isFinite(o.step.n) ? { x: +o.step.x, n: +o.step.n } : null;
        return { id: o.id, name: typeof o.name === 'string' ? o.name : '', inSession: o.inSession === true, chosen: o.chosen === true, delivery: dl, step: st };
      }) };
    };
    return {
      list: async function () { return shape(await call('/orbs')); },
      target: async function (ids, n) { return shape(await call('/orbs/target', ids.length && ids.length === n ? { all: true } : { orbIds: ids.slice() })); },
      end: async function (id) { return call('/orbs/end', { orbId: id }); },
    };
  })();

  OrbTheme.sender = function (host) {
    var api = {
      held: null,              // the bake the last duplicate refused: {bytes, nm, stem, summary, commit}
      active: false,           // a send is running
      cancelRequested: false,
    };
    var st = null, xhr = null, unload = null, orbCache = null, lastDup = null;
    // how the running send ended: 'fail' until a path says otherwise ('asked': the duplicate question)
    var outcome = 'fail';
    var say = function (s) { host.say(s); };
    var setSending = function (v) { st = v; host.sending(v); };
    var orbIp = function () { return host.orbIp ? host.orbIp() : api.findOrb(); };

    /* The learned orb address. The hub opens an editor for one orb and names it (?orb=);
     * otherwise /api/orb/known answers what the Manage card pre-fills from. The editor
     * keeps no address of its own, so a board re-plugged under a new lease cannot leave
     * Send dialing the old one. A found address is cached; "no orb" is asked again, and
     * so is everything when fresh is set (an editor that keeps its own cache). */
    api.findOrb = async function (fresh) {
      // a web host with send: false has no orb to find: no request, no cache, and the query is ignored
      if (!OrbTheme.hostInfo().send) { if (host.orb) host.orb(null); return null; }
      if (orbCache && !fresh) return orbCache;
      var q = null; try { q = new URLSearchParams(location.search); } catch (e) { q = null; }
      var named = q && q.get('orb'), ip = null;
      if (named && /^(\d{1,3}\.){3}\d{1,3}$/.test(named)) ip = named;
      else {
        try {
          var r = await fetch(OrbTheme.hostUrl('/orb/known'));
          var j = await r.json();
          if (j && j.ok && j.data && j.data.ip) ip = j.data.ip;
        } catch (e) { ip = null; }
      }
      orbCache = ip;
      if (host.orb) host.orb(ip);
      return ip;
    };

    // the editor tells the hub it is busy, so the hub will not close the pane, and guards the window
    var busy = function (on) {
      // '*': the hub page is on another origin (S2); it checks source and origin itself
      try { root.parent.postMessage({ type: 'theme.busy', on: !!on }, '*'); } catch (e) { /* standalone */ }
      if (typeof root.addEventListener !== 'function') return;
      if (on && !unload) {
        unload = function (e) { e.preventDefault(); e.returnValue = ''; };
        root.addEventListener('beforeunload', unload);
      } else if (!on && unload) {
        root.removeEventListener('beforeunload', unload);
        unload = null;
      }
    };
    var begin = function () { api.cancelRequested = false; api.active = true; outcome = 'fail'; setSending({ canCancel: true, cancelling: false }); busy(true); };
    var end = function () {
      xhr = null; api.active = false; busy(false);
      setSending(api.cancelRequested || outcome === 'asked' ? null : { done: true, outcome: outcome });
    };
    // past this point the orb holds the job: no cancel, only the wait
    var committed = function () { if (st) setSending({ canCancel: false, cancelling: false }); };

    /* One modal act around fn: the bake, the precheck and the crossing all run inside it. */
    api.run = async function (fn) {
      if (api.active) return;
      begin();
      try { await fn(); } finally { end(); }
    };
    api.cancel = function () {
      if (st && st.done) { setSending(null); return; }   // the verdict's Done or Close
      if (!st || !st.canCancel || st.cancelling) return;
      api.cancelRequested = true;
      setSending({ canCancel: false, cancelling: true });
      if (xhr) xhr.abort();
    };
    // the cancel checkpoint: a cancel pressed mid-bake lands here, before anything leaves
    api.cancelled = function () {
      if (!api.cancelRequested) return false;
      say(W('send.send-cancelled-nothing-was-sent-to'));
      return true;
    };

    /* A press. When the last send stopped at a duplicate, the bake is held and this press
     * ships THOSE bytes, with no re-bake, so the replace is byte-for-byte the theme the
     * owner was asked about. A changed name (or any new bake) drops the hold. */
    api.send = function (name, bake) {
      return api.run(async function () {
        var a = api.held;
        api.held = null;
        if (a && a.nm === name) await shipHeld(a);
        else await bake();
      });
    };
    /* The modal's Replace: ships the held bake and closes the question. If the hold was
     * already spent (a racing press, or the name changed) there is nothing to send. */
    api.replace = async function () {
      var a = api.held;
      host.ask(null);
      if (!a || api.active) return;
      api.held = null;
      await api.run(function () { return shipHeld(a); });
    };
    /* The modal's Cancel: the held bytes are discarded, not deferred, so the next press
     * is a fresh bake. */
    api.dismiss = function () {
      api.held = null;
      host.ask(null);
      say(W('send.send-cancelled-the-card-keeps-its', { lastdup: lastDup && lastDup.nm || 'theme' }));
    };
    var askDup = function (d) { lastDup = d; outcome = 'asked'; host.ask(d); };

    /* The held bake's two roads to one file on the glass. With a commit token the device
     * already verified and kept these bytes, so Replace is an empty POST; a refused or lost
     * commit (410: stale, card swapped, reboot between) says so and ships the bytes. */
    var shipHeld = async function (a) {
      if (a.commit) {
        var ip = await orbIp();
        if (ip) {
          committed();
          say(W('send.replacing-nm-on-ip-from-the-copy', { nm: a.nm, ip: ip }));
          try {
            var r = await fetch(OrbTheme.hostUrl('/theme/commit'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ip: ip, commit: a.commit }) });
            var j = await r.json().catch(function () { return null; });
            if (r.status === 200 && j && j.ok) {
              var stt = (j.data && j.data.state) || 'stored';
              var rebo = (j.data && j.data.reboot === 'automatic');
              outcome = 'ok';
              say((rebo ? W('send.sent-to-ip-as-nm-stem-the-new-build', { ip: ip, nm: a.nm, stem: a.stem, stt: stt }) : W('send.sent-to-ip-as-nm-stem-the-new-build-2', { ip: ip, nm: a.nm, stem: a.stem, stt: stt })));
              return;
            }
            say(W('send.the-staged-copy-was-refused-j', { j: (j && j.error) || (W('send.http-status', { status: r.status })) }));
          } catch (e) {
            say(W('send.the-commit-could-not-be-sent-message', { message: e && e.message ? e.message : String(e) }));
          }
        }
      }
      await api.post(a.bytes, { name: a.nm, stem: a.stem, summary: a.summary }, true);
    };

    /* Push the bytes to the orb through the hub's upload door, watched end to end. A
     * duplicate is asked about BEFORE megabytes cross the room (?precheck=1: the header and
     * the geometry region, where the owning app's slug lives); a precheck that could not
     * read the card fails closed and holds the bake; a late device 409 (same name and
     * serial, different payload) arms the same question. The final line's store verdict is
     * the hub's waitForStore witness, not an assumption. meta.summary is the editor's own
     * account of the bake (its policy and cost), carried into that line. */
    api.post = async function (bytes, meta, overwrite) {
      var nm = meta.name, stem = meta.stem, summary = meta.summary;
      var hold = function (commit) { return { bytes: bytes, nm: nm, stem: stem, summary: summary, commit: commit }; };
      if (api.cancelled()) return;
      if (!OrbTheme.hostInfo().send) {
        // Send to orb is a download here (web host, send: false): the bytes never leave the page
        var file = (meta.stem || meta.name || 'theme') + '.orbtheme';
        var dn = host.download || OrbTheme.download;
        if (dn) {
          dn(new Blob([bytes], { type: 'application/octet-stream' }), file);
          say(W('send.downloaded-name-as-file-import-it-in', { name: meta.name, file: file }));
        } else {
          say(W('send.not-sent-this-page-cannot-send-to-an'));
        }
        return;
      }
      var ip = await orbIp();
      if (!ip) {
        say(W('send.not-sent-this-hub-is-not-talking-to'));
        return;
      }
      var door = OrbTheme.hostUrl('/theme/upload') + '?ip=' + encodeURIComponent(ip);
      if (!overwrite) {
        say(W('send.asking-ip-whether-nm-is-already-on', { ip: ip, nm: nm }));
        var pre = null, preErr = '';
        try {
          var gsz = 0;
          try { gsz = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(20, true); } catch (e) { gsz = 0; }
          var head = bytes.slice(0, Math.min(bytes.byteLength, 128 + Math.min(gsz, 0xF000)));
          var ask = async function (body) {
            var pr = await fetch(door + '&precheck=1', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: body });
            var txt = await pr.text();
            var j = null;
            try { j = JSON.parse(txt); } catch (e) { j = null; }
            if (!j) {
              // a body that is not the hub's JSON is still an answer: say which it was
              var snip = (txt || '').replace(/\s+/g, ' ').trim().slice(0, 160);
              return { ok: false, status: pr.status,
                error: (snip ? W('send.the-hub-answered-http-status-with', { status: pr.status, snip: snip }) : W('send.the-hub-answered-http-status-with-2', { status: pr.status })) };
            }
            j.status = pr.status;
            return j;
          };
          // The head slice is the only precheck body, with one exception that is the hub's
          // own instruction: a refusal naming the byte count the index needs ("send the
          // first N B of the file") is answered once with exactly that many.
          var needOf = function (m) { var g = /send the first (\d+) B of the file/.exec(m || ''); return g ? (+g[1]) : 0; };
          var pre1 = null, pre1Err = '';
          try { pre1 = await ask(head); } catch (e) { pre1Err = (e && e.message) ? String(e.message) : String(e); }
          if (pre1 && !pre1.ok) {
            var need = needOf(pre1.error);
            if (need > head.byteLength && need <= bytes.byteLength) {
              try { pre = await ask(bytes.slice(0, need)); }
              catch (e) { preErr = (e && e.message) ? String(e.message) : String(e); }
            }
          }
          if (!pre && pre1) pre = pre1;
          // a fetch that threw is a transport fact: keep its message for the reason below
          if (!pre && !preErr && pre1) preErr = pre1.error || (W('send.the-hub-answered-http-status', { status: pre1.status }));
          else if (!pre && !preErr && pre1Err) preErr = pre1Err;
        } catch (e) { pre = null; preErr = (e && e.message) ? String(e.message) : String(e); }
        if (pre && pre.ok && pre.data && pre.data.exact) {
          // §32.9: the card already holds this exact bake. Stop before the upload: a re-send
          // would re-arm an idempotent store and reboot the orb onto the face it is drawing.
          api.held = null; outcome = 'ok';   // the orb already draws these bytes: done, not a failure
          say(W('send.nm-is-already-on-the-card-byte-for-2', { nm: nm }));
          return;
        }
        if (pre && pre.ok && pre.data && pre.data.duplicate) {
          api.held = hold();
          askDup({ nm: nm, stem: stem, note: (pre.data.note || W('send.the-card-holds-a-different-build-of')), pre: true });
          return;
        }
        // No clean answer (a dead fetch, an HTTP error, or "clear" with a note: the hub's
        // spelling for "I could not ask the orb") means the card state is unknown. Stop
        // before the upload and hold the bake, so the next press forces the replace over
        // the unknown; that is the owner's call, not this page's silent default. The hub's
        // own sentence rides the line whenever it has one.
        if (!pre || !pre.ok || !pre.data || pre.data.note) {
          api.held = hold();
          var why = (pre && pre.error) || (pre && pre.data && pre.data.note)
            || ((pre && pre.status && pre.status !== 200 ? W('send.the-hub-answered-http-status', { status: pre.status }) : ''))
            || preErr || ((pre ? '' : W('send.the-hub-never-answered')));
          say((why ? W('send.nothing-sent-the-hub-could-not-get-a', { nm: nm, ip: ip, why: why }) : W('send.nothing-sent-the-hub-could-not-get-a-2', { nm: nm, ip: ip })));
          return;
        }
      }
      if (api.cancelled()) return;
      say((overwrite ? W('send.sending-nm-to-ip-replacing-0', { nm: nm, ip: ip }) : W('send.sending-nm-to-ip-0', { nm: nm, ip: ip })));
      var watch = watchSend(ip, nm);
      var code = 0, j = {};
      try {
        var up = await push(door + (overwrite ? '&overwrite=1' : ''), bytes,
          function (sent, total) { say(W('send.sending-nm-to-ip-sent-of-total-b-to', { nm: nm, ip: ip, sent: Math.floor(sent * 100 / (total || 1)), total: total })); });
        code = up.status; j = up.j;
      } catch (e) {
        watch.stop();
        if (api.cancelled()) return;
        say(W('send.send-failed-message', { message: e && e.message ? e.message : String(e) }));
        return;
      }
      watch.stop();
      if (code !== 200 || j.ok === false) {
        var why2 = (j && j.error) || (W('send.http-code', { code: code }));
        if (!overwrite && String(why2).indexOf('already on the card') >= 0) {
          // The device kept the bytes it just verified and named the keep with a commit
          // token, so Replace costs an empty POST; an old firmware sends no token.
          api.held = hold(String(j.commit || ''));
          askDup({ nm: nm, stem: stem, note: (j.commit ? W('send.why-the-orb-kept-this-upload-replace', { why: String(why2) }) : W('send.why', { why: String(why2) })), pre: false });
          return;
        }
        say(W('send.not-sent-why', { why: why2 }));
        return;
      }
      var d = (j && j.data) || {};
      // B28: a host that sends to several orbs (the site's studio) says what each did; the
      // verdict then counts them. Orb Manager's hub sends none of this: there the bytes ARE on
      // the card, and the store words below keep meaning exactly that.
      var orbsLine = orbsVerdict(d.orbs);
      if (orbsLine) {
        say((summary ? W('send.sent-nm-to-your-orbs-summary', { nm: d.name || nm, summary: summary, orbs: orbsLine.text }) : W('send.sent-nm-to-your-orbs', { nm: d.name || nm, orbs: orbsLine.text })));
        outcome = orbsLine.outcome;
        return;
      }
      var storeLine = {
        stored: (d.back === false ? W('send.stored-into-the-one-slot-and-the-orb') : W('send.stored-into-the-one-slot-and-the-orb-2')),
        torn: (d.store_note ? W('send.the-copy-tore-before-its-header-the', { storenote: d.store_note }) : W('send.the-copy-tore-before-its-header-the-2')),
        refused: W('send.the-store-refused-storenote', { storenote: d.store_note || W('send.no-reason-from-the-orb') }),
        lost: W('send.filed-on-the-card-and-the-store')
      }[d.store] || W('send.stored-on-the-card');
      outcome = d.store === 'torn' || d.store === 'refused' ? 'fail' : d.store === 'lost' || d.back === false ? 'warn' : 'ok';
      say((summary ? W('send.sent-to-ip-as-name-id-summary', { ip: ip, name: d.name || nm, id: d.id || stem, summary: summary, storeline: storeLine }) : W('send.sent-to-ip-as-name-id-storeline', { ip: ip, name: d.name || nm, id: d.id || stem, storeline: storeLine })));
    };

    /* B28 (gorb-os docs/specs/o3-extras-firmware.md §5): the host's per-orb counts —
     * {installed, queued, arriving, refused, refusals:[{orb, sentence}]} — as one line and an
     * outcome, or null when the host sent none (or nothing countable). */
    var orbsVerdict = function (o) {
      if (!o || typeof o !== 'object') return null;
      var n = function (v) { return typeof v === 'number' && isFinite(v) && v > 0 ? Math.floor(v) : 0; };
      var ins = n(o.installed), q = n(o.queued), ar = n(o.arriving), rf = n(o.refused);
      if (!ins && !q && !ar && !rf) return null;
      var parts = [];
      if (ins) parts.push(ins === 1 ? W('send.orbs.installed-on-one-orb') : W('send.orbs.installed-on-n-orbs', { n: ins }));
      if (q) parts.push(q === 1 ? W('send.orbs.queued-for-one-orb') : W('send.orbs.queued-for-n-orbs', { n: q }));
      if (ar) parts.push(ar === 1 ? W('send.orbs.arriving-on-one-orb') : W('send.orbs.arriving-on-n-orbs', { n: ar }));
      if (rf) {
        var first = (Array.isArray(o.refusals) && o.refusals[0] && typeof o.refusals[0] === 'object') ? o.refusals[0] : null;
        var who = first && typeof first.orb === 'string' ? first.orb : '';
        var why = (first && typeof first.sentence === 'string' && first.sentence) || W('send.no-reason-from-the-orb');
        if (!who) parts.push(rf === 1 ? W('send.orbs.refused-by-one-orb') : W('send.orbs.refused-by-n-orbs', { n: rf }));
        else parts.push(rf === 1 ? W('send.orbs.refused-by-one-orb-who-why', { orb: who, why: why })
                                 : W('send.orbs.refused-by-n-orbs-who-why', { n: rf, orb: who, why: why }));
      }
      return { text: parts.join(' · '), outcome: rf ? (ins ? 'warn' : 'fail') : (q || ar) ? 'warn' : 'ok' };
    };

    /* XHR for the one thing fetch will not tell a page: how many body bytes the browser
     * has handed the transport. Resolves {status, j} on any HTTP answer and rejects only
     * when the request itself dies. */
    var push = function (url, bytes, onProgress) {
      return new Promise(function (resolve, reject) {
        var x = new XMLHttpRequest();
        xhr = x;
        x.open('POST', url);
        x.setRequestHeader('Content-Type', 'application/octet-stream');
        var lastPaint = 0;
        x.upload.onprogress = function (e) {
          var now = Date.now();
          if (now - lastPaint < 120 && e.loaded < e.total) return;
          lastPaint = now;
          onProgress(e.loaded, e.total);
          // every byte is the hub's now, and the hub dials the orb with it: no cancel past here
          if (e.loaded >= e.total) committed();
        };
        x.onload = function () {
          var j = {};
          try { j = JSON.parse(x.responseText); } catch (e) { /* not JSON: the status line carries the code */ }
          resolve({ status: x.status, j: j });
        };
        x.onerror = function () { reject(refusal('send.the-hub-closed-the-connection-mid', {}, 'the hub closed the connection mid-send')); };
        x.onabort = function () { reject(new Error('cancelled')); };
        x.send(bytes);
      });
    };

    /* The hub's own witness, polled while the POST is blocked at the hub: the hub-to-orb
     * byte count and the store phases, relayed in words rather than an invented percent. */
    var watchSend = function (ip, nm) {
      var words = {
        uploading: function (s) { return W('send.sending-nm-the-hub-is-dialing-the', { nm: nm, sent: Math.floor((s.sent || 0) * 100 / ((s.total || 1))), total: s.total || 0 }); },
        queued: function () { return W('send.nm-is-on-the-orb-the-store-is-armed', { nm: nm }); },
        storing: function () { return W('send.nm-is-storing-into-the-slot-progress', { nm: nm }); },
        rebooting: function () { return W('send.nm-is-stored-the-orb-is-rebooting', { nm: nm }); },
        duplicate: function () { return W('send.the-card-holds-a-different-nm-press', { nm: nm }); },
        exact: function () { return W('send.nm-is-already-on-the-card-byte-for', { nm: nm }); },
        rejected: function (s) { return (s.note ? W('send.the-orb-refused-the-upload-note', { note: s.note }) : W('send.the-orb-refused-the-upload')); }
      };
      var dead = false;
      var timer = setInterval(async function () {
        if (dead) return;
        try {
          var r = await fetch(OrbTheme.hostUrl('/theme/upload-status') + '?ip=' + encodeURIComponent(ip));
          var j = await r.json().catch(function () { return null; });
          var s = j && j.ok && j.data;
          if (s && words[s.phase]) say(words[s.phase](s));
        } catch (e) { /* a lost poll is noise; the POST's own answer settles everything */ }
      }, 700);
      return { stop: function () { dead = true; clearInterval(timer); } };
    };

    return api;
  };
})(typeof window !== 'undefined' ? window : globalThis);
