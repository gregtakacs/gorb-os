#pragma once
/**
 * orb_studio — Studio Mode and the daily check-in: the orb's half of the site's delivery road
 * (orb-os-net docs/specs/o3-delivery-design.md §9; as built in docs/specs/o3-delivery-firmware.md).
 * Every decision is orb_studio_core's; this file owns the task, the one kept-open HTTPS client
 * of a session, the card writes through the store door and the app door, the prompt, and the
 * owner's two settings.
 *
 * Nothing here calls the site without the link O1's claim stored (orb_claim_link_get): no
 * record, no session, no check-in, no call at all (ruling 52). The token rides only the
 * `authorization` header of calls to the link's own origin; it is never logged, printed or put
 * in any LAN answer, and no LAN route reaches this module.
 *
 * Threads: the session and the check-in run on the module's own task ("orbstudio", its stack
 * and its TLS in PSRAM). orb_studio_init on orb_net_start's task; orb_studio_nvs_on_radio on the
 * radio task (internal stack: the flash writes a PSRAM stack cannot host); the menu's calls on
 * the LVGL task; orb_studio_on_lease on the default event loop. One mutex guards the session.
 */
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool (*leased)(void);        /* the station holds a lease right now                      */
    bool (*post_nvs)(void);      /* run orb_studio_nvs_on_radio() on the radio task           */
} orb_studio_hooks_t;

/** Once, from orb_net_start, after orb_claim_init. A setup boot calls nothing. */
void orb_studio_init(const orb_studio_hooks_t *hooks, bool setup_boot);
/** A lease landed (event loop): an owed session or a due check-in may go. */
void orb_studio_on_lease(void);
/** The radio task's turn: the 401 unlink, the reset count. */
void orb_studio_nvs_on_radio(void);

/** The claim's one session, from a setup boot that reboots next: the dial's boot opens it
 *  (RTC memory: a power cut forgets it). Also how an update that ends in a restart goes on
 *  into its session after the restart. */
void orb_studio_owe_session(void);

/** B11: a claim, takeover or handover linked the orb anew: the site's name applies again at
 *  the next answer that carries it (docs/specs/o3-extras-firmware.md §2). Any task. */
void orb_studio_link_changed(void);

/** v1.9.16 bench round 2 (R1b prep): the orb's app list changed outside a delivery (an
 *  uninstall from the phone page or Orb Manager, an install over the LAN). A linked orb tells
 *  the site in a moment, the way a delivery's own report does: in a session over the session's
 *  connection at its next poll, otherwise over one report-only dial. Any task; a no-op on an
 *  unlinked orb. */
void orb_studio_holds_changed(void);

/** Owner ruling 2026-12-02: "Reachable remotely" changed. A linked orb whose check-ins run tells
 *  the site with one check-in at once (at most one a minute, flips coalesced), leaving the daily
 *  check-in where it was. Any task. */
void orb_studio_reach_changed(void);

/** Studio Mode on (the menu row, the claim, a notice's Update with ask). False when this orb
 *  is not linked or a session already runs. */
bool orb_studio_start(bool ask);
/** v1.9.16c F4 (contract 4): Studio Mode for work the site holds (a wake that found work, a
 *  check-in's "work waits"): the same session, ended by the first poll that finds nothing more
 *  waiting instead of the 15-minute window. False as orb_studio_start; a session already running
 *  stays as it is. */
bool orb_studio_start_work(void);
/** v1.9.16c F14 (contract 2): a factory reset was confirmed (the knob, or a paired request's card
 *  answered on the knob). A linked orb that is online asks this module's task to send POST
 *  /api/orb/v1/reset with {} through the check-in's door, 3 s at most, best effort. Never blocks:
 *  true when the post was asked, false when there is nobody to tell (unlinked, offline, setup).
 *  The caller's reboot waits on orb_studio_reset_telling() for at most 3 s. Any task. */
bool orb_studio_reset_tell(void);
/** True from orb_studio_reset_tell() until that post has an outcome (any). Any task. */
bool orb_studio_reset_telling(void);
/** Studio Mode off (the menu row pressed again). */
void orb_studio_stop(void);
bool orb_studio_on(void);
bool orb_studio_linked(void);
/** Seconds left on the idle timer; 0 when off. */
int  orb_studio_left_s(void);
/** An update's step on the glass: x of n, false when none runs. */
bool orb_studio_step(int *x, int *n);
/** v1.9.10: true while the step on the glass is the firmware's (the pill says "firmware x/n"). */
bool orb_studio_step_fw(void);
/** BF7 (docs/specs/bf-v191-bench-fixes-firmware.md §7.2): while a delivery downloads, the
 *  pill's words ("receiving", "receiving 43%", "receiving 1/3 43%") into out; false when none
 *  does. Any task. */
bool orb_studio_receiving(char *out, unsigned outsz);
/** The STUDIO MODE row's words: on and its time left, off, not linked, or the last end. */
void orb_studio_describe(char *out, unsigned outsz);
/** v1.9.8: why nothing has come from the site yet, for the empty orb's landing: the last seed's
 *  failure ("not enough room on the card"), else the last session's end when the site did not
 *  answer or refused it; "" when there is no reason to give. Any task. */
void orb_studio_trouble(char *out, unsigned outsz);

/** The owner's two settings (Settings -> STUDIO MODE), NVS `storage` / `orb.site`. */
bool orb_studio_checkin_enabled(void);          /* "Check for updates", default on: the update notice only; a linked orb checks in daily regardless (R8) */
void orb_studio_set_checkin(bool on);
/** Owner ruling R1 (docs/specs/bf-v191-bench-fixes-firmware.md, 2026-11-24): usage data is the
 *  link's. On exactly while the orb holds a link (a claim turns it on), off once it is released or
 *  unlinked (the link record goes). No setting, no menu row, no serial verb. */
bool orb_studio_telemetry_enabled(void);
/** BF5/BF13 (§5, §13): the serial verb SEED <hex-origin> <sha-app> <sha-theme>, on the radio
 *  task. Answers the one line to print: SEED-ACK, SEED-NAK bad-origin | has-clock | no-card |
 *  orb-error. */
const char *orb_studio_seed_serial(const char *operand, bool setup_boot);
/** v1916 (app-platform-plan §72): the serial verb SEEDAPP <slug> <sha-app>[ <sha-theme>[
 *  <sha-theme>]], on the radio task, before SEED. The line stages one app of the seed in RAM for
 *  the SEED that follows and touches no flash: SEED commits it with the order, and a page that
 *  sends the lines and no SEED leaves nothing behind. Answers the one line to print: SEEDAPP-ACK
 *  or SEEDAPP-NAK bad-app. */
const char *orb_studio_seedapp_serial(const char *operand);
/** The last check-in's notice ("weather v1.9.1 available"), "" when there is none. */
void orb_studio_notice(char *out, unsigned outsz);
