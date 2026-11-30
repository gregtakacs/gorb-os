# Motion preview: slice design (2026-11-29)

Source design: `docs/specs/motion-preview-design.md` (owner, 2026-11-29, rulings R1–R7 binding).
This is the planning slice: what gets built, the one cross-repo contract both sides quote, and the
two `delegate chain` plans that build it — `motion-fw-chain.json` (gorb-os, the editor records and
hands the strips) and `motion-site-chain.json` (orb-os-net, the site keeps, serves and plays them).
Nothing here is product code; each step spec carries its own copy of the contract lines it owes.

## 1. Shape of the change

- gorb-os (clock app + theme kit, release `v1.9.13` line): a **strip recorder** in the editor's
  bake seam draws the dial through the Panel path at the design's own rates, encodes two vertical
  frame strips (`card` 288 px/frame, `page` 466 px/frame), and the kit posts them beside the bake
  on the keep path. The migration runner records the same strips for the rebake runner. One
  ride-along: `session.js` sends `&from=<opened id>` beside `&saveAs=1` (R7).
- orb-os-net (the site): three nullable columns on the version rows, one validated intake used by
  both the browser door and the rebake path, one serving door beside `/t/<id>/preview`, lifecycle
  (GC, purge, export, delete) that treats a strip exactly like a picture, and card/large-view
  playback per R5 with words in a words file (R6).
- The `.orbtheme` container does not change. A strip can never ride the class-9 preview plane:
  the baker's `preview()` (`orbtheme-baker.js:4234`) and the site's reader (`orbtheme-preview.ts`,
  square-only, `MAX_PREVIEW_SIDE = 1024`) both refuse a non-square plane, and a 466 × 48·466 strip
  is outside both. Beside-the-bake (R3) is also what keeps the orb paying nothing.

## 2. Where each ruling lands

| Ruling | Lands in | Step |
| --- | --- | --- |
| R1 play once on view, hold last frame, no loop | site playback | `motion-site-4` |
| R2 4 s / 48 frames max: `frames = min(48, 4·hands)`, `ms = round(1000·frames/hands)` | fw recorder (C-4 validator enforces the ranges) | `motion-fw-1` |
| R3 two strips: `card` 288/frame WebP q 0.80 cap 1.5 MiB; `page` 466/frame WebP q 0.82 cap 4 MiB, fetched only by the design page and the large view | fw recorder; site validator caps; site lists build `card` facts only | `motion-fw-1`, `motion-site-1`, `motion-site-2` |
| R4 the live rebake run IS the backfill: no separate path | site rebake wiring (the run already keeps every live-run bake; the strips ride it) | `motion-site-3` |
| R5 hover stays the loupe's; motion fades to the still under the lens (120 ms); play button beside Enlarge replays; large view and design page play `page`; reduced motion removes the layer and the button; strips load lazily; lists never fetch `page` | site playback | `motion-site-4` |
| R6 every user-facing word in a `src/lib/*-words.ts` file, no em dash | `magnifier-words.ts` gains the play name | `motion-site-4` |
| R7 `&from=<opened id>` beside `&saveAs=1` in `session.js` (the site already reads `from`, shipped in 65e886b: `design/save/route.ts:56-60`) | kit session | `motion-fw-1` (test in `motion-fw-2`) |

## 3. Data model

One migration, `20261231190000_motion_strips`, all columns nullable, nothing to backfill (R4 fills
by rebaking, not by migrating). `motionFile` and `motionPageFile` are stored-file hashes exactly
like `previewFile`; `motionMeta` is the small validated JSON the player needs.

`DesignVersion` (mirror the existing `previewFile`/`previewRef` pair at `prisma/schema.prisma:604`;
that model's columns are camelCase, no `@@map` fields):

```prisma
motionFile     String?
motionRef      StoredFile? @relation("DesignVersionMotionFile", fields: [motionFile], references: [hash], onDelete: Restrict)
motionPageFile String?
motionPageRef  StoredFile? @relation("DesignVersionMotionPageFile", fields: [motionPageFile], references: [hash], onDelete: Restrict)
motionMeta     Json?
```

`DesignRebake` gains the same three columns with snake_case field maps matching its neighbors
(`@map("motion_file")`, `@map("motion_page_file")`, `@map("motion_meta")`) and two relations
(`DesignRebakeMotionFile`, `DesignRebakeMotionPageFile`) — the staged row is keyed
`(versionId, kind, recipe)` and read back when it exists, so a run that bakes but cannot keep yet
must still hold the strips for the keep. `StoredFile` gains the four back-relations, next to
`previews` and `rebakePreviews`.

The meta shape both paths store, and the only shape the validator accepts, is C-4's `Meta` below.

## 4. Recording policy (the editor)

- Rates come from the design, never a constant: `p = it._ratePair()` (`clock-logic.js:179`). The
  strip steps hands at exactly `1/p.hands` s and gears at `p.gears` through the same integer
  Bresenham accumulators `startTimer()` uses (`clock-logic.js:1782-1808`), so the strip is the
  preview the owner was shown, frame for frame. `frames = min(48, 4·p.hands)`; frame k is posed at
  `previewTime('pose')` (10:09:36) `+ k·1000/p.hands` ms — the same pose time the still picture uses.
- Every frame is drawn through the Panel path: `WatchEngine.composeLayers` then `OrbTheme.panel`
  exactly as `drawPanel` (`clock-logic.js:2151`) drives them, forced to `{ mode: 'panel' }` and
  nothing hidden. `OrbTheme.panel` is fixed at 466 (`preview.js:22`), so the page strip is native
  and the recorder downscales each 466 frame to 288 (browser image smoothing) for the card strip.
- Encode: WebP q 0.80 (card) / 0.82 (page) via `canvas.toBlob`; support is probed once by
  encoding a 1×1 and checking the type back. A strip that lands over its cap falls back to PNG
  once; a PNG still over cap drops that strip alone. A WebP page strip encodes only at
  `frames ≤ 35`: WebP dimensions top out at 16383 px and 36·466 already passes it, so taller
  page strips are PNG (and null over 4 MiB). The card strip at the worst case is 48·288 = 13824
  and always fits. Encoding total failure, `toBlob` throwing, a design too heavy to compose, any
  exception: `motion()` resolves `null` and the bake goes on exactly as today.
- The whole recording costs seconds of the editor's own draw path and zero bytes on the orb.

## 5. The cross-repo contract (verbatim)

This section is the contract, written once. The step specs that name a side quote the lines for
that side **verbatim** — same identifiers, same caps, same sentences. `C-n` labels are how the
specs point at lines.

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

**C-4 The site validator (one function, both paths).** `src/lib/design-motion.ts` owns it. Meta:

```
Meta = { frames: int 2..48, fps: int 1..60, ms: int 500..4001,
         card?: { w: 288, type: "webp" | "png" },
         page?: { w: 466, type: "webp" | "png" } }
```

- Only those keys; `|ms − 1000·frames/fps| ≤ 1` (`Number.isInteger` everywhere, no `NaN`, no
  infinities, no `1e999`).
- A `card`/`page` member is present exactly when its part is present, both directions.
- Part bytes: `12 ≤ length ≤` the kind's cap — `MOTION_MAX = { card: 1_572_864, page: 4_194_304 }`
  (1.5 MiB and 4 MiB). One byte over is a drop.
- Type and size come from the bytes: `readImageHeader` (src/lib/image-header.ts) must answer the
  meta's type, `width == w`, `height == frames × w`. A PNG claiming WebP is a png by the signature;
  it matches only a meta that says png.
- Completeness, no pixel decode: a PNG's last chunk is `IEND`; a WebP's RIFF size field equals
  `length − 8`; a WebP carries no `ANMF` chunk and its `VP8X` animation flag is clear (an animated
  WebP is refused — the player drives the steps, not the container).
- Outcome is per kind: a bad page never drops a good card. A bad meta drops everything. A drop is
  never an error response on the keep paths: the bake, the picture and the save all go on.

**C-5 The fold.** `attachMotion(db, designId, versionId, kind, {meta, card?, page?})` takes
validated *hashes* (never raw bytes), takes the same `pg_advisory_xact_lock` as the keep fold
(`"design-bake/" + designId`), and under a transaction sets the version row's `motionMeta`,
`motionFile`, `motionPageFile` together — every kind named in the meta is set, every kind not
named is nulled — pushing each replaced-or-nulled hash to the caller's `freed` list, the same
pattern as `keepBake`'s preview fold (design-bake.ts:237-240). The keep door calls it after its
own bake row upsert, in the same transaction; the rebake path calls it with the staged hashes.
Same hash already stored: no churn, nothing freed. Motion attached to a version whose row already
carries a motion is the norm (a re-bake re-records identical bytes; the content hash says so).

**C-6 Serving.** `GET /t/<id>/motion?k=<card|page>&v=<first 16 hex of the hash>` is
`/t/<id>/preview` (src/app/t/[id]/preview/route.ts) in every way that matters: the visibility rule
is `designPreview`'s, restated for the kind's column as `designMotion(id, viewerId, kind)` in
design-pages.ts; an unknown id, a malformed one, a deleted design, a private design for a
stranger, and a design with no motion of that kind answer one indistinguishable 404, so the door
is no id oracle. `content-type` comes from the stored file's own `mediaType`; `etag` is the hash,
304 on match; a shared design is `public, max-age=3600`, a private one `private, no-cache` with
`vary: Cookie`; `x-content-type-options: nosniff` and
`content-security-policy: default-src 'none'; sandbox` are always on. A list page never learns a
`k=page` URL and its server queries never read `motionPageFile`.

**C-7 The facts the player gets.** Wherever a card or page renders, the server hands it
`MotionFacts = { src: string, frames: number, ms: number }` built from the row by
`motionSrc(id, hash, kind, meta)` — the C-6 URL keyed to the kind the surface may use — or `null`
when the row has no motion of that kind. `frames` and `ms` come from `motionMeta`, never from a
client-side read of the image.

## 6. Intake, in order

Two writers, one validator, one fold:

1. **Browser door** `POST /studio-api/theme/motion` (C-2): route mirrors `theme/bake/route.ts`
   (studioApi session, floor check, app match, `checkAccountRate("save")`, kind check). It parses
   the multipart parts (a small hand-rolled parser is fine: five parts max, meta ≤ 512 B, the
   parts' sizes capped per C-4 before buffering), re-runs the keep checks that need no container
   (caller owns the design under the app; version is current; `kind=own`, or credited only for a
   shared design with a credited copy standing), requires the kept `DesignBake` row for that kind
   and version to exist — a strip with no bake is a drop, not a keep — then validates, stores the
   surviving strips with `putFile(bytes, "image/" + type)` and folds. Answer: 200
   `{kept: {card: <bool>, page: <bool>}}` (false for a validation drop, with the refusal codes
   kept for caller-rule failures). The editor reads nothing off it.
2. **keepBake** gains `opts.motion` (C-5 hashes): the rebake path (C-3 → `decide()` →
   `deterministicBake` → `processItem` → `keepBake(..., { upgraded, motion })`) and the operator
   batch bake (`design-bake-batch.ts`) fold through the same function. A caller that hands hashes
   has validated already; `keepBake` trusts that `opts.motion` is the output of C-4 and stores it
   as given. `theme/upload` (Send to orb) is untouched: the orb path stores nothing.
3. **`keepTheme`** (the hub's `library/keep` door) does not carry motion: the hub posts container
   bytes only, and a hub-kept design gets its strips at its next browser bake or rebake run. Stated
   so a reviewer does not look for a third door.
4. **Rebake staging**: `deterministicBake` validates the runner's bytes once, stores them, and
   writes the hashes plus meta onto the `DesignRebake` row; `classify` ignores the motion columns
   (a bake is same/changed by its container, and a deterministic re-record of a same bake is the
   same hash anyway). The read-back-if-exists path then has hashes ready for the keep.

`EditorOutcome` gains `motion: { meta: Meta; card: Buffer | null; page: Buffer | null } | null`,
filled by `decide()` (src/lib/orb-studio-editor.ts) from the C-3 files whenever the run asked for
keeps, `null` on any read or parse failure. A design whose bake was fine and whose motion was
garbage still reports `ok: true` with `motion: null`: motion is an add-on, never a bake failure.

## 7. Lifecycle (the strip is the picture's sibling)

Everywhere a version's `previewFile` is named, its motion columns join it:

- `file-gc.ts` `referencedBy` (line ~89): the `design_version` clause learns its two motion
  columns, and the `design_rebake` clause (line ~107) learns its two.
- `storage.ts:44` and `purge.ts:50` `VERSION_FILE_COLUMNS`: `+ "motionFile", "motionPageFile"`, so
  a dropped version frees its strips.
- `privacy/export.ts`: the hash loop (~157) and the payload (~246) gain `motion`, `motionPage`
  file-refs and the `motionMeta` object itself.
- `privacy/delete-account.ts` (~199, ~216): both columns in the sweep.
- Storage accounting: bakes and design pictures never count against an account's storage
  (storage.ts header, design-bake-batch.ts "Bakes never count"); a motion strip is the same kind
  of rebuildable add-on and never counts. Stated here as the design note the ruling implies; see
  Owner questions.

Old designs (design doc §5): rows with no motion render exactly as today; the live rebake run of
the release that carries the recorder (R4) fills every design it can bake, own and credited,
through `processItem`'s existing keep — a live run keeps `same` outcomes too, so nothing about the
run's selection changes, only what each item carries.

## 8. Playback (R5, to the letter)

- The card still `<img>` stays. The motion layer is an `<img>` of the strip inside an
  `overflow: hidden` box, played by one CSS animation: `transform: translateY(0)` to
  `translateY(calc(-100% + 100% / var(--orb-motion-frames)))`, `steps(<frames>, jump-none)`,
  duration `<ms>ms`, once, `forwards` — so it holds the last frame (R1) and never loops. The
  layer starts `display: none` (no fetch without JS, none before the observer), gets a display
  when it nears the viewport (IntersectionObserver, rootMargin ~600 px, and `loading="lazy"` on
  the strip img), and plays once the first time it is actually in view.
- Hover is the loupe's, unchanged: while the lens is up the layer fades to the still in 120 ms
  (`opacity: 0`, `transition: 120ms`; no transition under reduced motion, where it is hidden
  anyway). After the lens comes down the still stays showing — leaving the picture does not
  replay. The lens reads the 466 px still exactly as today, never a strip frame.
- Replay is a small button in the picture's corner beside the loupe's Enlarge button, same size
  and style, reachable by click, Enter, Space and touch, labelled from the words file (R6); it
  restarts the animation (a React `key` bump remounts the layer). It renders only when the row
  has motion of that kind.
- The large view (the loupe's dialog, `design-magnifier.tsx`'s Lightbox) and `/t/<id>` play the
  `page` strip once (on open / on load) with the same button; a list card plays the `card` strip.
- `prefers-reduced-motion: reduce`: CSS hides the layer and the button. The server always renders
  both (it has no client hint to branch on); with the media query off, JS-off browsers show the
  still because the layer is `display: none` until the observer runs.
- Files: new `src/components/design-motion.tsx` (client; the layer, the observer, the animation,
  the `--orb-motion-frames` styling), wired through `design-face.tsx` (new `motion` prop) and
  `design-magnifier.tsx` (layer, fade-under-lens, button, dialog). The play name lands in
  `src/lib/magnifier-words.ts` next to `enlarge`: `play(name)` = `Play the motion of “<name>”`,
  curly quotes through the file's `q()` helper, no em dash anywhere.
- Data plumbing: `design-pages.ts` selects gain the columns (`motionFile`, `motionMeta` for card
  surfaces; `motionPageFile` too on the `/t/<id>` read); `GalleryDesign`, the My/Saved card rows
  and the design-page view type gain `motion: MotionFacts | null`; the four call sites
  (`shared-design-cards.tsx`, `my-design-cards.tsx`, `saved-design-cards.tsx`, `t/[id]/page.tsx`)
  forward it. The list queries do not select `motionPageFile` at all, so the byte rule R3 states is
  a column rule, not a convention.

## 9. Steps, gates, chains

Two chains, run independently; the site chain can merge and deploy ahead of the editor release
(the doors simply see no posts until kit users refresh), but R4's backfill needs the gorb-os
release loaded onto the site first. Every step ends with its repo's full gate — gorb-os has no
step gate below `check-editor`.

| Step | Repo | Hard | What it lands |
| --- | --- | --- | --- |
| `motion-fw-1-strip-recorder` | gorb-os | yes | C-1 recorder `theme@1/motion.js`, host hook, page.html script tag, session C-2 post + R7, migrate.js C-3 writes |
| `motion-fw-2-motion-strip-tests` | gorb-os | no | `headless-motion.test.js` (frame count/spacing from `_ratePair`, both sizes, caps, WebP fallback, encode failure) + session/runner assertions |
| `motion-site-1-motion-intake` | orb-os-net | yes | schema + migration, C-4 validator, C-5 fold, C-2 door, `keepBake` opt, lifecycle columns (file-gc, purge, storage, export, delete-account) |
| `motion-site-2-motion-serving` | orb-os-net | no | C-6 door, `designMotion`, C-7 facts + list/page selects and card types |
| `motion-site-3-rebake-motion` | orb-os-net | yes | C-3 read side: `decide()`, `deterministicBake` staging, `processItem` hand-off, batch bake |
| `motion-site-4-motion-playback` | orb-os-net | no | §8 components, words, tests |

Gates, verbatim for the chains:

- gorb-os: `export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH PYTHON=python3; make check-editor`
  (runs the clock suites, the runtime suites, data-lint, words-literals, bake parity; `make web`
  and the live checks are the operator's release steps, not chain steps).
- site full: `npm run typecheck && npm run lint && sh docs/specs/h2-npmtest.sh && AUTH_SECRET=orb-build-placeholder-not-a-secret-0000000000000000 BETTER_AUTH_URL=http://build.invalid npm run build`;
  site step gate: `npm run typecheck && npm run lint`; the site chain runs with `service: postgres`.

`"service"` is a chain-level field (the `sendshare-chain.json` precedent sets it once at top
level); the runner does not model a per-step service, so all four site steps share one database
and isolate by fixture prefix in their tests, as the existing suites do.

## 10. Owner questions (picks marked)

1. **Strips never count against storage** (picked: yes, as §7 says, on the "bakes never count"
   precedent). Alternative: count them like uploads. If counting is wanted it changes
   `storage.ts` accounting, not the intake.
2. **A hub-kept (`library/keep`) design gets motion only at its next browser bake or rebake run**
   (picked: accept; a hub container POST cannot carry a strip and the hub has no recorder seam).
3. **Shelf defaults and orb-seed themes get no motion** (picked: none of those paths bakes through
   the recorder; they render as today).
4. **A credited bake repeats the same strip bytes** (picked: yes; content-addressing makes it zero
   extra disk, and the credited row's kind check keeps the fold honest).

## Orchestrator review (2026-11-29)

- Owner questions 1-4: the picks stand.
- `motion-site-chain.json`: `"service": "postgres"` for every step; `motion-serving` is `"hard": true`
  (it decides who may see a design's motion: a permission check).
- `motion-fw-chain.json` runs after the CI repair branch lands on `release/v1.9.13`, because both
  touch `tools/orb-manager/web/runtime/_selftest/runner-check.js`.
