# gal1 design: the gallery worker — photos on the card, converted to what the dial shows

Slice **G1** of `docs/gallery-plan.md` §3: the OS task that turns the originals in
`/sd/Photos/` into the cache the gallery shows. Design only: this file, the four step specs
`gal1-1`..`gal1-4` and `gal1-chain.json`. No product code here; the steps write it. G0
measured the path on Gold (§4, 2026-11-17) and the bench that measured it (`op=jpeg` in
`h_debug_card_bench`, `main/net/orb_net.c`) becomes this slice's engine — the design moves it,
it does not rewrite it.

## 0. The rulings that bind this slice

- **§0.2 rulings 13-19 stand over every line here.** No internal RAM: the task stack, every
  buffer and `esp_new_jpeg`'s allocator are PSRAM and the `__wrap_jpeg_calloc_inner` /
  `__wrap_jpeg_calloc_align_inner` pair (`main/net/orb_net.c` today, `main/gallery/orb_photo.c`
  after gal1-3) stays, with the `-Wl,--wrap` lines in `main/CMakeLists.txt` untouched (13, 14).
  The worker does no flash operation: no NVS, no OTA — the settings it needs are read for it.
  The card lock is held for one ≤ 32 KB piece at a time, never across a decode, an encode or a
  wait (15); reads may lend a display tile (`display_tile_lend`, `main/display/display.h`),
  **writes never do** — a tile write wedged the card until a power cycle (radar-plan §7.6).
  The worker yields a tick every ~20 ms inside the decode callback, as the bench does (17).
- **Ruling 16 — the USB window, no card, a pulled card:** the worker idles while
  `orb_sd_mounted()` is false or `orb_sd_usb_owned()` is true, and resumes on the next mount
  (`orb_sd_mount_gen()` moves). A file that fails keeps its previous cache copy — every write
  is temp-name-then-rename, the bench's `jb_write` pattern — and is retried later, not forever
  (§5 and §8 below bound the retries).
- **Ruling 7 rewrites an invariant:** the sentence in `main/usb/orb_usb_msc.h` — "the card is
  an install source, never a runtime read path" — becomes the sentence that names the gallery
  as the runtime reader it allows and why giving the card away is still acceptable: the dial
  draws from flash and only the gallery goes dark for the window (§2.3 of the plan).
- **Ruling 8 raises a cap:** `orb_file_src_t.max_entries` (`main/sd/orb_files.h`) widens
  `uint8_t` → `uint16_t`, and every user is checked for an 8-bit assumption in the same change
  (§2.2 "The 255 cap"): the walk's cap compare (`main/sd/orb_files.c`), the declaration in
  `main/app/orb_app_scan.c`, and the `_Static_assert` and the two sources in
  `main/art/orb_theme.c` (whose comment at `orb_theme.h` ~line 69 says the uint8_t bounds it —
  the comment moves, the cap value 128 stays). The gallery declares its own source, sized here:
  **2048** (Q1 below).
- **§2.1 fixes the file set** (ruling 10): `/sd/Photos/` (a, never written by the worker),
  `/sd/apps/gallery/cache/<key>.disc` (b), `<key>.jpg` (c), `<key>.th`, `crops.json`,
  `index.bin`. `<key>.crop.jpg` (d) is the page's, through G3 — the worker only ever deletes a
  stale one (Q3 below). The key derives from name and size, so a replaced file gets a new key.
- **§4's measurements are the budget, not estimates:** ~1 µs per source pixel of decode
  (10-16 s for a 12.5 MP photo), the card at 1.24-1.38 MB/s reading / ~0.8 MB/s writing, 588 KB
  of PSRAM for the conversion with no internal RAM, the dial at 5.7-5.9 fps throughout,
  200 photos ≈ 50 minutes. The encoder's allocations stay wrapped (item 6: unwrapped they took
  internal RAM to 884 B — the cliff); (c) is encoded only at a width that is a multiple of 16
  and no more than 1024 on the long side, because odd widths still moved 1.8 KB at open and a
  1863-wide frame made a 409 KB preview.
- **Nothing can be replaced here:** §4 killed the `esp_new_jpeg` decoder (no resumable block
  mode) and `esp_jpeg`'s fast decode (no faster). The ROM's tjpgd streams the original and is
  the decoder; the original is never read whole.

## 1. What the slice adds, mapped to the plan

| the plan's sentence | this slice | step |
|---|---|---|
| §2.2 "After every mount it walks `Photos/` against `index.bin` and converts what is new" | the worker task, its walk, its index, the merge | gal1-4 |
| §2.2 1. "Stream the original … in 32 KB pieces, taking the card lock for each piece" | the engine's reader, moved from `orb_net.c`'s `jb_in`, lock per piece, read-tile optional | gal1-3 |
| §2.2 2. "EXIF orientation … off the first piece" | `gal_exif_orient()` — the bench's `jb_orient` generalised to all of IFD0 and hardened, host-pinned | gal1-2 (used by gal1-3) |
| §2.2 3. "Decode at the smallest tjpgd scale whose cropped region still spans ≥ 466 px" | `gal_scale_for()` (auto and saved crops) | gal1-2 (used by gal1-3) |
| §2.2 4. "discards blocks outside the crop and box-filters … a band of 24 rows of sums … 588 KB" | the band + plane, moved and generalised to a saved crop's rect and `rot` | gal1-2 (band), gal1-3 (driver) |
| §2.1 (b) "the display copy cut to the disc" + §2.5's re-render | (b) = a 48 B header + the 466 rows cut to `orb_disc.h`'s spans, written to a temp name and renamed; re-render on crop change (ruling 11) through `orb_photo_request()` | gal1-2 (format), gal1-3 (writer), gal1-4 (trigger) |
| §2.2 "96×96 thumbnail" | `.th`, the bench's box off the plane, temp + rename | gal1-3 |
| §2.1 / §4 item 6 "(c) … encoded from the decode's own rows" | the block encoder fed 16-row RGB888 strips, gated to width×16 and ≤ 1024, only when `<key>.jpg` is missing | gal1-2 (geometry), gal1-3 (encoder) |
| §2.2 "What it cannot read … is listed … with the reason, never retried every pass" | `index.bin` rows carry status + reason + fails; `gal_classify()` maps tjpgd's `JDR_*` and the first bytes to a reason | gal1-2 (classify, codec), gal1-4 (policy) |
| §2.5 ruling 11 "re-render one photo when its crop changes, as an entry point G3's route will call" | `orb_photo_request(name)` posts to the worker's queue | gal1-4 |
| §2.1 "a replaced file gets a new key and its stale copy is pruned" | key from FNV-1a over `name\0size`; the pass prunes cache files whose key no row names | gal1-2 (key, merge), gal1-4 (pruning pass) |
| §0 ruling 8, the 255 cap | `max_entries` to `uint16_t` + every user audited + the gallery's source registered | gal1-1 (type), gal1-4 (declaration) |
| §0 ruling 7, the invariant | `orb_usb_msc.h`'s comment rewritten to name the gallery reader and the rebooted window | gal1-1 |
| §4 "the bench … lives in the http file only because it was a bench" | the door stays, rewritten to drive the shipped engine on one named file, JSON fields kept | gal1-3 |
| §2.3 `photos` cap and imports, two planes, no-card screen | **not here** — the API below is the seam; G2 implements the imports on it | — |

## 2. Module layout

New directory `main/gallery/`, on the include path (`INCLUDE_DIRS` gets `"gallery"`), with two
translation units and two headers:

- `main/gallery/orb_photo.c` / `.h` — the device half: the task, the queue, the walk, the
  index, the stream reader, the decode driver, the writers, the bench entry. Everything that
  touches the card, FreeRTOS or the encoder. Compiled only by `idf.py`; the host suite never
  pretends to run it.
- `main/gallery/orb_photo_fmt.c` / `.h` — the pure half, the pattern of `main/net/orb_geo.c`:
  no IDF includes, compiled as is by gcc. The key, the EXIF/marker sniff, the failure
  classification, the crop geometry and scale choice, the preview geometry, the (b) header,
  the `index.bin` codec, the crops.json finder, the band accumulator, the disc cut and the
  walk/index merge. `tools/host_photo_test.py` compiles it (plus `main/app/orb_json.c` for the
  crops.json finder) and owns every one of these as a pinned, mutated verdict (ruling 19).

What moves out of `main/net/orb_net.c`: the whole G0 bench block, from
`/* ---- gallery-plan G0: one photo` to the end of `jb_bench`, **including** the
`__wrap_jpeg_calloc_inner` / `__wrap_jpeg_calloc_align_inner` pair and its `s_jpeg_internal`
flag (the linker `-Wl,--wrap=` lines in `main/CMakeLists.txt` do not move — they name symbols,
not files). The bench's `jb_t` becomes the engine's `gal_job_t`, `jb_in/jb_out/jb_flush/
jb_put/jb_enc_strip/jb_write` become the engine's stream reader, callback, band flush, pixel
map, strip feed and writer. `orb_net.c` keeps only `h_debug_card_bench` and its `op=write|read|
idle` half unchanged; `op=jpeg` parses the same query parameters, calls
`orb_photo_bench(req_params, out, outsz)` in the module, and sends what comes back
(`send=1`/`send=2` still stream the plane / the preview out of the response, via a callback the
door passes — the module knows nothing about httpd). `#include "rom/tjpgd.h"` and
`"esp_jpeg_enc.h"` move with the code into `orb_photo.c`.

`main/CMakeLists.txt`: `"gallery/orb_photo.c"` and `"gallery/orb_photo_fmt.c"` join `SRCS`,
`"gallery"` joins `INCLUDE_DIRS`. No new Kconfig option: the worker compiles under the existing
`CONFIG_ORB_SD_ENABLE`, the door under the existing `CONFIG_ORB_DEBUG_HTTP`, and
`sdkconfig.defaults` already sets both (ruling 18).

`main/main.c`: `orb_photo_start()` is called on the boot ladder directly after the
`orb_sd_init()` / `orb_app_scan_init()` block, inside the same `#if CONFIG_ORB_SD_ENABLE` —
after the card's driver is up (so a first pass can run) and after jobs (the ladder order the
`orb_jobs.h` note demands). It creates nothing but the task and its queue; it reads no card,
so it costs no boot time on a board with no card.

## 3. The task

One task, the worker, built the way `main/stage/orb_live_work.c` and `main/app/orb_app_net.c`
build theirs — the pattern the internal-RAM note makes mandatory
(`gorb-os-internal-ram-under-clock`):

- **Stack:** 8192 B from `heap_caps_malloc(MALLOC_CAP_SPIRAM)`; the engine calls tjpgd, which
  carries its own state machine through the callbacks, and the httpd task that ran the bench
  was 8 KB. The TCB is `heap_caps_calloc(MALLOC_CAP_INTERNAL)` as every other static task's
  is; those few hundred bytes are the slice's whole new internal allocation — the same cost
  `blobio`, `map` and `livework` already pay.
- **Priority 1** — beside `blobio` (`IO_PRIO 1`), under `livework`, the map and the app-net
  (all 2) and far under the LVGL task (5): ruling 17's "low priority", and a 15 s conversion
  must never delay a frame — §4 measured 5.7-5.9 fps with the same code paced on the httpd task.
- **Core:** `tskNO_AFFINITY`, like the map task. It sleeps in the queue anyway.
- **Queue:** 16 small jobs in PSRAM (`xQueueCreateStatic`, control block internal, the
  livework pattern). Job kinds: `WAKE` (re-walk and serve), `ONE` (one named file — a request
  from G3's crop route, G2's convert-on-demand, or the door), and the timeout itself.
- **Loop:** wait on the queue with a 60 s timeout (the periodic re-walk below); on waking, if
  not mounted, or `orb_sd_usb_owned()`, or `orb_sd_share_held()` → park (a 3 s delay, no card
  work; ruling 16 — the window ends at a reboot, and the reboot ends the window). The engine
  yields a tick every 20 ms of work inside the decode callback, the bench's `jb_out` lines kept
  verbatim, and yields between files. `orb_sd_write_idle_ms()` under 1000 ms (an upload in
  flight — the file manager, an MTP copy) defers the whole pass, not the file: §2.12's measured
  "2-3× slower beside a writer" applies to the worker's reads and the writer's alike.
- **When it wakes:** (i) boot, once the card is mounted — `orb_sd_ensure_mounted()` is its own
  first act, so a boot with the card in converts without being asked; (ii) every mount: it
  keeps the last `orb_sd_mount_gen()` it served and a changed generation means re-walk (this
  covers a re-insert, an `orb_sd_remount()`, and the reboot that ends a USB window);
  (iii) `orb_photo_request(name)` / `orb_photo_invalidate()` posted by G3's routes, G2's show,
  or the door; (iv) every 60 s idle, a cheap generation + write-idle check; (v) the full
  re-walk every `ORB_GAL_RESCAN_S` = 600 s even with nothing else moving — that is how a photo
  copied in over the MTP share (same mount, so no generation change) gets seen without hooking
  `orb_usb_mtp.c`. The walk is one `opendir`/`readdir` pass, **the lock released every 64 entries**
  (orchestrator's amendment, ruling 15: `orb_files.c`'s single hold suits a folder of a few
  themes, not 2048 photos, and the theme cache's page reads wait behind it); the `DIR` keeps its
  place across holds;
  §4's measured reads put a few-thousand-entry listing at well under a second, and it yields
  between files, so ruling 15's piece rule is not bent by the listing.
- **Before each file:** the PSRAM gate. The budget below (§7) is 904 KB whole; the worker asks
  `heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM)` and does not start a conversion under
  budget + 128 KB slack (fragmentation, and G2's planes will want room: §2.3's rule is that
  the worker waits for room rather than the gallery dropping to one plane). A refused start
  leaves the row pending and retries on the next wake — waiting is not failure.

## 4. On the card: the formats

`ORB_GAL_DIR` is `ORB_SD_BASE "/apps/gallery"`, `ORB_GAL_CACHE` its `/cache`, `ORB_GAL_PHOTOS`
`ORB_SD_BASE "/Photos"`; the worker `mkdir`s the two directories it owns (the bench's lines,
kept) and never creates, writes or deletes anything under `Photos/` (ruling 3).

**The key.** `<key>` is 12 lowercase hex digits: the low 48 bits of FNV-1a 64 over the name as
the walk listed it, a NUL, and the size in decimal — so a rename and a resize both move the
key. Same shape as the themes' 12-hex ids, so G3's validators can treat a key like a theme id.
A 48-bit birthday space against the 2048-file cap collides about once in 1.5 million pairs,
and a collision cannot be silent: two current rows with one key re-render the newer and prune
the older's files, loudly. A replacement that keeps both name and size is not detected — by
design: §2.1 chose name+size as the identity, and the force path is `orb_photo_request()`,
which is exactly what a crop save does.

**(b) — `<key>.disc`: a 48-byte header, then the disc.** The 466 RGB565 rows in order, each
row exactly the span `orb_disc_span(y)` derives — `main/art/orb_disc.h`'s rule, never a circle
of the module's own — no padding. 171,868 pixels = **343,736 bytes** of payload, and file size
must equal header + payload exactly. Little endian:

```
off  what
0    magic "GAL1"                       — a wrong file reads as nothing
4    u8  format, 1                      — a reader that is not v1 refuses, it does not guess
5    u8  scale used (0..3)              — diagnostics; the door re-reads it
6    u16 side, 466
8    u32 payload bytes, 343736
12   u32 original's size                — §2.1's identity, the staleness check
16   u32 source width at 1/1, EXIF-rotated
20   u32 source height at 1/1, EXIF-rotated
24   f32 cx        } the crop the render used, §2.5's numbers; an auto render is
28   f32 cy        } cx=cy=0.5, zoom=1, rot=0 with flag bit0 set
32   f32 zoom      }
36   i8  rot (quarter-turns, mod 4)     37  i8 EXIF orientation used (1..8)
38   u8  flags (bit0 = auto)            39  u8 reserved, 0
40   u32 crc32 over bytes 0..39         — the header alone
44   u32 reserved, 0
```

Why a header on a raw pixel dump: the file is read whole by G2 under the dial (~0.33 s at the
measured rate) and never decoded, so every staleness check has to happen before the pixels
reach the glass, cheaply, from the first 48 bytes — the original's size against the row's, the
crop bytes against `crops.json`'s current entry for that name (ruling 11's re-render is
exactly "the saved numbers changed", and comparing floats bit for bit is how a save that
round-trips identically costs no re-render), and the payload count against the file size,
which catches the torn file a rename cannot prevent (FATFS has no journal; §2.2's rename story
promises the previous copy survives a power cut, not that a card written on a laptop is
whole). The version and magic keep the format free to change later without a dial ever drawing
garbage off an old card. The crop echo makes the render self-describing: the door and the page
can ask *what produced these pixels* without asking the worker.

`.th` stays headerless — 96×96 RGB565, exactly 18,432 bytes, §2.1's fixed size; a reader
bounds it with `stat`. `.jpg` is (c), a JPEG like any other, its identity the key.

**`index.bin`** — the worker's own memory, the file the walk is *against*. 32-byte header,
then 80-byte records, at most `ORB_GAL_MAX_FILES` = 2048 of them (≈ 164 KB + header, read into
PSRAM):

```
0   magic "GALI", u8 format 1, u8 flags 0, u16 reserved
4   u32 count                       8   u32 generation (bumps with every change; G2's seed)
12  u32 record bytes, 80            16  u32 crc32 over the record block
20  u32 walk cap when written       24..31 reserved
record:  char name[56] (the FATFS name with extension, validator-passed)
         u32 size · char key[13] · u8 status · u8 reason · u8 fails · u8 reserved
```

`status`: `PENDING 0`, `READY 1`, `UNSUP 2`, `FAILED 3`, `PARKED 4`. `reason`: `NONE 0`,
`NOT_JPEG 1` (no SOI where a JPEG should start, or a PNG/HEIC/GIF signature), `PROGRESSIVE 2`,
`UNSUPPORTED_JPEG 3` (the other `JDR_FMT2`/`JDR_FMT3` cases — §2.2's "can't read here" list),
`TOO_SMALL 4` (below 466 at the smallest decodable scale), `READ 5` (card error), `TRUNC 6`
(`JDR_INP`/`JDR_FMT1`: the file ended wrong — the usual face of a copy interrupted by an MSC
unmount), `WRITE 7`. Every field is bounded on load (magic, version, `count ≤ cap`, record
bytes == 80, crc, names through `gal_photo_name_ok()`, plan ruling 20): the file lives on a card a USB host can
rewrite, so it is parsed as untrusted input, and a refusal falls back to an empty index — a
full re-walk, not a brick. `PENDING` and `FAILED` rows persist; `PARKED` (§6) does; nothing
becomes READY except by a completed rename, so a crash mid-pass costs the pass, not the state.

**`crops.json`** — §2.5's object, read whole (it is KB-scale by construction: one row per
*cropped* photo) through `orb_json`'s streaming tokenizer. The finder is a pure function in
the fmt file: buffer in, `{found, size, cx, cy, zoom, rot}` out, every value bounded —
`zoom` clamped to 1..16 (the editor's story is 1..4; the worker refuses to derive geometry
from a hand-edited `zoom: 0`), `cx`/`cy` clamped to 0..1, `rot` reduced mod 4, a `size`
mismatch dropping the row to auto exactly as the plan rules. Feeding it malformed bytes is a
host-suite job (ruling 19).

**Every write is temp + rename.** `"<path>.tmp"` written in 32 KB pieces under the lock per
piece, then `unlink(target)` + `rename(tmp, target)` inside one final lock hold — the bench's
`jb_write` kept as the module's one writer, and a failed write leaves the old file standing
and the row's reason `WRITE` (ruling 16's "leaves its previous copy"). The pass deletes stray
`*.tmp` files it finds in the cache directory: they are the worker's own litter from a torn
pass, and nothing else writes there.

**Pruning.** The merge output names the live keys (every current row's, including rows that
are only pending). After the conversions the pass lists `cache/` once, the lock released every 64 entries as in
§3, and
unlinks `<key>.<ext>` for any key the merge calls dead — `.disc`, `.jpg`, `.th` and `.crop.jpg`
alike (Q3), plus the stray `.tmp` files and `index.bin` itself is rewritten only when the merge
moved something. That is how a replaced file's old copy and a deleted photo's whole cache go
away without the worker ever remembering the card between passes.

## 5. The conversion path, per file

In the plan's order (§2.2 1-5), the engine as moved:

1. Open the original (`orb_files_path()` on the gallery's registered source, the one path
   builder), read the first 32 KB piece under the lock, and keep `gal_exif_orient()`'s answer
   before tjpgd ever sees the bytes — the bench's peek-to-1-byte-and-rewind trick, kept.
2. Classify the head: `FF D8` at 0 or the walk refuses the name — else `NOT_JPEG`; a SOF2
   marker (or a SOF9/10/11, arithmetic/hierarchical) before SOS — `PROGRESSIVE` /
   `UNSUPPORTED_JPEG`. `gal_classify()` answers from the first piece, host-pinned. A file the
   head cannot classify (a phone's 60 KB of thumbnail APP1) is still tried: tjpgd's
   `jd_prepare` reads through the stream itself, and its `JDR_*` code finishes the
   classification, so a truncated header says `TRUNC`, a wrong standard says the reason.
3. Crop: the saved crop if `crops.json` has one whose `size` matches, else the auto centre
   square (§2.2 "The auto crop"). `gal_crop_rect()` reads the crop's centre on the photo as
   the editor shows it (EXIF orientation, then `rot`), undoes both back to stored pixels, and
   answers the square's source rect at 1/1 in **stored** pixels, clamped inside the frame (a
   square stays a square under all eight symmetries; the band's map does the turning); `gal_scale_for()` picks the largest tjpgd
   scale (most decimation) whose rect still spans ≥ 466 on both axes, so an auto crop of a
   4000×3000 photo decodes at 1/4 exactly as the plan says, and a 3× crop decodes at 1/1
   (§2.5: ~20 s per save, accepted).
4. Decode + band + plane: the bench's `jb_out`/`jb_put`/`jb_flush` with three generalisations
   and no other change — (i) the crop rect replaces the centre square (`sx0/sy0/side` come from
   `gal_crop_rect` and `gal_scale_for`, not from `shortside/2`); (ii) the pixel map composes
   the EXIF orientation with the crop's `rot` (a pure `gal_orient_map()`, table-driven, host-
   pinned against all 32 combinations); (iii) after the last flush the square plane is **cut to
   the disc in place** (`gal_disc_cut()`: row by row the span memmoves forward — a row's disc
   offset never passes its square offset, so no second buffer, and the host suite checks that
   in-place claim byte for byte against a from-scratch pack). Rows are then written as (b)
   behind the header. The thumbnail is boxed off the plane **before** the cut.
5. (c), only if `<key>.jpg` is absent: the 16-row RGB888 strip feed as in the bench, with the
   two §4-item-6 rules the bench proved but did not enforce — `gal_preview_geom()` fits the
   frame to ≤ 1024 on the long side and rounds the width **down to a multiple of 16** (columns box-averaged when the frame is wider than the target, and rows too when it is
   taller, so the encoder gets exactly the `ceil(height/16)` blocks it was opened for; pure,
   host-pinned). esp_new_jpeg answers each accepted block with its size (positive) and
   `JPEG_ERR_OK` only for the frame's last; only a negative answer is an error, quality 75, 4:2:0, a 256 KB output buffer (the measured size at this
   width and quality 80 is 93-176 KB; an overflow leaves the row `READY` (its (b) landed and
   the dial shows it) with reason `WRITE`, fails 1, so the next pass re-converts that one file
   once at quality 60; a second overflow takes fails to 2, the recorded no-(c). A `READY` row
   whose `<key>.jpg` is missing for any other reason is due again (`orb_fx_prev_owed`); the crop
   page then falls back to the
   slow (a) fetch rather than the worker growing buffers). tjpgd's pool stays 4 KB, PSRAM
   (`ws=int` survives only as the door's comparison knob).
6. Write: `.disc` (header + cut rows), `.th`, and `(c)` if encoded — each by temp + rename,
   each under the lock per 32 KB piece, writes plainly (ruling 15: no tile in the write path;
   `jb_write` never lent one and must not start).

A failed file closes its fd, records `FAILED`/reason with `fails+1`, keeps whatever old cache
copy exists, and the pass moves on. Ruling 16's "not forever": `PARKED` after 3 failed passes
at the same size (a save that lands as a different size starts over), and `orb_photo_request()`
un-parks by force — a human or a route asked for this file. `UNSUP` rows are never retried at
the same size either: the reason is in the index, the pass does not re-open the file, and
§2.5's page row says "can't read here (progressive)" straight from the record. G3's list route
reads the index, not the card.

## 6. The public C API (the seam G2 and G3 build on)

Declared in `main/gallery/orb_photo.h`; the row struct is the shape G2's `orb_photo_count/
gen/ready` imports and G3's `list` route read:

```c
esp_err_t orb_photo_start(void);                    /* boot ladder, once */
esp_err_t orb_photo_request(const char *name);      /* re-render one original by name:
                                                       G3's crop save, G2's convert-on-demand,
                                                       the door. Queues; answers at once. */
void      orb_photo_invalidate(void);               /* re-walk: G3 after add/delete-all */
uint32_t  orb_photo_gen(void);                      /* moves when the index moves (G2's import) */
int       orb_photo_rows(orb_photo_row_t *out, int cap);  /* snapshot, walk order (G3's list) */
bool      orb_photo_row_by_name(const char *name, orb_photo_row_t *out);
bool      orb_photo_cache_path(const char key[13], const char *ext /* ".disc" ".th" ".jpg" */,
                               char *out, size_t outsz);   /* G2's show reads (b) with this */
typedef struct {
    char     name[56];        /* the original's name, extension included */
    uint32_t size;
    char     key[13];
    uint8_t  status, reason, fails;
} orb_photo_row_t;
/* the door's entry, the only function here a debug build calls: */
esp_err_t orb_photo_bench(const orb_photo_bench_opts *o, char *out, size_t outsz);
```

The row arrays live in PSRAM beside the index; `rows()` copies under the worker's mutex, so a
reader never walks the card (G2 may call it from the LVGL task — it is a memcpy of a snapshot,
never a card read). The source registration (`orb_files_register("gallery", …)` with
`dir = ORB_GAL_PHOTOS`, `ext = ".jpg"`, `max_entries = 2048`) happens in `orb_photo_start()`
so the table entry exists before any door can ask — and the worker's own walk stays its
`readdir` pass, because it must also *see* the names it will never open (Q2).

## 7. Memory budget, per photo, from §4's figures

Everything below is `MALLOC_CAP_SPIRAM` and allocated per file (the livework "scratch while
used" pattern: the pass holds it, an idle worker holds nothing but its stack):

| what | bytes | §4 / §2.2 provenance |
|---|---|---|
| stream piece buffer | 32,768 | the 32 KB piece that measured 1.24-1.38 MB/s |
| 466×466 RGB565 plane (cut to disc in place after) | 434,344 | the bench's `plane` |
| band of 24 dest rows of sums (`uint16_t [24][466][4]`) | 89,472 | the bench's `acc`; §2.2's "89 KB" |
| tjpgd work pool (`WS`) | 4,096 | the bench's `work`, PSRAM |
| 96×96 thumbnail | 18,432 | the bench's `th` |
| preview strip (1024 × 16 × 3, 16-aligned), only while (c) runs | 49,152 | §4 item 6's "36-48 KB strip", capped by the ≤1024 rule |
| preview output buffer, only while (c) runs | 262,144 | half the bench's 512 KB: 93-176 KB measured at ≤1k |
| **total, worst case** | **904,312** | the base 578,504 matches the bench's measured 588 KB peak (its 512 KB output buffer, halved); Gold held it on 1.0-2.1 MB free (§4 item 1) |

Plus: task stack 8,192 (PSRAM), the queue storage ~1.1 KB (PSRAM), TCB + queue control block
~500 B (internal, unavoidable for a FreeRTOS task and the same kind the existing workers pay).
Index + crops buffers (≈ 164 KB + 64 KB) are per-pass, not per-photo; PSRAM low was 1.04 MB
with everything on the glass (§4 item 1), and the §3 gate (largest block ≥ budget + 128 KB) is
what keeps the worst realistic afternoon — two G2 planes up — honest: the worker waits.
The engine never holds the original whole (§4: a 3-6 MB phone photo does not fit and is not
needed) and never holds the decode whole (the strip is the only copy, §4 item 6).
**Internal RAM moves by 0 B**: the enc-open check §4 item 6 ran (free and largest, before and
after `jpeg_enc_open`) is a field the door still prints, so "0 B at open, multiples of 16"
stays a *measured* claim about the shipped code, not a remembered one.

## 8. States, failures, and the edges

- **No card / USB window / MTP share:** park, no card reads, no index touches; the row of any
  file in flight fails `READ` on the next error and is retried by policy, never by stall
  (ruling 16). The mount generation the worker last served is kept in RAM only — after a boot
  the first pass is a full re-walk against `index.bin`, which is exactly right: the index
  *is* the memory.
- **Card pulled mid-file:** the read returns an error under the lock, the fd is closed under
  its own lock hold (a close on a dead volume is what `orb_sd.c` tolerates), the file records
  `READ`, the old copy still stands (nothing was renamed), the worker parks with everything
  else. No task stalls: the engine's read error breaks the tjpgd input callback by returning
  short, which tjpgd reports as `JDR_INP` — classified `TRUNC`, retryable.
- **Half-copied file over MTP:** decode fails → `TRUNC` → `fails+1` → up to 3 passes →
  `PARKED`. A re-copy that changes the size is a new key and starts clean.
- **A file that grew/shrank between walk and open:** `fstat` at open names the truth; if the
  size no longer matches the walk's row the pass re-derives the key and proceeds — the walk's
  size is a plan, the header's is the record.
- **`crops.json` unreadable / half-written:** treated as no crops (every photo renders auto);
  the file is the page's and G3's to write atomically; the worker never writes it.
- **Index crc mismatch / version mismatch:** start from an empty index (re-walk), say so once
  in the log. The first rewrite heals it.
- **Two names, one key** (or a `.disc` file already standing at a freshly derived key from a
  card edited elsewhere): the header's size and the row's decide, and the loser re-renders.
  The suite pins the merge's tie-break order so it is deterministic.
- **A 0-byte or directory entry in `Photos/`:** `gal_photo_name_ok` or a zero size filters it;
  directories are skipped by the walk.
- **Names FATFS listed that the photo rule refuses** (plan ruling 20: a leading dot, a
  high byte, one of FAT's forbidden characters, a trailing space or dot, over 55 bytes): not a
  photo, no row. A visible file among them is counted (`orb_fx_walk_name` answers -1) and
  `orb_photo_unnamed()` serves the last walk's count; hidden entries and folders are not.
- **The cap:** a walk stops taking rows at `ORB_GAL_MAX_FILES`; the pass logs it and G3's list
  will say "2000 of N" the way `counted` already lets other sources say it. The first 2048 in
  directory order convert; the rest wait for a deletion, which is honest for a first cut.
- **Yield accounting:** the door still reports `yield_ms`/`yields`; the fps line is still
  measured around the run (`display_frames()` before/after), because §4's ruling-17 evidence
  came from those two lines and the shipped code must keep being checkable against them.

## 9. The bench door, rewritten

`GET /api/v1/debug/card_bench?op=jpeg&path=REL[&scale=…][&chunk=…][&tile=1][&write=0]
[&send=1|2][&prev=0][&q=…][&ws=int][&encmem=int]` keeps every field of its JSON object — the
module builds the same line (`orb_photo_bench`), the door parses, checks `path` for `..`,
refuses an unmounted card, and answers. The differences are exactly two, both honest to "a
bench measures the shipped code": the conversion it times is the worker's entry with the door's
overrides, so `write=1` lands the cut `.disc` + `.th` (+ `(c)` by the new rule) at the key's
names in `cache/`, not at `bench.565` — what the door writes is what the dial will read; and
the module, not `orb_net.c`, owns `rom/tjpgd.h`, `esp_jpeg_enc.h` and the wrap pair.
`ws=int`/`encmem=int` stay as comparison knobs (the wraps take them, exactly as today). The
door stays inside `CONFIG_ORB_DEBUG_HTTP` and `orb_net.c` loses the right to know what a JPEG
is. The other ops (`write|read|idle`) do not move.

## 10. Host suites, and what each pins (ruling 19)

**`tools/host_photo_test.py`** (new; extends across steps 2-4) compiles
`main/gallery/orb_photo_fmt.c` + `main/app/orb_json.c` as is, with a C driver and a MUTATIONS
list whose run prints `mutants caught N/N` and fails on any `MISSED` line:

- **key** — name/size sensitivity, 12-hex lowercase form, FNV vectors pinned from python.
- **EXIF** — the bench's parser cases plus the hardened ones: `ifd` past the buffer, count
  past the buffer, tag rows overlapping the tail, big/little, orientation values 0 and 9,
  truncated APP1 at every boundary — every refusal is a bounds answer, never a read.
- **classify** — synthetic heads for SOI, SOF2, SOF9, PNG's APPE0, the HEIC brand bytes, and
  each transient `JDR_*` code.
- **crop geometry** — auto square at the four §4 aspect families; saved crops at zoom 1/2/4
  with centres clamped at the frame edges; the scale table against §2.2's example (4000×3000
  auto → 1/4) and §2.5's (the same photo at zoom 3 → 1/1); a crop whose rect at every scale is
  under 466 → `TOO_SMALL`; the EXIF×`rot` composed map, all 32, against a python reference.
- **preview geometry** — the ≤1024 fit, the floor-to-16 width, the strip size, and the exact
  box-average for a frame wider than the target (python reference on a ramp).
- **(b) header** — pack/parse round trip, crc bite, staleness verdicts (size, crop bits,
  payload, version).
- **disc cut** — `gal_disc_cut()` in place versus a from-scratch pack on seeded rows, and the
  byte count against `host_disc_test.py`'s own rule (171,868 px: the two suites must not
  disagree about the disc).
- **index codec** — write/read round trip, every bound on load (oversize count, short buffer,
  bad crc, bad names inside records), the generation bump.
- **merge** — the five transitions (new / same key / replaced (new key) / gone / parked) and
  the prune set on synthetic walks, including two names with one key.
- **crops finder** — §2.5's verbatim row, the clamps, `size` mismatch → auto, malformed docs
  (truncated at every byte length of one fixture), a row for a name the walk never listed.

**`tools/host_files_test.py`** (step 1) gains the widened-field pins: a `_Static_assert` in
the lifted driver that `sizeof(((orb_file_src_t*)0)->max_entries) == 2`, a registration with
`max_entries = 300` accepted, and a mutation on the walk's cap compare
(`kept >= (int)src->max_entries`) that survives only if the operand is still 8-bit — the
compare itself is pinned by lifting the walk's loop guard as text into the driver, the way the
suite already lifts sources, plus a check that every `%u` printf of the field carries its
`(unsigned)` cast (the suite greps the shipped text, the same way its lock lints do).
`host_photo_test.py` carries one text lint of its own for the device half: every
`orb_sd_lock()` line in `orb_photo.c` is within 20 lines of a matching `orb_sd_unlock()` and
no unlock-preceding `while (`/`for (` spans between them — the cheap reading of ruling 15 that
catches a lock held across a loop body, the way `host_sd_test.py`'s lock lint reads
`orb_theme.c`.

## 11. The gate, as commands

Every step's verify runs its own suite, the mutations run, `make check-host`, and a firmware
build from `sdkconfig.defaults` alone in a scratch dir (ruling 18), then restores
`dependencies.lock` if the build touched it. One repo fact shapes the shape:
`tools/host_idle_dim_test.py` reads `build/config/sdkconfig.h` — CI builds into the ignored
`build/` before `make check-host` (`.github/workflows/ci.yml`), so a cold worker's `check-host`
needs the same; the step's verify therefore runs CI's own `idf.py build` first, then the
suite gate, then the mandated scratch build. The shape:

```sh
set -o pipefail
python3 tools/host_photo_test.py                          # (or host_files_test.py, step 1)
python3 tools/host_photo_test.py --mutations | tee /tmp/gal1m.log
  grep -qE 'mutants caught ([0-9]+)/\1' /tmp/gal1m.log && ! grep -q MISSED /tmp/gal1m.log
. /opt/esp/esp-idf/export.sh
mkdir -p /tmp/idf-tools && for f in /opt/esp/tools/*; do ln -sfn "$f" /tmp/idf-tools/; done
IDF_TOOLS_PATH=/tmp/idf-tools idf.py build                # CI's form, into the ignored build/
IDF_TOOLS_PATH=/tmp/idf-tools make check-host PYTHON=/usr/bin/python3
IDF_TOOLS_PATH=/tmp/idf-tools idf.py -B /tmp/gal1-build \
    -D SDKCONFIG=/tmp/gal1-build/sdkconfig -D SDKCONFIG_DEFAULTS=sdkconfig.defaults build
git checkout -- dependencies.lock                          # if the build touched it
```

(The `IDF_TOOLS_PATH` mirror is this image's read-only `/opt/esp/tools`: the component manager
wants `root_managed_components/` under it and gets `PermissionError` without the mirror. And
`PYTHON=/usr/bin/python3` on the `check-host` line because `export.sh` puts the IDF virtual-env
python first on PATH, and that venv has no PIL — four suites die on `ModuleNotFoundError`
through it and pass through the system python (the Makefile's `PYTHON ?= python3` is made for
this). The plain commands above are CI's forms, and both builds were verified green with the
mirror from this very worktree, 2026-11-18: "Project build complete", `git status` clean after.
`make check-host` fails rc 2 without the first build, on the idle-dim suite's missing
`sdkconfig.h` — that is the gate working, not the change.)

Beyond the worker gate, the **orchestrator benches on Gold** (ruling 19: no step touches a
device): the rewritten door on the six §4 photos (same JSON fields, the same 5.7-5.9 fps band,
`internal_after_open - internal_before == 0`), one `write=1` run checked on the card (the
`.disc` at 343,784 bytes, the header's crop echo, a thumbnail that matches), a 200-photo pass
timed (~50 min expected), and a USB window opened mid-pass (ruling 16's story, observed).
Those are the slice's acceptance on hardware; nothing here pretends a sandbox can stand in.

## 12. What waits for later slices (the seams, named)

- **G2** implements §2.3's `orb_photo_count/gen/show/ready` imports on §6's API: `count` is
  `rows()` counted over READY rows, `gen` is `orb_photo_gen()`, `show` is `orb_photo_cache_path
  (key, ".disc")` into a plane on its own reader, and the two-plane and progress-ring rules are
  the plan's §2.3, including the plane-vs-worker PSRAM negotiation this slice's §3 gate serves.
  The no-card screen reads `orb_sd_mounted()`/`orb_sd_why()` directly.
- **G3**'s routes (§2.6): `list` reads `rows()`; `crop` writes `crops.json` + (d) by temp +
  rename and calls `orb_photo_request(name)`; `add` writes (a)/(c)/(d) and the last part calls
  `orb_photo_request()` too — (c) arriving from the page means the worker's "encode (c) if
  missing" test simply finds it there; `delete`/`delete-all` remove originals and call
  `orb_photo_invalidate()` (the prune does the cache).
- **G4/G5/G6** (the app, app pages, the page) need nothing from G1 beyond G3's routes and G2's
  imports. Ruling 12's 2048-px uploads make the §5 preview rule (~1k encode from a ≤2048
  original at 1/2) the normal case, not the edge.
- The hub-side conversion of what the orb cannot read (§5 "Open") stays open; the index's
  `UNSUP` rows are the hook it would grow from.

## 13. Steps

| step | one coherent change | hard |
|---|---|---|
| gal1-1-widen-cap-and-invariant | `max_entries` → `uint16_t` with every user audited; `orb_usb_msc.h`'s comment rewritten (rulings 7, 8) | yes — it guards the listing cap |
| gal1-2-photo-formats | `orb_photo_fmt.[ch]` (all pure logic, §4/§5's functions) + `tools/host_photo_test.py` part 1 | yes — untrusted bytes in, geometry out |
| gal1-3-engine-and-door | `orb_photo.[ch]`: the moved engine, the writers, the cut, (c) by the new rule; the door rewritten onto it; the bench block leaves `orb_net.c` | yes — the decode/encode driver |
| gal1-4-worker-and-index | the task, walk, merge, index, pruning, policy, source registration, boot-ladder start, the G2/G3 API surface | yes — parses the index off the card |

Each under ~1500 lines and ~90 minutes; the order is the dependency (2 before 3 before 4; 1
independent). `gal1-chain.json` names them with the verifies of §11.

## 14. Owner questions

Options picked below; a step that disagrees is wrong, an owner who overrules moves the step.

1. **The gallery's walk cap** — §2.2 makes the size a G0 leftover ("sized from what one walk
   of `Photos/` costs", and G0 benched a single file). **Pick: 2048** — 128 KB of index at
   80 B/row, 34 min of first-pass patience at §4's rate for the whole pile, and a `counted`
   line that lets the page say "2048 of 3000". *(marked)*
2. **How the worker sees non-JPEGs at all** — an `orb_files` source lists one extension, and
   §2.2's "can't read here" rows (PNG, HEIC) need names the walk never opens. **Pick: the
   worker's walk is its own `readdir` pass** over `Photos/` (it lists every validator-passing
   name and files the rest as `NOT_JPEG`), and the registered `.jpg` source with the 2048 cap
   stands for G3's routes and the rule ruling 8 spells. *(marked)*
3. **Does pruning delete a stale `<key>.crop.jpg` (d)?** It is the page's file, but it lives in
   the cache and dies of the same staleness. **Pick: yes, prune it with the rest** — otherwise
   the only way it ever leaves the card is `delete-all`, and a replaced photo would show the
   page a crop of its dead self. Uninstall's offer (§2.7) stays G3/G4's. *(marked)*
4. **MTP-copied photos with no generation change** — hooking `orb_usb_mtp.c` to poke the
   worker is one line in someone else's file. **Pick: the 600 s periodic re-walk (§3) is the
   answer for G1**; if the owner wants MTP adds as instant as MSC's reboot, that is a later
   slice's one line. *(marked)*
5. **The (c) output buffer at 256 KB** (§7) halves G0's 512 KB; if an encoder ever fills it the
   photo simply has no (c) until a bench names it. **Pick: 256 KB, skip-and-log on overflow.** *Orchestrator's call: 256 KB at quality 75; an
   overflow re-converts that file once at quality 60 on the next pass, and only a second
   overflow skips (c) — a detailed photo should still get a preview.*
   *(marked)*

