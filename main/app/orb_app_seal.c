/* main/app/orb_app_seal.c — pack, parse and the boot rule, with no device calls.
 *
 * Pure: the crc32 comes in as a function pointer, the way orb_app_manifest.c
 * takes it, so the host test compiles this file as it is. Little-endian on the
 * wire, matching the design's layout.
 */
#include "orb_app_seal.h"

#include <stdio.h>
#include <string.h>
#include <unistd.h>

static const uint8_t SEAL_MAGIC[8] = { 'O','S','E','A','L','1',0,0 };
/* M1f (docs/specs/m1f-licence-design.md §2.4): a paid row's seal. The same 92 bytes, its
 * flags in the word OSEAL1 keeps as padding; the new magic is what makes a firmware from
 * before M1f read it as damaged and hold the row, rather than run it as a free app. */
static const uint8_t SEAL2_MAGIC[8] = { 'O','S','E','A','L','2',0,0 };

static void put_le32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}

static uint32_t get_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

void orb_seal_pack(const orb_seal_t *s, uint8_t out[ORB_SEAL_BYTES],
                   uint32_t (*crc32)(uint32_t, const uint8_t *, size_t))
{
    memcpy(out, s->flags ? SEAL2_MAGIC : SEAL_MAGIC, 8);
    put_le32(out + 8, (uint32_t)s->state);
    put_le32(out + 12, s->role);
    memcpy(out + 16, s->key_id, 32);
    memcpy(out + 48, s->code_sha256, 32);
    put_le32(out + 80, s->hdr_crc);
    put_le32(out + 84, s->flags);                  /* OSEAL1: 0, padding inside the crc cover */
    put_le32(out + 88, crc32(0, out, ORB_SEAL_CRC_COVER));
}

orb_seal_state_t orb_seal_parse(const uint8_t in[ORB_SEAL_BYTES], orb_seal_t *s,
                                uint32_t (*crc32)(uint32_t, const uint8_t *, size_t))
{
    /* An erased region reads as no seal. The rule is the whole region, not the
       magic: a seal half-written over an erased slot is damaged, not absent. */
    bool all_ff = true;
    for (int i = 0; i < (int)ORB_SEAL_BYTES; i++) {
        if (in[i] != 0xFF) { all_ff = false; break; }
    }
    memset(s, 0, sizeof(*s));
    if (all_ff) {
        s->state = ORB_SEAL_NONE;
        return ORB_SEAL_NONE;
    }
    const bool v2 = memcmp(in, SEAL2_MAGIC, 8) == 0;
    if (!v2 && memcmp(in, SEAL_MAGIC, 8) != 0) return ORB_SEAL_DAMAGED;
    if (get_le32(in + 88) != crc32(0, in, ORB_SEAL_CRC_COVER)) return ORB_SEAL_DAMAGED;
    uint32_t st = get_le32(in + 8);
    uint32_t role = get_le32(in + 12);
    if (v2) {
        /* a paid row: signed by an app key, and the paid flag and nothing else */
        if (get_le32(in + 84) != ORB_SEAL_PAID || st != (uint32_t)ORB_SEAL_SIGNED || role != 2)
            return ORB_SEAL_DAMAGED;
        s->flags = ORB_SEAL_PAID;
    }
    if (st == (uint32_t)ORB_SEAL_SIGNED) {
        if (role != 1 && role != 2) return ORB_SEAL_DAMAGED;   /* release or app, no other */
    } else if (st == (uint32_t)ORB_SEAL_UNSIGNED_DEV) {
        if (role != 0) return ORB_SEAL_DAMAGED;                /* the design: role 0, key zero */
    } else {
        return ORB_SEAL_DAMAGED;                               /* 0 packs as erased, 3 does not exist */
    }
    s->state = (orb_seal_state_t)st;
    s->role = role;
    memcpy(s->key_id, in + 16, 32);
    memcpy(s->code_sha256, in + 48, 32);
    s->hdr_crc = get_le32(in + 80);
    return s->state;
}

orb_load_rule_t orb_seal_load_rule(orb_seal_state_t st, const orb_seal_t *s, uint32_t slot_hdr_crc,
                                   bool devmode, bool on_legacy_list)
{
    if (st == ORB_SEAL_SIGNED) {
        if (s->hdr_crc != slot_hdr_crc) return ORB_LOAD_HELD_STALE;
        return ORB_LOAD_YES;             /* a signed slot loads whatever the mode says */
    }
    if (st == ORB_SEAL_UNSIGNED_DEV) {
        if (s->hdr_crc != slot_hdr_crc) return ORB_LOAD_HELD_STALE;
        return devmode ? ORB_LOAD_YES : ORB_LOAD_HELD_DEV;
    }
    if (st == ORB_SEAL_NONE) {
        /* The only no-seal pass: the first boot recorded this exact header. A
           licensed slot's seal is absent by definition, so there is no seal to
           be stale — the list entry's own crc is the binding. */
        return on_legacy_list ? ORB_LOAD_YES : ORB_LOAD_HELD_NOCHECK;
    }
    return ORB_LOAD_HELD_DAMAGED;
}

const char *orb_seal_held_reason(orb_load_rule_t r)
{
    switch (r) {
        case ORB_LOAD_HELD_DEV:     return "needs developer mode";
        case ORB_LOAD_HELD_NOCHECK: return "no recorded signature check";
        case ORB_LOAD_HELD_DAMAGED: return "damaged seal";
        case ORB_LOAD_HELD_STALE:   return "seal does not match the app";
        default:                    return "";
    }
}

bool orb_seal_held_replaceable(orb_load_rule_t r)
{
    return r == ORB_LOAD_HELD_DEV || r == ORB_LOAD_HELD_NOCHECK || r == ORB_LOAD_HELD_STALE;
}

int orb_seal_keep_held(const char *final_path, char *held, size_t cap)
{
    if (!final_path || !held || !cap) return -1;
    const int n = snprintf(held, cap, "%s" ORB_SEAL_HELD_EXT, final_path);
    if (n < 0 || (size_t)n >= cap) { held[0] = '\0'; return -1; }
    (void)unlink(held);                        /* one kept: the newest replaces it */
    return rename(final_path, held) == 0 ? 0 : -1;
}
