# The gallery's write routes: add, crop, delete, delete-all

## Goal

Slice gal3 step 5 of `docs/specs/gal3-design.md` §6-§8: the four POST routes in
`main/gallery/orb_photo_http.c`, on the seam, gate, fixture and lints step 4 built — the page's
uploads one part at a time by temp name and rename, the crop save, one photo's delete, and the
uninstall offer's delete-all in bounded calls — with every hostile case of design §8 marked 5 run
through the handler fixture.

## Read first

- `docs/specs/gal3-design.md` §0, §2 (the card layout and the temp rule), §6 (the routes table, the
  common order), §7 (add's nine steps, the abort, the crop POST — every status and sentence
  verbatim), §8 (every case marked 5).
- `docs/gallery-plan.md` §0 ruling 3, §2.6, §2.7 (delete-all is the uninstall's "also delete
  photos"), §2.8 (one photo at a time, parts, ~600 KB in ~4 s).
- `main/gallery/orb_photo_http.c` and `tools/host_photo_http_test.py` as step 4 left them.
- `main/net/orb_net.c` `h_sd_write` (~7863) — the receive loop and abort pattern you improve on
  (yours never holds the lock across a recv, buffers 32 KB in PSRAM, checks the JPEG head, and keeps
  its own byte count).
- `main/gallery/orb_photo.h` — `orb_photo_request`, `orb_photo_invalidate`, `orb_photo_crop_save`,
  `orb_photo_quiesce`, `orb_photo_resume`, `orb_photo_row_by_name`, `orb_photo_cache_path`,
  `orb_photo_photos_dir`, `orb_photo_up_dir`, `orb_photo_cache_dir`, `orb_photo_ensure_dirs`,
  `ORB_GAL_WALK_BATCH`. `orb_photo_fmt.h` `gal_key`, `gal_photo_name_ok`, `gal_crop_t`.
- `main/gallery/orb_photo_req.h` — every parser you call.
- `/home/greg/.claude/projects/-home-greg-docker-Projects/memory/gorb-os-gallery-not-in-theme-pool.md`
  — uninstall keeps photos and only offers the delete.

## Files owned

- modify: `main/gallery/orb_photo_http.c` — `h_gal_add`, `h_gal_crop`, `h_gal_delete`, `h_gal_delete_all`, their four `gal_uris` rows (POST).
- modify: `tools/host_photo_http_test.py` — the POST cases, the fakes they need, mutants.

## Contract

1. Design §6's rows and §7 for the four routes, word for word: paths (`/api/v1/apps/gallery/add`,
   `/crop`, `/delete`, `/delete-all`, all `HTTP_POST`), every status, sentence and success body.
2. Uploads: the temps are `<up>/orig.tmp`, `<up>/preview.tmp`, `<up>/crop.tmp`; targets
   `<photos>/<name>`, `orb_photo_cache_path(key, ".jpg")`, `orb_photo_cache_path(key, ".crop.jpg")`.
   The receive buffer is one 32 KB PSRAM block; `httpd_req_recv` is only ever called with the card
   lock free; each `write()` is one hold of ≤ 32768 bytes after `orb_sd_note_write()`; the head check
   runs on the first 3 bytes before the first write; the commit is one hold (§7 step 8); the abort is
   one hold (`close` + `unlink(temp)`).
3. `crop`: the body read whole into the PSRAM block only after the gate with `GAL_CROP_BODY_MAX`;
   `gal_crop_body`; the size identity against `stat`; `orb_photo_crop_save(name, &crop | NULL, 2000)`;
   `orb_photo_request(name)`. The answer's crop object prints the saved floats `%.9g`.
4. `delete`: §6's row in this order — name, card gate, `stat` (404 → `orb_photo_invalidate()`,
   answer), `orb_photo_quiesce(name, 3000)` (TIMEOUT → `orb_photo_resume()`, 503), unlink the original
   (one hold), the four cache files of `gal_key(name, st_size)` (one hold per unlink) and of the row's
   key when `orb_photo_row_by_name` holds a row with another key, `orb_photo_crop_save(name, NULL,
   2000)` (its failure is logged, not answered: the row is harmless once the photo is gone),
   `orb_photo_invalidate()`, `orb_photo_resume()`, answer with `files` = unlinks that succeeded.
5. `delete-all`: `orb_photo_quiesce(NULL, 5000)` (TIMEOUT → resume, 503); a deadline of
   `esp_timer_get_time() + 4,000,000`; for `Photos/`, then `cache/`, then `up/`: `opendir` under a
   hold, then batches — one hold reads at most `ORB_GAL_WALK_BATCH` entries (`while (seen <
   ORB_GAL_WALK_BATCH && (de = readdir(d)) != NULL)`) copying the names to a PSRAM batch, release;
   then per name one hold for `stat` + `unlink` (regular files only; in `Photos/` only names
   `gal_photo_name_ok` accepts, the rest counted as `kept`); the deadline checked between unlinks →
   `closedir` under a hold, answer `"more"` (no resume, no invalidate: the page calls again within the
   hold's 15 s lapse); a missing directory counts as empty. All three drained →
   `orb_photo_invalidate()`, `orb_photo_resume()`, `"deleted"`.
6. The four rows join `gal_uris`; the table then holds all eight routes in design §6's order.

## Behaviour and edge cases (each a fixture case with named checks; design §8 rows marked 5)

- `add` happy paths: orig 600,000 bytes delivered in recv pieces of 1,460 bytes lands byte-identical
  at `Photos/<name>`, temp gone, `queued:false`, `request` not called, note_write ≥ 19; preview lands at
  `<key>.jpg` with key = `gal_key(name, size of the original)`; crop lands at `<key>.crop.jpg` and calls
  `request(name)` once, `queued:true` (and `false` when the fake answers ESP_ERR_NO_MEM); a preview over
  an existing `<key>.jpg` replaces it.
- `add` refusals, each with "nothing opened" or "temp gone, target untouched" checked on disk: every
  name/part row; no length, 0, chunked with and without length (411); over each part's cap (413, body
  never read: recv count 0); not FF D8 FF (415, no target, no temp); orig over an existing name (409,
  the existing file byte-identical); orig created by "the host" between the open and the commit (the
  fake creates it from inside `write` on the last piece) → 409, temp gone; preview with no original
  (404); free space < length + 8 MiB (507, nothing opened); body ending early by `eof`, `timeout`,
  `fail` at 0 bytes and mid-way (400 aborted, an existing `<key>.jpg` byte-identical, temp gone);
  `ENOSPC` from `write` mid-body (507, temp gone); `EIO` (500); rename failing (500, temp gone);
  the USB window / no card / jobs busy (503, no lock, nothing opened).
- Two pages interleaving (A orig, B orig, A preview, B preview, A crop, B crop): each file under its
  own key, `request` called for A then B.
- `crop`: the canonical body → crops saved through the fake with the exact floats, `request` called
  after `crop_save` (call-log order), answer's crop object; the AUTO body → `crop_save(name, NULL)`,
  `"crop":"auto"`; every crop-body row of design §8 → its 400 with `field`; 257 bytes → 413; no
  original → 404; size mismatch → 409, `crop_save` not called; `crop_save` answering INVALID_SIZE /
  TIMEOUT / INVALID_STATE / NO_MEM / FAIL → 507 / 503 / 503 / 503 / 500 and `request` not called.
- `delete`: removes the original and its key's `.disc .th .jpg .crop.jpg`; a second photo whose name
  is the first's name plus a suffix, and a third whose key shares the first 11 hex digits, keep every
  file; the row-key case (a row with an older size) removes that key's files too; `crop_save(name,
  NULL)` then `invalidate` then `resume` in the log after `quiesce`; a name not on the card → 404 and
  `invalidate` called, no `quiesce`; quiesce TIMEOUT → 503, every file still there, `resume` called.
- `delete-all`: Photos/ with 5 photos, a folder `sub/` holding a file, `._x.jpg` (hidden), a 60-byte
  `.jpg` name (the rule refuses it),
  cache/ with files of 5 keys plus `index.bin` and `crops.json`, up/ with `orig.tmp` → `"deleted"`,
  photos 5, cache all, kept 3, `sub/` and its file and the two refused names still there,
  `quiesce(NULL)` first in the log, `invalidate` and `resume` last; a fixture clock that advances
  1.5 s per unlink → `"more"` after the third unlink, no resume, then repeated calls reach `"deleted"`;
  quiesce TIMEOUT → 503, nothing removed; Photos/ absent → `"deleted"`.
- Over every case: zero lock violations, lock depth 0 at return, every PSRAM block freed (ASan).

## Acceptance criteria

1. `python3 tools/host_photo_http_test.py` → `0 failed`, with the cases above present by name.
2. `python3 tools/host_photo_http_test.py --mutations` → `mutants caught N/N`, no `MISSED`, including
   new mutants: the Transfer-Encoding check removed; the handler's own byte count replaced by trusting
   `content_len`; the abort's `unlink(temp)` removed; the commit before the last byte; the orig exists
   check removed (both the early and the commit one, as two mutants); the head check removed; the
   free-space check removed; `recv` moved inside the write hold; the size identity in `crop` removed;
   `request` called before `crop_save`; quiesce skipped in `delete`; the row-key removal skipped; the
   cache unlink using a prefix of the key; `delete-all` removing names the rule refuses; `delete-all`
   resuming on `"more"`; the deadline ignored.
3. `grep -c '{ .uri = "' main/gallery/orb_photo_http.c` → `8`.
4. `git diff --exit-code delegate/gal3-4-read-routes -- main/net main/sd main/app main/art main/CMakeLists.txt tools/host_tz_test.py main/gallery/orb_photo.c main/gallery/orb_photo.h main/gallery/orb_photo_fmt.c main/gallery/orb_photo_fmt.h main/gallery/orb_photo_req.c main/gallery/orb_photo_req.h`
   → exit 0.
5. The gate of design §9.

## Out of scope

- The page (G6), CORS/OPTIONS/Origin (G5), auth (design §0), a dial freeze for uploads (design §11
  question 8), any change outside the two owned files.

## Notes

- httpd has one task: two requests never run at once, so "two uploads at once" is two pages'
  parts interleaving across requests — the case above — not two handlers in one temp file.
- On a host filesystem `rename` replaces its target and FAT's does not: the code must `unlink` first
  for preview/crop exactly as design §2 says, and the orig commit must `stat` first; the fixture's
  wrapped `rename` refuses an existing target (`EEXIST`) so the host behaves like FAT.
