/* orb_app_licence.h — the orb's licences for paid apps: the store (M1f;
 * docs/specs/m1f-licence-design.md §2).
 *
 * NVS namespace `orb.lic` on the `storage` partition (a factory reset or RESET ALL
 * forgets it): the holder the site last named, one licence per slug, one
 * withdrawal watermark per slug. Every rule lives in main/sign/orb_licence.c
 * (pure, host-tested); this file is the RAM mirror, its one mutex, and the flash.
 *
 * Tasks. The mirror is loaded once at boot (orb_lic_store_init, the main task,
 * before the boot resolver asks orb_lic_store_rule) and every later change is a
 * RAM change, made on any task under the mutex. The flash follows only on a
 * flash-safe stack: orb_lic_store_flush() runs on the radio task (Studio's NVS hop,
 * orb_studio_nvs_on_radio) and on the worker. The boot is the one authority on
 * what runs: a change that can move a paid row's decision bumps the generation,
 * and Studio arms one restart for it.
 */
#ifndef ORB_APP_LICENCE_H
#define ORB_APP_LICENCE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "orb_licence.h"

#ifdef __cplusplus
extern "C" {
#endif

#define ORB_LIC_STORE_MAX 16       /* licences, and watermarks, kept (8 slots plus slack) */

/* Load the mirror from NVS, each licence parsed (its signature was verified when it
 * was received). Main task, before the boot resolver. Idempotent. */
esp_err_t orb_lic_store_init(void);

/* The load decision for a paid row of `slug`, now (orb_lic_rule over the mirror). */
orb_lic_rule_t orb_lic_store_rule(const char *slug);

/* The orb's holder. False when it has none (unlinked, or no M1f answer yet). */
bool orb_lic_store_holder(uint8_t out[ORB_LIC_HOLDER]);

/* A site answer named this holder. True when it differs from the one held: every
 * licence and watermark is then forgotten (they were another account's). */
bool orb_lic_store_set_holder(const uint8_t holder[ORB_LIC_HOLDER]);

/* The link went (401, a new claim, a takeover, a site move): forget everything. */
void orb_lic_store_clear(void);

/* A licence from the site, as its base64url text. Verified, then kept or refused by
 * orb_lic_put_decide. Returns the verdict (not OK: nothing kept); *why carries the
 * refusal's rule (RUN when it was kept or the stored one stands); slug_out its slug. */
orb_lic_result_t orb_lic_store_put(const char *text, size_t n, char slug_out[ORB_LIC_SLUG_MAX + 1],
                                   orb_lic_rule_t *why);

/* The site said `null` for this slug: remember the stored licence's issued as the
 * watermark (or keep a higher one) and forget the licence. */
void orb_lic_store_withdraw(const char *slug);

/* Changes since boot (a counter), and whether the flash is behind the mirror. */
uint32_t orb_lic_store_gen(void);
bool     orb_lic_store_dirty(void);

/* Write the mirror to NVS when it is dirty: watermarks, then licences, then the holder
 * last, so a write cut short leaves no holder (paid apps held until the next answer),
 * never a holder with another account's licences. Flash-safe (internal) stack only. */
void orb_lic_store_flush(void);

#ifdef __cplusplus
}
#endif

#endif /* ORB_APP_LICENCE_H */
