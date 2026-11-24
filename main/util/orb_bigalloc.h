/* orb_bigalloc — who takes the big blocks of the general PSRAM heap (memory plan, step 1; owner
 * 2026-11-21: "we really need way better app memory management ... that does not let the memory
 * fragment over time").
 *
 * The heap's own hooks (CONFIG_HEAP_USE_HOOKS) report every allocation and free; this keeps the
 * ones that matter for fragmentation — a block of ORB_BIGALLOC_MIN or more in external RAM, from
 * any allocator (heap_caps_*, malloc past CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL, a library's) —
 * with its size, when it was taken and four return addresses, live until it is freed and then in
 * a short history with how long it lived. The glass region is its own multi_heap and never comes
 * through here: its carve shows once, as the boot's one 3 MB block. A timer samples the general
 * heap's largest free block, so the worst moment is kept rather than averaged away.
 *
 * Read with GET /api/v1/debug/heap; decode the addresses with
 *   xtensa-esp32s3-elf-addr2line -pfiaC -e build/gorb-os.elf <pc> ... */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ORB_BIGALLOC_MIN   (64u * 1024u)
#define ORB_BIGALLOC_LIVE  32
#define ORB_BIGALLOC_HIST  32
#define ORB_BIGALLOC_PCS   4

/* Internal RAM (the cliff Wi-Fi TX and lwIP stand on): every live block of ORB_BIGALLOC_IMIN or
 * more, so a slow leak or a fragmenting holder shows by its callers. The table is in PSRAM and is
 * only touched while the flash cache is on; a block taken or freed with the cache off (an ISR
 * during a flash write) is not seen — rare, and counted in "int.blind". At each new low of internal
 * free (checked at a tracked internal alloc) the table is copied: "int.at_low" names who held
 * internal RAM at its worst moment. */
#define ORB_BIGALLOC_IMIN  256u
#define ORB_BIGALLOC_ILIVE 256

/* Start the largest-block sampler (the hooks run from boot). */
void orb_bigalloc_init(void);

/* The task that took the block standing when internal free hit its lowest yet, "" before
 * the first recorded low (BF10 §10 fix 6: the heapmin 3-minute line names it). */
const char *orb_bigalloc_low_task(void);

/* The JSON object (no trailing newline) into out; the bytes written, or the bytes it needed.
 * The internal table is listed only when with_int is set. */
int orb_bigalloc_json(char *out, size_t cap, bool with_int);
