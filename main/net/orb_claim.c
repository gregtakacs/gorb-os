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
#include "orb_claim_words.h"  /* O4: the takeover card's words */
#include "orb_confirm.h"      /* O4: K1's knob card asks the takeover on the glass */
#include "orb_https.h"
#include "orb_jobs.h"
#include "orb_theme.h"       /* FLASHING: the store door's own park (orb_theme_upload_park) */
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
#define CLAIM_PATH          "/api/orb/v1/claim"
#define TAKEOVER_PATH       "/api/orb/v1/takeover"   /* O4 §3.2: the bearer goes here alone */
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
static volatile bool       s_first_boot;
static volatile bool       s_setup_boot;     /* O4: no menu runs to paint a takeover card */
static volatile bool       s_load_ok;        /* O4: load_on_radio found this origin's token */
static portMUX_TYPE        s_win_mux = portMUX_INITIALIZER_UNLOCKED;
static int64_t             s_usb_until_us;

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
/* O3: the stored link whole, for Studio Mode's calls (orb_claim_link_get); s_mu guards it. */
EXT_RAM_BSS_ATTR static orb_claim_link_t s_cur;
static bool                      s_cur_ok;
static char                      s_last[16];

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
    if (nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READONLY, &h) != ESP_OK)
        return;                                    /* never claimed: nothing stored */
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

void orb_claim_store_on_radio(void)
{
    uint8_t rec[ORB_CLAIM_REC_MAX];               /* this task's internal stack: flash-safe */
    esp_err_t e = ESP_FAIL;
    const size_t n = orb_claim_rec_write(s_link, rec, sizeof rec);
    nvs_handle_t h;
    if (n && nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READWRITE, &h) == ESP_OK) {
        /* One entry, one commit: NVS writes an entry whole, so a power cut leaves the old
         * record or the new one — never one claim's origin beside another's token. */
        e = nvs_set_blob(h, CLAIM_NVS_KEY, rec, n);
        if (e == ESP_OK) e = nvs_commit(h);
        nvs_close(h);
    }
    wipe(rec, sizeof rec);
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
        s_resp_n = 0;
        s_resp_over = false;
        orb_https_t *h = internal_room() ? orb_https_new(s_origin, ua, false, CLAIM_TIMEOUT_MS) : NULL;
        if (!h) {
            tr = ORB_CLAIM_T_NOMEM;
        } else {
            orb_https_set_header(h, "Content-Type", "application/json");
            if (bearer) orb_https_set_header(h, "Authorization", bearer);
            orb_https_result_t r;
            memset(&r, 0, sizeof r);
            const esp_err_t e = orb_https_request(h, ORB_HTTPS_POST, path, s_body, (size_t)blen,
                                                  sink, NULL, &r);
            status = r.status;
            ra = r.retry_after_s;
            if (status <= 0) tr = classify(h, e);
            ESP_LOGI(TAG, "claim call: status %d (%s), %u B in %u ms", status, esp_err_to_name(e),
                     (unsigned)s_resp_n, (unsigned)r.total_ms);
            orb_https_free(h);
        }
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
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool ask = orb_claim_core_ask(&s_sm, s_linked_origin, s_setup_boot);
    xSemaphoreGive(s_mu);
    if (!ask) return word;
    ESP_LOGI(TAG, "CLAIM-CONFIRM");
    const orb_confirm_t a = orb_confirm_ask(ORB_CLAIM_W_TAKEOVER_TITLE, ORB_CLAIM_W_TAKEOVER_BODY,
                                            ORB_CONFIRM_WAIT_MS);
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const bool go = orb_claim_core_answered(&s_sm, a == ORB_CONFIRM_YES, now_us());
    xSemaphoreGive(s_mu);
    if (!go) {
        ESP_LOGI(TAG, "takeover: not confirmed on the glass (%s)",
                 a == ORB_CONFIRM_NO ? "turned" : a == ORB_CONFIRM_TIMEOUT ? "no answer" : "the glass was busy");
        return "not-confirmed";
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

/* O4 §5.3: the answer said resetContent — every theme goes, on the jobs worker. A busy worker
 * is tried again every 5 s for a minute. */
static void post_reset(void)
{
    if (orb_theme_post_reset_all() == ESP_OK) {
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
    ESP_LOGE(TAG, "reset content: the jobs worker stayed busy; the themes, places and home were NOT removed");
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
}

static void claim_task(void *arg)
{
    (void)arg;
    orb_tls_mem_psram_for_me();                    /* this task's TLS sessions live in PSRAM */
    for (;;) {
        /* Idle: asleep until a CLAIM or a lease. Held: awake each second for the expiry. */
        ulTaskNotifyTake(pdTRUE, orb_claim_busy() ? pdMS_TO_TICKS(1000) : portMAX_DELAY);
        const int64_t now = now_us();
        const bool leased = s_hooks.leased && s_hooks.leased();
        xSemaphoreTake(s_mu, portMAX_DELAY);
        const bool expired = orb_claim_core_expire(&s_sm, now);
        const bool go = orb_claim_core_start(&s_sm, leased, now);
        if (go) {
            memcpy(s_held, s_sm.code, sizeof s_held);
            memcpy(s_origin, s_sm.origin, sizeof s_origin);
        }
        xSemaphoreGive(s_mu);
        if (expired) {
            ESP_LOGI(TAG, "CLAIM-FAIL expired");
            finish("expired");
        }
        if (go) run_call();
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

/* ---- the window ------------------------------------------------------------------------- */

static bool window_open(void)
{
    if (s_first_boot) return true;
    taskENTER_CRITICAL(&s_win_mux);
    const bool open = now_us() < s_usb_until_us;
    taskEXIT_CRITICAL(&s_win_mux);
    return open;
}

void orb_claim_usb_window(bool open)
{
    taskENTER_CRITICAL(&s_win_mux);
    s_usb_until_us = open ? now_us() + ORB_CLAIM_USB_WINDOW_US : 0;
    taskEXIT_CRITICAL(&s_win_mux);
    ESP_LOGI(TAG, "set up over USB: %s", open ? "open for 5 minutes" : "closed");
}

int orb_claim_usb_window_left_s(void)
{
    taskENTER_CRITICAL(&s_win_mux);
    const int64_t left = s_usb_until_us - now_us();
    taskEXIT_CRITICAL(&s_win_mux);
    return left > 0 ? (int)((left + 999999) / 1000000) : 0;
}

void orb_claim_set_first_boot(bool first_boot) { s_first_boot = first_boot; }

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
}

void orb_claim_serial(const char *operand)
{
    if (!s_mu) {                                    /* no init, no claim: the door is shut */
        ESP_LOGI(TAG, "CLAIM-NAK not-in-setup");
        return;
    }
    const bool win = window_open();
    xSemaphoreTake(s_mu, portMAX_DELAY);
    const char *reply = orb_claim_core_line(&s_sm, operand, win, CLAIM_ALLOW_HTTP, now_us());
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

void orb_claim_describe(char *out, unsigned outsz)
{
    if (!out || !outsz) return;
    const int st = s_sm.state;
    if (st == ORB_CLAIM_CALLING)   snprintf(out, outsz, "linking to the site...");
    else if (st == ORB_CLAIM_HELD) snprintf(out, outsz, "setup received; waiting for Wi-Fi");
    else if (s_last[0] && strcmp(s_last, "ok")) snprintf(out, outsz, "last try: %s", s_last);
    else if (s_linked_origin[0]) {
        const char *host = strstr(s_linked_origin, "://");
        snprintf(out, outsz, "linked to %s", host ? host + 3 : s_linked_origin);
    }
    else                           snprintf(out, outsz, "not linked to a site");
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

esp_err_t orb_claim_relink_on_radio(const orb_claim_link_t *link)
{
    uint8_t rec[ORB_CLAIM_REC_MAX];               /* this task's internal stack: flash-safe */
    esp_err_t e = ESP_ERR_INVALID_ARG;
    const size_t n = link ? orb_claim_rec_write(link, rec, sizeof rec) : 0;
    nvs_handle_t h;
    if (n && (e = nvs_open_from_partition(CLAIM_NVS_PARTITION, CLAIM_NVS_NAMESPACE, NVS_READWRITE, &h)) == ESP_OK) {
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
    if (s_mu) xSemaphoreGive(s_mu);
    ESP_LOGW(TAG, "site link: the site refused this orb's token; the record is erased (%s)",
             esp_err_to_name(e));
}

/* ---- FLASHING (§6) ------------------------------------------------------------------------ */

static bool               s_parked;
static esp_timer_handle_t s_flash_timer;

static void park_job(void *arg)
{
    (void)arg;
    if (!s_parked) s_parked = orb_theme_upload_park(0, "updating over usb");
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
void orb_claim_set_first_boot(bool first_boot) { (void)first_boot; }
void orb_claim_serial(const char *operand) { (void)operand; }
void orb_claim_flashing(bool setup_boot) { (void)setup_boot; }
void orb_claim_on_lease(void) {}
bool orb_claim_busy(void) { return false; }
void orb_claim_store_on_radio(void) {}
void orb_claim_load_on_radio(void) {}
void orb_claim_set_setup_boot(bool setup_boot) { (void)setup_boot; }
void orb_claim_usb_window(bool open) { (void)open; }
int  orb_claim_usb_window_left_s(void) { return 0; }
void orb_claim_describe(char *out, unsigned outsz) { if (out && outsz) snprintf(out, outsz, "no networking in this build"); }
bool orb_claim_link_get(orb_claim_link_t *out) { if (out) memset(out, 0, sizeof *out); return false; }
esp_err_t orb_claim_relink_on_radio(const orb_claim_link_t *link) { (void)link; return ESP_ERR_NOT_SUPPORTED; }
void orb_claim_reset_content(void) {}
void orb_claim_unlink_on_radio(void) {}

#endif
