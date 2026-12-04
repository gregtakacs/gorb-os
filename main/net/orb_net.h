/**
 * orb_net.h — WiFi station + first-boot SoftAP + the plain-HTTP config server.
 *
 * Security model, deliberately: this device speaks PLAIN HTTP only. TLS is
 * terminated upstream by a reverse proxy (dev: DEV-LLM-STACK's Traefik with a
 * real LE cert; production NAS-STACK: its own Traefik through the existing
 * passthrough rules). That is what keeps the ~185 KB of mbedTLS server-side SSL
 * and its per-session TLS buffers out of the budget, and it is why the
 * 8 KB-header / per-connection scratch sizing that once looked impossible is
 * affordable. Consequence: the device is open on the LAN with no auth — an
 * accepted trade-off for a personal dev device with no accounts on it, and the
 * thing to revisit before this is anything public-facing.
 *
 * Credentials live in their OWN NVS partition (`storage`, see partitions.csv),
 * never in esp_wifi's private `nvs.net80211`. esp_wifi with
 * CONFIG_ESP_WIFI_NVS_ENABLED=y caches whatever config it is last given in that
 * namespace, but that copy is treated as disposable: every boot re-pushes the
 * SSID/passphrase from `storage` via esp_wifi_set_config(). This is what makes
 * the credentials survive `nvs_flash_erase()`, which main.c still calls to
 * recover from a corrupt default NVS — with the driver's namespace and ours in
 * different partitions, that recovery can no longer cost the user their WiFi.
 * The one thing that DOES erase both partitions on purpose is the serial
 * `RESET ALL` (orb_net.c:net_factory_reset): a factory reset has to reach the
 * driver's copy, or it leaves a passphrase on a board that is about to change
 * hands. Surviving an accident is not the same as surviving a factory reset.
 *
 * The timezone lives in that same namespace under `tz`, for the same reason: it
 * is device config the owner set once, and reopening the case to recover a
 * corrupt partition must not quietly put the dial an hour out with nothing on
 * screen to explain it. Unset means UTC, and /api/v1/status says so rather than
 * letting a wrong-looking dial be the only symptom.
 *
 * The orb's NAME lives beside it under `name`, on the same argument and with the
 * same durability requirement — and the DEVICE, not the hub, is the authority for
 * it. The hub's fleet row keeps a copy so a card can render a fleet without
 * dialing thirty boards, but that copy is a cache: a deleted hub store or a
 * reflashed board used to cost the owner the word they typed while the device
 * went on announcing its MAC. Set it with POST /api/v1/name, or in the join body
 * during onboarding, and read it off /api/v1/status. Unset means unnamed, and the
 * status field is the empty string rather than a placeholder, so a caller can
 * still tell "never named" from "could not be asked".
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <time.h>

#include "esp_err.h"

/**
 * Bring up networking: netif + event loop + esp_wifi, then either associate as
 * STA from stored credentials or open the provisioning SoftAP, then start the
 * config server.
 *
 * NEVER fatal. If any stage fails this logs it, leaves the clock running, and
 * returns the error — the display is the product, and a broken radio must not
 * take the clock down with it on a device in a sealed case.
 */
esp_err_t orb_net_start(void);

/**
 * Pin the httpd task's worst-case stack block out of the heap BEFORE the theme
 * maps, and net_start_httpd() releases it the moment the ladder runs. Guards the
 * fragmentation flavor of the headless boot — one board was seen with a 3,456 B
 * largest internal block, under the ladder's smallest tier. The other flavor
 * (refused task create with ample heap, serial capture 2026-10-26) is answered
 * by the ladder's retry timer, not by this. Call once, before orb_theme_boot();
 * never fatal — a board that cannot reserve still starts without the shield.
 */
esp_err_t orb_net_reserve_httpd_stack(void);

/** Free the reserve unused: a boot that never starts the network (disk mode). */
void orb_net_release_httpd_stack(void);

/**
 * Apply a factory reset acked on the PREVIOUS boot, by the serial `RESET ALL` or
 * on the knob (the LAN/phone/Orb Manager factory card). Neither door erases where
 * it lands (the radio task's 3 KB stack, measured too small for a double
 * nvs_flash_erase; see the 2026-10-27 bench), so each sets its own RTC-held
 * intent, acks, and reboots; this call finds the intent, logs which door set it,
 * runs the same net_factory_reset() on a temporary 8 KB task, clears it, and
 * hands the default NVS back initialised (the erase deinitialises it, and
 * esp_wifi_init needs it: bench F20). Call once from
 * app_main, after nvs_flash_init and before anything has fragmented the internal
 * pool — that is the one moment the erase is cheap. Returns ESP_OK when nothing
 * was pending; the erase's own error when the wipe came back partial (logged
 * loudly, boot continues, same honesty as the inline door ever had).
 */
esp_err_t orb_net_apply_pending_factory_reset(void);

/** True once STA has an IP (or the SoftAP is up and reachable). */
bool orb_net_is_up(void);

/** True while serving the provisioning SoftAP with no STA link: a first boot
 *  with no credentials, or a one-boot session requested by
 *  orb_net_request_provisioning(). */
bool orb_net_is_provisioning(void);

/** §66: true when this boot is a setup boot — no stored network, or a requested or
 *  rescue session. Read-only; app_main asks it before anything expensive, and
 *  orb_net_start() takes the same branch. In a setup boot only the panel, the knob,
 *  the radio and the setup screen run, and the boot ends by rebooting on a lease. */
bool orb_net_setup_boot(void);

/** The setup AP's SSID ("orb-XXXX"), NUL-terminated into out. */
void orb_net_ap_ssid(char *out, size_t cap);

/** v1.9.17: the setup screen's word on the join. 0 while there is no lease (the join code stays
 *  on the glass); 1 joined, the hotspot held for the phone whose page is on it; 2 joined, the
 *  hotspot closing and the orb restarting into its dial within seconds. The joined network's name
 *  is copied into ssid ("" for 0). Any task. */
int orb_net_setup_joined(char *ssid, size_t cap);

/**
 * D2: ask the NEXT boot to come up in provisioning even though credentials are
 * stored, so an orb on a network that no longer works can be recovered from a
 * phone. The request lives in RTC slow memory (noinit): it survives esp_restart()
 * and is consumed by that one boot. It is never written to flash, so it cannot
 * outlive a reboot loop or a botched OTA.
 *
 * "Dies with the power" means VDD removal — an unplug or a brownout. Measured on
 * the bench: a chip reset that keeps power applied (rst:0x15, RTS on EN) does NOT
 * clear it. Do not build a cancel path on the reset button.
 *
 * Returns false (having changed nothing) when this build has no SoftAP fallback.
 * Does NOT reboot — the caller decides when, and how to be polite about it.
 *
 * Writers today: none yet. D5's knob hold and any hub-initiated recovery call
 * this; D4's sojourn expiry must NOT, or the reboot it performs re-enters
 * provisioning and the session never ends.
 */
bool orb_net_request_provisioning(void);

/** The STA IPv4 as dotted-quad text, or "" when not associated. */
const char *orb_net_ip_str(void);
/** OM F3 (F-D6): the station IPv4 the HTTP gate answers from, as text; "" with no station
 *  address. The caller decides whether it may leave the orb (orb_studio_core_private_ipv4). */
const char *orb_net_sta_ip(void);

/**
 * True once SNTP has landed and the system clock is real (i.e. the dial may
 * read time()). False before the first sync and with CONFIG_ORB_NET_ENABLE=n,
 * which is the caller's cue to keep free-running from its own boot epoch —
 * a stale dial beats a 1970 dial.
 */
bool orb_net_time_synced(void);

/* ---- the zone table, for the OS's other readers ------------------------------
 *
 * Accessors over the ONE table orb_net.c already serves rather than a second
 * copy: s_tz_tbl is the device's truth about which zones exist, and the NVS
 * write, the validation and the setenv/tzset all stay inside net_tz_set() —
 * one behaviour, several doors (the page's POST, the join's optional tz field,
 * and the home location through orb_net_tz_set_str below). The dial had its
 * own zone page here until 2026-11-01; the home sets the zone now, and ABOUT
 * only names it.
 *
 * All safe from any task: the table is const, and the reads take no lock.
 */

/** Rows in the zone table; 0 when networking is compiled out. */
int orb_net_tz_count(void);

/** The stored key for row i (what NVS holds), or "" out of range. */
const char *orb_net_tz_key(int i);

/** The IANA name row i stands for ("America/Phoenix" for US/Arizona), or "". */
const char *orb_net_tz_iana(int i);

/** The city-style label for row i, or "" out of range. */
const char *orb_net_tz_label(int i);

/** The zone currently in effect ("UTC" when none is set), or "" if unavailable. */
const char *orb_net_tz_current(void);

/** Row index of the zone currently in effect, or -1 if it is not in the table. */
int orb_net_tz_current_index(void);

/** Validate, persist and apply a zone given as text (a table key or a POSIX
 *  rule) through the same net_tz_set() path. NULL on success, else the reason.
 *  The home location's door (main/net/orb_home.c); blocks on NVS. */
const char *orb_net_tz_set_str(const char *tz);

/** Row index whose IANA name is `iana`, or -1. */
int orb_net_tz_find_iana(const char *iana);

/**
 * The OWNER's tz offset in effect at `when`, minutes east of UTC, DST-aware
 * (D17, plan §0.7) — the measured localtime-minus-gmtime diff, the same
 * computation the tz echo on /api/v1/status uses. Reports the zone; never
 * sets it: net_tz_set() stays the single write door. ESP_ERR_INVALID_ARG for
 * a NULL out; ESP_ERR_NOT_SUPPORTED with networking compiled out is NOT used
 * — a disabled build answers UTC (0) so the broker's entry stays a plain
 * pass-through.
 */
esp_err_t orb_net_tz_offset(time_t when, int32_t *offset_min);

/* ---- the orb's own name -----------------------------------------------------
 *
 * Accessors over the ONE copy orb_net.c keeps in s_name, so a caller cannot get a
 * stale second copy. The name is the device's, not the hub's: read it here, and
 * POST /api/v1/status mirrors it.
 */

/** The stored name, or "" when the orb is unnamed. Never NULL, always NUL-terminated,
 *  and safe from any task: the string is only ever replaced whole by net_name_set(). */
const char *orb_net_name(void);

/** The longest name this device accepts (orbfleet.MaxName, kept equal by test). */
int orb_net_name_max(void);

/**
 * Validate and persist — the identical sequence POST /api/v1/name runs, and the
 * only way to name the device from on-device code. ESP_ERR_INVALID_ARG for a NULL
 * `name`; ESP_FAIL when the device refused the string or could not write it (the
 * reason is logged, not returned); ESP_OK otherwise. `name` may be "" to clear,
 * which is not an error. Nothing on the dial displays this today; it is the record
 * the hub and any later UI read from.
 *
 * Call it after orb_net_start(). There is no not-yet-open state to report, because
 * the tz setter beside it has none either and an unopened handle simply fails the
 * write, which lands as ESP_FAIL — the same answer a refused string gives.
 */
esp_err_t orb_net_name_set(const char *name);

/** B12 (docs/specs/o3-extras-firmware.md §3): the new owner's move asked the orb to forget its
 *  network (the handover's forgetWifi). Erases the stored network, nothing else; the caller
 *  restarts, and the boot after finds no network and opens setup. Radio task only (the same
 *  handle every credential write uses). */
void orb_net_forget_network_on_radio(void);

/* ---- K2: the paired list and the pairing, for the on-device UI (k2-4) ------
 *
 * The settings pages read the auth state through these and nothing else: the
 * list itself is orb_auth's, the lock is orb_net's, and a page that went around
 * either would be a second answer to give. All safe from any task. */

/** A pairing waiting for the knob: true, with its 6-digit code, the caller's name
 *  and kind word filled; false with code "" outside a pairing. The pairing card
 *  polls this exactly as the input router's control channel does. */
bool orb_net_pair_on_glass(char code[7], char name[33], const char **kind);

/** The physical knob answered the card: press is yes, a turn or long press is no.
 *  A yes past the eight-caller cap ends the pairing the way §3 step 4 says. */
void orb_net_pair_answer(bool yes);

/* ---- wm-1: the glass's invite and its one note, for the on-device UI (wm-3) --
 *
 * The same posture again: the invite is orb_auth's state, the lock is orb_net's,
 * and the card that shows a QR has no business reading anything else. In a build with
 * CONFIG_ORB_NET_ENABLE=n there is no card to paint and no core to ask: the two reads answer
 * false, the note answers false with an empty name, and the cancel does nothing. */

/** Put the glass's own invite on the glass: true and hex (32 lower-case characters, the
 *  invite itself, for the QR that asks a phone to come closer) when one was minted, false and
 *  hex "" when there is no invite to offer. It replaces whatever invite was live, it is gone
 *  after ORB_AUTH_INVITE_TTL_S, and it never crosses the network in the clear: it is on this
 *  machine's glass and nowhere else. */
bool orb_net_invite_glass(char hex[33]);

/** Whether the live invite is this glass's, right now (pruned against its own 120 s): whether
 *  the card should paint a QR and its countdown at all. */
bool orb_net_invite_glass_live(void);

/** The card's own back out: drops the glass's invite if that is what is live. A caller's invite
 *  over the LAN is that caller's business, and this leaves it alone. */
void orb_net_invite_glass_cancel(void);

/** The one note an invited pairing leaves: true once, with the new caller's name, and false
 *  every time after that — taking it is the only way it goes away. */
bool orb_net_paired_note_take(char name[33]);

/** WM (docs/specs/wm-design.md §2.4): true once, to the first caller after a try JOINED a new
 *  network, and `ip` (16 bytes, may be NULL) holds the address that lease vouched for. A take,
 *  not a peek: the second question must answer honestly. wm-3's glass card is the first caller;
 *  with networking compiled out this is a constant false. */
bool orb_net_wifi_moved_take(char ip[16]);

/** Callers currently paired (0..8) — the PAIRED page's row count. */
int orb_net_paired_count(void);

/** Row i of the paired list (0..count-1): name, kind word ("manager" "phone"
 *  "sdk" "key"), last use in the orb's epoch (0 = never used). False out of range. */
bool orb_net_paired_row(int i, char *name, size_t cap, const char **kind, uint32_t *last_use);

/** Remove row i — the Settings PAIRED page's second press. Removes and stores at
 *  once (RAM and NVS, like the LAN door); false for a row nobody holds. */
bool orb_net_paired_remove_row(int i);

/* ---- K2b: the factory-reset card, for the on-device UI (k2b-3) --------------
 *
 * The same posture as the four accessors above: the card is the core's, the lock
 * is orb_net's, and a page that went around either would be a second answer to
 * give. All safe from any task, and all four answer "" or false in a build with
 * CONFIG_ORB_NET_ENABLE=n — no card can be on a glass such a build can show. */

/** A factory reset waiting on the knob: true, with the requester's name and its
 *  kind word ("manager" "phone" "sdk") filled; false with name "" and kind ""
 *  outside a card. A card whose ORB_AUTH_RESET_TTL_S ran out is not on the glass,
 *  whatever a page's last poll left behind, and a requester that has left the list
 *  reports no name — the core refuses its poll for the same reason. */
bool orb_net_reset_on_glass(char name[33], const char **kind);

/** The physical knob answered a reset card: press is yes, a turn or a long press is
 *  no. True only for the press that confirmed it — and that is the one and only
 *  path by which a card becomes net_reset_confirmed(): deferred intent, the same
 *  log lines the serial `RESET ALL` prints, and the boot-top apply. A route over
 *  the LAN is never on this path, which is what makes the card a promise. */
bool orb_net_reset_answer(bool yes);

/** v1.9.16: the dial's own FACTORY RESET row, confirmed by two physical presses on the menu
 *  (menu_view.c's act_erase). Takes the knob card's confirmed path, net_reset_confirmed():
 *  the intent word, the reset log lines, the clean-reboot note and the reboot whose boot top
 *  erases. Wi-Fi, settings, pairings, apps, themes and the SD card go (v1.9.16). No LAN route reaches it. */
void orb_net_factory_reset_local(void);

/** Either card is up: the poll's cheap question before it asks which one, so the
 *  knob stops meaning "next row" for the two seconds a card owns the glass. */
bool orb_net_card_on_glass(void);

/** "http://<station IP>/" on a joined network, "http://192.168.4.1/" while the setup
 *  AP broadcasts, "" with neither — the address a card's "open the hub" line and the
 *  QR print (k2b-3), where the IP form is the one a phone can both resolve and act
 *  on: many Androids do not answer `.local`, and the pairing a scan starts belongs to
 *  the address the phone opened. The mDNS name still answers orb_mdns_hostname(), and
 *  the host check still checks it. A static buffer, as that one is. */
const char *orb_net_page_url(void);

/* ---- O3: what Studio Mode (main/net/orb_studio.c) borrows from the doors --------------------
 * A delivery or an app update downloaded from the site lands on the card through the store
 * door's own calls, so it takes the same bulk lane the LAN upload doors take (one body on the
 * card at a time: the LAN door answers 409 "an upload is already in progress" meanwhile) and
 * shows the same copy arc. Any task but httpd's. */
bool orb_net_bulk_take(uint32_t wait_ms);
void orb_net_bulk_give(void);
void orb_net_copy_quiet(bool on);
