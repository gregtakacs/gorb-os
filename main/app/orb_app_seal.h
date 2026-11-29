/* main/app/orb_app_seal.h — the slot's seal: the install's recorded check.
 *
 * The check runs once, at install, and its result is written into the slot's
 * header sector at ORB_SEAL_OFF, before the header (D9: the header is still
 * written last, so a torn install is an absent app). 92 bytes, little-endian,
 * the layout of docs/specs/k1-design.md §"The slot seal":
 *
 *   magic "OSEAL1\0\0" (8) | state u32 | role u32 | key_id [32] |
 *   code_sha256 [32] | hdr_crc u32 | crc u32
 *
 * crc is CRC32 of the 88 bytes before it — the crc32 function is passed in, as
 * it is to orb_app_manifest.c, which keeps this file free of device headers:
 * tools/host_app_seal_test.py compiles it and the boot rule on the host.
 */
#ifndef ORB_APP_SEAL_H
#define ORB_APP_SEAL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ORB_SEAL_OFF   0x800u            /* inside the slot's header sector */
#define ORB_SEAL_BYTES 92u
#define ORB_SEAL_CRC_COVER 88u           /* everything the crc covers */
/* The design's byte table (k1-design.md §"The slot seal") lists fields that pack
 * to 88 including the crc, while the size here is fixed at 92 and the crc covers
 * the 88 before it: the four bytes at offset 84 are padding, always zero, inside
 * the crc's cover — so no byte of the seal can flip unseen.
 */

typedef enum {
    ORB_SEAL_NONE = 0,           /* all 0xFF: an erased region, no seal */
    ORB_SEAL_SIGNED = 1,         /* role 1 release or 2 app, key_id the verifying key */
    ORB_SEAL_UNSIGNED_DEV = 2,   /* installed in developer mode; role 0, key_id zero */
    ORB_SEAL_DAMAGED = 99        /* not a state that packs: any other failure to validate */
} orb_seal_state_t;

typedef struct {
    orb_seal_state_t state;
    uint32_t role;
    uint8_t  key_id[32];
    uint8_t  code_sha256[32];    /* the container's code region as installed, zeros if none */
    uint32_t hdr_crc;            /* copy of the slot header's word, binding the two */
    uint32_t flags;              /* M1f: ORB_SEAL_PAID packs as OSEAL2; 0 packs as OSEAL1 */
} orb_seal_t;

/* M1f (docs/specs/m1f-licence-design.md §2.4): "OSEAL2\0\0" is the same layout with the
 * padding word at offset 84 holding the flags; only ORB_SEAL_PAID exists, and only on a
 * SIGNED seal of role 2 (app). A firmware from before M1f reads OSEAL2 as damaged. */
#define ORB_SEAL_PAID 1u

void orb_seal_pack(const orb_seal_t *s, uint8_t out[ORB_SEAL_BYTES],
                   uint32_t (*crc32)(uint32_t, const uint8_t *, size_t));
/* Returns the parsed state, or ORB_SEAL_DAMAGED: bad magic, bad crc, a state
   outside {SIGNED, UNSIGNED_DEV}, or a role its state does not allow. */
orb_seal_state_t orb_seal_parse(const uint8_t in[ORB_SEAL_BYTES], orb_seal_t *s,
                                uint32_t (*crc32)(uint32_t, const uint8_t *, size_t));

/* The boot rule, one call per parsed slot. `slot_hdr_crc` is the slot header's
   own word: a seal whose hdr_crc is another header's is stale, whatever else
   it says. `on_legacy_list` means the first-boot capture recorded this slot
   with this header — slot and crc both matching, the caller checks. */
typedef enum {
    ORB_LOAD_YES = 1,
    ORB_LOAD_HELD_DEV,       /* needs developer mode */
    ORB_LOAD_HELD_NOCHECK,   /* no recorded signature check */
    ORB_LOAD_HELD_DAMAGED,   /* damaged seal */
    ORB_LOAD_HELD_STALE      /* seal does not match the app */
} orb_load_rule_t;

orb_load_rule_t orb_seal_load_rule(orb_seal_state_t st, const orb_seal_t *s, uint32_t slot_hdr_crc,
                                   bool devmode, bool on_legacy_list);
/* The exact sentence the apps list shows, for a held rule. */
const char *orb_seal_held_reason(orb_load_rule_t r);

/* BF8 (docs/specs/bf-v191-bench-fixes-firmware.md §8.4, owner Q8): a row held for wanting
   developer mode, for no recorded signature check, or for a seal that does not match is not
   the owner's app — it cannot run — so every seed and shelf rule treats it as absent, and the
   signed copy may replace it. A damaged seal is not one of them. */
bool orb_seal_held_replaceable(orb_load_rule_t r);

/* The card keeps the container a replace took off: <final> becomes <final>.held, the
   newest only (an older .held goes first). The walk lists only "*.orbapp", so a kept file
   never loads; a developer installs it again by hand. 0 when it was kept, -1 when the
   rename failed (the caller removes <final> as it always did). held: room for the name. */
#define ORB_SEAL_HELD_EXT ".held"
int orb_seal_keep_held(const char *final_path, char *held, size_t cap);

#endif /* ORB_APP_SEAL_H */
