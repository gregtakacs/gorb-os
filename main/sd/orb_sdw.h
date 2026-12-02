/* orb_sdw.h — erasing the SD card during setup (docs/specs/sdw-design.md).
 *
 * The setup boot raises a card on the setup screen when the captive page or the serial
 * SDWIPE verb asks; the orb's own knob answers it, and a yes stores a request in NVS
 * (`storage`, namespace "sdw"). The next NORMAL boot's orb_sdw_boot() reads it, before
 * anything else touches the card, and reformats the card's FAT volume in place. The
 * decisions are orb_sdw_core.c's (pure, tools/host_sdw_test.py); this is the glue.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>

#include "esp_err.h"

/** The boot step: main.c calls it once, before display_init() and the jobs worker, network
 *  and USB start. With no stored request it costs one NVS read and returns false. True when
 *  a stored request made it look at the card (mounted it, erased it or refused it): a setup
 *  boot then restarts clean, so its tight internal RAM never carries a card mount. */
bool orb_sdw_boot(void);

/** v1.9.16 (owner, bench 27): a factory reset asks for the card erase. Writes the same
 *  "requested" record the knob's confirm writes, into `storage` (which the reset has just
 *  formatted), so orb_sdw_boot formats the card later in this boot. `from_reset` only names
 *  the caller in the log. ESP_FAIL when the record could not be stored; ESP_ERR_NOT_SUPPORTED
 *  in a build without the card. */
esp_err_t orb_sdw_request(bool from_reset);

/** How this boot's erase ended, for /api/v1/status sd.wipe: "" (no erase this boot),
 *  "erased", "no_card", "unreadable", "other_card" or "failed". */
const char *orb_sdw_result(void);

/* ---- the setup boot's card (sdw-design §4.1). Every function is safe from any task. ---- */

/** POST /api/v1/setup/sdwipe: the HTTP status, with the constant JSON answer in *ans. */
int orb_sdw_door_answer(bool setup_boot, bool json_ct, const char *body, size_t n, const char **ans);
/** The serial SDWIPE verb with its operand (NULL: the plain ask): the console line to print.
 *  `fresh` skips the press only on the boot orb_sdw_note_boot_flash() saw start on a fully
 *  erased chip (owner ruling R6). Call from the radio task: a no-press yes writes NVS. */
const char *orb_sdw_serial_answer(bool setup_boot, const char *operand);
/** main.c, before anything formats the default `nvs` partition: remember whether this boot
 *  started on a chip whose `nvs` no boot ever formatted (only a full erase leaves it so). */
void orb_sdw_note_boot_flash(void);
/** /api/v1/status sd.wipe_card: "none" "waiting" "confirmed" "declined" "expired" "failed". */
const char *orb_sdw_card_word_now(void);

/** The setup screen's poll (LVGL task): the card's state now (ORB_SDW_NONE / WAITING /
 *  CONFIRMED), printing the console line when it changes (SDWIPE-NAK expired). */
int orb_sdw_glass_poll(void);
/** The PHYSICAL knob answered (setup_view reads the knob driver, never input_router): a
 *  press is the yes, a turn or a hold the no. True only for the press that confirmed AND
 *  whose request reached NVS; a yes that could not be stored ends the card "failed". */
bool orb_sdw_glass_answer(bool yes);
