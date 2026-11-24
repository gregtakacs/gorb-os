/* orb_panic.c — the last panic, kept across the reset it causes. See orb_panic.h.
 *
 * The hook is a link-time wrap of esp_panic_handler (main/CMakeLists.txt), which
 * every panic path funnels through: faults, abort(), and both watchdogs. It can
 * live in flash: both IDF entry points (panicHandler, xt_unhandled_exception in
 * esp_system/port/panic_handler.c) re-enable the flash cache before they call it,
 * so a panic inside a flash write still reaches this code. It stays out of IRAM on
 * purpose — the boot's internal-RAM margin at esp_wifi_start() is ~2 KB, and the
 * first cut's ~200 B of IRAM hook tipped it into a crash loop (2026-10-31).
 */
#include "orb_panic.h"

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#include "esp_attr.h"   /* RTC_NOINIT_ATTR */
#include "esp_cpu_utils.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_memory_utils.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_debug_helpers.h"
#include "esp_private/freertos_debug.h"   /* uxTaskGetSnapshotAll: every task at the panic */
#include "esp_private/panic_internal.h"
#include "xtensa_context.h"

#include "orb_bigalloc.h"                 /* §10 fix 6: the last big internal alloc's taker, on the heapmin line */

#define PANIC_MAGIC 0x4f524251u   /* "ORBQ": the record grew (2026-11-20), an old one reads as none */
#define BOOT_MAGIC  0x4f524242u   /* "ORBB" */
#define PANIC_BT    12            /* frames kept; ~11 B each in the status reply */
#define PANIC_CODE  12            /* code-looking words found on the faulting stack */
#define PANIC_SCAN  256           /* words of that stack looked at, from sp up */
#define PANIC_TASKS 28            /* every task at the panic: name, stack start, end, saved sp */

typedef struct {
    uint32_t magic;
    uint32_t boot;                /* s_boot.count at the panic */
    uint32_t kind;                /* panic_exception_t */
    uint32_t core;
    uint32_t pc;
    uint32_t cause;               /* EXCCAUSE */
    uint32_t vaddr;               /* EXCVADDR */
    char     reason[32];          /* IDF's own words: "abort() was called", "StoreProhibited" */
    uint32_t n_bt;
    uint32_t bt[PANIC_BT];
    /* 2026-11-20 (Gold crash-looping ~4 s after boot, PC and A0 both garbage, the backtrace
     * "CORRUPTED" after one frame): what names the culprit when the walk cannot — the task
     * that was running, where its stack starts, the raw return address and stack pointer, the
     * code addresses still lying on its stack, and the last memory sample before the fault. */
    char     task[16];
    uint32_t stk_start;           /* pxTaskGetStackStart: sp below it is an overflow */
    uint32_t a0, sp;
    uint32_t n_code;
    uint32_t code[PANIC_CODE];
    uint32_t heap_free, heap_min, heap_largest, heap_at_ms;   /* internal RAM, last sample */
    /* Every task: two stacks that overlap, or a frame of one task inside another's stack, is
     * the shape a use-after-free of a stack takes (2026-11-20: SD driver frames on orbserial's). */
    uint32_t n_tasks;
    struct { char name[12]; uint32_t start, end, top; } tasks[PANIC_TASKS];
    uint32_t sum;
} panic_rec_t;

/* The last internal-RAM sample, written by orb_panic_note_heap() (a once-a-minute timer and
 * whoever else samples), read by the hook. Plain words: a torn read costs one stale number. */
static volatile uint32_t s_hfree, s_hmin, s_hlargest, s_hat_ms;

typedef struct {
    uint32_t magic;
    uint32_t count;
} boot_ctr_t;

/* RTC slow memory, not initialised at boot: a software reset (the one every
 * panic ends in) keeps it, a power cycle fills it with noise the magic and the
 * checksum turn away. */
static RTC_NOINIT_ATTR panic_rec_t s_rec;
static RTC_NOINIT_ATTR boot_ctr_t  s_boot;
static bool s_rec_ok;             /* the record validated at this boot */

static uint32_t rec_sum(const panic_rec_t *r)
{
    const uint32_t *w = (const uint32_t *)r;
    uint32_t s = 0x9e3779b9u;
    for (size_t i = 0; i < offsetof(panic_rec_t, sum) / sizeof(uint32_t); i++)
        s = (s ^ w[i]) * 0x01000193u;
    return s;
}

void __real_esp_panic_handler(panic_info_t *info);

void __wrap_esp_panic_handler(panic_info_t *info)
{
    panic_rec_t *r = &s_rec;
    r->magic = PANIC_MAGIC;
    r->boot  = (s_boot.magic == BOOT_MAGIC) ? s_boot.count : 0;
    r->kind  = (uint32_t)info->exception;
    r->core  = (uint32_t)info->core;
    r->pc    = (uint32_t)info->addr;
    r->cause = 0;
    r->vaddr = 0;
    r->n_bt  = 0;
    /* Safe to read now: the cache is back on before this runs (see the header), and
     * IDF's reasons are short static strings. Bounded copy, always terminated. */
    size_t i = 0;
    if (info->reason)
        for (; i < sizeof r->reason - 1 && info->reason[i]; i++) r->reason[i] = info->reason[i];
    r->reason[i] = '\0';
    const XtExcFrame *xt = (const XtExcFrame *)info->frame;
    if (xt) {
        r->cause = (uint32_t)xt->exccause;
        r->vaddr = (uint32_t)xt->excvaddr;
        /* The same walk panic_print_backtrace() prints, stopped at a frame the
         * stack checks reject rather than followed into garbage. */
        esp_backtrace_frame_t f = { .pc = xt->pc, .sp = xt->a1, .next_pc = xt->a0,
                                    .exc_frame = (void *)xt };
        r->bt[r->n_bt++] = esp_cpu_process_stack_pc(f.pc);
        while (r->n_bt < PANIC_BT && f.next_pc != 0 && esp_backtrace_get_next_frame(&f))
            r->bt[r->n_bt++] = esp_cpu_process_stack_pc(f.pc);
        r->a0 = (uint32_t)xt->a0;
        r->sp = (uint32_t)xt->a1;
    } else {
        r->a0 = r->sp = 0;
    }
    /* The task, by its name; its stack's start, so an sp below it reads as an overflow. */
    r->task[0] = '\0';
    r->stk_start = 0;
    TaskHandle_t t = xTaskGetCurrentTaskHandleForCore((BaseType_t)info->core);
    if (t) {
        const char *nm = pcTaskGetName(t);
        size_t j = 0;
        if (nm) for (; j < sizeof r->task - 1 && nm[j]; j++) r->task[j] = nm[j];
        r->task[j] = '\0';
        r->stk_start = (uint32_t)(uintptr_t)pxTaskGetStackStart(t);
    }
    /* The code addresses still on the stack, from sp up: when the frame chain is smashed these
     * are the callers that were there, newest first. Only a word-aligned sp in RAM is read. */
    r->n_code = 0;
    const uint32_t *w = (const uint32_t *)(uintptr_t)r->sp;
    if (r->sp && !(r->sp & 3u) && (esp_ptr_internal(w) || esp_ptr_external_ram(w))) {
        for (uint32_t k = 0; k < PANIC_SCAN && r->n_code < PANIC_CODE; k++) {
            if (!(esp_ptr_internal(w + k) || esp_ptr_external_ram(w + k))) break;
            const uint32_t v = esp_cpu_process_stack_pc(w[k]);
            /* code only: IRAM or flash text, never a PSRAM data pointer */
            if ((v >= 0x40370000u && v < 0x403E0000u) || (v >= 0x42000000u && v < 0x44000000u))
                r->code[r->n_code++] = v;
        }
    }
    r->heap_free = s_hfree; r->heap_min = s_hmin; r->heap_largest = s_hlargest; r->heap_at_ms = s_hat_ms;
    TaskSnapshot_t snap[PANIC_TASKS];
    UBaseType_t tcbsz = 0;
    const UBaseType_t nt = uxTaskGetSnapshotAll(snap, PANIC_TASKS, &tcbsz);
    r->n_tasks = 0;
    for (UBaseType_t q = 0; q < nt && q < PANIC_TASKS; q++) {
        TaskHandle_t h = (TaskHandle_t)snap[q].pxTCB;
        const char *nm = h ? pcTaskGetName(h) : NULL;
        size_t j = 0;
        if (nm) for (; j < sizeof r->tasks[0].name - 1 && nm[j]; j++) r->tasks[r->n_tasks].name[j] = nm[j];
        r->tasks[r->n_tasks].name[j] = '\0';
        r->tasks[r->n_tasks].start = h ? (uint32_t)(uintptr_t)pxTaskGetStackStart(h) : 0;
        r->tasks[r->n_tasks].end   = (uint32_t)(uintptr_t)snap[q].pxEndOfStack;
        r->tasks[r->n_tasks].top   = (uint32_t)(uintptr_t)snap[q].pxTopOfStack;
        r->n_tasks++;
    }
    r->sum = rec_sum(r);
    __real_esp_panic_handler(info);
}

/* Once a minute: the internal-RAM line a slow leak shows up in, and the sample a panic keeps.
 *
 * BF10 §10 fix 6: a largest block under 8 KB is the shape the bench's failure had — a TLS
 * record buffer refused at 17408 free-largest, a card mkdir refused at 1280 — so three
 * minutes of it is said in one line and kept as a flag on /api/v1/status ("heap_low"), which
 * is what the hub and the soak read while the fetches that tipped it are still invisible in
 * the minute between samples. The name riding the line is orb_bigalloc's: who took the last
 * tracked internal block at the pool's lowest free yet. It does NOT reboot: the orb that
 * fragments is usually still serving, and a reboot loses the very evidence this asks for. */
#define HEAP_LOW_BLOCK  8192u
static volatile uint8_t  s_low_minutes;    /* consecutive heap_ticks under HEAP_LOW_BLOCK; 255 clamps */
static volatile bool     s_heap_low;       /* the flag status reads; re-arming happens on a clear */

void orb_panic_heap_low(bool *low, uint32_t *largest)
{
    if (low) *low = s_heap_low;
    if (largest) *largest = s_hlargest;
}

static void heap_tick(void *arg)
{
    (void)arg;
    orb_panic_note_heap();
    ESP_LOGI("heapmin", "internal free %lu min %lu largest %lu | psram free %lu largest %lu",
             (unsigned long)s_hfree, (unsigned long)s_hmin, (unsigned long)s_hlargest,
             (unsigned long)heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
             (unsigned long)heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM));
    if (s_hlargest < HEAP_LOW_BLOCK) {
        if (s_low_minutes < UINT8_MAX) s_low_minutes++;
        if (s_low_minutes >= 3 && !s_heap_low) {
            s_heap_low = true;
            const char *own = orb_bigalloc_low_task();
            ESP_LOGW("heapmin", "internal largest %lu B for 3 min (owner of the last big alloc: %s)",
                     (unsigned long)s_hlargest, own && own[0] ? own : "unknown");
        }
    } else {
        s_low_minutes = 0;
        s_heap_low = false;
    }
}

void orb_panic_boot(void)
{
    if (s_boot.magic != BOOT_MAGIC) {
        s_boot.magic = BOOT_MAGIC;
        s_boot.count = 0;
    }
    s_boot.count++;
    s_rec_ok = s_rec.magic == PANIC_MAGIC && s_rec.n_bt <= PANIC_BT && s_rec.n_code <= PANIC_CODE && s_rec.n_tasks <= PANIC_TASKS &&
               s_rec.sum == rec_sum(&s_rec) && s_rec.boot < s_boot.count;
    orb_panic_note_heap();
    static esp_timer_handle_t tm;
    const esp_timer_create_args_t a = { .callback = heap_tick, .name = "heapmin" };
    if (!tm && esp_timer_create(&a, &tm) == ESP_OK) esp_timer_start_periodic(tm, 60ull * 1000 * 1000);
}

/* The task the panic that ended the LAST boot happened in, or false when this boot did not
 * come out of a recorded panic (no record, or an older one the record outlived). */
bool orb_panic_last_task(char *out, size_t cap)
{
    if (!cap) return false;
    out[0] = '\0';
    if (!s_rec_ok || s_boot.count - s_rec.boot != 1) return false;
    size_t j = 0;
    for (; j < cap - 1 && j < sizeof s_rec.task && s_rec.task[j]; j++) out[j] = s_rec.task[j];
    out[j] = '\0';
    return j > 0;
}

void orb_panic_note_heap(void)
{
    s_hfree    = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    s_hmin     = (uint32_t)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    s_hlargest = (uint32_t)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    s_hat_ms   = (uint32_t)(esp_timer_get_time() / 1000);
}

static const char *kind_name(uint32_t k)
{
    switch (k) {
    case PANIC_EXCEPTION_DEBUG: return "debug";
    case PANIC_EXCEPTION_IWDT:  return "int-wdt";
    case PANIC_EXCEPTION_TWDT:  return "task-wdt";
    case PANIC_EXCEPTION_ABORT: return "abort";
    case PANIC_EXCEPTION_FAULT: return "fault";
    }
    return "?";
}

int orb_panic_json(char *out, size_t cap)
{
    if (!cap) return -1;
    out[0] = '\0';
    if (!s_rec_ok) return 0;
    /* The reason as JSON-safe text: IDF's strings carry no quotes, but a record the
     * checksum passed is still bytes from a crash, so anything outside plain
     * printable ASCII (and the two JSON specials) is dropped rather than trusted. */
    char reason[sizeof s_rec.reason];
    size_t k = 0;
    for (size_t i = 0; i < sizeof s_rec.reason && s_rec.reason[i]; i++) {
        const char c = s_rec.reason[i];
        if (c >= 0x20 && c < 0x7f && c != '"' && c != '\\') reason[k++] = c;
    }
    reason[k] = '\0';
    /* boots_ago 1 is "the reset this boot came out of"; larger numbers are older
     * panics the record has outlived, so a reader never mistakes one for news. */
    int n = snprintf(out, cap,
                     "\"panic\":{\"boots_ago\":%u,\"kind\":\"%s\",\"reason\":\"%s\",\"core\":%u,"
                     "\"pc\":\"0x%08x\",\"cause\":%u,\"vaddr\":\"0x%08x\",\"bt\":\"",
                     (unsigned)(s_boot.count - s_rec.boot), kind_name(s_rec.kind), reason,
                     (unsigned)s_rec.core, (unsigned)s_rec.pc, (unsigned)s_rec.cause,
                     (unsigned)s_rec.vaddr);
    for (uint32_t i = 0; i < s_rec.n_bt && n > 0 && (size_t)n < cap; i++)
        n += snprintf(out + n, cap - (size_t)n, i ? " 0x%08x" : "0x%08x", (unsigned)s_rec.bt[i]);
    char task[sizeof s_rec.task];
    k = 0;
    for (size_t i = 0; i < sizeof s_rec.task && s_rec.task[i]; i++) {
        const char c = s_rec.task[i];
        if (c >= 0x20 && c < 0x7f && c != '"' && c != '\\') task[k++] = c;
    }
    task[k] = '\0';
    if (n > 0 && (size_t)n < cap)
        n += snprintf(out + n, cap - (size_t)n,
                      "\",\"task\":\"%s\",\"stk_start\":\"0x%08x\",\"a0\":\"0x%08x\",\"sp\":\"0x%08x\","
                      "\"overflow\":%s,\"heap\":{\"free\":%u,\"min\":%u,\"largest\":%u,\"at_ms\":%u},\"code\":\"",
                      task, (unsigned)s_rec.stk_start, (unsigned)s_rec.a0, (unsigned)s_rec.sp,
                      (s_rec.stk_start && s_rec.sp && s_rec.sp < s_rec.stk_start) ? "true" : "false",
                      (unsigned)s_rec.heap_free, (unsigned)s_rec.heap_min, (unsigned)s_rec.heap_largest,
                      (unsigned)s_rec.heap_at_ms);
    for (uint32_t i = 0; i < s_rec.n_code && n > 0 && (size_t)n < cap; i++)
        n += snprintf(out + n, cap - (size_t)n, i ? " 0x%08x" : "0x%08x", (unsigned)s_rec.code[i]);
    if (n > 0 && (size_t)n < cap) n += snprintf(out + n, cap - (size_t)n, "\",\"tasks\":\"");
    for (uint32_t i = 0; i < s_rec.n_tasks && n > 0 && (size_t)n < cap; i++) {
        char tn[sizeof s_rec.tasks[0].name];
        size_t m = 0;
        for (size_t c = 0; c < sizeof tn - 1 && s_rec.tasks[i].name[c]; c++) {
            const char ch = s_rec.tasks[i].name[c];
            if (ch > 0x20 && ch < 0x7f && ch != '"' && ch != '\\') tn[m++] = ch;
        }
        tn[m] = '\0';
        n += snprintf(out + n, cap - (size_t)n, "%s%s:%x-%x@%x", i ? " " : "", tn,
                      (unsigned)s_rec.tasks[i].start, (unsigned)s_rec.tasks[i].end, (unsigned)s_rec.tasks[i].top);
    }
    if (n > 0 && (size_t)n < cap) n += snprintf(out + n, cap - (size_t)n, "\"},");
    if (n < 0 || (size_t)n >= cap) {
        out[0] = '\0';
        return -1;
    }
    return n;
}
