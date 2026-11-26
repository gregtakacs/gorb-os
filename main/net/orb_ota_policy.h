/* orb_ota_policy.h — om-fw-2 (F-D2): the OTA accept/refuse decision, as data.
 *
 * The K1-2 order (docs/specs/om-fw-design.md §3.2, reproduced by the ladder that
 * om-fw-1 pinned) said: an image that verifies and is not older than the running
 * firmware is staged, and an older one is staged too once the knob says yes. The
 * signed-only contract inverts the rest: the channel cannot authorise anything,
 * so the answer to "may this image go in the slot" is decided by WHERE the offer
 * came from and nothing else. That answer is a pure function, and this module is
 * nothing but that function — no heap, no esp headers, no log lines — so the
 * host test can table-drive every arm of it and the mutation pass can compile
 * its own wrong copies of it.
 */
#ifndef ORB_OTA_POLICY_H
#define ORB_OTA_POLICY_H

#include "orb_version.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Where the offer arrived. LAN is the orb's own hotspot / owner-signed local
 * push, which keeps the knob as its second factor; SITE is the hub and the
 * Manager, where the knob is not reachable and never was a consent. */
typedef enum {
    ORB_OTA_LAN = 0,   /* the channel with a knob beside the orb */
    ORB_OTA_SITE = 1,  /* the channel that is not standing next to the orb */
} orb_ota_policy_t;

/* What the policy says about one candidate image, given how its version
 * compares to the running one. */
typedef enum {
    ORB_OTA_ALLOW = 0,        /* stage it */
    ORB_OTA_ASK_KNOB,         /* LAN only: stage it if the knob says yes */
    ORB_OTA_REFUSE_SAME,      /* it is the version already running */
    ORB_OTA_REFUSE_NOT_NEWER, /* older, and nothing on this channel may authorise that */
} orb_ota_decision_t;

/* `ord` is orb_version_order(running, incoming) — the one version order
 * (docs/signing.md §5): NEWER installs, IDENTICAL is the byte-equal stamp,
 * ASK is older, a differently-built same release, or a stamp that does not
 * parse (no order is provable, which is exactly "not newer"). The contract
 * (docs/specs/om-fw-design.md §4 F-D2), table-first:
 *   NEWER     — both channels allow (F-D2.4, F-D2.5);
 *   IDENTICAL — both refuse as the version already running (F-D2.3, F-D2.4);
 *   ASK       — LAN asks the knob (F-D2.1, which is h_ota's K1-2 ladder
 *               transposed); SITE refuses not-newer (F-D2.2: an order that
 *               cannot be proved is an order that cannot be claimed).
 * Anything that is not NEWER — every future value included — falls to the
 * same arms: ASK means "no newer could be shown", and the default IS that.
 */
orb_ota_decision_t orb_ota_policy_decide(orb_ota_policy_t p, orb_ver_order_t ord);

#ifdef __cplusplus
}
#endif
#endif /* ORB_OTA_POLICY_H */
