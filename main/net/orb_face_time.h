#pragma once
/**
 * orb_face_time — the firmware glue of the T5 face-time meter (orb_face_time_core.h has the
 * rule and the table). The router's poll samples the glass on the LVGL task about once a
 * second; the daily check-in reads the day's seconds for the themes it gathered. The table is
 * RAM only (a reboot starts the day's count again; the site keeps the day's largest number).
 */
#include <stdint.h>
#include "orb_studio_core.h"   /* orb_studio_theme_t */

#ifdef __cplusplus
extern "C" {
#endif

/** Sample the glass and credit the theme on it. LVGL task (the router's poll); rate-limited
 *  inside, so it may be called on every poll. */
void orb_face_time_poll(void);

/** out[i] = the day's whole seconds on the glass for themes[i] (0..86400), or -1 when not
 *  measured (the clock is not synced). Any task. */
void orb_face_time_fill(const orb_studio_theme_t *themes, int n, int32_t *out);

#ifdef __cplusplus
}
#endif
