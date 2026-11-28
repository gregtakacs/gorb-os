/* The INFO verb's line — contract in orb_info_core.h, design in
 * docs/specs/bf-v191-bench-fixes-firmware.md §4. Pure C: tools/host_info_test.py compiles it as is. */
#include "orb_info_core.h"

#include <stdio.h>

/* BF35 (v1.9.2 §4): the two counts come from the studio's gatherer, not a second reader, so
 * the serial line, the site and /setup cannot disagree. holds_of() (orb_studio.c) publishes
 * here after every gather; orb_info_line() overrides what its caller passed while a snapshot
 * stands, so the LAST gather wins and the line never prints a count the report would deny.
 * A themes publish of -1 means "the card would not list" and keeps the previous snapshot —
 * the same no-lie rule the body builders follow. One writer (the studio task) and a reader
 * that only paints a diagnostic line: plain stores are enough, a torn word cannot happen. */
static int      s_counted_themes = -1;     /* -1: never gathered */
static uint32_t s_counted_apps;
static bool     s_counted_apps_ok;

void orb_info_holds_counted(int themes, uint32_t apps);

void orb_info_holds_counted(int themes, uint32_t apps)
{
    if (themes >= 0) s_counted_themes = themes;
    s_counted_apps = apps;
    s_counted_apps_ok = true;
}

int orb_info_line(char *out, size_t cap, bool wifi, bool link, uint32_t themes, uint32_t apps,
                  bool sd, const uint8_t mac[6])
{
    if (!out || cap == 0) return -1;
    out[0] = '\0';
    if (!mac) return -1;
    if (s_counted_themes >= 0) themes = (uint32_t)s_counted_themes;
    if (s_counted_apps_ok)     apps = s_counted_apps;
    const int n = snprintf(out, cap,
                           "ORB-INFO v=1 wifi=%d link=%d themes=%lu apps=%lu sd=%d "
                           "hw=%02x:%02x:%02x:%02x:%02x:%02x loc=1",   /* v1.9.8: this orb takes LOC */
                           wifi ? 1 : 0, link ? 1 : 0, (unsigned long)themes, (unsigned long)apps,
                           sd ? 1 : 0, mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    if (n < 0 || (size_t)n >= cap || n > ORB_INFO_LINE_MAX) {
        out[0] = '\0';
        return -1;
    }
    return n;
}
