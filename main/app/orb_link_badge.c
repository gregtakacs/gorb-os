/* orb_link_badge.c — Studio Mode's link mark (O3). Contract in orb_link_badge.h.
 *
 * The DEV badge's recipe (orb_dev_badge.c): a pill on the top layer, floating, not clickable,
 * its box claimed in the keep-out registry so the direct-push compositor never paints over it.
 * It differs in that it comes and goes: a 500 ms LVGL timer asks orb_studio whether a session
 * is up (and whether an update runs), and shows, relabels or hides the pill only when the
 * answer changes, so the timer costs a comparison per tick and nothing on the glass.
 *
 * BF v1.9.1 adds the note card (orb_link_badge_note): the same timer shows a note any task
 * asked for, for its time, in its own keep-out box (GFX_KO_NOTE). */
#include "orb_link_badge.h"

#include <stdio.h>
#include <string.h>

#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "lvgl.h"
#include "orb_gfx.h"
#include "orb_studio.h"
#include "orb_app.h"
#include "orb_studio_core.h"   /* BF8: an app's title is cleaned like any untrusted name */
#include "orb_claim_words.h"

#define TAG "linkbadge"

/* Under the DEV pill (24..52): the chord of the 466 px glass at y=82 is +/-182 px, so a 40 px
 * half-width sits well inside the circle. */
#define LINK_W   80              /* the pill's least width; "receiving 1/3 43%" grows it */
#define LINK_H   24
#define LINK_TOP 58
#define LINK_MS  500
/* BF v1.9.1: the note card, low on the glass. At 70 px above the bottom of the 466 px circle
 * its chord is +/-166 px, so a 280 px card of up to four lines stays inside it. */
#define NOTE_W      280
#define NOTE_BOTTOM 60
#define NOTE_RISE   40               /* it slides up this far as it appears */

static lv_obj_t *s_pill;
static lv_obj_t *s_text;
static char      s_shown[24];            /* "" = hidden */

static lv_obj_t *s_note;
static lv_obj_t *s_note_text;
static portMUX_TYPE s_note_mux = portMUX_INITIALIZER_UNLOCKED;
static char      s_note_want[ORB_LINK_NOTE_MAX + 1];    /* the last asked for, under the mux */
static uint32_t  s_note_ms, s_note_gen, s_note_seen;
static int64_t   s_note_until;           /* uptime us the card hides at; 0 = hidden */

void orb_link_badge_note(const char *text, uint32_t ms)
{
    if (!text || !text[0] || !ms) return;
    portENTER_CRITICAL(&s_note_mux);
    size_t i = 0;
    for (; text[i] && i < ORB_LINK_NOTE_MAX; i++) s_note_want[i] = text[i];
    s_note_want[i] = '\0';
    s_note_ms = ms;
    s_note_gen++;
    portEXIT_CRITICAL(&s_note_mux);
}

static void note_rise(void *obj, int32_t v) { lv_obj_set_style_translate_y(obj, v, 0); }

static void note_tick(void)
{
    char text[ORB_LINK_NOTE_MAX + 1];
    uint32_t ms = 0;
    bool fresh = false;
    portENTER_CRITICAL(&s_note_mux);
    if (s_note_gen != s_note_seen) {
        s_note_seen = s_note_gen;
        memcpy(text, s_note_want, sizeof text);
        ms = s_note_ms;
        fresh = true;
    }
    portEXIT_CRITICAL(&s_note_mux);
    const int64_t now = esp_timer_get_time();
    if (fresh) {
        lv_label_set_text(s_note_text, text);
        lv_obj_set_hidden(s_note, false);
        lv_obj_update_layout(s_note);
        lv_area_t a;
        lv_obj_get_coords(s_note, &a);
        gfx_keepout_set(GFX_KO_NOTE, a.x1, a.y1 - 2, a.x2, a.y2 + NOTE_RISE);
        lv_anim_t an;
        lv_anim_init(&an);
        lv_anim_set_var(&an, s_note);
        lv_anim_set_values(&an, NOTE_RISE, 0);
        lv_anim_set_duration(&an, 250);
        lv_anim_set_exec_cb(&an, note_rise);
        lv_anim_start(&an);
        s_note_until = now + (int64_t)ms * 1000;
        return;
    }
    if (s_note_until && now >= s_note_until) {
        s_note_until = 0;
        lv_obj_set_hidden(s_note, true);
        gfx_keepout_clear(GFX_KO_NOTE);
    }
}

#define HELD_AFTER_US (15LL * 1000000)   /* the dial is up and its first app drawn by then */
static bool s_held_said;

void orb_link_badge_held(void)
{
    const orb_app_t *first = NULL;
    int n = 0;
    for (size_t i = 0; i < orb_app_rows(); i++) {
        const orb_app_t *a = orb_app_row(i);
        if (!a || !orb_app_is_card(a) || a->sig_state != ORB_APP_SIG_HELD || !a->slug ||
            !orb_app_card_held(a->slug))
            continue;
        if (!n++) first = a;
    }
    if (!first) return;
    char title[17];   /* <= 16 bytes, rune-whole: twice in the longer sentence (126 B) fits the 160 */
    if (orb_studio_core_glass_name(first->title && first->title[0] ? first->title : first->slug, title,
                                   sizeof title) == 0)
        snprintf(title, sizeof title, "This app");
    char text[ORB_LINK_NOTE_MAX + 96];   /* the sentence fits 160; the slack quiets -Wformat-truncation */
    if (n > 1) snprintf(text, sizeof text, ORB_APP_W_HELD_MORE, title, n - 1, title);
    else snprintf(text, sizeof text, ORB_APP_W_HELD, title, title);
    ESP_LOGW(TAG, "held: %s (%d held)", first->slug, n);
    orb_link_badge_note(text, 10000);
}

static void badge_tick(lv_timer_t *t)
{
    (void)t;
    if (!s_held_said && esp_timer_get_time() >= HELD_AFTER_US) {   /* BF8: once a boot */
        s_held_said = true;
        orb_link_badge_held();
    }
    if (s_note) note_tick();
    char want[sizeof s_shown] = "";
    int x = 0, n = 0;
    if (orb_studio_step(&x, &n)) snprintf(want, sizeof want, "update %d/%d", x, n);
    else if (orb_studio_receiving(want, sizeof want)) { /* BF7: "receiving 43%" */ }
    else if (orb_studio_on()) snprintf(want, sizeof want, "STUDIO");
    if (!strcmp(want, s_shown)) return;
    snprintf(s_shown, sizeof s_shown, "%s", want);
    if (!want[0]) {
        lv_obj_set_hidden(s_pill, true);
        gfx_keepout_clear(GFX_KO_LINK);
        return;
    }
    lv_label_set_text(s_text, want);
    lv_obj_set_hidden(s_pill, false);
    lv_obj_update_layout(s_pill);
    lv_area_t a;
    lv_obj_get_coords(s_pill, &a);
    gfx_keepout_clear(GFX_KO_LINK);          /* the box may have shrunk: the old one repaints */
    gfx_keepout_set(GFX_KO_LINK, a.x1, a.y1, a.x2, a.y2);
}

/* The note card: built hidden; not fatal when it cannot be (the notes just go unseen). */
static void note_init(lv_obj_t *top)
{
    s_note = lv_obj_create(top);
    if (!s_note) return;
    s_note_text = lv_label_create(s_note);
    if (!s_note_text) {
        lv_obj_delete(s_note);
        s_note = NULL;
        return;
    }
    lv_obj_set_width(s_note, NOTE_W);
    lv_obj_set_height(s_note, LV_SIZE_CONTENT);
    lv_obj_align(s_note, LV_ALIGN_BOTTOM_MID, 0, -NOTE_BOTTOM);
    lv_obj_set_style_bg_color(s_note, lv_color_make(0x20, 0x24, 0x2A), 0);
    lv_obj_set_style_bg_opa(s_note, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(s_note, 14, 0);
    lv_obj_set_style_border_width(s_note, 1, 0);
    lv_obj_set_style_border_color(s_note, lv_color_make(0x2E, 0x6F, 0x5E), 0);
    lv_obj_set_style_pad_hor(s_note, 14, 0);
    lv_obj_set_style_pad_ver(s_note, 10, 0);
    lv_obj_set_scrollable(s_note, false);
    lv_obj_set_scrollbar_mode(s_note, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_floating(s_note, true);
    lv_obj_set_clickable(s_note, false);
    lv_obj_set_width(s_note_text, lv_pct(100));
    lv_label_set_long_mode(s_note_text, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_set_style_text_align(s_note_text, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(s_note_text, lv_color_white(), 0);
    lv_obj_set_style_text_font(s_note_text, &lv_font_montserrat_14, 0);
    lv_label_set_text(s_note_text, "");
    lv_obj_set_hidden(s_note, true);
}

esp_err_t orb_link_badge_init(void)
{
    if (s_pill) return ESP_OK;
    lv_obj_t *top = lv_layer_top();
    if (!top) return ESP_FAIL;
    s_pill = lv_obj_create(top);
    if (!s_pill) return ESP_ERR_NO_MEM;
    s_text = lv_label_create(s_pill);
    if (!s_text) {
        lv_obj_delete(s_pill);
        s_pill = NULL;
        return ESP_ERR_NO_MEM;
    }
    lv_obj_set_size(s_pill, LV_SIZE_CONTENT, LINK_H);
    lv_obj_set_style_min_width(s_pill, LINK_W, 0);
    lv_obj_set_style_pad_hor(s_pill, 10, 0);
    lv_obj_align(s_pill, LV_ALIGN_TOP_MID, 0, LINK_TOP);
    lv_obj_set_style_bg_color(s_pill, lv_color_make(0x2E, 0x6F, 0x5E), 0);
    lv_obj_set_style_bg_opa(s_pill, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(s_pill, LINK_H / 2, 0);
    lv_obj_set_style_border_width(s_pill, 0, 0);
    lv_obj_set_style_pad_ver(s_pill, 0, 0);
    lv_obj_set_scrollable(s_pill, false);
    lv_obj_set_scrollbar_mode(s_pill, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_floating(s_pill, true);
    lv_obj_set_clickable(s_pill, false);
    lv_obj_set_style_text_color(s_text, lv_color_white(), 0);
    lv_obj_set_style_text_font(s_text, &lv_font_montserrat_14, 0);
    lv_label_set_text(s_text, "");
    lv_obj_center(s_text);
    lv_obj_set_hidden(s_pill, true);
    note_init(top);
    if (!lv_timer_create(badge_tick, LINK_MS, NULL)) {
        lv_obj_delete(s_pill);
        s_pill = NULL;
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}
