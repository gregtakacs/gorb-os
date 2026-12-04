/* The setup screen — contract in setup_view.h (app-platform-plan §66).
 *
 * The QR is built the way menu_view.c's ABOUT builds its code: LVGL's qrcodegen into
 * a PSRAM plane of one pixel per module, drawn through one image scaled up nearest. No
 * lv_qrcode widget, whose draw buffer would come from the LVGL pool. Black on white
 * with the spec's four-module quiet zone, because the glass around it is black and a
 * scanner needs the light border to find the code.
 *
 * Two payloads. The default joins the hotspot: "WIFI:T:nopass;S:orb-XXXX;;" is the
 * ZXing Wi-Fi code every current phone camera reads (iOS offers a Join card, Android
 * joins on confirm); the hotspot is open by design, so nothing secret is in it. Once
 * joined, the captive page opens by itself. Holding the knob swaps in the page's
 * address, for the phone that does not read Wi-Fi codes and has joined by hand. */
#include "setup_view.h"

#include <stdio.h>
#include <string.h>

#include "esp_attr.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "lvgl.h"
#include "libs/qrcode/qrcodegen.h"

#include "knob.h"
#include "orb_net.h"
#include "orb_sdw.h"        /* sdw-design §4.1: the SD card erase card */
#include "orb_sdw_core.h"   /* ORB_SDW_WAITING / CONFIRMED */
#include "orb_confirm.h"    /* BF §3: the cable claim's card, painted here in a setup boot */

#include "orb_claim_words.h"   /* v1.9.8: ORB_EMPTY_W_SETUP */
#include "orb_link_badge.h"    /* v1.9.16e: the pill stands lower than this screen's title */

static const char *TAG = "setup";

#define QR_VER_MAX   4                 /* "WIFI:T:nopass;S:orb-ABCD;;" is version 2 */
#define QR_QUIET     4
#define QR_SIDE_MAX  (QR_VER_MAX * 4 + 17 + 2 * QR_QUIET)
#define QR_GLASS_PX  224               /* the code's side on the glass, at most     */
#define BLANK_AFTER_MS (120 * 1000)    /* §66 (plan P3): an AMOLED left on a QR burns */
#define PAGE_URL     "http://192.168.4.1/"

EXT_RAM_BSS_ATTR static uint16_t s_qr_px[QR_SIDE_MAX * QR_SIDE_MAX];
static lv_image_dsc_t s_qr_dsc;

static lv_obj_t *s_scr, *s_box, *s_img, *s_title, *s_hint, *s_alt;
static char      s_ssid[33];
static bool      s_url_mode;           /* false: the join code; true: the address  */
static bool      s_blank;
static int64_t   s_last_touch_us;
/* PSRAM: the erase card adds no internal RAM (sdw-design §4.3). LVGL task only. */
EXT_RAM_BSS_ATTR static uint8_t s_sdw_shown;     /* 0 the QR, 1 the erase card asking, 2 its yes */
EXT_RAM_BSS_ATTR static int64_t s_sdw_until_us;  /* when the yes gives the glass back to the QR  */
EXT_RAM_BSS_ATTR static bool    s_cf_shown;      /* BF §3: K1's confirm card holds the glass     */
/* v1.9.17: the joined card (orb_net_setup_joined's 1 or 2) holds the glass, 0 the code */
EXT_RAM_BSS_ATTR static int     s_joined_shown;
EXT_RAM_BSS_ATTR static char    s_joined_net[33];

#define SDW_YES_SHOWN_MS 4000

/* Encode text into the plane and point the image at it. False only if the text does
 * not fit a version-4 code, which neither payload comes near. */
static bool qr_build(const char *text)
{
    uint8_t tmp[qrcodegen_BUFFER_LEN_FOR_VERSION(QR_VER_MAX)];
    uint8_t qr[qrcodegen_BUFFER_LEN_FOR_VERSION(QR_VER_MAX)];
    if (!qrcodegen_encodeText(text, tmp, qr, qrcodegen_Ecc_MEDIUM, 1, QR_VER_MAX,
                              qrcodegen_Mask_AUTO, true)) {
        ESP_LOGE(TAG, "\"%s\" does not fit a version-%d code", text, QR_VER_MAX);
        return false;
    }
    const int size = qrcodegen_getSize(qr), n = size + 2 * QR_QUIET;
    for (int y = 0; y < n; y++)
        for (int x = 0; x < n; x++)
            s_qr_px[y * n + x] =
                qrcodegen_getModule(qr, x - QR_QUIET, y - QR_QUIET) ? 0x0000 : 0xFFFF;
    memset(&s_qr_dsc, 0, sizeof s_qr_dsc);
    s_qr_dsc.header.magic  = LV_IMAGE_HEADER_MAGIC;
    s_qr_dsc.header.cf     = LV_COLOR_FORMAT_RGB565;
    s_qr_dsc.header.w      = (uint32_t)n;
    s_qr_dsc.header.h      = (uint32_t)n;
    s_qr_dsc.header.stride = (uint32_t)n * 2u;
    s_qr_dsc.data_size     = (uint32_t)(n * n * 2);
    s_qr_dsc.data          = (const uint8_t *)s_qr_px;

    const int mod = QR_GLASS_PX / n;   /* whole pixels per module: edges stay sharp */
    lv_image_set_src(s_img, &s_qr_dsc);
    lv_obj_set_size(s_img, n, n);
    lv_image_set_pivot(s_img, n / 2, n / 2);
    lv_image_set_scale(s_img, (uint32_t)(mod * 256));
    lv_obj_align(s_img, LV_ALIGN_CENTER, 0, 4);
    lv_obj_invalidate(s_scr);
    return true;
}

static void show_mode(void)
{
    if (s_url_mode) {
        qr_build(PAGE_URL);
        lv_label_set_text(s_title, "Open in a browser");
        lv_label_set_text_fmt(s_hint, "after joining %s", s_ssid);
        lv_label_set_text(s_alt, "hold for the join code");
    } else {
        char payload[64];
        snprintf(payload, sizeof payload, "WIFI:T:nopass;S:%s;;", s_ssid);
        qr_build(payload);
        lv_label_set_text(s_title, s_ssid);
        lv_label_set_text(s_hint, ORB_EMPTY_W_SETUP);     /* v1.9.8: what the code is for */
        lv_label_set_text(s_alt, "hold for " PAGE_URL);
    }
}

/* sdw-design §4.1: the erase card borrows the screen's own three labels and hides the QR,
 * so it adds no LVGL object. 1 asks, 2 says the yes is stored, 0 gives the QR back. */
static void sdw_show(uint8_t what)
{
    s_sdw_shown = what;
    if (what == 0) {
        s_joined_shown = 0;                        /* the code is back: a join is shown afresh */
        lv_obj_remove_flag(s_img, LV_OBJ_FLAG_HIDDEN);
        lv_label_set_long_mode(s_hint, LV_LABEL_LONG_CLIP);
        lv_obj_set_width(s_hint, LV_SIZE_CONTENT);
        lv_obj_align(s_hint, LV_ALIGN_CENTER, 0, 142);
        show_mode();
        return;
    }
    lv_obj_add_flag(s_img, LV_OBJ_FLAG_HIDDEN);
    lv_label_set_long_mode(s_hint, LV_LABEL_LONG_WRAP);
    lv_obj_set_width(s_hint, 330);
    lv_obj_align(s_hint, LV_ALIGN_CENTER, 0, 0);
    if (what == 1) {
        lv_label_set_text(s_title, "Erase SD card?");
        lv_label_set_text(s_hint, "Press to erase everything on the card. Turn to keep it.");
        lv_label_set_text(s_alt, "apps you installed stay");
    } else {
        lv_label_set_text(s_title, "Card erase set");
        lv_label_set_text(s_hint, "The card will be erased when the orb restarts.");
        lv_label_set_text(s_alt, "");
    }
    lv_obj_invalidate(s_scr);
}

/* BF §3 (docs/specs/bf-v191-bench-fixes-firmware.md §3.2): no menu runs in a setup boot, so the
 * physical-knob ask (orb_confirm) is painted here, the erase card's way: the screen's own three
 * labels, the QR hidden. The words are the asker's (orb_claim_words.h), never this file's. */
static void confirm_show(const char *title, const char *body)
{
    s_cf_shown = true;
    lv_obj_add_flag(s_img, LV_OBJ_FLAG_HIDDEN);
    lv_label_set_long_mode(s_hint, LV_LABEL_LONG_WRAP);
    lv_obj_set_width(s_hint, 330);
    lv_obj_align(s_hint, LV_ALIGN_CENTER, 0, 0);
    lv_label_set_text(s_title, title);
    lv_label_set_text(s_hint, body);
    lv_label_set_text(s_alt, "");
    lv_obj_invalidate(s_scr);
}

/* v1.9.17 (owner 2026-12-04: the QR stayed for minutes after the Wi-Fi was in): once the orb
 * holds a lease the code has done its job and leaves the glass at once, the erase card's way (the
 * screen's own labels, the QR hidden). 0 gives the code back (the lease went). */
static void joined_show(int phase, const char *net)
{
    if (phase == 0) { sdw_show(0); return; }
    s_joined_shown = phase;
    lv_obj_add_flag(s_img, LV_OBJ_FLAG_HIDDEN);
    lv_label_set_long_mode(s_hint, LV_LABEL_LONG_WRAP);
    lv_obj_set_width(s_hint, 330);
    lv_obj_align(s_hint, LV_ALIGN_CENTER, 0, 0);
    lv_label_set_text(s_title, ORB_SETUP_W_JOINED);
    lv_label_set_text(s_hint, net);
    lv_label_set_text(s_alt, phase == 2 ? ORB_SETUP_W_RESTARTING : ORB_SETUP_W_ON_PHONE);
    lv_obj_invalidate(s_scr);
    ESP_LOGI(TAG, "glass: joined \"%s\", %s", net, phase == 2 ? "restarting" : "held for the phone");
}

static void set_blank(bool blank)
{
    if (blank == s_blank) return;
    s_blank = blank;
    /* Black is off on an AMOLED: hiding the box leaves every pixel dark. */
    if (blank) lv_obj_add_flag(s_box, LV_OBJ_FLAG_HIDDEN);
    else       lv_obj_remove_flag(s_box, LV_OBJ_FLAG_HIDDEN);
    ESP_LOGI(TAG, "glass %s", blank ? "blanked (2 min untouched; any knob event wakes it)"
                                    : "lit");
}

/* The knob, polled on the LVGL task the way the dial's screens poll it. A turn or a
 * press while blank only wakes the glass; a hold swaps the payload. */
static void poll_cb(lv_timer_t *t)
{
    (void)t;
    knob_poll();
    const int32_t turn  = knob_take_delta();
    const bool    press = knob_take_press();
    const bool    hold  = knob_take_long_press();
    (void)knob_take_push_delta();
    (void)knob_take_push_end();
    const int64_t now = esp_timer_get_time();

    /* BF §3: the claim's card owns the knob while it asks. The knob here is the driver itself,
     * never the router's injected events, so only a hand answers it: a press is yes, a turn or a
     * hold is no, and nothing answered is K1's own 60 s timeout. */
    const char *ct = NULL, *cb = NULL;
    uint32_t cleft = 0;
    if (orb_confirm_pending(&ct, &cb, &cleft)) {
        if (!s_cf_shown) { set_blank(false); confirm_show(ct, cb); }
        s_last_touch_us = now;
        if (press) orb_confirm_answer(true);
        else if (turn || hold) orb_confirm_answer(false);
        return;
    }
    if (s_cf_shown) {
        s_cf_shown = false;
        sdw_show(0);                               /* the QR, as the erase card gives it back */
    }

    /* The erase card owns the knob while it asks. It wakes a dark glass when it arrives, so
     * the press that answers it is a press on a lit card, and the core's own 1.5 s arm makes
     * a press already under way when the ask landed neither a yes nor a no. */
    const int sdw = orb_sdw_glass_poll();
    if (sdw == ORB_SDW_WAITING) {
        if (s_sdw_shown != 1) { set_blank(false); sdw_show(1); }
        s_last_touch_us = now;
        if (press) {
            if (orb_sdw_glass_answer(true)) { sdw_show(2); s_sdw_until_us = now + SDW_YES_SHOWN_MS * 1000LL; }
        } else if (turn || hold) {
            orb_sdw_glass_answer(false);
        }
        return;
    }
    if (s_sdw_shown == 1 || (s_sdw_shown == 2 && now >= s_sdw_until_us)) sdw_show(0);

    /* v1.9.17: the joined card, lit, as soon as the lease lands; the knob has nothing to do on it */
    if (s_sdw_shown == 0) {
        const int joined = orb_net_setup_joined(s_joined_net, sizeof s_joined_net);
        if (joined != s_joined_shown) {
            set_blank(false);
            joined_show(joined, s_joined_net);
        }
        if (joined) { s_last_touch_us = now; return; }
    }

    if (turn || press || hold) {
        s_last_touch_us = now;
        if (s_blank) { set_blank(false); return; }
        if (hold) { s_url_mode = !s_url_mode; show_mode(); }
        return;
    }
    if (!s_blank && now - s_last_touch_us > (int64_t)BLANK_AFTER_MS * 1000) set_blank(true);
}

static lv_obj_t *label(lv_obj_t *parent, const lv_font_t *font, uint32_t rgb, int y)
{
    lv_obj_t *l = lv_label_create(parent);
    lv_obj_set_style_text_font(l, font, 0);
    lv_obj_set_style_text_color(l, lv_color_hex(rgb), 0);
    lv_obj_set_style_text_align(l, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_align(l, LV_ALIGN_CENTER, 0, y);
    return l;
}

/* v1.9.16d F-glass: the title (28 px, centred 150 px above the middle: y ~68..98) and the cable
 * claim's knob question share the Studio pill's band; v1.9.16e: while this screen is up the pill
 * stands lower, between the title and the code, clear of every line (orb_link_badge). */
static bool setup_band_taken(void)
{
    return s_scr && lv_screen_active() == s_scr;
}

esp_err_t setup_view_start(void)
{
    orb_net_ap_ssid(s_ssid, sizeof s_ssid);

    s_scr = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(s_scr, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(s_scr, LV_OPA_COVER, 0);
    lv_obj_remove_flag(s_scr, LV_OBJ_FLAG_SCROLLABLE);

    /* Everything lives in one transparent box so blanking is one flag. */
    s_box = lv_obj_create(s_scr);
    lv_obj_remove_style_all(s_box);
    lv_obj_set_size(s_box, LV_PCT(100), LV_PCT(100));
    lv_obj_center(s_box);
    lv_obj_remove_flag(s_box, LV_OBJ_FLAG_SCROLLABLE);

    s_img = lv_image_create(s_box);
    lv_image_set_antialias(s_img, false);   /* nearest: a blurred module will not scan */

    /* The round glass: lines sit where the circle is wide enough for them. */
    s_title = label(s_box, &lv_font_montserrat_28, 0xEDEDED, -150);
    s_hint  = label(s_box, &lv_font_montserrat_18, 0xEDEDED, 142);
    s_alt   = label(s_box, &lv_font_montserrat_14, 0x8C8C8C, 170);   /* 14, 18, 28, 48: the fonts sdkconfig.defaults ships */

    show_mode();
    lv_screen_load(s_scr);
    orb_link_badge_band_probe(setup_band_taken);   /* F-glass */
    s_last_touch_us = esp_timer_get_time();
    lv_timer_create(poll_cb, 20, NULL);
    ESP_LOGW(TAG, "setup screen up: join code for \"%s\" (hold the knob for %s)",
             s_ssid, PAGE_URL);
    return ESP_OK;
}
