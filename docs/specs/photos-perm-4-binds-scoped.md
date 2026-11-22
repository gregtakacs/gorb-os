# photos-perm-4: every photo/album bind acts on the calling app's own tree; uninstall and revoke let go

## Goal

Slice **photos-perm**, step 4 of 5 (`docs/app-platform-plan.md` §71 rulings 3, 5, 6). Step 3 gave
the engine an owner (`orb_photo_use`/`owner_is`/`forget`/`claim`). The binds (`photo_count`,
`photo_gen`, `photo_show`, `photo_glance`, `photo_swap`, `photo_ready`, `photo_nudge`,
`album_count`, `album_name`, `album_photos`, `album_select`) still read "whatever the engine
indexes". This step scopes them to their caller: a bind answers from the engine's index only when
the calling app IS the owner; a photo app that comes onto the glass takes the engine (the index
is rebuilt from its folder); a caller that is not the owner and not on the glass gets nothing of
another app's. Uninstall and a revoked `photos` permission make the engine let go of that app
(its folder stays on the card, §71.6).

## Read first

- `docs/app-platform-plan.md` §71; memory note `gorb-os-nothing-off-the-glass.md` (mounted).
- `main/gallery/orb_photo.h` — step 3's owner API (`orb_photo_use`, `orb_photo_owner_is`,
  `orb_photo_forget`, `orb_photo_claim`) and the readers the binds use (`orb_photo_ready_row`,
  `orb_photo_ready_count`, `orb_photo_album_*`, `orb_photo_gen`, `orb_photo_plane_*`).
- `main/gallery/orb_photos.h`, `main/gallery/orb_photos.c` — every public `orb_photos_*` entry,
  the `slot_get`/lock pattern, `card_gate`, the `orb_photos_on_glass(slot)` seam (implemented in
  `orb_app_wasm.c:2730`, scripted by the host suite).
- `main/app/orb_app_wasm.c:1435-1670` — `PHOTO_GATE` and the eleven `imp_photo_*`/`imp_album_*`
  thunks (`imp_photo_gen` calls `orb_photo_gen()` directly today); `:2730-2765` `wasm_service`
  (calls `orb_photos_service` and `orb_photos_note_glass` every tick with `s->on_glass`);
  `s_slot[]`, `slot_index`, `s->app`.
- `main/app/orb_svc.c:1080-1100` — the revoke hooks (`if (!on && cap == CAP_PHOTOS)
  orb_photos_release(a->flash_slot);`); `orb_svc_grants` (non-counting).
- `main/app/orb_app_install.c:1462-1562` `orb_app_uninstall` — where the app's other owner state
  is forgotten (`orb_app_cred_forget`, `orb_rotation_forget`).
- `apps/sdk/orb.h:510-610` — the photo/album codes and their documented answers.
- `tools/host_photos_test.py` — the fakes (`orb_photo_ready_row`, `orb_photo_album_*`, scripted
  `orb_photos_on_glass`), the SURFACE PINS over `orb_app_wasm.c`/`orb.h`/`orb_svc.c` and their
  text mutants.

## Files owned

- modify: `main/gallery/orb_photos.h`, `main/gallery/orb_photos.c` — the scope check, `orb_photos_gen`, the slot-slug seam declaration
- modify: `main/app/orb_app_wasm.c` — the seam's device answer, `imp_photo_gen` through `orb_photos_gen`, the eager take on the glass
- modify: `main/app/orb_svc.c` — the photos revoke also forgets the engine owner
- modify: `main/app/orb_app_install.c` — uninstall forgets the engine owner
- modify: `apps/sdk/orb.h` — the HIDDEN row of the codes comment, one sentence (text only; no signature changes)
- modify: `tools/host_photos_test.py` — fakes for the owner API and the seam, the new checks, mutants, updated surface pins

## Contract

`orb_photos.h` (add):

```c
/* §71.3: the app in this slot, by its registered slug (orb_app_t.slug), or NULL for an empty
 * slot. orb_app_wasm.c answers it from s_slot[slot].app; the host suite scripts it. */
const char *orb_photos_slot_slug(int app_slot);

/* photo_gen for the calling slot: orb_photo_gen() when the slot's app is the engine's owner,
 * 0 otherwise (after the same scope step as every other entry, below). */
int32_t orb_photos_gen(int app_slot);
```

**The scope step** — first thing (after `slot_get`/range checks, before any engine read) in every
public entry the binds reach: `orb_photos_show`, `_glance`, `_swap`, `_ready`, `_nudge`,
`_count`, `_gen`, `_album_count`, `_album_name`, `_album_photos`, `_album_select`:

1. `slug = orb_photos_slot_slug(slot)`; NULL → `ORB_PHOTOS_DENIED`.
2. `orb_photo_owner_is(slug)` → go on exactly as today.
3. Not the owner and `orb_photos_on_glass(slot)` → `orb_photo_use(slug)`; when it answers true
   go on (the index is now this app's, empty until its pass lands: count 0, album_count 1, ready
   NONE, show RANGE — today's answers for an empty index); when it answers false (a page of
   another photo app holds the engine for a moment) → `ORB_PHOTOS_HIDDEN`.
4. Not the owner and off the glass → `ORB_PHOTOS_HIDDEN` (and `orb_photos_gen` → 0), touching
   nothing: no engine read, no `use`, no plane.

`orb_photos_service` and `orb_photos_note_glass` are not bind entries: they do not switch the
owner, and their plane bookkeeping stays as it is.

`orb_app_wasm.c`:
- `orb_photos_slot_slug(slot)`: `slot` in range and `s_slot[slot].app` non-NULL →
  `s_slot[slot].app->slug`, else NULL.
- `imp_photo_gen` returns `orb_photos_gen(slot_index(s))` after `PHOTO_GATE` (no direct
  `orb_photo_gen()` call left in the thunks).
- `wasm_service`, where it already calls `orb_photos_note_glass(slot_index(s), s->on_glass)`:
  when `s->on_glass`, and `!orb_photo_owner_is(app->slug)`, and `orb_svc_grants(app) &
  (1u << CAP_PHOTOS)` → `orb_photo_use(app->slug)` (§71.5: a photo app coming on rebuilds the
  index from its folder at once, not at its first bind). Order the tests so the per-tick cost
  for the owner and for apps without the permission is one strcmp and one mask test — never
  `orb_grant_ok` (it counts and logs).

`orb_svc.c`: beside `orb_photos_release(a->flash_slot)` on a photos revoke, add
`orb_photo_forget(a->slug)`.

`orb_app_install.c` `orb_app_uninstall`: with the other forgets (before the row is removed),
`orb_photo_forget(slug)` — the engine lets go; nothing on the card is deleted (§71.6).

`apps/sdk/orb.h`, the `HIDDEN -7` row: add one sentence — "It is also every photo and album
call's answer (photo_gen answers 0) while the photo index belongs to another photo app: this app
is off the glass, or for a moment while another photo app's page is in use." Keep the enum and
every declaration byte-identical (`orbsdk.py binds` must still pass).

## Behaviour and edge cases (checks in `host_photos_test.py`)

Fakes: `orb_photo_owner_is` reads a scripted owner string; `orb_photo_use` records its calls and
answers a scripted verdict (setting the owner when true); `orb_photos_slot_slug` answers a
scripted slug per slot (NULL for an empty one).

- Owner `aa`, slot 0 = `aa` on glass: every entry answers exactly as before (the existing checks
  stand unchanged); `orb_photo_use` is never called.
- Slot 1 = `bb` on glass, owner `aa`: the first `orb_photos_count(1)` calls `orb_photo_use("bb")`
  once and answers from the (fake) index; subsequent calls do not call `use` again.
- Slot 1 = `bb` on glass, `use` scripted false: every entry answers HIDDEN, `orb_photos_gen(1)`
  answers 0, no engine reader (`ready_row`, `ready_count`, `album_*`, `gen`, plane request) is
  called — count the fakes' calls.
- Slot 1 = `bb` off glass, owner `aa`: every entry answers HIDDEN (gen 0), `use` never called,
  no engine reader called.
- Slot with NULL slug: DENIED, nothing called.
- `album_select` from a non-owner off glass changes nothing in the fake engine's selection.
- Surface pins: `imp_photo_gen` calls `orb_photos_gen`, not `orb_photo_gen`; `wasm_service`
  calls `orb_photo_use` guarded by `orb_photo_owner_is` and `orb_svc_grants`, and never
  `orb_grant_ok`; `orb_svc.c`'s photos revoke calls `orb_photo_forget`; `orb_app_uninstall`
  calls `orb_photo_forget`; `orb.h`'s HIDDEN row carries the new sentence.
- Mutants (at least; each must turn a check red): the scope step removed from one entry (do it for
  `count`, `show`, `album_name`, `gen` — four mutants); the on-glass test inverted; `use`'s false
  answer treated as true; the NULL-slug test removed; `orb_photos_gen` returns `orb_photo_gen()`
  for a non-owner; the revoke's `orb_photo_forget` removed; uninstall's `orb_photo_forget`
  removed; `wasm_service`'s owner test removed (text mutant).

## Acceptance criteria

1. `python3 tools/host_photos_test.py` → exit 0; `python3 tools/host_photos_test.py --mutations` → exit 0, no `MISSED`.
2. `python3 tools/host_photo_test.py` and `python3 tools/host_photo_http_test.py` → exit 0 (step 3's suites still green).
3. `python3 apps/sdk/orbsdk.py binds` → exit 0.
4. `make check-sandbox` → green.

## Out of scope

- The engine internals (step 3's), the routes, the settings page, the image-delete route (step 5).
- Renaming any bind, code, cap or `ORB_PHOTO_SWAP_*` (§71.7); changing a bind's signature.
- Do not modify: `main/gallery/orb_photo.c`, `main/gallery/orb_photo_http.c`, `main/page/`,
  `main/net/`, `apps/` other than `apps/sdk/orb.h`, `tools/orb-manager/`.

## Notes

- Binds run on the LVGL task, in the app's own runtime; the only other path that switches the
  owner is a route's `orb_photo_claim` on the httpd task, which refuses while a photo app holds
  the glass. Say so in the comment above the scope step.
- `wasm_service` runs every tick for the app being served: keep the added work to one strcmp and
  one mask test, no log line.
- Internal RAM: no new statics in internal RAM.
- Comments describe the OS feature generically; the gallery may be named only as today's one
  holder of the permission.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
