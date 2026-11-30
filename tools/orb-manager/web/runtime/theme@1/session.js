/* theme@1/session — an editor's session: history, the app's library on the hub, and the
 * design document (theme-editor-kit-plan K2, K9, K10).
 *
 * Any app's editor gets, without carrying it:
 *   - undo and redo over snapshots of the keys the app names, with a burst of edits (a
 *     slider drag, a typed number) merged into one step;
 *   - the library (K10): the app's entries on the hub, one per name — a draft, a theme,
 *     or a theme with unsent changes — saved, opened at their newest design, discarded or
 *     forgotten, and Rebake all for themes baked in a format the orb no longer reads. The
 *     hub's disk is the store (K9): nothing depends on this browser;
 *   - the autosave journal (clock-bench-phase1-design §3.6): the undo steps since the last
 *     explicit save, kept in the library's store (never this browser) and replayed onto that
 *     save after a reload, the replayed steps the undo stack — under a host whose GorbHost
 *     says `journal` (the hub's always does); elsewhere the top bar says to save. A host that
 *     takes no art bytes in a journal (the site) is written to only while every picture and
 *     sound the journal names is already in the owner's library (ruling 42: a new one is added
 *     on the site's Assets page first); the kit never uploads art there;
 *   - what the hub serves: whether this editor is newer than the app on the orb, said
 *     before a send, and a note when a design opened was made by an older editor;
 *   - the design document's envelope (format, schema, app, app version, made), the
 *     migration walk (composer-stack-plan ruling 12), and its refusals: another app's
 *     design, a newer schema, or an older one with no step (ruling 21: only the schema says
 *     what an editor can read, so a design from a newer release of the app opens);
 *   - opening a design from a file (an .orbtheme's design region, or a design file), a
 *     library entry (?entry=) or a card theme (?theme=), and the theme download;
 *   - on a site that asks for it (GorbHost's assets and designIds flags): art by hash, so the
 *     site stores each image once and a design carries refs; and saving by design id, so Save
 *     overwrites the design this page opened and a renamed Save makes a new one;
 *   - a site's shared link (?shared=<id>&download=1): a design bundle in, baked here under the
 *     shared name <name> by @<handle> and downloaded, with nothing of it saved.
 *   - on a site, a save it refused because its editor was updated (orb-os-net §6.5): the design goes
 *     into this tab's sessionStorage, the tab reloads into the version the site named, and that
 *     editor opens the design back through the same checks and migrations any open runs.
 *
 * Everything is per app (?app=, else the host's slug), so two apps' editors never read
 * each other's designs. Plain JS, no React. The app keeps what only it knows:
 * which state is the design, how to check a restored one, and what the design holds.
 *
 *   const ses = OrbTheme.session({
 *     slug,                        // the app's slug when the page names none (?app=)
 *     keys(),                      // the state keys one snapshot holds (read on each call)
 *     state(), set(patch),         // the editor's state, and a state update
 *     ready(),                     // false until the editor can render a design
 *     say(text),                   // the status line
 *     restore(snap, text),         // put a snapshot back (undo/redo); the app keeps its selection rules
 *     burstMs(), undoMax(),        // optional: the burst window (600 ms) and the depth (100)
 *     schema(), migrate(),         // the design schema this editor reads — the build stamps
 *                                  // editor.json's in __ORB_APP.schema and the session
 *                                  // refuses to start if the two differ — and its steps {n: fn}
 *     content(withArt),            // async: the design's own fields, merged into the envelope
 *     palette(),                   // optional: the envelope's palette (Your colours), or null
 *     apply(doc, from),            // put a checked design into the editor: null, or why not
 *     download(blob, name),        // optional: the page's download (default OrbTheme.download)
 *     bake(),                      // optional, async: the open design baked to .orbtheme bytes, or
 *                                  // null (the app's status says why); Rebake all needs it
 *   });
 */
(function (root) {
  'use strict';
  var OrbTheme = root.OrbTheme = root.OrbTheme || {};
  /* the kit's words (clock-bench-phase1-design §4.2), looked up when said: studio@1 holds the
   * lookup and loads after this file. A refusal is an Error with a code and its vars, its
   * message the English sentence, so a caller that prints only the message still reads. */
  var W = function (key, vars) { var S = root.OrbStudio; return S && S.words ? S.words('kit')(key, vars) : '\u2039' + key + '\u203a'; };
  // the key of the entry that said a line ('' when none did)
  var keyOf = function (t) { var S = root.OrbStudio; return S && S.words && S.words.keyOf ? S.words.keyOf(t) : ''; };
  var refusal = function (code, vars, message) { var e = new Error(message); e.code = code; e.vars = vars || {}; return e; };
  // a hub refusal in the kit's words: {words, vars} an entry of words:kit@en holds (the journal's,
  // the editor listener's doors), a sentence riding in its vars ({words, vars} too) said the same
  // way; '' when the answer names no entry, and the caller shows its English
  var kitSaid = function (j) {
    var S = root.OrbStudio, KW = S && S.words ? S.words('kit') : null;
    if (!KW || !j || typeof j.words !== 'string' || !KW.has(j.words)) return '';
    var v = {}, vars = j.vars && typeof j.vars === 'object' ? j.vars : {};
    Object.keys(vars).forEach(function (k) { var x = vars[k]; v[k] = x && typeof x === 'object' ? kitSaid(x) : x; });
    return KW(j.words, v);
  };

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
  // the host's words: an editor passes the hub's sentence and the site's, and never reads kind
  OrbTheme.hostText = OrbTheme.hostText || function (hub, web) { return OrbTheme.hostInfo().kind === 'web' ? web : hub; };

  /* ---- the owner's asset library (l1-design §4.2, ruling 42): the pictures, sounds and (v1.9.5) fonts their
   * own designs already hold, listed by the host and fetched one at a time. A picker that takes
   * one stores nothing new: the bytes come back as the same data URL a design already carries,
   * checked against the hash the listing named. Both calls answer {ok:true,…} or
   * {ok:false, message} and never throw, so a row can print the host's own sentence.
   *
   *   OrbTheme.library.list()        // → Promise<{ok:true, assets:[…]} | {ok:false, message}>
   *   OrbTheme.library.pick(asset)   // → Promise<{ok:true, url, name, sha256, kind, mediaType} | {ok:false, message}>
   */
  OrbTheme.library = OrbTheme.library || (function () {
    var SHA = /^[0-9a-f]{64}$/;
    // said when they are said: this file loads before studio@1's words lookup
    var UNREACHABLE = function () { return W('studio.your-library-could-not-be-reached'); };   // the host gave no usable answer
    var NOFILE = function () { return W('session.that-asset-could-not-be-fetched'); };          // its bytes did not come
    var PARTIAL = function () { return W('session.that-asset-did-not-arrive-whole'); };         // they came as another file
    // base64 and hex, the session's art-by-hash helpers' own ways: chunked, because a megabyte
    // handed to one String.fromCharCode.apply is a stack overflow
    var toB64 = function (bytes) {
      var s = '', CH = 32768;
      for (var i = 0; i < bytes.length; i += CH) s += String.fromCharCode.apply(null, bytes.subarray(i, i + CH));
      return btoa(s);
    };
    var toHex = function (buf) { var u = new Uint8Array(buf), s = ''; for (var i = 0; i < u.length; i++) s += (u[i] < 16 ? '0' : '') + u[i].toString(16); return s; };
    var bad = function (message) { return { ok: false, message: message }; };
    // the listing's door, bound here: like its singular sibling /asset this is a site door
    // (l1-hub-1-library-kit.md §4.1), and the hub's own door with the fixture step that records
    // it lands in hub step 2 — until then its contract scan must not read this call as a hub ask.
    var ASSETS = '/assets';
    // the one shape a listing answers with; anything else is the same nothing
    var held = function (a) {
      return !!a && typeof a === 'object' && typeof a.sha256 === 'string' && SHA.test(a.sha256) &&
        (a.kind === 'picture' || a.kind === 'sound' || a.kind === 'font') && typeof a.prefix === 'string' && a.prefix.slice(0, 5) === 'data:';
    };
    return {
      /* the host's listing: GET /assets. The site's studio door answers {ok:true, data:{assets}}
       * and Orb Manager's pass-through the same, so one reader serves both; an ok:false carries
       * the sentence to show, a 401 says what to do about it, and no answer at all is this page's
       * own sentence. An entry whose hash, kind or data prefix does not add up is dropped: it is
       * not a file this picker can fetch or a slot this row can hold. */
      list: async function () {
        try {
          var r = await fetch(OrbTheme.hostUrl(ASSETS), { cache: 'no-store' });
          if (!r) return bad(UNREACHABLE());
          if (r.status === 401) return bad(W('session.sign-in-to-use-your-library'));
          var j = null;
          try { j = await r.json(); } catch (e) { j = null; }
          if (j && typeof j === 'object' && j.ok === false)
            return bad(typeof j.error === 'string' && j.error ? j.error : UNREACHABLE());
          if (!r.ok || !j || typeof j !== 'object' || j.ok !== true || !j.data || !Array.isArray(j.data.assets))
            return bad(UNREACHABLE());
          return { ok: true, assets: j.data.assets.filter(held) };
        } catch (e) { return bad(UNREACHABLE()); }
      },
      /* one asset's bytes, by the hash the listing named: GET /asset?sha256=. The answer is the
       * data URL the design holds — the listing's own prefix, the bytes freshly encoded — and it
       * is kept only when those bytes hash to that sha256. */
      pick: async function (asset) {
        try {
          var h = asset && typeof asset.sha256 === 'string' ? asset.sha256 : '';
          if (!SHA.test(h) || !asset || typeof asset.prefix !== 'string' || asset.prefix.slice(0, 5) !== 'data:')
            return bad(NOFILE());
          var r = await fetch(OrbTheme.hostUrl('/asset?sha256=' + h));
          if (!r || !r.ok) return bad(NOFILE());
          var bytes = new Uint8Array(await r.arrayBuffer());
          if (toHex(await crypto.subtle.digest('SHA-256', bytes)) !== h) return bad(PARTIAL());
          return { ok: true, url: asset.prefix + ',' + toB64(bytes), name: asset.name, sha256: asset.sha256, kind: asset.kind, mediaType: asset.mediaType };
        } catch (e) { return bad(NOFILE()); }
      },
    };
  })();

  // a file the browser saves: the one download every editor's export goes through
  OrbTheme.download = function (blob, name) {
    var a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
  };
  /* a file saved where the person chooses (§8.1 ruling 6): the browser's Save dialog where it
   * has one (the app window's Chrome does: 127.0.0.1 is a secure context), else the download.
   * Answers 'saved', 'downloaded', or 'cancelled' when the dialog was closed. */
  OrbTheme.saveFile = async function (blob, name) {
    if (typeof root.showSaveFilePicker !== 'function') { OrbTheme.download(blob, name); return 'downloaded'; }
    var fh;
    try {
      fh = await root.showSaveFilePicker({ suggestedName: name, types: [{ description: W('session.orb-theme'), accept: { 'application/octet-stream': ['.orbtheme'] } }] });
    } catch (e) {
      if (e && e.name === 'AbortError') return 'cancelled';
      OrbTheme.download(blob, name); return 'downloaded';
    }
    var w = await fh.createWritable(); await w.write(blob); await w.close();
    return 'saved';
  };

  OrbTheme.session = function (host) {
    var api = {
      undoStack: [], redoStack: [],
      snap: null, snapAt: 0,       // the newest snapshot, and when the burst it belongs to began
      restoring: false,
      orbNote: '',                 // set by boot() when the orb's app is behind the hub's
      lastMade: null,              // the older release a design just opened was made by, else null
      opening: null,               // while a design is on its way in, the line saying so; else null
      opened: null,                // under a host that saves by id: the site design this holds, {id, name}
      sharedName: null,            // the shared name a design was opened under, while it stands
    };
    var lib = [];
    // the library name the design on screen is saved under on a hub (a site's is api.opened's)
    var ownName = null;
    var say = function (s) { host.say(s); };
    var keys = function () { return host.keys(); };
    var burstMs = function () { return host.burstMs ? host.burstMs() : 600; };
    var undoMax = function () { return host.undoMax ? host.undoMax() : 100; };
    var download = function (blob, name) { return (host.download || OrbTheme.download)(blob, name); };
    // ?shared=<design id> (a site's shared link): the id, when this page was opened for one
    var sharedOf = function (q) {
      var s = (q && q.get('shared')) || '';
      return OrbTheme.hostInfo().kind === 'web' && /^[A-Za-z0-9_-]{22}$/.test(s) ? s : null;
    };
    /* An open is a fetch and a decode, megabytes off an orb's card for a converted theme, and
     * until it lands the start sheet's presets sit under the pointer: a click there picks a dial
     * the open then overwrites. The editor covers itself while api.opening holds a line. Every
     * open clears it however it ends. The hub's Edit door (?theme=) and ?entry= start covered:
     * the fonts and the library load before boot reaches the open. */
    var opening = function (line) { api.opening = line || null; host.set({}); };
    (function () {
      var q = null; try { q = new URLSearchParams(root.location.search); } catch (e) { q = null; }
      if (!q) return;
      if (sharedOf(q)) api.opening = W('session.opening-the-shared-design');
      else if (/^[A-Za-z0-9_.-]{1,64}$/.test(q.get('theme') || '')) api.opening = (OrbTheme.hostInfo().kind === 'web' ? W('session.opening-the-design') : (q.get('src') === 'shelf' ? W('session.opening-the-theme-s-design-from-the') : W('session.opening-the-theme-s-design-from-the-2')));
      else if (q.get('entry')) api.opening = W('session.opening-get-from-the-library', { get: q.get('entry') });
    })();

    /* design §6.5 point 1: the schema this editor reads and the one its editor.json names are
     * one fact stated twice, so the build stamps the latter beside the release and a session
     * that disagrees with itself never starts. No stamp (an unpackaged editor, an app built
     * before the SDK wrote one, a node suite) and a stamp with no schema both skip it. */
    var stamp = root && typeof root.__ORB_APP === 'object' ? root.__ORB_APP : null;
    if (stamp && stamp.schema !== undefined && stamp.schema !== host.schema())
      throw refusal('session.this-editor-reads-design-schema', { schema: host.schema(), schemax: stamp.schema }, 'this editor reads design schema ' + host.schema() + ', but its editor.json says ' + stamp.schema + ': the two must agree — set editor.json’s schema to the editor’s and rebuild the app');

    api.slug = function () {
      var q = null; try { q = new URLSearchParams(location.search); } catch (e) { q = null; }
      var a = q && q.get('app');
      return a && /^[a-z0-9_-]{1,32}$/i.test(a) ? a : host.slug;
    };
    // the release the region build stamped (window.__ORB_APP), or 'dev' for an unpackaged editor
    api.version = function () { var a = typeof root !== 'undefined' && root.__ORB_APP; return (a && a.version) || 'dev'; };
    // the keys this browser held before K9: read once to move My designs, then dropped
    api.sessionKey = function () { return 'wc.session.' + api.slug(); };
    // the design a site's stale-editor refusal handed to this tab (orb-os-net §6.5)
    api.handoffKey = function () { return 'orb.handoff.' + api.slug(); };
    api.mineKey = function () { return 'wc.mine.' + api.slug(); };
    // the orb this page was served for: /editor/<ip>/<slug>/…, or null off the hub. Under a
    // web host there is no orb, and the site's library stands where the hub's does.
    api.hubOrb = function () {
      if (OrbTheme.hostInfo().kind === 'web') return { ip: null, slug: api.slug() };
      var m = /^\/editor\/(\d{1,3}(?:\.\d{1,3}){3})\/([a-z0-9_-]{1,32})\//i.exec(String((root.location && root.location.pathname) || ''));
      return m ? { ip: m[1], slug: m[2] } : null;
    };
    // a hub route's {ok, data} answer, or a throw carrying the hub's own sentence. A site's
    // refusal naming a newer editor (orb-os-net M1) rides on the throw as e.updated.
    var VER = /^v\d+\.\d+\.\d+$/;
    var hubJson = async function (path, opts) {
      var r = await fetch(path, opts), j = null;
      try { j = await r.json(); } catch (e) { j = null; }
      if (!r.ok || !j || j.ok === false) {
        var x = new Error(kitSaid(j) || (j && j.error) || W('session.the-hub-answered-status-2', { status: r.status }));
        x.status = r.status; x.refusal = j && typeof j === 'object' ? j : {};
        if (j && j.updated && typeof j.updated === 'object' && !Array.isArray(j.updated) &&
          typeof j.updated.version === 'string' && VER.test(j.updated.version)) x.updated = { version: j.updated.version };
        throw x;
      }
      return j.data;
    };

    /* ---- art by hash (orb-os-net W4b): under a host that sets the assets flag the site keeps
     * every image once, by its sha256, and a design carries refs (`orb-asset:<hex>`) plus a
     * top-level `orbAssets` sidecar instead of bytes. An open inflates the refs back to data
     * URLs, checking each answer's hash; a save sends what the session has already seen as refs
     * with their sidecar, and every other image inline for the site to upload — after which it
     * is known too, so the next save sends a ref. Never under the hub. */
    var known = new Map();                     // the exact data URL a save can send as a ref
    var b64 = function (bytes) {               // chunked: a megabyte image would overflow apply
      var s = '', CH = 32768;
      for (var i = 0; i < bytes.length; i += CH) s += String.fromCharCode.apply(null, bytes.subarray(i, i + CH));
      return btoa(s);
    };
    var unb64 = function (t) { var b = atob(t), u = new Uint8Array(b.length); for (var i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return u; };
    var hexOf = function (buf) { var u = new Uint8Array(buf), s = ''; for (var i = 0; i < u.length; i++) s += (u[i] < 16 ? '0' : '') + u[i].toString(16); return s; };
    var shaHex = async function (bytes) { return hexOf(await crypto.subtle.digest('SHA-256', bytes)); };
    var utf8Len = function (s) { try { return new TextEncoder().encode(s).length; } catch (e) { return s.length; } };
    // a string the site would store as an asset: a data URL whose base64 payload decodes clean
    // (re-encoding gives it back exactly) and holds at least 512 bytes; anything else stays put
    var assetOf = function (s) {
      if (typeof s !== 'string' || s.slice(0, 5) !== 'data:') return null;
      var c = s.indexOf(','); if (c < 0) return null;
      var prefix = s.slice(0, c);
      if (prefix.slice(-7) !== ';base64') return null;
      var pay = s.slice(c + 1), bytes = null;
      try { bytes = unb64(pay); } catch (e) { return null; }
      if (!bytes || bytes.length < 512 || b64(bytes) !== pay) return null;
      return { prefix: prefix, bytes: bytes };
    };
    var assetBytes = async function (h, source) {
      if (source) {
        var t = source.assets && typeof source.assets[h] === 'string' ? source.assets[h] : null;
        if (!t) throw refusal('session.the-bundle-is-missing-an-image', {}, 'the bundle is missing an image');
        try { return unb64(t); } catch (e) { throw refusal('session.the-bundle-is-missing-an-image', {}, 'the bundle is missing an image'); }
      }
      var r = await fetch(OrbTheme.hostUrl('/asset?sha256=' + h));
      if (!r.ok) throw refusal('session.could-not-fetch-an-image-of-this', { status: r.status }, 'could not fetch an image of this design (' + r.status + ')');
      return new Uint8Array(await r.arrayBuffer());
    };
    var putRefs = function (v, byRef) {
      if (Array.isArray(v)) { for (var i = 0; i < v.length; i++) { var x = v[i]; if (typeof x === 'string') { if (byRef.has(x)) v[i] = byRef.get(x); } else putRefs(x, byRef); } }
      else if (v && typeof v === 'object') { for (var k in v) { if (!Object.prototype.hasOwnProperty.call(v, k)) continue; var y = v[k]; if (typeof y === 'string') { if (byRef.has(y)) v[k] = byRef.get(y); } else putRefs(y, byRef); } }
      return v;
    };
    // a host document back in editor form: every ref replaced by the bytes it stands for, the
    // sidecar gone. `source` is a shared design bundle (its assets are base64 in the bundle);
    // without one the bytes come from the host, one fetch per image.
    var inflate = async function (o, source) {
      var list = o && Array.isArray(o.orbAssets) ? o.orbAssets : null;
      if (list) delete o.orbAssets;
      if (!list || !list.length) return o;
      var byRef = new Map();
      for (var i = 0; i < list.length; i++) {
        var e = list[i], h = e && typeof e.sha256 === 'string' ? e.sha256 : '';
        if (!/^[0-9a-f]{64}$/.test(h)) continue;
        if (typeof e.prefix !== 'string' || e.prefix.slice(-7) !== ';base64') continue;
        var bytes = await assetBytes(h, source);
        if (await shaHex(bytes) !== h) throw refusal('session.an-image-of-this-design-came-back', {}, 'an image of this design came back changed');
        var url = e.prefix + ',' + b64(bytes);
        known.set(url, { sha256: h, prefix: e.prefix, size: bytes.length });
        byRef.set('orb-asset:' + h, url);
      }
      return putRefs(o, byRef);
    };
    // the save body, walked in place: known data URLs become refs and their sidecar entries.
    // Returns the data URLs this save sent inline, so they join `known` once it landed.
    var refify = async function (body) {
      var strs = [];
      (function walk(v) {
        if (Array.isArray(v)) { for (var i = 0; i < v.length; i++) { var x = v[i]; if (typeof x === 'string') strs.push([v, i, x]); else walk(x); } }
        else if (v && typeof v === 'object') { for (var k in v) { if (!Object.prototype.hasOwnProperty.call(v, k)) continue; var y = v[k]; if (typeof y === 'string') strs.push([v, k, y]); else walk(y); } }
      })(body);
      var side = new Map(), fresh = new Map();
      for (var j = 0; j < strs.length; j++) {
        var s = strs[j][2], e = known.get(s);
        if (e) {
          side.set(e.sha256, { sha256: e.sha256, prefix: e.prefix, size: e.size });
          strs[j][0][strs[j][1]] = 'orb-asset:' + e.sha256;
          continue;
        }
        var a = assetOf(s);
        if (!a) continue;
        if (!fresh.has(s)) fresh.set(s, { sha256: await shaHex(a.bytes), prefix: a.prefix, size: a.bytes.length });
      }
      if (side.size) body.orbAssets = Array.from(side.values()).sort(function (a, b) { return a.sha256 < b.sha256 ? -1 : a.sha256 > b.sha256 ? 1 : 0; });
      else delete body.orbAssets;
      return Array.from(fresh, function (kv) { return [kv[0], kv[1]]; });
    };

    /* the design's own fields, and beside them the envelope's palette (clock-yes-items-design §5:
     * Your colours, the host's when it keeps one, host.palette()): editor data that no bake reads,
     * so a document without one is exactly what it was, and an older editor drops the key */
    var contentOf = async function (withArt) {
      var c = await host.content(withArt), pal = typeof host.palette === 'function' ? host.palette() : null;
      if (!pal) return c;
      var o = Object.assign({}, c); o.palette = pal; return o;
    };

    /* ---- history. A snapshot is the named keys' values by reference: an editor that
     * replaces the value an edit touches makes a snapshot free and a changed key one !==. */
    api.snapOf = function (st) { var o = {}; keys().forEach(function (k) { o[k] = st[k]; }); return o; };
    api.snapSame = function (a, b) { return !!a && !!b && keys().every(function (k) { return a[k] === b[k]; }); };
    // call on every update: a changed design is an undo step, or joins the burst it is part of
    api.track = function () {
      if (!host.ready()) return;
      var cur = api.snapOf(host.state());
      if (!api.snap) {
        api.snap = cur;
        // the design just put on screen is the journal's base: taken once the app holds it
        if (jn && !jn.base) { var J = jn; clearTimeout(J.baseT); J.baseT = setTimeout(function () { jTakeBase(J); }, 0); jTouch(); }
        return;
      }
      if (api.snapSame(cur, api.snap)) return;
      var now = Date.now();
      jTouch(api.restoring ? null : 'edit');
      if (api.restoring) api.restoring = false;
      else {
        if (now - api.snapAt > burstMs() || !api.undoStack.length) { api.undoStack.push(api.snap); if (api.undoStack.length > undoMax()) api.undoStack.shift(); }
        api.redoStack = [];
      }
      api.snap = cur; api.snapAt = now;
    };
    // a design opened or picked up is where the session's history starts (the first update adopts it)
    // o: {from: 'template:<key>' | 'blank'} for a fresh design, whose journal is the app's unsaved
    // slot; without it the design opened keeps no journal until its opener anchors one
    api.restart = function (o) {
      api.snap = null; api.undoStack = []; api.redoStack = [];
      // v1.9.7: a fresh design is nobody's yet. The design it replaced kept its id here, so under a
      // site a Start over's first save went to that design (now a rename of it, renaming renames)
      if (o && typeof o.from === 'string') { api.opened = null; ownName = null; jBegin({ from: /^(blank|template:[A-Za-z0-9_.-]{1,64})$/.test(o.from) ? o.from : 'blank' }); }
      else { ownName = null; jDrop(); }
    };
    // a replayed step's document is opened through the app's own apply (P1-8c), a snapshot restored
    var restore = function (snap, text) {
      if (snap && snap[J_MARK]) { restoreMarked(snap, text); return; }
      api.restoring = true; api.snapAt = 0; host.restore(snap, text);
    };
    api.undo = function () {
      if (!api.undoStack.length) { say(W('session.nothing-to-undo')); return; }
      var prev = api.undoStack.pop(); api.redoStack.push(api.snap || api.snapOf(host.state()));
      restore(prev, (api.undoStack.length ? W('session.undone') : W('session.undone-back-to-where-this-session')));
      jTouch('undo');
    };
    api.redo = function () {
      if (!api.redoStack.length) { say(W('session.nothing-to-redo')); return; }
      var next = api.redoStack.pop(); api.undoStack.push(api.snap || api.snapOf(host.state()));
      restore(next, W('session.redone'));
      jTouch('redo');
    };

    /* ---- the library (K10): the app's entries on the hub, one per name. The list is fetched
     * and kept (a sheet that lists it renders every frame). An entry is
     *   {name, state: 'draft'|'theme'|'changed', at, draft: {at, appVersion, extra}|null,
     *    theme: {stem, made_with, can_reopen, stale}|null, ...draft.extra}
     * Off the hub there is no library, and the theme download is the way to take one along. */
    var app = function () { return '?app=' + encodeURIComponent(api.slug()); };
    var offHub = W('session.the-library-is-kept-on-the-hub-open');
    var err = function (e) { return e && e.message ? e.message : String(e); };
    var extrasOf = function (x) { var o = {}; Object.keys(x).forEach(function (k) { if (k !== 'name' && k !== 'doc' && k !== 'at') o[k] = x[k]; }); return o; };
    /* Orb Manager's own copy of an app's editor, opened with no orb (orb-os-net ruling 32):
     * /editor/hub/<slug>/ is a hub page whose library is the hub's, with no orb behind it.
     * It answers what a web host answers, {ip: null, slug}. */
    var hubOrbOfPath = api.hubOrb;
    api.hubOrb = function () {
      var o = hubOrbOfPath();
      if (o || OrbTheme.hostInfo().kind === 'web') return o;
      var m = /^\/editor\/hub\/([a-z0-9_-]{1,32})\//i.exec(String((root.location && root.location.pathname) || ''));
      return m ? { ip: null, slug: m[1] } : null;
    };
    var saveDraft = async function (name, doc, extra, asNew, ver) {
      var flags = OrbTheme.hostInfo();
      var body = Object.assign({}, doc, { saved: { extra: extra || {} } });
      var fresh = [];
      if (flags.assets) { body = JSON.parse(JSON.stringify(body)); fresh = await refify(body); }
      var saveAs = asNew || (flags.designIds && (!api.opened || !api.opened.id));
      /* R7 (motion-preview-design.md): a Save As from an opened design records its lineage, so the
       * site can tell whose copy this is. The pair rides BEFORE the name: a query's order means
       * nothing to the door, which reads `from` by name, and it means everything to the shape of a
       * save's url, which ends as it always ended. A Save As of nothing opened — the first save of
       * a new design — says no from at all, exactly as it did before R7. */
      var from = flags.designIds && saveAs && api.opened && api.opened.id
        ? '&from=' + encodeURIComponent(api.opened.id) : '';
      var u = OrbTheme.hostUrl('/design/save') + app() + from + '&name=' + encodeURIComponent(name);
      // v1.9.7 (owner 2026-11-27, renaming renames): under a site, a save of the design this page
      // holds under another name says rename=1, and the site renames THAT design (its id, its
      // versions); a site that predates it reads no rename and answers as it always has
      if (flags.designIds) u += saveAs ? '&saveAs=1' : '&id=' + encodeURIComponent(api.opened.id) + (name !== api.opened.name ? '&rename=1' : '');
      // P1-8a: a save over the entry this design continues names its stamp, so a save made
      // elsewhere since is refused rather than overwritten; a save of the unsaved new design
      // ends the unsaved slot's journal in the same request. The entry a site's save writes is the
      // one opened, under whatever name it is saved now; the hub's is the one of that name.
      var keeps = jn && !jn.dead && jallowed && jstore === 'yes';
      var over = flags.designIds && !saveAs ? api.opened.name : name;
      if (keeps && jn.name === over && jn.rev && !saveAs) u += '&rev=' + jn.rev;
      if (keeps && !jn.name) u += '&unsaved=1';
      // Y1b: "Save this version" is this save, kept as a named, pinned version as well
      if (ver) u += '&version=named&label=' + encodeURIComponent(ver.label || '');
      var data = await hubJson(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      // the design the site wrote (the one opened, renamed or not; a new one for a copy): from now
      // on this is that design, under the name it was saved by
      if (flags.designIds && data && typeof data.design === 'string' && data.design) api.opened = { id: data.design, name: name };
      ownName = name;
      for (var i = 0; i < fresh.length; i++) known.set(fresh[i][0], fresh[i][1]);
      return data;
    };
    api.library = function () { return lib.slice(); };
    api.libraryEntry = function (nm) { return lib.find(function (e) { return e.name === nm; }) || null; };
    api.libraryRefresh = async function () {
      if (!api.hubOrb()) { lib = []; return false; }
      try {
        var l = await hubJson(OrbTheme.hostUrl('/library/entries') + app());
        lib = (Array.isArray(l) ? l : []).map(function (e) { return Object.assign({}, (e.draft && e.draft.extra) || {}, e); });
      } catch (e) { say(W('session.the-library-could-not-be-read', { why: err(e) })); return false; }
      host.set({});
      return true;
    };
    /* a site that refuses a save because its editor was updated carries the design into the newer
     * one (orb-os-net §6.5): the document rides this tab's sessionStorage, the tab reloads into the
     * version the site named, and that editor opens what it finds there. The url keeps the pathname
     * and drops the query on purpose: the new page opens the stash, not what ?theme= names. */
    var handoffUrl = function (to) {
      var p = String((root.location && root.location.pathname) || ''), s = p.indexOf('/', 1), seg = s < 0 ? p.slice(1) : p.slice(1, s);
      if (!VER.test(seg)) return '/' + to + '/';
      return s < 0 ? '/' + to : '/' + to + p.slice(s);
    };
    // false when the design cannot be carried: no sessionStorage, or one the document is too big for
    var handoff = function (to, entry) {
      var ss = null; try { ss = root.sessionStorage; } catch (e) { ss = null; }
      if (!ss || typeof ss.setItem !== 'function') return false;
      try {
        ss.setItem(api.handoffKey(), JSON.stringify({ format: 1, app: api.slug(), to: to, from: api.version(),
          name: entry.name, doc: entry.doc, extra: extrasOf(entry), opened: api.opened || null, at: Date.now() }));
      } catch (e) { return false; }
      return true;
    };
    /* S3b: the hub refuses a name being chosen now when it is outside the basic characters,
     * and when it would put two names on the one stem the orb files by. The editor asks the
     * same two questions before it posts, in the hub's own words, so the owner reads a
     * sentence instead of a failed save — and a name the library already holds exactly is
     * not a new one, whatever characters it is spelled with. */
    var NAME_CHARS = W('session.a-design-s-name-can-use-only-letters');
    var NAME_BASIC = /^[A-Za-z0-9 ._-]+$/;
    var NAME_HANDLE = /^[a-z][a-z0-9_-]{2,23}$/;
    var NAME_SEP = ' by @';
    api.checkName = function (nm) {
      var n = String(nm == null ? '' : nm).trim();
      if (!n) return W('session.a-design-needs-a-name');
      var i = n.indexOf(NAME_SEP);
      if (i >= 0) {
        var part = n.slice(0, i);
        if (!part || !NAME_BASIC.test(part) || !NAME_HANDLE.test(n.slice(i + NAME_SEP.length))) return NAME_CHARS;
      } else if (!NAME_BASIC.test(n)) return NAME_CHARS;
      if (api.libraryEntry(n)) return null;
      var fold = lib.filter(function (x) { return String(x.name).toLowerCase() === n.toLowerCase(); })[0];
      if (fold) return W('session.a-design-called-name-is-already-in', { name: fold.name, slug: api.slug() });
      return null;
    };
    /* fu2-4: the basic-character rule is newer than some names the library already holds, and
     * such an entry is the owner's own design: saving it must not dead-end on the refusal above.
     * The studio offers a rename instead — pre-filled with the nearest name the rule accepts,
     * computed here from the old name and this app's library — and the save posts through the
     * normal checked door under the new name. The hub's rule does not move. */
    var NAME_FALLBACK = 'design';              // the app's default name, when folding leaves nothing
    var NAME_TRIES = 1000;                     // the site's remix bound (library.ts REMIX_NAME_TRIES)
    var NAME_MAX = 64;                         // designs.go's designName bound, in runes
    var nameCut = function (s) { var a = Array.from(s); return a.length > NAME_MAX ? a.slice(0, NAME_MAX).join('') : s; };
    var nameTrim = function (s) { return s.replace(/ {2,}/g, ' ').replace(/^[ .]+/, '').replace(/[ .]+$/, ''); };
    // the hub's rule turned around: the basic name closest to the one the owner chose — accents
    // folded where a basic letter stands behind them, separators as word boundaries, everything
    // else dropped — then the remix suffix, case-insensitively, until the library does not hold it
    var nameFold = function (s) {
      s = String(s == null ? '' : s);
      try { s = s.normalize('NFD').replace(/[\u0300-\u036f]/g, ''); } catch (e) { /* no normalize: the filter drops what it cannot fold */ }
      return nameTrim(s.replace(/[\/\\:*?"<>|\s]+/g, ' ').replace(/[^A-Za-z0-9 ._-]/g, ''));
    };
    var nameUnique = function (base) {
      var held = function (n) { return lib.some(function (x) { return String(x.name).toLowerCase() === n.toLowerCase(); }); };
      var cand = base;
      for (var k = 2; held(cand) && k <= NAME_TRIES; k++) {
        cand = Array.from(base).slice(0, Math.max(0, NAME_MAX - String(k).length - 1)).join('').replace(/[ .]+$/, '') + ' ' + k;
      }
      return cand;
    };
    api.renameSuggest = function (oldName) {
      var cand = nameUnique(nameCut(nameFold(oldName) || NAME_FALLBACK));
      // always valid and never empty, in the hub's own words: a suggestion that is not, once
      // (the cap bound with a thousand names held) retries from the fallback, and the prompt
      // refuses the accept whatever it is
      if (api.checkName(cand)) cand = nameUnique(NAME_FALLBACK);
      return cand;
    };
    /* v1.9.7 (owner 2026-11-27): a name already used asks, never suffixes silently. The design on
     * screen may keep its own name in any case (a site renames it; on a hub it is the entry it
     * was opened from); any other entry of the library under that name, ignoring case, is another
     * design, and saving under it asks "You already have a design called …. Save as …?" with the
     * nearest free name in the field. */
    var foldName = function (n) { return String(n == null ? '' : n).toLowerCase(); };
    api.savedName = function () {
      if (OrbTheme.hostInfo().designIds) return api.opened && api.opened.id ? api.opened.name : null;
      return ownName;
    };
    // all: the design on screen counts too (a copy of it is another design)
    api.nameHeld = function (nm, all) {
      var web = OrbTheme.hostInfo().designIds, oid = api.opened && api.opened.id, own = api.savedName();
      return lib.filter(function (e) {
        if (foldName(e.name) !== foldName(nm)) return false;
        if (all) return true;
        return web ? !(oid && e.design === oid) : !(own && e.name === own);
      })[0] || null;
    };
    // the prompt's own check: the basic-character rule, and a name another design holds
    var freeNameWhy = function (v, all) {
      var held = api.nameHeld(v, all);
      if (held) return W('session.you-already-have-name', { name: held.name });
      var why = api.checkName(v);
      // the fold refusal is for another entry's spelling; on a site the design's own is no clash
      return why && !(!all && why !== NAME_CHARS && api.savedName() && foldName(v) === foldName(api.savedName()) && OrbTheme.hostInfo().designIds) ? why : null;
    };
    // the entry under another name: the host renames the design on screen and builds it again, so
    // the file carries the name it is saved under; a host with no such seam renames the entry only
    var withName = async function (entry, to) {
      if (typeof host.renameTo === 'function') {
        var e = await host.renameTo(to);
        if (e && typeof e === 'object' && e.doc) return Object.assign({}, e, { name: to });
      }
      return Object.assign({}, entry, { name: to });
    };
    // the clash question, answered: the name chosen (its own design's entry, built again), or null
    var askClash = async function (entry, held, suggest, all) {
      var check = function (v) { return freeNameWhy(v, all); };
      var sug = suggest && !check(suggest) ? suggest : api.renameSuggest(entry.name);
      var to = await api.renamePrompt({ title: W('session.clash-title'), bodyOf: function (v) { return W('session.clash-body', { name: held, suggest: v || sug }); },
        accept: W('session.clash-save'), label: W('session.new-design-name'), suggest: sug, check: check });
      if (to == null) return null;
      to = String(to).trim();
      return to ? await withName(entry, to) : null;
    };
    // one prompt at a time: a second Save while one stands waits on the first, not a second sheet
    var renameOpen = null;
    api.renamePrompt = function (o) {
      if (renameOpen) return renameOpen;
      var p = typeof host.renamePrompt === 'function'
        ? Promise.resolve(host.renamePrompt(o))
        : domRenamePrompt(o);
      var settled = p.then(function (v) { if (renameOpen === settled) renameOpen = null; return v; },
                            function (e) { if (renameOpen === settled) renameOpen = null; throw e; });
      renameOpen = settled;
      return settled;
    };
    // the sheet, in the studio's own modal classes. The refusal sentence stands in the body with
    // the suggestion in the field; an edit the rule refuses says so in the field's own words and
    // keeps the sheet open. Enter accepts, Escape and a click outside cancel.
    function domRenamePrompt(o) {
      return new Promise(function (res) {
        var d = root && root.document;
        if (!d || !d.createElement) { res(null); return; }
        var done = function (v) { d.removeEventListener('keydown', onKey, true); if (box.parentNode) box.parentNode.removeChild(box); res(v); };
        var onKey = function (ev) {
          if (ev.key === 'Escape') { ev.preventDefault(); done(null); }
          else if (ev.key === 'Enter') { ev.preventDefault(); accept(); }
        };
        var check = typeof o.check === 'function' ? o.check : api.checkName;
        var accept = function () {
          var v = inp.value.trim();
          var why = check(v);
          if (why) { note.textContent = why; note.style.color = 'var(--danger)'; btn.disabled = true; return; }
          done(v);
        };
        var box = d.createElement('div');
        box.className = 'st-modal st-rename';
        box.setAttribute('role', 'dialog');
        box.setAttribute('aria-modal', 'true');
        box.setAttribute('aria-label', o.title || W('session.rename-to-save'));
        var card = d.createElement('div');
        var title = d.createElement('div');
        title.className = 'st-mtitle';
        title.textContent = o.title || W('session.rename-to-save');
        var body = d.createElement('div');
        body.className = 'st-mbody';
        var bodyOf = typeof o.bodyOf === 'function' ? o.bodyOf : function () { return o.body || W('session.from-is-already-in-the-library-so-it', { from: o.from, namechars: NAME_CHARS }); };
        body.textContent = bodyOf(o.suggest);
        var inp = d.createElement('input');
        inp.type = 'text';
        inp.setAttribute('aria-label', o.label || W('session.new-design-name'));
        // no stylesheet rule is borrowed from the studio here: the sheet is the session's own,
        // so it carries its own frame, in the studio's colours (the .st-num tokens, bigger)
        inp.style.cssText = 'width:100%;box-sizing:border-box;margin-top:12px;padding:7px 9px;font:13px var(--mono);' +
          'background:var(--well);color:var(--fg);border:1px solid var(--line);border-radius:6px';
        inp.value = o.suggest;
        var note = d.createElement('div');
        note.className = 'st-hint';
        var foot = d.createElement('div');
        foot.className = 'st-mfoot';
        var cancel = d.createElement('button');
        cancel.textContent = W('studio.cancel');
        cancel.onclick = function () { done(null); };
        var btn = d.createElement('button');
        btn.className = 'ui-primary';
        btn.textContent = o.accept || W('session.rename-and-save');
        btn.onclick = accept;
        var sync = function () {
          var v = inp.value.trim(), why = check(v);
          btn.disabled = !!why; body.textContent = bodyOf(v);
          // a name another design holds is said as it is typed, not only on the accept
          note.textContent = why && api.nameHeld(v) ? why : ''; note.style.color = note.textContent ? 'var(--danger)' : '';
        };
        inp.oninput = sync;
        foot.appendChild(cancel); foot.appendChild(btn);
        card.appendChild(title); card.appendChild(body); card.appendChild(inp); card.appendChild(note); card.appendChild(foot);
        box.appendChild(card);
        box.onclick = function (ev) { if (ev.target === box) done(null); };
        d.addEventListener('keydown', onKey, true);
        d.body.appendChild(box);
        sync();
        inp.focus();
        if (inp.select) inp.select();
      });
    }
    // entry: {name, doc, ...anything the app lists by}. A draft under a theme's name sits beside
    // it as that theme's unsent changes; under a draft's name it replaces it.
    // quiet (Send to orb's first step): no line unless it fails, so the send's own lines stand
    // asNew: always a new design, whatever this session was opened from (Save As, and a renamed
    // Save under a host that saves by id — the site makes the new design and answers its id)
    // asked: the clash question was answered already for this save (never asked twice for one press)
    var saveEntry = async function (entry, quiet, asNew, ver, asked) {
      api.saveRefused = '';
      if (!api.hubOrb()) { if (!quiet) say(W('session.not-saved-offhub', { offhub: offHub })); return false; }
      var bad = api.checkName(entry.name);
      if (bad === NAME_CHARS && api.libraryEntry(entry.name) && !quiet) {
        // fu2-4: this name is the design's own, older than the rule — a rename sheet, not a dead
        // end. Quiet (Send to orb's first step) keeps the old silent refusal: a send does not
        // stop behind a modal. The renamed save is a Save As, whatever this session opened from.
        var to = await api.renamePrompt({ from: entry.name, suggest: api.renameSuggest(entry.name) });
        if (to == null) { say(W('session.rename-cancelled-nothing-saved')); return false; }
        to = String(to).trim();
        if (!to || to === entry.name) { if (!quiet) say(W('session.not-saved-bad', { bad: bad })); return false; }
        if (!await saveEntry(await withName(entry, to), false, true, null, true)) return false;
        var held = api.libraryEntry(to);
        say(held && held.state === 'changed' ? W('session.renamed-and-saved-as-unsent-changes', { to: to }) : W('session.renamed-and-saved-as-a-draft', { to: to }));
        return true;
      }
      // v1.9.7: a name another of the owner's designs holds asks first, and nothing is written
      // until it is answered. A send's quiet first step does not stop behind a sheet: it says so.
      // On a hub a save files by name, and a design that names no entry of its own (a fresh one, a
      // card's theme) saved under an entry's name is that entry's next draft, as it always was: only a
      // rename of the entry on screen, or a copy, asks there.
      var askable = asNew || OrbTheme.hostInfo().designIds || (api.savedName() && api.savedName() !== entry.name);
      var other = asked || !askable ? null : api.nameHeld(entry.name, !!asNew);
      if (other) {
        // the send stops on it (api.saveRefused): a keep by this name would fold into that design
        if (quiet) { api.saveRefused = 'name-held'; say(W('session.not-saved-name-held', { name: other.name })); return false; }
        var chosen = await askClash(entry, other.name, null, !!asNew);
        if (!chosen) { say(W('session.not-saved-name-kept', { name: entry.name })); return false; }
        return saveEntry(chosen, quiet, asNew, ver, true);
      }
      // a site renames its own design in any case; the fold refusal there is for another's spelling
      if (bad && OrbTheme.hostInfo().designIds && !asNew && api.savedName() && foldName(entry.name) === foldName(api.savedName()) && bad !== NAME_CHARS) bad = null;
      if (bad) { if (!quiet) say(W('session.not-saved-bad', { bad: bad })); return false; }
      var saved, wasSlot = !!jn && !jn.dead && !jn.name, before = api.savedName();
      try { saved = await saveDraft(entry.name, entry.doc, extrasOf(entry), asNew, ver); }
      catch (e) {
        // the site's answer to a name it holds for another design (one this page's list did not
        // know yet): the same question, with the free name the site suggests, asked once
        if (e && e.status === 409 && e.refusal && typeof e.refusal.suggest === 'string' && !quiet && !asked) {
          var pick = await askClash(entry, typeof e.refusal.taken === 'string' ? e.refusal.taken : entry.name, e.refusal.suggest, !!asNew);
          if (!pick) { say(W('session.not-saved-name-kept', { name: entry.name })); return false; }
          return saveEntry(pick, quiet, asNew, ver, true);
        }
        if (ver) { say(W('session.version-not-kept-why', { why: err(e) })); return false; }
        // the share lock's backstop (editor-save §2.4): the caller reads the lock again and shows it
        if (e && e.status === 409 && e.refusal && e.refusal.code === 'design_locked') {
          api.saveRefused = 'locked';
          say(W('session.save-locked-refused'));
          return false;
        }
        if (e && e.status === 409 && e.refusal && Object.prototype.hasOwnProperty.call(e.refusal, 'at')) {
          say(W('session.not-saved-name-was-saved-elsewhere', { name: entry.name }));
          return false;
        }
        // a site's stale refusal is the one that costs nothing: hand the design to the new editor
        var to = OrbTheme.hostInfo().kind === 'web' && e && e.updated ? e.updated.version : null;
        if (!to) { say(W('session.not-saved-why', { why: err(e) })); return false; }
        if (!handoff(to, entry)) { say(W('session.not-saved-why-and-this-design-is-too', { why: err(e) })); return false; }
        say(W('session.not-saved-why-reopening-your-design', { why: err(e), to: to }));
        root.location.replace(handoffUrl(to));
        return false;
      }
      await api.libraryRefresh();
      await jSaved(entry.name, saved, wasSlot);
      api.versionsRev++;
      // BF9: the site keeps this design's bake, so bake it now in the background and post it.
      // Not awaited: a save is never held up by the bake, and its own line stays on screen.
      api.postBake(entry, saved, quiet);
      if (quiet) return true;
      var vs = await versionsQuiet(entry.name);
      if (ver) {
        var top = vs && vs.versions && vs.versions[0];
        say(W('session.kept-label-as-a-version-of-name', { label: top ? top.label : '', name: entry.name }));
        return true;
      }
      var e = api.libraryEntry(entry.name);
      var line = e && e.state === 'changed' ? W('session.saved-as-unsent-changes', { name: entry.name }) : W('session.saved-as-a-draft', { name: entry.name });
      // a rename said as one: the site's is the same design; the hub files by name, so its old entry stays
      if (before && before !== entry.name && !asNew) line = OrbTheme.hostInfo().designIds ? W('session.renamed-and-saved', { from: before, to: entry.name }) : W('session.saved-name-old-stays', { name: entry.name, from: before });
      say(vs && versionsFull(vs) ? W('session.line-every-version-is-pinned', { line: line }) : line);
      return true;
    };
    /* ---- BF9 (owner ruling Q5, 2026-11-24): the site keeps the bake ----
     * The site holds one baked theme per design so a Send needs no editor page open. The editor
     * is the only thing that can make that bake, so every explicit save on a site bakes again in
     * the background — the save's own line already stands and nothing waits here — and posts the
     * result to the site's bake door:
     *   POST /studio-api/theme/bake?app=<app>&design=<id>&version=<n>&sha256=<hex>[&kind=credited]
     * with the .orbtheme bytes as the body, under the design's own name and, when the design is
     * shared, under the credited name `<name> by @<handle>` the site gave it (BF19). The journal's
     * autosave steps are not saves and never come through here; a hub — Orb Manager's own
     * /editor/hub/ page included — has no such door, so only a `web` host posts. A bake or a post
     * that fails costs one status line and nothing else: Send still bakes for itself. The design is
     * remembered as owed, and the next explicit save tries it again; a save that posts clears it. */
    var bakeOwed = {}, bakeGoing = null;        // owed: design id -> the newest version not yet posted
    /* C-2 (motion-design.md §5): the motion strips beside the bake that stands kept, to the
     * door beside the bake's, for whoever may keep this design's bake — the same session, so the
     * same answer. The parts in the order the site reads them: the meta first as JSON, then each
     * strip the recorder kept, typed by the meta rather than by the bytes. No Content-Type of
     * ours: the browser sets the boundary. It never retries and it never speaks: the save and
     * the kept bake already stand, and a motion that does not land means no motion until the
     * next bake, which is a thing the author never sees. */
    var postMotion = async function (m, credited, design, version) {
      if (!m || !m.meta || typeof FormData !== 'function' || typeof Blob !== 'function') return false;
      var fd = new FormData();
      fd.append('meta', new Blob([JSON.stringify(m.meta)], { type: 'application/json' }));
      ['card', 'page'].forEach(function (kind) {
        var at = m.meta[kind], px = m[kind];
        if (at && px && (at.type === 'webp' || at.type === 'png')) fd.append(kind, new Blob([px], { type: 'image/' + at.type }));
      });
      await fetch(OrbTheme.hostUrl('/theme/motion') + app() + '&design=' + encodeURIComponent(design) +
        '&version=' + version + (credited ? '&kind=credited' : ''), { method: 'POST', body: fd });
      return true;
    };
    api.postBake = async function (entry, saved, quiet) {
      if (OrbTheme.hostInfo().kind !== 'web' || !host.bake || !entry || !entry.name) return false;
      var id = (saved && typeof saved.design === 'string' && saved.design) ||
        (api.opened && api.opened.id) || '';
      var ent = api.libraryEntry(entry.name);
      // the version the site keys its one bake by: the save's answer, or the entry's revision
      var n = saved && Number.isInteger(saved.version) ? saved.version : Number((saved && saved.rev) || (ent && ent.at) || 0);
      if (!id || !(n > 0)) return false;             // no door to post to until the site names the design
      if (bakeGoing) { bakeOwed[id] = n; return true; }   // a bake is still out: this version joins the debt
      var own = entry.name;
      var credited = api.sharedName && api.sharedName !== own && api.sharedName.indexOf(NAME_SEP) > 0 ? api.sharedName : '';
      var was = api.sharedName;
      bakeGoing = (async function () {
        var why = '', strips;         // strips: the motion this run recorded, once (undefined: not asked)
        for (var k = 0; k < (credited ? 2 : 1); k++) {
          var kind = credited ? (k ? 'credited' : 'own') : 'own', want = kind === 'credited' ? credited : own;
          api.sharedName = kind === 'credited' ? credited : null;   // the bake names itself off this
          try {
            var bytes = await host.bake();
            if (bytes === null || bytes === undefined) throw new Error(String((host.state && host.state().status) || W('host.the-bake-did-not-finish')));
            var v = root.GorbBake && typeof root.GorbBake.verifyBundle3 === 'function' ? root.GorbBake.verifyBundle3(bytes) : null;
            var got = v ? String(v.name || (v.header && v.header.name) || '') : want;
            if (got !== want) throw refusal('session.the-bake-came-out-named-got', { got: got }, 'the bake came out named ' + got);
            var sha = await shaHex(bytes);
            var u = OrbTheme.hostUrl('/theme/bake') + app() + '&design=' + encodeURIComponent(id) +
              '&version=' + n + '&sha256=' + sha + (kind === 'credited' ? '&kind=credited' : '');
            await hubJson(u, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: bytes });
            /* C-2 (motion-design.md §5): beside a bake that stood, the motion strips, recorded
             * once per run and re-posted for the credited round unchanged — the same session, so
             * the same answer. What is said about a bake says nothing about them: this keep has no
             * voice at all, and a motion that does not land is no motion until the next bake. */
            if (strips === undefined) {
              try {
                strips = typeof host.motion === 'function' ? (await host.motion()) || null : null;
              } catch (e) { strips = null; }
            }
            if (strips) { try { await postMotion(strips, kind === 'credited', id, n); } catch (e) { /* silent by ruling */ } }
            if (Number(bakeOwed[id] || 0) <= n) delete bakeOwed[id];   // only clears up to what this posted
          } catch (e) {
            why = err(e);
            break;
          } finally {
            if (api.sharedName === (kind === 'credited' ? credited : null)) api.sharedName = was;
          }
        }
        bakeGoing = null;
        if (why) {
          bakeOwed[id] = Math.max(Number(bakeOwed[id] || 0), n);
          if (!quiet) say(W('session.couldn-t-prepare-the-quick'));   // one line, and the save stands
        }
        return !why;
      })();
      return true;
    };
    api.bakeOwed = function () { return Object.keys(bakeOwed); };
    api.saveDraft = function (entry, quiet) { return saveEntry(entry, quiet, false); };
    api.saveAs = function (entry, quiet) { return saveEntry(entry, quiet, true); };
    /* v1.9.7 (owner 2026-11-27): Save as a copy, its own act. A second design under a name asked
     * for (pre-filled "<name> copy", or the nearest free name), saved as a new design whatever this
     * page opened; the design it came from keeps what it had. Its journal is written first and let
     * go, so the copy's renaming is no step of the original's; from the save on, the page holds the
     * copy. A copy that does not save leaves the page on an unsaved new design. */
    api.saveCopy = async function (entry) {
      if (!api.hubOrb()) { say(W('session.not-saved-offhub', { offhub: offHub })); return false; }
      var check = function (v) { return freeNameWhy(v, true); };
      var base = nameCut(W('session.copy-name', { name: entry.name }));
      var sug = check(base) ? api.renameSuggest(base) : base;
      var to = await api.renamePrompt({ title: W('session.copy-title'), bodyOf: function () { return W('session.copy-body', { name: entry.name }); },
        accept: W('session.copy-save'), label: W('session.copy-label'), suggest: sug, check: check });
      if (to == null) { say(W('session.copy-cancelled')); return false; }
      to = String(to).trim();
      if (!to) { say(W('session.copy-cancelled')); return false; }
      if (jn && !jn.dead) { try { await api.journalKeep(); } catch (e) { /* the original's steps stay where they were kept */ } jDrop(); }
      var from = entry.name, copy = await withName(entry, to);
      var ok = await saveEntry(copy, false, true, null, true);
      if (ok) say(W('session.copied', { from: from, name: to }));
      else { api.opened = null; ownName = null; if (jallowed) jBegin({ from: 'blank' }); }
      return ok;
    };

    /* ---- the save flow (docs/specs/editor-save-design.md, owner 2026-11-28): "your changes are a
     * private draft until you press Save; Save is what other people and your orbs get". The top
     * bar's chip reads saveState(); Save (saveNow), Save as new design…, Discard unsaved changes, Use as
     * draft and a locked design's Edit a copy and Unlock are below. The journal stays the safety
     * net it was: nothing here writes it but through the saves it always followed. */
    api.current = null;            // the version the design is now ({n}), when the host keeps versions
    api.draftFrom = null;          // the older version the draft came from (Use as draft)
    api.lock = null;               // under a site: {locked, saves, orbs, name, design} of the design open
    // the version the design is now: the list's current row (the site's), else its newest (the hub's)
    api.readCurrent = async function () {
      var nm = api.savedName();
      var vs = nm ? await versionsQuiet(nm) : null;
      var rows = vs && vs.versions ? vs.versions : [];
      var cur = rows.filter(function (v) { return v.current === true; })[0] || (rows.length && rows[0].current === undefined ? rows[0] : null);
      api.current = cur && Number.isInteger(cur.n) ? { n: cur.n, versioned: cur.version !== false } : null;
      host.set({});
      return api.current;
    };
    // the chip: {saved, dirty, from, version, keptAt, warn, text} — `saved` false for a design never saved
    api.saveState = function () {
      var J = jn && !jn.dead ? jn : null, saved = !!api.savedName();
      // a version used as the draft is a draft from the moment it is on screen, before its step settles
      var dirty = !saved || api.draftFrom != null || (J ? J.steps.length > 0 : api.undoStack.length > 0);
      var js = J ? api.journalStatus() : null;
      return { saved: saved, dirty: dirty, from: dirty ? api.draftFrom : null, version: api.current ? api.current.n : null,
        keptAt: J && !J.nostore && J.keptAt && J.written === J.ver && J.steps.length ? J.keptAt : null,
        warn: js && js.warn ? js.text : '' };
    };
    // what a save that went through says: its version, and the version the draft came from
    var savedLine = async function (from) {
      api.draftFrom = null;
      var cur = await api.readCurrent();
      if (cur && cur.versioned === false) return W('session.save-all-places-pinned');
      if (!cur) return W('session.save-saved');
      return from ? W('session.save-saved-version-from', { n: cur.n, from: from }) : W('session.save-saved-version', { n: cur.n });
    };
    // Save: a new version of the design open (a locked one is Save as new design…)
    api.saveNow = async function (entry) {
      if (api.lock && api.lock.locked) return api.saveAsNew(entry, { prompt: true });
      var from = api.draftFrom;
      var ok = await saveEntry(entry, false, false);
      if (!ok) {
        // the save door's backstop: locked since this page opened it (another tab, the site)
        if (api.saveRefused === 'locked') { await api.readLock(); host.set({}); }
        return false;
      }
      say(await savedLine(from));
      return true;
    };
    // the first free name "<name> 2", "<name> 3"…: Edit a copy's, and Save as new design's suggestion
    api.copyName = function (nm) {
      var base = nameCut(String(nm || '').trim() || NAME_FALLBACK);
      for (var k = 2; k <= NAME_TRIES; k++) {
        var cand = Array.from(base).slice(0, Math.max(0, NAME_MAX - String(k).length - 1)).join('').replace(/[ .]+$/, '') + ' ' + k;
        if (!freeNameWhy(cand, true)) return cand;
      }
      return api.renameSuggest(base);
    };
    /* Save as new design… (o.prompt: the sheet asks the name) and Edit a copy (o.name: no sheet):
     * the draft becomes a new private design and the page holds it. The design it came from keeps
     * its last save; its journal (the draft, which moved) is cleared, so coming back to it does
     * not offer the same changes again (D4). */
    api.saveAsNew = async function (entry, o) {
      o = o || {};
      if (!api.hubOrb()) { say(W('session.not-saved-offhub', { offhub: offHub })); return false; }
      var was = api.savedName(), check = function (v) { return freeNameWhy(v, true); };
      var to = o.name;
      if (!to) {
        var sug = !was || entry.name === was ? api.copyName(was || entry.name) : (check(entry.name) ? api.copyName(entry.name) : entry.name);
        to = await api.renamePrompt({ title: W('session.save-new-title'), bodyOf: function () { return was ? W('session.save-new-body', { name: was }) : W('session.save-new-body-fresh'); },
          accept: W('session.save-new-save'), label: W('session.save-new-label'), suggest: sug, check: check });
        if (to == null) { say(W('session.save-new-cancelled')); return false; }
        to = String(to).trim();
        if (!to) { say(W('session.save-new-cancelled')); return false; }
      }
      if (jn && !jn.dead) { try { await api.journalKeep(); } catch (e) { /* the original's steps stay where they were kept */ } jDrop(); }
      var copy = await withName(entry, to);
      var ok = await saveEntry(copy, false, true, null, true);
      if (!ok) { api.opened = null; ownName = null; if (jallowed) jBegin({ from: 'blank' }); return false; }
      if (was && jallowed && jstore === 'yes') { try { await jclear(was); } catch (e) { /* the original's steps stay; it asks about them when opened */ } }
      api.lock = null; api.draftFrom = null;
      await api.readCurrent();
      say(o.name ? W('session.save-editing-copy', { name: to }) : W('session.save-new-saved', { name: to }));
      return true;
    };
    // Discard unsaved changes: the journal cleared and the last save opened again
    api.discard = async function () {
      var nm = api.savedName();
      if (!nm) return false;
      if (jn && !jn.dead) jDrop();
      if (jallowed && jstore === 'yes') { var cl = await jclear(nm); if (!cl.ok) { say(W('session.save-discard-failed', { why: cl.error || JW.hostSaid(cl.status) })); return false; } }
      var ok = await api.openEntry(nm);          // reads the lock and the current version again
      api.draftFrom = null;
      if (ok) say(W('session.save-discarded'));
      return ok;
    };
    // Use as draft: a version on screen as one undo step, the chip saying where it came from
    api.useVersion = async function (nm, v) {
      var ok = await api.openVersion(nm, v);
      if (!ok) return false;
      api.draftFrom = v.n;
      say(W('session.save-version-is-draft', { n: v.n }));
      host.set({});
      return true;
    };
    // the pins a design may hold: the site says it (nine of ten); a hub's editor keeps the same rule
    api.pinCap = function (vs) { return vs && vs.pinCap > 0 ? vs.pinCap : Math.max(0, ((vs && vs.cap) || 10) - 1); };
    /* the share lock, under a site (orb-os-net editor-save-site §2): read at open, so a locked
     * design says so before the first edit, and again when a save is refused as locked */
    api.readLock = async function () {
      api.lock = null;
      var id = api.opened && api.opened.id;
      if (OrbTheme.hostInfo().kind !== 'web' || !id) { host.set({}); return null; }
      try {
        var d = await hubJson(OrbTheme.hostUrl('/design/info') + app() + '&id=' + encodeURIComponent(id), { cache: 'no-store' });
        if (d && d.locked === true && api.opened && api.opened.id === id) {
          api.lock = { locked: true, saves: Number(d.saves) || 0, orbs: Number(d.orbs) || 0, name: typeof d.name === 'string' ? d.name : api.opened.name, design: id };
        }
      } catch (e) { api.lock = null; /* an older site, or not the owner's: nothing is locked here */ }
      host.set({});
      return api.lock;
    };
    // Unlock and edit (after the editor's own confirm): the site's studio lock door
    api.unlock = async function () {
      var L = api.lock;
      if (!L) return true;
      try { await hubJson(OrbTheme.hostUrl('/design/lock') + app() + '&id=' + encodeURIComponent(L.design), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ locked: false }) }); }
      catch (e) { say(W('session.save-unlock-failed', { why: err(e) })); return false; }
      api.lock = null;
      say(W('session.save-unlocked', { name: L.name }));
      host.set({});
      return true;
    };

    /* ---- named versions (clock-yes-items-design §2, Y1b): an entry keeps at most ten versions in
     * all, pinned ones included, on the hub (versions.go). An explicit save or a send keeps an
     * unnamed one; Save this version (an explicit save: the journal is cleared) a named, pinned
     * one. Opening a version puts it on screen as one undo step, and so one journal step, never
     * writing the version; Save over writes the version from what is on screen. A site keeps them
     * when its GorbHost says `versions` (orb-os-net v1.9.5: a signed-in studio session), under the
     * same routes; a site page without it says where its versions are kept, and off the hub there
     * are none. api.versionsRev moves on whenever versions may have changed, for a panel to refetch. */
    api.versionsRev = 0;
    api.versionsHere = function () { return !!api.hubOrb() && (OrbTheme.hostInfo().kind !== 'web' || OrbTheme.hostInfo().versions === true); };
    var vUrl = function (op, nm, q) {
      return OrbTheme.hostUrl(op ? '/library/version/' + op : '/library/versions') + app() + '&name=' + encodeURIComponent(nm) + (q || '');
    };
    var versionsFull = function (vs) { return vs.versions.length >= vs.cap && vs.versions.every(function (v) { return v.pinned; }); };
    var versionsQuiet = async function (nm) { if (!api.versionsHere()) return null; try { return await api.versions(nm); } catch (e) { return null; } };
    // {versions: [{n, label, pinned, at, appVersion, by, missing}], cap}, newest first; null off the hub
    api.versions = async function (nm) {
      if (!api.versionsHere()) return null;
      var v = await hubJson(vUrl('', nm));
      var out = { versions: Array.isArray(v && v.versions) ? v.versions : [], cap: v && v.cap > 0 ? v.cap : 10 };
      if (v && Number.isInteger(v.pinCap) && v.pinCap > 0) out.pinCap = v.pinCap;      // the site's nine-pin rule
      return out;
    };
    api.versionsFull = versionsFull;
    api.saveVersion = function (entry, label) {
      if (!api.versionsHere()) { say(W('session.versions-are-kept-on-the-hub')); return Promise.resolve(false); }
      return saveEntry(entry, false, false, { label: String(label || '').trim() });
    };
    var labelOf = function (v) { return v.label || W('session.version-n', { n: v.n }); };
    api.versionLabel = labelOf;
    // what is on screen becomes version v (a row of api.versions): one undo step, one journal step
    api.openVersion = async function (nm, v) {
      if (!api.versionsHere()) { say(W('session.versions-are-kept-on-the-hub')); return false; }
      var o = null;
      try {
        var r = await fetch(vUrl('get', nm, '&n=' + v.n));
        try { o = await r.json(); } catch (e) { o = null; }
        if (!r.ok || !o || o.ok === false) throw new Error(kitSaid(o) || (o && o.error) || W('session.the-hub-answered-status-2', { status: r.status }));
      } catch (e) { say(W('session.could-not-open-label-why', { label: labelOf(v), why: err(e) })); return false; }
      // a step of its own, never merged into an edit's burst: in the undo history, and in the
      // journal, whose edit still settling is settled first
      if (jn && !jn.dead && jn.pend && jn.pend.length) { clearTimeout(jn.settleT); await jSettle(jn); }
      api.snapAt = 0;
      var why = api.apply(o, W('session.a-version'));
      if (why) { say(W('session.could-not-open-label-why', { label: labelOf(v), why: why })); return false; }
      if (!api.lastMade) say(W('session.opened-label-undo-goes-back', { label: labelOf(v) }));
      api.sayOpened(W('session.quoted-label', { label: labelOf(v) }));
      return true;
    };
    var versionPost = async function (op, nm, q, body, done) {
      if (!api.versionsHere()) { say(W('session.versions-are-kept-on-the-hub')); return false; }
      try { await hubJson(vUrl(op, nm, q), body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body } : { method: 'POST' }); }
      catch (e) { say(W('session.version-not-changed-why', { why: err(e) })); return false; }
      api.versionsRev++;
      if (done) say(done);
      return true;
    };
    // rename (naming an unnamed version pins it), pin or unpin: o {label} and/or {pinned}
    api.labelVersion = function (nm, v, o) {
      var q = '&n=' + v.n + (o && typeof o.label === 'string' ? '&label=' + encodeURIComponent(o.label) : '') + (o && typeof o.pinned === 'boolean' ? '&pinned=' + (o.pinned ? 1 : 0) : '');
      var done = o && typeof o.label === 'string' ? W('session.renamed-the-version') : o && o.pinned ? W('session.pinned-label', { label: labelOf(v) }) : W('session.unpinned-label', { label: labelOf(v) });
      return versionPost('label', nm, q, null, done);
    };
    // Save over: the version's design becomes what is on screen, its number, name and pin kept
    api.putVersion = async function (nm, v) {
      return versionPost('put', nm, '&n=' + v.n, JSON.stringify(await api.doc(true)), W('session.saved-over-label', { label: labelOf(v) }));
    };
    api.deleteVersion = function (nm, v) { return versionPost('delete', nm, '&n=' + v.n, null, W('session.deleted-label', { label: labelOf(v) })); };
    // an entry's newest design (its draft, else its theme's), or its theme's with from='theme'
    var designOf = async function (nm, from) {
      var u = OrbTheme.hostUrl('/library/design') + app() + '&name=' + encodeURIComponent(nm) + (from ? '&from=' + from : '') + (OrbTheme.hostInfo().assets ? '&refs=1' : '');
      var r = await fetch(u);
      var o = null;
      lastDesignHash = '';
      if (typeof r.arrayBuffer === 'function') {
        try {
          var raw = new Uint8Array(await r.arrayBuffer());
          lastDesignHash = await shaHex(raw);
          o = JSON.parse(new TextDecoder().decode(raw));
        } catch (e) { o = null; }
      } else { try { o = await r.json(); } catch (e) { o = null; } }
      if (!r.ok || !o || o.format !== 'wc-design') throw new Error((o && o.error) || W('session.the-hub-has-no-design-for-nm', { nm: nm }));
      if (OrbTheme.hostInfo().assets) o = await inflate(o, null);
      return o;
    };
    // the sha256 of the bytes the last design read came as: the journal's docHash for that entry
    var lastDesignHash = '';
    api.openEntry = async function (nm) {
      opening(W('session.opening-nm-from-the-library', { nm: nm }));
      var r;
      try { r = await openEntry(nm); } finally { opening(null); }
      if (r) { api.draftFrom = null; api.readLock().catch(function () {}); api.readCurrent().catch(function () {}); }
      // the journal's offer comes once the cover is down: it is a question to answer
      if (r) await jEntryOpened(nm, lastDesignHash);
      return r;
    };
    var openEntry = async function (nm) {
      if (!api.hubOrb()) { say(offHub); return false; }
      var o; try { o = await designOf(nm); } catch (e) { say(W('session.could-not-open-nm-why', { nm: nm, why: err(e) })); return false; }
      var why = api.apply(o, W('session.the-library'));
      if (why) { say(W('session.could-not-open-nm-why', { nm: nm, why: why })); return false; }
      api.restart();
      ownName = nm;
      if (OrbTheme.hostInfo().designIds) {
        var ent = api.libraryEntry(nm);
        api.opened = ent && ent.design ? { id: ent.design, name: nm } : null;
      }
      if (!api.lastMade) say(W('session.opened-nm-from-the-library', { nm: nm }));
      api.sayOpened('“' + nm + '”');
      return true;
    };
    // what: 'draft' discards a theme's unsent changes; 'all' takes the entry out of the library
    api.forgetEntry = async function (nm, what) {
      if (!api.hubOrb()) { say(offHub); return false; }
      try { await hubJson(OrbTheme.hostUrl('/library/forget') + app() + '&name=' + encodeURIComponent(nm) + '&what=' + (what === 'draft' ? 'draft' : 'all'), { method: 'POST' }); }
      catch (e) { say(W('session.not-removed-why', { why: err(e) })); return false; }
      await api.libraryRefresh();
      say((what === 'draft' ? W('session.discarded-the-unsent-changes-to-nm', { nm: nm }) : W('session.removed-nm-from-the-library', { nm: nm })));
      return true;
    };
    /* Rebake all: every theme baked in a format the orb no longer reads, rebaked from the
     * design it carries (the theme's, never unsent changes beside it) and kept on the shelf in
     * its place, without sending. One at a time, said as it goes; nothing rebakes on its own. */
    api.rebakeAll = async function () {
      if (!api.hubOrb()) { say(offHub); return null; }
      if (!host.bake) { say(W('session.this-editor-cannot-rebake-its-themes')); return null; }
      await api.libraryRefresh();
      var todo = lib.filter(function (e) { return e.theme && e.theme.stale; });
      if (!todo.length) { say(W('session.nothing-in-the-library-needs-a')); return { done: [], failed: [] }; }
      var done = [], failed = [];
      for (var i = 0; i < todo.length; i++) {
        var e = todo[i], tag = W('session.i-of-todos-name', { i: i + 1, todos: todo.length, name: e.name });
        if (!e.theme.can_reopen) { failed.push(W('session.name-it-carries-no-design-to-rebake', { name: e.name })); continue; }
        say(W('session.rebaking-tag', { tag: tag }));
        try {
          var o = await designOf(e.name, 'theme');
          var why = api.apply(o, W('session.the-library'));
          if (why) throw new Error(why);
          api.restart();
          var bytes = await host.bake();
          if (!bytes) throw new Error(String(host.state().status || W('host.the-bake-did-not-finish')));
          var kept = await hubJson(OrbTheme.hostUrl('/library/keep') + app() + '&fold=0', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: bytes });
          // the bake names itself from the design; one that came out under another name is a
          // second entry, and the stale one still stands
          if (kept && kept.name && kept.name !== e.name) throw refusal('session.it-baked-as-name-so-the-stale-namex', { name: kept.name, old: e.name }, 'it baked as “' + kept.name + '”, so the stale “' + e.name + '” is still in the library');
          done.push(e.name);
        } catch (x) { failed.push(e.name + ' (' + err(x) + ')'); }
      }
      await api.libraryRefresh();
      say((done.length ? (failed.length ? (done.length ? W('session.rebaked-dones-of-todos-done-not', { dones: done.length, todos: todo.length, done: done.join(', '), failed: failed.join('; ') }) : W('session.rebaked-dones-of-todos-done-not-2', { dones: done.length, todos: todo.length, done: done.join(', '), failed: failed.join('; ') })) : (done.length ? W('session.rebaked-dones-of-todos-done-install', { dones: done.length, todos: todo.length, done: done.join(', ') }) : W('session.rebaked-dones-of-todos-done', { dones: done.length, todos: todo.length, done: done.join(', ') }))) : (failed.length ? (done.length ? W('session.rebaked-dones-of-todos-not-rebaked', { dones: done.length, todos: todo.length, failed: failed.join('; ') }) : W('session.rebaked-dones-of-todos-not-rebaked-2', { dones: done.length, todos: todo.length, failed: failed.join('; ') })) : (done.length ? W('session.rebaked-dones-of-todos-install-puts', { dones: done.length, todos: todo.length }) : W('session.rebaked-dones-of-todos', { dones: done.length, todos: todo.length })))));
      return { done: done, failed: failed };
    };

    /* the other half of a site's stale-editor refusal (orb-os-net §6.5): the design an old tab
     * stashed opens here, in the editor the site reloaded this tab into. The key goes before the
     * apply, so a design this editor cannot read never comes back to loop on the next load. A hub
     * neither writes nor reads it: nothing on the hub goes stale under a tab's feet. */
    var handBack = function () {
      var ss = null; try { ss = root.sessionStorage; } catch (e) { ss = null; }
      if (!ss || typeof ss.getItem !== 'function') return false;
      var raw = null; try { raw = ss.getItem(api.handoffKey()); } catch (e) { return false; }
      if (typeof raw !== 'string') return false;
      try { ss.removeItem(api.handoffKey()); } catch (e) { /* already gone */ }
      var stash = null; try { stash = JSON.parse(raw); } catch (e) { stash = null; }
      if (!stash || stash.format !== 1 || stash.app !== api.slug()) return false;
      var why = api.apply(stash.doc, W('session.the-design-you-were-editing'));
      if (why) { say(W('session.your-design-from-from-could-not-be', { from: stash.from, version: api.version(), why: why })); return false; }
      api.restart();
      var o = stash.opened;
      api.opened = o && typeof o === 'object' && typeof o.id === 'string' && /^[A-Za-z0-9_-]{22}$/.test(o.id) && typeof o.name === 'string' ? o : null;
      say(W('session.slug-s-editor-was-updated-to-version', { slug: api.slug(), version: api.version() }));
      if (jallowed && jstore !== 'yes') jBegin({ from: 'blank' });   // the top bar: Save to keep your work
      return true;
    };

    /* ---- the journal (clock-bench-phase1-design §3.6, P1-8b and P1-8c): work survives a
     * refresh. The undo steps made since the design's last explicit save, each recorded as a
     * pure patch over the design document (canonical JSON, art by hash), anchored to that save
     * and kept in the library's store — the hub's disk, or the site's design store — never in
     * this browser (K9 as amended 2026-11-22). One journal per entry, one "unsaved new design"
     * slot per app. A reload reads it back and offers to replay the steps onto the save; the
     * replayed steps become the undo stack. Nothing here is a save: only Save to library and
     * Send make an entry, a version or a bake, and each of them clears the journal.
     *
     * A step's document is what the app's content(true) answers, every picture and sound in it
     * (a base64 data URL the art-by-hash rule accepts) replaced by `orb-asset:<sha256>`, so the
     * patches carry no art and the bytes go to the store once, by hash. Steps are found by
     * comparing documents when a burst settles, so the journal is right about what is on screen
     * whatever the app's history did; an undo or redo walks the journal's own line back and
     * forward when it lands on a document the line holds. */

    // every sentence the journal says, in one place: each is an entry of the kit's words
    // (session.journal.*), read when it is said, so a getter here is a lookup and not a copy
    var JW = {
      get saved() { return W('session.journal.saved'); },
      get kept() { return W('session.journal.kept'); },
      get keeping() { return W('session.journal.keeping'); },
      get failing() { return W('session.journal.failing'); },
      get failingTip() { return W('session.journal.failing-tip'); },
      get keptAgain() { return W('session.journal.kept-again'); },
      get soon() { return W('session.journal.soon'); },
      get cap() { return W('session.journal.cap'); },
      get noStore() { return W('session.journal.no-store'); },
      get noStoreTip() { return W('session.journal.no-store-tip'); },
      other: function (n) { return n ? W('session.journal.other', { name: n }) : W('session.journal.other-new'); },
      get otherTip() { return W('session.journal.other-tip'); },
      gone: function (n) { return W('session.journal.gone', { name: n }); },
      moved: function (n) { return W('session.journal.moved', { name: n }); },
      refused: function (why) { return W('session.journal.refused', { why: why }); },
      get stale() { return W('session.journal.stale'); },
      steps: function (n) { return W('session.journal.steps', { n: n }); },
      clock: function (at) { var d = new Date(at); return (d.getHours() < 10 ? '0' : '') + d.getHours() + ':' + (d.getMinutes() < 10 ? '0' : '') + d.getMinutes(); },
      get restoreTitle() { return W('session.journal.restore-title'); },
      restoreBody: function (n, at) { return W('session.journal.restore-body', { n: n, at: JW.clock(at) }); },
      get restore() { return W('session.journal.restore'); },
      get notNow() { return W('session.journal.not-now'); },
      partialBody: function (k, n, why) { return W('session.journal.partial-body', { k: k + 1, n: n, why: why, steps: JW.steps(k) }); },
      restoreSome: function (k) { return W('session.journal.restore-some', { steps: JW.steps(k) }); },
      get elsewhereTitle() { return W('session.journal.elsewhere-title'); },
      elsewhereBody: function (n, k) { return W('session.journal.elsewhere-body', { name: n, steps: JW.steps(k) }); },
      get asNew() { return W('session.journal.as-new'); },
      get discard() { return W('session.journal.discard'); },
      get newerTitle() { return W('session.journal.newer-title'); },
      newer: function (s, mine) { return W('session.journal.newer', { schema: s, mine: mine }); },
      get damagedTitle() { return W('session.journal.damaged-title'); },
      damaged: function (why) { return W('session.journal.damaged', { why: why }); },
      get replaceTitle() { return W('session.journal.replace-title'); },
      replaceBody: function (n) { return W('session.journal.replace-body', { steps: JW.steps(n) }); },
      get saveIt() { return W('session.journal.save-it'); },
      get replaceIt() { return W('session.journal.replace-it'); },
      get cancel() { return W('studio.cancel'); },
      restored: function (n) { return W('session.journal.restored', { steps: JW.steps(n) }); },
      restoredNew: function (n) { return W('session.journal.restored-new', { steps: JW.steps(n) }); },
      get discarded() { return W('session.journal.discarded'); },
      get undoRestored() { return W('session.journal.undo-restored'); },
      get undoneRestored() { return W('session.journal.undone-restored'); },
      copyName: function (n) { return W('session.journal.copy-name', { name: n }); },
      // the save flow's coming back (editor-save §2.5)
      get backTitle() { return W('session.journal.back-title'); },
      get keepEditing() { return W('session.journal.keep-editing'); },
      when: function (at) {
        var d = new Date(+at || 0), now = new Date();
        var t = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
        return d.toDateString() === now.toDateString() ? t : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) + ' ' + t;
      },
      backBody: function (name, at, n, renamed) {
        var vars = { name: name, at: JW.when(at), steps: JW.changes(n), to: renamed || '' };
        if (!name) return renamed ? W('session.journal.back-body-new-renamed', vars) : W('session.journal.back-body-new', vars);
        return renamed ? W('session.journal.back-body-renamed', vars) : W('session.journal.back-body', vars);
      },
      changes: function (n) { return W('session.journal.changes', { n: n }); },
      // v1.9.8: Undo replace (docs/specs/v198-undo-replace-site.md)
      replaced: function (n) { return W('session.journal.replaced', { steps: JW.steps(n) }); },
      get undoReplace() { return W('session.journal.undo-replace'); },
      bringBack: function (n, from, at) { return from ? W('session.journal.bring-back-from', { steps: JW.steps(n), from: from, at: JW.clock(at) }) : W('session.journal.bring-back', { steps: JW.steps(n), at: JW.clock(at) }); },
      broughtBack: function (n) { return W('session.journal.brought-back', { steps: JW.steps(n) }); },
      get noPrevious() { return W('session.journal.no-previous'); },
      couldNotBringBack: function (why) { return W('session.journal.could-not-bring-back', { why: why }); },
      carry: function (n, from, at) { return from ? W('session.journal.carry-from', { steps: JW.steps(n), from: from, at: JW.clock(at) }) : W('session.journal.carry', { steps: JW.steps(n), at: JW.clock(at) }); },
      get fromJournal() { return W('session.journal.from-journal'); },
      get noBase() { return W('session.journal.no-base'); },
      get notNext() { return W('session.journal.not-next'); },
      get noPath() { return W('session.journal.no-path'); },
      get noArt() { return W('session.journal.no-art'); },
      get notInLibrary() { return W('session.journal.not-in-library'); },
      get notAfter() { return W('session.journal.not-after'); },
      get notStep() { return W('session.journal.not-step'); },
      // the journal's other status lines and answers
      hostSaid: function (status) { return W('session.journal.host-answered', { status: status }); },
      couldNotRestore: function (why) { return W('session.journal.could-not-restore', { why: why }); },
      couldNotRestoreFirst: function (why) { return W('session.journal.could-not-restore-first', { why: why }); },
      couldNotUndo: function (why) { return W('session.journal.could-not-undo', { why: why }); },
      get ok() { return W('session.journal.ok'); },
    };

    var J_STEPS = 2000, J_PATCH = 4 << 20, J_SOON = 0.8, J_BIG = 2 << 20;
    var J_QUIET = 2000, J_QUIET_BIG = 5000, J_MAX_WAIT = 15000, J_RETRY = [5000, 15000, 60000];
    var J_MARK = '__orbJournalDoc';
    var REF = /^orb-asset:([0-9a-f]{64})$/;
    var jn = null;              // the journal of the design on screen, or null: this design keeps none
    var jallowed = false;       // boot decided this page keeps journals at all
    var jstore = 'unknown';     // 'yes' (the host has the store), 'none' (it does not answer it), 'unknown'
    var jslot = null;           // the unsaved slot as boot (or the last look) read it: {jrev, steps, at, anchor}
    var jprev = null;           // v1.9.8: the replaced unsaved slot the store keeps 24 h: {steps, at, expires, from}
    var jreplaced = null;       // v1.9.8: a Replace it the store just kept, for the page's Undo: {steps, at}
    var jpay = new Map();       // every picture and sound this page has seen: sha256 -> {prefix, size, pay}
    var artSeen = new Map();    // a data URL -> its {hex, prefix, size, pay}, or null: hashing one costs once
    var jlib = new Set();       // the site: hashes the owner's asset library held when its listing was last read

    // the document's canonical text: keys sorted, what JSON drops dropped, the same in every browser
    var canon = function (v) {
      if (v === null || typeof v !== 'object') return JSON.stringify(v);
      if (Array.isArray(v)) return '[' + v.map(function (x) { return x === undefined || typeof x === 'function' ? 'null' : canon(x); }).join(',') + ']';
      var ks = Object.keys(v).filter(function (k) { return v[k] !== undefined && typeof v[k] !== 'function'; }).sort();
      return '{' + ks.map(function (k) { return JSON.stringify(k) + ':' + canon(v[k]); }).join(',') + '}';
    };
    var hashText = async function (t) { return shaHex(new TextEncoder().encode(t)); };
    var jclone = function (v) { return v === undefined ? undefined : JSON.parse(JSON.stringify(v)); };
    var own = function (o, k) { return Object.prototype.hasOwnProperty.call(o, k); };
    var deepEq = function (a, b) {
      if (a === b) return true;
      if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
      var ka = Object.keys(a), kb = Object.keys(b);
      if (ka.length !== kb.length) return false;
      for (var i = 0; i < ka.length; i++) if (!own(b, ka[i]) || !deepEq(a[ka[i]], b[ka[i]])) return false;
      return true;
    };
    // the strings of a JSON value, each with where it sits, for the art walks
    var eachString = function (v, fn) {
      if (Array.isArray(v)) { for (var i = 0; i < v.length; i++) { if (typeof v[i] === 'string') fn(v, i, v[i]); else eachString(v[i], fn); } }
      else if (v && typeof v === 'object') { for (var k in v) { if (!own(v, k)) continue; if (typeof v[k] === 'string') fn(v, k, v[k]); else eachString(v[k], fn); } }
    };
    var refsIn = function (v, into) {
      var take = function (s) { var m = REF.exec(s); if (m) into.add(m[1]); };
      if (typeof v === 'string') take(v); else eachString(v, function (o, k, s) { take(s); });
      return into;
    };
    // the art in a document out, by hash: in place; the hashes it used come back
    var unart = async function (doc) {
      var found = [];
      eachString(doc, function (o, k, s) { if (s.length > 600 && s.slice(0, 5) === 'data:') found.push([o, k, s]); });
      for (var i = 0; i < found.length; i++) {
        var s = found[i][2], r;
        if (artSeen.has(s)) r = artSeen.get(s);
        else {
          var a = assetOf(s);
          r = a ? { hex: await shaHex(a.bytes), prefix: a.prefix, size: a.bytes.length, pay: s.slice(s.indexOf(',') + 1) } : null;
          if (artSeen.size >= 64) artSeen.delete(artSeen.keys().next().value);
          artSeen.set(s, r);
        }
        if (!r) continue;
        if (!jpay.has(r.hex)) jpay.set(r.hex, { prefix: r.prefix, size: r.size, pay: r.pay });
        found[i][0][found[i][1]] = 'orb-asset:' + r.hex;
      }
      return doc;
    };
    // and back in: a ref to art this page does not hold throws, naming it
    var reart = function (doc) {
      var d = jclone(doc);
      eachString(d, function (o, k, s) {
        var m = REF.exec(s); if (!m) return;
        var a = jpay.get(m[1]);
        if (!a) throw new Error(JW.noArt);
        o[k] = a.prefix + ',' + a.pay;
      });
      return d;
    };
    // what is on screen, as a journal document: {doc, text, hash}
    var capture = async function () {
      var doc = await unart(jclone(await contentOf(true)) || {});
      var text = canon(doc);
      return { doc: doc, text: text, hash: await hashText(text) };
    };

    /* the patches: JSON pointers (RFC 6901), add / remove / replace, deterministic both ways */
    var ptr = function (k) { return '/' + String(k).replace(/~/g, '~0').replace(/\//g, '~1'); };
    var diff = function (a, b, p, out) {
      if (deepEq(a, b)) return out;
      var ao = !!a && typeof a === 'object', bo = !!b && typeof b === 'object';
      if (ao && bo && Array.isArray(a) === Array.isArray(b)) {
        if (Array.isArray(a)) {
          var n = Math.min(a.length, b.length), i;
          for (i = 0; i < n; i++) diff(a[i], b[i], p + '/' + i, out);
          for (i = a.length - 1; i >= n; i--) out.push({ op: 'remove', path: p + '/' + i });
          for (i = n; i < b.length; i++) out.push({ op: 'add', path: p + '/' + i, value: jclone(b[i]) });
          return out;
        }
        Object.keys(a).sort().forEach(function (k) { if (!own(b, k)) out.push({ op: 'remove', path: p + ptr(k) }); });
        Object.keys(b).sort().forEach(function (k) {
          if (!own(a, k)) out.push({ op: 'add', path: p + ptr(k), value: jclone(b[k]) });
          else diff(a[k], b[k], p + ptr(k), out);
        });
        return out;
      }
      out.push({ op: 'replace', path: p, value: jclone(b) });
      return out;
    };
    var patchOf = function (a, b) {
      var ops = diff(a, b, '', []);
      // a change that touches most of the document is one replace of it
      return ops.length > 2000 ? [{ op: 'replace', path: '', value: jclone(b) }] : ops;
    };
    // compared as strings: an object literal's "__proto__" key would set its prototype, not a key
    var badSeg = function (u) { return u === '__proto__' || u === 'constructor' || u === 'prototype'; };
    var segsOf = function (p) {
      if (p === '') return [];
      if (typeof p !== 'string' || p.charAt(0) !== '/' || p.length > 20000) throw new Error(JW.noPath);
      var segs = p.slice(1).split('/');
      if (segs.length > 64) throw new Error(JW.noPath);
      return segs.map(function (s) {
        if (/~(?![01])/.test(s)) throw new Error(JW.noPath);
        var u = s.replace(/~1/g, '/').replace(/~0/g, '~');
        if (badSeg(u)) throw new Error(JW.noPath);
        return u;
      });
    };
    // a step's ops onto a document: a new document, or a throw naming why it does not apply
    var applyOps = function (doc, ops) {
      if (!Array.isArray(ops) || !ops.length) throw new Error(JW.notStep);
      var d = jclone(doc);
      for (var i = 0; i < ops.length; i++) {
        var op = ops[i];
        if (!op || typeof op !== 'object' || (op.op !== 'add' && op.op !== 'remove' && op.op !== 'replace')) throw new Error(JW.notStep);
        if (op.op !== 'remove' && !own(op, 'value')) throw new Error(JW.notStep);
        var s = segsOf(op.path);
        if (!s.length) { if (op.op !== 'replace') throw new Error(JW.noPath); d = jclone(op.value); continue; }
        var parent = d;
        for (var j = 0; j < s.length - 1; j++) {
          var k = s[j];
          if (Array.isArray(parent)) { if (!/^(0|[1-9][0-9]*)$/.test(k) || +k >= parent.length) throw new Error(JW.noPath); parent = parent[+k]; }
          else if (parent && typeof parent === 'object' && own(parent, k)) parent = parent[k];
          else throw new Error(JW.noPath);
          if (!parent || typeof parent !== 'object') throw new Error(JW.noPath);
        }
        var last = s[s.length - 1];
        if (Array.isArray(parent)) {
          if (!/^(0|[1-9][0-9]*)$/.test(last)) throw new Error(JW.noPath);
          var ix = +last;
          if (op.op === 'add') { if (ix > parent.length) throw new Error(JW.noPath); parent.splice(ix, 0, jclone(op.value)); }
          else { if (ix >= parent.length) throw new Error(JW.noPath); if (op.op === 'remove') parent.splice(ix, 1); else parent[ix] = jclone(op.value); }
        } else if (parent && typeof parent === 'object') {
          var has = own(parent, last);
          if (op.op === 'add' ? has : !has) throw new Error(JW.noPath);
          if (op.op === 'remove') delete parent[last]; else parent[last] = jclone(op.value);
        } else throw new Error(JW.noPath);
      }
      return d;
    };
    api.journalPatch = { canon: canon, diff: patchOf, apply: applyOps };

    /* the store's doors: {status, data, error, code, extra} and never a throw */
    var jurl = function (op, name, extra) {
      return OrbTheme.hostUrl('/library/journal' + (op ? '/' + op : '')) + app() + (name ? '&name=' + encodeURIComponent(name) : '') + (extra || '');
    };
    var jcall = async function (u, opts) {
      var r = null, j = null;
      try { r = await fetch(u, opts); } catch (e) { return { status: 0, error: err(e) }; }
      try { j = await r.json(); } catch (e) { j = null; }
      // a refusal the kit's words hold (j.words, j.vars) is said in them; any other as it was sent
      var said = kitSaid(j) || (j && j.error) || '';
      var out = { status: r.status, ok: !!r.ok && !!j && j.ok === true, data: j && j.data, error: said, code: (j && j.code) || '', j: j || {} };
      if (j && j.updated && typeof j.updated === 'object' && typeof j.updated.version === 'string' && VER.test(j.updated.version)) out.updated = j.updated.version;
      return out;
    };
    var jget = function (name, head) { return jcall(jurl('', name, head ? '&head=1' : ''), { cache: 'no-store' }); };
    var jclear = function (name) { return jcall(jurl('clear', name), { method: 'POST' }); };
    // a slot as the store answers it (the site's shape, the hub's too): {jrev, steps, at, from}
    // or null when the answer is not one; `from` is the journal's start, when it came along
    var headOf = function (d) {
      if (!d || typeof d !== 'object' || !Number.isInteger(d.jrev) || d.jrev < 0) return null;
      var jj = d.journal && typeof d.journal === 'object' ? d.journal : null;
      var steps = Number.isInteger(d.steps) && d.steps >= 0 ? d.steps : jj && Array.isArray(jj.steps) ? jj.steps.length : 0;
      return { jrev: d.jrev, steps: steps, at: +d.at || (jj && +jj.at) || 0, from: jj && jj.anchor && typeof jj.anchor.from === 'string' ? jj.anchor.from : '' };
    };
    api.unsavedSlot = function () { return jallowed && jstore === 'yes' && jslot && jslot.steps > 0 ? jslot : null; };
    /* v1.9.8 (owner 2026-11-28): Undo replace. A Replace it asks the store to keep the slot it
     * replaces for 24 hours (set-aside), the start screen offers it back while it is kept, and the
     * page's Undo brings it back right after (bring-back: the two slots swap, so the new design's
     * steps are kept the same way). A store without the doors (an older site) answers 404 to the
     * set-aside: the replace is then what it always was, and no Undo is offered. */
    var prevOf = function (d) {
      if (!d || typeof d !== 'object' || !Number.isInteger(d.steps) || d.steps <= 0 || !(+d.expires > 0)) return null;
      return { steps: d.steps, at: +d.at || 0, expires: +d.expires, from: typeof d.from === 'string' ? d.from : '' };
    };
    api.previousSlot = function () { return jallowed && jstore === 'yes' && jprev && jprev.expires > Date.now() ? jprev : null; };
    api.previousLabel = function (from) { var p = api.previousSlot(); return p ? JW.bringBack(p.steps, from, p.at) : ''; };
    // the Replace it the store just kept, once: the page says it with its Undo
    api.takeReplaced = function () { var r = jreplaced; jreplaced = null; return r ? { text: JW.replaced(r.steps), undo: JW.undoReplace } : null; };
    api.bringBack = async function () {
      if (!jallowed || jstore !== 'yes') return false;
      jreplaced = null;
      if (jn && !jn.name && !jn.dead) { try { await api.journalKeep(); } catch (e) { /* what is kept is what swaps */ } }
      var r = await jcall(jurl('bring-back', ''), { method: 'POST' });
      if (!r.ok || !r.data || !Number.isInteger(r.data.jrev)) {
        if (r.status === 404) { jprev = null; say(JW.noPrevious); }
        else say(JW.couldNotBringBack(r.error || JW.hostSaid(r.status)));
        return false;
      }
      jprev = prevOf(r.data.previous);
      jslot = { jrev: r.data.jrev, steps: Number.isInteger(r.data.steps) ? r.data.steps : 0, at: +r.data.at || 0, from: '' };
      jDrop();                                    // the design on screen was the other slot's: it is kept now
      var okd = await api.carryOn(false);
      if (okd) say(JW.broughtBack(jslot ? jslot.steps : 0));
      return okd;
    };
    // the start screen's line for it; `from` the name of the start it came from, when the app knows one
    api.carryLabel = function (from) { var s = api.unsavedSlot(); return s ? JW.carry(s.steps, from, s.at) : ''; };

    /* ---- the journal of the design on screen */
    var jNew = function (o) {
      return { name: o.name || '', from: o.from, rev: o.rev || 0, docHash: o.docHash || '', jrev: o.jrev || 0,
        appVersion: o.appVersion || api.version(), schema: o.schema || host.schema(),
        base: null, baseHash: '', head: null, headHash: '', headSize: 0, steps: [], sizes: [], redo: [], patch: 0,
        held: new Set(), ver: 0, written: 0, firstAt: 0, writeT: 0, settleT: 0, baseT: 0, retryT: 0, writing: false, again: false,
        failing: 0, stopped: null, pend: [], chain: Promise.resolve(), pristine: true, truncated: false, nostore: jstore === 'none',
        anchorDoc: o.anchorDoc || null, addressed: false, clearAfter: o.clearAfter || null, lastAt: 0, missingRetry: false };
    };
    var jDrop = function () {
      if (!jn) return;
      clearTimeout(jn.writeT); clearTimeout(jn.settleT); clearTimeout(jn.baseT); clearTimeout(jn.retryT);
      jn.dead = true; jn = null;
    };
    // a new journal for the design just put on screen: an entry's ({name, rev, docHash, from}) or
    // the unsaved slot's ({from: 'template:<key>' | 'blank'}: the starts both stores take)
    var jBegin = function (o) {
      jDrop();
      if (!jallowed) { host.set({}); return null; }
      jn = jNew(o);
      if (!jn.name && jslot && !o.jrev) jn.jrev = jslot.jrev;   // its first write replaces the slot (asked first)
      // v1.9.7: a journal begun over a design already on screen (an open's, anchored once the
      // store has answered) takes that design as its base now. The base used to wait for the
      // next track with no snapshot, which an open's own render had already spent while the
      // store's answer was on its way, so the first edit after an open (a rename, most often)
      // became the base and was never a step: the top bar stayed on Saved (owner 2026-11-27).
      if (api.snap && !api.undoStack.length) { var J0 = jn; J0.baseT = setTimeout(function () { jTakeBase(J0); }, 0); }
      host.set({});
      return jn;
    };
    api.journal = function () { return jn; };
    // the slot's state for the top bar: {text, tip, warn, on} or null when this design keeps none
    api.journalStatus = function () {
      var J = jn;
      if (!J || J.dead) return null;
      if (J.nostore) return { text: JW.noStore, tip: JW.noStoreTip, warn: false };
      if (J.stopped) return { text: J.stopped.text, tip: J.stopped.tip || '', warn: true };
      if (J.capped) return { text: JW.cap, tip: '', warn: true };
      if (J.failing) return { text: JW.failing, tip: JW.failingTip, warn: true, on: function () { jFlush(true); } };
      if (J.steps.length >= J_STEPS * J_SOON || J.patch >= J_PATCH * J_SOON) return { text: JW.soon, tip: JW.steps(J.steps.length), warn: true };
      if (J.writing || J.ver !== J.written) return { text: JW.keeping, tip: '' };
      if (!J.steps.length) return { text: JW.saved, tip: '' };
      return { text: J.keptAgain ? JW.keptAgain : JW.kept, tip: JW.steps(J.steps.length) };
    };
    // the leave question: while a write is pending or failing, or the work is past what is kept
    api.journalUnkept = function () {
      var J = jn;
      return !!J && !J.dead && !J.nostore && (J.ver !== J.written || J.writing || !!J.failing || !!J.capped || !!J.stopped);
    };
    var jSay = function () { host.set({}); };
    var jQueue = function (J, fn) {
      J.chain = J.chain.then(function () { if (!J.dead && jn === J) return fn(); }).catch(function (e) { /* a capture that failed waits for the next */ });
      return J.chain;
    };
    // the design the journal starts on: the first capture after it is put on screen
    var jTakeBase = function (J) {
      return jQueue(J, async function () {
        if (J.base) return;
        var c = await capture();
        if (J.base) return;
        J.base = c.doc; J.baseHash = c.hash; J.head = c.doc; J.headHash = c.hash; J.headSize = c.text.length;
      });
    };
    var hashAt = function (J, p) { return p === 0 ? J.baseHash : J.steps[p - 1].after; };
    var jDirty = function (J) {
      J.ver++;
      if (!J.firstAt) J.firstAt = Date.now();
      J.keptAgain = false;
      jSchedule(J);
      jSay();
    };
    // one settle: what is on screen against the journal's head, after a burst closed or an undo
    var jSettle = function (J) {
      return jQueue(J, async function () {
        var pend = J.pend; J.pend = [];
        var c = await capture();
        if (!J.base) { J.base = c.doc; J.baseHash = c.hash; J.head = c.doc; J.headHash = c.hash; J.headSize = c.text.length; return; }
        // the restore's own settle, unless the owner already moved on (then it is a step like any)
        if (pend.length && pend.every(function (x) { return x === 'amend'; })) {
          // a restore landed: the app may hold the replayed document in its own words
          if (c.hash === J.headHash) return;
          if (J.steps.length) {
            var st = J.steps[J.steps.length - 1];
            st.ops = patchOf(J.prevDoc || J.base, c.doc); st.after = c.hash;
            if (!st.ops.length) st.ops = [{ op: 'replace', path: '', value: jclone(c.doc) }];
            var sz = JSON.stringify(st.ops).length;
            J.patch += sz - J.sizes[J.sizes.length - 1]; J.sizes[J.sizes.length - 1] = sz;
          } else { J.base = c.doc; J.baseHash = c.hash; }
          J.head = c.doc; J.headHash = c.hash; J.headSize = c.text.length;
          jDirty(J);
          return;
        }
        if (c.hash === J.headHash) return;
        // no step since the design was put on screen: the app settled it, and that is the base
        if (!api.undoStack.length && J.pristine && !J.steps.length) {
          J.base = c.doc; J.baseHash = c.hash; J.head = c.doc; J.headHash = c.hash; J.headSize = c.text.length;
          return;
        }
        var edited = pend.indexOf('edit') >= 0;
        if (!edited && pend.indexOf('undo') >= 0) {
          for (var p = J.steps.length - 1; p >= 0; p--) {
            if (hashAt(J, p) !== c.hash) continue;
            var cut = J.steps.splice(p), cs = J.sizes.splice(p);
            J.redo = J.redo.concat(cut.reverse().map(function (s, i) { return { st: s, size: cs[cs.length - 1 - i] }; }));
            J.patch = J.sizes.reduce(function (a, b) { return a + b; }, 0);
            J.head = c.doc; J.headHash = c.hash; J.headSize = c.text.length;
            if (!J.steps.length) api.draftFrom = null;      // undone back to the last save: no draft from a version
            jDirty(J);
            return;
          }
        }
        if (!edited && pend.indexOf('redo') >= 0 && J.redo.length) {
          var walk = [], h = J.headHash;
          for (var q = J.redo.length - 1; q >= 0; q--) {
            var r = J.redo[q];
            if (r.st.before !== h) break;
            walk.push(r); h = r.st.after;
            if (h === c.hash) {
              J.redo.length = q;
              walk.forEach(function (w) { J.steps.push(w.st); J.sizes.push(w.size); J.patch += w.size; });
              J.steps.forEach(function (s, i) { s.n = i + 1; });
              J.head = c.doc; J.headHash = c.hash; J.headSize = c.text.length;
              jDirty(J);
              return;
            }
          }
        }
        // a new step: the line from the anchor grows, and what was undone off it goes
        J.pristine = false;
        if (J.steps.length >= J_STEPS || J.patch >= J_PATCH) { J.capped = true; jSay(); return; }
        var ops = patchOf(J.head, c.doc);
        if (!ops.length) return;
        var size = JSON.stringify(ops).length;
        if (J.steps.length + 1 > J_STEPS || J.patch + size > J_PATCH) { J.capped = true; jSay(); return; }
        J.redo = [];
        J.prevDoc = J.head;
        J.steps.push({ n: J.steps.length + 1, at: Date.now(), before: J.headHash, after: c.hash, ops: ops });
        J.sizes.push(size); J.patch += size;
        J.head = c.doc; J.headHash = c.hash; J.headSize = c.text.length; J.lastAt = Date.now();
        J.capped = false;
        jAddress(J);
        jDirty(J);
      });
    };
    // called by track, undo and redo: a settle once the burst is over
    var jTouch = function (what) {
      var J = jn;
      if (!J || J.dead) return;
      if (what) J.pend.push(what);
      clearTimeout(J.settleT);
      J.settleT = setTimeout(function () { jSettle(J); }, Math.max(0, burstMs()) + 60);
    };

    /* ---- writes: debounced, one in flight, the whole journal each time */
    var jSchedule = function (J) {
      if (J.nostore || J.stopped || J.dead) return;
      clearTimeout(J.writeT);
      // a new step while a write is failing tries again at once (the ladder goes on if it fails)
      if (J.failing && J.retryT) { clearTimeout(J.retryT); J.retryT = 0; J.writeT = setTimeout(function () { jFlush(false, J); }, 0); return; }
      var quiet = J.headSize > J_BIG ? J_QUIET_BIG : J_QUIET;
      var due = Math.min(Date.now() + quiet, (J.firstAt || Date.now()) + J_MAX_WAIT);
      J.writeT = setTimeout(function () { jFlush(false); }, Math.max(0, due - Date.now()));
    };
    var jBody = function (J) {
      var used = refsIn(J.base, new Set());
      J.steps.forEach(function (s) { s.ops.forEach(function (o) { if (own(o, 'value')) refsIn(o.value, used); }); });
      var art = {}, upload = {};
      used.forEach(function (h) {
        var a = jpay.get(h); if (!a) return;
        art[h] = { prefix: a.prefix, size: a.size };
        if (!J.held.has(h)) upload[h] = a.pay;
      });
      // the body is the journal (the site's shape); the hub alone takes art bytes, as `upload`
      var put = { format: 'orb-journal', v: 1, app: api.slug(),
        anchor: { name: J.name, rev: J.rev, docHash: J.docHash, from: J.from, appVersion: J.appVersion, schema: J.schema, baseHash: J.baseHash },
        base: J.base, steps: J.steps, art: art, at: J.lastAt || Date.now() };
      // an unsaved design's journal carries the design it started from, on every write
      if (!J.name) put.anchorDoc = J.anchorDoc || Object.assign({ format: 'wc-design', schema: J.schema, app: api.slug(), appVersion: J.appVersion }, J.base);
      if (OrbTheme.hostInfo().kind === 'hub' && Object.keys(upload).length) put.upload = upload;
      // every hash the journal names: its art map and the refs in base, steps and anchorDoc
      var named = refsIn(put.anchorDoc || null, new Set(used));
      Object.keys(art).forEach(function (h) { named.add(h); });
      return { text: JSON.stringify(put), uploaded: OrbTheme.hostInfo().kind === 'hub' ? Object.keys(upload) : [], named: Array.from(named) };
    };
    /* a host that takes no art bytes in a journal (the site) refuses a journal naming a picture
     * or sound the owner's library does not hold (400 missing-art), and an editor there only
     * uses what the library holds: a new one is added on its Assets page first (ruling 42), so
     * the kit uploads nothing. It reads the library's listing (GET <api>/assets) only when what
     * it last read cannot vouch for every hash named: once a session, again after a missing-art
     * refusal, and once more before it calls a hash missing (one added since in another tab).
     * Answers {missing: [hashes]}, empty when all are held, or {r} when the listing is not read. */
    var jLibraryMissing = async function (named) {
      var miss = function () { return named.filter(function (h) { return !jlib.has(h); }); };
      if (!miss().length) return { missing: [] };
      var lr = await jcall(OrbTheme.hostUrl('/assets'), { cache: 'no-store' });
      if (!lr.ok || !lr.data || !Array.isArray(lr.data.assets)) return { r: Object.assign({}, lr, { ok: false, code: '' }) };
      jlib = new Set();
      lr.data.assets.forEach(function (a) { if (a && typeof a.sha256 === 'string' && /^[0-9a-f]{64}$/.test(a.sha256)) jlib.add(a.sha256); });
      // the art the editor release itself carries (its templates' pictures and sounds), which the
      // site counts as held by everyone, as stock art is (orb-os-net v1.9.5): named, never listed
      if (Array.isArray(lr.data.held)) lr.data.held.forEach(function (h) { if (typeof h === 'string' && /^[0-9a-f]{64}$/.test(h)) jlib.add(h); });
      return { missing: miss() };
    };
    var jFlush = async function (now, J) {
      J = J || jn;
      if (!J || J.dead || J.nostore || J.stopped || !J.base) return;
      if (J.writing) { J.again = true; return; }
      if (J.ver === J.written) return;
      if (now) { clearTimeout(J.retryT); J.retryT = 0; }
      clearTimeout(J.writeT);
      J.writing = true; jSay();
      var ver = J.ver, b = jBody(J), r = null, site = OrbTheme.hostInfo().kind !== 'hub';
      if (site) {
        var lib = await jLibraryMissing(b.named);
        // art the library does not hold: no journal is written that the site would refuse
        if (lib.missing && lib.missing.length) r = { status: 400, ok: false, code: 'missing-art', error: JW.notInLibrary, j: {}, checked: true };
        else if (lib.r) r = lib.r;
      }
      if (!r) r = await jcall(jurl('put', J.name, '&jrev=' + J.jrev), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: b.text, keepalive: b.text.length < 60000 });
      J.writing = false;
      if (J.dead) return;
      if (r.ok && r.data && Number.isInteger(r.data.jrev)) {
        J.jrev = r.data.jrev; J.written = ver; J.firstAt = J.ver === ver ? 0 : Date.now(); J.keptAt = Date.now();
        b.uploaded.forEach(function (h) { J.held.add(h); });
        if (J.failing) { J.keptAgain = true; say(JW.keptAgain); }
        J.failing = 0; clearTimeout(J.retryT); J.retryT = 0; J.missingRetry = false;
        if (!J.name) jslot = { jrev: J.jrev, steps: J.steps.length, at: J.lastAt, from: J.from };
        if (J.clearAfter) { var nm = J.clearAfter; J.clearAfter = null; jclear(nm); }
        if (J.again || J.ver !== J.written) { J.again = false; jSchedule(J); }
        jSay();
        return;
      }
      J.again = false;
      if (r.status === 400 && r.code === 'missing-art') {
        // the store's answer, once: what this page thought held is read again and the write tried again
        if (!J.missingRetry && !r.checked) { J.missingRetry = true; if (site) jlib.clear(); else J.held.clear(); jFlush(true, J); return; }
        if (site) { J.stopped = { text: JW.notInLibrary }; say(J.stopped.text); jSay(); return; }
      }
      if (r.updated) { J.stopped = { text: JW.stale }; jSay(); return; }
      if (r.status === 409) {
        // told apart by what the refusal carries, as both hosts answer it: the jrev that stands
        // (another window), the entry's rev (a save made since), else the entry is gone
        J.stopped = own(r.j, 'jrev') ? { text: JW.other(J.name), tip: JW.otherTip } : own(r.j, 'rev') ? { text: JW.moved(J.name) } : { text: JW.gone(J.name) };
        say(J.stopped.text); jSay(); return;
      }
      if (r.status === 413 || r.status === 403 || r.status === 400 || r.status === 401) {
        J.stopped = { text: JW.refused(r.error || JW.hostSaid(r.status)) };
        if (r.status === 413) J.capped = true;
        say(J.stopped.text); jSay(); return;
      }
      // no answer, or one that may change: keep the work on screen and try again
      J.failing++;
      var wait = J_RETRY[Math.min(J.failing - 1, J_RETRY.length - 1)];
      clearTimeout(J.retryT);
      J.retryT = setTimeout(function () { J.retryT = 0; jFlush(false, J); }, wait);
      jSay();
    };
    api.journalFlush = function () { return jFlush(true); };
    /* P1-7: put what is on the screen on the hub and say whether it landed. A host switching away
     * from a design asks this first, and asks its owner only when this says no: a write was
     * refused, the journal stopped, or this hub keeps no journal at all. A write still in flight
     * is waited for, briefly. */
    api.journalKeep = async function () {
      for (var i = 0; i < 40; i++) {
        var J = jn;
        if (!J || J.dead || J.nostore || J.stopped) return false;
        if (!J.writing && J.ver === J.written) return true;
        await jFlush(true, J);
        if (J.writing || J.ver !== J.written) await new Promise(function (r) { setTimeout(r, 30); });
      }
      var K = jn;
      return !!K && !K.dead && !K.nostore && !K.stopped && !K.writing && K.ver === K.written;
    };

    // the address names what a reload reopens (K10's boot door): ?entry=<name>, or ?unsaved=1. On a
    // web host (orb-os-net v1.9.5) an entry is opened by its design id, as the site launches it
    // (?theme=<id>), so a reload of the tab reopens it and offers its journal; an entry this page
    // knows no id for keeps the address it has
    var jAddress = function (J) {
      var web = OrbTheme.hostInfo().kind === 'web';
      if (J.addressed || (web && !OrbTheme.hostInfo().journal)) return;
      var wid = web && J.name && api.opened && api.opened.name === J.name && typeof api.opened.id === 'string' && /^[A-Za-z0-9_-]{22}$/.test(api.opened.id) ? api.opened.id : '';
      if (web && J.name && !wid) return;
      var h = root.history, L = root.location;
      if (!h || typeof h.replaceState !== 'function' || !L) return;
      try {
        var q = new URLSearchParams(L.search);
        ['entry', 'unsaved', 'theme', 'src', 'orb'].forEach(function (k) { q.delete(k); });
        if (wid) q.set('theme', wid); else if (J.name) q.set('entry', J.name); else q.set('unsaved', '1');
        h.replaceState(h.state, '', L.pathname + '?' + q.toString());
        J.addressed = true;
      } catch (e) { /* an address this page cannot set */ }
    };

    /* ---- the offers: the host's sheet when it has one, else the session's own */
    api.offer = function (o) {
      if (typeof host.offer === 'function') return Promise.resolve(host.offer(o));
      return domOffer(o);
    };
    function domOffer(o) {
      return new Promise(function (res) {
        var d = root && root.document;
        if (!d || typeof d.createElement !== 'function' || typeof d.addEventListener !== 'function' || !d.body) { res(null); return; }
        var box = d.createElement('div'), card = d.createElement('div'), title = d.createElement('div'), body = d.createElement('div'), foot = d.createElement('div');
        var done = function (v) { d.removeEventListener('keydown', onKey, true); if (box.parentNode) box.parentNode.removeChild(box); res(v); };
        var onKey = function (ev) { if (ev.key === 'Escape') { ev.preventDefault(); done(null); } };
        box.className = 'st-modal st-journal'; box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true'); box.setAttribute('aria-label', o.title || '');
        title.className = 'st-mtitle'; title.textContent = o.title || '';
        body.className = 'st-mbody'; body.textContent = o.body || '';
        foot.className = 'st-mfoot';
        (o.buttons || []).forEach(function (b) {
          var el = d.createElement('button');
          if (b.primary) el.className = 'ui-primary';
          el.textContent = b.label; el.setAttribute('data-offer', b.value);
          el.onclick = function () { done(b.value); };
          foot.appendChild(el);
        });
        card.appendChild(title); card.appendChild(body); card.appendChild(foot); box.appendChild(card);
        d.addEventListener('keydown', onKey, true);
        d.body.appendChild(box);
      });
    }

    /* ---- the replay (P1-8c): base and steps, each step's hashes checked, stopped at the last good */
    // a stored journal's starting document, when it carries one that is a design
    var jAnchorDocOf = function (Jd) { var a = Jd && Jd.anchorDoc; return a && typeof a === 'object' && !Array.isArray(a) && a.format === 'wc-design' ? a : null; };
    var jReplay = async function (J, art) {
      var out = { docs: [], good: 0, total: Array.isArray(J.steps) ? J.steps.length : 0, why: null, art: art || {} };
      Object.keys(art || {}).forEach(function (h) {
        var x = J.art && J.art[h];
        if (!/^[0-9a-f]{64}$/.test(h) || !x || typeof x.prefix !== 'string' || typeof art[h] !== 'string') return;
        if (!jpay.has(h)) jpay.set(h, { prefix: x.prefix, size: x.size, pay: art[h], check: true });
      });
      var held = async function (v) {
        var need = Array.from(refsIn(v, new Set()));
        for (var i = 0; i < need.length; i++) {
          var a = jpay.get(need[i]);
          if (!a && OrbTheme.hostInfo().kind !== 'hub') {
            // the site keeps it in the owner's library: fetched by hash, checked below
            var x = J.art && J.art[need[i]];
            if (x && typeof x.prefix === 'string' && x.prefix.slice(-7) === ';base64') {
              try { var fb = await assetBytes(need[i], null); jpay.set(need[i], { prefix: x.prefix, size: fb.length, pay: b64(fb), check: true }); a = jpay.get(need[i]); } catch (e) { a = null; }
            }
          }
          if (!a) return false;
          if (a.check) { var bytes; try { bytes = unb64(a.pay); } catch (e) { jpay.delete(need[i]); return false; } if (await shaHex(bytes) !== need[i]) { jpay.delete(need[i]); return false; } a.check = false; }
        }
        return true;
      };
      var base = J.base;
      if (!base || typeof base !== 'object' || Array.isArray(base) || await hashText(canon(base)) !== J.anchor.baseHash) { out.why = JW.noBase; return out; }
      if (!await held(base)) { out.why = JW.noArt; return out; }
      out.docs.push(base);
      var cur = base, prev = J.anchor.baseHash;
      for (var i = 0; i < out.total; i++) {
        var st = J.steps[i];
        if (!st || typeof st !== 'object' || st.n !== i + 1 || typeof st.before !== 'string' || typeof st.after !== 'string') { out.why = JW.notStep; break; }
        if (st.before !== prev) { out.why = JW.notNext; break; }
        var next;
        try { next = applyOps(cur, st.ops); } catch (e) { out.why = e && e.message ? e.message : JW.noPath; break; }
        if (!next || typeof next !== 'object' || Array.isArray(next)) { out.why = JW.notStep; break; }
        var vals = st.ops.filter(function (o) { return own(o, 'value'); }).map(function (o) { return o.value; });
        if (!await held(vals)) { out.why = JW.noArt; break; }
        if (await hashText(canon(next)) !== st.after) { out.why = JW.notAfter; break; }
        out.docs.push(next); out.good = i + 1; cur = next; prev = st.after;
      }
      return out;
    };
    // a journal document into the editor, in the schema it was recorded in: the session's own
    // check and migration walk take it to this editor's (ruling 12)
    var jOpenDoc = function (doc, schema, appVersion) {
      var full;
      try { full = reart(doc); } catch (e) { return err(e); }
      return api.apply(Object.assign({ format: 'wc-design', schema: schema, app: api.slug(), appVersion: appVersion }, full), JW.fromJournal);
    };
    // a replayed document in this editor's schema, as the journal records documents
    var ENV = ['format', 'schema', 'app', 'appVersion', 'made', 'saved'];
    var jMigrated = function (doc, schema, appVersion) {
      if (schema === host.schema()) return doc;
      var m = api.migrate(Object.assign({ format: 'wc-design', schema: schema, app: api.slug(), appVersion: appVersion }, jclone(doc)));
      if (!m.doc) throw new Error(m.why);
      var d = jclone(m.doc); ENV.forEach(function (k) { delete d[k]; });
      return d;
    };
    // where a design document keeps its name: an app's own shape (the clock's themeName), the
    // host's default ({design: {name}}), or the document itself
    var docName = function (d) {
      if (!d || typeof d !== 'object') return null;
      var x = typeof d.themeName === 'string' && d.themeName ? d.themeName : d.design && typeof d.design === 'object' && typeof d.design.name === 'string' ? d.design.name : d.name;
      return typeof x === 'string' ? x : null;
    };
    // the name the replayed steps end on, when it is not the one they started from
    var jRenamed = function (rep) {
      var a = docName(rep.docs[0]), z = docName(rep.docs[rep.docs.length - 1]);
      return z && a !== null && z !== a ? z : '';
    };
    /* the replayed steps put on screen and made this design's journal and its undo stack:
     * `o` is {name, rev, docHash, from, jrev, clearAfter} for the journal they continue */
    var jRestore = async function (Jd, rep, upto, o) {
      var docs = rep.docs.slice(0, upto + 1), sch = Jd.anchor.schema, ver = Jd.anchor.appVersion;
      try { docs = docs.map(function (d) { return jMigrated(d, sch, ver); }); } catch (e) { say(JW.couldNotRestore(err(e))); return false; }
      var why = jOpenDoc(docs[docs.length - 1], host.schema(), api.version());
      if (why) { say(JW.couldNotRestore(why)); return false; }
      api.restart();
      // the entry the steps continue, or (as a new design) nobody's yet
      ownName = o.fresh ? null : (o.name || null);
      if (o.fresh) api.opened = null;
      var J = jBegin(o);
      if (!J) return true;
      var hashes = [];
      for (var i = 0; i < docs.length; i++) hashes.push(await hashText(canon(docs[i])));
      J.base = docs[0]; J.baseHash = hashes[0];
      for (var k = 1; k < docs.length; k++) {
        var ops = sch === host.schema() && k <= Jd.steps.length ? Jd.steps[k - 1].ops : patchOf(docs[k - 1], docs[k]);
        if (!ops.length) ops = [{ op: 'replace', path: '', value: jclone(docs[k]) }];
        var size = JSON.stringify(ops).length;
        J.steps.push({ n: k, at: Jd.steps[k - 1] && +Jd.steps[k - 1].at || Date.now(), before: hashes[k - 1], after: hashes[k], ops: ops });
        J.sizes.push(size); J.patch += size;
      }
      J.head = docs[docs.length - 1]; J.headHash = hashes[hashes.length - 1]; J.headSize = canon(J.head).length;
      J.prevDoc = docs.length > 1 ? docs[docs.length - 2] : null;
      J.lastAt = +Jd.at || Date.now();
      J.pristine = false;
      J.truncated = upto > undoMax();
      // the held art is the store's: what it handed back, under the journal this continues
      if (o.name === Jd.anchor.name && !o.fresh) Object.keys(rep.art || {}).forEach(function (h) { J.held.add(h); });
      // what changed in the replay (a migration, a shortened journal, another slot) is written
      var same = o.name === Jd.anchor.name && !o.fresh && upto === rep.total && sch === host.schema() && ver === api.version();
      J.appVersion = api.version(); J.schema = host.schema();
      if (!same) jDirty(J);
      // the undo stack: the replayed documents, newest last, the oldest beyond the cap dropped
      api.undoStack = docs.slice(Math.max(0, docs.length - 1 - undoMax()), docs.length - 1).map(function (d) { var m = {}; m[J_MARK] = d; return m; });
      api.redoStack = [];
      J.pend.push('amend');
      jTouch();
      jAddress(J);
      return true;
    };
    // an undo or redo onto a replayed step's document: opened through the app's own apply
    var restoreMarked = function (m, text) {
      say(JW.undoRestored);
      api.restoring = true; api.snapAt = 0;
      var why = jOpenDoc(m[J_MARK], host.schema(), api.version());
      if (why) { api.restoring = false; say(JW.couldNotUndo(why)); return false; }
      say(text);
      return true;
    };

    /* ---- coming back: what the store holds for the design just opened, and the offer */
    var jRead = async function (name) {
      var g = await jget(name, false);
      var head = g.ok ? headOf(g.data) : null;
      if (!head) return { none: true, g: g };
      var an = g.data.anchor && typeof g.data.anchor === 'object' ? g.data.anchor : null;
      if (g.data.damaged) return { damaged: String(g.data.damaged), head: head };
      var raw = g.data.journal;
      if (!raw) return { empty: true, head: head, entry: an };
      if (typeof raw !== 'object' || raw.format !== 'orb-journal' || raw.v !== 1 || raw.app !== api.slug() || !raw.anchor || typeof raw.anchor !== 'object' ||
        !Array.isArray(raw.steps) || !Number.isInteger(raw.anchor.schema)) return { damaged: JW.notStep, head: head };
      return { journal: raw, art: g.data.art && typeof g.data.art === 'object' ? g.data.art : {}, head: head, entry: an };
    };
    // whether a fresh start has a question to ask: the unsaved slot held steps when last read
    api.freshNeedsAsk = function () { return jallowed && jstore === 'yes' && !!jslot && jslot.steps > 0; };
    // before a fresh design replaces the unsaved slot's steps: true to go on
    api.beforeFresh = async function (o) {
      if (!jallowed || jstore !== 'yes') return true;
      var g = await jget('', true);
      if (g.ok && g.data) jslot = headOf(g.data);
      if (!jslot || !jslot.steps) return true;
      var onScreen = jn && !jn.name && !jn.dead && jn.jrev === jslot.jrev;
      var b = [{ label: JW.cancel, value: 'cancel' }, { label: JW.replaceIt, value: 'replace', primary: !onScreen }];
      if (onScreen && o && typeof o.save === 'function') b.splice(1, 0, { label: JW.saveIt, value: 'save', primary: true });
      var v = await api.offer({ title: JW.replaceTitle, body: JW.replaceBody(jslot.steps), buttons: b });
      if (v === 'save') return !!(await o.save());
      if (v !== 'replace') return false;
      // v1.9.8: the store keeps what is replaced for 24 h; what the page holds unwritten goes first
      if (onScreen) { try { await api.journalKeep(); } catch (e) { /* the store keeps what it has */ } }
      var sa = await jcall(jurl('set-aside', ''), { method: 'POST' });
      if (sa.ok && sa.data && Number.isInteger(sa.data.jrev)) {
        jslot = { jrev: sa.data.jrev, steps: 0, at: 0, from: '' };
        jprev = prevOf(sa.data.previous);
        jreplaced = jprev ? { steps: jprev.steps, at: jprev.at } : null;
        if (jn && !jn.name) jDrop();               // the design replaced: its journal is the kept one now
      }
      return true;
    };
    // ?unsaved=1, and the start screen's Carry on: the slot's steps replayed as the design on screen
    api.carryOn = async function (ask) {
      if (!jallowed || jstore !== 'yes') return false;
      var rd = await jRead('');
      if (rd.none || rd.empty) return false;
      if (rd.damaged) { await jDamaged('', rd.damaged); return false; }
      if (rd.head) jslot = rd.head;
      var Jd = rd.journal;
      if (Jd.anchor.schema > host.schema()) { await api.offer({ title: JW.newerTitle, body: JW.newer(Jd.anchor.schema, host.schema()), buttons: [{ label: JW.ok, value: 'ok', primary: true }] }); say(JW.newer(Jd.anchor.schema, host.schema())); return false; }
      var rep = await jReplay(Jd, rd.art);
      if (ask) {
        var v = await api.offer(rep.why
          ? { title: JW.restoreTitle, body: JW.partialBody(rep.good, rep.total, rep.why), buttons: [{ label: JW.discard, value: 'discard' }, { label: JW.notNow, value: 'no' }].concat(rep.good ? [{ label: JW.restoreSome(rep.good), value: 'restore', primary: true }] : []) }
          : { title: JW.backTitle, body: JW.backBody('', Jd.at || rd.head.at, rep.total, jRenamed(rep)), buttons: [{ label: JW.discard, value: 'discard' }, { label: JW.keepEditing, value: 'restore', primary: true }] });
        if (v === 'discard') { var cl = await jclear(''); jslot = cl.ok && cl.data && Number.isInteger(cl.data.jrev) ? { jrev: cl.data.jrev, steps: 0, at: 0, from: '' } : null; say(JW.discarded); return false; }
        // declined (v1.9.7, owner 2026-11-27): nothing opens and nothing changes. It used to open the
        // start the steps came from, so the editor showed and its first edit replaced the steps just
        // declined; now the start screen stays, and its Carry on still offers them
        if (v !== 'restore') return false;
      }
      if (!rep.good && rep.why) { say(JW.couldNotRestoreFirst(rep.why)); return false; }
      var okd = await jRestore(Jd, rep, rep.good, { from: Jd.anchor.from, jrev: rd.head.jrev, anchorDoc: jAnchorDocOf(Jd) });
      if (okd) say(JW.restored(rep.good));
      return okd;
    };
    var jDamaged = async function (name, why) {
      var v = await api.offer({ title: JW.damagedTitle, body: JW.damaged(why), buttons: [{ label: JW.notNow, value: 'no' }, { label: JW.discard, value: 'discard', primary: true }] });
      if (v === 'discard') {
        var cl = await jclear(name), nj = cl.ok && cl.data && Number.isInteger(cl.data.jrev) ? cl.data.jrev : 0;
        if (!name) jslot = { jrev: nj, steps: 0, at: 0, from: '' };
        if (jn && jn.name === name) jn.jrev = nj;
        say(JW.discarded);
      }
      else say(JW.damaged(why));
      return v;
    };
    // after an entry opens: anchor its journal, and offer what the store kept for it
    var jEntryOpened = async function (nm, docHash) {
      if (!jallowed) return;
      var ent = api.libraryEntry(nm);
      var rev = ent ? (ent.draft ? +ent.draft.at : ent.theme ? +ent.theme.at : +ent.at) || 0 : 0;
      var from = ent && ent.state === 'theme' ? 'theme' : 'draft';
      var mine = { name: nm, rev: rev, docHash: docHash || '', from: from };
      if (jstore !== 'yes' || !rev || !docHash) { jBegin(mine); return; }
      var rd = await jRead(nm);
      if (rd.none) { jBegin(mine); return; }
      if (rd.damaged) { jBegin(Object.assign(mine, { jrev: rd.head.jrev })); await jDamaged(nm, rd.damaged); return; }
      if (rd.empty) { jBegin(Object.assign(mine, { jrev: rd.head.jrev })); return; }
      var Jd = rd.journal, A = Jd.anchor;
      mine.jrev = rd.head.jrev;
      if (!rd.head.steps || !Jd.steps.length) { jBegin(mine); return; }
      if (A.schema > host.schema()) {
        // kept and said: this page does not write over it
        var J0 = jBegin(mine); if (J0) J0.stopped = { text: JW.newer(A.schema, host.schema()) };
        say(JW.newer(A.schema, host.schema())); jSay();
        return;
      }
      var rep = await jReplay(Jd, rd.art);
      // the anchor: this exact save — its stamp, and (where the store says it) its bytes' hash
      var stored = rd.entry && typeof rd.entry.docHash === 'string' ? rd.entry.docHash : docHash;
      var matches = A.rev === rev && A.docHash === docHash && stored === docHash;
      var b, body;
      var back = matches && !rep.why && rep.good;
      if (back) {
        // the save flow's coming-back question (editor-save §2.5): keep editing them, or discard them
        body = JW.backBody(nm, Jd.at || rd.head.at, rep.total, jRenamed(rep));
        b = [{ label: JW.discard, value: 'discard' }, { label: JW.keepEditing, value: 'restore', primary: true }];
      } else if (matches) {
        body = rep.why ? JW.partialBody(rep.good, rep.total, rep.why) : JW.restoreBody(rep.total, Jd.at || rd.head.at);
        b = [{ label: JW.notNow, value: 'no' }];
        if (rep.why) b.unshift({ label: JW.discard, value: 'discard' });
        if (rep.why && rep.good) b.push({ label: JW.asNew, value: 'new' });
        if (rep.good) b.push({ label: rep.why ? JW.restoreSome(rep.good) : JW.restore, value: 'restore', primary: true });
      } else {
        body = JW.elsewhereBody(nm, rep.total) + (rep.why ? '. ' + JW.partialBody(rep.good, rep.total, rep.why) : '');
        b = [{ label: JW.notNow, value: 'no' }, { label: JW.discard, value: 'discard' }];
        if (rep.good) b.push({ label: JW.asNew, value: 'new', primary: true });
      }
      jBegin(mine);
      var v = await api.offer({ title: back ? JW.backTitle : matches ? JW.restoreTitle : JW.elsewhereTitle, body: body, buttons: b });
      if (v === 'restore' && matches && rep.good) {
        if (await jRestore(Jd, rep, rep.good, mine)) say(JW.restored(rep.good));
      } else if (v === 'new' && rep.good) {
        if (!await api.beforeFresh()) return;
        var okd = await jRestore(Jd, rep, rep.good, { from: 'blank', fresh: true, jrev: jslot ? jslot.jrev : 0, clearAfter: nm });
        if (okd) {
          if (typeof host.rename === 'function') host.rename(JW.copyName(nm));
          say(JW.restoredNew(rep.good));
        }
      } else if (v === 'discard') {
        var cl = await jclear(nm);
        if (jn && jn.name === nm) jn.jrev = cl.ok && cl.data && Number.isInteger(cl.data.jrev) ? cl.data.jrev : jn.jrev + 1;
        say(JW.discarded);
      }
      // declined: the saved entry on screen, its journal kept until the first edit replaces it
    };
    // an explicit save (or a send's first step) made the design this entry's newest save
    // (the save door ended its journal, and the unsaved slot's when it said unsaved=1)
    var jSaved = async function (name, data, wasSlot) {
      if (!jallowed) return;
      var J = jBegin({ name: name, rev: data && Number.isInteger(data.rev) ? data.rev : 0, docHash: data && typeof data.docHash === 'string' ? data.docHash : '', from: 'draft' });
      if (!J) return;
      J.pristine = false;
      jTakeBase(J);
      if (wasSlot) jslot = jslot ? { jrev: jslot.jrev + 1, steps: 0, at: 0, from: '' } : null;
      if (J.nostore) return;
      // the jrev the ended journal moved on to, and (on a host that says it) the saved bytes' hash
      var g = await jget(name, true);
      if (J.dead) return;
      var h = g.ok ? headOf(g.data) : null, an = g.ok && g.data && g.data.anchor;
      if (h) J.jrev = h.jrev;
      if (an && typeof an.docHash === 'string' && HEXRE.test(an.docHash) && (!J.rev || an.rev === J.rev)) J.docHash = an.docHash;
      if (an && Number.isInteger(an.rev) && !J.rev) J.rev = an.rev;
      if (!J.rev || !HEXRE.test(J.docHash)) J.nostore = true;   // an anchor this page cannot name: Save to keep your work
      jSay();
    };
    var HEXRE = /^[0-9a-f]{64}$/;
    // after a send: the theme the hub kept folded the draft, so the entry stands at a new save
    api.reanchor = async function () {
      var J = jn;
      if (!J || J.dead || !J.name || jstore !== 'yes') return false;
      var g = await jget(J.name, true);
      if (J.dead || !g.ok || !g.data || !g.data.anchor) return false;
      var e = g.data.anchor;
      if (!Number.isInteger(e.rev) || e.rev === J.rev) return false;
      J.rev = e.rev; J.from = 'theme';
      if (typeof e.docHash === 'string' && HEXRE.test(e.docHash)) J.docHash = e.docHash;
      var h = headOf(g.data); J.jrev = h ? h.jrev : J.jrev; J.held.clear();
      if (J.steps.length) jDirty(J); else { J.written = J.ver; }
      jSay();
      return true;
    };
    // boot: does this page keep journals, and does its host have the store
    var jBoot = async function (q) {
      jallowed = !!api.hubOrb() && !sharedOf(q) && !(q && q.get('rebake') === '1') &&
        typeof root.GorbRunner !== 'function' && host.journal !== false;
      if (!jallowed) return;
      // the host says whether it keeps journals (GorbHost's journal flag; the hub always does)
      jstore = OrbTheme.hostInfo().journal ? 'yes' : 'none';
      if (jstore !== 'yes') return;
      var g = await jget('', false);
      if (g.ok) jslot = headOf(g.data);
      // v1.9.8: the replaced slot the store keeps (an older store answers its unsaved slot without
      // slot "previous", which is no previous one)
      var gp = await jcall(jurl('', '', '&previous=1&head=1'), { cache: 'no-store' });
      jprev = gp.ok && gp.data && gp.data.slot === 'previous' ? prevOf(gp.data) : null;
      if (typeof root.addEventListener === 'function') {
        root.addEventListener('beforeunload', function (e) { if (api.journalUnkept()) { e.preventDefault(); e.returnValue = ''; return ''; } });
        root.addEventListener('pagehide', function () { if (jn && jn.ver !== jn.written) jFlush(true); });
      }
      var d = root.document;
      if (d && typeof d.addEventListener === 'function') d.addEventListener('visibilitychange', function () { if (d.visibilityState === 'hidden' && jn && jn.ver !== jn.written) jFlush(true); });
    };

    /* ---- boot: drop the browser's old autosave; under the hub, move any My designs this
     * browser still holds from before K9 into the library as drafts (references only: they
     * never held their art), read the library, ask the hub what the orb runs, then do what
     * the page was opened for: ?entry=<name> opens that entry, ?rebake=1 runs Rebake all.
     * On a site, a design a stale refusal stashed opens first and takes their place. */
    // a boot that throws never reaches the open it was covering for
    api.boot = async function () {
      try { return await boot(); } catch (e) { opening(null); throw e; }
    };
    var boot = async function () {
      try { root.localStorage.removeItem(api.sessionKey()); } catch (e) { /* no storage */ }
      // a shared link opens a design nobody owns: this browser's library has nothing to do with it
      var qs = null; try { qs = new URLSearchParams(root.location.search); } catch (e) { qs = null; }
      if (sharedOf(qs)) return true;
      var hub = api.hubOrb();
      if (!hub) return false;
      var old = null; try { old = JSON.parse(root.localStorage.getItem(api.mineKey()) || 'null'); } catch (e) { old = null; }
      if (Array.isArray(old)) {
        var left = old.filter(function (x) { return x && x.name && x.doc; }), moved = 0;
        for (var i = 0; i < left.length; i++) {
          try { await saveDraft(left[i].name, left[i].doc, extrasOf(left[i])); moved++; }
          catch (e) { /* kept in the browser for the next boot */ }
        }
        if (moved === left.length) { try { root.localStorage.removeItem(api.mineKey()); } catch (e) { /* no storage */ } }
      }
      await api.libraryRefresh();
      await jBoot(qs);
      if (OrbTheme.hostInfo().kind !== 'web') try {
        var src = await hubJson(OrbTheme.hostUrl('/editor/source') + '?ip=' + encodeURIComponent(hub.ip) + '&slug=' + encodeURIComponent(hub.slug));
        // an orb behind the hub keeps its own editor, so its bakes are ones its app reads
        api.orbNote = (src && src.relation === 'newer' && src.orb_version && src.hub_version ? W('session.this-is-the-orb-s-own-slug', { slug: api.slug(), orbversion: src.orb_version, hubversion: src.hub_version }) : '');
      } catch (e) { api.orbNote = ''; }
      if (api.orbNote) say(W('session.heads-up-orbnote', { orbnote: api.orbNote }));
      var q = null; try { q = new URLSearchParams(root.location.search); } catch (e) { q = null; }
      // a design a stale refusal handed to this version of the editor opens instead of the open
      // this page was asked for, which is whatever the pre-reload tab had been asked for
      if (OrbTheme.hostInfo().kind === 'web' && handBack()) return true;
      var entry = q && q.get('entry');
      if (entry) await api.openEntry(entry);
      else if (q && q.get('rebake') === '1') await api.rebakeAll();
      // ?unsaved=1: the app's unsaved new design, its steps offered back
      else if (q && q.get('unsaved') === '1' && !q.get('theme')) await api.carryOn(true);
      return true;
    };

    /* ---- the design document. Every theme an editor bakes carries its design after the
     * banks, so it can be opened again from the card or the shelf; a design file is the same
     * document on its own. The OS keeps the bytes and never reads past the envelope. */
    api.doc = async function (withArt) {
      return Object.assign({ format: 'wc-design', schema: host.schema(), app: api.slug(), appVersion: api.version(), made: new Date().toISOString() },
        await contentOf(withArt));
    };
    // an older schema walked forward one pure step at a time; {doc: null, why} when a step is missing
    api.migrate = function (o) {
      var d = o, n = +o.schema, steps = host.migrate();
      while (n < host.schema()) {
        var step = steps[n];
        if (typeof step !== 'function') return { doc: null, why: W('session.that-design-is-schema-schema-and', { schema: o.schema, n: n, nx: n + 1 }) };
        d = Object.assign(step(JSON.parse(JSON.stringify(d))), { schema: n + 1 }); n++;
      }
      return { doc: d, why: null };
    };
    // the envelope's checks, in the order they are refused: {doc} ready for host.apply, or {why}
    api.check = function (o) {
      var me = api.slug(), schema = host.schema(), n = Number(o && o.schema);
      if (!o || o.format !== 'wc-design') return { why: W('session.that-design-is-not-one-this-editor') };
      if (o.app && o.app !== me) return { why: W('session.that-design-is-the-app-app-s-not-me', { app: o.app, me: me }) };
      if (Number.isInteger(n) && n >= 1 && n < schema) { var m = api.migrate(o); if (!m.doc) return { why: m.why }; o = m.doc; }
      if (!(Number.isInteger(n) && n >= 1) || n > schema) return { why: W('session.that-design-was-made-by-app', { app: o.app || me, appversion: o.appVersion || '?', schema: o.schema, version: api.version(), schemax: schema }) };
      // the schema alone decides (ruling 21): any change to what a design holds raises it, so
      // a newer release under this schema holds nothing this editor would drop on the next save
      return { doc: o };
    };
    // a design back into the editor: the envelope's refusals, then the app's own. A design an
    // older release made opens, and lastMade keeps that release so the opener can say so
    var relOf = function (v) { var g = /^v(\d+)\.(\d+)\.(\d+)(?:\+[0-9A-Za-z.-]+)?$/.exec(String(v || '')); return g ? [+g[1], +g[2], +g[3]] : null; };
    api.apply = function (o, from) {
      // the shared name a design was opened under (a site's ?shared= link): every apply sets it,
      // so opening anything else — a file, an entry, a fresh dial — puts the editor's own name back
      var sn = o && o.shared && typeof o.shared.name === 'string' ? o.shared.name : '';
      api.sharedName = sn && utf8Len(sn) <= 55 ? sn : null;
      var c = api.check(o);
      var why = c.why || host.apply(c.doc, from);
      var a = relOf(o && o.appVersion), b = relOf(api.version());
      api.lastMade = !why && a && b && (a[0] - b[0] || a[1] - b[1] || a[2] - b[2]) < 0 ? o.appVersion : null;
      return why;
    };
    // after an open: when an older release made the design, say that saving or sending updates it
    api.sayOpened = function (what) {
      if (api.lastMade) say(W('session.opened-what-made-with-slug-lastmade', { what: what, slug: api.slug(), lastmade: api.lastMade, version: api.version() }));
    };
    // the name an editor bakes under: the shared name while one stands, else its own
    api.bakeName = function (own) { return api.sharedName || own; };
    // open a file: a baked .orbtheme (its design read out of it) or a design file
    api.openFile = async function (file) {
      opening((file && file.name ? W('session.opening-name', { name: file.name }) : W('session.opening-the-file')));
      try { return await openFile(file); } finally { opening(null); }
    };
    var openFile = async function (file) {
      var G = root.GorbBake, bytes, text = null;
      try { bytes = new Uint8Array(await file.arrayBuffer()); } catch (e) { say(W('session.that-file-could-not-be-read')); return false; }
      if (bytes.length >= 4 && bytes[0] === 0x54 && bytes[1] === 0x52 && bytes[2] === 0x4f && bytes[3] === 0x47) {   // 'TROG': an .orbtheme
        var rd; try { rd = G.readDesign3(bytes); } catch (e) { say(W('session.not-opened-message', { message: e && e.message ? e.message : String(e) })); return false; }
        if (!rd.design) { say(W('session.not-opened-why', { why: rd.why })); return false; }
        text = new TextDecoder().decode(rd.design);
      } else text = new TextDecoder().decode(bytes);
      var o = null; try { o = JSON.parse(text); } catch (e) { say(W('session.not-opened-that-is-neither-an')); return false; }
      var why = api.apply(o, file.name);
      if (why) { say(W('session.not-opened-why', { why: why })); return false; }
      api.restart();
      api.opened = null;              // a file is nobody's design: the next save makes one
      api.sayOpened(file.name);
      return true;
    };
    /* import a file (§8.1 ruling 5): into the library first, then open it. An .orbtheme is
     * kept on the shelf as a theme (it folds a draft of its name, as any kept theme does); a
     * design file is saved as a draft, as it came. o: {nameOf(doc), thumb(doc), confirm(name)}:
     * the theme's name in a design, its picture, and whether to replace an entry of that name. */
    // the opening cover goes up only after the replace question: over it, the question cannot be answered
    var jImported = null;
    api.importFile = async function (file, o) {
      var r;
      jImported = null;
      try { r = await importFile(file, o || {}); } finally { opening(null); }
      if (r && jImported) ownName = jImported;
      // the journal of the entry the import filed: its anchor is what the library now serves
      if (r && jImported && jallowed) {
        var nm = jImported, g = jstore === 'yes' ? await jget(nm, true) : null, an = g && g.ok && g.data && g.data.anchor;
        if (an && Number.isInteger(an.rev) && typeof an.docHash === 'string') jBegin({ name: nm, rev: an.rev, docHash: an.docHash, from: 'draft', jrev: headOf(g.data) ? headOf(g.data).jrev : 0 });
        else { jBegin({ name: nm, from: 'draft' }); if (jn) jn.nostore = true; }
      }
      return r;
    };
    var importFile = async function (file, o) {
      var G = root.GorbBake, bytes, text = null, theme = false;
      if (!api.hubOrb()) { say(W('session.not-imported-offhub', { offhub: offHub })); return false; }
      try { bytes = new Uint8Array(await file.arrayBuffer()); } catch (e) { say(W('session.that-file-could-not-be-read')); return false; }
      if (bytes.length >= 4 && bytes[0] === 0x54 && bytes[1] === 0x52 && bytes[2] === 0x4f && bytes[3] === 0x47) {   // 'TROG': an .orbtheme
        theme = true;
        var rd; try { rd = G.readDesign3(bytes); } catch (e) { say(W('session.not-imported-why', { why: err(e) })); return false; }
        if (rd.design) text = new TextDecoder().decode(rd.design);
      } else text = new TextDecoder().decode(bytes);
      var doc = null;
      if (text != null) { try { doc = JSON.parse(text); } catch (e) { doc = null; } }
      if (!theme && !doc) { say(W('session.not-imported-that-is-neither-an')); return false; }
      var c = doc ? api.check(doc) : { why: null, doc: null };
      if (c.why) { say(W('session.not-imported-why', { why: c.why })); return false; }
      var name = c.doc && o.nameOf ? o.nameOf(c.doc) : '';
      if (!theme && !name) { say(W('session.not-imported-that-design-names-no')); return false; }
      if (name && api.libraryEntry(name) && o.confirm && !(await o.confirm(name))) { say(W('session.not-imported-name-is-still-the', { name: name })); return false; }
      opening((file && file.name ? W('session.importing-name', { name: file.name }) : W('session.importing-the-file')));
      try {
        if (theme) {
          var kept = await hubJson(OrbTheme.hostUrl('/library/keep') + app(), { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: bytes });
          name = (kept && kept.name) || name;
        } else await saveDraft(name, doc, { thumb: o.thumb ? await o.thumb(c.doc) : null });
      } catch (e) { say(W('session.not-imported-why', { why: err(e) })); return false; }
      await api.libraryRefresh();
      if (!c.doc) { say(W('session.imported-name-into-the-library-it', { name: name })); return true; }
      var why = api.apply(doc, file.name);
      if (why) { say(W('session.imported-name-into-the-library-but', { name: name, why: why })); return true; }
      api.restart();
      say((theme ? W('session.imported-name-into-the-library-as-a', { name: name }) : W('session.imported-name-into-the-library-as-a-2', { name: name })));
      api.sayOpened('“' + name + '”');
      jImported = name;
      return true;
    };
    // ?theme=<card stem> (the hub's Edit door): the design comes through the hub, off the card or the shelf
    var jOpenedTheme = null;
    api.openTheme = async function () {
      var r;
      jOpenedTheme = null;
      try { r = await openTheme(); } finally { opening(null); }
      // the save flow: the lock (a site's) and the version the design is now, read beside the
      // journal's own reads rather than before them, so the journal anchors as soon as it did
      if (r) { api.draftFrom = null; api.readLock().catch(function () {}); api.readCurrent().catch(function () {}); }
      if (r && jOpenedTheme && jallowed) {
        var t = jOpenedTheme;
        if (t.entry) await jEntryOpened(t.entry, t.hash);
        // a card or shelf theme has no entry yet: it journals into the unsaved slot, asked first
        else if (await api.beforeFresh()) jBegin({ from: 'blank' });
      }
      return r;
    };
    /* the bake an open hands over: `want` the name it must come out under, `mine` the status
     * lines that are this session's own ({keys}: the entries that say them; {words}: the same
     * lines' first words, for an editor whose lines are not words yet) (so they are never quoted back as the editor's reason),
     * and `line` the line said before the first bake. Answers {bytes} the bake made, or {why}: the
     * reason it did not, with no prefix on it, for the caller to say in its own sentence. */
    var bakeUnder = async function (want, mine, line) {
      if (!host.bake) return { why: W('session.this-editor-cannot-bake-here') };
      // a line is the session's own when the entry that said it is one of `mine`'s (a key, or a
      // key prefix ending in '-'); a line no entry said (an app not yet in words) by its words
      var ownLine = function (s) {
        var key = keyOf(s);
        for (var i = 0; i < mine.keys.length; i++) {
          var k = mine.keys[i];
          if (key && (key === k || (k.slice(-1) === '-' && key.slice(0, k.length) === k))) return '';
        }
        if (!key) for (var j = 0; j < mine.words.length; j++) if (s.slice(0, mine.words[j].length) === mine.words[j]) return '';
        return s;
      };
      var was = ''; try { was = ownLine(String((host.state && host.state().status) || '')); } catch (e) { was = ''; }
      say(line);
      // a React editor applies a design on its next render, so the first bake can still name the
      // watch before it: check the header and bake again, three bakes at most
      var vfy = root.GorbBake && typeof root.GorbBake.verifyBundle3 === 'function' ? root.GorbBake.verifyBundle3 : null;
      var bytes = null, got = want;
      for (var attempt = 0; attempt < 3; attempt++) {
        bytes = await host.bake();
        if (bytes === null || bytes === undefined) break;
        got = vfy ? (function (v) { v = v || {}; return String(v.name || (v.header && v.header.name) || ''); })(vfy(bytes)) : want;   // verifyBundle3 answers {header, sections}
        if (got === want || attempt === 2) break;
        await new Promise(function (r) { setTimeout(r, 1000); });
      }
      if (bytes === null || bytes === undefined) {
        var st = ''; try { st = ownLine(String((host.state && host.state().status) || '')); } catch (e) { st = ''; }
        return { why: st || was || W('host.the-bake-did-not-finish') };
      }
      if (got !== want) return { why: W('session.the-bake-came-out-named-got', { got: got }) };
      return { bytes: bytes };
    };
    /* ?shared=<design id>&download=1 (a site's share link, no sign-in): the design bundle
     * stands for the design and its art, the editor bakes it under the shared name
     * `<name> by @<handle>` and the file is what other people get. Nothing of it is saved:
     * the site keeps no baked theme, and this session holds no design id. */
    var openShared = async function (q) {
      api.opened = null;
      say(W('session.opening-the-shared-design'));
      var bundle = null;
      try {
        var rb = await fetch(OrbTheme.hostUrl('/shared/bundle?id=' + encodeURIComponent(q.get('shared'))));
        if (!rb.ok) { var se = ''; try { se = (await rb.json()).error || ''; } catch (e) { se = ''; } say(W('session.could-not-open-that-design-se', { why: se || W('session.the-server-answered-status', { status: rb.status }) })); return false; }
        try { bundle = JSON.parse(new TextDecoder().decode(new Uint8Array(await rb.arrayBuffer()))); } catch (e) { bundle = null; }
        if (!bundle || bundle.format !== 'orb-design-bundle' || bundle.bundle !== 1) { say(W('session.could-not-open-that-design-that-is')); return false; }
        var sd = await inflate(bundle.design, bundle);
        var why = api.apply(sd, W('session.the-shared-design'));
        if (why) { say(W('session.could-not-open-that-design-why', { why: why })); return false; }
      } catch (e) { say(W('session.could-not-open-that-design-message', { message: e && e.message ? e.message : String(e) })); return false; }
      api.restart();
      // v1.9.4: a plain open ends its "Opening…" line; a Download goes straight on to its own lines
      if (!api.lastMade && q.get('download') !== '1') say(W('session.opened-the-shared-design'));
      api.sayOpened(W('session.the-shared-design'));
      if (q.get('download') !== '1') return true;
      var want = api.bakeName(String((sd && (sd.themeName || sd.name || (sd.design && sd.design.name))) || 'design'));
      var mine = { keys: ['session.opening-the-shared-design', 'host.baking-', 'studio.baking-', 'session.baking-', 'clock.baking-', 'session.downloaded-', 'send.downloaded-', 'clock.downloaded-',
        'session.not-downloaded-', 'session.could-not-open-'], words: ['Opening the shared', 'Baking', 'Downloaded', 'Not downloaded', 'Could not open'] };
      var made = await bakeUnder(want, mine, W('session.baking-want-for-download', { want: want }));
      if (made.why) { say(W('session.not-downloaded-why', { why: made.why })); return true; }
      download(new Blob([made.bytes], { type: 'application/octet-stream' }), String(want).replace(/[\\/:*?"<>|\x00-\x1f\x7f]/g, '_') + '.orbtheme');
      say(W('session.downloaded-want', { want: want }));
      return true;
    };
    var openTheme = async function () {
      var q = null; try { q = new URLSearchParams(location.search); } catch (e) { q = null; }
      if (sharedOf(q)) return await openShared(q);   // a site's share link: sharedOf is web-only
      var id = q && q.get('theme'); if (!id || !/^[A-Za-z0-9_.-]{1,64}$/.test(id)) return false;
      if (OrbTheme.hostInfo().kind === 'web') {
        // under a web host the id is a site design, not a card theme: orb and src are ignored
        say(W('session.opening-the-design'));
        try {
          var rw = await fetch(OrbTheme.hostUrl('/theme/design?id=' + encodeURIComponent(id)) + (OrbTheme.hostInfo().assets ? '&refs=1' : ''));
          if (!rw.ok) { var we = ''; try { we = (await rw.json()).error || ''; } catch (e) { we = ''; } say(W('session.could-not-open-that-design-we', { why: we || W('session.the-server-answered-status', { status: rw.status }) })); return false; }
          var owb = new Uint8Array(await rw.arrayBuffer()), owh = await shaHex(owb);
          var ow = JSON.parse(new TextDecoder().decode(owb));
          if (OrbTheme.hostInfo().assets) ow = await inflate(ow, null);
          var whyw = api.apply(ow, W('session.the-design'));
          if (whyw) { say(W('session.could-not-open-that-design-whyw', { why: whyw })); return false; }
          api.restart();
          if (OrbTheme.hostInfo().designIds) {
            await api.libraryRefresh();
            var ent = lib.filter(function (e) { return e.design === id; })[0];
            api.opened = ent ? { id: id, name: ent.name } : null;
          }
          jOpenedTheme = api.opened ? { entry: api.opened.name, hash: owh } : {};
          // v1.9.4: the "Opening the design…" line ends with the open, as every other open's does
          // (it stayed up on the site, whose opens all come this way)
          if (!api.lastMade) say(api.opened ? W('session.opened-name', { name: api.opened.name }) : W('session.opened-the-design'));
          api.sayOpened(W('session.the-design'));
          return true;
        } catch (e) { say(W('session.could-not-open-that-design-message', { message: e && e.message ? e.message : String(e) })); return false; }
      }
      var ip = q.get('orb') || '', src = q.get('src') === 'shelf' ? 'shelf' : 'card';
      say((src === 'shelf' ? W('session.opening-the-theme-s-design-from-the') : W('session.opening-the-theme-s-design-from-the-2')));
      try {
        var r = await fetch(OrbTheme.hostUrl('/theme/design?') + (src === 'shelf' ? 'name=' + encodeURIComponent(id) : 'ip=' + encodeURIComponent(ip) + '&id=' + encodeURIComponent(id)));
        if (!r.ok) { var w = ''; try { w = (await r.json()).error || ''; } catch (e) { w = ''; } say(W('session.could-not-reopen-that-theme-w', { why: w || W('session.the-hub-answered-status', { status: r.status }) })); return false; }
        var o = JSON.parse(new TextDecoder().decode(new Uint8Array(await r.arrayBuffer())));
        var why = api.apply(o, (src === 'shelf' ? W('session.the-hub-s-shelf') : W('session.the-card')));
        if (why) { say(W('session.could-not-reopen-that-theme-why', { why: why })); return false; }
        api.restart();
        // as the library's open does: the "Opening…" line must not outlive the open
        if (!api.lastMade) say((src === 'shelf' ? W('session.opened-the-theme-from-the-hub-s') : W('session.opened-the-theme-from-the-card')));
        jOpenedTheme = {};
        api.sayOpened((src === 'shelf' ? W('session.the-theme-from-the-hub-s-shelf') : W('session.the-theme-from-the-card')));
        return true;
      } catch (e) { say(W('session.could-not-reopen-that-theme-message', { message: e && e.message ? e.message : String(e) })); return false; }
    };

    // the migration runner (_runner/migrate.js) hands itself the session and its host here,
    // so it can open designs through the same check and apply a person's Open takes; a page
    // that sets no window.GorbRunner never reaches this
    if (typeof root.GorbRunner === 'function') root.GorbRunner(api, host);

    return api;
  };
})(typeof window !== 'undefined' ? window : globalThis);
