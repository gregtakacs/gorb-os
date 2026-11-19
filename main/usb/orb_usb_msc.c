/**
 * orb_usb_msc.c — see orb_usb_msc.h.
 *
 * Three facts organise this file.
 *
 * 1. One class, one owner. The LUN is the raw card, so FatFs must be down for the
 *    whole window; orb_sd_hand_to_usb() takes it down and refuses to put it back
 *    while the host holds it. The write-protect question does not arise: the
 *    point of the mode is that the host can write.
 * 2. The PHY is one switch. GPIO 19/20 feed a single FSLS PHY that USB_WRAP
 *    multiplexes, so installing TinyUSB ends the console by hardware and leaves
 *    D+ pulled up across the move — the host keeps the JTAG instance it made at
 *    boot and never reads the MSC descriptor unless reconnect_pulse() shows it a
 *    gap (§6.1, §11).
 * 3. Block work runs on the TinyUSB task, which calls sdmmc_read_sectors() on
 *    SPI3 directly. Anything here that can block therefore runs on the orb_jobs
 *    worker, and the dial's own card readers are all shut out by the mount
 *    refusal rather than by the card mutex, since they have no business reading
 *    a volume the host owns.
 * 4. The window has exactly one door: the boot claim. A press on an ordinary
 *    orb arms the one-shot promise and reboots (owner ruling 2026-11-19,
 *    usb-write-lock §7); the card moves only across a boot, never live, so no
 *    task is ever left holding a volume the host already owns.
 */
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_err.h"
#include "esp_log.h"
#include "nvs.h"

#include "esp_heap_caps.h"
#include "soc/usb_dwc_struct.h"   /* GHWCFG3: what one transfer can count (the_cap) */
#include "sdmmc_cmd.h"
#include "tinyusb.h"
#include "tinyusb_default_config.h"   /* TINYUSB_DEFAULT_CONFIG is variadic and lives here */
/* The class header wants a compile-time buffer size for its static checks; the
 * buffer itself is the window's (orb_msc_class.h). */
#undef  CFG_TUD_MSC_BUFSIZE
#define CFG_TUD_MSC_EP_BUFSIZE 512
#include "class/msc/msc_device.h"

#include "orb_usb_msc.h"
#include "orb_msc_class.h"
#include "display.h"            /* display_tile_lend — the window's endpoint buffer */
#include "orb_sd.h"
#include "orb_jobs.h"
#include "orb_app.h"        /* the service-tier row at the bottom of this file */

static const char *TAG = "orb_usb_msc";

#if CONFIG_ORB_USB_MSC

#define MSC_NVS_PARTITION "storage"     /* as the MTP mode: see partitions.csv */
#define MSC_NVS_NAMESPACE "orb.os"
/* The MTP mode's key is usb_files and is deliberately not reused: an orb
 * upgraded from a build that armed MTP must not find itself exporting a raw LUN
 * on the strength of a press that meant something else. */
#define MSC_NVS_KEY       "usb_disk"

/* PENDING is the claim boot's word, not the press's: this boot was made to hand
 * over, the worker owns the job, and the card has not moved yet, so the row can
 * say "starting". The press on an ordinary boot arms instead (s_arming).
 * (Until 2026-11-09 the window froze the glass, its whole tile ring lent away; it
 * now keeps drawing on one tile while the class holds the other.) */
enum { MSC_OFF, MSC_PENDING, MSC_ACTIVE };

static volatile int                 s_state;
static volatile bool                s_host_up;     /* set by the ATTACHED event */
static volatile bool                s_stopping;    /* the door was pressed; the reboot timer is running */
static bool                         s_claimed;     /* this boot woke as the card reader: boot_claim's mark */
static volatile bool                s_arming;      /* a press promised this boot; the reboot is on its way */
static sdmmc_card_t                *s_card;       /* the raw card, the host's for the window */
static uint8_t                     *s_buf;        /* the class's endpoint buffer */
static uint32_t                     s_buf_size;
static bool                         s_buf_tile;   /* s_buf is a display tile, not the heap's */
static bool                         s_tinyusb_up;  /* one install per boot, at most */
static char                         s_reason[48] = "";

/* ------------------------------------------------------------------ full read/write
 *
 * The MSC class asks this on every MODE_SENSE, and the component gives it a weak
 * definition that answers read-only (§10). The mode is a USB stick or it is
 * nothing, so the answer is yes for every LUN there is — which is exactly one. */
bool tud_msc_is_writable_cb(uint8_t lun)
{
    (void)lun;
    return true;
}

/* ------------------------------------------------------------------ one-shot
 *
 * Read-and-clear, not a level: a device that loses power mid-copy must come back
 * as a clock rather than as a disk nobody asked for and cannot dismiss without
 * opening the shell. */
static esp_err_t nvs_write(bool on)
{
    nvs_handle_t h;
    const esp_err_t e = nvs_open_from_partition(MSC_NVS_PARTITION, MSC_NVS_NAMESPACE,
                                                NVS_READWRITE, &h);
    if (e != ESP_OK) return e;
    esp_err_t w = on ? nvs_set_u8(h, MSC_NVS_KEY, 1) : nvs_erase_key(h, MSC_NVS_KEY);
    if (w == ESP_ERR_NVS_NOT_FOUND) w = ESP_OK;      /* clearing an unset key */
    if (w == ESP_OK) nvs_commit(h);
    nvs_close(h);
    return w;
}

static bool nvs_read(void)
{
    nvs_handle_t h;
    if (nvs_open_from_partition(MSC_NVS_PARTITION, MSC_NVS_NAMESPACE,
                                NVS_READONLY, &h) != ESP_OK) return false;
    uint8_t v = 0;
    const bool set = (nvs_get_u8(h, MSC_NVS_KEY, &v) == ESP_OK) && (v != 0);
    nvs_close(h);
    return set;
}

bool orb_usb_msc_boot_claim(void)
{
    nvs_handle_t h;
    if (nvs_open_from_partition(MSC_NVS_PARTITION, MSC_NVS_NAMESPACE,
                                NVS_READWRITE, &h) != ESP_OK) return false;
    uint8_t v = 0;
    const bool set = (nvs_get_u8(h, MSC_NVS_KEY, &v) == ESP_OK) && (v != 0);
    if (set) {
        nvs_erase_key(h, MSC_NVS_KEY);
        nvs_commit(h);
    }
    nvs_close(h);
    /* The difference from the MTP claim, and the whole reason the call sits ahead
     * of the storage ladder: this boot must NOT mount /sd, and by the time the
     * ladder asks it has to already know not to. */
    if (set) {
        /* The mark this file judges every window-open by: the press that armed the
         * promise died to make this boot, and the claim is the only thing that can
         * open a window from here (owner ruling 2026-11-19). */
        s_claimed = true;
        orb_sd_usb_claim();
        ESP_LOGW(TAG, "disk boot claimed — /sd will not mount");
    }
    return set;
}

bool orb_usb_msc_armed(void) { return nvs_read(); }

esp_err_t orb_usb_msc_set_armed(bool on)
{
    const esp_err_t e = nvs_write(on);
    if (e != ESP_OK) snprintf(s_reason, sizeof s_reason, "nvs: %s", esp_err_to_name(e));
    ESP_LOGI(TAG, "%s for the next boot (%s)", on ? "armed" : "disarmed",
             esp_err_to_name(e));
    return e;
}
/* ------------------------------------------------------------------ the device
 *
 * Force the host to re-read us — see the header note on the PHY, and §11 for why
 * this is load-bearing rather than polite: without the gap Windows keeps the
 * JTAG device instance it made at boot and never asks for the MSC descriptor. */
static void reconnect_pulse(void)
{
    tud_disconnect();
    vTaskDelay(pdMS_TO_TICKS(150));
    tud_connect();
}

static void usb_event_cb(tinyusb_event_t *event, void *arg)
{
    (void)arg;
    if (event->id == TINYUSB_EVENT_ATTACHED) {
        s_host_up = true;
        ESP_LOGI(TAG, "host has configured the device — the card is its disk");
    } else if (event->id == TINYUSB_EVENT_DETACHED) {
        /* Reported and not acted on. The mode persists by design; the card is not
         * taken back while a host might still be writing to it. */
        s_host_up = false;
        ESP_LOGW(TAG, "host let go of the card");
    }
}

/* ------------------------------------------------------------------ the LUN
 *
 * One LUN, the whole card, raw sectors. The class hands these callbacks its own
 * endpoint buffer, which is internal DMA memory a multiple of 512 long (s_buf), so a
 * READ(10)/WRITE(10) chunk is one multi-block card command straight to or from it:
 * no bounce, no allocation, no FatFs. Writes are not cached, so a SYNCHRONIZE CACHE
 * has nothing to do. The volume is exported as it is: nothing formats it here. */
void tud_msc_inquiry_cb(uint8_t lun, uint8_t vendor_id[8], uint8_t product_id[16],
                        uint8_t product_rev[4])
{
    (void)lun;
    memcpy(vendor_id, "Orb", 3);
    memcpy(product_id, "Card", 4);
    memcpy(product_rev, "1.0", 3);
}

bool tud_msc_test_unit_ready_cb(uint8_t lun)
{
    if (s_card && !s_stopping) return true;
    tud_msc_set_sense(lun, SCSI_SENSE_NOT_READY, 0x3A, 0x00);   /* medium not present */
    return false;
}

void tud_msc_capacity_cb(uint8_t lun, uint32_t *block_count, uint16_t *block_size)
{
    (void)lun;
    *block_count = s_card ? (uint32_t)s_card->csd.capacity : 0;
    *block_size  = s_card ? (uint16_t)s_card->csd.sector_size : 512;
}

/* An eject from the host changes nothing here: the card is not taken back while
 * the window holds (the header note), and the reboot is what ends it. */
bool tud_msc_start_stop_cb(uint8_t lun, uint8_t power_condition, bool start, bool load_eject)
{
    (void)lun; (void)power_condition; (void)start; (void)load_eject;
    return true;
}

static int32_t lun_io(uint8_t lun, bool write, uint32_t lba, uint32_t offset,
                      void *buffer, uint32_t bufsize)
{
    const uint32_t ss = s_card ? s_card->csd.sector_size : 0;
    if (!ss || s_stopping || offset || bufsize % ss) {
        tud_msc_set_sense(lun, SCSI_SENSE_ILLEGAL_REQUEST, 0x21, 0x00);   /* LBA out of range */
        return -1;
    }
    const esp_err_t e = write ? sdmmc_write_sectors(s_card, buffer, lba, bufsize / ss)
                              : sdmmc_read_sectors(s_card, buffer, lba, bufsize / ss);
    if (e != ESP_OK) {
        ESP_LOGE(TAG, "%s of %" PRIu32 " sectors at %" PRIu32 ": %s", write ? "write" : "read",
                 bufsize / ss, lba, esp_err_to_name(e));
        tud_msc_set_sense(lun, SCSI_SENSE_MEDIUM_ERROR, write ? 0x0C : 0x11, 0x00);
        return -1;
    }
    return (int32_t)bufsize;
}

int32_t tud_msc_read10_cb(uint8_t lun, uint32_t lba, uint32_t offset, void *buffer,
                          uint32_t bufsize)
{
    return lun_io(lun, false, lba, offset, buffer, bufsize);
}

int32_t tud_msc_write10_cb(uint8_t lun, uint32_t lba, uint32_t offset, uint8_t *buffer,
                           uint32_t bufsize)
{
    return lun_io(lun, true, lba, offset, buffer, bufsize);
}

int32_t tud_msc_scsi_cb(uint8_t lun, uint8_t const scsi_cmd[16], void *buffer, uint16_t bufsize)
{
    (void)buffer; (void)bufsize;
    switch (scsi_cmd[0]) {
    case SCSI_CMD_PREVENT_ALLOW_MEDIUM_REMOVAL:
    case 0x35:                        /* SYNCHRONIZE CACHE (10): writes are not cached */
        return 0;
    default:
        tud_msc_set_sense(lun, SCSI_SENSE_ILLEGAL_REQUEST, 0x20, 0x00);   /* invalid opcode */
        return -1;
    }
}

/* ------------------------------------------------------------------ the descriptor
 *
 * One interface, MSC, bulk pair on endpoint 1. The component builds this itself only
 * while its own MSC class is on, and ours is off (orb_msc_class.c). */
#define MSC_EP_OUT 0x01
#define MSC_EP_IN  0x81
static const uint8_t s_fs_config[] = {
    TUD_CONFIG_DESCRIPTOR(1, 1, 0, TUD_CONFIG_DESC_LEN + TUD_MSC_DESC_LEN, 0, 100),
    TUD_MSC_DESCRIPTOR(0, 0, MSC_EP_OUT, MSC_EP_IN, 64),
};

/* ------------------------------------------------------------------ the buffer
 *
 * Owner, 2026-11-09: the window pays for its buffer, the image does not. First the
 * display's second tile, lent by pointer (display_tile_lend): 18,640 B of internal
 * DMA memory nothing frees, while the glass draws on the first. Failing that, the
 * largest of 32 KB down to 4 KB the heap gives first. Whole sectors either way. */
static bool buffer_take(void)
{
    size_t sz = 0;
    s_buf = display_tile_lend(&sz);
    if (s_buf) {
        s_buf_tile = true;
        s_buf_size = (uint32_t)(sz & ~(size_t)511u);
    } else {
        for (uint32_t want = 32768; want >= 4096 && !s_buf; want -= 4096) {
            s_buf = heap_caps_aligned_alloc(4, want, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
            if (s_buf) s_buf_size = want;
        }
    }
    if (!s_buf) return false;
    orb_msc_class_set_buffer(s_buf, s_buf_size);
    ESP_LOGI(TAG, "disk window buffer: %" PRIu32 " B from %s", s_buf_size,
             s_buf_tile ? "a display tile" : "the heap");
    return true;
}

/* What one bulk transfer can carry on this controller. TinyUSB's DWC2 port programs a
 * transfer's packet count as ceil(bytes / 64) and never splits one, and the count is
 * as wide as the core was built with: GHWCFG3 says 4 + n bits. Bronze, 2026-11-09:
 * 8,192 B (128 packets) enumerated and listed; 16,384 B (256) and 18,432 B (288) left
 * Windows resetting the device five times a second, its count wrapped. The register
 * reads only once the core is clocked, so this runs after the driver is installed and
 * before the reconnect pulse lets a host send a command. */
static uint32_t the_cap(void)
{
    const usb_dwc_ghwcfg3_reg_t h = USB_DWC.ghwcfg3_reg;
    const uint32_t packets = (1u << (4 + h.pktsizewidth)) - 1u;
    const uint32_t bytes   = (1u << (11 + h.xfersizewidth)) - 1u;
    uint32_t cap = packets * 64u < bytes ? packets * 64u : bytes;
    return cap & ~511u;
}

static void buffer_give(void)
{
    if (!s_buf) return;
    orb_msc_class_set_buffer(NULL, 0);
    if (s_buf_tile) display_tile_return(s_buf);
    else heap_caps_free(s_buf);
    s_buf = NULL;
    s_buf_size = 0;
    s_buf_tile = false;
}

esp_err_t orb_usb_msc_start(void)
{
    if (!s_claimed) return ESP_ERR_INVALID_STATE;   /* the window only for claimed boots */
    if (s_state == MSC_ACTIVE) return ESP_OK;
    s_reason[0] = '\0';

    /* First and load-bearing: the card must be ours in the raw. This one call
     * unmounts /sd if the boot ladder got there first, refuses every later mount,
     * and runs the same speed ladder the mount does — a card that will not
     * enumerate at 20 MHz still deserves to show up at 4. */
    orb_sd_raw_card_t card = NULL;
    const esp_err_t he = orb_sd_hand_to_usb(&card);
    if (he != ESP_OK) {
        s_state = MSC_OFF;
        /* INVALID_STATE here has one source (ruling 2026-11-18): the open-writes
         * count refused the hand-over. A claim boot cannot normally produce it —
         * /sd never mounted, so nothing writes — but the hand-over's own refusal
         * is the guard that never trusts its caller, and if it ever fires the
         * row's %.20s window has room for the owner's sentence. */
        snprintf(s_reason, sizeof s_reason, "%s",
                 he == ESP_ERR_NOT_FOUND ? "no card in the socket"
                                         : he == ESP_ERR_INVALID_STATE ? "card busy: copying"
                                                                       : esp_err_to_name(he));
        ESP_LOGE(TAG, "nothing to hand over (%s)", esp_err_to_name(he));
        return he;
    }
    if (!buffer_take()) {
        s_state = MSC_OFF;
        snprintf(s_reason, sizeof s_reason, "no memory for the disk buffer");
        ESP_LOGE(TAG, "no display tile to spare and no 4 KB of internal DMA memory");
        orb_sd_hand_back();
        return ESP_ERR_NO_MEM;
    }
    s_card = card;

    tinyusb_config_t tusb_cfg = TINYUSB_DEFAULT_CONFIG(usb_event_cb);
    tusb_cfg.descriptor.full_speed_config = s_fs_config;
    const esp_err_t e = tinyusb_driver_install(&tusb_cfg);
    if (e != ESP_OK) {
        s_state = MSC_OFF;
        snprintf(s_reason, sizeof s_reason, "tinyusb: %s", esp_err_to_name(e));
        ESP_LOGE(TAG, "tinyusb_driver_install: %s", esp_err_to_name(e));
        s_card = NULL;
        buffer_give();
        orb_sd_hand_back();
        return e;
    }
    s_tinyusb_up = true;
    const uint32_t cap = the_cap();
    if (cap >= 512 && cap < s_buf_size) {
        ESP_LOGI(TAG, "one transfer carries %" PRIu32 " B here: the buffer is used to that",
                 cap);
        s_buf_size = cap;
        orb_msc_class_set_buffer(s_buf, s_buf_size);
    }

    s_state   = MSC_ACTIVE;
    s_host_up = tud_mounted();
    /* Last, after the class and its LUN both exist, so the descriptor the host
     * reads on the way back up is the complete one. */
    reconnect_pulse();
    ESP_LOGW(TAG, "exporting the whole card as one disk — /sd is unmounted, "
                  "and a reboot is the only thing that gives it back");
    return ESP_OK;
}

/* No unmount and no hand-back of the CARD here either, and that remains the
 * design: the host may be mid-write, and the only moment it is safe to take
 * the volume back is a boot. The press starts a 750 ms reboot timer; inside it
 * the USB side is laid down honestly first (a clean host-facing detach, then the
 * driver), and the buffer goes back to the glass. */
esp_err_t orb_usb_msc_stop(void)
{
    if (s_state != MSC_ACTIVE || s_stopping) return ESP_OK;
    s_stopping = true;
    ESP_LOGW(TAG, "rebooting out of disk mode — eject from the host first if it is copying");
    tud_disconnect();                              /* the host sees go before we vanish */
    if (s_tinyusb_up) { (void)tinyusb_driver_uninstall(); s_tinyusb_up = false; }
    s_card = NULL;
    buffer_give();
    orb_jobs_reboot_soon("USB disk mode stopped");
    return ESP_OK;
}

static void job_start(void *arg)
{
    (void)arg;
    /* The press set PENDING on the LVGL task and the menu repainted under it;
     * give that frame time to reach the glass before the console goes. */
    vTaskDelay(pdMS_TO_TICKS(150));
    if (s_state != MSC_PENDING) return;   /* withdrawn while the job queued */
    (void)orb_usb_msc_start();            /* start() itself refuses an unclaimed boot */
}
static void job_stop(void *arg)  { (void)arg; orb_usb_msc_stop(); }
static void job_arm(void *arg)
{
    (void)arg;
    /* Arming disk mode is a promise to hand the card over at the next boot, and that
     * boot kills whatever write is under way as surely as a runtime unmount would.
     * The same lock-out covers it (ruling 2026-11-18): refused while a write holds a
     * file open, with the runtime press's own reason, arming nothing and rebooting
     * nothing. Nothing waits: the owner presses again. The press may have set the
     * arm flag already, so a refusal here takes it back down — the row must not go
     * on promising a reboot that was never armed. */
    if (orb_sd_writes_open() > 0) {
        s_arming = false;
        snprintf(s_reason, sizeof s_reason, "%s", "card busy: copying");
        ESP_LOGW(TAG, "arm refused: %d write(s) open on the card — not armed, no reboot",
                 orb_sd_writes_open());
        return;
    }
    const esp_err_t e = orb_usb_msc_set_armed(true);
    if (e != ESP_OK) { s_arming = false; return; }
    orb_jobs_reboot_soon("USB disk mode armed");
}

static esp_err_t post(orb_job_fn job)
{
    const esp_err_t e = orb_jobs_post(job, NULL, 0);
    if (e == ESP_OK) return ESP_OK;
    snprintf(s_reason, sizeof s_reason, "worker busy");
    ESP_LOGW(TAG, "%s: the worker refused the job (%s) — nothing changed",
             __func__, esp_err_to_name(e));
    return e;
}

/* A press means "restart me as the card reader", and the reboot is the mode. The
 * card has not moved on a boot like this, its glass is still drawing, its worker
 * is still landing copies, and a live handover would take the volume out from
 * under all of it while the owner's finger was still on the wheel — so the press
 * writes the promise and lets the boot do the moving. The claim stays the one
 * door to the window itself (owner ruling 2026-11-19, usb-write-lock §7; the
 * window's exit press lives on the card-reader boot, where D38 is honoured).
 * Armed is the promise's own word: a press while armed cancels it instead, which
 * usb_opt_sel routes to the disarm. */
esp_err_t orb_usb_msc_request_start(void)
{
    if (s_state == MSC_ACTIVE) return ESP_OK;
    if (s_claimed) {
        /* The boot that woke as the card reader keeps its own promise here and
         * only here. The state flips synchronously, on the press's own task, so
         * the last frame before the console goes reads the true label. */
        if (s_state == MSC_OFF) s_state = MSC_PENDING;
        const esp_err_t e = post(job_start);
        if (e != ESP_OK) s_state = MSC_OFF;   /* the worker refused: nothing pending */
        return e;
    }
    /* A copy is landing (usb-write-lock): refuse at the press, before anything is
     * armed and before any reboot is promised. Refused here, the menu stays and the
     * row reads "failed: card busy: copying"; an accepted press answers the same
     * promise the boot ladder answers, one NVS word and a restart. */
    if (orb_sd_writes_open() > 0) {
        snprintf(s_reason, sizeof s_reason, "card busy: copying");
        ESP_LOGW(TAG, "USB disk refused at the press: %d write(s) open on the card",
                 orb_sd_writes_open());
        return ESP_ERR_INVALID_STATE;
    }
    s_arming = true;
    s_reason[0] = '\0';
    const esp_err_t e = post(job_arm);
    if (e != ESP_OK) s_arming = false;        /* the worker refused: no promise, no reboot */
    return e;
}

esp_err_t orb_usb_msc_request_stop(void) { return post(job_stop); }

static void job_disarm(void *arg)
{
    (void)arg;
    s_arming = false;                        /* a cancel outranks the press's own flag */
    (void)orb_usb_msc_set_armed(false);
}

esp_err_t orb_usb_msc_request_disarm(void)
{
    if (s_state == MSC_ACTIVE) return ESP_ERR_INVALID_STATE;  /* armed is a boot's word */
    return post(job_disarm);
}

/* ------------------------------------------------------------------ the state

Readers here touch RAM and one NVS word, and nothing else — the same budget the
MTP row ran on, which is what makes them safe to call from a render callback on
the LVGL task and from httpd alike. No card I/O, no network, no allocation. */
bool orb_usb_msc_active(void)  { return s_state == MSC_ACTIVE; }
bool orb_usb_msc_host_up(void) { return s_state == MSC_ACTIVE && s_host_up; }
bool orb_usb_msc_window_open(void) { return s_state == MSC_PENDING || s_state == MSC_ACTIVE; }
bool orb_usb_msc_stopping(void) { return s_stopping; }

const char *orb_usb_msc_state(void)
{
    if (s_stopping)            return "stopping";
    if (s_state == MSC_ACTIVE)   return s_host_up ? "host connected" : "disk up, no host";
    if (s_state == MSC_PENDING)  return "starting";
    /* Between the press and the reboot this boot has promised everything the
     * mode will do; the card moves with the boot, and the row says so. */
    if (s_arming)                return "restarting";
    if (orb_usb_msc_armed())     return "next boot: disk";
    if (s_reason[0])             return "failed";
    return "off";
}

const char *orb_usb_msc_reason(void) { return s_reason[0] ? s_reason : ""; }
/* ------------------------------------------------------------------ the row

One feature, one row, in the service tier — the same row orb_usb_mtp.c exports,
because it is the same feature with a different class behind it and the owner has
no reason to learn two addresses. The hooks honour the ABI's hard rule:
opt_label/opt_value run on the LVGL task and may not touch the card, the network
or NVS, so every string is a literal chosen from RAM state and every press is a
post. */
/* One row, the door. There used to be a second row under this one carrying the
 * one fact a press makes true ("Whole card, one disk, writable"), and it was the
 * item the owner reported as unclickable: opt_sel answered nothing for it, so the
 * cursor stopped there, a press did nothing, and the page read as a dead menu
 * entry. The shell has no inert-row kind (D12), so the fact lives in the action
 * row's own value instead — one line, where it reads as part of the door rather
 * than as a door that does not open. */
#define USB_ROW_ACTION  0        /* press: restart as the reader, or take the card back */
#define USB_ROW_N       1

/* A press promises the card to the computer and restarts this boot to keep the
 * promise: the mode has never been live, and never will be (owner ruling
 * 2026-11-19) — the label says the whole truth because a restart is the whole
 * transaction. The armed row state is the stale promise's cancel, not this press. */
static const char *const s_act_off   = "Restart as card reader";
static const char *const s_act_armed = "Cancel the next boot";
/* The only way out, and the honest label: stopping means a reboot, because the
 * console this mode gave up comes back no other way and because the card must
 * not be remounted under a host that may still be writing. PENDING and the note
 * row carry it too, so this row's own press is the door, found blind or not (the
 * window froze the glass until 2026-11-09; it draws on one tile now). */
static const char *const s_act_on    = "Press to restart, stop sharing";
/* The note's whole job was saying what the press makes true, before it is true.
 * It now says it from the action row's value slot (see USB_ROW_ACTION): during a
 * window the label carries the door instead, because the glass paints no frames
 * then and a fact nobody can press is worth less than a press that gets the dial
 * back. The card is blank to the dial until the reboot that follows a share — the
 * orb puts the volume down completely before handing it over, which is why this
 * mode cannot corrupt a volume it also mounts. */
static const char *const s_note_off = "whole card, writable";
static char s_val[40];

static int usb_opt_count(orb_app_t *app) { (void)app; return USB_ROW_N; }

static const char *usb_opt_label(orb_app_t *app, int idx)
{
    (void)app; (void)idx;
    /* While the mode holds — or is committed to holding — the card, the row
     * carries the door. The glass cannot repaint during the window, so the row
     * the owner sees selected when the freeze lands is the row they will press
     * blind, and it must read as the exit. */
    if (s_state == MSC_ACTIVE || s_state == MSC_PENDING) return s_act_on;
    if (orb_usb_msc_armed())                             return s_act_armed;
    return s_act_off;
}

/* Reads state only. The host-up flag arrives from the ATTACHED event rather than
 * a poll, so nothing here touches the USB stack on the LVGL task. */
static const char *usb_opt_value(orb_app_t *app, int idx)
{
    (void)app;
    if (idx != USB_ROW_ACTION) return "";
    const char *st = orb_usb_msc_state();
    /* "off" says nothing the label does not already say, and the row's one job
     * is a press: what a press buys is the answer worth the space. */
    if (!strcmp(st, "off")) return s_note_off;
    if (st[0] == 'f' && orb_usb_msc_reason()[0]) {
        snprintf(s_val, sizeof s_val, "%.14s: %.20s", st, orb_usb_msc_reason());
        return s_val;
    }
    return st;
}

static void usb_opt_sel(orb_app_t *app, int idx)
{
    (void)app;
    /* A press during a window means the door, whichever row the selection
     * drifted to while the glass was frozen: opt_label put the exit on every
     * row for exactly this, and opt_sel honours that promise. The request is a
     * post and a reboot, so nothing here touches the card or the USB stack. */
    if (s_state == MSC_ACTIVE || s_state == MSC_PENDING) {
        (void)orb_usb_msc_request_stop();
        return;
    }
    if (idx != USB_ROW_ACTION) return;         /* the shell bounds it; belt and bracer */
    if (orb_usb_msc_armed())             (void)orb_usb_msc_request_disarm();
    else                                 (void)orb_usb_msc_request_start();
}

/* Hold is the drift-proof door. The router offers it before the hold-to-home
 * rule spends it (orb_app.h, opt_long), and while the mode owns the card there
 * is nothing else a hold could usefully do on this page: home would switch a
 * screen the glass cannot repaint. True means the hold was the exit; false
 * leaves it the ordinary hold-to-home. */
static bool usb_opt_long(orb_app_t *app)
{
    (void)app;
    if (s_state != MSC_ACTIVE && s_state != MSC_PENDING) return false;
    (void)orb_usb_msc_request_stop();
    return true;
}

/* Nothing to build: there is no face, and every state the hooks read is RAM or an
 * NVS word this file already opened during the boot ladder. */
static esp_err_t usb_init(orb_app_t *app) { (void)app; return ESP_OK; }

static void usb_opt_arm(orb_app_t *app, bool armed) { (void)app; (void)armed; }

static const orb_app_iface_t s_usb_iface = {
    .init      = usb_init,
    .opt_count = usb_opt_count,
    .opt_label = usb_opt_label,
    .opt_value = usb_opt_value,
    .opt_sel   = usb_opt_sel,
    .opt_arm   = usb_opt_arm,
    .opt_long  = usb_opt_long,
};

orb_app_t orb_app_usb_files_row = {
    .slug      = "usb-files",
    .alias     = NULL,
    /* Named for what the host gets, which in this build is a disk. The slug stays
     * usb-files so the one address the owner has ever had for this row does not
     * move when the class behind it changes. */
    .title     = "USB Drive",
    .kind      = ORB_APP_KIND_APP,
    .is_home   = false,
    .behaviour_kind = ORB_BEHAVIOUR_NONE,
    .art_offset = 0,
    .art_bytes  = 0,
    .art_slot   = -1,
    .flash_slot = -1,          /* no card slot, and no card to put one on */
    .iface     = &s_usb_iface,
    .installed = true,
};

#else  /* !CONFIG_ORB_USB_MSC ---------------------------------------------- */

/* The header promises boot_claim answers false when the feature is out of the
 * build, so the boot ladder calls it unguarded. Nothing here claims the card, so
 * an MTP build mounts /sd exactly as it always did. */
bool orb_usb_msc_boot_claim(void) { return false; }
bool orb_usb_msc_window_open(void) { return false; }
bool orb_usb_msc_stopping(void) { return false; }

#endif /* CONFIG_ORB_USB_MSC */
