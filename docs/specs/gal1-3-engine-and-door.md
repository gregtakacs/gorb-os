# The engine: the bench becomes the shipped conversion, and the door measures it

## Goal

Slice gal1 step 3 of `docs/specs/gal1-design.md` §2, §5 and §9: move the G0 bench out of
`main/net/orb_net.c` and into the device module `main/gallery/orb_photo.c`, generalised to the
plan's §2.2 path — a saved crop's rect instead of only the centre square, the composed
orientation map, the (b) header, the in-place disc cut on the way to the writer, (c) encoded
only when missing and only by §4 item 6's width rule. The debug door `card_bench?op=jpeg`
keeps its URI, its parameters and every JSON field, but drives the shipped engine, so the
bench measures the code the dial will run. No task yet — the door is the only caller until
step 4; nothing on the boot ladder changes.

## Read first

- `docs/specs/gal1-design.md` §2 (what moves and what stays in `orb_net.c`), §5 (the conversion
  order, verbatim behaviours), §7 (the buffer sizes), §9 (the door contract).
- `main/net/orb_net.c` lines 5581-5985 — the block this step lifts: the wrap pair and
  `s_jpeg_internal`, `jb_t`, `jb_enc_strip`, `jb_in`, `jb_out`, `jb_flush`, `jb_put`,
  `jb_write`, `jb_bench`; and line 5987's `h_debug_card_bench` which stays (its `op=jpeg`
  arm is what gets rewritten).
- `main/CMakeLists.txt` — the two `-Wl,--wrap=jpeg_calloc_*` lines (they stay), `SRCS`,
  `INCLUDE_DIRS`, and the requires list: `esp_jpeg_enc.h` compiles in `orb_net.c` today with
  **no** `REQUIRES`/`PRIV_REQUIRES` entry — `main/idf_component.yml` names
  `espressif/esp_new_jpeg` and the component manager wires it. Do not add a requires line.
- `main/gallery/orb_photo_fmt.h` (step 2) — every geometry/format call the engine makes.
- `main/display/display.h` lines ~280-292 — `display_tile_lend`/`display_tile_return`/
  `display_frames`, the read-only use ruling 15 allows.
- `main/sd/orb_sd.h` (locks, mount), `main/sd/orb_files.h` (path builder — used here directly,
  registration is step 4).

## Files owned

- create: `main/gallery/orb_photo.h` — the engine and door API of the Contract (`orb_photo_row_t`
  and the state enums may be typedef-forwarded from the fmt header; the row struct and
  `orb_photo_bench_opts` are declared here).
- create: `main/gallery/orb_photo.c` — the engine, the writer, the bench entry, the wrap pair.
- modify: `main/net/orb_net.c` — delete the lifted block; `op=jpeg` calls the module; the two
  includes and `heap_caps` friends for the deleted code go with it.
- modify: `main/CMakeLists.txt` — `SRCS` gains `"gallery/orb_photo.c"`. Nothing else:
  `espressif/esp_new_jpeg` arrives through `main/idf_component.yml` and the component manager
  wires the requirement itself — today's `orb_net.c` compiles `esp_jpeg_enc.h` with no
  `PRIV_REQUIRES` line, and the new file inherits that fact. The two `--wrap` linker lines do
  not move (they name symbols, not files).
- modify: `tools/host_photo_test.py` — the two text lints of design §10's last paragraph.

## Contract

1. `orb_photo.c` owns, with the block: `#include "rom/tjpgd.h"`, `#include "esp_jpeg_enc.h"`,
   `s_jpeg_internal` and both `__wrap_jpeg_calloc_*` bodies (behaviour unchanged: PSRAM unless
   the door asked for `encmem=int`). The `--wrap` linker lines in CMake do not move.
2. The engine entry:
   `esp_err_t orb_photo_convert(const orb_photo_src *src, const gal_crop_t *crop, orb_photo_res *res)`
   where `orb_photo_src` is `{ const char *path; uint32_t size; const char key[13]; bool want_prev; }`
   and `orb_photo_res` carries the timings, geometry, `orient`, `scale`, the `JDR_*`/read
   error, the encoder's internal-RAM before/after pair, and yields. It runs §5's six steps on
   the caller's task; every allocation PSRAM; the tjpgd pool 4 KB; yields every ~20 ms inside
   the band put (the lifted callback's tail); the plane cut in place then the writer.
   `want_prev` is the caller's "no `<key>.jpg` yet" answer — step 4 asks the card, the door
   passes its `prev` parameter — and it gates the strip/encoder buffers and ≤ 1024 rule
   through `gal_preview_geom`.
3. The writer is the bench's `jb_write` shape unchanged (`.tmp`, 32 KB pieces under the lock
   per piece, `unlink`+`rename` in one final hold, no tile); three targets, named by the key
   and nothing else: `<key>.disc` (header then cut rows), `<key>.th`, `<key>.jpg`. The door's
   `write=1` therefore lands exactly what the dial will read (design §9); the writer is static
   — no caller names a path.
4. `orb_photo_bench(const orb_photo_bench_opts *o, char *out, size_t outsz)` builds the JSON
   object with the same keys, order-independent, same units: `rc, bytes, w, h, orient, scale,
   side, prep_ms, decode_ms, read_in_decode_ms, yield_ms, yields, box_ms, thumb_ms, write_ms,
   wrote, total_ms, read_kb_s, pieces, tiled, chunk_kb, ws, psram_free_before, psram_used,
   psram_largest_now, fps`, plus the nested `prev` object with
   `open, err, w, h, q, blocks, bytes, enc_ms, internal_before, internal_after_open,
   largest_before, largest_after_open, internal_min`. `side` names the crop rect's side at
   the chosen scale (auto crops read exactly as G0's bench did). With `send=1`/`send=2` the
   caller gets the bytes via
   `typedef int (*orb_photo_sink)(const void *p, size_t n, void *arg)` in the opts: the door's
   sink is `httpd_resp_send` chunks, and `write=1` also lands the files at their key names.
5. `op=jpeg` in `h_debug_card_bench` parses `path/scale/chunk/tile/write/send/prev/q/ws/encmem`
   as today, keeps the `..` refusal and the mount check, and answers. `q_param` and the log
   line (`ESP_LOGI(TAG, "jpeg_bench %s: %s"...)`) stay in `orb_net.c` where they are cheap.
6. Host lints (in `host_photo_test.py`, reading shipped text — ruling 19's cheap half):
   no `tjpgd|esp_jpeg_enc|jpeg_enc_` token survives anywhere under `main/net/`; every
   `orb_sd_lock(` in `orb_photo.c` has its `orb_sd_unlock(` within 20 lines and no loop header
   opens between them except the writer's own piece loop, whose body's first statement is the
   read or write the lock covers; and no `orb_sd_unlock` appears before a `write(`/`open(`
   pair in a way that leaves a write outside a hold (the text reads as the two functions of
   Contract 3, one for read one for write).

## Behaviour and edge cases

- A card pulled mid-decode: the input callback's `read` answers ≤ 0 under the lock, `b.err`
  latches, the callback returns short, `jd_decomp` answers `JDR_INP`; `orb_photo_convert`
  classifies through `gal_classify`, the fd closes under its own hold (the bench's `goto done`
  shape kept), no rename happened, the previous copy still stands.
- `write=0` still decodes and measures without touching the card's cache, and the door's
  `wrote:false` answer keeps its meaning.
- A photo whose frame at the chosen scale cannot feed a legal preview width (`gal_preview_geom`
  false): the encode is skipped, `prev.open` stays 0, the run succeeds.
- The enc open/close pair brackets every failure path (the bench's `done:` label covered it;
  the engine keeps one exit trail).
- The engine reads through a lent tile only when `tile` is set (door parameter; the worker of
  step 4 sets it true, and reads are allowed to lend — ruling 15), and the write path never
  touches `display_tile_lend` at all (a missed mutant of this is a lint failure, Contract 6).
- `orb_net.c` after the move must not mention tjpgd, the encoder, or the disc.

## Acceptance criteria

1. `python3 tools/host_photo_test.py` → `0 failed` (the step's lints added, old cases green).
2. `python3 tools/host_photo_test.py --mutations` → `mutants caught N/N`, no MISSED, rc 0
   (new mutants: the lint anchors themselves, and deleting the tile-return line in the read
   path is caught by the lock lint).
3. `make check-host` → green after CI's `idf.py build`, as design §11 orders.
4. The scratch firmware build of design §11 → "Project build complete"; then
   `git checkout -- dependencies.lock` if touched.
5. `grep -rn 'tjpgd\|jpeg_enc' main/net | wc -l` → 0; `grep -c 'rom/tjpgd.h' main/gallery/orb_photo.c` → 1.

## Out of scope

- The task, the queue, the walk, the index, `main.c`, `orb_files_register` — step 4 owns them.
- No route other than the debug door; no `apps/gallery` (G4).
- Do not modify: the other `card_bench` ops (`write|read|idle`), `sdkconfig.defaults`,
  `main/sd/*`, the G0 bench's measurement semantics (timings measured the same way, same
  clock, `display_frames()` around the run).

## Notes

- Lift first, generalise second: the step's first commit-shaped change is the move with the
  crop rect parameter threaded through and the auto crop still the only caller — the diff of
  the move should be reviewable as a move. The band already takes its rect from step 2's
  `gal_band_*`, so the engine's callback is short.
- The httpd task stack is 8 KB and the bench fitted on it; the engine adds nothing to any
  caller's stack beyond what it ran with (the `out[1152]` PSRAM buffer in `orb_net.c` becomes
  the door's own static in the module or a caller-owned buffer — design keeps the door small:
  the module formats, the door sends).


## Orchestrator's amendment (binding)

- (c) is encoded at **quality 75** by default; the engine takes the quality as a parameter
  (the door's `q=` keeps working), and reports an overflow of the 256 KB output buffer as its
  own result (not a failure of (b)), so step 4 can re-convert that file once at quality 60.
