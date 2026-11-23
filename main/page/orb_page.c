/* orb_page.c — the page server on the httpd task (gal5-design §3.3, §3.4).
 *
 * Three handlers and one gate, over two seams: every decision of shape and permission is
 * the pure orb_page_rules.c's, and every fact about the machine is orb_page_os.h's. What
 * lives HERE is only the ordering §3.3 prescribes, the PSRAM tables §3.4 names, and the
 * stream — one ≤ 32 KB piece per card lock, sent in ≤ 1460 B chunks between locks, the
 * body framed as gzip straight off the deflated member (§3.3 step 5). No byte of the card
 * is held while a socket is written, and no response under /apps/ leaves without the four
 * headers of §3.3 step 1.
 *
 * All three handlers run on the one httpd task, so nothing here takes a lock. The tables
 * are written by boot (orb_page_routes_add, orb_page_init — fenced by orb_page_seal) and
 * by the httpd task alone after that.
 *
 * Ruling 13 again, since this is the file a later edit could violate without noticing:
 * no allocator call but orb_page_os_alloc/free, no stack buffer over 160 B in a handler,
 * every static table EXT_RAM_BSS_ATTR, and no orb_sd_lock anywhere in main/page/. */
#include "orb_page.h"

#include <stdio.h>
#include <string.h>

#include "sdkconfig.h"

#include "esp_attr.h"          /* EXT_RAM_BSS_ATTR — every table below is PSRAM (ruling 13) */
#include "esp_log.h"

#include "orb_page_os.h"
#include "orb_page_rules.h"
#include "orb_page_zip.h"

static const char *TAG = "page";

/* §3.3's sentences, verbatim — the page shows them and the suite pins them. */
static const char S_NOPAGE[]   = "no page for this app";
static const char S_NOTFOUND[] = "not found";
static const char S_NOCARD[]   = "there is no card in the orb";
static const char S_BUSY[]     = "the card is busy: reload in a moment";
static const char S_VERSION[]  = "the card holds a different build of this app than the one installed: install it again";
static const char S_DAMAGED[]  = "this app's page is damaged on the card: install the app again";
static const char S_NOMEM[]    = "the orb is short of memory: reload in a moment";
static const char S_RETRY5[]   = "5";

/* §3.4's JSON bodies. The two token/Origin sentences come from orb_page_gate_body, not a
 * local copy: one text, one owner. */
static const char J_NOROUTE[]    = "{\"error\":\"no such route\"}";
static const char J_NOTALLOWED[] = "{\"error\":\"not allowed\"}";
static const char J_OSGATE[]     = "{\"error\":\"an app page may call only its own app's routes\"}";

/* ------------------------------------------------------------------ responses -- */

/* §3.3 step 1: the one place the four page headers are set, and the one place the CSP
 * string appears in this file. Values are literals because httpd_resp_set_hdr stores the
 * POINTER — a header value must outlive the call, and only a literal promises that. */
static void page_hdrs(httpd_req_t *req)
{
    (void)httpd_resp_set_hdr(req, "Content-Security-Policy", ORB_PAGE_CSP);
    (void)httpd_resp_set_hdr(req, "X-Content-Type-Options", "nosniff");
    (void)httpd_resp_set_hdr(req, "Referrer-Policy", "no-referrer");
    (void)httpd_resp_set_hdr(req, "Cache-Control", "no-store");
}

/* A page response's body: text/plain of §3.3, whatever the status. page_hdrs() has run
 * before this and nothing here sets a CORS header: a refusal never carries one, and the
 * 200s set their own where §3.3 step 5 allows one. */
static esp_err_t page_send(httpd_req_t *req, const char *status, const char *body,
                           const char *retry)
{
    httpd_resp_set_type(req, "text/plain; charset=utf-8");
    if (retry != NULL) (void)httpd_resp_set_hdr(req, "Retry-After", retry);
    httpd_resp_set_status(req, status);
    return httpd_resp_sendstr(req, body);
}

/* page-auth-design §3.4: the entry's 302 to the orb's own page, /#open=<slug>, which makes the
 * signed open (paired) or leads to the pairing (unpaired). Same frame rule as page_redirect. */
static esp_err_t page_redirect_open(httpd_req_t *req, const char *slug)
{
    char loc[32];                               /* "/#open=" + 23 + NUL */
    snprintf(loc, sizeof loc, "/#open=%s", slug);
    httpd_resp_set_status(req, "302 Found");
    (void)httpd_resp_set_hdr(req, "Location", loc);
    return httpd_resp_sendstr(req, "");         /* no CORS header on a 302, ever */
}

/* A 302 to /apps/<slug>/ or /apps/<slug>/<tok>/. The Location value is built in a buffer
 * that lives until the response is sent — this frame owns both the buffer and the send,
 * the way orb_net.c's editor_sink_t learned that a pointer header must (2026-10-27). */
static esp_err_t page_redirect(httpd_req_t *req, const char *slug, const char *tok)
{
    char loc[66];                               /* "/apps/" + 23 + "/" + 32 + "/" + NUL */
    if (tok != NULL) snprintf(loc, sizeof loc, "/apps/%s/%s/", slug, tok);
    else             snprintf(loc, sizeof loc, "/apps/%s/", slug);
    (void)httpd_resp_set_hdr(req, "Location", loc);
    httpd_resp_set_status(req, "302 Found");
    return httpd_resp_sendstr(req, "");         /* no CORS header on a 302, ever (§2, T-redirect-opaque) */
}

/* A header into a fixed buffer. 0 = absent; 1 = present, value in val; 2 = present but
 * too long for the buffer — everywhere that reads a value, a truncated one is treated as
 * present-and-wrong (a foreign Origin, a bad token, bad requested headers), so val gets
 * a sentinel no rule can mistake for a good value. */
static int hdr_opt(httpd_req_t *req, const char *key, char *val, size_t cap)
{
    val[0] = '\0';
    const esp_err_t e = httpd_req_get_hdr_value_str(req, key, val, cap);
    if (e == ESP_OK) return 1;
    if (e == ESP_ERR_HTTPD_RESULT_TRUNC) { val[0] = '\1'; val[1] = '\0'; return 2; }
    val[0] = '\0';
    return 0;
}

/* A §3.4 refusal: JSON, no CORS, and a body still coming means the connection dies with
 * a RST rather than the httpd task draining bytes nobody will read (T-big-body). */
static esp_err_t refuse_json(httpd_req_t *req, const char *status, const char *body)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_status(req, status);
    const esp_err_t sent = httpd_resp_sendstr(req, body);
    if (req->content_len > 0) {
        orb_page_os_abort(req);
        return ESP_FAIL;
    }
    return sent;
}

/* ------------------------------------------------------------------- the pass -- */

/* page-auth-design §3.4: the page server mints nothing. The K2 core decides whether a page
 * request carries a live session for its slug from its address, and h_gate hands that verdict
 * here before it calls a page row: the admitted session's slug and token, or nothing. The httpd
 * is one task (the posture of orb_net.c's s_gate_idx), so two PSRAM statics are the whole of it;
 * h_gate clears them again after the handler. */
EXT_RAM_BSS_ATTR static char s_pass_slug[ORB_PAGE_SLUG_MAX];
EXT_RAM_BSS_ATTR static char s_pass_tok[ORB_PAGE_TOKEN_LEN + 1];

void orb_page_set_pass(const char *slug, const char *tok)
{
    s_pass_slug[0] = '\0';
    s_pass_tok[0] = '\0';
    if (slug == NULL || tok == NULL || !orb_page_slug_ok(slug) || strlen(tok) != ORB_PAGE_TOKEN_LEN)
        return;                                 /* anything else is no pass at all */
    for (unsigned i = 0; i < ORB_PAGE_TOKEN_LEN; i++)
        if (!((tok[i] >= '0' && tok[i] <= '9') || (tok[i] >= 'a' && tok[i] <= 'f'))) return;
    snprintf(s_pass_slug, sizeof s_pass_slug, "%s", slug);
    snprintf(s_pass_tok, sizeof s_pass_tok, "%s", tok);
}

/* The pass's token when the pass is for this slug, else NULL. */
static const char *pass_tok(const char *slug)
{
    if (s_pass_slug[0] == '\0' || slug == NULL || strcmp(s_pass_slug, slug) != 0) return NULL;
    return s_pass_tok;
}

/* A token header that is present but too long to read is present-and-wrong (§3.4), and the
 * rules' compare reads ORB_PAGE_TOKEN_LEN bytes and the NUL after them with no early exit —
 * so the stand-in is a whole token's length of a character no token can hold. */
static const char TOK_TRUNC[ORB_PAGE_TOKEN_LEN + 2] = "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!";

/* ------------------------------------------------------------ presence cache --- */

/* §3.7's answer and gal46's, cached by slug + editor_crc so the settings list and the
 * installed-app row each pay one card probe per install, not one per row refresh.
 *
 * Two questions, one row, because they are asked of one region and answering either alone
 * means reading the card twice: does this app have a PAGE (the Open button), and does the
 * same region carry an EDITOR (the hub's Themes pane)? G5 put the page in D37's region, so
 * the two came apart — gallery answers yes and no — and the hub cannot tell from a region's
 * checksum which way a card's bytes fall. Only answers the region itself gave are ever
 * cached: a no that came from damage, an unreadable card or an OOM is the orb's bad day, not
 * the app's fact, and the next question must look again. */
#define PRES_PAGE   1u
#define PRES_EDIT   2u

/* One question's answer. PRES_CANT means the region was never read, so nothing was said:
 * orb_page_has reads it as the 404 a page that cannot be read already is, and
 * orb_page_editor_has passes it on as the -1 that keeps an installed row's old answer. */
#define PRES_YES    1
#define PRES_NO     0
#define PRES_CANT   (-1)

typedef struct {
    char     slug[ORB_PAGE_SLUG_MAX];           /* "" = a free slot */
    uint32_t crc;                               /* the editor_crc these answers are about */
    int8_t   has;                               /* the page answer, 0 or 1 */
    int8_t   ed;                                /* the editor answer, 0 or 1 */
    uint8_t  known;                             /* which of the two these bytes answered */
} presslot_t;

EXT_RAM_BSS_ATTR static presslot_t s_has[ORB_PAGE_APPS_MAX];
EXT_RAM_BSS_ATTR static unsigned   s_has_rr;    /* reclaims the oldest slot when the table is full */

typedef struct {
    const char *slug;
    uint32_t    crc;
    uint32_t    size;                           /* the region's size, from the n == 0 read */
    esp_err_t   err;                            /* the first pread refusal seen, if any */
} piecectx_t;

/* The reader callback §3.5's contract asks for: never a range past the region (proved
 * here in 64 bits before the door is knocked on), never a piece past ORB_PAGE_PIECE
 * (the zip reader never asks, and an ask that did is itself a refusal), and one
 * orb_page_os_pread — one card lock — per call. */
static int piece_read(void *vctx, uint32_t off, uint8_t *dst, uint32_t n)
{
    piecectx_t *k = (piecectx_t *)vctx;
    if (n == 0u || n > ORB_PAGE_PIECE || (uint64_t)off + (uint64_t)n > (uint64_t)k->size)
        return -1;
    uint32_t sz = 0;
    const esp_err_t e = orb_page_os_pread(k->slug, k->crc, off, dst, n, &sz);
    if (e != ESP_OK) {
        if (k->err == ESP_OK) k->err = e;
        return -1;
    }
    return 0;
}

/* Is `member` one of this region's records? The reader's own verdicts, in the three answers
 * this table holds: a name it found, a name it looked for and did not find, and everything
 * else — a zip that lies, a stored member, a card that refused mid-read — which is the card
 * not having answered rather than the region having said no. */
static int pz_member(uint8_t *buf, piecectx_t *k, const char *member, bool any_method)
{
    orb_pz_entry_t ent;
    const orb_pz_res_t r = orb_pz_find(piece_read, k, k->size, buf, ORB_PAGE_PIECE, member,
                                       &ent, NULL);
    if (r == ORB_PZ_OK)        { return PRES_YES; }
    /* The page server can only send a deflated member, so for the page a stored one is no
     * answer. The editor question is only "is it there": the shipped editors pack every member
     * stored (method 0), and the hub opens them, so a stored record is a yes. */
    if (r == ORB_PZ_STORED && any_method) { return PRES_YES; }
    if (r == ORB_PZ_NOT_FOUND) { return PRES_NO;  }
    return PRES_CANT;
}

/* Does the region carry an editor? The family's one rule, the hub's own serveEditor rule and
 * orbnet.RegionHasEditor spelled in C: the manifest when the region ships one, a root
 * index.html when it ships no manifest at all, and NEVER page/index.html — that member is a
 * page, which is the whole distinction gal46 draws. */
static int pz_editor(uint8_t *buf, piecectx_t *k)
{
    const int manifest = pz_member(buf, k, "editor.json", true);
    if (manifest != PRES_NO) return manifest;   /* yes, or a card that never answered */
    return pz_member(buf, k, "index.html", true);
}

/* One card session, both answers. Each comes back PRES_YES, PRES_NO or PRES_CANT, and the
 * return value names the ones the REGION gave — the only ones worth caching. Runs with the
 * card known READY and the row known installed, and asks a region for up to three names: the
 * page's, the manifest's, and a root index.html when the manifest is not there. */
static unsigned pres_probe(const char *slug, uint32_t crc, int *page, int *edit)
{
    *page = *edit = PRES_CANT;
    uint8_t *buf = (uint8_t *)orb_page_os_alloc(ORB_PAGE_PIECE);
    if (buf == NULL) return 0;                  /* short of memory today: nothing was said */
    piecectx_t k = { .slug = slug, .crc = crc, .size = 0, .err = ESP_OK };
    const esp_err_t e = orb_page_os_pread(slug, crc, 0, NULL, 0, &k.size);
    unsigned got = 0;
    if (e == ESP_OK && k.size != 0) {
        *page = pz_member(buf, &k, "page/index.html", false);
        *edit = pz_editor(buf, &k);
        if (*page != PRES_CANT) got |= PRES_PAGE;
        if (*edit != PRES_CANT) got |= PRES_EDIT;
    }
    orb_page_os_free(buf);
    return got;
}

/* The row this slug and build already answered, or NULL. Answers are held under the crc they
 * were read out of because that is the build they describe: the card holding another build's
 * bytes is a different region and every question about it is open again. */
static const presslot_t *pres_peek(const char *slug, uint32_t crc)
{
    for (unsigned i = 0; i < ORB_PAGE_APPS_MAX; i++)
        if (s_has[i].slug[0] && strcmp(s_has[i].slug, slug) == 0 && s_has[i].crc == crc)
            return &s_has[i];
    return NULL;
}

/* Puts the answers the region gave into the table: this slug's row first, then a free row,
 * then the oldest (s_has_rr turns, so the eviction is fair rather than always slot 0). A row
 * whose build or slug changed loses both answers before the new ones merge in, so a stale
 * answer never rides under a fresh crc. */
static void pres_cache(const char *slug, uint32_t crc, unsigned got, int page, int edit)
{
    if (got == 0u) return;
    unsigned at = ORB_PAGE_APPS_MAX;
    for (unsigned i = 0; i < ORB_PAGE_APPS_MAX; i++)                     /* this slug's row */
        if (s_has[i].slug[0] && strcmp(s_has[i].slug, slug) == 0) { at = i; break; }
    if (at == ORB_PAGE_APPS_MAX)
        for (unsigned i = 0; i < ORB_PAGE_APPS_MAX; i++)                 /* a free row */
            if (!s_has[i].slug[0]) { at = i; break; }
    if (at == ORB_PAGE_APPS_MAX) {                                       /* the oldest */
        at = s_has_rr;
        s_has_rr = (s_has_rr + 1u) % ORB_PAGE_APPS_MAX;
    }
    if (strcmp(s_has[at].slug, slug) != 0 || s_has[at].crc != crc) s_has[at].known = 0;
    snprintf(s_has[at].slug, sizeof s_has[at].slug, "%s", slug);
    s_has[at].crc = crc;
    if (got & PRES_PAGE) { s_has[at].has = (int8_t)page; s_has[at].known |= PRES_PAGE; }
    if (got & PRES_EDIT) { s_has[at].ed = (int8_t)edit;  s_has[at].known |= PRES_EDIT; }
}

/* One question about one build's region: from the table when the table holds the answer and
 * from the card when it does not. *busy names the one PRES_CANT that is the CARD's silence —
 * it is not READY, so nothing was read and nothing is claimed — which is the answer an
 * installed row refuses to act on. A PRES_CANT that is not busy came from the region's own
 * bytes being unreadable, and each caller reads that its own door's way. */
static int pres_ask(const char *slug, uint32_t crc, unsigned want, bool *busy)
{
    *busy = false;
    const presslot_t *row = pres_peek(slug, crc);
    if (row != NULL && (row->known & want) != 0) return want == PRES_PAGE ? row->has : row->ed;
    if (orb_page_os_card() != ORB_PAGE_CARD_READY) { *busy = true; return PRES_CANT; }
    int page = PRES_CANT, edit = PRES_CANT;
    const unsigned got = pres_probe(slug, crc, &page, &edit);
    pres_cache(slug, crc, got, page, edit);
    return want == PRES_PAGE ? page : edit;
}

/* §3.3 step 4: a card answer that arrives before any byte keeps its own status. */
static esp_err_t pread_status(httpd_req_t *req, esp_err_t e)
{
    switch (e) {
    case ESP_ERR_INVALID_STATE:   return page_send(req, "503 Service Unavailable", S_BUSY, S_RETRY5);
    case ESP_ERR_NOT_FOUND:       return page_send(req, "404 Not Found", S_NOPAGE, NULL);
    case ESP_ERR_INVALID_VERSION: return page_send(req, "409 Conflict", S_VERSION, NULL);
    default:                      return page_send(req, "422 Unprocessable Entity", S_DAMAGED, NULL);
    }
}

/* §3.7: does this slug have a page? 1 yes, 0 no, -1 the card cannot say now. A region that
 * cannot be read at all reads as the 404 an unreadable page already is — the door's own
 * answer and the §3.3 ladder's too — and the answer is not cached. */
int orb_page_has(const char *slug)
{
    if (slug == NULL || !orb_page_slug_ok(slug)) return 0;
    uint32_t crc = 0;
    if (!orb_page_os_app(slug, &crc)) return 0;   /* no row, or no region: no card read at all */
    bool busy = false;
    const int a = pres_ask(slug, crc, PRES_PAGE, &busy);
    if (busy) return -1;                          /* the card cannot say now: §3.7's third answer */
    return a == PRES_YES ? 1 : 0;                 /* unreadable bytes are the 404 they already are */
}

/* gal46: does the same region carry an EDITOR? 1 yes, 0 no, -1 the card cannot say now.
 *
 * The third answer is the whole difference from a hub reading the checksum, and it is there
 * for one caller: the installed-app row that prints this next to editor_crc. Taking a Themes
 * pane away from an app because its card happened to be busy is a worse answer than the
 * coarser old one, so a card that cannot say leaves the row on `editor_crc != 0`, and a card
 * that answered unreadable bytes says no the way orbnet.RegionHasEditor says no about them.
 * Where the page answer asks a region for one name this asks for two — the manifest first,
 * and a root index.html only when no manifest answers — which is why the row and the Open
 * button share one cache and one probe rather than reading the same card twice. */
int orb_page_editor_has(const char *slug)
{
    if (slug == NULL || !orb_page_slug_ok(slug)) return 0;
    uint32_t crc = 0;
    if (!orb_page_os_app(slug, &crc)) return 0;   /* no row, no region: no editor, and no read */
    bool busy = false;
    const int a = pres_ask(slug, crc, PRES_EDIT, &busy);
    if (busy) return -1;             /* the card is the computer's disk, or absent, or busy */
    return a == PRES_YES ? 1 : 0;
}

/* ------------------------------------------------------------------ registry --- */

typedef struct {
    const char             *slug;               /* the registrant's pointer, kept (§3.4: it outlives us) */
    const orb_page_route_t *routes;             /* likewise */
    size_t                  n;
} regslot_t;

/* §71 ruling 4: a route set served to every installed app holding one permission (cap). */
typedef struct {
    unsigned                cap;
    const orb_page_route_t *routes;             /* the registrant's, kept like s_reg's */
    size_t                  n;
} capslot_t;

EXT_RAM_BSS_ATTR static regslot_t s_reg[ORB_PAGE_APPS_MAX];
EXT_RAM_BSS_ATTR static capslot_t s_capreg[ORB_PAGE_CAP_SETS];
EXT_RAM_BSS_ATTR static size_t    s_capreg_n;
EXT_RAM_BSS_ATTR static bool      s_sealed;
EXT_RAM_BSS_ATTR static bool      s_init_done;

/* The route slug a handler may ask for (orb_page_route_slug). httpd answers every route from
 * its one task, so one file-static window is enough: it is set just before a handler runs and
 * cleared when it returns, and a handler that blocks is still inside its own window. */
EXT_RAM_BSS_ATTR static char s_route_slug[ORB_PAGE_SLUG_MAX];
EXT_RAM_BSS_ATTR static bool s_in_route;

static const orb_page_route_t *route_in(const orb_page_route_t *routes, size_t n,
                                        const char *rest, httpd_method_t method)
{
    for (size_t k = 0; k < n; k++)
        if (routes[k].method == method && strcmp(routes[k].path, rest) == 0) return &routes[k];
    return NULL;
}

/* The route for (slug, rest, method), and in `who` the slug its handler serves: the
 * registrant's own slug for a per-slug route, the installed ROW's slug for a cap route (an
 * alias in the URI resolves to the row, §71 ruling 3) — never the URI's bytes for a cap route.
 * A slug's per-slug table answers first; the cap sets are asked only when it has no match. */
static const orb_page_route_t *reg_find(const char *slug, const char *rest,
                                        httpd_method_t method, char who[ORB_PAGE_SLUG_MAX])
{
    who[0] = '\0';
    for (unsigned i = 0; i < ORB_PAGE_APPS_MAX; i++) {
        if (s_reg[i].slug == NULL || strcmp(s_reg[i].slug, slug) != 0) continue;
        const orb_page_route_t *r = route_in(s_reg[i].routes, s_reg[i].n, rest, method);
        if (r != NULL) {
            strlcpy(who, s_reg[i].slug, ORB_PAGE_SLUG_MAX);
            return r;
        }
        break;                                  /* the slug is registered; this route is not */
    }
    for (size_t c = 0; c < s_capreg_n; c++) {
        const orb_page_route_t *r = route_in(s_capreg[c].routes, s_capreg[c].n, rest, method);
        if (r == NULL) continue;
        char row[ORB_PAGE_SLUG_MAX];
        if (!orb_page_os_holds(slug, s_capreg[c].cap, row)) continue;   /* no permission: no route */
        strlcpy(who, row, ORB_PAGE_SLUG_MAX);
        return r;
    }
    return NULL;
}

/* The one way a route table is judged, for both kinds of registration. */
static bool routes_ok(const orb_page_route_t *routes, size_t n)
{
    for (size_t a = 0; a < n; a++) {
        const orb_page_route_t *r = &routes[a];
        if (r->path == NULL || r->handler == NULL || !orb_page_rest_ok(r->path)) return false;
        if (r->method != HTTP_GET && r->method != HTTP_POST) return false;
        for (size_t b = 0; b < a; b++)                  /* two of one (path, method) is a table lie */
            if (routes[b].method == r->method && strcmp(routes[b].path, r->path) == 0)
                return false;
    }
    return true;
}

esp_err_t orb_page_routes_add_cap(unsigned cap, const orb_page_route_t *routes, size_t n)
{
    if (s_sealed) return ESP_ERR_INVALID_STATE;        /* the fence: boot-only, as below */
    if (routes == NULL || n == 0 || cap >= 32) return ESP_ERR_INVALID_ARG;
    if (!routes_ok(routes, n)) return ESP_ERR_INVALID_ARG;
    for (size_t c = 0; c < s_capreg_n; c++)
        if (s_capreg[c].cap == cap) return ESP_ERR_INVALID_ARG;   /* a permission registers once */
    if (s_capreg_n >= ORB_PAGE_CAP_SETS) return ESP_ERR_NO_MEM;
    s_capreg[s_capreg_n].cap = cap;
    s_capreg[s_capreg_n].routes = routes;
    s_capreg[s_capreg_n].n = n;
    s_capreg_n++;
    return ESP_OK;
}

const char *orb_page_route_slug(void)
{
    return s_in_route ? s_route_slug : NULL;
}

esp_err_t orb_page_routes_add(const char *slug, const orb_page_route_t *routes, size_t n)
{
    if (s_sealed) return ESP_ERR_INVALID_STATE;        /* the fence: boot-only (§3.4) */
    if (slug == NULL || routes == NULL || n == 0) return ESP_ERR_INVALID_ARG;
    if (!orb_page_slug_ok(slug)) return ESP_ERR_INVALID_ARG;
    for (size_t a = 0; a < n; a++) {
        const orb_page_route_t *r = &routes[a];
        if (r->path == NULL || r->handler == NULL || !orb_page_rest_ok(r->path))
            return ESP_ERR_INVALID_ARG;
        if (r->method != HTTP_GET && r->method != HTTP_POST)
            return ESP_ERR_INVALID_ARG;
        for (size_t b = 0; b < a; b++)                  /* two of one (path, method) is a table lie */
            if (routes[b].method == r->method && strcmp(routes[b].path, r->path) == 0)
                return ESP_ERR_INVALID_ARG;
    }
    unsigned at = ORB_PAGE_APPS_MAX;
    for (unsigned i = 0; i < ORB_PAGE_APPS_MAX; i++) {
        if (s_reg[i].slug != NULL && strcmp(s_reg[i].slug, slug) == 0)
            return ESP_ERR_INVALID_ARG;                /* a slug registers once */
        if (s_reg[i].slug == NULL && at == ORB_PAGE_APPS_MAX) at = i;
    }
    if (at == ORB_PAGE_APPS_MAX) return ESP_ERR_NO_MEM; /* the ninth slug (§3.4) */
    s_reg[at].slug = slug;                              /* pointers, not copies — §3.4's contract */
    s_reg[at].routes = routes;
    s_reg[at].n = n;
    return ESP_OK;
}

void orb_page_seal(void)
{
    s_sealed = true;
}

/* -------------------------------------------------------------------- stream --- */

/* h_sd_preview's one-MSS rule: a chunked body goes out in pieces a single packet carries. */
#define PAGE_SEND_CHUNK 1460

static esp_err_t send_pieces(httpd_req_t *req, const uint8_t *p, size_t n)
{
    while (n != 0) {
        const size_t k = n > PAGE_SEND_CHUNK ? PAGE_SEND_CHUNK : n;
        if (httpd_resp_send_chunk(req, (const char *)p, (ssize_t)k) != ESP_OK)
            return ESP_FAIL;                    /* the peer is gone; the rest of the card is moot */
        p += k;
        n -= k;
    }
    return ESP_OK;
}

/* The generated orb-page.js (§3.4 rule 2): the page's own fetch wrapper, never a zip
 * member, never gzipped — and the only 200 in this file that reads no card at all. */
#define PAGE_JS_CAP 1024u

static esp_err_t page_js(httpd_req_t *req, const char *slug, const char *tok, bool anon)
{
    char *js = (char *)orb_page_os_alloc(PAGE_JS_CAP);
    if (js == NULL) return page_send(req, "503 Service Unavailable", S_NOMEM, S_RETRY5);
    const size_t n = orb_page_js(js, PAGE_JS_CAP, slug, tok);
    if (n == 0) {                               /* slug and token were both checked upstream: */
        orb_page_os_free(js);                   /* only a truncation could answer 0, and 1 KB */
        return page_send(req, "503 Service Unavailable", S_NOMEM, S_RETRY5);   /* cannot hold one */
    }
    httpd_resp_set_type(req, "text/javascript; charset=utf-8");
    if (anon) {
        (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "null");
        (void)httpd_resp_set_hdr(req, "Vary", "Origin");
    }
    httpd_resp_set_status(req, "200 OK");
    const esp_err_t r = httpd_resp_send(req, js, (ssize_t)n);
    orb_page_os_free(js);
    return r;
}

/* One member of the app's region, framed as gzip and streamed piece by piece — the whole
 * of §3.3 steps 4 and 5. The one PSRAM buffer serves as the zip reader's directory
 * scratch first and the stream's piece after; it is freed on every path. */
static esp_err_t page_file(httpd_req_t *req, const orb_page_uri_t *u, uint32_t crc, bool anon)
{
    char member[ORB_PAGE_MEMBER_MAX + 1];
    if (u->path[0] != '\0') snprintf(member, sizeof member, "page/%s", u->path);
    else                    snprintf(member, sizeof member, "%s", "page/index.html");

    uint8_t *buf = (uint8_t *)orb_page_os_alloc(ORB_PAGE_PIECE);
    if (buf == NULL) return page_send(req, "503 Service Unavailable", S_NOMEM, S_RETRY5);

    piecectx_t k = { .slug = u->slug, .crc = crc, .size = 0, .err = ESP_OK };
    const esp_err_t se = orb_page_os_pread(u->slug, crc, 0, NULL, 0, &k.size);
    if (se != ESP_OK || k.size == 0) {
        orb_page_os_free(buf);
        return pread_status(req, se != ESP_OK ? se : ESP_ERR_NOT_FOUND);
    }
    orb_pz_entry_t ent;
    const orb_pz_res_t r = orb_pz_find(piece_read, &k, k.size, buf, ORB_PAGE_PIECE,
                                       member, &ent, NULL);
    if (r != ORB_PZ_OK) {
        orb_page_os_free(buf);
        if (k.err != ESP_OK)                    /* a card refusal keeps its own status (§3.3) */
            return pread_status(req, k.err);
        if (r == ORB_PZ_NOT_FOUND)
            return page_send(req, "404 Not Found", S_NOTFOUND, NULL);
        return page_send(req, "422 Unprocessable Entity", S_DAMAGED, NULL);
    }

    httpd_resp_set_type(req, orb_page_mime(member));
    (void)httpd_resp_set_hdr(req, "Content-Encoding", "gzip");
    if (anon) {
        (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "null");
        (void)httpd_resp_set_hdr(req, "Vary", "Origin");
    }
    httpd_resp_set_status(req, "200 OK");

    uint8_t framing[ORB_PZ_GZ_HEAD];
    orb_pz_gzip_head(framing);
    if (send_pieces(req, framing, ORB_PZ_GZ_HEAD) != ESP_OK) { orb_page_os_free(buf); return ESP_FAIL; }
    uint32_t left = ent.comp_size;
    uint32_t off = ent.data_off;
    while (left != 0) {
        const uint32_t want = left > ORB_PAGE_PIECE ? ORB_PAGE_PIECE : left;
        uint32_t sz = 0;
        /* Ruling 28, revised 2026-11-20: one renewal per piece. The lease is what tells the
         * gallery's worker the card is the page's right now, so it is stamped where the page
         * actually takes the card — not where a request merely arrived. */
        orb_page_os_activity();
        /* The build re-check rides inside every orb_page_os_pread: a file swapped between
         * two pieces stops this stream at the next piece (orb_app_region_pread). */
        if (orb_page_os_pread(u->slug, crc, off, buf, want, &sz) != ESP_OK) {
            orb_page_os_free(buf);
            ESP_LOGW(TAG, "page %s: torn at %u of %s", u->slug, (unsigned)off, member);
            orb_page_os_abort(req);             /* the 200 is spent: RST, never a short body */
            return ESP_FAIL;
        }
        if (send_pieces(req, buf, want) != ESP_OK) { orb_page_os_free(buf); return ESP_FAIL; }
        off += want;
        left -= want;
    }
    orb_pz_gzip_tail(&ent, framing);            /* the central directory's crc32 and size */
    const esp_err_t tail_sent = send_pieces(req, framing, ORB_PZ_GZ_TAIL);
    orb_page_os_free(buf);
    if (tail_sent != ESP_OK) return ESP_FAIL;
    return httpd_resp_send_chunk(req, NULL, 0); /* the closing chunk, as every chunked body ends */
}

/* ------------------------------------------------------------------ handlers --- */

esp_err_t orb_page_h_page(httpd_req_t *req)
{
    orb_page_os_activity();                     /* ruling 28 revised: the page holds the card */
    orb_page_uri_t u;
    orb_page_parse_uri(req->uri, &u);
    page_hdrs(req);                             /* §3.3 step 1: before the status, everything */

    if (u.kind == ORB_PU_NONE)                  /* not a page URI, or not a slug: one 404 sentence */
        return page_send(req, "404 Not Found", S_NOPAGE, NULL);
    uint32_t crc = 0;
    if (!orb_page_os_app(u.slug, &crc))         /* step 2: an installed card row with a region */
        return page_send(req, "404 Not Found", S_NOPAGE, NULL);
    switch (orb_page_os_card()) {               /* step 3: and the card free to read at all */
    case ORB_PAGE_CARD_NONE:   return page_send(req, "503 Service Unavailable", S_NOCARD, S_RETRY5);
    case ORB_PAGE_CARD_BUSY:   return page_send(req, "503 Service Unavailable", S_BUSY, S_RETRY5);
    default: break;
    }

    char org[64];
    const int o = hdr_opt(req, "Origin", org, sizeof org);
    const bool anon = (o == 1 && orb_page_origin_is_null(org));   /* a sandboxed page's fetch */

    if (u.kind == ORB_PU_ENTRY) {
        /* /apps/<slug>/ answers 404 for an app whose region holds no page/index.html; else it
         * mints nothing and sends the browser to the orb's own page (page-auth §3.4), whose
         * signed POST /api/v1/pages/open is the only door that opens a page. */
        if (orb_page_has(u.slug) != 1)
            return page_send(req, "404 Not Found", S_NOPAGE, NULL);
        return page_redirect_open(req, u.slug);
    }

    const char *want = pass_tok(u.slug);        /* the core's admitted session, for this slug */
    const bool seg_is_tok = (want != NULL && u.seg[0] != '\0' && orb_page_tok_eq(u.seg, want));
    if (u.kind == ORB_PU_DIR)
        return page_redirect(req, u.slug, seg_is_tok ? want : NULL);
    if (!seg_is_tok)                            /* a stale, wrong or borrowed token: the */
        return page_redirect(req, u.slug, NULL);/* untokened URL re-issues everything    */
    if (!u.path_ok)                             /* §3.2's rule: the path never leaves page/ */
        return page_send(req, "404 Not Found", S_NOTFOUND, NULL);
    if (strcmp(u.path, "orb-page.js") == 0)
        return page_js(req, u.slug, want, anon);
    return page_file(req, &u, crc, anon);
}

esp_err_t orb_page_h_api(httpd_req_t *req)
{
    orb_page_os_activity();                     /* ruling 28 */
    char slug[ORB_PAGE_SLUG_MAX], rest[ORB_PAGE_REST_MAX + 1];
    if (!orb_page_parse_api(req->uri, slug, rest))
        return refuse_json(req, "404 Not Found", J_NOROUTE);

    char org[64], tok[64];
    const int o = hdr_opt(req, "Origin", org, sizeof org);
    if (o != 0 && (o == 2 || !orb_page_origin_is_null(org)))     /* §3.4 row 2, before all else */
        return refuse_json(req, "403 Forbidden", orb_page_gate_body(ORB_PG_FOREIGN_ORIGIN));
    if (!orb_page_owner_ok(slug))               /* the seam (§3.6): the core admitted this slug */
        return refuse_json(req, "403 Forbidden", J_NOTALLOWED);

    const int x = hdr_opt(req, "X-Orb-Page", tok, sizeof tok);
    const orb_page_gate_t g = orb_page_gate(o == 0 ? NULL : "null",   /* o == 1 passed row 2: it is null */
                                            x == 1 ? tok : (x == 2 ? TOK_TRUNC : NULL),
                                            pass_tok(slug));
    if (g != ORB_PG_ALLOW)
        return refuse_json(req, "403 Forbidden", orb_page_gate_body(g));

    uint32_t crc = 0;
    if (!orb_page_os_app(slug, &crc))           /* the table's last row: installed and registered */
        return refuse_json(req, "404 Not Found", J_NOROUTE);
    char who[ORB_PAGE_SLUG_MAX];
    const orb_page_route_t *route = reg_find(slug, rest, req->method, who);
    if (route == NULL)
        return refuse_json(req, "404 Not Found", J_NOROUTE);
    orb_page_os_presence(slug, false);          /* §68: the page is in use */
    if (o == 1) {                               /* a null-Origin pass: the page may read the answer back */
        (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "null");
        (void)httpd_resp_set_hdr(req, "Vary", "Origin");
    }
    strlcpy(s_route_slug, who, sizeof s_route_slug);
    s_in_route = true;
    const esp_err_t e = route->handler(req);
    s_in_route = false;                         /* whatever the handler answered */
    s_route_slug[0] = '\0';
    return e;
}

esp_err_t orb_page_h_preflight(httpd_req_t *req)
{
    char slug[ORB_PAGE_SLUG_MAX], rest[ORB_PAGE_REST_MAX + 1];
    if (!orb_page_parse_api(req->uri, slug, rest))
        return refuse_json(req, "404 Not Found", J_NOROUTE);

    char org[64], acrm[16], acrh[128];
    const int o = hdr_opt(req, "Origin", org, sizeof org);
    const int m = hdr_opt(req, "Access-Control-Request-Method", acrm, sizeof acrm);
    const int h = hdr_opt(req, "Access-Control-Request-Headers", acrh, sizeof acrh);
    int method = 0;
    const orb_page_pf_t pf = orb_page_preflight(o == 0 ? NULL : (o == 2 ? "--" : org),
                                                m == 1 ? acrm : NULL,      /* truncated: no method, PF_METHOD */
                                                h == 1 ? acrh : (h == 2 ? "," : NULL), &method);
    if (pf != ORB_PF_OK)
        return refuse_json(req, "403 Forbidden",
                           pf == ORB_PF_ORIGIN ? orb_page_gate_body(ORB_PG_FOREIGN_ORIGIN)
                                               : J_NOTALLOWED);
    uint32_t crc = 0;
    if (!orb_page_os_app(slug, &crc))
        return refuse_json(req, "404 Not Found", J_NOROUTE);
    char who[ORB_PAGE_SLUG_MAX];               /* asked, never published: a preflight runs no handler */
    if (reg_find(slug, rest, method ? HTTP_POST : HTTP_GET, who) == NULL)
        return refuse_json(req, "404 Not Found", J_NOROUTE);
    (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "null");
    (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Methods", "GET, POST");
    (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Headers", "X-Orb-Page, Content-Type");
    (void)httpd_resp_set_hdr(req, "Access-Control-Max-Age", "600");
    (void)httpd_resp_set_hdr(req, "Vary", "Origin");
    httpd_resp_set_status(req, "204 No Content");
    return httpd_resp_send(req, NULL, 0);       /* a preflight answers with headers alone */
}

esp_err_t orb_page_os_gate(httpd_req_t *req)
{
    char org[64];
    const int o = hdr_opt(req, "Origin", org, sizeof org);
    /* Only Origin: null is refused here — a real Origin is what the settings page sends
     * today and the gate may not change that (§3.4). A truncated value cannot be shown to
     * be anything, and a hand-padded "null" is the only attack that can look truncated
     * while meaning null, so too long reads as null and is refused. */
    if (o != 0 && (o == 2 || orb_page_origin_is_null(org)))
        return refuse_json(req, "403 Forbidden", J_OSGATE);
    /* No owner seam here (page-auth §3.4): the K2 signature already judged every OS route,
     * and a page session is never an OS route's credential. */
    const httpd_uri_t *inner = (const httpd_uri_t *)req->user_ctx;
    if (inner == NULL || inner->handler == NULL)
        return refuse_json(req, "404 Not Found", J_NOROUTE);
    return inner->handler(req);                 /* a pass adds no header of this gate's own */
}

bool orb_page_owner_ok(const char *slug)
{
    /* page-auth §3.4: a pass is set (the core admitted a live session) and it is this slug's */
    return slug != NULL && s_pass_slug[0] != '\0' && strcmp(s_pass_slug, slug) == 0;
}

/* ------------------------------------------------------ the debug fixture (§3.4) -- */

#if CONFIG_ORB_DEBUG_HTTP

static esp_err_t h_fixture_echo(httpd_req_t *req)
{
    char line[96];                              /* the worst answer, digits and quotes counted */
    if (req->method == HTTP_GET) {
        httpd_resp_set_type(req, "application/json");
        httpd_resp_set_status(req, "200 OK");
        return httpd_resp_sendstr(req, "{\"ok\":true,\"slug\":\"pagefix\",\"method\":\"GET\"}");
    }
    if (req->content_len > 256) {               /* the fixture's own cap; nothing drains */
        httpd_resp_set_type(req, "application/json");
        httpd_resp_set_status(req, "413 Payload Too Large");
        (void)httpd_resp_sendstr(req, "{\"error\":\"the fixture echo takes at most 256 body bytes\"}");
        orb_page_os_abort(req);
        return ESP_FAIL;
    }
    char acc[128];
    size_t got = 0;
    while (got < req->content_len) {
        const int r = httpd_req_recv(req, acc, sizeof acc);
        if (r <= 0) break;                      /* a peer that left mid-body is ordinary here */
        got += (size_t)r;
    }
    snprintf(line, sizeof line,
             "{\"ok\":true,\"slug\":\"pagefix\",\"method\":\"POST\",\"bytes\":%u}",
             (unsigned)got);
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_status(req, "200 OK");
    return httpd_resp_sendstr(req, line);
}

static const orb_page_route_t s_fixture_routes[] = {
    { "echo", HTTP_GET,  h_fixture_echo },
    { "echo", HTTP_POST, h_fixture_echo },
};

#endif /* CONFIG_ORB_DEBUG_HTTP */

void orb_page_init(void)
{
    if (s_init_done) return;                    /* idempotent: the boot ladder may call twice */
    s_init_done = true;
#if CONFIG_ORB_DEBUG_HTTP
    (void)orb_page_routes_add("pagefix", s_fixture_routes,
                              sizeof s_fixture_routes / sizeof s_fixture_routes[0]);
#endif
}
