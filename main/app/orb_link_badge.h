/* orb_link_badge.h — Studio Mode's link mark (O3, docs/specs/o3-delivery-firmware.md).
 *
 * A small pill on `lv_layer_top()` while a Studio Mode session is up, so an owner who walks
 * away from the studio can see the orb is still taking designs from the site; during an app
 * update it carries the update's step instead ("update 2/5"). It reads orb_studio's state on
 * its own LVGL timer, claims its box in the keep-out registry while it stands (GFX_KO_LINK),
 * and clears the claim when it hides. The DEV badge's shape and placement rules, one row lower.
 */
#ifndef ORB_LINK_BADGE_H
#define ORB_LINK_BADGE_H

#include <esp_err.h>

/* Build the (hidden) pill and its timer, once, at boot, on the LVGL task. Not fatal: a dial
 * that cannot paint the mark still boots and Studio Mode still runs. */
esp_err_t orb_link_badge_init(void);

#endif /* ORB_LINK_BADGE_H */
