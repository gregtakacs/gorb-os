# photos-perm-2: app routes by permission, and the route's own app slug

## Goal

Slice **photos-perm**, step 2 of 5 (`docs/app-platform-plan.md` §71 rulings 1, 3, 4). Today an
app's API routes (`/api/v1/apps/<slug>/<rest>`) exist only for a slug registered by name
(`orb_page_routes_add("gallery", ...)`). This step teaches the page server a second kind of
registration: **a route set served to every installed app that holds a permission** (a cap),
answered under that app's own slug, and absent (404, exactly like an unknown route) for an app
that does not hold it. It also gives a route handler the slug of the app whose page token the
request carried — taken from the OS's installed row, not from the request bytes — so step 3's
photo handlers can build that app's folder and nothing else. The photo routes themselves move
over in step 3; this step only adds the mechanism and pins it on the host.

## Read first

- `docs/app-platform-plan.md` §69 (slug-scoped token; "a token never reaches another app's routes")
  and §71.
- `main/page/orb_page.h` — `orb_page_route_t`, `orb_page_routes_add`, `ORB_PAGE_APPS_MAX`, the seal.
- `main/page/orb_page.c:372-430` (the registry: `regslot_t`, `reg_find`, `orb_page_routes_add`,
  `orb_page_seal`) and `:590-660` (`orb_page_h_api`, `orb_page_h_preflight`: the gate order —
  Origin, owner seam, token vs `tok_peek(slug)`, `orb_page_os_app`, `reg_find`, handler).
- `main/page/orb_page_os.h` / `main/page/orb_page_os.c` — the OS seam the page server asks; the
  host suite fakes exactly this header.
- `main/app/orb_svc.h:82` (`CAP_PHOTOS = 12`), `:265` `orb_svc_grants()` — the EFFECTIVE mask
  (declared AND not closed by the owner), and it does NOT count a call (unlike `orb_grant_ok`,
  which bumps a counter and logs a denial: never use `orb_grant_ok` here, it is asked on every
  request).
- `main/app/orb_app.h:453` `orb_app_find_slug` (matches the exact slug, then an alias — which is
  why the handler must get the ROW's slug, not the URI's).
- `tools/host_page_test.py:1620-` — "the httpd half": `orb_page.c` compiled verbatim on a fake
  httpd with `HTTP_FAKE_C` standing in for `orb_page_os.c`; its sections and its own mutants.
  Extend it the same way (a section function plus its mutants, not a rewrite).
- `/home/greg/.claude/projects/-home-greg-docker-Projects/memory/gorb-os-app-pages-sandboxed.md`
  (mounted read-only) — why the token is slug-scoped.

## Files owned

- modify: `main/page/orb_page.h` — the new registration and the route-slug accessor
- modify: `main/page/orb_page.c` — the cap route sets in the registry, dispatch, preflight
- modify: `main/page/orb_page_os.h` — one new seam function
- modify: `main/page/orb_page_os.c` — its device answer
- modify: `tools/host_page_test.py` — the fake of the new seam, a new section, its mutants

## Contract

`orb_page.h` (add; keep everything that is there):

```c
/* §71 ruling 4: a route set served to EVERY installed app holding `cap` (an orb_cap_t value,
 * e.g. CAP_PHOTOS), under that app's own /api/v1/apps/<slug>/; an app without it has none of
 * these routes (404, the same answer as an unknown route). Same rules as orb_page_routes_add:
 * boot only (ESP_ERR_INVALID_STATE once sealed); routes and the array must outlive the program;
 * ESP_ERR_INVALID_ARG for routes NULL, n 0, a bad path/method/NULL handler, a duplicate
 * (path, method) inside the set, cap >= 32, or a cap that already has a set; ESP_ERR_NO_MEM past
 * ORB_PAGE_CAP_SETS sets. */
#define ORB_PAGE_CAP_SETS 2u
esp_err_t orb_page_routes_add_cap(unsigned cap, const orb_page_route_t *routes, size_t n);

/* The slug of the app whose route is being served — the installed row's own slug
 * (orb_app_t.slug), copied when the gate passed, never the bytes of the URI. Valid only inside
 * a route handler, on the httpd task, for the duration of that handler; NULL anywhere else
 * (before the gate, after the handler returns, on any OS route, in a preflight). */
const char *orb_page_route_slug(void);
```

`orb_page_os.h` (add):

```c
/* §71 ruling 1: does the installed app `slug` (exact slug or its alias, as orb_page_os_app finds
 * it) hold `cap` right now — the EFFECTIVE grant (declared and not closed by the owner), asked
 * without counting a call. true copies the ROW's own slug (orb_app_t.slug, NUL-terminated) into
 * row_slug. false (row_slug[0] = 0 when row_slug != NULL) for NULL slug, NULL row_slug, no
 * installed row, cap >= 32, or the cap not held. */
bool orb_page_os_holds(const char *slug, unsigned cap, char row_slug[ORB_PAGE_SLUG_MAX]);
```

(`orb_page_os.h` must include `orb_page_rules.h` for `ORB_PAGE_SLUG_MAX`, or the constant is
spelled through it — whichever compiles in both the device build and the host fake.)

Device `orb_page_os_holds`: `orb_app_find_slug(slug)`; installed row; `orb_svc_grants(row) &
(1u << cap)`; copy `row->slug` with a bounded copy that refuses (false) a row slug that would not
fit.

Registry and dispatch in `orb_page.c`:

- A second PSRAM table (`EXT_RAM_BSS_ATTR`, like `s_reg`) of up to `ORB_PAGE_CAP_SETS`
  `{unsigned cap; const orb_page_route_t *routes; size_t n;}`.
- `reg_find(slug, rest, method)` keeps its per-slug answer first. When the slug has no
  per-slug match for (rest, method), it tries each cap set in table order whose cap
  `orb_page_os_holds(slug, cap, ...)` answers true. A route found through a cap set records the
  row slug that call copied; one found through a per-slug registration records the slug that
  registered it (`s_reg[i].slug`, which the registrant owns — e.g. the debug fixture's "pagefix").
  Shape it so `reg_find` hands the slug back to its caller (an out parameter) rather than writing
  a global from inside the lookup.
- `orb_page_h_api`: the order stays exactly as it is (Origin row 2, owner seam, token gate,
  `orb_page_os_app`, `reg_find`, presence, CORS header). Immediately before
  `route->handler(req)` copy the found slug into a file-static
  `char s_route_slug[ORB_PAGE_SLUG_MAX]` (PSRAM), set a `bool s_in_route`, call the handler,
  then clear both whatever the handler returned, and return its answer. `orb_page_route_slug()`
  answers `s_in_route ? s_route_slug : NULL`.
- `orb_page_h_preflight`: uses the same `reg_find` (so a cap route answers its preflight for an
  app that holds the cap and 404s for one that does not); it never sets the route slug.
- Nothing else in the gate changes. The token is still checked against the URI slug's token
  before any lookup, so app B's token never reaches app A's routes (already true; pin it with a
  check for a cap route).

## Behaviour and edge cases (each a check in the new section of `host_page_test.py`)

The fake `orb_page_os_holds` reads a per-app cap mask the driver sets (extend `appent_t` with a
`uint32_t caps` and an optional alias), and answers the ROW slug for an alias.

- Register a cap set for cap 12 with two routes (`list` GET, `add` POST) whose handlers answer
  `{"slug":"<orb_page_route_slug()>"}`. Two installed apps with page regions: `aa` holding cap 12,
  `bb` not. `GET /api/v1/apps/aa/list` with `aa`'s token → 200 and the body names `aa`.
  `GET /api/v1/apps/bb/list` with `bb`'s token → 404 with the same body as an unknown route.
- `aa`'s route with `bb`'s token → 403 (`ORB_PG_BAD_TOKEN`'s body), handler not called.
- Hold revoked between two requests (fake mask cleared) → the second answers 404.
- An alias: the fake row `cc` with alias `oldcc` holding cap 12 → `/api/v1/apps/oldcc/list` with
  `oldcc`'s token → the handler sees `orb_page_route_slug()` == `"cc"` (the row's), never `"oldcc"`.
- `orb_page_route_slug()` is NULL before any request, NULL from an OS route wrapped by
  `orb_page_os_gate`, and NULL after a handler returns (read it from a later OS route / the
  driver); a handler that returns `ESP_FAIL` still leaves it NULL afterwards.
- A per-slug route (`orb_page_routes_add("pagefix", ...)` style, the suite already has one) still
  answers as before and its handler sees its registered slug.
- A slug with both a per-slug route of the same path and a cap route: the per-slug one wins.
- Preflight `OPTIONS /api/v1/apps/aa/add` with `Access-Control-Request-Method: POST` → 204;
  the same for `bb` → 404.
- `orb_page_routes_add_cap`: cap 32 → INVALID_ARG; the same cap twice → INVALID_ARG; the third
  set → NO_MEM; after `orb_page_seal()` → INVALID_STATE; a duplicate path+method → INVALID_ARG;
  n 0 / NULL → INVALID_ARG.
- Mutants (at least; each must turn a check red): `reg_find` skips the holds test (cap routes for
  everyone); the holds test inverted; the route slug taken from the URI slug instead of the row's;
  the route slug not cleared after the handler; preflight bypasses the cap check; the cap set
  tried before the per-slug table; the duplicate-cap refusal removed; the seal fence removed from
  `orb_page_routes_add_cap`.
- Lint: `orb_page.c` never calls `orb_grant_ok` (it is a counting call).

## Acceptance criteria

1. `python3 tools/host_page_test.py` → exit 0, ends with its pass line, 0 failed.
2. `python3 tools/host_page_test.py --mutations` → exit 0, no `MISSED`.
3. `make check-sandbox` → green (the firmware builds: `orb_page_os.c` must compile against the
   real `orb_svc.h` / `orb_app.h`).

## Out of scope

- Moving the photo routes (step 3): leave `orb_photo_http.c`'s `orb_page_routes_add("gallery", ...)`
  exactly as it is in this step.
- Changing the gate's order, the token rules, `orb_page_owner_ok`, or §69's merge plans.
- Do not modify: `main/gallery/`, `main/app/`, `main/net/`, `apps/`, `tools/orb-manager/`,
  `tools/host_photo*_test.py`.

## Notes

- httpd answers every route from one task, which is why a file-static route slug is safe; say so
  in the comment beside it. A handler that blocks is still inside its own window.
- Internal RAM is the orb's cliff (memory note `gorb-os-internal-ram-under-clock.md`, mounted):
  new statics go in PSRAM (`EXT_RAM_BSS_ATTR`) as the registry's do.
- Comments describe the OS feature generically ("an app holding the permission"); the gallery
  may be named only as today's one holder.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
