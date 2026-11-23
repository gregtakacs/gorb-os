/* orb_page.h — the page server's door onto httpd (gal5-design §3.3, §3.4). Three handlers,
 * the gate that wraps every other route, the pass the K2 core hands it, the route registry G3
 * plugs into, the page-presence answer the settings page reads, and the owner-auth seam.
 *
 * The decisions themselves are pure and live in orb_page_rules.c; the OS facts live behind
 * orb_page_os.h. What is here is the wiring that cannot be pure — httpd calls, PSRAM
 * tables, the stream. The page server mints no token (page-auth-design §3.4): the K2 core
 * holds the page sessions, decides each page request, and passes the admitted one here. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "esp_http_server.h"

#ifdef __cplusplus
extern "C" {
#endif

/* §3.2/§3.3: the page server holds state for at most this many slugs — tokens, routes,
 * presence. ORB_APP_CAP installed apps is the floor (orb_page_os.c asserts it): nothing
 * can have a page that cannot be installed. */
#define ORB_PAGE_APPS_MAX 8u

/* §3.3 step 4: the one PSRAM buffer a page request holds, and the most any one card read
 * asks for. orb_page_os.c pins it against ORB_APP_REGION_PIECE and ORB_PZ_CD_MAX. */
#define ORB_PAGE_PIECE 32768u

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

/* Boot ladder, before orb_net_start() like orb_page_routes_add: idempotent; registers
 * the CONFIG_ORB_DEBUG_HTTP fixture's echo route under slug "pagefix" (§3.4). */
void orb_page_init(void);

/* The server is up: orb_page_routes_add answers ESP_ERR_INVALID_STATE from now. */
void orb_page_seal(void);

/* §71 ruling 4: a route set served to EVERY installed app holding `cap` (an orb_cap_t value,
 * e.g. CAP_PHOTOS), under that app's own /api/v1/apps/<slug>/; an app without it has none of
 * these routes (404, the same answer as an unknown route). Same rules as orb_page_routes_add:
 * boot only (ESP_ERR_INVALID_STATE once sealed); routes and the array must outlive the program;
 * ESP_ERR_INVALID_ARG for routes NULL, n 0, a bad path/method/NULL handler, a duplicate
 * (path, method) inside the set, cap >= 32, or a cap that already has a set; ESP_ERR_NO_MEM past
 * ORB_PAGE_CAP_SETS sets. A slug's own per-slug routes answer before any cap set. */
#define ORB_PAGE_CAP_SETS 2u
esp_err_t orb_page_routes_add_cap(unsigned cap, const orb_page_route_t *routes, size_t n);

/* The slug of the app whose route is being served — the installed row's own slug
 * (orb_app_t.slug), copied when the gate passed, never the bytes of the URI. Valid only inside
 * a route handler, on the httpd task, for the duration of that handler; NULL anywhere else
 * (before the gate, after the handler returns, on any OS route, in a preflight). */
const char *orb_page_route_slug(void);

/* Does this slug have a page? 1 yes, 0 no, -1 unknown (the card cannot answer right now,
 * nothing cached). §3.7: the settings row's Open button reads exactly this, cached per
 * slug and editor_crc in PSRAM. */
int orb_page_has(const char *slug);

/* Does this slug's region carry an EDITOR, as opposed to a page? 1 yes, 0 no, -1 unknown (the
 * card cannot answer right now, nothing cached). gal46: the same two answers of the same
 * region, because a region that holds only page/… members is a web page and not something to
 * author, and the hub reads this answer off the installed-app row to decide whether to offer
 * a Themes pane at all. The rule is the family's one rule — a root editor.json, or a root
 * index.html with no manifest — and orbnet.RegionHasEditor is its spelling in Go. Cached in
 * the same row as the page answer, so a board that asked one question about an app pays at
 * most one card probe for the other. */
int orb_page_editor_has(const char *slug);

/* page-auth-design §3.4: h_gate's hand-off before every page row. The admitted session's
 * slug and 32-hex token, or (NULL, NULL) for a request the core passed with no session (the
 * entry, a stale file URL, the preflight). Anything that is not a slug and a lower-case token
 * clears the pass. One httpd task: h_gate sets it, the handler reads it, h_gate clears it. */
void orb_page_set_pass(const char *slug, const char *tok);

/* THE owner-auth seam (gal5-design §3.6), as page-auth-design §3.4 builds it (plan §69
 * rule 2): true only when a pass is set and its slug is `slug` — the K2 core admitted a live
 * page session, opened by a signed, paired person, for this app from this address. Called by
 * orb_page_h_api before anything else a stranger could be refused for. OS routes do not ask
 * it: their K2 signature already judged them. */
bool orb_page_owner_ok(const char *slug);

esp_err_t orb_page_h_page(httpd_req_t *req);        /* GET      "/apps/..."        */
esp_err_t orb_page_h_api(httpd_req_t *req);         /* GET+POST "/api/v1/apps/..." */
esp_err_t orb_page_h_preflight(httpd_req_t *req);   /* OPTIONS  "/api/v1/apps/..." */

/* Every other route in orb_net.c's table: registered as {uri, method, .handler =
 * orb_page_os_gate, .user_ctx = &uris[i]}, it refuses Origin null, asks the seam, and
 * calls ((const httpd_uri_t *)req->user_ctx)->handler(req). A request it passes gets no
 * header from this gate at all (§3.4). */
esp_err_t orb_page_os_gate(httpd_req_t *req);

#ifdef __cplusplus
}
#endif
