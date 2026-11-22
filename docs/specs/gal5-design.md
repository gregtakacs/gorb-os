# gal5 design: app pages in the OS — served from the editor region, sandboxed, held to their own routes

Slice **G5** of `docs/gallery-plan.md` §3 (§2.8 is the slice). An app may name a page in
`app.json`; the orb serves its files out of the app's editor region (the `.orbapp`'s zip, D37)
at `http://<orb>/apps/<slug>/`, gzip straight off the card, under
`Content-Security-Policy: sandbox allow-scripts allow-forms`, and answers that page's
cross-origin calls on `/api/v1/apps/<slug>/…` and nowhere else. The settings page gives such an
app an **Open** button. No shipped app has a page yet: the fixture `tests/fixtures/pagefix` and
a debug-build echo route prove the path; G6 writes the gallery's page on top, G3's routes plug
into the registry below. Design: this file, the step specs `gal5-1`..`gal5-4`, `gal5-chain.json`.

## 0. The rulings that bind this slice

- **§0.2 rulings 13-19.** No internal RAM: every buffer this slice adds is PSRAM (one 32 KB
  piece buffer per page request, allocated and freed by the request; the token, route and
  page-presence tables are `EXT_RAM_BSS_ATTR`). No new task. No flash operation anywhere (the
  token is `esp_fill_random`, nothing is stored in NVS). The card lock is taken for **one piece
  of at most 32 KB** (`ORB_APP_REGION_PIECE`), never across a network send: a piece is read
  under the lock into PSRAM, the lock is dropped, then the piece goes out in ≤ 1460 B chunks
  (h_sd_preview's one-MSS rule). The USB window owns the card: a page request while the card
  is shared, absent, or held by a store or a theme job answers **503 with a short body and
  never touches the card** (16). CI builds from `sdkconfig.defaults` (18). Host suites with
  `--mutations` are the proof (19); no worker and no lead touches an orb.
- **The owner, 2026-11-18: no auth for now.** No login, password or owner token. The one
  place owner auth will sit is a named seam, `orb_page_owner_ok(req)` in `main/page/orb_page.c`,
  called on every OS route and every app route; it returns true today (§3.6).
- **§2.8 and issue #27.** The namespace is `/api/v1/apps/<slug>/…` (the plan's spelling wins
  over the issue's draft `/api/v1/app/<slug>/`), reached through **one** prefix route, never a
  route per endpoint (#27: the URI table is near its cap).
- **Owner notes:** `http://<orb>/` is the settings page (embedded `main/net/settings.html`);
  editors ride in the `.orbapp`; apps are atomic (a page reaches only its own app); app
  settings stay a declared schema the OS draws (a page is for what settings cannot be).

## 1. What there is today (read 2026-11-18, `gallery` dc1528b6)

- The editor region is the `.orbapp`'s third region (D37, ≤ 2 MiB, `ORBAPP_EDITOR_MAX`), a flat
  **STORE** zip built by `apps/sdk/orbsdk.py` `editor_region()` (editor.json first, top-level
  files, `_fixtures/`, the SDK's `orb-app.js` stamp). It is checksummed at store time
  (`orb_app_install.c` ~411) and never installed: the card keeps it at `/sd/apps/<slug>.orbapp`
  (the card stem **is** the slug: `check_stem` in `orb_app_manifest.c`).
- The one door onto it is `GET /api/v1/apps/editor?id=<stem>` (`h_app_editor`, `orb_net.c`
  ~6985), which streams the **whole region** for the hub to unpack — holding the card lock
  across every network send (`orb_app_editor_read`, `orb_app_install.c` ~1797). This slice does
  not copy that: it reads one piece per lock.
- An installed row carries its build's `editor_crc` (`orb_app_t`, `orb_app.h` ~259), so "the
  card file is the installed build" is one comparison.
- httpd matches URIs exactly (no `uri_match_fn`), 72 textual routes against
  `max_uri_handlers = 76`; no handler reads `user_ctx`; nothing on the orb sends CORS headers.
- Every route is unauthenticated on the LAN, and any web page the owner visits can already
  send the orb *simple* requests (a form POST, a no-cors fetch). That is the owner-auth
  problem and stays one; this slice makes it no worse and closes it for sandboxed pages.

## 2. The hard problem: which page is calling

Every sandboxed page has the same opaque origin, so its requests say `Origin: null` whichever
app's page sent them. Origin cannot tell app A's page from app B's.

**Chosen: a per-page token in the page's own URL, required in a header on the app's routes.**

1. `GET /apps/<slug>/` answers `302 Location: /apps/<slug>/<token>/`, where `<token>` is 32
   lowercase hex digits (16 bytes of `esp_fill_random`), one per slug per boot, held in a PSRAM
   table. Every file of the page lives under that tokened directory, so the page's relative URLs
   carry it without the page doing anything.
2. The orb serves one generated file there, `orb-page.js` (never from the zip), which gives the
   page `orbPage.fetch(path, init)`: a `fetch` of `/api/v1/apps/<slug>/<path>` with the header
   `X-Orb-Page: <token>`.
3. A request on `/api/v1/apps/<slug>/…` is handed to the app's handler only when its
   `X-Orb-Page` equals that slug's token (constant-time compare) **and** its `Origin` is absent
   or `null`. The custom header makes every page call a CORS *non-simple* request, so the
   browser preflights it, and a form, an `<img>` or a no-cors fetch can never carry it.
4. CORS answers (`Access-Control-Allow-Origin: null` and the preflight) exist only on that
   prefix, only for a registered route of an installed app that has a page; refusals carry no
   CORS header at all.

Why the token cannot be had by another page: B's script can request `/apps/A/`, but the 302
carries no `Access-Control-Allow-Origin`, so a cors-mode fetch fails at the redirect, a
`redirect:"manual"` fetch gets an opaque-redirect with no URL, and a no-cors fetch gets an
opaque response with an empty URL. Framing A's page is refused by `frame-ancestors 'none'`, and
a frame would be cross-origin to B anyway. Resource Timing names the initial URL, not the
redirect's target. The page responses send `Referrer-Policy: no-referrer`, so a page that loads
something off the internet does not hand its tokened URL to that host. A token that leaked
anyway is still refused from any real origin (rule 3's Origin half), and dies at the next boot.

**Rejected:**
- *A per-app port* (each page its own origin): a listening socket and session state per app in
  internal RAM, the cliff (ruling 13), and httpd is one task per server.
- *The token injected into the HTML*: the files are served as stored, deflated, never inflated;
  rewriting a body means inflating it on the orb.
- *Referer*: an opaque-origin document's cross-origin requests carry the origin only
  (`http://<orb>/`), the same as the settings page's.
- *Cookies*: an opaque origin has no cookie jar the orb can address.

**And the OS routes:** a sandboxed page's form POST (`allow-forms`) or fetch to an OS route is a
request with `Origin: null`. Nothing legitimate sends that to the orb (the settings page sends
its real origin, Orb Manager and curl send none), so **every OS route refuses `Origin: null`
with 403** — one wrapper, `orb_page_os_gate`, around every handler in the route table. No other
OS behaviour changes and no OS route gains a CORS header.

## 3. The design

### 3.1 Files

| file | what | step |
|---|---|---|
| `main/page/orb_page_rules.c/.h` | pure: the URI parsers, the path rule, the gate and preflight decisions, the token compare, the MIME table, `orb-page.js`'s text | gal5-1 |
| `main/page/orb_page_zip.c/.h` | pure: the bounded zip reader over a read callback, the gzip header and trailer | gal5-1 |
| `main/page/orb_page.c/.h` | the three httpd handlers, the OS gate, the token table, the route registry (G3's door), the page-presence cache, the owner-auth seam, the debug fixture route | gal5-2 |
| `main/page/orb_page_os.c/.h` | the five facts `orb_page.c` takes from the OS (app row, card state, region piece, random, PSRAM), so the host suite stands them in | gal5-2 |
| `main/app/orb_app_install.c/.h` | `orb_app_region_pread`: one ≤ 32 KB piece of an installed build's region, one card lock | gal5-2 |
| `main/net/orb_net.c` | the wildcard matcher, the gate around every route, the four page routes, the ceiling, `"page"` on `/api/v1/apps/settings` | gal5-3 |
| `main/net/settings.html` | the Open button | gal5-3 |
| `apps/sdk/orbsdk.py` | `"page"` in `app.json`: the build-time check, packing the page into the region, deflated | gal5-4 |
| `tests/fixtures/pagefix/` | the fixture app with a page (the bench's) | gal5-4 |
| `tools/host_page_test.py` | the slice's suite (rules, zip, the handlers on a fake httpd, the wiring lints, the SDK cross-check) | all |
| `tools/host_sdk_page_test.py` | the SDK's `page` checks | gal5-4 |

`main/CMakeLists.txt` gains the four `page/*.c` sources and `"page"` on the include path.

### 3.2 URLs

```
GET  /apps/<slug>                      302 → /apps/<slug>/<token>/
GET  /apps/<slug>/                     302 → /apps/<slug>/<token>/
GET  /apps/<slug>/<seg>                302 → /apps/<slug>/<token>/ when seg is the token, else → /apps/<slug>/
GET  /apps/<slug>/<seg>/<path>         seg ≠ token → 302 /apps/<slug>/ ; seg = token → the file
     <path> ""          → zip member page/index.html
     <path> orb-page.js → generated, never the zip
     <path> otherwise   → zip member page/<path>, when the path rule passes, else 404
GET|POST /api/v1/apps/<slug>/<rest>    the app's registered handler, through the gate (§3.4)
OPTIONS  /api/v1/apps/<slug>/<rest>    the preflight (§3.4)
```

`<slug>` is the orb's slug rule (`[a-z0-9_]{1,23}`, `slug_ok` in `orb_app_manifest.c`). The
query string is ignored for matching. **The path rule** (`orb_page_path_ok`): 1-90 bytes of
`[A-Za-z0-9._-/]` only — so no `%` (no `%2e%2e`, no `%2f`), no `\`, no NUL — no leading or
trailing `/`, no `//`, and no segment that starts with `.` (so no `.`, no `..`, no dotfile).
The member looked up is `"page/" + path`, compared byte for byte with the zip's names, so an
entry the zip names `../x` or `page/../x` can never be the one served.

### 3.3 Serving a file (`orb_page_h_page`)

1. Every response under `/apps/`, whatever its status (200, 302, 404, 409, 422, 503), goes out
   through one helper that sets, before anything else:
   `Content-Security-Policy: sandbox allow-scripts allow-forms; default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; frame-src 'none'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`,
   `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`.
   No page response exists without them.
   The policy (v1.9.0, owner 2026-11-22: app pages can only talk to the orb) grants a page
   `'self'` and local bytes only. `'self'` is the URL the page was served from, which a
   sandboxed document's opaque origin does not change (Chromium, measured), so it is the orb,
   or the hub's editor origin when Orb Manager hosts the page (gal7-5, which sends the same
   directives). Inline script and style stay: the page's own code is the party contained, and
   inline code reaches no further than a file. `data:`/`blob:` serve images, media and fonts
   a page builds in the browser (the gallery's thumbnails are `blob:`), `blob:` workers too.
   `frame-src 'none'` keeps a page from framing the orb's settings page under its own
   buttons; `form-action` and `base-uri` are spelled because they never fall back to
   `default-src`. `T-csp-orb-only` judges the string: every fetch directive, along its
   fallback chain, holds only `'self'`, `'none'`, `data:`, `blob:`, `'unsafe-inline'`.
2. The app: `orb_page_os_app(slug, &editor_crc)` — an installed **card** row with an editor
   region (`editor_crc ≠ 0`); otherwise 404 `no page for this app`.
3. The card: `orb_page_os_card()` — no card → 503
   `there is no card in the orb`; a store or theme job holds it → 503
   `the card is busy: reload in a moment`, each with `Retry-After: 5`. Nothing reads the card.
   There is no shared-card answer: the card in the computer's hands is a rebooted,
   networkless card-reader boot (usb-sd-msc-plan.md §15), and this server never runs to tell you.
4. The region: one 32 KB PSRAM buffer for the request. `orb_pz_find` reads the end record and
   the central directory (≤ 32 KB, one piece), finds the member, reads its local header and
   proves it (§3.5). A region of the wrong build → 409
   `the card holds a different build of this app than the one installed: install it again`;
   a member that is not there → 404 `not found`; a region that refuses → 422
   `this app's page is damaged on the card: install the app again`.
5. The body: `Content-Type` from the extension table, `Content-Encoding: gzip`, chunked: the
   10-byte gzip header `1f 8b 08 00 00 00 00 00 00 ff`, the deflate stream read in ≤ 32 KB
   pieces (one card lock each, the build re-checked each time) and sent in ≤ 1460 B chunks,
   then the 8-byte trailer (the central directory's CRC-32 and uncompressed size, little
   endian). When the Origin is `null` (a module script, a `fetch` of the page's own JSON) the
   200 adds `Access-Control-Allow-Origin: null` and `Vary: Origin`; a 302 never does. A piece
   that fails after the first byte is out aborts the socket (h_app_editor's rule).

`/apps/<slug>/` itself first needs the page to exist: the token is issued (and the 302 sent)
only after step 2-4 found `page/index.html`.

### 3.4 The app's routes: the gate, the preflight, the registry (G3's door)

**The registry**, in `main/page/orb_page.h`:

```c
typedef struct {
    const char     *path;     /* what follows /api/v1/apps/<slug>/, e.g. "list"; [a-z0-9_-/], 1-32 B */
    httpd_method_t  method;   /* HTTP_GET or HTTP_POST */
    esp_err_t     (*handler)(httpd_req_t *req);
} orb_page_route_t;

/* Register an app's routes. `slug` and `routes` must outlive the program (string literals and
 * a static const array). Boot only: call before orb_net_start(); after the server is up it
 * answers ESP_ERR_INVALID_STATE. ESP_ERR_NO_MEM past ORB_PAGE_APPS_MAX (8) slugs,
 * ESP_ERR_INVALID_ARG for a bad slug, path, method, a NULL handler or a duplicate. */
esp_err_t orb_page_routes_add(const char *slug, const orb_page_route_t *routes, size_t n);
```

**How G3 plugs in.** `main/gallery/orb_photo_http.c` keeps its handlers `static esp_err_t
h_x(httpd_req_t *req)`, lists them in a `static const orb_page_route_t s_routes[]` (`{"list",
HTTP_GET, h_list}, {"add", HTTP_POST, h_add}, …` — paths without the prefix), and calls
`orb_page_routes_add("gallery", s_routes, sizeof s_routes / sizeof s_routes[0])` from its init,
called on `main.c`'s boot ladder before `orb_net_start()`. G3 registers no httpd route of its
own and touches no route table. When its handler runs the gate has passed: the token matched,
the Origin is absent or `null`, and the CORS headers are already set on the response; the
handler sets its own type and status, reads its query (`httpd_req_get_url_query_str`) and body
(`httpd_req_recv`) as any handler does, and never sets or reads a CORS header, the Origin or
`X-Orb-Page`. Its card rules (one piece per lock, 503 while shared) are its own.

**The request** (`orb_page_h_api`, GET and POST on `/api/v1/apps/*`), in this order:

| check | refusal |
|---|---|
| the path is `/api/v1/apps/<slug>/<rest>` with a valid slug and rest | 404 `{"error":"no such route"}` |
| `Origin` absent or `null` (case-insensitive, trimmed) | 403 `{"error":"an app's routes answer its own page only"}` |
| `orb_page_owner_ok(req)` (the seam; true today) | 403 `{"error":"not allowed"}` |
| `X-Orb-Page` present, and equal to the token issued to `<slug>` this boot | 403 `{"error":"this route answers its app's page only: open the page from the orb's settings"}` |
| `<slug>` is installed and `(<slug>, <rest>, method)` is registered | 404 `{"error":"no such route"}` |

Refusals are `application/json`, carry no CORS header, and a refused request that still has a
body to come closes the connection rather than draining it (`SO_LINGER` 0, return `ESP_FAIL`).
On a pass with `Origin: null` the dispatcher sets `Access-Control-Allow-Origin: null` and
`Vary: Origin`, then calls the handler and returns what it returns.

**The preflight** (`orb_page_h_preflight`, OPTIONS on `/api/v1/apps/*`): path as above else 404;
`Origin` must be `null` else 403; `Access-Control-Request-Method` `GET` or `POST` else 403;
`Access-Control-Request-Headers` absent or a comma list of `x-orb-page` and `content-type`
only (case-insensitive) else 403; the slug installed and `(<slug>, <rest>, that method)`
registered, else 404. Pass → `204` with `Access-Control-Allow-Origin: null`,
`Access-Control-Allow-Methods: GET, POST`, `Access-Control-Allow-Headers: X-Orb-Page,
Content-Type`, `Access-Control-Max-Age: 600`, `Vary: Origin`. A preflight carries no token
(the browser sends none), which is why it only says "this route exists": the request after it
is the one the gate judges.

**The OS gate** (`orb_page_os_gate`): `orb_net.c` registers every entry of its table except the
four page routes as `{uri, method, .handler = orb_page_os_gate, .user_ctx = &uris[i]}`. The gate
refuses `Origin: null` (403 `{"error":"an app page may call only its own app's routes"}`), asks
the owner seam, then calls `((const httpd_uri_t *)req->user_ctx)->handler(req)`. Every other
request reaches the handler exactly as before.

**The debug fixture route.** Under `CONFIG_ORB_DEBUG_HTTP` (on in `sdkconfig.defaults`, off for
a shelf build) `orb_page_init()` registers slug `pagefix`: `GET echo` →
`{"ok":true,"slug":"pagefix","method":"GET"}`, `POST echo` → reads at most 256 B of body →
`{"ok":true,"slug":"pagefix","method":"POST","bytes":N}`. It exists so the bench can prove the
whole path with `tests/fixtures/pagefix` before G3 lands.

### 3.5 The zip, bounded (`orb_pz_find`)

The reader takes the region's size and a read callback that refuses any range past it, and
proves, before it names a byte range to serve:

- The end record is the region's **last 22 bytes** (no comment: the SDK writes none),
  signature `PK\5\6`, disk numbers 0, the two entry counts equal, `cd_off + cd_size ==
  size − 22`, `cd_size ≤ 32768`, `46 × count ≤ cd_size`; any `0xFFFF`/`0xFFFFFFFF` (zip64) is
  refused.
- The central directory is walked record by record: each `PK\1\2`, each fixed part and its
  name, extra and comment inside `cd_size`, and the walk ends exactly at `cd_size` after
  `count` records.
- The wanted name must match **once**: a second record of the same name refuses the region
  (`ORB_PZ_DUP`).
- That record: method 8 (deflate; a stored page member is `ORB_PZ_STORED`), flag bits 0
  (encrypted) and 3 (data descriptor) clear, `comp_size ≥ 2`, `uncomp_size ≤ 8 MiB`, local
  header offset + 30 inside the data area (before `cd_off`).
- The local header: `PK\3\4`, the same method, the same CRC and sizes, the same name byte for
  byte; `data_off = lho + 30 + name_len + extra_len`, and `data_off + comp_size ≤ cd_off`.
- Every sum is checked for overflow in 64 bits.

Out: `{data_off, comp_size, uncomp_size, crc32}`. Nothing is inflated on the orb; the gzip
trailer's CRC is the central directory's, which the region's own CRC covered at store time.
The region is not re-checksummed per request (2 MiB per page load): a card someone rewrote
by hand serves what is on it, as any file would.

### 3.6 Threat model

What a **malicious app page** (app B's, sandboxed, opaque origin) can reach:

| attempt | answer | pinned by |
|---|---|---|
| fetch/POST app A's routes with B's token | 403, A's handler never runs, no CORS | `T-b-calls-a` |
| a form POST or no-cors fetch to A's routes (no header) | 403 | `T-no-token` |
| guess A's token | 2^128; compare is constant-time | `T-token-shape` |
| read A's token: fetch `/apps/A/` and follow the 302 | the 302 has no CORS header, so the read fails | `T-redirect-opaque` |
| frame A's page and steer clicks into it | `frame-ancestors 'none'` | `T-csp-everywhere` |
| fetch/POST any OS route (OTA, factory, `/api/v1/sd/*`, `/api/v1/apps/cfg`, settings writes) | 403 on `Origin: null` | `T-os-null-origin` |
| a form POST (`allow-forms`) to an OS route | 403 (a form POST sends `Origin: null`) | `T-os-null-origin` |
| navigate itself top-level to an OS page | allowed: the new document is the orb's, B's script is gone with it, and any POST it could cause is the form case above | (by construction) |
| a preflight to an OS route | 404/405, no CORS | `T-preflight-scope` |
| read A's page files or another app's | another app's directory needs that app's token; a member outside `page/`, `..`, `%2e%2e`, `\`, `//`, dotfiles → 404 | `T-traversal`, `T-other-app` |
| a zip built to lie (offsets, sizes, duplicates, stored, comment, zip64) | 422, nothing streamed | `T-zip-lies` |
| send its own app's data to another host: fetch/XHR, WebSocket, EventSource, beacon, `<a ping>`, img/script/style/font/media/worker/object/prefetch, a form | refused by the browser before any request leaves: every fetch directive is `'self'` or local bytes (`data:`, `blob:`), `form-action 'self'`, `frame-src 'none'` (v1.9.0, owner 2026-11-22) | `T-csp-orb-only` |
| the same, by navigating its own document (`location`, a link the owner clicks, `<meta refresh>`) with the data in the URL; an inline `<script type=speculationrules>` prefetch (allowed by `'unsafe-inline'`); WebRTC STUN/TURN; a hostname lookup (`dns-prefetch`, `preconnect`, and the DNS and TCP connect Chromium starts before refusing a blocked frame or form) | **not stopped** (Chromium 156, measured): no shipped CSP governs a document's own navigation (`navigate-to` never shipped), WebRTC or name lookups, and speculation rules ride `'unsafe-inline'`; the sandbox still refuses popups and navigating a framing document | — |
| GET-with-side-effects doors (`/api/v1/debug/*` on a debug build) via `<img src>` | **not stopped**: such a GET sends no Origin; any LAN web page can do the same today | — |

What a **normal web page on the LAN** (or any site the owner visits) can reach:

| attempt | answer | pinned by |
|---|---|---|
| call an app's routes | 403: no token, and a real Origin is refused even with one | `T-foreign-origin` |
| simple POSTs to OS routes (CSRF) | **unchanged from today** — the owner-auth seam's job | `T-os-unchanged` |
| frame an app page | refused (`frame-ancestors`) | `T-csp-everywhere` |
| DNS rebinding to the orb's address | app routes refuse its real Origin on POST; a rebinding attacker reads GETs and OS routes as today — a Host check belongs to owner auth | `T-foreign-origin` |

The **card**: a request while it is shared answers 503 and reads nothing (`T-card-503`); a
request for an app that is not installed, has no region, or whose card file is another build
answers 404/409 (`T-not-installed`); a stale token (the orb rebooted) redirects to a fresh one
(`T-stale-token`); a refused upload is not drained (`T-big-body`).

**The seam.** `orb_page_owner_ok(httpd_req_t *req)` is where owner auth sits when it is
designed: it will also be where a non-browser client of #27 (a script, Home Assistant) is
admitted to an app's routes, which today answer the page alone, and where a Host check against
DNS rebinding and a cross-site POST check for the OS routes go.

### 3.7 The settings page's Open button

`GET /api/v1/apps/settings?id=<slug>` gains `"page":"/apps/<slug>/"` right after `"title"` when
`orb_page_has(slug)` is 1 (installed card row, region of the installed build, `page/index.html`
present; cached per slug and `editor_crc` in PSRAM; card unavailable → -1, no key, no cache).
The page, in `openApp`, draws a first row with a `button.act` **Open** and the help line
`Opens <title>'s own page in a new tab.` when `d.page` is set, `window.open(d.page, "_blank",
"noopener")` on click. No page, no button.

### 3.8 The SDK

`app.json` `"page": "<dir>/index.html"`: `<dir>` `[a-z0-9_][a-z0-9_-]{0,31}`, a directory of the
app that is not its editor directory, holding `index.html`. Every regular file under it (dotfiles
and dot-directories skipped, symlinks refused, `orb-page.js` at its top refused because the OS
serves that name) rides the editor region as `page/<relative path>`, **deflated** (level 9),
sorted, after the editor's members, which stay stored. Names follow §3.2's path rule; at most
128 files; the central directory at most 32768 B; the region still ≤ `EDITOR_MAX`. An app with
a page and no editor gets a region of the `orb-app.js` stamp plus its page; `os_min` may ride
either. The region is read back before it ships, page members included.

## 4. Steps

| step | what | hard |
|---|---|---|
| gal5-1 | `orb_page_rules` + `orb_page_zip`, the suite's pure half | yes |
| gal5-2 | `orb_page` + `orb_page_os` + `orb_app_region_pread`, the suite's fake-httpd half | yes |
| gal5-3 | the wiring in `orb_net.c`, the Open button, the wiring lints | yes |
| gal5-4 | `orbsdk.py` `page`, the fixture app, the SDK suite and the cross-check | no |

## 5. What the bench checks (the orchestrator, on Gold)

Pack and install `tests/fixtures/pagefix`; open `http://<orb>/`, the fixture's row, **Open**;
the page's self-test lines read ok (own echo GET, own echo POST with a JSON body — a preflight —,
a refused OS fetch, a refused other-app fetch); its "Try an OS route" form lands on the 403
body and the orb does **not** play its test sound; reload after an orb reboot lands on a fresh
token; share the card over USB and reload: the 503 sentence; DevTools shows the CSP and
`Content-Encoding: gzip` on every file. Chrome and Safari both (Safari's opaque-origin CORS is
the one most likely to differ).

## 6. Open, for the owner

- **`frame-ancestors 'none'` was added to the plan's CSP** (clickjacking of an app page by
  another page or a LAN site). An app page therefore cannot be framed, even by itself.
- **OS routes now refuse `Origin: null`.** Nothing known sends it; a client that did would
  start getting 403.
- **App routes answer the page alone** until owner auth exists: a script or Home Assistant
  (#27) cannot call them yet.
- **A page-only app still has `editor_crc ≠ 0`**, and Orb Manager's Themes face reads that as
  "has an editor": G6 decides whether the gallery's row there needs a guard (Orb Manager is
  being retired).
