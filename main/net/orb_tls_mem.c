/* mbedTLS's allocator, chosen per task (CONFIG_MBEDTLS_CUSTOM_MEM_ALLOC).
 *
 * Every mbedTLS allocation on this board used to land in the internal pool,
 * which is right for the one user that existed (the radio's WPA supplicant:
 * small contexts the AES/SHA engines DMA straight out of) and impossible for an
 * outbound TLS session, which wants a 16 KB record buffer from a pool that
 * idles at ~11 KB free.
 *
 * The obvious switch, CONFIG_MBEDTLS_EXTERNAL_MEM_ALLOC, moves BOTH. Measured on
 * orb-A 2026-10-31: the supplicant's handshake then logged "esp-aes: Failed to
 * allocate memory" at boot — its contexts in PSRAM sent the AES engine down the
 * bounce path, which wants 1.6 KB of internal DMA RAM at the one instant the
 * pool sits under 100 B (post-wifi_start) — and the same squeeze cost the
 * serial door's mutex. So the policy is by task, not global: the task that
 * registers here (the flight feed's) gets PSRAM, everyone else keeps exactly
 * the internal behaviour the shipped image had. docs/flight-tracker-design.md §4.
 *
 * CUSTOM does not wire anything in by itself: esp_config.h only binds
 * MBEDTLS_PLATFORM_STD_CALLOC when CUSTOM is OFF, so under CUSTOM mbedTLS uses
 * libc calloc until orb_tls_mem_init() hands it these functions at runtime.
 * Measured before that call existed: a kept connection left 63 blocks / 15.5 KB
 * of mbedTLS state in the internal pool (anything <= SPIRAM_MALLOC_ALWAYSINTERNAL
 * lands there first), with this file's functions never called.
 *
 * BF10 (§10, v1.9.1): the per-task policy was a TWO-slot table, and three tasks
 * asked — studio, claim, appnet. The third was dropped silently and its session
 * died in ssl_setup with -0x7F00 while 1.4 MB of PSRAM idled unused. The mark is
 * now a thread-local pointer on the task itself: no capacity, no give-back, no
 * inheritance across a recycled handle. A marked task whose PSRAM ask is refused
 * says so once a minute instead of going internal in silence. */
#include <stddef.h>
#include <stdint.h>

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_memory_utils.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "mbedtls/platform.h"
#include "orb_tls_mem.h"

/* The PSRAM mark lives on the task itself (BF10 §10 fix 1), not in a fixed table:
 * the old two-entry table was the direct cause of the v1.9.0 bench's -0x7F00 —
 * studio, claim and appnet all asked, the third was dropped silently, and its
 * 16 KB record buffers went to an internal pool that could not give them
 * (§10's evidence table). A thread-local pointer has no capacity, is reclaimed
 * with the TCB for free, and a recycled handle starts zeroed like every new
 * task does, so nothing inherits a dead task's mark. The build must carry the
 * index (sdkconfig.defaults raises the FreeRTOS count above it). */
#if !defined(configNUM_THREAD_LOCAL_STORAGE_POINTERS) || \
    configNUM_THREAD_LOCAL_STORAGE_POINTERS <= ORB_TLS_PSRAM_TLS_INDEX
#error "orb_tls_mem: CONFIG_FREERTOS_NUM_THREAD_LOCAL_STORAGE_POINTERS must exceed ORB_TLS_PSRAM_TLS_INDEX"
#endif

/* Whether the calling task opted in with orb_tls_mem_psram_for_me(). */
static bool psram_marked(void)
{
    return pvTaskGetThreadLocalStoragePointer(NULL, ORB_TLS_PSRAM_TLS_INDEX) != NULL;
}

/* Scoped PSRAM (bench F2, i4-4): a task that only runs signature checks — an OTA
 * verify on the httpd task, an app install on the worker — asks for PSRAM for
 * the duration of one check instead of for its whole life. The table is per-task
 * and nestable by count; at most 4 tasks hold a scope at once, and the fifth
 * keeps today's internal behaviour and says so once (the scope is an
 * optimisation, never a precondition: no check fails for lack of it). The mux
 * covers the table only; the allocation happens outside it. tls_free needs no
 * change: it already frees either kind. */
#define ORB_TLS_PSRAM_SCOPES 4
static TaskHandle_t s_scope_task[ORB_TLS_PSRAM_SCOPES];
static int          s_scope_count[ORB_TLS_PSRAM_SCOPES];
static portMUX_TYPE s_scope_mux = portMUX_INITIALIZER_UNLOCKED;
static volatile bool s_scope_full_logged;

/* Whether the calling task sits inside an open scope. */
static bool scope_in_effect(void)
{
    const TaskHandle_t me = xTaskGetCurrentTaskHandle();
    bool scoped = false;
    taskENTER_CRITICAL(&s_scope_mux);
    for (int i = 0; i < ORB_TLS_PSRAM_SCOPES; i++)
        if (s_scope_task[i] == me) { scoped = s_scope_count[i] > 0; break; }
    taskEXIT_CRITICAL(&s_scope_mux);
    return scoped;
}

void orb_tls_mem_psram_begin(void)
{
    const TaskHandle_t me = xTaskGetCurrentTaskHandle();
    bool scoped = false;
    taskENTER_CRITICAL(&s_scope_mux);
    for (int i = 0; i < ORB_TLS_PSRAM_SCOPES; i++)
        if (s_scope_task[i] == me) { s_scope_count[i]++; scoped = true; break; }
    if (!scoped) {
        for (int i = 0; i < ORB_TLS_PSRAM_SCOPES; i++) {
            if (!s_scope_task[i]) {
                s_scope_task[i] = me;
                s_scope_count[i] = 1;
                scoped = true;
                break;
            }
        }
    }
    taskEXIT_CRITICAL(&s_scope_mux);
    if (!scoped && !s_scope_full_logged) {
        s_scope_full_logged = true;
        ESP_LOGW("tls_mem", "psram scope: table full — this check runs on internal RAM");
    }
}

void orb_tls_mem_psram_end(void)
{
    const TaskHandle_t me = xTaskGetCurrentTaskHandle();
    taskENTER_CRITICAL(&s_scope_mux);
    for (int i = 0; i < ORB_TLS_PSRAM_SCOPES; i++) {
        if (s_scope_task[i] == me) {
            if (--s_scope_count[i] <= 0) { s_scope_count[i] = 0; s_scope_task[i] = NULL; }
            break;
        }
    }
    taskEXIT_CRITICAL(&s_scope_mux);
}

void orb_tls_mem_psram_for_me(void)
{
    vTaskSetThreadLocalStoragePointer(NULL, ORB_TLS_PSRAM_TLS_INDEX, (void *)1);
}

/* Live internal bytes mbedTLS holds, for the bench (orb_tls_mem_internal_live). */
static volatile int32_t s_int_live;

int32_t orb_tls_mem_internal_live(void) { return s_int_live; }

/* Fix 2 (§10): an opted-in task's TLS landing on internal RAM is the bench's
 * failure shape (the -0x7F00 line read this way from the outside), so it says
 * so — at most once a minute, because the alloc that follows a refusal repeats
 * every handshake and a per-alloc line would bury the log. */
static volatile int64_t s_refused_us;

static void refused_to_internal(size_t bytes)
{
    const int64_t now = esp_timer_get_time();
    if (now - s_refused_us < 60 * 1000 * 1000) return;
    s_refused_us = now;
    const char *tn = pcTaskGetName(NULL);
    ESP_LOGW("tls_mem", "PSRAM refused %u B for \"%s\"; internal instead",
             (unsigned)bytes, tn ? tn : "?");
}

static void *book(void *p)
{
    if (p && esp_ptr_internal(p)) s_int_live += (int32_t)heap_caps_get_allocated_size(p);
    return p;
}

static void *tls_calloc(size_t n, size_t size)
{
    const bool marked = psram_marked();
    if (marked || scope_in_effect()) {          /* an opted-in task, or inside a psram_begin/end scope (F2) */
        void *p = heap_caps_calloc(n, size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (p) return p;
        if (marked)                             /* PSRAM out: the internal path below, which is
                                                 * exactly today's behaviour — and now it says so (2) */
            refused_to_internal(n * size);
    }
    return book(heap_caps_calloc(n, size, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
}

static void tls_free(void *ptr)
{
    if (ptr && esp_ptr_internal(ptr)) s_int_live -= (int32_t)heap_caps_get_allocated_size(ptr);
    heap_caps_free(ptr);
}

void orb_tls_mem_init(void)
{
    mbedtls_platform_set_calloc_free(tls_calloc, tls_free);
}
