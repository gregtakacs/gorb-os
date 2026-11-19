# The worker's seams for the routes: crops writer, crops lock, quiesce, the request slot

## Goal

Slice gal3 step 2 of `docs/specs/gal3-design.md` §1, §4: the device-side functions the gallery's
routes call on G1's worker — the two directory names, the crops.json writer and reader under a
new crops lock, a quiesce/resume pair that holds the worker off a photo (or all of them) while a
delete runs, and the `orb_photo_request()` slot released when its job is taken so a re-crop during
a running conversion is not lost. No HTTP here.

## Read first

- `docs/specs/gal3-design.md` §1, §2, §4 — the API verbatim and the no-internal-RAM rule for the
  lock and the hush state.
- `docs/specs/gal1-design.md` §3 (the task, its loop, the gate), §6 (the API).
- `main/gallery/orb_photo.h` — the API you extend; keep its comment voice.
- `main/gallery/orb_photo.c` — `pb_in` (~644: the reader; the abort goes here), `pb_t`,
  `gal_worker` (~1342), `gal_gate_open`, `gal_pass` (~1906), `gal_convert_row` (~1661),
  `gal_slot_take` (~2007), `orb_photo_request` (~2020), `ix_lock`/`ix_unlock`, `card_hold`,
  `gal_read_file` and the crops table step 1 made, `pb_write` (~787: the temp + rename writer
  pattern), `orb_photo_ensure_dirs` (~437), `EXT_RAM_BSS_ATTR` on `gal_pending_name`.
- `main/gallery/orb_photo_fmt.h` — step 1's `gal_crops_*`, `gal_crop_ok`, `ORB_GAL_CROPS_MAX`.
- `main/sd/orb_sd.h` — `orb_sd_mounted`, `orb_sd_usb_owned`, `orb_sd_note_write`.
- `tools/host_photo_test.py` — `lint_locks`, `ck_engine`, the engine fixture's globals
  (`orb_fx_*` near the top of `orb_photo.c`) and `MUTATIONS`.

## Files owned

- modify: `main/gallery/orb_photo.h` — `orb_photo_photos_dir`, `orb_photo_up_dir`, `orb_photo_crop_save`, `orb_photo_crops_load`, `orb_photo_quiesce`, `orb_photo_resume`, `ORB_GAL_HUSH_MS`.
- modify: `main/gallery/orb_photo.c` — their implementations, the crops lock, the hush checks in the reader, the pass and the row loop, the slot release.
- modify: `tools/host_photo_test.py` — the engine-fixture checks of the reader's abort, the new lints, new mutants.

## Contract

1. Design §4's declarations verbatim in `orb_photo.h`, `#define ORB_GAL_HUSH_MS 15000`.
2. `orb_photo_photos_dir()` answers the existing `GAL_PHOTOS` string; `orb_photo_up_dir()` answers
   `ORB_SD_BASE "/apps/gallery/up"`. `orb_photo_ensure_dirs()` also makes `up/`. Both dir
   functions sit in the half the engine fixture compiles (beside `orb_photo_cache_dir`).
3. **The crops lock**: `static bool gal_crops_busy;` guarded by `gal_ix_m`. `gal_crops_take(uint32_t
   wait_ms)` loops {`ix_lock`; free → mark, `ix_unlock`, true; else `ix_unlock`, `vTaskDelay(1)`}
   until wait_ms (`UINT32_MAX` = no bound) passes, then false; `gal_crops_give()` clears it under
   `ix_lock`. The worker's per-pass table load (step 1's `gal_crop_echo` load) takes it with no
   bound; `orb_photo_crop_save` and `orb_photo_crops_load` with their `wait_ms`. Never take the card
   lock and then the crops lock: crops first, card pieces inside.
4. **`orb_photo_crop_save`**: refuse a bad name / a bad crop (INVALID_ARG) before anything; no card
   or `orb_sd_usb_owned()` → INVALID_STATE; take the crops lock; read `cache/crops.json` with step 1's
   piece reader (absent or refused = empty table); a table of `ORB_GAL_MAX_FILES` PSRAM entries (one
   `heap_caps_malloc`); `gal_crops_put` (-1 on an insert at cap → INVALID_SIZE; on a bad crop/name
   it cannot happen past the first check); clearing a name with no row → ESP_OK, nothing written;
   `gal_crops_emit` into one PSRAM buffer of `ORB_GAL_CROPS_MAX`; write `up/crops.json.tmp`
   (`open` under one hold, `write` ≤ 32768 bytes per hold with `orb_sd_note_write()` before each,
   `close` + `unlink(target)` + `rename(tmp, target)` in one final hold; any failure closes and
   unlinks the temp and leaves `crops.json` as it was → ESP_FAIL); free everything; give the lock.
   The worker sees the new file at its next pass (it reloads every pass).
5. **`orb_photo_crops_load`**: the card checks, the crops lock with `wait_ms`, the same load the
   worker does (exact allocation), the lock given; -1 with `*out = NULL` on any refusal; 0 with
   `*out = NULL` for no rows.
6. **The hush**: under `gal_ix_m`: `gal_hush_on` (bool), `gal_hush_all` (bool), `gal_hush_name`
   (`EXT_RAM_BSS_ATTR char[ORB_GAL_NAME_MAX]`), `gal_hush_until_us` (int64, `esp_timer_get_time()`),
   `gal_in_pass` (bool), `gal_conv_name` (`EXT_RAM_BSS_ATTR char[ORB_GAL_NAME_MAX]`, "" when no
   conversion runs). A hush is live while `gal_hush_on && now < gal_hush_until_us`.
   - `gal_pass` wrapper: under `ix_lock`, a live hush-all → `ix_unlock`, return false (the existing
     re-queue and 3 s park); else `gal_in_pass = true`; `ix_unlock`; run the pass body; `ix_lock`,
     `gal_in_pass = false`, `ix_unlock` on every return path.
   - The row loop in the pass, and `gal_pass_one`: before each conversion, under `ix_lock`: a live
     hush-all → stop converting (break); a live hush of that name → skip that row; else copy the
     name into `gal_conv_name`. After the conversion, under `ix_lock`, `gal_conv_name[0] = 0`.
   - `gal_conv_abort` (`volatile bool`): set under `ix_lock` by `orb_photo_quiesce` when the hush it
     sets covers the conversion running (`gal_conv_name` equals the name, or the hush is all and a
     name is converting), and by the row loop when it starts a conversion under a live hush that
     covers it (cannot happen if the skip above works, but the flag is the reader's only source);
     cleared under `ix_lock` when the conversion ends.
   - `pb_in`, before each piece read: `pb_hushed()` true → `b->res->err = GAL_R_READ`, return the
     count so far (tjpgd then fails the decode; G1's verdict for READ retries without blaming the
     file). `pb_hushed()` reads `gal_conv_abort` lock-free (one aligned volatile bool, written only
     under `ix_lock`); in the `ORB_PHOTO_HOST_TEST` build it reads a fixture global `orb_fx_hush`
     (int) the suite sets.
   - `orb_photo_quiesce(name, wait_ms)`: bad name → INVALID_ARG; under `ix_lock` set the hush (all
     for NULL, else the name), `gal_hush_until_us = now + ORB_GAL_HUSH_MS * 1000`; then poll every
     `vTaskDelay(pdMS_TO_TICKS(20))` under `ix_lock`: let go when (all) `!gal_in_pass`, (name)
     `strcmp(gal_conv_name, name) != 0`; ESP_OK on let go, ESP_ERR_TIMEOUT after wait_ms (hush kept).
     Not started (`!started()`) → ESP_OK at once (no worker holds anything).
   - `orb_photo_resume()`: under `ix_lock`, `gal_hush_on = false`.
7. **The request slot**: in `gal_worker`, a `GAL_JOB_ONE`'s name is copied to a local
   `char name[ORB_GAL_NAME_MAX]` and its slot freed (`gal_pending_state[slot] = 0`) **before**
   `gal_pass(name)` runs; when the gate refuses, the job is re-posted through `gal_slot_take(name)`
   + a new `GAL_JOB_ONE` (a full table or queue drops it with the existing debug line: the 600 s
   re-walk is the backstop). So a `orb_photo_request()` that arrives while that name converts queues
   a fresh job that renders the new crop.
8. No new internal RAM: no new non-`EXT_RAM_BSS_ATTR` static array or struct; scalars (bool,
   int64) only. No `xSemaphoreCreate*`, no new task, no NVS/flash call.

## Behaviour and edge cases

- `orb_photo_quiesce(NULL, 0)` with no pass running → ESP_OK; with one running → ESP_ERR_TIMEOUT
  at once.
- A hush that is never resumed lapses after 15 s: the next pass runs.
- A quiesce for "b.jpg" does not stop a conversion of "a.jpg"; a quiesce for NULL stops it at its
  next piece.
- `crop_save` with the card pulled mid-write: the temp is unlinked when the card allows, crops.json
  is the old one, ESP_FAIL.

## Acceptance criteria

1. `python3 tools/host_photo_test.py` → `0 failed`, including new checks: the engine fixture with
   `orb_fx_hush = 1` set before the first piece fails the conversion with `err == GAL_R_READ`, writes
   nothing (no `.disc`, `.th`, `.jpg`, no stray `.tmp` in the fixture's cache) and holds no lock at
   return; with `orb_fx_hush` set after N pieces it stops within one piece; with it 0 the existing
   engine checks are unchanged.
2. New lints in the suite, each with a mutant that trips it: every read or write of `gal_hush_on`,
   `gal_hush_all`, `gal_hush_until_us`, `gal_in_pass`, `gal_conv_name`, `gal_crops_busy`, and every write of
   `gal_conv_abort`, in `orb_photo.c` sits between an `ix_lock()` and its `ix_unlock()` (definitions excepted);
   `gal_crops_take` is never called between a `card_hold()`/`orb_sd_lock()` and its release;
   `orb_photo_crop_save`'s write loop writes at most 32768 bytes per hold; `gal_hush_name` and
   `gal_conv_name` are declared `EXT_RAM_BSS_ATTR`; `gal_worker` frees the slot before it calls
   `gal_pass(` (a text order check).
3. `python3 tools/host_photo_test.py --mutations` → `mutants caught N/N`, no `MISSED`, with mutants
   for: the reader's hush check removed; the hush's READ verdict changed to TRUNC; the lapse ignored;
   `gal_in_pass` cleared before the pass body; the slot freed after the pass; the crops lock not taken
   in `crop_save`; the 32768 piece doubled.
4. `grep -c 'xSemaphoreCreate' main/gallery/orb_photo.c` → the same count as on the step's base.
5. The gate of design §9.

## Out of scope

- No routes, no `orb_net.c`, no change to `orb_photo_fmt.[ch]` (step 1 owns it), to the merge, the
  index format or the engine's decode/encode.
- Do not modify: `main/net/`, `main/sd/`, `main/main.c`, `main/app/`, `docs/gallery-plan.md`.

## Notes

- `vTaskDelay` inside `orb_photo_quiesce` runs on the caller's task (the httpd task); never call it
  with the card lock held, and never hold `gal_ix_m` across it.
- The hush state needs no new mutex: `gal_ix_m` is a FreeRTOS mutex already. `pb_in` must not take
  `gal_ix_m` per piece (G2 may call `orb_photo_rows` from the LVGL task under that mutex); it reads
  `gal_conv_abort` alone, lock-free, which is why that one flag is written only under the mutex and
  read nowhere else.
