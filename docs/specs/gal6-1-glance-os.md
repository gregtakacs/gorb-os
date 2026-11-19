# gal6-1: the glance — a quick-look file per photo, the OS import behind a settle, and a faster plate read

Slice **G6.1** of `docs/gallery-plan.md` §3. An orb shows a photo in two beats: the OS puts
*something* true on the glass immediately and the full-res plate right behind it. Until now the
only way in was `orb_photo_show(i)`, which waits for the 466-plane read — 344 KB of payload read
in eleven card laps, the ~3 s Gold field note. This slice adds the fifth cache file (`.peek`,
ruling 22), the OS
import that reads it (`orb_photo_glance`, OS **v1.9.0**), the 300 ms settle that posts the sharp
read itself, and the piece-cap amendment (ruling 15, 32 KB → 128 KB) that makes the sharp read
three holds instead of forty-two. The gallery *app* work — using the glance on the app's beat,
the slideshow's timing — is gal6-2 and is not here. The page, the hub and the routes do not move.

## 0. The rulings that bind this slice

- **§0.2 rulings 13-19.** No internal RAM (the peek's buffers are the worker's PSRAM blocks it
  already owns; no new statics over a few bytes). No new task. The card lock for one piece at a
  time, now ≤ **128 KB** (§5). The USB window owns the card: the heal asks `card_hold()` on every
  file step and `orb_sd_write_begin()` through `pb_write`, so a shared card or an open write
  window stops it with the pass moving on. CI from `sdkconfig.defaults` (18). Host suites with
  `--mutations` are the proof (19).
- **§0.4 ruling 21** — the glance is not a request to show.
- **§0.4 ruling 22** — the peek's geometry is derived, the pair stays two-or-zero, and a refused
  quick read falls back to the sharp read inside the serve.
- **Owner, 2026-11-19:** `.peek` is derived, never authoritative — the plate and index.bin are
  the truth, so heal rewrites freely and nothing re-enters FAILED over a missing peek. The
  settle window is the OS's (300 ms), not the app's: an app never sees a timer, a cancel or a
  second return code.

## 1. The file

`/sd/apps/gallery/cache/<key>.peek` — 48 B header + 85,954 B payload = **86,002 B**. Header:
`.disc`'s exact shape at the same offsets (`GAL1` magic @0, version @2, **side u16 @6 = 233**,
**payload count u32 @8 = 85,954**, source size @12 and the gen/crop float fields and checksum
carried over from the plate's own header) with side and payload count checked by value: a
`.disc` opened as `.peek` dies on
`side`, a `.peek` opened as `.disc` on both, and either opened after a re-crop dies on `gen`.
`orb_photo_cache_path` whitelists `.peek` beside the other four.

Payload = the disc cut at side 233 of the expanded plate: `orb_disc_px(233)` is affine in side
(center `(233-1)/2 = 116`, radius `(233-1)/2 + 0.5 = 116.5`) — 42,977 lit pixels, 85,954 bytes,
row 0 spans columns 101..131. Production: expand the 466 plate in place, box it down 2×2 to a
233 square (`gal_peek_box_down`, averaging only lit pixels so the corner stays clean), and
`gal_peek_cut` into its own footprint (`gal_peek_fits(size) == (size == 86002)` — exact, unlike
`.disc`'s range). On a quick *read* the square is expanded back over the footprint bottom-up
(`gal_peek_double`, so the write cursor never overtakes its read cursor), and the dsc scan reads
the strided square exactly as it reads a freshly cut plane — the sharp tail and the quick tail
are the same `dsc` + `orb_disc_expand_inplace`, no re-cut.

## 2. The engine: quick requests, the settle, fallback

`gal_plane_t` gains `bool quick` (one byte, one pair unchanged). `orb_photo_plane_request(...,
bool quick)` takes the mode; `orb_photo_plane_read(slot, seq, quick)` opens through the peek's
parser and size gate with the same pieces, the same one-lap boundary and the same `why` codes.
The serve tail for a quick job is: read → double → expand → dsc (ruling 22: no final cut — the
plate's square is what the dsc consumes). A quick read that fails for any reason — refused,
gone, stale, no room — falls back to **one** sharp read in the same serve, gated on `!gone` so
an unmount or a retire is never papered over; the fallback's answer is the job's answer. When
even the fallback cannot start (`gone`, `NOROOM`) the row takes its usual FAILED/PARKED path
with the same `why` codes as the plate's own serve — the glance never invents a failure state,
and `orb_plane_state` keeps its four answers. The settle never opens a third plane.

## 3. The import and the settle

`orb_photo_glance(i)` (OS v1.9.0) is `show(i)`'s gates in `show`'s order — RANGE, HIDDEN, NOCARD,
NOROOM, retired rows — with its own dedupe: a glance at the photo already shown sharp answers OK
and re-arms nothing; a re-glance of the same index while its peek is in flight or settling
answers OK without re-posting; anything else that passes takes (or re-takes) the pair as a
**quick** request and stamps `settle_idx = i`, `settle_us = orb_photos_uptime_us() + 300000`.
`orb_photos_service()` checks the settle **before** the pull poll: a due settle with a wrong-size
row re-posts the job (`ORB_ERR_STALE` at the row) and otherwise posts the sharp request itself —
one shot either way. Every gate a settle can meet (hidden, no card, shown-up, pair gone, a sharp
pull already in flight, a read in flight) clears the debt and returns silently; an app that asks
`ready` in the window sees LOADING, exactly as for a normal pull, because the request is real.
`orb_photo_show(i)` — by the app or by the launcher's tap — clears the settle: the shown photo
won. The settle cannot fire after the app's glass is gone, after a card unmount, or after
`orb_photos_retire`; and a worker restart loses the window with the rest of `orb_photos.c`'s
state (the same shape as an un-taken pull), so the next glance re-arms it. `ORB_PHOTO_SETTLE_MS`
is the constant, `300`: the peek's 86 KB is one hold lap — ~65 ms of card time on Gold's measured
throughput — so the window is a *yield* to a sharp read already in flight, not a promise of
pixels at 300 ms. The clock is `esp_timer_get_time()` (a 1 kHz tick underflows in 49 days of
slideshow); the host seam is the driver's `F <µs>`.

No new return codes, no new states, no new plane. `binds.json` gains the import (107 imports
now), `orb.h` its contract block, and a v1.8.3 app calling `orb_photo_show` is untouched.

## 4. The pass writes it, the heal finishes it

Conversion gains a sixth source slot (`PB_PEEK`) and writes `.peek` after `.disc` inside the same
worker job: cut failure is conversion-fatal (a wrong cut is a code bug, and a READY row with a
bad peek is worse than none), while an alloc or write failure is not — the plate stands READY and
the next pass heals. A torn pass (teardown, power-off, the USB minute between `.disc` and
`.peek`) leaves the row READY with no peek, which is exactly what the heal is for:
`orb_photo_peek_heal(key, size)` runs once per READY row in the arm pass — the owed check is
stat size **and** a parsed header with `hf.size == size` (a whole-sized foreign file under the
name is refused the same trust) — and on debt opens the plate, reuses its header fields for the
gen and crop floats, and writes the peek through `pb_write` (temp+rename, one declared write).
A refused begin, a card that went away mid-flight, a vanished plate or a cut mismatch write
nothing and change nothing; the row's status never moves. Deletes, the unlink group and the
prune cap (`5u`) cover `.peek`. `orb_photo_debug` gains `peek_ms` (heal time) and `peeks` (heal
count only — conversion's peek write is inside `thumb_ms`/`write_ms`), counted in the pass's arm.

## 5. The faster plate (ruling 15 amended)

`GAL_PLANE_PIECE` goes 32768 → 131072. The breakdown, measured on instrumented seams
(`orb_photo_debug`'s new `hold_ms`/`read_ms`/`copy_ms`/`expand_ms`, reset per serve, published
device-only; the host suite reads the same counters through the driver's timing hook): **one
timed hold lap per piece**, plus untimed laps for the stat probe, the seek past the header and
the close. The plate's payload is 343,736 B in pieces of 131,072/131,072/81,592 — **3 timed
laps** against 32 KB's 11 — and the peek's 85,954 B fit one. The suite pins the structure
exactly: a plate serve costs three times the peek serve's timed hold, read and copy, and a job
that opens no file times zero on every instrument. Gold's ~3 s field note for the full read
should come down with the lap count — Gold measured 1.24-1.38 MB/s, so the bytes themselves are
~260 ms and the rest was the holding — and the re-measure is gal6-2's bench item; the glance's
first paint is the one-lap read regardless. A direct-into-plane read was probed and **rejected**:
IDF 5.5.6's `sdmmc_read_aligned_data` lands RX in its own internal DMA `block_buf` and memcpy's
out regardless of the caller's pointer, and the card struct is opaque — the driver's bounce is
real, the engine's `buf` + memcpy stays, and the win was always fewer holds. Writes keep
`pb_write`'s own 32 KB loop untouched. The 128 KB cap is compile-enforced in the serve
(`GAL_PLANE_PIECE > 131072` refuses the job) and pinned by a suite lint; one buffer serves both
piece sizes and the peek's whole payload.

## 6. Tests

`tools/host_photo_test.py` — the fmt library's pure peek (geometry against python references
recomputed from `orb_disc.h`'s own formulas, including a corner-masked box-down reference), the
header's cross-refusals and exact `fits`, the cache-path whitelist, a quick serve that comes out
sharp (row 0 spanning 101..131, byte pins, the timing pins above), every fallback and `why` code,
the heal's cases (write, owed-nothing, foreign-under-right-size, gone card, refused window, dead
plate, gen mismatch, torn states, no claim leaked), plus 12 behavioral mutants (fallback removed,
serve forgets the quick flag, the disc parser asked to parse a peek, box-down ignoring capacity,
doubling top-down, heal trusting the size gate alone, the tail re-cutting a doubled row …) and
4 lint mutants through `lint_peek`. `tools/host_photos_test.py` — glance and settle behaviour: every
gate in `show`'s order, the dedupe rules, the window edges (not-due at 299999, due at 300000
with the fake clock), exactly one sharp ask after a settle, a due settle with the wrong size
stale-flipping the row and re-arming once, and the quiet deaths (glass, mount, shown-up, pair
gone, release-then-due posts nothing), plus 9 behavioral and 3 text mutants.
`tools/host_photo_http_test.py` — the fifth file in the route's delete sweep.
`tools/host_card_writes_test.py` — unchanged: the heal's `pb_write` funnel is already the linted
writer (one claim per write, temp+rename).

## 7. Ship

`version.txt` moves with the release commit, not this slice. The SDK minor bump, `orb.h`'s
contract and `binds` regeneration ride this change (`python3 apps/sdk/orbsdk.py binds` clean);
the import table's row is `photo_glance` on the existing `photos` module. No gallery-app change
ships here (that is gal6-2), and no existing app's behaviour moves: `show`, `ready`, `nudge` and
the routes answer exactly as before.
