// orb_photos.h — gal2-3: two-plane photo viewer for the orb app glass.
//
// One viewer instance per app slot (ORB_APP_CAP = WASM_N_SLOTS = 8). Shows a
// ready gallery card as a full-screen LVGL image fed by a front/back plane
// pair of static 466x466 RGB565 buffers (868,624 B for the pair) allocated
// from the free glass pool two-or-zero: a pair that cannot fully fit is never
// created, and the next orb_photos_show() retry allocates again (memory is
// dynamic, so the pool can grow back between attempts).
//
// Pixels are pulled by orb_photos_service(), which polls the gal2-2 worker
// seam (orb_photo_plane_* / orb_photo_ready_row / orb_photo_ready_count):
// only a polled completion swaps planes — orb_photos_show() itself never
// swaps or paints. The service call order is fixed: HIDDEN first (off-glass
// costs nothing), then the card gate (NOCARD), then the row gate (RANGE),
// then the plane allocation (NOROOM).
//
// Loss of the card or of the glass NEVER frees a pair outright: the card
// stays on glass as the frozen last frame until another show() re-points the
// pair or orb_photos_release() frees it. While held, the pair is reported
// through orb_photos_app_bytes() so the glass reserve keeps charging it to
// its slot. The one exception to service-time freeing: a pair orphaned by a
// glass loss (note_glass false) is freed at the first poll that reports the
// in-flight job FREE — the worker may still be writing into it until then.
#ifndef GALLERY_ORB_PHOTOS_H
#define GALLERY_ORB_PHOTOS_H

#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Plane pair geometry (gal2-1): fixed 466x466 RGB565 (LV_COLOR_DEPTH 16). */
#define ORB_PHOTOS_W        466
#define ORB_PHOTOS_H        466
#define ORB_PHOTOS_PLANE_B  (ORB_PHOTOS_W * ORB_PHOTOS_H * 2)   /* 434,312 B: the photo, RGB565 */
/* gal8 (owner, 2026-11-20: the zoom's edges must be transparent, not black): each plane carries
 * an A8 plane after its colour, the round glass's own alpha, written once at allocation, so a
 * photo drawn smaller than the glass shows its disc and nothing of its square (LVGL RGB565A8). */
#define ORB_PHOTOS_ALPHA_B  (ORB_PHOTOS_W * ORB_PHOTOS_H)       /* 217,156 B */
#define ORB_PHOTOS_PLANE_ALLOC (ORB_PHOTOS_PLANE_B + ORB_PHOTOS_ALPHA_B)   /* 651,468 B */
#define ORB_PHOTOS_PAIR_B   (2 * ORB_PHOTOS_PLANE_ALLOC)         /* 1,302,936 B */
#define ORB_PHOTOS_PLANES   2                                    /* the pair */

/* Return / state codes (gal2-4 mirrors them in apps/sdk/orb.h — same numbers).
 * OK..NOROOM are show() answers; the rest also come back from
 * orb_photos_ready(). Values are stable. */
typedef enum {
    ORB_PHOTOS_OK      =  0,   /* shown (or coming): OK for every mutating call */
    ORB_PHOTOS_DENIED  = -1,   /* bad slot, or the seam refused the request */
    ORB_PHOTOS_NOCARD  = -2,   /* no card behind this slot — nothing to show */
    ORB_PHOTOS_RANGE   = -3,   /* row not ready */
    ORB_PHOTOS_NOROOM  = -4,   /* the pair did not fit the pool this call */
    ORB_PHOTOS_NONE    = -5,   /* idle: nothing shown, nothing loading */
    ORB_PHOTOS_LOADING = -6,   /* a pull is in flight */
    ORB_PHOTOS_HIDDEN  = -7,   /* slot is off the glass — show() posts nothing */
} orb_photos_st_t;

/* ---- scripted glass seam (design §13.1) ----------------------------------
 * Reports whether the slot is on the glass, live at the call. The firmware
 * links a strong definition (orb_app_wasm.c reads the page's own on_glass
 * flag there); the host suite scripts it. */
bool orb_photos_on_glass(int app_slot);

/* §71.3: the app in this slot, by its registered slug (orb_app_t.slug), or NULL for an empty
 * slot. orb_app_wasm.c answers it from s_slot[slot].app; the host suite scripts it. */
const char *orb_photos_slot_slug(int app_slot);

/* ---- commands (LVGL task; they never block) ----------------------------- */
/* Show card i. The live seam answers first: HIDDEN off glass (no allocation,
 * no job). Then the fixed gates: NOCARD (no card behind the slot), RANGE
 * (row not ready), NOROOM (pair would not fit — two-or-zero, both halves
 * freed on a miss). Then OK: the card already on the planes re-points nothing
 * and posts no job; otherwise the back plane is pulled and remembered (shown
 * once it lands; a BUSY re-arm is normal — newest request wins). */
int32_t orb_photos_show(int app_slot, int32_t i);
/* Quick look at card i (gal6 §3): the photo's 233 px .peek, pixel-doubled into the same
 * plane pair, and the sharp read of card i posted by THIS module ORB_PHOTO_SETTLE_MS later —
 * the app never asks twice, and the peek is never what stays up. The gate order and every
 * refusal are show()'s: OK means the photo is on the glass now (it was already the shown one,
 * ruling 14's shape) or the quick look is on its way; DENIED, NOCARD, RANGE, NOROOM and HIDDEN
 * mean what they mean for show, and none of them queues anything. A card with no .peek, or one
 * its size rule refuses, costs the sharp read alone — the read that follows is the same job.
 * The settle dies on its own if the row stops being READY, the glass goes away, or a newer
 * show or glance takes the slot; while a peek read is still running when the settle fires, the
 * sharp request re-arms the entry and the worker turns the peek away at the next piece. */
int32_t orb_photos_glance(int app_slot, int32_t i);
/* The settle window, in ms, between a quick look reaching the glass and the sharp read of the
 * same card being posted. Owned by the OS, not the app: the app that guesses gets told. */
#define ORB_PHOTO_SETTLE_MS 300
/* Kinds and duration bounds for orb_photos_swap (gal7 ruling 24), mirrored in apps/sdk/orb.h.
 * The OS's offer: the app names the kind, the OS draws the promotion — and the OS never fades
 * on its own. NONE is the hard cut, as today; every other kind is a cut too if the promotion
 * cannot be posed, which at 466 px it always can. */
#define ORB_PHOTO_TRANS_NONE     0   /* the hard cut, as today */
#define ORB_PHOTO_TRANS_BLEND    1   /* the new photo dissolves in over the old */
#define ORB_PHOTO_TRANS_SLIDE_L  2   /* new in from the right, old out left */
#define ORB_PHOTO_TRANS_SLIDE_R  3   /* the mirror */
#define ORB_PHOTO_TRANS_ZOOM     4   /* new in at 112 %, settling to 100 % */
#define ORB_PHOTO_TRANS_MS_MIN   80
#define ORB_PHOTO_TRANS_MS_MAX   1500
/* show()'s gates, show()'s answers, in show()'s order, and one addition: when the pull this ask
 * posts lands, the promotion is animated with kind over ms instead of snapped. kind outside
 * 0..4 answers RANGE before the gates are consulted and queues nothing — the same answer an
 * index out of range gives, no new state code. ms is clamped into the window; 0 is a cut
 * whatever kind says. The ask records the transition, it does not run one: the animation
 * belongs to the pull, so a newer request replaces it and a read that fails promotes nothing.
 * A swap to the photo already on the glass in focus answers OK and animates nothing. */
int32_t orb_photos_swap(int app_slot, int32_t i, int32_t kind, int32_t ms);
/* The settle machine's clock: microseconds since boot, monotonic. The firmware answers it from
 * the esp_timer; the host suite scripts it, the same seam orb_photos_on_glass is — the service
 * must not reach for a driver header of its own. */
uint64_t orb_photos_uptime_us(void);
/* Glass attach/detach for the slot (driven by the wasm service). Detach: the
 * in-flight job is abandoned and the image destroyed — the planes stay held,
 * marked orphaned, and free at the first orb_photos_service() pass that sees
 * the job FREE (at once if nothing is in flight); the card does NOT linger.
 * Attach: the orphan verdict is one-way, so nothing is restored — the next
 * show() re-allocates and re-reads. */
void orb_photos_note_glass(int app_slot, bool on_glass);
/* Leave the glass for good (revoke / slot release): forget the shown card and
 * free the pair — every later call reads NONE (or NOCARD) until a fresh show.
 * The settle dies with the pair (gal6 §3): a glance whose sharp read never ran is
 * a debt owed by a slot that no longer holds planes, and an orphaned pair is never
 * shown again, so an orphan carries no debt either — pair_retire clears both. */
void orb_photos_release(int app_slot);
/* Page teardown: forget the viewer image (the page tree dies with it) and
 * take the release path; pair accounting is identical to release(). */
void orb_photos_unbind(int app_slot);
/* Shift the viewer image centre by (dx,dy), each axis clamped to [-2,2] px
 * (the drift nudge). Answers OK when an image is up on glass, HIDDEN
 * otherwise — the clamped offset is stored either way: a newly created image
 * gets it, a swap keeps it, and release() resets it to (0,0). */
int32_t orb_photos_nudge(int app_slot, int32_t dx, int32_t dy);

/* ---- queries ------------------------------------------------------------ */
/* Current state of the slot: HIDDEN off glass, NOCARD with no card, else the
 * shown card index (>= 0), else NOROOM / LOADING / NONE in that precedence. */
int32_t orb_photos_ready(int app_slot);
/* Cards behind the slot: the mounted catalog's READY count, or NOCARD with no
 * card. Works without the worker — no card scan is ever triggered. gal7-2:
 * with an album selected the count is that album's, which is the numbering
 * show()/glance()/ready() already speak. */
int32_t orb_photos_count(int app_slot);

/* photo_gen for the calling slot: orb_photo_gen() when the slot's app is the engine's owner,
 * 0 otherwise (after the same scope step as every other entry: an app that does not own the
 * engine's index answers HIDDEN everywhere, and 0 here). */
int32_t orb_photos_gen(int app_slot);

/* ---- albums (gal7-2 §2.3, ruling 25) -------------------------------------------------
 * The app's four imports, gated like every query here: DENIED for a bad slot,
 * NOCARD off a card. count answers 1..ORB_GAL_ALBUM_MAX; name copies album i's
 * folder name verbatim ("" for album 0, which the app spells Gallery) and
 * answers the byte count, RANGE for a bad index or a cap under the name+1;
 * photos answers the READY count of album i, RANGE for an i the table does not
 * hold. select is the mutating one: OK sets the shared selection, moves the
 * served generation (a select of the album already selected moves neither),
 * abandons this slot's in-flight pull between pieces, and draws nothing — the
 * frozen frame stands until the app re-shows. RANGE for a bad i, no effect. */
int32_t orb_photos_album_count(int app_slot);
int32_t orb_photos_album_name(int app_slot, int32_t i, char *buf, int32_t cap);
int32_t orb_photos_album_photos(int app_slot, int32_t i);
int32_t orb_photos_album_select(int app_slot, int32_t i);
/* Glass bytes held by the slot's viewer pair (design table: 868,624 B), or 0
 * when nothing is held — reported while held, an orphan included. */
uint32_t orb_photos_app_bytes(int app_slot);

/* One poll pass for one slot (the wasm service pump): adopts a finished read
 * and swaps planes on OK only, reaps an orphaned pair once its job lands, and
 * touches no other part of the card world. */
void orb_photos_service(int app_slot);

/* Per-slot viewer state for /status?full=1 (slot:pull:shown:refused:orphan:img, with a "g" on a
 * pull that is a quick look and "s<i>" on the card a glance still owes its sharp read to, and a
 * " t<k>,<ms>" tail on a slot whose promotion is animating (gal7 §1.4)). */
int orb_photos_debug(char *b, size_t n);

#ifdef __cplusplus
}
#endif
#endif
