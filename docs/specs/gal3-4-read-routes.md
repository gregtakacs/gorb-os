# The gallery's read routes, their registration, and the handler fixture

## Goal

Slice gal3 step 4 of `docs/specs/gal3-design.md` §6: `main/gallery/orb_photo_http.c` with the four
GET routes (`list`, `preview`, `cropjpg`, `orig`), the auth seam, the card gate and the route
table, registered from `orb_net.c` with a three-line diff; and the host fixture that runs the
handler file verbatim against stub httpd/sd headers and a real directory tree, so every route's
answers — and every hostile name — are executed, not read. Step 5 adds the four POST routes to the
same file and fixture.

## Read first

- `docs/specs/gal3-design.md` §0, §1, §2, §6 (the routes table, every handler's order, the card
  gate, the error sentences verbatim), §8 (the cases marked 4) and the lints after §8's table.
- `main/net/orb_net.c` — `h_sd_ls` (~7711: a streamed JSON answer by `httpd_resp_send_chunk`, the
  one-head-leg lesson, the terminator), `h_sd_preview` (~6423: the busy 503s), the route table
  (~8884-8945) and the `max_uri_handlers` comment (~8681-8730), `httpd_start` (~8790).
- `main/gallery/orb_photo.h` (with step 2's additions), `orb_photo_fmt.h` (step 1),
  `orb_photo_req.h` (step 3).
- `main/sd/orb_sd.h` — `orb_sd_lock/unlock`, `orb_sd_mounted`, `orb_sd_ensure_mounted`,
  `orb_sd_usb_owned`, `orb_sd_space`. `main/app/orb_jobs.h` `orb_jobs_busy`;
  `main/art/orb_theme.h` `orb_theme_upload_busy`.
- `tools/host_tz_test.py` lines ~958-967 — the textual route count you extend.
- `tools/host_photo_http_test.py` (step 3) — the suite you extend.
- `/home/greg/.claude/projects/-home-greg-docker-Projects/memory/gorb-os-internal-ram-under-clock.md`
  and `gorb-os-card-dma-arena.md` — why every buffer is PSRAM and nothing borrows a tile.

## Files owned

- create: `main/gallery/orb_photo_http.h` — `orb_photo_http_register` (design §6), includes `esp_http_server.h` and `esp_err.h` only.
- create: `main/gallery/orb_photo_http.c` — the seam, the gate, the four GET handlers, the route table (all eight `gal_uris` rows are step 5's; this step's table holds the four GETs).
- modify: `main/net/orb_net.c` — the include, the one register call after the table loop, `max_uri_handlers` 76 → 88 and one sentence in its comment.
- modify: `main/CMakeLists.txt` — `"gallery/orb_photo_http.c"` joins `SRCS`.
- modify: `tools/host_tz_test.py` — the route count adds `main/gallery/orb_photo_http.c`'s `{ .uri = "` lines.
- modify: `tools/host_photo_http_test.py` — part 2: the handler fixture, the GET cases, the lints, mutants.

## Contract

1. Design §6 for the four GET routes, word for word: paths, statuses, JSON bodies, headers, the
   handler order (seam → JSON headers → query → parameters → card gate → work).
2. The seam, exactly this shape and comment:
   ```c
   /* The auth seam. Owner, 2026-11-18: "don't worry about the auth check for now. We'll have it
    * designed." Every gallery handler asks this first; it answers true until that design lands. */
   static bool gal_http_allowed(httpd_req_t *req)
   {
       (void)req;
       return true;
   }
   ```
3. Handlers are `static esp_err_t h_gal_<route>(httpd_req_t *req)`: `h_gal_list`, `h_gal_preview`,
   `h_gal_cropjpg`, `h_gal_orig`. The table is `static const httpd_uri_t gal_uris[]`, one line per
   route in the form `{ .uri = "/api/v1/apps/gallery/list", .method = HTTP_GET, .handler = h_gal_list },`.
   `orb_photo_http_register` loops it, `ESP_LOGE(TAG, "uri %s: %s (raise max_uri_handlers)", …)` per
   failure, and answers ESP_FAIL if any failed; its body is `#if CONFIG_ORB_SD_ENABLE`, else ESP_OK
   with nothing registered.
4. `orb_net.c`: `#include "orb_photo_http.h"` beside the other includes; directly after the
   registration `for` loop over `uris` in the server start: `orb_photo_http_register(s_server);`;
   `cfg.max_uri_handlers = 88;` and the comment's last sentence extended by one sentence naming the
   gallery's eight routes in `orb_photo_http.c` (81 textual). Nothing else in `orb_net.c` changes.
5. `tools/host_tz_test.py`: `nroutes` = the count in `orb_net.c` + the count in
   `main/gallery/orb_photo_http.c` (0 if the file is absent), the failure message naming both counts.
6. Memory: the query buffer is a file-scope `EXT_RAM_BSS_ATTR static char gal_q[1025]`; the file
   piece buffer one `heap_caps_malloc(32768, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT)` per request; the
   list's row snapshot one `heap_caps_malloc(ORB_GAL_MAX_FILES * sizeof(orb_photo_row_t), …SPIRAM…)`
   and its output buffer a 2048-byte PSRAM block flushed by `httpd_resp_send_chunk` when the next row
   would not fit; locals on the httpd stack under 512 bytes per handler.
7. Streaming a file: `open` under one hold, `fstat` in the same hold for the size; then loop: one hold
   for one `read` of ≤ 32768 bytes, release, `httpd_resp_send_chunk` of what was read; stop at EOF or
   at the stat size; a read error after the first chunk ends the response by returning `ESP_FAIL`
   (httpd closes the socket; the client sees a cut body, never a forged 200 end); before the first
   chunk it is 500 `{"error":"the card refused the read"}`. Close under its own hold on every path.
   Terminate with `httpd_resp_send_chunk(req, NULL, 0)`.
8. **The handler fixture** in `tools/host_photo_http_test.py`: it writes stub headers into its temp
   dir — `esp_http_server.h` (an `httpd_req_t` carrying the scripted query, a has-Transfer-Encoding
   flag, `content_len`, the body bytes and how the body ends (`eof` / `timeout` / `fail` after its
   bytes), and the captured response: status, content type, headers, body bytes, chunk count, whether
   the terminator was sent; `httpd_req_recv`, `httpd_req_get_url_query_len/_str`,
   `httpd_req_get_hdr_value_len`, `httpd_resp_set_status/_type/_hdr`, `httpd_resp_send`,
   `httpd_resp_sendstr`, `httpd_resp_send_chunk`, `httpd_register_uri_handler`,
   `HTTPD_SOCK_ERR_TIMEOUT` -3, `HTTPD_SOCK_ERR_FAIL` -1, `HTTP_GET`, `HTTP_POST`), `esp_err.h`,
   `esp_log.h`, `esp_attr.h` (`EXT_RAM_BSS_ATTR` empty), `esp_heap_caps.h` (malloc), `esp_timer.h`
   (a fixture clock), `sdkconfig.h` (`CONFIG_ORB_SD_ENABLE 1`), `orb_sd.h` (lock/unlock counting depth
   and recording any `httpd_req_recv`, `httpd_resp_*` or `orb_photo_quiesce` call made while the depth
   is non-zero as a violation; mounted / usb-owned / ensure-mounted flags; `orb_sd_space` free bytes;
   `orb_sd_note_write` count), `orb_jobs.h` and `orb_theme.h` (one busy flag each) — and puts that dir
   first on `-I`, so the real `orb_sd.h`, `orb_jobs.h`, `orb_theme.h` are never read. It compiles
   `orb_photo_http.c`, `orb_photo_req.c`, `orb_photo_fmt.c`, `orb_json.c` verbatim plus a driver that
   fakes the `orb_photo_*` API: the three dirs inside a per-case `sd/` tree in the temp dir,
   `orb_photo_cache_path` with the real rules (12 lowercase hex; `.disc .th .jpg .crop.jpg`), rows and
   `unnamed`/`gen` from the case, `orb_photo_crops_load` from the case (or -1), and an ordered call log
   of `request`/`invalidate`/`quiesce`/`resume`/`crop_save` with scripted answers. One driver run per
   case (a case file in, a JSON result out: status, type, headers, body (hex), chunks, terminator,
   violations, lock depth at return, call log); the Python reads files on disk directly. `-Wl,--wrap=`
   on `read`, `write`, `rename` lets a case inject `EIO`, `ENOSPC` after N bytes, or a failing rename.
   ASan + UBSan on.

## Behaviour and edge cases (each a fixture case with named checks)

- `list`: three rows (ready with a crop at its size, pending with a crop at another size → null,
  unsupported/progressive) → the exact body of design §6 byte for byte, `count`/`cap`/`unnamed`/`gen`,
  streamed in more than one chunk when 2048 rows are served, terminator sent, the snapshot freed;
  `count` larger than 2048 → 2048 rows sent and `count` as answered; `crops_load` -1 → every crop null;
  zero rows → `"photos":[]`.
- `preview` / `cropjpg` / `orig`: a 100,000-byte file arrives byte-identical in 4 chunks of ≤ 32768;
  an empty (0-byte) cache file → 200 with an empty body; no original → 404 no photo; original but no
  cache file → the route's own 404 sentence; a key derived from the current size (replace the original
  with a different size: the old key's (c) is not served); `orig` of `a.JPEG` → `image/jpeg`, of
  `b.heic` → `application/octet-stream`; `X-Content-Type-Options: nosniff` on all three; an `EIO` on the
  second read → the response ends without terminator and the handler answers ESP_FAIL; on the first →
  500.
- Every GET: USB-owned → 503 `"card":"usb"` with lock count 0 and no file opened; not mounted → 503
  `"card":"none"`; jobs busy → 503 `"retry":"later"`; theme upload busy → the same; a query of 1025
  bytes → 414; every design §8 name row marked 4 → its 400 sentence, lock count 0.
- Zero lock violations and lock depth 0 at return over every case.

## Acceptance criteria

1. `python3 tools/host_photo_http_test.py` → `0 failed`, with the cases above present by name.
2. `python3 tools/host_photo_http_test.py --mutations` → `mutants caught N/N`, no `MISSED`, including
   new mutants on `orb_photo_http.c`: the USB check removed; the jobs-busy check removed; the seam
   call removed from one handler (caught by the lint); a send moved inside the read hold (caught by the
   fixture's violation record); the piece size 32768 → 65536; the key taken from the row instead of the
   current stat; the crop-size join dropped in the list; the terminator dropped; nosniff dropped; the
   414 bound removed; and each lint of design §8 (after the table) with one mutant that trips it.
3. `python3 tools/host_tz_test.py` → passes, and with a mutant table line added to `orb_photo_http.c`
   past the cap in a scratch copy it fails (a check inside `host_photo_http_test.py` that runs the tz
   lint function or the script against a temp copy is fine).
4. `git diff --numstat delegate/gal3-3-route-parsing -- main/net/orb_net.c` → at most 8 insertions
   and at most 2 deletions (the include, the call, the cap line, the comment sentence).
5. The gate of design §9.

## Out of scope

- The POST routes (step 5): no `add`, `crop`, `delete`, `delete-all` handler or table row yet.
- No CORS header, no OPTIONS, no Origin check, no auth (design §0). No change to `orb_photo.c`,
  `orb_photo_fmt.[ch]` or `orb_photo_req.[ch]`: if a function you need is missing there, say so in the
  report rather than editing those files.
- Do not modify: `main/sd/`, `main/app/`, `main/art/`, any other part of `main/net/orb_net.c`,
  `docs/gallery-plan.md`.

## Notes

- `httpd_resp_sendstr` is the final send of a response: a streamed body uses `httpd_resp_send_chunk`
  for every leg, and a zero-length chunk is the terminator (`h_sd_ls` learnt both the hard way).
- The fixture's stub `orb_sd.h` must define what `orb_photo.h` and `orb_photo_fmt.h` need from it, if
  anything; `orb_photo.h` includes `esp_err.h` and `orb_photo_fmt.h` only.
- `host_tz_test.py` is a long suite with other checks: change only the route count block.
