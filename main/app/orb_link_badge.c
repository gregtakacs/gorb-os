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
#include "orb_licence.h"   /* M1f: a paid app held for its licence says so */
#include "orb_app.h"
#include "orb_studio_core.h"   /* BF8: an app's title is cleaned like any untrusted name */
#include "orb_claim_words.h"
#include "orb_pill_core.h"     /* v1.9.8: the pill laid into the frames the carousel pushes */
#include "orb_glass.h"
#include "board_config.h"      /* v1.9.16e: SCREEN_WIDTH, the disc the pill must stay inside */

#define TAG "linkbadge"

/* Under the DEV pill (24..52): the chord of the 466 px glass at y=82 is +/-182 px, so a 40 px
 * half-width sits well inside the circle. */
#define LINK_W   80              /* the pill's least width; "receiving 1/3 43%" grows it */
#define LINK_H   24
#define LINK_TOP 58
#define LINK_MS  500
/* v1.9.16e (greg, bench 16e): on a text screen the pill stands lower, at the first y from
 * LINK_TOP down whose box keeps LINK_CLEAR px off every word on that screen (orb_pill_place_y). */
#define LINK_CLEAR   4
#define LINK_BANDS  32           /* the most word boxes one screen hands the placement */
/* BF v1.9.1: the note card, low on the glass. At 70 px above the bottom of the 466 px circle
 * its chord is +/-166 px, so a 280 px card of up to four lines stays inside it. */
#define NOTE_W      280
#define NOTE_BOTTOM 60
#define NOTE_RISE   40               /* it slides up this far as it appears */
#define NOTE_RISE_MS 250             /* in this long */

static lv_obj_t *s_pill;
static lv_obj_t *s_text;
static char      s_shown[24];            /* "" = hidden */
static int       s_shown_y = LINK_TOP;  /* where it stands now; -1: no clear place on this screen */
static lv_timer_t *s_tick;
/* v1.9.16d F-glass: the text screens (LVGL task only); since v1.9.16e the pill moves lower on
 * them instead of stepping aside */
static orb_link_band_probe_t s_band[ORB_LINK_BAND_PROBES];

void orb_link_badge_band_probe(orb_link_band_probe_t taken)
{
    if (!taken) return;
    for (int i = 0; i < ORB_LINK_BAND_PROBES; i++) {
        if (s_band[i] == taken) return;
        if (!s_band[i]) { s_band[i] = taken; return; }
    }
    ESP_LOGE(TAG, "band probe table full: the pill may cover a card's title");
}

void orb_link_badge_band_poke(void)
{
    if (s_tick) lv_timer_ready(s_tick);
}

/* A text screen is up: the menu (its list pages, cards, knob questions and landing) or set-up. */
static bool band_taken(void)
{
    for (int i = 0; i < ORB_LINK_BAND_PROBES; i++)
        if (s_band[i] && s_band[i]()) return true;
    return false;
}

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
    const char *lw = first->held_lic ? orb_lic_rule_word((orb_lic_rule_t)first->held_lic, ORB_LIC_FORM_GLASS)
                                     : NULL;
    if (lw) snprintf(text, sizeof text, "%s %s", title, lw);   /* M1f: held for its licence, not its signature */
    else if (n > 1) snprintf(text, sizeof text, ORB_APP_W_HELD_MORE, title, n - 1, title);
    else snprintf(text, sizeof text, ORB_APP_W_HELD, title, title);
    ESP_LOGW(TAG, "held: %s (%d held)", first->slug, n);
    orb_link_badge_note(text, 10000);
}

/* ---- v1.9.8: the pill's copy for the frame-pushing views ------------------------------ */

/* The pill as a wire-order plane, made on the LVGL task each time its words change, in one of
 * two buffers so a composer reading the live one is never written under: the swap is the only
 * thing the spinlock guards. PLANE_W bounds the widest words ("receiving 1/3 43%" is ~150 px). */
#define PLANE_W 220
static uint16_t *s_plane[2];
static int       s_plane_live = -1;               /* -1: hidden, nothing laid */
static int16_t   s_plane_x, s_plane_y, s_plane_w, s_plane_h;
static portMUX_TYPE s_plane_mux = portMUX_INITIALIZER_UNLOCKED;

static void plane_hide(void)
{
    portENTER_CRITICAL(&s_plane_mux);
    s_plane_live = -1;
    portEXIT_CRITICAL(&s_plane_mux);
}

/* Draw the pill as it stands (box a, words txt) into the spare plane and make it the live one.
 * LVGL task. A plane that cannot be made leaves the pill to the LVGL screens alone. */
static void plane_make(const lv_area_t *a, const char *txt)
{
    const int w = a->x2 - a->x1 + 1, h = a->y2 - a->y1 + 1;
    if (w <= 0 || h <= 0 || w > PLANE_W || h > LINK_H) { plane_hide(); return; }
    const int spare = s_plane_live == 0 ? 1 : 0;
    if (!s_plane[spare]) s_plane[spare] = orb_glass_alloc((size_t)PLANE_W * LINK_H * 2);
    if (!s_plane[spare]) { plane_hide(); return; }
    lv_draw_buf_t *db = lv_draw_buf_create((uint32_t)w, (uint32_t)h, LV_COLOR_FORMAT_RGB565, 0);
    lv_obj_t *cv = db ? lv_canvas_create(lv_layer_sys()) : NULL;
    if (!cv) {
        if (db) lv_draw_buf_destroy(db);
        plane_hide();
        return;
    }
    lv_obj_add_flag(cv, LV_OBJ_FLAG_HIDDEN);
    lv_canvas_set_draw_buf(cv, db);
    lv_canvas_fill_bg(cv, lv_color_make(0x2E, 0x6F, 0x5E), LV_OPA_COVER);   /* the pill's own */
    lv_layer_t layer;
    lv_canvas_init_layer(cv, &layer);
    lv_draw_label_dsc_t d;
    lv_draw_label_dsc_init(&d);
    d.color = lv_color_white();
    d.font  = &lv_font_montserrat_14;
    d.align = LV_TEXT_ALIGN_CENTER;
    d.text  = txt;
    const int32_t th = lv_font_get_line_height(&lv_font_montserrat_14);
    lv_area_t ar = { 0, (h - th) / 2, w - 1, (h - th) / 2 + th - 1 };
    lv_draw_label(&layer, &d, &ar);
    lv_canvas_finish_layer(cv, &layer);
    uint16_t *pl = s_plane[spare];
    for (int y = 0; y < h; y++) {
        const uint16_t *src = (const uint16_t *)(db->data + (size_t)y * db->header.stride);
        for (int x = 0; x < w; x++) pl[y * w + x] = (uint16_t)((src[x] << 8) | (src[x] >> 8));
    }
    lv_obj_delete(cv);
    lv_draw_buf_destroy(db);
    portENTER_CRITICAL(&s_plane_mux);
    s_plane_x = (int16_t)a->x1; s_plane_y = (int16_t)a->y1;
    s_plane_w = (int16_t)w;     s_plane_h = (int16_t)h;
    s_plane_live = spare;
    portEXIT_CRITICAL(&s_plane_mux);
}

void orb_link_badge_overlay(int y0, int rows, uint16_t *dst, int dst_w)
{
    portENTER_CRITICAL(&s_plane_mux);
    const int live = s_plane_live;
    const uint16_t *pl = live >= 0 ? s_plane[live] : NULL;
    const int x = s_plane_x, y = s_plane_y, w = s_plane_w, h = s_plane_h;
    portEXIT_CRITICAL(&s_plane_mux);
    /* the plane read here is never the one plane_make writes: it writes the spare only, and a
     * second change of words within one band's compose is 500 ms away */
    if (pl) orb_pill_blit_rows(pl, x, y, w, h, y0, rows, dst, dst_w);
}

/* v1.9.16e: the boxes of every word on the glass under o: a label with words, a code image (as
 * drawn, scaled about its centre; a theme preview, most of the glass wide, is a backdrop, not
 * words: the menu's codes are 232 px at most), and
 * a box narrower than the glass that holds words (a list row, the message box) as a whole, so
 * the pill never stands on a row's coloured strip between two lines. Hidden subtrees add none. */
static void bands_of(lv_obj_t *o, orb_pill_band_t *b, int *n, int depth)
{
    const uint32_t cnt = lv_obj_get_child_count(o);
    for (uint32_t i = 0; i < cnt && *n < LINK_BANDS; i++) {
        lv_obj_t *c = lv_obj_get_child(o, (int32_t)i);
        if (!c || lv_obj_is_hidden(c)) continue;
        lv_area_t a;
        lv_obj_get_coords(c, &a);
        if (lv_obj_check_type(c, &lv_label_class)) {
            const char *t = lv_label_get_text(c);
            if (!t || !t[0]) continue;
        } else if (lv_obj_check_type(c, &lv_image_class)) {
            const int32_t sc = lv_image_get_scale(c);
            const int32_t w = lv_area_get_width(&a) * sc / 256, h = lv_area_get_height(&a) * sc / 256;
            if (w <= 0 || h <= 0 || w >= SCREEN_WIDTH * 3 / 4) continue;   /* a preview: a backdrop */
            const int32_t cx = (a.x1 + a.x2) / 2, cy = (a.y1 + a.y2) / 2;
            a.x1 = cx - w / 2; a.x2 = a.x1 + w - 1;
            a.y1 = cy - h / 2; a.y2 = a.y1 + h - 1;
        } else {
            const int before = *n;
            if (depth < 3) bands_of(c, b, n, depth + 1);
            if (*n == before || lv_area_get_width(&a) >= SCREEN_WIDTH || *n >= LINK_BANDS) continue;
        }
        b[*n].x1 = (int16_t)a.x1; b[*n].y1 = (int16_t)a.y1;
        b[*n].x2 = (int16_t)a.x2; b[*n].y2 = (int16_t)a.y2;
        (*n)++;
    }
}

/* Where the pill stands: LINK_TOP on an app's glass, the first clear y below it on a text
 * screen, -1 when a text screen has no clear place (the pill keeps off it then). LVGL task. */
static int pill_y(int w)
{
    if (!band_taken()) return LINK_TOP;
    lv_obj_t *scr = lv_screen_active();
    if (!scr) return LINK_TOP;
    lv_obj_update_layout(scr);
    orb_pill_band_t b[LINK_BANDS];
    int n = 0;
    bands_of(scr, b, &n, 0);
    static bool full_said;
    if (n >= LINK_BANDS && !full_said) {
        full_said = true;
        ESP_LOGW(TAG, "a screen with over %d word boxes: the pill keeps clear of the first %d", LINK_BANDS, LINK_BANDS);
    }
    return orb_pill_place_y(b, n, w, LINK_H, LINK_TOP, SCREEN_WIDTH, LINK_CLEAR);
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
    if (orb_studio_step(&x, &n)) {
        /* v1.9.10: the count is the whole yes, the firmware its last step ("firmware 3/3") */
        char xs[8], ns[8];
        snprintf(xs, sizeof xs, "%d", x);
        snprintf(ns, sizeof ns, "%d", n);
        orb_studio_core_word_fill(want, sizeof want, orb_studio_step_fw() ? "orb.link.pill-fw-step"
                                                                          : "orb.link.pill-step",
                                  "{x}", xs, "{n}", ns, NULL, NULL);
    }
    else if (orb_studio_receiving(want, sizeof want)) { /* BF7: "receiving 43%" */ }
    else if (orb_studio_on()) snprintf(want, sizeof want, "STUDIO");
    if (!want[0]) {
        if (s_shown[0]) {
            s_shown[0] = '\0';
            lv_obj_set_hidden(s_pill, true);
            gfx_keepout_clear(GFX_KO_LINK);
            plane_hide();                        /* v1.9.8: off the pushed frames too */
        }
        return;
    }
    /* v1.9.16e (greg): never over a text screen's words: the pill stands lower there, clear of
     * every line, and in its own spot on an app's glass; looked at again each tick, so a card
     * painted or a list scrolled moves it (the menu pokes the tick at each repaint) */
    if (strcmp(want, s_shown)) lv_label_set_text(s_text, want);
    lv_obj_update_layout(s_pill);
    const int y = pill_y((int)lv_obj_get_width(s_pill));
    if (!strcmp(want, s_shown) && y == s_shown_y) return;
    snprintf(s_shown, sizeof s_shown, "%s", want);
    s_shown_y = y;
    if (y < 0) {                                 /* no clear place: off this screen, not over words */
        lv_obj_set_hidden(s_pill, true);
        gfx_keepout_clear(GFX_KO_LINK);
        plane_hide();
        return;
    }
    lv_obj_align(s_pill, LV_ALIGN_TOP_MID, 0, y);
    lv_obj_set_hidden(s_pill, false);
    lv_obj_update_layout(s_pill);
    lv_area_t a;
    lv_obj_get_coords(s_pill, &a);
    gfx_keepout_clear(GFX_KO_LINK);          /* the box may have shrunk: the old one repaints */
    gfx_keepout_set(GFX_KO_LINK, a.x1, a.y1, a.x2, a.y2);
    plane_make(&a, want);                     /* v1.9.8: and on the frames the carousel pushes */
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
    s_tick = lv_timer_create(badge_tick, LINK_MS, NULL);
    if (!s_tick) {
        lv_obj_delete(s_pill);
        s_pill = NULL;
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}
