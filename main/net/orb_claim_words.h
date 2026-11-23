#pragma once
/**
 * orb_claim_words — the words the cable claim puts on the glass (O4: the takeover card;
 * orb-os-net docs/specs/o4-ownership-design.md §1.3, gorb-os docs/specs/o4-takeover-design.md).
 * The firmware's C has no words file of its own yet; the claim's glass words live here so the
 * code spells none of them. K1's card limits apply (orb_confirm.h): a title of at most
 * ORB_CONFIRM_TITLE_MAX (15) characters, a body of at most ORB_CONFIRM_BODY_MAX (160), ASCII.
 */

/* The takeover card: a press moves the orb to the account at the cable; a turn keeps it. */
#define ORB_CLAIM_W_TAKEOVER_TITLE "Move this orb?"
#define ORB_CLAIM_W_TAKEOVER_BODY \
    "It belongs to another account. Press to move it to the account setting it up over USB; " \
    "its themes, places and home are removed. Turn to keep it."
