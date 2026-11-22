# gal2 design: the `photos` cap, the four imports, and the two planes

Slice **G2** of `docs/gallery-plan.md` §3 (row G2): "the `photos` cap and imports, the two
planes, the no-card screen; `binds --write`". Design only: this file, the four step specs
`gal2-1`..`gal2-4` and `gal2-chain.json`. No product code here; the steps write it. G1 (row
G1, built) left the worker, the served index and the seams this slice stands on
(`docs/specs/gal1-design.md` §6, §12); G4's `apps/gallery` is the caller; G3's routes are a
parallel consumer that G2 does not touch.

**One plan correction, recorded here, not in the plan:** plan §2.3 says "`show` reads
`<key>.565`". The file G1 actually ships — and plan §2.1 (b) names — is `<key>.disc`: the
48-byte header plus the 466 rows cut to the disc (`main/gallery/orb_photo_fmt.h`,
`ORB_GAL_PAYLOAD` 343,736; 343,784 bytes on the card). The code is right; when this slice
lands, §2.3's sentence should read `<key>.disc`. Everything below says `.disc`.

## 0. The rulings that bind this slice

- **Rulings 13/14** (`gorb-os-internal-ram-under-clock`): no internal RAM in this slice.
  Both planes, every buffer and the service's table are PSRAM (`orb_glass_alloc` for the
  planes — the glass region, radar-plan §6.21; `EXT_RAM_BSS_ATTR` for the tables, the
  `main/app/orb_app_blob.c` idiom); the only new internal bytes are a semaphore handle and
  a few static pointers, the same class G1's worker TCB already pays. No new task: the
  plane read is a job kind on the worker G1 built. **No flash operation** on a guest call
  or on the worker: the imports answer from RAM state and the card lock, never NVS.
- **Ruling 15**: the plane read takes the card lock for one piece of ≤32 KB at a time (the
  worker's `card_hold()`/`card_release()`), never across a wait, and writes nothing — a
  pure read path cannot bend the tile rule from this side.
- **Ruling 16**: the worker idles in the USB window and with no card; a PLANE job dequeued
  in that state **fails** (`NOCARD`), it does not spin on the queue; a card pulled mid-read
  fails that read at the piece that errored, leaves the shown plane untouched (a read only
  ever touches the *not-shown* plane), and never stalls the UI task — the LVGL task only
  ever reads the service's table, never the card.
- **Ruling 17 / `gorb-os-nothing-off-the-glass`**: the moment the gallery leaves the glass
  its reads are abandoned and its planes go (the teardown handshake in §5) and no card read
  is queued for it; the worker's conversions keep running whatever is on the glass. The
  image object goes with the planes.
- **Ruling 18**: no new Kconfig option; `orb_photos.c` compiles under the existing
  `CONFIG_ORB_SD_ENABLE` like the rest of `main/gallery/`, and every step's build gate is
  the defaults-only scratch build (§9).
- **Ruling 19**: the cap-list pins and every pure decision below are host-pinned
  (`tools/host_orbapp_test.py` and friends move together in step 1; the new
  `tools/host_photos_test.py` from step 3), with mutation runs; no step touches a device —
  the orchestrator benches on Gold (§10 of gal1's design is this slice's too).
- **The notes**: guest calls run on the shared 64 KB PSRAM stack
  (`gorb-os-guest-native-stack`) — no import here touches flash, so `orb_grant_ok` is safe
  behind the boot/activation warm load (`orb_svc_grants_warm`) exactly as the ring and
  press imports already assume. App words stay theme fonts and labels
  (`gorb-os-theme-text-labels`): G2 draws pixels, G4 writes words. The Permissions rows
  live on the app's one page (`gorb-os-one-page-per-app`): the `photos` row joins the
  declared-cap list through the array, no new page machinery. `os_min`
  (`gorb-os-flights-needs-os-1-2-8`) is G4's to set; the loader already refuses a module
  importing `orb.photo_show` on a firmware that does not bind it (`m3_FirstUnlinkedImport`,
  `orb_app_wasm.c`'s `bind_imports`).

## 1. What the slice adds, mapped to the plan

| the plan's sentence | this slice | step |
|---|---|---|
| §2.3 "A new cap, `photos`, declared in `app.json` and revocable on the dial (D19)" | `CAP_PHOTOS` appended end-to-end: enum, names, dial rows, `/status` ledger, manifest gate, toolchain lists and their pins | gal2-1 |
| §2.3 the four imports, "all gated on it" | `photo_count`/`photo_gen`/`photo_show`/`photo_ready` in `s_binds`, host fns in `main/app/orb_app_wasm.c`, SDK declarations in `apps/sdk/orb.h`, `binds.json` regenerated | gal2-4 |
| §2.3 "`count` … photos ready to show" | the import → `orb_photos_count()` → `orb_photo_ready_count()` (new on the G1 seam: READY rows in the served index) | gal2-2, -3, -4 |
| §2.3 "`gen` moves when the list changes" | the import calls G1's `orb_photo_gen()` — same meaning; the name clash resolves without a rename (§2) | gal2-4 |
| §2.3 "`show(i)` queue photo i; answers at once" | `orb_photos_show()`: bounds-checked against the READY rows, allocates the planes if missing, posts a PLANE job, answers at once | gal2-2, -3, -4 |
| §2.3 "`ready` … the index on the glass, -1 while loading" | `orb_photos_ready()`; §3's table widens the negatives and names what "no room forever" sees | gal2-3, -4 |
| §2.3 "reads `<key>.disc` on the worker into a PSRAM plane and swaps it onto the app's page at the next frame" | `GAL_JOB_PLANE`: size/header check, 32 KB pieces, in-place disc expand (`orb_disc_expand_inplace`), the LVGL task adopts and swaps | gal2-2 (worker), gal2-3 (service) |
| §2.3 "**Two planes** (868 KB): one on the glass, the next prefetched… the worker waits for room rather than the gallery dropping to one plane" | two planes per app or none (`orb_glass_alloc`); conversions wait by G1's existing PSRAM gate; a refusal is the `NOROOM` state, never a one-plane fallback | gal2-3 |
| §2.3 + ruling 16 "no card … 'Photos are on the computer'… card pulled mid-read fails that read, keeps the photo on the glass, never stalls the UI task" | §3's `NOCARD` from `count`/`ready`; the shown plane is never a read target; recovery app-driven on the next mount | gal2-3 |
| §3 row G2 "`binds --write`" | `python3 apps/sdk/orbsdk.py binds --write` lands with the four `s_binds` rows; the check mode runs in the verify | gal2-4 |
| D19 "revocable… refusals, never a crash" | every gated call answers a state and drops the app's planes; the owner's toggle drops them at the moment of revocation, beside power/ring/press | gal2-1, gal2-4 |
| §2.4 the app, §2.6 routes, §2.7 uninstall | **not here** — the seams are named in §10 | — |

## 2. The cap, and the name `orb_photo_gen`

`orb_cap_t` gains `CAP_PHOTOS = 12` (and `CAP_N` becomes 13). The enum's own comment is the
rule: appended entries take the next number, never a re-order — the bit number is the NVS
grant word's layout and the `.orbapp` header's caps word, both frozen. **Every pin of the
list moves in the same commit** (gal2-1), because the suites compare the lists, not their
counts:

| pin | file |
|---|---|
| the enum | `main/app/orb_svc.h` (`CAP_PHOTOS = 12`; the `CAP_N` comment 12 → 13) |
| the log label, and its `_Static_assert` on the count | `main/app/orb_svc.c`, `orb_svc_cap_name()` |
| the dial's Permissions rows | `main/menu/menu_view.c`, `OWNER_CAPS[]` (the `_Static_assert(N_OWNER_CAPS == CAP_N - CAP_POWER)` follows it) |
| the `/status` ledger's cap table | `main/net/orb_net.c` (the `OC[]` beside the apps loop, with its own static assert) |
| the install gate's refusal sentence, and the caps-name table | `main/app/orb_app_manifest.c` (the D19 refusal at ~l.354 names the legal caps; `orbapp_caps_names()`'s `NAMES[CAP_N - CAP_POWER]` at ~l.603) |
| the writer's vocabulary | `tools/orbapp.py`, `CAP_OWNER` (so `CAP_BITS` becomes 13; `check_caps`, `caps_names`, and the `app.json` validator in `apps/sdk/orbsdk.py`, which validates against `orbapp.CAP_OWNER`, follow automatically) |
| the pins | `tools/host_orbapp_test.py` (lifts the enum and compares against the tuples; two of its MUTATIONS entries — the cap-order one and, unrelatedly, the CRC-word-placement one — quote `orbapp.py` text that already moved under them and now fail as "the pin is stale": both re-aim at the current text so the step's mutation run is fully green, the cap entry biting on the new 13-cap line), `tools/host_orbapp_reader_test.py` (the needles at ~l.1085-1096: the reader's hand-written cap list, the manifest's `NAMES` line, the tuple equality, and `CAP_BITS == 13`) |
| the hub's twin lists | `tools/orb-manager/`: `internal/orbnet/appcontainer.go` (`AppCapPhotos = 1 << 12`, the `appCapOwnerAll` mask, the `AppCapNames` row, and the refusal sentence at ~l.333), `internal/orbnet/appcontainer_test.go` (l.192's pin, which reads bit `1<<12` as "at CAP_N, still refused": the case moves to `1<<13`, and a photos-accepts case joins its ring/press neighbours), `internal/orbfake/apps.go` (`capNames`, `[8]string` → `[9]string`; the table is indexed `4+i`, so the entry appends). Orb Manager is being retired (ruling 9) but `make check` runs its Go tests, so they move with the rest. **No `web/tabs.js` row**: its `APP_CAP_WORDS` table holds six lines pinned verbatim by `appstore_test.go` and mirrored by the site's `caps.ts`, and `ring`/`press` are deliberately not among them — a cap outside the table reads through `CAP_UNKNOWN_PREFIX` ("uses photos"), the designed path for exactly this case |

`apps/README.md`'s `caps` row gains `photos`, and its import table a `photos` line — in
gal2-4, beside the imports they document.

**The `gen` clash.** Plan §2.3's four declarations are the *SDK-side* names
(`apps/sdk/orb.h`: `orb_photo_count/gen/show/ready`; the wasm import keys are the `map_*`
spelling without the prefix: `photo_count`, `photo_gen`, `photo_show`, `photo_ready`). On
the OS side `orb_photo_gen()` already exists in `main/gallery/orb_photo.h` — and it means
exactly what the import means: "moves when the list changes" (G1 filed it as "the index's
generation… (G2's import, §4)"). The clash is a name collision with identical semantics, so
it resolves without renaming either side: **`imp_photo_gen` calls the existing
`orb_photo_gen()`** after its gate, and no new OS function takes that name. The other three
answers come from the new service `main/gallery/orb_photos.[ch]` — plural on purpose, the
way `main/map/orb_map.c` serves the `map_*` imports — whose C API is `orb_photos_*` and
which owns the planes, the per-slot state, and the `count`/`show`/`ready` answers. The G1
module stays the card worker it is; `orb_photo_gen()` is the one import served straight from
it.

**Refusals (D19).** A guest call without the cap — never declared, or revoked on the dial —
gets a state, never a crash: `PHOTO_GATE(ORB_PHOTOS_DENIED)` is the first thing inside each
host fn (the `MAP_GATE` idiom, `orb_app_wasm.c` l.1430), and, like the ring's refusal
(l.989), it also releases this app's planes so a stripped cap leaves nothing standing on the
glass. The owner's toggle does the same drop at the moment of revocation: `orb_svc.c`'s
`orb_svc_set_grant` gains `if (!on && cap == CAP_PHOTOS) orb_photos_release(a->flash_slot);`
beside the power/ring/press releases ("the owner's kill switch is not a label", the same
three times over). `tools/host_svc_test.py` compiles `orb_svc.c` verbatim with leaf stubs
(the ring and press stubs at its l.405-411 are the pattern): it gains an
`orb_photos_release` stub recording its argument, and a check that revoking `photos`
reaches it with the row's slot — the power/ring revoke checks at l.673-681 are the shape.
That suite has no mutation harness of its own, so the mutant that *deletes* the call line
lives in gal2-4's surface pins (§8), which read the shipped text of `orb_svc.c` the way
`host_orbapp_test.py`'s MUTATIONS read `orbapp.py`'s.

## 3. The imports, state by state

SDK signatures, as `apps/sdk/orb.h` will carry them in a new block "the gallery's photos
(cap `photos`)" — the plan's four names verbatim, the `blob_*`/`map_*` import-key spelling:

```c
ORB_IMPORT("photo_count") int32_t orb_photo_count(void);      /* photos ready to show, <0 state */
ORB_IMPORT("photo_gen")   int32_t orb_photo_gen(void);        /* moves when the list changes */
ORB_IMPORT("photo_show")  int32_t orb_photo_show(int32_t i);  /* queue ready-photo i; answers at once */
ORB_IMPORT("photo_ready") int32_t orb_photo_ready(void);      /* the index on the glass, <0 state */
```

These four names exist only in the app's world (`orb.h` is compiled by apps, never by the
firmware, so they cannot collide with `orb_photo.h`'s `orb_photo_gen()`; on the OS side the
import key `photo_gen` reaches `imp_photo_gen`, which calls the G1 function — §2). The
state codes, an `ORB_PHOTOS_*` block in `orb.h` mirrored in `orb_photos.h`:

| code | value | who answers it, when |
|---|---|---|
| `ORB_PHOTOS_OK` | 0 | `show`: queued — or already the in-flight/shown index, which answers 0 and queues nothing (a slideshow re-asking on its beat is not a re-read) |
| `ORB_PHOTOS_DENIED` | -1 | every import, cap not declared or revoked; planes released by the same call |
| `ORB_PHOTOS_NOCARD` | -2 | `count` always when the card is down, and `ready` **only while the glass has no photo**: unmounted or USB window — the state behind the app's "Photos are on the computer" (the words are G4's). With a photo on the glass, `ready` keeps answering its index (ruling 16) and the card's absence is `count`'s to tell. Recovers when `count` answers ≥ 0 again after the next mount |
| `ORB_PHOTOS_RANGE` | -3 | `show` only: `i < 0` or `i ≥ count` at the call — `count == 0` lands here too; nothing changes, nothing queues |
| `ORB_PHOTOS_NOROOM` | -4 | `show` (refused) and `ready` (standing): the two planes were wanted and PSRAM would not give both. **This is the state that bounds "the worker waits for room"**: a photo waiting behind a conversion is *loading*; a photo that cannot get planes at all answers `NOROOM` — never a silent `-1` forever. The next `show` retries the allocation, asking `orb_app_want_room()` first (the reclaim door `orb_app_wasm.c` already hangs on the glass heap); an off-glass release returns the slot to zero, and a later show starts clean |
| `ORB_PHOTOS_NONE` | -5 | `ready` only: nothing on the glass and nothing asked — the page's empty state |
| `ORB_PHOTOS_LOADING` | -6 | `ready` only: a read is queued or running and the glass is still blank. Never a place an app sits forever: a read is ~0.3 s at §4 item 3's measured rate plus its queue position behind at most one 15 s conversion (owner question 5); a card pulled while loading moves it to `NOCARD`, a failed read to `NONE` |

`count()` returns the READY rows in the served index, answered from RAM
(`orb_photo_ready_count()`, §4 — a mutex and a counter; no card, no flash, no wait). While
the card is gone it answers `NOCARD` rather than a stale number: the app's sentence depends
on it. `gen()` returns `orb_photo_gen()`, ≥ 0, when granted. `show(i)` numbers the **i-th
READY row in index (walk) order** — the same numbering `count` speaks, so a row that left
READY between the two calls is judged against the live index at the call. `ready()` returns
the `i` on the glass: it stays the old `i` while the next one loads (the prefetched plane
is what makes the next turn instant; the swap makes it new at the read's end), and it
keeps the old `i` through a failed read and through a card pull — the photo on the glass
stands.

After the card comes back, recovery is app-driven: the app re-issues `show` when `count()`
stops answering `-2` (G4's 1 s beat makes that ≤ 1 s). The OS does not auto-replay a show:
the window may have deleted or replaced that photo, and replaying would answer a state the
app never asked for.

## 4. Worker: the PLANE job (gal2-2)

`orb_photo.c` gains one job kind and one table; it keeps its single task, queue and gate.

- `GAL_JOB_PLANE = 2` in `gal_job_t.kind`; the queue item's existing `slot` byte carries the
  **wasm app slot** (0..7, `ORB_APP_CAP`), `seq` the request generation. The item stays 12
  bytes (`_Static_assert` unchanged), the queue stays 16 deep.
- a per-app-slot plane table, PSRAM (`EXT_RAM_BSS_ATTR`), 8 entries:
  `{ uint8_t state; char key[13]; char name[ORB_GAL_NAME_MAX]; uint32_t size; void *plane;
  uint32_t seq; }` with `state ∈ {FREE, BUSY, ABANDON, OK, FAIL}` and a fail reason
  `{ GAL_PLANE_NOCARD, GAL_PLANE_READ, GAL_PLANE_STALE }`. One mutex over the table (a
  `StaticSemaphore_t` in PSRAM, the `gal_ix_m` idiom).
- the new public seam, declared in `orb_photo.h`:

```c
/* Queue <key>.disc into the caller's PSRAM plane (a 466x466 RGB565 square the caller keeps
 * valid until poll answers FREE or OK). Answers at once; a BUSY entry re-arms in place. */
esp_err_t orb_photo_plane_request(int app_slot, const orb_photo_row_t *row, void *plane);
/* the caller's task polls: the state now; *why carries the fail reason on FAIL. OK and
 * FAIL are one-shot: answering one flips the entry to FREE (a result is consumed once). */
uint8_t orb_photo_plane_poll(int app_slot, int *why);
/* abandon the read: the plane is the caller's again when poll next answers FREE. */
void orb_photo_plane_abandon(int app_slot);
/* the READY-row seam (used by the imports; RAM under the index mutex, never the card): */
int  orb_photo_ready_count(void);                    /* READY rows in the served index */
bool orb_photo_ready_row(int32_t i, orb_photo_row_t *out); /* the i-th, walk order */
```

The worker serves `GAL_JOB_PLANE` in `gal_worker`'s loop **before** the `gal_pass` branch —
the pass is long; a plane read is one file; neither may starve the other beyond one of
them. Serving, exactly:

1. Lock the table: the entry must be `BUSY` with the dequeued `seq` — `ABANDON` or a newer
   seq → release, nothing else (no card touched). Copy key/name/plane/seq out.
2. `!orb_sd_mounted() || orb_sd_usb_owned()` → state `FAIL`/`NOCARD` (ruling 16; no spin —
   the app's re-show after remount starts a fresh job).
3. `orb_photo_cache_path(key, ".disc", …)`; `stat` it: exact size
   **`ORB_GAL_HDR_BYTES + ORB_GAL_PAYLOAD` (343,784)** or `FAIL`/`READ` (a USB host can
   truncate this file; the check is the boundary, host-pinned); read the 48-byte header and
   `gal_disc_hdr_parse()` it (magic/format/side/payload/crc — G1's suite owns that verdict);
   `hdr.size != row->size` → `FAIL`/`STALE` **and** flip the served row to `PENDING` under
   the index mutex, clearing fails, and post `GAL_JOB_ONE` for the name — the worker's
   existing re-render policy reached from inside the worker (so a stale or externally
   rewritten `.disc` heals itself and the app sees it as `gen` moving);
4. `fseek` past the header and stream the payload into the plane's **head** in pieces of
   32 KB (the engine's own chunk size; the payload's 343,736 B fit the square's 434,344),
   each under one `card_hold()`/`card_release()`, a tick
   yield after every release (ruling 15's cadence, the engine's reader's own pattern).
   Between pieces re-check the entry under the mutex: `ABANDON` or a newer seq → close,
   state → `FREE`, done. Any read error before the payload is complete → `FAIL`/`READ`, the
   plane's contents undefined (it is the not-shown plane — the glass does not care).
5. `orb_disc_expand_inplace(plane, ORB_GAL_SIDE)` (`main/art/orb_disc.h`, the inverse of
   G1's `gal_disc_cut`, already pinned by `tools/host_disc_test.py`): the square's rows in
   place; the four corners keep whatever the buffer had — the planes are `calloc`ed once at
   allocation and reads never write outside a row's span, so the corners are black forever.
6. State → `OK`. The service adopts on its next pass (§5); the worker touches no LVGL, no
   image, no app state.

`orb_photo_request()` is not called from the new path: the stale flip re-uses the row and
the `ONE` job the worker already knows how to serve. A `FAIL`/`READ` leaves the row READY
(the file is there; the card was not) — the app's next `show` retries, bounded by
`NOCARD` showing itself on `count` as soon as the card is truly gone.

## 5. The planes, the service, and the glass (gal2-3)

`main/gallery/orb_photos.c` / `.h` — plural, `orb_map.c` as the model: per-app-slot state,
negative states, a `note_glass`, a `drop` for the want-room door, a `release` for unload
and revoke. The worker owns the card; the service owns the glass. Its API (all LVGL-task
calls unless said otherwise):

```c
int32_t orb_photos_count(int app_slot);                  /* the §3 count answer */
int32_t orb_photos_show (int app_slot, int32_t i);       /* the §3 show answer; posts the job */
int32_t orb_photos_ready(int app_slot);                  /* the §3 ready answer */
void    orb_photos_service(int app_slot);                /* wasm_service: adopt a finished read, swap */
void    orb_photos_note_glass(int app_slot, bool on_glass);  /* wasm_service: release off glass */
void    orb_photos_release(int app_slot);                /* revoke / slot_release / want_room */
void    orb_photos_unbind(int app_slot);                 /* the page is going: forget obj+planes */
uint32_t orb_photos_app_bytes(int app_slot);             /* /status, the orb_map_app_bytes shape */
```

- **Who allocates, when, from what.** `orb_photos_show` (the LVGL task, inside the guest
  call — an allocation, not a card read): after the §3 bounds answer, if the slot has no
  planes, allocate **both** — `calloc` of `466*466*2` each via `orb_glass_alloc` (glass
  region first, general PSRAM fallback; on a region miss the reclaim hook `glass_reclaim`
  already asks off-glass apps for their caches), zeroed so the disc's corners are black
  forever. A half-success frees the half and answers `ORB_PHOTOS_NOROOM`: **two-or-zero,
  always** — "the worker waits for room rather than the gallery dropping to one plane" is
  this line, and `NOROOM` (§3) is its face to the app. The `shown` plane is the one the
  image points at; the other is the read target.
- **How they reach the glass.** One `lv_image` per app slot, a child of the app's own page
  (`orb_ui_screen(slot)`, `main/app/orb_ui.c` — the same object `ui_create` parents into),
  created at the first swap; its source is a static `lv_image_dsc_t` the service keeps
  (PSRAM-resident; LVGL stores the pointer, not the pixels) in the TRUE_COLOR 466×466
  shape `orb_sched.c`'s `fill_plate_dsc` gives the expanded theme plate: this *is* the
  existing plane-to-glass path (disc → expanded square → image), copied, not reinvented.
  Byte order is that path's byte order end to end (`CONFIG_LV_COLOR_DEPTH_16`, no swap
  config); the Gold bench's eyes are the check, as they were for the plate.
  `lv_obj_move_background()` at creation, so G4's theme labels draw over the photo (owner
  Q4). The damage is the object's own invalidation at the swap — LVGL repaints it on the
  next flush, which is the plan's "at the next frame".
- **The swap, and why nothing tears.** The worker writes only the not-shown plane; the
  image only ever points at the shown one. `wasm_service` (which already runs between
  frames for `orb_map_note_glass` — `orb_app_wasm.c` l.2579-2599) calls
  `orb_photos_service(slot)`: when the poll says `OK`, the service sets the image's src to
  the finished plane, swaps the two plane pointers, records `shown_idx = i`, and tells the
  worker seam the entry is consumed (→ FREE). Every write the glass can see happens on the
  LVGL task between frames; a half-read plane is never on the glass; there is no blend (a
  hard cut, plan §2.4).
- **Failure and abandonment.** `FAIL` on a poll pass: `shown_idx` stands (the front was
  never touched), the reason is logged, and `ready()` keeps answering the old `i` — or
  `NONE`/`NOCARD` when there is nothing on the glass at all. Nothing auto-retries; the app
  re-shows.
- **Freeing (ruling 17, literally).** `orb_photos_note_glass(slot, false)` — the same
  service pass — abandons the in-flight read (`orb_photo_plane_abandon`), deletes the image
  and marks the pair **orphaned**: the planes are freed at the next poll that answers FREE
  (the worker releases within one piece, ≤ ~25 ms of card, and a parked/no-card worker
  releases at once) — not at the instant of leave, because the worker may be mid-piece
  writing them, and freeing under it is the bug class the blob's `orphan` flag exists for
  (`orb_app_blob.c`'s contract, same shape here). No 15-minute linger: an 869 KB pair is
  not a map raster; the glass region's own header describes these buffers as ones that
  "come and go with the screen". The next `show` starts clean (re-allocate, re-read).
  The same release runs at `glass_reclaim` (the want-room door, l.2578), at
  `slot_release` (uninstall — call it beside `orb_map_release_app`, l.221), on a cap
  refusal, and from `orb_svc_set_grant`'s revoke line (§2). The in-place **restart**
  deletes an app's page while the app stands (§2410's comment is why `stage_unbind` is
  called there): `orb_photos_unbind(slot)` joins that call — forget the image object and
  free the planes through the same orphaned path (the restarted app's first `show`
  re-allocates; that is what a restart means).
- **No card / USB window.** No card state is cached: the answers read
  `orb_sd_mounted()`/`orb_sd_usb_owned()` live (RAM flags; `orb_blob.c` reads the same pair
  on this task). A photo on the glass during the window stays on the glass with its planes
  held (ruling 16's promise); `count()` says `NOCARD`; `gen()` keeps answering (the index
  is RAM). A window that ends re-mounts the card and the app re-shows onto the planes it
  already holds.

## 6. Imports and bindings (gal2-4)

Four `s_binds` rows, in the table after the maps block (`orb_app_wasm.c` ~l.2030):

```c
{ "orb", "photo_count", "i()",  imp_photo_count },
{ "orb", "photo_gen",   "i()",  imp_photo_gen },
{ "orb", "photo_show",  "i(i)", imp_photo_show },
{ "orb", "photo_ready", "i()",  imp_photo_ready },
```

Each host fn: `CALLER()`, then `PHOTO_GATE(ORB_PHOTOS_DENIED)` — a `#define` beside
`MAP_GATE` that checks the grant and, on refusal, runs `orb_photos_release(slot_index(s))`
before returning (the ring's shape, l.989: the refusal drops the standing thing too) — then
one service call (or `orb_photo_gen()`, §2). No `m3ApiGetArgMem` anywhere: these four cross
no pointers, so the guest-stack audit surface is four i32 arguments and nothing written
back into linear memory. `bind_imports` needs no change: it links whatever is in the table
and refuses a module that imports a name the table lacks.

`apps/sdk/orb.h` gains the §3 block (the four declarations, the state table verbatim in the
comment, and the off-glass note: `show` is a glass act like `map_open`).
`apps/sdk/binds.json` is **regenerated**, never hand-edited:
`python3 apps/sdk/orbsdk.py binds --write` in the same step as the rows, and the verify
runs the check mode (`python3 apps/sdk/orbsdk.py binds`, the same call `make check-apps`
makes, l.75) so the file is provably the firmware's.
`apps/README.md`: the caps enumeration (l.44) and the import table gain their `photos`
rows; the SDK section names the four calls, the states and "no card → say the photos are
on the computer" as the sentence the app should draw (ruling 7's user-facing half).
`/api/v1/status`: one line for the gallery beside the maps' (`orb_map_stats` is the shape):
planes held per app, the shown index, the last fail reason — `orb_photos_app_bytes()` is
the counter, and the bench (§10 of gal1's design, this slice's too) reads it.

## 7. Memory budget (from §4's measured figures, not estimates)

| what | bytes | where | provenance |
|---|---|---|---|
| plane pair per app on the glass (2 × 466×466×2, calloc) | **868,688** | glass region first, general PSRAM fallback | plan §2.3's "two planes (868 KB)"; the square is §1's own "434 KB" figure |
| the `.disc` payload, read into the target plane's head (no second copy; the 48-byte header alone reads into a stack scratch) | 343,736 | the plane | §2.1 (b); §4 item 3: ~0.33 s at 1.3 MB/s |
| read piece buffer, per read while it runs | 32,768 | PSRAM, malloc/free around the read | ruling 15's piece; §4 item 3's rate was measured at it |
| the plane table (8 × ~104 B) + service table (8 × ~24 B) + two static mutex buffers | < 1,100 | PSRAM (`EXT_RAM_BSS_ATTR`) | this slice's whole static footprint |
| new internal RAM | two semaphore handles + a few static pointers, < 100 B | `.bss` | ruling 13 means buffers; the unavoidable leaf is pointer-sized (G1 paid the same class for its TCB) |
| LVGL | one `lv_image` + one `lv_image_dsc_t` (in PSRAM, service-owned) per slot | the tight internal LVGL pool | the layout-C note says watch `lv_mem.peak` on Gold; one image is the smallest object the path can be |

Against §4 item 1 (measured): the clock leaves 2.10 MB free / 2.06 MB largest — both planes
fit with the general heap alone, and with a conversion running the gate G1 already enforces
(`gal_psram_room`: largest block ≥ `GAL_SCRATCH_MIN` + 96 KB ≈ 444 KB, `orb_photo.c`
l.1250-1256) refuses the *conversion*, not the plane: 2.10 − 0.87 − the clock's own glass
buffers is where the gate lives, and the plan's own sentence "the worker waits for room
rather than the gallery dropping to one plane" is that gate's job description. Beside the
radar (1.13 MB free / 1.02 MB largest) the pair fits **or** a conversion runs, not both —
again by waiting. The low since boot over §4's whole round was 1.04 MB: the pair fits that
day only after something off-glass gave its caches back, which is what the reclaim door
(`orb_app_want_room`, and the glass region's own miss path) is for; when even that fails,
the state is `NOROOM`, named, retryable, and never a `-1`-forever.

## 8. Host suites, and what each pins (ruling 19)

- **gal2-1** moves the cap pins and runs their suites to prove it:
  `python3 tools/host_orbapp_test.py` and its `--mutations`,
  `tools/host_orbapp_reader_test.py` and its `--mutations`, `tools/host_menu_test.py` (the
  cap-pack checks), plus the hub's Go tests (`tools/orb-manager`). At the slice's base the
  orbapp mutation run is already red on the two stale pins §2 names — gal2-1 is the step
  that makes it green, and it must stay green after the line moves. No firmware behaviour
  changes — the step is green when the lists agree at 13 everywhere and the builds hold.
- **gal2-2** extends `tools/host_photo_test.py`. The pure additions go where the pattern
  says — `orb_photo_fmt.c`: `gal_disc_fits(uint64_t size)` (the one spelling of 343,784)
  and `gal_ready_nth(const gal_row_t *rows, uint32_t count, int32_t i)` (bounds + the
  READY filter + walk order, returning the row index or −1, plus the ready total —
  `orb_photo_ready_row/count` are thin wrappers under the index mutex). The device parts —
  the `GAL_JOB_PLANE` branch, the table, the piece loop, the abandon re-check — are pinned
  the way the engine is already pinned: the `.c` compiles under `ORB_PHOTO_HOST_TEST` with
  the existing fake card, so the suite drives a real `orb_photo_plane_request` → fake card
  → poll cycle: exact-size refusal (one byte short/long), header refusal, the STALE flip
  (row goes PENDING, gen moves), mid-read abandonment between pieces, the NOCARD refusal,
  and the promise that the plane head is the destination (the fakes seed a pattern; the
  expanded square's row 0 must equal it). A text lint, the way gal1's lock lint reads
  `orb_photo.c`: every `orb_sd_lock()` in the new branch has its `orb_sd_unlock()` within
  20 lines and no wait between. ≥ 10 mutants, including "size check with `>=`", "expand
  before the header check", "abandon checked only at dequeue".
- **gal2-3** owns the new `tools/host_photos_test.py`: `orb_photos.c` compiled **verbatim**
  against fakes (a fake glass heap with a scripted room answer, a fake worker seam recording
  request/abandon/poll, a fake LVGL that counts object ops and records src pointers) — the
  `orb_app_blob.c`-table pattern. Pinned: bounds before allocation; two-or-zero (a one-plane
  world ends with zero planes held and `NOROOM`); `NOROOM` then recovery after the fake
  frees room; a repeat `show` of the shown index answers 0 and posts nothing; `ready` keeps
  the old index through `FAIL`; the swap flips the recorded src and the two pointers
  together and only on an `OK`; off-glass abandons and orphans, and the planes are freed at
  the next FREE, not before; `release` from every door lands at zero bytes; no fake-card
  read is ever taken by the service itself (ruling 17's "no card read off glass" is
  measurable here as zero calls). Text lints: no `nvs`/flash symbol in `orb_photos.c`; no
  `MALLOC_CAP_INTERNAL`/`heap_caps_malloc` without SPIRAM flags; the service never calls
  `gal_pass`-adjacent privates. ≥ 10 mutants.
- **gal2-4** extends `tools/host_photos_test.py` with the surface pins (each `imp_photo_*`
  has `PHOTO_GATE` before the first service call — regex over the shipped text; the four
  `s_binds` sigs match the four `orb.h` declarations; `orb.h` states the §3 numbers) and
  runs `python3 apps/sdk/orbsdk.py binds` (the stale-file check) and `make check-apps` is
  the orchestrator's; the step's own gates are §9. `tools/host_svc_test.py` gains the
  revoke stub and check named in §2 (its `DECL_A` widens, and the line's mutant lives
  with the other surface pins).
- **Every step** runs `make check-host PYTHON=/usr/bin/python3` (which runs every
  `tools/host_*_test.py` — a new suite joins by existing) and both firmware builds (§9).

## 9. The gate, as commands

Exactly gal1's §11, same image, same reasons (`IDF_TOOLS_PATH=/tmp/idf-tools` mirrors the
read-only `/opt/esp/tools` for the component manager; `PYTHON=/usr/bin/python3` because the
IDF venv's python has no PIL; the `idf.py build` into the ignored `build/` before
`check-host` because `tools/host_idle_dim_test.py` reads `build/config/sdkconfig.h`):

```sh
set -o pipefail
python3 tools/<suite>.py && python3 tools/<suite>.py --mutations        # §8, per step
. /opt/esp/esp-idf/export.sh
mkdir -p /tmp/idf-tools && for f in /opt/esp/tools/*; do ln -sfn "$f" /tmp/idf-tools/; done
export IDF_TOOLS_PATH=/tmp/idf-tools
idf.py build                                        # CI's form; feeds the idle-dim suite
make check-host PYTHON=/usr/bin/python3
idf.py -B /tmp/gal2-build -D SDKCONFIG=/tmp/gal2-build/sdkconfig \
    -D SDKCONFIG_DEFAULTS=sdkconfig.defaults build  # ruling 18, scratch dir
git checkout -- dependencies.lock                   # if the build touched it
```

`gal2-chain.json` spells this out per step: every verify runs the step's own host suite and
its `--mutations` run, `make check-host PYTHON=/usr/bin/python3`, and the defaults-only
scratch build, and greps its behaviour anchors out of the shipped text. No step flashes or
talks to an orb (ruling 19); the Gold bench list is §10.

## 10. What waits for later slices (the seams, named)

- **The Gold bench (the orchestrator, acceptance on hardware):** a knob turn against a
  loaded second plane is instant (the number: read ≤ ~0.4 s, swap at the next frame); the
  dial holds its fps through a 200-photo pass **with the gallery on the glass** (§4 item 4
  re-run with two planes up — the gate's wait behaviour is the thing to watch); no-card and
  USB-window states observed live (a plane pair standing, a photo standing, recovery on
  the mount); `lv_mem.peak` and the glass-region `/status` lines inside their budgets;
  a `.disc` truncated on the card answers FAILED and the next photo shows (the device-side
  half of what the host suite pins).
- **G3** (routes, §2.6): reads `orb_photo_rows()`/`row_by_name()`; its crop save calls
  `orb_photo_request()` — the same re-render path §4's STALE flip uses, no new hook.
- **G4** (`apps/gallery`): everything an app does with §3's states — the sentence
  "Photos are on the computer", `os_min` at the release carrying these imports (the loader
  refuses the unlinked import as backstop), knob order, slideshow, drift; and nothing of
  the photo on its canvas: the plane is the OS's image, the app's widgets draw over it.
- **G5/G6** (app pages, the page): nothing from this slice.
- **The uninstall offer (§2.7)** rides G3's `delete-all`; this slice's `release` is about
  PSRAM and the glass, not the card.
- **A progress face for the cold-start (the first show of an unconverted photo waits behind
  a ~15 s conversion):** §3's `LOADING` is one bit of detail; if G4's first Gold afternoon
  wants a ring, the seam to widen is the poll's `why`, not a fifth import.
- **A second app with the cap**: everything above is per-app-slot by construction; the
  glass region, not a table size, is the limit (§7).

## 11. Steps

| step | one coherent change | hard |
|---|---|---|
| gal2-1-cap-photos | `CAP_PHOTOS = 12` through every pin of §2's table — enum, names, dial rows, ledger, manifest gate and sentence, `orbapp.py`, the pinning suites' expectations, the hub's Go twins and their bit-12 pin; no README row (that rides the imports in gal2-4, §2); no behaviour change | yes — it guards the cap gate itself, and every pin in one commit is the boundary |
| gal2-2-worker-plane-read | `GAL_JOB_PLANE`, the per-slot plane table, the `orb_photo_plane_request/poll/abandon` seam, `orb_photo_ready_count/ready_row`, the fmt helpers `gal_disc_fits`/`gal_ready_nth`, the STALE re-render flip, and the `host_photo_test.py` extension | yes — a caller-chosen index bounded, and bytes off a card a USB host can rewrite size-and-header-checked |
| gal2-3-plane-service | `main/gallery/orb_photos.[ch]` and its wiring: two-or-zero planes from the glass heap, the image on the app's page and its swap, the teardown handshake, the `orb_app_wasm.c` service/glass/release hooks, `main/CMakeLists.txt`, and the new `tools/host_photos_test.py` | yes — the ownership and teardown rules are where ruling 17 and the no-tearing promise live or die |
| gal2-4-imports-and-sdk | the four host fns and `s_binds` rows, `PHOTO_GATE` + the refuse-drops-release, the revoke line in `orb_svc.c` and its `host_svc_test.py` stub and revoke check, `apps/sdk/orb.h`, regenerated `apps/sdk/binds.json`, `apps/README.md`, the `/status` line, and the surface pins (with their mutants) added to `tools/host_photos_test.py` | yes — the cap gate's first live use and a frozen-ABI surface that cannot be edited later |

Each under ~1500 lines and ~90 minutes; the order is the dependency (1 → 2 → 3 → 4: the
service calls the seam, the imports call the service, and none of it exists without the
cap). `gal2-chain.json` names them with the verifies of §9.

## 12. Owner questions

Options picked below; a step that disagrees is wrong, an owner who overrules moves the step.

1. **`show(i)` numbers READY rows only** — `count` counts them and `show` indexes them, the
   pair cannot drift, and a PENDING photo is simply not addressable (a knob stepping over
   converting photos is §2.3's "photos ready to show" read straight).
   *Pick: ready-only numbering.* *(marked)*
2. **Recovery after the card returns is app-driven** — the app re-issues `show` when
   `count()` stops answering `-2`; the OS never replays, because the window may have
   replaced or deleted the photo and a replay would answer a state nobody asked for.
   *Pick: app-driven.* *(marked)*
3. **A revoked cap drops the planes at once** (dial toggle and refused calls both release,
   like power/ring/press): D19's kill switch must actually clear the glass, and a revoked
   app holding 434 KB on it contradicts the ruling it was revoked by.
   *Pick: drop on revoke and on refusal.* *(marked)*
4. **The photo image sits behind the app's widgets** (`move_background` at creation): the
   plan's own §2.4 has the app owning words (slideshow state, burn-in tells), and words
   over a photo beat a photo over words. *Pick: behind.* *(marked)*
5. **Plane reads share G1's one worker queue** — a PLANE job dequeued during a 200-photo
   first pass waits behind at most one conversion (~15 s, `LOADING`), and the prefetched
   plane hides it whenever the pile is not moving; a dedicated reader task would be the
   second PSRAM stack this slice is otherwise free of. *Pick: share the queue; if the Gold
   bench says it bites, a gal2-b follow-up moves the read branch onto its own task (same
   seam, one queue each) — that is a bench answer, not a guess.* *(marked)*
6. **`count` answers `NOCARD` while unmounted rather than the last served number** — a
   stale count that cannot be shown is worse than no count: the app's sentence switches on
   it. *Pick: state first, number second.* *(marked)*

## 13. Orchestrator review amendments (2026-11-18): these override the text above

1. **Off the glass, `show` reads nothing (ruling 17).** The gallery's service ticks run while
   it is off the glass (G4's 1 s beat), so a slideshow there would read the card for an app
   nobody can see. A new state `ORB_PHOTOS_HIDDEN = -7`: `show` answers it whenever the app
   is not on the glass, and allocates nothing, posts nothing (judged *before* the card gate,
   right after the cap gate). `ready` answers it too while off the glass. `count` and `gen`
   answer as usual off the glass (RAM only). The on-glass truth is the one `wasm_service`
   hands `orb_photos_note_glass` (`s->on_glass`), read **live at the call** through the app
   slot, not a cached flag a first `show` could precede. The §3 sentence and gal2-4's
   orb.h note "a show off the glass is allowed" are withdrawn.
2. **Drift against burn-in (plan §2.4) is a fifth import.** The OS owns the photo's image
   object, so G4 cannot move it; G2 gives it one call:
   `ORB_IMPORT("photo_nudge") int32_t orb_photo_nudge(int32_t dx, int32_t dy);` -- the
   photo's offset from centre in px, each clamped to [-2, 2], kept across swaps (a new photo
   lands at the same offset), applied on the LVGL task with `lv_obj_set_pos`-style offset
   from centre (never a re-read), answering `OK`, `DENIED` (cap) or `HIDDEN` (off glass; the
   offset is still remembered). When to nudge and by how much is G4's (plan §2.4: 1-2 px
   every few minutes). A nudge with no image yet only records the offset. Released planes
   keep the offset; `release` (revoke, uninstall) resets it to 0,0.
3. **Every door orphans a pair with a read in flight (§5 "Freeing", as written; the gal2
   review, 2026-11-18).** The built `orb_photos_release` (revoke, the `PHOTO_GATE` refusal,
   `slot_release`, and `unbind` through it) abandoned the read and freed the pair at once;
   only the glass loss orphaned it. The worker reads an abandon only between pieces, and
   after the last piece runs `orb_disc_expand_inplace` over the whole plane, so that free
   let it write up to 434 KB into glass memory already handed back. Second face of the same
   rule: back on the glass before an orphan drained, `show` re-used the orphaned pair and
   the service then presented it and freed it under the image. The rules now: one
   `pair_retire` for every door (in flight → abandon + orphan, idle → free); an orphan is
   freed only when a poll answers FREE, OK or FAIL (the worker's last word, after its last
   write), never on BUSY/ABANDON; `show` over a draining orphan answers `NOROOM` (the
   retry reaps it); `ready` reads `NONE` for it, never `LOADING`; and every service pass
   sweeps every slot's orphans, since an uninstalled slot is never serviced under its own
   number again. The host fake counts a plane freed while its job is pending or
   abandoned-unanswered (`uaf`) and a free under a shown image (`dangle`); seven mutants pin it.
