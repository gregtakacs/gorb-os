# motion-fw-2 — the motion strip suite and the session assertions (step, gorb-os)

Step 2 of 2 of the `motion-fw` chain. Repo: gorb-os, base `release/v1.9.13`. Step 1
(`motion-fw-1-strip-recorder.md`) landed the recorder, the keep post and the runner writes; this
step writes the tests that pin them and fixes what the tests expose. Slice design:
`docs/specs/motion-design.md` §4-§5; the C-labels below are its §5.

**Read first:** step 1's spec and diff; `apps/clock/editor/_selftest/headless-preview-rates.test.js`
(the house pattern for a no-browser, no-timers motion suite: fake `OrbTheme.ticker`, frozen
`Date.now`, exact counts); `apps/clock/editor/_selftest/headless-test.js` (suites are
auto-discovered, run file-per-process); `apps/clock/editor/_selftest/headless-stub.js` and
`runtime-paths.js`; `tools/orb-manager/web/runtime/_selftest/headless-session.test.js` and
`headless-bakepost.test.js` (the fake hub the session tests ride).

**Files this step may touch:** `apps/clock/editor/_selftest/headless-motion.test.js` (new),
`tools/orb-manager/web/runtime/_selftest/headless-session.test.js`,
`tools/orb-manager/web/runtime/_selftest/runner-check.js` (motion-path extension, run by
`make check-runner`, operator tier), and any step-1 file — `theme@1/motion.js`,
`theme@1/session.js`, `host@1/host.js`, `host@1/page.html`, `apps/clock/editor/clock-host.js`,
`apps/clock/editor/clock-logic.js`, `_runner/migrate.js` — but only where an assertion exposes a
defect; say which in the commit message. No new word keys.

## Contract (verbatim from the slice design §5, the lines this suite pins)

```
motion: async function () -> null | {
  card: Uint8Array | null,   // vertical strip, 288 px per frame
  page: Uint8Array | null,   // vertical strip, 466 px per frame
  meta: Meta
}
```

```
Meta = { frames: int 2..48, fps: int 1..60, ms: int 500..4001,
         card?: { w: 288, type: "webp" | "png" },
         page?: { w: 466, type: "webp" | "png" } }
```

```
POST /__runner/motion?i=<n>&k=meta    body: the Meta as JSON text
POST /__runner/motion?i=<n>&k=card    body: the card strip bytes
POST /__runner/motion?i=<n>&k=page    body: the page strip bytes
```

The runner writes, beside `<b>.orbtheme` in the `--bake` directory: `<b>.motion.json` (the Meta,
byte-for-byte), `<b>.card.<ext>` and `<b>.page.<ext>` (`ext = webp | png`, from the meta). A row's
`motion` field joins its `bake` field in shape: bytes recorded, or a sentence.

## The suite must pin (numbers, not vibes)

1. **Frame count and spacing from `_ratePair`.** Stub the controller so `rates()` answers each of:
   `{hands: 1, gears: 1}` → 4 frames; `{hands: 3, gears: 3}` → 12; `{hands: 11, gears: 4}` → 44
   frames (4 s lands first) at hands spacing exactly 1000/11 ms, the gear channel advancing on the
   Bresenham schedule `startTimer` uses (assert the emitted gear-frame sequence, beat-merged
   sampled at hand beats, against a table computed in the test with the same accumulator
   arithmetic); `{hands: 15, gears: 15}` → 48 frames, `ms = 3200`; `{hands: 30}` → 48 frames,
   `ms = 1600`. `ms = Math.round(1000·frames/hands)` for every case. Frame dates start at the
   pose time (10:09:36) and differ by exactly `1000/hands` between successive frames.
2. **Both sizes from one draw.** The layer source canvas is 466×466 per frame; the card canvas
   288×288 per frame, 288·frames tall; assert the canvas sizes the recorder asked for and that
   every 466 frame was `drawImage`-scaled into its 288 cell (spy the calls; coordinates
   `(0, k·288, 288, 288)` from source `(0, k·466, 466, 466)`).
3. **Caps.** A fake encode that answers over cap (card 1 572 865 B; page 4 194 305 B) drops that
   kind and keeps the other; meta names only surviving kinds. WebP q values asked for are 0.80
   (card) and 0.82 (page) — assert the toBlob calls.
4. **WebP unsupported falls back to PNG.** A fake canvas whose 1×1 probe comes back PNG: both
   strips encode PNG, meta says `png`, sizes still checked.
5. **Encode total failure: no strip, the bake goes on.** `toBlob` throwing (both rounds):
   `motion()` resolves `null`; at the session level, `postBake` still posted the bake and the
   save's own status line is unchanged.
6. **Session, C-2.** With a fake hub fetch recorder: a kept `own` bake is followed by one
   `POST /studio-api/theme/motion?app=…&design=…&version=…` with parts meta/card/page in the
   documented shape; a credited design gets the second credited post after the credited bake; a
   motion POST answering 403/409/500 changes nothing observable (no status line, save stands); an
   absent `host.motion` posts nothing.
7. **Session, R7.** `saveDraft` as a Save As with `api.opened = {id}` posts a URL containing
   `&saveAs=1&from=<id>`; with nothing opened, the URL is the old one, exactly.
8. **Runner, C-3, without Chromium.** Drive `migrate.js`'s Node half directly (it exports its
   server-side handlers or can be launched against a stub page): meta posted first lands files
   named `<i>.motion.json` / `<i>.card.webp` / `<i>.page.png` for a `{card webp, page png}` meta;
   an over-cap or meta-less strip records a sentence in `motion` and writes no file; with no
   `--bake`, nothing motion-shaped exists after a run. If the file cannot be driven Node-only
   without a redesign, move these assertions to `runner-check.js` (operator tier) and say so
   under DEVIATIONS in the commit — do not restructure migrate.js for testability alone.

## Acceptance / verify

- The new suite is auto-discovered and green inside `make check-editor`; every older suite still
  green, bake parity unmoved.
- Scope guard + gate (this exact tail):
  `set -o pipefail; test -z "$(git diff --name-only release/v1.9.13 -- apps tools main | grep -vE '^(apps/clock/editor/(clock-logic\.js|clock-host\.js|editor\.json|_selftest/headless-motion\.test\.js)|tools/orb-manager/(runtime\.go|web/runtime/theme@1/(motion|session)\.js|web/runtime/host@1/(host\.js|page\.html)|web/runtime/_runner/migrate\.js|web/runtime/_selftest/(headless-session\.test\.js|runner-check\.js))$')" && export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH PYTHON=python3; make check-editor`

If you need a tool or library the image lacks, stop and ask under QUESTIONS rather than
installing or working around it.
