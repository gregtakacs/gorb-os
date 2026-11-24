#pragma once
/**
 * orb_claim — the cable claim's glue (docs/specs/o1-claim-design.md): the serial verbs
 * CLAIM and FLASHING, the claim call's task and the device-token record in `storage`. BF §3
 * (v1.9.1): CLAIM is taken in every boot; a linked orb asks on the glass before it calls.
 * Every decision is orb_claim_core's.
 *
 * Threads: orb_claim_serial / orb_claim_flashing / orb_claim_store_on_radio run on the
 * radio task (orb_net's serial mailbox); orb_claim_on_lease on the default event loop; the
 * call and the cards on its own task. One mutex guards
 * the state machine.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "orb_claim_core.h"   /* orb_claim_link_t (O3) */

/** What orb_net lends the claim: a lease query, and two posts onto its radio task. */
typedef struct {
    bool (*leased)(void);          /* the station holds a lease right now              */
    bool (*post_store)(void);      /* run orb_claim_store_on_radio() on the radio task  */
    bool (*post_load)(void);       /* O4: run orb_claim_load_on_radio() on the radio task */
    void (*post_done)(void);       /* a claim ended (its line printed): NET_CMD_CLAIM_DONE */
    void (*linked)(void);          /* O3: CLAIM-OK was printed; the claim opens one session */
    /* BF §12 (radio task, inside the owner change): the gate's epoch moves to `epoch` (under its
     * own lock: the old owner's callers are refused from here), and after the link commits the
     * callers of every other epoch leave the paired list. */
    void (*owner_epoch)(uint32_t epoch);
    int  (*owner_purge)(void);     /* the number of callers signed out */
} orb_claim_hooks_t;

/** Once, from orb_net_start, before the serial door opens. Loads the stored link. */
void orb_claim_init(const orb_claim_hooks_t *hooks);

/** This boot is a setup boot (first or recovery): no menu runs (the setup screen paints the
 *  cards, BF §3) and the card is never mounted. */
void orb_claim_set_setup_boot(bool setup_boot);

/** CLAIM's operand (radio task). Prints CLAIM-ACK or CLAIM-NAK <word>. */
void orb_claim_serial(const char *operand);

/** FLASHING (radio task): FLASHING-ACK, and in a normal boot the dial parks (§6). */
void orb_claim_flashing(bool setup_boot);

/** A lease landed (event loop): a held code's call may go. */
void orb_claim_on_lease(void);

/** A code is held or its call is in flight: a setup boot's reboot waits. */
bool orb_claim_busy(void);

/** The record write the claim task asked for (radio task: internal stack, flash ok). */
void orb_claim_store_on_radio(void);

/** O4: the record read the takeover asked for (radio task), its token kept only for the
 *  origin being called. */
void orb_claim_load_on_radio(void);

/** BF §14: HOME's operand (radio task): the site that installed this orb, kept in NVS as the
 *  link's fallback origin. Prints HOME-ACK, or HOME-NAK bad-origin (HOME-NAK orb-error when
 *  the flash write failed). */
void orb_claim_home_serial(const char *operand);

/** BF §15 (radio task, at NET_CMD_CLAIM_DONE): the claim that just ended was refused `owned`
 *  in a setup boot whose station is up with stored credentials, so the boot restarts into the
 *  dial, where the claim can ask on the glass. True once per boot, with SETUP-RESTART dial
 *  printed; the caller reboots. */
bool orb_claim_setup_restart_due(bool sta_up, bool creds);

/** BF §4: a link record is held (INFO's link=). Says nothing of which account or origin. */
bool orb_claim_linked(void);

/** The LINK page's row for the cable claim (LVGL task, BF §3): linked to a site, a claim held,
 *  confirming or going, or the last result. Copies at most outsz bytes; never the token. */
void orb_claim_describe(char *out, unsigned outsz);

/* ---- O3: the link's one reader and its one eraser (docs/specs/o3-delivery-firmware.md) ---- */

/** A copy of the stored link (origin, orb id, token): false, and *out zeroed, when this orb
 *  is not linked. Any task. The caller wipes its copy when it is done with it, and never
 *  logs, prints or serves the token: Studio Mode (orb_studio.c) is the only caller, and it
 *  sends the token to the link's own origin and nowhere else. */
bool orb_claim_link_get(orb_claim_link_t *out);

/** B12: the handover's new link replaces the stored one (radio task: internal stack, flash
 *  ok) — one blob, one commit, so a power cut leaves the old record or the new one — and the
 *  RAM copy with it. BF §12: a handover is an owner change, so the owner epoch moves first
 *  (with `owed`, ORB_OWNER_OWED_* for resetContent / forgetWifi) and the old owner's callers are
 *  purged after the commit. ESP_OK when it is stored; anything else leaves the old record. */
esp_err_t orb_claim_relink_on_radio(const orb_claim_link_t *link, uint8_t owed);

/** BF §12: after an owner change that signed paired devices out, the glass says so (a notice
 *  for 8 s; blocks the caller, never the LVGL task). Nothing when none was signed out. */
void orb_claim_owner_notice(void);

/** BF §16: a failed move's report site A has not heard is tried again (Studio Mode's poll and
 *  check-in call this; any task). */
void orb_claim_move_report_kick(void);

/** BF §12: the owner epoch, read once from `storage`/orb.site/epoch (any task with an internal
 *  stack; orb_net's gate calls it first, before it loads the paired list). 0 when the orb has
 *  never changed owner; ORB_OWNER_EPOCH_LOST when the record cannot be read (fail closed). */
uint32_t orb_claim_owner_boot(void);

/** BF §12: the owed marks (ORB_OWNER_OWED_*) an owner change left that have not finished. */
uint8_t orb_claim_owed(void);

/** BF §12: the owed work `bit` finished; its mark leaves the record (internal stack only). */
void orb_claim_owed_done(uint8_t bit);

/** B12/B15: the content reset a new owner's link asks for (resetContent): every theme, the
 *  places and the home location go, in one job on the jobs worker (retried while it is busy). */
void orb_claim_reset_content(void);

/** The site answered 401: the token is dead. Erase the record (radio task: internal stack,
 *  flash ok); the orb keeps everything it holds and is "not linked" until a new claim. */
void orb_claim_unlink_on_radio(void);

/* ---- WL: Settings -> LINK TO ACCOUNT (docs/specs/wl-wifi-link-firmware.md) ----------------- */

/** The page's press (LVGL task). `physical` is input_router_press_physical() at the press:
 *  only a hand starts a link; any press stops a running one (an injected press included). */
void orb_claim_link_press(bool physical);

/** The page or the menu was left (LVGL task): a running link stops, its code leaves the glass. */
void orb_claim_link_leave(void);

/** ORB_LINK_IDLE … ORB_LINK_CLAIMING (orb_link_core.h). */
int  orb_claim_link_state(void);

/** While a code is up (SHOWING): the QR's text, the user code, and the line under the QR (the
 *  address to type and the hardware id's tail). True when there is a code; every buffer ""
 *  otherwise. The device code is never handed out. */
bool orb_claim_link_glass(char *qr, size_t qrcap, char *user, size_t usercap, char *typed, size_t typedcap);

/** Row 0's words: the state, the code (`qr_rested`: the QR gave way to the rows), or the last
 *  result. */
void orb_claim_link_row(char *out, unsigned outsz, bool qr_rested);

/** Row 1's words: linked to the stored origin's host, or which host a link would go to. */
void orb_claim_link_site(char *out, unsigned outsz);

/* ---- SM: the site move (docs/specs/sm-site-move-firmware.md) --------------------------------- */

/** Site A's session, work-poll or check-in answer said move:{origin} (orb_studio.c checked
 *  the grammar and that it is not home). Any task, from an authenticated answer only. A
 *  link to `origin` begins with no press and no card; a link, a claim or a move already
 *  running ignores the order (the page's press still stops one). */
void orb_claim_link_move(const char *origin);

/** The page's header while a moved link is up (the STARTING and SHOWING minutes): true, and
 *  out holds "Moving to <site B's host>"; false and out "" otherwise. */
bool orb_claim_link_moving(char *out, unsigned outsz);
