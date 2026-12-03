#pragma once
/**
 * orb_studio_core — every decision of Studio Mode, the site's delivery road to an orb
 * (orb-os-net docs/specs/o3-delivery-design.md §3 and §9; as built in
 * docs/specs/o3-delivery-firmware.md). No IDF include, and the clock and the randomness
 * are always passed in, so tools/host_studio_test.py compiles this file verbatim and drives
 * each hostile case (F1-F7) without a radio:
 *
 *   - the judgement of every answer the site gives (a status, Retry-After, the failure run);
 *   - the session answer (§3.1), the work answer (§3.2) and the check-in answer (§3.6),
 *     each read as at most 8 KiB, one JSON object, nothing after it, a known key at most once;
 *   - the session's state machine: the 15 s poll and its jitter, the 15-minute idle timer
 *     (restarted by a delivery, paused during an update), and how a session ends (§9.2);
 *   - the waits: Retry-After capped at 300 s, 15 s when absent, x (1 + 0-20 %) (§9.3);
 *   - a download's length and hash verdict, and the one retry of a broken fetch (§9.3, §9.4);
 *   - the bodies the orb sends: session, report and check-in, exactly §3's keys, JSON-escaped;
 *   - the check-in's schedule (§9.1) and the words the prompt and the notice show (§9.5, §9.6).
 *
 * The glue (orb_studio.c) owns the task, the HTTPS client, the card, NVS and the log; it
 * holds its mutex around every call that takes an orb_studio_sm_t.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ORB_STUDIO_ANSWER_MAX   8192    /* every answer the site gives (§3)                */
#define ORB_STUDIO_BODY_MAX     4096    /* every body the orb sends (§3: else 413)         */
#define ORB_STUDIO_DELIV_MAX    4       /* deliveries in one work answer                   */
#define ORB_STUDIO_UPD_MAX      16      /* app updates in one session answer               */
#define ORB_STUDIO_APPS_MAX     32      /* apps the orb reports                            */
#define ORB_STUDIO_THEMES_MAX   64      /* themes the orb reports in holds                 */
#define ORB_STUDIO_ID_MAX       64      /* a delivery or release id [A-Za-z0-9_-]          */
#define ORB_STUDIO_SLUG_MAX     32      /* an app slug [a-z0-9_-]                          */
#define ORB_STUDIO_VER_MAX      16      /* "v" + three numbers of up to 4 digits           */
#define ORB_STUDIO_STAMP_MAX    29      /* an installed app's stamp: VER_MAX's + "+<7 hex>-dirty" */
#define ORB_STUDIO_FW_MAX       31      /* the O2 stamp grammar's bound                    */
#define ORB_STUDIO_KIND_MAX     16
#define ORB_STUDIO_SENTENCE_MAX 120
#define ORB_STUDIO_NAME_MAX     32      /* B11: an orb's name, the site's grammar          */
#define ORB_STUDIO_MOVE_MAX     63      /* SM: site B's origin, O1's grammar (ORB_CLAIM_ORIGIN_MAX) */
#define ORB_STUDIO_FREEKB_MAX   16777215u
#define ORB_STUDIO_FW_IMG_MAX   0x00380000u   /* OM F1: the largest image a v1.9.0+ OTA slot holds (3.5 MB) */
#define ORB_STUDIO_IP_MAX       15            /* OM F1: "255.255.255.255"                                   */
#define ORB_STUDIO_REL_MAX      ORB_STUDIO_ID_MAX   /* OM F1: an AppRelease id, the site's id grammar        */
#define ORB_STUDIO_LIC_MAX      16      /* M1f: licences in one session or check-in answer       */
#define ORB_STUDIO_LIC_TEXT_MAX 200     /* M1f: a licence's base64url (docs/signing.md §6)      */
#define ORB_STUDIO_HOLDER_HEX   32      /* M1f: the account tag, lower-case hex                  */

#define ORB_STUDIO_POLL_MS      15000u  /* the work poll                                   */
#define ORB_STUDIO_JITTER_MS    1000u   /* + 0..1 s on every poll                          */
/* §6: the one 15-minute figure, named for what it is - Studio Mode's window. A send's store step
 * touches it (orb_studio_sm_delivery) and a link opens the window on the same figure
 * (orb_studio_link_changed marks it, orb_studio_start opens it): the link path that turns studio
 * on is a send in the site's sense, so it gets the window too. No second constant. */
#define ORB_STUDIO_IDLE_US      (15LL * 60 * 1000000)   /* Studio Mode's window            */
#define ORB_STUDIO_RA_CAP_S     300u    /* a Retry-After is waited at most this long       */
#define ORB_STUDIO_RA_DEFAULT_S 15u     /* a 429/503 that named none                       */
#define ORB_STUDIO_FAILS_END    3       /* transport failures in a row that end a session  */

/* ---- the judgement of one call (§9.2, §9.3) --------------------------------------------- */

enum {
    ORB_STUDIO_V_ANSWER = 0,    /* a status the caller reads (200, 204, 404, 4xx ...)      */
    ORB_STUDIO_V_AGAIN,         /* wait *wait_ms, then make the same call again            */
    ORB_STUDIO_V_END,           /* the session ends: three failures in a row               */
    ORB_STUDIO_V_UNLINK,        /* 401: the token is dead; erase the record, "not linked"  */
};

/* The session's state. */
enum { ORB_STUDIO_OFF = 0, ORB_STUDIO_OPENING, ORB_STUDIO_POLLING };

/* Why a session ended (orb_studio_sm_t.why), for the menu's words and the log. */
enum {
    ORB_STUDIO_END_NONE = 0, ORB_STUDIO_END_IDLE, ORB_STUDIO_END_MENU, ORB_STUDIO_END_SITE,
    ORB_STUDIO_END_UNLINKED, ORB_STUDIO_END_NETWORK, ORB_STUDIO_END_REFUSED,
    ORB_STUDIO_END_DONE,        /* v1.9.16c F4: a work session (a wake's, a check-in's) whose work is done */
};

typedef struct {
    int     state;
    int     why;                /* ORB_STUDIO_END_*, the last end                          */
    bool    ask;                /* the open asks for updates whatever was declined (§3.1)  */
    bool    updating;           /* an update runs: the idle timer is paused                */
    bool    once;               /* F4: a work session; it ends at the first poll with nothing waiting */
    int     fails;              /* transport failures in a row                             */
    int64_t idle_from_us;       /* the idle timer's start (moved on by a pause)            */
    int64_t paused_us;          /* when the pause began                                    */
    int64_t next_us;            /* when the next poll is due                               */
    /* one retry of a fetch that broke mid-body, per delivery id (§9.3) */
    char    broken[ORB_STUDIO_DELIV_MAX][ORB_STUDIO_ID_MAX + 1];
} orb_studio_sm_t;

void orb_studio_sm_init(orb_studio_sm_t *sm);
/** Studio Mode on: OPENING, the open due now, the idle timer from now. False when a
 *  session already runs (an ask then still raises the next open's ask: no-op here). */
bool orb_studio_sm_start(orb_studio_sm_t *sm, bool ask, int64_t now_us);
/** v1.9.16c F4 (contract 4): mark the session just started as a work session (a wake's or a
 *  check-in's "work waits"): it ends, ORB_STUDIO_END_DONE, at the first poll the site answers with
 *  nothing waiting (orb_studio_sm_idle_done). False, nothing marked, when no session is opening. */
bool orb_studio_sm_once(orb_studio_sm_t *sm);
/** A poll was answered with nothing waiting (204): a work session ends here, DONE. True when it
 *  did; an owner's session (not once), or one mid-update, goes on. */
bool orb_studio_sm_idle_done(orb_studio_sm_t *sm);
/** Studio Mode off, for `why`. */
void orb_studio_sm_stop(orb_studio_sm_t *sm, int why);
/** The session answer came: POLLING, the first poll one interval on. */
void orb_studio_sm_opened(orb_studio_sm_t *sm, int64_t now_us, uint32_t rnd);
/** A poll was answered: the next one interval on (15 s + 0-1 s of jitter). */
void orb_studio_sm_polled(orb_studio_sm_t *sm, int64_t now_us, uint32_t rnd);
/** A delivery arrived: the idle timer starts again. */
void orb_studio_sm_delivery(orb_studio_sm_t *sm, int64_t now_us);
/** An update begins / ends: the idle timer does not run in between. */
void orb_studio_sm_pause(orb_studio_sm_t *sm, int64_t now_us);
void orb_studio_sm_resume(orb_studio_sm_t *sm, int64_t now_us);
/** The idle timer ran out: the session ends (true) with why IDLE. */
bool orb_studio_sm_expire(orb_studio_sm_t *sm, int64_t now_us);
/** Seconds left on the idle timer (the menu's "14:59 left"), 0 when off. */
int  orb_studio_sm_left_s(const orb_studio_sm_t *sm, int64_t now_us);
/** Milliseconds until the next poll is due (0 = now). */
uint32_t orb_studio_sm_wait_ms(const orb_studio_sm_t *sm, int64_t now_us);

/** The wait a 429/503 earns: Retry-After (0 = absent) capped at 300 s, 15 s when absent,
 *  x (1 + rnd's 0-20 %), in milliseconds. */
uint32_t orb_studio_core_retry_ms(uint32_t retry_after_s, uint32_t rnd);

/** One call's outcome. transport_ok: a status line arrived (status then holds it).
 *  Answers ORB_STUDIO_V_*; *wait_ms is set for AGAIN. A status the caller reads resets the
 *  failure run; 429 and 503 wait and never count; a missing status line, a 3xx and a 5xx
 *  other than 503 count, waiting 30 s then 60 s, and the third in a row is END. */
int orb_studio_core_judge(orb_studio_sm_t *sm, bool transport_ok, int status,
                          uint32_t retry_after_s, uint32_t rnd, uint32_t *wait_ms);

/** A fetch broke mid-body (§9.3): true the first time for this id (fetch again at the
 *  next poll), false the second (report it failed). */
bool orb_studio_core_fetch_broke(orb_studio_sm_t *sm, const char *id);
/** The delivery was reported: forget its retry. */
void orb_studio_core_fetch_done(orb_studio_sm_t *sm, const char *id);

/* ---- the answers (§3.1, §3.2, §3.6) ------------------------------------------------------- */

enum { ORB_STUDIO_A_BAD = -1, ORB_STUDIO_A_NONE = 0, ORB_STUDIO_A_END, ORB_STUDIO_A_WORK };

#define ORB_STUDIO_DNAME_RAW    95      /* BF7: a delivery's name as sent (orb_json's string cap) */
#define ORB_STUDIO_GLASS_GLYPHS 24      /* BF7: the most of it the glass shows                  */

/* OM F1 (§3.2): the kinds of a work item the orb takes. A kind outside this set is kept
 * untakeable so the reader never fetches it but the answer still parses (design F1). */
enum { ORB_STUDIO_K_OTHER = 0, ORB_STUDIO_K_THEME, ORB_STUDIO_K_APP, ORB_STUDIO_K_FIRMWARE };

typedef struct {
    char     id[ORB_STUDIO_ID_MAX + 1];
    char     kind[ORB_STUDIO_KIND_MAX + 1];
    uint32_t size;
    char     sha256[65];        /* 64 lowercase hex                                        */
    bool     overwrite;
    bool     takeable;          /* kind is theme, app or firmware (the kinds this orb takes) */
    /* OM F1 (§3.2): what kind this is (ORB_STUDIO_K_*), and for an app or firmware item the
     * keys that name its artifact. `version` holds an app's (orb_studio_version_ok) or a
     * firmware's stamp (fw_ok); `release` is the app's, the AppRelease id it is fetched by. */
    int      k;
    char     slug[ORB_STUDIO_SLUG_MAX + 1];      /* app: orb_studio_slug_ok                */
    char     version[ORB_STUDIO_FW_MAX + 1];     /* app / firmware: as above               */
    char     release[ORB_STUDIO_REL_MAX + 1];    /* app: the AppRelease id                 */
    /* BF7 (bf-v191 firmware §1.2, §7.2): the design's display name, untrusted UTF-8 as the
     * site sent it. Optional; a name that is not one string of 1..95 bytes, or that comes
     * twice, is dropped and the item kept. Only orb_studio_core_glass_name may show it. */
    bool     has_name;
    char     name[ORB_STUDIO_DNAME_RAW + 1];
    /* M1f (m1f-licence-design.md §1.3): an app item's licence, base64url as the site sent it.
     * Optional; one that is not one string of 1..200 base64url characters, or comes twice, is
     * dropped and the item kept: the install then refuses a paid file for want of it. */
    bool     has_licence;
    char     licence[ORB_STUDIO_LIC_TEXT_MAX + 1];
    /* D53 (app-platform-plan §0.17): the owner approved this item on the page that queued it.
     * True only for the literal JSON true, once, on an app or firmware item; anything else
     * costs the approval, never the item (it is asked on the glass as before). */
    bool     approved;
} orb_studio_delivery_t;

typedef struct {
    int                   n;
    orb_studio_delivery_t d[ORB_STUDIO_DELIV_MAX];
    bool                  has_name;             /* the answer's name passed the grammar     */
    char                  name[ORB_STUDIO_NAME_MAX + 1];
    bool                  has_move;             /* SM: a move:{origin} that passed the grammar */
    char                  move[ORB_STUDIO_MOVE_MAX + 1];
} orb_studio_work_t;

/** The work answer (a 200's body): A_END for end:true, A_WORK with w filled (n may be 0),
 *  or A_BAD for anything that breaks a rule — ignored whole, nothing fetched. theme_max,
 *  app_max and fw_max are the store door's, the app door's and the OTA slot's ceilings. over:
 *  the body passed the read cap. OM F1 (§3.2): an item's `kind` decides its required keys;
 *  a broken known item is A_BAD whole, an unknown kind is kept with takeable false. */
int orb_studio_core_work(const char *body, size_t len, bool over, uint32_t theme_max,
                         uint32_t app_max, uint32_t fw_max, orb_studio_work_t *w);

#define ORB_STUDIO_NOTICE_MS 10000   /* D53: the approved firmware's restart notice, on the glass */

/* D53: what the glue does with an item. True when the item carries the owner's approval and
 * is an app or firmware item: the glue then does not ask on the glass (an app) or shows the
 * restart notice instead of the question (a firmware). NULL is false. */
bool orb_studio_core_work_approved(const orb_studio_delivery_t *dv);

/* D53: the restart notice's answer, read. `answer` is an orb_confirm_t value as an int (the
 * core includes no orb_confirm.h). */
enum { ORB_STUDIO_NOTICE_GO = 0, ORB_STUDIO_NOTICE_DECLINE, ORB_STUDIO_NOTICE_DEFER };
int orb_studio_core_notice_verdict(int answer);

typedef struct {
    char     id[ORB_STUDIO_ID_MAX + 1];
    char     slug[ORB_STUDIO_SLUG_MAX + 1];
    char     version[ORB_STUDIO_VER_MAX + 1];
    uint32_t size;
    char     sha256[65];
} orb_studio_app_upd_t;

/* B8 (docs/specs/o3-extras-firmware.md §1): the seed a freshly set-up orb is offered — the
 * clock app (required) and, when the site has one, its seed theme (Skeleton). */
#define ORB_STUDIO_SEED_NAME_MAX 64

/* v1916 (app-platform-plan §72): the default apps a seed may bring, in this order. A slug's
 * index here is its bit in the resume mark; no other slug is ever seeded. */
#define ORB_STUDIO_SEED_APPS_MAX    3
#define ORB_STUDIO_SEED_THEMES_MAX  2
#define ORB_STUDIO_SEED_STEPS_MAX   (ORB_STUDIO_SEED_APPS_MAX * (1 + ORB_STUDIO_SEED_THEMES_MAX))
/** "clock" 0, "news" 1, "flights" 2; -1 for any other string (NULL included). */
int orb_studio_core_seed_app_index(const char *slug);

typedef struct {
    char     name[ORB_STUDIO_SEED_NAME_MAX + 1];  /* "" when it came over the cable          */
    uint32_t size;                                /* 0 when it came over the cable           */
    char     sha256[65];
} orb_studio_seed_file_t;

typedef struct {
    char     slug[ORB_STUDIO_SLUG_MAX + 1];
    char     version[ORB_STUDIO_VER_MAX + 1];     /* "" when it came over the cable          */
    uint32_t size;                                /* 0 when it came over the cable           */
    char     sha256[65];
    int      n_themes;                            /* 0..2: themes[0] worn, themes[1] stored  */
    orb_studio_seed_file_t themes[ORB_STUDIO_SEED_THEMES_MAX];
} orb_studio_seed_app_t;

typedef struct {
    bool     on;                                /* a well-formed seed was offered           */
    char     app_version[ORB_STUDIO_VER_MAX + 1];
    uint32_t app_size;
    char     app_sha256[65];
    bool     theme;                             /* ... with a theme part                    */
    char     theme_name[ORB_STUDIO_SEED_NAME_MAX + 1];
    uint32_t theme_size;
    char     theme_sha256[65];
    /* v1916: every seed fills apps[] — from `seed.apps` when it passed every rule (full), else
     * the legacy pair as one app (apps[0] the clock, its one theme when the pair has one).
     * n_apps is 1..3 whenever on, 0 when !on; callers only ever walk apps[]. */
    bool                  full;
    int                   n_apps;
    orb_studio_seed_app_t apps[ORB_STUDIO_SEED_APPS_MAX];
} orb_studio_seed_t;

typedef struct {
    bool                 fw;                    /* a firmware is announced                  */
    bool                 fw_cable;              /* ... and needs the cable (true unless a fetchable offer) */
    char                 fw_version[ORB_STUDIO_FW_MAX + 1];
    /* OM F1 (§3.2): a fetchable firmware offer — `cable: false` with a size and sha256. */
    uint32_t             fw_size;               /* 0 unless !fw_cable                       */
    char                 fw_sha256[65];         /* "" unless !fw_cable                      */
    bool                 work;                  /* OM F1: the check-in answer said work: true */
    bool                 wait;                  /* SV 2a: the answer said wait: true (the wake channel) */
    int                  n;
    orb_studio_app_upd_t a[ORB_STUDIO_UPD_MAX];
    orb_studio_seed_t    seed;                  /* the session answer's seed (B8)           */
    bool                 has_name;              /* orb.name passed the site's grammar (B11) */
    char                 name[ORB_STUDIO_NAME_MAX + 1];
    bool                 has_move;              /* SM: a move:{origin} that passed the grammar */
    char                 move[ORB_STUDIO_MOVE_MAX + 1];
    /* M1f (m1f-licence-design.md §1.3): the orb's account tag, and the licences of the apps it
     * holds (a string, or null: withdrawn). A holder off its grammar is left out; a broken
     * `licences` object drops the licences alone (the seed's rule); has_licences says one came. */
    bool                 has_holder;
    char                 holder[ORB_STUDIO_HOLDER_HEX + 1];
    bool                 has_licences;
    int                  n_lic;
    struct {
        char slug[ORB_STUDIO_SLUG_MAX + 1];
        bool withdrawn;                         /* the value was null                       */
        char text[ORB_STUDIO_LIC_TEXT_MAX + 1];
    } lic[ORB_STUDIO_LIC_MAX];
    /* D54 (plan §0.18): the answer's `accepts` list named "themeApp" — the site reads an app
     * on every theme item, so the bodies may carry it. Anything that is not one well-formed
     * list of at most 8 strings of 1..32 bytes leaves this false and costs nothing else: a
     * broken `accepts` never makes the answer A_BAD (the seed's and the licences' rule). */
    bool                 accepts_theme_app;
} orb_studio_updates_t;

/** The session answer: A_WORK with u filled (u->n may be 0), or A_BAD (the session goes
 *  on with no prompt). app_max is the app door's ceiling (ORB_APP_UPLOAD_MAX), theme_max the
 *  store door's (ORB_THEME_UPLOAD_MAX) for the seed's theme. A broken `seed` drops the seed
 *  alone (u->seed.on false); a name that breaks the site's grammar is left out (has_name). */
int orb_studio_core_session(const char *body, size_t len, bool over, uint32_t app_max,
                            uint32_t theme_max, orb_studio_updates_t *u);

/** The check-in answer: A_WORK with u filled (no ids, sizes or hashes in its updates: notices
 *  only), or A_BAD. BF13 (bf-v191 firmware §13): it may carry `seed`, read exactly as the
 *  session answer's (app_max, theme_max its ceilings); a broken seed drops the seed alone. */
int orb_studio_core_checkin(const char *body, size_t len, bool over, uint32_t app_max,
                            uint32_t theme_max, orb_studio_updates_t *u);

/* ---- B8: the seed (docs/specs/o3-extras-firmware.md §1) ------------------------------------------ */

#define ORB_STUDIO_SEED_RESUMES 6       /* a broken seed fetch is resumed at most this often       */

enum {
    ORB_STUDIO_SEED_NONE = 0,   /* nothing offered: nothing to do or report                    */
    ORB_STUDIO_SEED_SKIP,       /* the orb has a clock the seed did not bring: report, no fetch */
    ORB_STUDIO_SEED_BOTH,       /* the app, then the theme (when offered)                       */
    ORB_STUDIO_SEED_THEME,      /* the seed brought the clock earlier: the theme half is owed    */
    ORB_STUDIO_SEED_DONE,       /* the seed brought the clock and there is no theme: report ok   */
};

/** What to do with an offered seed. has_clock: a card row named clock exists. mark: the NVS
 *  seed mark (1 = the seed itself installed the clock and the theme is owed; else 0). */
int orb_studio_core_seed_plan(const orb_studio_seed_t *s, bool has_clock, int mark);

/* The resume mark (NVS u16, step 2 stores it): bit i = default app i was installed by the seed;
 * bit 3 + 2*i + k = its theme slot k is done. */
#define ORB_STUDIO_SEED_MK_APP(i)       ((uint16_t)(1u << (i)))
#define ORB_STUDIO_SEED_MK_THEME(i, k)  ((uint16_t)(1u << (3 + 2 * (i) + (k))))

/* What the card holds of a seeded app, as the glue reports it to the planner. */
enum {
    ORB_STUDIO_SEED_HAVE_NONE = 0,   /* no card row                                              */
    ORB_STUDIO_SEED_HAVE_OWNERS,     /* a row the load rule does not hold: the owner's app        */
    ORB_STUDIO_SEED_HAVE_HELD,       /* a held, replaceable row (BF8 §8.4) not newer than offered */
    ORB_STUDIO_SEED_HAVE_HELD_NEWER, /* a held row whose version is newer than the one offered    */
};
/* Why an app is left alone (kept[i]); 0 = it is not. */
enum {
    ORB_STUDIO_SEED_KEPT_OWNERS = 1, /* the owner's own app: never touched, nor its themes */
    ORB_STUDIO_SEED_KEPT_REMOVED,    /* the seed brought it and it is gone: the owner removed it */
    ORB_STUDIO_SEED_KEPT_NEWER,      /* the card's copy is newer: never replaced */
};
enum { ORB_STUDIO_STEP_APP = 1, ORB_STUDIO_STEP_WEAR, ORB_STUDIO_STEP_FILE };
typedef struct { uint8_t app; uint8_t kind; uint8_t slot; } orb_studio_seed_step_t;  /* app: index into s->apps */

/** v1916 (app-platform-plan §72): the steps of an on seed, in order, into
 *  out[ORB_STUDIO_SEED_STEPS_MAX]; returns their count (0 when !s or !s->on). have[i] is what
 *  the card holds of s->apps[i]; mark is the resume mark; kept[i] (array of
 *  ORB_STUDIO_SEED_APPS_MAX, may be NULL) gets why app i is left alone. */
int orb_studio_core_seed_steps(const orb_studio_seed_t *s, const int *have, uint16_t mark,
                               orb_studio_seed_step_t *out, int *kept);

/** The door a seed file is fetched from: "/api/orb/v1/seed/app" for the clock's file
 *  (sha == s->app_sha256), "/api/orb/v1/seed/theme" for the clock's worn theme
 *  (s->theme && sha == s->theme_sha256), else "/api/orb/v1/seed/<sha>". false (out "") when
 *  sha is not 64 lowercase hex or out is too small. */
bool orb_studio_core_seed_path(const orb_studio_seed_t *s, const char *sha, char *out, size_t cap);

/** The report's ok-sentence for the first kept app (in apps order), or out "" when none was kept.
 *  The kept clock that is the owner's keeps today's bytes "this orb already has a clock"; every
 *  other case is its orb.link.seed-* word with APPNAME = the slug. */
void orb_studio_core_seed_note(const orb_studio_seed_t *s, const int *kept, char *out, size_t cap);


/** The wait before resume n (1-based) of a broken seed fetch: 2, 4, 8, 16, 30, 30 s; 0 past
 *  ORB_STUDIO_SEED_RESUMES (give it up). */
uint32_t orb_studio_core_resume_ms(int n);

/** A 206's Content-Range among the response's "name: value\n" header lines: true only for
 *  exactly "bytes <from>-<size-1>/<size>" (the name in any case, spaces around the value). */
bool orb_studio_core_content_range(const char *hdrs, uint32_t from, uint32_t size);

/* ---- B11: the name ----------------------------------------------------------------------------------- */

/** The site's grammar: [A-Za-z0-9 ._-]{1,32}, no leading/trailing space, period or underscore,
 *  no double space, no "..". */
bool orb_studio_core_name_ok(const char *s);
/** The site's name applies: it passes the grammar and is not the last one this orb applied. */
bool orb_studio_core_name_due(const char *site, const char *applied);

/* ---- SM: the site move (docs/specs/sm-site-move-firmware.md §2) ------------------------------------------------ */

/** Site B's origin, from a move instruction: https://host[:port] of O1's host grammar,
 *  https-only whatever a dev build lets its own site be — a move carries a claim. The
 *  answer's reader leaves one that breaks this out (nothing else about the answer changes). */
bool orb_studio_core_move_ok(const char *s);

/* ---- a download (§9.4 step 3) ---------------------------------------------------------------- */

typedef struct {
    uint32_t want;              /* the size the work answer named                          */
    uint32_t got;
    uint32_t from;              /* B8: the byte this request's body starts at (a resume)   */
    bool     over;              /* more bytes than that came (or were declared)            */
    int      permille;          /* §17: what the ring was told last; -1 before the first   */
} orb_studio_dl_t;

void orb_studio_dl_begin(orb_studio_dl_t *dl, uint32_t want);
/** BF5: a download begun with want 0 takes its size from the declared Content-Length, which
 *  must be 1..max; false (refuse it) otherwise. A download that knew its size: true, no-op. */
bool orb_studio_dl_adopt(orb_studio_dl_t *dl, int64_t content_len, uint32_t max);
/** B8: the next request asks for the rest (Range: bytes=<got>-); its body starts at `got`. */
void orb_studio_dl_resume(orb_studio_dl_t *dl);
/** The declared Content-Length (-1 = none): false when it is not exactly what is left of
 *  `want` from this request's start. */
bool orb_studio_dl_declared(orb_studio_dl_t *dl, int64_t content_len);
/** n more bytes arrived: false (stop, the file is deleted) when they pass `want`. */
bool orb_studio_dl_feed(orb_studio_dl_t *dl, size_t n);
/** BF17 (§17): the download ring's value for this fetch, in permille, or -1 for "say nothing
 *  about it": no size declared, a body that ran past its size, a size of 0 (there is no
 *  percentage of nothing), and every step under a whole tenth.
 *
 *  A Studio download runs over the laptop's Wi-Fi and can be slow, so the edge's own
 *  twice-a-second pace sample reads an uneven byte rate as real speed and paints a stalled
 *  file as a sprint. The core owns the value and the step, and keeps in `dl` what the ring
 *  was last told, so a caller that stores nothing of its own moves the ring only when this
 *  answers something other than -1. */
int orb_studio_core_arc(orb_studio_dl_t *dl);
/** The whole verdict: NULL when exactly `want` bytes came whose sha256 (the 32 raw bytes
 *  the glue's running hash gave) is `sha_hex`; else the report's sentence. */
const char *orb_studio_dl_verdict(const orb_studio_dl_t *dl, const uint8_t digest[32],
                                  const char *sha_hex);

/* ---- the bodies (§3.1, §3.5, §3.6) -------------------------------------------------------- */

typedef struct { const char *slug; const char *version; bool held; } orb_studio_app_t;   /* BF8: held */
/* baked_s (SH §10): when the theme was baked, Unix seconds, 0 = unstated — the check-in's
 * holds go newest-first by it; the session and report bodies do not read it.
 * app (D54, plan §0.18): which app wears the theme — the card listing's own answer, NULL or ""
 * when unknown. It reaches the wire only for a site that accepted the key (holds' theme_app),
 * and only in the slug grammar; otherwise every theme item is today's bytes. */
typedef struct { const char *id; uint32_t serial; uint32_t baked_s; const char *app; } orb_studio_theme_t;

typedef struct {
    const char              *firmware;
    const orb_studio_app_t  *apps;   int n_apps;
    const orb_studio_theme_t *themes; int n_themes;
    /* D54 (plan §0.18): the site's last answer listed "themeApp" in its `accepts`, so every
     * theme item that knows its app carries "app":"<slug>". False = today's bytes exactly,
     * including the cut point. */
    bool                     theme_app;
    uint32_t                 free_kb;
    /* OM F1 (§3.1): the station's IPv4 (private only, else the `lan` key is left out) and
     * whether this orb fetches app and firmware beyond themes (the session body's `fetch`). */
    const char              *lan_ip;  /* NULL or "" = leave `lan` out; else written only if private */
    bool                     fetch;   /* write "fetch":["app","firmware"] (session body only)       */
    /* SH (orb-os-net sh-design §10): the check-in's face arm, one number per themes[i] - the
     * day's whole seconds on the glass, or -1 not measured. NULL = no arm, and the check-in is
     * v1.9.2's (top-level `themes`); set, the check-in carries `holds.themes` instead. The
     * session and report bodies never read it. */
    const int32_t           *face_s;
    /* Wake 2b (wake2b-design §2.1): the owner's "Reachable remotely" switch, as orb_reach_reachable()
     * answers it, passed in (this core reads no NVS): "reach":true / "reach":false after freeKb in the
     * session and check-in bodies. ORB_STUDIO_REACH_UNSAID (0, a zeroed struct) leaves it out.
     * The report body's holds never read it. */
    int8_t                   reach;
    /* Wake 2b: the reason of the last wake the orb obeyed since a check-in carried one, 1-32 of
     * a-z 0-9 - _: "wake":"<reason>" in the check-in body only. NULL, "" or a word outside the
     * grammar leaves it out. */
    const char              *wake;
} orb_studio_holds_t;

enum { ORB_STUDIO_REACH_UNSAID = 0, ORB_STUDIO_REACH_OFF, ORB_STUDIO_REACH_ON };
#define ORB_STUDIO_WAKE_MAX 32

/** {"firmware","apps","freeKb","reach"?,"ask"}: its length, or -1 when it does not fit cap. Apps whose
 *  slug or version break §3's grammar are left out, at most 32 go. */
int orb_studio_core_session_body(char *out, size_t cap, const orb_studio_holds_t *h, bool ask);

typedef struct {
    /* delivery: id NULL = absent */
    const char *dl_id;      bool dl_ok;   const char *dl_sentence;
    /* app: slug NULL = absent */
    const char *app_slug;   const char *app_version; bool app_ok; const char *app_sentence;
    /* work (OM F1, §3.1's report): id NULL = absent; sentence when !ok (cut to 120 bytes);
     * declined only with !ok (the knob said not now). */
    const char *work_id;    bool work_ok;  const char *work_sentence;  bool work_declined;
    /* step: has_step false = absent; n 0 = null (clears it) */
    bool        has_step;   int step_x;  int step_n;
    /* declined: has_declined false = absent */
    bool        has_declined;
    const char *declined_fw;                         /* NULL = no firmware declined         */
    const orb_studio_app_upd_t *declined_apps;  int n_declined;
    /* seed (B8): has_seed false = absent */
    bool        has_seed;   bool seed_ok; const char *seed_sentence;   /* a sentence rides ok too */
    /* holds: NULL = absent */
    const orb_studio_holds_t *holds;
    /* v1.9.8: the dial's pace (orb_sched_pace): pace_app NULL = absent. "pace":{"app","asks",
     * "runs"}, asks and runs 1..60. Sent only while the build says the site reads it
     * (CONFIG_ORB_STUDIO_REPORT_PACE): the site's report reader refuses a key it does not know. */
    const char *pace_app;   int pace_asks;  int pace_runs;
    /* BF7/BF8 (bf-v191 firmware §7.3): the delivery's worn, false = absent. worn_why is one
     * of ORB_STUDIO_WORN_WHYS when !worn; a word outside it leaves worn out of the body.
     * v1.92 ruling 5 (design §6) adds the eighth word: "store-only" rides with worn:false for a
     * studio send that went to the store and never to the glass, and the device never reports it
     * about itself - orb_studio_core_worn() answers a claim it can make, and a store-only send
     * makes none. */
    bool        has_worn;   bool worn;    const char *worn_why;
} orb_studio_report_t;

/** The report body: only the parts present, in §3.5's order; its length, or -1 when the
 *  parts asked for cannot be written. Themes are cut to what fits in cap (the site reads
 *  at most 4 KiB); a sentence is cut to 120 bytes with control and non-ASCII bytes
 *  replaced. */
int orb_studio_core_report_body(char *out, size_t cap, const orb_studio_report_t *r);

typedef struct {
    bool        on;                 /* the orb is linked (R1: usage data is the link's)        */
    uint32_t    uptime_s;
    uint32_t    resets;             /* since the last check-in, capped at 255               */
    const char *last_reset;         /* poweron panic brownout wdt sw other                  */
    uint32_t    heap_min_kb;        /* capped at 65535                                      */
} orb_studio_telemetry_t;

/** {"firmware","apps","freeKb","reach"?,"wake"?,"telemetry"}: telemetry false, or exactly §3.6's four fields.
 *  SH (sh-design §10): with h->face_s set and the card listed, `holds` takes the place of the
 *  top-level `themes` - {"themes":[{"id","serial","app"?,"faceS"?}]}, the held pairs verbatim, no id
 *  twice, newest bake first, at most 64, cut whole from the back to fit cap; `faceS` only for
 *  a measured number (0..86400), `app` only for a site that accepted it (h->theme_app) and a slug
 *  in the grammar (D54). A card that cannot be listed (n_themes -1) sends no `holds`. */
int orb_studio_core_checkin_body(char *out, size_t cap, const orb_studio_holds_t *h,
                                 const orb_studio_telemetry_t *t);

/* ---- BF7/BF8: was the delivery worn (docs/specs/bf-v191-bench-fixes-firmware.md §7.3, §8) ------ */

/* What orb_theme_service did with the app of the theme just stored (orb_theme_show_fate). */
enum {
    ORB_STUDIO_SHOW_NONE = 0,   /* no store chose a theme since the count was read              */
    ORB_STUDIO_SHOW_PENDING,    /* stored; the service has not acted yet                         */
    ORB_STUDIO_SHOW_ON_GLASS,   /* its app was on the glass already: it fills there             */
    ORB_STUDIO_SHOW_NO_APP,     /* point B: no installed APP row wears it                       */
    ORB_STUDIO_SHOW_REQUESTED,  /* the switch was asked of the router                            */
};
/* What the router did with that one watched switch (input_router_watch_fate). */
enum {
    ORB_STUDIO_ROUTE_NONE = 0,  /* not the app the router watches                                */
    ORB_STUDIO_ROUTE_PENDING,   /* asked, not applied yet                                        */
    ORB_STUDIO_ROUTE_SHOWN,     /* it is on the glass                                            */
    ORB_STUDIO_ROUTE_REFUSED,   /* point D: its activation was refused                           */
    ORB_STUDIO_ROUTE_GLASS_HELD,/* point C: a theme store held the glass                         */
    ORB_STUDIO_ROUTE_CARD_HELD, /* point E: asked under a question card, dropped                 */
    ORB_STUDIO_ROUTE_OVERTAKEN, /* point F: a later request took the single slot                 */
};

#define ORB_STUDIO_WORN_WAIT_MS 10000u  /* the report waits this long for the switch (§7.3)  */

/** The §7.3 verdict from the two fates: 1 worn, 0 not worn (*why its word), -1 not known yet
 *  (wait on). timed_out: the 10 s are up, so "not known" becomes timeout. app_held (BF8 §8.4):
 *  the app that wears it is held by the load rule, so any not-worn verdict is app-held. */
int orb_studio_core_worn(int show, int route, bool app_held, bool timed_out, const char **why);
/** True for one of the report's wornWhy words. */
bool orb_studio_core_worn_why_ok(const char *w);
/** §8.3 step 6, point B: why a stored theme has no app to show it — NULL when the row is an
 *  installed APP, else "missing", "not-installed" or "not-app" (the log line's row word). */
const char *orb_studio_core_show_row(bool found, bool installed, bool is_app);

/* ---- BF7: the glass says a design is arriving (§7.2) ------------------------------------------------ */

/** The site's name made safe for the glass: control characters, ESC/CSI sequences, bidi
 *  controls and zero-widths stripped; any other glyph the menu font lacks (all but printable
 *  ASCII, U+00B0 and U+2022) becomes '?'; blanks trimmed; cut to ORB_STUDIO_GLASS_GLYPHS glyphs
 *  on a rune boundary. Answers the glyphs kept; 0 (out "") means no name. out holds at least
 *  3 * 24 + 1 bytes for a full name; a smaller cap cuts sooner, never mid-rune. */
int orb_studio_core_glass_name(const char *in, char *out, size_t cap);

#define ORB_STUDIO_SEEN_MAX 8
typedef struct {
    char seen[ORB_STUDIO_SEEN_MAX][ORB_STUDIO_ID_MAX + 1];   /* the ids already announced (a ring) */
    int  next;
} orb_studio_arrive_t;

/** A work answer came: the card for its takeable deliveries not announced before, into card
 *  ("Arriving: Kid's watch", "A design is arriving", "Arriving: 3 designs"); the count of new
 *  ones (0: no card, card ""). Each id is announced once, however many polls list it. */
int orb_studio_core_arrivals(orb_studio_arrive_t *a, const orb_studio_work_t *w, char *card, size_t cap);

/** The pill while delivery x of n downloads: pct < 0 before the first byte. */
void orb_studio_core_pill(char *out, size_t cap, int x, int n, int pct);
/** got of want as a whole percentage, 0..100, never above 100. */
int orb_studio_core_pct(uint32_t got, uint32_t want);

/* ---- BF5: the cable's SEED verb (§5); TELEMETRY is gone (owner ruling R1: usage data is the link's) ---- */

/* BF5/BF13 (§5, §13): the seed order, kept in NVS so a chip reset does not lose it. linked: the
 * next boot with a lease makes one check-in at once and runs the seed its answer carries;
 * unlinked: the cable's SEED, fetched from origin's seed doors with no Authorization, the two
 * hashes from the cable binding the bytes. tries counts the boots that acted on it. */
enum { ORB_STUDIO_ORDER_NONE = 0, ORB_STUDIO_ORDER_LINKED, ORB_STUDIO_ORDER_UNLINKED };
#define ORB_STUDIO_ORDER_TRIES 3        /* boots that act on one order, at most               */
#define ORB_STUDIO_ORDER_REC_MAX 200    /* the NVS record's bytes, at most                    */
#define ORB_STUDIO_SEED_FW_HEADER "x-orb-firmware"   /* the key-less seed fetch names its firmware */
#define ORB_STUDIO_ORDER_KEY "seedord"  /* storage / orb.site: the record (the claim writes it too) */
typedef struct {
    int     kind;
    uint8_t tries;
    char    origin[ORB_STUDIO_MOVE_MAX + 1];           /* unlinked: O1's origin grammar       */
    char    sha_app[65], sha_theme[65];                /* unlinked: 64 lowercase hex          */
} orb_studio_order_t;

/** SEED's operand, "<hex-origin> <sha-app> <sha-theme>": NULL with *o an unlinked order (tries
 *  0, the hashes lowercased), else the SEED-NAK word ("bad-origin" for any line that breaks the
 *  grammar: non-hex, an origin past 63 bytes or outside O1's grammar, http: unless allow_http,
 *  a hash that is not 64 hex digits, a missing or a fourth field). */
const char *orb_studio_core_seed_line(const char *operand, bool allow_http, orb_studio_order_t *o);
/** The order's NVS record: its length, 0 when it does not fit or the order is not one. */
size_t orb_studio_core_order_write(const orb_studio_order_t *o, char *out, size_t cap);
/** A record read back: true only for one order_write could have written (an unlinked one's
 *  origin and hashes re-checked, allow_http as the build's). */
bool orb_studio_core_order_read(const char *rec, size_t n, bool allow_http, orb_studio_order_t *o);
/** This boot acts on the order: true with tries counted, false when ORB_STUDIO_ORDER_TRIES
 *  boots already did (the order is given up: erase it, say so on the glass). */
bool orb_studio_core_order_boot(orb_studio_order_t *o);
/* v1916: SEEDAPP lines stage the seed's other apps before SEED commits the order (the page sends
 * them first; firmware without the verb ignores them and takes SEED as before). */
typedef struct {
    int n;
    struct {
        char slug[ORB_STUDIO_SLUG_MAX + 1];
        char sha_app[65];
        int  n_themes;                                   /* 0..2 */
        char sha_theme[ORB_STUDIO_SEED_THEMES_MAX][65];
    } a[ORB_STUDIO_SEED_APPS_MAX];
} orb_studio_order_apps_t;
#define ORB_STUDIO_ORDER_APPS_KEY     "seedapps"   /* storage / orb.studio: beside seedord      */
#define ORB_STUDIO_ORDER_APPS_REC_MAX 640          /* the apps record's bytes, at most          */

/** An unlinked order as a seed: the clock (required) and its theme, sizes 0 (taken from each
 *  answer's Content-Length, orb_studio_dl_adopt), the hashes the cable's. v1916: x, when it holds
 *  the SEEDAPP lines the page sent first, brings the seed's other apps (NULL or x->n 0: the pair
 *  alone). The legacy fields say exactly what they said before. */
void orb_studio_core_order_seed(const orb_studio_order_t *o, const orb_studio_order_apps_t *x,
                                orb_studio_seed_t *s);

/** SEEDAPP's operand "<slug> <sha-app>[ <sha-theme>[ <sha-theme>]]": NULL with the app staged
 *  into *x (a slug already staged is replaced in place; hashes lowercased), else "bad-app"
 *  (a slug outside the three, a hash that is not 64 hex digits, a third theme, a missing or extra
 *  field, a double space, a NULL operand). x is left as it was on any refusal. */
const char *orb_studio_core_seedapp_line(const char *operand, orb_studio_order_apps_t *x);
/** The staged list against SEED's order: NULL when it fits, else "bad-app" (a staged clock whose
 *  app hash is not the order's sha_app, or whose first theme is not the order's sha_theme, or that
 *  has no theme; any two files of the list sharing a hash). */
const char *orb_studio_core_order_apps_check(const orb_studio_order_t *o, const orb_studio_order_apps_t *x);
/** The apps record "<slug>:<sha>[:<sha>[:<sha>]]" per app, joined by one space, in staged order:
 *  its length, 0 when x->n is 0, it does not fit cap, or any entry breaks the rules above. */
size_t orb_studio_core_order_apps_write(const orb_studio_order_apps_t *x, char *out, size_t cap);
/** A record read back (n bytes, not NUL-terminated, parsed in place: no copy of it on the stack):
 *  true only for one order_apps_write could have written. */
bool orb_studio_core_order_apps_read(const char *rec, size_t n, orb_studio_order_apps_t *x);

/* ---- v1.9.2 §5: the owed report (docs/specs/v192-fw-design.md §5) ---------------------------------
 * A delivery report the site never heard is kept in NVS and tried again, so the editor's `Queued`
 * chip comes off at the next dial instead of forever. One report at a time, plain length-prefixed
 * bytes in the owner record's shape (orb_owner_rec_write): written before the POST, cleared on the
 * site's ok, so a power loss between the two is a re-send - which §1.1 says the site takes
 * idempotently (its 404 means "this report is known" and clears the debt as a 204 does). */
#define ORB_STUDIO_RPT_SENTENCE_MAX 96     /* the journal's sentence: the record's budget (§5)     */
#define ORB_STUDIO_RPT_TRIES_MAX     3     /* posts in all; the third failure drops the report      */
#define ORB_STUDIO_RPT_REC_MAX     192     /* the NVS blob's ceiling: one page's comfort            */

typedef struct {
    char     dl_id[ORB_STUDIO_ID_MAX + 1];                     /* the delivery the site named  */
    uint8_t  outcome;                                          /* 0 = ok, 1 = fail             */
    char     sentence[ORB_STUDIO_RPT_SENTENCE_MAX + 1];        /* "" = none                      */
    uint16_t themes, apps;                                     /* holds counts at journal time   */
    uint8_t  tries;                                            /* posts made, the one in flight in */
} orb_studio_rpt_t;

/** The owed report as it goes into NVS: its length, 0 when it is not one (no id, an id off §3's
 *  grammar, an outcome neither ok nor fail, tries past the drop). A sentence over the cap is cut
 *  there, not refused: the outcome matters, the wording is for the editor. */
size_t orb_studio_core_rpt_rec_write(const orb_studio_rpt_t *r, uint8_t *out, size_t cap);
/** A record read back: true only for one rec_write could have written. A torn tail, an over-long
 *  id or sentence, a NUL inside either, an id off the grammar, an outcome outside 0/1, tries past
 *  the drop: false, and the caller deletes the record. Nothing is posted off a record that did
 *  not read: a wrong report to the site is worse than the stuck chip this whole section is about. */
bool orb_studio_core_rpt_rec_read(const uint8_t *b, size_t n, orb_studio_rpt_t *r);

enum { ORB_STUDIO_RPT_KEEP = 0, ORB_STUDIO_RPT_CLEAR, ORB_STUDIO_RPT_DROP };
/** What one answered attempt leaves owed, the record counted as it stands (the try is counted
 *  before the POST, so the record in flash always says how many attempts there have been): the
 *  site's ok (204, or 404 for a report it already has) is CLEAR; an attempt that did not land is
 *  DROP once the record has carried ORB_STUDIO_RPT_TRIES_MAX of them - erase it, and say so once -
 *  and KEEP while any of them is left. */
int orb_studio_core_rpt_after(const orb_studio_rpt_t *r, bool heard);

/* ---- the schedule and the words ----------------------------------------------------------------- */

/** The first check-in: boot + 1 h + rnd's 0-24 h (§9.1). */
int64_t orb_studio_core_checkin_first(int64_t boot_us, uint32_t rnd);
/** The next: now + 24 h +/- 30 min. */
int64_t orb_studio_core_checkin_next(int64_t now_us, uint32_t rnd);
/** Owner ruling 2026-12-02 (v1.9.16 bench round 2): a flip of "Reachable remotely" is told to
 *  the site by one check-in at once, not at the daily one. When that check-in runs: a flip with
 *  one already waiting joins it (`pending`, at `pending_at`); otherwise ORB_STUDIO_REACH_SETTLE_US
 *  from now, and never sooner than ORB_STUDIO_REACH_GAP_US after the last one (`last_us`, 0 for
 *  none), so flipping the switch over and over costs the site one check-in a minute. */
#define ORB_STUDIO_REACH_SETTLE_US (3LL * 1000000)
#define ORB_STUDIO_REACH_GAP_US    (60LL * 1000000)
int64_t orb_studio_core_reach_checkin_at(int64_t now_us, int64_t last_us, bool pending, int64_t pending_at);
/** v1.9.16c F3 (cross-stream contract 1, bench C3): a check-in the site answered 429 (or 503) is
 *  never dropped. The site allows one check-in per orb per 60 s (429, Retry-After = seconds left)
 *  and 48 a day. The wait before the next try, in ms: max(Retry-After, the backoff step), the step
 *  starting at ORB_STUDIO_CI_BUSY_MIN_MS and doubling to at most ORB_STUDIO_CI_BUSY_MAX_MS. *step_ms
 *  is the caller's state (0 = none yet) and moves on by one doubling; a check-in the site answers
 *  sets it back to 0. A Retry-After past ORB_STUDIO_CI_RA_MAX_S (garbage, or a day's cap) is held
 *  to that bound, so one bad header never parks the orb for longer than a day. */
#define ORB_STUDIO_CI_BUSY_MIN_MS 60000u
#define ORB_STUDIO_CI_BUSY_MAX_MS 1800000u
#define ORB_STUDIO_CI_RA_MAX_S    86400u
uint32_t orb_studio_core_checkin_busy_ms(uint32_t retry_after_s, uint32_t *step_ms);

/** The prompt's body (§9.5), ASCII, at most cap - 1: "weather v1.9.1, pomodoro v1.9.2.
 *  firmware v1.9.1 needs the cable (/setup). push: update now  turn: not now". */
void orb_studio_core_prompt(const orb_studio_updates_t *u, char *out, size_t cap);
#define ORB_STUDIO_PROMPT_MAX 160       /* the prompt's body: the confirm card's ORB_CONFIRM_BODY_MAX */
/* v1.9.10: the steps one "yes" to the prompt runs, the firmware counted as the last one (the
 * pill reads "update 1/3", "update 2/3", "firmware 3/3"). */
int  orb_studio_core_steps(int n_apps, bool fw_now);
/* v1.9.10 (bench v1.9.9 B2): a download (firmware or app) the site answered 429 or 503 is a busy
 * site, not a refusal. The wait before try tries_done + 1, in ms: the Retry-After (a default when
 * it named none) capped at ORB_STUDIO_DL_BUSY_CAP_S, + 0..20 % jitter within that cap. 0 = no
 * further try: not a busy answer, or ORB_STUDIO_DL_BUSY_TRIES tries already made. */
#define ORB_STUDIO_DL_BUSY_TRIES 4      /* tries in all, the first one included */
#define ORB_STUDIO_DL_BUSY_CAP_S 60u    /* the longest one wait                  */
uint32_t orb_studio_core_dl_busy_ms(bool transport_ok, int status, uint32_t retry_after_s,
                                    int tries_done, uint32_t rnd);

/* ---- OM F3 (§4): the glass's fetch-and-confirm words ------------------------------------------ */

/** The C copy of one orb.link.* fetch-and-confirm word (main/net/words.en.json, pinned both
 *  ways by tools/host_om_words_test.py); NULL for a key the table does not hold. */
const char *orb_studio_core_word(const char *key);
/** A copy of that word with up to three placeholders filled (a mark of NULL ends the pairs);
 *  cut to fit, always terminated. An unknown key leaves out empty. */
void orb_studio_core_word_fill(char *out, size_t cap, const char *key,
                               const char *m1, const char *v1, const char *m2, const char *v2,
                               const char *m3, const char *v3);
/** The check-in's notice (§9.6): "weather v1.9.1 available" (+ "and 2 more"), the
 *  firmware's line when only it is new, "" when nothing is. */
void orb_studio_core_notice(const orb_studio_updates_t *u, char *out, size_t cap);

/* ---- grammar ---------------------------------------------------------------------------------------- */

bool orb_studio_id_ok(const char *s);         /* [A-Za-z0-9_-]{1,64}                        */
bool orb_studio_slug_ok(const char *s);       /* [a-z0-9_-]{1,32}                           */
bool orb_studio_version_ok(const char *s);    /* v?<maj>.<min>.<patch>, at most 16 bytes     */
/** v1.9.5 (A5): an installed app's stamp as its container header carries it, the version plus
 *  the build tail orbsdk stamps (v1.9.0+6eda042, -dirty on a dirty tree): version_ok's grammar
 *  with an optional +<7 lower hex>[-dirty], at most ORB_STUDIO_STAMP_MAX bytes. It is what the
 *  holds' apps[] carry, and exactly the site's APP_VERSION_RE (orb-os-net src/lib/orb-delivery.ts)
 *  narrowed to 1-4 digit parts: the site refuses the WHOLE body over one app it cannot read. */
bool orb_studio_app_stamp_ok(const char *s);
bool orb_studio_theme_id_ok(const char *s);   /* [a-z0-9_-]{1,64}                           */

/** OM F1 (§3.1, F-D6): RFC1918 or link-local 169.254/16 in four decimal octets 0..255
 *  without leading zeros, nothing else. The same rule the site applies to `lan.ip`. */
bool orb_studio_core_private_ipv4(const char *s);
