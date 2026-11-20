# gal7-2: albums — one level of folder under `Photos/`, index.bin v2, and the four imports over it

Step 2 of gal7. Design: `docs/specs/gal7-design.md` §2 in full (model, format, migration, surface),
§6 (memory, the ABI), §8's checks 4, 5, 6. Base: `gal-int` plus gal7-1. OS **v1.9.0**, unreleased.

## 0. The ruling that binds this step

Ruling 25 (gallery-plan §0.5): **albums are folders.** Each subdirectory of the card's `Photos/` is an
album; photos loose in `Photos/` are the album called **Gallery** (the root). Press-and-turn switches
albums on the glass (step 3 is the gesture; this step is the thing it switches). The album's name is
displayed when it changes (step 3 draws it; this step hands it over). With no subdirectories there is
only Gallery. One album plays at a time.

Also binding: ruling 20 (the name rule is `gal_photo_name_ok`'s, 1-55 bytes, and the 55 is
index.bin's name field — "so the record and its format stay as they are", which is why the album goes
in a record's four spare bytes and not into a wider record), ruling 14 (an index is a cache: the
migration is an upgrade when it can be free and a re-walk when it cannot), ruling 13 and ruling 15
(no internal RAM, the 32 KB piece rule, and a folder held across descending into it is how the door's
hush starts costing seconds), ruling 19 (host suites, `--mutations`), and ruling 2 (the card is the
owner's files: the gallery reads what is there and writes only `index.bin`).

## 1. Files owned

```
main/gallery/orb_photo_fmt.h     ORB_GAL_FMT_VERSION 2, ORB_GAL_ALBUM_MAX 16, gal_album_name field,
                                 gal_row_t.album, gal_walk_entry_t.album, gal_index_t's table,
                                 gal_ready_nth's filter argument, the _Static_assert
main/gallery/orb_photo_fmt.c     gal_index_pack / gal_index_unpack at v2, the filter, the refusals
main/gallery/orb_photo.h         the six orb_photo_album_* declarations and their contract comment
main/gallery/orb_photo.c         the walk descends one level; the v1 upgrade; the selection and its
                                 lock; the served generation's second term; the ready-row filter
main/gallery/orb_photos.c        orb_photos_album_select: the six answers, the abandoned pull, and the
                                 selection's life with the pair (it is a view, and it dies with the view)
main/gallery/orb_photos.h        the viewer-side declaration for the selection, in the same voice
apps/sdk/orb.h                   the four imports, in the photos block, with the codes they answer
apps/sdk/binds.json              album_count / album_name / album_photos / album_select, via `orbsdk.py binds --write`
main/app/orb_app_wasm.c          the four thunks and four table rows, on the photos module's cap
apps/README.md                   the same two places gal7-1 touched
tools/host_photo_test.py         the index codec, the walk, the merge, the migration
tools/host_photos_test.py        the selection through the viewer, and the numbering it moves
tools/host_card_writes_test.py   the walk's card-hold discipline, with folders in it
```

`main/page/**` is not touched: an album is content on the card, and the page server learns nothing
about folders. `main/gallery/orb_photo_http.c` is **not** this step — the routes that name an album
are gal7-4's, and a reviewer should see a step that changes the card's model and nothing about HTTP.

## 2. The format

One line of `orb_photo_fmt.h` says it all and the tests below pin every byte of it:

```c
/* gal7 §2.2: v2 puts the album in the record's four spare bytes (rec[76]) and the
 * names in a table after the records. The record is still 80 bytes and the name
 * field is still 56, which is ruling 20's own promise about the format. */
#define ORB_GAL_FMT_VERSION  2u
#define ORB_GAL_ALBUM_MAX   16u          /* the root plus 15 folders */
```

`index.bin`: `GALI`, count u32 @4, generation u32 @8, recbytes u32 @12 (=80), crc32 u32 @16,
walk_cap u32 @20, format u8 @24 (=2), flags u8 @25 (=0), **album_n u16 @26**, reserved u32 @28
(=0); records from @32, 80 bytes each, unchanged layout with **`rec[76] = the album index`** and
77-79 still zero; then the **album table** at `32 + 80·count`, `56·(album_n−1)` bytes: album 1's
name, then 2's, …, each NUL-padded to 56, in name order. Album 0 — the root — has no entry and no
name: it is `Photos/` itself, and it is the app that calls it Gallery (design §2.1).

`crc32` covers every byte from 32 to the end of the file, the table included — which is what makes a
swapped album name a refusal and not a surprise. `gal_index_unpack`'s bounds are the existing ones
plus five, each one a refusal that leaves the caller's struct untouched (`orb_photo_fmt.c:492-494`'s
comment is the rule: a refusal falls back to an empty index and a full re-walk, never a brick):

1. `buf[24] != 2` → refuse (as v1's `!= 1` refused today);
2. `album_n < 1 || album_n > ORB_GAL_ALBUM_MAX` → refuse;
3. `len != 32 + 80·count + 56·(album_n−1)` → refuse (the existing exact-length check, one term longer);
4. an album name the photo rule refuses, not NUL-padded, or not unique → refuse;
5. a row whose `rec[76] >= album_n` → refuse. (The mutant list needs this one: an index that points
   rows at an album nobody listed is the partial truth ruling 19 exists to keep away from a served
   list.) An album with **no** rows is legal and stays: a folder the owner made and has not filled,
   or one whose photos are all unconvertible, is an album of zero photos, and `album_photos` answers 0
   for it — the same answer as an empty root, and the app's NO_PHOTOS face's problem, not the
   codec's.

The packer refuses a row naming an album past the table exactly as it refuses a bad name today
(`orb_photo_fmt.c:470`'s loop), and `gal_index_size()` grows the one term.
`_Static_assert(sizeof(gal_row_t) == ORB_GAL_REC_BYTES, "a row fits its record")` goes in the header
next to the struct: the new field lands in padding that was already wasted, and if it ever did not,
the first pack would silently truncate and the suite would agree with the lie.

`gal_ready_nth(rows, count, i, total)` — the helper `orb_photo_ready_count` and
`orb_photo_ready_row` both go through (`orb_photo.c:1584-1603`) — grows one argument, the selected
album (`-1` = every album, which is what every caller outside the gallery's own path passes, and the
merge and the cache walk pass it unchanged). With a filter it counts READY rows *whose album matches
the selection* and indexes inside that sequence, so a READY row's number moves when the owner picks
another album and nothing else — the numbering rule design §2.1 states and step 3's app depends on.

## 3. The walk descends one level

`gal_walk_photos` (`orb_photo.c:2511-2560`) is the pass. Today `orb_fx_walk_name(de->d_name,
de->d_type == DT_DIR)` sends a directory to "not kept, not counted" and the batch loop stats only
regular files. gal7 splits that answer where it already is:

- A visible entry the photo rule refuses **as a file** is counted in `bad_out`, as ruling 20 says, and
  nothing changes. A **directory** whose name the rule refuses is neither kept nor counted (ruling 20's
  folders clause, unchanged), and is added to a new `folders_bad` tally that §5's route answers — the
  difference being that the page can name it, and ruling 20's reason for counting files (you can
  rename your way in) does not apply to a folder the gallery will not open.
- An accepted directory at `Photos/<name>` is opened **in its own hold**: `opendir` under one
  `card_hold()`, the readdir batches under their own, one `stat` per name under its own — the shape
  the root pass is already in (`orb_photo.c:2540-2556`, "a batch of listings is not a licence to sit
  on the card"). A folder held across descending into it is how ruling 15's one-piece-at-a-time rule
  gets broken in the place where it hurts: the theme cache and the hub's stores read off the same
  card. The descent is **one `for` loop over a list of folders, not recursion**, and check §7's grep
  says so.
- A directory deeper than the root of `Photos/` is skipped without opening it (`Photos/a/b` is not an
  album and what is in it is not in the gallery). Hidden entries (macOS's `._` twins) keep being
  neither kept nor counted, in the subfolder too: `orb_fx_walk_name` is the one gate.
- The batch, the per-entry cap of 2000 (`ORB_GAL_WALK_BATCH`), the `ORB_GAL_MAX_FILES` 304-name walk
  cap, the `trunc` flag and the resume-at-`walk_cap` fast path all stay as they are; what changes is
  that a name collected from `Photos/a/` carries `album = i` in its `gal_walk_entry_t`, so the merge
  can carry it into the row. **A key is still name+size** (`gal_key` does not learn about folders):
  moving a photo from the root into a folder keeps its cache files, its `.disc`, its `.peek` and its
  crop, and changes one byte in its record. That is the merge's existing `moved` path, and §6 tests it.
- The 17th accepted folder is not opened, and one `ESP_LOGW` line at the end of the pass says how
  many were skipped, because a silent cap is a bug the owner cannot diagnose.

The pass's output grows the album table: `gal_walk_t` (`orb_photo_fmt.h`'s merge input) carries
`albums[ORB_GAL_ALBUM_MAX]` and its count, the root's own entry being the empty name at index 0, and
`orb_photo_walk_index` writes the v2 file from it. `orb_photo_unnamed()`'s contract is unchanged — the
same last walk's refused-file count, from a pass that now covers folders it does not count.

## 4. The migration, in one branch of the load

| on-card | folders on the card | what the first mount does |
|---|---|---|
| no file, bad magic, `walk_cap` mismatch, gen mismatch | — | the full walk, writes v2 |
| v2, verbatim | — | the fast path as today, one byte-per-record album carried through |
| **v1** | **none** | **upgrade in place**: load the v1 file's rows with `album = 0` for every one, save as v2 with `album_n = 1` and no table, `generation` kept, `walk_cap` kept. No row dropped, no cache touched, no decode. This is every card on the shelf today and it must not cost a re-index |
| **v1** | **one or more** | wipe and full walk at v2 (design §2.2's reason: a v1 index cannot say which rows are loose, and a half-known album list is the bug ruling 19 was written against) |
| format 3+, or an out-of-range `album_n` | — | refuse and full walk, as the version byte already does |

The v1-with-no-folders probe is cheap and exact: the walk's own first readdir batch, whose entries the
pass already lists, says whether any accepted directory exists — so the decision is taken inside the
pass that would have to do the work anyway, and the upgrade writes the file that pass would have
written. The card is mounted either way. The upgrade path runs the *existing* writer (temp name,
rename, `photos_index_mark_complete`) so a board that dies mid-upgrade comes back at v1 and tries
again, which is the same story the current writer tells.

The one card write this step performs is the index file itself, and it is not a new write: the
upgrade and the walk both go out through `gal_index_save()` (`orb_photo.c:2575-2594`), which is the
module's one index writer — `orb_sd_write_begin()` inside `pb_write`, a temp file, one rename into
place, the card lock per 32 KB piece, `orb_sd_note_write()` on success. A step that opened
`index.bin` by hand would be a step that can leave a half-written index behind, and the sentence
above ("a half-written index.bin is not a thing that can exist") is the reason it is written that way.
`orb_sd_write_end()` runs on every exit of that funnel, this step's two paths included.

`orb_photo_ensure_dirs()` (`orb_photo.c:2399`) is unchanged: the gallery creates `Photos/` and
`cache/`, never a folder it did not find, and no route makes one (design §2.1: the OS does not create
albums).

## 5. The selection, and the four imports

The selected album is one `int8_t` in the index's own state, under `ix_lock`, next to the rows it
filters. It resets to 0 when the index is rebuilt, when the card moves (`orb_photo_invalidate`), and
when a `select` names an album that the current index does not have (answered RANGE, state
untouched). `orb_album_select(i)`'s four things (design §2.3) are one function; the served generation
grows its second term (`s_sel_gen`, a boot-local counter, `orb_photo.c:1453`'s reader returning
`gal_ix.generation + s_sel_gen`), so a selection change moves the one number the app polls for change
without rewriting the card's own generation, which is the card's business.

```c
ORB_IMPORT("album_count")  int32_t orb_album_count(void);                    /* sig i()  */
ORB_IMPORT("album_name")   int32_t orb_album_name(int32_t i, char *b, int32_t cap); /* i(iii) */
ORB_IMPORT("album_photos") int32_t orb_album_photos(int32_t i);              /* sig i(i) */
ORB_IMPORT("album_select") int32_t orb_album_select(int32_t i);              /* sig i(i) */
```

Answers, in the words the photos block already uses for the other imports: `album_count` is 1..16, or
NOCARD with no card, or DENIED without the cap. `album_photos(i)` is the READY count in album `i`, or
RANGE for an `i` at or past `album_count()`, or NOCARD/DENIED. `album_name(i, buf, cap)` writes
album `i`'s folder name — the empty string for album 0 — NUL-terminated, and answers
`ORB_ERR_INVALID_SIZE` when `cap` is smaller than the name plus one (the app's own 40-byte chip buffer
is why the answer is the size error and not a truncation: a truncated album name on the glass would be
a different folder's name), DENIED without the cap, RANGE for an out-of-range `i`.
`album_select(i)` answers ORB_PHOTOS_OK, or DENIED / NOCARD / RANGE, and does the four things; the
same album again answers OK and moves nothing at all, not even the generation.

The wasm side is four thunks and four table rows in `main/app/orb_app_wasm.c`, on the same `photos`
cap and the same `PHOTO_GATE` shape as the six that are there, and `apps/sdk/binds.json` is regenerated
rather than typed (`orbsdk.py binds --write` derives it from the C table; the count `make check-apps`
prints — 107 today, 108 after gal7-1 — becomes 112 here). `orb_album_name`'s three args are `(i32, i32, i32)` with the buffer written through
`m3ApiGetArgMem`, the pattern `orb_cfg_get_str` and `orb_net_read` already use: an app pointer is an
offset into the app's own 64 KB, and a name written without that check is a write into whatever the
offset named.

Behind them in `orb_photo.h` are `orb_photo_album_count`, `orb_photo_album_name`,
`orb_photo_album_photos`, `orb_photo_album_select` (the engine's own, which the viewer's per-slot
thunks reach through the same seam the four photo imports use) — and the viewer's `orb_album_select`
is the one that abandons the in-flight pull, because that is the viewer's job and not the index's.

## 6. Tests

`tools/host_photo_test.py` — the codec, the walk, the merge, the migration, on the scripted card the
suite already has:

| # | scenario | the check |
|---|---|---|
| 1 | pack/unpack round trip: 3 albums (root + "Holiday" + "2019 Road Trip"), rows in each | byte-exact at v2, `album_n 3`, crc over records **and** table, and every row's album byte survives |
| 2 | the five refusals of §2, one file each (version 3, `album_n 0`, `album_n 17`, length off by 56, a row's album byte 3 with `album_n 3`, a name with a `/`, a table entry not NUL-padded, reserved bytes nonzero) | unpack answers false and the caller's `gal_index_t` is **byte-identical to before the call** — the existing "no partial" check, run over the new fields |
| 3 | the v1 file from today's fixtures, no folders on the card | the load answers "upgraded": the rows are the same, in the same order, every `album == 0`, `album_n == 1`, the generation and `walk_cap` unchanged, and **no cache file is touched** (the fixture's write counter says 0 re-renders) |
| 4 | the same v1 file with `Photos/Holiday/` on the scripted card | the load answers "rebuild", the walk runs, the result is v2, and the log line names the reason |
| 5 | walk: `Photos/a.jpg`, `Photos/Holiday/b.jpg`, `Photos/Holiday/deep/c.jpg`, a `._Holiday` twin, a folder named `Bad*Name` | two rows: album 0 has `a.jpg`, album 1 has `b.jpg`; the nested file is **not** there, the twin is not there and not counted, `Bad*Name` is not an album and is not in `unnamed`, and `folders_bad == 1` |
| 6 | the same walk twice, the second with `b.jpg` moved to the root | the merge's `moved` count is 1, the key is unchanged, the crop survives, the row's album byte goes 1→0, and no cache file is rewritten |
| 7 | 16 albums, and a 17th folder | 16 listed, one `folders_more`, one log line; a 2000-name batch boundary in the middle of album 3 and the resume still lands the same table |
| 8 | `gal_ready_nth` with a selection | counts and indexes inside the album only; `-1` answers today's numbers byte-identically; `orb_photo_ready_row(i)` for an `i` past the album's count answers false and leaves the row alone; `orb_photo_ready_count()` follows the selection |
| 9 | the served generation | `orb_photo_gen()` moves on a select, moves once for a select of the same album → **does not move**, moves on a walk, and the on-card `generation` is untouched by a select |
| 10 | a v2 file read by the v1 reader | the older code refuses it (this is the downgrade story, and it is one line of the suite's existing format lint) |

`tools/host_photos_test.py` — the selection through the viewer: `album_select` mid-pull abandons the
pull and keeps the shown frame (`orb_photos_app_bytes` still the pair, the job's `abds` counter up
one); off glass, NOCARD, and revoked-cap answers in the existing order; `album_photos` on an album of
zero rows answers 0 and the viewer still shows what was on the glass; the op I's `SHOW`/`COUNT`/`READY`
triples agree on a two-album fixture after a select (`orb_photos.c`'s numbering is the app's numbering);
a `show(i)` **after** a select answers RANGE for an `i` that was valid a moment before, which is the
point of the test and not a bug in it; and the new `T`-op sibling that names the album the count is
over, so the suite can tell 6-of-20-photos from 6-of-6.

`tools/host_card_writes_test.py` grows the folder case: the walk's holds are one `opendir` and one
`stat` deep, never a nested hold, and the open-writes count it already pins does not move — an album
feature that starts writing to the card is not an album feature.

`--mutations` on all three, every check caught, and the mutants that must bite include: the album byte
not packed (silent: every row becomes the root), the album byte not unpacked, the crc range not
extended to the table (a swapped name then verifies), the v1 upgrade rebuilding instead of upgrading
(row 3's cache-write counter moves), the merge not carrying `album` (row 6's moved count), and a
`gal_ready_nth` filter applied to the count but not the index.

## 7. Gate checks for this step

Design §8's checks 4, 5, 6 (`ORB_GAL_REC_BYTES` still 80 with `ORB_GAL_FMT_VERSION` 2 and
`ORB_GAL_ALBUM_MAX` 16 beside it; no new internal-RAM static or task; one new `DT_DIR` site inside the
`Photos/` pass with a depth test beside it and no recursion in the diff), plus: `grep -n
"orb_fx_walk_name" main/gallery/orb_photo.c` still names the one name gate for both levels — an album
name is checked by the function a photo name is checked by, which is ruling 20's sentence made code.
`make check-sandbox` runs the whole gate, firmware build included.

## 8. Ship

One commit on `gal7`: `gal7-2: albums are folders — index.bin v2, one level of walk, four imports
(ruling 25)`. No device, no flash (ruling 19).

## Base facts (orchestrator, 2026-11-20) — read before anything else

A first attempt at this step described a base that does not exist and then reported its work
"reset". This is the base you start on, and nothing else:

- Your branch starts at `delegate/gal7-1-swap-os` (commit a523c965, "delegate(gal7-1-swap-os):
  round 1"). There is **no** `main/gallery/orb_photo_swap.c`; gal7-1's swap lives in
  `main/gallery/orb_photos.c` / `.h`.
- The root `version.txt` is the firmware's (**v1.8.3**); the gallery app's own is
  `apps/gallery/version.txt` (**v1.9.0**). Neither changes in this step.
- `tools/host_photo_test.py` runs **1,473** checks (154 mutants); `tools/host_photos_test.py` is the
  viewer suite gal7-1 extended. The index is `gal_index_t` with `ORB_GAL_REC_BYTES` = 80 in
  `main/gallery/orb_photo_fmt.c/.h`; `ORB_GAL_FMT_VERSION` does **not** exist yet — this step adds it.
- The repo you work in is your own worktree. Do not run `git reset`, `git checkout`, `git stash` or
  `git clean`; if the tree ever looks different from what you edited, stop with STATUS: blocked and
  quote `git log --oneline -3` and `git status --short`.
