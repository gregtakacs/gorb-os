#pragma once
/**
 * orb_loc_core — the LOC console verb's operand (v1.9.8; orb-os-net docs/specs/setup-location-verb.md):
 *
 *   LOC <lat> <lon> <hex-zone>          answered LOC-ACK, or LOC-NAK <word>
 *
 * /setup sets the orb's first home during the USB install (owner 2026-11-28), announced by
 * ORB-INFO's loc=1. <lat> and <lon> are decimal degrees, -?\d{1,3}(\.\d{1,6})?, within +-90 and
 * +-180; <hex-zone> the browser's IANA zone in PROV's hex ("-" for none), at most 48 characters
 * of [A-Za-z0-9_+/-] once decoded. Exactly three fields, one space apart. What the verb then
 * stores is orb_home_set's, the call POST /api/v1/home makes. Pure C with no IDF include:
 * tools/host_loc_test.py compiles it as is.
 */
#include <stddef.h>
#include <stdint.h>

#define ORB_LOC_ZONE_MAX 48            /* decoded, NUL excluded */

/** NULL with lat/lon in millionths of a degree and zone filled ("" for "-"; zcap at least
 *  ORB_LOC_ZONE_MAX + 1), else the NAK's word: "bad-place" (a field missing, extra, out of
 *  grammar or range) or "bad-zone" (bad hex, too long, or a character a zone name never has). */
const char *orb_loc_parse(const char *operand, int32_t *lat_e6, int32_t *lon_e6, char *zone,
                          size_t zcap);

/** The NAK word for orb_home_set's refusal: "not-ready" for "home not ready", else "refused". */
const char *orb_loc_why_word(const char *home_why);
