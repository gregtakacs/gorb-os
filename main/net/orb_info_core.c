/* The INFO verb's line — contract in orb_info_core.h, design in
 * docs/specs/bf-v191-bench-fixes-firmware.md §4. Pure C: tools/host_info_test.py compiles it as is. */
#include "orb_info_core.h"

#include <stdio.h>

int orb_info_line(char *out, size_t cap, bool wifi, bool link, uint32_t themes, uint32_t apps,
                  bool sd, const uint8_t mac[6])
{
    if (!out || cap == 0) return -1;
    out[0] = '\0';
    if (!mac) return -1;
    const int n = snprintf(out, cap,
                           "ORB-INFO v=1 wifi=%d link=%d themes=%lu apps=%lu sd=%d "
                           "hw=%02x:%02x:%02x:%02x:%02x:%02x",
                           wifi ? 1 : 0, link ? 1 : 0, (unsigned long)themes, (unsigned long)apps,
                           sd ? 1 : 0, mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    if (n < 0 || (size_t)n >= cap || n > ORB_INFO_LINE_MAX) {
        out[0] = '\0';
        return -1;
    }
    return n;
}
