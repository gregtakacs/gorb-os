# The worker: the task, the walk, the index, the pruning, the API

## Goal

Slice gal1 step 4 of `docs/specs/gal1-design.md` §3, §4 and §6: the OS task itself. On every
mount it walks `/sd/Photos/` against `index.bin` (plan §2.2), merges through step 2's pure
`gal_merge`, converts what is new or stale with step 3's `orb_photo_convert`, prunes dead keys,
rewrites the index, and answers to the API the later slices call: `orb_photo_start` from the
boot ladder, `orb_photo_request` for ruling 11's re-render, and the row/gen/path getters G2's
imports and G3's routes will read. After this step the card side of the gallery is whole;
what shows it is G2, and that seam is the plan's, not a gap here.

## Read first

- `docs/specs/gal1-design.md` §3 (the task, as written there), §4 (index, pruning), §6 (the
  API — signatures verbatim), §8 (the failure edges), §0 ruling 16's list of states.
- `docs/gallery-plan.md` §2.2 (the whole section is this step's text), §0.2 rulings 15-17.
- `main/stage/orb_live_work.c` — the PSRAM-stack task pattern to copy: the stack/TCB
  allocation, the queue static-create, and the free-the-scratch-when-idle habit (lines 145-172).
- `main/sd/orb_files.c` — the walk loop to imitate (`readdir` under one lock,
  `orb_sd_name_ok` on every name, `counted` even past the cap) and `orb_files.h`'s threading
  essay: this module takes the lock itself and never calls `orb_files_walk` — the pass lists,
  the engine reads pieces, and a whole-walk hold would starve the theme cache (ruling 15).
- `main/sd/orb_sd.h` — `orb_sd_ensure_mounted`, `orb_sd_mount_gen`, `orb_sd_usb_owned`,
  `orb_sd_share_held`, `orb_sd_write_idle_ms`, `orb_sd_note_write`, `orb_sd_ensure_store_dirs`.
- `main/main.c` — the ladder: `orb_jobs_start()` (~310), the SD block (~420) this step joins.
- `main/gallery/orb_photo.h` (step 3), `main/gallery/orb_photo_fmt.h` (step 2).

## Files owned

- modify: `main/gallery/orb_photo.h` — the API of Contract 1 added; nothing from step 3 moves.
- modify: `main/gallery/orb_photo.c` — the task, queue, pass, walk, index persistence,
  pruning, policy, API; the door gains nothing.
- modify: `main/main.c` — one call on the ladder's SD block, inside `#if CONFIG_ORB_SD_ENABLE`,
  after `orb_app_scan_init()`.
- modify: `tools/host_photo_test.py` — the policy surface extended (parking at 3 fails, the
  generation bump, PARKED surviving a size-unchanged pass), and the pass-file lints.

## Contract

1. The API is design §6 verbatim, implemented here. Semantics: `rows()` copies rows in index
   order into the caller's array and returns the count that would have been written (bounded,
   like every other getter here); `row_by_name()` a lookup; `gen()` the in-RAM generation;
   `cache_path()` builds `ORB_GAL_CACHE "/<key><ext>"` after checking the key is 12 hex chars
   and `ext` one of `".disc" ".th" ".jpg"` (a route could pass anything — it is validated here
   once, not by each caller, the way `orb_files_path` validates the name it is handed);
   `request(name)` validates with `orb_sd_name_ok`, marks the row PENDING fails=0 (creating
   one from a single `stat` under one lock hold if the name is unlisted — and refusing
   `ENOENT`), and posts `ONE` by name; `invalidate()` posts `WAKE`. Posts never block, never
   touch the card beyond that one stat, and answer `ESP_ERR_NO_MEM` when the queue is full.
   Duplicate `ONE` names in the queue are dropped (a post answers OK either way).
2. The task: `xTaskCreateStaticPinnedToCore`-style static create, `tskNO_AFFINITY`, name
   `"gaphoto"`, priority 1, stack 8192 B PSRAM, TCB internal (`heap_caps_calloc`,
   `MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT`), queue 16 entries of 12 B in a PSRAM static
   buffer. A refused start is a logged error and an API that answers `ESP_ERR_NO_MEM`; the
   next door poke retries the create (the livework `started()` habit), and the boot ladder
   continues regardless — a refused worker is a gallery that stays dark, not a dead clock.
3. The pass, in order: gate on mounted / `!orb_sd_usb_owned()` / `!orb_sd_share_held()` /
   write-idle ≥ 1000 ms; ensure the store dirs and `mkdir` the gallery's two (the bench's
   lines); read `index.bin` (bounded unpack; a refusal starts an empty index and says so once);
   walk `Photos/` (one `opendir`, the lock taken and released around each batch of at most 64
   `readdir` calls — never the whole listing in one hold (design §3, ruling 15), names through `orb_sd_name_ok`, every
   regular file listed whatever its extension, up to `ORB_GAL_MAX_FILES` kept and `counted`
   kept); read `crops.json` once when any row may need it; `gal_merge`; convert the **due**
   rows in index order — due = PENDING, FAILED with `fails < 3`, READY whose header says stale
   (Contract 4), or UNCAPTURED fresh requests — with the PSRAM gate before each file;
   prune after the last conversion; rewrite the index only when a row moved (pack, temp +
   rename); bump the in-RAM generation once per pass that moved a row. A `ONE` job converts
   that name alone, through the same engine, and skips the walk.
4. Due-ness against the header, the ruling-11 loop without a route: for a READY row the pass
   stats `<key>.disc` (one hold); absent, wrong size, bad header crc, or a `crops.json` entry
   whose bits differ from the header echo ⇒ due. The worker never writes `crops.json`; the
   file the page saved is the request, and G3 calls `request()` anyway so a sleeping worker
   wakes for it.
5. Each of the pass's own card mutations calls `orb_sd_note_write()` once (the pass's writes
   are writes, and deferring readers should defer to them); the engine's writer already marks
   nothing — the door and the pass carry the marker call, once per converted file.

6. `orb_files_register("gallery", …)` inside `orb_photo_start()`: id `"photos"`, dir
   `ORB_SD_BASE "/Photos"`, ext `".jpg"`, `max_entries = ORB_GAL_MAX_FILES`, no prefix — the
   declaration ruling 8 sized (design §14 Q1/Q2: the source serves G3's routes and the
   listing doors; the worker's own walk stays its `readdir` pass, because §2.2's "can't read
   here" rows need the names it will never open, which a one-extension source cannot list).
7. `main/main.c`: the start call sits in the SD block after `orb_app_scan_init()` with a
   `ESP_LOGW` on refusal.

## Behaviour and edge cases

- Design §8 in full. The suite pins the pure policy parts (parking at the third fail, PARKED
  surviving until a size change or a `request`, the generation bump on every moved-row set,
  `cache_path`'s validation) and `host_photo_test.py`'s text lints pin the pass's shape: no
  `orb_sd_lock(` line in the pass file has `orb_photo_convert`/`jpeg_enc`/`jd_` between it and
  its unlock, and each of the walk's holds spans at most 64 `readdir` calls and nothing else
  (the acceptance greps for the batch constant, `ORB_GAL_WALK_BATCH 64`).
- A mount that happens mid-pass: the walk does not see it; the served generation updates only
  at a completed pass, so the 60 s check re-walks after.
- A `FAILED` row whose cache copy stands from an earlier READY render: the old copy stays
  readable by G2 (the header's size check tells the truth about staleness; §2.2's "never shown
  as a broken photo" is the page's reading of the status field, and READY-with-stale-header is
  a due row, so the dial may briefly show the old render of a file being re-rendered — the
  rename is the flip).
- An UNSUP row is reopened by nothing until the size changes; the pass counts it, lists it,
  and moves on — §2.2's "never retried every pass" is that sentence.
- `request()` before the first pass: the name is queued regardless; the pass that follows
  finds or makes the row.

## Acceptance criteria

1. `python3 tools/host_photo_test.py` → `0 failed` (policy + lint cases);
   `--mutations` → `mutants caught N/N`, no MISSED, rc 0.
2. `make check-host` → green after CI's `idf.py build`, as design §11 orders.
3. The scratch firmware build of design §11 → "Project build complete"; restore the lock file
   if touched.
4. `grep -c orb_photo_start main/main.c` → ≥ 1 and the line is inside the SD `#if` block
   (`sed -n '410,440p' main/main.c | grep -q orb_photo_start` passes);
   `grep -c 'xTaskCreateStatic' main/gallery/orb_photo.c` → 1; the task's stack allocation
   names `MALLOC_CAP_SPIRAM` (the internal-RAM note, binding, checked by grep).
5. `grep -c 'orb_files_register' main/gallery/orb_photo.c` → 1, and
   `grep -n 'Photos' main/gallery/orb_photo.c` shows the source dir line.

## Out of scope

- Routes, the `photos` cap, the SDK imports, planes, the no-card screen (G2/G3); `apps/gallery`
  (G4); the page (G6). No new Kconfig, no `sdkconfig.defaults` change, the door untouched.
- Do not modify: `main/net/*`, `main/sd/*`, `main/app/*`, `main/usb/*`, `main/CMakeLists.txt`.

## Notes

- The pass is where ruling 17's fps promise is kept or broken; the orchestrator's Gold bench
  (§11 of the design) checks 5.7-5.9 fps through a 200-photo pass. The worker inherits the
  pacing: priority 1, the 20 ms yields inside the engine, a bare yield between files, and
  every hold shorter than a 32 KB piece.
- PSRAM discipline: the pass's arena (index buffer, walk list, crops text) is allocated at
  pass start and freed at pass end; the engine's buffers are step 3's per-file allocs; the
  idle worker then holds only its stack and queue — the livework pattern again.


## Orchestrator's amendments (binding)

- **The walk** (`Photos/` and `cache/`) releases the card lock every `ORB_GAL_WALK_BATCH` = 64
  `readdir` calls; the `DIR` keeps its place between holds. Never one hold for a whole listing.
- **A (c) overflow** at quality 75 marks the row; the next pass re-converts that one file once at
  quality 60. A second overflow records the row as having no (c), with the reason, and is not
  retried. The host suite pins the transition.
