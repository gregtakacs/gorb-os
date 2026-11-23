/* orb_link_badge.c — Studio Mode's link mark (O3). Contract in orb_link_badge.h.
 *
 * The DEV badge's recipe (orb_dev_badge.c): a pill on the top layer, floating, not clickable,
 * its box claimed in the keep-out registry so the direct-push compositor never paints over it.
 * It differs in that it comes and goes: a 500 ms LVGL timer asks orb_studio whether a session
 * is up (and whether an update runs), and shows, relabels or hides the pill only when the
 * answer changes, so the timer costs a comparison per tick and nothing on the glass. */
#include "orb_link_badge.h"

#include <stdio.h>
#include <string.h>

#include "esp_log.h"
#include "lvgl.h"
#include "orb_gfx.h"
#include "orb_studio.h"

#define TAG "linkbadge"

/* Under the DEV pill (24..52): the chord of the 466 px glass at y=82 is +/-182 px, so a 40 px
 * half-width sits well inside the circle. */
#define LINK_W   80
#define LINK_H   24
#define LINK_TOP 58
#define LINK_MS  500

static lv_obj_t *s_pill;
static lv_obj_t *s_text;
static char      s_shown[16];            /* "" = hidden */

static void badge_tick(lv_timer_t *t)
{
    (void)t;
    char want[sizeof s_shown] = "";
    int x = 0, n = 0;
    if (orb_studio_step(&x, &n)) snprintf(want, sizeof want, "update %d/%d", x, n);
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
    gfx_keepout_set(GFX_KO_LINK, a.x1, a.y1, a.x2, a.y2);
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
    lv_obj_set_size(s_pill, LINK_W, LINK_H);
    lv_obj_align(s_pill, LV_ALIGN_TOP_MID, 0, LINK_TOP);
    lv_obj_set_style_bg_color(s_pill, lv_color_make(0x2E, 0x6F, 0x5E), 0);
    lv_obj_set_style_bg_opa(s_pill, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(s_pill, LINK_H / 2, 0);
    lv_obj_set_style_border_width(s_pill, 0, 0);
    lv_obj_set_style_pad_all(s_pill, 0, 0);
    lv_obj_set_scrollable(s_pill, false);
    lv_obj_set_scrollbar_mode(s_pill, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_floating(s_pill, true);
    lv_obj_set_clickable(s_pill, false);
    lv_obj_set_style_text_color(s_text, lv_color_white(), 0);
    lv_obj_set_style_text_font(s_text, &lv_font_montserrat_14, 0);
    lv_label_set_text(s_text, "");
    lv_obj_center(s_text);
    lv_obj_set_hidden(s_pill, true);
    if (!lv_timer_create(badge_tick, LINK_MS, NULL)) {
        lv_obj_delete(s_pill);
        s_pill = NULL;
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}
