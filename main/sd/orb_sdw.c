/* orb_sdw.c — erasing the SD card during setup: the glue around orb_sdw_core.c.
 * See orb_sdw.h and docs/specs/sdw-design.md. */
#include "orb_sdw.h"

#include <stdio.h>
#include <string.h>

#include "esp_attr.h"
#include "esp_err.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "esp_partition.h"
#include "nvs.h"
#include "nvs_flash.h"

#include "orb_boot_overlay.h"
#include "orb_boot_words.h"
#include "orb_sd.h"
#include "orb_sdw_core.h"

static const char *TAG = "sdw";

/* The request lives beside the owner's other set-up state, in `storage` (orb_net.c's
 * NET_NVS_PARTITION): a RESET ALL erases that partition, and with it a request that has
 * not run yet, which is the safe side. Its own namespace, so nothing else reads it. */
#define SDW_NVS_PARTITION "storage"
#define SDW_NVS_NAMESPACE "sdw"
#define SDW_NVS_KEY       "rec"

_Static_assert(ORB_SD_CID_LEN == ORB_SDW_CID_LEN, "the card's CID and the record's CID are one size");

EXT_RAM_BSS_ATTR static char s_result[16];   /* PSRAM: no internal RAM for a status word */

const char *orb_sdw_result(void) { return s_result; }

static void result_set(const char *w) { snprintf(s_result, sizeof s_result, "%s", w ? w : ""); }

/* ---- the setup boot's card ----------------------------------------------------------
 *
 * Three tasks touch it — the httpd task (the door), the radio task (the serial verb) and the
 * LVGL task (the knob) — and every touch is a few compares, so a spinlock is the whole
 * protocol. The card itself is PSRAM; the lock word is the only DRAM this file adds. */
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
EXT_RAM_BSS_ATTR static orb_sdw_card_t s_card;    /* zeroed = ORB_SDW_NONE */
EXT_RAM_BSS_ATTR static int s_glass_last;

static int64_t now_ms(void) { return esp_timer_get_time() / 1000; }

int orb_sdw_door_answer(bool setup_boot, bool json_ct, const char *body, size_t n, const char **ans)
{
    const int64_t t = now_ms();
    taskENTER_CRITICAL(&s_mux);
    const int st = orb_sdw_door(&s_card, setup_boot, json_ct, body, n, t, ans);
    taskEXIT_CRITICAL(&s_mux);
    return st;
}

/* R6: set once in app_main before nvs_flash_init(), read only by the serial verb. A RAM bit:
 * nothing stored can claim it, and it dies with this boot. */
static bool s_fresh_chip;

void orb_sdw_note_boot_flash(void)
{
    const esp_partition_t *p = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_NVS, "nvs");
    bool blank = p != NULL && p->size >= ORB_SDW_NVS_PAGE;
    uint8_t hdr[ORB_SDW_NVS_HDR];
    for (size_t off = 0; blank && p && off + ORB_SDW_NVS_PAGE <= p->size; off += ORB_SDW_NVS_PAGE)
        blank = esp_partition_read(p, off, hdr, sizeof hdr) == ESP_OK && orb_sdw_blank(hdr, sizeof hdr);
    s_fresh_chip = blank;
    if (blank) ESP_LOGI(TAG, "first boot after a full chip erase: a clean-slate SD erase needs no press");
}

static esp_err_t rec_store(const orb_sdw_rec_t *rec);

const char *orb_sdw_serial_answer(bool setup_boot, const char *operand)
{
    const int64_t t = now_ms();
    const char *a = NULL;
    taskENTER_CRITICAL(&s_mux);
    const int store = orb_sdw_serial_op(&s_card, setup_boot, s_fresh_chip, operand, t, &a);
    s_glass_last = orb_sdw_card_state(&s_card, t);
    taskEXIT_CRITICAL(&s_mux);
    if (!store) return a;
    /* The clean slate's yes: stored like a press's, from this radio task (flash-safe). */
    orb_sdw_rec_t rec;
    orb_sdw_rec_requested(&rec);
    const esp_err_t e = rec_store(&rec);
    if (e != ESP_OK) {
        taskENTER_CRITICAL(&s_mux);
        orb_sdw_card_store_failed(&s_card);   /* R6: nothing stored, so nothing confirmed */
        s_glass_last = ORB_SDW_NONE;
        taskEXIT_CRITICAL(&s_mux);
        ESP_LOGE(TAG, "the clean-slate erase could not be stored (%s): the card will NOT be erased", esp_err_to_name(e));
        return "SDWIPE-NAK store";
    }
    ESP_LOGW(TAG, "SD card erase for a clean slate (no press: the chip was just fully erased): it runs when the orb restarts");
    return a;
}

const char *orb_sdw_card_word_now(void)
{
    const int64_t t = now_ms();
    taskENTER_CRITICAL(&s_mux);
    const char *w = orb_sdw_card_word(&s_card, t);
    taskEXIT_CRITICAL(&s_mux);
    return w;
}

int orb_sdw_glass_poll(void)
{
    const int64_t t = now_ms();
    taskENTER_CRITICAL(&s_mux);
    const int st = orb_sdw_card_state(&s_card, t);
    const bool lapsed = s_glass_last == ORB_SDW_WAITING && st == ORB_SDW_NONE &&
                        s_card.end == ORB_SDW_END_EXPIRED;
    s_glass_last = st;
    taskEXIT_CRITICAL(&s_mux);
    if (lapsed) ESP_LOGI(TAG, "SDWIPE-NAK expired");
    return st;
}

bool orb_sdw_glass_answer(bool yes)
{
    const int64_t t = now_ms();
    taskENTER_CRITICAL(&s_mux);
    const bool was_up = orb_sdw_card_state(&s_card, t) == ORB_SDW_WAITING;
    const bool confirmed = orb_sdw_card_answer(&s_card, yes, t);
    const bool declined = was_up && !yes;
    s_glass_last = orb_sdw_card_state(&s_card, t);
    /* i8 bench note: a press inside the arm window is neither a yes nor a no. Say so, so the
     * bench can see it was ignored rather than lost. */
    const bool early = was_up && yes && !confirmed && s_glass_last == ORB_SDW_WAITING;
    taskEXIT_CRITICAL(&s_mux);
    if (early) ESP_LOGI(TAG, "SDWIPE early press ignored (inside the 1.5 s arm)");
    if (declined) ESP_LOGI(TAG, "SDWIPE-NAK declined");
    if (!confirmed) return false;
    /* The one place a request is written. From the LVGL task: the setup screen is a still
     * QR, and one blob commit is a few ms of flash time it can spare. */
    orb_sdw_rec_t rec;
    orb_sdw_rec_requested(&rec);
    const esp_err_t e = rec_store(&rec);
    if (e != ESP_OK) {
        /* Nothing is stored, so nothing will be erased: the card must not keep saying
         * "confirmed" to the page or to status. It ends "failed", and the screen gives the
         * QR back on its next poll. */
        taskENTER_CRITICAL(&s_mux);
        orb_sdw_card_store_failed(&s_card);
        s_glass_last = ORB_SDW_NONE;
        taskEXIT_CRITICAL(&s_mux);
        ESP_LOGE(TAG, "the confirmed erase could not be stored (%s): the card will NOT be erased",
                 esp_err_to_name(e));
        ESP_LOGI(TAG, "SDWIPE-NAK store");
        return false;
    }
    ESP_LOGW(TAG, "SD card erase confirmed on the knob: it runs when the orb restarts");
    ESP_LOGI(TAG, "SDWIPE-ACK confirmed");
    return true;
}

#if CONFIG_ORB_SD_ENABLE

static bool rec_open(nvs_open_mode_t mode, nvs_handle_t *h)
{
    if (nvs_flash_init_partition(SDW_NVS_PARTITION) != ESP_OK) return false;
    return nvs_open_from_partition(SDW_NVS_PARTITION, SDW_NVS_NAMESPACE, mode, h) == ESP_OK;
}

/* True with a valid record in *rec. Absent is the common answer and costs one open. A blob
 * that is not a record is erased: a request the orb cannot read is not a request. */
static bool rec_load(orb_sdw_rec_t *rec)
{
    nvs_handle_t h;
    if (!rec_open(NVS_READONLY, &h)) return false;
    uint8_t buf[sizeof(orb_sdw_rec_t) + 4];
    size_t len = sizeof buf;
    const esp_err_t e = nvs_get_blob(h, SDW_NVS_KEY, buf, &len);
    nvs_close(h);
    if (e == ESP_ERR_NVS_NOT_FOUND) return false;
    if (e != ESP_OK || !orb_sdw_rec_ok(buf, len)) {
        ESP_LOGW(TAG, "stored request unreadable (%s, %u B) — dropped, the card is untouched",
                 esp_err_to_name(e), (unsigned)len);
        nvs_handle_t w;
        if (rec_open(NVS_READWRITE, &w)) { nvs_erase_key(w, SDW_NVS_KEY); nvs_commit(w); nvs_close(w); }
        return false;
    }
    memcpy(rec, buf, sizeof *rec);
    return true;
}

static esp_err_t rec_store(const orb_sdw_rec_t *rec)
{
    nvs_handle_t h;
    if (!rec_open(NVS_READWRITE, &h)) return ESP_FAIL;
    esp_err_t e = rec->st == ORB_SDW_REC_NONE ? nvs_erase_key(h, SDW_NVS_KEY)
                                              : nvs_set_blob(h, SDW_NVS_KEY, rec, sizeof *rec);
    if (e == ESP_ERR_NVS_NOT_FOUND) e = ESP_OK;          /* clearing what is not there */
    if (e == ESP_OK) e = nvs_commit(h);
    nvs_close(h);
    return e;
}

void orb_sdw_boot(void)
{
    orb_sdw_rec_t rec;
    if (!rec_load(&rec)) return;

    ESP_LOGW(TAG, "a confirmed SD card erase is waiting (%s, resume %u)",
             rec.st == ORB_SDW_REC_STARTED ? "started" : "requested", (unsigned)rec.tries);
    orb_boot_overlay_word(ORB_BOOT_ERASING_SD_CARD, 0, 0, 0);

    /* Look at the card. A mount that fails as ESP_FAIL is a card that answered and whose
     * filesystem FatFs refused; anything else is no card. Only a STARTED record reads an
     * unreadable card's CID: nothing else may format it (ruling 2). */
    uint8_t cid[ORB_SD_CID_LEN];
    bool have = false;
    int mount;
    const esp_err_t me = orb_sd_ensure_mounted();
    if (me == ESP_OK) {
        mount = ORB_SDW_MOUNT_OK;
        have = orb_sd_card_cid(cid);
    } else if (me == ESP_FAIL) {
        mount = ORB_SDW_MOUNT_UNREADABLE;
        have = rec.st == ORB_SDW_REC_STARTED && orb_sd_raw_cid(cid) == ESP_OK;
    } else {
        mount = ORB_SDW_MOUNT_NOCARD;
    }

    const char *res = "";
    const int act = orb_sdw_boot_plan(&rec, mount, have ? cid : NULL, &res);
    if (act == ORB_SDW_ACT_NONE) return;
    if (act == ORB_SDW_ACT_CLEAR) {
        const esp_err_t ce = rec_store(&rec);
        ESP_LOGW(TAG, "SD card not erased: %s (mount %s)%s", res, esp_err_to_name(me),
                 ce == ESP_OK ? "" : " — and the request could not be cleared");
        result_set(res);
        return;
    }

    /* STARTED goes to flash BEFORE the first sector is written: a power cut from here on
     * lands on a resume of this card, never on a request that forgot it was running. A
     * record that cannot be stored is a format that must not start. */
    const esp_err_t se = rec_store(&rec);
    if (se != ESP_OK) {
        ESP_LOGE(TAG, "cannot store the erase's progress (%s) — the card is NOT erased",
                 esp_err_to_name(se));
        result_set("failed");
        return;
    }
    const esp_err_t fe = act == ORB_SDW_ACT_FORMAT ? orb_sd_format_mounted()
                                                   : orb_sd_format_unreadable();
    orb_sdw_boot_done(&rec, fe == ESP_OK, &res);
    const esp_err_t ce = rec_store(&rec);
    if (fe == ESP_OK) ESP_LOGW(TAG, "SD card erased");
    else              ESP_LOGE(TAG, "SD card erase failed: %s", esp_err_to_name(fe));
    if (ce != ESP_OK) ESP_LOGE(TAG, "the finished erase could not clear its record (%s)",
                               esp_err_to_name(ce));
    result_set(res);
}

#else  /* !CONFIG_ORB_SD_ENABLE */

void orb_sdw_boot(void) { }
/* With the socket off there is no card to erase: a confirmed press stores nothing. */
static esp_err_t rec_store(const orb_sdw_rec_t *rec) { (void)rec; return ESP_ERR_NOT_SUPPORTED; }

#endif /* CONFIG_ORB_SD_ENABLE */
