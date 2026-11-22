# photos-perm-3: the photo engine follows its owner app; routes for every photo app, scoped to the token's app

## Goal

Slice **photos-perm**, step 3 of 5 (`docs/app-platform-plan.md` §71 rulings 1-5, 7, 8). The photo
engine in `main/gallery/` stops serving one app by name. It gets an **owner**: the one installed
app holding the `photos` permission whose tree it currently indexes (§71.5: one index in RAM). Its
files move from `/sd/Photos` + `/sd/apps/gallery/{cache,up}` to the owner's
`/sd/images/<slug>/`, `/.cache/`, `/.up/` (step 1's `orb_photo_tree_dir`). Its HTTP routes are
registered once by permission (step 2's `orb_page_routes_add_cap(CAP_PHOTOS, ...)`), and every
route works on the folder of the app whose page token it carries (`orb_page_route_slug()`),
never on a name, path or slug from the request. After this step no firmware code reads
`/sd/Photos` or `/sd/apps/gallery/` (§71.8: no migration, the owner moves files by hand). The
binds (`photo_*`/`album_*`) are scoped to their caller in step 4; this step keeps them reading
"the engine's current index" exactly as today.

This is the security heart of the slice: a page of app A must never list, read, write, delete or
crop anything under app B's tree.

## Read first

- `docs/app-platform-plan.md` §71 (all nine rulings), §69, §70 ("nothing off the glass" context).
- `main/gallery/orb_photo_tree.h` (step 1): `orb_photo_tree_dir`, `ORB_PHOTO_SLUG_MAX`,
  `orb_photo_tree_engine_dir`.
- `main/page/orb_page.h` (step 2): `orb_page_routes_add_cap`, `orb_page_route_slug`.
- `main/gallery/orb_photo.h` — the whole engine API; `main/gallery/orb_photo.c`: `pb_src[]`
  (`:566-582`), `GAL_PHOTOS`/`GAL_UP`/`orb_photo_photos_dir`/`orb_photo_up_dir`/
  `orb_photo_cache_dir`/`orb_photo_ensure_dirs` (`:584-600`), `orb_photo_cache_path` (`:1486`),
  the worker's state (`:2830-2900`: rows, albums, crops, hush, `gal_conv_name`/`gal_conv_abort`,
  `gal_in_pass`), the jobs (`GAL_JOB_ALL/ONE/PLANE`, `:1591`), `gal_ensure_dirs` (`:3075`), the
  walk (`gal_walk_photos` and friends, `:3157-3420`), `gal_walk_cache`/prune (`:3925-4010`),
  `orb_photo_start`/`orb_photo_free` (`:4470-4555`). Use grep and ranges; it is 4,555 lines.
- `main/gallery/orb_photo_http.c` — every handler, `gal_http_allowed` (`:91`), `gal_this_app`
  (`:1161`), the root album's spelling `"Gallery"` (`:1250`, `:1396`, `:1812`, `:1880`), the route
  table and `orb_photo_http_init` (`:2214-2247`).
- `main/app/orb_app.h` — `orb_app_count`/`orb_app_at`/`orb_app_row`, `orb_app_find_slug`,
  `orb_app_current`, `orb_app_t.slug`/`.title`/`.installed`; `main/app/orb_svc.h` —
  `CAP_PHOTOS`, `orb_svc_grants` (non-counting effective mask).
- `main/page/orb_page_os.c:96` `orb_page_os_presence` doc in `orb_page_os.h`: opening an app's
  page puts that app on the glass.
- `tools/host_photo_test.py` (compiles `orb_photo.c` under `ORB_PHOTO_HOST_TEST`, ~line 6988)
  and `tools/host_photo_http_test.py` (compiles `orb_photo_http.c` against `FX_SRC` fakes of the
  engine and a stub `orb_page.h`, ~lines 1690-1790; its `URIS` table ~2964; its fixture tree under
  `fx_root` ~2366/2573). `tools/host_card_writes_test.py:540-560` lifts `pb_write`,
  `gal_crops_change`, `h_gal_add`, `gal_ab_route` verbatim by name — keep those names.
- Memory notes (mounted read-only): `gorb-os-nothing-off-the-glass.md`,
  `gorb-os-gallery-not-in-theme-pool.md`, `gorb-os-stack-budget.md`,
  `gorb-os-internal-ram-under-clock.md`, `gorb-os-app-pages-sandboxed.md`.

## Files owned

- modify: `main/gallery/orb_photo.h`, `main/gallery/orb_photo.c` — the owner, the tree, the API below
- modify: `main/gallery/orb_photo_http.c`, `main/gallery/orb_photo_http.h` — routes by permission, scoped to the route's slug
- modify: `main/net/orb_net.c` — only if a call into the engine changed signature (the card_bench door, the debug line)
- modify: `main/main.c` — only the comment/log line around `orb_photo_start()` if it names the gallery's paths
- modify: `tools/host_photo_test.py`, `tools/host_photo_http_test.py` — fixtures on the new tree, new checks, new mutants
- modify: `tools/host_card_writes_test.py` — only if a lifted function's text moved and its anchor must follow
- modify: `tools/stack_budget.py` — only its self-test fixture line if a renamed frame needs it (never raise a budget)

## Contract

### The owner (orb_photo.h / orb_photo.c)

```c
/* §71.5: the one app whose tree the engine indexes. All of these are task-safe (ix lock). */
bool orb_photo_use(const char *slug);
    /* Make `slug`'s tree the engine's. Same owner: true, nothing happens. Otherwise: the
     * served index is emptied at once under the ix lock (rows 0, albums = the root only,
     * selection 0, unnamed 0, tallies 0), the generation moves, a running conversion is told
     * to stop (gal_conv_abort), the owner field becomes `slug`, and the worker is sent a job to
     * apply it (see "The worker" below) followed by a full pass. true.
     * false, changing nothing: slug fails orb_page_slug_ok, the worker is not running, or a
     * route holds the engine for ANOTHER slug (orb_photo_claim) — then the request is
     * remembered (the latest one wins) and applied by orb_photo_unclaim. */
bool orb_photo_owner_is(const char *slug);         /* false for NULL/"" or no owner */
bool orb_photo_owner(char out[ORB_PHOTO_SLUG_MAX]); /* copies the owner; false + out[0]=0 when none */
void orb_photo_forget(const char *slug);
    /* The app was uninstalled or lost the permission: when it is the owner, the engine drops
     * to NO owner (index emptied as above, generation moves, conversion stopped, no pass,
     * rescan timer idle). Its tree on the card is not touched (§71.6). Any other slug: nothing. */
esp_err_t orb_photo_claim(const char *slug);
    /* A route's window (httpd task only). ESP_OK: the engine's APPLIED tree is slug's and stays
     * slug's until orb_photo_unclaim — orb_photo_use for another slug is deferred meanwhile.
     * When slug is not the owner: if the app on the glass (orb_app_current()) is another app
     * holding photos (orb_svc_grants & 1u<<CAP_PHOTOS) → ESP_ERR_INVALID_STATE, nothing changes;
     * otherwise orb_photo_use(slug) and then wait (bounded, ORB_PHOTO_CLAIM_WAIT_MS 2000, in
     * 20 ms steps, never holding a lock while waiting) for the worker to apply it →
     * ESP_ERR_TIMEOUT if it did not. ESP_ERR_INVALID_ARG: bad slug. ESP_ERR_NO_MEM: no worker. */
void orb_photo_unclaim(void);                      /* ends the window; applies a deferred use */
```

- **Boot**: `orb_photo_start()` (after the app registry is up, as today in `main.c`) starts the
  worker and then chooses the first installed app in registry order (`orb_app_count`/`orb_app_at`
  or `orb_app_row`, whichever walks installed card rows) whose `orb_svc_grants` carries
  `CAP_PHOTOS`, and calls `orb_photo_use` with its slug. None: the worker idles — no pass, no
  card directory made, the rescan timer posts nothing — until a `use`/`claim`.
- The `orb_files_register("gallery", ...)` source is deleted (nothing reads it; `orb_files_src`
  is never asked for it — grep proves it). No replacement registration.

### The tree inside the engine

- `GAL_PHOTOS`, `GAL_UP`, the four literal `pb_src[].dir` strings, `orb_photo_photos_dir()`,
  `orb_photo_up_dir()` and `orb_photo_cache_dir()` are removed. The worker keeps three dir strings
  of its own (`ORB_PHOTO_TREE_DIR_MAX` each, PSRAM, `EXT_RAM_BSS_ATTR`) — originals, cache,
  staging — plus the `pb_src[].dir` copies, all set ONLY by the worker when it applies an owner,
  from `orb_photo_tree_dir(owner, part)`. Every card path the engine builds comes from these.
- `void orb_photo_ensure_dirs(const char *slug)` makes `/sd/images`, `/sd/images/<slug>`,
  `/.cache`, `/.up` under the card lock (as today's does for the old dirs); bad slug: nothing.
- `bool orb_photo_cache_path(const char *slug, const char key[ORB_GAL_KEY_HEX + 1],
  const char *ext, char *out, size_t outsz)` — today's rules (12 lowercase hex, the fixed ext set)
  plus: the dir is `orb_photo_tree_dir(slug, ORB_PHOTO_TREE_CACHED)`; a bad slug answers false.
- The walk opens the worker's originals dir; its album descent already skips `.cache`/`.up`
  (step 1). The cache walk/prune opens the worker's cache dir only.
- `orb_photo_bench` (the debug card_bench door) uses the owner's tree; with no owner it answers
  an error the door already maps (no new door text needed beyond "no photo app" if it has a
  message table).

### The worker: switching safely

- Applying an owner is a worker step between jobs (a new job kind, e.g. `GAL_JOB_USE`), never in
  the middle of a conversion or a card write: it sets the three dirs and `pb_src`, frees what is
  per tree in RAM (the crops table, the thumbnail sheet directory, prune keys, the hush), and
  records the applied owner. `orb_photo_claim` waits on "applied == slug".
- An **epoch** (uint32, bumped by every `use`/`forget`, read under the ix lock) is captured by
  every pass and every job when it starts. Before anything it built is published into the served
  index (rows, albums, tallies, a loaded index.bin, a plane result), it re-reads the epoch under
  the ix lock and discards its result when it moved. A plane job whose epoch moved answers FAIL.
  This is what keeps app A's rows out of app B's index when B comes on mid-pass.

### Routes (orb_photo_http.c)

- `orb_photo_http_init()` registers the same 17 routes with
  `orb_page_routes_add_cap(CAP_PHOTOS, s_routes, n)`; the literal `"gallery"` registration goes.
- Every route runs through one wrapper (a macro generating one thin static per handler is fine):
  `slug = orb_page_route_slug()` (NULL → 404 `{"error":"no route"}` — cannot happen through the
  registry, but never trust it); `orb_photo_claim(slug)`: INVALID_STATE → `409 Conflict`
  `{"error":"another photo app is on the glass"}`, TIMEOUT → `503 Service Unavailable`
  `{"error":"the photo engine is busy: try again"}`, other failures → `503` `{"error":"no photo
  engine"}`; then the handler; then `orb_photo_unclaim()` on every path out. A refused request
  drains its body the way the existing refusals do (`gal_refuse(..., got)` pattern).
- Every path a handler builds comes from that slug: originals `orb_photo_tree_dir(slug,
  ORIGINALS)` + the validated name, staging `orb_photo_tree_dir(slug, STAGING)`, cache
  `orb_photo_cache_path(slug, ...)`, `thumbs.bin` under `orb_photo_tree_dir(slug, CACHED)`.
  No handler reads a slug, dir or path segment from the query or body for this purpose; names in
  the query/body stay validated exactly as today (`orb_photo_req.c`).
- `delete-all` empties the originals root of the route's tree only (never `.cache`/`.up` as
  albums — it already deletes files, not folders; keep that) — and its dirs list is the route
  slug's three dirs.
- `gal_this_app()` becomes the route's row: `orb_app_find_slug(orb_page_route_slug())`. The
  settings and state routes read and write that row's settings only.
- The root album's name on the wire is the route app's `title` (the gallery's is "Gallery", so its
  page sees exactly what it sees today); an empty/NULL title answers `"Photos"`. Every place that
  spells `"Gallery"` for the root (list/state output, album-create's "exists" refusal, the
  settings album match) uses that one helper.

## Behaviour and edge cases (checks)

In `host_photo_http_test.py` (the route fixture; its fake engine gains `claim`/`unclaim`/owner and
its stub `orb_page.h` gains `orb_page_routes_add_cap` + a driver-set `orb_page_route_slug`; its
file wraps map `/sd/` into `fx_root`; link `orb_photo_tree.c` and `orb_page_rules.c` verbatim):
- the existing route checks all pass with the fixture tree at `images/<slug>/` (pick a neutral
  test slug such as `album_app`) instead of `Photos/` and `apps/gallery/`;
- two apps `pa` and `pb`, each with files: `list` as `pa` names only `pa`'s photos; `orig`/`thumb`
  /`preview` of a name that exists only in `pb`'s tree, asked as `pa` → 404, and the fake file layer
  records no open under `images/pb/`; `add` as `pa` lands under `images/pa/` and `.up` of `pa`;
  `delete` / `delete-all` / `album-*` / `photo-move` / `photo-copy` as `pa` touch nothing under
  `images/pb/` (assert on the fixture's recorded paths, every route);
- hostile names (`../pb/x.jpg`, `..%2Fpb%2Fx.jpg`, `/sd/images/pb/x.jpg`, `.cache/k.jpg`,
  `.up/x`) are refused as names, exactly as today's name rule refuses `../a.jpg`;
- claim refused (fake: another photo app on the glass) → 409 with the body above, handler not
  entered, unclaim not owed; claim timeout → 503; the wrapper calls unclaim exactly once for every
  claimed request (count it), including a handler's error return;
- the root album spelled with the fake row's title, and `"Photos"` with an empty title;
- the registration: `orb_photo_http_init` registers by cap 12 and registers nothing by slug.

In `host_photo_test.py` (the engine under `ORB_PHOTO_HOST_TEST`):
- the walk and cache paths are under `images/<slug>/` and `images/<slug>/.cache`; a `.cache` or
  `.up` folder in the originals is neither an album nor a bad folder (tallies 0);
- `use(A)`, pass, `use(B)`: the served index holds only B's rows after B's pass, the generation
  moved at the switch, and a pass of A interrupted by `use(B)` (drive it through the existing
  yield/clock seams) publishes nothing into B's index (epoch);
- `forget(owner)` empties the index and leaves the files; `forget(other)` changes nothing;
- `use` refuses a bad slug (`"../x"`, `""`, `"A"`) and changes nothing; a deferred use under a
  claim applies at unclaim;
- with no owner, a pass/rescan touches no card path at all.

Lint (either suite): no `"/Photos"`, `apps/gallery` or `"gallery"` string in `main/gallery/*.c`
or `*.h` (code or comment). Mutants (at least; each must turn a check red): the route wrapper
skips claim; a handler builds the originals dir from a query parameter; `orb_photo_cache_path`
ignores its slug (uses the owner's); the epoch check before publishing rows removed; `use` does
not empty the served index; `forget` ignores the owner test; claim ignores the glass app; the
root-name helper returns the literal "Gallery".

## Acceptance criteria

1. `python3 tools/host_photo_http_test.py` and `python3 tools/host_photo_http_test.py --mutations` → exit 0, no `MISSED`.
2. `python3 tools/host_photo_test.py` and `python3 tools/host_photo_test.py --mutations` → exit 0.
3. `python3 tools/host_card_writes_test.py` → exit 0.
4. `! grep -rnE '/Photos|apps/gallery|"gallery"' main/gallery` → prints nothing.
5. `python3 tools/stack_budget.py build` (after the build) → exit 0, no budget raised.
6. `make check-sandbox` → green (firmware builds and fits).

## Out of scope

- The binds' scope (step 4: `orb_photos.c`, `orb_app_wasm.c`), uninstall/revoke hooks (step 4),
  the settings page, the SDK header text, the image-delete route (step 5).
- Renaming `photo_*`, `gal_*`, `ORB_PHOTO_*`, the `photos` permission (§71.7).
- Any migration: no code may look at `/sd/Photos` or `/sd/apps/gallery` (§71.8).
- Do not modify: `main/gallery/orb_photos.c`, `main/app/`, `main/page/`, `main/net/settings.html`,
  `apps/`, `tools/orb-manager/`.

## Notes

- Internal RAM is the cliff: every new static (dirs, owner, epoch, pending slug) goes in PSRAM
  (`EXT_RAM_BSS_ATTR`); no path buffer over a few hundred bytes on a stack — `stack_budget.py`
  gates frames over 2 KB and `gal_walk_photos` is already the biggest frame.
- The httpd task answers every route; the worker is its own task; binds run on the LVGL task.
  The ix lock is the one lock between them — never wait on the worker while holding it.
- Comments describe the OS feature generically ("the photo app", "the owner"); the gallery may be
  named only as today's one holder of the permission. Update stale comments that name
  `Photos/` or `apps/gallery/` as you touch them (the lint above requires it in `main/gallery`).
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
