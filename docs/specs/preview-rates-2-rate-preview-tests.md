# preview-rates 2 — the rate-preview suite

**Read first:** the "Orchestrator review (binding, 2026-11-29)" section in `docs/specs/preview-rates-design.md` overrides anything here that disagrees.

Step 2 of 2, after `preview-rates-1-two-clock-timer.md` (read that and the design doc first). Also
read: `apps/clock/editor/_selftest/README.md`, `headless-pace-choice.test.js` (the mount + stub-
budget pattern this copies), `headless-pace.test.js`, and `headless-test.js:18` (suites named
`headless-*.test.js` are discovered automatically — dropping the file in registers it).

**Files this step may touch:** `apps/clock/editor/_selftest/headless-preview-rates.test.js` (new),
and `apps/clock/editor/clock-logic.js` **only if a step-1 assertion exposes a real defect** (each
fix gets its own commit message line). If step 1's shape needs a change no test here can pin, amend
step 1 and say so in the commit.

## The suite

`headless-preview-rates.test.js`, node-run, own process, the standard header:
`headless-stub.js`, `React = {createRef}`, `global.GorbBake = require(BAKER)`,
`global.ClockLogic(DCLogic)` with the do-nothing `setState`/`forceUpdate` prototype stubs. One fake
clock for the whole file:

```js
// fake OrbTheme: ticker records (fps, slow, cb) and hands back a manual pump; Date.now is a field.
const tickers = [];   // {fps, slow, cb, stopped}
global.window.OrbTheme.ticker = (fps, slow, cb) => { const t = { fps, slow, cb, stopped: false };
  tickers.push(t); return { stop() { t.stopped = true; } }; };
let NOW = 1764320000000; global.Date.now = () => NOW;   // WatchEngine reads getMilliseconds off new Date(NOW)
const pump = (t, n) => { for (let i = 0; i < n; i++) t.cb(); };
```

(The stub's `OrbTheme.previewTime` already implements live/pose/cycle over `Date.now` — leave it.
`drawMain` is recorded by replacing `it.drawMain = () => { draws++; }`; `it.rendering = false`,
`it.gt` a length-B array of truthy canvases, `it.B` matching.)

`budget()` stubs carry realistic `_devPace` shapes: one-rate
`{fps: 15, measured: true, dev: {pace: 11, need: 11, model: 11, cross: 0, cov: 0, why: ''}}`,
split `{fps: 15, ..., dev: {pace: 11, model: 11, gears: 4, planned: true, ...}}`, unmeasured
`{fps: 30, dev: {pace: 30, model: null, cross: 0, cov: 0, why: ''}}`.

## Assertions (the contract, one ok() per line — every clause of the ruling)

**A. The one rate function.**
1. split stub → `_ratePair() == {hands: 11, gears: 4}`; `devFps() == 11 == _ratePair().hands`.
2. one-rate and unmeasured stubs → `gears === hands`.
3. hostile pair: `dev: {pace: NaN, model: NaN}` → falls to `b.fps`; `dev.gears` in {0, NaN,
   Infinity, -3, 4.7} → each lands in `[1, b.fps]` integers (4.7→5, 0→1 or hands-fallback —
   assert within the clamp, not a specific pick).
4. a stub `b.fps: 0` → no throw, pair ≥ 0-safe (`Math.max(1, …)` path), no NaN anywhere.

**B. One ticker, equal rates = today.** one-rate stub, `startTimer()` → `tickers.length == 1`,
its `fps == devFps()`, `slow == state.slow`; `it._tick.stop()` then restart → predecessor
`stopped == true`.

**C. Split = master clock + exact beats.** split stub (11/4, master 11): after `pump(T, 11·k)`,
hand-pose updates `== 11k` and frame advances `== 4k` **exactly** (integer accumulators — assert
numbers, not tolerances); `drawMain` called ≤ once per beat. Over `pump(T, 11·15·60)` (60 s) the
counts stay 660/240 — no phase drift.

**D. Quantization — N fps is N steps.** playing, live, sweep stub at hands 11: capture the date
`drawMain` poses with (spy on `poseNow()`); over one pumped second there are exactly 11 distinct
posed times, each on the 1/11 s grid (`ms·11/1000 ∈ ℤ`), and consecutive ones differ by exactly
1/11 s of wall — no sub-beat movement when `NOW` is advanced between beats.

**E. Ticked hand on its beat.** cfg `tick: 2` (2 ticks/s) at hands 11: the posed times step every
beat, and the seconds hand's engine-side floor keeps the hand still between a beat's 1/2-second
boundaries — assert via `WatchEngine.handAngle` on the posed dates: at most 2 distinct hand angles
per second.

**F. Gear beats alone don't move hands; hand beats don't move gears.** split, playing: a window of
beats containing only gear beats → the posed date string unchanged across the `drawMain` spy while
`state.frame` advanced by 1; hand-only beats → frame unchanged.

**G. Re-price storm.** flip the stub budget between (11,4) and (15,15) before every other beat, 50
restarts: every tickers entry but the live one `stopped == true` (exactly one live interval); the
posed date and `state.frame` never move backwards across a restart; pump after settling → beats
match the final pair (C-style exact counts).

**H. Still pose, no repaint.** `playing: false`: `stageNow()` freezes under the E6 pause rule (it
freezes in *every* timeMode — a paused live watch holds its moment), so pumping 30 beats must
produce 0 `drawMain` calls after the first settle draw, with the posed date identical across them.
This pins the ruling's "a still pose stays still" as *stops repainting*, and pins E6's freeze as the
preview's source of stillness.

**I. Hidden tab, then shown.** fire the `_vis` handler with `document.hidden` flipped: playing
paused as today; with a throttled pump (one beat per fake second, `NOW` advancing a minute between
beats) no burst: exactly one pose step per beat; on unhide, one hand beat re-poses within 1/11 s of
the quantized `Date.now()`.

**J. Slow stays a fifth.** split stub + `state.slow`: ticker created with the master rate and
`slow: true` (the kit's flag does the fifth — assert the ticker arg pair, not a divided number);
the slow chip in `renderVals0()` quotes both fifths (`clock.dev-fps-gears-gears` copy, dev: 2,
gears: 1 for the 11/4 stub) via the same stub-mount style as `headless-pace-choice.test.js`.

**K. No new words.** `node tools/text-snapshot.js --check apps/clock` green in verify (guards clause
J's no-key rule).

## Acceptance / verify

`set -o pipefail; test -z "$(git diff --name-only design/preview-rates -- apps docs tools main |
grep -v '^docs/specs/preview-rates\|^apps/clock/editor/\(_selftest/headless-preview-rates.test.js\|clock-logic.js\)$')" &&
node apps/clock/editor/_selftest/headless-test.js preview-rates && node
apps/clock/editor/_selftest/headless-test.js && node tools/bake-parity.test.js && export
GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH PYTHON=python3 && make check-editor`

The suite passes with zero failures under `VERBOSE=1`, the full clock headless suite is green, the
bake parity bytes are unchanged, and `make check-editor` is the acceptance command.
