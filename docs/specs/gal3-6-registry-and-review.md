# The gallery's routes onto the page registry, and the gal3 review's fixes

## Goal

G3's eight gallery routes (`main/gallery/orb_photo_http.c`) were built before G5 landed and
register themselves as raw httpd routes (`orb_photo_http_register(s_server)` in `orb_net.c`).
G5's design says they must not: an app's routes go through the page registry, so G5's gate
(the per-boot page token, `Origin` absent or `null`, CORS already set) runs before every
gallery handler. Raw routes skip that gate, and registered after G5's `/api/v1/apps/*`
wildcards they are not even reachable (httpd answers the first match). Move them onto the
registry, and fix the defects the orchestrator's review of gal3 found (items 2-7 below).
Nothing else changes: the eight routes' paths, methods, statuses and bodies stay as
`docs/specs/gal3-design.md` §6 and the gal3-4/gal3-5 specs give them, except where an item
below changes a status.

## Read first

- `docs/specs/gal5-design.md` §3.4 ("The app's routes: the gate, the preflight, the registry
  (G3's door)") — the contract this step implements. Where it says the init is called from
  `main.c`, the built code differs: `orb_page_init()` is called inside `orb_net.c`'s server
  start (search `orb_page_init();`), before the table is registered and `orb_page_seal()`
  closes the registry. Follow the built code.
- `main/page/orb_page.h` (`orb_page_route_t`, `orb_page_routes_add`, `ORB_PAGE_APPS_MAX`) and
  `main/page/orb_page.c` (`orb_page_routes_add`, `orb_page_h_api`, `refuse_json`, and the
  `pagefix` fixture registration near the bottom — the model to imitate).
- `main/page/orb_page_os.h` (`orb_page_os_abort`).
- `main/gallery/orb_photo_http.c` / `.h` in full, and `tools/host_photo_http_test.py` (its fake
  httpd, the `fx_reg` table and `orb_photo_http_register` checks, the table lints near the end,
  the mutants).
- `tools/host_page_test.py` (the `W-*` lints on `orb_net.c`, e.g. `W-ceiling`), and
  `tools/host_tz_test.py` (`route_cap()`).
- `main/net/orb_net.c`: `cfg.max_uri_handlers` and its comment; the two calls next to
  `orb_page_seal();`; the `#include "orb_photo_http.h"` line.
- ESP-IDF 5.5.6's `components/esp_http_server/src/httpd_parse.c`
  (`httpd_req_get_url_query_str`) and `httpd_txrx.c`/`httpd_uri.c` as needed — the installed
  source at `$IDF_PATH` in the worker image.

## Files owned

`main/gallery/orb_photo_http.c`, `main/gallery/orb_photo_http.h`, `main/net/orb_net.c`,
`tools/host_photo_http_test.py`, `tools/host_tz_test.py`. Nothing else.

## Contract

1. **The registry.** In `orb_photo_http.c`, replace the `httpd_uri_t gal_uris[]` table and
   `orb_photo_http_register()` with a `static const orb_page_route_t s_routes[]` of the same
   eight rows, paths without the prefix: `list` GET, `preview` GET, `cropjpg` GET, `orig` GET,
   `add` POST, `crop` POST, `delete` POST, `delete-all` POST, handlers unchanged. Public API
   (`orb_photo_http.h`): `esp_err_t orb_photo_http_init(void);` — calls
   `orb_page_routes_add("gallery", s_routes, n)`, logs and returns its error, and keeps the
   existing rule that a build without `CONFIG_ORB_SD_ENABLE` registers none and answers ESP_OK.
   In `orb_net.c`: delete the `orb_photo_http_register(s_server);` call and its comment, and
   call `orb_photo_http_init()` directly after `orb_page_init();` (before the loop that
   registers the table). `cfg.max_uri_handlers` goes back to **84** with G5's comment as it was
   before the gal3 merge (the gallery adds no httpd route; drop the sentence about "the
   gallery's eight raw routes"). The handlers never set or read CORS headers, `Origin` or
   `X-Orb-Page` (the gate did). `host_tz_test.py`'s `route_cap()` counts `orb_net.c` only again
   (drop the `orb_photo_http.c` table counting and its comment; keep the check where it is,
   outside the esprima gate). The host suite's fake httpd and its checks move from "eight
   httpd routes registered" to "eight registry rows for slug gallery, each (path, method,
   handler) as above, init called before the seal": a fake `orb_page_routes_add` that records
   the slug and rows, and the dispatch the suite uses finds a handler by (path, method) in
   what was recorded. The text lints that read `{ .uri = "` lines and `orb_photo_http_register`
   in `orb_net.c` are rewritten to pin the new shape (`orb_photo_http_init();` right after
   `orb_page_init();` in `orb_net.c`, eight `{"…", HTTP_…, h_gal_…}` rows, no `httpd_uri_t` and
   no `httpd_register_uri_handler` anywhere in `orb_photo_http.c`). Each rewritten lint keeps
   or gains a mutant.

2. **No query is an empty query (review finding, confirmed).** `httpd_req_get_url_query_str`
   returns `ESP_ERR_NOT_FOUND` when the URL has no `?` (httpd_parse.c, the branch after the
   `UF_QUERY` copy). `gal_query()` must treat that as `""`; only
   `ESP_ERR_HTTPD_RESULT_TRUNC` is the 414; any other error is a 400
   `{"error":"bad request"}`. Today `GET /api/v1/apps/gallery/list` and
   `POST .../delete-all` answer 414 on the device. The suite's fake must return
   `ESP_ERR_NOT_FOUND` for a URL without `?` exactly as IDF does (it returns ESP_OK with an
   empty buffer today, which is why nothing caught this), and gain checks: list with no query
   answers 200; delete-all with no query works; preview with no query answers §6's 400 "name
   is missing"; a truncated query is still 414.

3. **delete answers success only when the original is gone (review finding, confirmed).**
   `h_gal_delete` must check the stat is a regular file (`S_ISREG`; a directory named like a
   photo is 404 "no photo by that name"), and when `unlink()` of the original fails it touches
   nothing else (no cache unlink, no crop-row clear), resumes the worker, and answers
   `500 {"error":"the card refused the delete"}`. Today a read-only original (FAT `AM_RDO`,
   common from cameras) gets 200 "deleted" while it stays and comes back on the next walk.
   delete-all: an original whose unlink fails is not counted as deleted and its cache files and
   crop row stay; the response carries `"failed":N` (N ≥ 0, always present) beside its existing
   fields.

4. **A failed close is a failed write.** In add's commit (and anywhere else the routes
   `close()`/`fclose()` a file they wrote), a non-zero close is treated like a failed write:
   unlink the temp, answer 500 as a write failure does today, rename nothing. FatFs writes the
   directory entry at close.

5. **A short write is disk-full.** In add's body loop, a `write()` that returns a positive count
   smaller than asked (FatFs does this when the card fills mid-piece, without setting `errno`)
   is answered as the disk-full case (the 507 the spec gives ENOSPC), never as a 500 judged
   from a stale `errno`. Clear `errno` before the call if the existing code reads it.

6. **delete-all's budget stops the walk.** When the 4 s budget sets `more`, the outer loop
   stops reading the directory too (today it keeps reading 64-name batches under the lock to
   the end, unlinking nothing). Test: a fixture with more names than fit in the budget answers
   `more:true` after a bounded number of directory reads.

7. **An early refusal with a large unread body resets instead of draining.** add's refusals
   sent before the body is read (409, 404, 415, 507, 503, …) leave `req->content_len` unread,
   and httpd then drains all of it on its one task — up to 16 MB. After sending such a refusal:
   if the unread remainder is ≤ 65536 bytes, drain it (read and discard in the existing piece
   buffer or a small static one) so the client reads the JSON on a clean connection; if
   larger, call `orb_page_os_abort(req)` and return `ESP_FAIL`, G5's `refuse_json` pattern. Put
   this in one helper used by every such return. Tests for both sides of the threshold.

## Acceptance criteria

- `python3 tools/host_photo_http_test.py` ends `0 failed`; `--mutations` catches every mutant
  (none MISSED), including new mutants for items 2-7.
- `python3 tools/host_page_test.py`, `python3 tools/host_tz_test.py` and
  `python3 tools/host_photo_test.py` pass unchanged except as item 1 says.
- `grep -c 'httpd_register_uri_handler\|httpd_uri_t' main/gallery/orb_photo_http.c` is 0.
- `make check-sandbox` passes and the firmware builds from `sdkconfig.defaults`.

## Out of scope

The worker (`orb_photo.c`), the page server (`main/page/`), the plane service, the SDK, any new
route, auth (the owner deferred it), case-insensitive name matching, and the USB window opening
mid-upload (both noted for later by the orchestrator). Do not touch `dependencies.lock`.
