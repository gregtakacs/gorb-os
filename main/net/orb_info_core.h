#pragma once
/**
 * orb_info_core — the INFO verb's one line (docs/specs/bf-v191-bench-fixes-firmware.md §4):
 *
 *   ORB-INFO v=1 wifi=<0|1> link=<0|1> themes=<n> apps=<n> sd=<0|1> hw=<mac> loc=1
 *
 * loc=1 (v1.9.8): this orb takes the LOC verb (orb_loc_core.h); the site's Location step shows
 * only when it is there.
 *
 * What is on this orb, so /setup can offer keep or wipe before it writes anything. The key
 * order is fixed; readers skip keys they do not know. No secret and no name: the orb's name,
 * the network, the site's origin and the token never reach this line (only facts that are
 * already public: hw is the id the claim call sends). Pure C with no IDF include, so
 * tools/host_info_test.py compiles it verbatim.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ORB_INFO_LINE_MAX 120   /* the longest line, NUL excluded (A4.1) */

/** The line into out (cap at least ORB_INFO_LINE_MAX + 1): its length, or -1 with out ""
 *  when it does not fit or mac is NULL. hw is the base MAC, lowercase with colons. */
int orb_info_line(char *out, size_t cap, bool wifi, bool link, uint32_t themes, uint32_t apps,
                  bool sd, const uint8_t mac[6]);
