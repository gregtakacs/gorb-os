# `orb_photos`: the two-plane service and the glass

## Goal

Slice gal2 step 3 of `docs/specs/gal2-design.md` §5: the service that owns what the glass
shows for the gallery — per-app-slot plane pairs (two or zero, from the glass heap), the
OS-owned `lv_image` on the app's page, the between-frames swap, and every teardown door —
plus its host suite. After this step the whole glass half exists and is host-proven; only
the wasm import layer (gal2-4) can reach it.

## Read first

- `docs/specs/gal2-design.md` §3 (the answer table the service implements), §5 (this step,
  verbatim), §7 (the budget), §12 Q3/Q4.
- `main/app/orb_app_blob.c` — the orphan rule ("the slot moved on: the job's buffer is the
  LVGL task's to free"), the LVGL-task-owns-PSRAM contract, the `note_glass`/linger shape
  this step copies WITHOUT the 15-minute linger; `main/map/orb_map.c` —
  `free_app`/`orb_map_note_glass`/`orb_map_drop` as the per-slot service shape.
- `main/app/orb_app_wasm.c` — `wasm_service` (l.2585; the call site for
  `orb_photos_service/note_glass`, beside the blob/map pair), `glass_reclaim` (l.2578),
  `slot_release` (l.221, beside `orb_map_release_app`), the restart path's `stage_unbind`
  call (~l.2410-2416 — `orb_photos_unbind` joins it), and `orb_ui_screen(slot)` via
  `main/app/orb_ui.h`.
- `main/gfx/orb_glass.h` — the region, the reclaim hook, the fallback;
  `main/gfx/orb_sched.c` `fill_plate_dsc` (l.183) — the expanded-plate image descriptor,
  the one shape to copy for TRUE_COLOR RGB565 466×466; `main/art/orb_disc.h`'s corner note.
- `docs/specs/gal1-4-worker-and-index.md` and the gal2-2 spec — the seam being called.
- `tools/host_photo_test.py`'s fixture-world pattern (a `.c` compiled verbatim with faked
  leaves) and `tools/host_menu_test.py`'s lift-and-stub harness — the two halves of the new
  suite.

## Files owned

- create: `main/gallery/orb_photos.h` — the design §5 API, the `ORB_PHOTOS_*` state codes
  (mirrored by `apps/sdk/orb.h` in gal2-4 — same numbers, one source comment each way),
  `#define ORB_PHOTOS_PLANES 2`.
- create: `main/gallery/orb_photos.c` — the service: the 8-entry table
  (`EXT_RAM_BSS_ATTR`: plane pair, shown index, in-flight row snapshot, orphan flag), the
  image object + static dsc, `count/show/ready/service/note_glass/release/unbind/
  app_bytes`, one PSRAM `StaticSemaphore_t`. No card code, no flash, no worker privates.
- modify: `main/CMakeLists.txt` — `gallery/orb_photos.c` into `SRCS`.
- modify: `main/app/orb_app_wasm.c` — three call lines and none else: `wasm_service` gains
  `orb_photos_service(slot); orb_photos_note_glass(slot, s->on_glass);` after the map pair;
  `slot_release` gains `orb_photos_release(slot_index(s))`; the restart path gains
  `orb_photos_unbind(slot_index(s))` beside `stage_unbind`. `glass_reclaim` does NOT change:
  it frees off-glass caches, and this service holds nothing off glass (note_glass took it).
- create: `tools/host_photos_test.py` — the suite, Contract 5.

## Contract

1. `int32_t orb_photos_show(int app_slot, int32_t i)` answers, in this order (each short-
   circuits): `!orb_sd_mounted() || orb_sd_usb_owned()` → `ORB_PHOTOS_NOCARD`;
   `orb_photo_ready_row(i, &row)` false → `ORB_PHOTOS_RANGE`; no planes → allocate BOTH
   (`calloc` × 2 via `orb_glass_alloc` of `466*466*2`, zeroed; after first calling
   `orb_app_want_room()` once on a miss) — failure frees any half and answers
   `ORB_PHOTOS_NOROOM`; the shown index already `i` with a live plane pair →
   `ORB_PHOTOS_OK` (no job); else `orb_photo_plane_request(app_slot, &row, back_plane)` →
   `ORB_PHOTOS_OK`, remembering `i`, the row's name and key for the fail paths. A `BUSY`
   re-arm is normal: the newest `show` wins (gal2-2's entry semantics).
2. `void orb_photos_service(int app_slot)` (LVGL task, between frames): poll → `OK`: the
   swap (create the image if this is the first: `lv_image_create(orb_ui_screen(slot))`,
   `lv_obj_move_background`, dsc = static TRUE_COLOR 466×466 over the finished plane;
   else `lv_image_set_src(obj, &dsc_of_back)`), exchange front/back, `shown_idx = i`;
   `FAIL`: log the reason with the name, clear the in-flight marker, `shown_idx` and planes
   stand; `ABANDON`-completed-to-`FREE` while orphaned: free the pair now, clear the
   orphan flag — this is the release handshake, and it is the ONLY place freed memory is
   touched off the show path.
3. `int32_t orb_photos_count(int app_slot)` → `NOCARD` when the card is down, else
   `orb_photo_ready_count()`. `int32_t orb_photos_ready(int app_slot)` → the table of
   design §3: `shown_idx` if ≥ 0; else `NOCARD`/`NOROOM`/`LOADING`/`NONE` in that precedence
   (a plane pair standing with a read in flight is `LOADING`; a standing pair with nothing
   in flight and nothing shown is `NONE`). `int32_t orb_photos_gen(int app_slot)` is NOT a
   thing — gal2-4 binds `orb_photo_gen()` directly (§2 of the design).
4. `void orb_photos_note_glass(int app_slot, bool on_glass)`: on leaving the glass —
   `orb_photo_plane_abandon`, delete the image (NULL it), mark the pair orphaned (freed at
   the next `FREE` per Contract 2, and at once if nothing is in flight); on arriving, clear
   the orphan clock. `void orb_photos_release(int app_slot)`: the same, from revoke/
   refusal/slot-release doors, plus forgetting the shown index (a later show starts
   `NONE`). `void orb_photos_unbind(int app_slot)`: forget the image object WITHOUT
   waiting for the page (it is dying under us) and take the release path.
   `uint32_t orb_photos_app_bytes(int app_slot)`: bytes held (0 when orphaned-but-pending?
   no — while the worker may still write them the bytes ARE held; report them until freed).
5. `tools/host_photos_test.py` compiles `orb_photos.c` verbatim with fakes: a glass heap
   with scripted room, a fake worker seam recording request/abandon/poll answers, a fake
   LVGL counting object ops and capturing every `set_src` pointer, fake `orb_sd` flags,
   fake `orb_photo_ready_*`/`orb_photo_gen`. Pinned: answer precedence (NOCARD before RANGE
   before planes — a cardless slot allocates nothing); two-or-zero (one-plane world ends
   with zero held and `NOROOM`, and the next show retries); repeat-show-of-shown posts
   nothing; swap moves src and pointers together and only on `OK`; `FAIL` keeps `shown`;
   off-glass abandons, the pair frees at the next `FREE` and not before, no linger minute;
   `release`/`unbind` from every door end at zero held; the service itself performs zero
   card-touching calls (the fake asserts it); `count`/`ready` answers with no worker
   started. ≥ 10 mutants: allocation of one plane, freeing under a running read, swap on
   `FAIL`, linger reintroduced, `NOROOM` reported while a pair stands, the NOCARD gate
   after the bounds check.

## Behaviour and edge cases

- `show(i)` with the card down or USB held answers `ORB_PHOTOS_NOCARD` and allocates
  nothing, posts nothing — the card gate is first, always.
- `show(i)` out of bounds, and any `show` while `count` is 0: `ORB_PHOTOS_RANGE`; the
  shown pair, if one stands, is untouched (a stale app's bad index does not clear the
  glass).
- First `show` with room: calloc's the pair, answers OK, posts the PLANE job; no LVGL
  object yet — the image appears with the first swap, so a failed first read leaves the
  page exactly as it was.
- `show(i)` of the shown index with a live pair: OK, no job (ruling 14: a slideshow's beat
  is not a re-read). `show(j)`, j different, while a read runs: OK, re-armed — the newest
  wins (gal2-2's entry semantics).
- One-plane world (the fake heap has one block): both halves given back, `NOROOM` answers
  from then on through `ready`, and the next `show` retries the allocation for real — when
  the fake scripts room, it succeeds and reads.
- The service's own path contains zero card calls: the fakes count `orb_sd_lock` laps and
  any read, and the suite asserts the service leaves them at zero (ruling 17's host half).

## Acceptance criteria

1. `python3 tools/host_photos_test.py` → exit 0, `0 failed`.
2. `python3 tools/host_photos_test.py --mutations` → the `mutants caught N/N` line with
   N == N, no `MISSED`.
3. `grep -q orb_photos_service main/app/orb_app_wasm.c && grep -q orb_photos_note_glass
   main/app/orb_app_wasm.c && grep -q 'gallery/orb_photos.c' main/CMakeLists.txt` → 0.
4. `! grep -qE 'nvs|MALLOC_CAP_INTERNAL' main/gallery/orb_photos.c` → 0 (the no-flash and
   no-internal lint, §8).
5. Design §9's gate verbatim: export.sh, the `/tmp/idf-tools` mirror, `idf.py build` into
   the ignored `build/` → `Project build complete`; `make check-host PYTHON=/usr/bin/python3`
   → green; `idf.py -B /tmp/gal2-build -D SDKCONFIG=/tmp/gal2-build/sdkconfig
   -D SDKCONFIG_DEFAULTS=sdkconfig.defaults build` → `Project build complete`;
   `git checkout -- dependencies.lock` if the build touched it and the status stays clean.

## Out of scope

- No imports, no `s_binds` row, no `apps/sdk/orb.h`, no `binds.json`/README/`/status`
  changes (all gal2-4). No worker or seam changes (gal2-2 owns those files); no change to
  `glass_reclaim`; no fifth state; no linger (see Notes). Do not modify:
  `main/gallery/orb_photo.*`, `main/map/*`, `main/gfx/*`, `docs/gallery-plan.md`.

## Notes

- **No linger, on purpose.** `orb_app_blob.c` holds off-glass buffers 15 minutes because a
  re-open should not re-download; a photo plane re-reads from the card in ~0.3 s, and
  ruling 17's sentence is about memory the gallery holds *while off the glass*. Holding a
  second app's 868 KB so this app's next `show` starts warm would tax the whole device for
  a convenience the card gives free. Design §12 Q3's pick.
- The image is `lv_create`d at the first swap, never at `show`: an app that shows once,
  fails, and leaves must not find an OS widget on its page. `lv_obj_move_background` is
  what makes ruling 19's "the app draws over it" true without the app knowing (§12 Q4).
- The static `lv_image_dsc_t` is service-owned memory (the `fill_plate_dsc` shape in
  `orb_sched.c`): LVGL keeps the pointer between frames, so a stack or transient dsc is a
  use-after-free waiting for a slow frame.
- The abandon-orphan-FREE handshake is the only place freed memory is touched off the show
  path, and it is one-way: a pair marked orphaned is never shown again, only freed. That
  single-owner rule is what the suite's `FAIL`-keeps-shown and frees-at-FREE pins are
  really protecting.

## Amendments (orchestrator review, 2026-11-18): these override the text above

Design §13 is binding for this step:
1. `ORB_PHOTOS_HIDDEN = -7` in `orb_photos.h`'s state block. `orb_photos_show` answers it
   when the app slot is not on the glass (read live through the same truth `wasm_service`
   passes to `orb_photos_note_glass`; expose a small seam such as `orb_photos_on_glass(slot)`
   that the fake can script), checked right after the arguments and before the card gate:
   no allocation, no job. `orb_photos_ready` answers it while off the glass.
2. `int32_t orb_photos_nudge(int app_slot, int32_t dx, int32_t dy)`: clamp each to [-2, 2],
   store per slot, apply to the image (when one exists) as its offset from centre on the
   LVGL task; a newly created image gets the stored offset; answers `ORB_PHOTOS_OK`, or
   `ORB_PHOTOS_HIDDEN` off the glass (offset still stored). `orb_photos_release` resets it.
3. Host checks to add to `tools/host_photos_test.py`: off-glass `show` answers HIDDEN with
   zero allocations and zero jobs, then the same `show` on the glass proceeds; `ready` off
   glass is HIDDEN; a first `show` before any `note_glass` pass is judged by the live seam;
   `nudge(5,-9)` stores (2,-2); a swap keeps the offset; release resets it. A mutant for
   each (the off-glass gate removed, the clamp widened, the offset dropped at swap).
