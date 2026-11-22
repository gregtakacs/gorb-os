/* orb_page_rules.h — every decision gal5 makes about a page URI, before any byte is read
 * (gal5-design §3.2, §3.4). The pure half of the page server, the pattern of
 * main/gallery/orb_photo_fmt.c: no IDF include, so tools/host_page_test.py compiles this .c as
 * it stands and pins each rule against its own model of the words in design §3.2.
 *
 * What lives here is a security boundary and nothing else: which URI is whose app's page, which
 * path stays inside that page, which request may reach an app's routes. The device half
 * (orb_page.c, gal5-2) calls these and decides nothing of its own; the httpd wiring (orb_net.c,
 * gal5-3) enforces what they answer. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* §3.2: the slug is the app manifest's, so the two caps are one number — the suite pins that
 * ORB_PAGE_SLUG_MAX equals ORBAPP_SLUG_MAX and that orb_page_slug_ok is slug_ok's code. */
#define ORB_PAGE_SLUG_MAX   24u    /* == ORBAPP_SLUG_MAX, NUL included */
#define ORB_PAGE_TOKEN_LEN  32u    /* hex digits; 16 random bytes */
#define ORB_PAGE_PATH_MAX   90u    /* a page path, after the token directory */
#define ORB_PAGE_MEMBER_MAX 96u    /* "page/" + path, NUL excluded */
#define ORB_PAGE_REST_MAX   32u    /* an app route's path after /api/v1/apps/<slug>/ */
/* §3.3 rule 1: on every response under /apps/, whatever its status. The one CSP that keeps a
 * page in its sandbox, out of every other document's frames, and talking to the orb alone:
 * 'self' is the URL the page came from (the orb, or the hub's relay origin when Orb Manager
 * hosts it; a sandboxed document's opaque origin does not change what 'self' matches), so
 * no fetch, image, script, style, font, media, worker, form or WebSocket reaches another
 * host. Inline script and style stay allowed: the page's own code is the party this policy
 * contains, and an inline script can reach no further than a file can. 'none' for frames
 * keeps a page from framing the orb's own settings page under its buttons. */
#define ORB_PAGE_CSP "sandbox allow-scripts allow-forms; default-src 'self'; " \
    "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; " \
    "img-src 'self' data: blob:; media-src 'self' data: blob:; font-src 'self' data:; " \
    "connect-src 'self'; worker-src 'self' blob:; frame-src 'none'; object-src 'none'; " \
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"

/* ^[a-z0-9_]{1,23}$ — the app manifest's rule (§3.2), byte for byte. */
bool orb_page_slug_ok(const char *s);

/* §3.2's path rule: 1-90 bytes of [A-Za-z0-9._-/], no leading or trailing '/', no "//", no
 * segment starting with '.'. The member it names is "page/" + path, so a refusal here is what
 * keeps a request inside the app's own page (T-traversal). */
bool orb_page_path_ok(const char *p);

/* An app route's path after /api/v1/apps/<slug>/: 1-32 bytes of [a-z0-9_-/], the same slash
 * rules, no dots at all — the registry's own key rule (§3.4), kept strict because the route
 * table is matched on these bytes. */
bool orb_page_rest_ok(const char *r);

typedef enum {
    ORB_PU_NONE = 0,   /* not a page URI, or a bad slug: 404 */
    ORB_PU_ENTRY,      /* /apps/<slug> or /apps/<slug>/ */
    ORB_PU_DIR,        /* /apps/<slug>/<seg>  (no slash after seg) */
    ORB_PU_FILE,       /* /apps/<slug>/<seg>/<path>; path may be "" */
} orb_page_uri_kind_t;

typedef struct {
    orb_page_uri_kind_t kind;
    char slug[ORB_PAGE_SLUG_MAX];
    char seg[ORB_PAGE_TOKEN_LEN + 1];   /* "" unless DIR/FILE; a seg longer than 32 → kind
                                        * stays DIR/FILE with seg "" (never equals a token) */
    char path[ORB_PAGE_PATH_MAX + 1];   /* FILE only: "" means index.html */
    bool path_ok;                      /* FILE only: orb_page_path_ok(path) or path == "" */
} orb_page_uri_t;

/* The §3.2 URL table, as one decision. The query never matters: parsing stops at the first
 * '?'. NULL or a URI that is not under /apps/ is ORB_PU_NONE with every field empty. */
void orb_page_parse_uri(const char *uri, orb_page_uri_t *out);

/* /api/v1/apps/<slug>/<rest>: true with slug and rest filled when the shape, the slug rule and
 * orb_page_rest_ok all pass. "/api/v1/apps/editor", "/api/v1/apps/settings" (no second slash)
 * are false: those are the OS's. */
bool orb_page_parse_api(const char *uri, char slug[ORB_PAGE_SLUG_MAX], char rest[ORB_PAGE_REST_MAX + 1]);

/* "null" in any case with surrounding spaces/tabs trimmed. NULL (absent) is false. */
bool orb_page_origin_is_null(const char *origin);

typedef enum {
    ORB_PG_ALLOW = 0,
    ORB_PG_FOREIGN_ORIGIN,   /* 403: an Origin that is present and not null */
    ORB_PG_NO_TOKEN,         /* 403: X-Orb-Page absent, or no token issued for the slug */
    ORB_PG_BAD_TOKEN,        /* 403: X-Orb-Page present and not the slug's token */
} orb_page_gate_t;

/* origin / hdr_tok NULL = header absent; want_tok NULL = no token issued this boot. The order
 * is design §3.4's: a foreign Origin is refused even with a good token, so a token that
 * leaked still cannot be spent from a real origin. */
orb_page_gate_t orb_page_gate(const char *origin, const char *hdr_tok, const char *want_tok);

typedef enum {
    ORB_PF_OK = 0,
    ORB_PF_ORIGIN,    /* Origin absent or not null */
    ORB_PF_METHOD,    /* Access-Control-Request-Method absent or not exactly GET / POST */
    ORB_PF_HEADERS,   /* a requested header outside x-orb-page, content-type */
} orb_page_pf_t;

/* req_headers NULL or "" = none requested. The list is comma separated, items trimmed of
 * spaces/tabs, compared case-insensitively; an empty item (",,") is ORB_PF_HEADERS. On OK,
 * *method_out is 0 for GET, 1 for POST. */
orb_page_pf_t orb_page_preflight(const char *origin, const char *req_method,
                                 const char *req_headers, int *method_out);

/* Constant time over ORB_PAGE_TOKEN_LEN bytes: true only when both are exactly 32 lowercase
 * hex digits and equal. NULL either side is false. The loop runs the full length always. */
bool orb_page_tok_eq(const char *a, const char *b);

/* 16 bytes → 32 lowercase hex digits + NUL. */
void orb_page_tok_hex(const uint8_t raw[16], char out[ORB_PAGE_TOKEN_LEN + 1]);

/* By the extension after the last '.', case-insensitive. Unknown or none:
 * "application/octet-stream". */
const char *orb_page_mime(const char *path);

/* The generated orb-page.js, exactly the text in "orb-page.js" below with <slug> and <tok>
 * substituted. Returns the length written (NUL excluded), or 0 when cap is too small, the slug
 * fails orb_page_slug_ok, or tok is not 32 lowercase hex. */
size_t orb_page_js(char *out, size_t cap, const char *slug, const char *tok);

/* A refused request's JSON body for a gate result (the status is always "403 Forbidden"):
 * the bodies under "Gate bodies" below. ORB_PG_ALLOW → NULL. */
const char *orb_page_gate_body(orb_page_gate_t g);

#ifdef __cplusplus
}
#endif
