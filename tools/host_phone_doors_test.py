#!/usr/bin/env python3
"""host_phone_doors_test.py — the two doors v1.9.16 opened for what left the dial.

Owner, 2026-12-01: the dial's menu was pared down to what someone sets at the orb without a
phone, and nothing it dropped may be lost. Three things moved to the phone page (settings.html):
the daily check-in switch and the Pro always-connected switch (the STUDIO MODE page's rows), and
each app's permissions (the dial's per-app Permissions sub-menu). They need two orb routes:

  GET/POST /api/v1/studio            READ / SETTINGS   {"checkin":0|1,"reach":0|1}
  GET/POST /api/v1/apps/perms?id=    READ / APPS       &cap=<name>&on=0|1

Both are write doors into what the orb does on its owner's behalf, the second into access
control, so this suite is built around the hostile cases as much as the happy ones:

  1 the handlers, lifted VERBATIM out of main/net/orb_net.c (json_find, json_int, the body read,
    the refusal writer and its ERR_WHY table come with them) and compiled with gcc against stubs
    of the studio, reach, registry and broker modules: a malformed body, an empty body, a value
    out of range, a slug that is not installed, a shell or service row by slug, a cap name that is
    no permission (a free cap included), a missing or bad `on`, and a permission the app never
    declared (both ways) are each refused with the status and code the page reads, and change
    nothing; the good requests change exactly the setting they name, through the setter the dial
    used, and answer the state the page draws;
  2 the gate, compiled from main/net/orb_auth.c itself: both routes are in the class table with
    the classes above, an unsigned request is refused 401 before any handler runs, a bearer key
    (control only) reaches neither write, a signed key reaches the studio write only with the
    settings scope and the perms write only with the apps scope, and every person caller
    reaches both, the rule every neighbour route follows.
  3 the grant change lands on the LVGL task (orb_svc_set_grant's revoke reaches the ring, the lent
    press and the broker's cache, which that task owns): the handler never calls the setter, it
    posts the change with lv_async_call and waits a bound; a dial that does not take it in time
    is 503 permission_busy with nothing changed, the poll's late call then applies nothing and
    frees the slot, and a refused async call frees it too.

Run:  python3 tools/host_phone_doors_test.py [--mutations]
--mutations re-runs part 1 against edits that each break one promise above; each must fail.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
NET = os.path.join(ROOT, "main", "net", "orb_net.c")
SVC_H = os.path.join(ROOT, "main", "app", "orb_svc.h")
SVC_C = os.path.join(ROOT, "main", "app", "orb_svc.c")
REACH_H = os.path.join(ROOT, "main", "net", "orb_reach.h")

FAILS = []


def check(name, ok, detail=""):
    print(("ok    " if ok else "FAIL  ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)
    return ok


def lift(text, pattern, what):
    m = re.search(pattern, text, re.S)
    if not m:
        sys.exit("could not lift %s: did the code move? An empty lift would test nothing." % what)
    return m.group(0)


def lifts(net):
    svc_h, svc_c, reach_h = (open(p, encoding="utf-8").read() for p in (SVC_H, SVC_C, REACH_H))
    return "\n".join([
        lift(svc_h, r"typedef enum \{\n    CAP_TIME = 0,[\s\S]*?\} orb_cap_t;", "orb_cap_t"),
        lift(svc_c, r"const char \*orb_svc_cap_name\(orb_cap_t cap\)\n\{[\s\S]*?\n\}", "orb_svc_cap_name"),
        lift(reach_h, r"typedef enum \{\n    ORB_REACH_DISPLAY_OFF = 0,[\s\S]*?\} orb_reach_display_t;",
             "orb_reach_display_t"),
        lift(net, r"static const char \*json_find\(const char \*body, size_t len, const char \*key\)\n\{[\s\S]*?\n\}",
             "json_find"),
        lift(net, r"static bool json_int\(const char \*body, size_t len, const char \*key, long \*out\)\n\{[\s\S]*?\n\}",
             "json_int"),
        lift(net, r"static const struct \{ const char \*code, \*text; \} ERR_WHY\[\] = \{[\s\S]*?\n\};", "ERR_WHY"),
        lift(net, r"static const char \*err_why_code\(const char \*why\)\n\{[\s\S]*?\n\}", "err_why_code"),
        lift(net, r"static int sound_body\(httpd_req_t \*req, char \*body, size_t cap\)\n\{[\s\S]*?\n\}", "sound_body"),
        lift(net, r"static esp_err_t sound_refuse\(httpd_req_t \*req, const char \*why\)\n\{[\s\S]*?\n\}",
             "sound_refuse"),
        lift(net, r"static const char \*studio_reach_word\(orb_reach_display_t d\)\n\{[\s\S]*?"
                  r"static esp_err_t h_app_perms_post\(httpd_req_t \*req\)\n\{[\s\S]*?\n\}", "the two doors"),
    ])


STUBS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL (-1)
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_TIMEOUT 0x107
#define MALLOC_CAP_SPIRAM 0
#define ESP_LOGI(tag, ...) ((void)(tag))
#define ESP_LOGW(tag, ...) ((void)(tag))
static const char *TAG = "t";
static const char *esp_err_to_name(esp_err_t e) { (void)e; return "e"; }

/* The request: a query string and a body; the answer: a status and the bytes sent. */
typedef struct { const char *query, *body; int content_len, read_at; } httpd_req_t;
static int g_status;
static char g_sent[2048];
static esp_err_t httpd_resp_set_type(httpd_req_t *r, const char *t) { (void)r; (void)t; return ESP_OK; }
static esp_err_t httpd_resp_set_hdr(httpd_req_t *r, const char *k, const char *v)
{ (void)r; (void)k; (void)v; return ESP_OK; }
static esp_err_t httpd_resp_set_status(httpd_req_t *r, const char *s) { (void)r; g_status = atoi(s); return ESP_OK; }
static esp_err_t httpd_resp_sendstr_chunk(httpd_req_t *r, const char *b)
{ (void)r; if (b) strncat(g_sent, b, sizeof g_sent - strlen(g_sent) - 1); return ESP_OK; }
static esp_err_t httpd_resp_sendstr(httpd_req_t *r, const char *b) { return httpd_resp_sendstr_chunk(r, b); }
static int httpd_req_recv(httpd_req_t *r, char *buf, size_t n)
{
    int left = r->content_len - r->read_at;
    if (left <= 0) return 0;
    if ((int)n < left) left = (int)n;
    memcpy(buf, r->body + r->read_at, (size_t)left);
    r->read_at += left;
    return left;
}
static bool q_param(httpd_req_t *r, const char *key, char *out, size_t outsz)
{
    const char *q = r->query;
    size_t kl = strlen(key);
    while (q && *q) {
        const char *amp = strchr(q, '&');
        size_t n = amp ? (size_t)(amp - q) : strlen(q);
        if (n > kl && !strncmp(q, key, kl) && q[kl] == '=') {
            size_t vl = n - kl - 1;
            if (vl + 1 > outsz) return false;
            memcpy(out, q + kl + 1, vl); out[vl] = 0;
            return vl > 0;
        }
        q = amp ? amp + 1 : NULL;
    }
    return false;
}

/* The studio and reach modules: the two switches and what they report. */
static bool g_linked = true, g_checkin = true, g_reach = true;
static int g_checkin_sets, g_reach_sets, g_starts;
static bool orb_studio_linked(void) { return g_linked; }
static bool orb_studio_checkin_enabled(void) { return g_checkin; }
static void orb_studio_set_checkin(bool on) { g_checkin = on; g_checkin_sets++; }
static bool orb_studio_start(bool ask) { (void)ask; g_starts++; return true; }
static bool orb_reach_reachable(void) { return g_reach; }
static void orb_reach_set_reachable(bool on) { g_reach = on; g_reach_sets++; }
static int g_disp;

/* The LVGL task, as the door sees it: lv_async_call records the callback, and the mode says when
 * the poll runs it: 0 at once (an idle dial), 1 never within the wait (a busy or stuck dial; the
 * test runs it late by hand), 2 after three of the door's 20 ms waits, 3 the call is refused. */
typedef int lv_result_t;
#define LV_RESULT_OK 1
#define LV_RESULT_INVALID 0
typedef void (*lv_async_cb_t)(void *);
static int g_async_mode, g_async_calls, g_delays;
static lv_async_cb_t g_async_cb;
static void *g_async_arg;
static lv_result_t lv_async_call(lv_async_cb_t cb, void *arg)
{
    g_async_calls++;
    if (g_async_mode == 3) return LV_RESULT_INVALID;
    g_async_cb = cb; g_async_arg = arg;
    if (g_async_mode == 0) { g_async_cb = NULL; cb(arg); }
    return LV_RESULT_OK;
}
#define pdMS_TO_TICKS(ms) (ms)
static void vTaskDelay(int t)
{
    (void)t;
    if (++g_delays == 3 && g_async_mode == 2 && g_async_cb) { lv_async_cb_t cb = g_async_cb; g_async_cb = NULL; cb(g_async_arg); }
}
"""

STUBS_2 = r"""
static orb_reach_display_t orb_reach_display_state(void) { return (orb_reach_display_t)g_disp; }

/* The registry, as the door sees it: an app, a shell row, a service row and an uninstalled app. */
typedef enum { ORB_APP_KIND_APP = 0, ORB_APP_KIND_SHELL } orb_app_kind_t;
typedef struct { const char *slug; orb_app_kind_t kind; bool installed; } orb_app_t;
#define ORB_APP_SLUG_MAX 24
static orb_app_t A_CLOCK = { "clock", ORB_APP_KIND_APP, true };
static orb_app_t A_MENU  = { "menu", ORB_APP_KIND_SHELL, true };
static orb_app_t A_SOUND = { "sound", ORB_APP_KIND_APP, true };
static orb_app_t A_GONE  = { "radar", ORB_APP_KIND_APP, false };
static const orb_app_t *orb_app_find_slug(const char *s)
{
    const orb_app_t *all[] = { &A_CLOCK, &A_MENU, &A_SOUND, &A_GONE };
    for (int i = 0; i < 4; i++) if (!strcmp(all[i]->slug, s)) return all[i];
    return NULL;
}
static bool orb_app_is_menu_only(const orb_app_t *a) { return a == &A_SOUND; }

/* The broker: the clock declared power and net, holds net, was refused location this boot. */
static uint32_t g_decl = (1u << CAP_POWER) | (1u << CAP_NET), g_grants = 1u << CAP_NET,
                g_denied = 1u << CAP_LOCATION;
static int g_set_calls, g_set_cap = -1, g_set_on = -1;
static esp_err_t g_set_rc = ESP_OK;
static uint32_t orb_svc_declared(const orb_app_t *a) { return a == &A_CLOCK ? g_decl : 0; }
static uint32_t orb_svc_grants(const orb_app_t *a) { return a == &A_CLOCK ? g_grants : 0; }
static uint32_t orb_svc_denied_mask(const orb_app_t *a) { return a == &A_CLOCK ? g_denied : 0; }
static esp_err_t orb_svc_set_grant(const orb_app_t *a, orb_cap_t c, bool on)
{
    (void)a; g_set_calls++; g_set_cap = (int)c; g_set_on = on;
    if (g_set_rc == ESP_OK) g_grants = on ? (g_grants | (1u << c)) : (g_grants & ~(1u << c));
    return g_set_rc;
}
"""

MAIN = r"""
static int fails;
static void ck(const char *name, int ok)
{
    printf("%s %s\n", ok ? "ok   " : "FAIL ", name);
    if (!ok) fails++;
}
static httpd_req_t R;
static void req(const char *query, const char *body)
{
    R.query = query; R.body = body ? body : ""; R.content_len = body ? (int)strlen(body) : 0;
    R.read_at = 0; g_status = 200; g_sent[0] = 0;
}
static void reset_switches(void)
{
    g_checkin = true; g_reach = true; g_checkin_sets = g_reach_sets = g_starts = 0;
}
static void reset_broker(void)
{
    g_decl = (1u << CAP_POWER) | (1u << CAP_NET); g_grants = 1u << CAP_NET;
    g_denied = 1u << CAP_LOCATION; g_set_calls = 0; g_set_cap = g_set_on = -1; g_set_rc = ESP_OK;
}
#define UNCHANGED_SWITCHES (g_checkin && g_reach && !g_checkin_sets && !g_reach_sets && !g_starts)
#define UNCHANGED_BROKER (g_set_calls == 0 && g_grants == (1u << CAP_NET))

int main(void)
{
    /* ---- GET /api/v1/studio ---- */
    g_disp = ORB_REACH_DISPLAY_ASLEEP; reset_switches(); req("", NULL);
    h_studio_get(&R);
    ck("studio GET answers the link, the two switches and the reach state",
       g_status == 200 && !strcmp(g_sent, "{\"linked\":true,\"checkin\":1,\"reach_on\":1,\"reach\":\"asleep\"}"));
    g_disp = ORB_REACH_DISPLAY_NOCOVER; g_linked = false; req("", NULL);
    h_studio_get(&R);
    ck("studio GET names the not-covered state and an unlinked orb",
       !strcmp(g_sent, "{\"linked\":false,\"checkin\":1,\"reach_on\":1,\"reach\":\"nocover\"}"));
    g_disp = ORB_REACH_DISPLAY_NOW; g_linked = true; req("", NULL); h_studio_get(&R);
    ck("studio GET: reachable now", strstr(g_sent, "\"reach\":\"now\"") != NULL);
    g_disp = ORB_REACH_DISPLAY_OFF; req("", NULL); h_studio_get(&R);
    ck("studio GET: off", strstr(g_sent, "\"reach\":\"off\"") != NULL);
    g_disp = ORB_REACH_DISPLAY_ASLEEP;

    /* ---- POST /api/v1/studio: the good ones ---- */
    reset_switches(); req("", "{\"checkin\":0}"); h_studio_post(&R);
    ck("studio POST checkin 0 turns the daily check-in off, through the dial's setter, and nothing else",
       g_status == 200 && !g_checkin && g_checkin_sets == 1 && g_reach && !g_reach_sets && !g_starts &&
       strstr(g_sent, "\"checkin\":0") != NULL);
    reset_switches(); req("", "{\"reach\":false}"); h_studio_post(&R);
    ck("studio POST reach false turns the always-connected switch off, and nothing else",
       g_status == 200 && !g_reach && g_reach_sets == 1 && g_checkin && !g_checkin_sets &&
       strstr(g_sent, "\"reach_on\":0") != NULL);
    g_checkin = false; g_reach = false; g_checkin_sets = g_reach_sets = 0;
    req("", "{\"checkin\":1,\"reach\":1}"); h_studio_post(&R);
    ck("studio POST with both keys sets both back on",
       g_status == 200 && g_checkin && g_reach && g_checkin_sets == 1 && g_reach_sets == 1);
    ck("and the door never starts a Studio Mode session", g_starts == 0);

    /* ---- POST /api/v1/studio: the hostile ones, each refused 400 and changing nothing ---- */
    reset_switches(); req("", "{}"); h_studio_post(&R);
    ck("studio POST: a body naming neither switch is 400 no_studio_setting",
       g_status == 400 && strstr(g_sent, "\"code\":\"no_studio_setting\"") && UNCHANGED_SWITCHES);
    reset_switches(); req("", NULL); h_studio_post(&R);
    ck("studio POST: an empty body is 400 too", g_status == 400 && UNCHANGED_SWITCHES);
    reset_switches(); req("", "{\"checkin\":2}"); h_studio_post(&R);
    ck("studio POST: checkin 2 is 400 studio_switch_range",
       g_status == 400 && strstr(g_sent, "\"code\":\"studio_switch_range\"") && UNCHANGED_SWITCHES);
    reset_switches(); req("", "{\"reach\":-1,\"checkin\":0}"); h_studio_post(&R);
    ck("studio POST: one bad value refuses the whole body, the good key included",
       g_status == 400 && UNCHANGED_SWITCHES);
    reset_switches(); req("", "{\"reach\":\"on\"}"); h_studio_post(&R);
    ck("studio POST: a string where 0 or 1 belongs is 400, not read as absent",
       g_status == 400 && strstr(g_sent, "studio_switch_range") && UNCHANGED_SWITCHES);
    reset_switches(); req("", "{\"telemetry\":1}"); h_studio_post(&R);
    ck("studio POST: an unknown key alone is 400 (there is no usage-data switch)",
       g_status == 400 && UNCHANGED_SWITCHES);
    reset_switches(); req("", "{\"x\":\"reach\",\"y\":1}"); h_studio_post(&R);
    ck("studio POST: a key's name as a value is not the key", g_status == 400 && UNCHANGED_SWITCHES);
    {   static char big[200];
        memset(big, ' ', sizeof big - 1); big[0] = '{'; memcpy(big + 180, "\"reach\":0}", 10);
        reset_switches(); req("", big); h_studio_post(&R);
        ck("studio POST: a body past the door's 64 bytes is 413 and changes nothing",
           g_status == 413 && UNCHANGED_SWITCHES); }

    /* ---- GET /api/v1/apps/perms ---- */
    reset_broker(); req("id=clock", NULL); h_app_perms_get(&R);
    ck("perms GET lists the owner caps declared or reached for, in the broker's order",
       g_status == 200 && !strcmp(g_sent,
         "{\"slug\":\"clock\",\"caps\":["
         "{\"cap\":\"power\",\"declared\":true,\"allowed\":false,\"refused\":false},"
         "{\"cap\":\"net\",\"declared\":true,\"allowed\":true,\"refused\":false},"
         "{\"cap\":\"location\",\"declared\":false,\"allowed\":false,\"refused\":true}]}"));
    g_grants |= 1u << CAP_THEMES; g_denied = 0;
    req("id=clock", NULL); h_app_perms_get(&R);
    ck("perms GET: a grant on a cap never declared is not shown as allowed, nor listed",
       strstr(g_sent, "themes") == NULL && strstr(g_sent, "location") == NULL);
    g_grants |= 1u << CAP_LOCATION; g_denied = 1u << CAP_LOCATION;
    req("id=clock", NULL); h_app_perms_get(&R);
    ck("perms GET: a refused cap the store happens to grant still reads not allowed (never declared)",
       strstr(g_sent, "{\"cap\":\"location\",\"declared\":false,\"allowed\":false,\"refused\":true}") != NULL);
    g_decl |= 1u << CAP_TIME; req("id=clock", NULL); h_app_perms_get(&R);
    ck("perms GET: a free cap is never a row (it can only ever say yes)", strstr(g_sent, "\"time\"") == NULL);
    reset_broker();
    req("", NULL); h_app_perms_get(&R);
    ck("perms GET: no id is 400 id_missing", g_status == 400 && strstr(g_sent, "\"code\":\"id_missing\""));
    req("id=radar", NULL); h_app_perms_get(&R);
    ck("perms GET: an app that is not installed is 404 not_installed",
       g_status == 404 && strstr(g_sent, "\"code\":\"not_installed\""));
    req("id=nosuch", NULL); h_app_perms_get(&R);
    ck("perms GET: a slug nothing answers to is 404", g_status == 404);
    req("id=menu", NULL); h_app_perms_get(&R);
    ck("perms GET: the shell is not an app with permissions (404)", g_status == 404);
    req("id=sound", NULL); h_app_perms_get(&R);
    ck("perms GET: nor is a service row (404)", g_status == 404);

    /* ---- POST /api/v1/apps/perms: the good ones ---- */
    reset_broker(); req("id=clock&cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST revokes a declared cap through the broker's own setter, and answers the new list",
       g_status == 200 && g_set_calls == 1 && g_set_cap == CAP_NET && g_set_on == 0 &&
       !(g_grants & (1u << CAP_NET)) &&
       strstr(g_sent, "{\"cap\":\"net\",\"declared\":true,\"allowed\":false,\"refused\":false}"));
    req("id=clock&cap=power&on=1", ""); h_app_perms_post(&R);
    ck("perms POST gives a revoked declared cap back",
       g_status == 200 && g_set_cap == CAP_POWER && g_set_on == 1 && (g_grants & (1u << CAP_POWER)));

    /* ---- POST /api/v1/apps/perms: the hostile ones ---- */
    reset_broker(); req("id=clock&cap=location&on=1", ""); h_app_perms_post(&R);
    ck("perms POST: turning on a permission the app never declared is 409 not_declared",
       g_status == 409 && strstr(g_sent, "\"code\":\"not_declared\"") && UNCHANGED_BROKER);
    reset_broker(); req("id=clock&cap=themes&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: and turning it off is refused the same way, the broker never asked",
       g_status == 409 && UNCHANGED_BROKER);
    reset_broker(); req("id=clock&cap=time&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: a free cap is no permission (400 no_such_permission)",
       g_status == 400 && strstr(g_sent, "\"code\":\"no_such_permission\"") && UNCHANGED_BROKER);
    reset_broker(); req("id=clock&cap=root&on=1", ""); h_app_perms_post(&R);
    ck("perms POST: a cap name that is nothing is 400", g_status == 400 && UNCHANGED_BROKER);
    reset_broker(); req("id=clock&on=1", ""); h_app_perms_post(&R);
    ck("perms POST: no cap is 400", g_status == 400 && UNCHANGED_BROKER);
    reset_broker(); req("id=clock&cap=net", ""); h_app_perms_post(&R);
    ck("perms POST: no on is 400 on_range", g_status == 400 && strstr(g_sent, "on_range") && UNCHANGED_BROKER);
    reset_broker(); req("id=clock&cap=net&on=yes", ""); h_app_perms_post(&R);
    ck("perms POST: on=yes is 400", g_status == 400 && UNCHANGED_BROKER);
    reset_broker(); req("id=clock&cap=net&on=10", ""); h_app_perms_post(&R);
    ck("perms POST: on=10 is 400, not read as its first digit", g_status == 400 && UNCHANGED_BROKER);
    reset_broker(); req("cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: no id is 400", g_status == 400 && UNCHANGED_BROKER);
    reset_broker(); req("id=radar&cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: a slug that is not installed is 404 and writes nothing", g_status == 404 && UNCHANGED_BROKER);
    reset_broker(); req("id=menu&cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: the shell's slug is 404 and writes nothing", g_status == 404 && UNCHANGED_BROKER);
    reset_broker(); req("id=../clock&cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: a path is not a slug (404)", g_status == 404 && UNCHANGED_BROKER);
    reset_broker(); g_set_rc = ESP_FAIL; req("id=clock&cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: a refused store is 500 permission_not_saved, not a claimed toggle",
       g_status == 500 && strstr(g_sent, "permission_not_saved") && (g_grants & (1u << CAP_NET)));

    /* ---- the grant lands on the LVGL task, never on httpd's ---- */
    reset_broker(); g_async_mode = 2; g_delays = 0; g_async_calls = 0;
    req("id=clock&cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: the change is handed to the LVGL task and lands when its poll runs it",
       g_status == 200 && g_async_calls == 1 && g_set_calls == 1 && g_delays >= 3 &&
       !(g_grants & (1u << CAP_NET)));
    reset_broker(); g_async_mode = 1; g_delays = 0; g_async_calls = 0; g_async_cb = NULL;
    req("id=clock&cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: a dial that does not take it in the wait is 503 permission_busy, and nothing changed",
       g_status == 503 && strstr(g_sent, "\"code\":\"permission_busy\"") && UNCHANGED_BROKER &&
       g_async_cb != NULL && g_delays >= 75);
    req("id=clock&cap=power&on=1", ""); h_app_perms_post(&R);
    ck("perms POST: while that request is still queued, the next one is busy too",
       g_status == 503 && UNCHANGED_BROKER && g_async_calls == 1);
    { lv_async_cb_t late = g_async_cb; g_async_cb = NULL; late(g_async_arg); }
    ck("perms POST: the poll's late call applies nothing the door already said it did not",
       UNCHANGED_BROKER);
    g_async_mode = 0;
    req("id=clock&cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: and frees the slot: the next request goes through",
       g_status == 200 && g_set_calls == 1 && !(g_grants & (1u << CAP_NET)));
    reset_broker(); g_async_mode = 3;
    req("id=clock&cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: an async call LVGL refuses is 503 and frees the slot",
       g_status == 503 && UNCHANGED_BROKER);
    g_async_mode = 0;
    req("id=clock&cap=net&on=0", ""); h_app_perms_post(&R);
    ck("perms POST: after which the door works again", g_status == 200 && g_set_calls == 1);
    printf(fails ? "HARNESS FAILURES %d\n" : "HARNESS OK\n", fails);
    return fails ? 1 : 0;
}
"""


def build_and_run(net_src, tmp):
    src = os.path.join(tmp, "doors.c")
    body = lifts(net_src)
    # the second stub block needs orb_cap_t and orb_reach_display_t, which the lift defines first
    enum_end = body.index("} orb_reach_display_t;") + len("} orb_reach_display_t;")
    head, tail = body[:enum_end], body[enum_end:]
    with open(src, "w", encoding="utf-8") as f:
        f.write(STUBS + head + STUBS_2 + tail + MAIN)
    exe = os.path.join(tmp, "doors")
    p = subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Wno-unused-function", "-Werror", "-o", exe, src],
                       capture_output=True, text=True)
    if p.returncode:
        return False, "COMPILE: " + (p.stdout + p.stderr)[-2000:]
    r = subprocess.run([exe], capture_output=True, text=True, timeout=30)
    return r.returncode == 0, r.stdout


GATE = r"""
#include <stdio.h>
#include <string.h>
#include "orb_auth.h"
#include "orb_crypto.h"
static int fails;
static void ck(const char *name, int ok) { printf("%s %s\n", ok ? "ok   " : "FAIL ", name); if (!ok) fails++; }
static orb_auth_class_t cls(const char *p, int m) { return orb_auth_route_class(p, strlen(p), m); }
static int may(uint8_t kind, uint8_t type, uint8_t scopes, orb_auth_class_t c)
{
    orb_caller_t k; memset(&k, 0, sizeof k);
    k.used = 1; k.kind = kind; k.type = type; k.scopes = scopes;
    return orb_auth_may(&k, c);
}
static void rng(uint8_t *o, size_t n) { for (size_t i = 0; i < n; i++) o[i] = (uint8_t)(i * 7 + 3); }
int main(void)
{
    const orb_auth_class_t sw = cls("/api/v1/studio", ORB_AUTH_M_POST), sr = cls("/api/v1/studio", ORB_AUTH_M_GET);
    const orb_auth_class_t pw = cls("/api/v1/apps/perms", ORB_AUTH_M_POST), pr = cls("/api/v1/apps/perms", ORB_AUTH_M_GET);
    ck("POST /api/v1/studio is SETTINGS, its neighbour studio/check's class", sw == ORB_AUTH_SETTINGS &&
       cls("/api/v1/studio/check", ORB_AUTH_M_POST) == sw);
    ck("GET /api/v1/studio is READ", sr == ORB_AUTH_READ);
    ck("POST /api/v1/apps/perms is APPS, its neighbours install/uninstall/clear's class", pw == ORB_AUTH_APPS &&
       cls("/api/v1/apps/clear", ORB_AUTH_M_POST) == pw && cls("/api/v1/apps/install", ORB_AUTH_M_POST) == pw);
    ck("GET /api/v1/apps/perms is READ", pr == ORB_AUTH_READ);
    ck("a method the table does not name is NEVER", cls("/api/v1/studio", 99) == ORB_AUTH_NEVER &&
       cls("/api/v1/apps/perms/x", ORB_AUTH_M_POST) == ORB_AUTH_PAGE);
    /* the caller classes, by kind */
    ck("a person (manager, phone, sdk) may write both", may(ORB_KIND_MANAGER, 0, 0, sw) && may(ORB_KIND_MANAGER, 0, 0, pw)
       && may(ORB_KIND_PHONE, 0, 0, sw) && may(ORB_KIND_PHONE, 0, 0, pw) && may(ORB_KIND_SDK, 0, 0, pw));
    ck("a bearer key (control only) may write neither, nor read",
       !may(ORB_KIND_KEY, ORB_KEY_BEARER, 0xFF, sw) && !may(ORB_KIND_KEY, ORB_KEY_BEARER, 0xFF, pw) &&
       !may(ORB_KIND_KEY, ORB_KEY_BEARER, 0xFF, pr));
    ck("a signed key with the settings scope writes the studio switches and not the permissions",
       may(ORB_KIND_KEY, ORB_KEY_SIGNED, ORB_SCOPE_SETTINGS, sw) && !may(ORB_KIND_KEY, ORB_KEY_SIGNED, ORB_SCOPE_SETTINGS, pw));
    ck("a signed key with the apps scope writes the permissions and not the studio switches",
       may(ORB_KIND_KEY, ORB_KEY_SIGNED, ORB_SCOPE_APPS, pw) && !may(ORB_KIND_KEY, ORB_KEY_SIGNED, ORB_SCOPE_APPS, sw));
    ck("a read-only key reads both and writes neither",
       may(ORB_KIND_KEY, ORB_KEY_SIGNED, ORB_SCOPE_READ, sr) && may(ORB_KIND_KEY, ORB_KEY_SIGNED, ORB_SCOPE_READ, pr) &&
       !may(ORB_KIND_KEY, ORB_KEY_SIGNED, ORB_SCOPE_READ, sw) && !may(ORB_KIND_KEY, ORB_KEY_SIGNED, ORB_SCOPE_READ, pw));
    ck("an unknown kind may do nothing", !may(77, 0, 0xFF, sw) && !may(77, 0, 0xFF, pw));
    /* an unsigned request: the gate refuses before any handler */
    static orb_auth_t a; orb_auth_init(&a, rng);
    const char *targets[] = { "/api/v1/studio", "/api/v1/apps/perms?id=clock&cap=net&on=1" };
    const int methods[] = { ORB_AUTH_M_POST, ORB_AUTH_M_POST };
    const char *ms[] = { "POST", "POST" };
    for (int i = 0; i < 2; i++) {
        orb_auth_req_t r; memset(&r, 0, sizeof r);
        r.method = methods[i]; r.method_str = ms[i]; r.target = targets[i];
        r.host = "192.168.2.32"; r.sta_ip = "192.168.2.32"; r.ap_ip = ""; r.mdns_host = "orb";
        r.port = 80; r.now = 1767225600; r.now_ms = 1000; r.peer_ok = true; r.content_len = 12;
        orb_auth_verdict_t v; memset(&v, 0, sizeof v);
        orb_auth_check(&a, &r, &v);
        char what[96]; snprintf(what, sizeof what, "an unsigned POST %s is refused 401", targets[i]);
        ck(what, v.status == 401);
        r.caller = "0011223344556677"; r.boot = "x"; r.time = "1767225600"; r.nonce = "abcd";
        r.sig = "00";
        memset(&v, 0, sizeof v);
        orb_auth_check(&a, &r, &v);
        snprintf(what, sizeof what, "a POST %s signed by an unpaired caller is refused 401", targets[i]);
        ck(what, v.status == 401);
    }
    printf(fails ? "GATE FAILURES %d\n" : "GATE OK\n", fails);
    return fails ? 1 : 0;
}
"""


def gate(tmp):
    net = os.path.join(ROOT, "main", "net")
    app = os.path.join(ROOT, "main", "app")
    src = os.path.join(tmp, "gate.c")
    open(src, "w").write(GATE)
    exe = os.path.join(tmp, "gate")
    p = subprocess.run(["gcc", "-std=c99", "-Wall", "-Wno-unused-parameter", "-O1", "-I", net, "-I", app,
                        "-o", exe, src, os.path.join(net, "orb_auth.c"), os.path.join(net, "orb_crypto.c"),
                        os.path.join(app, "orb_json.c")], capture_output=True, text=True)
    if p.returncode:
        return False, "COMPILE: " + (p.stdout + p.stderr)[-2000:]
    r = subprocess.run([exe], capture_output=True, text=True, timeout=30)
    return r.returncode == 0, r.stdout


MUTATIONS = [
    ("a bad studio value is accepted",
     "    if ((has_ck && ck != 0 && ck != 1) || (has_rc && rc != 0 && rc != 1))\n",
     "    if (0)\n"),
    ("a malformed studio value reads as absent",
     '        return sound_refuse(req, "checkin and reach are 0 or 1");\n    if (!has_ck && !has_rc)',
     '        (void)0;\n    if (!has_ck && !has_rc)'),
    ("the studio door starts a session",
     "    if (has_ck) orb_studio_set_checkin(ck == 1);\n",
     "    if (has_ck) orb_studio_set_checkin(ck == 1);\n    (void)orb_studio_start(false);\n"),
    ("the reach key turns the check-in",
     "    if (has_rc) orb_reach_set_reachable(rc == 1);", "    if (has_rc) orb_studio_set_checkin(rc == 1);"),
    ("an undeclared permission is toggled",
     "    if (!(orb_svc_declared(a) & (1u << cap))) {", "    if (0) {"),
    ("a free cap is a permission",
     "        for (int c = CAP_POWER; c < CAP_N; c++)\n            if (!strcmp(cn,",
     "        for (int c = 0; c < CAP_N; c++)\n            if (!strcmp(cn,"),
    ("on=10 reads as on",
     "(strcmp(on, \"0\") && strcmp(on, \"1\"))", "(on[0] != '0' && on[0] != '1')"),
    ("the shell answers as an app",
     "    if (!a || a->kind != ORB_APP_KIND_APP || !a->installed || orb_app_is_menu_only(a)) {",
     "    if (!a || !a->installed || orb_app_is_menu_only(a)) {"),
    ("an uninstalled app answers",
     "    if (!a || a->kind != ORB_APP_KIND_APP || !a->installed || orb_app_is_menu_only(a)) {",
     "    if (!a || a->kind != ORB_APP_KIND_APP || orb_app_is_menu_only(a)) {"),
    ("the late poll applies a cancelled change",
     "    if (!perm_move(PERM_QUEUED, PERM_RUNNING)) {           /* the door gave up: apply nothing */",
     "    if (0) {"),
    ("a timed-out request keeps the slot",
     "    if (perm_move(PERM_QUEUED, PERM_CANCELLED)) return ESP_ERR_TIMEOUT;     /* never taken */",
     "    if (0) return ESP_ERR_TIMEOUT;"),
    ("a refused async call keeps the slot",
     "        __atomic_store_n(&s_perm.state, PERM_IDLE, __ATOMIC_SEQ_CST);\n        return ESP_ERR_TIMEOUT;",
     "        return ESP_ERR_TIMEOUT;"),
    ("a timeout answers 500 instead of 503",
     '    if (e == ESP_ERR_TIMEOUT) {\n        ESP_LOGW(TAG, "apps/perms: %s %s not taken', '    if (0) {\n        ESP_LOGW(TAG, "apps/perms: %s %s not taken'),
    ("a refused store claims the toggle",
     "    if (e != ESP_OK) {\n        ESP_LOGW(TAG, \"apps/perms:", "    if (0) {\n        ESP_LOGW(TAG, \"apps/perms:"),
    ("the list shows an undeclared grant as allowed",
     "((dcl & bit) && (g & bit)) ? \"true\" : \"false\"", "(g & bit) ? \"true\" : \"false\""),
]


def fn_body(src, sig):
    i = src.index(sig)
    return src[i:re.compile(r"\n\}").search(src, i).end()]


def pins(net):
    """The grant reaches the broker from the LVGL task's callback and nowhere else in orb_net.c."""
    post = fn_body(net, "static esp_err_t h_app_perms_post(httpd_req_t *req)\n{")
    landed = fn_body(net, "static void perm_landed(void *arg)\n{")
    handoff = fn_body(net, "static esp_err_t perm_set_on_lvgl(const orb_app_t *a, orb_cap_t cap, bool on)\n{")
    check("the door's handler does not call orb_svc_set_grant itself", "orb_svc_set_grant(" not in post)
    check("the handler hands the change over (perm_set_on_lvgl)", "perm_set_on_lvgl(" in post)
    check("the handoff posts to the LVGL task and waits a bound",
          "lv_async_call(perm_landed, NULL)" in handoff and "waited < PERM_WAIT_MS" in handoff
          and re.search(r"#define PERM_WAIT_MS\s+\d+", net) is not None)
    check("the setter runs in the LVGL callback, after it claims the request",
          "orb_svc_set_grant(s_perm.app, s_perm.cap, s_perm.on)" in landed
          and landed.index("perm_move(PERM_QUEUED, PERM_RUNNING)") < landed.index("orb_svc_set_grant("))
    check("orb_net.c calls the setter in that one place", net.count("orb_svc_set_grant(") == 1)


def main():
    net_src = open(NET, encoding="utf-8").read()
    pins(net_src)
    tmp = tempfile.mkdtemp(prefix="phonedoors.", dir=os.environ.get("TMPDIR"))
    try:
        ok, out = build_and_run(net_src, tmp)
        print(out.rstrip())
        check("the two doors, lifted and run against every case above", ok)
        ok, out = gate(tmp)
        print(out.rstrip())
        check("the gate, compiled from orb_auth.c, holds both doors to their neighbours' rule", ok)
        if "--mutations" in sys.argv:
            for name, old, new in MUTATIONS:
                if net_src.count(old) != 1:
                    check("mutation %r applies once" % name, False, "%d hits" % net_src.count(old))
                    continue
                ok, _ = build_and_run(net_src.replace(old, new, 1), tmp)
                check("mutation %r is caught" % name, not ok)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if FAILS:
        print("host_phone_doors_test: %d FAILED" % len(FAILS))
        return 1
    print("host_phone_doors_test: all checks pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
