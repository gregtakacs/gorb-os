/**
 * menu_view.c — the dial's options screen (see header for the contract).
 *
 * Rendered as a small pool of row objects repainted from module statics, the way
 * color_picker.c does it, rather than as an lv_list: the dial is 466x466 and the
 * router owns the only knob, so a real scrollable container would fight the
 * gesture that is supposed to drive it.
 *
 * ---- why there is a task in here -------------------------------------------
 *
 * What still blocks on this screen is NVS: the two DISPLAY setters and the grant
 * writes, each of which can hit a sector erase. A theme walk used to
 * be here too; B2 gave the theme picker to the clock app, and its card work runs
 * on the shell's one worker (main/app/orb_jobs.c) rather than on a task this file
 * owns, so the dial's repaint is never held up by a directory read.
 *
 * The reason for a worker at all is unchanged: input_router's poll is an lv_timer
 * on the LVGL task, and that same callback is the ONLY reader of the knob and the
 * only thing that repaints the dial. Blocking it freezes the screen and swallows
 * the knob for as long as the write takes.
 *
 * This module takes no locks of its own.
 */

#include "menu_view.h"
#include "board_config.h"
#include "knob.h"
#include "knob_edit.h"     /* the edit mode's step maths (docs/knob-edit-plan.md) */
#include "esp_timer.h"     /* the edit mode's turn speed */

#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_attr.h"         /* EXT_RAM_BSS_ATTR: the QR plane lives in PSRAM */
#include "orb_jobs.h"
#include "libs/qrcode/qrcodegen.h"   /* ABOUT: the phone door (LVGL's copy, CONFIG_LV_USE_QRCODE) */
#include "orb_home.h"
#include "orb_units.h"          /* ABOUT: the zone, named from the home that set it */
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "esp_log.h"
#include "esp_app_desc.h"   /* ABOUT: the running image's own stamp */
#include <time.h>           /* K2 §9: PAIRED's last-use phrases, in the owner's own day */

#include "orb_net.h"
#include "orb_wtry.h"          /* WM §3.3: the glass's words, the C copy of orb.glass.* */
#include "orb_link_badge.h"    /* WM §3.2: the paired note rides the badge's note card */
#include "orb_claim.h"           /* WL: LINK TO ACCOUNT; BF §3: the cable claim's row */
#include "orb_claim_words.h"     /* WL: LINK TO ACCOUNT's words */
#include "orb_empty_core.h"      /* v1.9.8: what an orb with nothing to show says */
#include "orb_link_core.h"       /* WL: the link's states, the QR text's size */
#include "orb_studio.h"          /* O3: STUDIO MODE, the check for updates */
#include "orb_reach.h"            /* SV 2a: the Reachable remotely switch */
#include "orb_sd.h"
#include "orb_app.h"
#include "orb_confirm.h"   /* K1-2: the knob confirm card reads the pending ask */
#include "themes_page.h"
#include "orb_theme.h"     /* theme-cache-plan: why an app's theme is missing */
#include "theme_strip.h"   /* §61: the Themes row opens the theme carousel */     /* §58: an app's Themes sub-menu */
#include "orb_rotation.h"     /* §59: the owner's rotation */
#include "orb_app_install.h"   /* APPS: the uninstall and fault-clear doors (P5.3) */
#include "orb_sigstore.h"      /* K1-4: DEVELOPER reads and writes the sigstore's flag */
#include "orb_app_scan.h"      /* D38: the APPS catalog walks the card too */
#include "idle_dim.h"          /* DISPLAY submenu: the two runtime settings */
#include "input_router.h"     /* exit -> input_router_menu_exit() */
#include "nvs.h"               /* the top-page cursor memory, the router's page_write idiom */
#if CONFIG_ORB_USB_MSC
#include "orb_usb_msc.h"      /* PG_SHARE: the share window's one fact (D38) */
#endif

static const char *TAG = "menu";

/* Rows painted at once. The dial is round: content stays inside a centred
 * ~320 px column so the curve never clips a label. */
#define ROW_MAX      5

/* ---- the model: one table, one row per page (plan §7.1, P5.2) --------------
 *
 * The table is the only place that says what a page IS: how many rows it draws,
 * each row's label, its title and hint, what a press does, and where "<- back"
 * returns to and on which row. The switches this replaces (page_rows, row_text,
 * activate's page arms, go_back, page_title, page_hint) had to agree about every
 * page by hand and nothing enforced it — go_back spelled each page's parent and
 * landing row a second time. Now the agreements are one definition deep, and
 * the one an editor can still miss (the table growing without the top page's
 * exit-row arithmetic growing with it) is a compile error below.
 *
 * The top page is its first row: s_top carries the OS's own entries, and
 * rows_top() adds the dynamic ones — the service pages (USB Drive, Sound),
 * then exit. APPS and ABOUT landed as s_top entries in P5.3 without this shape
 * changing at all, which is the point of the table. */

typedef enum {
    PG_LANDING = 0,   /* inert title; the knob belongs to the router   */
    PG_TOP,           /* s_top, then the service rows, exit */
    PG_APP,           /* a service page's options, an app's Themes sub-menu, or an
                       * installed app's one page: its settings, its Themes and
                       * Permissions rows and its doors (2026-11-07) */
    PG_DISPLAY,       /* the two idle-dim settings                    */
    PG_TO_RETIRED,    /* was the timeout presets; the timeout is knob-edited now
                       * (docs/knob-edit-plan.md). Kept so the saved menu position's
                       * page numbers keep their meaning; never restored or entered */
    PG_PERMS,         /* retired 2026-11-07; kept so stored page numbers keep meaning */
    PG_CAPS,          /* one app's Permissions sub-menu: its caps, togglable */
    PG_APPS,          /* the catalog: every installed app, its state, its doors (B3/B4) */
    PG_APPACT,        /* a card file's doors: install / remove from card */
    PG_ABOUT,         /* inert identity list — no press does anything  */
    PG_SHARE,         /* D38: the USB share window's own card, forced over any page */
    PG_UNITS,         /* weather-plan §2.1: temperature, speed, distance for every app */
    PG_GO,            /* plan §51: the app list a hold opens, then settings */
    PG_PHONE,         /* §67.9: the carousel's Phone card: the page's QR, one press leaves */
    PG_PAIR,          /* K2 §9: the pairing card — forced over any page while a pairing waits */
    PG_PAIRED,        /* K2 §9: who is paired, and the two-press door to take it away */
    PG_RESET,         /* k2b-3: the factory-reset card — the same frame for the one
                       * request that erases everything this page is about */
    PG_CONFIRM,       /* K1-2: the knob confirm card, forced over any page. It is
                       * deliberately NOT a row of s_pages — the table is the list of
                       * where the owner can go, and the card is nowhere one can go;
                       * it is the slot s_pg holds while an ask owns the glass, and
                       * the dispatcher reads its zero-filled entry the way it reads
                       * LANDING's. Appended after K2's pages, just before PG_N, so
                       * every stored page number keeps meaning. */
    PG_DEV,           /* K1-4: the DEVELOPER page. The flag it shows and arms is the
                       * sigstore's, and this page's two physical presses are the
                       * only hand that may move it. Also appended just before PG_N,
                       * for the stored page numbers' sake. */
    PG_STUDIO,        /* O3: STUDIO MODE — the site's delivery session on or off, the daily
                       * check for updates, and the check-in's notice
                       * (docs/specs/o3-delivery-firmware.md). Appended just before PG_N. */
    PG_LINK,          /* WL: LINK TO ACCOUNT — a physical press gets a code from the site and
                       * shows it with a QR (docs/specs/wl-wifi-link-firmware.md §5).
                       * Appended just before PG_N, for the stored page numbers' sake. */
    PG_MOVED,         /* WM §3.1: the moved card — the orb joined another network and this is the
                       * glass's own door to it. Forced over any page the reset card's way, from no
                       * row and to no row, and gone in two minutes or on one physical press.
                       * Appended just before PG_N, for the stored page numbers' sake. */
    PG_N
} page_t;

/** Where a row — or a page's "<- back" — navigates. A value >= PG_LANDING is a
 *  table index; the negatives are what no table index can say: this row (or
 *  page) does not navigate, and leave the menu. */
typedef enum { MENU_GO_NONE = -2, MENU_GO_EXIT = -1 } menu_go_t;

/** One static row of a page's sub-table — the top page's today, and the shape
 *  P5.3's APPS/ABOUT rows reuse. A press runs act() first and navigates to
 *  `to` second; a row with neither is a label, which no shipped row is. */
typedef struct {
    const char *label;
    int  to;                 /* PG_* id or a menu_go_t          */
    void (*act)(void);       /* runs before the navigation      */
} menu_row_t;

/* docs/knob-edit-plan.md §1.1: a row the knob edits. The page answers its range and
 * value; fmt renders the row as it will read with a value not yet saved; commit saves. */
typedef struct {
    knob_range_t r;
    int32_t      v;
    void (*fmt)(int row, int32_t v, char *out, size_t outsz);
    void (*commit)(int row, int32_t v);
} menu_edit_t;

typedef struct menu_page_s menu_page_t;
struct menu_page_s {
    int  (*rows)(void);                 /* rows on the glass, back row incl.  */
    void (*label)(int row, char *out, size_t outsz, bool *sel_hi);
    const char *(*title)(void);
    const char *(*hint)(void);          /* NULL = the generic open hint       */
    void (*act)(int row);               /* the press, once back and exit are ruled out */
    /** The dynamic kinds' entry: PG_APP's open resolves which app, arms it,
     *  validates its shape and opens its one group — a generic dispatcher cannot
     *  know an app page needs that, which is why entry is a hook and not a
     *  flag. enter() only places the cursor. */
    void (*open)(const orb_app_t *a);
    /** Where "<- back" lands, when the parent's row of interest moves: the
     *  a service page returns to the top page's dynamic run at its own row,
     *  and an app's page to its row of APPS (go_back). Evaluated
     *  before leave(), so the page can still read its own state. */
    int  (*ordinal)(void);
    void (*enter)(void);                /* cursor placement on entry          */
    void (*leave)(void);                /* side effects when the page is left */
    int  back_to;                       /* menu_go_t: NONE = the page has no back row */
    int  back_cur;                      /* cursor there, literal              */
    /** A row the knob edits: true and its range, value, row text and save. A press on
     *  such a row enters the edit mode instead of act(). NULL: a press-only page. */
    bool (*edit)(int row, menu_edit_t *e);
};

/* The page table ships below the functions it names (C has no forward into an
 * initializer list); it is declared here so s_pg can start on the landing row
 * and every function can reach its own row through P(). The sentinel lifts the
 * definition whole — the table is the page inventory, and the host suite is
 * the thing that must read it as one. */
extern const menu_page_t s_pages[PG_N];
static const menu_page_t *s_pg = &s_pages[PG_LANDING];
#define P(id) (&s_pages[id])
#define TOP_OS_N top_os_n()
#define TOP_EXIT (TOP_OS_N + app_rows())      /* the top page's last row      */

/* Everything the table names, declared before it: the definitions follow in
 * whatever order their neighbours need, and the table reads as the inventory
 * it is. */
static int  rows_top(void);      static void label_top(int, char *, size_t, bool *);
static const char *title_top(void);
static int  rows_app(void);      static void label_app(int, char *, size_t, bool *);
static const char *title_app(void);  static const char *hint_app(void);
static void act_app(int);        static void open_app(const orb_app_t *);
static int  ord_app(void);       static void leave_app(void);
static int  rows_display(void);  static void label_display(int, char *, size_t, bool *);
static const char *title_display(void);
static void act_display(int);
static bool edit_display(int row, menu_edit_t *e);
static int  rows_units(void);    static void label_units(int, char *, size_t, bool *);
static const char *title_units(void);  static const char *hint_units(void);
static bool edit_units(int row, menu_edit_t *e);
static bool edit_app(int row, menu_edit_t *e);
static bool app_owned(const orb_app_t *a);
static int  own_rows(void);      static void label_own(int, char *, size_t, bool *);
static void act_own(int);        static void reopen_app(const orb_app_t *a, int what);
static int  rows_caps(void);     static void label_caps(int, char *, size_t, bool *);
static const char *title_caps(void);   static const char *hint_caps(void);
static void act_caps(int);
static int  rows_apps(void);     static void label_apps(int, char *, size_t, bool *);
static const char *title_apps(void);   static const char *hint_apps(void);
static void act_apps(int);       static void enter_apps(void);
static int  rows_appact(void);   static void label_appact(int, char *, size_t, bool *);
static const char *title_appact(void); static const char *hint_appact(void);
static void act_appact(int);     static int  ord_appact(void);
static int  rows_about(void);    static void label_about(int, char *, size_t, bool *);
static const char *title_about(void);
static int  rows_dev(void);      static void label_dev(int, char *, size_t, bool *);
static const char *title_dev(void);    static const char *hint_dev(void);
static void act_dev(int);
static int  rows_studio(void);   static void label_studio(int, char *, size_t, bool *);
static const char *title_studio(void); static const char *hint_studio(void);
static void act_studio(int);
static int  rows_link(void);     static void label_link(int, char *, size_t, bool *);
static const char *title_link(void);   static const char *hint_link(void);
static void act_link(int);       static void leave_link(void);
static void act_link_major(void);   /* BF37 (v192 §7): the top page's state-following row */
static int  rows_share(void);    static void label_share(int, char *, size_t, bool *);
static const char *title_share(void);  static const char *hint_share(void);
/* K2 §9: the pairing card's four answers, same shape as the share card's — its
 * rows are zero because during a pairing there is nothing to choose and one
 * gesture to make. The PAIRED list's answers are declared with the page block. */
static int  rows_pair(void);     static void label_pair(int, char *, size_t, bool *);
static const char *title_pair(void);  static const char *hint_pair(void);
/* k2b-3: the reset card's four answers, the pairing card's shape for the same
 * reason — zero rows because during a reset ask there is nothing to choose and
 * one gesture to make, and the body of words is the card's own. */
static int  rows_reset(void);    static void label_reset(int, char *, size_t, bool *);
static const char *title_reset(void);  static const char *hint_reset(void);
/* wm-3 §3.1: the moved card's four answers, the same shape one card later — zero rows
 * because a moved orb has nothing to choose, and the code and the address are the card's
 * whole body. */
static int  rows_moved(void);    static void label_moved(int, char *, size_t, bool *);
static const char *title_moved(void);  static const char *hint_moved(void);
static int  top_os_rows(void);   static int app_row_index(const orb_app_t *);
static void go_to(int to, int cur);
static int  cap_pack(const orb_app_t *, int row);
static int  door_pack(const orb_app_t *, int act);
static void job_grant(void *arg);
static void job_clear(void *arg);    static void job_uninstall(void *arg);
static void job_scan(void *arg);     static void job_install_card(void *arg);
static void job_cardrm(void *arg);
static int  page_rows(void);
static void row_text(int, char *, size_t, bool *);
static const char *page_title(void);
static void title_line(char *, size_t);
static int  rows_on_glass(void);
static const char *page_hint(void);
/* The busy state the last paint drew: "working..." is painted while a job
 * runs, and a job that lands without changing a row count (a theme walk
 * publishing through its provider) would otherwise leave the hint up until
 * the next detent — read as a stuck page (Gold, 2026-11-07). */
static bool s_painted_busy;
static void edit_end(void);      /* the knob edit mode, docs/knob-edit-plan.md */
static void go_back(void);       static void activate(void);
static void repaint(void);       static void job_post(orb_job_fn fn, int idx);


/** How many dynamic rows the top page carries: the service tier (D36 — rows with
 *  settings and no face, the OS's own answers). */
static int app_rows(void)
{
    /* The service tier only (USB Drive, Sound): an app's own settings, themes and
     * permissions live on its APPS page now (2026-11-07). */
    return (int)orb_app_menu_count();
}

/** The i-th service row, or NULL. Resolved through the registry every time
 *  rather than cached, so this stays the only place the run is defined. */
static const orb_app_t *app_row(int i)
{
    if (i < 0) return NULL;
    const int nsvc = (int)orb_app_menu_count();
    return i < nsvc ? orb_app_menu_at((size_t)i) : NULL;
}

/* The dim timeout, edited with the knob in minutes (docs/knob-edit-plan.md §1.2: 1 to
 * 120, fast turns in fives). It replaced a list of seven presets, whose ruling ("a
 * wall-clock decision, not a tuning knob") the owner superseded on 2026-11-04. */
#define TO_MIN_MAX 120

/* Row label for the timeout actually in force: whole minutes, else the truth in
 * seconds ("45 s"), which a device flashed with another Kconfig default can hold. */
static void timeout_label(char *out, size_t outsz)
{
    const uint32_t cur = idle_dim_timeout_s();
    if (cur && cur % 60u == 0) snprintf(out, outsz, "%lu min", (unsigned long)(cur / 60u));
    else snprintf(out, outsz, "%lu s", (unsigned long)cur);
}

/* Which app PG_APP is showing. Set on entry from the registry and cleared on
 * leave, so a repaint can never render the previous app's rows under the new
 * one's header — the two-second card walk that lands after the owner has
 * already rotated away is exactly when that would show. */
static const orb_app_t *s_app;
static bool   s_armed;
static int    s_cur;              /* cursor within the current page */
static int    s_painted_rows;     /* page_rows() the last repaint drew, for the PG_APP reap */

/* ---- D19: the owner's revocation ladder (plan §4.2), rows on an app's own page
 * (2026-11-07; it was two pages below PERMISSIONS) ----------------------------
 *
 * Declare-at-install is the grant, so these rows approve nothing — they let
 * the owner take back what an app asked for at install, and show the
 * difference between what it declared and what still runs. The rows, the
 * state, and the one rule the pages exist for: the broker is the only authority
 * on what a toggle may do, so a row never decides locally whether its cap is
 * grantable, it posts the job and renders the answer. The caps listed are the
 * owner-granted ones (D39 added sound as the fifth): the free ones would put rows on this page that can
 * only ever say yes, and a page of forced yeses teaches the owner to stop
 * reading it.
 */
static int      s_perm_slot = -1;              /* the Permissions sub-menu's app */
/* §58: the Themes sub-menu is the provider row's page aimed at one app; this says
 * whose, so back returns to that app's page and not to the top. */
static const orb_app_t *s_theme_of;
/* An app page's own rows after its settings: these two sub-menu rows, else a door id. */
enum { OWN_THEMES = -2, OWN_PERMS = -3, OWN_ROT = -4 };
static const orb_cap_t OWNER_CAPS[] = { CAP_POWER, CAP_NET,
                                        CAP_SD_READ, CAP_THEMES, CAP_SOUND, CAP_LOCATION, CAP_RING, CAP_PRESS,
                                        CAP_PHOTOS };
#define N_OWNER_CAPS ((int)(sizeof OWNER_CAPS / sizeof OWNER_CAPS[0]))
_Static_assert(N_OWNER_CAPS == CAP_N - CAP_POWER,
               "the permissions page lists every owner cap");

/* The installed, non-chrome entries: APPS's list, every app that can ASK,
 * option hooks or none. */
static int perm_rows(void)
{
    int n = 0;
    for (size_t i = 0; i < orb_app_rows(); i++) {
        const orb_app_t *a = orb_app_row(i);
        if (a && a->kind == ORB_APP_KIND_APP && a->installed) n++;
    }
    return n;
}
static const orb_app_t *perm_row(int i)
{
    for (size_t r = 0; r < orb_app_rows(); r++) {
        const orb_app_t *a = orb_app_row(r);
        if (a && a->kind == ORB_APP_KIND_APP && a->installed && i-- == 0) return a;
    }
    return NULL;
}
static int perm_row_of(const orb_app_t *a)
{
    int n = 0;
    for (size_t r = 0; r < orb_app_rows(); r++) {
        const orb_app_t *x = orb_app_row(r);
        if (x && x->kind == ORB_APP_KIND_APP && x->installed) { if (x == a) return n; n++; }
    }
    return 0;
}
/* Any app that has been refused at least once this boot. The marker is not an
 * ask awaiting an answer (D19 deleted those): it says a call was closed, either
 * by the owner's own toggle or by an app reaching for a cap it never declared,
 * and only the second is the app's fault. The broker's one line per (app, cap)
 * says which, and the owner has to do nothing either way. RAM-only, like the
 * counts — a reboot is the reset, not a nag the owner has to dismiss. */
static bool perms_denied(void)
{
    for (size_t r = 0; r < orb_app_rows(); r++) {
        const orb_app_t *a = orb_app_row(r);
        if (a && a->kind == ORB_APP_KIND_APP && orb_svc_denied_mask(a)) return true;
    }
    return false;
}

/* ---- the one level of app-owned nesting (ruling D12) -----------------------
 *
 * The app says what each row IS; this file decides what to draw and where the
 * cursor may go. An OPT_ITEM belongs to the nearest preceding OPT_GROUP and is
 * drawn only while that group is open, so a page of sixty rows can carry the
 * twelve the owner is actually looking at. One group per page is the whole ABI —
 * items never live inside items — which is what keeps a state this small: the
 * open group's app row index, or -1.
 *
 * The state lives in the shell and not in the app on purpose: the app that owned
 * the open/closed bit would own the cursor's range too, and §13.4 spends its
 * existence on making sure the app never does that. */
static int  s_group_open = -1;

/* What the worker last brought back, copied out for the UI. */
typedef struct {
    char              status[72];                           /* line, or ""   */
} ui_t;

static ui_t   s_ui;               /* read by the repaint, LVGL task only  */
static ui_t   s_shared;           /* written by the worker, under s_res_mx */
static SemaphoreHandle_t s_res_mx;
static volatile bool     s_dirty; /* worker published, UI has not reaped it */

static void worker_publish(const ui_t *src)
{
    xSemaphoreTake(s_res_mx, portMAX_DELAY);
    s_shared = *src;
    xSemaphoreGive(s_res_mx);
    s_dirty = true;                 /* published last: the reader trusts the copy */
}

/* The jobs this screen still needs. Each takes the copied payload the
 * shell's worker hands it and writes only its own status line: nothing here
 * touches a widget, which is the half of the rule that keeps the dial moving
 * while NVS erases a sector. */
static void job_dim_en(void *arg)
{
    (void)arg;
    ui_t out; memset(&out, 0, sizeof out);
    const bool want = !idle_dim_enabled();
    const esp_err_t er = idle_dim_set_enabled(want);
    if (er == ESP_ERR_NOT_SUPPORTED)
        snprintf(out.status, sizeof(out.status), "the dim is not in this build");
    else
        /* NVS failure still left the RAM setting in force, and the line says
         * which it cost: without the qualifier a "dim after idle: off" that
         * dies at the next reboot reads as a switch that un-toggles itself. */
        snprintf(out.status, sizeof(out.status), "dim after idle: %s%s",
                 want ? "on" : "off", (er == ESP_OK) ? "" : " (until reboot, nvs refused)");
    worker_publish(&out);
}

/* One unit, packed kind * 8 + value by commit_units. */
static void job_units(void *arg)
{
    const int kv = *(const int *)arg, kind = kv / 8, v = kv % 8;
    ui_t out; memset(&out, 0, sizeof out);
    orb_units_t u;
    orb_units_get(&u);
    if (kind == ORB_UNITS_TEMP) u.temp = (uint8_t)v;
    else if (kind == ORB_UNITS_SPEED) u.speed = (uint8_t)v;
    else if (kind == ORB_UNITS_TIME) u.time = (uint8_t)v;
    else if (kind == ORB_UNITS_PRESSURE) u.pressure = (uint8_t)v;
    else u.dist = (uint8_t)v;
    const char *why = orb_units_set(&u);
    const char *l = orb_units_label(kind, v);
    if (why) snprintf(out.status, sizeof(out.status), "units: %s", why);
    else snprintf(out.status, sizeof(out.status), "%s: %s", kind == ORB_UNITS_TEMP ? "temperature" :
                  kind == ORB_UNITS_SPEED ? "speed" : kind == ORB_UNITS_TIME ? "time" :
                  kind == ORB_UNITS_PRESSURE ? "pressure" : "distance",
                  l ? l : "?");
    worker_publish(&out);
}

/* §59: the rotation's interval choices, 0 = off. */
static const uint32_t ROT_S[] = { 0, 15, 30, 60, 120, 300, 600, 900, 1800, 3600 };
#define ROT_N ((int)(sizeof ROT_S / sizeof ROT_S[0]))
static void rot_text(int choice, char *out, size_t outsz)
{
    const uint32_t v = (choice > 0 && choice < ROT_N) ? ROT_S[choice] : 0;
    if (!v)            snprintf(out, outsz, "off");
    else if (v < 60)   snprintf(out, outsz, "every %lu s", (unsigned long)v);
    else               snprintf(out, outsz, "every %lu min", (unsigned long)(v / 60));
}
static int rot_choice(void)
{
    orb_rotation_t r;
    orb_rotation_get(&r);
    if (!r.on) return 0;
    int best = 1;
    for (int i = 1; i < ROT_N; i++)
        if ((ROT_S[i] > r.every_s ? ROT_S[i] - r.every_s : r.every_s - ROT_S[i]) <
            (ROT_S[best] > r.every_s ? ROT_S[best] - r.every_s : r.every_s - ROT_S[best])) best = i;
    return best;
}
static void job_rot_every(void *arg)
{
    const int c = *(const int *)arg;
    ui_t out; memset(&out, 0, sizeof out);
    orb_rotation_t r;
    orb_rotation_get(&r);
    const char *why = orb_rotation_set(c > 0, c > 0 && c < ROT_N ? ROT_S[c] : r.every_s, NULL);
    char t[24];
    rot_text(c, t, sizeof t);
    snprintf(out.status, sizeof out.status, why ? "%.60s" : "rotate apps: %s", why ? why : t);
    worker_publish(&out);
}
/* pack: (registry index << 1) | take part */
static void job_rot_member(void *arg)
{
    const int pack = *(const int *)arg;
    ui_t out; memset(&out, 0, sizeof out);
    const orb_app_t *a = orb_app_row((size_t)(pack >> 1));
    if (!a || !a->slug) { snprintf(out.status, sizeof out.status, "that app is gone"); worker_publish(&out); return; }
    orb_rotation_t r;
    orb_rotation_get(&r);
    char csv[ORB_ROTATION_MAX * ORB_ROTATION_SLUG] = "";
    size_t at = 0;
    for (int i = 0; i < r.n; i++) {
        if (!strcmp(r.apps[i], a->slug)) continue;
        at += (size_t)snprintf(csv + at, sizeof csv - at, "%s%s", at ? "," : "", r.apps[i]);
    }
    if (pack & 1) snprintf(csv + at, sizeof csv - at, "%s%s", at ? "," : "", a->slug);
    const char *why = orb_rotation_set(r.on, r.every_s, csv);
    snprintf(out.status, sizeof out.status, "\"%.30s\": %s", a->title ? a->title : a->slug,
             why ? why : (pack & 1) ? "in the rotation" : "out of the rotation");
    worker_publish(&out);
}

static void job_dim_to(void *arg)
{
    const int min = *(const int *)arg;
    ui_t out; memset(&out, 0, sizeof out);
    const esp_err_t er = idle_dim_set_timeout_s((uint32_t)min * 60u);
    if (er == ESP_ERR_NOT_SUPPORTED)
        snprintf(out.status, sizeof(out.status), "the dim is not in this build");
    else
        snprintf(out.status, sizeof(out.status), "timeout: %d min%s", min,
                 (er == ESP_OK) ? "" : " (until reboot, nvs refused)");
    worker_publish(&out);
}

/* ---- the view ---- */

static lv_obj_t *s_scr;
static lv_obj_t *s_title;
static lv_obj_t *s_status;
static lv_obj_t *s_hint;
/* K2 §9: the pairing card's shared code, large. Its own object because the one
 * other 48 px text on this screen is the page title, and the card needs both —
 * "PAIR" as the page's name and the number the owner is comparing. Built once
 * at init, hidden except while the card is painted. */
static lv_obj_t *s_pair_lbl;
static lv_obj_t *s_row[ROW_MAX];
static lv_obj_t *s_row_lbl[ROW_MAX];

/* The preview plane, B2's one image answer. One lv_image over the five row
 * strips, built once at init and hidden until an app's opt_preview answers a
 * plane for the row under the cursor — the same build-once/repaint-from-
 * statics shape the row strips use, for the same reason: allocating under a
 * turning knob fragments the heap the framebuffer is competing with. The
 * dsc is the shell's own (the buffer it points at belongs to the app); the
 * stamp keys the reap repaint, so a plane that lands while the page stands
 * still still reaches the glass. The image is created after every other
 * child of s_scr, so it paints over the list, which is what the design's
 * "full-frame over the list" means: the rows stay painted under it, and the
 * plane hides them. */
static lv_obj_t         *s_pv_img;
static lv_obj_t         *s_note_box, *s_note_lbl;   /* §58: the message box */
static lv_image_dsc_t    s_pv_dsc;
static uint32_t          s_pv_stamp;      /* the stamp last painted; 0 = none */
static uint16_t          s_pv_w, s_pv_h;  /* its drawn extent                 */

static const lv_color_t COL_BG_SEL   = LV_COLOR_MAKE(0x2e, 0x5f, 0x8a);
static const lv_color_t COL_BG_ROW   = LV_COLOR_MAKE(0x18, 0x18, 0x18);
static const lv_color_t COL_TXT_HI   = LV_COLOR_MAKE(0xff, 0xff, 0xff);
static const lv_color_t COL_TXT_LO   = LV_COLOR_MAKE(0x9a, 0x9a, 0x9a);

/* Rows available on the current page, including the trailing "<- back" row on
 * the sub-pages. Kept in one place so the cursor clamp and the painter can
 * never disagree about how far the knob scrolls. */
/* ---- the shape of an app's page (ruling D12) -------------------------------
 *
 * Four small predicates, and one rule under them all: a row the owner cannot
 * reach is a bug, so the only rows ever hidden are the ITEMS of a group that is
 * shut, and an ITEM anywhere the shape does not allow is drawn as a plain row.
 * The malformed cases are a leading ITEM and an ITEM with no group above it —
 * both are the app's mistake, and silently swallowing the row would turn it into
 * "the knob does nothing". It is logged once, at entry, where the row is new. */

/** The group that owns idx, or -1 when nothing above it is a group. */
static int owner_group(int rows, int idx)
{
    for (int g = idx - 1; g >= 0; g--)
        if (orb_app_opt_kind(s_app, g) == OPT_GROUP) return g;
    return -1;
}

/** What to DRAW at idx: the app's own answer, except for an ITEM that belongs to
 *  no group, which is a row like any other. */
static orb_opt_kind_t drawn_kind(int rows, int idx)
{
    (void)rows;
    const orb_opt_kind_t k = orb_app_opt_kind(s_app, idx);
    if (k != OPT_ITEM) return k;
    return (owner_group(rows, idx) < 0) ? OPT_ROW : OPT_ITEM;
}

/** True when idx must not be painted: an ITEM whose group is the one that is closed. */
static bool row_hidden(int rows, int idx)
{
    if (drawn_kind(rows, idx) != OPT_ITEM) return false;
    return owner_group(rows, idx) != s_group_open;
}

/** How many of an app's rows the glass shows, given which group is open. */
static int visible_rows(int rows)
{
    int n = 0;
    for (int i = 0; i < rows; i++) if (!row_hidden(rows, i)) n++;
    return n;
}

/** The app row behind drawn position v, or -1. */
static int vis_to_row(int rows, int v)
{
    for (int i = 0; i < rows; i++) if (!row_hidden(rows, i)) { if (v-- == 0) return i; }
    return -1;
}

/** The drawn position of app row r, or -1 when it is hidden. */
static int row_to_vis(int rows, int r)
{
    if (r < 0 || r >= rows || row_hidden(rows, r)) return -1;
    int v = 0;
    for (int i = 0; i < r; i++) if (!row_hidden(rows, i)) v++;
    return v;
}

/** Keep the cursor inside the list. The rows can shrink under it — the card
 *  pulled, the app's walk landed, a group closed — and a highlight on a row that
 *  is not on the glass is the knob appearing not to work: the next detent moves
 *  from somewhere the owner cannot see. Called by every repaint and by the
 *  service() reap, which are the two moments the count is allowed to change. */
static void cursor_fit(int rows)
{
    if (s_cur >= rows) s_cur = rows ? rows - 1 : 0;
    if (s_cur < 0) s_cur = 0;
}

/** Say it once per visit, not once per repaint: a shape this wrong is the app's
 *  bug and the log is where the person who owns that app will look for it. */
static void shape_check(int rows)
{
    for (int i = 0; i < rows; i++) {
        if (orb_app_opt_kind(s_app, i) == OPT_ITEM && owner_group(rows, i) < 0) {
            ESP_LOGW(TAG, "\"%s\" row %d is a sub-menu item with no header above it — "
                          "drawn as a plain row", s_app->slug ? s_app->slug : "?", i);
            return;
        }
    }
}

/* The top page's sub-table, in glass order. The clock is NOT among them: B2
 * rules the clock app supplies the theme picker and the shell only renders it,
 * so it arrives through the dynamic app rows. APPS and ABOUT landed here with
 * P5.3 — a new row is one entry plus its page row, with no switch anywhere to
 * open.
 *
 * ABOUT leads (owner ruling, 2026-11-01). It took the AP row, a stub that
 * never worked (a push-input cannot type a passphrase): ABOUT opens on a QR
 * code for the orb's own page, which is where settings grow from here on, so
 * the first row of the menu is the way to a phone. */
/* BF37 (docs/specs/v192-fw-design.md §7, ruling 6): the two words the major row wears, by the
 * orb's link state. Like the link's 15-minute sentence (orb_studio.c's ORB_STUDIO_LINK_NOTE)
 * the words live in main/net/words.en.json — orb.link.row-account and orb.link.row-studio —
 * and the row cannot read the file at label time (the label answers on the LVGL task, paint by
 * paint, with no server ask), so these lines are the entries' compiled mirror and
 * tools/host_menu_test.py pins the two to the same bytes. */
#define ORB_MENU_W_LINK_ACCOUNT "Link to account"
#define ORB_MENU_W_STUDIO_MODE  "Studio Mode"
/* v1.9.10 (bench v1.9.9 B2: "no way out of Studio Mode short of a restart"): while the window is
 * open the same row is the way out, and so is the STUDIO MODE page's first row. Mirrors of
 * orb.link.row-studio-leave and orb.link.studio-leave-row; {left} is the idle timer, m:ss. */
#define ORB_MENU_W_STUDIO_LEAVE     "Leave Studio Mode"
#define ORB_MENU_W_STUDIO_LEAVE_ROW "leave Studio Mode ({left} left)"
/* SV 2a (orb-os-net docs/specs/services-design.md §5, SV13/SV37): the owner's own switch for the
 * wake channel, on the STUDIO MODE page. Mirrors of orb.link.reach-on and orb.link.reach-off. */
/* Wake 2b (orb-os-net wake2b-design §2.4): the row now says four of those words, one per state
 * the site can report, chosen by orb_reach_display_state(). The words are the site's, byte for
 * byte: plain "-" separators (the face has no em dash), reach-on keeps its key and wears the
 * reach-now sentence, and tools/host_menu_test.py pins every pair to the same bytes. */
#define ORB_MENU_W_REACH_ON      "reachable remotely: on - reachable now"
#define ORB_MENU_W_REACH_NOW     "reachable remotely: on - reachable now"
#define ORB_MENU_W_REACH_SLEEP   "reachable remotely: on - asleep"
#define ORB_MENU_W_REACH_OFF     "reachable remotely: off"
#define ORB_MENU_W_REACH_NOCOVER "reachable remotely: not covered by your plan"

/* BF37's icon slots (ruling 6, amended 2026-11-25: the cards are drawn and committed; the
 * plumbing names their ids and the label path picks them up when it grows an icon column,
 * without moving this row's label branch or its press). The
 * top page's label path carries no icon column today — the major row draws what every row with
 * no icon draws, which is the placeholder every row with no icon draws — so the slots stand as
 * the names of the committed cards (main/assets/orb_ui_icons.h: orb_ui_icon_link_* and
 * orb_ui_icon_studio_*). When the label path grows an icon slot, it reads them from here. */
#define ICON_LINK_MAJOR    orb_ui_icon_link     /* + _z / _n / _side */
#define ICON_STUDIO_MAJOR  orb_ui_icon_studio
static const menu_row_t s_top[] = {
    /* PAIRED (K2 §9) took the first row from ABOUT, one place up: this is the
     * page that answers "who can write to this orb right now", and the row that
     * lets a new caller in (ABOUT's QR) is only useful once the owner can see
     * who is already let in — with the list capped at 8, the removal door has to
     * be reachable without a walk down first. */
    { "PAIRED",      PG_PAIRED,      NULL },
    { "ABOUT",       PG_ABOUT,       NULL },
    /* TZ is gone from the dial (owner ruling, 2026-11-01): the home location
     * sets the zone, and it is set from the hub, where a map and a city search
     * are a good experience and a character-per-press editor is not. Every
     * back_cur literal into this run moved up one with it. */
    { "DISPLAY",     PG_DISPLAY,     NULL },
    /* UNITS (weather-plan §2.1): one OS setting every app reads, set here or from
     * the hub. */
    { "UNITS",       PG_UNITS,       NULL },
    /* APPS is every app's one place (owner, 2026-11-07: "3 different places now
     * where apps show up ... way too disjointed"): the list, and per app one flat
     * page of its settings, its permissions and its doors. PERMISSIONS and the
     * per-app rows that followed exit are gone into it. The '*' this row can carry
     * is the refusal signal, not an ask (D19): an app the gate closed this boot. */
    { "APPS",        PG_APPS,        NULL },
    /* K1-4 (docs/specs/k1-4-dev-mode.md): developer mode is set here and nowhere
     * else — no LAN route reaches it, and the row itself only moves for two
     * physical presses. It joins the run without moving any other row, so every
     * back_cur into the run above keeps its number. */
    { "DEVELOPER",   PG_DEV,         NULL },
    /* O3 (docs/specs/o3-delivery-firmware.md): the site's road to this orb. Last in the run,
     * so no back_cur above moves. */
    { "STUDIO MODE", PG_STUDIO,      NULL },
    /* WL (docs/specs/wl-wifi-link-firmware.md §5): an orb set up without the site joins an
     * account over Wi-Fi. Last in the run, so no back_cur above moves. */
#ifdef CONFIG_ORB_LINK_UI
    { ORB_LINK_W_PAGE, PG_LINK,      NULL },
#endif
    /* BF37 (docs/specs/v192-fw-design.md §7): the major row, after the phone-connect row and
     * before the app run (ruling 6's "beside 'phone connect'"). Its label follows the link and
     * its press follows the label — label_top() says which door, act_link_major() opens it. The
     * two service rows above keep their entries: the finding was about reach, not about
     * deleting doors — so this row rides the run's tail, where nothing's back_cur moves. */
    { ORB_MENU_W_LINK_ACCOUNT, MENU_GO_NONE, act_link_major },
};

/* The top page's OS rows. CONFIG_ORB_LINK_UI off (the default since v1.9.15, owner 2026-11-30):
 * an UNLINKED orb shows no Link to account row. That row is the table's last entry, so leaving
 * it out moves no other row's number (every back_cur above keeps its row); a linked orb counts it,
 * because there it is the one-press Studio Mode row. */
static int top_os_n(void)
{
    int n = (int)(sizeof(s_top) / sizeof(s_top[0]));
#ifndef CONFIG_ORB_LINK_UI
    if (s_top[n - 1].act == act_link_major && !orb_studio_linked()) n--;
#endif
    return n;
}

/* §58: a row that is a sentence rather than an action ("More on Orb Manager") shows
 * it in a box over the list. While it is up the knob answers nothing else: a press,
 * a turn or a hold closes it, and the page under it is exactly as it was. */
static char s_note[200];

/* ---- the page table, and what its rows answer ------------------------------
 *
 * One block per page, in table order: its count, then its labels. What a page
 * draws and how many rows it has were the switches' two worst disagreements by
 * construction — row_text answered from its own switch arm and page_rows sized
 * it from another. They sit together here now, and "<- back" is named once per
 * page where the count says it exists. The top page's labels are the sub-table
 * plus the dynamic app run plus exit; the app page's are the registry's opt_*
 * answers through the D12 shape predicates above, which stay untouched. */

static int rows_top(void)     { return TOP_OS_N + app_rows() + 1; }   /* +1: exit */
static int rows_display(void) { return 3; }                     /* dim, timeout, back */
static int rows_units(void)   { return ORB_UNITS_KINDS + 1; }   /* temp, speed, dist, back */

/* The app counts every row it has; the shell decides how many of them are on
 * the glass, which is the whole of ruling D12 and the reason the count below
 * is not the app's number handed straight back. The +1 is the back row, and it
 * is outside the group: leaving a page must never depend on whether a header
 * happens to be open. */
static int rows_app(void)
{
    if (!s_app) return 0;
    return visible_rows(orb_app_opt_count(s_app)) + own_rows() + 1;
}

static void label_top(int row, char *out, size_t outsz, bool *sel_hi)
{
    out[0] = '\0';
    if (sel_hi) *sel_hi = false;
    /* Rows after the OS's own are the service pages, labelled with their TITLE;
     * the row after those is exit. Two ways to get this wrong and both read as
     * the knob being ignored: reading the dynamic run without bounds and letting
     * the exit case answer "exit" on a row that is really a page, and testing
     * only `>= TOP_OS_N` and sending the exit row looking for a page that is not
     * there. */
    if (row >= TOP_OS_N && row < TOP_EXIT) {
        const orb_app_t *a = app_row(row - TOP_OS_N);
        if (!a) { snprintf(out, outsz, "?"); return; }   /* unreachable: rows_top sized it */
        /* A service row answers its own state, asked through the same option
         * hooks that fill its page (D36): row 0's value is the one line that
         * says what the feature is doing right now, and the title alone says it
         * when there is nothing to report. A face row keeps the bare title,
         * exactly as before — its state is the glass itself. */
        const char *v = orb_app_is_menu_only(a) ? orb_app_opt_value(a, 0) : NULL;
        if (v && v[0])
            snprintf(out, outsz, "%s  (%s)", a->title ? a->title : a->slug, v);
        else
            snprintf(out, outsz, "%s", a->title ? a->title : a->slug);
        return;
    }
    if (row >= TOP_OS_N) { snprintf(out, outsz, "exit"); return; }
    const menu_row_t *r = &s_top[row];
    /* The marker is the refusal signal, not an ask: any app the gate closed
     * this boot leaves one '*' on the APPS row, and the owner reads it here
     * rather than being interrupted on the dial (D19). Nothing waits on an
     * answer. The row is the one that opens the app list — keyed to
     * its target, not to an index, so inserting a row above it moves the
     * marker along with the row. */
    if (r->to == PG_APPS && perms_denied())
        snprintf(out, outsz, "%s  *", r->label);
    else if (r->act == act_link_major)
        /* BF37 (v192 §7): the state-following row. The state word is the LINK, not the
         * session: a window that opens, idles out or relink-reopens while the menu is up leaves
         * this label reading `Studio Mode` exactly as before, because the row is the door to
         * the studio road and the link is what makes that road exist. The words mirror
         * orb.link.row-account / orb.link.row-studio in the words file; the icon slots this row
         * would paint into, if the list path grew one, are named above the table. */
        snprintf(out, outsz, "%s", !orb_studio_linked() ? ORB_MENU_W_LINK_ACCOUNT
                                   : orb_studio_on()    ? ORB_MENU_W_STUDIO_LEAVE
                                                        : ORB_MENU_W_STUDIO_MODE);
    else
        snprintf(out, outsz, "%s", r->label);
}

/* Which page a "<- back" row returns to, and on which row: both come from the
 * table row, which is where the count, the parent and the landing cursor live
 * together. The dynamic answers are the ordinal functions — a service page
 * lands on the top page's row that opened it (wherever that sits now), a card
 * file's doors on its row of APPS — and an app's own page, which go_back routes
 * to its row of APPS itself. An ordinal runs
 * before the leaving page's leave(), so it can still read the page's state.
 * go_back stays a name because the picker arms and the sentinel both speak it. */
static void go_back(void)
{
    /* An app's own page came from APPS, not from the top page's service run, and
     * lands on the app's row there (perm_row_of answers 0 for an app since gone). */
    if (s_pg == P(PG_APP) && s_app == &orb_app_themes_row && s_theme_of) {
        const orb_app_t *a = s_theme_of;       /* a Themes sub-menu: back to its app */
        s_theme_of = NULL;
        reopen_app(a, OWN_THEMES);
        return;
    }
    if (s_pg == P(PG_CAPS)) {                  /* the Permissions sub-menu likewise */
        reopen_app(orb_app_row((size_t)s_perm_slot), OWN_PERMS);
        return;
    }
    if (s_pg == P(PG_APP) && s_app && !orb_app_is_menu_only(s_app)) {
        go_to(PG_APPS, perm_row_of(s_app));
        return;
    }
    go_to(s_pg->back_to, s_pg->ordinal ? s_pg->ordinal() : s_pg->back_cur);
}

/* The sub-table's size, asked rather than spelled: the dispatcher needs it to
 * tell the OS rows from the dynamic run, and TOP_OS_N above is the same
 * sizeof from the other side. The agreement is one definition deep. */
static int top_os_rows(void) { return TOP_OS_N; }

/* Which of the dynamic rows a's own row is, or 0 when it is not in the run
 * (an app can stop declaring options between the press and the back). */
static int app_row_index(const orb_app_t *a)
{
    for (int i = 0; app_row(i); i++)
        if (app_row(i) == a) return i;
    return 0;
}

static void label_app(int row, char *out, size_t outsz, bool *sel_hi)
{
    if (!s_app) return;
    const int rows = orb_app_opt_count(s_app);
    if (row >= visible_rows(rows)) {
        label_own(row - visible_rows(rows), out, outsz, sel_hi);
        return;
    }
    /* The index the cursor holds is a POSITION ON THE GLASS, and the app answers
     * by its own row number. vis_to_row() is the only place that translation
     * happens, which is what keeps a closed group from being four different
     * functions' idea of a row to skip. */
    const int ar = vis_to_row(rows, row);
    if (ar < 0) { snprintf(out, outsz, "?"); return; }  /* unreachable: rows_app sized it */
    const orb_opt_kind_t k = drawn_kind(rows, ar);
    /* Label then value, in the shell's own words, off the app's answers: this is
     * the one line every options page shares, which is why the dial's theme page
     * and the browser's copy cannot drift. A group's value is the summary the
     * app gives for what is inside it, and nothing else: the shell does not
     * overwrite it with the open/closed state, because an always-open list
     * makes that fact echo the glass, and the owner asked the count instead
     * (2026-10-26). Items are indented, because a list that nests has to say
     * so on the glass and not only in the ABI. */
    const char *v = orb_app_opt_value(s_app, ar);
    if (v && v[0])
        snprintf(out, outsz, "%s%s  (%s)", k == OPT_ITEM ? "  " : "",
                 orb_app_opt_label(s_app, ar), v);
    else
        snprintf(out, outsz, "%s%s", k == OPT_ITEM ? "  " : "",
                 orb_app_opt_label(s_app, ar));
}
/* The units page: one row per quantity, each knob-edited through its choices. */
static const char *const UNIT_ROW[ORB_UNITS_KINDS] = { "temperature", "speed", "distance", "time", "pressure" };
static int unit_now(int kind)
{
    orb_units_t u;
    orb_units_get(&u);
    return kind == ORB_UNITS_TEMP ? u.temp : kind == ORB_UNITS_SPEED ? u.speed :
           kind == ORB_UNITS_TIME ? u.time : kind == ORB_UNITS_PRESSURE ? u.pressure : u.dist;
}
static void label_units(int row, char *out, size_t outsz, bool *sel_hi)
{
    (void)sel_hi;
    if (row < ORB_UNITS_KINDS)
        snprintf(out, outsz, "%s:  %s", UNIT_ROW[row], orb_units_label(row, unit_now(row)));
    else
        snprintf(out, outsz, "<- back");
}

static void label_display(int row, char *out, size_t outsz, bool *sel_hi)
{
    if (row == 0) {
        snprintf(out, outsz, "dim after idle:  %s",
                 idle_dim_enabled() ? "on" : "off");
        if (sel_hi) *sel_hi = idle_dim_enabled();
    } else if (row == 1) {
        char lab[16];
        timeout_label(lab, sizeof(lab));
        snprintf(out, outsz, "timeout:  %s", lab);
    } else {
        snprintf(out, outsz, "<- back");
    }
}


/* The headers. The app page answers with the app's own title, and the caps
 * page with that title qualified — a page about one app must never be read as
 * the list it came from. Static buffer, one writer, the LVGL task: same
 * reasoning as every painted string in this file. */
static const char *title_top(void)  { return "SETTINGS"; }   /* §61: the carousel calls it Settings */
static const char *title_app(void)
{
    static char t[48];
    if (s_app == &orb_app_themes_row && s_theme_of) {     /* §58: a Themes sub-menu */
        snprintf(t, sizeof t, "%.30s THEMES",
                 s_theme_of->title ? s_theme_of->title : s_theme_of->slug);
        return t;
    }
    return (s_app && s_app->title) ? s_app->title : "OPTIONS";
}
static const char *title_display(void) { return "DISPLAY"; }
static const char *title_units(void)   { return "UNITS"; }

/* The hint says what the two gestures do HERE, because a sub-menu that does
 * not name the gesture that leaves it is a page the owner is stuck on until
 * they hold the knob by accident (C8's lesson, from the other side). NULL
 * means the plain "push: open" — the top page, the app list, the landing
 * card nobody presses. The app page's own hint lost its second string on
 * 2026-10-26: back is a row and the group header is inert, so the plain
 * sentence is true again. */
static const char *hint_app(void)
{
    /* The plain answer. Back is a row, so the exit needs no clause; the group
     * header is inert, so the hint must not promise it answers a press. An app's
     * own page carries the removals too, but their second press is said by the
     * first one's prompt: a two-line hint here sat over the page's last row
     * (Gold, 2026-11-07), which a page this long always scrolls onto. */
    return "rotate: choose   push: change";
}
static const char *hint_display(void) { return "rotate: choose   push: change"; }
static const char *hint_units(void)   { return "rotate: choose   push: change"; }

/* The presses that answer without a page of their own: each posts the one job
 * the row names and repaints — showing "working..." while the single worker
 * gets to it. Nothing that can block runs on the task that paints the dial:
 * the dim setter nvs_commits, and the grant writes the broker's word. */
static void act_display(int row)
{
    /* The timeout row never lands here: it is knob-edited (edit_display). */
    if (row == 0) { job_post(job_dim_en, 0); repaint(); }
}

/* ---- K1-4: DEVELOPER (docs/specs/k1-4-dev-mode.md) -------------------------
 *
 * The page that turns developer mode on and off, and the only place in the
 * firmware that can. Its row reads the sigstore's flag, its two presses are the
 * UNINSTALL arm's own pattern (s_uninst_arm: arm on the first press of a row,
 * commit on the second press of the SAME row, a detent kills the arm — see
 * unarm_arms and the cursor path), and both presses must come from the encoder:
 * `input_router_press_physical()` is the router's raw latch, set before the
 * injection fold, so an h_screen press or an orb.inject frame can neither arm
 * this row nor confirm on it. It reads the latch at the two moments that matter
 * rather than trusting the caller's folded flag for the same reason
 * orb_app_confirm_gate takes the phys_ names: dispatch ordering is the router's
 * business and must not be able to colour a security gate.
 *
 * Every change restarts the orb (k1-design decision 6): the flag decides which
 * apps the boot rule lets LOAD, so mid-run there is nothing to unload or reload
 * honestly. The restart is the one-minute orb_jobs_reboot_soon job, not a call
 * from this task, and it is queued only once the write is accepted: a store that
 * refuses leaves the flag, the row and the uptime exactly as they were. */
static int  s_dev_arm = -1;    /* 0 = armed on the mode row; -1 = at rest       */
static bool s_dev_on_at_arm;   /* the flag as the first press found it: the way the toggle turns */
static bool s_dev_err;         /* the last confirm's write was refused          */
static bool s_dev_restarting;  /* the last confirm wrote; the reboot job is coming */

static void dev_disarm(void)
{
    s_dev_arm = -1;
}

static int rows_dev(void) { return 2; }                        /* the mode, the back */

static void label_dev(int row, char *out, size_t outsz, bool *sel_hi)
{
    if (row == 0) {
        /* One row, four states, in the order the owner earns them: the flag, the
         * arm's ask, the accepted write's answer, the refused write's. */
        if (sel_hi) *sel_hi = !s_dev_restarting && !s_dev_err;
        if (s_dev_restarting) snprintf(out, outsz, "restarting...");
        else if (s_dev_err)   snprintf(out, outsz, "could not save; nothing changed");
        else if (s_dev_arm == 0)
            snprintf(out, outsz, "%s",
                     s_dev_on_at_arm ? "press again to turn off (unsigned apps stop; restarts)"
                                     : "press again to turn on (unsigned apps run; restarts)");
        else {
            const bool on = orb_sigstore_devmode();
            snprintf(out, outsz, "developer mode:  %s", on ? "on" : "off");
            if (sel_hi) *sel_hi = on;            /* the switch's own word, lit when on */
        }
        return;
    }
    snprintf(out, outsz, "<- back");
}

static const char *title_dev(void) { return "DEVELOPER"; }
static const char *hint_dev(void)  { return "rotate: choose   push: change"; }

static void act_dev(int row)
{
    if (row != 0) return;                       /* "<- back" is go_back's, centrally */
    if (!input_router_press_physical()) {       /* an injected press never arms and */
        dev_disarm();                           /* never confirms — and it disarms   */
        repaint();
        return;                                 /* whatever was pending             */
    }
    if (s_dev_arm != 0) {                       /* first PHYSICAL press: ask        */
        s_dev_arm = 0;
        s_dev_on_at_arm = orb_sigstore_devmode();
        s_dev_err = false;
        s_dev_restarting = false;
        repaint();
        return;
    }
    /* second PHYSICAL press on the same row: the toggle, then the restart. */
    const esp_err_t e = orb_sigstore_set_devmode(!s_dev_on_at_arm);
    s_dev_arm = -1;                             /* the ask is spent either way */
    if (e != ESP_OK) {
        s_dev_err = true;                       /* `could not save; nothing changed` */
        repaint();
        return;                                 /* and no restart: nothing changed   */
    }
    s_dev_restarting = true;                    /* the row's `restarting...`          */
    orb_jobs_reboot_soon("developer mode");
    repaint();
}

/* ---- O3: STUDIO MODE (orb-os-net docs/specs/o3-delivery-design.md §9) ----------------------
 *
 * The first row is the session: on with its idle timer counting down, off, or why it cannot be
 * (not linked; the last end). A press turns it on or off. Then the owner's setting — the daily
 * check for updates (default on; it gates the update notice, the daily check-in runs while linked: R8) — then the check-in's notice, whose press opens a session that
 * asks for updates whatever was declined before ("check for updates now" when there is no
 * notice). Usage data has no row: it is the link's (owner ruling R1), on while linked.
 * SV 2a: after the setting, the owner's "Reachable remotely" switch (default on): off, the orb
 * holds no wait for the site's wake channel, whatever the site says. */
static int rows_studio(void) { return 5; }        /* session, check, reach, notice, back */

/* Wake 2b (§2.4): the reach state's word. The precedence that picks the state lives in
 * orb_reach_display; this row just wears whatever word it is given. */
static const char *reach_word(orb_reach_display_t d)
{
    switch (d) {
    case ORB_REACH_DISPLAY_NOCOVER: return ORB_MENU_W_REACH_NOCOVER;
    case ORB_REACH_DISPLAY_OFF:     return ORB_MENU_W_REACH_OFF;
    case ORB_REACH_DISPLAY_NOW:     return ORB_MENU_W_REACH_NOW;
    case ORB_REACH_DISPLAY_ASLEEP:
    default:                        return ORB_MENU_W_REACH_SLEEP;
    }
}

static void label_studio(int row, char *out, size_t outsz, bool *sel_hi)
{
    if (sel_hi) *sel_hi = false;
    if (row == 0) {
        if (sel_hi) *sel_hi = orb_studio_on();
        int x = 0, n = 0;
        if (orb_studio_on() && !orb_studio_step(&x, &n)) {
            /* v1.9.10: an open window says what this row's press does - it leaves */
            char left[16];
            const unsigned s = (unsigned)orb_studio_left_s() % 6000u;   /* the window is 15 min */
            snprintf(left, sizeof left, "%u:%02u", s / 60u, s % 60u);
            const char *w = ORB_MENU_W_STUDIO_LEAVE_ROW, *m = strstr(w, "{left}");
            if (m) snprintf(out, outsz, "%.*s%s%s", (int)(m - w), w, left, m + 6);
            else snprintf(out, outsz, "%s", w);
            return;
        }
        orb_studio_describe(out, (unsigned)outsz);
        return;
    }
    if (row == 1) {
        snprintf(out, outsz, "check for updates: %s", orb_studio_checkin_enabled() ? "on" : "off");
        return;
    }
    if (row == 2) {
        snprintf(out, outsz, "%s", reach_word(orb_reach_display_state()));
        return;
    }
    if (row == 3) {
        char n[64];
        orb_studio_notice(n, sizeof n);
        if (n[0]) snprintf(out, outsz, "%s - update", n);
        else snprintf(out, outsz, "check for updates now");
        return;
    }
    snprintf(out, outsz, "<- back");
}

static const char *title_studio(void) { return "STUDIO MODE"; }
static const char *hint_studio(void)  { return "push: designs from the site reach this orb"; }

static void act_studio(int row)
{
    if (row == 0) {
        if (orb_studio_on()) orb_studio_stop();
        else (void)orb_studio_start(false);
    } else if (row == 1) {
        orb_studio_set_checkin(!orb_studio_checkin_enabled());
    } else if (row == 2) {
        orb_reach_set_reachable(!orb_reach_reachable());
    } else if (row == 3) {
        (void)orb_studio_start(true);
    }
    repaint();
}

/* ---- WL: LINK TO ACCOUNT (docs/specs/wl-wifi-link-firmware.md §5) ----------------------
 *
 * The first row is the link: a PHYSICAL press asks the site for a code (the DEVELOPER page's
 * latch, read at the press: an injected press never starts one), any press stops one that
 * runs. While the code is up and the cursor is on that row, the list gives way to a QR for
 * <site>/link?c=<code>, the code itself is the title, and the line under the QR is the address
 * to type and the hardware id's tail (the site's confirm page names the same tail). After
 * LINK_QR_REST_US the QR gives way to the rows (an AMOLED left on a code burns, setup_view's
 * rule); a turn back to the row shows it again. The second row says where a link goes. Leaving
 * the page or the menu stops the link: the code is no longer on the glass. SM: when the link
 * runs on site A's move order, the header names site B instead of the code. */
#define LINK_QR_REST_US (120LL * 1000000)
static int64_t s_link_qr_until;                  /* the QR shows until then; 0 = not yet armed */

static bool link_qr_on(void)
{
    return s_armed && s_pg == P(PG_LINK) && s_cur == 0 &&
           orb_claim_link_state() == ORB_LINK_SHOWING && esp_timer_get_time() < s_link_qr_until;
}

static int rows_link(void) { return 4; }        /* the link, where it goes, the cable claim, back */

static void label_link(int row, char *out, size_t outsz, bool *sel_hi)
{
    if (sel_hi) *sel_hi = false;
    if (row == 0) {
        if (sel_hi) *sel_hi = orb_claim_link_state() != ORB_LINK_IDLE;
        orb_claim_link_row(out, (unsigned)outsz, !link_qr_on());
        return;
    }
    if (row == 1) {
        orb_claim_link_site(out, (unsigned)outsz);
        return;
    }
    if (row == 2) {                                /* BF §3: the cable claim's words, never the token */
        orb_claim_describe(out, (unsigned)outsz);
        return;
    }
    snprintf(out, outsz, "<- back");
}

static const char *title_link(void)
{
    static char code[ORB_LINK_USER_LEN + 1];
    static char moving[ORB_CLAIM_ORIGIN_MAX + 16];    /* SM: the words' header, site B's host in it */
    if (orb_claim_link_moving(moving, sizeof moving)) return moving;   /* SM: A's order, at B */
    if (link_qr_on() && orb_claim_link_glass(NULL, 0, code, sizeof code, NULL, 0)) return code;
    return ORB_LINK_W_PAGE;
}

static const char *hint_link(void) { return link_qr_on() ? ORB_LINK_W_HINT_CODE : ORB_LINK_W_HINT; }

static void act_link(int row)
{
    if (row != 0) return;                          /* the words row is inert; back is central */
    s_link_qr_until = 0;                           /* a new code arms its own two minutes */
    orb_claim_link_press(input_router_press_physical());   /* WL §1: a hand, never an injection */
    repaint();
}

static void leave_link(void) { orb_claim_link_leave(); }

/* ---- BF37: the major row's press (docs/specs/v192-fw-design.md §7, ruling 6) ----------
 *
 * The row is a door, and the link decides which door. Unlinked: PG_LINK verbatim — the same
 * page the service row opens, code, QR and all; this press duplicates no path, it just stands
 * nearer the top of the list. Linked: one press does everything ruling 6 asks — the standard
 * window opens through the service page's own ask (orb_studio_start(true), so the site's
 * answer carries any update waiting, and O3's one-session rule holds: a window already open
 * says no to the second ask and the open one keeps its clock), the green pill goes up at the
 * window's own hook inside orb_studio, and the glass leaves the way the exit row leaves, back
 * to the app it was worn on. A second session never rides this path, so a second pill never
 * does either. */
static void act_link_major(void)
{
    if (!orb_studio_linked()) { go_to(PG_LINK, 0); return; }
    /* v1.9.10 (bench v1.9.9 B2): with the window open the row reads "Leave Studio Mode" and one
     * press closes it (the pill goes down with it); the menu reopens on this row, so from the
     * dial the way out is hold, then press. */
    if (orb_studio_on()) orb_studio_stop();
    else (void)orb_studio_start(true);
    input_router_menu_exit();
}
/* ---- P5.3: APPS, its doors, and ABOUT (plan §7 items 2 and 4) --------------
 *
 * The catalog is the registry's installed tier (perm_rows/perm_row), because `orb_app_at()` hides the
 * shell's own entries and every faulted app, and a page whose job is the
 * owner's doors cannot afford to hide a faulted one — it is exactly the row
 * they come to retry.
 *
 * An app is installed or it is not (§43.3), so the row says one of three things:
 * `on the dial` (the entry the glass is showing), `installed` (on the carousel,
 * not showing), and `failed: <reason>` (C2's fault record, shown with its reason
 * verbatim — the orb_theme_scan rule that a row which cannot be used is still a
 * row that must be explained).
 *
 * `off` is the word now, and the word it replaced was a lie. This row read
 * `on card` since P5.3, naming the drop zone an app is copied FROM rather than
 * the state it is in: the bytes an installed row is drawn from live in the
 * `apps` partition (resolve_boot reads the slot headers), and the card copy is
 * only the transport — which is exactly why uninstall says "the card copy
 * stays". An owner who empties /sd/apps over USB and opens APPS then sees rows
 * claiming a location that has nothing in them (bench, orb-B, 2026-10-24, after
 * a host-side delete-all). `off` is the switch's own word, the same one the
 * door one row below uses and the same one the /apps page prints as
 * "turned off", so one state has one name across both surfaces.
 *
 * One press cannot carry the doors, so an app row opens PG_APPACT rather than
 * cycling anything. B5's cap shows here as a row of its own: an owner at 8 of 8
 * needs the page to say so before they look for something to uninstall.
 *
 * D38 grew the catalog past the registry. The dial's verbs are the hub's —
 * install, uninstall, remove from card — and install needs the card files that
 * are NOT on the dial, so the page now walks the card on the worker and lists
 * the snapshot's uninstalled rows under the installed ones. The snapshot is
 * the only card fact any page function reads: a two-second walk landing after
 * the owner rotated away can only ever enlarge a row set the paint already
 * owns, never repaint a page under the cursor. */
/* Forward: the page table and rows_apps() name these before this point's
 * definitions, exactly as the top of the file forwards the other page hooks.
 * The ACT_* enum and the helpers are defined below, beside their siblings. */
static int  card_rows_n(void);
static int  appact_id(int row);
static int  appact_n(void);
static const orbapp_scan_entry_t *card_subject(void);
static bool slug_on_dial(const char *slug);

static int rows_apps(void)   { return perm_rows() + card_rows_n() + 3; } /* +cap, +rotate, +back */
static int rows_appact(void) { return appact_n() + 1; }                  /* this subject's doors + back */
static const char *const ABOUT_CREDITS[] = {
    "maps  OpenStreetMap contributors",
    "openstreetmap.org/copyright",
    "tiles  OpenMapTiles, OpenFreeMap",
    "radar  LibreWXR (CC BY 4.0)",
    "weather  Open-Meteo (CC BY 4.0)",
};
#define ABOUT_CREDITS_N ((int)(sizeof ABOUT_CREDITS / sizeof ABOUT_CREDITS[0]))
static int rows_about(void)  { return 5 + ABOUT_CREDITS_N + 1; }   /* facts, credits, back */

/* ABOUT's first row is the address, and with the cursor on it (the page opens
 * there) the glass shows a QR code for the orb's own page instead of the list:
 * a phone on the same Wi-Fi scans it and lands where the settings live. An
 * orb with no address has nothing to point at, so the row stays a row. */
enum { ABOUT_ROW_ADDR = 0 };
static bool about_qr_on(void)
{
    return s_armed && orb_net_ip_str()[0] &&
           ((s_pg == P(PG_ABOUT) && s_cur == ABOUT_ROW_ADDR) || s_pg == P(PG_PHONE));
}

/* The subject PG_APPACT is showing, by registry index when it is on the dial
 * (an installed app's own page, PG_APP, sets it too, so its doors are these), and by snapshot index when it is a card file
 * the dial does not run. The two two-press arms are held as the subject's
 * token: a subject that can no longer be pointed at cannot fire. */
static int s_door_slot  = -1;
static int s_doormode   = 0;                      /* 0 registry row, 1 card file */
static int s_card_sub   = -1;
static int s_uninst_arm = -1;
static int s_cardrm_arm = -1;
/* K2 §9: the PAIRED list's removal arm — the row, and the name that was on it
 * when the press armed. The name rides along because the list is another
 * caller's state: the hub can remove a caller between the two presses, and an
 * arm that fired at whatever slid into the row would delete a caller nobody
 * confirmed. unarm_arms() is the only other way out. */
static int  s_paired_arm = -1;
EXT_RAM_BSS_ATTR static char s_paired_arm_name[33];   /* PSRAM (integration-9) */

/* The card walk's snapshot — the menu's private copy of h_apps_list's card
 * tier, sized at the listing's own cap. s_card_n reads -1 until the first walk
 * lands, and until then the catalog is the registry alone. */
EXT_RAM_BSS_ATTR static orbapp_scan_entry_t s_card_ent[ORB_APP_SCAN_MAX];   /* PSRAM: internal RAM is the DMA ring's (2026-11-09) */
static int s_card_n = -1;

/* The pending press's subject, stashed at press time for the worker: jobs
 * carry an int and names do not fit in one. The queue runs one job at a time
 * and job_post drops a press while one is outstanding, so at most one set is
 * ever pending. */
static char s_pend_stem[ORB_FILES_MAX_NAME + 1];
static char s_pend_slug[ORBAPP_SLUG_MAX];
static char s_pend_title[ORBAPP_TITLE_MAX];

/* A card row is a catalog row when the slug it claims holds no dial row, and
 * a refused file — header unreadable — is listed too, so the owner can see and
 * erase the file the page will not install. */
static bool slug_on_dial(const char *slug)
{
    const orb_app_t *a = (slug && slug[0]) ? orb_app_find_slug(slug) : NULL;
    return a && a->installed;
}
static int card_rows_n(void)
{
    if (s_card_n < 0) return 0;
    int n = 0;
    for (int i = 0; i < s_card_n; i++)
        if (!slug_on_dial(s_card_ent[i].slug)) n++;
    return n;
}
static const orbapp_scan_entry_t *card_row_at(int i)
{
    if (s_card_n < 0) return NULL;
    for (int k = 0; k < s_card_n; k++) {
        if (slug_on_dial(s_card_ent[k].slug)) continue;
        if (i-- == 0) return &s_card_ent[k];
    }
    return NULL;
}
static int card_row_pos(const orbapp_scan_entry_t *e)
{
    if (!e || s_card_n < 0) return 0;
    int i = 0;
    for (int k = 0; k < s_card_n; k++) {
        if (slug_on_dial(s_card_ent[k].slug)) continue;
        if (&s_card_ent[k] == e) return i;
        i++;
    }
    return 0;
}

/* The APPACT subject, re-resolved on every read: a file the hub installed or
 * erased between two repaints retires its door page the same way an
 * uninstalled app's registry row retired it before D38. */
static const orbapp_scan_entry_t *card_subject(void)
{
    if (!s_doormode || s_card_n < 0 || s_card_sub < 0 || s_card_sub >= s_card_n)
        return NULL;
    const orbapp_scan_entry_t *e = &s_card_ent[s_card_sub];
    return slug_on_dial(e->slug) ? NULL : e;
}
static int door_subject(void) { return s_doormode ? 1000 + s_card_sub : s_door_slot; }

/* The doors this subject answers, in the order an owner wants them. A registry
 * row always carries both removals, led by retry when the OS stopped it after two
 * faults (C2). The old "show on the dial" door went 2026-11-07 (owner): the app list
 * and the carousel open apps, and the door swapped the glass behind the router's
 * back. The removals do not depend on the state, because an app the owner cannot
 * use is still an app they may want gone. A card
 * file gets install plus remove-from-card, which the worker answers honestly when
 * the card holds nothing. Install and uninstall are mutually exclusive by
 * construction: the dial holds a runnable slot or it does not. */
enum { ACT_INSTALL = 0, ACT_UNINSTALL, ACT_CARDRM };

static int appact_id(int row)
{
    int ids[4], n = 0;
    if (s_doormode) {
        const orbapp_scan_entry_t *e = card_subject();
        if (!e) return -1;
        if (e->err == ESP_OK) ids[n++] = ACT_INSTALL;
        ids[n++] = ACT_CARDRM;
    } else {
        const orb_app_t *a = s_door_slot >= 0 ? orb_app_row((size_t)s_door_slot) : NULL;
        if (!a) return -1;
        /* The two removals every registry row owns, led by "retry" — C2's fault
         * clear — only when the OS stopped the app after two faults. There is no
         * off state (§43.3).
         * The removals stand whether or not the row runs — an owner who cannot use
         * an app is an owner who may want it gone. The card door rides the worker's
         * honesty, not a pre-check here: `g_scan_n == 0` at press time means the
         * walk had not landed on this page yet, and the door answers "the card held
         * no copy" rather than the page guessing (bench, orb-B 2026-10-24). */
        if (a->failed) ids[n++] = ACT_INSTALL;
        ids[n++] = ACT_UNINSTALL;
        ids[n++] = ACT_CARDRM;
    }
    return (row >= 0 && row < n) ? ids[row] : -1;
}
static int appact_n(void)
{
    int n = 0;
    while (appact_id(n) >= 0) n++;
    return n;
}

/* Cancel the armed removals, and take their prompts off the status row with
 * them. The arm and the yellow prompt are one fact — this row awaits its
 * second press — so every cancel clears both, or the glass keeps offering a
 * press the arm no longer honors. Bench, orb-B 2026-10-24: the owner pressed
 * uninstall, rotated away without confirming, and the row went back to plain
 * `uninstall` under a line still reading "press uninstall again to confirm".
 *
 * The line goes ONLY while it is still a removal arm's own words. Anything the
 * worker published since the first press overwrote it, and that answer belongs
 * to the owner: rotating the knob is not a reason to lose a refusal they have
 * not read yet. So the test is on the text, not on a flag that would have to
 * be kept honest at every other write. */
static void unarm_arms(void)
{
    s_uninst_arm = -1;
    s_cardrm_arm = -1;
    dev_disarm();                  /* K1-4: the developer arm never survives a cursor
                                    * move, and every long press runs this too */
    s_paired_arm = -1;
    s_paired_arm_name[0] = '\0';
    if (strstr(s_ui.status, "press uninstall again to confirm") ||
        strstr(s_ui.status, "press again to erase the card copy") ||
        strstr(s_ui.status, "press again to remove"))
        s_ui.status[0] = '\0';
}

static int ord_appact(void)
{
    /* Which APPS row this subject is on, so back lands where the owner came
     * from even if the row moved underneath them. A card file's ordinal sits
     * after the registry run, in the catalog's own card tier. */
    if (s_doormode) return perm_rows() + card_row_pos(card_subject());
    const orb_app_t *a = orb_app_row((size_t)s_door_slot);
    return a ? perm_row_of(a) : 0;
}

/* Which entry the glass is showing, by the registry's own answer plus the row's
 * own active bit: one rule, asked in one place, so the catalog's "on the dial"
 * and the door page's "showing on the dial" cannot start disagreeing about who
 * is on the glass. */
static bool app_on_glass(const orb_app_t *a)
{
    return a == orb_app_current() || a->active;
}

static void label_apps(int row, char *out, size_t outsz, bool *sel_hi)
{
    if (sel_hi) *sel_hi = false;
    const int n = perm_rows(), cn = card_rows_n();
    if (row >= n + cn) {
        if (row == n + cn) {   /* B5's cap, on the glass rather than in a manual */
            snprintf(out, outsz, "%d of %d slots used", n, ORB_APP_CAP);
            return;
        }
        if (row == n + cn + 1) {   /* §59: the rotation, knob-edited (edit_apps) */
            char t[24];
            rot_text(rot_choice(), t, sizeof t);
            snprintf(out, outsz, "Rotate apps  (%s)", t);
            return;
        }
        snprintf(out, outsz, "<- back");
        return;
    }
    if (row >= n) {                              /* D38: the card tier */
        const orbapp_scan_entry_t *c = card_row_at(row - n);
        if (!c) { snprintf(out, outsz, "?"); return; }
        snprintf(out, outsz, c->err == ESP_OK ? "%.42s  on the card" : "%.42s  cannot install",
                 c->title[0] ? c->title : c->stem);
        return;
    }
    const orb_app_t *a = perm_row(row);
    if (!a) { snprintf(out, outsz, "?"); return; }    /* rows_apps sized it */
    if (a->failed) {
        /* Verbatim from the broker's fault record — the same sentence the
         * ledger and the /apps page print. */
        snprintf(out, outsz, "%s  failed: %s", a->title ? a->title : a->slug,
                 orb_svc_fault_reason(a));
        return;
    }
    const bool on_glass = app_on_glass(a);
    snprintf(out, outsz, "%s%s  %s", orb_svc_denied_mask(a) ? "* " : "",
             a->title ? a->title : a->slug, on_glass ? "on the dial" : "installed");
}

static void act_apps(int row)
{
    const int n = perm_rows(), cn = card_rows_n();
    if (row >= n + cn) { go_back(); repaint(); return; }       /* the cap/back rows */
    if (row >= n) {
        /* A card file's door page, armed the same way the registry rows arm
         * theirs — the subject is this page's business, set here and read by
         * every appact function through card_subject(). */
        const orbapp_scan_entry_t *c = card_row_at(row - n);
        if (!c) { go_back(); repaint(); return; }
        s_doormode = 1;
        s_card_sub = (int)(c - s_card_ent);
        s_door_slot = -1;
        go_to(PG_APPACT, 0);
        repaint();
        return;
    }
    const orb_app_t *a = perm_row(row);
    if (!a) { go_back(); repaint(); return; }
    /* An installed app's one page (2026-11-07): its settings, permissions and
     * doors, armed through PG_APP's own open hook. */
    s_pages[PG_APP].open(a);
    repaint();
}

static const char *title_apps(void) { return "APPS"; }

/* §59: the Rotate apps row edits by knob through its interval choices, off first. */
static void fmt_apps(int row, int32_t v, char *out, size_t outsz)
{
    (void)row;
    char t[24];
    rot_text((int)v, t, sizeof t);
    snprintf(out, outsz, "Rotate apps  (%s)", t);
}
static void commit_apps(int row, int32_t v) { (void)row; job_post(job_rot_every, (int)v); }
static bool edit_apps(int row, menu_edit_t *e)
{
    if (row != perm_rows() + card_rows_n() + 1) return false;
    e->r = (knob_range_t){ 0, ROT_N - 1, false, 1 };
    e->v = rot_choice();
    e->fmt = fmt_apps;
    e->commit = commit_apps;
    return true;
}
static const char *hint_apps(void)  { return "rotate: choose   push: open"; }

/* Leaving the list ends the door page's claim on a subject and both arms with
 * it: an arm that outlived its page would remove on the next press anywhere.
 * The entry asks the worker for a card walk, so the install tier is as fresh
 * as the last time the owner stood on this page; the walk lands by repaint,
 * never under the cursor (see the snapshot rule above). */
static void enter_apps(void)
{
    s_theme_of   = NULL;
    s_door_slot  = -1;
    s_doormode   = 0;
    s_card_sub   = -1;
    unarm_arms();
    job_post(job_scan, 0);
}

/* The doors this subject answers, in the order appact_id() lays them out. D38
 * cut the enable switch and §43.3 the state with it: an app is installed or
 * not, a faulted one gets a retry row (C2's fault clear), and every subject
 * gets uninstall and
 * remove-from-card. The row count and label are one function, so a page cannot
 * draw a door its press would refuse. */
static void label_door(int id, char *out, size_t outsz, bool *sel_hi)
{
    if (sel_hi) *sel_hi = false;
    const bool armed_u = (s_uninst_arm == door_subject());
    const bool armed_c = (s_cardrm_arm == door_subject());
    switch (id) {
    case ACT_INSTALL: {
        /* The label follows the press: a card file installs; a faulted row retries
         * (C2's fault clear). An app is installed or not — there is no third word. */
        const orb_app_t *a = s_doormode ? NULL : orb_app_row((size_t)s_door_slot);
        snprintf(out, outsz, (a && a->failed) ? "retry" : "install");
        return;
    }
    case ACT_UNINSTALL:
        /* The arm is stated on the row, not only in the status line: the owner
         * who walks back to this row after a detent sees the press is armed. */
        snprintf(out, outsz, "uninstall%s", armed_u ? " - press again" : "");
        return;
    case ACT_CARDRM:
        snprintf(out, outsz, "remove from card%s", armed_c ? " - press again" : "");
        return;
    default: snprintf(out, outsz, "<- back"); return;
    }
}

static const char *title_appact(void)
{
    static char act_title[48];
    if (s_doormode) {
        const orbapp_scan_entry_t *e = card_subject();
        snprintf(act_title, sizeof act_title, "%.42s APP",
                 e ? (e->title[0] ? e->title : e->stem) : "?");
        return act_title;
    }
    const orb_app_t *a = orb_app_row((size_t)s_door_slot);
    snprintf(act_title, sizeof act_title, "%s APP",
             a && a->title ? a->title : a ? a->slug : "?");
    return act_title;
}
/* Two rows remove something for good — uninstall and remove-from-card — so the
 * hint names the second press rather than letting a single push stand for
 * consent on either. */
static const char *hint_appact(void) { return "rotate: choose   push: run   removals need two presses"; }

/* slot in the high bits, a one-bit action low. Same shape as cap_pack
 * for the same reason: this is the whole contract between a press and a write,
 * and the host suite builds packs against it directly. */
static int door_pack(const orb_app_t *a, int on)
{
    return (orb_app_index_of(a) << 2) | (on ? 1 : 0);
}

/* Stash the subject's identity for the worker: the arm prompt, the outcome
 * line, and the removal itself all need the name, and jobs cross the task
 * boundary carrying an int. Call on the LVGL task, at press time, before the
 * door's own gate can move the cursor. */
static void appact_stash(void)
{
    s_pend_stem[0] = s_pend_slug[0] = s_pend_title[0] = '\0';
    if (s_doormode) {
        const orbapp_scan_entry_t *e = card_subject();
        if (!e) return;
        strlcpy(s_pend_stem,  e->stem,  sizeof s_pend_stem);
        strlcpy(s_pend_slug,  e->slug,  sizeof s_pend_slug);
        strlcpy(s_pend_title, e->title, sizeof s_pend_title);
        return;
    }
    const orb_app_t *a = orb_app_row((size_t)s_door_slot);
    if (!a) return;
    strlcpy(s_pend_slug, a->slug, sizeof s_pend_slug);
    /* The card file an installed app came from is filed under its slug — that
     * is h_app_upload's own naming rule — so stem and slug agree here, and the
     * remove-from-card job re-walks to catch a file filed some other way. */
    strlcpy(s_pend_stem, a->slug, sizeof s_pend_stem);
    if (a->title) strlcpy(s_pend_title, a->title, sizeof s_pend_title);
}
static const char *appact_name(void)
{
    return s_pend_title[0] ? s_pend_title
         : s_pend_slug[0]  ? s_pend_slug
         : s_pend_stem[0]  ? s_pend_stem : "?";
}

static void label_appact(int row, char *out, size_t outsz, bool *sel_hi)
{
    label_door(appact_id(row), out, outsz, sel_hi);
}

static void act_door(int id);
static void act_appact(int row)
{
    const int id = appact_id(row);
    if (id < 0) { go_to(PG_APPS, 0); repaint(); return; }   /* the back row, or subject gone */
    act_door(id);
}

/* ---- one app's page: settings, then Themes and Permissions, then doors -------------
 * 2026-11-07, twice. The owner found an app in three places — PERMISSIONS, APPS and
 * its own settings row at the top — and asked for one: an installed app's PG_APP page
 * is the whole of it. A flat page with every theme and cap on it then read as too
 * much, so the two lists are sub-menus: the page is the settings its manifest shows
 * on the dial (the app's own opt_* answers, above), a Themes row and a Permissions
 * row, then the doors APPACT has always drawn, by the same ids. A card file nobody
 * installed keeps APPACT itself. The service pages (USB Drive, Sound) and the Themes
 * sub-menu are PG_APP too, and own none of this. */
static bool app_owned(const orb_app_t *a)
{
    return a && a->kind == ORB_APP_KIND_APP && a->installed && !orb_app_is_menu_only(a);
}

/* The owner caps the Permissions sub-menu lists for a: declared ones, and any it
 * was refused — the undeclared reach is the one refusal that says something about
 * the app. */
static int own_cap(const orb_app_t *a, int i)
{
    const uint32_t m = orb_svc_declared(a) | orb_svc_denied_mask(a);
    for (int c = 0; c < N_OWNER_CAPS; c++)
        if ((m & (1u << OWNER_CAPS[c])) && i-- == 0) return c;
    return -1;
}
static int own_caps_n(const orb_app_t *a)
{
    int n = 0;
    while (own_cap(a, n) >= 0) n++;
    return n;
}

/* The page's own rows after the settings, in order: Themes when the card holds any
 * of the app's, Permissions when it declared or reached for a cap, then the doors. */
static bool own_has_themes(const orb_app_t *a)
{
    /* or none on the card and a reason to say so (theme-cache-plan: why it is missing) */
    return themes_page_count_for(a->slug) > 0 || orb_theme_absent(a->slug, NULL, NULL, 0);
}
/* §59: the In rotation row stands only while the rotation is on. */
static bool own_rotating(void) { orb_rotation_t r; orb_rotation_get(&r); return r.on; }
static int own_at(int i)                     /* OWN_* or a door id, -1 past the end */
{
    if (!app_owned(s_app)) return -1;
    if (own_has_themes(s_app) && i-- == 0) return OWN_THEMES;
    if (own_caps_n(s_app) > 0 && i-- == 0) return OWN_PERMS;
    if (own_rotating() && i-- == 0) return OWN_ROT;
    return appact_id(i);
}
static int own_rows(void)
{
    int n = 0;
    while (own_at(n) != -1) n++;
    return n;
}
/** The page row of an own row, so a sub-menu's back lands on the row that opened it. */
static int own_row_of(int what)
{
    for (int i = 0; own_at(i) != -1; i++)
        if (own_at(i) == what) return visible_rows(orb_app_opt_count(s_app)) + i;
    return 0;
}

static void label_own(int i, char *out, size_t outsz, bool *sel_hi)
{
    if (sel_hi) *sel_hi = false;
    const int what = own_at(i);
    if (what == OWN_THEMES) {
        const char *on = themes_page_active_for(s_app->slug);
        const int n = themes_page_count_for(s_app->slug);
        const char *why = NULL;
        if (orb_theme_absent(s_app->slug, &why, NULL, 0) && why)
            snprintf(out, outsz, "Themes  (%s)", why);       /* what is missing, not a count */
        else if (on) snprintf(out, outsz, "Themes  (%.30s)", on);
        else    snprintf(out, outsz, "Themes  (%d)", n);
        return;
    }
    if (what == OWN_PERMS) {
        int nd = 0, ng = 0;
        for (int k = 0; own_cap(s_app, k) >= 0; k++) {
            const uint32_t bit = 1u << OWNER_CAPS[own_cap(s_app, k)];
            if (orb_svc_declared(s_app) & bit) nd++;
            if ((orb_svc_declared(s_app) & bit) && (orb_svc_grants(s_app) & bit)) ng++;
        }
        snprintf(out, outsz, "Permissions  (%d of %d)%s", ng, nd,
                 orb_svc_denied_mask(s_app) ? "  *" : "");
        return;
    }
    if (what == OWN_ROT) {
        const bool in = orb_rotation_takes_part(s_app->slug);
        if (sel_hi) *sel_hi = in;
        snprintf(out, outsz, "In rotation  (%s)", in ? "yes" : "no");
        return;
    }
    if (what >= 0) { label_door(what, out, outsz, sel_hi); return; }
    snprintf(out, outsz, "<- back");
}

static void act_own(int i)
{
    if (!app_owned(s_app)) { go_back(); repaint(); return; }
    const int what = own_at(i);
    if (what == OWN_THEMES) {
        const orb_app_t *a = s_app;
        if (themes_page_count_for(a->slug) == 0) { repaint(); return; }   /* only a reason */
        /* §61: the themes as a carousel over the page, which stays as it is under the
         * held glass and is where a Back or a hold returns. The text list stays the
         * answer when the carousel cannot run. */
        if (theme_strip_open(a)) return;
        go_to(PG_APP, 0);                       /* leaves this page: disarms it */
        themes_page_for(a->slug);
        s_theme_of = a;
        s_pages[PG_APP].open(&orb_app_themes_row);
        repaint();
        return;
    }
    if (what == OWN_PERMS) {
        s_perm_slot = orb_app_index_of(s_app);
        go_to(PG_CAPS, 0);
        repaint();
        return;
    }
    if (what == OWN_ROT) {
        job_post(job_rot_member, (orb_app_index_of(s_app) << 1) |
                                 (orb_rotation_takes_part(s_app->slug) ? 0 : 1));
        repaint();                                      /* shows "working..." */
        return;
    }
    if (what >= 0) act_door(what);
}

/* ---- the Permissions sub-menu: one row per cap, a press toggles it (D19) ---------- */
static int rows_caps(void)
{
    const orb_app_t *a = orb_app_row((size_t)s_perm_slot);
    return (a ? own_caps_n(a) : 0) + 1;
}
static void label_caps(int row, char *out, size_t outsz, bool *sel_hi)
{
    if (sel_hi) *sel_hi = false;
    const orb_app_t *a = orb_app_row((size_t)s_perm_slot);
    const int c = a ? own_cap(a, row) : -1;
    if (c < 0) { snprintf(out, outsz, "<- back"); return; }
    const uint32_t bit = 1u << OWNER_CAPS[c];
    const bool dcl = (orb_svc_declared(a) & bit) != 0;
    const bool g   = (orb_svc_grants(a) & bit) != 0;
    const bool ref = (orb_svc_denied_mask(a) & bit) != 0;
    if (sel_hi) *sel_hi = g;           /* the highlight answers "what is the state" */
    snprintf(out, outsz, "%s:  %s%s", orb_svc_cap_name(OWNER_CAPS[c]),
             !dcl ? "not declared" : g ? "allowed" : "revoked", ref ? " *" : "");
}
static const char *title_caps(void)
{
    static char t[48];
    const orb_app_t *a = orb_app_row((size_t)s_perm_slot);
    snprintf(t, sizeof t, "%.30s PERMISSIONS", a && a->title ? a->title : a ? a->slug : "?");
    return t;
}
static const char *hint_caps(void) { return "rotate: choose   push: toggle"; }
static void act_caps(int row)
{
    const orb_app_t *a = orb_app_row((size_t)s_perm_slot);
    if (!a) { go_to(PG_APPS, 0); repaint(); return; }
    /* One press, one toggle: the broker is the single authority on what a toggle
     * may do, so an undeclared cap posts too and the line reports the refusal. */
    job_post(job_grant, cap_pack(a, own_cap(a, row)));
    repaint();                                          /* shows "working..." */
}

/* Back out of a sub-menu onto its app's page, cursor on the row that opened it; an
 * app uninstalled meanwhile lands on the list instead. */
static void reopen_app(const orb_app_t *a, int what)
{
    if (!a || !app_owned(a)) { go_to(PG_APPS, 0); return; }
    go_to(PG_APP, 0);
    s_pages[PG_APP].open(a);
    s_cur = own_row_of(what);
}

static void act_door(int id)
{
    appact_stash();
    switch (id) {
    case ACT_INSTALL:
        /* Faulted registry row: the press is C2's fault clear. Uninstalled card
         * file: the press installs it from the card, the hub's one-press shape. */
        if (s_doormode) {
            /* The copy is the worker's; the line is said now, so the press shows at
             * once rather than after a big app's card read and flash write. */
            snprintf(s_ui.status, sizeof(s_ui.status), "\"%.40s\": installing...",
                     appact_name());
            job_post(job_install_card, 0);
        } else {
            const orb_app_t *a = orb_app_row((size_t)s_door_slot);
            if (!a) { go_to(PG_APPS, 0); repaint(); return; }
            job_post(job_clear, door_pack(a, 1));
        }
        repaint();
        return;
    case ACT_UNINSTALL:
        /* Two presses, same row. Moving the cursor clears the arm (see
         * menu_view_apply_input), so a subject the owner rotated away from can
         * never fire on the next press. */
        if (s_uninst_arm != door_subject()) {
            s_uninst_arm = door_subject();
            snprintf(s_ui.status, sizeof(s_ui.status),
                     "\"%.33s\": press uninstall again to confirm", appact_name());
            repaint();
            return;
        }
        unarm_arms();
        /* Card-mode subjects carry no uninstall row (appact_id), so the row
         * that armed here always names a registry row. */
        job_post(job_uninstall, door_pack(orb_app_row((size_t)s_door_slot), 0));
        repaint();
        return;
    case ACT_CARDRM: {
        if (s_cardrm_arm != door_subject()) {
            s_cardrm_arm = door_subject();
            snprintf(s_ui.status, sizeof(s_ui.status),
                     "\"%.27s\": press again to erase the card copy", appact_name());
            repaint();
            return;
        }
        unarm_arms();
        job_post(job_cardrm, door_subject());
        repaint();
        return;
    }
    default:
        return;
    }
}

static void job_clear(void *arg)
{
    const int pack = *(const int *)arg;
    const int slot = pack >> 2;
    ui_t out; memset(&out, 0, sizeof out);
    const orb_app_t *a = orb_app_row((size_t)slot);
    /* The row can go between the press and the worker (an uninstall from the
     * browser, a reboot that resolved the slot away); say so rather than guess. */
    if (!a) { snprintf(out.status, sizeof out.status, "that press found no app"); worker_publish(&out); return; }
    /* The status line is 72 bytes and a whole title has to fit beside the
     * sentence, so the door is asked for a line that fits. */
    char why[48] = "";
    const esp_err_t e = orb_app_clear_faults(a->slug, why, sizeof why);
    snprintf(out.status, sizeof out.status, "\"%s\": %s",
             a->title ? a->title : a->slug,
             e == ESP_OK ? "fault cleared - it runs after the reboot" : why);
    worker_publish(&out);
}

/* D38: the card walk, on the worker. The snapshot is the menu's whole knowledge
 * of files the dial does not run; the walk's own refusals ride with it, so the
 * catalog can list a damaged file rather than silently omit it (the scan's own
 * rule, mirrored). A refused walk leaves the count at zero rather than stale:
 * a page that lists files the card would not name is worse than a bare tier. */
static void job_scan(void *arg)
{
    (void)arg;
    ui_t out; memset(&out, 0, sizeof out);
    const int n = orb_app_scan(s_card_ent, ORB_APP_SCAN_MAX);
    s_card_n = n < 0 ? 0 : n;
    themes_page_walk();      /* §58: each app's Themes row is ready when its page opens */
    worker_publish(&out);
}

/* Install a card file the dial does not run — one press, the hub's shape. The
 * worker runs the ladder synchronously, as every other dial door does; an
 * installed app is on the carousel (a code app after the install's own reboot). */
static void job_install_card(void *arg)
{
    (void)arg;
    ui_t out; memset(&out, 0, sizeof out);
    char why[48] = "";
    const esp_err_t e = s_pend_stem[0]
        ? orb_app_install(s_pend_stem, why, sizeof why) : ESP_ERR_NOT_FOUND;
    if (e != ESP_OK) {
        snprintf(out.status, sizeof out.status, "\"%.30s\": %.33s",
                 appact_name(), why[0] ? why : "the install was refused");
        worker_publish(&out);
        return;
    }
    snprintf(out.status, sizeof out.status, "\"%s\": installed", appact_name());
    const int n = orb_app_scan(s_card_ent, ORB_APP_SCAN_MAX);   /* the tier moved */
    s_card_n = n < 0 ? 0 : n;
    worker_publish(&out);
}

static void job_uninstall(void *arg)
{
    const int slot = *(const int *)arg >> 2;
    ui_t out; memset(&out, 0, sizeof out);
    const orb_app_t *a = orb_app_row((size_t)slot);
    if (!a) { snprintf(out.status, sizeof out.status, "that switch found no app"); worker_publish(&out); return; }
    char why[48] = "";                       /* fits the line, as above */
    /* The name is copied first: a successful uninstall frees the row, and `a`
     * then points at a zeroed entry whose slug is NULL — formatting it took the
     * dial down on every uninstall from the menu (Gold, 2026-11-07). */
    char slug[ORBAPP_SLUG_MAX], name[ORBAPP_TITLE_MAX];
    strlcpy(slug, a->slug, sizeof slug);
    strlcpy(name, a->title ? a->title : a->slug, sizeof name);
    const esp_err_t e = orb_app_uninstall(slug, why, sizeof why);
    /* The card file survives on purpose (B4), and the line says so: an owner
     * who reads a bare "uninstalled" looks for the app on the card next time
     * and finds it, which reads as if the first refusal had been a lie. */
    snprintf(out.status, sizeof out.status, "\"%.30s\": %.33s", name,
             e == ESP_OK ? "uninstalled, the card copy stays" : why);
    if (e == ESP_OK) {                        /* the tier moved: the file is installable */
        const int n = orb_app_scan(s_card_ent, ORB_APP_SCAN_MAX);
        s_card_n = n < 0 ? 0 : n;
    }
    worker_publish(&out);
}

/* D38: remove from card. The verb's one promise is the hub's: the app leaves
 * the dial AND the card, in that order — uninstall first, so a power cut
 * between the two leaves a file the owner can reinstall from, never a slot
 * wearing a name the card no longer holds. The worker re-walks to find the
 * file rather than trusting the press-time snapshot: a hub upload may have
 * filed it under a different stem, and the card is the truth. */
static void job_cardrm(void *arg)
{
    (void)arg;
    ui_t out; memset(&out, 0, sizeof out);
    char why[48] = "";
    bool uninstalled = false;
    if (s_pend_slug[0] && slug_on_dial(s_pend_slug)) {
        const esp_err_t e = orb_app_uninstall(s_pend_slug, why, sizeof why);
        if (e != ESP_OK) {
            snprintf(out.status, sizeof out.status, "\"%.30s\": %.33s",
                     appact_name(), why[0] ? why : "the uninstall was refused");
            worker_publish(&out);
            return;
        }
        uninstalled = true;
    }
    const int n = orb_app_scan(s_card_ent, ORB_APP_SCAN_MAX);
    s_card_n = n < 0 ? 0 : n;
    int hit = -1;
    for (int i = 0; n > 0 && i < n; i++)
        if ((s_pend_slug[0] && s_card_ent[i].slug[0] &&
             strcmp(s_card_ent[i].slug, s_pend_slug) == 0) ||
            (s_pend_stem[0] && strcmp(s_card_ent[i].stem, s_pend_stem) == 0)) {
            hit = i;
            break;
        }
    if (hit < 0) {
        snprintf(out.status, sizeof out.status,
                 uninstalled ? "\"%.30s\": uninstalled; the card held no copy"
                             : "\"%.30s\": the card held no copy", appact_name());
        worker_publish(&out);
        return;
    }
    char rel[24 + ORB_FILES_MAX_NAME];
    snprintf(rel, sizeof rel, "apps/%s.orbapp", s_card_ent[hit].stem);
    int rem = 0;
    const esp_err_t e = orb_sd_fm_rm(rel, false, &rem);
    if (e != ESP_OK)
        snprintf(out.status, sizeof out.status, "\"%.30s\": the card refused the delete",
                 appact_name());
    else
        snprintf(out.status, sizeof out.status,
                 uninstalled ? "\"%.30s\": gone from the dial and the card"
                             : "\"%.30s\": erased from the card", appact_name());
    worker_publish(&out);
}

/* ---- K2 §9: the PAIRED list --------------------------------------------------
 *
 * Who can write to this orb, from the auth store's own answers, and the door
 * that takes that away. Read fresh on every repaint — the hub can pair a caller
 * or delete one while this page is on the glass, and a list cached here would be
 * a claim about the device rather than a reading of it. The count and the labels
 * both ask, so a page cannot draw a row its press would refuse.
 *
 * Removal is two presses on the same row, the app doors' shape: the first arms
 * the sentence on the row itself, the second answers. A detent ends the arm with
 * every other arm (unarm_arms), and re-entering the page ends it too, because
 * rows move when the list moves and an arm keyed to a position could otherwise
 * delete whoever slid into it. */

/* Days since 1970-01-01 in the orb's own zone. Hinnant's civil-days, hand-rolled
 * for the same reason orb_net.c's copy is: this newlib exports localtime_r and
 * gmtime_r but no timegm(), so there is no function to ask for the day number of
 * a UTC timestamp. Measured through localtime_r, which is what makes "today" the
 * owner's today and not the hub's. */
static long paired_local_day(time_t at)
{
    struct tm lt;
    if (!localtime_r(&at, &lt)) return 0;
    long y = (long)lt.tm_year + 1900;
    const long m = (long)lt.tm_mon + 1, d = (long)lt.tm_mday;
    y -= (m <= 2);
    const long era = (y >= 0 ? y : y - 399) / 400;
    const long yoe = y - era * 400;
    const long doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    const long doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

/* Last use, in the words the owner reads. Three honest answers and one that
 * refuses to guess: the sentinel 0 needs no clock ("never used"); before the
 * first SNTP the stored timestamp says nothing about how long ago, and a
 * subtraction from 1970 would print a number of days that is a lie about the
 * device's history, so the row says the clock is the reason (orb_net's own rule
 * for the dial: a stale reading beats a fabricated one). */
static void paired_use_phrase(char *out, size_t outsz, uint32_t last_use)
{
    if (last_use == 0) { snprintf(out, outsz, "never used"); return; }
    if (!orb_net_time_synced()) { snprintf(out, outsz, "used (no clock)"); return; }
    const long days = paired_local_day(time(NULL)) - paired_local_day((time_t)last_use);
    if (days <= 0) { snprintf(out, outsz, "used today"); return; }   /* a stepped clock can read ahead */
    snprintf(out, outsz, "used %ld day%s ago", days, days == 1 ? "" : "s");
}

static int rows_paired(void)
{
    const int n = orb_net_paired_count();
    return (n > 0 ? n : 1) + 1;        /* +1: back. An empty list still shows one row. */
}

static void label_paired(int row, char *out, size_t outsz, bool *sel_hi)
{
    if (sel_hi) *sel_hi = false;
    out[0] = '\0';
    const int n = orb_net_paired_count();
    const int callers = n > 0 ? n : 1;                  /* the empty list's one inert row */
    if (row >= callers) { snprintf(out, outsz, "<- back"); return; }
    if (n <= 0) { snprintf(out, outsz, "nobody is paired"); return; }
    char name[33];
    const char *kind = "";
    uint32_t last = 0;
    if (!orb_net_paired_row(row, name, sizeof name, &kind, &last)) {
        snprintf(out, outsz, "?");                      /* the list moved under the paint */
        return;
    }
    if (s_paired_arm == row && !strcmp(s_paired_arm_name, name)) {
        snprintf(out, outsz, "press again to remove %.14s", name);
        return;
    }
    char use[40];                     /* paired_use_phrase's %ld worst case: "used <20 digits> days ago" */
    paired_use_phrase(use, sizeof use, last);
    /* `name  kind  used …` on a 320 px strip of 14 px text: the name gives way
     * first, because the kind and the phrase are the two facts the owner cannot
     * get from the name alone, and a name clipped at the end still reads as the
     * caller they named. Two spaces, the ABOUT rows' own separator: the shipped
     * face carries no middot, and the glyph floor check says so. */
    int room = 40 - (int)(strlen(kind) + strlen(use)) - 6;
    if (room < 4) room = 4;
    snprintf(out, outsz, "%.*s  %s  %s", room, name, kind && kind[0] ? kind : "?", use);
}

static void act_paired(int row)
{
    const int n = orb_net_paired_count();
    if (n <= 0 || row >= n) return;        /* the inert empty row; the back row is activate()'s */
    char name[33];
    const char *kind = "";
    uint32_t last = 0;
    if (!orb_net_paired_row(row, name, sizeof name, &kind, &last)) {
        s_paired_arm = -1;
        s_paired_arm_name[0] = '\0';
        repaint();
        return;
    }
    if (s_paired_arm == row && !strcmp(s_paired_arm_name, name)) {
        const bool gone = orb_net_paired_remove_row(row);
        s_paired_arm = -1;
        s_paired_arm_name[0] = '\0';
        /* Says which one, and says a refusal: orb_net keeps RAM and NVS in step
         * here, so the only way this row is still on the glass after the press is
         * that somebody else removed it first. */
        snprintf(s_ui.status, sizeof s_ui.status, gone ? "\"%.20s\" removed"
                                                       : "\"%.20s\": already gone", name);
    } else {
        s_paired_arm = row;
        strlcpy(s_paired_arm_name, name, sizeof s_paired_arm_name);
        snprintf(s_ui.status, sizeof s_ui.status, "\"%.20s\": press again to remove", name);
    }
    repaint();
}

static void enter_paired(void)
{
    /* Rows move when the list moves, so an arm carried across a visit is an arm
     * on a position, and a position is not a caller. */
    s_paired_arm = -1;
    s_paired_arm_name[0] = '\0';
}

static const char *title_paired(void) { return "PAIRED"; }
static const char *hint_paired(void)
{
    /* The empty list cannot be chosen out of or removed from, so it does not
     * claim a door it will not open — ABOUT's inert wording. */
    return orb_net_paired_count() > 0 ? "rotate: choose   push: remove"
                                      : "rotate: read   push: nothing here";
}

/* ABOUT is a read-only list and says so in its hint: five facts, then the data the
 * OS draws from and whose it is, no press that changes anything. Every getter here
 * is a RAM read — no NVS, no card, no queue — so the page paints instantly and
 * cannot answer "working...".
 *
 * The credits (radar-plan §2.4, weather-plan): OpenStreetMap's licence asks for
 * its address "in an easily locatable part of the application" beside the credit
 * the glass shows when a map first appears (orb_map_credit.c), and Open-Meteo's
 * and LibreWXR's data are CC BY 4.0. */
static void label_about(int row, char *out, size_t outsz, bool *sel_hi)
{
    if (sel_hi) *sel_hi = false;
    switch (row) {
    case ABOUT_ROW_ADDR:
        /* The row the page opens on, and the one that shows the QR: with the
         * cursor here the list gives way to the code (about_qr_on). */
        snprintf(out, outsz, "address  %s", orb_net_ip_str()[0] ? orb_net_ip_str() : "none (not on Wi-Fi)");
        return;
    case 1:
        snprintf(out, outsz, "firmware  %s", esp_app_get_description()->version);
        return;
    case 2:
        snprintf(out, outsz, "card  %s",
                 orb_sd_mounted() ? (orb_sd_card_id()[0] ? orb_sd_card_id() : "mounted")
                                  : "none");
        return;
    case 3:
        snprintf(out, outsz, "installed  %d of %d", perm_rows(), ORB_APP_CAP);
        return;
    case 4:
        {
            char zl[ORB_HOME_ZONE_MAX];
            orb_home_zone_label(zl, sizeof zl);
            snprintf(out, outsz, "zone  %s", zl);
        }
        return;
    default:
        if (row >= 5 && row < 5 + ABOUT_CREDITS_N) { snprintf(out, outsz, "%s", ABOUT_CREDITS[row - 5]); return; }
        snprintf(out, outsz, "<- back");
        return;
    }
}

static const char *title_about(void) { return "ABOUT"; }
/* §67.9: the carousel's Phone card opens this: the code for the orb's settings page and
 * nothing else, so a phone on the same Wi-Fi gets there without knowing the address. Its one
 * row is the exit (back_to MENU_GO_EXIT), so any press goes back to the app it came from. */
static int  rows_phone(void) { return 1; }
static void label_phone(int row, char *out, size_t outsz, bool *sel_hi)
{
    (void)row;
    if (sel_hi) *sel_hi = false;
    snprintf(out, outsz, "%s", orb_net_ip_str()[0] ? "back" : "not on Wi-Fi: back");
}
static const char *title_phone(void) { return "ON YOUR PHONE"; }
/* The QR's own painter prints the address under the code, so the hint only says what to do. */
static const char *hint_phone(void)
{
    return orb_net_ip_str()[0] ? "scan with a phone on this Wi-Fi" : "push: back";
}
static const char *hint_about(void)  { return about_qr_on() ? "scan with a phone on this Wi-Fi" : "rotate: read   push: nothing here"; }


/* ---- D38: the share card ---------------------------------------------------
 *
 * A share window parks the display's tile ring on purpose — that memory is
 * what funds the MSC storage object (orb_usb_msc.c) — so from the handover to
 * the reclaim reboot no frame reaches the glass. Before this page existed the
 * window froze on whatever the USB Drive row list happened to be: a dead menu
 * with a spinner's status line, which owners read as a lock-up. The card is
 * what the freeze preserves instead: what the orb gave, where it went, and the
 * one gesture that takes it back. It carries no rows because during a window
 * there is nothing to choose and one thing to press.
 *
 * The router calls menu_view_share_gate() on every poll while the window is
 * open (orb_app_share_gate, input_router.c): the card paints on the way in, the
 * closing words once on the way out, and any repaint that lands a normal menu
 * page in between gets the card back on the next poll. Every press or hold
 * anywhere on the dial becomes the stop. PG_SHARE is reachable from no row —
 * only the window itself puts it on the glass — and it survives disarm and
 * re-entry, because during a window it is the only page that is true. */
/* What the LAST repaint put on the glass: -1 means a normal menu page, 0 the
 * open card, 1 the closing card. The gate repaints on the edge rather than
 * trusting that a card which froze the ring is still the frame the panel holds,
 * because the home switch's own show hook and a worker result landing in
 * menu_view_service() both repaint this screen during a window — and frozen menu
 * rows are the dead door this card exists to replace. */
static int s_share_painted = -1;
/* What the glass holds while the reclaim reboot is in flight. Saying "saved" and
 * "wait for the clock" here is the whole point of the state existing: the owner's
 * last write to the card happened on the host, and the next thing they see is a
 * dial that is about to go dark on its own. */
static const char *const s_share_closing =
    "Stopping the share. Anything the computer wrote is on the card now. "
    "Wait for the clock.";

static int rows_share(void) { return 0; }
static void label_share(int row, char *out, size_t outsz, bool *sel_hi)
{
    (void)row;
    if (sel_hi) *sel_hi = false;
    snprintf(out, outsz, "%s", "press the knob to stop sharing");
}
static const char *title_share(void) { return "USB SHARED"; }
static const char *hint_share(void)
{
    /* One block, because the card paints this as its only body of words: the
     * fact (what the host has, write access named while it is true), what waits
     * inside it (so a frozen dial does not read as lost files), then the door and
     * the reboot stated with it — the stop IS the reboot, the only exit the mode
     * has, and saying so before the press is what keeps the press from reading as
     * the second half of a lock-up. Pure ASCII, so the fold pass cannot grow it in
     * the card's own 160-byte scratch. */
    return "The orb's card is the computer's disk now. Your files, themes and apps "
           "are inside it, and the computer can change them. Press the knob to stop "
           "sharing. The orb restarts and takes the card back.";
}

/** The share card's claim on the glass, one poll at a time. True means the
 *  window spent this poll's knob, so the router stops there. */
bool menu_view_share_gate(bool press)
{
#if CONFIG_ORB_USB_MSC
    if (!orb_usb_msc_window_open()) return false;
    const bool closing = orb_usb_msc_stopping();
    const int  want    = closing ? 1 : 0;
    /* Claim the page before anything can repaint this screen: the home switch
     * below runs the menu's show hook, and a menu that paints its rows or its
     * landing card over a frozen ring is the dead door this page replaced. */
    s_pg  = P(PG_SHARE);
    s_cur = 0;
    /* A boot-claim window can open under the clock, and a store that resumes
     * onto its own page can move the dial again afterwards. So the ask repeats
     * on every poll that finds it off home, not once per window. set_screen()
     * re-activates a target it already holds, so the != guard must stay. */
    if (input_router_current() != orb_app_home()) input_router_home();
    /* Paint on the edge only: the card goes up once per window, the closing
     * words once, and any repaint that landed a normal page in between — a
     * worker result, an activate's show hook — puts the card back. */
    if (s_share_painted != want) {
        repaint();
        if (!closing) ESP_LOGI(TAG, "share card up — the knob is the door");
    }
    if (press) (void)orb_usb_msc_request_stop();
    return true;                      /* the window spent this poll's knob */
#else
    (void)press;
    return false;
#endif
}

/* ---- K1-2: the knob confirm card --------------------------------------------------
 *
 * An OTA that the version order cannot bless (older, or a differently-built same
 * release) asks the owner with this card: the words of the ask, and the seconds
 * left of the handler's patience. Like the share card it is forced over any
 * page and paints on the edge — but its claim is narrower and deliberate: the
 * router hands it the PHYSICAL knob values, latched before the injection fold,
 * so a bench turn or an h_screen press can never answer it (input_router.c).
 * A press allows; a turn or a long press cancels; the timeout cancels by itself.
 * The ask lives in orb_confirm.c; the card only reads and answers it.
 *
 * The card is not a table page (see PG_CONFIRM): it has no rows and no door, so
 * it needs none of the rows_/label_/title_/hint_ hooks the table dispatches —
 * repaint() below draws it straight from the pending ask. */
static const menu_page_t *s_confirm_prev;              /* the page under the card      */
static bool s_confirm_on;                              /* the card is on the glass     */
static bool s_confirm_took;                            /* the card pulled the glass off home */
static uint32_t s_confirm_secs;                        /* seconds the last paint named */

/** The card's claim on the dial, one poll at a time. True means the ask spent
 *  this poll's PHYSICAL knob — injected values never reach here, and while the
 *  card is up no event reaches an app or the menu either.
 *
 *  F4 (bench, Bronze, 2026-11-19): claiming the MENU's page is not taking the
 *  glass. With the clock current the card painted on the menu's screen and no
 *  card was ever seen; the orb waited its 60 s and refused, while the same ask
 *  under Settings appeared at once. The card now goes where the pairing card
 *  goes — home, on every poll that finds the glass off home — and gives the
 *  glass back the pairing card's way when the ask ends, so the entry that stood
 *  under it returns on its own. The menu's own page is remembered, and walked
 *  back to, only when the card came up over the menu itself. */
bool menu_view_confirm_gate(int32_t delta, bool press, bool lpress)
{
    const char *t, *b; uint32_t left;
    if (!orb_confirm_pending(&t, &b, &left)) {
        if (!s_confirm_prev) return false;  /* no card up: the ordinary poll */
        /* The ask ended — answered, refused, or past its window — and the card is
         * what the glass holds. Step off, once: the memory of the page under the
         * card doubles as the card-up flag, so no later poll says the exit twice,
         * and the up-edge below keys on it rather than on s_pg, which the home
         * switch's show hook can put a normal page back on. */
        const menu_page_t *prev = s_confirm_prev;
        const bool took = s_confirm_took;
        s_confirm_prev = NULL;
        s_confirm_took = false;
        s_confirm_on   = false;             /* a later ask is a fresh ask     */
        if (took) {
            /* The glass showed an entry other than home when the ask arrived:
             * give it back the way the pairing card comes off, to the entry the
             * router remembers under the shell. */
            ESP_LOGI(TAG, "confirm ask over — the glass goes back where it stood");
            input_router_menu_exit();
        } else {
            if (prev) s_pg = prev;
            repaint();
        }
        return false;                                 /* the poll is the dial's again */
    }
    if (!s_confirm_prev) {                            /* the up-edge, once per ask */
        s_confirm_prev = s_pg;
        s_confirm_took = input_router_current() != orb_app_home();
        idle_dim_activity("card");  /* a dimmed glass lights for the ask */
    }
    /* Claim the page before anything can repaint this screen: the home switch
     * below runs the menu's show hook, and a landing card painted over an ask
     * waiting for a hand is the door this card exists to be (the pairing
     * card's order). Re-claimed on every poll, because that show hook can put
     * a normal page back while the ask is still open. */
    s_pg  = P(PG_CONFIRM);
    s_cur = 0;
    /* Every poll that finds the glass off home goes back home: set_screen()
     * re-activates a target it already holds, so the pairing card's != guard
     * must stay (and it re-asks for the glass if anything moved it underneath
     * the card). The switch's disarm puts PG_LANDING back, so the page is
     * claimed again after it (F9; this card still drew, because repaint asks
     * orb_confirm_pending() first, but the page was the landing's until the
     * next poll). */
    if (input_router_current() != orb_app_home()) {
        input_router_home();
        s_pg  = P(PG_CONFIRM);
        s_cur = 0;
    }
    /* Paint on the edge and at the second: the card is one frame when it goes
     * up, then one line of its own text moves once a second until it leaves. */
    if (!s_confirm_on || left != s_confirm_secs) repaint();
    if (press) orb_confirm_answer(true);
    else if (delta || lpress) orb_confirm_answer(false);
    return true;                            /* the ask spent this poll's knob */
}



/* ---- K2 §9: the pairing card ------------------------------------------------
 *
 * A caller has begun a pairing and the orb has committed to a code; the owner's
 * hand is the second factor (k2-design §3). The card is the whole dial while
 * that waits, for the same reason the share card is: a pairing the owner cannot
 * see is a pairing they will not answer, and a card half-hidden behind a page
 * they have to walk to is the difference between a door and a trap.
 *
 * The router calls menu_view_pair_gate() on every poll (input_router.c), next
 * after the share gate — the share window outranks this one, because during a
 * window no frame reaches the panel at all and a card painted under it is a
 * painting of the past. The poll's gesture belongs to the card absolutely: a
 * press is the yes, a turn or a long press is the no, and what the router's own
 * K2 block left there is only ever a hand, because it erased the injected and
 * control events first (§7). PG_PAIR is reachable from no row: only a live
 * pairing puts it on the glass, and only the pairing ending takes it off.
 *
 * Three states, all of them the gate's:
 *   s_pair_up      — the card is the dial, so its exit is owed once.
 *   s_pair_painted — what the LAST repaint drew (-1 a normal page, 0 the card),
 *                    which is how a card that a worker's repaint overwrote gets
 *                    put back, and how the exit is not said twice.
 *   the code, name and kind — the words the painter reads, refreshed only when
 *                    the pairing changed, so the encode and the fold run per
 *                    pairing rather than per poll. */
static int   s_pair_up;
static int   s_pair_painted = -1;      /* stamped 0 by repaint()'s card branch and again by
                                      * the gate below: twice because a host build stubs
                                      * the paint, once would not be enough to see it   */
static char  s_pair_code[8];             /* "123 456": the code, with its space  */
EXT_RAM_BSS_ATTR static char s_pair_name[33];   /* PSRAM; who is asking, as they named themselves */
static const char *s_pair_kind = "";     /* "manager" "phone" "sdk" "key"        */
EXT_RAM_BSS_ATTR static char  s_pair_copy[224];  /* the body, once per pairing — PSRAM (F2),
                                                   * CPU-only text read by the painter */

static int rows_pair(void) { return 0; }  /* nothing to choose: one gesture to make */
static void label_pair(int row, char *out, size_t outsz, bool *sel_hi)
{
    (void)row;
    if (sel_hi) *sel_hi = false;
    snprintf(out, outsz, "%s", "press the knob to pair");
}
static const char *title_pair(void) { return "PAIR"; }
static const char *hint_pair(void)  { return s_pair_copy; }

/* The number the two screens compare, painted with the space the phone's copy
 * uses, so the owner is matching the same seven characters on both glasses. */
static void pair_code(char *out, size_t outsz, const char code[7])
{
    if (strlen(code) == 6) snprintf(out, outsz, "%.3s %.3s", code, code + 3);
    else snprintf(out, outsz, "%s", code);   /* never 6 digits: show what came */
}

/* The card's one body of words: who, what they want, the test, and both doors.
 * The caller names itself, so this is the only place a pairing can be read as
 * somebody's request rather than the orb's; the fixed half is pure ASCII, so the
 * fold pass cannot grow it in the card's own scratch. */
static void pair_copy_build(void)
{
    snprintf(s_pair_copy, sizeof s_pair_copy, "\"%.32s\" (%.8s) wants to pair. "
             "If your screen shows the same number, press the knob. "
             "Turn it to cancel.", s_pair_name, s_pair_kind);
}

bool menu_view_pair_gate(int32_t delta, bool press, bool lpress)
{
    char code[7], name[33];
    const char *kind = "";
    if (!orb_net_pair_on_glass(code, name, &kind)) {
        if (!s_pair_up) return false;                /* the ordinary poll */
        /* The pairing is over — answered, refused, or past its answer window —
         * and the card is what the glass holds. Take it off the way every other
         * way out of the menu does, once: the owner pressed on the card or the
         * caller gave up, and either way the dial goes back to whatever it was
         * showing before the pairing began rather than to a settings page nobody
         * asked for while a stranger was knocking. */
        s_pair_up = false;
        s_pair_painted = -1;
        ESP_LOGI(TAG, "pairing over — the card comes off the glass");
        input_router_menu_exit();
        return false;                                /* the poll is the dial's again */
    }
#if CONFIG_ORB_USB_MSC
    /* The share window outranks the pairing: the router already asked it first,
     * and this guard is the window that opened between the two asks. */
    if (orb_usb_msc_window_open()) return false;
#endif
    char want_code[8];
    pair_code(want_code, sizeof want_code, code);
    /* Claim the page before anything can repaint this screen: the home switch
     * below runs the menu's show hook, and a landing card painted over a pairing
     * that is waiting for a hand is the door this card exists to be. */
    s_pg  = P(PG_PAIR);
    s_cur = 0;
    const bool was_up = s_pair_up;
    s_pair_up = true;
    if (!was_up) idle_dim_activity("card");  /* a dimmed glass lights for the pairing */
    if (input_router_current() != orb_app_home()) {
        input_router_home();
        /* F9 (bench 2026-11-20): the switch's disarm is the menu's set_armed(false),
         * which puts PG_LANDING back and paints it, so the claim above does not
         * survive it. Claimed again, or the edge paint below draws SETTINGS /
         * push to open over a card the knob is still answering. */
        s_pg  = P(PG_PAIR);
        s_cur = 0;
    }
    /* Paint on the edge: once per pairing, once more when a *different* pairing
     * takes its place (a second caller after a timeout), and again whenever a
     * worker's repaint or a home switch put a normal page back on the glass. */
    if (s_pair_painted != 0 || strcmp(want_code, s_pair_code) || strcmp(name, s_pair_name)) {
        strlcpy(s_pair_code, want_code, sizeof s_pair_code);
        strlcpy(s_pair_name, name, sizeof s_pair_name);
        s_pair_kind = kind && kind[0] ? kind : "";
        pair_copy_build();
        repaint();
        s_pair_painted = 0;                        /* repaint stamps this; stamped again so
                                                     * the edge holds with the paint stubbed  */
        if (!was_up)
            ESP_LOGI(TAG, "pairing card up for \"%.32s\" (%s) — the knob is the answer",
                     s_pair_name, s_pair_kind);
    }
    if (press) orb_net_pair_answer(true);            /* the yes wins a poll that had both */
    else if (delta != 0 || lpress) orb_net_pair_answer(false);
    return true;                                     /* the card spent this poll's knob */
}

/* ---- k2b-3: the factory-reset card ----------------------------------------------
 *
 * A caller who is already paired — Orb Manager, a phone, an SDK caller with a
 * user-authorized key — has asked the orb to forget itself, and k2b-1 committed
 * the ask to the core's one-card slot with an answer window running. This is the
 * glass half of it, and it is the whole door: the card takes the dial the way the
 * pairing card takes it, and the physical knob is the only hand that can press it.
 *
 * The difference from a pairing is the reason the card exists. A pairing asks the
 * owner to check a number the caller can already see; an erase asks for something
 * no screen on the caller's side can prove, and an erase confirmed from the device
 * being erased is not a confirmation. So there is no number on this card, its body
 * says what goes and what stays, and every event that did not come off the encoder
 * is thrown away upstream (input_router.c) before this gate is ever asked. The
 * request's own page keeps showing its pending state and polling: the answer that
 * counts is the one the knob gives. (§3.3)
 *
 * Four states, all of them the gate's:
 *   s_reset_up       — the card is the dial, so its exit is owed once.
 *   s_reset_painted  — what the LAST repaint drew (-1 a normal page, 0 the card):
 *                      twice-stamped for the pairing card's reason, that a host
 *                      build stubs the paint and a worker's repaint must be seen.
 *   s_reset_yes      — the press landed. Only this card's own press can set it,
 *                      which is what makes the knob the door: the core answers a
 *                      confirming press once and the glass then stops asking it.
 *   the name, kind and copy — the words the painter reads, refreshed once per card
 *                      so the fold runs per ask rather than per poll. */
static int  s_reset_up;
static int  s_reset_painted = -1;
static bool s_reset_yes;                 /* this card's press landed; the body changed */
EXT_RAM_BSS_ATTR static char s_reset_name[33];  /* PSRAM; who asked, as they named themselves        */
static const char *s_reset_kind = "";    /* "manager" "phone" "sdk" "key"              */
EXT_RAM_BSS_ATTR static char s_reset_copy[208];  /* the body, once per ask; PSRAM (F2): the
                                           * painter reads it with its own CPU. The WAITING
                                           * form is the long one, at 154 bytes with a
                                           * 32-byte name and an 8-byte kind */

static int rows_reset(void) { return 0; }  /* nothing to choose: one gesture to make */
static void label_reset(int row, char *out, size_t outsz, bool *sel_hi)
{
    (void)row;
    if (sel_hi) *sel_hi = false;
    /* The short form of the body's one instruction, and after the press the whole
     * instruction: what is left to say is what is happening. Three dots, not the one
     * glyph: the face carries no U+2026 and dial_text() folds it to these same three
     * bytes at the paint boundary, so this is the design's row written in the
     * characters the house asks for on the glass. */
    snprintf(out, outsz, "%s",
             s_reset_yes ? "erasing..." : "press the knob to erase");
}
static const char *title_reset(void) { return "RESET"; }
static const char *hint_reset(void)  { return s_reset_copy; }

/* The card's one body of words. Before the press it is the ask, in the caller's
 * own name, with the scope stated rather than a "are you sure" that would leave
 * the owner doing the arithmetic: the three things this erases, the one thing it
 * does not, and both doors. After the press it is what is happening now, and it
 * stays on the glass until the restart takes the orb down (k2b-design §3.3). */
static void reset_copy_build(void)
{
    if (s_reset_yes) {
        snprintf(s_reset_copy, sizeof s_reset_copy,
                 "Erasing. The orb restarts as a new orb in a moment.");
        return;
    }
    snprintf(s_reset_copy, sizeof s_reset_copy, "\"%.32s\" (%.8s) asks to erase this orb: "
             "Wi-Fi, settings and pairings. Apps stay. Press the knob to erase. "
             "Turn it to cancel.", s_reset_name, s_reset_kind);
}

bool menu_view_reset_gate(int32_t delta, bool press, bool lpress)
{
    char name[33];
    const char *kind = "";
    if (!orb_net_reset_on_glass(name, &kind)) {
        if (!s_reset_up) return false;               /* the ordinary poll */
        /* The ask is gone — erased, cancelled, refused by its own window, or
         * answered on a glass we never saw it leave — and the card is what the dial
         * holds. Take it off the way the pairing card comes off, once: back to
         * whatever this screen was before somebody asked to wipe it, because
         * nobody navigating from home was part of the decision. */
        s_reset_up = false;
        s_reset_painted = -1;
        s_reset_yes = false;                         /* a later ask is a fresh ask */
        ESP_LOGI(TAG, "factory reset ask over — the card comes off the glass");
        input_router_menu_exit();
        return false;                                /* the poll is the dial's again */
    }
#if CONFIG_ORB_USB_MSC
    /* The share window outranks the erase: during a window no frame reaches the
     * panel at all, and the card that says "shared" is the truer one. */
    if (orb_usb_msc_window_open()) return false;
#endif
    /* Claim the page before anything can repaint this screen, for the pairing
     * card's reason: the home switch below runs the menu's show hook, and a home
     * screen painted over an erase waiting for a hand is how a door becomes a trap. */
    s_pg  = P(PG_RESET);
    s_cur = 0;
    const bool was_up = s_reset_up;
    s_reset_up = true;
    if (!was_up) idle_dim_activity("card");  /* a dimmed glass lights for the erase */
    if (input_router_current() != orb_app_home()) {
        input_router_home();
        s_pg  = P(PG_RESET);                     /* the pairing card's F9 re-claim */
        s_cur = 0;
    }
    /* Paint on the edge: once per ask, once more when a *different* caller's card
     * takes its place, once more when a press turns the ask into an erasing (the
     * painted flag drops below so this block runs again), and whenever a worker's
     * repaint or a home switch put a normal page back on the glass. The words are
     * rebuilt from the states here, so a repaint that arrives late cannot put a
     * spent ask back on the screen. */
    if (s_reset_painted != 0 || strcmp(name, s_reset_name)) {
        if (strcmp(name, s_reset_name)) {            /* a different card: a fresh ask */
            strlcpy(s_reset_name, name, sizeof s_reset_name);
            s_reset_kind = kind && kind[0] ? kind : "";
            s_reset_yes = false;
        }
        reset_copy_build();
        repaint();
        s_reset_painted = 0;                        /* repaint stamps this; stamped again so
                                                      * the edge holds with the paint stubbed  */
        if (!was_up)
            ESP_LOGI(TAG, "factory reset card up for \"%.32s\" (%s) — the knob is the door",
                     s_reset_name, s_reset_kind);
    }
    /* The gesture, last and only while the ask is still open: a press is the yes and
     * the core decides whether it is the one that counts (its own arm delay makes a
     * press in the first 1.5 s neither a yes nor a no, §3.2), and a turn or a hold is
     * the no. Once the yes lands the knob is spent — the card says Erasing and
     * answers nothing, because no second press can unerase an orb. The yes repaints
     * on the spot rather than on the next poll: the words on the glass are a promise
     * about the knob, and leaving the promise up one poll after the owner already
     * committed is the one state here that would be a lie. */
    if (!s_reset_yes) {
        if (press) {
            if (orb_net_reset_answer(true)) {
                s_reset_yes = true;
                reset_copy_build();
                repaint();
                s_reset_painted = 0;
            }
        } else if (delta != 0 || lpress) orb_net_reset_answer(false);
    }
    return true;                                     /* the card spent this poll's knob */
}



/* ---- wm-3 §3.1: the moved card -------------------------------------------------
 *
 * A Wi-Fi try (§1.2) finished `joined`: the orb is on a new network now, at an
 * address nobody here knows, and the phone in the owner's hand is still pointed at
 * the old one. The card is the answer to that moment — the orb's new address as a
 * code to scan and as words to read, with the glass's own invite in the fragment so
 * the phone that scans it lands already half-paired (§2.2, no knob press needed).
 *
 * It is the reset card's shape, and deliberately less than it: nothing here waits
 * for a decision. There is no yes and no no, so the knob's only honest job is to
 * put the card away (any physical event does it, §3.1), and after two minutes the
 * card goes down by itself because the owner who was going to scan it either did or
 * did not. Coming down cancels the invite: a code on a glass nobody looked at is a
 * door left open for no reason.
 *
 * The card is forced over any page from the same position in the poll as the reset
 * card (input_router.c), under the share window, the confirm ask, the pairing card
 * and the reset card, and it gives the glass back exactly where it stood.
 *
 *   s_moved_up       — the card is the dial, so its exit is owed once.
 *   s_moved_painted  — what the LAST repaint drew (-1 a normal page, 0 the card),
 *                      twice-stamped for the pairing card's reason.
 *   s_moved_until    — ms of the monotonic clock; the card's own two minutes.
 *   s_moved_invite   — whether the code up carries an invite, which is what makes
 *                      "the invite stopped being live" a reason to come down.
 *   the two buffers  — the code's URL and the address in words under it, built once
 *                      and wiped on the way out. */
#define MOVED_UP_MS   120000     /* §3.1: two minutes, and no longer */
#define MOVED_NOTE_MS 4000       /* §3.2: the paired note's own life */

static int     s_moved_up;
static int     s_moved_painted = -1;
static int64_t s_moved_until;                  /* monotonic ms */
static bool    s_moved_invite;
EXT_RAM_BSS_ATTR static char s_moved_addr[40];  /* "http://255.255.255.255/" and its NUL */
EXT_RAM_BSS_ATTR static char s_moved_url[80];   /* the same, plus "#invite=" and 32 hex */

static int rows_moved(void) { return 0; }  /* nothing to choose: the card is not a list */
static void label_moved(int row, char *out, size_t outsz, bool *sel_hi)
{
    (void)row;
    if (sel_hi) *sel_hi = false;
    /* There is no row on this card (rows() is 0), but the table asks for the answer and
     * the address is what a row would have said. */
    snprintf(out, outsz, "%s", s_moved_addr);
}
/* The two sentences are the words file's, not the dial's (wm-design §3.3): orb_wtry_word
 * is the compiled-in copy of the orb.glass.* entries, and tools/host_wifi_try_test.py
 * holds the two level both ways, so "" here is a table the suite would already have
 * reddened — the fallback exists to keep a missing row from painting its own key. */
static const char *title_moved(void)
{
    const char *w = orb_wtry_word("orb.glass.moved-title");
    return w ? w : "";
}
static const char *hint_moved(void)
{
    const char *w = orb_wtry_word("orb.glass.moved-hint");
    return w ? w : "";
}

/* The card's two lines of words, built once, when the moved flag is taken, into static
 * PSRAM as the reset card's copy is: the painter reads them with its own CPU. The
 * fragment is the invite, and the invite belongs to the code and nowhere else — the
 * line under it spells the address alone, because it is the line a person reads aloud
 * to somebody else. */
static void moved_words_build(const char *ip, const char *hex)
{
    snprintf(s_moved_addr, sizeof s_moved_addr, "http://%s/", ip);
    if (hex && hex[0])
        snprintf(s_moved_url, sizeof s_moved_url, "%s#invite=%s", s_moved_addr, hex);
    else
        snprintf(s_moved_url, sizeof s_moved_url, "%s", s_moved_addr);
}

/* The claim, the reset card's in full: the page first, then home if the glass is an
 * app's, then the page again — the switch's disarm paints the landing over a claim made
 * before it (F9), and a card the knob is still answering must be what is painted. */
static void moved_claim(void)
{
    s_pg  = P(PG_MOVED);
    s_cur = 0;
    if (input_router_current() != orb_app_home()) {
        input_router_home();
        s_pg  = P(PG_MOVED);
        s_cur = 0;
    }
}

/* The way off: the invite dies with the card that was showing it (§3.1 — a code nobody
 * scanned is not worth a live invite), the words go with it so nothing stale can reach a
 * later paint, and the dial goes back the menu's own exit way, the pairing card's way:
 * back to where the owner stood, not to a page nobody asked for. */
static void moved_down(const char *why)
{
    orb_net_invite_glass_cancel();
    s_moved_url[0]  = '\0';
    s_moved_addr[0] = '\0';
    s_moved_up      = false;
    s_moved_painted = -1;
    s_moved_invite  = false;
    ESP_LOGI(TAG, "moved card down (%s) — the glass is the dial's again", why);
    input_router_menu_exit();
}

bool menu_view_moved_gate(int32_t delta, bool press, bool lpress)
{
    /* §3.2 first, and whether or not this card is the one up: the note is the one
     * thing an invite pairing says out loud, and the pairing itself is long over by
     * the time anybody looks for it. orb_net_paired_note_take answers true once, so
     * this poll is the only place the note can come from. */
    char nm[33];
    if (orb_net_paired_note_take(nm)) {
        char note[ORB_LINK_NOTE_MAX + 1];
        orb_wtry_word_fill(note, sizeof note, "orb.glass.paired-note", nm);
        orb_link_badge_note(note, MOVED_NOTE_MS);
    }
#if CONFIG_ORB_USB_MSC
    /* The share window outranks this card as it outranks the other two: during a
     * window no frame reaches the panel at all. Asked before the moved flag is taken,
     * because the flag is a once and a window that swallowed it would lose the card
     * as surely as it swallows the paint. */
    if (orb_usb_msc_window_open()) return false;
#endif
    const int64_t now = esp_timer_get_time() / 1000;      /* monotonic ms */

    if (!s_moved_up) {
        char ip[16];
        if (!orb_net_wifi_moved_take(ip)) return false;   /* the ordinary poll */
        /* The glass's own invite (§2.3): it replaces whatever invite was live, it is
         * good on this glass alone, and a build without an rng — or an orb that
         * cannot make one right now — gets no invite. The card comes up either way:
         * the address is the news, the invite is the shortcut. */
        char hex[33] = "";
        s_moved_invite = orb_net_invite_glass(hex);
        moved_words_build(ip, s_moved_invite ? hex : "");
        s_moved_up    = true;
        s_moved_until = now + (int64_t)MOVED_UP_MS;
        idle_dim_activity("card");                  /* a dimmed glass lights for the card */
        moved_claim();
        repaint();
        s_moved_painted = 0;
        ESP_LOGI(TAG, "moved card up for %s (%s) — two minutes, or one press",
                 s_moved_addr, s_moved_invite ? "with an invite" : "the address alone");
        return true;                                /* the card spent this poll's knob */
    }

    /* Up. The first physical event is the way out — a turn and a long press as much
     * as a press, because the card is not a question and any hand on the knob says
     * the owner is done reading it. Then the clock, and then the invite: a phone that
     * scanned the code has spent it, and a mint elsewhere on the LAN has replaced it,
     * and in both cases the code on the glass encodes a lie. */
    if (delta != 0 || press || lpress) { moved_down("a hand on the knob"); return false; }
    if (now >= s_moved_until)          { moved_down("its two minutes");    return false; }
    if (s_moved_invite && !orb_net_invite_glass_live()) {
        moved_down("its invite is spent");
        return false;
    }
    moved_claim();
    if (s_moved_painted != 0) {                      /* a worker put a normal page back */
        repaint();
        s_moved_painted = 0;
    }
    return true;                                     /* the card spent this poll's knob */
}

/* The pack the worker decodes: slot in the high bits, cap, wanted state last.
 * Its own function because this is the whole contract between a press on a cap
 * row and the write that follows — a wrong shift here writes another app's word
 * or another cap, silently, so the host suite builds packs against it directly
 * rather than reaching them only through the dispatcher's act_caps arm.
 *
 * The wanted state is the INVERSE of what the row shows, so the same press
 * allows a revoked cap and revokes an allowed one. */
static int cap_pack(const orb_app_t *a, int row)
{
    const orb_cap_t cap = OWNER_CAPS[row];
    const bool on = !(orb_svc_grants(a) & (1u << cap));
    return (orb_app_index_of(a) << 9) | ((int)cap << 1) | (on ? 1 : 0);
}

static void job_grant(void *arg)
{
    const int pack = *(const int *)arg;
    const int slot = pack >> 9, cap = (pack >> 1) & 0xFF, on = pack & 1;
    ui_t out; memset(&out, 0, sizeof out);
    const orb_app_t *a = orb_app_row((size_t)slot);
    if (!a) { snprintf(out.status, sizeof out.status, "that app is gone"); worker_publish(&out); return; }
    const esp_err_t er = orb_svc_set_grant(a, (orb_cap_t)cap, on);
    /* No ask to clear (D19): the row's meaning is the owner taking a capability
     * back, and the broker is the one that decides whether the toggle is even
     * legal — a cap the app never declared comes back refused, and the status
     * line says so. A refused NVS write leaves the RAM answer matching the
     * flash and the line says "not saved", the same durability/correctness
     * split the dim toggle's line makes. */
    if (er != ESP_OK)
        snprintf(out.status, sizeof out.status, "\"%s\": %s not saved (%s)",
                 a->slug, orb_svc_cap_name((orb_cap_t)cap), esp_err_to_name(er));
    else
        snprintf(out.status, sizeof out.status, "\"%s\": %s %s",
                 a->slug, orb_svc_cap_name((orb_cap_t)cap),
                 on ? "ALLOWED" : "revoked");
    worker_publish(&out);
}

/* Ask the worker for a job. Drops the request while one is outstanding — a
 * double-tap on a row must not queue two multi-second card walks, and the first
 * result repaints the list anyway. */
static void job_post(orb_job_fn fn, int idx)
{
    /* The gate is the worker's, not a local flag: with one task serving every
     * app, the menu asking "am I busy" and the theme page asking it have to get
     * the same answer, or two card walks and two NVS commits queue up behind
     * each other on a screen that shows "working..." for one of them. */
    const esp_err_t e = orb_jobs_post(fn, &idx, sizeof idx);
    if (e != ESP_OK && e != ESP_ERR_INVALID_STATE)
        ESP_LOGW(TAG, "job refused (%s)", esp_err_to_name(e));
}

/* ---- the glyph floor: what the shipped face can actually draw -------------
 * The dial paints with lv_font_montserrat_14 and _48, both generated with
 * `-r 0x20-0x7F,0xB0,0x2022` plus a list of FontAwesome symbol codepoints
 * (lv_font_montserrat_14.c:4). No fallback face is configured, so a codepoint
 * outside that list is not substituted — LVGL draws the missing-glyph box, and
 * mid-row it reads as broken firmware rather than as punctuation (bench, orb-B,
 * 2026-10-24: the armed uninstall row showed a box where the dash belongs).
 *
 * The fold belongs HERE, at the last point that is still the dial's own
 * decision, and not in the strings. Two reasons, both load-bearing:
 *   - The switch/uninstall doors print orb_app_install()'s refusal sentence
 *     verbatim by rule (see job_clear), and those sentences carry em
 *     dashes like every other string in this repo, because the writing style
 *     wants them. The same words are pinned against tools/orbapp.py and against
 *     tools/orb-manager's fake device, and they also print to the browser,
 *     where the glyph exists and renders correctly.
 *   - App titles arrive off the card, from a manifest an owner wrote. Whatever
 *     is in one of those is never this build's to reject at the last moment.
 *
 * So: ASCII passes untouched, the two non-ASCII codepoints the face carries
 * (U+00B0, U+2022) pass untouched, a mapped codepoint takes its ASCII twin, and
 * anything else — including torn UTF-8 — takes '?'. The fold never lengthens
 * the string in bytes (its longest expansion, U+2026 to three dots, is the same
 * three bytes), so a caller's bound on the original is still a bound here.
 *
 * Pure: no widget, no allocation, no I/O. repaint() is a no-op in the host
 * harness, so a fold that lived inside it would be unfalsifiable there — the
 * same trap repaint_lint exists for. It is lifted and pinned instead. */
typedef struct { unsigned cp; const char *sub; } glyph_fold_t;
static const glyph_fold_t s_glyph_fold[] = {
    { 0x2010, "-"  }, { 0x2011, "-"  }, { 0x2012, "-"  }, { 0x2013, "-"  },
    { 0x2014, "-"  }, { 0x2015, "-"  }, { 0x2212, "-"  },
    { 0x2018, "'"  }, { 0x2019, "'"  }, { 0x201A, "'"  }, { 0x201B, "'"  },
    { 0x201C, "\"" }, { 0x201D, "\"" }, { 0x201E, "\"" }, { 0x201F, "\"" },
    { 0x2026, "..." },
    { 0x00A0, " "  }, { 0x2007, " "  }, { 0x2009, " "  }, { 0x200A, " "  },
    { 0x202F, " "  }, { 0x3000, " "  },
};

static void dial_text(char *dst, size_t dstsz, const char *src)
{
    if (!dst || !dstsz) return;
    if (!src) { dst[0] = '\0'; return; }

    size_t o = 0;
    const unsigned char *s = (const unsigned char *)src;
    while (*s && o + 1 < dstsz) {
        const unsigned b = *s;
        if (b < 0x80) { dst[o++] = (char)b; s++; continue; }

        /* Long enough to decode, valid enough to trust: a lead byte with a
         * non-continuation behind it is a torn byte, and one byte of a torn
         * sequence is all this consumes before falling back to '?'. */
        unsigned cp;
        int need;
        if      ((b & 0xE0) == 0xC0) { cp = b & 0x1Fu;      need = 1; }
        else if ((b & 0xF0) == 0xE0) { cp = b & 0x0Fu;      need = 2; }
        else if ((b & 0xF8) == 0xF0) { cp = b & 0x07u;      need = 3; }
        else                         { dst[o++] = '?'; s++; continue; }

        unsigned v = 0;
        int i;
        for (i = 0; i < need; i++) {
            const unsigned c = s[1 + i];
            if ((c & 0xC0) != 0x80) break;
            v = (v << 6) | (c & 0x3Fu);
        }
        if (i != need) { dst[o++] = '?'; s++; continue; }
        cp = (cp << (6 * need)) | v;
        const int bytes = need + 1;

        if (cp == 0x00B0u || cp == 0x2022u) {     /* generated into the face */
            if (o + (size_t)bytes >= dstsz) break;
            for (int k = 0; k < bytes; k++) dst[o++] = (char)s[k];
            s += bytes;
            continue;
        }

        const char *sub = "?";
        for (unsigned k = 0; k < sizeof s_glyph_fold / sizeof s_glyph_fold[0]; k++)
            if (s_glyph_fold[k].cp == cp) { sub = s_glyph_fold[k].sub; break; }
        const size_t sl = strlen(sub);
        if (o + sl >= dstsz) break;               /* never cut a substitution in half */
        memcpy(dst + o, sub, sl);
        o += sl;
        s += bytes;
    }
    dst[o] = '\0';
}

/* The app's plane answer for the row under the cursor, or NULL. Pure: no
 * widget, so the host suite compiles it and the service() recheck below reads
 * the same truth the painter draws. The answer comes from the app's reaped
 * state only (opt_preview's own rule); asking is not starting — the focus
 * event that may start a read is orb_app_opt_focus, and service() never
 * focuses. */
static const void *app_preview(uint16_t *w, uint16_t *h, uint32_t *stamp)
{
    if (!s_armed || s_pg != P(PG_APP) || !s_app) return NULL;
    const int rows = orb_app_opt_count(s_app);
    const int ar = vis_to_row(rows, s_cur);
    if (ar < 0 || drawn_kind(rows, ar) != OPT_ITEM) return NULL;
    return orb_app_opt_preview(s_app, ar, w, h, stamp);
}

/* The preview plane's paint. Runs on the LVGL task from repaint() — the one
 * place that knows which row the cursor is on. The ask goes out first (the
 * focus event is the app's licence to start one worker read — opt_sel's
 * licence, spelled for the cursor); the answer drawn is app_preview's, which
 * is reaped state only: the callback that paints the page never touches the
 * card, the same rule opt_label and opt_value live under. */
/* ---- ABOUT's QR: the orb's own page, for a phone ---------------------------
 * Built with LVGL's qrcodegen into a PSRAM plane of one pixel per module and
 * drawn through the preview image, scaled up nearest. No lv_qrcode widget: it
 * would take its draw buffer from the LVGL pool, which has ~4 KB of headroom
 * (flights_view.c's note), and the menu already owns an image object that
 * scales a plane exactly this way. Black on white with the spec's four-module
 * quiet zone, because the glass around it is black and a scanner needs the
 * light border to find the code. "http://255.255.255.255/" is 23 bytes:
 * version 2 at ECC medium, so version 4 is headroom, not a limit in use. */
#define QR_VER_MAX 5   /* WL: a 63-byte origin + /link?c=XXXX-XXXX is 80 bytes: v5 at ECC M */
#define QR_QUIET   4
#define QR_SIDE_MAX (QR_VER_MAX * 4 + 17 + 2 * QR_QUIET)
#define QR_GLASS_PX 232                       /* the code's side on the glass, at most */
EXT_RAM_BSS_ATTR static uint16_t s_qr_px[QR_SIDE_MAX * QR_SIDE_MAX];
static lv_image_dsc_t s_qr_dsc;
static char s_qr_url[ORB_LINK_QR_MAX + 1];    /* what s_qr_px encodes, "" = nothing */
static int  s_qr_side;                        /* modules per side, quiet zone in    */

static void qr_url(char *out, size_t outsz)
{
    /* WM §3.1: while the moved card is up it owns the code, and the code it owns is
     * the new address with the glass's own invite in the fragment — a phone that scans
     * it lands on the orb's page already half-paired, which is the whole point of
     * putting a code up at the moment the network changed. First, so neither the ABOUT
     * row's code nor the link's can answer over a card that is the only thing the
     * owner is looking at. */
    if (s_moved_up) {
        snprintf(out, outsz, "%s", s_moved_url);
        return;
    }
    /* k2b-3: the address the code carries is the orb's IP, not its mDNS name. Two
     * reasons, both about the phone that scanned it. First, Android: a good share of
     * Android phones have no working `.local` resolution at all, so a code that
     * points there is a code that opens nothing on the device most owners hold.
     * Second, and the one that decides it: the page's pairing belongs to the address
     * the phone opened, and that address is the IP the lease gave — a name that
     * outlives the lease is the better bookmark, but it is not the session.
     * orb_net_page_url() answers "" between an association and a lease (or an AP
     * address), and there is genuinely no address to point at then: the empty string
     * is the honest answer, and qr_build() encodes nothing and the painter shows
     * rows instead of a code. At 48 bytes this buffer holds the longest form,
     * `http://255.255.255.255/`, inside a version-4 code's 62. */
    if (link_qr_on()) {                            /* WL: <site>/link?c=<code> while it is up */
        (void)orb_claim_link_glass(out, outsz, NULL, 0, NULL, 0);
        return;
    }
    const char *page = orb_net_page_url();
    snprintf(out, outsz, "%s", (page && page[0]) ? page : "");
}

/* Encode once per address: the paint asks every repaint, the work happens on
 * a change. False when the URL does not fit (it always does). */
static bool qr_build(void)
{
    char url[sizeof s_qr_url];
    qr_url(url, sizeof url);
    /* k2b-3: with no lease there is no address to point a phone at, and a code that
     * encodes nothing is a square of noise that reads as a broken orb. This is the
     * same answer as "it does not fit" two lines below — the plane comes down, the
     * rows stand — so the caller has one failure path to handle, not two. */
    if (!url[0]) { s_qr_side = 0; return false; }
    if (s_qr_side && !strcmp(url, s_qr_url)) return true;
    uint8_t tmp[qrcodegen_BUFFER_LEN_FOR_VERSION(QR_VER_MAX)];
    uint8_t qr[qrcodegen_BUFFER_LEN_FOR_VERSION(QR_VER_MAX)];
    s_qr_side = 0;
    if (!qrcodegen_encodeText(url, tmp, qr, qrcodegen_Ecc_MEDIUM, 1, QR_VER_MAX,
                              qrcodegen_Mask_AUTO, true)) {
        ESP_LOGW(TAG, "about: \"%s\" does not fit a version-%d code", url, QR_VER_MAX);
        return false;
    }
    const int size = qrcodegen_getSize(qr), n = size + 2 * QR_QUIET;
    for (int y = 0; y < n; y++)
        for (int x = 0; x < n; x++)
            s_qr_px[y * n + x] = qrcodegen_getModule(qr, x - QR_QUIET, y - QR_QUIET) ? 0x0000 : 0xFFFF;
    memset(&s_qr_dsc, 0, sizeof s_qr_dsc);
    s_qr_dsc.header.magic  = LV_IMAGE_HEADER_MAGIC;
    s_qr_dsc.header.cf     = LV_COLOR_FORMAT_RGB565;
    s_qr_dsc.header.w      = (uint32_t)n;
    s_qr_dsc.header.h      = (uint32_t)n;
    s_qr_dsc.header.stride = (uint32_t)n * 2u;
    s_qr_dsc.data_size     = (uint32_t)(n * n * 2);
    s_qr_dsc.data          = (const uint8_t *)s_qr_px;
    snprintf(s_qr_url, sizeof s_qr_url, "%s", url);
    s_qr_side = n;
    return true;
}

/* The plane while ABOUT's cursor is on the address. It borrows the preview
 * image, so the preview's own memory is cleared: the next app plane re-blits
 * rather than trusting a stamp that last described a QR code. */
static void paint_qr(void)
{
    s_pv_stamp = 0; s_pv_w = 0; s_pv_h = 0;
    if (!qr_build()) { lv_obj_add_flag(s_pv_img, LV_OBJ_FLAG_HIDDEN); return; }
    const int n = s_qr_side, mod = QR_GLASS_PX / n;   /* whole pixels per module */
    lv_image_set_src(s_pv_img, &s_qr_dsc);
    lv_obj_set_size(s_pv_img, n, n);
    lv_image_set_pivot(s_pv_img, n / 2, n / 2);
    lv_image_set_scale(s_pv_img, (uint32_t)(mod * 256));
    lv_obj_center(s_pv_img);
    lv_obj_remove_flag(s_pv_img, LV_OBJ_FLAG_HIDDEN);
}

static void paint_preview(void)
{
    if (about_qr_on() || link_qr_on()) { paint_qr(); return; }
    if (s_pg == P(PG_APP) && s_app) {
        const int rows = orb_app_opt_count(s_app);
        const int ar = vis_to_row(rows, s_cur);
        if (ar >= 0) orb_app_opt_focus(s_app, ar);
    }

    uint16_t w = 0, h = 0;
    uint32_t stamp = 0;
    const void *px = app_preview(&w, &h, &stamp);

    /* The stamp is the answer's own "this is a new plane" word; a plane whose
     * extents change without a new stamp is the same repaint trigger. A NULL
     * answer means hide: the text rows this repaint just drew stand. */
    const bool same = px && stamp == s_pv_stamp && w == s_pv_w && h == s_pv_h;
    if (!px) {
        s_pv_stamp = 0;
        if (s_pv_img) lv_obj_add_flag(s_pv_img, LV_OBJ_FLAG_HIDDEN);
        return;
    }
    if (same) return;                    /* unchanged plane; no re-blit */

    memset(&s_pv_dsc, 0, sizeof s_pv_dsc);
    s_pv_dsc.header.magic  = LV_IMAGE_HEADER_MAGIC;
    s_pv_dsc.header.cf     = LV_COLOR_FORMAT_RGB565;   /* the class's shape   */
    s_pv_dsc.header.w      = w;
    s_pv_dsc.header.h      = h;
    s_pv_dsc.header.stride = (uint32_t)w * 2u;         /* 2 B/px, opaque      */
    s_pv_dsc.data_size     = (uint32_t)w * (uint32_t)h * 2u;
    s_pv_dsc.data          = (const uint8_t *)px;
    s_pv_w = w; s_pv_h = h; s_pv_stamp = stamp;

    lv_image_set_src(s_pv_img, &s_pv_dsc);
    lv_obj_set_size(s_pv_img, w, h);
    lv_image_set_pivot(s_pv_img, w / 2, h / 2);
    /* The half-res square the design reserves, upscaled to the glass — nearest
     * (antialias off above): a bake doubled, not a picture resampled. */
    const int scale = (w && SCREEN_WIDTH >= w) ? (SCREEN_WIDTH * 256 / w) : 256;
    lv_image_set_scale(s_pv_img, (uint32_t)scale);
    lv_obj_center(s_pv_img);
    lv_obj_remove_flag(s_pv_img, LV_OBJ_FLAG_HIDDEN);
}

/* F10 (bench 2026-11-20): the confirm card's title is whatever the asker named,
 * and the glass is round. The title label is TOP_MID at y=60, so a Montserrat-48
 * line puts its cap tops near y=69, where the 466 px circle is only ~331 px
 * wide. "OLDER FIRMWARE" measures 470 px in that face, wider than the panel
 * itself, and the bench read "DER FIRMWA"; "SAME RELEASE" (381 px) loses its
 * end letters the same way. A title keeps the cards' 48 px face while it
 * measures within CARD_TITLE_MAX_W, which leaves ~15 px of black on each side
 * at the cap line ("OLDER APP" is 293 px and stays large). A longer one drops
 * to the 28 px face, where the cap line sits near y=65 with a ~323 px chord and
 * the longest title shipped (OLDER FIRMWARE, 275 px) clears it by 24 px a side.
 * Same words, same place, only the size changes. */
#define CARD_TITLE_MAX_W 300
static const lv_font_t *card_title_font(const char *title)
{
    lv_point_t sz;
    lv_text_get_size(&sz, title, &lv_font_montserrat_48, 0, 0, LV_COORD_MAX,
                     LV_TEXT_FLAG_EXPAND);
    return sz.x <= CARD_TITLE_MAX_W ? &lv_font_montserrat_48 : &lv_font_montserrat_28;
}

/* Repaint from the model. Called only from the LVGL task (via apply_input or
 * service), never from the worker — which is the entire point of the queue. */
/* ---- v1.9.8: the empty orb's landing (orb_empty_core.h) ---- */

static int64_t s_empty_since;             /* esp_timer us this empty landing began, 0 = not empty */
static char    s_empty_title[40], s_empty_body[160];

/* An app the dial can show: anything in the table but the shell (input_router's first_app). */
static bool empty_has_apps(void)
{
    for (size_t i = 0; i < orb_app_count(); i++) {
        const orb_app_t *a = orb_app_at(i);
        if (a && a->kind != ORB_APP_KIND_SHELL) return true;
    }
    return false;
}

/* The landing's words now; true when they changed since the last call. LVGL task. */
static bool empty_refresh(void)
{
    orb_empty_in_t in = { 0 };
    char recv[24] = "", trouble[64] = "", site[64] = "";
    in.has_apps = empty_has_apps();
    if (!in.has_apps) {
        const int64_t now = esp_timer_get_time();
        if (!s_empty_since) s_empty_since = now;
        in.wifi_up = orb_net_is_up();
        in.linked = orb_studio_linked();
        (void)orb_studio_step(&in.step_x, &in.step_n);
        if (orb_studio_receiving(recv, sizeof recv)) in.receiving = recv;
        orb_studio_trouble(trouble, sizeof trouble);
        in.trouble = trouble;
        in.waited_s = (uint32_t)((now - s_empty_since) / 1000000);
#ifdef CONFIG_ORB_LINK_DEFAULT_ORIGIN
        orb_empty_site_of(CONFIG_ORB_LINK_DEFAULT_ORIGIN, site, sizeof site);
#endif
        in.site = site;
    } else {
        s_empty_since = 0;
    }
    char t[sizeof s_empty_title], b[sizeof s_empty_body];
    (void)orb_empty_say(&in, t, sizeof t, b, sizeof b);
    if (!strcmp(t, s_empty_title) && !strcmp(b, s_empty_body)) return false;
    memcpy(s_empty_title, t, sizeof t);
    memcpy(s_empty_body, b, sizeof b);
    return true;
}

static void repaint(void)
{
    if (!s_scr) return;

#if CONFIG_ORB_USB_MSC
    /* The share card owns the glass for the whole window, through disarm and
     * re-entry alike: every paint path that lands here during the window paints
     * the card and stops. A window can start while the menu is unarmed (the boot
     * claim opens under the clock), and an unarmed branch that painted "MENU /
     * push to open" over it would put a dead door back on the frozen frame.
     * Every string here is ASCII, so the fold pass cannot grow one. */
    if (s_pg == P(PG_SHARE)) {
        char gl[160];
        for (int i = 0; i < ROW_MAX; i++) {
            lv_label_set_text(s_row_lbl[i], "");
            lv_obj_set_style_bg_color(s_row[i], lv_color_black(), 0);
        }
        /* The window's card is the whole glass: any plane the page had up goes
         * with it. The share window can open over an armed options page, and a
         * preview left on the mirror under a frozen panel is a picture of a
         * theme painting over the one fact the card exists to carry. */
        s_pv_stamp = 0;
        lv_obj_add_flag(s_pv_img, LV_OBJ_FLAG_HIDDEN);
        const bool closing = orb_usb_msc_stopping();
        lv_obj_set_style_text_font(s_title, &lv_font_montserrat_48, 0);
        lv_label_set_text(s_title, "USB SHARED");
        /* One block of words, in the colour of the state it reports, and the
         * grey hint blank. Both bottom labels are BOTTOM_ALIGNED and wrap
         * UPWARD from their own anchor, 32 px apart, so the two sentences this
         * card used to split between them grew into each other and drew on top
         * of one another (bench, orb-B, 2026-10-25: amber over grey, neither
         * readable). The card has one body now, kept to three lines at the
         * status label's 300 px, and the door is its last sentence. */
        dial_text(gl, sizeof gl, closing ? s_share_closing : hint_share());
        lv_label_set_text(s_status, gl);
        lv_label_set_text(s_hint, "");
        s_share_painted = closing ? 1 : 0;
        lv_obj_invalidate(s_scr);
        return;
    }
#endif

    /* K1-2: the knob confirm card owns the glass while an ask is pending —
     * every paint path that lands here during one paints the card and stops,
     * including a worker result that would otherwise repaint the page under it
     * (the share card's discipline, one tier narrower: only a live ask). */
    {
        const char *ct, *cb; uint32_t cleft;
        if (orb_confirm_pending(&ct, &cb, &cleft)) {
            char gl[160];
            for (int i = 0; i < ROW_MAX; i++) {
                lv_label_set_text(s_row_lbl[i], "");
                lv_obj_set_style_bg_color(s_row[i], lv_color_black(), 0);
            }
            /* No preview plane under the card either: the answer waits on a
             * picture, and a stale theme swatch over the question is a lie. */
            s_pv_stamp = 0;
            lv_obj_add_flag(s_pv_img, LV_OBJ_FLAG_HIDDEN);
            lv_obj_set_style_text_font(s_title, card_title_font(ct), 0);
            lv_label_set_text(s_title, ct);
            /* The body through the share card's own fold, so a non-ASCII byte
             * from any path can neither grow the card's scratch nor draw a box. */
            dial_text(gl, sizeof gl, cb);
            lv_label_set_text(s_status, gl);
            /* The patience line: whole seconds, and the door named next to it
             * so the number never reads as a countdown to an action nobody
             * chose. ASCII by construction. */
            char hint[64];
            if (orb_confirm_is_notice())             /* BF §16: a notice is put away, not answered */
                snprintf(hint, sizeof hint, "%u s   %s", (unsigned)cleft, ORB_CONFIRM_W_NOTICE_HINT);
            else
                snprintf(hint, sizeof hint,
                         "%u s left   press: allow   turn: cancel", (unsigned)cleft);
            lv_label_set_text(s_hint, hint);
            s_confirm_on = true;
            s_confirm_secs = cleft;
            lv_obj_invalidate(s_scr);
            return;
        }
    }

    /* K2 §9: the pairing card owns the glass for the pairing's whole life, the
     * way the share card owns it for the window's. Same discipline: blank the
     * strips, take the plane down, and say the one thing the screen exists to
     * say here — the page's name, the number, and who is waiting behind it. */
    if (s_pg == P(PG_PAIR)) {
        char gl[sizeof s_pair_copy + 32];          /* the fold can widen a glyph */
        for (int i = 0; i < ROW_MAX; i++) {
            lv_label_set_text(s_row_lbl[i], "");
            lv_obj_set_style_bg_color(s_row[i], lv_color_black(), 0);
        }
        s_pv_stamp = 0;
        lv_obj_add_flag(s_pv_img, LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_style_text_font(s_title, &lv_font_montserrat_48, 0);
        lv_label_set_text(s_title, title_pair());
        /* The number the two screens compare, at the title's own size: six digits
         * a hand must match across two glasses is not a footnote. */
        lv_label_set_text(s_pair_lbl, s_pair_code);
        lv_obj_remove_flag(s_pair_lbl, LV_OBJ_FLAG_HIDDEN);
        lv_obj_move_foreground(s_pair_lbl);
        dial_text(gl, sizeof gl, s_pair_copy);
        lv_label_set_text(s_status, gl);
        lv_obj_set_style_text_align(s_status, LV_TEXT_ALIGN_LEFT, 0);
        lv_label_set_text(s_hint, "");
        s_pair_painted = 0;
        lv_obj_invalidate(s_scr);
        return;
    }

    /* k2b-3: the reset card owns the glass the same way, and it is the pairing
     * card's screen with the number taken out of it — there is nothing to compare
     * across two glasses here, because this is not a test of what the caller can
     * see but of what the owner is willing to lose. Title, body, and the one door
     * at the bottom of the glass where a hint normally lives. */
    if (s_pg == P(PG_RESET)) {
        char gl[sizeof s_reset_copy + 32];          /* the fold can widen a glyph */
        char rw[32];
        for (int i = 0; i < ROW_MAX; i++) {
            lv_label_set_text(s_row_lbl[i], "");
            lv_obj_set_style_bg_color(s_row[i], lv_color_black(), 0);
        }
        s_pv_stamp = 0;
        lv_obj_add_flag(s_pv_img, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_pair_lbl, LV_OBJ_FLAG_HIDDEN);      /* no number on this card */
        lv_obj_set_style_text_font(s_title, &lv_font_montserrat_48, 0);
        lv_label_set_text(s_title, title_reset());
        dial_text(gl, sizeof gl, s_reset_copy);
        lv_label_set_text(s_status, gl);
        lv_obj_set_style_text_align(s_status, LV_TEXT_ALIGN_LEFT, 0);
        label_reset(0, rw, sizeof rw, NULL);        /* the row, as the card's last word */
        dial_text(gl, sizeof gl, rw);
        lv_label_set_text(s_hint, gl);
        s_reset_painted = 0;
        lv_obj_invalidate(s_scr);
        return;
    }

    /* WM §3.1: the moved card is the reset card's layout with a code where the erase's
     * body is — the address to scan IS the message, so the code takes the middle of the
     * glass and its own words spell it below for the person with no phone in hand. The
     * hint line is the sentence that ends the card, because a press is that gesture. */
    if (s_pg == P(PG_MOVED)) {
        char gl[sizeof s_moved_url + 32];          /* the fold can widen a glyph */
        for (int i = 0; i < ROW_MAX; i++) {
            lv_label_set_text(s_row_lbl[i], "");
            lv_obj_set_style_bg_color(s_row[i], lv_color_black(), 0);
        }
        lv_obj_add_flag(s_pair_lbl, LV_OBJ_FLAG_HIDDEN);    /* no number on this card */
        lv_obj_set_style_text_font(s_title, &lv_font_montserrat_48, 0);
        lv_label_set_text(s_title, title_moved());
        paint_qr();                                 /* the code, through qr_url */
        dial_text(gl, sizeof gl, s_moved_addr);
        lv_label_set_text(s_status, gl);
        lv_obj_set_style_text_align(s_status, LV_TEXT_ALIGN_CENTER, 0);
        dial_text(gl, sizeof gl, hint_moved());
        lv_label_set_text(s_hint, gl);
        s_moved_painted = 0;
        lv_obj_invalidate(s_scr);
        return;
    }

    const int rows = page_rows();
    s_painted_rows = rows;
    s_share_painted = -1;            /* a normal page is on the glass now        */
    s_confirm_on = false;            /* and no confirm card is                   */
    s_pair_painted = -1;             /* and neither card: the gate puts one back  */
    s_reset_painted = -1;            /* ...including the reset card's             */
    s_moved_painted = -1;            /* ...and the moved card's, same edge         */
    lv_obj_add_flag(s_pair_lbl, LV_OBJ_FLAG_HIDDEN);
    cursor_fit(rows);

    /* Window the list around the cursor so a 62-row zone table scrolls inside
     * five physical rows; clamped at both ends so the last row stays reachable
     * without the window drifting past the end of the list. */
    const int vis = rows_on_glass();
    int win = 0;
    if (rows > vis) {
        win = s_cur - vis / 2;
        if (win < 0) win = 0;
        if (win > rows - vis) win = rows - vis;
    }

    char buf[64];
    char gl[96];                                   /* fold scratch: status is 72 B */
    const bool qr = about_qr_on() || link_qr_on(); /* the code takes the list's place */
    for (int i = 0; i < ROW_MAX; i++) {
        const int r = win + i;
        if (rows == 0 || r >= rows || qr || i >= vis || s_note[0]) {   /* the box stands alone */
            lv_label_set_text(s_row_lbl[i], "");
            lv_obj_set_style_bg_color(s_row[i], lv_color_black(), 0);
            continue;
        }
        bool mark = false;
        row_text(r, buf, sizeof(buf), &mark);
        dial_text(gl, sizeof gl, buf);
        lv_label_set_text(s_row_lbl[i], gl);
        const bool on_cursor = (r == s_cur);
        lv_obj_set_style_bg_color(s_row[i],
            on_cursor ? COL_BG_SEL : (mark ? COL_BG_ROW : lv_color_black()), 0);
        lv_obj_set_style_text_color(s_row_lbl[i], on_cursor ? COL_TXT_HI
                                 : (mark ? COL_TXT_HI : COL_TXT_LO), 0);
    }

    /* The landing is a title card: one large word and the gesture that leaves
     * it. Keyed off s_armed rather than the page, because the page is only authoritative
     * while armed — menu_view_service() can land a staged result at any moment,
     * including after the user has already rotated away, and repainting that as
     * a list would put an actionable menu on a title card. */
    if (!s_armed) {
        /* Rows are already blank: page_rows() returns 0 unarmed, so the loop
         * above never had a row index to paint. */
        s_painted_busy = orb_jobs_busy();   /* this hint never says "working..." */
        /* v1.9.8: an orb with nothing to show says what it waits for (orb_empty_core), in the
         * cards' 28 px title over a centred body; a push still opens Settings (a factory reset,
         * Wi-Fi and linking are all there). An orb with an app keeps the plain landing. */
        (void)empty_refresh();
        const bool empty = s_empty_title[0] != '\0';
        char eb[sizeof s_empty_body + 32];
        dial_text(gl, sizeof gl, empty ? s_empty_title : "SETTINGS");
        lv_label_set_text(s_title, gl);
        lv_obj_set_style_text_font(s_title, empty ? &lv_font_montserrat_28 : &lv_font_montserrat_48, 0);
        dial_text(eb, sizeof eb, empty ? s_empty_body : "");
        if (empty) lv_obj_set_style_text_align(s_status, LV_TEXT_ALIGN_CENTER, 0);
        lv_label_set_text(s_status, eb);
        lv_label_set_text(s_hint, empty ? ORB_EMPTY_W_HINT : "push to open");
    } else {
        char head[64];
        /* WL: the code the owner types is the title while the QR is up, at the cards' 28 px. */
        lv_obj_set_style_text_font(s_title, link_qr_on() ? &lv_font_montserrat_28 : &lv_font_montserrat_14, 0);
        title_line(head, sizeof head);
        dial_text(gl, sizeof gl, head);
        lv_label_set_text(s_title, gl);
        dial_text(gl, sizeof gl, page_hint());
        lv_label_set_text(s_hint, gl);
        char url[sizeof s_qr_url];
        url[0] = '\0';                             /* k2b-3: no address, no line under the code */
        if (qr && link_qr_on()) (void)orb_claim_link_glass(NULL, 0, NULL, 0, url, sizeof url);
        else if (qr) qr_url(url, sizeof url);
        dial_text(gl, sizeof gl, qr ? url : s_ui.status);
        lv_label_set_text(s_status, gl);
        /* The URL sits under the code, centred like it; status lines elsewhere
         * keep the left edge they wrap from. */
        lv_obj_set_style_text_align(s_status, qr ? LV_TEXT_ALIGN_CENTER : LV_TEXT_ALIGN_LEFT, 0);
    }

    /* The plane over the list, asked and drawn in the same pass that decided
     * the list: one repaint, one source of truth about which row is under the
     * cursor. Hidden on every page that is not an app's open group — a plane
     * surviving a page change is the last theme's picture over a page that
     * never mentioned it. */
    paint_preview();

    /* §58: the message box, last, so it sits over the plane too. */
    if (s_note_box) {
        if (s_armed && s_note[0]) {
            char gn[sizeof s_note + 32];       /* the fold can widen a glyph */
            dial_text(gn, sizeof gn, s_note);
            lv_label_set_text(s_note_lbl, gn);
            lv_obj_remove_flag(s_note_box, LV_OBJ_FLAG_HIDDEN);
            lv_obj_move_foreground(s_note_box);
        } else {
            lv_obj_add_flag(s_note_box, LV_OBJ_FLAG_HIDDEN);
        }
    }

    lv_obj_invalidate(s_scr);
}

/* ---- Public API ---- */

esp_err_t menu_view_init(void)
{
    /* K1-2: the registry hands the knob to this screen's confirm card through
     * one stored pointer, not a name (C6): the router asks orb_app_confirm_gate,
     * and only this init says which card answers. */
    orb_app_install_confirm_gate(menu_view_confirm_gate);

    /* No task of its own: the shell's single orb_jobs worker runs this
     * screen's NVS writes alongside every app's blocking work. */
    s_res_mx = xSemaphoreCreateMutex();
    if (!s_res_mx) return ESP_ERR_NO_MEM;

    /* Every object below comes from the internal heap, and this init runs at
     * boot as the shell — first built since D35, before the card tier spends
     * anything, but still behind the theme's primary bank and the display
     * stack. When that heap is
     * fragmented the largest free block can drop below what an LVGL object
     * needs — the fleet saw heap_internal_largest ~9216 here — and lv_obj_create
     * returns NULL. Pre-hardening, the next line dereferenced that NULL: a boot-
     * time panic, billed by C2 as a menu fault, twice into permanent quarantine,
     * with no UI to clear it (that UI lives in this app). Check every allocation
     * and return ESP_ERR_NO_MEM instead; orb_app_init_all already drops an app
     * whose init fails, so the menu skips the carousel this boot, draws nothing,
     * costs no fault strike, and is retried clean on the next boot. */
    s_scr = lv_obj_create(NULL);
    if (!s_scr) return ESP_ERR_NO_MEM;
    lv_obj_set_style_bg_color(s_scr, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(s_scr, LV_OPA_COVER, 0);
    lv_obj_set_style_pad_all(s_scr, 0, 0);
    lv_obj_set_scrollable(s_scr, false);
    lv_obj_set_scrollbar_mode(s_scr, LV_SCROLLBAR_MODE_OFF);

    s_title = lv_label_create(s_scr);
    if (!s_title) goto nomem;
    lv_obj_set_style_text_color(s_title, lv_color_white(), 0);
    lv_obj_set_style_text_font(s_title, &lv_font_montserrat_48, 0);
    lv_label_set_text(s_title, "SETTINGS");
    lv_obj_align(s_title, LV_ALIGN_TOP_MID, 0, 60);

    /* The five row strips, centred as a column. Built once and re-labelled:
     * allocating during a scroll would fragment a heap this device has no
     * reason to touch while somebody is turning a knob. */
    const int row_h = 46, row_w = 320, row_gap = 6, row_top = 150;
    for (int i = 0; i < ROW_MAX; i++) {
        s_row[i] = lv_obj_create(s_scr);
        if (!s_row[i]) goto nomem;
        lv_obj_set_size(s_row[i], row_w, row_h);
        lv_obj_set_style_radius(s_row[i], 10, 0);
        lv_obj_set_style_pad_all(s_row[i], 0, 0);
        lv_obj_set_style_border_width(s_row[i], 0, 0);
        lv_obj_set_scrollable(s_row[i], false);
        lv_obj_set_pos(s_row[i], (SCREEN_WIDTH - row_w) / 2, row_top + i * (row_h + row_gap));

        s_row_lbl[i] = lv_label_create(s_row[i]);
        if (!s_row_lbl[i]) goto nomem;
        lv_obj_set_style_text_font(s_row_lbl[i], &lv_font_montserrat_14, 0);
        lv_obj_set_style_text_color(s_row_lbl[i], COL_TXT_LO, 0);
        lv_label_set_text(s_row_lbl[i], "");
        lv_obj_center(s_row_lbl[i]);
    }

    /* Result line: why a scan failed, or what was just set. It is the only place
     * the dial can tell the owner why the card did not answer, which orb_sd's
     * silent ESP_OK/ESP_FAIL otherwise leaves them to guess at.
     *
     * Width-bounded and wrapping, because the panel is round: the chord at this
     * label's bottom edge (y=400) is ~325 px, and a refusal sentence with the
     * title prefix runs ~60 characters — over 400 px on one line, its ends
     * outside the visible circle (bench, orb-B: the switch-refusal message was
     * unreadable). 300 px leaves margin inside the chord; WRAP takes the second
     * line upward, toward the wider part of the circle, not off the bottom. */
    s_status = lv_label_create(s_scr);
    if (!s_status) goto nomem;
    lv_obj_set_style_text_color(s_status, lv_color_make(0xe0, 0xb0, 0x40), 0);
    lv_obj_set_style_text_font(s_status, &lv_font_montserrat_14, 0);
    lv_obj_set_width(s_status, 300);
    lv_label_set_long_mode(s_status, LV_LABEL_LONG_WRAP);
    lv_label_set_text(s_status, "");
    lv_obj_align(s_status, LV_ALIGN_BOTTOM_MID, 0, -66);

    /* Same circular bound, tighter here: the chord at this hint's bottom edge
     * (y=432) is ~244 px, and the app-doors hint runs 55 characters. 230 px
     * keeps both wrap lines inside the circle; the hint growing to two lines is
     * cheaper than the word "uninstall" losing its tail. */
    s_hint = lv_label_create(s_scr);
    if (!s_hint) goto nomem;
    lv_obj_set_style_text_color(s_hint, COL_TXT_LO, 0);
    lv_obj_set_style_text_font(s_hint, &lv_font_montserrat_14, 0);
    lv_obj_set_width(s_hint, 230);
    lv_label_set_long_mode(s_hint, LV_LABEL_LONG_WRAP);
    lv_label_set_text(s_hint, "push to open");
    lv_obj_align(s_hint, LV_ALIGN_BOTTOM_MID, 0, -34);

    /* K2 §9: the pairing card's number, in the title's own face, on the line the
     * card's blanked strips leave open between the title and the body block.
     * Hidden until the card is painted: on every other page it would be six
     * stray digits over a list. */
    s_pair_lbl = lv_label_create(s_scr);
    if (!s_pair_lbl) goto nomem;
    lv_obj_set_style_text_color(s_pair_lbl, lv_color_white(), 0);
    lv_obj_set_style_text_font(s_pair_lbl, &lv_font_montserrat_48, 0);
    lv_label_set_text(s_pair_lbl, "");
    lv_obj_align(s_pair_lbl, LV_ALIGN_TOP_MID, 0, 132);
    lv_obj_add_flag(s_pair_lbl, LV_OBJ_FLAG_HIDDEN);

    /* The preview plane, created last so it paints over every other child. It
     * carries no style of its own: an RGB565 plane is opaque, and the design
     * says full-frame. The size and the source are set when a plane arrives
     * (the extent comes from the app with the answer); until then it is
     * hidden, and the pivot is its centre so a square plane scaled 2x stays
     * centred on the 466 glass. */
    s_pv_img = lv_image_create(s_scr);
    if (!s_pv_img) goto nomem;
    lv_obj_add_flag(s_pv_img, LV_OBJ_FLAG_HIDDEN);
    lv_image_set_antialias(s_pv_img, false);      /* 2x nearest, not a resample */
    lv_obj_remove_flag(s_pv_img, LV_OBJ_FLAG_CLICKABLE);

    /* §58: the message box, over the list and under nothing. Sized to the round
     * glass: 330 px wide sits inside the chord from y=130 to y=330. */
    s_note_box = lv_obj_create(s_scr);
    if (!s_note_box) goto nomem;
    lv_obj_set_size(s_note_box, 330, 200);
    lv_obj_align(s_note_box, LV_ALIGN_CENTER, 0, -2);
    lv_obj_set_style_bg_color(s_note_box, lv_color_make(0x1c, 0x24, 0x2e), 0);
    lv_obj_set_style_border_color(s_note_box, COL_BG_SEL, 0);
    lv_obj_set_style_border_width(s_note_box, 2, 0);
    lv_obj_set_style_radius(s_note_box, 18, 0);
    lv_obj_set_style_pad_all(s_note_box, 18, 0);
    lv_obj_set_scrollable(s_note_box, false);
    lv_obj_add_flag(s_note_box, LV_OBJ_FLAG_HIDDEN);
    s_note_lbl = lv_label_create(s_note_box);
    if (!s_note_lbl) goto nomem;
    lv_obj_set_width(s_note_lbl, 290);
    lv_label_set_long_mode(s_note_lbl, LV_LABEL_LONG_WRAP);
    lv_obj_set_style_text_font(s_note_lbl, &lv_font_montserrat_14, 0);
    lv_obj_set_style_text_color(s_note_lbl, COL_TXT_HI, 0);
    lv_obj_set_style_text_align(s_note_lbl, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_text(s_note_lbl, "");
    lv_obj_center(s_note_lbl);

    repaint();
    ESP_LOGI(TAG, "menu ready (worker up, %s)", orb_sd_mounted() ? "card mounted" : "no card");
    return ESP_OK;

nomem:
    /* Tear the whole half-built subtree down (deleting s_scr frees its children
     * with it), null every cached pointer, and release the mutex, so a dropped
     * init leaves no dangling screen for menu_view_screen()/repaint() to touch
     * and nothing held across the failure. The next boot starts from empty. */
    lv_obj_del(s_scr);
    s_scr = NULL; s_title = NULL; s_status = NULL; s_hint = NULL; s_pv_img = NULL;
    s_note_box = NULL; s_note_lbl = NULL;
    for (int i = 0; i < ROW_MAX; i++) { s_row[i] = NULL; s_row_lbl[i] = NULL; }
    vSemaphoreDelete(s_res_mx);
    s_res_mx = NULL;
    return ESP_ERR_NO_MEM;
}

lv_obj_t *menu_view_screen(void) { return s_scr; }

bool menu_view_armed(void) { return s_armed; }

void menu_view_show(void) { repaint(); }

/* v1.9.8: the empty orb's landing follows what arrives (n of m), the wait and its why, twice a
 * second while it is the glass's unarmed landing. Called beside menu_view_service (orb_app.c). */
void menu_view_empty_tick(void)
{
    static int64_t s_empty_next;
    const int64_t now = esp_timer_get_time();
    if (s_armed || !s_scr || lv_screen_active() != s_scr || now < s_empty_next) return;
    s_empty_next = now + 500000;
    if (empty_refresh()) repaint();
}

/* ---- the menu's own "where was I", across entry and exit -------------------
 *
 * The dial used to open every visit on the top page at row 0. An owner three
 * pages down in the 62-row zone list, who dimmed the screen and came back, paid
 * for that scroll again every time. The router already keeps this exact record
 * for the SCREEN the glass sits on (input_router.c's page_write/page_remember,
 * one NVS string plus a RAM cache); this is the same idea one level in, for the
 * PAGE inside the menu. Same discipline: a RAM mirror so walking over the same
 * page ten times a day costs zero commits, an idempotent-by-comparison write,
 * and a read that carries no authority until it resolves.
 *
 * Only pages that re-enter from their own id are remembered: TOP, DISPLAY,
 * ABOUT, UNITS. The rest cannot be, and the reason each is left out is a
 * correctness rule, not an oversight — PG_APP/PG_APPACT name an app that may
 * have uninstalled since (their open() resolves the pointer), the retired
 * PERMS/CAPS pages open the top page instead, PG_SHARE is the window's
 * and not the owner's to return to, and PG_LANDING is unarmed. A remembered page
 * whose enter() hook re-derives the cursor (the zone list on the zone in force,
 * the timeout picker on the preset in force) takes the hook's answer, not the
 * stored row: the cursor there is a fact about the current setting, not a place
 * the owner parked it. */
#define MENU_POS_NS  "orb_menu"
/* "pg2" since the zone page left the enum (2026-11-01) and every later id moved
 * down one: a record under the old key names a different page now, so it is
 * ignored and the first open after the update is at the top. */
#define MENU_POS_KEY_PG  "pg2"
#define MENU_POS_KEY_CUR "cur"

static int  s_pos_pg = PG_TOP;    /* the page the last exit left, RAM mirror */
static int  s_pos_cur;            /* the cursor there */
static bool s_pos_loaded;         /* the record has been read once this boot */

/* Which pages a stored id may be restored into. A symbolic bitmask, not a table
 * designator or a switch arm — the suite pins the page inventory as the only
 * line-start [PG_*] set and the switch model dead, and whether a page re-enters
 * from its id alone is a fact about this file's navigation rather than the
 * table's. A page absent here is left out on purpose: APP/APPACT name an app that
 * may have uninstalled since, CAPS needs a selected slot, SHARE is the window's,
 * PAIR and RESET are a card's — a stored position into either would be a cursor
 * into an ask that ended while the orb was off — and LANDING is unarmed. */
static bool pos_restorable(int pg)
{
    const unsigned ok = (1u << PG_TOP) | (1u << PG_DISPLAY)
                      | (1u << PG_ABOUT) | (1u << PG_UNITS);
    return pg >= 0 && pg < PG_N && ((ok >> pg) & 1u) != 0;
}

/* Read the record once. A first boot, an erased partition, or a stored page the
 * menu no longer ships all leave s_pos_pg at TOP, so a restore that cannot
 * resolve is exactly the open-at-the-top behaviour this replaced. */
static void pos_load(void)
{
    if (s_pos_loaded) return;
    s_pos_loaded = true;
    nvs_handle_t h;
    if (nvs_open(MENU_POS_NS, NVS_READONLY, &h) != ESP_OK) return;
    int32_t pg = PG_TOP, cur = 0;
    if (nvs_get_i32(h, MENU_POS_KEY_PG, &pg) != ESP_OK) pg = PG_TOP;
    (void)nvs_get_i32(h, MENU_POS_KEY_CUR, &cur);
    nvs_close(h);
    if (!pos_restorable((int)pg) || pg < 0 || pg >= PG_N) return;   /* keep TOP */
    s_pos_pg  = (int)pg;
    s_pos_cur = (cur < 0) ? 0 : (int)cur;
}

/* Store the edge the owner left on. Idempotent-by-comparison against the RAM
 * mirror, so the steady state costs zero NVS commits — the same reason the
 * router's page_write refuses a write it already holds. */
static void pos_save(int pg, int cur)
{
    if (cur < 0) cur = 0;
    if (pg == s_pos_pg && cur == s_pos_cur) return;
    s_pos_pg  = pg;
    s_pos_cur = cur;
    nvs_handle_t h;
    if (nvs_open(MENU_POS_NS, NVS_READWRITE, &h) != ESP_OK) return;
    (void)nvs_set_i32(h, MENU_POS_KEY_PG,  (int32_t)pg);
    (void)nvs_set_i32(h, MENU_POS_KEY_CUR, (int32_t)cur);
    (void)nvs_commit(h);
    nvs_close(h);
}

void menu_view_set_armed(bool armed)
{
#if CONFIG_ORB_USB_MSC
    /* During a share window the card outranks arming: the router may disarm on
     * the way, and PG_LANDING under a parked ring is the dead frozen menu this
     * card replaced. Keep the page where it is — repaint paints the card from
     * any page state. */
    if (orb_usb_msc_window_open()) { repaint(); return; }
#endif
    /* The save is the disarm edge, mirroring the picker's D35 commit: leaving is
     * the last moment this task knows where the owner stopped, and a detent is a
     * gesture that would otherwise commit a write a second. Only a restorable
     * page is recorded, so leaving from an app page cannot store an id that would
     * later restore onto a vanished app. */
    if (!armed && s_armed && pos_restorable((int)(s_pg - s_pages)))
        pos_save((int)(s_pg - s_pages), s_cur);

    if (!armed) edit_end();
    if (!armed) orb_claim_link_leave();        /* WL: the code leaves the glass with the menu */
    s_armed = armed;
    if (armed) {
        /* Re-enter on the remembered page, letting the page's own enter() hook
         * place the cursor where it knows the value in force lives. A page with
         * no hook keeps the stored row; repaint's cursor_fit clamps it into a row
         * count that may have shrunk since (an app uninstalled, a card walk not
         * yet landed), so a stale row can never strand the highlight off-glass. */
        pos_load();
        s_pg  = P(s_pos_pg);
        s_cur = 0;
        if (s_pg->enter) s_pg->enter();
        else s_cur = s_pos_cur;
        /* Clamp here, not only in the painter: a row the owner left can point past
         * a list that has since shrunk (an app uninstalled, a card walk not yet
         * landed), and the whole rule of the memory is that the dial opens on a
         * row the owner can actually see. cursor_fit is the same one repaint runs,
         * so the two cannot disagree about where the last legal row is. */
        cursor_fit(page_rows());
    } else {
        s_pg  = P(PG_LANDING);
        s_cur = 0;
    }
    /* Drop last attempt's line, so re-entering shows the menu and not a stale
     * complaint about a card that may since have been swapped. */
    s_ui.status[0] = '\0';
    repaint();
    ESP_LOGI(TAG, "%s", armed ? "menu open" : "menu idle");
}

/* The app page's entry, and its two dynamic answers. One visit, one shape:
 * validated on entry rather than per repaint, because the log line is the
 * point and a page that logged it fifty times a second would bury the cursor
 * moves it is kept beside. The one group an app carries opens with the page
 * (owner, 2026-10-26, correcting the closed entry of the day before): an
 * operator who opened Clock to pick a theme found two rows and a word to
 * press, and a header that answers presses only to hide the list again is
 * the folder tree D12 exists not to be. The cursor still lands on row 0 —
 * the header — so a fresh entry rests on a label and not on a theme, whose
 * cursor move would already load its preview onto the plane. The app is
 * armed so its rows can take the knob — undone by leave_app() on the way
 * out, because an app left armed off-glass would take the next detent from
 * the view actually showing. */
static void open_app(const orb_app_t *a)
{
    s_app        = a;
    s_cur        = 0;
    s_group_open = -1;
    for (int i = 0; i < orb_app_opt_count(a); i++)
        if (orb_app_opt_kind(a, i) == OPT_GROUP) { s_group_open = i; break; }
    shape_check(orb_app_opt_count(a));
    orb_app_opt_arm(a, true);
    /* An installed app's page carries its doors, and they speak APPACT's subject. */
    s_door_slot  = app_owned(a) ? orb_app_index_of(a) : -1;
    s_doormode   = 0;
    s_card_sub   = -1;
    s_pg = P(PG_APP);
}

static int ord_app(void) { return top_os_rows() + app_row_index(s_app); }

static void leave_app(void)
{
    orb_app_opt_arm(s_app, false);
    s_app = NULL;
    s_group_open = -1;
    unarm_arms();                        /* a removal arm never outlives its page */
}

/* The press of an app row. The press belongs to the app, at the app's OWN
 * row number, not the glass position the cursor holds: handing an app a
 * visible index would make a closed group every app's problem to renumber.
 * A group header is NOT intercepted here — the shell stopped owning that
 * press on 2026-10-26, because the list opens with the page and the only
 * other answer the shell had was to hide it again: a trap behind an inert
 * header. The press goes to the app at the header's number, and the app
 * that owns a group (the clock, for now) answers it by doing nothing.
 * opt_sel() may start a job, and it may not paint: repaint() below is what
 * puts the app's new answer on the glass. */
static void act_app(int row)
{
    const int rows = orb_app_opt_count(s_app);
    if (row >= visible_rows(rows)) { act_own(row - visible_rows(rows)); return; }
    const int ar = vis_to_row(rows, row);
    if (ar < 0) { go_back(); repaint(); return; }   /* unreachable: rows_app sized it */
    const char *note = orb_app_opt_note(s_app, ar);
    if (note) { strlcpy(s_note, note, sizeof s_note); repaint(); return; }
    orb_app_opt_sel(s_app, ar);
    repaint();
}

/* A press on the top page: the sub-table's row first — a row that acts (AP)
 * says so, a row that opens a page (DISPLAY, UNITS, APPS, ABOUT) names the
 * page — and below the sub-table, the service run.
 * Reaching past those means the exit row, but rows_top() put exactly one row
 * there and the dispatcher already routed it through MENU_GO_EXIT, so this
 * function never sees it. */
static void act_top(int row)
{
    if (row < top_os_rows()) {
        const menu_row_t *r = &s_top[row];
        if (r->act) r->act();
        if (r->to >= PG_LANDING) go_to(r->to, 0);   /* the page's enter() places the cursor */
        repaint();
        return;
    }
    const orb_app_t *a = app_row(row - top_os_rows());
    if (!a) { s_ui.status[0] = '\0'; repaint(); return; }  /* uninstalled since the paint */
    s_pages[PG_APP].open(a);   /* the table names the entry, not this row */
    repaint();
}

/* Move the page cursor: the page being left sheds its state first (it can
 * still read it — that is the point of running leave() before the switch),
 * the page being entered places its own cursor second, over the one the
 * caller named. The exit answer has no page to enter: it disarms through the
 * public door — which is what stops an app being left armed off-glass after
 * the owner leaves — and hands the knob to the router. */
static void go_to(int to, int cur)
{
    /* The exit answer has no page to enter. Out of the shell goes back to the
     * entry the owner stood on before the menu, not to the landing card (owner
     * ruling, 2026-10-25); input_router_menu_exit disarms on the way, and that
     * disarm is the item-3 edge that stores where in the list they stopped. */
    s_note[0] = '\0';                     /* nor does a message box */
    if (to == MENU_GO_EXIT) { input_router_menu_exit(); return; }
    edit_end();                          /* an edit never outlives its page */
    dev_disarm();                        /* K1-4: nor does the developer arm */
    if (s_pg->leave) s_pg->leave();
    s_pg  = P(to);
    s_cur = cur;
    if (s_pg->enter) s_pg->enter();
}

/* ---- plan §51: the app list ------------------------------------------------------
 * A hold anywhere, or a turn on a face with no dial of its own, lands here: every app
 * the knob can show, in the walk's order, then "settings" for the pages this menu has
 * always held. The shell is not a row of its own list. Every row navigates, so the
 * page has no back row; a hold leaves the way it leaves every page, back to the app it
 * was opened from. */
static const orb_app_t *go_app(int row)
{
    for (size_t i = 0; i < orb_app_count(); i++) {
        const orb_app_t *a = orb_app_at(i);
        if (!a || a->kind == ORB_APP_KIND_SHELL) continue;
        if (row-- == 0) return a;
    }
    return NULL;
}

static int rows_go(void)
{
    int n = 0;
    while (go_app(n)) n++;
    return n + 1;                                    /* +1: settings */
}

static void label_go(int row, char *out, size_t outsz, bool *sel_hi)
{
    if (sel_hi) *sel_hi = false;
    const orb_app_t *a = go_app(row);
    if (a) snprintf(out, outsz, "%s", a->title ? a->title : a->slug);
    else snprintf(out, outsz, "settings");
}

static const char *title_go(void) { return "OPEN"; }

static void act_go(int row)
{
    const orb_app_t *a = go_app(row);
    if (a) { input_router_show(a); return; }
    go_to(PG_TOP, 0);
    repaint();
}

void menu_view_switcher(const orb_app_t *from, int step)
{
    edit_end();
    s_armed = true;
    s_pg = P(PG_GO);
    s_cur = 0;
    for (int r = 0; go_app(r); r++)
        if (go_app(r) == from) { s_cur = r; break; }
    s_cur += step;
    cursor_fit(page_rows());
    s_ui.status[0] = '\0';
    repaint();
    ESP_LOGI(TAG, "app list open on row %d", s_cur);
}

void menu_view_open_phone(void)
{
    edit_end();
    s_armed = true;
    s_pg = P(PG_PHONE);
    s_cur = 0;
    s_ui.status[0] = '\0';
    repaint();
    ESP_LOGI(TAG, "phone card open from the carousel");
}

/* BF37 (v192 §7): the carousel's Link card, unlinked — the LINK TO ACCOUNT page, the same page
 * the top row and the service row open; back lands on the top page as the Phone card's does. */
void menu_view_open_link(void)
{
    edit_end();
    s_armed = true;
    s_note[0] = '\0';
    s_pg = P(PG_LINK);
    s_cur = 0;
    s_ui.status[0] = '\0';
    if (s_pg->enter) s_pg->enter();
    repaint();
    ESP_LOGI(TAG, "link page open from the carousel");
}

/* BF37: the major door's word by the link — the top row's label and the carousel card's name. */
const char *menu_view_link_word(void)
{
    return orb_studio_linked() ? ORB_MENU_W_STUDIO_MODE : ORB_MENU_W_LINK_ACCOUNT;
}

void menu_view_open_settings(void)
{
    edit_end();
    s_armed = true;
    s_pg = P(PG_TOP);
    s_cur = 0;
    if (s_pg->enter) s_pg->enter();
    s_ui.status[0] = '\0';
    repaint();
    ESP_LOGI(TAG, "settings open from the carousel");
}

/* The inventory (declared above; the definitions it names ship in this file,
 * in this order). back_to is where "<- back" goes — the page's parent and the
 * row it lands on, in the one place the page itself is written — and
 * MENU_GO_EXIT on the top page turns its last row into "exit", so no page
 * spells a row's navigation twice. */
const menu_page_t s_pages[PG_N] = {
    [PG_LANDING] = { .title = title_top, .back_to = MENU_GO_NONE },
    [PG_TOP]     = { .rows = rows_top, .label = label_top, .title = title_top,
                     .act = act_top, .back_to = MENU_GO_EXIT },
    [PG_APP]     = { .rows = rows_app, .label = label_app, .title = title_app, .hint = hint_app,
                     .act = act_app, .open = open_app, .ordinal = ord_app,
                     .leave = leave_app, .back_to = PG_TOP, .back_cur = 0, .edit = edit_app },
    [PG_DISPLAY] = { .rows = rows_display, .label = label_display, .title = title_display,
                     .hint = hint_display, .act = act_display,
                     .back_to = PG_TOP, .back_cur = 2, .edit = edit_display },
    /* §58: back is go_back's, onto the app's page at its Permissions row. */
    [PG_CAPS]    = { .rows = rows_caps, .label = label_caps, .title = title_caps,
                     .hint = hint_caps, .act = act_caps, .back_to = PG_APPS, .back_cur = 0 },
    /* APPS is the catalog and the two doors' only path on the glass (B4);
     * ABOUT is inert. Both sit in the OS's own run of the top page, so the
     * dynamic app rows and exit shift down with that run without any arithmetic
     * here changing — rows_top() reads TOP_OS_N by sizeof. K2 §9 put PAIRED at
     * the head of that run, which moved every back_cur into it down one. */
    [PG_APPS]    = { .rows = rows_apps, .label = label_apps, .title = title_apps,
                     .hint = hint_apps, .act = act_apps, .enter = enter_apps,
                     .back_to = PG_TOP, .back_cur = 4, .edit = edit_apps },
    [PG_APPACT]  = { .rows = rows_appact, .label = label_appact, .title = title_appact,
                     .hint = hint_appact, .act = act_appact,
                     .ordinal = ord_appact,
                     .back_to = PG_APPS, .back_cur = 0 },
    [PG_UNITS]   = { .rows = rows_units, .label = label_units, .title = title_units,
                     .hint = hint_units, .back_to = PG_TOP, .back_cur = 3, .edit = edit_units },
    [PG_PHONE]   = { .rows = rows_phone, .label = label_phone, .title = title_phone,
                     .hint = hint_phone, .back_to = MENU_GO_EXIT },
    /* PAIRED (K2 §9): the auth store's list, and the two-press door. Not in
     * pos_restorable, on APPS's grounds: the rows are another caller's state, so
     * a stored position into it is a cursor on nothing. */
    [PG_PAIRED]  = { .rows = rows_paired, .label = label_paired, .title = title_paired,
                     .hint = hint_paired, .act = act_paired, .enter = enter_paired,
                     .back_to = PG_TOP, .back_cur = 0 },
    [PG_ABOUT]   = { .rows = rows_about, .label = label_about, .title = title_about,
                     .hint = hint_about, .back_to = PG_TOP, .back_cur = 1 },
    /* The share card: reachable from no row, carrying no rows of its own, and
     * answering no press with navigation — the whole page is the door. The
     * table holds it so the paint path stays the table's; the window installs
     * it (menu_view_share_gate), and only the window can take it off. */
    [PG_SHARE]   = { .rows = rows_share, .label = label_share, .title = title_share,
                     .hint = hint_share, .back_to = MENU_GO_NONE, .back_cur = 0 },
    /* The pairing card (K2 §9): the same shape for the same reasons — the
     * pairing installs it (menu_view_pair_gate) and only the pairing ending
     * takes it off, and the press is the gate's answer, not a navigation. */
    [PG_PAIR]    = { .rows = rows_pair, .label = label_pair, .title = title_pair,
                     .hint = hint_pair, .back_to = MENU_GO_NONE, .back_cur = 0 },
    /* The reset card (k2b-3): the pairing card's shape for the same reasons, and
     * with the same one exception worth saying twice — the pairing's press answers a
     * test the caller can show, this card's press ends the owner's setup. The
     * requester can put it on the glass and cannot take it off, and no row anywhere
     * reaches it: only a live ask installs it (menu_view_reset_gate). */
    [PG_RESET]   = { .rows = rows_reset, .label = label_reset, .title = title_reset,
                     .hint = hint_reset, .back_to = MENU_GO_NONE, .back_cur = 0 },
    [PG_GO]      = { .rows = rows_go, .label = label_go, .title = title_go,
                     .act = act_go, .back_to = MENU_GO_NONE, .back_cur = 0 },
    /* K1-4: DEVELOPER. The mode row's press goes through act_dev's two-press gate;
     * the back row is the table's own (back_to/back_cur), and back lands on the
     * top page's DEVELOPER row — the sixth of the service run now that K2 §9's
     * PAIRED leads it (PAIRED, ABOUT, DISPLAY, UNITS, APPS, DEVELOPER). */
    [PG_DEV]     = { .rows = rows_dev, .label = label_dev, .title = title_dev,
                     .hint = hint_dev, .act = act_dev,
                     .back_to = PG_TOP, .back_cur = 5 },
    /* O3: STUDIO MODE, the seventh of the service run (BF §3 took SET UP OVER USB out from
     * above it); back lands on its row. */
    [PG_STUDIO]  = { .rows = rows_studio, .label = label_studio, .title = title_studio,
                     .hint = hint_studio, .act = act_studio,
                     .back_to = PG_TOP, .back_cur = 6 },
    /* WL: LINK TO ACCOUNT, the eighth of the service run; back lands on its row. BF37's major
     * row is the run's ninth (v192 §7): both service pages keep their entries and their
     * back_cur — the row beside them is a shortcut, not a replacement. */
    [PG_LINK]    = { .rows = rows_link, .label = label_link, .title = title_link,
                     .hint = hint_link, .act = act_link, .leave = leave_link,
                     .back_to = PG_TOP, .back_cur = 7 },
    /* WM §3.1: the moved card, the reset card's shape — reachable from no row, carrying
     * no rows, answering no press through the table, and to no page on back: the gate
     * (menu_view_moved_gate) owns it both ways. Not in pos_restorable, on the reset
     * card's grounds: the card is one network's news, and a stored position into it
     * would resurrect a code the orb no longer means. */
    [PG_MOVED]   = { .rows = rows_moved, .label = label_moved, .title = title_moved,
                     .hint = hint_moved, .back_to = MENU_GO_NONE, .back_cur = 0 },
};

/* ---- docs/knob-edit-plan.md §1.1: the edit mode --------------------------------------
 * A press on a row the page says the knob edits enters it: the row reads the value it
 * will save, each detent moves it by a step its turn's speed picks (knob_edit.c), a
 * press saves through the row's commit, and a hold cancels. Leaving the page or the menu
 * cancels too, so no edit outlives the glass it was made on. */
static struct {
    bool         on;
    int          row;
    const menu_page_t *pg;
    menu_edit_t  e;
    knob_speed_t sp;
} s_edit;

static void edit_end(void) { s_edit.on = false; }

static bool edit_begin(int row)
{
    menu_edit_t e;
    memset(&e, 0, sizeof e);
    if (!s_pg->edit || !s_pg->edit(row, &e)) return false;
    if (e.v < e.r.min) e.v = e.r.min;
    if (e.v > e.r.max) e.v = e.r.max;
    s_edit.on = true;
    s_edit.row = row;
    s_edit.pg = s_pg;
    s_edit.e = e;
    knob_speed_reset(&s_edit.sp);
    repaint();
    return true;
}

static void edit_input(int32_t delta, bool pressed)
{
    if (s_edit.pg != s_pg) { edit_end(); return; }          /* the page moved under it */
    char row[48];
    if (pressed) {
        s_edit.e.commit(s_edit.row, s_edit.e.v);
        s_edit.e.fmt(s_edit.row, s_edit.e.v, row, sizeof row);
        ESP_LOGI(TAG, "edit %s row %d saved: %s", page_title(), s_edit.row, row);
        edit_end();
        repaint();
        return;
    }
    if (!delta) return;
    const int32_t n = delta < 0 ? -delta : delta;
    const int32_t step = knob_speed_step(&s_edit.sp, n, esp_timer_get_time(), s_edit.e.r.step_max);
    /* Up the value is up the list (knob.h): col_step is the sense for "more". */
    s_edit.e.v = knob_edit_move(s_edit.e.v, knob_col_step(delta) * n, step, &s_edit.e.r);
    repaint();
}

/* The app page's rows: the app says which it edits, and the row reads as label_app
 * draws it, with the value not yet saved. */
static void fmt_app(int row, int32_t v, char *out, size_t outsz)
{
    const int ar = vis_to_row(orb_app_opt_count(s_app), row);
    const orb_opt_kind_t k = drawn_kind(orb_app_opt_count(s_app), ar);
    snprintf(out, outsz, "%s%s  (%s)", k == OPT_ITEM ? "  " : "",
             orb_app_opt_label(s_app, ar), orb_app_opt_fmt(s_app, ar, v));
}
static void commit_app(int row, int32_t v)
{
    orb_app_opt_set(s_app, vis_to_row(orb_app_opt_count(s_app), row), v);
}
static bool edit_app(int row, menu_edit_t *e)
{
    if (!s_app) return false;
    const int ar = vis_to_row(orb_app_opt_count(s_app), row);
    orb_opt_edit_t oe;
    if (ar < 0 || !orb_app_opt_edit(s_app, ar, &oe)) return false;
    e->r = (knob_range_t){ oe.min, oe.max, oe.wrap, oe.step_max };
    e->v = oe.value;
    e->fmt = fmt_app;
    e->commit = commit_app;
    return true;
}

/* The display page's timeout, in minutes. */
static void fmt_display(int row, int32_t v, char *out, size_t outsz)
{
    (void)row;
    snprintf(out, outsz, "timeout:  %ld min", (long)v);
}
static void commit_display(int row, int32_t v)
{
    (void)row;
    job_post(job_dim_to, (int)v);
}
static void fmt_units(int row, int32_t v, char *out, size_t outsz)
{
    const char *l = orb_units_label(row, (int)v);
    snprintf(out, outsz, "%s:  %s", UNIT_ROW[row], l ? l : "?");
}
static void commit_units(int row, int32_t v)
{
    job_post(job_units, row * 8 + (int)v);
}
static bool edit_units(int row, menu_edit_t *e)
{
    if (row < 0 || row >= ORB_UNITS_KINDS) return false;
    e->r = (knob_range_t){ 0, orb_units_count(row) - 1, true, 1 };
    e->v = unit_now(row);
    e->fmt = fmt_units;
    e->commit = commit_units;
    return true;
}

static bool edit_display(int row, menu_edit_t *e)
{
    if (row != 1) return false;
    const uint32_t s = idle_dim_timeout_s();
    e->r = (knob_range_t){ 1, TO_MIN_MAX, false, 5 };
    e->v = (int32_t)((s + 30u) / 60u);
    e->fmt = fmt_display;
    e->commit = commit_display;
    return true;
}

/* The press, table-driven. The two answers every page shares are decided
 * here: the last row is the page's exit — "<- back" where there is a parent,
 * "exit" where the table says MENU_GO_EXIT — and every press routes through
 * the busy and armed gates in menu_view_apply_input before this runs. What
 * remains is the page's own act(), and this function finally has no LVGL and
 * no card in it: the host suite tests it directly, press paths included. */
static void activate(void)
{
    const int rows = s_pg->rows ? s_pg->rows() : 0;
    if (rows <= 0 || s_cur >= rows) return;
    if (s_cur == rows - 1 && s_pg->back_to != MENU_GO_NONE) { go_back(); repaint(); return; }
    if (edit_begin(s_cur)) return;      /* a knob-edited row: the press enters the edit */
    if (s_pg->act) s_pg->act(s_cur);
}

/* The four accessors the view calls, each one line of table now. They keep
 * their old names because the view and the sentinel speak them, and
 * page_rows() keeps the armed check as its own: unarmed means no list at all,
 * decided in one place so the painter and the cursor clamp cannot drift into
 * disagreeing about whether rows exist. */
static int page_rows(void) { return s_armed && s_pg->rows ? s_pg->rows() : 0; }

static void row_text(int row, char *out, size_t outsz, bool *sel_hi)
{
    out[0] = '\0';
    if (sel_hi) *sel_hi = false;
    if (s_edit.on && s_edit.pg == s_pg && row == s_edit.row) {   /* the value being edited */
        s_edit.e.fmt(row, s_edit.e.v, out, outsz);
        if (sel_hi) *sel_hi = true;
        return;
    }
    if (s_pg->label) s_pg->label(row, out, outsz, sel_hi);
}

static const char *page_title(void) { return s_pg->title ? s_pg->title() : "SETTINGS"; }

/* The header as painted (§7 item 6). A page longer than the glass scrolls, and a
 * scrolled list with no position readout cannot answer "how far am I from the
 * end" — the zone picker is 63 rows and the highlight alone does not say whether
 * you are at 4 or 60. The gate is the window's own (rows > ROW_MAX), not a flag
 * a page can forget to set: a page that draws every row needs no readout and
 * gets none, and a page that scrolls cannot be reached without one. The
 * denominator is page_rows() rather than the plan's example 62 because this page
 * has 63 rows and the cursor fits on the back row; a header that could read
 * 63/62 would be a worse lie than one the plan miscounted. The cursor log line
 * keeps page_title(): its row N/M is the same number in the walk driver's own
 * 0-based shape, so the line stays the glass's witness without doubling the
 * digits into the log. */
/* The rows the list may use: all five, or four while a status line is up. The
 * line sits where a fifth row lands, so on a page that fills the glass the two
 * were drawn over each other ("HSB: installed" beside "uninstall", Gold,
 * 2026-11-07); every page had that, an app's one page just reaches five rows
 * every time. ABOUT's QR takes the list's place and the line's, so it keeps five. */
static int rows_on_glass(void)
{
    return (s_ui.status[0] && !about_qr_on() && !link_qr_on()) ? ROW_MAX - 1 : ROW_MAX;
}

static void title_line(char *out, size_t outsz)
{
    const int rows = page_rows();
    if (rows > rows_on_glass())
        snprintf(out, outsz, "%s  %d/%d", page_title(), s_cur + 1, rows);
    else
        snprintf(out, outsz, "%s", page_title());
}

static const char *page_hint(void)
{
    s_painted_busy = orb_jobs_busy();
    if (s_note[0]) return "push: OK";
    if (s_painted_busy) return "working...";
    if (s_edit.on) return "rotate: adjust   push: save   hold: cancel";
    return s_pg->hint ? s_pg->hint() : "rotate: choose   push: open";
}


void menu_view_apply_input(int32_t delta, bool pressed)
{
    if (!s_armed) return;                    /* the router owns the knob here */

    /* A job is running: the row it is working on is already chosen, so moving
     * the cursor now would leave the highlight somewhere other than the thing
     * being applied and the status line would arrive about the old row. The
     * worker cannot be cancelled, so the honest UI is to freeze and show
     * "working..." (page_hint) until the result lands. */
    if (orb_jobs_busy()) return;

    if (s_note[0]) {                         /* the box takes the gesture that closes it */
        if (pressed || delta) { s_note[0] = '\0'; repaint(); }
        return;
    }
    if (s_edit.on) { edit_input(delta, pressed); return; }
    if (pressed) { activate(); return; }
    if (delta == 0) return;

    const int rows = page_rows();
    if (rows <= 0) return;

    /* The sign comes from the knob layer, not from this file: one constant decides
     * the sense for every screen, and this list follows it. See knob.h. */
    int next = s_cur + knob_row_step(delta);
    if (next == s_cur) return;
    if (next < 0) next = 0;
    /* Clamp rather than wrap: a 62-row list that rings lets one fast turn land
     * anywhere but where the hand was heading, and on a dial with no way to
     * see the whole list at once that reads as the knob being ignored. */
    if (next >= rows) next = rows - 1;

    /* Inside an open group the clamp is the group's, not the page's (D12): while
     * items are on the glass the walk cannot fly above their header, because a
     * detent that carried the cursor past the row that shuts the group would
     * strand the owner who opened it somewhere down the page looking for it.
     * The floor of the walk is the header itself and the ceiling is the page's
     * last row (owner, 2026-10-26): the first item and the back row are both on
     * the glass, and a cursor that could not rotate onto either made an open
     * group a locked room. Pressing the header does nothing; pressing the back
     * row leaves. */
    if (s_pg == P(PG_APP) && s_app && s_group_open >= 0) {
        const int arows = orb_app_opt_count(s_app);
        const int cur = vis_to_row(arows, s_cur);
        if (cur >= 0 && drawn_kind(arows, cur) == OPT_ITEM) {
            const int lo = row_to_vis(arows, s_group_open);
            const int hi = rows - 1;               /* the back row, always last */
            if (lo >= 0) {
                if (next < lo) next = lo;
                if (next > hi) next = hi;
            }
        }
    }
    if (next == s_cur) return;
    /* Any move of the cursor ends the uninstall arm (P5.3): the confirmation is
     * a second press on THE SAME ROW, and an arm that survived a detent would
     * let the press that follows a rotation erase an app the owner had already
     * walked away from. The helper takes the confirmation's own line with it —
     * the arm and the prompt are one fact, and the bench caught a detent that
     * cleared the first and left the second on the glass. */
    unarm_arms();
    s_cur = next;
    /* Where the cursor landed, in the log. The menu never said: it repaints the
     * highlight and that was the only answer, so driving it blind over
     * /api/v1/screen?turn=N could not tell a clamped turn from a registered one.
     * Three scripted walks pressed the AP stub believing they had chosen DISPLAY,
     * and fired the zone write believing they were committing the dim timeout -- the
     * symptoms all read as a swallowed knob, which is the exact report this
     * feature already carries. The row text is this screen's own truth, so the
     * line cannot drift from what the glass shows. */
    char row[40];
    bool hi;
    row_text(s_cur, row, sizeof row, &hi);
    ESP_LOGI(TAG, "cursor %s row %d/%d: %s", page_title(), s_cur, rows - 1, row);
    repaint();
}

void menu_view_status(const char *msg)
{
    strlcpy(s_ui.status, msg ? msg : "", sizeof s_ui.status);
    repaint();
}

bool menu_view_opt_long(void)
{
    if (!s_armed) return false;                    /* the router owns the knob */

    /* A hold with the message box up closes the box, and only the box. */
    if (s_note[0]) { s_note[0] = '\0'; repaint(); return true; }

    /* A hold during an edit cancels it, and only it: the value stays as saved. */
    if (s_edit.on) { edit_end(); repaint(); return true; }

    /* A page's own long hook has first refusal (D12). Below it the app page
     * answers exactly like every other page: the hold exits the menu. It used
     * to collapse the open group first; the header is inert now and collapsing
     * under it would hide the list behind a row that cannot bring it back —
     * only an exit and a re-entry could, so the collapse was a trap with an
     * extra step (owner, 2026-10-26). The clock's own hook still parks on
     * Home and takes the hold before this rule. */
    if (s_pg == P(PG_APP) && s_app) {
        if (orb_app_opt_long(s_app)) return true;
    }

    /* Nothing was open to collapse. Owner ruling, 2026-10-25: the hold is the
     * way out of the menu, and out of the menu means back to the entry the
     * glass showed before the shell took it — the same door the exit row
     * takes, so a hold from the top list and a hold from the depths of the
     * tree both land where the owner stood on their way in. The landing card
     * is not the answer to leaving; it stays what always was, the face of an
     * unarmed shell (a bench request, or a share window parked over the dial).
     *
     * The share page says no on its own row: while the window is open the
     * gate above this function swallows the hold and answers with the release,
     * and this hook must not grow a second, quieter door out of the window. */
    if (s_pg == P(PG_SHARE)) return false;
    /* K2 §9: the same refusal for the pairing card — the gate above this function
     * already heard the hold and answered it as a no, so a hook that went on to
     * exit the menu here would open a second, quieter door out of a pairing the
     * owner was about to cancel anyway. */
    if (s_pg == P(PG_PAIR)) return false;
    unarm_arms();                        /* K1-4: the hold is a leaving, and no
                                          * armed confirmation — removal, card
                                          * copy or developer mode — survives one */
    input_router_menu_exit();
    return true;
}

void menu_view_service(void)
{
#if CONFIG_ORB_USB_MSC
    /* A loan that fell through (no card, a refused alloc) returns the mode to
     * OFF without a reboot while the card may still be the painted page: the
     * glass is live again, so put the page back that was there before the
     * press. The reboot exit never reaches this line — the glass is parked
     * and the boot that follows rebuilds everything. */
    if (s_pg == P(PG_SHARE) && !orb_usb_msc_window_open()) {
        s_share_painted = -1;
        s_pg = s_app ? P(PG_APP) : P(PG_TOP);
        s_cur  = 0;
        ESP_LOGI(TAG, "share refused — the menu is live again");
        repaint();
    }
#endif
    /* WL: LINK TO ACCOUNT shows the link's words as they move; a code arriving, or the cursor
     * coming back to its row, arms the QR's two minutes; the QR resting repaints too. */
    if (s_armed && s_pg == P(PG_LINK)) {
        static char s_link_said[48];
        static int  s_link_prev_st = -1, s_link_prev_cur = -1;
        static bool s_link_prev_qr;
        char said[sizeof s_link_said];
        const int st = orb_claim_link_state();
        if (st == ORB_LINK_SHOWING && s_cur == 0 &&
            (s_link_prev_st != ORB_LINK_SHOWING || s_link_prev_cur != 0 || s_link_qr_until == 0))
            s_link_qr_until = esp_timer_get_time() + LINK_QR_REST_US;
        s_link_prev_st = st;
        s_link_prev_cur = s_cur;
        const bool qr = link_qr_on();
        static char s_link_cable[48];             /* BF §3: the cable claim's row moves too */
        char cable[sizeof s_link_cable];
        orb_claim_link_row(said, sizeof said, !qr);
        orb_claim_describe(cable, sizeof cable);
        if (qr != s_link_prev_qr || strcmp(said, s_link_said) || strcmp(cable, s_link_cable)) {
            s_link_prev_qr = qr;
            memcpy(s_link_said, said, sizeof said);
            memcpy(s_link_cable, cable, sizeof cable);
            repaint();
        }
    }
    /* v1.9.8: the empty orb's landing follows what arrives (n of m), the wait and its why. */
    /* O3: STUDIO MODE counts its idle timer down and shows the session's words as they move. */
    if (s_armed && s_pg == P(PG_STUDIO)) {
        static char s_studio_said[48];
        char said[sizeof s_studio_said];
        orb_studio_describe(said, sizeof said);
        if (strcmp(said, s_studio_said)) {
            memcpy(s_studio_said, said, sizeof said);
            repaint();
        }
    }
    /* Three independent reasons to repaint, any of which can fire without the
     * others: this screen's own worker landing a result (s_dirty), and the app
     * PG_APP is showing gaining or losing rows out from under a paint. The
     * second is the one that makes a theme page reachable at all — entering it
     * posts the clock's card walk, that walk reaps in orb_app_service_all()
     * BEFORE menu_service is ever reached, so by the time this runs the app
     * already has four rows the glass has never drawn. Without the count
     * re-check the page opens on an empty list and only fills in once the owner
     * turns the knob, which reads as the card being ignored. The third is the
     * same reap for the plane: the preview read lands on the app's worker and
     * changes no row count, so without the stamp re-check a plane that arrives
     * while the cursor rests paints nothing until the next detent — the
     * "previews never show" bug written into the layout. */
    const bool app_grew = (s_pg == P(PG_APP) && s_app &&
                           page_rows() != s_painted_rows);
    uint16_t pw = 0, ph = 0;
    uint32_t pst = 0;
    const void *px = app_preview(&pw, &ph, &pst);
    const bool pv_landed = (px != NULL) != (s_pv_stamp != 0) ||
                           (px && (pst != s_pv_stamp || pw != s_pv_w || ph != s_pv_h));
    const bool own_result = s_dirty;
    const bool busy_flip = s_armed && orb_jobs_busy() != s_painted_busy;
    if (!own_result && !app_grew && !pv_landed && !busy_flip) return;
    s_dirty = false;

    /* §58: a Themes sub-menu's group arrives with the card walk, which can land
     * after the page opened with no group to open. The group opens as it would have at
     * entry, so the themes are on the glass rather than behind an inert header. */
    if (app_grew && s_group_open < 0) {
        for (int i = 0; i < orb_app_opt_count(s_app); i++)
            if (orb_app_opt_kind(s_app, i) == OPT_GROUP) { s_group_open = i; break; }
    }

    if (own_result) {
        xSemaphoreTake(s_res_mx, portMAX_DELAY);
        s_ui = s_shared;
        xSemaphoreGive(s_res_mx);
        /* A card file's door page whose file just installed has no subject left —
         * the file is on the dial now, not "on the card" — and drew "? APP" over a
         * lone back row, which read as a hung dial (Gold, 2026-11-07). Follow the
         * app to its own registry doors instead. */
        if (s_pg == P(PG_APPACT) && s_doormode && !card_subject() && s_pend_slug[0]) {
            const orb_app_t *a = orb_app_find_slug(s_pend_slug);
            if (a && a->installed) s_pages[PG_APP].open(a);   /* its own page, cursor on top */
        }
        /* And the other way: an uninstalled app's row is gone (s_app now names a
         * zeroed entry), so its page follows the app to its card file, whose first
         * door is install again — or back to the list when the card holds no copy. */
        if (s_pg == P(PG_APP) && s_app && !orb_app_is_menu_only(s_app) &&
            !s_app->installed && s_pend_slug[0]) {
            int k = 0;
            while (k < s_card_n && strcmp(s_card_ent[k].slug, s_pend_slug) != 0) k++;
            s_app = NULL;                    /* nothing left to disarm */
            s_group_open = -1;
            if (k < s_card_n) {
                s_pg        = P(PG_APPACT);
                s_doormode  = 1;
                s_card_sub  = k;
                s_door_slot = -1;
                s_cur       = 0;
            } else {
                go_to(PG_APPS, 0);
            }
        }
    }

    /* The theme page's own results are the clock's to reap, through its
     * service() hook: a card walk that finishes while the owner has rotated to
     * the dial must still land, and the app owns what it means. What is left
     * here is this screen's own status line. */
    repaint();
}


