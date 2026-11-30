# Animated dial previews on the design cards (design, 2026-11-29)

Owner, 2026-11-29: "I want animated dial previews, if we can start working on that that would be
great." This is the design for review; nothing is built yet. It spans gorb-os (the editor records the
motion) and orb-os-net (the site keeps it and the cards play it).

## 1. What the user sees

- A design card shows its still picture, as today. When the card scrolls into view it plays the
  dial's motion **once**: a few seconds of the hands and gears moving **at the orb's own rates** (the
  same rates the editor's preview now uses, see `preview-rates-design.md` in gorb-os), then holds on
  the last frame. Hovering or focusing the card plays it again. Playing once and holding avoids the
  jump a looping clip would show when the seconds hand snaps back to where the clip began.
- The design page (`/t/<id>`) shows the same motion at its larger size, played once on load, with a
  small replay control.
- Anyone whose system asks for reduced motion sees the still picture only, with no autoplay. A card
  out of view never plays. Only a few cards play at once (the ones on screen).
- A design with no motion recorded yet shows its still picture, exactly as today.

## 2. Recording (gorb-os, the editor)

- The editor already bakes in the browser and the bake carries a preview plane, which the site turns
  into the card's still PNG (`themePreviewPng` in orb-os-net's `src/lib/library.ts`, BF9).
- At the same moment, the editor renders **a motion strip**: N frames of the dial at card size
  (240 x 240 px), from the pose time the still uses (10:09:36), stepping time by exactly
  `1 / hands fps` per frame (gears posed at their own rate between hand steps), for **4 seconds or
  48 frames, whichever is fewer**. Frames are drawn through the Panel path ("As the Orb shows it"),
  so the motion has the orb's colours and banding.
- The frames are laid out as one vertical strip image (240 px wide, N x 240 px tall), encoded as WebP
  (quality 0.82) where the browser can encode WebP, else PNG. One image, not a video: no encoder
  library is needed, any browser can play it, and it costs one request. Expected size: 150-500 KB.
- The strip travels **beside** the bake in the same upload, never inside the `.orbtheme`. The orb
  never downloads it, so it costs the orb nothing.
- The strip's metadata (`frames`, `fps` (the hands'), `ms` total) goes in the upload as small JSON.

## 3. Keeping it (orb-os-net, the site)

- `DesignVersion` gains `motionFile String?` (the stored file's hash, like `previewFile`) and
  `motionMeta Json?` (`{frames, fps, ms, w}`). One migration, nullable, no backfill needed.
- The bake/keep path that sets `previewFile` (library.ts around the `themePreviewPng` call; the O3
  upload door; the kept-bake path) also accepts the optional strip and its metadata.
- **The strip is untrusted input**, so it is validated before it is stored:
  - media type `image/webp` or `image/png`, decided by the bytes' signature (not the header);
  - at most 1.5 MB;
  - dimensions read from the image header: width exactly 240, height = frames x 240, 2 <= frames <= 48;
  - metadata numbers finite, in range, and agreeing with the dimensions;
  - anything else drops the strip (the save itself goes on, with only the still).
- Served by a door beside `studio-api/library/preview` (same caller rules: whoever may see the design
  may see its motion), cached by hash, `content-type` from the stored type, `nosniff`.
- `file-gc.ts`, the privacy export, purge and the design-gone paths learn the new column, exactly as
  they handle `previewFile`.

## 4. Playing it (orb-os-net, the cards)

- The card renders the still `<img>` as today plus, when `motionFile` exists, a `<div>` whose
  background is the strip, animated with CSS `steps(N)` over `ms`, `animation-iteration-count: 1`,
  `animation-fill-mode: forwards`, paused until an `IntersectionObserver` sees it (then it plays) and
  replayed on hover/focus.
- `@media (prefers-reduced-motion: reduce)`: the motion layer is not rendered at all.
- The strip is loaded lazily (only when the card nears the viewport), so a page of 24 cards does not
  fetch 24 strips up front.
- Works with JavaScript off as the still picture (the motion layer needs the observer).

## 5. Old designs

Designs saved before this ships have no strip. They get one the next time anything bakes them in a
browser: their owner's next save, or the existing rebake runs (`rebake_run`). No server-side
rendering: the site never runs the engine (ruling 27).

## 6. Steps (once approved)

1. gorb-os: the strip recorder in the editor's bake path, and the upload carrying it (kit + clock),
   with tests (frame count and spacing from the rates, the size cap, Panel colours, reduced to a still
   when the editor cannot encode).
2. orb-os-net: the migration, the validated intake on every bake/keep path, the serving door, gc,
   export and purge. This step guards untrusted input, so it is `hard`, with hostile acceptance items:
   a PNG claiming WebP, a 1.5 MB + 1 byte strip, height not a multiple of 240, 0 and 49 frames,
   `fps` NaN or 1e999, metadata disagreeing with the image, truncated images, a strip for a version
   the caller does not own.
3. orb-os-net: the card and design page playback, reduced motion, lazy loading, with server-rendered
   tests and screenshots.

## Owner rulings (2026-11-29, binding; they replace the picks below where they differ)

Owner: "it sounds good, rebake everything with the new clock app and make new animations. How does
the hover work with the loupe magnifier? Start the implementation."

- **R1. Play once on view, hold the last frame** (my pick 1 stands). No loop.
- **R2. 4 seconds / 48 frames max** (pick 2 stands).
- **R3. Two strips, not one 240 px strip.** The cards draw at 144 CSS px (`design-face.tsx` BOX
  `card`: `h-36 w-36`) and the design page at 240-288 CSS px, so a 240 px strip is soft on every
  2x screen. The recorder makes, from the same frames:
  - `card`: **288 x 288** per frame (the card at 2x), vertical strip, WebP q 0.80, cap **1.5 MB**;
  - `page`: **466 x 466** per frame (the orb's own pixels), vertical strip, WebP q 0.82, cap **4 MB**,
    fetched only by the design page and the large view, never by a list.
  Both are validated as §3 says, each with its own width (288 or 466) and cap.
- **R4. Every design gets its motion now, not as it is re-saved.** Once the recorder ships in a clock
  app release, that release's live rebake run (`scripts/rebake.ts`, docs/specs/rebake-design.md)
  records the strips for every design it bakes, own and credited, and keeps them beside the bake. No
  separate backfill path: the rebake runner IS the backfill. A design the runner cannot bake keeps its
  still and has no motion.
- **R5. Hover and the loupe (design-magnifier.tsx) do not fight:**
  - On a card, the motion plays once when the card scrolls into view, then holds on its last frame.
  - **Hover is the loupe's, unchanged.** While the lens is up, the motion layer fades back to the
    still picture (120 ms, none under reduced motion), so the lens magnifies exactly what is drawn
    and stays sharp (the lens reads the 466 px still, never a strip frame). Leaving the picture leaves
    the still showing; it does not replay.
  - **Replay is a small play button** in the picture's corner, beside the loupe's Enlarge button,
    same size and style, with its own accessible name ("Play the motion of "<name>"") from the word
    file. It works by click, Enter and Space, and on touch, where there is no lens.
  - **The large view** (the loupe's dialog) plays the `page` strip once when it opens, then holds, with
    the same play button; the lens inside it works on the still exactly as on the card.
  - The design page plays the `page` strip once on load, with the play button.
  - `prefers-reduced-motion: reduce`: no motion layer and no play button anywhere.
- **R6. Words.** Every user-facing word (the play button's names, any note) goes in a word file
  (`src/lib/*-words.ts`, the house rule), no em dash.
- **R7. The editor's Save As names its source.** Ride-along in the same editor release: the kit's
  `session.js` sends `&from=<opened id>` beside `&saveAs=1` when a design is open, so a Save As of a
  remix keeps "Remix of" (the site side shipped in 65e886b, `copiedFrom`).

## Owner questions (my picks marked)

1. **Play once on view, again on hover** (picked), or loop continuously? Looping shows the seconds
   hand jump back at each loop.
2. **4 seconds / 48 frames max** (picked), or longer? Longer costs bytes per card.
3. **Card size 240 px** (picked); the design page reuses the same strip scaled up, or records a second,
   larger strip (costs another upload)?
4. **Old designs fill in as they are re-saved or rebaked** (picked), or a one-off rebake of every public
   design to give the whole library motion at once?
