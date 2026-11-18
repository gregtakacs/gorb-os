# gal5-3: wire the page server into httpd, gate every OS route, and give the settings page its Open button

## Goal

Slice G5 of `docs/gallery-plan.md` §2.8, step 3 of 4 (`docs/specs/gal5-design.md` §2, §3.4,
§3.7). gal5-2 wrote the handlers; this step makes the orb use them: the wildcard matcher, the
four page routes at the end of the route table, `orb_page_os_gate` around **every** other
route (so a sandboxed page's `Origin: null` reaches no OS route), the table ceiling, the
`"page"` key on `GET /api/v1/apps/settings`, and the **Open** button on the orb's settings
page (`main/net/settings.html`, served at `http://<orb>/`). The wiring is pinned by lints in
`tools/host_page_test.py` and by `tools/host_settings_page_test.py`, each with mutants.

## Read first

- `docs/specs/gal5-design.md` §2 (the OS-route rule), §3.4 (the OS gate: how the table
  entries are wrapped), §3.7 (the Open button and the `page` key, verbatim).
- `main/page/orb_page.h` — the handlers, `orb_page_init`, `orb_page_seal`, `orb_page_has`,
  `orb_page_os_gate` (gal5-2).
- `main/net/orb_net.c` lines 8660-8740 (`net_start_httpd`'s `cfg`, the `max_uri_handlers`
  comment and its history, which this step extends by one sentence), 8836-8950 (the `uris[]`
  table and the registration loop), 7586-7640 (`h_app_settings`, its `snprintf` into `b[256]`
  and `json_put`).
- `/opt/esp/esp-idf/components/esp_http_server/src/httpd_uri.c` lines 24-81
  (`httpd_uri_match_wildcard`: a template without a trailing `*` or `?` still matches exactly,
  so the 72 existing routes match as before) and `httpd_find_uri_handler` below it (first match
  in slot order: the wildcards must be registered **last**).
- `main/net/settings.html` lines 150-160 (`el`), 875-912 (`openApp`, `loadApps`), the `.act`
  button class (~line 439, 838).
- `tools/host_settings_page_test.py` — its checks (`calls`, `doors`, `served`, `gone`); the
  `"/apps",` retired-route check at ~line 95 must keep passing unchanged (`"/apps/*",` is not
  `"/apps",`).
- `tools/host_tz_test.py` ~line 960 — the textual route count against `max_uri_handlers`.
- `tools/host_page_test.py` — add a `section_wiring()` with its lints and lint mutants.

## Files owned

- modify: `main/net/orb_net.c` — the include, the matcher, the ceiling, the table's four routes, the gated registration loop, init/seal, the `page` key
- modify: `main/net/settings.html` — the Open button
- modify: `tools/host_page_test.py` — the wiring lints and their mutants
- modify: `tools/host_settings_page_test.py` — the Open button's checks

## Contract

**`net_start_httpd`** (`main/net/orb_net.c`):

- `#include "orb_page.h"` beside the other includes.
- `cfg.uri_match_fn = httpd_uri_match_wildcard;` with a comment: the four page routes are
  prefix routes (`/apps/*`, `/api/v1/apps/*`), every other template has no wildcard and still
  matches exactly, and the wildcards sit last in the table because httpd takes the first match.
- `cfg.max_uri_handlers = 84;`, and one sentence appended to the comment above it: gal5's four
  page routes (`/apps/*` GET, `/api/v1/apps/*` GET, POST, OPTIONS) bring the textual count to
  76, so the ceiling moves to 84.
- The table's **last four** entries, after the captive probes, in this order:

```c
        /* gal5 (gallery-plan §2.8, gal5-design §3): app pages and their own routes. Prefix
         * routes, so they stay LAST: httpd answers the first match, and every exact route
         * above must win over them. Only these four are not wrapped by orb_page_os_gate. */
        { .uri = "/apps/*",        .method = HTTP_GET,     .handler = orb_page_h_page },
        { .uri = "/api/v1/apps/*", .method = HTTP_GET,     .handler = orb_page_h_api },
        { .uri = "/api/v1/apps/*", .method = HTTP_POST,    .handler = orb_page_h_api },
        { .uri = "/api/v1/apps/*", .method = HTTP_OPTIONS, .handler = orb_page_h_preflight },
```

- `orb_page_init();` before the registration loop, `orb_page_seal();` after it.
- The loop registers each entry whose handler is one of the three page handlers as it is, and
  every other entry as a copy with `.handler = orb_page_os_gate` and `.user_ctx = (void *)&uris[i]`
  (the table is `static const`, so the pointer outlives the server). The existing error log on
  a failed registration stays.

**`h_app_settings`**: when `orb_page_has(a->slug) == 1`, the opening object gains
`"page":"/apps/<slug>/"` right after `"title"` (the slug is already JSON-safe by the slug rule;
use the escaped `e_slug` anyway). `0` and `-1` add nothing. Nothing else in the answer changes.

**`settings.html`, `openApp`**: after the settings answer arrives, when `d.page` is a string
starting with `/apps/`, the body's first row is an `el("button", "act", "Open")` followed by an
`el("span", "help", …)` reading exactly `Opens <title>'s own page in a new tab.` (`<title>` is
`app.title || app.slug`), and the button's `onclick` is
`function () { window.open(d.page, "_blank", "noopener"); }`. With a page and no hub-shown
settings the body is that row alone (no "No settings to change here."); with both, the Open
row comes first, then the settings rows as today. No page → exactly today's page. Use the
page's existing classes only; add no CSS unless the row needs one rule to lay the button and
the help text on one line (then one rule, in the existing `<style>`, using the existing
spacing values).

## Behaviour and edge cases

- Every OS route keeps its URI, method and handler; the only behaviour it gains is the gate's
  `Origin: null` refusal (gal5-design §2). Two known side effects are accepted and must be
  named in the comment above the four routes: a GET to a POST-only `/api/v1/apps/<word>` route
  now answers the page dispatcher's 404 rather than httpd's 405, and an OPTIONS to one of them
  answers 404 rather than 405.
- No `Access-Control-` literal may appear in `orb_net.c`: CORS lives in `main/page/` alone.
- The setup boot (SoftAP) registers the same table; nothing there changes.

**Lints in `section_wiring()`** of `tools/host_page_test.py`, each printing a line with the id
and each with at least one lint mutant (a text swap that the lint must catch):

- `W-matcher`: `uri_match_fn = httpd_uri_match_wildcard` inside `net_start_httpd`.
- `W-last-four`: the table's final four `{ .uri = …}` entries are exactly the four above, in
  order; no other table entry's URI contains `*` or ends in `?`.
- `W-gate-all`: the registration loop wraps every non-page entry with `orb_page_os_gate` and
  `&uris[i]`, and the only handlers it leaves unwrapped are the three page handlers.
- `W-init-seal`: `orb_page_init()` precedes and `orb_page_seal()` follows the loop.
- `W-ceiling`: `max_uri_handlers` is 84 and the textual count is ≤ it.
- `W-no-cors-in-net`: no `Access-Control-` in `orb_net.c`.
- `W-page-key`: `h_app_settings` calls `orb_page_has(` and its output carries `\"page\":\"/apps/`.
- `W-open-button`: `settings.html`'s `openApp` makes the Open button only under a `d.page`
  test, opens with `"noopener"`, and holds the help text verbatim.

**`tools/host_settings_page_test.py`** gains the Open button: the call to `window.open` is
known to its `calls` check (add `open` to what it accepts only as a method of `window`, not as
a bare function), the button is conditional on `d.page`, and the `noopener` feature is
present. It must still pass every existing check unchanged.

## Acceptance criteria

1. `python3 tools/host_page_test.py` → `N passed, 0 failed`; its output has lines with
   `W-matcher W-last-four W-gate-all W-init-seal W-ceiling W-no-cors-in-net W-page-key
   W-open-button` and every gal5-2 id still.
2. `python3 tools/host_page_test.py --mutations` → `mutants caught M/M`, no `MISSED`, M at
   least gal5-2's count plus 8.
3. `python3 tools/host_settings_page_test.py` → passes; `python3 tools/host_tz_test.py` → passes.
4. `make check-host PYTHON=/usr/bin/python3` → all `ok`.
5. The firmware builds in-tree and from `sdkconfig.defaults` in a scratch dir.

## Out of scope

- `main/page/*` (gal5-2's; if a wiring need truly requires a change there, report it rather
  than make it), `main/app/*`, the SDK, the fixture app.
- No other route changes, no CORS on any OS route, no new page or link on the settings page
  besides the Open row, no restyle.

## Notes

- The settings page is a phone page; the button must not widen the row past a phone's width
  (the existing `.btns`/`.row` layout wraps; follow it). The orchestrator clicks it through on
  the real orb afterwards; the worker has no device and must not look for one.
