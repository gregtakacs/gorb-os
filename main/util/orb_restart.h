/* orb_restart.h — why the last software restart happened, kept across it.
 *
 * rst_name "sw" says only that esp_restart() ran, and a dozen places in main/ call it
 * (bench F8, Bronze 2026-11-19: one `sw` restart about 7 s after an unsigned-image
 * refusal, during the next upload, never reproduced). Each of them now writes its reason
 * here first, and the OTA door writes the stage it is in, both into RTC memory that a
 * software reset (and a panic) keeps. The next boot prints one line naming them, and
 * /api/v1/log repeats it for the rest of that boot, so the next one names itself.
 *
 * Every writer is plain stores into RTC memory plus a checksum: callable from any task
 * and from an esp_timer callback, no lock, no log, no allocation. Two writers racing on
 * the same record can only spoil its checksum, which reads as "not recorded".
 */
#pragma once

#include <stdint.h>

/* Record why this restart happens, just before esp_restart(). why is copied (truncated to
 * 47 chars, anything outside printable ASCII as '?'); NULL or "" records "unnamed". */
void orb_restart_note(const char *why);

/* The OTA door's stage, kept for the boot after a restart: a short word ("receiving",
 * "asking", "erasing", "writing", "verifying", "refused", "staged", "aborted"; up to 11
 * chars), done/total in bytes. */
void orb_restart_ota_stage(const char *stage, uint32_t done, uint32_t total);

/* Change only the stage word of the recorded OTA stage, keeping its byte counts (a
 * refusal names how far the upload had come). No record yet: records stage 0/0. */
void orb_restart_ota_mark(const char *stage);

/* Validate both records (magic + checksum, as orb_panic.c does), log ONE line describing
 * the last restart, then clear both so nothing is reported twice. Called once in
 * app_main, right after orb_panic_boot(). rst is esp_reset_reason() as an int. Logs:
 *   a note:                 "last restart: <why> (noted at +S.mmm s, reset <rst>)"
 *   no note, software:      "last restart: software, reason not recorded"
 *   no note, other, OTA:    "last restart: reset <rst>, nothing noted"
 * each followed by "; ota was <stage> <done>/<total> B at +S.mmm s" when the OTA door had
 * recorded a stage. Nothing else (a cold power-on reads RTC noise, which validates as
 * nothing) logs nothing. ESP_LOGW when rst is a software reset, else ESP_LOGI. */
void orb_restart_boot(int rst);

/* The line orb_restart_boot logged ("" when none), kept for the rest of this boot. */
const char *orb_restart_last(void);
