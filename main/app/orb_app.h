#pragma once
/**
 * orb_app — the app registry (docs/app-platform-plan.md §1.4).
 *
 * One compile-time table replaces three hardcoded couplings: main.c's fixed
 * *_init() order, input_router.c's INPUT_SCREEN_* switches, and orb_net.c's
 * to=clock|menu|hue name test. The shell consults the table; nobody reaches
 * into an app by name any more.
 *
 * Every hook runs on the LVGL task. The router's 10 ms poll is the only
 * caller, and it is the one context allowed to touch widgets, so an app's
 * activate/resume/input need no locking of their own. service() is the
 * exception by design: it reaps the app's own worker jobs, so it must stay
 * safe to run while the app is suspended (C7). It may never repaint: a hidden
 * app committing rows is the cadence collapse the fps findings measured, and
 * the OS drops and logs those marks.
 *
 * Compiled-in entries only, for now. The .orbapp manifest reader, the `apps`
 * partition catalog, the failed state and the install path arrive in
 * P4; the fields they need (slug, art offset/size, entry point) are already
 * here so the ABI does not move underneath them, and the entries stay
 * enumerable so a slug resolves to a slot rather than an integer.
 */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "orb_svc.h"        /* orb_setting_desc_t, orb_cap_t — the broker's
                             * words, so the registry can carry the manifest
                             * policy the gate reads */

#ifdef __cplusplus
extern "C" {
#endif

struct _lv_obj_t;

typedef struct orb_app orb_app_t;

/** What an options row IS, for the shell's one level of nesting (ruling D12,
 *  2026-10-12; §1.4's frozen names). The app owns this answer — the shell owns
 *  what to do with it: which rows to draw, where the cursor may go, and whether
 *  a group is open.
 *
 *  Contiguous-section convention: an OPT_ITEM belongs to the nearest preceding
 *  OPT_GROUP, and GROUPs are top-level only — an ITEM may never sit inside an
 *  ITEM. A page whose shape breaks that renders the offending row as a plain
 *  OPT_ROW, because a row that is silently invisible is the "knob appears not to
 *  work" failure in list form. */
typedef enum {
    OPT_ROW = 0,    /* an ordinary row: press it, spin it */
    OPT_GROUP,      /* a header that opens or closes the ITEMS below it */
    OPT_ITEM        /* a row inside the nearest preceding OPT_GROUP */
} orb_opt_kind_t;

/** A row whose value the knob edits (docs/knob-edit-plan.md §1.1): its range, whether
 *  it wraps (an hour), the largest step a fast turn takes, and the value now. */
typedef struct {
    int32_t min, max, value;
    int32_t step_max;       /* 1 = never faster */
    bool    wrap;
} orb_opt_edit_t;

/** The hooks the shell calls, all on the LVGL task. A hook an app does not
 *  need is NULL and the shell skips it.
 *
 *  Two hooks here are not in §1.4's paper list — `init` and `screen` — and
 *  both exist only because these entries are compiled in. §1.4's `activate`
 *  doubles as the build step because a VM-tier app builds its widgets from the
 *  container it was handed; a compiled app's widgets are built by its own
 *  *_init() on the boot ladder, where main.c can order the clock's worker task
 *  before anything that needs it. `screen` is §1.4's activation returning its
 *  owning obj, spelled out for the tier that already has one. Both disappear
 *  from the OS's view when the app arrives on the card; neither may be used to
 *  decide anything about scheduling, arming or residency. */
typedef struct {
    /** Build this app's widgets. Called once, on the boot ladder, in table
     *  order, before the LVGL task exists. Returns the reason it cannot run;
     *  the shell logs it and leaves the entry disabled rather than booting
     *  into a half-built dial. */
    esp_err_t (*init)(orb_app_t *app);
    /** Prepare to be the visible app, before its screen is loaded: claim its
     *  secondary art bank, restore NVS-backed model into statics. Returns the
     *  reason it cannot, in which case the shell leaves the dial on whatever
     *  was showing. Must not rebuild widgets activate has built before — M1's
     *  second-switch-under-60-ms pass line depends on that. */
    esp_err_t (*activate)(orb_app_t *app);
    /** The app's LVGL screen, for lv_screen_load(). Compiled tier only. */
    struct _lv_obj_t *(*screen)(orb_app_t *app);
    /** Park the tick and release the secondary art bank, so the app stops
     *  costing flush work while it is off the glass. Widgets stay built. */
    void      (*suspend)(orb_app_t *app);
    /** Restart the tick plus a clean repaint, for a reveal that did not go
     *  through activate because the app never suspended (C7). */
    void      (*resume)(orb_app_t *app);
    /** Re-push the app's model into its widgets, after the screen load. LVGL
     *  invalidates on load, and the picker and the menu keep their values in
     *  module statics rather than in the widget tree, so without this a trip
     *  to the dial and back reverts the chosen color to the last frame. */
    void      (*show)(orb_app_t *app);
    /** One poll's worth of knob input, while this app owns the knob. */
    void      (*input)(orb_app_t *app, int32_t delta, bool pressed);
    /** True while the app owns the turn rather than the shell's carousel. */
    bool      (*armed)(const orb_app_t *app);
    void      (*set_armed)(orb_app_t *app, bool armed);
    /** Reap finished worker jobs. Runs even while suspended (C7). */
    void      (*service)(orb_app_t *app);

    /* Options, one face per app (B1/B2). The shell renders the page and owns
     * the list; the app answers the rows. Not wired until the opt_* hooks
     * render through the shell — the P2 line in §8 — so the clock's settings
     * tiles are still painted by its own view code today. */
    int          (*opt_count)(orb_app_t *app);
    const char *(*opt_label)(orb_app_t *app, int idx);
    const char *(*opt_value)(orb_app_t *app, int idx);
    void         (*opt_inc)(orb_app_t *app, int idx, int32_t steps);
    void         (*opt_sel)(orb_app_t *app, int idx);
    void         (*opt_arm)(orb_app_t *app, bool armed);
    /** What KIND of row this is, for the shell's one level of nesting (D12).
     *  NULL — the entire pre-D12 ABI, and every app that has not adopted
     *  sub-menus — means every row is OPT_ROW and the page is flat. */
    orb_opt_kind_t (*opt_kind)(orb_app_t *app, int idx);
    /** A long press arrived while this entry owned the knob. True means "I took
     *  it", and the router then does NOT home — ruling D12's one exception to
     *  C8, for closing an open option group without losing the page. NULL, the
     *  answer of every entry with nothing nested to collapse, takes nothing. */
    bool         (*opt_long)(orb_app_t *app);
    /** The shell's app list (plan §51): open it armed, the cursor on `from`'s row
     *  moved `step` rows. Only the shell answers; NULL everywhere else. */
    void         (*switcher)(orb_app_t *app, const orb_app_t *from, int step);
    /** The system pages (plan §54): the carousel's gear opens the shell's top page,
     *  armed. Only the shell answers; NULL everywhere else. */
    void         (*settings)(orb_app_t *app);
    /** The cursor landed on this entry's row idx (its own numbering, like
     *  opt_sel). The entry may start a job here — the same licence opt_sel has —
     *  and may not paint. NULL is the pre-preview ABI: an entry that never
     *  heard of previews answers no row and its page stays text-only. */
    void         (*opt_focus)(orb_app_t *app, int idx);
    /** The plane to draw over the list for row idx, as a reaped answer only:
     *  the same rule opt_label and opt_value live under — a read of state the
     *  entry already has, never the card. Answers NULL (no plane: text-only
     *  rows), or the plane with its drawn extent and a stamp that bumps with
     *  every new answer. The buffer belongs to the entry; the shell blits it
     *  and never frees it. NULL, the whole pre-preview ABI, is no plane on
     *  every row. */
    const void *(*opt_preview)(orb_app_t *app, int idx, uint16_t *w,
                               uint16_t *h, uint32_t *stamp);
    /** §58: a row that is a sentence, not an action ("More on Orb Manager"): non-NULL
     *  and the shell shows it in a box over the list instead of calling opt_sel. */
    const char  *(*opt_note)(orb_app_t *app, int idx);
    /** docs/knob-edit-plan.md: a row the knob edits. opt_edit answers true and the
     *  range for such a row (a press then enters the shell's edit mode instead of
     *  opt_sel); opt_fmt renders a value the edit has not saved yet, as opt_value
     *  would; opt_set saves it. NULL, the ABI before them, is a press-only page. */
    bool         (*opt_edit)(orb_app_t *app, int idx, orb_opt_edit_t *e);
    const char *(*opt_fmt)(orb_app_t *app, int idx, int32_t v);
    void         (*opt_set)(orb_app_t *app, int idx, int32_t v);
    /** radar-plan §2.10: clicks turned with the knob held down (a press-and-turn),
     *  signed like input's delta. Answers true when the entry took them; false or
     *  NULL, and the router hands them over as ordinary turns instead. */
    bool         (*push)(orb_app_t *app, int32_t delta);
} orb_app_iface_t;

/** How a table entry participates in the knob's carousel. */
typedef enum {
    ORB_APP_KIND_APP = 0,   /* a registered app: clock, color_picker, ... */
    ORB_APP_KIND_SHELL      /* OS chrome (the options page). Walks in the
                             * carousel, is not an app, cannot be uninstalled,
                             * and owns no art. */
} orb_app_kind_t;

struct orb_app {
    const char         *slug;      /* wire identity: ?to=<slug>, NVS key, dir name */
    const char         *alias;     /* one older name still accepted on the wire,
                                    * or NULL. "hue" is the color picker's: the
                                    * bench scripts and the PWA pages were written
                                    * against it, and a registry that breaks them
                                    * for a tidier spelling has cost more than it
                                    * saved. Matched only after the exact slug. */
    const char         *title;     /* what a page header shows */
    orb_app_kind_t      kind;
    bool                is_home;   /* C8: the long-press returns here */

    /* D1/C6: the compiled-in behaviour module that interprets this app. Zero
     * (ORB_BEHAVIOUR_NONE) means the entry carries its iface directly — every
     * compiled-in app, and every card app whose declared kind the firmware does
     * not know. A card row's kind comes from the slot header (orbapp_hdr_t);
     * when it names a registered module, card_fill() attaches that module's
     * iface and the app becomes walkable. An unknown kind is a ledger-only row
     * with no screen, never a corrupt dial — the theme_schema.py:23 rule. */
    uint32_t            behaviour_kind;

    /* Art coordinates inside the `assets` partition — the COMPILED tier's
     * mechanism (the banked clock overflow). D21 (§0.9) voided the card claim:
     * both zero means the app is vector-only and claims no bank, and every
     * card row lands that way at install and at boot resolve — the reader
     * refuses a container that ships art before an installer ever sees it.
     * A non-zero size on a compiled row is claimed through art_bank_map_extra()
     * at activate and released through art_bank_unmap_extra() at suspend. */
    uint32_t            art_offset;
    uint32_t            art_bytes;
    int                 art_slot;  /* the secondary slot claimed; -1 = none */

    /* P4a: the apps-partition slot this card row was resolved from (0..7), or
     * -1 for a compiled-in entry. It is the row's STABLE identity: the registry
     * index of a card entry is ORB_APP_BASE + flash_slot by construction, so
     * uninstalling one app never renumbers another's grant, fault or settings
     * words (the migration a rank-keyed table would need on every removal).
     * boot_resolve assigns it from the flash scan; the install ladder from the
     * verdict. card_fill places the entry at exactly this index. */
    int                 flash_slot;

    /* Frozen manifest policy (plan §4.1), read by the broker's gate. P4's
     * manifest reader fills these for card apps; the boot ladder fills the
     * compiled-in pair. period_ms is the app's FASTEST beat — svc's set_beat
     * may only slow from it or stop (D16), and 0 means the app declared no
     * tick at all and gets none at runtime. settings/n_settings are the only
     * NVS keys the app may touch: an undeclared key is below-grant, so the
     * config entries resolve every id here before any handle opens (§4.2). */
    /* caps is the owner-cap set the app DECLARES (ruling D19, 2026-10-13;
     * §4.2): declare-at-install is the grant, and it is also the ceiling.
     * The owner may revoke any of these from the dial; nothing may ever make
     * a cap effective that is not in here — not the installer, not NVS, not a
     * reflash. Free caps (time/config/ui/art) do not belong in the mask:
     * §4.2 grants them unconditionally, and storing them would invite a
     * revocation the OS does not implement. Read by the broker's gate at use
     * time, so a stale NVS word from an older declaration can only ever
     * under-grant, never over-grant. */
    uint32_t                  caps;
    uint32_t                  period_ms;
    const orb_setting_desc_t *settings;
    int                       n_settings;
    /* §57: the settings schema region (the JSON the hub reads, verbatim) and its
     * parse (the rows the dial's options page draws). NULL for a compiled entry,
     * which draws its own page; a card row's registry entry owns both. */
    const char               *schema;
    uint32_t                  schema_len;
    const struct orb_setui   *ui;

    /** D37: the container's identity tuple — the five words that say WHICH BUILD this
     *  row's bytes are, as opposed to which app it is. The install ladder and the boot
     *  resolve both copy them straight out of the slot header, so a row carries what its
     *  own flash says and nothing a caller asserted.
     *
     *  They exist because a hub holding a first-party container needs one answer it
     *  cannot get from a slug: is the app on this dial the same build as the file on my
     *  disk? geom_crc/code pair/serial is the tuple orb_app_upload dedupes uploads on
     *  (orb_app_install.c's duplicate policy), and editor_crc is now the sixth member of
     *  that tuple rather than a seventh field here. D37 put an authoring payload in the
     *  container that the dial never installs, so an app whose ONLY change is its editor
     *  was a byte-identical app to the old tuple: the upload was accepted quietly, the
     *  card kept the old region, and the owner was told nothing. Both ends count it now.
     *
     *  A compiled row's five words are zero: it was never a container. The listing omits
     *  the field there rather than printing a zero an operator would read as "no editor".
     *  Twenty bytes a row, in PSRAM for card rows, and it buys the one comparison that
     *  turns "installed" into "up to date". */
    uint32_t            geom_crc;
    uint32_t            code_crc;
    uint32_t            code_size;
    uint32_t            serial;
    uint32_t            editor_crc;
    /** S6 (§4.1): the container's own release stamp, read from the same slot header
     *  as the six words above, and "" for a container that names no release.
     *
     *  It is the tuple's seventh word, and the only one with an order. The six above
     *  answer "is this the same bytes?"; this answers "which release is it?" in the
     *  words an operator reads, and it joins the upload comparison so a re-release
     *  cannot be called unchanged. The hub's Apps face prints both numbers: "clock on
     *  the orb v1.2.0, hub copy v1.3.0".
     *
     *  A compiled row's is "" — it was never a container. The listing omits the key
     *  there, exactly as it omits the tuple, so an operator never reads an empty
     *  version as "v0". */
    const char         *version;

    /* K1-3: what the install-time signature check recorded, and the role of the
     * key that signed it. The seal in the slot's header sector is the record;
     * these are its shadow on the row, so the listing can say what the boot's
     * load rule read. sig_role is the seal's own word (1 release, 2 app) and
     * means nothing on a row that is not signed. */
    enum { ORB_APP_SIG_BUILTIN = 0,   /* a compiled row: never a container, no seal */
           ORB_APP_SIG_SIGNED  = 1,
           ORB_APP_SIG_DEV     = 2,   /* unsigned, installed under developer mode */
           ORB_APP_SIG_LEGACY  = 3,   /* predates seals, allowed by the first boot's capture */
           ORB_APP_SIG_HELD    = 4    /* a seal the boot did not allow to run; see reason */
    }                       sig_state;
    uint8_t                 sig_role;
    bool                    sig_replaceable;   /* BF8: HELD for a reason that makes it not the owner's
                                                  (orb_seal_held_replaceable): seeds replace it */
    /* M1f (m1f-licence-design.md §2.4, §2.5): the seal is OSEAL2, a paid app, and for a row held
     * for its licence the rule that held it (orb_lic_rule_t; 0 = not held for a licence). */
    bool                    paid;
    uint8_t                 held_lic;

    const orb_app_iface_t *iface;

    /* Runtime state, written on the LVGL task only. P4 moves failed
     * into NVS beside the catalog; they live here now so the shell's read is
     * the same field either way. */
    bool                installed;
    bool                active;
    uint8_t             fault_count;   /* C2: two consecutive faults mark failed */
    bool                failed;
    /** True once this row's behaviour module has been built this boot. The
     *  boot gather sets it for every row it passes; orb_app_activate() builds
     *  a row it finds without it — the only task that may, and the case D35
     *  created: a card row installed after the gather has had no init yet. */
    bool                init_done;
};

#define ORB_APP_CAP 8   /* B5: cap 8 installed, hard, no repartition */

/* Card-app storage caps — the manifest's field widths restated here so the
 * registry's card table compiles WITHOUT main/app/orb_app_manifest.h (the
 * registry's host sentinel, tools/host_app_registry_test.py, lifts this whole
 * file and recompiles it against orb_app.h and the view headers alone — it
 * does not have the manifest reader in scope). tools/host_orbapp_install_test.py
 * pins that each number here equals its orb_app_manifest.h twin; a change that
 * moves one and not the other fails there, not on the dial. */
#define ORB_APP_SLUG_MAX     24   /* == ORBAPP_SLUG_MAX   */
#define ORB_APP_TITLE_MAX    32   /* == ORBAPP_TITLE_MAX  */
/* S6's twin. The word lives in the header's CRC span on the card and in this
 * table's own storage at runtime; 32 matches the theme's version field width
 * for the reason the header gives (§4.1) rather than the slug's 24. */
#define ORB_APP_VERSION_MAX  32   /* == ORBAPP_VERSION_MAX */
#define ORB_APP_SETTINGS_MAX 18   /* == ORBAPP_SETTINGS_MAX */

/** The first card-app registry index — the base every card row sits on.
 *  D35 left ONE compiled row (the shell, index 0), but this stays 3: indices 1
 *  and 2 are the retired keys of the entries the clock and the picker held as
 *  compiled rows, and the C6 rule says a key is never reused, so the ledger
 *  span keeps its shape and no successor can inherit a stranger's words. */
#define ORB_APP_BASE 3

/** The registry's card table (plan P4). Installed .orbapp apps live here, beside
 *  the one compiled shell row rather than inside it, so orb_app_count()/at()/
 *  neighbour()/service_all() walk the compiled tier first and the qualified card
 *  rows after (a card app's iface comes from the behaviour module its header
 *  names — D1/C6, and since D35 that includes the shipped clock and picker),
 *  while the ledger — orb_app_rows()/
 *  row()/find_slug()/index_of() and therefore the broker's grant words — sees
 *  both. On a build with nothing installed the card table is empty and every
 *  compiled-tier count is exactly what it was before P4. Boot-resolve (main.c)
 *  and orb_app_install() are the only writers; both run off the LVGL task.
 *
 *  row is copied in by value; its slug/title/settings are re-pointed at THIS
 *  table's own stable storage before it is stored, so the caller's buffers may
 *  be a stack temporary. Returns the row's registry index (>= ORB_APP_BASE), or
 *  -1 when the table is full and the slug is new (B5). An existing slug is
 *  updated in place, keeping its index — so a re-install does not move the
 *  broker's grant word. */
int orb_app_card_upsert(const orb_app_t *row);

/* P4a uninstall. It refuses compiled-in entries; the erase exists for card apps.
 * Context: like card_upsert, it runs on the worker or the boot ladder — it only
 * writes scalars, never widgets. */
/** Free a card row's table entry. False means refused or absent: an unknown
 *  slug, or the row is on the glass (current or active) — the walkable set may
 *  not lose the entry the knob is holding. NVS cleanup is the caller's, which
 *  is why uninstall forgets the row's words BEFORE removing it: an erased
 *  slot plus stale owner state is the dirty-slot case the install wipes. */
bool orb_app_card_remove(const char *slug);
/** True for a row that lives in the card table (P4a keying check for the
 *  broker's per-slot words; compiled and shell rows are never uninstallable). */
bool orb_app_is_card(const orb_app_t *app);

/* ---- the service tier (D36) ----------------------------------------------
 *
 * A handful of OS features have settings and no face: USB Files is the first.
 * They belong in this registry rather than in a table of their own inside the
 * menu view, because "what rows exist on the glass" already has one owner — and
 * a second one is the bug where the menu and the knob disagree about what is
 * installed. They are NOT card rows: a card row's index is its NVS key for
 * grants, faults and settings (P4a), and an OS feature with no capability
 * demand and no uninstall must not file words under a retired app's key. So they
 * live outside the ledger span, at indices >= ORB_APP_MENU_BASE.
 */
#define ORB_APP_MENU_BASE (ORB_APP_BASE + ORB_APP_CAP)

/** How many service rows the menu lists, in table order, after the apps. */
size_t orb_app_menu_count(void);
const orb_app_t *orb_app_menu_at(size_t i);
/** True for a service row: not in the carousel, not togglable, not
 *  uninstallable, and its press belongs to its own module. */
bool orb_app_is_menu_only(const orb_app_t *app);

/** True when a card row already holds `slug`. The install gate asks before it
 *  decides whether this is a new install (B5 counts it) or a re-use (it does
 *  not). Scans the card table only; the compiled tier's slugs never collide. */
bool orb_app_card_has(const char *slug);
/** BF8 (bf-v191 firmware §8.4): a card row named slug that the load rule holds for a reason
 *  that makes it not the owner's app (orb_seal_held_replaceable): absent for every seed and
 *  shelf rule, and the signed copy replaces it. */
bool orb_app_card_held(const char *slug);
/** v1916 (app-platform-plan §72): the release stamp a CARD row carries, or NULL when the slug is
 *  no card row ("" is a real row that names no release). `orb_app_find_slug` resolves the compiled
 *  tier first, so for a slug the firmware also builds in — the clock — it cannot answer this
 *  question about the card; the seed's planner asks the card directly, here. */
const char *orb_app_card_version(const char *slug);

/** How many installed card apps there are — the B5 tally the installer reads
 *  before it spends an erase on a ninth. */
int orb_app_card_count(void);

/** Boot-resolve's reset: clear the card table so the boot ladder can rebuild it
 *  from the apps-partition slots without a stale row from a prior boot surviving
 *  a partition that changed underneath it. Only main.c calls it, once. */
void orb_app_card_reset(void);

/** §63: build a card row that ARRIVED while the dial was running, so it joins the
 *  carousel and can be shown without a reboot. LVGL task only — it constructs
 *  widgets, and the caller has already made any engine state resident. Runs the
 *  behaviour module's init exactly once: ESP_OK when the row stands (it may already
 *  have stood), and the row is marked failed on a refused init exactly as the boot
 *  loop marks it. The installer's landing rung is the only caller. */
esp_err_t orb_app_card_land(orb_app_t *app);

/* ---- the behaviour-module registry (D1 / C6) ------------------------------
 *
 * A `.orbapp` carries data, never code (D2). Its `behaviour_kind` word is an
 * opaque index into this compiled-in table; the module it names is the OS code
 * that interprets that data — builds the widgets, drives the tick, answers the
 * knob. Ruling D15 (2026-10-12) shipped the OS registering NONE, so the word sat
 * reserved at zero; naming the first kind is D15's own "first real use reopens
 * it" clause, exercised here by the HSB picker. The IDs are append-only (C6):
 * never renumbered, never reused, so an installed app keeps pointing at the same
 * module across every firmware build. */
enum {
    ORB_BEHAVIOUR_NONE         = 0,  /* reserved: not a module, entry keeps its own iface */
    ORB_BEHAVIOUR_COLOR_PICKER = 1,  /* RETIRED §43: the HSB editor is a wasm app;
                                      * no module registers 1, and it is never reused */
    ORB_BEHAVIOUR_WASM         = 2,  /* the wasm3 code tier (P7/D20): one generic
                                      * iface, N instances, over orb_svc_t        */
    ORB_BEHAVIOUR_CLOCK        = 3,  /* RETIRED §43 (the clock is a wasm app over the
                                      * dial stage). Was: the dial face (D35, §35): the factory clock
                                      * is a card row over this module exactly like
                                      * the picker over kind 1 — the id was claimed
                                      * by the P9 ruling, so it is never reused     */
    ORB_BEHAVIOUR_FLIGHTS      = 4,  /* RETIRED §43 (a wasm app over orb_app_net).
                                      * Was: the flight tracker (docs/flight-tracker-
                                      * design.md): canvas-drawn, over the OS's
                                      * orb_flights feed, `net` declared            */
};

/** The iface the compiled-in module behind `behaviour_kind` builds with, or NULL
 *  when nothing is registered under that id. A card app is walkable only when
 *  this answers non-NULL: an unregistered kind is the
 *  validated-not-drawn discipline's bad row — it stays in the ledger, unreachable
 *  by the knob, exactly as theme_schema.py:23 treats an unknown vocabulary kind. */
const orb_app_iface_t *orb_app_behaviour_iface(uint32_t behaviour_kind);

/** True when a compiled-in module is registered under this id. The status
 *  endpoint and the APPS page read it to show WHY a card app cannot open: an
 *  installed app declaring a kind this firmware build does not know is refused at
 *  install with that reason on the row (shown-with-reason), rather than silently
 *  booting as a blank screen. */
bool orb_app_behaviour_known(uint32_t behaviour_kind);

/** Build every installed app in table order. Call after display_init and before
 *  input_router_init: the clock must exist before the router loads it. */
esp_err_t orb_app_init_all(void);

/** Table access. Index order IS the knob's carousel order. */
size_t            orb_app_count(void);
/** The idx-th WALKABLE row, DENSE: installed, not failed, iface registered — the
 *  same set orb_app_count() counted, card rows included. A rank past the set is
 *  NULL. Never pair this with a positional key: that lookup is orb_app_row(). */
const orb_app_t  *orb_app_at(size_t idx);
/** Raw table access for the owner's ledger: rows includes disabled and failed
 *  entries — the ones orb_app_at() hides from the carousel and the ones the
 *  status endpoint and the P4 APPS page exist to show. */
size_t            orb_app_rows(void);
const orb_app_t  *orb_app_row(size_t i);
/** Slug lookup for the shell and for GET /api/v1/screen. NULL means no such
 *  app, and the caller refuses with a named reason rather than guessing a
 *  slot. Matches the exact slug and any registered alias, never a
 *  caller-supplied integer. */
const orb_app_t  *orb_app_find_slug(const char *slug);
/** The C8 homing screen: the entry flagged is_home (the clock), never an index
 *  a caller can get wrong. */
const orb_app_t  *orb_app_home(void);

/** Whether the app is failed now: refused at boot (no hooks, a refused init, C2's strikes
 *  counted before it), or struck twice by C2 since (the broker refuses to show it from
 *  then on, though `failed` was set only at boot). The home entry is exempt, as it is at
 *  boot. What /api/v1/status and /api/v1/apps report (owner, 2026-11-07, §34.3). */
bool orb_app_failed_live(const orb_app_t *a);
/** The entry on the glass; NULL before the first activate. */
const orb_app_t  *orb_app_current(void);
/* The carousel covers (on) or uncovers (off) the app on the glass: suspended under it as at a
 * switch, resumed if the carousel lands back on it. LVGL task. */
void orb_app_cover(bool on);
/* The app carousel covers this app now (owner, 2026-11-21: that is not leaving it, so it keeps
 * its kept bodies and its ready map views). LVGL task. */
bool orb_app_covered(const orb_app_t *app);
/** Index of an entry, for the carousel's wraparound; -1 if not in the table. */
int               orb_app_index_of(const orb_app_t *app);

/** The one way to change what the glass shows: suspends the outgoing entry,
 *  activates the incoming one, loads its screen. Call on the LVGL task only —
 *  lv_screen_load() may not be called elsewhere. */
esp_err_t orb_app_activate(const orb_app_t *app);

/** Arm/disarm an entry; the shell's long-press disarms everything first. */
void orb_app_set_armed(const orb_app_t *app, bool armed);
/** Arm the entry on the glass. False means it has no armed view at all — the
 *  dial's case — and the router stays silent instead of logging an arming that
 *  did not happen. */
bool orb_app_arm_current(void);
/** Disarm every walkable entry at once, so nothing can be left armed
 *  off-screen and steal the next turn from the view that is showing. */
void orb_app_disarm_all(void);
/** The carousel's next stop from `from` in direction `step` (+1/-1), skipping
 *  anything unwalkable and wrapping. NULL when nothing can be shown. `from`
 *  NULL means the first walkable entry, which is the dial. */
const orb_app_t *orb_app_neighbour(const orb_app_t *from, int step);
/** True while the entry on the glass owns the turn. */
bool orb_app_current_armed(void);
/** Deliver one poll's worth of knob events to the entry on the glass. */
void orb_app_input(int32_t delta, bool pressed);
/** A press-and-turn to the entry on the glass. False: it takes none (radar-plan §2.10). */
bool orb_app_push(int32_t delta);
/** A press-and-turn has ended (the knob let go): the entry on the glass hears orb_push(0). */
void orb_app_push_end(void);
/** Reap every app's worker jobs, active or not (C7). Call every poll. */
void orb_app_service_all(void);

/* ---- options, one face per app (B1/B2) ------------------------------------
 *
 * The shell renders the page and owns the list; the app answers the rows. This
 * is the only way any of those hooks may be called: the shell goes through
 * these, so a NULL hook is a skipped row rather than a crash, and no caller
 * outside the registry ever reads iface->opt_* itself.
 *
 * The row model is deliberately small. The cursor, the clamp, the window of
 * visible rows, the highlight and the hint all belong to the shell — they are
 * the same on every page, and an app that decided them would drift from the
 * one place the knob's feel is set. What belongs to the app is only what each
 * row says and what acting on it does.
 *
 * Every call runs on the LVGL task, from the router's poll. An answer must
 * therefore be a read of state the app already has: opt_label() and opt_value()
 * may not touch the card, the network or NVS, because the same callback is the
 * dial's animation. Anything that has to block goes through orb_jobs_post() and
 * lands in the app's own copy, which its service() hook reaps. */

/** How many rows this entry offers. 0 when it declares none, which is what
 *  keeps an app out of the shell's top level without a second flag. */
int orb_app_opt_count(const orb_app_t *app);
/** The row's name, and its value rendered after it. Both must outlive the
 *  call: they are handed to a label, not copied. */
const char *orb_app_opt_label(const orb_app_t *app, int idx);
const char *orb_app_opt_value(const orb_app_t *app, int idx);
/** What the row at idx IS (D12). A NULL hook answers OPT_ROW for every row, which
 *  is what keeps every pre-D12 answer — including color_picker's, which declares
 *  no options at all — the flat page it always was. An answer that is not one of
 *  the three kinds is OPT_ROW too: an app that returns garbage gets a plain row,
 *  not a page that hides rows the owner cannot reach. */
orb_opt_kind_t orb_app_opt_kind(const orb_app_t *app, int idx);
/** docs/knob-edit-plan.md: whether row idx is knob-edited (and its range), a value
 *  rendered as the row would show it, and the save. A NULL hook: not edited, "", none. */
bool orb_app_opt_edit(const orb_app_t *app, int idx, orb_opt_edit_t *e);
const char *orb_app_opt_fmt(const orb_app_t *app, int idx, int32_t v);
void orb_app_opt_set(const orb_app_t *app, int idx, int32_t v);
/** Rotate `steps` detents on row idx, and press it. */
void orb_app_opt_inc(const orb_app_t *app, int idx, int32_t steps);
void orb_app_opt_sel(const orb_app_t *app, int idx);
/** §58: the sentence a press on row idx shows instead of acting, or NULL. */
const char *orb_app_opt_note(const orb_app_t *app, int idx);
/** Gate the knob like a screen: armed means the app is being edited, not just
 *  displayed. The shell calls it on entry and on leave, including on the long
 *  press that goes home, so nothing can be left armed off-screen. */
void orb_app_opt_arm(const orb_app_t *app, bool armed);
/** Offer a long press to the entry that owns the knob, before the router spends
 *  it on going home (C8). True means the entry took it — D12: an open option
 *  group closed and the page stayed up — and the router must not home. Called on
 *  the LVGL task, from the router's poll, so like every other answer here it may
 *  not block. */
bool orb_app_opt_long(const orb_app_t *app);
/** Put the home entry's app list up (plan §51), the cursor on `from` moved `step`
 *  rows. The router has already switched to the home entry. False when the home
 *  entry has no list. */
bool orb_app_open_switcher(const orb_app_t *from, int step);
/** Put the home entry's system pages up (plan §54, the carousel's gear). The router
 *  has already switched to the home entry. False when the home entry has none. */
bool orb_app_open_settings(void);
/** §67.9: put the shell on its Phone page (the settings page's QR). */
bool orb_app_open_phone(void);
/** BF37 (v192 §7): the carousel's Link card while unlinked: the LINK TO ACCOUNT page. */
bool orb_app_open_link(void);
/** The cursor landed on row idx (app's own numbering). A NULL opt_focus hook is
 *  the pre-preview ABI: the shell moves its highlight and the app never hears.
 *  The hook runs on the LVGL task from the painter; like every answer here it
 *  may not block, but — like opt_sel — it may start a job. */
void orb_app_opt_focus(const orb_app_t *app, int idx);
/** The plane to draw over the list at row idx, or NULL. A NULL hook, an
 *  out-of-range row, and an app with nothing reaped all answer NULL, which is
 *  the text-only page every pre-preview entry already draws. The plane is
 *  owned by the app: the shell blits it and never frees it. */
const void *orb_app_opt_preview(const orb_app_t *app, int idx, uint16_t *w,
                                uint16_t *h, uint32_t *stamp);

/**
 * D38: the USB share window's claim on the knob, asked once per router poll
 * before anything else is. True means the window spent the event: the shell's
 * share card owns the glass for the window's whole life, a press or a hold
 * anywhere stops the share, and turns are swallowed with it. False when no
 * window is open. The current screen is NOT asked — under a frozen panel the
 * screen the freeze caught cannot answer anything the owner can see.
 */
bool orb_app_share_gate(bool press);
/**
 * K1-2: the knob confirm card's claim on the dial, asked once per router poll
 * right after the share gate, with the PHYSICAL knob values. The registry is
 * asked rather than the view named (C6), and the answer is the view's, installed
 * at its own init by orb_app_install_confirm_gate below: while an ask is pending
 * the card owns the glass, a press allows, a turn or a long press cancels, and
 * every event is spent. False while no card has been installed, and on every
 * poll that holds no ask.
 */
bool orb_app_confirm_gate(int32_t delta, bool press, bool lpress);
/** K1-2: the menu screen installs its card's answer at menu_view_init. */
void orb_app_install_confirm_gate(bool (*gate)(int32_t, bool, bool));
/** True while this entry has anything to show on the options page. */
bool orb_app_has_options(const orb_app_t *app);

#ifdef __cplusplus
}
#endif
