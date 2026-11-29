# Preview rates — the editor's motion at the orb's rates (design)

Task: `gorb-os-preview-rates-design`. Branch: `design/preview-rates`. Design-only: this doc names the
seams and the contract; the two step specs (`preview-rates-1-two-clock-timer.md`,
`preview-rates-2-rate-preview-tests.md`) carry the implementation. Nothing here changes the bake, the
estimate, or what the device runs — the preview is display.

## 1. The disagreement, stated exactly

The Timing pane quotes two tempos for one watch. `renderVals0()` (`clock-logic.js:5008`) builds
`rateTxt` from `HB.dev.pace` and, for a planned split, `clock.dev-fps-gears-gears` —
"Preview 11 fps, gears 4". The bake honors both: `GorbBake.pickPlan4` re-times the seconds hand to
its rate and the train to the plan's, and `splitPolicy3` prices the pair honestly (gears may not run
at the sweep's cost).

The preview honors neither rate honestly, because it has one clock. `startTimer()`
(`clock-logic.js:1762`) asks `OrbTheme.ticker` for `devFps()` ticks a second (`clock-logic.js:175`:
`min(b.fps, b.dev.model != null ? b.dev.model : b.dev.pace)`) and every tick does the same thing:
advance the gear-train bank frame when playing, else recomposite at `stageNow()`. So:

- a sweep the readout prices at 11 fps floats over the dial at whatever `devFps()` says — the
  hands' rate applied to everything, smoothly, at millisecond resolution;
- a split plan ("gears 4") advances the gearbank one frame **per hands tick**: on a 30-frame bank
  the train turns at 11 frames/s while the readout, the plan and the bake all say 4;
- a ticking hand happens to land right only because `WatchEngine.tickTurn(date)` floors the pose
  time itself (`watch-engine.js` handAngle) — the quantization is an accident of the engine, not a
  property of the preview.

Owner ruling (2026-11-28, binding): the preview moves exactly as the readout states — hands at the
hands' rate, gears at the gears' rate, the same numbers `devFps()` and the plan's split term produce;
N fps means N discrete steps, not an interpolated glide to them; a ticked hand ticks on its beat;
motion follows a re-price at once; all three views share the contract; slow stays a fixed fraction;
a still pose stays still; bake, estimate and editor writes are untouched.

## 2. The one rate function

Everything — ticker, restart check, every label — reads one function of the budget:

```
_ratePair() -> { hands, gears }        // clock-logic.js, next to devFps()
  b = this.budget(); d = b.dev
  hands = Math.min(b.fps, d.model != null ? d.model : d.pace)      // exactly today's devFps()
  gears = (d.gears != null) ? Math.min(b.fps, Math.round(d.gears)) : hands
  clamp each to integers in [1, b.fps]; a non-finite value falls back to b.fps
```

`devFps()` becomes `_ratePair().hands` (same number, one source — the readout at `clock-logic.js:5016`
already quotes `b.dev.pace`, which `_devPace`'s plan tail sets to the same clamped rounding; the
tests pin the equality). `b.dev.gears` exists only when a plan-4 split landed and differs from the
hands rate (`_budget`'s tail, `clock-logic.js:~435`), so the common case is `gears === hands` and the
one-clock behavior is bit-for-bit today's. Hostile inputs are in scope: `d.gears` of 0, NaN, a huge
float, or a budget that was never measured (`d.pace = b.fps`) — the clamp table in §7.

## 3. Two clocks, one canvas, no tearing

**Scheduling.** `OrbTheme.ticker` (`tools/orb-manager/web/runtime/theme@1/preview.js`) stays a
one-rate `setInterval` factory — the runtime kit is another team's file and one ticker per canvas is
its contract. So the second clock lives in the editor: `startTimer()` keeps **one** ticker at
`master = max(hands, gears)` and each beat decides, from integer beat accumulators, which poses
changed — Bresenham over clock ticks:

```
on master beat:
  hAcc += hands; if (hAcc >= master) { hAcc -= master; pose advanced one hand step }
  gAcc += gears; if (gAcc >= master) { gAcc -= master; gearbank frame advances (playing only) }
  if (either advanced) redraw once
```

Integer accumulators make the long-run counts exact: over `T` master ticks the hands step
`round-ish(T·hands/master)` times with ≤1 beat of phase error, never drift. `gears === hands`
reduces to one condition firing every tick — today's loop. (Two tickers at `hands` and `gears` was
the alternative; rejected: two intervals can interleave two draws per frame boundary and can't
guarantee the once-a-beat redraw that keeps tearing out of the design.)

**Quantized hand pose.** `stageNow()` returns wall-clock milliseconds, which is the glide itself.
The preview keeps `this._poseMs` — a stepped time, updated **only on hand beats** to
`floor(now·hands)/hands` (live: from `Date.now()`; cycle: walking by the existing `s.timeSec` step;
pose: frozen at `Epose()`). `drawMain()`/`drawPanel()` pose their hands from
`new Date(this._poseMs)` instead of calling `stageNow()`; the sweep reads that stepped time through
`turn()`, so at 11 fps the dial shows 11 discrete positions a second, and the ticked hand's engine
floor (`tickTurn`) still lands each tick on its 1/n-second beat — now also at the beat's rate.
`timeMode()`'s live/pose/cycle semantics are unchanged, and the bake/export paths keep passing their
own explicit date arguments into the same compose seam — `_poseMs` is a preview-only field, and
`clock_host_test`/`bake_parity` prove the shipped artifact never sees it.

**Gear frames.** The gt bank already moves frame-by-frame; the split design changes only *how often*
one frame is added: on gear beats, not master beats. `drawMain` composites the bank at
`state.frame` and the hands at `_poseMs` in the same synchronous call, so every picture on the
canvas is a legal (time, frame) pair — that is the whole no-tearing argument: one draw function,
both inputs read at draw time, both updated before the draw, never after.

**Views.** Panel, Design and Split all paint through the same `Stage`/`drawMain` seam
(`clock-host.js:328`; Split is two `Stage`s fed by the same state). One contract holds everywhere
with no per-view code.

## 4. Re-prices, restarts, slow, hidden

**Re-price / re-plan.** `componentDidUpdate` restarts the timer when `_ratePair()` changes either
number (`_lastF` becomes the pair). A restart keeps `_poseMs` and `state.frame` as they were and
zeroes only the accumulators, so motion follows the new plan on the next beat with no jump and no
restart flash — the storm case (§7's row for a balance-slider drag) is 50 restarts, 1 live interval
(`startTimer` stops its predecessor first, `clock-logic.js:1763`), monotone pose.

**slow.** The ticker's own `slow` flag divides by 5 (floor 1); with the pair, both rates take the
same fifth through the same flag — slow stays one fixed fraction of normal for hands and gears
alike. The slow chip reuses `clock.dev-fps-gears-gears` with the fifthed numbers: no new word keys,
snapshot check passes.

**Stillness.** Paused + `pose` mode: neither accumulator moves a value (`frame` advances are
playing-gated as today; `_poseMs` is frozen), and the beat skips the redraw when nothing changed —
a still picture is not just unmoving, it stops repainting. Live mode paused keeps re-posing at the
hands rate (the date is still moving; today's behavior, quantized).

**Hidden tab.** Browsers throttle intervals, not state: the accumulators are tick-based, so a
throttled tab simply beats slowly and does **not** burst-catch-up on return (wall-time accounting
would). `_vis` already pauses `playing` when hidden; on return, live/cycle re-pose from the wall
within one hand beat, and the train resumes from where it was left — the orb's own clock never
stopped, and the preview's lag is visible as a preview should be. Today's `_vis` handler is kept.

## 5. Per-frame cost

The preview draws one canvas composite per beat — exactly today's `drawMain()`, unchanged cost per
draw. The beats per second are `max(hands, gears) ≤ b.fps`, the same ceiling `devFps()` already
presents today, and slow divides it. A split plan therefore *reduces* work versus a naive
implementation that drew on both clocks separately: the gearbank re-blit rides the master draw, it
never doubles it. No new canvases, no new banks, no memory. The bake's row model (`rowPrice`, the
delta bank) is untouched — the preview consumes the existing bank at a slower frame index.

## 6. Fake-timer test seams

Every timing decision is observable without real time:

- `OrbTheme.ticker(fps, slow, onTick)` takes its rate explicitly and returns a `stop()` handle — the
  tests inject a fake `window.OrbTheme` whose ticker records every `(fps, slow, cb)` and returns a
  manual pump. `headless-test.js:456` already stubs this shape; `headless-preview.test.js` pins the
  kit's own interval math.
- `_ratePair()` is a pure function of an injected `it.budget` (the `headless-pace-choice.test.js`
  mount pattern: `global.ClockLogic(Logic)`, stub `setState`, stub `budget` with a realistic
  `dev:{pace, model, gears, plan, steps}`) — no timers needed for the contract of §2.
- The beat machine is tested by pumping the recorded `onTick` N times and asserting exact counts:
  hands-pose changes, gear-frame advances, and `drawMain` calls, for pairs like (11, 4) and
  (15, 15) — §2's integer accumulators make these counts deterministic, so the tests assert numbers,
  not tolerances.
- `_poseMs` quantization: freeze `Date.now`, pump beats, assert the posed time hits exactly the
  floor-to-`1/hands` grid (a sweep at 11 fps shows 11 distinct dates, no intermediate ms).
- New suite `apps/clock/editor/_selftest/headless-preview-rates.test.js`, in the runner's
  one-process-per-file convention, with a sibling `headless-preview-rates.html` browser page.

## 7. Failure modes (hostile, and what the design does)

| case | behavior |
| --- | --- |
| `d.gears` 0 / NaN / ±Infinity / 4.7 | gears = clamp(round(v) ‖ fallback hands) into [1, b.fps]; NaN falls back to hands; one clock when they end equal |
| budget never measured (`dev.pace = b.fps`, no model/gears) | pair = (b.fps, b.fps) — tier, one clock, today |
| `b.fps` itself hostile (0/NaN) | `budget()`'s existing clamp (`b.fps ≥ 1`) holds; pair clamps after it too |
| re-price storm (drag balance; plan flips 11↔15↔4 s/frame) | restart on pair change, accumulators zeroed, pose kept; `startTimer` stops the old interval first — one live timer at all times, no jump |
| split with gears > hands (cheap train, heavy sweep) | symmetric — master = gears; the readout quotes both numbers already |
| design with no train (`gt.length !== B`, photo dial) | bank-gate in the tick path already skips frame advance; pair collapses to hands |
| tab hidden through a throttle, then shown | no catch-up burst (tick-based beats); hands resync within one beat in live |
| paused still pose | no pose change → no redraw at all (stronger than today) |
| slow + split | both rates take the same fifth via the ticker's flag; chip shows both fifthed |

## 8. Out of scope

The estimate machinery (`estimate4`, `pickPlan4`, `splitPolicy3`, `liveSoon`), the bake, `tick_rate`
scalars, what the device runs, `OrbTheme.ticker`'s one-rate signature, the bank sampler's tier rate,
and every non-preview label: the pane keeps quoting what it quotes — the preview is what starts
agreeing with it.

## Orchestrator review (binding, 2026-11-29)

The owner's goal is that the preview looks exactly as the dial will. So:
1. **Q1:** while paused, the gears keep stepping at the gears' rate, as on the orb. Not "train frozen".
2. **Q2:** the preview steps the bank at the plan's own stride (skip frames as the device's re-timed
   plan does), not every frame of the tier's bank at the plan's cadence.
3. **Q3:** when the plan is split, the chip shows both rates (reuse the existing key).
4. Verify commands fixed: `tools/bake-parity.test.js` does not exist (the bake parity runs inside
   `make check-editor`, from `apps/clock/editor/_selftest/bake-parity.js`); each verify ends with the
   gate exactly as written; step 2 may register its suite in `_selftest/headless-test.js`.

## Owner questions

1. **Split preview and a paused live watch.** When paused (not playing) on a split plan, the gears
   freeze (the bank gate, as today) while the hands keep stepping at their rate. Is the intended
   paused-preview story "hands tick, train frozen" (this design), or should the train also step
   while paused, at its rate?
2. **A split plan's bank depth vs the gear rate.** The bank is baked at tier `B` frames; previewing
   it at 4 fps plays every fourth frame of a 30-frame bank rather than a 4-frame bank. Equivalent
   for flat banks (the bake re-times by the same mapping), but a balance-banked dial's train will
   alias differently at 4 than the device's re-timed plan. Accept the preview as "the plan's cadence
   over the tier's bank", or should the preview skip frames to the plan's own stride?
3. **A chip for the pair.** The readout already prints "Preview 11 fps, gears 4"; the transport's
   `slowLabel` shows only the hands' fifth today. Show both when split (reusing the existing key),
   or keep the chip minimal?

## Files this touches

`apps/clock/editor/clock-logic.js` (rate pair, two-clock `startTimer`, `_poseMs` seam, restart key,
slow chip numbers), `apps/clock/editor/_selftest/headless-preview-rates.{test.js,html}` (new suite),
`apps/clock/editor/_selftest/headless-test.js` / `headless-runner.js` (registration). No kit files,
no words keys, no engine changes.
