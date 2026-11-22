# photos-perm-5: uninstall keeps an app's photos and offers to delete them; the settings page, SDK text and a lint go generic

## Goal

Slice **photos-perm**, step 5 of 5 (`docs/app-platform-plan.md` §71 rulings 1, 2, 6, 8). Uninstall
already leaves `/sd/images/<slug>/` on the card (nothing deletes it). This step adds the offer to
delete it: one OS route that deletes the photo tree of an app that is **not installed**, and the
orb's settings page asking, after an uninstall of an app that held `photos`, whether to delete
its photos too. It makes the settings page stop naming one app (the idle-app default, the page
box copy, the uninstall copy, the storage breakdown), brings the SDK's album text and the
`photos` cap comments in line with the per-app tree, and adds a lint that fails on any
`/sd/Photos` or `apps/gallery` path, or a `"gallery"` slug literal, anywhere in `main/`.

## Read first

- `docs/app-platform-plan.md` §71 (ruling 6: "Uninstall keeps `/sd/images/<slug>/` and offers to
  delete it"; ruling 1: nothing in the OS names a particular app).
- `main/gallery/orb_photo_tree.h` / `.c` (step 1) — the builder and its suite
  `tools/host_photo_tree_test.py` (this step adds sections to that suite).
- `main/net/orb_net.c:7851-7875` `h_app_uninstall` (query `id`, error shapes) and
  `:8000-8025` `h_sd_rm` (the card-delete door's statuses and bodies), the URI table
  (`:9033-9130`) and the handler-cap comment above `cfg.max_uri_handlers` (`:8864-8917`; the
  table count must stay under the cap — `tools/host_tz_test.py:809-820` counts it textually).
- `main/sd/orb_sd.h` — `orb_sd_lock`/`orb_sd_unlock`, `orb_sd_ensure_mounted`,
  `orb_sd_write_begin`/`orb_sd_write_end`/`orb_sd_note_write` (follow what `orb_sd_fm_rm` in
  `main/sd/orb_sd.c` does around a delete), `ORB_SD_BASE`.
- `main/gallery/orb_photo.h` — `orb_photo_forget` (step 3).
- `main/net/settings.html` — `pickIdle` (`:499`), `pageBox` (`:1310-1320`), `uninstallRow`
  (`:1573-1600`), the `STORE` table (`:1748-1755`), where `/api/v1/apps` fills `TITLES`
  (`:1526-1528`; each installed row carries `caps`, the comma list `orbapp_caps_names` writes —
  check its separator in `tools/orbapp.py` / `main/app/orb_app_manifest.c`).
- `tools/host_settings_page_test.py` — parse/calls/doors checks over the page (every door the
  page calls must be in orb_net.c's table).
- `apps/sdk/orb.h:582-610` — the albums paragraph (`Photos/ and one level...`, "which the app
  spells Gallery", "One selection serves the whole card and every app on it").
- `main/app/orb_svc.h:82` (`CAP_PHOTOS` comment), `tools/orb-manager/internal/orbnet/appcontainer.go:150`
  (`AppCapPhotos` comment), `main/usb/orb_usb_msc.h:10-20`.

## Files owned

- modify: `main/gallery/orb_photo_tree.h`, `main/gallery/orb_photo_tree.c` — the tree delete
- modify: `main/net/orb_net.c` — `POST /api/v1/images/delete`, its table row, the cap comment
- modify: `main/net/settings.html` — the generic photo-app copy, the delete offer, the storage row
- modify: `apps/sdk/orb.h` — the albums paragraph (comment text only)
- modify: `main/app/orb_svc.h` — the `CAP_PHOTOS` comment
- modify: `main/usb/orb_usb_msc.h` — the comment, where it names the photo folders
- modify: `tools/orb-manager/internal/orbnet/appcontainer.go` — the `AppCapPhotos` comment only
- modify: `tools/host_photo_tree_test.py` — the delete section, the main/ lint, their mutants
- modify: `tools/host_settings_page_test.py` — checks for the new page behaviour
- modify: `tools/host_tz_test.py` — only if it pins the URI table's exact count

## Contract

### The tree delete (orb_photo_tree.c, still no IDF include)

```c
typedef struct { void (*lock)(void); void (*unlock)(void); } orb_photo_tree_lock_t;
#define ORB_PHOTO_TREE_DEL_DEPTH 4u    /* levels below images/<slug>/ the delete descends */
#define ORB_PHOTO_TREE_DEL_BATCH 16u   /* entries per lock hold */
#define ORB_PHOTO_TREE_PATH_MAX  192u  /* the one path buffer */
/* §71.6: delete app `slug`'s whole photo tree: prefix + orb_photo_tree_dir(slug, ORIGINALS)
 * (prefix "" on the device; a temp dir in the suite), everything in it, then the folder.
 *  0 = gone; 1 = partial (*kept > 0: entries deeper than DEL_DEPTH, names that do not fit the
 *  path buffer, or ones the card refused — they stay, and so does every folder above them);
 * -1 = bad slug / NULL argument; -2 = no such folder; -3 = the folder could not be opened.
 * *removed counts files and folders deleted. lk->lock/unlock bracket every card call, at most
 * DEL_BATCH entries per hold, never held across a batch boundary. lstat, never stat: a symlink
 * (the host suite makes one; FAT has none) is unlinked itself, never followed. One shared path
 * buffer is extended and cut back as the walk descends — no per-level path array on the stack. */
int orb_photo_tree_delete(const char *prefix, const char *slug, const orb_photo_tree_lock_t *lk,
                          uint32_t *removed, uint32_t *kept);
```

FAT renames/deletes under an open `readdir` can skip entries, so each directory is emptied in
rounds: open, read up to DEL_BATCH names (skipping `.` and `..`), close, delete those (recursing
into folders), repeat until a round reads no deletable name.

### The route (orb_net.c)

`POST /api/v1/images/delete?id=<slug>` (an OS route in the table, behind `orb_page_os_gate` like
its neighbours):
- `id` missing → `400` `{"error":"id is missing"}`; failing `orb_page_slug_ok` → `400`
  `{"error":"bad id"}` (never echo it);
- `orb_app_find_slug(id)` finds a row → `409` `{"error":"the app is installed: uninstall it first"}`;
- no card (`orb_sd_ensure_mounted() != ESP_OK`) → `503` `{"error":"no card"}`;
- `orb_photo_forget(id)` (harmless when it is not the owner), then `orb_photo_tree_delete("", id,
  &card_lock, ...)` inside the same write bracket `orb_sd_fm_rm` uses: 0 → `200`
  `{"state":"deleted","slug":"<id>","removed":N}`; 1 → `200`
  `{"state":"partial","slug":"<id>","removed":N,"kept":K}`; -2 → `404`
  `{"error":"no photos for that app"}`; else `500` `{"error":"the card refused the delete"}`.
- The table grows by one; keep the count under `cfg.max_uri_handlers` and add one clause to the
  cap comment saying so.

### The settings page (settings.html) — exact copy

- Where `/api/v1/apps` fills `TITLES`, also fill `PHOTOS[a.slug] = true` for each installed row
  whose `caps` holds `photos`. One helper `holdsPhotos(slug)`.
- `pickIdle(c)`: the first of `c.apps` with `holdsPhotos`, else `c.apps[0]` (comment: "a photo
  app when there is one, else the first").
- `pageBox(p, url)`: for `holdsPhotos(p.slug)` the help line is
  `title + "'s look is its photos: add them, crop them for the round glass and sort them into albums on its own page."`
  and the button `"Manage photos"`; otherwise unchanged.
- `uninstallRow(app)`: for an app holding photos the confirm text appends
  `" Its photos stay on the card, in images/" + app.slug + "."` (replacing the gallery-only
  sentence). When the poll sees the row gone and the app held photos, ask
  `confirm("Delete " + t + "'s photos from the card too?\n\nimages/" + app.slug + " and everything in it goes. This cannot be undone.")`;
  yes → `POST /api/v1/images/delete?id=<slug>` through `call`, then `say(msg, ...)` with
  `"photos deleted"` (deleted), `"photos deleted, " + kept + " files stayed"` (partial),
  `"no photos to delete"` (404), or `"the orb refused it: " + e.message` (other), and
  `appsChanged()` about 1.5 s later; no → `appsChanged()` at once (today's path).
- `STORE`'s photos row: `{ n: "Photos", c: "var(--good)", d: ["images"] }`.
- No `"gallery"` slug literal left anywhere in the page.

### Text

- `apps/sdk/orb.h` albums paragraph: the albums are "this app's own folder on the card,
  `images/<slug>/`, and one level of its subfolders"; album 0 is the root — "the photos loose in
  `images/<slug>/`" — whose name is the empty string "the app names as it likes"; the engine's
  own `.cache` and `.up` folders are never albums; the selection is "one per photo index: it
  belongs to the app whose photos are indexed and resets to album 0 when another photo app takes
  the index". Keep every declaration and the enum byte-identical.
- `CAP_PHOTOS` / `AppCapPhotos` comments: "the app's own photos, `images/<slug>/` on the card (§71)".
- `orb_usb_msc.h`: where it names the photo folders, `images/<slug>/` per photo app.

### The lint (host_photo_tree_test.py, new section)

Walk every file under `main/` (all text files: `.c .h .html .txt .yml .cmake`, `CMakeLists.txt`,
`Kconfig*`) and fail on any of: `/sd/Photos`, `ORB_SD_BASE "/Photos"`, `apps/gallery`,
`"gallery"`, `'gallery'`, `=== "gallery"` — with one exception: the `"gallery"` line of
`main/CMakeLists.txt`'s `INCLUDE_DIRS` (the source directory's name, `main/gallery`, not an app
slug) is allowed, and only that line. Also check `settings.html`'s `STORE` photos row lists
`"images"` and not `"Photos"` as a dir. Report each hit as `file:line`.

## Behaviour and edge cases (checks)

`host_photo_tree_test.py`, delete section (compile `orb_photo_tree.c` with fake lock functions that
count holds and assert no nesting; build trees under a temp prefix):
- a tree with root photos, two albums, `.cache` with files, `.up` with a file → 0, every entry
  counted, the folder gone, nothing outside it touched (a sibling `images/other/` intact);
- a folder nested 6 deep → 1 (partial), `kept` > 0, the too-deep chain and its parents kept,
  everything else gone;
- a symlink inside pointing at a file outside the prefix → the link is gone, the target intact;
- 100 files in one folder → all gone (proves the batch rounds), and no hold covered more than 16
  entries (the fake lock counts calls between lock and unlock);
- bad slug (`"../x"`, `""`, `"A"`), NULL lk/removed → -1, nothing touched; missing folder → -2;
- mutants: follow symlinks (`lstat`→`stat`), drop the depth cap, drop the slug check, hold the
  lock across the whole walk, batch 16 → unbounded, keep going after a refused unlink without
  counting it in `kept`, the lint's `apps/gallery` pattern removed.

`host_settings_page_test.py`: the page parses; every door it calls is registered (the new one
included); no `"gallery"` literal; `uninstallRow` calls `/api/v1/images/delete` only after a
`confirm`, and only for `holdsPhotos`; `STORE` photos row dirs are `["images"]`.

## Acceptance criteria

1. `python3 tools/host_photo_tree_test.py` and `python3 tools/host_photo_tree_test.py --mutations` → exit 0, no `MISSED`.
2. `python3 tools/host_settings_page_test.py` and `python3 tools/host_tz_test.py` → exit 0.
3. `grep -rnE '/sd/Photos|apps/gallery|"gallery"' main | grep -vE '^main/CMakeLists.txt:[0-9]+: +"gallery"$'` → prints nothing.
4. `python3 apps/sdk/orbsdk.py binds` → exit 0.
5. `cd tools/orb-manager && go vet ./... && go test -count=1 ./...` → exit 0.
6. `make check-sandbox` → green (the full gate: firmware build, every host suite, apps, editor, hub).

## Out of scope

- Any migration of `/sd/Photos` or `/sd/apps/gallery` (§71.8): no code may read them.
- Orb Manager UI; any other settings-page change; styling.
- Deleting photos of an INSTALLED app from this route (refused by design: the app's own page
  owns that, through its `delete`/`delete-all` routes).
- Do not modify: `main/gallery/orb_photo.c`, `main/gallery/orb_photo_http.c`,
  `main/gallery/orb_photos.c`, `main/page/`, `main/app/` other than the `orb_svc.h` comment,
  `apps/` other than `apps/sdk/orb.h`.

## Notes

- The route builds the path from `id` only through `orb_photo_tree_dir` (inside
  `orb_photo_tree_delete`), and only after the slug rule passed: that is the boundary.
- `orb_net.c` is large: grep and edit ranges; the handler goes beside `h_sd_rm`.
- Comments and copy describe the OS feature generically; the gallery may be named only as today's
  one holder of the permission.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
