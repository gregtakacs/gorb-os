#pragma once
#include <stdint.h>
/* Install the per-task allocator into mbedTLS. Call first thing in app_main,
 * before the radio's supplicant or anything else allocates through it. */
void orb_tls_mem_init(void);

/* The one FreeRTOS thread-local-storage index this file owns (BF10 §10 fix 1):
 * orb_tls_mem_psram_for_me() marks the calling task with a pointer stored on its
 * own TCB at this index, so there is no table that can fill, nothing to give
 * back, and the mark dies with the task (xTaskCreateStatic zeroes the TCB, so a
 * recycled handle never inherits PSRAM). Index 0 is left for ESP-IDF itself;
 * sdkconfig.defaults keeps CONFIG_FREERTOS_NUM_THREAD_LOCAL_STORAGE_POINTERS
 * strictly above this index, and orb_tls_mem.c refuses the build if it is not. */
#define ORB_TLS_PSRAM_TLS_INDEX 1

/* Route the calling task's mbedTLS allocations to PSRAM (orb_tls_mem.c). Call
 * once from the task that will run TLS sessions, before its first handshake.
 * EVERY outbound TLS task opts in (BF10 §10 fix 3) — the bench's -0x7F00 was
 * the third caller dropped by the old two-slot table, silently:
 *   - "studio"   (main/net/orb_studio.c; the check-in rides this same task),
 *   - the claim task (main/net/orb_claim.c),
 *   - "appnet"   (main/app/orb_app_net.c).
 * Tasks that only VERIFY a signature over bytes already fetched (the OTA check
 * and the app-install check) use the scoped pair below instead. tools/host_tls_mem_test.py
 * fails the build's test suite when a new esp_http_client_init or orb_https_new
 * caller's task is not on this list. */
void orb_tls_mem_psram_for_me(void);
/* A scoped version of the same policy, for a task that only wants PSRAM while
 * it runs one signature check (bench F2): between begin and end the CALLING
 * task's mbedTLS allocations go to PSRAM, falling back to internal only when
 * PSRAM is out — never a failed check for lack of the scope. Nestable per task;
 * at most 4 tasks hold a scope at once, and a fifth keeps today's behaviour and
 * logs once. End on every path (an unmatched end clamps at zero). */
void orb_tls_mem_psram_begin(void);
void orb_tls_mem_psram_end(void);
/* Internal-pool bytes mbedTLS holds right now (all tasks): the bench's check
 * that the per-task policy is what is actually happening. */
int32_t orb_tls_mem_internal_live(void);
