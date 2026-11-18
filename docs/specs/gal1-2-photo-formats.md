# The photo formats, pure: keys, headers, geometry, index, merge

## Goal

Slice gal1 step 2 of `docs/specs/gal1-design.md` §4, §5 and §10: `main/gallery/orb_photo_fmt.c`
— the pure half of the worker, compiled as-is by gcc the way `main/net/orb_geo.c` is — and its
host suite `tools/host_photo_test.py`. Every number the card carries and every decision the
conversion takes that can be taken without a card lives here, pinned by checks and mutants
(ruling 19): the key, the EXIF and marker sniff, the failure classification, the crop geometry
and scale choice, the preview geometry, the (b) header, the `index.bin` codec, the crops.json
finder, the band accumulator with its orientation map and in-place disc cut, and the walk/
index merge. No task, no I/O: the device half (steps 3-4) calls these and nothing else decides.

## Read first

- `docs/specs/gal1-design.md` §4 (every layout verbatim — this step implements them to the
  byte), §5 (the band, the maps, the classification in the order the engine needs them).
- `docs/gallery-plan.md` §2.1 (the files), §2.2 (the walk/convert order, "What it cannot
  read"), §2.5 (the crop numbers and the size identity check), §4 (what was measured).
- `main/net/orb_net.c` lines 5676-5773 — `jb_orient` (the EXIF parser to generalise: same
  bounds discipline, now all of IFD0's tags walked with every offset bounded), `jb_put`,
  `jb_flush` (the band's flush, lifted to take its crop rect and map from here).
- `main/art/orb_disc.h` — the span rule `orb_disc_span`; include it, never reimplement it.
- `main/app/orb_json.h`/`.c` — the streaming tokenizer the crops finder uses (link it in the
  driver; do not fork a second parser).
- `tools/host_disc_test.py`, `tools/host_geo_test.py`, `tools/host_files_test.py` — the suite
  pattern: verbatim compile, loud lift failures, a MUTATIONS list, the exact
  `mutants caught N/N` line (this suite prints it, and any surviving mutant prints MISSED and
  the suite exits non-zero).
- `/opt/esp/esp-idf/components/esp_rom/include/esp32s3/rom/tjpgd.h` — the `JDR_*` enum the
  classifier maps (0..8; FMT2 "right format but not supported", FMT3 "not supported standard").

## Files owned

- create: `main/gallery/orb_photo_fmt.h` — the types, enums, limits and prototypes of the
  Contract; includes only `stdint/stdbool/stddef`.
- create: `main/gallery/orb_photo_fmt.c` — the implementations, plus the small crc32 and FNV
  it owns; no IDF includes.
- create: `tools/host_photo_test.py` — the suite.
- modify: `main/CMakeLists.txt` — `"gallery/orb_photo_fmt.c"` into `SRCS`, `"gallery"` into
  `INCLUDE_DIRS` (the file compiles into the firmware from this step, called by nothing yet).

## Contract

`ORB_GAL_KEY_HEX 12`, `ORB_GAL_MAX_FILES 2048`, and the enums of design §4 (`gal_status_t`,
`gal_reason_t`) with the numbers written there. Function names are fixed; the implementer owns
the private parts:

1. `void gal_key(const char *name, uint32_t size, char key[13])` — 12 lowercase hex of the low
   48 bits of FNV-1a 64 over `name`, a NUL, then `size` in decimal. The 64-bit FNV lives here
   (`gal_fnv1a64`); the host pins vectors against python.
2. `int gal_exif_orient(const uint8_t *p, size_t n)` — the bench's parser generalised: SOI at
   0, walk segments, stop at SOS (0xDA); in APP1 with the `Exif\0\0` header read the TIFF
   byte-order flag, the IFD0 offset, the entry count, and scan tag 0x0112 — every read bounded
   against the buffer actually passed; answers 1..8, and 1 for absent, unreadable, out of
   range (never 0, never >8).
3. `int gal_jpeg_markers(const uint8_t *p, size_t n, unsigned *flags)` — one segment walk
   reused by the classifier: sets `GAL_M_PROGRESSIVE` (SOF2 0xC2), `GAL_M_UNSUPPORTED`
   (0xC9..0xCB), `GAL_M_BASELINE` (0xC0/0xC1), `GAL_M_SOS`; a scan that runs off the buffer
   answers what it saw, flags for what it did not reach stay clear, and the caller lets tjpgd
   finish the verdict.
4. `gal_reason_t gal_classify(int jd_rc, const uint8_t *head, size_t n)` — the table of design
   §5.2: no SOI (or a PNG `89 50 4E 47`, or `ftyp` at 4 with an HEIC/HEIF/M4A brand at 8) →
   `NOT_JPEG`; marker flags → `PROGRESSIVE` / `UNSUPPORTED_JPEG`; else `JDR_OK`→`NONE`,
   `JDR_FMT2`/`JDR_FMT3`→`UNSUPPORTED_JPEG`, `JDR_INP`/`JDR_FMT1`→`TRUNC`,
   `JDR_MEM1`/`JDR_MEM2`/`JDR_PAR`/`JDR_INTR`→`READ`. Host-pinned entry by entry.
5. `bool gal_crop_rect(const gal_crop_t *c, uint32_t w, uint32_t h, gal_rect_t *out)` — the
   §5.3 geometry: side = short side / zoom in the EXIF-rotated space, centred at (cx, cy),
   clamped by **sliding** fully inside the frame (the square never shrinks, so zoom does not
   lie); the answer in source (unrotated) pixels, so orientations 6/8 swap the axes;
   and `int gal_scale_for(uint32_t rw, uint32_t rh)` — the largest scale 0..3 with both axes
   ≥ 466 after the shift, −1 when even scale 0 misses (the caller records `TOO_SMALL`).
   §2.2's example: a 4000×3000 auto crop answers scale 2; §2.5's: the same photo at zoom 3
   answers scale 1.
6. `bool gal_preview_geom(uint32_t fw, uint32_t fh, gal_prev_t *out)` — the §5.5 rule: fit the
   long side to ≤ 1024, floor the width down to a multiple of 16 (never below 16 — a frame
   narrower than that refuses (c): it could not hold a 466 crop anyway), the height scaled by
   the same ratio rounded up to whole rows; `out->strip_bytes = width * 16 * 3`; false when
   the encoder would open at an odd width. The strip's box-average (gather 16 RGB888 rows at
   decode scale into target-width rows) is
   `void gal_prev_strip_fit(const uint8_t *src, int sw, int rows, uint8_t *dst, int dw, int dh)`
   — pure pointer arithmetic over the caller's buffers, pinned against a python ramp.
7. Header: `void gal_disc_hdr_pack(uint8_t h[48], const gal_hdr_fields *f)` /
   `bool gal_disc_hdr_parse(const uint8_t h[48], gal_hdr_fields *f)` (crc, magic, version,
   side, payload == 343736, orientation range) and
   `bool gal_disc_stale(const uint8_t h[48], uint32_t size, const gal_crop_t *crop)` — design
   §4's staleness verdict, floats compared bit for bit through the pack, so a save that
   round-trips identically does not force a re-render.
8. Index: `size_t gal_index_pack(const gal_index_t *ix, uint8_t *buf, size_t cap)` /
   `bool gal_index_unpack(const uint8_t *buf, size_t len, gal_index_t *ix, uint32_t cap)` —
   design §4's layout with every bound (magic, version, count, record bytes, crc, and
   `orb_sd_name_ok` on every name — lift that validator the way `host_sd_test.py` lifts it);
   a refused load answers false with the caller's struct untouched.
9. `bool gal_crop_json_find(const char *buf, size_t len, const char *name, gal_crop_t *out)` —
   the crops.json finder over the whole file text through `orb_json`'s tokenizer: §2.5's row,
   `zoom` clamped 1..16, `cx`/`cy` clamped 0..1, `rot` mod 4, `size` mismatch → auto (answers
   false), malformed anywhere → false with `out` untouched.
10. Merge: `bool gal_merge(gal_index_t *ix, const gal_walk_t *walk, gal_prune_t *prune)` —
    design §4's five transitions in walk order, deterministic (two live names with one key:
    the older READY row loses and the survivor is queued to re-render), filling `prune` with
    the keys no live row names (bounded, capped by `ORB_GAL_MAX_FILES`).
11. Band: `void gal_band_init(gal_band *b, int orient, int rot, const gal_rect_t *r, int
    scale, uint16_t plane[ORB_DISC_SIDE * ORB_DISC_SIDE])`,
    `int gal_band_put(gal_band *b, const uint8_t *rgb888, int x0, int y0, int x1, int y1)`
    (the lifted `jb_out` body with int edges instead of `JRECT`, no yields — the engine yields
    around it), `void gal_band_flush(gal_band *b, int upto)` (the lifted `jb_flush`), and
    `bool gal_orient_map(int orient, int rot, int m, int dx, int dy, int *x, int *y)` — the
    composed pixel map, table-driven, all 32 pairs pinned against a python reference.
    `size_t gal_disc_cut(uint16_t plane[...])` — the in-place forward compaction to the disc
    (the row's span memmoved to a cursor that never passes its source; the comment writes the
    proof, the suite checks the bytes against a from-scratch pack).

## Behaviour and edge cases

The list design §10 pins; beyond it: `gal_key` is stable across processes (no seed) and
case-sensitive as the card's listing is — two names differing in case are two rows, both
stay, the merge does not de-duplicate them. `gal_index_unpack` on a truncated file, an
all-`0xFF` file, and a 2048-record file whose header says 79 record bytes all answer false.
`gal_merge` with an empty walk and a full index prunes every key. A band fed blocks entirely
outside the crop accumulates nothing and flushes black rows (the plane starts zeroed — the
engine's job, the suite checks the band does not write outside the plane on out-of-range
rects). `gal_scale_for(466, 466)` → 0; `gal_scale_for(931, 931)` → 0 (931 >> 1 is 465, so the next
decimation would miss 466). `gal_preview_geom` pins, from §4 item 6's own frames: 1008×672 (a 4032-wide original
at 1/4) stays 1008×672 — already a multiple of 16 inside the cap; 931×1397 (the 1863-wide
original at 1/2, the one that made the 409 KB preview when encoded whole) fits to width
**672** × height 1024 — the ratio 1024/1397 floored to 16; and the preview's size can no
longer surprise anyone because the long side is capped, so the suite pins the geometry, not a
file size.

## Acceptance criteria

1. `python3 tools/host_photo_test.py` → prints its checks, ends `0 failed`.
2. `python3 tools/host_photo_test.py --mutations` → `mutants caught N/N` with N ≥ 12, no
   `MISSED`, rc 0. The mutants include: the index crc dropped from the load path, the merge's
   key compare using the name alone, `gal_scale_for` off by one, the floor-to-16 removed, the
   EXIF `ifd + 2 > tn` bound deleted, the flush's `src_end` rounding flipped, the disc cut run
   backwards, and the header size check removed.
3. `make check-host` → green, run after CI's `idf.py build` into the ignored `build/` as
   design §11 and the chain's verify order it (the new suite joins its glob automatically).
4. The scratch firmware build of design §11 → "Project build complete" (the new file compiles
   into the image although nothing calls it yet), then restore the lock file.

## Out of scope

- No task, no card I/O, no door change, no `main/main.c`, no `orb_files` registration — step 4.
- Do not modify: `main/net/orb_net.c`, `main/sd/*`, the existing host suites,
  `sdkconfig.defaults`, `main/CMakeLists.txt` beyond the two lines named in Files owned.

## Notes

- Compile the driver the way `host_geo_test.py` compiles its C: one gcc call, `-Werror`, the
  fmt `.c` plus `main/app/orb_json.c` plus the driver; include dirs `main/gallery`, `main/art`,
  `main/app`, `main/sd`. `-fsanitize=address` like the neighbours that can take it.
- Keep each public function's comment one to three lines naming the plan or design section it
  implements — the `orb_disc.h` / `orb_geo.c` habit.
- `orb_sd_name_ok`'s rule fits in 15 lines; if lifting it from `orb_sd.c` drags FatFs includes,
  copy the rule into the driver **with a source-lint** that the two texts agree, the way
  `host_files_test.py` reads shipped source.

