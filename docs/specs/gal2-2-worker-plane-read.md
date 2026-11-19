# The worker reads a `.disc` into a plane: `GAL_JOB_PLANE`

## Goal

Slice gal2 step 2 of `docs/specs/gal2-design.md` §4: the gallery worker grows one job kind
and a per-app-slot table, so a caller can ask, without blocking, for one READY photo's
`<key>.disc` to be streamed into **its** PSRAM square and to poll how it went — plus the
READY-row seam the imports will bound against (`orb_photo_ready_count/ready_row`). This is
the whole card half of G2: after this step a plane can be filled correctly or refused for
every reason in the design's table, and no app can reach it yet.

## Read first

- `docs/specs/gal2-design.md` §3 (the states), §4 (this step, verbatim), §7 (budget).
- `main/gallery/orb_photo.c` — `gal_job_t` and its `_Static_assert` (l.1289), `gal_job()`
  (l.1330), `gal_worker`'s loop (l.1342), `card_hold/card_release` (l.1311), `gal_pass`'s
  gates (`gal_gate_open` l.1374, `gal_psram_room` l.1597), `orb_photo_request` (l.2020, the
  PENDING-flip idiom to imitate), `orb_photo_cache_path` (l.1213), the `gal_ix_m` mutex pair.
- `main/gallery/orb_photo.h` §6's seam comments; `orb_photo_fmt.h` — `gal_row_t`,
  `gal_disc_hdr_parse`, `ORB_GAL_PAYLOAD/HDR_BYTES/SIDE/NAME_MAX`, `gal_status_t`.
- `main/art/orb_disc.h` — `orb_disc_expand_inplace` (the cut's inverse; its in-place claim
  and corner behaviour are what §4 item 5 leans on) and `orb_disc_span_n`.
- `tools/host_photo_test.py` — how it compiles the fmt `.c` verbatim and the engine `.c`
  under `ORB_PHOTO_HOST_TEST` with the fake card, the text-lint pattern (the lock lint),
  and the `mutants caught N/N` contract; `main/sd/orb_sd.h` — `orb_sd_mounted/usb_owned`.

## Files owned

- modify: `main/gallery/orb_photo_fmt.h` — declare `bool gal_disc_fits(uint64_t size)` and
  `int32_t gal_ready_nth(const gal_row_t *rows, uint32_t count, int32_t i)` (the row index
  of the i-th READY row, −1 outside; the READY total reachable too — the header owns the
  exact shape, both pure).
- modify: `main/gallery/orb_photo_fmt.c` — implement both; `gal_disc_fits` is the ONE
  spelling of `size == ORB_GAL_HDR_BYTES + ORB_GAL_PAYLOAD`.
- modify: `main/gallery/orb_photo.h` — the plane seam and READY seam of design §4, the
  state/reason constants (`ORB_PHOTO_PLANE_FREE/BUSY/ABANDON/OK/FAIL`,
  `GAL_PLANE_NOCARD/READ/STALE`), documented in the header's voice.
- modify: `main/gallery/orb_photo.c` — `GAL_JOB_PLANE 2`, the 8-entry PSRAM table +
  `StaticSemaphore_t` (PSRAM) pair, the serve branch in `gal_worker` ahead of `gal_pass`,
  `orb_photo_plane_request/poll/abandon`, `orb_photo_ready_count/ready_row`, the STALE →
  PENDING + `GAL_JOB_ONE` flip.
- modify: `tools/host_photo_test.py` — the new pins and mutants, Contract 6.

## Contract

1. `esp_err_t orb_photo_plane_request(int app_slot, const orb_photo_row_t *row, void *plane)`
   — `app_slot` in `0..ORB_APP_CAP-1` or `ESP_ERR_INVALID_ARG`; the row's key/name/size
   snapshotted into the entry, `plane` remembered; a `BUSY` entry is overwritten in place
   (one request per slot, newest wins, `seq` bumps); posts `gal_job(GAL_JOB_PLANE,
   app_slot)` carrying that `seq`; never blocks; `ESP_ERR_NO_MEM` before `orb_photo_start()`
   like its siblings.
2. `uint8_t orb_photo_plane_poll(int app_slot, int *why)` — the state under the table
   mutex; `*why` = the fail reason on `FAIL`, `0` otherwise; `OK` and `FAIL` are
   **one-shot transitions**: poll answering one flips the entry to `FREE` (a result is
   adopted or dropped exactly once; gal2-3's service is that caller).
3. `void orb_photo_plane_abandon(int app_slot)` — `BUSY` → `ABANDON` (a job already in
   flight sees the state between pieces and completes to `FREE` without finishing the read;
   an undelivered job completes to `FREE` at dequeue); `FREE` is a no-op. After the caller
   sees `FREE` it may free the plane — the orphan contract, and the reason the release
   handshake is ≤ one piece.
4. `int orb_photo_ready_count(void)` — READY rows under `ix_lock`, never the card.
   `bool orb_photo_ready_row(int32_t i, orb_photo_row_t *out)` — the i-th READY row in
   index order through `gal_ready_nth`; false outside, `out` untouched.
5. The serve branch is design §4 steps 1-6 in that order: state/seq re-check → mounted/USB
   gate (`FAIL`/`NOCARD`, no spin) → `orb_photo_cache_path` + `stat` size through
   `gal_disc_fits` → the 48-byte header into a scratch and through `gal_disc_hdr_parse` →
   `hdr.size` against the entry's size, mismatch = `FAIL`/`STALE` **plus** the served row
   to `PENDING` (fails cleared) under `ix_lock` and a `GAL_JOB_ONE` for its name on the
   pending-name machinery → `fseek(f, ORB_GAL_HDR_BYTES, SEEK_SET)` and the payload in
   ≤ 32 KB pieces, each under its own `card_hold()`/`orb_sd_unlock()` pair with the
   abandon/seq re-check between pieces → `orb_disc_expand_inplace(plane, ORB_GAL_SIDE)` →
   `OK`. The destination is the entry's plane **head**; a 32,768-B piece buffer is
   `heap_caps_malloc(MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT)` at branch entry and freed at
   exit whatever failed; the `FILE *` closes under its own decision; the queue item and its
   `_Static_assert` stand at 12 bytes.
6. `tools/host_photo_test.py` grows: `gal_disc_fits`/`gal_ready_nth` vectors (bounds, all-
   PENDING, mixed statuses, walk order); the plane cycle on the fake card — happy read
   (the expanded square's seeded pattern lands at row 0, state `OK`, one-shot `FREE`),
   one-byte-long/short `stat` (`FAIL/READ`), bad magic/crc (`FAIL/READ`), size-mismatched
   header (`FAIL/STALE`, the row reads PENDING, `orb_photo_gen()` moved, a `ONE` job
   queued), unmounted (`FAIL/NOCARD`), abandon mid-read (fake errors after k pieces →
   `FREE`, nothing adopted, the card's lock laps bounded), re-arm-over-BUSY; the lock lint
   extended over the new branch; ≥ 10 mutants including size-as-`>=`, expand before the
   parse, abandon checked only at dequeue, `stat` skipped, STALE not re-queued.

## Behaviour and edge cases

- A PLANE job whose entry is `ABANDON`/re-armed at dequeue costs no card touch (pinned).
- Queue full: the item is dropped as elsewhere (`gal_job`'s debug line) and the entry sits
  `BUSY`; the caller's poll keeps asking and the next mount/ask re-posts — a hammering
  caller cannot wedge the table because the newest-wins re-arm is the pressure valve.
- Two app slots asking: serialized by the one worker — the second waits ≤ one photo's read
  (~0.3 s plus pieces); no new priority, stack or queue (internal RAM moves by
  handle-sized pointers only, design §7).
- `orb_photo_ready_count()` with no worker answers 0, which the service maps to a state,
  never to a card error. A `FAIL/READ` leaves the row READY (the file is there; the card
  was not): the app's next ask retries, and `count()`'s own gates say the truth meanwhile.
- The engine, the pass, `index.bin`, crops and the door are untouched; `gal_pass` may run
  before, between or after PLANE jobs, and each conversion still re-asks `gal_psram_room`
  for itself (ruling 13's wait, unchanged).

## Acceptance criteria

1. `python3 tools/host_photo_test.py` → exit 0, `0 failed`.
2. `python3 tools/host_photo_test.py --mutations` → the `mutants caught N/N` line with
   N == N, no `MISSED`.
3. `grep -q 'GAL_JOB_PLANE' main/gallery/orb_photo.c && grep -q orb_photo_plane_request
   main/gallery/orb_photo.h && grep -q gal_ready_nth main/gallery/orb_photo_fmt.c` → 0.
4. Design §9's gate verbatim: export.sh, the `/tmp/idf-tools` mirror, `idf.py build` into
   the ignored `build/` → `Project build complete`; `make check-host PYTHON=/usr/bin/python3`
   → green; `idf.py -B /tmp/gal2-build -D SDKCONFIG=/tmp/gal2-build/sdkconfig
   -D SDKCONFIG_DEFAULTS=sdkconfig.defaults build` → `Project build complete`;
   `git checkout -- dependencies.lock` if the build touched it and the status stays clean.

## Out of scope

- No `orb_photos` service, no LVGL, no imports, no `orb_app_wasm.c` (later steps); do not
  touch the engine, the walk, `index.bin`'s format, or `main/net/orb_net.c`'s door.
- No fifth job kind, no longer queue, no auto-retry of a `FAIL` inside the worker, no
  progress-ring plumbing. Do not modify: `main/app/*`, `main/menu/*`, `apps/*`.

## Notes

The engine's piece rhythm ("release, then yield") is the model; a yield inside a hold is
the bug class the existing lint reads, and the fake card counts lock laps, so a piece loop
that forgets to release cannot hide. Read the header's 48 bytes into a caller scratch,
never into the plane's head: the payload must land at offset 0 for
`orb_disc_expand_inplace` to be valid in place — that placement is the whole trick the
`gal_disc_cut` inverse performs (rulings 15/16's read shape, design §4's step 4).

