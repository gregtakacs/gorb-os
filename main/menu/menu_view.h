#pragma once
/**
 * menu_view — the dial's options screen, driven by the same rotary knob as the
 * HSB editor and the clock.
 *
 * Two-stage by design, mirroring color_picker: the screen first shows an inert
 * landing (a title and a hint), and only a knob press "arms" it. While unarmed,
 * rotating the knob is the router's screen switch; while armed, rotating scrolls
 * this screen's own list and a press chooses. A long-press always returns to the
 * clock, so there is exactly one way out of every state and it never depends on
 * where the user got stuck.
 *
 * Armed list: AP, TZ, DISPLAY, one row per app that declares options, exit.
 *   AP       prints why it is not on the dial yet (it needs a keyboard).
 *   TZ       browses the zone table in orb_net.c and applies one.
 *   DISPLAY  the idle dim's two settings: the on/off switch and the timeout
 *            picker. Both apply immediately and persist to NVS on the worker
 *            task; idle_dim.h's settings block says why each half lives where
 *            it does.
 *   an app   renders that app's own opt_* answers, including its one level of
 *            groups (ruling D12). The theme picker is not a page in this file:
 *            ruling B2 gave it to the clock app, which answers the rows and
 *            posts its own card work; the shell only draws them.
 *   exit     back to the clock.
 *
 * Threading: every widget call in this file runs on the LVGL task, reached only
 * through menu_view_apply_input()/menu_view_service() from the router's poll.
 * Nothing in here may block: the two operations that take seconds — the card walk
 * behind orb_theme_scan() and the SD-to-flash copy behind orb_theme_install_bundle() —
 * are the clock app's and orb_theme's own jobs on the shell's one worker
 * (main/app/orb_jobs.c). input_router's poll IS the dial's animation and the only
 * input reader, so blocking it for the 38-48 s an SD upload can hold the card
 * mutex would freeze the screen and swallow the knob.
 */

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "lvgl.h"

typedef struct orb_app orb_app_t;   /* orb_app.h; the switcher names one */

#ifdef __cplusplus
extern "C" {
#endif

/** Build the menu's widgets on its own screen. Call after display_init. */
esp_err_t menu_view_init(void);

/** The menu's screen object, for input_router to lv_screen_load(). */
lv_obj_t *menu_view_screen(void);

/** Re-sync and repaint after this screen became the visible one. LVGL task. */
void menu_view_show(void);

/** True while the list (not the landing) owns the knob. */
bool menu_view_armed(void);

/**
 * Arm/disarm. Disarming drops back to the inert landing, so a screen reached by
 * rotation always starts from the title rather than mid-list where it was left.
 */
void menu_view_set_armed(bool armed);

/**
 * Apply one poll's worth of knob input while armed. delta = net detents
 * (>0 = CW), pressed = knob tapped. Call from the LVGL task only.
 */
void menu_view_apply_input(int32_t delta, bool pressed);

/**
 * Reap any finished worker job and repaint. Call from the LVGL task on every
 * poll, armed or not: a card walk that finishes while the user has rotated away
 * must still land, or the list would show a stale answer until they return.
 */
void menu_view_service(void);
/** v1.9.8: the empty orb's landing, kept current while it is up (orb_empty_core). LVGL task. */
void menu_view_empty_tick(void);

/** §61: put `msg` on the status line and repaint (the theme carousel's pick). */
void menu_view_status(const char *msg);

/**
 * The shell's answer to a long press, offered before the router spends it on
 * going home (ruling D12's one exception to C8). True means the press is spent:
 * an app's option page had a group open, and the hold closed it and stayed on
 * the page. False means this screen had nothing to collapse, and the hold is
 * the router's to home with. Wire to orb_app_iface_t.opt_long.
 */
bool menu_view_opt_long(void);

/** Open armed on the app list (plan §51): every app in walk order, then "settings",
 *  the cursor on `from`'s row moved `step` rows (clamped). The registry's switcher
 *  hook, reached from the router's hold and from a turn on a face with no dial. */
void menu_view_switcher(const orb_app_t *from, int step);
/** The system pages (plan §54): the top page, armed, cursor on its first row. The
 *  registry's settings hook, reached from the carousel's gear. */
void menu_view_open_settings(void);
/** §67.9: open the Phone page (the settings page's QR) from the carousel. LVGL task only. */
void menu_view_open_phone(void);
/** BF37 (v192 §7): the carousel's Link card while unlinked — the LINK TO ACCOUNT page. */
void menu_view_open_link(void);
/** BF37: "Link to account" or "Studio Mode", by the orb's link (the words file's mirror). */
const char *menu_view_link_word(void);

/**
 * D38: the USB share window's claim on the dial. Call from the router's poll,
 * on the LVGL task, before any knob dispatch: while a share window holds the
 * card, the glass paints no frames until the reclaim reboot, so the window
 * puts its own full-screen card up (over any screen, once per window) and
 * spends every knob event — press or hold stops the share, and a turn moves
 * nothing worth moving. True means the event was the window's. False whenever
 * no window is open, which is every poll of every other build and boot.
 */
bool menu_view_share_gate(bool press);

/**
 * K1-2: the knob confirm card's claim on the dial, called from the router's
 * poll with the PHYSICAL knob values (latched before the injection fold, so an
 * injected event can never answer the card). While an ask is pending it forces
 * the confirm card over any page (painting on the edge and once a second for
 * the patience line), spends the whole poll, and answers the ask: a press
 * allows, a turn or a long press cancels. When the ask ends the card steps off
 * and the owner is back where they stood. True means the ask spent this poll.
 */
bool menu_view_confirm_gate(int32_t delta, bool press, bool lpress);
/**
 * K2 §9: a pairing waiting for the knob, asked on the same poll as the share
 * gate and answered with the same absoluteness. While `orb_net_pair_on_glass()`
 * is true the dial shows the pairing card — who is asking, and the shared code
 * large — over whatever page it stood on, and this poll's gesture belongs to it:
 * a press answers yes, a turn or a long press answers no. True means the card
 * spent the poll, so the router stops there; the numbers and flags a caller
 * injects are already zero by the time the router asks (input_router.c's K2 §7
 * block), which is what keeps /api/v1/control/knob off the yes row.
 *
 * When the pairing ends — paired, refused, or gone past its answer window — the
 * next poll finds false here, and the card's own exit runs once: the dial leaves
 * the glass exactly as a menu exit does, back to the entry the shell was entered
 * from, so a finished pairing does not strand the owner on a card that is gone.
 * False with no card to clean up is the ordinary case: every other poll.
 */
bool menu_view_pair_gate(int32_t delta, bool press, bool lpress);

/** k2b-3 (k2b-design §3.3): the factory-reset card, same frame and the same claim
 *  on this poll's knob — a press on the physical encoder is the yes, a turn or a
 *  long press is the no, and the caller that asked gets neither. Asked after
 *  menu_view_pair_gate() and on the same physical numbers, because an erase is the
 *  ask least safe to trust to anything but a hand: the router's card block erases
 *  every injected and control event before either could be read as a confirmation.
 *
 *  The card stays on the glass after the confirming press, saying what is happening,
 *  until the restart the erase ends in. False here means no ask is waiting, and the
 *  card's own exit runs once the way the pairing card's does. */
bool menu_view_reset_gate(int32_t delta, bool press, bool lpress);

/** WM §3.1/§3.2 (docs/specs/wm-design.md): the moved card, and the paired note. Same
 *  frame as the two card gates, asked right after menu_view_reset_gate() on the same
 *  physical numbers — it is the lowest of the three, because a network that moved is
 *  news, not a question.
 *
 *  Poll order is fixed by §3.2: the paired note is taken and posted first, whatever
 *  else this poll does, because an invite pairing says nothing else out loud. Then,
 *  with no card up and the share window closed, a taken `orb_net_wifi_moved_take()`
 *  mints the glass's own invite and puts the card up for two minutes — the new address
 *  as a code and as words, the code carrying the invite as its fragment so the phone
 *  that scans it lands half-paired with no knob press. While it is up the card spends
 *  every poll: any physical event, the two minutes, or the invite stopping being live
 *  takes it down (the invite with it, and the dial back the menu's own exit way), and
 *  the first such event is answered by this gate rather than by the page underneath.
 *  True means the card spent this poll's knob. */
bool menu_view_moved_gate(int32_t delta, bool press, bool lpress);

#ifdef __cplusplus
}
#endif
