#!/usr/bin/env node
'use strict';
// E7 Stage 2 (theme-editor-kit-plan §8.12): clock-host.js, the clock's part of Orb Manager's
// hosted editor. It registers the stateful contract, its templates and blank pass its own
// check, a design handed over is not handed back (and a template's own field order is the
// same watch), an edit the class makes itself is pushed to the host once, and a file the
// clock writes reads back as the same watch.
require('./headless-stub.js');
const E = global.WatchEngine;
let fails = 0, checked = 0;
const ok = (c, n, x) => { checked++; if (!c || process.env.VERBOSE) console.log((c ? 'PASS ' : 'FAIL ') + n + (x ? '  [' + x + ']' : '')); if (!c) fails++; };

// React, as far as a pane draws it here: elements are records, hooks run at once
global.React = window.React = {
  createElement: (type, props, ...kids) => ({ type, props: props || {}, kids }),
  createRef: () => ({ current: null }),
  useState: (v) => [v, () => {}],
  useEffect: (f) => { f(); },
  Fragment: 'frag',
};
// the words lookup and the kit's words, loaded first as host@1/page.html loads them
require(require('./runtime-paths.js').WORDS);
require(require('./runtime-paths.js').KIT_WORDS);
require(require('./runtime-paths.js').STUDIO);   // the shell's parts (fieldKit, Layers) the panes hand the class's values to
require('../clock-templates.en.js');             // the template table, first in editor.json's modules after the words
let app = null;
window.OrbHost = { register: (a) => { app = a; } };
window.__keys = []; window.addEventListener = (t, f) => { if (t === 'keydown') window.__keys.push(f); };
require('../clock-logic.js');
require('../clock-host.js');

(async () => {
  ok(!!app && app.slug === 'clock', 'clock-host.js registers the clock with the host');
  ok(['adopt', 'toDoc', 'fromDoc', 'bake', 'fit', 'picture'].every((k) => typeof app[k] === 'function'), 'the stateful contract: adopt, toDoc, fromDoc, bake, fit, picture');
  ok(['left', 'right', 'stage', 'tool', 'overlay'].every((k) => typeof app.panes[k] === 'function'), 'and all five panes');
  ok(JSON.stringify(app.steps.map((s) => s[0])) === '["movement","dial","parts","finish"]', 'the composer’s four steps, between the host’s Start and Render');
  ok(!app.play, 'no host play: the clock paces itself (fit)');
  const T = app.templates;
  ok(T.length === Object.keys(E.PRESETS).length && T.some((t) => t.key === app.start), 'a template per preset, the start among them', T.map((t) => t.key).join(','));
  const bad = T.filter((t) => app.check(t.make()));
  ok(!bad.length, 'every template passes the clock’s check', bad.map((t) => t.key).join(','));
  const blank = app.blank.make();
  ok(!app.check(blank) && blank.scratch && blank.dial === 'scratch', 'From scratch is the blank watch');
  ok(app.check({ design: {} }) && app.check(null), 'a file with no watch is refused');

  // ---- the plain start (clock-bench-phase1-design §3.1, §4.4, P1-6): the table names it the
  // recommended start, the app opens on it, and its words and design are the prototype's
  {
    const TAB = (window.OrbData || {})['templates:clock@en'];
    ok(TAB && TAB.recommend === 'plain' && app.recommend === 'plain' && app.start === 'plain',
       'the plain clock is the recommended start: the table says it, the app opens on it');
    const noWord = Object.keys(E.PRESETS).filter((id) => !(TAB.names[id] && TAB.names[id].name));
    ok(!noWord.length, 'every preset has its name in the table', noWord.join(','));
    ok(TAB.names.plain.untitled === 'Untitled clock' && TAB.names.plain.note.startsWith('A dial, the twelve hours'),
       'the plain entry carries the prototype’s note and its design’s name', TAB.names.plain.untitled);
    const pt = T.filter((t) => t.key === 'plain')[0];
    ok(pt.name === 'A plain clock' && /quickest way/.test(pt.note), 'the plain card says the table’s words, not the engine’s blurb', pt.name + ': ' + pt.note);
    const pd = pt.make();
    ok(pd.name === 'Untitled clock' && pd.dial === 'plain' && pd.scratch === false, 'the design it makes starts as Untitled clock', pd.name);
    const pc = pd.design.comps;
    ok(pc.length === 3 && pc.every((c) => c.type === 'hand' && c.host === 'dial') &&
       pc.map((c) => c.shows).join() === ['hour', 'minute', 'second'].join(), 'three centre hands and nothing else', pc.map((c) => c.shows).join(','));
    ok(pc.some((c) => c.shows === 'hour' && c.scale && c.scale.style === 'numerals'), 'the hour hand prints the twelve hours in arabic numerals', JSON.stringify(pc[0].scale || null));
    ok(pd.caseStyle === 'polished' && pd.glassStyle === 'domed' && !('surface' in pd.design), 'the polished case and the domed glass; the dial is the default enamel', pd.caseStyle + ' ' + pd.glassStyle);
    ok(/no dial and no hands, just the movement/.test(app.blank.note) && !/every part present/.test(app.blank.note),
       'the blank note is a whole sentence of its own now', app.blank.note);
  }

  // the host's c: what a pane is handed
  const pushed = [];
  const c = { d: null, step: 'movement', goStep() {}, size: 466, push: (d) => pushed.push(d), say() {}, ui: {}, setUi() {} };
  const draw = () => { const el = app.panes.left(c); el.type(el.props); };
  draw();
  const ctl = window.ClockHost.ctl();
  ok(!!ctl, 'the first pane makes the controller');
  await ctl.__mount;
  ok(ctl.ready, 'and it mounts');
  // a picture's bytes decoding after the face was built rebuild it, hosted as on the composer's
  // own page (Bronze, 2026-11-21: never bound hosted, so a bake shipped the fallback dial)
  {
    let builds = 0; const bm = ctl.buildMovement; ctl.buildMovement = function () { builds++; return bm.apply(this, arguments); };
    ctl.face(); const had = Object.keys(ctl.faces).length;
    if (typeof window.__assetDirty === 'function') window.__assetDirty('some-art');
    ctl.buildMovement = bm;
    ok(typeof window.__assetDirty === 'function' && had > 0 && Object.keys(ctl.faces).length === 0 && builds === 1,
       'a picture finishing its decode drops the faces and rebuilds the movement', had + ' faces before, ' + Object.keys(ctl.faces).length + ' after, ' + builds + ' builds');
  }

  const mod = window.ClockHost.templateSnap('modern');
  app.adopt(mod);
  ok(ctl.state.dial === 'modern', 'a design handed over is the class’s watch');
  draw();
  ok(pushed.length === 0, 'and is not handed back', String(pushed.length));
  // the same watch, its fields in another order (the host's stamps, a template's own build)
  const re = {}; Object.keys(mod).reverse().forEach((k) => { re[k] = mod[k]; });
  let sets = 0; const ss = ctl.setState; ctl.setState = function (p, cb) { sets++; return ss.call(this, p, cb); };
  app.adopt(Object.assign(re, { base: 'modern' }));
  ctl.setState = ss;
  ok(sets === 0, 'the same watch in another field order is no change', String(sets));

  // an edit the class makes itself: pushed once, then not again
  const sd = ctl.design().comps.find((x) => x.type === 'subdial');
  ctl.setComp(sd.id, { size: (sd.size || 40) + 3 });
  draw();
  ok(pushed.length === 1 && pushed[0].design.comps.find((x) => x.id === sd.id).size === (sd.size || 40) + 3, 'an edit in the class is pushed to the host', String(pushed.length));
  draw();
  ok(pushed.length === 1, 'once', String(pushed.length));
  sets = 0; ctl.setState = function (p, cb) { sets++; return ss.call(this, p, cb); };
  app.adopt(pushed[0]);
  ctl.setState = ss;
  ok(sets === 0, 'and the host’s copy coming back is no change', String(sets));

  // the host's name is the theme's: a rename in its top bar is what the bake and the file carry,
  // with no movement rebuilt and nothing handed back (Gold, 2026-11-08: a renamed design baked
  // as "Skeleton", and Send offered to replace the orb's own Skeleton with it)
  let builds = 0; const bm = ctl.buildMovement; ctl.buildMovement = function () { builds++; return bm.apply(this, arguments); };
  app.adopt(Object.assign({}, pushed[0], { name: 'E7 bench' }));
  ctl.buildMovement = bm;
  draw();
  ok(ctl.themeName() === 'E7 bench', 'a rename in the host is the class\u2019s theme name', ctl.themeName());
  ok(builds === 0 && pushed.length === 1, 'and rebuilds nothing, pushes nothing', builds + ' builds, ' + pushed.length + ' pushes');
  ok((await app.toDoc(pushed[0], false)).themeName === 'E7 bench', 'the file carries the new name');
  app.adopt(Object.assign({}, pushed[0], { name: 'Modern' }));
  ok(ctl.themeName() === 'Modern', 'and Undo past the rename takes the old name back');

  // the file: the clock's own shape, and back
  const doc = await app.toDoc(pushed[0], false);
  ok(doc && doc.dial === 'modern' && Array.isArray(doc.design.comps), 'the file is the clock’s designContent');
  const back = app.fromDoc(doc);
  ok(back && !app.check(back) && JSON.stringify(back.design.comps) === JSON.stringify(ctl.design().comps), 'which reads back as the same watch');
  ok(app.fromDoc({ dial: 'modern' }) === null, 'a file with no design reads as nothing');

  // a design file's sound upload survives the open (Gold, 2026-11-08: a library draft with its
  // own tick came back with the tick named and its PCM gone), and Undo back to it
  const sd0 = ctl.sndDesign();
  const withUp = Object.assign({}, doc, { themeName: 'Ticker', sounds: Object.assign({}, sd0, { tick: 'upload', up: { tick_loop: { name: 'tick.wav', pcm: [1, 2, 3], loop: true, rate: 22050, first: 0 } } }) });
  const opened = app.fromDoc(withUp);
  ok(!JSON.stringify(opened).includes('"pcm"'), 'the snapshot carries no PCM');
  app.adopt(opened);
  const upNow = () => ((ctl.sndDesign().up || {}).tick_loop || {}).name;
  ok(upNow() === 'tick.wav', 'an opened design\u2019s sound upload is the class\u2019s', String(upNow()));
  ok(ctl.sndDesign().up.tick_loop.pcm instanceof Int16Array && ctl.sndDesign().up.tick_loop.pcm[2] === 3, 'its samples are samples again, not the object JSON made of them');
  // the form a real file holds: a typed array through JSON is an object of indices
  const asSaved = JSON.parse(JSON.stringify(Object.assign({}, withUp, { sounds: Object.assign({}, withUp.sounds, { up: { tick_loop: { name: 'tick.wav', pcm: new Int16Array([-2984, 6262, 15342]), loop: false } } }) })));
  ok(!Array.isArray(asSaved.sounds.up.tick_loop.pcm), 'a saved file holds the samples as an object');
  app.adopt(app.fromDoc(asSaved));
  const revived = ctl.sndDesign().up.tick_loop.pcm;
  ok(revived instanceof Int16Array && revived.length === 3 && revived[0] === -2984 && revived[2] === 15342, 'and they open as the samples they were', String(revived && Array.from(revived)));
  app.adopt(opened);
  const inner = ctl.sndDesign();
  ok(!('upRef' in inner) && !('upSig' in inner) && !('upRef' in (await ctl.designContent(true)).sounds), 'the class holds neither the ref nor the fingerprint, so the design a bake embeds carries neither', Object.keys(inner).join());
  const doc2 = await app.toDoc(opened, true);
  ok(doc2.sounds.up.tick_loop && !('upRef' in doc2.sounds), 'and is in the file it writes, with no ref of the host\u2019s', JSON.stringify(Object.keys(doc2.sounds)));
  app.adopt(window.ClockHost.templateSnap('modern'));
  app.adopt(opened);
  ok(upNow() === 'tick.wav', 'Undo back to the opened design brings its upload back', String(upNow()));

  // a new upload is a change the host sees, even with the voice already "upload" (Gold: the live
  // size stayed put after a second tick.wav)
  draw(); const before = pushed.length;
  ctl.sndUpd((x) => { x.tick = 'upload'; x.up.tick_loop = { name: 'other.wav', pcm: [1, 2, 3, 4], loop: true, rate: 22050, first: 0 }; });
  draw();
  ok(pushed.length === before + 1 && /other\.wav/.test(pushed[pushed.length - 1].sounds.upSig || ''), 'a new sound upload is pushed to the host', (pushed.length - before) + ' pushes');
  ok(!JSON.stringify(pushed[pushed.length - 1]).includes('"pcm"'), 'still without its PCM');
  ok(!('upSig' in (await app.toDoc(pushed[pushed.length - 1], true)).sounds), 'and the file carries no fingerprint');

  // a movement that stops drawing (a hidden window pauses it) is said while the bake waits, and
  // the bake gives up in those words instead of holding Export on "Baking…" (2026-11-08)
  {
    const said = [], st3 = ctl.settled3;
    ctl.settled3 = () => false;
    window.ClockHost.STALL_MS = 400; window.ClockHost.SAY_AFTER_MS = 100;
    let why = null;
    try { await app.bake(window.ClockHost.snap(), { say: (t) => said.push(t) }); } catch (e) { why = e.message; }
    ctl.settled3 = st3; window.ClockHost.STALL_MS = 15000; window.ClockHost.SAY_AFTER_MS = 2000;
    ok(said.some((t) => /Waiting for the movement to finish drawing \(\d+ of \d+ frames\)/.test(t)), 'a wait for the movement is said', said.join(' | '));
    ok(/stopped drawing at \d+ of \d+ frames .*bring it to the front/.test(why || ''), 'and a movement that stops drawing gives up in words', why);
  }
  // the bake drives the class's update itself: with no pane drawing, a movement that needs a
  // rebuild is still rebuilt (Gold 2026-11-08: a re-timed bank sat at 8 of 15 frames)
  {
    let calls = 0; const cdu = ctl.componentDidUpdate, st3 = ctl.settled3;
    ctl.componentDidUpdate = function () { calls++; };
    ctl.settled3 = () => (calls >= 5 ? st3.call(ctl) : null);
    window.ClockHost.STALL_MS = 1500;
    let why = null;
    try { await app.bake(window.ClockHost.snap(), {}); } catch (e) { why = e.message; }
    ctl.componentDidUpdate = cdu; ctl.settled3 = st3; window.ClockHost.STALL_MS = 15000;
    ok(calls >= 5 && !/stopped drawing/.test(why || ''), 'a bake drives the class\u2019s update itself, so a rebuild needs no pane to draw', calls + ' updates · ' + (why || 'baked'));
  }
  // E6 (owner ruling 2026-11-26): a bake never depends on Pause. With the watch playing (the
  // ticker turning the bank while the bake runs), the host's bake hands back the theme, and the
  // watch is still playing after it
  {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const keepE6 = JSON.parse(JSON.stringify(window.ClockHost.snap()));
    app.adopt(window.ClockHost.templateSnap('plain'));
    ctl.setState({ playing: true }); ctl.startTimer();
    let turned = 0, last = ctl.state.frame;
    const spy = setInterval(() => { if (ctl.state.frame !== last) { turned++; last = ctl.state.frame; } }, 20);
    let why = null, out = null;
    try { out = await app.bake(window.ClockHost.snap(), {}); } catch (e) { why = e.message; }
    await sleep(600);
    clearInterval(spy);
    // node's canvases paint nothing, so here the walk ends at the baker's blank-plate tripwire; what
    // this holds is that a playing watch never keeps a bake at the movement's gate. The bytes of a
    // bake made while the watch plays are bake-parity.js's (the runner's hosted page plays) and the
    // browser proof's.
    ok((out && out.bytes) || /walked plate came back blank/.test(why || ''), 'E6: the watch playing, the bake goes through the movement\u2019s gate to the walk, never waiting on Pause', why || (out && out.bytes ? out.bytes.length + ' B' : 'nothing'));
    ok(ctl.state.playing && turned > 0, 'E6: and the watch kept playing through it, never paused for it', turned + ' frames turned');

    app.adopt(keepE6);
  }
  // E6: Pause pauses the whole watch: the stage's time (the hands, the cage, the dates) holds where
  // it was, Play goes back to live time, and a bake still reads the watch's own time, never the
  // pause. (The suite's clock is frozen and ticks a millisecond per read: live time moves by reads.)
  {
    ctl.setState({ playing: false, timeMode: 'live' });
    const t1 = ctl.stageNow().getTime();
    for (let i = 0; i < 50; i++) Date.now();
    const t2 = ctl.stageNow().getTime(), live = ctl.now().getTime();
    ok(t1 === t2, 'E6: paused, the stage shows the time it was paused at, hands and all', (t2 - t1) + ' ms moved');
    ok(live - t1 >= 50, 'E6: while the bake\u2019s clock (now) stays live', (live - t1) + ' ms on');
    ctl.setState({ playing: true });
    const t3 = ctl.stageNow().getTime(), now3 = Date.now();
    ok(t3 > live && now3 - t3 <= 5, 'E6: Play goes back to live time', (now3 - t3) + ' ms behind');
    ctl.setState({ playing: false }); const t4 = ctl.stageNow().getTime();
    ok(t4 > t1 + 50, 'E6: and the next Pause holds the new moment, not the old one', (t4 - t1) + ' ms later');
    ctl.setState({ playing: true });
  }
  ok(window.ClockHost.ctl().REBAKE_SETTLE_MS === 30000, 'a re-timed bake waits 30 s for the rebuilt movement, not 2 minutes');
  // a picture the design names that never loads is refused by name, never baked as the fallback
  // dial or hands the stage shows for it (Bronze, 2026-11-21)
  {
    const keep = JSON.parse(JSON.stringify(window.ClockHost.snap()));
    const bakeOf = async (patch) => {
      const d = JSON.parse(JSON.stringify(keep)); patch(d.design);
      let why = null, out = null;
      try { out = await app.bake(d, {}); } catch (e) { why = e.message; }
      return why || (out ? 'baked' : 'nothing');
    };
    const w1 = await bakeOf((dd) => { dd.wdArt = 'no-such-dial'; });
    ok(/the dial picture ‘no-such-dial’ did not reach the bake/.test(w1), 'a whole-dial picture with no bytes refuses the bake by name', w1);
    const w2 = await bakeOf((dd) => { const h = dd.comps.find((x) => x.type === 'hand' && x.shows === 'minute'); h.art = 'no-such-hand'; h.style = 'auto'; });
    ok(/the picture of hand \S+ \(‘no-such-hand’\) did not reach the bake/.test(w2), 'and so does a picture hand', w2);
    app.adopt(keep);
  }

  // Escape deselects on the hosted page too (the composer bound it in a mount the host skips)
  {
    const keys = window.__keys || [];
    ctl.setState({ sel: 'dial', selKind: 'dial' });
    keys.forEach((f) => f({ key: 'Escape', target: { tagName: 'CANVAS' } }));
    ok(keys.length > 0 && ctl.state.sel == null && ctl.state.selKind == null, 'Escape on the page deselects', keys.length + ' listeners');
    keys.forEach((f) => f({ key: 'z', ctrlKey: true, target: { tagName: 'CANVAS' }, preventDefault() {} }));
    ok(ctl.state.sel == null, 'and Ctrl+Z is not the class\u2019s to take: the host owns undo');
  }
  const f = app.fit();
  ok(f.rows > 0 && f.cap >= f.rows && f.pace > 0, 'the fit: the rows against the cap, and the pace', JSON.stringify(f));

  // the plain clock, adopted: the same verdict the composer's badge would give it (P1-6)
  app.adopt(app.templates.filter((t) => t.key === 'plain')[0].make());
  const fp = app.fit();
  ok(fp.rows > 0 && fp.cap >= fp.rows && fp.pace > 0, 'and the plain clock fits with a verdict of its own', JSON.stringify(fp));

  // K2 (v1.9.4): the host's Start over… door at the head of the clock's own layers list, the
  // pane the clock draws in place of the host's (so the kit's own head row never reached it)
  {
    let pressed = 0;
    const so = { label: 'Start over…', title: 'Open the start screen again over this design', on: () => { pressed++; } };
    const layers = (cc) => { const el = app.panes.left(cc); return el.type(el.props); };
    const flat = (n, out) => { out = out || []; if (Array.isArray(n)) n.forEach((k) => flat(k, out)); else if (n && typeof n === 'object') { out.push(n); flat(n.kids, out); } return out; };
    const quiet = Object.assign({}, c, { push() {} });
    const withDoor = layers(Object.assign({}, quiet, { startOver: so })), without = layers(quiet);
    ok(withDoor.type === window.OrbStudio.Layers && withDoor.props.start === so, 'K2: the clock hands the host’s Start over… to its layers list');
    ok(without.props.start === null, 'K2: and none when the host offers none (on the start step itself)');
    const btn = flat(withDoor.type(withDoor.props)).filter((n) => n.type === 'button' && flat(n.kids).length === 0 && (n.kids || []).join('') === 'Start over…')[0];
    ok(!!btn && btn.props.title === so.title, 'K2: the list’s head row draws it with the host’s words');
    btn.props.onClick();
    ok(pressed === 1, 'K2: and pressing it is the host’s Start over…');
  }

  // N1 (v1.9.4): no Go to menu leads out of Render, and the Right pane (with its step sync) is not
  // drawn there: a pick in the clock's list (the host counts it, c.leftPick) leaves Render for the
  // step the class is on, and nothing moves without a pick
  {
    const went = [];
    const atR = (pick) => { const cc = Object.assign({}, c, { push() {}, step: 'render', leftPick: pick, goStep: (s) => went.push(s) }); const el = app.panes.left(cc); el.type(el.props); };
    ctl.goStep('dial');
    atR(0);
    ok(went.length === 0, 'N1: on Render with no pick the clock leaves the host where it is', went.join());
    atR(1);
    ok(went.join() === 'dial', 'N1: a pick in the list takes the host to the clock’s step', went.join());
    atR(1);
    ok(went.length === 1, 'N1: once per pick', went.join());
    const so = Object.assign({}, c, { push() {}, render: { label: 'Render', note: 'n', on() {} } });
    const lay = app.panes.left(so); const L2 = lay.type(lay.props);
    ok(L2.props.render === so.render, 'N1: the clock hands the host’s Render row to its list');
  }

  ctl.stopTimer && ctl.stopTimer();
  // ---- v1.9.8 (owner 2026-11-28): the frame inspector closes ----------------------------------
  // The strip under the stage (the bank, Frame 02 / 8, the seam check) had no way out once shown.
  // Now: an x with an accessible name, Escape while focus is in it, and the toggle that opened it
  // closing it again; closing puts the stage back to normal playback.
  {
    const flat2 = (n, out) => { out = out || []; if (Array.isArray(n)) n.forEach((k) => flat2(k, out)); else if (n && typeof n === 'object') { out.push(n); flat2(n.kids, out); } return out; };
    const strip = () => { const el = app.panes.overlay(c); return el.type(el.props); };
    const tool = () => { const el = app.panes.tool(c); return flat2(el.type(el.props)); };
    const wait = () => new Promise((r) => setTimeout(r, 0));
    ctl.setState({ diag: false, playing: true, slow: false }); await wait();
    ok(strip() === null, 'frame inspector: shut, nothing is drawn under the stage');
    const tog = () => tool().filter((n) => n.type === 'button' && (n.kids || []).join('') === '\u2317')[0];
    ok(!!tog() && tog().props['aria-pressed'] === 'false', 'frame inspector: the toggle says it is off', tog() && tog().props['aria-pressed']);
    tog().props.onClick(); await wait();
    let S2 = strip();
    ok(!!S2 && S2.props.role === 'region', 'frame inspector: the toggle opens the strip, a named region', S2 && S2.props.role);
    ok(tog().props['aria-pressed'] === 'true', 'frame inspector: and the toggle says it is on');
    const x = flat2(S2).filter((n) => n.type === 'button' && n.props && n.props['aria-label'] === 'Close the frame inspector')[0];
    ok(!!x && (x.kids || []).join('') === '\u00d7', 'frame inspector: an x with the accessible name Close the frame inspector', x && JSON.stringify(x.props));
    // stepping a frame pauses the stage; the x closes and plays again
    const step = flat2(S2).filter((n) => n.type === 'button' && (n.kids || []).join('') === '\u2192')[0];
    step.props.onClick(); await wait();
    ok(ctl.state.playing === false, 'frame inspector: stepping a frame pauses the stage');
    ctl.setState({ slow: true }); await wait();
    x.props.onClick(); await wait();
    ok(strip() === null && ctl.state.diag === false, 'frame inspector: the x closes it');
    ok(ctl.state.playing === true && ctl.state.slow === false, 'frame inspector: closing plays the stage again at its own pace', JSON.stringify([ctl.state.playing, ctl.state.slow]));
    // Escape while focus is in it
    tog().props.onClick(); await wait();
    S2 = strip(); let stopped = false;
    S2.props.onKeyDown({ key: 'Tab', stopPropagation() {} }); await wait();
    ok(!!strip(), 'frame inspector: another key leaves it open');
    S2.props.onKeyDown({ key: 'Escape', stopPropagation() { stopped = true; } }); await wait();
    ok(strip() === null && stopped, 'frame inspector: Escape closes it, and goes no further');
    // the toggle closes it too, back to playback
    tog().props.onClick(); await wait();
    flat2(strip()).filter((n) => n.type === 'button' && (n.kids || []).join('') === '\u2190')[0].props.onClick(); await wait();
    tog().props.onClick(); await wait();
    ok(strip() === null && ctl.state.playing === true, 'frame inspector: the toggle that opened it closes it, playing again');
  }

  // ---- the dead chime (v1.9.11): a design's uploads never ride into the next design -----------
  // stateOf(d) fell back to the uploads the editor currently holds for that dial (its `held`), so
  // opening a design with no upRef took the PREVIOUS document's chime: on the 2026-11-28 beta
  // import 340 designs came out carrying someone else's chime (3 across accounts). A snapshot's
  // uploads come only from that snapshot: its upRef in ups, or a held whose signature equals its
  // upSig (the Undo-within-one-design case); anything else is none.
  {
    const upName = (k) => (((ctl.sndDesign() || {}).up || {})[k] || {}).name || null;
    // a design file for the plain dial, carrying (or not) an uploaded hour chime
    const baseDoc = () => { const s = window.ClockHost.templateSnap('plain'); return { dial: 'plain', design: s.design, cfg: s.cfg, caseStyle: s.caseStyle, caseMetal: s.caseMetal, glassStyle: s.glassStyle, train: s.train, caseOpen: s.caseOpen, themeName: 'X' }; };
    const chime = (name) => ({ chime_hour: { name: name, pcm: [1, 2, 3, 4, 5, 6, 7, 8], loop: false, rate: 22050, first: 0 } });
    const docWith = (name, withChime) => { const d = baseDoc(); d.themeName = name; d.sounds = withChime ? { tick: 'upload', pattern: 'none', slots: { chime_hour: 'upload' }, up: chime('chime_hour.wav') } : { tick: 'mantel', pattern: 'none', slots: {}, up: {} }; return d; };

    // opening A (with its chime) then B (with none) never carries A's chime into B
    app.adopt(app.fromDoc(docWith('Design A', true)));
    ok(upName('chime_hour') === 'chime_hour.wav', 'dead chime setup: design A opened with its uploaded chime', String(upName('chime_hour')));
    app.adopt(app.fromDoc(docWith('Design B', false)));
    ok(!upName('chime_hour'), 'dead chime: opening a design with no uploads carries none over', String(upName('chime_hour')));
    const expB = await app.toDoc(window.ClockHost.snap(), true);
    ok(!(expB.sounds && expB.sounds.up && expB.sounds.up.chime_hour), 'dead chime: that design\u2019s bake/export carries no chime_hour sound', JSON.stringify(Object.keys((expB.sounds && expB.sounds.up) || {})));

    // the same through a template: A's chime never rides into a freshly chosen template
    app.adopt(app.fromDoc(docWith('Design A', true)));
    app.adopt(window.ClockHost.templateSnap('plain'));
    ok(!upName('chime_hour'), 'dead chime: opening a template carries no upload over', String(upName('chime_hour')));

    // and through From scratch (a scratch design with its own chime, then From scratch again)
    const sDoc = Object.assign(baseDoc(), { dial: 'scratch', themeName: 'Scratch A', sounds: { tick: 'upload', pattern: 'none', slots: { chime_hour: 'upload' }, up: chime('chime_hour.wav') } });
    app.adopt(app.fromDoc(sDoc));
    ok(upName('chime_hour') === 'chime_hour.wav', 'dead chime setup: a scratch design with its uploaded chime', String(upName('chime_hour')));
    app.adopt(window.ClockHost.scratchSnap());
    ok(!upName('chime_hour'), 'dead chime: From scratch carries no upload over', String(upName('chime_hour')));

    // inside one design (plain, no file uploads): an editor upload survives an edit, an Undo and a Redo
    app.adopt(app.fromDoc(docWith('Design A', false)));
    ctl.sndUpd((x) => { x.tick = 'upload'; (x.slots = x.slots || {}).chime_hour = 'upload'; x.up.chime_hour = { name: 'my_chime.wav', pcm: [9, 8, 7, 6, 5, 4, 3, 2, 1], loop: false, rate: 22050, first: 0 }; });
    draw();
    const hEdit = JSON.parse(JSON.stringify(window.ClockHost.snap()));
    const hh = ctl.design().comps.find((x) => x.type === 'hand' && x.shows === 'hour');
    ctl.setComp(hh.id, { size: (hh.size || 10) + 1 }); draw();
    const hNow = JSON.parse(JSON.stringify(window.ClockHost.snap()));
    app.adopt(hEdit);
    ok(upName('chime_hour') === 'my_chime.wav', 'dead chime: Undo within one design keeps its own upload', String(upName('chime_hour')));
    app.adopt(hNow);
    ok(upName('chime_hour') === 'my_chime.wav', 'dead chime: and Redo keeps that design\u2019s own upload', String(upName('chime_hour')));

    // the leaky undo (owner's beta import): A's editor-uploaded chime, then open another design B,
    // then go back to A through the host's history — A must never come back wearing B's chime.
    app.adopt(app.fromDoc(docWith('Design A', false)));
    ctl.sndUpd((x) => { x.tick = 'upload'; (x.slots = x.slots || {}).chime_hour = 'upload'; x.up.chime_hour = { name: 'my_chime.wav', pcm: [1, 2, 3, 4], loop: false, rate: 22050, first: 0 }; });
    draw();
    const hA = JSON.parse(JSON.stringify(window.ClockHost.snap()));
    app.adopt(app.fromDoc(Object.assign(baseDoc(), { themeName: 'Design B', sounds: { tick: 'upload', pattern: 'none', slots: { chime_hour: 'upload' }, up: chime('other_bell.wav') } })));
    ok(upName('chime_hour') === 'other_bell.wav', 'dead chime: B shows its own upload', String(upName('chime_hour')));
    app.adopt(hA);
    ok(upName('chime_hour') !== 'other_bell.wav', 'dead chime: returning to A after B never carries B\u2019s upload into A', String(upName('chime_hour')));

    // two designs each with its own file upload, opened in turn, keep exactly their own
    const Ad = app.fromDoc(docWith('Design A', true));
    const Bd = app.fromDoc(Object.assign(baseDoc(), { themeName: 'Design B', sounds: { tick: 'upload', pattern: 'none', slots: { chime_hour: 'upload' }, up: chime('other_bell.wav') } }));
    app.adopt(Ad); const a1 = upName('chime_hour');
    app.adopt(Bd); const b1 = upName('chime_hour');
    app.adopt(Ad); const a2 = upName('chime_hour');
    ok(a1 === 'chime_hour.wav' && b1 === 'other_bell.wav' && a2 === 'chime_hour.wav', 'dead chime: two designs with their own uploads keep exactly their own', [a1, b1, a2].join(' / '));
  }

  console.log((fails ? 'RESULT: FAIL — ' + fails + ' of ' + checked + ' checks' : 'RESULT: PASS — ' + checked + ' checks'));
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL threw ' + (e && e.stack || e)); process.exit(1); });
