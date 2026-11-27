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
#define NOTE_RISE_MS 250             /* in this long */

static lv_obj_t *s_pill;
static lv_obj_t *s_text;
static char      s_shown[24];            /* "" = hidden */

static lv_obj_t *s_note;
static lv_obj_t *s_note_text;
static portMUX_TYPE s_note_mux = portMUX_INITIALIZER_UNLOCKED;
static char      s_note_want[ORB_LINK_NOTE_MAX + 1];    /* the last asked for, under the mux */
static uint32_t  s_note_ms, s_note_gen, s_note_seen;
static int64_t   s_note_until;           /* uptime us the card hides at; 0 = hidden */
/* v1.9.5 (bench v1.9.3 A3/A4/A5): the studio-open sentence is a timed note like any other. BF37
 * had it stand on the card for the whole 15-minute window, so it never cleared and came back
 * after every other note ("Arriving ...") ran out; the window's own mark is the STUDIO pill
 * above (badge_tick), which already stands for exactly the session. The session's sentence
 * while the window is open ("" = not open, so a second open of the same window is nothing),
 * whether the ask now pending is that sentence, and the drop the close call asks for: under
 * s_note_mux. s_note_studio (LVGL task only) says the card up NOW wears the studio sentence, so
 * a close that arrives while a delivery note holds the card cannot hide a note it does not own. */
static char      s_studio_want[ORB_LINK_NOTE_MAX + 1];
static bool      s_note_drop, s_ask_studio;
static bool      s_note_studio;
/* The card's rows are kept out of the direct-push compositor while it stands. While it rises the
 * box also covers the NOTE_RISE px it rises out of; once risen (s_rise_until, LVGL task) the box
 * shrinks to the card itself and the strip below goes back to the compositor. v1.9.3 kept the
 * strip out for as long as the card stood: a 280 x 40 px patch under the card the second hand
 * was never drawn in (A5). */
static int64_t   s_rise_until;           /* uptime us the rise is over; 0 = risen or hidden */
static char      s_note_up[ORB_LINK_NOTE_MAX + 1];      /* what the card wears now, "" = hidden */

void orb_link_badge_note(const char *text, uint32_t ms)
{
    if (!text || !text[0] || !ms) return;
    portENTER_CRITICAL(&s_note_mux);
    size_t i = 0;
    for (; text[i] && i < ORB_LINK_NOTE_MAX; i++) s_note_want[i] = text[i];
    s_note_want[i] = '\0';
    s_note_ms = ms;
    s_ask_studio = false;
    s_note_gen++;
    portEXIT_CRITICAL(&s_note_mux);
}

/* The window's two calls, written to be said from any task at any rate: the studio task closes
 * it every idle poll whether or not it ever stood. An open while the window is already open is
 * nothing at all: one window, one note. The open asks the studio sentence as a timed note of
 * ORB_LINK_STUDIO_MS, the note family's own 8 s. */
void orb_link_badge_studio_open(const char *text)
{
    if (!text || !text[0]) return;
    portENTER_CRITICAL(&s_note_mux);
    if (strcmp(s_studio_want, text) != 0) {
        size_t i = 0;
        for (; text[i] && i < ORB_LINK_NOTE_MAX; i++) s_studio_want[i] = text[i];
        s_studio_want[i] = '\0';
        memcpy(s_note_want, s_studio_want, sizeof s_note_want);
        s_note_ms = ORB_LINK_STUDIO_MS;
        s_ask_studio = true;
        s_note_drop = false;                      /* a re-open answers a close that raced it */
        s_note_gen++;
    }
    portEXIT_CRITICAL(&s_note_mux);
}

void orb_link_badge_studio_close(void)
{
    portENTER_CRITICAL(&s_note_mux);
    if (s_studio_want[0]) {
        s_studio_want[0] = '\0';
        s_note_drop = true;                     /* the tick decides: the studio note only */
    }
    portEXIT_CRITICAL(&s_note_mux);
}

static void note_rise(void *obj, int32_t v) { lv_obj_set_style_translate_y(obj, v, 0); }

/* The card's box, risen: its own coordinates with the rise's translation taken off. */
static void note_box(lv_area_t *a)
{
    lv_obj_set_style_translate_y(s_note, 0, 0);
    lv_obj_update_layout(s_note);
    lv_obj_get_coords(s_note, a);
}

static void note_hide(void)
{
    lv_obj_set_hidden(s_note, true);
    gfx_keepout_clear(GFX_KO_NOTE);              /* the clear re-marks the box: the dial repaints it */
    s_note_until = 0;
    s_rise_until = 0;
    s_note_studio = false;
    s_note_up[0] = '\0';
}

static void note_tick(void)
{
    char text[ORB_LINK_NOTE_MAX + 1];
    uint32_t ms = 0;
    bool fresh = false, hide = false, studio = false;
    const int64_t now = esp_timer_get_time();
    portENTER_CRITICAL(&s_note_mux);
    if (s_note_gen != s_note_seen) {                /* an ask to take up */
        s_note_seen = s_note_gen;
        memcpy(text, s_note_want, sizeof text);
        ms = s_note_ms;
        studio = s_ask_studio;
        /* a studio sentence a close already withdrew before this tick ran is not painted once
         * out of politeness: the window it announces is gone */
        fresh = !studio || s_studio_want[0];
    }
    if (s_note_drop) {                             /* the window closed: its sentence comes down */
        s_note_drop = false;
        if (s_note_studio) hide = true;
    }
    portEXIT_CRITICAL(&s_note_mux);
    if (hide && !fresh) {
        note_hide();
        return;
    }
    if (!fresh) {
        if (s_note_until && now >= s_note_until) {  /* its time is up: down, and nothing returns */
            note_hide();
            return;
        }
        if (s_rise_until && now >= s_rise_until) {  /* risen: the strip below goes back */
            s_rise_until = 0;
            lv_area_t a;
            note_box(&a);
            gfx_keepout_clear(GFX_KO_NOTE);          /* re-marks the strip the rise kept out */
            gfx_keepout_set(GFX_KO_NOTE, a.x1, a.y1, a.x2, a.y2);
        }
        return;
    }
    if (s_note_until && !strcmp(text, s_note_up)) {  /* the words already up: no re-rise, the
                                                      * later of the two times */
        const int64_t until = now + (int64_t)ms * 1000;
        if (until > s_note_until) s_note_until = until;
        s_note_studio = studio;
        return;
    }
    s_note_studio = studio;
    snprintf(s_note_up, sizeof s_note_up, "%s", text);
    lv_label_set_text(s_note_text, text);
    lv_obj_set_hidden(s_note, false);
    lv_area_t a;
    note_box(&a);
    gfx_keepout_clear(GFX_KO_NOTE);                 /* a card of other words may be shorter */
    gfx_keepout_set(GFX_KO_NOTE, a.x1, a.y1, a.x2, a.y2 + NOTE_RISE);
    lv_anim_t an;
    lv_anim_init(&an);
    lv_anim_set_var(&an, s_note);
    lv_anim_set_values(&an, NOTE_RISE, 0);
    lv_anim_set_duration(&an, NOTE_RISE_MS);
    lv_anim_set_exec_cb(&an, note_rise);
    lv_anim_start(&an);
    s_rise_until = now + (int64_t)NOTE_RISE_MS * 1000;
    s_note_until = now + (int64_t)ms * 1000;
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
