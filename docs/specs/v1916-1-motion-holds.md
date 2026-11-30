# The strip recorder takes per-frame holds

## Goal

Slice v1916-shelf, step 1 of 6. `docs/specs/motion-preview-design.md`, last section ("Every app
records its motion", owner 2026-11-30): the 48-frame cap stays, and a slide-show scene may hold
each frame for its own time. This step is the recorder half in gorb-os: `OrbTheme.stripRecorder`
accepts an optional per-frame `holds` list from an app's scene and puts it in the strip metadata
it hands back (session.js posts that metadata verbatim). A strip recorded without holds must come
out byte-identical to today's, metadata included, so the clock's pinned strips do not move.

## Read first

- `docs/specs/motion-preview-design.md` — the last section, "Every app records its motion".
- `tools/orb-manager/web/runtime/theme@1/motion.js` — the whole file (157 lines): the recorder.
- `apps/clock/editor/_selftest/headless-motion.test.js` lines 246-567 — the recorder's suite and
  its harness (stub canvas, `OrbTheme.panel`, `previewTime`, WebP probe). New cases go here.
- `tools/orb-manager/web/runtime/theme@1/session.js` lines 805-830 — how `meta` is posted (no
  change there; it posts the object as is).

## Files owned

- modify: `tools/orb-manager/web/runtime/theme@1/motion.js` — the holds mode and its header comment.
- modify: `apps/clock/editor/_selftest/headless-motion.test.js` — the new cases.
- modify: `docs/specs/motion-preview-design.md` — the bounds, written into the last section.

## Contract

`OrbTheme.stripRecorder(opts)` gains one optional field:

- `opts.holds` — an array of milliseconds, one per frame. When the key is absent (or
  `undefined`), the recorder runs exactly as today (the even-rate clock mode, `rates()` required).
  When it is present, the recorder runs in **holds mode**:
  - Valid holds: an Array; length 2..48 (`MAX_FRAMES`); every entry a finite whole number
    (`Number.isInteger`) with `40 <= h <= 5000`; their sum `<= 15000`. Anything else (not an
    array, too few or too many, a fraction, NaN, a string, a negative, a hold outside 40..5000, a
    total over 15000) resolves `null`, like every other recorder refusal (silent, no throw).
  - `frames = holds.length`; `ms = sum(holds)`; `fps = min(60, max(1, round(1000 * frames / ms)))`.
  - `rates` is NOT required in holds mode (a scene has no hand rate); if given it is ignored.
  - The frame times: frame k is drawn by `layersFor(new Date(pose + t_k), k)` where
    `t_0 = 0` and `t_k = holds[0] + ... + holds[k-1]` (the start of frame k), and the second
    argument is the frame index k (there are no gear steps in a scene). `pose` is
    `OrbTheme.previewTime('pose')` as today.
  - The even-rate `MS_MIN..MS_MAX` (500..4001) check does not apply in holds mode; the holds
    bounds above replace it.
  - Encoding, caps, the WebP 16383 px rule (page strip WebP only while `frames <= 35`), the PNG
    fallback and the drop-one-kind rule are unchanged.
  - The metadata, key order exactly: `{ frames, fps, ms, holds, card?, page? }` where `holds` is
    a fresh copy of the validated array (the recorder never hands back the caller's array).
  - `META_MAX` (512 bytes of JSON) still applies; 48 holds of 5000 fit (prove it in a test).
- Constants, named in motion.js beside the C-4 ones:
  `HOLD_MIN = 40, HOLD_MAX = 5000, HOLDS_TOTAL_MAX = 15000` with a comment naming them as the
  site validator's bounds (motion-preview-design.md).
- The header comment of motion.js gains a paragraph describing holds mode in the file's own
  voice (what it is, the bounds, that a strip without holds is unchanged).

`docs/specs/motion-preview-design.md`, in the last section's "Length" bullet, after the sentence
that introduces `holds`, add this paragraph verbatim (it is what the site validator slice
matches):

> **Bounds (gorb-os recorder, v1.9.16; the site validator holds the same):** `holds` is optional;
> when present it is a JSON array of whole numbers, one per frame (its length equals `frames`,
> 2..48), each from 40 to 5000 ms, their sum from 80 to 15000 ms and equal to `ms`; `fps` is
> `round(1000 * frames / ms)` clamped to 1..60 and is informational only. A strip without `holds`
> keeps C-4's even-rate bounds (`ms` 500..4001, `fps` 1..60).

## Behaviour and edge cases

- No `holds` key: identical output to today for the same inputs (the suite's existing cases must
  pass unchanged; add one case that records a clock strip twice, once with `holds` absent and
  once with `holds: undefined`, and compares bytes and `JSON.stringify(meta)` to each other).
- Holds mode with 3 frames `[1200, 800, 2000]`: `layersFor` is called 3 times with dates
  `pose+0`, `pose+1200`, `pose+2000` and indexes 0, 1, 2; `meta.frames === 3`, `meta.ms === 4000`,
  `meta.fps === 1`, `meta.holds` deep-equals the input and is not the same array object.
- Holds mode with 48 frames of 5000 would total 240000: refused (null). 48 frames of 300 (total
  14400): accepted, `meta.fps === 3`, meta JSON length <= 512.
- 36 frames in holds mode: the page strip is PNG (WebP ceiling), the card WebP, as for the clock.
- Each refusal listed in the contract has its own case resolving `null`, and `layersFor` is never
  called for a refused holds list (assert a call counter stays 0).
- Holds mode without `rates` works; holds mode where `layersFor` returns null resolves null.

## Acceptance criteria

1. `cd apps/clock/editor/_selftest && node headless-motion.test.js 2>&1 | tail -3` → ends with
   the suite's all-pass line and exits 0; the new cases are among the PASS lines.
2. `make check-editor-clock 2>&1 | tail -3` → passes (the clock's strips are unchanged).
3. `make check-editor-rest 2>&1 | tail -3` → passes.
4. `git diff --stat` touches only the three files above.

## Out of scope

- The per-app scenes (news, flights, radar...), any editor's use of holds, the site validator and
  the cards' player (other slices).
- session.js, migrate.js and the clock's `clock-host.js`: no change.

## Notes

- Keep the recorder's rule: any exception resolves null.
- Do not change C-4 constants or the even-rate path's arithmetic.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
