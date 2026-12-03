/* Studio Mode's glue — contract in orb_studio.h, design in orb-os-net
 * docs/specs/o3-delivery-design.md §9, as built in docs/specs/o3-delivery-firmware.md.
 * Every decision is orb_studio_core's; this file owns the task, the client, the card writes,
 * the prompt, NVS and the log. */
#include "orb_studio.h"

#include <stdio.h>
#include <string.h>

#include "sdkconfig.h"

#if CONFIG_ORB_NET_ENABLE

#include "esp_app_desc.h"
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "mbedtls/sha256.h"
#include "nvs.h"

#include "input_router.h"      /* the carousel held still while an update runs */
#include "orb_app.h"
#include "orb_app_install.h"   /* the app door and the installer (K1-3's signature check) */
#include "orb_app_licence.h"   /* M1f: the paid apps' licences, and the holder they name */
#include "orb_app_manifest.h"  /* OM F3: the caps a staged container declares, read off its header */
#include "orb_claim.h"         /* the link: its one reader and its one eraser */
#include "orb_claim_words.h"   /* BF v1.9.1: the glass's words */
#include "orb_link_core.h"     /* SM: the link's states, for the move's dispatch */
#include "orb_confirm.h"       /* the update prompt: the knob's own yes/no card */
#include "orb_edge_arc.h"      /* §17: the download's ring, one tenth at a time */
#include "orb_https.h"
#include "orb_io_window.h"     /* OM F3: the firmware fetch is heavy I/O to a live app's budget */
#include "orb_jobs.h"
#include "orb_sched.h"           /* v1.9.8: the dial's pace in the report */
#include "orb_link_badge.h"    /* BF v1.9.1: the glass's notes (arriving, the cable's toasts) */
#include "orb_net.h"           /* the bulk lane and the copy arc the LAN doors use */
#include "orb_ota_stage.h"     /* OM F3: the one firmware stager, now also the site's door */
#include "orb_sd.h"
#include "orb_studio_core.h"
#include "orb_face_time.h"   /* SH §10: the check-in's face time per theme */
#include "orb_theme.h"         /* the store door */
#include "orb_version.h"       /* OM F3 (F-D2): the one version order, before any byte */
#include "orb_tls_mem.h"
#include "orb_reach.h"           /* SV 2a: the wake channel, closed while this task holds the network */

static const char *TAG = "orb_studio";

/* §6: the sentence a link paints when it turns Studio Mode on - ruling 5's sentence, and the only
 * glass text a link's on shows: no countdown, and the window's own close says the rest. The word
 * lives in the words file, as every user-facing word does: main/net/words.en.json's
 * "orb.link.studio-on-15", the entry the orb.link.* group was opened for (tools/orb_page_words.py
 * carries it like the orb.boot.* stage sentences: the firmware reads these, the pages do not).
 * The glass has no words file to read at this moment - the note goes up the second the window
 * opens, before the page server has any reason to answer - so the entry's text is mirrored here,
 * and host_studio_test compares the two byte for byte, the way host_boot_words_test does for the
 * dial's sentences. Change the file, and that row fails until this line moves with it. */
#define ORB_STUDIO_LINK_NOTE "Studio Mode is on for 15 minutes; send a design now"

#define ST_NVS_PARTITION "storage"     /* beside the link record (orb_claim.c) */
#define ST_NVS_NAMESPACE "orb.site"
#define ST_KEY_CHECKIN   "checkin"     /* u8: "Check for updates", default 1 */
/* "telemetry" (u8) was the opt-in until R1 bound usage data to the link; nothing reads it now. */
#define ST_KEY_RESETS    "resets"      /* u8: boots since the last check-in */
#define ST_KEY_SEED      "seed"        /* u8 (B8): 1 = the seed installed the clock; its theme is owed.
                                        * v1916: the mirror of the clock's bit in seedmk, kept for a
                                        * firmware downgraded back to the one-app seed's meaning */
#define ST_KEY_SEEDMK    "seedmk"      /* u16 (v1916): the seed's resume mark, one bit per file */
#define ST_KEY_SITENAME  "sitename"    /* str (B11): the last site name this orb applied */
#define ST_KEY_ORDER     ORB_STUDIO_ORDER_KEY   /* str (BF13): the seed order, kept across a reset */
#define ST_KEY_HELDSEED  "heldseed"    /* str (BF8): the firmware that last ordered a held clock replaced */
#define ST_KEY_WAKE      "wakesite"    /* u8 (SV 2a): the site's last word on the wake channel, wait: true */
#define ST_KEY_REPORT    "rpt_pend"    /* v192 §5: the delivery report the site is owed, one record */

#if CONFIG_ORB_CLAIM_ALLOW_HTTP
#define ST_ALLOW_HTTP true             /* development only: the claim's own Kconfig */
#else
#define ST_ALLOW_HTTP false
#endif

#define P_SESSION  "/api/orb/v1/session"
#define P_WORK     "/api/orb/v1/work"
#define P_DELIVERY "/api/orb/v1/delivery/"
#define P_APP      "/api/orb/v1/app/"
#define P_FIRMWARE "/api/orb/v1/firmware/"   /* OM F3 (§3.2): the signed bundle's gorb-os.bin */
#define P_REPORT   "/api/orb/v1/report"
#define P_CHECKIN  "/api/orb/v1/checkin"
#define P_SEED_APP   "/api/orb/v1/seed/app"     /* B8 */
#define P_SEED_THEME "/api/orb/v1/seed/theme"
#define P_HANDOVER "/api/orb/v1/handover"       /* B12 (orb-os-net o4 §3.3) */
#define P_RESET    "/api/orb/v1/reset"          /* F14: contract 2, a factory reset told */
#define ST_SEED_SLUG "clock"

#define ST_TIMEOUT_MS   10000
#define ST_RESET_TIMEOUT_MS 3000    /* F14: the reset's tell, best effort, never longer */
#define ST_STACK        12288       /* TLS handshake + the prompt + the body builders; PSRAM */
#define ST_PRIO         2           /* the claim's and appnet's: below the radio and lvgl */
#define ST_MIN_LARGEST  1536        /* the claim's room test before a handshake */
#define ST_JOB_WAIT_MS  120000      /* a store or an install job, at most */
#define ST_CARD_SPARE   (64u * 1024u)   /* free card space kept beyond a download */
#define ST_OWED_MAGIC   0x53545544u /* "STUD": RTC memory says a session is owed */
#define ST_CHECKIN_RETRY_US (10LL * 60 * 1000000)  /* no lease or no link at the moment */
#define ST_HOLDS_PUSH_US    (3LL * 1000000)        /* R1b prep: a burst of app changes, one report */
#define ST_NVS_WAIT_MS  5000        /* the radio task's turn, for a write the caller waits on */

static orb_studio_hooks_t s_hooks;
static SemaphoreHandle_t  s_mu;
static StaticSemaphore_t  s_mu_buf;
static TaskHandle_t       s_task;
static bool               s_setup;
static volatile bool      s_owed;          /* open one session at the next lease */
static volatile bool      s_pend_unlink;   /* the radio task erases the link */
static volatile bool      s_pend_resets;   /* the radio task zeroes the reset count */
static bool               s_checkin_on = true;
static uint8_t            s_resets;        /* boots since the last check-in, this one included */
static int64_t            s_checkin_at;    /* the next check-in, uptime us; 0 = none planned */
static volatile int       s_step_x, s_step_n;
static volatile bool      s_step_fw;       /* v1.9.10: the step on the pill is the firmware's */
static int                s_step_more;     /* v1.9.10: steps after the apps' (a firmware: 1) */
static bool               s_bad_logged;    /* a malformed answer is logged once a session */
/* B8, B11, B12: the radio task's further turns (its internal stack writes the flash) */
static volatile bool      s_pend_seed;     /* write s_seed_mark */
/* v1916 (app-platform-plan §72): the seed's resume mark, one bit per seeded file — bit i for app i
 * (ORB_STUDIO_SEED_MK_APP), bit 3+2i+k for its theme slot k (ORB_STUDIO_SEED_MK_THEME). It rides
 * NVS as the u16 "seedmk", with the clock's bit mirrored into the legacy u8 "seed" so a firmware
 * downgraded after this one still reads the half-run the way it was written to read it. */
static volatile uint16_t  s_seed_mark;
static volatile bool      s_pend_name;     /* apply s_name_to, remember it as the site's */
static volatile bool      s_pend_sitename_clear;
static volatile bool      s_pend_relink;   /* store s_new_link (the handover's) */
static volatile esp_err_t s_relink_rc;
static volatile bool      s_pend_forget;   /* erase the stored network (forgetWifi) */
static volatile bool      s_pend_wake;     /* SV 2a: write s_wake_site */
static volatile bool      s_wake_site;     /* SV 2a: the site's last word: wait: true */
static SemaphoreHandle_t  s_nvs_sem;       /* the radio task finished a turn the caller waits on */
static StaticSemaphore_t  s_nvs_sem_buf;
static bool               s_fresh_handover;/* this link came from a handover and no call answered yet */
static bool               s_forget_after;  /* forgetWifi: once the new token's first call answered */
static volatile bool      s_reopen;        /* the handover relinked mid-session: open it again */
/* v192 §6: the link's hook (orb_net.c's claim, this file's handover) says a window it opens is the
 * link's, and shows ruling 5's sentence on the glass. The menu's ON row opens a window without
 * this, and a boot opens none at all (§1), so the sentence never claims a link that did not happen. */
static volatile bool      s_link_arms;
static volatile bool      s_holds_dirty;   /* BF35 (v1.9.2 §4): holds changed since the site was last told */
static volatile bool      s_holds_push;    /* R1b prep: ...and the change is worth telling now */
static volatile int64_t   s_holds_push_at; /* when, so a burst of changes is one report */
static volatile unsigned  s_holds_tries;   /* v1.9.16d W7: retries of this push so far */
static bool               s_reach_push;    /* owner 2026-12-02: a reach flip owes a check-in now */
static int64_t            s_reach_at;      /* when it runs (under the lock) */
static int64_t            s_reach_last;    /* when the last one ran, for the minute's gap */
/* v1.9.16c F2 (bench C2): the reach push armed at boot, because a linked orb with Reachable
 * remotely on and no stored "wait" from the site would otherwise hold no wait until a session. */
static bool               s_reach_boot;
static uint32_t           s_reach_gen;     /* F3: reach pushes armed; an answered check-in that
                                            * carried the newest one pays the push (under the lock) */
/* v1.9.16c F3 (cross-stream contract 1, bench C3): a check-in the site answered 429 is never
 * dropped. The backoff step (orb_studio_core_checkin_busy_ms, 0 = the site answered last), the
 * gate no check-in passes before (0 = none), and when the last unanswered one asks to be tried. */
static uint32_t           s_ci_busy;
static int64_t            s_ci_gate;
static int64_t            s_ci_retry_at;
/* v1.9.16c F14 (cross-stream contract 2): a confirmed factory reset tells the site first. */
static volatile bool      s_reset_ask;     /* the reset's POST is asked of this task */
static volatile bool      s_reset_busy;    /* ... and not yet finished (any outcome) */
static volatile bool      s_resetting;     /* told (or tried): this task does nothing more */
/* v192 §5: the owed report. One record, the newest debt; the radio task keeps the flash (§16's idiom). */
static volatile bool      s_pend_report;   /* the radio task writes s_rpt (an empty id: erases it) */
EXT_RAM_BSS_ATTR static orb_studio_rpt_t s_rpt;   /* the debt, this boot's copy; dl_id "" = nothing owed */

/* BF35 (v1.9.2 §4), the one reader's three decisions and the INFO line's count publisher.
 * This step owns the .c files only — the prototypes of what its own cut adds go here, and
 * the v1.9.2 headers carry them from the cut forward. */
void orb_studio_core_holds_mark(bool *dirty);
bool orb_studio_core_holds_owed(const bool *dirty);
void orb_studio_core_holds_fold(bool *dirty, bool carried_fresh, bool answered);
uint32_t orb_studio_core_holds_retry_s(bool card_busy, unsigned tries);   /* v1.9.16d W7 */
void orb_info_holds_counted(int themes, uint32_t apps);

RTC_NOINIT_ATTR static uint32_t s_rtc_owed;
/* v1.9.16d W7: a holds change not yet told survives the restart an app update ends in (an update
 * of a code app reboots within seconds, before the 3 s push): RTC memory, like s_rtc_owed. */
RTC_NOINIT_ATTR static uint32_t s_rtc_holds;
#define ST_HOLDS_MAGIC 0x484f4c44u                   /* "HOLD" */
#define ST_HOLDS_BOOT_US (10LL * 1000000)            /* after a restart: the lease first */

/* PSRAM: the CPU alone reads these, never with the cache off. */
EXT_RAM_BSS_ATTR static orb_studio_sm_t s_sm;
EXT_RAM_BSS_ATTR static orb_studio_sm_t s_csm;          /* the check-in's failure run */
EXT_RAM_BSS_ATTR static orb_claim_link_t s_link;        /* this session's copy, wiped at its end */
EXT_RAM_BSS_ATTR static char     s_resp[ORB_STUDIO_ANSWER_MAX];
static size_t                    s_resp_n;
static bool                      s_resp_over;
EXT_RAM_BSS_ATTR static char     s_body[ORB_STUDIO_BODY_MAX];
EXT_RAM_BSS_ATTR static char     s_auth[8 + ORB_CLAIM_TOKEN_LEN + 1];
EXT_RAM_BSS_ATTR static orb_studio_work_t    s_work;
EXT_RAM_BSS_ATTR static orb_studio_updates_t s_upd;
EXT_RAM_BSS_ATTR static orb_studio_updates_t s_cupd;    /* the last check-in's notices */
EXT_RAM_BSS_ATTR static char     s_notice[96];
EXT_RAM_BSS_ATTR static char     s_unlinked[ORB_CLAIM_ORIGIN_MAX + 1];
EXT_RAM_BSS_ATTR static char     s_site_name[ORB_STUDIO_NAME_MAX + 1];  /* the last site name applied */
EXT_RAM_BSS_ATTR static char     s_name_to[ORB_STUDIO_NAME_MAX + 1];
EXT_RAM_BSS_ATTR static orb_claim_link_t s_new_link;    /* the handover's, until the radio task stored it */
static volatile uint8_t   s_new_owed;      /* BF §12: the marks the handover owes (resetContent, forgetWifi) */
EXT_RAM_BSS_ATTR static mbedtls_sha256_context s_sha;
/* what the orb holds, gathered for a body */
EXT_RAM_BSS_ATTR static char     s_app_slug[ORB_STUDIO_APPS_MAX][ORB_STUDIO_SLUG_MAX + 1];
EXT_RAM_BSS_ATTR static char     s_app_ver[ORB_STUDIO_APPS_MAX][ORB_STUDIO_STAMP_MAX + 1];  /* A5: the stamp */
EXT_RAM_BSS_ATTR static orb_studio_app_t   s_apps[ORB_STUDIO_APPS_MAX];
EXT_RAM_BSS_ATTR static char     s_theme_id[ORB_STUDIO_THEMES_MAX][ORB_THEME_HANDLE_MAX + 1];
/* D54 (plan §0.18): which app wears each theme, from the card's own listing, in a buffer of the
 * wire grammar's own size; and the site's answer about reading it, RAM only (no NVS): false at
 * boot, so the first bodies after a boot are today's bytes until an answer says otherwise. */
EXT_RAM_BSS_ATTR static char     s_theme_app_slug[ORB_STUDIO_THEMES_MAX][ORB_STUDIO_SLUG_MAX + 1];
static bool                      s_theme_app;
EXT_RAM_BSS_ATTR static orb_studio_theme_t s_themes[ORB_STUDIO_THEMES_MAX];

static orb_https_t *s_cli;                 /* the session's one kept-open client */
/* BF7 (bf-v191 firmware §7.2): the ids already announced, and the pill while one downloads */
EXT_RAM_BSS_ATTR static orb_studio_arrive_t s_arrive;
static volatile bool      s_recv_on;
static volatile int       s_recv_x, s_recv_n, s_recv_pct;
/* BF5/BF13 (bf-v191 firmware §5, §13): the seed order, and a seed run outside a session */
EXT_RAM_BSS_ATTR static orb_studio_order_t s_order;   /* this boot's copy; NONE = no order */
static volatile bool      s_order_due;     /* act on it at the first lease, once a boot */
static volatile bool      s_pend_order;    /* the radio task writes s_order (NONE: erases it) */
static volatile bool      s_alone;         /* a seed runs with no session: the check-in's or SEED's */
static volatile bool      s_anon;          /* ... from SEED's origin: no Authorization, no report */
static bool               s_order_checkin; /* this check-in is the order's (made at once, once) */
static char               s_unlinked_seed_host[ORB_STUDIO_MOVE_MAX + 1];
/* v1916 (app-platform-plan §72): the other apps the cable's SEEDAPP lines bring, and the record
 * they and the order live in. s_seed_stage and s_commit_apps belong to the cable alone (both
 * serial verbs, and only them, on the radio task: no lock); s_order_apps is the order's list this
 * boot, kept under the lock with s_order. */
EXT_RAM_BSS_ATTR static orb_studio_order_apps_t s_seed_stage;
EXT_RAM_BSS_ATTR static orb_studio_order_apps_t s_commit_apps;   /* the list this SEED is committing */
EXT_RAM_BSS_ATTR static orb_studio_order_apps_t s_order_apps;    /* this boot's copy; n 0 = the clock alone */
EXT_RAM_BSS_ATTR static orb_studio_order_apps_t s_pend_apps;     /* the radio task's snapshot of it */
EXT_RAM_BSS_ATTR static char s_apps_rec[ORB_STUDIO_ORDER_APPS_REC_MAX + 1];   /* its record buffer: never a stack's */

static int64_t now_us(void) { return esp_timer_get_time(); }

static void wipe(volatile void *p, size_t n)
{
    volatile unsigned char *b = p;
    while (n--) *b++ = 0;
}

static void lock(void)   { xSemaphoreTake(s_mu, portMAX_DELAY); }
static void unlock(void) { xSemaphoreGive(s_mu); }

static bool session_on(void)
{
    lock();
    const bool on = s_sm.state != ORB_STUDIO_OFF;
    unlock();
    return on;
}

/* BF13: a session, or a seed run that has none (the order's check-in, SEED's doors). */
static bool live(void) { return s_alone || session_on(); }
/* ... whose failure run is the check-in's, so a seed with no session never ends one. */
static orb_studio_sm_t *judge_sm(void) { return s_alone ? &s_csm : &s_sm; }

/* Sleep up to ms, waking early when the session is stopped (a notify). False when it was. */
static bool nap(uint32_t ms)
{
    const int64_t until = now_us() + (int64_t)ms * 1000;
    for (;;) {
        if (!live()) return false;
        const int64_t left = until - now_us();
        if (left <= 0) return true;
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(left / 1000 + 1));
    }
}

/* ---- the link ------------------------------------------------------------------------------- */

bool orb_studio_linked(void)
{
    orb_claim_link_t l;
    const bool ok = orb_claim_link_get(&l);
    wipe(&l, sizeof l);
    return ok;
}

static void host_of(const char *origin, char *out, size_t cap)
{
    const char *h = strstr(origin, "://");
    snprintf(out, cap, "%s", h ? h + 3 : origin);
}

/* 401 on any call: the token is dead. The record goes on the radio task; the orb keeps
 * everything it holds and says "not linked to <host>" until a new claim. */
/* ---- M1f: the licences an answer carries (m1f-licence-design.md §2.2, §2.5) -------------------
 *
 * The holder first (a new one forgets the old account's licences), then each licence or its
 * withdrawal. Every change is RAM here (this stack is PSRAM); the radio task writes the flash.
 * Whether a paid app may run is the boot's to decide, so a change that moves any paid row's
 * decision arms ONE restart, made when no install or session is running (licence_restart_due). */
static bool s_lic_restart;      /* a paid row's decision moved: restart when it is safe */

static void licences_settle(void)
{
    if (orb_lic_store_dirty() && s_hooks.post_nvs) (void)s_hooks.post_nvs();
    for (size_t i = ORB_APP_BASE; i < orb_app_rows(); i++) {
        const orb_app_t *a = orb_app_row(i);
        if (!a || !a->paid || !a->slug) continue;
        /* a row K1 held for its own reasons stays held whatever its licence says */
        if (a->sig_state == ORB_APP_SIG_HELD && !a->held_lic) continue;
        const bool ran = !a->held_lic;
        const bool may = orb_lic_store_rule(a->slug) == ORB_LIC_RUN;
        if (ran != may && !s_lic_restart) {
            s_lic_restart = true;
            ESP_LOGW(TAG, "licences: %s %s now; the orb restarts once to apply it", a->slug,
                     may ? "may run" : "may not run");
        }
    }
}

static void licences_take(const orb_studio_updates_t *u)
{
    if (u->has_holder) {
        uint8_t h[ORB_LIC_HOLDER];
        if (orb_lic_holder_hex(u->holder, strlen(u->holder), h) && orb_lic_store_set_holder(h))
            ESP_LOGI(TAG, "licences: the site named this orb's account");
    }
    for (int i = 0; u->has_licences && i < u->n_lic; i++) {
        if (u->lic[i].withdrawn) {
            orb_lic_store_withdraw(u->lic[i].slug);
            continue;
        }
        char slug[ORB_LIC_SLUG_MAX + 1];
        orb_lic_rule_t why;
        const orb_lic_result_t r = orb_lic_store_put(u->lic[i].text, strlen(u->lic[i].text), slug, &why);
        if (r != ORB_LIC_OK || why != ORB_LIC_RUN)
            ESP_LOGW(TAG, "licences: %s's licence not kept (%s, rule %d)", u->lic[i].slug,
                     orb_lic_result_name(r), (int)why);
        else if (strcmp(slug, u->lic[i].slug) != 0)
            ESP_LOGW(TAG, "licences: the licence sent for %s names %s", u->lic[i].slug, slug);
    }
    licences_settle();
}

/* The armed restart, at a moment nothing is mid-way: no session, no card job. */
static void licence_restart_due(void)
{
    if (!s_lic_restart || session_on() || orb_jobs_busy()) return;
    s_lic_restart = false;
    ESP_LOGW(TAG, "licences: restarting so the boot decides which paid apps run");
    (void)orb_jobs_reboot_soon("app licence changed");
}

static void unlink_now(void)
{
    host_of(s_link.origin, s_unlinked, sizeof s_unlinked);
    orb_lic_store_clear();                           /* M1f: no link, no holder, no paid app */
    licences_settle();
    ESP_LOGW(TAG, "the site answered 401: this orb is no longer linked to %s", s_unlinked);
    s_pend_unlink = true;
    if (!s_hooks.post_nvs || !s_hooks.post_nvs())
        ESP_LOGW(TAG, "the link could not be erased now; it is erased at the next chance");
}

/* ---- what the orb holds --------------------------------------------------------------------- */

static uint32_t free_kb(void)
{
    uint64_t fr = 0;
    orb_sd_space(NULL, &fr);
    return (uint32_t)(fr / 1024u > ORB_STUDIO_FREEKB_MAX ? ORB_STUDIO_FREEKB_MAX : fr / 1024u);
}

static int gather_apps(void)
{
    int n = 0;
    for (size_t i = 0; i < orb_app_rows() && n < ORB_STUDIO_APPS_MAX; i++) {
        const orb_app_t *a = orb_app_row(i);
        if (!a || !a->installed || !orb_app_is_card(a) || !a->slug || !a->version) continue;
        /* v1.9.5 (A5): a stamp the buffer would cut is left out whole, never sent cut: a cut
         * one could pass the grammar as some other build's. */
        if (strlen(a->version) > ORB_STUDIO_STAMP_MAX) continue;
        snprintf(s_app_slug[n], sizeof s_app_slug[n], "%s", a->slug);
        snprintf(s_app_ver[n], sizeof s_app_ver[n], "%s", a->version);
        s_apps[n].slug = s_app_slug[n];
        s_apps[n].version = s_app_ver[n];
        s_apps[n].held = a->sig_state == ORB_APP_SIG_HELD;   /* BF8: the site says it can't run */
        n++;
    }
    return n;
}

/* The card's themes, or -1 when the card cannot be listed now (a store or an upload holds it):
 * the report then carries no holds rather than an empty list the site would believe. */
static int gather_themes(void)
{
    orb_theme_entry_t *e = heap_caps_calloc(ORB_STUDIO_THEMES_MAX, sizeof *e,
                                            MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!e) return -1;
    const int got = orb_theme_scan(e, ORB_STUDIO_THEMES_MAX);
    int n = 0;
    for (int i = 0; i < got && n < ORB_STUDIO_THEMES_MAX; i++) {
        if (e[i].err != ESP_OK || !orb_studio_theme_id_ok(e[i].id)) continue;
        snprintf(s_theme_id[n], sizeof s_theme_id[n], "%s", e[i].id);
        s_themes[n].id = s_theme_id[n];
        s_themes[n].serial = e[i].serial;
        s_themes[n].baked_s = e[i].baked_s;   /* SH §10: the check-in's newest-first order */
        /* D54 (§0.18): the app the card's own stem names, kept in a buffer of the wire
         * grammar's size — an over-long one is cut here and the writer then refuses it. */
        snprintf(s_theme_app_slug[n], sizeof s_theme_app_slug[n], "%s", e[i].app);
        s_themes[n].app = s_theme_app_slug[n];
        n++;
    }
    heap_caps_free(e);
    return got < 0 ? -1 : n;
}

static void holds_of(orb_studio_holds_t *h, bool themes)
{
    memset(h, 0, sizeof *h);
    h->firmware = esp_app_get_description()->version;
    h->apps = s_apps;
    h->n_apps = gather_apps();
    h->free_kb = free_kb();
    h->lan_ip = orb_net_sta_ip();                   /* OM F3 (F-D6): the builder gates it private */
    h->fetch = true;                                /* this orb fetches app and firmware work too */
    h->theme_app = s_theme_app;                     /* D54 (§0.18): only what the last answer said */
    /* Wake 2b (wake2b-design §2.1): the owner's switch rides the session and check-in bodies */
    h->reach = orb_reach_reachable() ? ORB_STUDIO_REACH_ON : ORB_STUDIO_REACH_OFF;
    if (themes) {
        h->themes = s_themes;
        h->n_themes = gather_themes();
    } else {
        h->n_themes = -1;   /* not gathered: same "unlistable" shape, so nothing below lies with 0 */
    }
    /* BF35 (v1.9.2 §4): this gather is now the one truth the site AND the INFO line read.
     * Publish the counts to the INFO snapshot (orb_info_core.c keeps them); a themes count
     * of -1 means the card could not be listed, and the snapshot keeps its last known
     * number for the line rather than lying with a zero. */
    orb_info_holds_counted(h->n_themes, (uint32_t)h->n_apps);
}

/* ---- one call ------------------------------------------------------------------------------- */

static bool json_sink(const char *buf, size_t len, void *ctx)
{
    (void)ctx;
    if (!buf) {
        if (len > ORB_STUDIO_ANSWER_MAX) { s_resp_over = true; return false; }
        return true;
    }
    if (s_resp_n + len > ORB_STUDIO_ANSWER_MAX) { s_resp_over = true; return false; }
    memcpy(s_resp + s_resp_n, buf, len);
    s_resp_n += len;
    return true;
}

static bool internal_room(void)
{
    const int64_t t0 = now_us();
    while (heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL) < ST_MIN_LARGEST) {
        if (now_us() - t0 > 20LL * 1000000) return false;
        vTaskDelay(pdMS_TO_TICKS(250));
    }
    return true;
}

/* A client for the link's origin, with the token in one header. keep: a session's client is
 * kept open across polls; the check-in's is not. */
static orb_https_t *client_new(bool keep)
{
    char ua[64];
    snprintf(ua, sizeof ua, "gorb-os/%s (studio)", esp_app_get_description()->version);
    if (!internal_room()) return NULL;
    /* F14: the factory reset's tell is held to 3 s, every other call keeps the 10 s */
    orb_https_t *h = orb_https_new(s_link.origin, ua, keep, s_reset_busy ? ST_RESET_TIMEOUT_MS : ST_TIMEOUT_MS);
    if (!h) return NULL;
    snprintf(s_auth, sizeof s_auth, "Bearer %s", s_link.token);
    const esp_err_t e = orb_https_set_header(h, "Authorization", s_auth);
    wipe(s_auth, sizeof s_auth);
    if (e != ESP_OK || orb_https_set_header(h, "Content-Type", "application/json") != ESP_OK) {
        orb_https_free(h);
        return NULL;
    }
    return h;
}

typedef struct { bool ok; int status; uint32_t ra; } call_t;

/* One request; a JSON answer lands in s_resp. */
static call_t call(orb_https_t *h, orb_https_method_t m, const char *path, const char *body,
                   int blen, orb_https_sink_fn sink, void *ctx)
{
    call_t c = { 0 };
    orb_https_result_t r;
    memset(&r, 0, sizeof r);
    s_resp_n = 0;
    s_resp_over = false;
    const esp_err_t e = orb_https_request(h, m, path, body, body ? (size_t)blen : 0,
                                          sink ? sink : json_sink, ctx, &r);
    c.status = r.status;
    c.ok = r.status > 0;
    c.ra = r.retry_after_s;
    ESP_LOGI(TAG, "%s %s: %d (%s), %u B in %u ms%s", m == ORB_HTTPS_POST ? "POST" : "GET", path,
             r.status, esp_err_to_name(e), (unsigned)r.bytes, (unsigned)r.total_ms,
             r.reused ? ", kept connection" : "");
    return c;
}

static bool key_refused(bool in_session);

/* A session call, judged, waited and made again until it answers, the session ends, or the
 * site unlinks the orb. ANSWER: *c holds the status. */
static int session_call(orb_https_method_t m, const char *path, const char *body, int blen,
                        orb_https_sink_fn sink, void *ctx, call_t *c)
{
    for (;;) {
        if (!live()) return ORB_STUDIO_V_END;
        *c = call(s_cli, m, path, body, blen, sink, ctx);
        uint32_t wait = 0;
        lock();
        const int v = orb_studio_core_judge(judge_sm(), c->ok, c->status, c->ra, esp_random(), &wait);
        unlock();
        /* B12: the handover, once, else unlinked. Never for SEED's doors: they hold no key of
         * ours, so their 401 says nothing about the link. */
        if (v == ORB_STUDIO_V_UNLINK && !s_anon) (void)key_refused(!s_alone);
        if (v != ORB_STUDIO_V_AGAIN) return v;
        ESP_LOGI(TAG, "%s: waiting %u ms", path, (unsigned)wait);
        if (!nap(wait)) return ORB_STUDIO_V_END;
    }
}

/* v192 §5, declared here and built out under the heading below. */
static bool journal_wants(const orb_studio_report_t *r);
static bool journal_before(const orb_studio_report_t *r, orb_studio_rpt_t *rec);
static void journal_after(const orb_studio_rpt_t *rec, bool heard);
static void journal_wipe(void);
static void journal_degrade(void);
static void report_owed(void);

/* POST /report. The answer is 204 (or 404 for a report the site already has: nothing to do).
 * BF35 (v1.9.2 §4): the holds-dirty flag folds here — this is every in-session report's one
 * throat, and a carried body (r->holds set, fresh off a gather) that the site answered settles
 * the debt; refused, broken, unworn-but-held-back and does-not-fit reports all leave it owed.
 * v192 §5: a delivery report (one that names its delivery, on a linked orb) is journaled first
 * and kept owed until 204 or 404 answers it — the record in flash counts the attempt before the
 * POST, so a power cut between the two leaves a re-send, which the site's 404 makes harmless. */
static int report(const orb_studio_report_t *r)
{
    /* v1.9.8: a report that carries the holds carries the dial's pace too, once the site reads it
     * (CONFIG_ORB_STUDIO_REPORT_PACE, off until orb-os-net takes "pace": see the v1.9.8 notes) */
    orb_studio_report_t rp = *r;
    r = &rp;
#if CONFIG_ORB_STUDIO_REPORT_PACE
    if (rp.holds && !rp.pace_app) {
        uint32_t asks = 0, runs = 0;
        orb_sched_pace(&asks, &runs, NULL);
        const orb_app_t *cur = orb_app_current();
        if (asks && runs && cur && cur->slug) { rp.pace_app = cur->slug; rp.pace_asks = (int)asks; rp.pace_runs = (int)runs; }
    }
#endif
    orb_studio_rpt_t rec = { 0 };
    const bool owed = journal_wants(r) && journal_before(r, &rec);
    const int n = orb_studio_core_report_body(s_body, sizeof s_body, r);
    if (n < 0) {
        ESP_LOGW(TAG, "report: the body does not fit; not sent");
        if (owed) journal_degrade();     /* the outcome is lost; the holds debt rides §4's fold */
        return ORB_STUDIO_V_ANSWER;
    }
    call_t c;
    const int v = session_call(ORB_HTTPS_POST, P_REPORT, s_body, n, NULL, NULL, &c);
    orb_studio_core_holds_fold(&s_holds_dirty, r->holds != NULL, v == ORB_STUDIO_V_ANSWER);
    if (owed) journal_after(&rec, v == ORB_STUDIO_V_ANSWER && (c.status == 204 || c.status == 404));
    return v;
}

/* ---- v192 §5: the owed report ------------------------------------------------------------------
 * A D-queued send made while Studio Mode was off can die on the way: one POST, and the editor
 * stays `Queued` forever. The record below makes the report owed until the site answers ok,
 * across session ends and restarts, and gives it up after ORB_STUDIO_RPT_TRIES_MAX attempts.
 * The record never posts alone: a torn or hostile one is deleted on load and never sent — a
 * wrong report to the site is worse than the stuck chip this is about. */

static bool radio_turn_wait(void);

/* The journal takes a report only when it names the delivery (an update's or a seed's result
 * has no delivery id, and the site reconciles those through the step and the holds), the orb
 * is linked (the unlinked one owes the site nothing, §4's rule) and the record encodes. */
static bool journal_wants(const orb_studio_report_t *r)
{
    return r->dl_id != NULL && r->dl_id[0] != '\0' && orb_studio_linked();
}

/* The attempt begins: count it and store it before the POST, so the flash always says how many
 * attempts the record has carried. A record of another delivery simply becomes this one: the
 * newest debt is the one the owner is waiting on, and the older one's holds ride the fold. */
static bool journal_before(const orb_studio_report_t *r, orb_studio_rpt_t *rec)
{
    memset(rec, 0, sizeof *rec);
    snprintf(rec->dl_id, sizeof rec->dl_id, "%.64s", r->dl_id);
    rec->outcome = r->dl_ok ? 0 : 1;
    if (!r->dl_ok && r->dl_sentence)
        snprintf(rec->sentence, sizeof rec->sentence, "%.96s", r->dl_sentence);   /* cut at the record's cap */
    if (r->holds) {                                        /* the counts are for the log line and
                                                            * the resend's shape; the lists re-gather */
        rec->themes = (uint16_t)(r->holds->n_themes < 0 ? 0 : r->holds->n_themes);
        rec->apps = (uint16_t)(r->holds->n_apps > 65535 ? 65535 : r->holds->n_apps);
    }
    lock();
    if (strcmp(s_rpt.dl_id, rec->dl_id) == 0 && s_rpt.tries)   /* the same debt, one attempt further */
        rec->tries = s_rpt.tries < ORB_STUDIO_RPT_TRIES_MAX ? (uint8_t)(s_rpt.tries + 1) : s_rpt.tries;
    else
        rec->tries = 1;                              /* this POST is the first attempt at this debt */
    unlock();
    uint8_t raw[ORB_STUDIO_RPT_REC_MAX];
    if (!orb_studio_core_rpt_rec_write(rec, raw, sizeof raw)) return false;   /* an id off §3's grammar */
    lock();
    s_rpt = *rec;
    unlock();
    s_pend_report = true;
    return radio_turn_wait();
}

/* The attempt answered (or did not). CLEAR and DROP both erase; only DROP says so, once, and
 * the third failure is the one that does it. KEEP needs no write: the flash already counts it. */
static void journal_after(const orb_studio_rpt_t *rec, bool heard)
{
    const int act = orb_studio_core_rpt_after(rec, heard);
    if (act == ORB_STUDIO_RPT_KEEP) return;
    ESP_LOGI(TAG, "owed report for %s %s", rec->dl_id,
             act == ORB_STUDIO_RPT_CLEAR ? "is closed" : "gave up after its third try");
    journal_wipe();
    if (act == ORB_STUDIO_RPT_DROP)
        ESP_LOGW(TAG, "owed report for %s dropped", rec->dl_id);
}

/* The debt is over: the mirror forgets it and the radio task erases the key. */
static void journal_wipe(void)
{
    lock();
    memset(&s_rpt, 0, sizeof s_rpt);
    unlock();
    s_pend_report = true;
    (void)radio_turn_wait();
}

/* The body would not fit (the card grew since the record): the outcome is lost, and what is
 * owed is now the holds alone — the §4 debt, which the next session's or check-in's carried
 * report pays. A dropped outcome is the bug this section exists for; a holds-only debt is not. */
static void journal_degrade(void)
{
    journal_wipe();
    orb_studio_core_holds_mark(&s_holds_dirty);
}

/* §5's resend points: the journal's own report, through the ordinary throat, the holds gathered
 * afresh (the record keeps counts, not lists: fresh beats stale). (a) and (c) call this; the
 * check-in calls report_owed_over with the client its dial already holds open. */
static void report_owed(void)
{
    lock();
    const orb_studio_rpt_t rec = s_rpt;
    unlock();
    if (!rec.dl_id[0]) return;
    if (!orb_studio_linked()) { journal_degrade(); return; }    /* unlinked: the site owes nothing a report */
    orb_studio_holds_t h;
    holds_of(&h, true);
    const orb_studio_report_t r = {
        .dl_id = rec.dl_id, .dl_ok = rec.outcome == 0,
        .dl_sentence = rec.outcome && rec.sentence[0] ? rec.sentence : NULL,
        .holds = h.n_themes >= 0 ? &h : NULL,
    };
    (void)report(&r);
}

/* The same over an open client that is not a session's (the check-in's own h): one attempt,
 * judged the same way, no session to ride and nothing to end if it does not land. */
static bool report_owed_over(orb_https_t *h)
{
    lock();
    const orb_studio_rpt_t rec = s_rpt;
    unlock();
    if (!rec.dl_id[0] || !h || !orb_studio_linked()) return false;
    orb_studio_holds_t hh;
    holds_of(&hh, true);
    const orb_studio_report_t r = {
        .dl_id = rec.dl_id, .dl_ok = rec.outcome == 0,
        .dl_sentence = rec.outcome && rec.sentence[0] ? rec.sentence : NULL,
        .holds = hh.n_themes >= 0 ? &hh : NULL,
    };
    orb_studio_rpt_t out = { 0 };
    const bool owed = journal_before(&r, &out);
    const int n = orb_studio_core_report_body(s_body, sizeof s_body, &r);
    if (n < 0) {
        ESP_LOGW(TAG, "report: the body does not fit; not sent");
        if (owed) journal_degrade();
        return false;
    }
    const call_t c = call(h, ORB_HTTPS_POST, P_REPORT, s_body, n, NULL, NULL);
    const bool paid = c.status == 204 || c.status == 404;       /* the 204, or a report the site has */
    if (owed) journal_after(&out, paid);
    return paid;
}

/* ---- B12: the handover (docs/specs/o3-extras-firmware.md §3) ------------------------------------ */

static void job_wait(void);
static void stop_for(int why);
static bool radio_turn_wait(void);

/* The token was refused (401). After a move by code or handle the old token still opens one door,
 * the handover, which trades it for the new owner's: called once with the token this orb holds,
 * only to the link's own origin, the answer judged by the claim's own reader, the new record
 * stored on the radio task as one blob before anything goes on. True when the orb now holds the
 * new token. A token that itself came from a handover is never traded again. */
static bool handover(void)
{
    if (s_fresh_handover || !s_link.id[0] || !s_link.origin[0]) return false;
    ESP_LOGI(TAG, "the site answered 401: asking %s for the handover (a move by code or handle)",
             P_HANDOVER);
    orb_https_t *hc = client_new(false);             /* Authorization: the old token, this origin */
    if (!hc) return false;
    const call_t c = call(hc, ORB_HTTPS_POST, P_HANDOVER, NULL, 0, NULL, NULL);
    orb_https_free(hc);
    orb_claim_link_t nl;
    bool reset = false, forget = false;
    const char *word = orb_claim_core_handover(c.ok ? c.status : 0, s_resp, s_resp_n, s_resp_over,
                                               &nl, &reset, &forget);
    wipe(s_resp, sizeof s_resp);
    if (word) {
        ESP_LOGW(TAG, "handover: refused (%d); this orb is not linked any more", c.status);
        wipe(&nl, sizeof nl);
        return false;
    }
    snprintf(nl.origin, sizeof nl.origin, "%s", s_link.origin);   /* the server that answered */
    s_new_link = nl;
    wipe(&nl, sizeof nl);
    s_new_owed = (uint8_t)((reset ? ORB_OWNER_OWED_CONTENT : 0) | (forget ? ORB_OWNER_OWED_WIFI : 0));
    s_relink_rc = ESP_FAIL;
    s_pend_relink = true;
    const bool stored = radio_turn_wait() && s_relink_rc == ESP_OK;
    if (!stored) {
        s_pend_relink = false;
        wipe(&s_new_link, sizeof s_new_link);
        ESP_LOGW(TAG, "handover: the new link could not be saved; this orb is not linked any more");
        return false;
    }
    wipe(&s_link, sizeof s_link);
    (void)orb_claim_link_get(&s_link);               /* the new record, whole */
    s_fresh_handover = true;
    ESP_LOGI(TAG, "handover: linked to the new owner%s%s", reset ? "; reset content" : "",
             forget ? "; the network is forgotten after the first call" : "");
    orb_studio_link_changed();                       /* the new owner's name applies */
    if (reset) {
        orb_claim_reset_content();                     /* themes, places and home (B15) */
        orb_studio_core_holds_mark(&s_holds_dirty);    /* BF35: the shelves are empty now */
    }
    orb_claim_owner_notice();                        /* BF §12: paired devices signed out */
    if (forget) s_forget_after = true;
    return true;
}

/* A 401: the handover, else O3's unlink. In a session the judge already ended it; a handover
 * opens it again with the new token (the studio task, after the session's close). */
static bool key_refused(bool in_session)
{
    if (handover()) {
        if (in_session) s_reopen = true;
        return true;
    }
    unlink_now();
    return false;
}

/* forgetWifi, once the new token's first call answered: the content reset finishes, the stored
 * network goes on the radio task, and the orb restarts into setup for its new owner. */
static void forget_now(void)
{
    s_forget_after = false;
    ESP_LOGW(TAG, "the orb's new owner asked it to forget its network: it restarts into setup");
    job_wait();
    vTaskDelay(pdMS_TO_TICKS(500));
    job_wait();
    s_pend_forget = true;
    if (!radio_turn_wait()) ESP_LOGW(TAG, "the network could not be forgotten now");
    stop_for(ORB_STUDIO_END_SITE);
    (void)orb_jobs_reboot_soon("a new owner: forget the network");
}

/* B11: the site's name applies when it is not the last one this orb applied (a claim, takeover or
 * handover clears that mark; a rename on the site changes the name). A name given on the orb
 * stands until then. The write is the radio task's. */
static void site_name(bool has, const char *name)
{
    if (!has) return;
    lock();
    const bool due = orb_studio_core_name_due(name, s_site_name);
    if (due) {
        snprintf(s_site_name, sizeof s_site_name, "%s", name);
        snprintf(s_name_to, sizeof s_name_to, "%s", name);
    }
    unlock();
    if (!due) return;
    ESP_LOGI(TAG, "name: the site's name \"%s\" applies", name);
    s_pend_name = true;
    if (s_hooks.post_nvs) (void)s_hooks.post_nvs();
}

/* ---- SM: the site move (docs/specs/sm-site-move-firmware.md §2) --------------------------------- */

/* A move:{origin} from the answer just parsed — which can only have come from site A:
 * client_new() pins the stored origin and signs the call with the stored token. The
 * grammar passed in the parser; whether this orb can take the order now (not home,
 * nothing running) is the claim glue's, and it ignores one it cannot. B's host is
 * public — the owner typed it on site A — so the log may name it. */
static void take_move(bool has, const char *to)
{
    if (!has || !to[0]) return;
    const char *host = strstr(to, "://");
    ESP_LOGI(TAG, "the site moved this orb: to %s", host ? host + 3 : to);
    orb_claim_link_move(to);
    /* The order took (the link began): this session is A's, and A's token is on its way
     * out. The session ends here rather than answer 401s at the next poll. */
    if (orb_claim_link_state() != ORB_LINK_IDLE) stop_for(ORB_STUDIO_END_SITE);
}

/* ---- a download into the card (§9.4 step 3) ------------------------------------------------- */

enum { DL_OK = 0, DL_DAMAGED, DL_BROKE, DL_GONE, DL_CARD, DL_END, DL_BUSY };

typedef struct {
    orb_https_t     *h;
    bool             theme;          /* the store door; else the app door */
    orb_theme_up_t  *tup;
    orb_app_up_t    *aup;
    orb_studio_dl_t  dl;
    bool             is200, checked, card_err, declared_bad;
    bool             range_bad;      /* B8: a resume's 206 named another range */
    size_t           other;          /* a refusal's body bytes, read and dropped */
    uint32_t         adopt;          /* BF5: size unknown: take Content-Length, up to this */
} dl_ctx_t;

static bool dl_sink(const char *buf, size_t len, void *ctx)
{
    dl_ctx_t *d = ctx;
    if (!d->checked) {
        d->checked = true;
        const int st = orb_https_status(d->h);
        /* B8: a resume takes only a 206 for exactly the rest of the file; a fresh fetch a 200 */
        if (d->dl.from == 0) {
            d->is200 = st == 200;
        } else {
            d->is200 = st == 206 &&
                       orb_studio_core_content_range(orb_https_resp_headers(d->h), d->dl.from, d->dl.want);
            d->range_bad = st == 206 && !d->is200;
        }
    }
    if (!d->is200) {                     /* a refusal's body never reaches the card */
        if (!buf) return true;
        d->other += len;
        return d->other <= ORB_STUDIO_ANSWER_MAX;
    }
    if (!buf) {
        /* Not stopped here: a stop before any byte would make the client ask again. */
        if (d->adopt && !orb_studio_dl_adopt(&d->dl, (int64_t)len, d->adopt)) d->declared_bad = true;
        else if (!orb_studio_dl_declared(&d->dl, (int64_t)len)) d->declared_bad = true;
        return true;
    }
    if (d->declared_bad || !orb_studio_dl_feed(&d->dl, len)) return false;   /* more than size */
    if (s_recv_on && d->theme) {                     /* BF7: the pill's percentage, only ever up */
        const int pct = orb_studio_core_pct(d->dl.got, d->dl.want);
        if (pct > s_recv_pct) s_recv_pct = pct;
    }
    mbedtls_sha256_update(&s_sha, (const unsigned char *)buf, len);
    const esp_err_t e = d->theme ? orb_theme_upload_data(d->tup, buf, len)
                                 : orb_app_upload_data(d->aup, buf, len);
    if (e != ESP_OK) { d->card_err = true; return false; }
    /* §17 (BF17): the ring is the core's decision, not this loop's pace. It moves on a
     * step that landed on the card, so a byte held by a full queue never bought a step. */
    const int perm = orb_studio_core_arc(&d->dl);
    if (perm >= 0) orb_edge_arc_set(perm);
    return true;
}

static void dl_release(void)
{
    orb_net_copy_quiet(false);
    orb_net_bulk_give();
}

/* The scratch deleted (nothing of it can be listed or loaded), the lane and the arc given back. */
static void dl_cancel(dl_ctx_t *d)
{
    if (d->tup) orb_theme_upload_cancel(&d->tup);
    if (d->aup) orb_app_upload_cancel(&d->aup);
    dl_release();
}

/* GET path into the store door's or the app door's scratch, hashed as it lands. DL_OK: the
 * whole file came and its hash is sha_hex, and the scratch is still open (the caller files it,
 * then gives back the bulk lane and the copy arc with dl_release); anything else: the scratch is
 * gone, nothing was filed, and the lane and the arc are already given back. Each try holds the
 * lane (one body on the card at a time, the LAN doors' rule) and the arc only for its own
 * transfer: a Retry-After wait never freezes the dial or shuts the LAN doors. DL_BUSY (v1.9.10,
 * bench v1.9.9 B2): the site answered 429 or 503 on every one of ORB_STUDIO_DL_BUSY_TRIES tries,
 * its Retry-After (at most ORB_STUDIO_DL_BUSY_CAP_S) waited between them; a busy site, not a
 * refusal, so the caller asks again later rather than report a failure. */
static int download(const char *path, uint32_t size, const char *sha_hex, bool theme, dl_ctx_t *d,
                    const char **why)
{
    *why = NULL;
    for (int tries = 1;; tries++) {
        memset(d, 0, sizeof *d);
        d->h = s_cli;
        d->theme = theme;
        orb_studio_dl_begin(&d->dl, size);
        if (!orb_net_bulk_take(5000)) {
            *why = "the card is taken by an upload";
            return DL_CARD;
        }
        const esp_err_t be = theme ? orb_theme_upload_begin(&d->tup) : orb_app_upload_begin(&d->aup);
        if (be != ESP_OK) {
            orb_net_bulk_give();
            *why = be == ESP_ERR_NOT_FOUND ? "there is no card in the orb" : "the card is busy";
            return DL_CARD;
        }
        orb_net_copy_quiet(true);
        mbedtls_sha256_init(&s_sha);
        mbedtls_sha256_starts(&s_sha, 0);
        if (!session_on()) { mbedtls_sha256_free(&s_sha); dl_cancel(d); return DL_END; }
        const call_t c = call(s_cli, ORB_HTTPS_GET, path, NULL, 0, dl_sink, d);
        uint8_t digest[32];
        mbedtls_sha256_finish(&s_sha, digest);
        mbedtls_sha256_free(&s_sha);
        if (c.ok && (c.status == 429 || c.status == 503)) {   /* a busy site: bounded, then later */
            dl_cancel(d);                              /* nothing of a refusal stays on the card */
            const uint32_t busy = orb_studio_core_dl_busy_ms(c.ok, c.status, c.ra, tries, esp_random());
            if (!busy) { *why = orb_studio_core_word("orb.link.work-site-busy"); return DL_BUSY; }
            ESP_LOGI(TAG, "%s: the site is busy (%d); trying again in %u ms", path, c.status, (unsigned)busy);
            if (nap(busy)) continue;
            *why = orb_studio_core_word("orb.link.work-site-busy");
            return DL_BUSY;                            /* the session ended in the wait: still no refusal */
        }
        uint32_t wait = 0;
        lock();
        const int v = orb_studio_core_judge(&s_sm, c.ok, c.status, c.ra, esp_random(), &wait);
        unlock();
        if (v != ORB_STUDIO_V_ANSWER) dl_cancel(d);    /* nothing of a refusal stays on the card */
        if (v == ORB_STUDIO_V_UNLINK) (void)key_refused(true);
        if (v == ORB_STUDIO_V_AGAIN) {
            ESP_LOGI(TAG, "%s: waiting %u ms", path, (unsigned)wait);
            if (nap(wait)) continue;                   /* the same call again, from the start */
        }
        if (v != ORB_STUDIO_V_ANSWER) return DL_END;
        if (c.status == 404) { dl_cancel(d); return DL_GONE; }
        if (c.status != 200) { dl_cancel(d); *why = "the site refused the download"; return DL_DAMAGED; }
        if (d->card_err) { dl_cancel(d); *why = "the card refused the write"; return DL_DAMAGED; }
        if (d->dl.over || d->declared_bad) { dl_cancel(d); *why = "the download was damaged"; return DL_DAMAGED; }
        if (d->dl.got < size) {
            /* fewer bytes: a body that broke off (the connection) — the caller retries once */
            dl_cancel(d);
            *why = "the download was damaged";
            return DL_BROKE;
        }
        *why = orb_studio_dl_verdict(&d->dl, digest, sha_hex);
        if (*why) { dl_cancel(d); return DL_DAMAGED; }
        return DL_OK;
    }
}

/* ---- B8: the seed's fetch, streamed and resumed (docs/specs/o3-extras-firmware.md §1.3) -------- */

static void seed_drop(dl_ctx_t *d)
{
    mbedtls_sha256_free(&s_sha);
    dl_cancel(d);
}

/* GET path (a seed door) into the app door's or the store door's scratch with a running hash, as
 * download() does, but a body that breaks off is resumed (Range: bytes=<got>-, a 206 for exactly
 * the rest) instead of fetched again: the scratch, the hash and the count are kept, at most
 * ORB_STUDIO_SEED_RESUMES times. A 200 to a resume starts the file again. The lane and the arc are
 * held across a resume and given back at every end; DL_OK leaves the scratch open as download(). */
static int seed_fetch(const char *path, uint32_t size, const char *sha_hex, bool theme, dl_ctx_t *d,
                      const char **why)
{
    *why = NULL;
    int resumes = 0;
    bool fresh = true;
    for (;;) {
        if (fresh) {
            memset(d, 0, sizeof *d);
            d->h = s_cli;
            d->theme = theme;
            /* BF5: SEED's doors are bound by the cable's hashes, not a size: the answer's own
             * Content-Length is taken, within the door's ceiling (none: nothing is taken) */
            d->adopt = size ? 0 : theme ? ORB_THEME_UPLOAD_MAX : ORB_APP_UPLOAD_MAX;
            orb_studio_dl_begin(&d->dl, size);
            if (!orb_net_bulk_take(5000)) { *why = "the card is taken by an upload"; return DL_CARD; }
            const esp_err_t be = theme ? orb_theme_upload_begin(&d->tup) : orb_app_upload_begin(&d->aup);
            if (be != ESP_OK) {
                orb_net_bulk_give();
                *why = be == ESP_ERR_NOT_FOUND ? "there is no card in the orb" : "the card is busy";
                return DL_CARD;
            }
            orb_net_copy_quiet(true);
            mbedtls_sha256_init(&s_sha);
            mbedtls_sha256_starts(&s_sha, 0);
            fresh = false;
        } else {
            d->checked = d->is200 = d->declared_bad = d->range_bad = false;
            d->other = 0;
            orb_studio_dl_resume(&d->dl);
        }
        if (!live()) { seed_drop(d); return DL_END; }
        const bool resuming = d->dl.from > 0;
        char range[32];
        if (resuming) {
            snprintf(range, sizeof range, "bytes=%u-", (unsigned)d->dl.from);
            (void)orb_https_set_header(s_cli, "Range", range);
        }
        const call_t c = call(s_cli, ORB_HTTPS_GET, path, NULL, 0, dl_sink, d);
        if (resuming) (void)orb_https_del_header(s_cli, "Range");
        uint32_t wait = 0;
        lock();
        const int v = orb_studio_core_judge(judge_sm(), c.ok, c.status, c.ra, esp_random(), &wait);
        unlock();
        if (v == ORB_STUDIO_V_AGAIN) {                 /* 429/503 or a failure run: the scratch stays */
            ESP_LOGI(TAG, "%s: waiting %u ms", path, (unsigned)wait);
            if (nap(wait)) continue;
        }
        if (v != ORB_STUDIO_V_ANSWER) {
            seed_drop(d);
            if (v == ORB_STUDIO_V_UNLINK && !s_anon) (void)key_refused(!s_alone);   /* as session_call */
            return DL_END;
        }
        if (c.status == 404) { seed_drop(d); return DL_GONE; }
        if (resuming && c.status == 200) {             /* the range was not honoured: from 0 again */
            seed_drop(d);
            if (++resumes > ORB_STUDIO_SEED_RESUMES) { *why = "the download was damaged"; return DL_DAMAGED; }
            ESP_LOGW(TAG, "%s: the site sent the whole file to a resume; starting it again", path);
            fresh = true;
            continue;
        }
        if (c.status != (resuming ? 206 : 200) || d->range_bad) {
            seed_drop(d);
            *why = d->range_bad ? "the download was damaged" : "the site refused the download";
            return DL_DAMAGED;
        }
        if (d->card_err) { seed_drop(d); *why = "the card refused the write"; return DL_DAMAGED; }
        if (d->dl.over || d->declared_bad) { seed_drop(d); *why = "the download was damaged"; return DL_DAMAGED; }
        if (!d->dl.want) { seed_drop(d); *why = "the download was damaged"; return DL_DAMAGED; }   /* BF5: no size */
        if (d->dl.got < d->dl.want) {                   /* it broke off: ask for the rest */
            const uint32_t ms = orb_studio_core_resume_ms(++resumes);
            if (!ms) { seed_drop(d); *why = "the download was damaged"; return DL_DAMAGED; }
            ESP_LOGW(TAG, "%s: broke off at %u of %u B; resuming in %u ms", path, (unsigned)d->dl.got,
                     (unsigned)d->dl.want, (unsigned)ms);
            if (!nap(ms)) { seed_drop(d); return DL_END; }
            continue;
        }
        uint8_t digest[32];
        mbedtls_sha256_finish(&s_sha, digest);
        mbedtls_sha256_free(&s_sha);
        *why = orb_studio_dl_verdict(&d->dl, digest, sha_hex);
        if (*why) {
            ESP_LOGW(TAG, "seed: hash mismatch (%s); nothing installed", path);   /* A5.2 */
            dl_cancel(d);
            return DL_DAMAGED;
        }
        return DL_OK;
    }
}

/* Wait for the one worker to finish what was just posted. */
static void job_wait(void)
{
    const int64_t t0 = now_us();
    vTaskDelay(pdMS_TO_TICKS(100));
    while (orb_jobs_busy() && now_us() - t0 < (int64_t)ST_JOB_WAIT_MS * 1000)
        vTaskDelay(pdMS_TO_TICKS(250));
}

/* ---- a delivery (§9.4) ----------------------------------------------------------------------- */

/* worn: NULL = not known (absent from the report), else "" for worn or its wornWhy word */
static void delivered_worn(const orb_studio_delivery_t *dv, const char *why, const char *worn)
{
    orb_studio_holds_t h;
    holds_of(&h, true);
    const orb_studio_report_t r = {
        .dl_id = dv->id, .dl_ok = why == NULL, .dl_sentence = why,
        .holds = h.n_themes >= 0 ? &h : NULL,
        .has_worn = !why && worn, .worn = worn && !worn[0], .worn_why = worn,
    };
    if (why) ESP_LOGW(TAG, "delivery %s failed: %s", dv->id, why);
    else if (worn && !strcmp(worn, "store-only"))
        /* v1.92 ruling 5 (design §6): a send that stored is the ordinary case, not an anomaly -
         * so the store's own word is an INFO line, where the seven reasons above stay warnings. */
        ESP_LOGI(TAG, "delivery %s installed: store-only", dv->id);
    else if (worn && worn[0]) ESP_LOGW(TAG, "delivery %s installed, not worn: %s", dv->id, worn);
    else ESP_LOGI(TAG, "delivery %s installed%s", dv->id, worn ? " and worn" : "");
    lock();
    orb_studio_core_fetch_done(&s_sm, dv->id);
    unlock();
    (void)report(&r);
}

static void delivered(const orb_studio_delivery_t *dv, const char *why) { delivered_worn(dv, why, NULL); }

/* The seam v1.92 ruling 5 closed (design §6): the wear wait a studio send used to make. It is
 * off by default now, and a build that defines it non-zero gets the old route back unchanged -
 * the 10 s wait, its worn word, and no other file touched. The function below is what the
 * delivery would call, and the tail's answer line is where it lands. */
#ifndef ORB_STUDIO_WORN_WAIT
#define ORB_STUDIO_WORN_WAIT 0
#endif

/* v1.92 ruling 5 (design §6) sealed the wear wait: a studio send answers store-only, so nothing
 * asks what the glass did. ORB_STUDIO_WORN_WAIT keeps the seam - define it non-zero and the
 * delivery waits and reports its word again, the same route as before, with no other change.
 * The (void) is the seam's only reference, inside the arm that does not build.
 *
 * §7.3: after a store that chose a theme (its count moved past gen0), wait up to 10 s for the
 * switch to the app that wears it, the idle timer paused. "" = worn, else the wornWhy word. */
#if ORB_STUDIO_WORN_WAIT
static const char *wait_worn(uint32_t gen0)
{
    lock();
    orb_studio_sm_pause(&s_sm, now_us());
    unlock();
    const int64_t until = now_us() + (int64_t)ORB_STUDIO_WORN_WAIT_MS * 1000;
    const char *why = NULL;
    for (;;) {
        char slug[ORB_STUDIO_SLUG_MAX + 1];
        uint32_t gen = 0;
        int show = orb_theme_show_fate(slug, sizeof slug, &gen);
        if (gen == gen0) show = ORB_STUDIO_SHOW_NONE;      /* not this store's answer (yet) */
        const orb_app_t *app = show != ORB_STUDIO_SHOW_NONE ? orb_app_find_slug(slug) : NULL;
        const int route = input_router_watch_fate(app);
        const bool late = now_us() >= until;
        const bool held = app && app->sig_state == ORB_APP_SIG_HELD;   /* BF8 §8.4: the bench's case */
        const int v = orb_studio_core_worn(show, route, held, late, &why);
        if (v >= 0) {
            if (v == 1) why = "";
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(250));
    }
    lock();
    orb_studio_sm_resume(&s_sm, now_us());
    unlock();
    return why;
}
#endif

/* One delivery: false when the session ended under it. */
static bool take_delivery(const orb_studio_delivery_t *dv)
{
    lock();
    orb_studio_sm_delivery(&s_sm, now_us());        /* a delivery restarts the idle timer */
    unlock();
    if (!dv->takeable) { delivered(dv, "this orb can't take that kind of delivery"); return session_on(); }
    uint64_t total = 0;
    orb_sd_space(&total, NULL);
    if (total == 0) {
        delivered(dv, "there is no card in the orb");
        return session_on();
    }
    if ((uint64_t)free_kb() * 1024u < (uint64_t)dv->size + ST_CARD_SPARE) {
        delivered(dv, "not enough room on the card");
        return session_on();
    }
    char path[sizeof P_DELIVERY + ORB_STUDIO_ID_MAX];
    snprintf(path, sizeof path, "%s%s", P_DELIVERY, dv->id);
    dl_ctx_t d;
    const char *why = NULL;
    const int got = download(path, dv->size, dv->sha256, true, &d, &why);
    if (got != DL_OK) {
        if (got == DL_END) return false;
        if (got == DL_GONE) {                       /* not ours any more: nothing to report */
            lock();
            orb_studio_core_fetch_done(&s_sm, dv->id);
            unlock();
            return true;
        }
        if (got == DL_CARD || got == DL_BUSY) {
            ESP_LOGI(TAG, "delivery %s: %s; at the next poll", dv->id, why);
            return true;
        }
        if (got == DL_BROKE) {
            lock();
            const bool again = orb_studio_core_fetch_broke(&s_sm, dv->id);
            unlock();
            if (again) {
                ESP_LOGW(TAG, "delivery %s broke off; fetched again at the next poll", dv->id);
                return true;
            }
        }
        delivered(dv, why);
        return session_on();
    }
    /* The hash matched: now, and only now, the store door files and stores it, exactly as a
     * hub send (the header and budget checks, the one-section rule, overwrite, the store job). */
    const char *door = NULL;
    char committed[ORB_THEME_HANDLE_MAX + 1] = "";
    const esp_err_t ee = orb_theme_upload_end(&d.tup, dv->overwrite, &door, committed);
    dl_release();
    if (ee == ORB_THEME_UPLOAD_E_DUP) {
        delivered(dv, "a different theme with that name is already on this orb");
        return session_on();
    }
    if (ee != ESP_OK && ee != ORB_THEME_UPLOAD_KEPT) {
        delivered(dv, door ? door : "not a valid theme file");
        return session_on();
    }
    uint32_t gen0 = 0;
    (void)orb_theme_show_fate(NULL, 0, &gen0);
    esp_err_t pe = orb_theme_post_bundle(committed);
    for (int w = 0; pe == ESP_ERR_INVALID_STATE && w < 40; w++) {
        vTaskDelay(pdMS_TO_TICKS(250));
        pe = orb_theme_post_bundle(committed);
    }
    if (pe != ESP_OK) {
        delivered(dv, "it is on the card, but the orb could not store it");
        return session_on();
    }
    job_wait();
    const bool refused = !strcmp(orb_theme_try_id(), committed) && orb_theme_try_why()[0];
    orb_studio_core_holds_mark(&s_holds_dirty);   /* BF35: stored or store-refused, the next
                                                   * body must restate holds; delivered_worn's
                                                   * own report folds it the moment it answers */
    /* v1.92 ruling 5 (design §6): the send's answer is store-only - the theme is in the store and
     * the send says nothing about the glass, which is why nothing waits for a wear any more. The
     * window the store step opened is what shows the send's truth, and its tick closes it. The
     * word is the one the site's row and the journal's report carry, so the three agree. */
    const char *answer = "store-only";
#if ORB_STUDIO_WORN_WAIT
    answer = wait_worn(gen0);        /* the sealed seam, off by default: flip it for the old route */
#endif
    delivered_worn(dv, refused ? orb_theme_try_why() : NULL, refused ? NULL : answer);
    return session_on();
}

/* ---- the update prompt and the update (§9.5) --------------------------------------------------- */

/* What the STAGED CONTAINER says it is (F-D1 / D19: the file's own word, never the site's).
 * The scratch header is read under the card lock while the door still holds the upload, and
 * (review F4) it must name the app the item named and, over an installed copy, a version
 * strictly newer than that copy's: the site's slug and label only chose what to fetch, the
 * installer files whatever this header says. ver gets the header's own version for the glass,
 * caps its caps. Anything but ST_HDR_OK is refused, with staged_word(), before the glass is
 * asked and before a byte is filed. */
enum { ST_HDR_OK = 0, ST_HDR_UNREADABLE, ST_HDR_OTHER_APP, ST_HDR_NOT_NEWER };

static int staged_caps(orb_app_up_t *up, const char *slug, const char *have, char *ver, size_t vcap,
                       char *out, size_t cap)
{
    uint32_t hdr[ORBAPP_HDR_WORDS];
    orbapp_hdr_t hd;
    char why[96];
    out[0] = '\0';
    ver[0] = '\0';
    /* Through the door's own handle, synced: a second fopen of the open scratch read 0 B on
     * FatFs (the size reaches the directory entry only at a sync), and every good file was
     * refused "could not be read" (Bronze, v1.9.7, 2026-11-28). */
    if (orb_app_upload_head(up, hdr, sizeof hdr) != ESP_OK) return ST_HDR_UNREADABLE;
    if (orbapp_parse_header(hdr, &hd, why, sizeof why) != NULL) return ST_HDR_UNREADABLE;
    if (!memchr(hd.slug, '\0', sizeof hd.slug) || strcmp(hd.slug, slug) != 0) return ST_HDR_OTHER_APP;
    if (!memchr(hd.version, '\0', sizeof hd.version)) return ST_HDR_UNREADABLE;
    if (have && orb_version_order(have, hd.version) != ORB_VER_NEWER) return ST_HDR_NOT_NEWER;
    snprintf(ver, vcap, "%s", hd.version);
    orbapp_caps_names(hd.caps, out, cap);
    return ST_HDR_OK;
}

static const char *staged_word(int hc)
{
    return orb_studio_core_word(hc == ST_HDR_OTHER_APP ? "orb.link.work-other-app"
                                : hc == ST_HDR_NOT_NEWER ? "orb.link.work-app-not-newer"
                                : "orb.link.add-app-nothing");
}

/* The pill's counter: x of the whole answer's steps, the firmware that follows the apps counted
 * (v1.9.10, bench v1.9.9 B2: "1/2, 2/2" for two apps and a firmware). The site's step report
 * keeps its own n, the apps alone. */
static void set_step(int x, int n)
{
    s_step_n = n ? n + s_step_more : 0;
    s_step_x = x;
}

/* One app. Its result rides one report with what comes next — the next step, or at the run's
 * end (a failure included) step null and the new holds — so a run of n apps costs the site's
 * per-orb bucket 2n + 1 calls, not 3n + 2. False when the run stops (it failed, or the session
 * ended). */
static bool update_app(const orb_studio_app_upd_t *a, int x, int n)
{
    set_step(x, n);
    input_router_page_activity(NULL, false);       /* the carousel and the idle app hold still */
    char path[sizeof P_APP + ORB_STUDIO_ID_MAX];
    snprintf(path, sizeof path, "%s%s", P_APP, a->id);
    const char *why = NULL;
    bool ok = false;
    {
        dl_ctx_t d;
        const int got = download(path, a->size, a->sha256, false, &d, &why);
        if (got == DL_END) return false;
        if (got == DL_GONE) why = "the site no longer offers this update";
        if (got == DL_OK) {
            /* The newer file replaces the card's copy of the same app (overwrite: a site update
             * is always newer, ruling 56, and review F4 holds the FILE to that: its own header
             * must be this app at a version newer than the installed one); then the installer,
             * K1-3's signature check and all. */
            const orb_app_t *have = orb_app_find_slug(a->slug);
            char hver[ORBAPP_VERSION_MAX], caps[128];
            const int hc = staged_caps(d.aup, a->slug, have ? have->version : NULL, hver, sizeof hver,
                                       caps, sizeof caps);
            if (hc != ST_HDR_OK) {
                dl_cancel(&d);                         /* the scratch goes, the card's app stays */
                why = staged_word(hc);
            } else {
                const char *door = NULL;
                const esp_err_t ee = orb_app_upload_end(&d.aup, true, &door);
                dl_release();
                if (ee != ESP_OK && ee != ORB_APP_UPLOAD_KEPT) why = door ? door : orb_studio_core_word("orb.link.work-not-app");
            }
        }
        if (!why) {
            input_router_page_activity(NULL, false);
            const esp_err_t pe = orb_app_install_post(a->slug, true, NULL, 0);
            if (pe != ESP_OK) {
                why = orb_studio_core_word("orb.link.work-install-busy");
            } else {
                job_wait();
                const char *err = orb_app_install_try_error();
                if (!strcmp(orb_app_install_try_stem(), a->slug) && err && err[0])
                    why = orb_app_install_try_why()[0] ? orb_app_install_try_why() : err;
                else ok = true;
            }
        }
    }
    const bool last = !ok || x == n;
    if (ok) orb_studio_core_holds_mark(&s_holds_dirty);   /* BF35: the app list moved; the
                                                           * end-of-run report folds it */
    orb_studio_holds_t h = { 0 };
    if (last) holds_of(&h, true);
    else set_step(x + 1, n);
    const orb_studio_report_t res = { .app_slug = a->slug, .app_version = a->version, .app_ok = ok,
                                      .app_sentence = why, .has_step = true,
                                      .step_x = last ? 0 : x + 1, .step_n = last ? 0 : n,
                                      .holds = last && h.n_themes >= 0 ? &h : NULL };
    if (ok) ESP_LOGI(TAG, "update %d of %d: %s %s installed", x, n, a->slug, a->version);
    else ESP_LOGW(TAG, "update %d of %d: %s %s failed: %s", x, n, a->slug, a->version, why);
    if (report(&res) != ORB_STUDIO_V_ANSWER) return false;
    return ok;
}

/* The apps of a yes. True when a code app was copied with its restart held back: the restart
 * is owed, and the caller makes it once, after the firmware step (restart_owed). */
static bool run_update(void)
{
    const int n = s_upd.n;
    uint64_t need = 0;
    for (int i = 0; i < n; i++) need += s_upd.a[i].size;
    lock();
    orb_studio_sm_pause(&s_sm, now_us());          /* the idle timer does not run meanwhile */
    unlock();
    if ((uint64_t)free_kb() * 1024u < need + ST_CARD_SPARE) {
        const orb_studio_report_t r = { .app_slug = s_upd.a[0].slug, .app_version = s_upd.a[0].version,
                                        .app_ok = false, .app_sentence = "not enough room on the card" };
        (void)report(&r);
    } else {
        const orb_studio_report_t first = { .has_step = true, .step_x = 1, .step_n = n };
        if (report(&first) == ORB_STUDIO_V_ANSWER)
            for (int i = 0; i < n; i++)
                if (!update_app(&s_upd.a[i], i + 1, n)) break;
    }
    set_step(0, 0);
    lock();
    orb_studio_sm_resume(&s_sm, now_us());
    unlock();
    const char *owed[1];
    return orb_app_install_owed(owed, 1) > 0;
}

/* v1.9.10 (bench v1.9.9 B2): ONE restart for a whole answer. A code app copied with its restart
 * held back loads at the next boot, and the session goes on after it (owed through RTC memory);
 * but that restart is made only here, after the firmware step finished: armed before it, its
 * 750 ms cut a 2.9 MB staging short. A firmware that staged has armed its own restart already
 * (F5), and that boot loads the apps too; otherwise the apps' restart is armed now. */
static void restart_owed(bool apps_owed, bool fw_staged)
{
    if (!apps_owed) return;
    orb_studio_owe_session();
    if (fw_staged) {
        ESP_LOGI(TAG, "the updated apps load with the new firmware's restart; the session goes on after it");
        return;
    }
    ESP_LOGI(TAG, "the updated apps load after a restart; the session goes on after it");
    (void)orb_jobs_reboot_soon("site app update");
}

/* ---- OM F3: app and firmware work items, confirmed on the glass (§4, F-D1, F-D2) ----------- */

/* D53 (docs/app-platform-plan.md §0.17, owner 2026-12-01): an item the owner approved on the
 * page that queued it (`"approved": true`, sent only because this firmware lists "approved" in
 * its session body's `fetch`) is not asked on the glass: an app installs after every check
 * below, a firmware stages and then shows a 10 s restart notice a turn declines. An item
 * without that approval keeps the glass question described here. */

/* A question the person did not answer (a timeout, or the glass busy with another question):
 * F-D1 — nothing reported, and the item is not asked about again inside this session. A ring
 * of ids, the arrivals card's own shape. */
EXT_RAM_BSS_ATTR static char s_asked[ORB_STUDIO_SEEN_MAX][ORB_STUDIO_ID_MAX + 1];
EXT_RAM_BSS_ATTR static int  s_asked_next;

static bool work_asked(const char *id)
{
    for (int i = 0; i < ORB_STUDIO_SEEN_MAX; i++)
        if (s_asked[i][0] && !strcmp(s_asked[i], id)) return true;
    return false;
}

static void work_not_answered(const orb_studio_delivery_t *dv)
{
    snprintf(s_asked[s_asked_next], sizeof s_asked[0], "%s", dv->id);
    s_asked_next = (s_asked_next + 1) % ORB_STUDIO_SEEN_MAX;
    lock();
    orb_studio_core_fetch_done(&s_sm, dv->id);
    unlock();
    ESP_LOGI(TAG, "work %s was not answered on the glass; asked again at the next session", dv->id);
}

/* Every answered work item ends with a report under the work key (§3.1): ok, or a sentence —
 * declined only when the knob itself said not now. */
static bool work_report(const char *id, bool ok, const char *sentence, bool declined)
{
    orb_studio_holds_t h;
    holds_of(&h, true);
    const orb_studio_report_t r = {
        .work_id = id, .work_ok = ok, .work_sentence = ok ? NULL : (sentence ? sentence : orb_studio_core_word("orb.link.work-refused")),
        .work_declined = !ok && declined,
        .holds = h.n_themes >= 0 ? &h : NULL,
    };
    if (ok) ESP_LOGI(TAG, "work %s done", id);
    else ESP_LOGW(TAG, "work %s: %s", id, r.work_sentence);
    lock();
    orb_studio_core_fetch_done(&s_sm, id);
    unlock();
    return report(&r) == ORB_STUDIO_V_ANSWER;
}

/* "{size}" as a person reads it: MB to one decimal at or above a meg, whole KB below. */
static void size_text(char *out, size_t cap, uint32_t bytes)
{
    if (bytes >= 1024u * 1024u)
        snprintf(out, cap, "%lu.%lu MB", (unsigned long)(bytes / (1024u * 1024u)),
                 (unsigned long)((bytes % (1024u * 1024u)) * 10u / (1024u * 1024u)));
    else
        snprintf(out, cap, "%lu KB", (unsigned long)((bytes + 1023u) / 1024u));
}

/* ---- the stager's flash steps, on the jobs worker's internal stack (the flash-hop block) ------
 *
 * This task's stack is PSRAM (task_up), and every main-flash operation IDF runs (esp_ota_begin's
 * otadata mmap, esp_ota_write, the erase, esp_ota_end's verify, the signature gate's slot reads,
 * esp_ota_set_boot_partition) freezes the cache and asserts that the caller's stack is internal:
 * "assert failed: esp_cache_freeze_caches_disable_interrupts ... s_task_stack_is_sane_when_cache_
 * frozen()" (Bronze, v1.9.7, 2026-11-28: the first Studio firmware update panicked in esp_ota_begin
 * under fw_sink). Internal RAM is the board's cliff, so this task does not move there and no new
 * stack is made: the stager's four calls run on orb_jobs' worker, the shell's one internal-stack
 * worker (8192 B, the depth httpd's 8 KB stack already runs this ladder at for the LAN door). One
 * job holds the worker for the whole fetch (hop_open .. hop_close) and serves each call
 * synchronously, so fw_sink keeps its streaming shape: a chunk is written before the sink
 * returns. */
typedef enum { HOP_BEGIN = 0, HOP_FEED, HOP_FINISH, HOP_ABORT, HOP_UNSTAGE, HOP_CLOSE } hop_op_t;

typedef struct {
    hop_op_t          op;
    orb_ota_stage_t **out;           /* HOP_BEGIN */
    orb_ota_stage_t  *st;            /* the rest */
    int               clen;
    const char       *ver, *sha;
    const void       *buf;           /* HOP_FEED */
    size_t            n;
    esp_err_t         rc;
} hop_req_t;

#define ST_HOP_WAIT_MS 30000         /* the worker taken by another job: how long a fetch waits */

/* Made at hop_open and deleted at hop_close: the two semaphores cost internal heap only while a
 * firmware fetch runs, never .bss (the board's internal RAM is its cliff). */
static SemaphoreHandle_t s_hop_go, s_hop_done;
static hop_req_t *volatile s_hop_req;
static volatile bool s_hop_open;

/* The job: serves the studio task's calls until HOP_CLOSE. Runs on the jobs worker. */
static void hop_job(void *arg)
{
    (void)arg;
    for (bool last = false; !last;) {
        (void)xSemaphoreTake(s_hop_go, portMAX_DELAY);
        hop_req_t *r = s_hop_req;
        switch (r->op) {
        case HOP_BEGIN:  r->rc = orb_ota_stage_begin(r->out, r->clen, ORB_OTA_SITE, r->ver, r->sha); break;
        case HOP_FEED:   r->rc = orb_ota_stage_feed(r->st, r->buf, r->n); break;
        case HOP_FINISH: r->rc = orb_ota_stage_finish(r->st); break;
        case HOP_ABORT:  orb_ota_stage_abort(r->st); r->rc = ESP_OK; break;
        case HOP_UNSTAGE: r->rc = orb_ota_stage_unstage(); break;
        default:         r->rc = ESP_OK; last = true; break;
        }
        (void)xSemaphoreGive(s_hop_done);
    }
}

static void hop_free(void)
{
    if (s_hop_go) vSemaphoreDelete(s_hop_go);
    if (s_hop_done) vSemaphoreDelete(s_hop_done);
    s_hop_go = s_hop_done = NULL;
}

/* Take the worker for one fetch. False: no worker, or it stayed busy ST_HOP_WAIT_MS. */
static bool hop_open(void)
{
    if (s_hop_open) return false;                    /* one fetch at a time */
    s_hop_go = xSemaphoreCreateBinary();
    s_hop_done = xSemaphoreCreateBinary();
    if (!s_hop_go || !s_hop_done) { hop_free(); return false; }
    const int64_t t0 = now_us();
    for (;;) {
        const esp_err_t e = orb_jobs_post(hop_job, NULL, 0);
        if (e == ESP_OK) break;
        /* INVALID_STATE with the worker idle is a worker that never started: no waiting for it */
        if (e != ESP_ERR_INVALID_STATE || !orb_jobs_busy() ||
            now_us() - t0 >= (int64_t)ST_HOP_WAIT_MS * 1000) {
            ESP_LOGW(TAG, "firmware: the jobs worker is not free for the flash steps (%s)", esp_err_to_name(e));
            hop_free();
            return false;
        }
        vTaskDelay(pdMS_TO_TICKS(50));
    }
    s_hop_open = true;
    return true;
}

/* One call on the worker, waited for: an erase or the signature gate takes as long as it takes,
 * and the job always answers. ESP_ERR_INVALID_STATE without an open hop: nothing ran. */
static esp_err_t hop_call(hop_req_t *r)
{
    if (!s_hop_open) return ESP_ERR_INVALID_STATE;
    s_hop_req = r;
    (void)xSemaphoreGive(s_hop_go);
    (void)xSemaphoreTake(s_hop_done, portMAX_DELAY);
    return r->rc;
}

static void hop_close(void)
{
    if (!s_hop_open) return;
    hop_req_t r = { .op = HOP_CLOSE };
    (void)hop_call(&r);                              /* the job has returned its last answer */
    s_hop_open = false;
    hop_free();
}

static esp_err_t stage_begin(orb_ota_stage_t **out, int clen, const char *ver, const char *sha)
{
    hop_req_t r = { .op = HOP_BEGIN, .out = out, .clen = clen, .ver = ver, .sha = sha };
    *out = NULL;
    return hop_call(&r);
}

static esp_err_t stage_feed(orb_ota_stage_t *st, const void *buf, size_t n)
{
    hop_req_t r = { .op = HOP_FEED, .st = st, .buf = buf, .n = n };
    return hop_call(&r);
}

static esp_err_t stage_finish(orb_ota_stage_t *st)
{
    hop_req_t r = { .op = HOP_FINISH, .st = st };
    return hop_call(&r);
}

static void stage_abort(orb_ota_stage_t *st)
{
    hop_req_t r = { .op = HOP_ABORT, .st = st };
    (void)hop_call(&r);
}

/* D53: take a staged site firmware back — boot to the running image plus the refusal's
 * first-sector guard, on the jobs worker like every other flash call. Its own hop: the
 * fetch that staged the image closed its hop when it ended. ESP_ERR_INVALID_STATE: the
 * worker could not be taken, and the slot stays staged. */
static esp_err_t unstage_fw(void)
{
    if (!hop_open()) return ESP_ERR_INVALID_STATE;
    hop_req_t r = { .op = HOP_UNSTAGE };
    const esp_err_t rc = hop_call(&r);
    hop_close();
    return rc;
}
/* ---- end of the flash-hop block ---- */

/* fetch_firmware's sink: the site's bytes, pushed at the ladder. Only a 200's body reaches it
 * (a refusal's page is read and dropped, as dl_sink does), and orb_https's first call, (NULL,
 * Content-Length), is the length announcement, not a body byte: it is checked against the size
 * the offer named and never fed (review F2). A wrong length is not stopped at the announcement
 * (a stop before any byte would make the client ask again) but at the first byte. */
typedef struct {
    orb_ota_stage_t *st;
    uint32_t         size;          /* the offered size, the stage's clen */
    bool             broke, is200, declared_bad;
    size_t           other;         /* a refusal's body bytes, read and dropped */
} fw_fetch_t;

static bool fw_sink(const char *buf, size_t len, void *ctx)
{
    fw_fetch_t *f = ctx;
    if (!buf) {                     /* each try's announcement: that try's status decides */
        f->is200 = orb_https_status(s_cli) == 200;
        f->declared_bad = f->is200 && len != (size_t)f->size;
        return true;
    }
    if (!f->is200 && !f->other && !f->declared_bad)
        f->is200 = orb_https_status(s_cli) == 200;    /* no announcement (no Content-Length) */
    if (!f->is200) {                /* a refusal's body never reaches the ladder */
        f->other += len;
        return f->other <= ORB_STUDIO_ANSWER_MAX;
    }
    if (f->declared_bad) return false;
    if (!session_on() || orb_ota_stage_answered(f->st)) { f->broke = true; return false; }
    if (stage_feed(f->st, buf, len) != ESP_OK) { f->broke = true; return false; }   /* on the jobs worker */
    return true;
}

/* fetch_firmware's three ends. FW_BUSY (v1.9.10, bench v1.9.9 B2): the site answered 429 or 503
 * on every try (ORB_STUDIO_DL_BUSY_TRIES, its Retry-After waited between them, at most
 * ORB_STUDIO_DL_BUSY_CAP_S each) or the session ended during a wait: not a refusal, nothing
 * reported as final, the offer stands for the next session. */
enum { FW_FAILED = 0, FW_STAGED = 1, FW_BUSY = 2 };

/* The fetch of one firmware the glass already said yes to: the stager under the SITE policy
 * (its slot, its erasure, its signature gate, the offered size and hash enforced), io_heavy so
 * the card forgives the writer, and the restart asked ONLY after a finish that landed (F5).
 * `id` reports the result under the work key; NULL is the session's own offer, whose result
 * the site reads from the next check-in's firmware string. A busy site (429/503) is tried again
 * after its Retry-After; each try is a whole stager run (hop_open .. hop_close), so a wait never
 * holds the jobs worker, and a busy answer feeds no byte, so nothing is erased before one lands.
 *
 * `hold` (D53): false keeps this shape whole — a landed stage is reported done and reboots
 * straight away, because on these paths the yes came at the glass and accepting the download
 * IS the answer. true is the approved-firmware path, where the site's request was the yes but
 * the glass still owes its 10 s restart notice: nothing is reported and no restart is armed
 * here; the caller answers under `id` and arms the restart itself, after the notice. Failure
 * and busy answers are identical in both modes — only the success report is held. */
static int fetch_firmware(const char *ver, uint32_t size, const char *sha, const char *id, bool hold)
{
    orb_io_heavy_begin();
    const char *sentence = NULL;
    bool ok = false, busy = false;
    for (int tries = 1;; tries++) {
        orb_ota_stage_t *st = NULL;
        call_t c = { 0 };
        sentence = NULL;
        busy = false;
        /* every stager call below runs on the jobs worker (the flash-hop block): flash, never here */
        const bool hop = hop_open();
        const esp_err_t be = hop ? stage_begin(&st, (int)size, ver, sha) : ESP_ERR_INVALID_STATE;
        if (be == ESP_OK) {
            char path[sizeof P_FIRMWARE + ORB_STUDIO_FW_MAX];
            snprintf(path, sizeof path, "%s%s", P_FIRMWARE, ver);
            fw_fetch_t f = { .st = st, .size = size };
            c = call(s_cli, ORB_HTTPS_GET, path, NULL, 0, fw_sink, &f);
            if (orb_ota_stage_answered(st))
                sentence = orb_ota_stage_why(st);     /* the ladder refused while the body ran */
            else if (c.status == 404)
                sentence = orb_studio_core_word("orb.link.work-gone");
            else if (c.ok && (c.status == 429 || c.status == 503))
                busy = true;                          /* not a 200: fw_sink fed the ladder nothing */
            else if (c.status != 200)
                sentence = orb_studio_core_word("orb.link.work-site-refused");
            else if (f.declared_bad)                  /* not the size offered: not one byte fed */
                sentence = orb_studio_core_word("orb.link.work-damaged");
            else if (f.broke)                         /* the session ended under the body */
                sentence = orb_studio_core_word("orb.link.work-broke-off");
            else if (stage_finish(st) == ESP_OK)
                ok = true;
            else
                sentence = orb_ota_stage_why(st);
            stage_abort(st);                          /* release the ladder either way */
        } else if (st) {                              /* refused, with the answer already known */
            sentence = orb_ota_stage_why(st);
            stage_abort(st);
        } else {
            sentence = be == ESP_ERR_NO_MEM ? orb_studio_core_word("orb.link.work-no-memory")
                                            : orb_studio_core_word("orb.link.work-ota-busy");
        }
        hop_close();                                  /* the worker is the shell's again */
        if (!busy) break;
        const uint32_t wait = orb_studio_core_dl_busy_ms(c.ok, c.status, c.ra, tries, esp_random());
        if (!wait) break;                             /* the tries are spent: still busy */
        ESP_LOGI(TAG, "firmware %s: the site is busy (%d); trying again in %u ms", ver, c.status,
                 (unsigned)wait);
        if (!nap(wait)) break;                        /* the session ended while it waited */
    }
    orb_io_heavy_end();
    if (busy) {
        ESP_LOGW(TAG, "firmware %s: %s; offered again at the next session", ver,
                 orb_studio_core_word("orb.link.work-site-busy"));
        return FW_BUSY;                               /* nothing final reported (the caller's) */
    }
    if (!ok && !sentence) sentence = orb_studio_core_word("orb.link.work-damaged");
    if (ok && hold) return FW_STAGED;                /* D53: the caller owns report and restart */
    if (id) (void)work_report(id, ok, sentence, false);
    else if (!ok) ESP_LOGW(TAG, "the offered firmware did not land: %s", sentence);
    if (ok) {
        ESP_LOGI(TAG, "firmware %s staged from the site; the orb restarts into it", ver);
        (void)orb_jobs_reboot_soon("site firmware update");   /* F5: only ever after a good finish */
    }
    return ok ? FW_STAGED : FW_FAILED;
}

/* D53, approved firmware: the site's download request was the yes, so nothing asks before the
 * bytes land. The glass shows the 10 s restart notice only AFTER the image finished staging —
 * before the first byte the item was cancellable without touching flash, and a cancel at the
 * notice takes the staged slot back through the hop. When the slot will not go back the item
 * is refused with the OTA-busy sentence, no restart is armed, and the session goes on: the
 * stage then belongs to the next boot, loudly logged, which is what the site approval covered. */
static bool run_fw_work_approved(const orb_studio_delivery_t *dv, bool *staged)
{
    if (orb_confirm_would_busy()) {            /* the notice needs the glass: ask nothing, stage
                                                * nothing — the next session brings it round */
        work_not_answered(dv);
        return session_on();
    }
    ESP_LOGI(TAG, "work %s: approved on the site; fetching firmware %s without asking",
             dv->id, dv->version);
    const int got = fetch_firmware(dv->version, dv->size, dv->sha256, dv->id, true);
    if (got == FW_BUSY) {                      /* a busy site is no answer: asked again */
        work_not_answered(dv);
        return session_on();
    }
    if (got != FW_STAGED) return session_on(); /* refused: fetch reported it under the id */
    const orb_confirm_t n = orb_confirm_ask(orb_studio_core_word("orb.link.fw-notice-title"),
                                            orb_studio_core_word("orb.link.fw-notice"),
                                            ORB_STUDIO_NOTICE_MS);
    const int notice = orb_studio_core_notice_verdict(n);
    ESP_LOGI(TAG, "work %s: approved on the site; the restart notice answered %s", dv->id,
             notice == ORB_STUDIO_NOTICE_GO ? "go"
               : notice == ORB_STUDIO_NOTICE_DECLINE ? "declined" : "deferred");
    if (notice == ORB_STUDIO_NOTICE_GO) {
        if (staged) *staged = true;
        (void)work_report(dv->id, true, NULL, false);
        (void)orb_jobs_reboot_soon("site firmware update");   /* armed only after the notice */
        return session_on();
    }
    if (unstage_fw() != ESP_OK) {
        ESP_LOGE(TAG, "work %s: the staged firmware would not go back; the next boot applies it",
                 dv->id);
        (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-ota-busy"), false);
        return session_on();
    }
    if (notice == ORB_STUDIO_NOTICE_DECLINE) {
        (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-cancelled"), true);
        return session_on();
    }
    work_not_answered(dv);                     /* DEFER: the glass refused the words mid-notice */
    return session_on();
}

/* One firmware item, and the session's own fetchable offer through the same door: F-D2 first
 * (not a byte before the order says strictly newer), then the glass, then the fetch. D53: an
 * approved item skips the glass question, not the order — and an item for the version running
 * now is the restart having already happened, so it is done, not a refusal. */
static bool run_fw_work(const orb_studio_delivery_t *dv, bool *staged)
{
    if (work_asked(dv->id)) return true;
    const orb_ver_order_t vo = orb_version_order(esp_app_get_description()->version, dv->version);
    if (vo == ORB_VER_IDENTICAL) {             /* already running: answered before the glass */
        (void)work_report(dv->id, true, NULL, false);
        return session_on();
    }
    if (vo != ORB_VER_NEWER) {
        (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-not-newer"), false);
        return session_on();
    }
    if (orb_studio_core_work_approved(dv)) return run_fw_work_approved(dv, staged);
    char body[ORB_CONFIRM_BODY_MAX + 1], sz[16];
    size_text(sz, sizeof sz, dv->size);
    orb_studio_core_word_fill(body, sizeof body, "orb.link.firmware",
                              "VERSION", dv->version, "{size}", sz, NULL, NULL);
    const char *wft = orb_studio_core_word("orb.link.firmware-title");
    /* F5 (v1.9.16c): the plain ask, not orb_confirm_ask_keep. The site's fetch parks the glass
     * only once its bytes start (orb_ota_stage_begin, ORB_OTA_SITE), long after this card is off,
     * so the LAN push's replay race does not arise here; the stager draws the same progress card. */
    const orb_confirm_t a = orb_confirm_ask(wft, body, ORB_CONFIRM_WAIT_MS);
    if (a == ORB_CONFIRM_YES) {
        const int got = fetch_firmware(dv->version, dv->size, dv->sha256, dv->id, false);
        if (got == FW_STAGED && staged) *staged = true;
        if (got == FW_BUSY) work_not_answered(dv);    /* a busy site is no answer: asked again */
        return session_on();
    }
    if (a == ORB_CONFIRM_NO) {                        /* the knob itself, turned: the one decline */
        (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-not-now"), true);
        return session_on();
    }
    if (a == ORB_CONFIRM_BAD) ESP_LOGE(TAG, "work %s: the glass refused the question's words", dv->id);
    work_not_answered(dv);                            /* timeout, busy glass, a refused ask */
    return session_on();
}

/* One app item: the rules first (newer, a slot, room), then the fetch, then the glass with the
 * container's OWN caps, then the install exactly as a session update takes it (F-D1's order:
 * nothing is installed a person at the orb did not allow). false = the session ended. */
static bool run_app_work(const orb_studio_delivery_t *dv)
{
    if (work_asked(dv->id)) return true;
    const orb_app_t *installed = orb_app_find_slug(dv->slug);
    if (installed) {
        const orb_ver_order_t vo = orb_version_order(installed->version, dv->version);
        /* D53: an item for the version already on the shelf is the install having already
         * happened: done, not a refusal, answered before the glass is touched. The manifest
         * stays dirty until the site's re-ask closes the row. */
        if (vo == ORB_VER_IDENTICAL) {
            orb_studio_core_holds_mark(&s_holds_dirty);
            (void)work_report(dv->id, true, NULL, false);
            return session_on();
        }
        if (vo != ORB_VER_NEWER) {
            (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-app-not-newer"), false);
            return session_on();
        }
    }
    if (!installed && orb_app_count() >= (size_t)ORB_APP_CAP) {
        (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-no-slot"), false);
        return session_on();
    }
    if ((uint64_t)free_kb() * 1024u < (uint64_t)dv->size + ST_CARD_SPARE) {
        (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-no-room"), false);
        return session_on();
    }
    if (dv->has_licence) {
        /* M1f (design §2.3): the item's licence is kept before the fetch. One that does not
         * verify, names another app, another account, or a withdrawn purchase costs the
         * item at once and nothing is fetched. No licence: the fetch goes on, and the
         * install refuses a paid file for want of one (a free file needs none). */
        char ls[ORB_LIC_SLUG_MAX + 1];
        orb_lic_rule_t why;
        const orb_lic_result_t lr = orb_lic_store_put(dv->licence, strlen(dv->licence), ls, &why);
        const char *lw = lr != ORB_LIC_OK || strcmp(ls, dv->slug) != 0
                             ? orb_lic_word("orb.lic.bad")
                             : why != ORB_LIC_RUN ? orb_lic_rule_word(why, ORB_LIC_FORM_SENTENCE) : NULL;
        licences_settle();
        if (lw) {
            (void)work_report(dv->id, false, lw, false);
            return session_on();
        }
    }
    char path[sizeof P_APP + ORB_STUDIO_REL_MAX];
    snprintf(path, sizeof path, "%s%s", P_APP, dv->release);      /* the release id, never the slug */
    const char *why = NULL;
    dl_ctx_t d;
    const int got = download(path, dv->size, dv->sha256, false, &d, &why);
    if (got == DL_END) return false;
    if (got == DL_GONE) {
        (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-gone"), false);
        return session_on();
    }
    if (got == DL_CARD) {                              /* the card's busy: nothing asked, next poll */
        ESP_LOGI(TAG, "work %s: %s; at the next poll", dv->id, why);
        return true;
    }
    if (got == DL_BUSY) {                              /* a busy site is no answer: asked again */
        work_not_answered(dv);
        return session_on();
    }
    if (got != DL_OK) {
        (void)work_report(dv->id, false, why ? why : orb_studio_core_word("orb.link.work-damaged"), false);
        return session_on();
    }
    char caps[128], hver[ORBAPP_VERSION_MAX];
    const int hc = staged_caps(d.aup, dv->slug, installed ? installed->version : NULL, hver, sizeof hver,
                               caps, sizeof caps);
    if (hc != ST_HDR_OK) {                             /* the file is not what was offered: no lie on the glass */
        dl_cancel(&d);
        (void)work_report(dv->id, false, staged_word(hc), false);
        return session_on();
    }
    char body[ORB_CONFIRM_BODY_MAX + 1];
    orb_studio_core_word_fill(body, sizeof body, installed ? "orb.link.update-app" : "orb.link.add-app",
                              "APPNAME", dv->slug, "VERSION", hver, "{caps}", caps);
    const char *title = orb_studio_core_word(installed ? "orb.link.update-app-title" : "orb.link.add-app-title");
    /* D53: an approved install is already yes — the glass shows the activity line, never a
     * question, and a turn cannot take it back. Everything above and below is untouched, the
     * staged header's slug, version and caps included. */
    const orb_confirm_t a = orb_studio_core_work_approved(dv) ? ORB_CONFIRM_YES
                                                              : orb_confirm_ask(title, body, ORB_CONFIRM_WAIT_MS);
    if (orb_studio_core_work_approved(dv))
        ESP_LOGI(TAG, "work %s: approved on the site; installing %s version %s with caps %s",
                 dv->id, dv->slug, hver, caps);
    if (a == ORB_CONFIRM_NO) {
        dl_cancel(&d);                                 /* the scratch goes, the card's app stays */
        (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-not-now"), true);
        return session_on();
    }
    if (a != ORB_CONFIRM_YES) {                        /* timeout, busy glass, refused words (F-D1, F7) */
        if (a == ORB_CONFIRM_BAD) ESP_LOGE(TAG, "work %s: the glass refused the question's words", dv->id);
        dl_cancel(&d);
        work_not_answered(dv);
        return session_on();
    }
    bool ok = false;
    const char *door = NULL;
    const esp_err_t ee = orb_app_upload_end(&d.aup, true, &door);
    dl_release();
    if (ee != ESP_OK && ee != ORB_APP_UPLOAD_KEPT) why = door ? door : orb_studio_core_word("orb.link.work-not-app");
    if (!why) {
        input_router_page_activity(NULL, false);
        if (orb_app_install_post(dv->slug, true, NULL, 0) != ESP_OK) why = orb_studio_core_word("orb.link.work-install-busy");
        else {
            job_wait();
            const char *err = orb_app_install_try_error();
            if (!strcmp(orb_app_install_try_stem(), dv->slug) && err && err[0])
                why = orb_app_install_try_why()[0] ? orb_app_install_try_why() : err;
            else ok = true;
        }
    }
    orb_studio_core_holds_mark(&s_holds_dirty);        /* the app list moved either way */
    (void)work_report(dv->id, ok, why, false);
    return session_on();
}

/* The session's own fetchable firmware offer, asked by prompt(): the same door, and its
 * result rides the next check-in's firmware string (a session offer carries no work id). x of
 * n is its place on the pill, the last step of the yes. FW_STAGED, FW_FAILED or FW_BUSY. */
static int offer_firmware(int x, int n)
{
    if (orb_version_order(esp_app_get_description()->version, s_upd.fw_version) != ORB_VER_NEWER) {
        ESP_LOGI(TAG, "the offered firmware %s is not newer than this one; not fetched", s_upd.fw_version);
        return FW_FAILED;
    }
    lock();
    orb_studio_sm_pause(&s_sm, now_us());              /* the idle timer does not run meanwhile */
    unlock();
    s_step_fw = true;
    s_step_more = 0;
    set_step(x, n);
    const int got = fetch_firmware(s_upd.fw_version, s_upd.fw_size, s_upd.fw_sha256, NULL, false);
    set_step(0, 0);
    s_step_fw = false;
    lock();
    orb_studio_sm_resume(&s_sm, now_us());
    unlock();
    return got;
}

/* A work answer's app and firmware items, each once: apps in the answer's order, firmware
 * last. Themes went through take_delivery already, wordlessly. One restart for the whole
 * answer (restart_owed), made after the firmware pass, also when the session ended under a
 * question: the apps already copied still load. */
static void run_work_items(void)
{
    lock();
    orb_studio_sm_pause(&s_sm, now_us());
    unlock();
    bool on = true, staged = false;
    for (int pass = 0; pass < 2 && on; pass++)
        for (int i = 0; i < s_work.n && on; i++) {
            const orb_studio_delivery_t *dv = &s_work.d[i];
            if (!dv->takeable) continue;
            const bool want = pass == 0 ? dv->k == ORB_STUDIO_K_APP : dv->k == ORB_STUDIO_K_FIRMWARE;
            if (!want) continue;
            s_recv_x = i + 1;
            s_recv_n = s_work.n;
            s_recv_pct = -1;
            s_recv_on = true;
            on = pass == 0 ? run_app_work(dv) : run_fw_work(dv, &staged);
            s_recv_on = false;                         /* worn or not: the pill is STUDIO again */
        }
    if (on) {
        lock();
        orb_studio_sm_resume(&s_sm, now_us());
        unlock();
    }
    const char *owed[1];
    restart_owed(orb_app_install_owed(owed, 1) > 0, staged);
}

static void prompt(void)
{
    char body[ORB_CONFIRM_BODY_MAX + 1];
    orb_studio_core_prompt(&s_upd, body, sizeof body);
    const bool fw_now = s_upd.fw && !s_upd.fw_cable;   /* OM F3: a firmware the orb can fetch */
    if (!s_upd.n && !fw_now) return;                   /* a cable firmware alone: the row says it */
    const orb_confirm_t a = orb_confirm_ask(orb_studio_core_word(s_upd.n ? "orb.link.updates-title"
                                                                         : "orb.link.firmware-title"),
                                            body, ORB_CONFIRM_WAIT_MS);
    if (a == ORB_CONFIRM_YES) {
        /* One press for the whole answer: the apps, then the firmware, then one restart. */
        const int steps = orb_studio_core_steps(s_upd.n, fw_now);
        ESP_LOGI(TAG, "update now: %d app%s%s (%d step%s, one restart)", s_upd.n, s_upd.n == 1 ? "" : "s",
                 fw_now ? (s_upd.n ? " and firmware" : " firmware") : "", steps, steps == 1 ? "" : "s");
        s_step_more = fw_now ? 1 : 0;
        const bool owed = s_upd.n ? run_update() : false;
        s_step_more = 0;
        const int fw = fw_now ? offer_firmware(steps, steps) : FW_FAILED;
        restart_owed(owed, fw == FW_STAGED);
    } else if (a == ORB_CONFIRM_NO) {
        /* Not now, said by the knob itself (a turn or a hold on the card): the site leaves these
         * versions out until a newer one exists or ask. Nothing else is a decline. */
        const orb_studio_report_t r = { .has_declined = true,
                                        .declined_fw = s_upd.fw ? s_upd.fw_version : NULL,
                                        .declined_apps = s_upd.a, .n_declined = s_upd.n };
        ESP_LOGI(TAG, "not now");
        (void)report(&r);
    } else {
        /* A timeout, another card on the glass, or (v1.9.9 bench B2) words the card refused: no
         * hand said no, so nothing is declined and the next session asks again. */
        if (a == ORB_CONFIRM_BAD) ESP_LOGE(TAG, "the update prompt's words were refused by the glass");
        ESP_LOGI(TAG, "the update prompt was not answered; asked again at the next session");
    }
}

/* v1.9.8: the last seed's failure, for the empty orb's landing (orb_studio_trouble); a plain
 * string written by the studio task and read whole by the LVGL task, at worst one tick stale. */
static char s_seed_trouble[64];

/* ---- B8: the seed (docs/specs/o3-extras-firmware.md §1) --------------------------------------------- */

static void seed_mark(uint16_t m)
{
    s_seed_mark = m;
    s_pend_seed = true;
    if (s_hooks.post_nvs) (void)s_hooks.post_nvs();
}

/* v1916 (app-platform-plan §72): one sentence of the words file with APPNAME filled in, for a step
 * that refuses by name. The studio task writes it and reads it whole before the next step runs. */
static char s_seed_word[ORB_LINK_NOTE_MAX + 1];

/* What the card holds of one seeded app, for the planner (v1916). No row is nothing; a row the
 * load rule does not hold is the owner's own app, and neither it nor its themes are ever touched;
 * a held row (BF8 §8.4) is the seed's to replace, unless the card's own stamp is strictly newer
 * than the offered one. The card row's version comes through orb_app_card_version, never through
 * orb_app_find_slug: that resolves the compiled tier first, so for the clock it is the firmware's
 * own row, not the card's, that it names. */
static int seed_have(const orb_studio_seed_app_t *a)
{
    if (!orb_app_card_has(a->slug)) return ORB_STUDIO_SEED_HAVE_NONE;
    if (!orb_app_card_held(a->slug)) return ORB_STUDIO_SEED_HAVE_OWNERS;
    int c = 0;
    const char *held = orb_app_card_version(a->slug);
    if (a->version[0] && held && held[0] && orb_version_cmp(held, a->version, &c) == 0 && c > 0)
        return ORB_STUDIO_SEED_HAVE_HELD_NEWER;
    return ORB_STUDIO_SEED_HAVE_HELD;
}

/* One seeded app (v1916), from its seed door into the app door, then the installer (K1-3's
 * signature check: the site serves the release-signed container). The container is held to its own
 * header before a byte is filed, exactly as a work app is (F-D1): it must name the slug the seed's
 * entry named, and over a held row it must not name an older version than the card's. i indexes
 * sd->apps; held says the row is the seed's own to replace. NULL on success. */
static const char *seed_app(const orb_studio_seed_t *sd, int i, bool held, bool *end)
{
    const orb_studio_seed_app_t *a = &sd->apps[i];
    char path[sizeof P_SEED_APP + 64];
    if (!orb_studio_core_seed_path(sd, a->sha256, path, sizeof path))
        return "the seed named a file this orb cannot fetch";
    dl_ctx_t d;
    const char *why = NULL;
    const int got = seed_fetch(path, a->size, a->sha256, false, &d, &why);
    if (got == DL_END) { *end = true; return "the session ended"; }
    if (got == DL_GONE) return "the site no longer offers the seed";
    if (got != DL_OK) return why ? why : "the download was damaged";
    char ver[ORBAPP_VERSION_MAX], caps[32];
    const int hc = staged_caps(d.aup, a->slug, NULL, ver, sizeof ver, caps, sizeof caps);
    if (hc != ST_HDR_OK) { dl_cancel(&d); return staged_word(hc); }   /* another app: never filed */
    int c = 0;
    const char *here = held ? orb_app_card_version(a->slug) : NULL;
    if (here && here[0] && ver[0] && orb_version_cmp(here, ver, &c) == 0 && c > 0) {
        dl_cancel(&d);                    /* the card's copy is newer: the seed's goes, it stays */
        orb_studio_core_word_fill(s_seed_word, sizeof s_seed_word, "orb.link.seed-newer",
                                  "APPNAME", a->slug, NULL, NULL, NULL, NULL);
        return s_seed_word;
    }
    const char *door = NULL;
    const esp_err_t ee = orb_app_upload_end(&d.aup, true, &door);
    dl_release();
    if (ee != ESP_OK && ee != ORB_APP_UPLOAD_KEPT) return door ? door : "not a valid app file";
    input_router_page_activity(NULL, false);
    if (orb_app_install_post(a->slug, true, NULL, 0) != ESP_OK) return "the orb is busy with another install";
    job_wait();
    const char *err = orb_app_install_try_error();
    if (!strcmp(orb_app_install_try_stem(), a->slug) && err && err[0])
        return orb_app_install_try_why()[0] ? orb_app_install_try_why() : err;
    return NULL;
}

/* One seeded theme (v1916), from its seed door into the store door: the hub send's road, and the
 * hash is what makes the filing legal. A different theme of that name already on the card is the
 * owner's and is kept. The file's own stem must name the app the seed's entry named — the committed
 * id is "<slug>-<token>-<hex12>" — or nothing is chosen and the run says so; the file stays filed.
 * wear (slot 0, the seed's own design) then posts it: the store job wears it for its app, and no
 * reboot is asked for here. A slot-1 theme is only filed, never posted (orb_net.c's ?keep=1).
 * NULL on success; *note a sentence that rides an ok. */
static const char *seed_theme(const orb_studio_seed_t *sd, int i, int k, bool wear, bool *end, const char **note)
{
    const orb_studio_seed_app_t *a = &sd->apps[i];
    const orb_studio_seed_file_t *f = &a->themes[k];
    char path[sizeof P_SEED_THEME + 64];
    if (!orb_studio_core_seed_path(sd, f->sha256, path, sizeof path))
        return "the seed named a file this orb cannot fetch";
    dl_ctx_t d;
    const char *why = NULL;
    const int got = seed_fetch(path, f->size, f->sha256, true, &d, &why);
    if (got == DL_END) { *end = true; return "the session ended"; }
    if (got == DL_GONE) return "the site no longer offers the seed";
    if (got != DL_OK) return why ? why : "the download was damaged";
    const char *door = NULL;
    char committed[ORB_THEME_HANDLE_MAX + 1] = "";
    const esp_err_t ee = orb_theme_upload_end(&d.tup, false, &door, committed);
    dl_release();
    if (ee == ORB_THEME_UPLOAD_E_DUP) { *note = "a theme with that name is already on this orb"; return NULL; }
    if (ee != ESP_OK && ee != ORB_THEME_UPLOAD_KEPT) return door ? door : "not a valid theme file";
    const size_t sl = strlen(a->slug);
    if (strncmp(committed, a->slug, sl) != 0 || committed[sl] != '-')
        return orb_studio_core_word("orb.link.seed-theme-other-app");
    if (!wear) return NULL;                              /* filed, not chosen: slot 1's rule */
    esp_err_t pe = orb_theme_post_bundle(committed);
    for (int w = 0; pe == ESP_ERR_INVALID_STATE && w < 40; w++) {
        vTaskDelay(pdMS_TO_TICKS(250));
        pe = orb_theme_post_bundle(committed);
    }
    if (pe != ESP_OK) return "it is on the card, but the orb could not store it";
    job_wait();
    if (!strcmp(orb_theme_try_id(), committed) && orb_theme_try_why()[0]) return orb_theme_try_why();
    return NULL;
}

/* BF13: the order goes (the radio task erases its record): it was met, or cannot be. */
static void order_clear(const char *why)
{
    lock();
    const bool had = s_order.kind != ORB_STUDIO_ORDER_NONE;
    memset(&s_order, 0, sizeof s_order);
    memset(&s_order_apps, 0, sizeof s_order_apps);   /* v1916: the list goes with the order */
    unlock();
    ESP_LOGI(TAG, "seed order: %s%s", why, had ? "" : " (none was held this boot)");
    s_pend_order = true;
    if (s_hooks.post_nvs) (void)s_hooks.post_nvs();
}

/* The clock the seed must never overwrite (o3-extras §1.2): a card row named clock — BF8 §8.4:
 * one the load rule holds (unsigned, unchecked, stale) is not the owner's and counts as none. */
static bool seed_has_clock(void)
{
    return orb_app_card_has(ST_SEED_SLUG) && !orb_app_card_held(ST_SEED_SLUG);
}

enum { SEED_R_DONE = 0, SEED_R_FAIL, SEED_R_END };

/* A seed was offered (the site holds this orb's seed as pending after a claim or a takeover, or
 * the cable ordered one). Never over a clock this seed did not bring; v1916 (§72) it may bring the
 * site's default apps too, and the core's plan says which files are still owed against the resume
 * mark. One report (none from SEED's doors, which hold no key to report with). DONE (nothing left
 * to do: the order, if any, is cleared), FAIL (try again at a later boot: the steps done stay
 * done), END. */
static int run_seed(const orb_studio_seed_t *sd)
{
    int have[ORB_STUDIO_SEED_APPS_MAX], kept[ORB_STUDIO_SEED_APPS_MAX];
    orb_studio_seed_step_t steps[ORB_STUDIO_SEED_STEPS_MAX];
    char note_buf[128];                 /* the report's ok-sentence; note is the pointer into it */
    if (!sd->on) return SEED_R_DONE;    /* nothing offered: nothing to do or report */
    for (int i = 0; i < ORB_STUDIO_SEED_APPS_MAX; i++) have[i] = seed_have(&sd->apps[i]);
    const int n = orb_studio_core_seed_steps(sd, have, s_seed_mark, steps, kept);
    orb_studio_core_seed_note(sd, kept, note_buf, sizeof note_buf);
    const char *note = note_buf[0] ? note_buf : NULL;
    const char *why = NULL, *tnote = NULL;
    bool end = false;
    if (n == 0) {
        ESP_LOGI(TAG, "seed: nothing this orb does not owe%s", note ? "; nothing fetched" : "");
    } else {
        uint64_t need = 0;
        for (int i = 0; i < n; i++)
            need += steps[i].kind == ORB_STUDIO_STEP_APP
                        ? sd->apps[steps[i].app].size
                        : sd->apps[steps[i].app].themes[steps[i].slot].size;
        uint64_t total = 0;
        orb_sd_space(&total, NULL);
        if (!s_alone) {
            lock();
            orb_studio_sm_pause(&s_sm, now_us());      /* the idle timer does not run meanwhile */
            unlock();
        }
        if (total == 0) why = "there is no card in the orb";
        else if ((uint64_t)free_kb() * 1024u < need + ST_CARD_SPARE) why = "not enough room on the card";
        ESP_LOGI(TAG, "seed: %s %d file%s (%u B)", sd->full ? "the apps:" : "the clock:", n,
                 n == 1 ? "" : "s", (unsigned)need);
        char gnote[ORB_LINK_NOTE_MAX + 1];       /* the glass's line; note is the report's */
        for (int x = 0; !why && x < n; x++) {
            const orb_studio_seed_step_t *st = &steps[x];
            const orb_studio_seed_app_t *a = &sd->apps[st->app];
            const int b = orb_studio_core_seed_app_index(a->slug);
            set_step(x + 1, n);
            snprintf(gnote, sizeof gnote,
                     sd->full ? ORB_STUDIO_W_SEED_GETTING_APPS : ORB_STUDIO_W_SEED_GETTING, x + 1, n);
            orb_link_badge_note(gnote, 8000);
            input_router_page_activity(NULL, false);
            if (st->kind == ORB_STUDIO_STEP_APP) {
                why = seed_app(sd, (int)st->app, have[st->app] == ORB_STUDIO_SEED_HAVE_HELD, &end);
                if (!why) {
                    seed_mark(s_seed_mark | ORB_STUDIO_SEED_MK_APP(b));   /* a later try owes only its themes */
                    orb_studio_core_holds_mark(&s_holds_dirty);   /* BF35: an app is now on the card */
                    ESP_LOGI(TAG, "seed: %s %s installed", a->slug, a->version);
                }
            } else {
                const bool wear = st->kind == ORB_STUDIO_STEP_WEAR;
                const orb_studio_seed_file_t *f = &a->themes[st->slot];
                why = seed_theme(sd, (int)st->app, (int)st->slot, wear, &end, &tnote);
                if (!why) {
                    seed_mark(s_seed_mark | ORB_STUDIO_SEED_MK_THEME(b, st->slot));
                    orb_studio_core_holds_mark(&s_holds_dirty);   /* BF35: a theme is now on the card */
                    ESP_LOGI(TAG, "seed: \"%s\" %s for %s", f->name[0] ? f->name : "(cable)",
                             wear ? "worn" : "filed", a->slug);
                }
            }
        }
        set_step(0, 0);
        if (!s_alone) {
            lock();
            orb_studio_sm_resume(&s_sm, now_us());
            unlock();
        }
    }
    if (end) return SEED_R_END;                         /* no session to report in: the next one */
    if (!why) {
        seed_mark(0);
        order_clear("the seed is done");
    } else {
        ESP_LOGW(TAG, "seed: %s", why);
    }
    /* v1916: why can now be a whole words-file sentence (s_seed_word, ORB_LINK_NOTE_MAX), which
     * the 64-byte landing cannot hold; the precision makes the truncation the deliberate one and
     * quiets -Werror=format-truncation, the way orb_stage's 96-byte headroom does. */
    snprintf(s_seed_trouble, sizeof s_seed_trouble, "%.63s", why ? why : "");   /* v1.9.8: the empty landing */
    if (!s_anon) {
        /* BF20 (§20): with the holdings, the way a delivery reports: after a factory reset this
         * is the first thing the orb says, and the site's picture of it starts here. */
        orb_studio_holds_t hd;
        holds_of(&hd, true);
        const orb_studio_report_t r = { .has_seed = true, .seed_ok = why == NULL,
                                        .seed_sentence = why ? why : (note ? note : tnote), .holds = &hd };
        (void)report(&r);
    }
    const char *owed[1];
    if (!why && orb_app_install_owed(owed, 1) > 0) {
        if (!s_anon) orb_studio_owe_session();
        ESP_LOGI(TAG, "seed: %s load after a restart%s", sd->full ? "the apps" : "the clock",
                 s_anon ? "" : "; the session goes on after it");
        (void)orb_jobs_reboot_soon("site seed");
    }
    return why ? SEED_R_FAIL : SEED_R_DONE;
}

/* A client for SEED's origin with no Authorization: the seed doors serve public shelf bytes,
 * and the only fact about the orb that goes up is its firmware stamp, in x-orb-firmware (the
 * site answers from the seed registry for that firmware; orb-os-net v191-site's contract). */
static orb_https_t *client_anon(const char *origin)
{
    char ua[64];
    const char *fw = esp_app_get_description()->version;
    snprintf(ua, sizeof ua, "gorb-os/%s (studio)", fw);
    if (!internal_room()) return NULL;
    orb_https_t *h = orb_https_new(origin, ua, true, ST_TIMEOUT_MS);
    if (h && orb_https_set_header(h, ORB_STUDIO_SEED_FW_HEADER, fw) != ESP_OK) {
        orb_https_free(h);
        return NULL;
    }
    return h;
}

/* A seed with no session, on its own kept-open client: the linked order's check-in answer
 * carried it (cli holds the link's Authorization), or SEED's order (anon). The task's loop
 * runs this only while no session is up, so s_cli is free. */
static int seed_alone(const orb_studio_seed_t *sd, orb_https_t *cli, bool anon)
{
    if (!cli) {
        ESP_LOGW(TAG, "seed: no memory for the connection; at the next boot");
        return SEED_R_FAIL;
    }
    s_cli = cli;
    s_anon = anon;
    s_alone = true;
    lock();
    orb_studio_sm_init(&s_csm);
    s_csm.state = ORB_STUDIO_POLLING;                  /* the failure run alone */
    unlock();
    const int r = run_seed(sd);
    s_alone = false;
    s_anon = false;
    lock();
    orb_studio_sm_stop(&s_csm, ORB_STUDIO_END_NONE);
    unlock();
    orb_https_free(s_cli);
    s_cli = NULL;
    return r;
}

/* BF13: the order, at this boot's first lease, once. A linked one is one check-in now (its answer
 * may carry the seed); an unlinked one fetches from SEED's origin. */
static void checkin(void);
static void run_order(void)
{
    /* v1916 (v1916-seed-3): both copies are PSRAM statics - neither an order nor its app list
     * belongs on this task's stack, which is measured for the fetches, not for the seed's list. */
    EXT_RAM_BSS_ATTR static orb_studio_order_t o;
    EXT_RAM_BSS_ATTR static orb_studio_order_apps_t apps;
    lock();
    const bool ok = orb_studio_core_order_boot(&s_order);
    o = s_order;
    apps = s_order_apps;                            /* v1916: the list beside it, one lock */
    unlock();
    if (!ok) return;
    s_pend_order = true;                                /* this boot's try, counted first */
    if (s_hooks.post_nvs) (void)s_hooks.post_nvs();
    ESP_LOGI(TAG, "seed order: %s, try %u of %d", o.kind == ORB_STUDIO_ORDER_LINKED ? "linked" : "from the cable",
             (unsigned)o.tries, ORB_STUDIO_ORDER_TRIES);
    if (o.kind == ORB_STUDIO_ORDER_LINKED) {
        if (!orb_studio_linked()) { order_clear("the orb is no longer linked"); return; }
        s_order_checkin = true;
        checkin();
        s_order_checkin = false;
        return;
    }
    EXT_RAM_BSS_ATTR static orb_studio_seed_t sd;
    orb_studio_core_order_seed(&o, apps.n ? &apps : NULL, &sd);   /* v1916: the cable's whole seed */
    (void)seed_alone(&sd, client_anon(o.origin), true);
}

/* ---- the session (§9.2) ------------------------------------------------------------------------ */

/* SV 2a: wakes this task from any other (the wake channel's holds and its switch). */
static void kick_task(void)
{
    if (s_task) xTaskNotifyGive(s_task);
}

/* SV 2a (orb-os-net docs/specs/services-design.md §5.2): a session or check-in answer's `wait`,
 * handed to the wake channel and kept across a restart (the radio task writes it on a change). */
static void site_wait(bool wait)
{
    if (wait != s_wake_site) {
        s_wake_site = wait;
        s_pend_wake = true;
        if (s_hooks.post_nvs) (void)s_hooks.post_nvs();
    }
    orb_reach_site_says(wait);
}

static void session_close(void)
{
    orb_link_badge_studio_close();      /* BF37 (v192 §7): the window's close hook. Said on every
                                         * idle poll of the task loop and it is a cheap look at
                                         * an empty flag when no window stood: a sentence still
                                         * on the card when the window ends comes down with it,
                                         * and a relink's handover that re-opens a moment later
                                         * says it once more for the new window. */
    if (s_cli) {
        orb_https_free(s_cli);
        s_cli = NULL;
    }
    wipe(&s_link, sizeof s_link);
    set_step(0, 0);
}

static void stop_for(int why)
{
    lock();
    orb_studio_sm_stop(&s_sm, why);
    unlock();
}

/* What the session's firmware offer is, said truly (v1.9.9 bench B2 logged "it needs the cable"
 * for an offer the orb then fetched over Wi-Fi). */
static void say_fw_offer(void)
{
    if (!s_upd.fw) return;
    if (s_upd.fw_cable) ESP_LOGI(TAG, "firmware %s is out; it needs the cable (/setup)", s_upd.fw_version);
    else ESP_LOGI(TAG, "firmware %s is out; this orb can fetch it over Wi-Fi", s_upd.fw_version);
}

static void session_open(void)
{
    s_bad_logged = false;
    if (!orb_claim_link_get(&s_link)) { stop_for(ORB_STUDIO_END_UNLINKED); return; }
    if (!s_cli) s_cli = client_new(true);
    if (!s_cli) {
        ESP_LOGW(TAG, "studio mode: no memory for the connection");
        stop_for(ORB_STUDIO_END_NETWORK);
        return;
    }
    lock();
    const bool ask = s_sm.ask;
    unlock();
    orb_studio_holds_t h;
    holds_of(&h, true);              /* BF20 (§20): the site's picture starts whole */
    const int n = orb_studio_core_session_body(s_body, sizeof s_body, &h, ask);
    if (n < 0) { stop_for(ORB_STUDIO_END_REFUSED); return; }
    call_t c;
    const int v = session_call(ORB_HTTPS_POST, P_SESSION, s_body, n, NULL, NULL, &c);
    if (v != ORB_STUDIO_V_ANSWER) return;
    if (c.status != 200) {
        ESP_LOGW(TAG, "studio mode: the site refused the session (%d)", c.status);
        stop_for(ORB_STUDIO_END_REFUSED);
        return;
    }
    const int a = orb_studio_core_session(s_resp, s_resp_n, s_resp_over, ORB_APP_UPLOAD_MAX,
                                          ORB_THEME_UPLOAD_MAX, &s_upd);
    wipe(s_resp, sizeof s_resp);
    if (a == ORB_STUDIO_A_WORK) site_wait(s_upd.wait);   /* SV 2a */
    /* D54 (§0.18): the answer also says whether this site reads an app on every theme —
     * remembered for the next body only on an answer that works, so a site that stops
     * saying it stops getting the key. RAM only, never stored. */
    if (a == ORB_STUDIO_A_WORK) s_theme_app = s_upd.accepts_theme_app;
    s_fresh_handover = false;                        /* the new token answered: the handover is over */
    lock();
    orb_studio_sm_opened(&s_sm, now_us(), esp_random());
    unlock();
    ESP_LOGI(TAG, "studio mode: in session");
    orb_link_badge_studio_open(ORB_STUDIO_LINK_NOTE);   /* BF37 (v192 §7): the window's open hook,
                                                         * said once a session, on the answer that
                                                         * opened it - never on the ask. The word
                                                         * is ruling 5's sentence (orb.link.
                                                         * studio-on-15), shown for the note
                                                         * family's 8 s (v1.9.5, bench A3: it no
                                                         * longer stands for the window; the
                                                         * STUDIO pill does). A window opened from
                                                         * the top row, the service page, the cable
                                                         * claim or a handover's re-open all say it
                                                         * through this one line. */
    if (s_forget_after) { forget_now(); return; }    /* B12: forgetWifi, once the site heard the token */
    if (a == ORB_STUDIO_A_BAD) {
        ESP_LOGW(TAG, "studio mode: the session answer broke a rule; no prompt this session");
        s_bad_logged = true;
        return;
    }
    licences_take(&s_upd);                           /* M1f: before any update of a paid app */
    site_name(s_upd.has_name, s_upd.name);
    take_move(s_upd.has_move, s_upd.move);             /* SM: the session answer may order it */
    if (s_upd.seed.on) (void)run_seed(&s_upd.seed);
    if (!session_on()) return;
    say_fw_offer();
    prompt();
    report_owed();                                   /* §5(a): the owed report rides the open, once its own work is done */
}

/* v1.9.16 bench round 2 (R1b prep): the site learned an uninstall only at the next session's
 * open or the daily check-in, so My orbs listed an app the orb no longer had. A pushed change
 * is paid at the next session poll, over the session's own connection, by the holds-only
 * report the check-in already sends (BF35): `{"holds":{...}}`, the report door's grammar. */
/* v1.9.16d W7: a push that did not go is armed again at the core's pace (a busy card 5 s apart,
 * a failed call 30/60/120 s), not dropped: the bench's Clock install from Orb Manager met the card
 * held by the theme upload that followed it, the report was dropped, and the site never heard of
 * Clock until a session. Past the core's tries the session or the check-in pays it. */
static void holds_push_again(bool card_busy)
{
    const unsigned tries = s_holds_tries;
    const uint32_t in_s = orb_studio_core_holds_retry_s(card_busy, tries);
    if (!in_s) {
        ESP_LOGW(TAG, "holds changed: not reported after %u tries; the next session or check-in carries it",
                 tries);
        return;
    }
    s_holds_tries = tries + 1;
    s_holds_push_at = now_us() + (int64_t)in_s * 1000000;
    s_holds_push = true;
    if (!card_busy || tries == 0)
        ESP_LOGI(TAG, "holds changed: %s; reporting in %u s",
                 card_busy ? "the card is busy (an upload or a store holds it)" : "the report did not go",
                 (unsigned)in_s);
}

static void holds_push_in_session(void)
{
    if (!s_holds_push || !orb_studio_core_holds_owed(&s_holds_dirty)) { s_holds_push = false; return; }
    if (now_us() < s_holds_push_at) return;
    s_holds_push = false;
    orb_studio_holds_t h;
    holds_of(&h, true);
    if (h.n_themes < 0) { holds_push_again(true); return; }   /* W7: a card that will not list */
    const orb_studio_report_t r = { .holds = &h };
    const int v = report(&r);                        /* folds s_holds_dirty on a 204 */
    const bool paid = v == ORB_STUDIO_V_ANSWER && !s_holds_dirty;
    ESP_LOGI(TAG, "holds changed: reported in session %s (apps=%u)",
             paid ? "whole" : "for later", (unsigned)h.n_apps);
    if (paid) { s_holds_tries = 0; s_rtc_holds = 0; }
    else holds_push_again(false);
}

/* ...and outside a session: one dial that carries only the report, the check-in's way (its
 * client, its link read, its wipe), on the studio task, with the wake channel held for it. */
static void holds_push_dial(void)
{
    s_holds_push = false;
    if (!orb_studio_core_holds_owed(&s_holds_dirty)) return;
    if (!orb_studio_linked()) return;                /* unlinked: the site is owed nothing */
    if (!s_hooks.leased || !s_hooks.leased() || !orb_claim_link_get(&s_link)) {
        holds_push_again(false);                     /* W7: no network or link read now */
        return;
    }
    /* W7: the card first, before a client is built for nothing: an upload or a store holding it
     * (the bench's theme upload right after an app install) is a wait, not a drop */
    orb_studio_holds_t hd;
    holds_of(&hd, true);
    if (hd.n_themes < 0) { wipe(&s_link, sizeof s_link); holds_push_again(true); return; }
    orb_https_t *h = client_new(false);
    if (!h) { wipe(&s_link, sizeof s_link); holds_push_again(false); return; }
    {
        const orb_studio_report_t rr = { .holds = &hd };
        const int rn = orb_studio_core_report_body(s_body, sizeof s_body, &rr);
        const call_t rc = rn < 0 ? (call_t){ 0 } : call(h, ORB_HTTPS_POST, P_REPORT, s_body, rn, NULL, NULL);
        const bool paid = rc.status == 204 || rc.status == 404;
        orb_studio_core_holds_fold(&s_holds_dirty, true, paid);
        ESP_LOGI(TAG, "holds changed: reported %s (%d; apps=%u)", paid ? "whole" : "for later",
                 rc.status, (unsigned)hd.n_apps);
        if (paid) { s_holds_tries = 0; s_rtc_holds = 0; }
        else if (rn >= 0) holds_push_again(false);   /* a body that cannot be built will not fit later */
    }
    orb_https_free(h);
    wipe(s_resp, sizeof s_resp);
    wipe(&s_link, sizeof s_link);
}

static void session_poll(void)
{
    orb_claim_move_report_kick();                    /* BF §16: an owed move report rides the poll */
    call_t c;
    const int v = session_call(ORB_HTTPS_GET, P_WORK, NULL, 0, NULL, NULL, &c);
    if (v != ORB_STUDIO_V_ANSWER) return;
    int a = ORB_STUDIO_A_NONE;
    if (c.status == 200) a = orb_studio_core_work(s_resp, s_resp_n, s_resp_over, ORB_THEME_UPLOAD_MAX,
                                                  ORB_APP_UPLOAD_MAX, ORB_STUDIO_FW_IMG_MAX, &s_work);
    else if (c.status != 204) a = ORB_STUDIO_A_BAD;
    wipe(s_resp, sizeof s_resp);
    if (a == ORB_STUDIO_A_END) {
        ESP_LOGI(TAG, "studio mode: the owner ended the session on the site");
        stop_for(ORB_STUDIO_END_SITE);
        return;
    }
    if (a == ORB_STUDIO_A_BAD && !s_bad_logged) {
        ESP_LOGW(TAG, "studio mode: a work answer broke a rule (%d); ignored whole", c.status);
        s_bad_logged = true;
    }
    if (a == ORB_STUDIO_A_WORK) site_name(s_work.has_name, s_work.name);
    if (a == ORB_STUDIO_A_WORK) take_move(s_work.has_move, s_work.move);   /* SM */
    if (a == ORB_STUDIO_A_WORK) {
        /* BF7: before any download, the glass says what is coming, once per id */
        char card[ORB_LINK_NOTE_MAX + 1];
        if (orb_studio_core_arrivals(&s_arrive, &s_work, card, sizeof card) > 0) {
            ESP_LOGI(TAG, "arriving: %s", card);
            orb_link_badge_note(card, 3000);
        }
        for (int i = 0; i < s_work.n; i++) {
            const int k = s_work.d[i].k;
            if (k == ORB_STUDIO_K_APP || k == ORB_STUDIO_K_FIRMWARE)
                continue;                            /* OM F3: the next loop's, each with a yes */
            s_recv_x = i + 1;
            s_recv_n = s_work.n;
            s_recv_pct = -1;
            s_recv_on = s_work.d[i].takeable;
            const bool on = take_delivery(&s_work.d[i]);
            s_recv_on = false;                       /* worn or not: the pill is STUDIO again */
            if (!on) return;
        }
        report_owed();                               /* §5(c): a failed post's report, retried in this same session, once */
        run_work_items();                            /* OM F3: the app and firmware items, each asked */
    }
    holds_push_in_session();                         /* R1b prep: an uninstall's news, now */
    lock();
    /* F4 (contract 4): a work session's poll that finds nothing waiting is its end: the work it
     * was opened for is done (taken in the polls before this one), so the pill comes off and the
     * wake channel goes back to holding its wait. An owner's session goes on. */
    const bool done = c.status == 204 && orb_studio_sm_idle_done(&s_sm);
    orb_studio_sm_polled(&s_sm, now_us(), esp_random());
    unlock();
    if (done) ESP_LOGI(TAG, "studio mode: the work is done; the session ends");
}

static void session_step(void)
{
    lock();
    const bool expired = orb_studio_sm_expire(&s_sm, now_us());
    const int st = s_sm.state;
    const bool due = orb_studio_sm_wait_ms(&s_sm, now_us()) == 0;
    unlock();
    if (expired) ESP_LOGI(TAG, "studio mode: 15 minutes with nothing sent; the session ends");
    if (st == ORB_STUDIO_OFF || !due) return;
    if (!s_hooks.leased || !s_hooks.leased()) {
        /* no network: a transport failure, judged as one */
        uint32_t wait = 0;
        lock();
        const int v = orb_studio_core_judge(&s_sm, false, 0, 0, 0, &wait);
        if (v == ORB_STUDIO_V_AGAIN) s_sm.next_us = now_us() + (int64_t)wait * 1000;
        unlock();
        return;
    }
    if (st == ORB_STUDIO_OPENING) session_open();
    else session_poll();
}

/* ---- the check-in (§9.6) ----------------------------------------------------------------------- */

static const char *reset_word(void)
{
    switch (esp_reset_reason()) {
    case ESP_RST_POWERON:  return "poweron";
    case ESP_RST_PANIC:    return "panic";
    case ESP_RST_BROWNOUT: return "brownout";
    case ESP_RST_INT_WDT: case ESP_RST_TASK_WDT: case ESP_RST_WDT: return "wdt";
    case ESP_RST_SW:       return "sw";
    default:               return "other";
    }
}

/* SH (orb-os-net sh-design §10): the day's face time per gathered theme, for the check-in. */
EXT_RAM_BSS_ATTR static int32_t s_face_s[ORB_STUDIO_THEMES_MAX];

/* F3: what one check-in came to. DONE: the site read it (any answer, or a 401's unlink). LATER:
 * it did not (a 429/503, the network, no client, no lease): s_ci_retry_at says when to try. */
enum { CI_DONE = 0, CI_LATER };
static int s_ci_out;                             /* the last check-in's outcome (this task) */

static void checkin(void)
{
    orb_claim_move_report_kick();                    /* BF §16: and the check-in */
    const int64_t now = now_us();
    /* Owner ruling R8 (2026-11-24): a linked orb checks in once a day whatever "Check for
     * updates" says (usage data rides it, R1); that setting only gates the update notice below. */
    if (!s_hooks.leased || !s_hooks.leased() || !orb_claim_link_get(&s_link)) {
        s_checkin_at = now + ST_CHECKIN_RETRY_US;
        s_ci_retry_at = now + (int64_t)ORB_STUDIO_CI_BUSY_MIN_MS * 1000;
        s_ci_out = CI_LATER;
        return;
    }
    orb_https_t *h = client_new(false);
    if (!h) {
        wipe(&s_link, sizeof s_link);
        s_checkin_at = now + ST_CHECKIN_RETRY_US;
        s_ci_retry_at = now + (int64_t)ORB_STUDIO_CI_BUSY_MIN_MS * 1000;
        s_ci_out = CI_LATER;
        return;
    }
    lock();
    const uint32_t gen = s_reach_gen;                /* F3: the newest push this body carries */
    unlock();
    orb_studio_holds_t hd;
    holds_of(&hd, true);   /* BF35 (v1.9.2 §4): the daily check-in is a holdings carrier too —
                            * the bench saw "Holds 0 apps" with the clock installed because this
                            * gathered without themes; the body builder omits themes honestly
                            * when the card will not list, and never prints a half-entry. */
    /* SH (sh-design §10): the held themes ride as holds.themes with the seconds each was on
     * the glass today (orb_face_time.c); a card that will not list carries no holds at all. */
    if (hd.n_themes >= 0) {
        orb_face_time_fill(s_themes, hd.n_themes, s_face_s);
        hd.face_s = s_face_s;
    }
    const orb_studio_telemetry_t t = {
        .on = orb_studio_telemetry_enabled(),   /* R1: the link's, and this call holds one */
        .uptime_s = (uint32_t)(now / 1000000),
        .resets = s_resets,
        .last_reset = reset_word(),
        .heap_min_kb = (uint32_t)(heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL) / 1024),
    };
    /* Wake 2b (wake2b-design §2.1): the reason of the last wake this orb obeyed, once: the
     * answer that read it clears it below (the switch rode in with holds_of). */
    char echo[ORB_REACH_REASON_MAX + 1];
    if (orb_reach_wake_echo(echo, sizeof echo)) hd.wake = echo;
    const int n = orb_studio_core_checkin_body(s_body, sizeof s_body, &hd, &t);
    /* One call. A wait the site asks for (429/503) or a transport failure moves the check-in
     * that far on rather than holding the task, so a Studio Mode press is never queued behind
     * it; the failure run (s_csm) lasts across those tries, and a third failure in a row gives
     * the day up. */
    if (s_csm.state == ORB_STUDIO_OFF) {
        orb_studio_sm_init(&s_csm);
        s_csm.state = ORB_STUDIO_POLLING;            /* the failure run alone */
    }
    const call_t c = n < 0 ? (call_t){ 0 } : call(h, ORB_HTTPS_POST, P_CHECKIN, s_body, n, NULL, NULL);
    uint32_t wait = 0;
    const int v = n < 0 ? ORB_STUDIO_V_END
                        : orb_studio_core_judge(&s_csm, c.ok, c.status, c.ra, esp_random(), &wait);
    if (v == ORB_STUDIO_V_AGAIN) {
        orb_https_free(h);
        wipe(s_resp, sizeof s_resp);
        wipe(&s_link, sizeof s_link);
        if (c.ok && (c.status == 429 || c.status == 503)) {
            /* F3 (contract 1): a busy site is waited out, max(Retry-After, the step), the step
             * doubling from 60 s to 30 min, and asked again until it answers. Every check-in
             * (the daily one, a reach flip's) waits behind the same gate. */
            wait = orb_studio_core_checkin_busy_ms(c.ra, &s_ci_busy);
            s_ci_gate = now_us() + (int64_t)wait * 1000;
            ESP_LOGI(TAG, "check-in: the site is busy (%d, Retry-After %u s); trying again in %u s",
                     c.status, (unsigned)c.ra, (unsigned)(wait / 1000));
        }
        s_checkin_at = now_us() + (int64_t)wait * 1000;
        s_ci_retry_at = s_checkin_at;
        s_ci_out = CI_LATER;
        return;
    }
    orb_studio_sm_stop(&s_csm, ORB_STUDIO_END_NONE);
    if (v == ORB_STUDIO_V_ANSWER) {
        /* F3: the site read this body. The busy run is over, and a reach push it carried (no
         * flip since it was built) is paid. */
        s_ci_busy = 0;
        s_ci_gate = 0;
        lock();
        if (s_reach_push && s_reach_gen == gen) s_reach_push = false;
        unlock();
    }
    if (v == ORB_STUDIO_V_ANSWER && hd.wake) orb_reach_wake_echo_sent(hd.wake);   /* the site read it */
    if (v == ORB_STUDIO_V_UNLINK) {
        wipe(s_resp, sizeof s_resp);
        if (key_refused(false)) {                     /* B12: the handover, once, else unlinked */
            orb_https_free(h);
            h = NULL;
            wipe(&s_link, sizeof s_link);
            s_checkin_at = now_us() + 5LL * 1000000;
            s_ci_out = CI_DONE;
            return;
        }
    } else if (v == ORB_STUDIO_V_ANSWER && c.status == 200) {
        s_fresh_handover = false;
        const int ca = orb_studio_core_checkin(s_resp, s_resp_n, s_resp_over, ORB_APP_UPLOAD_MAX,
                                               ORB_THEME_UPLOAD_MAX, &s_cupd);
        if (ca == ORB_STUDIO_A_WORK) site_wait(s_cupd.wait);   /* SV 2a; D54 (§0.18): the key list too */
        if (ca == ORB_STUDIO_A_WORK) s_theme_app = s_cupd.accepts_theme_app;
        if (s_forget_after) {
            orb_https_free(h);
            h = NULL;
            wipe(s_resp, sizeof s_resp);
            wipe(&s_link, sizeof s_link);
            forget_now();
            s_ci_out = CI_DONE;
            return;
        }
        if (ca == ORB_STUDIO_A_WORK) {
            lock();
            if (s_checkin_on) orb_studio_core_notice(&s_cupd, s_notice, sizeof s_notice);
            else s_notice[0] = '\0';                   /* R8: no update offer with the setting off */
            unlock();
            site_name(s_cupd.has_name, s_cupd.name);
            take_move(s_cupd.has_move, s_cupd.move);   /* SM: check-ins order it too */
            licences_take(&s_cupd);                    /* M1f: the daily re-check (refunds, the account) */
            ESP_LOGI(TAG, "check-in: %s", s_notice[0] ? s_notice : "nothing new");
            /* BF13: the seed rides the check-in (o3-extras §1.2's rules: never over a clock it did
             * not bring); an order whose check-in brought none has nothing left to wait for */
            if (s_cupd.seed.on) {
                EXT_RAM_BSS_ATTR static orb_studio_seed_t sd;
                sd = s_cupd.seed;
                (void)seed_alone(&sd, client_new(true), false);
            } else if (s_order_checkin) {
                order_clear("the site holds no seed for this orb");
            }
            /* F-D5: work waiting wakes exactly one session, and only the Check-for-updates
             * setting gates it (R8 keeps the daily dial itself unconditional). */
            if (s_checkin_on && s_cupd.work && !session_on()) {
                ESP_LOGI(TAG, "check-in: the site says work waits; opening one session");
                (void)orb_studio_start_work();         /* F4: it ends when the work is done */
            }
        } else {
            ESP_LOGW(TAG, "check-in: the answer broke a rule; ignored");
        }
        s_pend_resets = true;                          /* counted from this check-in on */
        if (s_hooks.post_nvs) (void)s_hooks.post_nvs();
        /* BF35 (v1.9.2 §4): the daily dial consumes the holds debt. A marked orb posts a
         * holds-only report through the existing report door inside THIS dial — not a new
         * dial, and h is still open, so it costs no handshake. A duplicate is idempotent by
         * contract. The check-in body itself carried the same gather, so a card that would
         * not list (n_themes < 0) owes nothing here; an unpaid debt (no answer, refused)
         * stays marked for the next dial or the next session's report. */
        if (orb_studio_core_holds_owed(&s_holds_dirty) && hd.n_themes >= 0) {
            const orb_studio_report_t rr = { .holds = &hd };
            const int rn = orb_studio_core_report_body(s_body, sizeof s_body, &rr);
            const call_t rc = rn < 0 ? (call_t){ 0 }
                          : call(h, ORB_HTTPS_POST, P_REPORT, s_body, rn, NULL, NULL);
            const bool paid = rc.status == 204 || rc.status == 404;   /* 404: the site has it */
            orb_studio_core_holds_fold(&s_holds_dirty, true, paid);
            ESP_LOGI(TAG, "check-in: marked change owed, holds re-reported %s (themes=%d apps=%u)",
                     paid ? "whole" : "for later", hd.n_themes, (unsigned)hd.n_apps);
        }
        /* v192 §5(b): and the owed delivery report rides this same dial, over the client the
         * check-in already opened — the bench's dead-Wi-Fi send comes off `Queued` here. */
        if (report_owed_over(h))
            ESP_LOGI(TAG, "check-in: owed report re-posted over the dial's own connection");
    }
    orb_https_free(h);
    wipe(s_resp, sizeof s_resp);
    wipe(&s_link, sizeof s_link);
    s_checkin_at = orb_studio_core_checkin_next(now_us(), esp_random());
    licence_restart_due();                           /* M1f: after the dial, never inside it */
    if (v == ORB_STUDIO_V_END) {
        /* the third network failure in a row: the day is given up (above), but a reach push
         * this was carrying is not - F3 asks again on the busy ladder */
        s_ci_retry_at = now_us() + (int64_t)orb_studio_core_checkin_busy_ms(0, &s_ci_busy) * 1000;
        s_ci_out = CI_LATER;
        return;
    }
    s_ci_out = CI_DONE;
}

/* ---- the task ----------------------------------------------------------------------------------- */

static uint32_t idle_wait_ms(void)
{
    lock();
    const bool on = s_sm.state != ORB_STUDIO_OFF;
    uint32_t w = on ? orb_studio_sm_wait_ms(&s_sm, now_us()) : UINT32_MAX;
    unlock();
    if (!on && s_checkin_at) {
        const int64_t at = s_checkin_at > s_ci_gate ? s_checkin_at : s_ci_gate;   /* F3: the gate */
        const int64_t left = at - now_us();
        const uint32_t c = left <= 0 ? 0 : left / 1000 > 0x7fffffff ? 0x7fffffffu : (uint32_t)(left / 1000);
        if (c < w) w = c;
    }
    if (s_order_due && w > 1000) w = 1000;          /* BF13: a lease is looked for each second */
    lock();
    const bool rp = s_reach_push;
    const int64_t ra = s_reach_at > s_ci_gate ? s_reach_at : s_ci_gate;   /* F3: the gate */
    unlock();
    /* F2: with no lease the push waits for one (orb_studio_on_lease wakes this task) */
    if (!on && rp && s_hooks.leased && s_hooks.leased()) {   /* a reach flip's check-in is due */
        const int64_t left = ra - now_us();
        const uint32_t c = left <= 0 ? 0 : (uint32_t)(left / 1000) + 1;
        if (c < w) w = c;
    }
    if (!on && s_holds_push) {                      /* R1b prep: the change's report is due */
        const int64_t left = s_holds_push_at - now_us();
        const uint32_t c = left <= 0 ? 0 : (uint32_t)(left / 1000) + 1;
        if (c < w) w = c;
    }
    return w;
}

/* Owner ruling 2026-12-02 (v1.9.16 bench round 2): the flip's one check-in, the ordinary one
 * (its body carries `reach`), on the studio task with the wake channel held. The daily check-in's
 * time is put back afterwards whatever this one did, so the flip never moves the day's schedule. */
static void reach_checkin_due(void)
{
    if (!s_hooks.leased || !s_hooks.leased()) return;   /* F2: no network yet; the lease kicks */
    lock();
    const bool due = s_reach_push && now_us() >= s_reach_at && now_us() >= s_ci_gate;
    if (due) { s_reach_push = false; s_reach_last = now_us(); }
    const bool boot = s_reach_boot;
    if (due) s_reach_boot = false;
    unlock();
    if (!due || !s_checkin_at || !orb_studio_linked()) return;
    const int64_t daily = s_checkin_at;
    if (boot) ESP_LOGI(TAG, "reachable remotely is on and the site has not said wait: checking in now");
    else ESP_LOGI(TAG, "reachable remotely changed: checking in now");
    orb_reach_hold(ORB_REACH_BY_STUDIO);
    checkin();
    const int r = s_ci_out;
    if (!session_on()) orb_reach_release(ORB_REACH_BY_STUDIO);
    s_checkin_at = daily;
    /* F3 (contract 1): a check-in the site did not read leaves the push owed, at the time the
     * check-in named (a 429's backoff, the network's 30/60 s); a flip meanwhile joins it, and the
     * body that finally goes carries the switch as it stands then. */
    if (r != CI_DONE && orb_studio_linked()) {
        lock();
        if (!s_reach_push) {
            s_reach_push = true;
            s_reach_at = s_ci_retry_at;
            s_reach_boot = boot;
        }
        const int64_t at = s_reach_at;
        unlock();
        const int64_t in = at - now_us();
        ESP_LOGI(TAG, "reachable remotely: the site has not heard it yet; asking again in %d s",
                 (int)(in > 0 ? in / 1000000 : 0));
    }
}

/* F14 (contract 2): the factory reset's one call, on this task (its PSRAM stack holds the TLS
 * handshake), the check-in's door (the link's token, client_new) with a 3 s timeout. Whatever it
 * comes to, the task does nothing more: the reboot is the caller's and comes within 3 s. */
static void reset_post(void)
{
    s_reset_ask = false;
    s_resetting = true;
    session_close();                                 /* a session's client goes first (stop_for ended it) */
    orb_reach_hold(ORB_REACH_BY_STUDIO);             /* one TLS connection at a time */
    if (!orb_claim_link_get(&s_link)) { s_reset_busy = false; return; }
    orb_https_t *h = client_new(false);              /* the check-in's door, at 3 s (s_reset_busy) */
    const call_t c = h ? call(h, ORB_HTTPS_POST, P_RESET, "{}", 2, NULL, NULL) : (call_t){ 0 };
    if (h) orb_https_free(h);
    wipe(s_resp, sizeof s_resp);
    wipe(&s_link, sizeof s_link);
    ESP_LOGW(TAG, "factory reset: the site %s (%d)", c.status == 204 ? "was told" : "could not be told", c.status);
    s_reset_busy = false;
}

static void studio_task(void *arg)
{
    (void)arg;
    orb_tls_mem_psram_for_me();                     /* this task's TLS sessions live in PSRAM */
    bool open = false;   /* this task has seen a session open: it owns that session's one off line */
    for (;;) {
        if (s_reset_ask) reset_post();               /* F14: before anything else this task does */
        if (s_resetting) { (void)ulTaskNotifyTake(pdTRUE, portMAX_DELAY); continue; }   /* the reboot */
        const uint32_t w = idle_wait_ms();
        /* SV 2a: the idle sleep is the wake channel's turn - it holds GET /wait while it may, and
         * returns on this task's notification exactly as the sleep did */
        if (w) orb_reach_run(w);
        if (s_reset_ask) continue;                   /* F14: the post first, on the next turn */
        if (s_order_due && !session_on() && s_hooks.leased && s_hooks.leased()) {
            s_order_due = false;                     /* BF13: once a boot (A13.4) */
            orb_reach_hold(ORB_REACH_BY_STUDIO);       /* SV 2a: one TLS connection at a time */
            run_order();
            if (!session_on()) orb_reach_release(ORB_REACH_BY_STUDIO);
        }
        if (s_owed && s_hooks.leased && s_hooks.leased()) {
            s_owed = false;
            (void)orb_studio_start(false);
        }
        if (session_on()) {
            open = true;                             /* a session is up: this task will say its end */
            orb_reach_hold(ORB_REACH_BY_STUDIO);       /* SV 2a: the wait closes for the session */
            session_step();
            if (session_on()) continue;              /* still in session: the next beat polls again */
        }
        /* One end, one line, on this task, whatever ended it: the idle time-out or a refusal inside
         * the step above (the state flips OFF within the studio task's own session_step), a site move,
         * or the menu's orb_studio_stop — which calls stop_for(ORB_STUDIO_END_MENU) from the menu's
         * task, so by the time this task wakes the session is already gone and no step ever ran the
         * end. Logging here, on the transition this task first sees, rather than only inside the
         * step's arms, is what gives the menu's leave its line and the reason; a handover's reopen
         * starts a fresh session whose end this same path reports once more. */
        if (open) {
            open = false;
            session_close();
            orb_reach_release(ORB_REACH_BY_STUDIO);    /* SV 2a: the session is over, whoever ended it */
            lock();
            const int why = s_sm.why;
            unlock();
            ESP_LOGI(TAG, "studio mode: off (%d)", why);
            if (s_reopen) {                          /* B12: the handover relinked it: go on */
                s_reopen = false;
                (void)orb_studio_start(false);
            }
            continue;
        }
        session_close();
        /* SV 2a: a session stopped from another task (the menu's Leave Studio Mode) never passes the
         * release above, so let the channel go here too (a release is idempotent) */
        orb_reach_release(ORB_REACH_BY_STUDIO);
        licence_restart_due();                       /* M1f: a session that moved a licence ended */
        if (s_checkin_at && now_us() >= s_checkin_at && now_us() >= s_ci_gate) {   /* F3: the gate */
            orb_reach_hold(ORB_REACH_BY_STUDIO);       /* SV 2a: and for the check-in and its seed */
            checkin();
            if (!session_on()) orb_reach_release(ORB_REACH_BY_STUDIO);
        }
        reach_checkin_due();                           /* owner 2026-12-02: a reach flip, told now */
        /* R1b prep: after the check-in, which pays the same debt when it is due */
        if (s_holds_push && now_us() >= s_holds_push_at) {
            orb_reach_hold(ORB_REACH_BY_STUDIO);       /* SV 2a: one TLS connection at a time */
            holds_push_dial();
            if (!session_on()) orb_reach_release(ORB_REACH_BY_STUDIO);
        }
    }
}

static bool task_up(void)
{
    if (s_task) return true;
    StackType_t *stk = heap_caps_malloc(ST_STACK, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    StaticTask_t *tcb = heap_caps_calloc(1, sizeof *tcb, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (stk && tcb) s_task = xTaskCreateStatic(studio_task, "orbstudio", ST_STACK, NULL, ST_PRIO, stk, tcb);
    if (!s_task) {
        heap_caps_free(stk);
        heap_caps_free(tcb);
    }
    return s_task != NULL;
}

/* ---- NVS ------------------------------------------------------------------------------------------ */

static uint8_t nvs_u8(nvs_handle_t h, const char *k, uint8_t def)
{
    uint8_t v = def;
    return nvs_get_u8(h, k, &v) == ESP_OK ? v : def;
}

/* A setting from the menu (LVGL task: internal stack, flash ok). ESP_OK once committed. */
static esp_err_t nvs_put_u8(const char *k, uint8_t v)
{
    nvs_handle_t h;
    esp_err_t e = nvs_open_from_partition(ST_NVS_PARTITION, ST_NVS_NAMESPACE, NVS_READWRITE, &h);
    if (e != ESP_OK) return e;
    e = nvs_set_u8(h, k, v);
    if (e == ESP_OK) e = nvs_commit(h);
    nvs_close(h);
    return e;
}

/* v1916: the seed's resume mark, u16 (the u8 pair above cannot hold one bit per seeded file). */
static uint16_t nvs_u16(nvs_handle_t h, const char *k, uint16_t def, bool *found)
{
    uint16_t v = def;
    const esp_err_t e = nvs_get_u16(h, k, &v);
    if (found) *found = e == ESP_OK;
    return e == ESP_OK ? v : def;
}

static esp_err_t nvs_put_u16(const char *k, uint16_t v)
{
    nvs_handle_t h;
    esp_err_t e = nvs_open_from_partition(ST_NVS_PARTITION, ST_NVS_NAMESPACE, NVS_READWRITE, &h);
    if (e != ESP_OK) return e;
    e = nvs_set_u16(h, k, v);
    if (e == ESP_OK) e = nvs_commit(h);
    nvs_close(h);
    return e;
}

static void nvs_put_str(const char *k, const char *v)
{
    nvs_handle_t h;
    if (nvs_open_from_partition(ST_NVS_PARTITION, ST_NVS_NAMESPACE, NVS_READWRITE, &h) != ESP_OK) return;
    const esp_err_t e = v ? nvs_set_str(h, k, v) : nvs_erase_key(h, k);
    if (e == ESP_OK || e == ESP_ERR_NVS_NOT_FOUND) (void)nvs_commit(h);
    nvs_close(h);
}

/* BF13: the order's record, written (o) or erased (NULL); ESP_OK once committed. The radio
 * task's, or init's (both flash-safe stacks).
 * v1916 (v1916-seed-3): the cable's app list rides with the order, in the SAME commit - a power
 * loss between the two writes cannot happen. `x` NULL or empty erases "seedapps" beside it, so a
 * SEED that brought no SEEDAPP line leaves no stale list behind. The apps record's buffer is the
 * file's static: 640 bytes do not belong on the radio task's stack. */
static esp_err_t order_put(const orb_studio_order_t *o, const orb_studio_order_apps_t *x)
{
    char rec[ORB_STUDIO_ORDER_REC_MAX + 1];
    size_t n = 0;
    if (o && !(n = orb_studio_core_order_write(o, rec, sizeof rec))) return ESP_ERR_INVALID_ARG;
    const size_t an = (o && x && x->n) ? orb_studio_core_order_apps_write(x, s_apps_rec, sizeof s_apps_rec) : 0;
    if (o && x && x->n && !an) return ESP_ERR_INVALID_ARG;   /* a list that will not fit is no order */
    nvs_handle_t h;
    esp_err_t e = nvs_open_from_partition(ST_NVS_PARTITION, ST_NVS_NAMESPACE, NVS_READWRITE, &h);
    if (e != ESP_OK) return e;
    e = o ? nvs_set_blob(h, ST_KEY_ORDER, rec, n) : nvs_erase_key(h, ST_KEY_ORDER);
    if (e == ESP_ERR_NVS_NOT_FOUND) e = ESP_OK;
    if (e == ESP_OK) {
        e = an ? nvs_set_blob(h, ORB_STUDIO_ORDER_APPS_KEY, s_apps_rec, an) : nvs_erase_key(h, ORB_STUDIO_ORDER_APPS_KEY);
        if (e == ESP_ERR_NVS_NOT_FOUND) e = ESP_OK;
    }
    if (e == ESP_OK) e = nvs_commit(h);
    nvs_close(h);
    return e;
}

/* v1916: the "seedapps" record, read. 1 it parsed into *apps, 0 there is none, -1 there is one
 * that cannot stand (torn, hostile, past the cap) and the caller erases it. The radio task's and
 * init's: the buffer is the file's static and the core parses it in place. */
static int order_apps_get(nvs_handle_t h, orb_studio_order_apps_t *apps)
{
    if (apps) memset(apps, 0, sizeof *apps);
    size_t n = 0;
    if (nvs_get_blob(h, ORB_STUDIO_ORDER_APPS_KEY, NULL, &n) != ESP_OK) return 0;   /* none */
    if (n < 1 || n > ORB_STUDIO_ORDER_APPS_REC_MAX) return -1;                      /* a shape no write makes */
    n = sizeof s_apps_rec;
    if (nvs_get_blob(h, ORB_STUDIO_ORDER_APPS_KEY, s_apps_rec, &n) != ESP_OK) return -1;
    if (orb_studio_core_order_apps_read(s_apps_rec, n, apps)) return 1;
    memset(apps, 0, sizeof *apps);
    return -1;
}

/* v192 §5: the owed report's blob, on the radio task's stack. NULL = no debt: erase the key,
 * and a key that was already gone is exactly the wanted state. */
static esp_err_t journal_put(const orb_studio_rpt_t *r)
{
    uint8_t rec[ORB_STUDIO_RPT_REC_MAX];
    size_t n = 0;
    if (r && !(n = orb_studio_core_rpt_rec_write(r, rec, sizeof rec))) return ESP_ERR_INVALID_ARG;
    nvs_handle_t h;
    esp_err_t e = nvs_open_from_partition(ST_NVS_PARTITION, ST_NVS_NAMESPACE, NVS_READWRITE, &h);
    if (e != ESP_OK) return e;
    e = r ? nvs_set_blob(h, ST_KEY_REPORT, rec, n) : nvs_erase_key(h, ST_KEY_REPORT);
    if (e == ESP_ERR_NVS_NOT_FOUND) e = ESP_OK;
    if (e == ESP_OK) e = nvs_commit(h);
    nvs_close(h);
    return e;
}

/* The order's record as stored: false when there is none (or none readable).
 * v1916 (v1916-seed-3): with `apps` non-NULL it takes the app list beside an UNLINKED order too,
 * and `*apps_bad` says a record is there that cannot stand - one that will not read, or one beside
 * a LINKED order, whose seed is the claim's check-in's - for the caller to erase. A caller that
 * asks only whether an order is held (the serial verb, on a read-only handle) passes NULL for both. */
static bool order_get(nvs_handle_t h, orb_studio_order_t *o, bool *garbage,
                      orb_studio_order_apps_t *apps, bool *apps_bad)
{
    char rec[ORB_STUDIO_ORDER_REC_MAX + 1];
    size_t n = sizeof rec;
    *garbage = false;
    if (apps_bad) *apps_bad = false;
    memset(o, 0, sizeof *o);
    const esp_err_t e = nvs_get_blob(h, ST_KEY_ORDER, rec, &n);
    if (e == ESP_ERR_NVS_NOT_FOUND) return false;
    if (e == ESP_OK && orb_studio_core_order_read(rec, n, ST_ALLOW_HTTP, o)) {
        if (apps) {
            const int ar = order_apps_get(h, apps);
            if (ar < 0 || (ar > 0 && o->kind != ORB_STUDIO_ORDER_UNLINKED)) {
                if (ar > 0) memset(apps, 0, sizeof *apps);
                if (apps_bad) *apps_bad = true;
            }
        }
        return true;
    }
    *garbage = true;
    return false;
}

void orb_studio_nvs_on_radio(void)
{
    if (s_pend_relink) {                             /* B12: before an unlink could erase it */
        s_pend_relink = false;
        s_relink_rc = orb_claim_relink_on_radio(&s_new_link, s_new_owed);
        wipe(&s_new_link, sizeof s_new_link);
        if (s_nvs_sem) xSemaphoreGive(s_nvs_sem);
    }
    if (s_pend_unlink) {
        s_pend_unlink = false;
        orb_claim_unlink_on_radio();
    }
    orb_lic_store_flush();                           /* M1f: the licences, when the mirror moved */
    if (s_pend_resets) {
        s_pend_resets = false;
        s_resets = 0;
        nvs_put_u8(ST_KEY_RESETS, 0);
    }
    if (s_pend_sitename_clear) {
        s_pend_sitename_clear = false;
        nvs_put_str(ST_KEY_SITENAME, NULL);
    }
    if (s_pend_name) {                               /* B11: the site's name, as POST /api/v1/name */
        s_pend_name = false;
        char nm[ORB_STUDIO_NAME_MAX + 1];
        snprintf(nm, sizeof nm, "%s", s_name_to);
        if (orb_net_name_set(nm) != ESP_OK)
            ESP_LOGW(TAG, "name: the site's name \"%s\" was refused by the orb; kept as it was", nm);
        nvs_put_str(ST_KEY_SITENAME, nm);           /* applied either way: not retried every poll */
    }
    if (s_pend_seed) {
        s_pend_seed = false;
        (void)nvs_put_u16(ST_KEY_SEEDMK, s_seed_mark);                        /* v1916: the real mark */
        nvs_put_u8(ST_KEY_SEED, (s_seed_mark & ORB_STUDIO_SEED_MK_APP(0)) ? 1 : 0);   /* the legacy mirror */
    }
    if (s_pend_wake) {                               /* SV 2a: the site's last word on waiting */
        s_pend_wake = false;
        nvs_put_u8(ST_KEY_WAKE, s_wake_site ? 1 : 0);
    }
    orb_reach_nvs_on_radio();                        /* wake 2b: the site's last refusal word */
    if (s_pend_order) {                              /* BF13: the order's record, or its erase */
        s_pend_order = false;
        lock();
        const orb_studio_order_t o = s_order;
        s_pend_apps = s_order_apps;                  /* v1916: the list with it, same lock */
        unlock();
        /* v1916: both keys, one commit; the snapshot is a static, not this task's stack */
        (void)order_put(o.kind == ORB_STUDIO_ORDER_NONE ? NULL : &o,
                        o.kind == ORB_STUDIO_ORDER_NONE ? NULL : (s_pend_apps.n ? &s_pend_apps : NULL));
    }
    if (s_pend_report) {                             /* v192 §5: the owed report, or its erase */
        s_pend_report = false;
        lock();
        const orb_studio_rpt_t rp = s_rpt;
        unlock();
        (void)journal_put(rp.dl_id[0] ? &rp : NULL);
        if (s_nvs_sem) xSemaphoreGive(s_nvs_sem);    /* the writer waits on this one */
    }
    if (s_pend_forget) {                             /* B12: forgetWifi */
        s_pend_forget = false;
        /* BF §12: the mark first. A cut between the two leaves the network (as before), never
         * a mark that would forget the new owner's own network after setup. */
        orb_claim_owed_done(ORB_OWNER_OWED_WIFI);
        orb_net_forget_network_on_radio();
        if (s_nvs_sem) xSemaphoreGive(s_nvs_sem);
    }
}

/* Post the radio task's turn and wait for the one part of it that gives s_nvs_sem. */
static bool radio_turn_wait(void)
{
    (void)xSemaphoreTake(s_nvs_sem, 0);
    return s_hooks.post_nvs && s_hooks.post_nvs() &&
           xSemaphoreTake(s_nvs_sem, pdMS_TO_TICKS(ST_NVS_WAIT_MS)) == pdTRUE;
}

/* ---- the doors the rest of the OS calls --------------------------------------------------------- */

void orb_studio_init(const orb_studio_hooks_t *hooks, bool setup_boot)
{
    if (s_mu) return;
    if (hooks) s_hooks = *hooks;
    s_setup = setup_boot;
    orb_studio_sm_init(&s_sm);
    s_mu = xSemaphoreCreateMutexStatic(&s_mu_buf);
    s_nvs_sem = xSemaphoreCreateBinaryStatic(&s_nvs_sem_buf);
    if (setup_boot) return;                          /* only the claim talks to the site there */
    /* A session owed by the boot before this one (the claim's, or an update's restart): RTC
     * memory, read once and cleared, and only after a restart this firmware asked for. */
    if (s_rtc_owed == ST_OWED_MAGIC && esp_reset_reason() == ESP_RST_SW) s_owed = true;
    s_rtc_owed = 0;
    /* W7: the holds push the last boot owed when it restarted itself (an app update's reboot) */
    if (s_rtc_holds == ST_HOLDS_MAGIC && esp_reset_reason() == ESP_RST_SW) {
        orb_studio_core_holds_mark(&s_holds_dirty);
        s_holds_tries = 0;
        s_holds_push_at = now_us() + ST_HOLDS_BOOT_US;
        s_holds_push = true;
        ESP_LOGI(TAG, "holds changed before the restart; reporting them once the network is up");
    }
    s_rtc_holds = 0;
    nvs_handle_t h;
    if (nvs_open_from_partition(ST_NVS_PARTITION, ST_NVS_NAMESPACE, NVS_READWRITE, &h) == ESP_OK) {
        s_checkin_on = nvs_u8(h, ST_KEY_CHECKIN, 1) != 0;
        /* v1916: the resume mark is the u16 now; a card that only ever wrote the legacy u8
         * migrates here (its 1 was the clock installed and its theme owed). */
        bool mk_seen = false;
        s_seed_mark = nvs_u16(h, ST_KEY_SEEDMK, 0, &mk_seen);
        if (!mk_seen) s_seed_mark = nvs_u8(h, ST_KEY_SEED, 0) == 1 ? ORB_STUDIO_SEED_MK_APP(0) : 0;
        s_wake_site = nvs_u8(h, ST_KEY_WAKE, 0) == 1;
        size_t sz = sizeof s_site_name;
        if (nvs_get_str(h, ST_KEY_SITENAME, s_site_name, &sz) != ESP_OK) s_site_name[0] = '\0';
        /* BF13: an order kept across the reset; given up (and said so) after its three boots */
        bool garbage = false;
        bool apps_bad = false;                            /* v1916: a list that cannot ride with it */
        orb_studio_order_t o;
        if (order_get(h, &o, &garbage, &s_order_apps, &apps_bad)) {
            /* v1916: an order that carried the cable's app list gives up its own word, and both
             * records go with it - one commit each, and only where a record was there. */
            if (o.tries >= ORB_STUDIO_ORDER_TRIES) {
                if (nvs_erase_key(h, ST_KEY_ORDER) == ESP_OK) (void)nvs_commit(h);
                ESP_LOGW(TAG, "seed order: %d boots could not get the clock; given up", ORB_STUDIO_ORDER_TRIES);
                orb_link_badge_note(s_order_apps.n ? ORB_STUDIO_W_SEED_GAVE_UP_APPS : ORB_STUDIO_W_SEED_GAVE_UP, 10000);
                if (nvs_erase_key(h, ORB_STUDIO_ORDER_APPS_KEY) == ESP_OK) (void)nvs_commit(h);
                memset(&s_order_apps, 0, sizeof s_order_apps);
            } else {
                /* v1916: a record that cannot ride with this order goes here: an unreadable one
                 * beside the cable's order (the order stands, the clock alone), and any record
                 * beside a LINKED one - that seed is the claim's check-in's, none of the cable's. */
                if (apps_bad) {
                    if (nvs_erase_key(h, ORB_STUDIO_ORDER_APPS_KEY) == ESP_OK) (void)nvs_commit(h);
                    if (o.kind == ORB_STUDIO_ORDER_LINKED)
                        ESP_LOGW(TAG, "seed order: an app list is beside a claim's order; erased");
                    else
                        ESP_LOGW(TAG, "seed order: the app list is unreadable; the clock alone");
                }
                s_order = o;
                s_order_due = true;
            }
        } else if (garbage) {
            if (nvs_erase_key(h, ST_KEY_ORDER) == ESP_OK) (void)nvs_commit(h);
            ESP_LOGW(TAG, "seed order: the record is unreadable; erased");
        }
        /* BF8 §8.4: the first boot of a firmware that finds the clock held (the cable update keeps
         * the apps and the card) orders the signed clock: on a linked orb this boot's check-in
         * brings it. Once per firmware, so a site with no seed is not asked every boot. */
        char seen[ORB_STUDIO_FW_MAX + 1] = "";
        size_t sz2 = sizeof seen;
        const char *fw = esp_app_get_description()->version;
        if (!s_order_due && orb_app_card_held(ST_SEED_SLUG) && orb_studio_linked() &&
            (nvs_get_str(h, ST_KEY_HELDSEED, seen, &sz2) != ESP_OK || strcmp(seen, fw) != 0)) {
            const orb_studio_order_t lk = { .kind = ORB_STUDIO_ORDER_LINKED };
            char rec[ORB_STUDIO_ORDER_REC_MAX + 1];
            const size_t rn = orb_studio_core_order_write(&lk, rec, sizeof rec);
            if (rn && nvs_set_blob(h, ST_KEY_ORDER, rec, rn) == ESP_OK && nvs_set_str(h, ST_KEY_HELDSEED, fw) == ESP_OK &&
                nvs_commit(h) == ESP_OK) {
                s_order = lk;
                s_order_due = true;
                ESP_LOGW(TAG, "seed: the clock on this orb is held (not signed); the signed one is ordered");
            }
        }
        /* v192 §5: a report the last boot owed is still owed — if the record reads. A torn or
         * hostile one is deleted here and never posted; an unlinked orb owes the site nothing. */
        uint8_t jr[ORB_STUDIO_RPT_REC_MAX];
        size_t jn = sizeof jr;
        if (nvs_get_blob(h, ST_KEY_REPORT, jr, &jn) == ESP_OK) {
            orb_studio_rpt_t rec;
            if (orb_studio_core_rpt_rec_read(jr, jn, &rec) && orb_studio_linked()) {
                s_rpt = rec;
            } else {
                if (nvs_erase_key(h, ST_KEY_REPORT) == ESP_OK) (void)nvs_commit(h);
                s_rpt.dl_id[0] = '\0';
                ESP_LOGW(TAG, "owed report: the record could not be read or the link is gone; erased");
            }
        }
        const uint8_t r = nvs_u8(h, ST_KEY_RESETS, 0);
        s_resets = r < 255 ? r + 1 : 255;              /* this boot is a reset since the last */
        if (nvs_set_u8(h, ST_KEY_RESETS, s_resets) == ESP_OK) (void)nvs_commit(h);
        nvs_close(h);
    }
    s_checkin_at = orb_studio_core_checkin_first(now_us(), esp_random());
    /* BF §12: a handover's forgetWifi the last boot did not finish: once the new token's first
     * call answers, as it would have. */
    if (orb_claim_owed() & ORB_OWNER_OWED_WIFI) {
        s_forget_after = true;
        ESP_LOGW(TAG, "the new owner's forgetWifi is owed from the last boot");
    }
    orb_reach_init(s_hooks.leased, kick_task, s_wake_site, s_hooks.post_nvs);   /* SV 2a: before this task runs it */
    /* v1.9.16c F2 (bench C2): a linked orb with Reachable remotely on whose site has not said
     * "wait" (none stored) held no wait after a boot until a Studio session heard the word. It
     * asks now: one check-in at the first lease (the reach flip's own road, so the site's 60 s
     * limit and a 429 are handled the same way), whose answer starts the wait when it says so. */
    if (orb_studio_linked() && orb_reach_reachable() && !s_wake_site) {
        s_reach_at = now_us() + ORB_STUDIO_REACH_SETTLE_US;
        s_reach_push = true;
        s_reach_boot = true;
        s_reach_gen++;
    }
    if (!task_up()) ESP_LOGE(TAG, "no memory for the studio task: no Studio Mode, no check-in");
    ESP_LOGI(TAG, "check for updates: %s, usage data: %s%s%s", s_checkin_on ? "on" : "off",
             orb_studio_linked() ? "on (linked)" : "off (not linked)", s_owed ? "; a session is owed" : "",
             s_order_due ? "; a seed order is held" : "");
}

void orb_studio_on_lease(void)
{
    if (s_task) xTaskNotifyGive(s_task);
}

void orb_studio_link_changed(void)
{
    if (!s_mu) return;
    lock();
    s_site_name[0] = '\0';
    unlock();
    s_pend_sitename_clear = true;
    if (s_hooks.post_nvs) (void)s_hooks.post_nvs();
    /* §6: this is the link's own hook - O3's claim calls it, and so does the handover - so the
     * window it opens next shows ruling 5's sentence. The menu's ON row opens a window without
     * it, and a boot opens none at all (§1), so the note belongs to the link alone. */
    s_link_arms = true;
}

void orb_studio_owe_session(void)
{
    s_rtc_owed = ST_OWED_MAGIC;
    ESP_LOGI(TAG, "studio mode: one session is owed to the next boot");
}

static bool s_start_work;                         /* F4: orb_studio_start_work's call, on this task */

bool orb_studio_start(bool ask)
{
    if (!s_mu || s_setup || !s_task || !orb_studio_linked() || s_resetting) return false;
    const bool work = s_start_work && xTaskGetCurrentTaskHandle() == s_task;
    lock();
    const bool ok = orb_studio_sm_start(&s_sm, ask, now_us());
    /* F4 (contract 4): a work session ends when its work is done. An owner's start over one
     * already running makes it the owner's: it keeps the 15-minute window. */
    if (ok && work) (void)orb_studio_sm_once(&s_sm);
    if (!ok && !work) s_sm.once = false;
    unlock();
    if (ok) {
        s_unlinked[0] = '\0';
        ESP_LOGI(TAG, "studio mode: on%s", ask ? " (checking for updates)"
                                         : work ? " (for the work the site holds; it ends when that is done)" : "");
        if (s_link_arms) {
            /* §6: the link's own window. It opens on the store step's figure - the idle timer IS
             * the window (orb_studio_core.c:182,191), the one ORB_STUDIO_IDLE_US in the code - and
             * the glass is told so in the same breath the window opens: no countdown, and the
             * window's own close says the rest. The hold is the note family's 8 s, never 15 m. */
            s_link_arms = false;
            ESP_LOGI(TAG, "studio mode: the link opened the window for %d minutes",
                     (int)(ORB_STUDIO_IDLE_US / 1000000 / 60));
            orb_link_badge_note(ORB_STUDIO_LINK_NOTE, 8000);
        }
        xTaskNotifyGive(s_task);
    }
    return ok;
}


bool orb_studio_reset_tell(void)
{
    if (!s_mu || s_setup || !s_task || !orb_studio_linked() || !s_hooks.leased || !s_hooks.leased())
        return false;
    if (s_resetting || s_reset_ask) return s_reset_busy;   /* asked once already */
    s_reset_busy = true;
    s_reset_ask = true;
    stop_for(ORB_STUDIO_END_MENU);                   /* a session in hand ends: the orb is going */
    xTaskNotifyGive(s_task);
    return true;
}

bool orb_studio_reset_telling(void) { return s_reset_busy; }

bool orb_studio_start_work(void)
{
    s_start_work = true;                             /* both callers run on this module's task */
    const bool ok = orb_studio_start(false);
    s_start_work = false;
    return ok;
}

void orb_studio_stop(void)
{
    if (!s_mu) return;
    stop_for(ORB_STUDIO_END_MENU);
    if (s_task) xTaskNotifyGive(s_task);
}

bool orb_studio_on(void) { return s_mu && session_on(); }

void orb_studio_reach_changed(void)
{
    if (!s_mu || !orb_studio_linked()) return;       /* unlinked: nobody to tell */
    lock();
    s_reach_at = orb_studio_core_reach_checkin_at(now_us(), s_reach_last, s_reach_push, s_reach_at);
    s_reach_push = true;
    s_reach_boot = false;
    s_reach_gen++;                                   /* F3: a check-in built before this does not pay it */
    unlock();
    kick_task();
}

void orb_studio_holds_changed(void)
{
    if (!s_mu || !orb_studio_linked()) return;       /* unlinked: the site is owed nothing */
    orb_studio_core_holds_mark(&s_holds_dirty);
    s_holds_tries = 0;                               /* W7: a fresh change, a fresh set of tries */
    s_rtc_holds = ST_HOLDS_MAGIC;                    /* W7: and owed across a restart until told */
    s_holds_push_at = now_us() + ST_HOLDS_PUSH_US;
    s_holds_push = true;
    kick_task();
}

int orb_studio_left_s(void)
{
    if (!s_mu) return 0;
    lock();
    const int left = orb_studio_sm_left_s(&s_sm, now_us());
    unlock();
    return left;
}

bool orb_studio_receiving(char *out, unsigned outsz)
{
    if (!s_recv_on) return false;
    orb_studio_core_pill(out, outsz, s_recv_x, s_recv_n, s_recv_pct);
    return true;
}

bool orb_studio_step(int *x, int *n)
{
    const int nn = s_step_n, xx = s_step_x;
    if (x) *x = xx;
    if (n) *n = nn;
    return nn > 0 && xx > 0;
}

bool orb_studio_step_fw(void) { return s_step_fw && s_step_n > 0; }

void orb_studio_describe(char *out, unsigned outsz)
{
    if (!out || !outsz) return;
    if (!s_mu || s_setup) { snprintf(out, outsz, "off - no network yet"); return; }
    int x = 0, n = 0;
    if (orb_studio_step(&x, &n)) { snprintf(out, outsz, "updating: step %d of %d", x, n); return; }
    if (orb_studio_on()) {
        const int left = orb_studio_left_s();
        snprintf(out, outsz, "on - %d:%02d left", left / 60, left % 60);
        return;
    }
    if (!orb_studio_linked()) {
        if (s_unlinked[0]) snprintf(out, outsz, "not linked to %s", s_unlinked);
        else snprintf(out, outsz, "not linked: set up at /setup");
        return;
    }
    lock();
    const int why = s_sm.why;
    unlock();
    snprintf(out, outsz, "%s", why == ORB_STUDIO_END_NETWORK ? "off - the site did not answer"
                             : why == ORB_STUDIO_END_REFUSED ? "off - the site refused it"
                             : "off - press to start");
}

void orb_studio_trouble(char *out, unsigned outsz)
{
    if (!out || !outsz) return;
    out[0] = '\0';
    if (!s_mu || s_setup) return;
    if (s_seed_trouble[0]) { snprintf(out, outsz, "%s", s_seed_trouble); return; }
    lock();
    const int why = s_sm.why;
    unlock();
    if (why == ORB_STUDIO_END_NETWORK) snprintf(out, outsz, "%s", ORB_EMPTY_W_WHY_NETWORK);
    else if (why == ORB_STUDIO_END_REFUSED) snprintf(out, outsz, "%s", ORB_EMPTY_W_WHY_REFUSED);
}

bool orb_studio_checkin_enabled(void) { return s_checkin_on; }

/* R8: the setting is the update notice's, not the check-in's; off clears the one showing. */
void orb_studio_set_checkin(bool on)
{
    s_checkin_on = on;
    if (!on) {
        lock();
        s_notice[0] = '\0';
        unlock();
    }
    nvs_put_u8(ST_KEY_CHECKIN, on ? 1 : 0);
}

/* R1: on while linked, off once released or unlinked; the link record is the only state. */
bool orb_studio_telemetry_enabled(void) { return orb_studio_linked(); }

/* v1916 (v1916-seed-3, app-platform-plan §72): SEEDAPP <slug> <sha-app>[ <sha-theme>[
 * <sha-theme>]] from the cable, on the radio task. One app of the seed joins the list the NEXT
 * SEED commits; nothing here goes to flash - not the order, not a record - so a page that sends
 * the lines and no SEED leaves nothing behind, and a firmware that does not know the verb (the
 * page sends no lines) or a page that does not send them (a firmware that knows the verb) both
 * still take SEED and get the clock. The list is RAM only, so it lives this boot. */
const char *orb_studio_seedapp_serial(const char *operand)
{
    if (orb_studio_core_seedapp_line(operand, &s_seed_stage)) return "SEEDAPP-NAK bad-app";
    return "SEEDAPP-ACK";
}

/* §5/§13: SEED <hex-origin> <sha-app> <sha-theme> from the cable, on the radio task (flash-safe).
 * The order goes to NVS, so neither the setup boot's reboot nor a chip reset loses it; it is
 * acted on at the next normal boot with a lease (now, in a normal boot).
 * v1916: what the SEEDAPP lines staged before this one ride with it, in the same commit, and the
 * stage is empty on every way out of here - one SEED answers for one page's lines. */
const char *orb_studio_seed_serial(const char *operand, bool setup_boot)
{
    orb_studio_order_t o;
    if (orb_studio_core_seed_line(operand, ST_ALLOW_HTTP, &o)) {
        memset(&s_seed_stage, 0, sizeof s_seed_stage);
        return "SEED-NAK bad-origin";
    }
    /* the cable's list, if the page brought one, must be the order's clock plus apps that fit the
     * card's grammar; a refusal writes nothing and the stage goes with it */
    if (s_seed_stage.n && orb_studio_core_order_apps_check(&o, &s_seed_stage)) {
        memset(&s_seed_stage, 0, sizeof s_seed_stage);
        return "SEED-NAK bad-app";
    }
    s_commit_apps = s_seed_stage;                        /* what this SEED commits, and nothing after it */
    memset(&s_seed_stage, 0, sizeof s_seed_stage);
    if (seed_has_clock()) return "SEED-NAK has-clock";        /* the owner's own: never touched */
    if (!setup_boot && !orb_sd_mounted()) return "SEED-NAK no-card";   /* a setup boot never mounts it */
    nvs_handle_t h;
    if (nvs_open_from_partition(ST_NVS_PARTITION, ST_NVS_NAMESPACE, NVS_READONLY, &h) == ESP_OK) {
        bool garbage = false;
        orb_studio_order_t cur;
        const bool held = order_get(h, &cur, &garbage, NULL, NULL) && cur.kind == ORB_STUDIO_ORDER_LINKED;
        nvs_close(h);
        if (held) {                                          /* §13: the claim's order wins */
            ESP_LOGI(TAG, "seed: a claim's order is held already; the cable's is not needed");
            return "SEED-ACK";
        }
    }
    if (order_put(&o, s_commit_apps.n ? &s_commit_apps : NULL) != ESP_OK) {
        memset(&s_commit_apps, 0, sizeof s_commit_apps);
        ESP_LOGW(TAG, "seed: the order could not be written");
        return "SEED-NAK orb-error";
    }
    host_of(o.origin, s_unlinked_seed_host, sizeof s_unlinked_seed_host);
    ESP_LOGI(TAG, "seed: ordered from %s%s, kept until it is done", s_unlinked_seed_host,
             s_commit_apps.n ? " with the cable's apps" : "");
    if (s_mu && !s_setup) {
        lock();
        s_order = o;
        s_order_apps = s_commit_apps;                        /* v1916: the two together, one lock */
        unlock();
        s_order_due = true;
        if (s_task) xTaskNotifyGive(s_task);
    }
    memset(&s_commit_apps, 0, sizeof s_commit_apps);
    return "SEED-ACK";
}

void orb_studio_notice(char *out, unsigned outsz)
{
    if (!out || !outsz) return;
    out[0] = '\0';
    if (!s_mu) return;
    lock();
    snprintf(out, outsz, "%s", s_notice);
    unlock();
}

#else  /* !CONFIG_ORB_NET_ENABLE: no radio, no Studio Mode */

void orb_studio_init(const orb_studio_hooks_t *hooks, bool setup_boot) { (void)hooks; (void)setup_boot; }
void orb_studio_on_lease(void) {}
void orb_studio_nvs_on_radio(void) {}
void orb_studio_owe_session(void) {}
void orb_studio_link_changed(void) {}
void orb_studio_holds_changed(void) {}
void orb_studio_reach_changed(void) {}
bool orb_studio_start(bool ask) { (void)ask; return false; }
bool orb_studio_start_work(void) { return false; }
bool orb_studio_reset_tell(void) { return false; }
bool orb_studio_reset_telling(void) { return false; }
void orb_studio_stop(void) {}
bool orb_studio_on(void) { return false; }
bool orb_studio_linked(void) { return false; }
int  orb_studio_left_s(void) { return 0; }
bool orb_studio_step(int *x, int *n) { if (x) *x = 0; if (n) *n = 0; return false; }
bool orb_studio_step_fw(void) { return false; }
bool orb_studio_receiving(char *out, unsigned outsz) { (void)out; (void)outsz; return false; }
void orb_studio_describe(char *out, unsigned outsz) { if (out && outsz) snprintf(out, outsz, "no networking in this build"); }
void orb_studio_trouble(char *out, unsigned outsz) { if (out && outsz) out[0] = '\0'; }
bool orb_studio_checkin_enabled(void) { return false; }
void orb_studio_set_checkin(bool on) { (void)on; }
bool orb_studio_telemetry_enabled(void) { return false; }
void orb_studio_notice(char *out, unsigned outsz) { if (out && outsz) out[0] = '\0'; }
const char *orb_studio_seed_serial(const char *operand, bool setup_boot) { (void)operand; (void)setup_boot; return "SEED-NAK bad-origin"; }
const char *orb_studio_seedapp_serial(const char *operand) { (void)operand; return "SEEDAPP-NAK bad-app"; }

#endif
