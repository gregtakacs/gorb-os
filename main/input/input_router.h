#pragma once
/**
 * input_router — the single source of truth for "what the knob does", mirroring
 * orb-os/src/input_router.cpp. One poll's worth of knob input (a signed detent
 * delta + press/long-press flags) is turned into screen actions here, so the
 * meaning of the control lives in exactly one place.
 *
 * Runs its poll as an LVGL timer on the LVGL task — the only context allowed to
 * touch widgets — pulling the consuming knob_* accessors and dispatching to
 * whichever entry the app registry says is loaded.
 *
 * The router no longer knows what a screen is. It knows the carousel steps one
 * walkable registry entry at a time (orb_app_neighbour), that the armed entry
 * owns the turn (orb_app_current_armed), and that the long-press goes to
 * orb_app_home() — the C8 ruling, expressed as a table flag rather than as a
 * hardcoded INPUT_SCREEN_CLOCK. What each screen does with a turn is the app's
 * own iface, reached through orb_app_input().
 *
 *   Roaming — nothing is armed:
 *     rotate    : step the carousel to the next walkable entry
 *     push      : arm the current entry (enter its list/editor)
 *     long-press: go home to the dial
 *
 *   Armed — the entry owns the knob:
 *     the dial  : inert (it has no list to enter)
 *     the picker: rotate adjusts the selected HSB channel, push swaps channel
 *     the menu  : rotate scrolls AP / TZ / THEME / exit, push chooses
 *     long-press: always back to the dial
 *
 * Long-press deliberately no longer cycles screens: rotate owns that gesture
 * now, and one button cannot mean "next screen" two different ways depending on
 * how long it is held. Long-press is the single escape hatch out of every armed
 * state, which is what makes the two-level model recoverable.
 */

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "orb_app.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * Start the input poll timer. Call after orb_app_init_all() and knob_init():
 * the registry must have built every screen before this one loads the first,
 * and the poll must not start before the apps exist. Loads the dial.
 */
esp_err_t input_router_init(void);

/** Put a registered entry on the glass (also used by the long-press gesture).
 *  Call on the LVGL task. Returns the registry's reason if it refused. */
esp_err_t input_router_show(const orb_app_t *app);

/** Back to the home entry, disarming anything that was armed. The escape hatch. */
void input_router_home(void);

/**
 * Leave the shell, going back to the entry the glass was showing the moment
 * the shell took it over (owner ruling, 2026-10-25: exiting the menu returns
 * the owner to where they stood, not to the menu's landing page). Disarms
 * everything on the way — the menu's own save edge rides inside that — and
 * falls back to the home entry when nothing was remembered (the boot landed on
 * the menu) or the remembered card row is gone. Call on the LVGL task.
 */
void input_router_menu_exit(void);

/**
 * F5: the entry input_router_menu_exit() would go back to, without going: what the glass
 * showed when the shell took it over, else the first app, else home. Read by an update's
 * park after a kept confirm card (orb_confirm_ask_keep): the card left the glass on home,
 * and this is where the glass goes back if the update does not end in a reboot. Any task
 * (a pointer read of the registry; the shell's memory is a slug the LVGL task writes).
 */
const orb_app_t *input_router_shell_back(void);

/**
 * Feed the router one synthetic knob event. It enters at the same point a real
 * detent or tap would, so the whole two-level model — screen step, arming,
 * scrolling, selecting — is reachable without a hand on the encoder.
 *
 * This exists for the bench: the knob is three GPIOs, so with nobody turning them
 * the menu and the picker had never been entered on real hardware, only reasoned
 * about. Reached from GET /api/v1/screen. Called only by the single httpd worker,
 * which is why the counters need no lock beyond their own atomicity.
 *
 * lpress asks for the long-press gesture specifically. It is injectable because
 * that gesture is the only way out of an armed screen: were the path broken, an
 * armed menu would soft-lock the dial, since rotate belongs to the list and push
 * chooses a row. It has to be testable rather than merely plausible. The real
 * gesture is still decided by the ISR from a measured hold time; this reaches
 * only the router's consumption of it.
 */
void input_router_inject(int32_t delta, bool pressed, bool lpress);
/* A press-and-turn from the bench: clicks turned with the knob held (radar-plan §2.10). */
void input_router_inject_push(int32_t delta);
void input_router_inject_push_end(void);

/* K1-4 (docs/specs/k1-4-dev-mode.md): true while the poll being dispatched carries a
 * press that came from the encoder itself (k1-2's phys_press latch), false for an
 * injected one. Set before dispatch, cleared after: a press is exactly one dispatch.
 * The Settings > DEVELOPER row gates BOTH of its two presses on this; nothing that
 * must hear a hand and nothing else may trust the folded flags. */
bool input_router_press_physical(void);

/**
 * K2 §7: a gesture asked for by POST /api/v1/control/knob — the knob's control channel.
 * Safe from any task: it only queues, and this file's poll applies it on the LVGL task
 * exactly as a real detent or tap. It is applied ONLY while the current entry is an
 * ORB_APP_KIND_APP entry and no pairing card or share window holds the glass; while any
 * of those is true the queued events are dropped, so a key can never steer the menu,
 * Settings or the pairing card. Separate from input_router_inject(), which is a debug
 * bench's claim on the encoder and reaches whatever owns the knob.
 */
void input_router_control(int32_t delta, bool press, bool hold);

/** Plan §54: the carousel's gear. Switch to the home entry and open its system pages.
 *  LVGL task only (the carousel calls it from this file's poll). */
void input_router_open_settings(void);
/** §67.9: the carousel's Phone card: the shell, on the page that shows the orb page's QR. */
void input_router_open_phone(void);
/** BF37 (v192 §7): the carousel's Link card while unlinked: the shell, on LINK TO ACCOUNT. */
void input_router_open_link(void);

/** Which registry entry currently owns the knob; NULL before the first switch. */
const orb_app_t *input_router_current(void);

/** True while some entry is armed, i.e. rotate belongs to it and not to the step. */
bool input_router_armed(void);

/** True from an app switch's press until the new view's first frame (the card's background
 *  writers stand aside meanwhile, radar-plan §7.3). */
bool input_router_switching(void);

/**
 * Ask the router to switch entries from another task. Safe to call from
 * anywhere: it only records the pointer, and the router's own poll on the LVGL
 * task applies it on the next tick, because lv_screen_load() may only be called
 * by that task. Used by GET /api/v1/screen so the screens can be verified
 * without a hand on the knob (the encoder is three GPIOs and nothing else can
 * drive them from the bench).
 *
 * The pointer comes from orb_app_find_slug(), never from an integer the caller
 * typed: an unknown slug is refused at the route, so nothing here can be
 * talked into loading a screen that does not exist.
 */
void input_router_request(const orb_app_t *app);

/**
 * F5: take back a request this caller made that has not been applied yet: clears the
 * pending request only when it is still `app`. A park that lost its race to a resume calls
 * it so its own switch to home cannot land later over the screen that won (v1.9.16c bench:
 * a dropped-then-replayed request put Settings up for a whole update). Any task.
 */
void input_router_unrequest(const orb_app_t *app);

/** BF7/BF8 (docs/specs/bf-v191-bench-fixes-firmware.md §7.3): watch the next switch to app, so
 *  a delivery's report can say what it met. Call before input_router_request(app). One watch at
 *  a time; a new one replaces the last. Any task. */
void input_router_watch(const orb_app_t *app);
/** The watched switch's fate, an ORB_STUDIO_ROUTE_* value (orb_studio_core.h); ROUTE_NONE when
 *  app is not the watched one. Any task. */
int input_router_watch_fate(const orb_app_t *app);

/** §68 (owner, 2026-11-20): a phone page for app `slug` is in use (any task). entry: just opened,
 *  which puts its app on the glass; every call holds the rotation and the idle app off for a
 *  minute after it and counts as a touch for the dim. */
void input_router_page_activity(const char *slug, bool entry);

/**
 * Write the resume record for a slug without touching the glass — for the task
 * that cannot load a screen but knows what the next boot should show. The theme
 * store's worker uses it: the store parks the dial on the menu before the copy
 * (the erase needs the map down), which would otherwise leave `menu` as the
 * remembered page, and every post-store reboot would answer the owner's clock
 * upload with the menu. Naming "clock" here says what the store really did —
 * it replaced the face — and the reboot resume honours it. Nothing loads: the
 * boot's own resume_last resolves the slug exactly as it does for a remembered
 * page, and falls back home if the row refuses or vanished.
 */
void input_router_remember_slug(const char *slug);

#ifdef __cplusplus
}
#endif
