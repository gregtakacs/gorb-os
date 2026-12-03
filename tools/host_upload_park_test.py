#!/usr/bin/env python3
"""host_upload_park_test.py — F5 (v1.9.16c bench): the glass an update parks, driven.

Bronze, logs/20261202-232615.log 23:31:41-23:32:40: a LAN update the knob allowed showed no
progress at all. The confirm card handed the glass back to the clock, the update's park asked
for the menu under the card (a request the router then dropped), the clock's first frame set
the dial running, the park lost, and its failure path re-requested the screen it had read at
the start: the menu the card was drawn on. Settings stood on the glass for the whole 81 s.

This lifts the REAL park, progress, unpark and hold code out of main/art/orb_theme.c (from
the hold's lock to the store's own park, dying by name if it moves) and drives it against a
scripted router, scheduler, overlay, timer and jobs worker:

  1 kept-card        the park after a kept card that had the glass: no switch asked (the
                     glass is home), the update card painted with no seconds, and the
                     unpark goes back where the card stood (the clock), not to the menu
  2 bench-race       the bench's race: the card exits to the clock during the park's wait
                     and the clock sets the dial running. The park loses, and NOTHING is
                     left to replay: no request for the menu, its own home request gone
  3 landed-race      the park's own switch to home landed, then a resume set the dial
                     running: the glass goes back where it was
  4 pending-race     the resume won before the router applied the park's switch: the
                     pending switch to home is taken back
  5 failed-hold      a failure line held: painted alone on black, no seconds, the glass
                     stays parked until the timer, then goes back once
  6 reboot-takeover  a staged update's held frame is taken over by the reboot's park: no
                     new way back read, no switch asked, the stale timer ends nothing
  7 busy-worker      a timer that finds the jobs worker busy asks again in 500 ms
  8 unpark-ends-hold an explicit unpark during a hold ends it at once; the timer is spent

--mutations plants the pre-F5 lost-park path and a park that ignores the hold; both must go red.

Run:  python3 tools/host_upload_park_test.py [--root DIR] [--mutations]
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

HAR_PRE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define ESP_OK 0
typedef int esp_err_t;
#define ESP_LOGI(t, ...) do { printf("I %s: ", t); printf(__VA_ARGS__); printf("\n"); } while (0)
#define ESP_LOGW(t, ...) do { printf("W %s: ", t); printf(__VA_ARGS__); printf("\n"); } while (0)
static const char *TAG = "orb_theme";
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
#define taskENTER_CRITICAL(m) (void)(m)
#define taskEXIT_CRITICAL(m) (void)(m)
#define pdMS_TO_TICKS(ms) (ms)
static size_t h_strlcpy(char *d, const char *s, size_t n)
{
    const size_t l = strlen(s);
    if (n) { const size_t c = l < n - 1 ? l : n - 1; memcpy(d, s, c); d[c] = '\0'; }
    return l;
}
#define strlcpy h_strlcpy
#define ORB_BOOT_STAGE_MAX 47
#define ORB_BOOT_OVERLAY_NO_SECS UINT32_MAX
typedef enum { ORB_BOOT_UPLOAD_COPYING = 7 } orb_boot_word_id_t;
static const char *orb_boot_word(orb_boot_word_id_t id) { (void)id; return "copying"; }
static const char *orb_boot_fold_into(const char *src, char *dst, size_t n) { (void)dst; (void)n; return src; }

/* the glass */
typedef struct orb_app { const char *slug; } orb_app_t;
static const orb_app_t CLOCK = { "clock" }, MENU = { "menu" };
static const orb_app_t *g_cur = &MENU, *g_req, *g_shell_back = &CLOCK;
static int g_requests;
static const orb_app_t *g_last_req;
static const orb_app_t *orb_app_home(void) { return &MENU; }
static const orb_app_t *input_router_current(void) { return g_cur; }
static void input_router_request(const orb_app_t *a) { if (!a) return; g_req = a; g_last_req = a; g_requests++; }
static void input_router_unrequest(const orb_app_t *a) { if (a && g_req == a) g_req = NULL; }
static const orb_app_t *input_router_shell_back(void) { return g_shell_back; }
static bool g_running;
static void orb_sched_set_running(bool on) { g_running = on; }
static bool orb_sched_running(void) { return g_running; }
/* what happens during the park's one wait: the scenario's script */
static int g_script, g_delays;
static void vTaskDelay(int ms)
{
    (void)ms; g_delays++;
    if (g_script == 1) {            /* the router applies the pending switch */
        if (g_req) { g_cur = g_req; g_req = NULL; }
    } else if (g_script == 2) {     /* the bench: the card exits to the clock, F21 drops the request */
        g_cur = &CLOCK; g_req = NULL; g_running = true;
    } else if (g_script == 3) {     /* the park's switch lands, then a resume sets the dial running */
        if (g_req) { g_cur = g_req; g_req = NULL; }
        g_running = true;
    } else if (g_script == 4) {     /* a resume wins before the router applies the park's switch */
        g_running = true;
    }
}
/* the overlay */
static int g_backdrops, g_releases, g_frames;
static char g_stage[64];
static uint32_t g_done, g_total, g_secs;
static void orb_boot_overlay_backdrop(void) { g_backdrops++; }
static void orb_boot_overlay_release(void) { g_releases++; }
static void orb_boot_overlay(const char *st, uint32_t d, uint32_t t, uint32_t s)
{ g_frames++; snprintf(g_stage, sizeof g_stage, "%s", st); g_done = d; g_total = t; g_secs = s; }
/* the timer and the jobs worker */
typedef struct { void (*callback)(void *); const char *name; } esp_timer_create_args_t;
typedef void *esp_timer_handle_t;
static void (*g_tcb)(void *);
static int g_armed; static uint64_t g_arm_us; static int g_stops;
static esp_err_t esp_timer_create(const esp_timer_create_args_t *a, esp_timer_handle_t *h)
{ g_tcb = a->callback; *h = (void *)1; return ESP_OK; }
static esp_err_t esp_timer_start_once(esp_timer_handle_t h, uint64_t us) { (void)h; g_armed = 1; g_arm_us = us; return ESP_OK; }
static esp_err_t esp_timer_stop(esp_timer_handle_t h) { (void)h; g_armed = 0; g_stops++; return ESP_OK; }
static int g_jobs_busy, g_posts;
typedef void (*orb_job_fn)(void *);
static esp_err_t orb_jobs_post(orb_job_fn fn, void *arg, size_t n)
{ (void)n; if (g_jobs_busy) return 0x103; g_posts++; fn(arg); return ESP_OK; }
static void fire(void) { if (g_armed) { g_armed = 0; g_tcb(NULL); } }
"""

HAR_POST = r"""
static int fails;
static void ck(const char *name, bool ok)
{
    printf("%s %s\n", ok ? "PASS" : "FAIL", name);
    if (!ok) fails++;
}
static void reset(void)
{
    g_cur = &MENU; g_req = NULL; g_shell_back = &CLOCK; g_requests = 0; g_last_req = NULL;
    g_running = true; g_script = 1; g_delays = 0;
    g_backdrops = g_releases = g_frames = 0; g_stage[0] = '\0'; g_done = g_total = g_secs = 0;
    g_armed = 0; g_stops = 0; g_jobs_busy = 0; g_posts = 0;
}
int main(void)
{
    /* 1 */
    reset();
    g_running = false;                         /* the kept card: the clock is off the glass */
    const bool p1 = orb_theme_upload_park_after_card(2953216u, "Updating the firmware", true);
    ck("1 kept-card: the park lands, asks for no switch (the glass is already home)",
       p1 && g_requests == 0 && g_cur == &MENU && !g_running);
    ck("1 kept-card: the update card is painted on black, its total named, no seconds",
       g_backdrops == 1 && !strcmp(g_stage, "Updating the firmware") && g_total == 2953216u
       && g_secs == ORB_BOOT_OVERLAY_NO_SECS);
    orb_theme_upload_progress(1210000u, 2953216u);
    ck("1 kept-card: progress repaints the same stage with its bytes and no seconds",
       g_done == 1210000u && !strcmp(g_stage, "Updating the firmware") && g_secs == ORB_BOOT_OVERLAY_NO_SECS);
    orb_theme_upload_unpark();
    ck("1 kept-card: the unpark goes back where the card stood, the clock, not the menu",
       g_last_req == &CLOCK && g_requests == 1 && g_running && g_releases == 1);

    /* 2 */
    reset();
    g_cur = &MENU; g_running = false; g_script = 2;
    const bool p2 = orb_theme_upload_park(2953216u, "Updating the firmware");
    ck("2 bench-race: the park loses to the clock's resume", !p2 && g_frames == 0);
    ck("2 bench-race: nothing is left to replay: no request pending, the clock stays",
       g_req == NULL && g_cur == &CLOCK);

    /* 3 */
    reset();
    g_cur = &CLOCK; g_running = true; g_script = 3;
    const bool p3 = orb_theme_upload_park(1000u, "copying");
    ck("3 landed-race: a park whose own switch landed goes back where the glass was",
       !p3 && g_req == &CLOCK);

    /* 4 */
    reset();
    g_cur = &CLOCK; g_running = true; g_script = 4;
    const bool p4 = orb_theme_upload_park(1000u, "copying");
    ck("4 pending-race: the park's own pending switch to home is taken back",
       !p4 && g_req == NULL && g_cur == &CLOCK);

    /* 5 */
    reset();
    g_running = false;
    (void)orb_theme_upload_park_after_card(2953216u, "Updating the firmware", true);
    const int rq = g_requests, bd = g_backdrops;
    orb_theme_upload_unpark_after("Update failed", 3000);
    ck("5 failed-hold: the failure line alone, on black, no bar, no seconds",
       g_backdrops == bd + 1 && !strcmp(g_stage, "Update failed") && g_total == 0
       && g_secs == ORB_BOOT_OVERLAY_NO_SECS);
    ck("5 failed-hold: the glass stays parked for the hold (3 s armed, nothing requested)",
       g_armed && g_arm_us == 3000000u && g_requests == rq && g_releases == 0 && !g_running);
    fire();
    ck("5 failed-hold: the timer gives the glass back once, through the jobs worker",
       g_posts == 1 && g_requests == rq + 1 && g_last_req == &CLOCK && g_releases == 1 && g_running);
    fire();
    ck("5 failed-hold: and only once", g_requests == rq + 1 && g_releases == 1);

    /* 6 */
    reset();
    g_running = false;
    (void)orb_theme_upload_park_after_card(2953216u, "Updating the firmware", true);
    orb_theme_upload_progress(2953216u, 2953216u);
    const int fr = g_frames;
    orb_theme_upload_unpark_after(NULL, 10000);
    ck("6 reboot-takeover: a staged update keeps its full bar (no new frame), held 10 s",
       g_frames == fr && g_armed && g_arm_us == 10000000u && g_releases == 0);
    const int dl = g_delays, rq6 = g_requests;
    g_cur = &CLOCK;                            /* whatever the router reads now is not the way back */
    const bool p6 = orb_theme_upload_park(0, "rebooting");
    ck("6 reboot-takeover: the reboot's park takes the held glass: no wait, no switch, its stage painted",
       p6 && g_delays == dl && g_requests == rq6 && !strcmp(g_stage, "rebooting") && !g_armed);
    g_tcb(NULL);                               /* a timer that had already fired */
    ck("6 reboot-takeover: a stale hold timer ends nothing", g_releases == 0 && g_requests == rq6);
    orb_theme_upload_unpark();
    ck("6 reboot-takeover: and the way back is still the one the first park read",
       g_last_req == &CLOCK && g_releases == 1);

    /* 7 */
    reset();
    g_running = false;
    (void)orb_theme_upload_park_after_card(1000u, "Updating the firmware", true);
    orb_theme_upload_unpark_after("Update failed", 3000);
    g_jobs_busy = 1;
    fire();
    ck("7 busy-worker: a busy worker re-arms the timer for 500 ms, the glass still parked",
       g_armed && g_arm_us == 500000u && g_releases == 0);
    g_jobs_busy = 0;
    fire();
    ck("7 busy-worker: the next try gives the glass back", g_releases == 1 && g_last_req == &CLOCK);

    /* 8 */
    reset();
    g_running = false;
    (void)orb_theme_upload_park_after_card(1000u, "Updating the firmware", false);
    orb_theme_upload_unpark_after(NULL, 10000);
    orb_theme_upload_unpark();
    ck("8 unpark-ends-hold: an explicit unpark ends the hold at once (the card had not taken "
       "the glass, so it goes back to the menu)", g_releases == 1 && g_last_req == &MENU && !g_armed);
    g_tcb(NULL);
    ck("8 unpark-ends-hold: the spent timer gives nothing back twice", g_releases == 1);

    printf("%s, %d failure(s)\n", fails ? "FAILED" : "PASSED", fails);
    return fails ? 1 : 0;
}
"""

MUTANTS = [
    ("pre-F5 lost park re-requests what it read",
     "        if (home) input_router_unrequest(home);\n"
     "        if (s_upload_was && home && input_router_current() == home && s_upload_was != home)\n"
     "            input_router_request(s_upload_was);",
     "        if (s_upload_was) input_router_request(s_upload_was);"),
    ("a park that ignores a held frame",
     "    if (hold_take()) {\n        /* A held last frame",
     "    if (0) {\n        /* A held last frame"),
]


def lift(src):
    a = src.find("static const orb_app_t *s_upload_was;")
    b = src.find("static char s_upload_stage[")
    c = src.find("static portMUX_TYPE s_hold_mux")
    d = src.find("/* The store parks the glass on the menu for its own reasons")
    if min(a, b, c, d) < 0 or not (a < c < d) or not (b < c):
        sys.exit("could not lift the upload park from orb_theme.c — did the code move? "
                 "(a pre-F5 tree has no s_hold_mux: that is the finding)")
    stat = src[a:src.index("\n", a)] + "\n" + src[b:src.index("\n", b)] + "\n"
    return stat + src[c:d]


def run(src, tag):
    with tempfile.TemporaryDirectory(prefix="uppark-") as d:
        c = os.path.join(d, "t.c")
        open(c, "w").write(HAR_PRE + lift(src) + HAR_POST)
        exe = os.path.join(d, "t")
        r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-function", c, "-o", exe], capture_output=True, text=True)
        if r.returncode:
            return 99, "COMPILE FAILED (%s)\n%s" % (tag, r.stderr[-3000:])
        r = subprocess.run([exe], capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout


def main(argv):
    root = os.path.dirname(HERE)
    if "--root" in argv:
        root = os.path.abspath(argv[argv.index("--root") + 1])
    src = open(os.path.join(root, "main", "art", "orb_theme.c"), encoding="utf-8").read()
    rc, out = run(src, "battery")
    print("\n".join(l for l in out.splitlines() if l.startswith(("PASS", "FAIL", "COMPILE", "PASSED", "FAILED"))))
    bad = rc != 0 or "PASSED, 0 failure(s)" not in out
    if "--mutations" in argv:
        for name, old, new in MUTANTS:
            if src.count(old) != 1:
                print("FAIL mutant %r: anchor found %d times" % (name, src.count(old)))
                bad = True
                continue
            mrc, mout = run(src.replace(old, new), name)
            caught = mrc != 0 and "COMPILE FAILED" not in mout
            print("%s mutant %r" % ("ok   caught" if caught else "FAIL SURVIVED", name))
            bad = bad or not caught
    print("host_upload_park_test: %s" % ("FAIL" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
