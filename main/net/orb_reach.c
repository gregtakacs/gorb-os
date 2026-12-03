/* orb_reach: the wake channel's loop and its one connection (orb_reach.h). Every decision is
 * orb_reach_core's; this file owns the task, the TLS context, the holds and the owner's switch. */
#include "orb_reach.h"

#include "sdkconfig.h"

#if CONFIG_ORB_NET_ENABLE

#include <stdio.h>
#include <string.h>
#include "esp_app_desc.h"
#include "esp_attr.h"
#include "esp_crt_bundle.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "mbedtls/ctr_drbg.h"
#include "mbedtls/entropy.h"
#include "mbedtls/net_sockets.h"
#include "mbedtls/ssl.h"
#include "nvs.h"
#if CONFIG_MBEDTLS_SSL_PROTO_TLS1_3
#include "psa/crypto.h"
#endif
#include "display.h"           /* display_frames: the dial's fps for the bench line */
#include "orb_claim.h"         /* the link: its one reader */
#include "orb_studio.h"        /* a wake with work waiting opens Studio Mode */
#include "orb_tls_mem.h"

static const char *TAG = "orb_reach";

#define WK_NVS_PARTITION "storage"     /* beside Studio Mode's settings (orb_studio.c) */
#define WK_NVS_NAMESPACE "orb.site"
#define WK_KEY_REACH     "reach"       /* u8: "Reachable remotely", default 1 */
#define WK_KEY_WHY       "reachwhy"    /* str (wake 2b): the site's last 404 word, absent = none */
#define WK_TICK_MS       250u          /* every read and every idle look is this long at most: a hold waits no longer */
#define WK_MIN_LARGEST   1536          /* the studio task's room test (ST_MIN_LARGEST) */
#define WK_HS_MS         15000         /* a connect and handshake, at most */
#define WK_WORK_MS       15000         /* the work fetch after a wake, at most */
#define WK_HOLD_WAIT_MS  15000         /* orb_reach_hold waits this long for the close, at most */
#define WK_LINE_US       (60LL * 1000000)

#if CONFIG_ORB_CLAIM_ALLOW_HTTP
#define WK_ALLOW_HTTP true             /* development only: the claim's own Kconfig */
#else
#define WK_ALLOW_HTTP false
#endif

/* The one connection: every mbedTLS context in PSRAM (EXT_RAM_BSS), not in the internal pool
 * esp_tls_init's calloc would pick (SPIRAM_MALLOC_ALWAYSINTERNAL=16384). Its record buffers come
 * from the task's PSRAM allocator (orb_tls_mem_psram_for_me). */
typedef struct {
    mbedtls_ssl_context      ssl;
    mbedtls_ssl_config       conf;
    mbedtls_entropy_context  entropy;
    mbedtls_ctr_drbg_context drbg;
    mbedtls_net_context      net;
    bool                     tls;
    bool                     up;
    bool                     reused;   /* at least one answer read on it */
} conn_t;
EXT_RAM_BSS_ATTR static conn_t s_c;
EXT_RAM_BSS_ATTR static orb_claim_link_t s_link;
EXT_RAM_BSS_ATTR static char s_req[768];
EXT_RAM_BSS_ATTR static char s_auth[16 + ORB_CLAIM_TOKEN_LEN + 1];
EXT_RAM_BSS_ATTR static orb_reach_resp_t s_resp;
EXT_RAM_BSS_ATTR static char s_rx[512];
EXT_RAM_BSS_ATTR static char s_line[400];

static bool (*s_leased)(void);
static SemaphoreHandle_t s_mu;
static StaticSemaphore_t s_mu_buf;
static volatile bool s_site;          /* the site's last word: wait: true */
static volatile bool s_reach = true;  /* the owner's switch */
static volatile uint32_t s_held;      /* ORB_REACH_BY_* bits */
static volatile bool s_open;          /* the task holds a connection (or is opening one) */
static volatile bool s_stopped;       /* a 404 / {wait:false} / 401: until the site says wait again */
static const char *volatile s_state = "off";
EXT_RAM_BSS_ATTR static orb_reach_stats_t s_st;   /* the counters; s_mu guards the copy out */
static uint32_t s_fails;              /* transport failures in a row */
/* Wake 2b: the site's last refusal word ("" none; s_mu guards it, the radio task writes it to
 * NVS), and the reason of the last wake obeyed, until a check-in carries it (studio task). */
static char s_why[ORB_REACH_CODE_MAX + 1];
static volatile bool s_pend_why;
static bool (*s_post_nvs)(void);
static char s_echo[ORB_REACH_REASON_MAX + 1];
static int64_t s_next_us;             /* no wait before this (LATER, back-off, room) */
/* Wake 2b (§2.4): uptime ms of the last whole wait answer (0: never heard), for the row's word.
 * v1.9.16d W9/F7 (contract 3): only an answer that shows the site holds this orb's wait (a 204
 * "ask again", or a wake) stamps it; a refusal, a failure, the switch going off or the site's
 * "do not wait" clear it. The bench read "on - reachable now" while the site 503'd every wait,
 * because any answer stamped it. */
static volatile int64_t s_ans_ms;
/* v1.9.16d W9/F7: uptime ms the wait now in flight was sent (0: none in flight). A wait the site
 * has not answered within WK_HELD_PROOF_MS is one it is holding: the row reads now meanwhile. */
static volatile int64_t s_wait_ms;
#define WK_HELD_PROOF_MS 3000          /* a refusal comes back at once; a held wait sits 50 s */

static int64_t now_us(void) { return esp_timer_get_time(); }
static void lock(void)   { xSemaphoreTake(s_mu, portMAX_DELAY); }
static void unlock(void) { xSemaphoreGive(s_mu); }

static void wipe(volatile void *p, size_t n)
{
    volatile uint8_t *b = p;
    while (n--) *b++ = 0;
}

static void bump(uint32_t *c)
{
    lock();
    (*c)++;
    unlock();
}

/* The site's refusal word, "" to clear it; a change is written by the radio task. */
static void set_why(const char *code)
{
    lock();
    const bool changed = strcmp(s_why, code) != 0;
    if (changed) {
        snprintf(s_why, sizeof s_why, "%s", code);
        s_pend_why = true;
    }
    unlock();
    if (changed && s_post_nvs) (void)s_post_nvs();
}

/* ---- the heap, sampled each tick for the window's low ------------------------------------------ */

static uint32_t s_win_min = UINT32_MAX;
static uint32_t s_prev_global_min = UINT32_MAX;

static void sample(void)
{
    const uint32_t f = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    if (f < s_win_min) s_win_min = f;
}

/* ---- the one connection ----------------------------------------------------------------------- */

static void conn_close(void)
{
    if (s_c.up || s_c.net.fd >= 0) {
        if (s_c.tls) {
            mbedtls_ssl_free(&s_c.ssl);
            mbedtls_ssl_config_free(&s_c.conf);
            mbedtls_ctr_drbg_free(&s_c.drbg);
            mbedtls_entropy_free(&s_c.entropy);
        }
        mbedtls_net_free(&s_c.net);
    }
    wipe(&s_c, sizeof s_c);
    s_c.net.fd = -1;
    wipe(&s_link, sizeof s_link);
    wipe(s_auth, sizeof s_auth);
    s_open = false;
}

static bool want(void)
{
    return s_site && s_reach && !s_stopped && s_held == 0 && s_leased && s_leased() &&
           orb_studio_linked();
}

static bool internal_room(void)
{
    return heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL) >= WK_MIN_LARGEST;
}

static bool conn_open(void)
{
    char host[ORB_REACH_HOST_MAX + 1];
    int port = 0;
    bool tls = true;
    s_open = true;                                   /* a hold from here on waits for the close */
    if (s_held || !orb_claim_link_get(&s_link) ||
        !orb_reach_core_origin(s_link.origin, WK_ALLOW_HTTP, host, sizeof host, &port, &tls)) {
        conn_close();
        return false;
    }
    snprintf(s_auth, sizeof s_auth, "Bearer %s", s_link.token);
    mbedtls_net_init(&s_c.net);
    char ps[8];
    snprintf(ps, sizeof ps, "%d", port);
    int rc = mbedtls_net_connect(&s_c.net, host, ps, MBEDTLS_NET_PROTO_TCP);
    if (rc != 0) {
        ESP_LOGW(TAG, "connect to %s: -0x%04x", host, (unsigned)-rc);
        conn_close();
        return false;
    }
    s_c.up = true;
    s_c.tls = tls;
    bump(&s_st.conns);
    if (!tls) return true;
    mbedtls_ssl_init(&s_c.ssl);
    mbedtls_ssl_config_init(&s_c.conf);
    mbedtls_ctr_drbg_init(&s_c.drbg);
    mbedtls_entropy_init(&s_c.entropy);
#if CONFIG_MBEDTLS_SSL_PROTO_TLS1_3
    (void)psa_crypto_init();
#endif
    rc = mbedtls_ctr_drbg_seed(&s_c.drbg, mbedtls_entropy_func, &s_c.entropy, NULL, 0);
    if (rc == 0) rc = mbedtls_ssl_config_defaults(&s_c.conf, MBEDTLS_SSL_IS_CLIENT,
                                                   MBEDTLS_SSL_TRANSPORT_STREAM, MBEDTLS_SSL_PRESET_DEFAULT);
    if (rc == 0) {
        mbedtls_ssl_conf_authmode(&s_c.conf, MBEDTLS_SSL_VERIFY_REQUIRED);
        mbedtls_ssl_conf_rng(&s_c.conf, mbedtls_ctr_drbg_random, &s_c.drbg);
        mbedtls_ssl_conf_read_timeout(&s_c.conf, WK_TICK_MS);
        rc = esp_crt_bundle_attach(&s_c.conf) == ESP_OK ? 0 : -1;
    }
    if (rc == 0) rc = mbedtls_ssl_setup(&s_c.ssl, &s_c.conf);
    if (rc == 0) rc = mbedtls_ssl_set_hostname(&s_c.ssl, host);
    if (rc != 0) {
        ESP_LOGW(TAG, "tls setup: -0x%04x", (unsigned)-rc);
        conn_close();
        return false;
    }
    mbedtls_ssl_set_bio(&s_c.ssl, &s_c.net, mbedtls_net_send, NULL, mbedtls_net_recv_timeout);
    const int64_t t0 = now_us();
    for (;;) {
        rc = mbedtls_ssl_handshake(&s_c.ssl);
        sample();
        if (rc == 0) break;
        const bool again = rc == MBEDTLS_ERR_SSL_WANT_READ || rc == MBEDTLS_ERR_SSL_WANT_WRITE ||
                           rc == MBEDTLS_ERR_SSL_TIMEOUT;
        if (!again || now_us() - t0 > WK_HS_MS * 1000LL) {
            ESP_LOGW(TAG, "tls handshake with %s: -0x%04x", host, (unsigned)-rc);
            conn_close();
            return false;
        }
    }
    return true;
}

/* Bytes read (> 0), 0 at the peer's close, -1 for nothing yet (a tick passed), -2 an error. */
static int conn_read(char *buf, size_t cap)
{
    int n;
    if (s_c.tls) {
        n = mbedtls_ssl_read(&s_c.ssl, (unsigned char *)buf, cap);
        if (n > 0) return n;
        if (n == 0 || n == MBEDTLS_ERR_SSL_PEER_CLOSE_NOTIFY) return 0;
        if (n == MBEDTLS_ERR_SSL_TIMEOUT || n == MBEDTLS_ERR_SSL_WANT_READ || n == MBEDTLS_ERR_SSL_WANT_WRITE)
            return -1;
#ifdef MBEDTLS_ERR_SSL_RECEIVED_NEW_SESSION_TICKET
        if (n == MBEDTLS_ERR_SSL_RECEIVED_NEW_SESSION_TICKET) return -1;
#endif
        return -2;
    }
    n = mbedtls_net_recv_timeout(&s_c.net, (unsigned char *)buf, cap, WK_TICK_MS);
    if (n > 0) return n;
    if (n == 0) return 0;
    if (n == MBEDTLS_ERR_SSL_TIMEOUT || n == MBEDTLS_ERR_SSL_WANT_READ) return -1;
    return -2;
}

static bool conn_write(const char *buf, size_t n)
{
    size_t off = 0;
    const int64_t t0 = now_us();
    while (off < n) {
        const int w = s_c.tls ? mbedtls_ssl_write(&s_c.ssl, (const unsigned char *)buf + off, n - off)
                              : mbedtls_net_send(&s_c.net, (const unsigned char *)buf + off, n - off);
        if (w > 0) { off += (size_t)w; continue; }
        if ((w == MBEDTLS_ERR_SSL_WANT_READ || w == MBEDTLS_ERR_SSL_WANT_WRITE) && now_us() - t0 < 10000000LL) continue;
        return false;
    }
    return true;
}

enum { X_DONE = 1, X_YIELD = 0, X_FAIL = -1, X_STALE = -2, X_HELD = -3 };

/* The request out on the connection, and its answer being read into s_resp. It survives a yield:
 * the studio task's next turn reads on where this one stopped. */
static bool     s_inflight;
static int64_t  s_ex_t0;
static uint32_t s_ex_limit_ms;
static bool     s_ex_reused;
static size_t   s_ex_got;

/* Send one request on the open connection. X_DONE once it is out; X_STALE when a kept connection
 * turned out to be closed under it. */
static int send_req(const char *path, uint32_t limit_ms)
{
    char ua[64];
    snprintf(ua, sizeof ua, "gorb-os/%s (wake)", esp_app_get_description()->version);
    char host[ORB_REACH_HOST_MAX + 1];
    int port = 0;
    bool tls = true;
    if (!orb_reach_core_origin(s_link.origin, WK_ALLOW_HTTP, host, sizeof host, &port, &tls)) return X_FAIL;
    const int rn = orb_reach_core_request(s_req, sizeof s_req, host, port, tls, path, s_auth, ua);
    if (rn < 0) return X_FAIL;
    const bool sent = conn_write(s_req, (size_t)rn);
    wipe(s_req, sizeof s_req);
    s_ex_reused = s_c.reused;
    if (!sent) return s_ex_reused ? X_STALE : X_FAIL;
    orb_reach_resp_init(&s_resp);
    s_inflight = true;
    s_ex_t0 = now_us();
    s_ex_limit_ms = limit_ms;
    s_ex_got = 0;
    return X_DONE;
}

/* Read the answer of the request out until it is whole (X_DONE), the channel is held or no longer
 * wanted (X_HELD), its own time limit passes (X_FAIL), or - yieldable - `until_us` comes or the
 * studio task is notified (X_YIELD: it has something of its own to look at; the answer is read on
 * at its next turn). A notification taken here is the task's wake-up, and its loop re-reads every
 * reason for one, so taking it loses nothing. */
static int read_answer(int64_t until_us, bool yieldable)
{
    for (;;) {
        sample();
        if (!want()) return X_HELD;
        if (now_us() - s_ex_t0 > (int64_t)s_ex_limit_ms * 1000) return X_FAIL;
        if (yieldable && (now_us() >= until_us || ulTaskNotifyTake(pdTRUE, 0) > 0)) return X_YIELD;
        const int n = conn_read(s_rx, sizeof s_rx);
        if (n == -1) continue;
        if (n == -2) return (s_ex_reused && s_ex_got == 0) ? X_STALE : X_FAIL;
        if (n == 0) {
            if (s_ex_reused && s_ex_got == 0) return X_STALE;
            if (orb_reach_resp_eof(&s_resp)) {              /* the body ran to the close */
                s_resp.close = true;
                s_inflight = false;
                return X_DONE;
            }
            return X_FAIL;
        }
        s_ex_got += (size_t)n;
        size_t used = 0;
        const int p = orb_reach_resp_feed(&s_resp, s_rx, (size_t)n, &used);
        if (p == ORB_REACH_P_BAD) return X_FAIL;
        if (p == ORB_REACH_P_DONE) {
            if (used < (size_t)n) s_resp.close = true;   /* bytes past the answer: start afresh */
            s_c.reused = true;
            s_inflight = false;
            return X_DONE;
        }
    }
}

/* ---- the loop: the studio task's idle turns ---------------------------------------------------- */

static TaskHandle_t s_runner;         /* the task orb_reach_run runs on (the studio task) */
static void (*s_kick)(void);          /* wakes it */
static int64_t s_line_us;
static uint32_t s_line_frames;

static void set_state(const char *st) { s_state = st; }

static void close_all(void)
{
    s_inflight = false;
    s_wait_ms = 0;
    conn_close();
}

static void minute_line(void)
{
    const int64_t now = now_us();
    if (now - s_line_us < WK_LINE_US) return;
    const uint32_t frames = display_frames();
    const uint32_t ms = (uint32_t)((now - s_line_us) / 1000);
    orb_reach_stats_t st;
    orb_reach_stats(&st);
    st.fps_x10 = ms ? (uint32_t)((uint64_t)(frames - s_line_frames) * 10000u / ms) : 0;
    const uint32_t gmin = (uint32_t)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL);
    /* The window's low: the boot's low when it fell inside this window (exact), else the lowest
     * of the samples taken each tick. */
    st.int_win_min = gmin < s_prev_global_min ? gmin : (s_win_min == UINT32_MAX ? st.int_free : s_win_min);
    s_prev_global_min = gmin;
    s_win_min = UINT32_MAX;
    lock();
    s_st.fps_x10 = st.fps_x10;
    s_st.int_win_min = st.int_win_min;
    unlock();
    orb_reach_core_line(s_line, sizeof s_line, &st);
    printf("%s\n", s_line);
    s_line_us = now;
    s_line_frames = frames;
}

/* Sleep on the task's notification until `until_us` or the next minute line, whichever is first. */
static void idle_until(int64_t until_us)
{
    sample();
    int64_t t = s_line_us + WK_LINE_US;
    if (until_us < t) t = until_us;
    const int64_t left = t - now_us();
    if (left <= 0) return;
    (void)ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS((uint32_t)(left / 1000)) + 1);
}

static void fail_once(const char *what)
{
    s_fails++;
    s_ans_ms = 0;                                    /* W9: a failed wait is not a held one */
    bump(&s_st.errors);
    const uint32_t w = orb_reach_core_backoff_ms(s_fails, esp_random());
    ESP_LOGW(TAG, "%s; trying again in %u s", what, (unsigned)(w / 1000));
    s_next_us = now_us() + (int64_t)w * 1000;
    set_state("backoff");
    close_all();
}

/* Open the connection when there is none: false (and the reason counted) when it cannot be. */
static bool ensure_conn(void)
{
    if (s_c.up) return true;
    if (!internal_room()) {
        bump(&s_st.skips);
        set_state("room");
        s_next_us = now_us() + (int64_t)ORB_REACH_ROOM_WAIT_MS * 1000;
        return false;
    }
    set_state("open");
    if (conn_open()) return true;
    if (s_held || !want()) close_all();
    else fail_once("the wait could not connect");
    return false;
}

/* One request and its whole answer, not yieldable (the work fetch): reconnects once when the kept
 * connection had gone. */
static int exchange_now(const char *path, uint32_t limit_ms)
{
    for (int tries = 0; tries < 2; tries++) {
        if (!ensure_conn()) return X_FAIL;
        int x = send_req(path, limit_ms);
        if (x == X_DONE) x = read_answer(INT64_MAX, false);
        if (x != X_STALE) return x;
        close_all();
    }
    return X_FAIL;
}

/* A wake: one GET /work on the same connection; work there opens Studio Mode. */
static void take_wake(const orb_reach_verdict_t *v)
{
    const int64_t t0 = now_us();
    bump(&s_st.wakes);
    set_state("work");
    const int x = exchange_now(ORB_REACH_WORK_PATH, WK_WORK_MS);
    const int status = x == X_DONE ? s_resp.status : 0;
    const int32_t work_ms = (int32_t)((now_us() - t0) / 1000);
    lock();
    s_st.last_site_ms = v->site_ms;
    s_st.last_work_ms = x == X_DONE ? work_ms : -1;
    if (x == X_DONE) s_st.works++;
    unlock();
    orb_reach_core_event(s_line, sizeof s_line, v->reason, v->site_ms, x == X_DONE ? work_ms : -1, status);
    printf("%s\n", s_line);
    if (x == X_HELD) { bump(&s_st.closes); close_all(); return; }
    if (x != X_DONE) { fail_once("the work fetch after a wake failed"); return; }
    if (v->reason[0]) {                              /* wake 2b: obeyed, echoed (the studio task reads it) */
        lock();
        snprintf(s_echo, sizeof s_echo, "%s", v->reason);
        unlock();
    }
    if (s_resp.close) close_all();
    /* 204: nothing waits. A 200 that only ends a session (end: true) needs none; any other 200
     * (deliveries, a name, a move) is Studio Mode's to take, on its own connection. */
    if (status == 200 && !strstr(s_resp.body, "\"end\"")) {
        ESP_LOGI(TAG, "a wake found work; opening Studio Mode");
        close_all();                                 /* the session holds the channel anyway */
        (void)orb_studio_start_work();          /* F4: ends when the work is done */
    }
}

/* v1.9.16d W9/F7 (contract 3): the answer stamp after a judged answer. Only a 204 "ask again"
 * or a wake shows the site holding this orb's wait; a refusal (later, stop, unlinked) or a broken
 * answer clears it, so the row says asleep at once rather than for up to 120 s more. */
static int64_t answer_stamp(int act, int64_t now_ms)
{
    return (act == ORB_REACH_A_AGAIN || act == ORB_REACH_A_WORK) ? now_ms : 0;
}

/* A whole wait answer, judged. */
static void on_answer(void)
{
    s_fails = 0;
    s_wait_ms = 0;
    bump(&s_st.answers);
    orb_reach_verdict_t v;
    orb_reach_core_judge(s_resp.status, s_resp.body, s_resp.body_n, s_resp.retry_after_s, esp_random(), &v);
    s_ans_ms = answer_stamp(v.act, now_us() / 1000);   /* wake 2b §2.4 + W9: the dial's stamp */
    if (s_resp.close) close_all();
    switch (v.act) {
    case ORB_REACH_A_AGAIN:
        set_why("");                                 /* wake 2b: the site holds this orb again */
        set_state("hold");
        return;
    case ORB_REACH_A_WORK:
        set_why("");
        take_wake(&v);
        return;
    case ORB_REACH_A_STOP:
        if (s_resp.status == 404) {                  /* wake 2b: the door's word, kept and said */
            set_why(v.code);
            orb_reach_core_stop_event(s_line, sizeof s_line, v.code);
            printf("%s\n", s_line);
        }
        /* fall through */
    case ORB_REACH_A_UNLINKED:
        ESP_LOGI(TAG, "the site says this orb does not wait (%d); stopped until it says wait again", s_resp.status);
        s_stopped = true;
        close_all();
        set_state("stopped");
        return;
    case ORB_REACH_A_LATER:
        ESP_LOGI(TAG, "the site says wait %u s (%d)", (unsigned)(v.wait_ms / 1000), s_resp.status);
        s_next_us = now_us() + (int64_t)v.wait_ms * 1000;
        set_state("later");
        close_all();
        return;
    default:
        fail_once("the wait's answer broke a rule");
        return;
    }
}

void orb_reach_run(uint32_t max_ms)
{
    if (!s_mu) {
        (void)ulTaskNotifyTake(pdTRUE, max_ms == UINT32_MAX ? portMAX_DELAY : pdMS_TO_TICKS(max_ms) + 1);
        return;
    }
    s_runner = xTaskGetCurrentTaskHandle();
    const int64_t until = max_ms == UINT32_MAX ? INT64_MAX : now_us() + (int64_t)max_ms * 1000;
    for (;;) {
        minute_line();
        if (now_us() >= until) return;
        if (!want()) {
            if (s_open) { bump(&s_st.closes); close_all(); }
            set_state(s_held ? "held" : s_stopped ? "stopped" : "off");
            idle_until(until);
            return;
        }
        if (s_next_us > now_us()) {
            idle_until(s_next_us < until ? s_next_us : until);
            return;
        }
        if (!s_inflight) {
            if (!ensure_conn()) continue;
            int x = send_req(ORB_REACH_PATH, ORB_REACH_HOLD_MS + ORB_REACH_SLACK_MS);
            if (x == X_STALE) {                      /* the server let the kept connection go */
                close_all();
                if (!ensure_conn()) continue;
                x = send_req(ORB_REACH_PATH, ORB_REACH_HOLD_MS + ORB_REACH_SLACK_MS);
            }
            if (x != X_DONE) { fail_once("the wait could not be sent"); continue; }
            s_wait_ms = now_us() / 1000;             /* W9: held once it outlives a refusal */
            bump(&s_st.waits);
            set_state("hold");
        }
        const int64_t line_due = s_line_us + WK_LINE_US;
        const int x = read_answer(line_due < until ? line_due : until, true);
        if (x == X_YIELD) {
            if (now_us() >= line_due && now_us() < until) continue;   /* only the minute line was due */
            return;
        }
        if (x == X_HELD) { bump(&s_st.closes); close_all(); set_state(s_held ? "held" : "off"); return; }
        if (x == X_STALE) {                          /* gone before any answer: once more, afresh */
            close_all();
            continue;
        }
        if (x == X_FAIL) { fail_once("the wait failed"); continue; }
        on_answer();
    }
}

/* ---- the doors -------------------------------------------------------------------------------- */

void orb_reach_init(bool (*leased)(void), void (*kick)(void), bool site_wait, bool (*post_nvs)(void))
{
    if (s_mu) return;
    s_mu = xSemaphoreCreateMutexStatic(&s_mu_buf);
    s_leased = leased;
    s_kick = kick;
    s_post_nvs = post_nvs;
    s_site = site_wait;
    s_c.net.fd = -1;
    s_st.last_site_ms = -1;
    s_st.last_work_ms = -1;
    s_line_us = now_us();
    s_line_frames = display_frames();
    nvs_handle_t h;
    if (nvs_open_from_partition(WK_NVS_PARTITION, WK_NVS_NAMESPACE, NVS_READONLY, &h) == ESP_OK) {
        uint8_t v = 1;
        if (nvs_get_u8(h, WK_KEY_REACH, &v) == ESP_OK) s_reach = v != 0;
        char why[ORB_REACH_CODE_MAX + 1] = "";
        size_t len = sizeof why;
        if (nvs_get_str(h, WK_KEY_WHY, why, &len) == ESP_OK)
            (void)orb_reach_core_code(why, sizeof why, s_why);   /* anything else stored: none */
        nvs_close(h);
    }
    ESP_LOGI(TAG, "wake channel: site %s, reachable remotely %s%s%s; the connection's contexts take %u B of PSRAM",
             s_site ? "says wait" : "has not said wait", s_reach ? "on" : "off",
             s_why[0] ? ", the site's last refusal " : "", s_why, (unsigned)sizeof s_c);
}

void orb_reach_site_says(bool wait)
{
    const bool was = s_site;
    s_site = wait;
    if (wait) s_stopped = false;                     /* a fresh word from the site: ask again */
    else s_ans_ms = 0;                               /* W9: no wait is held from here on */
    if (wait != was) ESP_LOGI(TAG, "the site says %s", wait ? "wait" : "do not wait");
}

bool orb_reach_reachable(void) { return s_reach; }

void orb_reach_set_reachable(bool on)
{
    s_reach = on;
    if (!on) s_ans_ms = 0;                           /* W9: back on reads asleep until a wait is held */
    nvs_handle_t h;
    if (nvs_open_from_partition(WK_NVS_PARTITION, WK_NVS_NAMESPACE, NVS_READWRITE, &h) == ESP_OK) {
        if (nvs_set_u8(h, WK_KEY_REACH, on ? 1 : 0) == ESP_OK) (void)nvs_commit(h);
        nvs_close(h);
    }
    ESP_LOGI(TAG, "reachable remotely: %s", on ? "on" : "off");
    if (s_kick) s_kick();
}

/* Wake 2b (§2.4): the word the STUDIO MODE reach row wears, whole in one pure function —
 * every fact arrives as an argument, so tools/host_reach_test.py drives the table without
 * NVS, radio or clock, and the row's branch in the menu reads one call, not four conditions. */
orb_reach_display_t orb_reach_display(bool switch_on, int why, int64_t last_answer_ms,
                                      bool claim_pending, int64_t now_ms)
{
    if (why == ORB_REACH_WHY_NOT_COVERED) return ORB_REACH_DISPLAY_NOCOVER;
    if (!switch_on || why == ORB_REACH_WHY_SWITCHED_OFF) return ORB_REACH_DISPLAY_OFF;
    if (why != ORB_REACH_WHY_NONE) return ORB_REACH_DISPLAY_ASLEEP;   /* paused, not_found, a
                                                                       * word this dial doesn't
                                                                       * know: it says asleep */
    if (claim_pending) return ORB_REACH_DISPLAY_NOW;
    if (last_answer_ms != 0 && now_ms - last_answer_ms <= 120000)
        return ORB_REACH_DISPLAY_NOW;          /* a poll two minutes old: one cycle plus slack */
    return ORB_REACH_DISPLAY_ASLEEP;           /* factory orb included: never polled, asleep */
}

orb_reach_display_t orb_reach_display_state(void)
{
    const int64_t now = now_us() / 1000;
    const int64_t sent = s_wait_ms;
    /* W9/F7 (contract 3): a wait the site is holding right now is as live as a fresh answer */
    const int64_t live = (sent > 0 && now - sent >= WK_HELD_PROOF_MS) ? now : s_ans_ms;
    return orb_reach_display(orb_reach_reachable(), orb_reach_reported(), live,
                             orb_claim_busy(), now);
}

int orb_reach_reported(void)
{
    char w[ORB_REACH_CODE_MAX + 1];
    (void)orb_reach_reported_word(w, sizeof w);
    return orb_reach_core_why(w);
}

bool orb_reach_reported_word(char *out, size_t cap)
{
    if (!out || !cap) return false;
    out[0] = '\0';
    if (!s_mu) return false;
    lock();
    snprintf(out, cap, "%s", s_why);
    unlock();
    return out[0] != '\0';
}

void orb_reach_nvs_on_radio(void)
{
    if (!s_mu || !s_pend_why) return;
    char w[ORB_REACH_CODE_MAX + 1];                  /* this stack, not a buffer the studio task writes */
    lock();
    s_pend_why = false;
    snprintf(w, sizeof w, "%s", s_why);
    unlock();
    nvs_handle_t h;
    if (nvs_open_from_partition(WK_NVS_PARTITION, WK_NVS_NAMESPACE, NVS_READWRITE, &h) != ESP_OK) return;
    const esp_err_t e = w[0] ? nvs_set_str(h, WK_KEY_WHY, w) : nvs_erase_key(h, WK_KEY_WHY);
    if (e == ESP_OK || e == ESP_ERR_NVS_NOT_FOUND) (void)nvs_commit(h);
    nvs_close(h);
}

bool orb_reach_wake_echo(char *out, size_t cap)
{
    if (!out || !cap) return false;
    out[0] = '\0';
    if (!s_mu) return false;
    lock();
    snprintf(out, cap, "%s", s_echo);
    unlock();
    return out[0] != '\0';
}

void orb_reach_wake_echo_sent(const char *word)
{
    if (!word || !s_mu) return;
    lock();
    if (!strcmp(word, s_echo)) s_echo[0] = '\0';   /* a newer wake since the read stays owed */
    unlock();
}

void orb_reach_hold(uint32_t who)
{
    if (!s_mu) return;
    lock();
    const bool had = (s_held & who) != 0;
    s_held |= who;
    unlock();
    if (xTaskGetCurrentTaskHandle() == s_runner) {   /* the studio task: close it here and now */
        if (s_open) { bump(&s_st.closes); close_all(); }
        return;
    }
    if (had || !s_open) return;
    if (s_kick) s_kick();
    const int64_t t0 = now_us();
    while (s_open && now_us() - t0 < WK_HOLD_WAIT_MS * 1000LL) vTaskDelay(pdMS_TO_TICKS(20));
    if (s_open) ESP_LOGW(TAG, "the wait did not close within %d s; going on", WK_HOLD_WAIT_MS / 1000);
}

void orb_reach_release(uint32_t who)
{
    if (!s_mu) return;
    lock();
    s_held &= ~who;
    unlock();
    if (s_kick && xTaskGetCurrentTaskHandle() != s_runner) s_kick();
}

void orb_reach_stats(orb_reach_stats_t *s)
{
    if (!s) return;
    memset(s, 0, sizeof *s);
    s->last_site_ms = -1;
    s->last_work_ms = -1;
    if (!s_mu) { s->state = "off"; return; }
    lock();
    *s = s_st;
    unlock();
    s->up_s = (uint32_t)(now_us() / 1000000);
    s->site = s_site;
    s->reach = s_reach;
    s->on = s_site && s_reach && !s_stopped;
    s->state = s_state;
    s->held_by = s_held;
    s->int_free = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    s->int_min = (uint32_t)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL);
    s->int_largest = (uint32_t)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL);
    s->psram_free = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
}

#else  /* !CONFIG_ORB_NET_ENABLE: no radio, no wake channel */

#include <string.h>

void orb_reach_init(bool (*leased)(void), void (*kick)(void), bool site_wait, bool (*post_nvs)(void))
{
    (void)leased; (void)kick; (void)site_wait; (void)post_nvs;
}
void orb_reach_run(uint32_t max_ms) { (void)max_ms; }
void orb_reach_site_says(bool wait) { (void)wait; }
bool orb_reach_reachable(void) { return false; }
void orb_reach_set_reachable(bool on) { (void)on; }
orb_reach_display_t orb_reach_display(bool switch_on, int why, int64_t last_answer_ms,
                                      bool claim_pending, int64_t now_ms)
{
    (void)why; (void)last_answer_ms; (void)claim_pending; (void)now_ms;
    return switch_on ? ORB_REACH_DISPLAY_ASLEEP : ORB_REACH_DISPLAY_OFF;
}
orb_reach_display_t orb_reach_display_state(void) { return ORB_REACH_DISPLAY_OFF; }
int  orb_reach_reported(void) { return ORB_REACH_WHY_NONE; }
bool orb_reach_reported_word(char *out, size_t cap) { if (out && cap) out[0] = '\0'; return false; }
void orb_reach_nvs_on_radio(void) {}
bool orb_reach_wake_echo(char *out, size_t cap) { if (out && cap) out[0] = '\0'; return false; }
void orb_reach_wake_echo_sent(const char *word) { (void)word; }
void orb_reach_hold(uint32_t who) { (void)who; }
void orb_reach_release(uint32_t who) { (void)who; }
void orb_reach_stats(orb_reach_stats_t *s)
{
    if (!s) return;
    memset(s, 0, sizeof *s);
    s->state = "off";
    s->last_site_ms = -1;
    s->last_work_ms = -1;
}

#endif
