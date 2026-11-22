# photos-perm-1: the per-app photo tree, built from a slug (pure) and the dot-folder skip

## Goal

Slice **photos-perm** of `docs/app-platform-plan.md` §71 ("Photos by permission, one tree per
app"). This first step adds the one place in the firmware that turns an app's slug into its photo
folders on the card — `/sd/images/<slug>/`, `/sd/images/<slug>/.cache/`, `/sd/images/<slug>/.up/`
(§71 ruling 2) — as a pure C module with no ESP-IDF include, pinned by a new host suite with
mutants. It also makes the album walk treat the two engine folders `.cache` and `.up` as the
engine's own (silently skipped, never an album and never counted as a bad folder). Nothing calls
the builder yet; steps 2-5 wire it in. Path building is a security boundary: a hostile slug must
never produce a path outside `/sd/images/<slug>`.

## Read first

- `docs/app-platform-plan.md` §71 (the nine rulings — the contract of the whole slice), §69.
- `main/page/orb_page_rules.c:16` `orb_page_slug_ok()` and `main/page/orb_page_rules.h:21`
  `ORB_PAGE_SLUG_MAX` (24, NUL included) — THE slug rule (the app manifest's: 1-23 bytes of
  `a-z 0-9 _`). Reuse it; do not write a second slug rule.
- `main/sd/orb_sd.h:45` `ORB_SD_BASE` ("/sd"); `main/sd/orb_files.h` `ORB_FILES_DIR_MAX` (64) —
  the engine copies these dirs into `orb_file_src_t.dir[64]` in step 3, so every dir the builder
  can answer must fit 63 bytes.
- `main/gallery/orb_photo.c:743-770` — `orb_fx_walk_name`, `ORB_GAL_DIR_ALBUM/SKIP/OTHER`,
  `orb_fx_walk_dir_kind`: the album walk's per-entry decision. `.cache`/`.up` today fail
  `gal_photo_name_ok` and land in `ORB_GAL_DIR_OTHER` (tallied as `folders_bad`).
- `main/gallery/orb_photo_fmt.c` and `tools/host_photo_test.py` — how a pure gallery file is
  compiled verbatim on gcc and how `orb_fx_walk_dir_kind` is driven there (grep
  `walk_dir_kind` in the suite).
- `tools/host_setui_test.py` — the small host-suite shape to imitate: compile the shipped C with
  `gcc -std=c11 -O1 -Wall -Wextra -Werror`, a driver, `MUTATIONS` as (find, replace) pairs applied
  to the shipped text, `--mutations` rebuilding each mutant and requiring a check to go red, exit
  status 0 only when every mutant was caught, a final `RESULT: pass` line on a clean run.
- `main/CMakeLists.txt:124-133` — where the gallery's pure files are listed, one comment each.

## Files owned

- create: `main/gallery/orb_photo_tree.h` — the contract below
- create: `main/gallery/orb_photo_tree.c` — pure: no IDF, no LVGL, no FreeRTOS include
- create: `tools/host_photo_tree_test.py` — the new suite with `--mutations`
- modify: `main/CMakeLists.txt` — add `"gallery/orb_photo_tree.c"` beside `orb_photo_fmt.c`, with a one-line comment
- modify: `main/gallery/orb_photo.c` — `orb_fx_walk_dir_kind` only (the dot-folder skip) and its comment
- modify: `tools/host_photo_test.py` — only if its existing `walk_dir_kind` checks assert the old answer for a name now skipped; add the two new rows there too

## Contract

`main/gallery/orb_photo_tree.h`:

```c
#pragma once
#include <stdbool.h>
#include <stddef.h>

/* §71 ruling 2: every photo app's tree on the card. */
#define ORB_PHOTO_TREE_BASE   "/sd/images"   /* must equal ORB_SD_BASE "/images"; the suite pins it */
#define ORB_PHOTO_TREE_CACHE  ".cache"       /* what the engine derives: disc, thumbnail, preview jpg, peek */
#define ORB_PHOTO_TREE_UP     ".up"          /* upload staging */
#define ORB_PHOTO_SLUG_MAX    24u            /* == ORB_PAGE_SLUG_MAX, NUL included; the suite pins it */
#define ORB_PHOTO_TREE_DIR_MAX 64u           /* == ORB_FILES_DIR_MAX; every answer fits, NUL included */

typedef enum {
    ORB_PHOTO_TREE_ORIGINALS = 0,   /* /sd/images/<slug>         the originals, subfolders = albums */
    ORB_PHOTO_TREE_CACHED    = 1,   /* /sd/images/<slug>/.cache  */
    ORB_PHOTO_TREE_STAGING   = 2,   /* /sd/images/<slug>/.up     */
} orb_photo_tree_part_t;

/* The one builder (§71 ruling 3: the folder is built from the slug the OS registered, never from
 * request input — callers pass orb_app_t.slug, and this still refuses anything that is not a slug).
 * true: `out` holds the NUL-terminated absolute dir, no trailing slash.
 * false (out[0] = '\0' whenever out != NULL && cap > 0): out NULL, cap 0, slug NULL, slug failing
 * orb_page_slug_ok(), part outside 0..2, or the answer not fitting cap. */
bool orb_photo_tree_dir(char *out, size_t cap, const char *slug, orb_photo_tree_part_t part);

/* §71 ruling 2: the album walk's question — is this directory entry one of the engine's own two
 * folders? true for exactly ".cache" and ".up" (byte-exact, case-sensitive); false for everything
 * else, NULL included (".Cache", ".cache ", ".up/", "cache", ".", ".." are all false). */
bool orb_photo_tree_engine_dir(const char *name);
```

`orb_photo_tree.c` implements both with `snprintf` and `orb_page_slug_ok` (include
`orb_page_rules.h`; it is pure too). No static state, no allocation.

`orb_fx_walk_dir_kind(name)` in `orb_photo.c`: insert, right after the `"."`/`".."` line,
`if (orb_photo_tree_engine_dir(name)) return ORB_GAL_DIR_SKIP;` (include `orb_photo_tree.h`).
Every other answer stays as it is. Update the comment above it to say the two engine folders are
skipped in silence like `.` and `..` (§71 ruling 2). The walk itself is not changed in this step.

## Behaviour and edge cases (each is a check in the suite)

- `("clock", ORIGINALS)` → `/sd/images/clock`; `CACHED` → `/sd/images/clock/.cache`;
  `STAGING` → `/sd/images/clock/.up`. A 23-byte slug of `a-z0-9_` works for all three parts and
  the longest answer is under 64 bytes (assert the length).
- Refused (false, `out[0] == 0`, and the bytes after out[0] untouched is NOT required): `""`,
  `NULL`, 24-byte slug, `"../x"`, `".."`, `"."`, `"a/b"`, `"a\\b"`, `"Gallery"` (upper case),
  `"a-b"` (the slug rule has no '-'), `"a b"`, `"a%2e"`, `"a\x00b"` passed as `"a"` (fine) vs the
  C string `"a\xffb"` (refused), a slug with a trailing `'\n'`, part `-1` and part `3`
  (cast), `cap` 0 (no write at all), `cap` one byte short of the answer (refused, out[0]==0),
  `cap` exactly the answer + NUL (accepted).
- A python model of the rule: for a few thousand random byte strings over the alphabet
  `b"abz09_-./\\%A \x00\xff"` and lengths 0-30, `orb_photo_tree_dir` accepts exactly when the
  model's slug rule accepts and, when it does, the answer equals `"/sd/images/" + slug + suffix`;
  and no accepted answer ever contains `".."`, `"//"`, `"\\"` or a byte outside the slug
  alphabet in the slug segment.
- `orb_photo_tree_engine_dir`: true for `.cache`, `.up`; false for the list above plus
  `".cache2"`, `".upload"`, `""`, NULL.
- `orb_fx_walk_dir_kind`: `.cache` and `.up` → SKIP; `".hidden"` still → OTHER; `"Summer"` still
  → ALBUM. (Drive the shipped `orb_photo.c` function: either compile the extracted function the
  way `host_photo_test.py` already does, or add the rows to that suite — whichever is already
  how `walk_dir_kind` is checked. Do not copy the function into the new suite.)
- Lints in the new suite: `ORB_PHOTO_TREE_BASE` equals `ORB_SD_BASE` + `"/images"` read out of
  `main/sd/orb_sd.h`; `ORB_PHOTO_SLUG_MAX` equals `ORB_PAGE_SLUG_MAX` read out of
  `orb_page_rules.h`; `ORB_PHOTO_TREE_DIR_MAX` equals `ORB_FILES_DIR_MAX` read out of
  `orb_files.h`; `orb_photo_tree.c` includes no `esp_`, `freertos/`, `lvgl` header;
  `main/CMakeLists.txt` lists `gallery/orb_photo_tree.c`.
- Mutants (each must turn a check red; at least these): drop the slug check; replace
  `orb_page_slug_ok` with a length-only test; accept part 3; drop the overflow test (`>= cap`
  becomes `> cap` or is removed); `".cache"` → `".cach"`; `".up"` → `".u"` in the engine-dir test;
  strcmp → strncmp prefix match in `orb_photo_tree_engine_dir`; remove the SKIP line from
  `orb_fx_walk_dir_kind`; `out[0] = '\0'` on refusal removed.

## Acceptance criteria

1. `python3 tools/host_photo_tree_test.py` → ends with `RESULT: pass`, exit 0.
2. `python3 tools/host_photo_tree_test.py --mutations` → every mutant caught, exit 0 (no `MISSED`).
3. `python3 tools/host_photo_test.py` and `python3 tools/host_photo_test.py --mutations` → exit 0.
4. `gcc -std=c11 -Wall -Wextra -Werror -I main/gallery -I main/page -c main/gallery/orb_photo_tree.c -o /dev/null` → exit 0.
5. `make check-sandbox` → green (it builds the firmware: the new file must be in CMakeLists).

## Out of scope

- Any use of the builder in the engine, the routes or the binds (steps 2-4).
- Changing the walk beyond the one SKIP line; renaming anything `photo_*`/`gal_*` (§71 ruling 7).
- Do not modify: `main/gallery/orb_photo_http.c`, `main/gallery/orb_photos.c`, `main/page/`,
  `main/app/`, `main/net/`, `apps/`, `tools/orb-manager/`.

## Notes

- Comments in new code describe the OS feature generically ("a photo app", "the app holding the
  `photos` permission"); the gallery may be named only as today's one holder of the permission.
- Keep the suite small and in the repo's style; one `check(cond, what)` per assertion, the
  `MUTATIONS` table applied to the shipped file text and rebuilt.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
