/* orb_restart.c — why the last software restart happened. See orb_restart.h.
 *
 * Two records, not one: the note is written by whoever restarts (any task, a timer), the
 * OTA stage by the httpd task every 4 KB of an upload. Each carries its own magic and
 * checksum, so the stage's steady stream of writes can never spoil a note's checksum and
 * a note can never spoil the stage's. Both live in RTC slow memory, not initialised at
 * boot: a software reset and a panic keep it, a power cycle fills it with noise that the
 * magic and the checksum turn away (the orb_panic.c pattern). Nothing here is internal
 * .bss beyond the RTC words; the boot's kept line is PSRAM.
 */
#include "orb_restart.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

#if __has_include("esp_attr.h")
#include "esp_attr.h"
#endif
#ifndef RTC_NOINIT_ATTR
#define RTC_NOINIT_ATTR                     /* the host build */
#endif
#ifndef EXT_RAM_BSS_ATTR
#define EXT_RAM_BSS_ATTR                    /* the host build */
#endif
#include "esp_log.h"
#include "esp_timer.h"

#define NOTE_MAGIC 0x5242524fu   /* "ORBR" */
#define OTA_MAGIC  0x4f42524fu   /* "ORBO" */
#define WHY_LEN    48
#define STAGE_LEN  12
#define RST_SW     3             /* ESP_RST_SW, esp_system.h's esp_reset_reason_t */

static const char *TAG = "restart";

typedef struct {
    uint32_t magic;
    uint32_t up_ms;              /* uptime when the note was written */
    char     why[WHY_LEN];
    uint32_t sum;
} note_rec_t;

typedef struct {
    uint32_t magic;
    uint32_t up_ms;              /* uptime of the last stage write */
    uint32_t done;
    uint32_t total;
    char     stage[STAGE_LEN];
    uint32_t sum;
} ota_rec_t;

static RTC_NOINIT_ATTR note_rec_t s_note;
static RTC_NOINIT_ATTR ota_rec_t  s_ota;

/* The line orb_restart_boot logged, for /api/v1/log for the rest of this boot. */
EXT_RAM_BSS_ATTR static char s_last[160];

static uint32_t words_sum(const void *p, size_t nbytes)
{
    const uint32_t *w = (const uint32_t *)p;
    uint32_t s = 0x9e3779b9u;
    for (size_t i = 0; i < nbytes / sizeof(uint32_t); i++)
        s = (s ^ w[i]) * 0x01000193u;
    return s;
}

static uint32_t note_sum(const note_rec_t *r) { return words_sum(r, offsetof(note_rec_t, sum)); }
static uint32_t ota_sum(const ota_rec_t *r)   { return words_sum(r, offsetof(ota_rec_t, sum)); }

/* Copy a caller's words into a fixed field: printable ASCII only, always terminated, the
 * tail zeroed so the checksum covers known bytes. */
static void put_text(char *dst, size_t cap, const char *src)
{
    size_t i = 0;
    for (; src && src[i] && i + 1 < cap; i++) {
        const unsigned char c = (unsigned char)src[i];
        dst[i] = (c < 0x20 || c > 0x7e) ? '?' : (char)c;
    }
    for (; i < cap; i++) dst[i] = '\0';
}

static uint32_t up_ms(void) { return (uint32_t)(esp_timer_get_time() / 1000); }

void orb_restart_note(const char *why)
{
    note_rec_t *r = &s_note;
    r->magic = NOTE_MAGIC;
    r->up_ms = up_ms();
    put_text(r->why, sizeof r->why, (why && why[0]) ? why : "unnamed");
    r->sum = note_sum(r);
}

void orb_restart_ota_stage(const char *stage, uint32_t done, uint32_t total)
{
    ota_rec_t *r = &s_ota;
    r->magic = OTA_MAGIC;
    r->up_ms = up_ms();
    r->done  = done;
    r->total = total;
    put_text(r->stage, sizeof r->stage, (stage && stage[0]) ? stage : "?");
    r->sum = ota_sum(r);
}

static bool note_ok(void)
{
    return s_note.magic == NOTE_MAGIC && s_note.sum == note_sum(&s_note) &&
           s_note.why[WHY_LEN - 1] == '\0';
}

static bool ota_ok(void)
{
    return s_ota.magic == OTA_MAGIC && s_ota.sum == ota_sum(&s_ota) &&
           s_ota.stage[STAGE_LEN - 1] == '\0';
}

void orb_restart_ota_mark(const char *stage)
{
    if (!ota_ok()) {
        orb_restart_ota_stage(stage, 0, 0);
        return;
    }
    orb_restart_ota_stage(stage, s_ota.done, s_ota.total);
}

/* The reset classes in the words /api/v1/status's rst_name uses (orb_net.c rst_name()),
 * by esp_reset_reason_t's numbers, so the boot line and the status reply agree. */
static const char *rst_word(int rst)
{
    static const char *const w[] = {
        "unknown", "poweron", "ext", "sw", "panic", "int-wdt", "task-wdt", "wdt",
        "deepsleep", "brownout", "sdio", "usb", "jtag", "efuse", "pwr-glitch", "cpu-lockup",
    };
    return (rst >= 0 && rst < (int)(sizeof w / sizeof w[0])) ? w[rst] : "other";
}

void orb_restart_boot(int rst)
{
    const bool have_note = note_ok();
    const bool have_ota  = ota_ok();
    char line[sizeof s_last];
    int n = -1;
    if (have_note) {
        n = snprintf(line, sizeof line, "last restart: %s (noted at +%u.%03u s, reset %s)",
                     s_note.why, (unsigned)(s_note.up_ms / 1000), (unsigned)(s_note.up_ms % 1000),
                     rst_word(rst));
    } else if (rst == RST_SW) {
        n = snprintf(line, sizeof line, "last restart: software, reason not recorded");
    } else if (have_ota) {
        n = snprintf(line, sizeof line, "last restart: reset %s, nothing noted", rst_word(rst));
    }
    if (n > 0 && have_ota && (size_t)n < sizeof line) {
        snprintf(line + n, sizeof line - (size_t)n, "; ota was %s %u/%u B at +%u.%03u s",
                 s_ota.stage, (unsigned)s_ota.done, (unsigned)s_ota.total,
                 (unsigned)(s_ota.up_ms / 1000), (unsigned)(s_ota.up_ms % 1000));
    }
    /* Consumed: a second boot must not report this restart again. */
    memset(&s_note, 0, sizeof s_note);
    memset(&s_ota, 0, sizeof s_ota);
    if (n <= 0) {
        s_last[0] = '\0';
        return;
    }
    snprintf(s_last, sizeof s_last, "%s", line);
    if (rst == RST_SW) ESP_LOGW(TAG, "%s", s_last);
    else               ESP_LOGI(TAG, "%s", s_last);
}

const char *orb_restart_last(void) { return s_last; }
