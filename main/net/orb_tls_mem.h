#pragma once
#include <stdint.h>
/* Install the per-task allocator into mbedTLS. Call first thing in app_main,
 * before the radio's supplicant or anything else allocates through it. */
void orb_tls_mem_init(void);
/* Route the calling task's mbedTLS allocations to PSRAM (orb_tls_mem.c). Call
 * once from the task that will run TLS sessions, before its first handshake. */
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
