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
    // glass presentation
    lv_obj_t *img;              /* viewer image on the page screen, or NULL */
    int dx, dy;                 /* clamped nudge offset, survives swaps */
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
    p->plane[0] = orb_glass_alloc(ORB_PHOTOS_PLANE_B);
    if (p->plane[0]) memset(p->plane[0], 0, ORB_PHOTOS_PLANE_B);
    p->plane[1] = p->plane[0] ? orb_glass_alloc(ORB_PHOTOS_PLANE_B) : NULL;
    if (p->plane[1]) memset(p->plane[1], 0, ORB_PHOTOS_PLANE_B);
    if (!p->plane[0] || !p->plane[1]) {
        pair_free(p);
        orb_app_want_room();          // pool squeeze: reclaim may free it up
        p->refused = true;
        return false;
    }
    p->front = 0; p->back = 1;
    fill_dsc(&p->dsc[0], p->plane[0]);
    fill_dsc(&p->dsc[1], p->plane[1]);
    // a freshly allocated pair shows nothing: always pull below
    return true;
}

// ---- commands -----------------------------------------------------------
int32_t orb_photos_show(int slot, int32_t i) {
    lock();
    photos_slot_t *p = slot_get(slot);
    int32_t r;
    if (!p) { r = ORB_PHOTOS_DENIED; goto out; }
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

    if (p->shown_idx >= 0 && p->img && !orb_photo_page_quiet()) {
        // ruling 28: a page is in use — the photo up stays up and no read is posted; the app's
        // next show() after the window is the one that lands (a turn's glance still goes)
        r = ORB_PHOTOS_OK;
        goto out;
    }
    if (p->shown_idx == i && p->img && !p->soft) {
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
    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }
    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;
    gal_row_t row;
    if (!orb_photo_ready_row(i, &row)) { r = ORB_PHOTOS_RANGE; goto out; }
    if (!orphan_reap(slot, p)) { p->refused = true; r = ORB_PHOTOS_NOROOM; goto out; }
    if (!pair_get(p)) { r = ORB_PHOTOS_NOROOM; goto out; }

    if (p->shown_idx == i && p->img && p->soft && p->settle_idx == i) {
        // its quick look is up and its settle is running: the glance is already answered
        r = ORB_PHOTOS_OK;
        goto out;
    }
    if (p->shown_idx == i && p->img && !p->soft) {
        // the photo is up, in focus: exactly what the glance asked for, and a peek would be
        // worse pixels laid over better ones. Nothing in flight, nothing owed behind it.
        p->pull_idx = -1;
        p->settle_idx = -1;
        r = ORB_PHOTOS_OK;
        goto out;
    }
    if (p->pull_idx == i && p->quick && p->settle_idx == i) {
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
    if (p->shown_idx == i && p->img && !p->soft) return;   // ruling 14: already the sharp one up
    if (!pair_held(p)) return;                    // retired since: the next ask allocates afresh
    if (p->pull_idx == i && !p->quick) return;    // this card's sharp read is already in flight
    gal_row_t row;
    if (!orb_photo_ready_row(i, &row)) return;    // it left READY between the glance and now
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
    img_destroy(p);
    pair_retire(slot, p);
    unlock();
}

void orb_photos_release(int slot) {
    lock();
    photos_slot_t *p = slot_get(slot);
    if (!p) { unlock(); return; }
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
    // object, just forget it; everything else is the release path, so the
    // pair accounting matches release() exactly.
    p->img = NULL;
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
    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;
    r = orb_photo_ready_count();    // snapshot only — never triggers a scan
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
            if (orb_photos_on_glass(slot) && pair_held(p)) img_present(slot, p);
        }
        p->shown_idx = p->pull_idx;
        p->pull_idx = -1;
        p->soft = p->quick;               // a quick look landed: soft until its sharp read swaps
        if (p->soft && p->settle_idx == p->shown_idx)   // the settle counts from this landing
            p->settle_us = uptime_us() + (uint64_t)ORB_PHOTO_SETTLE_MS * 1000ull;
        p->quick = false;                 // gal6 §3: whatever is up now is what this poll landed
        break;
    case ORB_PHOTO_PLANE_FAIL:
        // the seam logged the mechanism; name the card that died and the
        // seam's why, and keep the shown card and the pair — the app re-shows
        ESP_LOGW(TAG, "card %ld (%s key=%s) plane read failed why=%d",
                 (long)p->pull_idx, p->name, p->key, why);
        p->pull_idx = -1;
        break;
    case ORB_PHOTO_PLANE_BUSY:
        // the read is still running: keep the marker, so ready() answers LOADING and
        // the app does not ask again (a re-ask re-arms the entry and turns the running
        // job away — on a real card a read outlasts a pass, and no read ever landed:
        // Gold, 2026-11-19)
        break;
    case ORB_PHOTO_PLANE_ABANDON:
        // only an orphan abandons, and orphans are the reap's — nothing to do
        break;
    case ORB_PHOTO_PLANE_FREE:
    default:
        // The entry is idle: our request was refused (a full queue accepts
        // with ESP_OK but never enqueues). Clear the marker; the next show()
        // is the retry.
        p->pull_idx = -1;
        break;
    }
    unlock();
}
