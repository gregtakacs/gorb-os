/* orb_page_rules.c — the page URI rules; see the header for what each one is for.
 *
 * Pure C on purpose (gal5-design §3.1): no IDF include, no allocator, no I/O, so
 * tools/host_page_test.py compiles this file verbatim and judges every answer against a model
 * written from the design's own words. Each clause below is a check that a request cannot walk
 * past, and the suite's --mutations run is what proves each clause bites.
 */
#include "orb_page_rules.h"

#include <stdio.h>
#include <string.h>

/* ^[a-z0-9_]{1,23}$ — the app manifest's rule, copied for its identity: the suite lifts
 * slug_ok out of main/app/orb_app_manifest.c and compares the two as text, so this cannot drift
 * into an ad-hoc copy of it (design §3.2). */
bool orb_page_slug_ok(const char *s)
{
    size_t n = 0;
    for (; s[n]; n++) {
        const char c = s[n];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_'))
            return false;
        if (n + 1 >= ORB_PAGE_SLUG_MAX)
            return false;
    }
    return n >= 1;
}

bool orb_page_path_ok(const char *p)
{
    if (p == NULL || p[0] == '\0')
        return false;
    bool seg = true;                    /* at the start of a segment: so also "no leading '/'" */
    for (size_t n = 0; p[n]; n++) {
        if (n >= ORB_PAGE_PATH_MAX)
            return false;                          /* over 90 bytes */
        const char c = p[n];
        if (c == '/') {
            if (seg)
                return false;                      /* a leading '/', or "//" */
            if (p[n + 1] == '\0')
                return false;                      /* no trailing '/' */
            seg = true;
            continue;
        }
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')
              || c == '.' || c == '_' || c == '-'))
            return false;   /* so: no '%', no '\', no space, no NUL — no encoded anything */
        if (seg && c == '.')
            return false;                          /* no '.', '..', no dotfile */
        seg = false;
    }
    return true;
}

bool orb_page_rest_ok(const char *r)
{
    if (r == NULL || r[0] == '\0')
        return false;
    bool seg = true;                    /* the same slash rule, so also "no leading '/'" here */
    for (size_t n = 0; r[n]; n++) {
        if (n >= ORB_PAGE_REST_MAX)
            return false;                          /* over 32 bytes */
        const char c = r[n];
        if (c == '/') {
            if (seg)
                return false;                      /* a leading '/', or "//" */
            if (r[n + 1] == '\0')
                return false;                      /* no trailing '/' */
            seg = true;
            continue;
        }
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-'))
            return false;                          /* no dot, upper case or percent at all */
        seg = false;
    }
    return true;
}
void orb_page_parse_uri(const char *uri, orb_page_uri_t *out)
{
    if (out == NULL)
        return;
    memset(out, 0, sizeof *out);
    if (uri == NULL)
        return;

    size_t len = 0;
    while (uri[len] && uri[len] != '?')
        len++;                                     /* a query never matters (§3.2) */
    if (len < 6 || memcmp(uri, "/apps/", 6) != 0)
        return;                                    /* NONE: /apps, /appsx/…, a bad prefix */

    size_t i = 6, js = 6;
    while (i < len && uri[i] != '/')
        i++;
    const size_t slug_len = i - js;
    if (slug_len >= ORB_PAGE_SLUG_MAX)
        return;
    char slug[ORB_PAGE_SLUG_MAX];
    memcpy(slug, uri + js, slug_len);
    slug[slug_len] = '\0';
    if (!orb_page_slug_ok(slug))
        return;                                    /* /apps/Bad/, /apps//x, /apps/ */
    memcpy(out->slug, slug, slug_len + 1);

    if (i == len || i + 1 == len) {
        out->kind = ORB_PU_ENTRY;                  /* /apps/<slug> and /apps/<slug>/ */
        return;
    }
    i++;                                           /* past the '/' after the slug */
    js = i;
    while (i < len && uri[i] != '/')
        i++;
    const size_t seg_len = i - js;
    const bool more = i < len;
    if (seg_len < sizeof out->seg) {               /* a longer seg leaves seg "" (§3.2) */
        memcpy(out->seg, uri + js, seg_len);
        out->seg[seg_len] = '\0';
    }
    if (!more) {
        out->kind = ORB_PU_DIR;
        return;
    }
    i++;                                           /* past the '/' after seg */
    out->kind = ORB_PU_FILE;
    const size_t path_len = len - i;
    if (path_len == 0) {
        out->path_ok = true;                       /* "" is index.html */
        return;
    }
    if (path_len > ORB_PAGE_PATH_MAX)
        return;                                    /* path "" and path_ok false */
    memcpy(out->path, uri + i, path_len);
    out->path[path_len] = '\0';
    out->path_ok = orb_page_path_ok(out->path);
}

bool orb_page_parse_api(const char *uri, char slug[ORB_PAGE_SLUG_MAX],
                        char rest[ORB_PAGE_REST_MAX + 1])
{
    if (slug == NULL || rest == NULL)
        return false;
    slug[0] = '\0';
    rest[0] = '\0';                                  /* a false answer names neither half */
    if (uri == NULL)
        return false;

    size_t len = 0;
    while (uri[len] && uri[len] != '?')
        len++;
    const size_t pre = 13;                         /* strlen("/api/v1/apps/") */
    if (len < pre || memcmp(uri, "/api/v1/apps/", pre) != 0)
        return false;

    size_t i = pre;
    while (i < len && uri[i] != '/')
        i++;
    if (i == len)
        return false;             /* /api/v1/apps/editor: no second slash — the OS's own route */
    const size_t slug_len = i - pre;
    if (slug_len >= ORB_PAGE_SLUG_MAX)
        return false;
    memcpy(slug, uri + pre, slug_len);
    slug[slug_len] = '\0';
    if (!orb_page_slug_ok(slug)) {
        slug[0] = '\0';
        return false;
    }

    i++;                                           /* past the '/' after the slug */
    const size_t rest_len = len - i;
    if (rest_len <= ORB_PAGE_REST_MAX) {
        memcpy(rest, uri + i, rest_len);
        rest[rest_len] = '\0';
        if (orb_page_rest_ok(rest))
            return true;
    }
    slug[0] = '\0';
    rest[0] = '\0';                                /* false leaves both halves empty */
    return false;
}

static int hex_digit(int c)                        /* lowercase hex only, else -1 */
{
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    return -1;
}

static bool ci_eq(const char *s, size_t n, const char *word)
{
    if (n != strlen(word))
        return false;
    for (size_t i = 0; i < n; i++) {
        char c = s[i];
        if (c >= 'A' && c <= 'Z')
            c = (char)(c - 'A' + 'a');
        if (c != word[i])
            return false;
    }
    return true;
}

bool orb_page_origin_is_null(const char *origin)
{
    if (origin == NULL)
        return false;
    size_t a = 0, b = strlen(origin);
    while (a < b && (origin[a] == ' ' || origin[a] == '\t'))
        a++;
    while (b > a && (origin[b - 1] == ' ' || origin[b - 1] == '\t'))
        b--;
    return ci_eq(origin + a, b - a, "null");
}
orb_page_gate_t orb_page_gate(const char *origin, const char *hdr_tok, const char *want_tok)
{
    if (origin != NULL && !orb_page_origin_is_null(origin))
        return ORB_PG_FOREIGN_ORIGIN;
    if (want_tok == NULL || hdr_tok == NULL)
        return ORB_PG_NO_TOKEN;
    if (!orb_page_tok_eq(hdr_tok, want_tok))
        return ORB_PG_BAD_TOKEN;
    return ORB_PG_ALLOW;
}

orb_page_pf_t orb_page_preflight(const char *origin, const char *req_method,
                                 const char *req_headers, int *method_out)
{
    if (method_out != NULL)
        *method_out = -1;
    if (!orb_page_origin_is_null(origin))
        return ORB_PF_ORIGIN;
    if (req_method == NULL)
        return ORB_PF_METHOD;
    int method;
    if (strcmp(req_method, "GET") == 0)
        method = 0;
    else if (strcmp(req_method, "POST") == 0)
        method = 1;
    else
        return ORB_PF_METHOD;                 /* exact: "get", "GET, POST" and "PUT" are refused */

    if (req_headers != NULL && req_headers[0] != '\0') {
        const size_t n = strlen(req_headers);
        size_t i = 0;
        while (i <= n) {
            size_t j = i;
            while (j < n && req_headers[j] != ',')
                j++;
            size_t a = i, b = j;
            while (a < b && (req_headers[a] == ' ' || req_headers[a] == '\t'))
                a++;
            while (b > a && (req_headers[b - 1] == ' ' || req_headers[b - 1] == '\t'))
                b--;
            if (b == a || !(ci_eq(req_headers + a, b - a, "x-orb-page")
                            || ci_eq(req_headers + a, b - a, "content-type")))
                return ORB_PF_HEADERS;        /* an empty item (",,") is a refusal too */
            if (j >= n)
                break;
            i = j + 1;
        }
    }
    if (method_out != NULL)
        *method_out = method;
    return ORB_PF_OK;
}

bool orb_page_tok_eq(const char *a, const char *b)
{
    if (a == NULL || b == NULL)
        return false;
    unsigned diff = 0u, bad = 0u;
    /* No early return and no break: the loop runs its full length whatever it finds, so the
     * time a request takes says nothing about how much of a token was right (T-token-shape).
     * The suite's lint reads this loop and refuses a branch that leaves it. */
    for (unsigned i = 0; i < ORB_PAGE_TOKEN_LEN; i++) {
        const int x = hex_digit((unsigned char)a[i]);
        const int y = hex_digit((unsigned char)b[i]);
        if (x < 0)
            bad |= 1u;
        if (y < 0)
            bad |= 2u;
        diff |= (unsigned)(x ^ y);
    }
    if (a[ORB_PAGE_TOKEN_LEN] != '\0' || b[ORB_PAGE_TOKEN_LEN] != '\0')
        return false;                                    /* exactly 32 digits, never more */
    return diff == 0u && bad == 0u;
}

void orb_page_tok_hex(const uint8_t raw[16], char out[ORB_PAGE_TOKEN_LEN + 1])
{
    for (unsigned i = 0; i < 16u; i++) {
        out[2 * i] = "0123456789abcdef"[(raw[i] >> 4) & 0xF];
        out[2 * i + 1] = "0123456789abcdef"[raw[i] & 0xF];
    }
    out[ORB_PAGE_TOKEN_LEN] = '\0';
}

const char *orb_page_mime(const char *path)
{
    static const struct { const char *ext, *type; } TAB[] = {
        { "html", "text/html; charset=utf-8" },
        { "htm", "text/html; charset=utf-8" },
        { "js", "text/javascript; charset=utf-8" },
        { "mjs", "text/javascript; charset=utf-8" },
        { "css", "text/css; charset=utf-8" },
        { "json", "application/json" },
        { "svg", "image/svg+xml" },
        { "png", "image/png" },
        { "jpg", "image/jpeg" },
        { "jpeg", "image/jpeg" },
        { "gif", "image/gif" },
        { "webp", "image/webp" },
        { "ico", "image/x-icon" },
        { "woff2", "font/woff2" },
        { "txt", "text/plain; charset=utf-8" },
        { "wasm", "application/wasm" },
        { "webmanifest", "application/manifest+json" },
    };
    if (path != NULL) {
        const size_t n = strlen(path);
        for (size_t i = n; i-- > 0;) {
            if (path[i] != '.')
                continue;
            const char *ext = path + i + 1;
            const size_t elen = n - i - 1;
            for (unsigned k = 0; k < sizeof TAB / sizeof TAB[0]; k++)
                if (ci_eq(ext, elen, TAB[k].ext))
                    return TAB[k].type;
            break;                          /* the last dot only: "a.b.zzz" is an unknown type */
        }
    }
    return "application/octet-stream";
}

/* design §3.4's generated file, one line and a newline. Four "%s" holes: the slug three times,
 * the token once. Nothing else in it is variable, and the suite pins the whole text. */
static const char JS_TEXT[] =
    "window.orbPage=Object.freeze({slug:\"%s\",api:\"/api/v1/apps/%s/\","
    "fetch:function(p,o){o=Object.assign({},o||{});var h=new Headers(o.headers||{});"
    "h.set(\"X-Orb-Page\",\"%s\");o.headers=h;"
    "return fetch(\"/api/v1/apps/%s/\"+String(p).replace(/^\\/+/,\"\"),o);}});\n";

size_t orb_page_js(char *out, size_t cap, const char *slug, const char *tok)
{
    if (out == NULL || cap == 0 || !orb_page_slug_ok(slug) || tok == NULL)
        return 0;
    for (unsigned i = 0; i < ORB_PAGE_TOKEN_LEN; i++)
        if (hex_digit((unsigned char)tok[i]) < 0)
            return 0;                                    /* 32 lowercase hex, nothing else */
    if (tok[ORB_PAGE_TOKEN_LEN] != '\0')
        return 0;
    const int n = snprintf(out, cap, JS_TEXT, slug, slug, tok, slug);
    if (n < 0 || (size_t)n >= cap)
        return 0;                                  /* too small: what is there is a truncation */
    return (size_t)n;
}

const char *orb_page_gate_body(orb_page_gate_t g)
{
    switch (g) {
    case ORB_PG_FOREIGN_ORIGIN:
        return "{\"error\":\"an app's routes answer its own page only\"}";
    case ORB_PG_NO_TOKEN:
    case ORB_PG_BAD_TOKEN:
        return "{\"error\":\"this route answers its app's page only: open the page from the "
               "orb's settings\"}";
    case ORB_PG_ALLOW:
    default:
        return NULL;
    }
}
