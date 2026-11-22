#!/usr/bin/env python3
"""host_svc_test.py — the broker, tested on the host.

Why this file exists
--------------------
main/app/orb_svc.c is the file the whole platform rests on: it is the ONE
gate, and "no code path lets an app call below its grant" (§8, P3 pass line)
is not a property anybody can see on the dial. A denial that is not counted
is invisible to the owner; a stub wired in place of a gate passes every
app-side smoke test while shipping a broker that does not broker. So the
shipped orb_svc.c is compiled VERBATIM here against the real headers, with
only the leaves stubbed — not re-typed in Python. If the struct's field names
ever drift from the dispatch table, this suite fails to build rather than
passing against a fiction, which is the whole reason the table uses designated
initializers.

What is under test
------------------
  the gate        free caps pass unconditionally and are still counted; an
                  owner cap the app DECLARED passes with nothing ever stored
                  (D19: the install carried the consent); anything else refuses
                  with ESP_ERR_NOT_ALLOWED, counts the denial, and sets its bit
                  in the ever-refused mask the dial marks — once per cap, which
                  is what the single log line per (app, cap) is keyed off
  grants          the declared set is the CEILING: set_grant refuses a cap the
                  manifest never asked for and refuses to touch a free one, and
                  orb_svc_init masks every undeclared bit out of a stored word,
                  so a stale or hand-rolled NVS entry can only ever under-grant.
                  A word that is PRESENT is the owner's last word even when it
                  reads 0; a word that is ABSENT means never decided, which
                  means as-declared — and the persistence writes BEFORE caching,
                  so a refused NVS write cannot leave the dial showing a grant
                  the reboot undoes
  revocation      taking POWER back releases the idle_dim hold with it, because
                  a kill switch that leaves the dial awake is a label
  set_beat (D16)  may only slow from the manifest floor or stop; faster is
                  refused; an app that declared no beat gets none
  config (C9)     undeclared keys and wrong-typed keys never reach NVS at all
                  (the opens counter is the proof), ranges and the two toggle
                  words are enforced, absent reads return the manifest default
  quota (§9.4)    string bytes charge, refund on overwrite, and the second
                  -D build with a tiny quota prices the refusal path
  deferred stubs  each sits BEHIND its gate: denied ungranted (counted), and
                  NOT_SUPPORTED once granted (the body ran) — gate and stub are
                  separately observable
  status          what an app printed is what the OS pages will read

  boot stamp (F26) a death while the ladder names an app's code marks that app
                  failed at once; an OS task's panic, the owner's hand, a cleared
                  stamp and a stamp past boot_done bill nothing; a stamp arms the
                  boot guard and clearing it disarms it

Run:      python3 tools/host_svc_test.py
Mutants:  python3 tools/host_svc_test.py --mutations   (the F26 guards; each must go red)
"""

import os, re, subprocess, sys, tempfile

ROOT = (sys.argv[sys.argv.index("--root") + 1] if "--root" in sys.argv
        else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P = lambda *a: os.path.join(ROOT, "main", *a)
SVC_C = P("app", "orb_svc.c")
for p in (SVC_C, P("app", "orb_svc.h"), P("app", "orb_app.h"),
          P("app", "orb_jobs.h"), P("art", "art_bank.h")):
    if not os.path.exists(p):
        sys.exit("missing " + p + " — this suite compiles the shipped file")

STUBS = r'''
/* ---- the broker, verbatim, against stub leaves and an in-memory NVS -------- */
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "esp_err.h"
#include "esp_log.h"
#include "esp_system.h"
#include "nvs.h"
#include "orb_app.h"
#include "orb_svc.h"
#include "orb_home.h"     /* the LOCATION door's record, stubbed below */
#include "orb_places.h"   /* and the places beside it (radar-plan §2.1) */
#include "orb_theme.h"

/* The NVS store. Keys are namespace+key pairs, values u32 or string, exactly
 * the shapes orb_svc.c uses. The counters are half the suite: "an undeclared
 * key never reaches NVS" is only observable if somebody counts the opens. */
typedef struct { char ns[16], key[16]; int is_str; uint32_t u32; char s[64]; } ent;
static ent  S[256];
static int  SN;
static char OPEN_NS[16][16];
static int  OPEN_USED[16];
int g_opens, g_reads, g_writes, g_commits;
int g_fail_open, g_fail_commit;

static ent *find_ent(const char *ns, const char *k)
{
    for (int i = 0; i < SN; i++)
        if (!strcmp(S[i].ns, ns) && !strcmp(S[i].key, k)) return &S[i];
    return NULL;
}
static ent *new_ent(const char *ns, const char *k)
{
    ent *e = find_ent(ns, k);
    if (e) return e;
    if (SN >= 256) return NULL;
    e = &S[SN++];
    snprintf(e->ns, sizeof e->ns, "%s", ns);
    snprintf(e->key, sizeof e->key, "%s", k);
    return e;
}

esp_err_t nvs_open_from_partition(const char *part, const char *ns,
                                  nvs_open_mode_t m, nvs_handle_t *h)
{
    (void)part; (void)m;
    g_opens++;
    if (g_fail_open) return ESP_FAIL;
    for (int i = 0; i < 16; i++)                /* a closed handle frees its
                                                * slot — real handles do too,
                                                * and a store that leaks them
                                                * would fail the suite's 20th
                                                * open for the wrong reason */
        if (!OPEN_USED[i]) {
            snprintf(OPEN_NS[i], sizeof OPEN_NS[0], "%s", ns);
            OPEN_USED[i] = 1;
            *h = (nvs_handle_t)i;
            return ESP_OK;
        }
    return ESP_ERR_NO_MEM;
}
esp_err_t nvs_get_u32(nvs_handle_t h, const char *k, uint32_t *v)
{
    g_reads++;
    ent *e = find_ent(OPEN_NS[h], k);
    if (!e || e->is_str) return ESP_ERR_NVS_NOT_FOUND;
    *v = e->u32;
    return ESP_OK;
}
esp_err_t nvs_set_u32(nvs_handle_t h, const char *k, uint32_t v)
{
    g_writes++;
    ent *e = new_ent(OPEN_NS[h], k);
    if (!e) return ESP_ERR_NO_MEM;
    e->is_str = 0; e->u32 = v; e->s[0] = 0;
    return ESP_OK;
}
esp_err_t nvs_get_str(nvs_handle_t h, const char *k, char *buf, size_t *sz)
{
    g_reads++;
    ent *e = find_ent(OPEN_NS[h], k);
    if (!e || !e->is_str) return ESP_ERR_NVS_NOT_FOUND;
    const size_t n = strlen(e->s) + 1;
    if (!buf) { *sz = n; return ESP_OK; }        /* IDF's size-probe shape */
    if (*sz < n) { *sz = n; return ESP_ERR_INVALID_SIZE; }
    memcpy(buf, e->s, n);
    *sz = n;
    return ESP_OK;
}
esp_err_t nvs_set_str(nvs_handle_t h, const char *k, const char *v)
{
    g_writes++;
    ent *e = new_ent(OPEN_NS[h], k);
    if (!e) return ESP_ERR_NO_MEM;
    e->is_str = 1; e->u32 = 0;
    snprintf(e->s, sizeof e->s, "%s", v);
    return ESP_OK;
}
esp_err_t nvs_commit(nvs_handle_t h) { (void)h; g_commits++; return g_fail_commit ? ESP_FAIL : ESP_OK; }
void      nvs_close(nvs_handle_t h) { if (h < 16) OPEN_USED[h] = 0; }
esp_err_t nvs_erase_key(nvs_handle_t h, const char *k)
{
    ent *e = find_ent(OPEN_NS[h], k);
    if (!e) return ESP_ERR_NVS_NOT_FOUND;
    *e = S[--SN];                    /* swap-remove: the store is order-free */
    return ESP_OK;
}
esp_err_t nvs_erase_all(nvs_handle_t h)
{
    /* namespace wipe, real erase_all's act: drop every entry filed under this
       handle's namespace — swap-remove, the store is order-free */
    for (int i = 0; i < SN;)
    {
        if (!strcmp(S[i].ns, OPEN_NS[h])) S[i] = S[--SN];
        else i++;
    }
    return ESP_OK;
}
esp_err_t nvs_flash_init_partition(const char *p) { (void)p; return ESP_OK; }
const char *esp_err_to_name(esp_err_t e)
{
    static char b[24];
    snprintf(b, sizeof b, "0x%x", (unsigned)e);
    return b;
}

/* The fake registry: three entries with the manifest policy the broker reads
 * (D16 floor, declared settings, and D19's declared caps). orb_svc.c reaches
 * the table only through orb_app_index_of(), which is the whole interface this
 * stub must honour.
 *
 * The caps are what make this suite test the ruling rather than the plumbing:
 * alpha declares power|net|photos and NOT themes, so every theme call on alpha
 * is a divergence, while beta declares themes alone and must work off a board
 * that has never stored a grant word at all. gamma declares nothing — the ceiling's
 * control case. */
static orb_setting_desc_t A_SET[] = {
    { "bright", ORB_SET_INT,    0, 100, 50, ""     },
    { "mode",   ORB_SET_ENUM,   0,   3,  1, ""     },
    { "on",     ORB_SET_TOGGLE, 0,   1,  1, ""     },
    { "name",   ORB_SET_STRING, 0,   0,  0, "anon" },
    { "nick",   ORB_SET_STRING, 0,   0,  0, ""     },
    { "bio",    ORB_SET_STRING, 0,   0,  0, ""     },
};
#define DECL_A (1u << CAP_POWER | 1u << CAP_NET | 1u << CAP_PHOTOS)
#define DECL_B (1u << CAP_THEMES)
#define DECL_D (1u << CAP_SOUND)               /* D39: delta makes sound, and nothing else */
static orb_app_t TBL[4];
static orb_app_t *GHOST;              /* an app the table does not know */
static orb_app_t *SERVICE;            /* the USB Files row: settings, no face */
static void mk_tbl(void)
{
    memset(TBL, 0, sizeof TBL);
    TBL[0].slug = "alpha"; TBL[0].period_ms = 67; TBL[0].art_slot = -1;
    TBL[0].flash_slot = 2;            /* its card slot: NOT its ledger index, so a drop
                                       * keyed on the index instead is observable below */
    TBL[0].settings = A_SET; TBL[0].n_settings = 6;
    TBL[0].caps = DECL_A;
    TBL[1].slug = "beta";  TBL[1].period_ms = 0;  TBL[1].art_slot = -1;
    TBL[1].caps = DECL_B;
    TBL[2].slug = "gamma"; TBL[2].period_ms = 67; TBL[2].art_slot = 2;
    TBL[2].caps = 0;                    /* never asked for an owner cap, ever */
    TBL[3].slug = "delta"; TBL[3].period_ms = 67; TBL[3].art_slot = -1;
    TBL[3].caps = DECL_D;
    static orb_app_t ghost; memset(&ghost, 0, sizeof ghost);
    ghost.slug = "ghost"; ghost.period_ms = 67; ghost.art_slot = -1;
    GHOST = &ghost;
    /* A service row is the harder not-in-table case, and the reason this stub
     * hands out a real-looking index for it: orb_app_index_of() answers
     * ORB_APP_MENU_BASE for the menu tier, which ORB_SVC_ROWS leaves room for
     * (11 of 16), so the broker has to refuse the row by kind and not by bounds.
     * Delete orb_svc.c's is_menu_only() line and SERVICE starts borrowing
     * slot 11's grants, which is the aliasing that check below pins. */
    static orb_app_t svc; memset(&svc, 0, sizeof svc);
    svc.slug = "usb-files"; svc.period_ms = 0; svc.art_slot = -1;
    SERVICE = &svc;
}
int orb_app_index_of(const orb_app_t *a)
{
    for (int i = 0; i < 4; i++) if (&TBL[i] == a) return i;
    if (a == SERVICE) return ORB_APP_MENU_BASE;   /* in range, and not a key */
    return -1;
}
bool orb_app_is_menu_only(const orb_app_t *a) { return a == SERVICE; }
/* D19's other direction: the broker reads each slot's DECLARED caps off the
 * registry at preload, so the door it uses is part of the interface this stub
 * must honour. Rows past the fake table answer NULL, which is the case the
 * broker must survive without granting anything. */
const orb_app_t *orb_app_row(size_t i)
{
    return i < 4 ? &TBL[i] : NULL;
}
static orb_app_t *g_cur;                /* the entry on the glass, for the
                                         * boot-RUN stamp */
const orb_app_t *orb_app_current(void) { return g_cur; }

/* Leaves the broker delegates to. */
static uint8_t BANKMEM[8];
int g_layers_add_calls, g_layers_set_calls, g_layers_touch_calls,
    g_layers_del_calls, g_layers_wipe_calls;
int g_layers_add_rc = 0x101;                /* the handle the fake table hands back */
int g_layers_count_rc; uint32_t g_layers_refuses_rc;
#include "orb_layers.h"                      /* the SHIPPED boundary header — the
                                              * stubs below match its prototypes
                                              * by the compiler, not by eye */
void orb_layers_set_alloc(orb_layers_alloc_fn a, orb_layers_free_fn f)
{ (void)a; (void)f; }
int orb_layers_add(orb_layer_tab_t *t, const orb_layer_desc_t *d)
{ (void)t; (void)d; g_layers_add_calls++; return g_layers_add_rc; }
bool orb_layers_set(orb_layer_tab_t *t, int h, const orb_layer_desc_t *d)
{ (void)t; (void)h; (void)d; g_layers_set_calls++; return true; }
bool orb_layers_get(const orb_layer_tab_t *t, int h, orb_layer_desc_t *o)
{ (void)t; (void)h; (void)o; return false; }
bool orb_layers_touch(orb_layer_tab_t *t, int h)
{ (void)t; (void)h; g_layers_touch_calls++; return true; }
bool orb_layers_del(orb_layer_tab_t *t, int h)
{ (void)t; (void)h; g_layers_del_calls++; return true; }
void orb_layers_wipe(orb_layer_tab_t *t) { (void)t; g_layers_wipe_calls++; }
int orb_layers_count(const orb_layer_tab_t *t) { (void)t; return g_layers_count_rc; }
uint32_t orb_layers_refuses(const orb_layer_tab_t *t)
{ (void)t; return g_layers_refuses_rc; }
int orb_layers_jobs(const orb_layer_tab_t *t, const uint8_t *b,
                    struct gfx_paint_ctx *j, int m)
{ (void)t; (void)b; (void)j; (void)m; return 0; }
bool gfx_prim_ctx_init(struct gfx_paint_ctx *pc, const orb_prim_arg_t *a,
                       uint8_t *plane, uint32_t plane_cap, uint8_t role)
{ (void)pc; (void)a; (void)plane; (void)plane_cap; (void)role; return false; }
/* D39's engine, behind the sound entries: what the gate let through, and to whom. */
int g_snd_play, g_snd_stop, g_snd_active, g_snd_stop_owner, g_snd_stop_leased;
const void *g_snd_owner; const char *g_snd_slug; unsigned g_snd_slot, g_snd_flags, g_snd_delay;
int orb_sound_app_play(const void *o, const char *slug, uint16_t slot, uint32_t flags,
                       uint32_t delay_ms)
{ g_snd_play++; g_snd_owner = o; g_snd_slug = slug; g_snd_slot = slot;
  g_snd_flags = flags; g_snd_delay = delay_ms; return 7; }
void orb_sound_app_stop(const void *o, int h) { (void)o; (void)h; g_snd_stop++; }
bool orb_sound_app_active(const void *o, int h) { (void)o; (void)h; g_snd_active++; return true; }
void orb_sound_stop_owner(const void *o) { g_snd_stop_owner++; g_snd_owner = o; }
void orb_sound_stop_leased(const void *o) { g_snd_stop_leased++; g_snd_owner = o; }
void *heap_caps_malloc(size_t n, uint32_t f) { (void)f; return malloc(n); }
void heap_caps_free(void *p) { free(p); }
static int g_caps_fail;                    /* arm: the next SPIRAM calloc says no */
void *heap_caps_calloc(size_t n, size_t s, uint32_t f)
{ (void)f; if (g_caps_fail) { g_caps_fail = 0; return 0; } return calloc(n, s); }
int g_bank_calls;
const uint8_t *art_bank_extra_ptr(int slot)
{
    g_bank_calls++;
    return slot < 0 ? 0 : BANKMEM;
}
int g_post_calls;
esp_err_t g_post_rc;
esp_err_t orb_jobs_post(orb_job_fn fn, void *arg, size_t n)
{
    (void)fn; (void)arg; (void)n;
    g_post_calls++;
    return g_post_rc;
}

/* ---- the time leaves: everything orb_time_now reads, scripted ------------- */
int64_t g_timer_us;           /* the esp_timer half of the anchor pair  */
int64_t esp_timer_get_time(void) { return g_timer_us; }
/* Who ended last boot, per the silicon. Scripted, never the host's own: the
 * C2 verdict reads this, and a suite that took the real value would be testing
 * whatever this process happened to survive. */
int g_rst;
esp_reset_reason_t esp_reset_reason(void) { return (esp_reset_reason_t)g_rst; }
/* F26: the boot guard, counted (main.c's arms the panicking watchdog on true) */
static int g_guard_on, g_guard_off;
static void boot_guard(bool stamped) { if (stamped) g_guard_on++; else g_guard_off++; }
/* the panic record's task (orb_panic.c): NULL is "this boot did not come out of a panic" */
const char *g_panic_task;
bool orb_panic_last_task(char *out, size_t cap)
{
    if (!g_panic_task || !cap) { if (cap) out[0] = 0; return false; }
    snprintf(out, cap, "%s", g_panic_task);
    return out[0] != 0;
}
time_t  g_real;               /* the time() half — scripted, never the host RTC */
time_t time(time_t *tloc) { if (tloc) *tloc = g_real; return g_real; }
bool    g_sync;
bool    orb_net_time_synced(void) { return g_sync; }
static const char TZ_RET[] = "America/New_York";
const char *orb_net_tz_current(void) { return TZ_RET; }
int g_tzoff_calls; int32_t g_tzoff_val;
esp_err_t orb_net_tz_offset(time_t when, int32_t *off)
{
    (void)when;
    if (!off) return ESP_ERR_INVALID_ARG;
    g_tzoff_calls++;
    *off = g_tzoff_val;
    return ESP_OK;
}

/* ---- the location leaves: the home record, counted so a refusal can be seen
 * to come BEFORE the read (a gate after the copy has already leaked it) ---- */
int g_home_reads;
uint32_t orb_home_gen(void) { return 7; }
bool orb_home_get(orb_home_t *out)
{
    g_home_reads++;
    memset(out, 0, sizeof *out);
    out->set = true; out->lat_e6 = 33448400; out->lon_e6 = -112074000;
    strcpy(out->place, "Phoenix");
    return true;
}
int g_place_reads;
uint32_t orb_places_gen(void) { return 3; }
bool orb_places_get(int i, orb_place_rec_t *out)
{
    g_place_reads++;
    memset(out, 0, sizeof *out);
    if (i != 1) return false;                  /* only place 2 is set */
    out->set = true; out->lat_e6 = 38722300; out->lon_e6 = -9139300;
    strcpy(out->name, "Lisbon");
    return true;
}
int g_zone_reads;
bool orb_places_zone(int i, int64_t utc, int32_t *off_min, bool *dst, const char **iana, bool *exact)
{
    (void)utc;
    g_zone_reads++;
    if (i != 1) return false;                  /* only place 2 is set */
    if (off_min) *off_min = 60;
    if (dst) *dst = true;
    if (iana) *iana = "Europe/Lisbon";
    if (exact) *exact = true;
    return true;
}

/* ---- the power leaves: what the broker's request path must call ----------- */
int g_pwr_calls;                       /* app_request invocations */
int g_rel_calls;                       /* app_release invocations */
char g_pwr_slug[24]; uint32_t g_pwr_to; int g_pwr_hold;
char g_rel_slug[24];
esp_err_t g_pwr_rc;
esp_err_t idle_dim_app_request(const char *slug, uint32_t timeout_s, bool hold)
{
    g_pwr_calls++;
    snprintf(g_pwr_slug, sizeof g_pwr_slug, "%s", slug ? slug : "");
    g_pwr_to = timeout_s; g_pwr_hold = hold ? 1 : 0;
    return g_pwr_rc;
}
void idle_dim_app_release(const char *slug)
{
    g_rel_calls++;
    snprintf(g_rel_slug, sizeof g_rel_slug, "%s", slug ? slug : "");
}
/* orb_wake's two policy inputs (§64.6): the OS's quiet hours and the owner's display switch.
 * The decision itself is the real orb_wake.c, linked below; tools/host_wake_test.py owns it. */
bool g_quiet_now; bool g_dim_enabled = true;
bool orb_sound_quiet_now(void) { return g_quiet_now; }
bool idle_dim_enabled(void) { return g_dim_enabled; }
/* Revoking the ring cap drops that slot's record (ring-design §5); the shipped hook lives
 * in orb_ring.c's IDF glue, so the broker's revoke path reaches it as a stub here. */
int g_ring_drop_slot = -999;
void orb_ring_drop(int slot) { g_ring_drop_slot = slot; }
/* Revoking the press cap (and a fault) drops that slot's claim and queued presses (§64.13);
 * the shipped state machine lives in main/input/orb_press.c, so the broker reaches it as a stub. */
int g_press_drop_slot = -999;
void orb_press_drop(int slot) { g_press_drop_slot = slot; }
/* Revoking the photos cap drops that slot's plane pair (gal2-4, design §2); the shipped
 * viewer lives in main/gallery/orb_photos.c, so the broker reaches it as a stub. It records
 * the slot it was given, which is alpha's flash_slot — the row's stable card id, and the
 * same key the imports and the uninstall wipe use. */
int g_photos_release_slot = -999;
void orb_photos_release(int s) { g_photos_release_slot = s; }
/* §71.6: the same revoke lets the photo engine go of the app's tree */
char g_photo_forget_slug[32];
void orb_photo_forget(const char *slug) { snprintf(g_photo_forget_slug, sizeof g_photo_forget_slug, "%s", slug); }

/* ---- the theme leaves: the shipped package manager, scripted ---------------- */
int g_tscan_calls;
static char g_tscan_app[32];           /* whose themes the last scan asked for */
static orb_theme_entry_t g_te[2];
int orb_theme_scan_app(const char *app, orb_theme_entry_t *out, int cap)
{
    g_tscan_calls++;
    snprintf(g_tscan_app, sizeof g_tscan_app, "%s", app ? app : "(every app)");
    const int n = cap < 2 ? cap : 2;
    for (int i = 0; i < n; i++) out[i] = g_te[i];
    return n;
}
int orb_theme_scan(orb_theme_entry_t *out, int cap) { return orb_theme_scan_app(NULL, out, cap); }
/* Mirror of orb_theme.c's theme_id_ok() over the compound card stem
 * "<slug>-<token>-<hex12>" that 2d27e35 installed. The old double checked a bare
 * 12-hex word, which the shipped gate now refuses: a stem is a filename, not a
 * digest, and the rule that admits it is the sd-name charset plus the slug rule
 * plus a fixed-length hex tail. Kept as a copy rather than a call because this
 * suite links the package manager, not the card. */
bool orb_theme_id_ok(const char *stem)
{
    if (!stem || stem[0] == '\0' || stem[0] == '.') return false;
    size_t n = 0;
    for (const char *p = stem; *p; p++, n++) {   /* orb_sd_name_ok's charset and
                                                  * cap. ORB_THEME_HANDLE_MAX is
                                                  * ORB_SD_NAME_MAX by the assert
                                                  * in orb_theme.c, so the ceiling
                                                  * needs no extra include here. */
        if (n >= ORB_THEME_HANDLE_MAX) return false;
        const char c = *p;
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
              (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-'))
            return false;
    }
    const char *first = strchr(stem, '-'), *last = strrchr(stem, '-');
    if (first == NULL || first == stem) return false;
    const size_t sl = (size_t)(first - stem);
    if (sl > ORB_BUNDLE_SLUG_MAX) return false;
    for (const char *p = stem; p < first; p++)    /* orb_bundle_slug_rule: the
                                                   * slug is lowercase, digits,
                                                   * underscore — never a '-' */
        if (!(((*p >= 'a') && (*p <= 'z')) || ((*p >= '0') && (*p <= '9')) || *p == '_'))
            return false;
    if (n < 1 + (size_t)ORB_THEME_ID_HEX) return false;
    if (n - (size_t)ORB_THEME_ID_HEX - 1 < sl + 1) return false;
    if (stem[n - (size_t)ORB_THEME_ID_HEX - 1] != '-') return false;
    for (const char *p = stem + n - ORB_THEME_ID_HEX; p < stem + n; p++)
        if (!(((*p >= '0') && (*p <= '9')) || ((*p >= 'a') && (*p <= 'f'))))
            return false;
    const size_t tokn = (size_t)(last - first) - 1;
    if (tokn == 0) return false;
    for (const char *p = first + 1; p < last; p++)
        if (*p == '.') return false;              /* a dot belongs to the tail or
                                                   * the sd name, never the token */
    return true;
}
int g_pinst_calls; char g_pinst_id[ORB_THEME_HANDLE_MAX + 1]; esp_err_t g_pinst_rc;
esp_err_t orb_theme_post_bundle(const char *id)
{
    g_pinst_calls++;
    snprintf(g_pinst_id, sizeof g_pinst_id, "%s", id);
    return g_pinst_rc;
}

static void jobfn(void *arg) { (void)arg; }

static int g_fail;
static void ck(const char *name, int ok, const char *expr)
{
    printf("%-6s %s%s%s\n", ok ? "ok" : "FAIL", name,
           ok ? "" : "   << ", ok ? "" : expr);
    if (!ok) g_fail = 1;
}
#define CK(name, cond) ck(name, (cond), #cond)
static uint32_t u32_at(const char *ns, const char *k)
{
    ent *e = find_ent(ns, k);
    return (e && !e->is_str) ? e->u32 : 0xDEADu;
}

int main(int argc, char **argv)
{
    const int tiny = argc > 1 && !strcmp(argv[1], "tiny");
    if (!tiny && ORB_CFG_QUOTA_BYTES != 2048)
        ck("shipped quota is the chosen 2048", 0, "ORB_CFG_QUOTA_BYTES");
    mk_tbl();
    orb_app_t *A = &TBL[0], *B = &TBL[1], *G = &TBL[2];
    const orb_svc_t *S = orb_svc_table();

    /* The frozen table: every paper §4.3 entry present — the designated-
     * initializer shape makes a rename a build error; this makes an omission
     * a test failure. */
    int holes = 0;
    #define F(f) do { if (!S->f) holes++; } while (0)
    F(now); F(tz_label); F(tz_offset); F(power_request);
    F(cfg_get); F(cfg_set); F(cfg_get_str); F(cfg_set_str);
    F(http_get); F(bank); F(layer_add); F(layer_set); F(layer_touch); F(layer_del);
    F(job_post); F(set_beat);
    F(theme_count); F(theme_id); F(theme_active); F(theme_changed); F(theme_note);
    F(theme_install); F(status);
    F(sound_play); F(sound_stop); F(sound_active); F(home); F(place);
    CK("all 28 frozen entries wired (D39's three sound entries, then the location doors)", holes == 0);

    /* D39: the sound entries sit behind the owner cap SOUND, like net and themes.
     * alpha declares power|net and not sound: every sound call is refused and never
     * reaches the engine. Declared, the call goes through with the app's own row as
     * the owner and its own slug as the theme section to resolve in. */
    {
        CK("an app that did not declare sound is refused, and the engine never hears it",
           S->sound_play(A, 3, 0, 0) == -ESP_ERR_NOT_ALLOWED && g_snd_play == 0 &&
           (S->sound_stop(A, 7), g_snd_stop == 0) &&
           S->sound_active(A, 7) == false && g_snd_active == 0);
        orb_app_t *D = &TBL[3];
        const int h = S->sound_play(D, 3, ORB_SVC_SOUND_LOOP | ORB_SVC_SOUND_SECOND, 250);
        CK("declared, sound_play reaches the engine as the app, for its own section",
           h == 7 && g_snd_play == 1 && g_snd_owner == D && !strcmp(g_snd_slug, "delta") &&
           g_snd_slot == 3 && g_snd_flags == (ORB_SVC_SOUND_LOOP | ORB_SVC_SOUND_SECOND) &&
           g_snd_delay == 250);
        S->sound_stop(D, h);
        CK("stop and active reach it too", g_snd_stop == 1 && S->sound_active(D, h) && g_snd_active == 1);
        const int so = g_snd_stop_owner, sl = g_snd_stop_leased;
        const int rel0 = g_rel_calls;          /* the suspend also releases power:  */
        orb_svc_app_suspended(D);              /* the power checks below count it    */
        g_rel_calls = rel0;
        /* theme-cache-plan ruling 6: its loops stop with the glass, by its own row (C7);
         * its one-shots play to their end */
        CK("an app sent behind the dial has its loops stopped, its own and not its one-shots",
           g_snd_stop_leased == sl + 1 && g_snd_stop_owner == so && g_snd_owner == D);
    }

    /* The LOCATION door (flight-tracker-design §6.4): an app that never
     * declared the cap is refused before the record is read, and the refusal
     * is counted in its denied mask like any other owner cap. */
    {
        orb_svc_home_t h;
        g_home_reads = 0;
        CK("home: undeclared app refused, record never read",
           S->home(A, &h) == ESP_ERR_NOT_ALLOWED && S->home(G, &h) == ESP_ERR_NOT_ALLOWED &&
           g_home_reads == 0 && (orb_svc_denied_mask(A) & (1u << CAP_LOCATION)) != 0);
         CK("home: location is an owner cap, not a free one (CAP_N grew to 13 with photos)",
            !(CAP_FREE_MASK & (1u << CAP_LOCATION)) && CAP_N == 13);
        g_place_reads = 0;
        CK("place: undeclared app refused, record never read",
           S->place(A, 1, &h) == ESP_ERR_NOT_ALLOWED && S->place(G, 1, &h) == ESP_ERR_NOT_ALLOWED &&
           g_place_reads == 0);
        orb_svc_zone_t z;
        g_zone_reads = 0;
        CK("place_zone: undeclared app refused, zone never read",
           S->place_zone(A, 1, 0, &z) == ESP_ERR_NOT_ALLOWED && S->place_zone(G, 1, 0, &z) == ESP_ERR_NOT_ALLOWED &&
           g_zone_reads == 0);
    }

    /* ---- the wall clock: one scripted timeline, the compose_now rules ---- */
    time_t sec; double frac; bool synced;
    uint32_t c0 = orb_svc_calls(A);
    g_timer_us = 0; g_real = 0; g_sync = false;
    S->now(A, &sec, &frac, &synced);
    CK("first call seeds the pair and free-runs from CLOCK_EPOCH",
       sec == 1700000000 && frac == 0.0 && !synced);
    CK("free calls are counted", orb_svc_calls(A) == c0 + 1);
    g_timer_us = 3500000;                    /* +3.5 s, still untrusted */
    S->now(A, &sec, &frac, &synced);
    CK("free-running second and sweep fraction come from one pair",
       sec == 1700000003 && frac >= 0.4999 && frac <= 0.5001 && !synced);
    CK("bank: no slot means no pointer", S->bank(A) == 0 && g_bank_calls == 1);

    CK("bank: the app's own slot maps", S->bank(G) != 0);
    g_post_rc = ESP_OK;
    CK("job_post forwards", S->job_post(A, jobfn, 0, 0) == ESP_OK && g_post_calls == 1);
    g_post_rc = ESP_ERR_INVALID_STATE;
    CK("the worker's busy gate reaches the app intact",
       S->job_post(A, jobfn, 0, 0) == ESP_ERR_INVALID_STATE);
    /* warm boot: the RTC-kept epoch stands on its own — D15's trust rule */
    g_real = (time_t)1700000100;             /* sync still false */
    S->now(A, &sec, &frac, &synced);
    CK("epoch past the baseline is trusted without the SNTP flag",
       sec == (time_t)1700000100 && fabs(frac) < 1e-9 && !synced);
    /* small drift holds: re-anchoring every tick is the visible jump the
     * slack exists to prevent — base stays, so sec lands BELOW time() */
    g_real = (time_t)1700000102; g_timer_us = 4500000;   /* drift 1.0 s < 2 s */
    S->now(A, &sec, &frac, &synced);
    CK("sub-slack drift holds the anchor (no jump to real)",
       sec == (time_t)1700000101);
    /* SNTP lands with a big step: base moves, and the SAME call reports off
     * the new pair — el recomputes after the re-anchor, verbatim shipped */
    g_real = (time_t)1700005000; g_sync = true; g_timer_us = 5000000;
    S->now(A, &sec, &frac, &synced);
    CK("big trusted drift re-anchors and the read reflects it",
       sec == (time_t)1700005000 && fabs(frac) < 1e-9 && synced);
    /* power cut at the far side: time() drops to 1970, the reading must not —
     * a stale dial beats a 1970 dial, verbatim from the shipped comment */
    g_real = 0; g_sync = false; g_timer_us = 6000000;
    S->now(A, &sec, &frac, &synced);
    CK("untrusted again, free-running continues off the real anchor",
       sec == (time_t)1700005001 && !synced);
    /* the zone surface (D17): label out, offset measured, both counted */
    CK("tz_label answers with the owner's zone key",
       S->tz_label(A) == TZ_RET);
    c0 = orb_svc_calls(A);
    g_tzoff_val = -330;                      /* +5:30 west, the shape the */
    int32_t off = 12345;                     /* shipped echo table carries */
    CK("tz_offset delegates the owner's zone at the asked instant",
       S->tz_offset(A, (time_t)1700005002, &off) == ESP_OK &&
       off == -330 && g_tzoff_calls == 1);
    CK("time entries are counted, not gated", orb_svc_calls(A) > c0);

    /* ---- D19, act one: the declaration IS the grant -------------------------
     * No board has ever stored a word for alpha, and it declared power at
     * install. Under B3's rule the first call below was refused and the owner
     * was asked; under the ruling the answer was already given when the app
     * installed, so the very first gated call of a factory-fresh device has to
     * reach the leaf. A suite that scripted a stored grant here would pass
     * while the shipped broker denied every app on every new board. */
    uint32_t d0 = orb_svc_denials(A);
    CK("the effective mask of an untouched board is its declared set",
       orb_svc_grants(A) == DECL_A && orb_svc_declared(A) == DECL_A);
    CK("declared power reaches the idle_dim door with nothing stored",
       S->power_request(A, 30, false) == ESP_OK &&
       g_pwr_calls == 1 && !strcmp(g_pwr_slug, "alpha") &&
       g_pwr_to == 30 && g_pwr_hold == 0);
    CK("hold form asks for the hold", S->power_request(A, 0, true) == ESP_OK &&
       g_pwr_hold == 1);
    CK("the (0,false) pair is the withdraw, not a request",
       S->power_request(A, 0, false) == ESP_OK &&
       g_rel_calls == 1 && !strcmp(g_rel_slug, "alpha") && g_pwr_calls == 2);
    orb_svc_app_suspended(A);
    CK("leaving the glass revokes the ask through the same holder door",
       g_rel_calls == 2 && !strcmp(g_rel_slug, "alpha"));
    CK("body-not-gate: a pass adds no denial", orb_svc_denials(A) == d0);
    CK("and merely working wrote nothing to flash",
       find_ent("orb.grants", "g0") == NULL);

    /* ---- D19, act two: the declared set is also the ceiling -----------------
     * alpha never asked for themes, so a theme call is alpha reaching past its
     * own declaration. The evidence is the count and the mask, and the mask is
     * what makes the single log line per (app, cap) observable at all. */
    d0 = orb_svc_denials(A);
    CK("an undeclared cap is refused, counted and marked",
       S->theme_count(A) == -1 && g_tscan_calls == 0 &&
       orb_svc_denials(A) == d0 + 1 &&
       (orb_svc_denied_mask(A) & (1u << CAP_THEMES)) != 0);
    S->theme_count(A);
    CK("repeat counted, mark held — the once-per-cap log rule's proxy",
       orb_svc_denials(A) == d0 + 2 &&
       (orb_svc_denied_mask(A) & (1u << CAP_THEMES)) != 0);
    CK("the owner cannot grant what the manifest did not declare",
       orb_svc_set_grant(A, CAP_THEMES, true) == ESP_ERR_INVALID_ARG);
    CK("and the refusal opened no door and wrote no word",
       !(orb_svc_grants(A) & (1u << CAP_THEMES)) &&
       find_ent("orb.grants", "g0") == NULL);
    CK("themes refused on the int form too", S->theme_count(A) == -1);
    CK("granting a free cap is refused",
       orb_svc_set_grant(A, CAP_TIME, true) == ESP_ERR_INVALID_ARG);
    CK("and revoking one is, so no dial can strand an app without a clock",
       orb_svc_set_grant(A, CAP_CONFIG, false) == ESP_ERR_INVALID_ARG);

    /* ---- D19, act three: the owner's ladder only ever closes a door ---------
     * alpha declared power, so the toggle's whole job is taking it back — and
     * taking back the dim hold has to actually put the dial down, or the kill
     * switch is a label. */
    d0 = orb_svc_denials(A);
    const int rel0 = g_rel_calls;
    CK("owner revoke of a declared cap is accepted",
       orb_svc_set_grant(A, CAP_POWER, false) == ESP_OK);
    CK("the word on flash is the rest of the declared set",
       u32_at("orb.grants", "g0") == (1u << CAP_NET | 1u << CAP_PHOTOS));
    CK("revoking power released the hold with it",
       g_rel_calls == rel0 + 1 && !strcmp(g_rel_slug, "alpha"));
    /* gal2-4 (design §2): the same rule for the gallery's planes. Revoking `photos` has to
     * take the pair off the glass at that moment, keyed by the row's flash_slot — the same
     * key orb_app_wasm.c's PHOTO_GATE and slot_release drop on, and the reason the stub here
     * records its argument: alpha's flash_slot is 2 while its ledger index is 0. */
    CK("revoking the photos cap released the plane pair with the flash slot",
       orb_svc_set_grant(A, CAP_PHOTOS, false) == ESP_OK &&
       g_photos_release_slot == 2);
    CK("§71.6: and the photo engine let go of that app's tree", !strcmp(g_photo_forget_slug, "alpha"));
    g_photo_forget_slug[0] = 0;
    g_photos_release_slot = -999;
    CK("and re-granting it released nothing (a grant opens a door, it does not clear one)",
       orb_svc_set_grant(A, CAP_PHOTOS, true) == ESP_OK &&
       g_photos_release_slot == -999 && g_photo_forget_slug[0] == 0);
    CK("power refused after the revoke",
       S->power_request(A, 5, true) == ESP_ERR_NOT_ALLOWED);
    CK("leaf untouched behind the closed gate, refusal counted and marked",
       g_pwr_calls == 2 && orb_svc_denials(A) == d0 + 1 &&
       (orb_svc_denied_mask(A) & (1u << CAP_POWER)) != 0);
    g_fail_commit = 1;
    CK("refused NVS commit fails the set_grant",
       orb_svc_set_grant(A, CAP_POWER, true) == ESP_FAIL);
    CK("cache did not run ahead of flash",
       !(orb_svc_grants(A) & (1u << CAP_POWER)));
    g_fail_commit = 0;
    CK("re-grant sticks once NVS accepts",
       orb_svc_set_grant(A, CAP_POWER, true) == ESP_OK);
    CK("granted again reaches the leaf",
       S->power_request(A, 12, true) == ESP_OK && g_pwr_calls == 3);
    CK("and the effective mask never exceeded the declaration",
       orb_svc_grants(A) == DECL_A);
    /* The mask is history, not a request: a re-grant does not launder the fact
     * that the app called for power while it was closed. Nothing on the dial
     * can clear it, which is the point — the old latch had a door that let the
     * menu make the evidence go away. */
    CK("a re-grant does not erase a past refusal",
       (orb_svc_denied_mask(A) & (1u << CAP_POWER)) != 0);

    /* ---- D19, act four: absent is not zero ---------------------------------
     * The rule the whole ruling turns on. A board that never decided reads as
     * declared; a board whose owner revoked everything reads as revoked, and
     * the two are one NVS key apart. A partition wipe now costs the owner their
     * revocations and never costs an app its consent — which is what B3's
     * default-off rule got backwards. */
    CK("beta's mask is its declared set before anybody touches the dial",
       orb_svc_grants(B) == DECL_B);
    CK("and nobody ever wrote a word for beta", find_ent("orb.grants", "g1") == NULL);
    CK("revoke beta's only cap, explicitly",
       orb_svc_set_grant(B, CAP_THEMES, false) == ESP_OK &&
       orb_svc_grants(B) == 0);
    ent *g0 = find_ent("orb.grants", "g0");        /* alpha: still DECL_A */
    CK("setup: alpha's word is on flash and beta's is zero, not missing",
       g0 != NULL && g0->u32 == DECL_A &&
       find_ent("orb.grants", "g1") != NULL);
    orb_svc_init();                                  /* the reboot, verbatim */
    CK("an explicit zero survives the reboot as revoked, not as declared",
       orb_svc_grants(B) == 0);
    CK("and a stored full set survives as itself", orb_svc_grants(A) == DECL_A);
    nvs_handle_t wh;                                 /* the wipe, from the other
                                                     * side: erase beta's word
                                                     * and the declaration
                                                     * stands again, which is
                                                     * the ONLY direction a
                                                     * missing key may read */
    CK("erase opens", nvs_open_from_partition("storage", "orb.grants",
                                              NVS_READWRITE, &wh) == ESP_OK);
    CK("beta's word erases", nvs_erase_key(wh, "g1") == ESP_OK);
    nvs_close(wh);
    orb_svc_init();
    CK("a wiped word reads as declared, not as denied",
       orb_svc_grants(B) == DECL_B);

    /* ---- P4a: the uninstall wipe ------------------------------------------
     * An app is installed or it is not (§43.3): there is no enable word.
     * orb_svc_forget_row is uninstall's sweep and the fresh install's clean slate
     * — it must take the grant word, the C2 fault record and the app's own
     * settings namespace, and leave every NEIGHBOUR's words alone (the P4a
     * positional keying is what makes "leave alone" mean leave). */
    orb_svc_set_grant(B, CAP_THEMES, false);         /* beta has a revoke word again */
    ent *fc1 = new_ent("orb.fault", "c1"); fc1->is_str = 0; fc1->u32 = 2;
    ent *fx1 = new_ent("orb.fault", "x1"); fx1->is_str = 0; fx1->u32 = 1;
    ent *fs1 = new_ent("orb.app1", "theme"); fs1->is_str = 1;
    strcpy(fs1->s, "midnight");
    CK("forget: the row is wiped clean", orb_svc_forget_row(1) == ESP_OK);
    CK("forget: the grant word is gone", find_ent("orb.grants", "g1") == NULL);
    CK("forget: the fault record is gone", find_ent("orb.fault", "c1") == NULL &&
       find_ent("orb.fault", "x1") == NULL);
    CK("forget: the settings namespace is gone", find_ent("orb.app1", "theme") == NULL);
    CK("forget: the neighbour keeps its word", find_ent("orb.grants", "g0") != NULL);
    orb_svc_init();
    CK("forget: after reboot beta reads as declared", orb_svc_grants(B) == DECL_B);

    /* preload masks free bits AND undeclared bits out of a hand-rolled store:
     * gamma declared nothing, so a fat word written by an older build, a
     * restored partition or a bug in this file must open nothing. */
    ent *g2 = new_ent("orb.grants", "g2"); g2->is_str = 0;
    g2->u32 = (1u << CAP_THEMES) | (1u << CAP_NET) | (1u << CAP_TIME);
    ent *g1 = new_ent("orb.grants", "g1"); g1->is_str = 0;
    g1->u32 = (1u << CAP_THEMES) | (1u << CAP_TIME);
    orb_svc_init();
    CK("init preloads, free bits masked out", orb_svc_grants(B) == (1u << CAP_THEMES));
    CK("a stored word grants nothing an app never declared",
       orb_svc_grants(G) == 0);
    CK("an id that never came off a scan is refused on shape alone",
       S->theme_install(B, "kit3") == ESP_ERR_INVALID_ARG && g_pinst_calls == 0);

    /* ---- the D18 family on its real bodies -------------------------------- */
    /* The D18 family on its real bodies: ids are card stems, and the shipped
     * gate reads them as "<slug>-<token>-<hex12>". */
    snprintf(g_te[0].id, sizeof g_te[0].id, "%s", "kit3-main-0123456789ab");
    snprintf(g_te[0].name, sizeof g_te[0].name, "%s", "kit3");
    g_te[0].err = ESP_OK; g_te[0].active = true; g_te[0].changed = false;
    g_te[0].why[0] = '\0';
    snprintf(g_te[1].id, sizeof g_te[1].id, "%s", "broken-main-fedcba987654");
    snprintf(g_te[1].name, sizeof g_te[1].name, "%s", "broken");
    g_te[1].err = ESP_FAIL; g_te[1].active = false;
    snprintf(g_te[1].why, sizeof g_te[1].why, "%s", "bad payload crc");
    uint32_t den0 = orb_svc_denials(A);
    CK("ungranted count never reaches the card",
       S->theme_count(A) == -1 && g_tscan_calls == 0 &&
       orb_svc_denials(A) == den0 + 1);
    CK("granted count walks the card", S->theme_count(B) == 2 && g_tscan_calls == 1);
    CK("an app lists its own themes, not every app's (theme-pool P5)",
       !strcmp(g_tscan_app, "beta"));
    char tid[ORB_THEME_HANDLE_MAX + 1];
    CK("id hands back the scan's, not a path",
       S->theme_id(B, 0, tid, sizeof tid) == ESP_OK &&
       !strcmp(tid, "kit3-main-0123456789ab"));
    CK("a buffer under the handle ceiling is a refusal, not a truncate",
       S->theme_id(B, 0, tid, ORB_THEME_HANDLE_MAX) == ESP_ERR_NOT_FOUND);
    CK("row out of range is a refusal, not a clamp",
       S->theme_id(B, 2, tid, sizeof tid) == ESP_ERR_NOT_FOUND);
    CK("active flag answers from the copy",
       S->theme_active(B, 0) && !S->theme_active(B, 1));
    CK("changed flag answers from the copy",
       !S->theme_changed(B, 0) && !S->theme_changed(B, 1));
    CK("note carries the damage reason, clean rows get none",
       S->theme_note(B, 1) && !strcmp(S->theme_note(B, 1), "bad payload crc") &&
       S->theme_note(B, 0) == NULL);
    CK("a path is refused before anything else, count or no count",
       S->theme_install(B, "../../sd/etc") == ESP_ERR_INVALID_ARG && g_pinst_calls == 0);
    /* The bare digest is no longer a handle. 2d27e35 made the stem carry the
     * owning app, so a 12-hex word names nothing the card can hold. */
    CK("a bare 12-hex word is refused on shape alone",
       S->theme_install(B, "0123456789ab") == ESP_ERR_INVALID_ARG && g_pinst_calls == 0);
    CK("a well-formed id the scan never published is refused",
       S->theme_install(B, "kit3-plain-aaaaaaaaaaaa") == ESP_ERR_NOT_FOUND && g_pinst_calls == 0);
    CK("a damaged entry cannot be installed either",
       S->theme_install(B, "broken-main-fedcba987654") == ESP_ERR_NOT_FOUND && g_pinst_calls == 0);
    CK("the good scanned id reaches the D11 package manager",
       S->theme_install(B, "kit3-main-0123456789ab") == ESP_OK &&
       g_pinst_calls == 1 && !strcmp(g_pinst_id, "kit3-main-0123456789ab"));
    CK("install behind a closed gate: ungranted alpha cannot even ask",
       S->theme_install(A, "kit3-main-0123456789ab") == ESP_ERR_NOT_ALLOWED && g_pinst_calls == 1);
    /* ---- set_beat (D16): the manifest floor is the contract --------------- */
    CK("faster than the manifest refused", S->set_beat(A, 33) == ESP_ERR_INVALID_ARG);
    CK("the stored beat did not move", orb_svc_beat_ms(A) == 0);
    CK("slower accepted", S->set_beat(A, 100) == ESP_OK && orb_svc_beat_ms(A) == 100);
    CK("exactly the floor accepted", S->set_beat(A, 67) == ESP_OK && orb_svc_beat_ms(A) == 67);
    CK("stop accepted", S->set_beat(A, 0) == ESP_OK && orb_svc_beat_ms(A) == 0);
    CK("an app with no declared beat gets none",
       S->set_beat(B, 50) == ESP_ERR_NOT_SUPPORTED);

    /* ---- config (C9): the declaration IS the grant ------------------------ */
    int32_t out; char buf[40];
    int opens0 = g_opens;
    CK("undeclared key refused", S->cfg_get(A, "secret", &out) == ESP_ERR_NOT_FOUND);
    CK("wrong-typed key refused", S->cfg_get(A, "name", &out) == ESP_ERR_NOT_FOUND);
    CK("neither ever reached NVS", g_opens == opens0);
    CK("absent int reads the declared default",
       S->cfg_get(A, "bright", &out) == ESP_OK && out == 50);
    CK("out of range refused", S->cfg_set(A, "bright", 101) == ESP_ERR_INVALID_ARG);
    CK("in range stored", S->cfg_set(A, "bright", 60) == ESP_OK);
    CK("read back", S->cfg_get(A, "bright", &out) == ESP_OK && out == 60);
    CK("toggle accepts only its two words",
       S->cfg_set(A, "on", 2) == ESP_ERR_INVALID_ARG && S->cfg_set(A, "on", 0) == ESP_OK);
    CK("string default",
       S->cfg_get_str(A, "name", buf, sizeof buf) == ESP_OK && !strcmp(buf, "anon"));
    CK("string stored", S->cfg_set_str(A, "name", "greg") == ESP_OK);
    CK("string read back",
       S->cfg_get_str(A, "name", buf, sizeof buf) == ESP_OK && !strcmp(buf, "greg"));
    CK("bytes charged with the NUL", orb_svc_cfg_used(A) == 5);
    static const char Z32[33] = "01234567890123456789012345678901";
    CK("32 chars refused against the manifest's 31",
       S->cfg_set_str(A, "nick", Z32) == ESP_ERR_INVALID_SIZE);
    if (tiny) {
        /* quota 24: name(9) + nick(9) = 18; a third 9-byte value crosses.
         * Then the refund: shrinking nick must make the room come back. */
        CK("fill to the ceiling",
           S->cfg_set_str(A, "name", "abcdefgh") == ESP_OK &&
           S->cfg_set_str(A, "nick", "abcdefgh") == ESP_OK);
        CK("past the ceiling refused",
           S->cfg_set_str(A, "bio", "abcdefgh") == ESP_ERR_INVALID_SIZE);
        CK("shrink refunds", S->cfg_set_str(A, "nick", "ab") == ESP_OK &&
           orb_svc_cfg_used(A) == 12);
        CK("the room it made is really there",
           S->cfg_set_str(A, "bio", "abcdefgh") == ESP_OK &&
           orb_svc_cfg_used(A) == 21);
    }

    /* ---- C2: the fault rule — two strikes, persisted, clearable ---------- */
    CK("RUN with any boot flag bills", orb_svc_reset_verdict(0x52554E21u, 1u) == 1 &&
       orb_svc_reset_verdict(0x52554E21u, 0u) == 1);
    CK("ARM unbooted bills; ARM booted does not",
       orb_svc_reset_verdict(0x41524D21u, 0u) == 1 &&
       orb_svc_reset_verdict(0x41524D21u, 1u) == 0);
    CK("cold-boot garbage and the disarmed word bill nobody",
       orb_svc_reset_verdict(0xDEADBEEFu, 7u) == 0 && orb_svc_reset_verdict(0u, 0u) == 0);
    orb_svc_note_fault(B, "unexpected reset");
    CK("first fault counts, does not fail",
       orb_svc_fault_count(B) == 1 && !orb_svc_faulted(B));
    orb_svc_note_fault(B, "unexpected reset");
    CK("second consecutive fault marks failed with a reason",
       orb_svc_faulted(B) && orb_svc_fault_count(B) == 2 &&
       orb_svc_fault_reason(B)[0] != '\0');
    {
        ent *x1 = find_ent("orb.fault", "x1");
        ent *c1 = find_ent("orb.fault", "c1");
        CK("both words persisted, not just the RAM claim",
           x1 && !x1->is_str && x1->u32 == 1 && c1 && !c1->is_str && c1->u32 == 2);
    }
    CK("clear_faults lifts the ban (P4 reinstall door)",
       orb_svc_clear_faults(B) == ESP_OK && !orb_svc_faulted(B) &&
       orb_svc_fault_count(B) == 0);
    {
        ent *x1 = find_ent("orb.fault", "x1");
        CK("and the NVS words follow the RAM back down",
           x1 && !x1->is_str && x1->u32 == 0);
    }

    /* C2's other half, and the half the record alone cannot supply: the chip
     * says who ended the boot. The bench pulses RTS on every esptool run and
     * every serial capture, so an owner-side reason must never bill — and a
     * panic must always. Names the rule by id, so an IDF rename is a compile
     * error on this vector, not a panic that quietly stops being billable. */
    {
        /* id order: UNKNOWN POWERON EXT SW PANIC INT_WDT TASK_WDT WDT
           DEEPSLEEP BROWNOUT SDIO USB JTAG EFUSE PWR_GLITCH CPU_LOCKUP */
        static const char *want = "0001111100000001";
        int bad = 0;
        for (int i = 0; i <= (int)ESP_RST_CPU_LOCKUP; i++)
            if ((orb_reset_blames_code(i) ? 1 : 0) != (want[i] - '0')) bad++;
        CK("all sixteen reset causes classified by the rule, id by id",
           (int)ESP_RST_CPU_LOCKUP + 1 == 16 && bad == 0);
    }
    CK("the crash causes bill the app",
       orb_reset_blames_code(ESP_RST_PANIC) && orb_reset_blames_code(ESP_RST_SW) &&
       orb_reset_blames_code(ESP_RST_INT_WDT) && orb_reset_blames_code(ESP_RST_TASK_WDT) &&
       orb_reset_blames_code(ESP_RST_WDT) && orb_reset_blames_code(ESP_RST_CPU_LOCKUP));
    CK("the owner's hand and the supply bill nobody — the esptool RTS pulse lives here",
       !orb_reset_blames_code(ESP_RST_UNKNOWN) && !orb_reset_blames_code(ESP_RST_POWERON) &&
       !orb_reset_blames_code(ESP_RST_EXT) && !orb_reset_blames_code(ESP_RST_USB) &&
       !orb_reset_blames_code(ESP_RST_JTAG) && !orb_reset_blames_code(ESP_RST_SDIO) &&
       !orb_reset_blames_code(ESP_RST_DEEPSLEEP) && !orb_reset_blames_code(ESP_RST_BROWNOUT) &&
       !orb_reset_blames_code(ESP_RST_PWR_GLITCH) && !orb_reset_blames_code(ESP_RST_EFUSE));
    /* 2026-11-20: a panic in an OS task (orbserial, at boot) billed the clock twice and
     * quarantined it. Only the task app code runs on implicates the app. */
    CK("a panic on the LVGL task (where app code runs) is the app's to answer for",
       orb_panic_task_is_app("lvgl"));
    CK("a panic in an OS task is not an app's: orbserial, wifi, httpd, gaphoto, none",
       !orb_panic_task_is_app("orbserial") && !orb_panic_task_is_app("wifi") &&
       !orb_panic_task_is_app("httpd") && !orb_panic_task_is_app("gaphoto") &&
       !orb_panic_task_is_app("") && !orb_panic_task_is_app(NULL) &&
       !orb_panic_task_is_app("lvgl2"));
    {   /* the whole verdict, end to end: beta on the glass, the boot ends in a panic */
        extern const char *g_panic_task;
        orb_svc_clear_faults(B);
        orb_svc_init();                                   /* arms the record */
        orb_svc_boot_done();
        orb_svc_current_note(B);                          /* beta is the face */
        g_rst = ESP_RST_PANIC; g_panic_task = "orbserial";
        orb_svc_init();                                   /* the boot after the panic */
        CK("a panic in orbserial with beta on the glass bills beta nothing",
           orb_svc_fault_count(B) == 0 && !orb_svc_faulted(B));
        orb_svc_boot_done();
        orb_svc_current_note(B);
        g_rst = ESP_RST_PANIC; g_panic_task = "lvgl";
        orb_svc_init();
        CK("a panic on the LVGL task with beta on the glass bills beta",
           orb_svc_fault_count(B) == 1);
        orb_svc_boot_done();
        orb_svc_current_note(B);
        g_rst = ESP_RST_PANIC; g_panic_task = NULL;
        orb_svc_init();
        CK("a panic with no record of its task still bills, as before",
           orb_svc_fault_count(B) == 2 && orb_svc_faulted(B));
        g_rst = 0; g_panic_task = NULL;
        orb_svc_clear_faults(B);
        orb_svc_init();
    }
    {   /* F26: the ladder's boot stamp. Bronze hung in the code rung loading the clock, and
         * every boot after it did the same: nothing was on the glass, so nothing was billed.
         * A death while the ladder names an app's code is that app's, at once. */
        extern const char *g_panic_task;
        orb_svc_clear_faults(A); orb_svc_clear_faults(B);
        g_rst = 0; g_panic_task = NULL;
        orb_svc_init();                                   /* arms the record */
        orb_svc_boot_stamp(B);                            /* the rung is loading beta */
        g_rst = ESP_RST_TASK_WDT;                         /* the boot guard's panic */
        orb_svc_init();
        CK("F26: a boot that dies while the ladder loads beta marks beta failed at once",
           orb_svc_faulted(B) && orb_svc_fault_count(B) >= 2 &&
           !strcmp(orb_svc_fault_reason(B), "its code stopped the orb booting"));
        {
            ent *x1 = find_ent("orb.fault", "x1");
            ent *r1 = find_ent("orb.fault", "r1");
            CK("F26: and the mark is in NVS, so the boot after it skips the app too",
               x1 && x1->u32 == 1 && r1 && !strcmp(r1->s, "its code stopped the orb booting"));
        }
        orb_svc_note_owner_reset(1);
        CK("F26: an owner's reset later does not lift it: only a reinstall does",
           orb_svc_faulted(B));
        orb_svc_clear_faults(B);
        g_rst = 0; orb_svc_init();
        orb_svc_boot_stamp(B);
        g_rst = ESP_RST_PANIC; g_panic_task = "main";
        orb_svc_init();
        CK("F26: a panic on the ladder's own task while beta is stamped is beta's",
           orb_svc_faulted(B));
        orb_svc_clear_faults(B);
        g_rst = 0; g_panic_task = NULL; orb_svc_init();
        orb_svc_boot_stamp(B);
        g_rst = ESP_RST_PANIC; g_panic_task = "orbserial";
        orb_svc_init();
        CK("F26: an OS task's panic during the ladder bills the stamped app nothing",
           orb_svc_fault_count(B) == 0 && !orb_svc_faulted(B));
        g_rst = 0; g_panic_task = NULL; orb_svc_init();
        orb_svc_boot_stamp(B);
        g_rst = ESP_RST_POWERON;
        orb_svc_init();
        CK("F26: the owner's hand during the ladder bills nothing, as ever",
           orb_svc_fault_count(B) == 0 && !orb_svc_faulted(B));
        g_rst = 0; orb_svc_init();
        orb_svc_boot_stamp(B);
        orb_svc_boot_stamp(NULL);                         /* beta's load is done */
        g_rst = ESP_RST_TASK_WDT;
        orb_svc_init();
        CK("F26: a death after the stamp was cleared bills nobody",
           orb_svc_fault_count(B) == 0 && !orb_svc_faulted(B));
        g_rst = 0; orb_svc_init();
        orb_svc_boot_done();
        orb_svc_current_note(A);                          /* alpha is the face */
        orb_svc_boot_stamp(B);                            /* inert past boot_done */
        g_rst = ESP_RST_PANIC; g_panic_task = "lvgl";
        orb_svc_init();
        CK("F26: past boot_done the stamp is inert: the face on the glass pays, as before",
           orb_svc_fault_count(B) == 0 && orb_svc_fault_count(A) == 1);
        orb_svc_clear_faults(A);
        g_rst = 0; g_panic_task = NULL; orb_svc_init();
        g_guard_on = g_guard_off = 0;
        orb_svc_boot_watch(boot_guard);
        orb_svc_boot_stamp(B);
        CK("F26: a stamp that names an app arms the boot guard",
           g_guard_on == 1 && g_guard_off == 0);
        orb_svc_boot_stamp(NULL);
        CK("F26: and clearing it disarms the guard: OS work between apps keeps the plain watchdog",
           g_guard_on == 1 && g_guard_off == 1);
        orb_svc_boot_watch(NULL);
        orb_svc_boot_stamp(B); orb_svc_boot_stamp(NULL);
        CK("F26: no guard is told anything once the ladder stops watching",
           g_guard_on == 1 && g_guard_off == 1);
        orb_svc_init();
    }
    orb_svc_note_fault(B, "unexpected reset");
    orb_svc_note_fault(B, "unexpected reset");
    CK("setup: failed on the reset cause alone", orb_svc_faulted(B) &&
       orb_svc_fault_count(B) == 2);
    orb_svc_note_owner_reset(1);                        /* B is registry slot 1 */
    CK("the owner's reset breaks the chain and heals a reset-only mark",
       !orb_svc_faulted(B) && orb_svc_fault_count(B) == 0);
    {
        ent *c1 = find_ent("orb.fault", "c1");
        ent *x1 = find_ent("orb.fault", "x1");
        CK("the NVS words go with it, so the next boot does not resume the count",
           c1 && c1->u32 == 0 && x1 && x1->u32 == 0);
    }
    orb_svc_note_fault(B, "worker: tick timeout");
    orb_svc_note_fault(B, "worker: tick timeout");
    orb_svc_note_owner_reset(1);
    CK("a reboot does not un-crash an app: a recorded reason keeps its ban",
       orb_svc_faulted(B) && orb_svc_fault_reason(B)[0] != '\0');
    CK("it does break the chain, which is what consecutive means",
       orb_svc_fault_count(B) == 0);
    orb_svc_clear_faults(B);
    {
        uint32_t before = orb_svc_fault_count(A);
        orb_svc_note_owner_reset(-1);
        orb_svc_note_owner_reset(-999);
        orb_svc_note_owner_reset(4095);      /* past any table the broker ships */
        CK("a slot outside the table touches nothing",
           orb_svc_fault_count(A) == before && find_ent("orb.fault", "c-1") == NULL &&
           find_ent("orb.fault", "c4095") == NULL);
    }

    /* ---- status / ghost ---------------------------------------------------- */
    S->status(A, "beat %d", 7);
    CK("status line stored for the OS page", !strcmp(orb_svc_last_status(A), "beat 7"));
    S->status(A, "he\"said\"no\\path");
    CK("the status echo carries no quote or backslash into the device's JSON",
       !strstr(orb_svc_last_status(A), "\"") &&
       !strchr(orb_svc_last_status(A), '\\') &&
       orb_svc_last_status(A)[0] == 'h');
    opens0 = g_opens;
    CK("an app outside the table gets nothing, even a free cap",
       S->power_request(GHOST, 1, true) == ESP_ERR_NOT_ALLOWED);
    CK("and its cfg never reaches NVS",
       S->cfg_set(GHOST, "bright", 5) == ESP_ERR_NOT_ALLOWED && g_opens == opens0);
    /* The service tier (orb_app.h): an OS feature row is not an app, so it gets no
     * cap even though its index lands inside the broker's own table. */
    CK("a service row is refused by kind, not by bounds",
       S->power_request(SERVICE, 1, true) == ESP_ERR_NOT_ALLOWED &&
       orb_svc_grants(SERVICE) == 0);
    CK("and refusing it leaves the slot it aliases alone",
       orb_svc_grants(A) == DECL_A && S->cfg_set(SERVICE, "bright", 5) == ESP_ERR_NOT_ALLOWED);
    /* P5.5: the layer entries pass the free gate for any REGISTERED app and
     * the table never hears from one that is not. The denial here is the
     * not-in-registry shape, and the pass is the call counter moving. */
    {
        int c0 = g_layers_add_calls;
        uint32_t d0 = orb_svc_denials(G);
        orb_layer_desc_t d; memset(&d, 0, sizeof d);
        CK("layer_add for an unregistered app refuses before the table",
           S->layer_add(GHOST, &d) == (int)ESP_ERR_NOT_ALLOWED
           && g_layers_add_calls == c0);
        g_layers_add_rc = 0x1234;
        CK("layer_add granted (free cap, counted) mints the table's handle",
           S->layer_add(G, &d) == 0x1234 && g_layers_add_calls == c0 + 1);
        CK("the pass added no denial", orb_svc_denials(G) == d0);
        c0 = g_layers_set_calls;
        S->layer_set(GHOST, 0x1234, &d);
        S->layer_set(G, 0x1234, &d);
        CK("layer_set gated the same way", g_layers_set_calls == c0 + 1);
        c0 = g_layers_touch_calls;
        S->layer_touch(GHOST, 0x1234, 0);
        S->layer_touch(G, 0x1234, 0);
        CK("layer_touch gated the same way", g_layers_touch_calls == c0 + 1);
        c0 = g_layers_del_calls;
        S->layer_del(GHOST, 0x1234);
        S->layer_del(G, 0x1234);
        CK("layer_del gated the same way", g_layers_del_calls == c0 + 1);
        g_layers_count_rc = 3; g_layers_refuses_rc = 7;
        CK("the ledger pair reads the table, not the gate",
           orb_svc_layers_live(G) == 3 && orb_svc_layers_refused(G) == 7);
        c0 = g_layers_wipe_calls;
        orb_svc_app_suspended(G);
        CK("suspend wipes the layers with the power ask", g_layers_wipe_calls == c0 + 1);
        CK("the owner has no door to close a free cap's rows",
           orb_svc_set_grant(G, CAP_UI, false) == ESP_ERR_INVALID_ARG
           && g_layers_wipe_calls == c0 + 1);
        c0 = g_layers_set_calls;
        S->layer_set(G, 0x1234, &d);
        CK("suspend kept the table: generations survive, the set still reaches it",
           g_layers_set_calls == c0 + 1);
        int w1 = g_layers_wipe_calls;
        CK("forgetting the row wipes too",
           orb_svc_forget_row(2) == ESP_OK && g_layers_wipe_calls == w1 + 1);
        /* The fix the board forced: the table is PSRAM, lazy at add, freed at
         * forget. These are the paths that do not exist when it is embedded,
         * and they are the reason the embedding died — an add that cannot pay
         * must refuse a layer, never a config server. */
        g_layers_refuses_rc = 0;
        uint32_t r0 = orb_svc_layers_refused(G);
        int s0 = g_layers_set_calls, t0 = g_layers_touch_calls, dl0 = g_layers_del_calls;
        S->layer_set(G, 0x1234, &d); S->layer_touch(G, 0x1234, 0); S->layer_del(G, 0x1234);
        CK("after forget the table is gone: set/touch/del refuse above it, counted",
           g_layers_set_calls == s0 && g_layers_touch_calls == t0
           && g_layers_del_calls == dl0 && orb_svc_layers_refused(G) == r0 + 3
           && orb_svc_layers_live(G) == 0);
        g_caps_fail = 1;
        int a0 = g_layers_add_calls;
        CK("PSRAM out at add: the entry refuses, counted, and the table never hears",
           S->layer_add(G, &d) == -1 && g_layers_add_calls == a0
           && orb_svc_layers_refused(G) == r0 + 4 && orb_svc_layers_live(G) == 0);
        g_layers_add_rc = 0x202;
        CK("the same add succeeds once the pool says yes",
           S->layer_add(G, &d) == 0x202 && g_layers_add_calls == a0 + 1
           && orb_svc_layers_refused(G) == r0 + 4
           && orb_svc_layers_live(G) == g_layers_count_rc);
    }

    /* Both markers: ALL PASS is this suite's own line, RESULT: pass is the token every
     * sibling host suite (host_ring_test.py, host_press_test.py) and the alerts-2 gate ends
     * on, so the svc suite reports the same way they do. */
    printf("%s\n", g_fail ? "SOME FAILED" : "ALL PASS");
    printf("%s\n", g_fail ? "SOME FAILED" : "RESULT: pass");


    return g_fail ? 1 : 0;
}
'''

HDRS = {
    "esp_err.h": "#pragma once\ntypedef int esp_err_t;\n"
                 "#define ESP_OK 0\n#define ESP_FAIL -1\n"
                 "#define ESP_ERR_NO_MEM 0x101\n"
                 "#define ESP_ERR_INVALID_ARG 0x102\n"
                 "#define ESP_ERR_INVALID_SIZE 0x103\n"
                 "#define ESP_ERR_INVALID_STATE 0x104\n"
                 "#define ESP_ERR_NOT_FOUND 0x106\n"
                 "#define ESP_ERR_NOT_SUPPORTED 0x107\n"
                 "#define ESP_ERR_NOT_ALLOWED 0x108\n"
                 "const char *esp_err_to_name(esp_err_t);\n",
    "esp_log.h": "#pragma once\n#define ESP_LOGI(t,...)\n#define ESP_LOGE(t,...)\n"
                 "#define ESP_LOGW(t,...)\n#define ESP_LOGD(t,...)\n",
    "esp_heap_caps.h": "#pragma once\n#include <stddef.h>\n#include <stdint.h>\n"
             "#define MALLOC_CAP_SPIRAM (1u << 11)\n"
             "#define MALLOC_CAP_8BIT   (1u << 2)\n"
             "void *heap_caps_malloc(size_t, uint32_t);\n"
             "void *heap_caps_calloc(size_t, size_t, uint32_t);\n"
             "void heap_caps_free(void *);\n",
    "esp_timer.h": "#pragma once\n#include <stdint.h>\n"
                   "int64_t esp_timer_get_time(void);\n",
    # The theme list copy sits in PSRAM on the device; on the host it is plain .bss.
    "esp_attr.h": "#pragma once\n#define EXT_RAM_BSS_ATTR\n",
    # Copied verbatim from IDF 5.4's esp_system.h, order included: the shipped
    # classifier switches on these enumerators, so a drift here or a rename in
    # IDF lands on the table vectors below rather than silently unbilling a panic.
    "esp_system.h": "#pragma once\ntypedef enum {\n"
                    "    ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW,\n"
                    "    ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT,\n"
                    "    ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO, ESP_RST_USB,\n"
                    "    ESP_RST_JTAG, ESP_RST_EFUSE, ESP_RST_PWR_GLITCH, ESP_RST_CPU_LOCKUP,\n"
                    "} esp_reset_reason_t;\n"
                    "esp_reset_reason_t esp_reset_reason(void);\n",
    "esp_partition.h": "#pragma once\n#include <stddef.h>\n#include <stdint.h>\n"
                       "typedef struct esp_partition esp_partition_t;\n",
    "orb_panic.h": "#pragma once\n#include <stdbool.h>\n#include <stddef.h>\n"
                   "bool orb_panic_last_task(char *out, size_t cap);\n",
    "nvs_flash.h": "#pragma once\n#include \"esp_err.h\"\n"
                   "esp_err_t nvs_flash_init_partition(const char *);\n",
    "nvs.h": "#pragma once\n#include <stddef.h>\n#include <stdint.h>\n"
             "#include \"esp_err.h\"\n"
             "typedef uintptr_t nvs_handle_t;\n"
             "typedef enum { NVS_READONLY, NVS_READWRITE } nvs_open_mode_t;\n"
             "#define ESP_ERR_NVS_NOT_FOUND 0x1102\n"
             "esp_err_t nvs_open_from_partition(const char *, const char *, "
             "nvs_open_mode_t, nvs_handle_t *);\n"
             "esp_err_t nvs_get_u32(nvs_handle_t, const char *, uint32_t *);\n"
             "esp_err_t nvs_set_u32(nvs_handle_t, const char *, uint32_t);\n"
             "esp_err_t nvs_get_str(nvs_handle_t, const char *, char *, size_t *);\n"
             "esp_err_t nvs_set_str(nvs_handle_t, const char *, const char *);\n"
             "esp_err_t nvs_commit(nvs_handle_t);\n"
             "void nvs_close(nvs_handle_t);\n"
             "esp_err_t nvs_erase_key(nvs_handle_t, const char *);\n"
             "esp_err_t nvs_erase_all(nvs_handle_t);\n"
             "esp_err_t nvs_flash_init_partition(const char *);\n",
}


def build_run(td, tag, extra_cflags, arg, svc_c=SVC_C):
    """Compile the SHIPPED orb_svc.c (or a mutant of it) with the harness; run it."""
    cpath = os.path.join(td, "svc_harness_%s.c" % tag)
    with open(cpath, "w") as f:
        f.write(STUBS)
    exe = os.path.join(td, "svc_harness_%s" % tag)
    cmd = (["cc", "-std=gnu17", "-g", "-O0", "-Wall", "-Wno-unused-parameter",
            "-I", td]                          # the IDF-shaped stubs shadow mine
           + ["-I", P("app"), "-I", P("art"), "-I", P("gfx"), "-I", P("."),
              "-I", P("assets"), "-I", P("net"),
              "-I", P("power"), "-I", P("audio"), "-I", P("display"), "-I", P("input"),
              "-I", os.path.join(ROOT, "assets")]  # real project headers
           + extra_cflags + [svc_c, P("app", "orb_wake.c"), cpath, "-lm", "-o", exe])
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        return None, "COMPILE FAILED\n" + r.stdout + r.stderr
    run = subprocess.run([exe] + ([arg] if arg else []),
                         capture_output=True, text=True, timeout=30)
    return run.returncode, run.stdout + run.stderr


# F26's guards, each rewritten out of a private copy of orb_svc.c: the default build must
# go red (or stop compiling) on every one. An anchor that no longer matches is a miss.
MUTATIONS = [
    ("a ladder death is billed as one plain strike",
     'note_fault_slot(slot, FAULT_WHY_BOOT, true);', 'note_fault_slot(slot, FAULT_WHY_BOOT, false);'),
    ("at_once is ignored",
     '    if (at_once && r->faults < 2u) r->faults = 2u;', ''),
    ("the stamp is never written",
     's_rec.slot = (slot >= 0 && slot < ORB_SVC_ROWS) ? (uint32_t)slot : FAULT_SLOT_NONE;', '(void)slot;'),
    ("the stamp ignores the ARM gate",
     '    if (s_rec.magic != FAULT_MAGIC_ARM || s_rec.booted) return;   /* the ladder only */', ''),
    ("the ladder verdict ignores the panic task",
     'in_ladder && (!have_task || strcmp(ptask, "main") == 0)', 'in_ladder'),
    ("the stamp does not tell the guard",
     '    if (s_boot_watch) s_boot_watch(a != NULL);', ''),
    ("the guard is armed for a cleared stamp too",
     's_boot_watch(a != NULL);', 's_boot_watch(true);'),
]


def run_mutations(td):
    text = open(SVC_C, encoding="utf-8").read()
    mdir = os.path.join(td, "mut")
    os.makedirs(os.path.join(mdir, "app"), exist_ok=True)
    gal = os.path.join(mdir, "gallery")   # orb_svc.c includes "../gallery/orb_photos.h"
    if not os.path.exists(gal):
        os.symlink(P("gallery"), gal)
    missed = []
    for i, (name, old, new) in enumerate(MUTATIONS):
        if text.count(old) != 1:
            missed.append("stale anchor: %s" % name)
            continue
        mc = os.path.join(mdir, "app", "orb_svc.c")
        with open(mc, "w") as f:
            f.write(text.replace(old, new))
        rc, _ = build_run(td, "mut%d" % i, [], None, svc_c=mc)
        if rc == 0:
            missed.append(name)
    return len(MUTATIONS) - len(missed), missed


def main():
    with tempfile.TemporaryDirectory() as td:
        for n, body in HDRS.items():
            with open(os.path.join(td, n), "w") as f:
                f.write(body)
        if "--mutations" in sys.argv:
            caught, missed = run_mutations(td)
            print("%d/%d mutants caught" % (caught, len(MUTATIONS)))
            for m in missed:
                print("FAIL UNCAUGHT MUTANT: " + m)
            if missed:
                sys.exit(1)
        rc, out = build_run(td, "std", [], None)
        print("== default build (shipped quota) ==")
        print(out)
        if rc is None or rc != 0:
            sys.exit(1)
        rc, out = build_run(td, "tiny", ["-DORB_CFG_QUOTA_BYTES=24"], "tiny")
        print("== tiny-quota build ==")
        print(out)
        sys.exit(0 if rc == 0 else 1)


if __name__ == "__main__":
    main()
