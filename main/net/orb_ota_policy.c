/* orb_ota_policy.c — om-fw-2 §5 F5: the F-D2 table, and nothing else.
 *
 * Deliberately two switches, not a comparison table: the decision differs per
 * channel in WHICH non-newer answers exist, and a table would let a future
 * third channel inherit an arm it was never specified to have. The host test
 * (tools/host_ota_stage_test.py) compiles this file as-is, table-drives every
 * (policy, ord) pair, and recompiles mutated copies of it to prove the table
 * actually moves the answers.
 */
#include "orb_ota_policy.h"

orb_ota_decision_t orb_ota_policy_decide(orb_ota_policy_t p, orb_ver_order_t ord)
{
    if (p == ORB_OTA_LAN) {
        /* F-D2.1: the local channel keeps the K1-2 ladder. An image that is
         * not provably newer is not refused here — it is refused by the
         * knob's answer — because the person with the knob is the only one
         * this orb takes firmware from without an explicit offer. */
        switch (ord) {
        case ORB_VER_NEWER:    return ORB_OTA_ALLOW;
        case ORB_VER_IDENTICAL: return ORB_OTA_REFUSE_SAME;
        default:               return ORB_OTA_ASK_KNOB;   /* ORB_VER_ASK, and anything later */
        }
    }
    /* F-D2.2: the site channel. The identical stamp is the same refusal, and
     * the knob is not on this path — an unprovable order is no order, and
     * nothing here can authorise less than what was offered. The default IS
     * the refusal. */
    switch (ord) {
    case ORB_VER_NEWER:     return ORB_OTA_ALLOW;
    case ORB_VER_IDENTICAL: return ORB_OTA_REFUSE_SAME;
    default:                return ORB_OTA_REFUSE_NOT_NEWER;
    }
}
