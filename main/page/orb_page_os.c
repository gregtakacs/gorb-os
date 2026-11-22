/* orb_page_os.c — the device answers behind orb_page_os.h (gal5-design §3.1).
 *
 * This is the ONLY file in main/page/ that reaches the OS: the app registry, the card,
 * the installer's region door, the random source, PSRAM, a socket. That is a lint, not
 * style (tools/host_page_test.py): the suite stands in all seven of these answers and
 * drives every refusal of §3.6 with them, and a page rule that leaks past this file is a
 * page rule the suite can neither see nor steer.
 *
 * orb_page_os_card() deliberately does NOT take the card lock — it only asks who holds
 * it — and nothing in main/page/ ever calls orb_sd_lock: the lock belongs to
 * orb_app_region_pread, one piece at a time (ruling: never across a network send). */
#include "orb_page_os.h"

#include <errno.h>
#include <string.h>

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_random.h"

#include "orb_app.h"           /* orb_app_find_slug, orb_app_is_card, ORB_APP_CAP */
#include "orb_app_install.h"   /* orb_app_region_pread, orb_app_upload_busy, ORB_APP_REGION_PIECE */
#include "orb_jobs.h"          /* orb_jobs_busy */
#include "orb_svc.h"           /* orb_svc_grants: §71's permission question, uncounted */
#include "orb_sd.h"            /* orb_sd_ensure_mounted */
#include "orb_photo.h"         /* ruling 28 revised: orb_photo_page_card */
#include "input_router.h"      /* §68: a page in use holds the rotation and the idle app off */
#include "orb_page.h"          /* ORB_PAGE_APPS_MAX, ORB_PAGE_PIECE — the bounds pinned below */
#include "orb_page_zip.h"      /* ORB_PZ_CD_MAX — the same 32 KB the zip reader caps at */
#include "lwip/sockets.h"      /* setsockopt SO_LINGER, the shape sock_abort_on_close uses */

static const char *TAG = "page_os";

/* The registry holds eight apps and the page server serves at most as many slug-states;
 * the number lives in two headers and must not drift (§3.3, §3.4). */
_Static_assert(ORB_PAGE_APPS_MAX >= ORB_APP_CAP,
               "every installed app must fit the page tables' cap");

/* One piece is one card read, one PSRAM buffer, and one central directory: the three
 * caps are one number spelled in three headers (§3.3 step 4, §3.5). */
_Static_assert(ORB_PAGE_PIECE == ORB_APP_REGION_PIECE && ORB_PAGE_PIECE == ORB_PZ_CD_MAX,
               "the piece, the region door's cap and the zip reader's cap are one number");

bool orb_page_os_app(const char *slug, uint32_t *editor_crc)
{
    if (!slug || !editor_crc) return false;
    const orb_app_t *row = orb_app_find_slug(slug);
    if (!row || !row->installed || !orb_app_is_card(row)) return false;
    if (row->editor_crc == 0) return false;      /* no editor region: a compiled row's zeros,
                                                    or a card app that ships none (§3.3 step 2) */
    *editor_crc = row->editor_crc;
    return true;
}

bool orb_page_os_holds(const char *slug, unsigned cap, char row_slug[ORB_PAGE_SLUG_MAX])
{
    if (row_slug) row_slug[0] = '\0';
    if (!slug || !row_slug || cap >= 32) return false;
    const orb_app_t *row = orb_app_find_slug(slug);
    if (!row || !row->installed || !row->slug) return false;
    /* orb_svc_grants, never orb_grant_ok: this is asked on every request, and the latter
     * counts a call and logs a denial. */
    if ((orb_svc_grants(row) & (1u << cap)) == 0) return false;
    if (strlcpy(row_slug, row->slug, ORB_PAGE_SLUG_MAX) >= ORB_PAGE_SLUG_MAX) {
        row_slug[0] = '\0';                      /* a row slug that does not fit is refused, not cut */
        return false;
    }
    return true;
}

orb_page_card_t orb_page_os_card(void)
{
    /* The order §3.3 step 3 asks, cheapest and most specific first: a busy card names
     * a wait. ensure_mounted takes the card mutex when it does mount — from here
     * nothing is held yet, so it is as safe as the same call outside the lock in
     * open_verified_stem. No USB arm: the shared card answers nothing (owner ruling
     * 2026-11-19) — the card-reader boot has no network to hear this call. */
    if (orb_sd_ensure_mounted() != ESP_OK) return ORB_PAGE_CARD_NONE;
    if (orb_app_upload_busy() || orb_jobs_busy()) return ORB_PAGE_CARD_BUSY;
    return ORB_PAGE_CARD_READY;
}

esp_err_t orb_page_os_pread(const char *slug, uint32_t editor_crc, uint32_t off, void *dst,
                            uint32_t n, uint32_t *region_size)
{
    const char *why = NULL;
    const esp_err_t e = orb_app_region_pread(slug, editor_crc, off, dst, n, region_size, &why);
    if (e != ESP_OK)
        ESP_LOGD(TAG, "piece %s off %u n %u: %s", slug ? slug : "-", (unsigned)off,
                 (unsigned)n, why ? why : esp_err_to_name(e));
    return e;
}

void orb_page_os_random(void *dst, size_t n)
{
    esp_fill_random(dst, n);
}

void *orb_page_os_alloc(size_t n)
{
    return heap_caps_malloc(n, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
}

void orb_page_os_free(void *p)
{
    heap_caps_free(p);
}

/* Ruling 28, revised 2026-11-20: this is the page's one card-lease renewal, the seam every
 * piece of card work the page server does comes through — one store of the uptime, cheap
 * enough to call per piece. It lapses on its own ORB_PHOTO_PAGE_LEASE_MS after the last one,
 * which is what makes the signal "the page is on the card now" rather than "a page was open a
 * minute ago": the gallery yields its worker to a live lease and goes on when it lapses. */
void orb_page_os_activity(void) { orb_photo_page_card(); }

void orb_page_os_presence(const char *slug, bool entry) { input_router_page_activity(slug, entry); }

void orb_page_os_abort(httpd_req_t *req)
{
    const int fd = httpd_req_to_sockfd(req);
    const struct linger lg = { .l_onoff = 1, .l_linger = 0 };
    if (fd >= 0 && setsockopt(fd, SOL_SOCKET, SO_LINGER, &lg, sizeof lg) != 0)
        ESP_LOGW(TAG, "abort-on-close not armed on fd %d (errno %d)", fd, errno);
}
