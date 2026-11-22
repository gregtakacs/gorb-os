# crops.json format 2: a table the worker and the routes share

## Goal

Slice gal3 step 1 of `docs/specs/gal3-design.md` (§1, §3): move crops.json to format 2 so a crop
for a photo name over 31 bytes can be found at all, parse it once into a sorted table instead of
once per row, add the writer's pure half (put, emit, the strict domain), and make the worker read
its card files in 32 KB pieces (plan ruling 15). The routes (later steps) build on these
functions; nothing here touches HTTP.

## Read first

- `docs/specs/gal3-design.md` §0, §1, §3 — the format byte for byte, the reader's and the strict
  rules, the API verbatim. That section is this step's contract.
- `docs/gallery-plan.md` §2.5 (a crop is numbers), §0.2 rulings 15, 19, §0.3 ruling 20.
- `main/gallery/orb_photo_fmt.h` / `.c` — `gal_crop_t`, `gal_photo_name_ok`, `gal_crop_json_find`
  (lines ~500-570: the clamps you keep), the file's style.
- `main/app/orb_json.h` — the tokenizer (`ORB_JSON_KEY_MAX` 31, `ORB_JSON_STR_MAX` 95,
  `str_trunc`, `orb_json_skip`).
- `main/gallery/orb_photo.c` — `gal_read_file` (~1441), `gal_crop_echo` (~1609), `gal_pass` (~1906:
  where crops are freed each pass), `GAL_CROPS_MAX` (~1243), the `card_hold`/`card_release` pair.
- `tools/host_photo_test.py` — `ck_crops` (~1391), the C driver's `cropjson` command (~406),
  `MUTATIONS` (~2988), `lint_locks` (~1794: every card call in `orb_photo.c` inside a hold, no loop
  header inside a hold), `build_engine`.

## Files owned

- modify: `main/gallery/orb_photo_fmt.h` — the format-2 API of design §3, verbatim.
- modify: `main/gallery/orb_photo_fmt.c` — the parser, lookup, strict check, put, emit; `gal_crop_json_find` on format 2.
- modify: `main/gallery/orb_photo.c` — `gal_read_file` in pieces; the per-pass crops table; `GAL_CROPS_MAX` replaced by `ORB_GAL_CROPS_MAX`.
- modify: `tools/host_photo_test.py` — `ck_crops` moved to format 2 and extended; new driver commands; new mutants.

## Contract

1. Design §3's API and constants, verbatim names and signatures, in `orb_photo_fmt.h`.
2. The canonical document exactly as design §3 shows (`{"v":2,"crops":[\n` … rows joined `,\n` …
   `\n]}\n`, empty = `{"v":2,"crops":[\n]}\n`), member order `name,size,cx,cy,zoom,rot`, floats
   `%.9g` of the `float` widened to double, `size` as `PRIu32`.
3. `gal_crops_parse` sorts with a stable order on `strcmp` (insertion sort or qsort over an index is
   fine; ≤ 2048 rows) and drops later duplicates of a name **before** sorting decides anything, so
   the row kept is the first in file order.
4. `gal_crop_json_find` answers exactly what `gal_crops_parse` + `gal_crops_lookup` + the `size`
   identity check answer, for every document (it may be implemented as a scan; it must not
   allocate).
5. The worker (`orb_photo.c`): `gal_read_file` opens and `fstat`s under one hold, then reads in
   pieces of at most 32768 bytes with one `card_hold()`/`card_release()` per piece and a
   `taskYIELD()` between pieces, then closes under its own hold; a short read or a size that moved
   is a refusal (NULL). The cap for crops.json is `ORB_GAL_CROPS_MAX`. `gal_crop_echo` loads the
   table once per pass (count, an exact `heap_caps_malloc(n * sizeof, MALLOC_CAP_SPIRAM |
   MALLOC_CAP_8BIT)`, parse, free the document at once; a refused or absent file = an empty table,
   logged once per pass at most), then answers per row by `gal_crops_lookup` + the size identity.
   The table is freed where `gal_crops` is freed today (pass start, mount change, `orb_photo_free`).
   No internal RAM: no new non-`EXT_RAM_BSS_ATTR` static buffer.

## Behaviour and edge cases

- Format 1 (G1's `{"IMG.jpg": {...}}`) answers no crops, as does `{"v":1,…}`, `{"v":"2",…}`, a
  missing `crops`, `crops` that is not an array.
- A row whose `name` is cut (`str_trunc`), refused by `gal_photo_name_ok` (a trailing space, a `/`,
  56 bytes) or not a string is skipped; the rest of the document still counts.
- A document cut at any byte length short of its end answers -1 / no crops (truncation is never a
  half-table).
- `gal_crops_put`: replace keeps the count, insert grows it by one at the sorted place, remove of a
  name with no row answers n unchanged; -1 for a bad name, a crop `gal_crop_ok` refuses, or an insert
  at n == cap.
- `gal_crops_emit` with cap one byte short of the length answers 0.
- `gal_crop_ok` refuses NaN, ±inf, `cx` -0.0001 / 1.0001, `zoom` 0.9999 / 16.0001, `rot` 4 / -1,
  `size` 0, `auto_crop` true.

## Acceptance criteria

1. `python3 tools/host_photo_test.py` → ends `0 failed`, and its output names these checks (each a
   `check(...)` that a mutant can bite):
   - the design §3 example document parses to two rows, and the 35-byte PORTRAIT name is found
     (the case G1 could not find);
   - emit(parse(doc)) is byte-identical to the canonical form of doc, and parse(emit(t)) == t for a
     table of 300 random rows (random legal names 1..55 bytes, random floats in the domain): every
     float bit-identical after the round trip;
   - the worst-case row (55-byte name, size 4294967295, the three longest `%.9g` floats in the
     domain) fits `ORB_GAL_CROP_ROW_MAX`, and a full 2048-row emit fits `ORB_GAL_CROPS_MAX`;
   - first-wins duplicates, unsorted input sorted, every reader refusal of the Behaviour list, the
     G1 clamps (zoom 0 → 1, zoom 99 → 16, cx -1 → 0, rot 5 → 1, rot -1 → 3), the size identity
     (`size` mismatch → no crop; `out->size` 0 → any);
   - truncation at every byte length of a 3-row document → -1;
   - `gal_crop_json_find` agrees with parse+lookup on every fixture above (one check per fixture);
   - put: replace / insert at the front, middle, end / remove / remove-missing / full table / bad
     name / bad crop; emit with a short cap → 0.
2. `python3 tools/host_photo_test.py --mutations` → `mutants caught N/N`, no `MISSED` line, with at
   least 12 new mutants on the new code (first-wins dropped, sort order flipped, the `v` check
   removed, `str_trunc` ignored, the name rule skipped, a clamp dropped, `%.9g` → `%.6g`, a bound in
   `gal_crop_ok` loosened, put's full-table check removed, emit's cap check off by one, the
   piece size 32768 → 65536 in `gal_read_file` caught by a lint, a hold spanning two pieces caught
   by `lint_locks`).
3. `grep -n 'GAL_CROPS_MAX' main/gallery/orb_photo.c` → no line that is not `ORB_GAL_CROPS_MAX`.
4. The gate of design §9 (both IDF builds `Project build complete`, `make check-host
   PYTHON=/usr/bin/python3` passes, `dependencies.lock` restored).

## Out of scope

- No writer on the device (no `orb_photo_crop_save`: step 2), no routes, no lock other than the card
  lock, no change to index.bin's format or to the merge.
- Do not modify: `main/app/orb_json.[ch]` (its key cap is the OS's), `main/net/`, `main/sd/`,
  `main/main.c`, `docs/gallery-plan.md`.

## Notes

- `orb_json` already refuses a number over 39 characters; a value like `1e999` reads as inf and is
  then clamped by the reader (cx → 1, zoom → 16) exactly as G1 did. Only `gal_crop_ok` refuses it.
- Keep G1's comment voice: short sentences saying why, naming the design section.
- The engine fixture (`build_engine`, `-DORB_PHOTO_HOST_TEST`) compiles `orb_photo.c`'s first half;
  the worker half sits after `#ifndef ORB_PHOTO_HOST_TEST` and is only built by `idf.py`. Keep the
  new worker code in that half; `lint_locks` reads it textually.
