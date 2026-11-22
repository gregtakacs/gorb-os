/* orb_page_os.h — the facts orb_page.c takes from the OS, in one seam
 * (gal5-design §3.1, §3.3). The page server decides everything it can without them; what
 * it cannot decide alone — is the app installed, may the card be read, one piece of the
 * region, random, PSRAM, a torn-stream socket — is asked here and nowhere else.
 * tools/host_page_test.py compiles a fake of THIS header's contract instead of the device
 * file, which is how every refusal of §3.6 gets driven request by request on the host;
 * the device answers live in main/page/orb_page_os.c.
 *
 * Nothing here is page policy: each function is a thin, total answer to one OS question.
 * A page rule that lives on this side of the seam is a page rule the suite cannot drive. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "esp_http_server.h"
#include "orb_page_rules.h"     /* ORB_PAGE_SLUG_MAX */

#ifdef __cplusplus
extern "C" {
#endif

/* The installed-row answer (§3.3 step 2): a CARD row that is installed and carries an
 * editor region (editor_crc != 0). The row's own editor_crc goes out with true — every
 * later card read is checked against it, which is what "the card holds the installed
 * build" means. NULL slug or NULL out is false. */
bool orb_page_os_app(const char *slug, uint32_t *editor_crc);

/* §71 ruling 1: does the installed app `slug` (exact slug or its alias, as orb_page_os_app finds
 * it) hold `cap` right now — the EFFECTIVE grant (declared and not closed by the owner), asked
 * without counting a call. true copies the ROW's own slug (orb_app_t.slug, NUL-terminated) into
 * row_slug. false (row_slug[0] = 0 when row_slug != NULL) for NULL slug, NULL row_slug, no
 * installed row, cap >= 32, or the cap not held. */
bool orb_page_os_holds(const char *slug, unsigned cap, char row_slug[ORB_PAGE_SLUG_MAX]);

/* Whether the card may be read at all, in the order §3.3 step 3 asks it: the mount
 * fails → NONE; a store or a theme job holds it → BUSY. READY is the only state a
 * page read may start from. There is no SHARED answer: a card in the computer's
 * hands is a rebooted, networkless card-reader boot (owner ruling 2026-11-19), and
 * this server never runs to answer with anything. This call answers without taking
 * the card lock, and nothing on the page side may take it either. */
typedef enum {
    ORB_PAGE_CARD_READY = 0,
    ORB_PAGE_CARD_NONE,     /* 503: there is no card in the orb */
    ORB_PAGE_CARD_BUSY      /* 503: the card is busy: reload in a moment */
} orb_page_card_t;
orb_page_card_t orb_page_os_card(void);

/* Ruling 28: an app page (a file or a route) is being served — the gallery stands still. */
void orb_page_os_activity(void);

/* §68 (owner, 2026-11-20): a phone page for app `slug` is in use. entry: it was just opened (its
 * token issued), which puts the app on the glass; every passed API call renews the hold that
 * keeps the rotation and the idle app off for about a minute after the last one. */
void orb_page_os_presence(const char *slug, bool entry);

/* One piece of an installed build's editor region under one card lock
 * (orb_app_region_pread's contract, restated without the `why` the page server does not
 * read): n <= ORB_PAGE_PIECE bytes at off, or n == 0 for the region's size alone.
 * ESP_ERR_INVALID_VERSION means the card file is not the build the row installed;
 * ESP_ERR_NOT_FOUND means the card has no such region; ESP_ERR_INVALID_STATE means the
 * card is held by somebody else; anything else means the bytes refused. */
esp_err_t orb_page_os_pread(const char *slug, uint32_t editor_crc, uint32_t off, void *dst,
                            uint32_t n, uint32_t *region_size);

/* 16 bytes of boot entropy for a page token (esp_fill_random). */
void orb_page_os_random(void *dst, size_t n);

/* One PSRAM buffer (heap_caps_malloc SPIRAM|8BIT) — ruling 13 puts every byte this
 * slice adds in PSRAM — and its paired free. NULL on failure, never a trap. */
void *orb_page_os_alloc(size_t n);
void  orb_page_os_free(void *p);

/* A stream torn after its first byte ends by RST, not by a short body the browser
 * cannot tell from a whole one: SO_LINGER 0 on the request's socket, so close() sends a
 * reset instead of draining (h_app_editor's rule, orb_net.c's sock_abort_on_close). */
void orb_page_os_abort(httpd_req_t *req);

#ifdef __cplusplus
}
#endif
