# The gallery's routes name a photo the way the card spells it

## Goal

FAT looks names up without regard to case (and answers 8.3 short-name aliases such as
`IMG_12~1.JPG` too), but the gallery keys everything by the exact bytes of the name:
`gal_key(name, size)`, the index's `gal_find_name`, crops.json rows, the hush. So a route asked
for `IMG_1.JPG` when the card holds `img_1.jpg` opens the right file but computes the wrong key:
- delete removes the original, then unlinks the cache files of a key that does not exist (the
  real `.disc`/`.prev`/crop stay orphaned until a prune);
- crop writes a crops.json row the list never matches, and `orb_photo_request` queues a second
  index row for the same file;
- preview/cropjpg look up the wrong key and answer 404 although the photo is there.
The card can never hold two names that differ only in case (FAT refuses), and the index's
spelling comes from the directory walk, so it is always the card's own. Owner ruling
(2026-11-18): resolve every incoming name of an existing photo to the index's spelling at the
route's door, and use only that spelling from there on.

## Read first

- `main/gallery/orb_photo_http.c`: `gal_name()` and its six callers (preview, cropjpg, orig,
  add, crop, delete).
- `main/gallery/orb_photo.c`: `orb_photo_row_by_name()` (the index lookup under the index
  mutex) and `gal_find_name()`; `main/gallery/orb_photo.h`.
- `tools/host_photo_http_test.py` (its fake index and the route cases) and
  `tools/host_photo_test.py` (how `orb_photo.c`'s index functions are exercised).
- Ruling 20 in `docs/gallery-plan.md` (what a photo name is).

## Files owned

`main/gallery/orb_photo.c`, `main/gallery/orb_photo.h`, `main/gallery/orb_photo_http.c`,
`tools/host_photo_test.py`, `tools/host_photo_http_test.py`. Nothing else.

## Contract

1. `orb_photo.h`: `bool orb_photo_canon_name(const char *name, char out[ORB_GAL_NAME_MAX]);` —
   under the index mutex, never the card, never a wait: if an index row's name equals `name`
   ignoring ASCII case (bytes `A-Z`/`a-z` fold; every other byte, including UTF-8 sequences,
   compares exactly), copy that row's name into `out` and answer true; otherwise copy `name`
   unchanged and answer false. An exact match wins over a folded one (there can be at most one
   row per FAT name, but the function must not depend on it). Before the first pass, or with no
   worker, it answers false with `name` copied.
2. `orb_photo_http.c`: the five routes that name an EXISTING photo — preview, cropjpg, orig,
   crop, delete — pass the validated name through `orb_photo_canon_name` right after
   `gal_name()` succeeds, and use only the canonical spelling afterwards: for the path they
   open or unlink, the key, the index and crops lookups, the hush, and the name in the JSON
   they answer. A false answer (no row) changes nothing: the route proceeds with the name as
   given, exactly as today (a photo copied by USB and not yet walked still deletes; its 404s
   still invalidate). `add` is NOT canonicalised: it names a new file, and its existing
   `stat` check (case-insensitive on FAT) already answers 409 for a name the card holds in
   another case — add a check that proves it in the fixture.
3. No change to the name rule, the key derivation, the index format or crops.json format.

## Behaviour and edge cases (each a named check)

- delete `IMG_1.JPG` with the row `img_1.jpg`: the unlinks are `img_1.jpg`'s path and
  `img_1.jpg`'s key's cache files, the crop row cleared is `img_1.jpg`'s, the answer names
  `img_1.jpg`.
- crop on the folded name writes the row under `img_1.jpg` and requests `img_1.jpg`; no second
  index row appears.
- preview / cropjpg / orig on the folded name serve `img_1.jpg`'s files.
- exact-case requests behave byte for byte as before (the existing cases pass unchanged).
- a name with no row (folded or not) proceeds as given.
- non-ASCII: `Été.jpg` vs `été.jpg` is NOT folded (documented limit: FatFs folds them, so such a
  request reaches the file under its given spelling, exactly as today).
- add `IMG_1.JPG` while the card holds `img_1.jpg` answers 409.
- mutants: fold removed (exact compare only); fold applied to non-ASCII bytes; a route that
  canonicalises but still uses the raw name for the key; add canonicalised.

## Acceptance criteria

- `python3 tools/host_photo_http_test.py` and `python3 tools/host_photo_test.py` end with 0
  failed; both `--mutations` passes catch every mutant (none MISSED).
- `make check-sandbox` passes; the firmware builds from `sdkconfig.defaults`;
  `dependencies.lock` is untouched.

## Out of scope

Full Unicode case folding; 8.3 aliases beyond what the index lookup gives (an alias has no row,
so it proceeds as given, as today); the worker's walk; any new route.
