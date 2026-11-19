/* orb_photo_http.c — the gallery's eight routes (gal3 design §6).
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

#include "orb_jobs.h"          /* the write-work gate the design shares with the theme routes */
#include "orb_photo.h"
#include "orb_photo_req.h"
#include "orb_sd.h"
#include "orb_theme.h"         /* orb_theme_upload_busy: the same gate, the same reason */

static const char *TAG = "galhttp";

/* One 32 KB piece per hold, per the design's streaming rule. */
#define GAL_PIECE 32768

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

/* §6's first step after the seam: the raw query into the static buffer, refused whole when
 * it will not fit. NULL when the 414 has been sent: a truncated query would parse as some
 * other request, so a value the buffer cannot hold is an error, not a shorter name. httpd's
 * own HTTPD_MAX_URI_LEN gate usually answers first, before a handler runs; this is the guard
 * that keeps the promise if a buffer or the config moves. */
static const char *gal_query(httpd_req_t *req)
{
    if (httpd_req_get_url_query_str(req, gal_q, sizeof gal_q) != ESP_OK) {
        gal_err(req, "414 Request-URI Too Long", "{\"error\":\"the query is too long\"}");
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
    gal_err(req, "400 Bad Request", body);
    return false;
}

/* The card gate (§6), in its order and before any lock: the 503 carries the field that tells
 * the page which case it is, and the write work holds the card too. */
static bool gal_card_gate(httpd_req_t *req)
{
    if (orb_sd_usb_owned()) {
        gal_err(req, "503 Service Unavailable",
                "{\"error\":\"the card is with the computer\",\"card\":\"usb\"}");
        return false;
    }
    if (orb_sd_ensure_mounted() != ESP_OK || !orb_sd_mounted()) {
        gal_err(req, "503 Service Unavailable", "{\"error\":\"no card\",\"card\":\"none\"}");
        return false;
    }
    if (orb_jobs_busy() || orb_theme_upload_busy()) {
        gal_err(req, "503 Service Unavailable",
                "{\"error\":\"the card is busy\",\"retry\":\"later\"}");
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
    if (query == NULL) return ESP_OK;          /* list takes no parameters; 414 is still §6 */
    if (!gal_card_gate(req)) return ESP_OK;    /* the list reads crops.json: it is a card reader */

    /* The served index, whole: one PSRAM allocation of the cap's size, a memcpy under the
     * worker's mutex, never a card read (orb_photo.h). The worker may hold more rows than the
     * cap fits: count says what it holds, and min(count, cap) says what stands below. */
    orb_photo_row_t *rows = heap_caps_malloc(ORB_GAL_MAX_FILES * sizeof *rows,
                                             MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (rows == NULL)
        return gal_err(req, "503 Service Unavailable", "{\"error\":\"out of memory\"}");
    const int count = orb_photo_rows(rows, ORB_GAL_MAX_FILES);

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
    for (int i = 0; out == ESP_OK && i < count && i < ORB_GAL_MAX_FILES; i++) {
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
        orb_sd_lock();
        const ssize_t got = read(fd, buf, GAL_PIECE);
        orb_sd_unlock();
        if (got == 0) break;                     /* the card says EOF; the size lied: end here */
        if (got < 0) { read_fail = true; break; }
        if (!sent_any) {                         /* the image headers fly with the first chunk,
                                                  * so a 500 before it carries none of them */
            httpd_resp_set_type(req, ctype);
            httpd_resp_set_hdr(req, "Cache-Control", "no-store");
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
 * cache file under that key is streamed whole. */
static esp_err_t gal_serve_cached(httpd_req_t *req, const char *name, const char *ext,
                                  const char *missing_body)
{
    char orig[ORB_GAL_NAME_MAX + 48];            /* the Photos path is spelled by G1, never here */
    if (snprintf(orig, sizeof orig, "%s/%s", orb_photo_photos_dir(), name) < 0)
        return gal_err(req, "400 Bad Request", "{\"error\":\"not a photo name\"}");
    struct stat st;
    orb_sd_lock();
    const bool have = stat(orig, &st) == 0 && S_ISREG(st.st_mode);
    orb_sd_unlock();
    if (!have) return gal_err(req, "404 Not Found", "{\"error\":\"no photo by that name\"}");

    char key[ORB_GAL_KEY_HEX + 1];
    gal_key(name, (uint32_t)st.st_size, key);
    char cache[64];
    if (!orb_photo_cache_path(key, ext, cache, sizeof cache))
        return gal_err(req, "404 Not Found", "{\"error\":\"no photo by that name\"}");
    return gal_stream_file(req, cache, "image/jpeg", "404 Not Found", missing_body);
}

static esp_err_t h_gal_preview(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return ESP_OK;
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return ESP_OK;
    if (!gal_card_gate(req)) return ESP_OK;
    return gal_serve_cached(req, name, ".jpg", "{\"error\":\"no preview for that photo yet\"}");
}

static esp_err_t h_gal_cropjpg(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return ESP_OK;
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return ESP_OK;
    if (!gal_card_gate(req)) return ESP_OK;
    return gal_serve_cached(req, name, ".crop.jpg",
                            "{\"error\":\"no crop image for that photo yet\"}");
}

/* (a): the original itself, typed by its name's extension (§6) — a file the page uploaded
 * whole comes as the bytes it is, and nosniff is what tells the browser to believe that. */
static esp_err_t h_gal_orig(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return ESP_OK;
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return ESP_OK;
    if (!gal_card_gate(req)) return ESP_OK;

    char path[ORB_GAL_NAME_MAX + 48];
    if (snprintf(path, sizeof path, "%s/%s", orb_photo_photos_dir(), name) < 0)
        return gal_err(req, "400 Bad Request", "{\"error\":\"not a photo name\"}");
    const size_t l = strlen(name);
    const bool jpeg = (l > 4 && strcasecmp(name + l - 4, ".jpg") == 0)
                   || (l > 5 && strcasecmp(name + l - 5, ".jpeg") == 0);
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
    close(fd);
    struct stat s;
    if (fresh && stat(target, &s) == 0 && S_ISREG(s.st_mode)) {
        unlink(temp);                                   /* the host won the race; drop ours */
        *clash = true;
    } else {
        if (!fresh) unlink(target);
        if (rename(temp, target) != 0) { unlink(temp); out = ESP_FAIL; }
    }
    orb_sd_unlock();
    return out;
}

/* (b): POST add?name=&part=orig|preview|crop. §7's nine steps. The body streams from the
 * network into one PSRAM piece and out to one temp file in up/, and only the last byte earns
 * the rename: the commit stats the target again first (a USB/MTP host may have filed the name
 * meanwhile), and preview/crop unlink before renaming because FAT's rename does not replace.
 * The card lock is never held across a recv, a send or the head's check. */
static esp_err_t h_gal_add(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return ESP_OK;

    /* §7.1 the name (judged again as an upload name), then the part. */
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return ESP_OK;
    if (!gal_upload_name_ok(name))
        return gal_err(req, "400 Bad Request",
                       "{\"error\":\"an upload name ends .jpg or .jpeg and holds no .tmp\"}");
    const gal_part_t part = gal_q_part(query);
    if (part == GAL_PART_NONE)
        return gal_err(req, "400 Bad Request",
                       "{\"error\":\"part must be orig, preview or crop\"}");

    /* §7.2 the body gate, before a byte is read: chunked or a length of 0 is 411; over the
     * part's cap is 413 carrying that cap as the number. */
    const size_t cap = gal_part_cap(part);
    const size_t clen = req->content_len;
    const bool te = httpd_req_get_hdr_value_len(req, "Transfer-Encoding") > 0;
    const gal_body_t bg = gal_body_gate(clen, te, cap);
    if (bg == GAL_BODY_CHUNKED || bg == GAL_BODY_NO_LENGTH)
        return gal_err(req, "411 Length Required",
                       "{\"error\":\"a body needs a Content-Length; chunked bodies are refused\"}");
    if (bg == GAL_BODY_TOO_LARGE) {
        char b[64];
        snprintf(b, sizeof b, "{\"error\":\"too large\",\"max\":%u}", (unsigned)cap);
        return gal_err(req, "413 Payload Too Large", b);
    }

    /* §7.3 the card gate, and only now any card work. */
    if (!gal_card_gate(req)) return ESP_OK;

    /* §7.4 the existence rule and the key: orig may not stand already; preview/crop need the
     * original to be there, and their target key is the original's current size. */
    char orig_path[ORB_GAL_NAME_MAX + 48];
    if (snprintf(orig_path, sizeof orig_path, "%s/%s", orb_photo_photos_dir(), name) < 0)
        return gal_err(req, "400 Bad Request", "{\"error\":\"not a photo name\"}");
    char key[ORB_GAL_KEY_HEX + 1] = "";
    struct stat st;
    orb_sd_lock();
    const bool have = (stat(orig_path, &st) == 0 && S_ISREG(st.st_mode));
    orb_sd_unlock();
    if (part == GAL_PART_ORIG) {
        if (have)
            return gal_err(req, "409 Conflict",
                           "{\"error\":\"a photo by that name is already on the card\"}");
        gal_key(name, (uint32_t)clen, key);
    } else {
        if (!have)
            return gal_err(req, "404 Not Found",
                           "{\"error\":\"no photo by that name: send part=orig first\"}");
        gal_key(name, (uint32_t)st.st_size, key);
    }

    /* §7.5 room: the free bytes must cover the body plus the worker's 8 MiB floor. */
    uint64_t freeb = 0;
    orb_sd_space(NULL, &freeb);
    if (freeb < clen + (8ull << 20))
        return gal_err(req, "507 Insufficient Storage",
                       "{\"error\":\"the card has no room for that\"}");

    /* §7.6 the temp: make up/ with its parents, then in one hold clear any stale corpse and
     * open fresh. The name is fixed per part (§2): one upload runs at a time. */
    orb_photo_ensure_dirs();
    char temp[128];
    if (snprintf(temp, sizeof temp, "%s/%s.tmp", orb_photo_up_dir(), gal_part_word(part)) < 0)
        return gal_err(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}");
    orb_sd_lock();
    unlink(temp);
    const int fd = open(temp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    orb_sd_unlock();
    if (fd < 0) {
        /* §8: a card that is full says so at the open, and that is 507, not 500. */
        if (errno == ENOSPC)
            return gal_err(req, "507 Insufficient Storage",
                           "{\"error\":\"the card has no room for that\"}");
        return gal_err(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}");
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
            orb_sd_lock();
            orb_sd_note_write();                        /* the worker's idle gate stands aside */
            const ssize_t w = write(fd, buf, fill);
            orb_sd_unlock();
            if (w != (ssize_t)fill) { aerrno = errno; aborted = 3; break; }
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
            return gal_err(req, "400 Bad Request", "{\"error\":\"upload aborted by client\"}");
        if (aborted == 2)
            return gal_err(req, "415 Unsupported Media Type", "{\"error\":\"not a JPEG\"}");
        if (aerrno == ENOSPC)
            return gal_err(req, "507 Insufficient Storage", "{\"error\":\"the card filled up\"}");
        return gal_err(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}");
    }
    heap_caps_free(buf);

    /* §7.8 commit, in one hold. orig: re-stat (a USB host may have raced a file in), then
     * rename; preview/crop: unlink the target, then rename (FAT's rename never replaces). */
    char target[ORB_GAL_NAME_MAX + 64];
    if (part == GAL_PART_ORIG) {
        snprintf(target, sizeof target, "%s", orig_path);
    } else if (!orb_photo_cache_path(key, (part == GAL_PART_PREVIEW) ? ".jpg" : ".crop.jpg",
                                     target, sizeof target)) {
        gal_abort(fd, temp);
        return gal_err(req, "404 Not Found", "{\"error\":\"no photo by that name\"}");
    }
    bool clash = false;
    const esp_err_t out = gal_commit(fd, temp, target, part == GAL_PART_ORIG, &clash);
    if (clash)
        return gal_err(req, "409 Conflict",
                       "{\"error\":\"a photo by that name is already on the card\"}");
    if (out != ESP_OK)
        return gal_err(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}");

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
        return gal_err(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}");
    return gal_err(req, "200 OK", body);
}

/* (f): POST crop?name= with a strict JSON body. §7's crop order: the body gate at 256, the
 * whole body into the PSRAM block, gal_crop_body, then the card gate, the size identity, the
 * save, and only after a saved row the queue of (b). */
static esp_err_t h_gal_crop(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return ESP_OK;
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return ESP_OK;

    const size_t clen = req->content_len;
    const bool te = httpd_req_get_hdr_value_len(req, "Transfer-Encoding") > 0;
    const gal_body_t bg = gal_body_gate(clen, te, GAL_CROP_BODY_MAX);
    if (bg == GAL_BODY_CHUNKED || bg == GAL_BODY_NO_LENGTH)
        return gal_err(req, "411 Length Required",
                       "{\"error\":\"a body needs a Content-Length; chunked bodies are refused\"}");
    if (bg == GAL_BODY_TOO_LARGE)
        return gal_err(req, "413 Payload Too Large", "{\"error\":\"too large\",\"max\":256}");

    char *buf = gal_body_buf(req);
    if (buf == NULL) return ESP_OK;
    if (!gal_read_body(req, buf, clen)) {
        heap_caps_free(buf);
        return gal_err(req, "400 Bad Request", "{\"error\":\"upload aborted by client\"}");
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
        return gal_err(req, "400 Bad Request", b);
    }

    if (!gal_card_gate(req)) return ESP_OK;

    char path[ORB_GAL_NAME_MAX + 48];
    if (snprintf(path, sizeof path, "%s/%s", orb_photo_photos_dir(), name) < 0)
        return gal_err(req, "400 Bad Request", "{\"error\":\"not a photo name\"}");
    struct stat st;
    orb_sd_lock();
    const bool have = (stat(path, &st) == 0 && S_ISREG(st.st_mode));
    orb_sd_unlock();
    if (!have) return gal_err(req, "404 Not Found", "{\"error\":\"no photo by that name\"}");
    if (crop.size != (uint32_t)st.st_size)
        return gal_err(req, "409 Conflict", "{\"error\":\"the photo changed: reload the list\"}");

    const esp_err_t se = orb_photo_crop_save(name, (cb == GAL_CB_AUTO) ? NULL : &crop, 2000);
    if (se != ESP_OK) {
        if (se == ESP_ERR_INVALID_SIZE)
            return gal_err(req, "507 Insufficient Storage", "{\"error\":\"crops.json is full\"}");
        if (se == ESP_ERR_TIMEOUT)
            return gal_err(req, "503 Service Unavailable",
                           "{\"error\":\"the card is busy\",\"retry\":\"later\"}");
        if (se == ESP_ERR_INVALID_STATE)
            return gal_err(req, "503 Service Unavailable",
                           "{\"error\":\"no card\",\"card\":\"none\"}");
        if (se == ESP_ERR_NO_MEM)
            return gal_err(req, "503 Service Unavailable", "{\"error\":\"out of memory\"}");
        return gal_err(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}");
    }
    const bool queued = (orb_photo_request(name) == ESP_OK);

    char esc[4 * ORB_GAL_NAME_MAX];
    gal_json_esc(name, esc, sizeof esc);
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
        return gal_err(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}");
    return gal_err(req, "200 OK", body);
}

/* The four cache files of one key, unlinked one hold each; answers how many actually went. */
static int gal_unlink_key(const char *key)
{
    static const char *const ext[4] = { ".disc", ".th", ".jpg", ".crop.jpg" };
    int gone = 0;
    for (int i = 0; i < 4; i++) {
        char path[96];
        if (!orb_photo_cache_path(key, ext[i], path, sizeof path)) continue;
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
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    const char *query = gal_query(req);
    if (query == NULL) return ESP_OK;
    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return ESP_OK;
    if (!gal_card_gate(req)) return ESP_OK;

    char path[ORB_GAL_NAME_MAX + 48];
    if (snprintf(path, sizeof path, "%s/%s", orb_photo_photos_dir(), name) < 0)
        return gal_err(req, "400 Bad Request", "{\"error\":\"not a photo name\"}");
    struct stat st;
    orb_sd_lock();
    const bool have = (stat(path, &st) == 0);
    orb_sd_unlock();
    if (!have) {                                            /* a stale row may stand: refresh it */
        orb_photo_invalidate();
        return gal_err(req, "404 Not Found", "{\"error\":\"no photo by that name\"}");
    }

    if (orb_photo_quiesce(name, 3000) == ESP_ERR_TIMEOUT) {
        orb_photo_resume();
        return gal_err(req, "503 Service Unavailable",
                       "{\"error\":\"the gallery is busy with that photo\",\"retry\":\"later\"}");
    }

    char key[ORB_GAL_KEY_HEX + 1];
    gal_key(name, (uint32_t)st.st_size, key);

    int files = 0;
    orb_sd_lock();
    if (unlink(path) == 0) files++;
    orb_sd_unlock();
    files += gal_unlink_key(key);

    orb_photo_row_t row;
    if (orb_photo_row_by_name(name, &row) && strcmp(row.key, key) != 0)
        files += gal_unlink_key(row.key);

    const esp_err_t ce = orb_photo_crop_save(name, NULL, 2000);
    if (ce != ESP_OK)                                 /* logged, not answered: the row goes anyway */
        ESP_LOGW(TAG, "crop row for %s stayed: %s", name, esp_err_to_name(ce));
    orb_photo_invalidate();
    orb_photo_resume();

    char esc[4 * ORB_GAL_NAME_MAX];
    gal_json_esc(name, esc, sizeof esc);
    char body[160];
    const int n = snprintf(body, sizeof body,
                           "{\"state\":\"deleted\",\"name\":\"%s\",\"files\":%d}", esc, files);
    if (n <= 0 || n >= (int)sizeof body)
        return gal_err(req, "500 Internal Server Error",
                       "{\"error\":\"the card refused the write\"}");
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
 * Photos/ whose name the rule accepts, then every regular file in cache/, then in up/, under
 * one hold per stat+unlink; the readdir pass holds the card for one batch and no more (the
 * DIR rides across holds). Past the 4 s budget it stops on "more" without resuming — the page
 * calls again while the hold still lapses inside its 15 s window. A missing folder is empty. */
static esp_err_t h_gal_delete_all(httpd_req_t *req)
{
    if (!gal_http_allowed(req))
        return gal_err(req, "403 Forbidden", "{\"error\":\"not allowed\"}");
    if (gal_query(req) == NULL) return ESP_OK;              /* no parameters, but §6's 414 stands */
    if (!gal_card_gate(req)) return ESP_OK;

    if (orb_photo_quiesce(NULL, 5000) == ESP_ERR_TIMEOUT) {
        orb_photo_resume();
        return gal_err(req, "503 Service Unavailable",
                       "{\"error\":\"the gallery is busy with that photo\",\"retry\":\"later\"}");
    }
    const int64_t deadline = esp_timer_get_time() + 4000000;

    const char *dirs[3];
    dirs[0] = orb_photo_photos_dir();
    dirs[1] = orb_photo_cache_dir();
    dirs[2] = orb_photo_up_dir();
    int photos = 0, cache = 0, kept = 0, did = 0;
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
                if (did && esp_timer_get_time() >= deadline) { more = true; break; }
                char p[ORB_GAL_NAME_MAX + 64];
                if (snprintf(p, sizeof p, "%s/%s", dirs[di], gal_batch[i]) < 0) continue;
                bool keep = false;                          /* left in Photos/ and counted kept */
                bool went = false;
                orb_sd_lock();
                struct stat s;
                const bool reg = (stat(p, &s) == 0 && S_ISREG(s.st_mode));
                const bool ok = (di != 0) || gal_photo_name_ok(gal_batch[i]);
                if (reg && ok) { if (unlink(p) == 0) went = true; } else { keep = true; }
                orb_sd_unlock();
                if (went) { did++; if (di == 0) photos++; else if (di == 1) cache++; }
                else if (keep && di == 0) kept++;
            }
            if (drained) break;
        }
        orb_sd_lock();
        closedir(d);
        orb_sd_unlock();
    }

    char body[128];
    if (more) {
        snprintf(body, sizeof body, "{\"state\":\"more\",\"photos\":%d,\"cache\":%d,\"kept\":%d}",
                 photos, cache, kept);
        return gal_err(req, "200 OK", body);                /* no resume, no invalidate: call again */
    }
    orb_photo_invalidate();
    orb_photo_resume();
    snprintf(body, sizeof body, "{\"state\":\"deleted\",\"photos\":%d,\"cache\":%d,\"kept\":%d}",
             photos, cache, kept);
    return gal_err(req, "200 OK", body);
}

/* The table, in the design's order, one line per route: host_tz_test.py counts these lines
 * against cfg.max_uri_handlers together with orb_net.c's own table. */
static const httpd_uri_t gal_uris[] = {
    { .uri = "/api/v1/apps/gallery/list",       .method = HTTP_GET,  .handler = h_gal_list },
    { .uri = "/api/v1/apps/gallery/preview",    .method = HTTP_GET,  .handler = h_gal_preview },
    { .uri = "/api/v1/apps/gallery/cropjpg",    .method = HTTP_GET,  .handler = h_gal_cropjpg },
    { .uri = "/api/v1/apps/gallery/orig",       .method = HTTP_GET,  .handler = h_gal_orig },
    { .uri = "/api/v1/apps/gallery/add",        .method = HTTP_POST, .handler = h_gal_add },
    { .uri = "/api/v1/apps/gallery/crop",       .method = HTTP_POST, .handler = h_gal_crop },
    { .uri = "/api/v1/apps/gallery/delete",     .method = HTTP_POST, .handler = h_gal_delete },
    { .uri = "/api/v1/apps/gallery/delete-all", .method = HTTP_POST, .handler = h_gal_delete_all },
};

#endif /* CONFIG_ORB_SD_ENABLE */

esp_err_t orb_photo_http_register(httpd_handle_t server)
{
#if CONFIG_ORB_SD_ENABLE
    esp_err_t rc = ESP_OK;
    for (size_t i = 0; i < sizeof gal_uris / sizeof gal_uris[0]; i++) {
        const esp_err_t re = httpd_register_uri_handler(server, &gal_uris[i]);
        if (re != ESP_OK) {
            ESP_LOGE(TAG, "uri %s: %s (raise max_uri_handlers)",
                     gal_uris[i].uri, esp_err_to_name(re));
            if (rc == ESP_OK) rc = re;
        }
    }
    return rc;
#else
    (void)server;
    return ESP_OK;                       /* a build without the card has no gallery to serve */
#endif
}
