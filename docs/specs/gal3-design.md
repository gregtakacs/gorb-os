# gal3 design: the gallery's routes

Slice **G3** of `docs/gallery-plan.md` §3: the HTTP routes of §2.6, on G1's worker
(`main/gallery/orb_photo.[ch]`, `orb_photo_fmt.[ch]`). Five steps, `gal3-1` .. `gal3-5`, run by
`gal3-chain.json`. This file is the contract every step reads; a step spec adds only what is its
own. Where this file and a step spec disagree, this file wins.

## 0. What binds this slice

- Plan rulings §0 (1-8), §0.1 (9-12), §0.2 (13-19) and §0.3 ruling 20. In particular: no
  internal RAM (13), no flash operation on any path here (14), the card lock held for one
  ≤ 32 KB piece and never across a network wait, a decode or a sleep (15), the USB window owns
  the card and a route answers rather than waits (16), CI builds from `sdkconfig.defaults` (18),
  host suites with `--mutations` are the proof (19), photo names per ruling 20, percent-decoded
  exactly once.
- Ruling 3: the orb never rewrites an original. `part=orig` never replaces an existing file;
  only `delete` and `delete-all` (the owner's own presses) remove originals.
- **No auth (owner, verbatim): "don't worry about the auth check for now. We'll have it
  designed."** No auth, tokens, login or origin checks. Exactly one named seam,
  `gal_http_allowed()` in `orb_photo_http.c` (§6), called first by every handler, which answers
  `true` today.
- **No CORS / page-origin logic.** Slice G5 (a parallel lead) serves app pages sandboxed and owns
  the cross-origin rule for `/api/v1/apps/<slug>/…`. G3 adds no `Access-Control-*` header, no
  `OPTIONS` handler, no `Origin` check. The handlers live in their own file and `orb_net.c` gets
  the smallest diff possible (one include, one call, the handler cap), so G5's merge stays clean.
- **No device.** Nothing here flashes, resets or reaches an orb. The orchestrator benches on Gold.

## 1. G1 facts this slice builds on (read 2026-11-18, `gallery` dc1528b6)

- `crops.json` and `index.bin` live in **`/sd/apps/gallery/cache/`** (G1's `gal_cache_file()`),
  not in `/sd/apps/gallery/` as plan §2.1 drew them. G3 follows the code: the worker reads
  `cache/crops.json`, so that is what G3 writes.
- The worker's pass **unlinks every `*.tmp` in `cache/`** (`gal_prune_run`). A route's temp file
  in `cache/` could be deleted under it mid-upload. So G3's temps live in their own directory,
  **`/sd/apps/gallery/up/`**, which the worker never lists (§2).
- The worker's walk skips any name containing `.tmp` (`orb_fx_walk_name`): an upload name
  containing `.tmp` would never show, so uploads refuse it.
- `orb_json` cuts keys at 31 bytes (`ORB_JSON_KEY_MAX`) and G1's `gal_crop_json_find` skips a
  cut key. crops.json is keyed by photo name and names run to 55 bytes, so **a crop for any name
  over 31 bytes is never found** — a Pixel `PXL_20261117_142233123.PORTRAIT.jpg` is 35. G3 moves
  crops.json to format 2 (§3), where the name is a string value (`ORB_JSON_STR_MAX` 95 holds 55).
  No card holds a format-1 crops.json: nothing wrote one (the worker never writes it).
- G1's finder is one linear scan per call and the worker calls it once per row: with up to 2048
  crops in a ~340 KB file that is minutes of tokenizing a pass. Format 2 is parsed once into a
  sorted table and looked up by binary search, by the worker and by the list route alike.
- `gal_read_file` reads a file whole under one lock hold; at 340 KB that breaks ruling 15. It
  moves to 32 KB pieces, one hold each (gal3-1).
- `orb_photo_request()` keeps its pending slot until the pass that serves it **ends**, so a
  request for a name whose conversion is already running collapses into it and the new crop
  never renders until the next pass. gal3-2 releases the slot when the job is **taken**.
- There is no crops lock: the worker reads crops.json and nothing wrote it. gal3-2 adds one.
- The httpd server has one task (`max_open_sockets` 5, `recv_wait_timeout` 30 s,
  `stack_size` 8192 internal, `max_uri_handlers` 76 with 73 textual routes in `orb_net.c`).
  Handlers never run concurrently; a second request waits for the first to return.
  `tools/host_tz_test.py` counts `{ .uri = "` textually in `orb_net.c` against the cap.
- `HTTPD_MAX_URI_LEN` is 1024 in `sdkconfig.defaults`; ESP-IDF's httpd sets `content_len` 0 for a
  chunked request body.

## 2. The card

```
/sd/Photos/<name>                         (a) originals; G3 writes only a new name, never over one
/sd/apps/gallery/cache/<key>.jpg          (c) the page's preview (part=preview) or the worker's
/sd/apps/gallery/cache/<key>.crop.jpg     (d) the page's crop image (part=crop); only G3 writes it
/sd/apps/gallery/cache/crops.json         format 2 (§3); only G3 writes it
/sd/apps/gallery/cache/index.bin          the worker's; G3 never writes, reads or deletes it except
                                          in delete-all, which removes the whole cache
/sd/apps/gallery/up/orig.tmp              G3's temps: one per part kind, fixed names (one upload
/sd/apps/gallery/up/preview.tmp           at a time: httpd has one task), plus crops.json.tmp.
/sd/apps/gallery/up/crop.tmp              The worker never lists this directory.
/sd/apps/gallery/up/crops.json.tmp
```

`<key>` is always `gal_key(name, size)` with `size` the original's **current** `stat` size: the
same derivation the worker uses, so a route and the worker agree on a key without asking each
other. Every write is temp in `up/` then, under **one** hold, `unlink(target)` (when allowed) +
`rename(temp, target)`; FAT's rename does not replace, and moving between directories of one
volume is a FatFs rename. A failed or aborted write closes and unlinks its temp; the target is
untouched. Writes are plain `write()` from a PSRAM buffer: never through a lent display tile.
Every write piece calls `orb_sd_note_write()` first, so the worker's write-idle gate stands aside
while an upload runs.

## 3. crops.json format 2 (gal3-1)

The canonical document, byte for byte (rows sorted by `strcmp` of name, one per line):

```
{"v":2,"crops":[
{"name":"IMG 1.jpg","size":4183552,"cx":0.620000005,"cy":0.409999996,"zoom":2.29999995,"rot":0},
{"name":"PXL_20261117_142233123.PORTRAIT.jpg","size":5800000,"cx":0.5,"cy":0.5,"zoom":1,"rot":3}
]}
```

`{"v":2,"crops":[` `\n`, then the rows joined by `,\n`, then `\n]}\n`. The empty document is
`{"v":2,"crops":[\n]}\n`. Floats are printed `%.9g` of the stored `float` (nine significant
digits round-trip every float, so a value read back is bit-identical to the one written, which
is what (b)'s header echo compares). `size` is `%u` (`PRIu32`), `rot` one digit. Names pass
`gal_photo_name_ok` so they hold no `"`, `\` or control byte, but the emitter escapes `"` and `\`
anyway. `ORB_GAL_CROP_ROW_MAX` is 168 bytes per row including its `,\n` (the worst case — a
55-byte name, size 4294967295, three `%.9g` floats of 15 characters — is under it; the suite
proves the bound), and `ORB_GAL_CROPS_MAX` = `64 + ORB_GAL_MAX_FILES * ORB_GAL_CROP_ROW_MAX`
(344,128 B) is the file cap both the reader and the writer use.

**The reader's rules** (what `gal_crop_json_find` did, moved to format 2): the document must
tokenize whole through `orb_json` to its END (an error anywhere = no crops at all); the root is an
object with `"v": 2` (any other or no `v` = no crops) and `"crops"` an array; every element that
is a flat object with `name` (a string, not cut, passing `gal_photo_name_ok`), `size`, `cx`, `cy`
(numbers) is a row, `zoom` and `rot` optional (1 and 0); anything else in the array is skipped;
members it does not know are ignored; nested containers in a row are skipped. Clamps exactly as
G1: `size` outside 0..2^32-1 reads 0; `cx`, `cy` to [0, 1]; `zoom` NaN/below 1 → 1, above 16 → 16;
`rot` outside ±1e6 → 0, then mod 4 into 0..3. **The first row for a name wins**; later duplicates
are dropped. `auto_crop` is false on every row (an auto crop has no row).

**The strict domain** (`gal_crop_ok`, what a route may save; the writer refuses anything the
reader would have to clamp): `size` ≥ 1; `cx`, `cy` finite in [0, 1]; `zoom` finite in [1, 16];
`rot` in 0..3; `auto_crop` false.

Pure API, added to `main/gallery/orb_photo_fmt.h` (gal3-1):

```c
#define ORB_GAL_CROPS_VERSION 2
#define ORB_GAL_CROP_ROW_MAX  168
#define ORB_GAL_CROPS_MAX     (64u + (uint32_t)ORB_GAL_MAX_FILES * ORB_GAL_CROP_ROW_MAX)

typedef struct {
    char       name[ORB_GAL_NAME_MAX];
    gal_crop_t crop;                  /* clamped as read; crop.size is the row's size */
} gal_crop_ent_t;

/* rows a parse would keep, or -1 for a document the reader refuses whole */
int    gal_crops_count(const char *buf, size_t len);
/* parse into ents (at most cap), first row per name wins, sorted by strcmp(name);
 * answers the count kept, or -1 for a refused document (ents untouched past what it wrote) */
int    gal_crops_parse(const char *buf, size_t len, gal_crop_ent_t *ents, int cap);
/* binary search in a sorted table; NULL when name has no row */
const gal_crop_ent_t *gal_crops_lookup(const gal_crop_ent_t *ents, int n, const char *name);
/* the strict domain above */
bool   gal_crop_ok(const gal_crop_t *c);
/* replace or insert (crop != NULL) or remove (crop == NULL) name's row, keeping the table
 * sorted; answers the new count, or -1 (table unchanged) for a name gal_photo_name_ok refuses,
 * a crop gal_crop_ok refuses, or an insert into a full table (n == cap) */
int    gal_crops_put(gal_crop_ent_t *ents, int n, int cap, const char *name, const gal_crop_t *crop);
/* the canonical document; answers its length, or 0 when cap is too small (nothing promised in out) */
size_t gal_crops_emit(const gal_crop_ent_t *ents, int n, char *out, size_t cap);
```

`gal_crop_json_find(buf, len, name, out)` keeps its G1 signature and semantics (`out->size` in is
the identity, 0 = any size; false = no crop, `out` untouched) and reads format 2 by the rules
above. The worker stops calling it per row: once per pass it loads the table (`gal_crops_count`,
an exact PSRAM allocation, `gal_crops_parse`, the document freed at once) and looks rows up with
`gal_crops_lookup` plus the same `size` identity check. Behaviour per row is identical to the
finder's; the suite proves it on the same fixtures.

## 4. The worker seams (gal3-2), in `main/gallery/orb_photo.[ch]`

```c
const char *orb_photo_photos_dir(void);   /* ORB_SD_BASE "/Photos" */
const char *orb_photo_up_dir(void);       /* ORB_SD_BASE "/apps/gallery/up" */

/* crops.json: save (crop != NULL, gal_crop_ok) or clear (NULL: back to auto) one photo's row.
 * Under the crops lock (taken within wait_ms, else ESP_ERR_TIMEOUT): read cache/crops.json in
 * pieces (absent = empty; refused = empty, logged once), gal_crops_put, gal_crops_emit into PSRAM,
 * write up/crops.json.tmp in ≤ 32 KB pieces, then unlink + rename into cache/ in one hold.
 * ESP_ERR_INVALID_ARG bad name or crop; ESP_ERR_INVALID_SIZE the table is full (a new name past
 * 2048 rows); ESP_ERR_INVALID_STATE no card or the USB window; ESP_ERR_NO_MEM no PSRAM; ESP_FAIL
 * the card refused. Clearing a name with no row is ESP_OK and writes nothing. Queues nothing: the
 * caller calls orb_photo_request(). */
esp_err_t orb_photo_crop_save(const char *name, const gal_crop_t *crop, uint32_t wait_ms);

/* the crops table for a reader (the list route): the same load the worker does, under the crops
 * lock (wait_ms). Answers the row count with *out a PSRAM array the caller heap_caps_free()s
 * (NULL when 0), or -1 (no card, USB window, no PSRAM, lock not had) with *out NULL. */
int orb_photo_crops_load(gal_crop_ent_t **out, uint32_t wait_ms);

/* Hold the worker off one photo (name) or every photo (NULL), and wait up to wait_ms until it has
 * let go: for a name, until no conversion of that name is running; for NULL, until no pass is
 * running at all. While held the worker starts no pass (NULL) or skips that name (name), and a
 * conversion of a held name stops at its next 32 KB piece as a card read error (READ: retried,
 * never counted as the file's fault). ESP_OK when let go; ESP_ERR_TIMEOUT (the hold stays) when
 * not; ESP_ERR_INVALID_ARG for a name gal_photo_name_ok refuses. The hold lapses by itself
 * ORB_GAL_HUSH_MS (15000) after the last quiesce, so a caller that never resumes cannot stop the
 * worker for good. A second quiesce replaces the first. */
esp_err_t orb_photo_quiesce(const char *name, uint32_t wait_ms);
void      orb_photo_resume(void);
```

The crops lock and the hush state add **no internal RAM**: the crops lock is a `bool` taken and
given under the existing `gal_ix_m` mutex (take = loop {lock ix; if free, mark busy; unlock ix;
else `vTaskDelay(1)`} bounded by wait_ms; the worker's own take waits without bound), the held name
and the converting name are `EXT_RAM_BSS_ATTR` arrays, the flags and deadlines are scalars. Every
read and write of the hush state and of the "pass running" / "converting name" marks happens under
`gal_ix_m`, so a quiesce can never see "idle" while the worker is between its check and its mark.

## 5. Route parsing (gal3-3), pure, `main/gallery/orb_photo_req.[ch]`

No IDF include; compiled as is by `tools/host_photo_http_test.py` beside `orb_photo_fmt.c` and
`orb_json.c`.

```c
/* the raw (still encoded) value of `key` in a query string: 1 found (copied, NUL-ended),
 * 0 absent, -1 the key appears twice or more, the value does not fit cap - 1, or an argument is
 * NULL. Keys match whole ("name" never matches "xname=" or "name2="); "key" with no '=' is a
 * present empty value; '&' separates; nothing is decoded. */
int  gal_q_raw(const char *query, const char *key, char *out, size_t cap);
/* percent-decode exactly once: "%XX" (hex, either case) is that byte; any other '%' (a short
 * escape, a non-hex digit) is false; a decoded 0x00 is false; '+' stays '+'; false when the
 * output does not fit cap (NUL included). "%252F" decodes to the three bytes "%2F", never '/'. */
bool gal_pct_decode(const char *in, char *out, size_t cap);

typedef enum { GAL_Q_OK = 0, GAL_Q_MISSING, GAL_Q_TWICE, GAL_Q_BAD_ESCAPE, GAL_Q_BAD_NAME } gal_qerr_t;
/* name=: present once, decoded once, judged by gal_photo_name_ok. An empty value, or a raw value
 * longer than 3 * 55 bytes, is GAL_Q_BAD_NAME. out is written only on GAL_Q_OK. */
gal_qerr_t gal_q_name(const char *query, char out[ORB_GAL_NAME_MAX]);
/* a name an upload may create: gal_photo_name_ok, ends ".jpg" or ".jpeg" (any case), and holds
 * no ".tmp" anywhere (any case) — the worker's walk would never show it */
bool gal_upload_name_ok(const char *name);

typedef enum { GAL_PART_NONE = -1, GAL_PART_ORIG = 0, GAL_PART_PREVIEW = 1, GAL_PART_CROP = 2 } gal_part_t;
/* part=: present once, decoded once, exactly "orig", "preview" or "crop" (case-sensitive) */
gal_part_t gal_q_part(const char *query);
/* the byte cap of a part: orig 16 MiB, preview 512 KiB, crop 256 KiB; 0 for GAL_PART_NONE */
uint32_t gal_part_cap(gal_part_t p);

typedef enum { GAL_BODY_OK = 0, GAL_BODY_CHUNKED, GAL_BODY_NO_LENGTH, GAL_BODY_TOO_LARGE } gal_body_t;
/* before a byte is read: any Transfer-Encoding header is CHUNKED (whatever Content-Length says);
 * content_len 0 is NO_LENGTH; over cap is TOO_LARGE */
gal_body_t gal_body_gate(size_t content_len, bool has_transfer_encoding, size_t cap);
/* a JPEG starts FF D8 FF: false for fewer than 3 bytes */
bool gal_jpeg_head_ok(const uint8_t *p, size_t n);

#define GAL_CROP_BODY_MAX 256
typedef enum { GAL_CB_OK = 0, GAL_CB_AUTO, GAL_CB_BAD_JSON, GAL_CB_NOT_OBJECT, GAL_CB_UNKNOWN,
               GAL_CB_DUPLICATE, GAL_CB_MISSING, GAL_CB_BAD_VALUE } gal_cb_t;
/* the crop POST's body (§6): strict. On OK/AUTO, out is filled (AUTO: out->size only, auto_crop
 * true); on any refusal *field names the member at fault ("" when none). */
gal_cb_t gal_crop_body(const char *buf, size_t len, gal_crop_t *out, const char **field);

/* JSON string escape of s into out (no quotes added): '"' and '\\' escaped, \n \r \t as escapes,
 * other bytes below 0x20 as \u00XX; answers the length, or 0 when it does not fit (an empty s
 * answers 0 too and writes ""). */
size_t gal_json_esc(const char *s, char *out, size_t cap);
/* the list's words for index.bin's columns (gal_status_t, gal_reason_t); "?" past the enum */
const char *gal_status_word(uint8_t status);   /* pending ready unsupported failed parked */
const char *gal_reason_word(uint8_t reason);   /* "" not_jpeg progressive unsupported_jpeg
                                                  too_small read trunc write */
/* one element of the list's "photos" array (§6), with a leading ',' unless first; crop NULL or
 * a size that is not the row's prints "crop":null. Answers the length, 0 when cap is short. */
size_t gal_list_row(const gal_row_t *row, const gal_crop_ent_t *crop, bool first, char *out, size_t cap);
```

The crop body grammar: one JSON object, nothing but whitespace after it; members only from
`size`, `cx`, `cy`, `zoom`, `rot`, `auto`; a member twice is DUPLICATE (named); any other member, or
a key `orb_json` had to cut, is UNKNOWN (named); a nested object or array, a string, `null` or
`false` as a value is BAD_VALUE (named). Either `{"size":N,"auto":true}` (exactly those two: AUTO) or
all five of `size`, `cx`, `cy`, `zoom`, `rot` with no `auto` (OK). `auto` together with any of
`cx`, `cy`, `zoom`, `rot` is UNKNOWN with field `auto`; otherwise a member short is MISSING, named
by the first missing in the order size, cx, cy, zoom, rot. The checks run in this order: JSON and
object shape, then each member as it comes (UNKNOWN, DUPLICATE, BAD_VALUE), then the auto mix, then
MISSING. Values: `size` an integer 1 ..= 4294967295; `cx`, `cy` finite in [0, 1]; `zoom` finite in
[1, 16]; `rot` an integer 0 ..= 3 — anything else BAD_VALUE (named): `1e999` (infinite), `1.5` for
an integer, `-0.01`, `16.0001`, `4` for rot. A number `orb_json` cannot read (over 39 characters,
`0x10`, `.5`) is BAD_JSON. A body over `GAL_CROP_BODY_MAX` never reaches this function (the gate).

## 6. The routes (gal3-4 reads, gal3-5 writes), `main/gallery/orb_photo_http.[ch]`

```c
/* registers the gallery's routes on the server orb_net.c started; logs each failure by uri.
 * ESP_OK when every one registered. A build without CONFIG_ORB_SD_ENABLE registers none. */
esp_err_t orb_photo_http_register(httpd_handle_t server);
```

`orb_net.c` gains exactly: `#include "orb_photo_http.h"`, one `orb_photo_http_register(s_server);`
after its own registration loop, and `cfg.max_uri_handlers` 76 → 88 with one sentence added to its
comment. The route table is a `static const httpd_uri_t gal_uris[]` in `orb_photo_http.c` with one
`{ .uri = "…", .method = …, .handler = … }` line per route, and `tools/host_tz_test.py`'s count adds
that file's `{ .uri = "` lines to `orb_net.c`'s against the cap.

**Every handler, in this order:** `gal_http_allowed(req)` (the auth seam: answers true today; a
false answer is `403 {"error":"not allowed"}`); `Content-Type: application/json` and
`Cache-Control: no-store` for every JSON answer; the query read (longer than 1024 bytes → 414
`{"error":"the query is too long"}`) into an `EXT_RAM_BSS_ATTR` buffer; the parameters; then the
**card gate**, in this order and before any lock is taken: `orb_sd_ensure_mounted() != ESP_OK` or
`!orb_sd_mounted()` → 503 `{"error":"no card","card":"none"}`; `orb_jobs_busy()` or
`orb_theme_upload_busy()` → 503 `{"error":"the card is busy","retry":"later"}`. (Revised
2026-11-19, usb-sd-msc-plan §15: the gate's first arm, `orb_sd_usb_owned()` → 503
`{"error":"the card is with the computer","card":"usb"}`, is gone — the shared card is a
rebooted, networkless card-reader boot, so no answer was ever reachable; `orb_sd_write_begin()`
refusing the upload's declared write answers the busy 503 instead.) The name errors, for
every route that takes `name=`: MISSING → 400 `{"error":"name is missing"}`; TWICE → 400
`{"error":"name is given more than once"}`; BAD_ESCAPE → 400 `{"error":"name has a bad %-escape"}`;
BAD_NAME → 400 `{"error":"not a photo name"}`. Every body buffer is one PSRAM allocation per request
(`heap_caps_malloc(…, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT)`, freed on every exit); failing it → 503
`{"error":"out of memory"}`. Every card call sits inside `orb_sd_lock()`/`orb_sd_unlock()` with
nothing between them but card calls and memory copies: no `httpd_req_recv`, no `httpd_resp_*`, no
`vTaskDelay`, no `orb_photo_quiesce`, no loop over the network. Responses of file bodies stream in
≤ 32 KB pieces: read a piece under the lock, unlock, then `httpd_resp_send_chunk`.

| route | does | answers |
|---|---|---|
| `GET /api/v1/apps/gallery/list` | the served index (`orb_photo_rows` into a PSRAM snapshot of `ORB_GAL_MAX_FILES` rows), joined with the crops table (`orb_photo_crops_load`, 2000 ms; -1 = every crop null) | 200, streamed: `{"card":"ok","count":N,"cap":2048,"unnamed":U,"gen":G,"photos":[` rows `]}`; a row is `{"name":"…","size":N,"key":"…","status":"ready","reason":"","fails":0,"crop":null}` or with `"crop":{"cx":…,"cy":…,"zoom":…,"rot":…}` (`%.9g`) when the table has the name at the row's size. `count` is what `orb_photo_rows` answered (it may exceed the rows sent, which are min(count, 2048)); `unnamed` is `orb_photo_unnamed()`; `gen` `orb_photo_gen()`. Card gate as above (the list reads crops.json). |
| `GET …/preview?name=` | (c): stat `Photos/<name>` for its size, `gal_key`, `orb_photo_cache_path(key, ".jpg")`, stream it | 200 `image/jpeg`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`; 404 `{"error":"no photo by that name"}`; 404 `{"error":"no preview for that photo yet"}` |
| `GET …/cropjpg?name=` | (d) the same way with `".crop.jpg"` | 200 `image/jpeg` as above; 404 no photo; 404 `{"error":"no crop image for that photo yet"}` |
| `GET …/orig?name=` | (a) `Photos/<name>` streamed | 200, `image/jpeg` when the name ends `.jpg`/`.jpeg` (any case), else `application/octet-stream`; nosniff; 404 no photo |
| `POST …/add?name=&part=orig\|preview\|crop` | one part of a page upload (§7) | 200 `{"state":"written","name":"…","part":"orig","bytes":N,"key":"…","queued":false}` (`queued` true when part=crop's `orb_photo_request` answered ESP_OK); errors in §7 |
| `POST …/crop?name=` body `{"size":N,"cx":…,"cy":…,"zoom":…,"rot":…}` or `{"size":N,"auto":true}` | save the numbers (`orb_photo_crop_save`, 2000 ms) and queue (b) (`orb_photo_request`) | 200 `{"state":"saved","name":"…","crop":{"cx":…,"cy":…,"zoom":…,"rot":…}}` or `"crop":"auto"`, plus `"queued":true\|false`; errors in §7 |
| `POST …/delete?name=` | one photo: quiesce that name (3000 ms), unlink `Photos/<name>`, its four cache files under `gal_key(name, size)` and, if `orb_photo_row_by_name` holds a row with another key, under that key too; its crops row (`orb_photo_crop_save(name, NULL, 2000)`); `orb_photo_invalidate()`; resume | 200 `{"state":"deleted","name":"…","files":K}` (K = files actually removed); 404 no photo (and `orb_photo_invalidate()` still called: a row may be stale); 503 `{"error":"the gallery is busy with that photo","retry":"later"}` when quiesce timed out (nothing removed, resume called) |
| `POST …/delete-all` | the uninstall offer (§2.7), in bounded calls: quiesce every photo (5000 ms), then remove for at most 4 s of wall time, in this order, every regular file in `Photos/` whose name `gal_photo_name_ok` accepts, every regular file in `cache/`, every regular file in `up/`. Folders, hidden names and names the photo rule refuses in `Photos/` stay. | 200 `{"state":"more","photos":P,"cache":C,"kept":K}` when the budget ran out (call again), `{"state":"deleted",…}` when the three folders hold nothing it removes (then `orb_photo_invalidate()` + resume); 503 busy as for delete when quiesce timed out. P, C = files removed by this call; K = entries left in `Photos/` by the rule. |

The directory listing for delete-all holds the lock for one batch of at most `ORB_GAL_WALK_BATCH`
(64) `readdir` entries (G1's pattern: the `DIR` stays open across holds, names copied to a PSRAM
batch), then unlinks each name under its own hold. Only `delete-all` removes more than one photo.
Delete removes exactly `Photos/<name>` and the cache files of that photo's key(s), never a file of
another key. Wall time comes from `esp_timer_get_time()`.

## 7. Uploads and the crop POST (gal3-5)

**`add`**, in order:

1. Name (`gal_q_name`, then `gal_upload_name_ok` → 400 `{"error":"an upload name ends .jpg or .jpeg and holds no .tmp"}`), part (`gal_q_part` NONE → 400 `{"error":"part must be orig, preview or crop"}`).
2. Body gate (`gal_body_gate` with `httpd_req_get_hdr_value_len(req, "Transfer-Encoding") > 0`):
   CHUNKED or NO_LENGTH → 411 `{"error":"a body needs a Content-Length; chunked bodies are refused"}`;
   TOO_LARGE → 413 `{"error":"too large","max":N}`.
3. Card gate (§6).
4. part=orig: `stat(Photos/<name>)` succeeds → 409 `{"error":"a photo by that name is already on the card"}`.
   part=preview|crop: `stat(Photos/<name>)` fails → 404 `{"error":"no photo by that name: send part=orig first"}`; else key = `gal_key(name, st_size)`.
5. Room: `orb_sd_space` free < content_len + 8 MiB → 507 `{"error":"the card has no room for that"}`.
6. `mkdir` the up/ directory (the gallery's two parents first) if missing; unlink a stale temp; open the temp — any failure → 500 `{"error":"the card refused the write"}`.
7. Receive into one 32 KB PSRAM buffer: `httpd_req_recv` for at most min(remaining, space left in the
   buffer), never with the card lock held; when the buffer is full or the body complete,
   `orb_sd_note_write()`, then one hold for one `write()`. The **first 3 bytes** received must pass
   `gal_jpeg_head_ok`, else 415 `{"error":"not a JPEG"}` before anything is written. A recv answering
   0 or negative (closed, `HTTPD_SOCK_ERR_TIMEOUT`, failure) → abort, 400 `{"error":"upload aborted by client"}`.
   A short or failed `write()` → abort, 507 `{"error":"the card filled up"}` on `ENOSPC`, else 500
   `{"error":"the card refused the write"}`. The byte count is the handler's own: it never writes
   more than content_len and it accepts only exactly content_len.
8. Commit, in one hold: `close`; orig: `stat(Photos/<name>)` again (a USB/MTP host may have made it
   meanwhile) → 409 as in 4 with the temp removed; `rename(temp, Photos/<name>)`. preview/crop:
   `unlink(target)`, `rename(temp, target)`. A failed rename → 500 with the temp removed.
9. part=crop only: `orb_photo_request(name)`; `queued` is its ESP_OK. part=orig and part=preview queue
   nothing: **the page sends orig, then preview, then crop, and the crop part is the last**. A batch
   that stops after its orig is found by the worker's own re-walk (≤ `ORB_GAL_RESCAN_S`) and gets the
   worker's own (c).

Abort, on every path after the temp opened: one hold for `close` + `unlink(temp)`. Nothing is
renamed, the previous file under the target name (if any) is untouched.

**`crop`**: name (`gal_q_name`); body gate with cap `GAL_CROP_BODY_MAX` (411 / 413 as above); read
the whole body (≤ 256 B, into the PSRAM buffer; a short body → 400 aborted); `gal_crop_body` →
BAD_JSON 400 `{"error":"the body is not JSON"}`, NOT_OBJECT 400 `{"error":"the body is not an object"}`,
UNKNOWN 400 `{"error":"unknown field","field":"…"}`, DUPLICATE 400 `{"error":"duplicate field","field":"…"}`,
MISSING 400 `{"error":"missing field","field":"…"}`, BAD_VALUE 400 `{"error":"bad value","field":"…"}`;
card gate; `stat(Photos/<name>)` fails → 404 `{"error":"no photo by that name"}`; a body `size` that is
not `st_size` → 409 `{"error":"the photo changed: reload the list"}`; `orb_photo_crop_save` (2000 ms):
INVALID_SIZE → 507 `{"error":"crops.json is full"}`, TIMEOUT → 503 busy, INVALID_STATE → 503 no card,
NO_MEM → 503 out of memory, other → 500 `{"error":"the card refused the write"}`; then
`orb_photo_request(name)`. The editor posts `/crop` first and its (d) through `add?part=crop` after.

## 8. Hostile input, and where each case is proven

Every case below is an acceptance item of the step named, run by `tools/host_photo_http_test.py`
(pure functions in gal3-3; the handlers through a host fixture in gal3-4/5 that compiles
`orb_photo_http.c` verbatim against stub `esp_http_server.h`, `orb_sd.h`, `orb_jobs.h`,
`orb_theme.h`, `esp_*.h` headers the suite writes into its temp dir, a real directory tree standing
for `/sd`, and fakes of the `orb_photo_*` API that record every call in order):

| case | answer | step |
|---|---|---|
| `name=a%2Fb.jpg`, `%2f`, `%00`, `%zz`, `%4`, `%`, a name decoding to `..`, `.`, `.hidden.jpg` | 400 (escape or name), no card call | 3, 4 |
| `name=a%252Fb.jpg` | decodes once to `a%2Fb.jpg`: a legal FAT name, never `/` | 3, 5 |
| `name=IMG%201%20(1).jpg`, `%2C`, `%28%29`, `+` | `IMG 1 (1).jpg`, `,`, `()`, a literal `+` | 3, 4, 5 |
| a 55-byte name / a 56-byte name / trailing space (`%20`) / trailing dot | ok / 400 / 400 / 400 | 3, 4 |
| `name=` twice, `name=` empty, no `name` | 400 twice / bad name / missing | 3, 4 |
| `part=` absent, twice, `ORIG`, `orig%00`, `origx` | 400 | 3, 5 |
| no Content-Length, 0, over the part's cap, `Transfer-Encoding: chunked` with and without a Content-Length | 411 / 411 / 413 / 411, nothing opened | 3, 5 |
| a body shorter than declared (closed, timeout, failure mid-way) | 400 aborted, temp gone, target untouched (an existing (c) stays byte-identical) | 5 |
| a body that does not start FF D8 FF | 415, nothing written | 5 |
| part=orig over an existing name; part=preview for a name with no original | 409 / 404 | 5 |
| the card full at open; `write()` failing ENOSPC mid-body; `rename` failing | 507 / 507 temp gone / 500 temp gone | 5 |
| two pages interleaving parts (A orig, B orig, A preview, B preview, A crop, B crop) | every part lands under its own photo's key | 5 |
| USB window, no card, a theme job busy — on every route | 503 with the `card`/`retry` field, **no lock taken, no file touched** | 4, 5 |
| crop body: `1e999`, `1e308`, `-1`, `NaN`, `"0.5"`, missing `rot`, extra `x`, `auto` beside numbers, `{"size":1,"size":1,…}`, `[1]`, `{}x`, 257 bytes, a cut key | the named 400 / 413 | 3, 5 |
| crop for a name with no original; a `size` that is not the file's | 404 / 409 | 5 |
| delete of a name not on the card | 404, invalidate still called | 5 |
| delete while the worker converts that photo (quiesce times out) | 503, nothing removed, resume called | 5 |
| delete removes its key's four cache files and the stale row's key's, never a neighbour's (a photo whose name is a prefix of another's, a key sharing a prefix) | only its own | 5 |
| delete-all while mid-conversion (quiesce times out); delete-all past the 4 s budget; a folder and a refused name and a hidden file in Photos/ | 503 / "more" then "deleted" / kept | 5 |
| the lock never held across a recv, a send or a quiesce (the fake records any) | zero violations over every case | 4, 5 |

Lints over `orb_photo_http.c` (the suite, gal3-4 on): every `orb_sd_lock();` has its
`orb_sd_unlock();` within 15 lines with no `httpd_`, `vTaskDelay`, `orb_photo_quiesce` or loop
header between them (a loop line naming `ORB_GAL_WALK_BATCH` excepted); every `open(` `read(`
`write(` `close(` `stat(` `unlink(` `rename(` `mkdir(` `opendir(` `readdir(` `closedir(` inside a
hold; no `display_tile_lend`; no `Access-Control`, `HTTP_OPTIONS` or `Origin`; no `ORB_SD_BASE`; no
`index.bin`; no `nvs_`, `esp_ota_`, `esp_partition_`, `spi_flash`; every file-scope non-`const`
`static` array carries `EXT_RAM_BSS_ATTR`; every `static esp_err_t h_gal_` handler's first statement
calls `gal_http_allowed(req)`.

## 9. The gate, as commands (every step)

```sh
set -o pipefail
python3 tools/host_photo_http_test.py                        # steps 3-5: ends "0 failed"
python3 tools/host_photo_http_test.py --mutations            # "mutants caught N/N", no MISSED
python3 tools/host_photo_test.py [--mutations]               # steps 1-2 (and plain in check-host)
. /opt/esp/esp-idf/export.sh
mkdir -p /tmp/idf-tools && for f in /opt/esp/tools/*; do ln -sfn "$f" /tmp/idf-tools/; done
IDF_TOOLS_PATH=/tmp/idf-tools idf.py build                    # CI's form, the ignored build/
IDF_TOOLS_PATH=/tmp/idf-tools make check-host PYTHON=/usr/bin/python3
IDF_TOOLS_PATH=/tmp/idf-tools idf.py -B /tmp/gal3-build -D SDKCONFIG=/tmp/gal3-build/sdkconfig \
    -D SDKCONFIG_DEFAULTS=sdkconfig.defaults build             # ruling 18
git checkout -- dependencies.lock                              # if the build touched it
```

(`gal1-design.md` §11 says why each line is there: the read-only `/opt/esp/tools` mirror, the
system python for `check-host`, CI's `build/` before the idle-dim suite.)

## 10. Steps

| step | one change | hard |
|---|---|---|
| gal3-1-crops-format | crops.json format 2 in `orb_photo_fmt.[ch]`; the worker loads the table once a pass and reads files in pieces; `host_photo_test.py`'s crops checks moved to format 2 | yes |
| gal3-2-worker-seams | `orb_photo.[ch]`: the two dirs, `crop_save`, `crops_load`, the crops lock, `quiesce`/`resume`, the slot released when taken | yes |
| gal3-3-route-parsing | `orb_photo_req.[ch]` + `tools/host_photo_http_test.py` part 1 | yes |
| gal3-4-read-routes | `orb_photo_http.[ch]` with list/preview/cropjpg/orig and the registration; `orb_net.c`'s three lines; `host_tz_test.py`'s count; the handler fixture and lints | yes |
| gal3-5-write-routes | add/crop/delete/delete-all, their fixture cases and mutants | yes |

## 11. Owner questions (an option picked for each; the slice is built on the pick)

1. **crops.json changes format** (§1, §3): rows become `{"name": …}` objects in an array because
   orb_json cannot hold a name over 31 bytes as a key. *Picked: format 2 as in §3.* Nothing on a
   card has format 1.
2. **crops.json and index.bin stay in `cache/`** where G1 put them, not `apps/gallery/` as plan §2.1
   draws. *Picked: follow the code;* the plan's line is the orchestrator's to correct.
3. **part=orig never replaces an existing original** (ruling 3): a page that uploads a second
   `IMG_0001.jpg` gets 409 and renames. *Picked: refuse; no overwrite parameter.*
4. **An upload name must end `.jpg`/`.jpeg`** and the body start FF D8 FF: the page only ever makes
   JPEGs, and `Photos/` should not become a drop box. *Picked: refuse anything else.*
5. **delete-all runs in calls of ≤ 4 s** (2048 photos are ~10,000 unlinks: minutes on the one httpd
   task). *Picked: `"state":"more"` until `"deleted"`; the page loops.*
6. **Size caps:** orig 16 MiB (a 2048-px page original is ~1-2 MB, a raw phone photo ≤ 6 MB),
   preview 512 KiB, crop image 256 KiB, crop body 256 B; a free-space floor of 8 MiB beyond the
   upload (G1's `GAL_FREE_MIN`). *Picked as written.*
7. **The list answers 503 while the card is away** rather than rows without crops. *Picked.*
8. **No dial freeze for uploads** (`copy_quiet_begin`, the app-store copy's park): an upload is
   ≤ 600 KB in pieces, as the worker's own cache writes are under the live dial. *Picked: no park;*
   the bench should watch for the card-write wedge v1.6.4 saw on long copies.
