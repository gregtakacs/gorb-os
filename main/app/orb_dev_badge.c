/* orb_dev_badge.c — the DEV pill of developer mode (K1 step 4).
 *
 * The shape is the map credit's (main/app/orb_map_credit.c): a small pill box on
 * `lv_layer_top()`, built once, floating so no scroll container moves it, stripped
 * of CLICKABLE so it swallows no touch, and its coordinates claimed in the keep-out
 * registry the moment it exists so the direct-push compositor never re-composites
 * over it. What differs is everything the spec fixes: it sits 24 px down from the
 * top edge, centred, white text on warning red, and — unlike the credit — it never
 * hides again. Developer mode is only ever turned by two physical presses that
 * restart the orb (menu_view.c), so while the mode is on the badge stands, and the
 * one boot-gated creation is also the only creation.
 *
 * Font: the spec names lv_font_montserrat_20. That face is not built into this
 * firmware's font set — sdkconfig.defaults enables 14, 18, 28 and 48 and the file is
 * outside this step's scope — so the badge wears the nearest enabled face, 18. The
 * word, the colours, the placement and the keep-out box are the contract; the face
 * is a build-config fact (docs/specs/k1-4-dev-mode.md, DEVIATION in the round notes).
 */
#include "orb_dev_badge.h"

#include "esp_log.h"
#include "lvgl.h"
#include "orb_gfx.h"
#include "orb_sigstore.h"

#define TAG "devbadge"

/* The pill: the 18 px face spells DEV in ~40 px, and the credit's proportions
 * (glyph height + ~10 px of padding, radius = half height) make it 64x28. On the
 * 466 px round glass the chord at the pill's bottom edge (y=52) is +/-149 px wide,
 * so a 32 px half-width centred at the top sits well inside the circle. */
#define DEV_W   64
#define DEV_H   28
#define DEV_TOP 24

static lv_obj_t *s_badge;

esp_err_t orb_dev_badge_init(void)
{
    /* The whole gate, once, at boot: off (absent, unreadable, or turned during a
     * run - which cannot end a run without a restart, so is never seen here) means
     * nothing is created, and the non-boot transition cannot exist. */
    if (!orb_sigstore_devmode()) return ESP_ERR_NOT_FOUND;

    lv_obj_t *top = lv_layer_top();
    if (!top) {
        ESP_LOGE(TAG, "no top layer: the DEV badge cannot stand");
        return ESP_FAIL;
    }

    s_badge = lv_obj_create(top);
    if (!s_badge) return ESP_ERR_NO_MEM;
    lv_obj_t *l = lv_label_create(s_badge);
    if (!l) {
        lv_obj_delete(s_badge);
        s_badge = NULL;
        return ESP_ERR_NO_MEM;
    }

    lv_obj_set_size(s_badge, DEV_W, DEV_H);
    lv_obj_align(s_badge, LV_ALIGN_TOP_MID, 0, DEV_TOP);
    lv_obj_set_style_bg_color(s_badge, lv_color_make(0xC6, 0x28, 0x28), 0);
    lv_obj_set_style_bg_opa(s_badge, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(s_badge, DEV_H / 2, 0);
    lv_obj_set_style_border_width(s_badge, 0, 0);
    lv_obj_set_style_pad_all(s_badge, 0, 0);
    lv_obj_set_scrollable(s_badge, false);
    lv_obj_set_scrollbar_mode(s_badge, LV_SCROLLBAR_MODE_OFF);
    /* The per-flag setters, not lv_obj_add_flag/lv_obj_remove_flag: this lvgl
     * deprecates the pair, and the K1 build gate fails on a new warning in a new
     * file (orb_map_credit.c still uses the old spellings, and its warnings are as
     * old as the gate). */
    lv_obj_set_floating(s_badge, true);
    lv_obj_set_clickable(s_badge, false);

    lv_obj_set_style_text_color(l, lv_color_white(), 0);
    lv_obj_set_style_text_font(l, &lv_font_montserrat_18, 0);
    lv_label_set_text(l, "DEV");
    lv_obj_center(l);

    /* Claim the box in the registry the direct-push compositor honours (the
     * pattern and the reason: orb_gfx.h above GFX_KO_CHIP). Read the coordinates
     * after a layout pass, the same way the credit takes its own. */
    lv_obj_update_layout(s_badge);
    lv_area_t a;
    lv_obj_get_coords(s_badge, &a);
    gfx_keepout_set(GFX_KO_DEV, a.x1, a.y1, a.x2, a.y2);

    ESP_LOGW(TAG, "developer mode badge up (unsigned apps load this boot)");
    return ESP_OK;
}
