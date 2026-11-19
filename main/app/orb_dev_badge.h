/* orb_dev_badge.h — the DEV badge (K1 step 4: developer mode).
 *
 * A `DEV` pill on `lv_layer_top()`, standing over every app, the menu and the cards
 * for as long as developer mode is on. It is built exactly once, at boot, and only
 * when `orb_sigstore_devmode()` says the flag was on going into this boot — the mode
 * only ever changes with a restart (k1-design decision 6), so the badge mirrors the
 * boot decision and not a mid-run wish. Off at boot: nothing is created.
 *
 * The glass carries no copyright sign, so the badge is the word itself: white on a
 * red pill, unmissable, and its box is claimed in the keep-out registry
 * (GFX_KO_DEV) so the direct-push compositor never paints over it.
 */
#ifndef ORB_DEV_BADGE_H
#define ORB_DEV_BADGE_H

#include <esp_err.h>

#ifdef __cplusplus
extern "C" {
#endif

/* When developer mode is on at boot: build the badge, claim its keep-out box, and
 * return ESP_OK. When it is off: create nothing and return ESP_ERR_NOT_FOUND - the
 * caller logs nothing and moves on. Any other error is a layer that would not take
 * the widget; nothing is half-built. Never hidden again while the mode is on: the
 * only paths that can take the badge off are the same ones that take the flag off,
 * and they restart the orb. */
esp_err_t orb_dev_badge_init(void);

#ifdef __cplusplus
}
#endif
#endif /* ORB_DEV_BADGE_H */
