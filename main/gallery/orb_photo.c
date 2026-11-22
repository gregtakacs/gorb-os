/* orb_photo.c — the conversion engine, the cache writer, and the bench (gal1-design §5-§9).
 *
 * Lifted from G0's card_bench op=jpeg bench and generalised: the crop is saved and in
 * source space, orientation is composed EXIF x rot before the decoder opens, and the
 * (b)/(c) writers follow design §4.3 and §4.4. G0's five targets became three: the bench's
 * raw and plane arms were how G0 measured, and the engine's disc output IS the plane.
 *
 * Locking (design §10.2): the SD lock is taken once per cache piece, inside the writer's
 * read and write helpers, and released before those functions return; every yield comes
 * after a release, so a press is answered between pieces. A host test builds this file
 * verbatim under ORB_PHOTO_HOST_TEST, where the seams below answer to the fixture.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "orb_photo.h"

#include "orb_disc.h"            /* gal2 §4.5: a read plane expands in place */
#include "orb_photo_tree.h"      /* §71 ruling 2: the engine's own two folders, by their one name */

/* Whether the encoder's own allocations keep their internal preference: G0's encmem=int
 * knob, and the one thing the wrap pair below reads. Both worlds define it. */
bool s_jpeg_internal;

#ifdef ORB_PHOTO_HOST_TEST

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include "orb_files.h"
#include "orb_sd.h"

/* The fixture's world. orb_sd, orb_files, the clock, the yield and both JPEG libraries
 * answer to the structures below; tools/host_photo_test.py drives them through the
 * fixture driver, which externs them by name. */
int orb_fx_locked, orb_fx_locks, orb_fx_unlocks;
int orb_fx_mounted = 1, orb_fx_usb = 0;                   /* the fake card's gates (gal2 §4) */
int orb_fx_pl_ab_slot = -1, orb_fx_pl_ab_after = 0;       /* abandon-after-k-releases hook */
int orb_fx_locked_in_decode;           /* a decode block ran with the card lock held */
unsigned long long orb_fx_clock_us;
unsigned long long orb_fx_page_us;                    /* the lease's clock (gal8-1, ruling 28) */
unsigned long long orb_fx_page_waits;                 /* 20 ms steps the worker waited */
int orb_fx_page_keep;                        /* nonzero: the page renews, the lease never lapses */
unsigned long long orb_fx_page_stop;   /* with keep: the page lets go after this many steps */
int orb_fx_lock_live;              /* card pieces taken while the page's lease was live */
int orb_fx_yields, orb_fx_blocks, orb_fx_blocks_since_yield, orb_fx_yield_viol;
int orb_fx_dec_calls;                  /* jd_prepare entries */
int orb_fx_enc_opens, orb_fx_enc_blocks, orb_fx_enc_bs_seen, fx_enc_err_forced;
int fx_last_w, fx_last_h, fx_last_q;   /* the config the fake encoder last opened with */
unsigned fx_enc_fill = 0x5A;
long orb_fx_enc_size;                  /* the blob size the fake reports; <0 = derive */
int orb_fx_mem_limit = -1;             /* alloc cap in bytes; <0 = no cap */
long orb_fx_mem_now;
int orb_fx_fail_prepare;               /* nonzero: jd_prepare refuses with this code */
int orb_fx_fail_code;                  /* nonzero: decomp refuses with this code */
int orb_fx_fail_block;                 /* decomp refuses at this block count, 0 = never */
int orb_fx_seen_block;
int orb_fx_overflow_left;              /* overflow N: the next N encodes report no space */
int orb_fx_tile_lends, orb_fx_tile_returns;
int orb_fx_tile_on = 1;
int orb_fx_sx0, orb_fx_sy0, orb_fx_side, orb_fx_nrow;   /* the band, as the engine left it */

static void fx_yield(void)
{
    orb_fx_yields++;
    if (orb_fx_blocks_since_yield > 64) orb_fx_yield_viol++;   /* starvation, not cadence */
    orb_fx_blocks_since_yield = 0;
    orb_fx_clock_us += 30000;          /* the fake clock jumps past the budget, as slow
                                        * reads would: the engine yields whenever it may */
}

static void fx_check_locked(void)
{
    if (orb_fx_locked) orb_fx_locked_in_decode++;
}

static void fx_check_yield_gap(void)
{
    orb_fx_blocks_since_yield++;
}

bool orb_sd_mounted(void) { return orb_fx_mounted != 0; }
bool orb_sd_usb_owned(void) { return orb_fx_usb != 0; }
/* The cross-hold write declaration (ruling 2026-11-18), faked as always-open: the engine
 * under test does not own the lock-out decision (the lifted orb_sd.c suite in
 * tools/host_card_writes_test.py checks that one); the worker's writers only need the
 * call to exist and to answer yes, so every existing row keeps its exact old behaviour.
 * The counter lets a fixture that cares witness the pair balance from the outside. */
int orb_fx_writes_open;
bool orb_sd_write_begin(void) { orb_fx_writes_open++; return true; }
void orb_sd_write_end(void) { if (orb_fx_writes_open > 0) orb_fx_writes_open--; }
int orb_sd_writes_open(void) { return orb_fx_writes_open; }
void orb_sd_lock(void)
{
    orb_fx_locked = 1; orb_fx_locks++;
    if (orb_photo_page_live()) orb_fx_lock_live++;   /* the wait came inside a piece (ruling 28) */
}
void orb_sd_unlock(void)
{
    orb_fx_locked = 0; orb_fx_unlocks++;
    if (orb_fx_pl_ab_slot >= 0 && --orb_fx_pl_ab_after <= 0) {   /* the caller walks away
                                                                  * between two pieces */
        const int s = orb_fx_pl_ab_slot;
        orb_fx_pl_ab_slot = -1;
        orb_photo_plane_abandon(s);
    }
}

static unsigned long long fx_clock(void) { return orb_fx_clock_us += 1000; }
static void pb_conv_take(void) {}
static void pb_conv_give(void) {}  /* ~1 ms a call: one 16x16 block of a real photo's decode */

/* A hush, as the suite drives it (gal3 design §4): pb_in stops at its next piece. orb_fx_hush
 * is the state the suite sets by hand before a conversion; orb_fx_hush_at raises it on its own
 * once the card has been held that many times, which is how the suite proves the stop comes
 * within one piece of the word rather than at the end of the decode. */
int orb_fx_hush, orb_fx_hush_at;
static bool pb_hushed(void)
{
    if (orb_fx_hush_at > 0 && orb_fx_locks >= orb_fx_hush_at) orb_fx_hush = 1;
    return orb_fx_hush != 0;
}

/* A mirror of orb_sd_name_ok()'s rule, for the fixture build only: the shipped engine
 * calls the OS one, and the suite already pins fmt's copy of the text against orb_sd.c. */
bool orb_sd_name_ok(const char *name)
{
    size_t n = 0;
    for (const char *p = name; *p; p++, n++) {
        if (n >= 55) return false;
        char c = *p;
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
              c == '.' || c == '-' || c == '_')) return false;
    }
    return n > 0;
}

void *__wrap_jpeg_calloc_inner(size_t size) { return calloc(1, size); }
void *__wrap_jpeg_calloc_align_inner(size_t size, int aligned)
{
    void *p = aligned_alloc((size_t)aligned < 16 ? 16 : (size_t)aligned,
                            (size + 15) & ~(size_t)15);
    if (p) memset(p, 0, size);
    return p;
}

static uint8_t fx_tile_buf[65536];
void *display_tile_lend(size_t *out_bytes)
{
    orb_fx_tile_lends++;
    if (!orb_fx_tile_on) return NULL;
    *out_bytes = sizeof fx_tile_buf;
    return fx_tile_buf;
}
void display_tile_return(void *tile)
{
    if (tile == fx_tile_buf) orb_fx_tile_returns++;
}
uint32_t display_frames(void) { return (uint32_t)(orb_fx_clock_us / 33333); }

#define PB_PSRAM_FREE() (4 * 1024 * 1024)
#define PB_PSRAM_LARGEST() (3 * 1024 * 1024)
#define PB_INTERNAL_FREE() (128 * 1024)
#define PB_INTERNAL_LARGEST() (64 * 1024)
#define PB_INTERNAL_MIN() (96 * 1024)
#define PB_FRAMES() display_frames()

/* The same join orb_files_path() does on the device, hung under $FX_ROOT. */
bool orb_files_path(const orb_file_src_t *src, const char *name, char *out, size_t cap)
{
    if (!orb_sd_name_ok(name)) return false;
    char full[ORB_FILES_DIR_MAX + ORB_FILES_MAX_NAME + 16];
    int n = snprintf(full, sizeof full, "%s/%s%s", src->dir, name, src->ext);
    if (n < 0 || (size_t)n >= sizeof full) return false;
    const char *root = getenv("FX_ROOT");
    if (!root) root = "";
    if (snprintf(out, cap, "%s%s", root, full) >= (int)cap) return false;
    return true;
}

#else  /* ------------------------------------------------------------ the device's world */

#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include "esp_attr.h"
#include "esp_jpeg_enc.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "esp_heap_caps.h"
#include "rom/tjpgd.h"

#include "orb_app.h"            /* §71.1: the first photo app at boot, the app on the glass */
#include "orb_svc.h"            /* CAP_PHOTOS, orb_svc_grants: the uncounted permission mask */
#include "display.h"
#include "orb_files.h"
#include "orb_sd.h"

static const char *TAG = "gaphoto";     /* the task's own name, so the log line and the
                                        * kernel's list of tasks say the same thing */

/* esp_new_jpeg asks for its working memory "internal first" (jpeg_calloc_inner: ~8 KB,
 * the cliff this board lives on). Wrapped at link time (main/CMakeLists.txt) so it is
 * PSRAM's, unless the bench asks for the library's own choice (encmem=int) to compare.
 * The G0 pair, moved verbatim with the module that owns the library (design §9). */
void *__real_jpeg_calloc_inner(size_t size);
void *__real_jpeg_calloc_align_inner(size_t size, int aligned);
void *__wrap_jpeg_calloc_inner(size_t size)
{
    if (s_jpeg_internal) return __real_jpeg_calloc_inner(size);
    return heap_caps_calloc(1, size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
}
void *__wrap_jpeg_calloc_align_inner(size_t size, int aligned)
{
    if (s_jpeg_internal) return __real_jpeg_calloc_align_inner(size, aligned);
    return heap_caps_aligned_calloc((size_t)aligned, 1, size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
}

#define PB_PSRAM_FREE() heap_caps_get_free_size(MALLOC_CAP_SPIRAM)
#define PB_PSRAM_LARGEST() heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM)
#define PB_INTERNAL_FREE() heap_caps_get_free_size(MALLOC_CAP_INTERNAL)
#define PB_INTERNAL_LARGEST() heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL)
#define PB_INTERNAL_MIN() heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL)
#define PB_FRAMES() display_frames()

static unsigned long long fx_clock(void) { return (unsigned long long)esp_timer_get_time(); }
static void fx_yield(void) { vTaskDelay(1); }

/* One conversion at a time, whoever asks: the worker's pass and the bench door each hold
 * ~1 MB of PSRAM and an encoder, and two at once is a budget nobody planned (design §7).
 * The mutex is made on first use, so the door works with or without the worker started. */
static SemaphoreHandle_t pb_conv_m;
static StaticSemaphore_t pb_conv_buf;
static portMUX_TYPE pb_conv_mux = portMUX_INITIALIZER_UNLOCKED;
static void pb_conv_take(void)
{
    taskENTER_CRITICAL(&pb_conv_mux);
    if (pb_conv_m == NULL) pb_conv_m = xSemaphoreCreateMutexStatic(&pb_conv_buf);
    taskEXIT_CRITICAL(&pb_conv_mux);
    xSemaphoreTake(pb_conv_m, portMAX_DELAY);
}
static void pb_conv_give(void) { xSemaphoreGive(pb_conv_m); }

/* The reader's abort, read without the index mutex: one aligned volatile bool, written only
 * under gal_ix_m by a pass that starts a hushed conversion and by orb_photo_quiesce, and read
 * by nothing but pb_hushed(). pb_in may not take the mutex per piece — G2 may call
 * orb_photo_rows() from the LVGL task while holding it — so this one flag is the whole of what
 * the reader is allowed to look at, and a hush costs it one aligned load per 32 KB (design §4). */
static volatile bool gal_conv_abort;
static bool pb_hushed(void) { return gal_conv_abort; }

#endif

#ifdef ORB_PHOTO_HOST_TEST
/* ---- the fixture's JPEG libraries. The engine's seams are jd_prepare/jd_decomp and
 * jpeg_enc_*; under the fixture those names answer here, from the source file's "FX"
 * first line: "FX <w> <h>" describes the frame the fake decodes, raw and in raster
 * order, with the closed-form pattern the python reference repeats. */
typedef enum { JDR_OK = 0, JDR_INTR = 1, JDR_INP = 2, JDR_MEM1 = 3, JDR_MEM2 = 4,
               JDR_PAR = 5, JDR_FMT1 = 6, JDR_FMT2 = 7, JDR_FMT3 = 8 } JRESULT;
typedef unsigned int UINT;
typedef unsigned char BYTE;
typedef struct JDEC { void *device; unsigned int width, height; } JDEC;
typedef struct { int left, top, right, bottom; } JRECT;
#define JD_WBREAD 37
#define JD_DECOMP 38

typedef struct {
    int fd;                  /* the engine's own descriptor: the fixture reads real files */
    int w, h;                /* the true frame, from the file's "FX" first line */
    int x, y;                /* the next block's corner, raster order */
} jdstate;
static jdstate fx_state;
static UINT (*fx_in_func)(JDEC *, BYTE *, UINT);

JRESULT jd_prepare(JDEC *jd, UINT (*in)(JDEC *, BYTE *, UINT), void *pool, UINT wsz,
                   void *dev);
JRESULT jd_decomp(JDEC *jd, UINT (*out)(JDEC *, void *, JRECT *), BYTE scale);

JRESULT jd_prepare(JDEC *jd, UINT (*in)(JDEC *, BYTE *, UINT), void *pool, UINT wsz,
                   void *dev)
{
    (void)pool; (void)wsz;
    orb_fx_dec_calls++;
    if (orb_fx_fail_prepare) return (JRESULT)orb_fx_fail_prepare;
    jdstate *s = &fx_state;
    unsigned char ln[128];
    int fd = *(int *)dev;              /* pb_t's first field: the engine's own descriptor */
    off_t back = lseek(fd, 0, SEEK_SET);
    ssize_t n = read(fd, ln, sizeof ln - 1);
    lseek(fd, back, SEEK_SET);
    if (n <= 0) return JDR_FMT1;
    const char *fx = NULL;             /* the header is binary: mem, not str, searching */
    for (ssize_t i = 0; !fx && i + 2 < n; i++)
        if (ln[i] == 'F' && ln[i + 1] == 'X' && ln[i + 2] == ' ') fx = (const char *)ln + i;
    int fw = 0, fh = 0;
    if (!fx || !((const char *)ln + n - fx >= 4) ||
        sscanf((const char *)fx + 3, "%d %d", &fw, &fh) != 2 || fw < 16 || fh < 16)
        return JDR_FMT1;
    s->w = fw; s->h = fh;
    s->x = s->y = 0;
    s->fd = fd;
    jd->device = dev;
    jd->width = (unsigned)s->w;
    jd->height = (unsigned)s->h;
    fx_in_func = in;
    return JDR_OK;
}

/* the fixture's pattern, in closed form for the python side too (host_photo_test.py) */
static void fx_pixel(int x, int y, BYTE *p)   /* the driver's ramp, byte for byte */
{
    p[0] = (uint8_t)((x * 5 + y) & 0xFF);
    p[1] = (uint8_t)((x + y * 3) & 0xFF);
    p[2] = (uint8_t)((x * y + x) & 0xFF);
}

JRESULT jd_decomp(JDEC *jd, UINT (*out)(JDEC *, void *, JRECT *), BYTE scale)
{
    jdstate *s = &fx_state;
    const int ss = 16 >> scale;                      /* the MCU a tjpgd scale hands out */
    const int dw = s->w >> scale, dh = s->h >> scale; /* decoded coordinates, as tjpgd's */
    if (orb_fx_fail_block > dw * dh / ss / ss) orb_fx_seen_block = orb_fx_fail_block - 1;
    BYTE *block = malloc((size_t)ss * ss * 3);
    if (!block) return JDR_MEM2;
    for (s->y = 0; s->y < dh; s->y += ss) {
        if (fx_in_func) (void)fx_in_func(jd, NULL, 512);   /* the stream's row worth of scan */
        for (s->x = 0; s->x < dw; s->x += ss) {
            int rw = dw - s->x < ss ? dw - s->x : ss;
            int rh = dh - s->y < ss ? dh - s->y : ss;
            for (int r = 0; r < rh; r++)
                for (int c = 0; c < rw; c++)
                    fx_pixel(s->x + c, s->y + r, block + ((size_t)r * rw + c) * 3);
            JRECT rect = { s->x, s->y, s->x + rw - 1, s->y + rh - 1 };
            if (orb_fx_fail_block && orb_fx_seen_block >= orb_fx_fail_block) {
                free(block);
                return (JRESULT)(orb_fx_fail_code ? orb_fx_fail_code : JDR_INP);
            }
            orb_fx_seen_block++;
            orb_fx_blocks++;
            if (!out(jd, block, &rect)) { free(block); return JDR_INTR; }
            fx_check_locked();
            fx_check_yield_gap();
        }
    }
    free(block);
    /* tjpgd reads ahead in whole buffers, so the last refill of a real file comes back short
     * or empty at the end of the file: the fixture does the same, to the end of the file. */
    if (fx_in_func) while (fx_in_func(jd, NULL, 4096) == 4096) {}
    return JDR_OK;
}

/* ---- the fixture's esp_new_jpeg: a blob of fx_fill bytes, a forced error, and the
 * block size the real one answers at this config (width * 16 * 3). */
typedef enum { JPEG_ERR_OK = 0, JPEG_ERR_FAIL = -1, JPEG_ERR_NO_MEM = -2,
               JPEG_ERR_INVALID_PARAM = -4 } jpeg_error_t;
typedef enum { JPEG_SUBSAMPLE_420 = 0, JPEG_SUBSAMPLE_422 = 1, JPEG_SUBSAMPLE_444 = 2
} jpeg_subsampling_t;
typedef void *jpeg_enc_handle_t;
#define JPEG_PIXEL_FORMAT_RGB888 0x33424752

typedef struct {
    int width, height;
    int src_type;
    jpeg_subsampling_t subsampling;
    unsigned char quality;
} jpeg_enc_config_t;

static int fx_enc_left;                /* blocks the open frame still wants */
jpeg_error_t jpeg_enc_open(jpeg_enc_config_t *cfg, jpeg_enc_handle_t *h)
{
    orb_fx_enc_opens++;
    fx_enc_left = (cfg->height + 15) / 16;
    if (fx_enc_err_forced == -100) return JPEG_ERR_NO_MEM;
    fx_last_w = cfg->width; fx_last_h = cfg->height; fx_last_q = cfg->quality;
    *h = (void *)cfg;
    return JPEG_ERR_OK;
}

jpeg_error_t jpeg_enc_process_with_block(jpeg_enc_handle_t h, const uint8_t *in_buf,
                                         int inbuf_size, uint8_t *out_buf, int outbuf_size,
                                         int *out_size)
{
    (void)h; (void)in_buf;
    orb_fx_enc_blocks++;
    orb_fx_enc_bs_seen = inbuf_size;
    if (fx_enc_err_forced) return (jpeg_error_t)fx_enc_err_forced;
    /* esp_new_jpeg's contract (esp_jpeg_enc.h): every block but the frame's last answers its
     * own size, a positive number; the last answers JPEG_ERR_OK with the image in out_buf;
     * a block past the frame's height is an error. */
    if (fx_enc_left <= 0) return JPEG_ERR_FAIL;
    if (--fx_enc_left > 0) { *out_size = 0; return (jpeg_error_t)inbuf_size; }
    if (orb_fx_enc_size > 0) {
        if ((int)orb_fx_enc_size > outbuf_size) {
            if (orb_fx_overflow_left > 0 && --orb_fx_overflow_left == 0) orb_fx_enc_size = -1;
            *out_size = outbuf_size;
            return JPEG_ERR_NO_MEM;
        }
        for (int i = 0; i < (int)orb_fx_enc_size; i++) out_buf[i] = (uint8_t)(fx_enc_fill + i);
        *out_size = (int)orb_fx_enc_size;
        return JPEG_ERR_OK;
    }
    int n = fx_last_w * fx_last_h / 8 + fx_last_q * 10 + 16;
    if (n > outbuf_size) return JPEG_ERR_NO_MEM;
    for (int i = 0; i < n; i++) out_buf[i] = (uint8_t)(fx_enc_fill + i);
    *out_size = n;
    return JPEG_ERR_OK;
}

int jpeg_enc_get_block_size(const jpeg_enc_handle_t h)
{ (void)h; return fx_last_w * 16 * 3; }
jpeg_error_t jpeg_enc_close(jpeg_enc_handle_t h) { (void)h; return JPEG_ERR_OK; }

#endif  /* ORB_PHOTO_HOST_TEST: the fixture's JPEG libraries end here */

/* ---- shared world: the numbers, the seams, the cache file table ---------------------- */

#define PB_TH   96                      /* (b)'s headerless thumbnail, §4's fixed size */
#define PB_JPG_CAP (256 * 1024)         /* (c)'s ceiling: §5.5's budget, §7's buffer */
#define PB_WS   4096                    /* tjpgd's pool: 3.1 KB for 4:2:0 at JD_SZBUF 512 */

#define PB_O_RDWR_ALL (O_WRONLY | O_CREAT | O_TRUNC)

#ifdef ORB_PHOTO_HOST_TEST
/* the host's PSRAM is plain malloc under the fixture's cap: the returned pointer carries
 * its size and the malloc base just below itself, so pb_free gives it all back honestly */
static void *pb_malloc(size_t n)
{
    void *base = malloc(n + 96);
    if (!base) return NULL;
    if (orb_fx_mem_limit >= 0 && orb_fx_mem_now + (long)n > orb_fx_mem_limit)
    {
        free(base);
        return NULL;
    }
    orb_fx_mem_now += (long)n;
    uintptr_t p = (((uintptr_t)base + 32 + 15) & ~(uintptr_t)15);
    *(void **)(p - 16) = base;
    *(size_t *)(p - 8) = n;
    return (void *)p;
}
static void pb_free(void *p)
{
    if (!p) return;
    void *base = *(void **)((char *)p - 16);
    orb_fx_mem_now -= (long)*(size_t *)((char *)p - 8);
    free(base);
}
#define PB_HEAP(spi, n) ((void)(spi), pb_malloc(n))
#define PB_HEAP_FREE(p) pb_free(p)
#define PB_ALLOC_16(n) pb_malloc(n)
#define PB_YIELD_DUE() ((int64_t)fx_clock() - pb_last_yield > 20000)
#define PB_YIELD() do { fx_yield(); pb_last_yield = (int64_t)fx_clock(); } while (0)
#else
/* Where a conversion's PSRAM comes from (Gold, 2026-11-20). Its working set is ~700 KB in
 * blocks up to 434 KB (the disc plane, the (c) buffer, the scan strips of a wide JPEG), and
 * with every app loaded the general heap is down to ~470 KB free whose largest block is
 * 180 KB, while the glass region beside it has 2 MB free in one piece: seven uploads sat
 * PENDING behind §7's gate for good. So a block of PB_BIG or more borrows from the glass
 * region first (free room only, never a reclaim: what is on the glass keeps everything it
 * holds), and the general heap is the fallback — and the small blocks stay in the general
 * heap, which is where every other task's small asks go. orb_glass_free frees either. */
#include "../gfx/orb_glass.h"
#define PB_BIG ((size_t)64 * 1024)
#define PB_GLASS_KEEP ((size_t)1024 * 1024)   /* owner, 2026-11-20: 1 MB stays for the glass */
static void *pb_dev_alloc(size_t n, size_t align)
{
    void *p = n >= PB_BIG ? orb_glass_borrow(n, align, PB_GLASS_KEEP) : NULL;
    if (p == NULL) p = heap_caps_aligned_alloc(align, n, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    return p;
}
#define PB_HEAP(spi, n) ((spi) ? pb_dev_alloc((n), 4) \
                               : heap_caps_malloc((n), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT))
#define PB_HEAP_FREE(p) orb_glass_free(p)
#define PB_ALLOC_16(n) pb_dev_alloc((n), 16)
#define PB_YIELD_DUE() ((int64_t)fx_clock() - pb_last_yield > 20000)
#define PB_YIELD() do { fx_yield(); pb_last_yield = (int64_t)fx_clock(); } while (0)
#endif

static int64_t pb_last_yield;           /* the seam both worlds time */

/* ---- the page's card lease (ruling 28, revised by the owner 2026-11-20) --------------
 * The page goes first and the gallery keeps running. The signal is one timestamp: every card
 * piece a page takes — a streamed chunk on a gallery route, an upload body chunk, one piece of
 * an app page — renews it, and the renewal stands for ORB_PHOTO_PAGE_LEASE_MS. The worker asks
 * the lease before every piece of card it takes, inside the four loops that hold the card for
 * a piece (gal_plane_read's payload, the heal's payload, the conversion reader pb_in and the
 * writer pb_write), and waits it out in steps of 20 ms. A piece already in hand finishes: the
 * page never waits for more than one 32 KB piece (ruling 15), and the worker never waits more
 * than ORB_PHOTO_PAGE_WAIT_MS for one piece, so a page that keeps renewing costs late photos,
 * never a stopped slideshow. Both halves of the wait are seams, so the host suite drives the
 * same code the device runs: the fake clock is the lease's clock and one step is one wait. */
#define ORB_PHOTO_PAGE_WAIT_STEP_MS 20
#define ORB_PHOTO_PAGE_WAIT_MS      2000

static volatile int64_t  gal_page_us = INT64_MIN / 2;  /* the last renewal: INT64_MIN/2 = none */
static volatile uint32_t gal_dbg_yield_ms;             /* ms spent yielding to the page, since boot */
static volatile uint32_t gal_dbg_yields_page;          /* waits that waited, since boot */

#ifdef ORB_PHOTO_HOST_TEST
static int64_t page_now(void) { return (int64_t)orb_fx_page_us; }
static void page_step(void)
{
    orb_fx_page_us += (unsigned long long)ORB_PHOTO_PAGE_WAIT_STEP_MS * 1000ull;
    orb_fx_page_waits++;
    /* The page lets go: the suite's way of saying its body finished streaming mid-wait. The
     * last chunk renews the lease as it lands and is not followed by another, so what follows
     * is the ordinary lapse — the worker waits ORB_PHOTO_PAGE_LEASE_MS out and takes its
     * piece. The order the two lines below is consumed once, on purpose. */
    if (orb_fx_page_stop != 0 && orb_fx_page_waits >= orb_fx_page_stop) {
        orb_fx_page_keep = 0;
        orb_fx_page_stop = 0;
        orb_photo_page_card();
    }
}
#else
static int64_t page_now(void) { return esp_timer_get_time(); }
static void page_step(void) { vTaskDelay(pdMS_TO_TICKS(ORB_PHOTO_PAGE_WAIT_STEP_MS)); }
#endif

void orb_photo_page_card(void) { gal_page_us = page_now(); }

bool orb_photo_page_live(void)
{
#ifdef ORB_PHOTO_HOST_TEST
    if (orb_fx_page_keep) return true;     /* a page that renews as fast as we wait */
#endif
    return page_now() - gal_page_us < (int64_t)ORB_PHOTO_PAGE_LEASE_MS * 1000;
}

/* Only the worker owes the page a wait. A route handler runs on the httpd task, which is the
 * one holding the lease: making it wait for a lease it renews itself is the page stalling
 * itself, which is the opposite of the ruling. Defined with the worker's own handle below. */
static bool gal_page_may_wait(void);

/* One wait, timed: nothing here holds the card, so the page's own read is never behind this
 * line for longer than one step of it. Called between pieces, never inside one. */
static void gal_yield_page(void)
{
    if (!gal_page_may_wait() || !orb_photo_page_live()) return;
    const int64_t t0 = page_now();
    while (orb_photo_page_live()
           && page_now() - t0 < (int64_t)ORB_PHOTO_PAGE_WAIT_MS * 1000)
        page_step();
    const uint32_t spent = (uint32_t)((page_now() - t0) / 1000);
    gal_dbg_yield_ms += spent;
    gal_dbg_yields_page++;
}

/* The lease, as the readout spells it (and the host suite checks it): ms yielded, waits. */
void orb_photo_page_stat(uint32_t *yield_ms, uint32_t *yields)
{
    if (yield_ms != NULL) *yield_ms = gal_dbg_yield_ms;
    if (yields != NULL) *yields = gal_dbg_yields_page;
}


#ifdef ORB_PHOTO_HOST_TEST
#define GAL_PSRAM
#else
#define GAL_PSRAM EXT_RAM_BSS_ATTR
#endif

/* §71: the engine's tree is its OWNER's — the one installed app holding the photos
 * permission whose folder it indexes — and these are that tree's three folders and the four
 * cache targets. Only the worker writes them, when it applies an owner (gal_apply_owner);
 * with no owner they are empty and nothing on the card is touched. */
GAL_PSRAM static char gal_dir_orig[ORB_PHOTO_TREE_DIR_MAX];   /* /sd/images/<owner>        */
GAL_PSRAM static char gal_dir_cache[ORB_PHOTO_TREE_DIR_MAX];  /* /sd/images/<owner>/.cache */
GAL_PSRAM static char gal_dir_up[ORB_PHOTO_TREE_DIR_MAX];     /* /sd/images/<owner>/.up    */

/* The owner state (§71.5), every field read and written under the ix lock:
 *   gal_owner    the owner asked for (orb_photo_use), "" for none
 *   gal_applied  the owner the worker's folders above name — written by the worker only
 *   gal_epoch    moves with every use/forget; a pass or a job that started under another
 *                epoch publishes nothing (the switch empties the index under it)
 *   gal_claimed  the slug a route window holds the engine for (httpd task), "" for none
 *   gal_deferred a use asked while a route held the engine for another slug: the latest wins */
GAL_PSRAM static char gal_owner[ORB_PHOTO_SLUG_MAX];
GAL_PSRAM static char gal_applied[ORB_PHOTO_SLUG_MAX];
GAL_PSRAM static char gal_claimed[ORB_PHOTO_SLUG_MAX];
GAL_PSRAM static char gal_deferred[ORB_PHOTO_SLUG_MAX];
GAL_PSRAM static bool gal_deferred_set;
GAL_PSRAM static uint32_t gal_epoch;
GAL_PSRAM static uint32_t gal_gen_floor;    /* the served generation a switch set; a loaded tree never goes below it */

/* The four cache targets, as sources for the one path builder the module uses (§5.1). Their
 * dirs are the applied owner's cache folder, copied in by the worker. */
GAL_PSRAM static orb_file_src_t pb_src[4];
static const struct { const char *id, *ext; } pb_kind[4] = {
    { "gal-disc", ".disc" }, { "gal-th", ".th" }, { "gal-jpg", ".jpg" }, { "gal-peek", ".peek" },
};
#define PB_DISC 0
#define PB_TH_T 1
#define PB_JPG 2
#define PB_PEEK 3

/* The worker's three folders and pb_src, from the owner's slug (step 1's builder). false and
 * all of them empty for no owner or a slug the builder refuses. */
static bool gal_dirs_set(const char *slug)
{
    const bool ok = slug != NULL && slug[0] &&
        orb_photo_tree_dir(gal_dir_orig, sizeof gal_dir_orig, slug, ORB_PHOTO_TREE_ORIGINALS) &&
        orb_photo_tree_dir(gal_dir_cache, sizeof gal_dir_cache, slug, ORB_PHOTO_TREE_CACHED) &&
        orb_photo_tree_dir(gal_dir_up, sizeof gal_dir_up, slug, ORB_PHOTO_TREE_STAGING);
    if (!ok) { gal_dir_orig[0] = gal_dir_cache[0] = gal_dir_up[0] = '\0'; }
    for (int i = 0; i < 4; i++) {
        memset(&pb_src[i], 0, sizeof pb_src[i]);  /* name_prefix "" with it */
        snprintf(pb_src[i].id, sizeof pb_src[i].id, "%s", pb_kind[i].id);
        snprintf(pb_src[i].ext, sizeof pb_src[i].ext, "%s", pb_kind[i].ext);
        pb_src[i].max_entries = ORB_GAL_MAX_FILES;
        snprintf(pb_src[i].dir, sizeof pb_src[i].dir, "%s", gal_dir_cache);
    }
    return ok;
}

void orb_photo_ensure_dirs(const char *slug)
{
    char orig[ORB_PHOTO_TREE_DIR_MAX], cache[ORB_PHOTO_TREE_DIR_MAX], up[ORB_PHOTO_TREE_DIR_MAX];
    if (!orb_photo_tree_dir(orig, sizeof orig, slug, ORB_PHOTO_TREE_ORIGINALS) ||
        !orb_photo_tree_dir(cache, sizeof cache, slug, ORB_PHOTO_TREE_CACHED) ||
        !orb_photo_tree_dir(up, sizeof up, slug, ORB_PHOTO_TREE_STAGING))
        return;                                   /* not a slug: nothing is made */
    orb_sd_lock();
    mkdir(ORB_PHOTO_TREE_BASE, 0777);
    mkdir(orig, 0777);
    mkdir(cache, 0777);
    mkdir(up, 0777);
    orb_sd_unlock();
}

/* composed orientation, the two tables of design §5.4 (ii) in one fold:
 * hflip-after-orient turns t into hflip[t]; the editor's quarter-turns clockwise compose
 * with the EXIF map the same way gal_orient_map does, table by table (rot k of GAL_R). */
static const uint8_t pb_hflip_after[9] = { 0, 2, 1, 4, 3, 6, 5, 8, 7 };
static const uint8_t pb_rot90[9]  = { 0, 6, 5, 8, 7, 4, 3, 2, 1 };
static const uint8_t pb_rot180[9] = { 0, 3, 4, 1, 2, 7, 8, 5, 6 };
static const uint8_t pb_rot270[9] = { 0, 8, 7, 6, 5, 2, 1, 4, 3 };

static int pb_fold(int exif, int mirror, int rot)
{
    int t = exif < 1 || exif > 8 ? 1 : exif;
    if (mirror) t = pb_hflip_after[t];
    switch (((rot % 4) + 4) % 4) {
        case 1: t = pb_rot90[t]; break;
        case 2: t = pb_rot180[t]; break;
        case 3: t = pb_rot270[t]; break;
        default: break;
    }
    return t;
}

/* ---- shared world: the worker's policy seams (ruling 19: pinned, mutated, by the suite) */

/* The pass gate, the whole of it (§3, Contract 3): a mounted card, no MSC claim, no share,
 * and a card that has not been written to for a second.  A job the gate refuses is not lost:
 * it goes back in the queue and the task parks (§3's 3 s), so a pass that stands aside for an
 * upload runs as soon as the upload is over rather than at the next rescan. */
int orb_fx_gate(int mounted, int usb_owned, int share_held, uint32_t idle_ms)
{
    return mounted && !usb_owned && !share_held && idle_ms >= 1000u;
}

/* §7's gate before every file: the biggest PSRAM block must hold the render's working set
 * with the slack on top. Refusing costs the row its turn, not its state. */
int orb_fx_psram_gate(size_t largest_block, size_t need, size_t slack)
{
    return largest_block >= need + slack;
}

/* Is the row due for a conversion, and at what quality? PENDING rows always are, at 75. A
 * READY row only when §4's staleness rule says its render is the wrong one — the caller has
 * read the header and the crops.json line and hands the answer in as `stale`, because the
 * rule needs the card and this function must not. A FAILED row is due on its transient arms
 * only: the card write that failed, and the ladder below. A photo that cannot be read waits
 * for the file to move or for a request, and a parked row (§8) waits for its size to.
 *
 * The (c) ladder, Contract 2: a first overflow leaves FAILED/WRITE with fails 1, which asks
 * for the one retry at q60 — the (b) landed already, only the preview is owed — and a second
 * overflow takes fails to 2, the no-(c) state that is never due again until the walk or a
 * request re-opens the row. */
/* Is (c) owed for a READY row that has none on the card? Yes, unless the ladder already gave
 * it up (WRITE, fails 2+): a pass that landed (b) but not (c) — an encoder that refused, a
 * card that filled, a preview deleted by hand — is finished by the next pass, not never. */
int orb_fx_prev_owed(const gal_row_t *row, int have_c)
{
    if (have_c || row->status != GAL_READY) return 0;
    return !(row->reason == GAL_R_WRITE && row->fails >= 2);
}

int orb_fx_row_due(const gal_row_t *row, int stale, uint8_t *quality)
{
    if (row->status == GAL_PENDING) { *quality = 75; return 1; }
    if (row->status == GAL_READY) {
        /* READY with WRITE/1 is a shown photo whose (c) overflowed once: its one retry at q60.
         * WRITE/2 is the recorded no-(c), due again only when its render goes stale. */
        if (row->reason == GAL_R_WRITE && row->fails == 1) { *quality = 60; return 1; }
        *quality = 75;
        return stale;
    }
    if (row->status == GAL_PARKED)  { *quality = 0; return 0; }
    if (row->reason != GAL_R_READ && row->reason != GAL_R_WRITE) {
        *quality = 0; return 0;                          /* the file's fault, not the card's */
    }
    if (row->reason == GAL_R_WRITE && row->fails >= 2) {
        *quality = 0; return 0;                          /* fails 2: the (c) is given up on */
    }
    *quality = row->reason == GAL_R_WRITE && row->fails == 1 ? 60 : 75;
    return 1;
}

/* What one conversion's answer leaves on the row, in place (§5's failure story, ruling 16,
 * the amendment's (c) ladder). ok/overflow/corrupt are the conversion's three verdicts and
 * `why` is res->err for the corrupt arm. Answers true when the row moved — the pass's word
 * for rewriting index.bin. A success clears everything: a render that lands is READY with
 * nothing owed, and the (c)'s quality is whatever the attempt ended at. */
int orb_fx_convert_verdict(gal_row_t *row, int ok, int overflow, int corrupt, int why)
{
    if (ok) {
        const int was = row->status == GAL_READY && row->reason == GAL_R_NONE && row->fails == 0;
        row->status = GAL_READY; row->reason = GAL_R_NONE; row->fails = 0;
        return !was;
    }
    if (overflow) {
        /* (b) landed, so the photo is READY and the dial shows it; only (c) is owed, and the
         * WRITE reason with its count is the debt (a FAILED row would never be served). */
        if (row->status == GAL_READY && row->reason == GAL_R_WRITE && row->fails >= 1) {
            row->fails = 2;                                 /* rung two: the (c) is given up */
        } else {
            row->status = GAL_READY; row->reason = GAL_R_WRITE; row->fails = 1;
        }
        return 1;
    }
    if (row->status == GAL_PARKED) return 0;                /* parked stays parked, as told */
    row->reason = (uint8_t)(corrupt ? (why >= GAL_R_NOT_JPEG && why <= GAL_R_TOO_SMALL
                                           ? why : GAL_R_TRUNC)
                                    : GAL_R_READ);   /* the card's own refusal: try it again */
    if (row->fails < 255) row->fails++;
    row->status = row->fails >= 3 ? GAL_PARKED : GAL_FAILED;   /* ruling 16, at three */
    return 1;
}

/* The generation a pass leaves behind: one bump for a pass that moved anything (§6's promise
 * that gen moves when the index moves), and the same number for a pass that did not. */
uint32_t orb_fx_gen_next(uint32_t before, int moved)
{
    return moved ? before + 1 : before;
}

/* §4's staleness, the whole rule over the bytes the caller read from the card: no header is
 * a rebuild, a header whose size is not the row's is a rebuild, and a crops.json line the
 * header does not echo is a rebuild.  The fmt module owns the echo's arithmetic; this owns
 * the three answers. */
int orb_fx_stale(const gal_row_t *row, const uint8_t *hdr, int have_hdr, const gal_crop_t *crop)
{
    if (row == NULL || !have_hdr || hdr == NULL) return 1;
    gal_hdr_fields f;
    if (!gal_disc_hdr_parse(hdr, &f) || f.size != row->size) return 1;
    if (crop == NULL) return 0;                    /* no line: the size is the whole identity */
    return gal_disc_stale(hdr, row->size, crop) ? 1 : 0;
}

/* Whether a listing is allowed to say a photo is gone (§4.4's rule that an index never
 * empties on a walk that could not see): not after an I/O error, not after a walk that
 * stopped at its cap, and not when the directory was counted full of names the gallery
 * cannot use. A card that really holds no photos is the one case that clears it. */
int orb_fx_expire_ok(int io_error, int truncated, uint32_t counted, uint32_t kept)
{
    return !io_error && !truncated && (counted == 0 || kept > 0);
}

/* What the Photos/ walk does with one directory entry (ruling 20): 1 = a photo's name, kept;
 * 0 = not the gallery's to mention (a hidden entry such as macOS's "._IMG_1.jpg", a folder —
 * see orb_fx_walk_dir_kind for which kind — or an interrupted write's .tmp); -1 = a visible
 * file whose name the photo rule refuses, which the walk counts so the page can say so
 * instead of dropping it in silence. */
#define ORB_GAL_DIR_ALBUM 1      /* gal7-2: a directory the descent opens */
#define ORB_GAL_DIR_SKIP  2      /* "." and "..": walked past in silence */
#define ORB_GAL_DIR_OTHER 3      /* not an album: folders_bad++ */
int orb_fx_walk_name(const char *name, int is_dir)
{
    if (is_dir) return 0;                                  /* the kind decides, not the tally */
    if (gal_photo_name_ok(name)) return strstr(name, ".tmp") != NULL ? 0 : 1;
    return name != NULL && name[0] != '\0' && name[0] != '.' ? -1 : 0;
}

/* gal7-2 §2.1: the three answers the descent takes about one directory entry.
 * ORB_GAL_DIR_ALBUM: descend one level. ORB_GAL_DIR_SKIP: "." and "..", silence.
 * ORB_GAL_DIR_OTHER: not an album — skipped, tallied in folders_bad, and no
 * second rule is invented: the name passes or fails gal_photo_name_ok exactly
 * as a photo's name does, so "." ".." and every hidden or mangled name fails it.
 * §71 ruling 2: a photo app's tree carries two folders of the engine's own under
 * its slug, the cache and the upload staging; the walk skips those in the same
 * silence as "." and ".." — never an album, and never one of the bad folders the
 * page is told about. */
int orb_fx_walk_dir_kind(const char *name)
{
    if (name == NULL || name[0] == '\0') return ORB_GAL_DIR_OTHER;
    if (strcmp(name, ".") == 0 || strcmp(name, "..") == 0) return ORB_GAL_DIR_SKIP;
    if (orb_photo_tree_engine_dir(name)) return ORB_GAL_DIR_SKIP;
    if (!gal_photo_name_ok(name)) return ORB_GAL_DIR_OTHER;
    return ORB_GAL_DIR_ALBUM;
}

/* Merge one folder name the walk found into the walk's album table: names sort
 * by strcmp, a byte-identical name shares the slot it already holds, and the
 * first ORB_GAL_ALBUM_MAX distinct names fill it. Returns the id the name
 * holds — names that already had one keep it — or -1 when the name fails the
 * rule, and -2 when the table is full: the 17th album, which the walk tallies
 * in folders_more, logs once, and leaves off the card. */
int orb_fx_albums_merge(gal_album_t *albums, uint32_t *n, const char *name)
{
    if (albums == NULL || n == NULL || *n < 1 || *n > ORB_GAL_ALBUM_MAX ||
        name == NULL || !gal_photo_name_ok(name)) return -1;
    uint32_t at = 1;
    while (at < *n && strcmp(albums[at].name, name) < 0) at++;
    if (at < *n && strcmp(albums[at].name, name) == 0) return (int)at;   /* one folder, one id */
    if (*n >= ORB_GAL_ALBUM_MAX) return -2;
    memmove(&albums[at + 1], &albums[at], sizeof(gal_album_t) * (*n - at));
    memset(&albums[at], 0, sizeof(gal_album_t));
    snprintf(albums[at].name, ORB_GAL_NAME_MAX, "%s", name);
    (*n)++;
    return (int)at;
}

/* The migration verdict (gal7 §2.2): what the first mount does with a cache of
 * format `fmt_ver` (0 = none) when the walk lists folders (folders_seen != 0).
 * The only upgrade branch is v1 with no folders in the world: root-owning rows
 * and a one-slot table are exactly what a v2 index says about that world, so
 * the cache re-keys at the same generation and no decode runs. Everything
 * else — v1 with folders, format > 2, a refusal, no cache — re-walks. */
#define ORB_FX_MIG_UPGRADE 0     /* keep the rows, re-key to v2, save */
#define ORB_FX_MIG_REWALK  1     /* count = 0, walk, merge, v2 save */
int orb_fx_migration_verdict(int fmt_ver, int folders_seen)
{
    if (fmt_ver == 1 && !folders_seen) return ORB_FX_MIG_UPGRADE;
    return ORB_FX_MIG_REWALK;
}

/* The upgrade itself, over rows an existing v1 cache loaded: every row owned
 * by the root album, the table holds the root alone, and the format moves so
 * the save below writes v2. Generation, walk_cap and the cache dir are none
 * of this function's business — it touches none of them. */
void orb_fx_migration_apply(gal_index_t *ix)
{
    if (ix == NULL) return;
    for (uint32_t i = 0; i < ix->count; i++) ix->rows[i].album = 0;
    if (ix->albums != NULL) {
        memset(ix->albums, 0, sizeof(gal_album_t) * (size_t)ORB_GAL_ALBUM_MAX);
        ix->album_n = 1;
    }
    ix->format = 2;
}

/* The serve answer for one file (§6's seams): a READY row whose header bytes cannot be
 * vouched for has no render to show, and a row that is not READY never did. The size to go
 * by rides out through `size`. */
int orb_fx_serve_row(const gal_row_t *row, const uint8_t *hdr, uint32_t *size)
{
    if (row->status != GAL_READY) return -1;
    gal_hdr_fields f;
    if (!gal_disc_hdr_parse(hdr, &f) || f.size != row->size) return -1;
    *size = row->size;
    return 0;
}

/* ---- the conversion's whole state ---------------------------------------------------- */

typedef struct {
    /* the reader: G0's jb_in, piece refill under the lock per piece, kept */
    int fd;
    uint8_t *buf;
    size_t cap, len, pos, total;
    int pieces, tiled, tile;
    int64_t read_us;
    /* the band, and the plane and sums it owns */
    gal_band band;
    uint16_t *plane;
    uint16_t (*acc)[4];
    /* (c)'s feed: G0's strip, with the width rule's second strip (§5.5) */
    gal_prev_t geom;
    int geom_on;
    int fw, fh;
    uint8_t *strip, *strip_fit;
    int strip_y0, strip_rows;
    /* a frame taller than (c) boxes its rows down too: one output row's sums, the source row
     * fitted to (c)'s width, the output row they feed, and the rows of strip_fit filled */
    uint32_t *v_acc;
    uint8_t *v_row;
    int v_oy, v_n, v_fill;
    jpeg_enc_handle_t enc;
    int enc_err, enc_blocks, enc_bs_want;
    uint8_t *jpg;
    int jpg_len;
    int64_t enc_us;
    /* timing, and the two ends the run reports through */
    int64_t yield_us;
    int yields;
    const orb_photo_src_t *opt;
    orb_photo_res_t *res;
} pb_t;

static UINT pb_in(JDEC *jd, BYTE *out, UINT n)
{
    pb_t *b = (pb_t *)jd->device;
    UINT done = 0;
    while (done < n) {
        if (b->pos >= b->len) {
            /* design §4's hush: a delete holds this photo, and the conversion it already
             * started stops here rather than at the end of the file. The verdict is READ,
             * not TRUNC: a route's quiesce is the card being busy, and a row that is READ
             * is retried by the next pass instead of blamed on the file. */
            if (pb_hushed()) { b->res->err = GAL_R_READ; return done; }
            gal_yield_page();                      /* ruling 28 revised: the page's chunk first,
                                                    * between pieces, never inside one */
            const int64_t t0 = (int64_t)fx_clock();
            orb_sd_lock();
            size_t tsz = 0;
            uint8_t *t = b->tile ? display_tile_lend(&tsz) : NULL;
            tsz &= ~(size_t)511u;
            const size_t ask = t ? (tsz < b->cap ? tsz : b->cap) : b->cap;
            const ssize_t r = read(b->fd, t ? t : b->buf, ask);
            if (t) { if (r > 0) memcpy(b->buf, t, (size_t)r); display_tile_return(t); b->tiled++; }
            orb_sd_unlock();
            b->read_us += (int64_t)fx_clock() - t0;
            b->pieces++;
            if (r < 0) { b->res->err = GAL_R_READ; return done; }
            if (r == 0) return done;      /* end of file: tjpgd reads ahead, a short count is
                                           * its answer; a cut file is JDR_INP from tjpgd */
            b->len = (size_t)r; b->pos = 0; b->total += (size_t)r;
        }
        size_t k = b->len - b->pos;
        if (k > n - done) k = n - done;
        if (out) memcpy(out + done, b->buf + b->pos, k);
        b->pos += k; done += (UINT)k;
    }
    return done;
}

/* one 16-row block of (c) into the encoder, and what its answer means */
static void pb_enc_block(pb_t *b, const uint8_t *in)
{
    const int bs = b->geom.width * 16 * 3;
    const int64_t t0 = (int64_t)fx_clock();
    int out = 0;
    const jpeg_error_t e = jpeg_enc_process_with_block(b->enc, in, bs, b->jpg, PB_JPG_CAP, &out);
    b->enc_us += (int64_t)fx_clock() - t0;
    /* esp_jpeg_enc.h: a block the encoder took answers its size (positive), the frame's last
     * block answers JPEG_ERR_OK with the finished image, and only a negative is an error. */
    if ((int)e < 0) {
        if (e == JPEG_ERR_NO_MEM && !b->enc_err) { b->enc_err = e; b->res->jpg_overflow = 1; }
        else if (!b->enc_err) b->enc_err = (int)e;
        if (!b->res->enc_err) b->res->enc_err = (int)e;   /* the door reports it */
        return;
    }
    b->enc_blocks++;
    if (e == JPEG_ERR_OK && out > 0) {
        b->jpg_len = out;
        if (out >= PB_JPG_CAP) b->res->jpg_overflow = 1;
    }
}

/* the output row the sums stand for, averaged into strip_fit; a full block goes to the encoder */
static void pb_v_emit(pb_t *b)
{
    if (b->v_n == 0) return;
    const int n3 = b->geom.width * 3;
    uint8_t *o = b->strip_fit + (size_t)b->v_fill * n3;
    for (int i = 0; i < n3; i++) { o[i] = (uint8_t)(b->v_acc[i] / (uint32_t)b->v_n); b->v_acc[i] = 0; }
    b->v_n = 0;
    if (++b->v_fill == 16) { pb_enc_block(b, b->strip_fit); b->v_fill = 0; }
}

/* (c)'s strip out of the feed. A frame inside (c)'s geometry goes as it came (G0's arm), one
 * only too wide is boxed across, and one too tall as well — §4.3's 1024 cap applies to both
 * axes, and the encoder was opened for geom.height rows, so it must get exactly that many.
 * `last` is the frame's end: the tail is padded with its last row, the block's bottom edge. */
static void pb_enc_strip(pb_t *b, bool last)
{
    if (b->enc_err || b->res->jpg_overflow) return;   /* a dead encoder stays fed nothing */
    if (b->v_acc) {
        const int gw = b->geom.width, gh = b->geom.height;
        for (int y = 0; y < b->strip_rows; y++) {
            const int sy = b->strip_y0 + y;
            if (sy >= b->fh) break;
            const int oy = (int)((int64_t)sy * gh / b->fh);
            if (oy != b->v_oy) { pb_v_emit(b); b->v_oy = oy; }
            gal_prev_strip_fit(b->strip + (size_t)y * b->fw * 3, b->fw, 1, b->v_row, gw, 1);
            for (int i = 0; i < gw * 3; i++) b->v_acc[i] += b->v_row[i];
            b->v_n++;
        }
        b->strip_y0 += 16;
        b->strip_rows = 0;
        if (last) {
            pb_v_emit(b);
            if (b->v_fill > 0) {
                for (int y = b->v_fill; y < 16; y++)
                    memcpy(b->strip_fit + (size_t)y * gw * 3,
                           b->strip_fit + (size_t)(b->v_fill - 1) * gw * 3, (size_t)gw * 3);
                pb_enc_block(b, b->strip_fit);
                b->v_fill = 0;
            }
        }
        return;
    }
    const int gw = b->geom.width;
    /* pad any tail rows with the last row fed: the block's bottom edge, not its junk */
    if (b->strip_rows < 16 && b->strip_rows > 0) {
        for (int y = 16 - 1; y >= b->strip_rows; y--)
            memcpy(b->strip + (size_t)y * b->fw * 3, b->strip + (size_t)(b->strip_rows - 1) * b->fw * 3,
                   (size_t)b->fw * 3);
    }
    uint8_t *in = b->strip;
    if (b->strip_fit) {
        gal_prev_strip_fit(b->strip, b->fw, 16, b->strip_fit, gw, 16);
        in = b->strip_fit;
    }
    pb_enc_block(b, in);
    b->strip_y0 += 16;
    b->strip_rows = 0;
}

/* the decode callback: G0's jb_out, generalized — the band does the map and the flush,
 * (c) is fed the raw frame at the decode's scale, and the yield seam is the tail */
static UINT pb_out(JDEC *jd, void *bitmap, JRECT *rect)
{
    pb_t *b = (pb_t *)jd->device;
    if (gal_band_put(&b->band, bitmap, rect->left, rect->top, rect->right,
                     rect->bottom) == 0)
        b->res->err = GAL_R_UNSUPPORTED_JPEG;
    if (b->enc) {                                     /* (c): the whole frame, not the crop */
        if (rect->top >= b->strip_y0 + 16) pb_enc_strip(b, false);
        const uint8_t *q = (const uint8_t *)bitmap;
        const int rw = rect->right - rect->left + 1;
        for (int y = rect->top; y <= rect->bottom && y < b->strip_y0 + 16; y++) {
            memcpy(b->strip + ((size_t)(y - b->strip_y0) * b->fw + rect->left) * 3,
                   q + (size_t)(y - rect->top) * rw * 3, (size_t)rw * 3);
            if (y - b->strip_y0 + 1 > b->strip_rows) b->strip_rows = y - b->strip_y0 + 1;
        }
    }
    if (PB_YIELD_DUE()) {                             /* a worker never starves the idle task */
        const int64_t now = (int64_t)fx_clock();
        PB_YIELD();
        b->yield_us += (int64_t)fx_clock() - now;
        b->yields++;
    }
    return 1;
}

/* the module's one writer, G0's jb_write kept: temp, 32 KB pieces under the lock per
 * piece, unlink + rename in one final hold, and a header ahead of the payload when the
 * target carries one. No tile is ever lent here (ruling 15). The file lives open across
 * those holds, so the write declares itself (ruling 2026-11-18): a refused begin — the
 * card handed to USB or on its way there — answers exactly like an open that failed, the
 * caller's GAL_R_WRITE path, and the row asks again on the next pass. */
static bool pb_write(const char *path, const uint8_t *hdr, const void *data, size_t n,
                     int64_t *us)
{
    char tmp[160];
    if (!orb_sd_write_begin()) return false;
    if (snprintf(tmp, sizeof tmp, "%s.tmp", path) >= (int)sizeof tmp) {
        orb_sd_write_end();
        return false;
    }
    const int64_t t0 = (int64_t)fx_clock();
    orb_sd_lock();
    int fd = open(tmp, PB_O_RDWR_ALL, 0666);
    orb_sd_unlock();
    const size_t head = hdr ? 48 : 0, tot = head + n;
    size_t got = 0;
    if (fd >= 0 && hdr) {                             /* the header rides the first write */
        orb_sd_lock();
        const ssize_t r = write(fd, hdr, 48);
        orb_sd_unlock();
        if (r == 48) got = 48;
    }
    while (fd >= 0 && got < tot) {                    /* 32 KB pieces, the lock per piece */
        const size_t ask = tot - got < 32768 ? tot - got : 32768;
#ifdef ORB_PHOTO_H                   /* the lease and its wait ride the photo module's own header */
        gal_yield_page();                    /* ruling 28 revised: between pieces, never inside */
#endif
        orb_sd_lock();
        const ssize_t r = write(fd, (const uint8_t *)data + got - head, ask);
        orb_sd_unlock();
        if (r <= 0) break;
        got += (size_t)r;
    }
    orb_sd_lock();
    if (fd >= 0) close(fd);
    const bool ok = fd >= 0 && got == tot && (unlink(path), rename(tmp, path) == 0);
    orb_sd_unlock();
    orb_sd_write_end();
    *us += (int64_t)fx_clock() - t0;
    return ok;
}

static bool cache_path(int which, const char *key, char *out, size_t cap)
{
    return orb_files_path(&pb_src[which], key, out, cap);
}

/* the thumbnail: G0's box off the plane, at §4's fixed 96 */
static void pb_thumb(const uint16_t *plane, uint16_t *th)
{
    for (int y = 0; y < PB_TH; y++)
        for (int x = 0; x < PB_TH; x++) {
            const int xa = x * ORB_GAL_SIDE / PB_TH, xb = (x + 1) * ORB_GAL_SIDE / PB_TH;
            const int ya = y * ORB_GAL_SIDE / PB_TH, yb = (y + 1) * ORB_GAL_SIDE / PB_TH;
            unsigned r = 0, g = 0, bl = 0, c = 0;
            for (int yy = ya; yy < yb; yy++)
                for (int xx = xa; xx < xb; xx++) {
                    const uint16_t p = plane[yy * ORB_GAL_SIDE + xx];
                    r += p >> 11; g += (p >> 5) & 63; bl += p & 31; c++;
                }
            th[y * PB_TH + x] = (uint16_t)((r / c) << 11 | (g / c) << 5 | (bl / c));
        }
}

/* ---- the engine: design §5's six steps, G0's bench order ------------------------------ */

/* one echo chunk pump: send=1's plane or send=2's (c), 32 KB at a time like the writer */
static int pb_echo(pb_t *b, const void *p, size_t n)
{
    size_t got = 0;
    while (got < n) {
        const size_t ask = n - got < 32768 ? n - got : 32768;
        if (!b->opt->sink((const uint8_t *)p + got, ask, b->opt->sink_arg)) return 0;
        got += ask;
    }
    return 1;
}

static int pb_convert(const orb_photo_src_t *src, const gal_crop_t *crop, orb_photo_res_t *res);

int orb_photo_convert(const orb_photo_src_t *src, const gal_crop_t *crop, orb_photo_res_t *res)
{
    pb_conv_take();
    const int err = pb_convert(src, crop, res);
    pb_conv_give();
    return err;
}

static int pb_convert(const orb_photo_src_t *src, const gal_crop_t *crop, orb_photo_res_t *res)
{
    memset(res, 0, sizeof *res);
    res->prev.why = "not tried";
    pb_t b = { .fd = -1, .opt = src, .res = res,
               .cap = (size_t)(src->chunk_kb > 0 ? src->chunk_kb : 32) * 1024u,
               .tile = src->tile };
    const int quality = src->quality > 0 ? src->quality : 75;   /* §5.5, the amendment */
    int scale = -1;
    unsigned flags = 0;
    int exif = 1;
    gal_rect_t r = { 0, 0, 0, 0 };
    gal_crop_t c0 = { .cx = 0.5f, .cy = 0.5f, .zoom = 1.0f, .rot = 0,
                      .size = (uint32_t)src->size, .auto_crop = crop == NULL };
    if (crop) c0 = *crop;
    char disc_path[160] = "", th_path[160] = "", jpg_path[160] = "", peek_path[160] = "";
    int64_t t_wr = 0;
    uint16_t *th = NULL;
    uint16_t *pk = NULL;                      /* gal6 §2: the 233 square, cut in place */
    size_t pk_payload = 0;                    /* its bytes, 0 when this photo has no peek */
    JDEC jd;
    void *work = NULL;

    if (!src->path || strstr(src->path, "..")) {
        res->err = GAL_R_READ;
        res->msg = "path";
        return res->err;
    }

    /* 1. the original, under the lock; the key when the caller left it to us */
    struct stat st;
    orb_sd_lock();
    const int stok = stat(src->path, &st) == 0;
    b.fd = stok ? open(src->path, O_RDONLY) : -1;
    orb_sd_unlock();
    if (!stok || b.fd < 0) {
        res->err = GAL_R_READ;
        res->msg = errno == ENOENT ? "no such file" : "open";
        return res->err;
    }
    res->src_bytes = src->size ? src->size : (uint32_t)st.st_size;
    if (src->key[0]) {
        if (!orb_sd_name_ok(src->key)) { res->err = GAL_R_WRITE; res->msg = "key"; goto done; }
        snprintf(res->key, sizeof res->key, "%s", src->key);
    } else {
        const char *base = strrchr(src->path, '/');
        base = base ? base + 1 : src->path;
        if (!gal_photo_name_ok(base)) { res->err = GAL_R_READ; res->msg = "name"; goto done; }
        gal_key(base, res->src_bytes, res->key);
    }

    /* the writer's world: the plane, its sums, the pool, the thumbnail */
    b.buf = PB_HEAP(1, b.cap);
    b.plane = PB_HEAP(1, (size_t)ORB_GAL_SIDE * ORB_GAL_SIDE * 2);
    b.acc = PB_HEAP(1, sizeof *b.acc * ORB_GAL_BAND_ROWS * ORB_GAL_SIDE);
    work = PB_HEAP(src->ws_int ? 0 : 1, PB_WS);
    th = PB_HEAP(1, (size_t)PB_TH * PB_TH * 2);
    /* gal6 §2: no room for the peek is not no room for the photo — the plane, the thumb and
     * the preview are the conversion, the quick look is what the pass heals later. */
    pk = PB_HEAP(1, (size_t)GAL_PEEK_SQUARE * 2);
    if (!b.buf || !b.plane || !b.acc || !work || !th) {
        res->err = GAL_R_WRITE;                       /* no dedicated code: say so in msg */
        res->msg = "no memory";
        goto done;
    }
    memset(b.plane, 0, (size_t)ORB_GAL_SIDE * ORB_GAL_SIDE * 2);
    memset(b.acc, 0, sizeof *b.acc * ORB_GAL_BAND_ROWS * ORB_GAL_SIDE);

    /* the first piece: EXIF is read off it before tjpgd starts consuming (G0's peek) */
    {
        uint8_t one;
        JDEC peek = { .device = &b };
        (void)pb_in(&peek, &one, 1);
        exif = gal_exif_orient(b.buf, b.len);
        b.pos = 0;
    }
    if (res->err) goto done;                          /* a first read that failed says READ */

    /* 2. the head's verdict first, tjpgd's the last word (§5.2) */
    if (b.len < 2 || b.buf[0] != 0xFF || b.buf[1] != 0xD8) {
        res->err = GAL_R_NOT_JPEG;
        res->msg = "no SOI";
        goto done;
    }
    gal_jpeg_markers(b.buf, b.len, &flags);
    if (flags & GAL_M_PROGRESSIVE) { res->err = GAL_R_PROGRESSIVE; res->msg = "SOF2"; goto done; }
    if (flags & GAL_M_UNSUPPORTED) { res->err = GAL_R_UNSUPPORTED_JPEG; res->msg = "SOF9/10/11"; goto done; }

    res->internal_before = (unsigned)PB_INTERNAL_FREE();
    res->largest_before = (unsigned)PB_INTERNAL_LARGEST();
    const int64_t t_prep0 = (int64_t)fx_clock();
    int rc = jd_prepare(&jd, pb_in, work, PB_WS, &b);
    res->prep_ms = (int)(((int64_t)fx_clock() - t_prep0) / 1000);
    res->rc = rc;
    if (rc != JDR_OK) {
        res->err = (int)gal_classify(rc, b.buf, b.len);
        if (!res->err) res->err = GAL_R_TRUNC;
        res->msg = "prepare";
        goto done;
    }
    const unsigned W = jd.width, H = jd.height;
    res->dec_w = (int)W;
    res->dec_h = (int)H;
    res->orient = exif;

    /* 3. the crop, at 1/1 in source pixels, and the largest scale that still spans it */
    if (!gal_crop_rect(&c0, pb_fold(exif, src->mirror, 0), W, H, &r)) { res->err = GAL_R_TOO_SMALL; res->msg = "crop"; goto done; }
    scale = src->scale >= 0 && src->scale <= 3 ? src->scale
                                               : gal_scale_for((uint32_t)r.w, (uint32_t)r.h);
    if (scale < 0) { res->err = GAL_R_TOO_SMALL; res->msg = "too small at 1/1"; goto done; }
    res->dec_orient = pb_fold(exif, src->mirror, c0.rot);
    res->scale = scale;
    res->crop_x = r.x; res->crop_y = r.y; res->crop_w = r.w; res->crop_h = r.h;

    gal_band_init(&b.band, pb_fold(exif, src->mirror, 0), c0.rot, &r, scale, b.plane);
    b.band.acc = (uint16_t (*)[4])b.acc;      /* init maps the rect, not the sums: ours */

    /* 4/5. (c) opens on the frame as §4.3's rule reads it — when the caller says it is missing */
    if (src->want_prev) {
        if (!cache_path(PB_JPG, res->key, jpg_path, sizeof jpg_path)) {
            res->prev.why = "key";
        } else if (!gal_preview_geom((uint32_t)(W >> scale), (uint32_t)(H >> scale), &b.geom)) {
            res->prev.why = "geom";
        } else {
            b.fw = (int)(W >> scale); b.fh = (int)(H >> scale);
            jpeg_enc_config_t ec = { 0 };
            ec.width = b.geom.width; ec.height = b.geom.height;
            ec.src_type = JPEG_PIXEL_FORMAT_RGB888;
            ec.subsampling = JPEG_SUBSAMPLE_420;
            ec.quality = (uint8_t)(quality < 30 ? 30 : quality > 95 ? 95 : quality);
            s_jpeg_internal = src->enc_int;
            const jpeg_error_t e = jpeg_enc_open(&ec, &b.enc);
            res->internal_after_open = (unsigned)PB_INTERNAL_FREE();
            res->largest_after_open = (unsigned)PB_INTERNAL_LARGEST();
            if (e != JPEG_ERR_OK) {
                b.enc = NULL;
                res->enc_err = (int)e;
                res->prev.why = "enc open";
            } else {
                res->prev.why = "encoding";
                if (jpeg_enc_get_block_size(b.enc) != b.geom.width * 16 * 3)
                    res->enc_err = -100 - jpeg_enc_get_block_size(b.enc) / 1000;
                b.strip = PB_ALLOC_16((size_t)b.fw * 16 * 3);
                const bool tall = b.geom.height != b.fh;     /* rows boxed down as well */
                const bool fit = tall || b.geom.width != b.fw;
                b.strip_fit = fit ? PB_ALLOC_16((size_t)b.geom.width * 16 * 3) : NULL;
                if (tall) {
                    b.v_acc = PB_HEAP(1, (size_t)b.geom.width * 3 * sizeof *b.v_acc);
                    b.v_row = PB_HEAP(1, (size_t)b.geom.width * 3);
                    if (b.v_acc) memset(b.v_acc, 0, (size_t)b.geom.width * 3 * sizeof *b.v_acc);
                }
                b.jpg = PB_HEAP(1, PB_JPG_CAP);
                if (!b.strip || !b.jpg || (fit && !b.strip_fit) ||
                    (tall && (!b.v_acc || !b.v_row))) {
                    jpeg_enc_close(b.enc);
                    b.enc = NULL;
                    res->enc_err = -99;               /* the buffers would not be got */
                    res->prev.why = "no memory";
                }
            }
        }
    }

    /* the decode: every pixel decision is the band's, every seam's timing is G0's */
    res->internal_min = (unsigned)PB_INTERNAL_MIN();
    const int64_t t_dec0 = (int64_t)fx_clock();
    pb_last_yield = t_dec0;
    rc = jd_decomp(&jd, pb_out, (BYTE)scale);
    res->decode_ms = (int)(((int64_t)fx_clock() - t_dec0) / 1000);
    res->rc = rc;
    if (rc != JDR_OK && !res->err) {
        res->err = (int)gal_classify(rc, b.buf, b.len);
        if (!res->err) res->err = GAL_R_TRUNC;
        res->msg = "decomp";
    }
    gal_band_flush(&b.band, INT32_MAX);
    if (res->err == 0 && src->write_cache) {
        const int64_t t_th0 = (int64_t)fx_clock();     /* (b) boxes the SQUARE plane: before the cut */
        pb_thumb(b.plane, th);
        /* gal6 §2: the quick look off the same square, in the same window — the cut below
         * destroys it. Boxed, then cut at 233, both timed into thumb_ms with the (b) box
         * they share a source with; anything short of the exact payload leaves pk unused,
         * and the row goes READY without a .peek for the pass to heal. */
        if (pk && gal_peek_box_down(b.plane, pk, GAL_PEEK_SQUARE)) {
            const size_t n = gal_peek_cut(pk);
            if (n == GAL_PEEK_PAYLOAD) pk_payload = n;
        }
        res->thumb_ms = (double)((int64_t)fx_clock() - t_th0) / 1000.0;
    }
#ifdef ORB_PHOTO_HOST_TEST
    extern int orb_fx_sx0, orb_fx_sy0, orb_fx_side, orb_fx_nrow;
    orb_fx_sx0 = b.band.sx0; orb_fx_sy0 = b.band.sy0;
    orb_fx_side = b.band.side; orb_fx_nrow = b.band.next_row;
#endif
    if (res->err == 0 && src->sink && src->send == 1)
        pb_echo(&b, b.plane, (size_t)ORB_GAL_SIDE * ORB_GAL_SIDE * 2);   /* before the cut */
    if (b.enc) pb_enc_strip(&b, true);
    res->enc_ms = (int)(b.enc_us / 1000);
    if (res->err == 0 && b.jpg_len > 0 && !res->jpg_overflow && src->sink && src->send == 2)
        pb_echo(&b, b.jpg, (size_t)b.jpg_len);

    res->out_w = res->out_h = ORB_GAL_SIDE;
    res->th_w = PB_TH;
    res->th_h = PB_TH;

    /* 6. the writes: the disc first (header + cut rows), then (b), then (c) */
    const size_t payload = gal_disc_cut(b.plane);
    if (res->err == 0 && payload != ORB_GAL_PAYLOAD) { res->err = GAL_R_WRITE; res->msg = "cut"; }
    if (res->err == 0 && src->write_cache) {
        gal_hdr_fields hf = {
            .scale = (uint8_t)scale, .side = ORB_GAL_SIDE, .payload = ORB_GAL_PAYLOAD,
            .size = res->src_bytes,
            .sw = (uint32_t)(exif >= 5 ? H : W),
            .sh = (uint32_t)(exif >= 5 ? W : H),
            .crop = c0, .orient = (int8_t)exif,
            .flags = (uint8_t)(c0.auto_crop ? 1 : 0),
        };
        uint8_t hdr[ORB_GAL_HDR_BYTES];
        gal_disc_hdr_pack(hdr, &hf);
        if (cache_path(PB_DISC, res->key, disc_path, sizeof disc_path) &&
            pb_write(disc_path, hdr, b.plane, payload, &t_wr))
            res->disc_bytes = 48 + (uint32_t)payload;
        else { res->err = GAL_R_WRITE; res->msg = "disc write"; }
        /* gal6 §2: the quick look next, under its own packed header — the same hf with the
         * peek's side and payload, so the two files can never be read for each other. A
         * missing or failed .peek is not the photo's failure: the row goes READY and the
         * pass's heal branch writes it whole. */
        if (!res->err && pk_payload == GAL_PEEK_PAYLOAD) {
            uint8_t phdr[ORB_GAL_HDR_BYTES];
            gal_peek_hdr_pack(phdr, &hf);
            if (cache_path(PB_PEEK, res->key, peek_path, sizeof peek_path) &&
                pb_write(peek_path, phdr, pk, pk_payload, &t_wr))
                res->peek_bytes = ORB_GAL_HDR_BYTES + (uint32_t)pk_payload;
            pk_payload = 0;
        }
        if (!res->err) {
            if (cache_path(PB_TH_T, res->key, th_path, sizeof th_path) &&
                pb_write(th_path, NULL, th, (size_t)PB_TH * PB_TH * 2, &t_wr))
                res->th_bytes = PB_TH * PB_TH * 2;
            else { res->err = GAL_R_WRITE; res->msg = "th write"; }
        }
    }
    if (b.jpg_len > 0 && !res->jpg_overflow && src->write_cache && res->err == 0) {
        if (cache_path(PB_JPG, res->key, jpg_path, sizeof jpg_path) &&
            pb_write(jpg_path, NULL, b.jpg, (size_t)b.jpg_len, &t_wr)) {
            res->jpg_bytes = (uint32_t)b.jpg_len;
            res->prev.open = 1;
            res->prev.w = b.geom.width;
            res->prev.h = b.geom.height;
            res->prev.why = "open";
        } else {
            res->prev.why = "jpg write";
        }
    }
    if (res->jpg_overflow) {
        res->prev.open = 0;
        res->prev.why = "jpg overflow";
    }
    res->disc_rows_written = res->disc_bytes ? ORB_GAL_SIDE : 0;
    res->read_in_decode_ms = (int)(b.read_us / 1000);
    res->write_ms = (int)(t_wr / 1000);
    res->yield_ms = (int)(b.yield_us / 1000);
    res->yields = b.yields;
    res->pieces = b.pieces;
    res->enc_blocks = b.enc_blocks;
    res->tiled = b.tiled;
    res->read_kb_s = b.read_us > 0
        ? (int)((double)b.total / 1024.0 / ((double)b.read_us / 1e6)) : 0;
    res->box_ms = 0.0;
    res->wrote = res->disc_bytes != 0;

done:
    if (b.enc) jpeg_enc_close(b.enc);
    if (b.fd >= 0) { orb_sd_lock(); close(b.fd); orb_sd_unlock(); }
    PB_HEAP_FREE(b.buf); PB_HEAP_FREE(b.plane); PB_HEAP_FREE(b.acc);
    PB_HEAP_FREE(work); PB_HEAP_FREE(th); PB_HEAP_FREE(pk);
    PB_HEAP_FREE(b.strip); PB_HEAP_FREE(b.strip_fit); PB_HEAP_FREE(b.jpg);
    PB_HEAP_FREE(b.v_acc); PB_HEAP_FREE(b.v_row);
    return res->err;
}

/* ---- the bench: G0's door body, moved; its answer keeps every field (Contract 4) ------ */

int orb_photo_bench(const orb_photo_bench_opts_t *bo, char *out, size_t outsz)
{
    orb_photo_res_t res;
    orb_photo_src_t o = { .path = bo->path, .want_prev = bo->prev != 0,
                          .quality = bo->quality, .scale = bo->scale,
                          .chunk_kb = bo->chunk_kb, .tile = bo->tile,
                          .ws_int = bo->ws_int, .enc_int = bo->enc_int,
                          .write_cache = bo->write,
                          .sink = bo->sink, .sink_arg = bo->sink_arg, .send = bo->send };
    const int64_t t_all = (int64_t)fx_clock();
    const unsigned ps0 = PB_PSRAM_FREE();
    const unsigned long long f0 = PB_FRAMES();

    if (o.quality == 0) o.quality = 75;               /* the amendment's shipped default */
    if (!gal_applied[0] || !gal_dir_cache[0]) {         /* §71: the bench writes the owner's cache */
        if (out != NULL && outsz > 0) snprintf(out, outsz, "{\"error\":\"no photo app\"}");
        return ESP_ERR_INVALID_STATE;
    }
    orb_photo_ensure_dirs(gal_applied);
    int err = orb_photo_convert(&o, NULL, &res);
    res.total_ms = (int)(((int64_t)fx_clock() - t_all) / 1000);

    /* the amendment's one retry: an overflowing (c) re-runs at 60, G0's retry semantics */
    int retried = 0;
    if (!err && res.jpg_overflow && o.quality != 60) {
        const int q0 = o.quality;
        o.quality = 60;
        err = orb_photo_convert(&o, NULL, &res);
        if (!err && !res.jpg_overflow) {
            retried = 1;
            res.orig_q = q0;
            res.orig_jpg = res.jpg_bytes;             /* the bytes the first pass would have been:
                                                       * (b)'s th is the same size at both q's */
        }
        res.total_ms = (int)(((int64_t)fx_clock() - t_all) / 1000);
    }

    if (err) {
        snprintf(out, outsz, "{\"error\":\"%s\",\"rc\":%d,\"bytes\":%lu}",
                 res.msg ? res.msg : "convert", res.rc, (unsigned long)res.src_bytes);
        return err;
    }
    const double secs = res.total_ms / 1e3;
    snprintf(out, outsz,
             "{\"rc\":%d,\"bytes\":%lu,\"w\":%d,\"h\":%d,\"orient\":%d,\"scale\":%d,\"side\":%d,"
             "\"key\":\"%s\","
             "\"prep_ms\":%d,\"decode_ms\":%d,\"read_in_decode_ms\":%d,\"yield_ms\":%d,\"yields\":%d,"
             "\"box_ms\":0,\"thumb_ms\":%.1f,\"write_ms\":%d,\"wrote\":%s,\"total_ms\":%d,"
             "\"read_kb_s\":%d,\"pieces\":%d,\"tiled\":%d,\"chunk_kb\":%d,\"ws\":\"%s\",\"q\":%d,"
             "\"psram_free_before\":%u,\"psram_used\":%u,\"psram_largest_now\":%u,\"fps\":%.1f,"
             "\"prev\":{\"open\":%d,\"err\":%d,\"w\":%d,\"h\":%d,\"q\":%d,\"blocks\":%d,\"bytes\":%lu,"
             "\"why\":\"%s\",\"enc_ms\":%d,\"internal_before\":%u,\"internal_after_open\":%u,"
             "\"largest_before\":%u,\"largest_after_open\":%u,\"internal_min\":%u",
             res.rc, (unsigned long)res.src_bytes, res.dec_w, res.dec_h, res.orient, res.scale,
             res.crop_w >> res.scale, res.key,
             res.prep_ms, res.decode_ms, res.read_in_decode_ms, res.yield_ms, res.yields,
             res.thumb_ms, res.write_ms, res.wrote ? "true" : "false", res.total_ms,
             res.read_kb_s, res.pieces, res.tiled, bo->chunk_kb > 0 ? bo->chunk_kb : 32,
             bo->ws_int ? "int" : "psram", o.quality,
             ps0, ps0 - PB_PSRAM_FREE(), PB_PSRAM_LARGEST(),
             secs > 0 ? (PB_FRAMES() - f0) / secs : 0.0,
             res.prev.open, res.enc_err, res.prev.w, res.prev.h, o.quality,
             res.enc_blocks,
             (unsigned long)res.jpg_bytes, res.prev.why, res.enc_ms,
             res.internal_before, res.internal_after_open,
             res.largest_before, res.largest_after_open, res.internal_min);
    if (retried)
        snprintf(out + strlen(out), outsz - strlen(out),
                 ",\"retry_q\":60,\"retry_size\":%lu,\"orig_q\":%d,\"orig_size\":%lu",
                 (unsigned long)res.jpg_bytes, res.orig_q, (unsigned long)res.orig_jpg);
    snprintf(out + strlen(out), outsz - strlen(out), "}}");
    return err;
}

/* ========================================================================
 * The photo worker (design §3, §4.4, §6): a queued pass over the owner's originals against
 * index.bin.  A pass is a request, not an appointment: it runs when the card is left
 * alone, and a pass that could not start is repeated by the next trigger.  The card
 * rules that decide it — mount, MSC, share, a second of stillness — are why a gallery
 * job is a request and not a call.
 *
 * The policy those rules share is the seam block above: plain functions of plain
 * values, which the host suite pins and mutates (ruling 19), because a rule that
 * reaches a photograph deserves no less than the conversion does.  What follows the
 * seams is the part that needs a card, and that part is the device's alone. */



/* §6's cache path: the card's own validator on the key, the extension from the
 * set the formats define, and the join orb_files_path() does for every source —
 * which is the function that knows where the root is on either world. */
bool orb_photo_cache_path(const char *slug, const char key[ORB_GAL_KEY_HEX + 1],
                          const char *ext, char *out, size_t cap)
{
    if (key == NULL || ext == NULL || out == NULL || cap == 0) return false;
    char dir[ORB_PHOTO_TREE_DIR_MAX];                   /* §71.3: the asking app's tree, never the owner's */
    if (!orb_photo_tree_dir(dir, sizeof dir, slug, ORB_PHOTO_TREE_CACHED)) return false;
    if (strlen(key) != ORB_GAL_KEY_HEX) return false;
    for (int i = 0; i < ORB_GAL_KEY_HEX; i++)
        if (key[i] < '0' || (key[i] > '9' && key[i] < 'a') || key[i] > 'f') return false;
    if (strcmp(ext, ".disc") != 0 && strcmp(ext, ".th") != 0 && strcmp(ext, ".jpg") != 0 &&
        strcmp(ext, ".crop.jpg") != 0 && strcmp(ext, ".peek") != 0) return false;

    orb_file_src_t src;
    memset(&src, 0, sizeof src);
    snprintf(src.dir, sizeof src.dir, "%s", dir);
    snprintf(src.ext, sizeof src.ext, "%s", ext);
    src.max_entries = ORB_GAL_MAX_FILES;
    /* the key is a name the card itself would accept, and orb_files_path() says
     * so: 12 lowercase hex is under its cap and carries no separator. */
    return orb_files_path(&src, key, out, cap);
}

/* ========================================================================
 * gal2 §4: the plane table, the worker's second job kind, and the READY seam.
 *
 * This section compiles in BOTH worlds: the suite drives a real
 * orb_photo_plane_request() through the serve branch against the same fake card
 * the engine runs on (ruling 19), because the piece loop, the abandon re-check
 * and the STALE flip are exactly the parts an edit next month breaks. What the
 * fixture stands in for is one task deep — the queue answers with the recorder
 * below, and a no-op mutex sees no contention the single host task could cause.
 * The worker primitives moved here for that reason; the pass reaches them the
 * same way it always did. */

/* ---- the moved worker primitives: the index, its lock, the card hold, the ask counter */

static gal_index_t       gal_ix;
static uint32_t          gal_pass_seq;                      /* the one counter every ask stamps */

/* gal7-2 §2.3: the one selected album the whole card shares, and the second term
 * of the served generation. Both live beside the index and ride the same lock:
 * the selection filters the numbering every app sees, so it is index state, not
 * viewer state. s_sel_gen moves once per selection *change* — never on a select
 * of the album already selected, never on a rebuild that does not move the
 * selection — so gen stays a change detector. The sum, not a replacement: a
 * walk and a select each keep moving it monotonically without the card's own
 * generation being touched by a browse. */
#ifdef ORB_PHOTO_HOST_TEST
static int8_t            gal_sel_album;
static uint32_t          gal_sel_gen;
#else
EXT_RAM_BSS_ATTR static int8_t gal_sel_album;      /* 1 B: PSRAM (ruling 13), read under ix_lock */
EXT_RAM_BSS_ATTR static uint32_t gal_sel_gen;      /* 4 B: the selection term of orb_photo_gen */
#endif


#ifdef ORB_PHOTO_HOST_TEST
static int               orb_fx_started;                    /* the fixture's started() */
#else
static TaskHandle_t      gal_task;
static SemaphoreHandle_t gal_ix_m;
static StaticSemaphore_t gal_ix_buf;
static void ix_lock(void)   { xSemaphoreTake(gal_ix_m, portMAX_DELAY); }
static void ix_unlock(void) { xSemaphoreGive(gal_ix_m); }
#endif

#ifdef ORB_PHOTO_HOST_TEST
/* One task, no contention: the shape still holds. What the host CAN see is a lock taken before
 * the engine stood up — on the device that is xSemaphoreTake on a mutex not yet made, an assert
 * at boot (Gold, 2026-11-22: a photo app's album_count from its start, before orb_photo_start) —
 * so the fixture counts every one, and the suite requires none. */
static int orb_fx_cold_locks;
static void ix_lock(void)   { if (!orb_fx_started) orb_fx_cold_locks++; }
static void ix_unlock(void) {}
#endif

/* §71: the owner epoch, read under the ix lock (see gal_owner above). */
static uint32_t gal_epoch_now(void)
{
    ix_lock();
    const uint32_t e = gal_epoch;
    ix_unlock();
    return e;
}

/* Every card touch of a pass, and the one stat the API takes, come through
 * here.  The hold is short by construction — a batch of readdir, one stat, one
 * unlink group — which is the amendment's whole point: an API call or a theme
 * page read waits for a batch, never for a listing.  The card mutex is not
 * recursive, so nothing a hold calls may take it again; that is what the suite's
 * walk lint checks by text, and what the worker's shape keeps true. */
static bool card_hold(void)
{
    // the device truth, kept on the host too: a volume handed to USB is unmounted
    // before the claim (main/sd, the MSC handover), so nothing card-shaped proceeds
    if (!orb_sd_mounted() || orb_sd_usb_owned()) return false;
    orb_sd_lock();
    return true;
}

static void card_release(void) { orb_sd_unlock(); }

/* The lease's other half: the wait belongs to the worker alone (declared above, with the
 * piece loops that ask for it). A route handler runs on the httpd task, and the httpd task is
 * whoever holds the lease — making it wait is the page stalling its own request. On the host
 * the fixture is one task, and the suite's plane, heal and conversion drives are the worker. */
static bool gal_page_may_wait(void)
{
#ifdef ORB_PHOTO_HOST_TEST
    return true;
#else
    return xTaskGetCurrentTaskHandle() == gal_task;
#endif
}

static bool started(void)
{
#ifdef ORB_PHOTO_HOST_TEST
    return orb_fx_started != 0;
#else
    return gal_task != NULL;
#endif
}

/* the queue item's kinds, and the two posting paths: a job's seq is what the serve
 * branch re-checks, so the caller of a PLANE ask stamps the entry and the item alike. */
#define GAL_JOB_ALL 0            /* a full pass */
#define GAL_JOB_ONE 1            /* convert this pending-name slot */
#define GAL_JOB_PLANE 2          /* fill this app slot's plane (gal2 §4) */
#define GAL_JOB_USE 3            /* §71: apply the owner asked (gal_apply_owner) */
static void gal_apply_owner(void);
static void gal_job(uint8_t kind, uint8_t slot);
static bool gal_job_send(uint8_t kind, uint8_t slot, uint32_t seq);

/* A ONE job carries its file name outside the queue item: the names arrive one
 * at a time through the API and are consumed one at a time by the pass, so a
 * table of pending names is enough and the item records which slot it means. */
#define GAL_PENDING_MAX 16
#ifdef ORB_PHOTO_HOST_TEST
static char gal_pending_name[GAL_PENDING_MAX][ORB_SD_NAME_MAX + 1];
#else
EXT_RAM_BSS_ATTR static char gal_pending_name[GAL_PENDING_MAX][ORB_SD_NAME_MAX + 1];  /* 896 B: PSRAM (ruling 13) */
#endif
static uint8_t  gal_pending_state[GAL_PENDING_MAX];        /* 0 free, 1 queued */

static int gal_slot_take(const char *name)
{
    for (int i = 0; i < GAL_PENDING_MAX; i++)
        if (gal_pending_state[i] == 1 && strcmp(gal_pending_name[i], name) == 0) return -1;
    for (int i = 0; i < GAL_PENDING_MAX; i++) {
        if (gal_pending_state[i] != 0) continue;
        gal_pending_state[i] = 1;
        snprintf(gal_pending_name[i], sizeof gal_pending_name[0], "%s", name);
        return i;
    }
    return -2;
}

/* the row lookups the API and the STALE flip make outside a merge */
static uint32_t gal_find_name(const gal_index_t *ix, const char *name)
{
    for (uint32_t i = 0; i < ix->count; i++)
        if (strcmp(ix->rows[i].name, name) == 0) return i;
    return ix->count;
}

/* ruling 20's names, as FatFs compares them: A-Z folds onto a-z and nothing else does. This
 * is the whole of it on purpose — the byte pairs FatFs folds beyond ASCII (É and é in a UTF-8
 * name) are the documented limit of orb_photo_canon_name, and a fold that reached for them
 * would answer true for a name the index does not hold in the case the card would open. */
static unsigned gal_name_fold(unsigned c)
{
    return (c >= 'A' && c <= 'Z') ? c + 32u : c;
}

/* two names the way the medium would judge them */
static bool gal_name_same(const char *a, const char *b)
{
    for (; *a && *b; a++, b++)
        if (gal_name_fold((unsigned char)*a) != gal_name_fold((unsigned char)*b)) return false;
    return *a == '\0' && *b == '\0';
}

static void gal_row_re(gal_row_t *r, const char *name, uint32_t size, uint8_t status,
                       uint8_t reason, uint8_t fails)
{
    snprintf(r->name, sizeof r->name, "%s", name);
    r->size = size;
    gal_key(name, size, r->key);
    r->status = status;
    r->reason = reason;
    r->fails = fails;
}

/* The served generation, gal7-2's sum: the index's own term moves with every
 * change to the rows (G2's seed), the selection's term moves with every album
 * change that is not a no-op. Both are read under one lock, so an app's
 * change detector sees a rebuild and a select alike and nothing else. */
uint32_t orb_photo_gen(void)
{
    if (!started()) return 0;                            /* no index yet: gen zero is its own
                                                          * state, and the mutex is not made */
    ix_lock();
    const uint32_t g = gal_ix.generation + gal_sel_gen;
    ix_unlock();
    return g;
}

/* ---- the plane table (gal2 §4): one entry per app slot, newest ask wins ---------------- */

#define GAL_PLANE_SLOTS   8                             /* ORB_APP_CAP: the wasm slots there are */
/* Ruling 15 (as restored 2026-11-19): a plane read goes in pieces of at most 32 KB. gal6 tried
 * 128 KB and Gold measured no gain (a sharp read was ~694 ms either way, ~624 ms of it the card's
 * own rate at 20 MHz), while each piece held the card ~4x longer: a newer ask can only turn a
 * running read away between pieces, so a quick look queued behind a sharp read waited up to
 * ~235 ms instead of ~60 ms, and the theme cache and the hub's stores waited as long. The owner
 * took it back to 32 KB. The .peek is three pieces, the plate eleven. */
#define GAL_PLANE_PIECE   (32u * 1024u)
_Static_assert(GAL_PLANE_PIECE <= 128u * 1024u, "ruling 15: a plane piece holds the card once; never past 128 KB");

typedef struct {
    uint8_t   state;                                    /* ORB_PHOTO_PLANE_* */
    uint8_t   why;                                      /* GAL_PLANE_* while the state is FAIL */
    uint8_t   quick;                                    /* gal6 §3: this entry's read is a .peek */
    uint8_t   pad;
    uint32_t  seq;                                      /* which ask this entry stands for */
    char      key[ORB_GAL_KEY_HEX + 1];
    char      name[ORB_GAL_NAME_MAX];
    uint32_t  size;                                     /* the original the row was made from */
    void     *plane;                                    /* the caller's square, read at its head */
    uint32_t  epoch;                                    /* §71: the owner epoch it was asked under */
} gal_plane_t;

/* gal6 §4: the plane read's own clock, one lap's worth, split four ways so the next ruling
 * about the piece size has a number behind it. All four are µs, all four are the sum of the
 * pieces, and all four are zeroed when a job starts. The card's hold is what the ruling is
 * about, so it is timed as its own pair around the fread rather than assumed from the total. */
static int64_t gal_pl_hold_us, gal_pl_read_us, gal_pl_copy_us, gal_pl_expand_us;

#ifdef ORB_PHOTO_HOST_TEST
static gal_plane_t gal_plane[GAL_PLANE_SLOTS];
static void pl_lock(void)   {}                          /* the fixture's one task contends
                                                           with nobody */
static void pl_unlock(void) {}
#else
EXT_RAM_BSS_ATTR static gal_plane_t gal_plane[GAL_PLANE_SLOTS];   /* §7: the table is PSRAM */
static SemaphoreHandle_t gal_pl_m;
EXT_RAM_BSS_ATTR static StaticSemaphore_t gal_pl_buf;             /* the mutex with it, §7 */
static void pl_lock(void)   { xSemaphoreTake(gal_pl_m, portMAX_DELAY); }
static void pl_unlock(void) { xSemaphoreGive(gal_pl_m); }
#endif

static esp_err_t plane_request(int app_slot, const orb_photo_row_t *row, void *plane, bool quick)
{
    if (!started()) return ESP_ERR_NO_MEM;               /* like its siblings, before the start */
    if (app_slot < 0 || app_slot >= GAL_PLANE_SLOTS || row == NULL || plane == NULL)
        return ESP_ERR_INVALID_ARG;
    char path[192];
    if (!gal_photo_path_ok(row->name) ||
        !orb_photo_cache_path(gal_applied, row->key, quick ? ".peek" : ".disc", path, sizeof path))
        return ESP_ERR_INVALID_ARG;                      /* a row the cache could not name */

    /* The newest ask owns the slot: a BUSY entry re-arms in place, and the older job —
     * dequeued or still parked — is turned away at §4's re-check without a card touch. */
    const uint32_t ep = gal_epoch_now();                 /* read outside pl: ix is never taken inside it */
    pl_lock();
    gal_plane_t *e = &gal_plane[app_slot];
    e->epoch = ep;
    e->state = ORB_PHOTO_PLANE_BUSY;
    e->why = 0;
    e->quick = quick ? 1 : 0;                            /* gal6 §3: which file this entry is owed */
    memcpy(e->key, row->key, sizeof e->key);             /* the snapshot, whole: the row is
                                                            the caller's to reuse after this */
    memcpy(e->name, row->name, sizeof e->name);
    e->size = row->size;
    e->plane = plane;
    const uint32_t seq = e->seq = ++gal_pass_seq;
    pl_unlock();
    if (!gal_job_send(GAL_JOB_PLANE, (uint8_t)app_slot, seq)) {  /* §4.1: a full queue keeps the
                                                                      row exactly as it was, and
                                                                      the slot going back to free
                                                                      is how the caller is told to
                                                                      ask again - no job is left
                                                                      parked behind it */
        pl_lock();
        e->state = ORB_PHOTO_PLANE_FREE;
        pl_unlock();
    }
    return ESP_OK;   /* §4.1's "answers at once": a post the queue refused is not an error code
                        for the caller — the entry is FREE and the caller's next ask is the retry */
}

esp_err_t orb_photo_plane_request(int app_slot, const orb_photo_row_t *row, void *plane)
{
    return plane_request(app_slot, row, plane, false);
}

/* gal6 §3: the same ask, the quick file. The serve that follows reads the .peek, expands it at
 * 233 and doubles it into the panel's square, so the caller's plane holds a whole 466 plate
 * either way; a peek that is gone, foreign or unread makes this job a sharp read of
 * the same photo instead of a failure. Every other part of the contract is the one above. */
esp_err_t orb_photo_plane_request_quick(int app_slot, const orb_photo_row_t *row, void *plane)
{
    return plane_request(app_slot, row, plane, true);
}

uint8_t orb_photo_plane_poll(int app_slot, int *why)
{
    if (why != NULL) *why = 0;
    if (app_slot < 0 || app_slot >= GAL_PLANE_SLOTS || !started())
        return ORB_PHOTO_PLANE_FREE;
    pl_lock();
    gal_plane_t *e = &gal_plane[app_slot];
    const uint8_t st = e->state;
    if (st == ORB_PHOTO_PLANE_FAIL && why != NULL) *why = e->why;
    if (st == ORB_PHOTO_PLANE_OK || st == ORB_PHOTO_PLANE_FAIL)
        e->state = ORB_PHOTO_PLANE_FREE;                 /* one-shot: an answer leaves once,
                                                            adopted or dropped exactly one time */
    pl_unlock();
    return st;
}

void orb_photo_plane_abandon(int app_slot)
{
    if (app_slot < 0 || app_slot >= GAL_PLANE_SLOTS || !started()) return;
    pl_lock();
    if (gal_plane[app_slot].state == ORB_PHOTO_PLANE_BUSY)
        gal_plane[app_slot].state = ORB_PHOTO_PLANE_ABANDON;  /* FREE, OK, FAIL and a standing
                                                                 ABANDON are all no-ops */
    pl_unlock();
}

int orb_photo_ready_count(void)
{
    if (!started()) return 0;                            /* no worker: an empty index, never a
                                                            card error — states are the service's */
    ix_lock();
    int32_t total = 0;
    gal_ready_nth(gal_ix.rows, gal_ix.count, -1, gal_sel_album, gal_ix.albums, gal_ix.album_n,
                  &total);
    ix_unlock();
    return (int)total;
}

bool orb_photo_ready_row(int32_t i, orb_photo_row_t *out)
{
    if (out == NULL || !started()) return false;
    ix_lock();
    const int32_t at = gal_ready_nth(gal_ix.rows, gal_ix.count, i, gal_sel_album, gal_ix.albums,
                                     gal_ix.album_n, NULL);
    const bool found = at >= 0;
    if (found) *out = gal_ix.rows[at];                   /* outside the READY rows: out untouched */
    ix_unlock();
    return found;
}

/* ---- albums (gal7-2 §2.3): the engine half of ruling 25 ---------------------------------
 * One selection for the whole card, kept beside the index and read under its
 * lock. The codes below are the engine's own sentinels, negative so no count
 * and no code can name the other; the viewer maps them to the app's answers
 * (ORB_PHOTOS_DENIED for NO_ENGINE, ORB_PHOTOS_RANGE for NO_ALBUM). The sentinels
 * themselves are declared in orb_photo.h, beside the four. */

int32_t orb_photo_album_count(void)
{
    if (!started()) return ORB_PHOTO_ALB_NO_ENGINE;
    ix_lock();
    const int32_t n = (int32_t)gal_ix.album_n;
    ix_unlock();
    return n;                              /* always >= 1: the root album stands */
}

/* The name's byte count on success (0 for the root album, whose name is the
 * empty string the app spells Gallery); NO_ALBUM for an i the table does not
 * hold, SMALL when cap cannot hold the name and its NUL. */
int32_t orb_photo_album_name(int32_t i, char *buf, int32_t cap)
{
    if (buf == NULL || cap < 1) return ORB_PHOTO_ALB_SMALL;
    if (!started()) return ORB_PHOTO_ALB_NO_ENGINE;
    ix_lock();
    int32_t r;
    if (gal_ix.albums == NULL || i < 0 || (uint32_t)i >= gal_ix.album_n) {
        r = ORB_PHOTO_ALB_NO_ALBUM;
    } else if ((uint32_t)cap < strlen(gal_ix.albums[i].name) + 1u) {
        r = ORB_PHOTO_ALB_SMALL;
    } else {
        snprintf(buf, (size_t)cap, "%s", gal_ix.albums[i].name);   /* verbatim, NUL-terminated */
        r = (int32_t)strlen(buf);
    }
    ix_unlock();
    return r;
}

int32_t orb_photo_album_photos(int32_t i)
{
    if (!started()) return ORB_PHOTO_ALB_NO_ENGINE;
    ix_lock();
    int32_t r;
    if (i < 0 || (uint32_t)i >= gal_ix.album_n) {
        r = ORB_PHOTO_ALB_NO_ALBUM;
    } else {
        int32_t total = 0;
        gal_ready_nth(gal_ix.rows, gal_ix.count, -1, i, gal_ix.albums, gal_ix.album_n, &total);
        r = total;
    }
    ix_unlock();
    return r;
}

/* Select album i: the four things §2.3 lists, in one ix_lock — set the
 * selection, move the served gen (a no-op select moves nothing, not even
 * gen), and leave the glass alone: no shown-idx touch, no draw, the app that
 * selected re-shows. Dropping the in-flight pull belongs to the viewer, which
 * owns the plane table: it abandons its slot after this answers OK. Bad i
 * answers NO_ALBUM and does none of the four. */
int32_t orb_photo_album_select(int32_t i)
{
    if (!started()) return ORB_PHOTO_ALB_NO_ENGINE;
    ix_lock();
    int32_t r;
    if (i < 0 || (uint32_t)i >= gal_ix.album_n) {
        r = ORB_PHOTO_ALB_NO_ALBUM;
    } else if ((uint32_t)gal_sel_album == (uint32_t)i) {
        r = 0;                                           /* the same album: nothing moves */
    } else {
        gal_sel_album = (int8_t)i;
        gal_sel_gen++;
        r = 0;
    }
    ix_unlock();
    return r;
}

/* The spelling a route must use once it is done naming a file: the row's, when the index holds
 * one this name folds onto (gal_name_same), and the name as handed otherwise. The exact row is
 * taken first so a name spelled the card's own way costs one scan and can never be moved onto
 * a twin; with no worker, or before the first pass, there is no row to trust and the caller's
 * bytes are the card's own as far as anything here knows. Index only: no card, no wait — the
 * route that calls this is holding a connection, and the hush it is about to take is the one
 * that waits. It sits with the index's other read-only seams, in the half of this file the host
 * fixture compiles too: the fold is a rule about the served index, and the suite bites it here
 * rather than through a fake that could agree with a wrong implementation. */
bool orb_photo_canon_name(const char *name, char out[ORB_GAL_NAME_MAX])
{
    if (out == NULL) return false;
    if (name == NULL) { out[0] = '\0'; return false; }
    if (!started()) {
        snprintf(out, ORB_GAL_NAME_MAX, "%s", name);
        return false;
    }
    ix_lock();
    uint32_t at = gal_find_name(&gal_ix, name);
    if (at >= gal_ix.count)
        for (uint32_t i = 0; i < gal_ix.count; i++)
            if (gal_name_same(gal_ix.rows[i].name, name)) { at = i; break; }
    const bool canon = at < gal_ix.count;
    snprintf(out, ORB_GAL_NAME_MAX, "%s", canon ? gal_ix.rows[at].name : name);
    ix_unlock();
    return canon;
}

/* §4's endowments: only the job this entry still owes an answer may write it, and a
 * caller that walked away (ABANDON) takes its plane back instead of an answer — the
 * orphan contract, which is why the release handshake is one piece long. */
static void gal_plane_result(uint8_t slot, uint32_t seq, uint8_t state, uint8_t why)
{
    pl_lock();
    gal_plane_t *e = &gal_plane[slot];
    if (e->seq == seq && (e->state == ORB_PHOTO_PLANE_BUSY ||
                          e->state == ORB_PHOTO_PLANE_ABANDON)) {
        if (e->state == ORB_PHOTO_PLANE_ABANDON) state = ORB_PHOTO_PLANE_FREE;
        e->state = state;
        e->why = state == ORB_PHOTO_PLANE_FAIL ? why : 0;
    }
    pl_unlock();
}

/* the between-pieces look: this job's entry, still waiting, still this job's */
static bool gal_plane_still_mine(uint8_t slot, uint32_t seq)
{
    pl_lock();
    const bool mine = gal_plane[slot].seq == seq &&
                      gal_plane[slot].state == ORB_PHOTO_PLANE_BUSY;
    pl_unlock();
    return mine;
}

/* One lap of the card for the whole boundary check (§4.3): the stat, the open and
 * the 48-byte header, with the engine's own parse as the signature. A file that is
 * absent, short, the wrong size or unsigned comes back 0 with no handle held open;
 * a good one comes back 1 with the FILE ready for the payload pieces.
 *
 * gal6 §3: `quick` picks which of the two plates this is — the .peek's own size rule and its
 * own parse, so a .disc sitting under the .peek name (or the other way about) fails the check
 * rather than reaching the plane. The fields the parse fills are the same either way. */
static int gal_plane_probe(const char *path, uint64_t *size, FILE **pf,
                           uint8_t *hdr, gal_hdr_fields *hf, bool quick)
{
    gal_yield_page();                        /* ruling 28 revised: the boundary lap is a piece */
    if (!card_hold()) return 0;
    struct stat st;
    FILE *f = NULL;
    int ok = stat(path, &st) == 0 && S_ISREG(st.st_mode) &&
             (quick ? gal_peek_fits((uint64_t)st.st_size)
                    : gal_disc_fits((uint64_t)st.st_size));
    if (ok) {
        *size = (uint64_t)st.st_size;
        f = fopen(path, "rb");
        ok = f != NULL &&
             fread(hdr, 1, ORB_GAL_HDR_BYTES, f) == ORB_GAL_HDR_BYTES &&
             (quick ? gal_peek_hdr_parse(hdr, hf) : gal_disc_hdr_parse(hdr, hf));
    }
    if (!ok && f != NULL) { fclose(f); f = NULL; }
    if (ok) *pf = f;
    card_release();
    fx_yield();
    return ok;
}

/* One plate's whole lap for one plane job — §4.3's boundary, §4.4's pieces with the
 * between-pieces look, §4.5's expand, and for the quick look the doubling and the cut that put
 * a 233 px file on the panel's glass as a 466 plate. The answer is 0 with the plane holding a
 * whole plate, or the GAL_PLANE_* of the refusal; *stale says the file's header is another
 * original's (the row is the thing to heal, and the caller's flip is what does it) and *gone
 * says the caller walked away mid-read, which stops both the fallback and the answer. Both
 * flags are set, never cleared, so a caller that reads twice — the peek and then the plate —
 * learns of a stale peek from a serve that answered with the plate.
 *
 * gal6 §4: the four instruments of the amended ruling 15 live here. hold_us is the card's lock
 * from the take to the give, read_us the fread inside it, copy_us the memcpy outside, and
 * expand_us whatever it takes to turn the bytes into the glass's pixels — one expand for the
 * plate, two for the quick look. The fake clock steps a fixed amount per call, so the
 * suite reads these as multiples of that step and a mutant that times the wrong span shows up. */
static int gal_plane_read(uint8_t slot, uint32_t seq, bool quick, void *plane, const char *key,
                          uint32_t esize, bool *stale, bool *gone)
{
    char path[192];
    uint8_t hdr[ORB_GAL_HDR_BYTES];
    uint8_t *buf = NULL;
    FILE *f = NULL;
    gal_hdr_fields hf;
    uint64_t fsize = 0;
    memset(&hf, 0, sizeof hf);
    memset(hdr, 0, sizeof hdr);
    int fail = 0;                                        /* the GAL_PLANE_* of a refusal, 0 = none */

    if (!orb_photo_cache_path(gal_applied, key, quick ? ".peek" : ".disc", path, sizeof path))
        fail = GAL_PLANE_READ;
    if (!fail && (buf = (uint8_t *)PB_HEAP(1, GAL_PLANE_PIECE)) == NULL) fail = GAL_PLANE_READ;
    int sized = gal_plane_probe(path, &fsize, &f, hdr, &hf, quick);   /* §4.3: the file's own size
                     is the boundary a USB host can move, and the header is the signature: absent,
                     short, long or unsigned is FAIL/READ, the row left standing to be retried.
                     A quick read bounds and signs the file by the peek's own pair: a .disc under
                     the .peek name is a foreign file, not a plate at half scale */
    if (!fail && !sized) fail = GAL_PLANE_READ;
    if (!fail && hf.size != esize) fail = GAL_PLANE_STALE;     /* another original's header stands
                     on this key: the row, not the file, is the thing §5 heals */
    if (fail == GAL_PLANE_STALE && f != NULL && card_hold()) { /* the handle closes under the lock
                     that opened it; the file itself stays - the posted ONE job overwrites it */
        fclose(f);
        f = NULL;
        card_release();
        fx_yield();
    }
    if (fail == GAL_PLANE_STALE) *stale = true;

    size_t off = 0, left = quick ? GAL_PEEK_PAYLOAD : (size_t)ORB_GAL_PAYLOAD;
    int aborted = 0;
    if (!fail) {                                        /* §4.4: past the header, into the head */
        int seeked = 0;
        if (card_hold()) {
            seeked = fseek(f, ORB_GAL_HDR_BYTES, SEEK_SET) == 0;
            card_release();
            fx_yield();
        }
        if (!seeked) fail = GAL_PLANE_READ;
    }
    while (!fail && !aborted && left > 0) {     /* the engine's rhythm: hold, piece, release,
                                                    a tick, and only then the between-pieces look */
        const size_t want = left > GAL_PLANE_PIECE ? GAL_PLANE_PIECE : left;
        size_t got = 0;
        gal_yield_page();               /* ruling 28 revised: between pieces, never inside one */
        const int64_t t_hold0 = (int64_t)fx_clock();
        const bool held = card_hold();
        const int64_t t_read0 = (int64_t)fx_clock();
        if (held) got = fread(buf, 1, want, f);
        gal_pl_read_us += (int64_t)fx_clock() - t_read0;
        if (held) card_release();
        gal_pl_hold_us += (int64_t)fx_clock() - t_hold0;
        if (held) fx_yield();
        if (got != want) { fail = GAL_PLANE_READ; break; } /* the row stands READY: the file
                                                is there, the card was not — the next ask retries */
        const int64_t t_copy0 = (int64_t)fx_clock();
        memcpy((uint8_t *)plane + off, buf, want);   /* the payload lands at the plane's head,
                                                        where §4.5's expand reads it from */
        gal_pl_copy_us += (int64_t)fx_clock() - t_copy0;
        off += want;
        left -= want;
        if (left > 0 && !gal_plane_still_mine(slot, seq)) aborted = 1;
    }
    if (f != NULL && card_hold()) {            /* the close, under its own decision: a pulled
                                                    card simply lets the handle go */
        fclose(f);
        card_release();
        fx_yield();
    }
    if (!fail && !aborted) {
        const int64_t t_exp0 = (int64_t)fx_clock();
        if (!quick)
            orb_disc_expand_inplace((uint8_t *)plane, ORB_GAL_SIDE); /* §4.5: the cut undone where
                                             it lies; the corners read black as they always did */
        else {      /* gal6 §3: the peek's disc, the peek's square, the panel's square — the
                     * glass's end state is the same shape the sharp read leaves: the strided
                     * 466 the descriptor reads, soft where the plate would be crisp. */
            orb_disc_expand_inplace((uint8_t *)plane, GAL_PEEK_SIDE);
            gal_peek_double((uint16_t *)plane, GAL_PEEK_SIDE);
        }
        gal_pl_expand_us += (int64_t)fx_clock() - t_exp0;
    }
    PB_HEAP_FREE(buf);                        /* §7's one buffer, back whatever the read decided */
    if (aborted) *gone = true;
    return fail;
}

/* One PLANE job, served exactly as design §4 numbers the steps: re-check, gate, the
 * file bounded by its own size and header, the payload in the engine's pieces with an
 * abandon look between them, the expand in place, the answer. The pass may run before,
 * between or after this; neither starves the other beyond one of them. */
static void gal_plane_serve(uint8_t slot, uint32_t seq)
{
    if (slot >= GAL_PLANE_SLOTS) return;
    gal_plane_t *e = &gal_plane[slot];
    char key[ORB_GAL_KEY_HEX + 1], name[ORB_GAL_NAME_MAX];
    uint32_t esize = 0;
    void *plane = NULL;
    bool quick = false;
    const uint32_t ep_now = gal_epoch_now();             /* outside pl, as at the ask */
    uint32_t ep_ask = 0;

    pl_lock();
    if (e->state == ORB_PHOTO_PLANE_ABANDON) {           /* §4.1: done at the dequeue, and the
                                                            card never hears of it */
        e->state = ORB_PHOTO_PLANE_FREE;
        pl_unlock();
        return;
    }
    if (e->state != ORB_PHOTO_PLANE_BUSY || e->seq != seq) {   /* re-armed: the newer ask owns
                                                        the entry, and its own job serves it */
        pl_unlock();
        return;
    }
    memcpy(key, e->key, sizeof key);
    memcpy(name, e->name, sizeof name);
    esize = e->size;
    plane = e->plane;
    quick = e->quick != 0;                               /* gal6 §3: which file this entry is owed */
    ep_ask = e->epoch;
    pl_unlock();

    if (ep_ask != ep_now) {                              /* §71: asked of another owner's tree */
        gal_plane_result(slot, seq, ORB_PHOTO_PLANE_FAIL, GAL_PLANE_STALE);
        return;
    }

    if (!orb_sd_mounted() || orb_sd_usb_owned()) {       /* §4.2, ruling 16: the state is the
                                                            answer, never a spin on the queue */
        gal_plane_result(slot, seq, ORB_PHOTO_PLANE_FAIL, GAL_PLANE_NOCARD);
        return;
    }

    /* gal6 §4: one job's four instruments, from nothing. gal6 §3: a quick ask reads the .peek
     * and, if that file is not there to read, the plate beside it — same job, same plane, and
     * an answer of OK either way. A glance with no quick look is a photo shown a moment late. */
    gal_pl_hold_us = gal_pl_read_us = gal_pl_copy_us = gal_pl_expand_us = 0;
    bool stale = false, gone = false;
    int fail = gal_plane_read(slot, seq, quick, plane, key, esize, &stale, &gone);
    if (quick && fail && !gone)
        fail = gal_plane_read(slot, seq, false, plane, key, esize, &stale, &gone);

    if (gal_epoch_now() != ep_ask) {                     /* §71: the owner moved during the read:
                     the plane is the old tree's, and the stale flip below would mark a row of
                     the same name in the new owner's index */
        gal_plane_result(slot, seq, ORB_PHOTO_PLANE_FAIL, GAL_PLANE_STALE);
        return;
    }

    if (stale && !gone) {                     /* §4.3's flip, under the index mutex and nowhere
                     else: PENDING with fails cleared, the gen where orb_photo_gen() reads it.
                     Once per job, whichever file asked for it: a stale pair costs one re-render
                     (gal6 §3: the conversion writes the .disc and the .peek together) */
        ix_lock();
        const uint32_t at = gal_find_name(&gal_ix, name);
        const bool found = at < gal_ix.count;
        if (found) {
            gal_row_re(gal_ix.rows + at, name, esize, GAL_PENDING, GAL_R_NONE, 0);
            gal_ix.generation++;
        }
        ix_unlock();
        if (found) {                    /* the worker's own re-render policy, reached from inside
                                           the worker: a stale file heals itself */
            const int ps = gal_slot_take(name);
            if (ps >= 0) gal_job(GAL_JOB_ONE, (uint8_t)ps);
        }
    }
    gal_plane_result(slot, seq,
                     gone ? ORB_PHOTO_PLANE_FREE
                          : fail ? ORB_PHOTO_PLANE_FAIL : ORB_PHOTO_PLANE_OK, fail);
}

#ifdef ORB_PHOTO_HOST_TEST
/* ---- the fixture's stand-ins for the device half: a recorded queue, a bounded index,
 *      the plane square the driver seeds and reads back, and the started flag. */
static gal_row_t fx_ix_rows[16];
static gal_album_t fx_ix_albums[ORB_GAL_ALBUM_MAX];
static uint8_t fx_plane[ORB_GAL_SIDE * ORB_GAL_SIDE * 2u];    /* one square, calloc-once black */
typedef struct { uint8_t kind, slot; uint32_t seq; } fx_job_t;
static fx_job_t fx_jobs[24];
static int fx_njobs;
int orb_fx_qfull;                                          /* the recorder drops every post */

static void gal_job(uint8_t kind, uint8_t slot) { gal_job_send(kind, slot, ++gal_pass_seq); }

static bool gal_job_send(uint8_t kind, uint8_t slot, uint32_t seq)
{
    if (orb_fx_qfull) return false;               /* the dropped item, exactly as the device's
                                                     debug line says it is dropped */
    if (fx_njobs < (int)(sizeof fx_jobs / sizeof fx_jobs[0]))
        fx_jobs[fx_njobs++] = (fx_job_t){ .kind = kind, .slot = slot, .seq = seq };
    return true;
}

/* The lease, as the suite drives it. `zero` is the boot the first check starts from (never
 * renewed, nothing counted, the clock at the µs named); `witness` is one line holding all six
 * numbers the checks read, and the fake lock counts a piece taken while the lease was live —
 * the shape ruling 28's revision turns on, that the wait comes between pieces, never inside
 * one. */
void orb_fx_page_zero(unsigned long long now_us)
{
    orb_fx_page_us = now_us;
    orb_fx_page_waits = 0;
    orb_fx_page_keep = 0;
    orb_fx_page_stop = 0;
    orb_fx_lock_live = 0;
    gal_page_us = INT64_MIN / 2;
    gal_dbg_yield_ms = 0;
    gal_dbg_yields_page = 0;
}

void orb_fx_page_witness(char *out, size_t n)
{
    snprintf(out, n, "yield_ms=%u yields=%u waits=%llu keep=%d stop=%llu locklive=%d pageus=%llu",
             (unsigned)gal_dbg_yield_ms, (unsigned)gal_dbg_yields_page, orb_fx_page_waits,
             orb_fx_page_keep, orb_fx_page_stop, orb_fx_lock_live, orb_fx_page_us);
}

/* §71: the fixture's photo app — owner asked and applied at once, as the worker would. */
void orb_fx_owner_force(const char *slug)
{
    snprintf(gal_owner, sizeof gal_owner, "%s", slug ? slug : "");
    const bool ok = gal_dirs_set(slug && slug[0] ? slug : NULL);
    snprintf(gal_applied, sizeof gal_applied, "%s", ok ? slug : "");
    gal_claimed[0] = gal_deferred[0] = '\0';
    gal_deferred_set = false;
}

/* §71: one line of the owner state for the suite — every field the checks read. */
int orb_fx_glass_photo;
extern int orb_fx_tallies_resets, orb_fx_tree_frees, orb_fx_conv_stop;
void orb_fx_owner_state(char *out, size_t n)
{
    snprintf(out, n, "owner=%s applied=%s claimed=%s deferred=%s epoch=%u gen=%u count=%u "
                     "albums=%u sel=%d dir=%s jobs=%d last=%d prev=%d convstop=%d frees=%d resets=%d",
             gal_owner[0] ? gal_owner : "-", gal_applied[0] ? gal_applied : "-",
             gal_claimed[0] ? gal_claimed : "-", gal_deferred_set ? gal_deferred : "-",
             (unsigned)gal_epoch, (unsigned)gal_ix.generation, (unsigned)gal_ix.count,
             (unsigned)gal_ix.album_n, (int)gal_sel_album, gal_dir_orig[0] ? gal_dir_orig : "-",
             fx_njobs, fx_njobs > 0 ? fx_jobs[fx_njobs - 1].kind : -1,
             fx_njobs > 1 ? fx_jobs[fx_njobs - 2].kind : -1,
             orb_fx_conv_stop, orb_fx_tree_frees, orb_fx_tallies_resets);
}

int orb_fx_cold(void) { return orb_fx_cold_locks; }

void orb_fx_plane_start(void)
{
    orb_fx_started = 1;
    memset(gal_plane, 0, sizeof gal_plane);
    memset(gal_pending_state, 0, sizeof gal_pending_state);
    memset(gal_pending_name, 0, sizeof gal_pending_name);
    gal_sel_album = 0;                               /* the selection is the fixture's to keep */
    gal_sel_gen = 0;
    memset(&gal_ix, 0, sizeof gal_ix);
    gal_ix.rows = fx_ix_rows;
    gal_ix.albums = fx_ix_albums;                  /* the fixture's table: the root album alone */
    gal_ix.album_n = 1;
    gal_ix.cap = 16;
    gal_ix.generation = 7;
    gal_pass_seq = 0;
    fx_njobs = 0;
    orb_fx_mounted = 1; orb_fx_usb = 0; orb_fx_qfull = 0;
    orb_fx_pl_ab_slot = -1; orb_fx_pl_ab_after = 0;
    orb_fx_locks = orb_fx_unlocks = orb_fx_yields = 0; orb_fx_yield_viol = 0;
    orb_fx_page_zero(1000000ull);               /* a boot with no page on it (gal8-1) */
}

int orb_fx_ix_set(int gen, const char *spec)   /* name,size,key,status,reason,fails[,album]; ... */
{
    uint32_t n = 0;
    const char *p = spec;
    while (p && *p && n < sizeof fx_ix_rows / sizeof fx_ix_rows[0]) {
        char nm[ORB_GAL_NAME_MAX], key[ORB_GAL_KEY_HEX + 1];
        unsigned size, st, rs, fl, al = 0;
        int used = 0;
        if (sscanf(p, "%55[^,],%u,%12[^,],%u,%u,%u%n", nm, &size, key, &st, &rs, &fl, &used) != 6)
            break;
        {                                        /* gal7-2: the optional 7th field is the album */
            const char *q = p + used;
            int used2 = 0;
            if (sscanf(q, ",%u%n", &al, &used2) == 1 && used2 > 0) used += used2;
            else al = 0;
        }
        nm[ORB_GAL_NAME_MAX - 1] = 0;
        key[ORB_GAL_KEY_HEX] = 0;
        memset(&fx_ix_rows[n], 0, sizeof fx_ix_rows[n]);
        snprintf(fx_ix_rows[n].name, sizeof fx_ix_rows[n].name, "%s", nm);
        fx_ix_rows[n].size = size;
        snprintf(fx_ix_rows[n].key, sizeof fx_ix_rows[n].key, "%s", key);
        fx_ix_rows[n].status = (uint8_t)st;
        fx_ix_rows[n].reason = (uint8_t)rs;
        fx_ix_rows[n].fails = (uint8_t)fl;
        fx_ix_rows[n].album = (uint8_t)al;
        n++;
        p += used;
        if (*p == ';') p++;
    }
    ix_lock();
    gal_ix.count = n;
    gal_ix.generation = (uint32_t)gen;
    ix_unlock();
    return (int)n;
}

/* The fixture's album table: names separated by ';', slot 0 stays the root's
 * empty name whatever the spec says. Answers the filled count, refusals included. */
int orb_fx_ix_albums_set(const char *spec)
{
    gal_album_t staged[ORB_GAL_ALBUM_MAX];
    uint32_t n = 1;
    memset(staged, 0, sizeof staged);
    if (spec != NULL && *spec && strcmp(spec, "-") != 0) {
        const char *p = spec;
        while (p != NULL && *p != '\0') {
            const char *sep = strchr(p, ';');
            const size_t len = sep != NULL ? (size_t)(sep - p) : strlen(p);
            char nm[ORB_GAL_NAME_MAX];
            if (len >= ORB_GAL_NAME_MAX) return -1;
            memcpy(nm, p, len);
            nm[len] = 0;
            const int at = orb_fx_albums_merge(staged, &n, nm);
            if (at < 0) return at;
            p = sep != NULL ? sep + 1 : NULL;
        }
    }
    ix_lock();
    memcpy(gal_ix.albums, staged, sizeof staged);
    gal_ix.album_n = n;
    ix_unlock();
    return (int)n;
}

/* Name of fixture album `id` ("" for the root), for the suite's witness lines. */
void orb_fx_ix_album(int id, char *out, size_t n)
{
    if (id < 0 || (uint32_t)id >= gal_ix.album_n) { snprintf(out, n, "-"); return; }
    snprintf(out, n, "%s", gal_ix.albums[id].name);
}

void orb_fx_ix_row(int i, char *out, size_t n)
{
    if (i < 0 || (uint32_t)i >= gal_ix.count) { snprintf(out, n, "-"); return; }
    const int at = snprintf(out, n, "%s,%u,%u,%u,%u", gal_ix.rows[i].name,
                            (unsigned)gal_ix.rows[i].size,
                            (unsigned)gal_ix.rows[i].status, (unsigned)gal_ix.rows[i].reason,
                            (unsigned)gal_ix.rows[i].fails);
    if (at > 0 && gal_ix.rows[i].album && (size_t)at + 1 < n)   /* gal7-2: only when it moved */
        snprintf(out + at, n - (size_t)at, ",%u", (unsigned)gal_ix.rows[i].album);
}

/* gal7-2 §2: merge NAME into the fixture's live table, so the suite can watch the
 * slot the name lands in, the duplicate that does not move, and the two refusals. */
int orb_fx_ix_amerge(const char *name)
{
    ix_lock();
    const int id = orb_fx_albums_merge(gal_ix.albums, &gal_ix.album_n, name);
    ix_unlock();
    return id;
}

/* gal7 §2.2: run the migration's apply half on the fixture index, as if the load
 * had refused a format-1 cache and found no folders under it. */
void orb_fx_ix_migrate(int fmt)
{
    ix_lock();
    gal_ix.format = (uint32_t)fmt;
    orb_fx_migration_apply(&gal_ix);
    ix_unlock();
}

/* One witness line for the fixture index as it stands now (gal7 §2.2). */
void orb_fx_ix_state(char *out, size_t n)
{
    snprintf(out, n, "fmt=%u an=%u count=%u r0al=%d",
             (unsigned)gal_ix.format, (unsigned)gal_ix.album_n, (unsigned)gal_ix.count,
             gal_ix.count ? (int)gal_ix.rows[0].album : -1);
}

static const orb_photo_row_t *fx_row_at(int i)
{
    static orb_photo_row_t none;
    if (i >= 0 && (uint32_t)i < gal_ix.count) return gal_ix.rows + i;
    memset(&none, 0, sizeof none);                     /* a row the cache could not name */
    snprintf(none.name, sizeof none.name, "none.jpg");
    snprintf(none.key, sizeof none.key, "zzzzzzzzzzzz");
    none.size = 1;
    return &none;
}

int orb_fx_planereq(int slot, int rowi, int mode)
{
    if (mode == 1) return orb_photo_plane_request(slot, NULL, fx_plane);
    if (mode == 2) return orb_photo_plane_request(slot, fx_row_at(rowi), NULL);
    if (mode == 3) return orb_photo_plane_request_quick(slot, fx_row_at(rowi), fx_plane);
    return orb_photo_plane_request(slot, fx_row_at(rowi), fx_plane);
}

/* the amended ruling 15's four instruments, as the last serve left them (µs, fake clock) */
void orb_fx_plane_timing(unsigned long long *hold, unsigned long long *read,
                         unsigned long long *copy, unsigned long long *expand)
{
    *hold = (unsigned long long)gal_pl_hold_us;
    *read = (unsigned long long)gal_pl_read_us;
    *copy = (unsigned long long)gal_pl_copy_us;
    *expand = (unsigned long long)gal_pl_expand_us;
}

void orb_fx_plane_info(int slot, char *out, size_t n)
{
    if (slot < 0 || slot >= GAL_PLANE_SLOTS) { snprintf(out, n, "slot=-1"); return; }
    pl_lock();
    const gal_plane_t *e = &gal_plane[slot];
    snprintf(out, n, "slot=%d state=%u why=%u seq=%u size=%u key=%s name=%s mine=%d quick=%u",
             slot, (unsigned)e->state, (unsigned)e->why, (unsigned)e->seq, (unsigned)e->size,
             e->key, e->name, e->plane == (void *)fx_plane, (unsigned)e->quick);
    pl_unlock();
}

void orb_fx_plane_seed(unsigned v) { memset(fx_plane, (int)(v & 0xffu), sizeof fx_plane); }

void orb_fx_plane_row0(const char *path)
{
    FILE *fp = fopen(path, "wb");
    if (fp == NULL) return;
    fwrite(fx_plane, 1, ORB_GAL_SIDE * 2u, fp);        /* the whole first row, corners and all */
    fclose(fp);
}

int orb_fx_plane_serve_next(unsigned *seq_out)         /* the worker loop's PLANE arm, told */
{
    for (int i = 0; i < fx_njobs; i++) {
        if (fx_jobs[i].kind != GAL_JOB_PLANE) continue;
        const uint8_t slot = fx_jobs[i].slot;
        *seq_out = fx_jobs[i].seq;
        for (int j = i + 1; j < fx_njobs; j++) fx_jobs[j - 1] = fx_jobs[j];
        fx_njobs--;
        gal_plane_serve(slot, *seq_out);
        return (int)slot;
    }
    return -1;
}

int orb_fx_job_take(int *kind, int *slot, unsigned *seq)
{
    if (fx_njobs == 0) return 0;
    *kind = fx_jobs[0].kind;
    *slot = fx_jobs[0].slot;
    *seq = fx_jobs[0].seq;
    for (int j = 1; j < fx_njobs; j++) fx_jobs[j - 1] = fx_jobs[j];
    fx_njobs--;
    return 1;
}
#endif  /* ORB_PHOTO_HOST_TEST */

/* gal6 §6: the heal and its two counters live on the neutral ground both builds
 * compile: the device worker calls the heal from the pass, the host suite calls it
 * straight, and the worker's arm publishes what it counted. */
static volatile uint32_t gal_dbg_peeks, gal_dbg_peek_ms;

/* ---- gal6 §6: healing the quick look ---------------------------------------------------
 * A .peek is derived, never authoritative: the plate and the index are the truth, so a quick
 * look that is missing, the wrong size, unsigned, or signed by another photo is simply written
 * again from the plate on hand — no re-decode, no re-render, nothing to retry at the row.
 *
 * The work is the plane read's own shape seen from the other side: the boundary under one lap,
 * the payload in the engine's pieces with a tick between them, then the expand, the box-down,
 * the cut, and a write that lands whole by rename or not at all (pb_write's temp+rename and its
 * write-window gate, which is what keeps a USB minute and a teardown from leaving half a file).
 * Answers 1 when the quick look is on the card, 0 when nothing was written for any reason — a
 * row that owes a quick look and cannot get one now owes one on the next pass too. */
int orb_photo_peek_heal(const char *key, uint32_t size)
{
    char disc[192], peek[192];
    uint8_t hdr[ORB_GAL_HDR_BYTES];
    gal_hdr_fields hf;
    uint8_t *buf = NULL;
    uint16_t *sq = NULL, *pk = NULL;
    FILE *f = NULL;
    int64_t t_wr = 0;
    int wrote = 0;

    if (!orb_photo_cache_path(gal_applied, key, ".disc", disc, sizeof disc) ||
        !orb_photo_cache_path(gal_applied, key, ".peek", peek, sizeof peek)) return 0;

    const int64_t t0 = (int64_t)fx_clock();

    /* One stat first, because that is the common case: the quick look is already there, whole,
     * under a header of its own, and the pass moves on having spent one file's metadata lap. */
    int owed = 1;
    gal_yield_page();                                /* ruling 28 revised: the page goes first */
    if (card_hold()) {
        struct stat st;
        owed = !(stat(peek, &st) == 0 && S_ISREG(st.st_mode) &&
                 gal_peek_fits((uint64_t)st.st_size));
        card_release();
        fx_yield();
    } else return 0;                                   /* the card is gone: nothing is owed to it */
    if (!owed && card_hold()) {       /* the right size is not yet the right file: a whole-sized
                                       * .peek with a dead signature is a foreign file under this
                                       * name, and the pass that trusts it shows garbage forever */
        FILE *pf = fopen(peek, "rb");
        uint8_t ph[ORB_GAL_HDR_BYTES];
        owed = !(pf != NULL && fread(ph, 1, ORB_GAL_HDR_BYTES, pf) == ORB_GAL_HDR_BYTES &&
                 gal_peek_hdr_parse(ph, &hf) && hf.size == size);
        if (pf != NULL) fclose(pf);
        card_release();
        fx_yield();
    }
    if (!owed) return 0;

    int ok = 0;
    if (card_hold()) {                                 /* §4.3's boundary, the plate's own */
        struct stat st;
        ok = stat(disc, &st) == 0 && S_ISREG(st.st_mode) &&
             gal_disc_fits((uint64_t)st.st_size);
        if (ok) {
            f = fopen(disc, "rb");
            ok = f != NULL &&
                 fread(hdr, 1, ORB_GAL_HDR_BYTES, f) == ORB_GAL_HDR_BYTES &&
                 gal_disc_hdr_parse(hdr, &hf) && hf.size == size;
            if (!ok && f != NULL) { fclose(f); f = NULL; }
        }
        card_release();
        fx_yield();
    }
    if (ok && card_hold()) {                           /* past the header, into the payload */
        ok = fseek(f, ORB_GAL_HDR_BYTES, SEEK_SET) == 0;
        card_release();
        fx_yield();
    }
    if (!ok) return 0;

    /* No room is not a failure: the plate stands READY, the row keeps its status, and the next
     * pass asks the card again. 435 KB for the square, 128 KB for the piece, 106 KB for the
     * quick look — the same PSRAM a conversion is comfortable holding, minus its sums. */
    buf = PB_HEAP(1, GAL_PLANE_PIECE);
    sq = PB_HEAP(1, (size_t)ORB_GAL_SIDE * ORB_GAL_SIDE * 2);
    pk = PB_HEAP(1, (size_t)GAL_PEEK_SQUARE * 2);
    if (buf && sq && pk) {
        size_t off = 0, left = ORB_GAL_PAYLOAD;
        while (left > 0) {
            const size_t want = left > GAL_PLANE_PIECE ? GAL_PLANE_PIECE : left;
            size_t got = 0;
            gal_yield_page();               /* ruling 28 revised: one wait per piece, from here */
            if (card_hold()) {
                got = fread(buf, 1, want, f);
                card_release();
                fx_yield();
            }
            if (got != want) { ok = 0; break; }
            memcpy((uint8_t *)sq + off, buf, want);
            off += want;
            left -= want;
        }
    } else ok = 0;
    if (f != NULL) {
        if (card_hold()) {
            fclose(f);
            card_release();
            fx_yield();
        }
        f = NULL;
    }
    if (ok) {
        orb_disc_expand_inplace((uint8_t *)sq, ORB_GAL_SIDE);   /* the plate's §4.5, then the
                                                    box-down, the cut, and a header of its own */
        uint8_t phdr[ORB_GAL_HDR_BYTES];
        gal_peek_hdr_pack(phdr, &hf);
        if (gal_peek_box_down(sq, pk, GAL_PEEK_SQUARE) &&
            gal_peek_cut(pk) == GAL_PEEK_PAYLOAD)
            wrote = pb_write(peek, phdr, pk, GAL_PEEK_PAYLOAD, &t_wr) ? 1 : 0;
    }
    PB_HEAP_FREE(buf); PB_HEAP_FREE(sq); PB_HEAP_FREE(pk);
    gal_dbg_peek_ms += (uint32_t)(((int64_t)fx_clock() - t0 + t_wr) / 1000);
    if (wrote) gal_dbg_peeks++;
    return wrote;
}

/* ---- gal8 (owner, 2026-11-20): the thumbnail sheet, cache/thumbs.bin -------------------
 * Every READY photo's 96 px thumbnail as a small JPEG in one append-only file (the record format
 * is orb_photo_fmt.h's), so the phone's page loads them all in one request: a .th is 18 KB and
 * one FAT open in a directory of five files a photo, and the card reads ~570 KB/s.
 *
 * Nothing is rebuilt as a job of its own. The table below is the file's directory (key, offset,
 * length of each key's last record), read once after a boot or a remount by stepping over the
 * bodies; a READY row the table does not hold is healed by the pass that meets it — its .th read,
 * encoded, appended — which covers a fresh conversion, a moved photo (a new path is a new key)
 * and every photo from before the sheet alike; a re-conversion forgets its key first, so the new
 * crop's thumbnail is appended and the last record wins. Dead records (deleted, moved, re-cropped)
 * stay until they are the larger part of a file worth rewriting, and then one pass copies the
 * live ones to a temp file and renames it over. The page reads whatever is there and keeps the
 * last record per key that its list still names. */
typedef struct { char key[ORB_GAL_KEY_HEX + 1]; uint32_t off; uint16_t len; } gal_sheet_ent_t;
#define GAL_SHEET_LEAF   "thumbs.bin"
#define GAL_SHEET_TMP    "thumbs.tmp"
#define GAL_SHEET_QUAL   70
#define GAL_SHEET_SLACK  (128u * 1024u)    /* dead bytes worth a rewrite, and more than the live */
static gal_sheet_ent_t *gal_sheet;         /* PSRAM, ORB_GAL_MAX_FILES entries */
static uint32_t gal_sheet_n, gal_sheet_end, gal_sheet_dead;
static bool     gal_sheet_loaded;
static volatile uint32_t gal_dbg_sheet_heals;

/* The sheet's own name in the cache directory, through the one path builder (the host fixture
 * maps it onto its card as it maps every cache file): "thumbs.bin", or "thumbs.tmp" mid-rewrite. */
static bool sheet_path(const char *leaf, char *out, size_t cap)
{
    orb_file_src_t src;
    memset(&src, 0, sizeof src);
    snprintf(src.dir, sizeof src.dir, "%s", gal_dir_cache);
    snprintf(src.ext, sizeof src.ext, "%s", strcmp(leaf, GAL_SHEET_TMP) == 0 ? ".tmp" : ".bin");
    src.max_entries = ORB_GAL_MAX_FILES;
    return orb_files_path(&src, "thumbs", out, cap);
}

static int sheet_find(const char *key)
{
    for (uint32_t i = 0; i < gal_sheet_n; i++)
        if (memcmp(gal_sheet[i].key, key, ORB_GAL_KEY_HEX) == 0) return (int)i;
    return -1;
}

/* A remount or a rewrite starts the directory over; the next load reads the file again. */
static void sheet_reset(void)
{
    gal_sheet_loaded = false;
    gal_sheet_n = gal_sheet_end = gal_sheet_dead = 0;
}

/* One record's header read and its body stepped over, the table told: false at the end of the
 * good part (a header that does not parse, or a body the file does not hold). Under a hold. */
static bool sheet_take(FILE *f, uint32_t *off)
{
    uint8_t h[ORB_GAL_SHEET_HDR];
    char key[ORB_GAL_KEY_HEX + 1];
    uint16_t len = 0;
    if (fread(h, 1, sizeof h, f) != sizeof h || !gal_sheet_rec_parse(h, key, &len)) return false;
    if (fseek(f, len, SEEK_CUR) != 0) return false;
    const long at = ftell(f);
    if (at < 0 || (uint32_t)at != *off + ORB_GAL_SHEET_HDR + len) return false;   /* a cut body */
    const int i = sheet_find(key);
    if (i >= 0) {
        gal_sheet_dead += ORB_GAL_SHEET_HDR + gal_sheet[i].len;
        gal_sheet[i].off = *off;
        gal_sheet[i].len = len;
    } else if (gal_sheet_n < ORB_GAL_MAX_FILES) {
        memcpy(gal_sheet[gal_sheet_n].key, key, sizeof key);
        gal_sheet[gal_sheet_n].off = *off;
        gal_sheet[gal_sheet_n].len = len;
        gal_sheet_n++;
    }
    *off += ORB_GAL_SHEET_HDR + len;
    return true;
}

/* Read the directory, a walk batch of headers per hold with the page and a tick between, the way
 * the walk reads a folder. An append writes from where the good part ends. */
static bool sheet_load(void)
{
    if (gal_sheet_loaded) return true;
    if (gal_sheet == NULL) {
        gal_sheet = PB_HEAP(1, (size_t)ORB_GAL_MAX_FILES * sizeof *gal_sheet);
        if (gal_sheet == NULL) return false;
    }
    sheet_reset();
    char path[192];
    if (!sheet_path(GAL_SHEET_LEAF, path, sizeof path)) return false;
    FILE *f = NULL;
    if (!card_hold()) return false;
    f = fopen(path, "rb");
    card_release();
    uint32_t off = 0;
    bool more = f != NULL;                            /* no file yet: an empty sheet */
    while (more) {
        gal_yield_page();
        if (!card_hold()) { fclose(f); return false; }   /* the card went: load again later */
        for (int k = 0; more && k < ORB_GAL_WALK_BATCH; k++) more = sheet_take(f, &off);
        card_release();
        fx_yield();
    }
    if (f != NULL) {                                 /* the directory read's handle, under the card */
        if (card_hold()) { fclose(f); card_release(); }
    }
    gal_sheet_end = off;
    gal_sheet_loaded = true;
    return true;
}

/* A re-conversion's crop is a new thumbnail under the same key: forget it, and the heal appends. */
#ifdef ORB_PHOTO_HOST_TEST
void orb_fx_sheet_reset(void) { sheet_reset(); }   /* the suite's reboot of the directory */
#endif

void orb_photo_sheet_forget(const char *key)
{
    const int i = sheet_find(key);
    if (i < 0) return;
    gal_sheet_dead += ORB_GAL_SHEET_HDR + gal_sheet[i].len;
    gal_sheet[i] = gal_sheet[--gal_sheet_n];
}

/* The .th (96 x 96 RGB565) as a JPEG in out; its length, or 0. Its working memory is PSRAM. */
static int sheet_encode(const uint16_t *th, uint8_t *out, int cap)
{
    jpeg_enc_config_t ec = { 0 };
    ec.width = PB_TH; ec.height = PB_TH;
    ec.src_type = JPEG_PIXEL_FORMAT_RGB888;
    ec.subsampling = JPEG_SUBSAMPLE_420;
    ec.quality = GAL_SHEET_QUAL;
    s_jpeg_internal = false;
    jpeg_enc_handle_t h = NULL;
    if (jpeg_enc_open(&ec, &h) != JPEG_ERR_OK) return 0;
    const int bs = PB_TH * 16 * 3;
    uint8_t *blk = PB_HEAP(1, (size_t)bs);
    int len = 0;
    for (int by = 0; blk != NULL && by < PB_TH / 16; by++) {
        for (int y = 0; y < 16; y++)
            for (int x = 0; x < PB_TH; x++) {
                const uint16_t v = th[(by * 16 + y) * PB_TH + x];
                uint8_t *o = blk + ((size_t)y * PB_TH + (size_t)x) * 3;
                const uint8_t r = (uint8_t)((v >> 11) & 31), g = (uint8_t)((v >> 5) & 63),
                              b = (uint8_t)(v & 31);
                o[0] = (uint8_t)(r << 3 | r >> 2);
                o[1] = (uint8_t)(g << 2 | g >> 4);
                o[2] = (uint8_t)(b << 3 | b >> 2);
            }
        int n = 0;
        const jpeg_error_t e = jpeg_enc_process_with_block(h, blk, bs, out, cap, &n);
        if (e < JPEG_ERR_OK) { len = 0; break; }       /* an error; a block taken is positive */
        if (e == JPEG_ERR_OK && n > 0) len = n;            /* the frame's last block: the image */
    }
    PB_HEAP_FREE(blk);
    jpeg_enc_close(h);
    return (len > 0 && len < cap) ? len : 0;
}

/* One READY photo into the sheet: 1 appended, 0 nothing to do or not now (the next pass asks
 * again). Its .th must be whole; a photo whose .th is missing waits for its conversion. */
int orb_photo_sheet_heal(const char *key)
{
    if (!sheet_load() || sheet_find(key) >= 0) return 0;
    char th_path[192], path[192];
    if (!orb_photo_cache_path(gal_applied, key, ".th", th_path, sizeof th_path) ||
        !sheet_path(GAL_SHEET_LEAF, path, sizeof path)) return 0;
    const size_t th_bytes = (size_t)PB_TH * PB_TH * 2;
    uint16_t *th = PB_HEAP(1, th_bytes);
    uint8_t *jpg = PB_HEAP(1, ORB_GAL_SHEET_REC_MAX);
    int wrote = 0;
    if (th != NULL && jpg != NULL) {
        size_t got = 0;
        gal_yield_page();                                 /* ruling 28 revised: the page goes first */
        if (card_hold()) {
            FILE *f = fopen(th_path, "rb");
            if (f != NULL) {
                got = fread(th, 1, th_bytes, f);
                if (fgetc(f) != EOF) got = 0;             /* longer than a .th: not one */
                fclose(f);
            }
            card_release();
            fx_yield();
        }
        const int n = got == th_bytes ? sheet_encode(th, jpg, ORB_GAL_SHEET_REC_MAX) : 0;
        if (n > 0 && gal_sheet_n < ORB_GAL_MAX_FILES) {
            uint8_t h[ORB_GAL_SHEET_HDR];
            gal_sheet_rec_pack(h, key, (uint16_t)n);
            gal_yield_page();
            if (card_hold()) {
                FILE *f = fopen(path, "r+b");
                if (f == NULL) f = fopen(path, "wb");
                bool ok = f != NULL && fseek(f, (long)gal_sheet_end, SEEK_SET) == 0 &&
                          fwrite(h, 1, sizeof h, f) == sizeof h &&
                          fwrite(jpg, 1, (size_t)n, f) == (size_t)n;
                if (f != NULL && fclose(f) != 0) ok = false;
                card_release();
                fx_yield();
                if (ok) {
                    memcpy(gal_sheet[gal_sheet_n].key, key, ORB_GAL_KEY_HEX + 1);
                    gal_sheet[gal_sheet_n].off = gal_sheet_end;
                    gal_sheet[gal_sheet_n].len = (uint16_t)n;
                    gal_sheet_n++;
                    gal_sheet_end += ORB_GAL_SHEET_HDR + (uint32_t)n;
                    gal_dbg_sheet_heals++;
                    wrote = 1;
                } else {
                    sheet_reset();                        /* the file is not what we think: reread */
                }
            }
        }
    }
    PB_HEAP_FREE(th);
    PB_HEAP_FREE(jpg);
    return wrote;
}

/* Rewrite the sheet with only the records `live` keeps, when the dead are the larger part of a
 * file worth the I/O. live(key) answers whether a row still names the key. Answers 1 rewritten,
 * 0 not owed or not now. The temp file is the prune's to clear if a pass dies mid-way. */
int orb_photo_sheet_compact(bool (*live)(const char *key))
{
    if (!sheet_load()) return 0;
    uint32_t keep = 0, n_keep = 0;
    for (uint32_t i = 0; i < gal_sheet_n; i++)
        if (live(gal_sheet[i].key)) { keep += ORB_GAL_SHEET_HDR + gal_sheet[i].len; n_keep++; }
    const uint32_t dead = gal_sheet_end - keep;
    if (dead < GAL_SHEET_SLACK || dead < keep) return 0;
    char path[192], tmp[192];
    if (!sheet_path(GAL_SHEET_LEAF, path, sizeof path) || !sheet_path(GAL_SHEET_TMP, tmp, sizeof tmp))
        return 0;
    uint8_t *buf = PB_HEAP(1, ORB_GAL_SHEET_HDR + ORB_GAL_SHEET_REC_MAX);
    if (buf == NULL) return 0;
    bool ok = true;
    FILE *in = NULL, *out = NULL;
    if (card_hold()) {
        unlink(tmp);
        in = fopen(path, "rb");
        out = fopen(tmp, "wb");
        ok = in != NULL && out != NULL;
        card_release();
        fx_yield();
    } else ok = false;
    for (uint32_t i = 0; ok && i < gal_sheet_n; i++) {
        if (!live(gal_sheet[i].key)) continue;
        const size_t n = ORB_GAL_SHEET_HDR + gal_sheet[i].len;
        gal_yield_page();
        if (!card_hold()) { ok = false; break; }
        ok = fseek(in, (long)gal_sheet[i].off, SEEK_SET) == 0 && fread(buf, 1, n, in) == n &&
             fwrite(buf, 1, n, out) == n;
        card_release();
        fx_yield();
    }
    if (card_hold()) {
        if (in != NULL) fclose(in);
        if (out != NULL && fclose(out) != 0) ok = false;
        if (ok) { unlink(path); ok = rename(tmp, path) == 0; }
        if (!ok) unlink(tmp);
        card_release();
    }
    PB_HEAP_FREE(buf);
    sheet_reset();                                       /* the offsets moved: reread next time */
    return ok ? 1 : 0;
}

/* The device half's per-tree state, reset by a switch: the walk's tallies (under the ix lock)
 * and the crops table and hush (the worker's). The host build has stand-ins the suite counts. */
#ifdef ORB_PHOTO_HOST_TEST
int orb_fx_tallies_resets, orb_fx_tree_frees, orb_fx_conv_stop;
static void gal_tallies_reset_locked(void) { orb_fx_tallies_resets++; }
static void gal_tree_ram_free(void) { orb_fx_tree_frees++; }
static void gal_conv_stop(bool on) { orb_fx_conv_stop = on; }
#else
static void gal_tallies_reset_locked(void);
static void gal_tree_ram_free(void);
static void gal_conv_stop(bool on) { gal_conv_abort = on; }
#endif

/* ==================================================================== */
/* ---- the owner (§71.5): one photo app's tree at a time ---------------------------------- */

/* Is the app on the glass a photo app other than `slug`? The device asks the registry; the host
 * suite answers through its fixture. */
#ifdef ORB_PHOTO_HOST_TEST
extern int orb_fx_glass_photo;                 /* 0 none, 1 another photo app is on the glass */
static bool gal_glass_other(const char *slug) { (void)slug; return orb_fx_glass_photo != 0; }
#else
static bool gal_glass_other(const char *slug)
{
    const orb_app_t *a = orb_app_current();
    return a != NULL && a->slug != NULL && strcmp(a->slug, slug) != 0 &&
           (orb_svc_grants(a) & (1u << CAP_PHOTOS)) != 0;
}
#endif

static bool gal_slug_ok(const char *slug)
{
    char t[ORB_PHOTO_TREE_DIR_MAX];
    return orb_photo_tree_dir(t, sizeof t, slug, ORB_PHOTO_TREE_ORIGINALS);   /* the page rules' slug rule */
}

/* Under the ix lock: the served index emptied and stamped as another owner's (§71.5). */
static void gal_owner_set_locked(const char *slug)
{
    snprintf(gal_owner, sizeof gal_owner, "%s", slug ? slug : "");
    gal_ix.count = 0;
    gal_ix.album_n = 1;
    if (gal_ix.albums != NULL)
        memset(gal_ix.albums, 0, sizeof(gal_album_t) * (size_t)ORB_GAL_ALBUM_MAX);
    gal_sel_album = 0;
    gal_tallies_reset_locked();                /* the last walk's counts were the old tree's */
    gal_ix.generation++;                       /* the switch is a change every reader sees */
    gal_gen_floor = gal_ix.generation;
    gal_epoch++;
    gal_conv_stop(true);                       /* a conversion of the old tree stops */
}

bool orb_photo_use(const char *slug)
{
    if (!gal_slug_ok(slug) || !started()) return false;
    ix_lock();
    if (strcmp(gal_owner, slug) == 0) { ix_unlock(); return true; }
    if (gal_claimed[0] && strcmp(gal_claimed, slug) != 0) {
        snprintf(gal_deferred, sizeof gal_deferred, "%s", slug);   /* the latest ask wins */
        gal_deferred_set = true;
        ix_unlock();
        return false;
    }
    gal_owner_set_locked(slug);
    ix_unlock();
    (void)gal_job_send(GAL_JOB_USE, 0, ++gal_pass_seq);
    (void)gal_job_send(GAL_JOB_ALL, 0, ++gal_pass_seq);           /* the new tree's first pass */
    return true;
}

bool orb_photo_owner_is(const char *slug)
{
    if (slug == NULL || !slug[0] || !started()) return false;   /* no engine: nobody's index */
    ix_lock();
    const bool is = gal_owner[0] && strcmp(gal_owner, slug) == 0;
    ix_unlock();
    return is;
}

bool orb_photo_owner(char out[ORB_PHOTO_SLUG_MAX])
{
    if (!started()) { out[0] = '\0'; return false; }
    ix_lock();
    snprintf(out, ORB_PHOTO_SLUG_MAX, "%s", gal_owner);
    ix_unlock();
    return out[0] != '\0';
}

void orb_photo_forget(const char *slug)
{
    if (slug == NULL || !slug[0] || !started()) return;   /* the start picks from what is installed */
    ix_lock();
    if (gal_deferred_set && strcmp(gal_deferred, slug) == 0) gal_deferred_set = false;
    const bool owner = strcmp(gal_owner, slug) == 0;
    if (owner) gal_owner_set_locked("");       /* no owner: no pass is sent */
    ix_unlock();
    if (owner && started()) (void)gal_job_send(GAL_JOB_USE, 0, ++gal_pass_seq);
}

esp_err_t orb_photo_claim(const char *slug)
{
    if (!gal_slug_ok(slug)) return ESP_ERR_INVALID_ARG;
    if (!started()) return ESP_ERR_NO_MEM;
    ix_lock();
    const bool owner = strcmp(gal_owner, slug) == 0;
    ix_unlock();
    if (!owner && gal_glass_other(slug)) return ESP_ERR_INVALID_STATE;
    ix_lock();
    snprintf(gal_claimed, sizeof gal_claimed, "%s", slug);   /* from here a use of another waits */
    ix_unlock();
    if (!owner) (void)orb_photo_use(slug);
    for (int waited = 0;; waited += 20) {      /* the worker applies it between jobs */
        ix_lock();
        const bool applied = strcmp(gal_applied, slug) == 0 && strcmp(gal_owner, slug) == 0;
        ix_unlock();
        if (applied) return ESP_OK;
        if (waited >= ORB_PHOTO_CLAIM_WAIT_MS) break;
#ifdef ORB_PHOTO_HOST_TEST
        break;                                 /* one task: the suite applies jobs itself */
#else
        vTaskDelay(pdMS_TO_TICKS(20));
#endif
    }
    orb_photo_unclaim();
    return ESP_ERR_TIMEOUT;
}

void orb_photo_unclaim(void)
{
    if (!started()) return;                     /* no claim was ever granted */
    char next[ORB_PHOTO_SLUG_MAX] = "";
    ix_lock();
    gal_claimed[0] = '\0';
    if (gal_deferred_set) {
        snprintf(next, sizeof next, "%s", gal_deferred);
        gal_deferred_set = false;
    }
    const bool owed = strcmp(gal_applied, gal_owner) != 0;   /* a switch the window held off */
    ix_unlock();
    if (next[0]) (void)orb_photo_use(next);
    else if (owed && started()) (void)gal_job_send(GAL_JOB_USE, 0, ++gal_pass_seq);
}

/* The worker's half of a switch, between jobs: the tree's folders, and what RAM held of the old
 * tree, go; the applied owner is recorded last, which is what a claim waits on. */
static void gal_apply_owner(void)
{
    char want[ORB_PHOTO_SLUG_MAX];
    ix_lock();
    snprintf(want, sizeof want, "%s", gal_owner);
    /* §71: never under a route's window for another app. A forget of the claimed app (an
     * uninstall, an eject) lands here mid-request; the window keeps the tree it was granted and
     * orb_photo_unclaim posts this switch again. A claim for the wanted owner itself is what
     * waits on this apply, so that one goes ahead. */
    const bool held = gal_claimed[0] != '\0' && strcmp(gal_claimed, want) != 0;
    ix_unlock();
    if (held) return;
    gal_tree_ram_free();                       /* the old tree's crops table and hush */
    gal_sheet_loaded = false;                  /* the old tree's thumbnail directory */
    gal_sheet_n = gal_sheet_end = gal_sheet_dead = 0;
    const bool ok = gal_dirs_set(want[0] ? want : NULL);
    ix_lock();
    snprintf(gal_applied, sizeof gal_applied, "%s", ok ? want : "");
    gal_conv_stop(false);                      /* the next conversion is the new tree's */
    ix_unlock();
}

#ifdef ORB_PHOTO_HOST_TEST
void orb_fx_apply_owner(void) { gal_apply_owner(); }   /* the suite runs the USE job itself */
#endif

#ifndef ORB_PHOTO_HOST_TEST

/* ---- what the worker owns -------------------------------------------------------------
 * The queue item is 12 bytes and the queue holds 16 of them: a pass and a
 * served conversion are the only things anybody says to this task, and nobody
 * shouts at it more than that at once (design §3). */
#define GAL_LEAF_INDEX    "index.bin"
#define GAL_LEAF_CROPS    "crops.json"
#define GAL_PRUNE_CAP     256                             /* dead keys, one pass */
#define GAL_TASK_STACK    8192                            /* bytes, as the map's idiom */
#define GAL_PRIO          1                               /* below every UI task, the door's */
#define GAL_QUEUE_LEN     16
#define GAL_JOB_BYTES     12
#define GAL_SCRATCH_FLAGS (MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT)
#define GAL_TCB_FLAGS     (MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT)
/* Design §7's PSRAM gate: a conversion wants its disc buffer, its (c) and one
 * more preview-sized block, and the figure below is that sum with the index's
 * own record block added — the largest block a conversion ever plans around. The
 * worker asks before *every* conversion, not once per pass, because a failed or
 * partial one leaves fragmentation behind. */
#define GAL_SCRATCH_MIN   ((size_t)ORB_GAL_HDR_BYTES + ORB_GAL_PAYLOAD + 2u * ORB_GAL_PREV_MAX)
#define GAL_PSRAM_SLACK   ((size_t)96u * 1024u)
/* §70: a conversion out of the general heap leaves this much of its largest block behind, for
 * what the app on the glass asks for meanwhile (its downloads, its kept bodies' loads, its
 * screen buffers when the glass region is full). Measured on Gold, 2026-11-21: radar on the
 * glass and an upload converting took the heap's largest block to 32 KB; the conversion is a
 * background job, so it waits for the glass to change instead. */
#define GAL_GENERAL_FLOOR ((size_t)256u * 1024u)
/* The floor of free card space the gallery promises to leave (design §7). */
#define GAL_FREE_MIN      (8ull * 1024 * 1024)

static QueueHandle_t    gal_queue;
static StaticQueue_t    gal_queue_struct;
static uint8_t         *gal_queue_mem;                     /* PSRAM: 16 * 12 bytes */
static TaskHandle_t     gal_task;                          /* started() reads it, §4's guard */
static StaticTask_t    *gal_tcb;                           /* internal RAM, §7 */
static StackType_t     *gal_stack_mem;                     /* PSRAM */
static gal_row_t       *gal_rows;                          /* PSRAM: the index's records */
static gal_album_t     *gal_ix_albums;                     /* PSRAM: the index's album table (gal7-2) */
static char            *gal_prune_keys;                    /* PSRAM: dead keys, one pass */
static volatile uint32_t gal_unnamed;  /* the last whole walk's refused names (ruling 20) */
static gal_crop_ent_t   *gal_crops;                      /* PSRAM: this pass's crops table */
static int              gal_crops_n;
static bool             gal_crops_tried;                 /* the load ran; an empty table is its answer */
static uint32_t         gal_crops_logged_gen;            /* the mount we complained about */
static uint32_t         gal_refuse_logged_gen;             /* the mount we complained about */
static esp_timer_handle_t gal_timer;

/* The crops lock (design §4): a bool, not a mutex — a new mutex is internal RAM nobody may
 * spend (ruling 13) and this lock is only ever asked for by a pass, a route's save and a
 * route's list, all of which already share gal_ix_m for the index. The queue is the waiting,
 * and the mutex is never held across it: take = lock, look, mark, unlock, sleep a tick.
 * Crops first, card pieces inside: nothing here takes the card lock and then this one. */
static bool gal_crops_busy;

/* The hush (design §4): one held photo or every photo, with its deadline, and the two marks
 * a caller waits on — a pass running, and the name converting right now. All of it scalars and
 * two PSRAM name buffers: every read and write is under gal_ix_m, and gal_conv_abort — the
 * one thing pb_in reads without the lock — is written above and nowhere else. */
static bool             gal_hush_on;
static bool             gal_hush_all;
static int64_t          gal_hush_until_us;
static bool             gal_in_pass;
EXT_RAM_BSS_ATTR static char gal_hush_name[ORB_GAL_NAME_MAX];   /* the one held name (PSRAM, ruling 13) */
EXT_RAM_BSS_ATTR static char gal_conv_name[ORB_GAL_NAME_MAX];   /* "" while nothing converts */


/* the queue item: the kinds and the twelve bytes travel together (design §3) */
typedef struct {
    uint8_t  kind;
    uint8_t  slot;                        /* a ONE's pending-name slot, a PLANE's app slot */
    uint32_t seq;                         /* which request this stands for */
    uint32_t rsv;
} gal_job_t;
_Static_assert(sizeof(gal_job_t) == GAL_JOB_BYTES, "gal: the queue item is 12 bytes");

static bool gal_mount_changed(void);
static bool gal_pass(const char *only);
static bool gal_pass_run(const char *only);
static void gal_worker(void *arg);
static void gal_crops_free(void);
static void orb_photo_free(void);

/* Every card touch of a pass, and the one stat the API takes, come through
 * card_hold()/card_release(), now in the shared half above, and gal_job()/gal_job_send()
 * below.  The hold is short by construction — a batch of readdir, one stat, one
 * unlink group — which is the amendment's whole point: an API call or a theme
 * page read waits for a batch, never for a listing.  The card mutex is not
 * recursive, so nothing a hold calls may take it again; that is what the suite's
 * walk lint checks by text, and what the worker's shape keeps true. */

/* The mount generation a pass served last: a change is §3's second trigger, and the worker's
 * own sixty-second look is what notices one it was not told about. */
static uint32_t gal_served_gen;

/* a job, posted never blocked: the pass that will serve it is the same one the timer and
 * the mount ask for, and a full queue means the ask is already in there in some form.
 * A PLANE ask stamps its own seq — the entry and the item must carry the same one. */
static bool gal_wake;                 /* a WAKE is parked, and §6 collapses the duplicate */

static bool gal_job_send(uint8_t kind, uint8_t slot, uint32_t seq)
{
    const gal_job_t j = { .kind = kind, .slot = slot, .seq = seq };
    if (xQueueSend(gal_queue, &j, 0) != pdTRUE) {
        ESP_LOGD(TAG, "the queue is full: the next pass will do it anyway");
        return false;
    }
    if (kind == GAL_JOB_ALL) gal_wake = true;
    return true;
}

static void gal_job(uint8_t kind, uint8_t slot)
{
    if (kind == GAL_JOB_ALL && gal_wake) return;        /* fifty added files, one re-walk */
    gal_job_send(kind, slot, ++gal_pass_seq);
}

/* Put a ONE job back after the gate refused the pass: the slot it rode in on was freed when the
 * job was read, so it asks for a new one. A pending table that is full and a queue that is full
 * are the same thing from here — the ask is dropped, said, and the 600 s re-walk is what finds
 * the file again. */
static void gal_rejob_one(const char *name)
{
    const int slot = gal_slot_take(name);
    if (slot < 0) {
        ESP_LOGD(TAG, "the queue is full: the next pass will do it anyway");
        return;
    }
    gal_job(GAL_JOB_ONE, (uint8_t)slot);
}

/* the worker's own loop: a queue, and one pass per job. */
/* What the worker is doing, for /status?full=1's "photo" object: the job kind it is
 * inside plus one (0 = waiting), and counts since boot. A plane that never lands is
 * otherwise invisible from the LAN (Gold, 2026-11-19: a blank gallery, no log line). */
static volatile uint8_t  gal_dbg_now;
static volatile uint32_t gal_dbg_planes, gal_dbg_passes, gal_dbg_rejobs;
static volatile uint32_t gal_dbg_serve_ms, gal_dbg_serve_max, gal_dbg_pass_ms;
/* gal6 §4/§6: the last plane read's breakdown (the amended ruling 15's evidence), and the
 * pass's quick-look heals since boot. Four ms figures are ~60 bytes of the status object's
 * 320, which is why they are the last read rather than a running average. */
static volatile uint32_t gal_dbg_hold_ms, gal_dbg_read_ms, gal_dbg_copy_ms, gal_dbg_expand_ms;

int orb_photo_debug(char *b, size_t n)
{
    char st[GAL_PLANE_SLOTS + 1];
    for (int i = 0; i < GAL_PLANE_SLOTS; i++) st[i] = (char)('0' + gal_plane[i].state);
    st[GAL_PLANE_SLOTS] = 0;
    return snprintf(b, n, "\"worker\":%u,\"queued\":%u,\"planes\":%u,\"passes\":%u,"
                    "\"rejobs\":%u,\"serve_ms\":%u,\"serve_max\":%u,\"pass_ms\":%u,"
                    "\"hold_ms\":%u,\"read_ms\":%u,\"copy_ms\":%u,\"expand_ms\":%u,"
                    "\"peeks\":%u,\"peek_ms\":%u,\"sheet\":%u,\"sheet_heals\":%u,"
                    "\"yield_ms\":%u,\"yields_page\":%u,"
                    "\"plane_st\":\"%s\"", (unsigned)gal_dbg_now,
                    gal_queue ? (unsigned)uxQueueMessagesWaiting(gal_queue) : 0u,
                    (unsigned)gal_dbg_planes, (unsigned)gal_dbg_passes,
                    (unsigned)gal_dbg_rejobs, (unsigned)gal_dbg_serve_ms,
                    (unsigned)gal_dbg_serve_max, (unsigned)gal_dbg_pass_ms,
                    (unsigned)gal_dbg_hold_ms, (unsigned)gal_dbg_read_ms,
                    (unsigned)gal_dbg_copy_ms, (unsigned)gal_dbg_expand_ms,
                    (unsigned)gal_dbg_peeks, (unsigned)gal_dbg_peek_ms,
                    (unsigned)gal_sheet_n, (unsigned)gal_dbg_sheet_heals,
                    (unsigned)gal_dbg_yield_ms, (unsigned)gal_dbg_yields_page, st);
}

/* Ruling 28, as revised 2026-11-20: the lease itself — its state, its clock and the worker's
 * wait — lives above with the code that uses it, in the half both worlds compile. */

static void gal_worker(void *arg)
{
    (void)arg;
    for (;;) {
        gal_dbg_now = 0;
        gal_job_t job;
        /* sixty seconds of nothing is §3's fourth trigger, and the only thing it costs is a
         * counter: the mount answer that would wake a pass is a change in it. */
        if (xQueueReceive(gal_queue, &job, pdMS_TO_TICKS(60000)) != pdTRUE) {
            if (gal_mount_changed()) gal_job(GAL_JOB_ALL, 0);
            continue;
        }
        /* A ONE job's name comes out of the pending table, and its slot goes back, BEFORE the
         * pass runs (gal3 design §4): the pass is the longest thing that can happen to an ask,
         * and a crop saved and re-requested while one conversion is already running is a new
         * answer, not a duplicate of the one in flight. The free slot is what lets it queue. */
        if (job.kind == GAL_JOB_USE) {             /* §71: a switch, between jobs, never inside one */
            gal_apply_owner();
            continue;
        }
        char name[ORB_GAL_NAME_MAX];
        name[0] = 0;
        if (job.kind == GAL_JOB_ONE && job.slot < GAL_PENDING_MAX) {
            snprintf(name, sizeof name, "%s", gal_pending_name[job.slot]);
            gal_pending_state[job.slot] = 0;
        }
        if (job.kind == GAL_JOB_ALL) gal_wake = false;  /* served, or refused and put back */
        if (job.kind == GAL_JOB_PLANE) {   /* gal2 §4: the plane is served ahead of the pass —
                                            * the pass is long, a plane read is one file, and
                                            * neither starves the other beyond one of them */
            gal_dbg_now = (uint8_t)(job.kind + 1);
            const int64_t t0 = esp_timer_get_time();
            gal_plane_serve(job.slot, job.seq);
            gal_dbg_serve_ms = (uint32_t)((esp_timer_get_time() - t0) / 1000);
            if (gal_dbg_serve_ms > gal_dbg_serve_max) gal_dbg_serve_max = gal_dbg_serve_ms;
            /* gal6 §4: the same read's four parts, as the instruments left them. hold_ms and
             * read_ms together are the ruling's point — what a piece costs is mostly the hold
             * around it, which is why the piece grew and the read did not. */
            gal_dbg_hold_ms   = (uint32_t)(gal_pl_hold_us / 1000);
            gal_dbg_read_ms   = (uint32_t)(gal_pl_read_us / 1000);
            gal_dbg_copy_ms   = (uint32_t)(gal_pl_copy_us / 1000);
            gal_dbg_expand_ms = (uint32_t)(gal_pl_expand_us / 1000);
            gal_dbg_planes++;
            continue;
        }
        gal_dbg_now = (uint8_t)(job.kind + 1);
        gal_dbg_passes++;
        const int64_t tp = esp_timer_get_time();
        const bool passed = gal_pass(name[0] != 0 ? name : NULL);
        gal_dbg_pass_ms = (uint32_t)((esp_timer_get_time() - tp) / 1000);
        if (!passed) {
            gal_dbg_rejobs++;
            /* the gate closed the door: the job goes back, the task parks for three seconds
             * of no card work, and an upload in flight costs a wait and nothing else. A ONE job
             * needs a fresh slot to go back on — the one it came in on is free again, and may
             * already be holding the next ask. */
            if (name[0] != 0) gal_rejob_one(name);
            else if (xQueueSend(gal_queue, &job, 0) != pdTRUE) gal_wake = false;
            vTaskDelay(pdMS_TO_TICKS(3000));
            continue;
        }
    }
}

/* ---- the gate (design §3): the card is the gallery's, and only a card nobody
 * else wants to hold is ever touched.  Everything a pass does after this line
 * is the answer to that question. */
static bool gal_gate_open(void)
{
    const int64_t idle = orb_sd_write_idle_ms();          /* INT64_MAX/2 before the first write */
    const bool mounted = orb_sd_mounted();
    const bool usb     = orb_sd_usb_owned();
    const bool share   = orb_sd_share_held();
    const bool g = orb_fx_gate(mounted, usb, share,
                               (uint32_t)(idle < 0xffff0000 ? idle : 0xffff0000));
                              /* gal8-1: and no page term. The page's card pieces make the
                               * worker wait between its own pieces; they never close the pass's
                               * gate, which is what turned ruling 28 into a 12 s freeze. */
    if (!g) {
        static uint32_t last_log;
        const uint32_t now = (uint32_t)xTaskGetTickCount();
        if (now - last_log >= pdMS_TO_TICKS(60000)) {
            last_log = now;
            ESP_LOGD(TAG, "pass gate closed: %s%s%s idle %ums",
                     mounted ? "" : "unmounted ", usb ? "USB " : "", share ? "shared " : "",
                     (unsigned)idle);
        }
    }
    return g;
}

/* Has the card been re-mounted since the last pass?  That is §3's second trigger — it covers
 * a re-insert, an orb_sd_remount(), and the reboot that ends a USB window — and it is the one
 * thing worth checking without holding the card, so the worker's own sixty-second look costs
 * a counter read. */
static bool gal_mount_changed(void)
{
    const uint32_t gen = orb_sd_mount_gen();
    if (gen == gal_served_gen) return false;
    gal_served_gen = gen;
    gal_crops_free();                           /* the editor's file: reread it */
    sheet_reset();                              /* gal8: and the thumbnail sheet's directory */
    return true;
}

/* the cache's own index.bin and crops.json, by name */
static const char *gal_cache_file(char *buf, size_t n, const char *leaf)
{
    if (snprintf(buf, n, "%s/%s", gal_dir_cache, leaf) <= 0) return NULL;
    return buf;
}


/* the owner's tree, made once per pass (§71.2): its originals the walk opens, its .cache the
 * formats name, its .up the routes' temps use. orb_photo_ensure_dirs() takes the card lock
 * itself, so it runs outside a hold of ours. With no owner there is no tree: false, and the
 * pass touches no card path at all. */
static bool gal_ensure_dirs(void)
{
    if (!gal_applied[0] || !gal_dir_orig[0]) return false;
    orb_sd_ensure_store_dirs();                   /* the OS's own, the spec's Contract 3 */
    orb_photo_ensure_dirs(gal_applied);
    bool ok = true;
    if (card_hold()) {
        DIR *d = opendir(gal_dir_orig);               /* a probe: closed, never kept */
        if (d != NULL) {
            closedir(d);
        } else if (errno == ENOENT) {
            ok = mkdir(gal_dir_orig, 0777) == 0 || errno == EEXIST;
            if (!ok) ESP_LOGW(TAG, "%s could not be made: %d", gal_dir_orig, errno);
        }
        card_release();
    }
    return ok;
}

/* A card file, in pieces of at most GAL_READ_PIECE bytes: one hold to open it and fstat it, one
 * hold per piece, one hold to close it — ruling 15's shape, because a 340 KB crops.json under
 * one lock is a hundred milliseconds of card the dial cannot have. The size is the one the fstat
 * answered, so a file that grew or shrank between the pieces is refused rather than read half,
 * and so is a short read. NULL for "not there", "too big", "the card moved", "no room". */
#define GAL_READ_PIECE  32768
/* The same bound on the way out (gal3 design §4): crops.json is written in pieces of this
 * size, one hold each, the write noted before every one of them. */
#define GAL_WRITE_PIECE 32768
static uint8_t *gal_read_file(const char *leaf, size_t cap, size_t *len_out)
{
    uint8_t *buf = NULL;
    char path[192];
    *len_out = 0;
    if (gal_cache_file(path, sizeof path, leaf) == NULL) return NULL;
    FILE *f = NULL;
    size_t want = 0;
    if (card_hold()) {
        f = fopen(path, "rb");
        struct stat st;
        if (f != NULL && fstat(fileno(f), &st) == 0 && S_ISREG(st.st_mode) &&
            st.st_size > 0 && (size_t)st.st_size <= cap) {
            want = (size_t)st.st_size;
        } else if (f != NULL) {
            fclose(f);                             /* nothing to read, and no hold held for it */
            f = NULL;
        }
        card_release();
    }
    if (f == NULL) return NULL;
    buf = want > 0 ? (uint8_t *)heap_caps_malloc(want, GAL_SCRATCH_FLAGS) : NULL;
    size_t got = 0;
    while (buf != NULL && got < want) {                    /* one hold per piece, ruling 15 */
        const size_t ask = want - got > GAL_READ_PIECE ? (size_t)GAL_READ_PIECE : want - got;
        size_t r = 0;
        gal_yield_page();                       /* ruling 28 revised: the page's piece goes first */
        if (!card_hold()) break;
        r = fread(buf + got, 1, ask, f);
        card_release();
        if (r != ask) break;                               /* a short read is a refusal */
        got += r;
        taskYIELD();                                       /* the door and the UI get their turn */
    }
    struct stat st;
    bool moved = true;
    if (card_hold()) {
        moved = got == want && fstat(fileno(f), &st) == 0 && (size_t)st.st_size == want;
        fclose(f);
        card_release();
    }
    if (!moved || got != want) {
        heap_caps_free(buf);
        buf = NULL;
        got = 0;
    }
    *len_out = got;
    return buf;
}

/* gal7-2: the walk's album table and its folder tallies, one per pass, PSRAM
 * like the row array it is listed beside (ruling 13: no new internal RAM).
 * The index's own table is the row array's sibling allocation; this one is the
 * walk's staging, adopted into it by the merge. */
EXT_RAM_BSS_ATTR static gal_album_t gal_walk_albums[ORB_GAL_ALBUM_MAX];
EXT_RAM_BSS_ATTR static uint32_t gal_walk_folders;          /* albums opened by the last walk */
EXT_RAM_BSS_ATTR static uint32_t gal_walk_folders_bad;      /* dirs skipped: the page says so */
EXT_RAM_BSS_ATTR static uint32_t gal_walk_folders_more;     /* the 17th onward, same sentence */

/* §71: the device's per-tree state, reset when the owner moves (gal_owner_set_locked). */
static void gal_tallies_reset_locked(void)
{
    gal_unnamed = 0;
    gal_walk_folders = gal_walk_folders_bad = gal_walk_folders_more = 0;
}
static void gal_tree_ram_free(void)
{
    gal_crops_free();
    ix_lock();
    gal_hush_on = false;
    ix_unlock();
}

/* index.bin, into the worker's own array.  A broken or refused index is an
 * empty index and a promise to rebuild it (design §4.4): the walk finds every
 * photo again and the pass's save replaces the file.  Logged once per mount,
 * because a card that lost it will lose it every pass too.
 *
 * gal7-2's migration branch rides the same load: a v1 cache and a card with no
 * folders re-key to v2 where they stand — album 0 for every row, a one-slot
 * table, the generation kept — and the pass's own save moves the file. A v1
 * cache on a card that does hold album folders is a half-truth about the
 * album list, which is exactly what ruling 19 forbids: wiped and re-walked. */
/* One opendir of Photos/ that answers only "is any acceptable album folder in
 * there": the v1 probe that decides upgrade-in-place against wipe-and-rewalk
 * (gal7 §2.2), and the reason no decode runs on the upgrade path. A readdir
 * batch in its own hold, exactly the root walk's shape; the first acceptable
 * directory is all the answer the load path needs, so this one stops early. */
static bool gal_folders_seen(void)
{
    if (!card_hold()) return false;
    DIR *dir = opendir(gal_dir_orig);
    card_release();
    if (dir == NULL) return false;                   /* unreadable: the walk will say more */
    bool seen = false;
    for (;;) {
        struct dirent *de = NULL;
        uint32_t seen_n = 0;
        if (!card_hold()) break;
        while (seen_n < ORB_GAL_WALK_BATCH && (de = readdir(dir)) != NULL) {
            seen_n++;
            if (de->d_type == DT_DIR &&
                orb_fx_walk_dir_kind(de->d_name) == ORB_GAL_DIR_ALBUM) { seen = true; break; }
        }
        card_release();
        if (seen || seen_n < ORB_GAL_WALK_BATCH) break;
        taskYIELD();
    }
    if (card_hold()) { closedir(dir); card_release(); }
    return seen;
}

static bool gal_index_load(bool *upgraded_out, uint32_t epoch)
{
    if (upgraded_out != NULL) *upgraded_out = false;
    size_t n = 0;
    uint8_t *raw = gal_read_file(GAL_LEAF_INDEX,
                                 32u + (size_t)ORB_GAL_MAX_FILES * ORB_GAL_REC_BYTES +
                                 (size_t)(ORB_GAL_ALBUM_MAX - 1) * ORB_GAL_NAME_MAX, &n);
    if (raw == NULL) return gal_ix.rows != NULL;
    const int fver = gal_index_fmt_of(raw, n);
    bool upgraded = false;
    ix_lock();                                   /* the API reads rows from the httpd task */
    if (gal_epoch != epoch) {                    /* §71: the owner moved: this tree's file is
                                                    not the served index's any more */
        ix_unlock();
        heap_caps_free(raw);
        return false;
    }
    bool ok = gal_index_unpack(raw, n, &gal_ix, ORB_GAL_MAX_FILES);
    if (ok && gal_ix.generation < gal_gen_floor)  /* §71: a tree's stored generation never takes
                                                     the served one back below a switch */
        gal_ix.generation = gal_gen_floor;
    if (!ok && fver == 1 && gal_ix.albums != NULL) {
        /* The v1 file is the migration's input, not a corruption: read it under
         * the version's own rules. No folders on the card means every row was
         * and stays the root's: rows at v1's values, album 0 on each, a
         * one-slot table, the generation and walk_cap the file carries, and
         * format 2 so the pass's save moves the file and nothing re-renders. */
        ix_unlock();
        const bool folders = gal_folders_seen();
        ix_lock();
        if (!folders && gal_index_unpack_v1(raw, n, &gal_ix, ORB_GAL_MAX_FILES)) {
            orb_fx_migration_apply(&gal_ix);
            gal_sel_album = 0;                   /* one root album: the default fits it */
            ok = true;
            upgraded = true;
        }
    }
    if (!ok) {
        const bool was_v1_folders = fver == 1;   /* a half-known album list, ruled out (ruling 19) */
        gal_ix.count = 0;
        gal_ix.album_n = 1;
        if (gal_ix.albums != NULL)
            memset(gal_ix.albums, 0, sizeof(gal_album_t) * (size_t)ORB_GAL_ALBUM_MAX);
        gal_ix.generation++;                     /* the seed moves: old links are stale */
        if (gal_refuse_logged_gen != gal_served_gen) {
            gal_refuse_logged_gen = gal_served_gen;
            if (was_v1_folders)
                ESP_LOGW(TAG, "index.bin v1 holds folders it cannot name: rebuilding from the walk");
            else
                ESP_LOGW(TAG, "index.bin refused (%u rows in %u bytes): rebuilding from the walk",
                         (unsigned)gal_ix.count, (unsigned)n);
        }
    } else if (upgraded) {
        ESP_LOGI(TAG, "index.bin v1 re-keyed to v2: %lu rows at gen %lu",
                 (unsigned long)gal_ix.count, (unsigned long)gal_ix.generation);
    }
    ix_unlock();
    heap_caps_free(raw);
    if (upgraded_out != NULL) *upgraded_out = upgraded;
    return true;
}

#define GAL_WALK_FOLD_MAX  64   /* gal7-2: held folder names per root batch — the readdir
                                   batch is 64 and no batch can list more albums than it
                                   listed entries */

/* Answers 0 = the folder was opened and drained, whatever it held; 1 = the
 * folder is not an album after all (its name refused the merge, or it vanished
 * or turned out not to be a directory between the readdir and the stat — no
 * tally for a thing that is gone); 2 = the album table is full, which the
 * caller counts once per name and logs once per pass. */
/* The walk's name batches, off the worker's stack (2026-11-20). The worker has 8 KB of
 * PSRAM stack; these three batches are 10.5 KB, and with them as locals gal_walk_photos'
 * one frame came to 11,632 B (-fstack-usage). Every pass ran the worker past the end of its
 * stack into the next block down, which was orbserial's stack: Gold crash-looped ~4 s
 * into every boot with the clock up (InstrFetchProhibited in orbserial, PC = a walk's
 * leftover word). Only the worker walks, one walk at a time, so one set is enough.
 * tools/stack_budget.py fails the build on any frame over 2 KB (check-sandbox). */
EXT_RAM_BSS_ATTR static char gal_walk_pend[ORB_GAL_WALK_BATCH][ORB_SD_NAME_MAX + 1];
EXT_RAM_BSS_ATTR static char gal_walk_fold[GAL_WALK_FOLD_MAX][ORB_SD_NAME_MAX + 1];
EXT_RAM_BSS_ATTR static char gal_walk_apend[ORB_GAL_WALK_BATCH][ORB_SD_NAME_MAX + 1];
EXT_RAM_BSS_ATTR static char gal_walk_cpend[ORB_GAL_WALK_BATCH][ORB_SD_NAME_MAX + 1];   /* gal_walk_cache's */

static int gal_walk_one_folder(const char *fold, uint32_t *n, gal_walk_entry_t *ents,
                               uint32_t cap, uint32_t *cnt_io, uint32_t *bad_io, bool *io_io,
                               bool *trunc_io, gal_album_t *albums, uint32_t *album_n)
{
    int id = orb_fx_albums_merge(albums, album_n, fold);
    if (id == -2) return 2;                                /* the 17th album */
    if (id < 0) return 1;
    char fpath[224];
    if (snprintf(fpath, sizeof fpath, "%s/%s", gal_dir_orig, fold) <= 0) return 1;
    struct stat fst;
    bool is_dir = false;
    if (!card_hold()) { *io_io = true; return 0; }
    is_dir = stat(fpath, &fst) == 0 && S_ISDIR(fst.st_mode);
    card_release();
    if (!is_dir) return 1;                                   /* FATFS says so between calls */
    DIR *ad = NULL;
    if (!card_hold()) { *io_io = true; return 0; }
    ad = opendir(fpath);
    card_release();
    if (ad == NULL) {
        if (errno != ENOENT && errno != ENOTDIR) *io_io = true;  /* a real error stops the pass */
        return 1;                                   /* gone between stat and open: no tally */
    }
    for (;;) {
        char (*apend)[ORB_SD_NAME_MAX + 1] = gal_walk_apend;   /* off the stack: see above */
        uint32_t anp = 0, aseen = 0;
        struct dirent *ade = NULL;
        if (!card_hold()) { *io_io = true; break; }
        while (aseen < ORB_GAL_WALK_BATCH && (ade = readdir(ad)) != NULL) {
            aseen++;
            if (ade->d_type == DT_DIR) {          /* one level is the rule: no second descent,
                                                    no second tally beyond the bad one */
                if (strcmp(ade->d_name, ".") != 0 && strcmp(ade->d_name, "..") != 0) (*bad_io)++;
                continue;
            }
            const int take = orb_fx_walk_name(ade->d_name, false);
            if (take < 0) (*bad_io)++;
            if (take <= 0) continue;
            snprintf(apend[anp++], sizeof apend[0], "%.55s", ade->d_name);
        }
        card_release();
        for (uint32_t i = 0; i < anp; i++) {
            char path[248];
            if (snprintf(path, sizeof path, "%s/%s", fpath, apend[i]) <= 0) continue;
            struct stat st;
            bool reg = false;
            if (!card_hold()) { *io_io = true; break; }
            reg = stat(path, &st) == 0 && S_ISREG(st.st_mode);
            card_release();
            if (!reg) continue;
            (*cnt_io)++;
            if (!gal_photo_name_ok(apend[i])) continue;
            /* gal8-3 (gal7-design §11.3): the row carries the display path, `<folder>/<name>`,
             * and the key hashes it — two folders' IMG_1.jpg are two photos. A path past the
             * record's 55 bytes is a name the gallery cannot hold: counted, as ruling 20 counts. */
            char dpath[ORB_GAL_NAME_MAX];
            if (!gal_photo_path(fold, apend[i], dpath)) { (*bad_io)++; continue; }
            if (*n >= cap) { *trunc_io = true; continue; }
            snprintf(ents[*n].name, sizeof ents[*n].name, "%s", dpath);
            ents[*n].size = (uint32_t)st.st_size;
            gal_key(dpath, ents[*n].size, ents[*n].key);
            ents[*n].album = (uint8_t)id;
            (*n)++;
        }
        if (*io_io) break;
        if (aseen < ORB_GAL_WALK_BATCH) break;               /* the folder is drained */
        taskYIELD();
    }
    if (card_hold()) { closedir(ad); card_release(); }
    return true;
}

/* ---- Photos/, in batches of ORB_GAL_WALK_BATCH readdir calls: the DIR keeps its
 * place across a release, so a card the door wants comes back to the same
 * directory it was already reading (design §3's amendment).  Every regular file
 * counts, whatever it is called; only the names the photo rule accepts are kept,
 * and only up to the gallery's cap.  A visible entry the rule refuses is counted in
 * *bad_out, so the page can say "N photos have names the gallery cannot use" instead of
 * the walk dropping them in silence (ruling 20).
 *
 * gal7-2 descends one level: each album-named directory the batch lists is opened
 * after the root's batch is released and read with the same batch discipline, its
 * files listed under the album id the walk's table gave the folder. The descent is
 * a for-loop over held folder names, not recursion — deeper paths are simply not
 * the gallery's (ruling 25). Every opendir, every readdir batch, every stat and
 * the closedir keep their own hold: the batch is a licence to come back to the
 * same DIR, never a licence to sit on the card. */
static bool gal_walk_photos(gal_walk_entry_t *ents, uint32_t cap, uint32_t *n_out,
                            uint32_t *counted_out, uint32_t *bad_out, bool *io_out,
                            bool *trunc_out,
                            gal_album_t *albums, uint32_t *album_n, uint32_t *folders_out,
                            uint32_t *folders_bad_out, uint32_t *folders_more_out)
{
    uint32_t n = 0, cnt = 0, bad = 0, folders = 0, fbad = 0, fmore = 0;
    bool io = false, trunc = false;
    *n_out = 0; *counted_out = 0; *bad_out = 0; *io_out = false; *trunc_out = false;
    *folders_out = 0; *folders_bad_out = 0; *folders_more_out = 0;

    if (!card_hold()) return false;
    DIR *dir = opendir(gal_dir_orig);
    card_release();
    if (dir == NULL) {
        if (errno != ENOENT && errno != ENOTDIR) { io = true; ESP_LOGW(TAG, "Photos/: %d", errno); }
        *io_out = io;
        return !io;                                  /* no Photos/ is an empty gallery */
    }
    for (;;) {
        char (*pend)[ORB_SD_NAME_MAX + 1] = gal_walk_pend;     /* off the stack: see above */
        char (*fold)[ORB_SD_NAME_MAX + 1] = gal_walk_fold;
        uint32_t np = 0, nf = 0, seen = 0;
        struct dirent *de = NULL;
        if (!card_hold()) { io = true; break; }
        while (seen < ORB_GAL_WALK_BATCH && (de = readdir(dir)) != NULL) {
            seen++;
            const int kind = de->d_type == DT_DIR ? orb_fx_walk_dir_kind(de->d_name) : 0;
            if (kind == ORB_GAL_DIR_SKIP) continue;                    /* "." and ".." */
            if (kind == ORB_GAL_DIR_ALBUM) {
                if (nf < GAL_WALK_FOLD_MAX)
                    snprintf(fold[nf++], sizeof fold[0], "%.55s", de->d_name);
                continue;                 /* one readdir cannot say a second batch's names */
            }
            if (kind == ORB_GAL_DIR_OTHER) { fbad++; continue; }       /* not an album, not a file */
            const int take = orb_fx_walk_name(de->d_name, de->d_type == DT_DIR);
            if (take < 0) bad++;                                       /* a photo we cannot name */
            if (take <= 0) continue;                                   /* the dot, the length, the set */
            snprintf(pend[np++], sizeof pend[0], "%.55s", de->d_name);
        }
        card_release();
        /* one stat per name, each in a hold of its own: a batch of listings is
         * not a licence to sit on the card for a hundred seeks too. */
        for (uint32_t i = 0; i < np; i++) {
            char path[192];
            if (snprintf(path, sizeof path, "%s/%s", gal_dir_orig, pend[i]) <= 0) continue;
            struct stat st;
            bool reg = false;
            if (!card_hold()) { io = true; break; }
            reg = stat(path, &st) == 0 && S_ISREG(st.st_mode);
            card_release();
            if (!reg) continue;
            cnt++;                                                  /* every regular file */
            if (!gal_photo_name_ok(pend[i])) continue;             /* not ours to name */
            if (n >= cap) { trunc = true; continue; }
            snprintf(ents[n].name, sizeof ents[n].name, "%s", pend[i]);
            ents[n].size = (uint32_t)st.st_size;
            gal_key(pend[i], ents[n].size, ents[n].key);
            ents[n].album = 0;                                       /* the root's own file */
            n++;
        }
        /* The descent, one folder per turn, the loop outside every hold: the
         * folder's stat, opendir, batches, file stats and close each take their
         * own, in that order, and a folder never holds the card twice. */
        for (uint32_t fi = 0; fi < nf && !io; fi++) {
            const int w = gal_walk_one_folder(fold[fi], &n, ents, cap, &cnt, &bad, &io, &trunc,
                                              albums, album_n);
            if (w == 2) {                                    /* the 17th album and onward */
                fmore++;
                if (fmore == 1u)
                    ESP_LOGW(TAG, "Photos/%s: the %u-album cap was reached: further folders "
                                  "are skipped and counted in folders_more",
                             fold[fi], (unsigned)ORB_GAL_ALBUM_MAX);
            } else if (w == 0) {
                folders++;                          /* an album the walk opened: §5's folders */
            }
        }
        if (io) break;
        if (seen < ORB_GAL_WALK_BATCH) break;                       /* drained */
        taskYIELD();                            /* the door and the UI get their turn */
    }
    if (card_hold()) { closedir(dir); card_release(); }
    if (trunc)
        ESP_LOGW(TAG, "Photos/: the %d-photo cap was reached: the rest wait for a pass that fits",
                 ORB_GAL_MAX_FILES);
    *n_out = n; *counted_out = cnt; *bad_out = bad; *io_out = io; *trunc_out = trunc;
    *folders_out = folders; *folders_bad_out = fbad; *folders_more_out = fmore;
    return !io && !trunc;
}

/* ---- index.bin, and the room to write it ------------------------------------------- */

/* index.bin, whole, into PSRAM, swapped in with one rename: the file is a few tens of
 * KB at most, and that rename is the only thing that makes a pass durable (§4.4). */
static bool gal_index_save(void)
{
    char path[192];
    if (gal_cache_file(path, sizeof path, GAL_LEAF_INDEX) == NULL) return false;
    int64_t us = 0;
    /* the module's one writer, and its rule kept: a temp file, one rename into place, the
     * card lock per 32 KB piece.  A half-written index.bin is not a thing that can exist.
     * The size and the pack are one hold of the index lock, because request() can add a
     * row from the httpd task between them. */
    ix_lock();
    const size_t need = gal_index_size(&gal_ix);
    uint8_t *raw = need ? heap_caps_malloc(need, GAL_SCRATCH_FLAGS) : NULL;
    const bool packed = raw != NULL && gal_index_pack(&gal_ix, raw, need) == need;
    ix_unlock();
    const bool ok = packed && pb_write(path, NULL, raw, need, &us);
    heap_caps_free(raw);
    if (ok) orb_sd_note_write();                       /* the pass mutated the card (§4.1) */
    else ESP_LOGE(TAG, "index.bin could not be written");
    return ok;
}

/* The disk reserve (§7): no conversion starts without room for the render it is about
 * to make, counted against the size the row carries — the only number the OS has for a
 * file it has not decoded — plus the floor the gallery promises to leave.  False means
 * "not now": the row keeps its status and the next pass asks again.  The cache is the
 * only thing here the gallery may delete for room, and the pass prunes dead keys
 * anyway, which is what frees it. */
static bool gal_reserve_disk(uint32_t size)
{
    uint64_t total = 0, freeb = 0;
    bool have = false;
    if (card_hold()) { orb_sd_space(&total, &freeb); have = true; card_release(); }
    return have && freeb >= (uint64_t)size * 2 + GAL_FREE_MIN;
}

/* §7's room test: the general heap with its floor, or the glass region with its reserve. */
static bool gal_room_ok(size_t *largest_out, size_t *glass_out)
{
    const size_t largest = heap_caps_get_largest_free_block(GAL_SCRATCH_FLAGS);
    if (largest_out) *largest_out = largest;
    if (orb_fx_psram_gate(largest, GAL_SCRATCH_MIN, GAL_PSRAM_SLACK + GAL_GENERAL_FLOOR)) return true;
    /* the conversion's big blocks borrow from the glass region first (pb_dev_alloc): its free
     * room counts, with the same slack left for what the glass itself will ask next */
    orb_glass_info_t gi;
    orb_glass_info(&gi);
    if (glass_out) *glass_out = gi.largest;
    return orb_fx_psram_gate(gi.largest, GAL_SCRATCH_MIN, GAL_PSRAM_SLACK) &&
           gi.free >= GAL_SCRATCH_MIN + PB_GLASS_KEEP;                /* and the 1 MB reserve */
}

/* §70: a conversion that waited for room is asked again soon, not at the 10-minute rescan:
 * every GAL_ROOM_RETRY_S the room is looked at (no card, no walk), and a pass is sent only once
 * it is there — a few seconds after the app that filled PSRAM (radar) leaves the glass. */
#define GAL_ROOM_RETRY_S 30
static esp_timer_handle_t gal_room_timer;
static void gal_room_cb(void *arg)
{
    (void)arg;
    if (gal_room_ok(NULL, NULL)) gal_job(GAL_JOB_ALL, 0);
    else esp_timer_start_once(gal_room_timer, (uint64_t)GAL_ROOM_RETRY_S * 1000000);
}

/* §7's gate, asked again before every single file. */
static bool gal_psram_room(const char *name)
{
    size_t largest = 0, glass = 0;
    if (gal_room_ok(&largest, &glass)) return true;
    ESP_LOGW(TAG, "PSRAM's largest block is %u B (glass %u B): %s waits for room",
             (unsigned)largest, (unsigned)glass, name);
    if (gal_room_timer && !esp_timer_is_active(gal_room_timer))
        esp_timer_start_once(gal_room_timer, (uint64_t)GAL_ROOM_RETRY_S * 1000000);
    return false;
}

/* ---- crops.json (§4.2, format 2): the editor's file, parsed once a pass into a sorted
 * table, and the header's echo of it is what decides whether a READY row is stale.  The worker
 * never writes this file; the app that drew the crop does, through orb_photo_crop_save() below,
 * and that pair is what the crops lock exists for.  Design §3: one document, one
 * allocation the size of its own rows, the text freed at once — the linear scan this used to do
 * once per row is minutes of tokenizing over two hundred photos and 340 KB. */
static void gal_crops_free(void)
{
    heap_caps_free(gal_crops);
    gal_crops = NULL;
    gal_crops_n = 0;
    gal_crops_tried = false;
}

/* The crops lock (gal3 design §4): a bool under the index mutex and a tick of sleep, because a
 * second mutex is internal RAM this slice may not spend (ruling 13) and everything that could
 * hold this one already shares gal_ix_m. The worker's own load waits without bound — the other
 * holder is a route's save, and a save is one rename from giving it back — while a route passes
 * its own wait and answers the timeout upward. Crops first, card pieces inside: no path here
 * takes the card lock and then this one, which is what the suite's lint reads the text for. */
#define GAL_CROPS_FOREVER UINT32_MAX

static bool gal_crops_take(uint32_t wait_ms)
{
    for (uint32_t waited = 0; wait_ms == UINT32_MAX || waited < wait_ms; waited++) {
        ix_lock();
        const bool had = !gal_crops_busy;
        if (had) gal_crops_busy = true;
        ix_unlock();
        if (had) return true;
        vTaskDelay(1);                       /* a tick, with no lock held: the writer is close */
    }
    return false;
}

static void gal_crops_give(void)
{
    ix_lock();
    gal_crops_busy = false;
    ix_unlock();
}

/* The document, read in pieces and parsed: the rows in a PSRAM table the caller frees, with
 * *n_out their count. NULL with *n_out 0 for no file, a file past the format's own cap, or a
 * document the reader refuses — every one of them the empty table a caller works with; NULL
 * with *n_out -1 only when PSRAM said no, which is a refusal rather than an answer.  `room` is
 * the table a caller needs: 0 for a reader, which wants exactly the rows the document holds,
 * and a count for the writer, which has to have somewhere to put a name that is not in it yet.
 * The reason is said once a mount, because a card with a junk crops.json has it every pass too.
 * A caller that gave a `room` always comes back with its table: for the writer, a document that
 * cannot be read is the empty one §4 says it works from, and only a refused allocation is a
 * refusal. */
static gal_crop_ent_t *gal_crops_read(int *n_out, int room)
{
    *n_out = 0;
    gal_crop_ent_t *ents = NULL;
    if (room > 0) {                        /* a writer's table: made before the document is read,
                                           * so a card that costs us the read still leaves the
                                           * row the caller came to save somewhere to go */
        ents = heap_caps_malloc((size_t)room * sizeof *ents, GAL_SCRATCH_FLAGS);
        if (ents == NULL) { *n_out = -1; return NULL; }
    }
    size_t n = 0;
    uint8_t *raw = gal_read_file(GAL_LEAF_CROPS, ORB_GAL_CROPS_MAX, &n);
    if (raw == NULL) return ents;                        /* no file, no card, no room: empty */
    const int want = gal_crops_count((const char *)raw, n);
    int entries = room;
    if (entries <= 0) {
        ents = want > 0
            ? heap_caps_malloc((size_t)want * sizeof *ents, GAL_SCRATCH_FLAGS) : NULL;
        entries = want;
    }
    const int kept = entries > 0 ? gal_crops_parse((const char *)raw, n, ents, entries) : 0;
    heap_caps_free(raw);                                 /* the document is not kept past this */
    if (want < 0 || kept < 0 || (entries > 0 && ents == NULL)) {
        if (gal_crops_logged_gen != gal_served_gen) {
            gal_crops_logged_gen = gal_served_gen;
            ESP_LOGW(TAG, "crops.json unread (%d rows in %u bytes): every photo is auto",
                     want, (unsigned)n);
        }
        if (room > 0) { *n_out = 0; return ents; }        /* a writer starts from an empty table */
        heap_caps_free(ents);
        *n_out = entries > 0 ? -1 : 0;                   /* no PSRAM: a refusal, not an answer */
        return NULL;
    }
    *n_out = kept;
    return ents;
}

/* The pass's table, under the crops lock (§4): the lock with no bound, the read with the
 * document's own size, and the empty table as the answer to absent, too big, refused or out
 * of PSRAM. The pass reloads it every time, which is what makes a save seen by the next one. */
static void gal_crops_load(void)
{
    gal_crops_tried = true;
    if (!gal_crops_take(GAL_CROPS_FOREVER)) return;      /* the loop has no bound: it cannot */
    int n = 0;
    gal_crop_ent_t *ents = gal_crops_read(&n, 0);
    gal_crops_give();
    if (ents == NULL) return;
    gal_crops = ents;
    gal_crops_n = n;
}

/* The crop a row's header must echo: design §3's identity, and no crop at all when the table
 * says nothing about the name or the size under it moved. */
static bool gal_crop_echo(const char *name, uint32_t size, gal_crop_t *out)
{
    if (!gal_crops_tried) gal_crops_load();
    const gal_crop_ent_t *ent = gal_crops_lookup(gal_crops, gal_crops_n, name);
    if (ent == NULL || (size != 0 && ent->crop.size != size)) return false;
    *out = ent->crop;
    return true;
}

/* The routes' writer for crops.json (gal3 design §4). The whole document is read, one row is
 * changed, and the whole document is written again: a crop's row is nothing on its own, and a
 * half-written crops.json is a gallery that has forgotten every crop on the card. The card is
 * held one GAL_WRITE_PIECE at a time with the write noted before each (§4.1's reason: a noted
 * write is what keeps the worker's own gate shut), and the hold that lands the file is the one
 * that removed the file it replaces, because FAT's rename does not replace. Anything that fails
 * takes the temp away — and a card that went out from under the write leaves it in up/, where
 * the next save unlinks it before opening its own and where the worker's cache prune will never
 * reach it. Queues nothing: the caller asks for the render with orb_photo_request(). */
/* gal8-3: the same writer carries rows for the album routes — op 0 is the save above (name's
 * row put, or cleared when crop is NULL); GAL_EDIT_MOVE / _COPY / _ALBUM_RENAME hand the table to
 * gal_crops_carry with `to`, and a carry that matched no row writes nothing, like a clear of a
 * name with no row. One writer, one funnel, one declared write. */
static esp_err_t gal_crops_change(const char *name, const gal_crop_t *crop, int op, const char *to,
                                  uint32_t wait_ms)
{
    if (op != 0 && (to == NULL || name == NULL)) return ESP_ERR_INVALID_ARG;
    if (op == GAL_EDIT_ALBUM_RENAME) {
        if (!gal_photo_name_ok(name) || !gal_photo_name_ok(to)) return ESP_ERR_INVALID_ARG;
    } else if (name == NULL || !gal_photo_path_ok(name) || (op != 0 && !gal_photo_path_ok(to))) {
        return ESP_ERR_INVALID_ARG;
    }
    if (crop != NULL && !gal_crop_ok(crop)) return ESP_ERR_INVALID_ARG;
    if (!started() || !orb_sd_mounted() || orb_sd_usb_owned()) return ESP_ERR_INVALID_STATE;
    if (!gal_crops_take(wait_ms)) return ESP_ERR_TIMEOUT;
    /* Ruling 2026-11-18: this is a cross-hold writer too — the temp opens under one hold,
     * the pieces land under later ones, and the close/unlink/rename form the last — so it
     * declares itself before the first card touch. A refused begin is the function's
     * existing USB answer (ESP_ERR_INVALID_STATE, same as the gate above); the give-back
     * runs on every exit, this one included. The end sits at the single funnel below. */
    if (!orb_sd_write_begin()) {
        gal_crops_give();
        return ESP_ERR_INVALID_STATE;
    }

    esp_err_t rc = ESP_OK;
    char tmp[200], target[200];
    int n = 0;
    /* the writer's table: the cap's own size, one allocation, so an insert has somewhere to go
     * and no row the document holds is lost to a short table. */
    gal_crop_ent_t *ents = gal_crops_read(&n, ORB_GAL_MAX_FILES);
    if (ents == NULL) rc = ESP_ERR_NO_MEM;
    else if (op == 0 && crop == NULL && gal_crops_lookup(ents, n, name) == NULL) {
        rc = ESP_OK;                                     /* no row to clear: nothing is written */
    } else {
        int went = 1;                                    /* a carry that matched nothing: 0 */
        const int n2 = op == 0 ? gal_crops_put(ents, n, ORB_GAL_MAX_FILES, name, crop)
                               : gal_crops_carry(ents, n, ORB_GAL_MAX_FILES, op, name, to, &went);
        if (n2 < 0) rc = ESP_ERR_INVALID_SIZE;           /* a new name, and 2048 rows already */
        char *doc = (n2 >= 0 && went) ? heap_caps_malloc(ORB_GAL_CROPS_MAX, GAL_SCRATCH_FLAGS)
                                      : NULL;
        if (rc == ESP_OK && doc == NULL && went) rc = ESP_ERR_NO_MEM;
        const size_t len = doc != NULL ? gal_crops_emit(ents, n2, doc, ORB_GAL_CROPS_MAX) : 0;
        heap_caps_free(ents);
        ents = NULL;
        if (rc == ESP_OK && len == 0 && went) rc = ESP_FAIL;   /* rows past the format */
        bool done = false;
        if (rc == ESP_OK && went
            && snprintf(tmp, sizeof tmp, "%s/%s.tmp", gal_dir_up, GAL_LEAF_CROPS) > 0
            && gal_cache_file(target, sizeof target, GAL_LEAF_CROPS) != NULL) {
            int fd = -1;
            if (card_hold()) {
                unlink(tmp);                             /* a temp an interrupted save left */
                fd = open(tmp, PB_O_RDWR_ALL, 0666);
                card_release();
            }
            bool written = fd >= 0;
            size_t got = 0;
            while (written && got < len) {               /* §4: at most one piece per hold */
                const size_t ask = len - got > (size_t)GAL_WRITE_PIECE
                                     ? (size_t)GAL_WRITE_PIECE : len - got;
                orb_sd_note_write();                     /* the pass's gate stands aside */
                ssize_t w = -1;
                if (card_hold()) { w = write(fd, doc + got, ask); card_release(); }
                if (w != (ssize_t)ask) { written = false; break; }
                got += (size_t)w;
                taskYIELD();                             /* the door and the UI get their turn */
            }
            /* the close and the move, in one hold, whatever the writes did: the temp never
             * outlives this, and the file being replaced never stands between them and us. */
            orb_sd_lock();
            if (fd >= 0) close(fd);
            if (written) done = (unlink(target), rename(tmp, target)) == 0;
            else unlink(tmp);
            orb_sd_unlock();
            rc = done ? ESP_OK : ESP_FAIL;
        } else if (rc == ESP_OK && went) rc = ESP_FAIL;   /* the paths would not be spelled */
        heap_caps_free(doc);
    }
    if (ents != NULL) heap_caps_free(ents);
    orb_sd_write_end();   /* the funnel: no temp is open past here */
    gal_crops_give();
    return rc;
}

esp_err_t orb_photo_crop_save(const char *name, const gal_crop_t *crop, uint32_t wait_ms)
{
    return gal_crops_change(name, crop, 0, NULL, wait_ms);
}

esp_err_t orb_photo_crops_carry(int op, const char *from, const char *to, uint32_t wait_ms)
{
    if (op != GAL_EDIT_MOVE && op != GAL_EDIT_COPY && op != GAL_EDIT_ALBUM_RENAME)
        return ESP_ERR_INVALID_ARG;
    return gal_crops_change(from, NULL, op, to, wait_ms);
}

/* gal8-3: the served index, edited the way the next walk would leave it after an album route
 * moved files (gal_index_edit's rule), and saved — the pass reloads index.bin before every walk,
 * so an edit that stayed in memory would be undone by the next pass and its rows re-born PENDING,
 * which is the re-conversion the routes exist to avoid. The caller holds every pass off
 * (orb_photo_quiesce(NULL)), so the load, the edit and the save are the only index work running.
 * The load comes first: a worker that has not walked since boot holds an empty index, and saving
 * that would forget the card. The one selection follows its album through the re-sort; an album
 * that went takes it back to the root, as a walk that lost the folder would. */
esp_err_t orb_photo_index_edit(int op, const char *a, const char *b)
{
    if (!started()) return ESP_ERR_NO_MEM;
    if (!gal_applied[0]) return ESP_ERR_INVALID_STATE;     /* §71: no owner, no tree to edit */
    const uint32_t e0 = gal_epoch_now();
    if (!gal_index_load(NULL, e0)) return ESP_ERR_NO_MEM;
    uint8_t map[ORB_GAL_ALBUM_MAX];
    ix_lock();
    const int r = gal_index_edit(&gal_ix, op, a, b, map);
    if (r == GAL_EDIT_OK) {
        const uint8_t sel = map[(uint8_t)gal_sel_album % ORB_GAL_ALBUM_MAX];
        gal_sel_album = (int8_t)(sel == 0xFF ? 0 : sel);
    }
    ix_unlock();
    if (r == GAL_EDIT_BAD) return ESP_ERR_INVALID_ARG;
    if (r == GAL_EDIT_MISSING) return ESP_ERR_NOT_FOUND;
    if (r == GAL_EDIT_EXISTS) return ESP_ERR_INVALID_STATE;
    if (r == GAL_EDIT_FULL || r == GAL_EDIT_LONG) return ESP_ERR_INVALID_SIZE;
    if (gal_epoch_now() != e0) return ESP_ERR_INVALID_STATE;   /* §71: a forget or use emptied
                                       the index under the edit: saving it would erase the tree */
    return gal_index_save() ? ESP_OK : ESP_FAIL;
}

/* The crops table for a reader (the list route): the worker's own load, exact in size, under
 * the caller's wait. The caller frees what comes back; -1 with nothing in hand is the answer
 * for no card, the USB window, no PSRAM, or a lock that was not had within the wait. */
int orb_photo_crops_load(gal_crop_ent_t **out, uint32_t wait_ms)
{
    if (out == NULL) return -1;
    *out = NULL;
    if (!started() || !orb_sd_mounted() || orb_sd_usb_owned()) return -1;
    if (!gal_crops_take(wait_ms)) return -1;
    int n = 0;
    gal_crop_ent_t *ents = gal_crops_read(&n, 0);
    gal_crops_give();
    if (n < 0) return -1;
    *out = ents;
    return ents == NULL ? 0 : n;
}

/* the first sixteen bytes of a key's disc, under the caller's hold: the header is the
 * whole of what a serve, and the staleness rule, needs to see. */
static bool gal_disc_hdr_load(const char *key, uint8_t hdr[ORB_GAL_HDR_BYTES])
{
    char path[256];
    if (!orb_photo_cache_path(gal_applied, key, ".disc", path, sizeof path)) return false;
    FILE *f = fopen(path, "rb");
    if (f == NULL) return false;
    const size_t n = fread(hdr, 1, ORB_GAL_HDR_BYTES, f);
    fclose(f);
    return n == ORB_GAL_HDR_BYTES;
}

/* The staleness of a READY row, in the fmt module's own words: the size the header
 * carries is the file it was made from, and the crop it echoes is the crop that was
 * set when it was made.  A header that cannot be parsed is stale by definition. */
static bool gal_disc_stale_hdr(const gal_row_t *row, const uint8_t hdr[ORB_GAL_HDR_BYTES])
{
    gal_hdr_fields f;
    if (!gal_disc_hdr_parse(hdr, &f) || f.size != row->size) return true;
    gal_crop_t c;
    if (!gal_crop_echo(row->name, row->size, &c)) return false;      /* no crop, no staleness */
    return gal_disc_stale(hdr, row->size, &c);
}

/* ---- the conversion, and what its answer leaves on the row.  orb_photo_convert does
 * not note the card's activity — a pass writing the cache is the card being mutated
 * (§4.1), so that note is ours. */
static int gal_reason_of(const orb_photo_res_t *res)
{
    if (res == NULL || res->msg == NULL) return GAL_R_TRUNC;
    if (strstr(res->msg, "progressive") != NULL) return GAL_R_PROGRESSIVE;
    if (strstr(res->msg, "unsupported") != NULL) return GAL_R_UNSUPPORTED_JPEG;
    if (strstr(res->msg, "small") != NULL) return GAL_R_TOO_SMALL;
    if (strstr(res->msg, "read") != NULL || strstr(res->msg, "card") != NULL) return GAL_R_READ;
    if (strstr(res->msg, "write") != NULL || strstr(res->msg, "space") != NULL) return GAL_R_WRITE;
    return GAL_R_TRUNC;
}

static bool gal_convert_row(gal_row_t *row, const uint8_t *quality)
{
    char path[192];
    if (snprintf(path, sizeof path, "%s/%s", gal_dir_orig, row->name) <= 0) return false;
    orb_photo_src_t src;
    memset(&src, 0, sizeof src);
    src.path = path;
    src.size = row->size;
    memcpy(src.key, row->key, sizeof src.key);
    /* (c) is the whole frame, whatever the crop: made once, when it is not there (design
     * §5.5), so a crop's re-render costs the (b) alone and never rewrites the preview the
     * page is cropping on. */
    char jpg[192];
    struct stat jst;
    bool have_c = false;
    if (orb_photo_cache_path(gal_applied, row->key, ".jpg", jpg, sizeof jpg) && card_hold()) {
        have_c = stat(jpg, &jst) == 0 && S_ISREG(jst.st_mode) && jst.st_size > 0;
        card_release();
    }
    src.want_prev = !have_c;
    src.quality = *quality;
    src.tile = 1;                               /* §9's rule 15: the display tile leads */
    src.write_cache = 1;
    orb_photo_res_t res;
    gal_crop_t crop;
    const bool cropped = gal_crop_echo(row->name, row->size, &crop);
    const int err = orb_photo_convert(&src, cropped ? &crop : NULL, &res);
    orb_sd_note_write();

    const bool ok = err == 0 && !res.jpg_overflow && res.disc_bytes > 0;
    const bool overflow = err == 0 && res.jpg_overflow;             /* (b) landed, (c) is owed */
    const int why = gal_reason_of(&res);
    /* Three answers, not two: the file's own fault, the card's, and the debt. A card that
     * could not be read or that ran out of room is the middle one — the row is retried, and
     * it is only the (c) that ever owed that takes the ladder's WRITE. */
    const bool corrupt = !ok && !overflow && why != GAL_R_READ && why != GAL_R_WRITE;
    ix_lock();
    const bool moved = orb_fx_convert_verdict(row, ok, overflow, corrupt, why);
    ix_unlock();
    return moved;
}

/* Due for a conversion, and at what quality?  The seam answers for the ladder; only a
 * READY row needs the card to say whether its render is the wrong one, so only one
 * gets a header read. */
static bool gal_row_due(gal_row_t *row, uint8_t *quality)
{
    int stale = 0;
    if (row->status == GAL_READY) {
        uint8_t hdr[ORB_GAL_HDR_BYTES];
        if (!card_hold()) return false;
        const bool vouched = gal_disc_hdr_load(row->key, hdr);
        char jpg[192];
        struct stat jst;
        const bool have_c = orb_photo_cache_path(gal_applied, row->key, ".jpg", jpg, sizeof jpg) &&
                            stat(jpg, &jst) == 0 && S_ISREG(jst.st_mode) && jst.st_size > 0;
        card_release();
        uint32_t sz = 0;
        stale = !vouched || orb_fx_serve_row(row, hdr, &sz) != 0 || gal_disc_stale_hdr(row, hdr) ||
                orb_fx_prev_owed(row, have_c);
    }
    return orb_fx_row_due(row, stale, quality) != 0;
}


/* gal6 §6: the pass's own question, one stat deep, asked only for a row the pass is about to
 * look at anyway. A row that is not READY owes nothing (it will convert, and the conversion
 * writes the pair); a row whose quick look is whole costs this one call. */
static bool gal_peek_owed(const gal_row_t *row)
{
    if (row->status != GAL_READY) return false;
    char path[192];
    if (!orb_photo_cache_path(gal_applied, row->key, ".peek", path, sizeof path)) return false;
    bool owed = false;
    if (card_hold()) {
        struct stat st;
        owed = !(stat(path, &st) == 0 && S_ISREG(st.st_mode) &&
                 gal_peek_fits((uint64_t)st.st_size));
        card_release();
    }
    return owed;
}

/* ---- the cache listing and the pruning (design §4.4): the keys the merge
 * declared dead, one unlink batch at a time, the same batch size as the
 * photos walk.  A file whose key lives on in the index is a leftover of an
 * interrupted pass and stays: the merge of a later pass, when its row dies,
 * hands it back here.  Stray .tmp files die on sight — nothing reads them. */
typedef struct {
    char     name[ORB_SD_NAME_MAX + 1];
    uint32_t size;
} gal_cache_ent_t;

static bool gal_walk_cache(gal_cache_ent_t *ents, uint32_t cap, uint32_t *n_out)
{
    uint32_t n = 0;
    *n_out = 0;
    bool io = false;
    if (!card_hold()) return false;
    DIR *dir = opendir(gal_dir_cache);
    card_release();
    if (dir == NULL) return errno == ENOENT;            /* nothing cached */
    for (;;) {
        char (*pend)[ORB_SD_NAME_MAX + 1] = gal_walk_cpend;    /* off the stack: see gal_walk_pend */
        uint32_t np = 0, seen = 0;
        struct dirent *de = NULL;
        if (!card_hold()) { io = true; break; }
        while (seen < ORB_GAL_WALK_BATCH && (de = readdir(dir)) != NULL) {
            seen++;
            if (!orb_sd_name_ok(de->d_name)) continue;             /* the dot, the length, the set */
            snprintf(pend[np], sizeof pend[0], "%.55s", de->d_name);
            np++;
        }
        card_release();
        for (uint32_t i = 0; i < np; i++) {
            char path[192];
            if (snprintf(path, sizeof path, "%s/%s", gal_dir_cache, pend[i]) <= 0)
                continue;
            struct stat st;
            bool reg = false;
            if (!card_hold()) { io = true; break; }
            reg = stat(path, &st) == 0 && S_ISREG(st.st_mode);
            card_release();
            if (!reg) continue;
            if (n < cap) {
                snprintf(ents[n].name, sizeof ents[n].name, "%s", pend[i]);
                ents[n].size = (uint32_t)st.st_size;
                n++;
            }
        }
        if (io) break;
        if (seen < ORB_GAL_WALK_BATCH) break;           /* the listing is drained */
        taskYIELD();
    }
    if (card_hold()) { closedir(dir); card_release(); }
    *n_out = n;
    return !io;
}

/* the five cache files of one key die together: a half-dead key would serve as a disc
 * with no full-size file beside it, or as a quick look of a photo that is gone.  Five
 * named calls, no loop: a hold that runs five unlinks is five file operations, and a hold
 * that runs a loop is a promise nobody checked. */
static void gal_unlink_key(const char *key)
{
    char path[256];
    if (!card_hold()) return;
    if (orb_photo_cache_path(gal_applied, key, ".disc", path, sizeof path)) unlink(path);
    if (orb_photo_cache_path(gal_applied, key, ".peek", path, sizeof path)) unlink(path);
    if (orb_photo_cache_path(gal_applied, key, ".th", path, sizeof path)) unlink(path);
    if (orb_photo_cache_path(gal_applied, key, ".jpg", path, sizeof path)) unlink(path);
    if (orb_photo_cache_path(gal_applied, key, ".crop.jpg", path, sizeof path)) unlink(path);
    card_release();
}

static void gal_prune_run(const gal_prune_t *pr, const gal_cache_ent_t *ents, uint32_t n_ents)
{
    for (uint32_t i = 0; i < pr->count; i++) {
        bool live = false;
        for (uint32_t r = 0; r < gal_ix.count; r++)
            if (strncmp(gal_ix.rows[r].key, pr->keys[i], ORB_GAL_KEY_HEX) == 0) live = true;
        if (live) continue;                  /* a row still wants this key */
        for (uint32_t j = 0; j < n_ents; j++)
            if (strncmp(ents[j].name, pr->keys[i], ORB_GAL_KEY_HEX) == 0) gal_unlink_key(pr->keys[i]);
    }
    for (uint32_t j = 0; j < n_ents; j++) {             /* interrupted writes */
        size_t l = strlen(ents[j].name);
        if (l < 4 || strcmp(ents[j].name + l - 4, ".tmp") != 0) continue;
        char path[192];
        if (snprintf(path, sizeof path, "%s/%s", gal_dir_cache, ents[j].name) <= 0)
            continue;
        if (card_hold()) { unlink(path); card_release(); }
    }
}

/* ---- the row helper the merge does not export: the ONE path needs to make
 * a row and to re-open a dead one.  gal_find_name() and gal_row_re() stand in
 * the shared half above, next to the STALE flip that needs them. */
static gal_row_t *gal_row_new(gal_index_t *ix, const char *name, uint32_t size)
{
    if (ix->count >= ix->cap || ix->count >= ORB_GAL_MAX_FILES) return NULL;
    gal_row_t *r = ix->rows + ix->count++;
    snprintf(r->name, sizeof r->name, "%s", name);
    r->size = size;
    gal_key(name, size, r->key);
    r->status = GAL_PENDING;
    r->reason = GAL_R_NONE;
    r->fails = 0;
    r->album = gal_path_album_slot(ix, name);   /* gal8: a reused record kept its last album */
    return r;
}

/* ---- the hush (gal3 design §4): the worker held off one photo, or off every photo, while a
 * route deletes. Every byte of it is a scalar or a PSRAM name behind the index mutex, and that
 * is the whole of why the pair can be trusted: a quiesce that read "idle" between the pass's
 * check and its own mark would let the route unlink a file the pass still has open, so the
 * check and the mark are one lock section everywhere, and a hush nobody resumes is a deadline
 * that passes rather than a hang. */

/* Is a live hush of every photo standing? True means a pass may not start and a conversion may
 * not: the row loop breaks on it, and the pass wrapper never sets foot on the card. */
static bool gal_hush_all_live(void)
{
    ix_lock();
    const int64_t now = (int64_t)esp_timer_get_time();
    const bool stop = gal_hush_on && gal_hush_all && now < gal_hush_until_us;
    ix_unlock();
    return stop;
}

/* Begin a conversion of this name, or refuse to: 1 when it may run — and gal_conv_name says
 * which one it is, which is what a quiesce waits on and what it aborts — and 0 when a live hush
 * covers this row, all of them or this one, and the pass moves on to the next. Starting clean
 * means clearing the abort flag: it is the reader's only source of the order, and a run that
 * inherits a stop word from the conversion before it would end before its first piece. */
static bool gal_conv_begin(const char *name)
{
    ix_lock();
    const int64_t now = (int64_t)esp_timer_get_time();
    const bool live = gal_hush_on && now < gal_hush_until_us;
    const bool mine = live && (gal_hush_all || strcmp(gal_hush_name, name) == 0);
    if (!mine) {                              /* one lock section, one way out of it */
        snprintf(gal_conv_name, sizeof gal_conv_name, "%s", name);
        gal_conv_abort = false;
    }
    ix_unlock();
    return !mine;
}

/* End one: no name is converting, and the next one starts with a reader that is not held. */
static void gal_conv_end(void)
{
    ix_lock();
    gal_conv_name[0] = 0;
    gal_conv_abort = false;
    ix_unlock();
}

/* An untrusted walk hands the merge its own index back: every row appears in the listing
 * as it already is, so nothing is new and nothing dies, and the pass still converts what
 * is due.  False when the listing has no room for the index at all, which is the same cap
 * talking twice. */
static bool gal_walk_protect(gal_walk_entry_t *ents, uint32_t cap, uint32_t *n_io)
{
    ix_lock();
    uint32_t n = *n_io;
    for (uint32_t r = 0; r < gal_ix.count; r++) {
        if (n >= cap) { ix_unlock(); return false; }
        bool listed = false;
        for (uint32_t i = 0; i < *n_io; i++)
            if (strcmp(ents[i].name, gal_ix.rows[r].name) == 0) listed = true;
        if (listed) continue;
        snprintf(ents[n].name, sizeof ents[n].name, "%s", gal_ix.rows[r].name);
        ents[n].size = gal_ix.rows[r].size;
        memcpy(ents[n].key, gal_ix.rows[r].key, sizeof ents[n].key);
        n++;
    }
    ix_unlock();
    *n_io = n;
    return true;
}

/* ---- one file, as the API asked for it: request() made its row PENDING already, so the
 * pass re-stats the file — it may have changed between the ask and now — and converts it
 * if it is still there, still ours to name, and still due. */
static bool gal_pass_one(const char *name)
{
    char path[192];
    if (snprintf(path, sizeof path, "%s/%s", gal_dir_orig, name) <= 0) return false;
    struct stat st;
    bool reg = false;
    if (card_hold()) { reg = stat(path, &st) == 0 && S_ISREG(st.st_mode); card_release(); }
    if (!reg) return false;                              /* gone, or the card said no */

    ix_lock();
    const uint32_t at = gal_find_name(&gal_ix, name);
    gal_row_t *row = at < gal_ix.count ? gal_ix.rows + at : NULL;
    if (row == NULL) row = gal_row_new(&gal_ix, name, (uint32_t)st.st_size);
    else if (row->size != (uint32_t)st.st_size || row->status != GAL_PENDING)
        gal_row_re(row, name, (uint32_t)st.st_size, GAL_PENDING, GAL_R_NONE, 0);
    const uint8_t quality = 75;
    ix_unlock();
    if (row == NULL) return false;                       /* the index is full: it waits */
    if (!gal_reserve_disk(row->size)) return false;
    if (!gal_psram_room(row->name)) return false;
    if (!gal_conv_begin(row->name)) return false;         /* a hush has this photo (design §4) */
    const bool moved = gal_convert_row(row, &quality);
    gal_conv_end();
    return moved;
}

/* ---- one pass, held or not (design §4): the hush's two seams are the pass's own first and
 * last lines. A live hush of every photo answers false, which is the worker's existing "the
 * gate closed the door" path — the job goes back in the queue and the task parks for three
 * seconds — so a hush costs a route nothing but the pass it stopped, and a delete that never
 * resumed costs one lapse of the deadline, not the gallery. The "a pass is running" mark is set
 * in the same lock section as the check that nothing is, which is the whole reason a quiesce's
 * ESP_OK means what it says. */
static bool gal_pass(const char *only)
{
    ix_lock();
    const int64_t now = (int64_t)esp_timer_get_time();
    if (gal_hush_on && gal_hush_all && now < gal_hush_until_us) {
        ix_unlock();
        return false;
    }
    gal_in_pass = true;
    ix_unlock();
    const bool ran = gal_pass_run(only);
    ix_lock();
    gal_in_pass = false;
    ix_unlock();
    return ran;
}

/* ---- one pass: the gate, the index, the walk, the merge, the conversions, the pruning
 * and the save.  `only` names one file an API call asked for and skips the walk; every
 * other part of a pass is the same, because a served file is a pass that looked at one
 * directory entry. */
/* gal8: does a row still name this key? The thumbnail sheet's rewrite keeps only these. */
static bool gal_key_live(const char *key)
{
    bool live = false;
    ix_lock();
    for (uint32_t r = 0; r < gal_ix.count && !live; r++)
        live = strncmp(gal_ix.rows[r].key, key, ORB_GAL_KEY_HEX) == 0;
    ix_unlock();
    return live;
}

static bool gal_pass_run(const char *only)
{
    gal_mount_changed();
    if (!gal_gate_open()) return false;
    const uint32_t e0 = gal_epoch_now();                 /* §71: what this pass may publish into */
    if (!gal_ensure_dirs()) return true;                 /* no owner: no tree, no card path */
    bool migrated = false;       /* gal7-2: a v1→v2 re-key owes the card one write, rest or not */
    if (!gal_index_load(&migrated, e0)) return true;     /* no PSRAM, or the owner moved */
    gal_crops_free();                                    /* the editor may have written */

    bool moved = false;
    gal_prune_t pr = { .keys = (char (*)[ORB_GAL_KEY_HEX + 1])gal_prune_keys,
                       .cap = GAL_PRUNE_CAP, .count = 0, .requeue = 0 };

    if (only != NULL) {
        if (gal_epoch_now() != e0) return true;          /* §71: the owner moved */
        const uint32_t before = gal_ix.generation;
        moved = gal_pass_one(only);
        gal_ix.generation = orb_fx_gen_next(before, moved);
        /* gal8: the one photo an upload or a crop asked for reaches the thumbnail sheet in the
         * same pass — a new render forgets the old record, and a READY row heals — rather than
         * waiting for the next whole walk (Gold: a new upload sat a minute out of the sheet) */
        char k[ORB_GAL_KEY_HEX + 1] = "";
        bool ready = false;
        ix_lock();
        const uint32_t at = gal_find_name(&gal_ix, only);
        if (at < gal_ix.count) {
            memcpy(k, gal_ix.rows[at].key, sizeof k);
            ready = gal_ix.rows[at].status == GAL_READY;
        }
        ix_unlock();
        if (k[0] && moved) orb_photo_sheet_forget(k);
        if (k[0] && ready) (void)orb_photo_sheet_heal(k);
    } else {
        gal_walk_entry_t *ents = heap_caps_malloc(ORB_GAL_MAX_FILES * sizeof *ents,
                                                 GAL_SCRATCH_FLAGS);
        if (ents == NULL) { ESP_LOGE(TAG, "no PSRAM to walk Photos/"); return true; }
        uint32_t nf = 0, cnt = 0, bad = 0;
        uint32_t wfld = 0, wbad = 0, wmore = 0, walb = 1;
        bool io = false, trunc = false;
        memset(gal_walk_albums, 0, sizeof gal_walk_albums);   /* the root album stands alone */
        gal_walk_photos(ents, ORB_GAL_MAX_FILES, &nf, &cnt, &bad, &io, &trunc,
                        gal_walk_albums, &walb, &wfld, &wbad, &wmore);
        ix_lock();
        const bool same = gal_epoch == e0;               /* §71: the tallies are this tree's only */
        if (same) {
            gal_walk_folders = wfld;
            gal_walk_folders_bad = wbad;
            gal_walk_folders_more = wmore;
        }
        ix_unlock();
        if (!same) { heap_caps_free(ents); return true; }
        if (!io) {
            if (bad != gal_unnamed)
                ESP_LOGW(TAG, "Photos/: %lu file(s) have names the gallery cannot use (an accent, "
                              "one of / \\ : * ? \" < > |, a trailing space or dot, or over 55 bytes)",
                         (unsigned long)bad);
            gal_unnamed = bad;
        }

        /* §4.4's expiry rule, which is the seam's (§4.4: the index loses rows only to a
         * listing that saw the whole directory).  A walk that could not be trusted hands
         * the merge its own index back instead: converts what is due, breaks nothing. */
        const bool clean = orb_fx_expire_ok(io, trunc, cnt, nf) != 0;
        if (!clean && !gal_walk_protect(ents, ORB_GAL_MAX_FILES, &nf))
            ESP_LOGW(TAG, "Photos/: %lu rows and a listing that holds none of them: nothing "
                          "is merged this pass", (unsigned long)gal_ix.count);
        if (clean || nf > 0) {
            const uint32_t before = gal_ix.generation;
            gal_walk_t w = { .count = nf, .cap = ORB_GAL_MAX_FILES, .items = ents,
                             .albums = gal_walk_albums, .album_n = walb };
            ix_lock();
            if (gal_epoch != e0) {                       /* §71: the owner moved mid-walk: this
                                                            tree's rows are not the served index's */
                ix_unlock();
                heap_caps_free(ents);
                return true;
            }
            moved = gal_merge(&gal_ix, &w, &pr) != 0;
            /* gal7-2: the selection rides the rebuild. The table just adopted
             * says which albums exist now; a selection that no longer names
             * one falls back to the root, and a selection that survives a
             * rebuild is the owner's own context kept — the gen already moves
             * with the index, so an app's change detector sees the rebuild
             * whatever the selection did. */
            if ((uint32_t)gal_sel_album >= gal_ix.album_n) gal_sel_album = 0;
            /* the merge bumps the generation itself; the pass re-bases that bump on the
             * seam, so the rule about when it moves is one line the tests can reach. */
            gal_ix.generation = orb_fx_gen_next(before, moved);
            ix_unlock();

            /* due rows, in index order, one at a time: §7's gate is asked before every
             * file, not once per pass, because a partial conversion leaves fragmentation
             * behind, and the disk reserve is asked in the same breath. */
            for (uint32_t i = 0; i < gal_ix.count; i++) {
                if (gal_epoch_now() != e0) break;        /* §71: the index is another owner's now */
                gal_row_t *row = gal_ix.rows + i;
                uint8_t quality;
                if (gal_row_due(row, &quality)) {
                    if (!gal_reserve_disk(row->size)) continue;      /* the row keeps its turn */
                    if (!gal_psram_room(row->name)) break;
                    if (gal_hush_all_live()) break;      /* §4: a route asked for the card back */
                    if (!gal_conv_begin(row->name)) continue;        /* this row is the name held */
                    if (gal_convert_row(row, &quality)) moved = true;
                    gal_conv_end();
                    orb_photo_sheet_forget(row->key);   /* gal8: a new render, a new thumbnail */
                } else if (gal_peek_owed(row)) {
                    /* gal6 §6: current plate, no quick look on it. The heal is the cheapest card
                     * work a pass can do for the dial — one file in, one file out, the row not
                     * touched, the index not moved — and it is what brings an old card, or a
                     * card a computer wrote between boots, up to the glance in one pass. */
                    (void)orb_photo_peek_heal(row->key, row->size);
                }
                /* gal8: every READY photo has its record in the thumbnail sheet — a fresh
                 * render, a moved photo (a new key) and one from before the sheet alike */
                if (row->status == GAL_READY && !gal_hush_all_live())
                    (void)orb_photo_sheet_heal(row->key);
            }

            (void)orb_photo_sheet_compact(gal_key_live);   /* gal8: only when mostly dead */

            /* the pruning: the keys the merge called dead, and only after a listing that
             * was airtight — the same rule that guarded the merge itself.  Worth a walk of
             * its own only when there is something to delete. */
            if (pr.count > 0 && clean) {
                heap_caps_free(ents);
                ents = NULL;
                gal_cache_ent_t *ces = heap_caps_malloc(5u * GAL_PRUNE_CAP * sizeof *ces,
                                                        GAL_SCRATCH_FLAGS);
                if (ces != NULL) {
                    uint32_t ne = 0;
                    if (gal_walk_cache(ces, 5u * GAL_PRUNE_CAP, &ne)) gal_prune_run(&pr, ces, ne);
                    heap_caps_free(ces);
                }
            }
        }
        if (ents != NULL) heap_caps_free(ents);
    }

    /* the save: a pass that moved nothing rewrites nothing (§4.4's reason — an
     * interrupted pass must stay interrupted, not look fresh). A re-keyed cache
     * IS a moved one (gal7 §2.2): the upgrade's whole promise is that the file
     * comes back v2 at the same generation, and this is the pass that made it
     * so — asked after every generation re-base, so it costs no gen. */
    if (gal_epoch_now() != e0) return true;              /* §71: never save the switched index
                                                            over this tree's own file */
    if (migrated) moved = true;
    if (moved && !gal_index_save()) moved = false;
    else if (!moved) ESP_LOGD(TAG, "nothing moved: index.bin stays as it is");
    ESP_LOGI(TAG, "%s: %lu rows, %u moved, gen %lu", only != NULL ? "one" : "pass",
             (unsigned long)gal_ix.count, (unsigned)moved, (unsigned long)gal_ix.generation);
    return true;
}


/* ==================================================================== */
/* ---- the API (design §6): answers that do not need the worker, and jobs
 * that never block anybody. */

/* The pending-name table, its take-side, and orb_photo_gen() stand in the shared half
 * above, beside the STALE flip that posts through them. A ONE job carries its file
 * name there rather than in the queue item, which is twelve bytes and cannot hold a
 * FATFS name: the caller of a full table is told NO_MEM, and the pass that follows
 * will find the file by walking the directory anyway. */

esp_err_t orb_photo_request(const char *name)
{
    if (!started()) return ESP_ERR_NO_MEM;
    if (name == NULL || !gal_photo_path_ok(name)) return ESP_ERR_INVALID_ARG;

    /* The row is marked here and now: PENDING with its fail count cleared, which is what
     * makes an explicit ask outrank a parked verdict (§5: request() un-parks by force).
     * The stat is the call's only card touch, and a name the card does not know is refused
     * rather than queued for a pass that would only find nothing. */
    char path[192];
    if (snprintf(path, sizeof path, "%s/%s", gal_dir_orig, name) <= 0) return ESP_ERR_INVALID_ARG;
    struct stat st;
    bool reg = false;
    if (!card_hold()) return ESP_ERR_TIMEOUT;            /* the worker holds the card: ask again */
    if (stat(path, &st) == 0 && S_ISREG(st.st_mode)) reg = true;
    card_release();
    if (!reg) return ESP_ERR_NOT_FOUND;

    ix_lock();
    const uint32_t at = gal_find_name(&gal_ix, name);
    if (at < gal_ix.count)
        gal_row_re(gal_ix.rows + at, name, (uint32_t)st.st_size, GAL_PENDING, GAL_R_NONE, 0);
    else if (gal_row_new(&gal_ix, name, (uint32_t)st.st_size) == NULL) {
        ix_unlock();
        return ESP_ERR_INVALID_SIZE;                     /* the index is at its cap */
    }
    ix_unlock();

    /* The slot is taken here and freed by the worker the moment it reads the job (§7): a second
     * request for a name whose conversion is already running is a request to render the NEW
     * crop, and it queues behind the running one instead of collapsing into it. */
    const int slot = gal_slot_take(name);
    if (slot == -1) return ESP_OK;                       /* queued already: nothing to add */
    if (slot < 0) return ESP_ERR_NO_MEM;                 /* sixteen asks is a pile-up */
    gal_job(GAL_JOB_ONE, (uint8_t)slot);
    return ESP_OK;
}

/* The walk's folder tallies for the state route (gal7-2 §3): the strong half of the route's weak
 * seam, which had stood alone and answered 0 and 0 whatever the walk had skipped. */
void orb_photo_walk_tallies(uint32_t *folders_bad, uint32_t *folders_more)
{
    if (folders_bad) *folders_bad = gal_walk_folders_bad;
    if (folders_more) *folders_more = gal_walk_folders_more;
}

bool orb_photo_note_added(const char *name, uint32_t size)
{
    if (!started() || name == NULL || !gal_photo_path_ok(name)) return false;
    ix_lock();
    bool ok = gal_find_name(&gal_ix, name) < gal_ix.count;
    if (!ok) ok = gal_row_new(&gal_ix, name, size) != NULL;
    ix_unlock();
    return ok;
}

/* Hold the worker off one photo, or off every photo, until it has let go (design §4). The hush
 * goes up first and the wait is only for what was already running: a conversion in flight sees
 * the flag at its next 32 KB piece and comes back as a card read error, which the pass treats as
 * the card being busy rather than as the file's fault, and the row is due again next pass. The
 * wait is a poll on the caller's task with the mutex given back between looks — never with the
 * card lock held, and never across a sleep — and a timeout leaves the hush up: the caller that
 * could not get the photo is the caller that must not delete it. */
esp_err_t orb_photo_quiesce(const char *name, uint32_t wait_ms)
{
    if (name != NULL && !gal_photo_path_ok(name)) return ESP_ERR_INVALID_ARG;
    if (!started()) return ESP_OK;             /* no worker, so nothing holds a photo */

    ix_lock();
    gal_hush_all = (name == NULL);
    snprintf(gal_hush_name, sizeof gal_hush_name, "%s", name != NULL ? name : "");
    gal_hush_until_us = (int64_t)esp_timer_get_time() + (int64_t)ORB_GAL_HUSH_MS * 1000;
    gal_hush_on = true;
    if (gal_conv_name[0] != 0 &&
        (gal_hush_all || (name != NULL && strcmp(gal_conv_name, name) == 0)))
        gal_conv_abort = true;                 /* whatever is converting stops at its next piece */
    ix_unlock();

    const int64_t until_us = (int64_t)esp_timer_get_time() + (int64_t)wait_ms * 1000;
    for (;;) {
        ix_lock();
        const bool let_go = name == NULL ? !gal_in_pass : strcmp(gal_conv_name, name) != 0;
        ix_unlock();
        if (let_go) return ESP_OK;
        if ((int64_t)esp_timer_get_time() >= until_us) return ESP_ERR_TIMEOUT;
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

/* Let the worker go. The lapse does the same thing 15 s later; this is why a route calls it. */
void orb_photo_resume(void)
{
    ix_lock();
    gal_hush_on = false;
    ix_unlock();
}

void orb_photo_invalidate(void)
{
    if (!started()) return;
    gal_job(GAL_JOB_ALL, 0);            /* one WAKE is enough: gal_job collapses the rest */
}

uint32_t orb_photo_unnamed(void)
{
    return gal_unnamed;
}

int orb_photo_rows(orb_photo_row_t *out, int cap)
{
    if (cap < 0 || (out == NULL && cap != 0) || !started()) return 0;   /* (NULL, 0): the count */
    ix_lock();
    const int n = (int)gal_ix.count < cap ? (int)gal_ix.count : cap;
    for (int i = 0; i < n; i++) out[i] = gal_ix.rows[i];     /* the record, whole */
    const int all = (int)gal_ix.count;
    ix_unlock();
    return all;                                              /* the count, cap or no cap */
}

bool orb_photo_row_by_name(const char *name, orb_photo_row_t *out)
{
    if (name == NULL || out == NULL || !started()) return false;
    ix_lock();
    const uint32_t at = gal_find_name(&gal_ix, name);
    const bool found = at < gal_ix.count;
    if (found) *out = gal_ix.rows[at];
    ix_unlock();
    return found;
}

/* ---- the start: the task, its queue, its timer, and the OS's list of this app's files */

static void gal_timer_cb(void *arg)
{
    (void)arg;
    ix_lock();
    const bool owned = gal_owner[0] != '\0';
    ix_unlock();
    if (owned) gal_job(GAL_JOB_ALL, 0);   /* §3's fifth trigger: the re-walk, gate and park
                                              included; §71: with no owner there is no tree */
}

esp_err_t orb_photo_start(void)
{
    if (started()) { gal_job(GAL_JOB_ALL, 0); return ESP_OK; }     /* a trigger, not a restart */

    /* Everything this task owns comes from the heap it is allowed to use: the records,
     * the dead-key list and the queue's twelve-byte jobs in PSRAM, the task's own control
     * block in internal RAM (§7), and its stack in PSRAM like the map's and the live
     * work's — an internal one takes the block the Wi-Fi driver's buffers come from. */
    gal_rows = heap_caps_malloc(ORB_GAL_MAX_FILES * sizeof *gal_rows, GAL_SCRATCH_FLAGS);
    /* gal7-2: the index's album table, the records' sibling — 896 B at the cap of
     * sixteen 56-byte names, PSRAM like every other index byte (ruling 13). */
    gal_ix_albums = heap_caps_malloc(ORB_GAL_ALBUM_MAX * sizeof *gal_ix_albums, GAL_SCRATCH_FLAGS);
    gal_prune_keys = heap_caps_malloc(GAL_PRUNE_CAP * (ORB_GAL_KEY_HEX + 1), GAL_SCRATCH_FLAGS);
    gal_queue_mem = heap_caps_malloc(GAL_QUEUE_LEN * GAL_JOB_BYTES, GAL_SCRATCH_FLAGS);
    StackType_t *stack = heap_caps_malloc(GAL_TASK_STACK, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    gal_tcb = heap_caps_calloc(1, sizeof *gal_tcb, GAL_TCB_FLAGS);
    if (gal_rows == NULL || gal_ix_albums == NULL || gal_prune_keys == NULL ||
        gal_queue_mem == NULL || stack == NULL || gal_tcb == NULL) {
        heap_caps_free(stack);
        orb_photo_free();
        ESP_LOGE(TAG, "no memory for the gallery: %s",
                 gal_rows == NULL ? "the index's records" : "the queue");
        return ESP_ERR_NO_MEM;
    }
    gal_ix = (gal_index_t){ .generation = 0, .walk_cap = ORB_GAL_MAX_FILES, .count = 0,
                            .rows = gal_rows, .cap = ORB_GAL_MAX_FILES,
                            .format = 0, .albums = gal_ix_albums, .album_n = 1 };
    memset(gal_ix_albums, 0, ORB_GAL_ALBUM_MAX * sizeof *gal_ix_albums);
    gal_ix_m = xSemaphoreCreateMutexStatic(&gal_ix_buf);
    gal_pl_m = xSemaphoreCreateMutexStatic(&gal_pl_buf);   /* the plane table's, gal2 §4 */
    gal_queue = xQueueCreateStatic(GAL_QUEUE_LEN, sizeof(gal_job_t), gal_queue_mem,
                                   &gal_queue_struct);
    if (gal_queue == NULL ||
        !xTaskCreateStaticPinnedToCore(gal_worker, "gaphoto", GAL_TASK_STACK, NULL, GAL_PRIO,
                                      stack, gal_tcb, tskNO_AFFINITY)) {
        heap_caps_free(stack);
        orb_photo_free();
        ESP_LOGE(TAG, "the gallery task was refused: no card, no gallery");
        return ESP_ERR_NO_MEM;
    }
    gal_stack_mem = stack;
    gal_task = (TaskHandle_t)gal_tcb;

    const esp_timer_create_args_t ra = { .callback = gal_room_cb, .name = "garoom" };
    esp_timer_create(&ra, &gal_room_timer);
    const esp_timer_create_args_t ta = { .callback = gal_timer_cb, .name = "gaphoto" };
    esp_timer_create(&ta, &gal_timer);
    if (gal_timer != NULL)
        esp_timer_start_periodic(gal_timer, (uint64_t)ORB_GAL_RESCAN_S * 1000000);

    /* §71.1: the first installed app holding the photos permission owns the engine at boot;
     * none, and the worker idles — no pass, no folder made — until a use or a claim. */
    for (size_t i = 0; i < orb_app_rows(); i++) {
        const orb_app_t *a = orb_app_row(i);
        if (a == NULL || !a->installed || a->slug == NULL) continue;
        if ((orb_svc_grants(a) & (1u << CAP_PHOTOS)) == 0) continue;
        if (orb_photo_use(a->slug)) {
            ESP_LOGI(TAG, "photo engine: %d photos, owner %s", ORB_GAL_MAX_FILES, a->slug);
            return ESP_OK;
        }
    }
    ESP_LOGI(TAG, "photo engine: no installed app holds the photos permission");
    return ESP_OK;
}

/* What the card-eject path leaves behind: a task that reads a card nobody is mounting is
 * not a gallery, it is a crash with a name.  The queue's and the task's own memory goes
 * with it; the next orb_photo_start() asks for it again. */
void orb_photo_free(void)
{
    if (gal_timer != NULL) {
        esp_timer_stop(gal_timer);
        esp_timer_delete(gal_timer);
        gal_timer = NULL;
    }
    if (gal_task != NULL) { vTaskDelete(gal_task); gal_task = NULL; }
    if (gal_ix_m != NULL) {                    /* nothing the next start may inherit: a hush with
                                                * no worker to lift it, and a lock nobody holds */
        ix_lock();
        gal_hush_on = false;
        gal_crops_busy = false;
        gal_in_pass = false;
        gal_conv_name[0] = 0;
        gal_conv_abort = false;
        ix_unlock();
    }
    heap_caps_free(gal_rows);        gal_rows = NULL;
    heap_caps_free(gal_ix_albums);   gal_ix_albums = NULL;   /* gal7-2: the table rides with the rows */
    heap_caps_free(gal_prune_keys);  gal_prune_keys = NULL;
    heap_caps_free(gal_queue_mem);   gal_queue_mem = NULL;
    heap_caps_free(gal_stack_mem);   gal_stack_mem = NULL;
    heap_caps_free(gal_tcb);         gal_tcb = NULL;
    gal_crops_free();            /* the pass's crops table, if a pass was mid-way */
    gal_queue = NULL;
    gal_ix.rows = NULL;
    gal_ix.albums = NULL;
    gal_ix.count = 0;
}

#endif /* !ORB_PHOTO_HOST_TEST */
