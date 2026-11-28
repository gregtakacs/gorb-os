/* orb_empty_core.h — what an orb with nothing to show says (v1.9.8, owner 2026-11-28).
 *
 * After a wipe or a fresh setup an orb with no apps and no designs landed on the shell's bare
 * SETTINGS title and did nothing, linked or not. The shell's landing (menu_view) now asks this
 * core, once a tick while it is up and unarmed, what to say instead: on the way in from Orb
 * Studio (what is arriving, n of m), still waiting (and after ORB_EMPTY_SLOW_S, why: the site has
 * not answered, or the session's own reason), or, not linked, how to get an app on. An orb with
 * an app to show says nothing here (ORB_EMPTY_NONE): it lands on that app as before, and the
 * live install of the first app (orb_app_install's landing) takes the glass to it. An orb with no
 * Wi-Fi stored never reaches this: it boots into the set-up screen and its hotspot code.
 * Pure C, no IDF include: tools/host_empty_orb_test.py drives every state. */
#ifndef ORB_EMPTY_CORE_H
#define ORB_EMPTY_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ORB_EMPTY_SLOW_S 120     /* "~2 minutes": past this a wait says why, never nothing */

typedef enum {
    ORB_EMPTY_NONE = 0,          /* an app to show: the landing is the plain SETTINGS one */
    ORB_EMPTY_ARRIVING,          /* linked, something on its way: what, n of m */
    ORB_EMPTY_WAITING,           /* linked, nothing yet, under ORB_EMPTY_SLOW_S */
    ORB_EMPTY_SLOW,              /* linked, nothing for ORB_EMPTY_SLOW_S or more: why */
    ORB_EMPTY_INSTALL,           /* not linked: how to get an app on */
} orb_empty_state_t;

typedef struct {
    bool        has_apps;        /* an app (not the shell) the dial can show */
    bool        wifi_up;         /* joined to the stored network */
    bool        linked;          /* linked to an Orb Studio account */
    int         step_x, step_n;  /* orb_studio_step: the seed's or an update's x of n (0 0: none) */
    const char *receiving;       /* orb_studio_receiving's pill words, or NULL / "" */
    uint32_t    waited_s;        /* since this empty landing began */
    const char *trouble;         /* the session's or the seed's last reason, or NULL / "" */
    const char *site;            /* the site's host for "<site>/setup", or NULL / "" */
} orb_empty_in_t;

/* The state, and its title and body into the caller's buffers (always NUL-terminated, cut to
 * fit; both "" for NONE). */
orb_empty_state_t orb_empty_say(const orb_empty_in_t *in, char *title, size_t tcap,
                                char *body, size_t bcap);

/* "https://theorb.studio" -> "theorb.studio": the origin's host[:port], no scheme, no path. */
void orb_empty_site_of(const char *origin, char *out, size_t cap);

#ifdef __cplusplus
}
#endif

#endif /* ORB_EMPTY_CORE_H */
