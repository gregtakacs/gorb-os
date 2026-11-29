# preview-rates 1 — two clock ticks over one canvas

**Read first:** the "Orchestrator review (binding, 2026-11-29)" section in `docs/specs/preview-rates-design.md` overrides anything here that disagrees.

Step 1 of 2. Branch `design/preview-rates`. Design doc: `docs/specs/preview-rates-design.md` (read
it first; §2, §3, §4 are this step). Also read: `apps/clock/AGENTS.md` §5 and §6,
`apps/clock/editor/clock-logic.js` — `budget()` 135-175 (`devFps`), `_devPace` 201+ and its plan-4
tail (`b.dev.gears`), `now()/stageNow()` 527-536, `componentDidUpdate` 1740-1761, `startTimer()`
1762-1772, `drawMain()` 2021-2028, `drawPanel` call, `renderVals0()` 5008-5016, `slowLabel` ~5831 —
`tools/orb-manager/web/runtime/theme@1/preview.js` (`ticker`),
`apps/clock/editor/_selftest/headless-pace-choice.test.js` (stub-budget test style).

**Files this step may touch:** `apps/clock/editor/clock-logic.js` only. No kit files, no new word
keys, no engine, no bake. (The step-2 test suite lives in `_selftest/`; it lands next step.)

## Contract (owner ruling — what the finished step must do)

The preview advances hands at `pair.hands` steps/second and the gearbank at `pair.gears`
steps/second, where the pair comes from one function the labels already agree with; N fps is N
**discrete** steps; re-prices retarget on the next beat without a jump; equal rates must be
bit-for-bit today's behavior; a paused still pose stops repainting.

## Changes

### 1. `_ratePair()` — next to `devFps()` (clock-logic.js:175)

```js
/* The pair the preview runs at and the readout quotes (design/preview-rates §2): hands exactly
 * what devFps() says, gears the plan's split rate when one landed, else the same number. One
 * function for the timer, the restart check and the slow chip. */
_ratePair() {
  const b = this.budget(), d = b.dev, lim = (v) => {
    const n = Math.round(+v); return Number.isFinite(n) ? Math.max(1, Math.min(b.fps, n)) : b.fps; };
  const hands = lim(Math.min(b.fps, d.model != null ? d.model : d.pace));
  return { hands, gears: d.gears != null ? lim(d.gears) : hands };
}
devFps() { return this._ratePair().hands; }
```

`devFps()` keeps its name (the Timing labels, `sweepBeat3` fallbacks at 4024/4029 and the
`clock-dev` lint read it): same number as today, now clamped hostile-safe. Assert
`_ratePair().gears >= 1 && <= b.fps` never fires for `d.gears ∈ {0, NaN, Infinity, 4.7, undefined}`.

### 2. Two clocks in `startTimer()` (clock-logic.js:1762)

Keep the single `OrbTheme.ticker` (one interval, its `slow` flag unchanged); run the beat machine in
the callback. Replace the body:

```js
startTimer() {
  if (this._tick) this._tick.stop();
  const p = this._ratePair(), master = Math.max(p.hands, p.gears);
  this._lastSlow = this.state.slow; this._lastF = p.hands; this._lastG = p.gears;
  this._hAcc = 0; this._gAcc = 0;   // Bresenham phase: zeroed on (re)start only
  this._tick = window.OrbTheme.ticker(master, this.state.slow, () => {
    let hStep = false, gStep = false;
    this._hAcc += p.hands; if (this._hAcc >= master) { this._hAcc -= master; hStep = true; }
    this._gAcc += p.gears; if (this._gAcc >= master) { this._gAcc -= master; gStep = true; }
    if (hStep) this._poseMs = this.quantize(this.stageNow());           // E6 freeze respected: stageNow is frozen when paused
    if (gStep && this.state.playing && !this.rendering && this.gt.length === this.B)
      this.setState((s) => ({ frame: (s.frame + 1) % this.B }));        // rides componentDidUpdate's drawMain
    else if (hStep || this._poseMs == null) this.drawMain();            // gear-only beat changed nothing without a bank
    else if (!this.state.playing) this.drawMain();                      // today's repaint while paused (selections)
  });
}
```

(The exact if-ladder may be reshaped, but the four tests in step 2 pin: hands step count, frame step
count, `drawMain` called once per beat that moved something, zero `drawMain` calls when a pose is
frozen *and* selections unchanged — implement the freeze-skip by comparing the drawn pair:
keep `this._drawnMs`/`this._drawnFrame` set inside `drawMain` and skip when both match and
`!this.state.playing`... simpler sanctioned form: skip the `!playing` repaint when neither `hStep`
nor the selection/opt key changed — the step-2 suite pumps exactly: playing+bank (frame moves),
playing+split (frame moves on gear beats only), paused+pose (no draw at all after the settle beat).
Choose the minimal shape that passes those, and note the choice in the commit message.)

### 3. `_poseMs` — the quantized stage time (preview-only)

```js
// design/preview-rates §3: preview motion is quantized to the rate the readout quotes. The bake
// and export keep calling compose with their own dates; only the stage reads this.
quantize(d) { const h = this._ratePair().hands; return Math.floor(d.getTime() * h / 1000) * 1000 / h; }
poseNow() { return new Date(this._poseMs != null ? this._poseMs : this._poseMs = this.quantize(this.stageNow())); }
```

In `drawMain()` (2023) replace `this.stageNow()` with `this.poseNow()` — the one line; `drawPanel`
receives the same `d`. Also the click-pick path at 2376 (`pick()`'s tourbillon/comp hit test) must
read `poseNow()` so a click maps to what is drawn. Initialize `this._poseMs = null` at construction
alongside `_lastF`. Thumbnail draws (2562) keep `stageNow()` — thumbs are not the stage.
`_poseMs` must be invalidated whenever `stageNow()`'s inputs change while paused (timeMode, dial
switch): the cDU keys that already force `drawLayers` re-pose naturally; add `this._poseMs = null`
to the `fk !== this._fk` branch.

### 4. Restart key (`componentDidUpdate`, clock-logic.js:1750)

`if (this._lastSlow !== this.state.slow || this._lastF !== p.hands || this._lastG !== p.gears)`,
with `p = this._ratePair()` computed once — a split plan that lands mid-drag restarts the timer onto
the new pair on that same commit; `_poseMs` and `state.frame` survive (no jump), accumulators zero.

### 5. Slow chip (renderVals0's `slowLabel`, ~5831)

When a split is planned (`HB.dev.gears != null && HB.dev.gears !== DEV`), the slow state quotes both
fifths using the **existing** key `clock.dev-fps-gears-gears` with
`{ dev: max(1, round(DEV/5)), gears: max(1, round(G/5)) }`; otherwise today's `clock.value-fps`.
No new word keys — `node tools/text-snapshot.js --check apps/clock` must stay green untouched.

## Acceptance / verify

- `node apps/clock/editor/_selftest/headless-test.js` — every existing clock suite green (the
  pace-choice labels test pins the dev-fps strings; devFps()'s number is unchanged).
- `node tools/bake-parity.test.js` — the bake artifact byte-identical (proves the preview seam is
  display-only).
- Scope guard + gate: `test -z "$(git diff --name-only design/preview-rates -- apps docs tools main
  | grep -v '^docs/specs/preview-rates\|^apps/clock/editor/clock-logic.js')" && export
  GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH PYTHON=python3 && make check-editor`.
