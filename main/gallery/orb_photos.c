// orb_photos.c — gal2-3: two-plane photo viewer for the orb app glass.
// See orb_photos.h for the contract; docs/specs/gal2-design.md §5 is the design.
//
// Layout: one instance per app slot in a static PSRAM table. Each instance
// owns a front/back plane pair (orb_glass_alloc of 466*466*2 zeroed, two-or-
// zero) plus a static lv_image_dsc_t per plane; the viewer image's src is
// always the dsc of the FRONT plane — the card shown. When a pull lands
// (orb_photos_service() polls the gal2-2 seam), the roles exchange and the
// image repoints, so a swap is never a copy. Pixels cross only via the seam's
// polled answers — this module never opens the card file, and the service
// path performs no card call of any kind (it polls its own slot's entry).
#ifdef ESP_PLATFORM
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"             /* the settle's clock (gal6 §3): uptime, not the 1 kHz tick */
#else
#include <stdint.h>
#include <stdlib.h>               /* the host build only: NO_GAL_TRANS, the bench escape hatch */
// host build (tools/host_photos_test.py): the lock shims to a no-op so the
// table discipline compiles verbatim; single-threaded there anyway.
typedef void *SemaphoreHandle_t;
typedef struct { int opaque; } StaticSemaphore_t;
#define pdTRUE 1
#define portMAX_DELAY 0xffffffff
static SemaphoreHandle_t xSemaphoreCreateMutexStatic(StaticSemaphore_t *b) { (void)b; static int d; return &d; }
static int xSemaphoreTake(SemaphoreHandle_t h, int t) { (void)h; (void)t; return pdTRUE; }
static void xSemaphoreGive(SemaphoreHandle_t h) { (void)h; }
#endif
#include <math.h>                 /* gal8: the alpha plane's round rim */
#include <stdio.h>
#include <string.h>
#include "lvgl.h"                 /* the plane type and the viewer image (host: the suite's shim) */
#include "orb_photos.h"
#include "orb_photo.h"            /* gal2-2 plane seam + catalog state codes */
#include "orb_photo_fmt.h"        /* orb_photo_row_t for the FAIL log snapshot */
#include "../gfx/orb_glass.h"
#include "../app/orb_app_wasm.h"
#include "../app/orb_ui.h"
#include "../sd/orb_sd.h"

#ifndef EXT_RAM_BSS_ATTR
#define EXT_RAM_BSS_ATTR
#endif

static const char *TAG = "PHOTOS";

/* Fixed nudge clamp (design §13.2): each axis stays within [-2, 2] px. */
#define NUDGE_MAX 2

typedef struct {
    // plane pair: exactly both or neither (two-or-zero alloc discipline)
    lv_color_t *plane[2];       /* roles: plane[front] on screen, plane[back] pull target */
    lv_image_dsc_t dsc[2];      /* static, service-owned descriptors (LVGL keeps
                                  the pointer between frames: never a stack dsc) */
    lv_image_dsc_t dsca[2];     /* the same planes with their alpha (RGB565A8): the zoom's
                                  incoming photo, drawn smaller than the glass */
    int front, back;            /* role indices into plane[]; -1 with no pair */
    bool seen;                  /* first touch initialised the -1 sentinels */
    // card identity
    int32_t shown_idx;          /* card on the front plane, -1 = none shown */
    int32_t pull_idx;           /* card in flight, -1 = nothing in flight */
    bool quick;                 /* the pull in flight is a quick look (gal6 §3) */
    bool soft;                  /* the card on the front plane is a quick look, not yet sharp */
    int32_t settle_idx;         /* the glance owed its sharp read, -1 = nothing owed */
    uint64_t settle_us;         /* uptime at which that sharp read is posted; 0 = the quick
                                   look has not landed yet, so the settle has not started */
    bool orphan;                /* glass lost while held: freed at the next FREE */
    bool refused;               /* last show() hit NOROOM; the next one clears it */
    char name[56];              /* row snapshot at request, for the FAIL log */
    char key[13];               /* cardKey of that row */
    char shown_key[13];         /* cardKey of the card on the front plane: an index names a
                                   photo only inside one album and one index generation, so
                                   "already up" is the index AND this (Gold, 2026-11-20: a
                                   switch to an album whose photo 0 met the old album's photo 0
                                   kept the old photo up for a whole interval) */
    // glass presentation
    lv_obj_t *img;              /* viewer image on the page screen, or NULL */
    int dx, dy;                 /* clamped nudge offset, survives swaps */
    lv_obj_t *img2;             /* the incoming image, live only during a transition */
    int32_t trans_kind;         /* the ask's kind, ORB_PHOTO_TRANS_*; NONE = no intent, none live */
    int32_t trans_ms;           /* the ask's duration, clamped; the animation's whole */
    uint64_t trans_start_us;    /* the promotion's start, on the settle's clock */
    uint64_t trans_until_us;    /* start + ms; non-zero IS the live state */
} photos_slot_t;

EXT_RAM_BSS_ATTR static photos_slot_t S[ORB_APP_CAP];
EXT_RAM_BSS_ATTR static StaticSemaphore_t s_lock_buf;   /* one lock for the table */
static SemaphoreHandle_t s_lock;                        /* the mutex over it */

// ---- helpers ------------------------------------------------------------
static void lock(void) {
    if (!s_lock) s_lock = xSemaphoreCreateMutexStatic(&s_lock_buf);
    xSemaphoreTake(s_lock, portMAX_DELAY);
}
static void unlock(void) { xSemaphoreGive(s_lock); }

// The table is cold-zeroed PSRAM bss: -1 sentinels do not live there until
// first touch, so every public call comes through here (the cold state is
// then exactly what init would have left: nothing shown, nothing in flight).
static photos_slot_t *slot_get(int slot) {
    if (slot < 0 || slot >= ORB_APP_CAP) return NULL;
    photos_slot_t *p = &S[slot];
    if (!p->seen) {
        p->seen = true;
        p->front = p->back = -1;
        p->shown_idx = p->pull_idx = p->settle_idx = -1;
    }
    return p;
}
// The settle machine's clock, both worlds from one line (gal6 §3): the firmware reads the
// esp_timer directly, the host build goes through the scripted seam the suite owns — the same
// arrangement orb_photos_on_glass has, so nothing here depends on a driver being linked in.
static uint64_t uptime_us(void) {
#ifdef ESP_PLATFORM
    return (uint64_t)esp_timer_get_time();
#else
    return orb_photos_uptime_us();
#endif
}
// Is card i, which is `row` now, the one up / the one in flight? The index alone is not an
// identity: an album switch or a rebuilt index renumbers the cards under the same i.
static bool up_is(const photos_slot_t *p, int32_t i, const gal_row_t *row) {
    return p->shown_idx == i && strcmp(p->shown_key, row->key) == 0;
}
static bool pull_is(const photos_slot_t *p, int32_t i, const gal_row_t *row) {
    return p->pull_idx == i && strcmp(p->key, row->key) == 0;
}
static bool pair_held(const photos_slot_t *p) {
    return p->plane[0] != NULL && p->plane[1] != NULL;
}
static void pair_free(photos_slot_t *p) {
    if (p->plane[0]) { orb_glass_free(p->plane[0]); p->plane[0] = NULL; }
    if (p->plane[1]) { orb_glass_free(p->plane[1]); p->plane[1] = NULL; }
    p->front = p->back = -1;
}
// the viewer image exists only between the first swap and a glass loss
static void img_destroy(photos_slot_t *p) {
    if (p->img) { lv_obj_delete(p->img); p->img = NULL; }
}
// Let go of the pair (design §5 "Freeing"): every door comes through here — the
// glass loss, release, unbind, the cap gate, the revoke. With a pull in flight the
// worker may be mid-piece writing the back plane (abandon is read only between
// pieces, and the last piece is followed by the in-place expand over the whole
// plane), so the pair is ORPHANED: abandoned, kept, and freed only by
// orphan_reap() once a poll says the job ended. With nothing in flight it is
// provably idle and goes now. The shown card dies either way.
static void pair_retire(int slot, photos_slot_t *p) {
    if (p->pull_idx >= 0) orb_photo_plane_abandon(slot);
    if (p->pull_idx >= 0 && pair_held(p)) {
        p->orphan = true;
    } else {
        pair_free(p);
        p->orphan = false;
        p->pull_idx = -1;
    }
    p->shown_idx = -1;
    p->settle_idx = -1;             // gal6 §3: glass gone, so the sharp read behind the peek
    p->quick = false;               // is owed to nobody — a returning app asks again
    p->soft = false;
}
// An orphan is never shown and never re-used. Free it once its job has ended: the
// seam answers FREE after an abandon only from the worker's last word (after its
// last write) or at the dequeue (before any write), and OK/FAIL likewise come after
// the writes. BUSY/ABANDON mean the worker may still hold the plane. True when the
// slot holds no orphan any more.
static bool orphan_reap(int slot, photos_slot_t *p) {
    if (!p->orphan) return true;
    if (p->pull_idx >= 0) {
        int why = 0;
        const uint8_t st = orb_photo_plane_poll(slot, &why);
        if (st == ORB_PHOTO_PLANE_BUSY || st == ORB_PHOTO_PLANE_ABANDON) return false;
    }
    pair_free(p);
    p->orphan = false;
    p->pull_idx = -1;
    p->shown_idx = -1;
    return true;
}
// one static RGB565 descriptor over plane `role` (same shape as orb_sched's
// fill_plate_dsc: magic + cf + stride/w/h filled at the source)
static void fill_dsc(lv_image_dsc_t *d, const lv_color_t *px) {
    memset(d, 0, sizeof(*d));
    d->header.magic = LV_IMAGE_HEADER_MAGIC;
    d->header.cf = LV_COLOR_FORMAT_RGB565;
    d->header.w = ORB_PHOTOS_W;
    d->header.h = ORB_PHOTOS_H;
    d->header.stride = ORB_PHOTOS_W * 2;
    d->data_size = ORB_PHOTOS_PLANE_B;
    d->data = (const uint8_t *)px;
}
// The same plane with the A8 that follows its colour: LVGL's RGB565A8 reads the alpha at half
// the colour stride, straight after it (lv_draw_sw_img.c).
static void fill_dsc_alpha(lv_image_dsc_t *d, const lv_color_t *px) {
    fill_dsc(d, px);
    d->header.cf = LV_COLOR_FORMAT_RGB565A8;
    d->data_size = ORB_PHOTOS_PLANE_ALLOC;
}
// The round glass's alpha, once per plane: opaque inside the disc, a one-pixel antialiased rim,
// clear outside. The worker writes the colour only (ORB_PHOTOS_PLANE_B), so this never changes.
// It runs on the LVGL task at the pair's allocation, so only the rim is computed: each row's span
// is filled 0 and 255 by memset and the exact coverage is taken within RIM px of either end of the
// chord (every row near the top and bottom, where the rim runs nearly along the row, in full).
static uint8_t alpha_px(float c, float dx, float dy) {
    float v = c - sqrtf(dx * dx + dy * dy) + 0.5f;         // 1 inside, 0 a pixel out
    if (v < 0.0f) v = 0.0f;
    if (v > 1.0f) v = 1.0f;
    return (uint8_t)(v * 255.0f + 0.5f);
}
static void fill_alpha(lv_color_t *plane) {
    enum { RIM = 4 };
    uint8_t *a = (uint8_t *)plane + ORB_PHOTOS_PLANE_B;
    const float c = ORB_PHOTOS_W / 2.0f;
    for (int y = 0; y < ORB_PHOTOS_H; y++) {
        uint8_t *row = a + (size_t)y * ORB_PHOTOS_W;
        const float dy = y + 0.5f - c;
        memset(row, 0, ORB_PHOTOS_W);
        if (fabsf(dy) > c - (float)RIM - 2.0f) {           // the flat rim rows: every pixel
            for (int x = 0; x < ORB_PHOTOS_W; x++) row[x] = alpha_px(c, x + 0.5f - c, dy);
            continue;
        }
        const float hw = sqrtf(c * c - dy * dy);
        int xl = (int)floorf(c - hw) - RIM, xr = (int)ceilf(c + hw) + RIM;
        if (xl < 0) xl = 0;
        if (xr > ORB_PHOTOS_W - 1) xr = ORB_PHOTOS_W - 1;
        const int il = xl + 2 * RIM + 1, ir = xr - 2 * RIM - 1;   // surely inside between these
        if (il <= ir) memset(row + il, 255, (size_t)(ir - il + 1));
        for (int x = xl; x <= xr; x++) {
            if (x == il && il <= ir) { x = ir; continue; }
            row[x] = alpha_px(c, x + 0.5f - c, dy);
        }
    }
}
// point the image at the FRONT plane's descriptor and re-apply the stored
// nudge; creates the image behind the page's other children at the first swap.
static void img_present(int slot, photos_slot_t *p) {
    if (!p->img) {
        p->img = lv_image_create(orb_ui_screen(slot));
        if (!p->img) return;
        lv_obj_move_background(p->img);
    }
    lv_image_set_src(p->img, &p->dsc[p->front]);
    lv_obj_align(p->img, LV_ALIGN_CENTER, p->dx, p->dy);
}
// ---- the transition (gal7 §1, ruling 24) ---------------------------------
// The app named a kind at the ask; the OS draws the promotion over ms, on a second
// lv_image over the same two planes. trans_finish is the safety rule in eleven lines
// (§1.3): every door that touches a plane, an image or the in-flight marker calls it
// first, synchronously. It is idempotent, and an interruption finishes FORWARD: the
// photo on the front plane was asked for, and shown_idx already names it.
static void trans_finish(int slot, photos_slot_t *p, int promote) {
    if (p->img2) { lv_obj_delete(p->img2); p->img2 = NULL; }
    // promote only a LIVE animation: an intent that never got to pose has nothing to
    // repoint (its pull, if any, will), and promoting it here would be a second cut
    // past a promotion that already happened.
    if (promote && p->trans_until_us) img_present(slot, p);
    p->trans_kind = 0;
    p->trans_ms = 0;
    p->trans_start_us = 0;
    p->trans_until_us = 0;
}
// The promotion, drawn instead of snapped: roles have already exchanged, so p->front is
// the new photo. img stays on the descriptor of the plane that just became back — the
// previous photo keeps the glass for the whole transition, which is the promise — and
// img2 comes up over it, posed at t=0 for its kind. Returns nothing: a promotion that
// cannot pose (no screen for the second image) is a cut, the same fallback the panel's
// own draw budget always has. NO_GAL_TRANS is the host/bench sibling of gal63's
// NO_GAL_FADE: the escape hatch bites at the promotion, not at the ask.
#define ZOOM_FROM 141                             /* 55 % of the glass, in LVGL's 256ths */
static void trans_start(int slot, photos_slot_t *p) {
    const int32_t kind = p->trans_kind;
    const int32_t ms = p->trans_ms;
    if (!p->img) { img_present(slot, p); trans_finish(slot, p, 0); return; }   // nothing to pose over
    if (ms <= 0 || kind == ORB_PHOTO_TRANS_NONE
#ifndef ESP_PLATFORM
        || getenv("NO_GAL_TRANS") != NULL
#endif
    ) { img_present(slot, p); trans_finish(slot, p, 0); return; }
    p->img2 = lv_image_create(orb_ui_screen(slot));
    if (!p->img2) { img_present(slot, p); trans_finish(slot, p, 0); return; }
    lv_image_set_src(p->img2, &p->dsc[p->front]);
    lv_obj_align(p->img2, LV_ALIGN_CENTER, p->dx, p->dy);    // exactly covering img at rest
    const int W = ORB_PHOTOS_W;
    if (kind == ORB_PHOTO_TRANS_BLEND)
        lv_obj_set_style_image_opa(p->img2, 0, LV_PART_MAIN);
    else if (kind == ORB_PHOTO_TRANS_SLIDE_L)
        lv_obj_align(p->img2, LV_ALIGN_CENTER, W, p->dy);
    else if (kind == ORB_PHOTO_TRANS_SLIDE_R)
        lv_obj_align(p->img2, LV_ALIGN_CENTER, -W, p->dy);
    else {                                        // ZOOM: the new photo grows out of the centre
        /* The IMAGE's own scale, never the object's transform style: an object transform is
         * drawn through a layer the size of the object — 466 x 466, 434-868 KB — out of LVGL's
         * 24 KB heap, which never succeeds, so the incoming photo was simply not drawn and the
         * zoom was a 1.2 s hold and a cut (owner, Gold 2026-11-20: "does not work at all"). An
         * image's scale is drawn straight into the frame, as the menu's previews are. */
        lv_image_set_pivot(p->img2, W / 2, W / 2);
        lv_image_set_antialias(p->img2, false);   // nearest: a growing photo, every frame on time
        lv_image_set_scale(p->img2, ZOOM_FROM);
        /* with the plane's alpha, so a photo smaller than the glass is its disc on the old one
         * — RGB565 alone laid the square's black corners over it (owner, Gold 2026-11-20) */
        lv_image_set_src(p->img2, &p->dsca[p->front]);
    }
    p->trans_start_us = uptime_us();
    p->trans_until_us = p->trans_start_us + (uint64_t)p->trans_ms * 1000ull;
}
// One pass of the pump, from the service only: t = elapsed/ms clamped to 1, both images
// posed, the deadline's work done by trans_finish (nudge re-assert included). One clock
// read, no card call, no sleep — this is where the panel's frame rate lives.
static void trans_step(int slot, photos_slot_t *p) {
    if (!p->img2) { trans_finish(slot, p, 1); return; }   // defence: a live marker over no second
    const uint64_t now = uptime_us();                     // image promotes at once, forward
    uint64_t el = now - p->trans_start_us;
    const uint64_t whole = (uint64_t)p->trans_ms * 1000ull;
    double t = el >= whole ? 1.0 : (double)el / (double)whole;
    const int32_t W = ORB_PHOTOS_W;
    if (p->trans_kind == ORB_PHOTO_TRANS_BLEND) {
        int o = (int)(255 * t + 0.5);
        if (o > LV_OPA_COVER) o = LV_OPA_COVER;
        lv_obj_set_style_image_opa(p->img2, o, LV_PART_MAIN);
    } else if (p->trans_kind == ORB_PHOTO_TRANS_SLIDE_L) {
        lv_obj_align(p->img2, LV_ALIGN_CENTER, (int32_t)(W * (1.0 - t)), p->dy);
        lv_obj_align(p->img, LV_ALIGN_CENTER, (int32_t)(-W * t), p->dy);
    } else if (p->trans_kind == ORB_PHOTO_TRANS_SLIDE_R) {
        lv_obj_align(p->img2, LV_ALIGN_CENTER, -(int32_t)(W * (1.0 - t)), p->dy);
        lv_obj_align(p->img, LV_ALIGN_CENTER, (int32_t)(W * t), p->dy);
    } else {                                        // ZOOM 55 % -> 100 %, easing out
        const double e = 1.0 - (1.0 - t) * (1.0 - t) * (1.0 - t);
        lv_image_set_scale(p->img2, (uint32_t)(ZOOM_FROM + (int)((256 - ZOOM_FROM) * e + 0.5)));
    }
    if (t >= 1.0) trans_finish(slot, p, 1);         // the spec's own backstop: the deadline
}                                                  // branch above usually gets there first
// host-build witness for tools/host_photos_test.py's `D` op: the transition's live
// bookkeeping, without reaching through a struct the suite would have to mirror.
#ifndef ESP_PLATFORM
typedef struct { int32_t kind, ms; uint64_t start_us, until_us; } orb_photos_trans_t;
void orb_photos_trans_peek(int slot, orb_photos_trans_t *out) {
    out->kind = 0; out->ms = 0; out->start_us = 0; out->until_us = 0;
    if (slot < 0 || slot >= ORB_APP_CAP) return;
    const photos_slot_t *p = &S[slot];
    out->kind = p->trans_kind; out->ms = p->trans_ms;
    out->start_us = p->trans_start_us; out->until_us = p->trans_until_us;
}
#endif
// card gate (fixed call order: HIDDEN -> NOCARD -> RANGE -> NOROOM). The
// card behind any slot is the one SD card: mounted, not handed to USB. A card the
// computer holds is not mounted, so the gate answers NOCARD for it: no app is on the
// glass during that window anyway — arming USB disk mode reboots into its own boot.
static int32_t card_gate(void) {
    if (!orb_sd_mounted()) return ORB_PHOTOS_NOCARD;
    return ORB_PHOTOS_OK;
}

// the pair, two or zero and zeroed, got ready for one ask (design §5 "Pairs"). A held pair
// answers true having done nothing; a fresh attempt clears the old NOROOM stamp first, and a
// miss says so with the stamp set and want_room asked — the next show or glance is the retry.
static bool pair_get(photos_slot_t *p) {
    if (pair_held(p)) return true;
    // A half pair never survives a failed attempt, and any older NOROOM
    // verdict dies with this fresh attempt — memory is dynamic, the pool
    // can grow back between calls, so there is no permanent refused stamp.
    p->refused = false;
    p->plane[0] = orb_glass_alloc(ORB_PHOTOS_PLANE_ALLOC);
    if (p->plane[0]) { memset(p->plane[0], 0, ORB_PHOTOS_PLANE_B); fill_alpha(p->plane[0]); }
    p->plane[1] = p->plane[0] ? orb_glass_alloc(ORB_PHOTOS_PLANE_ALLOC) : NULL;
    if (p->plane[1]) { memset(p->plane[1], 0, ORB_PHOTOS_PLANE_B); fill_alpha(p->plane[1]); }
    if (!p->plane[0] || !p->plane[1]) {
        pair_free(p);
        orb_app_want_room();          // pool squeeze: reclaim may free it up
        p->refused = true;
        return false;
    }
    p->front = 0; p->back = 1;
    fill_dsc(&p->dsc[0], p->plane[0]);
    fill_dsc(&p->dsc[1], p->plane[1]);
    fill_dsc_alpha(&p->dsca[0], p->plane[0]);
    fill_dsc_alpha(&p->dsca[1], p->plane[1]);
    // a freshly allocated pair shows nothing: always pull below
    return true;
}

// ---- the scope step (§71.3, §71.5) ----------------------------------------
// Every bind answers from the engine's index only for the app that owns it. A photo app on the
// glass takes the engine (its index is rebuilt from its own folder; empty until that pass lands,
// which reads as today's empty-index answers); one off the glass gets HIDDEN and touches nothing.
// Binds run on the LVGL task; the only other door that moves the owner is a route's
// orb_photo_claim on httpd, which refuses while a photo app holds the glass, and while a page of
// another photo app holds the engine for a moment, orb_photo_use answers false: HIDDEN too.
static int32_t scope(int slot) {
    const char *slug = orb_photos_slot_slug(slot);
    if (slug == NULL) return ORB_PHOTOS_DENIED;
    if (orb_photo_owner_is(slug)) return ORB_PHOTOS_OK;
    if (!orb_photos_on_glass(slot)) return ORB_PHOTOS_HIDDEN;
    return orb_photo_use(slug) ? ORB_PHOTOS_OK : ORB_PHOTOS_HIDDEN;
}

// ---- commands -----------------------------------------------------------
int32_t orb_photos_show(int slot, int32_t i) {
    lock();
    photos_slot_t *p = slot_get(slot);
    int32_t r;
    if (!p) { r = ORB_PHOTOS_DENIED; goto out; }
    // §1.3's safety rule: nothing past this line may touch a plane, an image or the
    // in-flight marker with a promotion still running, so every door finishes it here,
    // forward, synchronously. A plain show after a swap is the app asking for the cut
    // it had not asked for: trans_finish also drops the standing intent.
    trans_finish(slot, p, 1);
    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;
    // the live glass seam comes first (design §13.1): off glass costs nothing
    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }
    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;
    gal_row_t row;
    if (!orb_photo_ready_row(i, &row)) { r = ORB_PHOTOS_RANGE; goto out; }
    // an orphan still draining at the worker is not ours to write or show, and a
    // second pair beside it is room this slot does not have: NOROOM, and the next
    // show() is the retry (it reaps here the moment the job has ended)
    if (!orphan_reap(slot, p)) { p->refused = true; r = ORB_PHOTOS_NOROOM; goto out; }

    if (!pair_get(p)) { r = ORB_PHOTOS_NOROOM; goto out; }
    // gal6 §3: this ask replaces whatever quick look was settling — the app wants THIS card,
    // in focus, and a sharp read behind an abandoned glance is a photo nobody asked to see
    p->settle_idx = -1;

    if (up_is(p, i, &row) && p->img && !p->soft) {
        // ruling 14: the card is already on glass — re-pointing nothing, no job
        p->pull_idx = -1;
        r = ORB_PHOTOS_OK;
        goto out;
    }

    // The worker's entry is this slot's: a BUSY re-arm takes the newest row
    // in place, and a queue-refused post still answers ESP_OK with the entry
    // back to FREE — the next show() is the retry (the poll sees that FREE).
    if (orb_photo_plane_request(slot, &row, p->plane[p->back]) != ESP_OK) {
        r = ORB_PHOTOS_DENIED;            // bad row or worker not stood up
        goto out;
    }
    // remember the request: i for the swap, name+key for the FAIL log
    p->pull_idx = i;
    p->quick = false;                     // gal6 §3: this pull is the plate, not the peek
    snprintf(p->name, sizeof(p->name), "%s", row.name);
    snprintf(p->key, sizeof(p->key), "%s", row.key);
    r = ORB_PHOTOS_OK;
out:
    unlock();
    return r;
}

/* gal7 §1, ruling 24: the app names the transition, the OS draws the promotion. The thin
 * front over show() — the same lock, the same gates in the same order, the same answers —
 * with one extra line before the out-label: on OK, record the intent (or clear it for an
 * explicit NONE, the newest ask winning). A promotion already running is finished forward
 * at the door first: show() does that, and a swap inherits it. */
int32_t orb_photos_swap(int slot, int32_t i, int32_t kind, int32_t ms) {
    // §1.2: a kind outside the offer is RANGE, the same answer an index out of range
    // gives and no new state code — judged before the gates, and it changes nothing.
    if (kind < ORB_PHOTO_TRANS_NONE || kind > ORB_PHOTO_TRANS_ZOOM) return ORB_PHOTOS_RANGE;
    // 0 is a cut whatever kind says; anything else is clamped into the window — silently,
    // because a caller naming 30 ms is writing bad code, not hitting a state.
    int32_t cms = 0;
    if (kind != ORB_PHOTO_TRANS_NONE) {
        cms = ms;
        if (cms > ORB_PHOTO_TRANS_MS_MAX) cms = ORB_PHOTO_TRANS_MS_MAX;
        else if (cms > 0 && cms < ORB_PHOTO_TRANS_MS_MIN) cms = ORB_PHOTO_TRANS_MS_MIN;
    }
    const int32_t r = orb_photos_show(slot, i);
    if (r == ORB_PHOTOS_OK) {
        photos_slot_t *p = slot_get(slot);
        if (p) { p->trans_kind = kind; p->trans_ms = cms; }   // the intent, for the pull to keep
    }
    return r;
}

/* Quick look at card i (gal6 §3): the gates, the pair and the answers are show()'s, in show()'s
 * order — a glance that would be refused is refused the same way, and a glance at the card
 * already sharp-up is ruling 14's nothing: OK, no job, no settle. What differs is the request
 * (the .peek, pixel-doubled into the back plane) and the debt: the sharp read of this same card
 * is posted ORB_PHOTO_SETTLE_MS after this call by orb_photos_service, whether or not the peek
 * ever reached the glass. An app that guesses the window will guess it wrong, so the OS keeps
 * the timer and the app keeps one call. */
int32_t orb_photos_glance(int slot, int32_t i) {
    lock();
    photos_slot_t *p = slot_get(slot);
    int32_t r;
    if (!p) { r = ORB_PHOTOS_DENIED; goto out; }
    trans_finish(slot, p, 1);             // §1.3, and ruling 24's glance is instant: a quick look never dissolves
    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;
    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }
    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;
    gal_row_t row;
    if (!orb_photo_ready_row(i, &row)) { r = ORB_PHOTOS_RANGE; goto out; }
    if (!orphan_reap(slot, p)) { p->refused = true; r = ORB_PHOTOS_NOROOM; goto out; }
    if (!pair_get(p)) { r = ORB_PHOTOS_NOROOM; goto out; }

    if (up_is(p, i, &row) && p->img && p->soft && p->settle_idx == i) {
        // its quick look is up and its settle is running: the glance is already answered
        r = ORB_PHOTOS_OK;
        goto out;
    }
    if (up_is(p, i, &row) && p->img && !p->soft) {
        // the photo is up, in focus: exactly what the glance asked for, and a peek would be
        // worse pixels laid over better ones. Nothing in flight, nothing owed behind it.
        p->pull_idx = -1;
        p->settle_idx = -1;
        r = ORB_PHOTOS_OK;
        goto out;
    }
    if (pull_is(p, i, &row) && p->quick && p->settle_idx == i) {
        // already glancing at this card with its settle running: the newest ask wins, and
        // re-arming here would only restart the wait this one has partly paid
        r = ORB_PHOTOS_OK;
        goto out;
    }
    if (orb_photo_plane_request_quick(slot, &row, p->plane[p->back]) != ESP_OK) {
        r = ORB_PHOTOS_DENIED;            // bad row or worker not stood up
        goto out;
    }
    p->pull_idx = i;
    p->quick = true;                      // in flight: the quick look
    p->settle_idx = i;                    // and owed its sharp read, ORB_PHOTO_SETTLE_MS after
    p->settle_us = 0;                     // the quick look LANDS (the swap starts the clock): a
                                          // settle counted from the click fired while the quick
                                          // read still queued behind a sharp one, and its sharp
                                          // ask turned the quick read away (Gold, 2026-11-19)
    snprintf(p->name, sizeof(p->name), "%s", row.name);
    snprintf(p->key, sizeof(p->key), "%s", row.key);
    r = ORB_PHOTOS_OK;
 out:
    unlock();
    return r;
}

/* The settle's own minute: post the sharp read of the card a glance promised it. Every way out
 * of here leaves the slot quiet — the debt is cleared at the door, before any of the reasons a
 * sharp read would now be pointless has been looked at. */
static void settle_fire(int slot, photos_slot_t *p) {
    const int32_t i = p->settle_idx;
    p->settle_idx = -1;
    if (!orb_photos_on_glass(slot)) return;       // left the glass: retired or orphaned anyway
    if (card_gate() != ORB_PHOTOS_OK) return;     // no card, and nothing will ask again
    if (!pair_held(p)) return;                    // retired since: the next ask allocates afresh
    gal_row_t row;
    if (!orb_photo_ready_row(i, &row)) return;    // it left READY between the glance and now
    if (up_is(p, i, &row) && p->img && !p->soft) return;   // ruling 14: already the sharp one up
    if (pull_is(p, i, &row) && !p->quick) return;          // its sharp read is already in flight
    trans_finish(slot, p, 1);                     // §1.3: the post writes the back plane — a running
                                                  // promotion finishes forward here, synchronously
    if (orb_photo_plane_request(slot, &row, p->plane[p->back]) != ESP_OK) return;
    p->pull_idx = i;                              // in flight, sharp: the swap will show it
    p->quick = false;
    snprintf(p->name, sizeof(p->name), "%s", row.name);
    snprintf(p->key, sizeof(p->key), "%s", row.key);
}

void orb_photos_note_glass(int slot, bool on_glass) {
    lock();
    photos_slot_t *p = slot_get(slot);
    if (!p) { unlock(); return; }
    if (on_glass) {
        // arriving: the orphan verdict is one-way (Notes) — a pair marked
        // orphaned is only ever freed, never shown again — so attach has no
        // frame to restore: the next show() re-allocates and re-reads.
        unlock();
        return;
    }
    // leaving: abandon the read, delete the image. NO linger. The pair stays
    // charged (visible via app_bytes) ONLY while the worker can still be
    // writing it — pair_retire's orphan, reaped at the first poll that says
    // the job ended. With nothing in flight it is provably idle, so it goes now.
    trans_finish(slot, p, 0);     // §1.3: the second image goes with the first, no promote off glass
    img_destroy(p);
    pair_retire(slot, p);
    unlock();
}

void orb_photos_release(int slot) {
    lock();
    photos_slot_t *p = slot_get(slot);
    if (!p) { unlock(); return; }
    trans_finish(slot, p, 0);     // §1.3: before the plane or the images, every time
    img_destroy(p);
    pair_retire(slot, p);         // in flight: orphaned, never freed under the worker
    p->refused = false;
    p->dx = p->dy = 0;            // the nudge is per-show-session too
    unlock();
}

void orb_photos_unbind(int slot) {
    lock();
    photos_slot_t *p = slot_get(slot);
    if (!p) { unlock(); return; }
    // the page tree dies with the page — do not touch the (soon freed) image
    // objects, just forget them; the transition's second image belongs to the
    // same tree and goes the same way, and the release path below then finds
    // trans_finish with nothing to delete. Everything else is the release
    // path, so the pair accounting matches release() exactly.
    p->img = NULL;
    p->img2 = NULL;
    unlock();
    orb_photos_release(slot);
}

int32_t orb_photos_nudge(int slot, int32_t dx, int32_t dy) {
    lock();
    photos_slot_t *p = slot_get(slot);
    int32_t r;
    if (!p) { r = ORB_PHOTOS_DENIED; goto out; }
    // clamp first — the offset is stored even off glass (a newly created
    // image gets the stored offset; a swap keeps it)
    if (dx > NUDGE_MAX) dx = NUDGE_MAX; else if (dx < -NUDGE_MAX) dx = -NUDGE_MAX;
    if (dy > NUDGE_MAX) dy = NUDGE_MAX; else if (dy < -NUDGE_MAX) dy = -NUDGE_MAX;
    p->dx = (int)dx; p->dy = (int)dy;
    trans_finish(slot, p, 1);     // §1.3: a running promotion finishes forward at the door,
                                  // and img_present below re-asserts the new nudge on it
    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;
    if (!orb_photos_on_glass(slot) || !p->img) { r = ORB_PHOTOS_HIDDEN; goto out; }
    lv_obj_align(p->img, LV_ALIGN_CENTER, p->dx, p->dy);
    r = ORB_PHOTOS_OK;
out:
    unlock();
    return r;
}

// ---- queries ------------------------------------------------------------
int32_t orb_photos_ready(int slot) {
    lock();
    photos_slot_t *p = slot_get(slot);
    int32_t r;
    if (!p) { r = ORB_PHOTOS_DENIED; goto out; }
    // fixed precedence (design §3 + amendment §13.1): HIDDEN, then NOCARD,
    // then the shown index / view states NOROOM / LOADING / NONE
    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;
    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }
    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;
    if (p->shown_idx >= 0) { r = p->shown_idx; goto out; }
    if (p->refused) { r = ORB_PHOTOS_NOROOM; goto out; }
    if (p->pull_idx >= 0 && !p->orphan) { r = ORB_PHOTOS_LOADING; goto out; }
    r = ORB_PHOTOS_NONE;          // an orphan draining is nothing this app will see
out:
    unlock();
    return r;
}

int32_t orb_photos_count(int slot) {
    lock();
    int32_t r;
    if (slot < 0 || slot >= ORB_APP_CAP) { r = ORB_PHOTOS_DENIED; goto out; }
    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;
    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;
    r = orb_photo_ready_count();    // snapshot only — never triggers a scan
out:
    unlock();
    return r;
}

// photo_gen for the calling slot (§71.3): the engine's generation for its owner, 0 for any other
// app — after the same scope step, so a photo app on the glass takes the engine here too.
int32_t orb_photos_gen(int slot) {
    lock();
    int32_t r = 0;
    if (slot >= 0 && slot < ORB_APP_CAP && scope(slot) == ORB_PHOTOS_OK)
        r = (int32_t)orb_photo_gen();
    unlock();
    return r;
}

/* ---- albums (gal7-2 §2.3): the viewer's turn of ruling 25 ------------------------------
 * The selection is one engine fact every app shares; these four are its
 * guarded doors. count/photos answer the codes every query here answers
 * (NOCARD off card, the engine's answer with a card); name answers RANGE for a
 * bad index or a cap that cannot hold the name and its NUL, and the byte count
 * for a good one. select does the engine's four things and this file's fifth:
 * it abandons the slot's in-flight pull the way a superseded show drops it
 * (orb_photo_plane_abandon, between pieces — the bytes coming are from the
 * album the owner left), and it touches nothing on the glass: the frozen last
 * frame stands until the app that selected re-shows. */
int32_t orb_photos_album_count(int slot) {
    lock();
    int32_t r;
    if (slot < 0 || slot >= ORB_APP_CAP) { r = ORB_PHOTOS_DENIED; goto out; }
    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;
    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;
    r = orb_photo_album_count();
    if (r == ORB_PHOTO_ALB_NO_ENGINE) r = ORB_PHOTOS_DENIED;
out:
    unlock();
    return r;
}

int32_t orb_photos_album_name(int slot, int32_t i, char *buf, int32_t cap) {
    lock();
    int32_t r;
    if (slot < 0 || slot >= ORB_APP_CAP) { r = ORB_PHOTOS_DENIED; goto out; }
    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;
    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;
    r = orb_photo_album_name(i, buf, cap);
    if (r == ORB_PHOTO_ALB_NO_ENGINE) r = ORB_PHOTOS_DENIED;      /* the app's three refusals,  */
    else if (r == ORB_PHOTO_ALB_NO_ALBUM || r == ORB_PHOTO_ALB_SMALL)
                                                    r = ORB_PHOTOS_RANGE;                       /* one RANGE each */
out:
    unlock();
    return r;
}

int32_t orb_photos_album_photos(int slot, int32_t i) {
    lock();
    int32_t r;
    if (slot < 0 || slot >= ORB_APP_CAP) { r = ORB_PHOTOS_DENIED; goto out; }
    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;
    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;
    r = orb_photo_album_photos(i);
    if (r == ORB_PHOTO_ALB_NO_ENGINE) r = ORB_PHOTOS_DENIED;
    else if (r == ORB_PHOTO_ALB_NO_ALBUM) r = ORB_PHOTOS_RANGE;
out:
    unlock();
    return r;
}

int32_t orb_photos_album_select(int slot, int32_t i) {
    lock();
    photos_slot_t *p = slot_get(slot);
    int32_t r;
    if (!p) { r = ORB_PHOTOS_DENIED; goto out; }
    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;
    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;
    r = orb_photo_album_select(i);
    if (r == ORB_PHOTO_ALB_NO_ALBUM) { r = ORB_PHOTOS_RANGE; goto out; }   /* bad i: none      */
    if (r == ORB_PHOTO_ALB_NO_ENGINE) { r = ORB_PHOTOS_DENIED; goto out; } /* of the four      */
    if (p->pull_idx >= 0) orb_photo_plane_abandon(slot);   /* the pull is from the album left; a
                                                              LOADING turns to NONE at the next
                                                              poll, the glass frame untouched */
    p->settle_idx = -1;                 /* a glance's sharp read numbers a card of the album left */
    r = ORB_PHOTOS_OK;
out:
    unlock();
    return r;
}

uint32_t orb_photos_app_bytes(int slot) {
    if (slot < 0 || slot >= ORB_APP_CAP) return 0;
    lock();
    uint32_t r = pair_held(&S[slot]) ? ORB_PHOTOS_PAIR_B : 0;
    unlock();
    return r;
}

// The viewer's state per slot for /status?full=1: slot:pull:shown:refused:orphan:img, plus a
// trailing g for a pull that is a quick look and an s for the index a glance owes its sharp read
// to (gal6 §3) — a glance that never settles has to be tellable from one that never started.
// For every slot holding a pair or a pull. A JSON string's body, no quotes.
int orb_photos_debug(char *b, size_t n) {
    if (n == 0) return 0;
    size_t k = 0;
    b[0] = 0;
    lock();
    for (int s = 0; s < ORB_APP_CAP && k < n; s++) {
        const photos_slot_t *p = &S[s];
        if (!p->seen || (!pair_held(p) && p->pull_idx < 0 && !p->orphan)) continue;
        int w = snprintf(b + k, n - k, "%s%d:%ld:%ld:%d:%d:%d%s%s", k ? " " : "", s,
                         (long)p->pull_idx, (long)p->shown_idx, p->refused ? 1 : 0,
                         p->orphan ? 1 : 0, p->img ? 1 : 0,
                         p->soft ? "f" : "", p->quick ? "g" : "");   // f: a soft quick look is up
        if (w < 0) break;
        k += (size_t)w;
        if (p->settle_idx >= 0) {                 // the debt, only when there is one
            w = snprintf(b + k, n - k, "s%ld", (long)p->settle_idx);
            if (w < 0) break;
            k += (size_t)w;
        }
        if (p->trans_until_us) {                  // gal7 §1.4: the animation, only when one is
            const uint64_t whole = p->trans_ms * 1000ull;              // live; the tail rides the
            uint64_t el = uptime_us() - p->trans_start_us;             // same line the s<i> does
            if (el > whole) el = whole;
            const int left50 = (int)(((uint64_t)p->trans_ms * 1000ull - el + 49999) / 50000) * 50;
            w = snprintf(b + k, n - k, " t%ld,%d", (long)p->trans_kind, left50);
            if (w < 0) break;
            k += (size_t)w;
        }
        if (k >= n) break;
    }
    unlock();
    return (int)(k < n ? k : n - 1);
}

// ---- service ------------------------------------------------------------
// One poll pass for one slot (the wasm service pump, LVGL task, between
// frames). The path holds no card call: the seam entries it touches are this
// slot's own, plus any orphan's — Contract 5 pins it through the fakes' counters.
void orb_photos_service(int slot) {
    lock();
    photos_slot_t *p = slot_get(slot);
    if (!p) { unlock(); return; }
    // Orphans first, every slot's: one released by an uninstall or a restart is
    // never serviced again under its own number, yet its pair must come back the
    // moment its job ends. An orphan is reaped here and never presented; one
    // still draining leaves its slot with nothing else to do this pass.
    for (int k = 0; k < ORB_APP_CAP; k++)
        if (S[k].orphan) orphan_reap(k, &S[k]);
    // gal6 §3: the settle is owed a post whether or not the quick look is still in flight, so
    // it is looked at before the "nothing to service" door. One clock read when a glance is
    // standing, none when none is: the pump runs every frame and this is not a busy-wait.
    if (p->settle_idx >= 0 && p->settle_us != 0 && uptime_us() >= p->settle_us) settle_fire(slot, p);
    // gal7 §1.4: the transition advances here, on the same pump and the same clock as the
    // settle — one clock read when something is live, none when not. Before the in-flight
    // door on purpose: an animating promotion outlives its pull by design, and an app
    // polling ready() mid-dissolve must not stall it by asking another show or glance.
    if (p->trans_until_us) {
        if (uptime_us() >= p->trans_until_us) trans_finish(slot, p, 1);   // the deadline
        else trans_step(slot, p);
    }
    if (p->pull_idx < 0 || p->orphan) { unlock(); return; }
    int why = 0;
    switch (orb_photo_plane_poll(slot, &why)) {
    case ORB_PHOTO_PLANE_OK:
        // The back plane now holds card pull_idx: exchange roles first — the
        // filled plane IS the front — then present it (the first swap creates
        // the image behind the page's other children, at the stored offset).
        // A pair orphaned mid-pull never gets here (the reap above takes it),
        // so this is the app's own live pair; off the glass nothing is presented.
        {
            int swap = p->back;
            p->back = p->front;
            p->front = swap;
            if (orb_photos_on_glass(slot) && pair_held(p)) {
                // gal7 §1.1: the promotion the ask named, drawn over trans_ms — or the
                // plain repoint of a cut, which is what a promotion off glass always is.
                if (p->trans_kind != ORB_PHOTO_TRANS_NONE) trans_start(slot, p);
                else { img_present(slot, p); p->trans_kind = 0; p->trans_ms = 0; }
            } else {
                p->trans_kind = 0;      // the pull is spent: the intent goes with it
                p->trans_ms = 0;
            }
        }
        p->shown_idx = p->pull_idx;
        memcpy(p->shown_key, p->key, sizeof p->shown_key);   // the newest ask's card is what landed
        p->pull_idx = -1;
        p->soft = p->quick;               // a quick look landed: soft until its sharp read swaps
        if (p->soft && p->settle_idx == p->shown_idx)   // the settle counts from this landing
            p->settle_us = uptime_us() + (uint64_t)ORB_PHOTO_SETTLE_MS * 1000ull;
            // gal7 ruling 24 needs no re-anchor here: a quick look can never land DURING a
            // transition, because its own door finished any running promotion forward first
            // (see orb_photos_glance), and the swap's 400 ms that a peek superseded runs on
            // through the peek's dead settle window regardless — pinned by suite rows 7 and 7b.
        p->quick = false;                 // gal6 §3: whatever is up now is what this poll landed
        break;
    case ORB_PHOTO_PLANE_FAIL:
        // the seam logged the mechanism; name the card that died and the
        // seam's why, and keep the shown card and the pair — the app re-shows
        ESP_LOGW(TAG, "card %ld (%s key=%s) plane read failed why=%d",
                 (long)p->pull_idx, p->name, p->key, why);
        trans_finish(slot, p, 0);       // §1.3 before the marker: a dead read promotes
                                        // nothing — img2 goes, img stays on its photo
        p->pull_idx = -1;
        break;
    case ORB_PHOTO_PLANE_BUSY:
        // the read is still running: keep the marker, so ready() answers LOADING and
        // the app does not ask again (a re-ask re-arms the entry and turns the running
        // job away — on a real card a read outlasts a pass, and no read ever landed:
        // Gold, 2026-11-19)
        break;
    case ORB_PHOTO_PLANE_ABANDON:
        // only an orphan abandons, and orphans are the reap's — nothing to do,
        // save the standing rule: no door clears a marker over a live promotion
        trans_finish(slot, p, 0);
        break;
    case ORB_PHOTO_PLANE_FREE:
    default:
        // The entry is idle: our request was refused (a full queue accepts
        // with ESP_OK but never enqueues). Clear the marker; the next show()
        // is the retry.
        trans_finish(slot, p, 0);       // §1.3: the read is gone, so the animation that
                                        // was waiting on it goes with it, unpromoted
        p->pull_idx = -1;
        break;
    }
    unlock();
}
