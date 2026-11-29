/* The cable claim's glue — contract in orb_claim.h, design in docs/specs/o1-claim-design.md.
 * Every decision is orb_claim_core's; this file owns the task, the client, NVS and the log. */
#include "orb_claim.h"

#include <stdio.h>
#include <string.h>

#include "sdkconfig.h"

#if CONFIG_ORB_NET_ENABLE

#include "esp_app_desc.h"
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "esp_tls_errors.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs.h"

#include "orb_claim_core.h"
#include "orb_studio_core.h"   /* BF13: the seed order the claim writes with its link */
#include "orb_link_core.h"    /* WL: the Wi-Fi link's every decision */
#include "app/orb_app_licence.h"   /* M1f: a new owner, or none, holds no licences */
#include "orb_claim_words.h"  /* O4: the takeover card's words */
#include "orb_confirm.h"      /* O4: K1's knob card asks the takeover on the glass */
#include "orb_https.h"
#include "orb_jobs.h"
#include "orb_net.h"         /* WL: the orb's own name, sent with the link's start */
#include "input_router.h"    /* WL: the link holds the carousel and the idle app off its code */
#include "orb_theme.h"       /* FLASHING: the store door's own park (orb_theme_upload_park) */
#include "orb_boot_words.h"  /* the park's stage word is a ruled orb.boot.* sentence */
#include "orb_tls_mem.h"

static const char *TAG = "orb_site";   /* the tag the site's fake orb prints these lines under */

#if CONFIG_ORB_CLAIM_ALLOW_HTTP
#define CLAIM_ALLOW_HTTP true          /* development only: Kconfig ORB_CLAIM_ALLOW_HTTP */
#else
#define CLAIM_ALLOW_HTTP false
#endif

#define CLAIM_NVS_PARTITION "storage"  /* beside the credentials (orb_net.c NET_NVS_PARTITION) */
#define CLAIM_NVS_NAMESPACE "orb.site"
#define CLAIM_NVS_KEY       "link"
#define CLAIM_NVS_OWNER_KEY "epoch"    /* BF §12: the owner epoch and the owed marks, one blob */
#define CLAIM_NVS_HOME_KEY  "home"     /* BF §14: the site that installed or last linked this orb */
#define CLAIM_PATH          "/api/orb/v1/claim"
#define TAKEOVER_PATH       "/api/orb/v1/takeover"   /* O4 §3.2: the bearer goes here alone */
#define LINK_START_PATH     "/api/orb/v1/link/start" /* WL §2.1 */
#define LINK_POLL_PATH      "/api/orb/v1/link/poll"  /* WL §2.2 */
#define LINK_DECLINE_PATH   "/api/orb/v1/link/decline" /* SM §5: a turn-away, told to the site */
#define MOVE_CODE_PATH      "/api/orb/v1/move/code"  /* SM §3: the moved code, reported to A */
#define MOVE_DONE_PATH      "/api/orb/v1/move/done"  /* SM §3: the move's outcome, told to A */
#ifdef CONFIG_ORB_LINK_DEFAULT_ORIGIN
#define LINK_DEFAULT_ORIGIN CONFIG_ORB_LINK_DEFAULT_ORIGIN   /* WL §2: Kconfig, never a literal here */
#else
#define LINK_DEFAULT_ORIGIN ""
#endif
#define CLAIM_TIMEOUT_MS    10000
#define CLAIM_STACK         8192       /* mbedTLS handshake + cert verify; PSRAM (appnet's) */
#define CLAIM_PRIO          2          /* appnet's: below the radio, the jobs worker and lvgl */
#define CLAIM_MIN_LARGEST   1536       /* appnet's NET_MIN_LARGEST: a few pbufs to start with */
#define CLAIM_ROOM_WAIT_MS  20000
#define CLAIM_STORE_WAIT_MS 15000
#define FLASH_PARK_S        180        /* §6: a notice with no flash after it lets go */

static orb_claim_hooks_t   s_hooks;
static SemaphoreHandle_t   s_mu;
static StaticSemaphore_t   s_mu_buf;
static SemaphoreHandle_t   s_store_sem;
static StaticSemaphore_t   s_store_buf;
static TaskHandle_t        s_task;
static volatile esp_err_t  s_store_rc;
static volatile bool       s_setup_boot;     /* BF §3: the setup screen paints the cards here */
static volatile bool       s_load_ok;        /* O4: load_on_radio found this origin's token */
/* BF §12: the owner record (orb_owner_rec_*), its RAM copy and the lock that orders its writes
 * (the radio task's owner change, the jobs worker's and the radio task's owed-done). Taken before
 * orb_net's auth mutex, never after it. */
static SemaphoreHandle_t   s_own_mu;
static StaticSemaphore_t   s_own_buf;
static bool                s_owner_loaded;
static uint32_t            s_owner_epoch;
static uint8_t             s_owner_owed;
/* What run_call hands the store on the radio task: this link changes the owner; the marks it owes. */
static volatile bool       s_store_change;
static volatile uint8_t    s_store_owed;

/* PSRAM: the CPU alone reads these, never with the cache off (the radio task copies the
 * record onto its own stack before the flash write). */
EXT_RAM_BSS_ATTR static orb_claim_sm_t   s_sm;
EXT_RAM_BSS_ATTR static orb_claim_link_t s_link_buf;
static orb_claim_link_t *const s_link = &s_link_buf;
EXT_RAM_BSS_ATTR static char     s_held[ORB_CLAIM_CODE_LEN + 1];
EXT_RAM_BSS_ATTR static char     s_origin[ORB_CLAIM_ORIGIN_MAX + 1];
EXT_RAM_BSS_ATTR static char     s_body[ORB_CLAIM_BODY_MAX];
EXT_RAM_BSS_ATTR static char     s_resp[ORB_CLAIM_RESP_MAX];
/* O4: "Bearer <token>" for the one takeover call, wiped as soon as it was sent. */
EXT_RAM_BSS_ATTR static char     s_bearer[sizeof "Bearer " + ORB_CLAIM_TOKEN_LEN];
static size_t                    s_resp_n;
static bool                      s_resp_over;
/* The page's words: the stored link's origin (never its token), and the last result. */
EXT_RAM_BSS_ATTR static char     s_linked_origin[ORB_CLAIM_ORIGIN_MAX + 1];
/* BF §14: the home origin, never erased by an unlink (only a factory reset or a blank chip). The
 * radio task writes it (HOME, every committed link); s_mu guards the RAM copy. */
EXT_RAM_BSS_ATTR static char     s_home[ORB_CLAIM_ORIGIN_MAX + 1];
/* O3: the stored link whole, for Studio Mode's calls (orb_claim_link_get); s_mu guards it. */
EXT_RAM_BSS_ATTR static orb_claim_link_t s_cur;
static bool                      s_cur_ok;
static char                      s_last[16];
/* WL: the Wi-Fi link (orb_link_core), guarded by s_mu like the claim machine. Its device,
 * user and setup codes live only here and are wiped when the link ends. */
EXT_RAM_BSS_ATTR static orb_link_sm_t s_lk;
EXT_RAM_BSS_ATTR static char     s_link_body[ORB_LINK_BODY_MAX];
EXT_RAM_BSS_ATTR static char     s_card[ORB_CONFIRM_BODY_MAX + 1];
static char                      s_link_last[16];
static volatile bool             s_link_via;      /* the claim in flight came from the link */
/* SM: the site move. s_move_via marks the claim in flight as a move's (O4's takeover card
 * must not answer it: A's token would go to B). Site B's origin lives in s_lk.move_origin;
 * A's token lives only in s_bearer, wiped when the move's reports are done (docs/specs/
 * sm-site-move-firmware.md §3). */
static volatile bool             s_move_via;
/* BF §16: a failed move's report site A has not heard yet (s_mu), and how many callers the last
 * owner change signed out (for the glass's line; BF §12). */
EXT_RAM_BSS_ATTR static orb_link_report_t s_report;
static volatile int              s_signed_out;

/* attempt() answers one transport outcome to both cores: their numberings must agree. */
_Static_assert((int)ORB_LINK_T_STATUS == (int)ORB_CLAIM_T_STATUS && (int)ORB_LINK_T_CONNECT == (int)ORB_CLAIM_T_CONNECT &&
               (int)ORB_LINK_T_TLS == (int)ORB_CLAIM_T_TLS && (int)ORB_LINK_T_LOST == (int)ORB_CLAIM_T_LOST &&
               (int)ORB_LINK_T_NOMEM == (int)ORB_CLAIM_T_NOMEM, "the link's transport words are the claim's");

static int64_t now_us(void) { return esp_timer_get_time(); }

static void wipe(volatile void *p, size_t n)
{
    volatile unsigned char *b = p;
    while (n--) *b++ = 0;
}

/* ---- the record ------------------------------------------------------------------------ */

static void load_link(void)
{
    nvs_handle_t h;
    uint8_t rec[ORB_CLAIM_REC_MAX];
    size_t n = sizeof rec;
    orb_claim_link_t l;
    s_linked_origin[0] = '\0';
    s_home[0] = '\0';
    if (nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READONLY, &h) != ESP_OK)
        return;                                    /* never claimed: nothing stored */
    /* BF §14: a home that fails this build's grammar (an http one from a dev build) is none. */
    size_t hn = sizeof s_home;
    if (nvs_get_str(h, CLAIM_NVS_HOME_KEY, s_home, &hn) != ESP_OK || !orb_claim_origin_ok(s_home, CLAIM_ALLOW_HTTP))
        s_home[0] = '\0';
    if (nvs_get_blob(h, CLAIM_NVS_KEY, rec, &n) == ESP_OK && orb_claim_rec_read(rec, n, &l)) {
        snprintf(s_linked_origin, sizeof s_linked_origin, "%s", l.origin);
        s_cur = l;
        s_cur_ok = true;
    } else
        ESP_LOGW(TAG, "site link: no readable record; this orb is not linked");
    nvs_close(h);
    wipe(&l, sizeof l);
    wipe(rec, sizeof rec);
}

/* ---- BF §14: the home origin --------------------------------------------------------------- */

/* Radio task (internal stack). `origin` passed O1's grammar already. The same value is not
 * written twice: every committed link rewrites it, and most are the home already. */
static esp_err_t home_store(const char *origin)
{
    if (s_mu) xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool same = !strcmp(s_home, origin);
    if (s_mu) xSemaphoreGive(s_mu);
    if (same) return ESP_OK;
    nvs_handle_t h;
    esp_err_t e = nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READWRITE, &h);
    if (e == ESP_OK) {
        e = nvs_set_str(h, CLAIM_NVS_HOME_KEY, origin);
        if (e == ESP_OK) e = nvs_commit(h);
        nvs_close(h);
    }
    if (e == ESP_OK) {
        if (s_mu) xSemaphoreTake(s_mu, portMAX_DELAY);
        snprintf(s_home, sizeof s_home, "%s", origin);
        if (s_mu) xSemaphoreGive(s_mu);
        const char *host = strstr(origin, "://");
        ESP_LOGI(TAG, "home: %s", host ? host + 3 : origin);   /* public: the site's own host */
    }
    return e;
}

void orb_claim_home_serial(const char *operand)
{
    char o[ORB_CLAIM_ORIGIN_MAX + 1];
    const char *nak = orb_claim_core_home_line(operand, CLAIM_ALLOW_HTTP, o, sizeof o);
    if (nak) {
        ESP_LOGI(TAG, "%s", nak);
        return;
    }
    const esp_err_t e = home_store(o);
    if (e != ESP_OK) ESP_LOGW(TAG, "home: not stored (%s)", esp_err_to_name(e));
    ESP_LOGI(TAG, "%s", e == ESP_OK ? "HOME-ACK" : "HOME-NAK orb-error");
}

/* ---- BF §12: the owner record -------------------------------------------------------------- */

static void owner_lock(void)
{
    if (!s_own_mu) s_own_mu = xSemaphoreCreateMutexStatic(&s_own_buf);   /* first use: the boot */
    xSemaphoreTake(s_own_mu, portMAX_DELAY);
}

static void owner_unlock(void) { xSemaphoreGive(s_own_mu); }

/* One blob, one entry: NVS writes it whole, so a power cut leaves the old record or the new. */
static esp_err_t owner_write(uint32_t epoch, uint8_t owed)
{
    uint8_t rec[ORB_OWNER_REC_LEN];
    const size_t n = orb_owner_rec_write(epoch, owed, rec, sizeof rec);
    nvs_handle_t h;
    esp_err_t e = n ? nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READWRITE, &h)
                    : ESP_ERR_INVALID_ARG;
    if (e == ESP_OK) {
        e = nvs_set_blob(h, CLAIM_NVS_OWNER_KEY, rec, n);
        if (e == ESP_OK) e = nvs_commit(h);
        nvs_close(h);
    }
    return e;
}

uint32_t orb_claim_owner_boot(void)
{
    owner_lock();
    if (!s_owner_loaded) {
        s_owner_loaded = true;
        uint8_t rec[8];
        size_t n = sizeof rec;
        nvs_handle_t h;
        esp_err_t e = nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READONLY, &h);
        if (e == ESP_OK) {
            e = nvs_get_blob(h, CLAIM_NVS_OWNER_KEY, rec, &n);
            nvs_close(h);
        }
        if (e == ESP_ERR_NVS_NOT_FOUND) {
            s_owner_epoch = 0;                   /* never changed owner (or upgraded from v1.9.0) */
            s_owner_owed = 0;
        } else if (e != ESP_OK || !orb_owner_rec_read(rec, n, &s_owner_epoch, &s_owner_owed)) {
            /* Fail closed: no caller paired so far matches, so none keeps the orb. */
            s_owner_epoch = ORB_OWNER_EPOCH_LOST;
            s_owner_owed = 0;
            ESP_LOGE(TAG, "owner: the owner record could not be read (%s); every pairing is refused",
                     esp_err_to_name(e));
            (void)owner_write(s_owner_epoch, s_owner_owed);
        }
        ESP_LOGI(TAG, "owner: epoch %u%s%s", (unsigned)s_owner_epoch,
                 (s_owner_owed & ORB_OWNER_OWED_CONTENT) ? ", a content reset is owed" : "",
                 (s_owner_owed & ORB_OWNER_OWED_WIFI) ? ", forgetting the network is owed" : "");
    }
    const uint32_t ep = s_owner_epoch;
    owner_unlock();
    return ep;
}

uint8_t orb_claim_owed(void)
{
    owner_lock();
    const uint8_t o = s_owner_owed;
    owner_unlock();
    return o;
}

void orb_claim_owed_done(uint8_t bit)
{
    owner_lock();
    if (s_owner_owed & bit) {
        const uint8_t o = (uint8_t)(s_owner_owed & ~bit);
        const esp_err_t e = owner_write(s_owner_epoch, o);
        if (e == ESP_OK) s_owner_owed = o;
        else ESP_LOGW(TAG, "owner: the owed mark 0x%x could not be cleared (%s)", bit, esp_err_to_name(e));
    }
    owner_unlock();
}

/* BF §12, the commit's first half (radio task): an owner change bumps the epoch — the RAM gate
 * first, so the old owner's callers are refused from before the record moves, then the owner
 * record — and the marks the change owes go down with it. Only then does the caller write the
 * link record; NVS has no transaction across two keys, so this order is what makes a power cut
 * between them fail safe (the old owner already locked out). ESP_OK when there was nothing to do. */
static esp_err_t owner_commit(bool change, uint8_t owed)
{
    if (!change && !owed) return ESP_OK;
    owner_lock();
    const uint32_t next = change ? orb_owner_next(s_owner_epoch) : s_owner_epoch;
    const uint8_t o = (uint8_t)(s_owner_owed | owed);
    if (change && s_hooks.owner_epoch) s_hooks.owner_epoch(next);
    const esp_err_t e = owner_write(next, o);
    if (e == ESP_OK) {
        s_owner_epoch = next;
        s_owner_owed = o;
    }
    owner_unlock();
    if (change)
        ESP_LOGI(TAG, "owner: a new owner (epoch %u)%s", (unsigned)next, e == ESP_OK ? "" : "; the record was NOT stored");
    return e;
}

void orb_claim_store_on_radio(void)
{
    uint8_t rec[ORB_CLAIM_REC_MAX];               /* this task's internal stack: flash-safe */
    esp_err_t e = ESP_FAIL;
    const size_t n = orb_claim_rec_write(s_link, rec, sizeof rec);
    const bool change = s_store_change;
    nvs_handle_t h;
    if (n) e = owner_commit(change, s_store_owed);   /* BF §12: the epoch before the link */
    if (n && e == ESP_OK &&
        (e = nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READWRITE, &h)) == ESP_OK) {
        /* One entry, one commit: NVS writes an entry whole, so a power cut leaves the old
         * record or the new one — never one claim's origin beside another's token. */
        e = nvs_set_blob(h, CLAIM_NVS_KEY, rec, n);
        /* BF13 (bf-v191 firmware §13): the seed order rides the same commit: the next boot with
         * a lease checks in at once and takes the seed the site holds for this claim (none when
         * /setup's box was unticked: the order then just ends). It replaces a cable SEED order. */
        char ord[ORB_STUDIO_ORDER_REC_MAX + 1];
        const orb_studio_order_t lk = { .kind = ORB_STUDIO_ORDER_LINKED };
        const size_t on = orb_studio_core_order_write(&lk, ord, sizeof ord);
        if (e == ESP_OK && on && nvs_set_blob(h, ORB_STUDIO_ORDER_KEY, ord, on) != ESP_OK)
            ESP_LOGW(TAG, "claim: the seed order was not kept; the seed waits for a session");
        if (e == ESP_OK) e = nvs_commit(h);
        nvs_close(h);
    }
    wipe(rec, sizeof rec);
    /* BF §12: the commit's second half, before CLAIM-OK and before any call with the new token:
     * every caller of another epoch leaves the paired list (a crash here is fine: the epoch
     * already refuses them, and the next boot's load purges again). */
    /* M1f (m1f-licence-design.md §2.2): an orb claimed by another owner holds none of the old
     * account's licences; the new account's arrive with its first answer. */
    if (e == ESP_OK && change) {
        orb_lic_store_clear();
        orb_lic_store_flush();
    }
    if (e == ESP_OK && change && s_hooks.owner_purge) s_signed_out = s_hooks.owner_purge();
    /* BF §14: the origin the orb called (the held one, never a body field) is the new home. */
    if (e == ESP_OK && home_store(s_link->origin) != ESP_OK) ESP_LOGW(TAG, "home: the new link's origin was not stored");
    s_store_rc = e;
    if (s_store_sem) xSemaphoreGive(s_store_sem);
}

/* O4 §5.2: the record's token for the takeover call, read here on the radio task's internal
 * stack and copied out only when its origin is the one this claim calls (§14.7: a token is
 * never sent to another server). */
void orb_claim_load_on_radio(void)
{
    nvs_handle_t h;
    uint8_t rec[ORB_CLAIM_REC_MAX];
    size_t n = sizeof rec;
    orb_claim_link_t l;
    bool ok = false;
    if (nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READONLY, &h) == ESP_OK) {
        ok = nvs_get_blob(h, CLAIM_NVS_KEY, rec, &n) == ESP_OK && orb_claim_rec_read(rec, n, &l) &&
             strcmp(l.origin, s_origin) == 0;
        nvs_close(h);
    }
    if (ok) {                                  /* copied, never formatted: no print call names it */
        memcpy(s_bearer, "Bearer ", 7);
        memcpy(s_bearer + 7, l.token, ORB_CLAIM_TOKEN_LEN + 1);
    }
    wipe(&l, sizeof l);
    wipe(rec, sizeof rec);
    s_load_ok = ok;
    if (s_store_sem) xSemaphoreGive(s_store_sem);
}

/* ---- the call -------------------------------------------------------------------------- */

static bool sink(const char *buf, size_t len, void *ctx)
{
    (void)ctx;
    if (!buf) {                                    /* the declared length, before the body */
        if (len > ORB_CLAIM_RESP_MAX) { s_resp_over = true; return false; }
        return true;
    }
    if (s_resp_n + len > ORB_CLAIM_RESP_MAX) { s_resp_over = true; return false; }
    memcpy(s_resp + s_resp_n, buf, len);
    s_resp_n += len;
    return true;
}

static bool internal_room(void)
{
    const int64_t t0 = now_us();
    while (heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL) < CLAIM_MIN_LARGEST) {
        if (now_us() - t0 > (int64_t)CLAIM_ROOM_WAIT_MS * 1000) return false;
        vTaskDelay(pdMS_TO_TICKS(250));
    }
    return true;
}

/* A failure with no status line: the handshake's, or the network's (§4.3). */
static int classify(orb_https_t *h, esp_err_t e)
{
    int tls_rc = 0, flags = 0;
    const esp_err_t last = orb_https_last_tls_error(h, &tls_rc, &flags);
    if (flags != 0 || last == ESP_ERR_ESP_TLS_SERVER_HANDSHAKE_TIMEOUT ||
        (last >= ESP_ERR_MBEDTLS_CERT_PARTLY_OK && last < ESP_ERR_ESP_TLS_BASE + 0x100)) {
        ESP_LOGW(TAG, "claim call: TLS refused (%s, verify flags 0x%x)", esp_err_to_name(last), flags);
        return ORB_CLAIM_T_TLS;
    }
    if (e == ESP_ERR_HTTP_CONNECT) return ORB_CLAIM_T_CONNECT;
    return ORB_CLAIM_T_LOST;
}

static void finish(const char *word)
{
    snprintf(s_last, sizeof s_last, "%s", word ? word : "ok");
    wipe(s_held, sizeof s_held);
    wipe(s_body, sizeof s_body);
    wipe(s_resp, sizeof s_resp);
    wipe(s_link, sizeof *s_link);
    xSemaphoreTake(s_mu, portMAX_DELAY);
    orb_claim_core_finish(&s_sm);
    xSemaphoreGive(s_mu);
    if (s_hooks.post_done) s_hooks.post_done();
}

/* One POST of `body` to `origin` + `path`, its answer in s_resp (at most ORB_CLAIM_RESP_MAX).
 * `what` names the call in the log ("claim call", "link call"). The transport outcome is
 * ORB_CLAIM_T_* (ORB_LINK_T_* is the same numbering). SM: a move calls two sites, so the
 * origin is the call's, not one global's. */
static void attempt(const char *what, const char *origin, const char *path, const char *body, int blen,
                    const char *bearer, const char *ua, int *tr, int *status, uint32_t *ra)
{
    *tr = ORB_CLAIM_T_STATUS;
    *status = 0;
    *ra = 0;
    s_resp_n = 0;
    s_resp_over = false;
    orb_https_t *h = internal_room() ? orb_https_new(origin, ua, false, CLAIM_TIMEOUT_MS) : NULL;
    if (!h) {
        *tr = ORB_CLAIM_T_NOMEM;
        return;
    }
    orb_https_set_header(h, "Content-Type", "application/json");
    if (bearer) orb_https_set_header(h, "Authorization", bearer);
    orb_https_result_t r;
    memset(&r, 0, sizeof r);
    const esp_err_t e = orb_https_request(h, ORB_HTTPS_POST, path, body, (size_t)blen, sink, NULL, &r);
    *status = r.status;
    *ra = r.retry_after_s;
    if (*status <= 0) *tr = classify(h, e);
    ESP_LOGI(TAG, "%s: status %d (%s), %u B in %u ms", what, *status, esp_err_to_name(e),
             (unsigned)s_resp_n, (unsigned)r.total_ms);
    orb_https_free(h);
}

/* One call to `path`, every retry the core allows: NULL on a 200 that passed (s_link
 * filled), else the CLAIM-FAIL word. O4: with `bearer` (the takeover), the orb's own token
 * goes as Authorization and nowhere else; the header is the client's copy, freed with it. */
static const char *call_site(const char *path, const char *bearer, int blen, const char *ua)
{
    const char *word = NULL;
    ESP_LOGI(TAG, "claim call: POST %s%s", s_origin, path);
    for (;;) {
        int tr = ORB_CLAIM_T_STATUS, status = 0;
        uint32_t ra = 0, retry = 0;
        attempt("claim call", s_origin, path, s_body, blen, bearer, ua, &tr, &status, &ra);
        xSemaphoreTake(s_mu, portMAX_DELAY);
        word = orb_claim_core_judge(&s_sm, tr, status, s_resp, s_resp_n, s_resp_over, ra, now_us(),
                                    s_link, &retry);
        xSemaphoreGive(s_mu);
        wipe(s_resp, sizeof s_resp);
        if (word) return word;
        if (!retry) return NULL;
        ESP_LOGI(TAG, "claim call: trying again in %u ms", (unsigned)retry);
        vTaskDelay(pdMS_TO_TICKS(retry));
    }
}

/* O4 §5.2: the stored record's token as "Bearer <token>", read on the radio task (a flash
 * read from this task's PSRAM stack would assert) and only when the record names the origin
 * this claim calls. False when there is none to send. */
static bool load_bearer(void)
{
    s_load_ok = false;
    (void)xSemaphoreTake(s_store_sem, 0);
    const bool got = s_hooks.post_load && s_hooks.post_load() &&
                     xSemaphoreTake(s_store_sem, pdMS_TO_TICKS(CLAIM_STORE_WAIT_MS)) == pdTRUE;
    return got && s_load_ok;
}

/* O4 §5.1-§5.2: the site offered a takeover of an orb another account owns. Ask on the glass
 * (K1's card: only the encoder answers, never an injected event) and, on a press, make the
 * takeover call with the orb's own token. Answers the claim's word as run_call goes on. */
static const char *takeover(const char *word, int blen, const char *ua)
{
    /* SM §3.6: a move's claim that B answers `owned` ends owned. A takeover would send this
     * orb's token — site A's — to site B, which §3's rule 3 forbids outright. */
    if (s_move_via) return word;
    /* WL §4: on the Wi-Fi road the card names the account that confirmed on the site. */
    const char *body = ORB_CLAIM_W_TAKEOVER_BODY;
    xSemaphoreTake(s_mu, portMAX_DELAY);
    if (s_link_via &&
        orb_link_core_card(s_card, sizeof s_card, ORB_LINK_W_TAKEOVER_BODY, s_lk.account,
                           ORB_LINK_W_NOHANDLE, s_origin) > 0)
        body = s_card;
    const int ask = orb_claim_core_ask(&s_sm, s_linked_origin, now_us());
    xSemaphoreGive(s_mu);
    if (ask == ORB_CLAIM_ASK_NO) return word;
    if (ask == ORB_CLAIM_ASK_GO) {
        /* BF §3: the cable's card was pressed for this very code before the first call. */
        ESP_LOGI(TAG, "takeover: the site offered it, and the glass already said yes");
    } else {
        ESP_LOGI(TAG, "CLAIM-CONFIRM");
        const orb_confirm_t a = orb_confirm_ask(ORB_CLAIM_W_TAKEOVER_TITLE, body, ORB_CONFIRM_WAIT_MS);
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool go = orb_claim_core_answered(&s_sm, a == ORB_CONFIRM_YES, now_us());
        xSemaphoreGive(s_mu);
        if (!go) {
            ESP_LOGI(TAG, "takeover: not confirmed on the glass (%s)",
                     a == ORB_CONFIRM_NO ? "turned" : a == ORB_CONFIRM_TIMEOUT ? "no answer" : "the glass was busy");
            return "not-confirmed";
        }
    }
    if (!load_bearer()) {
        wipe(s_bearer, sizeof s_bearer);
        ESP_LOGW(TAG, "takeover: the link record could not be read");
        return "orb-error";
    }
    const char *w = call_site(TAKEOVER_PATH, s_bearer, blen, ua);
    wipe(s_bearer, sizeof s_bearer);
    return w;
}

static void reset_retry_cb(void *arg);
static esp_timer_handle_t s_reset_timer;
static int s_reset_tries;

/* BF §12: the job ran to its end; the owed mark goes (the jobs worker: internal stack). */
static void reset_done(void) { orb_claim_owed_done(ORB_OWNER_OWED_CONTENT); }

/* O4 §5.3: the answer said resetContent — every theme goes, on the jobs worker. A busy worker
 * is tried again every 5 s for a minute. BF §12: the owner record holds the owed mark until the
 * job's end, so a worker that stayed busy, or a power cut mid-job, hands the reset to the next
 * boot; a setup boot (no card mounted) always hands it to the dial's. */
static void post_reset(void)
{
    if (s_setup_boot) {
        ESP_LOGI(TAG, "reset content: owed; it runs in the dial's boot (no card in a setup boot)");
        return;
    }
    if (orb_theme_post_reset_all(reset_done) == ESP_OK) {
        ESP_LOGI(TAG, "reset content: the themes, places and home are being removed (the orb has a new owner)");
        return;
    }
    if (!s_reset_timer) {
        const esp_timer_create_args_t a = { .callback = reset_retry_cb, .name = "orbreset" };
        if (esp_timer_create(&a, &s_reset_timer) != ESP_OK) s_reset_timer = NULL;
    }
    if (s_reset_timer && s_reset_tries++ < 12) {
        esp_timer_start_once(s_reset_timer, 5 * 1000000ULL);
        return;
    }
    ESP_LOGE(TAG, "reset content: the jobs worker stayed busy; the themes, places and home were NOT removed (owed to the next boot)");
}

static void reset_retry_cb(void *arg)
{
    (void)arg;
    post_reset();
}

void orb_claim_reset_content(void)
{
    s_reset_tries = 0;
    post_reset();
}

static void run_call(void)
{
    const char *ver = esp_app_get_description()->version;
    uint8_t mac[6] = { 0 };
    const bool have_mac = esp_read_mac(mac, ESP_MAC_BASE) == ESP_OK;
    const int blen = have_mac ? orb_claim_core_body(s_body, sizeof s_body, s_held, mac, ver) : -1;
    char ua[64];
    snprintf(ua, sizeof ua, "gorb-os/%s (claim)", ver);
    const char *word = blen < 0 ? "orb-error" : call_site(CLAIM_PATH, NULL, blen, ua);
    if (word && !strcmp(word, "owned")) word = takeover(word, blen, ua);
    bool reset = false;
    if (!word) {
        /* The record goes down on the radio task, and CLAIM-OK waits for its commit: the
         * page reads CLAIM-OK as "the token is stored" (o2 §2.4). */
        s_store_rc = ESP_FAIL;
        xSemaphoreTake(s_mu, portMAX_DELAY);
        s_store_change = orb_claim_core_owner_changed(&s_sm, s_move_via);   /* BF §12 */
        s_store_owed = s_sm.reset ? ORB_OWNER_OWED_CONTENT : 0;
        xSemaphoreGive(s_mu);
        (void)xSemaphoreTake(s_store_sem, 0);
        const bool got = s_hooks.post_store && s_hooks.post_store() &&
                         xSemaphoreTake(s_store_sem, pdMS_TO_TICKS(CLAIM_STORE_WAIT_MS)) == pdTRUE;
        if (got && s_store_rc == ESP_OK) {
            snprintf(s_linked_origin, sizeof s_linked_origin, "%s", s_link->origin);
            ESP_LOGI(TAG, "CLAIM-OK %s", s_link->id);
            reset = s_sm.reset;
            xSemaphoreTake(s_mu, portMAX_DELAY);
            s_cur = *s_link;                       /* O3: the new link replaces the old whole */
            s_cur_ok = true;
            xSemaphoreGive(s_mu);
            if (s_hooks.linked) s_hooks.linked();  /* O3: the one session a claim opens */
        } else {
            ESP_LOGW(TAG, "claim: the site answered, but the link could not be saved (%s)",
                     esp_err_to_name(got ? s_store_rc : ESP_ERR_TIMEOUT));
            word = "orb-error";
            ESP_LOGI(TAG, "CLAIM-FAIL %s", word);
        }
    } else {
        ESP_LOGI(TAG, "CLAIM-FAIL %s", word);
    }
    finish(word);
    if (reset) orb_claim_reset_content();
    if (!word) orb_claim_owner_notice();            /* BF §12: the glass's line, after the result line */
}

void orb_claim_owner_notice(void)
{
    const int n = s_signed_out;
    s_signed_out = 0;
    if (n <= 0 || s_setup_boot) return;             /* nobody signed out, or no glass to say it on */
    (void)orb_confirm_notice(ORB_CLAIM_W_SIGNED_OUT_TITLE, ORB_CLAIM_W_SIGNED_OUT_BODY, ORB_LINK_NOTICE_MS);
}

/* ---- WL: the Wi-Fi link (docs/specs/wl-wifi-link-firmware.md) ------------------------------ */

static bool task_up(void);

/* §2: the stored link's origin (the server that issued this orb's token), else the build's
 * default. False when neither passes O1's grammar: nothing is called. */
static bool link_origin(char *out, size_t cap)
{
    if (s_mu) xSemaphoreTake(s_mu, portMAX_DELAY);
    /* BF §14: linked origin, else home, else the build's default */
    const char *o = orb_claim_core_link_origin(s_linked_origin, s_home, LINK_DEFAULT_ORIGIN, CLAIM_ALLOW_HTTP);
    if (o) snprintf(out, cap, "%s", o);
    else out[0] = '\0';
    if (s_mu) xSemaphoreGive(s_mu);
    return o != NULL;
}

static void link_end(const char *word)
{
    xSemaphoreTake(s_mu, portMAX_DELAY);
    orb_link_core_finish(&s_lk);
    snprintf(s_link_last, sizeof s_link_last, "%s", word ? word : "ok");
    xSemaphoreGive(s_mu);
    wipe(s_link_body, sizeof s_link_body);
    wipe(s_resp, sizeof s_resp);
    wipe(s_card, sizeof s_card);
    ESP_LOGI(TAG, "link: ended (%s)", word ? word : "linked");
}

/* Still in `state`? A press or the page left can stop the link from the LVGL task at any time;
 * whatever an answer says then, it is not acted on. */
static bool link_still(int state)
{
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool same = s_lk.state == state;
    xSemaphoreGive(s_mu);
    return same;
}

/* Sleep until `t` (monotonic us) or a stop: false when the link left `state` meanwhile. */
static bool link_wait(int state, int64_t t)
{
    for (;;) {
        if (!link_still(state)) return false;
        const int64_t left = t - now_us();
        if (left <= 0) return true;
        const int64_t ms = left / 1000 + 1;
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(ms > 1000 ? 1000 : ms));
    }
}

static void move_run(void);

static void link_run(void)
{
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool moved = s_lk.move;
    xSemaphoreGive(s_mu);
    if (moved) { move_run(); return; }                 /* SM: site A said move; no press, no card */
    const char *ver = esp_app_get_description()->version;
    uint8_t mac[6] = { 0 };
    char ua[64];
    snprintf(ua, sizeof ua, "gorb-os/%s (link)", ver);
    if (!link_origin(s_origin, sizeof s_origin)) { link_end("no-site"); return; }
    if (esp_read_mac(mac, ESP_MAC_BASE) != ESP_OK) { link_end("orb-error"); return; }
    if (!(s_hooks.leased && s_hooks.leased())) { link_end("no-wifi"); return; }

    /* The start: a hand pressed; ask the site for the codes. */
    const int blen = orb_link_core_start_body(s_link_body, sizeof s_link_body, mac, ver, orb_net_name());
    if (blen < 0) { link_end("orb-error"); return; }
    ESP_LOGI(TAG, "link call: POST %s%s", s_origin, LINK_START_PATH);
    for (;;) {
        int tr, status;
        uint32_t ra, retry = 0;
        attempt("link call", s_origin, LINK_START_PATH, s_link_body, blen, NULL, ua, &tr, &status, &ra);
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool live = s_lk.state == ORB_LINK_STARTING;
        const char *w = live ? orb_link_core_started(&s_lk, tr, status, s_resp, s_resp_n, s_resp_over, ra,
                                                     CLAIM_ALLOW_HTTP, now_us(), &retry)
                             : NULL;
        xSemaphoreGive(s_mu);
        wipe(s_resp, sizeof s_resp);
        if (!live) return;                              /* stopped meanwhile */
        if (w) { link_end(w); return; }
        if (!retry) break;
        ESP_LOGI(TAG, "link call: trying again in %u ms", (unsigned)retry);
        if (!link_wait(ORB_LINK_STARTING, now_us() + (int64_t)retry * 1000)) return;
    }
    wipe(s_link_body, sizeof s_link_body);
    ESP_LOGI(TAG, "link: a code is on the glass; waiting for the site (every %u s)", (unsigned)s_lk.interval_s);

    /* The poll, at the site's pace and within the orb's own bounds (orb_link_core). */
    for (;;) {
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool showing = s_lk.state == ORB_LINK_SHOWING;
        const bool expired = orb_link_core_expired(&s_lk, now_us());
        const bool due = orb_link_core_due(&s_lk, now_us());
        const int64_t next = s_lk.next_us < s_lk.until_us ? s_lk.next_us : s_lk.until_us;
        xSemaphoreGive(s_mu);
        if (!showing) return;
        if (expired) { link_end("expired"); return; }
        input_router_page_activity(NULL, false);       /* the code stays on the glass */
        if (!due) {
            if (!link_wait(ORB_LINK_SHOWING, next)) return;
            continue;
        }
        int tr = ORB_LINK_T_CONNECT, status = 0;        /* BF §14: no lease is no-internet, not silence */
        uint32_t ra = 0;
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const int plen = orb_link_core_poll_body(&s_lk, s_link_body, sizeof s_link_body, mac);
        xSemaphoreGive(s_mu);
        if (plen < 0) { link_end("orb-error"); return; }
        if (s_hooks.leased && s_hooks.leased())         /* no lease: a failure, nothing sent */
            attempt("link poll", s_origin, LINK_POLL_PATH, s_link_body, plen, NULL, ua, &tr, &status, &ra);
        wipe(s_link_body, sizeof s_link_body);
        const char *w = NULL;
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool live = s_lk.state == ORB_LINK_SHOWING;
        const int go = live ? orb_link_core_polled(&s_lk, tr, status, s_resp, s_resp_n, s_resp_over, ra, now_us(), &w)
                            : ORB_LINK_GO_WAIT;
        xSemaphoreGive(s_mu);
        wipe(s_resp, sizeof s_resp);
        if (!live) return;
        if (go == ORB_LINK_GO_END) { link_end(w); return; }
        if (go == ORB_LINK_GO_ASK) break;
    }

    /* Confirmed on the site: name the account on the glass, and claim only on a press. */
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const int n = orb_link_core_card(s_card, sizeof s_card, ORB_LINK_W_ASK_BODY, s_lk.account,
                                     ORB_LINK_W_NOHANDLE, s_origin);
    ESP_LOGI(TAG, "link: confirmed on the site by %s; asking on the glass",
             s_lk.account[0] ? s_lk.account : "an account with no handle");
    xSemaphoreGive(s_mu);
    if (n <= 0) { link_end("orb-error"); return; }
    const orb_confirm_t a = orb_confirm_ask(ORB_LINK_W_ASK_TITLE, s_card, ORB_CONFIRM_WAIT_MS);
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool asking = s_lk.state == ORB_LINK_ASKING;
    const bool yes = asking && orb_link_core_answered(&s_lk, a == ORB_CONFIRM_YES);
    const bool took = yes && orb_claim_core_take(&s_sm, s_lk.code, s_origin, CLAIM_ALLOW_HTTP, now_us());
    if (took) memcpy(s_held, s_sm.code, sizeof s_held);
    wipe(s_lk.code, sizeof s_lk.code);                  /* the claim machine holds it now */
    xSemaphoreGive(s_mu);
    if (!asking) return;                                /* stopped while the card was up */
    if (!yes) {
        /* SM §5: a turn-away is told to the site that issued this code, at once: the same
         * body as a poll (the device code is the link's whole identity), no token, once —
         * a timeout or a busy glass refused nothing. A move has no card, so nothing here
         * declines on a move's road. */
        int dlen = -1;
        char dbody[ORB_LINK_BODY_MAX];
        if (a == ORB_CONFIRM_NO) {
            xSemaphoreTake(s_mu, portMAX_DELAY);
            dlen = orb_link_core_poll_body(&s_lk, dbody, sizeof dbody, mac);
            xSemaphoreGive(s_mu);
        }
        if (dlen > 0) {
            int tr, status;
            uint32_t ra = 0;
            attempt("link decline", s_origin, LINK_DECLINE_PATH, dbody, dlen, NULL, ua, &tr, &status, &ra);
            wipe(dbody, sizeof dbody);
            wipe(s_resp, sizeof s_resp);
        }
        ESP_LOGI(TAG, "link: not confirmed on the glass (%s)",
                 a == ORB_CONFIRM_NO ? "turned" : a == ORB_CONFIRM_TIMEOUT ? "no answer" : "the glass was busy");
        link_end("not-confirmed");
        return;
    }
    if (!took) { link_end("busy"); return; }
    /* From here it is the cable's claim: the call, its record before CLAIM-OK, O3's session,
     * O4's takeover card (worded for this road while s_link_via holds). */
    s_link_via = true;
    run_call();
    s_link_via = false;
    link_end(strcmp(s_last, "ok") ? s_last : NULL);
}

/* ---- SM: the site move (docs/specs/sm-site-move-firmware.md) --------------------------------- *
 *
 * Site A's authenticated 200 said move:{B}: this road runs A's order — the link machine
 * against B with no hand and no card — and owes A three calls: move/code (how the owner
 * learns B's address to confirm against), and one move/done that closes the order. A's
 * token rides the two reports from RAM only; B never sees it (§3's rule 3).
 */

static const char *link_result(const char *w);

static const char *host_of_origin(const char *o)
{
    const char *h = strstr(o, "://");
    return h ? h + 3 : o;
}

/* BF §16: the glass says a move did not happen, for 8 s, as a notice (nothing to answer). The
 * words file's; the orb's own name only when K1's card can draw it (ASCII), else "This orb". */
static void move_notice(const char *from, const char *to, const char *word)
{
    char body[ORB_CONFIRM_BODY_MAX + 1];
    const char *why = !strcmp(word, "redirect") ? ORB_LINK_W_M_REDIRECT : link_result(word);
    const char *name = orb_net_name();
    bool ascii = name && name[0];
    for (const char *p = name; ascii && *p; p++) ascii = *p >= 0x20 && *p < 0x7f;
    int n = snprintf(body, sizeof body, ORB_LINK_W_M_FAILED_BODY, host_of_origin(to), why,
                     ascii ? name : ORB_LINK_W_M_THIS_ORB, host_of_origin(from));
    if (n < 0 || (size_t)n >= sizeof body)
        n = snprintf(body, sizeof body, ORB_LINK_W_M_FAILED_SHORT, host_of_origin(to), why);
    if (n < 0 || (size_t)n >= sizeof body) return;
    (void)orb_confirm_notice(ORB_LINK_W_M_FAILED_TITLE, body, ORB_LINK_NOTICE_MS);
}

/* How a move ends. `word` NULL: it went; the body tells A, best-effort (one call: the stored
 * record now names B, so A's token is gone with this report). `word` set (BF §16): A must hear
 * why, so a post A did not answer 2xx is owed — tried again at the next poll or check-in, three
 * posts in all — and the glass says so. The body comes from `to`, the road's own copy of site
 * B, never the state machine (an ending wipes it). The token leaves RAM with the report. A move
 * that failed comes home to A, whose record it still holds; a move that went leaves s_origin at
 * B, where the stored record now points. */
static void move_end(const char *from, const char *to, const char *word, const char *ua)
{
    const int n = orb_link_core_move_done_body(to, s_link_body, sizeof s_link_body, word);
    int tr = ORB_LINK_T_CONNECT, status = 0;
    if (n > 0) {
        uint32_t ra = 0;
        attempt("move done", from, MOVE_DONE_PATH, s_link_body, n, s_bearer, ua, &tr, &status, &ra);
    }
    wipe(s_bearer, sizeof s_bearer);                   /* A's token: kept only until this report */
    if (word) {
        xSemaphoreTake(s_mu, portMAX_DELAY);
        snprintf(s_origin, sizeof s_origin, "%s", from);   /* home: the next call's default */
        if (orb_link_core_report_begin(&s_report, from, to, word)) orb_link_core_report_sent(&s_report, tr, status);
        const bool owed = s_report.pending;
        xSemaphoreGive(s_mu);
        ESP_LOGI(TAG, "move done: failed (%s)%s", word, owed ? "; site A did not hear it, tried again at the next poll" : "");
    }
    link_end(word);
    if (word) move_notice(from, to, word);
}

/* BF §16: a failed move that could not even begin its report (no lease) owes it whole. */
static void move_owe(const char *from, const char *to, const char *word)
{
    xSemaphoreTake(s_mu, portMAX_DELAY);
    (void)orb_link_core_report_begin(&s_report, from, to, word);
    xSemaphoreGive(s_mu);
    link_end(word);
    move_notice(from, to, word);
}

/* BF §16: the owed report, from the claim task at the next poll or check-in (or lease). A's token
 * comes from the stored record again, and only while it still names A: a record that moved on
 * (a claim since) drops the report, which nothing could sign any more. */
static void move_report_retry(void)
{
    char from[ORB_CLAIM_ORIGIN_MAX + 1], ua[64];
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool idle = s_lk.state == ORB_LINK_IDLE && s_sm.state == ORB_CLAIM_IDLE;
    const int n = idle ? orb_link_core_report_body(&s_report, s_link_body, sizeof s_link_body) : 0;
    snprintf(from, sizeof from, "%s", s_report.from);
    xSemaphoreGive(s_mu);
    if (n <= 0 || !(s_hooks.leased && s_hooks.leased())) return;
    memcpy(s_origin, from, sizeof s_origin);           /* load_bearer's origin check: site A */
    if (!load_bearer()) {
        wipe(s_bearer, sizeof s_bearer);
        xSemaphoreTake(s_mu, portMAX_DELAY);
        memset(&s_report, 0, sizeof s_report);
        xSemaphoreGive(s_mu);
        ESP_LOGW(TAG, "move done: the record no longer names site A; the report is dropped");
        return;
    }
    snprintf(ua, sizeof ua, "gorb-os/%s (link)", esp_app_get_description()->version);
    int tr = ORB_LINK_T_CONNECT, status = 0;
    uint32_t ra = 0;
    attempt("move done", from, MOVE_DONE_PATH, s_link_body, n, s_bearer, ua, &tr, &status, &ra);
    wipe(s_bearer, sizeof s_bearer);
    xSemaphoreTake(s_mu, portMAX_DELAY);
    orb_link_core_report_sent(&s_report, tr, status);
    const bool owed = s_report.pending;
    xSemaphoreGive(s_mu);
    ESP_LOGI(TAG, "move done: the owed report %s", owed ? "was not heard; tried again later" : "is closed");
}

void orb_claim_move_report_kick(void)
{
    if (!s_mu || !s_task) return;
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool owed = s_report.pending;
    xSemaphoreGive(s_mu);
    if (owed) xTaskNotifyGive(s_task);
}

/* A stopped mid-move (a press, the page, the menu): no report — a stopped order is not a
 * refused one, and A's moveTo expires on the site's own clock. The token still goes. */
static void move_abandon(void)
{
    wipe(s_bearer, sizeof s_bearer);
}

static void move_run(void)
{
    const char *ver = esp_app_get_description()->version;
    uint8_t mac[6] = { 0 };
    char ua[64];
    snprintf(ua, sizeof ua, "gorb-os/%s (link)", ver);
    char from[ORB_CLAIM_ORIGIN_MAX + 1];
    char to[ORB_CLAIM_ORIGIN_MAX + 1];
    xSemaphoreTake(s_mu, portMAX_DELAY);
    snprintf(to, sizeof to, "%s", s_lk.move_origin);
    xSemaphoreGive(s_mu);
    if (!link_origin(s_origin, sizeof s_origin)) { link_end("no-site"); return; }
    snprintf(from, sizeof from, "%s", s_origin);       /* site A: both reports go here */
    if (!orb_claim_origin_ok(to, false) || !strcmp(to, from)) { link_end("orb-error"); return; }
    if (esp_read_mac(mac, ESP_MAC_BASE) != ESP_OK) { link_end("orb-error"); return; }
    if (!(s_hooks.leased && s_hooks.leased())) { move_owe(from, to, "no-wifi"); return; }
    /* A's token, for both reports. The stored record still names A, and the load's own
     * origin check is what admits it: a record that is not A's yields nothing. */
    if (!load_bearer()) { link_end("orb-error"); return; }

    /* The link, run against B: the same start, the same pace, the same bounds. */
    const int blen = orb_link_core_start_body(s_link_body, sizeof s_link_body, mac, ver, orb_net_name());
    if (blen < 0) { move_abandon(); link_end("orb-error"); return; }
    ESP_LOGI(TAG, "move: POST %s%s", to, LINK_START_PATH);
    for (;;) {
        int tr, status;
        uint32_t ra, retry = 0;
        attempt("link call", to, LINK_START_PATH, s_link_body, blen, NULL, ua, &tr, &status, &ra);
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool live = s_lk.state == ORB_LINK_STARTING;
        const char *w = live ? orb_link_core_started(&s_lk, tr, status, s_resp, s_resp_n, s_resp_over, ra,
                                                     false, now_us(), &retry)    /* a move is https, always */
                             : NULL;
        xSemaphoreGive(s_mu);
        wipe(s_resp, sizeof s_resp);
        if (!live) { move_abandon(); return; }
        if (w) { move_end(from, to, w, ua); return; }
        if (!retry) break;
        if (!link_wait(ORB_LINK_STARTING, now_us() + (int64_t)retry * 1000)) { move_abandon(); return; }
    }
    wipe(s_link_body, sizeof s_link_body);

    /* The code goes to A before the first poll: without it A cannot name B's address to
     * the owner, and the confirmation has nothing to be given against. */
    for (;;) {
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const int clen = orb_link_core_move_code_body(&s_lk, s_link_body, sizeof s_link_body, now_us());
        xSemaphoreGive(s_mu);
        if (clen < 0) { move_end(from, to, "orb-error", ua); return; }
        int tr, status;
        uint32_t ra, retry = 0;
        attempt("move code", from, MOVE_CODE_PATH, s_link_body, clen, s_bearer, ua, &tr, &status, &ra);
        wipe(s_link_body, sizeof s_link_body);
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool live = s_lk.state == ORB_LINK_SHOWING;
        const char *w = live ? orb_link_core_move_reported(&s_lk, tr, status, ra, &retry) : NULL;
        xSemaphoreGive(s_mu);
        wipe(s_resp, sizeof s_resp);
        if (!live) { move_abandon(); return; }
        if (w) { move_end(from, to, w, ua); return; }
        if (!retry) break;
        if (!link_wait(ORB_LINK_SHOWING, now_us() + (int64_t)retry * 1000)) { move_abandon(); return; }
    }
    ESP_LOGI(TAG, "move: site A holds the order; polling site B (every %u s)", (unsigned)s_lk.interval_s);

    /* The poll, B's pace, orb bounds — and no card: the answer's GO_MOVE is the claim's
     * go (orb_link_core_polled). */
    for (;;) {
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool showing = s_lk.state == ORB_LINK_SHOWING;
        const bool expired = orb_link_core_expired(&s_lk, now_us());
        const bool due = orb_link_core_due(&s_lk, now_us());
        const int64_t next = s_lk.next_us < s_lk.until_us ? s_lk.next_us : s_lk.until_us;
        xSemaphoreGive(s_mu);
        if (!showing) { move_abandon(); return; }
        if (expired) { move_end(from, to, "expired", ua); return; }
        input_router_page_activity(NULL, false);       /* the code stays on the glass */
        if (!due) {
            if (!link_wait(ORB_LINK_SHOWING, next)) { move_abandon(); return; }
            continue;
        }
        int tr = ORB_LINK_T_CONNECT, status = 0;        /* BF §14: no lease is no-internet, not silence */
        uint32_t ra = 0;
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const int plen = orb_link_core_poll_body(&s_lk, s_link_body, sizeof s_link_body, mac);
        xSemaphoreGive(s_mu);
        if (plen < 0) { move_end(from, to, "orb-error", ua); return; }
        if (s_hooks.leased && s_hooks.leased())         /* no lease: a failure, nothing sent */
            attempt("link poll", to, LINK_POLL_PATH, s_link_body, plen, NULL, ua, &tr, &status, &ra);
        wipe(s_link_body, sizeof s_link_body);
        const char *w = NULL;
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool live = s_lk.state == ORB_LINK_SHOWING;
        const int go = live ? orb_link_core_polled(&s_lk, tr, status, s_resp, s_resp_n, s_resp_over, ra, now_us(), &w)
                            : ORB_LINK_GO_WAIT;
        xSemaphoreGive(s_mu);
        wipe(s_resp, sizeof s_resp);
        if (!live) { move_abandon(); return; }
        if (go == ORB_LINK_GO_END) { move_end(from, to, w, ua); return; }
        if (go == ORB_LINK_GO_MOVE) break;
    }

    /* Approved: the claim machine takes B's code and B's origin (https, never the dev
     * http) — and from here the cable's claim does the rest: one call, its record before
     * CLAIM-OK, O3's session. The takeover card is barred (§3's rule 3): s_move_via. */
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool took = orb_claim_core_take(&s_sm, s_lk.code, to, false, now_us());
    if (took) memcpy(s_held, s_sm.code, sizeof s_held);
    wipe(s_lk.code, sizeof s_lk.code);                  /* the claim machine holds it now */
    xSemaphoreGive(s_mu);
    if (!took) { move_end(from, to, "busy", ua); return; }
    xSemaphoreTake(s_mu, portMAX_DELAY);
    memcpy(s_origin, to, sizeof s_origin);              /* the claim calls B, as s_sm.origin says */
    xSemaphoreGive(s_mu);
    ESP_LOGI(TAG, "move: site A approved; claiming at site B");
    s_link_via = true;
    s_move_via = true;
    run_call();
    s_move_via = false;
    s_link_via = false;
    const char *word = strcmp(s_last, "ok") ? s_last : NULL;
    move_end(from, to, word, ua);                           /* R3: the report follows the stored record */
}

/* Site A's answer named site B (orb_studio.c checked the grammar and that this is not
 * home). No card, no press: the order itself is the user's yes. Busy or unlinked: ignored. */
void orb_claim_link_move(const char *origin)
{
    if (!s_mu || !origin || !origin[0]) return;
    bool begun = false;
    xSemaphoreTake(s_mu, portMAX_DELAY);
    if (s_lk.state == ORB_LINK_IDLE && s_sm.state == ORB_CLAIM_IDLE && s_linked_origin[0] &&
        strcmp(origin, s_linked_origin) != 0)
        begun = orb_link_core_move_begin(&s_lk, origin, now_us());
    xSemaphoreGive(s_mu);
    if (!begun) {
        ESP_LOGI(TAG, "link: the site's move was ignored (busy, or not a move away from home)");
        return;
    }
    ESP_LOGI(TAG, "move: the site moved this orb");
    if (!task_up()) {
        ESP_LOGW(TAG, "move: no memory for the claim's task");
        link_end("orb-error");
        return;
    }
    xTaskNotifyGive(s_task);
}

void orb_claim_link_press(bool physical)
{
    if (!s_mu) return;
    bool begun = false, stopped = false;
    xSemaphoreTake(s_mu, portMAX_DELAY);
    if (s_lk.state != ORB_LINK_IDLE) {
        stopped = orb_link_core_cancel(&s_lk);          /* any press stops a running link */
        if (stopped) snprintf(s_link_last, sizeof s_link_last, "stopped");
    } else if (physical) {                              /* only a hand starts one */
        begun = s_sm.state == ORB_CLAIM_IDLE && orb_link_core_begin(&s_lk, now_us());
        if (!begun) snprintf(s_link_last, sizeof s_link_last, "busy");
        else s_link_last[0] = '\0';
    }
    xSemaphoreGive(s_mu);
    if (stopped) ESP_LOGI(TAG, "link: stopped");
    if (begun && !task_up()) {
        ESP_LOGW(TAG, "link: no memory for the claim's task");
        link_end("orb-error");
        return;
    }
    if ((begun || stopped) && s_task) xTaskNotifyGive(s_task);
}

void orb_claim_link_leave(void)
{
    if (!s_mu) return;
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool stopped = orb_link_core_cancel(&s_lk);
    if (stopped) snprintf(s_link_last, sizeof s_link_last, "stopped");
    xSemaphoreGive(s_mu);
    if (stopped) {
        ESP_LOGI(TAG, "link: stopped (the page was left)");
        if (s_task) xTaskNotifyGive(s_task);
    }
}

int orb_claim_link_state(void)
{
    if (!s_mu) return ORB_LINK_IDLE;
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const int st = s_lk.state;
    xSemaphoreGive(s_mu);
    return st;
}

bool orb_claim_link_glass(char *qr, size_t qrcap, char *user, size_t usercap, char *typed, size_t typedcap)
{
    if (qr && qrcap) qr[0] = '\0';
    if (user && usercap) user[0] = '\0';
    if (typed && typedcap) typed[0] = '\0';
    if (!s_mu) return false;
    char where[ORB_LINK_URI_MAX + 1], tail[8];
    uint8_t mac[6] = { 0 };
    const bool have_mac = esp_read_mac(mac, ESP_MAC_BASE) == ESP_OK;
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool on = s_lk.state == ORB_LINK_SHOWING;
    if (on) {
        if (qr) orb_link_core_qr_text(&s_lk, qr, qrcap);
        if (user) snprintf(user, usercap, "%s", s_lk.user);
        orb_link_core_typed(&s_lk, where, sizeof where);
    }
    xSemaphoreGive(s_mu);
    if (on && typed) {
        if (have_mac) orb_link_core_tail(mac, tail, sizeof tail);
        else tail[0] = '\0';
        snprintf(typed, typedcap, ORB_LINK_W_TYPE, where, tail);
    }
    return on;
}

static const char *link_result(const char *w)
{
    static char other[40];
    if (!w || !w[0]) return ORB_LINK_W_IDLE;
    if (!strcmp(w, "ok"))            return ORB_LINK_W_R_OK;
    if (!strcmp(w, "no-wifi"))       return ORB_LINK_W_R_NO_WIFI;
    if (!strcmp(w, "no-site"))       return ORB_LINK_W_NO_SITE;
    if (!strcmp(w, "no-internet"))   return ORB_LINK_W_R_NO_INTERNET;
    if (!strcmp(w, "site-silent"))   return ORB_LINK_W_R_NO_INTERNET;   /* BF §14: the same glass words */
    if (!strcmp(w, "tls"))           return ORB_LINK_W_R_TLS;
    if (!strcmp(w, "redirect"))      return ORB_LINK_W_R_REDIRECT;
    if (!strcmp(w, "server"))        return ORB_LINK_W_R_SERVER;
    if (!strcmp(w, "refused"))       return ORB_LINK_W_R_REFUSED;
    if (!strcmp(w, "busy"))          return ORB_LINK_W_R_BUSY;
    if (!strcmp(w, "expired") || !strcmp(w, "used") || !strcmp(w, "invalid")) return ORB_LINK_W_R_EXPIRED;
    if (!strcmp(w, "declined"))      return ORB_LINK_W_R_DECLINED;
    if (!strcmp(w, "not-confirmed")) return ORB_LINK_W_R_NOT_CONFIRMED;
    if (!strcmp(w, "owned"))         return ORB_LINK_W_R_OWNED;
    if (!strcmp(w, "limit"))         return ORB_LINK_W_R_LIMIT;
    if (!strcmp(w, "orb-error"))     return ORB_LINK_W_R_ORB_ERROR;
    if (!strcmp(w, "stopped"))       return ORB_LINK_W_R_STOPPED;
    snprintf(other, sizeof other, ORB_LINK_W_R_OTHER, w);
    return other;
}

void orb_claim_link_row(char *out, unsigned outsz, bool qr_rested)
{
    if (!out || !outsz) return;
    char user[ORB_LINK_USER_LEN + 1] = "", last[sizeof s_link_last];
    if (!s_mu) { snprintf(out, outsz, "%s", ORB_LINK_W_IDLE); return; }
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const int st = s_lk.state;
    if (st == ORB_LINK_SHOWING) snprintf(user, sizeof user, "%s", s_lk.user);
    snprintf(last, sizeof last, "%s", s_link_last);
    xSemaphoreGive(s_mu);
    switch (st) {
    case ORB_LINK_STARTING: snprintf(out, outsz, "%s", ORB_LINK_W_STARTING); break;
    case ORB_LINK_SHOWING:  snprintf(out, outsz, qr_rested ? ORB_LINK_W_SHOWING_HID : ORB_LINK_W_SHOWING, user); break;
    case ORB_LINK_ASKING:   snprintf(out, outsz, "%s", ORB_LINK_W_ASKING); break;
    case ORB_LINK_CLAIMING: snprintf(out, outsz, "%s", ORB_LINK_W_CLAIMING); break;
    default:                snprintf(out, outsz, "%s", link_result(last)); break;
    }
}

void orb_claim_link_site(char *out, unsigned outsz)
{
    if (!out || !outsz) return;
    char o[ORB_CLAIM_ORIGIN_MAX + 1];
    const bool linked = s_linked_origin[0] != '\0';
    if (!link_origin(o, sizeof o)) { snprintf(out, outsz, "%s", ORB_LINK_W_NO_SITE); return; }
    const char *host = strstr(o, "://");
    snprintf(out, outsz, linked ? ORB_LINK_W_LINKED_TO : ORB_LINK_W_LINKS_TO, host ? host + 3 : o);
}

/* SM: the page's header while a moved link runs — the words file's, filled with site B's
 * host by the core. False (out "") the rest of the time. */
bool orb_claim_link_moving(char *out, unsigned outsz)
{
    if (!out || !outsz) return false;
    out[0] = '\0';
    if (!s_mu) return false;
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool moved = orb_link_core_move_header(&s_lk, ORB_LINK_W_MOVE_TO, out, outsz);
    xSemaphoreGive(s_mu);
    return moved;
}

/* BF §3: a linked orb asks before the call. The card is K1's physical-knob ask (the menu paints
 * it in the dial, the setup screen in a setup boot); only a press lets the code go, and a turn
 * keeps the glass quiet for 30 s (the core's declined-wait). */
static void confirm_card(void)
{
    ESP_LOGI(TAG, "CLAIM-CONFIRM");
    const orb_confirm_t a = orb_confirm_ask(ORB_CLAIM_W_CONFIRM_TITLE, ORB_CLAIM_W_CONFIRM_BODY, ORB_CONFIRM_WAIT_MS);
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool yes = orb_claim_core_confirmed(&s_sm, a == ORB_CONFIRM_YES, a == ORB_CONFIRM_NO, now_us());
    xSemaphoreGive(s_mu);
    if (yes) {
        ESP_LOGI(TAG, "claim: confirmed on the glass");
        return;
    }
    ESP_LOGI(TAG, "claim: not confirmed on the glass (%s)",
             a == ORB_CONFIRM_NO ? "turned" : a == ORB_CONFIRM_TIMEOUT ? "no answer" : "the glass was busy");
    ESP_LOGI(TAG, "CLAIM-FAIL not-confirmed");
    finish("not-confirmed");
}

static void claim_task(void *arg)
{
    (void)arg;
    orb_tls_mem_psram_for_me();                    /* this task's TLS sessions live in PSRAM */
    for (;;) {
        /* Idle: asleep until a CLAIM or a lease. Held: awake each second for the expiry. */
        ulTaskNotifyTake(pdTRUE, orb_claim_busy() ? pdMS_TO_TICKS(1000) : portMAX_DELAY);
        int64_t now = now_us();
        const bool leased = s_hooks.leased && s_hooks.leased();
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool linked = s_linked_origin[0] != '\0';
        const bool expired = orb_claim_core_expire(&s_sm, now);
        const bool ask = orb_claim_core_confirm(&s_sm, linked);
        xSemaphoreGive(s_mu);
        if (expired) {
            ESP_LOGI(TAG, "CLAIM-FAIL expired");
            finish("expired");
        }
        if (ask) confirm_card();                   /* up to 60 s; the press, or the claim ends */
        now = now_us();
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool go = orb_claim_core_start(&s_sm, leased, linked, now);
        if (go) {
            memcpy(s_held, s_sm.code, sizeof s_held);
            memcpy(s_origin, s_sm.origin, sizeof s_origin);
        }
        xSemaphoreGive(s_mu);
        if (go) run_call();
        if (orb_claim_link_state() == ORB_LINK_STARTING) link_run();   /* WL: a hand pressed, or SM: the site moved */
        move_report_retry();                       /* BF §16: a failed move's report A has not heard */
    }
}

static bool task_up(void)
{
    if (s_task) return true;
    StackType_t *stk = heap_caps_malloc(CLAIM_STACK, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    StaticTask_t *tcb = heap_caps_calloc(1, sizeof *tcb, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (stk && tcb) s_task = xTaskCreateStatic(claim_task, "orbclaim", CLAIM_STACK, NULL, CLAIM_PRIO, stk, tcb);
    if (!s_task) {
        heap_caps_free(stk);
        heap_caps_free(tcb);
    }
    return s_task != NULL;
}

/* ---- the boot kind ----------------------------------------------------------------------- */

void orb_claim_set_setup_boot(bool setup_boot) { s_setup_boot = setup_boot; }

/* ---- the verbs ------------------------------------------------------------------------- */

void orb_claim_init(const orb_claim_hooks_t *hooks)
{
    if (s_mu) return;
    if (hooks) s_hooks = *hooks;
    orb_claim_core_init(&s_sm);
    s_mu = xSemaphoreCreateMutexStatic(&s_mu_buf);
    s_store_sem = xSemaphoreCreateBinaryStatic(&s_store_buf);
    load_link();
    ESP_LOGI(TAG, "site link: %s", s_linked_origin[0] ? "linked" : "not linked");
    (void)orb_claim_owner_boot();                   /* loaded already by the gate; a no-op then */
    if ((orb_claim_owed() & ORB_OWNER_OWED_CONTENT) && !s_setup_boot) {
        ESP_LOGW(TAG, "reset content: owed from the last boot");
        orb_claim_reset_content();                  /* BF §12 H12.5: before the dial's first theme */
    }
}

void orb_claim_serial(const char *operand)
{
    if (!s_mu) {                                    /* no init, no claim: the module never came up */
        ESP_LOGI(TAG, "CLAIM-FAIL orb-error");
        return;
    }
    /* BF §3: every boot takes the line. On a linked orb the card's press is the guard. */
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const char *reply = orb_claim_core_line(&s_sm, operand, CLAIM_ALLOW_HTTP, now_us());
    const bool held = s_sm.state == ORB_CLAIM_HELD;
    xSemaphoreGive(s_mu);
    ESP_LOGI(TAG, "%s", reply);
    if (!held) return;
    if (task_up()) {
        xTaskNotifyGive(s_task);                    /* a lease already held: the call goes now */
        return;
    }
    ESP_LOGW(TAG, "claim: no memory for the claim's task");
    ESP_LOGI(TAG, "CLAIM-FAIL orb-error");
    snprintf(s_last, sizeof s_last, "orb-error");
    xSemaphoreTake(s_mu, portMAX_DELAY);
    orb_claim_core_finish(&s_sm);
    xSemaphoreGive(s_mu);
    if (s_hooks.post_done) s_hooks.post_done();
}

void orb_claim_on_lease(void)
{
    if (s_task) xTaskNotifyGive(s_task);
}

bool orb_claim_busy(void) { return orb_claim_core_busy(&s_sm); }

bool orb_claim_linked(void) { return s_linked_origin[0] != '\0'; }

bool orb_claim_setup_restart_due(bool sta_up, bool creds)
{
    static bool s_restarted;                        /* one restart per setup boot (A15.2) */
    if (!s_mu) return false;
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool due = !orb_claim_core_busy(&s_sm) &&
                     orb_claim_core_setup_restart(s_last, s_setup_boot, sta_up, creds, s_restarted);
    if (due) s_restarted = true;
    xSemaphoreGive(s_mu);
    if (due) ESP_LOGI(TAG, "SETUP-RESTART dial");
    return due;
}

void orb_claim_describe(char *out, unsigned outsz)
{
    if (!out || !outsz) return;
    const int st = s_sm.state;
    if (st == ORB_CLAIM_CALLING || st == ORB_CLAIM_ASKING) snprintf(out, outsz, "%s", ORB_CLAIM_W_D_CALLING);
    else if (st == ORB_CLAIM_CONFIRMING) snprintf(out, outsz, "%s", ORB_CLAIM_W_D_CONFIRMING);
    else if (st == ORB_CLAIM_HELD) snprintf(out, outsz, "%s", ORB_CLAIM_W_D_HELD);
    else if (s_last[0] && strcmp(s_last, "ok")) snprintf(out, outsz, ORB_CLAIM_W_D_LAST, s_last);
    else if (s_linked_origin[0]) {
        const char *host = strstr(s_linked_origin, "://");
        snprintf(out, outsz, ORB_CLAIM_W_D_LINKED, host ? host + 3 : s_linked_origin);
    }
    else                           snprintf(out, outsz, "%s", ORB_CLAIM_W_D_NONE);
}

/* ---- O3: the link's reader and eraser ------------------------------------------------------- */

bool orb_claim_link_get(orb_claim_link_t *out)
{
    if (!out) return false;
    memset(out, 0, sizeof *out);
    if (!s_mu) return false;
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool ok = s_cur_ok;
    if (ok) *out = s_cur;
    xSemaphoreGive(s_mu);
    return ok;
}

esp_err_t orb_claim_relink_on_radio(const orb_claim_link_t *link, uint8_t owed)
{
    uint8_t rec[ORB_CLAIM_REC_MAX];               /* this task's internal stack: flash-safe */
    esp_err_t e = ESP_ERR_INVALID_ARG;
    const size_t n = link ? orb_claim_rec_write(link, rec, sizeof rec) : 0;
    nvs_handle_t h;
    if (n) e = owner_commit(true, owed);          /* BF §12: a handover is an owner change, always */
    if (n && e == ESP_OK &&
        (e = nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READWRITE, &h)) == ESP_OK) {
        /* One entry, one commit (O1 §5): the old token is overwritten in the same write. */
        e = nvs_set_blob(h, CLAIM_NVS_KEY, rec, n);
        if (e == ESP_OK) e = nvs_commit(h);
        nvs_close(h);
    }
    wipe(rec, sizeof rec);
    if (e == ESP_OK) {
        if (s_mu) xSemaphoreTake(s_mu, portMAX_DELAY);
        s_cur = *link;                            /* the new link replaces the old whole */
        s_cur_ok = true;
        snprintf(s_linked_origin, sizeof s_linked_origin, "%s", link->origin);
        if (s_mu) xSemaphoreGive(s_mu);
        if (s_hooks.owner_purge) s_signed_out = s_hooks.owner_purge();   /* BF §12: before the new token's first call */
        (void)home_store(link->origin);                   /* BF §14: the server that answered */
        orb_lic_store_clear();                            /* M1f: a handover is an owner change */
        orb_lic_store_flush();
    }
    ESP_LOGI(TAG, "site link: the handover's new link %s (%s)", e == ESP_OK ? "is stored" : "was NOT stored",
             esp_err_to_name(e));
    return e;
}

void orb_claim_unlink_on_radio(void)
{
    nvs_handle_t h;
    esp_err_t e = nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READWRITE, &h);
    if (e == ESP_OK) {
        e = nvs_erase_key(h, CLAIM_NVS_KEY);
        if (e == ESP_OK || e == ESP_ERR_NVS_NOT_FOUND) e = nvs_commit(h);
        nvs_close(h);
    }
    if (s_mu) xSemaphoreTake(s_mu, portMAX_DELAY);
    wipe(&s_cur, sizeof s_cur);
    s_cur_ok = false;
    s_linked_origin[0] = '\0';
    wipe(s_bearer, sizeof s_bearer);   /* SM: the record is gone, so its RAM bearer is gone too */
    if (s_mu) xSemaphoreGive(s_mu);
    orb_lic_store_clear();             /* M1f: no link, no holder: paid apps hold at the next boot */
    orb_lic_store_flush();
    ESP_LOGW(TAG, "site link: the site refused this orb's token; the record is erased (%s)",
             esp_err_to_name(e));
}

/* ---- FLASHING (§6) ------------------------------------------------------------------------ */

static bool               s_parked;
static esp_timer_handle_t s_flash_timer;

static void park_job(void *arg)
{
    (void)arg;
    if (!s_parked) s_parked = orb_theme_upload_park(0, orb_boot_word(ORB_BOOT_UPDATING_USB));
}

static void unpark_job(void *arg)
{
    (void)arg;
    if (s_parked) {
        orb_theme_upload_unpark();
        s_parked = false;
        ESP_LOGI(TAG, "FLASHING: no flash came; the dial is back");
    }
}

static void flash_timer_cb(void *arg)
{
    (void)arg;
    /* The jobs worker may be busy; try again shortly rather than leave the dial parked. */
    if (orb_jobs_post(unpark_job, NULL, 0) != ESP_OK && s_flash_timer)
        esp_timer_start_once(s_flash_timer, 5 * 1000000ULL);
}

void orb_claim_flashing(bool setup_boot)
{
    ESP_LOGI(TAG, "FLASHING-ACK");
    if (setup_boot) return;                         /* no dial to stop; the QR stays */
    if (!s_flash_timer) {
        const esp_timer_create_args_t a = { .callback = flash_timer_cb, .name = "orbflash" };
        if (esp_timer_create(&a, &s_flash_timer) != ESP_OK) return;
    }
    esp_timer_stop(s_flash_timer);
    esp_timer_start_once(s_flash_timer, (uint64_t)FLASH_PARK_S * 1000000ULL);
    if (orb_jobs_post(park_job, NULL, 0) != ESP_OK)
        ESP_LOGW(TAG, "FLASHING: the jobs worker is busy; the dial keeps running");
}

#else  /* !CONFIG_ORB_NET_ENABLE: no radio, no claim */

void orb_claim_init(const orb_claim_hooks_t *hooks) { (void)hooks; }
void orb_claim_serial(const char *operand) { (void)operand; }
void orb_claim_flashing(bool setup_boot) { (void)setup_boot; }
void orb_claim_on_lease(void) {}
bool orb_claim_busy(void) { return false; }
bool orb_claim_linked(void) { return false; }
bool orb_claim_setup_restart_due(bool sta_up, bool creds) { (void)sta_up; (void)creds; return false; }
void orb_claim_store_on_radio(void) {}
void orb_claim_load_on_radio(void) {}
void orb_claim_set_setup_boot(bool setup_boot) { (void)setup_boot; }
void orb_claim_describe(char *out, unsigned outsz) { if (out && outsz) snprintf(out, outsz, "no networking in this build"); }
bool orb_claim_link_get(orb_claim_link_t *out) { if (out) memset(out, 0, sizeof *out); return false; }
esp_err_t orb_claim_relink_on_radio(const orb_claim_link_t *link, uint8_t owed) { (void)link; (void)owed; return ESP_ERR_NOT_SUPPORTED; }
uint32_t orb_claim_owner_boot(void) { return 0; }
uint8_t orb_claim_owed(void) { return 0; }
void orb_claim_owed_done(uint8_t bit) { (void)bit; }
void orb_claim_reset_content(void) {}
void orb_claim_unlink_on_radio(void) {}
void orb_claim_link_press(bool physical) { (void)physical; }
void orb_claim_link_leave(void) {}
int  orb_claim_link_state(void) { return 0; }
bool orb_claim_link_glass(char *qr, size_t qrcap, char *user, size_t usercap, char *typed, size_t typedcap)
{
    if (qr && qrcap) qr[0] = '\0';
    if (user && usercap) user[0] = '\0';
    if (typed && typedcap) typed[0] = '\0';
    return false;
}
void orb_claim_link_row(char *out, unsigned outsz, bool qr_rested) { (void)qr_rested; if (out && outsz) snprintf(out, outsz, "no networking in this build"); }
void orb_claim_link_site(char *out, unsigned outsz) { if (out && outsz) out[0] = '\0'; }
void orb_claim_link_move(const char *origin) { (void)origin; }
void orb_claim_move_report_kick(void) {}
void orb_claim_owner_notice(void) {}
void orb_claim_home_serial(const char *operand) { (void)operand; }
bool orb_claim_link_moving(char *out, unsigned outsz) { if (out && outsz) out[0] = '\0'; return false; }

#endif
