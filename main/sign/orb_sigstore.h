/* orb_sigstore.h — the signature store: the NVS downgrade log (K1 step 2),
 * the developer-mode flag and the legacy list (K1 step 3).
 *
 * Namespace `orb.sig` on the `storage` partition: the only durable record of a
 * firmware or app downgrade the owner allowed on the knob. An audit trail has
 * to outlive the act it records, so the log lands in NVS before the install
 * proceeds and every kept entry prints once on the next boot.
 *
 * The same namespace keeps the two answers the boot rule needs: whether this
 * orb runs in developer mode, and which seal-less slots the first K1-3 boot
 * found already installed.
 */
#ifndef ORB_SIGSTORE_H
#define ORB_SIGSTORE_H

#include <esp_err.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Appends one allowed downgrade (or same-release rebuild, or unprovable install: the
 * line names which) to the log (last 4 kept, newest first) and
 * ESP_LOGWs it with the kind ("firmware", "app"), the installed stamp and the
 * incoming stamp as the caller read them. Never fails the act it records: an
 * NVS that refuses is logged, not propagated. */
void orb_sigstore_downlog(const char *kind, const char *from, const char *to);

/* One ESP_LOGI line per kept entry, at boot, after NVS is up. An absent or
 * corrupt log prints nothing but its own one-line notice. */
void orb_sigstore_print_downlog(void);

/* The same kept entries as text, for /api/v1/log after a reboot has rolled the boot
 * print out of the log ring (bench F8): one line per entry, newest first, in the boot
 * print's words with a "# " prefix — "# <what> #<i> (up +<s>s): <kind> <from> -> <to>\n", where
 * <what> is "downgrade", "same-release rebuild" (the two stamps share a release, F9) or
 * "unprovable install" (a stamp that does not parse).
 * Read-only (nothing is written to NVS). Never writes past cap and always terminates
 * when cap > 0; a line that does not fit is left out whole. No storage, no namespace, no
 * blob or an unreadable one: 0 bytes. Returns the bytes written, excluding the NUL. */
size_t orb_sigstore_downlog_text(char *out, size_t cap);

/* Developer mode, ns("devmode") u8: off when absent or unreadable, and off is
 * the rule — the flag only ever widens what may install or load. */
bool orb_sigstore_devmode(void);

/* Turn the same flag on or off: the same key, namespace and partition, written and
 * committed through the same `storage` open every other key pays. A store that cannot
 * be opened is refused (ESP_ERR_NOT_FOUND) rather than half-written: an orb whose sig
 * store is gone must not carry a developer-mode promise the verifier can never read.
 * The Settings > DEVELOPER row is the only caller — no LAN route, serial command or
 * app API reaches this. */
esp_err_t orb_sigstore_set_devmode(bool on);

/* The legacy list, ns("legacy"): the slots the first K1-3 boot found installed
 * without a seal, each bound to its header's crc. `load` fills the caller's
 * arrays and returns the count, 0 for none and for junk; `done` is the once
 * marker, set by `capture` even when it captured an empty list; `drop` removes
 * one slot's entry, an uninstall's right to be off a list it left. */
int orb_sigstore_legacy_load(uint8_t slots[8], uint32_t crcs[8]);
esp_err_t orb_sigstore_legacy_capture(const uint8_t *slots, const uint32_t *crcs, int n);
bool orb_sigstore_legacy_done(void);
esp_err_t orb_sigstore_legacy_drop(uint8_t slot);

#ifdef __cplusplus
}
#endif
#endif /* ORB_SIGSTORE_H */
