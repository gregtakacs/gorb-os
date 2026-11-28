/* news-layout.js — where the news app's words stand, and how the orb draws them: a port of
 * apps/news/layout.c and text.c (nl_list, nl_card, nl_message, nt_wrap, nt_chord), of main.c's
 * draw_stage and stage_body (which label carries which block, posed where), and of
 * main/stage/orb_label.c's orb_label_compose (a label's glyphs, centred, from the top of its box,
 * every line cut to the box). The editor's preview and the theme's own preview picture are drawn
 * with it, so what the stage shows is what the orb shows with the same theme and stories.
 *
 * Pure: a face is {lh, adv[95]} (the theme's values), a story {title, sum, src, age} with its
 * age in seconds. tools/host_news_test.py holds layout.c to the glass; the news editor's suite
 * holds this port to the same screens. */
(function (root) {
  'use strict';
  var R = 233, EDGE = 10, MAXW = 400, SHORT_W = 296, TITLE_W = 236, COUNT_W = 156;
  var LIST_TOP = 80, LIST_BOTTOM = 402, TITLE_Y = 34, FOOT_Y = 410, CARD_TOP = 64, CARD_BOTTOM = 396;
  var BODY_LINES = 12, TEXT_MAX = 224, BODY_MAX = 720, LABEL_TEXT_MAX = 191, SHOWN_MAX = 10;
  var F_TITLE = 0, F_HEAD = 1, F_HEAD_S = 2, F_META = 3, F_BODY = 4, F_FOOT = 5;
  var T_NORMAL = 0, T_ACCENT = 1, T_WARNING = 2, T_QUIET = 3;
  var HEAD0 = 0, META0 = 10, TITLE = 20, FOOT = 21, CHEAD = 22, CMETA = 23, CBODY = 24, CCOUNT = 25, MSG1 = 26, MSG2 = 27, N = 28;
  var LADDER = [{ per: 3, lines: 3, small: 0 }, { per: 5, lines: 2, small: 0 }, { per: 10, lines: 1, small: 1 }];
  var CARRIERS = [CBODY, 0, 1, 2, 3, 4], CARRY0 = 31, CARRIERS_OWN = [CBODY, 31, 32, 33, 34];

  /* ---- text.c ---- */
  var adv = function (f, c) { return c >= 0x20 && c <= 0x7E ? f.adv[c - 0x20] : f.adv[0x3F - 0x20]; };
  function ntW(f, s, n) { var w = 0; n = n == null ? s.length : n; for (var i = 0; i < n && i < s.length; i++) w += adv(f, s.charCodeAt(i)); return w; }
  function ntChord(y, r, edge) {
    var dy = y - r, room = r * r - dy * dy;
    if (room <= 0) return 0;
    var w = Math.trunc(2.0 * Math.sqrt(room)) - 2 * edge;
    return w > 0 ? w : 0;
  }
  // nt_wrap: at most `lines` lines of s, each no wider than its maxw, the last ending "..." when
  // the story goes on; `cap` the C buffer's size. Answers {n, text}
  function ntWrap(f, s, maxw, lines, cap) {
    var out = '', used = 0, p = 0, dots = 3 * adv(f, 0x2E);
    var at = function (i) { return i < s.length ? s.charCodeAt(i) : 0; };
    var room = function () { return out.length + 1 < cap; };
    while (at(p) && used < lines) {
      while (at(p) === 0x20) p++;
      if (!at(p)) break;
      var W = maxw[used] > 0 ? maxw[used] : 0, n = 0, brk = 0, w = 0;
      while (at(p + n)) {
        var a = adv(f, at(p + n));
        if (w + a > W) break;
        w += a; n++;
        if (!at(p + n) || at(p + n) === 0x20) brk = n;
      }
      var all = !at(p + n), take = all ? n : (brk ? brk : n), last = used === lines - 1;
      var rest = p + take;
      while (at(rest) === 0x20) rest++;
      var cut = last && !!at(rest);
      if (cut) {
        var tw = ntW(f, s.slice(p), take);
        while (take && tw + dots > W) tw -= adv(f, at(p + --take));
        var k = take;
        while (k && at(p + k) !== 0x20) k--;
        if (k > Math.floor(take / 2)) take = k;
        while (take && (at(p + take - 1) === 0x20 || at(p + take - 1) === 0x2C)) take--;
      }
      if (!take && !cut) break;
      if (used && room()) out += '\n';
      for (var i = 0; i < take && room(); i++) out += s[p + i];
      if (cut) for (var j = 0; j < 3 && room(); j++) out += '.';
      used++;
      p += take;
      if (cut) break;
    }
    return { n: used, text: out };
  }

  /* ---- layout.c ---- */
  function lineW(y, lh) {
    var row = y;
    if (y + lh <= R) row = y; else if (y >= R) row = y + lh; else row = R;
    var w = ntChord(row, R, EDGE);
    return w > MAXW ? MAXW : w;
  }
  function blockMaxW(id) {
    if (id >= META0 && id < META0 + SHOWN_MAX) return SHORT_W;
    if (id === FOOT || id === CMETA) return SHORT_W;
    if (id === TITLE) return TITLE_W;
    if (id === CCOUNT) return COUNT_W;
    return MAXW;
  }
  function screen() {
    var b = [];
    for (var i = 0; i < N; i++) b.push({ y: 0, lines: 0, face: 0, tone: 0, text: '' });
    return { b: b, body: '', markY: -1 };
  }
  function put(s, fc, id, y, face, tone, lines, src) {
    var b = s.b[id], f = fc.f[face];
    if (lines > 16) lines = 16;
    if (lines < 1 || !src) { b.lines = 0; return 0; }
    var mw = [];
    for (var i = 0; i < lines; i++) { mw[i] = lineW(y + i * f.lh, f.lh); if (mw[i] > blockMaxW(id)) mw[i] = blockMaxW(id); }
    var r = ntWrap(f, src, mw, lines, id === CBODY ? BODY_MAX : TEXT_MAX);
    if (id === CBODY) s.body = r.text; else b.text = r.text;
    b.y = y; b.lines = r.n; b.face = face; b.tone = tone;
    return r.n;
  }
  var metaOf = function (W, st) { return st.src + (st.ageText ? W.sep + st.ageText : ''); };
  function nlTop(sel, top, n, ladder) {
    var per = LADDER[ladder < 0 || ladder > 2 ? 0 : ladder].per;
    if (sel < top) top = sel;
    if (sel >= top + per) top = sel - per + 1;
    var last = n - per > 0 ? n - per : 0;
    if (top > last) top = last;
    if (top < 0) top = 0;
    return top;
  }
  function stories(s, fc, list, sel, top, L, y, metas) {
    var hf = L.small ? F_HEAD_S : F_HEAD, hl = fc.f[hf].lh, ml = fc.f[F_META].lh;
    s.markY = -1;
    for (var k = 0; k < SHOWN_MAX; k++) s.b[HEAD0 + k].lines = s.b[META0 + k].lines = 0;
    for (k = 0; k < L.per && k < SHOWN_MAX; k++) {
      var i = top + k;
      if (i < 0 || i >= list.length) break;
      if (k) y += L.small ? 0 : 4;
      if (y + (L.lines * hl + ml) > LIST_BOTTOM && k) break;
      var tone = i === sel ? T_ACCENT : T_NORMAL;
      var got = put(s, fc, HEAD0 + k, y, hf, tone, L.lines, list[i].title);
      if (i === sel) s.markY = y;
      y += got * hl;
      y += put(s, fc, META0 + k, y, F_META, i === sel ? T_ACCENT : T_QUIET, 1, metas[k]) * ml;
    }
    return y;
  }
  function nlList(fc, W, list, sel, top, ladder, foot, footTone) {
    var s = screen();
    if (ladder < 0 || ladder > 2) ladder = 0;
    var L = LADDER[ladder], metas = [];
    put(s, fc, TITLE, TITLE_Y, F_TITLE, T_ACCENT, 1, fc.title || W.title);
    for (var k = 0; k < L.per && k < SHOWN_MAX && top + k < list.length; k++) metas[k] = metaOf(W, list[top + k]).slice(0, 63);
    var end = stories(s, fc, list, sel, top, L, LIST_TOP, metas), slack = LIST_BOTTOM - end;
    if (slack > 8 && stories(s, fc, list, sel, top, L, LIST_TOP + Math.trunc(slack / 2), metas) > LIST_BOTTOM)
      stories(s, fc, list, sel, top, L, LIST_TOP, metas);
    put(s, fc, FOOT, FOOT_Y, F_FOOT, footTone, 1, foot);
    return s;
  }
  function endsCut(fitted, src) {
    var dots = fitted.length >= 3 && fitted.slice(-3) === '...';
    return dots && !(src.length >= 3 && src.slice(-3) === '...');
  }
  function cardAt(s, fc, W, st, y, most) {
    var hl = fc.f[F_HEAD].lh, bl = fc.f[F_BODY].lh;
    y += put(s, fc, CHEAD, y, F_HEAD, T_ACCENT, 4, st.title) * hl;
    y += put(s, fc, CMETA, y + 2, F_META, T_QUIET, 1, metaOf(W, st).slice(0, 63)) * fc.f[F_META].lh + 10;
    var room = Math.trunc((CARD_BOTTOM - y) / bl);
    if (room > most) room = most;
    return y + put(s, fc, CBODY, y, F_BODY, T_NORMAL, room, st.sum) * bl;
  }
  function nlCard(fc, W, list, sel) {
    var s = screen();
    if (sel < 0 || sel >= list.length) return s;
    var st = list[sel], end = cardAt(s, fc, W, st, CARD_TOP, BODY_LINES);
    var lines = s.b[CBODY].lines, slack = CARD_BOTTOM - end, cut = endsCut(s.body, st.sum);
    if (slack > 1) {
      var s2 = screen(), e2 = cardAt(s2, fc, W, st, CARD_TOP + Math.trunc(slack / 2), lines);
      if (e2 > CARD_BOTTOM || endsCut(s2.body, st.sum) !== cut) { s = screen(); cardAt(s, fc, W, st, CARD_TOP, BODY_LINES); } else s = s2;
    }
    put(s, fc, CCOUNT, FOOT_Y, F_FOOT, T_QUIET, 1, W.count(sel + 1, list.length));
    return s;
  }
  function nlMessage(fc, W, l1, l2, tone2) {
    var s = screen();
    put(s, fc, TITLE, TITLE_Y, F_TITLE, T_ACCENT, 1, fc.title || W.title);
    var y = 196, got = put(s, fc, MSG1, y, F_HEAD, T_NORMAL, 2, l1);
    put(s, fc, MSG2, y + got * fc.f[F_HEAD].lh + 8, F_META, tone2, 3, l2);
    return s;
  }

  /* ---- main.c: which label draws what, posed where ---- */
  // labels: {slot: {x, w, h, top (the label's baked top, 0), pad}}; answers
  // [{slot, text, tone, y (the label's top on the glass)}] and the extras' centres
  function stagePlan(s, fc, labels, pad) {
    var out = [], own = [0, 1, 2, 3].every(function (k) { return !!labels[CARRY0 + k]; });
    for (var i = 0; i < N; i++) {
      var b = s.b[i];
      if (i === CBODY || !b.lines) continue;
      var tone = b.face === F_HEAD_S ? (b.tone === T_ACCENT ? T_QUIET : T_WARNING) : b.tone;
      out.push({ slot: i, text: b.text, tone: tone, y: b.y - pad });
    }
    var body = s.b[CBODY], lh = fc.f[F_BODY].lh, lines = s.body ? s.body.split('\n') : [], line = 0;
    (own ? CARRIERS_OWN : CARRIERS).forEach(function (row) {
      var L = labels[row];
      if (!L) return;
      var room = lh > 0 ? Math.trunc((L.h - 2 * pad) / lh) : 0, chunk = [], n = 0, took = 0;
      while (body.lines && line < lines.length && took < room) {
        var len = lines[line].length;
        if (n + (n ? 1 : 0) + len > LABEL_TEXT_MAX) break;
        n += (n ? 1 : 0) + len; chunk.push(lines[line]); took++; line++;
      }
      if (!took) return;
      // a headline label carrying the summary is not also a headline here (the card has none)
      out = out.filter(function (o) { return o.slot !== row; });
      out.push({ slot: row, text: chunk.join('\n'), tone: T_NORMAL, y: body.y + (line - took) * lh - pad, body: true });
    });
    var extras = {}, mf = null, mx = -1;
    if (s.markY >= 0) for (var k = 0; k < SHOWN_MAX; k++) {
      var hb = s.b[HEAD0 + k];
      if (!hb.lines || hb.y !== s.markY) continue;
      mf = fc.f[hb.face];
      mx = R - Math.trunc(ntW(mf, hb.text.split('\n')[0]) / 2) - 10;
      break;
    }
    if (mx >= 0) extras.mark = [mx, s.markY + (mf ? Math.trunc(mf.lh / 2) : 0)];
    if (s.b[CMETA].lines) extras.rule = [R, s.b[CMETA].y + fc.f[F_META].lh + 3];
    if (s.b[TITLE].lines) extras.mast = [R, TITLE_Y + fc.f[F_TITLE].lh + 6];
    return { labels: out, extras: extras };
  }

  /* ---- orb_label.c: a label's glyphs on an RGBA plane ---- */
  // font {w, h, space, cov, adv, c0 [r,g,b], c1}; draws text centred in the box (halign 1,
  // valign 0), clipped to the padded box, onto rgba (W x H) with the box's top-left at (bx, by)
  function compose(rgba, W, H, bx, by, bw, bh, pad, font, text) {
    if (!font || !text) return;
    var x0 = pad, y0 = pad, x1 = bw - 1 - pad, y1 = bh - 1 - pad, lines = text.split('\n'), y = y0;
    for (var li = 0; li < lines.length; li++) {
      var ln = lines[li], lw = 0, i;
      for (i = 0; i < ln.length; i++) lw += font.adv[gi(ln.charCodeAt(i))];
      var x = x0 + Math.trunc(((x1 - x0 + 1) - lw) / 2);
      for (i = 0; i < ln.length && x <= x1; i++) {
        var g = gi(ln.charCodeAt(i));
        blit(rgba, W, H, font, g, bx + x, by + y, bx + x0, by + y0, bx + x1, by + y1);
        x += font.adv[g];
      }
      y += font.h;
    }
  }
  var gi = function (c) { return c >= 0x20 && c < 0x7F ? c - 0x20 : 0x3F - 0x20; };
  function blit(rgba, W, H, f, g, gx, gy, cx0, cy0, cx1, cy1) {
    var n = f.w * f.h;
    for (var y = 0; y < f.h; y++) {
      var py = gy + y;
      if (py < cy0 || py > cy1 || py < 0 || py >= H) continue;
      var t = f.h < 2 ? 0 : y / (f.h - 1), c = [0, 1, 2].map(function (k) { return f.c0[k] + (f.c1[k] - f.c0[k]) * t; });
      for (var x = 0; x < f.w; x++) {
        var px = gx + x;
        if (px < cx0 || px > cx1 || px < 0 || px >= W) continue;
        var a = f.cov[g * n + y * f.w + x] / 255;
        if (!a) continue;
        var o = (py * W + px) * 4;
        for (var k = 0; k < 3; k++) rgba[o + k] = Math.round(c[k] * a + rgba[o + k] * (1 - a));
      }
    }
  }

  root.NewsLayout = {
    LADDER: LADDER, F: { TITLE: F_TITLE, HEAD: F_HEAD, HEAD_S: F_HEAD_S, META: F_META, BODY: F_BODY, FOOT: F_FOOT },
    T: { NORMAL: T_NORMAL, ACCENT: T_ACCENT, WARNING: T_WARNING, QUIET: T_QUIET },
    B: { HEAD0: HEAD0, META0: META0, TITLE: TITLE, FOOT: FOOT, CHEAD: CHEAD, CMETA: CMETA, CBODY: CBODY, CCOUNT: CCOUNT, MSG1: MSG1, MSG2: MSG2, N: N },
    Y: { LIST_TOP: LIST_TOP, LIST_BOTTOM: LIST_BOTTOM, TITLE_Y: TITLE_Y, FOOT_Y: FOOT_Y, CARD_TOP: CARD_TOP, CARD_BOTTOM: CARD_BOTTOM },
    TITLE_W: TITLE_W, LABEL_TEXT_MAX: LABEL_TEXT_MAX,
    ntW: ntW, ntWrap: ntWrap, ntChord: ntChord, lineW: lineW, blockMaxW: blockMaxW, nlTop: nlTop,
    nlList: nlList, nlCard: nlCard, nlMessage: nlMessage, stagePlan: stagePlan, compose: compose,
  };
})(typeof window !== 'undefined' ? window : globalThis);
