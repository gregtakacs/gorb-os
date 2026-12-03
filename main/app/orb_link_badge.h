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
#include <stdbool.h>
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

/* BF37 (docs/specs/v192-fw-design.md §7, ruling 6), as v1.9.5 rebuilt it (bench v1.9.3 A3/A4):
 * the window's sentence on the same note card, for ORB_LINK_STUDIO_MS, then down. The window
 * itself is marked by the STUDIO pill, which stands for exactly the session; the card does not
 * stand with it, and no other note's end brings the sentence back. The open call raises it once
 * a window (an open over an open window is nothing); the close call takes it down early if it is
 * still the card up, and never touches another note. Any task, both idempotent and cheap: the
 * studio task calls the close on every idle poll. The text is the caller's compiled mirror of
 * the words file's entry — orb_studio.c already keeps one. */
#define ORB_LINK_STUDIO_MS 8000
void orb_link_badge_studio_open(const char *text);
void orb_link_badge_studio_close(void);

/* BF8 (§8.4): the held-app card, naming the first card app the load rule holds for want of a
 * signature (and "+N more"); nothing when none is. The badge raises it once a boot after the
 * dial is up; the router raises it again on a refused switch to a held app. LVGL task. */
void orb_link_badge_held(void);

/* v1.9.8 (owner, 2026-11-28): the pill on every screen. The views that hold the glass and push
 * whole frames of their own (the carousel, Settings card included, and the theme strip) call
 * this last on each band of rows they compose, dst_w pixels a row: while the pill stands its
 * copy is laid over the band in its capsule (orb_pill_core), and while it is hidden nothing is.
 * Any task; it never blocks (a spinlock around two pointers). */
void orb_link_badge_overlay(int y0, int rows, uint16_t *dst, int dst_w);

/* v1.9.16d F-glass (bench D2/D3, greg): the pill's band (LINK_TOP.., the top middle of the glass)
 * is where the menu's and set-up's titles stand: the pill covered "your" in "Getting your designs"
 * and the middle of the same-release knob question. A text screen (the menu with its list pages,
 * full-screen cards, knob questions and landing; the set-up screen) registers a probe that says
 * when it is the glass. v1.9.16e (greg: "the studio pill on every text/menu page should move
 * further down so the text is not covered by it. On app pages ... it's in the right spot"): while
 * a probe says so the pill no longer steps aside; it stands at the first y below LINK_TOP that
 * keeps clear of every word, code and worded row on that screen (orb_pill_place_y), the LVGL
 * pill, its keep-out box and the pushed-frame copy alike, and back at LINK_TOP after. LVGL task,
 * both the probe and the call; ORB_LINK_BAND_PROBES at most (a repeat is one). */
#define ORB_LINK_BAND_PROBES 4
typedef bool (*orb_link_band_probe_t)(void);
void orb_link_badge_band_probe(orb_link_band_probe_t taken);
/* The probe's answer or the screen's words may have changed (a card painted, a list scrolled, a
 * screen loaded): place the pill again on the next LVGL timer pass instead of the next 500 ms
 * tick, so no card stands under the pill for a beat. */
void orb_link_badge_band_poke(void);

#endif /* ORB_LINK_BADGE_H */
