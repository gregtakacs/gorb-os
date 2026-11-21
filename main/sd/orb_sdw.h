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

/** The boot step: main.c calls it once, before display_init() and the jobs worker, network
 *  and USB start. With no stored request it costs one NVS read and returns. */
void orb_sdw_boot(void);

/** How this boot's erase ended, for /api/v1/status sd.wipe: "" (no erase this boot),
 *  "erased", "no_card", "unreadable", "other_card" or "failed". */
const char *orb_sdw_result(void);
