# motion-fw-1 — the strip recorder, the keep post, the runner writes (step, gorb-os)

Step 1 of 2 of the `motion-fw` chain. Repo: gorb-os (`/home/greg/docker/Projects/gorb-os`),
base branch `release/v1.9.13`. Slice design: `docs/specs/motion-design.md` (the site repo's
`docs/specs/` — the orchestrator copies it in beside this file); the owner rulings it implements
are R2, R3, R7 of `docs/specs/motion-preview-design.md` (also copied in).

**Read first:** `docs/specs/motion-design.md` §4 and §5; `apps/clock/editor/clock-logic.js`
`_ratePair()` (179), `quantize`/`poseNow` (551-552), `startTimer()` (1782-1808, the beat machine
to copy), `drawPanel` (2151); `tools/orb-manager/web/runtime/theme@1/preview.js` (`OrbTheme.panel`,
fixed `W = 466`); `tools/orb-manager/web/runtime/theme@1/session.js` `saveDraft` (457-485, the
`&saveAs=1` line is 467) and `api.postBake` (801-844); `apps/clock/editor/clock-host.js` (the
`bake:` hook, 631-676); `tools/orb-manager/web/runtime/_runner/migrate.js` (`one()` 216-240, the
`/__runner/bake` handler ~320-330, `bakeNameOf` 307); `tools/orb-manager/web/runtime/host@1/page.html`
(theme@1 script tags, 33-36); `apps/clock/editor/_selftest/bake-parity.page.js` (a page that drives
compose outside the stage loop). `apps/clock/AGENTS.md` does not exist; do not go looking for it.

**Files this step may touch:** `tools/orb-manager/web/runtime/theme@1/motion.js` (new),
`tools/orb-manager/web/runtime/host@1/page.html`, `tools/orb-manager/runtime.go` (the one comment
line naming the new file if that list is exhaustive),
`tools/orb-manager/web/runtime/theme@1/session.js`, `apps/clock/editor/clock-host.js`,
`apps/clock/editor/editor.json` (only if the module list needs it),
`tools/orb-manager/web/runtime/host@1/host.js` (only if the hook relay is not already generic),
`tools/orb-manager/web/runtime/_runner/migrate.js`, `apps/clock/editor/clock-logic.js` (only if a
seam is genuinely missing — and no existing preview behavior may move; bake parity pins the bake).
No new word keys: the recorder is silent (§3).

## Contract (verbatim from the slice design §5; C-numbers are its labels)

**C-1 The recorder seam (gorb-os).** `apps/clock/editor/clock-host.js` exposes, beside its existing
`bake:` hook, a hook

```
motion: async function () -> null | {
  card: Uint8Array | null,   // vertical strip, 288 px per frame
  page: Uint8Array | null,   // vertical strip, 466 px per frame
  meta: Meta
}
```

It never throws and never rejects; `null` means nothing was recorded and is the answer an editor
without a recorder always gives. `Meta` is C-4's meta. The two images and the meta must agree
exactly as C-4 says, because the site trusts none of it.

**C-4 (meta; the SITE enforces the whole rule, the recorder must only ever produce what passes)**

```
Meta = { frames: int 2..48, fps: int 1..60, ms: int 500..4001,
         card?: { w: 288, type: "webp" | "png" },
         page?: { w: 466, type: "webp" | "png" } }
```

Caps the recorder enforces before it offers a strip: `card` ≤ 1 572 864 B, `page` ≤ 4 194 304 B.

**C-2 The browser keep path (kit session to site door).** When `api.postBake` (theme@1/session.js,
the BF9 bake post) has kept a kind's bake, and the host has a `motion` function, the kit calls
`host.motion()` once per kept kind and posts the result, if any, to the new door

```
POST /studio-api/theme/motion?app=<slug>&design=<id>&version=<id>[&kind=credited]
Content-Type: multipart/form-data   (browser sets the boundary)
parts:  meta   (application/json, the Meta, <= 512 B)
        card   (image/webp or image/png, the card strip)      [absent when null]
        page   (image/webp or image/png, the page strip)      [absent when null]
```

The caller rule is *whoever may keep this design's bake*, answered by the same session, and the
bake of that design, version and kind must already stand kept. A motion POST that fails, is
refused, or drops its strips costs the user nothing they see: the save and the kept bake stand,
the design simply has no motion until the next bake. The kit does not retry it, and the credited
post repeats the same strips after the credited bake. An editor release without C-1 never posts.

**C-3 The runner path (the rebake backfill, R4).** `tools/orb-manager/web/runtime/_runner/migrate.js`
under `--bake`, after the bake POST for design row `i` succeeded and `pair.host.motion` is a
function, calls it once and posts the result as three octet-stream POSTs mirroring `/__runner/bake`:

```
POST /__runner/motion?i=<n>&k=meta    body: the Meta as JSON text
POST /__runner/motion?i=<n>&k=card    body: the card strip bytes
POST /__runner/motion?i=<n>&k=page    body: the page strip bytes
```

The runner writes, beside `<b>.orbtheme` in the `--bake` directory:

```
<b>.motion.json          the Meta, byte-for-byte what the page posted
<b>.card.<ext>           ext = webp | png, from the meta's card type
<b>.page.<ext>           ext = webp | png, from the meta's page type
```

(`<b>` is `bakeNameOf`'s base, `<i>` under the site's runner.) A row's `motion` field joins its
`bake` field in shape: the recorded byte count when anything landed, otherwise a sentence (a
three-line motion: `true`, `false`, `null` would lose *why*). Missing files mean no motion; the
site never guesses an extension, it reads `<b>.motion.json` first. An older runtime page with no
`motion` hook records nothing and changes nothing on disk.

## Changes

### 1. `theme@1/motion.js` (new kit runtime file)

`OrbTheme.stripRecorder(opts)`, where `opts` supplies what only the app knows:
`layersFor(date, gearFrame)` returning the `{ under, live, top, keep }` layer set as `drawPanel`
builds it (forced `{ mode: 'panel' }`, nothing hidden), and `rates()` returning `_ratePair()`.
Behavior, exactly the slice design §4 policy: frames posed at `previewTime('pose')` plus
`k·1000/hands` ms; `frames = min(48, 4·hands)`; gears advance through the same integer Bresenham
accumulators `startTimer` runs, iterated beat by beat at `master = max(hands, gears)`, a frame
emitted on each hand beat carrying every gear step up to and including that beat, so the strip
equals the preview frame for frame; `ms = Math.round(1000 · frames / hands)`. Each 466 frame is
drawn once and copied to the card strip with `drawImage` downscaled to its 288 cell (browser
smoothing, default). Encode with `canvas.toBlob`: WebP q 0.80 card / 0.82 page, support probed
once by encoding a 1×1 and checking the type back; unsupported or over-cap WebP re-encodes that
strip as PNG, an over-cap or failed PNG drops that kind alone; a `page` WebP is attempted only
when `frames ≤ 35` (16383 px is WebP's ceiling and 36·466 passes it — PNG or nothing above).
The meta names exactly the kinds that survived. Any exception anywhere: resolve `null`.

### 2. Load order and host wiring

Add `<script src="/runtime/theme@1/motion.js"></script>` to `host@1/page.html` with the other
theme@1 tags (after `preview.js`; it calls `OrbTheme.panel`). In `clock-host.js`, add the `motion:`
hook next to `bake:`: settle the component with the `bake` hook's own settle pump, then run
`OrbTheme.stripRecorder` against the live controller. If `host@1/host.js` does not relay adapter
hooks generically (it exposes `bakeOf`/`bakeNow` around 814-845), add the one relay line.

### 3. `session.js` — the keep post (C-2) and R7

In `api.postBake`, after the bake POST for a kind resolves ok (the loop at ~817): if
`typeof host.motion === 'function'`, await it once; for a non-null payload build a `FormData` —
`meta` first, a Blob typed `application/json`, then each present strip as a Blob typed
`image/webp` or `image/png` — and `fetch` it to `OrbTheme.hostUrl('/theme/motion') + app() +
'&design=' + … + '&version=' + n` (+ `&kind=credited` for that round), no explicit
`Content-Type` header. Record no status line for any outcome (DECISION, name it in the commit
message): the save already spoke, and motion is invisible. Reuse the same recorded payload for
the credited round, posted after the credited bake. R7: line 467's saveAs branch becomes
`'&saveAs=1'` joined with `(api.opened && api.opened.id ? '&from=' + encodeURIComponent(api.opened.id) : '')`,
so a Save As of an opened design names its source and the site's `from` read (site repo 65e886b)
keeps "Remix of"; with no design opened the URL is byte-for-byte today's.

### 4. `migrate.js` — the runner writes (C-3)

Page side, in `one()`'s bake chain after the `/__runner/bake` POST resolves and only under
`__BAKE__`: feature-detect `host.motion`, call it, post `k=meta` then `k=card` then `k=page`
(absent parts are not posted), and set `out.motion` to the summed recorded bytes or a sentence;
a motion failure never sets `out.ok` false, never rejects, never touches `out.bake`. Node side: a
`POST /__runner/motion` handler beside `/__runner/bake`'s — parse `i` and `k`; `meta` buffered
with a 512 B cap (invalid JSON, or a strip arriving before its meta, drops that row's motion with
the sentence recorded); `card`/`page` capped at their C-4 numbers; files written when the row's
result arrives, named per C-3 off `bakeNameOf`, bytes verbatim. `--save-current` mode records no
motion: no bake, no strips.

## Acceptance / verify

- The full gate green with nothing skipped: `make check-editor` — every clock and runtime suite,
  data-lint, words-literals (no new user-facing literals: the recorder is silent), text snapshots,
  and `bake-parity.js --scramble` byte-identical (the recorder is not in the bake path; parity
  must not move).
- Read-through facts to state in your report: `out.bake` semantics unchanged when the host has no
  `motion` hook; `saveDraft` with nothing opened posts plain `&saveAs=1`; a runtime page without
  `motion.js` loaded (older release served against a new runner) is handled by the same feature
  detect on both sides.
- The recorder's behavior is pinned by step 2's suite; this step is done when the seams above
  exist exactly as quoted and the gate passes. The runner's live motion path is additionally
  covered by `make check-runner` (needs Chromium; the operator's tier, not this gate).
- Scope guard + gate (this exact tail):
  `set -o pipefail; test -z "$(git diff --name-only release/v1.9.13 -- apps tools main | grep -vE '^(apps/clock/editor/(clock-logic\.js|clock-host\.js|editor\.json)|tools/orb-manager/(runtime\.go|web/runtime/theme@1/(motion|session)\.js|web/runtime/host@1/(host\.js|page\.html))|tools/orb-manager/web/runtime/_runner/migrate\.js)$')" && export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH PYTHON=python3; make check-editor`

If you need a tool or library the image lacks, stop and ask under QUESTIONS rather than
installing or working around it.
