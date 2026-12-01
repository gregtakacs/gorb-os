/* theme@1/motion — the strip recorder (motion-design.md §4, contract C-1/C-4).
 *
 * What a design looks like moving, kept beside what it looks like standing still: the
 * recorder draws the dial through the Panel path at the design's own rates and hands back two
 * vertical frame strips — `card` at 288 px per frame, `page` at the panel's own 466 — with the
 * small meta the player needs. The kit posts them beside the bake (session.js), the migration
 * runner records them beside a baked file (migrate.js), and the site keeps them as the still
 * picture's sibling: nothing here rides the .orbtheme, so the orb pays nothing for it.
 *
 * OrbTheme.stripRecorder(opts) — opts says what only the app knows:
 *   layersFor(date, gearFrame) -> the {under, live, top, keep} layer set as the app's Panel view
 *       builds it, forced to Panel and nothing hidden; null when there is nothing to draw.
 *       gearFrame is the gear step count at that pose: the app takes it modulo its own bank.
 *   rates() -> the design's own {hands, gears}, the pair the preview runs at.
 *   holds (optional) -> an array of milliseconds, one per frame: the scene's own slide-show
 *       timing, which stands in for the even rate and for rates() entirely (see below).
 *
 * The policy, to the letter of §4: frames are posed at the picture's pose time
 * (previewTime('pose')) plus k·1000/hands ms; frames = min(48, 4·hands), four seconds or
 * forty-eight steps, whichever is fewer; the gears advance through the same integer Bresenham
 * accumulators the preview's timer runs, iterated beat by beat at master = max(hands, gears),
 * a frame emitted on each hand beat carrying every gear step up to and including that beat —
 * which is what makes the strip the preview the author was shown, frame for frame.
 * ms = round(1000·frames/hands), the wall the player holds the last frame at.
 *
 * Holds mode (v1.9.16, motion-preview-design.md): a scene that is more a slide show than a
 * movement — a page held, a story opening, the next page — passes `holds`, an array of the
 * milliseconds each of its frames is held, and the recorder poses its frames on that list
 * instead of on the even rate: frame k is drawn at the picture's pose time plus the holds that
 * came before it, and its second argument is k itself, a scene having no gear steps to count.
 * frames is the list's length, ms its sum, fps the round figure a player that ignores holds
 * would want: min(60, max(1, round(1000·frames/ms))). rates is not asked for and a given one is
 * ignored. The bounds are the site validator's, kept here so an invalid scene is refused the
 * way every other refusal is — a null, quietly: 2 to 48 whole numbers, each from 40 to 5000 ms,
 * no more than 15000 ms all together. The meta the strip comes back with names the list right
 * after ms — { frames, fps, ms, holds, card?, page? } — holding a copy, never the caller's
 * array. Everything else is the same recorder: the caps, the encodings, the drop-one-kind rule.
 * And a strip recorded without holds — no key, or a key of undefined — is the strip this file
 * wrote before holds existed, bytes and meta alike, which is what keeps the clock's shelf still.
 *
 * Encoding: WebP q 0.80 (card) / 0.82 (page), support probed once per page by encoding a 1×1
 * and asking what came back. A strip that lands over its cap — 1.5 MiB of card, 4 MiB of page
 * — falls back to PNG once, and a PNG still over cap drops that strip alone. A WebP page strip
 * is attempted only while its height stays under WebP's own 16383 px ceiling, which for 466-px
 * frames is `frames ≤ 35`: above that the page is PNG or nothing. The card strip's worst case,
 * 48·288, always fits.
 *
 * The recorder is silent and it is optional: an encoding failure, a design too heavy to
 * compose, any exception at all, and it resolves null, which is the answer a caller treats as
 * "no motion" — the save, the bake and the picture go on exactly as they did. What it does hand
 * back obeys C-4 exactly, because the site believes none of it.
 */
(function (root) {
  'use strict';
  var OrbTheme = root.OrbTheme = root.OrbTheme || {};
  var G = function () { return root.GorbBake; };

  var CARD = 288, PAGE = 466;                       // C-1: px per frame, per kind
  var MAX_FRAMES = 48, MAX_FPS = 60;                // C-4: frames 2..48, fps 1..60
  var MS_MIN = 500, MS_MAX = 4001;                  // C-4: ms 500..4001, the even-rate mode only
  var HOLD_MIN = 40, HOLD_MAX = 5000, HOLDS_TOTAL_MAX = 15000;  // the site validator's holds bounds (motion-preview-design.md)
  var META_MAX = 512;                               // C-2/C-3: the meta part, in bytes
  var CAPS = { card: 1572864, page: 4194304 };      // C-4: 1.5 MiB and 4 MiB, one over is a drop
  var QUALITY = { card: 0.80, page: 0.82 };         // R3
  var WEBP_MAX = 16383;                             // WebP's own ceiling, in either dimension
  var FORM = { webp: 'image/webp', png: 'image/png' };

  function canvas(w, h) {
    if (typeof document === 'undefined' || !document.createElement) return null;
    var c = document.createElement('canvas');
    c.width = w; c.height = h;
    return c.getContext('2d') ? c : null;
  }
  function released(c) { if (c) { try { c.width = c.height = 0; } catch (e) { /* gone anyway */ } } }

  /* canvas.toBlob, as a promise that answers null rather than throwing: a browser without the
   * type asked for answers a Blob of another type, and one that cannot answer at all answers
   * nothing. The caller decides what a null is worth. */
  function toBlob(cv, type, q) {
    return new Promise(function (res) {
      var done = false;
      try {
        cv.toBlob(function (b) { if (!done) { done = true; res(b || null); } }, type, q);
      } catch (e) { if (!done) { done = true; res(null); } }
    });
  }
  function bytesOf(blob) {
    if (!blob) return null;
    var buf = typeof blob.arrayBuffer === 'function' ? blob.arrayBuffer()
      : typeof root.Response === 'function' ? new root.Response(blob).arrayBuffer() : null;
    return buf ? buf.then(function (b) { return b ? new Uint8Array(b) : null; }, function () { return null; }) : Promise.resolve(null);
  }

  // WebP support, probed once per page: encode a 1×1 and see what the browser says it wrote.
  var webp = null;
  function webpEncodable() {
    if (webp) return webp;
    webp = Promise.resolve().then(function () {
      var c = canvas(1, 1);
      if (!c) return false;
      return toBlob(c, FORM.webp, 0.8).then(function (b) { return !!b && String(b.type) === FORM.webp; });
    }).catch(function () { return false; });
    return webp;
  }

  /* One strip's bytes and the type they came out as, or null: WebP first when it is on offer
   * and the strip is short enough for the format, PNG as the one fallback. Over cap counts as
   * a failed encoding, so a big WebP falls back and a big PNG drops this kind alone. */
  async function encode(cv, kind, allowWebp) {
    var want = allowWebp && cv.height <= WEBP_MAX ? ['webp', 'png'] : ['png'];
    for (var i = 0; i < want.length; i++) {
      var type = want[i], b = await toBlob(cv, FORM[type], QUALITY[kind]), at = await bytesOf(b);
      if (at && at.length >= 12 && at.length <= CAPS[kind]) return { bytes: at, type: type };
    }
    return null;
  }

  /* The holds a scene asks for, or null for anything else: 2 to 48 whole numbers of ms, each
   * from HOLD_MIN to HOLD_MAX, no more than HOLDS_TOTAL_MAX of them together — the bounds the
   * site validator holds (motion-preview-design.md), kept here so an invalid scene is refused
   * before a canvas is asked for. The answer is a fresh dense array: the recorder never hands
   * the caller's own array back. */
  function holdsOf(hs) {
    if (!Array.isArray(hs) || hs.length < 2 || hs.length > MAX_FRAMES) return null;
    var out = new Array(hs.length), sum = 0;
    for (var i = 0; i < hs.length; i++) {
      var h = hs[i];
      if (!Number.isInteger(h) || h < HOLD_MIN || h > HOLD_MAX) return null;
      out[i] = h; sum += h;
    }
    return sum > HOLDS_TOTAL_MAX ? null : out;
  }

  /* The recorder. Resolves null, or the C-1 payload: the two strips — either of which may be
   * null, the meta names exactly the kinds that survived — and the meta that says how to play
   * them. Any exception at all, anywhere in it, is a null. */
  OrbTheme.stripRecorder = async function (opts) {
    try { return await record(opts || {}); } catch (e) { return null; }
  };

  async function record(o) {
    if (typeof o.layersFor !== 'function') return null;
    /* Two clocks, one recorder: no `holds` key (or an undefined one) is the even-rate mode this
     * file has always run, `holds` present is the scene's own — and a present-but-invalid list
     * is a refusal, like every other. A scene has no hand rate, so rates is required only when
     * the recorder is keeping the even one, and ignored when it is not. */
    var holds = o.holds === undefined ? null : holdsOf(o.holds);
    if (o.holds !== undefined && holds === null) return null;
    if (!holds && typeof o.rates !== 'function') return null;
    if (typeof OrbTheme.panel !== 'function' || typeof OrbTheme.previewTime !== 'function') return null;
    if (!G() || !G().panelPlate) return null;                     // no panel mirror, no Panel path
    var frames, ms, fps, hands = 0, gears = 0;
    if (holds) {
      frames = holds.length;                                      // the scene's own key frames
      ms = holds.reduce(function (a, h) { return a + h; }, 0);    // their sum, bounded by holdsOf
      fps = Math.min(MAX_FPS, Math.max(1, Math.round(1000 * frames / ms)));   // informational
    } else {
      var p = o.rates() || {}; hands = Math.round(+p.hands); gears = Math.round(+p.gears);
      if (!Number.isInteger(hands) || hands < 1 || hands > MAX_FPS) return null;
      if (!Number.isInteger(gears) || gears < 1 || gears > MAX_FPS) gears = hands;
      frames = Math.min(MAX_FRAMES, 4 * hands);                   // R2: four seconds, or 48 steps
      if (frames < 2) return null;
      ms = Math.round(1000 * frames / hands);
      if (!(ms >= MS_MIN && ms <= MS_MAX)) return null;           // a rate nothing would play
      fps = hands;
    }
    var pose = OrbTheme.previewTime('pose').getTime();
    if (!Number.isFinite(pose)) return null;

    var page = canvas(PAGE, frames * PAGE), card = canvas(CARD, frames * CARD), frame = canvas(PAGE, PAGE);
    if (!page || !card || !frame) { released(page); released(card); released(frame); return null; }
    try {
      var fx = frame.getContext('2d'), pcx = page.getContext('2d'), ccx = card.getContext('2d'), k = 0;
      /* One frame, drawn once: the page keeps it at home, the card gets it downscaled. `arg` is
       * the gear step count the even mode counts, or the frame's own index in a scene. */
      var drawAt = function (date, arg) {
        var layers = o.layersFor(date, arg);
        if (!layers) return false;
        if (!OrbTheme.panel(fx, layers, { mode: 'panel' })) return false;
        pcx.drawImage(frame, 0, 0, PAGE, PAGE, 0, k * PAGE, PAGE, PAGE);
        ccx.drawImage(frame, 0, 0, PAGE, PAGE, 0, k * CARD, CARD, CARD);
        return true;
      };
      if (holds) {
        // frame k is posed at the sum of the holds before it: 0, then h0, then h0+h1, …
        for (var at = 0, i = 0; i < holds.length; i++, k++) {
          if (!drawAt(new Date(pose + at), i)) return null;
          at += holds[i];
        }
      } else {
        /* The beats, on the preview's own accumulators (clock-logic.js's startTimer): each beat
         * adds its rate to each accumulator, and a step happens where the sum passes the master's
         * count. A frame is emitted on a hand beat and wears every gear step up to that beat. */
        var master = Math.max(hands, gears), hAcc = 0, gAcc = 0, steps = 0;
        for (var beat = 0; k < frames && beat <= frames * master; beat++) {
          var hStep = false, gStep = false;
          hAcc += hands; if (hAcc >= master) { hAcc -= master; hStep = true; }
          gAcc += gears; if (gAcc >= master) { gAcc -= master; gStep = true; }
          if (gStep) steps++;
          if (!hStep) continue;
          if (!drawAt(new Date(pose + k * 1000 / hands), steps)) return null;
          k++;
        }
        if (k !== frames) return null;                            // too few beats: no strip
      }
      var canWebp = await webpEncodable();
      var made = { card: await encode(card, 'card', canWebp), page: await encode(page, 'page', canWebp) };
      if (!made.card && !made.page) return null;                  // both kinds dropped: no motion
      var meta = { frames: frames, fps: fps, ms: ms };
      if (holds) meta.holds = holds.slice();                      // a copy, never the caller's list
      if (made.card) meta.card = { w: CARD, type: made.card.type };
      if (made.page) meta.page = { w: PAGE, type: made.page.type };
      if (JSON.stringify(meta).length > META_MAX) return null;    // C-2's cap on the meta part
      return { card: made.card ? made.card.bytes : null, page: made.page ? made.page.bytes : null, meta: meta };
    } finally {
      // the strips live in the bytes handed back, not in three canvases the page goes on holding
      released(page); released(card); released(frame);
    }
  }
})(typeof window !== 'undefined' ? window : globalThis);
