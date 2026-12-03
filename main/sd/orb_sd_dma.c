/* The card's own DMA memory: a small private heap the SD path allocates from, so a
 * card read never has to go to the shared internal pool (owner, 2026-11-09).
 *
 * The SD stack asks for internal DMA memory all the time, in small pieces: a 512 B
 * bounce per sdmmc_read_sectors/write_sectors call into a PSRAM buffer
 * (sdmmc_cmd.c:477, :611 — every FatFs window here is in PSRAM), the SPI master's
 * bounce for each command block that sits on a PSRAM task stack (spi_master.c:1145,
 * :1165 — most OS tasks have one), the SDSPI slot's block buffer (sdspi_host.c:162)
 * and a handful of tiny response buffers at mount (sdmmc_sd.c, sdmmc_common.c:401).
 * Each is freed again at once. With the radio associated that pool is fragmented
 * below even those asks (measured: 125 B refused with 4,315 B free), so the card lock
 * used to free the display's whole tile ring (2 x 18,640 B) into the pool and take it
 * back on release. The take-back is a fresh allocation, and anything that took a
 * piece of the hole meanwhile (the radio, lwIP) leaves no 18,640 B block for it: the
 * ring comes back short (seen on Bronze under radar, 1 of 2) or not at all, and the
 * glass stops refreshing.
 *
 * So the card never touches the shared pool after this: every internal-DMA ask
 * of ORB_SD_DMA_MAX_ASK or less is served from the arena below, an IDF multi_heap
 * of its own over a fixed block of internal DRAM, under the arena's own mutex —
 * from ANY task, not only the card lock's holder (BF10 §10 fix 4: the bench's
 * 00:13:56 mkdir came from a task that did not hold the lock, met the general
 * heap with a 1280 B largest block, and lost the card mid-store). The ring stays
 * where it is, and the churn the card makes stays inside its own block, where
 * nothing else can fragment it or take it.
 *
 * The hook is the linker: main/CMakeLists.txt wraps the heap_caps entry points the
 * SD stack reaches (directly, through esp_dma_capable_malloc, and through free()).
 * Everything else passes straight through to the real heap. heap_caps_free is IRAM
 * and is called from ISRs and with the flash cache off, so every wrapper here is
 * IRAM_ATTR, its data is in DRAM, and it only calls multi_heap (IRAM unless
 * CONFIG_HEAP_PLACE_FUNCTION_INTO_FLASH) and a spinlock.
 *
 * A full arena is not a failure: the ask falls through to the real heap, which is
 * exactly the old behaviour minus the ring loan, and the fall is counted for
 * /api/v1/status ("sd".dma_falls). */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "esp_attr.h"
#include "esp_cpu.h"                     /* esp_cpu_get_sp: F1's stack-room test */
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_private/cache_utils.h"   /* spi_flash_cache_enabled: the fall-through line is not cache-off-safe */
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "multi_heap.h"

#include "orb_sd_dma.h"

static const char *TAG = "orb_sd_dma";

/* Allocated from the shared pool once, at the first card lock, and kept for the life of
 * the boot: a fixed 3 KB that never moves fragments nothing. Not .bss: an unprovisioned
 * boot ends with that pool near zero (orb_net.c, "a 533 B .bss line ... tipped"), and a
 * block taken at run time can be refused, where a .bss one would refuse something else.
 * Refused, the lock lends the tile ring the old way (orb_sd_lock) and asks again next
 * time.
 *
 * Sized from the asks above at their worst together, plus the BF10 ask that
 * proved the old bound was the card's own cliff: at 00:13:54 the general heap's
 * largest block was 1280 B during a TLS handshake in internal RAM, and the
 * card's next DMA ask had to meet exactly that. 4608 B (+1536 over the 3072 the
 * v1.9.0 arena carried) holds the slot's block buffer (516 B, kept while
 * mounted) beside one 4 KB block — the SD stack's largest single read
 * (sdmmc_read_bytes with a 4 KB aligned buffer), a sector bounce (512 B), two
 * SPI command bounces (~32 B each), a response, and multi_heap's own control
 * block and per-block heads. The bench reads dma_min after a mount and a theme
 * store to check it. */
#define ORB_SD_DMA_ARENA    4608
/* An ask bigger than this is not one of the card's small bounces any more, but
 * §10's rule is that a card-path ask never pays the general heap's fragmentation
 * price on the way out, so this covers the stack's whole normal range; a larger
 * ask goes to the real heap and the fall-through line names it (fix 4). */
#define ORB_SD_DMA_MAX_ASK  4096
/* v192 §8: the fall-through line coalesces per source — a (task name, size bucket)
 * pair logs verbatim once, then at most one summary line per window. The 12,057-line
 * v1.9.1 soak was one ring-refund loop shouting, not 12,057 events. */
#define ORB_SD_DMA_FALL_WINDOW_US   60000000
/* Live source rows; the oldest is evicted when the table is full and its totals
 * fold into the reported row, never into nothing. */
#define ORB_SD_DMA_FALL_SOURCES     8
/* The task-name key's cap; pcTaskGetName names fit, the copy truncates if one ever
 * does not, and the truncated form is still a stable key. */
#define ORB_SD_DMA_TASK_MAX         24

static uint8_t *volatile s_arena;          /* NULL until the first lock funds it */
static multi_heap_handle_t s_heap;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static TaskHandle_t volatile s_owner;      /* the card lock's holder, or NULL */
static volatile uint32_t s_falls;          /* asks the arena could not hold */
static volatile uint32_t s_logged;         /* fall lines that actually went out (v192 §8) */
static volatile uint32_t s_unshown;        /* falls nothing could print: the flash cache off (v192 §8), or a
                                            * caller too short of stack for a log line (v1.9.16c F1) */

void *__real_heap_caps_aligned_alloc(size_t alignment, size_t size, uint32_t caps);
void __real_heap_caps_free(void *ptr);

bool orb_sd_dma_ready(void)
{
    if (s_heap) return true;
    uint8_t *a = __real_heap_caps_aligned_alloc(16, ORB_SD_DMA_ARENA,
                                                MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
    if (!a) return false;
    const multi_heap_handle_t h = multi_heap_register(a, ORB_SD_DMA_ARENA);
    if (!h) {
        __real_heap_caps_free(a);
        ESP_LOGE(TAG, "the card's DMA arena would not register");
        return false;
    }
    s_arena = a;          /* the range first: a free() of an arena block checks it */
    s_heap = h;
    ESP_LOGI(TAG, "card DMA arena: %u B, %u B usable", (unsigned)ORB_SD_DMA_ARENA,
             (unsigned)multi_heap_free_size(h));
    return true;
}

void orb_sd_dma_owner(TaskHandle_t t) { s_owner = t; }

void orb_sd_dma_stats(uint32_t *free_b, uint32_t *min_b, uint32_t *falls)
{
    *free_b = s_heap ? (uint32_t)multi_heap_free_size(s_heap) : 0;
    *min_b  = s_heap ? (uint32_t)multi_heap_minimum_free_size(s_heap) : 0;
    *falls  = s_falls;
}

static inline IRAM_ATTR bool in_arena(const void *p)
{
    const uint8_t *a = s_arena;
    return a && (const uint8_t *)p >= a && (const uint8_t *)p < a + ORB_SD_DMA_ARENA;
}

/* BF10 §10 fix 4: the arena serves every task, not the lock holder alone —
 * the bench's failed mkdir came from outside the lock, and a card read may not
 * meet the general heap from whichever corner of it the caller's task happens
 * to sit in. The mutex below, not the identity of the caller, is what makes it
 * safe. ISR context still passes through: no spinlock is taken for a caller
 * that must not take one. */
static inline IRAM_ATTR bool for_arena(size_t size, uint32_t caps)
{
    return s_heap && (caps & MALLOC_CAP_DMA) && !(caps & MALLOC_CAP_SPIRAM) &&
           size && size <= ORB_SD_DMA_MAX_ASK && !xPortInIsrContext();
}

/* v192 §8 — the fall-through coalescer. Counting is untouched: every fall still
 * bumps s_falls exactly as before. What changed is the shouting. A source is one
 * (task name, size bucket) pair — the task that will pay the general heap's
 * fragmentation price, and which half of the ask range it fell in: "too big"
 * over ORB_SD_DMA_MAX_ASK, "arena busy" at or under it. The first occurrence of
 * a source logs the old verbatim line; later ones within the window only bump
 * its counter, and when the window closes the next fall of that source prints
 * one summary line naming how many it stands for. The soak's 12,057 lines came
 * from ONE loop (display.c ring_refund(), two ~18.6k asks) and said one thing
 * 12,057 times, while the boot lines said `arena busy` twice and `too big`
 * twice: a plain rate limit would keep whichever line happens to arrive in each
 * window — the same text over and over — and still bury the next distinct
 * problem. Per-source, the boot's two distinct shapes survive however deep one
 * loop floods, and one minute of a 200 Hz flood costs two lines. Two callers
 * sharing a task name share a row: the name is the key, on purpose. At most
 * ORB_SD_DMA_FALL_SOURCES rows stay live; an evicted row folds into the
 * readout's totals, never into nothing. Cache-off callers never reach the
 * coalescer at all (below), so the readout is honest about what the log could
 * have shown. The block between the begin/end markers is pure C99 +
 * <string.h>/<stdio.h>, lifted verbatim by tools/host_sd_dma_fall_test.py and
 * compiled there against a fake clock. */
/* orb_sd_dma fall coalescer begin */
typedef struct {
    char     name[ORB_SD_DMA_TASK_MAX];   /* the task name, NUL-padded key */
    uint32_t total;                       /* falls this row has counted, saturating */
    uint32_t pending;                     /* falls not yet carried by a log line */
    int64_t  last_emitted_us;             /* window start: the last line printed */
    uint8_t  bucket;                      /* 0 = arena busy, 1 = too big */
    uint8_t  verbatim_shown;              /* the first line went out */
    uint8_t  summarized;                  /* a summary line went out for this row */
    uint8_t  saturated;                   /* total hit the cap: prints as 9999+ once */
} orb_sd_dma_fall_row_t;

static orb_sd_dma_fall_row_t s_fall_rows[ORB_SD_DMA_FALL_SOURCES];
static uint32_t              s_fall_rows_n;   /* live rows, filled in order */
static uint32_t              s_fall_evict;    /* round-robin eviction hand */

/* Folds of rows that left the live table. Their falls live on in s_falls; these
 * carry the per-source detail the readout must not lose. Indexed by bucket. */
static uint32_t              s_fold_total[2];    /* evicted rows' falls */
static uint32_t              s_fold_owed[2];     /* ... owed a line, suppressed */
static uint32_t              s_fold_unshown[2];  /* ... no line ever printed */
static uint32_t              s_fold_lost[2];     /* ... past what a row can carry */

enum {
    ORB_SD_DMA_FALL_LOG = 0,   /* write out_line: the source's first verbatim line */
    ORB_SD_DMA_FALL_SWALLOW,   /* write nothing: inside a window, counted here */
    ORB_SD_DMA_FALL_SUMMARIZE  /* write out_line: the window closed on N suppressed */
};

typedef struct {
    int      action;
    uint32_t size;     /* the ask that produced this event: verbatim's lead */
    uint32_t more;     /* what SUMMARIZE counts: falls since the last line */
    uint32_t elapsed;  /* how long that window was, seconds */
    uint8_t  bucket;
    char     name[ORB_SD_DMA_TASK_MAX + 1];
} orb_sd_dma_fall_ev_t;

static int orb_sd_dma_fall_bucket(uint32_t size)
{
    return size > (uint32_t)ORB_SD_DMA_MAX_ASK;
}

/* The §3 half of the wording, from the bucket alone: the reason a fall line
 * carries and the door's rows repeat. */
static const char *orb_sd_dma_fall_reason(unsigned bucket)
{
    return bucket ? "too big" : "arena busy";
}

/* The clock, for the lifted host build; the firmware links the real, IRAM-safe
 * esp_timer_get_time from libesp_timer.a, and a host harness that does not
 * define its own gets a frozen zero — every repeat then falls inside the
 * window, which is the shape the BF10 harness in tools/host_sd_test.py asserts
 * against (one verbatim line, nothing after it). */
int64_t esp_timer_get_time(void);
__attribute__((weak)) int64_t esp_timer_get_time(void) { return 0; }

/* The padded name is the key: exactly two rows per task at most, one per bucket. */
static orb_sd_dma_fall_row_t *orb_sd_dma_fall_find(const char *key, int bucket)
{
    for (uint32_t i = 0; i < s_fall_rows_n; i++)
        if (s_fall_rows[i].bucket == (uint8_t)bucket &&
            memcmp(s_fall_rows[i].name, key, ORB_SD_DMA_TASK_MAX) == 0)
            return &s_fall_rows[i];
    return NULL;
}

static void orb_sd_dma_fall_summarize(orb_sd_dma_fall_ev_t *ev,
                                      const orb_sd_dma_fall_row_t *r,
                                      uint32_t more, uint32_t elapsed)
{
    ev->action  = ORB_SD_DMA_FALL_SUMMARIZE;
    ev->more    = more;
    ev->elapsed = elapsed;
    ev->bucket  = r->bucket;
}
/* A leaving row's counts fold into the reported totals — every fall stays in
 * s_falls (the caller bumped it before this path existed), and these keep the
 * readout honest about what the per-source detail holds. Called before the row
 * is reused, so the fall being noted folds in with its row's own counts. */
static void orb_sd_dma_fall_fold(orb_sd_dma_fall_row_t *r)
{
    const int b = r->bucket;
    s_fold_total[b] += r->total;
    if (!r->verbatim_shown)
        s_fold_unshown[b] += r->total;            /* nothing ever named them */
    else if (r->summarized && r->saturated)
        s_fold_lost[b] += r->pending;             /* detail stopped fitting */
    else if (r->summarized)
        s_fold_owed[b] += r->pending;             /* owed a line, by a window's margin */
    else
        s_fold_unshown[b] += r->pending;          /* window open at eviction: never printed */
}

/* The coalescer's decision for one fall: which line (if any) this occurrence
 * earns, written into ev. now_us is the caller's clock, so the whole rule is
 * testable without one. */
static void orb_sd_dma_fall_core(const char *task, uint32_t size, int64_t now_us,
                                 orb_sd_dma_fall_ev_t *ev)
{
    memset(ev, 0, sizeof *ev);
    ev->action = ORB_SD_DMA_FALL_SWALLOW;   /* the enum's 0 is LOG: name it explicitly */
    ev->size   = size;

    char key[ORB_SD_DMA_TASK_MAX];
    memset(key, 0, sizeof key);
    if (task) {
        size_t n = 0;
        while (n < ORB_SD_DMA_TASK_MAX && task[n]) n++;
        memcpy(key, task, n);
    }
    const int bucket = orb_sd_dma_fall_bucket(size);
    int was_saturated = 0;                 /* this fall's own cap crossing is carried, not lost */

    orb_sd_dma_fall_row_t *r = orb_sd_dma_fall_find(key, bucket);
    if (!r) {
        if (s_fall_rows_n < ORB_SD_DMA_FALL_SOURCES) {
            r = &s_fall_rows[s_fall_rows_n++];
        } else {
            r = &s_fall_rows[s_fall_evict];
            s_fall_evict = (s_fall_evict + 1) % ORB_SD_DMA_FALL_SOURCES;
            orb_sd_dma_fall_fold(r);
        }
        memset(r, 0, sizeof *r);
        memcpy(r->name, key, sizeof key);
        r->bucket = (uint8_t)bucket;
    }
    memcpy(ev->name, r->name, ORB_SD_DMA_TASK_MAX);
    ev->name[ORB_SD_DMA_TASK_MAX] = '\0';
    ev->bucket = r->bucket;

    was_saturated = r->saturated;
    if (!r->saturated) {
        r->total += 1u;
        if (r->total >= 10000u) {                /* counts saturate; the row prints 9999+ */
            r->total     = 10000u;
            r->saturated = 1;
        }
    }

    int64_t since_last = now_us - r->last_emitted_us;
    if (since_last < 0) {                      /* defensive: a clock that jumped back */
        r->last_emitted_us = now_us;
        since_last = 0;
    }

    if (!r->verbatim_shown) {
        r->verbatim_shown  = 1;
        r->pending         = 0;               /* the verbatim line carries this fall */
        r->last_emitted_us = now_us;
        ev->action = ORB_SD_DMA_FALL_LOG;
        return;
    }
    if (r->saturated) {
        /* A row that has reached the count cap has one summary left in it; a
         * row that already printed that 9999+ line folds everything after it:
         * a source shouting 9999+ shouts it once per eviction, not per fall. */
        if (!r->summarized) {
            r->summarized      = 1;
            r->pending         = 0;      /* the 9999+ line stands for every fall to date */
            r->last_emitted_us = now_us;
            orb_sd_dma_fall_summarize(ev, r, 10000u, (uint32_t)(since_last / 1000000));
        } else if (was_saturated) {
            s_fold_lost[r->bucket] += 1u;   /* only falls past the row's cap are lost */
        }
        return;
    }
    r->pending += 1u;
    if (since_last >= (int64_t)ORB_SD_DMA_FALL_WINDOW_US) {
        r->summarized      = 1;
        r->last_emitted_us = now_us;
        orb_sd_dma_fall_summarize(ev, r, r->pending, (uint32_t)(since_last / 1000000));
        r->pending = 0;
    }
}

/* The one entry the fall paths call and the host suite compiles: the
 * coalescer's decision for one fall, formatted into line (NULL to decide
 * without printing) as exactly the two shapes the log has ever had. An empty
 * line on return means this occurrence earned nothing: the caller writes it
 * out only when the line is non-empty. */
void orb_sd_dma_fall_note(const char *task, uint32_t size, int64_t now_us,
                          char *line, size_t cap)
{
    orb_sd_dma_fall_ev_t ev;
    orb_sd_dma_fall_core(task, size, now_us, &ev);
    if (line && cap) line[0] = '\0';
    if (!line || !cap || ev.action == ORB_SD_DMA_FALL_SWALLOW) return;
    if (ev.action == ORB_SD_DMA_FALL_LOG) {
        snprintf(line, cap, "%u B from \"%s\" fell through (%s)", (unsigned)ev.size,
                 ev.name[0] ? ev.name : "?", orb_sd_dma_fall_reason(ev.bucket));
        return;
    }
    char more[8];
    if (ev.more >= 10000u) snprintf(more, sizeof more, "9999+");
    else snprintf(more, sizeof more, "%u", (unsigned)ev.more);
    snprintf(line, cap, "fell through: %s more from \"%s\" (%s) in %us",
             more, ev.name[0] ? ev.name : "?", orb_sd_dma_fall_reason(ev.bucket),
             (unsigned)ev.elapsed);
}
/* v1.9.16c F1 (bench C5): a fall line is a log line, and a log line costs its caller about
 * 2 KB of stack: this frame's line, the coalescer's event, then ESP_LOGW through the log ring's
 * vprintf (orb_log.c: a 192 B line and a vsnprintf) and on into the console's own vprintf. The
 * Wi-Fi driver's dynamic TX buffers are internal-DMA asks made on lwIP's tcpip task ("tiT",
 * CONFIG_LWIP_TCPIP_TASK_STACK_SIZE, 3072 B), deep in tcp_output -> etharp -> the driver's
 * transmit; when the arena was busy they fell through, and the 60 s summary line came due on that
 * task: "fell through: 154 more from "tiT"", then "A stack overflow in task tiT". A caller with
 * less than this much stack left between its stack pointer and its stack's end never reaches the
 * coalescer: the fall is counted as unshown, exactly as a cache-off one is, and the door's
 * `# sd:` line still carries it. */
#define ORB_SD_DMA_FALL_LOG_STACK 3072

static int orb_sd_dma_fall_room(uint32_t stack_left)
{
    return stack_left >= (uint32_t)ORB_SD_DMA_FALL_LOG_STACK;
}
/* orb_sd_dma fall coalescer end */

/* The coalescer's readout, same one caller as orb_sd_dma_stats. Read under the
 * arena's own mutex: the rows move only on the fall paths, which hold it too.
 * `owed` is the honest backlog: falls a line has not carried yet, live or
 * folded. `lost` is the detail a saturating counter could no longer name — the
 * falls themselves stay in s_falls, only the per-source shape went. */
void orb_sd_dma_fall_stats(orb_sd_dma_fall_stats_t *st,
                           orb_sd_dma_fall_row_out_t *rows, uint32_t cap)
{
    memset(st, 0, sizeof *st);
    if (rows) memset(rows, 0, cap * sizeof rows[0]);
    portENTER_CRITICAL_SAFE(&s_mux);
    st->logged  = s_logged;
    st->unshown = s_unshown;
    st->live    = s_fall_rows_n;
    uint32_t owed = 0, pend = 0;
    for (int b = 0; b < 2; b++) {
        st->live_total[b]   = 0;
        st->live_pending[b] = 0;
    }
    for (uint32_t i = 0; i < s_fall_rows_n; i++) {
        st->live_total[s_fall_rows[i].bucket]   += s_fall_rows[i].total;
        st->live_pending[s_fall_rows[i].bucket] += s_fall_rows[i].pending;
    }
    for (int b = 0; b < 2; b++) {
        st->folded += s_fold_total[b];
        owed += s_fold_owed[b] + s_fold_unshown[b];
        pend += s_fold_lost[b];
    }
    st->owed = owed;
    st->lost = pend;
    /* Live rows first, in table order; folded buckets then take the caller's
     * remaining slots, so a short table never hides the noisy live sources. */
    uint32_t n = 0;
    if (rows) {
        for (uint32_t i = 0; i < s_fall_rows_n && n < cap; i++) {
            const orb_sd_dma_fall_row_t *r = &s_fall_rows[i];
            memcpy(rows[n].name, r->name, ORB_SD_DMA_TASK_MAX);
            rows[n].name[ORB_SD_DMA_TASK_MAX] = '\0';
            rows[n].bucket  = r->bucket;
            rows[n].total   = r->total;
            rows[n].pending = r->pending;
            n++;
        }
        for (int b = 0; b < 2 && n < cap; b++)          /* the two buckets' folds */
            if (s_fold_total[b]) {
                rows[n].name[0] = '\0';
                rows[n].bucket  = (uint8_t)b;
                rows[n].total   = s_fold_total[b];
                rows[n].pending = s_fold_owed[b] + s_fold_unshown[b];
                n++;
            }
    }
    st->rows_shown = n;
    portEXIT_CRITICAL_SAFE(&s_mux);
}

/* The whole `# sd:` readout as one rendering, for the log door: a `# ` line per
 * fall line the coalesced log has earned — the ledger header, then a row per
 * live source and per folded bucket — into `out`, which the caller owns.
 * Returns 0 with nothing written while no fall has been counted (the door
 * shows nothing on a quiet card) or when the buffer cannot hold the whole
 * readout (a half line on the door would read like a lost fall; the log
 * itself has it whole, this line is the summary of it). Falls counted while
 * the flash cache was off are inside the `cache-off` number, never inside
 * `shown`: they could not print. Declared extern at the door's call site, not
 * in the header, and referenced weakly there: the door lifts into host
 * harnesses that never link the SD module, and an absent seam simply means no
 * `# sd:` line — the same shape the harnesses saw before §8. */
int orb_sd_dma_fall_line(char *out, int cap)
{
    orb_sd_dma_fall_stats_t st;
    orb_sd_dma_fall_row_out_t rows[ORB_SD_DMA_FALL_SOURCES + ORB_SD_DMA_FALL_BUCKETS];
    orb_sd_dma_fall_stats(&st, rows, ORB_SD_DMA_FALL_SOURCES + ORB_SD_DMA_FALL_BUCKETS);
    uint32_t f_free, f_min, f_falls;
    orb_sd_dma_stats(&f_free, &f_min, &f_falls);
    if (!f_falls) return 0;
    int n = snprintf(out, (size_t)cap,
                     "# sd: dma_falls %u shown %u owed %u lost %u folded %u cache-off %u\n",
                     (unsigned)f_falls, (unsigned)st.logged, (unsigned)st.owed,
                     (unsigned)st.lost, (unsigned)st.folded, (unsigned)st.unshown);
    if (n <= 0 || n >= cap) { out[0] = '\0'; return 0; }
    int o = n;
    for (uint32_t i = 0; i < st.rows_shown; i++) {
        n = snprintf(out + o, (size_t)(cap - o), "# sd:   %s %-12s %u fell %u unlogged\n",
                     rows[i].name[0] ? rows[i].name : "(folded)",
                     rows[i].bucket ? "(too big)" : "(arena busy)",
                     (unsigned)rows[i].total, (unsigned)rows[i].pending);
        if (n <= 0 || n >= cap - o) { out[0] = '\0'; return 0; }  /* whole readout or none */
        o += n;
    }
    return o;
}

/* An internal-DMA ask that came from task context: what §10 wants named in the
 * log whenever it ends up on the general heap anyway, with the task that will
 * pay that heap's fragmentation price — coalesced per source since v192 §8.
 * Cache-off callers are skipped and only counted: the log and pcTaskGetName
 * are not reachable with the flash cache disabled, and an allocation that runs
 * there is by definition not holding the card. They join s_unshown so the door
 * line can say exactly how much of dma_falls the log could not have shown. */
/* The bytes between this frame's stack pointer and the end of the running task's stack (the
 * stack grows down on the S3: pxTaskGetStackStart is its lowest address). 0 when either is
 * unknown, which reads as "no room" - a line never goes out on a guess. */
static uint32_t stack_left_here(void)
{
    const uint8_t *lo = pxTaskGetStackStart(NULL);
    const uint8_t *sp = (const uint8_t *)esp_cpu_get_sp();
    return (lo && sp > lo) ? (uint32_t)(sp - lo) : 0u;
}

static void IRAM_ATTR fell_through(size_t size, bool too_big)
{
    (void)too_big;   /* the coalescer derives the bucket from the size itself */
    if (!spi_flash_cache_enabled()) { s_unshown++; return; }
    if (!orb_sd_dma_fall_room(stack_left_here())) { s_unshown++; return; }   /* F1: tiT's 3 KB */
    const TaskHandle_t me = xTaskGetCurrentTaskHandle();
    const char *tn = me ? pcTaskGetName(me) : NULL;
    char line[96];
    orb_sd_dma_fall_note(tn, (uint32_t)size, esp_timer_get_time(), line, sizeof line);
    if (line[0]) { s_logged++; ESP_LOGW("sd_dma", "%s", line); }
}

/* A card-shaped ask past the arena's bound: it went to the real heap without
 * asking, which is exactly the fall the fix line exists to tell apart. Counted
 * with the rest so dma_falls says "asks the arena did not hold", full stop. */
static inline IRAM_ATTR void too_big_fall(size_t total, uint32_t caps)
{
    if (s_heap && total > ORB_SD_DMA_MAX_ASK && (caps & MALLOC_CAP_DMA) &&
        !(caps & MALLOC_CAP_SPIRAM) && !xPortInIsrContext()) {
        s_falls++;
        fell_through(total, true);
    }
}

static IRAM_ATTR void *arena_alloc(size_t alignment, size_t size)
{
    portENTER_CRITICAL_SAFE(&s_mux);
    void *p = alignment > 4 ? multi_heap_aligned_alloc(s_heap, size, alignment)
                            : multi_heap_malloc(s_heap, size);
    portEXIT_CRITICAL_SAFE(&s_mux);
    if (!p) { s_falls++; fell_through(size, false); }
    return p;
}

static IRAM_ATTR void arena_free(void *p)
{
    portENTER_CRITICAL_SAFE(&s_mux);
    multi_heap_free(s_heap, p);
    portEXIT_CRITICAL_SAFE(&s_mux);
}

void *__real_heap_caps_malloc(size_t size, uint32_t caps);
void *__real_heap_caps_calloc(size_t n, size_t size, uint32_t caps);
void *__real_heap_caps_aligned_calloc(size_t alignment, size_t n, size_t size, uint32_t caps);
void *__real_heap_caps_realloc(void *ptr, size_t size, uint32_t caps);
void *__real_heap_caps_realloc_default(void *ptr, size_t size);
size_t __real_heap_caps_get_allocated_size(void *ptr);

IRAM_ATTR void *__wrap_heap_caps_malloc(size_t size, uint32_t caps)
{
    if (for_arena(size, caps)) {
        void *p = arena_alloc(4, size);
        if (p) return p;
    } else too_big_fall(size, caps);
    return __real_heap_caps_malloc(size, caps);
}

IRAM_ATTR void *__wrap_heap_caps_aligned_alloc(size_t alignment, size_t size, uint32_t caps)
{
    if (for_arena(size, caps)) {
        void *p = arena_alloc(alignment, size);
        if (p) return p;
    } else too_big_fall(size, caps);
    return __real_heap_caps_aligned_alloc(alignment, size, caps);
}

IRAM_ATTR void *__wrap_heap_caps_calloc(size_t n, size_t size, uint32_t caps)
{
    if (n && size <= ORB_SD_DMA_MAX_ASK / n && for_arena(n * size, caps)) {
        void *p = arena_alloc(4, n * size);
        if (p) { memset(p, 0, n * size); return p; }
    } else too_big_fall(n * size, caps);
    return __real_heap_caps_calloc(n, size, caps);
}

IRAM_ATTR void *__wrap_heap_caps_aligned_calloc(size_t alignment, size_t n, size_t size,
                                                uint32_t caps)
{
    if (n && size <= ORB_SD_DMA_MAX_ASK / n && for_arena(n * size, caps)) {
        void *p = arena_alloc(alignment, n * size);
        if (p) { memset(p, 0, n * size); return p; }
    } else too_big_fall(n * size, caps);
    return __real_heap_caps_aligned_calloc(alignment, n, size, caps);
}

IRAM_ATTR void __wrap_heap_caps_free(void *ptr)
{
    if (in_arena(ptr)) { arena_free(ptr); return; }
    __real_heap_caps_free(ptr);
}

IRAM_ATTR size_t __wrap_heap_caps_get_allocated_size(void *ptr)
{
    if (in_arena(ptr)) return multi_heap_get_allocated_size(s_heap, ptr);
    return __real_heap_caps_get_allocated_size(ptr);
}

/* Nothing in the SD stack reallocates its DMA buffers, but a block from the arena
 * must never reach the real heap's realloc, which would look for it in a heap it is
 * not in. Moved out to the real heap instead: a realloc is somebody keeping it. */
static IRAM_ATTR void *arena_realloc(void *ptr, size_t size, uint32_t caps)
{
    if (!size) { arena_free(ptr); return NULL; }
    void *n = __real_heap_caps_malloc(size, caps);
    if (!n) return NULL;
    const size_t had = multi_heap_get_allocated_size(s_heap, ptr);
    memcpy(n, ptr, had < size ? had : size);
    arena_free(ptr);
    return n;
}

IRAM_ATTR void *__wrap_heap_caps_realloc(void *ptr, size_t size, uint32_t caps)
{
    if (in_arena(ptr)) return arena_realloc(ptr, size, caps);
    return __real_heap_caps_realloc(ptr, size, caps);
}

IRAM_ATTR void *__wrap_heap_caps_realloc_default(void *ptr, size_t size)
{
    if (in_arena(ptr)) return arena_realloc(ptr, size, MALLOC_CAP_DEFAULT);
    return __real_heap_caps_realloc_default(ptr, size);
}
