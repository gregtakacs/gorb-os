/* orb_bigalloc.c — see orb_bigalloc.h. */
#include "orb_bigalloc.h"

#include <stdio.h>
#include <string.h>

#include "esp_attr.h"
#include "esp_cpu_utils.h"
#include "esp_debug_helpers.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_memory_utils.h"
#include "esp_timer.h"
#include "esp_private/cache_utils.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

typedef struct {
    void    *ptr;
    uint32_t size;
    uint32_t at_ms;               /* when it was taken */
    uint32_t life_ms;             /* history only: how long it was held */
    uint32_t pc[ORB_BIGALLOC_PCS];
    char     task[8];             /* the taker's task, cut */
} big_t;

/* PSRAM: only ever touched for a block that is itself in PSRAM, which the cache must be on to
 * take or give back — so the table is reachable whenever the hooks reach it. */
EXT_RAM_BSS_ATTR static big_t s_live[ORB_BIGALLOC_LIVE];
EXT_RAM_BSS_ATTR static big_t s_hist[ORB_BIGALLOC_HIST];
EXT_RAM_BSS_ATTR static big_t s_ilive[ORB_BIGALLOC_ILIVE];
/* The internal table as it stood at internal RAM's lowest free yet (seen at a tracked alloc):
 * who held it at the worst moment, read later when the replies go through again. */
EXT_RAM_BSS_ATTR static big_t s_isnap[ORB_BIGALLOC_ILIVE];
static uint32_t s_isnap_free = UINT32_MAX, s_isnap_ms, s_isnap_n, s_isnap_tracked, s_isnap_size;
static char s_isnap_task[8];                 /* the taker whose alloc made the low */
/* The heap's own minimum, when it fell between two looks: the low came where no look ran (a
 * small block taken with the flash cache off — a flash write — or before the hooks saw it). */
static uint32_t s_ioff_n, s_ioff_b;           /* internal allocs with the cache off, and bytes */
static uint32_t s_unseen_min = UINT32_MAX, s_unseen_ms, s_unseen_off_n;
static uint32_t s_seen_min = UINT32_MAX, s_off_n_at_look;

static uint32_t s_hist_at, s_count, s_dropped, s_live_bytes, s_peak_bytes;
static uint32_t s_icount, s_idropped, s_iblind, s_ibytes;
static uint32_t s_ilargest_low = UINT32_MAX, s_ifree_low = UINT32_MAX, s_ilow_at_ms;
static uint32_t s_largest_low = UINT32_MAX, s_free_low = UINT32_MAX, s_low_at_ms;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static esp_timer_handle_t s_timer;

static uint32_t now_ms(void) { return (uint32_t)(esp_timer_get_time() / 1000); }

/* A new low of internal free: the table copied, with who took the block that made it (any size:
 * the true bottom comes from lwIP's and the radio's small blocks, which the table does not keep). */
static void low_check(uint32_t size)   /* flash: called with the cache on only */
{
    const uint32_t ifree = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    const uint32_t imin = (uint32_t)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL);
    if (imin < s_seen_min) {                  /* it fell since the last look */
        if (imin < ifree && imin < s_unseen_min) {
            s_unseen_min = imin;
            s_unseen_ms = now_ms();
            s_unseen_off_n = s_ioff_n - s_off_n_at_look;
        }
        s_seen_min = imin;
    }
    s_off_n_at_look = s_ioff_n;
    if (ifree >= s_isnap_free) return;
    TaskHandle_t me = xTaskGetCurrentTaskHandle();
    const char *tn = me ? pcTaskGetName(me) : NULL;
    portENTER_CRITICAL_SAFE(&s_mux);
    if (ifree < s_isnap_free) {
        memcpy(s_isnap, s_ilive, sizeof s_isnap);
        s_isnap_free = ifree;
        s_isnap_ms = now_ms();
        s_isnap_n++;
        s_isnap_tracked = s_ibytes;
        s_isnap_size = size;
        size_t i = 0;
        for (; tn && i + 1 < sizeof s_isnap_task && tn[i]; i++) s_isnap_task[i] = tn[i];
        s_isnap_task[i] = 0;
    }
    portEXIT_CRITICAL_SAFE(&s_mux);
}

/* The taker: four return addresses above the allocator, from the frame we are called in. */
static void take_pcs(uint32_t pc[ORB_BIGALLOC_PCS])
{
    esp_backtrace_frame_t f;
    esp_backtrace_get_start(&f.pc, &f.sp, &f.next_pc);
    int skip = 3, n = 0;                                   /* this hook, CALL_HOOK's caller, the heap */
    while (n < ORB_BIGALLOC_PCS && esp_backtrace_get_next_frame(&f)) {
        if (skip > 0) { skip--; continue; }
        pc[n++] = esp_cpu_process_stack_pc(f.pc);
    }
    while (n < ORB_BIGALLOC_PCS) pc[n++] = 0;
}

/* IRAM (the heap header places them there): the heap calls these for every block, the small internal ones taken with the flash
 * cache off included. Their first line is all such a call ever runs (esp_ptr_external_ram is
 * inline); everything past it is for a big external block, which needs the cache on. */
void esp_heap_trace_alloc_hook(void *ptr, size_t size, uint32_t caps)
{
    (void)caps;
    if (ptr == NULL) return;
    const bool ext = esp_ptr_external_ram(ptr);
    if (ext ? size < ORB_BIGALLOC_MIN : size < ORB_BIGALLOC_IMIN) {        /* the common case */
        if (!ext && spi_flash_cache_enabled()) low_check((uint32_t)size);
        else if (!ext) { s_ioff_n++; s_ioff_b += (uint32_t)size; }
        return;
    }
    if (!ext && !spi_flash_cache_enabled()) { s_iblind++; s_ioff_n++; s_ioff_b += (uint32_t)size; return; }   /* the table is PSRAM */
    big_t b = { .ptr = ptr, .size = (uint32_t)size, .at_ms = now_ms() };
    take_pcs(b.pc);
    TaskHandle_t me = xTaskGetCurrentTaskHandle();            /* NULL before the scheduler */
    const char *tn = me ? pcTaskGetName(me) : NULL;
    if (tn) { size_t i = 0; for (; i + 1 < sizeof b.task && tn[i]; i++) b.task[i] = tn[i]; b.task[i] = 0; }
    big_t *tab = ext ? s_live : s_ilive;
    const int len = ext ? ORB_BIGALLOC_LIVE : ORB_BIGALLOC_ILIVE;
    portENTER_CRITICAL_SAFE(&s_mux);
    /* realloc in place calls this again for the same pointer, with no free between: update it */
    int slot = -1, empty = -1;
    for (int i = 0; i < len; i++) {
        if (tab[i].ptr == ptr) { slot = i; break; }
        if (empty < 0 && tab[i].ptr == NULL) empty = i;
    }
    uint32_t *bytes = ext ? &s_live_bytes : &s_ibytes;
    if (slot >= 0) { *bytes -= tab[slot].size; tab[slot] = b; }
    else if (empty >= 0) tab[empty] = b;
    else if (ext) s_dropped++; else s_idropped++;
    if (slot >= 0 || empty >= 0) *bytes += (uint32_t)size;
    if (ext) { s_count++; if (s_live_bytes > s_peak_bytes) s_peak_bytes = s_live_bytes; }
    else s_icount++;
    portEXIT_CRITICAL_SAFE(&s_mux);
    if (!ext) low_check((uint32_t)size);              /* a free never makes a low */
}

void esp_heap_trace_free_hook(void *ptr)
{
    if (ptr == NULL) return;
    if (!esp_ptr_external_ram(ptr)) {
        if (!spi_flash_cache_enabled()) return;
        portENTER_CRITICAL_SAFE(&s_mux);
        for (int i = 0; i < ORB_BIGALLOC_ILIVE; i++) {
            if (s_ilive[i].ptr != ptr) continue;
            s_ibytes -= s_ilive[i].size;
            s_ilive[i].ptr = NULL;
            break;
        }
        portEXIT_CRITICAL_SAFE(&s_mux);
        return;
    }
    portENTER_CRITICAL_SAFE(&s_mux);
    for (int i = 0; i < ORB_BIGALLOC_LIVE; i++) {
        if (s_live[i].ptr != ptr) continue;
        big_t b = s_live[i];
        b.life_ms = now_ms() - b.at_ms;
        s_hist[s_hist_at % ORB_BIGALLOC_HIST] = b;
        s_hist_at++;
        s_live_bytes -= b.size;
        s_live[i].ptr = NULL;
        break;
    }
    portEXIT_CRITICAL_SAFE(&s_mux);
}

/* the general heap's worst moment, every 2 s */
static void sample(void *arg)
{
    (void)arg;
    const uint32_t largest = (uint32_t)heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM);
    const uint32_t freeb = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
    const uint32_t ilargest = (uint32_t)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL);
    const uint32_t ifree = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    portENTER_CRITICAL_SAFE(&s_mux);
    if (largest < s_largest_low) { s_largest_low = largest; s_low_at_ms = now_ms(); }
    if (freeb < s_free_low) s_free_low = freeb;
    if (ilargest < s_ilargest_low) { s_ilargest_low = ilargest; s_ilow_at_ms = now_ms(); }
    if (ifree < s_ifree_low) s_ifree_low = ifree;
    portEXIT_CRITICAL_SAFE(&s_mux);
}

void orb_bigalloc_init(void)
{
    const esp_timer_create_args_t a = { .callback = sample, .name = "bigalloc" };
    if (esp_timer_create(&a, &s_timer) == ESP_OK) esp_timer_start_periodic(s_timer, 2000000);
}

/* The task that took the block standing when internal free hit its lowest yet
 * ("" until one is recorded) — the name BF10 §10 fix 6 puts on the heapmin line.
 * Points into PSRAM statics written under the mux; the word is stable. */
const char *orb_bigalloc_low_task(void)
{
    return s_isnap_task;
}

static void put(char *out, size_t cap, size_t *n, const big_t *b, bool hist)
{
    char life[24] = "";
    if (hist) snprintf(life, sizeof life, ",\"life_ms\":%u", (unsigned)b->life_ms);
    const int w = snprintf(out + *n, *n < cap ? cap - *n : 0,
                           "{\"kb\":%u,\"b\":%u,\"age_s\":%u,\"task\":\"%s\"%s,"
                           "\"pc\":[\"0x%08x\",\"0x%08x\",\"0x%08x\",\"0x%08x\"]}",
                           (unsigned)(b->size / 1024), (unsigned)b->size, (unsigned)((now_ms() - b->at_ms) / 1000),
                           b->task, life, (unsigned)b->pc[0], (unsigned)b->pc[1],
                           (unsigned)b->pc[2], (unsigned)b->pc[3]);
    if (w > 0) *n += (size_t)w;
}

int orb_bigalloc_json(char *out, size_t cap, bool with_int)
{
    /* a copy under the lock, the formatting outside it (PSRAM: internal RAM is what this watches) */
    EXT_RAM_BSS_ATTR static big_t live[ORB_BIGALLOC_LIVE], hist[ORB_BIGALLOC_HIST];
    EXT_RAM_BSS_ATTR static big_t ilive[ORB_BIGALLOC_ILIVE], isnap[ORB_BIGALLOC_ILIVE];
    uint32_t snfree, snms, snn, sntr, snsz, unmin, unms, unoff, offn, offb;
    char sntask[8];
    uint32_t hat, count, dropped, lb, pb, llow, flow, lowat;
    uint32_t ic, idr, ibl, ib, illow, iflow, ilowat;
    portENTER_CRITICAL_SAFE(&s_mux);
    memcpy(live, s_live, sizeof live);
    memcpy(hist, s_hist, sizeof hist);
    if (with_int) { memcpy(ilive, s_ilive, sizeof ilive); memcpy(isnap, s_isnap, sizeof isnap); }
    snfree = s_isnap_free; snms = s_isnap_ms; snn = s_isnap_n; sntr = s_isnap_tracked; snsz = s_isnap_size;
    memcpy(sntask, s_isnap_task, sizeof sntask);
    unmin = s_unseen_min; unms = s_unseen_ms; unoff = s_unseen_off_n; offn = s_ioff_n; offb = s_ioff_b;
    hat = s_hist_at; count = s_count; dropped = s_dropped; lb = s_live_bytes; pb = s_peak_bytes;
    llow = s_largest_low; flow = s_free_low; lowat = s_low_at_ms;
    ic = s_icount; idr = s_idropped; ibl = s_iblind; ib = s_ibytes;
    illow = s_ilargest_low; iflow = s_ifree_low; ilowat = s_ilow_at_ms;
    portEXIT_CRITICAL_SAFE(&s_mux);
    multi_heap_info_t ii;
    heap_caps_get_info(&ii, MALLOC_CAP_INTERNAL);
    size_t n = 0;
    int w = snprintf(out, cap,
                     "{\"now\":{\"free\":%u,\"largest\":%u},\"low\":{\"free\":%u,\"largest\":%u,\"at_s\":%u},"
                     "\"big\":{\"count\":%u,\"dropped\":%u,\"live_kb\":%u,\"peak_kb\":%u,\"min_kb\":%u},",
                     (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
                     (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM),
                     (unsigned)(flow == UINT32_MAX ? 0 : flow), (unsigned)(llow == UINT32_MAX ? 0 : llow),
                     (unsigned)(lowat / 1000), (unsigned)count, (unsigned)dropped,
                     (unsigned)(lb / 1024), (unsigned)(pb / 1024), (unsigned)(ORB_BIGALLOC_MIN / 1024));
    if (w > 0) n = (size_t)w;
    w = snprintf(out + n, n < cap ? cap - n : 0,
                 "\"int\":{\"free\":%u,\"largest\":%u,\"min_free\":%u,\"free_blocks\":%u,"
                 "\"low\":{\"free\":%u,\"largest\":%u,\"at_s\":%u},\"count\":%u,\"dropped\":%u,"
                 "\"blind\":%u,\"tracked_b\":%u,\"min_b\":%u,\"live\":[",
                 (unsigned)ii.total_free_bytes, (unsigned)ii.largest_free_block,
                 (unsigned)ii.minimum_free_bytes, (unsigned)ii.free_blocks,
                 (unsigned)(iflow == UINT32_MAX ? 0 : iflow), (unsigned)(illow == UINT32_MAX ? 0 : illow),
                 (unsigned)(ilowat / 1000), (unsigned)ic, (unsigned)idr, (unsigned)ibl, (unsigned)ib,
                 (unsigned)ORB_BIGALLOC_IMIN);
    if (w > 0) n += (size_t)w;
    bool first = true;
    for (int i = 0; with_int && i < ORB_BIGALLOC_ILIVE; i++) {
        if (ilive[i].ptr == NULL) continue;
        if (!first && n < cap) out[n] = ',';
        if (!first) n++;
        first = false;
        put(out, cap, &n, &ilive[i], false);
    }
    /* the table at the lowest free yet; age_s there is its age now, at_s when the low was */
    /* untracked = what was taken but is in no row: blocks under min_b, and the cache-off ones */
    w = snprintf(out + n, n < cap ? cap - n : 0,
                 "],\"at_low\":{\"free\":%u,\"at_s\":%u,\"lows\":%u,\"by\":\"%s\",\"size\":%u,"
                 "\"tracked_b\":%u,\"untracked_b\":%d,"
                 "\"unseen\":{\"min\":%u,\"at_s\":%u,\"cache_off_allocs\":%u},\"cache_off\":{\"n\":%u,\"b\":%u},\"blocks\":[",
                 (unsigned)(snfree == UINT32_MAX ? 0 : snfree), (unsigned)(snms / 1000), (unsigned)snn, sntask,
                 (unsigned)snsz, (unsigned)sntr,
                 snfree == UINT32_MAX ? 0 : (int)(ii.total_free_bytes + ii.total_allocated_bytes) - (int)snfree - (int)sntr,
                 (unsigned)(unmin == UINT32_MAX ? 0 : unmin), (unsigned)(unms / 1000), (unsigned)unoff,
                 (unsigned)offn, (unsigned)offb);
    if (w > 0) n += (size_t)w;
    first = true;
    for (int i = 0; with_int && i < ORB_BIGALLOC_ILIVE; i++) {
        if (isnap[i].ptr == NULL) continue;
        if (!first && n < cap) out[n] = ',';
        if (!first) n++;
        first = false;
        put(out, cap, &n, &isnap[i], false);
    }
    w = snprintf(out + n, n < cap ? cap - n : 0, "]}},\"live\":[");
    if (w > 0) n += (size_t)w;
    first = true;
    for (int i = 0; i < ORB_BIGALLOC_LIVE; i++) {
        if (live[i].ptr == NULL) continue;
        if (!first && n < cap) out[n] = ',';
        if (!first) n++;
        first = false;
        put(out, cap, &n, &live[i], false);
    }
    w = snprintf(out + n, n < cap ? cap - n : 0, "],\"history\":[");
    if (w > 0) n += (size_t)w;
    first = true;
    const uint32_t k = hat < ORB_BIGALLOC_HIST ? hat : ORB_BIGALLOC_HIST;
    for (uint32_t j = 0; j < k; j++) {                     /* newest first */
        const big_t *b = &hist[(hat - 1 - j) % ORB_BIGALLOC_HIST];
        if (!first && n < cap) out[n] = ',';
        if (!first) n++;
        first = false;
        put(out, cap, &n, b, true);
    }
    w = snprintf(out + n, n < cap ? cap - n : 0, "]}");
    if (w > 0) n += (size_t)w;
    return (int)n;
}
