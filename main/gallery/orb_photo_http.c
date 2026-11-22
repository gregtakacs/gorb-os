/* orb_photo_http.c — the gallery's eight routes (gal3 design §6).
 *
 * Review fixes are tagged GAL4-REVIEWED, the notes say.
 *
 * The read half streams the list, the two cache images and the original. The write half
 * (gal3-5) receives the page's uploads one part at a time, saves a crop, and removes one
 * photo or every photo. Either way the card gate runs before any lock is taken; every card
 * call sits inside orb_sd_lock()/orb_sd_unlock() with nothing between them but card calls and
 * memory copies, and a file body streams (or receives) one piece per hold with the network
 * call after the release — the httpd task's 8 kB stack pays for one 32 kB PSRAM piece, and the
 * card is never held across a recv, a send or a quiesce (memory ruling 6, ruling 7, §6). */

#include <dirent.h>
#include <errno.h>
#include <inttypes.h>
#include <math.h>              /* isfinite/floor: the settings body's numeric lattice */
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include "sdkconfig.h"
#include "esp_err.h"
#include "esp_system.h"        /* EXT_RAM_BSS_ATTR */
#include "esp_timer.h"         /* esp_timer_get_time: delete-all's 4 s wall budget (§6) */
#include "orb_photo_http.h"

#if CONFIG_ORB_SD_ENABLE

#include "esp_heap_caps.h"
#include "esp_log.h"

#include "orb_app.h"           /* orb_app_find_slug, orb_app_index_of: the route app's own row */
#include "orb_svc.h"           /* CAP_PHOTOS: the permission the routes are registered by (§71.4) */
#include "orb_jobs.h"          /* the write-work gate the design shares with the theme routes */
#include "orb_json.h"          /* the streaming tokenizer: crop's body parser, and settings' too */
#include "orb_page.h"          /* the registry these ten routes go up through (gal5 §3.4) */
#include "orb_page_os.h"       /* orb_page_os_abort: the reset behind a refusal with a body to come */
#include "orb_photo.h"
#include "orb_photo_req.h"
#include "orb_photos.h"        /* orb_photos_ready's codes, named as words in the state answer */
#include "orb_sd.h"
#include "orb_theme.h"         /* orb_theme_upload_busy: the same gate, the same reason */

static const char *TAG = "galhttp";

/* One 32 KB piece per hold, per the design's streaming rule. */
#define GAL_PIECE 32768

/* The index's rows in a PSRAM block sized to what it holds, a few spare: not the 2048-row cap,
 * 160 KB of the general heap at every list, refused while radar's screen spills into it (soak,
 * Gold 2026-11-21; §70 ruling 3). *count is the total, *got the rows in the block (min of the
 * two); a total that grew past the block between the two looks is read again. */
static orb_photo_row_t *gal_rows_snapshot(int *count, int *got)
{
    int want = orb_photo_rows(NULL, 0);
    for (int tries = 0; tries < 3; tries++) {
        want += 8;
        if (want > ORB_GAL_MAX_FILES) want = ORB_GAL_MAX_FILES;
        orb_photo_row_t *rows = heap_caps_malloc((size_t)want * sizeof *rows, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (rows == NULL) return NULL;
        const int n = orb_photo_rows(rows, want);
        if (n <= want || want == ORB_GAL_MAX_FILES || tries == 2) {
            *count = n;
            *got = n < want ? n : want;
            return rows;
        }
        heap_caps_free(rows);
        want = n;
    }
    return NULL;
}

/* The raw query, once per request, in PSRAM: the httpd task's stack has 8 kB total and a 1 kB
 * buffer on it would be the whole of gal_query's frame (§6: the buffer is static, bounded at
 * HTTPD_MAX_URI_LEN). One request runs on the one httpd task at a time, so one buffer is the
 * whole of the state; the 414 rule needs the byte the bound would stop at. */
EXT_RAM_BSS_ATTR static char gal_q[1025];

/* delete-all's one batch of names (ruling 6): one PSRAM array reused across every directory
 * of the walk, sized to exactly ORB_GAL_WALK_BATCH names of ORB_GAL_NAME_MAX bytes. */
EXT_RAM_BSS_ATTR static char gal_batch[ORB_GAL_WALK_BATCH][ORB_GAL_NAME_MAX];

/* ---- the auth seam (design §0, verbatim owner ruling). The one place G4's design will hook. */
/* The auth seam. Owner, 2026-11-18: "don't worry about the auth check for now. We'll have it
 * designed." No auth, tokens, login or origin checks; this answers true, every handler calls
 * it first, and 403 {"error":"not allowed"} is the shape a false answer already has. */
static bool gal_http_allowed(httpd_req_t *req) { (void)req; return true; }

/* Every JSON answer of this file, headers included (§6): application/json and no-store. */
static esp_err_t gal_err(httpd_req_t *req, const char *status, const char *body)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_status(req, status);
    return httpd_resp_sendstr(req, body);
}

/* A refusal, and the body the client still has in the pipe. An answer sent before the body is
 * read leaves httpd's own purge loop (httpd_req_delete) to take all of content_len on the one
 * httpd task — up to 16 MB nobody will read. Under GAL_DRAIN_MAX the bytes are read and
 * discarded HERE, so the client reads its JSON on a connection that stays clean; over it the
 * connection dies with a reset, which is orb_page.c's refuse_json rule, and the handler
 * answers ESP_FAIL. `got` is what this route has read of the body so far. Every refusal on a
 * route that can carry one goes through here; a route with no body left takes the first
 * branch and answers exactly what gal_err answered. */
#define GAL_DRAIN_MAX   65536
#define GAL_DRAIN_PIECE  4096
EXT_RAM_BSS_ATTR static char gal_drain[GAL_DRAIN_PIECE];

/* Set when gal_refuse cut the connection rather than drain it. A handler that refused through a
 * helper (gal_query, gal_name, gal_card_gate: they answer NULL/false, not an esp_err_t) returns
 * gal_after(): ESP_FAIL after a cut, because only a non-OK return makes httpd close the session
 * without httpd_req_delete reading the rest of the body (httpd_sess_process). One httpd task, so
 * one flag, like gal_q; gal_refuse resets it on every refusal. */
static bool gal_cut;

static esp_err_t gal_after(void)
{
    const bool cut = gal_cut;
    gal_cut = false;
    return cut ? ESP_FAIL : ESP_OK;
}

static esp_err_t gal_refuse(httpd_req_t *req, const char *status, const char *body, size_t got)
{
    gal_cut = false;
    const esp_err_t sent = gal_err(req, status, body);
    const size_t clen = req->content_len;
    size_t left = clen > got ? clen - got : 0;
    if (left == 0) return sent;
    if (left > GAL_DRAIN_MAX) {
        orb_page_os_abort(req);
        gal_cut = true;
        return ESP_FAIL;
    }
    while (left > 0) {
        const int r = httpd_req_recv(req, gal_drain,
                                     left < GAL_DRAIN_PIECE ? left : GAL_DRAIN_PIECE);
        if (r <= 0) break;
        left -= (size_t)r;
    }
    return sent;
}

/* §71.3: every card path a route builds is under the tree of the app whose page token the
 * request carried — orb_page_route_slug(), the installed row's own slug — and never a name, path
 * or slug from the request. The route window (gal_routed) has already claimed the engine for it. */
static const char *gal_rslug(void) { return orb_page_route_slug(); }

static const char *gal_rdir(orb_photo_tree_part_t part, char out[ORB_PHOTO_TREE_DIR_MAX])
{
    if (!orb_photo_tree_dir(out, ORB_PHOTO_TREE_DIR_MAX, gal_rslug(), part)) out[0] = '\0';
    return out;
}
/* One buffer per folder kind: httpd answers every route from its one task, and a handler
 * consumes each answer before it asks for the same kind again. PSRAM, as every array here. */
EXT_RAM_BSS_ATTR static char gal_tdir[3][ORB_PHOTO_TREE_DIR_MAX];
#define GAL_ORIG()  gal_rdir(ORB_PHOTO_TREE_ORIGINALS, gal_tdir[0])
#define GAL_CACHE() gal_rdir(ORB_PHOTO_TREE_CACHED, gal_tdir[1])
#define GAL_UPD()   gal_rdir(ORB_PHOTO_TREE_STAGING, gal_tdir[2])

/* §71: one route's window — the engine claimed for the route's own app, the handler, and the
 * claim given back on every way out. A refusal drains the body the way every refusal here does. */
static esp_err_t gal_routed(httpd_req_t *req, esp_err_t (*handler)(httpd_req_t *))
{
    const char *slug = gal_rslug();
    if (slug == NULL)                          /* cannot happen through the registry; never trusted */
        return gal_refuse(req, "404 Not Found", "{\"error\":\"no route\"}", 0);
    const esp_err_t c = orb_photo_claim(slug);
    if (c == ESP_ERR_INVALID_STATE)
        return gal_refuse(req, "409 Conflict", "{\"error\":\"another photo app is on the glass\"}", 0);
    if (c == ESP_ERR_TIMEOUT)
        return gal_refuse(req, "503 Service Unavailable",
                          "{\"error\":\"the photo engine is busy: try again\"}", 0);
    if (c != ESP_OK)
        return gal_refuse(req, "503 Service Unavailable", "{\"error\":\"no photo engine\"}", 0);
    const esp_err_t e = handler(req);
    orb_photo_unclaim();
    return e;
}

/* §6's first step after the seam: the raw query into the static buffer, refused whole when
 * it will not fit. NULL when an answer has been sent and the route must stop. A URL with no
 * `?` at all is not an error and not a long query: httpd answers ESP_ERR_NOT_FOUND for it,
 * which here is the empty query — GET /list and POST /delete-all take no parameters and
 * answer 200. Only the truncation is §6's 414: a query the buffer cannot hold would parse as
 * some other request. Anything else httpd says about the request line is a 400. httpd's own
 * HTTPD_MAX_URI_LEN gate usually answers first, before a handler runs; this is the guard that
 * keeps the promise if a buffer or the config moves. */
static const char *gal_query(httpd_req_t *req)
{
    const esp_err_t q = httpd_req_get_url_query_str(req, gal_q, sizeof gal_q);
    if (q == ESP_ERR_NOT_FOUND) {
        gal_q[0] = '\0';
        return gal_q;
    }
    if (q == ESP_ERR_HTTPD_RESULT_TRUNC) {
        gal_refuse(req, "414 Request-URI Too Long", "{\"error\":\"the query is too long\"}", 0);
        return NULL;
    }
    if (q != ESP_OK) {
        gal_refuse(req, "400 Bad Request", "{\"error\":\"bad request\"}", 0);
        return NULL;
    }
    return gal_q;
}

/* name= for the three routes that take it, gal_q_name's refusals in §6's sentences. */
static bool gal_name(httpd_req_t *req, const char *query, char out[ORB_GAL_NAME_MAX])
{
    static const char *const why[] = {
        "", "name is missing", "name is given more than once",
        "name has a bad %-escape", "not a photo name",
    };
    const gal_qerr_t e = gal_q_name(query, out);
    if (e == GAL_Q_OK) return true;
    char body[72];
    if (snprintf(body, sizeof body, "{\"error\":\"%s\"}", why[e]) < 0)
        strcpy(body, "{\"error\":\"not a photo name\"}");
    gal_refuse(req, "400 Bad Request", body, 0);
    return false;
}

/* The card gate (§6), in its order and before any lock: the 503 carries the field that tells
 * the page which case it is, and the write work holds the card too. There is no USB arm: a
 * card in the computer's hands means the rebooted, networkless card-reader boot, where no
 * server answers at all — orb_sd_write_begin() is the refusal that still guards writes here
 * (usb-write-lock §7, revised). */
static bool gal_card_gate(httpd_req_t *req)
{
    if (orb_sd_ensure_mounted() != ESP_OK || !orb_sd_mounted()) {
        gal_refuse(req, "503 Service Unavailable", "{\"error\":\"no card\",\"card\":\"none\"}", 0);
        return false;
    }
    if (orb_jobs_busy() || orb_theme_upload_busy()) {
        gal_refuse(req, "503 Service Unavailable",
                   "{\"error\":\"the card is busy\",\"retry\":\"later\"}", 0);
        return false;
    }
    return true;
}

/* ---- the list route. */
static esp_err_t h_gal_list(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return gal_after();          /* list takes no parameters; 414 is still §6 */
    if (!gal_card_gate(req)) return gal_after();    /* the list reads crops.json: it is a card reader */

    /* The served index, whole: one PSRAM allocation of the cap's size, a memcpy under the
     * worker's mutex, never a card read (orb_photo.h). The worker may hold more rows than the
     * cap fits: count says what it holds, and min(count, cap) says what stands below. */
    int count = 0, got = 0;
    orb_photo_row_t *rows = gal_rows_snapshot(&count, &got);
    if (rows == NULL)
        return gal_err(req, "503 Service Unavailable", "{\"error\":\"out of memory\"}");

    /* The crops, or nothing: -1 is the design's "every crop null", and an empty table is
     * the same answer. The caller frees what the worker allocated. */
    gal_crop_ent_t *ents = NULL;
    int ncrops = orb_photo_crops_load(&ents, 2000);
    if (ncrops < 0) { ncrops = 0; ents = NULL; }

    /* The output buffer is PSRAM too (ruling 6) and flushes whole when the next row will
     * not fit: gal_list_row answers 0 for a row it cannot write, and a row at its worst
     * case never fails into an empty 2 kB buffer. Every leg is a send_chunk and the stream
     * closes on its own terminator — h_sd_ls's lesson about the middle-leg sendstr. */
    char *buf = heap_caps_malloc(2048, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (buf == NULL) {
        heap_caps_free(ents);
        heap_caps_free(rows);
        return gal_err(req, "503 Service Unavailable", "{\"error\":\"out of memory\"}");
    }

    char head[160];
    const int hn = snprintf(head, sizeof head,
                            "{\"card\":\"ok\",\"count\":%d,\"cap\":%d,\"unnamed\":%" PRIu32
                            ",\"gen\":%" PRIu32 ",\"photos\":[",
                            count, ORB_GAL_MAX_FILES, orb_photo_unnamed(), orb_photo_gen());
    esp_err_t out = ESP_OK;
    if (hn <= 0 || hn >= (int)sizeof head) out = ESP_FAIL;     /* an unspellable head is a 500 */
    if (out == ESP_OK) {
        httpd_resp_set_type(req, "application/json");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        httpd_resp_set_status(req, "200 OK");
        out = httpd_resp_send_chunk(req, head, (size_t)hn);
    }

    size_t used = 0;
    for (int i = 0; out == ESP_OK && i < got; i++) {
        const gal_crop_ent_t *crop = ncrops > 0 ? gal_crops_lookup(ents, ncrops, rows[i].name)
                                                : NULL;
        size_t n = gal_list_row(&rows[i], crop, i == 0, buf + used, 2048 - used);
        if (n == 0 && used > 0) {                    /* the row that did not fit flushes, rides */
            out = httpd_resp_send_chunk(req, buf, (ssize_t)used);
            used = 0;
            if (out == ESP_OK) n = gal_list_row(&rows[i], crop, i == 0, buf, 2048);
        }
        if (n == 0) { out = ESP_FAIL; break; }
        used += n;
    }
    if (out == ESP_OK && used > 0) out = httpd_resp_send_chunk(req, buf, (ssize_t)used);
    if (out == ESP_OK) out = httpd_resp_send_chunk(req, "]}", 2);
    if (out == ESP_OK) out = httpd_resp_send_chunk(req, NULL, 0);   /* the terminator */

    heap_caps_free(buf);
    heap_caps_free(ents);
    heap_caps_free(rows);
    return out;
}

/* ---- the streaming of one card file, shared by the three image routes. */

/* gal8-2: the cache line a streamed image flies with. no-store, except while h_gal_thumb serves a
 * v'd URL (the page's hash of the size and crop the thumbnail is made from, so a new crop is a new
 * URL and the old answer can never be stale): then the browser may keep it for good. Set and put
 * back around the one call by that route alone; one httpd task, so one pointer, like gal_q. */
#define GAL_CC_KEEP "private, max-age=31536000, immutable"
static const char *gal_cache = "no-store";

/* Open and size under one hold, then one hold per read of at most GAL_PIECE bytes with the
 * send chunk after its release, and close under a hold of its own (ruling 7). A read error
 * after the first chunk leaves the stream without its terminator — the headers have flown,
 * and an unterminated chunked body is the only honest end; before the first chunk there is
 * still a real answer to give, and it is §6's 500. The image headers are set once the file
 * is open, so a 404 carries none of them; missing_status/missing_body is the route's own
 * sentence for a file that is simply not there. */
static esp_err_t gal_stream_file(httpd_req_t *req, const char *path, const char *ctype,
                                 const char *missing_status, const char *missing_body)
{
    int fd = -1;
    off_t size = 0;
    orb_sd_lock();
    int f = open(path, O_RDONLY);
    struct stat st;
    if (f >= 0 && fstat(f, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0) {
        fd = f;
        size = (off_t)st.st_size;
    } else if (f >= 0) {
        close(f);
    }
    orb_sd_unlock();
    if (fd < 0) return gal_err(req, missing_status, missing_body);

    /* One PSRAM piece per request, the whole file body streaming through it (ruling 6). */
    uint8_t *buf = heap_caps_malloc(GAL_PIECE, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (buf == NULL) {
        orb_sd_lock();
        close(fd);
        orb_sd_unlock();
        return gal_err(req, "503 Service Unavailable", "{\"error\":\"out of memory\"}");
    }

    esp_err_t out = ESP_OK;
    bool sent_any = false, read_fail = false;
    off_t off = 0;
    while (off < size && out == ESP_OK) {
        /* Ruling 28, revised 2026-11-20: the lease is renewed per card piece, here and only
         * here in this route — one store, before the read that takes the card. The worker
         * waits for it between its own pieces, so a page pulling a 195 KB preview and a
         * slideshow turning a page no longer fight over who is slower. */
        orb_photo_page_card();
        orb_sd_lock();
        const ssize_t got = read(fd, buf, GAL_PIECE);
        orb_sd_unlock();
        if (got == 0) break;                     /* the card says EOF; the size lied: end here */
        if (got < 0) { read_fail = true; break; }
        if (!sent_any) {                         /* the image headers fly with the first chunk,
                                                  * so a 500 before it carries none of them */
            httpd_resp_set_type(req, ctype);
            httpd_resp_set_hdr(req, "Cache-Control", gal_cache);
            httpd_resp_set_hdr(req, "X-Content-Type-Options", "nosniff");
        }
        out = httpd_resp_send_chunk(req, (const char *)buf, got);
        if (out == ESP_OK) { sent_any = true; off += got; }
    }
    orb_sd_lock();
    close(fd);
    orb_sd_unlock();
    heap_caps_free(buf);

    if (read_fail) {
        if (!sent_any)
            return gal_err(req, "500 Internal Server Error",
                           "{\"error\":\"the card refused the read\"}");
        return ESP_FAIL;                         /* no terminator: the stream just stops */
    }
    if (out != ESP_OK) return out;               /* a failed leg ends it, terminator or no */
    return httpd_resp_send_chunk(req, NULL, 0);  /* the terminator */
}

/* (c) and (d) serve the same way (§6): the key comes from a fresh stat of the original, not
 * from the index — a row whose bytes are no longer the card's is a different photo — and the
 * cache file under that key is streamed whole. The name it is given is the canonical one: the
 * key is the name's own bytes with that size, so folding the spelling after gal_key would
 * stream the wrong photo's cache file, or none. */
static esp_err_t gal_serve_cached(httpd_req_t *req, const char *name, const char *ext,
                                  const char *ctype, const char *missing_body)
{
    char orig[ORB_GAL_NAME_MAX + 48];            /* the Photos path is spelled by G1, never here */
    if (snprintf(orig, sizeof orig, "%s/%s", GAL_ORIG(), name) < 0)
        return gal_err(req, "400 Bad Request", "{\"error\":\"not a photo name\"}");
    struct stat st;
    orb_sd_lock();
    const bool have = stat(orig, &st) == 0 && S_ISREG(st.st_mode);
    orb_sd_unlock();
    if (!have) return gal_err(req, "404 Not Found", "{\"error\":\"no photo by that name\"}");

    char key[ORB_GAL_KEY_HEX + 1];
    gal_key(name, (uint32_t)st.st_size, key);
    char cache[64];
    if (!orb_photo_cache_path(gal_rslug(), key, ext, cache, sizeof cache))
        return gal_err(req, "404 Not Found", "{\"error\":\"no photo by that name\"}");
    return gal_stream_file(req, cache, ctype, "404 Not Found", missing_body);
}

/* The routes that name an EXISTING photo pass the validated name through the index first
 * (ruling 20's case rule, orb_photo.h): FAT opens `IMG_1.JPG` for the file the walk recorded as
 * `img_1.jpg`, so the row's spelling is the card's own, and the key, the paths, the crops row,
 * the hush and the name in the answer all speak it — a key from the bytes handed would unlink
 * cache files of a key that does not exist and leave the real ones orphaned. `canon` stands
 * beside `name`, never over it: a name with no row (a photo USB filed and not yet walked, an
 * 8.3 alias) is copied through unchanged and the route proceeds exactly as it did before.
 * `add` does NOT come through here — it names a file that is not on the card yet, and §7.4's
 * stat on FAT already answers 409 for a name the card holds in another case. */
static esp_err_t h_gal_preview(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return gal_after();
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return gal_after();
    char canon[ORB_GAL_NAME_MAX];
    orb_photo_canon_name(name, canon);                  /* the door: (c)'s key is the row's bytes */
    if (!gal_card_gate(req)) return gal_after();
    return gal_serve_cached(req, canon, ".jpg", "image/jpeg",
                            "{\"error\":\"no preview for that photo yet\"}");
}

/* Ruling 29 (owner, 2026-11-19): the page's grid takes the dial's own 96x96 thumbnail, 18 KB of
 * raw little-endian RGB565 (cache/<key>.th), instead of an 80-195 KB preview JPEG; the page
 * draws it on a canvas. Same door, gate and name rules as the preview. gal8-2: a v= the page
 * sends once and non-empty (its value is never read) makes the 200 immutable; a refusal or a
 * 404 is gal_err's no-store whatever v says, so only a thumbnail that exists is ever kept. */
static esp_err_t h_gal_thumb(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return gal_after();
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return gal_after();
    char canon[ORB_GAL_NAME_MAX];
    orb_photo_canon_name(name, canon);
    char v[17];
    const bool keep = gal_q_raw(query, "v", v, sizeof v) == 1 && v[0] != '\0';
    if (!gal_card_gate(req)) return gal_after();
    gal_cache = keep ? GAL_CC_KEEP : "no-store";
    const esp_err_t r = gal_serve_cached(req, canon, ".th", "application/octet-stream",
                                         "{\"error\":\"no thumbnail for that photo yet\"}");
    gal_cache = "no-store";
    return r;
}

/* gal8 (owner, 2026-11-20): GET thumbs — the thumbnail sheet, cache/thumbs.bin, as it stands:
 * every READY photo's thumbnail as a small JPEG in one response (orb_photo_fmt.h's records; the
 * page keeps the last record per key its list names and asks thumb? for any the sheet lacks).
 * The size is taken when the file opens, under the card lock, and every append is one locked
 * write, so a sheet streamed while the worker heals is never a half record. 404 before the first
 * heal. Never cached: the page's origin is opaque (§69). */
static esp_err_t h_gal_thumbs(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    if (!gal_card_gate(req)) return gal_after();
    char path[ORB_GAL_NAME_MAX + 64];
    if (snprintf(path, sizeof path, "%s/thumbs.bin", GAL_CACHE()) <= 0)
        return gal_err(req, "500 Internal Server Error", "{\"error\":\"no path\"}");
    gal_cache = "no-store";
    return gal_stream_file(req, path, "application/octet-stream", "404 Not Found",
                           "{\"error\":\"no thumbnail sheet yet\"}");
}

static esp_err_t h_gal_cropjpg(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return gal_after();
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return gal_after();
    char canon[ORB_GAL_NAME_MAX];
    orb_photo_canon_name(name, canon);
    if (!gal_card_gate(req)) return gal_after();
    return gal_serve_cached(req, canon, ".crop.jpg", "image/jpeg",
                            "{\"error\":\"no crop image for that photo yet\"}");
}

/* (a): the original itself, typed by its name's extension (§6) — a file the page uploaded
 * whole comes as the bytes it is, and nosniff is what tells the browser to believe that. */
static esp_err_t h_gal_orig(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return gal_after();
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return gal_after();
    char canon[ORB_GAL_NAME_MAX];
    orb_photo_canon_name(name, canon);
    if (!gal_card_gate(req)) return gal_after();

    char path[ORB_GAL_NAME_MAX + 48];
    if (snprintf(path, sizeof path, "%s/%s", GAL_ORIG(), canon) < 0)
        return gal_err(req, "400 Bad Request", "{\"error\":\"not a photo name\"}");
    const size_t l = strlen(canon);
    const bool jpeg = (l > 4 && strcasecmp(canon + l - 4, ".jpg") == 0)
                   || (l > 5 && strcasecmp(canon + l - 5, ".jpeg") == 0);
    return gal_stream_file(req, path, jpeg ? "image/jpeg" : "application/octet-stream",
                           "404 Not Found", "{\"error\":\"no photo by that name\"}");
}

/* ---- the write routes (gal3-5): add, crop, delete, delete-all. */

/* §7's abort, in its own hold: close the temp and unlink it. Nothing is renamed, so the file
 * that stood under the target name (if any) is exactly as it was. */
static void gal_abort(int fd, const char *temp)
{
    orb_sd_lock();
    close(fd);
    unlink(temp);
    orb_sd_unlock();
}

/* The one body buffer every write route needs: a single 32 KB PSRAM block (ruling 6), freed
 * by the caller on every exit. NULL is §6's out-of-memory, already answered. */
static char *gal_body_buf(httpd_req_t *req)
{
    char *b = heap_caps_malloc(GAL_PIECE, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (b == NULL)
        gal_err(req, "503 Service Unavailable", "{\"error\":\"out of memory\"}");
    return b;
}

/* §7.7: read the whole declared body into buf; httpd_req_recv never runs under the card lock.
 * False when the body stops short of content_len — every stop is the client aborting on us. */
static bool gal_read_body(httpd_req_t *req, char *buf, size_t len)
{
    size_t got = 0;
    while (got < len) {
        const int r = httpd_req_recv(req, buf + got, len - got);
        if (r <= 0) return false;
        got += (size_t)r;
    }
    return true;
}

/* The part word the answer echoes back, and the temp name of §2 for that part. */
static const char *gal_part_word(gal_part_t p)
{
    switch (p) {
        case GAL_PART_ORIG:    return "orig";
        case GAL_PART_PREVIEW: return "preview";
        default:               return "crop";
    }
}

/* §7.8's commit: one hold that closes the temp and puts it where it belongs. orig is renamed
 * only while the name is still free — a USB/MTP host may have filed it while the body streamed
 * — and preview/crop unlink their target first, because FAT's rename never replaces. */
static esp_err_t gal_commit(int fd, const char *temp, const char *target, bool fresh, bool *clash)
{
    esp_err_t out = ESP_OK;
    *clash = false;
    orb_sd_lock();
    /* GAL4-REVIEWED item 4: a close the card refused is a failed write — the last piece may
     * never have reached the medium — so the temp goes and nothing is renamed. */
    if (close(fd) != 0) {
        unlink(temp);
        out = ESP_FAIL;
    } else {
        struct stat s;
        if (fresh && stat(target, &s) == 0 && S_ISREG(s.st_mode)) {
            unlink(temp);                               /* the host won the race; drop ours */
            *clash = true;
        } else {
            if (!fresh) unlink(target);
            if (rename(temp, target) != 0) { unlink(temp); out = ESP_FAIL; }
        }
    }
    orb_sd_unlock();
    return out;
}

/* The USB lock-out (usb-write-lock, revised per owner rulings 2026-11-19): an upload holds a
 * temp file open across card-lock holds, so the whole request is one declared write — begin on
 * the way in, end on the one way out, every exit of the body covered by construction. A refused
 * begin is orb_sd's own answer: the card is busy with a copy, or this boot woke as the card
 * reader (no server here then anyway) — the busy body the gate already knows, and there is
 * no shared-card answer left to give. */
static esp_err_t gal_add_body(httpd_req_t *req);
static int gal_ab_album(const char *want, char out[ORB_GAL_NAME_MAX]);

static esp_err_t h_gal_add(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    if (!orb_sd_write_begin()) {
        gal_refuse(req, "503 Service Unavailable",
                   "{\"error\":\"the card is busy\",\"retry\":\"later\"}", 0);
        return gal_after();
    }
    const esp_err_t r = gal_add_body(req);
    orb_sd_write_end();
    return r;
}

/* (b): POST add?name=&part=orig|preview|crop. §7's nine steps. The body streams from the
 * network into one PSRAM piece and out to one temp file in up/, and only the last byte earns
 * the rename: the commit stats the target again first (a USB/MTP host may have filed the name
 * meanwhile), and preview/crop unlink before renaming because FAT's rename does not replace.
 * The card lock is never held across a recv, a send or the head's check. */
static esp_err_t gal_add_body(httpd_req_t *req)
{
    const char *query = gal_query(req);
    if (query == NULL) return gal_after();

    /* §7.1 the name (judged again as an upload name), then the part. NOT canonicalised: this
     * names a file that is not on the card yet, and §7.4's stat below is FAT's own — a name
     * the card holds in another case is a clash it answers 409, not a rename into the row's case,
     * which would key the upload by bytes the client never sent. */
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return gal_after();
    if (!gal_upload_name_ok(name))
        return gal_refuse(req, "400 Bad Request",
                       "{\"error\":\"an upload name ends .jpg or .jpeg and holds no .tmp\"}", 0);
    const gal_part_t part = gal_q_part(query);
    if (part == GAL_PART_NONE)
        return gal_refuse(req, "400 Bad Request",
                       "{\"error\":\"part must be orig, preview or crop\"}", 0);

    /* §7.2 the body gate, before a byte is read: chunked or a length of 0 is 411; over the
     * part's cap is 413 carrying that cap as the number. */
    const size_t cap = gal_part_cap(part);
    const size_t clen = req->content_len;
    const bool te = httpd_req_get_hdr_value_len(req, "Transfer-Encoding") > 0;
    const gal_body_t bg = gal_body_gate(clen, te, cap);
    if (bg == GAL_BODY_CHUNKED || bg == GAL_BODY_NO_LENGTH)
        return gal_refuse(req, "411 Length Required",
                       "{\"error\":\"a body needs a Content-Length; chunked bodies are refused\"}", 0);
    if (bg == GAL_BODY_TOO_LARGE) {
        char b[64];
        snprintf(b, sizeof b, "{\"error\":\"too large\",\"max\":%u}", (unsigned)cap);
        return gal_refuse(req, "413 Payload Too Large", b, 0);
    }

    /* §7.3 the card gate, and only now any card work. */
    if (!gal_card_gate(req)) return gal_after();

    /* gal8 (owner 2026-11-20): `<album>/<name>` files the upload straight into an album. The
     * album must stand on the card already — the page makes one with album-create — and the
     * path is rebuilt from the card's own spelling of it, so the key computed below is the key
     * the walk will compute for the same file (a FAT lookup folds case; the walk does not). */
    const char *slash = strchr(name, '/');
    if (slash != NULL) {
        char want[ORB_GAL_NAME_MAX], album[ORB_GAL_NAME_MAX];
        const size_t al = (size_t)(slash - name);
        memcpy(want, name, al);
        want[al] = '\0';
        const int fa = gal_ab_album(want, album);
        if (fa < 0)
            return gal_refuse(req, "500 Internal Server Error",
                              "{\"error\":\"the card refused the read\"}", 0);
        if (fa == 0) return gal_refuse(req, "404 Not Found", "{\"error\":\"no such album\"}", 0);
        char leaf[ORB_GAL_NAME_MAX];
        snprintf(leaf, sizeof leaf, "%s", slash + 1);
        if (!gal_photo_path(album, leaf, name))       /* the card's spelling is never longer */
            return gal_refuse(req, "400 Bad Request", "{\"error\":\"not a photo name\"}", 0);
    }

    /* §7.4 the existence rule and the key: orig may not stand already; preview/crop need the
     * original to be there, and their target key is the original's current size. */
    char orig_path[ORB_GAL_NAME_MAX + 48];
    if (snprintf(orig_path, sizeof orig_path, "%s/%s", GAL_ORIG(), name) < 0)
        return gal_refuse(req, "400 Bad Request", "{\"error\":\"not a photo name\"}", 0);
    char key[ORB_GAL_KEY_HEX + 1] = "";
    struct stat st;
    orb_sd_lock();
    const bool have = (stat(orig_path, &st) == 0 && S_ISREG(st.st_mode));
    orb_sd_unlock();
    if (part == GAL_PART_ORIG) {
        if (have)
            return gal_refuse(req, "409 Conflict",
                           "{\"error\":\"a photo by that name is already on the card\"}", 0);
        gal_key(name, (uint32_t)clen, key);
    } else {
        if (!have)
            return gal_refuse(req, "404 Not Found",
                           "{\"error\":\"no photo by that name: send part=orig first\"}", 0);
        gal_key(name, (uint32_t)st.st_size, key);
    }

    /* §7.5 room: the free bytes must cover the body plus the worker's 8 MiB floor. */
    uint64_t freeb = 0;
    orb_sd_space(NULL, &freeb);
    if (freeb < clen + (8ull << 20))
        return gal_refuse(req, "507 Insufficient Storage",
                       "{\"error\":\"the card has no room for that\"}", 0);

    /* §7.6 the temp: make up/ with its parents, then in one hold clear any stale corpse and
     * open fresh. The name is fixed per part (§2): one upload runs at a time. */
    orb_photo_ensure_dirs(gal_rslug());
    char temp[128];
    if (snprintf(temp, sizeof temp, "%s/%s.tmp", GAL_UPD(), gal_part_word(part)) < 0)
        return gal_refuse(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}", 0);
    orb_sd_lock();
    unlink(temp);
    const int fd = open(temp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    orb_sd_unlock();
    if (fd < 0) {
        /* §8: a card that is full says so at the open, and that is 507, not 500. */
        if (errno == ENOSPC)
            return gal_refuse(req, "507 Insufficient Storage",
                           "{\"error\":\"the card has no room for that\"}", 0);
        return gal_refuse(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}", 0);
    }

    char *buf = gal_body_buf(req);
    if (buf == NULL) { gal_abort(fd, temp); return ESP_OK; }

    /* §7.7 receive and write, one 32 KB piece per hold, the head judged on the first three
     * bytes before anything is written, the handler counting its own bytes and never writing
     * past the declared length nor accepting less than it. */
    size_t got = 0, fill = 0;
    bool head = false;
    int aborted = 0;
    int aerrno = 0;
    while (!aborted && got < clen) {
        size_t want = clen - got;
        if (want > GAL_PIECE - fill) want = GAL_PIECE - fill;
        const int r = httpd_req_recv(req, buf + fill, want);
        if (r <= 0) { aborted = 1; break; }
        fill += (size_t)r;
        got += (size_t)r;
        if (!head) {
            if (got < 3) continue;                          /* the head needs three bytes */
            if (!gal_jpeg_head_ok((const uint8_t *)buf, fill)) { aborted = 2; break; }
            head = true;
        }
        if (fill == GAL_PIECE || got == clen) {
            /* Ruling 28 revised: the write is a card piece, so it renews the lease the same
             * way a read does — a minute of uploading keeps the worker yielded, not frozen. */
            orb_photo_page_card();
            orb_sd_lock();
            orb_sd_note_write();                        /* the worker's idle gate stands aside */
            /* GAL4-REVIEWED item 5: errno is cleared first — FAT answers a full card with a
             * short write, not with -1, and a leftover code from earlier work must not stand
             * in for this write's verdict. A write that came back short is the card having no
             * room, whichever way it said it. */
            errno = 0;
            const ssize_t w = write(fd, buf, fill);
            const int we = errno;
            orb_sd_unlock();
            if (w != (ssize_t)fill) {
                aerrno = (w < 0 && we != 0) ? we : ENOSPC;
                aborted = 3;
                break;
            }
            fill = 0;
        }
    }
    /* A body of one or two bytes never saw the head's three: it is not a JPEG either way. */
    if (!aborted && !head) aborted = 2;
    /* The abort is one hold of close + unlink: the target stands exactly as it stood. */
    if (aborted) {
        heap_caps_free(buf);
        gal_abort(fd, temp);
        if (aborted == 1)
            return gal_refuse(req, "400 Bad Request", "{\"error\":\"upload aborted by client\"}", got);
        if (aborted == 2)
            return gal_refuse(req, "415 Unsupported Media Type", "{\"error\":\"not a JPEG\"}", got);
        if (aerrno == ENOSPC)
            return gal_refuse(req, "507 Insufficient Storage", "{\"error\":\"the card filled up\"}", got);
        return gal_refuse(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}", 0);
    }
    heap_caps_free(buf);

    /* §7.8 commit, in one hold. orig: re-stat (a USB host may have raced a file in), then
     * rename; preview/crop: unlink the target, then rename (FAT's rename never replaces). */
    char target[ORB_GAL_NAME_MAX + 64];
    if (part == GAL_PART_ORIG) {
        snprintf(target, sizeof target, "%s", orig_path);
    } else if (!orb_photo_cache_path(gal_rslug(), key, (part == GAL_PART_PREVIEW) ? ".jpg" : ".crop.jpg",
                                     target, sizeof target)) {
        gal_abort(fd, temp);
        return gal_refuse(req, "404 Not Found", "{\"error\":\"no photo by that name\"}", 0);
    }
    bool clash = false;
    const esp_err_t out = gal_commit(fd, temp, target, part == GAL_PART_ORIG, &clash);
    if (clash)
        return gal_refuse(req, "409 Conflict",
                       "{\"error\":\"a photo by that name is already on the card\"}", 0);
    if (out != ESP_OK)
        return gal_refuse(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}", 0);

    /* gal8 (owner 2026-11-20): the original is on the card, so it is listed from now — PENDING,
     * under its album — and the page shows it while the orb gets it ready, instead of nothing
     * until a pass happens to walk it. Index only; the crop part, last, queues the conversion. */
    if (part == GAL_PART_ORIG) (void)orb_photo_note_added(name, (uint32_t)clen);

    /* §7.9 only the crop part queues (b): the page sends orig, then preview, then crop last. */
    bool queued = false;
    if (part == GAL_PART_CROP) queued = (orb_photo_request(name) == ESP_OK);

    char esc[4 * ORB_GAL_NAME_MAX];
    gal_json_esc(name, esc, sizeof esc);
    char body[256];
    const int n = snprintf(body, sizeof body,
                           "{\"state\":\"written\",\"name\":\"%s\",\"part\":\"%s\","
                           "\"bytes\":%" PRIu64 ",\"key\":\"%s\",\"queued\":%s}",
                           esc, gal_part_word(part), (uint64_t)clen, key,
                           queued ? "true" : "false");
    if (n <= 0 || n >= (int)sizeof body)
        return gal_refuse(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}", 0);
    return gal_err(req, "200 OK", body);
}

/* (f): POST crop?name= with a strict JSON body. §7's crop order: the body gate at 256, the
 * whole body into the PSRAM block, gal_crop_body, then the card gate, the size identity, the
 * save, and only after a saved row the queue of (b). */
static esp_err_t h_gal_crop(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    const char *query = gal_query(req);
    if (query == NULL) return gal_after();
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return gal_after();
    char canon[ORB_GAL_NAME_MAX];                       /* the card's spelling of that name */
    orb_photo_canon_name(name, canon);                  /* the crops row, the queue and the answer
                                                           all speak it, never the bytes handed */

    const size_t clen = req->content_len;
    const bool te = httpd_req_get_hdr_value_len(req, "Transfer-Encoding") > 0;
    const gal_body_t bg = gal_body_gate(clen, te, GAL_CROP_BODY_MAX);
    if (bg == GAL_BODY_CHUNKED || bg == GAL_BODY_NO_LENGTH)
        return gal_refuse(req, "411 Length Required",
                       "{\"error\":\"a body needs a Content-Length; chunked bodies are refused\"}", 0);
    if (bg == GAL_BODY_TOO_LARGE)
        return gal_refuse(req, "413 Payload Too Large", "{\"error\":\"too large\",\"max\":256}", 0);

    char *buf = gal_body_buf(req);
    if (buf == NULL) return ESP_OK;
    if (!gal_read_body(req, buf, clen)) {
        heap_caps_free(buf);
        return gal_refuse(req, "400 Bad Request", "{\"error\":\"upload aborted by client\"}", 0);
    }
    gal_crop_t crop;
    const char *field = "";
    const gal_cb_t cb = gal_crop_body(buf, clen, &crop, &field);
    heap_caps_free(buf);

    if (cb != GAL_CB_OK && cb != GAL_CB_AUTO) {
        /* one sentence per gal_cb_t code, indexed by the code itself */
        static const char *const why[] = {
            "", "", "the body is not JSON", "the body is not an object", "unknown field",
            "duplicate field", "missing field", "bad value",
        };
        char b[96];
        const int n = (cb == GAL_CB_BAD_JSON || cb == GAL_CB_NOT_OBJECT)
            ? snprintf(b, sizeof b, "{\"error\":\"%s\"}", why[cb])
            : snprintf(b, sizeof b, "{\"error\":\"%s\",\"field\":\"%s\"}", why[cb], field);
        if (n <= 0 || n >= (int)sizeof b) strcpy(b, "{\"error\":\"the body is not JSON\"}");
        return gal_refuse(req, "400 Bad Request", b, 0);
    }

    if (!gal_card_gate(req)) return gal_after();

    char path[ORB_GAL_NAME_MAX + 48];
    if (snprintf(path, sizeof path, "%s/%s", GAL_ORIG(), canon) < 0)
        return gal_refuse(req, "400 Bad Request", "{\"error\":\"not a photo name\"}", 0);
    struct stat st;
    orb_sd_lock();
    const bool have = (stat(path, &st) == 0 && S_ISREG(st.st_mode));
    orb_sd_unlock();
    if (!have) return gal_refuse(req, "404 Not Found", "{\"error\":\"no photo by that name\"}", 0);
    if (crop.size != (uint32_t)st.st_size)
        return gal_refuse(req, "409 Conflict", "{\"error\":\"the photo changed: reload the list\"}", 0);

    const esp_err_t se = orb_photo_crop_save(canon, (cb == GAL_CB_AUTO) ? NULL : &crop, 2000);
    if (se != ESP_OK) {
        if (se == ESP_ERR_INVALID_SIZE)
            return gal_refuse(req, "507 Insufficient Storage", "{\"error\":\"crops.json is full\"}", 0);
        if (se == ESP_ERR_TIMEOUT)
            return gal_refuse(req, "503 Service Unavailable",
                              "{\"error\":\"the card is busy\",\"retry\":\"later\"}", 0);
        if (se == ESP_ERR_INVALID_STATE)
            return gal_refuse(req, "503 Service Unavailable",
                              "{\"error\":\"no card\",\"card\":\"none\"}", 0);
        if (se == ESP_ERR_NO_MEM)
            return gal_refuse(req, "503 Service Unavailable", "{\"error\":\"out of memory\"}", 0);
        return gal_refuse(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}", 0);
    }
    const bool queued = (orb_photo_request(canon) == ESP_OK);

    char esc[4 * ORB_GAL_NAME_MAX];
    gal_json_esc(canon, esc, sizeof esc);
    char body[256];
    const int n = (cb == GAL_CB_AUTO)
        ? snprintf(body, sizeof body,
                   "{\"state\":\"saved\",\"name\":\"%s\",\"crop\":\"auto\",\"queued\":%s}",
                   esc, queued ? "true" : "false")
        : snprintf(body, sizeof body,
                   "{\"state\":\"saved\",\"name\":\"%s\",\"crop\":{\"cx\":%.9g,\"cy\":%.9g,"
                   "\"zoom\":%.9g,\"rot\":%d},\"queued\":%s}",
                   esc, (double)crop.cx, (double)crop.cy, (double)crop.zoom, crop.rot,
                   queued ? "true" : "false");
    if (n <= 0 || n >= (int)sizeof body)
        return gal_refuse(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}", 0);
    return gal_err(req, "200 OK", body);
}

/* The five cache files of one key, unlinked one hold each; answers how many actually went.
 * The .peek is one of them since gal6: a photo deleted with its quick look left behind is a
 * 106 KB file whose name belongs to nothing, and the prune would not see it until the index
 * forgot the key anyway. */
static int gal_unlink_key(const char *key)
{
    static const char *const ext[5] = { ".disc", ".peek", ".th", ".jpg", ".crop.jpg" };
    int gone = 0;
    for (int i = 0; i < 5; i++) {
        char path[96];
        if (!orb_photo_cache_path(gal_rslug(), key, ext[i], path, sizeof path)) continue;
        orb_sd_lock();
        if (unlink(path) == 0) gone++;
        orb_sd_unlock();
    }
    return gone;
}

/* (g): POST delete?name=. §6's row, in order. The original and exactly the cache files of its
 * key go — never a neighbour's — plus a stale row's key's if the index still names another. */
static esp_err_t h_gal_delete(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    const char *query = gal_query(req);
    if (query == NULL) return gal_after();
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return gal_after();
    char canon[ORB_GAL_NAME_MAX];                       /* the card's spelling of that name */
    orb_photo_canon_name(name, canon);                  /* its path, its key, its crop row, its
                                                           hush, and the name in the answer */
    if (!gal_card_gate(req)) return gal_after();

    char path[ORB_GAL_NAME_MAX + 48];
    if (snprintf(path, sizeof path, "%s/%s", GAL_ORIG(), canon) < 0)
        return gal_refuse(req, "400 Bad Request", "{\"error\":\"not a photo name\"}", 0);
    struct stat st;
    orb_sd_lock();
    /* GAL4-REVIEWED item 3: only a regular file is a photo. A directory standing in the
     * way answers the same 404 as no photo at all — and never reaches the unlink. */
    const bool have = (stat(path, &st) == 0 && S_ISREG(st.st_mode));
    orb_sd_unlock();
    if (!have) {                                            /* a stale row may stand: refresh it */
        orb_photo_invalidate();
        return gal_refuse(req, "404 Not Found", "{\"error\":\"no photo by that name\"}", 0);
    }

    if (orb_photo_quiesce(canon, 3000) == ESP_ERR_TIMEOUT) {
        orb_photo_resume();
        return gal_refuse(req, "503 Service Unavailable",
                          "{\"error\":\"the gallery is busy with that photo\",\"retry\":\"later\"}", 0);
    }

    char key[ORB_GAL_KEY_HEX + 1];
    gal_key(canon, (uint32_t)st.st_size, key);

    /* GAL4-REVIEWED item 3: if the card refuses the original's unlink, nothing else is
     * touched — no cache files, no crop row, no invalidate. The row stands, refreshed. */
    int files = 0;
    orb_sd_lock();
    const int ue = (unlink(path) == 0) ? 0 : errno;
    orb_sd_unlock();
    if (ue != 0) {
        ESP_LOGE(TAG, "delete %s: unlink: %s", canon, strerror(ue));
        orb_photo_resume();
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the delete\"}", 0);
    }
    files++;
    files += gal_unlink_key(key);

    orb_photo_row_t row;
    if (orb_photo_row_by_name(canon, &row) && strcmp(row.key, key) != 0)
        files += gal_unlink_key(row.key);

    const esp_err_t ce = orb_photo_crop_save(canon, NULL, 2000);
    if (ce != ESP_OK)                                 /* logged, not answered: the row goes anyway */
        ESP_LOGW(TAG, "crop row for %s stayed: %s", canon, esp_err_to_name(ce));
    orb_photo_invalidate();
    orb_photo_resume();

    char esc[4 * ORB_GAL_NAME_MAX];
    gal_json_esc(canon, esc, sizeof esc);
    char body[160];
    const int n = snprintf(body, sizeof body,
                           "{\"state\":\"deleted\",\"name\":\"%s\",\"files\":%d}", esc, files);
    if (n <= 0 || n >= (int)sizeof body)
        return gal_refuse(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}", 0);
    return gal_err(req, "200 OK", body);
}

/* The next directory entry, skipping "." and ".."; true on a real name, false at the end. */
static bool gal_next_name(DIR *d, char *out, size_t cap)
{
    for (;;) {
        struct dirent *de = readdir(d);
        if (de == NULL) return false;
        if (de->d_name[0] == '.' &&
            (de->d_name[1] == '\0' || (de->d_name[1] == '.' && de->d_name[2] == '\0')))
            continue;
        snprintf(out, cap, "%.*s", (int)cap - 1, de->d_name);   /* d_name is 256; out is a name */
        return true;
    }
}

/* (h): POST delete-all — the uninstall offer (§2.7), in bounded calls. Every regular file in
 * the route app's originals whose name the rule accepts, then in its .cache, then .up, under
 * one hold per stat+unlink; the readdir pass holds the card for one batch and no more (the
 * DIR rides across holds). Past the 4 s budget it stops on "more" without resuming — the page
 * calls again while the hold still lapses inside its 15 s window. A missing folder is empty. */
static esp_err_t h_gal_delete_all(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    if (gal_query(req) == NULL) return ESP_OK;              /* no parameters, but §6's 414 stands */
    if (!gal_card_gate(req)) return gal_after();

    if (orb_photo_quiesce(NULL, 5000) == ESP_ERR_TIMEOUT) {
        orb_photo_resume();
        return gal_refuse(req, "503 Service Unavailable",
                          "{\"error\":\"the gallery is busy with that photo\",\"retry\":\"later\"}", 0);
    }
    const int64_t deadline = esp_timer_get_time() + 4000000;

    const char *dirs[3];                            /* §71.3: the route app's three folders, never another's */
    dirs[0] = GAL_ORIG();
    dirs[1] = GAL_CACHE();
    dirs[2] = GAL_UPD();
    int photos = 0, cache = 0, kept = 0, did = 0, failed = 0;
    bool more = false;

    for (int di = 0; di < 3 && !more; di++) {
        orb_sd_lock();
        DIR *d = opendir(dirs[di]);
        orb_sd_unlock();
        if (d == NULL) continue;                            /* a missing directory is empty */
        for (;;) {
            int seen = 0;
            orb_sd_lock();
            while (seen < ORB_GAL_WALK_BATCH && gal_next_name(d, gal_batch[seen], ORB_GAL_NAME_MAX))
                seen++;
            const bool drained = (seen == 0);
            orb_sd_unlock();

            for (int i = 0; i < seen && !more; i++) {
                /* the budget is judged between unlinks, and only after one has gone: a call
                 * that could remove nothing at all would never answer "deleted" (§6) */
                if (di == 0 && orb_photo_tree_engine_dir(gal_batch[i]))
                    continue;                               /* §71.2: the engine's own .cache and
                                                             * .up are emptied below, never "kept",
                                                             * and passing them spends no budget */
                if (did && esp_timer_get_time() >= deadline) { more = true; break; }
                char p[ORB_GAL_NAME_MAX + 64];
                if (snprintf(p, sizeof p, "%s/%s", dirs[di], gal_batch[i]) < 0) continue;
                bool keep = false;                          /* left in the originals and counted kept */
                bool went = false;
                orb_sd_lock();
                struct stat s;
                const bool reg = (stat(p, &s) == 0 && S_ISREG(s.st_mode));
                const bool ok = (di != 0) || gal_photo_name_ok(gal_batch[i]);
                int ue = 0;
                if (reg && ok) { if (unlink(p) == 0) went = true; else ue = errno; }
                else { keep = true; }
                orb_sd_unlock();
                if (ue != 0) {                              /* GAL4-REVIEWED item 3: a refused
                                                             * unlink is not deleted: the caches
                                                             * and the crop row stay with it */
                    failed++;
                    did++;                                  /* the attempt still spent budget */
                }
                if (went) { did++; if (di == 0) photos++; else if (di == 1) cache++; }
                else if (keep && di == 0) kept++;
            }
            /* GAL4-REVIEWED item 6: past the budget the walk stops — no further readdir batch,
             * no further directory. "more" is the page's cue to call again. */
            if (drained || more) break;
        }
        orb_sd_lock();
        closedir(d);
        orb_sd_unlock();
    }

    char body[160];
    if (more) {
        snprintf(body, sizeof body,
                 "{\"state\":\"more\",\"photos\":%d,\"cache\":%d,\"kept\":%d,\"failed\":%d}",
                 photos, cache, kept, failed);
        return gal_err(req, "200 OK", body);                /* no resume, no invalidate: call again */
    }
    orb_photo_invalidate();
    orb_photo_resume();
    snprintf(body, sizeof body,
             "{\"state\":\"deleted\",\"photos\":%d,\"cache\":%d,\"kept\":%d,\"failed\":%d}",
             photos, cache, kept, failed);
    return gal_err(req, "200 OK", body);
}

/* ---- the slideshow's state and settings (gal7-4, ruling 26) ------------------
 * GET state answers the one object the whole panel paints from, and POST settings
 * writes any subset of it through the same service-table door the app itself writes
 * (orb_net.c's h_app_cfg): the manifest's type, range and quota checks ARE the
 * validator here, and `orb_svc_table()` is the only way a byte of this route reaches
 * the store. The words live at the route and the rung indices live in the store:
 * the page reads and writes the manifest's vocabulary, and never has to know its
 * ordering — which is why state spells `trans`, `interval_ms` and `order` while the
 * key it writes beside them is `interval`, a rung.
 *
 * Two numbers come over seams this file defines WEAK: the walk's folder tallies
 * (gal7-2 §3 keeps them inside the walk; a strong `orb_photo_walk_tallies` in
 * orb_photo.c will supersede this pair of lines without touching this file) and the
 * slideshow's armed deadline (step 6's arm is that superslater). A board that has
 * not walked answers 0 and 0 — the truth before the first pass, not a shrug — and
 * a slideshow that has armed nothing answers -1, which is "no promise", never a
 * countdown. The host fixture defines both strong, so §4's rows drive real numbers
 * through this plumbing on every run. */
__attribute__((weak)) void orb_photo_walk_tallies(uint32_t *folders_bad, uint32_t *folders_more)
{
    if (folders_bad) *folders_bad = 0;
    if (folders_more) *folders_more = 0;
}
__attribute__((weak)) int32_t orb_photo_next_in_ms(void) { return -1; }

/* The photo app manifest's settings vocabulary, mirrored as the route's own
 * spelling tables: five kinds of change (ruling 24), four rungs of time, five rungs
 * of interval, two orders. The store holds the rung index; these are the words. */
static const char *const GAL_TRANS_WORD[5] = { "hard cut", "cross-fade", "slide left",
                                               "slide right", "zoom" };
static const int32_t GAL_TRANS_MS[4] = { 150, 400, 700, 1200 };
static const int32_t GAL_INTERVAL_MS[5] = { 10000, 30000, 60000, 300000, 900000 };
static const char *const GAL_ORDER_WORD[2] = { "in turn", "shuffled" };

static const char *gal_ready_word(int32_t c)
{
    if (c >= 0) return "shown";         /* ready() answers the card's index when one is up */
    switch (c) {
    case ORB_PHOTOS_OK:      return "shown";
    case ORB_PHOTOS_DENIED:  return "denied";
    case ORB_PHOTOS_NOCARD:  return "nocard";
    case ORB_PHOTOS_RANGE:   return "range";
    case ORB_PHOTOS_NOROOM:  return "noroom";
    case ORB_PHOTOS_NONE:    return "none";
    case ORB_PHOTOS_LOADING: return "loading";
    case ORB_PHOTOS_HIDDEN:  return "hidden";
    default:                 return "none";
    }
}

/* The door's status for an esp_err_t (orb_net.c's door_http_status, the same words:
 * a refusal here must look like the same refusal over there). */
static const char *gal_door_status(esp_err_t e)
{
    switch (e) {
    case ESP_ERR_NOT_FOUND:     return "404 Not Found";
    case ESP_ERR_INVALID_ARG:   return "400 Bad Request";
    case ESP_ERR_NOT_SUPPORTED: return "400 Bad Request";
    case ESP_ERR_INVALID_STATE: return "409 Conflict";
    case ESP_ERR_INVALID_SIZE:  return "400 Bad Request";
    default:                    return "500 Internal Server Error";
    }
}

/* the route's own app row (§71.3), or NULL; the caller answers the declared defaults when
 * there is none, because the settings are the owner's and a page deserves the truth about
 * them being unset even while the app is not. */
static const orb_app_t *gal_this_app(void)
{
    const char *slug = orb_page_route_slug();
    return slug != NULL ? orb_app_find_slug(slug) : NULL;
}

/* The root album's name on the wire: the route app's own title, "Photos" when it has none. */
static const char *gal_root_name(void)
{
    const orb_app_t *a = gal_this_app();
    return (a != NULL && a->title != NULL && a->title[0]) ? a->title : "Photos";
}

static const orb_setting_desc_t *gal_setting_desc(const orb_app_t *a, const char *id)
{
    if (a == NULL) return NULL;
    for (int i = 0; i < a->n_settings; i++)
        if (!strcmp(a->settings[i].id, id)) return &a->settings[i];
    return NULL;
}

/* One setting as the store holds it; the manifest's default when the store has no
 * row for it yet (first run has no key to read, which is why the default lives in
 * the manifest and not here — this is the door's own read path). */
static int32_t gal_cfg_peek(const orb_app_t *a, const char *id, int32_t def)
{
    int32_t v = def;
    const orb_svc_t *svc = orb_svc_table();
    if (a == NULL || svc == NULL || svc->cfg_get == NULL ||
        svc->cfg_get((orb_app_t *)a, id, &v) != ESP_OK) v = def;
    return v;
}

/* next_in_ms is the app's own armed deadline, and it is no promise in four cases:
 * paused, disarmed, off glass, no card. The first and the fourth are decided HERE
 * (paused is a setting the route can read, and a card that is not mounted armed
 * nothing); the other two belong to whoever owns the deadline, which is why the
 * seam answers -1 for them. A number below -1 is not a countdown either. */
static int32_t gal_next_in_ms(bool paused)
{
    if (paused || !orb_sd_mounted()) return -1;
    const int32_t v = orb_photo_next_in_ms();
    return v < -1 ? -1 : v;
}

#define GAL_STATE_MAX 4608
EXT_RAM_BSS_ATTR static char gal_state[GAL_STATE_MAX];

/* one append, refusing the whole answer rather than sending half of it: a state
 * object cut mid-flight is a page that paints a half-truth. */
#define GAL_STATE_APP(...)                                                     \
    do {                                                                       \
        const int _a = snprintf(out + n, cap - n, __VA_ARGS__);                \
        if (_a < 0 || (size_t)_a >= cap - n) return -1;                        \
        n += (size_t)_a;                                                       \
    } while (0)

/* the state answer's exact shape (gal7-4 §2): twelve keys, this order, written so
 * steps 6 and 8 can append to the tail without re-pinning the head. Answers the
 * length, or -1 when the object did not fit the buffer. */
static int gal_state_body(char *out, size_t cap)
{
    const orb_app_t *a = gal_this_app();
    const int32_t paused = gal_cfg_peek(a, "paused", 0);
    const int32_t album = gal_cfg_peek(a, "album", 0);
    int32_t ti = gal_cfg_peek(a, "trans", 1);
    int32_t mi = gal_cfg_peek(a, "trans_ms", 1);
    int32_t ii = gal_cfg_peek(a, "interval", 2);
    int32_t oi = gal_cfg_peek(a, "order", 0);
    if (ti < 0 || ti > 4) ti = 1;                       /* a rung the manifest lost reads
                                                          as the manifest's default, the
                                                          same way the app's own read of
                                                          a moved table does */
    if (mi < 0 || mi > 3) mi = 1;
    if (ii < 0 || ii > 4) ii = 2;
    if (oi < 0 || oi > 1) oi = 0;
    uint32_t fbad = 0, fmore = 0;
    orb_photo_walk_tallies(&fbad, &fmore);

    size_t n = 0;
    GAL_STATE_APP("{\"albums\":[");
    const int32_t cnt = orb_photo_album_count();        /* root first, then the folders in
                                                          name order: the table the walk
                                                          keeps already stands in the order
                                                          this route must answer, and
                                                          re-sorting it here would be a
                                                          second copy of a rule */
    for (int32_t i = 0; i < cnt; i++) {
        char nm[ORB_GAL_NAME_MAX];
        char esc[4 * ORB_GAL_NAME_MAX];
        nm[0] = '\0';
        const int32_t r = orb_photo_album_name(i, nm, sizeof nm);
        if (r == ORB_PHOTO_ALB_NO_ENGINE) { n = 0; break; }   /* no table: the array stays
                                                          empty, said as [] and not as an
                                                          error — the settings below still
                                                          answer (§4's row 2) */
        if (r < 0) nm[0] = '\0';                        /* NO_ALBUM/SMALL: no name, still a row */
        if (i == 0 && nm[0] == '\0') snprintf(nm, sizeof nm, "%s", gal_root_name());   /* the root's empty name is the
                                                          engine's answer; this word is the
                                                          page's spelling of it, as gallery.c
                                                          spells it on the glass (gal7-2 §2) */
        if (nm[0] && gal_json_esc(nm, esc, sizeof esc) == 0) return -1;
        int32_t pc = orb_photo_album_photos(i);
        if (pc < 0) pc = 0;
        GAL_STATE_APP("%s{\"name\":\"%s\",\"count\":%d,\"cur\":%s}",
                      i ? "," : "", esc, (int)pc, album == i ? "true" : "false");
    }
    GAL_STATE_APP("],\"bad_folders\":%" PRIu32 ",\"folders_more\":%" PRIu32 ",\"unnamed\":%" PRIu32 ",",
                  fbad, fmore, orb_photo_unnamed());
    GAL_STATE_APP("\"paused\":%s,\"album\":%d,\"trans\":\"%s\",\"trans_ms\":%d,"
                  "\"interval_ms\":%d,\"order\":\"%s\",",
                  paused ? "true" : "false", (int)album, GAL_TRANS_WORD[ti],
                  (int)GAL_TRANS_MS[mi], (int)GAL_INTERVAL_MS[ii], GAL_ORDER_WORD[oi]);
    /* the viewer's table is indexed by the app's flash slot, as the wasm imports index it — not
     * by the registry's index, which answered DENIED for every card app (Gold, 2026-11-20: the
     * page said "denied" with the slideshow on the glass) */
    const int32_t ready = (a != NULL && a->flash_slot >= 0) ? orb_photos_ready(a->flash_slot)
                                                            : ORB_PHOTOS_NONE;
    GAL_STATE_APP("\"ready\":\"%s\",", gal_ready_word(ready));
    GAL_STATE_APP("\"next_in_ms\":%d}", (int)gal_next_in_ms(paused != 0));
    return (int)n;
}

static esp_err_t h_gal_state(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    const int n = gal_state_body(gal_state, sizeof gal_state);
    if (n < 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the state is too wide\"}", 0);
    return gal_err(req, "200 OK", gal_state);
}

/* ---- POST settings: any subset of the six keys, written one door's way at a
 * time (gal7-4 §2). The parser is crop's shape — the same orb_json tokenizer, the
 * same one-event-per-member discipline, the same tail rule, and first-key-wins on a
 * duplicate (crop refuses one there because its members must all stand; here a
 * second `album` says nothing the first did not, and the door's body reader has
 * always taken a key's first value). The member order is kept, because §2's order
 * is checks, write, re-read per member, and a partial failure keeps what came
 * before: the answer is the failing key's refusal, not the whole object's. */
#define GAL_SETTINGS_BODY_MAX 512

enum { GS_PAUSED = 0, GS_ALBUM, GS_TRANS, GS_TRANS_MS, GS_INTERVAL, GS_ORDER, GS_N };
static const char *const GS_NAME[GS_N] = { "paused", "album", "trans", "trans_ms",
                                           "interval", "order" };

typedef struct {
    int32_t kind;                      /* the value's ORB_JSON_* event type */
    double  num;
    char    str[ORB_JSON_STR_MAX + 1];
    uint8_t trunc;                     /* tokenizer cut it: judged as no match, never as a prefix */
} gs_val_t;

typedef enum { GS_OK = 0, GS_BAD_JSON, GS_NOT_OBJECT, GS_UNKNOWN } gs_parse_t;

typedef struct {
    uint8_t  idx[GS_N];                /* member order, first spelling of each key only */
    uint8_t  n;
    uint32_t seen;
    gs_val_t v[GS_N];
} gs_body_t;

static gs_parse_t gal_settings_body(const char *buf, size_t len, gs_body_t *b)
{
    memset(b, 0, sizeof *b);
    if (buf == NULL) return GS_BAD_JSON;

    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, buf, len);
    int32_t r = orb_json_next(&j, &t);
    if (r != ORB_JSON_OBJ)                          /* shape first: the body is one object */
        return r == ORB_JSON_ARR ? GS_NOT_OBJECT : GS_BAD_JSON;

    for (;;) {
        r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR) return GS_BAD_JSON;
        if (r == ORB_JSON_OBJ_END) break;                 /* the root closed */
        if (r == ORB_JSON_ARR_END || r == ORB_JSON_END) return GS_BAD_JSON;

        int k = -1;
        if (!t.key_trunc)
            for (int i = 0; i < GS_N; i++)
                if (!strcmp(t.key, GS_NAME[i])) { k = i; break; }
        if (k < 0) return GS_UNKNOWN;               /* unknown, or a key the tokenizer cut */
        if (b->seen & (1u << k)) {                  /* first wins: the second value goes unread,
                                                      * its container skipped so the next key
                                                      * stays the next event's */
            if (r == ORB_JSON_OBJ || r == ORB_JSON_ARR)
                if (orb_json_skip(&j) == ORB_JSON_ERROR) return GS_BAD_JSON;
            continue;
        }
        b->seen |= 1u << k;
        b->idx[b->n++] = (uint8_t)k;
        gs_val_t *v = &b->v[k];
        v->kind = r;
        v->num = t.num;
        v->trunc = (uint8_t)(t.key_trunc | t.str_trunc);
        snprintf(v->str, sizeof v->str, "%s", t.str);
        if ((r == ORB_JSON_OBJ || r == ORB_JSON_ARR) &&
            orb_json_skip(&j) == ORB_JSON_ERROR)    /* a container is a value no key here takes:
                                                      * skip it whole, and let the type check
                                                      * refuse it, so the row answers with the
                                                      * door's sentence for that member */
            return GS_BAD_JSON;
    }
    for (const char *p = j.p; p < j.end; p++) {     /* nothing after the object, as crop reads it */
        const char c = *p;
        if (c == ' ' || c == '\t' || c == '\n' || c == '\r') continue;
        return GS_BAD_JSON;
    }
    return GS_OK;
}

/* ruling 20's folder-name rule, restated at the route: a name holding one of these,
 * ending in a space or a dot, or longer than the walk's own cap, can never BE an
 * album on this card. §4's row 6 asks that a name the walk refused and a folder that
 * is simply not there answer the SAME word — bad_folders is where that story is told
 * — so the difference shows only in the status, not in the error. */
static bool gal_album_name_ok(const char *s)
{
    static const char bad[] = "/\\:*?\"<>|";        /* ruling 20's list, as the walk applies it */
    const size_t n = strlen(s);
    if (n == 0 || n > 55) return false;
    if (s[n - 1] == ' ' || s[n - 1] == '.') return false;
    for (const char *p = s; *p; p++) {
        const unsigned char c = (unsigned char)*p;
        if (c < 32 || strchr(bad, c) != NULL) return false;
    }
    return true;
}

/* name → index over the served table: index 0's empty name (byte count 0, gal7-2 §2)
 * is spelled Gallery here, as the glass spells it. Answers the index, or -1. */
static int32_t gal_album_by_name(const char *want)
{
    const int32_t cnt = orb_photo_album_count();
    char nm[ORB_GAL_NAME_MAX];
    for (int32_t i = 0; i < cnt; i++) {
        if (orb_photo_album_name(i, nm, sizeof nm) < 0) continue;
        nm[sizeof nm - 1] = '\0';
        if (i == 0 && nm[0] == '\0') snprintf(nm, sizeof nm, "%s", gal_root_name());
        if (!strcmp(nm, want)) return i;
    }
    return -1;
}

/* the numeric lattice the door's strtol accepted and this route will not widen: a
 * JSON 1.5 is not a rung, exactly as the door refused "1.5" with endptr left over. */
static bool gal_num_int(const gs_val_t *v, int32_t *out)
{
    if (v->kind != ORB_JSON_NUM || !isfinite(v->num) || v->num != floor(v->num) ||
        v->num < -2147483648.0 || v->num > 2147483647.0) return false;
    *out = (int32_t)v->num;
    return true;
}

/* one member, one door's judgement, one write when it passes. Answers ESP_OK with the
 * value landed; a refusal answers the esp_err whose name fills the door's sentence,
 * or sets *own to this route's own word for it (bad_trans, bad_trans_ms,
 * no_such_album) and the status that refusal carries. */
static esp_err_t gal_setting_apply(orb_app_t *a, const orb_svc_t *svc, int k, const gs_val_t *v,
                                   const char **status, const char **own)
{
    const orb_setting_desc_t *d = gal_setting_desc(a, GS_NAME[k]);
    int32_t w = 0;
    *status = "400 Bad Request";
    *own = NULL;
    if (d == NULL) return ESP_ERR_NOT_FOUND;        /* the door's 404, in the door's sentence */

    if (k == GS_TRANS) {
        for (int i = 0; i < 5; i++)
            if (v->kind == ORB_JSON_STR && !v->trunc && !strcmp(v->str, GAL_TRANS_WORD[i])) {
                w = i;
                goto land;
            }
        *own = "bad_trans";                         /* not one of the five: the store is not even
                                                      * asked, because a word that fails here has
                                                      * no number for the store to take */
        return ESP_ERR_INVALID_ARG;
    }
    if (k == GS_TRANS_MS) {
        if (v->kind == ORB_JSON_NUM && isfinite(v->num))
            for (int i = 0; i < 4; i++)
                if (v->num == (double)GAL_TRANS_MS[i]) { w = i; goto land; }
        if (v->kind == ORB_JSON_STR && !v->trunc)
            for (int i = 0; i < 4; i++) {
                char rung[12];
                snprintf(rung, sizeof rung, "%d ms", (int)GAL_TRANS_MS[i]);
                if (!strcmp(v->str, rung)) { w = i; goto land; }
            }
        *own = "bad_trans_ms";                      /* a value between the rungs is a page that
                                                      * has not been told the offer (§2) */
        return ESP_ERR_INVALID_ARG;
    }
    if (k == GS_PAUSED) {
        if (v->kind == ORB_JSON_TRUE) w = 1;
        else if (v->kind == ORB_JSON_FALSE) w = 0;
        else return ESP_ERR_INVALID_ARG;            /* "yes", 1, "on": the toggle's two words,
                                                      * and the type is part of the grant */
    } else if (k == GS_ALBUM) {
        if (v->kind == ORB_JSON_STR) {
            if (v->trunc || !gal_album_name_ok(v->str)) {
                *own = "no_such_album";             /* a name the rule refuses cannot be on the
                                                      * table: row 6's one word, in 400's coat */
                return ESP_ERR_INVALID_ARG;
            }
            w = gal_album_by_name(v->str);
            if (w < 0) {
                *own = "no_such_album";             /* plausible and absent: jumping to album 0
                                                      * would be the page changing the owner's
                                                      * mind, so 404, and nothing is written */
                *status = "404 Not Found";
                return ESP_ERR_NOT_FOUND;
            }
        } else if (!gal_num_int(v, &w)) {
            return ESP_ERR_INVALID_ARG;
        } else if (w < d->min || w > d->max) {
            return ESP_ERR_INVALID_ARG;             /* past what the setting can hold at all is
                                                      * the store's sentence, read from the
                                                      * manifest itself, not from a copy here */
        } else {
            const int32_t cnt = orb_photo_album_count();
            if (cnt < 0 || w >= cnt) {
                *own = "no_such_album";             /* in bounds and past the card's table: the
                                                      * index has to exist to be selected, and a
                                                      * loud refusal beats the silent clamp the
                                                      * app would then have to undo (§2) */
                return ESP_ERR_INVALID_ARG;
            }
        }
    } else if (!gal_num_int(v, &w)) {               /* interval, order: numbers on the lattice */
        return ESP_ERR_INVALID_ARG;
    }
land:
    return (svc->cfg_set == NULL) ? ESP_ERR_NO_MEM : svc->cfg_set(a, GS_NAME[k], w);
}

static esp_err_t h_gal_settings(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    const size_t clen = req->content_len;
    const bool te = httpd_req_get_hdr_value_len(req, "Transfer-Encoding") > 0;
    const gal_body_t bg = gal_body_gate(clen, te, GAL_SETTINGS_BODY_MAX);
    if (bg == GAL_BODY_CHUNKED || bg == GAL_BODY_NO_LENGTH)
        return gal_refuse(req, "411 Length Required",
                          "{\"error\":\"a body needs a Content-Length; chunked bodies are refused\"}", 0);
    if (bg == GAL_BODY_TOO_LARGE)                   /* §2's row: the cap answers bad_body, in 400's */
        return gal_refuse(req, "400 Bad Request", "{\"error\":\"bad_body\"}", 0);

    char *buf = gal_body_buf(req);
    if (buf == NULL) return ESP_OK;
    if (!gal_read_body(req, buf, clen)) {
        heap_caps_free(buf);
        return gal_refuse(req, "400 Bad Request", "{\"error\":\"upload aborted by client\"}", 0);
    }
    gs_body_t b;
    const gs_parse_t gp = gal_settings_body(buf, clen, &b);
    heap_caps_free(buf);
    if (gp == GS_BAD_JSON || gp == GS_NOT_OBJECT)   /* no JSON, no object, a truncated object,
                                                      * a NUL, a tail: one word, as crop's
                                                      * grammar answers them */
        return gal_refuse(req, "400 Bad Request", "{\"error\":\"bad_body\"}", clen);
    if (gp == GS_UNKNOWN)                           /* §4's row 8: a key the grammar does not
                                                      * know is crop's own refusal, in 400's —
                                                      * the same parser, the same words */
        return gal_refuse(req, "400 Bad Request", "{\"error\":\"unknown field\"}", clen);

    orb_app_t *a = (orb_app_t *)gal_this_app();
    if (a == NULL)
        return gal_refuse(req, "404 Not Found", "{\"error\":\"no such app\"}", clen);
    const orb_svc_t *svc = orb_svc_table();

    for (uint8_t i = 0; i < b.n; i++) {
        const int k = b.idx[i];
        const char *status, *own;
        const esp_err_t e = gal_setting_apply(a, svc, k, &b.v[k], &status, &own);
        if (e == ESP_OK) continue;                  /* the next key, in the order the body named */
        char eb[176];
        if (own != NULL)
            snprintf(eb, sizeof eb, "{\"error\":\"%s\"}", own);
        else if (e == ESP_ERR_NOT_FOUND)
            snprintf(eb, sizeof eb, "{\"error\":\"the app declares no such setting\"}");
        else
            snprintf(eb, sizeof eb, "{\"error\":\"%s refused: %s\"}", GS_NAME[k],
                     esp_err_to_name(e));
        if (own == NULL) status = gal_door_status(e);
        return gal_refuse(req, status, eb, clen);
    }

    /* the re-read, after every write has landed: the page believes the orb, never its
     * own echo (the rule `add` already keeps for its row). */
    const int n = gal_state_body(gal_state, sizeof gal_state);
    if (n < 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the state is too wide\"}", clen);
    return gal_err(req, "200 OK", gal_state);
}

/* ---- gal8-3: albums managed from the page ------------------------------------------------
 * Owner, 2026-11-20: "make and manipulate galleries from the phone page including moving
 * photos/copying photos or renaming albums." Five POST routes, one JSON body each (crop's
 * grammar, gal_album_body), on the same registry, gate and seam as the rest. Every name is
 * judged by ruling 20's rule before the card is touched: an album is one folder directly under
 * Photos/ (gal_photo_name_ok — so no `..`, no `/`, no hidden name, 1..55 bytes), the root album is
 * "" and is never created, renamed or deleted, and a photo is one file name. A path is then built
 * only from the card's OWN spelling of each name (gal_dir_find, FAT's ASCII fold), so a request
 * reaches a folder or a file that stands under Photos/, or nothing; cache paths only ever come
 * from orb_photo_cache_path over a key, never from page bytes.
 *
 * Each route is ONE declared write (orb_sd_write_begin at the door, end on the one way out), so
 * the USB lock-out holds for all of it, and holds every pass off (orb_photo_quiesce(NULL)) while it
 * moves files, then edits and saves the served index the way the next walk would leave it
 * (orb_photo_index_edit: one generation bump) and queues that walk (orb_photo_invalidate) to say so.
 *
 * Failure in the middle (spec item 7): a move or rename is UNDONE — the cache files renamed so
 * far go back to their old key, a carried crops row goes back, and the folder or file is not
 * moved — and an undo the card itself refuses UN-CACHES instead: the file under the new key is
 * removed, so the photo is short a cache file and the pass converts it. A copy that has landed
 * keeps its original copy and is un-cached if its cache files did not all copy: every file
 * already copied under the new key goes, and the row goes in PENDING. Either way no cache file
 * ever stands under a key that is not its photo's own. */

static const char *const GAL_KEY_EXT[5] = { ".disc", ".peek", ".th", ".jpg", ".crop.jpg" };
static const char GAL_AB_BUSY[] = "{\"error\":\"the card is busy\",\"retry\":\"later\"}";
#define GAL_AB_HUSH_MS 5000           /* the wait for a running pass, as delete-all's */

enum { GAB_CREATE = 0, GAB_RENAME, GAB_DELETE, GAB_MOVE, GAB_COPY };
#define GAB_ANY  (-1)                 /* gal_dir_find: any entry */
#define GAB_FILE   0                  /* ... a regular file only */
#define GAB_DIR    1                  /* ... a directory only */

/* the album routes' one refusal shape, {"error":"<words>"}, the body already read (got) */
static esp_err_t gal_ab_no(httpd_req_t *req, const char *status, const char *words, size_t got)
{
    char b[96];
    snprintf(b, sizeof b, "{\"error\":\"%s\"}", words);
    return gal_refuse(req, status, b, got);
}

/* FAT's view of two names: ASCII letters fold, every other byte compares exactly */
static bool gal_ab_same(const char *a, const char *b)
{
    for (; *a && *b; a++, b++) {
        const unsigned x = (unsigned char)*a, y = (unsigned char)*b;
        if ((x >= 'A' && x <= 'Z' ? x + 32u : x) != (y >= 'A' && y <= 'Z' ? y + 32u : y))
            return false;
    }
    return *a == '\0' && *b == '\0';
}

/* `want` in `dir` the way the card would find it — ASCII case folded, `kind` GAB_ANY, GAB_FILE or
 * GAB_DIR — read one batch per hold (ruling 7). 1 with the card's spelling in out, 0 when it is
 * not there (a missing dir is empty), -1 when the card would not list. */
static int gal_dir_find(const char *dir, const char *want, int kind, char out[ORB_GAL_NAME_MAX])
{
    orb_sd_lock();
    DIR *d = opendir(dir);
    const int oe = errno;
    orb_sd_unlock();
    if (d == NULL) return (oe == ENOENT || oe == ENOTDIR) ? 0 : -1;
    int found = 0;
    for (;;) {
        int seen = 0;
        orb_sd_lock();
        struct dirent *de = NULL;
        while (!found && seen < ORB_GAL_WALK_BATCH && (de = readdir(d)) != NULL) {
            seen++;
            if (!gal_ab_same(de->d_name, want)) continue;
            const int k = de->d_type == DT_DIR ? GAB_DIR : de->d_type == DT_REG ? GAB_FILE : 2;
            if (kind != GAB_ANY && k != kind) continue;
            snprintf(out, ORB_GAL_NAME_MAX, "%.55s", de->d_name);
            found = 1;
        }
        orb_sd_unlock();
        if (found || seen < ORB_GAL_WALK_BATCH) break;
    }
    orb_sd_lock();
    closedir(d);
    orb_sd_unlock();
    return found;
}

/* 1 when `dir` holds nothing but "." and "..", 0 when it holds anything at all (a hidden file
 * too: the route does not delete what it did not list), -1 when the card would not list it */
static int gal_dir_empty(const char *dir)
{
    orb_sd_lock();
    DIR *d = opendir(dir);
    int empty = -1;
    if (d != NULL) {
        empty = 1;
        struct dirent *de;
        int seen = 0;                       /* "." and "..", then the first name is the answer */
        while (empty && seen++ < ORB_GAL_WALK_BATCH && (de = readdir(d)) != NULL)
            if (strcmp(de->d_name, ".") != 0 && strcmp(de->d_name, "..") != 0) empty = 0;
        closedir(d);
    }
    orb_sd_unlock();
    return empty;
}

/* Photos/ joined with a display path; false when it would not fit */
static bool gal_ab_full(const char *dpath, char *out, size_t cap)
{
    const int n = snprintf(out, cap, "%s/%s", GAL_ORIG(), dpath);
    return n > 0 && (size_t)n < cap;
}

/* One photo's cache files back from key `to` to key `from`: each one standing under `to` is
 * renamed home, and one the card will not rename is removed — the un-cache that the undo falls
 * back to, so no file is ever left under a key that is not its photo's. */
static void gal_cache_return(const char *from, const char *to)
{
    for (int i = 0; i < 5; i++) {
        char src[96], dst[96];
        if (!orb_photo_cache_path(gal_rslug(), from, GAL_KEY_EXT[i], src, sizeof src) ||
            !orb_photo_cache_path(gal_rslug(), to, GAL_KEY_EXT[i], dst, sizeof dst)) continue;
        orb_photo_page_card();
        orb_sd_lock();
        orb_sd_note_write();
        struct stat st;
        if (stat(dst, &st) == 0 && rename(dst, src) != 0) unlink(dst);
        orb_sd_unlock();
    }
}

/* One photo's cache files from key `from` to key `to`, one rename per hold, the page's lease
 * renewed before each (ruling 28 revised). A file the photo does not have is not an error, and a
 * stale file already under `to` is removed first (FAT's rename never replaces; nothing owns that
 * key — the route checked that no photo stands at the new path). True when every file the photo
 * had went; false with every one of them back under `from` (gal_cache_return's undo). */
static bool gal_cache_move(const char *from, const char *to)
{
    if (strcmp(from, to) == 0) return true;
    bool ok = true;
    for (int i = 0; i < 5 && ok; i++) {
        char src[96], dst[96];
        if (!orb_photo_cache_path(gal_rslug(), from, GAL_KEY_EXT[i], src, sizeof src) ||
            !orb_photo_cache_path(gal_rslug(), to, GAL_KEY_EXT[i], dst, sizeof dst)) { ok = false; break; }
        orb_photo_page_card();
        orb_sd_lock();
        orb_sd_note_write();
        struct stat st;
        const bool have = stat(src, &st) == 0 && S_ISREG(st.st_mode);
        if (have) {
            unlink(dst);
            if (rename(src, dst) != 0) ok = false;
        }
        orb_sd_unlock();
    }
    if (!ok) gal_cache_return(from, to);
    return ok;
}

/* `src` to `dst` through up/copy.tmp: open both under one hold, then one GAL_PIECE read and its
 * write per hold with the page's lease renewed before each (a copy is the page's own card work),
 * and the close, the clash stat and the rename that never replaces under the last. 0 copied;
 * EEXIST something stood at dst by commit time; ENOSPC the card filled (a short write is that,
 * whatever errno said); EIO anything else. The temp never outlives the call. */
static int gal_copy_file(const char *src, const char *dst, uint8_t *buf)
{
    char tmp[128];
    if (snprintf(tmp, sizeof tmp, "%s/copy.tmp", GAL_UPD()) >= (int)sizeof tmp)
        return EIO;
    orb_sd_lock();
    const int in = open(src, O_RDONLY);
    unlink(tmp);                                       /* a corpse an earlier copy left */
    errno = 0;
    const int out = in >= 0 ? open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644) : -1;
    const int oe = errno;
    if (in >= 0 && out < 0) close(in);
    orb_sd_unlock();
    if (in < 0) return EIO;
    if (out < 0) return oe == ENOSPC ? ENOSPC : EIO;
    int err = 0;
    for (;;) {
        orb_photo_page_card();
        orb_sd_lock();
        orb_sd_note_write();
        const ssize_t got = read(in, buf, GAL_PIECE);
        ssize_t w = 0;
        int we = 0;
        if (got > 0) {
            errno = 0;
            w = write(out, buf, (size_t)got);
            we = errno;
        }
        orb_sd_unlock();
        if (got == 0) break;
        if (got < 0) { err = EIO; break; }
        if (w != got) { err = (w < 0 && we != 0 && we != ENOSPC) ? EIO : ENOSPC; break; }
    }
    orb_sd_lock();
    close(in);
    if (close(out) != 0 && err == 0) err = EIO;
    struct stat st;
    if (err == 0 && stat(dst, &st) == 0) err = EEXIST;  /* a USB host or a race filed it first */
    if (err == 0 && rename(tmp, dst) != 0) err = EIO;
    if (err != 0) unlink(tmp);
    orb_sd_unlock();
    return err;
}

/* One rename of the route's own (a folder, a photo) — page card work, one hold, the write noted
 * first; answers 0 or the errno the card gave. And one unlink of a file the route made. */
static int gal_ab_mv(const char *from, const char *to)
{
    orb_photo_page_card();
    orb_sd_lock();
    orb_sd_note_write();
    const int e = rename(from, to) == 0 ? 0 : errno;
    orb_sd_unlock();
    return e;
}

static void gal_ab_rm(const char *path)
{
    orb_sd_lock();
    orb_sd_note_write();
    unlink(path);
    orb_sd_unlock();
}

/* The engine's refusal of a crops carry, in the words the card gate uses */
static esp_err_t gal_ab_crops_no(httpd_req_t *req, esp_err_t ce, size_t got)
{
    if (ce == ESP_ERR_TIMEOUT) return gal_refuse(req, "503 Service Unavailable", GAL_AB_BUSY, got);
    if (ce == ESP_ERR_INVALID_STATE)
        return gal_refuse(req, "503 Service Unavailable", "{\"error\":\"no card\",\"card\":\"none\"}",
                          got);
    return gal_refuse(req, "500 Internal Server Error",
                      "{\"error\":\"the card refused the write\"}", got);
}

static esp_err_t gal_ab_written(httpd_req_t *req, const char *body)
{
    return gal_err(req, "200 OK", body);
}

/* the index edit after the card moved: logged, never answered — the walk queued next re-reads
 * the card either way, and the worst it can then do is convert a photo again */
static void gal_ab_index(int op, const char *a, const char *b)
{
    const esp_err_t ie = orb_photo_index_edit(op, a, b);
    if (ie != ESP_OK) ESP_LOGW(TAG, "album edit %d (%s): index: %s", op, a, esp_err_to_name(ie));
    orb_photo_invalidate();
}

static esp_err_t gal_ab_create(httpd_req_t *req, const gal_album_body_t *b, size_t got)
{
    char canon[ORB_GAL_NAME_MAX];
    const int f = gal_dir_find(GAL_ORIG(), b->name, GAB_ANY, canon);
    if (f < 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the read\"}", got);
    if (f > 0 || gal_ab_same(b->name, gal_root_name()))      /* the root has the app's name already */
        return gal_ab_no(req, "409 Conflict", "album exists", got);
    if (orb_photo_album_count() >= (int32_t)ORB_GAL_ALBUM_MAX)
        return gal_ab_no(req, "507 Insufficient Storage", "album table full", got);
    char path[ORB_GAL_NAME_MAX + 48];
    if (!gal_ab_full(b->name, path, sizeof path))
        return gal_ab_no(req, "400 Bad Request", "bad name", got);
    orb_sd_lock();
    orb_sd_note_write();
    mkdir(GAL_ORIG(), 0777);                       /* a tree with no originals folder yet */
    const int me = mkdir(path, 0777) == 0 ? 0 : errno;
    orb_sd_unlock();
    if (me == EEXIST) return gal_ab_no(req, "409 Conflict", "album exists", got);
    if (me == ENOSPC) return gal_ab_no(req, "507 Insufficient Storage", "card full", got);
    if (me != 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the write\"}", got);
    gal_ab_index(GAL_EDIT_ALBUM_ADD, b->name, NULL);
    char body[160];
    snprintf(body, sizeof body, "{\"state\":\"created\",\"album\":\"%s\"}", b->name);
    return gal_ab_written(req, body);
}

static esp_err_t gal_ab_delete(httpd_req_t *req, const gal_album_body_t *b, size_t got)
{
    char canon[ORB_GAL_NAME_MAX], path[ORB_GAL_NAME_MAX + 48];
    const int f = gal_dir_find(GAL_ORIG(), b->name, GAB_DIR, canon);
    if (f < 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the read\"}", got);
    if (f == 0) return gal_ab_no(req, "404 Not Found", "no such album", got);
    if (!gal_ab_full(canon, path, sizeof path))
        return gal_ab_no(req, "400 Bad Request", "bad name", got);
    const int empty = gal_dir_empty(path);
    if (empty < 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the read\"}", got);
    if (empty == 0) return gal_ab_no(req, "409 Conflict", "album not empty", got);
    orb_sd_lock();
    orb_sd_note_write();
    const int re = rmdir(path) == 0 ? 0 : errno;
    orb_sd_unlock();
    if (re == ENOTEMPTY || re == EEXIST)               /* filed between the listing and now */
        return gal_ab_no(req, "409 Conflict", "album not empty", got);
    if (re != 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the write\"}", got);
    gal_ab_index(GAL_EDIT_ALBUM_DROP, canon, NULL);
    char body[160];
    snprintf(body, sizeof body, "{\"state\":\"deleted\",\"album\":\"%s\"}", canon);
    return gal_ab_written(req, body);
}

/* The album's rows from the served index: their old keys are the cache's truth, and the new
 * key of each is its new display path's. Every cache moves first, then the crops rows, then
 * the folder; a refusal at any step puts back what went before it. */
static esp_err_t gal_ab_rename(httpd_req_t *req, const gal_album_body_t *b, size_t got)
{
    char from[ORB_GAL_NAME_MAX], clash[ORB_GAL_NAME_MAX];
    const int f = gal_dir_find(GAL_ORIG(), b->from, GAB_DIR, from);
    if (f < 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the read\"}", got);
    if (f == 0) return gal_ab_no(req, "404 Not Found", "no such album", got);
    const int t = gal_dir_find(GAL_ORIG(), b->to, GAB_ANY, clash);
    if (t < 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the read\"}", got);
    if (t > 0 || gal_ab_same(b->to, gal_root_name()))
        return gal_ab_no(req, "409 Conflict", "album exists", got);
    char opath[ORB_GAL_NAME_MAX + 48], npath[ORB_GAL_NAME_MAX + 48];
    if (!gal_ab_full(from, opath, sizeof opath) || !gal_ab_full(b->to, npath, sizeof npath))
        return gal_ab_no(req, "400 Bad Request", "bad name", got);

    int count = 0, have = 0;
    orb_photo_row_t *own = gal_rows_snapshot(&count, &have);
    if (own == NULL)
        return gal_refuse(req, "503 Service Unavailable", "{\"error\":\"out of memory\"}", got);
    count = have;
    const size_t fl = strlen(from);
    int mine = 0;                                      /* the album's own, packed to the front */
    for (int i = 0; i < count; i++) {
        if (strncmp(own[i].name, from, fl) != 0 || own[i].name[fl] != '/') continue;
        char np[ORB_GAL_NAME_MAX];
        if (!gal_photo_path(b->to, own[i].name + fl + 1, np)) {
            heap_caps_free(own);                      /* a photo the new name could not hold */
            return gal_ab_no(req, "400 Bad Request", "bad name", got);
        }
        own[mine++] = own[i];
    }
    char nkey[ORB_GAL_KEY_HEX + 1], np[ORB_GAL_NAME_MAX];
    int went = 0;
    bool ok = true;
    for (; went < mine && ok; went++) {
        (void)orb_photo_quiesce(NULL, 0);              /* renew the hold: a big album outlasts 15 s */
        gal_photo_path(b->to, own[went].name + fl + 1, np);
        gal_key(np, own[went].size, nkey);
        if (!gal_cache_move(own[went].key, nkey)) ok = false;
    }
    esp_err_t ce = ESP_OK;
    int re = 0;
    if (ok) {
        ce = orb_photo_crops_carry(GAL_EDIT_ALBUM_RENAME, from, b->to, 2000);
        if (ce == ESP_OK) {
            re = gal_ab_mv(opath, npath);
            if (re != 0 && orb_photo_crops_carry(GAL_EDIT_ALBUM_RENAME, b->to, from, 2000) != ESP_OK)
                ESP_LOGW(TAG, "rename %s: the crops own stayed under %s", from, b->to);
        }
    }
    if (!ok || ce != ESP_OK || re != 0) {
        for (int i = 0; i < went; i++) {              /* every photo's cache goes home (the one
                                                         * that failed undid itself already: its
                                                         * second return finds nothing to move) */
            gal_photo_path(b->to, own[i].name + fl + 1, np);
            gal_key(np, own[i].size, nkey);
            gal_cache_return(own[i].key, nkey);
        }
        heap_caps_free(own);
        if (ce != ESP_OK) return gal_ab_crops_no(req, ce, got);
        if (re == EEXIST) return gal_ab_no(req, "409 Conflict", "album exists", got);
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the write\"}", got);
    }
    heap_caps_free(own);
    gal_ab_index(GAL_EDIT_ALBUM_RENAME, from, b->to);
    char body[224];
    snprintf(body, sizeof body,
             "{\"state\":\"renamed\",\"from\":\"%s\",\"to\":\"%s\",\"photos\":%d}", from, b->to,
             mine);
    return gal_ab_written(req, body);
}

/* An album named by the page: "" is the root; anything else must be a folder under Photos/,
 * answered in the card's spelling. 1 found, 0 no such album, -1 the card would not list. */
static int gal_ab_album(const char *want, char out[ORB_GAL_NAME_MAX])
{
    if (want[0] == '\0') { out[0] = '\0'; return 1; }
    return gal_dir_find(GAL_ORIG(), want, GAB_DIR, out);
}

/* photo-move and photo-copy: the shared half — both albums, the photo, the clash, the paths —
 * then the move (undo on failure) or the copy (the original stays, un-cached on failure). */
static esp_err_t gal_ab_photo(httpd_req_t *req, const gal_album_body_t *b, size_t got, bool copy)
{
    char from[ORB_GAL_NAME_MAX], to[ORB_GAL_NAME_MAX], name[ORB_GAL_NAME_MAX];
    const int fa = gal_ab_album(b->from, from), ta = gal_ab_album(b->to, to);
    if (fa < 0 || ta < 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the read\"}", got);
    if (fa == 0 || ta == 0) return gal_ab_no(req, "404 Not Found", "no such album", got);
    if (strcmp(from, to) == 0) return gal_ab_no(req, "409 Conflict", "same album", got);
    char fdir[ORB_GAL_NAME_MAX + 48], tdir[ORB_GAL_NAME_MAX + 48];
    snprintf(fdir, sizeof fdir, "%s%s%s", GAL_ORIG(), from[0] ? "/" : "", from);
    snprintf(tdir, sizeof tdir, "%s%s%s", GAL_ORIG(), to[0] ? "/" : "", to);
    const int pf = gal_dir_find(fdir, b->name, GAB_FILE, name);
    if (pf < 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the read\"}", got);
    if (pf == 0) return gal_ab_no(req, "404 Not Found", "no such photo", got);
    /* gal8 (owner, 2026-11-20): a name that fits the root may not fit `<album>/` — a 53-byte
     * name stopped a move into Timi as "bad name". It goes in under its stem cut to fit, the
     * extension kept, and a cut name that meets another takes " (2)", " (3)"…; a name that
     * fits as it is still answers 409 for a clash, as it always did. The answer says `as`. */
    char dleaf[ORB_GAL_NAME_MAX], clash[ORB_GAL_NAME_MAX];
    if (!gal_fit_leaf(to, name, 1, dleaf)) return gal_ab_no(req, "400 Bad Request", "bad name", got);
    const bool fitted = strcmp(dleaf, name) != 0;
    int pc = gal_dir_find(tdir, dleaf, GAB_ANY, clash);
    if (pc > 0 && !fitted) return gal_ab_no(req, "409 Conflict", "photo exists", got);
    for (int k = 2; pc > 0 && k < 100; k++) {
        if (!gal_fit_leaf(to, name, k, dleaf)) return gal_ab_no(req, "400 Bad Request", "bad name", got);
        pc = gal_dir_find(tdir, dleaf, GAB_ANY, clash);
    }
    if (pc < 0)
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the read\"}", got);
    if (pc > 0) return gal_ab_no(req, "409 Conflict", "photo exists", got);
    char sp[ORB_GAL_NAME_MAX], dp[ORB_GAL_NAME_MAX];
    char spath[ORB_GAL_NAME_MAX + 48], dpath[ORB_GAL_NAME_MAX + 48];
    if (!gal_photo_path(from, name, sp) || !gal_photo_path(to, dleaf, dp) ||
        !gal_ab_full(sp, spath, sizeof spath) || !gal_ab_full(dp, dpath, sizeof dpath))
        return gal_ab_no(req, "400 Bad Request", "bad name", got);   /* past the record's 55 */
    struct stat st;
    orb_sd_lock();
    const bool have = stat(spath, &st) == 0 && S_ISREG(st.st_mode);
    orb_sd_unlock();
    if (!have) return gal_ab_no(req, "404 Not Found", "no such photo", got);

    /* the old key is the row's when the row still speaks for these bytes, else the path's own */
    char okey[ORB_GAL_KEY_HEX + 1], nkey[ORB_GAL_KEY_HEX + 1];
    orb_photo_row_t row;
    if (orb_photo_row_by_name(sp, &row) && row.size == (uint32_t)st.st_size)
        memcpy(okey, row.key, sizeof okey);
    else
        gal_key(sp, (uint32_t)st.st_size, okey);
    gal_key(dp, (uint32_t)st.st_size, nkey);

    char body[320];                     /* names pass the name rule: no quote, no backslash */
    if (fitted)
        snprintf(body, sizeof body, "{\"state\":\"%s\",\"name\":\"%s\",\"from\":\"%s\",\"to\":\"%s\","
                 "\"as\":\"%s\"}", copy ? "copied" : "moved", name, from, to, dleaf);
    else
        snprintf(body, sizeof body, "{\"state\":\"%s\",\"name\":\"%s\",\"from\":\"%s\",\"to\":\"%s\"}",
                 copy ? "copied" : "moved", name, from, to);

    if (!copy) {
        if (!gal_cache_move(okey, nkey))
            return gal_refuse(req, "500 Internal Server Error",
                              "{\"error\":\"the card refused the write\"}", got);
        const esp_err_t ce = orb_photo_crops_carry(GAL_EDIT_MOVE, sp, dp, 2000);
        if (ce != ESP_OK) {
            gal_cache_return(okey, nkey);
            return gal_ab_crops_no(req, ce, got);
        }
        const int re = gal_ab_mv(spath, dpath);
        if (re != 0) {
            if (orb_photo_crops_carry(GAL_EDIT_MOVE, dp, sp, 2000) != ESP_OK)
                ESP_LOGW(TAG, "move %s: its crops row stayed under %s", sp, dp);
            gal_cache_return(okey, nkey);
            if (re == EEXIST) return gal_ab_no(req, "409 Conflict", "photo exists", got);
            return gal_refuse(req, "500 Internal Server Error",
                              "{\"error\":\"the card refused the write\"}", got);
        }
        gal_ab_index(GAL_EDIT_MOVE, sp, dp);
        return gal_ab_written(req, body);
    }

    /* the copy: room first — the original, every cache file it has, and the gallery's floor */
    uint64_t need = (uint64_t)st.st_size + ORB_GAL_FREE_MIN;
    for (int i = 0; i < 5; i++) {
        char cp[96];
        struct stat cs;
        if (!orb_photo_cache_path(gal_rslug(), okey, GAL_KEY_EXT[i], cp, sizeof cp)) continue;
        orb_sd_lock();
        if (stat(cp, &cs) == 0 && S_ISREG(cs.st_mode)) need += (uint64_t)cs.st_size;
        orb_sd_unlock();
    }
    uint64_t freeb = 0;
    orb_sd_space(NULL, &freeb);
    if (freeb < need) return gal_ab_no(req, "507 Insufficient Storage", "card full", got);
    uint8_t *buf = heap_caps_malloc(GAL_PIECE, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (buf == NULL)
        return gal_refuse(req, "503 Service Unavailable", "{\"error\":\"out of memory\"}", got);
    orb_photo_ensure_dirs(gal_rslug());                            /* up/, where the temp lives */
    const int cpe = gal_copy_file(spath, dpath, buf);
    if (cpe != 0) {
        heap_caps_free(buf);
        if (cpe == EEXIST) return gal_ab_no(req, "409 Conflict", "photo exists", got);
        if (cpe == ENOSPC) return gal_ab_no(req, "507 Insufficient Storage", "card full", got);
        return gal_refuse(req, "500 Internal Server Error",
                          "{\"error\":\"the card refused the write\"}", got);
    }
    const esp_err_t ce = orb_photo_crops_carry(GAL_EDIT_COPY, sp, dp, 2000);
    if (ce != ESP_OK) {                                 /* no crop for it: the copy goes too */
        heap_caps_free(buf);
        gal_ab_rm(dpath);
        return gal_ab_crops_no(req, ce, got);
    }
    bool cached = true;
    for (int i = 0; i < 5 && cached; i++) {
        char cs[96], cd[96];
        struct stat cst;
        if (!orb_photo_cache_path(gal_rslug(), okey, GAL_KEY_EXT[i], cs, sizeof cs) ||
            !orb_photo_cache_path(gal_rslug(), nkey, GAL_KEY_EXT[i], cd, sizeof cd)) { cached = false; break; }
        orb_sd_lock();
        const bool hv = stat(cs, &cst) == 0 && S_ISREG(cst.st_mode);
        if (hv) unlink(cd);                             /* a stale file nothing owns */
        orb_sd_unlock();
        if (hv && gal_copy_file(cs, cd, buf) != 0) cached = false;
    }
    heap_caps_free(buf);
    if (!cached) {                                      /* the un-cache: the pass converts it */
        for (int i = 0; i < 5; i++) {
            char cd[96];
            if (orb_photo_cache_path(gal_rslug(), nkey, GAL_KEY_EXT[i], cd, sizeof cd)) gal_ab_rm(cd);
        }
    }
    gal_ab_index(cached ? GAL_EDIT_COPY : GAL_EDIT_COPY_BARE, sp, dp);
    return gal_ab_written(req, body);
}

/* The members each route takes, by route, and the parse-to-answer path every route shares: the
 * body (gal_album_body: 400 for any shape it refuses), the names (400), the card gate (503), the
 * hold on every pass (503 while one will not let go), and the route's own work. */
static const unsigned GAB_WANT[5] = {
    1u << GAL_AB_NAME,                                       /* album-create {"name"} */
    (1u << GAL_AB_FROM) | (1u << GAL_AB_TO),                 /* album-rename {"from","to"} */
    1u << GAL_AB_NAME,                                       /* album-delete {"name"} */
    (1u << GAL_AB_NAME) | (1u << GAL_AB_FROM) | (1u << GAL_AB_TO),   /* photo-move */
    (1u << GAL_AB_NAME) | (1u << GAL_AB_FROM) | (1u << GAL_AB_TO),   /* photo-copy */
};

static esp_err_t gal_ab_body(httpd_req_t *req, int route)
{
    const size_t clen = req->content_len;
    const bool te = httpd_req_get_hdr_value_len(req, "Transfer-Encoding") > 0;
    const gal_body_t bg = gal_body_gate(clen, te, GAL_ALBUM_BODY_MAX);
    if (bg == GAL_BODY_CHUNKED || bg == GAL_BODY_NO_LENGTH)
        return gal_refuse(req, "411 Length Required",
                          "{\"error\":\"a body needs a Content-Length; chunked bodies are refused\"}", 0);
    if (bg == GAL_BODY_TOO_LARGE)
        return gal_refuse(req, "413 Payload Too Large", "{\"error\":\"too large\",\"max\":512}", 0);
    char *buf = gal_body_buf(req);
    if (buf == NULL) return ESP_OK;
    if (!gal_read_body(req, buf, clen)) {
        heap_caps_free(buf);
        return gal_ab_no(req, "400 Bad Request", "bad request", 0);
    }
    gal_album_body_t b;
    const gal_ab_t pr = gal_album_body(buf, clen, GAB_WANT[route], &b);
    heap_caps_free(buf);
    if (pr != GAL_AB_OK) return gal_ab_no(req, "400 Bad Request", "bad request", clen);

    if (route == GAB_CREATE || route == GAB_DELETE) {
        if (b.name[0] == '\0') return gal_ab_no(req, "400 Bad Request", "root album", clen);
        if (!gal_photo_name_ok(b.name)) return gal_ab_no(req, "400 Bad Request", "bad name", clen);
    } else if (route == GAB_RENAME) {
        if (b.from[0] == '\0' || b.to[0] == '\0')
            return gal_ab_no(req, "400 Bad Request", "root album", clen);
        if (!gal_photo_name_ok(b.from) || !gal_photo_name_ok(b.to))
            return gal_ab_no(req, "400 Bad Request", "bad name", clen);
    } else {
        if (!gal_photo_name_ok(b.name) ||
            (b.from[0] != '\0' && !gal_photo_name_ok(b.from)) ||
            (b.to[0] != '\0' && !gal_photo_name_ok(b.to)))
            return gal_ab_no(req, "400 Bad Request", "bad name", clen);
        if (gal_ab_same(b.from, b.to)) return gal_ab_no(req, "409 Conflict", "same album", clen);
    }

    if (!gal_card_gate(req)) return gal_after();
    if (orb_photo_quiesce(NULL, GAL_AB_HUSH_MS) == ESP_ERR_TIMEOUT) {
        orb_photo_resume();
        return gal_refuse(req, "503 Service Unavailable", GAL_AB_BUSY, clen);
    }
    esp_err_t out;
    switch (route) {
        case GAB_CREATE: out = gal_ab_create(req, &b, clen); break;
        case GAB_RENAME: out = gal_ab_rename(req, &b, clen); break;
        case GAB_DELETE: out = gal_ab_delete(req, &b, clen); break;
        case GAB_MOVE:   out = gal_ab_photo(req, &b, clen, false); break;
        default:         out = gal_ab_photo(req, &b, clen, true); break;
    }
    orb_photo_resume();
    return out;
}

/* The USB lock-out (usb-write-lock, revised): an album route is one declared write for the whole
 * request — begin on the way in, end on the one way out, every exit of the body covered by
 * construction, exactly as `add` holds its upload. A refused begin is the card copying, or a boot
 * that woke as the card reader: the busy answer the gate already gives. */
static esp_err_t gal_ab_route(httpd_req_t *req, int route)
{
    if (!orb_sd_write_begin()) {
        gal_refuse(req, "503 Service Unavailable", GAL_AB_BUSY, 0);
        return gal_after();
    }
    const esp_err_t r = gal_ab_body(req, route);
    orb_sd_write_end();
    return r;
}

/* the five doors: the seam first, as every handler here (§8), then the one shared path */
static esp_err_t h_gal_album_create(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    return gal_ab_route(req, GAB_CREATE);
}

static esp_err_t h_gal_album_rename(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    return gal_ab_route(req, GAB_RENAME);
}

static esp_err_t h_gal_album_delete(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    return gal_ab_route(req, GAB_DELETE);
}

static esp_err_t h_gal_photo_move(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    return gal_ab_route(req, GAB_MOVE);
}

static esp_err_t h_gal_photo_copy(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_refuse(req, "403 Forbidden", "{\"error\":\"not allowed\"}", 0);
    return gal_ab_route(req, GAB_COPY);
}

/* The table, in the design's order, one line per route, with the path the page's own slug
 * prefix leaves standing (gal5-design §3.4). The registry — not httpd — holds these: the
 * gate runs before every handler, and host_tz_test.py counts no httpd slot for any of them.
 * gal7-4 adds the next two: state answers what the slideshow is doing, and settings is what
 * the owner wants it to do — both the OS's own rows, gated as the eight beside them are.
 * gal8-3 adds the last five: the albums, managed from the page. */
/* §71: each route through its window (gal_routed): claim, handler, unclaim. */
#define GAL_ROUTED(h) static esp_err_t h##_r(httpd_req_t *req) { return gal_routed(req, h); }
GAL_ROUTED(h_gal_list)
GAL_ROUTED(h_gal_preview)
GAL_ROUTED(h_gal_thumb)
GAL_ROUTED(h_gal_thumbs)
GAL_ROUTED(h_gal_cropjpg)
GAL_ROUTED(h_gal_orig)
GAL_ROUTED(h_gal_add)
GAL_ROUTED(h_gal_crop)
GAL_ROUTED(h_gal_delete)
GAL_ROUTED(h_gal_delete_all)
GAL_ROUTED(h_gal_state)
GAL_ROUTED(h_gal_settings)
GAL_ROUTED(h_gal_album_create)
GAL_ROUTED(h_gal_album_rename)
GAL_ROUTED(h_gal_album_delete)
GAL_ROUTED(h_gal_photo_move)
GAL_ROUTED(h_gal_photo_copy)

static const orb_page_route_t s_routes[] = {
    { "list",       HTTP_GET,  h_gal_list_r },
    { "preview",    HTTP_GET,  h_gal_preview_r },
    { "thumb",      HTTP_GET,  h_gal_thumb_r },
    { "thumbs",     HTTP_GET,  h_gal_thumbs_r },
    { "cropjpg",    HTTP_GET,  h_gal_cropjpg_r },
    { "orig",       HTTP_GET,  h_gal_orig_r },
    { "add",        HTTP_POST, h_gal_add_r },
    { "crop",       HTTP_POST, h_gal_crop_r },
    { "delete",     HTTP_POST, h_gal_delete_r },
    { "delete-all", HTTP_POST, h_gal_delete_all_r },
    { "state",      HTTP_GET,  h_gal_state_r },
    { "settings",   HTTP_POST, h_gal_settings_r },
    { "album-create", HTTP_POST, h_gal_album_create_r },
    { "album-rename", HTTP_POST, h_gal_album_rename_r },
    { "album-delete", HTTP_POST, h_gal_album_delete_r },
    { "photo-move",   HTTP_POST, h_gal_photo_move_r },
    { "photo-copy",   HTTP_POST, h_gal_photo_copy_r },
};

#endif /* CONFIG_ORB_SD_ENABLE */

esp_err_t orb_photo_http_init(void)
{
#if CONFIG_ORB_SD_ENABLE
    /* §71.4: the photo routes, for every installed app holding the photos permission, under
     * its own slug; an app without it has none of them. */
    const esp_err_t rc = orb_page_routes_add_cap(CAP_PHOTOS, s_routes,
                                                 sizeof s_routes / sizeof s_routes[0]);
    if (rc != ESP_OK)
        ESP_LOGE(TAG, "photo routes add: %s", esp_err_to_name(rc));
    return rc;
#else
    return ESP_OK;                       /* a build without the card has no gallery to serve */
#endif
}
