# gal7-1: the swap — an animated promotion between the two planes, and the import that names it

Step 1 of gal7. Design: `docs/specs/gal7-design.md` §1 in full, §6 (memory and the ABI), §8's checks
1, 2, 3 and 5. Base: `gal-int`. OS **v1.9.0**, unreleased — this step adds to the line gal6-1 opened,
it does not open a new one.

## 0. The ruling that binds this step

Ruling 24 (gallery-plan §0.5): transitions are **the app's choice, the OS's mechanism**. The app
loads and pre-loads two frames and asks the OS to swap between them; the swap takes a **kind and a
duration**. Which kinds and durations exist is the OS's offer. **The OS never fades on its own.**
Turns stay instant (the glance is a hard cut). This replaces §2.4's "hard cuts" line — that sentence
is amended in step 4, which is where the plan's §2.4 is touched, and not here.

Also binding, and the reason this step is mostly tests: ruling 13 (internal RAM is the cliff), ruling
4 and §0.2 ruling 17 (nothing blocks the render task; the pump between frames is where time goes),
§0.2 ruling 19 (host suites are the proof, with `--mutations`), ruling 21 (the glance is not a
request to show), and ruling 22's precedent for "no third plane".

## 1. Files owned

```
main/gallery/orb_photos.c        the mechanism: the fields, the promotion, trans_start/trans_step/trans_finish
main/gallery/orb_photos.h        the five kind constants, the two ms bounds, orb_photos_swap's declaration
apps/sdk/orb.h                   orb_photo_swap's declaration + contract block, the same constants
apps/sdk/binds.json              "photo_swap": "i(iii)", regenerated with `python3 apps/sdk/orbsdk.py binds --write`
main/app/orb_app_wasm.c          imp_photo_swap's thunk beside imp_photo_show's (~1576) and its row in
                                 the import table beside photo_glance's (~2107)
apps/README.md                   the caps table's photos row (line 377) and the photos section (~567)
tools/host_photos_test.py        the A op, the extended D dump, every check below
```

Nothing else. `main/gallery/orb_photo*.{c,h}` (the worker, the index) and `main/page/**` are not
touched by this step — the transition is the viewer's, and the page server has no idea it exists.

## 2. The mechanism

The pair, the roles and the promotion are already there (§design 1.1): the poll that reports
`ORB_PHOTO_PLANE_OK` exchanges `front`/`back` and `img_present()` repoints the slot's one image
(`orb_photos.c:490-508`). A transition changes that last part only: the promotion is drawn over
`ms` instead of snapped, using a **second `lv_image` over the same two planes**.

`photos_slot_t` grows five fields, in the glass-presentation group at the bottom (`orb_photos.c:70-72`):

```c
    lv_obj_t *img2;             /* the incoming image, live only during a transition */
    int32_t trans_kind;         /* the ask's kind, ORB_PHOTO_TRANS_*; NONE = no intent, none live */
    int32_t trans_ms;           /* the ask's duration, clamped; the animation's whole */
    uint64_t trans_start_us;    /* the promotion's start, on the settle's clock */
    uint64_t trans_until_us;    /* start + ms; non-zero IS the live state */
```

`trans_kind`/`trans_ms` are the *intent* — recorded by the ask, for a pull that has not landed yet —
and `trans_until_us` is the *live* state: `orb_photos_service` looks at that one field and nothing
else to decide whether a slot is animating. All five are zeroed by the cold-PSRAM discipline the rest
of the table already has (`slot_get`'s first touch sets the `-1` sentinels; a cold slot has no intent
and nothing live, which is exactly what init would leave).

`orb_photos_swap(slot, i, kind, ms)` is a thin front over the existing `orb_photos_show`: the same
lock, the same gates in the same order, the same answers, and one extra line before the out-label —
on OK with `kind` legal, `p->trans_kind = kind` and `p->trans_ms = clamp(ms)`; on OK with
`kind == ORB_PHOTO_TRANS_NONE`, both cleared (an explicit hard cut cancels a transition recorded by
an earlier ask, because the newest ask wins). A `kind` outside 0..4 answers `ORB_PHOTOS_RANGE`
before the gates are consulted — the same answer as an index out of range, and no new state code.
`orb_photos_show` itself clears a standing intent (a plain `show` after a `swap` is the app asking
for the cut it had not asked for), and so does `orb_photos_glance`.

At the `ORB_PHOTO_PLANE_OK` branch: when `p->trans_kind != ORB_PHOTO_TRANS_NONE` and the
promotion will be visible (`orb_photos_on_glass` and `pair_held`), `trans_start()` takes the branch
`img_present()` would have taken — roles already exchanged, so `p->front` is the new photo:

- the outgoing `img` is left pointing at the descriptor it already has (the plane that just became
  `back`): the previous photo stays on the glass for the whole transition, which is the promise;
- `img2 = lv_image_create(orb_ui_screen(slot))`, `lv_image_set_src(img2, &p->dsc[p->front])`,
  aligned to the nudge (`lv_obj_align(img2, LV_ALIGN_CENTER, dx, dy)`) so it exactly covers `img`,
  and posed at t=0 for its kind — `image_opa 0` for BLEND/ZOOM, `±ORB_PHOTOS_W` off-centre for a
  slide, `transform_scale_x`/`_y` at 287 with the pivot at (233, 233) for ZOOM;
- `trans_start_us`/`trans_until_us` are stamped from `uptime_us()`, and the settle's own start
  (`orb_photos.c:505-506`) is stamped exactly as it is today — a quick look's 300 ms runs during a
  transition, not after it. Ruling 21 is untouched.

`trans_step(p)` runs from one place: the service pass, right after the orphan reap and the settle's
line (`orb_photos.c:481-486`), before the "nothing in flight" door at line 487. It reads
`uptime_us()` once, takes `t = (now - start) / ms` clamped to 1, and poses both images. When `t`
reaches 1 it calls `trans_finish(slot, p, 1)`.

`trans_finish(slot, p, promote)` is the whole safety story in eleven lines: if `img2`, delete it and
clear the pointer; if `promote`, `img_present(slot, p)` (the repoint plus the nudge, the existing
function, which is also what a `t==1` step needs); clear `trans_kind`, `trans_ms`,
`trans_start_us`, `trans_until_us`. It is **idempotent** (a second call with nothing live does
nothing and deletes nothing) and it is called by every one of these before it touches a plane, an
image, or the in-flight marker: `orb_photos_show`, `orb_photos_glance`, `orb_photos_swap`,
`orb_photos_note_glass(false)`, `orb_photos_release`, `orb_photos_unbind`, `orb_photos_nudge`,
`settle_fire()` before its `orb_photo_plane_request`, the service's `FAIL`, `FREE`/default and
`ABANDON` branches, and the start of the next transition. It is **not** called by `orb_photos_ready`,
`orb_photos_count`, `orb_photos_app_bytes` or `orb_photos_debug`: a query that finishes a transition
is a heisenbug, and an app reading its own state off the glass must not be able to change it.

An interrupted transition finishes **forward**. The photo on the front plane was asked for, and
`shown_idx` already names it; the visible cost of an interruption is a cut, never a black frame,
never a plane torn mid-write, never a dangling `img2`.

## 3. The pose arithmetic, exactly

`W = ORB_PHOTOS_W` (466), `t` the clamped fraction, `opa(t) = (int)(255*t + 0.5)` capped at
`LV_OPA_COVER`:

| kind | in (`img2`) | out (`img`) |
|---|---|---|
| BLEND | `lv_obj_set_style_image_opa(img2, opa(t), LV_PART_MAIN)` | unchanged at cover |
| SLIDE_L | `lv_obj_align(img2, LV_ALIGN_CENTER, W*(1-t), dy)` | `lv_obj_align(img, LV_ALIGN_CENTER, -W*t, dy)` |
| SLIDE_R | `lv_obj_align(img2, LV_ALIGN_CENTER, -W*(1-t), dy)` | `lv_obj_align(img, LV_ALIGN_CENTER, W*t, dy)` |
| ZOOM | `lv_obj_set_style_transform_scale_x(img2, s(t), LV_PART_MAIN)` and the same for `_y`, `s(t) = 287 - (int)(31*t+0.5)`, with `transform_pivot_x`/`_y` = 233 set at creation | unchanged at cover |
| NONE | — no transition at all, the promotion is today's repoint | — |

## 4. The SDK surface

`apps/sdk/orb.h`'s photos block (after `orb_photo_glance`, before `orb_photo_ready`) grows the five
kind constants, the two duration bounds and one import, in the same comment voice as its neighbours —
the block says what every answer means, and this one is a `show()` with one more sentence on it:

```c
/* Kinds for orb_photo_swap; the OS's offer. NONE is a cut, and every other kind
 * is a cut if the panel cannot afford the draw, which it always can at 466. */
#define ORB_PHOTO_TRANS_NONE     0
#define ORB_PHOTO_TRANS_BLEND    1
#define ORB_PHOTO_TRANS_SLIDE_L  2
#define ORB_PHOTO_TRANS_SLIDE_R  3
#define ORB_PHOTO_TRANS_ZOOM     4
#define ORB_PHOTO_TRANS_MS_MIN   80
#define ORB_PHOTO_TRANS_MS_MAX   1500
/* show(i)'s gates, show(i)'s answers, and the promotion is animated: kind over
 * ms, from the frame the pixels land on. kind outside 0..4 answers RANGE and queues
 * nothing. ms is clamped into the window; 0 is a cut whatever kind says. The ask
 * records the transition, it does not run one — the animation belongs to the pull,
 * so a newer request replaces it and a read that fails promotes nothing.
 * A swap to the photo already on the glass in focus answers OK and animates
 * nothing (ruling 14's nothing). */
ORB_IMPORT("photo_swap") int32_t orb_photo_swap(int32_t i, int32_t kind, int32_t ms);
```

`apps/sdk/binds.json` grows `"photo_swap": "i(iii)"` in the photo block — written by
`python3 apps/sdk/orbsdk.py binds --write`, not typed, because `tools/host_photos_test.py` lints that the file
is the firmware's own mirror ("binds.json matches the firmware (107 imports)" is today's line, and it
becomes 108). `main/app/orb_app_wasm.c` grows the wasm3 thunk beside the other photo ones
(`imp_photo_swap`, three `int32_t` args, `CALLER()`, `PHOTO_GATE(ORB_PHOTOS_DENIED)`, one call to
`orb_photos_swap(slot_index(s), i, kind, ms)` — the same six lines `imp_photo_show` is) and its row in
the table beside `photo_glance`'s, `"i(iii)"` and the comment naming the ruling. The SDK's prose for the
photos cap — `apps/README.md`, the caps table's row at line 377 and the section that starts at line 567,
both of which name `photo_glance` today — gains the kinds, the durations, the one-decode cliff restated,
and the sentence that a transition is not a state: `orb_photo_ready()` answers the new index the
moment the promotion is decided, mid-animation or not. Nothing generates that table: the thunk and the row are written,
and the suite that compares `binds.json` with the firmware's own list is what refuses a row without a
thunk or a thunk without a row.

The host build's mirror (`orb.h`'s ORB_IMPORT macro expands to nothing there, as it already does)
needs no new shim, but `tools/host_photos_test.py`'s C fakes do: `lv_obj_set_style_image_opa`,
`lv_obj_set_style_transform_scale_x`, `lv_obj_set_style_transform_scale_y`,
`lv_obj_set_style_transform_pivot_x`, `lv_obj_set_style_transform_pivot_y`, and
`lv_obj_align` for a second object. The suite's LVGL fake is 20 lines today (`host_photos_test.py:227-244`);
give it the two more counters (last opa set, last scale set, and the align's x/y **per object**, since
the `A` op's answer must say what the incoming and the outgoing are each doing) and record
`creates_`/`dels_` as it already does, which is what the uaf and double-delete witnesses ride on.

## 5. Tests — `tools/host_photos_test.py`

One new op letter, `A slot i kind ms`, printing `SWAP <ans>` beside the existing `SHOW`/`GLANCE`, and
the `D` STATE line grows `opa1 opa2 scl2 x1 x2 trans <kind>,<ms>,<left>,<objs>`. The suite's existing
discipline is kept whole: the glass-pool fakes' counters (`allocs_`, `frees_`, `uaf_`, `dangle_`,
`dbl_del`) are read after every op, and every scenario below asserts them. Op `F` (the scripted
`uptime_us`) is the clock the transitions run on, exactly as it is the settle's.

| # | scenario | the check |
|---|---|---|
| 1 | `A0 1 1 400`, `O` (lands), `O` | `SWAP 0`, then `trans 1,400,400,2` — the promotion did not cut: two live images, `opa2 0`, `allocs 2`, `dels 0` |
| 2 | the same, `F +100000`, `O` | mid-pose: `opa2` ≈ 170, `x1` still 0 (BLEND never moves the planes), `trans 1,400,300,2` |
| 3 | the same, `F +400000`, `O` | finished: `trans 0,0,0,1`, `dels 1` (the incoming object deleted once), `x1 x2` back on the nudge, `srcp` names the new front plane, `dbl_del 0`, `uaf 0`, `dangle 0`, and the pair still held (`allocs 2`) |
| 4 | kind 1, `A0 2 1 400` then `X0 3` before the first lands | `SHOW 0` and a `D` that says `trans 0,0,0,1` — a door finished the running promotion synchronously; exactly one image object live; no plane freed under the worker (`frees 0` for a pair that is still held) |
| 5 | kind 1, then `B0 0` (glass off) | the image objects are gone (`dels` up), the pair is orphaned as today, `trans ...,1` — and a `D` after the reap says held 0 with `uaf 0`, which is the witness that nothing was deleted twice |
| 6 | kind 1, then a failing read (`H 1`) at the poll | the promotion went **forward as a cut**: one image, `trans ...,1`, and `pull_idx -1` — no transition left pointing at a dead read |
| 7 | kind 1 while a glance's settle is standing (`G0 4`, `O`, `A0 5 1 400`, `O`, `F +300000`, `O`) | the settle still fired at its 300 ms (`show` for the sharp read, no re-arm), and the glance's own promotion was a cut: a soft quick look never dissolves |
| 8 | `A0 1 9 400` | `SWAP -3` (RANGE), and a `D` that says nothing moved: no image created, no marker cleared, no job posted (`reqs` unchanged) |
| 9 | `A0 1 1 99999`, `A0 1 1 5`, `A0 1 1 0`, `A0 1 0 400` | clamps: 1500, 80, and 0 means a cut; kind NONE with any ms means a cut; each answer 0, each `D` clean |
| 10 | `A0 7 1 400` on a slot with no card (`M 0 0`) / off glass (`S0 0`) | `SWAP -2` / `SWAP -7`, and the gates run in the existing order (HIDDEN before NOCARD before RANGE before NOROOM) — the new call is the old call |
| 11 | two slots animating at once | `A0 …`, `A1 …`, each finishes on its own clock, each with its own single image: 8 slots × 2 images is the worst case and the fakes' `nobjs` bound says so |
| 12 | `NO_GAL_TRANS=1` in the environment | kind 1 is posted and lands as a cut (`trans 0,0,0,1` at once): the escape hatch bites, and the bookkeeping checks above are the ones that matter |
| 13 | `orb_album_select` mid-transition (step 2's op, once it exists) | the selection changes, the pull is abandoned, and `trans_finish` ran at the door: one image, no dangling object. Step 1 leaves this row to step 2, which is where the op is added — say so in the suite's own table |
| 14 | `R` (the debug line) mid-transition | the slot's string carries `t1,350` on the tail the settle's `s<i>` rides, and no tail when nothing is live |

`--mutations` must bite on every row, and the ones that prove the safety rule are not allowed to be
satisfied by a compile failure: at minimum the mutants are "`trans_finish` removed from
`orb_photos_release`" (row 5's `dbl_del`/`uaf` must move), "removed from the FAIL branch" (row 6),
"the deadline check inverted" (row 3 never finishes), "`img2` not created, the src repointed anyway"
(row 1), and "`trans_finish` rolled backward" (row 4's shown index and its `srcp`).

## 6. Gate checks for this step

`make check-sandbox` runs the whole gate, which is the contract. On top of it, design §8's checks 1,
2, 3 and 5 for this file alone: `grep -c "orb_glass_alloc(" main/gallery/orb_photos.c` still 2; the
`ORB_PHOTOS_*` enum in `apps/sdk/orb.h` byte-identical to `gal-int`'s; `grep -n trans_finish` naming
every door §2 lists; and no new `xTaskCreate`, `lv_timer_create` or `esp_timer_*` anywhere in the diff.
The firmware leg builds it (`CONFIG_ORB_SD_ENABLE` and all).

## 7. Ship

Commit on `gal7` after the gate is green, one commit, message naming the ruling and the import:
`gal7-1: orb_photo_swap — the app names the transition, the OS draws the promotion (ruling 24)`.
No bench, no flash, no device (plan §0.2 ruling 19: the device is the orchestrator's).
## 8. Round-2 amendment (ruling 28)

Two lines of this step change when step 6 lands, and they are named here so step 1 is written once.
Neither changes the swap's behaviour at all. The live text of the ruling is `gal7-design.md` §10 and
`gal7-6-stand-still.md`; this section only says where they land in step 1's files.

1. **The seam is declared and stubbed here.** `main/gallery/orb_photo.h` grows one declaration,
   `void orb_photo_page_hit(const char *slug);` — the page server's slug, or NULL when the request
   was not a page's — and `main/gallery/orb_photo.c` grows the no-op definition beside
   `orb_photo_start()`: `void orb_photo_page_hit(const char *slug) { (void) slug; }`. Step 6 moves
   the *body* into `main/page/orb_page_activity.c` and leaves the declaration where it is, because
   the caller is the httpd task and the answer belongs to the gallery (`gal7-6-stand-still.md` §3).
   A step-1 tree with the stub in place behaves exactly as a card that has never served a page: the
   pass gate's fifth argument answers `UINT32_MAX` for quiet, which is the gate step 1 tests against.
2. **`main/CMakeLists.txt` is not this step's.** Step 1 adds no source to the build — the gallery's
   five are already listed. Step 6 adds one (`orb_page_activity.c` to the gallery group, §10 of its
   own spec), which is the only file-adding event in the slice.

The import count moves with this step's one new bind: **107 → 108** (`photo_swap`). Step 2 takes it
to 112 and step 6 to **114**; the ladder is `gal7-6-stand-still.md` §8, and `make check-apps`'s line
is what prints it at every step.
