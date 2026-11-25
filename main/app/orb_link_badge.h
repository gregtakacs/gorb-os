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
#include <stdint.h>

/* Build the (hidden) pill and its timer, once, at boot, on the LVGL task. Not fatal: a dial
 * that cannot paint the mark still boots and Studio Mode still runs. */
esp_err_t orb_link_badge_init(void);

/* BF v1.9.1 (docs/specs/bf-v191-bench-fixes-firmware.md §6, §7.2, §8.4): a plain note card on
 * the glass for ms milliseconds ("Arriving: Kid's watch", the seed's note, the held
 * app's card). Any task: the text is copied (at most ORB_LINK_NOTE_MAX bytes, ASCII and the
 * menu font's glyphs; the caller has already cleaned anything untrusted), and the badge's own
 * timer shows it within 500 ms. A newer note replaces the one up. No card, no question: it
 * takes no knob event and hides by itself. */
#define ORB_LINK_NOTE_MAX 160
void orb_link_badge_note(const char *text, uint32_t ms);

/* BF37 (docs/specs/v192-fw-design.md §7, ruling 6): the studio-open pill — the same green note
 * card, standing for the window rather than for its milliseconds. The open call raises the
 * session's sentence and holds it up for as long as the session is open; the close call drops
 * it. Any task, both idempotent and cheap: the studio task calls the close on every idle poll,
 * and an open over an open shows exactly one card (a relink's handover drops and re-arms rather
 * than stacking). A plain note asked while the pill stands takes the card for its time, and the
 * pill returns when that note's time is up, session still open. The text is the caller's
 * compiled mirror of the words file's entry — orb_studio.c already keeps one. */
void orb_link_badge_studio_open(const char *text);
void orb_link_badge_studio_close(void);

/* BF8 (§8.4): the held-app card, naming the first card app the load rule holds for want of a
 * signature (and "+N more"); nothing when none is. The badge raises it once a boot after the
 * dial is up; the router raises it again on a refused switch to a held app. LVGL task. */
void orb_link_badge_held(void);

#endif /* ORB_LINK_BADGE_H */
