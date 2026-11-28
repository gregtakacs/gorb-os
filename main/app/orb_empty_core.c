/* orb_empty_core.c — contract in orb_empty_core.h. */
#include "orb_empty_core.h"

#include <stdio.h>
#include <string.h>

#include "orb_claim_words.h"

static void put(char *out, size_t cap, const char *s)
{
    if (out && cap) snprintf(out, cap, "%s", s ? s : "");
}

orb_empty_state_t orb_empty_say(const orb_empty_in_t *in, char *title, size_t tcap,
                                char *body, size_t bcap)
{
    put(title, tcap, "");
    put(body, bcap, "");
    if (!in || in->has_apps) return ORB_EMPTY_NONE;
    if (!in->linked) {
        put(title, tcap, ORB_EMPTY_W_NOTHING_TITLE);
        if (in->site && in->site[0]) {
            if (body && bcap) snprintf(body, bcap, ORB_EMPTY_W_INSTALL, in->site);
        } else {
            put(body, bcap, ORB_EMPTY_W_INSTALL_NOSITE);
        }
        return ORB_EMPTY_INSTALL;
    }
    put(title, tcap, ORB_EMPTY_W_GETTING_TITLE);
    if (in->step_n > 0 && in->step_x > 0) {
        if (body && bcap) snprintf(body, bcap, ORB_EMPTY_W_ARRIVING_STEP, in->step_x, in->step_n);
        return ORB_EMPTY_ARRIVING;
    }
    if (in->receiving && in->receiving[0]) {
        if (body && bcap) snprintf(body, bcap, ORB_EMPTY_W_ARRIVING_RECV, in->receiving);
        return ORB_EMPTY_ARRIVING;
    }
    if (in->waited_s < ORB_EMPTY_SLOW_S) {
        put(body, bcap, in->wifi_up ? ORB_EMPTY_W_ASKING : ORB_EMPTY_W_NO_WIFI);
        return ORB_EMPTY_WAITING;
    }
    if (in->trouble && in->trouble[0]) {
        if (body && bcap) snprintf(body, bcap, ORB_EMPTY_W_TROUBLE, in->trouble);
    } else {
        put(body, bcap, in->wifi_up ? ORB_EMPTY_W_SLOW : ORB_EMPTY_W_NO_WIFI);
    }
    return ORB_EMPTY_SLOW;
}

void orb_empty_site_of(const char *origin, char *out, size_t cap)
{
    if (!out || !cap) return;
    out[0] = '\0';
    if (!origin) return;
    const char *p = strstr(origin, "://");
    p = p ? p + 3 : origin;
    size_t n = 0;
    while (p[n] && p[n] != '/' && p[n] != '?' && p[n] != '#') n++;
    if (n >= cap) n = cap - 1;
    memcpy(out, p, n);
    out[n] = '\0';
}
