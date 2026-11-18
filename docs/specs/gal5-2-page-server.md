# gal5-2: the page server — the handlers, the gate, the token, the registry, one piece per card lock

## Goal

Slice G5 of `docs/gallery-plan.md` §2.8, step 2 of 4 (`docs/specs/gal5-design.md` §3.3, §3.4,
§3.6). On top of gal5-1's pure rules and zip reader, write the httpd side of app pages: the
handler that serves `/apps/<slug>/…` gzip straight out of an installed app's editor region,
the dispatcher and preflight for `/api/v1/apps/<slug>/…`, the gate that wraps every OS route,
the per-page token, the route registry G3 plugs into, the page-presence answer the settings
page will use, the owner-auth seam, and the card read that takes one ≤ 32 KB piece per lock.
Everything is proved on a fake httpd in the host suite, request by request, for every refusal
of the threat model. `orb_net.c` is **not** touched here (gal5-3 wires it).

## Read first

- `docs/specs/gal5-design.md` — all of it. §3.3 (serving a file: the order of checks, the
  exact sentences, the headers), §3.4 (the registry's header text, the gate table, the
  preflight, the OS gate, the debug fixture route) and §3.6 (the threat ids) are this step's
  contract, word for word.
- `main/page/orb_page_rules.h`, `main/page/orb_page_zip.h` — gal5-1's API; use it, do not
  re-implement any rule.
- `main/app/orb_app_install.c` lines 250-270 (`rd_at`), 326-370 (`read_and_check_header`),
  440-520 (`open_verified_stem`, `install_close`), 1783-1880 (`orb_app_editor_read`, the door
  this step must **not** imitate in one respect: it holds the card lock across network sends).
- `main/app/orb_app_install.h` lines 205-240 — the editor-read contract and its comment style.
- `main/net/orb_net.c` lines 6985-7096 (`h_app_editor`: status mapping, `sock_abort_on_close`
  at ~3688, the Content-Length-pointer lesson in `editor_sink_t`).
- `main/app/orb_app.h` ~240-300 (`orb_app_t`: `installed`, `editor_crc`; `orb_app_find_slug`,
  `orb_app_is_card`, `ORB_APP_CAP`), `main/sd/orb_sd.h` (`orb_sd_usb_owned`,
  `orb_sd_ensure_mounted`, `orb_sd_lock`/`unlock`), `main/app/orb_jobs.h` (`orb_jobs_busy`),
  `main/app/orb_app_install.h` (`orb_app_upload_busy`).
- `/opt/esp/esp-idf/components/esp_http_server/include/esp_http_server.h` — `httpd_req_t`,
  `httpd_resp_set_hdr` (it stores the **pointer**: a header value must outlive the send),
  `httpd_req_get_hdr_value_str` (`ESP_ERR_NOT_FOUND` absent, `ESP_ERR_HTTPD_RESULT_TRUNC`
  too long), `httpd_resp_send_chunk`.
- `tools/host_page_test.py` (gal5-1) — add sections, do not restructure.
- `tools/host_orbapp_install_test.py` — it compiles `orb_app_install.c` on the host; the new
  function must keep it green (extend its shims if it needs them, never its assertions).

## Files owned

- create: `main/page/orb_page.h`, `main/page/orb_page.c` — the handlers, gate, token, registry, cache, seam, fixture route
- create: `main/page/orb_page_os.h`, `main/page/orb_page_os.c` — the OS facts
- modify: `main/app/orb_app_install.h`, `main/app/orb_app_install.c` — `orb_app_region_pread`
- modify: `main/CMakeLists.txt` — the two new sources
- modify: `tools/host_page_test.py` — the fake-httpd section, its lints and mutants
- modify: `tools/host_orbapp_install_test.py` — shims only, if the new function needs them

## Contract

### `orb_app_region_pread` (`main/app/orb_app_install.h`)

```c
#define ORB_APP_REGION_PIECE 32768u
/* G5 (gal5-design §3.3): one piece of an installed build's editor region, under one card lock.
 * Opens /sd/apps/<slug>.orbapp by its validated path, re-runs the header ladder, and refuses
 * a card file whose editor_crc is not `editor_crc` (the installed row's) — so every piece is
 * of the build that was installed, and a file swapped between two pieces stops the stream.
 * n == 0 only reports the region's size. The lock covers open, header, one pread of at most
 * ORB_APP_REGION_PIECE bytes, and close: never a network send. */
esp_err_t orb_app_region_pread(const char *slug, uint32_t editor_crc, uint32_t off, void *dst,
                               uint32_t n, uint32_t *region_size, const char **why);
```

Returns: `ESP_ERR_INVALID_ARG` (NULL slug, `n > ORB_APP_REGION_PIECE`, `dst` NULL with
`n > 0`, `editor_crc == 0`); `ESP_ERR_INVALID_STATE` (`orb_app_upload_busy()`,
`orb_sd_usb_owned()`, or `orb_sd_ensure_mounted() != ESP_OK` — checked before the lock, in that
order, exactly as `open_verified_stem` puts the mount check outside the lock); `ESP_ERR_NOT_FOUND`
(bad name, no file, the header ladder refuses, `editor_size == 0`); `ESP_ERR_INVALID_VERSION`
(`editor_crc` differs); `ESP_ERR_INVALID_SIZE` (`off + n` past `editor_size`, in 64 bits);
`ESP_FAIL` (a short pread). `*region_size` is the header's `editor_size` whenever the header
read, else 0. It does not walk the directory (`orb_files_walk`): open by
`orb_files_path(orb_files_src(ORB_APP_SCAN_SLUG, ORB_APP_SCAN_ID), slug, …)` under the lock,
then `read_and_check_header`, as `open_verified_stem`'s pass two does.

### `main/page/orb_page_os.h`

```c
typedef enum { ORB_PAGE_CARD_READY = 0, ORB_PAGE_CARD_SHARED, ORB_PAGE_CARD_NONE, ORB_PAGE_CARD_BUSY } orb_page_card_t;
bool            orb_page_os_app(const char *slug, uint32_t *editor_crc); /* installed card row, editor_crc != 0 */
orb_page_card_t orb_page_os_card(void);   /* usb owned → SHARED; ensure_mounted fails → NONE; upload or job busy → BUSY */
esp_err_t       orb_page_os_pread(const char *slug, uint32_t editor_crc, uint32_t off, void *dst,
                                  uint32_t n, uint32_t *region_size);   /* orb_app_region_pread */
void            orb_page_os_random(void *dst, size_t n);                /* esp_fill_random */
void           *orb_page_os_alloc(size_t n);                            /* heap_caps_malloc SPIRAM|8BIT */
void            orb_page_os_free(void *p);
void            orb_page_os_abort(httpd_req_t *req);  /* SO_LINGER 0 on the request's socket (sock_abort_on_close's body) */
```

`orb_page_os.c` is the only file of `main/page/` that includes `orb_app.h`, `orb_sd.h`,
`orb_jobs.h`, `orb_app_install.h`, lwIP or `esp_random.h`; it holds a
`_Static_assert(ORB_PAGE_APPS_MAX >= ORB_APP_CAP, …)`.

### `main/page/orb_page.h`

Exactly the registry block of `docs/specs/gal5-design.md` §3.4 (the `orb_page_route_t` type and
`orb_page_routes_add` with that comment), plus:

```c
#define ORB_PAGE_APPS_MAX 8u
void      orb_page_init(void);    /* idempotent; registers the debug fixture under CONFIG_ORB_DEBUG_HTTP */
void      orb_page_seal(void);    /* the server is up: orb_page_routes_add answers ESP_ERR_INVALID_STATE from now */
int       orb_page_has(const char *slug);   /* 1 page, 0 none, -1 unknown (card unavailable) */
bool      orb_page_owner_ok(httpd_req_t *req);  /* THE owner-auth seam (gal5-design §3.6); true today */
esp_err_t orb_page_h_page(httpd_req_t *req);        /* GET     /apps/*        */
esp_err_t orb_page_h_api(httpd_req_t *req);         /* GET+POST /api/v1/apps/* */
esp_err_t orb_page_h_preflight(httpd_req_t *req);   /* OPTIONS /api/v1/apps/* */
esp_err_t orb_page_os_gate(httpd_req_t *req);       /* every other route; req->user_ctx is its const httpd_uri_t * */
```

`orb_page_owner_ok` carries a comment naming it the place owner auth sits (owner, 2026-11-18:
"don't worry about the auth check for now. We'll have it designed"), and what it will also
decide (#27's non-browser clients, a Host check, cross-site POSTs to OS routes), and
`return true;`.

### `orb_page.c` behaviour, exactly as gal5-design §3.3/§3.4

- **The token table**: `ORB_PAGE_APPS_MAX` `{slug, tok[33]}` in `EXT_RAM_BSS_ATTR`; a slug's
  token is made on first need from 16 bytes of `orb_page_os_random` via `orb_page_tok_hex`, and
  kept for the boot. A full table reuses the slot of a slug for which `orb_page_os_app` is false;
  if none, the entry request answers 503 `too many app pages are open: reload in a moment`.
- **The presence cache** (`orb_page_has`): `ORB_PAGE_APPS_MAX` `{slug, editor_crc, has}` in
  `EXT_RAM_BSS_ATTR`. `orb_page_os_app` false → 0, no card read. A hit with the same
  `editor_crc` → its answer. Otherwise card not READY → -1 (not cached); else
  `orb_pz_find(…, "page/index.html", …)`: OK → 1, NOT_FOUND → 0 (both cached); anything else
  → 0, not cached.
- **The page handler**: §3.3 steps 1-5 in order, using `orb_page_parse_uri`:
  `NONE` → 404; `ENTRY` → (app, card, region, `page/index.html` found) → 302 to
  `/apps/<slug>/<tok>/`; `DIR` with seg = token → 302 to `/apps/<slug>/<tok>/`, else 302 to
  `/apps/<slug>/`; `FILE` with seg ≠ token → 302 to `/apps/<slug>/`; `FILE` with the token and
  `!path_ok` → 404; path `orb-page.js` → 200 the text of `orb_page_js`, `text/javascript;
  charset=utf-8`, not gzip, no card read; otherwise the member `page/<path>` (`page/index.html`
  for ""). The Location value is built in a buffer that lives until the response is sent.
  Status texts: `200 OK`, `204 No Content`, `302 Found`, `403 Forbidden`, `404 Not Found`,
  `409 Conflict`, `413 Payload Too Large`, `422 Unprocessable Entity`, `503 Service Unavailable`.
  Page error bodies are `text/plain; charset=utf-8`, the §3.3 sentences verbatim; 404 bodies
  are `no page for this app` (no app / no region / no index) and `not found` (a member).
- **One header helper** sets the four page headers of §3.3 step 1, using `ORB_PAGE_CSP`; every
  response of `orb_page_h_page`, every status, goes through it before its status is set.
- **The stream**: one `orb_page_os_alloc(ORB_PAGE_PIECE)` buffer (`ORB_PAGE_PIECE` = 32768,
  `_Static_assert` equal to `ORB_APP_REGION_PIECE` and `ORB_PZ_CD_MAX` in `orb_page_os.c`) per
  request, freed on every path. Size from `orb_page_os_pread(…, 0, NULL, 0, &size)`, then
  `orb_pz_find` with a read callback over `orb_page_os_pread` (each call ≤ 32768), then the
  gzip head, the deflate stream piece by piece (each piece one `orb_page_os_pread`, then sent
  in `httpd_resp_send_chunk` calls of at most 1460 B), the tail, and the closing empty chunk.
  A pread failure before any byte → its status (`ESP_ERR_INVALID_STATE` 503 busy sentence,
  `ESP_ERR_NOT_FOUND` 404 `no page for this app`, `ESP_ERR_INVALID_VERSION` 409,
  else 422); after the first byte → `orb_page_os_abort`, return `ESP_FAIL`. A send failure →
  stop, return `ESP_FAIL`. An alloc failure → 503 `the orb is short of memory: reload in a
  moment`.
- **The dispatcher and preflight**: the gate table and the preflight of §3.4, in order, with
  `orb_page_gate` / `orb_page_preflight` deciding and `orb_page_gate_body` the bodies. Header
  reads: `Origin` and `X-Orb-Page` into 64 B buffers, `Access-Control-Request-Method` 16 B,
  `Access-Control-Request-Headers` 128 B; a value that does not fit (`RESULT_TRUNC`) is treated
  as present and wrong (a foreign Origin, a bad token, bad headers). Every refusal on these two
  handlers: `application/json`, no CORS header, and when `req->content_len > 0`,
  `orb_page_os_abort(req)` and `return ESP_FAIL` after the response. A pass sets
  `Access-Control-Allow-Origin: null` + `Vary: Origin` only when the Origin is null, then
  returns the handler's own return value.
- **The OS gate**: §3.4. It must not set any header on a request it passes.
- **The registry**: copies the slug pointer and the routes pointer; validates every route
  (`orb_page_rest_ok(path)`, method GET or POST, handler non-NULL, no `(path, method)` twice in
  one call, slug not already registered) before keeping any of it.
- **The debug fixture**: §3.4, inside `#if CONFIG_ORB_DEBUG_HTTP`, registered by
  `orb_page_init()`.
- **No internal RAM**: no `malloc`/`calloc`/`free` in `orb_page.c` (only `orb_page_os_alloc`);
  every static table `EXT_RAM_BSS_ATTR`; no stack buffer over 160 B in any handler; no
  `orb_sd_lock` anywhere in `main/page/`.

## Behaviour and edge cases — the fake-httpd section of `tools/host_page_test.py`

Compile `orb_page.c`, `orb_page_rules.c`, `orb_page_zip.c` verbatim with
`gcc -std=gnu11 -Wall -Wextra -Werror` against shim headers the suite writes to a temp dir
(`esp_err.h`, `esp_log.h`, `esp_http_server.h` with the real `httpd_method_t` values from
`http_parser.h` — HTTP_GET 1, HTTP_POST 3, HTTP_OPTIONS 6 —, `esp_heap_caps.h` /
`esp_attr.h` with an empty `EXT_RAM_BSS_ATTR`, `sdkconfig.h` with `CONFIG_ORB_DEBUG_HTTP 1`)
plus a fake `orb_page_os.c` and a fake httpd that records status, every header, every chunk,
and a driver over stdin (tab-separated fields). The fake os serves regions from files the
python writes with `zipfile` (deflated), counts every pread and its largest `n`, can make the
card SHARED/NONE/BUSY, can make the card's build differ (→ `ESP_ERR_INVALID_VERSION`), and
can fail the k-th pread. The driver routes like gal5-3 will: `/apps/*` GET → page; GET/POST
`/api/v1/apps/*` → api; OPTIONS → preflight; anything else → `orb_page_os_gate` around a fake
OS handler that records it ran. Two page apps, `pagea` and `pageb`, each with routes
registered through `orb_page_routes_add`, plus `pagefix` through `orb_page_init()`.

Each of these prints a line containing its id, and each is a mutant target:

- `T-b-calls-a`: pageb's token on `/api/v1/apps/pagea/<route>` (GET and POST, Origin null) →
  403 gate body, pagea's handler not run, no `Access-Control-*` header.
- `T-no-token`: no `X-Orb-Page` (as a form POST or no-cors fetch sends) → 403, not run.
- `T-foreign-origin`: pagea's own token with `Origin: http://evil.lan`, and with
  `Origin: http://<orb>` → 403, not run; an Origin over 63 bytes → 403.
- `T-token-shape`: tokens are 32 lowercase hex, differ between slugs, are stable within a run,
  and the 302's Location is exactly `/apps/<slug>/<tok>/`.
- `T-os-null-origin`: `Origin: null` (and `NULL`, ` null `) on fake OS routes `/api/v1/ota`,
  `/api/v1/factory`, `/api/v1/sd/rm`, `/api/v1/apps/cfg`, `/api/v1/reboot` (POST) and
  `/api/v1/status` (GET) → 403 with the OS gate's body; the OS handler never ran.
- `T-os-unchanged`: no Origin, and `Origin: http://<orb>` → the OS handler ran, and the gate
  added no header at all.
- `T-preflight-scope`: OPTIONS on `/api/v1/apps/editor` → 404 no CORS; on a registered pagea
  route with Origin null, `ACRM POST`, `ACRH x-orb-page, content-type` → 204 with exactly the
  five §3.4 headers; Origin absent / foreign → 403; `ACRM PUT` → 403; `ACRH authorization` →
  403; an unregistered rest → 404; a registered rest with a method it lacks → 404.
- `T-csp-everywhere`: every `/apps/` response the suite provokes — 200 (html, js, css, png,
  `orb-page.js`), 302 (entry, dir, stale token), 404 (bad slug, no app, no index, missing
  member, bad path), 409, 422, 503 (shared, none, busy, no memory) — carries the four page
  headers with the CSP exactly `ORB_PAGE_CSP`.
- `T-redirect-opaque`: no 302 ever carries `Access-Control-Allow-Origin`, with any Origin.
- `T-traversal`: with pagea's token, `../x`, `a/../b`, `%2e%2e/x`, `a%2fb`, `a\b`, `a//b`,
  `.secret`, `/abs`, a 91-byte path, and `editor.json` (a member outside `page/`) → 404 and
  no byte of any member; the zip holds `page/../evil`, `../evil` and `editor.json` so the
  suite proves they are never served.
- `T-other-app`: a member only pageb's region holds, asked under pagea's slug and token → 404.
- `T-zip-lies`: a region with a lying central directory (gal5-1's fixtures) → 422, nothing
  streamed; a stored `page/x.js` → 422.
- `T-card-503`: SHARED / NONE / BUSY → 503 with its sentence and `Retry-After: 5`, and **zero
  preads**; `orb_page_has` answers -1 and caches nothing.
- `T-not-installed`: no app, an installed app with no region, an app with a region but no
  `page/index.html` → 404 `no page for this app`; card build differs → 409.
- `T-stale-token`: a wrong but well-formed token (what a tab open across a reboot sends),
  pageb's token under pagea's slug, and a non-hex seg → 302 to `/apps/<slug>/`.
- `T-big-body`: a refused POST with `content_len` 600000 → `orb_page_os_abort` called and
  `ESP_FAIL`; the same refusal with 0 → `ESP_OK`, no abort.
- `T-pieces`: a 100 KB incompressible member streams in ≥ 4 preads, none over 32768, no chunk
  over 1460 B, and `gzip.decompress` of the concatenated body equals the source; a pread failing
  mid-stream → abort + `ESP_FAIL`, the body short; a pread failing on the central directory →
  422 with nothing sent.
- `T-gzip`: every 200 member has `Content-Encoding: gzip` and the MIME of gal5-1's table, and
  inflates to its source; `orb-page.js` has no `Content-Encoding`.
- `T-registry`: `orb_page_routes_add` refuses a bad slug, a bad path, PUT, a NULL handler, a
  duplicate within the call, a second registration of a slug, the ninth slug, and anything
  after `orb_page_seal()`; refused calls keep nothing.
- `T-echo`: `pagefix` echo GET and POST (body 10 B → `"bytes":10`; 300 B → 413 + abort) with
  pagefix's token and Origin null → 200 JSON, `Access-Control-Allow-Origin: null`, `Vary:
  Origin`.
- `T-has`: `orb_page_has` 1 / 0 / -1 as above, and a second call is served from the cache (no
  pread).

Lints (each with a mutant): `ORB_PAGE_CSP` appears exactly once in `orb_page.c` (the header
helper) and no other `Content-Security-Policy` literal exists in `main/`; no
`malloc(`/`calloc(`/`free(`/`orb_sd_lock` in `main/page/*.c` except `orb_page_os.c`'s alloc
wrappers; every file-scope array in `main/page/orb_page.c` is `const` or `EXT_RAM_BSS_ATTR`;
`orb_app_region_pread` checks `n > ORB_APP_REGION_PIECE` and the usb/mount checks before its
`orb_sd_lock`, and has no `httpd_` call; `orb_page_owner_ok` is called in `orb_page_os_gate`
and `orb_page_h_api`.

## Acceptance criteria

1. `python3 tools/host_page_test.py` → `N passed, 0 failed`, N ≥ 400, and the output holds a
   line with each of the twenty ids above (`for t in T-b-calls-a T-no-token T-foreign-origin
   T-token-shape T-os-null-origin T-os-unchanged T-preflight-scope T-csp-everywhere
   T-redirect-opaque T-traversal T-other-app T-zip-lies T-card-503 T-not-installed
   T-stale-token T-big-body T-pieces T-gzip T-registry T-echo; do grep -q "$t" LOG || echo
   missing $t; done` prints nothing).
2. `python3 tools/host_page_test.py --mutations` → `mutants caught M/M`, M ≥ 60, no `MISSED`;
   at least one mutant per id and per lint.
3. `make check-host PYTHON=/usr/bin/python3` → all `ok` (`host_orbapp_install_test.py`
   included).
4. The firmware builds in-tree and from `sdkconfig.defaults` in a scratch dir.

## Out of scope

- `main/net/orb_net.c`, `main/net/settings.html`, `host_settings_page_test.py`: gal5-3. No
  route is registered with httpd in this step; nothing calls the handlers yet on the device.
- `orb_app_editor_read` and `h_app_editor` stay exactly as they are.
- No SDK change, no fixture app (gal5-4). No new task, no NVS, no flash call.

## Notes

- The handlers run on the one httpd task: no locking is needed between them, but
  `orb_page_routes_add` may run on the boot task before the server starts — the seal is the
  fence.
- Nothing here can be tried on a device: the worker has none and must not look for one.
